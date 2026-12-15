"""Unit tests for the deterministic 24-run film-visible-pacing-v2 scorer."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from evals.film_take import v2_analysis
from scripts.linux.v2_schedule import schedule

_BUNDLE_SHA256 = {
    "capture": "a" * 64,
    "frames": "b" * 64,
    "pointer-gestures": "c" * 64,
    "proof-session": "d" * 64,
    "take": "e" * 64,
    "take-binding": "f" * 64,
    "take-events": "0" * 64,
    "video": "1" * 64,
}


def _make_run(
    index: int,
    slug: str,
    *,
    name_empty: int,
    city_empty: int,
    take_ns: int,
    move_ns: int,
    py_cpu: tuple[float, float],
    desk_cpu: tuple[float, float],
    intermediate: int = 0,
    send_sep_ms: float = 0.0,
    bursts: list[int] | None = None,
) -> dict[str, Any]:
    arm, layout = slug.split("_", 1)
    block = (index - 1) // 6 + 1
    return {
        "index": index,
        "block": block,
        "arm": arm,
        "layout": layout,
        "app": layout,
        "complete": True,
        "reason": None,
        "capture_fps": 30,
        "steps": [[i * 20, i * 20 + 10] for i in range(9)],
        "focus_transitions": 2,
        "single_save_verified_by_guest": True,
        "guest_checks": True,
        "guardrail_failures": [],
        "bursts": list(bursts) if bursts is not None else ([2, 2] if arm == "pmixed" else [1, 1]),
        "empty_frames": name_empty + city_empty,
        "fields": {
            "name": {
                "empty_frames": name_empty,
                "intermediate_frames": intermediate,
                "send_separation_ms": send_sep_ms,
            },
            "city": {
                "empty_frames": city_empty,
                "intermediate_frames": intermediate,
                "send_separation_ms": send_sep_ms,
            },
        },
        "timing": {
            "take_ns": take_ns,
            "movement_posting_ns": move_ns,
            "between_actions_ns": [500_000_000] * 8,
        },
        "cinema": {
            "arrivals": 7,
            "aligned_arrivals": 7,
            "poster_gates": {"G1": True, "G2": True, "G3": True, "G4": True, "G6": None},
            "capture_gates": {"G1": True, "G5": True, "G7": True, "G8": True, "G9": True},
            "capture_verified": False,
            "proof_verdict": "unverifiable",
        },
        "project": {
            "reopened": True,
            "rejected_edits": 3,
            "sha256": dict(_BUNDLE_SHA256),
        },
        "rejected_changes": ["worker", "guard", "ledger", "source", "members", "schedule"],
        "worker": {"dispatches": 9},
        "cpu": {
            "user_system_s": {
                "python": list(py_cpu),
                "desktop": list(desk_cpu),
            },
        },
    }


def _make_passing_series() -> list[dict[str, Any]]:
    """Construct a clean 24-run series where H1, H2, and H3 all pass."""
    runs: list[dict[str, Any]] = []
    for idx, slug in enumerate(schedule(), 1):
        arm, layout = slug.split("_", 1)
        if arm == "flow":
            # Harbor: 60+60 = 120 frames (4.0s), Folio: 50+50 = 100 frames (3.333s)
            empty = 60 if layout == "harbor" else 50
            runs.append(
                _make_run(
                    idx, slug, name_empty=empty, city_empty=empty,
                    take_ns=24_000_000_000, move_ns=3_400_000_000,
                    py_cpu=(14.0, 2.0), desk_cpu=(2.0, 2.0),  # 20.0 CPU-s
                )
            )
        elif arm == "pflow":
            # 0.50x of flow on both layouts; 0.70x take_ns; 0.50x python+desktop CPU
            empty = 30 if layout == "harbor" else 25
            runs.append(
                _make_run(
                    idx, slug, name_empty=empty, city_empty=empty,
                    take_ns=16_800_000_000, move_ns=3_400_000_000,
                    py_cpu=(7.0, 1.0), desk_cpu=(1.0, 1.0),  # 10.0 CPU-s
                )
            )
        else:
            # pmixed: 1.033x of pflow on harbor (31/30), 1.04x on folio (26/25) -> 0.518x of flow
            empty = 31 if layout == "harbor" else 26
            runs.append(
                _make_run(
                    idx, slug, name_empty=empty, city_empty=empty,
                    take_ns=17_200_000_000, move_ns=3_450_000_000,
                    py_cpu=(7.5, 1.0), desk_cpu=(1.0, 1.0),  # 10.5 CPU-s (0.525x)
                    intermediate=4, send_sep_ms=120.0, bursts=[2, 2],
                )
            )
    return runs


def test_passing_series_selects_pmixed_by_precedence() -> None:
    runs = _make_passing_series()
    report = v2_analysis.analyze_v2_series(runs)

    assert report["scheduled_runs"] == 24
    assert all(report["arms"][arm]["all_gates_passed"] == 8 for arm in ("flow", "pflow", "pmixed"))
    assert report["hypotheses"]["h1"]["passed"] is True
    assert report["hypotheses"]["h1"]["pflow_python_desktop_cpu_ratio"] == pytest.approx(0.50)
    assert report["hypotheses"]["h1"]["pmixed_python_desktop_cpu_ratio"] == pytest.approx(0.525)
    assert report["hypotheses"]["h2"]["qualified"] is True
    assert report["hypotheses"]["h3"]["qualified"] is True
    assert report["hypotheses"]["h3"]["intermediate_fields"] == 16
    assert report["hypotheses"]["h3"]["median_inter_burst_ms"] == pytest.approx(120.0)
    assert report["decision"]["pflow_qualified"] is True
    assert report["decision"]["pmixed_qualified"] is True
    assert report["decision"]["selected_arm"] == "pmixed"
    assert report["decision"]["adopted"] is True


def test_pflow_selected_when_pmixed_misses_inter_burst_median() -> None:
    runs = _make_passing_series()
    for run in runs:
        if run["arm"] == "pmixed":
            run["fields"]["name"]["send_separation_ms"] = 152.0
            run["fields"]["city"]["send_separation_ms"] = 154.0

    report = v2_analysis.analyze_v2_series(runs)
    assert report["hypotheses"]["h2"]["qualified"] is True
    assert report["hypotheses"]["h3"]["inter_burst_ok"] is False
    assert report["hypotheses"]["h3"]["median_inter_burst_ms"] == pytest.approx(153.0)
    assert report["hypotheses"]["h3"]["qualified"] is False
    assert report["decision"]["selected_arm"] == "pflow"
    assert report["decision"]["adopted"] is True


@pytest.mark.parametrize("defect", ["missing_intermediate", "wrong_bursts", "move_drift", "slow_vs_pflow"])
def test_pflow_selected_when_pmixed_misses_other_h3_guards(defect: str) -> None:
    runs = _make_passing_series()
    pmixed_runs = [r for r in runs if r["arm"] == "pmixed"]
    if defect == "missing_intermediate":
        pmixed_runs[0]["fields"]["city"]["intermediate_frames"] = 0
    elif defect == "wrong_bursts":
        pmixed_runs[0]["bursts"] = [1, 2]
    elif defect == "move_drift":
        for r in pmixed_runs:
            if r["layout"] == "folio":
                r["timing"]["movement_posting_ns"] = 3_700_000_000  # +8.8% vs pflow
    elif defect == "slow_vs_pflow":
        for r in pmixed_runs:
            if r["layout"] == "harbor":
                r["fields"]["name"]["empty_frames"] = 33
                r["fields"]["city"]["empty_frames"] = 33
                r["empty_frames"] = 66  # 33/30 = 1.10x > 1.08x

    report = v2_analysis.analyze_v2_series(runs)
    assert report["hypotheses"]["h2"]["qualified"] is True
    assert report["hypotheses"]["h3"]["qualified"] is False
    assert report["decision"]["selected_arm"] == "pflow"


@pytest.mark.parametrize("gate_failure", ["g2", "g3", "playback_stall", "recording_interrupted"])
def test_single_flow_baseline_failure_disqualifies_all_adoption(gate_failure: str) -> None:
    runs = _make_passing_series()
    flow_run = next(r for r in runs if r["arm"] == "flow")
    if gate_failure == "g2":
        flow_run["cinema"]["poster_gates"]["G2"] = False
    elif gate_failure == "g3":
        flow_run["cinema"]["poster_gates"]["G3"] = False
    else:
        flow_run["complete"] = False
        flow_run["reason"] = gate_failure
        flow_run.pop("fields")
        flow_run.pop("timing")
        flow_run.pop("cinema")
        flow_run.pop("project")

    report = v2_analysis.analyze_v2_series(runs)
    assert report["arms"]["flow"]["all_gates_passed"] == 7
    assert report["decision"]["baseline_gates_ok"] is False
    assert report["decision"]["pflow_qualified"] is False
    assert report["decision"]["pmixed_qualified"] is False
    assert report["decision"]["selected_arm"] == "flow"
    assert report["decision"]["adopted"] is False
    assert report["hypotheses"]["h1"]["all_24_motion_passed"] is False

    # Diagnostic matched-pair ratios still compute cleanly on available complete pairs.
    expected_pairs = 7 if gate_failure in ("playback_stall", "recording_interrupted") else 8
    assert report["contrasts"]["pflow_vs_flow"]["matched_pairs"] == expected_pairs
    assert report["contrasts"]["pflow_vs_flow"]["pooled_first_ratio"] == pytest.approx(0.50)


def test_single_pmixed_playback_stall_disqualifies_globally_while_g2_only_disqualifies_pmixed() -> None:
    # 1. A playback_stall anywhere in the 24-run series disqualifies adoption globally.
    stall_runs = _make_passing_series()
    pm = next(r for r in stall_runs if r["arm"] == "pmixed")
    pm["complete"] = False
    pm["reason"] = "playback_stall"
    pm.pop("fields")
    pm.pop("timing")
    pm.pop("cinema")
    pm.pop("project")

    stall_report = v2_analysis.analyze_v2_series(stall_runs)
    assert stall_report["hypotheses"]["h1"]["total_playback_stalls"] == 1
    assert stall_report["decision"]["selected_arm"] == "flow"
    assert stall_report["decision"]["adopted"] is False

    # 2. A G2-only miss on pmixed disqualifies pmixed while pflow (8/8) still qualifies.
    g2_runs = _make_passing_series()
    pm2 = next(r for r in g2_runs if r["arm"] == "pmixed")
    pm2["cinema"]["poster_gates"]["G2"] = False
    g2_report = v2_analysis.analyze_v2_series(g2_runs)
    assert g2_report["arms"]["pmixed"]["all_gates_passed"] == 7
    assert g2_report["decision"]["pmixed_qualified"] is False
    assert g2_report["decision"]["pflow_qualified"] is True
    assert g2_report["decision"]["selected_arm"] == "pflow"


@pytest.mark.parametrize("tamper_kind", ["missing_tamper_control", "edited_registration", "missing_member", "not_reopened"])
def test_tamper_or_demogeek_reopen_failure_disqualifies_arm(tamper_kind: str) -> None:
    runs = _make_passing_series()
    pflow_run = next(r for r in runs if r["arm"] == "pflow")
    if tamper_kind == "missing_tamper_control":
        pflow_run["rejected_changes"] = ["worker", "guard", "ledger", "source", "members"]
    elif tamper_kind == "edited_registration":
        pflow_run["project"]["rejected_edits"] = 2
    elif tamper_kind == "missing_member":
        del pflow_run["project"]["sha256"]["take-binding"]
    elif tamper_kind == "not_reopened":
        pflow_run["project"]["reopened"] = False

    report = v2_analysis.analyze_v2_series(runs)
    assert report["arms"]["pflow"]["all_gates_passed"] == 7
    assert report["decision"]["pflow_qualified"] is False
    # pmixed also depends on pflow passing all 8/8 gates as its reference arm.
    assert report["decision"]["pmixed_qualified"] is False
    assert report["decision"]["selected_arm"] == "flow"


def test_schedule_validation_rejects_missing_reordered_or_replaced_runs() -> None:
    runs = _make_passing_series()

    # Missing run (23 instead of 24)
    with pytest.raises(v2_analysis.ScheduleValidationError, match="expected 24"):
        v2_analysis.analyze_v2_series(runs[:-1])

    # Reordered runs (swap 1 and 2)
    swapped = list(runs)
    swapped[0], swapped[1] = swapped[1], swapped[0]
    with pytest.raises(v2_analysis.ScheduleValidationError, match="index"):
        v2_analysis.analyze_v2_series(swapped)

    # Replaced run with wrong arm/layout at index 5
    replaced = _make_passing_series()
    replaced[4]["arm"] = "flow"
    with pytest.raises(v2_analysis.ScheduleValidationError, match="expected"):
        v2_analysis.analyze_v2_series(replaced)

    # Wrong block label
    bad_block = _make_passing_series()
    bad_block[6]["block"] = 1
    with pytest.raises(v2_analysis.ScheduleValidationError, match="block"):
        v2_analysis.analyze_v2_series(bad_block)


def test_exact_paired_block_ratio_math_and_paired_wins_gate() -> None:
    runs = _make_passing_series()
    # Set exact asymmetric flow/pflow values on Harbor blocks 1..4 so pflow wins only 2/4
    # Harbor pairs (blocks 1 & 2) while still having pooled ratio <= 0.55.
    harbor_flow = {1: 100, 2: 100, 3: 20, 4: 20}  # sum = 240 (480 frames total both fields)
    harbor_pflow = {1: 20, 2: 20, 3: 25, 4: 25}  # sum = 90 (180 frames -> 180/480 = 0.375x!)
    for r in runs:
        if r["layout"] == "harbor" and r["arm"] == "flow":
            val = harbor_flow[r["block"]]
            r["fields"]["name"]["empty_frames"] = val
            r["fields"]["city"]["empty_frames"] = val
            r["empty_frames"] = 2 * val
        elif r["layout"] == "harbor" and r["arm"] == "pflow":
            val = harbor_pflow[r["block"]]
            r["fields"]["name"]["empty_frames"] = val
            r["fields"]["city"]["empty_frames"] = val
            r["empty_frames"] = 2 * val

    report = v2_analysis.analyze_v2_series(runs, v1_flow_python_desktop_cpu_s=17.55)
    harbor = report["contrasts"]["pflow_vs_flow"]["by_layout"]["harbor"]
    folio = report["contrasts"]["pflow_vs_flow"]["by_layout"]["folio"]

    # Harbor pooled ratio = 180 / 480 = 0.375, Folio = 200 / 400 = 0.50, Overall = 380 / 880
    assert harbor["first_ratio"] == pytest.approx(180 / 480)
    assert folio["first_ratio"] == pytest.approx(0.50)
    assert report["contrasts"]["pflow_vs_flow"]["pooled_first_ratio"] == pytest.approx(380 / 880)
    assert harbor["paired_wins"] == 2
    assert folio["paired_wins"] == 4
    assert [b["win"] for b in harbor["blocks"]] == [True, True, False, False]

    # Paired wins gate (< 3/4 on Harbor) blocks H2 even though pooled ratio 0.4318 <= 0.55!
    assert report["hypotheses"]["h2"]["pooled_first_ok"] is True
    assert report["hypotheses"]["h2"]["per_layout_first_ok"] is True
    assert report["hypotheses"]["h2"]["paired_wins_ok"] is False
    assert report["hypotheses"]["h2"]["qualified"] is False

    # H1 checked against explicit v1_flow_python_desktop_cpu_s reference (10.0 / 17.55 = 0.5698 <= 0.60)
    assert report["hypotheses"]["h1"]["cpu_reference"] == "v1_flow"
    assert report["hypotheses"]["h1"]["pflow_python_desktop_cpu_ratio"] == pytest.approx(10.0 / 17.55)
    assert report["hypotheses"]["h1"]["passed"] is True


def test_cli_loads_jsonl_and_prints_report(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    jsonl = tmp_path / "runs.jsonl"
    jsonl.write_text("\n".join(json.dumps(r) for r in _make_passing_series()) + "\n", encoding="utf-8")
    rc = v2_analysis.main([str(jsonl)])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["decision"]["selected_arm"] == "pmixed"
    assert v2_analysis.main([]) == 2
