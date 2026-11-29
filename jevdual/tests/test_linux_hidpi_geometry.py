"""Deterministic unit tests for Linux logical HiDPI multi-monitor coordinates (FW-L2)."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from jevdual import linux_pointer, pointer_trace

#: Exact monitor layout observed on omarchy in FW-L0 (HDMI-A-1 @ 1.0x + DP-1 @ 1.25x).
OMARCHY_MONITORS = [
    {
        "id": 0,
        "name": "HDMI-A-1",
        "x": 0,
        "y": 0,
        "width": 1920,
        "height": 1080,
        "scale": 1.0,
        "transform": 0,
        "refreshRate": 60.0,
        "disabled": False,
    },
    {
        "id": 1,
        "name": "DP-1",
        "x": 1920,
        "y": 0,
        "width": 2560,
        "height": 1440,
        "scale": 1.25,
        "transform": 0,
        "refreshRate": 59.951,
        "disabled": False,
    },
]


def test_parse_omarchy_mixed_fractional_hidpi_monitors() -> None:
    displays = linux_pointer.parse_hyprland_monitors(json.dumps(OMARCHY_MONITORS))
    assert len(displays) == 2

    hdmi, dp = displays
    assert hdmi.bounds == (0.0, 0.0, 1920.0, 1080.0)
    assert hdmi.backing_scale == 1.0
    assert dp.bounds == (1920.0, 0.0, 2048.0, 1152.0)
    assert dp.backing_scale == 1.25

    extent = linux_pointer.desktop_extent(displays)
    assert (extent.min_x, extent.min_y, extent.width, extent.height) == (0.0, 0.0, 3968.0, 1152.0)


def test_rotated_transform_swaps_axes_and_disabled_monitors_are_skipped() -> None:
    payload = [
        {"id": 0, "name": "OFF", "x": 0, "y": 0, "width": 1920, "height": 1080, "scale": 1.0, "disabled": True},
        {
            "id": 1,
            "name": "PORTRAIT",
            "x": -1080,
            "y": 0,
            "width": 2560,
            "height": 1440,
            "scale": 1.25,
            "transform": 1,
            "disabled": False,
        },
        {
            "id": 2,
            "name": "MAIN",
            "x": 0,
            "y": 0,
            "width": 1920,
            "height": 1080,
            "scale": 1.0,
            "transform": 2,
            "disabled": False,
        },
    ]
    displays = linux_pointer.parse_hyprland_monitors(payload)
    assert [d.name for d in displays] == ["PORTRAIT", "MAIN"]
    # transform=1 swaps 2560x1440 -> 1440x2560, then / 1.25 -> 1152x2048
    assert displays[0].bounds == (-1080.0, 0.0, 1152.0, 2048.0)
    assert displays[1].bounds == (0.0, 0.0, 1920.0, 1080.0)

    extent = linux_pointer.desktop_extent(displays)
    assert (extent.min_x, extent.min_y, extent.max_x, extent.max_y) == (-1080.0, 0.0, 1920.0, 2048.0)


def test_logical_to_virtual_pointer_extent_mapping_roundtrip_and_negative_offsets() -> None:
    displays = linux_pointer.parse_hyprland_monitors(OMARCHY_MONITORS)
    extent = linux_pointer.desktop_extent(displays)

    # Fractional point on DP-1 (1.25x monitor starting at logical x=1920)
    for lx, ly in ((0.0, 0.0), (960.0, 540.0), (1920.0, 0.0), (2930.4, 580.8), (3968.0, 1152.0)):
        vx, vy, ex, ey = linux_pointer.logical_to_virtual_pointer(lx, ly, extent)
        assert 0 <= vx <= ex and 0 <= vy <= ey
        rec_x = extent.min_x + (vx / ex) * extent.width
        rec_y = extent.min_y + (vy / ey) * extent.height
        assert abs(rec_x - lx) <= 0.1
        assert abs(rec_y - ly) <= 0.1

    # Negative-offset monitor layout maps cleanly to non-negative uint32 virtual pointer coordinates
    neg_extent = linux_pointer.DesktopExtent(min_x=-1920.0, min_y=-500.0, width=3968.0, height=1652.0)
    vx, vy, ex, ey = linux_pointer.logical_to_virtual_pointer(-1920.0, -500.0, neg_extent)
    assert (vx, vy) == (0, 0)
    vx2, vy2, ex2, ey2 = linux_pointer.logical_to_virtual_pointer(0.0, 0.0, neg_extent)
    assert abs((neg_extent.min_x + (vx2 / ex2) * neg_extent.width) - 0.0) <= 0.1
    assert abs((neg_extent.min_y + (vy2 / ey2) * neg_extent.height) - 0.0) <= 0.1


def test_logical_to_virtual_pointer_refuses_out_of_bounds_or_non_finite() -> None:
    extent = linux_pointer.desktop_extent(linux_pointer.parse_hyprland_monitors(OMARCHY_MONITORS))
    with pytest.raises(ValueError, match="outside desktop extent"):
        linux_pointer.logical_to_virtual_pointer(4000.0, 100.0, extent)
    with pytest.raises(ValueError, match="outside desktop extent"):
        linux_pointer.logical_to_virtual_pointer(-1.0, 100.0, extent)
    with pytest.raises(ValueError, match="finite"):
        linux_pointer.logical_to_virtual_pointer(float("nan"), 100.0, extent)


def test_monitor_buffer_pixel_conversion_and_trace_scale_lookup(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    displays = linux_pointer.parse_hyprland_monitors(OMARCHY_MONITORS)
    # Point inside DP-1: logical (2930, 580) -> monitor-local (1010, 580) -> buffer px @1.25x = (1262.5, 725.0)
    hit = linux_pointer.logical_to_monitor_buffer_px((2930.0, 580.0), displays)
    assert hit is not None
    disp, bx, by = hit
    assert disp.name == "DP-1" and (bx, by) == (1262.5, 725.0)

    # Point inside HDMI-A-1: logical (500, 300) -> buffer px @1.0x = (500.0, 300.0)
    hit_hdmi = linux_pointer.logical_to_monitor_buffer_px((500.0, 300.0), displays)
    assert hit_hdmi is not None and hit_hdmi[0].name == "HDMI-A-1" and hit_hdmi[1:] == (500.0, 300.0)

    # GestureTrace.scale_at uses linux_display_geometry cleanly across both monitors
    monkeypatch.setattr(pointer_trace.sys, "platform", "linux")
    monkeypatch.setattr(linux_pointer, "linux_logical_displays", lambda: displays)
    filmed = SimpleNamespace(trace_path=str(tmp_path / "t.jsonl"), window=(1920, 0, 2048, 1152), content=(1920, 0))
    trace = pointer_trace.GestureTrace(filmed, "approach", "btn", (500.0, 300.0), (2930.0, 580.0))
    assert trace.record["geometry_complete"] is True
    assert trace.record["backing_scale"] == 1.25
    assert trace.scale_at((500.0, 300.0)) == 1.0
    assert trace.scale_at((2930.0, 580.0)) == 1.25
    assert trace.scale_at((5000.0, 5000.0)) is None


def test_hyprland_socket_path_rejects_traversal(tmp_path) -> None:
    rt = tmp_path / "rt"
    (rt / "hypr" / "sig123").mkdir(parents=True)
    sock = rt / "hypr" / "sig123" / ".socket.sock"
    sock.write_text("")
    assert linux_pointer.hyprland_socket_path({"XDG_RUNTIME_DIR": str(rt), "HYPRLAND_INSTANCE_SIGNATURE": "sig123"}) == sock
    assert linux_pointer.hyprland_socket_path({"XDG_RUNTIME_DIR": str(rt), "HYPRLAND_INSTANCE_SIGNATURE": "../escape"}) is None
    assert linux_pointer.hyprland_socket_path({"XDG_RUNTIME_DIR": str(rt), "HYPRLAND_INSTANCE_SIGNATURE": "/abs/path"}) is None
