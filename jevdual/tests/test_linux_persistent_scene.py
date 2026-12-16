"""A take-scoped scene session must only ever shorten a check the per-check walk would pass.

The simulated desktop answers every accessibility request over one blocking-connection double
per opened connection (real Jeepney messages when importable, else the shim from
``test_linux_atspi_pipeline``). Each reply becomes readable one round trip after its request, so
``stalls`` counts how often the client waited. The X11 window, scene state, hit test and process
incarnation are injected readers that count their calls.

Every fault is compared with the default path on the same world: the check runs again in an empty
context, where no session exists, and must give the same verdict. Transport faults on the held
connection are the exception by design: they fail closed with the walk's own refusal text.
"""

from __future__ import annotations

import asyncio
import contextvars
import dataclasses
import itertools
import threading
from collections import Counter, deque
from types import SimpleNamespace
from typing import Any

import pytest
from jevdual import linux_ax, linux_filmed, linux_pointer, linux_scene_session
from jevdual.coordination import CoordinationError

from tests.test_linux_atspi_pipeline import jeepney  # noqa: F401  (fixture)
from tests.test_linux_scene_integration import _browser_nodes

PID = 500
WID = 0x3A00007
NAME = ":1.9"
URL = "https://example.test/app"
WINDOW = (100, 80, 1200, 900)
CONTENT = (100, 168, 1200, 812)
POINT = (400.0, 500.0)
SHOWN = (1 << 25) | (1 << 30)
DISPLAY = linux_pointer.LogicalDisplay(0, "screen", 0.0, 0.0, 1920.0, 1080.0, 1.0, 1920, 1080)
LAYOUT = linux_filmed._display_layout_signature([DISPLAY])
FILMED = SimpleNamespace(
    window=WINDOW,
    content=CONTENT,
    linux_scene={
        "basis": "x11_isolated",
        "process_start": "start-1",
        "x11_desktop": 0,
        "display_layout": [list(item) for item in LAYOUT],
        "app_class": "google-chrome",
    },
)
FAILED = "org.freedesktop.DBus.Error.Failed"
EOF = object()


class Fault(Exception):
    def __init__(self, name: str) -> None:
        super().__init__(name)
        self.name = name


class World:
    """One simulated X11 desktop with a browser exposing a small AT-SPI tree."""

    def __init__(self, j) -> None:
        self.j = j
        self.nodes = _browser_nodes()
        self.nodes["/win"]["children"].extend(["/toolbar", "/help"])
        self.nodes["/toolbar"] = {"role": "toolbar", "children": ["/item"]}
        self.nodes["/item"] = {"role": "button"}
        self.nodes["/help"] = {"role": "link"}
        self.name = NAME
        self.owners: dict[str, int] = {NAME: PID, ":1.40": 4100, ":1.41": 4200}
        self.identity = "atspi-bus-1"
        self.start = "start-1"
        self.client = WINDOW
        self.displays = [DISPLAY]
        self.desktop = 0
        self.active = True
        self.hit: dict[str, Any] = {"window_id": WID, "pid": PID, "app_class": "google-chrome",
                                    "override_redirect": False}
        self.errors: dict[tuple[str, str], str] = {}  # (member, path) -> persistent D-Bus error name
        self.once: dict[str, Any] = {}  # member -> one-shot transport fault on the held connection
        self.signals: list[Any] = []
        self.connections: list[FakeConnection] = []
        self.matches: list[str] = []
        self.log: list[tuple] = []
        self.x11_calls = Counter()

    # -- X11 and process readers -------------------------------------------------------------
    def x11_window(self, pid, window_id):
        self.x11_calls["window"] += 1
        return linux_ax.WindowGeometry(linux_ax.Frame(*self.client))

    def x11_scene(self, pid, window_id):
        self.x11_calls["scene"] += 1
        return {"schema_version": 1, "viewable": True, "window_desktop": self.desktop, "current_desktop": self.desktop,
                "on_active_desktop": True, "active_window_id": WID if self.active else 0x99,
                "is_active": self.active, "app_class": "google-chrome"}

    def x11_displays(self):
        self.x11_calls["displays"] += 1
        return list(self.displays)

    def window_at(self, point):
        self.x11_calls["hit"] += 1
        return dict(self.hit)

    def process_start(self, pid):
        self.x11_calls["process"] += 1
        return self.start

    # -- accessibility bus ---------------------------------------------------------------------
    def serve(self, ref, interface, method, signature, body):
        self.log.append((ref, method, body))
        if (method, ref[1]) in self.errors:
            raise Fault(self.errors[(method, ref[1])])
        if ref == linux_ax._DBUS:
            if method == "GetId":
                return (self.identity,)
            if method == "AddMatch":
                self.matches.append(body[0])
                return ()
            if method == "GetNameOwner":
                if body[0] == "org.a11y.atspi.Registry":
                    return (":1.0",)
                if body[0] in self.owners:
                    return (body[0],)
                raise Fault("org.freedesktop.DBus.Error.NameHasNoOwner")
            if method == "GetConnectionUnixProcessID":
                if body[0] in self.owners:
                    return (self.owners[body[0]],)
                raise Fault("org.freedesktop.DBus.Error.NameHasNoOwner")
            raise Fault("org.freedesktop.DBus.Error.UnknownMethod")
        if ref[1] == linux_ax._ROOT[1]:
            # An exited browser leaves the registry with its name.
            node: dict[str, Any] = {"role": "desktop frame"}
            children = [(name, "/app" if name == self.name else linux_ax._ROOT[1])
                        for name in sorted(self.owners)]
        else:
            if ref[0] != self.name:
                raise Fault("org.freedesktop.DBus.Error.ServiceUnknown")
            if ref[1] not in self.nodes:
                raise Fault("org.freedesktop.DBus.Error.UnknownObject")
            node = self.nodes[ref[1]]
            children = [(self.name, child) for child in node.get("children", ())]
        if method == "Get" and body == (linux_ax._ACCESSIBLE, "ChildCount"):
            return (("i", len(children)),)
        if method == "GetChildren":
            return (children,)
        if method == "GetRoleName":
            return (node.get("role", "desktop"),)
        if method == "GetExtents":
            return (node["frame"],)
        if method == "GetState":
            return ([node.get("state", SHOWN) & 0xFFFFFFFF, node.get("state", SHOWN) >> 32],)
        if method == "GetAttributeValue" and body == ("DocURL",):
            if "doc_url" in node:
                return (node["doc_url"],)
            raise Fault("org.freedesktop.DBus.Error.UnknownMethod")
        raise Fault("org.freedesktop.DBus.Error.UnknownMethod")

    def signal(self, sender, path, interface, member, body=()):
        module = self.j.module
        message = module.new_signal(module.DBusAddress(path, interface=interface), member, None, body)
        f = self.j.fields
        message.header.fields.update({f.sender: sender, f.path: path, f.interface: interface, f.member: member})
        self.signals.append(message)


class FakeConnection:
    """Blocking-connection double: replies become readable one round trip after their request."""

    def __init__(self, world: World) -> None:
        self.world = world
        self.j = world.j
        self.outgoing_serial = itertools.count(start=1)
        self.inbox: deque = deque()
        self.now = 0.0
        self.stalls = self.sends = 0
        self.closed = False
        world.connections.append(self)

    def send(self, message, serial=None):
        if self.closed:
            raise OSError("the connection is closed")
        module, f = self.j.module, self.j.fields
        message.header.serial = serial
        fields = message.header.fields
        member = fields[f.member]
        self.sends += 1
        for pending in self.world.signals:
            self.inbox.append((self.now, pending))
        self.world.signals = []
        try:
            body = self.world.serve((fields[f.destination], fields[f.path]), fields.get(f.interface), member,
                                    fields.get(f.signature, ""), tuple(message.body))
            reply = module.new_method_return(message, None, body)
        except Fault as fault:
            reply = module.new_error(message, fault.name)
        fault = self.world.once.pop(member, None)
        if fault == "malformed":
            reply = module.new_method_return(message, None, ())
        elif fault == "unsolicited":
            reply.header.fields[f.reply_serial] = serial + 1000
        elif fault == "error":
            reply = module.new_error(message, FAILED)
        if fault == "eof":
            self.inbox.append((self.now + 1.0, EOF))
        elif fault != "lost":
            self.inbox.append((self.now + 1.0, reply))

    def receive(self, *, timeout=None):
        assert timeout is not None and timeout > 0
        if not self.inbox:
            raise TimeoutError("no reply")
        ready, message = self.inbox[0]
        if ready > self.now:
            self.stalls += 1
            self.now = ready
        self.inbox.popleft()
        if message is EOF:
            raise EOFError("the accessibility bus closed")
        return message

    def send_and_get_reply(self, message, *, timeout=None):
        """Jeepney's own blocking call: other messages go to its filters and are dropped here."""
        types, f = self.j.types, self.j.fields
        serial = next(self.outgoing_serial)
        self.send(message, serial=serial)
        while True:
            reply = self.receive(timeout=timeout or 1.0)
            if (reply.header.message_type in (types.method_return, types.error)
                    and reply.header.fields.get(f.reply_serial) == serial):
                return reply

    def close(self):
        self.closed = True



@pytest.fixture
def world(monkeypatch, jeepney):  # noqa: F811
    desktop = World(jeepney)

    def open_local(self):
        self.connection = FakeConnection(desktop)
        self.identity = self.call(linux_ax._DBUS, "org.freedesktop.DBus", "GetId")[0]
        return self

    def close(self, *_args):
        if self.connection is not None:
            self.connection.close()
            self.connection = None

    monkeypatch.setattr(linux_ax._Bus, "__enter__", open_local)
    monkeypatch.setattr(linux_ax._Bus, "__exit__", close)
    monkeypatch.setattr(linux_pointer, "hyprland_socket_path", lambda env=None: None)
    for name in (linux_filmed.ATSPI_TRANSPORT_ENV, linux_scene_session.SCENE_SESSION_ENV):
        monkeypatch.delenv(name, raising=False)
    return desktop


def check(world: World, *, delivered: bool = False, url: str | None = URL, point=POINT):
    return linux_filmed.linux_filmed_scene_change(
        PID, WID, FILMED, mode="browser", url=url, point=point, delivered=delivered,
        x11_window_fn=world.x11_window, x11_displays_fn=world.x11_displays, x11_scene_fn=world.x11_scene,
        x11_window_at_fn=world.window_at, process_start_fn=world.process_start,
    )


def outside(fn, *args, **kwargs):
    """Run in an empty context on this thread, where no session is entered."""
    return contextvars.Context().run(fn, *args, **kwargs)


def session(**kwargs):
    return linux_scene_session.linux_scene_session(enabled=True, x11_helper=False, **kwargs)


def waits(world: World) -> int:
    return sum(c.stalls for c in world.connections)


# -- the measured reduction ------------------------------------------------------------------------

CHECKS = 60


def _sixty(world: World) -> tuple[int, int]:
    opens, stalls = len(world.connections), waits(world)
    for index in range(CHECKS):
        assert check(world, delivered=index % 2 == 1) is None
    return len(world.connections) - opens, waits(world) - stalls


def test_sixty_checks_open_once_and_wait_far_less(world, capsys):
    default_opens, default_waits = _sixty(world)
    with session(revalidate_every=CHECKS) as scene:
        session_opens, session_waits = _sixty(world)
        stats = scene.stats
    assert (default_opens, session_opens) == (CHECKS, 1)
    assert stats.full_walks == 1 and stats.leaf_passes == CHECKS - 1 and stats.pins == 1
    reduction = 1 - session_waits / default_waits
    assert reduction > 0.8, (default_waits, session_waits)
    # The X11 and process readers stay fresh on every check: one of each per check, in both paths.
    assert world.x11_calls == Counter(window=2 * CHECKS, scene=2 * CHECKS, displays=2 * CHECKS,
                                      hit=2 * CHECKS, process=2 * CHECKS)
    with capsys.disabled():
        print(f"\n60 checks: opens {default_opens} -> {session_opens}; waits {default_waits} -> "
              f"{session_waits} ({reduction:.1%} fewer); leaf batches {stats.pipeline.batches}")


def test_default_revalidation_bounds_the_pin(world, capsys):
    _, default_waits = _sixty(world)
    with session() as scene:
        _, session_waits = _sixty(world)
        stats = scene.stats
    every = linux_scene_session.DEFAULT_REVALIDATE_EVERY
    assert stats.full_walks == -(-CHECKS // (every + 1))
    assert stats.dropped["revalidate"] == stats.full_walks - 1
    assert 1 - session_waits / default_waits > 0.8
    with capsys.disabled():
        print(f"\n60 checks, revalidate every {every}: waits {default_waits} -> {session_waits} "
              f"({1 - session_waits / default_waits:.1%} fewer), walks {stats.full_walks}")


def test_session_answers_match_the_default_walk(world):
    with session() as scene:
        for delivered in (False, True, False):
            assert check(world, delivered=delivered) == outside(check, world, delivered=delivered) is None
        assert scene.pin is not None
        assert (scene.pin.bus_unique_name, scene.pin.accessible_object_path, scene.pin.frame_path) == (
            NAME, "/web", "/win")
        assert scene.pin.web_rect == CONTENT and scene.pin.doc_url_supported
        rect = scene.web_area(PID, WID, _reading(world), url=URL)
    assert rect == CONTENT
    # NameOwnerChanged for the browser and any event on the pinned leaf and frame are subscribed.
    assert any("NameOwnerChanged" in rule and f"arg0='{NAME}'" in rule for rule in world.matches)
    assert any("path='/web'" in rule for rule in world.matches)
    assert any("path='/win'" in rule for rule in world.matches)


def _reading(world: World):
    return linux_filmed._read_window_once(
        PID, WID, x11_window_fn=world.x11_window, x11_displays_fn=world.x11_displays,
        x11_scene_fn=world.x11_scene, process_start_fn=world.process_start,
    )


# -- every fault refuses as the default path does ------------------------------------------------


def _set_web(world, **changes):
    world.nodes["/web"].update(changes)


FAULTS: dict[str, Any] = {
    "window_moved": lambda w: setattr(w, "client", (110, 80, 1200, 900)),
    "window_resized": lambda w: setattr(w, "client", (100, 80, 1180, 900)),
    "window_unfocused": lambda w: setattr(w, "active", False),
    "window_covered": lambda w: w.hit.update(window_id=0x4400001, pid=777, app_class="xterm"),
    "override_redirect": lambda w: w.hit.update(window_id=0x4400002, pid=None, override_redirect=True),
    "x11_desktop": lambda w: setattr(w, "desktop", 1),
    "display_layout": lambda w: setattr(w, "displays", [linux_pointer.LogicalDisplay(
        0, "screen", 0.0, 0.0, 2560.0, 1440.0, 1.0, 2560, 1440)]),
    "leaf_moved": lambda w: _set_web(w, frame=(100, 200, 1200, 780)),
    "leaf_resized": lambda w: _set_web(w, frame=(100, 168, 1000, 812)),
    "leaf_defunct": lambda w: _set_web(w, state=SHOWN | (1 << 6)),
    "leaf_stale": lambda w: _set_web(w, state=SHOWN | (1 << 27)),
    "leaf_hidden": lambda w: _set_web(w, state=1 << 30),
    "leaf_not_visible": lambda w: _set_web(w, state=1 << 25),
    "url_changed": lambda w: _set_web(w, doc_url="https://example.test/other"),
    "process_incarnation": lambda w: setattr(w, "start", "start-2"),
    "pid_reused_on_bus": lambda w: w.owners.update({NAME: 9999}),
    "name_gone": lambda w: w.owners.pop(NAME),
    "bus_restarted": lambda w: setattr(w, "identity", "atspi-bus-2"),
    "frame_moved": lambda w: w.nodes["/win"].update(frame=(300, 80, 1200, 900)),
    "frame_defunct": lambda w: w.nodes["/win"].update(state=SHOWN | (1 << 6)),
    "frame_stale": lambda w: w.nodes["/win"].update(state=SHOWN | (1 << 27)),
    "persistent_error_reply": lambda w: w.errors.update({("GetState", "/web"): FAILED}),
}


@pytest.mark.parametrize("delivered", [False, True])
@pytest.mark.parametrize("fault", sorted(FAULTS))
def test_every_fault_gives_the_default_verdict(world, fault, delivered):
    with session() as scene:
        assert check(world, delivered=delivered) is None
        assert check(world, delivered=delivered) is None
        assert scene.pin is not None and scene.stats.leaf_passes == 1
        FAULTS[fault](world)
        calls = Counter(world.x11_calls)
        verdict = check(world, delivered=delivered)
        assert world.x11_calls["window"] == calls["window"] + 1
        expected = outside(check, world, delivered=delivered)
        assert verdict == expected
        if fault in ("url_changed", "window_unfocused") and delivered:
            assert verdict is None  # a delivered check asks neither address nor focus, in either path
        elif fault == "bus_restarted":
            # The held connection no longer names the bus: a new one is opened, as a fresh check would.
            assert verdict is None and scene.stats.opens == 2 and scene.stats.dropped["bus_changed"] == 1
        else:
            assert verdict is not None, fault
        if verdict == TRANSPORT:
            assert scene.pin is None and not scene.connected and scene.stats.full_walks == 1
        elif verdict is not None and not verdict.startswith(("linux_window_unfocused", "linux_point_covered",
                                                           "linux_scene_changed: window",
                                                           "linux_window_identity_lost",
                                                           "linux_workspace_changed",
                                                           "linux_monitor_layout_changed")):
            # The leaf itself disagreed: the pin was dropped and the same check walked again. A walk
            # that succeeds re-pins what it found (a moved leaf), which the caller still refuses.
            assert scene.stats.full_walks == 2 and sum(scene.stats.dropped.values()) >= 1
            assert scene.pin is None or scene.pin.web_rect != CONTENT
        # A refusal never leaves a stale pin answering: the next check proves the leaf again.
        assert check(world, delivered=delivered) == outside(check, world, delivered=delivered) == verdict


def test_window_faults_are_read_fresh_while_the_leaf_stays_pinned(world):
    with session() as scene:
        assert check(world) is None
        for fault in ("window_unfocused", "window_covered", "override_redirect"):
            saved = (world.active, dict(world.hit))
            FAULTS[fault](world)
            assert check(world) is not None
            world.active, world.hit = saved
            assert check(world) is None
        assert scene.stats.full_walks == 1 and scene.stats.opens == 1


def test_url_change_refuses_with_the_walks_text(world):
    with session() as scene:
        assert check(world) is None
        FAULTS["url_changed"](world)
        assert check(world) == "linux_url_mismatch: AT-SPI DocURL differs from the session page"
        assert scene.pin is None and scene.stats.dropped["doc_url_changed"] == 1


@pytest.mark.parametrize("bit", [1 << 6, 1 << 27], ids=["defunct", "stale"])
def test_pinned_frame_defunct_or_stale_falls_back_and_refuses_lost_identity(world, bit):
    """If /win turns DEFUNCT or STALE after pinning, the fast leaf drops and refuses like the walk."""
    with session() as scene:
        assert check(world) is None and check(world) is None
        assert scene.pin is not None and scene.stats.leaf_passes == 1
        world.nodes["/win"]["state"] = SHOWN | bit
        verdict = check(world)
        expected = outside(check, world)
        assert verdict == expected
        assert verdict is not None and "lost_identity" in verdict
        assert scene.pin is None
        assert scene.stats.full_walks == 2 and scene.stats.dropped["leaf_invalid_lost_identity"] == 1


def test_object_gone_walks_again_on_a_new_connection(world):
    """A navigation replaces the document object: the walk, not the pin, decides."""
    with session() as scene:
        assert check(world) is None and check(world) is None
        world.nodes["/web2"] = dict(world.nodes.pop("/web"))
        world.nodes["/win"]["children"][0] = "/web2"
        verdict = check(world)
        assert verdict == outside(check, world) is None
        assert scene.stats.dropped["object_gone"] == 1 and scene.stats.opens == 2
        assert scene.pin is not None and scene.pin.accessible_object_path == "/web2"


def test_browser_reconnecting_under_a_new_name_walks_again(world):
    with session() as scene:
        assert check(world) is None and check(world) is None
        world.owners = {":1.77": PID, ":1.40": 4100}
        world.name = ":1.77"
        assert check(world) == outside(check, world) is None
        assert scene.pin is not None and scene.pin.bus_unique_name == ":1.77"


def test_a_second_visible_web_area_is_found_by_the_next_revalidation(world):
    """Known limit (PSS2): a sibling web area that leaves the pinned leaf unchanged is not seen by
    a leaf probe. The walk refuses it as ambiguous; the session refuses it at its next walk."""
    with session(revalidate_every=3) as scene:
        assert check(world) is None
        world.nodes["/side"] = {"role": "document web", "frame": (900, 168, 300, 400), "state": SHOWN}
        world.nodes["/win"]["children"].append("/side")
        expected = outside(check, world)
        assert expected.startswith("linux_web_area_ambiguous")
        verdicts = [check(world) for _ in range(4)]
        assert verdicts[:3] == [None, None, None]
        assert verdicts[3] == expected
        assert scene.stats.dropped["revalidate"] == 1


# -- invalidation signals --------------------------------------------------------------------------


@pytest.mark.parametrize(("sender", "path", "interface", "member", "body", "invalidates"), [
    ("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "NameOwnerChanged",
     (NAME, NAME, ""), "name_owner_changed"),
    ("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "NameOwnerChanged",
     (":1.40", ":1.40", ""), None),
    (NAME, "/web", "org.a11y.atspi.Event.Object", "BoundsChanged", (), "event_BoundsChanged"),
    (NAME, "/web", "org.a11y.atspi.Event.Object", "StateChanged", ("showing", 0, 0), "event_StateChanged"),
    (NAME, "/web", "org.a11y.atspi.Event.Document", "LoadComplete", (), "event_LoadComplete"),
    (NAME, "/win", "org.a11y.atspi.Event.Window", "Deactivate", (), "event_Deactivate"),
    (NAME, "/item", "org.a11y.atspi.Event.Object", "StateChanged", ("focused", 1, 0), None),
    (":1.40", "/web", "org.a11y.atspi.Event.Object", "BoundsChanged", (), None),
])
def test_invalidation_signal_between_checks_forces_a_walk(world, sender, path, interface, member, body,
                                                          invalidates):
    with session() as scene:
        assert check(world) is None and check(world) is None
        world.signal(sender, path, interface, member, body)
        assert check(world) is None
        assert scene.stats.signals >= 1
        if invalidates:
            assert scene.stats.dropped[invalidates] == 1 and scene.stats.full_walks == 2
        else:
            assert scene.stats.full_walks == 1 and scene.stats.leaf_passes == 2
        assert scene.pin is not None and scene.stats.opens == 1


def test_signal_announcing_a_real_change_refuses_as_the_walk_does(world):
    with session() as scene:
        assert check(world) is None and check(world) is None
        world.owners.pop(NAME)
        world.signal("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                     "NameOwnerChanged", (NAME, NAME, ""))
        verdict = check(world)
        assert verdict == outside(check, world)
        assert verdict.startswith("linux_web_area_unavailable: expected 1 AT-SPI application")
        assert scene.pin is None


# -- transport faults fail closed ----------------------------------------------------------------

TRANSPORT = "linux_web_area_unavailable: AT-SPI web area query failed (accessibility_reply_unavailable)"


@pytest.mark.parametrize("fault", ["error", "eof", "malformed", "unsolicited", "lost"])
@pytest.mark.parametrize("member", ["GetId", "GetConnectionUnixProcessID", "GetState", "GetExtents"])
def test_transport_fault_on_the_held_connection_fails_closed(world, fault, member):
    with session() as scene:
        assert check(world) is None and check(world) is None
        held = world.connections[-1]
        world.once[member] = fault
        assert check(world) == TRANSPORT
        assert held.closed and not scene.connected and scene.pin is None
        assert scene.stats.transport_refusals == 1 and scene.stats.full_walks == 1
        # Nothing is retried in that check; the next one opens a new connection and walks.
        assert check(world) is None
        assert scene.stats.opens == 2 and scene.stats.full_walks == 2 and scene.pin is not None


def test_transport_fault_during_the_walk_refuses_like_the_default_walk(world):
    with session() as scene:
        world.once["GetRoleName"] = "eof"
        verdict = check(world)
        world.once["GetRoleName"] = "eof"
        assert verdict == outside(check, world) == TRANSPORT
        assert not scene.connected and scene.pin is None
        assert check(world) is None and scene.stats.opens == 2


@pytest.mark.parametrize("error", [CoordinationError("cancelled"), asyncio.CancelledError()])
@pytest.mark.parametrize("stage", ["leaf", "walk"])
def test_cancellation_propagates_and_closes_the_connection(world, monkeypatch, error, stage):
    with session() as scene:
        if stage == "leaf":
            assert check(world) is None
        held = len(world.connections)
        polls = itertools.count()
        original = linux_filmed.checkpoint

        def stop():
            if next(polls) == 3:
                raise error

        monkeypatch.setattr(linux_filmed, "checkpoint", stop)
        with pytest.raises(type(error)):
            check(world)
        monkeypatch.setattr(linux_filmed, "checkpoint", original)
        assert len(world.connections) == held + (stage == "walk")
        assert all(c.closed for c in world.connections)
        assert not scene.connected and scene.pin is None
        assert check(world) is None and scene.connected and scene.pin is not None


# -- lifecycle and scope ---------------------------------------------------------------------------


def test_exit_closes_the_connection_and_restores_per_check_walks(world):
    with session() as scene:
        assert check(world) is None and check(world) is None
        held = world.connections[-1]
    assert held.closed and not scene.connected and scene.pin is None
    assert linux_filmed._SCENE_SESSION.get() is None and not scene.usable()
    opens = len(world.connections)
    assert check(world) is None and check(world) is None
    assert len(world.connections) == opens + 2 and all(c.closed for c in world.connections)
    with pytest.raises(linux_filmed.LinuxFilmedRefusal):
        scene.web_area(PID, WID, _reading(world), url=URL)
    with pytest.raises(RuntimeError):
        scene.__enter__()


async def test_asyncio_to_thread_hits_active_session(world):
    """BrowserBridge._scene dispatches via asyncio.to_thread; it must hit the active session."""
    with session(revalidate_every=20) as scene:
        for index in range(10):
            assert await asyncio.to_thread(check, world, delivered=index % 2 == 1) is None
        stats = scene.stats
    assert len(world.connections) == 1 and world.connections[0].closed
    assert stats.opens == 1 and stats.full_walks == 1 and stats.leaf_passes == 9


def test_concurrent_two_thread_checks_serialize_safely(world):
    """Two threads sharing one session serialize bus I/O without races or extra opens."""
    with session(revalidate_every=50) as scene:
        assert check(world) is None
        conn = world.connections[0]
        in_flight = 0
        max_in_flight = 0
        guard = threading.Lock()
        real_send = conn.send

        def checked_send(message, serial=None):
            nonlocal in_flight, max_in_flight
            with guard:
                in_flight += 1
                max_in_flight = max(max_in_flight, in_flight)
            try:
                return real_send(message, serial=serial)
            finally:
                with guard:
                    in_flight -= 1

        conn.send = checked_send
        copied = contextvars.copy_context()
        errors: list[BaseException] = []

        def run_copied():
            try:
                for i in range(15):
                    assert copied.run(check, world, delivered=i % 2 == 1) is None
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)

        def run_bound():
            try:
                with scene.bind():
                    for i in range(15):
                        assert check(world, delivered=i % 2 == 0) is None
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)

        t1 = threading.Thread(target=run_copied)
        t2 = threading.Thread(target=run_bound)
        t1.start()
        t2.start()
        t1.join()
        t2.join()
        assert not errors
        assert max_in_flight == 1
        assert len(world.connections) == 1
        assert scene.stats.opens == 1 and scene.stats.full_walks == 1 and scene.stats.leaf_passes == 30

    # After exit, copied contexts and stale references refuse / fall back to per-check walks.
    opens = len(world.connections)
    assert copied.run(check, world) is None
    assert len(world.connections) == opens + 1 and world.connections[-1].closed
    with pytest.raises(linux_filmed.LinuxFilmedRefusal), scene.bind():
        pass


def test_bind_shares_session_across_fresh_contexts(world):
    """Fresh per-command contexts (as in _warm_worker.invoke) reuse one open session via bind()."""
    with session(revalidate_every=20) as scene:
        for i in range(5):
            def run_command(idx=i):
                with scene.bind():
                    assert check(world, delivered=idx % 2 == 1) is None
                assert linux_filmed._SCENE_SESSION.get() is None

            contextvars.Context().run(run_command)
        assert len(world.connections) == 1
        assert scene.stats.opens == 1 and scene.stats.full_walks == 1 and scene.stats.leaf_passes == 4


def test_explicit_readers_and_other_bases_bypass_the_session(world):
    with session() as scene:
        calls = []
        verdict = linux_filmed.linux_filmed_scene_change(
            PID, WID, FILMED, mode="browser", url=URL, point=POINT,
            x11_window_fn=world.x11_window, x11_displays_fn=world.x11_displays, x11_scene_fn=world.x11_scene,
            x11_window_at_fn=world.window_at, process_start_fn=world.process_start,
            web_area_fn=lambda pid, reading: calls.append(pid) or CONTENT,
        )
        assert verdict is None and calls == [PID]
        assert not scene.connected and scene.stats.full_walks == 0


def test_disabled_and_flag(world, monkeypatch):
    with linux_scene_session.linux_scene_session(enabled=False) as scene:
        assert scene is None and linux_filmed._SCENE_SESSION.get() is None
        assert check(world) is None
    monkeypatch.setenv(linux_scene_session.SCENE_SESSION_ENV, "0")
    with linux_scene_session.linux_scene_session(x11_helper=False) as scene:
        assert scene is None
    monkeypatch.setenv(linux_scene_session.SCENE_SESSION_ENV, "1")
    with linux_scene_session.linux_scene_session(x11_helper=False) as scene:
        assert scene is not None and linux_scene_session.active_scene_session() is scene
    for value in ("yes", "2", "true"):
        monkeypatch.setenv(linux_scene_session.SCENE_SESSION_ENV, value)
        with pytest.raises(linux_filmed.LinuxFilmedRefusal) as error, linux_scene_session.linux_scene_session():
            pass
        assert error.value.code == "linux_web_area_unavailable"
    with pytest.raises(ValueError):
        linux_scene_session.PersistentLinuxSceneSession(revalidate_every=0)


def test_session_enters_the_persistent_x11_helper_once(world, monkeypatch):
    entered: list[str] = []

    class Helper:
        def __enter__(self):
            entered.append("enter")
            return self

        def __exit__(self, *_args):
            entered.append("exit")

    monkeypatch.setattr(linux_ax, "x11_window_context", lambda: Helper())
    monkeypatch.setattr(linux_ax, "_active_x11_helper", lambda: None)
    with linux_scene_session.linux_scene_session(enabled=True):
        assert entered == ["enter"]
    assert entered == ["enter", "exit"]
    monkeypatch.setattr(linux_ax, "_active_x11_helper", lambda: object())
    with linux_scene_session.linux_scene_session(enabled=True):
        pass
    assert entered == ["enter", "exit"]


@pytest.mark.parametrize(("field", "value", "reason"), [
    ("process_start", "start-2", "process_start"),
    ("display_layout", (), "display_layout"),
    ("x11_desktop", 3, "x11_desktop"),
    ("window", (100, 80, 1201, 900), "window"),
    ("client", (100, 80, 1200, 901), "window"),
    ("decorated", (96, 56, 1208, 928), "window"),
])
def test_a_changed_reading_never_reuses_the_pin(world, field, value, reason):
    """Callers that skip the recorded-scene comparisons still cannot reuse a pin across a change."""
    with session() as scene:
        reading = _reading(world)
        assert scene.web_area(PID, WID, reading, url=URL) == CONTENT
        assert scene.web_area(PID, WID, reading, url=URL) == CONTENT
        changed = dataclasses.replace(reading, **{field: value})
        scene.web_area(PID, WID, changed, url=URL)
        assert scene.stats.dropped[reason] == 1 and scene.stats.full_walks == 2
    with session() as scene:
        scene.web_area(PID, WID, reading, url=URL)
        scene.web_area(PID, WID + 1, reading, url=URL)
        assert scene.stats.dropped["identity"] == 1 and scene.stats.full_walks == 2
