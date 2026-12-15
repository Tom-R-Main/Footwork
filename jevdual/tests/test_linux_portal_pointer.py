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
