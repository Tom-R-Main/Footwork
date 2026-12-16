"""Filmed pointer mode: the real pointer travels to each target like a person's before Footwork acts.

A filmed session (``footwork start ... --pointer-motion filmed``, exclusive_desktop only) keeps this state
between commands:

- the scene window's frame and its web content origin, in global screen points;
- a keep-out rectangle no planned path may enter (the product's own cursor is drawn there);
- a rest position for ``footwork park``;
- the last point a gesture ended at, so a pointer that moved between commands ends the take;
- the take latch: once set, every filmed route refuses with ``take_ended`` until a new session starts;
- a performance profile (``jevdual.performance``; ``legacy`` by default) and, optionally, several
  protected regions, a cursor footprint and rest candidates for voluntary parking.

Delivery is unchanged: the approach only moves the pointer, then the existing route acts (an AX press,
CUA's hover, type_text). Contention during an approach is ``jevdual.drag``'s first cut (session counters
and pointer location); the tagged event tap of the pointer-motion plan replaces it later.
"""

from __future__ import annotations

import math
import sys
from dataclasses import asdict, dataclass, field, replace
from typing import Any

from jevdual import performance as perf
from jevdual.coordination import owned_thread

Point = tuple[float, float]
Rect = tuple[float, float, float, float]
#: how far (points) the pointer may sit from the position that was hit-tested on a page target. The
#: proof is of that position and no other, so this is float noise, not a tolerance: nothing moves the
#: pointer between the two reads unless someone does.
HELD_TOLERANCE_PT = 0.01


#: what the page bridge adds to the evidence of a filmed page action that was not refused, for the
#: command to say (``BrowserBridge._incomplete_click`` and ``_after_delivery``). The ``click_`` marks
#: are a click that did not complete: stopped during its hover events, stopped after its press, or
#: interrupted with what was sent unknown. ``focus_not_given`` is a click that completed whose press
#: gave no focus, because the element a press would focus is a container of the control. The other
#: two are what was found when a delivery returned: the pointer, or the scene, elsewhere.
PAGE_MARKS = ("click_stopped_before_press", "click_stopped_after_press", "click_interrupted", "focus_not_given",
              "pointer_left_during_delivery", "scene_changed_during_delivery")


class FilmedRefusal(Exception):
    """A filmed route refused before the action was delivered."""

    def __init__(self, code: str, reason: str) -> None:
        super().__init__(f"{code}: {reason}")
        self.code = code
        self.reason = reason


def _inside(p: Point, r: Rect, inset: float = 0.0) -> bool:
    x, y, w, h = r
    return x + inset <= p[0] <= x + w - inset and y + inset <= p[1] <= y + h - inset


def grow(region: Rect, footprint: Rect | None) -> Rect:
    """The hotspot positions at which a cursor image ``footprint`` touches ``region``.

    ``footprint`` is (dx, dy, w, h): the cursor image's box relative to its hotspot. With no footprint
    the cursor is its hotspot and the region is returned unchanged (Minkowski sum)."""
    if footprint is None:
        return region
    rx, ry, rw, rh = region
    dx, dy, w, h = footprint
    return (rx - dx - w, ry - dy - h, rw + w, rh + h)


def segment_hits_rect(a: Point, b: Point, rect: Rect) -> bool:
    """Whether the segment from ``a`` to ``b`` touches the closed rectangle ``rect`` (Liang-Barsky).

    Boundaries count as touching, as ``_inside`` does for a single point."""
    x, y, w, h = rect
    t0, t1 = 0.0, 1.0
    dx, dy = b[0] - a[0], b[1] - a[1]
    for p, q in ((-dx, a[0] - x), (dx, x + w - a[0]), (-dy, a[1] - y), (dy, y + h - a[1])):
        if p == 0:
            if q < 0:
                return False
            continue
        r = q / p
        if p < 0:
            if r > t1:
                return False
            t0 = max(t0, r)
        else:
            if r < t0:
                return False
            t1 = min(t1, r)
    return t0 <= t1


def first_crossing(points: list[Point], regions: list[Rect]) -> tuple[int, int] | None:
    """(segment index, region index) of the first segment of ``points`` touching a region, else None.
    A single point is checked as a degenerate segment."""
    if len(points) == 1:
        points = [points[0], points[0]]
    for i in range(len(points) - 1):
        for j, region in enumerate(regions):
            if segment_hits_rect(points[i], points[i + 1], region):
                return i, j
    return None


def _rect(value: Any, what: str) -> Rect:
    try:
        x, y, w, h = (float(v) for v in value)
    except (TypeError, ValueError) as exc:
        raise FilmedRefusal("region_invalid", f"{what} {value!r} is not x, y, w, h") from exc
    if not all(math.isfinite(v) for v in (x, y, w, h)) or w <= 0 or h <= 0:
        raise FilmedRefusal("region_invalid", f"{what} {value!r} is not a finite, non-empty rect")
    return (x, y, w, h)


@dataclass
class Filmed:
    window: Rect
    content: Rect
    keep_out: Rect | None = None
    rest: Point | None = None
    margin_pt: float = 4.0
    #: arc sizes tried in order; a path that leaves the window or enters the keep-out takes the next
    arcs: tuple[float, ...] = (0.18, 0.1, 0.05, 0.0)
    timing: str = "DELIBERATE"
    #: a pause on the target after arriving, so the hover state reads before the action
    dwell_s: float = 0.18
    type_delay_ms: int = 65
    continuity_pt: float = 2.0
    take_ended: str | None = None
    last_pointer: Point | None = None
    gestures: list[dict[str, Any]] = field(default_factory=list)
    trace_path: str | None = None
    #: the performance profile's name (``jevdual.performance``); ``legacy`` is the route as it was
    profile: str = perf.DEFAULT_PROFILE
    #: further regions no planned path, nor the cursor image over it, may touch (screen points). Unlike
    #: ``keep_out`` they are checked segment by segment, grown by ``cursor_footprint``
    protected: tuple[Rect, ...] = ()
    #: the cursor image's box relative to its hotspot (dx, dy, w, h); None treats the cursor as a point
    cursor_footprint: Rect | None = None
    #: rest points a voluntary park may choose from, besides ``rest``
    rest_candidates: tuple[Point, ...] = ()
    #: Linux-only recorded scene identity (process start, compositor address, workspace, monitor, layout);
    #: omitted from ``to_record()`` when None so non-Linux records stay unchanged
    linux_scene: dict[str, Any] | None = None
    #: Optional presentation rate for moving approaches. No recorder or display rate is inferred.
    capture_fps: float | None = field(default=None, kw_only=True)

    # ---- persistence

    def to_record(self) -> dict[str, Any]:
        out = asdict(self)
        out["gestures"] = self.gestures[-50:]
        if out.get("linux_scene") is None:
            out.pop("linux_scene", None)
        if self.capture_fps is None:
            out.pop("capture_fps")
        return out

    @classmethod
    def from_record(cls, rec: dict[str, Any]) -> Filmed:
        perf.CaptureDwell.from_record(rec)
        nested = ("protected", "rest_candidates")
        keep_list = ("gestures", "linux_scene")
        fields = {
            k: (
                tuple(tuple(i) for i in v) if k in nested and isinstance(v, list)
                else tuple(v) if isinstance(v, list) and k not in keep_list
                else v
            )
            for k, v in rec.items()
        }
        return cls(**fields)

    # ---- profile

    def performance(self) -> perf.MotionProfile:
        """The take's resolved performance profile."""
        return perf.resolve(self.profile)

    def configure_profile(self, name: str | None, *, capture_fps: float | None = None) -> perf.MotionProfile:
        """Apply the named profile (``jevdual.performance.PROFILE_NAMES``) to this take: its timing, arc
        fallbacks, dwell and typing delay; the rest of it (target bounds, reduced motion, scroll and
        reading pace, voluntary parking) is read from the profile when used. ``None`` is ``legacy``.
        A declared capture rate can extend the approach dwell. Resolve both settings before
        changing anything so that an invalid combination leaves the previous settings intact."""
        profile = perf.resolve(name)
        dwell_s = profile.dwell_s if capture_fps is None else perf.CaptureDwell(profile, capture_fps).planned_s
        self.profile = profile.name
        self.timing = profile.timing
        self.arcs = tuple(profile.arcs)
        self.dwell_s = dwell_s
        self.capture_fps = capture_fps
        self.type_delay_ms = profile.type_delay_ms
        return profile

    def protect(self, *regions: Any) -> None:
        """Add protected regions (screen points, x, y, w, h)."""
        self.protected = tuple(self.protected) + tuple(_rect(r, "protected region") for r in regions)

    def _strict_regions(self) -> list[Rect]:
        """The regions checked segment by segment with the footprint. The legacy keep-out joins them
        only off the legacy profile; on it, it keeps its sample check alone."""
        regions = [tuple(r) for r in self.protected]
        if self.keep_out is not None and self.profile != perf.DEFAULT_PROFILE:
            regions.insert(0, tuple(self.keep_out))
        return regions  # type: ignore[return-value]

    def viewport(self, x: float, y: float) -> Point:
        """A point given in viewport CSS px (100% zoom) as global screen points."""
        return (self.content[0] + x, self.content[1] + y)

    # ---- the latch

    def check(self) -> None:
        if self.take_ended:
            raise FilmedRefusal("take_ended", f"the take ended ({self.take_ended}); start a new take")

    def end_take(self, cause: str) -> None:
        if not self.take_ended:
            self.take_ended = cause

    # ---- planning

    def _admit_position(self, end: Point, target: Rect | None) -> tuple[Rect | None, list[Rect], list[Rect]]:
        profile = self.performance()
        if self.keep_out is not None and _inside(end, self.keep_out):
            raise FilmedRefusal("target_in_keepout", f"{end} is inside the keep-out {self.keep_out}")
        if not _inside(end, self.window, self.margin_pt):
            raise FilmedRefusal(
                "target_outside_window", f"{end} is not inside the scene window {self.window}"
            )
        regions = self._strict_regions()
        grown = [grow(r, self.cursor_footprint) for r in regions]
        for j, region in enumerate(regions):
            if _inside(end, region):
                raise FilmedRefusal("target_in_protected", f"{end} is inside protected region {j} {region}")
            if _inside(end, grown[j]):
                raise FilmedRefusal(
                    "footprint_covers_protected",
                    f"the cursor resting at {end} would cover protected region {j} {region}",
                )
        planned_target = None
        if target is not None and profile.target_aware:
            planned_target = _rect(target, "target bounds")
            if not _inside(end, planned_target):
                raise FilmedRefusal("target_rect_mismatch", f"{end} is not inside the target bounds {planned_target}")
        return planned_target, regions, grown

    def stationary(self, here: Point, end: Point, *, target: Rect | None = None) -> bool:
        """Admit a no-post approach at the measured position, or request a real path.

        A focused field may already be under the pointer. Planning a zero-length
        trajectory can leave a timed pause but no motion samples. Both the requested
        and actual positions must be legal before preflight or execution can stay put.
        """
        if math.dist(here, end) >= 1.0:
            return False
        self._admit_position(end, target)
        if here != end:
            self._admit_position(here, target)
        return True

    def admit(self, start: Point, end: Point, *, planner: Any = None, target: Rect | None = None) -> Any:
        """The first planned path, over the arc fallbacks, that stays in the window and out of the keep-out
        and every protected region.

        ``target`` is the real bounds of what the pointer travels to. It reaches the planner only when
        the take's profile is target-aware; the path still ends exactly on ``end``, the point that was
        hit-tested. The returned plan's ``provenance`` says how it was planned and which arcs were
        refused, and why."""
        from jevdual import drag

        profile = self.performance()
        planned_target, regions, grown = self._admit_position(end, target)
        why = ""
        rejected: list[dict[str, Any]] = []
        tried = drag.mirrored_arcs(self.arcs)
        for arc in tried:
            settings = drag.DragSettings(arc_size=arc)
            try:
                plan = drag.plan_path(start, end, settings, seed="filmed", planner=planner, timing=self.timing,
                                      target=planned_target, reduced_motion=profile.reduced_motion)
            except drag.DragRefused as exc:
                if planned_target is None and not profile.reduced_motion:
                    raise  # the legacy request: unchanged behaviour
                raise FilmedRefusal(exc.code, str(exc).split(": ", 1)[-1]) from exc
            pts = [(s.x, s.y) for s in plan.samples]
            outside = [p for p in pts[1:] if not _inside(p, self.window, self.margin_pt)]
            crossing = [p for p in pts if self.keep_out is not None and _inside(p, self.keep_out)]
            hit = first_crossing(pts, grown) if grown and not outside and not crossing else None
            if not outside and not crossing and hit is None:
                provenance = dict(plan.provenance or {})
                avoided = list(regions)
                if self.keep_out is not None and tuple(self.keep_out) not in avoided:
                    avoided.insert(0, tuple(self.keep_out))
                provenance.update(profile=profile.name, arcs_tried=list(tried[:len(rejected) + 1]),
                                  arcs_rejected=rejected, protected_regions=len(regions),
                                  keep_outs=[list(r) for r in avoided],
                                  arc_admitted=arc,
                                  cursor_footprint=list(self.cursor_footprint) if self.cursor_footprint else None)
                return replace(plan, provenance=provenance)
            if outside:
                why = "leaves the window"
            elif crossing:
                why = f"enters the keep-out at {crossing[0][0]:.0f},{crossing[0][1]:.0f}"
            else:
                assert hit is not None
                a = pts[hit[0]]
                why = f"crosses protected region {hit[1]} {regions[hit[1]]} after {a[0]:.0f},{a[1]:.0f}"
            rejected.append({"arc": arc, "why": why})
        code = ("path_crosses_keepout" if "keep-out" in why
                else "path_crosses_protected" if "protected" in why else "path_outside_window")
        raise FilmedRefusal(code, f"every arc {tried} {why}; route it with footwork park X Y first")

    # ---- moving

    def _continuity(self, here: Point) -> None:
        if self.last_pointer is not None and math.dist(here, self.last_pointer) > self.continuity_pt:
            self.end_take("pointer_moved_idle")
            raise FilmedRefusal(
                "pointer_moved_idle",
                f"the pointer is at {here[0]:.1f},{here[1]:.1f}, not where the last gesture left it "
                f"({self.last_pointer[0]:.1f},{self.last_pointer[1]:.1f}): someone moved it; the take ended",
            )

    def _where(self) -> Point:
        from jevdual import drag

        self.check()
        here = drag.default_poster().location()
        self._continuity(here)
        return here

    async def pointer(self) -> Point:
        """Where the pointer is now, in screen points, as the system reports it. Refuses, ending the
        take, when that is not where the last gesture left it."""
        return await owned_thread(self._where)

    def _hold(self, at: Point | None) -> None:
        here = self._where()
        if at is not None and math.dist(here, at) > HELD_TOLERANCE_PT:
            self.end_take("pointer_moved_idle")
            raise FilmedRefusal(
                "pointer_moved_idle",
                f"the pointer is at {here[0]:.1f},{here[1]:.1f}, not at {at[0]:.1f},{at[1]:.1f} where it was "
                "found on the target: someone moved it; the take ended",
            )

    async def held(self, at: Point | None = None) -> None:
        """Refuse, ending the take, unless the pointer is still where the last gesture left it and,
        with ``at`` (a position ``pointer`` read and the page was asked about), still at that position."""
        await owned_thread(self._hold, at)

    def _check_screen_point_allowed(self, point: Point, *, context: str) -> None:
        from jevdual import point_drag
        from jevdual.target_exclusion import active_exclusion_policy

        effective = active_exclusion_policy()
        attached = getattr(self, "_exclusion_policy", None)
        if attached is not None:
            effective = effective.union(attached)
        if effective.empty:
            return
        try:
            hit = point_drag.app_identity_at(point)
        except Exception as exc:
            raise FilmedRefusal(
                "recipient_unreadable",
                f"could not verify recipient at {point[0]:g},{point[1]:g} against exclusion policy "
                f"({type(exc).__name__}: {str(exc)[:80]})",
            ) from exc
        effective.require_allowed(hit, context=context)

    def _move(self, end: Point, kind: str, label: str, target: Rect | None = None,
              plan: Any = None) -> dict[str, Any]:
        from jevdual import drag
        from jevdual.pointer_trace import new_gesture_id

        self.check()
        self._check_screen_point_allowed(end, context=kind)
        capture = perf.CaptureDwell.from_record(vars(self)) if self.capture_fps is not None else None
        poster, clock = drag.default_poster(), drag.MonotonicClock()
        here = poster.location()
        self._continuity(here)
        gesture_id = new_gesture_id()
        record: dict[str, Any] = {"kind": kind, "label": label, "from": here, "to": end, "gesture_id": gesture_id}
        if target is not None:
            record["target_rect"] = list(target)
        stationary = self.stationary(here, end, target=target)
        if not stationary:
            if plan is None or tuple(plan.start) != tuple(here) or tuple(plan.end) != tuple(end):
                # the legacy call shape when the profile does not use the target's bounds
                aware = target is not None and self.performance().target_aware
                plan = self.admit(here, end, target=target) if aware else self.admit(here, end)
            if getattr(plan, "provenance", None) is not None:
                record["planning"] = plan.provenance
            from jevdual.pointer_trace import GestureTrace

            trace = GestureTrace(self, kind, label, here, end, plan, gesture_id=gesture_id) if self.trace_path else None
            if trace and target is not None:
                trace.record["target_rect"] = list(target)
            result = None
            try:
                result = drag.play_move(plan, trace.poster(poster) if trace else poster, clock,
                                        drag.DragSettings(arc_size=0.0), trace=trace)
            except BaseException:
                if trace is not None:
                    trace.finish(poster, "exception", result)
                raise
            record.update(
                samples=len(plan.samples),
                duration_s=plan.samples[-1].t,
                posted=result.posted_drags,
                max_gap_ms=round(result.max_gap_s * 1000, 1),
                stall_gap_ms=(round(result.stall_gap_s * 1000, 1) if result.stall_gap_s is not None else None),
                max_post_ms=round(result.max_post_s * 1000, 1),
                max_ack_ms=round(result.max_ack_s * 1000, 1),
                outcome=result.outcome,
            )
            if result.outcome != "arrived":
                if trace is not None:
                    finished = trace.finish(poster, result.outcome, result)
                    try:
                        from jevdual.pointer_trace import motion_telemetry

                        record["motion_telemetry"] = motion_telemetry(
                            trace.posts,
                            lateness_s=result.lateness_s,
                            target=None,
                            final=None,
                            displays=finished.get("displays"),
                            planned=plan.samples,
                            completeness=finished.get("completeness"),
                            geometry_complete=finished.get("geometry_complete"),
                            post_errors=len(trace.errors),
                            outcome_ok=False,
                        )
                    except Exception as exc:  # noqa: BLE001 - telemetry must not alter outcome
                        record["motion_telemetry"] = {"error": type(exc).__name__}
                self.end_take(result.outcome.removeprefix("aborted:"))
                self.last_pointer = None
                self.gestures.append(record)
                raise FilmedRefusal(
                    "pointer_contended",
                    f"the approach {result.outcome} after {result.posted_drags} pointer events; the take ended",
                )
            from .pointer_trace import uptime_raw_ns

            dwell_s = self.dwell_s
            if capture and (kind != "approach" or not result.posted_drags):
                # A park or a path with no move posts keeps the ordinary profile pause.
                dwell_s = capture.profile.dwell_s
                capture = None
            dwell_ns = uptime_raw_ns()
            dwell_started = clock.now()
            dwell_end = dwell_started + dwell_s
            dwell_outcome = result.outcome
            finished_trace = None
            try:
                clock.sleep_until(dwell_end)
            except BaseException:
                dwell_outcome = "exception:dwell"
                raise
            finally:
                try:
                    actual = clock.now() - dwell_started
                except BaseException:  # noqa: BLE001 - a measurement must not mask the outcome
                    actual = None
                record["dwell"] = {"planned_s": dwell_s, "actual_s": actual}
                if capture:
                    record["dwell"].update(capture.metadata())
                if trace is not None:
                    if trace.action is not None:
                        record["dwell"].update(start_ns=dwell_ns, end_ns=uptime_raw_ns())
                    trace.record["dwell"] = record["dwell"]
                    finished_trace = trace.finish(poster, dwell_outcome, result)
            if trace is not None and finished_trace is not None:
                try:
                    from jevdual.pointer_trace import motion_telemetry

                    record["motion_telemetry"] = motion_telemetry(
                        trace.posts,
                        lateness_s=result.lateness_s,
                        target=end,
                        final=finished_trace.get("final_location"),
                        displays=finished_trace.get("displays"),
                        planned=plan.samples,
                        completeness=finished_trace.get("completeness"),
                        geometry_complete=finished_trace.get("geometry_complete"),
                        post_errors=len(trace.errors),
                        outcome_ok=(dwell_outcome == "arrived"),
                    )
                except Exception as exc:  # noqa: BLE001 - telemetry must not alter outcome
                    record["motion_telemetry"] = {"error": type(exc).__name__}
        else:
            if self.trace_path:
                from jevdual.pointer_trace import GestureTrace, motion_telemetry

                zero_trace = GestureTrace(self, kind, label, here, end, gesture_id=gesture_id)
                if target is not None:
                    zero_trace.record["target_rect"] = list(target)
                zero_trace.record["clock_mapping_uncertainty_ns"] = 0
                finished_trace = zero_trace.finish(poster, "arrived")
                try:
                    record["motion_telemetry"] = motion_telemetry(
                        [],
                        lateness_s=[],
                        target=end,
                        final=finished_trace.get("final_location"),
                        displays=finished_trace.get("displays"),
                        planned=None,
                        completeness=finished_trace.get("completeness"),
                        geometry_complete=finished_trace.get("geometry_complete"),
                        post_errors=0,
                        outcome_ok=True,
                    )
                except Exception as exc:  # noqa: BLE001
                    record["motion_telemetry"] = {"error": type(exc).__name__}
            record.update(samples=0, outcome="arrived")
        self.last_pointer = here if stationary else end
        self.gestures.append(record)
        return record

    async def approach(self, frame: Rect, label: str, *, at: Point | None = None) -> dict[str, Any]:
        """Travel to the centre or an independently hit-tested interior point, retaining the actual bounds."""
        x, y, w, h = frame
        end = (x + w / 2, y + h / 2) if at is None else at
        if at is not None and (not self.performance().target_aware or not _inside(at, frame, 1.0)):
            raise FilmedRefusal("target_rect_mismatch", "the requested alternative must be inside its target")
        return await owned_thread(self._move, end, "approach", label, tuple(frame))

    def place(self, point: Point | None = None) -> dict[str, Any]:
        """Setup only, off camera: put the pointer at ``point`` (or the rest position) in one move,
        with no path admission, and make it the take's continuity reference."""
        from jevdual import drag

        self.check()
        target = point if point is not None else self.rest
        if target is None:
            raise FilmedRefusal("rest_unset", "no rest position; start the take with --rest X,Y")
        self._check_screen_point_allowed(target, context="place")
        poster = drag.default_poster()
        here = poster.location()
        from jevdual.pointer_trace import GestureTrace, new_gesture_id

        gesture_id = new_gesture_id()
        trace = GestureTrace(self, "place", "setup", here, target, gesture_id=gesture_id) if self.trace_path else None
        if trace is not None:
            trace.record["clock_mapping_uncertainty_ns"] = 0
        outcome = "exception"
        finished_trace = None
        try:
            (trace.poster(poster) if trace else poster).move(*target)
            outcome = "arrived"
        finally:
            if trace is not None:
                finished_trace = trace.finish(poster, outcome)
        self.last_pointer = target
        record: dict[str, Any] = {
            "kind": "place",
            "label": "setup",
            "from": here,
            "to": target,
            "samples": 1,
            "outcome": "arrived",
            "gesture_id": gesture_id,
        }
        if trace is not None and finished_trace is not None:
            try:
                from jevdual.pointer_trace import motion_telemetry

                record["motion_telemetry"] = motion_telemetry(
                    trace.posts,
                    lateness_s=[],
                    target=target,
                    final=finished_trace.get("final_location"),
                    displays=finished_trace.get("displays"),
                    planned=None,
                    completeness=finished_trace.get("completeness"),
                    geometry_complete=finished_trace.get("geometry_complete"),
                    post_errors=len(trace.errors),
                    outcome_ok=True,
                )
            except Exception as exc:  # noqa: BLE001 - telemetry must not alter outcome
                record["motion_telemetry"] = {"error": type(exc).__name__}
        self.gestures.append(record)
        return record

    async def park(self, point: Point | None = None) -> dict[str, Any]:
        """Travel to ``point`` (screen points), or to the rest position."""
        target = point if point is not None else self.rest
        if target is None:
            raise FilmedRefusal("rest_unset", "no rest position; start the take with --rest X,Y")
        return await owned_thread(self._move, target, "park", "rest" if point is None else "waypoint")

    # ---- voluntary parking

    def _voluntary_park(self, result: Rect | None, candidates: Any, force: bool) -> dict[str, Any]:
        decision: dict[str, Any] = {"kind": "voluntary_park", "moved": False, "profile": self.profile,
                                    "result_rect": list(result) if result is not None else None,
                                    "rejected": []}
        if not force and not self.performance().voluntary_park:
            return {**decision, "reason": "profile_disabled"}
        if self.take_ended:
            return {**decision, "reason": "take_ended"}
        if result is None:
            return {**decision, "reason": "no_result_rect"}
        result = _rect(result, "result bounds")
        here = self._where()  # refuses, ending the take, when someone moved the pointer
        decision["from"] = list(here)
        covering = grow(result, self.cursor_footprint)
        if not _inside(here, covering):
            return {**decision, "reason": "result_clear"}
        pool: list[Point] = []
        for c in (candidates if candidates is not None else (*self.rest_candidates, self.rest)):
            if c is not None and tuple(c) not in pool:
                pool.append((float(c[0]), float(c[1])))
        if not pool:
            return {**decision, "reason": "no_rest_candidates"}
        regions = [grow(r, self.cursor_footprint) for r in self._strict_regions()]
        for c in sorted(pool, key=lambda p: math.dist(here, p)):
            why: str | None = None
            if _inside(c, covering):
                why = "covers_result"
            elif any(_inside(c, r) for r in regions):
                why = "covers_protected"
            else:
                from jevdual import drag
                from jevdual.target_exclusion import ExcludedTargetRefusal

                try:
                    self._check_screen_point_allowed(c, context="voluntary_park")
                    if self.stationary(here, c):
                        why = "covers_result"  # the pointer would stay where it is
                        plan = None
                    else:
                        plan = self.admit(here, c)
                except (ExcludedTargetRefusal, FilmedRefusal, drag.DragRefused) as refusal:
                    why = refusal.code
                else:
                    if plan is not None:
                        pts = [(s.x, s.y) for s in plan.samples]
                        left = next((i for i, p in enumerate(pts) if not _inside(p, covering)), None)
                        if left is None or first_crossing(pts[left:], [covering]) is not None:
                            why = "path_reenters_result"
            if why is not None:
                decision["rejected"].append({"to": list(c), "why": why})
                continue
            record = self._move(c, "park", "voluntary", plan=plan)
            return {**decision, "moved": True, "reason": "parked", "to": list(c),
                    "gesture_id": record.get("gesture_id"), "gesture": record}
        return {**decision, "reason": "no_admissible_rest"}

    async def voluntary_park(self, result: Rect | None, *, hover_dependent: bool = False,
                             candidates: Any = None, force: bool = False) -> dict[str, Any]:
        """After an action, move the pointer off its result to a rest candidate, when that is safe.

        ``result`` is the result's bounds (screen points). Nothing moves when the action's result
        depends on the hover (a tooltip, a hover menu; checked before the pointer is even read), when
        the profile does not park (unless ``force``), when the cursor is not over the result, or when no
        candidate is admitted. A candidate is refused when the cursor resting there would cover the
        result or a protected region, when its path is not admitted, or when its path leaves the result
        and comes back. Candidates are ``candidates`` or ``rest_candidates`` then ``rest``, nearest
        first. Returns a JSON-safe decision with ``moved``, ``reason``, the refused candidates and, after
        a move, its ``gesture_id``."""
        if hover_dependent:
            return {"kind": "voluntary_park", "moved": False, "profile": self.profile,
                    "result_rect": list(result) if result is not None else None, "rejected": [],
                    "reason": "hover_dependency"}
        return await owned_thread(self._voluntary_park, result, candidates, force)

    async def observe_sdk(self, kind: str, label: str, target: Point | None, call: Any) -> Any:
        """Report opaque SDK input honestly; the SDK does not expose its posted samples."""
        from jevdual import drag
        from jevdual.pointer_trace import GestureTrace, uptime_raw_ns

        poster = drag.default_poster()
        trace = GestureTrace(self, kind, label, poster.location(), target,
                             completeness="unavailable_sdk_samples")
        trace.record['planned_samples'] = None
        trace.record['posted_samples'] = None
        trace.record['call_started_ns'] = uptime_raw_ns()
        outcome = 'exception'
        try:
            result = await call()
            outcome = 'sdk_returned'
            return result
        finally:
            trace.record['call_returned_ns'] = uptime_raw_ns()
            trace.finish(poster, outcome)


#: how far (points) a browser take's window or web area may sit from where the take recorded it. Page
#: positions are mapped to the screen from the recorded origin, so any real displacement is a refusal;
#: this is float noise only.
SCENE_TOLERANCE_PT = 0.01


def browser_scene_change(
    pid: int, window_id: int, filmed: Filmed, url: str | None, point: Point | None = None, *,
    delivered: bool = False,
) -> str | None:
    """Why a browser take's recorded scene no longer holds, or None when it does.

    A page position maps to a screen point only while the scene is the one the take recorded: the
    browser is the frontmost application, the scene window is its main window and where it was, the
    window's web area is where it was, and that web area shows the session's page (compared without
    the fragment). With ``point`` (screen points, where the pointer is), a system-wide hit test there
    must also land inside a web area of the scene window: page hit-testing cannot see a native surface
    lying over the page. Read through the accessibility interface; nothing is changed.

    ``delivered`` is the reading for after a page action has been delivered. It asks where the scene
    window and its web area are, which is what maps a page position to the screen, and, with ``point``,
    whether the page is still what the system finds under the pointer. It does not ask for the
    address, the main window or the frontmost application: the action's own effects may change those,
    and they do not say where the page was when the action went. Something that is not the page under
    the pointer is reported even though the action itself may have put it there: the reader cannot
    tell that from a surface that was over the pointer when the action went."""
    if sys.platform == "linux":
        from jevdual.linux_filmed import linux_filmed_scene_change

        return linux_filmed_scene_change(
            pid,
            window_id,
            filmed,
            mode="browser",
            url=url,
            point=point,
            delivered=delivered,
        )

    from jevdual import ax, posture

    if not delivered and (front := posture.frontmost_pid()) != pid:
        return f"the browser (pid {pid}) is not the frontmost application (pid {front} is)"
    try:
        win = ax.window_element(pid, window_id)
        window, main, area = ax.frame_of(win), ax.is_main(win), ax.web_area(win)
    except ax.AXError as exc:
        return f"the scene window could not be read ({exc})"

    def off(frame: Any, recorded: Rect) -> bool:
        return any(abs(a - b) > SCENE_TOLERANCE_PT
                   for a, b in zip((frame.x, frame.y, frame.w, frame.h), recorded, strict=True))

    def spot(frame: Any) -> str:
        return f"{frame.w:.0f}x{frame.h:.0f} at {frame.x:.1f},{frame.y:.1f}"

    def recorded(rect: Rect) -> str:
        return f"{rect[2]:.0f}x{rect[3]:.0f} at {rect[0]:.1f},{rect[1]:.1f}"

    if main is not True and not delivered:
        return "the scene window is not the browser's main window"
    if window is None or off(window, filmed.window):
        return (f"the scene window is {spot(window) if window else 'without a frame'}; "
                f"the take recorded {recorded(filmed.window)}")
    if area is None or area[0] is None:
        return "the scene window shows no web area"
    if off(area[0], filmed.content):
        return f"the page area is {spot(area[0])}; the take recorded {recorded(filmed.content)}"
    if not delivered and (not url or not area[1] or area[1].split("#", 1)[0] != url.split("#", 1)[0]):
        return f"the window shows {(area[1] or 'no address')[:120]!r}, not the session's page {(url or '')[:120]!r}"
    if point is not None:
        try:
            over = ax.web_area_at(point[0], point[1])
        except ax.AXError as exc:
            return f"what is under the pointer could not be read ({exc})"
        if over != (window_id, True):
            return (f"the pointer at {point[0]:.1f},{point[1]:.1f} is not over the page of the scene window "
                    + ("(another window is there)" if over[0] not in (None, window_id)
                       else "(something that is not the page is there)"))
    return None
