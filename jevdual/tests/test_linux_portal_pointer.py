"""Contract tests for GNOME/KDE Wayland RemoteDesktop portal poster (FW-L4)."""

from __future__ import annotations

import os
import stat
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from jevdual import coordination, drag, linux_pointer, linux_portal_pointer, pointer_trace
from jevdual.linux_portal_pointer import (
    BTN_LEFT,
    KEY_ESC,
    PortalEisUnavailable,
    PortalGrantRevoked,
    PortalOutputMappingError,
    PortalRemoteDesktopPoster,
    PortalRequestCancelled,
    PortalSessionInfo,
    PortalStream,
    RedactedToken,
    load_restore_token,
    save_restore_token,
)


class _FakeEisTransport:
    def __init__(self, fd: int) -> None:
        self.fd = fd
        self.events: list[tuple] = []
        self.closed = False

    def motion_absolute(self, x: float, y: float) -> None:
        self.events.append(("motion", x, y))

    def button(self, button: int, pressed: bool) -> None:
        self.events.append(("button", button, pressed))

    def key(self, keycode: int, pressed: bool) -> None:
        self.events.append(("key", keycode, pressed))

    def close(self) -> None:
        self.closed = True


class _FakePortalClient:
    def __init__(self, *, eis_supported: bool = True, rotated_token: str | None = None) -> None:
        self.eis_supported = eis_supported
        self.rotated_token = rotated_token
        self.calls: list[tuple] = []
        self.closed = False
        self.fail_button_release = False

    def create_session(self) -> str:
        self.calls.append(("create_session",))
        return "/org/freedesktop/portal/desktop/session/1_42/fws_test"

    def select_devices(
        self, session_handle: str, *, restore_token: RedactedToken | None = None, persist_mode: int = 2
    ) -> None:
        self.calls.append(("select_devices", session_handle, restore_token is not None, persist_mode))

    def start(self, session_handle: str, *, parent_window: str = "") -> PortalSessionInfo:
        self.calls.append(("start", session_handle))
        tok = RedactedToken(self.rotated_token) if self.rotated_token else None
        return PortalSessionInfo(session_handle=session_handle, devices=3, stream_node_id=77, restore_token=tok)

    def connect_to_eis(self, session_handle: str) -> int:
        self.calls.append(("connect_to_eis", session_handle))
        if not self.eis_supported:
            raise PortalEisUnavailable("EIS not supported by this portal version")
        return 99

    def notify_pointer_motion_absolute(
        self, session_handle: str, stream_node_id: int, x: float, y: float
    ) -> None:
        self.calls.append(("dbus_motion", stream_node_id, x, y))

    def notify_pointer_button(self, session_handle: str, button: int, state: int) -> None:
        if self.fail_button_release and state == 0:
            raise OSError("D-Bus session disconnected on release")
        self.calls.append(("dbus_button", button, state))

    def notify_keyboard_keycode(self, session_handle: str, keycode: int, state: int) -> None:
        self.calls.append(("dbus_key", keycode, state))

    def close_session(self, session_handle: str) -> None:
        self.calls.append(("close_session", session_handle))
        self.closed = True


class _FakeClock:
    def __init__(self) -> None:
        self.t = 0.0

    def now(self) -> float:
        return self.t

    def sleep_until(self, target: float) -> None:
        self.t = max(self.t, target)


def test_portal_primary_connect_to_eis_libei_path_and_token_redaction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret_before = "TOP_SECRET_RESTORE_TOKEN_OLD_999"
    secret_after = "TOP_SECRET_RESTORE_TOKEN_NEW_888"
    tok_path = tmp_path / "rd-token.json"
    save_restore_token(tok_path, RedactedToken(secret_before))
    assert (stat.S_IMODE(os.stat(tok_path).st_mode) & 0o077) == 0

    # RedactedToken never leaks in repr or str
    loaded = load_restore_token(tok_path)
    assert loaded is not None
    assert secret_before not in repr(loaded) and secret_before not in str(loaded)

    portal = _FakePortalClient(eis_supported=True, rotated_token=secret_after)
    eis_holder: list[_FakeEisTransport] = []

    def make_eis(fd: int) -> _FakeEisTransport:
        t = _FakeEisTransport(fd)
        eis_holder.append(t)
        return t

    extent = linux_pointer.DesktopExtent(0.0, 0.0, 2048.0, 1152.0)
    poster = PortalRemoteDesktopPoster(portal=portal, eis_factory=make_eis, extent=extent, token_path=tok_path)
    assert poster.transport_mode == "eis"
    assert "ConnectToEIS/libei" in poster.posted_basis
    # Rotated token persisted atomically with 0600
    rotated = load_restore_token(tok_path)
    assert rotated is not None and rotated.reveal() == secret_after

    # Trace + drag via EIS
    monkeypatch.setattr(pointer_trace.sys, "platform", "linux")
    monkeypatch.setattr(
        linux_pointer,
        "linux_display_geometry",
        lambda: [{"id": 0, "name": "DP-1", "bounds": [0.0, 0.0, 2048.0, 1152.0], "backing_scale": 1.25}],
    )
    trace_file = tmp_path / "trace.jsonl"
    filmed = SimpleNamespace(trace_path=str(trace_file), window=(0, 0, 2048, 1152), content=(0, 0))
    plan = drag.DragPlan(
        start=(100.0, 100.0),
        end=(300.0, 250.0),
        samples=(drag.Sample(0.0, 100.0, 100.0), drag.Sample(0.01, 200.0, 175.0), drag.Sample(0.02, 300.0, 250.0)),
        seed="portal-eis",
        max_step_pt=150.0,
    )
    trace = pointer_trace.GestureTrace(filmed, "drag", "portal", (100.0, 100.0), (300.0, 250.0), plan)
    res = drag.play_drag(plan, trace.poster(poster), _FakeClock(), drag.DragSettings(), trace=trace)
    trace.finish(poster, res.outcome, res)
    assert res.outcome == "dropped" and poster.left_button_down() is False

    eis = eis_holder[0]
    assert ("button", BTN_LEFT, True) in eis.events and ("button", BTN_LEFT, False) in eis.events
    poster.escape()
    assert ("key", KEY_ESC, True) in eis.events and ("key", KEY_ESC, False) in eis.events
    poster.close()
    assert eis.closed is True and portal.closed is True

    # Verify neither restore token leaked into trace output
    trace_text = trace_file.read_text(encoding="utf-8")
    assert secret_before not in trace_text and secret_after not in trace_text
    assert "ConnectToEIS/libei" in trace_text


def test_portal_falls_back_to_dbus_notify_pointer_when_eis_unavailable_and_fails_closed_on_release_error() -> None:
    portal = _FakePortalClient(eis_supported=False)
    extent = linux_pointer.DesktopExtent(0.0, 0.0, 1920.0, 1080.0)
    poster = PortalRemoteDesktopPoster(portal=portal, extent=extent)
    assert poster.transport_mode == "dbus_fallback"
    assert "D-Bus NotifyPointer fallback" in poster.posted_basis

    poster.move(100.0, 120.0)
    poster.down(100.0, 120.0)
    assert poster.left_button_down() is True
    poster.drag(200.0, 220.0)
    poster.escape()
    assert ("dbus_motion", 77, 100.0, 120.0) in portal.calls
    assert ("dbus_button", BTN_LEFT, 1) in portal.calls
    assert ("dbus_key", KEY_ESC, 1) in portal.calls and ("dbus_key", KEY_ESC, 0) in portal.calls

    # Release error marks button state unreadable (fail-closed for EXIT_HELD)
    portal.fail_button_release = True
    with pytest.raises(OSError):
        poster.up(200.0, 220.0)
    with pytest.raises(RuntimeError, match="button_state_unreadable"):
        poster.left_button_down()
    poster.close()
    assert portal.closed is True


def test_create_linux_poster_selects_portal_on_gnome_kde_wayland(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from jevdual import linux_wayland_pointer

    wl_sock = tmp_path / "wayland-0"
    wl_sock.write_text("")
    sentinel = object()
    monkeypatch.setattr(linux_wayland_pointer, "wayland_socket_path", lambda env=None: wl_sock)
    monkeypatch.setattr(linux_pointer, "hyprland_socket_path", lambda env=None: None)
    monkeypatch.setattr(
        linux_wayland_pointer,
        "WlrVirtualPointerPoster",
        lambda *a, **k: (_ for _ in ()).throw(linux_wayland_pointer.WlrVirtualPointerUnavailable("no wlr")),
    )
    monkeypatch.setattr(linux_portal_pointer, "portal_remote_desktop_available", lambda: True)
    monkeypatch.setattr(linux_portal_pointer, "PortalRemoteDesktopPoster", lambda *a, **k: sentinel)
    assert linux_pointer.create_linux_poster() is sentinel


def test_create_linux_poster_passes_available_displays_to_portal(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from jevdual import linux_wayland_pointer

    wl_sock = tmp_path / "wayland-0"
    wl_sock.write_text("")
    disp = [linux_pointer.LogicalDisplay(0, "DP-1", 0.0, 0.0, 1920.0, 1080.0, 1.0, 1920, 1080)]
    seen: dict[str, object] = {}

    def fake_portal(**kwargs: object) -> object:
        seen.update(kwargs)
        return "portal-poster"

    monkeypatch.setattr(linux_wayland_pointer, "wayland_socket_path", lambda env=None: wl_sock)
    monkeypatch.setattr(linux_pointer, "hyprland_socket_path", lambda env=None: None)
    monkeypatch.setattr(linux_pointer, "linux_logical_displays", lambda: disp)
    monkeypatch.setattr(
        linux_wayland_pointer,
        "WlrVirtualPointerPoster",
        lambda *a, **k: (_ for _ in ()).throw(linux_wayland_pointer.WlrVirtualPointerUnavailable("no wlr")),
    )
    monkeypatch.setattr(linux_portal_pointer, "portal_remote_desktop_available", lambda: True)
    monkeypatch.setattr(linux_portal_pointer, "PortalRemoteDesktopPoster", fake_portal)
    assert linux_pointer.create_linux_poster() == "portal-poster"
    assert seen["displays"] == disp


def test_portal_dbus_fallback_refuses_missing_streams_and_eis_checks_output_map_gaps() -> None:
    # 1) D-Bus fallback with streams=() and stream_node_id=0 fails closed instead of posting to node 0!
    class _NoStreamPortal(_FakePortalClient):
        def start(self, session_handle: str, *, parent_window: str = "") -> PortalSessionInfo:
            self.calls.append(("start", session_handle))
            return PortalSessionInfo(session_handle=session_handle, devices=3, stream_node_id=0, streams=())

    p_empty = _NoStreamPortal(eis_supported=False)
    with pytest.raises(PortalOutputMappingError) as exc_empty:
        PortalRemoteDesktopPoster(portal=p_empty)
    assert exc_empty.value.code == "portal_no_streams"
    assert p_empty.closed is True

    # 2) EIS with empty regions still validates dead multi-monitor gaps via output_map!
    class _GapPortal(_FakePortalClient):
        def start(self, session_handle: str, *, parent_window: str = "") -> PortalSessionInfo:
            self.calls.append(("start", session_handle))
            return PortalSessionInfo(
                session_handle=session_handle,
                devices=3,
                stream_node_id=10,
                streams=(
                    PortalStream(node_id=10, position=(0.0, 0.0), size=(1920.0, 1080.0)),
                    PortalStream(node_id=11, position=(1920.0, 0.0), size=(2048.0, 1152.0)),
                ),
            )

    p_gap = _GapPortal(eis_supported=True)
    poster = PortalRemoteDesktopPoster(portal=p_gap, eis_factory=_FakeEisTransport)
    poster.move(2500.0, 500.0)
    with pytest.raises(PortalOutputMappingError) as exc_gap:
        poster.move(500.0, 1100.0)  # dead gap below 1920x1080 monitor
    assert exc_gap.value.code == "portal_point_outside_outputs"
    poster.close()


def test_portal_connect_to_eis_propagates_cancel_and_revocation_without_dbus_fallback() -> None:
    class _CancellingEisPortal(_FakePortalClient):
        def __init__(self, exc: Exception) -> None:
            super().__init__(eis_supported=True)
            self._exc = exc

        def connect_to_eis(self, session_handle: str) -> int:
            self.calls.append(("connect_to_eis", session_handle))
            raise self._exc

    for exc_obj, exc_cls in (
        (PortalRequestCancelled("cancelled"), PortalRequestCancelled),
        (PortalGrantRevoked("revoked"), PortalGrantRevoked),
        (coordination.CoordinationError("revoked claim"), coordination.CoordinationError),
    ):
        p = _CancellingEisPortal(exc_obj)
        with pytest.raises(exc_cls):
            PortalRemoteDesktopPoster(portal=p)
        assert p.closed is True
        assert not any(c[0].startswith("dbus_") for c in p.calls)


@pytest.mark.asyncio
async def test_portal_foreign_input_detects_production_coordination_cancellation(tmp_path: Path) -> None:
    portal = _FakePortalClient(eis_supported=False)
    extent = linux_pointer.DesktopExtent(0.0, 0.0, 1920.0, 1080.0)
    poster = PortalRemoteDesktopPoster(portal=portal, extent=extent)
    try:
        assert poster.foreign_input() is None
        coord = coordination.Coordinator(tmp_path / "coord.sqlite")
        async with coord.claim("test", ["desktop"]) as claim:
            with coordination.activated(claim):
                assert poster.foreign_input() is None
                coord.revoke(claim.token)
                assert poster.foreign_input() == "cancelled"
    finally:
        poster.close()


def test_jeepney_client_defaults_to_screencast_sources_and_aborts_on_session_closed_and_eis_cancel(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Default select_screencast_sources is True on JeepneyRemoteDesktopClient & PortalRemoteDesktopPoster
    import inspect

    assert inspect.signature(linux_portal_pointer.JeepneyRemoteDesktopClient.__init__).parameters[
        "select_screencast_sources"
    ].default is True
    assert inspect.signature(PortalRemoteDesktopPoster.__init__).parameters[
        "select_screencast_sources"
    ].default is True

    # LibeiSenderTransport checks cancel_event before touching libei
    cancel_ev = threading.Event()
    cancel_ev.set()
    with pytest.raises(PortalRequestCancelled):
        linux_portal_pointer.LibeiSenderTransport(999, cancel_event=cancel_ev)


def test_libei_negotiate_waits_for_device_resumed_and_calls_start_emulating(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events = [
        (linux_portal_pointer._EI_EVENT_SEAT_ADDED, 100),
        (linux_portal_pointer._EI_EVENT_DEVICE_ADDED, 200),
        (linux_portal_pointer._EI_EVENT_DEVICE_RESUMED, 200),
    ]
    started: list[tuple[int, int]] = []
    bound_seats: list[int] = []

    class _FakeLib:
        def ei_get_fd(self, _ei: object) -> int:
            return 0

        def ei_dispatch(self, _ei: object) -> None:
            return None

        def ei_get_event(self, _ei: object) -> tuple[int, int] | None:
            return events.pop(0) if events else None

        def ei_event_get_type(self, ev: tuple[int, int]) -> int:
            return ev[0]

        def ei_event_get_seat(self, ev: tuple[int, int]) -> int:
            return ev[1]

        def ei_event_get_device(self, ev: tuple[int, int]) -> int:
            return ev[1]

        def ei_seat_bind_capabilities(self, seat: int, *_caps: int) -> None:
            bound_seats.append(seat)

        def ei_device_has_capability(self, _dev: int, cap: int) -> bool:
            return cap == linux_portal_pointer._EI_DEVICE_CAP_POINTER_ABSOLUTE

        def ei_device_ref(self, dev: int) -> int:
            return dev

        def ei_device_start_emulating(self, dev: int, seq: int) -> None:
            started.append((dev, seq))

        def ei_event_unref(self, _ev: object) -> None:
            return None

        def ei_device_stop_emulating(self, _dev: int) -> None:
            return None

        def ei_device_unref(self, _dev: int) -> None:
            return None

        def ei_unref(self, _ei: object) -> None:
            return None

    monkeypatch.setattr(linux_portal_pointer.select, "select", lambda r, _w, _x, _t: (r, [], []))
    transport = object.__new__(linux_portal_pointer.LibeiSenderTransport)
    transport._lib = _FakeLib()
    transport._ei = 1
    transport._has_region_api = False
    transport._cancel_event = None
    transport._pointer_dev = None
    transport._keyboard_dev = None
    transport._pointer_resumed = False
    transport._keyboard_resumed = False
    transport._regions = ()
    transport._seq = 1

    transport._negotiate(1.0)
    assert bound_seats == [100]
    assert transport._pointer_dev == 200
    assert transport._pointer_resumed is True
    assert started == [(200, 1)]


# ---------------------------------------------------------------------------
# Offline fake Jeepney D-Bus harness & portal production-gap tests (FWPG1/2)
# ---------------------------------------------------------------------------


def _install_fake_jeepney(monkeypatch: pytest.MonkeyPatch, open_conn_fn):
    import sys
    import types
    from enum import Enum

    class _MessageType(Enum):
        method_call = 1
        method_return = 2
        error = 3
        signal = 4

    class _Header:
        def __init__(self, mtype: _MessageType, fields: dict[int, object]) -> None:
            self.message_type = mtype
            self.fields = dict(fields)

    class _Message:
        def __init__(self, mtype: _MessageType, fields: dict[int, object], body: tuple = ()) -> None:
            self.header = _Header(mtype, fields)
            self.body = body

    class _DBusAddress:
        def __init__(self, object_path: str, *, bus_name: str | None = None, interface: str | None = None) -> None:
            self.object_path = object_path
            self.bus_name = bus_name
            self.interface = interface

    class _MatchRule:
        def __init__(
            self,
            *,
            type: str | None = None,
            interface: str | None = None,
            member: str | None = None,
            path: str | None = None,
        ) -> None:
            self.type = type
            self.interface = interface
            self.member = member
            self.path = path

    def _new_method_call(addr: _DBusAddress, method: str, signature: str = "", body: tuple = ()) -> _Message:
        return _Message(
            _MessageType.method_call,
            {1: addr.object_path, 2: addr.interface, 3: method, 6: addr.bus_name, 8: signature},
            body,
        )

    class _MessageBus:
        def AddMatch(self, rule: _MatchRule) -> _Message:
            return _Message(
                _MessageType.method_call,
                {1: "/org/freedesktop/DBus", 2: "org.freedesktop.DBus", 3: "AddMatch", 6: "org.freedesktop.DBus"},
                (rule,),
            )

        def RemoveMatch(self, rule: _MatchRule) -> _Message:
            return _Message(
                _MessageType.method_call,
                {1: "/org/freedesktop/DBus", 2: "org.freedesktop.DBus", 3: "RemoveMatch", 6: "org.freedesktop.DBus"},
                (rule,),
            )

        def ListNames(self) -> _Message:
            return _Message(
                _MessageType.method_call,
                {1: "/org/freedesktop/DBus", 2: "org.freedesktop.DBus", 3: "ListNames", 6: "org.freedesktop.DBus"},
                (),
            )

    jeepney_pkg = types.ModuleType("jeepney")
    jeepney_pkg.DBusAddress = _DBusAddress  # type: ignore[attr-defined]
    jeepney_pkg.MatchRule = _MatchRule  # type: ignore[attr-defined]
    jeepney_pkg.MessageType = _MessageType  # type: ignore[attr-defined]
    jeepney_pkg.new_method_call = _new_method_call  # type: ignore[attr-defined]
    jeepney_bus = types.ModuleType("jeepney.bus_messages")
    jeepney_bus.message_bus = _MessageBus()  # type: ignore[attr-defined]
    jeepney_io = types.ModuleType("jeepney.io")
    jeepney_blocking = types.ModuleType("jeepney.io.blocking")
    jeepney_blocking.open_dbus_connection = open_conn_fn  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "jeepney", jeepney_pkg)
    monkeypatch.setitem(sys.modules, "jeepney.bus_messages", jeepney_bus)
    monkeypatch.setitem(sys.modules, "jeepney.io", jeepney_io)
    monkeypatch.setitem(sys.modules, "jeepney.io.blocking", jeepney_blocking)
    return SimpleNamespace(Message=_Message, MessageType=_MessageType)


def _make_scripted_conn(types_ns, handler, *, unique_name: str = ":1.42"):
    import itertools
    from collections import deque

    class _ScriptedConn:
        def __init__(self, bus: str = "SESSION", enable_fds: bool = False) -> None:
            self.bus = bus
            self.enable_fds = enable_fds
            self.unique_name = unique_name
            self.outgoing_serial = itertools.count(1)
            self.inbox: deque = deque()
            self.sent: list[tuple[int, object]] = []
            self.closed = False

        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            self.close()

        def close(self) -> None:
            self.closed = True

        def send(self, msg, serial: int | None = None) -> None:
            if serial is None:
                serial = next(self.outgoing_serial)
            self.sent.append((serial, msg))
            handler(self, msg, serial)

        def receive(self, timeout: float | None = None):
            if not self.inbox:
                raise TimeoutError("empty inbox")
            return self.inbox.popleft()

        def send_and_get_reply(self, msg, timeout: float | None = None):
            serial = next(self.outgoing_serial)
            self.sent.append((serial, msg))
            handler(self, msg, serial)
            while self.inbox:
                reply = self.inbox.popleft()
                if reply.header.fields.get(5) == serial:
                    return reply
            raise TimeoutError("no matching reply")

    return _ScriptedConn


def test_jeepney_early_response_signal_before_method_return_and_match_cleanup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ns_box: list[SimpleNamespace] = []
    added_rules: list[str] = []
    removed_rules: list[str] = []

    def handler(conn, msg, serial):
        ns = ns_box[0]
        dest = msg.header.fields.get(6)
        member = msg.header.fields.get(3)
        sender = conn.unique_name.lstrip(":").replace(".", "_")
        if dest == "org.freedesktop.DBus":
            if member == "AddMatch":
                added_rules.append(msg.body[0].path)
            elif member == "RemoveMatch":
                removed_rules.append(msg.body[0].path)
            conn.inbox.append(ns.Message(ns.MessageType.method_return, {5: serial}, ()))
            return
        if member == "CreateSession":
            tok = msg.body[0]["handle_token"][1]
            req = f"/org/freedesktop/portal/desktop/request/{sender}/{tok}"
            sess = f"/org/freedesktop/portal/desktop/session/{sender}/fws_early"
            # Emit Response BEFORE method_return!
            conn.inbox.append(
                ns.Message(
                    ns.MessageType.signal,
                    {1: req, 2: "org.freedesktop.portal.Request", 3: "Response"},
                    (0, {"session_handle": ("s", sess)}),
                )
            )
            conn.inbox.append(ns.Message(ns.MessageType.method_return, {5: serial}, (req,)))
            return
        if member in ("SelectDevices", "SelectSources"):
            tok = msg.body[1]["handle_token"][1]
            req = f"/org/freedesktop/portal/desktop/request/{sender}/{tok}"
            conn.inbox.append(
                ns.Message(
                    ns.MessageType.signal,
                    {1: req, 2: "org.freedesktop.portal.Request", 3: "Response"},
                    (0, {}),
                )
            )
            conn.inbox.append(ns.Message(ns.MessageType.method_return, {5: serial}, (req,)))
            return
        if member == "Start":
            tok = msg.body[2]["handle_token"][1]
            req = f"/org/freedesktop/portal/desktop/request/{sender}/{tok}"
            conn.inbox.append(
                ns.Message(
                    ns.MessageType.signal,
                    {1: req, 2: "org.freedesktop.portal.Request", 3: "Response"},
                    (0, {"devices": ("u", 3), "streams": ("a(ua{sv})", [(55, {"size": ("(ii)", (1920, 1080))})])}),
                )
            )
            conn.inbox.append(ns.Message(ns.MessageType.method_return, {5: serial}, (req,)))
            return
        conn.inbox.append(ns.Message(ns.MessageType.method_return, {5: serial}, ()))

    conns = []
    ns = _install_fake_jeepney(
        monkeypatch,
        lambda bus="SESSION", enable_fds=False: (
            conns.append(_make_scripted_conn(ns_box[0], handler)(bus=bus, enable_fds=enable_fds)) or conns[-1]
        ),
    )
    ns_box.append(ns)

    client = linux_portal_pointer.JeepneyRemoteDesktopClient(timeout_s=1.0)
    sess = client.create_session()
    assert sess.endswith("/fws_early")
    client.select_devices(sess)
    info = client.start(sess)
    assert info.devices == 3
    assert info.stream_node_id == 55
    client.close_session(sess)
    # Every request match rule added was removed (session Closed watch stays until close).
    req_adds = [p for p in added_rules if "/request/" in p]
    assert len(req_adds) == 4
    assert sorted(req_adds) == sorted(removed_rules)


def test_jeepney_returned_object_path_validation_mismatch_and_invalid_negative_controls(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    ns_box: list[SimpleNamespace] = []

    # 1) Valid alternate path for same sender: stray early Response on predicted path is ignored;
    # real Response on returned path is accepted and BOTH match rules are cleaned up.
    added_rules: list[str] = []
    removed_rules: list[str] = []

    def alt_path_handler(conn, msg, serial):
        ns = ns_box[0]
        dest = msg.header.fields.get(6)
        member = msg.header.fields.get(3)
        sender = conn.unique_name.lstrip(":").replace(".", "_")
        if dest == "org.freedesktop.DBus":
            if member == "AddMatch":
                added_rules.append(msg.body[0].path)
                if msg.body[0].path.endswith("/alt_req_9"):
                    # Emit the genuine Response right during AddMatch for the returned path!
                    conn.inbox.append(
                        ns.Message(
                            ns.MessageType.signal,
                            {1: msg.body[0].path, 2: "org.freedesktop.portal.Request", 3: "Response"},
                            (0, {"session_handle": ("s", f"/org/freedesktop/portal/desktop/session/{sender}/fws_alt")}),
                        )
                    )
            elif member == "RemoveMatch":
                removed_rules.append(msg.body[0].path)
            conn.inbox.append(ns.Message(ns.MessageType.method_return, {5: serial}, ()))
            return
        if member == "CreateSession":
            tok = msg.body[0]["handle_token"][1]
            predicted = f"/org/freedesktop/portal/desktop/request/{sender}/{tok}"
            actual = f"/org/freedesktop/portal/desktop/request/{sender}/alt_req_9"
            # Bogus/stray early signal on predicted path with a DIFFERENT session_handle must be ignored!
            conn.inbox.append(
                ns.Message(
                    ns.MessageType.signal,
                    {1: predicted, 2: "org.freedesktop.portal.Request", 3: "Response"},
                    (0, {"session_handle": ("s", f"/org/freedesktop/portal/desktop/session/{sender}/fws_WRONG")}),
                )
            )
            conn.inbox.append(ns.Message(ns.MessageType.method_return, {5: serial}, (actual,)))
            return
        conn.inbox.append(ns.Message(ns.MessageType.method_return, {5: serial}, ()))

    ns = _install_fake_jeepney(
        monkeypatch,
        lambda bus="SESSION", enable_fds=False: _make_scripted_conn(ns_box[0], alt_path_handler)(
            bus=bus, enable_fds=enable_fds
        ),
    )
    ns_box.append(ns)
    client = linux_portal_pointer.JeepneyRemoteDesktopClient(timeout_s=1.0)
    sess = client.create_session()
    assert sess.endswith("/fws_alt")
    assert len([p for p in added_rules if "/request/" in p]) == 2
    assert len(removed_rules) == 2
    client.close_session(sess)

    # 2) Negative controls: malformed, empty, or foreign-sender returned object paths fail closed
    # without accepting buffered signals, without calling Request.Close on bogus paths, and preserve tokens.
    for bad_body in (
        (),
        ("",),
        ("/not/a/portal/path",),
        ("/org/freedesktop/portal/desktop/request/1_999/foreign_sender",),
    ):
        close_paths: list[str] = []

        def bad_path_handler(conn, msg, serial, bad_body=bad_body, close_paths=close_paths):
            ns = ns_box[0]
            dest = msg.header.fields.get(6)
            iface = msg.header.fields.get(2)
            member = msg.header.fields.get(3)
            sender = conn.unique_name.lstrip(":").replace(".", "_")
            if dest == "org.freedesktop.DBus":
                conn.inbox.append(ns.Message(ns.MessageType.method_return, {5: serial}, ()))
                return
            if iface == "org.freedesktop.portal.Request" and member == "Close":
                close_paths.append(msg.header.fields.get(1))
                conn.inbox.append(ns.Message(ns.MessageType.method_return, {5: serial}, ()))
                return
            if member == "CreateSession":
                tok = msg.body[0]["handle_token"][1]
                predicted = f"/org/freedesktop/portal/desktop/request/{sender}/{tok}"
                conn.inbox.append(
                    ns.Message(
                        ns.MessageType.signal,
                        {1: predicted, 2: "org.freedesktop.portal.Request", 3: "Response"},
                        (0, {"session_handle": ("s", f"/org/freedesktop/portal/desktop/session/{sender}/fws_ok")}),
                    )
                )
                conn.inbox.append(ns.Message(ns.MessageType.method_return, {5: serial}, bad_body))
                return
            conn.inbox.append(ns.Message(ns.MessageType.method_return, {5: serial}, ()))

        ns_box[0] = _install_fake_jeepney(
            monkeypatch,
            lambda bus="SESSION", enable_fds=False, h=bad_path_handler: _make_scripted_conn(ns_box[0], h)(
                bus=bus, enable_fds=enable_fds
            ),
        )
        tok_path = tmp_path / "keep.json"
        save_restore_token(tok_path, RedactedToken("KEEP_VALID_TOKEN"))
        with pytest.raises(linux_portal_pointer.PortalBackendError) as exc:
            PortalRemoteDesktopPoster(token_path=tok_path)
        assert exc.value.code == "portal_invalid_request_path"
        assert close_paths == []
        assert load_restore_token(tok_path) is not None


def test_jeepney_restore_token_custody_across_backend_errors_screencast_cancels_and_true_denial(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    ns_box: list[SimpleNamespace] = []

    def run_case(
        *,
        start_response: int = 0,
        start_devices: int = 3,
        select_sources_response: int | None = 0,
        select_sources_error: str | None = None,
        close_session_during_start: bool = False,
        cancel_during_start: bool = False,
        seed_token: bool = True,
    ):
        cancel_ev = threading.Event()
        calls: list[str] = []

        def handler(conn, msg, serial):
            ns = ns_box[0]
            dest = msg.header.fields.get(6)
            member = msg.header.fields.get(3)
            sender = conn.unique_name.lstrip(":").replace(".", "_")
            if dest == "org.freedesktop.DBus":
                conn.inbox.append(ns.Message(ns.MessageType.method_return, {5: serial}, ()))
                return
            calls.append(member)
            if member == "CreateSession":
                tok = msg.body[0]["handle_token"][1]
                req = f"/org/freedesktop/portal/desktop/request/{sender}/{tok}"
                sess = f"/org/freedesktop/portal/desktop/session/{sender}/fws_custody"
                conn.inbox.append(ns.Message(ns.MessageType.method_return, {5: serial}, (req,)))
                conn.inbox.append(
                    ns.Message(
                        ns.MessageType.signal,
                        {1: req, 2: "org.freedesktop.portal.Request", 3: "Response"},
                        (0, {"session_handle": ("s", sess)}),
                    )
                )
                return
            if member == "SelectDevices":
                tok = msg.body[1]["handle_token"][1]
                req = f"/org/freedesktop/portal/desktop/request/{sender}/{tok}"
                conn.inbox.append(ns.Message(ns.MessageType.method_return, {5: serial}, (req,)))
                conn.inbox.append(
                    ns.Message(
                        ns.MessageType.signal,
                        {1: req, 2: "org.freedesktop.portal.Request", 3: "Response"},
                        (0, {}),
                    )
                )
                return
            if member == "SelectSources":
                if select_sources_error:
                    conn.inbox.append(
                        ns.Message(ns.MessageType.error, {4: select_sources_error, 5: serial}, ("unsupported",))
                    )
                    return
                tok = msg.body[1]["handle_token"][1]
                req = f"/org/freedesktop/portal/desktop/request/{sender}/{tok}"
                conn.inbox.append(ns.Message(ns.MessageType.method_return, {5: serial}, (req,)))
                conn.inbox.append(
                    ns.Message(
                        ns.MessageType.signal,
                        {1: req, 2: "org.freedesktop.portal.Request", 3: "Response"},
                        (select_sources_response, {}),
                    )
                )
                return
            if member == "Start":
                sess_h = msg.body[0]
                tok = msg.body[2]["handle_token"][1]
                req = f"/org/freedesktop/portal/desktop/request/{sender}/{tok}"
                if cancel_during_start:
                    conn.inbox.append(ns.Message(ns.MessageType.method_return, {5: serial}, (req,)))
                    cancel_ev.set()
                    return
                if close_session_during_start:
                    # Session.Closed arrives even BEFORE method_return!
                    conn.inbox.append(
                        ns.Message(
                            ns.MessageType.signal,
                            {1: sess_h, 2: "org.freedesktop.portal.Session", 3: "Closed"},
                            (),
                        )
                    )
                    conn.inbox.append(ns.Message(ns.MessageType.method_return, {5: serial}, (req,)))
                    return
                conn.inbox.append(ns.Message(ns.MessageType.method_return, {5: serial}, (req,)))
                conn.inbox.append(
                    ns.Message(
                        ns.MessageType.signal,
                        {1: req, 2: "org.freedesktop.portal.Request", 3: "Response"},
                        (
                            start_response,
                            {
                                "devices": ("u", start_devices),
                                "streams": ("a(ua{sv})", [(7, {"size": ("(ii)", (1920, 1080))})]),
                            },
                        ),
                    )
                )
                return
            if member == "ConnectToEIS":
                conn.inbox.append(
                    ns.Message(
                        ns.MessageType.error,
                        {4: "org.freedesktop.DBus.Error.UnknownMethod", 5: serial},
                        ("no eis",),
                    )
                )
                return
            conn.inbox.append(ns.Message(ns.MessageType.method_return, {5: serial}, ()))

        ns = _install_fake_jeepney(
            monkeypatch,
            lambda bus="SESSION", enable_fds=False: _make_scripted_conn(ns_box[0], handler)(
                bus=bus, enable_fds=enable_fds
            ),
        )
        ns_box[:] = [ns]
        tok_path = tmp_path / "tok.json"
        if tok_path.exists():
            tok_path.unlink()
        if seed_token:
            save_restore_token(tok_path, RedactedToken("VALID_STORED_TOKEN_123"))
        return tok_path, cancel_ev, calls

    # 1) Start response=2 (backend error) preserves stored token, zero retries
    tok, ev, calls = run_case(start_response=2)
    with pytest.raises(linux_portal_pointer.PortalBackendError) as exc2:
        PortalRemoteDesktopPoster(token_path=tok, cancel_event=ev)
    assert exc2.value.code == "portal_backend_error" and exc2.value.response_code == 2
    assert load_restore_token(tok) is not None and calls.count("Start") == 1

    # 2) ScreenCast.SelectSources response=1 or response=2 preserves RemoteDesktop token
    for sc_code, expected_cls in (
        (1, PortalRequestCancelled),
        (2, linux_portal_pointer.PortalBackendError),
    ):
        tok, ev, _calls = run_case(select_sources_response=sc_code)
        with pytest.raises(expected_cls):
            PortalRemoteDesktopPoster(token_path=tok, cancel_event=ev)
        assert load_restore_token(tok) is not None

    # 3) ScreenCast.SelectSources UnknownInterface is still tolerated cleanly
    tok, ev, _calls = run_case(select_sources_error="org.freedesktop.DBus.Error.UnknownInterface")
    poster = PortalRemoteDesktopPoster(token_path=tok, cancel_event=ev)
    assert poster.transport_mode == "dbus_fallback"
    poster.close()

    # 4) Client cancellation during Start preserves valid stored token
    tok, ev, calls = run_case(cancel_during_start=True)
    with pytest.raises(PortalRequestCancelled) as exc_c:
        PortalRemoteDesktopPoster(token_path=tok, cancel_event=ev)
    assert exc_c.value.code == "portal_cancelled"
    assert load_restore_token(tok) is not None
    assert "Close" in calls

    # 5) First-time user cancellation (no stored token, response=1) raises PortalRequestCancelled
    tok, ev, _calls = run_case(start_response=1, seed_token=False)
    with pytest.raises(PortalRequestCancelled) as exc_u:
        PortalRemoteDesktopPoster(token_path=tok, cancel_event=ev)
    assert exc_u.value.code == "portal_user_cancelled"
    assert not tok.exists()

    # 6) True denial: response=1 WITH presented stored token invalidates token
    tok, ev, _calls = run_case(start_response=1, seed_token=True)
    with pytest.raises(PortalGrantRevoked):
        PortalRemoteDesktopPoster(token_path=tok, cancel_event=ev)
    assert not tok.exists()

    # 7) True denial: pointer bit omitted invalidates token
    tok, ev, _calls = run_case(start_response=0, start_devices=1, seed_token=True)
    with pytest.raises(PortalGrantRevoked) as exc_np:
        PortalRemoteDesktopPoster(token_path=tok, cancel_event=ev)
    assert exc_np.value.code == "portal_pointer_not_granted"
    assert not tok.exists()

    # 8) True revocation: Session.Closed arriving before Start method_return invalidates token
    tok, ev, _calls = run_case(close_session_during_start=True, seed_token=True)
    with pytest.raises(PortalGrantRevoked) as exc_sc:
        PortalRemoteDesktopPoster(token_path=tok, cancel_event=ev)
    assert exc_sc.value.code == "portal_session_closed"
    assert not tok.exists()


def test_jeepney_bounded_pre_reply_cancellation_and_racing_grant_refusal(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import time

    ns_box: list[SimpleNamespace] = []

    # Case A: Completely hung portal never replies to Start, Request.Close, or RemoveMatch.
    # Pre-reply cancellation must stay strictly bounded and still attempt Request.Close.
    cancel_ev = threading.Event()
    closed_req_paths: list[str] = []

    def hung_handler(conn, msg, serial):
        ns = ns_box[0]
        dest = msg.header.fields.get(6)
        iface = msg.header.fields.get(2)
        member = msg.header.fields.get(3)
        if dest == "org.freedesktop.DBus" and member == "AddMatch":
            conn.inbox.append(ns.Message(ns.MessageType.method_return, {5: serial}, ()))
            return
        if member == "Start":
            cancel_ev.set()
            return  # Deliberately hang without method_return!
        if iface == "org.freedesktop.portal.Request" and member == "Close":
            closed_req_paths.append(msg.header.fields.get(1))
            return  # Deliberately hang on Close too!
        # RemoveMatch also hangs.

    ns = _install_fake_jeepney(
        monkeypatch,
        lambda bus="SESSION", enable_fds=False: _make_scripted_conn(ns_box[0], hung_handler)(
            bus=bus, enable_fds=enable_fds
        ),
    )
    ns_box.append(ns)
    client = linux_portal_pointer.JeepneyRemoteDesktopClient(
        timeout_s=5.0,
        cancel_event=cancel_ev,
        close_timeout_s=0.08,
    )
    t0 = time.monotonic()
    with pytest.raises(PortalRequestCancelled):
        client.start("/org/freedesktop/portal/desktop/session/1_42/fws_hung")
    elapsed = time.monotonic() - t0
    assert elapsed < 0.75
    assert len(closed_req_paths) == 1 and closed_req_paths[0].startswith("/org/freedesktop/portal/desktop/request/1_42/")
    client.close()

    # Case B: Racing Response(0) with a new restore_token arrives alongside cancel before method_return;
    # client must NEVER return a grant, must NOT overwrite/delete existing token, and must close actual path.
    cancel_ev2 = threading.Event()
    closed_req_paths2: list[str] = []

    def racing_handler(conn, msg, serial):
        ns = ns_box[0]
        dest = msg.header.fields.get(6)
        iface = msg.header.fields.get(2)
        member = msg.header.fields.get(3)
        sender = conn.unique_name.lstrip(":").replace(".", "_")
        if dest == "org.freedesktop.DBus":
            conn.inbox.append(ns.Message(ns.MessageType.method_return, {5: serial}, ()))
            return
        if iface == "org.freedesktop.portal.Request" and member == "Close":
            closed_req_paths2.append(msg.header.fields.get(1))
            conn.inbox.append(ns.Message(ns.MessageType.method_return, {5: serial}, ()))
            return
        if member == "CreateSession":
            tok = msg.body[0]["handle_token"][1]
            req = f"/org/freedesktop/portal/desktop/request/{sender}/{tok}"
            sess = f"/org/freedesktop/portal/desktop/session/{sender}/fws_race"
            conn.inbox.append(ns.Message(ns.MessageType.method_return, {5: serial}, (req,)))
            conn.inbox.append(
                ns.Message(
                    ns.MessageType.signal,
                    {1: req, 2: "org.freedesktop.portal.Request", 3: "Response"},
                    (0, {"session_handle": ("s", sess)}),
                )
            )
            return
        if member in ("SelectDevices", "SelectSources"):
            tok = msg.body[1]["handle_token"][1]
            req = f"/org/freedesktop/portal/desktop/request/{sender}/{tok}"
            conn.inbox.append(ns.Message(ns.MessageType.method_return, {5: serial}, (req,)))
            conn.inbox.append(
                ns.Message(
                    ns.MessageType.signal,
                    {1: req, 2: "org.freedesktop.portal.Request", 3: "Response"},
                    (0, {}),
                )
            )
            return
        if member == "Start":
            actual_req = f"/org/freedesktop/portal/desktop/request/{sender}/actual_race_req"
            cancel_ev2.set()
            conn.inbox.append(
                ns.Message(
                    ns.MessageType.signal,
                    {1: actual_req, 2: "org.freedesktop.portal.Request", 3: "Response"},
                    (0, {"devices": ("u", 3), "restore_token": ("s", "RACING_TOKEN_MUST_NOT_SAVE")}),
                )
            )
            conn.inbox.append(ns.Message(ns.MessageType.method_return, {5: serial}, (actual_req,)))
            return
        conn.inbox.append(ns.Message(ns.MessageType.method_return, {5: serial}, ()))

    ns_box[0] = _install_fake_jeepney(
        monkeypatch,
        lambda bus="SESSION", enable_fds=False: _make_scripted_conn(ns_box[0], racing_handler)(
            bus=bus, enable_fds=enable_fds
        ),
    )
    tok_path = tmp_path / "race-tok.json"
    save_restore_token(tok_path, RedactedToken("ORIGINAL_GOOD_TOKEN"))
    with pytest.raises(PortalRequestCancelled):
        PortalRemoteDesktopPoster(token_path=tok_path, cancel_event=cancel_ev2)
    kept = load_restore_token(tok_path)
    assert kept is not None and kept.reveal() == "ORIGINAL_GOOD_TOKEN"
    assert closed_req_paths2 == ["/org/freedesktop/portal/desktop/request/1_42/actual_race_req"]


def test_portal_uncertain_outcomes_block_input_and_connect_to_eis_timeout_does_not_fallback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    ns_box: list[SimpleNamespace] = []

    # 1) ConnectToEIS timeout must NOT silently fall back to D-Bus or revoke stored token.
    def eis_timeout_handler(conn, msg, serial):
        ns = ns_box[0]
        dest = msg.header.fields.get(6)
        member = msg.header.fields.get(3)
        sender = conn.unique_name.lstrip(":").replace(".", "_")
        if dest == "org.freedesktop.DBus":
            conn.inbox.append(ns.Message(ns.MessageType.method_return, {5: serial}, ()))
            return
        if member == "CreateSession":
            tok = msg.body[0]["handle_token"][1]
            req = f"/org/freedesktop/portal/desktop/request/{sender}/{tok}"
            sess = f"/org/freedesktop/portal/desktop/session/{sender}/fws_eisto"
            conn.inbox.append(ns.Message(ns.MessageType.method_return, {5: serial}, (req,)))
            conn.inbox.append(
                ns.Message(
                    ns.MessageType.signal,
                    {1: req, 2: "org.freedesktop.portal.Request", 3: "Response"},
                    (0, {"session_handle": ("s", sess)}),
                )
            )
            return
        if member in ("SelectDevices", "SelectSources"):
            tok = msg.body[1]["handle_token"][1]
            req = f"/org/freedesktop/portal/desktop/request/{sender}/{tok}"
            conn.inbox.append(ns.Message(ns.MessageType.method_return, {5: serial}, (req,)))
            conn.inbox.append(
                ns.Message(
                    ns.MessageType.signal,
                    {1: req, 2: "org.freedesktop.portal.Request", 3: "Response"},
                    (0, {}),
                )
            )
            return
        if member == "Start":
            tok = msg.body[2]["handle_token"][1]
            req = f"/org/freedesktop/portal/desktop/request/{sender}/{tok}"
            conn.inbox.append(ns.Message(ns.MessageType.method_return, {5: serial}, (req,)))
            conn.inbox.append(
                ns.Message(
                    ns.MessageType.signal,
                    {1: req, 2: "org.freedesktop.portal.Request", 3: "Response"},
                    (0, {"devices": ("u", 3), "streams": ("a(ua{sv})", [(8, {"size": ("(ii)", (1920, 1080))})])}),
                )
            )
            return
        if member == "ConnectToEIS":
            return  # Times out!
        conn.inbox.append(ns.Message(ns.MessageType.method_return, {5: serial}, ()))

    ns = _install_fake_jeepney(
        monkeypatch,
        lambda bus="SESSION", enable_fds=False: _make_scripted_conn(ns_box[0], eis_timeout_handler)(
            bus=bus, enable_fds=enable_fds
        ),
    )
    ns_box.append(ns)
    tok = tmp_path / "eisto.json"
    save_restore_token(tok, RedactedToken("KEEP_ON_EIS_TIMEOUT"))
    client = linux_portal_pointer.JeepneyRemoteDesktopClient(timeout_s=0.08, close_timeout_s=0.08)
    with pytest.raises(linux_portal_pointer.PortalRemoteDesktopUnavailable) as exc_to:
        PortalRemoteDesktopPoster(portal=client, token_path=tok)
    assert exc_to.value.code == "portal_timeout"
    assert not isinstance(exc_to.value, PortalGrantRevoked)
    assert load_restore_token(tok) is not None

    # 2) Failed button press marks button state uncertain, blocks further input, and close() does not retry button-up.
    class _PressFailPortal(_FakePortalClient):
        def notify_pointer_button(self, session_handle: str, button: int, state: int) -> None:
            self.calls.append(("dbus_button", button, state))
            if state == 1:
                raise OSError("transport failed mid-press")

    p_fail = _PressFailPortal(eis_supported=False)
    poster = PortalRemoteDesktopPoster(portal=p_fail, extent=linux_pointer.DesktopExtent(0.0, 0.0, 1920.0, 1080.0))
    with pytest.raises(OSError):
        poster.down(100.0, 100.0)
    with pytest.raises(RuntimeError, match="button_state_unreadable"):
        poster.left_button_down()
    with pytest.raises(linux_portal_pointer.PortalRemoteDesktopUnavailable) as exc_unc:
        poster.move(200.0, 200.0)
    assert exc_unc.value.code == "portal_button_uncertain"
    poster.escape()
    poster.close()
    assert not any(c == ("dbus_button", BTN_LEFT, 0) for c in p_fail.calls)
    assert not any(c[0] == "dbus_key" for c in p_fail.calls)
    assert p_fail.closed is True

    # 3) Malformed Response signal body fails closed with portal_invalid_response without revoking token.
    for bad_resp_body in ((), (True, {}), ("0", {}), (0, "not-a-dict")):
        def bad_resp_handler(conn, msg, serial, bad_resp_body=bad_resp_body):
            ns = ns_box[0]
            dest = msg.header.fields.get(6)
            member = msg.header.fields.get(3)
            sender = conn.unique_name.lstrip(":").replace(".", "_")
            if dest == "org.freedesktop.DBus":
                conn.inbox.append(ns.Message(ns.MessageType.method_return, {5: serial}, ()))
                return
            if member == "CreateSession":
                tok_h = msg.body[0]["handle_token"][1]
                req = f"/org/freedesktop/portal/desktop/request/{sender}/{tok_h}"
                conn.inbox.append(ns.Message(ns.MessageType.method_return, {5: serial}, (req,)))
                conn.inbox.append(
                    ns.Message(
                        ns.MessageType.signal,
                        {1: req, 2: "org.freedesktop.portal.Request", 3: "Response"},
                        bad_resp_body,
                    )
                )
                return
            conn.inbox.append(ns.Message(ns.MessageType.method_return, {5: serial}, ()))

        ns_box[0] = _install_fake_jeepney(
            monkeypatch,
            lambda bus="SESSION", enable_fds=False, h=bad_resp_handler: _make_scripted_conn(ns_box[0], h)(
                bus=bus, enable_fds=enable_fds
            ),
        )
        tok_bad = tmp_path / "keep-bad-resp.json"
        save_restore_token(tok_bad, RedactedToken("KEEP_ON_MALFORMED_RESPONSE"))
        with pytest.raises(linux_portal_pointer.PortalBackendError) as exc_bad:
            PortalRemoteDesktopPoster(token_path=tok_bad)
        assert exc_bad.value.code == "portal_invalid_response"
        assert load_restore_token(tok_bad) is not None


def test_probe_portal_remote_desktop_pointer_bit_backend_eis_and_explicit_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ns_box: list[SimpleNamespace] = []
    fe_v2_xml = (
        "<node>"
        '<interface name="org.freedesktop.portal.RemoteDesktop">'
        '<method name="CreateSession"/><method name="SelectDevices"/><method name="Start"/>'
        '<method name="ConnectToEIS"/><method name="NotifyPointerMotionAbsolute"/>'
        "</interface>"
        "</node>"
    )
    gnome_impl_xml = (
        "<node>"
        '<interface name="org.freedesktop.impl.portal.RemoteDesktop">'
        '<method name="CreateSession"/><method name="ConnectToEIS"/>'
        "</interface>"
        "</node>"
    )
    kde_impl_xml = (
        "<node>"
        '<interface name="org.freedesktop.impl.portal.RemoteDesktop">'
        '<method name="CreateSession"/><method name="NotifyPointerMotionAbsolute"/>'
        "</interface>"
        "</node>"
    )
    gtk_impl_xml = '<node><interface name="org.freedesktop.impl.portal.FileChooser"/></node>'

    def run_probe(
        *,
        fe_xml: str = fe_v2_xml,
        fe_props: dict | None = None,
        names: list[str] | None = None,
        impl_xmls: dict[str, str] | None = None,
        impl_props: dict[str, dict] | None = None,
        env: dict[str, str] | None = None,
    ):
        opened_buses: list[str] = []
        fe_props = {"version": ("u", 2), "AvailableDeviceTypes": ("u", 7)} if fe_props is None else fe_props
        names = ["org.freedesktop.portal.Desktop"] if names is None else names
        impl_xmls = impl_xmls or {}
        impl_props = impl_props or {}

        def handler(conn, msg, serial):
            ns = ns_box[0]
            dest = msg.header.fields.get(6)
            iface = msg.header.fields.get(2)
            member = msg.header.fields.get(3)
            if dest == "org.freedesktop.DBus" and member == "ListNames":
                conn.inbox.append(ns.Message(ns.MessageType.method_return, {5: serial}, (names,)))
                return
            if iface == "org.freedesktop.DBus.Introspectable" and member == "Introspect":
                xml = fe_xml if dest == "org.freedesktop.portal.Desktop" else impl_xmls.get(dest, "<node/>")
                conn.inbox.append(ns.Message(ns.MessageType.method_return, {5: serial}, (xml,)))
                return
            if iface == "org.freedesktop.DBus.Properties" and member == "GetAll":
                props = fe_props if dest == "org.freedesktop.portal.Desktop" else impl_props.get(dest, {})
                conn.inbox.append(ns.Message(ns.MessageType.method_return, {5: serial}, (props,)))
                return
            conn.inbox.append(ns.Message(ns.MessageType.method_return, {5: serial}, ()))

        def open_fn(bus: str = "SESSION", enable_fds: bool = False):
            opened_buses.append(bus)
            return _make_scripted_conn(ns_box[0], handler)(bus=bus, enable_fds=enable_fds)

        ns_box[:] = [_install_fake_jeepney(monkeypatch, open_fn)]
        res = linux_portal_pointer.probe_portal_remote_desktop(env=env)
        avail = linux_portal_pointer.portal_remote_desktop_available(env=env)
        return res, avail, opened_buses

    # 1) GNOME 46.2 backend v2 + ConnectToEIS alongside co-resident desktop.gtk (no RemoteDesktop)
    res, avail, _ = run_probe(
        names=[
            "org.freedesktop.portal.Desktop",
            "org.freedesktop.impl.portal.desktop.gtk",
            "org.freedesktop.impl.portal.desktop.gnome",
        ],
        impl_xmls={
            "org.freedesktop.impl.portal.desktop.gtk": gtk_impl_xml,
            "org.freedesktop.impl.portal.desktop.gnome": gnome_impl_xml,
        },
        impl_props={
            "org.freedesktop.impl.portal.desktop.gnome": {"version": ("u", 2), "AvailableDeviceTypes": ("u", 7)},
        },
        env={"DBUS_SESSION_BUS_ADDRESS": "unix:path=/tmp/gnome-bus"},
    )
    assert avail is True and res["available"] is True
    assert res["pointer_supported"] is True
    assert res["backend_eis_supported"] is True
    assert res["backend_eis_status"] == "supported"
    assert list(res["backend_impls"].keys()) == ["org.freedesktop.impl.portal.desktop.gnome"]

    # 2) KDE 5.27 backend v1 without ConnectToEIS behind frontend v2 XML: never overclaims EIS!
    res, avail, _ = run_probe(
        names=["org.freedesktop.portal.Desktop", "org.freedesktop.impl.portal.desktop.kde"],
        impl_xmls={"org.freedesktop.impl.portal.desktop.kde": kde_impl_xml},
        impl_props={"org.freedesktop.impl.portal.desktop.kde": {"version": ("u", 1), "AvailableDeviceTypes": ("u", 7)}},
        env={"DBUS_SESSION_BUS_ADDRESS": "unix:path=/tmp/kde-bus"},
    )
    assert avail is True and res["pointer_supported"] is True
    assert res["frontend_connect_to_eis_advertised"] is True
    assert res["backend_eis_supported"] is False
    assert res["backend_eis_status"] == "unsupported_backend"

    # 3) Frontend v2 XML with NO inspectable backend impl -> unverified_backend (never True!)
    res, avail, _ = run_probe(
        names=["org.freedesktop.portal.Desktop"],
        env={"DBUS_SESSION_BUS_ADDRESS": "unix:path=/tmp/no-impl-bus"},
    )
    assert avail is True
    assert res["frontend_connect_to_eis_advertised"] is True
    assert res["backend_eis_supported"] is None
    assert res["backend_eis_status"] == "unverified_backend"

    # 4) Mixed GNOME v2 + KDE v1 backends on bus -> ambiguous_backends (never guesses!)
    res, avail, _ = run_probe(
        names=[
            "org.freedesktop.portal.Desktop",
            "org.freedesktop.impl.portal.desktop.gnome",
            "org.freedesktop.impl.portal.desktop.kde",
        ],
        impl_xmls={
            "org.freedesktop.impl.portal.desktop.gnome": gnome_impl_xml,
            "org.freedesktop.impl.portal.desktop.kde": kde_impl_xml,
        },
        impl_props={
            "org.freedesktop.impl.portal.desktop.gnome": {"version": ("u", 2), "AvailableDeviceTypes": ("u", 7)},
            "org.freedesktop.impl.portal.desktop.kde": {"version": ("u", 1), "AvailableDeviceTypes": ("u", 7)},
        },
        env={"DBUS_SESSION_BUS_ADDRESS": "unix:path=/tmp/mixed-bus"},
    )
    assert avail is True
    assert res["backend_eis_supported"] is None
    assert res["backend_eis_status"] == "ambiguous_backends"

    # 5) Negative controls: AvailableDeviceTypes lacking pointer bit (0, 1, missing, bool) -> unavailable!
    for bad_props in (
        {"version": ("u", 2), "AvailableDeviceTypes": ("u", 1)},
        {"version": ("u", 2), "AvailableDeviceTypes": ("u", 0)},
        {"version": ("u", 2)},
        {"version": ("u", 2), "AvailableDeviceTypes": ("b", True)},
    ):
        res, avail, _ = run_probe(
            fe_props=bad_props,
            env={"DBUS_SESSION_BUS_ADDRESS": "unix:path=/tmp/no-ptr-bus"},
        )
        assert avail is False and res["available"] is False and res["pointer_supported"] is False

    # 6) Negative controls: substring/comment mention or malformed XML must NOT match RemoteDesktop
    for bad_xml in (
        '<node><!-- org.freedesktop.portal.RemoteDesktop --><interface name="org.example.FakeRemoteDesktop"/></node>',
        "<broken",
    ):
        res, avail, _ = run_probe(
            fe_xml=bad_xml,
            env={"DBUS_SESSION_BUS_ADDRESS": "unix:path=/tmp/bad-xml-bus"},
        )
        assert avail is False and res["remote_desktop_present"] is False

    # 7) Explicit env respected: empty env ignores ambient DBUS_SESSION_BUS_ADDRESS; explicit env overrides it.
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/tmp/ambient-bus")
    res_empty, avail_empty, buses_empty = run_probe(env={})
    assert avail_empty is False and res_empty["dbus_session_configured"] is False and buses_empty == []

    monkeypatch.delenv("DBUS_SESSION_BUS_ADDRESS", raising=False)
    res_exp, avail_exp, buses_exp = run_probe(env={"DBUS_SESSION_BUS_ADDRESS": "unix:path=/tmp/explicit-only-bus"})
    assert avail_exp is True and res_exp["dbus_session_configured"] is True
    assert buses_exp == ["unix:path=/tmp/explicit-only-bus", "unix:path=/tmp/explicit-only-bus"]
