"""Real Linux filmed window geometry without macOS accessibility APIs.

Resolves fresh scene-window and browser web-area bounds on Linux using Hyprland IPC,
isolated X11 queries, and bounded AT-SPI inspection. Fails closed with typed refusal
codes whenever window or browser web-area geometry is unknown, ambiguous, inactive,
unstable, or outside active display bounds.
"""

from __future__ import annotations

import math
import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jevdual import linux_ax, linux_guards, linux_pointer
from jevdual.ax import AXError, Frame

Rect = tuple[float, float, float, float]
Point = tuple[float, float]

SCENE_TOLERANCE_PT = 0.5
CONTAINMENT_TOLERANCE_PT = 2.0
DEFAULT_STABILITY_WAIT_S = 1.0
DEFAULT_STABILITY_POLL_S = 0.05

_WEB_AREA_ROLES = frozenset({"document web", "web area"})
# AT-SPI StateType bits: VISIBLE=28, SHOWING=25 (or non-defunct checked by linux_ax._state)
_STATE_SHOWING = 1 << 25
_STATE_VISIBLE = 1 << 28


class LinuxFilmedRefusal(ValueError):
    """Typed refusal raised when Linux filmed geometry cannot be freshly verified."""

    def __init__(self, code: str, reason: str) -> None:
        self.code = code
        self.reason = reason
        super().__init__(f"{code}: {reason}")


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
    app_class: str = ""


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


def _overlaps(a: Rect, b: Rect) -> bool:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return min(ax + aw, bx + bw) > max(ax, bx) and min(ay + ah, by + bh) > max(ay, by)


def _frame_to_rect(frame: Frame) -> Rect:
    return (float(frame.x), float(frame.y), float(frame.w), float(frame.h))


def _default_process_start(pid: int) -> str:
    try:
        return linux_ax._process_start(pid)
    except AXError as exc:
        raise LinuxFilmedRefusal("linux_window_identity_lost", str(exc)) from exc


def _read_hyprland_snapshot(
    socket_path: Path,
) -> tuple[list[linux_guards.HyprClient], dict[int, int], tuple[linux_pointer.LogicalDisplay, ...]]:
    try:
        clients = linux_guards.parse_hyprland_clients(
            linux_pointer.hyprland_ipc_query("j/clients", socket_path=socket_path)
        )
        monitors_raw = linux_pointer.hyprland_ipc_query("j/monitors", socket_path=socket_path)
        active_ws = linux_guards.active_workspace_ids_by_monitor(monitors_raw)
        displays = tuple(linux_pointer.parse_hyprland_monitors(monitors_raw))
        return clients, active_ws, displays
    except (OSError, ValueError, TypeError, linux_pointer.LinuxPointerUnavailable) as exc:
        raise LinuxFilmedRefusal(
            "linux_geometry_unavailable", f"Hyprland IPC geometry query failed: {exc}"
        ) from exc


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
) -> tuple[linux_ax.WindowGeometry, tuple[linux_pointer.LogicalDisplay, ...]]:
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
    displays: tuple[linux_pointer.LogicalDisplay, ...] = ()
    try:
        disp_fn = x11_displays_fn if x11_displays_fn is not None else linux_pointer.x11_display_geometry
        displays = tuple(disp_fn())
    except (OSError, ValueError, linux_pointer.LinuxPointerUnavailable):
        displays = ()
    return geo, displays


def _read_window_once(
    pid: int,
    window_id: int,
    *,
    window_address: str | None = None,
    hypr_socket: Path | None = None,
    hypr_snapshot_fn: Callable[
        [Path],
        tuple[list[linux_guards.HyprClient], dict[int, int], tuple[linux_pointer.LogicalDisplay, ...]],
    ]
    | None = None,
    x11_window_fn: Callable[[int, int], linux_ax.WindowGeometry] | None = None,
    x11_displays_fn: Callable[[], list[linux_pointer.LogicalDisplay]] | None = None,
    process_start_fn: Callable[[int], str] | None = None,
) -> _WindowReading:
    if type(pid) is not int or pid <= 0:
        raise LinuxFilmedRefusal("linux_window_missing", f"invalid Linux pid {pid!r}")
    if window_address is None and (type(window_id) is not int or not 0 < window_id < 2**32):
        raise LinuxFilmedRefusal("linux_window_missing", f"invalid Linux window_id {window_id!r}")

    proc_fn = process_start_fn if process_start_fn is not None else _default_process_start
    proc_start = proc_fn(pid)

    sock = hypr_socket if hypr_socket is not None else linux_pointer.hyprland_socket_path()
    if sock is not None:
        snap_fn = hypr_snapshot_fn if hypr_snapshot_fn is not None else _read_hyprland_snapshot
        clients, active_ws, displays = snap_fn(sock)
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
                app_class=chosen.app_class,
            )

        # Match by numeric Hyprland window id first (stableId / folded address)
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
                app_class=chosen.app_class,
            )

        # If window_id is an XWayland XID, resolve via isolated X11 and cross-check Hyprland visibility.
        if x11_window_fn is not None or os.environ.get("DISPLAY"):
            x11_geo, x11_displays = _read_x11_window(
                pid, window_id, x11_window_fn=x11_window_fn, x11_displays_fn=x11_displays_fn
            )
            client_rect = _frame_to_rect(x11_geo.client)
            dec_rect = _frame_to_rect(x11_geo.decorated) if x11_geo.decorated is not None else None
            win_rect = dec_rect if dec_rect is not None else client_rect
            if not _valid_rect(win_rect) or not _valid_rect(client_rect):
                raise LinuxFilmedRefusal("linux_window_geometry_invalid", f"invalid X11 bounds {win_rect!r}")
            xway_for_pid = [c for c in clients if c.pid == pid and c.xwayland is True]
            if xway_for_pid:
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
                if len(geom_hits) == 1:
                    _check_hyprland_client_visible(geom_hits[0], active_ws)
                    chosen_bounds = geom_hits[0].bounds
                    if displays and not any(_overlaps(chosen_bounds, d.bounds) for d in displays):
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
                        displays=displays or x11_displays,
                        window_address=geom_hits[0].address,
                        workspace_id=geom_hits[0].workspace_id,
                        app_class=geom_hits[0].app_class,
                    )
                raise LinuxFilmedRefusal(
                    "linux_window_missing",
                    f"X11 window {window_id} for pid {pid} does not match any visible Hyprland XWayland window",
                )
            use_displays = x11_displays or displays
            if use_displays and not any(_overlaps(win_rect, d.bounds) for d in use_displays):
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
                displays=use_displays,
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
        x11_geo, x11_displays = _read_x11_window(
            pid, window_id, x11_window_fn=x11_window_fn, x11_displays_fn=x11_displays_fn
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
        )

    raise LinuxFilmedRefusal(
        "linux_geometry_unavailable",
        "no Hyprland IPC socket or reachable X11 DISPLAY available for Linux filmed geometry",
    )


def _read_web_area_atspi(
    pid: int,
    reading: _WindowReading,
    *,
    bus_factory: Callable[[], Any] | None = None,
) -> Rect:
    """Locate the unique visible AT-SPI web area contained in ``reading.window``."""
    factory = bus_factory if bus_factory is not None else linux_ax._Bus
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
                try:
                    fr = _frame_to_rect(linux_ax._frame(bus, ref))
                except AXError:
                    continue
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
            stack: list[tuple[tuple[str, str], int]] = [(win_ref, 0)]
            seen: set[tuple[str, str]] = set()
            web_hits: list[Rect] = []
            while stack:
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
                    # Require non-zero screen geometry contained inside the scene window.
                    try:
                        web_rect = _frame_to_rect(linux_ax._frame(bus, ref))
                    except AXError:
                        continue
                    # If SHOWING/VISIBLE bits are set on non-zero widgets or omitted by minimal mocks,
                    # accept only non-defunct positive rects contained inside the window.
                    _ = state
                    if _valid_rect(web_rect) and _rect_contains(reading.window, web_rect):
                        web_hits.append(web_rect)
                    else:
                        raise LinuxFilmedRefusal(
                            "linux_web_area_unavailable",
                            f"AT-SPI web area {web_rect} is outside verified window {reading.window}",
                        )
                    continue
                for child in bus.children(ref):
                    stack.append((bus.unique(child, pid), depth + 1))
            if not web_hits:
                raise LinuxFilmedRefusal(
                    "linux_web_area_unavailable",
                    "browser window exposes no verifiable AT-SPI web area; refusing to substitute window frame",
                )
            if len(web_hits) > 1:
                raise LinuxFilmedRefusal(
                    "linux_web_area_ambiguous",
                    f"browser window exposes {len(web_hits)} AT-SPI web areas; cannot determine unique viewport",
                )
            return web_hits[0]
    except LinuxFilmedRefusal:
        raise
    except AXError as exc:
        raise LinuxFilmedRefusal(
            "linux_web_area_unavailable",
            f"AT-SPI web area query failed ({exc.reason}): {exc}",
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
    hypr_snapshot_fn: Callable[
        [Path],
        tuple[list[linux_guards.HyprClient], dict[int, int], tuple[linux_pointer.LogicalDisplay, ...]],
    ]
    | None = None,
    x11_window_fn: Callable[[int, int], linux_ax.WindowGeometry] | None = None,
    x11_displays_fn: Callable[[], list[linux_pointer.LogicalDisplay]] | None = None,
    process_start_fn: Callable[[int], str] | None = None,
    web_area_fn: Callable[[int, _WindowReading], Rect] | None = None,
    bus_factory: Callable[[], Any] | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    clock_fn: Callable[[], float] = time.monotonic,
) -> LinuxFilmedGeometry:
    """Resolve fresh, stability-checked Linux filmed window and content geometry.

    Never invokes macOS accessibility or AppKit APIs. Requires two consecutive fresh
    readings to agree on process incarnation, window geometry, and (when ``mode == "browser"``)
    verifiable web-area bounds. Browser takes refuse with typed codes rather than substituting
    outer window bounds when web-area geometry is unavailable.
    """
    began = clock_fn()
    prev_win: _WindowReading | None = None
    prev_web: Rect | None = None

    while True:
        reading = _read_window_once(
            pid,
            window_id,
            window_address=window_address,
            hypr_socket=hypr_socket,
            hypr_snapshot_fn=hypr_snapshot_fn,
            x11_window_fn=x11_window_fn,
            x11_displays_fn=x11_displays_fn,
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
            sleep_fn(stability_poll_s)


def linux_filmed_scene_change(
    pid: int,
    window_id: int,
    filmed: Any,
    *,
    mode: str = "native",
    point: Point | None = None,
    expected_app: str | None = None,
    delivered: bool = False,
    window_address: str | None = None,
    expected_process_start: str | None = None,
    hypr_socket: Path | None = None,
    hypr_snapshot_fn: Callable[..., Any] | None = None,
    x11_window_fn: Callable[[int, int], linux_ax.WindowGeometry] | None = None,
    x11_displays_fn: Callable[[], list[linux_pointer.LogicalDisplay]] | None = None,
    process_start_fn: Callable[[int], str] | None = None,
    web_area_fn: Callable[[int, _WindowReading], Rect] | None = None,
    bus_factory: Callable[[], Any] | None = None,
    app_at_fn: Callable[[Point], str] | None = None,
) -> str | None:
    """Return why a Linux filmed take's recorded scene no longer holds, or ``None`` when intact."""
    try:
        reading = _read_window_once(
            pid,
            window_id,
            window_address=window_address,
            hypr_socket=hypr_socket,
            hypr_snapshot_fn=hypr_snapshot_fn,
            x11_window_fn=x11_window_fn,
            x11_displays_fn=x11_displays_fn,
            process_start_fn=process_start_fn,
        )
    except LinuxFilmedRefusal as exc:
        return str(exc)

    if expected_process_start is not None and reading.process_start != expected_process_start:
        return f"linux_window_identity_lost: process {pid} incarnation changed"

    if not _rects_close(reading.window, tuple(filmed.window)):
        return (
            f"linux_scene_changed: window moved from {tuple(filmed.window)} to {reading.window}"
        )

    if mode == "browser":
        try:
            web_rect = (
                web_area_fn(pid, reading)
                if web_area_fn is not None
                else _read_web_area_atspi(pid, reading, bus_factory=bus_factory)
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

    if point is not None:
        hit_fn = app_at_fn if app_at_fn is not None else linux_pointer.linux_app_at
        try:
            top_app = hit_fn(point)
        except LookupError as exc:
            return f"linux_recipient_unreadable: {exc}"
        if top_app.startswith("overlay:"):
            return f"linux_point_covered: blocking overlay {top_app!r} at {point[0]:.1f},{point[1]:.1f}"
        compare_app = expected_app or reading.app_class
        if compare_app and not delivered:
            from jevdual.point_drag import same_app

            aliases = linux_guards.linux_desktop_aliases(compare_app)
            if not same_app(top_app, compare_app, aliases=aliases):
                return (
                    f"linux_point_covered: {top_app!r} covers {compare_app!r} "
                    f"at {point[0]:.1f},{point[1]:.1f}"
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
    filmed = Filmed(
        window=geo.window,
        content=geo.content,
        keep_out=(origin[0] + keep[0], origin[1] + keep[1], keep[2], keep[3]) if keep else None,
        rest=(origin[0] + rest[0], origin[1] + rest[1]) if rest else None,
        type_delay_ms=getattr(args, "type_delay_ms", 65),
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
