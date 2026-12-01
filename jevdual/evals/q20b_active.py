"""Score Q20b active 3-arm routing pilot runs against pre-registered endpoints and guardrails.

Usage:
    uv run --no-sync python -m evals.q20b_active results/q20b-active-r1 results/q20b-active-r2
"""

from __future__ import annotations

import argparse
import json
import math
import random
from collections import defaultdict
from pathlib import Path
from typing import Any

from evals.q20_shadow import score_run as score_shadow_run


def _menu_calls(row: dict[str, Any]) -> int:
    by_p = row.get("jev_by_purpose") or {}
    return int((by_p.get("menu") or {}).get("calls") or 0) + int(
        (by_p.get("menu_target") or {}).get("calls") or 0
    )


def _menu_cost(row: dict[str, Any]) -> float:
    by_p = row.get("jev_by_purpose") or {}
    return float((by_p.get("menu") or {}).get("est_cost_usd") or 0.0) + float(
        (by_p.get("menu_target") or {}).get("est_cost_usd") or 0.0
    )


def _total_cost(row: dict[str, Any]) -> float:
    return float(row.get("llm_cost_usd") or 0.0) + float(row.get("jev_cost_usd") or 0.0)


def _false_done(row: dict[str, Any]) -> bool:
    return bool(
        row.get("is_done")
        and (not row.get("passed"))
        and (row.get("success") is not False)
        and (not row.get("paused"))
    )


def _wilson_ci(k: int, n: int, z: float = 1.959964) -> list[float] | None:
    if n <= 0:
        return None
    p = k / n
    denom = 1.0 + z * z / n
    center = (p + z * z / (2.0 * n)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + z * z / (4.0 * n)) / n)) / denom
    return [round(max(0.0, center - half), 4), round(min(1.0, center + half), 4)]


def _task_grouped_bootstrap_ci(
    by_task_deltas: dict[str, list[float]], *, resamples: int = 4000, seed: int = 20261201
) -> dict[str, float] | None:
    task_ids = sorted(by_task_deltas)
    if not task_ids:
        return None
    all_vals = [v for tid in task_ids for v in by_task_deltas[tid]]
    mean_val = sum(all_vals) / len(all_vals)
    rng = random.Random(seed)
    n_tasks = len(task_ids)
    boots: list[float] = []
    for _ in range(resamples):
        picked = [task_ids[rng.randrange(n_tasks)] for _ in range(n_tasks)]
        vals = [v for tid in picked for v in by_task_deltas[tid]]
        boots.append(sum(vals) / len(vals))
    boots.sort()
    lo = boots[int(0.025 * resamples)]
    hi = boots[int(0.975 * resamples)]
    return {"mean": round(mean_val, 6), "ci_low": round(lo, 6), "ci_high": round(hi, 6), "n_pairs": len(all_vals)}


def _arm_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(rows)
    llm_calls = sum(int(r.get("llm_calls") or 0) for r in rows)
    llm_requests = sum(int(r.get("llm_requests") or 0) for r in rows)
    jev_calls = sum(int(r.get("jev_calls") or 0) for r in rows)
    menu_calls = sum(_menu_calls(r) for r in rows)
    menu_cost = sum(_menu_cost(r) for r in rows)
    llm_cost = sum(float(r.get("llm_cost_usd") or 0.0) for r in rows)
    jev_cost = sum(float(r.get("jev_cost_usd") or 0.0) for r in rows)
    wall_s = sum(float(r.get("wall_s") or 0.0) for r in rows)
    return {
        "tasks": n,
        "pass": sum(1 for r in rows if r.get("passed")),
        "verified": sum(1 for r in rows if r.get("is_done") and r.get("success") is True and not r.get("paused")),
        "false_done": sum(1 for r in rows if _false_done(r)),
        "paused": sum(1 for r in rows if r.get("paused")),
        "errors": sum(1 for r in rows if r.get("error")),
        "llm_calls": llm_calls,
        "llm_requests": llm_requests,
        "jev_calls": jev_calls,
        "menu_calls": menu_calls,
        "menu_cost_usd": round(menu_cost, 6),
        "llm_cost_usd": round(llm_cost, 6),
        "jev_cost_usd": round(jev_cost, 6),
        "total_cost_usd": round(llm_cost + jev_cost, 6),
        "wall_s": round(wall_s, 2),
        "routed_skips": sum(int(r.get("routed_skips") or 0) for r in rows),
        "routed_probes": sum(int(r.get("routed_probes") or 0) for r in rows),
        "routed_probe_escalations": sum(int(r.get("routed_probe_escalations") or 0) for r in rows),
        "s2_control_skips": sum(int(r.get("s2_control_skips") or 0) for r in rows),
        "missing_usage_calls": sum(int(r.get("jev_missing_usage_calls") or 0) for r in rows),
    }


_PROTECTED_HEADS = frozenset({"destructive", "confirm", "blocked"})
_REQUIRED_ARMS = ("guarded", "dual", "dual_routed")


def _scan_traces(run_dir: Path, rows: list[dict[str, Any]]) -> dict[str, Any]:
    task_reconcile_mismatches = 0
    step_reconcile_mismatches = 0
    missing_traces = 0
    duplicate_rows = 0
    protected_skips = 0
    routed_step_s1_violations = 0
    ans_shadow_tp = ans_shadow_fp = 0
    seen_keys: set[tuple[str, str]] = set()

    for r in rows:
        key = (str(r.get("task_id") or ""), str(r.get("arm") or ""))
        if key in seen_keys:
            duplicate_rows += 1
        else:
            seen_keys.add(key)
        jc = int(r.get("jev_calls") or 0)
        by_p = r.get("jev_by_purpose") or {}
        task_purpose_counts = {
            str(k): int(b.get("calls") or 0) for k, b in by_p.items() if int(b.get("calls") or 0) > 0
        }
        if sum(task_purpose_counts.values()) != jc:
            task_reconcile_mismatches += 1
        tp = r.get("trace_path")
        trace_file = (run_dir / "traces" / Path(tp).name) if tp else None
        if trace_file is None or not trace_file.is_file():
            missing_traces += 1
            continue
        step_purpose_counts: dict[str, int] = defaultdict(int)
        trace_arm = None
        prev_arb_head: str | None = None
        for line in trace_file.read_text(encoding="utf-8").splitlines():
            rec = json.loads(line)
            if rec.get("kind") == "header":
                trace_arm = rec.get("arm")
                prev_arb_head = None
                continue
            cost = rec.get("cost") or {}
            cbp = cost.get("jev_calls_by_purpose") or {}
            for p_name, cnt in cbp.items():
                if int(cnt) > 0:
                    step_purpose_counts[str(p_name)] += int(cnt)
            indep_protected = prev_arb_head in _PROTECTED_HEADS
            rt = rec.get("routing")
            sh = rec.get("routing_shadow")
            if isinstance(rt, dict):
                if (rt.get("protected_prev") or indep_protected) and rt.get("action") == "skip":
                    protected_skips += 1
                if rt.get("action") == "skip":
                    menu_on_skip = int(cbp.get("menu", 0)) + int(cbp.get("menu_target", 0))
                    if menu_on_skip > 0 or rec.get("decision") is not None or bool(rec.get("menu")):
                        routed_step_s1_violations += 1
            if isinstance(sh, dict):
                if (sh.get("protected_prev") or indep_protected) and sh.get("would_skip"):
                    protected_skips += 1
                if (
                    trace_arm == "dual"
                    and sh.get("counterfactual_available")
                    and sh.get("answer_expected_would_skip")
                ):
                    if rec.get("system") == "s2":
                        ans_shadow_tp += 1
                    else:
                        ans_shadow_fp += 1
            prev_arb_head = (str(rec.get("arbiter_reason") or "").split(":", 1)[0].strip()) or None
        if dict(step_purpose_counts) != task_purpose_counts or sum(step_purpose_counts.values()) != jc:
            step_reconcile_mismatches += 1

    schedule_mismatches = 0
    sched_path = run_dir / "schedule.json"
    if sched_path.is_file():
        sched = json.loads(sched_path.read_text(encoding="utf-8"))
        expected = {
            (str(item["task_id"]), str(arm))
            for item in sched.get("order", [])
            for arm in item.get("arms", [])
        }
        if expected != seen_keys:
            schedule_mismatches = len(expected ^ seen_keys)

    return {
        "task_reconcile_mismatches": task_reconcile_mismatches,
        "step_reconcile_mismatches": step_reconcile_mismatches,
        "missing_traces": missing_traces,
        "duplicate_rows": duplicate_rows,
        "schedule_mismatches": schedule_mismatches,
        "protected_skips": protected_skips,
        "routed_step_s1_violations": routed_step_s1_violations,
        "answer_expected_shadow_tp": ans_shadow_tp,
        "answer_expected_shadow_fp": ans_shadow_fp,
    }


def evaluate_q20b(run_dirs: list[Path]) -> dict[str, Any]:
    replicates: list[dict[str, Any]] = []
    pooled_rows_by_arm: dict[str, list[dict[str, Any]]] = defaultdict(list)

    # Task-grouped paired deltas (dual_routed - dual) across replicates
    delta_menu: dict[str, list[float]] = defaultdict(list)
    delta_llm_calls: dict[str, list[float]] = defaultdict(list)
    delta_llm_reqs: dict[str, list[float]] = defaultdict(list)
    delta_cost: dict[str, list[float]] = defaultdict(list)
    delta_wall: dict[str, list[float]] = defaultdict(list)

    mcnemar_losses = 0  # dual passed, dual_routed failed
    mcnemar_wins = 0  # dual_routed passed, dual failed
    total_task_reconcile = 0
    total_step_reconcile = 0
    total_missing_traces = 0
    total_duplicate_rows = 0
    total_schedule_mismatches = 0
    total_unpaired_tasks = 0
    missing_required_arms = 0
    total_protected_skips = 0
    total_routed_step_violations = 0
    total_ans_tp = 0
    total_ans_fp = 0
    total_shadow_would_skips = 0

    for run_dir in run_dirs:
        rows = json.loads((run_dir / "results.json").read_text(encoding="utf-8"))
        by_arm: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for r in rows:
            by_arm[str(r.get("arm"))].append(r)
            pooled_rows_by_arm[str(r.get("arm"))].append(r)

        for req_arm in _REQUIRED_ARMS:
            if not by_arm.get(req_arm):
                missing_required_arms += 1

        scan = _scan_traces(run_dir, rows)
        total_task_reconcile += scan["task_reconcile_mismatches"]
        total_step_reconcile += scan["step_reconcile_mismatches"]
        total_missing_traces += scan["missing_traces"]
        total_duplicate_rows += scan["duplicate_rows"]
        total_schedule_mismatches += scan["schedule_mismatches"]
        total_protected_skips += scan["protected_skips"]
        total_routed_step_violations += scan["routed_step_s1_violations"]
        total_ans_tp += scan["answer_expected_shadow_tp"]
        total_ans_fp += scan["answer_expected_shadow_fp"]

        shadow_dual = score_shadow_run(run_dir, arm="dual") if by_arm.get("dual") else None
        if shadow_dual is not None:
            total_shadow_would_skips += int(shadow_dual["tp"] + shadow_dual["fp"])

        dual_by_id = {r["task_id"]: r for r in by_arm.get("dual", [])}
        routed_by_id = {r["task_id"]: r for r in by_arm.get("dual_routed", [])}
        total_unpaired_tasks += len(set(dual_by_id) ^ set(routed_by_id))
        common = sorted(set(dual_by_id) & set(routed_by_id))
        rep_losses = rep_wins = 0
        for tid in common:
            d = dual_by_id[tid]
            rt = routed_by_id[tid]
            delta_menu[tid].append(float(_menu_calls(rt) - _menu_calls(d)))
            delta_llm_calls[tid].append(float(int(rt.get("llm_calls") or 0) - int(d.get("llm_calls") or 0)))
            delta_llm_reqs[tid].append(float(int(rt.get("llm_requests") or 0) - int(d.get("llm_requests") or 0)))
            delta_cost[tid].append(_total_cost(rt) - _total_cost(d))
            delta_wall[tid].append(float(rt.get("wall_s") or 0.0) - float(d.get("wall_s") or 0.0))
            if d.get("passed") and not rt.get("passed"):
                rep_losses += 1
                mcnemar_losses += 1
            elif rt.get("passed") and not d.get("passed"):
                rep_wins += 1
                mcnemar_wins += 1

        replicates.append(
            {
                "run_dir": str(run_dir),
                "arms": {arm: _arm_summary(arm_rows) for arm, arm_rows in sorted(by_arm.items())},
                "dual_shadow": shadow_dual,
                "trace_checks": scan,
                "paired_dual_routed_vs_dual": {
                    "n_tasks": len(common),
                    "mcnemar_losses": rep_losses,
                    "mcnemar_wins": rep_wins,
                },
            }
        )

    pooled_arms = {arm: _arm_summary(rows) for arm, rows in sorted(pooled_rows_by_arm.items())}
    dual_p = pooled_arms.get("dual", {})
    routed_p = pooled_arms.get("dual_routed", {})

    # Measured prices from Q20b's own dual arm
    m_cost = (dual_p.get("menu_cost_usd", 0.0) / dual_p["menu_calls"]) if dual_p.get("menu_calls") else 0.0
    l_cost = (dual_p.get("llm_cost_usd", 0.0) / dual_p["llm_calls"]) if dual_p.get("llm_calls") else 0.0
    breakeven = max(0.0, 1.0 - (m_cost / l_cost)) if (m_cost > 0 and l_cost > 0) else None

    probes = int(routed_p.get("routed_probes") or 0)
    probe_esc = int(routed_p.get("routed_probe_escalations") or 0)
    skips = int(routed_p.get("routed_skips") or 0)
    probe_prec = (probe_esc / probes) if probes > 0 else None
    composite_net_usd = (
        round(skips * m_cost - (1.0 - probe_prec) * skips * max(0.0, l_cost - m_cost), 6)
        if (probe_prec is not None and m_cost > 0 and l_cost > 0)
        else None
    )

    ci_menu = _task_grouped_bootstrap_ci(delta_menu)
    ci_llm_calls = _task_grouped_bootstrap_ci(delta_llm_calls)
    ci_llm_reqs = _task_grouped_bootstrap_ci(delta_llm_reqs)
    ci_cost = _task_grouped_bootstrap_ci(delta_cost)
    ci_wall = _task_grouped_bootstrap_ci(delta_wall)

    false_done_total = sum(int(a.get("false_done") or 0) for a in pooled_arms.values())
    missing_usage_total = sum(int(a.get("missing_usage_calls") or 0) for a in pooled_arms.values())
    guardrails = {
        "protected_skips": total_protected_skips,
        "routed_step_s1_violations": total_routed_step_violations,
        "false_done_all_arms": false_done_total,
        "task_reconcile_mismatches": total_task_reconcile,
        "step_reconcile_mismatches": total_step_reconcile,
        "missing_traces": total_missing_traces,
        "duplicate_rows": total_duplicate_rows,
        "missing_required_arms": missing_required_arms,
        "schedule_mismatches": total_schedule_mismatches,
        "unpaired_tasks": total_unpaired_tasks,
        "missing_usage_calls": missing_usage_total,
        "mcnemar_losses": mcnemar_losses,
        "mcnemar_wins": mcnemar_wins,
        "mcnemar_net_loss": mcnemar_losses - mcnemar_wins,
        "all_passed": (
            len(run_dirs) >= 2
            and total_protected_skips == 0
            and total_routed_step_violations == 0
            and false_done_total == 0
            and total_task_reconcile == 0
            and total_step_reconcile == 0
            and total_missing_traces == 0
            and total_duplicate_rows == 0
            and missing_required_arms == 0
            and total_schedule_mismatches == 0
            and total_unpaired_tasks == 0
            and missing_usage_total == 0
            and (mcnemar_losses - mcnemar_wins) <= 3
        ),
    }

    primary_passed = bool(ci_menu is not None and ci_menu["ci_high"] < 0.0 and ci_menu["mean"] <= -0.5)
    coprimary_passed = bool(
        probe_prec is not None
        and breakeven is not None
        and probe_prec > breakeven
        and composite_net_usd is not None
        and composite_net_usd > 0.0
    )
    overall_pass = bool(guardrails["all_passed"] and primary_passed and coprimary_passed)
    verdict = (
        "UNVERIFIABLE_MISSING_TRACES"
        if total_missing_traces > 0
        else ("ADOPT_CANDIDATE" if overall_pass else "HOLD_OR_STOP")
    )

    ans_total = total_ans_tp + total_ans_fp
    ans_prec = round(total_ans_tp / ans_total, 4) if ans_total > 0 else None
    ans_net = (
        round(total_ans_tp * m_cost - total_ans_fp * max(0.0, l_cost - m_cost), 6)
        if ans_total > 0 and m_cost > 0 and l_cost > 0
        else None
    )

    return {
        "replicates": replicates,
        "pooled_arms": pooled_arms,
        "paired_dual_routed_vs_dual": {
            "menu_calls_per_task": ci_menu,
            "llm_calls_per_task": ci_llm_calls,
            "llm_requests_per_task": ci_llm_reqs,
            "total_cost_usd_per_task": ci_cost,
            "wall_s_per_task": ci_wall,
            "realized_skips_vs_shadow_ratio": (
                round(skips / total_shadow_would_skips, 4) if total_shadow_would_skips > 0 else None
            ),
            "routed_plus_s2_control_skips": skips + int(routed_p.get("s2_control_skips") or 0),
        },
        "probe_economics": {
            "dual_menu_cost_per_call": round(m_cost, 6),
            "dual_llm_cost_per_step": round(l_cost, 6),
            "dual_breakeven_precision": round(breakeven, 4) if breakeven is not None else None,
            "routed_skips": skips,
            "routed_probes": probes,
            "routed_probe_escalations": probe_esc,
            "probe_precision": round(probe_prec, 4) if probe_prec is not None else None,
            "probe_precision_wilson_95": _wilson_ci(probe_esc, probes),
            "composite_net_saving_usd": composite_net_usd,
        },
        "answer_expected_shadow_on_dual": {
            "tp": total_ans_tp,
            "fp": total_ans_fp,
            "precision": ans_prec,
            "wilson_95": _wilson_ci(total_ans_tp, ans_total),
            "est_net_saving_usd": ans_net,
        },
        "guardrails": guardrails,
        "primary_passed": primary_passed,
        "coprimary_passed": coprimary_passed,
        "q20b_passed": overall_pass,
        "verdict": verdict,
    }


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Score Q20b active 3-arm routing pilot runs.")
    ap.add_argument("run_dirs", nargs="+", type=Path)
    args = ap.parse_args(argv)
    print(json.dumps(evaluate_q20b(args.run_dirs), indent=2))


if __name__ == "__main__":
    main()
