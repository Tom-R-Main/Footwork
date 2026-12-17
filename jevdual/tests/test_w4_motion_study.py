"""Tests for W4 offline motion study: geometry binding, independent timing, and easing curves."""

from __future__ import annotations

import dataclasses
import json
import math

import pytest
from jevdual import performance
from jevdual.filmed import first_crossing, grow
from jevdual.motion_study import (
    ADOPTION_DECISION_KEEP_OFFLINE,
    EASING_CURVES,
    MAX_COORD_ABS,
    PRESET_RATES_PT_S,
    CurveValidationError,
    ObservationTransform,
    OriginUnavailable,
    PathRefused,
    TransformInvalidated,
    adjusted_distance_logarithmic,
    compute_duration,
    duration_linear,
    duration_logarithmic,
    duration_zero,
    ease_linear,
    ease_smoothstep,
    ease_spring,
    plan_trajectory,
    require_valid_origin,
    run_offline_motion_study,
    run_synthetic_trial,
    validate_curve_profile,
)
from jevdual.pointer import DesktopPixels, desktop_pixels


@pytest.fixture
def base_transform() -> ObservationTransform:
    return ObservationTransform(
        window_bounds=(0.0, 0.0, 1600.0, 1000.0),
        content_origin=(0.0, 40.0),
        display_id=1,
        backing_scale=2.0,
        capture_crop=(0.0, 0.0, 1600.0, 1000.0),
    )


# ---------------------------------------------------------------------------
# 1. ObservationTransform & TransformInvalidated & OriginUnavailable
# ---------------------------------------------------------------------------


def test_observation_transform_is_immutable_and_supports_fractional_scales():
    for scale in (1.0, 1.25, 1.5, 1.75, 2.0, 3.0):
        t = ObservationTransform(
            window_bounds=(10, 20, 1280, 720),
            content_origin=(10, 60),
            display_id=2,
            backing_scale=scale,
        )
        assert t.window_bounds == (10.0, 20.0, 1280.0, 720.0)
        assert t.content_origin == (10.0, 60.0)
        assert t.display_id == 2
        assert t.backing_scale == float(scale)
        assert t.capture_crop is None
        assert t.revision.startswith("geom-")
        with pytest.raises(dataclasses.FrozenInstanceError):
            t.backing_scale = 1.0  # type: ignore[misc]


def test_observation_transform_accepts_boundary_coordinates_and_matches_filmed_viewport():
    t = ObservationTransform(
        window_bounds=(-MAX_COORD_ABS, -MAX_COORD_ABS, MAX_COORD_ABS, MAX_COORD_ABS),
        content_origin=(100.0, 200.0),
        display_id=0,
        backing_scale=1.25,
        revision="obs-explicit-1",
    )
    assert t.revision == "obs-explicit-1"
    filmed_ctx = t.to_filmed(profile="natural")
    assert t.viewport_to_global(50.0, 75.0) == filmed_ctx.viewport(50.0, 75.0) == (150.0, 275.0)


@pytest.mark.parametrize(
    "kwargs",
    [
        # Invalid window_bounds
        {"window_bounds": (0, 0, 0, 100)},
        {"window_bounds": (0, 0, 100, 0)},
        {"window_bounds": (0, 0, -10, 100)},
        {"window_bounds": (0, 0, 100, -10)},
        {"window_bounds": (float("nan"), 0, 100, 100)},
        {"window_bounds": (0, float("inf"), 100, 100)},
        {"window_bounds": (MAX_COORD_ABS + 1.0, 0, 100, 100)},
        {"window_bounds": (0, 0, True, 100)},
        {"window_bounds": (0, 0, 100)},
        {"window_bounds": "0,0,100,100"},
        {"window_bounds": (0, 0, 10**400, 100)},
        # Invalid content_origin
        {"content_origin": (float("nan"), 0)},
        {"content_origin": (0, float("-inf"))},
        {"content_origin": (-(MAX_COORD_ABS + 1.0), 0)},
        {"content_origin": (False, 0)},
        {"content_origin": (0,)},
        {"content_origin": None},
        # Invalid display_id
        {"display_id": True},
        {"display_id": False},
        {"display_id": -1},
        {"display_id": 1.5},
        {"display_id": "1"},
        # Invalid backing_scale
        {"backing_scale": True},
        {"backing_scale": False},
        {"backing_scale": 0},
        {"backing_scale": 0.0},
        {"backing_scale": -1.5},
        {"backing_scale": float("nan")},
        {"backing_scale": float("inf")},
        {"backing_scale": float("-inf")},
        {"backing_scale": "2.0"},
        {"backing_scale": 10**400},
        # Invalid capture_crop
        {"capture_crop": (0, 0, 0, 100)},
        {"capture_crop": (0, 0, 100, -5)},
        {"capture_crop": (0, float("nan"), 100, 100)},
        {"capture_crop": (0, 0, True, 100)},
        {"capture_crop": (0, 0, 100)},
        # Invalid revision
        {"revision": "   "},
        {"revision": 42},
    ],
)
def test_observation_transform_rejects_invalid_inputs(kwargs):
    params = {
        "window_bounds": (0.0, 0.0, 800.0, 600.0),
        "content_origin": (0.0, 30.0),
        "display_id": 1,
        "backing_scale": 2.0,
        **kwargs,
    }
    with pytest.raises((ValueError, TypeError)):
        ObservationTransform(**params)


@pytest.mark.parametrize("scale", [1.0, 1.25, 1.5, 2.0])
def test_convert_to_backend_pixels_matches_desktop_pixels_without_mutation(scale):
    t = ObservationTransform(
        window_bounds=(0, 0, 1600, 1000),
        content_origin=(0, 40),
        display_id=1,
        backing_scale=scale,
    )
    original_list = [123.5, 456.25]
    px = t.convert_to_backend_pixels(original_list)  # type: ignore[arg-type]
    assert original_list == [123.5, 456.25]
    assert px == desktop_pixels(123.5, 456.25, scale)
    assert isinstance(px, DesktopPixels)
    assert px.x == pytest.approx(123.5 * scale)
    assert px.y == pytest.approx(456.25 * scale)
    assert px.scale == scale


@pytest.mark.parametrize(
    "bad_origin",
    [
        None,
        (float("nan"), 10.0),
        (10.0, float("nan")),
        (float("inf"), 0.0),
        (0.0, float("-inf")),
        (True, 0.0),
        (0.0, False),
        (),
        (10.0,),
        (10.0, 20.0, 30.0),
        "10,20",
        (MAX_COORD_ABS + 1.0, 0.0),
        (10**400, 0.0),
    ],
)
def test_require_valid_origin_refuses_missing_or_non_finite_without_zero_fallback(
    base_transform, bad_origin
):
    with pytest.raises(OriginUnavailable) as exc_mod:
        require_valid_origin(bad_origin)
    assert exc_mod.value.code == "origin_unavailable"

    with pytest.raises(OriginUnavailable):
        base_transform.require_valid_origin(bad_origin)

    with pytest.raises(OriginUnavailable):
        plan_trajectory(
            bad_origin,
            (200.0, 200.0),
            transform=base_transform,
            timing="logarithmic",
            easing="smoothstep",
            rate_pt_s=PRESET_RATES_PT_S["standard"],
        )

    with pytest.raises(OriginUnavailable):
        run_synthetic_trial(
            "missing_origin",
            bad_origin,
            (200.0, 200.0),
            transform=base_transform,
        )


def test_require_valid_origin_accepts_explicit_zero_zero(base_transform):
    assert require_valid_origin((0, 0)) == (0.0, 0.0)
    assert base_transform.require_valid_origin((0.0, 0.0)) == (0.0, 0.0)


@pytest.mark.parametrize(
    "field_name,replacement",
    [
        ("display_id", 2),
        ("backing_scale", 1.5),
        ("window_bounds", (10.0, 0.0, 1600.0, 1000.0)),
        ("content_origin", (0.0, 44.0)),
        ("capture_crop", (0.0, 0.0, 1280.0, 720.0)),
        ("capture_crop", None),
    ],
)
def test_validate_against_raises_transform_invalidated_on_any_geometry_change(
    base_transform, field_name, replacement
):
    same = dataclasses.replace(base_transform)
    base_transform.validate_against(same)

    changed = dataclasses.replace(base_transform, **{field_name: replacement})
    with pytest.raises(TransformInvalidated) as exc_info:
        base_transform.validate_against(changed)
    assert exc_info.value.code == "transform_invalidated"
    assert exc_info.value.changed_fields == (field_name,)
    assert exc_info.value.expected == base_transform
    assert exc_info.value.current == changed


def test_validate_against_reports_multiple_changes_and_rejects_none_or_wrong_type(base_transform):
    multi = dataclasses.replace(base_transform, display_id=3, backing_scale=1.25, capture_crop=None)
    with pytest.raises(TransformInvalidated) as exc_info:
        base_transform.validate_against(multi)
    assert exc_info.value.changed_fields == ("display_id", "backing_scale", "capture_crop")

    with pytest.raises(TransformInvalidated) as exc_none:
        base_transform.validate_against(None)
    assert exc_none.value.changed_fields == ("transform",)

    with pytest.raises(TypeError):
        base_transform.validate_against({"display_id": 1})  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# 2. Independent Timing Functions
# ---------------------------------------------------------------------------


def test_preset_rates_and_exact_timing_identities():
    assert PRESET_RATES_PT_S == {"fast": 5200.0, "standard": 2600.0}

    # d = 0 -> 0.0 everywhere
    assert adjusted_distance_logarithmic(0.0) == 0.0
    assert duration_zero(0.0) == 0.0
    assert duration_zero(600.0) == 0.0
    for rate in PRESET_RATES_PT_S.values():
        assert duration_linear(0.0, rate) == 0.0
        assert duration_logarithmic(0.0, rate) == 0.0

    # d = 100 -> exact 600 * ln(2) / ln(7), strictly larger than 100
    expected_100 = 600.0 * math.log(2.0) / math.log(7.0)
    assert adjusted_distance_logarithmic(100.0) == pytest.approx(expected_100, rel=1e-12)
    assert adjusted_distance_logarithmic(100.0) > 100.0
    for rate in PRESET_RATES_PT_S.values():
        assert duration_logarithmic(100.0, rate) > duration_linear(100.0, rate)

    # d = 600 -> exact linear == logarithmic crossing
    assert adjusted_distance_logarithmic(600.0) == pytest.approx(600.0, rel=1e-12)
    for rate in (1000.0, 2600.0, 5200.0):
        assert duration_logarithmic(600.0, rate) == pytest.approx(duration_linear(600.0, rate), rel=1e-12)

    # d = 1200 -> d_adj < 1200, logarithmic strictly faster than linear
    assert adjusted_distance_logarithmic(1200.0) < 1200.0
    expected_1200 = 600.0 * math.log(13.0) / math.log(7.0)
    assert adjusted_distance_logarithmic(1200.0) == pytest.approx(expected_1200, rel=1e-12)
    for rate in PRESET_RATES_PT_S.values():
        assert duration_logarithmic(1200.0, rate) < duration_linear(1200.0, rate)

    # Fast preset is exactly half the duration of standard preset
    for d in (100.0, 600.0, 1200.0):
        assert duration_linear(d, PRESET_RATES_PT_S["fast"]) == pytest.approx(
            0.5 * duration_linear(d, PRESET_RATES_PT_S["standard"]), rel=1e-12
        )
        assert duration_logarithmic(d, PRESET_RATES_PT_S["fast"]) == pytest.approx(
            0.5 * duration_logarithmic(d, PRESET_RATES_PT_S["standard"]), rel=1e-12
        )


@pytest.mark.parametrize(
    "bad_distance",
    [True, False, -0.001, -100.0, float("nan"), float("inf"), float("-inf"), None, "100", 10**400],
)
def test_timing_functions_reject_invalid_distances(bad_distance):
    with pytest.raises(ValueError):
        adjusted_distance_logarithmic(bad_distance)
    with pytest.raises(ValueError):
        duration_logarithmic(bad_distance, 2600.0)
    with pytest.raises(ValueError):
        duration_linear(bad_distance, 2600.0)
    with pytest.raises(ValueError):
        duration_zero(bad_distance)


@pytest.mark.parametrize(
    "bad_rate",
    [True, False, 0, 0.0, -1.0, -2600.0, float("nan"), float("inf"), float("-inf"), None, "2600", 10**400],
)
def test_timing_functions_reject_invalid_rates(bad_rate):
    with pytest.raises(ValueError):
        duration_logarithmic(600.0, bad_rate)
    with pytest.raises(ValueError):
        duration_linear(600.0, bad_rate)
    with pytest.raises(ValueError):
        compute_duration("zero", 600.0, bad_rate)


def test_compute_duration_rejects_unknown_timing():
    with pytest.raises(ValueError, match="unknown timing"):
        compute_duration("fitts", 600.0, 2600.0)


# ---------------------------------------------------------------------------
# 3. Independent Easing Curves & Swapped-Curve Rejection
# ---------------------------------------------------------------------------


def test_easing_curve_endpoints_midpoints_and_monotonicity():
    for name, fn in EASING_CURVES.items():
        assert fn(0.0) == 0.0, name
        assert fn(1.0) == 1.0, name
        values = [fn(i / 200.0) for i in range(201)]
        assert all(0.0 <= v <= 1.0 for v in values), name
        assert all(values[i] <= values[i + 1] for i in range(len(values) - 1)), name

    assert ease_linear(0.5) == 0.5
    assert ease_smoothstep(0.5) == 0.5
    assert ease_spring(0.5) > 0.8
    expected_spring_half = (1.0 - (1.0 + 3.5) * math.exp(-3.5)) / (1.0 - 8.0 * math.exp(-7.0))
    assert ease_spring(0.5) == pytest.approx(expected_spring_half, rel=1e-12)


@pytest.mark.parametrize("bad_u", [True, False, -1e-6, 1.0 + 1e-6, float("nan"), float("inf"), None, "0.5"])
def test_easing_curves_reject_invalid_u(bad_u):
    for fn in EASING_CURVES.values():
        with pytest.raises(ValueError):
            fn(bad_u)


def test_validate_curve_profile_accepts_true_curves_and_rejects_all_swaps():
    grid = [i / 20.0 for i in range(21)]
    curves = {name: [(u, fn(u)) for u in grid] for name, fn in EASING_CURVES.items()}

    for name, pairs in curves.items():
        res = validate_curve_profile(pairs, name)
        assert res.valid is True
        assert res.expected_curve == name
        assert res.max_abs_error == pytest.approx(0.0, abs=1e-12)
        assert res.midpoint_value == pytest.approx(EASING_CURVES[name](0.5), abs=1e-12)
        # Also validate raw uniform scalar list form
        res_scalars = validate_curve_profile([p for _, p in pairs], name)
        assert res_scalars.valid is True

    # Every swapped pair must be rejected, explicitly including smoothstep <-> spring
    for actual_name, pairs in curves.items():
        for wrong_name in EASING_CURVES:
            if wrong_name == actual_name:
                continue
            with pytest.raises(CurveValidationError) as exc_info:
                validate_curve_profile(pairs, wrong_name)
            assert exc_info.value.expected_curve == wrong_name
            assert actual_name in str(exc_info.value)


def test_validate_curve_profile_rejects_bad_endpoints_non_monotonic_and_missing_interior():
    # Endpoints only (no interior sample) cannot verify curve identity
    with pytest.raises(CurveValidationError):
        validate_curve_profile([(0.0, 0.0), (1.0, 1.0)], "smoothstep")

    # Non-exact start or end endpoint
    with pytest.raises(CurveValidationError):
        validate_curve_profile([(0.0, 1e-9), (0.5, 0.5), (1.0, 1.0)], "smoothstep")
    with pytest.raises(CurveValidationError):
        validate_curve_profile([(0.0, 0.0), (0.5, 0.5), (1.0, 1.0 - 1e-9)], "smoothstep")

    # Non-monotonic progress dip
    with pytest.raises(CurveValidationError):
        validate_curve_profile(
            [(0.0, 0.0), (0.25, 0.4), (0.5, 0.3), (0.75, 0.8), (1.0, 1.0)],
            "smoothstep",
        )

    # Non-monotonic and duplicate parameter u
    with pytest.raises(CurveValidationError):
        validate_curve_profile(
            [(0.0, 0.0), (0.5, 0.5), (0.25, 0.5), (1.0, 1.0)],
            "smoothstep",
        )
    with pytest.raises(CurveValidationError):
        validate_curve_profile(
            [(0.0, 0.0), (0.5, 0.5), (0.5, 0.5), (1.0, 1.0)],
            "smoothstep",
        )

    # Out-of-bounds progress / NaN / bool / unknown curve
    with pytest.raises(CurveValidationError):
        validate_curve_profile([(0.0, 0.0), (0.5, 1.05), (1.0, 1.0)], "spring")
    with pytest.raises(CurveValidationError):
        validate_curve_profile([(0.0, 0.0), (0.5, float("nan")), (1.0, 1.0)], "smoothstep")
    with pytest.raises(CurveValidationError):
        validate_curve_profile([(0.0, False), (0.5, 0.5), (1.0, True)], "smoothstep")
    with pytest.raises(CurveValidationError):
        validate_curve_profile([(0.0, 0.0), (0.5, 0.5), (1.0, 1.0)], "unknown_curve")


# ---------------------------------------------------------------------------
# 4. Decoupled Trajectory Planner & Protected-Region Detours
# ---------------------------------------------------------------------------


def test_plan_trajectory_holds_spatial_path_constant_across_timing_changes(base_transform):
    obstacle = (450.0, 460.0, 100.0, 80.0)
    plan_lin_std = plan_trajectory(
        (200.0, 500.0),
        (1400.0, 500.0),
        transform=base_transform,
        timing="linear",
        easing="smoothstep",
        rate_pt_s=PRESET_RATES_PT_S["standard"],
        protected_regions=(obstacle,),
    )
    plan_log_std = plan_trajectory(
        (200.0, 500.0),
        (1400.0, 500.0),
        transform=base_transform,
        timing="logarithmic",
        easing="smoothstep",
        rate_pt_s=PRESET_RATES_PT_S["standard"],
        protected_regions=(obstacle,),
    )
    plan_log_fast = plan_trajectory(
        (200.0, 500.0),
        (1400.0, 500.0),
        transform=base_transform,
        timing="logarithmic",
        easing="smoothstep",
        rate_pt_s=PRESET_RATES_PT_S["fast"],
        protected_regions=(obstacle,),
    )

    assert plan_lin_std.spatial_path == plan_log_std.spatial_path == plan_log_fast.spatial_path
    assert plan_lin_std.admitted_arc == plan_log_std.admitted_arc == plan_log_fast.admitted_arc != 0.0
    assert plan_log_std.duration_s < plan_lin_std.duration_s
    assert plan_log_fast.duration_s == pytest.approx(0.5 * plan_log_std.duration_s, rel=1e-12)
    assert plan_lin_std.protected_crossings == plan_log_std.protected_crossings == 0


def test_plan_trajectory_holds_timing_constant_across_easing_changes(base_transform):
    plans = {
        easing_name: plan_trajectory(
            (200.0, 500.0),
            (800.0, 500.0),
            transform=base_transform,
            timing="logarithmic",
            easing=easing_name,
            rate_pt_s=PRESET_RATES_PT_S["standard"],
            arc=0.1,
        )
        for easing_name in ("linear", "smoothstep", "spring")
    }

    assert plans["linear"].duration_s == plans["smoothstep"].duration_s == plans["spring"].duration_s
    assert (
        plans["linear"].scheduled_times_s
        == plans["smoothstep"].scheduled_times_s
        == plans["spring"].scheduled_times_s
    )
    assert plans["linear"].spatial_path == plans["smoothstep"].spatial_path == plans["spring"].spatial_path

    # Each plan validates against its own curve and rejects swapped curves
    for name, plan in plans.items():
        validate_curve_profile(plan, name)
        for other in plans:
            if other != name:
                with pytest.raises(CurveValidationError):
                    validate_curve_profile(plan, other)


def test_plan_trajectory_protected_region_mirrored_arc_detour_and_footprint(base_transform):
    # Obstacle blocks straight line and positive-y side (+arc), forcing mirrored negative arc (-arc)
    asymmetric_obstacle = (420.0, 480.0, 160.0, 220.0)
    footprint = (-6.0, -6.0, 20.0, 20.0)
    plan = plan_trajectory(
        (200.0, 500.0),
        (800.0, 500.0),
        transform=base_transform,
        timing="logarithmic",
        easing="smoothstep",
        rate_pt_s=PRESET_RATES_PT_S["standard"],
        arc=0.0,
        protected_regions=(asymmetric_obstacle,),
        cursor_footprint=footprint,
    )
    assert plan.admitted_arc < 0.0
    assert plan.protected_crossings == 0
    assert 0.0 in plan.arcs_tried
    assert any(r["arc"] == 0.0 for r in plan.arcs_rejected)
    assert any(r["arc"] > 0.0 for r in plan.arcs_rejected)
    grown = [grow(asymmetric_obstacle, footprint)]
    assert first_crossing(list(plan.points), grown) is None


def test_plan_trajectory_refuses_endpoints_in_protected_or_impassable_wall(base_transform):
    # Target inside protected region
    with pytest.raises(PathRefused) as exc_target:
        plan_trajectory(
            (200.0, 500.0),
            (500.0, 500.0),
            transform=base_transform,
            timing="linear",
            easing="smoothstep",
            rate_pt_s=2600.0,
            protected_regions=((480.0, 480.0, 40.0, 40.0),),
        )
    assert exc_target.value.code == "target_in_protected"

    # Target outside raw region, but cursor footprint covers it
    with pytest.raises(PathRefused) as exc_fp:
        plan_trajectory(
            (200.0, 500.0),
            (475.0, 500.0),
            transform=base_transform,
            timing="linear",
            easing="smoothstep",
            rate_pt_s=2600.0,
            protected_regions=((480.0, 480.0, 40.0, 40.0),),
            cursor_footprint=(0.0, 0.0, 16.0, 16.0),
        )
    assert exc_fp.value.code == "footprint_covers_protected"

    # Full-height vertical wall spanning the entire window cannot be detoured
    wall = (480.0, 0.0, 40.0, 1000.0)
    with pytest.raises(PathRefused) as exc_wall:
        plan_trajectory(
            (200.0, 500.0),
            (800.0, 500.0),
            transform=base_transform,
            timing="linear",
            easing="smoothstep",
            rate_pt_s=2600.0,
            protected_regions=(wall,),
        )
    assert exc_wall.value.code in ("path_crosses_protected", "path_outside_window")
    assert len(exc_wall.value.arcs_tried) > 1
    assert len(exc_wall.value.arcs_rejected) == len(exc_wall.value.arcs_tried)


def test_plan_trajectory_reduced_motion_and_backend_pixel_transform_check(base_transform):
    plan = plan_trajectory(
        (200.0, 500.0),
        (800.0, 500.0),
        transform=base_transform,
        timing="logarithmic",
        easing="spring",
        rate_pt_s=2600.0,
        reduced_motion=True,
    )
    assert plan.duration_s == 0.0
    assert plan.effective_timing == "zero"
    assert plan.reduced_motion is True
    assert plan.admitted_arc == 0.0
    assert plan.points == ((200.0, 500.0), (800.0, 500.0))

    # Reduced motion still refuses direct crossing of a protected region
    with pytest.raises(PathRefused) as exc_rm:
        plan_trajectory(
            (200.0, 500.0),
            (800.0, 500.0),
            transform=base_transform,
            timing="logarithmic",
            easing="spring",
            rate_pt_s=2600.0,
            protected_regions=((450.0, 460.0, 100.0, 80.0),),
            reduced_motion=True,
        )
    assert exc_rm.value.code == "path_crosses_protected"

    # Backend pixel conversion validates current transform and never mutates planned global points
    pixels = plan.to_backend_pixels(current_transform=base_transform)
    assert pixels == (DesktopPixels(400.0, 1000.0, 2.0), DesktopPixels(1600.0, 1000.0, 2.0))
    assert plan.points == ((200.0, 500.0), (800.0, 500.0))

    shifted = dataclasses.replace(base_transform, backing_scale=1.5)
    with pytest.raises(TransformInvalidated):
        plan.to_backend_pixels(current_transform=shifted)


# ---------------------------------------------------------------------------
# 5. Synthetic Trial Harness (Scenarios a-h)
# ---------------------------------------------------------------------------


def test_trial_a_stationary_target_agrees_with_filmed_stationary(base_transform):
    filmed_ctx = base_transform.to_filmed(profile="natural")
    assert filmed_ctx.stationary((500.0, 400.0), (500.0, 400.0)) is True

    res = run_synthetic_trial(
        "stationary",
        (500.0, 400.0),
        (500.0, 400.0),
        transform=base_transform,
        timing="logarithmic",
        easing="smoothstep",
    )
    assert res.outcome == "stationary_no_post"
    assert res.confirmed is True
    assert res.plan.stationary is True
    assert res.plan.duration_s == 0.0
    assert res.posted_events == ()
    assert res.backend_pixel_points == ()
    assert res.protected_crossings == 0
    assert res.motion_telemetry is not None
    assert res.motion_telemetry["samples"] == 0
    assert res.motion_telemetry["capture_verified"] is False


def test_trial_d_drag_clean_release_and_zero_distance_drag_refusal(base_transform):
    res = run_synthetic_trial(
        "drag_clean",
        (250.0, 400.0),
        (850.0, 400.0),
        transform=base_transform,
        timing="logarithmic",
        easing="smoothstep",
        mode="drag",
    )
    assert res.outcome == "dropped"
    assert res.confirmed is True
    assert res.press_count == 1
    assert res.release_count == 1
    assert res.button_released is True
    assert res.escape_sent is False
    assert res.released_at == (850.0, 400.0)
    assert res.posted_events[0]["event"] == "down"
    assert res.posted_events[-1]["event"] == "up"
    assert all(e["event"] == "drag" for e in res.posted_events[1:-1])

    with pytest.raises(ValueError, match="non-zero"):
        run_synthetic_trial(
            "zero_drag",
            (250.0, 400.0),
            (250.0, 400.0),
            transform=base_transform,
            mode="drag",
        )


@pytest.mark.parametrize("scale", [1.0, 1.25, 1.5, 2.0])
def test_trial_e_normal_and_fractional_backing_scales_preserve_global_planning(base_transform, scale):
    t_ref = dataclasses.replace(base_transform, backing_scale=1.0)
    t_scale = dataclasses.replace(base_transform, backing_scale=scale)

    ref = run_synthetic_trial(
        "scale_ref",
        (200.0, 300.0),
        (800.0, 300.0),
        transform=t_ref,
        timing="logarithmic",
        easing="spring",
    )
    trial = run_synthetic_trial(
        f"scale_{scale}",
        (200.0, 300.0),
        (800.0, 300.0),
        transform=t_scale,
        timing="logarithmic",
        easing="spring",
    )
    assert trial.planned_global_points == ref.planned_global_points
    assert len(trial.backend_pixel_points) == len(trial.planned_global_points) - 1
    for pt, px in zip(trial.planned_global_points[1:], trial.backend_pixel_points, strict=True):
        assert px == desktop_pixels(pt[0], pt[1], scale)


def test_trial_f_mid_move_transform_change_invalidates_immediately(base_transform):
    changed = dataclasses.replace(base_transform, display_id=2, backing_scale=1.25)

    # Move mode: halts at mid_move_step without posting remaining samples
    move_res = run_synthetic_trial(
        "mid_move_change",
        (200.0, 500.0),
        (800.0, 500.0),
        transform=base_transform,
        mid_move_transform=changed,
        mid_move_step=5,
    )
    assert move_res.outcome == "transform_invalidated"
    assert move_res.invalidated is True
    assert move_res.confirmed is False
    assert move_res.invalidated_fields == ("display_id", "backing_scale")
    assert len(move_res.posted_events) == 4  # steps 1..4 posted before step 5 invalidated

    # Drag mode: mid-drag transform change also performs bounded cleanup release
    drag_res = run_synthetic_trial(
        "mid_drag_change",
        (200.0, 500.0),
        (800.0, 500.0),
        transform=base_transform,
        mode="drag",
        mid_move_transform=changed,
        mid_move_step=5,
    )
    assert drag_res.outcome == "transform_invalidated"
    assert drag_res.invalidated is True
    assert drag_res.confirmed is False
    assert drag_res.press_count == 1
    assert drag_res.release_count == 1
    assert drag_res.button_released is True
    assert drag_res.escape_sent is True


def test_trial_g_interrupted_hold_records_bounded_release_and_never_confirms(base_transform):
    # Pure hold interrupted
    hold_res = run_synthetic_trial(
        "interrupted_pure_hold",
        (300.0, 400.0),
        (300.0, 400.0),
        transform=base_transform,
        mode="hold",
        interrupt_at_step=0,
        interrupt_reason="cancelled",
    )
    assert hold_res.outcome == "interrupted_hold"
    assert hold_res.interrupted is True
    assert hold_res.confirmed is False
    assert hold_res.press_count == 1
    assert hold_res.release_count == 1
    assert hold_res.button_released is True
    assert hold_res.released_at == (300.0, 400.0)

    # Drag hold interrupted mid-travel
    drag_hold_res = run_synthetic_trial(
        "interrupted_drag_hold",
        (300.0, 400.0),
        (900.0, 400.0),
        transform=base_transform,
        mode="drag",
        interrupt_at_step=4,
        interrupt_reason="foreign_input",
    )
    assert drag_hold_res.outcome == "interrupted_hold"
    assert drag_hold_res.interrupted is True
    assert drag_hold_res.confirmed is False
    assert drag_hold_res.press_count == 1
    assert drag_hold_res.release_count == 1
    assert drag_hold_res.button_released is True
    assert drag_hold_res.escape_sent is True
    assert drag_hold_res.released_at != (900.0, 400.0)

    # Drag interrupted at step 0 (during initial press hold, before any drag travel)
    drag_pre_travel = run_synthetic_trial(
        "interrupted_drag_before_travel",
        (300.0, 400.0),
        (900.0, 400.0),
        transform=base_transform,
        mode="drag",
        interrupt_at_step=0,
        interrupt_reason="cancelled_before_travel",
    )
    assert drag_pre_travel.outcome == "interrupted_hold"
    assert drag_pre_travel.confirmed is False
    assert drag_pre_travel.press_count == 1
    assert drag_pre_travel.release_count == 1
    assert drag_pre_travel.released_at == (300.0, 400.0)
    assert drag_pre_travel.escape_sent is True

    # Move interrupted at step 0 (before any move post)
    move_pre_post = run_synthetic_trial(
        "interrupted_move_before_post",
        (300.0, 400.0),
        (900.0, 400.0),
        transform=base_transform,
        mode="move",
        interrupt_at_step=0,
    )
    assert move_pre_post.outcome == "interrupted"
    assert move_pre_post.confirmed is False
    assert move_pre_post.posted_events == ()


@pytest.mark.parametrize(
    "kwargs",
    [
        {"mode": "teleport"},
        {"configured_fps": 0.0},
        {"configured_fps": True},
        {"post_jitter_s": (float("nan"),)},
        {"post_jitter_s": (False,)},
        {"drop_frame_indices": (-1,)},
        {"drop_frame_indices": (True,)},
        {"mid_move_step": 0},
        {"mid_move_step": True},
        {"interrupt_at_step": -1},
        {"interrupt_at_step": False},
    ],
)
def test_run_synthetic_trial_rejects_invalid_harness_parameters(base_transform, kwargs):
    with pytest.raises((ValueError, TypeError)):
        run_synthetic_trial(
            "invalid_params",
            (200.0, 300.0),
            (600.0, 300.0),
            transform=base_transform,
            **kwargs,
        )


def test_trial_h_frame_drops_and_absent_decoded_frames_never_infer_cadence_from_config(base_transform):
    # Simulated consecutive frame drops with post jitter
    res_drops = run_synthetic_trial(
        "frame_drops",
        (200.0, 500.0),
        (1400.0, 500.0),
        transform=base_transform,
        timing="linear",
        easing="smoothstep",
        configured_fps=60.0,
        post_jitter_s=(0.002, 0.004, 0.001, 0.005),
        drop_frame_indices=(4, 5, 6),
        include_decoded_frames=True,
    )
    cad = res_drops.cadence
    assert cad.configured_fps == 60.0
    assert cad.cadence_inferred_from_config is False
    assert cad.capture_verified is False
    assert cad.decoded_evidence_present is True
    assert cad.dropped_frame_indices == (4, 5, 6)
    assert cad.dropped_frame_count == 3
    assert cad.decoded_frame_times_s is not None
    assert cad.decoded_frame_max_gap_s == pytest.approx(4.0 / 60.0, rel=1e-9)
    assert cad.decoded_effective_fps is not None
    assert cad.decoded_effective_fps < cad.configured_fps
    assert cad.decoded_cadence_matches_configured is False
    # Scheduled, observed post, and decoded frame time series are all distinct
    assert cad.scheduled_times_s != cad.observed_post_times_s
    assert cad.observed_post_times_s != cad.decoded_frame_times_s
    assert cad.scheduled_times_s != cad.decoded_frame_times_s

    # Absent decoded frames: NEVER infer decoded FPS from configured_fps
    res_no_decoded = run_synthetic_trial(
        "no_decoded",
        (200.0, 500.0),
        (1400.0, 500.0),
        transform=base_transform,
        timing="linear",
        easing="smoothstep",
        configured_fps=60.0,
        include_decoded_frames=False,
    )
    cad_none = res_no_decoded.cadence
    assert cad_none.configured_fps == 60.0
    assert cad_none.decoded_evidence_present is False
    assert cad_none.decoded_frame_times_s is None
    assert cad_none.decoded_frame_max_gap_s is None
    assert cad_none.decoded_effective_fps is None
    assert cad_none.decoded_cadence_matches_configured is None
    assert cad_none.cadence_inferred_from_config is False
    assert cad_none.capture_verified is False

    # Dropping all frames leaves decoded_effective_fps None (no crash, no config fallback)
    res_all_dropped = run_synthetic_trial(
        "all_frames_dropped",
        (200.0, 500.0),
        (800.0, 500.0),
        transform=base_transform,
        configured_fps=30.0,
        drop_frame_indices=tuple(range(100)),
        include_decoded_frames=True,
    )
    assert res_all_dropped.cadence.decoded_frame_times_s == ()
    assert res_all_dropped.cadence.decoded_effective_fps is None
    assert res_all_dropped.cadence.decoded_cadence_matches_configured is False


# ---------------------------------------------------------------------------
# 6. Full Offline Motion Study Execution & Profile Non-Mutation
# ---------------------------------------------------------------------------


def test_run_offline_motion_study_reports_keep_offline_and_preserves_existing_profiles():
    before_profiles = performance.describe()
    before_default = performance.DEFAULT_PROFILE
    before_names = performance.PROFILE_NAMES

    report = run_offline_motion_study()

    # Must be cleanly JSON-serializable
    encoded = json.dumps(report)
    assert len(encoded) > 0

    assert report["schema"] == "footwork.motion_study/1"
    assert report["adoption_decision"] == ADOPTION_DECISION_KEEP_OFFLINE == "keep_offline"
    assert report["default_profile"] == "legacy"
    assert report["all_invariants_passed"] is True

    # Timing & easing & decoupling invariants
    assert all(report["timing_identities"]["checks"].values())
    assert all(report["easing_identities"]["checks"].values())
    assert all(report["decoupling_checks"].values())

    # All 8 required scenarios present and verified
    scenarios = report["scenarios"]
    assert set(scenarios) == {
        "a_stationary_target",
        "b_distance_matrix",
        "c_protected_region_detour",
        "d_drag_clean_release",
        "e_backing_scales",
        "f_mid_move_transform_change",
        "g_interrupted_hold",
        "h_simulated_frame_drops",
    }
    assert scenarios["a_stationary_target"]["outcome"] == "stationary_no_post"
    assert set(scenarios["b_distance_matrix"]) == {"100pt", "600pt", "1200pt"}
    assert scenarios["c_protected_region_detour"]["trial"]["protected_crossings"] == 0
    assert scenarios["c_protected_region_detour"]["independent_crossing_hit"] is None
    assert scenarios["d_drag_clean_release"]["outcome"] == "dropped"
    assert scenarios["d_drag_clean_release"]["confirmed"] is True
    assert scenarios["e_backing_scales"]["global_points_invariant_across_scales"] is True
    assert set(scenarios["e_backing_scales"]["trials"]) == {"1.0x", "1.25x", "1.5x", "2.0x"}
    assert scenarios["f_mid_move_transform_change"]["invalidated"] is True
    assert scenarios["f_mid_move_transform_change"]["confirmed"] is False
    assert scenarios["g_interrupted_hold"]["interrupted"] is True
    assert scenarios["g_interrupted_hold"]["button_released"] is True
    assert scenarios["g_interrupted_hold"]["confirmed"] is False
    assert scenarios["h_simulated_frame_drops"]["cadence"]["dropped_frame_count"] == 3
    assert scenarios["h_simulated_frame_drops"]["cadence"]["cadence_inferred_from_config"] is False

    # Existing performance profiles are completely unchanged
    assert performance.describe() == before_profiles
    assert performance.DEFAULT_PROFILE == before_default == "legacy"
    assert performance.PROFILE_NAMES == before_names
    assert set(report["profile_comparison"]) == set(before_names)
