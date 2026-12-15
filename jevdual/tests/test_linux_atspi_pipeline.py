"""A pipelined AT-SPI scene walk must make the serial walk's probes and refusals, with fewer waits.

Messages are real Jeepney objects when Jeepney is importable (the Linux CI and guest); otherwise a
shim with Jeepney 0.9's names and shapes stands in. The connection below implements only the
blocking-connection surface the transport uses: ``outgoing_serial``, ``send(message, serial=)`` and
``receive(timeout=)``, with a simulated clock that counts how often the client must wait.
"""

from __future__ import annotations

import importlib.util
import inspect
import itertools
import sys
import types
from collections import Counter
from dataclasses import replace
from enum import IntEnum

import pytest
from jevdual import linux_atspi_pipeline as pipeline
from jevdual import linux_ax, linux_filmed
from jevdual.coordination import CoordinationError

from tests.test_linux_scene_integration import _browser_nodes, _FakeAtspiBrowserBus

PID = 500
NAME = ":1.9"
FRAME = (100, 80, 1200, 900)
READING = linux_filmed._WindowReading(FRAME, FRAME, None, "x11_isolated", "start", ())
URL = "https://example.test/app"
REAL_JEEPNEY = importlib.util.find_spec("jeepney") is not None
OWNER_PROBES = {"GetNameOwner", "GetConnectionUnixProcessID", "GetId"}


def _shim() -> dict[str, types.ModuleType]:
    class HeaderFields(IntEnum):
        path = 1
        interface = 2
        member = 3
        error_name = 4
        reply_serial = 5
        destination = 6
        sender = 7
        signature = 8

    class MessageType(IntEnum):
        method_call = 1
        method_return = 2
        error = 3
        signal = 4

    class Header:
        def __init__(self, message_type, serial, fields):
            self.message_type, self.serial, self.fields = message_type, serial, fields

    class Message:
        def __init__(self, header, body):
            self.header, self.body = header, body

    class DBusAddress:
        def __init__(self, object_path, bus_name=None, interface=None):
            self.object_path, self.bus_name, self.interface = object_path, bus_name, interface

    class DBusErrorResponse(Exception):
        def __init__(self, msg):
            self.name = msg.header.fields.get(HeaderFields.error_name)
            self.data = msg.body

    def new_method_call(remote_obj, method, signature=None, body=()):
        fields = {HeaderFields.path: remote_obj.object_path, HeaderFields.member: method,
                  HeaderFields.destination: remote_obj.bus_name, HeaderFields.interface: remote_obj.interface}
        if signature:
            fields[HeaderFields.signature] = signature
        return Message(Header(MessageType.method_call, 0, fields), body)

    def new_method_return(parent_msg, signature=None, body=()):
        return Message(Header(MessageType.method_return, 0,
                              {HeaderFields.reply_serial: parent_msg.header.serial}), body)

    def new_error(parent_msg, error_name, signature=None, body=()):
        return Message(Header(MessageType.error, 0, {HeaderFields.reply_serial: parent_msg.header.serial,
                                                      HeaderFields.error_name: error_name}), body)

    def new_signal(emitter, signal, signature=None, body=()):
        return Message(Header(MessageType.signal, 0, {HeaderFields.member: signal}), body)

    def unwrap_msg(msg):
        if msg.header.message_type == MessageType.error:
            raise DBusErrorResponse(msg)
        return msg.body

    root = types.ModuleType("jeepney")
    low = types.ModuleType("jeepney.low_level")
    wrappers = types.ModuleType("jeepney.wrappers")
    low.HeaderFields, low.MessageType, low.Header, low.Message = HeaderFields, MessageType, Header, Message
    for value in (DBusAddress, DBusErrorResponse, new_method_call, new_method_return,
                  new_error, new_signal, unwrap_msg):
        name = value.__name__
        setattr(wrappers, name, value)
        setattr(root, name, value)
    root.low_level, root.wrappers = low, wrappers
    return {"jeepney": root, "jeepney.low_level": low, "jeepney.wrappers": wrappers}


@pytest.fixture
def jeepney(monkeypatch):
    if not REAL_JEEPNEY:
        for name, module in _shim().items():
            monkeypatch.setitem(sys.modules, name, module)
    import jeepney as module
    from jeepney.low_level import HeaderFields, MessageType

    return types.SimpleNamespace(module=module, fields=HeaderFields, types=MessageType)


class Connection:
    """Blocking-connection double: replies become readable one round trip after their request."""

    def __init__(self, jeepney, serve, *, rtt=1.0, service=0.0, order="fifo"):
        self.j = jeepney
        self.serve = serve
        self.rtt, self.service, self.order = rtt, service, order
        self.outgoing_serial = itertools.count(start=1)
        self.now = self.server_free = 0.0
        self.inbox: list[tuple[float, int, object]] = []
        self.seq = itertools.count()
        self.in_flight = self.max_in_flight = self.stalls = self.sends = 0
        self.extra: list[object] = []  # injected before the next reply
        self.mangle = None

    def send(self, message, serial=None):
        assert type(serial) is int
        self.sends += 1
        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        fields = message.header.fields
        f = self.j.fields
        ref = (fields[f.destination], fields[f.path])
        message.header.serial = serial
        start = max(self.now + self.rtt / 2, self.server_free)
        self.server_free = start + self.service
        ready = self.server_free + self.rtt / 2
        try:
            body = self.serve(ref, fields[f.interface], fields[f.member],
                              fields.get(f.signature, ""), tuple(message.body))
            reply = self.j.module.new_method_return(message, None, body)
        except linux_ax.AXError:
            reply = self.j.module.new_error(message, "org.freedesktop.DBus.Error.Failed")
        replies = [reply] if self.mangle is None else self.mangle(serial, message, reply)
        for item in self.extra + replies:
            self.inbox.append((ready, next(self.seq), item))
        self.extra = []

    def receive(self, *, timeout=None):
        assert timeout is not None and timeout > 0
        if not self.inbox:
            raise TimeoutError("no reply")
        ready = [m for m in self.inbox if m[0] <= self.now]
        if not ready:
            self.stalls += 1
            self.now = min(m[0] for m in self.inbox)
            ready = [m for m in self.inbox if m[0] <= self.now]
        chosen = max(ready, key=lambda m: m[1]) if self.order == "reverse" else min(ready, key=lambda m: m[1])
        self.inbox.remove(chosen)
        message = chosen[2]
        if message.header.message_type in (self.j.types.method_return, self.j.types.error):
            self.in_flight -= 1
        return message


def _deep_tree(levels=(2, 4, 8, 12, 18, 24, 30, 36, 40, 40, 21)) -> dict:
    """About 237 nodes, as in the measured caption fixture, with one visible web area deep inside."""
    nodes = _browser_nodes()
    nodes["/win"]["children"] = []
    previous = ["/win"]
    counter = itertools.count()
    for size in levels:
        level = [f"/n{next(counter)}" for _ in range(size)]
        parents = previous[: max(1, len(previous) // 3 + 1)]
        for index, path in enumerate(level):
            nodes[path] = {"role": "panel"}
            nodes[parents[index % len(parents)]].setdefault("children", []).append(path)
        previous = level
    nodes[previous[0]].setdefault("children", []).append("/web")
    nodes["/web"]["parent"] = previous[0]
    return nodes


@pytest.fixture
def bus(monkeypatch, jeepney):
    fixture = _FakeAtspiBrowserBus(pid=PID, nodes=_browser_nodes())
    fixture.nodes["/win"]["children"].extend(["/toolbar", "/help"])
    fixture.nodes["/toolbar"] = {"role": "toolbar", "children": ["/item"]}
    fixture.nodes["/item"] = {"role": "button"}
    fixture.nodes["/help"] = {"role": "link"}
    fixture.log = []
    fixture.alias = NAME
    fixture.connections = []
    fixture.order = "fifo"

    def answer(route, ref, interface, method, signature="", body=()):
        fixture.log.append((ref, method, body, route))
        if method == "GetId":
            return (fixture.identity,)
        if method == "GetNameOwner" and body == ("org.example.Browser",):
            return (fixture.alias,)
        return fixture.call(ref, interface, method, signature, body)

    def open_local(self):
        self.identity = fixture.identity
        self.connection = Connection(jeepney, lambda *a: answer("pipe", *a), order=fixture.order)
        fixture.connections.append(self.connection)
        return self

    def close(self, *args):
        self.connection = None

    monkeypatch.setattr(linux_ax._Bus, "__enter__", open_local)
    monkeypatch.setattr(linux_ax._Bus, "__exit__", close)
    monkeypatch.setattr(linux_ax._Bus, "call", lambda self, *a: answer("sync", *a))
    monkeypatch.delenv(linux_filmed.ATSPI_TRANSPORT_ENV, raising=False)
    return fixture


def walk(factory=linux_filmed._PipelinedViewportBus, reading=READING):
    return linux_filmed._web_area_identity(PID, reading, bus_factory=factory, url=URL)


def _probes(log):
    return Counter((ref, method, body) for ref, method, body, _ in log if method not in OWNER_PROBES)


def _owners(log):
    return Counter((ref, method, body) for ref, method, body, _ in log if method in OWNER_PROBES)


@pytest.mark.parametrize("deep", [False, True])
@pytest.mark.parametrize("order", ["fifo", "reverse"])
def test_same_probes_and_answer_as_the_serial_walk(bus, deep, order):
    if deep:
        bus.nodes = _deep_tree()
    bus.order = order
    reference = walk(linux_filmed._ViewportBus)
    serial, bus.log = bus.log, []
    assert walk() == reference
    assert _probes(bus.log) == _probes(serial)
    assert _owners(bus.log) == _owners(serial)
    # The bracket still closes the observation synchronously, after every node and the document read.
    assert [(m, r) for _, m, _, r in bus.log[-3:]] == [
        ("GetId", "sync"), ("GetNameOwner", "sync"), ("GetConnectionUnixProcessID", "sync")]
    # Application and top-level frame selection stay serial; every node below the window is pipelined.
    setup = (linux_ax._ROOT[1], "/app")
    walked = [e for e in bus.log if e[1] in {"GetState", "GetRoleName"}
              or (e[1] in {"Get", "GetChildren"} and e[0][1] not in setup)
              or (e[1] == "GetExtents" and e[0][1] != "/win")]
    assert walked and all(route == "pipe" for *_, route in walked)
    connection = bus.connections[-1]
    assert connection.max_in_flight <= linux_filmed._PipelinedViewportBus.window
    if deep:
        sync_calls = sum(route == "sync" for *_, route in bus.log)
        assert len(serial) > 700
        assert sync_calls + connection.stalls < len(serial) / 5


def test_round_trips_are_counted_against_a_negative_control(bus, monkeypatch):
    bus.nodes = _deep_tree()
    monkeypatch.setattr(linux_filmed._PipelinedViewportBus, "window", 1)
    assert walk() == walk(linux_filmed._ViewportBus)
    # With one request in flight every reply is a wait, as in the serial walk.
    connection = bus.connections[0]
    assert connection.stalls == connection.sends > 700


def test_matching_by_arrival_order_is_caught(bus, monkeypatch):
    """Negative control: a transport that ignores reply serials returns the wrong node's reply."""
    bus.nodes = _deep_tree()
    bus.order = "reverse"
    honest = pipeline.call_many

    def by_arrival(connection, requests, **kwargs):
        replies = honest(connection, requests, **kwargs)
        return replies[::-1] if len(set(map(repr, replies))) > 1 else replies

    monkeypatch.setattr(pipeline, "call_many", by_arrival)
    with pytest.raises(linux_filmed.LinuxFilmedRefusal):
        walk()


def test_same_web_area_found_with_out_of_order_replies(bus):
    bus.nodes = _deep_tree()
    bus.nodes["/n3"]["role"] = "document web"
    bus.nodes["/n3"]["state"] = 0  # hidden web area, not expanded and not a hit
    bus.nodes["/n3"]["children"] = ["/ghost"]
    bus.order = "reverse"
    assert walk() == walk(linux_filmed._ViewportBus)
    assert not any(ref[1] == "/ghost" for ref, *_ in bus.log)


@pytest.mark.parametrize("fault", ["owner", "pid", "bus", "gone", "timeout", "malformed"])
def test_final_check_witnesses_disconnect_or_change(bus, fault, monkeypatch):
    original = bus.call

    def drift(ref, interface, method, signature, body):
        if method == "GetAttributeValue":
            if fault == "pid":
                bus.pid += 1
            if fault == "bus":
                bus.identity = "different-bus"
        if any(m == "GetId" for _, m, _, _ in bus.log) and method == "GetNameOwner":
            if fault in ("gone", "timeout"):
                raise linux_ax.AXError("accessibility_timeout" if fault == "timeout"
                                       else "accessibility_reply_unavailable", "unavailable")
            if fault == "owner":
                return (":1.12",)
            if fault == "malformed":
                return (None,)
        return original(ref, interface, method, signature, body)

    monkeypatch.setattr(bus, "call", drift)
    with pytest.raises(linux_filmed.LinuxFilmedRefusal) as error:
        walk()
    assert error.value.code == "linux_web_area_unavailable"


@pytest.mark.parametrize("fault", ["cycle", "missing", "count", "badcount", "hugecount", "foreign",
                                   "duplicate", "defunct", "role", "extents", "outside", "two_webs",
                                   "cancel", "cancel_at_end", "depth", "nodes"])
def test_partial_or_invalid_observation_is_never_accepted(bus, fault, monkeypatch):
    original = bus.call
    if fault == "depth":
        chain = [f"/d{i}" for i in range(linux_ax._MAX_DEPTH + 1)]
        bus.nodes["/item"]["children"] = [chain[0]]
        for parent, child in itertools.pairwise(chain):
            bus.nodes[parent] = {"role": "panel", "children": [child]}
        bus.nodes[chain[-1]] = {"role": "panel"}
    if fault == "nodes":
        bus.nodes["/help"]["children"] = [f"/w{i}" for i in range(linux_ax._MAX_NODES)]
        for i in range(linux_ax._MAX_NODES):
            bus.nodes[f"/w{i}"] = {"role": "panel"}
    if fault == "two_webs":
        bus.nodes["/item"] = dict(bus.nodes["/web"], role="document web")

    def partial(ref, interface, method, signature, body):
        path = ref[1]
        if path == "/toolbar" and method == "GetChildren":
            if fault == "cycle":
                return ([(NAME, "/win")],)
            if fault == "count":
                return ([],)
            if fault == "foreign":
                return ([(":1.55", "/item")],)
            if fault == "missing":
                return ([(NAME, "/gone")],)
            if fault == "duplicate":
                return ([(NAME, "/item"), (NAME, "/item")],)
        if path == "/toolbar" and method == "Get" and fault == "duplicate":
            return (("i", 2),)
        if path == "/toolbar" and method == "Get" and fault in ("badcount", "hugecount"):
            return (("i", "2" if fault == "badcount" else linux_ax._MAX_NODES + 1),)
        if path == "/item" and method == "GetState" and fault == "defunct":
            return ([(1 << 6), 0],)
        if path == "/item" and method == "GetRoleName" and fault == "role":
            return ("",)
        if path == "/web" and method == "GetExtents":
            if fault == "extents":
                return ((0, 0, 0, 0),)
            if fault == "outside":
                return ((0, 0, 5000, 5000),)
        return original(ref, interface, method, signature, body)

    def stop():
        if fault in {"cancel", "cancel_at_end"} and any(
            m == ("GetRoleName" if fault == "cancel" else "GetAttributeValue") for _, m, _, _ in bus.log
        ):
            raise CoordinationError("cancelled")

    monkeypatch.setattr(bus, "call", partial)
    monkeypatch.setattr(linux_filmed, "checkpoint", stop)
    expected = CoordinationError if fault.startswith("cancel") else linux_filmed.LinuxFilmedRefusal
    with pytest.raises(expected) as error:
        walk()
    # The serial walk refuses the same fixture.
    bus.log = []
    with pytest.raises(expected) as serial:
        walk(linux_filmed._ViewportBus)
    if expected is linux_filmed.LinuxFilmedRefusal:
        assert error.value.code == serial.value.code
    if fault == "cancel":
        assert not any(m == "GetAttributeValue" for _, m, _, _ in bus.log)


def test_cancellation_stops_sending_mid_window(bus, monkeypatch):
    bus.nodes = _deep_tree()
    calls = itertools.count()

    def stop():
        if next(calls) == 40:
            raise CoordinationError("cancelled")

    monkeypatch.setattr(linux_filmed, "checkpoint", stop)
    with pytest.raises(CoordinationError):
        walk()
    sent = bus.connections[-1].sends
    assert 0 < sent < 100
    assert not any(m == "GetAttributeValue" for _, m, _, _ in bus.log)


@pytest.mark.parametrize("env", [None, "", "serial", "pipelined", "bogus", "PIPELINED"])
def test_default_transport_is_chosen_per_observation(bus, monkeypatch, env):
    if env is not None:
        monkeypatch.setenv(linux_filmed.ATSPI_TRANSPORT_ENV, env)
    if env in ("bogus", "PIPELINED"):
        with pytest.raises(linux_filmed.LinuxFilmedRefusal) as error:
            walk(None)
        assert error.value.code == "linux_web_area_unavailable"
        assert bus.log == []
        return
    assert walk(None) == ((NAME, "/web"), (100, 168, 1200, 812))
    piped = any(route == "pipe" for *_, route in bus.log)
    assert piped == (env == "pipelined")
    assert sum(m == "GetId" for _, m, _, _ in bus.log) == 1


@pytest.mark.parametrize(("basis", "injected"), [
    ("x11_isolated", linux_ax._Bus), ("x11_isolated", linux_filmed._ViewportBus),
    ("hyprland_ipc", None), ("hyprland_xwayland_verified", None),
])
def test_other_routes_ignore_the_transport_choice(bus, monkeypatch, basis, injected):
    monkeypatch.setenv(linux_filmed.ATSPI_TRANSPORT_ENV, "pipelined")
    assert walk(injected, replace(READING, basis=basis)) == ((NAME, "/web"), (100, 168, 1200, 812))
    assert not any(route == "pipe" for *_, route in bus.log)


@pytest.mark.parametrize("change", ["process", "page", "web_hidden"])
def test_new_observation_never_reuses_an_old_one(bus, monkeypatch, change):
    monkeypatch.setenv(linux_filmed.ATSPI_TRANSPORT_ENV, "pipelined")
    assert walk(None)
    first = bus.connections[-1]
    if change == "process":
        bus.pid += 1
    elif change == "page":
        bus.nodes["/web"]["doc_url"] = "https://other.test"
    else:
        bus.nodes["/web"]["state"] = 0
    with pytest.raises(linux_filmed.LinuxFilmedRefusal):
        walk(None)
    assert bus.connections[-1] is not first


def test_failed_batch_poisons_the_connection(bus, monkeypatch):
    original = bus.call
    monkeypatch.setattr(bus, "call", lambda ref, i, m, s, b: (_ for _ in ()).throw(
        linux_ax.AXError("accessibility_reply_unavailable", "x")) if m == "GetRoleName" else original(ref, i, m, s, b))
    with linux_filmed._PipelinedViewportBus() as reader:
        request = pipeline.Request((NAME, "/win"), linux_ax._ACCESSIBLE, "GetRoleName")
        with pytest.raises(linux_ax.AXError):
            reader.call_many([request])
        for retry in (lambda: reader.call_many([request]), lambda: reader.call(linux_ax._DBUS, "x", "GetId")):
            with pytest.raises(linux_ax.AXError):
                retry()
    with linux_filmed._PipelinedViewportBus() as fresh:
        assert fresh.call(linux_ax._DBUS, "org.freedesktop.DBus", "GetId") == (bus.identity,)


# --- the transport on its own ------------------------------------------------------------------


def _requests(n, method="GetRoleName"):
    return [pipeline.Request((NAME, f"/n{i}"), linux_ax._ACCESSIBLE, method) for i in range(n)]


def _serve(ref, interface, method, signature, body):
    return (ref[1],)


def _call(connection, requests, **kwargs):
    options = {"deadline": float("inf"), "timeout": 2.0}
    options.update(kwargs)
    return pipeline.call_many(connection, requests, **options)


@pytest.mark.parametrize("order", ["fifo", "reverse"])
@pytest.mark.parametrize("window", [1, 7, 32, 128])
def test_replies_return_in_request_order_within_the_window(jeepney, order, window):
    connection = Connection(jeepney, _serve, order=order)
    stats = pipeline.PipelineStats()
    replies = _call(connection, _requests(100), window=window, stats=stats)
    assert replies == [(f"/n{i}",) for i in range(100)]
    assert connection.max_in_flight == stats.max_in_flight == min(window, 100)
    assert stats.requests == 100 and stats.methods == Counter(GetRoleName=100)
    assert connection.stalls <= -(-100 // window) + 1


@pytest.mark.parametrize("window", [0, -1, 129, True, 2.0, None])
def test_window_outside_bound_refuses_before_sending(jeepney, window):
    connection = Connection(jeepney, _serve)
    with pytest.raises(linux_ax.AXError) as error:
        _call(connection, _requests(3), window=window)
    assert error.value.reason == "accessibility_unavailable" and connection.sends == 0


def _fault(jeepney, kind):
    j = jeepney.module

    def mangle(serial, message, reply):
        if serial != 3:
            return [reply]
        if kind == "error":
            return [j.new_error(message, "org.freedesktop.DBus.Error.UnknownObject")]
        if kind == "unknown_serial":
            message.header.serial = 999
            return [j.new_method_return(message, None, ("x",))]
        if kind == "duplicate":
            return [reply, reply]
        if kind == "empty":
            return [j.new_method_return(message, None, ())]
        if kind == "drop":
            return []
        if kind == "no_serial":
            reply.header.fields.pop(jeepney.fields.reply_serial)
            return [reply]
        if kind == "bool_serial":
            reply.header.fields[jeepney.fields.reply_serial] = True
            return [reply]
        raise AssertionError(kind)

    return mangle


@pytest.mark.parametrize("kind", ["error", "unknown_serial", "duplicate", "empty", "drop", "no_serial",
                                  "bool_serial"])
def test_any_bad_reply_fails_the_batch(jeepney, kind):
    connection = Connection(jeepney, _serve)
    connection.mangle = _fault(jeepney, kind)
    with pytest.raises(linux_ax.AXError) as error:
        _call(connection, _requests(10), window=4)
    assert error.value.reason == "accessibility_reply_unavailable"
    if kind == "error":
        assert getattr(error.value.__cause__, "name", None) == "org.freedesktop.DBus.Error.UnknownObject"


def test_signals_are_bounded(jeepney):
    j = jeepney.module
    signal = j.new_signal(j.DBusAddress("/org/freedesktop/DBus", interface="org.freedesktop.DBus"),
                          "NameAcquired", "s", (":1.1",))
    tolerated = Connection(jeepney, _serve)
    tolerated.extra = [signal] * pipeline.MAX_UNRELATED
    stats = pipeline.PipelineStats()
    assert _call(tolerated, _requests(3), stats=stats) == [("/n0",), ("/n1",), ("/n2",)]
    assert stats.unrelated == pipeline.MAX_UNRELATED
    flooded = Connection(jeepney, _serve)
    flooded.extra = [signal] * (pipeline.MAX_UNRELATED + 1)
    with pytest.raises(linux_ax.AXError):
        _call(flooded, _requests(3))


def test_an_unanswered_request_times_out_even_while_others_arrive(jeepney):
    clock = itertools.count(step=0.25)
    connection = Connection(jeepney, _serve)
    connection.mangle = _fault(jeepney, "drop")
    with pytest.raises(linux_ax.AXError) as error:
        _call(connection, _requests(200), window=4, timeout=2.0, clock=lambda: next(clock))
    assert error.value.reason == "accessibility_reply_unavailable"
    assert connection.sends < 200


def test_expired_deadline_sends_nothing(jeepney):
    connection = Connection(jeepney, _serve)
    with pytest.raises(linux_ax.AXError) as error:
        _call(connection, _requests(3), deadline=0.0, clock=lambda: 1.0)
    assert error.value.reason == "accessibility_timeout" and connection.sends == 0


def test_cancellation_propagates_unwrapped(jeepney):
    connection = Connection(jeepney, _serve)
    polls = itertools.count()

    def poll():
        if next(polls) == 5:
            raise CoordinationError("cancelled")

    with pytest.raises(CoordinationError):
        _call(connection, _requests(20), poll=poll)
    assert connection.sends == 5


@pytest.mark.parametrize("missing", ["outgoing_serial", "send", "receive"])
def test_a_connection_without_the_blocking_api_refuses(jeepney, missing):
    connection = Connection(jeepney, _serve)
    setattr(connection, missing, None)
    with pytest.raises(linux_ax.AXError) as error:
        _call(connection, _requests(2))
    assert error.value.reason == "accessibility_unavailable"


def test_missing_jeepney_refuses(monkeypatch):
    monkeypatch.setitem(sys.modules, "jeepney", None)
    with pytest.raises(linux_ax.AXError) as error:
        pipeline.call_many(object(), _requests(1), deadline=float("inf"), timeout=1.0)
    assert error.value.reason == "accessibility_unavailable"


def test_receive_failure_is_unavailable(jeepney):
    connection = Connection(jeepney, _serve)
    connection.receive = lambda *, timeout=None: (_ for _ in ()).throw(TimeoutError())
    with pytest.raises(linux_ax.AXError) as error:
        _call(connection, _requests(2))
    assert error.value.reason == "accessibility_reply_unavailable"


@pytest.mark.skipif(not REAL_JEEPNEY, reason="Jeepney is installed only on Linux")
def test_installed_jeepney_offers_the_blocking_surface():
    from jeepney.io import blocking
    from jeepney.low_level import HeaderFields, Message, MessageType, Parser

    assert "serial" in inspect.signature(blocking.DBusConnection.send).parameters
    assert "timeout" in inspect.signature(blocking.DBusConnection.receive).parameters
    assert "outgoing_serial" in inspect.getsource(blocking)
    # A reply parsed off the wire carries the request's serial where the transport looks for it.
    import jeepney

    call = jeepney.new_method_call(jeepney.DBusAddress("/p", bus_name=":1.9", interface="org.footwork.Test"), "M")
    call.header.serial = 41
    parser = Parser()
    parser.add_data(jeepney.new_method_return(call, "s", ("x",)).serialise(serial=7))
    reply = parser.get_next_message()
    assert isinstance(reply, Message)
    assert reply.header.message_type == MessageType.method_return
    assert reply.header.fields[HeaderFields.reply_serial] == 41
    assert jeepney.wrappers.unwrap_msg(reply) == ("x",)
