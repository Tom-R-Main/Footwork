"""Bracketing a unique D-Bus owner must never stand in for observing the viewport."""

from collections import Counter
from dataclasses import replace

import pytest
from jevdual import linux_ax, linux_filmed
from jevdual.coordination import CoordinationError

from tests.test_linux_scene_integration import _browser_nodes, _FakeAtspiBrowserBus

PID = 500
NAME = ":1.9"
FRAME = (100, 80, 1200, 900)
READING = linux_filmed._WindowReading(FRAME, FRAME, None, "x11_isolated", "start", ())
URL = "https://example.test/app"


@pytest.fixture
def bus(monkeypatch):
    fixture = _FakeAtspiBrowserBus(pid=PID, nodes=_browser_nodes())
    fixture.nodes["/win"]["children"].extend(["/toolbar", "/help"])
    fixture.nodes["/toolbar"] = {"role": "toolbar", "children": ["/item"]}
    fixture.nodes["/item"] = {"role": "button"}
    fixture.nodes["/help"] = {"role": "link"}
    fixture.log = []
    fixture.alias = NAME

    def open_local(self):
        self.identity = fixture.identity
        return self

    def local(self, ref, interface, method, signature="", body=()):
        fixture.log.append((ref, method, body))
        if method == "GetId":
            return (fixture.identity,)
        if method == "GetNameOwner" and body == ("org.example.Browser",):
            return (fixture.alias,)
        return fixture.call(ref, interface, method, signature, body)

    monkeypatch.setattr(linux_ax._Bus, "__enter__", open_local)
    monkeypatch.setattr(linux_ax._Bus, "call", local)
    return fixture


def walk(factory=linux_filmed._ViewportBus):
    return linux_filmed._web_area_identity(PID, READING, bus_factory=factory, url=URL)


def test_fresh_walk_has_identical_non_owner_probes(bus):
    reference = walk(linux_ax._Bus)
    control, bus.log = bus.log, []
    assert walk() == reference
    owner_probes = {"GetNameOwner", "GetConnectionUnixProcessID", "GetId"}
    assert [r for r in bus.log if r[1] not in owner_probes] == [
        r for r in control if r[1] not in owner_probes
    ]
    counts = Counter(r[1] for r in bus.log)
    assert counts["GetState"] == counts["GetRoleName"] == 5
    assert counts["GetNameOwner"] == 4  # registry, app, window and final connection check
    assert counts["GetConnectionUnixProcessID"] == 3
    assert [r[1] for r in bus.log[-3:]] == ["GetId", "GetNameOwner", "GetConnectionUnixProcessID"]
    bus.nodes["/web"]["doc_url"] = "https://another.test"
    with pytest.raises(linux_filmed.LinuxFilmedRefusal) as error:
        walk()
    assert error.value.code == "linux_url_mismatch"


@pytest.mark.parametrize("ref", [None, (NAME,), (NAME, "", 2), (NAME, 99), (NAME, "no-slash"),
                                 (NAME, "/" + "x" * 2048), (None, "/node")])
def test_every_child_path_is_validated(bus, ref):
    with linux_filmed._ViewportBus() as reader:
        reader.unique((NAME, "/first"), PID)
        with pytest.raises(linux_ax.AXError):
            reader.unique(ref, PID)


def test_alias_and_pid_must_be_checked_again(bus):
    with linux_filmed._ViewportBus() as reader:
        assert reader.unique([NAME, "/window"], PID) == (NAME, "/window")
        assert reader.unique(["org.example.Browser", "/item"], PID) == (NAME, "/item")
        bus.alias = ":1.81"
        for name, pid in (("org.example.Browser", PID), (NAME, PID + 1), (bus.alias, PID)):
            with pytest.raises(linux_ax.AXError):
                reader.unique((name, "/item"), pid)
        before = len(bus.log)
        assert reader.unique((NAME, "/other")) == (NAME, "/other")
        assert len(bus.log) == before + 1


def test_map_expires_even_on_exception(bus):
    reader = linux_filmed._ViewportBus()
    with pytest.raises(ValueError), reader:
        reader.unique((NAME, "/node"), PID)
        raise ValueError
    assert not reader._owners
    bus.pid += 1
    with reader, pytest.raises(linux_ax.AXError):
        reader.unique((NAME, "/node"), PID)


@pytest.mark.parametrize("fault", ["owner", "pid", "bus", "gone", "timeout", "malformed"])
def test_final_check_witnesses_disconnect_or_change(bus, fault, monkeypatch):
    original = bus.call

    def drift(ref, interface, method, signature, body):
        if method == "GetAttributeValue":
            if fault == "pid":
                bus.pid += 1
            if fault == "bus":
                bus.identity = "different-bus"
        if any(m == "GetId" for _, m, _ in bus.log) and method == "GetNameOwner":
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


@pytest.mark.parametrize("fault", ["cycle", "missing", "count", "cancel", "cancel_at_end", "foreign"])
def test_partial_observation_is_never_accepted(bus, fault, monkeypatch):
    original = bus.call

    def partial(ref, interface, method, signature, body):
        if ref[1] == "/toolbar" and method == "GetChildren":
            if fault == "cycle":
                return ([(NAME, "/win")],)
            if fault == "count":
                return ([],)
            if fault == "foreign":
                return ([(":1.55", "/item")],)
            if fault == "missing":
                return ([(NAME, "/gone")],)
        return original(ref, interface, method, signature, body)

    def stop():
        if fault in {"cancel", "cancel_at_end"} and any(
            m == ("GetRoleName" if fault == "cancel" else "GetAttributeValue") for _, m, _ in bus.log
        ):
            raise CoordinationError("cancelled")

    monkeypatch.setattr(bus, "call", partial)
    monkeypatch.setattr(linux_filmed, "checkpoint", stop)
    with pytest.raises(CoordinationError if fault.startswith("cancel") else linux_filmed.LinuxFilmedRefusal):
        walk()


@pytest.mark.parametrize(("basis", "injected", "bracketed"), [
    ("x11_isolated", None, True), ("x11_isolated", linux_ax._Bus, False),
    ("hyprland_ipc", None, False), ("hyprland_xwayland_verified", None, False),
])
def test_only_the_default_x11_browser_brackets_its_read(bus, basis, injected, bracketed):
    reading = replace(READING, basis=basis)
    assert linux_filmed._web_area_identity(PID, reading, bus_factory=injected, url=URL) == (
        (NAME, "/web"), (100, 168, 1200, 812)
    )
    assert sum(m == "GetId" for _, m, _ in bus.log) == int(bracketed)


@pytest.mark.parametrize("change", ["process", "page"])
def test_new_default_walk_never_reuses_an_old_observation(bus, change):
    assert walk(None)
    if change == "process":
        bus.pid += 1
    else:
        bus.nodes["/web"]["doc_url"] = "https://other.test"
    with pytest.raises(linux_filmed.LinuxFilmedRefusal):
        walk(None)
