"""Round 3 Track A regression tests: Linux/Omarchy parity, AT-SPI safety, overlays, Wayland & Cinema G6 seam."""

from __future__ import annotations

import json
import math
import socket
import sys
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Self

import pytest
from jevdual import (
    cli as fw_cli,
)
from jevdual import (
    drag as fw_drag,
)
from jevdual import (
    linux_ax,
    linux_guards,
    linux_wayland_pointer,
    point_drag,
    pointer_trace,
)
from jevdual.effectors import cua as cua_eff

# ---------------------------------------------------------------------------
# 1. P0 — qualify_rows Linux gating (effectors/cua.py)
# ---------------------------------------------------------------------------


def test_r3_1_row_snapshot_options_gated_to_darwin(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_sdk_with_rows = SimpleNamespace(ExpectedRow=object)
    fake_sdk_without_rows = SimpleNamespace()
    monkeypatch.setattr(cua_eff, "_sdk", lambda *_a, **_kw: fake_sdk_with_rows)

    monkeypatch.setattr(sys, "platform", "linux")
    assert cua_eff.row_snapshot_options() == {}

    monkeypatch.setattr(sys, "platform", "win32")
    assert cua_eff.row_snapshot_options() == {}

    monkeypatch.setattr(sys, "platform", "darwin")
    assert cua_eff.row_snapshot_options() == {"qualify_rows": True}

    monkeypatch.setattr(cua_eff, "_sdk", lambda *_a, **_kw: fake_sdk_without_rows)
    assert cua_eff.row_snapshot_options() == {}


# ---------------------------------------------------------------------------
# 2. P0 — Live X11 socket liveness probe (linux_guards.py & cli.py)
# ---------------------------------------------------------------------------


def test_r3_2_x11_display_socket_status_live_dead_stale_and_abstract(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Unset / empty DISPLAY -> not configured
    assert linux_guards.x11_display_socket_status(None)["status"] == "x11_display_not_configured"
    assert linux_guards.x11_display_socket_status("")["reachable"] is False

    # Non-local TCP display -> unreachable
    non_local = linux_guards.x11_display_socket_status("192.168.1.5:0")
    assert non_local["status"] == "x11_display_unreachable"
    assert non_local["local"] is False
    assert non_local["reachable"] is False

    with tempfile.TemporaryDirectory(dir="/tmp", prefix="fw-x11-") as td:
        sock_dir = Path(td)
        # Missing filesystem socket -> unreachable
        missing = linux_guards.x11_display_socket_status(":0", socket_dir=sock_dir, probe_abstract=False)
        assert missing["status"] == "x11_display_unreachable"
        assert missing["filesystem_socket_exists"] is False
        assert missing["reachable"] is False
        assert "x11_display_unreachable" in missing["hint"]

        # Live listening Unix socket -> reachable (both :77 and unix:77.0)
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock_file = sock_dir / "X77"
        srv.bind(str(sock_file))
        srv.listen(4)
        try:
            live = linux_guards.x11_display_socket_status(":77", socket_dir=sock_dir, probe_abstract=False)
            assert live["status"] == "x11_display_reachable"
            assert live["reachable"] is True
            assert live["filesystem_socket_exists"] is True
            assert live["filesystem_socket_reachable"] is True
            assert live["hint"] is None

            live_unix = linux_guards.x11_display_socket_status("unix:77.0", socket_dir=sock_dir, probe_abstract=False)
            assert live_unix["status"] == "x11_display_reachable"
            assert live_unix["display_num"] == 77
        finally:
            srv.close()

        # Stale unlistening socket file on disk -> unreachable
        stale = linux_guards.x11_display_socket_status(":77", socket_dir=sock_dir, probe_abstract=False)
        assert stale["status"] == "x11_display_unreachable"
        assert stale["filesystem_socket_exists"] is True
        assert stale["filesystem_socket_reachable"] is False
        assert stale["reachable"] is False

        # Abstract-only Xwayland socket (fs socket unlinked by tmpfiles.d, abstract @/tmp/.X11-unix/X0 alive)
        def fake_probe(addr: str | bytes, _timeout: float) -> tuple[bool, str | None]:
            if isinstance(addr, bytes) and addr.startswith(b"\x00/tmp/.X11-unix/X0"):
                return True, None
            return False, "No such file or directory"

        monkeypatch.setattr(linux_guards, "_probe_unix_socket", fake_probe)
        abstract_only = linux_guards.x11_display_socket_status(":0", socket_dir=sock_dir, probe_abstract=True)
        assert abstract_only["status"] == "x11_display_unreachable"
        assert abstract_only["reachable"] is False
        assert abstract_only["abstract_socket_reachable"] is True
        assert abstract_only["abstract_only"] is True
        assert "systemd-tmpfiles" in abstract_only["hint"]


def test_r3_2_doctor_and_windows_surface_x11_display_status(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(sys, "platform", "linux")

    dead_status = {
        "configured": True,
        "local": True,
        "display": ":0",
        "display_num": 0,
        "socket_path": "/tmp/.X11-unix/X0",
        "filesystem_socket_exists": False,
        "filesystem_socket_reachable": False,
        "abstract_socket_reachable": True,
        "abstract_only": True,
        "reachable": False,
        "status": "x11_display_unreachable",
        "code": "x11_display_unreachable",
        "error": "No such file or directory",
        "hint": "x11_display_unreachable: DISPLAY=:0 socket missing while abstract socket listening",
    }
    monkeypatch.setattr(linux_guards, "x11_display_socket_status", lambda *_a, **_kw: dict(dead_status))

    # Fake capability.cli.main emitting a doctor JSON payload so agent_cli._doctor() runs end-to-end
    def fake_capability(args: list[str]) -> int:
        assert args[0] == "doctor"
        doc = {
            "platform": "linux",
            "prerequisite_status": "met",
            "blockers": [],
            "warnings": [],
        }
        print(json.dumps(doc))
        return 0

    monkeypatch.setattr("jevdual.capability.cli.main", fake_capability)

    # 1) Plain `footwork doctor` surfaces x11_display + blocker + warning
    assert fw_cli.main(["doctor"]) == 0
    out_plain = json.loads(capsys.readouterr().out)
    assert out_plain["x11_display"]["status"] == "x11_display_unreachable"
    assert "x11_display_unreachable" in out_plain["blockers"]
    assert any("x11_display_unreachable" in w for w in out_plain["warnings"])

    # 2) `--json doctor --strict` sets exit_code 1, command_completed False, and prerequisite_status blocked
    assert fw_cli.main(["--json", "doctor", "--strict"]) == 1
    out_strict = json.loads(capsys.readouterr().out)
    assert out_strict["exit_code"] == 1
    assert out_strict["command_completed"] is False
    assert out_strict["error"]["code"] == "x11_display_unreachable"
    assert out_strict["data"]["prerequisite_status"] == "blocked"
    assert "x11_display_unreachable" in out_strict["data"]["blockers"]

    # 3) Reachable socket surfaces x11_display_reachable with zero blockers
    live_status = {**dead_status, "reachable": True, "status": "x11_display_reachable", "code": "x11_display_reachable", "hint": None}
    monkeypatch.setattr(linux_guards, "x11_display_socket_status", lambda *_a, **_kw: dict(live_status))
    assert fw_cli.main(["doctor", "--strict"]) == 0
    out_ok = json.loads(capsys.readouterr().out)
    assert out_ok["x11_display"]["status"] == "x11_display_reachable"
    assert "x11_display_unreachable" not in out_ok["blockers"]


@pytest.mark.asyncio
async def test_r3_2_cmd_windows_surfaces_x11_display_unreachable_on_linux(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    class EmptyDriver:
        async def list_windows(self, _inp: Any) -> Any:
            return SimpleNamespace(windows=[])

        async def shutdown(self) -> None:
            pass

    monkeypatch.setattr("jevdual.effectors.desktop_effector", lambda: EmptyDriver())
    monkeypatch.setattr("jevdual.effectors.cua.list_windows_input", lambda **kw: kw)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(fw_cli, "_hyprland_window_rows", lambda _pid: None)
    monkeypatch.setattr(
        linux_guards,
        "x11_display_socket_status",
        lambda *_a, **_kw: {
            "configured": True,
            "local": True,
            "display": ":0",
            "reachable": False,
            "status": "x11_display_unreachable",
            "code": "x11_display_unreachable",
            "hint": "x11_display_unreachable: DISPLAY=:0 socket missing",
        },
    )
    rc = await fw_cli.cmd_windows(SimpleNamespace(pid=4242))
    payload = json.loads(capsys.readouterr().out)
    assert rc == 4
    assert payload["error"] == "no_windows_for_pid"
    assert payload["x11_display"]["status"] == "x11_display_unreachable"
    assert "x11_display_unreachable" in payload["hint"]


# ---------------------------------------------------------------------------
# 3. P0 — Unified Hyprland class + .desktop aliases & window_native_wayland hint
# ---------------------------------------------------------------------------


def _write_omarchy_desktop_entries(app_dir: Path) -> None:
    (app_dir / "libreoffice-writer.desktop").write_text(
        "[Desktop Entry]\nType=Application\nName=LibreOffice Writer\nStartupWMClass=libreoffice-writer\n",
        encoding="utf-8",
    )
    (app_dir / "libreoffice-calc.desktop").write_text(
        "[Desktop Entry]\nType=Application\nName=LibreOffice Calc\nStartupWMClass=libreoffice-calc\n",
        encoding="utf-8",
    )
    (app_dir / "Google Photos.desktop").write_text(
        "[Desktop Entry]\nType=Application\nName=Google Photos\nStartupWMClass=chrome-photos.google.com__-Default\n",
        encoding="utf-8",
    )
    (app_dir / "google-chrome.desktop").write_text(
        "[Desktop Entry]\nType=Application\nName=Google Chrome\nStartupWMClass=google-chrome\n",
        encoding="utf-8",
    )


def test_r3_3_hyprland_aliases_symmetry_collision_and_spoof_negative_controls(tmp_path: Path) -> None:
    app_dir = tmp_path / "apps"
    app_dir.mkdir()
    _write_omarchy_desktop_entries(app_dir)
    linux_guards._scan_desktop_index.cache_clear()

    writer = linux_guards.HyprClient(
        address="0x1", mapped=True, hidden=False, x=0, y=0, width=1000, height=800,
        monitor=0, workspace_id=1, floating=False, fullscreen=False, focus_history_id=0,
        app_class="libreoffice-writer", initial_class="soffice.bin", pid=1001, stable_id="0x11", xwayland=False,
    )
    calc = linux_guards.HyprClient(
        address="0x2", mapped=True, hidden=False, x=1000, y=0, width=900, height=800,
        monitor=0, workspace_id=1, floating=False, fullscreen=False, focus_history_id=1,
        app_class="libreoffice-calc", initial_class="soffice.bin", pid=1001, stable_id="0x12", xwayland=False,
    )
    photos = linux_guards.HyprClient(
        address="0x3", mapped=True, hidden=False, x=1920, y=0, width=1000, height=800,
        monitor=1, workspace_id=2, floating=False, fullscreen=False, focus_history_id=2,
        app_class="chrome-photos.google.com__-Default", initial_class="chrome-photos.google.com__-Default",
        pid=2002, stable_id="0x22", xwayland=False,
    )
    chrome = linux_guards.HyprClient(
        address="0x4", mapped=True, hidden=False, x=2920, y=0, width=1000, height=800,
        monitor=1, workspace_id=2, floating=False, fullscreen=False, focus_history_id=3,
        app_class="google-chrome", initial_class="google-chrome", pid=2002, stable_id="0x23", xwayland=False,
    )
    spoof = linux_guards.HyprClient(
        address="0x5", mapped=True, hidden=False, x=0, y=0, width=300, height=300,
        monitor=0, workspace_id=1, floating=True, fullscreen=False, focus_history_id=4,
        app_class="com.evil.writer", initial_class="LibreOffice Writer", pid=9999, stable_id="0x99", xwayland=False,
    )
    comms = {1001: "soffice.bin", 2002: "chrome", 9999: "evil"}

    # 1) Single Writer open: soffice.bin <-> libreoffice-writer <-> LibreOffice Writer are 100% symmetric
    aliases_single = lambda name: linux_guards.linux_desktop_aliases(
        name, dirs=[app_dir], clients=[writer, photos, chrome], proc_comm=comms.get
    )
    assert point_drag.same_app("libreoffice-writer", "LibreOffice Writer", aliases=aliases_single) is True
    assert point_drag.same_app("libreoffice-writer", "soffice.bin", aliases=aliases_single) is True
    assert point_drag.same_app("soffice.bin", "LibreOffice Writer", aliases=aliases_single) is True
    assert point_drag.app_claim_resources("soffice.bin", aliases=aliases_single) == point_drag.app_claim_resources(
        "LibreOffice Writer", aliases=aliases_single
    )

    # Google Photos PWA vs Google Chrome stay strictly separate even when sharing PID 2002 & comm="chrome"
    assert point_drag.same_app("chrome-photos.google.com__-Default", "Google Photos", aliases=aliases_single) is True
    assert point_drag.same_app("Google Photos", "chrome-photos.google.com__-Default", aliases=aliases_single) is True
    assert point_drag.same_app("chrome-photos.google.com__-Default", "Google Chrome", aliases=aliases_single) is False
    assert point_drag.same_app("Google Chrome", "Google Photos", aliases=aliases_single) is False
    assert point_drag.same_app("chrome-photos.google.com__-Default", "chrome", aliases=aliases_single) is False
    assert point_drag.same_app("Google Chrome", "chrome", aliases=aliases_single) is True

    # 2) Both Writer AND Calc open under soffice.bin: colliding comm fails closed!
    aliases_both = lambda name: linux_guards.linux_desktop_aliases(
        name, dirs=[app_dir], clients=[writer, calc, spoof], proc_comm=comms.get
    )
    assert point_drag.same_app("libreoffice-writer", "LibreOffice Writer", aliases=aliases_both) is True
    assert point_drag.same_app("libreoffice-calc", "LibreOffice Calc", aliases=aliases_both) is True
    assert point_drag.same_app("libreoffice-writer", "soffice.bin", aliases=aliases_both) is False
    assert point_drag.same_app("libreoffice-calc", "soffice.bin", aliases=aliases_both) is False
    assert point_drag.same_app("libreoffice-writer", "LibreOffice Calc", aliases=aliases_both) is False

    # 3) Spoofed foreign app claiming initialClass="LibreOffice Writer" NEVER matches LibreOffice Writer
    assert point_drag.same_app("com.evil.writer", "LibreOffice Writer", aliases=aliases_both) is False
    assert point_drag.same_app("LibreOffice Writer", "com.evil.writer", aliases=aliases_both) is False


@pytest.mark.asyncio
async def test_r3_3_cmd_apps_emits_friendly_desktop_names_from_hyprland_clients(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    app_dir = tmp_path / "apps"
    app_dir.mkdir()
    _write_omarchy_desktop_entries(app_dir)
    linux_guards._scan_desktop_index.cache_clear()
    monkeypatch.setattr(linux_guards, "_default_desktop_dirs", lambda: (str(app_dir),))
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(
        linux_guards,
        "x11_display_socket_status",
        lambda *_a, **_kw: {
            "configured": True,
            "status": "x11_display_unreachable",
            "reachable": False,
            "hint": "x11_display_unreachable: /tmp/.X11-unix/X0 missing",
        },
    )

    class FakeDriver:
        async def list_apps(self, _inp: Any) -> Any:
            return SimpleNamespace(
                apps=[
                    SimpleNamespace(name="soffice.bin", pid=1001, running=True, kind=None, bundle_id=None),
                    SimpleNamespace(name="chrome", pid=2002, running=True, kind=None, bundle_id=None),
                    SimpleNamespace(name="systemd", pid=1, running=True, kind=None, bundle_id=None),
                ]
            )

        async def shutdown(self) -> None:
            pass

    clients = [
        linux_guards.HyprClient(
            address="0x1", mapped=True, hidden=False, x=0, y=0, width=1000, height=800,
            monitor=0, workspace_id=1, floating=False, fullscreen=False, focus_history_id=0,
            app_class="libreoffice-writer", initial_class="soffice.bin", pid=1001, stable_id="0x11", xwayland=False,
        ),
        linux_guards.HyprClient(
            address="0x3", mapped=True, hidden=False, x=1920, y=0, width=1000, height=800,
            monitor=1, workspace_id=2, floating=False, fullscreen=False, focus_history_id=1,
            app_class="chrome-photos.google.com__-Default", initial_class="chrome-photos.google.com__-Default",
            pid=2002, stable_id="0x22", xwayland=False,
        ),
        linux_guards.HyprClient(
            address="0x4", mapped=True, hidden=False, x=2920, y=0, width=1000, height=800,
            monitor=1, workspace_id=2, floating=False, fullscreen=False, focus_history_id=2,
            app_class="google-chrome", initial_class="google-chrome",
            pid=2002, stable_id="0x23", xwayland=False,
        ),
    ]
    monkeypatch.setattr("jevdual.effectors.desktop_effector", lambda: FakeDriver())
    monkeypatch.setattr("jevdual.effectors.cua.list_apps_input", lambda: None)
    monkeypatch.setattr(fw_cli, "_hyprland_window_clients", lambda: (clients, True))

    rc = await fw_cli.cmd_apps(SimpleNamespace(all=False, format="json"))
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["window_census"] == "available"
    assert payload["x11_display"]["status"] == "x11_display_unreachable"
    by_name = {row["name"]: row for row in payload["apps"]}
    assert "LibreOffice Writer" in by_name
    assert by_name["LibreOffice Writer"]["pid"] == 1001
    assert by_name["LibreOffice Writer"]["bundle_id"] == "libreoffice-writer"
    assert by_name["LibreOffice Writer"]["window_class"] == "libreoffice-writer"
    assert "soffice.bin" in by_name["LibreOffice Writer"]["aliases"]
    assert by_name["LibreOffice Writer"]["xwayland"] is False
    assert "Google Photos" in by_name
    assert by_name["Google Photos"]["window_class"] == "chrome-photos.google.com__-Default"
    assert "Google Chrome" in by_name
    assert "systemd" not in by_name


def test_r3_3_window_native_wayland_hint_and_no_duplicate_prefix(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    app_dir = tmp_path / "apps"
    app_dir.mkdir()
    _write_omarchy_desktop_entries(app_dir)
    linux_guards._scan_desktop_index.cache_clear()
    monkeypatch.setattr(linux_guards, "_default_desktop_dirs", lambda: (str(app_dir),))
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(
        linux_guards,
        "x11_display_socket_status",
        lambda *_a, **_kw: {"configured": True, "status": "x11_display_unreachable", "reachable": False},
    )

    # Chromium/Electron & Chrome PWA get --ozone-platform=x11 + NO_AT_BRIDGE=0 (NOT GDK_BACKEND=x11)
    chrome_hint = linux_guards.native_wayland_relaunch_hint("Google Photos", dirs=[app_dir])
    assert "--ozone-platform=x11" in chrome_hint
    assert "NO_AT_BRIDGE=0" in chrome_hint
    assert "GDK_BACKEND=x11" not in chrome_hint

    # GTK/LibreOffice keeps GDK_BACKEND=x11 / QT_QPA_PLATFORM=xcb + NO_AT_BRIDGE=0
    lo_hint = linux_guards.native_wayland_relaunch_hint("LibreOffice Writer", dirs=[app_dir])
    assert "GDK_BACKEND=x11" in lo_hint
    assert "NO_AT_BRIDGE=0" in lo_hint

    # cli._stopped strips duplicate "window_native_wayland: window_native_wayland:" prefix and fixes Chrome hint
    class _WaylandErr(LookupError):
        code = "window_native_wayland"

    err = _WaylandErr(
        "window_native_wayland: 'chrome' (pid 2002) is a native Wayland window that "
        "X11/AT-SPI cannot bind; relaunch with GDK_BACKEND=x11 / QT_QPA_PLATFORM=xcb"
    )
    rc = fw_cli._stopped(SimpleNamespace(app="chrome", session=None), err)
    stderr = capsys.readouterr().err
    assert rc == fw_cli.EXIT_STOPPED
    assert "window_native_wayland: window_native_wayland:" not in stderr
    assert stderr.startswith("stopped: window_native_wayland: 'chrome'")
    assert "--ozone-platform=x11" in stderr
    assert "NO_AT_BRIDGE=0" in stderr
    assert "x11_display_unreachable" in stderr


# ---------------------------------------------------------------------------
# 4. P0 — Upstream cua AT-SPI fixes (linux_ax.py)
# ---------------------------------------------------------------------------


def test_r3_4_at_spi_bus_address_env_precedence_and_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    opened_buses: list[str] = []

    class FakeConn:
        def __init__(self, bus: str) -> None:
            self.bus = bus
            self.closed = False

        def __enter__(self) -> Self:
            return self

        def __exit__(self, *_a: object) -> None:
            self.closed = True

        def close(self) -> None:
            self.closed = True

    def fake_open_dbus_connection(*, bus: str, auth_timeout: float) -> FakeConn:
        assert auth_timeout > 0
        opened_buses.append(bus)
        return FakeConn(bus)

    import types

    jeepney_pkg = types.ModuleType("jeepney")
    jeepney_io = types.ModuleType("jeepney.io")
    jeepney_blocking = types.ModuleType("jeepney.io.blocking")
    jeepney_blocking.open_dbus_connection = fake_open_dbus_connection  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "jeepney", jeepney_pkg)
    monkeypatch.setitem(sys.modules, "jeepney.io", jeepney_io)
    monkeypatch.setitem(sys.modules, "jeepney.io.blocking", jeepney_blocking)
    monkeypatch.setattr(linux_ax._Bus, "call", lambda self, ref, iface, method, *a, **kw: ("bus-id-1",))

    # 1) Valid AT_SPI_BUS_ADDRESS bypasses SESSION bus GetAddress completely
    monkeypatch.setenv("AT_SPI_BUS_ADDRESS", "unix:path=/run/user/1000/at-spi/bus_0")
    with linux_ax._Bus() as bus:
        assert bus.identity == "bus-id-1"
    assert opened_buses == ["unix:path=/run/user/1000/at-spi/bus_0"]

    # 2) Non-local AT_SPI_BUS_ADDRESS fails closed
    opened_buses.clear()
    monkeypatch.setenv("AT_SPI_BUS_ADDRESS", "tcp:host=127.0.0.1,port=12345")
    with pytest.raises(linux_ax.AXError) as exc, linux_ax._Bus():
        pass
    assert exc.value.reason == "accessibility_unavailable"
    assert opened_buses == []


def test_r3_4_insert_text_length_qt_utf16_gtk_utf8_ascii_fastpath_and_unknown_refusal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class ToolkitBus(linux_ax._Bus):
        def __init__(self, toolkit: str | None | Exception) -> None:
            self.identity = "bus-1"
            self.toolkit = toolkit
            self.toolkit_queries = 0
            self.writes: list[tuple[str, str, tuple[Any, ...]]] = []
            self.text = "hi"
            self.state = (1 << 7) | (1 << 8) | (1 << 24)

        def __enter__(self) -> Self:
            return self

        def __exit__(self, *_a: object) -> None:
            pass

        def call(
            self,
            ref: tuple[str, str],
            interface: str,
            method: str,
            signature: str = "",
            body: tuple[Any, ...] = (),
        ) -> tuple[Any, ...]:
            if ref == linux_ax._DBUS:
                if method == "GetNameOwner":
                    return (":1.0" if body[0] == "org.a11y.atspi.Registry" else body[0],)
                if method == "GetConnectionUnixProcessID":
                    return (42,)
            if method == "Get":
                if body == (linux_ax._APPLICATION, "ToolkitName"):
                    self.toolkit_queries += 1
                    if isinstance(self.toolkit, Exception):
                        raise self.toolkit
                    return (("s", self.toolkit),)
                if body == (linux_ax._ACCESSIBLE, "ChildCount"):
                    return (("i", 1 if ref[1] in ("/org/a11y/atspi/accessible/root", "/app", "/win") else 0),)
                if body == (linux_ax._ACCESSIBLE, "Parent"):
                    parent = {"/win": "/app", "/ed": "/win"}[ref[1]]
                    return (("(so)", (":1.1", parent)),)
                if body == (linux_ax._TEXT, "CharacterCount"):
                    return (("i", len(self.text)),)
            if method == "GetChildren":
                nxt = {"/org/a11y/atspi/accessible/root": "/app", "/app": "/win", "/win": "/ed"}[ref[1]]
                return ([(":1.1", nxt)],)
            if method == "GetRoleName":
                return ({"/win": "frame", "/ed": "text", "/app": "application"}[ref[1]],)
            if method == "GetExtents":
                return ((10, 20, 400, 300) if ref[1] == "/win" else (20, 40, 380, 260),)
            if method == "GetState":
                return ([self.state, 0],)
            if method == "GetInterfaces":
                return ([linux_ax._TEXT, linux_ax._EDITABLE, linux_ax._COMPONENT, linux_ax._ACCESSIBLE],)
            if method == "GetText":
                return (self.text,)
            if method == "InsertText":
                self.writes.append((method, signature, body))
                offset, text, _length = body
                self.text = self.text[:offset] + text + self.text[offset:]
                return (True,)
            raise AssertionError((ref, interface, method, signature, body))

    monkeypatch.setattr(linux_ax, "_process_start", lambda _pid: "start-1")
    monkeypatch.setattr(
        linux_ax, "_x11_window", lambda _pid, _wid: linux_ax.WindowGeometry(linux_ax.Frame(10, 20, 400, 300))
    )

    sample = "α🙂🧪\t\n"
    expected_utf16_units = len(sample.encode("utf-16-le")) // 2  # 1 + 2 + 2 + 1 + 1 = 7
    expected_utf8_bytes = len(sample.encode("utf-8"))  # 2 + 4 + 4 + 1 + 1 = 12
    assert expected_utf16_units == 7 and expected_utf8_bytes == 12

    # 1) Qt -> UTF-16 code units (7)
    qt_bus = ToolkitBus("Qt6")
    monkeypatch.setattr(linux_ax, "_Bus", lambda: qt_bus)
    el = linux_ax.resolve(42, 123, "text", linux_ax.Frame(20, 40, 380, 260))
    linux_ax.insert_at_end(el, sample)
    assert qt_bus.writes == [("InsertText", "isi", (2, sample, 7))]
    assert qt_bus.toolkit_queries == 1

    # 2) GTK3 -> UTF-8 bytes (12)
    gtk_bus = ToolkitBus("gtk3")
    monkeypatch.setattr(linux_ax, "_Bus", lambda: gtk_bus)
    el = linux_ax.resolve(42, 123, "text", linux_ax.Frame(20, 40, 380, 260))
    linux_ax.insert_at_end(el, sample)
    assert gtk_bus.writes == [("InsertText", "isi", (2, sample, 12))]

    # 3) ASCII fast-path skips ToolkitName lookup entirely and works even on unknown toolkit
    unk_bus = ToolkitBus("VCL")
    monkeypatch.setattr(linux_ax, "_Bus", lambda: unk_bus)
    el = linux_ax.resolve(42, 123, "text", linux_ax.Frame(20, 40, 380, 260))
    linux_ax.insert_at_end(el, " plain ASCII!")
    assert unk_bus.toolkit_queries == 0
    assert unk_bus.writes == [("InsertText", "isi", (2, " plain ASCII!", 13))]

    # 4) Unknown toolkit or D-Bus error refuses non-ASCII BEFORE InsertText (0 writes)
    for bad_tk in ("VCL", "", linux_ax.AXError("accessibility_reply_unavailable", "no prop")):
        bad_bus = ToolkitBus(bad_tk)
        monkeypatch.setattr(linux_ax, "_Bus", lambda b=bad_bus: b)
        el = linux_ax.resolve(42, 123, "text", linux_ax.Frame(20, 40, 380, 260))
        with pytest.raises(linux_ax.AXError) as exc:
            linux_ax.insert_at_end(el, sample)
        assert exc.value.reason == "insert_encoding_unknown"
        assert bad_bus.writes == []


# ---------------------------------------------------------------------------
# 5. P1 — Click-through omarchy-notifications overlay (linux_guards.py)
# ---------------------------------------------------------------------------


def test_r3_5_clickthrough_omarchy_notifications_exempt_while_real_occluders_block(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("FOOTWORK_IGNORE_OVERLAY_NAMESPACES", raising=False)
    clients = [
        linux_guards.HyprClient(
            address="0x1", mapped=True, hidden=False, x=0, y=0, width=1920, height=1080,
            monitor=0, workspace_id=1, floating=False, fullscreen=False, focus_history_id=1,
            app_class="libreoffice-writer", pid=1001, stable_id="0x11", xwayland=False,
        ),
        linux_guards.HyprClient(
            address="0x2", mapped=True, hidden=False, x=1920, y=0, width=2048, height=1152,
            monitor=1, workspace_id=2, floating=False, fullscreen=False, focus_history_id=2,
            app_class="google-chrome", pid=2002, stable_id="0x22", xwayland=False,
        ),
    ]
    active_ws = {0: 1, 1: 2}
    layers_payload = {
        "HDMI-A-1": {
            "levels": {
                "3": [{"namespace": "omarchy-notifications", "x": 1521, "y": 0, "w": 399, "h": 1080}],
            }
        },
        "DP-1": {
            "levels": {
                "3": [{"namespace": "omarchy-notifications", "x": 3569, "y": 0, "w": 399, "h": 1152}],
            }
        },
    }

    # 1) Default (R3P5 #6): DEFAULT_IGNORED_OVERLAY_NAMESPACES is empty -> omarchy-notifications blocks by default!
    assert linux_guards.DEFAULT_IGNORED_OVERLAY_NAMESPACES == frozenset()
    default_overlays = linux_guards.parse_hyprland_overlay_layers(layers_payload)
    assert len(default_overlays) == 2
    assert linux_guards.resolve_hyprland_app_at(
        (1800.0, 500.0), clients, active_workspaces=active_ws, overlay_layers=default_overlays
    ) == "overlay:omarchy-notifications"

    # 2) Explicit opt-in via FOOTWORK_IGNORE_OVERLAY_NAMESPACES=omarchy-notifications exempts it
    monkeypatch.setenv("FOOTWORK_IGNORE_OVERLAY_NAMESPACES", "omarchy-notifications")
    overlays = linux_guards.parse_hyprland_overlay_layers(layers_payload)
    assert overlays == []
    assert linux_guards.resolve_hyprland_app_at(
        (1800.0, 500.0), clients, active_workspaces=active_ws, overlay_layers=overlays
    ) == "libreoffice-writer"
    raw_notif = [linux_guards.HyprLayerSurface("omarchy-notifications", 3, 1521, 0, 399, 1080)]
    assert linux_guards.resolve_hyprland_app_at(
        (1800.0, 500.0), clients, active_workspaces=active_ws, overlay_layers=raw_notif
    ) == "libreoffice-writer"

    # 3) Real occluding floating window (foot) at x=1800, y=500 STILL triggers point_covered!
    foot = linux_guards.HyprClient(
        address="0x9", mapped=True, hidden=False, x=1600, y=300, width=300, height=400,
        monitor=0, workspace_id=1, floating=True, fullscreen=False, focus_history_id=0,
        app_class="foot", pid=3003, stable_id="0x33", xwayland=False,
    )
    assert linux_guards.resolve_hyprland_app_at(
        (1800.0, 500.0), [*clients, foot], active_workspaces=active_ws, overlay_layers=raw_notif
    ) == "foot"

    # 4) Real modal/lockscreen/launcher/bar/portal/picker/notification-center overlays ALWAYS block even if listed!
    protected_all = (
        "wofi",
        "rofi",
        "walker",
        "swaylock",
        "hyprlock",
        "logout",
        "waybar",
        "notification-center",
        "swaync",
        "xdg-desktop-portal",
        "hyprpicker",
        "slurp",
    )
    monkeypatch.setenv(
        "FOOTWORK_IGNORE_OVERLAY_NAMESPACES",
        ",".join(["omarchy-notifications", *protected_all, "custom-toast"]),
    )
    assert "custom-toast" in linux_guards.ignored_overlay_namespaces()
    for protected in protected_all:
        prot_layers = linux_guards.parse_hyprland_overlay_layers(
            {"HDMI-A-1": {"levels": {"3": [{"namespace": protected, "x": 1500, "y": 0, "w": 420, "h": 1080}]}}}
        )
        assert len(prot_layers) == 1, protected
        found = linux_guards.resolve_hyprland_app_at(
            (1800.0, 500.0), clients, active_workspaces=active_ws, overlay_layers=prot_layers
        )
        assert found == f"overlay:{protected}"

    # 5) Setting FOOTWORK_IGNORE_OVERLAY_NAMESPACES="" disables all exemptions
    monkeypatch.setenv("FOOTWORK_IGNORE_OVERLAY_NAMESPACES", "")
    strict_overlays = linux_guards.parse_hyprland_overlay_layers(layers_payload)
    assert len(strict_overlays) == 2
    assert linux_guards.resolve_hyprland_app_at(
        (1800.0, 500.0), clients, active_workspaces=active_ws, overlay_layers=strict_overlays
    ) == "overlay:omarchy-notifications"


# ---------------------------------------------------------------------------
# 6. P1 — Cinema G6 seam_jump_pt stabilization & Hyprland 0.56+ / WAYLAND_DISPLAY
# ---------------------------------------------------------------------------


def test_r3_6_cinema_g6_seam_jump_tolerates_dt_jitter_and_catches_real_teleports() -> None:
    displays = [
        {"id": 0, "bounds": [0.0, 0.0, 1920.0, 1080.0], "backing_scale": 1.0},
        {"id": 1, "bounds": [1920.0, 0.0, 2048.0, 1152.0], "backing_scale": 1.25},
    ]
    # Build a smooth minimum-jerk curved arc crossing x=1920 (reproducing LO-17c)
    t0 = 1_000_000_000
    planned: list[fw_drag.Sample] = []
    posts: list[tuple[int, int, float, float, str]] = []
    for idx in range(60):
        u = idx / 59.0
        s = 10 * u**3 - 15 * u**4 + 6 * u**5
        x = 1500.0 + s * 840.0
        y = 500.0 + 60.0 * math.sin(math.pi * u)
        t_s = idx * 0.01
        planned.append(fw_drag.Sample(t=t_s, x=x, y=y))
        posts.append((t0 + idx * 10_000_000, t0 + idx * 10_000_000 + 200_000, x, y, "move"))

    cross_i = next(i for i in range(len(posts) - 1) if posts[i][2] < 1920.0 <= posts[i + 1][2])
    # Inject LO-17c single-sample OS wakeup jitter: 14.11 ms before seam -> 5.44 ms across seam
    jittered = list(posts)
    b_i, _e_i, x_i, y_i, ev_i = jittered[cross_i]
    _b_next, _e_next, x_next, y_next, ev_next = jittered[cross_i + 1]
    t_late = b_i + 4_110_000
    jittered[cross_i] = (t_late, t_late + 200_000, x_i, y_i, ev_i)
    jittered[cross_i + 1] = (t_late + 5_440_000, t_late + 5_640_000, x_next, y_next, ev_next)

    tel_jitter = pointer_trace.motion_telemetry(
        jittered,
        lateness_s=[0.001] * len(jittered),
        target=(jittered[-1][2], jittered[-1][3]),
        final=(jittered[-1][2], jittered[-1][3]),
        displays=displays,
        planned=planned,
        outcome_ok=True,
    )
    assert tel_jitter["seam_crossed"] is True
    assert tel_jitter["seam_jump_pt"] is not None and tel_jitter["seam_jump_pt"] <= 2.0
    assert tel_jitter["gates_v1"]["G6"] is True
    assert tel_jitter["gates_v1_passed"] is True

    # Negative control 1: real +2.5 pt teleport injected across seam ON TOP OF jitter -> G6 FAILS
    tp_jitter = list(jittered)
    for j in range(cross_i + 1, len(tp_jitter)):
        b, e, x, y, ev = tp_jitter[j]
        tp_jitter[j] = (b, e, x + 2.5, y, ev)
    tel_tp25 = pointer_trace.motion_telemetry(
        tp_jitter,
        lateness_s=[0.001] * len(tp_jitter),
        target=(tp_jitter[-1][2], tp_jitter[-1][3]),
        final=(tp_jitter[-1][2], tp_jitter[-1][3]),
        displays=displays,
        planned=planned,
        outcome_ok=True,
    )
    assert tel_tp25["seam_jump_pt"] is not None and tel_tp25["seam_jump_pt"] > 2.0
    assert tel_tp25["gates_v1"]["G6"] is False
    assert tel_tp25["gates_v1_passed"] is False

    # Negative control 2: real +3.0 pt lateral Y warp on uniform sweep -> G6 FAILS
    tp_y = list(posts)
    for j in range(cross_i + 1, len(tp_y)):
        b, e, x, y, ev = tp_y[j]
        tp_y[j] = (b, e, x, y + 3.0, ev)
    tel_y = pointer_trace.motion_telemetry(
        tp_y,
        lateness_s=[0.001] * len(tp_y),
        target=(tp_y[-1][2], tp_y[-1][3]),
        final=(tp_y[-1][2], tp_y[-1][3]),
        displays=displays,
        planned=planned,
        outcome_ok=True,
    )
    assert tel_y["seam_jump_pt"] is not None and tel_y["seam_jump_pt"] > 2.0
    assert tel_y["gates_v1"]["G6"] is False

    # Negative control 3 (#10): steady 10 ms cadence with 1 pt pre-seam steps followed by two 4 pt steps
    # across the display seam MUST fail G6 (never masked by spatial step self-consistency).
    steady_jump: list[tuple[int, int, float, float, str]] = []
    x_pos = 1912.0
    for idx in range(12):
        step = 1.0 if idx < 5 else 4.0
        if idx > 0:
            x_pos += step
        ts = t0 + idx * 10_000_000
        steady_jump.append((ts, ts + 200_000, x_pos, 500.0, "move"))
    # Confirm seam crossed on the second 4 pt step (1916 -> 1920 -> 1924)
    assert any(steady_jump[i][2] < 1920.0 <= steady_jump[i + 1][2] for i in range(len(steady_jump) - 1))
    tel_steady = pointer_trace.motion_telemetry(
        steady_jump,
        lateness_s=[0.001] * len(steady_jump),
        target=(steady_jump[-1][2], steady_jump[-1][3]),
        final=(steady_jump[-1][2], steady_jump[-1][3]),
        displays=displays,
        outcome_ok=True,
    )
    assert tel_steady["seam_crossed"] is True
    assert tel_steady["seam_jump_pt"] is not None and tel_steady["seam_jump_pt"] > 2.0
    assert tel_steady["gates_v1"]["G6"] is False
    assert tel_steady["gates_v1_passed"] is False


def test_r3_6_wayland_display_missing_and_hyprland_056_fallback_guard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 1) Missing WAYLAND_DISPLAY fails closed with typed WaylandDisplayUnavailable
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    with pytest.raises(linux_wayland_pointer.WaylandDisplayUnavailable) as exc_wl:
        linux_wayland_pointer.WlrVirtualPointerPoster()
    assert exc_wl.value.code == "wayland_display_missing"

    with pytest.raises(linux_wayland_pointer.WaylandDisplayUnavailable) as exc_fb:
        linux_wayland_pointer.HyprctlFallbackPoster()
    assert exc_fb.value.code == "wayland_display_missing"

    # 2) Version parser handles Hyprland j/version payloads cleanly
    assert linux_wayland_pointer.parse_hyprland_version('{"version": "0.56.0", "tag": "v0.56.0"}') == (0, 56, 0)
    assert linux_wayland_pointer.parse_hyprland_version('{"tag": "v0.56.1-1-gdeadbeef"}') == (0, 56, 1)
    assert linux_wayland_pointer.parse_hyprland_version('{"version": "0.54.2"}') == (0, 54, 2)
    assert linux_wayland_pointer.parse_hyprland_version("ok") is None

    # 3) Hyprland 0.56+ refused at init AND runtime Lua parse error refused in move()
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="fw-h56-") as td:
        base = Path(td)
        wl_sock = base / "wayland-1"
        wl_sock.write_text("", encoding="utf-8")
        hypr_sock = base / "h.sock"
        state = {"version": '{"version": "0.56.0", "tag": "v0.56.0"}', "move_reply": "ok"}
        stop = threading.Event()
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(str(hypr_sock))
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
                    cmd = conn.recv(4096).decode("utf-8")
                    if cmd == "j/version":
                        conn.sendall(state["version"].encode("utf-8"))
                    elif cmd == "j/monitors":
                        conn.sendall(
                            json.dumps(
                                [{"id": 0, "name": "HDMI-A-1", "x": 0, "y": 0, "width": 1920, "height": 1080, "scale": 1.0}]
                            ).encode("utf-8")
                        )
                    elif cmd.startswith("dispatch movecursor "):
                        conn.sendall(state["move_reply"].encode("utf-8"))
                    else:
                        conn.sendall(b"ok")

        t = threading.Thread(target=serve, daemon=True)
        t.start()
        try:
            with pytest.raises(linux_wayland_pointer.HyprlandFallbackUnsupported) as exc_56:
                linux_wayland_pointer.HyprctlFallbackPoster(wayland_socket=wl_sock, hypr_socket=hypr_sock)
            assert exc_56.value.code == "hyprland_movecursor_unsupported"

            # Unversioned/pre-0.56 build allowed at init, but Lua parse error reply in move() fails closed
            state["version"] = '{"version": "0.54.2"}'
            state["move_reply"] = "lua: [string]:1: syntax error near 'movecursor'"
            poster = linux_wayland_pointer.HyprctlFallbackPoster(wayland_socket=wl_sock, hypr_socket=hypr_sock)
            with pytest.raises(linux_wayland_pointer.HyprlandFallbackUnsupported) as exc_lua:
                poster.move(500.0, 500.0)
            assert exc_lua.value.code == "hyprland_movecursor_unsupported"
        finally:
            stop.set()
            srv.close()
            t.join(timeout=2)


# ---------------------------------------------------------------------------
# 7. R3P6 — Live Omarchy catches (non-running .desktop fallthrough, live CUA
#    paragraph regex, Chromium/PWA NativeWaylandWindow hint & menu error.code)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_r3_7_non_running_desktop_entry_falls_through_to_hyprland_client(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Fix 1: non-running .desktop row (running=False, pid=0) must check Hyprland clients before 'not running'."""
    from jevdual import native as fw_native

    app_dir = tmp_path / "apps"
    app_dir.mkdir()
    _write_omarchy_desktop_entries(app_dir)
    linux_guards._scan_desktop_index.cache_clear()
    monkeypatch.setattr(linux_guards, "_default_desktop_dirs", lambda: (str(app_dir),))
    monkeypatch.setattr(fw_native, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(
        linux_guards,
        "x11_display_socket_status",
        lambda *_a, **_kw: {"configured": True, "status": "ok", "reachable": True},
    )
    monkeypatch.setattr("jevdual.effectors.cua.list_apps_input", lambda: None)
    monkeypatch.setattr("jevdual.effectors.cua.list_windows_input", lambda **kw: SimpleNamespace(**kw))

    wayland_clients = [
        linux_guards.HyprClient(
            address="0x1", mapped=True, hidden=False, x=0, y=0, width=1000, height=800,
            monitor=0, workspace_id=1, floating=False, fullscreen=False, focus_history_id=0,
            app_class="libreoffice-writer", initial_class="soffice.bin", pid=1001,
            title="Report.odt - LibreOffice Writer", stable_id="0x11", xwayland=False,
        ),
        linux_guards.HyprClient(
            address="0x2", mapped=True, hidden=False, x=1920, y=0, width=1000, height=800,
            monitor=1, workspace_id=2, floating=False, fullscreen=False, focus_history_id=1,
            app_class="chrome-photos.google.com__-Default", initial_class="chrome-photos.google.com__-Default",
            pid=2002, title="Google Photos", stable_id="0x22", xwayland=False,
        ),
    ]
    monkeypatch.setattr(fw_cli, "_hyprland_window_clients", lambda: (wayland_clients, True))
    monkeypatch.setattr(fw_native, "_has_native_wayland_hyprland_window", lambda pid: pid in (1001, 2002))

    class FakeWaylandDriver:
        async def list_apps(self, _inp: Any) -> Any:
            return SimpleNamespace(
                apps=[
                    # Installed .desktop rows returned with running=False, pid=0 on live Hyprland
                    SimpleNamespace(name="LibreOffice Writer", running=False, pid=0, bundle_id=""),
                    SimpleNamespace(name="Google Photos", running=False, pid=0, bundle_id=""),
                    SimpleNamespace(name="Not Open App", running=False, pid=0, bundle_id=""),
                    # Live process rows
                    SimpleNamespace(name="soffice.bin", running=True, pid=1001, bundle_id=""),
                    SimpleNamespace(name="chrome", running=True, pid=2002, bundle_id=""),
                ]
            )

        async def list_windows(self, _inp: Any) -> Any:
            return SimpleNamespace(windows=[])

    drv = FakeWaylandDriver()

    # LibreOffice Writer resolves past the non-running .desktop row -> NativeWaylandWindow (GTK/Qt hint)
    with pytest.raises(fw_native.NativeWaylandWindow) as exc_lo:
        await fw_native.find_window(drv, "LibreOffice Writer")
    assert "installed but not running" not in str(exc_lo.value)
    assert "GDK_BACKEND=x11" in str(exc_lo.value)

    # Google Photos resolves past the non-running .desktop row -> NativeWaylandWindow (Chromium --ozone-platform=x11)
    with pytest.raises(fw_native.NativeWaylandWindow) as exc_gp:
        await fw_native.find_window(drv, "Google Photos")
    assert "installed but not running" not in str(exc_gp.value)
    assert "--ozone-platform=x11" in str(exc_gp.value)
    assert "GDK_BACKEND=x11" not in str(exc_gp.value)

    # Truly unopened installed app still reports 'installed but not running'
    with pytest.raises(LookupError, match="installed but not running"):
        await fw_native.find_window(drv, "Not Open App")

    # Shared-PID title disambiguation and ambiguity LookupError stay intact after non-running .desktop fallthrough
    (app_dir / "libreoffice-calc.desktop").write_text(
        "[Desktop Entry]\nType=Application\nName=LibreOffice Calc\nStartupWMClass=libreoffice-calc\n",
        encoding="utf-8",
    )
    linux_guards._scan_desktop_index.cache_clear()
    shared_clients = [
        linux_guards.HyprClient(
            address="0x11", mapped=True, hidden=False, x=0, y=0, width=1000, height=800,
            monitor=0, workspace_id=1, floating=False, fullscreen=False, focus_history_id=0,
            app_class="libreoffice-writer", initial_class="soffice.bin", pid=1001,
            title="Report.odt - LibreOffice Writer", stable_id="0x11", xwayland=True,
        ),
        linux_guards.HyprClient(
            address="0x12", mapped=True, hidden=False, x=100, y=100, width=1000, height=800,
            monitor=0, workspace_id=1, floating=False, fullscreen=False, focus_history_id=1,
            app_class="libreoffice-calc", initial_class="soffice.bin", pid=1001,
            title="Budget.ods - LibreOffice Calc", stable_id="0x12", xwayland=True,
        ),
    ]
    monkeypatch.setattr(fw_cli, "_hyprland_window_clients", lambda: (shared_clients, True))
    monkeypatch.setattr(fw_native, "_has_native_wayland_hyprland_window", lambda _pid: False)

    class FakeSharedX11Driver:
        async def list_apps(self, _inp: Any) -> Any:
            return SimpleNamespace(
                apps=[
                    SimpleNamespace(name="LibreOffice Writer", running=False, pid=0, bundle_id=""),
                    SimpleNamespace(name="LibreOffice Calc", running=False, pid=0, bundle_id=""),
                    SimpleNamespace(name="soffice.bin", running=True, pid=1001, bundle_id=""),
                ]
            )

        async def list_windows(self, _inp: Any) -> Any:
            return SimpleNamespace(
                windows=[
                    SimpleNamespace(
                        window_id=701,
                        title="Report.odt - LibreOffice Writer",
                        bounds=SimpleNamespace(width=1000, height=800),
                    ),
                ]
            )

    shared_drv = FakeSharedX11Driver()
    assert await fw_native.find_window(shared_drv, "LibreOffice Writer") == (
        1001,
        701,
        "Report.odt - LibreOffice Writer",
    )
    with pytest.raises(LookupError, match="ambiguous on shared pid 1001"):
        await fw_native.find_window(shared_drv, "LibreOffice Calc")


def test_r3_7_live_cua_paragraph_line_projected_cleanly() -> None:
    """Fix 2: live CUA Linux paragraph lines without '=' and with value/actions project cleanly."""
    from jevdual import native as fw_native

    tree_md = (
        '- [26] paragraph "Footwork R3 paragraph body" value="Footwork R3 paragraph body" [actions=[]]\n'
        '- [27] paragraph "" value="Fallback value-only paragraph" [actions=[]]\n'
        '  - [28] paragraph = "Legacy equals paragraph"'
    )
    snap = SimpleNamespace(
        app_name="LibreOffice Writer",
        window_title="Untitled 1 - LibreOffice Writer",
        elements=[
            SimpleNamespace(
                index=26,
                role="paragraph",
                name="Footwork R3 paragraph body",
                value="Footwork R3 paragraph body",
                description="",
                help="",
                identifier="",
                parent_index=None,
                bounds=SimpleNamespace(x=10.0, y=20.0, width=400.0, height=30.0),
                actions=[],
                enabled=True,
                focused=False,
                in_web_content=False,
            )
        ],
        tree_markdown=tree_md,
        elements_complete=True,
        truncated=False,
    )

    nm = fw_native.menu_from_snapshot(snap, linux_text={})
    assert "Footwork R3 paragraph body" in nm.menu.page_text
    assert "Fallback value-only paragraph" in nm.menu.page_text
    assert "Legacy equals paragraph" in nm.menu.page_text
    assert "value=" not in nm.menu.page_text
    assert "[actions=" not in nm.menu.page_text
    assert nm.menu.omitted.get("static_text_ambiguous", 0) == 0
    assert nm.menu.omitted.get("static_text_preview") == 1


def test_r3_7_chromium_wayland_hint_and_menu_error_code(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Fix 3: Chromium/PWA NativeWaylandWindow gets --ozone-platform=x11 and menu emits window_native_wayland."""
    from jevdual import agent_cli
    from jevdual import native as fw_native

    app_dir = tmp_path / "apps"
    app_dir.mkdir()
    _write_omarchy_desktop_entries(app_dir)
    linux_guards._scan_desktop_index.cache_clear()
    monkeypatch.setattr(linux_guards, "_default_desktop_dirs", lambda: (str(app_dir),))
    monkeypatch.setattr(fw_native, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(
        linux_guards,
        "x11_display_socket_status",
        lambda *_a, **_kw: {"configured": True, "status": "ok", "reachable": True},
    )
    monkeypatch.setattr("jevdual.effectors.cua.list_apps_input", lambda: None)
    monkeypatch.setattr("jevdual.effectors.cua.list_windows_input", lambda **kw: SimpleNamespace(**kw))

    # 1) Direct 'chrome' match in find_window emits --ozone-platform=x11 (not hardcoded GDK_BACKEND=x11)
    monkeypatch.setattr(fw_native, "_has_native_wayland_hyprland_window", lambda pid: pid == 2002)
    monkeypatch.setattr(fw_native, "_native_wayland_hyprland_class", lambda _pid: "chrome-photos.google.com__-Default")

    class FakeChromeDriver:
        async def list_apps(self, _inp: Any) -> Any:
            return SimpleNamespace(apps=[SimpleNamespace(name="chrome", running=True, pid=2002, bundle_id="")])

        async def list_windows(self, _inp: Any) -> Any:
            return SimpleNamespace(windows=[])

        async def shutdown(self) -> None:
            return None

    import asyncio

    with pytest.raises(fw_native.NativeWaylandWindow) as exc:
        asyncio.run(fw_native.find_window(FakeChromeDriver(), "chrome"))
    assert "--ozone-platform=x11" in str(exc.value)
    assert "GDK_BACKEND=x11" not in str(exc.value)

    # 2) Full --json menu --app "Google Photos" route emits error.code="window_native_wayland" (not arguments_invalid)
    async def fake_find_window(_driver: Any, app_name: str, *, title_contains: str = "") -> tuple[int, int, str]:
        raise fw_native.NativeWaylandWindow(
            f"window_native_wayland: {app_name!r} (pid 2002) is a native Wayland window that "
            "X11/AT-SPI cannot bind; relaunch with --ozone-platform=x11 (and NO_AT_BRIDGE=0 for AT-SPI)"
        )

    monkeypatch.setattr("jevdual.effectors.desktop_effector", lambda: FakeChromeDriver())
    monkeypatch.setattr(fw_native, "find_window", fake_find_window)

    rc = agent_cli.route(["--json", "menu", "--app", "Google Photos"], fw_cli._legacy_main)
    assert rc == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["exit_code"] == 2
    assert payload["command_completed"] is False
    assert payload["error"]["code"] == "window_native_wayland"
    assert "--ozone-platform=x11" in payload["error"]["message"]
    assert "--ozone-platform=x11" in payload["error"]["hint"]
    assert "GDK_BACKEND=x11" not in payload["error"]["hint"]

    # 3) _classify_error also emits Chromium hint on start --app "Google Photos"
    err_start = agent_cli._classify_error(
        2,
        "not starting: window_native_wayland: 'Google Photos' (pid 2002) is a native Wayland window; "
        "relaunch with --ozone-platform=x11 (and NO_AT_BRIDGE=0 for AT-SPI)\n",
        None,
        ["start", "check", "--app", "Google Photos"],
    )
    assert err_start is not None
    assert err_start["code"] == "window_native_wayland"
    assert "--ozone-platform=x11" in err_start["hint"]
    assert "GDK_BACKEND=x11" not in err_start["hint"]
