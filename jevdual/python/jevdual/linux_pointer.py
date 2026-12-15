"""Linux real-pointer seam: logical HiDPI display geometry, coordinate mapping, hit-testing, and posters.

Coordinates on Linux match compositor logical pixels (the space of Hyprland ``j/clients`` ``at``/``size``
and DemoGeek's ``hyprland.rs`` / ``linux_probe.rs``), while PipeWire capture buffers scale by each
monitor's backing ``scale``. All trace timestamps use ``CLOCK_MONOTONIC`` nanoseconds (timebase 1/1).
"""

from __future__ import annotations

import ctypes
import json
import math
import os
import re
import socket
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_X_LOCK = threading.Lock()
_IPC_TIMEOUT_S = 2.0
_IPC_MAX_BYTES = 4 * 1024 * 1024
_VIRTUAL_POINTER_PRECISION = 16


class LinuxPointerUnavailable(RuntimeError):
    """Raised when no supported Linux real-pointer backend or geometry source is available."""


@dataclass(frozen=True)
class LogicalDisplay:
    """One active Linux display in compositor logical coordinates."""

    id: int
    name: str
    x: float
    y: float
    logical_width: float
    logical_height: float
    backing_scale: float
    physical_width: int
    physical_height: int
    transform: int = 0
    refresh_rate: float | None = None

    @property
    def bounds(self) -> tuple[float, float, float, float]:
        return (self.x, self.y, self.logical_width, self.logical_height)

    def contains(self, x: float, y: float) -> bool:
        return (
            self.x <= x < self.x + self.logical_width
            and self.y <= y < self.y + self.logical_height
        )

    def to_trace_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "id": self.id,
            "name": self.name,
            "bounds": [self.x, self.y, self.logical_width, self.logical_height],
            "backing_scale": self.backing_scale,
            "physical_size": [self.physical_width, self.physical_height],
            "transform": self.transform,
        }
        if self.refresh_rate is not None:
            out["refresh_rate"] = self.refresh_rate
        return out


@dataclass(frozen=True)
class DesktopExtent:
    """Bounding box of all active displays in compositor logical coordinates."""

    min_x: float
    min_y: float
    width: float
    height: float

    @property
    def max_x(self) -> float:
        return self.min_x + self.width

    @property
    def max_y(self) -> float:
        return self.min_y + self.height


# ---- Hyprland IPC -------------------------------------------------------------------------------


def hyprland_socket_path(env: dict[str, str] | None = None) -> Path | None:
    """Return Hyprland's primary IPC socket path when present and safe, matching ``hyprland.rs``."""
    source = os.environ if env is None else env
    sig = source.get("HYPRLAND_INSTANCE_SIGNATURE", "")
    rt = source.get("XDG_RUNTIME_DIR", "")
    if not sig or not rt:
        return None
    sig_path = Path(sig)
    if sig_path.is_absolute() or len(sig_path.parts) != 1 or sig_path.parts[0] in (".", ".."):
        return None
    candidate = Path(rt) / "hypr" / sig / ".socket.sock"
    return candidate if candidate.exists() else None


def hyprland_ipc_query(command: str, *, socket_path: Path | None = None, timeout_s: float = _IPC_TIMEOUT_S) -> str:
    """Send a single Hyprland IPC command over its Unix socket and return the UTF-8 response."""
    sock_path = socket_path if socket_path is not None else hyprland_socket_path()
    if sock_path is None:
        raise LinuxPointerUnavailable("Hyprland IPC socket not found")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
        conn.settimeout(timeout_s)
        conn.connect(str(sock_path))
        conn.sendall(command.encode("utf-8"))
        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = conn.recv(65536)
            if not chunk:
                break
            total += len(chunk)
            if total > _IPC_MAX_BYTES:
                raise LinuxPointerUnavailable(f"Hyprland IPC response exceeded {_IPC_MAX_BYTES} bytes")
            chunks.append(chunk)
    return b"".join(chunks).decode("utf-8")


def parse_hyprland_monitors(payload: Any) -> list[LogicalDisplay]:
    """Parse ``hyprctl -j monitors`` into transform- and scale-adjusted logical displays."""
    data = json.loads(payload) if isinstance(payload, (str, bytes, bytearray)) else payload
    if not isinstance(data, list):
        raise TypeError("Hyprland monitors payload must be a JSON array")
    displays: list[LogicalDisplay] = []
    for item in data:
        if not isinstance(item, dict) or item.get("disabled", False):
            continue
        raw_id = item.get("id")
        raw_w = item.get("width")
        raw_h = item.get("height")
        raw_scale = item.get("scale", 1.0)
        raw_x = item.get("x", 0)
        raw_y = item.get("y", 0)
        raw_transform = item.get("transform", 0)
        if (
            isinstance(raw_id, bool)
            or not isinstance(raw_id, int)
            or isinstance(raw_w, bool)
            or not isinstance(raw_w, int)
            or raw_w <= 0
            or isinstance(raw_h, bool)
            or not isinstance(raw_h, int)
            or raw_h <= 0
            or isinstance(raw_scale, bool)
            or not isinstance(raw_scale, (int, float))
            or not math.isfinite(raw_scale)
            or raw_scale <= 0
            or isinstance(raw_x, bool)
            or not isinstance(raw_x, (int, float))
            or not math.isfinite(raw_x)
            or isinstance(raw_y, bool)
            or not isinstance(raw_y, (int, float))
            or not math.isfinite(raw_y)
        ):
            continue
        transform = int(raw_transform) if isinstance(raw_transform, int) and not isinstance(raw_transform, bool) else 0
        phys_w, phys_h = (raw_h, raw_w) if (transform % 2 == 1) else (raw_w, raw_h)
        scale = float(raw_scale)
        refresh = item.get("refreshRate")
        refresh_val = (
            float(refresh)
            if isinstance(refresh, (int, float)) and not isinstance(refresh, bool) and math.isfinite(refresh)
            else None
        )
        displays.append(
            LogicalDisplay(
                id=raw_id,
                name=str(item.get("name") or f"monitor-{raw_id}"),
                x=float(raw_x),
                y=float(raw_y),
                logical_width=phys_w / scale,
                logical_height=phys_h / scale,
                backing_scale=scale,
                physical_width=raw_w,
                physical_height=raw_h,
                transform=transform,
                refresh_rate=refresh_val,
            )
        )
    return displays


def hyprland_monitors(*, socket_path: Path | None = None) -> list[LogicalDisplay]:
    """Query live Hyprland monitors over IPC and return their logical geometry."""
    return parse_hyprland_monitors(hyprland_ipc_query("j/monitors", socket_path=socket_path))


# ---- X11 Display Geometry Fallback --------------------------------------------------------------


def x11_display_geometry() -> list[LogicalDisplay]:
    """Read active X11 display bounds via libX11 (and RandR monitors when available)."""
    display_name = os.environ.get("DISPLAY", "")
    if not re.fullmatch(r"(?:unix)?:\d+(?:\.\d+)?", display_name):
        raise LinuxPointerUnavailable("no local X11 DISPLAY available for display geometry")
    try:
        x11 = ctypes.CDLL("libX11.so.6")
    except OSError as exc:
        raise LinuxPointerUnavailable("libX11.so.6 is unavailable") from exc
    pointer, integer = ctypes.c_void_p, ctypes.c_int
    x11.XOpenDisplay.argtypes, x11.XOpenDisplay.restype = [ctypes.c_char_p], pointer
    x11.XCloseDisplay.argtypes = [pointer]
    x11.XDefaultScreen.argtypes, x11.XDefaultScreen.restype = [pointer], integer
    x11.XDisplayWidth.argtypes, x11.XDisplayWidth.restype = [pointer, integer], integer
    x11.XDisplayHeight.argtypes, x11.XDisplayHeight.restype = [pointer, integer], integer
    x11.XRootWindow.argtypes, x11.XRootWindow.restype = [pointer, integer], ctypes.c_ulong
    with _X_LOCK:
        dpy = x11.XOpenDisplay(None)
        if not dpy:
            raise LinuxPointerUnavailable("could not open X11 display")
        try:
            screen = x11.XDefaultScreen(dpy)
            root = x11.XRootWindow(dpy, screen)
            monitors = _try_xrandr_monitors(dpy, root)
            if monitors:
                return monitors
            w = int(x11.XDisplayWidth(dpy, screen))
            h = int(x11.XDisplayHeight(dpy, screen))
            if w <= 0 or h <= 0:
                raise LinuxPointerUnavailable("X11 display reported non-positive dimensions")
            return [
                LogicalDisplay(
                    id=0,
                    name=f"x11-screen-{screen}",
                    x=0.0,
                    y=0.0,
                    logical_width=float(w),
                    logical_height=float(h),
                    backing_scale=1.0,
                    physical_width=w,
                    physical_height=h,
                )
            ]
        finally:
            x11.XCloseDisplay(dpy)


class _XRRMonitorInfo(ctypes.Structure):
    _fields_ = [
        ("name", ctypes.c_ulong),
        ("primary", ctypes.c_int),
        ("automatic", ctypes.c_int),
        ("noutput", ctypes.c_int),
        ("x", ctypes.c_int),
        ("y", ctypes.c_int),
        ("width", ctypes.c_int),
        ("height", ctypes.c_int),
        ("mwidth", ctypes.c_int),
        ("mheight", ctypes.c_int),
        ("outputs", ctypes.c_void_p),
    ]


def _try_xrandr_monitors(dpy: ctypes.c_void_p, root: int) -> list[LogicalDisplay]:
    try:
        xrandr = ctypes.CDLL("libXrandr.so.2")
    except OSError:
        return []
    xrandr.XRRGetMonitors.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.POINTER(ctypes.c_int)]
    xrandr.XRRGetMonitors.restype = ctypes.POINTER(_XRRMonitorInfo)
    xrandr.XRRFreeMonitors.argtypes = [ctypes.POINTER(_XRRMonitorInfo)]
    count = ctypes.c_int(0)
    raw = xrandr.XRRGetMonitors(dpy, root, 1, ctypes.byref(count))
    if not raw or count.value <= 0:
        return []
    try:
        out: list[LogicalDisplay] = []
        for idx in range(count.value):
            m = raw[idx]
            if m.width <= 0 or m.height <= 0:
                continue
            out.append(
                LogicalDisplay(
                    id=idx,
                    name=f"xrandr-{idx}",
                    x=float(m.x),
                    y=float(m.y),
                    logical_width=float(m.width),
                    logical_height=float(m.height),
                    backing_scale=1.0,
                    physical_width=int(m.width),
                    physical_height=int(m.height),
                )
            )
        return out
    finally:
        xrandr.XRRFreeMonitors(raw)


# ---- Coordinate Space Conversions ---------------------------------------------------------------


def desktop_extent(displays: list[LogicalDisplay]) -> DesktopExtent:
    """Compute the union bounding box of active logical displays."""
    if not displays:
        raise ValueError("at least one active display is required to compute desktop extent")
    min_x = min(d.x for d in displays)
    min_y = min(d.y for d in displays)
    max_x = max(d.x + d.logical_width for d in displays)
    max_y = max(d.y + d.logical_height for d in displays)
    width, height = max_x - min_x, max_y - min_y
    if not (math.isfinite(width) and math.isfinite(height) and width > 0 and height > 0):
        raise ValueError(f"degenerate desktop extent: {width}x{height}")
    return DesktopExtent(min_x=min_x, min_y=min_y, width=width, height=height)


def logical_to_virtual_pointer(
    x: float,
    y: float,
    extent: DesktopExtent,
    *,
    precision: int = _VIRTUAL_POINTER_PRECISION,
) -> tuple[int, int, int, int]:
    """Map global compositor logical ``(x, y)`` to ``zwlr_virtual_pointer_v1.motion_absolute`` u32 args.

    Returns ``(vx, vy, x_extent, y_extent)`` where ``vx / x_extent`` and ``vy / y_extent`` map linearly
    across ``[extent.min_x, extent.max_x]`` and ``[extent.min_y, extent.max_y]``. Raises ``ValueError``
    when ``(x, y)`` is outside ``extent`` or non-finite.
    """
    if not (math.isfinite(x) and math.isfinite(y)):
        raise ValueError(f"logical point must be finite, got ({x!r}, {y!r})")
    if precision <= 0:
        raise ValueError(f"precision must be positive, got {precision!r}")
    if not (extent.min_x <= x <= extent.max_x and extent.min_y <= y <= extent.max_y):
        raise ValueError(
            f"logical point ({x:g}, {y:g}) outside desktop extent "
            f"[{extent.min_x:g}, {extent.max_x:g}] x [{extent.min_y:g}, {extent.max_y:g}]"
        )
    x_extent = max(1, round(extent.width * precision))
    y_extent = max(1, round(extent.height * precision))
    vx = min(x_extent, max(0, round((x - extent.min_x) * precision)))
    vy = min(y_extent, max(0, round((y - extent.min_y) * precision)))
    return (vx, vy, x_extent, y_extent)


def display_for_point(point: tuple[float, float], displays: list[LogicalDisplay]) -> LogicalDisplay | None:
    """Return the logical display containing ``point``, or None if off-display."""
    x, y = point
    for display in displays:
        if display.contains(x, y):
            return display
    return None


def logical_to_monitor_buffer_px(
    point: tuple[float, float], displays: list[LogicalDisplay]
) -> tuple[LogicalDisplay, float, float] | None:
    """Convert a global logical point into its containing monitor's PipeWire scaled buffer pixel offset."""
    display = display_for_point(point, displays)
    if display is None:
        return None
    buf_x = (point[0] - display.x) * display.backing_scale
    buf_y = (point[1] - display.y) * display.backing_scale
    return (display, buf_x, buf_y)


# ---- Public Seam Functions ----------------------------------------------------------------------


def linux_logical_displays() -> list[LogicalDisplay]:
    """Read active Linux logical displays (Hyprland IPC first, then X11 fallback)."""
    if hyprland_socket_path() is not None:
        displays = hyprland_monitors()
        if displays:
            return displays
    if os.environ.get("DISPLAY"):
        return x11_display_geometry()
    raise LinuxPointerUnavailable("no Hyprland IPC socket or X11 DISPLAY available for display geometry")


def linux_display_geometry() -> list[dict[str, Any]]:
    """Return active Linux displays in the ``pointer_trace.display_geometry()`` schema."""
    return [d.to_trace_dict() for d in linux_logical_displays()]


def linux_app_at(point: tuple[float, float]) -> str:
    """Return the application covering logical ``point`` on Linux, or raise LookupError."""
    from jevdual.linux_guards import hyprland_app_at, x11_app_at

    if hyprland_socket_path() is not None:
        return hyprland_app_at(point)
    if os.environ.get("DISPLAY"):
        return x11_app_at(point)
    raise LookupError(f"no Hyprland IPC or X11 display available for hit test at {point[0]:g},{point[1]:g}")


def linux_window_bounds(pid: int, window_id: int) -> tuple[float, float, float, float]:
    """Return logical ``(x, y, w, h)`` for a verified Linux window owned by ``pid``."""
    from jevdual.linux_guards import hyprland_window_bounds

    if hyprland_socket_path() is not None:
        return hyprland_window_bounds(pid, window_id)
    if os.environ.get("DISPLAY"):
        from jevdual import linux_x11

        report = linux_x11.query(pid, window_id)
        x, y, w, h = report["client"]
        return (float(x), float(y), float(w), float(h))
    raise LookupError(f"no Hyprland IPC or X11 display available for window {window_id}")


def create_linux_poster() -> Any:
    """Create the appropriate Linux real-pointer poster for the active session.

    Selection order:
    1. Wayland wlroots / Hyprland: ``WlrVirtualPointerPoster`` (``zwlr_virtual_pointer_manager_v1``),
       falling back to ``HyprctlFallbackPoster`` *only* when the Wayland global is absent on Hyprland.
    2. GNOME / KDE Wayland: ``PortalRemoteDesktopPoster`` (``ConnectToEIS`` + ``libei``, with D-Bus
       ``NotifyPointer*`` fallback).
    3. X11 fallback: ``XTestPoster`` (``XTestFakeMotionEvent`` / ``XTestFakeButtonEvent``).
    """
    from jevdual.linux_portal_pointer import PortalRemoteDesktopPoster, portal_remote_desktop_available
    from jevdual.linux_wayland_pointer import (
        HyprctlFallbackPoster,
        WlrVirtualPointerPoster,
        WlrVirtualPointerUnavailable,
        wayland_socket_path,
    )

    if wayland_socket_path() is not None:
        try:
            return WlrVirtualPointerPoster()
        except WlrVirtualPointerUnavailable:
            if hyprland_socket_path() is not None:
                return HyprctlFallbackPoster()
            if portal_remote_desktop_available():
                displays: list[LogicalDisplay] | None = None
                try:
                    displays = linux_logical_displays()
                except (OSError, ValueError, LinuxPointerUnavailable):
                    displays = None
                if displays:
                    return PortalRemoteDesktopPoster(displays=displays)
                return PortalRemoteDesktopPoster()
            if not os.environ.get("DISPLAY"):
                raise
    if hyprland_socket_path() is not None:
        return HyprctlFallbackPoster()
    if os.environ.get("DISPLAY"):
        from jevdual.linux_x11_pointer import XTestPoster

        return XTestPoster()
    raise LinuxPointerUnavailable("no supported Linux real-pointer backend available for this session")
