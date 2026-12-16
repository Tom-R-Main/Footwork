"""``footwork glide``: smooth, non-button real-pointer choreography across screen waypoints.

Moves the real pointer along smooth curved paths across 1 to 16 screen waypoints with optional dwell
at each stop, never pressing or releasing a mouse button. Claims the desktop and the target
application (including its Linux ``.desktop`` aliases) in the coordination registry, refuses if the
left button is already down, hit-tests every waypoint against ``--app`` before posting and before
each leg, keeps every planned sample on active displays and outside display hot corners (<=8 pt),
and emits per-leg plus aggregate Cinema ``motion_telemetry``.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import sys
from dataclasses import replace
from typing import Any

from jevdual import point_drag
from jevdual.point_drag import (
    EXIT_APPROACH,
    EXIT_REFUSED,
    STOP_SIGNALS,
    Point,
    Rect,
    app_claim_resources,
)

MAX_WAYPOINTS = 16
MAX_TOTAL_DURATION_S = 60.0
DWELL_MIN_S = 0.0
DWELL_MAX_S = 5.0
HOT_CORNER_PT = 8.0
DEFAULT_GLIDE_ARCS: tuple[float, ...] = (0.18, 0.1, 0.05, 0.0)


def _on_a_display(point: Point, displays: list[Rect]) -> bool:
    return any(x <= point[0] < x + w and y <= point[1] < y + h for x, y, w, h in displays)


def _near_hot_corner(point: Point, displays: list[Rect]) -> Point | None:
    for x, y, w, h in displays:
        for corner in ((x, y), (x + w, y), (x, y + h), (x + w, y + h)):
            if math.dist(point, corner) <= HOT_CORNER_PT:
                return corner
    return None


def _say(report: dict[str, Any], code: int, note: str = "") -> int:
    if note:
        print(note, file=sys.stderr)
    print(json.dumps(report))
    return code


def add_parser(sub: Any) -> None:
    gl = sub.add_parser(
        "glide",
        help="smoothly glide the real pointer across 1..16 screen waypoints with no mouse button",
        description="Move the real pointer smoothly through one or more X Y screen waypoints (up to "
        f"{MAX_WAYPOINTS}) with optional dwell at each stop, never pressing a mouse button. Global "
        "screen points, origin top left, every waypoint in the application named with --app. Prints "
        f"one JSON object. Exit 0: arrived at all waypoints. {EXIT_REFUSED}: nothing posted. "
        f"{EXIT_APPROACH}: pointer moved then stopped before finishing.",
    )
    gl.add_argument(
        "coords",
        nargs="+",
        type=float,
        metavar="X_OR_Y",
        help="pairs of screen coordinates: X0 Y0 [X1 Y1 ...] (1 to 16 waypoints)",
    )
    gl.add_argument(
        "--mode",
        default="background_only",
        choices=("background_only", "foreground_permitted", "exclusive_desktop"),
        help="must be exclusive_desktop: the command moves the real pointer",
    )
    gl.add_argument("--owner", help="who the desktop is claimed for in the coordination registry (default: this process)")
    gl.add_argument(
        "--session",
        metavar="DIR",
        help="reuse an active session's coordination owner and reservation token instead of self-blocking",
    )
    gl.add_argument(
        "--app",
        metavar="NAME",
        help="required (unless inferred from --session): the application every waypoint is in. Claimed with the desktop and hit-tested before posting and before each leg",
    )
    gl.add_argument(
        "--timing",
        metavar="PROFILE",
        help="planner timing profile: CALM, DELIBERATE, FITTS, FIXED, NATIVE, RELAXED, STEADY (default: STEADY)",
    )
    gl.add_argument(
        "--arc",
        default="auto",
        metavar="AUTO_OR_FLOAT",
        help="path curvature: 'auto' (tries mirrored arcs) or float in [-0.5, 0.5]",
    )
    gl.add_argument(
        "--dwell",
        type=float,
        default=0.15,
        metavar="SECONDS",
        help=f"pause at each waypoint after arriving, in [{DWELL_MIN_S:g}, {DWELL_MAX_S:g}] s (default: 0.15)",
    )
    gl.add_argument("--record", metavar="FILE", help="append each leg's pointer_gesture/1 record to FILE")
    from jevdual.target_exclusion import add_exclusion_arguments

    add_exclusion_arguments(gl)
    gl.set_defaults(fn=cmd_glide)


def arguments(*argv: str) -> argparse.Namespace:
    """The command's parsed arguments (for callers inside the process and tests)."""
    parser = argparse.ArgumentParser(prog="footwork")
    add_parser(sub := parser.add_subparsers(dest="cmd"))
    del sub
    return parser.parse_args(["glide", *argv])


def _dwell_wait(
    dwell_s: float,
    poster: Any,
    clock: Any,
    stopped: Any,
    expected: Point,
    tolerance: float = 3.0,
) -> str | None:
    """Wait ``dwell_s`` checking signals, ownership cancellation, and foreign input; returns abort cause or None."""
    from jevdual.coordination import cancelled as ownership_cancelled

    if dwell_s <= 0:
        return None
    deadline = clock.now() + dwell_s
    while True:
        if stopped() or ownership_cancelled():
            return "cancelled"
        foreign = poster.foreign_input()
        if foreign is not None:
            return f"pointer_contended:{foreign}"
        loc = poster.location()
        if math.dist(loc, expected) > tolerance:
            return f"pointer_contended:pointer_moved {loc[0]:.1f},{loc[1]:.1f}"
        now = clock.now()
        if now >= deadline:
            return None
        clock.sleep_until(min(deadline, now + 0.01))


async def cmd_glide(args: Any) -> int:
    from jevdual import drag as d
    from jevdual.coordination import CoordinationError, Coordinator, activated, conflicts, owned_thread
    from jevdual.pointer_trace import (
        CLOCK,
        GestureTrace,
        aggregate_motion_telemetry,
        motion_telemetry,
        new_gesture_id,
    )

    raw_coords = list(getattr(args, "coords", []) or [])
    report: dict[str, Any] = {
        "outcome": "refused",
        "clock": CLOCK,
        "waypoints": [],
        "legs": [],
        "moves_posted": 0,
        "stopped_by": None,
    }
    stop: dict[str, str | None] = {"by": None}

    def stopped() -> bool:
        return stop["by"] is not None

    def refused(code: str, reason: str, *, hint: str | None = None) -> int:
        report.update(outcome="refused", code=code, reason=reason, stopped_by=stop["by"])
        if hint:
            report["hint"] = hint
        return _say(report, EXIT_REFUSED, f"not glided: {code}: {reason}")

    def aborted(cause: str, poster: Any, reason: str = "", *, force_moved: bool = False) -> int:
        if report["moves_posted"] == 0 and not force_moved:
            return refused(cause.partition(":")[0], reason or f"stopped before anything was posted ({cause})")
        try:
            report["pointer_after"] = list(poster.location())
        except Exception:  # noqa: BLE001
            report["pointer_after"] = None
        report["motion_telemetry"] = aggregate_motion_telemetry(
            [leg["motion_telemetry"] for leg in report["legs"] if "motion_telemetry" in leg]
        )
        report.update(outcome=f"aborted:{cause}", stopped_by=stop["by"])
        if reason:
            report["reason"] = reason
        return _say(
            report,
            EXIT_APPROACH,
            f"glide stopped ({reason or cause}) after {report['moves_posted']} moves; no mouse button was pressed",
        )

    if getattr(args, "mode", None) != "exclusive_desktop":
        return refused(
            "requires_desktop",
            "glide moves the real pointer; it needs --mode exclusive_desktop",
            hint="pass --mode exclusive_desktop",
        )

    if len(raw_coords) < 2 or len(raw_coords) % 2 != 0:
        return refused(
            "choreography_out_of_range",
            f"glide takes X Y coordinate pairs (1 to {MAX_WAYPOINTS} waypoints), got {len(raw_coords)} numbers",
            hint="pass an even number of X Y coordinates (2 to 32 values)",
        )
    if len(raw_coords) // 2 > MAX_WAYPOINTS:
        return refused(
            "choreography_out_of_range",
            f"glide supports at most {MAX_WAYPOINTS} waypoints, got {len(raw_coords) // 2}",
            hint=f"split into at most {MAX_WAYPOINTS} waypoints per glide",
        )
    waypoints: list[Point] = []
    for i in range(0, len(raw_coords), 2):
        x, y = float(raw_coords[i]), float(raw_coords[i + 1])
        if not (math.isfinite(x) and math.isfinite(y)):
            return refused("choreography_out_of_range", f"waypoint {i // 2} ({x!r}, {y!r}) is not finite")
        waypoints.append((x, y))
    report["waypoints"] = [list(wp) for wp in waypoints]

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

    dwell_s = float(getattr(args, "dwell", 0.15))
    if not math.isfinite(dwell_s) or not (DWELL_MIN_S <= dwell_s <= DWELL_MAX_S):
        return refused(
            "choreography_out_of_range",
            f"--dwell {dwell_s:g} s is outside [{DWELL_MIN_S:g}, {DWELL_MAX_S:g}] s",
            hint=f"pass --dwell between {DWELL_MIN_S:g} and {DWELL_MAX_S:g}",
        )

    report["settings"] = {
        "timing": timing or "STEADY",
        "arc": "auto" if arc_auto else explicit_arc,
        "dwell_s": dwell_s,
    }

    displays = point_drag.display_bounds()
    for idx, wp in enumerate(waypoints):
        if not _on_a_display(wp, displays):
            return refused("point_off_display", f"waypoint {idx} ({wp[0]:g},{wp[1]:g}) is on no display")
        corner = _near_hot_corner(wp, displays)
        if corner is not None:
            return refused(
                "path_hot_corner",
                f"waypoint {idx} ({wp[0]:g},{wp[1]:g}) is within {HOT_CORNER_PT:g} pt of display corner {corner[0]:g},{corner[1]:g}",
                hint="keep waypoints more than 8 pt away from display corners",
            )

    session_app, owner, reservation, resolved_session, custody_error, trace_context = (
        point_drag.resolve_session_custody(args, default_owner=f"glide:{os.getpid()}")
    )
    if resolved_session is not None:
        report["session"] = resolved_session
    if custody_error is not None:
        return refused(*custody_error)

    app = (getattr(args, "app", None) or session_app or "").strip()
    if not app:
        return refused(
            "app_required",
            "name the application every waypoint is in with --app; glide moves only where a hit test finds it",
        )
    from jevdual.target_exclusion import (
        ExcludedTargetPolicyError,
        ExcludedTargetRefusal,
        TargetIdentity,
        active_exclusion_policy,
        process_identity,
    )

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
        return _say(report, 2, f"not glided: excluded_target_policy_invalid: {exc}")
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
            exclusion_policy.require_allowed(req_identity, context="glide")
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
        scope_error = point_drag.validate_session_reservation(
            registry, reservation=reservation, owner=owner, app=app, session_app=session_app
        )
        if scope_error is not None:
            return refused(
                *scope_error,
                hint="pass --app matching the reserved session or start a fresh reservation for the target app",
            )

    def check_waypoint(idx: int, wp: Point) -> tuple[str, str] | None:
        try:
            hit = point_drag.app_identity_at(wp)
        except Exception as exc:  # noqa: BLE001
            return (
                "recipient_unreadable",
                f"what is at waypoint {idx} ({wp[0]:g},{wp[1]:g}) could not be read ({type(exc).__name__}: {str(exc)[:80]})",
            )
        if not exclusion_policy.empty:
            try:
                exclusion_policy.require_allowed(hit, context=f"glide waypoint {idx}")
            except ExcludedTargetRefusal as exc:
                return ("excluded_target", str(exc))
        found = hit.app_name
        if not point_drag.same_app(found, app):
            return (
                "point_covered",
                f"waypoint {idx} ({wp[0]:g},{wp[1]:g}) is on {found}, not {app}: a hit test there finds another application",
            )
        return None

    for idx, wp in enumerate(waypoints):
        bad = check_waypoint(idx, wp)
        if bad is not None:
            return refused(*bad)

    loop, handled = asyncio.get_running_loop(), []
    for number in STOP_SIGNALS:
        def told(name: str = number.name) -> None:
            stop["by"] = stop["by"] or name

        try:
            loop.add_signal_handler(number, told)
            handled.append(number)
        except (ValueError, RuntimeError, NotImplementedError) as exc:
            for taken in handled:
                loop.remove_signal_handler(taken)
            return refused(
                "no_stop_signals",
                f"{number.name} cannot be taken here ({type(exc).__name__})",
            )

    claim = None
    try:
        try:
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

        with activated(claim), coordinate_action(trace_context, "glide"):
            poster, clock = d.default_poster(), d.MonotonicClock()
            poster_cls = type(poster).__name__
            if poster_cls == "WlrVirtualPointerPoster":
                report["button_state_basis"] = "synthetic_only"
            elif poster_cls == "HyprctlFallbackPoster":
                report["button_state_basis"] = "unverified"
            else:
                report["button_state_basis"] = "global_os"
            try:
                btn_down = poster.left_button_down()
            except Exception as exc:  # noqa: BLE001
                return refused(
                    "button_state_unreadable",
                    f"could not read left button state before gliding ({type(exc).__name__}: {str(exc)[:80]})",
                )
            if btn_down:
                return refused(
                    "button_down",
                    "the left button is already down; glide never moves the pointer while a button is held",
                )
            try:
                here = poster.location()
            except Exception as exc:  # noqa: BLE001
                return refused(
                    "pointer_unreadable",
                    f"could not read initial pointer location ({type(exc).__name__}: {str(exc)[:80]})",
                )
            if not _on_a_display(here, displays):
                return refused("point_off_display", f"the pointer is at {here[0]:g},{here[1]:g}, on no display")
            report["pointer_before"] = list(here)

            # Plan every leg upfront before posting a single move so total duration and all paths are admitted atomically.
            arc_candidates = (
                d.mirrored_arcs(DEFAULT_GLIDE_ARCS) if arc_auto else (explicit_arc,)
            )
            planned_legs: list[tuple[Point, Point, Any | None, float | None, Any]] = []
            total_s = 0.0
            warnings: list[str] = []
            cur = here
            for idx, wp in enumerate(waypoints):
                if math.dist(cur, wp) < 1.0:
                    planned_legs.append((cur, wp, None, None, d.DragSettings(arc_size=0.0)))
                    total_s += dwell_s
                    cur = wp
                    continue
                seed = f"glide|{idx}|{cur[0]!r},{cur[1]!r}|{wp[0]!r},{wp[1]!r}"
                admitted_plan = None
                admitted_arc: float | None = None
                admitted_settings = d.DragSettings()
                last_fail: tuple[str, str] | None = None
                for cand_arc in arc_candidates:
                    assert cand_arc is not None
                    trial_settings = replace(d.DragSettings(), arc_size=cand_arc)
                    try:
                        trial_plan = d.plan_path(cur, wp, trial_settings, seed=seed, timing=timing)
                    except d.DragRefused as exc:
                        return refused(exc.code, f"leg {idx}: " + str(exc).split(": ", 1)[-1])
                    off = next(((s.x, s.y) for s in trial_plan.samples if not _on_a_display((s.x, s.y), displays)), None)
                    if off is not None:
                        last_fail = (
                            "path_off_display",
                            f"leg {idx} sample {off[0]:g},{off[1]:g} leaves active displays (arc={cand_arc:g})",
                        )
                        continue
                    hot = next(
                        ((s.x, s.y, corner) for s in trial_plan.samples[1:] if (corner := _near_hot_corner((s.x, s.y), displays)) is not None),
                        None,
                    )
                    if hot is not None:
                        last_fail = (
                            "path_hot_corner",
                            f"leg {idx} sample {hot[0]:g},{hot[1]:g} passes within {HOT_CORNER_PT:g} pt of corner {hot[2][0]:g},{hot[2][1]:g}",
                        )
                        continue
                    admitted_plan = trial_plan
                    admitted_arc = cand_arc
                    admitted_settings = trial_settings
                    break
                if admitted_plan is None:
                    assert last_fail is not None
                    hint = (
                        f"try --arc {-explicit_arc:g} or --arc auto"
                        if explicit_arc is not None and explicit_arc != 0.0
                        else "adjust waypoints away from display edges/corners"
                    )
                    return refused(last_fail[0], last_fail[1], hint=hint)
                for w in d.plan_warnings(admitted_plan):
                    if w not in warnings:
                        warnings.append(w)
                total_s += admitted_plan.samples[-1].t + dwell_s
                planned_legs.append((cur, wp, admitted_plan, admitted_arc, admitted_settings))
                cur = wp

            if total_s > MAX_TOTAL_DURATION_S:
                return refused(
                    "duration_unreachable",
                    f"total planned glide duration {total_s:.2f} s exceeds the {MAX_TOTAL_DURATION_S:g} s limit",
                )
            report["planned_total_s"] = round(total_s, 4)
            if warnings:
                report["plan_warnings"] = warnings

            for idx, (leg_start, leg_end, plan, arc_used, leg_settings) in enumerate(planned_legs):
                if stopped():
                    return aborted("cancelled", poster, f"told to stop ({stop['by']})")
                bad = check_waypoint(idx, leg_end)
                if bad is not None:
                    return aborted(bad[0], poster, bad[1])

                if plan is None:
                    try:
                        loc_now: list[float] | None = list(poster.location())
                    except Exception:  # noqa: BLE001
                        loc_now = None
                    leg_entry: dict[str, Any] = {
                        "leg": idx,
                        "gesture_id": new_gesture_id(),
                        "from": list(leg_start),
                        "to": list(leg_end),
                        "arc": 0.0,
                        "samples": 0,
                        "outcome": "arrived",
                        "motion_telemetry": motion_telemetry(
                            [],
                            lateness_s=[],
                            target=leg_end,
                            final=loc_now,
                            displays=None,
                            planned=None,
                            outcome_ok=True,
                        ),
                    }
                    report["legs"].append(leg_entry)
                else:
                    trace = GestureTrace(
                        trace_context,
                        "glide",
                        f"glide:leg:{idx}",
                        leg_start,
                        leg_end,
                        plan,
                    )
                    recording = trace.poster(poster)
                    leg_extra: dict[str, Any] = {"gesture_id": trace.gesture_id}
                    if plan.provenance is not None:
                        leg_extra["planning"] = plan.provenance
                    result = None
                    try:
                        result = await owned_thread(
                            d.play_move,
                            plan,
                            recording,
                            clock,
                            leg_settings,
                            cancelled=stopped,
                            trace=trace,
                        )
                    except Exception as exc:  # noqa: BLE001
                        finished = trace.finish(poster, f"error:{type(exc).__name__}", result)
                        posted_before_err = sum(1 for p in trace.posts if p[4] == "move")
                        report["moves_posted"] += posted_before_err
                        report["error"] = type(exc).__name__
                        had_post_attempt = posted_before_err > 0 or bool(trace.errors)
                        if had_post_attempt:
                            report["post_error_uncertain"] = True
                        report["legs"].append(
                            {
                                "leg": idx,
                                **leg_extra,
                                "from": list(leg_start),
                                "to": list(leg_end),
                                "arc": arc_used,
                                "samples": len(plan.samples),
                                "posted": posted_before_err,
                                "outcome": f"error:{type(exc).__name__}",
                                "motion_telemetry": {"error": type(exc).__name__},
                            }
                        )
                        return aborted(f"error:{type(exc).__name__}", poster, force_moved=had_post_attempt)
                    finished = trace.finish(poster, result.outcome, result)
                    report["moves_posted"] += result.posted_drags
                    try:
                        telem = motion_telemetry(
                            trace.posts,
                            lateness_s=result.lateness_s,
                            target=(leg_end if result.outcome == "arrived" else None),
                            final=(finished.get("final_location") if result.outcome == "arrived" else None),
                            displays=finished.get("displays"),
                            planned=plan.samples,
                            completeness=finished.get("completeness"),
                            geometry_complete=finished.get("geometry_complete"),
                            post_errors=len(trace.errors),
                            outcome_ok=(result.outcome == "arrived"),
                        )
                    except Exception as exc:  # noqa: BLE001
                        telem = {"error": type(exc).__name__}
                    report["legs"].append(
                        {
                            "leg": idx,
                            **leg_extra,
                            "from": list(leg_start),
                            "to": list(leg_end),
                            "arc": arc_used,
                            "samples": len(plan.samples),
                            "posted": result.posted_drags,
                            "outcome": result.outcome,
                            "motion_telemetry": telem,
                        }
                    )
                    if result.outcome != "arrived":
                        return aborted(result.outcome.removeprefix("aborted:"), poster)

                if dwell_s > 0:
                    dwell_started = clock.now()

                    def dwelt(started: float = dwell_started) -> None:
                        report["legs"][-1]["dwell"] = {"planned_s": dwell_s, "actual_s": clock.now() - started}

                    try:
                        dwell_abort = await owned_thread(_dwell_wait, dwell_s, poster, clock, stopped, leg_end)
                    except Exception as exc:  # noqa: BLE001
                        dwelt()
                        report["error"] = type(exc).__name__
                        return aborted(f"error:{type(exc).__name__}", poster)
                    dwelt()
                    if dwell_abort is not None:
                        return aborted(dwell_abort, poster)

            report["outcome"] = "arrived"
            try:
                report["pointer_after"] = list(poster.location())
            except Exception:  # noqa: BLE001
                report["pointer_after"] = None
            report["motion_telemetry"] = aggregate_motion_telemetry(
                [leg["motion_telemetry"] for leg in report["legs"] if "motion_telemetry" in leg]
            )
            return _say(report, 0)
    finally:
        if claim is not None:
            await claim.__aexit__(None, None, None)
        for number in handled:
            loop.remove_signal_handler(number)
