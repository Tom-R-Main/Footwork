"""Offline tests for real Linux filmed window geometry without macOS APIs (WLB1)."""

from __future__ import annotations

import json
import socket
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Self

import pytest
from jevdual import ax as mac_ax
from jevdual import filmed as fw_filmed
from jevdual import linux_ax, linux_filmed, linux_guards, linux_pointer, session


class _FakeAtspiBus(linux_ax._Bus):
    """In-process AT-SPI bus double for Linux browser web-area verification."""

    def __init__(self, *, pid: int, nodes: dict[str, dict[str, Any]]) -> None:
        self.identity = "atspi-bus-1"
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
                return (self.pid if body[0] == ":1.7" else 9999,)
        path = "/registry" if ref[1] == linux_ax._ROOT[1] else ref[1]
        if path not in self.nodes:
            raise linux_ax.AXError("accessibility_reply_unavailable", "missing node")
        node = self.nodes[path]
        if method == "Get":
            if body == (linux_ax._ACCESSIBLE, "ChildCount"):
                return (("i", len(node.get("children", ()))),)
            if body == (linux_ax._ACCESSIBLE, "Parent"):
                return (("(so)", (":1.7", node["parent"])),)
        if method == "GetChildren":
            return ([(":1.7", child) for child in node.get("children", ())],)
        if method == "GetRoleName":
            return (node["role"],)
        if method == "GetExtents":
            return (node["frame"],)
        if method == "GetState":
            return ([node.get("state", (1 << 25) | (1 << 30)), 0],)
        raise AssertionError((ref, interface, method, signature, body))


class _MockHyprServer:
    def __init__(self, path: Path, clients: list[dict[str, Any]], monitors: list[dict[str, Any]]) -> None:
        self.path = path
        self.clients = clients
        self.monitors = monitors
        self.queries: list[str] = []
        self._stop = threading.Event()
        self._srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._srv.bind(str(path))
        self._srv.listen(8)
        self._srv.settimeout(0.05)
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self) -> None:
        while not self._stop.is_set():
            try:
                conn, _ = self._srv.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            with conn:
                cmd = conn.recv(1024).decode("utf-8")
                self.queries.append(cmd)
                if cmd == "j/clients":
                    conn.sendall(json.dumps(self.clients).encode("utf-8"))
                elif cmd == "j/monitors":
                    conn.sendall(json.dumps(self.monitors).encode("utf-8"))
                else:
                    conn.sendall(b"{}")

    def close(self) -> None:
        self._stop.set()
        self._srv.close()
        self._thread.join(timeout=2)


def _block_macos_ax(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_a: Any, **_kw: Any) -> Any:
        raise AssertionError("macOS ax API must never be called on Linux")

    for name in ("window_element", "frame_of", "web_area_frame", "web_area", "web_area_at", "show_web_content"):
        monkeypatch.setattr(mac_ax, name, boom)


def _monitors_payload() -> list[dict[str, Any]]:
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
            "activeWorkspace": {"id": 1},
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
            "activeWorkspace": {"id": 2},
            "disabled": False,
        },
    ]


def test_filmed_setup_linux_hyprland_native_no_macos_apis(monkeypatch: pytest.MonkeyPatch) -> None:
    _block_macos_ax(monkeypatch)
    clients = [
        {
            "address": "0x55a8001",
            "mapped": True,
            "hidden": False,
            "at": [2000, 120],
            "size": [1280, 720],
            "monitor": 1,
            "workspace": {"id": 2},
            "floating": False,
            "fullscreen": 0,
            "focusHistoryID": 0,
            "class": "demogeek",
            "pid": 4242,
            "stableId": "18000042",
        }
    ]
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="fw-lf-") as td:
        srv = _MockHyprServer(Path(td) / "h.sock", clients, _monitors_payload())
        try:
            monkeypatch.setattr(session.sys, "platform", "linux")
            monkeypatch.setattr(linux_pointer, "hyprland_socket_path", lambda env=None: srv.path)
            monkeypatch.setattr(linux_filmed, "_default_process_start", lambda pid: f"proc-{pid}-start")
            monkeypatch.setattr(linux_filmed.time, "sleep", lambda _s: None)

            state = session.SessionState(
                dir=td,
                app="demogeek",
                pid=4242,
                window_id=0x18000042,
                task="film demogeek",
                mode="native",
                posture="exclusive_desktop",
            )
            args = SimpleNamespace(keep_out="20,30,100,80", rest="300,250", type_delay_ms=55)
            refusal = session._filmed_setup(state, args)
            assert refusal is None
            assert state.filmed is not None
            rec = fw_filmed.Filmed.from_record(state.filmed)
            assert rec.window == (2000.0, 120.0, 1280.0, 720.0)
            assert rec.content == (2000.0, 120.0, 1280.0, 720.0)
            assert rec.keep_out == (2020.0, 150.0, 100.0, 80.0)
            assert rec.rest == (2300.0, 370.0)
            assert rec.type_delay_ms == 55
            # Fresh matching queried j/clients at least twice for stability
            assert srv.queries.count("j/clients") >= 2
        finally:
            srv.close()


def test_filmed_setup_linux_browser_requires_verified_web_area_and_refuses_window_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _block_macos_ax(monkeypatch)
    monkeypatch.setattr(session.sys, "platform", "linux")
    monkeypatch.setattr(linux_pointer, "hyprland_socket_path", lambda env=None: None)
    monkeypatch.setattr(linux_filmed, "_default_process_start", lambda pid: f"proc-{pid}-start")
    monkeypatch.setattr(linux_filmed.time, "sleep", lambda _s: None)

    x11_geo = linux_ax.WindowGeometry(
        client=linux_ax.Frame(100, 80, 1200, 900),
        decorated=linux_ax.Frame(98, 50, 1204, 932),
    )
    disp = [linux_pointer.LogicalDisplay(0, "x11-0", 0.0, 0.0, 1920.0, 1080.0, 1.0, 1920, 1080)]

    # 1) Browser with NO AT-SPI web area -> typed refusal linux_web_area_unavailable (never substitutes window!)
    no_web_nodes = {
        "/registry": {"role": "desktop", "children": ["/app"]},
        "/app": {"role": "application", "children": ["/win"]},
        "/win": {"role": "frame", "children": ["/toolbar"], "parent": "/app", "frame": (100, 80, 1200, 900)},
        "/toolbar": {"role": "tool bar", "children": [], "parent": "/win", "frame": (100, 80, 1200, 60)},
    }
    with pytest.raises(linux_filmed.LinuxFilmedRefusal) as exc_missing:
        linux_filmed.resolve_linux_filmed_geometry(
            500,
            0x200001,
            mode="browser",
            x11_window_fn=lambda _p, _w: x11_geo,
            x11_displays_fn=lambda: disp,
            process_start_fn=lambda _p: "start-500",
            bus_factory=lambda: _FakeAtspiBus(pid=500, nodes=no_web_nodes),
            sleep_fn=lambda _s: None,
        )
    assert exc_missing.value.code == "linux_web_area_unavailable"

    # 2) Browser with verified AT-SPI document web strictly inside window -> succeeds with web origin!
    good_web_nodes = {
        "/registry": {"role": "desktop", "children": ["/app"]},
        "/app": {"role": "application", "children": ["/win"]},
        "/win": {"role": "frame", "children": ["/web"], "parent": "/app", "frame": (100, 80, 1200, 900)},
        "/web": {"role": "document web", "children": [], "parent": "/win", "frame": (100, 168, 1200, 812)},
    }
    geo = linux_filmed.resolve_linux_filmed_geometry(
        500,
        0x200001,
        mode="browser",
        x11_window_fn=lambda _p, _w: x11_geo,
        x11_displays_fn=lambda: disp,
        process_start_fn=lambda _p: "start-500",
        bus_factory=lambda: _FakeAtspiBus(pid=500, nodes=good_web_nodes),
        sleep_fn=lambda _s: None,
    )
    assert geo.window == (98.0, 50.0, 1204.0, 932.0)
    assert geo.content == (100.0, 168.0, 1200.0, 812.0)
    assert geo.web_basis == "atspi_document_web"

    # 3) Browser with TWO web areas -> typed refusal linux_web_area_ambiguous
    ambig_web_nodes = {
        "/registry": {"role": "desktop", "children": ["/app"]},
        "/app": {"role": "application", "children": ["/win"]},
        "/win": {"role": "frame", "children": ["/web1", "/web2"], "parent": "/app", "frame": (100, 80, 1200, 900)},
        "/web1": {"role": "document web", "children": [], "parent": "/win", "frame": (100, 168, 600, 812)},
        "/web2": {"role": "document web", "children": [], "parent": "/win", "frame": (700, 168, 600, 812)},
    }
    with pytest.raises(linux_filmed.LinuxFilmedRefusal) as exc_ambig:
        linux_filmed.resolve_linux_filmed_geometry(
            500,
            0x200001,
            mode="browser",
            x11_window_fn=lambda _p, _w: x11_geo,
            x11_displays_fn=lambda: disp,
            process_start_fn=lambda _p: "start-500",
            bus_factory=lambda: _FakeAtspiBus(pid=500, nodes=ambig_web_nodes),
            sleep_fn=lambda _s: None,
        )
    assert exc_ambig.value.code == "linux_web_area_ambiguous"

    # 4) Web area outside verified window -> typed refusal linux_web_area_unavailable
    outside_web_nodes = {
        "/registry": {"role": "desktop", "children": ["/app"]},
        "/app": {"role": "application", "children": ["/win"]},
        "/win": {"role": "frame", "children": ["/web"], "parent": "/app", "frame": (100, 80, 1200, 900)},
        "/web": {"role": "document web", "children": [], "parent": "/win", "frame": (2000, 168, 1200, 812)},
    }
    with pytest.raises(linux_filmed.LinuxFilmedRefusal) as exc_out:
        linux_filmed.resolve_linux_filmed_geometry(
            500,
            0x200001,
            mode="browser",
            x11_window_fn=lambda _p, _w: x11_geo,
            x11_displays_fn=lambda: disp,
            process_start_fn=lambda _p: "start-500",
            bus_factory=lambda: _FakeAtspiBus(pid=500, nodes=outside_web_nodes),
            sleep_fn=lambda _s: None,
        )
    assert exc_out.value.code == "linux_web_area_unavailable"


def test_filmed_linux_typed_refusals_inactive_ambiguous_unstable_and_identity_lost() -> None:
    displays = tuple(linux_pointer.parse_hyprland_monitors(_monitors_payload()))
    active_ws = {0: 1, 1: 2}
    fake_sock = Path("/tmp/unused-fake-hypr.sock")

    # 1) Inactive workspace refusal
    inactive_client = linux_guards.HyprClient(
        address="0x1", mapped=True, hidden=False, x=10, y=10, width=800, height=600,
        monitor=0, workspace_id=9, floating=False, fullscreen=False, focus_history_id=0,
        app_class="mousepad", pid=101, stable_id="18000001",
    )
    with pytest.raises(linux_filmed.LinuxFilmedRefusal) as exc_ws:
        linux_filmed.resolve_linux_filmed_geometry(
            101,
            0x18000001,
            hypr_socket=fake_sock,
            hypr_snapshot_fn=lambda _s: ([inactive_client], active_ws, displays),
            process_start_fn=lambda _p: "start-101",
            sleep_fn=lambda _s: None,
        )
    assert exc_ws.value.code == "linux_window_inactive_workspace"

    # 2) Ambiguous folded numeric window id refusal
    c1 = linux_guards.HyprClient(
        address="0x1", mapped=True, hidden=False, x=10, y=10, width=800, height=600,
        monitor=0, workspace_id=1, floating=False, fullscreen=False, focus_history_id=0,
        app_class="app", pid=101, stable_id="18000001",
    )
    c2 = linux_guards.HyprClient(
        address="0x2", mapped=True, hidden=False, x=900, y=10, width=800, height=600,
        monitor=0, workspace_id=1, floating=False, fullscreen=False, focus_history_id=1,
        app_class="app", pid=101, stable_id="18000001",
    )
    with pytest.raises(linux_filmed.LinuxFilmedRefusal) as exc_ambig:
        linux_filmed.resolve_linux_filmed_geometry(
            101,
            0x18000001,
            hypr_socket=fake_sock,
            hypr_snapshot_fn=lambda _s: ([c1, c2], active_ws, displays),
            process_start_fn=lambda _p: "start-101",
            sleep_fn=lambda _s: None,
        )
    assert exc_ambig.value.code == "linux_window_ambiguous"

    # 3) Unstable / moving window never settles across fresh readings
    shift = [0.0]
    now = [0.0]

    def moving_snap(_s: Path):
        shift[0] += 15.0
        now[0] += 0.6
        mc = linux_guards.HyprClient(
            address="0x1", mapped=True, hidden=False, x=10.0 + shift[0], y=10.0, width=800, height=600,
            monitor=0, workspace_id=1, floating=False, fullscreen=False, focus_history_id=0,
            app_class="app", pid=101, stable_id="18000001",
        )
        return ([mc], active_ws, displays)

    with pytest.raises(linux_filmed.LinuxFilmedRefusal) as exc_move:
        linux_filmed.resolve_linux_filmed_geometry(
            101,
            0x18000001,
            stability_wait_s=0.5,
            hypr_socket=fake_sock,
            hypr_snapshot_fn=moving_snap,
            process_start_fn=lambda _p: "start-101",
            sleep_fn=lambda _s: None,
            clock_fn=lambda: now[0],
        )
    assert exc_move.value.code == "linux_window_unstable"

    # 4) Process incarnation change between fresh readings -> linux_window_identity_lost
    starts = iter(["start-a", "start-b"])
    with pytest.raises(linux_filmed.LinuxFilmedRefusal) as exc_id:
        linux_filmed.resolve_linux_filmed_geometry(
            101,
            0x18000001,
            hypr_socket=fake_sock,
            hypr_snapshot_fn=lambda _s: ([c1], active_ws, displays),
            process_start_fn=lambda _p: next(starts),
            sleep_fn=lambda _s: None,
        )
    assert exc_id.value.code == "linux_window_identity_lost"

    # 5) Unstable browser web area -> linux_web_area_unstable
    web_shift = [0.0]
    web_now = [0.0]

    def moving_web(_pid: int, _reading: Any) -> linux_filmed.Rect:
        web_shift[0] += 10.0
        web_now[0] += 0.6
        return (20.0 + web_shift[0], 80.0, 700.0, 500.0)

    with pytest.raises(linux_filmed.LinuxFilmedRefusal) as exc_web_unstable:
        linux_filmed.resolve_linux_filmed_geometry(
            101,
            0x18000001,
            mode="browser",
            stability_wait_s=0.5,
            hypr_socket=fake_sock,
            hypr_snapshot_fn=lambda _s: ([c1], active_ws, displays),
            process_start_fn=lambda _p: "start-101",
            web_area_fn=moving_web,
            sleep_fn=lambda _s: None,
            clock_fn=lambda: web_now[0],
        )
    assert exc_web_unstable.value.code == "linux_web_area_unstable"


def test_filmed_linux_no_backend_returns_typed_refusal_via_session(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _block_macos_ax(monkeypatch)
    monkeypatch.setattr(session.sys, "platform", "linux")
    monkeypatch.setattr(linux_pointer, "hyprland_socket_path", lambda env=None: None)
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.setattr(linux_filmed, "_default_process_start", lambda pid: f"start-{pid}")

    state = session.SessionState(
        dir=str(tmp_path),
        app="chrome",
        pid=1234,
        window_id=99,
        task="film chrome",
        mode="browser",
        posture="exclusive_desktop",
    )
    args = SimpleNamespace(keep_out=None, rest=None, type_delay_ms=65)
    refusal = session._filmed_setup(state, args)
    assert refusal is not None
    assert refusal.startswith("linux_geometry_unavailable:")
    assert not state.filmed


def test_linux_filmed_scene_change_detects_move_overlay_and_foreign_cover() -> None:
    displays = tuple(linux_pointer.parse_hyprland_monitors(_monitors_payload()))
    active_ws = {0: 1, 1: 2}
    fake_sock = Path("/tmp/unused-fake-hypr.sock")
    client = linux_guards.HyprClient(
        address="0x1", mapped=True, hidden=False, x=100, y=100, width=900, height=700,
        monitor=0, workspace_id=1, floating=False, fullscreen=False, focus_history_id=0,
        app_class="demogeek", pid=202, stable_id="18000002",
    )
    filmed = fw_filmed.Filmed(window=(100.0, 100.0, 900.0, 700.0), content=(100.0, 100.0, 900.0, 700.0))

    # Intact scene
    assert (
        linux_filmed.linux_filmed_scene_change(
            202,
            0x18000002,
            filmed,
            point=(300.0, 300.0),
            expected_app="demogeek",
            expected_process_start="start-202",
            hypr_socket=fake_sock,
            hypr_snapshot_fn=lambda _s: ([client], active_ws, displays),
            process_start_fn=lambda _p: "start-202",
            app_at_fn=lambda _pt: "demogeek",
        )
        is None
    )

    # Overlay covering point
    err_overlay = linux_filmed.linux_filmed_scene_change(
        202,
        0x18000002,
        filmed,
        point=(300.0, 300.0),
        expected_app="demogeek",
        hypr_socket=fake_sock,
        hypr_snapshot_fn=lambda _s: ([client], active_ws, displays),
        process_start_fn=lambda _p: "start-202",
        app_at_fn=lambda _pt: "overlay:hyprlock",
    )
    assert err_overlay is not None and "linux_point_covered" in err_overlay

    # Window moved
    moved = linux_guards.HyprClient(
        address="0x1", mapped=True, hidden=False, x=120, y=100, width=900, height=700,
        monitor=0, workspace_id=1, floating=False, fullscreen=False, focus_history_id=0,
        app_class="demogeek", pid=202, stable_id="18000002",
    )
    err_moved = linux_filmed.linux_filmed_scene_change(
        202,
        0x18000002,
        filmed,
        hypr_socket=fake_sock,
        hypr_snapshot_fn=lambda _s: ([moved], active_ws, displays),
        process_start_fn=lambda _p: "start-202",
    )
    assert err_moved is not None and "linux_scene_changed" in err_moved


def test_filmed_linux_xwayland_crosscheck_and_off_display_refusal() -> None:
    displays = tuple(linux_pointer.parse_hyprland_monitors(_monitors_payload()))
    active_ws = {0: 1, 1: 2}
    fake_sock = Path("/tmp/unused-fake-hypr.sock")
    x11_geo = linux_ax.WindowGeometry(client=linux_ax.Frame(100, 100, 800, 600))

    # XWayland client visible on active workspace -> hyprland_xwayland_verified
    xway_vis = linux_guards.HyprClient(
        address="0xaa01", mapped=True, hidden=False, x=100, y=100, width=800, height=600,
        monitor=0, workspace_id=1, floating=False, fullscreen=False, focus_history_id=0,
        app_class="mousepad", pid=303, stable_id="18000099", xwayland=True,
    )
    geo = linux_filmed.resolve_linux_filmed_geometry(
        303,
        0x00400001,
        hypr_socket=fake_sock,
        hypr_snapshot_fn=lambda _s: ([xway_vis], active_ws, displays),
        x11_window_fn=lambda _p, _w: x11_geo,
        process_start_fn=lambda _p: "start-303",
        sleep_fn=lambda _s: None,
    )
    assert geo.basis == "hyprland_xwayland_verified"
    assert geo.window == (100.0, 100.0, 800.0, 600.0)
    assert geo.window_address == "0xaa01"

    # Same XWayland window moved to inactive workspace -> refused even though X11 reports geometry!
    xway_inactive = linux_guards.HyprClient(
        address="0xaa01", mapped=True, hidden=False, x=100, y=100, width=800, height=600,
        monitor=0, workspace_id=7, floating=False, fullscreen=False, focus_history_id=0,
        app_class="mousepad", pid=303, stable_id="18000099", xwayland=True,
    )
    with pytest.raises(linux_filmed.LinuxFilmedRefusal) as exc_ws:
        linux_filmed.resolve_linux_filmed_geometry(
            303,
            0x00400001,
            hypr_socket=fake_sock,
            hypr_snapshot_fn=lambda _s: ([xway_inactive], active_ws, displays),
            x11_window_fn=lambda _p, _w: x11_geo,
            process_start_fn=lambda _p: "start-303",
            sleep_fn=lambda _s: None,
        )
    assert exc_ws.value.code == "linux_window_inactive_workspace"

    # Off-display window bounds -> linux_window_geometry_invalid
    off_screen = linux_guards.HyprClient(
        address="0xaa02", mapped=True, hidden=False, x=9000, y=9000, width=800, height=600,
        monitor=0, workspace_id=1, floating=False, fullscreen=False, focus_history_id=0,
        app_class="mousepad", pid=303, stable_id="18000098", xwayland=False,
    )
    with pytest.raises(linux_filmed.LinuxFilmedRefusal) as exc_off:
        linux_filmed.resolve_linux_filmed_geometry(
            303,
            0x18000098,
            hypr_socket=fake_sock,
            hypr_snapshot_fn=lambda _s: ([off_screen], active_ws, displays),
            process_start_fn=lambda _p: "start-303",
            sleep_fn=lambda _s: None,
        )
    assert exc_off.value.code == "linux_window_geometry_invalid"
