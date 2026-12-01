"""Score Q20 shadow-routing runs against the pre-registered decision gate.

Usage:
    uv run --no-sync python -m evals.q20_shadow results/q20-shadow-r1 results/q20-shadow-r2

Checks for each replicate:
1. Purpose-tagged Jev telemetry reconciles exactly with total `jev_calls` and `jev_missing_usage_calls`.
2. Zero protected skips (`routing_shadow.protected_prev` and `routing_shadow.would_skip` never both True).
3. Counterfactual shadow precision/recall and conservative menu-cost break-even using each run's own
   measured menu cost per call (`jev_by_purpose["menu"]`) and System 2 cost per step.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


def score_run(run_dir: Path, *, arm: str = "dual") -> dict[str, Any]:
    rows = [r for r in json.loads((run_dir / "results.json").read_text(encoding="utf-8")) if r.get("arm") == arm]
    reconcile_mismatches = 0
    duplicate_rows = 0
    missing_traces = 0
    seen_ids: set[str] = set()
    total_jev_calls = 0
    total_missing_usage = 0
    menu_calls = 0
    menu_tokens = 0
    menu_cost_usd = 0.0
    guard_calls = 0
    verify_calls = 0
    llm_calls = 0
    llm_cost_usd = 0.0
    jev_cost_usd = 0.0

    for r in rows:
        tid = str(r.get("task_id") or "")
        if tid in seen_ids:
            duplicate_rows += 1
        else:
            seen_ids.add(tid)
        tp = r.get("trace_path")
        if tp:
            tfile = run_dir / "traces" / Path(tp).name
            if not tfile.is_file():
                missing_traces += 1
        jc = int(r.get("jev_calls") or 0)
        total_jev_calls += jc
        total_missing_usage += int(r.get("jev_missing_usage_calls") or 0)
        llm_calls += int(r.get("llm_calls") or 0)
        llm_cost_usd += float(r.get("llm_cost_usd") or 0.0)
        jev_cost_usd += float(r.get("jev_cost_usd") or 0.0)
        by_p = r.get("jev_by_purpose") or {}
        if sum(int(b.get("calls") or 0) for b in by_p.values()) != jc:
            reconcile_mismatches += 1
        if sum(int(b.get("missing_usage_calls") or 0) for b in by_p.values()) != int(
            r.get("jev_missing_usage_calls") or 0
        ):
            reconcile_mismatches += 1
        for p in ("menu", "menu_target"):
            b = by_p.get(p) or {}
            menu_calls += int(b.get("calls") or 0)
            menu_tokens += int(b.get("input_tokens") or 0)
            menu_cost_usd += float(b.get("est_cost_usd") or 0.0)
        guard_calls += int((by_p.get("guard") or {}).get("calls") or 0)
        verify_calls += int((by_p.get("verify") or {}).get("calls") or 0)

    # Scan per-step traces for shadow predictions & protected-skip violations
    tp = fp = fn = tn = 0
    baseline_skips = 0
    protected_skips = 0
    eligible_steps = 0
    trace_dir = run_dir / "traces"
    if trace_dir.is_dir():
        for tf in sorted(trace_dir.glob("*.jsonl")):
            trace_arm = None
            prev_arb_head: str | None = None
            for line in tf.read_text(encoding="utf-8").splitlines():
                rec = json.loads(line)
                if rec.get("kind") == "header":
                    trace_arm = rec.get("arm")
                    prev_arb_head = None
                    continue
                if trace_arm != arm:
                    continue
                sh = rec.get("routing_shadow")
                if not isinstance(sh, dict):
                    prev_arb_head = (str(rec.get("arbiter_reason") or "").split(":", 1)[0].strip()) or None
                    continue
                indep_protected = prev_arb_head in ("destructive", "confirm", "blocked")
                if (sh.get("protected_prev") or indep_protected) and sh.get("would_skip"):
                    protected_skips += 1
                if sh.get("baseline_skip_reason") is not None:
                    baseline_skips += 1
                if not sh.get("counterfactual_available"):
                    prev_arb_head = (str(rec.get("arbiter_reason") or "").split(":", 1)[0].strip()) or None
                    continue
                eligible_steps += 1
                would_skip = bool(sh.get("would_skip"))
                actual_s2 = rec.get("system") == "s2"
                tp += would_skip and actual_s2
                fp += would_skip and (not actual_s2)
                fn += (not would_skip) and actual_s2
                tn += (not would_skip) and (not actual_s2)
                prev_arb_head = (str(rec.get("arbiter_reason") or "").split(":", 1)[0].strip()) or None
    elif rows:
        missing_traces = max(missing_traces, len(rows))

    precision = tp / (tp + fp) if (tp + fp) else None
    recall = tp / (tp + fn) if (tp + fn) else None
    menu_cost_per_call = (menu_cost_usd / menu_calls) if menu_calls else 0.0
    llm_cost_per_step = (llm_cost_usd / llm_calls) if llm_calls else 0.0
    # Conservative break-even: a TP saves 1 menu call; an FP swaps a menu call for 1 S2 step (net loss = llm_step - menu_call)
    breakeven_precision = (
        max(0.0, 1.0 - (menu_cost_per_call / llm_cost_per_step))
        if llm_cost_per_step > 0 and menu_cost_per_call > 0
        else None
    )
    est_net_saving_usd = tp * menu_cost_per_call - fp * max(0.0, llm_cost_per_step - menu_cost_per_call)

    passes_gate = (
        len(rows) > 0
        and duplicate_rows == 0
        and missing_traces == 0
        and reconcile_mismatches == 0
        and total_missing_usage == 0
        and protected_skips == 0
        and precision is not None
        and breakeven_precision is not None
        and precision > breakeven_precision
        and est_net_saving_usd > 0.0
    )
    return {
        "run_dir": str(run_dir),
        "arm": arm,
        "tasks": len(rows),
        "duplicate_rows": duplicate_rows,
        "missing_traces": missing_traces,
        "reconcile_mismatches": reconcile_mismatches,
        "total_jev_calls": total_jev_calls,
        "total_missing_usage_calls": total_missing_usage,
        "menu_calls": menu_calls,
        "menu_tokens": menu_tokens,
        "menu_cost_usd": round(menu_cost_usd, 6),
        "guard_calls": guard_calls,
        "verify_calls": verify_calls,
        "llm_calls": llm_calls,
        "llm_cost_usd": round(llm_cost_usd, 6),
        "jev_cost_usd": round(jev_cost_usd, 6),
        "total_cost_usd": round(llm_cost_usd + jev_cost_usd, 6),
        "eligible_steps": eligible_steps,
        "baseline_skips": baseline_skips,
        "protected_skips": protected_skips,
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "precision": round(precision, 4) if precision is not None else None,
        "recall": round(recall, 4) if recall is not None else None,
        "menu_cost_per_call": round(menu_cost_per_call, 6),
        "llm_cost_per_step": round(llm_cost_per_step, 6),
        "breakeven_precision": round(breakeven_precision, 4) if breakeven_precision is not None else None,
        "est_net_saving_usd": round(est_net_saving_usd, 6),
        "passes_gate": passes_gate,
    }


def evaluate_q20(run_dirs: list[Path]) -> dict[str, Any]:
    replicates = [score_run(d, arm="dual") for d in run_dirs]
    all_pass = len(replicates) >= 2 and all(r["passes_gate"] for r in replicates)
    return {
        "replicates": replicates,
        "q20_gate_passed": all_pass,
        "verdict": "GO_Q20B" if all_pass else "STOP_NO_Q20B",
    }


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Score Q20 shadow-routing runs against the pre-registered gate.")
    ap.add_argument("run_dirs", nargs="+", type=Path)
    args = ap.parse_args(argv)
    print(json.dumps(evaluate_q20(args.run_dirs), indent=2))


if __name__ == "__main__":
    main()
