"""Practical offline qualification harness for GNOME/KDE portal output mapping,
same-size monitors, revoked grants, and cancellation (WLB3).

Run directly::

    python -m jevdual.linux_portal_qualify --json

Or call ``run_portal_qualification()`` programmatically to obtain a structured
verdict report without touching any live desktop, D-Bus daemon, or user token file.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import threading
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jevdual import drag
from jevdual.linux_pointer import LogicalDisplay
from jevdual.linux_portal_pointer import (
    BTN_LEFT,
    KEY_ESC,
    EisRegion,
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
    save_restore_token,
)


class SimulatedEisTransport:
    """Offline libei transport double with explicit announced ``EisRegion`` list."""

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


class SimulatedPortalClient:
    """Offline GNOME/KDE RemoteDesktop portal double supporting multi-stream, revocation, and cancel."""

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
            if self.used_restore_token or self.deny_start_code == 2:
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


@dataclass(frozen=True)
class QualificationScenarioResult:
    name: str
    passed: bool
    detail: str
    evidence: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "passed": self.passed,
            "detail": self.detail,
            "evidence": self.evidence,
        }


def run_portal_qualification() -> dict[str, Any]:
    """Run the 10-scenario offline GNOME/KDE portal qualification suite and return a JSON-safe report."""
    secrets_to_check = [
        "SECRET_PORTAL_TOKEN_INITIAL_111",
        "SECRET_PORTAL_TOKEN_ROTATED_222",
        "SECRET_PORTAL_TOKEN_REVOKED_333",
        "SECRET_PORTAL_TOKEN_CANCEL_444",
    ]
    results: list[QualificationScenarioResult] = []

    with tempfile.TemporaryDirectory(prefix="fw-portal-qual-") as td:
        tmp = Path(td)

        # 1. GNOME positioned multi-monitor + EIS regions + negative-origin & gap refusals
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
        eis_box: list[SimulatedEisTransport] = []
        p_gnome = SimulatedPortalClient(
            streams=gnome_streams,
            eis_supported=True,
            rotated_token=secrets_to_check[1],
        )
        tok1 = tmp / "gnome-token.json"
        save_restore_token(tok1, RedactedToken(secrets_to_check[0]))
        poster1 = PortalRemoteDesktopPoster(
            portal=p_gnome,
            eis_factory=lambda fd: (eis_box.append(SimulatedEisTransport(fd, regions=gnome_regions)) or eis_box[-1]),
            displays=[d_left, d_right],
            token_path=tok1,
        )
        poster1.move(2500.0, 500.0)
        neg_refused = False
        try:
            poster1.move(-10.0, 50.0)
        except (ValueError, PortalOutputMappingError):
            neg_refused = True
        gap_refused = False
        try:
            # Point inside bounding box [0,3968]x[0,1152] but in dead gap below HDMI-A-1 (y=1100 > 1080)!
            poster1.move(500.0, 1100.0)
        except PortalOutputMappingError as exc:
            gap_refused = exc.code == "portal_point_outside_regions"
        poster1.close()
        ok1 = (
            poster1.transport_mode == "eis"
            and ("motion", 2500.0, 500.0) in eis_box[0].events
            and neg_refused
            and gap_refused
            and load_restore_token(tok1) is not None
        )
        results.append(
            QualificationScenarioResult(
                name="gnome_positioned_multimonitor_eis",
                passed=ok1,
                detail="GNOME positioned multi-monitor EIS routed fractional HiDPI and refused negative origin and gap",
                evidence={
                    "outputs": poster1.output_map.to_list() if poster1.output_map else [],
                    "neg_refused": neg_refused,
                    "gap_refused": gap_refused,
                },
            )
        )

        # 2. KDE position-omitted distinct-size monitors (D-Bus fallback + scale + edge barrier)
        kde_streams = (
            PortalStream(node_id=20, position=None, size=(1920.0, 1080.0)),
            PortalStream(node_id=21, position=None, size=(2560.0, 1440.0)),
        )
        p_kde = SimulatedPortalClient(streams=kde_streams, eis_supported=False)
        poster2 = PortalRemoteDesktopPoster(
            portal=p_kde,
            displays=[d_left, d_right],
            edge_barrier_workaround=True,
        )
        poster2.move(100.0, 200.0)
        poster2.move(2420.0, 400.0)  # 500 logical px into DP-1 @ 1.25x -> 625 stream px; y=400*1.25=500
        poster2.close()
        motions2 = [c for c in p_kde.calls if c[0] == "dbus_motion"]
        ok2 = (
            ("dbus_motion", 20, 100.0, 200.0) in motions2
            and ("dbus_motion", 21, 1280.0, 720.0) in motions2  # KWin edge-barrier center waypoint
            and ("dbus_motion", 21, 625.0, 500.0) in motions2
        )
        results.append(
            QualificationScenarioResult(
                name="kde_distinct_size_unpositioned_dbus",
                passed=ok2,
                detail="KDE position-omitted distinct-size monitors scaled accurately with cross-monitor barrier step",
                evidence={"motions": motions2},
            )
        )

        # 3. Same-size monitors without mapping_id or probe -> fail closed, 0 events
        same_a = LogicalDisplay(0, "DP-1", 0.0, 0.0, 1920.0, 1080.0, 1.0, 1920, 1080)
        same_b = LogicalDisplay(1, "DP-2", 1920.0, 0.0, 1920.0, 1080.0, 1.0, 1920, 1080)
        same_streams = (
            PortalStream(node_id=30, position=None, size=(1920.0, 1080.0)),
            PortalStream(node_id=31, position=None, size=(1920.0, 1080.0)),
        )
        p_same_fail = SimulatedPortalClient(streams=same_streams, eis_supported=False)
        same_code = ""
        try:
            PortalRemoteDesktopPoster(portal=p_same_fail, displays=[same_a, same_b])
        except PortalOutputMappingAmbiguous as exc:
            same_code = exc.code
        ok3 = (
            same_code == "portal_output_ambiguous"
            and p_same_fail.session_closed
            and not any(c[0].startswith("dbus_") for c in p_same_fail.calls)
        )
        results.append(
            QualificationScenarioResult(
                name="same_size_monitors_fail_closed",
                passed=ok3,
                detail="Same-size position-omitted monitors without mapping_id/probe refused fail-closed",
                evidence={"code": same_code, "session_closed": p_same_fail.session_closed},
            )
        )

        # 4. Same-size monitors disambiguated via unique mapping_id
        same_mid_streams = (
            PortalStream(node_id=40, position=None, size=(1920.0, 1080.0), mapping_id="DP-2"),
            PortalStream(node_id=41, position=None, size=(1920.0, 1080.0), mapping_id="DP-1"),
        )
        p_mid = SimulatedPortalClient(streams=same_mid_streams, eis_supported=False)
        poster4 = PortalRemoteDesktopPoster(portal=p_mid, displays=[same_a, same_b])
        poster4.move(100.0, 200.0)  # DP-1 -> node 41
        poster4.move(2120.0, 300.0)  # DP-2 -> node 40, local (200, 300)
        poster4.close()
        motions4 = [c for c in p_mid.calls if c[0] == "dbus_motion"]
        ok4 = motions4 == [("dbus_motion", 41, 100.0, 200.0), ("dbus_motion", 40, 200.0, 300.0)]
        results.append(
            QualificationScenarioResult(
                name="same_size_monitors_mapping_id",
                passed=ok4,
                detail="Same-size monitors disambiguated unambiguously via mapping_id",
                evidence={"motions": motions4},
            )
        )

        # 5. Same-size monitors disambiguated via explicitly authorized cursor probe + restore
        p_probe = SimulatedPortalClient(
            streams=same_streams,
            eis_supported=False,
            cursor_model={30: same_b, 31: same_a},  # reversed order!
            initial_cursor=(150.0, 250.0),
        )
        poster5 = PortalRemoteDesktopPoster(
            portal=p_probe,
            displays=[same_a, same_b],
            allow_probe_disambiguation=True,
            cursor_pos_fn=lambda: p_probe.cursor,
        )
        restored_cursor = p_probe.cursor
        poster5.move(2020.0, 120.0)  # DP-2 -> node 30, local (100, 120)
        poster5.close()
        ok5 = (
            abs(restored_cursor[0] - 150.0) <= 1.0
            and abs(restored_cursor[1] - 250.0) <= 1.0
            and ("dbus_motion", 30, 100.0, 120.0) in p_probe.calls
        )
        results.append(
            QualificationScenarioResult(
                name="same_size_monitors_authorized_probe",
                passed=ok5,
                detail="Authorized cursor probe disambiguated reversed same-size monitors and restored pointer",
                evidence={"restored_cursor": list(restored_cursor)},
            )
        )

        # 6. Same-size monitors with locked cursor during probe -> fails closed!
        p_locked = SimulatedPortalClient(
            streams=same_streams,
            eis_supported=False,
            cursor_model={30: same_b, 31: same_a},
            cursor_locked=True,
            initial_cursor=(960.0, 540.0),  # parked right at DP-1 center!
        )
        locked_code = ""
        try:
            PortalRemoteDesktopPoster(
                portal=p_locked,
                displays=[same_a, same_b],
                allow_probe_disambiguation=True,
                cursor_pos_fn=lambda: p_locked.cursor,
            )
        except PortalOutputMappingAmbiguous as exc:
            locked_code = exc.code
        ok6 = locked_code == "portal_output_ambiguous" and p_locked.session_closed
        results.append(
            QualificationScenarioResult(
                name="same_size_monitors_locked_cursor_probe_refused",
                passed=ok6,
                detail="Locked/unmoving cursor at display center caught by 2-point probe and refused fail-closed",
                evidence={"code": locked_code, "session_closed": p_locked.session_closed},
            )
        )

        # 7. Revoked grant at Start invalidates stale restore token on disk
        tok_rev = tmp / "revoked-token.json"
        save_restore_token(tok_rev, RedactedToken(secrets_to_check[2]))
        p_rev = SimulatedPortalClient(
            streams=gnome_streams,
            deny_start_code=1,
        )
        rev_code = ""
        try:
            PortalRemoteDesktopPoster(portal=p_rev, displays=[d_left, d_right], token_path=tok_rev)
        except PortalGrantRevoked as exc:
            rev_code = exc.code
        ok7 = rev_code == "portal_grant_revoked" and not tok_rev.exists() and p_rev.session_closed
        results.append(
            QualificationScenarioResult(
                name="revoked_grant_start_invalidates_token",
                passed=ok7,
                detail="Revoked restore token rejected at Start, stale token file deleted, session closed",
                evidence={"code": rev_code, "token_file_exists": tok_rev.exists()},
            )
        )

        # 8. Mid-session revocation blocks next move and fails closed on held button release
        p_mid_rev = SimulatedPortalClient(streams=(gnome_streams[0],), eis_supported=False)
        poster8 = PortalRemoteDesktopPoster(portal=p_mid_rev, displays=[d_left])
        poster8.down(100.0, 100.0)
        p_mid_rev.revoked_mid_session = True
        rev_mid_code = ""
        try:
            poster8.up(100.0, 100.0)
        except PortalGrantRevoked as exc:
            rev_mid_code = exc.code
        btn_unreadable = False
        try:
            poster8.left_button_down()
        except RuntimeError as exc:
            btn_unreadable = "button_state_unreadable" in str(exc)
        ok8 = rev_mid_code == "portal_session_closed" and btn_unreadable
        results.append(
            QualificationScenarioResult(
                name="revoked_grant_mid_session_and_held_button",
                passed=ok8,
                detail="Mid-session Session.Closed refused input and marked held button state unreadable",
                evidence={"code": rev_mid_code, "button_state_unreadable": btn_unreadable},
            )
        )

        # 9. Cancellation during consent dialog wait closes request & session without persisting token
        cancel_ev = threading.Event()
        tok_cancel = tmp / "cancel-token.json"
        p_cancel = SimulatedPortalClient(
            streams=(gnome_streams[0],),
            rotated_token=secrets_to_check[3],
            cancel_during_start=cancel_ev,
        )
        cancel_code = ""
        try:
            PortalRemoteDesktopPoster(
                portal=p_cancel,
                displays=[d_left],
                token_path=tok_cancel,
                cancel_event=cancel_ev,
            )
        except PortalRequestCancelled as exc:
            cancel_code = exc.code
        ok9 = (
            cancel_code == "portal_cancelled"
            and p_cancel.request_closed
            and p_cancel.session_closed
            and not tok_cancel.exists()
            and not any(c[0].startswith("dbus_") for c in p_cancel.calls)
        )
        results.append(
            QualificationScenarioResult(
                name="cancellation_during_consent_sends_request_close",
                passed=ok9,
                detail="Cancellation during consent wait closed request and session with no token persisted and 0 input",
                evidence={
                    "code": cancel_code,
                    "request_closed": p_cancel.request_closed,
                    "session_closed": p_cancel.session_closed,
                },
            )
        )

        # 10. Cancellation mid-drag aborts cleanly, sends Escape, releases left button
        drag_cancel = threading.Event()
        p_drag = SimulatedPortalClient(streams=(gnome_streams[0],), eis_supported=False)
        poster10 = PortalRemoteDesktopPoster(
            portal=p_drag,
            displays=[d_left],
            cancel_event=drag_cancel,
        )
        orig_drag = poster10.drag
        drag_count = [0]

        def cancelling_drag(x: float, y: float) -> None:
            drag_count[0] += 1
            orig_drag(x, y)
            if drag_count[0] >= 1:
                drag_cancel.set()

        poster10.drag = cancelling_drag  # type: ignore[method-assign]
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
        res_drag = drag.play_drag(plan, poster10, _FakeClock(), drag.DragSettings())
        btn_down_after = poster10.left_button_down()
        poster10.close()
        ok10 = (
            res_drag.outcome.startswith("aborted:")
            and "cancelled" in res_drag.outcome
            and res_drag.escape_sent is True
            and btn_down_after is False
            and ("dbus_key", KEY_ESC, 1) in p_drag.calls
            and ("dbus_button", BTN_LEFT, 0) in p_drag.calls
        )
        results.append(
            QualificationScenarioResult(
                name="cancellation_mid_drag_releases_and_escapes",
                passed=ok10,
                detail="Mid-drag cancellation aborted cleanly with Escape and confirmed button release",
                evidence={
                    "outcome": res_drag.outcome,
                    "escape_sent": res_drag.escape_sent,
                    "left_button_down": btn_down_after,
                },
            )
        )

    passed_count = sum(1 for r in results if r.passed)
    report: dict[str, Any] = {
        "schema_version": 1,
        "scope": "offline_portal_qualification",
        "passed": passed_count == len(results),
        "passed_count": passed_count,
        "total_count": len(results),
        "scenarios": [r.to_dict() for r in results],
        "claims": [
            "Verified GNOME positioned multi-monitor EIS region routing, negative-origin refusal, and gap refusal offline.",
            "Verified KDE position-omitted distinct-size monitor scaling and cross-monitor edge-barrier waypoint offline.",
            "Verified same-size monitor fail-closed refusal, mapping_id disambiguation, authorized 2-point cursor probe, and locked-cursor refusal offline.",
            "Verified revoked grant token invalidation, mid-session Session.Closed refusal, and fail-closed button_state_unreadable offline.",
            "Verified consent-wait cancellation and mid-drag cancellation (Escape + release) with zero restore-token leakage offline.",
        ],
        "limitations": [
            "Offline qualification against simulated GNOME/KDE D-Bus and EIS doubles; live GNOME Mutter and KDE KWin Wayland compositor acceptance remains host-specific.",
        ],
    }
    serialized = json.dumps(report, sort_keys=True)
    leaked = [s for s in secrets_to_check if s in serialized]
    report["token_redaction_clean"] = len(leaked) == 0
    if leaked:
        report["passed"] = False
    return report


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m jevdual.linux_portal_qualify",
        description="Run offline GNOME/KDE portal output-mapping, revocation, and cancellation qualification.",
    )
    parser.add_argument("--json", action="store_true", help="print full JSON qualification report")
    parser.add_argument("--output", type=Path, help="optional path to write JSON qualification report")
    args = parser.parse_args(list(argv) if argv is not None else None)
    report = run_portal_qualification()
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(
            f"portal qualification: {report['passed_count']}/{report['total_count']} passed "
            f"(token_redaction_clean={report['token_redaction_clean']})"
        )
        for sc in report["scenarios"]:
            mark = "PASS" if sc["passed"] else "FAIL"
            print(f"  [{mark}] {sc['name']}: {sc['detail']}")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
