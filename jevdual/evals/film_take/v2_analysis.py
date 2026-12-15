"""Deterministic scorer, paired-block contrasts, and adoption gates for film-visible-pacing-v2.

Implements the preregistered rules in ``docs/experiments/film-visible-pacing-v2.md`` for the
24-run balanced schedule in ``scripts/linux/v2_schedule.py``.

Failed and incomplete runs stay in the denominator for adoption decisions. Diagnostic matched-pair
ratios are computed separately over available complete pairs and never override a missed gate.
"""

from __future__ import annotations

import json
import math
import statistics
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from scripts.linux.v2_schedule import ARMS, LAYOUTS, schedule

REQUIRED_POSTER_GATES = ("G1", "G2", "G3", "G4")
REQUIRED_CAPTURE_GATES = ("G1", "G5", "G7", "G8", "G9")
REQUIRED_BUNDLE_MEMBERS = frozenset({
    "capture",
    "frames",
    "pointer-gestures",
    "proof-session",
    "take",
    "take-binding",
    "take-events",
    "video",
})
REQUIRED_TAMPER_CONTROLS = frozenset({
    "worker",
    "guard",
    "ledger",
    "source",
    "members",
    "schedule",
})
REQUIRED_EDITED_REGISTRATION_CONTROLS = 3
REQUIRED_ACTIONS = 9
REQUIRED_FOCUS_TRANSITIONS = 2
REQUIRED_MOVING_ARRIVALS = 7
EXPECTED_RUNS = 24
RUNS_PER_BLOCK = 6
RUNS_PER_ARM = 8
BLOCKS = (1, 2, 3, 4)

# Preregistered thresholds from docs/experiments/film-visible-pacing-v2.md
H1_MAX_PY_DESKTOP_CPU_RATIO = 0.60
H2_MAX_POOLED_FIRST_RATIO = 0.55
H2_MAX_LAYOUT_FIRST_RATIO = 0.60
H2_MIN_LAYOUT_PAIRED_WINS = 3
H2_MAX_LAYOUT_TAKE_RATIO = 0.75
H3_MAX_POOLED_VS_PFLOW_FIRST_RATIO = 1.05
H3_MAX_LAYOUT_VS_PFLOW_FIRST_RATIO = 1.08
H3_MAX_INTER_BURST_MEDIAN_MS = 150.0
H3_MAX_MOVE_DEVIATION = 0.05


class ScheduleValidationError(ValueError):
    """Raised when a run list does not match the registered 24-run v2 schedule."""


def _is_finite_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _is_nonneg_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _layout_of(run: Mapping[str, Any]) -> str | None:
    layout = run.get("layout")
    if isinstance(layout, str):
        return layout
    app = run.get("app")
    return app if isinstance(app, str) else None


def validate_schedule(runs: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """Verify exact 24-run alignment against ``scripts/linux/v2_schedule.py``.

    Rejects missing, extra, duplicate, reordered, or replaced attempts.
    """
    expected = schedule()
    if len(runs) != EXPECTED_RUNS:
        raise ScheduleValidationError(f"expected {EXPECTED_RUNS} scheduled runs, got {len(runs)}")
    seen_indices: set[int] = set()
    ordered: list[Mapping[str, Any]] = []
    for pos, run in enumerate(runs, 1):
        idx = run.get("index")
        if not isinstance(idx, int) or isinstance(idx, bool) or idx != pos:
            raise ScheduleValidationError(
                f"run at position {pos} has index {idx!r}; runs must be ordered 1..{EXPECTED_RUNS}"
            )
        if idx in seen_indices:
            raise ScheduleValidationError(f"duplicate run index {idx}")
        seen_indices.add(idx)

        expected_block = (pos - 1) // RUNS_PER_BLOCK + 1
        block = run.get("block")
        if not isinstance(block, int) or isinstance(block, bool) or block != expected_block:
            raise ScheduleValidationError(
                f"run {pos} has block {block!r}, expected {expected_block}"
            )

        arm = run.get("arm")
        layout = _layout_of(run)
        if not isinstance(arm, str) or not isinstance(layout, str):
            raise ScheduleValidationError(
                f"run {pos} missing arm/layout ({arm!r}, {layout!r})"
            )
        slug = f"{arm}_{layout}"
        if slug != expected[pos - 1]:
            raise ScheduleValidationError(
                f"run {pos} is {slug!r}, expected {expected[pos - 1]!r}"
            )
        ordered.append(run)
    return ordered


def _extract_metrics(run: Mapping[str, Any]) -> dict[str, Any] | None:
    """Extract numeric primary/secondary metrics from a completed run, or None if unreadable."""
    fields = run.get("fields")
    timing = run.get("timing")
    if not isinstance(fields, Mapping) or not isinstance(timing, Mapping):
        return None
    name_f = fields.get("name")
    city_f = fields.get("city")
    if not isinstance(name_f, Mapping) or not isinstance(city_f, Mapping):
        return None

    fps = run.get("capture_fps", 30)
    if not _is_finite_number(fps) or fps <= 0:
        return None
    name_empty = name_f.get("empty_frames")
    city_empty = city_f.get("empty_frames")
    name_inter = name_f.get("intermediate_frames")
    city_inter = city_f.get("intermediate_frames")
    name_sep = name_f.get("send_separation_ms", 0.0)
    city_sep = city_f.get("send_separation_ms", 0.0)
    if not (
        _is_nonneg_int(name_empty)
        and _is_nonneg_int(city_empty)
        and _is_nonneg_int(name_inter)
        and _is_nonneg_int(city_inter)
        and _is_finite_number(name_sep)
        and name_sep >= 0.0
        and _is_finite_number(city_sep)
        and city_sep >= 0.0
    ):
        return None
    top_empty = run.get("empty_frames")
    if top_empty is not None and top_empty != name_empty + city_empty:
        return None

    take_ns = timing.get("take_ns")
    move_ns = timing.get("movement_posting_ns")
    if not (_is_finite_number(take_ns) and take_ns > 0 and _is_finite_number(move_ns) and move_ns > 0):
        return None

    inter_action_ns: float | None = None
    between = timing.get("between_actions_ns")
    if isinstance(between, Sequence) and not isinstance(between, (str, bytes)):
        if all(_is_finite_number(v) and v >= 0 for v in between):
            inter_action_ns = float(sum(between))
    elif _is_finite_number(run.get("inter_action_ns")):
        inter_action_ns = float(run["inter_action_ns"])

    py_desktop_cpu_s: float | None = None
    cpu = run.get("cpu")
    if isinstance(cpu, Mapping):
        user_sys = cpu.get("user_system_s")
        if isinstance(user_sys, Mapping):
            py = user_sys.get("python")
            desk = user_sys.get("desktop")
            if (
                isinstance(py, Sequence)
                and len(py) == 2
                and all(_is_finite_number(v) and v >= 0 for v in py)
                and isinstance(desk, Sequence)
                and len(desk) == 2
                and all(_is_finite_number(v) and v >= 0 for v in desk)
            ):
                py_desktop_cpu_s = float(py[0] + py[1] + desk[0] + desk[1])

    bursts_raw = run.get("bursts")
    bursts: tuple[int, int] | None = None
    if (
        isinstance(bursts_raw, Sequence)
        and not isinstance(bursts_raw, (str, bytes))
        and len(bursts_raw) == 2
        and all(_is_nonneg_int(b) for b in bursts_raw)
    ):
        bursts = (int(bursts_raw[0]), int(bursts_raw[1]))

    return {
        "focus_to_first_text_s": (name_empty + city_empty) / float(fps),
        "name_first_s": name_empty / float(fps),
        "city_first_s": city_empty / float(fps),
        "name_intermediate_frames": int(name_inter),
        "city_intermediate_frames": int(city_inter),
        "name_send_separation_ms": float(name_sep),
        "city_send_separation_ms": float(city_sep),
        "take_ns": float(take_ns),
        "movement_posting_ns": float(move_ns),
        "inter_action_ns": inter_action_ns,
        "python_desktop_cpu_s": py_desktop_cpu_s,
        "bursts": bursts,
    }


def evaluate_run_gates(run: Mapping[str, Any]) -> dict[str, Any]:
    """Evaluate all preregistered absolute gates for a single scheduled run."""
    failures: list[str] = []
    reason = run.get("reason")
    playback_stall = reason == "playback_stall"
    recording_interrupted = reason == "recording_interrupted"
    if playback_stall:
        failures.append("playback_stall")
    elif reason is not None:
        failures.append(f"aborted:{reason}")

    complete = run.get("complete") is True and reason is None
    if not complete:
        failures.append("incomplete")

    steps = run.get("steps")
    if isinstance(steps, Sequence) and not isinstance(steps, (str, bytes)):
        steps_confirmed = len(steps)
    else:
        steps_confirmed = run.get("steps_confirmed", 0)
    worker = run.get("worker")
    worker_dispatches_ok = not isinstance(worker, Mapping) or worker.get("dispatches") == REQUIRED_ACTIONS
    actions_ok = steps_confirmed == REQUIRED_ACTIONS and worker_dispatches_ok
    if not actions_ok:
        failures.append("actions_not_9")

    focus_ok = run.get("focus_transitions") == REQUIRED_FOCUS_TRANSITIONS
    if not focus_ok:
        failures.append("focus_transitions_not_2")

    single_save_ok = run.get("single_save_verified_by_guest") is True
    if not single_save_ok:
        failures.append("single_save_unverified")

    guest_checks_ok = run.get("guest_checks") is True
    if not guest_checks_ok:
        failures.append("guest_checks_failed")

    if run.get("guardrail_failures"):
        failures.append("guardrail_failures")

    cinema = run.get("cinema")
    motion_ok = False
    if isinstance(cinema, Mapping):
        poster = cinema.get("poster_gates")
        capture = cinema.get("capture_gates")
        poster_ok = isinstance(poster, Mapping) and all(poster.get(g) is True for g in REQUIRED_POSTER_GATES)
        capture_ok = isinstance(capture, Mapping) and all(capture.get(g) is True for g in REQUIRED_CAPTURE_GATES)
        arrivals_ok = (
            cinema.get("arrivals") == REQUIRED_MOVING_ARRIVALS
            and cinema.get("aligned_arrivals") == REQUIRED_MOVING_ARRIVALS
        )
        verdict_ok = (
            cinema.get("capture_verified") is False
            and cinema.get("proof_verdict") == "unverifiable"
        )
        motion_ok = poster_ok and capture_ok and arrivals_ok and verdict_ok
        if not poster_ok:
            missed = (
                [g for g in REQUIRED_POSTER_GATES if not isinstance(poster, Mapping) or poster.get(g) is not True]
            )
            failures.append("poster_gates:" + ",".join(missed))
        if not capture_ok:
            missed = (
                [g for g in REQUIRED_CAPTURE_GATES if not isinstance(capture, Mapping) or capture.get(g) is not True]
            )
            failures.append("capture_gates:" + ",".join(missed))
        if not arrivals_ok:
            failures.append("arrivals_unaligned")
        if not verdict_ok:
            failures.append("verdict_contract_changed")
    else:
        failures.append("cinema_missing")

    project = run.get("project")
    demogeek_reopen_ok = False
    rejected_edits_ok = False
    if isinstance(project, Mapping):
        sha = project.get("sha256")
        members_ok = (
            isinstance(sha, Mapping)
            and REQUIRED_BUNDLE_MEMBERS.issubset(sha.keys())
            and all(isinstance(sha[m], str) and bool(sha[m]) for m in REQUIRED_BUNDLE_MEMBERS)
        )
        demogeek_reopen_ok = project.get("reopened") is True and members_ok
        rejected_edits_ok = project.get("rejected_edits") == REQUIRED_EDITED_REGISTRATION_CONTROLS
        if not demogeek_reopen_ok:
            failures.append("demogeek_reopen_failed")
        if not rejected_edits_ok:
            failures.append("edited_registration_controls_failed")
    else:
        failures.append("demogeek_project_missing")

    rejected_changes = run.get("rejected_changes")
    tamper_controls_ok = (
        isinstance(rejected_changes, Sequence)
        and not isinstance(rejected_changes, (str, bytes))
        and REQUIRED_TAMPER_CONTROLS.issubset(set(rejected_changes))
    )
    if not tamper_controls_ok:
        failures.append("tamper_controls_failed")
    tamper_ok = rejected_edits_ok and tamper_controls_ok

    metrics = _extract_metrics(run) if complete else None
    if complete and metrics is None:
        failures.append("metrics_unreadable")

    return {
        "index": run["index"],
        "block": run["block"],
        "arm": run["arm"],
        "layout": _layout_of(run),
        "complete": complete,
        "playback_stall": playback_stall,
        "recording_interrupted": recording_interrupted,
        "motion_passed": motion_ok,
        "demogeek_passed": demogeek_reopen_ok,
        "tamper_passed": tamper_ok,
        "all_gates_passed": not failures,
        "failures": failures,
        "metrics": metrics,
    }


def _safe_ratio(numerator: float, denominator: float) -> float | None:
    if denominator <= 0.0:
        return None
    return numerator / denominator


def _contrast_pair(
    evaluated: Sequence[Mapping[str, Any]],
    candidate: str,
    reference: str,
) -> dict[str, Any]:
    """Compute matched-block diagnostic ratios for ``candidate / reference``."""
    by_key = {
        (item["arm"], item["block"], item["layout"]): item
        for item in evaluated
    }
    by_layout: dict[str, dict[str, Any]] = {}
    all_cand_first = 0.0
    all_ref_first = 0.0
    all_cand_take = 0.0
    all_ref_take = 0.0
    all_cand_move = 0.0
    all_ref_move = 0.0
    all_cand_cpu: list[float] = []
    all_ref_cpu: list[float] = []
    total_matched = 0
    total_wins = 0

    for layout in LAYOUTS:
        pairs: list[dict[str, Any]] = []
        cand_first_sum = 0.0
        ref_first_sum = 0.0
        cand_take_sum = 0.0
        ref_take_sum = 0.0
        cand_move_sum = 0.0
        ref_move_sum = 0.0
        wins = 0
        for block in BLOCKS:
            c = by_key[(candidate, block, layout)]
            r = by_key[(reference, block, layout)]
            cm, rm = c["metrics"], r["metrics"]
            if cm is None or rm is None:
                continue
            cf, rf = cm["focus_to_first_text_s"], rm["focus_to_first_text_s"]
            ct, rt = cm["take_ns"], rm["take_ns"]
            cmv, rmv = cm["movement_posting_ns"], rm["movement_posting_ns"]
            cand_first_sum += cf
            ref_first_sum += rf
            cand_take_sum += ct
            ref_take_sum += rt
            cand_move_sum += cmv
            ref_move_sum += rmv
            if cf < rf:
                wins += 1
            if cm["python_desktop_cpu_s"] is not None and rm["python_desktop_cpu_s"] is not None:
                all_cand_cpu.append(cm["python_desktop_cpu_s"])
                all_ref_cpu.append(rm["python_desktop_cpu_s"])
            pairs.append({
                "block": block,
                "candidate_index": c["index"],
                "reference_index": r["index"],
                "first_ratio": _safe_ratio(cf, rf),
                "take_ratio": _safe_ratio(ct, rt),
                "move_ratio": _safe_ratio(cmv, rmv),
                "win": cf < rf,
            })
        all_cand_first += cand_first_sum
        all_ref_first += ref_first_sum
        all_cand_take += cand_take_sum
        all_ref_take += ref_take_sum
        all_cand_move += cand_move_sum
        all_ref_move += ref_move_sum
        total_matched += len(pairs)
        total_wins += wins
        by_layout[layout] = {
            "scheduled_pairs": len(BLOCKS),
            "matched_pairs": len(pairs),
            "paired_wins": wins,
            "first_ratio": _safe_ratio(cand_first_sum, ref_first_sum) if pairs else None,
            "take_ratio": _safe_ratio(cand_take_sum, ref_take_sum) if pairs else None,
            "move_ratio": _safe_ratio(cand_move_sum, ref_move_sum) if pairs else None,
            "blocks": pairs,
        }

    cpu_ratio = (
        _safe_ratio(sum(all_cand_cpu), sum(all_ref_cpu))
        if all_cand_cpu and len(all_cand_cpu) == len(all_ref_cpu)
        else None
    )
    return {
        "candidate": candidate,
        "reference": reference,
        "scheduled_pairs": len(BLOCKS) * len(LAYOUTS),
        "matched_pairs": total_matched,
        "paired_wins": total_wins,
        "pooled_first_ratio": _safe_ratio(all_cand_first, all_ref_first) if total_matched else None,
        "pooled_take_ratio": _safe_ratio(all_cand_take, all_ref_take) if total_matched else None,
        "pooled_move_ratio": _safe_ratio(all_cand_move, all_ref_move) if total_matched else None,
        "pooled_python_desktop_cpu_ratio": cpu_ratio,
        "by_layout": by_layout,
    }


def _arm_summary(evaluated: Sequence[Mapping[str, Any]], arm: str) -> dict[str, Any]:
    items = [item for item in evaluated if item["arm"] == arm]
    cpu_values = [
        item["metrics"]["python_desktop_cpu_s"]
        for item in items
        if item["metrics"] is not None and item["metrics"]["python_desktop_cpu_s"] is not None
    ]
    return {
        "scheduled": len(items),
        "completed": sum(1 for item in items if item["complete"]),
        "motion_passed": sum(1 for item in items if item["motion_passed"]),
        "demogeek_passed": sum(1 for item in items if item["demogeek_passed"]),
        "tamper_passed": sum(1 for item in items if item["tamper_passed"]),
        "all_gates_passed": sum(1 for item in items if item["all_gates_passed"]),
        "playback_stalls": sum(1 for item in items if item["playback_stall"]),
        "recording_interrupted": sum(1 for item in items if item["recording_interrupted"]),
        "failed_runs": [
            {"index": item["index"], "block": item["block"], "layout": item["layout"], "failures": item["failures"]}
            for item in items
            if not item["all_gates_passed"]
        ],
        "mean_python_desktop_cpu_s": statistics.fmean(cpu_values) if cpu_values else None,
        "cpu_samples": len(cpu_values),
    }


def analyze_v2_series(
    runs: Sequence[Mapping[str, Any]],
    *,
    v1_flow_python_desktop_cpu_s: float | None = None,
) -> dict[str, Any]:
    """Score a complete 24-run v2 series and return gates, contrasts, H1-H3, and adoption decision."""
    if v1_flow_python_desktop_cpu_s is not None and (
        not _is_finite_number(v1_flow_python_desktop_cpu_s) or v1_flow_python_desktop_cpu_s <= 0.0
    ):
        raise ValueError("v1_flow_python_desktop_cpu_s must be finite and positive")

    ordered = validate_schedule(runs)
    evaluated = [evaluate_run_gates(run) for run in ordered]

    arms = {arm: _arm_summary(evaluated, arm) for arm in ARMS}
    total_playback_stalls = sum(arms[arm]["playback_stalls"] for arm in ARMS)
    total_recording_interrupted = sum(arms[arm]["recording_interrupted"] for arm in ARMS)
    total_aborts = total_playback_stalls + total_recording_interrupted
    total_motion_passed = sum(arms[arm]["motion_passed"] for arm in ARMS)
    all_24_motion_passed = total_motion_passed == EXPECTED_RUNS and total_aborts == 0

    contrasts = {
        "pflow_vs_flow": _contrast_pair(evaluated, "pflow", "flow"),
        "pmixed_vs_flow": _contrast_pair(evaluated, "pmixed", "flow"),
        "pmixed_vs_pflow": _contrast_pair(evaluated, "pmixed", "pflow"),
    }

    # H1: Stability & >= 40% python+desktop CPU reduction (ratio <= 0.60)
    def _cpu_ratio(arm: str) -> float | None:
        arm_cpu = arms[arm]["mean_python_desktop_cpu_s"]
        if arm_cpu is None or arms[arm]["cpu_samples"] != RUNS_PER_ARM:
            return None
        if v1_flow_python_desktop_cpu_s is not None:
            return arm_cpu / v1_flow_python_desktop_cpu_s
        if arms["flow"]["cpu_samples"] != RUNS_PER_ARM:
            return None
        return contrasts[f"{arm}_vs_flow"]["pooled_python_desktop_cpu_ratio"]

    pflow_cpu_ratio = _cpu_ratio("pflow")
    pmixed_cpu_ratio = _cpu_ratio("pmixed")
    h1 = {
        "all_24_motion_passed": all_24_motion_passed,
        "total_motion_passed": total_motion_passed,
        "total_playback_stalls": total_playback_stalls,
        "total_recording_interrupted": total_recording_interrupted,
        "cpu_reference": "v1_flow" if v1_flow_python_desktop_cpu_s is not None else "concurrent_flow",
        "pflow_python_desktop_cpu_ratio": pflow_cpu_ratio,
        "pmixed_python_desktop_cpu_ratio": pmixed_cpu_ratio,
        "pflow_cpu_ok": pflow_cpu_ratio is not None and pflow_cpu_ratio <= H1_MAX_PY_DESKTOP_CPU_RATIO,
        "pmixed_cpu_ok": pmixed_cpu_ratio is not None and pmixed_cpu_ratio <= H1_MAX_PY_DESKTOP_CPU_RATIO,
    }
    h1["passed"] = bool(h1["all_24_motion_passed"] and h1["pflow_cpu_ok"] and h1["pmixed_cpu_ok"])

    baseline_gates_ok = arms["flow"]["all_gates_passed"] == RUNS_PER_ARM and total_aborts == 0

    # Shared helper for candidate-vs-flow adoption checks (H2 core thresholds)
    def _flow_adoption_checks(contrast: Mapping[str, Any]) -> dict[str, bool]:
        full_pairs = contrast["matched_pairs"] == RUNS_PER_ARM
        pooled_first = contrast["pooled_first_ratio"]
        pooled_first_ok = full_pairs and pooled_first is not None and pooled_first <= H2_MAX_POOLED_FIRST_RATIO
        per_layout_first_ok = full_pairs and all(
            contrast["by_layout"][lay]["first_ratio"] is not None
            and contrast["by_layout"][lay]["first_ratio"] <= H2_MAX_LAYOUT_FIRST_RATIO
            for lay in LAYOUTS
        )
        paired_wins_ok = full_pairs and all(
            contrast["by_layout"][lay]["paired_wins"] >= H2_MIN_LAYOUT_PAIRED_WINS
            for lay in LAYOUTS
        )
        per_layout_take_ok = full_pairs and all(
            contrast["by_layout"][lay]["take_ratio"] is not None
            and contrast["by_layout"][lay]["take_ratio"] <= H2_MAX_LAYOUT_TAKE_RATIO
            for lay in LAYOUTS
        )
        return {
            "full_pairs": full_pairs,
            "pooled_first_ok": pooled_first_ok,
            "per_layout_first_ok": per_layout_first_ok,
            "paired_wins_ok": paired_wins_ok,
            "per_layout_take_ok": per_layout_take_ok,
        }

    # H2: pflow adoption
    pflow_gates_ok = baseline_gates_ok and arms["pflow"]["all_gates_passed"] == RUNS_PER_ARM
    pflow_checks = _flow_adoption_checks(contrasts["pflow_vs_flow"])
    pflow_qualified = bool(pflow_gates_ok and all(pflow_checks.values()))
    h2 = {
        "gates_ok": pflow_gates_ok,
        **pflow_checks,
        "qualified": pflow_qualified,
    }

    # H3: pmixed adoption (typing metrics over all 8 scheduled pmixed runs = 16 fields)
    pmixed_items = [item for item in evaluated if item["arm"] == "pmixed"]
    intermediate_fields = 0
    exact_two_burst_runs = 0
    inter_burst_ms: list[float] = []
    for item in pmixed_items:
        m = item["metrics"]
        if m is None:
            continue
        if m["name_intermediate_frames"] > 0:
            intermediate_fields += 1
        if m["city_intermediate_frames"] > 0:
            intermediate_fields += 1
        if m["bursts"] == (2, 2):
            exact_two_burst_runs += 1
        inter_burst_ms.extend([m["name_send_separation_ms"], m["city_send_separation_ms"]])

    median_inter_burst_ms = statistics.median(inter_burst_ms) if len(inter_burst_ms) == 16 else None
    pmixed_vs_pflow = contrasts["pmixed_vs_pflow"]
    pmixed_gates_ok = (
        baseline_gates_ok
        and arms["pflow"]["all_gates_passed"] == RUNS_PER_ARM
        and arms["pmixed"]["all_gates_passed"] == RUNS_PER_ARM
    )
    pmixed_flow_checks = _flow_adoption_checks(contrasts["pmixed_vs_flow"])
    vs_pflow_full_pairs = pmixed_vs_pflow["matched_pairs"] == RUNS_PER_ARM
    vs_pflow_pooled_first_ok = (
        vs_pflow_full_pairs
        and pmixed_vs_pflow["pooled_first_ratio"] is not None
        and pmixed_vs_pflow["pooled_first_ratio"] <= H3_MAX_POOLED_VS_PFLOW_FIRST_RATIO
    )
    vs_pflow_layout_first_ok = vs_pflow_full_pairs and all(
        pmixed_vs_pflow["by_layout"][lay]["first_ratio"] is not None
        and pmixed_vs_pflow["by_layout"][lay]["first_ratio"] <= H3_MAX_LAYOUT_VS_PFLOW_FIRST_RATIO
        for lay in LAYOUTS
    )
    intermediate_words_ok = intermediate_fields == 16 and exact_two_burst_runs == RUNS_PER_ARM
    inter_burst_ok = (
        median_inter_burst_ms is not None
        and all(v > 0.0 for v in inter_burst_ms)
        and median_inter_burst_ms <= H3_MAX_INTER_BURST_MEDIAN_MS
    )
    movement_posting_ok = vs_pflow_full_pairs and all(
        pmixed_vs_pflow["by_layout"][lay]["move_ratio"] is not None
        and abs(pmixed_vs_pflow["by_layout"][lay]["move_ratio"] - 1.0) <= H3_MAX_MOVE_DEVIATION
        for lay in LAYOUTS
    )
    pmixed_qualified = bool(
        pmixed_gates_ok
        and all(pmixed_flow_checks.values())
        and vs_pflow_pooled_first_ok
        and vs_pflow_layout_first_ok
        and intermediate_words_ok
        and inter_burst_ok
        and movement_posting_ok
    )
    h3 = {
        "gates_ok": pmixed_gates_ok,
        **{f"flow_{k}": v for k, v in pmixed_flow_checks.items()},
        "vs_pflow_pooled_first_ok": vs_pflow_pooled_first_ok,
        "vs_pflow_layout_first_ok": vs_pflow_layout_first_ok,
        "intermediate_fields": intermediate_fields,
        "exact_two_burst_runs": exact_two_burst_runs,
        "intermediate_words_ok": intermediate_words_ok,
        "median_inter_burst_ms": median_inter_burst_ms,
        "inter_burst_ok": inter_burst_ok,
        "movement_posting_ok": movement_posting_ok,
        "qualified": pmixed_qualified,
    }

    # Exact selection precedence: pmixed > pflow > flow
    if pmixed_qualified:
        selected_arm = "pmixed"
    elif pflow_qualified:
        selected_arm = "pflow"
    else:
        selected_arm = "flow"

    return {
        "scheduled_runs": EXPECTED_RUNS,
        "arms": arms,
        "contrasts": contrasts,
        "hypotheses": {
            "h1": h1,
            "h2": h2,
            "h3": h3,
        },
        "decision": {
            "baseline_gates_ok": baseline_gates_ok,
            "pflow_qualified": pflow_qualified,
            "pmixed_qualified": pmixed_qualified,
            "selected_arm": selected_arm,
            "adopted": selected_arm != "flow",
        },
    }


def load_runs_jsonl(path: Path) -> list[dict[str, Any]]:
    """Load non-empty JSONL run records from ``path``."""
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1:
        print("usage: python -m evals.film_take.v2_analysis <runs.jsonl>", file=sys.stderr)
        return 2
    runs = load_runs_jsonl(Path(args[0]))
    report = analyze_v2_series(runs)
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
