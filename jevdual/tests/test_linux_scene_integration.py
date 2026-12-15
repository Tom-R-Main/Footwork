"""Synthetic offline regression tests for Linux filmed scene wiring, stale geometry,
owner/hit proof, and cancellation preservation (LSM1, LSM2)."""

from __future__ import annotations

import functools
import json
import socket
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Self

import pytest
from jevdual import ax as mac_ax
from jevdual import (
    browser_driver,
    coordination,
    filmed_scroll,
    linux_ax,
    linux_filmed,
    linux_guards,
    linux_pointer,
    posture,
    session,
)
from jevdual import filmed as fw_filmed


def _block_macos_scene_apis(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_a: Any, **_kw: Any) -> Any:
        raise AssertionError("macOS scene/AX/posture API must never run on Linux")

    for name in (
        "window_element",
        "frame_of",
        "is_main",
        "web_area",
        "web_area_frame",
        "web_area_at",
        "show_web_content",
    ):
        monkeypatch.setattr(mac_ax, name, boom)
    monkeypatch.setattr(posture, "frontmost_pid", boom)


def _monitors(scale_dp1: float = 1.25, ws0: int = 1, ws1: int = 2) -> list[dict[str, Any]]:
    return [
        {
            "id": 0,
            "name": "HDMI-A-1",
            "x": 0,
            "y": 0,
            "width": 1920,
            "height": 1080,
            "scale": 1.0,
            "transform": 0,
            "activeWorkspace": {"id": ws0},
            "disabled": False,
        },
        {
            "id": 1,
            "name": "DP-1",
            "x": 1920,
            "y": 0,
            "width": 2560,
            "height": 1440,
            "scale": scale_dp1,
            "transform": 0,
            "activeWorkspace": {"id": ws1},
            "disabled": False,
        },
    ]


class _FakeAtspiBrowserBus(linux_ax._Bus):
    def __init__(self, *, pid: int, nodes: dict[str, dict[str, Any]]) -> None:
        self.identity = "atspi-browser-1"
        self.pid = pid
        self.nodes = nodes

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def call(
        self,
        ref: tuple[str, str],
        interface: str,
        method: str,
        signature: str = "",
        body: tuple = (),
    ) -> tuple:
        if ref == linux_ax._DBUS:
            if method == "GetNameOwner":
                return (":1.0" if body[0] == "org.a11y.atspi.Registry" else body[0],)
            if method == "GetConnectionUnixProcessID":
                return (self.pid if body[0] == ":1.9" else 9999,)
        path = "/registry" if ref[1] == linux_ax._ROOT[1] else ref[1]
        if path not in self.nodes:
            raise linux_ax.AXError("accessibility_reply_unavailable", "missing node")
        node = self.nodes[path]
        if interface == "org.a11y.atspi.Document" and method == "GetAttributeValue":
            if "doc_url" in node and body == ("DocURL",):
                return (node["doc_url"],)
            raise linux_ax.AXError("invalid_reply", "DocURL unsupported")
        if method == "Get":
            if body == (linux_ax._ACCESSIBLE, "ChildCount"):
                return (("i", len(node.get("children", ()))),)
            if body == (linux_ax._ACCESSIBLE, "Parent"):
                return (("(so)", (":1.9", node["parent"])),)
        if method == "GetChildren":
            return ([(":1.9", child) for child in node.get("children", ())],)
        if method == "GetRoleName":
            return (node["role"],)
        if method == "GetExtents":
            return (node["frame"],)
        if method == "GetState":
            return ([node.get("state", (1 << 25) | (1 << 30)), 0],)
        raise linux_ax.AXError("invalid_reply", f"unexpected call {interface}.{method}")


def _browser_nodes(
    *,
    win_frame: tuple[int, int, int, int] = (100, 80, 1200, 900),
    web_frame: tuple[int, int, int, int] = (100, 168, 1200, 812),
    web_state: int = (1 << 25) | (1 << 30),
    doc_url: str | None = "https://example.test/app",
) -> dict[str, dict[str, Any]]:
    web_node: dict[str, Any] = {
        "role": "document web",
        "children": [],
        "parent": "/win",
        "frame": web_frame,
        "state": web_state,
    }
    if doc_url is not None:
        web_node["doc_url"] = doc_url
    return {
        "/registry": {"role": "desktop", "children": ["/app"]},
        "/app": {"role": "application", "children": ["/win"]},
        "/win": {"role": "frame", "children": ["/web"], "parent": "/app", "frame": win_frame},
        "/web": web_node,
    }


def _make_hypr_client(
    *,
    address: str = "0x55a8001",
    pid: int = 4242,
    stable_id: str = "18000042",
    x: float = 100.0,
    y: float = 80.0,
    width: float = 1200.0,
    height: float = 900.0,
    monitor: int = 0,
    workspace_id: int = 1,
    floating: bool = False,
    focus_history_id: int = 0,
    app_class: str = "google-chrome",
    xwayland: bool | None = False,
) -> linux_guards.HyprClient:
    return linux_guards.HyprClient(
        address=address,
        mapped=True,
        hidden=False,
        x=x,
        y=y,
        width=width,
        height=height,
        monitor=monitor,
        workspace_id=workspace_id,
        floating=floating,
        fullscreen=False,
        focus_history_id=focus_history_id,
        app_class=app_class,
        pid=pid,
        stable_id=stable_id,
        xwayland=xwayland,
    )


def _hypr_snapshot(
    clients: list[linux_guards.HyprClient],
    *,
    monitors_raw: list[dict[str, Any]] | None = None,
    active_address: str | None = "0x55a8001",
    active_pid: int | None = 4242,
    overlays: tuple[linux_guards.HyprLayerSurface, ...] = (),
) -> linux_filmed.HyprlandSceneSnapshot:
    mons = _monitors() if monitors_raw is None else monitors_raw
    return linux_filmed.HyprlandSceneSnapshot(
        clients=tuple(clients),
        active_workspaces=linux_guards.active_workspace_ids_by_monitor(mons),
        displays=tuple(linux_pointer.parse_hyprland_monitors(mons)),
        active_address=active_address,
        active_pid=active_pid,
        overlays=overlays,
    )


def test_browser_scene_change_dispatches_to_linux_without_macos_apis_and_persists_linux_scene(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _block_macos_scene_apis(monkeypatch)

    # On non-Linux, Filmed.to_record() omits linux_scene completely (macOS schema unchanged).
    mac_filmed = fw_filmed.Filmed(window=(0.0, 0.0, 800.0, 600.0), content=(0.0, 80.0, 800.0, 520.0))
    assert "linux_scene" not in mac_filmed.to_record()

    client = _make_hypr_client()
    snap = _hypr_snapshot([client])
    fake_sock = tmp_path / "hypr.sock"
    fake_sock.write_text("")
    nodes = _browser_nodes()

    monkeypatch.setattr(fw_filmed.sys, "platform", "linux")
    monkeypatch.setattr(session.sys, "platform", "linux")
    monkeypatch.setattr(linux_pointer, "hyprland_socket_path", lambda env=None: fake_sock)
    monkeypatch.setattr(linux_filmed, "_read_hyprland_snapshot", lambda _s: snap)
    monkeypatch.setattr(linux_filmed, "_default_process_start", lambda pid: f"start-{pid}")
    monkeypatch.setattr(linux_filmed.time, "sleep", lambda _s: None)
    monkeypatch.setattr(linux_ax, "_Bus", lambda: _FakeAtspiBrowserBus(pid=4242, nodes=nodes))

    state = session.SessionState(
        dir=str(tmp_path),
        app="Google Chrome",
        pid=4242,
        window_id=0x18000042,
        task="film chrome",
        mode="browser",
        posture="exclusive_desktop",
    )
    args = SimpleNamespace(keep_out=None, rest="100,100", type_delay_ms=65)
    assert session._filmed_setup(state, args) is None
    assert state.filmed is not None
    assert state.filmed["linux_scene"]["workspace_id"] == 1
    assert state.filmed["linux_scene"]["monitor_id"] == 0
    assert state.filmed["linux_scene"]["window_address"] == "0x55a8001"

    restored = fw_filmed.Filmed.from_record(json.loads(json.dumps(state.filmed)))
    # Production wiring: filmed.browser_scene_change -> linux_filmed.linux_filmed_scene_change
    assert fw_filmed.browser_scene_change(4242, 0x18000042, restored, "https://example.test/app#sec", (300.0, 300.0)) is None
    assert fw_filmed.browser_scene_change(4242, 0x18000042, restored, "https://example.test/app", (300.0, 300.0), delivered=True) is None

    # filmed_scroll._check_scene also reaches Linux scene verification without macOS APIs
    minimal = fw_filmed.Filmed(window=restored.window, content=restored.content)
    minimal.last_pointer = (300.0, 300.0)
    monkeypatch.setattr(minimal, "_hold", lambda _at: None)
    filmed_scroll._check_scene({"chrome_pid": 4242, "window_id": 0x18000042}, minimal, "https://example.test/app", [200.0, 132.0])


@pytest.mark.asyncio
async def test_browser_bridge_scene_uses_linux_and_preserves_cancellation(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _block_macos_scene_apis(monkeypatch)
    monkeypatch.setattr(fw_filmed.sys, "platform", "linux")

    client = _make_hypr_client()
    snap = _hypr_snapshot([client])
    fake_sock = tmp_path / "hypr.sock"
    fake_sock.write_text("")
    nodes = _browser_nodes()
    monkeypatch.setattr(linux_pointer, "hyprland_socket_path", lambda env=None: fake_sock)
    monkeypatch.setattr(linux_filmed, "_read_hyprland_snapshot", lambda _s: snap)
    monkeypatch.setattr(linux_filmed, "_default_process_start", lambda pid: f"start-{pid}")
    monkeypatch.setattr(linux_ax, "_Bus", lambda: _FakeAtspiBrowserBus(pid=4242, nodes=nodes))

    bridge = browser_driver.BrowserBridge(driver=None, pid=4242, window_id=0x18000042, operations=SimpleNamespace())
    bridge.filmed = fw_filmed.Filmed(
        window=(100.0, 80.0, 1200.0, 900.0),
        content=(100.0, 168.0, 1200.0, 812.0),
        linux_scene={
            "basis": "hyprland_ipc",
            "process_start": "start-4242",
            "window_address": "0x55a8001",
            "workspace_id": 1,
            "monitor_id": 0,
            "display_layout": [list(item) for item in linux_filmed._display_layout_signature(snap.displays)],
            "x11_desktop": None,
            "app_class": "google-chrome",
            "web_basis": "atspi_document_web",
        },
    )
    bridge.scene = functools.partial(fw_filmed.browser_scene_change, 4242, 0x18000042)

    # Intact Linux scene passes through BrowserBridge._scene
    await bridge._scene("https://example.test/app", (300.0, 300.0))

    # Revoked coordination claim MUST raise CoordinationError, NOT FilmedRefusal("scene_changed")!
    coord = coordination.Coordinator(tmp_path / "coord.sqlite")
    async with coord.claim("test", ["desktop"]) as claim:
        with coordination.activated(claim):
            coord.revoke(claim.token)
            with pytest.raises(coordination.CoordinationError):
                await bridge._scene("https://example.test/app", (300.0, 300.0))
            with pytest.raises(coordination.CoordinationError):
                linux_filmed.resolve_linux_filmed_geometry(
                    4242,
                    0x18000042,
                    hypr_socket=fake_sock,
                    hypr_snapshot_fn=lambda _s: snap,
                    process_start_fn=lambda _p: "start-4242",
                    sleep_fn=lambda _s: None,
                )

    # Mid-scene revocation (raised inside worker thread) also propagates CoordinationError
    def mid_scene_revoked(*_a: Any, **_kw: Any) -> str | None:
        raise coordination.CoordinationError("revoked mid-scene")

    bridge.scene = mid_scene_revoked
    with pytest.raises(coordination.CoordinationError):
        await bridge._scene("https://example.test/app", (300.0, 300.0))

    # BrowserBridge._locate also preserves CoordinationError instead of converting to refusal string
    async def cancelled_locate(**_kw: Any) -> Any:
        raise coordination.CoordinationError("revoked during locate")

    bridge.operations = SimpleNamespace(locate=cancelled_locate)
    bridge.target_id = "t1"
    bridge.tab_id = "tab1"
    with pytest.raises(coordination.CoordinationError):
        await bridge._locate("ref-1")


def test_linux_scene_rejects_stale_workspace_monitor_and_layout_with_identical_coords(
    tmp_path: Path,
) -> None:
    fake_sock = tmp_path / "h.sock"
    orig_client = _make_hypr_client(monitor=0, workspace_id=1)
    orig_snap = _hypr_snapshot([orig_client])
    filmed = fw_filmed.Filmed(
        window=(100.0, 80.0, 1200.0, 900.0),
        content=(100.0, 80.0, 1200.0, 900.0),
        linux_scene={
            "basis": "hyprland_ipc",
            "process_start": "start-4242",
            "window_address": "0x55a8001",
            "workspace_id": 1,
            "monitor_id": 0,
            "display_layout": [list(item) for item in linux_filmed._display_layout_signature(orig_snap.displays)],
            "x11_desktop": None,
            "app_class": "google-chrome",
            "web_basis": None,
        },
    )

    # 1) Workspace switched from 1 -> 5 (even though active workspace on monitor 0 is now 5 and coords are identical!)
    ws_moved = _make_hypr_client(monitor=0, workspace_id=5)
    ws_snap = _hypr_snapshot([ws_moved], monitors_raw=_monitors(ws0=5))
    err_ws = linux_filmed.linux_filmed_scene_change(
        4242,
        0x18000042,
        filmed,
        hypr_socket=fake_sock,
        hypr_snapshot_fn=lambda _s: ws_snap,
        process_start_fn=lambda _p: "start-4242",
    )
    assert err_ws is not None and err_ws.startswith("linux_workspace_changed:")

    # 2) Monitor changed from 0 -> 1 (even if coords stay identical!)
    mon_moved = _make_hypr_client(monitor=1, workspace_id=1)
    mon_snap = _hypr_snapshot([mon_moved], monitors_raw=_monitors(ws0=1, ws1=1))
    err_mon = linux_filmed.linux_filmed_scene_change(
        4242,
        0x18000042,
        filmed,
        hypr_socket=fake_sock,
        hypr_snapshot_fn=lambda _s: mon_snap,
        process_start_fn=lambda _p: "start-4242",
    )
    assert err_mon is not None and err_mon.startswith("linux_monitor_changed:")

    # 3) Monitor scale / layout changed (DP-1 changed from 1.25x to 1.5x)
    layout_snap = _hypr_snapshot([orig_client], monitors_raw=_monitors(scale_dp1=1.5))
    err_layout = linux_filmed.linux_filmed_scene_change(
        4242,
        0x18000042,
        filmed,
        hypr_socket=fake_sock,
        hypr_snapshot_fn=lambda _s: layout_snap,
        process_start_fn=lambda _p: "start-4242",
    )
    assert err_layout is not None and err_layout.startswith("linux_monitor_layout_changed:")


def test_linux_scene_owner_and_hit_proof_rejects_same_app_second_window_unfocused_and_overlays(
    tmp_path: Path,
) -> None:
    fake_sock = tmp_path / "h.sock"
    target = _make_hypr_client(address="0x55a8001", pid=4242, focus_history_id=1)
    # A SECOND floating Google Chrome window of the SAME PID & app_class covering (300, 300)!
    second_same_app = _make_hypr_client(
        address="0x55a8999",
        pid=4242,
        stable_id="18000099",
        x=200.0,
        y=200.0,
        width=400.0,
        height=300.0,
        floating=True,
        focus_history_id=0,
        app_class="google-chrome",
    )
    filmed = fw_filmed.Filmed(window=(100.0, 80.0, 1200.0, 900.0), content=(100.0, 80.0, 1200.0, 900.0))

    # 1) Same-app second window covers target point -> refused BEFORE and AFTER delivery!
    snap_occluded = _hypr_snapshot([target, second_same_app], active_address="0x55a8001", active_pid=4242)
    for delivered in (False, True):
        err = linux_filmed.linux_filmed_scene_change(
            4242,
            0x18000042,
            filmed,
            point=(300.0, 300.0),
            delivered=delivered,
            hypr_socket=fake_sock,
            hypr_snapshot_fn=lambda _s: snap_occluded,
            process_start_fn=lambda _p: "start-4242",
        )
        assert err is not None and err.startswith("linux_point_covered:"), (delivered, err)

    # 2) Unfocused window (empty active_address -> focus lost to empty workspace/desktop)
    snap_unfocused = _hypr_snapshot([target], active_address="", active_pid=None)
    err_unfocused = linux_filmed.linux_filmed_scene_change(
        4242,
        0x18000042,
        filmed,
        hypr_socket=fake_sock,
        hypr_snapshot_fn=lambda _s: snap_unfocused,
        process_start_fn=lambda _p: "start-4242",
    )
    assert err_unfocused is not None and err_unfocused.startswith("linux_window_unfocused:")

    # 3) Blocking overlay overlapping window even when point is None
    overlay = linux_guards.HyprLayerSurface("wofi", 3, 250.0, 250.0, 300.0, 200.0)
    snap_overlay = _hypr_snapshot([target], active_address="0x55a8001", active_pid=4242, overlays=(overlay,))
    err_ov = linux_filmed.linux_filmed_scene_change(
        4242,
        0x18000042,
        filmed,
        hypr_socket=fake_sock,
        hypr_snapshot_fn=lambda _s: snap_overlay,
        process_start_fn=lambda _p: "start-4242",
    )
    assert err_ov is not None and err_ov.startswith("linux_point_covered:")

    # 4) Lockscreen overlay refused even when delivered=True
    lock = linux_guards.HyprLayerSurface("hyprlock", 3, 0.0, 0.0, 1920.0, 1080.0)
    snap_lock = _hypr_snapshot([target], active_address="0x55a8001", active_pid=4242, overlays=(lock,))
    err_lock = linux_filmed.linux_filmed_scene_change(
        4242,
        0x18000042,
        filmed,
        delivered=True,
        hypr_socket=fake_sock,
        hypr_snapshot_fn=lambda _s: snap_lock,
        process_start_fn=lambda _p: "start-4242",
    )
    assert err_lock is not None and err_lock.startswith("linux_point_covered:")

    # 5) Point outside filmed.content refused
    snap_ok = _hypr_snapshot([target], active_address="0x55a8001", active_pid=4242)
    err_out = linux_filmed.linux_filmed_scene_change(
        4242,
        0x18000042,
        filmed,
        point=(1500.0, 300.0),
        hypr_socket=fake_sock,
        hypr_snapshot_fn=lambda _s: snap_ok,
        process_start_fn=lambda _p: "start-4242",
    )
    assert err_out is not None and err_out.startswith("linux_point_outside_scene:")


def test_x11_scene_enforces_desktop_focus_override_redirect_and_owner_hit_proof(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(linux_pointer, "hyprland_socket_path", lambda env=None: None)
    x11_geo = linux_ax.WindowGeometry(client=linux_ax.Frame(100, 80, 1200, 900))
    disp = [linux_pointer.LogicalDisplay(0, "x11-0", 0.0, 0.0, 1920.0, 1080.0, 1.0, 1920, 1080)]
    filmed = fw_filmed.Filmed(
        window=(100.0, 80.0, 1200.0, 900.0),
        content=(100.0, 80.0, 1200.0, 900.0),
        linux_scene={
            "basis": "x11_isolated",
            "process_start": "start-500",
            "window_address": None,
            "workspace_id": None,
            "monitor_id": None,
            "display_layout": [list(item) for item in linux_filmed._display_layout_signature(disp)],
            "x11_desktop": 0,
            "app_class": "Google-chrome",
            "web_basis": None,
        },
    )
    good_state = {
        "schema_version": 1,
        "viewable": True,
        "window_desktop": 0,
        "current_desktop": 0,
        "on_active_desktop": True,
        "active_window_id": 0x200001,
        "is_active": True,
        "app_class": "Google-chrome",
    }

    # Exact owner hit passes both before and after delivery
    for delivered in (False, True):
        assert (
            linux_filmed.linux_filmed_scene_change(
                500,
                0x200001,
                filmed,
                point=(300.0, 300.0),
                delivered=delivered,
                x11_window_fn=lambda _p, _w: x11_geo,
                x11_displays_fn=lambda: disp,
                x11_scene_fn=lambda _p, _w: good_state,
                x11_window_at_fn=lambda _pt: {
                    "window_id": 0x200001,
                    "pid": 500,
                    "app_class": "Google-chrome",
                    "override_redirect": False,
                },
                process_start_fn=lambda _p: "start-500",
            )
            is None
        )

    # Override-redirect untitled popup covering point -> refused before AND after delivery!
    for delivered in (False, True):
        err_or = linux_filmed.linux_filmed_scene_change(
            500,
            0x200001,
            filmed,
            point=(300.0, 300.0),
            delivered=delivered,
            x11_window_fn=lambda _p, _w: x11_geo,
            x11_displays_fn=lambda: disp,
            x11_scene_fn=lambda _p, _w: good_state,
            x11_window_at_fn=lambda _pt: {
                "window_id": 0x999999,
                "pid": None,
                "app_class": "",
                "override_redirect": True,
            },
            process_start_fn=lambda _p: "start-500",
        )
        assert err_or is not None and err_or.startswith("linux_point_covered:")

    # Second window of the SAME PID/app_class covering point -> refused!
    err_second = linux_filmed.linux_filmed_scene_change(
        500,
        0x200001,
        filmed,
        point=(300.0, 300.0),
        x11_window_fn=lambda _p, _w: x11_geo,
        x11_displays_fn=lambda: disp,
        x11_scene_fn=lambda _p, _w: good_state,
        x11_window_at_fn=lambda _pt: {
            "window_id": 0x200002,
            "pid": 500,
            "app_class": "Google-chrome",
            "override_redirect": False,
        },
        process_start_fn=lambda _p: "start-500",
    )
    assert err_second is not None and err_second.startswith("linux_point_covered:")

    # Desktop changed from 0 -> 1 (even if current_desktop is also 1!) -> stale workspace refused!
    moved_desk = {**good_state, "window_desktop": 1, "current_desktop": 1, "on_active_desktop": True}
    err_desk = linux_filmed.linux_filmed_scene_change(
        500,
        0x200001,
        filmed,
        x11_window_fn=lambda _p, _w: x11_geo,
        x11_displays_fn=lambda: disp,
        x11_scene_fn=lambda _p, _w: moved_desk,
        process_start_fn=lambda _p: "start-500",
    )
    assert err_desk is not None and err_desk.startswith("linux_workspace_changed:")

    # Unmapped / iconified window -> refused!
    unmapped = {**good_state, "viewable": False}
    err_unmap = linux_filmed.linux_filmed_scene_change(
        500,
        0x200001,
        filmed,
        x11_window_fn=lambda _p, _w: x11_geo,
        x11_displays_fn=lambda: disp,
        x11_scene_fn=lambda _p, _w: unmapped,
        process_start_fn=lambda _p: "start-500",
    )
    assert err_unmap is not None and err_unmap.startswith("linux_window_missing:")

    # Unfocused X11 window -> refused when not delivered!
    unfocused = {**good_state, "active_window_id": 0x333333, "is_active": False}
    err_unfoc = linux_filmed.linux_filmed_scene_change(
        500,
        0x200001,
        filmed,
        x11_window_fn=lambda _p, _w: x11_geo,
        x11_displays_fn=lambda: disp,
        x11_scene_fn=lambda _p, _w: unfocused,
        process_start_fn=lambda _p: "start-500",
    )
    assert err_unfoc is not None and err_unfoc.startswith("linux_window_unfocused:")

    # Explicit app_at_fn with empty compare_app fails closed (never silently skipped!)
    no_app_filmed = fw_filmed.Filmed(window=(100.0, 80.0, 1200.0, 900.0), content=(100.0, 80.0, 1200.0, 900.0))
    no_app_state = {**good_state, "app_class": ""}
    err_owner = linux_filmed.linux_filmed_scene_change(
        500,
        0x200001,
        no_app_filmed,
        point=(300.0, 300.0),
        x11_window_fn=lambda _p, _w: x11_geo,
        x11_displays_fn=lambda: disp,
        x11_scene_fn=lambda _p, _w: no_app_state,
        app_at_fn=lambda _pt: "xterm",
        process_start_fn=lambda _p: "start-500",
    )
    assert err_owner is not None and err_owner.startswith("linux_owner_unverified:")


def test_hyprland_never_silently_falls_back_to_unverified_x11_and_checks_atspi_visibility_and_url(
    tmp_path: Path,
) -> None:
    fake_sock = tmp_path / "h.sock"
    x11_geo = linux_ax.WindowGeometry(client=linux_ax.Frame(100, 80, 1200, 900))
    # Hyprland has NO XWayland client for pid 500 -> MUST fail closed instead of x11_isolated!
    empty_snap = _hypr_snapshot([])
    with pytest.raises(linux_filmed.LinuxFilmedRefusal) as exc_unverified:
        linux_filmed.resolve_linux_filmed_geometry(
            500,
            0x200001,
            hypr_socket=fake_sock,
            hypr_snapshot_fn=lambda _s: empty_snap,
            x11_window_fn=lambda _p, _w: x11_geo,
            process_start_fn=lambda _p: "start-500",
            sleep_fn=lambda _s: None,
        )
    assert exc_unverified.value.code == "linux_window_missing"

    # Hidden AT-SPI web area (VISIBLE=30 only, SHOWING=25 unset) is skipped -> linux_web_area_unavailable
    assert linux_filmed._STATE_SHOWING == (1 << 25)
    assert linux_filmed._STATE_TRANSIENT == (1 << 28)
    assert linux_filmed._STATE_VISIBLE == (1 << 30)
    client = _make_hypr_client()
    snap = _hypr_snapshot([client])
    hidden_nodes = _browser_nodes(web_state=1 << 30)  # VISIBLE only, SHOWING unset
    with pytest.raises(linux_filmed.LinuxFilmedRefusal) as exc_hidden:
        linux_filmed.resolve_linux_filmed_geometry(
            4242,
            0x18000042,
            mode="browser",
            hypr_socket=fake_sock,
            hypr_snapshot_fn=lambda _s: snap,
            process_start_fn=lambda _p: "start-4242",
            bus_factory=lambda: _FakeAtspiBrowserBus(pid=4242, nodes=hidden_nodes),
            sleep_fn=lambda _s: None,
        )
    assert exc_hidden.value.code == "linux_web_area_unavailable"

    # SHOWING (25) | TRANSIENT (28) without VISIBLE (30) is ALSO rejected (catches old bit-28 bug!)
    transient_only_nodes = _browser_nodes(web_state=(1 << 25) | (1 << 28))
    with pytest.raises(linux_filmed.LinuxFilmedRefusal) as exc_transient:
        linux_filmed.resolve_linux_filmed_geometry(
            4242,
            0x18000042,
            mode="browser",
            hypr_socket=fake_sock,
            hypr_snapshot_fn=lambda _s: snap,
            process_start_fn=lambda _p: "start-4242",
            bus_factory=lambda: _FakeAtspiBrowserBus(pid=4242, nodes=transient_only_nodes),
            sleep_fn=lambda _s: None,
        )
    assert exc_transient.value.code == "linux_web_area_unavailable"

    # Browser with 1 hidden background tab (VISIBLE=30 only) + 1 active visible tab (SHOWING=25 | VISIBLE=30)
    # filters out the hidden tab and resolves uniquely to the active visible tab!
    two_tab_nodes = {
        "/registry": {"role": "desktop", "children": ["/app"]},
        "/app": {"role": "application", "children": ["/win"]},
        "/win": {"role": "frame", "children": ["/bg_tab", "/fg_tab"], "parent": "/app", "frame": (100, 80, 1200, 900)},
        "/bg_tab": {
            "role": "document web",
            "children": [],
            "parent": "/win",
            "frame": (100, 168, 1200, 812),
            "state": 1 << 30,  # VISIBLE only, not SHOWING
        },
        "/fg_tab": {
            "role": "document web",
            "children": [],
            "parent": "/win",
            "frame": (100, 168, 1200, 812),
            "state": (1 << 25) | (1 << 30),  # SHOWING | VISIBLE, TRANSIENT=0
        },
    }
    geo_active_tab = linux_filmed.resolve_linux_filmed_geometry(
        4242,
        0x18000042,
        mode="browser",
        hypr_socket=fake_sock,
        hypr_snapshot_fn=lambda _s: snap,
        process_start_fn=lambda _p: "start-4242",
        bus_factory=lambda: _FakeAtspiBrowserBus(pid=4242, nodes=two_tab_nodes),
        sleep_fn=lambda _s: None,
    )
    assert geo_active_tab.content == (100.0, 168.0, 1200.0, 812.0)

    # AT-SPI DocURL mismatch refuses pre-delivery scene check
    filmed = fw_filmed.Filmed(window=(100.0, 80.0, 1200.0, 900.0), content=(100.0, 168.0, 1200.0, 812.0))
    wrong_url_nodes = _browser_nodes(doc_url="https://other.example/login")
    err_url = linux_filmed.linux_filmed_scene_change(
        4242,
        0x18000042,
        filmed,
        mode="browser",
        url="https://example.test/app",
        hypr_socket=fake_sock,
        hypr_snapshot_fn=lambda _s: snap,
        process_start_fn=lambda _p: "start-4242",
        bus_factory=lambda: _FakeAtspiBrowserBus(pid=4242, nodes=wrong_url_nodes),
    )
    assert err_url is not None and err_url.startswith("linux_url_mismatch:")


def test_hyprland_input_guard_detects_empty_workspace_focus_loss_and_layout_change() -> None:
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="fw-ig2-") as td:
        sock_path = Path(td) / "h.sock"
        state: dict[str, Any] = {
            "active": {"address": "0x2001"},
            "layers": {},
            "monitors": _monitors(scale_dp1=1.25, ws0=1, ws1=2),
        }
        stop = threading.Event()
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(str(sock_path))
        srv.listen(8)
        srv.settimeout(0.1)

        def serve() -> None:
            while not stop.is_set():
                try:
                    conn, _ = srv.accept()
                except TimeoutError:
                    continue
                except OSError:
                    break
                with conn:
                    cmd = conn.recv(1024).decode("utf-8")
                    if cmd == "j/activewindow":
                        conn.sendall(json.dumps(state["active"]).encode("utf-8"))
                    elif cmd == "j/layers":
                        conn.sendall(json.dumps(state["layers"]).encode("utf-8"))
                    elif cmd == "j/monitors":
                        conn.sendall(json.dumps(state["monitors"]).encode("utf-8"))
                    else:
                        conn.sendall(b"{}")

        t = threading.Thread(target=serve, daemon=True)
        t.start()
        try:
            guard = linux_guards.HyprlandInputGuard(socket_path=sock_path)
            assert guard.foreign_input() is None

            # Focus lost to empty workspace ({})
            state["active"] = {}
            assert guard.foreign_input() == "focus_lost"

            # Restore focus, then switch workspace on monitor 0
            state["active"] = {"address": "0x2001"}
            state["monitors"] = _monitors(scale_dp1=1.25, ws0=3, ws1=2)
            assert guard.foreign_input() == "workspace_changed"

            # Restore workspace, then change DP-1 backing scale
            state["monitors"] = _monitors(scale_dp1=1.5, ws0=1, ws1=2)
            assert guard.foreign_input() == "monitor_layout_changed"
        finally:
            stop.set()
            srv.close()
            t.join(timeout=2)
