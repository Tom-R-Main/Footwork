"""Post-boundary evidence for filmed pointer moves; never an OS-delivery receipt."""
from __future__ import annotations

import itertools
import json
import math
import sys
import time
import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import Any

#: macOS raw uptime (the mach_absolute_time epoch); Linux uses CLOCK_MONOTONIC ns (timebase 1/1)
#: matching Linux capture-helper (CaptureRecord, frames.json, page-clock, spa_meta_header.pts).
CLOCK = (
    "CLOCK_UPTIME_RAW"
    if sys.platform == "darwin" and hasattr(time, "CLOCK_UPTIME_RAW")
    else "CLOCK_MONOTONIC"
)


def uptime_raw_ns() -> int:
    """Monotonic timestamp in nanoseconds on the clock named by ``CLOCK``."""
    return time.clock_gettime_ns(getattr(time, CLOCK))


def _coordinate_space() -> dict[str, str]:
    if sys.platform == "linux":
        return {'coordinates': 'compositor_logical', 'origin': 'top_left', 'unit': 'logical_px'}
    return {'coordinates': 'global_screen_points', 'origin': 'top_left', 'unit': 'pt'}


def display_geometry() -> list[dict[str, Any]]:
    """Read each active display's logical bounds and backing scale."""
    if sys.platform == "linux":
        from jevdual.linux_pointer import linux_display_geometry

        return linux_display_geometry()
    if sys.platform != "darwin":
        raise RuntimeError(f"display geometry unavailable on platform {sys.platform!r}")
    import AppKit
    import Quartz

    displays = []
    for screen in AppKit.NSScreen.screens():
        identifier = int(screen.deviceDescription()['NSScreenNumber'])
        bounds = Quartz.CGDisplayBounds(identifier)
        displays.append({'id': identifier, 'bounds': [bounds.origin.x, bounds.origin.y,
                                                    bounds.size.width, bounds.size.height],
                         'backing_scale': float(screen.backingScaleFactor())})
    return displays


def new_gesture_id() -> str:
    """A fresh per-gesture identifier (UUID4, canonical text form)."""
    return str(uuid.uuid4())


class GestureTrace:
    """Accumulate small timestamp tuples during posts; encode/write only after playback.

    Every record carries ``gesture_id``, a UUID4 unique to the gesture, so a session's own log and a
    timeline can name the same gesture. ``planning`` is the plan's provenance (``DragPlan.provenance``)
    when a planned path was given. Both are additive keys of ``pointer_gesture/1``."""

    def __init__(self, filmed: Any, kind: str, label: str, start: Any, target: Any,
                 plan: Any = None, *, completeness: str = 'complete', gesture_id: str | None = None) -> None:
        self.path = filmed.trace_path
        self.plan = plan
        self.gesture_id = gesture_id or new_gesture_id()
        self.posts: list[tuple[int, int, float, float, str]] = []
        self.errors: list[dict[str, Any]] = []
        started_ns = uptime_raw_ns()
        self.record: dict[str, Any] = {
            'schema': 'pointer_gesture/1', 'gesture_id': self.gesture_id, 'clock': CLOCK,
            'timestamp_unit': 'ns', 'kind': kind, 'label': label,
            'start': list(start), 'requested_target': list(target) if target is not None else None,
            'recording_started_ns': started_ns, 't0_ns': None, 'playback_started_ns': None,
            'planned_samples': [], 'posted_samples': [],
            'final_location': None, 'outcome': 'exception', 'completeness': completeness,
            'space': _coordinate_space(),
            'window_origin': list(filmed.window[:2]), 'content_origin': list(filmed.content[:2]),
            'displays': [], 'backing_scale': None,
            'posted_basis': 'poster_call_entry; post_returned_ns bounds the call; not OS delivery',
        }
        from .take_events import active

        self.action = active()
        if self.action is not None:
            self.record.update(action_id=self.action.id, take=self.action.take["id"], label=self.action.target)
        provenance = getattr(plan, 'provenance', None)
        if provenance is not None:
            self.record['planning'] = dict(provenance)
        try:
            self.record['displays'] = display_geometry()
            self.record['backing_scale'] = self.scale_at(target if target is not None else start)
            if self.record['backing_scale'] is None:
                self.record['geometry_complete'] = False
            else:
                self.record['geometry_complete'] = True
        except Exception as exc:  # noqa: BLE001 - metadata must not change pointer outcomes
            self.record['metadata_error'] = type(exc).__name__
            self.record['geometry_complete'] = False

    def scale_at(self, point: Any) -> float | None:
        for display in self.record['displays']:
            x, y, w, h = display['bounds']
            if x <= point[0] < x + w and y <= point[1] < y + h:
                return display['backing_scale']
        return None

    def started(self, scheduler_t0: float, clock: Any) -> None:
        before = uptime_raw_ns()
        scheduler_now = clock.now()
        after = uptime_raw_ns()
        self.record['t0_ns'] = (before + after) // 2 + round((scheduler_t0 - scheduler_now) * 1e9)
        self.record['clock_mapping_uncertainty_ns'] = after - before
        if self.record['playback_started_ns'] is None:
            self.record['playback_started_ns'] = self.record['t0_ns']

    def post(self, event: str, x: float, y: float, call: Any) -> Any:
        began = uptime_raw_ns()
        if self.record['playback_started_ns'] is None:
            self.record['playback_started_ns'] = began
        if self.record['t0_ns'] is None:
            self.record['t0_ns'] = began
        try:
            result = call()
        except BaseException as exc:
            self.errors.append({'t_ns': began, 'x': x, 'y': y,
                                'event': event, 'error': type(exc).__name__})
            raise
        self.posts.append((began, uptime_raw_ns(), x, y, event))
        return result

    def poster(self, poster: Any) -> Any:
        trace = self
        if hasattr(poster, "record_posts"):
            poster.record_posts(self)
            self.record['posted_basis'] = getattr(
                poster, "posted_basis", 'CGEventPost call entry/return; not OS delivery'
            )
            return poster

        class RecordingPoster:
            def __getattr__(self, key: str) -> Any:
                method = getattr(poster, key)
                if key not in ('move', 'drag', 'down', 'up'):
                    return method

                def post(x: float, y: float) -> Any:
                    return trace.post(key, x, y, lambda: method(x, y))
                return post
        return RecordingPoster()

    def measure_final(self, poster: Any) -> None:
        try:
            self.record['final_location'] = list(poster.location())
            self.record['final_measured_ns'] = uptime_raw_ns()
        except Exception as exc:  # noqa: BLE001 - preserve the original input outcome
            self.record['final_measurement_error'] = type(exc).__name__

    def finish(self, poster: Any, outcome: str, result: Any = None) -> dict[str, Any]:
        self.record['outcome'] = outcome
        if 'final_measured_ns' not in self.record and 'final_measurement_error' not in self.record:
            self.measure_final(poster)
        if self.plan is not None and self.record['t0_ns'] is not None:  # no t0: stopped before any post
            self.record['planned_samples'] = [
                {'t_ns': self.record['t0_ns'] + round(s.t * 1e9), 'x': s.x, 'y': s.y}
                for s in self.plan.samples]
        self.record['posted_samples'] = None if self.record['completeness'] == 'unavailable_sdk_samples' else [
            {'t_ns': began, 'post_returned_ns': ended, 'x': x, 'y': y, 'event': event,
             'backing_scale': self.scale_at((x, y))}
            for began, ended, x, y, event in self.posts]
        if self.errors:
            self.record['post_errors'] = self.errors
            self.record['completeness'] = 'post_error_outcome_unknown'
        if result is not None:
            self.record.update(posted=result.posted_drags, max_gap_s=result.max_gap_s,
                               lateness_s=result.lateness_s, causes=result.causes)
        if self.path and self.action is not None:
            from .take_events import _append

            try:
                path = Path(self.path)
                if path != self.action.path / "pointer-gestures.jsonl":
                    self.action.failed = True
                else:
                    _append(path, [self.record], create=not path.exists())
                    self.action.gesture(self.record)
            except Exception:  # noqa: BLE001 - finish button release before reporting an evidence fault
                self.action.failed = True
        elif self.path:
            try:
                with Path(self.path).open('a') as stream:
                    stream.write(json.dumps(self.record, separators=(',', ':')) + '\n')
            except OSError as exc:
                print(f'pointer recording failed: {type(exc).__name__}: {self.path}', file=sys.stderr)
        return self.record


def _nearest_rank_percentile(values: Sequence[float], pct: float) -> float:
    ordered = sorted(values)
    idx = max(0, min(len(ordered) - 1, math.ceil(pct * len(ordered)) - 1))
    return ordered[idx]


def _display_for_point(x: float, y: float, displays: Sequence[dict[str, Any]]) -> Any:
    for idx, display in enumerate(displays):
        bounds = display.get("bounds")
        if not bounds or len(bounds) < 4:
            continue
        bx, by, bw, bh = bounds[0], bounds[1], bounds[2], bounds[3]
        if bx <= x < bx + bw and by <= y < by + bh:
            return display.get("id", idx)
    return None


def _normalize_motion_points(posts: Sequence[Any]) -> list[tuple[int, float, float]]:
    pts: list[tuple[int, float, float]] = []
    for item in posts:
        if isinstance(item, dict):
            event = item.get("event")
            if event not in ("move", "drag"):
                continue
            t_ns = item.get("t_ns")
            x, y = item.get("x"), item.get("y")
            if t_ns is not None and x is not None and y is not None:
                pts.append((int(t_ns), float(x), float(y)))
        elif isinstance(item, (tuple, list)) and len(item) >= 5:
            began, _ended, x, y, event = item[0], item[1], item[2], item[3], item[4]
            if event in ("move", "drag"):
                pts.append((int(began), float(x), float(y)))
    return pts


def _normalize_planned_points(planned: Sequence[Any] | None) -> list[tuple[int, float, float]]:
    if not planned:
        return []
    pts: list[tuple[int, float, float]] = []
    for item in planned:
        if isinstance(item, dict):
            t_ns = item.get("t_ns")
            x, y = item.get("x"), item.get("y")
            if t_ns is not None and x is not None and y is not None:
                pts.append((int(t_ns), float(x), float(y)))
        elif hasattr(item, "t") and hasattr(item, "x") and hasattr(item, "y"):
            pts.append((round(float(item.t) * 1e9), float(item.x), float(item.y)))
    return pts


def _seam_metrics(
    pts: Sequence[tuple[int, float, float]], displays: Sequence[dict[str, Any]] | None
) -> tuple[bool, float | None, float | None]:
    """Detect display-seam crossings and compute worst extrapolated jump (pt) and 50 ms velocity ratio.

    Returns raw (unrounded) floats so gate comparisons never suffer rounding slack.
    Requires >= 40 ms of real motion coverage on BOTH sides of a crossing before reporting a 50 ms
    velocity ratio; when a crossing occurs on the very first segment (``i == 0``), ``seam_jump_pt``
    is ``None`` (unmeasurable) rather than ``0.0``.
    """
    if not displays or len(pts) < 2:
        return False, None, None
    window_ns = 50_000_000
    min_window_ns = 40_000_000
    crossed = False
    max_jump: float | None = None
    worst_ratio: float | None = None
    worst_dev = -1.0
    for i in range(len(pts) - 1):
        t_a, ax, ay = pts[i]
        t_b, bx, by = pts[i + 1]
        d_a = _display_for_point(ax, ay, displays)
        d_b = _display_for_point(bx, by, displays)
        if d_a is None or d_b is None or d_a == d_b:
            continue
        crossed = True
        step_ab = math.dist((ax, ay), (bx, by))
        jump: float | None = None
        if i >= 1:
            _t_prev, px, py = pts[i - 1]
            dt_cur = t_b - t_a
            # Estimate pre-seam velocity over a smoothed pre-seam window (up to 50 ms on the same
            # display), falling back to the immediately preceding segment only when shorter.
            k = i - 1
            for j in range(i - 1, -1, -1):
                if _display_for_point(pts[j][1], pts[j][2], displays) != d_a:
                    break
                k = j
                if t_a - pts[j][0] >= window_ns:
                    break
            t_k, kx, ky = pts[k]
            dt_win = t_a - t_k
            n_steps = i - k
            if dt_win > 0 and dt_cur >= 0:
                vx = (ax - kx) / dt_win
                vy = (ay - ky) / dt_win
                ex = ax + vx * dt_cur
                ey = ay + vy * dt_cur
                jump_time = math.dist((bx, by), (ex, ey))
                # Only allow spatial step continuity against the smoothed pre-seam window
                # when the seam interval itself exhibits timing jitter (e.g. OS wakeup
                # compression/stretch). On steady cadences, jump_time applies strictly so
                # multi-step coordinate discontinuities cannot mask themselves.
                dt_avg = dt_win / n_steps if n_steps > 0 else 0.0
                dt_jittered = dt_avg > 0 and (dt_cur < 0.75 * dt_avg or dt_cur > 1.35 * dt_avg)
                if dt_jittered and n_steps > 0:
                    avg_step_x = (ax - kx) / n_steps
                    avg_step_y = (ay - ky) / n_steps
                    jump_spatial = math.dist((bx, by), (ax + avg_step_x, ay + avg_step_y))
                    jump = min(jump_time, jump_spatial)
                else:
                    jump = jump_time
            else:
                jump = abs(step_ab - math.dist((px, py), (ax, ay)))
        if jump is not None:
            max_jump = jump if max_jump is None else max(max_jump, jump)

        dist_before = 0.0
        dt_before = 0
        for j in range(i - 1, -1, -1):
            t0, x0, y0 = pts[j]
            t1, x1, y1 = pts[j + 1]
            if t0 < t_a - window_ns and dt_before > 0:
                break
            if t1 > t0:
                dist_before += math.dist((x0, y0), (x1, y1))
                dt_before += t1 - t0
            if t0 <= t_a - window_ns:
                break

        dist_after = 0.0
        dt_after = 0
        for j in range(i + 1, len(pts) - 1):
            t0, x0, y0 = pts[j]
            t1, x1, y1 = pts[j + 1]
            if t1 > t_b + window_ns and dt_after > 0:
                break
            if t1 > t0:
                dist_after += math.dist((x0, y0), (x1, y1))
                dt_after += t1 - t0
            if t1 >= t_b + window_ns:
                break

        if dt_before >= min_window_ns and dt_after >= min_window_ns:
            v_before = dist_before / (dt_before / 1e9)
            v_after = dist_after / (dt_after / 1e9)
            if v_before > 0 and v_after > 0:
                ratio = v_after / v_before
                dev = abs(math.log(ratio))
                if dev > worst_dev:
                    worst_dev = dev
                    worst_ratio = ratio
    return crossed, max_jump, worst_ratio


def motion_telemetry(
    posts: Sequence[Any],
    *,
    lateness_s: Sequence[float] | None = None,
    target: Sequence[float] | None = None,
    final: Sequence[float] | None = None,
    displays: Sequence[dict[str, Any]] | None = None,
    planned: Sequence[Any] | None = None,
    completeness: str | None = "complete",
    geometry_complete: bool | None = True,
    post_errors: int = 0,
    outcome_ok: bool | None = None,
) -> dict[str, Any]:
    """Compute compact (<=600 B) Cinema smoothness telemetry from motion posts alone.

    Only G1, G2, G3, G4, and G6 can be assessed at the poster boundary; G5, G7, G8, and G9 are
    never claimed here, and ``capture_verified`` is always ``False``. All gate comparisons use raw
    unrounded values; rounding is applied only for serialized output.
    """
    motion = _normalize_motion_points(posts)
    samples = len(motion)
    duration_s = round((motion[-1][0] - motion[0][0]) / 1e9, 4) if samples >= 2 else 0.0
    gaps_ms = [(b[0] - a[0]) / 1e6 for a, b in itertools.pairwise(motion)]
    raw_p99_gap = _nearest_rank_percentile(gaps_ms, 0.99) if gaps_ms else None
    raw_max_gap = max(gaps_ms) if gaps_ms else None

    lat_ms = [float(v) * 1000.0 for v in lateness_s] if lateness_s else []
    raw_lat_p95 = _nearest_rank_percentile(lat_ms, 0.95) if lat_ms else None
    raw_lat_max = max(lat_ms) if lat_ms else None

    raw_landing: float | None = None
    if target is not None and final is not None:
        raw_landing = math.dist((float(target[0]), float(target[1])), (float(final[0]), float(final[1])))

    seam_crossed, raw_seam_jump, raw_seam_ratio = _seam_metrics(motion, displays)
    planned_pts = _normalize_planned_points(planned)
    _p_crossed, _p_jump, raw_planned_ratio = (
        _seam_metrics(planned_pts, displays) if seam_crossed else (False, None, None)
    )

    if outcome_ok is None:
        g1: bool | None = None
    elif samples == 0 and outcome_ok and completeness == "complete" and geometry_complete is True and post_errors == 0:
        # Zero-motion arrival (pointer already at waypoint): no motion stream to evaluate for G1.
        g1 = None
    else:
        g1 = bool(
            outcome_ok and samples > 0 and completeness == "complete" and geometry_complete is True and post_errors == 0
        )
    g2: bool | None = (
        None if raw_p99_gap is None or raw_max_gap is None else (raw_p99_gap <= 16.7 and raw_max_gap <= 33.0)
    )
    g3: bool | None = (
        None if raw_lat_p95 is None or raw_lat_max is None else (raw_lat_p95 <= 8.0 and raw_lat_max <= 16.0)
    )
    g4: bool | None = None if raw_landing is None else (raw_landing <= 1.5)
    g6: bool | None = None
    if seam_crossed and raw_seam_ratio is not None and raw_seam_jump is not None:
        norm_ratio = (
            raw_seam_ratio / raw_planned_ratio
            if raw_planned_ratio is not None and raw_planned_ratio > 0
            else raw_seam_ratio
        )
        g6 = (0.85 <= norm_ratio <= 1.18) and (raw_seam_jump <= 2.0)

    gates_v1: dict[str, bool | None] = {"G1": g1, "G2": g2, "G3": g3, "G4": g4, "G6": g6}
    gates_assessed = [k for k, v in gates_v1.items() if v is not None]
    gates_v1_passed = all(gates_v1[k] is True for k in gates_assessed) if gates_assessed else None
    return {
        "samples": samples,
        "duration_s": duration_s,
        "p99_gap_ms": round(raw_p99_gap, 2) if raw_p99_gap is not None else None,
        "max_gap_ms": round(raw_max_gap, 2) if raw_max_gap is not None else None,
        "lateness_p95_ms": round(raw_lat_p95, 2) if raw_lat_p95 is not None else None,
        "lateness_max_ms": round(raw_lat_max, 2) if raw_lat_max is not None else None,
        "landing_err_pt": round(raw_landing, 3) if raw_landing is not None else None,
        "seam_crossed": seam_crossed,
        "seam_jump_pt": round(raw_seam_jump, 3) if raw_seam_jump is not None else None,
        "seam_vel_ratio_50ms": round(raw_seam_ratio, 4) if raw_seam_ratio is not None else None,
        "seam_vel_ratio_planned": round(raw_planned_ratio, 4) if raw_planned_ratio is not None else None,
        "gates_v1": gates_v1,
        "gates_assessed": gates_assessed,
        "gates_v1_passed": gates_v1_passed,
        "capture_verified": False,
        "basis": "poster_call_entry",
    }


def aggregate_motion_telemetry(legs: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Summarize per-leg ``motion_telemetry`` dicts into a compact aggregate."""
    valid = [leg for leg in legs if isinstance(leg, dict) and "error" not in leg]
    telemetry_errors = len(legs) - len(valid)
    if not valid:
        out: dict[str, Any] = {
            "legs": len(legs),
            "samples": 0,
            "duration_s": 0.0,
            "gates_v1_passed": None,
            "capture_verified": False,
            "basis": "poster_call_entry",
        }
        if telemetry_errors:
            out["telemetry_errors"] = telemetry_errors
        return out
    samples = sum(int(leg.get("samples", 0)) for leg in valid)
    duration_s = round(sum(float(leg.get("duration_s", 0.0)) for leg in valid), 4)
    p99s = [float(leg["p99_gap_ms"]) for leg in valid if leg.get("p99_gap_ms") is not None]
    max_gaps = [float(leg["max_gap_ms"]) for leg in valid if leg.get("max_gap_ms") is not None]
    lat_p95s = [float(leg["lateness_p95_ms"]) for leg in valid if leg.get("lateness_p95_ms") is not None]
    lat_maxs = [float(leg["lateness_max_ms"]) for leg in valid if leg.get("lateness_max_ms") is not None]
    landings = [float(leg["landing_err_pt"]) for leg in valid if leg.get("landing_err_pt") is not None]
    seam_crossed = any(bool(leg.get("seam_crossed")) for leg in valid)
    jumps = [float(leg["seam_jump_pt"]) for leg in valid if leg.get("seam_jump_pt") is not None]
    gates_v1: dict[str, bool | None] = {}
    for gate in ("G1", "G2", "G3", "G4", "G6"):
        vals = [leg.get("gates_v1", {}).get(gate) for leg in valid if leg.get("gates_v1", {}).get(gate) is not None]
        gates_v1[gate] = all(vals) if vals else None
    gates_assessed = [k for k, v in gates_v1.items() if v is not None]
    gates_passed = (
        None
        if telemetry_errors > 0 or not gates_assessed
        else all(gates_v1[k] is True for k in gates_assessed)
    )
    out = {
        "legs": len(legs),
        "samples": samples,
        "duration_s": duration_s,
        "p99_gap_ms": round(max(p99s), 2) if p99s else None,
        "max_gap_ms": round(max(max_gaps), 2) if max_gaps else None,
        "lateness_p95_ms": round(max(lat_p95s), 2) if lat_p95s else None,
        "lateness_max_ms": round(max(lat_maxs), 2) if lat_maxs else None,
        "landing_err_pt": round(max(landings), 3) if landings else None,
        "seam_crossed": seam_crossed,
        "seam_jump_pt": round(max(jumps), 3) if jumps else None,
        "gates_v1": gates_v1,
        "gates_assessed": gates_assessed,
        "gates_v1_passed": gates_passed,
        "capture_verified": False,
        "basis": "poster_call_entry",
    }
    if telemetry_errors:
        out["telemetry_errors"] = telemetry_errors
    return out
