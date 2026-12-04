"""Unit and negative-control tests for Linux window-bounds, recipient hit-test & foreign-input guards (FW-L6)."""

from __future__ import annotations

import json
import socket
import tempfile
import threading
from pathlib import Path

import pytest
from jevdual import linux_guards, point_drag
from jevdual.linux_wayland_pointer import WlrVirtualPointerPoster

from tests.test_linux_wayland_pointer import _MockHyprlandServer, _MockWaylandServer

MONITORS = [
    {"id": 0, "name": "HDMI-A-1", "activeWorkspace": {"id": 1}, "disabled": False},
    {"id": 1, "name": "DP-1", "activeWorkspace": {"id": 2}, "disabled": False},
]

CLIENTS = [
    {
        "address": "0x1001",
        "mapped": True,
        "hidden": False,
        "at": [12, 38],
        "size": [1896, 1030],
        "monitor": 0,
        "workspace": {"id": 1},
        "floating": False,
        "fullscreen": 0,
        "focusHistoryID": 1,
        "class": "google-chrome",
        "pid": 1001,
        "stableId": "1800000a",
    },
    {
        "address": "0x1002",
        "mapped": True,
        "hidden": False,
        "at": [12, 38],
        "size": [1896, 1030],
        "monitor": 0,
        "workspace": {"id": 9},  # inactive workspace!
        "floating": True,
        "fullscreen": 0,
        "focusHistoryID": 0,
        "class": "firefox",
        "pid": 1002,
        "stableId": "1800000b",
    },
    {
        "address": "0x2001",
        "mapped": True,
        "hidden": False,
        "at": [2000, 100],
        "size": [900, 700],
        "monitor": 1,
        "workspace": {"id": 2},
        "floating": False,
        "fullscreen": 0,
        "focusHistoryID": 2,
        "class": "demogeek",
        "pid": 2001,
        "stableId": "18000008",
    },
    {
        "address": "0x2002",
        "mapped": True,
        "hidden": False,
        "at": [2200, 200],
        "size": [400, 300],
        "monitor": 1,
        "workspace": {"id": 2},
        "floating": True,
        "fullscreen": 0,
        "focusHistoryID": 3,
        "class": "polkit-gnome-authentication-agent-1",
        "pid": 2002,
        "stableId": "1800000c",
    },
]


def test_hyprland_recipient_respects_active_workspace_zorder_and_chrome_normalization() -> None:
    clients = linux_guards.parse_hyprland_clients(CLIENTS)
    active_ws = linux_guards.active_workspace_ids_by_monitor(MONITORS)

    # Inactive workspace floating firefox (ws 9) must NOT mask active google-chrome (ws 1)
    found = linux_guards.resolve_hyprland_app_at((500.0, 500.0), clients, active_workspaces=active_ws)
    assert found == "Google Chrome"
    assert point_drag.same_app(found, "Chrome")
    assert point_drag.same_app(found, "Google Chrome")
    assert not point_drag.same_app("chromium", "Google Chrome")

    # Floating prompt on DP-1 covers underlying tiled demogeek -> point_covered negative control
    covered = linux_guards.resolve_hyprland_app_at((2300.0, 300.0), clients, active_workspaces=active_ws)
    assert covered == "polkit-gnome-authentication-agent-1"
    assert not point_drag.same_app(covered, "demogeek")

    # Outside the floating prompt, underlying tiled demogeek is resolved cleanly
    uncovered = linux_guards.resolve_hyprland_app_at((2050.0, 150.0), clients, active_workspaces=active_ws)
    assert uncovered == "demogeek"

    # Empty desktop point raises LookupError -> recipient_unreadable
    with pytest.raises(LookupError, match="no active Hyprland window"):
        linux_guards.resolve_hyprland_app_at((3800.0, 1100.0), clients, active_workspaces=active_ws)


def test_overlay_layer_blocks_underlying_application() -> None:
    clients = linux_guards.parse_hyprland_clients(CLIENTS)
    active_ws = linux_guards.active_workspace_ids_by_monitor(MONITORS)
    layers_payload = {
        "HDMI-A-1": {
            "levels": {
                "2": [{"namespace": "waybar", "x": 0, "y": 0, "w": 1920, "h": 30}],
                "3": [{"namespace": "rofi", "x": 400, "y": 400, "w": 500, "h": 400}],
            }
        }
    }
    overlays = linux_guards.parse_hyprland_overlay_layers(layers_payload)
    assert len(overlays) == 1 and overlays[0].namespace == "rofi"

    found = linux_guards.resolve_hyprland_app_at(
        (500.0, 500.0), clients, active_workspaces=active_ws, overlay_layers=overlays
    )
    assert found == "overlay:rofi"
    assert not point_drag.same_app(found, "Google Chrome")


def test_hyprland_window_bounds_matches_stable_id_and_rejects_wrong_pid() -> None:
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="fw-gd-") as td:
        sock_path = Path(td) / "h.sock"
        stop = threading.Event()
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(str(sock_path))
        srv.listen(4)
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
                    if cmd == "j/clients":
                        conn.sendall(json.dumps(CLIENTS).encode("utf-8"))
                    else:
                        conn.sendall(b"{}")

        t = threading.Thread(target=serve, daemon=True)
        t.start()
        try:
            bounds = linux_guards.hyprland_window_bounds(2001, 0x18000008, socket_path=sock_path)
            assert bounds == (2000.0, 100.0, 900.0, 700.0)
            with pytest.raises(LookupError):
                linux_guards.hyprland_window_bounds(9999, 0x18000008, socket_path=sock_path)
        finally:
            stop.set()
            srv.close()
            t.join(timeout=2)


def test_hyprland_input_guard_detects_focus_change_and_new_overlay() -> None:
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="fw-ig-") as td:
        sock_path = Path(td) / "h.sock"
        state = {"active": {"address": "0x2001"}, "layers": {}}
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
                    else:
                        conn.sendall(b"{}")

        t = threading.Thread(target=serve, daemon=True)
        t.start()
        try:
            guard = linux_guards.HyprlandInputGuard(socket_path=sock_path)
            assert guard.foreign_input() is None

            # Focus stolen by another window mid-gesture
            state["active"] = {"address": "0x9999"}
            assert guard.foreign_input() == "focus_changed:0x9999"

            # Reset active window, then pop up an overlay prompt (e.g. hyprlock/launcher)
            state["active"] = {"address": "0x2001"}
            assert guard.foreign_input() is None
            state["layers"] = {
                "DP-1": {"levels": {"3": [{"namespace": "hyprlock", "x": 1920, "y": 0, "w": 2048, "h": 1152}]}}
            }
            assert guard.foreign_input() == "overlay_appeared:hyprlock"
        finally:
            stop.set()
            srv.close()
            t.join(timeout=2)


def test_wlr_poster_button_state_fails_closed_on_errored_release() -> None:
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="fw-btn-") as td:
        base = Path(td)
        hypr = _MockHyprlandServer(base / "h.sock")
        wl = _MockWaylandServer(base / "w-1", hypr, advertise_vp=True)
        try:
            poster = WlrVirtualPointerPoster(wayland_socket=wl.path, hypr_socket=hypr.path)
            poster.down(2500.0, 500.0)
            assert poster.left_button_down() is True
            # Simulate compositor disconnect before release -> up() raises and left_button_down() fails closed
            poster._client.close()
            with pytest.raises(OSError):
                poster.up(2500.0, 500.0)
            with pytest.raises(RuntimeError, match="button_state_unreadable"):
                poster.left_button_down()
        finally:
            wl.close()
            hypr.close()
