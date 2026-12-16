"""A human-paced real-pointer drag on macOS.

A drag is a left-button press, the planner's path played as ``LeftMouseDragged`` events at their scheduled
times, and a release. Coordinates are global screen points (the space of AX frames and Quartz events).

The one invariant that matters most: once the button is down, every exit releases it exactly once. A
finished drag releases at the drop point after a short settle. Every other exit (cancel, a stalled
schedule, foreign input, an exception) first posts Escape, which cancels a drag session in AppKit and
browsers, then releases where the pointer last was. The result says which happened, because a release
mid-path can still drop something there.

Contention here is a first cut: foreign key and button presses from the session counters, and a pointer
that is not where the last post put it. The tagged event tap of the pointer-motion plan (§3.4) replaces
it when P1b lands.
"""

from __future__ import annotations

import contextlib
import contextvars
import itertools
import json
import math
import os
import struct
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from jevdual.coordination import CoordinationError, checkpoint, readonly_glide_checks
from jevdual.coordination import cancelled as ownership_cancelled

#: tags every event this module posts (kCGEventSourceUserData), so a tap or a log can tell them apart
TAG = 0x46574447  # "FWDG"
ESCAPE_KEYCODE = 53
STOP_REQUEST_SCHEMA = "footwork.stop/1"
STOP_REQUEST_FILE = "stop-request.json"
_STOP_CONTEXT: contextvars.ContextVar[tuple[Path, str | None] | None] = contextvars.ContextVar(
    "footwork_drag_stop_context", default=None
)


@contextlib.contextmanager
def stop_latch_context(session_dir: Path | str, operation_id: str | None = None):
    """Bind cooperative stop-request polling to ``session_dir`` across ``owned_thread`` copies."""
    token = _STOP_CONTEXT.set((Path(session_dir), operation_id))
    try:
        yield
    finally:
        _STOP_CONTEXT.reset(token)


def read_stop_request(
    session_dir: Path | None = None,
    operation_id: str | None = None,
) -> dict[str, Any] | None:
    """Return the active matching cooperative stop latch for this session/context, or ``None``."""
    if session_dir is None:
        ctx = _STOP_CONTEXT.get()
        if ctx is None:
            return None
        session_dir, ctx_op = ctx
        if operation_id is None:
            operation_id = ctx_op
    stop_path = session_dir / STOP_REQUEST_FILE
    if stop_path.is_symlink():
        return {"schema": STOP_REQUEST_SCHEMA, "stop_id": "malformed", "operation_id": None}
    if not os.path.exists(stop_path):
        return None
    try:
        raw = json.loads(stop_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError, TypeError):
        return {"schema": STOP_REQUEST_SCHEMA, "stop_id": "malformed", "operation_id": None}
    if not isinstance(raw, dict) or raw.get("schema") != STOP_REQUEST_SCHEMA:
        return {"schema": STOP_REQUEST_SCHEMA, "stop_id": "malformed", "operation_id": None}
    req_op = raw.get("operation_id")
    if req_op is not None and (not isinstance(req_op, str) or req_op != operation_id):
        return None
    return raw


@dataclass(frozen=True)
class DragSettings:
    """Recorded settings for a drag. Changing one is a settings change, not tuning toward a result."""

    #: between the press and the first drag event; many apps need a held press before a drag starts
    press_hold_s: float = 0.12
    #: after the last sample, before the release, so a drop target can respond to the pointer resting on it
    settle_s: float = 0.15
    #: the longest allowed time between two posts once the drag is moving
    max_gap_s: float = 0.05
    #: a shorter drag is refused: apps start a drag only past a few points of movement
    min_distance_pt: float = 6.0
    #: drags read as straighter than free pointer moves
    arc_size: float = 0.1
    #: post Escape before releasing on an abort
    cancel_with_escape: bool = True
    #: on an abort, the release is held until this long after the last drag post, so an application
    #: takes that event while the button is still down. Live, a release posted straight behind the last
    #: drag post reached a browser's page as a move with no button and then the release (PTD20, PTD24)
    abort_settle_s: float = 0.05


DEFAULT = DragSettings()


@dataclass(frozen=True)
class Sample:
    t: float  # seconds after the first drag post
    x: float
    y: float


@dataclass(frozen=True)
class DragPlan:
    start: tuple[float, float]
    end: tuple[float, float]
    samples: tuple[Sample, ...]
    seed: str
    max_step_pt: float
    #: how the plan was made (planner, timing, arc, target rect, reduced motion); None for hand-built plans
    provenance: dict[str, Any] | None = None


@dataclass
class DragResult:
    #: "dropped" (released at the drop point) or "aborted:<cause>" (Escape, then released mid-path)
    outcome: str
    posted_drags: int = 0
    released_at: tuple[float, float] | None = None
    escape_sent: bool = False
    causes: list[str] = field(default_factory=list)
    max_gap_s: float = 0.0
    lateness_s: list[float] = field(default_factory=list)
    #: The refused interval is separate from gaps preceding successful posts.
    stall_gap_s: float | None = None
    max_post_s: float = 0.0
    max_ack_s: float = 0.0
    #: the press was handed to the poster (whether or not its post returned)
    press_attempted: bool = False
    #: a release's post returned; False with ``press_attempted`` means the button may still be down
    release_posted: bool = False
    #: the type of the last exception a release's post raised, if any did
    release_error: str | None = None
    #: seconds from the last drag post to the release's post (None when no drag event was posted)
    release_after_last_post_s: float | None = None


class DragRefused(ValueError):
    """The drag was refused before anything was posted."""

    def __init__(self, code: str, reason: str) -> None:
        super().__init__(f"{code}: {reason}")
        self.code = code


class ButtonMayBeDown(RuntimeError):
    """A press was posted and neither post of its release returned. Whoever holds the desktop for the
    drag must not give it back as if the button were up (PTD12)."""

    def __init__(self, reason: str, release_error: str | None = None) -> None:
        super().__init__(reason)
        self.release_error = release_error


class Poster(Protocol):
    """``down`` may raise ``CoordinationError`` only before it posts (QuartzPoster checks ownership first):
    the player takes that to mean nothing was pressed. Any other exception from ``down`` or ``up`` leaves
    it unknown whether the post happened, and the player then releases."""

    def move(self, x: float, y: float) -> None: ...
    def down(self, x: float, y: float) -> None: ...
    def drag(self, x: float, y: float) -> None: ...
    def up(self, x: float, y: float) -> None: ...
    def escape(self) -> None: ...
    def location(self) -> tuple[float, float]: ...
    def foreign_input(self) -> str | None: ...


class Clock(Protocol):
    def now(self) -> float: ...
    def sleep_until(self, t: float) -> None: ...


#: valid CUA CursorMotionTiming member names exposed by choreography flags
TIMING_CHOICES: tuple[str, ...] = ("CALM", "DELIBERATE", "FITTS", "FIXED", "NATIVE", "RELAXED", "STEADY")
#: bounded choreography limits
ARC_MIN = -0.5
ARC_MAX = 0.5
PRESS_HOLD_MIN_S = 0.05
PRESS_HOLD_MAX_S = 1.0
SETTLE_MIN_S = 0.05
SETTLE_MAX_S = 2.0
#: Cinema G2 hard max inter-sample gap (seconds)
G2_MAX_GAP_S = 0.033


def plan_warnings(plan: DragPlan) -> list[str]:
    """Return advisory Cinema warnings for a planned trajectory (never changes admission)."""
    gaps = [b.t - a.t for a, b in itertools.pairwise(plan.samples)]
    if gaps and max(gaps) > G2_MAX_GAP_S:
        return ["planned_gap_exceeds_G2"]
    return []


def mirrored_arcs(arcs: Sequence[float]) -> tuple[float, ...]:
    """Order arc fallbacks: positives first, then their mirrored negatives, then ``0.0`` last."""
    ordered: list[float] = []
    for a in arcs:
        if a > 0 and a not in ordered:
            ordered.append(a)
    for a in arcs:
        if a < 0 and a not in ordered:
            ordered.append(a)
    for a in list(ordered):
        if a > 0 and -a not in ordered:
            ordered.append(-a)
    if any(a == 0 for a in arcs):
        ordered.append(0.0)
    return tuple(ordered)


def plan_drag(
    start: tuple[float, float],
    end: tuple[float, float],
    settings: DragSettings = DEFAULT,
    *,
    seed: str = "drag",
    planner: Any = None,
    timing: str | None = None,
) -> DragPlan:
    """Plan a drag path with CUA's motion planner; refuses a drag too short to register as one."""
    if math.dist(start, end) < settings.min_distance_pt:
        raise DragRefused(
            "drag_too_short", f"{math.dist(start, end):.1f} pt is under {settings.min_distance_pt} pt"
        )
    return plan_path(start, end, settings, seed=seed, planner=planner, timing=timing)


def plan_path(
    start: tuple[float, float],
    end: tuple[float, float],
    settings: DragSettings = DEFAULT,
    *,
    seed: str = "drag",
    planner: Any = None,
    timing: str | None = None,
    target: tuple[float, float, float, float] | None = None,
    reduced_motion: bool = False,
) -> DragPlan:
    """CUA's planned path from ``start`` to ``end``, repeats dropped, ending exactly on ``end``.
    ``timing`` names a ``CursorMotionTiming`` member (for example ``DELIBERATE``); default is CUA's.

    ``target`` (x, y, w, h in the same space) hands the planner the real bounds of what the pointer is
    travelling to, which it uses to shape the approach; ``reduced_motion`` asks for its reduced-motion
    path. Neither moves the end: the last sample is ``end`` exactly, whatever the planner returns. The
    defaults are the request this function made before either existed."""
    if planner is None:
        from jevdual.effectors.cua import cursor_planner

        planner = cursor_planner()
    params = planner.default_cursor_motion_params()
    params.arc_size = settings.arc_size
    if timing is not None:
        params.timing = getattr(planner.CursorMotionTiming, timing)
    rect = None
    if target is not None:
        tx, ty, tw, th = (float(v) for v in target)
        if not all(math.isfinite(v) for v in (tx, ty, tw, th)) or tw <= 0 or th <= 0:
            raise DragRefused("target_rect_invalid", f"target bounds {target!r} are not a finite, non-empty rect")
        rect = planner.CursorMotionRect(x=tx, y=ty, width=tw, height=th)
    trajectory = planner.plan_cursor_move(
        params,
        planner.CursorMoveRequest(
            from_point=planner.CursorMotionPoint(x=start[0], y=start[1]),
            to_point=planner.CursorMotionPoint(x=end[0], y=end[1]),
            from_heading=None,
            end_heading=None,
            target=rect,
            seed=seed,
            reduced_motion=bool(reduced_motion),
        ),
    )
    samples: list[Sample] = []
    for s in trajectory.samples():
        if samples and (s.x, s.y) == (samples[-1].x, samples[-1].y):
            continue  # the planner repeats the endpoint while it settles; repeats post nothing new
        samples.append(Sample(s.t, s.x, s.y))
    if (samples[-1].x, samples[-1].y) != end:
        samples.append(Sample(samples[-1].t, end[0], end[1]))
    steps = [math.dist((a.x, a.y), (b.x, b.y)) for a, b in itertools.pairwise(samples)]
    gaps = [b.t - a.t for a, b in itertools.pairwise(samples)]
    if gaps and max(gaps) > settings.max_gap_s:
        raise DragRefused("schedule_exceeds_gap", f"a scheduled interval of {max(gaps) * 1000:.1f} ms")
    provenance: dict[str, Any] = {
        "planner": "cua_driver.plan_cursor_move",
        "planner_version": _planner_version(planner),
        "timing": getattr(params.timing, "name", str(params.timing)),
        "arc": settings.arc_size,
        "seed": seed,
        "target_rect": [float(v) for v in target] if target is not None else None,
        "effective_width_pt": max(4.0, min(target[2:])) if target is not None else None,
        "reduced_motion": bool(reduced_motion),
        "planned_duration_s": samples[-1].t,
    }
    for key in ("target_known", "arrival_t", "duration"):
        try:
            value = getattr(trajectory, key)
            value = value() if callable(value) else value
        except Exception:  # noqa: BLE001, S112 - provenance only; a missing attribute is left out
            continue
        if isinstance(value, bool) or (isinstance(value, (int, float)) and math.isfinite(value)):
            provenance[f"planner_{key}"] = value
    return DragPlan(start, end, tuple(samples), seed, max(steps, default=0.0), provenance)


def _planner_version(planner: Any) -> str | None:
    try:
        from importlib.metadata import version

        return version(getattr(planner, "__name__", "cua_driver").split(".")[0].replace("_", "-"))
    except Exception:  # noqa: BLE001 - a fake or vendored planner has no distribution
        return None


class _Abort(Exception):
    def __init__(self, cause: str) -> None:
        self.cause = cause


def _check_pointer(
    poster: Poster,
    expected: tuple[float, float],
    tolerance: float,
    cancelled: Callable[[], bool],
    *,
    check_ownership: bool = True,
    check_keymap: bool = True,
    consume_post_snapshot: bool = False,
    stop_dir: Path | None = None,
    operation_id: str | None = None,
) -> tuple[float, float]:
    if read_stop_request(stop_dir, operation_id) is not None:
        raise _Abort("stop_requested")
    if cancelled() or (check_ownership and ownership_cancelled()):
        raise _Abort("cancelled")
    inspect = getattr(poster, "inspect_pointer", None)
    if callable(inspect):
        loc, cause = inspect(check_keymap=check_keymap, consume_post_snapshot=consume_post_snapshot)
        if cause is not None:
            raise _Abort(f"pointer_contended:{cause}")
    else:
        cause = poster.foreign_input()
        if cause is not None:
            raise _Abort(f"pointer_contended:{cause}")
        loc = poster.location()
    if math.dist(loc, expected) > tolerance:
        raise _Abort(f"pointer_contended:pointer_moved {loc[0]:.1f},{loc[1]:.1f}")
    return loc


def _acknowledge(
    poster: Poster,
    clock: Clock,
    expected: tuple[float, float],
    tolerance: float,
    posted_at: float,
    settings: DragSettings,
    result: DragResult,
    cancelled: Callable[[], bool],
    *,
    is_last: bool = False,
    stop_dir: Path | None = None,
    operation_id: str | None = None,
) -> None:
    """Do not queue another post while WindowServer's pointer still trails this one.

    Quartz posting inserts into an event stream, without acknowledging delivery. Native
    pointer coordinates round to float32; compare at that precision, without adding spatial
    grace. The previous acknowledged sample is one step behind, inside the ORIGINAL
    contention tolerance. Anything beyond that region still refuses immediately.
    Posting and acknowledgement share the original gap budget; no deadline is reset here.
    """
    started = clock.now()
    deadline = posted_at + settings.max_gap_s
    first = True
    try:
        while True:
            loc = _check_pointer(
                poster,
                expected,
                tolerance,
                cancelled,
                check_ownership=not first,
                check_keymap=(not first) or is_last,
                consume_post_snapshot=first,
                stop_dir=stop_dir,
                operation_id=operation_id,
            )
            first = False
            now = clock.now()
            if hasattr(poster, "location_matches"):
                matched = bool(poster.location_matches(loc, expected))
            else:
                matched = struct.pack("ff", *loc) == struct.pack("ff", *expected)
            if now - posted_at > settings.max_gap_s or (not matched and now >= deadline):
                result.stall_gap_s = now - posted_at
                raise _Abort("playback_stall")
            if matched:
                return
            clock.sleep_until(min(deadline, now + 0.001))
    finally:
        result.max_ack_s = max(result.max_ack_s, clock.now() - started)


def play_move(
    plan: DragPlan,
    poster: Poster,
    clock: Clock,
    settings: DragSettings = DEFAULT,
    *,
    cancelled: Callable[[], bool] = lambda: False,
    trace: Any = None,
    stop_dir: Path | None = None,
    operation_id: str | None = None,
) -> DragResult:
    """Move the pointer along ``plan`` with no button, as an approach before a press."""
    tolerance = 1.5 * plan.max_step_pt + 2.0
    result = DragResult("aborted:unknown")
    last = plan.start
    t0 = last_post = clock.now()
    self_fenced = bool(getattr(poster, "_fences_own_post", False))
    total_moves = len(plan.samples) - 1
    if trace is not None:
        trace.started(t0, clock)
    try:
        if read_stop_request(stop_dir, operation_id) is not None:
            raise _Abort("stop_requested")
        with readonly_glide_checks():
            for idx, s in enumerate(plan.samples[1:], 1):
                due = t0 + s.t
                clock.sleep_until(due)
                _check_pointer(
                    poster,
                    last,
                    tolerance,
                    cancelled,
                    check_ownership=not self_fenced,
                    stop_dir=stop_dir,
                    operation_id=operation_id,
                )
                now = clock.now()
                if now - last_post > settings.max_gap_s:
                    result.stall_gap_s = now - last_post
                    raise _Abort("playback_stall")
                poster.move(s.x, s.y)
                result.max_post_s = max(result.max_post_s, clock.now() - now)
                result.lateness_s.append(now - due)
                result.max_gap_s = max(result.max_gap_s, now - last_post)
                result.posted_drags += 1
                last, last_post = (s.x, s.y), now
                _acknowledge(
                    poster,
                    clock,
                    last,
                    tolerance,
                    now,
                    settings,
                    result,
                    cancelled,
                    is_last=(idx == total_moves),
                    stop_dir=stop_dir,
                    operation_id=operation_id,
                )
        result.outcome = "arrived"
    except (_Abort, CoordinationError) as abort:
        cause = getattr(abort, "cause", "cancelled")
        if isinstance(abort, CoordinationError) and read_stop_request(stop_dir, operation_id) is not None:
            cause = "stop_requested"
        result.outcome = f"aborted:{cause}"
        result.causes.append(cause)
    return result


def play_drag(
    plan: DragPlan,
    poster: Poster,
    clock: Clock,
    settings: DragSettings = DEFAULT,
    *,
    cancelled: Callable[[], bool] = lambda: False,
    trace: Any = None,
    stop_dir: Path | None = None,
    operation_id: str | None = None,
) -> DragResult:
    """Press at the start, play the samples, release. Every exit after the press releases exactly once.

    The press is inside the block that guarantees the release, and a release counts as done only when
    its post returns: an exception after the press still lets go, and a release whose post raised is
    posted once more (PTD9). When the second raises too, ``ButtonMayBeDown`` leaves this function,
    with no release posted: the caller has to deal with it. A cancel the caller already asked for is
    found here, before the press, and presses nothing (PTD12)."""
    tolerance = 1.5 * plan.max_step_pt + 2.0
    result = DragResult("aborted:unknown")
    last = plan.start
    last_drag: float | None = None
    released = False
    tries = 0

    def release(at: tuple[float, float]) -> None:
        nonlocal released, tries
        pending_interrupt: BaseException | None = None
        while not released and tries < 2:
            if last_drag is not None:
                try:
                    result.release_after_last_post_s = clock.now() - last_drag
                except BaseException:  # noqa: BLE001 - clock telemetry must never block release
                    result.release_after_last_post_s = None
            tries += 1
            try:
                poster.up(*at)
            except BaseException as exc:
                result.release_error = type(exc).__name__
                if not isinstance(exc, Exception) and pending_interrupt is None:
                    pending_interrupt = exc
                if tries >= 2:
                    raise ButtonMayBeDown(
                        f"the release at {at[0]:.1f},{at[1]:.1f} could not be posted ({type(exc).__name__}, "
                        "twice); the left button may still be down", type(exc).__name__) from exc
                continue
            released = True
            result.released_at = at
            result.release_posted = True
        if pending_interrupt is not None:
            raise pending_interrupt

    def check() -> None:
        _check_pointer(poster, last, tolerance, cancelled, stop_dir=stop_dir, operation_id=operation_id)

    if read_stop_request(stop_dir, operation_id) is not None:
        result.outcome = "aborted:stop_requested"
        result.causes.append("stop_requested")
        return result
    checkpoint()
    if cancelled():
        result.outcome = "aborted:cancelled"
        result.causes.append("cancelled")
        return result
    try:
        result.press_attempted = True
        try:
            poster.down(*plan.start)
        except CoordinationError:
            # the poster checks ownership before it posts: nothing is down, so nothing is released
            result.press_attempted = False
            released = True
            raise
        t0 = clock.now() + settings.press_hold_s
        if trace is not None:
            trace.started(t0, clock)
        clock.sleep_until(t0)
        self_fenced = bool(getattr(poster, "_fences_own_post", False))
        total_drags = len(plan.samples) - 1
        last_post = clock.now()
        for idx, s in enumerate(plan.samples[1:], 1):
            due = t0 + s.t
            clock.sleep_until(due)
            _check_pointer(
                poster,
                last,
                tolerance,
                cancelled,
                check_ownership=not self_fenced,
                stop_dir=stop_dir,
                operation_id=operation_id,
            )
            now = clock.now()
            if now - last_post > settings.max_gap_s:
                result.stall_gap_s = now - last_post
                raise _Abort("playback_stall")
            poster.drag(s.x, s.y)
            result.max_post_s = max(result.max_post_s, clock.now() - now)
            result.lateness_s.append(now - due)
            result.max_gap_s = max(result.max_gap_s, now - last_post)
            result.posted_drags += 1
            last, last_post, last_drag = (s.x, s.y), now, now
            _acknowledge(
                poster,
                clock,
                last,
                tolerance,
                now,
                settings,
                result,
                cancelled,
                is_last=(idx == total_drags),
                stop_dir=stop_dir,
                operation_id=operation_id,
            )
        clock.sleep_until(clock.now() + settings.settle_s)
        check()
        release(plan.end)
        result.outcome = "dropped"
    except (_Abort, CoordinationError) as abort:
        cause = getattr(abort, "cause", "cancelled")
        if isinstance(abort, CoordinationError) and read_stop_request(stop_dir, operation_id) is not None:
            cause = "stop_requested"
        result.outcome = f"aborted:{cause}"
        result.causes.append(cause)
        if settings.cancel_with_escape and result.press_attempted:
            poster.escape()
            result.escape_sent = True
        if last_drag is not None:
            clock.sleep_until(last_drag + settings.abort_settle_s)
        release(last)
    finally:
        release(last)  # an exception from the poster or clock still lets go of the button
    return result


# ---- the real Mac --------------------------------------------------------------------------------


class MonotonicClock:
    """Sleeps until about 1 ms before a deadline, then spins."""

    def now(self) -> float:
        return time.monotonic()

    def sleep_until(self, t: float) -> None:
        while (left := t - time.monotonic()) > 0.001:
            time.sleep(left - 0.001)
        while time.monotonic() < t:
            pass


class QuartzPoster:
    """Posts tagged left-button events through the HID event tap at absolute points, with no warp."""

    posted_basis = "CGEventPost call entry/return; not OS delivery"

    def __init__(self) -> None:
        import Quartz

        self.q = Quartz
        self._pointer_trace: Any = None
        self.source = Quartz.CGEventSourceCreate(Quartz.kCGEventSourceStateHIDSystemState)
        self._kinds = (
            Quartz.kCGEventKeyDown,
            Quartz.kCGEventLeftMouseDown,
            Quartz.kCGEventRightMouseDown,
            Quartz.kCGEventOtherMouseDown,
        )
        self._own = dict.fromkeys(self._kinds, 0)
        self._base = {k: self._count(k) for k in self._kinds}
        # PyObjC lazily resolves these bridges. Construct/tag an event without posting it
        # before any playback clock starts, rather than spending a cold first call in motion.
        self._event(Quartz.kCGEventMouseMoved, 0.0, 0.0)
        self._post = Quartz.CGEventPost

    def _count(self, kind: int) -> int:
        return int(
            self.q.CGEventSourceCounterForEventType(self.q.kCGEventSourceStateCombinedSessionState, kind)
        )

    def _event(self, kind: int, x: float, y: float, click_state: int | None = None) -> Any:
        q = self.q
        event = q.CGEventCreateMouseEvent(self.source, kind, q.CGPointMake(x, y), q.kCGMouseButtonLeft)
        q.CGEventSetIntegerValueField(event, q.kCGEventSourceUserData, TAG)
        if click_state is not None:
            q.CGEventSetIntegerValueField(event, q.kCGMouseEventClickState, click_state)
        return event

    def _mouse(self, kind: int, x: float, y: float, click_state: int | None = None) -> None:
        q = self.q
        event = self._event(kind, x, y, click_state)
        if self._pointer_trace is None:
            self._post(q.kCGHIDEventTap, event)
        else:
            name = {q.kCGEventMouseMoved: "move", q.kCGEventLeftMouseDragged: "drag",
                    q.kCGEventLeftMouseDown: "down", q.kCGEventLeftMouseUp: "up"}[kind]
            self._pointer_trace.post(name, x, y, lambda: self._post(q.kCGHIDEventTap, event))

    def record_posts(self, trace: Any) -> None:
        self._pointer_trace = trace

    def move(self, x: float, y: float) -> None:
        checkpoint()
        self._mouse(self.q.kCGEventMouseMoved, x, y)

    def down(self, x: float, y: float) -> None:
        checkpoint()
        self._own[self.q.kCGEventLeftMouseDown] += 1
        self._mouse(self.q.kCGEventLeftMouseDown, x, y, 1)

    def drag(self, x: float, y: float) -> None:
        checkpoint()
        self._mouse(self.q.kCGEventLeftMouseDragged, x, y)

    def up(self, x: float, y: float) -> None:
        self._mouse(self.q.kCGEventLeftMouseUp, x, y, 1)

    def escape(self) -> None:
        q = self.q
        self._own[q.kCGEventKeyDown] += 1
        for down in (True, False):
            event = q.CGEventCreateKeyboardEvent(self.source, ESCAPE_KEYCODE, down)
            q.CGEventSetIntegerValueField(event, q.kCGEventSourceUserData, TAG)
            q.CGEventPost(q.kCGHIDEventTap, event)

    def location(self) -> tuple[float, float]:
        p = self.q.CGEventGetLocation(self.q.CGEventCreate(None))
        return (p.x, p.y)

    def foreign_input(self) -> str | None:
        names = {
            self.q.kCGEventKeyDown: "key_down",
            self.q.kCGEventLeftMouseDown: "left_down",
            self.q.kCGEventRightMouseDown: "right_down",
            self.q.kCGEventOtherMouseDown: "other_down",
        }
        for kind in self._kinds:
            if self._count(kind) - self._base[kind] > self._own[kind]:
                return names[kind]
        return None

    def left_button_down(self) -> bool:
        q = self.q
        return bool(
            q.CGEventSourceButtonState(q.kCGEventSourceStateCombinedSessionState, q.kCGMouseButtonLeft)
        )


_QUARTZ_POSTER_CLS = QuartzPoster


def default_poster() -> Poster:
    """Return the real-pointer poster for the current platform.

    Honors test/caller overrides of ``drag.QuartzPoster`` before platform dispatch so
    existing platform-neutral tests injecting fake posters continue working unchanged.
    """
    if QuartzPoster is not _QUARTZ_POSTER_CLS:
        return QuartzPoster()
    if sys.platform == "darwin":
        return QuartzPoster()
    if sys.platform == "linux":
        from jevdual.linux_pointer import create_linux_poster

        return create_linux_poster()
    raise RuntimeError(f"no real-pointer poster is available on platform {sys.platform!r}")


def path_points(plan: DragPlan) -> Sequence[tuple[float, float]]:
    return [(s.x, s.y) for s in plan.samples]
