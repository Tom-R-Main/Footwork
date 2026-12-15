"""Real Linux filmed window geometry and scene verification without macOS accessibility APIs.

Resolves fresh scene-window and browser web-area bounds on Linux using Hyprland IPC,
isolated X11 queries, and bounded AT-SPI inspection. Fails closed with typed refusal
codes whenever window or browser web-area geometry is unknown, ambiguous, inactive,
unstable, stale across workspace/monitor/layout changes, unfocused, occluded, or
unproved at the target owner and hit point.
"""

from __future__ import annotations

import json
import math
import os
import time
from collections.abc import Callable, Sequence
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jevdual import linux_atspi_pipeline, linux_ax, linux_guards, linux_pointer, linux_x11
from jevdual.ax import AXError, Frame
from jevdual.coordination import checkpoint

Rect = tuple[float, float, float, float]
Point = tuple[float, float]

SCENE_TOLERANCE_PT = 0.5
CONTAINMENT_TOLERANCE_PT = 2.0
DEFAULT_STABILITY_WAIT_S = 1.0
DEFAULT_STABILITY_POLL_S = 0.05

_WEB_AREA_ROLES = frozenset({"document web", "web area"})
# AT-SPI 2.52 StateType bits (verified on Ubuntu 24.04 at-spi2-core 2.52):
# SHOWING=25, TRANSIENT=28, VISIBLE=30 (DEFUNCT=6, STALE=27 checked by linux_ax._state)
_STATE_SHOWING = 1 << 25
_STATE_TRANSIENT = 1 << 28
_STATE_VISIBLE = 1 << 30
_LOCK_OVERLAY_TOKENS = ("hyprlock", "swaylock", "gtklock", "lock")
_DOCUMENT_IFACE = "org.a11y.atspi.Document"
_UNSUPPORTED_DOCUMENT_ERRORS = (
    "org.freedesktop.DBus.Error.UnknownInterface",
    "org.freedesktop.DBus.Error.UnknownMethod",
    "org.freedesktop.DBus.Error.UnknownProperty",
    "org.freedesktop.DBus.Error.NotSupported",
)
# Selects the default isolated X11 browser walk: "serial" (default) or "pipelined".
ATSPI_TRANSPORT_ENV = "FOOTWORK_ATSPI_TRANSPORT"
# The take-scoped scene session entered by ``linux_scene_session``; None outside one.
_SCENE_SESSION: ContextVar[Any] = ContextVar("footwork_linux_scene_session", default=None)


def _active_scene_session() -> Any:
    """The scene session entered on this thread and still open, or None."""
    session = _SCENE_SESSION.get()
    if session is None or not session.usable():
        return None
    return session


class LinuxFilmedRefusal(ValueError):
    """Typed refusal raised when Linux filmed geometry or scene invariants fail."""

    def __init__(self, code: str, reason: str) -> None:
        self.code = code
        self.reason = reason
        super().__init__(f"{code}: {reason}")


@dataclass(frozen=True)
class HyprlandSceneSnapshot:
    """Fresh Hyprland IPC snapshot across clients, monitors, active window, and overlays."""

    clients: tuple[linux_guards.HyprClient, ...]
    active_workspaces: dict[int, int]
    displays: tuple[linux_pointer.LogicalDisplay, ...]
    active_address: str | None = None
    active_pid: int | None = None
    overlays: tuple[linux_guards.HyprLayerSurface, ...] = ()


@dataclass(frozen=True)
class LinuxFilmedGeometry:
    """Verified fresh Linux window and content geometry for a filmed take."""

    window: Rect
    content: Rect
    basis: str
    process_start: str
    display_bounds: tuple[Rect, ...] = ()
    web_basis: str | None = None
    window_address: str | None = None
    workspace_id: int | None = None
    monitor_id: int | None = None
    display_layout: tuple[tuple[Any, ...], ...] = ()
    x11_desktop: int | None = None
    app_class: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "window": list(self.window),
            "content": list(self.content),
            "basis": self.basis,
            "process_start": self.process_start,
            "display_bounds": [list(r) for r in self.display_bounds],
            "web_basis": self.web_basis,
            "window_address": self.window_address,
            "workspace_id": self.workspace_id,
            "monitor_id": self.monitor_id,
            "display_layout": [list(item) for item in self.display_layout],
            "x11_desktop": self.x11_desktop,
            "app_class": self.app_class,
        }


@dataclass(frozen=True)
class _WindowReading:
    window: Rect
    client: Rect
    decorated: Rect | None
    basis: str
    process_start: str
    displays: tuple[linux_pointer.LogicalDisplay, ...]
    window_address: str | None = None
    workspace_id: int | None = None
    monitor_id: int | None = None
    display_layout: tuple[tuple[Any, ...], ...] = ()
    app_class: str = ""
    focus_history_id: int | None = None
    x11_desktop: int | None = None
    x11_current_desktop: int | None = None
    x11_active_window_id: int | None = None
    x11_is_active: bool | None = None
    hypr_snapshot: HyprlandSceneSnapshot | None = None


def _valid_rect(rect: Rect) -> bool:
    x, y, w, h = rect
    return all(math.isfinite(v) for v in (x, y, w, h)) and w > 0.0 and h > 0.0


def _rects_close(a: Rect, b: Rect, *, tol: float = SCENE_TOLERANCE_PT) -> bool:
    return all(abs(x - y) <= tol for x, y in zip(a, b, strict=True))


def _rect_contains(outer: Rect, inner: Rect, *, tol: float = CONTAINMENT_TOLERANCE_PT) -> bool:
    ox, oy, ow, oh = outer
    ix, iy, iw, ih = inner
    return (
        ix >= ox - tol
        and iy >= oy - tol
        and ix + iw <= ox + ow + tol
        and iy + ih <= oy + oh + tol
    )


def _point_in_rect(point: Point, rect: Rect, *, tol: float = 0.0) -> bool:
    px, py = point
    rx, ry, rw, rh = rect
    return rx - tol <= px <= rx + rw + tol and ry - tol <= py <= ry + rh + tol


def _overlaps(a: Rect, b: Rect) -> bool:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return min(ax + aw, bx + bw) > max(ax, bx) and min(ay + ah, by + bh) > max(ay, by)


def _frame_to_rect(frame: Frame) -> Rect:
    return (float(frame.x), float(frame.y), float(frame.w), float(frame.h))


def _display_layout_signature(
    displays: Sequence[linux_pointer.LogicalDisplay],
) -> tuple[tuple[Any, ...], ...]:
    return tuple(
        sorted(
            (
                d.id,
                d.name,
                round(d.x, 3),
                round(d.y, 3),
                round(d.logical_width, 3),
                round(d.logical_height, 3),
                round(d.backing_scale, 4),
                d.transform,
            )
            for d in displays
        )
    )


def _normalize_recorded_layout(raw: Any) -> tuple[tuple[Any, ...], ...]:
    if not isinstance(raw, (list, tuple)):
        return ()
    out: list[tuple[Any, ...]] = []
    for item in raw:
        if isinstance(item, (list, tuple)) and len(item) == 8:
            out.append(
                (
                    int(item[0]),
                    str(item[1]),
                    round(float(item[2]), 3),
                    round(float(item[3]), 3),
                    round(float(item[4]), 3),
                    round(float(item[5]), 3),
                    round(float(item[6]), 4),
                    int(item[7]),
                )
            )
    return tuple(sorted(out))


def _default_process_start(pid: int) -> str:
    try:
        return linux_ax._process_start(pid)
    except AXError as exc:
        raise LinuxFilmedRefusal("linux_window_identity_lost", str(exc)) from exc


def _unpack_hypr_snapshot(raw: Any) -> HyprlandSceneSnapshot:
    if isinstance(raw, HyprlandSceneSnapshot):
        return raw
    if isinstance(raw, tuple) and len(raw) == 3:
        clients, active_ws, displays = raw
        return HyprlandSceneSnapshot(
            clients=tuple(clients),
            active_workspaces=dict(active_ws),
            displays=tuple(displays),
        )
    if isinstance(raw, tuple) and len(raw) == 5:
        clients, active_ws, displays, active_addr, overlays = raw
        return HyprlandSceneSnapshot(
            clients=tuple(clients),
            active_workspaces=dict(active_ws),
            displays=tuple(displays),
            active_address=active_addr,
            overlays=tuple(overlays),
        )
    if isinstance(raw, tuple) and len(raw) == 6:
        clients, active_ws, displays, active_addr, active_pid, overlays = raw
        return HyprlandSceneSnapshot(
            clients=tuple(clients),
            active_workspaces=dict(active_ws),
            displays=tuple(displays),
            active_address=active_addr,
            active_pid=active_pid,
            overlays=tuple(overlays),
        )
    raise LinuxFilmedRefusal("linux_geometry_unavailable", "malformed Hyprland snapshot")


def _read_hyprland_snapshot(socket_path: Path) -> HyprlandSceneSnapshot:
    try:
        clients = tuple(
            linux_guards.parse_hyprland_clients(
                linux_pointer.hyprland_ipc_query("j/clients", socket_path=socket_path)
            )
        )
        monitors_raw = linux_pointer.hyprland_ipc_query("j/monitors", socket_path=socket_path)
        active_ws = linux_guards.active_workspace_ids_by_monitor(monitors_raw)
        displays = tuple(linux_pointer.parse_hyprland_monitors(monitors_raw))
    except (OSError, ValueError, TypeError, linux_pointer.LinuxPointerUnavailable) as exc:
        raise LinuxFilmedRefusal(
            "linux_geometry_unavailable", f"Hyprland IPC geometry query failed: {exc}"
        ) from exc

    active_address: str | None = None
    active_pid: int | None = None
    try:
        aw_data = json.loads(linux_pointer.hyprland_ipc_query("j/activewindow", socket_path=socket_path))
        if isinstance(aw_data, dict):
            raw_addr = aw_data.get("address")
            active_address = str(raw_addr).strip() if raw_addr else ""
            raw_pid = aw_data.get("pid")
            if isinstance(raw_pid, int) and not isinstance(raw_pid, bool) and raw_pid > 0:
                active_pid = raw_pid
    except (OSError, ValueError, TypeError, linux_pointer.LinuxPointerUnavailable):
        active_address = None
        active_pid = None

    overlays: tuple[linux_guards.HyprLayerSurface, ...] = ()
    try:
        overlays = tuple(
            linux_guards.parse_hyprland_overlay_layers(
                linux_pointer.hyprland_ipc_query("j/layers", socket_path=socket_path)
            )
        )
    except (OSError, ValueError, TypeError, linux_pointer.LinuxPointerUnavailable):
        overlays = ()

    return HyprlandSceneSnapshot(
        clients=clients,
        active_workspaces=active_ws,
        displays=displays,
        active_address=active_address,
        active_pid=active_pid,
        overlays=overlays,
    )


def _check_hyprland_client_visible(
    client: linux_guards.HyprClient,
    active_ws: dict[int, int],
) -> None:
    if not client.mapped or client.hidden:
        raise LinuxFilmedRefusal(
            "linux_window_missing",
            f"Hyprland window {client.address or client.numeric_window_id()} is not mapped and visible",
        )
    if (
        active_ws
        and client.workspace_id is not None
        and (client.monitor not in active_ws or active_ws[client.monitor] != client.workspace_id)
    ):
        raise LinuxFilmedRefusal(
            "linux_window_inactive_workspace",
            f"Hyprland window {client.address or client.numeric_window_id()} is on inactive "
            f"workspace {client.workspace_id} (monitor {client.monitor} active workspace "
            f"{active_ws.get(client.monitor)})",
        )


def _read_x11_window(
    pid: int,
    window_id: int,
    *,
    x11_window_fn: Callable[[int, int], linux_ax.WindowGeometry] | None = None,
    x11_displays_fn: Callable[[], list[linux_pointer.LogicalDisplay]] | None = None,
    x11_scene_fn: Callable[[int, int], dict[str, Any]] | None = None,
) -> tuple[linux_ax.WindowGeometry, tuple[linux_pointer.LogicalDisplay, ...], dict[str, Any] | None]:
    if x11_window_fn is None:
        status = linux_guards.x11_display_socket_status()
        if not status.get("reachable"):
            raise LinuxFilmedRefusal(
                "linux_geometry_unavailable",
                status.get("hint") or "no reachable local X11 display for filmed window geometry",
            )
        query_fn = linux_ax._x11_window
    else:
        query_fn = x11_window_fn
    try:
        geo = query_fn(pid, window_id)
    except AXError as exc:
        code_map = {
            "lost_identity": "linux_window_identity_lost",
            "window_missing": "linux_window_missing",
            "x11_timeout": "linux_geometry_unavailable",
            "x11_unavailable": "linux_geometry_unavailable",
            "geometry_unavailable": "linux_geometry_unavailable",
        }
        raise LinuxFilmedRefusal(code_map.get(exc.reason, "linux_geometry_unavailable"), str(exc)) from exc

    scene_state: dict[str, Any] | None = None
    if x11_scene_fn is not None or x11_window_fn is None:
        state_fn = x11_scene_fn if x11_scene_fn is not None else linux_x11.query_scene_state
        try:
            scene_state = state_fn(pid, window_id)
        except linux_x11.ProbeError as exc:
            code_map = {
                "lost_identity": "linux_window_identity_lost",
                "window_missing": "linux_window_missing",
                "x11_unavailable": "linux_geometry_unavailable",
            }
            raise LinuxFilmedRefusal(code_map.get(exc.reason, "linux_geometry_unavailable"), str(exc)) from exc
        if x11_window_fn is None and not isinstance(scene_state, dict):
            raise LinuxFilmedRefusal("linux_geometry_unavailable", "X11 scene state is unavailable")
        if scene_state is not None:
            if not scene_state.get("viewable", False):
                raise LinuxFilmedRefusal(
                    "linux_window_missing",
                    f"X11 window {window_id} for pid {pid} is not viewable/mapped",
                )
            if scene_state.get("on_active_desktop") is False:
                raise LinuxFilmedRefusal(
                    "linux_window_inactive_workspace",
                    f"X11 window {window_id} is on desktop {scene_state.get('window_desktop')}, "
                    f"not active desktop {scene_state.get('current_desktop')}",
                )

    # A synthetic window reader can supply its own layout or run without a display.
    # Never fill in a missing synthetic probe from the host desktop.
    if x11_window_fn is not None and x11_displays_fn is None:
        return geo, (), scene_state
    disp_fn = x11_displays_fn if x11_displays_fn is not None else linux_pointer.x11_display_geometry
    try:
        displays = tuple(disp_fn())
        valid = all(
            isinstance(d, linux_pointer.LogicalDisplay)
            and _valid_rect(d.bounds)
            and math.isfinite(d.backing_scale)
            and d.backing_scale > 0
            for d in displays
        )
    except (OSError, TypeError, ValueError, OverflowError, linux_pointer.LinuxPointerUnavailable) as exc:
        raise LinuxFilmedRefusal("linux_geometry_unavailable", "X11 display geometry query failed") from exc
    if not valid or (not displays and x11_window_fn is None):
        raise LinuxFilmedRefusal("linux_geometry_unavailable", "X11 display geometry is missing or invalid")
    return geo, displays, scene_state


def _read_window_once(
    pid: int,
    window_id: int,
    *,
    window_address: str | None = None,
    hypr_socket: Path | None = None,
    hypr_snapshot_fn: Callable[[Path], Any] | None = None,
    x11_window_fn: Callable[[int, int], linux_ax.WindowGeometry] | None = None,
    x11_displays_fn: Callable[[], list[linux_pointer.LogicalDisplay]] | None = None,
    x11_scene_fn: Callable[[int, int], dict[str, Any]] | None = None,
    process_start_fn: Callable[[int], str] | None = None,
) -> _WindowReading:
    checkpoint()
    if type(pid) is not int or pid <= 0:
        raise LinuxFilmedRefusal("linux_window_missing", f"invalid Linux pid {pid!r}")
    if window_address is None and (type(window_id) is not int or not 0 < window_id < 2**32):
        raise LinuxFilmedRefusal("linux_window_missing", f"invalid Linux window_id {window_id!r}")

    proc_fn = process_start_fn if process_start_fn is not None else _default_process_start
    proc_start = proc_fn(pid)

    sock = hypr_socket if hypr_socket is not None else linux_pointer.hyprland_socket_path()
    if sock is not None:
        snap_fn = hypr_snapshot_fn if hypr_snapshot_fn is not None else _read_hyprland_snapshot
        snap = _unpack_hypr_snapshot(snap_fn(sock))
        clients = snap.clients
        active_ws = snap.active_workspaces
        displays = snap.displays
        layout = _display_layout_signature(displays)

        if window_address is not None:
            want_addr = window_address.strip().casefold()
            matches = [c for c in clients if c.pid == pid and c.address.strip().casefold() == want_addr]
            if not matches:
                raise LinuxFilmedRefusal(
                    "linux_window_missing",
                    f"Hyprland window address {window_address!r} for pid {pid} not found",
                )
            if len(matches) > 1:
                raise LinuxFilmedRefusal(
                    "linux_window_ambiguous",
                    f"multiple Hyprland windows match address {window_address!r} for pid {pid}",
                )
            chosen = matches[0]
            _check_hyprland_client_visible(chosen, active_ws)
            bounds = chosen.bounds
            if not _valid_rect(bounds):
                raise LinuxFilmedRefusal("linux_window_geometry_invalid", f"invalid bounds {bounds!r}")
            if displays and not any(_overlaps(bounds, d.bounds) for d in displays):
                raise LinuxFilmedRefusal(
                    "linux_window_geometry_invalid",
                    f"Hyprland window {chosen.address} bounds {bounds} do not overlap any active display",
                )
            return _WindowReading(
                window=bounds,
                client=bounds,
                decorated=None,
                basis="hyprland_ipc",
                process_start=proc_start,
                displays=displays,
                window_address=chosen.address,
                workspace_id=chosen.workspace_id,
                monitor_id=chosen.monitor,
                display_layout=layout,
                app_class=chosen.app_class,
                focus_history_id=chosen.focus_history_id,
                hypr_snapshot=snap,
            )

        # Match by numeric Hyprland window id first (stableId / folded address).
        num_matches = [c for c in clients if c.pid == pid and c.numeric_window_id() == window_id]
        if len(num_matches) > 1:
            raise LinuxFilmedRefusal(
                "linux_window_ambiguous",
                f"multiple Hyprland windows match numeric id {window_id} for pid {pid}",
            )
        if len(num_matches) == 1:
            chosen = num_matches[0]
            _check_hyprland_client_visible(chosen, active_ws)
            bounds = chosen.bounds
            if not _valid_rect(bounds):
                raise LinuxFilmedRefusal("linux_window_geometry_invalid", f"invalid bounds {bounds!r}")
            if displays and not any(_overlaps(bounds, d.bounds) for d in displays):
                raise LinuxFilmedRefusal(
                    "linux_window_geometry_invalid",
                    f"Hyprland window {chosen.address} bounds {bounds} do not overlap any active display",
                )
            return _WindowReading(
                window=bounds,
                client=bounds,
                decorated=None,
                basis="hyprland_ipc",
                process_start=proc_start,
                displays=displays,
                window_address=chosen.address,
                workspace_id=chosen.workspace_id,
                monitor_id=chosen.monitor,
                display_layout=layout,
                app_class=chosen.app_class,
                focus_history_id=chosen.focus_history_id,
                hypr_snapshot=snap,
            )

        # Under Hyprland, an XWayland XID MUST cross-check against a visible Hyprland client.
        # Never fall through silently to unverified x11_isolated geometry when Hyprland is active.
        if x11_window_fn is not None or os.environ.get("DISPLAY"):
            x11_geo, x11_displays, x11_scene = _read_x11_window(
                pid,
                window_id,
                x11_window_fn=x11_window_fn,
                x11_displays_fn=x11_displays_fn,
                x11_scene_fn=x11_scene_fn,
            )
            client_rect = _frame_to_rect(x11_geo.client)
            dec_rect = _frame_to_rect(x11_geo.decorated) if x11_geo.decorated is not None else None
            win_rect = dec_rect if dec_rect is not None else client_rect
            if not _valid_rect(win_rect) or not _valid_rect(client_rect):
                raise LinuxFilmedRefusal("linux_window_geometry_invalid", f"invalid X11 bounds {win_rect!r}")
            xway_for_pid = [c for c in clients if c.pid == pid and c.xwayland is not False]
            geom_hits = [
                c
                for c in xway_for_pid
                if _rects_close(c.bounds, client_rect, tol=2.0)
                or (dec_rect is not None and _rects_close(c.bounds, dec_rect, tol=2.0))
            ]
            if len(geom_hits) > 1:
                raise LinuxFilmedRefusal(
                    "linux_window_ambiguous",
                    f"multiple Hyprland XWayland windows match X11 bounds {win_rect} for pid {pid}",
                )
            if len(geom_hits) != 1:
                raise LinuxFilmedRefusal(
                    "linux_window_missing",
                    f"X11 window {window_id} for pid {pid} does not match any visible Hyprland XWayland window",
                )
            hit = geom_hits[0]
            _check_hyprland_client_visible(hit, active_ws)
            chosen_bounds = hit.bounds
            use_displays = displays or x11_displays
            if use_displays and not any(_overlaps(chosen_bounds, d.bounds) for d in use_displays):
                raise LinuxFilmedRefusal(
                    "linux_window_geometry_invalid",
                    f"window bounds {chosen_bounds} do not overlap any active display",
                )
            return _WindowReading(
                window=chosen_bounds,
                client=client_rect,
                decorated=dec_rect,
                basis="hyprland_xwayland_verified",
                process_start=proc_start,
                displays=use_displays,
                window_address=hit.address,
                workspace_id=hit.workspace_id,
                monitor_id=hit.monitor,
                display_layout=_display_layout_signature(use_displays),
                app_class=hit.app_class or (str(x11_scene.get("app_class") or "") if x11_scene else ""),
                focus_history_id=hit.focus_history_id,
                x11_desktop=x11_scene.get("window_desktop") if x11_scene else None,
                x11_current_desktop=x11_scene.get("current_desktop") if x11_scene else None,
                x11_active_window_id=x11_scene.get("active_window_id") if x11_scene else None,
                x11_is_active=x11_scene.get("is_active") if x11_scene else None,
                hypr_snapshot=snap,
            )

        raise LinuxFilmedRefusal(
            "linux_window_missing",
            f"no mapped Hyprland window matches window_id={window_id} for pid {pid}",
        )

    if window_address is not None:
        raise LinuxFilmedRefusal(
            "linux_geometry_unavailable",
            "Hyprland IPC socket unavailable for compositor address lookup",
        )

    if x11_window_fn is not None or os.environ.get("DISPLAY"):
        x11_geo, x11_displays, x11_scene = _read_x11_window(
            pid,
            window_id,
            x11_window_fn=x11_window_fn,
            x11_displays_fn=x11_displays_fn,
            x11_scene_fn=x11_scene_fn,
        )
        client_rect = _frame_to_rect(x11_geo.client)
        dec_rect = _frame_to_rect(x11_geo.decorated) if x11_geo.decorated is not None else None
        win_rect = dec_rect if dec_rect is not None else client_rect
        if not _valid_rect(win_rect) or not _valid_rect(client_rect):
            raise LinuxFilmedRefusal("linux_window_geometry_invalid", f"invalid X11 bounds {win_rect!r}")
        if x11_displays and not any(_overlaps(win_rect, d.bounds) for d in x11_displays):
            raise LinuxFilmedRefusal(
                "linux_window_geometry_invalid",
                f"X11 window bounds {win_rect} do not overlap any active display",
            )
        return _WindowReading(
            window=win_rect,
            client=client_rect,
            decorated=dec_rect,
            basis="x11_isolated",
            process_start=proc_start,
            displays=x11_displays,
            display_layout=_display_layout_signature(x11_displays),
            app_class=str(x11_scene.get("app_class") or "") if x11_scene else "",
            x11_desktop=x11_scene.get("window_desktop") if x11_scene else None,
            x11_current_desktop=x11_scene.get("current_desktop") if x11_scene else None,
            x11_active_window_id=x11_scene.get("active_window_id") if x11_scene else None,
            x11_is_active=x11_scene.get("is_active") if x11_scene else None,
        )

    raise LinuxFilmedRefusal(
        "linux_geometry_unavailable",
        "no Hyprland IPC socket or reachable X11 DISPLAY available for Linux filmed geometry",
    )


def _read_web_area_doc_url(bus: Any, ref: tuple[str, str]) -> str | None:
    """Best-effort AT-SPI ``Document.GetAttributeValue('DocURL')`` read; returns None if unsupported."""
    try:
        reply = bus.call(ref, _DOCUMENT_IFACE, "GetAttributeValue", "s", ("DocURL",))
    except AXError as exc:
        # The optional method may be absent. _Bus wraps D-Bus errors, including
        # transport failures, so distinguish by error name without reading page text.
        if exc.reason in {"invalid_reply", "unsupported"} or (
            exc.reason == "accessibility_reply_unavailable"
            and getattr(exc.__cause__, "name", None) in _UNSUPPORTED_DOCUMENT_ERRORS
        ):
            return None
        raise LinuxFilmedRefusal("linux_url_unavailable", "AT-SPI DocURL probe failed") from exc
    if not reply or reply == (None,):
        return None
    if not isinstance(reply, (tuple, list)) or len(reply) != 1 or not isinstance(reply[0], str):
        raise LinuxFilmedRefusal("linux_url_unavailable", "AT-SPI DocURL reply is malformed")
    return reply[0].strip() or None


class _ViewportBus(linux_ax._Bus):
    """Bracket exact D-Bus unique names within one AT-SPI browser walk.

    A unique name is never reassigned during the lifetime of its bus.
    Well-known aliases, paths and requests without a PID must be resolved
    independently. Every node is still visited on the live connection.
    """

    def __enter__(self):
        self._owners: dict[str, int] = {}
        return super().__enter__()

    def __exit__(self, *args: object) -> None:
        try:
            super().__exit__(*args)
        finally:
            self._owners = {}

    def unique(self, ref: Any, pid: int | None = None) -> tuple[str, str]:
        name, path = self._reference(ref)
        if pid is not None and self._owners.get(name) == pid:
            return name, path
        owner, path = super().unique((name, path), pid)
        if pid is not None and name.startswith(":"):
            if name != owner:
                raise AXError("lost_identity", "the accessibility connection changed")
            self._owners[name] = pid
        return owner, path

    def confirm_owners(self) -> None:
        checkpoint()
        if self.call(linux_ax._DBUS, "org.freedesktop.DBus", "GetId") != (self.identity,):
            raise AXError("lost_identity", "the accessibility bus changed during observation")
        for name, pid in self._owners.items():
            checkpoint()
            owner, _ = super().unique((name, "/"), pid)
            if owner != name:
                raise AXError("lost_identity", "the accessibility connection changed")


class _PipelinedViewportBus(_ViewportBus):
    """The owner-bracketed walk with each tree level's requests pipelined.

    Requests are sent in a bounded window on the observation's own connection
    and every reply is matched by serial and checked by the unchanged linux_ax
    validators. Owner resolution, the document read and the final bracket stay
    synchronous. Any failure poisons the connection for the rest of the walk.
    """

    transport = "pipelined"
    window = linux_atspi_pipeline.DEFAULT_WINDOW

    def __enter__(self):
        self.pipeline_stats = linux_atspi_pipeline.PipelineStats()
        self._broken = False
        return super().__enter__()

    def call(self, ref: tuple[str, str], interface: str, method: str,
             signature: str = "", body: tuple = ()) -> tuple:
        if getattr(self, "_broken", False):
            raise AXError("accessibility_reply_unavailable", "the pipelined connection failed")
        return super().call(ref, interface, method, signature, body)

    def _call_many(self, connection: Any, requests: list[linux_atspi_pipeline.Request]) -> list[tuple]:
        return linux_atspi_pipeline.call_many(
            connection, requests, deadline=self.deadline, timeout=linux_ax._TIMEOUT,
            window=self.window, poll=lambda: checkpoint(), stats=self.pipeline_stats,
        )

    def call_many(self, requests: list[linux_atspi_pipeline.Request]) -> list[tuple]:
        if self._broken or self.connection is None:
            raise AXError("accessibility_reply_unavailable", "the pipelined connection is unavailable")
        try:
            replies = self._call_many(self.connection, requests)
        except BaseException:
            self._broken = True
            raise
        if not isinstance(replies, list) or len(replies) != len(requests):
            self._broken = True
            raise AXError("observation_incomplete", "the pipelined replies are incomplete")
        return replies


def _default_x11_bus() -> type[_ViewportBus]:
    """Read the transport choice for this observation; an unknown value refuses."""
    mode = os.environ.get(ATSPI_TRANSPORT_ENV, "").strip() or "serial"
    if mode == "serial":
        return _ViewportBus
    if mode == "pipelined":
        return _PipelinedViewportBus
    raise LinuxFilmedRefusal(
        "linux_web_area_unavailable",
        f"{ATSPI_TRANSPORT_ENV} must be 'serial' or 'pipelined'",
    )


class _Replies:
    """Present replies already received for one node to the unchanged linux_ax validators."""

    prop = linux_ax._Bus.prop
    children = linux_ax._Bus.children

    def __init__(self, **replies: tuple) -> None:
        self._replies = replies

    def call(self, ref: tuple[str, str], interface: str, method: str,
             signature: str = "", body: tuple = ()) -> tuple:
        if method not in self._replies:
            raise AXError("observation_incomplete", "an accessibility reply was not requested")
        return self._replies[method]


def _children_listed(count_reply: tuple) -> bool:
    """Whether linux_ax._Bus.children would go on to request GetChildren for this count."""
    try:
        count = linux_ax._Bus.prop(_Replies(Get=count_reply), ("", "/"), linux_ax._ACCESSIBLE, "ChildCount")
    except AXError:
        return False
    return type(count) is int and 0 < count <= linux_ax._MAX_NODES


def _walk_pipelined(
    bus: _PipelinedViewportBus, win_ref: tuple[str, str], pid: int, reading: _WindowReading
) -> list[tuple[tuple[str, str], Rect]]:
    """Visit the same nodes with the same probes as ``_walk_serial``, one tree level at a time."""
    request = linux_atspi_pipeline.Request
    acc = linux_ax._ACCESSIBLE
    frontier = [win_ref]
    seen = {win_ref}
    web_hits: list[tuple[tuple[str, str], Rect]] = []

    def refuse() -> LinuxFilmedRefusal:
        return LinuxFilmedRefusal(
            "linux_web_area_unavailable",
            "AT-SPI browser tree is cyclic or exceeded traversal bounds",
        )

    depth = 0
    while frontier:
        checkpoint()
        first = bus.call_many([
            request(ref, acc, method) for ref in frontier for method in ("GetState", "GetRoleName")
        ])
        shown: list[tuple[str, str]] = []
        branches: list[tuple[str, str]] = []
        for index, ref in enumerate(frontier):
            replies = _Replies(GetState=first[2 * index], GetRoleName=first[2 * index + 1])
            state = linux_ax._state(replies, ref)
            role = linux_ax._role(replies, ref)
            if role in _WEB_AREA_ROLES:
                if (state & (_STATE_SHOWING | _STATE_VISIBLE)) == (_STATE_SHOWING | _STATE_VISIBLE):
                    shown.append(ref)
            else:
                branches.append(ref)
        checkpoint()
        second = bus.call_many(
            [request(ref, linux_ax._COMPONENT, "GetExtents", "u", (0,)) for ref in shown]
            + [request(ref, linux_ax._PROPERTIES, "Get", "ss", (acc, "ChildCount")) for ref in branches]
        )
        for ref, reply in zip(shown, second[:len(shown)], strict=True):
            web_rect = _frame_to_rect(linux_ax._frame(_Replies(GetExtents=reply), ref))
            if not _valid_rect(web_rect) or not _rect_contains(reading.window, web_rect):
                raise LinuxFilmedRefusal(
                    "linux_web_area_unavailable",
                    f"AT-SPI web area {web_rect} is invalid or outside verified window {reading.window}",
                )
            web_hits.append((ref, web_rect))
        counts = second[len(shown):]
        listed: list[tuple[tuple[str, str], tuple]] = []
        for ref, count in zip(branches, counts, strict=True):
            if _children_listed(count):
                listed.append((ref, count))
            else:
                # A zero count yields no children; any other value refuses here as it would serially.
                _Replies(Get=count).children(ref)
        checkpoint()
        third = bus.call_many([request(ref, acc, "GetChildren") for ref, _ in listed])
        following: list[tuple[str, str]] = []
        for (ref, count), listing in zip(listed, third, strict=True):
            for child in _Replies(Get=count, GetChildren=listing).children(ref):
                child_ref = bus.unique(child, pid)
                if (child_ref in seen or depth + 1 > linux_ax._MAX_DEPTH
                        or len(seen) >= linux_ax._MAX_NODES):
                    raise refuse()
                seen.add(child_ref)
                following.append(child_ref)
        frontier = following
        depth += 1
    return web_hits


def _walk_serial(
    bus: Any, win_ref: tuple[str, str], pid: int, reading: _WindowReading
) -> list[tuple[tuple[str, str], Rect]]:
    stack: list[tuple[tuple[str, str], int]] = [(win_ref, 0)]
    seen: set[tuple[str, str]] = set()
    web_hits: list[tuple[tuple[str, str], Rect]] = []
    while stack:
        checkpoint()
        ref, depth = stack.pop()
        if ref in seen or depth > linux_ax._MAX_DEPTH or len(seen) >= linux_ax._MAX_NODES:
            raise LinuxFilmedRefusal(
                "linux_web_area_unavailable",
                "AT-SPI browser tree is cyclic or exceeded traversal bounds",
            )
        seen.add(ref)
        state = linux_ax._state(bus, ref)
        role = linux_ax._role(bus, ref)
        if role in _WEB_AREA_ROLES:
            if (state & (_STATE_SHOWING | _STATE_VISIBLE)) != (_STATE_SHOWING | _STATE_VISIBLE):
                continue
            web_rect = _frame_to_rect(linux_ax._frame(bus, ref))
            if not _valid_rect(web_rect) or not _rect_contains(reading.window, web_rect):
                raise LinuxFilmedRefusal(
                    "linux_web_area_unavailable",
                    f"AT-SPI web area {web_rect} is invalid or outside verified window {reading.window}",
                )
            web_hits.append((ref, web_rect))
            continue
        for child in bus.children(ref):
            stack.append((bus.unique(child, pid), depth + 1))
    return web_hits


def _read_web_area_atspi(
    pid: int,
    reading: _WindowReading,
    *,
    bus_factory: Callable[[], Any] | None = None,
    url: str | None = None,
) -> Rect:
    return _web_area_identity(pid, reading, bus_factory=bus_factory, url=url)[1]


@dataclass(frozen=True)
class _WebAreaObservation:
    """One validated walk: the matched top-level frame, the unique visible web area and its DocURL."""

    frame_ref: tuple[str, str]
    web_ref: tuple[str, str]
    web_rect: Rect
    bus_identity: str | None
    doc_url: str | None


def _web_area_identity(
    pid: int,
    reading: _WindowReading,
    *,
    bus_factory: Callable[[], Any] | None = None,
    url: str | None = None,
) -> tuple[tuple[str, str], Rect]:
    """Locate the unique visible AT-SPI web area contained in ``reading.window``."""
    found = _web_area_observation(pid, reading, bus_factory=bus_factory, url=url)
    return found.web_ref, found.web_rect


def _web_area_observation(
    pid: int,
    reading: _WindowReading,
    *,
    bus_factory: Callable[[], Any] | None = None,
    url: str | None = None,
) -> _WebAreaObservation:
    """The walk behind ``_web_area_identity``, also naming the frame it matched."""
    checkpoint()
    factory = bus_factory
    if factory is None:
        factory = _default_x11_bus() if reading.basis == "x11_isolated" else linux_ax._Bus
    try:
        with factory() as bus:
            registry = bus.unique(linux_ax._ROOT)
            apps: list[tuple[str, str]] = []
            for item in bus.children(registry):
                ref = bus.unique(item)
                actual = bus.call(
                    linux_ax._DBUS, "org.freedesktop.DBus", "GetConnectionUnixProcessID", "s", (ref[0],)
                )[0]
                if actual == pid:
                    apps.append(ref)
            if len(apps) != 1:
                raise LinuxFilmedRefusal(
                    "linux_web_area_unavailable",
                    f"expected 1 AT-SPI application for browser pid {pid}, found {len(apps)}",
                )
            app = apps[0]
            candidate_frames: list[tuple[str, str]] = []
            for item in bus.children(app):
                ref = bus.unique(item, pid)
                # An unreadable sibling could also match the pinned window.
                fr = _frame_to_rect(linux_ax._frame(bus, ref))
                if not _valid_rect(fr):
                    raise LinuxFilmedRefusal("linux_web_area_unavailable", "invalid AT-SPI frame extents")
                if (
                    _rects_close(fr, reading.window, tol=2.0)
                    or _rects_close(fr, reading.client, tol=2.0)
                    or (reading.decorated is not None and _rects_close(fr, reading.decorated, tol=2.0))
                ):
                    candidate_frames.append(ref)
            if len(candidate_frames) == 0:
                raise LinuxFilmedRefusal(
                    "linux_web_area_unavailable",
                    f"no AT-SPI top-level frame matches browser window {reading.window} for pid {pid}",
                )
            if len(candidate_frames) > 1:
                raise LinuxFilmedRefusal(
                    "linux_web_area_ambiguous",
                    f"{len(candidate_frames)} AT-SPI top-level frames match browser window {reading.window}",
                )
            win_ref = candidate_frames[0]
            if isinstance(bus, _PipelinedViewportBus):
                web_hits = _walk_pipelined(bus, win_ref, pid, reading)
            else:
                web_hits = _walk_serial(bus, win_ref, pid, reading)
            if not web_hits:
                raise LinuxFilmedRefusal(
                    "linux_web_area_unavailable",
                    "browser window exposes no visible AT-SPI web area; refusing to substitute window frame",
                )
            if len(web_hits) > 1:
                raise LinuxFilmedRefusal(
                    "linux_web_area_ambiguous",
                    f"browser window exposes {len(web_hits)} visible AT-SPI web areas; cannot determine unique viewport",
                )
            web_ref, web_rect = web_hits[0]
            doc_url: str | None = None
            if url:
                doc_url = _read_web_area_doc_url(bus, web_ref)
                if doc_url is not None and doc_url.split("#", 1)[0] != url.split("#", 1)[0]:
                    raise LinuxFilmedRefusal(
                        "linux_url_mismatch",
                        "AT-SPI DocURL differs from the session page",
                    )
            if isinstance(bus, _ViewportBus):
                bus.confirm_owners()
            return _WebAreaObservation(
                frame_ref=win_ref,
                web_ref=web_ref,
                web_rect=web_rect,
                bus_identity=getattr(bus, "identity", None),
                doc_url=doc_url,
            )
    except LinuxFilmedRefusal:
        raise
    except AXError as exc:
        raise LinuxFilmedRefusal(
            "linux_web_area_unavailable",
            f"AT-SPI web area query failed ({exc.reason})",
        ) from exc


def resolve_linux_filmed_geometry(
    pid: int,
    window_id: int,
    *,
    mode: str = "native",
    window_address: str | None = None,
    stability_wait_s: float = DEFAULT_STABILITY_WAIT_S,
    stability_poll_s: float = DEFAULT_STABILITY_POLL_S,
    hypr_socket: Path | None = None,
    hypr_snapshot_fn: Callable[[Path], Any] | None = None,
    x11_window_fn: Callable[[int, int], linux_ax.WindowGeometry] | None = None,
    x11_displays_fn: Callable[[], list[linux_pointer.LogicalDisplay]] | None = None,
    x11_scene_fn: Callable[[int, int], dict[str, Any]] | None = None,
    process_start_fn: Callable[[int], str] | None = None,
    web_area_fn: Callable[[int, _WindowReading], Rect] | None = None,
    bus_factory: Callable[[], Any] | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    clock_fn: Callable[[], float] = time.monotonic,
) -> LinuxFilmedGeometry:
    """Resolve fresh, stability-checked Linux filmed window and content geometry.

    Never invokes macOS accessibility or AppKit APIs. Requires two consecutive fresh
    readings to agree on process incarnation, window identity, workspace/monitor/layout,
    window geometry, and (when ``mode == "browser"``) verifiable web-area bounds.
    """
    began = clock_fn()
    prev_win: _WindowReading | None = None
    prev_web: Rect | None = None

    while True:
        checkpoint()
        reading = _read_window_once(
            pid,
            window_id,
            window_address=window_address,
            hypr_socket=hypr_socket,
            hypr_snapshot_fn=hypr_snapshot_fn,
            x11_window_fn=x11_window_fn,
            x11_displays_fn=x11_displays_fn,
            x11_scene_fn=x11_scene_fn,
            process_start_fn=process_start_fn,
        )
        web_rect: Rect | None = None
        if mode == "browser":
            if web_area_fn is not None:
                web_rect = web_area_fn(pid, reading)
                if not _valid_rect(web_rect) or not _rect_contains(reading.window, web_rect):
                    raise LinuxFilmedRefusal(
                        "linux_web_area_unavailable",
                        f"web area {web_rect} is invalid or outside verified window {reading.window}",
                    )
            else:
                web_rect = _read_web_area_atspi(pid, reading, bus_factory=bus_factory)

        if prev_win is not None:
            if reading.process_start != prev_win.process_start:
                raise LinuxFilmedRefusal(
                    "linux_window_identity_lost",
                    f"process {pid} incarnation changed during fresh geometry verification",
                )
            if reading.window_address != prev_win.window_address:
                raise LinuxFilmedRefusal(
                    "linux_window_identity_lost",
                    f"window identity changed during fresh geometry verification "
                    f"({prev_win.window_address!r} -> {reading.window_address!r})",
                )
            if (
                reading.workspace_id != prev_win.workspace_id
                or reading.monitor_id != prev_win.monitor_id
                or reading.display_layout != prev_win.display_layout
                or reading.x11_desktop != prev_win.x11_desktop
            ):
                raise LinuxFilmedRefusal(
                    "linux_window_unstable",
                    "workspace, monitor, or display layout changed during fresh geometry verification",
                )
            win_stable = _rects_close(reading.window, prev_win.window) and _rects_close(
                reading.client, prev_win.client
            )
            web_stable = (
                True
                if mode != "browser"
                else (prev_web is not None and web_rect is not None and _rects_close(web_rect, prev_web))
            )
            if win_stable and web_stable:
                content = web_rect if mode == "browser" and web_rect is not None else reading.client
                return LinuxFilmedGeometry(
                    window=reading.window,
                    content=content,
                    basis=reading.basis,
                    process_start=reading.process_start,
                    display_bounds=tuple(d.bounds for d in reading.displays),
                    web_basis="atspi_document_web" if mode == "browser" else None,
                    window_address=reading.window_address,
                    workspace_id=reading.workspace_id,
                    monitor_id=reading.monitor_id,
                    display_layout=reading.display_layout,
                    x11_desktop=reading.x11_desktop,
                    app_class=reading.app_class,
                )
            if clock_fn() - began >= stability_wait_s:
                if not win_stable:
                    raise LinuxFilmedRefusal(
                        "linux_window_unstable",
                        f"Linux window geometry did not settle across fresh readings "
                        f"({prev_win.window} -> {reading.window})",
                    )
                raise LinuxFilmedRefusal(
                    "linux_web_area_unstable",
                    f"Linux browser web area did not settle across fresh readings "
                    f"({prev_web} -> {web_rect})",
                )
        prev_win = reading
        prev_web = web_rect
        if stability_poll_s > 0:
            checkpoint()
            sleep_fn(stability_poll_s)


def _check_hyprland_overlays_and_focus(
    pid: int,
    reading: _WindowReading,
    *,
    delivered: bool,
) -> str | None:
    snap = reading.hypr_snapshot
    if snap is None:
        return None
    for layer in snap.overlays:
        ns = layer.namespace.strip().casefold()
        if any(tok in ns for tok in _LOCK_OVERLAY_TOKENS):
            return f"linux_point_covered: desktop lock overlay {layer.namespace!r} is active"
    if not delivered:
        for layer in snap.overlays:
            layer_rect = (layer.x, layer.y, layer.width, layer.height)
            if _overlaps(reading.window, layer_rect):
                return f"linux_point_covered: blocking overlay {layer.namespace!r} overlaps scene window"
        if snap.active_address is not None:
            want_addr = (reading.window_address or "").strip().casefold()
            got_addr = snap.active_address.strip().casefold()
            if not got_addr or got_addr != want_addr:
                return (
                    f"linux_window_unfocused: target window {reading.window_address!r} is not active "
                    f"(active window is {snap.active_address!r})"
                )
            if snap.active_pid is not None and snap.active_pid != pid:
                return (
                    f"linux_window_unfocused: active window belongs to pid {snap.active_pid}, not {pid}"
                )
        elif reading.focus_history_id is not None and reading.focus_history_id != 0:
            return (
                f"linux_window_unfocused: target window {reading.window_address or reading.app_class!r} "
                f"has focusHistoryID={reading.focus_history_id}"
            )
    return None


def _verify_point_owner_and_hit(
    pid: int,
    window_id: int,
    reading: _WindowReading,
    filmed: Any,
    point: Point,
    *,
    expected_app: str | None,
    recorded_app: str,
    app_at_fn: Callable[[Point], str] | None,
    x11_window_at_fn: Callable[[Point], dict[str, Any]] | None,
) -> str | None:
    checkpoint()
    if not (math.isfinite(point[0]) and math.isfinite(point[1])):
        return f"linux_point_outside_scene: non-finite point {point!r}"
    if not _point_in_rect(point, tuple(filmed.content)) or not _point_in_rect(point, reading.window):
        return (
            f"linux_point_outside_scene: point {point[0]:.1f},{point[1]:.1f} is outside "
            f"verified scene content {tuple(filmed.content)} / window {reading.window}"
        )

    if app_at_fn is not None:
        try:
            top_app = app_at_fn(point)
        except LookupError as exc:
            return f"linux_recipient_unreadable: {exc}"
        if top_app.startswith("overlay:"):
            return f"linux_point_covered: blocking overlay {top_app!r} at {point[0]:.1f},{point[1]:.1f}"
        compare_app = expected_app or recorded_app or reading.app_class
        if not compare_app:
            return (
                f"linux_owner_unverified: cannot verify hit owner {top_app!r} at "
                f"{point[0]:.1f},{point[1]:.1f} without target application identity"
            )
        from jevdual.point_drag import same_app

        aliases = linux_guards.linux_desktop_aliases(compare_app)
        if not same_app(top_app, compare_app, aliases=aliases):
            return (
                f"linux_point_covered: {top_app!r} covers {compare_app!r} "
                f"at {point[0]:.1f},{point[1]:.1f}"
            )
        return None

    if reading.hypr_snapshot is not None:
        snap = reading.hypr_snapshot
        try:
            kind, target = linux_guards.resolve_hyprland_hit_at(
                point,
                snap.clients,
                active_workspaces=snap.active_workspaces,
                overlay_layers=snap.overlays,
            )
        except LookupError as exc:
            return f"linux_recipient_unreadable: {exc}"
        if kind == "overlay":
            assert isinstance(target, linux_guards.HyprLayerSurface)
            return f"linux_point_covered: blocking overlay 'overlay:{target.namespace}' at {point[0]:.1f},{point[1]:.1f}"
        assert isinstance(target, linux_guards.HyprClient)
        same_addr = (
            bool(reading.window_address)
            and target.address.strip().casefold() == reading.window_address.strip().casefold()
        )
        same_num = not reading.window_address and target.numeric_window_id() == window_id
        if target.pid != pid or not (same_addr or same_num):
            return (
                f"linux_point_covered: window {target.address} (pid {target.pid}, class {target.app_class!r}) "
                f"covers target window {reading.window_address or window_id} (pid {pid}) "
                f"at {point[0]:.1f},{point[1]:.1f}"
            )
        return None

    if reading.basis == "x11_isolated":
        hit_fn = x11_window_at_fn if x11_window_at_fn is not None else linux_guards.x11_window_at
        try:
            hit = hit_fn(point)
        except LookupError as exc:
            return f"linux_recipient_unreadable: {exc}"
        if hit.get("override_redirect"):
            return (
                f"linux_point_covered: X11 override-redirect surface {hit.get('window_id')} "
                f"covers target window {window_id} at {point[0]:.1f},{point[1]:.1f}"
            )
        if hit.get("window_id") != window_id or hit.get("pid") != pid:
            return (
                f"linux_point_covered: X11 window {hit.get('window_id')} (pid {hit.get('pid')}, "
                f"class {hit.get('app_class')!r}) covers target window {window_id} (pid {pid}) "
                f"at {point[0]:.1f},{point[1]:.1f}"
            )
        return None

    return (
        f"linux_recipient_unreadable: no owner-verified hit test available for basis {reading.basis!r}"
    )


def linux_filmed_scene_change(
    pid: int,
    window_id: int,
    filmed: Any,
    *,
    mode: str = "native",
    url: str | None = None,
    point: Point | None = None,
    expected_app: str | None = None,
    delivered: bool = False,
    window_address: str | None = None,
    expected_process_start: str | None = None,
    hypr_socket: Path | None = None,
    hypr_snapshot_fn: Callable[[Path], Any] | None = None,
    x11_window_fn: Callable[[int, int], linux_ax.WindowGeometry] | None = None,
    x11_displays_fn: Callable[[], list[linux_pointer.LogicalDisplay]] | None = None,
    x11_scene_fn: Callable[[int, int], dict[str, Any]] | None = None,
    x11_window_at_fn: Callable[[Point], dict[str, Any]] | None = None,
    process_start_fn: Callable[[int], str] | None = None,
    web_area_fn: Callable[[int, _WindowReading], Rect] | None = None,
    bus_factory: Callable[[], Any] | None = None,
    app_at_fn: Callable[[Point], str] | None = None,
) -> str | None:
    """Return why a Linux filmed take's recorded scene no longer holds, or ``None`` when intact."""
    checkpoint()
    raw_scene = getattr(filmed, "linux_scene", None)
    recorded = raw_scene if isinstance(raw_scene, dict) else {}

    eff_addr = window_address if window_address is not None else recorded.get("window_address")
    eff_proc_start = (
        expected_process_start
        if expected_process_start is not None
        else recorded.get("process_start")
    )
    recorded_basis = recorded.get("basis")
    recorded_workspace = recorded.get("workspace_id")
    recorded_monitor = recorded.get("monitor_id")
    recorded_layout = _normalize_recorded_layout(recorded.get("display_layout"))
    recorded_x11_desktop = recorded.get("x11_desktop")
    recorded_app = str(recorded.get("app_class") or "")

    try:
        reading = _read_window_once(
            pid,
            window_id,
            window_address=eff_addr if isinstance(eff_addr, str) and eff_addr else None,
            hypr_socket=hypr_socket,
            hypr_snapshot_fn=hypr_snapshot_fn,
            x11_window_fn=x11_window_fn,
            x11_displays_fn=x11_displays_fn,
            x11_scene_fn=x11_scene_fn,
            process_start_fn=process_start_fn,
        )
    except LinuxFilmedRefusal as exc:
        return str(exc)

    if eff_proc_start is not None and reading.process_start != eff_proc_start:
        return f"linux_window_identity_lost: process {pid} incarnation changed"

    if (
        isinstance(eff_addr, str)
        and eff_addr
        and (reading.window_address or "").strip().casefold() != eff_addr.strip().casefold()
    ):
        return (
            f"linux_window_identity_lost: window address changed from {eff_addr!r} "
            f"to {reading.window_address!r}"
        )

    if (
        isinstance(recorded_basis, str)
        and recorded_basis.startswith("hyprland_")
        and not reading.basis.startswith("hyprland_")
    ):
        return (
            f"linux_scene_changed: geometry verification basis downgraded from "
            f"{recorded_basis!r} to {reading.basis!r}"
        )

    if recorded_workspace is not None and reading.workspace_id != recorded_workspace:
        return (
            f"linux_workspace_changed: window moved from workspace {recorded_workspace} "
            f"to {reading.workspace_id}"
        )

    if recorded_monitor is not None and reading.monitor_id != recorded_monitor:
        return (
            f"linux_monitor_changed: window moved from monitor {recorded_monitor} "
            f"to {reading.monitor_id}"
        )

    if recorded_layout and reading.display_layout != recorded_layout:
        return "linux_monitor_layout_changed: active Linux display geometry or scale changed"

    if (
        recorded_x11_desktop is not None
        and reading.x11_desktop is not None
        and reading.x11_desktop != recorded_x11_desktop
    ):
        return (
            f"linux_workspace_changed: X11 window moved from desktop {recorded_x11_desktop} "
            f"to {reading.x11_desktop}"
        )

    if not _rects_close(reading.window, tuple(filmed.window)):
        return (
            f"linux_scene_changed: window moved from {tuple(filmed.window)} to {reading.window}"
        )

    if mode == "browser":
        session = (
            _active_scene_session()
            if web_area_fn is None and bus_factory is None and reading.basis == "x11_isolated"
            else None
        )
        try:
            if web_area_fn is not None:
                web_rect = web_area_fn(pid, reading)
            elif session is not None:
                web_rect = session.web_area(pid, window_id, reading, url=None if delivered else url)
            else:
                web_rect = _read_web_area_atspi(
                    pid,
                    reading,
                    bus_factory=bus_factory,
                    url=None if delivered else url,
                )
        except LinuxFilmedRefusal as exc:
            return str(exc)
        if not _rects_close(web_rect, tuple(filmed.content)):
            return (
                f"linux_scene_changed: web area moved from {tuple(filmed.content)} to {web_rect}"
            )
    elif not _rects_close(reading.client, tuple(filmed.content)):
        return (
            f"linux_scene_changed: content area moved from {tuple(filmed.content)} to {reading.client}"
        )

    if hypr_err := _check_hyprland_overlays_and_focus(pid, reading, delivered=delivered):
        return hypr_err

    if reading.basis == "x11_isolated" and not delivered:
        if reading.x11_is_active is False:
            return (
                f"linux_window_unfocused: X11 window {window_id} is not the active window "
                f"(active is {reading.x11_active_window_id})"
            )
        if reading.x11_is_active is None and x11_window_fn is None:
            return (
                f"linux_window_unfocused: X11 _NET_ACTIVE_WINDOW could not prove window {window_id} is focused"
            )

    if point is not None:
        return _verify_point_owner_and_hit(
            pid,
            window_id,
            reading,
            filmed,
            point,
            expected_app=expected_app,
            recorded_app=recorded_app,
            app_at_fn=app_at_fn,
            x11_window_at_fn=x11_window_at_fn,
        )
    return None


def filmed_setup_linux(
    state: Any,
    args: Any,
    *,
    keep: tuple[float, ...] | None = None,
    rest: tuple[float, ...] | None = None,
    resolver: Callable[..., LinuxFilmedGeometry] | None = None,
) -> str | None:
    """Linux implementation of ``session._filmed_setup`` without macOS APIs."""
    from jevdual.filmed import Filmed, _inside

    resolve_fn = resolver if resolver is not None else resolve_linux_filmed_geometry
    try:
        geo = resolve_fn(
            state.pid,
            state.window_id,
            mode=getattr(state, "mode", "native"),
        )
    except LinuxFilmedRefusal as exc:
        return str(exc)

    origin = (geo.content[0], geo.content[1])
    linux_scene = {
        "basis": geo.basis,
        "process_start": geo.process_start,
        "window_address": geo.window_address,
        "workspace_id": geo.workspace_id,
        "monitor_id": geo.monitor_id,
        "display_layout": [list(item) for item in geo.display_layout],
        "x11_desktop": geo.x11_desktop,
        "app_class": geo.app_class or getattr(state, "app", "") or "",
        "web_basis": geo.web_basis,
    }
    filmed = Filmed(
        window=geo.window,
        content=geo.content,
        keep_out=(origin[0] + keep[0], origin[1] + keep[1], keep[2], keep[3]) if keep else None,
        rest=(origin[0] + rest[0], origin[1] + rest[1]) if rest else None,
        type_delay_ms=getattr(args, "type_delay_ms", 65),
        linux_scene=linux_scene,
    )
    if filmed.rest is not None and filmed.keep_out is not None and _inside(filmed.rest, filmed.keep_out):
        return "the rest position is inside the keep-out"
    from jevdual.session import _configure_performance

    _configure_performance(filmed, args)
    state.filmed = filmed.to_record()
    basis_note = f"{geo.basis}" + (f"+{geo.web_basis}" if geo.web_basis else "")
    print(
        f"filmed take: content {geo.content[2]:.0f}x{geo.content[3]:.0f} "
        f"at {geo.content[0]:.0f},{geo.content[1]:.0f}; "
        f"keep-out {filmed.keep_out}; rest {filmed.rest}; linux:{basis_note}"
    )
    return None
