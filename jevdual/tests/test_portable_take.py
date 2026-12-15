"""Offline checks of the registered analysis and admission seam. No real planner calls."""

from types import SimpleNamespace as Record

import pytest

from evals import portable_take as battery


def invented_rows():
    # Legacy already has a five millisecond size effect here. Subtract it before bootstrapping.
    return [
        {
            "distance_pt": d,
            "seed": s,
            "width_pt": w,
            "arm": arm,
            "duration_ms": 100 + s + (5 + ((d - 200) / 100 if arm == "precise" else 0) if w == 12 else 0),
            "endpoint_error_pt": 0,
            "status": "observed",
        }
        for d, s, w, arm in battery.SLOTS
    ]


def test_paired_difference_and_nearest_rank_interval_over_distances():
    result = battery.analyze(invented_rows())
    assert result["observed_requests"] == 36
    assert result["complete_arm_pairs"] == 18
    assert result["paired_repeats"] == 9
    assert [d["effect_ms"] for d in result["by_distance"]] == [2, 4, 6]
    assert result["mean_effect_ms"] == 4
    # Resampling three distances, the all-smallest and all-largest draws each occur about 1/27.
    assert result["interval_95_ms"] == [2, 6]
    assert result["continue_opt_in"]


@pytest.mark.parametrize("failure", ["missing", "refused", "error"])
def test_incomplete_quartet_excluded_in_both_arms_blocks_decision(failure):
    rows = invented_rows()
    rows[1]["duration_ms"] = 100000
    if failure == "missing":
        del rows[0]
    else:
        rows[0]["status"] = failure
    result = battery.analyze(rows)
    assert result["missing_or_excluded_slots"] == [(400, 11, 12, "legacy")]
    assert result["excluded_distance_seeds"] == [(400, 11)]
    assert result["by_distance"][0]["paired_repeats"] == 2
    assert result["complete_arm_pairs"] == 17
    assert result["paired_repeats"] == 8
    assert result["mean_effect_ms"] == 4
    assert result["crashes"] == (failure == "error")
    assert not result["continue_opt_in"]


def test_no_usable_pairs_has_no_estimate_or_interval():
    result = battery.analyze([])
    assert result["mean_effect_ms"] is result["interval_95_ms"] is None
    assert result["max_endpoint_error_pt"] is None
    assert not result["continue_opt_in"]


def test_duplicate_request_is_never_an_additional_repeat():
    rows = invented_rows()
    with pytest.raises(ValueError, match="duplicate"):
        battery.analyze(rows + [rows[0]])


def test_guardrail_is_inclusive_and_positive_mean_alone_is_insufficient():
    rows = invented_rows()
    rows[0]["endpoint_error_pt"] = 1.5
    assert battery.analyze(rows)["continue_opt_in"]
    rows[0]["endpoint_error_pt"] += 0.001
    assert not battery.analyze(rows)["continue_opt_in"]
    rows[0]["endpoint_error_pt"] = 0
    for row in rows:
        if row["arm"] == "precise" and row["width_pt"] == 12:
            row["duration_ms"] -= 2
    result = battery.analyze(rows)
    assert result["mean_effect_ms"] == 2
    assert result["interval_95_ms"][0] == 0
    assert not result["continue_opt_in"]


def fake_sdk(*, gap=0.01, error=0.0, fail=False):
    def plan(params, request):
        if fail:
            raise RuntimeError("private diagnostic")
        assert request.seed == "11"
        assert params.timing == "DELIBERATE"
        assert params.arc_size == 0.05
        return Record(
            samples=lambda: [
                Record(x=request.from_point.x, y=request.from_point.y, t=0),
                Record(x=request.to_point.x + error, y=request.to_point.y, t=gap),
            ],
            duration=lambda: 0.08,
            target_known=lambda: request.target is not None,
        )

    return Record(
        default_cursor_motion_params=Record,
        CursorMotionPoint=Record,
        CursorMotionRect=Record,
        CursorMoveRequest=Record,
        CursorMotionTiming=Record(DELIBERATE="DELIBERATE"),
        plan_cursor_move=plan,
    )


@pytest.mark.parametrize("arm", ["legacy", "precise"])
def test_uses_original_duration_and_endpoint_before_correction(arm):
    row = battery.measure(fake_sdk(error=2), 400, 11, 12, arm)
    assert row["status"] == "observed"
    assert row["target_rect_pt"] == ((494, 494, 12, 12) if arm == "precise" else None)
    assert row["duration_ms"] == 80
    assert row["admitted_last_ms"] == 10
    assert row["admitted_end_pt"] == (500, 500)
    assert row["raw_end_pt"] == (502, 500)
    assert row["endpoint_error_pt"] == 2


@pytest.mark.parametrize("arm", ["legacy", "precise"])
def test_real_admission_and_error_privacy(arm):
    row = battery.measure(fake_sdk(gap=0.1), 400, 11, 12, arm)
    assert row["status"] == "refused" and row["code"] == "schedule_exceeds_gap"
    row = battery.measure(fake_sdk(fail=True), 400, 11, 12, arm)
    assert row["status"] == "error" and row["code"] == "RuntimeError"
    assert "private diagnostic" not in str(row)
