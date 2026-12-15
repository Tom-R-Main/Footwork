"""Opt-in Linux development qualification command for real isolated Linux scratch hosts (LSM4).

Safe by default: running without ``--execute-live`` performs a read-only host and
prerequisite inventory and emits a structured ``missing_host`` report on macOS or
Linux hosts lacking compositor/display/portal sockets without posting real input,
opening SSH/network connections, installing packages, or triggering portal consent dialogs.

Run directly::

    python -m jevdual.linux_dev_qualify --json
    python -m jevdual.linux_dev_qualify --execute-live --surface hyprland --pid 1234 --window-id 12345 --json

CLI integration hook for ``cli.py``::

    from jevdual import linux_dev_qualify
    linux_dev_qualify.add_parser(subparsers)
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jevdual import linux_filmed, linux_guards, linux_pointer, linux_portal_pointer, linux_wayland_pointer
from jevdual.coordination import checkpoint

EXIT_OK = 0
EXIT_MISSING_HOST = 3
EXIT_FAILED = 4

SURFACES: tuple[str, ...] = ("hyprland", "x11", "wayland-writer", "portal")


@dataclass(frozen=True)
class SurfaceVerdict:
    surface: str
    status: str  # ready | passed | failed | missing_host | missing_prerequisite | skipped
    detail: str
    missing: tuple[str, ...] = ()
    evidence: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "surface": self.surface,
            "status": self.status,
            "detail": self.detail,
            "missing": list(self.missing),
            "evidence": dict(self.evidence or {}),
        }


def _libei_available() -> bool:
    if sys.platform != "linux":
        return False
    try:
        ctypes.CDLL("libei.so.1")
        return True
    except OSError:
        return False


def _parse_point(raw: str | None) -> tuple[float, float] | None:
    if raw is None:
        return None
    parts = [p.strip() for p in raw.split(",")]
    if len(parts) != 2:
        raise ValueError(f"--point expects X,Y, got {raw!r}")
    return (float(parts[0]), float(parts[1]))


def probe_linux_host(
    *,
    platform_name: str | None = None,
    env: Mapping[str, str] | None = None,
    hypr_socket_fn: Callable[[dict[str, str] | None], Path | None] | None = None,
    wayland_socket_fn: Callable[[dict[str, str] | None], Path | None] | None = None,
    x11_status_fn: Callable[[str | None], dict[str, Any]] | None = None,
    portal_available_fn: Callable[[], bool] | None = None,
    portal_probe_fn: Callable[[Mapping[str, str]], dict[str, Any]] | None = None,
    libei_available_fn: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """Read-only host and surface prerequisite inventory (never posts input or opens consent dialogs)."""
    plat = sys.platform if platform_name is None else platform_name
    source = dict(os.environ) if env is None else dict(env)

    if plat != "linux":
        return {
            "platform": plat,
            "is_linux": False,
            "host_status": "missing_host",
            "desktop": source.get("XDG_CURRENT_DESKTOP") or None,
            "wayland_display": None,
            "wayland_socket_present": False,
            "hyprland_socket_present": False,
            "x11_status": {
                "reachable": False,
                "status": "missing_host",
                "hint": f"requires a real isolated Linux scratch host (current platform is {plat!r})",
            },
            "dbus_session_configured": False,
            "portal_remote_desktop_available": False,
            "portal_pointer_supported": False,
            "portal_backend_eis_supported": None,
            "portal_backend_eis_status": "unavailable",
            "libei_available": False,
            "atspi_bus_configured": False,
        }

    hypr_fn = hypr_socket_fn if hypr_socket_fn is not None else linux_pointer.hyprland_socket_path
    wl_fn = wayland_socket_fn if wayland_socket_fn is not None else linux_wayland_pointer.wayland_socket_path
    x11_fn = x11_status_fn if x11_status_fn is not None else linux_guards.x11_display_socket_status
    libei_fn = libei_available_fn if libei_available_fn is not None else _libei_available

    wl_sock = wl_fn(source)
    hypr_sock = hypr_fn(source)
    x11_status = x11_fn(source.get("DISPLAY"))
    dbus_configured = bool(source.get("DBUS_SESSION_BUS_ADDRESS", "").strip())
    if not dbus_configured:
        portal_probe: dict[str, Any] = {
            "available": False,
            "dbus_session_configured": False,
            "remote_desktop_present": False,
            "frontend_version": None,
            "available_device_types_mask": None,
            "pointer_supported": False,
            "keyboard_supported": False,
            "frontend_connect_to_eis_advertised": False,
            "frontend_notify_pointer_absolute_advertised": False,
            "backend_impls": {},
            "backend_eis_supported": None,
            "backend_eis_status": "unavailable",
        }
    elif portal_probe_fn is not None:
        portal_probe = dict(portal_probe_fn(source))
    elif portal_available_fn is not None:
        avail = bool(portal_available_fn())
        portal_probe = {
            "available": avail,
            "dbus_session_configured": True,
            "remote_desktop_present": avail,
            "frontend_version": None,
            "available_device_types_mask": None,
            "pointer_supported": avail,
            "keyboard_supported": False,
            "frontend_connect_to_eis_advertised": False,
            "frontend_notify_pointer_absolute_advertised": False,
            "backend_impls": {},
            "backend_eis_supported": None,
            "backend_eis_status": "unverified_backend" if avail else "unavailable",
        }
    else:
        portal_probe = linux_portal_pointer.probe_portal_remote_desktop(env=source)

    portal_ok = bool(portal_probe.get("available", False))
    libei_ok = bool(libei_fn())
    atspi_configured = bool(source.get("AT_SPI_BUS_ADDRESS", "").strip()) or dbus_configured

    any_surface = bool(hypr_sock or x11_status.get("reachable") or portal_ok)
    return {
        "platform": plat,
        "is_linux": True,
        "host_status": "ready" if any_surface else "missing_host",
        "desktop": source.get("XDG_CURRENT_DESKTOP") or None,
        "wayland_display": source.get("WAYLAND_DISPLAY") or None,
        "wayland_socket_present": wl_sock is not None,
        "hyprland_socket_present": hypr_sock is not None,
        "x11_status": {
            "reachable": bool(x11_status.get("reachable", False)),
            "status": x11_status.get("status"),
            "display": x11_status.get("display"),
            "abstract_only": bool(x11_status.get("abstract_only", False)),
            "hint": x11_status.get("hint"),
        },
        "dbus_session_configured": dbus_configured,
        "portal_remote_desktop_available": portal_ok,
        "portal_pointer_supported": bool(portal_probe.get("pointer_supported", False)),
        "portal_backend_eis_supported": portal_probe.get("backend_eis_supported"),
        "portal_backend_eis_status": str(portal_probe.get("backend_eis_status") or "unavailable"),
        "portal_probe": portal_probe,
        "libei_available": libei_ok,
        "atspi_bus_configured": atspi_configured,
    }


def _evaluate_probe_surfaces(host: dict[str, Any], selected: Sequence[str]) -> list[SurfaceVerdict]:
    verdicts: list[SurfaceVerdict] = []
    if not host["is_linux"]:
        plat = host["platform"]
        for surface in selected:
            verdicts.append(
                SurfaceVerdict(
                    surface=surface,
                    status="missing_host",
                    detail=(
                        f"Linux development qualification for {surface!r} requires an isolated Linux scratch "
                        f"host; current host platform is {plat!r}."
                    ),
                    missing=("linux_scratch_host",),
                )
            )
        return verdicts

    for surface in selected:
        if surface == "hyprland":
            missing: list[str] = []
            if not host["wayland_socket_present"]:
                missing.append("WAYLAND_DISPLAY")
            if not host["hyprland_socket_present"]:
                missing.append("HYPRLAND_INSTANCE_SIGNATURE/.socket.sock")
            if missing:
                verdicts.append(
                    SurfaceVerdict(
                        surface=surface,
                        status="missing_host",
                        detail="Hyprland Wayland scratch session sockets are not present on this host.",
                        missing=tuple(missing),
                    )
                )
            else:
                verdicts.append(
                    SurfaceVerdict(
                        surface=surface,
                        status="ready",
                        detail="Hyprland IPC and Wayland sockets are present (opt in with --execute-live).",
                    )
                )
        elif surface == "x11":
            x11 = host["x11_status"]
            if not x11.get("reachable"):
                verdicts.append(
                    SurfaceVerdict(
                        surface=surface,
                        status="missing_host",
                        detail=str(x11.get("hint") or "No reachable local X11 filesystem socket on this host."),
                        missing=("DISPLAY/X11_filesystem_socket",),
                        evidence={"x11_status": x11},
                    )
                )
            else:
                verdicts.append(
                    SurfaceVerdict(
                        surface=surface,
                        status="ready",
                        detail=f"Isolated X11 display {x11.get('display')} is reachable (opt in with --execute-live).",
                        evidence={"x11_status": x11},
                    )
                )
        elif surface == "wayland-writer":
            missing_w: list[str] = []
            if not host["hyprland_socket_present"]:
                missing_w.append("HYPRLAND_INSTANCE_SIGNATURE/.socket.sock")
            if not host["atspi_bus_configured"]:
                missing_w.append("AT_SPI_BUS_ADDRESS/DBUS_SESSION_BUS_ADDRESS")
            if missing_w:
                verdicts.append(
                    SurfaceVerdict(
                        surface=surface,
                        status="missing_host",
                        detail="Native Wayland Hyprland LibreOffice Writer prerequisites are not present.",
                        missing=tuple(missing_w),
                    )
                )
            else:
                verdicts.append(
                    SurfaceVerdict(
                        surface=surface,
                        status="ready",
                        detail="Hyprland IPC and AT-SPI/D-Bus session are configured (opt in with --execute-live).",
                    )
                )
        elif surface == "portal":
            missing_p: list[str] = []
            portal_probe = host.get("portal_probe") or {}
            if not host["wayland_socket_present"]:
                missing_p.append("WAYLAND_DISPLAY")
            if not host["dbus_session_configured"]:
                missing_p.append("DBUS_SESSION_BUS_ADDRESS")
            elif not host["portal_remote_desktop_available"]:
                if portal_probe.get("remote_desktop_present") and not host.get("portal_pointer_supported", False):
                    missing_p.append("org.freedesktop.portal.RemoteDesktop:pointer")
                else:
                    missing_p.append("org.freedesktop.portal.RemoteDesktop")
            if missing_p:
                detail = (
                    "RemoteDesktop portal is exported but AvailableDeviceTypes does not advertise pointer support."
                    if "org.freedesktop.portal.RemoteDesktop:pointer" in missing_p
                    else "GNOME/KDE Wayland RemoteDesktop portal is not available on this host."
                )
                verdicts.append(
                    SurfaceVerdict(
                        surface=surface,
                        status="missing_host",
                        detail=detail,
                        missing=tuple(missing_p),
                        evidence={"portal_probe": portal_probe} if portal_probe else None,
                    )
                )
            else:
                backend_eis_supported = host.get("portal_backend_eis_supported")
                backend_eis_status = host.get("portal_backend_eis_status", "unverified_backend")
                if backend_eis_supported is True:
                    eis_note = "backend_eis=supported"
                elif backend_eis_supported is False:
                    eis_note = f"backend_eis={backend_eis_status} (D-Bus NotifyPointer fallback expected)"
                else:
                    eis_note = f"backend_eis={backend_eis_status} (not inferred from frontend XML)"
                verdicts.append(
                    SurfaceVerdict(
                        surface=surface,
                        status="ready",
                        detail=(
                            "RemoteDesktop portal is pointer-capable "
                            f"(libei_available={host['libei_available']}, {eis_note}); pass --execute-live "
                            "--allow-portal-session on an isolated scratch host to verify live session setup."
                        ),
                        evidence={
                            "libei_available": host["libei_available"],
                            "pointer_supported": host.get("portal_pointer_supported", True),
                            "backend_eis_supported": backend_eis_supported,
                            "backend_eis_status": backend_eis_status,
                            "frontend_version": portal_probe.get("frontend_version"),
                            "frontend_connect_to_eis_advertised": portal_probe.get(
                                "frontend_connect_to_eis_advertised"
                            ),
                            "backend_impls": portal_probe.get("backend_impls", {}),
                        },
                    )
                )
    return verdicts


def _execute_live_surface(
    surface: str,
    host: dict[str, Any],
    *,
    pid: int | None,
    window_id: int | None,
    window_address: str | None,
    mode: str,
    url: str | None,
    point: tuple[float, float] | None,
    document_name: str | None,
    title_contains: str | None,
    allow_portal_session: bool,
    env: Mapping[str, str] | None = None,
    monitors_fn: Callable[[], list[linux_pointer.LogicalDisplay]] | None = None,
    x11_displays_fn: Callable[[], list[linux_pointer.LogicalDisplay]] | None = None,
    resolve_geometry_fn: Callable[..., linux_filmed.LinuxFilmedGeometry] | None = None,
    scene_change_fn: Callable[..., str | None] | None = None,
    writer_bind_fn: Callable[..., Any] | None = None,
    writer_read_fn: Callable[..., Any] | None = None,
    portal_poster_cls: Any = None,
) -> SurfaceVerdict:
    checkpoint()
    if surface == "hyprland":
        if not host["hyprland_socket_present"] or not host["wayland_socket_present"]:
            return SurfaceVerdict(
                surface=surface,
                status="missing_host",
                detail="Hyprland Wayland sockets are missing on this host; cannot run live Hyprland check.",
                missing=("WAYLAND_DISPLAY", "HYPRLAND_INSTANCE_SIGNATURE/.socket.sock"),
            )
        mon_fn = monitors_fn if monitors_fn is not None else linux_pointer.hyprland_monitors
        try:
            displays = mon_fn()
        except Exception as exc:  # noqa: BLE001
            return SurfaceVerdict(
                surface=surface,
                status="failed",
                detail=f"Hyprland monitor geometry query failed: {exc}",
            )
        if pid is None or (window_id is None and not window_address):
            return SurfaceVerdict(
                surface=surface,
                status="skipped",
                detail=(
                    f"Hyprland monitor query succeeded ({len(displays)} display(s)); pass --pid and "
                    "--window-id (or --window-address) to verify live filmed scene geometry & owner proof."
                ),
                evidence={"displays": [d.to_trace_dict() for d in displays]},
            )
        geo_fn = resolve_geometry_fn if resolve_geometry_fn is not None else linux_filmed.resolve_linux_filmed_geometry
        sc_fn = scene_change_fn if scene_change_fn is not None else linux_filmed.linux_filmed_scene_change
        try:
            geo = geo_fn(pid, window_id or 0, mode=mode, window_address=window_address)
        except linux_filmed.LinuxFilmedRefusal as exc:
            return SurfaceVerdict(
                surface=surface,
                status="failed",
                detail=f"fresh Hyprland filmed geometry refused: {exc}",
                evidence={"code": exc.code},
            )
        from jevdual.filmed import Filmed

        probe_filmed = Filmed(
            window=geo.window,
            content=geo.content,
            linux_scene={
                "basis": geo.basis,
                "process_start": geo.process_start,
                "window_address": geo.window_address,
                "workspace_id": geo.workspace_id,
                "monitor_id": geo.monitor_id,
                "display_layout": [list(item) for item in geo.display_layout],
                "x11_desktop": geo.x11_desktop,
                "app_class": geo.app_class,
                "web_basis": geo.web_basis,
            },
        )
        scene_err = sc_fn(pid, window_id or 0, probe_filmed, mode=mode, url=url, point=point)
        if scene_err is not None:
            return SurfaceVerdict(
                surface=surface,
                status="failed",
                detail=f"Hyprland scene/owner check refused: {scene_err}",
                evidence={"geometry": geo.to_dict()},
            )
        return SurfaceVerdict(
            surface=surface,
            status="passed",
            detail="Hyprland fresh filmed geometry and live scene/owner verification passed (0 input posted).",
            evidence={"geometry": geo.to_dict(), "displays": [d.to_trace_dict() for d in displays]},
        )

    if surface == "x11":
        if not host["x11_status"].get("reachable"):
            return SurfaceVerdict(
                surface=surface,
                status="missing_host",
                detail=str(host["x11_status"].get("hint") or "No reachable local X11 display on this host."),
                missing=("DISPLAY/X11_filesystem_socket",),
            )
        disp_fn = x11_displays_fn if x11_displays_fn is not None else linux_pointer.x11_display_geometry
        try:
            displays = disp_fn()
        except Exception as exc:  # noqa: BLE001
            return SurfaceVerdict(surface=surface, status="failed", detail=f"X11 display geometry failed: {exc}")
        if pid is None or window_id is None:
            return SurfaceVerdict(
                surface=surface,
                status="skipped",
                detail=(
                    f"X11 display query succeeded ({len(displays)} display(s)); pass --pid and --window-id "
                    "to verify live X11 filmed geometry, active desktop, and owner hit proof."
                ),
                evidence={"displays": [d.to_trace_dict() for d in displays]},
            )
        geo_fn = resolve_geometry_fn if resolve_geometry_fn is not None else linux_filmed.resolve_linux_filmed_geometry
        sc_fn = scene_change_fn if scene_change_fn is not None else linux_filmed.linux_filmed_scene_change
        try:
            geo = geo_fn(pid, window_id, mode=mode)
        except linux_filmed.LinuxFilmedRefusal as exc:
            return SurfaceVerdict(
                surface=surface,
                status="failed",
                detail=f"fresh X11 filmed geometry refused: {exc}",
                evidence={"code": exc.code},
            )
        from jevdual.filmed import Filmed

        probe_filmed = Filmed(
            window=geo.window,
            content=geo.content,
            linux_scene={
                "basis": geo.basis,
                "process_start": geo.process_start,
                "window_address": geo.window_address,
                "workspace_id": geo.workspace_id,
                "monitor_id": geo.monitor_id,
                "display_layout": [list(item) for item in geo.display_layout],
                "x11_desktop": geo.x11_desktop,
                "app_class": geo.app_class,
                "web_basis": geo.web_basis,
            },
        )
        scene_err = sc_fn(pid, window_id, probe_filmed, mode=mode, url=url, point=point)
        if scene_err is not None:
            return SurfaceVerdict(
                surface=surface,
                status="failed",
                detail=f"X11 scene/owner check refused: {scene_err}",
                evidence={"geometry": geo.to_dict()},
            )
        return SurfaceVerdict(
            surface=surface,
            status="passed",
            detail="X11 fresh filmed geometry and live scene/owner verification passed (0 input posted).",
            evidence={"geometry": geo.to_dict(), "displays": [d.to_trace_dict() for d in displays]},
        )

    if surface == "wayland-writer":
        if not host["hyprland_socket_present"] or not host["atspi_bus_configured"]:
            return SurfaceVerdict(
                surface=surface,
                status="missing_host",
                detail="Hyprland IPC and AT-SPI bus prerequisites are missing on this host.",
                missing=("HYPRLAND_INSTANCE_SIGNATURE/.socket.sock", "AT_SPI_BUS_ADDRESS"),
            )
        from jevdual import linux_wayland_writer

        bind_fn = writer_bind_fn if writer_bind_fn is not None else linux_wayland_writer.bind_writer
        read_fn = writer_read_fn if writer_read_fn is not None else linux_wayland_writer.read_writer
        try:
            binding = bind_fn(
                address=window_address,
                document_name=document_name,
                title_contains=title_contains,
                require_active_workspace=True,
                require_focus=False,
            )
            readback = read_fn(binding, require_active_workspace=True, require_focus=False)
        except linux_wayland_writer.WaylandWriterRefusal as exc:
            return SurfaceVerdict(
                surface=surface,
                status="failed",
                detail=f"Wayland LibreOffice Writer bind/read refused: {exc}",
                evidence={"code": exc.code, "details": exc.details},
            )
        return SurfaceVerdict(
            surface=surface,
            status="passed",
            detail=(
                f"Bound and read native Wayland LibreOffice Writer document "
                f"({len(readback.paragraphs)} paragraph(s), read-only)."
            ),
            evidence={
                "binding": binding.to_dict(),
                "paragraph_count": len(readback.paragraphs),
                "total_codepoints": readback.total_codepoints,
            },
        )

    if surface == "portal":
        if not host["wayland_socket_present"] or not host["portal_remote_desktop_available"]:
            return SurfaceVerdict(
                surface=surface,
                status="missing_host",
                detail="Wayland RemoteDesktop portal is unavailable on this host.",
                missing=("WAYLAND_DISPLAY", "org.freedesktop.portal.RemoteDesktop"),
            )
        if not allow_portal_session:
            return SurfaceVerdict(
                surface=surface,
                status="skipped",
                detail=(
                    "RemoteDesktop portal is available; pass --allow-portal-session to opt into opening "
                    "a live scratch portal session (may display a compositor consent dialog)."
                ),
                evidence={
                    "libei_available": host["libei_available"],
                    "backend_eis_supported": host.get("portal_backend_eis_supported"),
                    "backend_eis_status": host.get("portal_backend_eis_status", "unverified_backend"),
                },
            )
        poster_cls = (
            portal_poster_cls
            if portal_poster_cls is not None
            else linux_portal_pointer.PortalRemoteDesktopPoster
        )
        poster = None
        try:
            if portal_poster_cls is None and env is not None:
                poster = poster_cls(env=env)
            else:
                poster = poster_cls()
            evidence = {
                "transport_mode": poster.transport_mode,
                "posted_basis": poster.posted_basis,
                "eis_region_count": len(poster.eis_regions),
                "mapped_outputs": poster.output_map.to_list() if poster.output_map else [],
            }
            return SurfaceVerdict(
                surface=surface,
                status="passed",
                detail=f"Opened and closed live RemoteDesktop portal session ({poster.transport_mode}, 0 input posted).",
                evidence=evidence,
            )
        except linux_portal_pointer.PortalRemoteDesktopUnavailable as exc:
            err_evidence: dict[str, Any] = {
                "code": exc.code,
                "error_type": type(exc).__name__,
            }
            response_code = getattr(exc, "response_code", None)
            if response_code is not None:
                err_evidence["response_code"] = response_code
            dbus_error = getattr(exc, "dbus_error", None)
            if dbus_error:
                err_evidence["dbus_error"] = dbus_error
            return SurfaceVerdict(
                surface=surface,
                status="failed",
                detail=f"RemoteDesktop portal live session failed: {exc}",
                evidence=err_evidence,
            )
        finally:
            if poster is not None:
                poster.close()

    return SurfaceVerdict(surface=surface, status="failed", detail=f"unknown surface {surface!r}")


def run_linux_dev_qualification(
    *,
    surfaces: Sequence[str] = SURFACES,
    execute_live: bool = False,
    pid: int | None = None,
    window_id: int | None = None,
    window_address: str | None = None,
    mode: str = "native",
    url: str | None = None,
    point: tuple[float, float] | None = None,
    document_name: str | None = None,
    title_contains: str | None = None,
    allow_portal_session: bool = False,
    env: Mapping[str, str] | None = None,
    host_probe_fn: Callable[[], dict[str, Any]] | None = None,
    live_hooks: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Run read-only Linux scratch-host prerequisite check or opt-in live scratch qualification."""
    checkpoint()
    selected = tuple(surfaces) if surfaces else SURFACES
    host = host_probe_fn() if host_probe_fn is not None else probe_linux_host(env=env)

    if not execute_live:
        verdicts = _evaluate_probe_surfaces(host, selected)
        if not host["is_linux"] or all(v.status == "missing_host" for v in verdicts):
            overall = "missing_host"
        elif any(v.status == "ready" for v in verdicts):
            overall = "ready"
        else:
            overall = "missing_prerequisite"
    elif not host["is_linux"]:
        verdicts = _evaluate_probe_surfaces(host, selected)
        overall = "missing_host"
    else:
        hooks = dict(live_hooks or {})
        verdicts = [
            _execute_live_surface(
                s,
                host,
                pid=pid,
                window_id=window_id,
                window_address=window_address,
                mode=mode,
                url=url,
                point=point,
                document_name=document_name,
                title_contains=title_contains,
                allow_portal_session=allow_portal_session,
                env=env,
                monitors_fn=hooks.get("monitors_fn"),
                x11_displays_fn=hooks.get("x11_displays_fn"),
                resolve_geometry_fn=hooks.get("resolve_geometry_fn"),
                scene_change_fn=hooks.get("scene_change_fn"),
                writer_bind_fn=hooks.get("writer_bind_fn"),
                writer_read_fn=hooks.get("writer_read_fn"),
                portal_poster_cls=hooks.get("portal_poster_cls"),
            )
            for s in selected
        ]
        statuses = {v.status for v in verdicts}
        if "failed" in statuses:
            overall = "failed"
        elif statuses <= {"missing_host"}:
            overall = "missing_host"
        elif "missing_host" in statuses or "missing_prerequisite" in statuses:
            overall = "missing_prerequisite"
        elif "passed" in statuses:
            overall = "passed"
        else:
            overall = "skipped"

    return {
        "schema_version": 1,
        "scope": "linux_dev_scratch_qualification",
        "mode": "execute_live" if execute_live else "probe",
        "overall": overall,
        "host": host,
        "surfaces": [v.to_dict() for v in verdicts],
        "notes": [
            "Never substitutes simulated doubles for a missing Linux scratch host.",
            "Posts zero real pointer/keyboard input; portal live session requires explicit --allow-portal-session.",
        ],
    }


def _configure_parser(parser: argparse.ArgumentParser) -> argparse.ArgumentParser:
    parser.add_argument(
        "--surface",
        choices=("all", *SURFACES),
        default="all",
        help="Linux surface to probe or qualify (default: all)",
    )
    parser.add_argument(
        "--execute-live",
        action="store_true",
        help="opt in to executing bounded live checks against a real isolated Linux scratch host",
    )
    parser.add_argument(
        "--require-host",
        action="store_true",
        help="exit non-zero (3) even in read-only probe mode when Linux host prerequisites are missing",
    )
    parser.add_argument(
        "--allow-portal-session",
        action="store_true",
        help="with --execute-live on portal surface, opt into opening and closing a live RemoteDesktop session",
    )
    parser.add_argument("--pid", type=int, help="explicit scratch target PID for Hyprland/X11 scene verification")
    parser.add_argument(
        "--window-id",
        type=lambda raw: int(raw, 0),
        help="explicit scratch target window ID (decimal or 0x... hex)",
    )
    parser.add_argument("--window-address", help="explicit Hyprland compositor address (0x...)")
    parser.add_argument("--mode", choices=("native", "browser"), default="native", help="scene check mode")
    parser.add_argument("--url", help="expected browser page URL for --mode browser scene verification")
    parser.add_argument("--point", help="optional screen point X,Y to verify owner and hit proof")
    parser.add_argument("--document-name", help="exact LibreOffice Writer scratch document name")
    parser.add_argument("--title-contains", help="substring filter for LibreOffice Writer window title")
    parser.add_argument("--json", action="store_true", help="print full JSON report")
    parser.add_argument("--output", type=Path, help="optional path to write JSON report")
    parser.set_defaults(fn=command)
    return parser


def add_parser(sub: Any) -> argparse.ArgumentParser:
    """Attach ``linux-dev-qualify`` subcommand to a parent ``argparse`` subparsers group."""
    parser = sub.add_parser(
        "linux-dev-qualify",
        help="opt-in development probe and isolated Linux scratch-host qualification",
    )
    return _configure_parser(parser)


async def async_command(args: Any) -> int:
    import asyncio

    return await asyncio.to_thread(command, args)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m jevdual.linux_dev_qualify",
        description=(
            "Opt-in Linux development qualification for real isolated Linux scratch hosts "
            "with explicit missing-host reports."
        ),
    )
    return _configure_parser(parser)


def command(args: Any) -> int:
    surfaces = SURFACES if args.surface == "all" else (args.surface,)
    try:
        point = _parse_point(getattr(args, "point", None))
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    report = run_linux_dev_qualification(
        surfaces=surfaces,
        execute_live=bool(getattr(args, "execute_live", False)),
        pid=getattr(args, "pid", None),
        window_id=getattr(args, "window_id", None),
        window_address=getattr(args, "window_address", None),
        mode=getattr(args, "mode", "native"),
        url=getattr(args, "url", None),
        point=point,
        document_name=getattr(args, "document_name", None),
        title_contains=getattr(args, "title_contains", None),
        allow_portal_session=bool(getattr(args, "allow_portal_session", False)),
    )
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    if getattr(args, "json", False):
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(
            f"linux-dev-qualify ({report['mode']}): overall={report['overall']} "
            f"(platform={report['host']['platform']})"
        )
        for item in report["surfaces"]:
            print(f"  [{item['status'].upper()}] {item['surface']}: {item['detail']}")
    overall = report["overall"]
    if overall == "failed":
        return EXIT_FAILED
    if overall in ("missing_host", "missing_prerequisite"):
        if getattr(args, "execute_live", False) or getattr(args, "require_host", False):
            return EXIT_MISSING_HOST
        return EXIT_OK
    return EXIT_OK


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(list(argv) if argv is not None else None)
    return command(args)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
