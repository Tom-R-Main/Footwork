"""Tests for GNOME/KDE portal output mapping, same-size monitors, revoked grant, cancellation & harness (WLB3)."""

from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest
from jevdual import linux_portal_pointer, linux_portal_qualify
from jevdual.linux_pointer import LogicalDisplay
from jevdual.linux_portal_pointer import (
    EisRegion,
    PortalGrantRevoked,
    PortalOutputMappingAmbiguous,
    PortalOutputMappingError,
    PortalRemoteDesktopPoster,
    PortalRequestCancelled,
    PortalStream,
    RedactedToken,
    parse_portal_streams,
    resolve_portal_outputs,
    route_eis_point,
    save_restore_token,
)
from jevdual.linux_portal_qualify import SimulatedPortalClient


def test_portal_qualification_harness_passes_all_scenarios_and_redacts_tokens(tmp_path: Path) -> None:
    report = linux_portal_qualify.run_portal_qualification()
    assert report["passed"] is True
    assert report["passed_count"] == report["total_count"] == 10
    assert report["token_redaction_clean"] is True

    out_path = tmp_path / "portal-qual.json"
    rc = linux_portal_qualify.main(["--output", str(out_path)])
    assert rc == 0
    written = json.loads(out_path.read_text(encoding="utf-8"))
    assert written["passed"] is True
    assert written["total_count"] == 10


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
    portal = SimulatedPortalClient(
        streams=(PortalStream(1, (0.0, 0.0), (1920.0, 1080.0)),),
        devices=1,  # keyboard only; pointer bit (2) missing!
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
