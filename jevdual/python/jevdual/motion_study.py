"""Offline motion study: observation-bound geometry, independent timing, and easing curves.

This module evaluates trajectory timing functions, easing curves, and observation-bound coordinate
transforms offline without altering Footwork's existing ``jevdual.performance`` profiles or
adopting unverified candidate profiles as defaults.

Separation guarantees:

1. **Observation-bound geometry** (``ObservationTransform``): binds window bounds, content origin,
   display identity, backing scale (including fractional scales), and optional capture crop.
   Planning stays strictly in global screen points; backend pixel conversion happens only at the
   backend boundary via ``jevdual.pointer.desktop_pixels`` without mutating planned points. Missing
   or non-finite cursor origins raise ``OriginUnavailable`` and never fall back to ``(0, 0)``.
2. **Independent timing functions**: ``duration_linear``, ``duration_logarithmic``, and
   ``duration_zero`` operate strictly on distance and rate. Under the logarithmic formula
   ``600 * log1p(d / 100) / ln(7) / rate``, linear and logarithmic durations cross exactly at
   ``600`` points, logarithmic is slower for short distances (``100`` pt), and faster for long
   distances (``1200`` pt).
3. **Independent easing curves**: ``ease_linear``, ``ease_smoothstep``, and normalized critically
   damped ``ease_spring`` (``k = 7.0``) map normalized time ``u`` in ``[0, 1]`` to progress in
   ``[0, 1]``. ``validate_curve_profile`` checks exact endpoints, monotonic progression, and every
   interior sample so swapped curves (such as ``smoothstep`` vs ``spring``) are always rejected.
4. **Decoupled trajectory planning and synthetic trials**: spatial path geometry is invariant to
   timing changes, timing schedules are invariant to easing changes, protected regions are checked
   with ``jevdual.filmed.grow`` and ``jevdual.filmed.first_crossing`` using mirrored-arc detours,
   and configured FPS, scheduled times, observed post times, and decoded frame times stay strictly
   separate.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from jevdual import drag, performance, pointer_trace
from jevdual.filmed import Filmed, Point, Rect, first_crossing, grow, segment_hits_rect
from jevdual.pointer import DesktopPixels, desktop_pixels

#: Maximum allowed absolute coordinate value in global screen points.
MAX_COORD_ABS: float = 1e7

#: Preset cursor travel rates in screen points per second for offline timing comparison.
PRESET_RATES_PT_S: dict[str, float] = {
    "fast": 5200.0,
    "standard": 2600.0,
}

#: Constants for the logarithmic adjusted-distance formula.
LOG_REFERENCE_SCALE_PT: float = 600.0
LOG_DIVISOR_PT: float = 100.0
LOG_BASE_DENOMINATOR: float = math.log(7.0)

#: Critically damped spring decay constant k = 7.0 and exact normalization denominator.
SPRING_DAMPING_K: float = 7.0
_SPRING_DENOMINATOR: float = 1.0 - (1.0 + SPRING_DAMPING_K) * math.exp(-SPRING_DAMPING_K)

TIMING_MODELS: tuple[str, ...] = ("linear", "logarithmic", "zero")
EASING_NAMES: tuple[str, ...] = ("linear", "smoothstep", "spring")

#: Primary and wide mirrored detour bands used when a requested arc crosses a protected region.
_PRIMARY_DETOUR_BAND: tuple[float, ...] = (0.18, 0.1, 0.05)
_WIDE_DETOUR_BAND: tuple[float, ...] = (0.25, 0.35, 0.5, 0.75, 1.0)
_GEOMETRY_CHECK_STEPS: int = 64

#: Offline study exit rule: candidate timing/easing models stay offline until independently
#: decoded live comparison meets a preregistered quality objective.
ADOPTION_DECISION_KEEP_OFFLINE: str = "keep_offline"


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class OriginUnavailable(ValueError):
    """Cursor origin is missing or non-finite; no ``(0, 0)`` fallback is permitted."""

    code = "origin_unavailable"

    def __init__(self, reason: str) -> None:
        super().__init__(f"{self.code}: {reason}")
        self.reason = reason


class TransformInvalidated(RuntimeError):
    """Bound observation geometry changed; active spatial proposals must be discarded."""

    code = "transform_invalidated"

    def __init__(
        self,
        reason: str,
        *,
        changed_fields: Sequence[str],
        expected: ObservationTransform,
        current: ObservationTransform | None,
    ) -> None:
        fields_tuple = tuple(changed_fields)
        super().__init__(f"{self.code}: {reason} (changed: {', '.join(fields_tuple)})")
        self.reason = reason
        self.changed_fields: tuple[str, ...] = fields_tuple
        self.expected = expected
        self.current = current


class CurveValidationError(ValueError):
    """Sampled curve profile violated endpoint, monotonicity, or interior-shape invariants."""

    code = "curve_validation_failed"

    def __init__(self, expected_curve: str, reason: str) -> None:
        super().__init__(f"{self.code} ({expected_curve}): {reason}")
        self.expected_curve = expected_curve
        self.reason = reason


class PathRefused(ValueError):
    """No admissible trajectory cleared protected regions and window constraints."""

    def __init__(
        self,
        code: str,
        reason: str,
        *,
        arcs_tried: Sequence[float] = (),
        arcs_rejected: Sequence[dict[str, Any]] = (),
    ) -> None:
        super().__init__(f"{code}: {reason}")
        self.code = code
        self.reason = reason
        self.arcs_tried: tuple[float, ...] = tuple(arcs_tried)
        self.arcs_rejected: tuple[dict[str, Any], ...] = tuple(dict(r) for r in arcs_rejected)


# ---------------------------------------------------------------------------
# Strict numeric & geometry validation helpers
# ---------------------------------------------------------------------------


def _finite_number(
    value: Any,
    name: str,
    *,
    allow_negative: bool = True,
    allow_zero: bool = True,
    max_abs: float | None = None,
    exc_cls: type[ValueError] = ValueError,
) -> float:
    if isinstance(value, bool) or type(value) not in (int, float):
        raise exc_cls(f"{name} must be a finite int or float, got {value!r}")
    try:
        num = float(value)
    except OverflowError as exc:
        raise exc_cls(f"{name} overflows float range: {value!r}") from exc
    if not math.isfinite(num):
        raise exc_cls(f"{name} must be finite, got {value!r}")
    if not allow_negative and num < 0.0:
        raise exc_cls(f"{name} must be non-negative, got {num!r}")
    if not allow_zero and num == 0.0:
        raise exc_cls(f"{name} must be positive, got {num!r}")
    if max_abs is not None and abs(num) > max_abs:
        raise exc_cls(f"{name} exceeds coordinate bound |v| <= {max_abs:g}, got {num!r}")
    return 0.0 if num == 0.0 else num


def _validate_point(value: Any, name: str, *, exc_cls: type[ValueError] = ValueError) -> Point:
    if value is None or isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
        raise exc_cls(f"{name} must be a finite (x, y) point, got {value!r}")
    if len(value) != 2:
        raise exc_cls(f"{name} must have length 2, got {len(value)}")
    x = _finite_number(value[0], f"{name}.x", max_abs=MAX_COORD_ABS, exc_cls=exc_cls)
    y = _finite_number(value[1], f"{name}.y", max_abs=MAX_COORD_ABS, exc_cls=exc_cls)
    return (x, y)


def _validate_rect(value: Any, name: str) -> Rect:
    if value is None or isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
        raise ValueError(f"{name} must be a finite (x, y, w, h) rectangle, got {value!r}")
    if len(value) != 4:
        raise ValueError(f"{name} must have length 4, got {len(value)}")
    x = _finite_number(value[0], f"{name}.x", max_abs=MAX_COORD_ABS)
    y = _finite_number(value[1], f"{name}.y", max_abs=MAX_COORD_ABS)
    w = _finite_number(value[2], f"{name}.w", allow_negative=False, allow_zero=False, max_abs=MAX_COORD_ABS)
    h = _finite_number(value[3], f"{name}.h", allow_negative=False, allow_zero=False, max_abs=MAX_COORD_ABS)
    return (x, y, w, h)


def _point_in_rect(point: Point, rect: Rect) -> bool:
    rx, ry, rw, rh = rect
    return rx <= point[0] <= rx + rw and ry <= point[1] <= ry + rh


def require_valid_origin(cursor_pos: Any) -> Point:
    """Validate that a cursor origin is present and finite; never substitute ``(0, 0)``."""
    if cursor_pos is None:
        raise OriginUnavailable("cursor origin is None; refusing to fall back to (0, 0)")
    return _validate_point(cursor_pos, "cursor_origin", exc_cls=OriginUnavailable)


# ---------------------------------------------------------------------------
# 1. Observation-Bound Geometry
# ---------------------------------------------------------------------------


def _geometry_digest(
    window_bounds: Rect,
    content_origin: Point,
    display_id: int,
    backing_scale: float,
    capture_crop: Rect | None,
) -> str:
    payload = json.dumps(
        {
            "display_id": display_id,
            "backing_scale": backing_scale,
            "window_bounds": list(window_bounds),
            "content_origin": list(content_origin),
            "capture_crop": list(capture_crop) if capture_crop is not None else None,
        },
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return f"geom-{hashlib.sha256(payload).hexdigest()[:16]}"


@dataclass(frozen=True)
class ObservationTransform:
    """Immutable observation-bound window, content, display, scale, and crop geometry."""

    window_bounds: Rect
    content_origin: Point
    display_id: int
    backing_scale: float
    capture_crop: Rect | None = None
    revision: str = ""

    def __post_init__(self) -> None:
        window_bounds = _validate_rect(self.window_bounds, "window_bounds")
        content_origin = _validate_point(self.content_origin, "content_origin")
        if isinstance(self.display_id, bool) or type(self.display_id) is not int:
            raise ValueError(f"display_id must be a non-negative int, got {self.display_id!r}")
        if self.display_id < 0:
            raise ValueError(f"display_id must be non-negative, got {self.display_id!r}")
        backing_scale = _finite_number(
            self.backing_scale,
            "backing_scale",
            allow_negative=False,
            allow_zero=False,
        )
        capture_crop = (
            None if self.capture_crop is None else _validate_rect(self.capture_crop, "capture_crop")
        )
        if not isinstance(self.revision, str):
            raise TypeError(f"revision must be a string, got {self.revision!r}")
        if self.revision == "":
            revision = _geometry_digest(
                window_bounds,
                content_origin,
                self.display_id,
                backing_scale,
                capture_crop,
            )
        elif not self.revision.strip():
            raise ValueError("revision must not be whitespace-only")
        else:
            revision = self.revision

        object.__setattr__(self, "window_bounds", window_bounds)
        object.__setattr__(self, "content_origin", content_origin)
        object.__setattr__(self, "backing_scale", backing_scale)
        object.__setattr__(self, "capture_crop", capture_crop)
        object.__setattr__(self, "revision", revision)

    def geometry_fingerprint(self) -> str:
        """Deterministic digest over all five bound geometry fields."""
        return _geometry_digest(
            self.window_bounds,
            self.content_origin,
            self.display_id,
            self.backing_scale,
            self.capture_crop,
        )

    def viewport_to_global(self, x: float, y: float) -> Point:
        """Map a viewport point into global screen points using ``content_origin``."""
        vx = _finite_number(x, "viewport.x", max_abs=MAX_COORD_ABS)
        vy = _finite_number(y, "viewport.y", max_abs=MAX_COORD_ABS)
        gx = _finite_number(self.content_origin[0] + vx, "global.x", max_abs=MAX_COORD_ABS)
        gy = _finite_number(self.content_origin[1] + vy, "global.y", max_abs=MAX_COORD_ABS)
        return (gx, gy)

    def convert_to_backend_pixels(self, point_pt: Point) -> DesktopPixels:
        """Convert global screen points to backend pixels only at the backend boundary.

        Uses ``jevdual.pointer.desktop_pixels`` semantics and never mutates the caller's point.
        """
        px, py = _validate_point(point_pt, "point_pt")
        return desktop_pixels(px, py, self.backing_scale)

    @staticmethod
    def require_valid_origin(cursor_pos: Any) -> Point:
        """Strictly refuse ``None`` or non-finite cursor origins; never substitute ``(0, 0)``."""
        return require_valid_origin(cursor_pos)

    def validate_against(self, current: ObservationTransform | None) -> None:
        """Raise ``TransformInvalidated`` on any change to bound geometry or display identity."""
        if current is None:
            raise TransformInvalidated(
                "current observation transform is unavailable",
                changed_fields=("transform",),
                expected=self,
                current=None,
            )
        if not isinstance(current, ObservationTransform):
            raise TypeError(f"current must be an ObservationTransform, got {type(current).__name__}")
        changed: list[str] = []
        if self.display_id != current.display_id:
            changed.append("display_id")
        if self.backing_scale != current.backing_scale:
            changed.append("backing_scale")
        if self.window_bounds != current.window_bounds:
            changed.append("window_bounds")
        if self.content_origin != current.content_origin:
            changed.append("content_origin")
        if self.capture_crop != current.capture_crop:
            changed.append("capture_crop")
        if changed:
            raise TransformInvalidated(
                "bound observation geometry changed",
                changed_fields=changed,
                expected=self,
                current=current,
            )

    def to_filmed(
        self,
        *,
        profile: str | None = None,
        protected_regions: Sequence[Rect] = (),
        cursor_footprint: Rect | None = None,
        capture_fps: float | None = None,
    ) -> Filmed:
        """Construct a ``jevdual.filmed.Filmed`` context matching this observation transform."""
        wx, wy, ww, wh = self.window_bounds
        cx, cy = self.content_origin
        content_w = max(1.0, wx + ww - cx)
        content_h = max(1.0, wy + wh - cy)
        ctx = Filmed(
            window=self.window_bounds,
            content=(cx, cy, content_w, content_h),
            cursor_footprint=None if cursor_footprint is None else _validate_rect(
                cursor_footprint, "cursor_footprint"
            ),
        )
        if profile is not None or capture_fps is not None:
            ctx.configure_profile(profile, capture_fps=capture_fps)
        if protected_regions:
            ctx.protect(*(_validate_rect(r, "protected_region") for r in protected_regions))
        return ctx

    def to_record(self) -> dict[str, Any]:
        return {
            "window_bounds": list(self.window_bounds),
            "content_origin": list(self.content_origin),
            "display_id": self.display_id,
            "backing_scale": self.backing_scale,
            "capture_crop": list(self.capture_crop) if self.capture_crop is not None else None,
            "revision": self.revision,
            "geometry_fingerprint": self.geometry_fingerprint(),
        }


# ---------------------------------------------------------------------------
# 2. Independent Timing Functions
# ---------------------------------------------------------------------------


def adjusted_distance_logarithmic(distance_pt: float) -> float:
    """Adjusted travel distance ``600 * log1p(d / 100) / ln(7)`` for logarithmic timing."""
    d = _finite_number(distance_pt, "distance_pt", allow_negative=False)
    if d == 0.0:
        return 0.0
    return LOG_REFERENCE_SCALE_PT * math.log1p(d / LOG_DIVISOR_PT) / LOG_BASE_DENOMINATOR


def duration_logarithmic(distance_pt: float, rate_pt_s: float) -> float:
    """Duration in seconds under logarithmic timing: ``adjusted_distance_logarithmic(d) / rate``."""
    d = _finite_number(distance_pt, "distance_pt", allow_negative=False)
    rate = _finite_number(rate_pt_s, "rate_pt_s", allow_negative=False, allow_zero=False)
    if d == 0.0:
        return 0.0
    return adjusted_distance_logarithmic(d) / rate


def duration_linear(distance_pt: float, rate_pt_s: float) -> float:
    """Duration in seconds under linear constant-average-rate timing: ``d / rate``."""
    d = _finite_number(distance_pt, "distance_pt", allow_negative=False)
    rate = _finite_number(rate_pt_s, "rate_pt_s", allow_negative=False, allow_zero=False)
    if d == 0.0:
        return 0.0
    return d / rate


def duration_zero(distance_pt: float = 0.0) -> float:
    """Zero-duration timing for reduced-motion or stationary moves."""
    _finite_number(distance_pt, "distance_pt", allow_negative=False)
    return 0.0


def compute_duration(timing: str, distance_pt: float, rate_pt_s: float) -> float:
    """Dispatch duration calculation across ``linear``, ``logarithmic``, and ``zero`` models."""
    if not isinstance(timing, str) or timing not in TIMING_MODELS:
        raise ValueError(f"unknown timing model {timing!r}; expected one of {TIMING_MODELS}")
    if timing == "linear":
        return duration_linear(distance_pt, rate_pt_s)
    if timing == "logarithmic":
        return duration_logarithmic(distance_pt, rate_pt_s)
    _finite_number(rate_pt_s, "rate_pt_s", allow_negative=False, allow_zero=False)
    return duration_zero(distance_pt)


# ---------------------------------------------------------------------------
# 3. Independent Easing Curves
# ---------------------------------------------------------------------------


def _validate_unit_u(u: Any) -> float:
    val = _finite_number(u, "u")
    if not 0.0 <= val <= 1.0:
        raise ValueError(f"u must lie in [0.0, 1.0], got {val!r}")
    return val


def ease_linear(u: float) -> float:
    """Identity easing curve ``f(u) = u`` for ``u`` in ``[0, 1]``."""
    val = _validate_unit_u(u)
    if val == 0.0:
        return 0.0
    if val == 1.0:
        return 1.0
    return val


def ease_smoothstep(u: float) -> float:
    """Cubic Hermite smoothstep ``u^2 * (3 - 2u)`` with ``f(0.5) == 0.5``."""
    val = _validate_unit_u(u)
    if val == 0.0:
        return 0.0
    if val == 1.0:
        return 1.0
    return val * val * (3.0 - 2.0 * val)


def ease_spring(u: float) -> float:
    """Normalized critically damped spring (``k = 7.0``) with exact ``0.0`` and ``1.0`` endpoints."""
    val = _validate_unit_u(u)
    if val == 0.0:
        return 0.0
    if val == 1.0:
        return 1.0
    k = SPRING_DAMPING_K
    return (1.0 - (1.0 + k * val) * math.exp(-k * val)) / _SPRING_DENOMINATOR


EASING_CURVES: dict[str, Callable[[float], float]] = {
    "linear": ease_linear,
    "smoothstep": ease_smoothstep,
    "spring": ease_spring,
}


@dataclass(frozen=True)
class CurveValidationResult:
    """Result returned when sampled curve progression matches its expected easing profile."""

    expected_curve: str
    sample_count: int
    interior_count: int
    max_abs_error: float
    midpoint_value: float | None
    midpoint_error: float | None
    valid: bool = True

    def to_record(self) -> dict[str, Any]:
        return {
            "expected_curve": self.expected_curve,
            "sample_count": self.sample_count,
            "interior_count": self.interior_count,
            "max_abs_error": self.max_abs_error,
            "midpoint_value": self.midpoint_value,
            "midpoint_error": self.midpoint_error,
            "valid": self.valid,
        }


def _extract_curve_pairs(samples: Any, expected_curve: str) -> list[tuple[float, float]]:
    if isinstance(samples, TrajectoryPlan):
        raw: Sequence[Any] = samples.samples
    elif isinstance(samples, (str, bytes)) or not isinstance(samples, Sequence):
        raise CurveValidationError(expected_curve, f"samples must be a sequence, got {type(samples).__name__}")
    else:
        raw = samples

    count = len(raw)
    if count < 3:
        raise CurveValidationError(
            expected_curve,
            f"curve profile requires endpoints plus at least one interior sample (got {count})",
        )

    pairs: list[tuple[float, float]] = []
    for idx, item in enumerate(raw):
        if hasattr(item, "u") and hasattr(item, "progress"):
            u_raw, p_raw = item.u, item.progress
        elif isinstance(item, Sequence) and not isinstance(item, (str, bytes)):
            if len(item) != 2:
                raise CurveValidationError(
                    expected_curve, f"sample {idx} must be a (u, progress) pair, got length {len(item)}"
                )
            u_raw, p_raw = item[0], item[1]
        else:
            u_raw = idx / (count - 1)
            p_raw = item
        try:
            u = _validate_unit_u(u_raw)
            p = _finite_number(p_raw, f"samples[{idx}].progress")
        except ValueError as exc:
            raise CurveValidationError(expected_curve, str(exc)) from exc
        if not 0.0 <= p <= 1.0:
            raise CurveValidationError(
                expected_curve, f"sample {idx} progress {p!r} is outside [0.0, 1.0]"
            )
        pairs.append((u, p))
    return pairs


def validate_curve_profile(
    samples: Any,
    expected_curve: str,
    *,
    tolerance: float = 1e-6,
) -> CurveValidationResult:
    """Validate exact endpoints, monotonic progression, and interior matching against ``expected_curve``.

    Accepts a ``TrajectoryPlan``, a sequence of ``TrajectorySample``, a sequence of ``(u, progress)``
    pairs, or a sequence of progress floats sampled on a uniform grid ``u_i = i / (n - 1)``.
    Raises ``CurveValidationError`` on any mismatch, including swapped ``smoothstep`` <-> ``spring``.
    """
    if not isinstance(expected_curve, str) or expected_curve not in EASING_CURVES:
        raise CurveValidationError(
            str(expected_curve),
            f"unknown easing curve {expected_curve!r}; expected one of {EASING_NAMES}",
        )
    try:
        tol = _finite_number(tolerance, "tolerance", allow_negative=False)
    except ValueError as exc:
        raise CurveValidationError(expected_curve, str(exc)) from exc

    pairs = _extract_curve_pairs(samples, expected_curve)

    # Exact endpoints
    first_u, first_p = pairs[0]
    last_u, last_p = pairs[-1]
    if first_u != 0.0 or first_p != 0.0:
        raise CurveValidationError(
            expected_curve,
            f"start endpoint must be exactly (0.0, 0.0), got ({first_u!r}, {first_p!r})",
        )
    if last_u != 1.0 or last_p != 1.0:
        raise CurveValidationError(
            expected_curve,
            f"end endpoint must be exactly (1.0, 1.0), got ({last_u!r}, {last_p!r})",
        )

    # Strictly increasing parameter u and monotonically non-decreasing progress
    for idx in range(len(pairs) - 1):
        u0, p0 = pairs[idx]
        u1, p1 = pairs[idx + 1]
        if u1 <= u0:
            raise CurveValidationError(
                expected_curve,
                f"parameter u must strictly increase, got {u0!r} then {u1!r} at index {idx + 1}",
            )
        if p1 < p0:
            raise CurveValidationError(
                expected_curve,
                f"progress decreased from {p0!r} to {p1!r} at index {idx + 1} (non-monotonic)",
            )

    interior = [(u, p) for u, p in pairs if 0.0 < u < 1.0]
    if not interior:
        raise CurveValidationError(
            expected_curve,
            "curve profile has no interior samples with 0 < u < 1",
        )

    curve_fn = EASING_CURVES[expected_curve]
    max_err = 0.0
    worst_detail: tuple[float, float, float] | None = None
    midpoint_val: float | None = None
    midpoint_err: float | None = None

    for u, p in pairs:
        expected_p = curve_fn(u)
        err = abs(p - expected_p)
        if abs(u - 0.5) <= 1e-12:
            midpoint_val = p
            midpoint_err = err
        if err > max_err:
            max_err = err
            worst_detail = (u, p, expected_p)

    if max_err > tol and worst_detail is not None:
        wu, wp, wexp = worst_detail
        matched_other = next(
            (
                other_name
                for other_name, other_fn in EASING_CURVES.items()
                if other_name != expected_curve
                and all(abs(p - other_fn(u)) <= max(tol, 1e-6) for u, p in pairs)
            ),
            None,
        )
        hint = f" (matches {matched_other!r} instead)" if matched_other else ""
        raise CurveValidationError(
            expected_curve,
            f"max interior error {max_err:.6g} exceeds tolerance {tol:.6g} at u={wu:.6g}: "
            f"observed {wp:.6g}, expected {wexp:.6g}{hint}",
        )

    return CurveValidationResult(
        expected_curve=expected_curve,
        sample_count=len(pairs),
        interior_count=len(interior),
        max_abs_error=max_err,
        midpoint_value=midpoint_val,
        midpoint_error=midpoint_err,
        valid=True,
    )


# ---------------------------------------------------------------------------
# 4. Decoupled Trajectory Planner
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SpatialPath:
    """Pure spatial curve in global screen points, independent of timing and easing."""

    start: Point
    end: Point
    arc: float
    control_point: Point
    chord_length_pt: float
    arc_length_pt: float

    def point_at(self, progress: float) -> Point:
        """Evaluate global screen point at path progress ``s`` in ``[0, 1]``."""
        s = _validate_unit_u(progress)
        if s == 0.0:
            return self.start
        if s == 1.0:
            return self.end
        x0, y0 = self.start
        x1, y1 = self.end
        if self.arc == 0.0:
            return (x0 + (x1 - x0) * s, y0 + (y1 - y0) * s)
        cx, cy = self.control_point
        om = 1.0 - s
        return (
            om * om * x0 + 2.0 * om * s * cx + s * s * x1,
            om * om * y0 + 2.0 * om * s * cy + s * s * y1,
        )

    def polyline(self, steps: int = _GEOMETRY_CHECK_STEPS) -> tuple[Point, ...]:
        return tuple(self.point_at(i / steps) for i in range(steps + 1))

    def to_record(self) -> dict[str, Any]:
        return {
            "start": list(self.start),
            "end": list(self.end),
            "arc": self.arc,
            "control_point": list(self.control_point),
            "chord_length_pt": self.chord_length_pt,
            "arc_length_pt": self.arc_length_pt,
        }


def _build_spatial_path(start: Point, end: Point, arc: float) -> SpatialPath:
    chord = math.dist(start, end)
    mx = 0.5 * (start[0] + end[0])
    my = 0.5 * (start[1] + end[1])
    if chord == 0.0 or arc == 0.0:
        return SpatialPath(
            start=start,
            end=end,
            arc=0.0,
            control_point=(mx, my),
            chord_length_pt=chord,
            arc_length_pt=chord,
        )
    ux = (end[0] - start[0]) / chord
    uy = (end[1] - start[1]) / chord
    nx, ny = -uy, ux
    offset = arc * chord
    control = (mx + offset * nx, my + offset * ny)
    # Approximate quadratic Bezier length deterministically with 64 segments
    length = 0.0
    prev = start
    x0, y0 = start
    x1, y1 = end
    cx, cy = control
    for i in range(1, _GEOMETRY_CHECK_STEPS + 1):
        s = i / _GEOMETRY_CHECK_STEPS
        om = 1.0 - s
        cur = (
            om * om * x0 + 2.0 * om * s * cx + s * s * x1,
            om * om * y0 + 2.0 * om * s * cy + s * s * y1,
        )
        length += math.dist(prev, cur)
        prev = cur
    return SpatialPath(
        start=start,
        end=end,
        arc=arc,
        control_point=control,
        chord_length_pt=chord,
        arc_length_pt=length,
    )


def _candidate_arcs(requested_arc: float) -> tuple[float, ...]:
    ordered: list[float] = [requested_arc]
    if requested_arc != 0.0 and -requested_arc not in ordered:
        ordered.append(-requested_arc)
    for band in (_PRIMARY_DETOUR_BAND, _WIDE_DETOUR_BAND):
        for candidate in drag.mirrored_arcs(band):
            if candidate not in ordered:
                ordered.append(candidate)
    if 0.0 not in ordered:
        ordered.append(0.0)
    return tuple(ordered)


@dataclass(frozen=True)
class TrajectorySample:
    """Single planned trajectory sample in global screen points."""

    t: float
    u: float
    progress: float
    x: float
    y: float

    @property
    def point(self) -> Point:
        return (self.x, self.y)


@dataclass(frozen=True)
class TrajectoryPlan:
    """Decoupled trajectory plan keeping global screen points throughout planning."""

    start: Point
    end: Point
    transform: ObservationTransform
    spatial_path: SpatialPath
    samples: tuple[TrajectorySample, ...]
    duration_s: float
    distance_pt: float
    adjusted_distance_pt: float
    timing: str
    effective_timing: str
    easing: str
    rate_pt_s: float
    sample_hz: float
    admitted_arc: float
    arcs_tried: tuple[float, ...]
    arcs_rejected: tuple[dict[str, Any], ...]
    protected_crossings: int
    reduced_motion: bool
    stationary: bool
    coordinate_space: str = "global_screen_points"

    @property
    def points(self) -> tuple[Point, ...]:
        return tuple((s.x, s.y) for s in self.samples)

    @property
    def scheduled_times_s(self) -> tuple[float, ...]:
        return tuple(s.t for s in self.samples)

    @property
    def curve_samples(self) -> tuple[tuple[float, float], ...]:
        return tuple((s.u, s.progress) for s in self.samples)

    def to_backend_pixels(
        self, *, current_transform: ObservationTransform | None = None
    ) -> tuple[DesktopPixels, ...]:
        """Convert planned global points to backend pixels only at dispatch time."""
        if current_transform is not None:
            self.transform.validate_against(current_transform)
        return tuple(self.transform.convert_to_backend_pixels((s.x, s.y)) for s in self.samples)

    def to_record(self) -> dict[str, Any]:
        return {
            "coordinate_space": self.coordinate_space,
            "start": list(self.start),
            "end": list(self.end),
            "distance_pt": self.distance_pt,
            "adjusted_distance_pt": self.adjusted_distance_pt,
            "timing": self.timing,
            "effective_timing": self.effective_timing,
            "easing": self.easing,
            "rate_pt_s": self.rate_pt_s,
            "sample_hz": self.sample_hz,
            "duration_s": self.duration_s,
            "sample_count": len(self.samples),
            "admitted_arc": self.admitted_arc,
            "arcs_tried": list(self.arcs_tried),
            "arcs_rejected": [dict(r) for r in self.arcs_rejected],
            "protected_crossings": self.protected_crossings,
            "reduced_motion": self.reduced_motion,
            "stationary": self.stationary,
            "spatial_path": self.spatial_path.to_record(),
            "transform_revision": self.transform.revision,
        }


def _count_segment_crossings(points: Sequence[Point], regions: Sequence[Rect]) -> int:
    if not regions or not points:
        return 0
    pts = [points[0], points[0]] if len(points) == 1 else list(points)
    crossings = 0
    for idx in range(len(pts) - 1):
        a, b = pts[idx], pts[idx + 1]
        for region in regions:
            if segment_hits_rect(a, b, region):
                crossings += 1
    return crossings


def plan_trajectory(
    start: Any,
    end: Any,
    *,
    transform: ObservationTransform,
    timing: str,
    easing: str,
    rate_pt_s: float,
    sample_hz: float = 120.0,
    arc: float = 0.0,
    protected_regions: Sequence[Rect] = (),
    cursor_footprint: Rect | None = None,
    reduced_motion: bool = False,
) -> TrajectoryPlan:
    """Plan a global-point trajectory with decoupled spatial path, timing, and easing.

    Invariants:
    - ``start`` is strictly validated through ``transform.require_valid_origin`` (never falls back
      to ``(0, 0)``).
    - Changing ``timing`` or ``rate_pt_s`` preserves the spatial curve ``spatial_path`` identically.
    - Changing ``easing`` preserves ``duration_s`` and ``scheduled_times_s`` identically.
    - Protected regions are checked with ``filmed.grow`` + ``filmed.first_crossing``; when the
      requested arc is obstructed, mirrored-arc detours are tried automatically.
    - All planned samples remain in global screen points.
    """
    if not isinstance(transform, ObservationTransform):
        raise TypeError(f"transform must be an ObservationTransform, got {type(transform).__name__}")
    start_pt = transform.require_valid_origin(start)
    end_pt = _validate_point(end, "end")

    if not isinstance(timing, str) or timing not in TIMING_MODELS:
        raise ValueError(f"unknown timing model {timing!r}; expected one of {TIMING_MODELS}")
    if not isinstance(easing, str) or easing not in EASING_CURVES:
        raise ValueError(f"unknown easing curve {easing!r}; expected one of {EASING_NAMES}")
    rate = _finite_number(rate_pt_s, "rate_pt_s", allow_negative=False, allow_zero=False)
    hz = _finite_number(sample_hz, "sample_hz", allow_negative=False, allow_zero=False)
    req_arc = _finite_number(arc, "arc")
    if abs(req_arc) > 2.0:
        raise ValueError(f"arc magnitude must be <= 2.0, got {req_arc!r}")
    if not isinstance(reduced_motion, bool):
        raise TypeError(f"reduced_motion must be a bool, got {reduced_motion!r}")

    validated_regions = tuple(_validate_rect(r, f"protected_regions[{i}]") for i, r in enumerate(protected_regions))
    validated_footprint = (
        None if cursor_footprint is None else _validate_rect(cursor_footprint, "cursor_footprint")
    )
    grown_regions = [grow(r, validated_footprint) for r in validated_regions]

    # Endpoints must never sit inside a protected region or cover one with the cursor footprint.
    for j, (raw_region, grown_region) in enumerate(zip(validated_regions, grown_regions, strict=True)):
        if _point_in_rect(end_pt, raw_region):
            raise PathRefused("target_in_protected", f"{end_pt} is inside protected region {j} {raw_region}")
        if _point_in_rect(end_pt, grown_region):
            raise PathRefused(
                "footprint_covers_protected",
                f"cursor footprint at {end_pt} covers protected region {j} {raw_region}",
            )
        if _point_in_rect(start_pt, raw_region):
            raise PathRefused("start_in_protected", f"{start_pt} is inside protected region {j} {raw_region}")
        if _point_in_rect(start_pt, grown_region):
            raise PathRefused(
                "footprint_covers_protected",
                f"cursor footprint at {start_pt} covers protected region {j} {raw_region}",
            )

    distance_pt = math.dist(start_pt, end_pt)
    effective_timing = "zero" if reduced_motion else timing
    adjusted_dist = (
        0.0
        if effective_timing == "zero"
        else adjusted_distance_logarithmic(distance_pt)
        if effective_timing == "logarithmic"
        else distance_pt
    )
    duration_s = compute_duration(effective_timing, distance_pt, rate)

    # Stationary move (d == 0)
    if distance_pt == 0.0:
        spatial_path = _build_spatial_path(start_pt, end_pt, 0.0)
        sample = TrajectorySample(t=0.0, u=0.0, progress=1.0, x=end_pt[0], y=end_pt[1])
        return TrajectoryPlan(
            start=start_pt,
            end=end_pt,
            transform=transform,
            spatial_path=spatial_path,
            samples=(sample,),
            duration_s=0.0,
            distance_pt=0.0,
            adjusted_distance_pt=0.0,
            timing=timing,
            effective_timing=effective_timing,
            easing=easing,
            rate_pt_s=rate,
            sample_hz=hz,
            admitted_arc=0.0,
            arcs_tried=(0.0,),
            arcs_rejected=(),
            protected_crossings=0,
            reduced_motion=reduced_motion,
            stationary=True,
        )

    # Reduced-motion / zero-duration direct arrival (no sweeping arc)
    if duration_s == 0.0:
        if grown_regions:
            hit = first_crossing([start_pt, end_pt], grown_regions)
            if hit is not None:
                seg_idx, reg_idx = hit
                raise PathRefused(
                    "path_crosses_protected",
                    f"direct reduced-motion segment {seg_idx} crosses protected region {reg_idx} "
                    f"{validated_regions[reg_idx]}",
                    arcs_tried=(0.0,),
                    arcs_rejected=({"arc": 0.0, "why": f"crosses protected region {reg_idx}"},),
                )
        spatial_path = _build_spatial_path(start_pt, end_pt, 0.0)
        samples = (
            TrajectorySample(t=0.0, u=0.0, progress=0.0, x=start_pt[0], y=start_pt[1]),
            TrajectorySample(t=0.0, u=1.0, progress=1.0, x=end_pt[0], y=end_pt[1]),
        )
        return TrajectoryPlan(
            start=start_pt,
            end=end_pt,
            transform=transform,
            spatial_path=spatial_path,
            samples=samples,
            duration_s=0.0,
            distance_pt=distance_pt,
            adjusted_distance_pt=0.0,
            timing=timing,
            effective_timing=effective_timing,
            easing=easing,
            rate_pt_s=rate,
            sample_hz=hz,
            admitted_arc=0.0,
            arcs_tried=(0.0,),
            arcs_rejected=(),
            protected_crossings=0,
            reduced_motion=reduced_motion,
            stationary=False,
        )

    # Positive-duration schedule: intervals depend strictly on duration_s and sample_hz (never easing).
    # Rounding up to a multiple of 4 guarantees exact interior samples at u = 0.25, 0.5, 0.75.
    if hz > 10_000.0:
        raise ValueError(f"sample_hz must be <= 10000.0, got {hz!r}")
    raw_intervals = max(4, math.ceil(duration_s * hz))
    intervals = raw_intervals + ((4 - raw_intervals % 4) % 4)
    if intervals > 100_000:
        raise ValueError(
            f"trajectory sample count {intervals + 1} exceeds offline bound (duration_s={duration_s!r}, "
            f"sample_hz={hz!r})"
        )
    ease_fn = EASING_CURVES[easing]

    endpoints_in_window = _point_in_rect(start_pt, transform.window_bounds) and _point_in_rect(
        end_pt, transform.window_bounds
    )

    candidates = _candidate_arcs(req_arc)
    rejected: list[dict[str, Any]] = []
    tried: list[float] = []
    admitted_path: SpatialPath | None = None
    admitted_samples: tuple[TrajectorySample, ...] | None = None
    last_reason = "path_crosses_protected"

    for candidate_arc in candidates:
        tried.append(candidate_arc)
        candidate_path = _build_spatial_path(start_pt, end_pt, candidate_arc)
        geo_pts = list(candidate_path.polyline(_GEOMETRY_CHECK_STEPS))

        if endpoints_in_window and any(not _point_in_rect(p, transform.window_bounds) for p in geo_pts):
            last_reason = "path_outside_window"
            rejected.append({"arc": candidate_arc, "why": "leaves the window"})
            continue

        hit = first_crossing(geo_pts, grown_regions) if grown_regions else None
        if hit is not None:
            seg_idx, reg_idx = hit
            last_reason = "path_crosses_protected"
            rejected.append(
                {
                    "arc": candidate_arc,
                    "why": f"crosses protected region {reg_idx} {validated_regions[reg_idx]} at seg {seg_idx}",
                }
            )
            continue

        sample_list: list[TrajectorySample] = []
        for idx in range(intervals + 1):
            u = idx / intervals
            t = duration_s * u
            progress = ease_fn(u)
            px, py = candidate_path.point_at(progress)
            sample_list.append(TrajectorySample(t=t, u=u, progress=progress, x=px, y=py))

        sample_pts = [(s.x, s.y) for s in sample_list]
        sample_hit = first_crossing(sample_pts, grown_regions) if grown_regions else None
        if sample_hit is not None:
            seg_idx, reg_idx = sample_hit
            last_reason = "path_crosses_protected"
            rejected.append(
                {
                    "arc": candidate_arc,
                    "why": f"sampled segment {seg_idx} crosses protected region {reg_idx}",
                }
            )
            continue

        admitted_path = candidate_path
        admitted_samples = tuple(sample_list)
        break

    if admitted_path is None or admitted_samples is None:
        raise PathRefused(
            last_reason,
            f"every candidate arc {tried} was rejected ({last_reason})",
            arcs_tried=tried,
            arcs_rejected=rejected,
        )

    crossings = _count_segment_crossings([(s.x, s.y) for s in admitted_samples], grown_regions)
    return TrajectoryPlan(
        start=start_pt,
        end=end_pt,
        transform=transform,
        spatial_path=admitted_path,
        samples=admitted_samples,
        duration_s=duration_s,
        distance_pt=distance_pt,
        adjusted_distance_pt=adjusted_dist,
        timing=timing,
        effective_timing=effective_timing,
        easing=easing,
        rate_pt_s=rate,
        sample_hz=hz,
        admitted_arc=admitted_path.arc,
        arcs_tried=tuple(tried),
        arcs_rejected=tuple(rejected),
        protected_crossings=crossings,
        reduced_motion=reduced_motion,
        stationary=False,
    )


# ---------------------------------------------------------------------------
# 5. Synthetic Recorded Trial Harness & Offline Motion Study
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class FrameCadenceEvidence:
    """Strictly separated configured, scheduled, observed-post, and decoded-frame timing series."""

    configured_fps: float
    configured_frame_interval_s: float
    scheduled_times_s: tuple[float, ...]
    observed_post_times_s: tuple[float, ...]
    decoded_frame_times_s: tuple[float, ...] | None
    scheduled_max_gap_s: float | None
    observed_post_max_gap_s: float | None
    decoded_frame_max_gap_s: float | None
    decoded_effective_fps: float | None
    dropped_frame_indices: tuple[int, ...]
    dropped_frame_count: int
    decoded_evidence_present: bool
    decoded_cadence_matches_configured: bool | None
    cadence_inferred_from_config: bool = False
    capture_verified: bool = False

    def to_record(self) -> dict[str, Any]:
        return {
            "configured_fps": self.configured_fps,
            "configured_frame_interval_s": self.configured_frame_interval_s,
            "scheduled_sample_count": len(self.scheduled_times_s),
            "observed_post_count": len(self.observed_post_times_s),
            "decoded_frame_count": (
                len(self.decoded_frame_times_s) if self.decoded_frame_times_s is not None else None
            ),
            "scheduled_times_s": list(self.scheduled_times_s),
            "observed_post_times_s": list(self.observed_post_times_s),
            "decoded_frame_times_s": (
                list(self.decoded_frame_times_s) if self.decoded_frame_times_s is not None else None
            ),
            "scheduled_max_gap_s": self.scheduled_max_gap_s,
            "observed_post_max_gap_s": self.observed_post_max_gap_s,
            "decoded_frame_max_gap_s": self.decoded_frame_max_gap_s,
            "decoded_effective_fps": self.decoded_effective_fps,
            "dropped_frame_indices": list(self.dropped_frame_indices),
            "dropped_frame_count": self.dropped_frame_count,
            "decoded_evidence_present": self.decoded_evidence_present,
            "decoded_cadence_matches_configured": self.decoded_cadence_matches_configured,
            "cadence_inferred_from_config": self.cadence_inferred_from_config,
            "capture_verified": self.capture_verified,
        }


def _max_gap(times: Sequence[float]) -> float | None:
    if len(times) < 2:
        return None
    return max(b - a for a, b in itertools.pairwise(times))


def _build_cadence_evidence(
    *,
    configured_fps: float,
    scheduled_times_s: Sequence[float],
    observed_post_times_s: Sequence[float],
    total_span_s: float,
    include_decoded_frames: bool,
    drop_frame_indices: Sequence[int],
) -> FrameCadenceEvidence:
    fps = _finite_number(configured_fps, "configured_fps", allow_negative=False, allow_zero=False)
    frame_interval_s = 1.0 / fps
    sched = tuple(float(t) for t in scheduled_times_s)
    obs = tuple(float(t) for t in observed_post_times_s)

    for idx in drop_frame_indices:
        if isinstance(idx, bool) or type(idx) is not int or idx < 0:
            raise ValueError(f"drop_frame_indices must contain non-negative ints, got {idx!r}")

    if not include_decoded_frames:
        return FrameCadenceEvidence(
            configured_fps=fps,
            configured_frame_interval_s=frame_interval_s,
            scheduled_times_s=sched,
            observed_post_times_s=obs,
            decoded_frame_times_s=None,
            scheduled_max_gap_s=_max_gap(sched),
            observed_post_max_gap_s=_max_gap(obs),
            decoded_frame_max_gap_s=None,
            decoded_effective_fps=None,
            dropped_frame_indices=(),
            dropped_frame_count=0,
            decoded_evidence_present=False,
            decoded_cadence_matches_configured=None,
            cadence_inferred_from_config=False,
            capture_verified=False,
        )

    span = max(0.0, float(total_span_s))
    if span == 0.0:
        nominal_count = 1
    else:
        nominal_count = max(2, math.floor(span * fps) + 1)
    nominal_times = [i * frame_interval_s for i in range(nominal_count)]
    dropped_set = {i for i in drop_frame_indices if i < nominal_count}
    actual_dropped = tuple(sorted(dropped_set))
    decoded = tuple(t for i, t in enumerate(nominal_times) if i not in dropped_set)
    decoded_max_gap = _max_gap(decoded)

    decoded_effective_fps: float | None = None
    if len(decoded) >= 2 and (decoded[-1] - decoded[0]) > 0.0:
        decoded_effective_fps = (len(decoded) - 1) / (decoded[-1] - decoded[0])

    if actual_dropped:
        matches: bool | None = False
    elif decoded_max_gap is None:
        matches = None
    else:
        matches = decoded_max_gap <= frame_interval_s * 1.25

    return FrameCadenceEvidence(
        configured_fps=fps,
        configured_frame_interval_s=frame_interval_s,
        scheduled_times_s=sched,
        observed_post_times_s=obs,
        decoded_frame_times_s=decoded,
        scheduled_max_gap_s=_max_gap(sched),
        observed_post_max_gap_s=_max_gap(obs),
        decoded_frame_max_gap_s=decoded_max_gap,
        decoded_effective_fps=decoded_effective_fps,
        dropped_frame_indices=actual_dropped,
        dropped_frame_count=len(actual_dropped),
        decoded_evidence_present=True,
        decoded_cadence_matches_configured=matches,
        cadence_inferred_from_config=False,
        capture_verified=False,
    )


@dataclass(frozen=True)
class SyntheticTrialResult:
    """Recorded outcome of one offline synthetic motion trial."""

    name: str
    mode: str
    outcome: str
    confirmed: bool
    plan: TrajectoryPlan
    transform: ObservationTransform
    backing_scale: float
    planned_global_points: tuple[Point, ...]
    backend_pixel_points: tuple[DesktopPixels, ...]
    posted_events: tuple[dict[str, Any], ...]
    protected_crossings: int
    press_count: int
    release_count: int
    released_at: Point | None
    button_released: bool
    escape_sent: bool
    invalidated: bool
    invalidated_fields: tuple[str, ...]
    interrupted: bool
    interrupt_reason: str | None
    cadence: FrameCadenceEvidence
    motion_telemetry: dict[str, Any] | None
    notes: tuple[str, ...] = ()

    def to_record(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "mode": self.mode,
            "outcome": self.outcome,
            "confirmed": self.confirmed,
            "backing_scale": self.backing_scale,
            "transform": self.transform.to_record(),
            "plan": self.plan.to_record(),
            "planned_global_point_count": len(self.planned_global_points),
            "backend_pixel_point_count": len(self.backend_pixel_points),
            "posted_event_count": len(self.posted_events),
            "protected_crossings": self.protected_crossings,
            "press_count": self.press_count,
            "release_count": self.release_count,
            "released_at": list(self.released_at) if self.released_at is not None else None,
            "button_released": self.button_released,
            "escape_sent": self.escape_sent,
            "invalidated": self.invalidated,
            "invalidated_fields": list(self.invalidated_fields),
            "interrupted": self.interrupted,
            "interrupt_reason": self.interrupt_reason,
            "cadence": self.cadence.to_record(),
            "motion_telemetry": self.motion_telemetry,
            "notes": list(self.notes),
        }


def run_synthetic_trial(
    name: str,
    start: Any,
    end: Any,
    *,
    transform: ObservationTransform,
    timing: str = "logarithmic",
    easing: str = "smoothstep",
    rate_pt_s: float = PRESET_RATES_PT_S["standard"],
    sample_hz: float = 120.0,
    arc: float = 0.0,
    protected_regions: Sequence[Rect] = (),
    cursor_footprint: Rect | None = None,
    reduced_motion: bool = False,
    mode: str = "move",
    press_hold_s: float = 0.12,
    settle_s: float = 0.15,
    configured_fps: float = 60.0,
    post_jitter_s: Sequence[float] = (),
    drop_frame_indices: Sequence[int] = (),
    include_decoded_frames: bool = True,
    mid_move_transform: ObservationTransform | None = None,
    mid_move_step: int | None = None,
    interrupt_at_step: int | None = None,
    interrupt_reason: str = "foreign_input",
) -> SyntheticTrialResult:
    """Run one deterministic offline synthetic trial with strict geometry and cadence separation."""
    if mode not in ("move", "drag", "hold"):
        raise ValueError(f"mode must be 'move', 'drag', or 'hold', got {mode!r}")
    hold_s = _finite_number(press_hold_s, "press_hold_s", allow_negative=False)
    settle = _finite_number(settle_s, "settle_s", allow_negative=False)
    _finite_number(configured_fps, "configured_fps", allow_negative=False, allow_zero=False)
    validated_jitter = tuple(
        _finite_number(v, f"post_jitter_s[{idx}]") for idx, v in enumerate(post_jitter_s)
    )
    if mid_move_step is not None:
        if isinstance(mid_move_step, bool) or type(mid_move_step) is not int:
            raise TypeError(f"mid_move_step must be an int, got {mid_move_step!r}")
        if mid_move_step < 1:
            raise ValueError(f"mid_move_step must be >= 1, got {mid_move_step!r}")
    if interrupt_at_step is not None:
        if isinstance(interrupt_at_step, bool) or type(interrupt_at_step) is not int:
            raise TypeError(f"interrupt_at_step must be an int, got {interrupt_at_step!r}")
        if interrupt_at_step < 0:
            raise ValueError(f"interrupt_at_step must be >= 0, got {interrupt_at_step!r}")

    plan = plan_trajectory(
        start,
        end,
        transform=transform,
        timing=timing,
        easing=easing,
        rate_pt_s=rate_pt_s,
        sample_hz=sample_hz,
        arc=arc,
        protected_regions=protected_regions,
        cursor_footprint=cursor_footprint,
        reduced_motion=reduced_motion,
    )

    planned_global_points = plan.points
    posted_events: list[dict[str, Any]] = []
    backend_pixels: list[DesktopPixels] = []
    observed_motion_times: list[float] = []
    lateness_s: list[float] = []
    trace_posts: list[tuple[int, int, float, float, str]] = []

    press_count = 0
    release_count = 0
    button_down = False
    released_at: Point | None = None
    escape_sent = False
    invalidated = False
    invalidated_fields: tuple[str, ...] = ()
    interrupted = False
    recorded_interrupt_reason: str | None = None
    notes: list[str] = []

    base_t_ns = 1_000_000_000

    def post_backend(kind: str, point_pt: Point, t_s: float, *, record_motion: bool = False) -> None:
        px = transform.convert_to_backend_pixels(point_pt)
        backend_pixels.append(px)
        posted_events.append(
            {
                "event": kind,
                "t_s": t_s,
                "global_pt": [point_pt[0], point_pt[1]],
                "backend_px": [px.x, px.y],
                "backing_scale": px.scale,
            }
        )
        t_ns = base_t_ns + round(t_s * 1e9)
        trace_posts.append((t_ns, t_ns + 50_000, point_pt[0], point_pt[1], kind))
        if record_motion:
            observed_motion_times.append(t_s)

    def cleanup_release(at_pt: Point, t_s: float, *, send_escape: bool) -> None:
        nonlocal button_down, release_count, released_at, escape_sent
        if not button_down:
            return
        if send_escape:
            posted_events.append({"event": "escape", "t_s": t_s})
            escape_sent = True
        post_backend("up", at_pt, t_s)
        button_down = False
        release_count += 1
        released_at = at_pt

    last_pt = plan.start
    clock_t = 0.0

    if mode == "drag" and plan.stationary:
        raise ValueError("drag mode requires non-zero travel distance between start and end")

    # Stationary move: no pointer travel posts (matches Filmed.stationary).
    if mode == "move" and plan.stationary:
        cadence = _build_cadence_evidence(
            configured_fps=configured_fps,
            scheduled_times_s=plan.scheduled_times_s,
            observed_post_times_s=(),
            total_span_s=0.0,
            include_decoded_frames=include_decoded_frames,
            drop_frame_indices=drop_frame_indices,
        )
        telemetry = pointer_trace.motion_telemetry(
            [],
            lateness_s=[],
            target=plan.end,
            final=plan.end,
            displays=[{"id": transform.display_id, "bounds": list(transform.window_bounds),
                       "backing_scale": transform.backing_scale}],
            planned=None,
            completeness="complete",
            geometry_complete=True,
            post_errors=0,
            outcome_ok=True,
        )
        return SyntheticTrialResult(
            name=name,
            mode=mode,
            outcome="stationary_no_post",
            confirmed=True,
            plan=plan,
            transform=transform,
            backing_scale=transform.backing_scale,
            planned_global_points=planned_global_points,
            backend_pixel_points=(),
            posted_events=(),
            protected_crossings=plan.protected_crossings,
            press_count=0,
            release_count=0,
            released_at=None,
            button_released=True,
            escape_sent=False,
            invalidated=False,
            invalidated_fields=(),
            interrupted=False,
            interrupt_reason=None,
            cadence=cadence,
            motion_telemetry=telemetry,
            notes=("stationary target admitted with zero motion posts",),
        )

    # Pure hold mode (press, hold, release; or interrupted mid-hold with bounded release, NOT confirmed)
    if mode == "hold":
        post_backend("down", plan.start, 0.0)
        press_count += 1
        button_down = True
        if mid_move_transform is not None:
            try:
                transform.validate_against(mid_move_transform)
            except TransformInvalidated as exc:
                invalidated = True
                invalidated_fields = exc.changed_fields
                clock_t = min(hold_s * 0.5, 0.05)
                cleanup_release(plan.start, clock_t, send_escape=False)
                notes.append("mid-hold transform change triggered immediate invalidation and release")
        if not invalidated and interrupt_at_step is not None:
            interrupted = True
            recorded_interrupt_reason = interrupt_reason
            clock_t = min(hold_s * 0.5, 0.05)
            cleanup_release(plan.start, clock_t, send_escape=False)
            notes.append("interrupted hold performed bounded release without confirmation")
        if not invalidated and not interrupted:
            clock_t = hold_s
            cleanup_release(plan.start, clock_t, send_escape=False)
        outcome = (
            "transform_invalidated"
            if invalidated
            else "interrupted_hold"
            if interrupted
            else "released"
        )
        confirmed = not invalidated and not interrupted
        cadence = _build_cadence_evidence(
            configured_fps=configured_fps,
            scheduled_times_s=(0.0, hold_s),
            observed_post_times_s=tuple(e["t_s"] for e in posted_events if "t_s" in e),
            total_span_s=clock_t,
            include_decoded_frames=include_decoded_frames,
            drop_frame_indices=drop_frame_indices,
        )
        return SyntheticTrialResult(
            name=name,
            mode=mode,
            outcome=outcome,
            confirmed=confirmed,
            plan=plan,
            transform=transform,
            backing_scale=transform.backing_scale,
            planned_global_points=planned_global_points,
            backend_pixel_points=tuple(backend_pixels),
            posted_events=tuple(posted_events),
            protected_crossings=plan.protected_crossings,
            press_count=press_count,
            release_count=release_count,
            released_at=released_at,
            button_released=not button_down,
            escape_sent=escape_sent,
            invalidated=invalidated,
            invalidated_fields=invalidated_fields,
            interrupted=interrupted,
            interrupt_reason=recorded_interrupt_reason,
            cadence=cadence,
            motion_telemetry=None,
            notes=tuple(notes),
        )

    # Move or drag mode
    motion_samples = plan.samples[1:] if len(plan.samples) > 1 else plan.samples
    trigger_transform_step = (
        mid_move_step
        if mid_move_step is not None
        else (max(1, len(motion_samples) // 2) if mid_move_transform is not None else None)
    )

    motion_offset_s = 0.0
    if mode == "drag":
        post_backend("down", plan.start, 0.0)
        press_count += 1
        button_down = True
        motion_offset_s = hold_s
        clock_t = hold_s
        if interrupt_at_step == 0:
            interrupted = True
            recorded_interrupt_reason = interrupt_reason
            cleanup_release(last_pt, clock_t, send_escape=True)
            notes.append("drag hold interrupted before travel; bounded escape + release recorded")
    elif interrupt_at_step == 0:
        interrupted = True
        recorded_interrupt_reason = interrupt_reason
        notes.append("move interrupted before first backend post")

    prev_post_t = motion_offset_s
    event_kind = "drag" if mode == "drag" else "move"

    if not interrupted:
        for step_idx, sample in enumerate(motion_samples, start=1):
            # Re-validate bound geometry before every backend post.
            active_transform = (
                mid_move_transform
                if (mid_move_transform is not None and trigger_transform_step is not None
                    and step_idx >= trigger_transform_step)
                else transform
            )
            try:
                transform.validate_against(active_transform)
            except TransformInvalidated as exc:
                invalidated = True
                invalidated_fields = exc.changed_fields
                if button_down:
                    clock_t = prev_post_t + min(0.05, settle)
                    cleanup_release(last_pt, clock_t, send_escape=True)
                notes.append(f"transform invalidated at step {step_idx}: {', '.join(exc.changed_fields)}")
                break

            if interrupt_at_step is not None and step_idx == interrupt_at_step:
                interrupted = True
                recorded_interrupt_reason = interrupt_reason
                if button_down:
                    clock_t = prev_post_t + min(0.05, settle)
                    cleanup_release(last_pt, clock_t, send_escape=True)
                notes.append(f"interrupted at step {step_idx} ({interrupt_reason})")
                break

            jitter = validated_jitter[step_idx - 1] if step_idx - 1 < len(validated_jitter) else 0.0
            scheduled_t = motion_offset_s + sample.t
            actual_t = max(prev_post_t, scheduled_t + jitter)
            lateness_s.append(actual_t - scheduled_t)
            post_backend(event_kind, sample.point, actual_t, record_motion=True)
            last_pt = sample.point
            prev_post_t = actual_t
            clock_t = actual_t

    if not invalidated and not interrupted and mode == "drag":
        clock_t = prev_post_t + settle
        cleanup_release(plan.end, clock_t, send_escape=False)

    if invalidated:
        outcome = "transform_invalidated"
        confirmed = False
    elif interrupted:
        outcome = "interrupted_hold" if mode == "drag" else "interrupted"
        confirmed = False
    elif mode == "drag":
        outcome = "dropped"
        confirmed = True
    else:
        outcome = "arrived"
        confirmed = True

    cadence = _build_cadence_evidence(
        configured_fps=configured_fps,
        scheduled_times_s=tuple(motion_offset_s + s.t for s in plan.samples),
        observed_post_times_s=tuple(observed_motion_times),
        total_span_s=max(clock_t, motion_offset_s + plan.duration_s),
        include_decoded_frames=include_decoded_frames,
        drop_frame_indices=drop_frame_indices,
    )

    planned_drag_samples = tuple(
        drag.Sample(t=motion_offset_s + s.t, x=s.x, y=s.y) for s in plan.samples
    )
    telemetry = pointer_trace.motion_telemetry(
        trace_posts,
        lateness_s=lateness_s,
        target=plan.end if confirmed else None,
        final=last_pt if confirmed else None,
        displays=[
            {
                "id": transform.display_id,
                "bounds": list(transform.window_bounds),
                "backing_scale": transform.backing_scale,
            }
        ],
        planned=planned_drag_samples,
        completeness="complete",
        geometry_complete=not invalidated,
        post_errors=0,
        outcome_ok=confirmed,
    )

    return SyntheticTrialResult(
        name=name,
        mode=mode,
        outcome=outcome,
        confirmed=confirmed,
        plan=plan,
        transform=transform,
        backing_scale=transform.backing_scale,
        planned_global_points=planned_global_points,
        backend_pixel_points=tuple(backend_pixels),
        posted_events=tuple(posted_events),
        protected_crossings=plan.protected_crossings,
        press_count=press_count,
        release_count=release_count,
        released_at=released_at,
        button_released=not button_down,
        escape_sent=escape_sent,
        invalidated=invalidated,
        invalidated_fields=invalidated_fields,
        interrupted=interrupted,
        interrupt_reason=recorded_interrupt_reason,
        cadence=cadence,
        motion_telemetry=telemetry,
        notes=tuple(notes),
    )


def run_offline_motion_study() -> dict[str, Any]:
    """Run the full offline W4 motion study comparing timing, easing, geometry, and existing profiles.

    Always reports ``adoption_decision: "keep_offline"`` and leaves ``jevdual.performance.PROFILES``
    untouched.
    """
    base_transform = ObservationTransform(
        window_bounds=(0.0, 0.0, 1600.0, 1000.0),
        content_origin=(0.0, 40.0),
        display_id=1,
        backing_scale=2.0,
        capture_crop=(0.0, 0.0, 1600.0, 1000.0),
    )

    # 1. Timing identities across d = 0, 100, 600, 1200 and preset rates
    distances = (0.0, 100.0, 600.0, 1200.0)
    timing_identities: dict[str, Any] = {
        "preset_rates_pt_s": dict(PRESET_RATES_PT_S),
        "adjusted_distance_pt": {
            str(int(d)): adjusted_distance_logarithmic(d) for d in distances
        },
        "durations_s": {},
    }
    for rate_name, rate_val in PRESET_RATES_PT_S.items():
        timing_identities["durations_s"][rate_name] = {
            str(int(d)): {
                "linear": duration_linear(d, rate_val),
                "logarithmic": duration_logarithmic(d, rate_val),
                "zero": duration_zero(d),
            }
            for d in distances
        }
    d100_expected = 600.0 * math.log(2.0) / math.log(7.0)
    timing_identities["checks"] = {
        "zero_is_zero": adjusted_distance_logarithmic(0.0) == 0.0,
        "d100_formula_match": math.isclose(adjusted_distance_logarithmic(100.0), d100_expected, rel_tol=1e-12),
        "d600_linear_equals_log": math.isclose(
            duration_linear(600.0, PRESET_RATES_PT_S["standard"]),
            duration_logarithmic(600.0, PRESET_RATES_PT_S["standard"]),
            rel_tol=1e-12,
        ),
        "d1200_log_shorter_than_linear": (
            duration_logarithmic(1200.0, PRESET_RATES_PT_S["standard"])
            < duration_linear(1200.0, PRESET_RATES_PT_S["standard"])
        ),
    }

    # 2. Easing curve identities and swapped-curve rejection
    grid = tuple(i / 20.0 for i in range(21))
    smooth_pairs = tuple((u, ease_smoothstep(u)) for u in grid)
    spring_pairs = tuple((u, ease_spring(u)) for u in grid)
    linear_pairs = tuple((u, ease_linear(u)) for u in grid)

    validate_curve_profile(linear_pairs, "linear")
    validate_curve_profile(smooth_pairs, "smoothstep")
    validate_curve_profile(spring_pairs, "spring")

    smooth_rejected_as_spring = False
    try:
        validate_curve_profile(smooth_pairs, "spring")
    except CurveValidationError:
        smooth_rejected_as_spring = True

    spring_rejected_as_smooth = False
    try:
        validate_curve_profile(spring_pairs, "smoothstep")
    except CurveValidationError:
        spring_rejected_as_smooth = True

    easing_identities = {
        "endpoints": {
            name: [fn(0.0), fn(1.0)] for name, fn in EASING_CURVES.items()
        },
        "midpoints": {
            name: fn(0.5) for name, fn in EASING_CURVES.items()
        },
        "checks": {
            "smoothstep_midpoint_is_half": ease_smoothstep(0.5) == 0.5,
            "spring_midpoint_above_0_8": ease_spring(0.5) > 0.8,
            "swapped_smoothstep_as_spring_rejected": smooth_rejected_as_spring,
            "swapped_spring_as_smoothstep_rejected": spring_rejected_as_smooth,
        },
    }

    # 3. Decoupling checks: spatial path invariant to timing; timing invariant to easing
    plan_lin_smooth = plan_trajectory(
        (200.0, 500.0), (1400.0, 500.0),
        transform=base_transform, timing="linear", easing="smoothstep",
        rate_pt_s=PRESET_RATES_PT_S["standard"], arc=0.1,
    )
    plan_log_smooth = plan_trajectory(
        (200.0, 500.0), (1400.0, 500.0),
        transform=base_transform, timing="logarithmic", easing="smoothstep",
        rate_pt_s=PRESET_RATES_PT_S["standard"], arc=0.1,
    )
    plan_log_spring = plan_trajectory(
        (200.0, 500.0), (1400.0, 500.0),
        transform=base_transform, timing="logarithmic", easing="spring",
        rate_pt_s=PRESET_RATES_PT_S["standard"], arc=0.1,
    )
    decoupling_checks = {
        "spatial_path_constant_across_timing": plan_lin_smooth.spatial_path == plan_log_smooth.spatial_path,
        "duration_constant_across_easing": plan_log_smooth.duration_s == plan_log_spring.duration_s,
        "scheduled_times_constant_across_easing": (
            plan_log_smooth.scheduled_times_s == plan_log_spring.scheduled_times_s
        ),
        "progress_differs_across_easing": (
            plan_log_smooth.curve_samples != plan_log_spring.curve_samples
        ),
    }

    # 4. Existing performance.PROFILES read-only baseline comparison
    existing_profiles = performance.describe()
    profile_comparison: dict[str, Any] = {}
    for pname in performance.PROFILE_NAMES:
        prof = performance.PROFILES[pname]
        capture_30_dwell = (
            performance.CaptureDwell(prof, 30.0).planned_s
            if pname != performance.DEFAULT_PROFILE
            else None
        )
        profile_comparison[pname] = {
            "timing": prof.timing,
            "arcs": list(prof.arcs),
            "dwell_s": prof.dwell_s,
            "capture_30fps_dwell_s": capture_30_dwell,
            "reduced_motion": prof.reduced_motion,
            "target_aware": prof.target_aware,
            "voluntary_park": prof.voluntary_park,
        }

    # 5. Scenarios (a) through (h)
    # (a) Stationary target (d = 0)
    trial_stationary = run_synthetic_trial(
        "stationary_target",
        (500.0, 400.0),
        (500.0, 400.0),
        transform=base_transform,
        timing="logarithmic",
        easing="smoothstep",
        rate_pt_s=PRESET_RATES_PT_S["standard"],
    )

    # (b) Short (100 pt), crossing (600 pt), and long (1200 pt) moves across timing x easing
    distance_matrix: dict[str, dict[str, Any]] = {}
    for d in (100.0, 600.0, 1200.0):
        d_key = f"{int(d)}pt"
        distance_matrix[d_key] = {}
        for timing_name in ("linear", "logarithmic"):
            for easing_name in ("smoothstep", "spring"):
                trial = run_synthetic_trial(
                    f"move_{d_key}_{timing_name}_{easing_name}",
                    (200.0, 500.0),
                    (200.0 + d, 500.0),
                    transform=base_transform,
                    timing=timing_name,
                    easing=easing_name,
                    rate_pt_s=PRESET_RATES_PT_S["standard"],
                )
                validate_curve_profile(trial.plan, easing_name)
                distance_matrix[d_key][f"{timing_name}_{easing_name}"] = trial.to_record()

    # (c) Protected-region detour (asserting 0 crossings, composed with Filmed)
    obstacle = (450.0, 460.0, 100.0, 80.0)
    footprint = (-4.0, -4.0, 16.0, 16.0)
    filmed_ctx = base_transform.to_filmed(
        profile="natural",
        protected_regions=(obstacle,),
        cursor_footprint=footprint,
    )
    trial_detour = run_synthetic_trial(
        "protected_region_detour",
        (200.0, 500.0),
        (800.0, 500.0),
        transform=base_transform,
        timing="logarithmic",
        easing="smoothstep",
        rate_pt_s=PRESET_RATES_PT_S["standard"],
        arc=0.0,
        protected_regions=filmed_ctx.protected,
        cursor_footprint=filmed_ctx.cursor_footprint,
    )
    grown_check = [grow(r, filmed_ctx.cursor_footprint) for r in filmed_ctx.protected]
    independent_detour_hit = first_crossing(list(trial_detour.planned_global_points), grown_check)

    # (d) Drag with clean release
    trial_drag = run_synthetic_trial(
        "drag_clean_release",
        (250.0, 400.0),
        (850.0, 400.0),
        transform=base_transform,
        timing="logarithmic",
        easing="smoothstep",
        rate_pt_s=PRESET_RATES_PT_S["standard"],
        mode="drag",
    )

    # (e) Normal (1.0x, 2.0x) and fractional (1.25x, 1.5x) backing scales
    scale_trials: dict[str, Any] = {}
    scale_global_paths: dict[str, tuple[Point, ...]] = {}
    for scale in (1.0, 1.25, 1.5, 2.0):
        t_scale = ObservationTransform(
            window_bounds=base_transform.window_bounds,
            content_origin=base_transform.content_origin,
            display_id=base_transform.display_id,
            backing_scale=scale,
            capture_crop=base_transform.capture_crop,
        )
        t_res = run_synthetic_trial(
            f"backing_scale_{scale}x",
            (200.0, 300.0),
            (800.0, 300.0),
            transform=t_scale,
            timing="logarithmic",
            easing="spring",
            rate_pt_s=PRESET_RATES_PT_S["standard"],
        )
        scale_trials[f"{scale}x"] = t_res.to_record()
        scale_global_paths[f"{scale}x"] = t_res.planned_global_points
    scales_keep_global_identical = len(set(scale_global_paths.values())) == 1

    # (f) Mid-move display/transform change (asserting immediate invalidation)
    changed_display_transform = ObservationTransform(
        window_bounds=base_transform.window_bounds,
        content_origin=base_transform.content_origin,
        display_id=2,
        backing_scale=1.5,
        capture_crop=base_transform.capture_crop,
    )
    trial_transform_change = run_synthetic_trial(
        "mid_move_display_change",
        (200.0, 500.0),
        (800.0, 500.0),
        transform=base_transform,
        timing="logarithmic",
        easing="smoothstep",
        rate_pt_s=PRESET_RATES_PT_S["standard"],
        mid_move_transform=changed_display_transform,
        mid_move_step=8,
    )

    # (g) Interrupted hold (bounded release recorded, NOT confirmed)
    trial_interrupted_hold = run_synthetic_trial(
        "interrupted_hold",
        (300.0, 400.0),
        (900.0, 400.0),
        transform=base_transform,
        timing="logarithmic",
        easing="smoothstep",
        rate_pt_s=PRESET_RATES_PT_S["standard"],
        mode="drag",
        interrupt_at_step=5,
        interrupt_reason="user_pointer_contention",
    )

    # (h) Simulated frame drops keeping configured, scheduled, observed, and decoded separate
    trial_frame_drops = run_synthetic_trial(
        "simulated_frame_drops",
        (200.0, 500.0),
        (1400.0, 500.0),
        transform=base_transform,
        timing="linear",
        easing="smoothstep",
        rate_pt_s=PRESET_RATES_PT_S["standard"],
        configured_fps=60.0,
        post_jitter_s=(0.001, 0.002, 0.0005, 0.003),
        drop_frame_indices=(4, 5, 6),
        include_decoded_frames=True,
    )

    all_invariants_passed = all(
        (
            all(timing_identities["checks"].values()),
            all(easing_identities["checks"].values()),
            all(decoupling_checks.values()),
            trial_stationary.outcome == "stationary_no_post" and len(trial_stationary.posted_events) == 0,
            trial_detour.protected_crossings == 0 and independent_detour_hit is None
            and trial_detour.plan.admitted_arc != 0.0,
            trial_drag.outcome == "dropped" and trial_drag.confirmed and trial_drag.press_count == 1
            and trial_drag.release_count == 1 and trial_drag.released_at == (850.0, 400.0),
            scales_keep_global_identical,
            trial_transform_change.invalidated and not trial_transform_change.confirmed
            and set(trial_transform_change.invalidated_fields) == {"display_id", "backing_scale"},
            trial_interrupted_hold.interrupted and trial_interrupted_hold.button_released
            and trial_interrupted_hold.release_count == 1 and not trial_interrupted_hold.confirmed,
            trial_frame_drops.cadence.dropped_frame_count == 3
            and trial_frame_drops.cadence.decoded_cadence_matches_configured is False
            and trial_frame_drops.cadence.cadence_inferred_from_config is False
            and trial_frame_drops.cadence.decoded_effective_fps is not None
            and trial_frame_drops.cadence.decoded_effective_fps < trial_frame_drops.cadence.configured_fps,
        )
    )

    return {
        "schema": "footwork.motion_study/1",
        "adoption_decision": ADOPTION_DECISION_KEEP_OFFLINE,
        "adoption_reason": (
            "Candidate timing and easing models remain offline; adoption requires an independently "
            "decoded live comparison meeting a preregistered quality objective."
        ),
        "default_profile": performance.DEFAULT_PROFILE,
        "existing_profiles": existing_profiles,
        "profile_comparison": profile_comparison,
        "timing_identities": timing_identities,
        "easing_identities": easing_identities,
        "decoupling_checks": decoupling_checks,
        "scenarios": {
            "a_stationary_target": trial_stationary.to_record(),
            "b_distance_matrix": distance_matrix,
            "c_protected_region_detour": {
                "trial": trial_detour.to_record(),
                "independent_crossing_hit": independent_detour_hit,
                "filmed_profile": filmed_ctx.profile,
            },
            "d_drag_clean_release": trial_drag.to_record(),
            "e_backing_scales": {
                "trials": scale_trials,
                "global_points_invariant_across_scales": scales_keep_global_identical,
            },
            "f_mid_move_transform_change": trial_transform_change.to_record(),
            "g_interrupted_hold": trial_interrupted_hold.to_record(),
            "h_simulated_frame_drops": trial_frame_drops.to_record(),
        },
        "all_invariants_passed": all_invariants_passed,
    }


__all__ = [
    "ADOPTION_DECISION_KEEP_OFFLINE",
    "EASING_CURVES",
    "EASING_NAMES",
    "LOG_BASE_DENOMINATOR",
    "LOG_DIVISOR_PT",
    "LOG_REFERENCE_SCALE_PT",
    "MAX_COORD_ABS",
    "PRESET_RATES_PT_S",
    "SPRING_DAMPING_K",
    "TIMING_MODELS",
    "CurveValidationError",
    "CurveValidationResult",
    "FrameCadenceEvidence",
    "ObservationTransform",
    "OriginUnavailable",
    "PathRefused",
    "SpatialPath",
    "SyntheticTrialResult",
    "TrajectoryPlan",
    "TrajectorySample",
    "TransformInvalidated",
    "adjusted_distance_logarithmic",
    "compute_duration",
    "duration_linear",
    "duration_logarithmic",
    "duration_zero",
    "ease_linear",
    "ease_smoothstep",
    "ease_spring",
    "plan_trajectory",
    "require_valid_origin",
    "run_offline_motion_study",
    "run_synthetic_trial",
    "validate_curve_profile",
]
