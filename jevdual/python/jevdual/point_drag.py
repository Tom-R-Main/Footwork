"""``footwork drag-points``: a real-pointer drag between two screen points, for no session (PTD2).

The drag itself is ``jevdual.drag``: an approach with no button, a press, drag events along a planned
path, a release, and exactly one release on every exit after the press. This module is only the way in
for a caller that has two points and no elements: a canvas, where a box or an arrow begins and ends on
nothing an observation lists.

It belongs to no session. A browser session cannot share a browser with another DevTools client, and
a filmed session's take ends when anything else moves the pointer between its commands; the caller
this is for does both. So the command makes no DevTools connection and reads no window's contents.
What a session's command gets from its entrypoint it takes itself: the desktop and the application
the caller names, claimed in the coordination registry for as long as it runs and refused at once
when another owner holds either.

The caller names the application (``--app``) and the command checks it: an accessibility hit test at
each end of the drag has to find that application, before anything is posted and again immediately
before the press (PTD15, PTD16). A system prompt over a drag point is refused; a window that only
overlaps one is not. This is a reading by accessibility of what is at two points at two moments. It
is not the event system's own routing, and it says nothing of what inside the application is there.

The button is the thing it must not get wrong (PTD9, PTD10). Told to stop (SIGINT, SIGTERM, SIGHUP)
it stops the drag as foreign input does, with Escape and a release, and reports before it exits. A
post that fails is reported with what was posted. After any press it reads the button; when no
release was posted, or the button still reads down, it posts one more release at the pointer and
reads again; and when it still cannot say the button is up it keeps its claim, so the registry
holds the desktop until someone looks (``footwork control recover TOKEN --input-cleaned``).

Points are global screen points with the origin at the top left of the main display, the space of
Quartz events and accessibility frames. They are points, not backing pixels, and may be fractions.
"""

from __future__ import annotations

import argparse
import asyncio
import itertools
import json
import math
import os
import signal
import sys
import time
from collections.abc import Callable
from dataclasses import replace
from types import SimpleNamespace
from typing import Any

#: nothing was posted: the arguments, the display, the button or the desktop's owner refused it
EXIT_REFUSED = 4
#: pointer moves were posted and the button never pressed: the approach did not arrive
EXIT_APPROACH = 5
#: the button was pressed and the drag did not end as asked; it was released where it says
EXIT_ABORTED = 6
#: the button was pressed and the command cannot say it is up: the desktop stays claimed (it names the
#: token). Not 7, which the launcher uses for a command stopped by an error it did not handle
EXIT_HELD = 8

#: a pointer this near the start (points) is not moved first; the press is posted at the start itself
AT_START_PT = 2.0
#: how long the button is read for after a release before it is reported still down. The system shows a
#: posted release in the button's state a little after the post returns: the first live interrupted drag
#: read it 0.2 ms after posting, was told "down", and reported a stuck button that was not (PTD4)
BUTTON_UP_WAIT_S = 0.25
#: the longest --duration taken: the desktop is claimed, and the button held, for all of it
MAX_DURATION_S = 30.0
#: told to stop by one of these, the command stops as foreign input stops it, and still reports
STOP_SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)

Point = tuple[float, float]
Rect = tuple[float, float, float, float]


def display_bounds() -> list[Rect]:
    """Each active display's bounds in global screen points."""
    from jevdual.pointer_trace import display_geometry

    return [tuple(display["bounds"]) for display in display_geometry()]  # type: ignore[misc]


def _on_a_display(point: Point, displays: list[Rect]) -> bool:
    return any(x <= point[0] < x + w and y <= point[1] < y + h for x, y, w, h in displays)


def app_at(point: Point) -> str:
    """The application a system-wide hit test finds at a screen point: the nearest thing
    to "what would take a press here" that can be read without posting one. It is not the window
    server's list: a window that only overlaps the point and passes input through is not found, and a
    system prompt in front of everything is (PTD15). Raises ``LookupError`` when it cannot say."""
    if sys.platform == "linux":
        from jevdual.linux_pointer import linux_app_at

        return linux_app_at(point)
    if sys.platform != "darwin":
        raise LookupError(f"recipient hit test unavailable on platform {sys.platform!r}")
    import AppKit
    from ApplicationServices import (
        AXUIElementCopyElementAtPosition,
        AXUIElementCreateSystemWide,
        AXUIElementGetPid,
    )

    error, element = AXUIElementCopyElementAtPosition(AXUIElementCreateSystemWide(), point[0], point[1], None)
    if error != 0 or element is None:
        raise LookupError(f"accessibility error {error} at {point[0]:g},{point[1]:g}")
    error, pid = AXUIElementGetPid(element, None)
    if error != 0:
        raise LookupError(f"accessibility error {error} reading the owner at {point[0]:g},{point[1]:g}")
    running = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
    name = str(running.localizedName() or "") if running is not None else ""
    if not name:
        raise LookupError(f"process {pid} at {point[0]:g},{point[1]:g} has no application name")
    return name


_DEFAULT_APP_AT = app_at


def app_identity_at(point: Point) -> Any:
    """Return full :class:`jevdual.target_exclusion.TargetIdentity` covering screen ``point``."""
    from jevdual.target_exclusion import TargetIdentity, process_identity

    if app_at is not _DEFAULT_APP_AT:
        return TargetIdentity(app_name=app_at(point))
    if sys.platform == "linux":
        from jevdual.linux_guards import (
            HyprClient,
            HyprLayerSurface,
            active_workspace_ids_by_monitor,
            normalize_linux_app_name,
            parse_hyprland_clients,
            parse_hyprland_overlay_layers,
            resolve_hyprland_app_identity,
            resolve_hyprland_hit_at,
            x11_window_at,
        )
        from jevdual.linux_pointer import hyprland_ipc_query, hyprland_socket_path

        sock = hyprland_socket_path()
        if sock is not None:
            try:
                clients = parse_hyprland_clients(hyprland_ipc_query("j/clients", socket_path=sock))
                active_ws = active_workspace_ids_by_monitor(hyprland_ipc_query("j/monitors", socket_path=sock))
            except Exception as exc:
                raise LookupError(f"Hyprland hit-test query failed: {exc}") from exc
            overlays = []
            try:
                overlays = parse_hyprland_overlay_layers(hyprland_ipc_query("j/layers", socket_path=sock))
            except Exception:  # noqa: BLE001
                overlays = []
            kind, target = resolve_hyprland_hit_at(
                point, clients, active_workspaces=active_ws, overlay_layers=overlays
            )
            if kind == "overlay":
                assert isinstance(target, HyprLayerSurface)
                return TargetIdentity(app_name=f"overlay:{target.namespace}")
            assert isinstance(target, HyprClient)
            if not target.app_class:
                raise LookupError(
                    f"topmost Hyprland window {target.address} at {point[0]:g},{point[1]:g} has no application class"
                )
            found = normalize_linux_app_name(target.app_class)
            ident = resolve_hyprland_app_identity(
                target.app_class, initial_class=getattr(target, "initial_class", "")
            )
            wms = tuple(
                tok
                for tok in (
                    target.app_class,
                    getattr(target, "initial_class", ""),
                    *(ident.get("aliases") or ()),
                )
                if isinstance(tok, str) and tok.strip()
            )
            return process_identity(
                target.pid,
                app_name=found,
                bundle_id=str(ident.get("bundle_id") or ""),
                wm_classes=wms,
            )
        if os.environ.get("DISPLAY"):
            hit = x11_window_at(point)
            raw_wm = str(hit.get("app_class") or hit.get("wm_class") or "").strip()
            pid = hit.get("pid") if isinstance(hit.get("pid"), int) and hit.get("pid", 0) > 0 else None
            wid = hit.get("window_id") if isinstance(hit.get("window_id"), int) and hit.get("window_id", 0) > 0 else None
            name = normalize_linux_app_name(raw_wm) if raw_wm else ""
            if not name:
                name = app_at(point)
            return process_identity(pid, window_id=wid, app_name=name, wm_classes=(raw_wm,) if raw_wm else ())
        raise LookupError(f"no Hyprland IPC or X11 display available for hit test at {point[0]:g},{point[1]:g}")
    if sys.platform != "darwin":
        raise LookupError(f"recipient hit test unavailable on platform {sys.platform!r}")
    import AppKit
    from ApplicationServices import (
        AXUIElementCopyElementAtPosition,
        AXUIElementCreateSystemWide,
        AXUIElementGetPid,
    )

    error, element = AXUIElementCopyElementAtPosition(AXUIElementCreateSystemWide(), point[0], point[1], None)
    if error != 0 or element is None:
        raise LookupError(f"accessibility error {error} at {point[0]:g},{point[1]:g}")
    error, pid = AXUIElementGetPid(element, None)
    if error != 0:
        raise LookupError(f"accessibility error {error} reading the owner at {point[0]:g},{point[1]:g}")
    running = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
    name = str(running.localizedName() or "") if running is not None else ""
    bundle_id = str(running.bundleIdentifier() or "") if running is not None else ""
    if not name:
        raise LookupError(f"process {pid} at {point[0]:g},{point[1]:g} has no application name")
    return process_identity(int(pid), app_name=name, bundle_id=bundle_id)


def _default_app_aliases(named: str) -> frozenset[str]:
    """Resolve platform app aliases (fail-closed XDG ``.desktop`` aliases on Linux; empty elsewhere)."""
    if sys.platform != "linux":
        return frozenset()
    from jevdual.linux_guards import linux_desktop_aliases

    return linux_desktop_aliases(named)


def app_claim_resources(app: str, *, aliases: Callable[[str], frozenset[str]] | None = None) -> list[str]:
    """Desktop plus every coordination resource spelling for ``app`` so alias matching cannot split custody."""
    from jevdual.coordination import app_resource

    alias_fn = _default_app_aliases if aliases is None else aliases
    names = (app, *alias_fn(app))
    return ["desktop", *sorted({app_resource(n) for n in names if n and n.strip()})]


def same_app(found: str, named: str, *, aliases: Callable[[str], frozenset[str]] | None = None) -> bool:
    """Whether the application a hit test found is the one the caller named: the names themselves,
    case and surrounding space apart, "Chrome" for "Google Chrome", or an exact fail-closed
    ``.desktop`` alias on Linux. Never uses substring/reverse-DNS tail matching (PTD18)."""
    def plain(name: str) -> str:
        name = name.strip().casefold()
        return "google chrome" if name == "chrome" else name

    if plain(found) == plain(named):
        return True
    alias_fn = _default_app_aliases if aliases is None else aliases
    resolved = {plain(a) for a in alias_fn(named) if a and a.strip()}
    return plain(found) in resolved


def add_parser(sub: Any) -> None:
    dp = sub.add_parser(
        "drag-points",
        help="drag the real pointer from one screen point to another (no session, no browser connection)",
        description="Move the real pointer to X0 Y0 with no button, press, drag to X1 Y1 and release. Global "
        "screen points, origin top left, both in the application named with --app. Prints one JSON "
        "object. Exit 0: released at the end point. "
        f"{EXIT_REFUSED}: nothing posted. {EXIT_APPROACH}: the pointer was moved and the button never "
        f"pressed. {EXIT_ABORTED}: pressed, and released otherwise than asked (it says where and why). "
        f"{EXIT_HELD}: pressed, and the button cannot be said to be up; the desktop stays claimed.",
    )
    for name in ("x0", "y0", "x1", "y1"):
        dp.add_argument(name, type=float)
    dp.add_argument("--mode", default="background_only",
                    choices=("background_only", "foreground_permitted", "exclusive_desktop"),
                    help="must be exclusive_desktop: the command moves the real pointer and holds its button")
    dp.add_argument("--owner", help="who the desktop is claimed for in the coordination registry "
                    "(default: this process)")
    dp.add_argument("--session", metavar="DIR",
                    help="reuse an active session's coordination owner and reservation token instead of self-blocking")
    dp.add_argument("--app", metavar="NAME", help="required (unless inferred from --session): the application both "
                    "points are in. It is claimed with the desktop, and the drag is refused unless a hit test at each end finds it")
    dp.add_argument("--duration", type=float, metavar="SECONDS",
                    help="how long the drag's motion takes, press hold and settle apart (default: the "
                    f"planner's, about 0.6 s for a short drag); not shorter than that, at most {MAX_DURATION_S:g}")
    dp.add_argument("--timing", metavar="PROFILE",
                    help="planner timing profile: CALM, DELIBERATE, FITTS, FIXED, NATIVE, RELAXED, STEADY "
                    "(default: STEADY)")
    dp.add_argument("--arc", default="auto", metavar="AUTO_OR_FLOAT",
                    help="path curvature: 'auto' (default 0.1 with mirror fallback) or float in [-0.5, 0.5]")
    dp.add_argument("--press-hold", type=float, metavar="SECONDS",
                    help="hold after mouse down before dragging, in [0.05, 1.0] s (default: 0.12)")
    dp.add_argument("--settle", type=float, metavar="SECONDS",
                    help="settle after last drag sample before release, in [0.05, 2.0] s (default: 0.15)")
    dp.add_argument("--record", metavar="FILE", help="append the drag's pointer_gesture/1 record to FILE")
    from jevdual.target_exclusion import add_exclusion_arguments

    add_exclusion_arguments(dp)
    dp.set_defaults(fn=cmd_drag_points)


def arguments(*argv: str) -> argparse.Namespace:
    """The command's parsed arguments (for a caller inside the process, and the tests)."""
    parser = argparse.ArgumentParser(prog="footwork")
    add_parser(sub := parser.add_subparsers(dest="cmd"))
    del sub
    return parser.parse_args(["drag-points", *argv])


def _button_up(poster: Any, since_ns: int | None) -> tuple[bool, float | None]:
    """Whether the left button reads up within ``BUTTON_UP_WAIT_S`` of now, and how many milliseconds
    after ``since_ns`` (the return of the release's post) the reading that said so was taken."""
    from jevdual.pointer_trace import uptime_raw_ns

    began = time.monotonic()
    while True:
        waited = time.monotonic() - began
        if not poster.left_button_down():
            read = uptime_raw_ns()
            return True, (None if since_ns is None else round((read - since_ns) / 1e6, 2))
        if waited >= BUTTON_UP_WAIT_S:
            return False, None
        time.sleep(0.002)


def _trace_context_from_state(state: Any | None, explicit_record: str | None) -> SimpleNamespace:
    """Build ``GestureTrace`` geometry and record path from an active filmed session (or windowless fallback)."""
    window: tuple[Any, Any] = (None, None)
    content: tuple[Any, Any] = (None, None)
    default_trace: str | None = None
    filmed = getattr(state, "filmed", None) if state is not None else None
    if isinstance(filmed, dict) and filmed:
        raw_win = filmed.get("window")
        raw_content = filmed.get("content")
        if isinstance(raw_win, (list, tuple)) and len(raw_win) >= 2:
            window = (raw_win[0], raw_win[1])
        if isinstance(raw_content, (list, tuple)) and len(raw_content) >= 2:
            content = (raw_content[0], raw_content[1])
        default_trace = str(state.path / "pointer-gestures.jsonl")
    return SimpleNamespace(
        trace_path=explicit_record or default_trace,
        take_path=getattr(state, "path", None),
        take_scope={"take": getattr(state, "take", {}), "filmed": filmed},
        window=window,
        content=content,
        session_pid=getattr(state, "pid", None) if state is not None else None,
        excluded_targets=getattr(state, "excluded_targets", None) if state is not None else None,
    )


def resolve_session_custody(
    args: Any, *, default_owner: str
) -> tuple[str | None, str, str, str | None, tuple[str, str] | None, SimpleNamespace]:
    """Resolve optional ``--session DIR`` custody reuse and filmed geometry for standalone pointer commands.

    Returns ``(session_app, owner, reservation_token, resolved_session_dir, error, trace_context)``.
    """
    explicit_record = getattr(args, "record", None) or None
    empty_trace = _trace_context_from_state(None, explicit_record)
    raw_session = getattr(args, "session", None)
    if not raw_session:
        return None, getattr(args, "owner", None) or default_owner, "", None, None, empty_trace
    from jevdual.native import NativeBridgeError
    from jevdual.session import SessionState, session_dir

    directory = session_dir(raw_session).resolve()
    try:
        state = SessionState.load(directory)
    except (NativeBridgeError, OSError, ValueError) as exc:
        return None, "", "", str(directory), ("session_not_found", str(exc)), empty_trace
    if state.path.resolve() != directory:
        return (
            None,
            "",
            "",
            str(directory),
            ("session_path_mismatch", f"session directory binding changed for {directory}"),
            empty_trace,
        )
    if state.take and explicit_record:
        return (None, "", "", str(directory),
                ("timeline_trace_required", "a take records coordinates only in its bound session"), empty_trace)
    if state.browser_target.get("private_grant"):
        return (None, "", "", str(directory),
                ("private_grant_required", "coordinate gestures cannot pin a private document"), empty_trace)
    session_owner = str(directory)
    explicit_owner = getattr(args, "owner", None)
    reservation = state.coordination_token or ""
    if explicit_owner and explicit_owner != session_owner and reservation:
        return (
            None,
            "",
            "",
            session_owner,
            ("owner_session_mismatch", "--owner does not match the --session reservation owner"),
            empty_trace,
        )
    session_app = (state.app or "").removesuffix(" (footwork)").strip() or None
    trace_context = _trace_context_from_state(state, explicit_record)
    return session_app, explicit_owner or session_owner, reservation, session_owner, None, trace_context


def validate_session_reservation(
    registry: Any,
    *,
    reservation: str,
    owner: str,
    app: str,
    session_app: str | None,
) -> tuple[str, str] | None:
    """Verify that a ``--session`` reservation covers both ``desktop`` and the requested ``--app``.

    Prevents a pointer command aimed at app B from borrowing a session reservation issued for app A
    (or a desktop-only reservation that never covered app B).
    """
    from urllib.parse import unquote

    from jevdual.coordination import app_resource, desktop_id

    if session_app and not same_app(session_app, app):
        return (
            "session_app_mismatch",
            f"--app {app!r} does not match the --session application {session_app!r}; refusing to borrow its custody",
        )
    if not reservation:
        return None
    record = registry.reservation_record(reservation)
    if (
        record is None
        or record.get("state") != "active"
        or record.get("owner") != owner
        or record.get("desktop") != desktop_id()
    ):
        return (
            "reservation_unavailable",
            f"session reservation {reservation} is unavailable (revoked, missing, or belongs to another desktop/owner)",
        )
    reserved = list(record.get("resources") or ())
    if "desktop" not in reserved:
        return (
            "reservation_scope_mismatch",
            f"session reservation {reservation} does not cover 'desktop' (reserved: {reserved})",
        )
    target_res = app_resource(app)

    def _covers_app(res: str) -> bool:
        # A window-scoped reservation (`app/<name>/window/<id>`) does NOT cover the whole app.
        if res == target_res:
            return True
        if not res.startswith("app/"):
            return False
        rest = res[4:]
        if "/" in rest:
            return False
        decoded = unquote(rest)
        return same_app(decoded, app)

    if not any(_covers_app(res) for res in reserved):
        return (
            "reservation_scope_mismatch",
            f"session reservation {reservation} covers {reserved}, not application {app!r}",
        )
    return None


def _say(report: dict[str, Any], code: int, note: str = "") -> int:
    if note:
        print(note, file=sys.stderr)
    print(json.dumps(report))
    return code


def _stretched(plan: Any, duration: float, settings: Any) -> Any:
    """``plan`` played over ``duration`` seconds, along the same path. Every sample's time is scaled by
    one factor, so the shape of the speed is the planner's; and each stretch between two samples is
    cut into as many equal pieces as keep the planned posts no further apart in time than the plain
    plan's widest. A slow drag posts as often as a fast one: it is not nearer the engine's limit on
    the time between posts (PTD9). Refuses a duration shorter than the planner's."""
    from jevdual.drag import DragRefused, Sample

    planned = plan.samples[-1].t
    if planned <= 0:
        raise DragRefused("duration_unreachable", "the planned path has no duration to scale")
    if duration < planned:
        raise DragRefused("duration_unreachable",
                          f"{duration:g} s is shorter than the planned {planned:.3f} s for this distance")
    factor = duration / planned
    widest = max((b.t - a.t for a, b in itertools.pairwise(plan.samples)), default=0.0) or settings.max_gap_s
    first = plan.samples[0]
    samples = [replace(first, t=first.t * factor)]
    for a, b in itertools.pairwise(plan.samples):
        gap = (b.t - a.t) * factor
        pieces = max(1, math.ceil(gap / widest - 1e-9))
        for i in range(1, pieces):
            part = i / pieces
            samples.append(Sample(a.t * factor + gap * part, a.x + (b.x - a.x) * part, a.y + (b.y - a.y) * part))
        samples.append(replace(b, t=b.t * factor))
    return replace(plan, samples=tuple(samples))


async def cmd_drag_points(args: Any) -> int:
    from jevdual import drag as d
    from jevdual.coordination import (
        CoordinationError,
        Coordinator,
        activated,
        conflicts,
        owned_thread,
    )
    from jevdual.pointer_trace import CLOCK, GestureTrace, motion_telemetry, uptime_raw_ns

    start, end = (float(args.x0), float(args.y0)), (float(args.x1), float(args.y1))
    report: dict[str, Any] = {
        "outcome": "refused", "start": list(start), "end": list(end), "pressed": False,
        "pressed_at": None, "pressed_ns": None, "released_at": None, "released_ns": None,
        "clock": CLOCK, "approach_moves": 0, "drags": 0, "escape_sent": False,
        "releases_posted": 0, "stopped_by": None, "claim_kept": None,
    }
    stop: dict[str, str | None] = {"by": None}

    def stopped() -> bool:
        return stop["by"] is not None

    def refused(code: str, reason: str, *, hint: str | None = None) -> int:
        report.update(outcome="refused", code=code, reason=reason, stopped_by=stop["by"])
        if hint:
            report["hint"] = hint
        return _say(report, EXIT_REFUSED, f"not dragged: {code}: {reason}")

    def not_pressed(cause: str, moves: int | None, reason: str = "") -> int:
        """An exit before the press: exit 4 when nothing was posted, 5 when the pointer was moved."""
        if moves == 0:
            return refused(cause.partition(":")[0], reason or f"stopped before anything was posted ({cause})")
        report.update(outcome=f"approach_aborted:{cause}", pointer_after=list(poster.location()),
                      button_up=not poster.left_button_down(), stopped_by=stop["by"])
        if reason:
            report["reason"] = reason
        return _say(report, EXIT_APPROACH,
                    f"not dragged: stopped ({reason or cause}) after "
                    + ("an unknown number of" if moves is None else str(moves))
                    + " moves; the button was never pressed")

    def elsewhere() -> tuple[str, str] | None:
        """A refusal code and reason when either end does not hit the named application; None when both do."""
        for name, point in (("start", start), ("end", end)):
            try:
                hit = app_identity_at(point)
            except Exception as exc:  # noqa: BLE001 - not knowing what is there is not knowing the application is
                return "recipient_unreadable", (f"what is at the {name} point {point[0]:g},{point[1]:g} could not "
                                                f"be read ({type(exc).__name__}: {str(exc)[:80]})")
            if not exclusion_policy.empty:
                try:
                    exclusion_policy.require_allowed(hit, context=f"drag-points {name}")
                except ExcludedTargetRefusal as exc:
                    return "excluded_target", str(exc)
            found = hit.app_name
            if not same_app(found, app):
                return "point_covered", (f"the {name} point {point[0]:g},{point[1]:g} is on {found}, not {app}: "
                                         "a hit test there finds another application")
        return None

    from jevdual.target_exclusion import (
        ExcludedTargetPolicyError,
        ExcludedTargetRefusal,
        TargetIdentity,
        active_exclusion_policy,
        process_identity,
    )

    if getattr(args, "mode", None) != "exclusive_desktop":
        return refused("requires_desktop", "drag-points moves the real pointer and holds its button; "
                       "it needs --mode exclusive_desktop")
    displays = display_bounds()
    for name, point in (("start", start), ("end", end)):
        if not _on_a_display(point, displays):
            return refused("point_off_display", f"the {name} point {point[0]:g},{point[1]:g} is on no display")
    duration = getattr(args, "duration", None)
    if duration is not None:
        duration = float(duration)
        if not math.isfinite(duration) or duration <= 0:
            return refused("duration_invalid", f"{duration:g} is not a number of seconds a drag can take")
        if duration > MAX_DURATION_S:
            return refused("duration_unreachable", f"{duration:g} s is over the {MAX_DURATION_S:g} s this "
                           "command will hold the desktop and the button for")
    base_settings = d.DragSettings()
    raw_timing = getattr(args, "timing", None)
    timing: str | None = None
    if raw_timing is not None:
        cand_timing = str(raw_timing).strip().upper()
        if cand_timing not in d.TIMING_CHOICES:
            return refused(
                "choreography_out_of_range",
                f"--timing must be one of {', '.join(d.TIMING_CHOICES)}, got {raw_timing!r}",
                hint=f"choose --timing from: {', '.join(d.TIMING_CHOICES)}",
            )
        timing = cand_timing

    raw_arc = getattr(args, "arc", "auto")
    arc_auto = raw_arc is None or str(raw_arc).strip().casefold() == "auto"
    explicit_arc: float | None = None
    if not arc_auto:
        try:
            explicit_arc = float(raw_arc)
        except (TypeError, ValueError):
            return refused(
                "choreography_out_of_range",
                f"--arc must be 'auto' or a float in [{d.ARC_MIN:g}, {d.ARC_MAX:g}], got {raw_arc!r}",
                hint=f"pass --arc auto or a number in [{d.ARC_MIN:g}, {d.ARC_MAX:g}]",
            )
        if not math.isfinite(explicit_arc) or not (d.ARC_MIN <= explicit_arc <= d.ARC_MAX):
            return refused(
                "choreography_out_of_range",
                f"--arc {explicit_arc:g} is outside [{d.ARC_MIN:g}, {d.ARC_MAX:g}]",
                hint=f"pass --arc auto or a number in [{d.ARC_MIN:g}, {d.ARC_MAX:g}]",
            )

    press_hold = getattr(args, "press_hold", None)
    if press_hold is not None:
        press_hold = float(press_hold)
        if not math.isfinite(press_hold) or not (d.PRESS_HOLD_MIN_S <= press_hold <= d.PRESS_HOLD_MAX_S):
            return refused(
                "choreography_out_of_range",
                f"--press-hold {press_hold:g} s is outside [{d.PRESS_HOLD_MIN_S:g}, {d.PRESS_HOLD_MAX_S:g}] s",
                hint=f"pass --press-hold between {d.PRESS_HOLD_MIN_S:g} and {d.PRESS_HOLD_MAX_S:g}",
            )
    else:
        press_hold = base_settings.press_hold_s

    settle = getattr(args, "settle", None)
    if settle is not None:
        settle = float(settle)
        if not math.isfinite(settle) or not (d.SETTLE_MIN_S <= settle <= d.SETTLE_MAX_S):
            return refused(
                "choreography_out_of_range",
                f"--settle {settle:g} s is outside [{d.SETTLE_MIN_S:g}, {d.SETTLE_MAX_S:g}] s",
                hint=f"pass --settle between {d.SETTLE_MIN_S:g} and {d.SETTLE_MAX_S:g}",
            )
    else:
        settle = base_settings.settle_s

    arc_candidates = (
        d.mirrored_arcs((base_settings.arc_size, 0.0)) if arc_auto else (explicit_arc,)
    )
    seed = f"drag-points|{start[0]!r},{start[1]!r}|{end[0]!r},{end[1]!r}"
    plan = None
    settings = replace(base_settings, press_hold_s=press_hold, settle_s=settle)
    off_sample: Point | None = None
    chosen_arc = settings.arc_size
    for cand_arc in arc_candidates:
        assert cand_arc is not None
        trial_settings = replace(base_settings, arc_size=cand_arc, press_hold_s=press_hold, settle_s=settle)
        try:
            trial_plan = d.plan_drag(start, end, trial_settings, seed=seed, timing=timing)
            if duration is not None:
                trial_plan = _stretched(trial_plan, duration, trial_settings)
        except d.DragRefused as exc:
            return refused(exc.code, str(exc).split(": ", 1)[-1])
        bad = next(((s.x, s.y) for s in trial_plan.samples if not _on_a_display((s.x, s.y), displays)), None)
        if bad is None:
            plan = trial_plan
            settings = trial_settings
            chosen_arc = cand_arc
            break
        off_sample = bad
    if plan is None:
        assert off_sample is not None
        hint = (
            f"try --arc {-explicit_arc:g} or --arc auto"
            if explicit_arc is not None and explicit_arc != 0.0
            else "choose points whose path stays on active displays"
        )
        return refused(
            "path_off_display",
            f"planned sample {off_sample[0]:g},{off_sample[1]:g} leaves active displays (arc={arc_candidates[-1]:g})",
            hint=hint,
        )
    report.update(
        planned_motion_s=round(plan.samples[-1].t, 4),
        press_hold_s=settings.press_hold_s,
        settle_s=settings.settle_s,
        settings={
            "timing": timing or "STEADY",
            "arc": chosen_arc,
            "arc_mode": "auto" if arc_auto else "explicit",
            "press_hold_s": settings.press_hold_s,
            "settle_s": settings.settle_s,
        },
    )
    warnings = d.plan_warnings(plan)
    if warnings:
        report["plan_warnings"] = warnings

    session_app, owner, reservation, resolved_session, custody_error, trace_context = resolve_session_custody(
        args, default_owner=f"drag-points:{os.getpid()}"
    )
    if resolved_session is not None:
        report["session"] = resolved_session
    if custody_error is not None:
        return refused(*custody_error)
    # one name for both uses: the hit test strips surrounding space, and so must the registry's key
    app = (getattr(args, "app", None) or session_app or "").strip()
    if not app:
        return refused("app_required", "name the application both points are in with --app; the command "
                       "presses only where a hit test finds it")
    try:
        exclusion_policy = active_exclusion_policy(
            args=args, session_record=getattr(trace_context, "excluded_targets", None)
        )
    except ExcludedTargetPolicyError as exc:
        report.update(
            outcome="refused",
            code="excluded_target_policy_invalid",
            reason=str(exc),
            stopped_by=stop["by"],
            hint="fix FOOTWORK_EXCLUDE_* environment variables or --exclude-* flags",
        )
        return _say(report, 2, f"not dragged: excluded_target_policy_invalid: {exc}")
    if not exclusion_policy.empty:
        session_pid = getattr(trace_context, "session_pid", None)
        try:
            req_identity = (
                process_identity(
                    session_pid,
                    app_name=app,
                    include_window_classes=bool(exclusion_policy.wm_classes or exclusion_policy.bundle_ids),
                )
                if isinstance(session_pid, int) and session_pid > 0
                else TargetIdentity(app_name=app)
            )
            exclusion_policy.require_allowed(req_identity, context="drag-points")
        except ExcludedTargetRefusal as exc:
            return refused(
                "excluded_target",
                str(exc),
                hint="choose a non-excluded target application or window",
            )
    resources = app_claim_resources(app)
    report.update(app=app, requested=sorted(resources), claimed=[])
    if reservation:
        report["reservation"] = reservation
    registry = Coordinator()
    if resolved_session is not None:
        scope_error = validate_session_reservation(
            registry, reservation=reservation, owner=owner, app=app, session_app=session_app
        )
        if scope_error is not None:
            return refused(
                *scope_error,
                hint="pass --app matching the reserved session or start a fresh reservation for the target app",
            )
    found_elsewhere = elsewhere()
    if found_elsewhere is not None:
        return refused(*found_elsewhere)
    # the signals are taken before the desktop is, and given back after it: a process ended by one while
    # it held the claim would leave the registry holding the desktop for a button that was never pressed
    loop, handled = asyncio.get_running_loop(), []
    for number in STOP_SIGNALS:
        def told(name: str = number.name) -> None:
            stop["by"] = stop["by"] or name
        try:
            loop.add_signal_handler(number, told)
            handled.append(number)
        except (ValueError, RuntimeError, NotImplementedError) as exc:  # not on the main thread
            for taken in handled:
                loop.remove_signal_handler(taken)
            return refused("no_stop_signals", f"{number.name} cannot be taken here ({type(exc).__name__}): told "
                           "to stop with the button down, the command could not let go of it")
    # ``kept``: the claim is abandoned, not given up. True from the dispatch of the press until the
    # command knows that nothing was pressed or that the button reads up after a posted release
    claim, kept = None, False
    try:
        try:
            # does not wait: a caller mid-film wants the refusal, not a drag that begins half a minute late
            claim = registry.claim(owner, resources, reservation=reservation, timeout=0.0)
            await claim.__aenter__()
            report["claimed"] = sorted(resources)
        except CoordinationError as exc:
            claim = None
            if reservation and "reservation unavailable" in str(exc):
                return refused(
                    "reservation_unavailable",
                    f"session reservation {reservation} is unavailable ({exc})",
                    hint="inspect `footwork control status` or start a fresh reserved session",
                )
            held = registry.status()
            others = [row["resources"] for row in held["requests"] if row["state"] != "waiting"]
            others += [row["resources"] for row in held["reservations"] if row["state"] == "active"]
            if not any(conflicts(["desktop"], other) for other in others):
                return refused("app_busy", f"another owner holds {app} in footwork's registry ({exc})")
            return refused("desktop_busy", f"another owner holds this desktop in footwork's registry ({exc})")
        if stopped():
            return refused("cancelled", f"told to stop ({stop['by']}) before anything was posted")
        from .take_events import coordinate_action

        with activated(claim), coordinate_action(trace_context, "drag-points"):
            poster, clock = d.default_poster(), d.MonotonicClock()
            if poster.left_button_down():
                return refused("button_down", "the left button is already down; a press now would end "
                               "that press, not begin a drag")
            here = poster.location()
            if not _on_a_display(here, displays):
                return refused("point_off_display", f"the pointer is at {here[0]:g},{here[1]:g}, on no display")
            approach_plan = None
            if math.dist(here, start) >= AT_START_PT:
                approach_arcs = (
                    d.mirrored_arcs((settings.arc_size, 0.0)) if arc_auto else (settings.arc_size,)
                )
                off_app: Point | None = None
                for app_arc in approach_arcs:
                    app_settings = replace(settings, arc_size=app_arc)
                    try:
                        cand_app = d.plan_path(here, start, app_settings, seed=seed + "|approach", timing=timing)
                    except d.DragRefused as exc:
                        return refused(exc.code, "the approach: " + str(exc).split(": ", 1)[-1])
                    bad = next(((s.x, s.y) for s in cand_app.samples if not _on_a_display((s.x, s.y), displays)), None)
                    if bad is None:
                        approach_plan = cand_app
                        break
                    off_app = bad
                if approach_plan is None:
                    assert off_app is not None
                    return refused(
                        "path_off_display",
                        f"the approach leaves active displays at {off_app[0]:g},{off_app[1]:g}",
                    )
            report["pointer_before"] = list(here)

            if approach_plan is not None:
                try:
                    approach = await owned_thread(d.play_move, approach_plan, poster, clock, settings,
                                                  cancelled=stopped)
                except Exception as exc:  # noqa: BLE001 - a failed post is reported, with the button never pressed
                    report["error"] = type(exc).__name__
                    return not_pressed(f"error:{type(exc).__name__}", None)
                report["approach_moves"] = approach.posted_drags
                if approach.outcome != "arrived":
                    return not_pressed(approach.outcome.removeprefix("aborted:"), approach.posted_drags)
            if stopped():
                return not_pressed("cancelled", report["approach_moves"])
            # read again where the pointer now is: what was true before the approach may not be now
            found_elsewhere = elsewhere()
            if found_elsewhere is not None:
                return not_pressed(*found_elsewhere[:1], report["approach_moves"], found_elsewhere[1])

            trace = GestureTrace(trace_context, "drag", "drag-points", start, end, plan)
            report["gesture_id"] = trace.gesture_id
            recording = trace.poster(poster)
            result, failure = None, None
            kept = True
            try:
                try:
                    result = await owned_thread(d.play_drag, plan, recording, clock, settings,
                                                cancelled=stopped, trace=trace)
                except BaseException as exc:  # noqa: BLE001 - the button comes first; what must rise is raised below
                    failure = exc
                downs = [post for post in trace.posts if post[4] == "down"]
                # a press whose post raised may have been posted. One refused for ownership was not:
                # the poster checks that before it posts
                unsure = [e for e in trace.errors if e["event"] == "down" and e["error"] != "CoordinationError"]
                if not downs and not unsure:
                    kept = False
                    if failure is not None and not isinstance(failure, (Exception, asyncio.CancelledError)):
                        raise failure
                    if failure is not None and not isinstance(failure, (CoordinationError, asyncio.CancelledError)):
                        report["error"] = type(failure).__name__
                        cause = f"error:{type(failure).__name__}"
                    else:
                        cause = result.outcome.removeprefix("aborted:") if result is not None else "cancelled"
                    code = not_pressed(cause, report["approach_moves"])
                    if isinstance(failure, asyncio.CancelledError):
                        raise failure
                    return code

                def releases() -> list[Any]:
                    return [post for post in trace.posts if post[4] == "up"]

                def read() -> tuple[bool, float | None, str | None]:
                    """A reading that fails is a button not known to be up."""
                    try:
                        return (*_button_up(poster, releases()[-1][1] if releases() else None), None)
                    except Exception as exc:  # noqa: BLE001 - reported; the claim is kept below
                        return False, None, type(exc).__name__

                def pointer() -> list[float] | None:
                    trace.measure_final(poster)
                    loc = trace.record.get("final_location")
                    return list(loc) if isinstance(loc, (list, tuple)) else None

                up, after_ms, unread = read()
                if not releases() or not up:
                    # no release was posted, or one was and the button still reads down: one more, where
                    # the pointer is. A release nothing needed is a smaller thing than a held button
                    extra: dict[str, Any] = {"posted": False}
                    try:
                        at = poster.location()
                        extra["at"] = list(at)
                        recording.up(*at)
                        extra["posted"] = True
                    except Exception as exc:  # noqa: BLE001 - reported; the claim is kept below
                        extra["error"] = type(exc).__name__
                    report["extra_release"] = extra
                    up, after_ms, unread = read()
                posted = releases()
                kept = not up or not posted
                if unread is not None:
                    report["button_read_error"] = unread
                before, wall, after = uptime_raw_ns(), time.time(), uptime_raw_ns()
                if downs:
                    report["pressed_at"], report["pressed_ns"] = [downs[0][2], downs[0][3]], downs[0][0]
                else:
                    report.update(pressed_at=[unsure[0]["x"], unsure[0]["y"]], pressed_ns=unsure[0]["t_ns"],
                                  press_post_failed=True)
                if posted:
                    report["released_at"], report["released_ns"] = [posted[0][2], posted[0][3]], posted[0][0]
                outcome = result.outcome if result is not None else f"error:{type(failure).__name__}"
                report.update(
                    outcome=outcome, pressed=True, releases_posted=len(posted), stopped_by=stop["by"],
                    drags=sum(1 for post in trace.posts if post[4] == "drag"),
                    escape_sent=bool(result is not None and result.escape_sent),
                    max_gap_ms=round(result.max_gap_s * 1000, 2) if result is not None else None,
                    # on the engine's clock, from the last drag post to the release's post
                    release_after_last_drag_ms=(
                        round(result.release_after_last_post_s * 1000, 2)
                        if result is not None and result.release_after_last_post_s is not None else None),
                    pointer_after=pointer(), button_up=up,
                    # from the return of the last release's post to the reading that said the button was up
                    button_up_ms_after_release=after_ms,
                    # one reading of both clocks, so a caller can put the two times beside a wall-clock log
                    clock_pair={"ns": (before + after) // 2, "unix_s": wall},
                )
                if failure is not None:
                    report["error"] = type(failure).__name__
                release_error = getattr(result if result is not None else failure, "release_error", None)
                if release_error:
                    report["release_error"] = release_error
                try:
                    report["motion_telemetry"] = motion_telemetry(
                        trace.posts,
                        lateness_s=(result.lateness_s if result is not None else None),
                        target=(end if outcome == "dropped" else None),
                        final=(report.get("pointer_after") if outcome == "dropped" else None),
                        displays=trace.record.get("displays"),
                        planned=(plan.samples if plan is not None else None),
                        completeness=("post_error_outcome_unknown" if trace.errors else trace.record.get("completeness")),
                        geometry_complete=trace.record.get("geometry_complete"),
                        post_errors=len(trace.errors),
                        outcome_ok=(outcome == "dropped" and not kept and "extra_release" not in report),
                    )
                except Exception as exc:  # noqa: BLE001 - telemetry must never alter command outcome or exit code
                    report["motion_telemetry"] = {"error": type(exc).__name__}
                if kept:
                    claim.abandon()
                    report["claim_kept"] = claim.token
                    code = _say(report, EXIT_HELD,
                                f"drag {outcome}: THE LEFT BUTTON MAY STILL BE DOWN ("
                                + ("no release could be posted" if not posted
                                   else f"the button could not be read ({unread})" if unread is not None
                                   else f"it reads down {BUTTON_UP_WAIT_S * 1000:.0f} ms after {len(posted)} releases")
                                + f"). This desktop stays claimed in footwork's registry. Look at the button, "
                                f"then: footwork control recover {claim.token} --input-cleaned")
                elif outcome == "dropped" and "extra_release" not in report:
                    code = _say(report, 0)
                else:
                    where = f"released at {report['released_at'][0]:.1f},{report['released_at'][1]:.1f}"
                    if outcome != "dropped":
                        where += ", not at the end point"
                    if "extra_release" in report:
                        where += "; a second release was posted before the button read up"
                    code = _say(report, EXIT_ABORTED,
                                f"drag {outcome}: pressed at {start[0]:.1f},{start[1]:.1f}, {where}"
                                + ("; Escape was sent first" if report["escape_sent"] else "")
                                + (f"; stopped by {stop['by']}" if stop["by"] else ""))
                if failure is not None and not isinstance(failure, Exception):
                    raise failure  # a cancellation or an interrupt, after the button and the report
                return code
            finally:
                trace.record["claim_kept"] = bool(kept)
                trace.record["extra_release"] = "extra_release" in report
                trace.finish(poster, report["outcome"] if report["pressed"] else "not_pressed", result)
    finally:
        if claim is not None:
            if kept:
                claim.abandon()  # also when something above raised before it could say so
            await claim.__aexit__(None, None, None)
        for number in handled:
            loop.remove_signal_handler(number)
