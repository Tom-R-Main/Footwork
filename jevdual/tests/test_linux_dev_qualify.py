"""Offline regression tests for the opt-in Linux development qualification command (LSM4)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from jevdual import linux_dev_qualify, linux_filmed, linux_pointer


def test_linux_dev_qualify_missing_host_on_non_linux(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(linux_dev_qualify.sys, "platform", "darwin")
    out_file = tmp_path / "missing-host.json"

    # Default read-only probe reports missing_host clearly and exits 0
    rc_probe = linux_dev_qualify.main(["--json", "--output", str(out_file)])
    assert rc_probe == linux_dev_qualify.EXIT_OK
    report = json.loads(capsys.readouterr().out)
    assert report["overall"] == "missing_host"
    assert report["host"]["is_linux"] is False
    assert all(s["status"] == "missing_host" for s in report["surfaces"])
    assert json.loads(out_file.read_text(encoding="utf-8"))["overall"] == "missing_host"

    # --execute-live on non-Linux refuses honestly with EXIT_MISSING_HOST (never fakes pass!)
    rc_live = linux_dev_qualify.main(["--execute-live", "--json"])
    assert rc_live == linux_dev_qualify.EXIT_MISSING_HOST
    live_report = json.loads(capsys.readouterr().out)
    assert live_report["overall"] == "missing_host"
    assert live_report["mode"] == "execute_live"


def test_linux_dev_qualify_linux_host_missing_sockets_and_partial_readiness() -> None:
    host_empty = linux_dev_qualify.probe_linux_host(
        platform_name="linux",
        env={},
        hypr_socket_fn=lambda _e: None,
        wayland_socket_fn=lambda _e: None,
        x11_status_fn=lambda _d: {"reachable": False, "status": "x11_display_not_configured", "hint": "DISPLAY unset"},
        portal_available_fn=lambda: False,
        libei_available_fn=lambda: False,
    )
    assert host_empty["host_status"] == "missing_host"
    rep_empty = linux_dev_qualify.run_linux_dev_qualification(
        execute_live=True, host_probe_fn=lambda: host_empty
    )
    assert rep_empty["overall"] == "missing_host"
    assert all(s["status"] == "missing_host" for s in rep_empty["surfaces"])

    # Host with only isolated X11 reachable: x11 is ready, Wayland/Hyprland/portal report missing_host
    host_x11 = linux_dev_qualify.probe_linux_host(
        platform_name="linux",
        env={"DISPLAY": ":99"},
        hypr_socket_fn=lambda _e: None,
        wayland_socket_fn=lambda _e: None,
        x11_status_fn=lambda _d: {"reachable": True, "status": "x11_display_reachable", "display": ":99"},
        portal_available_fn=lambda: False,
        libei_available_fn=lambda: False,
    )
    rep_probe = linux_dev_qualify.run_linux_dev_qualification(
        execute_live=False, host_probe_fn=lambda: host_x11
    )
    assert rep_probe["overall"] == "ready"
    by_surface = {s["surface"]: s for s in rep_probe["surfaces"]}
    assert by_surface["x11"]["status"] == "ready"
    assert by_surface["hyprland"]["status"] == "missing_host"
    assert by_surface["portal"]["status"] == "missing_host"


def test_linux_dev_qualify_execute_live_hyprland_writer_and_portal_opt_in() -> None:
    host_ready = {
        "platform": "linux",
        "is_linux": True,
        "host_status": "ready",
        "desktop": "Hyprland",
        "wayland_display": "wayland-1",
        "wayland_socket_present": True,
        "hyprland_socket_present": True,
        "x11_status": {"reachable": True, "status": "x11_display_reachable", "display": ":99"},
        "dbus_session_configured": True,
        "portal_remote_desktop_available": True,
        "libei_available": True,
        "atspi_bus_configured": True,
    }
    disp = [linux_pointer.LogicalDisplay(0, "DP-1", 0.0, 0.0, 1920.0, 1080.0, 1.0, 1920, 1080)]
    geo = linux_filmed.LinuxFilmedGeometry(
        window=(100.0, 100.0, 1200.0, 900.0),
        content=(100.0, 168.0, 1200.0, 812.0),
        basis="hyprland_ipc",
        process_start="start-42",
        window_address="0x1234",
        workspace_id=1,
        monitor_id=0,
        app_class="google-chrome",
        web_basis="atspi_document_web",
    )

    class _FakeWriterBinding:
        def to_dict(self) -> dict[str, Any]:
            return {"handle": {"address": "0x1234"}}

    fake_readback = SimpleNamespace(paragraphs=("hello",), total_codepoints=5)

    # Portal without --allow-portal-session is skipped (never triggers unsolicited consent dialog)
    rep_no_portal_opt = linux_dev_qualify.run_linux_dev_qualification(
        surfaces=("hyprland", "wayland-writer", "portal"),
        execute_live=True,
        pid=42,
        window_id=0x18000042,
        mode="browser",
        url="https://example.test/",
        point=(300.0, 300.0),
        allow_portal_session=False,
        host_probe_fn=lambda: host_ready,
        live_hooks={
            "monitors_fn": lambda: disp,
            "resolve_geometry_fn": lambda *_a, **_k: geo,
            "scene_change_fn": lambda *_a, **_k: None,
            "writer_bind_fn": lambda **_k: _FakeWriterBinding(),
            "writer_read_fn": lambda *_a, **_k: fake_readback,
        },
    )
    assert rep_no_portal_opt["overall"] == "passed"
    by_s = {s["surface"]: s for s in rep_no_portal_opt["surfaces"]}
    assert by_s["hyprland"]["status"] == "passed"
    assert by_s["wayland-writer"]["status"] == "passed"
    assert by_s["portal"]["status"] == "skipped"

    # Portal WITH --allow-portal-session opens and closes cleanly with 0 input posted
    closed = [False]

    class _FakePortalPoster:
        transport_mode = "eis"
        posted_basis = "xdg-desktop-portal RemoteDesktop ConnectToEIS/libei; not compositor delivery"
        eis_regions = ()
        output_map = None

        def close(self) -> None:
            closed[0] = True

    rep_portal = linux_dev_qualify.run_linux_dev_qualification(
        surfaces=("portal",),
        execute_live=True,
        allow_portal_session=True,
        host_probe_fn=lambda: host_ready,
        live_hooks={"portal_poster_cls": _FakePortalPoster},
    )
    assert rep_portal["overall"] == "passed"
    assert rep_portal["surfaces"][0]["status"] == "passed"
    assert closed[0] is True


def test_linux_dev_qualify_add_parser_hook() -> None:
    root = argparse.ArgumentParser(prog="footwork")
    sub = root.add_subparsers(dest="cmd")
    linux_dev_qualify.add_parser(sub)
    parsed = root.parse_args(["linux-dev-qualify", "--surface", "hyprland", "--json"])
    assert parsed.cmd == "linux-dev-qualify"
    assert parsed.surface == "hyprland"
    assert parsed.json is True
    assert parsed.fn is linux_dev_qualify.command


def test_probe_linux_host_respects_explicit_env_for_portal_probe(monkeypatch: pytest.MonkeyPatch) -> None:
    seen_envs: list[dict[str, str]] = []

    def fake_probe(*, env=None, timeout_s=2.0):
        seen_envs.append(dict(env or {}))
        return {
            "available": True,
            "dbus_session_configured": True,
            "remote_desktop_present": True,
            "frontend_version": 2,
            "available_device_types_mask": 7,
            "pointer_supported": True,
            "keyboard_supported": True,
            "frontend_connect_to_eis_advertised": True,
            "frontend_notify_pointer_absolute_advertised": True,
            "backend_impls": {},
            "backend_eis_supported": None,
            "backend_eis_status": "unverified_backend",
        }

    monkeypatch.setattr(linux_dev_qualify.linux_portal_pointer, "probe_portal_remote_desktop", fake_probe)

    # Ambient DBUS_SESSION_BUS_ADDRESS must be ignored when explicit env={} is passed.
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/tmp/ambient-bus")
    host_empty = linux_dev_qualify.probe_linux_host(
        platform_name="linux",
        env={},
        hypr_socket_fn=lambda _e: None,
        wayland_socket_fn=lambda _e: None,
        x11_status_fn=lambda _d: {"reachable": False, "status": "x11_display_not_configured"},
        libei_available_fn=lambda: False,
    )
    assert host_empty["dbus_session_configured"] is False
    assert host_empty["portal_remote_desktop_available"] is False
    assert seen_envs == []

    # Explicit env with DBUS_SESSION_BUS_ADDRESS is forwarded even when ambient env has none.
    monkeypatch.delenv("DBUS_SESSION_BUS_ADDRESS", raising=False)
    explicit = {"DBUS_SESSION_BUS_ADDRESS": "unix:path=/tmp/explicit-qual-bus", "XDG_CURRENT_DESKTOP": "KDE"}
    host_exp = linux_dev_qualify.probe_linux_host(
        platform_name="linux",
        env=explicit,
        hypr_socket_fn=lambda _e: None,
        wayland_socket_fn=lambda _e: Path("/run/user/1000/wayland-0"),
        x11_status_fn=lambda _d: {"reachable": False, "status": "x11_display_not_configured"},
        libei_available_fn=lambda: True,
    )
    assert host_exp["portal_remote_desktop_available"] is True
    assert host_exp["portal_backend_eis_supported"] is None
    assert host_exp["portal_backend_eis_status"] == "unverified_backend"
    assert len(seen_envs) == 1
    assert seen_envs[0]["DBUS_SESSION_BUS_ADDRESS"] == "unix:path=/tmp/explicit-qual-bus"


def test_linux_dev_qualify_portal_backend_eis_honesty_and_pointer_negative_control() -> None:
    from jevdual.linux_portal_pointer import PortalBackendError

    base_env = {"DBUS_SESSION_BUS_ADDRESS": "unix:path=/tmp/bus", "WAYLAND_DISPLAY": "wayland-0"}

    # 1) KDE 5.27: frontend v2 advertises ConnectToEIS, backend v1 lacks ConnectToEIS -> never overclaims EIS.
    host_kde = linux_dev_qualify.probe_linux_host(
        platform_name="linux",
        env=base_env,
        hypr_socket_fn=lambda _e: None,
        wayland_socket_fn=lambda _e: Path("/tmp/wayland-0"),
        x11_status_fn=lambda _d: {"reachable": False},
        libei_available_fn=lambda: True,
        portal_probe_fn=lambda _e: {
            "available": True,
            "dbus_session_configured": True,
            "remote_desktop_present": True,
            "frontend_version": 2,
            "available_device_types_mask": 7,
            "pointer_supported": True,
            "keyboard_supported": True,
            "frontend_connect_to_eis_advertised": True,
            "frontend_notify_pointer_absolute_advertised": True,
            "backend_impls": {
                "org.freedesktop.impl.portal.desktop.kde": {
                    "remote_desktop_present": True,
                    "version": 1,
                    "available_device_types_mask": 7,
                    "pointer_supported": True,
                    "connect_to_eis_method_present": False,
                    "eis_supported": False,
                }
            },
            "backend_eis_supported": False,
            "backend_eis_status": "unsupported_backend",
        },
    )
    rep_kde = linux_dev_qualify.run_linux_dev_qualification(
        surfaces=("portal",), execute_live=False, host_probe_fn=lambda: host_kde
    )
    assert rep_kde["overall"] == "ready"
    surf_kde = rep_kde["surfaces"][0]
    assert surf_kde["status"] == "ready"
    assert surf_kde["evidence"]["backend_eis_supported"] is False
    assert surf_kde["evidence"]["backend_eis_status"] == "unsupported_backend"
    assert "D-Bus NotifyPointer fallback expected" in surf_kde["detail"]

    # 2) Pointer-less RemoteDesktop portal (AvailableDeviceTypes=1 keyboard-only) -> missing_host!
    host_no_ptr = linux_dev_qualify.probe_linux_host(
        platform_name="linux",
        env=base_env,
        hypr_socket_fn=lambda _e: None,
        wayland_socket_fn=lambda _e: Path("/tmp/wayland-0"),
        x11_status_fn=lambda _d: {"reachable": False},
        libei_available_fn=lambda: True,
        portal_probe_fn=lambda _e: {
            "available": False,
            "dbus_session_configured": True,
            "remote_desktop_present": True,
            "frontend_version": 2,
            "available_device_types_mask": 1,
            "pointer_supported": False,
            "keyboard_supported": True,
            "frontend_connect_to_eis_advertised": True,
            "frontend_notify_pointer_absolute_advertised": True,
            "backend_impls": {},
            "backend_eis_supported": None,
            "backend_eis_status": "unavailable",
        },
    )
    rep_no_ptr = linux_dev_qualify.run_linux_dev_qualification(
        surfaces=("portal",), execute_live=False, host_probe_fn=lambda: host_no_ptr
    )
    assert rep_no_ptr["overall"] == "missing_host"
    assert rep_no_ptr["surfaces"][0]["missing"] == ["org.freedesktop.portal.RemoteDesktop:pointer"]

    # 3) Live portal failure on PortalBackendError(response=2) reports portal_backend_error, not grant revocation.
    class _BackendErrPoster:
        def __init__(self) -> None:
            raise PortalBackendError("Start failed in portal backend (response=2)", response_code=2)

    rep_live_err = linux_dev_qualify.run_linux_dev_qualification(
        surfaces=("portal",),
        execute_live=True,
        allow_portal_session=True,
        host_probe_fn=lambda: host_kde,
        live_hooks={"portal_poster_cls": _BackendErrPoster},
    )
    assert rep_live_err["overall"] == "failed"
    assert rep_live_err["surfaces"][0]["evidence"] == {
        "code": "portal_backend_error",
        "error_type": "PortalBackendError",
        "response_code": 2,
    }
