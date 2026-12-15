"""Offline contract & qualification tests for GNOME/KDE portal output mapping,
same-size monitors, revoked grants, cancellation, and token redaction (WLB3, LSM4).

Migrated out of the production package so fake test doubles live strictly under ``tests/``.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from jevdual import drag, linux_portal_pointer
from jevdual.linux_pointer import LogicalDisplay
from jevdual.linux_portal_pointer import (
    BTN_LEFT,
    KEY_ESC,
    EisRegion,
    PortalBackendError,
    PortalEisUnavailable,
    PortalGrantRevoked,
    PortalOutputMappingAmbiguous,
    PortalOutputMappingError,
    PortalRemoteDesktopPoster,
    PortalRequestCancelled,
    PortalSessionInfo,
    PortalStream,
    RedactedToken,
    load_restore_token,
    parse_portal_streams,
    resolve_portal_outputs,
    route_eis_point,
    save_restore_token,
)


class _SimulatedEisTransport:
    def __init__(self, fd: int, *, regions: Sequence[EisRegion] = ()) -> None:
        self.fd = fd
        self._regions = tuple(regions)
        self.events: list[tuple[Any, ...]] = []
        self.closed = False

    def regions(self) -> tuple[EisRegion, ...]:
        return self._regions

    def motion_absolute(self, x: float, y: float) -> None:
        self.events.append(("motion", x, y))

    def button(self, button: int, pressed: bool) -> None:
        self.events.append(("button", button, pressed))

    def key(self, keycode: int, pressed: bool) -> None:
        self.events.append(("key", keycode, pressed))

    def close(self) -> None:
        self.closed = True


class _SimulatedPortalClient:
    def __init__(
        self,
        *,
        streams: Sequence[PortalStream] = (),
        devices: int = 3,
        eis_supported: bool = True,
        rotated_token: str | None = None,
        deny_start_code: int | None = None,
        cancel_during_start: threading.Event | None = None,
        cursor_model: dict[int, LogicalDisplay] | None = None,
        cursor_locked: bool = False,
        initial_cursor: tuple[float, float] = (50.0, 50.0),
    ) -> None:
        self.streams = tuple(streams)
        self.devices = devices
        self.eis_supported = eis_supported
        self.rotated_token = rotated_token
        self.deny_start_code = deny_start_code
        self.cancel_during_start = cancel_during_start
        self.cursor_model = dict(cursor_model or {})
        self.cursor_locked = cursor_locked
        self.cursor: tuple[float, float] = initial_cursor
        self.calls: list[tuple[Any, ...]] = []
        self.request_closed = False
        self.session_closed = False
        self.revoked_mid_session = False
        self.used_restore_token = False

    def create_session(self) -> str:
        self.calls.append(("create_session",))
        return "/org/freedesktop/portal/desktop/session/1_99/fws_qualify"

    def select_devices(
        self, session_handle: str, *, restore_token: RedactedToken | None = None, persist_mode: int = 2
    ) -> None:
        self.used_restore_token = restore_token is not None
        self.calls.append(("select_devices", session_handle, restore_token is not None, persist_mode))

    def start(self, session_handle: str, *, parent_window: str = "") -> PortalSessionInfo:
        self.calls.append(("start", session_handle))
        if self.cancel_during_start is not None:
            self.cancel_during_start.set()
            self.request_closed = True
            raise PortalRequestCancelled("RemoteDesktop.Start cancelled during consent wait")
        if self.deny_start_code is not None:
            if self.deny_start_code == 2:
                raise PortalBackendError(
                    f"RemoteDesktop.Start failed in portal backend (response={self.deny_start_code})",
                    response_code=2,
                )
            if self.used_restore_token:
                raise PortalGrantRevoked(
                    f"RemoteDesktop.Start denied / grant revoked (response={self.deny_start_code})"
                )
            raise PortalRequestCancelled(
                f"RemoteDesktop.Start cancelled by user (response={self.deny_start_code})",
                code="portal_user_cancelled",
            )
        tok = RedactedToken(self.rotated_token) if self.rotated_token else None
        node0 = self.streams[0].node_id if self.streams else 0
        return PortalSessionInfo(
            session_handle=session_handle,
            devices=self.devices,
            stream_node_id=node0,
            restore_token=tok,
            streams=self.streams,
        )

    def connect_to_eis(self, session_handle: str) -> int:
        self.calls.append(("connect_to_eis", session_handle))
        if not self.eis_supported:
            raise PortalEisUnavailable("EIS unavailable in simulated portal")
        return 42

    def is_session_closed(self, session_handle: str) -> bool:
        return self.revoked_mid_session or self.session_closed

    def notify_pointer_motion_absolute(
        self, session_handle: str, stream_node_id: int, x: float, y: float
    ) -> None:
        if self.revoked_mid_session:
            raise OSError("portal session closed")
        self.calls.append(("dbus_motion", stream_node_id, round(x, 2), round(y, 2)))
        if not self.cursor_locked and stream_node_id in self.cursor_model:
            disp = self.cursor_model[stream_node_id]
            st = next((s for s in self.streams if s.node_id == stream_node_id), None)
            sx = (st.size[0] / disp.logical_width) if (st and st.size) else 1.0
            sy = (st.size[1] / disp.logical_height) if (st and st.size) else 1.0
            self.cursor = (disp.x + x / sx, disp.y + y / sy)

    def notify_pointer_button(self, session_handle: str, button: int, state: int) -> None:
        if self.revoked_mid_session:
            raise OSError("portal session closed during button delivery")
        self.calls.append(("dbus_button", button, state))

    def notify_keyboard_keycode(self, session_handle: str, keycode: int, state: int) -> None:
        self.calls.append(("dbus_key", keycode, state))

    def close_session(self, session_handle: str) -> None:
        self.calls.append(("close_session", session_handle))
        self.session_closed = True


class _FakeClock:
    def __init__(self) -> None:
        self.t = 0.0

    def now(self) -> float:
        return self.t

    def sleep_until(self, target: float) -> None:
        self.t = max(self.t, target)


def test_gnome_positioned_multimonitor_eis_and_token_redaction(tmp_path: Path) -> None:
    secret_old = "SECRET_PORTAL_TOKEN_INITIAL_111"
    secret_new = "SECRET_PORTAL_TOKEN_ROTATED_222"
    d_left = LogicalDisplay(0, "HDMI-A-1", 0.0, 0.0, 1920.0, 1080.0, 1.0, 1920, 1080)
    d_right = LogicalDisplay(1, "DP-1", 1920.0, 0.0, 2048.0, 1152.0, 1.25, 2560, 1440)
    gnome_streams = (
        PortalStream(node_id=10, position=(0.0, 0.0), size=(1920.0, 1080.0)),
        PortalStream(node_id=11, position=(1920.0, 0.0), size=(2560.0, 1440.0)),
    )
    gnome_regions = (
        EisRegion(0.0, 0.0, 1920.0, 1080.0, physical_scale=1.0),
        EisRegion(1920.0, 0.0, 2048.0, 1152.0, physical_scale=1.25),
    )
    eis_box: list[_SimulatedEisTransport] = []
    p_gnome = _SimulatedPortalClient(streams=gnome_streams, eis_supported=True, rotated_token=secret_new)
    tok = tmp_path / "gnome-token.json"
    save_restore_token(tok, RedactedToken(secret_old))
    poster = PortalRemoteDesktopPoster(
        portal=p_gnome,
        eis_factory=lambda fd: (eis_box.append(_SimulatedEisTransport(fd, regions=gnome_regions)) or eis_box[-1]),
        displays=[d_left, d_right],
        token_path=tok,
    )
    poster.move(2500.0, 500.0)
    with pytest.raises((ValueError, PortalOutputMappingError)):
        poster.move(-10.0, 50.0)
    with pytest.raises(PortalOutputMappingError) as exc_gap:
        poster.move(500.0, 1100.0)
    assert exc_gap.value.code == "portal_point_outside_regions"
    serialized = json.dumps(poster.output_map.to_list() if poster.output_map else [])
    assert secret_old not in serialized and secret_new not in serialized
    assert ("motion", 2500.0, 500.0) in eis_box[0].events
    assert load_restore_token(tok) is not None
    poster.close()


def test_kde_distinct_size_unpositioned_dbus_and_edge_barrier() -> None:
    d_left = LogicalDisplay(0, "HDMI-A-1", 0.0, 0.0, 1920.0, 1080.0, 1.0, 1920, 1080)
    d_right = LogicalDisplay(1, "DP-1", 1920.0, 0.0, 2048.0, 1152.0, 1.25, 2560, 1440)
    kde_streams = (
        PortalStream(node_id=20, position=None, size=(1920.0, 1080.0)),
        PortalStream(node_id=21, position=None, size=(2560.0, 1440.0)),
    )
    p_kde = _SimulatedPortalClient(streams=kde_streams, eis_supported=False)
    poster = PortalRemoteDesktopPoster(portal=p_kde, displays=[d_left, d_right], edge_barrier_workaround=True)
    poster.move(100.0, 200.0)
    poster.move(2420.0, 400.0)
    poster.close()
    motions = [c for c in p_kde.calls if c[0] == "dbus_motion"]
    assert ("dbus_motion", 20, 100.0, 200.0) in motions
    assert ("dbus_motion", 21, 1280.0, 720.0) in motions
    assert ("dbus_motion", 21, 625.0, 500.0) in motions


def test_same_size_monitors_fail_closed_mapping_id_and_authorized_2pt_probe() -> None:
    same_a = LogicalDisplay(0, "DP-1", 0.0, 0.0, 1920.0, 1080.0, 1.0, 1920, 1080)
    same_b = LogicalDisplay(1, "DP-2", 1920.0, 0.0, 1920.0, 1080.0, 1.0, 1920, 1080)
    same_streams = (
        PortalStream(node_id=30, position=None, size=(1920.0, 1080.0)),
        PortalStream(node_id=31, position=None, size=(1920.0, 1080.0)),
    )

    # 1) Fail-closed without mapping_id or probe
    p_fail = _SimulatedPortalClient(streams=same_streams, eis_supported=False)
    with pytest.raises(PortalOutputMappingAmbiguous) as exc_fail:
        PortalRemoteDesktopPoster(portal=p_fail, displays=[same_a, same_b])
    assert exc_fail.value.code == "portal_output_ambiguous"
    assert p_fail.session_closed is True
    assert not any(c[0].startswith("dbus_") for c in p_fail.calls)

    # 2) Unique mapping_id disambiguation
    same_mid_streams = (
        PortalStream(node_id=40, position=None, size=(1920.0, 1080.0), mapping_id="DP-2"),
        PortalStream(node_id=41, position=None, size=(1920.0, 1080.0), mapping_id="DP-1"),
    )
    p_mid = _SimulatedPortalClient(streams=same_mid_streams, eis_supported=False)
    poster_mid = PortalRemoteDesktopPoster(portal=p_mid, displays=[same_a, same_b])
    poster_mid.move(100.0, 200.0)
    poster_mid.move(2120.0, 300.0)
    poster_mid.close()
    assert [c for c in p_mid.calls if c[0] == "dbus_motion"] == [
        ("dbus_motion", 41, 100.0, 200.0),
        ("dbus_motion", 40, 200.0, 300.0),
    ]

    # 3) Authorized 2-point cursor probe disambiguates reversed order and restores cursor
    p_probe = _SimulatedPortalClient(
        streams=same_streams,
        eis_supported=False,
        cursor_model={30: same_b, 31: same_a},
        initial_cursor=(150.0, 250.0),
    )
    poster_probe = PortalRemoteDesktopPoster(
        portal=p_probe,
        displays=[same_a, same_b],
        allow_probe_disambiguation=True,
        cursor_pos_fn=lambda: p_probe.cursor,
    )
    assert abs(p_probe.cursor[0] - 150.0) <= 1.0 and abs(p_probe.cursor[1] - 250.0) <= 1.0
    poster_probe.move(2020.0, 120.0)
    poster_probe.close()
    assert ("dbus_motion", 30, 100.0, 120.0) in p_probe.calls

    # 4) Locked cursor parked at display center caught by 2-point probe -> fail closed
    p_locked = _SimulatedPortalClient(
        streams=same_streams,
        eis_supported=False,
        cursor_model={30: same_b, 31: same_a},
        cursor_locked=True,
        initial_cursor=(960.0, 540.0),
    )
    with pytest.raises(PortalOutputMappingAmbiguous) as exc_locked:
        PortalRemoteDesktopPoster(
            portal=p_locked,
            displays=[same_a, same_b],
            allow_probe_disambiguation=True,
            cursor_pos_fn=lambda: p_locked.cursor,
        )
    assert exc_locked.value.code == "portal_output_ambiguous"
    assert p_locked.session_closed is True


def test_revoked_grant_invalidates_token_and_mid_session_revoke_marks_button_unreadable(tmp_path: Path) -> None:
    d_left = LogicalDisplay(0, "HDMI-A-1", 0.0, 0.0, 1920.0, 1080.0, 1.0, 1920, 1080)
    stream = PortalStream(node_id=10, position=(0.0, 0.0), size=(1920.0, 1080.0))

    tok_rev = tmp_path / "revoked-token.json"
    save_restore_token(tok_rev, RedactedToken("SECRET_PORTAL_TOKEN_REVOKED_333"))
    p_rev = _SimulatedPortalClient(streams=(stream,), deny_start_code=1)
    with pytest.raises(PortalGrantRevoked) as exc_rev:
        PortalRemoteDesktopPoster(portal=p_rev, displays=[d_left], token_path=tok_rev)
    assert exc_rev.value.code == "portal_grant_revoked"
    assert not tok_rev.exists()
    assert p_rev.session_closed is True

    p_mid = _SimulatedPortalClient(streams=(stream,), eis_supported=False)
    poster = PortalRemoteDesktopPoster(portal=p_mid, displays=[d_left])
    poster.down(100.0, 100.0)
    p_mid.revoked_mid_session = True
    with pytest.raises(PortalGrantRevoked) as exc_mid:
        poster.up(100.0, 100.0)
    assert exc_mid.value.code == "portal_session_closed"
    with pytest.raises(RuntimeError, match="button_state_unreadable"):
        poster.left_button_down()


def test_consent_and_mid_drag_cancellation_cleanup(tmp_path: Path) -> None:
    d_left = LogicalDisplay(0, "HDMI-A-1", 0.0, 0.0, 1920.0, 1080.0, 1.0, 1920, 1080)
    stream = PortalStream(node_id=10, position=(0.0, 0.0), size=(1920.0, 1080.0))

    # Consent-wait cancel
    cancel_ev = threading.Event()
    tok_cancel = tmp_path / "cancel-token.json"
    p_cancel = _SimulatedPortalClient(
        streams=(stream,),
        rotated_token="SECRET_PORTAL_TOKEN_CANCEL_444",
        cancel_during_start=cancel_ev,
    )
    with pytest.raises(PortalRequestCancelled) as exc_c:
        PortalRemoteDesktopPoster(portal=p_cancel, displays=[d_left], token_path=tok_cancel, cancel_event=cancel_ev)
    assert exc_c.value.code == "portal_cancelled"
    assert p_cancel.request_closed and p_cancel.session_closed
    assert not tok_cancel.exists()
    assert not any(c[0].startswith("dbus_") for c in p_cancel.calls)

    # Mid-drag cancel -> Escape + release
    drag_cancel = threading.Event()
    p_drag = _SimulatedPortalClient(streams=(stream,), eis_supported=False)
    poster = PortalRemoteDesktopPoster(portal=p_drag, displays=[d_left], cancel_event=drag_cancel)
    orig_drag = poster.drag
    drag_count = [0]

    def cancelling_drag(x: float, y: float) -> None:
        drag_count[0] += 1
        orig_drag(x, y)
        if drag_count[0] >= 1:
            drag_cancel.set()

    poster.drag = cancelling_drag  # type: ignore[method-assign]
    plan = drag.DragPlan(
        start=(100.0, 100.0),
        end=(400.0, 300.0),
        samples=(
            drag.Sample(0.0, 100.0, 100.0),
            drag.Sample(0.01, 200.0, 160.0),
            drag.Sample(0.02, 300.0, 230.0),
            drag.Sample(0.03, 400.0, 300.0),
        ),
        seed="portal-cancel",
        max_step_pt=150.0,
    )
    res_drag = drag.play_drag(plan, poster, _FakeClock(), drag.DragSettings())
    assert res_drag.outcome.startswith("aborted:") and "cancelled" in res_drag.outcome
    assert res_drag.escape_sent is True
    assert poster.left_button_down() is False
    assert ("dbus_key", KEY_ESC, 1) in p_drag.calls
    assert ("dbus_button", BTN_LEFT, 0) in p_drag.calls
    poster.close()


def test_parse_portal_streams_handles_jeepney_variants_and_omitted_positions() -> None:
    raw = [
        (
            51,
            {
                "position": ("(ii)", (0, 0)),
                "size": ("(ii)", (1920, 1080)),
                "mapping_id": ("s", "HDMI-A-1"),
                "source_type": ("u", 1),
            },
        ),
        (
            52,
            {
                "size": (2560, 1440),
                "source_type": 1,
            },
        ),
    ]
    streams = parse_portal_streams(raw)
    assert len(streams) == 2
    assert streams[0] == PortalStream(51, (0.0, 0.0), (1920.0, 1080.0), "HDMI-A-1", 1)
    assert streams[1] == PortalStream(52, None, (2560.0, 1440.0), None, 1)


def test_eis_region_routing_enforces_origin_bounds_and_disjointness() -> None:
    r1 = EisRegion(0.0, 0.0, 1920.0, 1080.0, 1.0, "DP-1")
    r2 = EisRegion(1920.0, 0.0, 1920.0, 1080.0, 1.0, "DP-2")
    assert route_eis_point([r1, r2], 500.0, 500.0) == r1
    assert route_eis_point([r1, r2], 2500.0, 500.0) == r2
    assert route_eis_point([], -5.0, -5.0) is None

    with pytest.raises(PortalOutputMappingError) as exc_neg:
        route_eis_point([r1, r2], -1.0, 10.0)
    assert exc_neg.value.code == "portal_negative_layout_origin"

    with pytest.raises(PortalOutputMappingError) as exc_out:
        route_eis_point([r1, r2], 5000.0, 10.0)
    assert exc_out.value.code == "portal_point_outside_regions"

    overlap = EisRegion(1000.0, 0.0, 1920.0, 1080.0, 1.0, "DP-3")
    with pytest.raises(PortalOutputMappingAmbiguous) as exc_ov:
        route_eis_point([r1, overlap], 1500.0, 500.0)
    assert exc_ov.value.code == "portal_region_ambiguous"


def test_same_size_monitors_probe_cancellation_aborts_immediately() -> None:
    d1 = LogicalDisplay(0, "DP-1", 0.0, 0.0, 1920.0, 1080.0, 1.0, 1920, 1080)
    d2 = LogicalDisplay(1, "DP-2", 1920.0, 0.0, 1920.0, 1080.0, 1.0, 1920, 1080)
    streams = (
        PortalStream(1, None, (1920.0, 1080.0)),
        PortalStream(2, None, (1920.0, 1080.0)),
    )
    cancel_ev = threading.Event()
    moves: list[tuple[int, float, float]] = []

    def move_and_cancel(node: int, lx: float, ly: float) -> None:
        moves.append((node, lx, ly))
        cancel_ev.set()

    with pytest.raises(PortalRequestCancelled):
        resolve_portal_outputs(
            streams,
            displays=[d1, d2],
            allow_probe_disambiguation=True,
            probe_move_fn=move_and_cancel,
            cursor_pos_fn=lambda: (960.0, 540.0),
            cancel_event=cancel_ev,
        )
    assert len(moves) == 1


def test_portal_pointer_not_granted_refuses_and_invalidates_token(tmp_path: Path) -> None:
    tok = tmp_path / "no-pointer-token.json"
    save_restore_token(tok, RedactedToken("SECRET_NO_PTR_777"))
    portal = _SimulatedPortalClient(
        streams=(PortalStream(1, (0.0, 0.0), (1920.0, 1080.0)),),
        devices=1,
        eis_supported=False,
    )
    with pytest.raises(PortalGrantRevoked) as exc:
        PortalRemoteDesktopPoster(portal=portal, token_path=tok)
    assert exc.value.code == "portal_pointer_not_granted"
    assert not tok.exists()
    assert portal.session_closed is True


def test_portal_overlapping_resolved_outputs_refused() -> None:
    s1 = PortalStream(1, (0.0, 0.0), (1920.0, 1080.0))
    s2 = PortalStream(2, (1000.0, 0.0), (1920.0, 1080.0))
    with pytest.raises(PortalOutputMappingAmbiguous) as exc:
        resolve_portal_outputs([s1, s2])
    assert exc.value.code == "portal_output_overlap"


def test_invalidate_restore_token_refuses_symlinks(tmp_path: Path) -> None:
    target = tmp_path / "real.json"
    target.write_text('{"token":"keep"}', encoding="utf-8")
    link = tmp_path / "link.json"
    link.symlink_to(target)
    assert linux_portal_pointer.invalidate_restore_token(link) is False
    assert target.exists()


def test_backend_error_and_cancellation_preserve_existing_valid_restore_token(tmp_path: Path) -> None:
    d_left = LogicalDisplay(0, "HDMI-A-1", 0.0, 0.0, 1920.0, 1080.0, 1.0, 1920, 1080)
    stream = PortalStream(node_id=10, position=(0.0, 0.0), size=(1920.0, 1080.0))

    # 1) response=2 backend error preserves valid restore token (e.g. KDE missing PipeWire)
    tok_be = tmp_path / "backend-err-token.json"
    save_restore_token(tok_be, RedactedToken("SECRET_KEEP_ON_BACKEND_ERR"))
    p_be = _SimulatedPortalClient(streams=(stream,), deny_start_code=2)
    with pytest.raises(PortalBackendError) as exc_be:
        PortalRemoteDesktopPoster(portal=p_be, displays=[d_left], token_path=tok_be)
    assert exc_be.value.code == "portal_backend_error"
    assert exc_be.value.response_code == 2
    assert p_be.session_closed is True
    assert not any(c[0].startswith("dbus_") for c in p_be.calls)
    kept_be = load_restore_token(tok_be)
    assert kept_be is not None and kept_be.reveal() == "SECRET_KEEP_ON_BACKEND_ERR"

    # 2) Cancellation during Start preserves an existing valid restore token
    cancel_ev = threading.Event()
    tok_cancel = tmp_path / "keep-on-cancel.json"
    save_restore_token(tok_cancel, RedactedToken("SECRET_KEEP_ON_CANCEL"))
    p_cancel = _SimulatedPortalClient(streams=(stream,), cancel_during_start=cancel_ev)
    with pytest.raises(PortalRequestCancelled) as exc_cancel:
        PortalRemoteDesktopPoster(
            portal=p_cancel,
            displays=[d_left],
            token_path=tok_cancel,
            cancel_event=cancel_ev,
        )
    assert exc_cancel.value.code == "portal_cancelled"
    assert p_cancel.request_closed and p_cancel.session_closed
    kept_cancel = load_restore_token(tok_cancel)
    assert kept_cancel is not None and kept_cancel.reveal() == "SECRET_KEEP_ON_CANCEL"
