"""Layer 1 — Offline pointer-motion timing models, easing curves, transforms, and trajectory planning."""

from __future__ import annotations

from jevdual.motion_study import (
    PRESET_RATES_PT_S,
    ObservationTransform,
    OriginUnavailable,
    TransformInvalidated,
    adjusted_distance_logarithmic,
    duration_linear,
    duration_logarithmic,
    duration_zero,
    ease_linear,
    ease_smoothstep,
    ease_spring,
    plan_trajectory,
    run_offline_motion_study,
    validate_curve_profile,
)

__all__ = [
    "PRESET_RATES_PT_S",
    "ObservationTransform",
    "OriginUnavailable",
    "TransformInvalidated",
    "adjusted_distance_logarithmic",
    "duration_linear",
    "duration_logarithmic",
    "duration_zero",
    "ease_linear",
    "ease_smoothstep",
    "ease_spring",
    "plan_trajectory",
    "run_offline_motion_study",
    "validate_curve_profile",
]
