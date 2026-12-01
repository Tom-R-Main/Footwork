# Q20. Does shadow pre-call routing (`prev_s2_same_url`) clear break-even on current web dual?

Pre-registered 2026-11-30, before any measured run. Build: commit `97da76a8` (plus this file),
carrying CT3 purpose-tagged Jev telemetry (`187a170e`), shadow routing logging (`prev_s2_same_url`),
`--shuffle-seed`, `--balance-arms`, `--budget-cap`, and `evals.q20_shadow`. Background:
`mathwork/notes/2026-11-30-footwork-applied-math.md` (F5 & F5 v2 grouped routing CV, ledger row
`1845a26eeed6`) and `jevdual/docs/notebook/2026-11-30-custody-and-telemetry.md` (CT3/CTS1).

## Observation

Across Q9 and Q9b (`results/q9-live-dev.md`, `results/q9b-coherent.md`), `dual` cut System 2 driver
steps by 26–29% (23% fewer model requests in Q9b) at zero false completions, but cost more than
`guarded` because Jev menu volume offset the LLM savings. Historical offline analysis on
`results/annotation/q1-s1-decisions.csv` (strictly consecutive dual steps in `q8-q9e`, $n = 234$,
4 missing-step gaps dropped, protected handbacks excluded) showed that a zero-parameter pre-call
rule—`prev_s2_same_url`: skip Jev when the immediately preceding step escalated to System 2 on the
same URL—achieved 89.0% precision / 54.0% recall (F1 0.672), beating 5-fold task-grouped and
leave-one-site-out L2 logistic regression and holding 86.4% precision on the `q8b` drift check.

However, `q8-q9e` predates the S2 judgment gate measured in Q8b, historical `results.json`
aggregated all Jev calls (menu, target retries, guard, verify) into one total, and web `dual` has
not been measured on the current runtime. Therefore we run a bounded **shadow** measurement first
rather than launching an active three-arm pilot directly.

## Hypothesis

H1: On the current runtime and `live-dev` split, `prev_s2_same_url` (evaluated read-only in shadow
mode on top of baseline `s2_control`, excluding `destructive`/`confirm`/`blocked` handbacks) finds
enough incremental high-precision skip opportunities in **both** `dual` replicates to clear each
replicate's measured conservative menu-cost break-even (`1 - menu_cost_per_call / llm_cost_per_step`)
with strictly positive estimated net savings, justifying the active Q20b pilot (~$4.70).

H0 alternatives:
- H0(a) **Insufficient precision or headroom:** in at least one `dual` replicate, shadow precision
  fails to clear its measured break-even or estimated net menu-call savings are $\le 0$ (e.g.,
  because current `s2_control` already absorbs the easy streaks or present-day sites drift).
- H0(b) **Instrumentation or safety defect:** purpose-tagged Jev telemetry fails exact
  reconciliation (`sum(by_purpose.calls) != jev_calls`), missing usage accounts for unmeasured
  cost obscuring break-even, or any protected handback triggers `would_skip == True`.

## Arms (read-only shadow logging; zero change to active decisions)

| arm | active behavior | shadow logging |
|---|---|---|
| `guarded` | System 2 alone behind the destructive gate and verifier (reference) | none (no S1 menu calls) |
| `dual` (replicate 1 & replicate 2) | Stock current `dual` + existing `s2_control` backoff; shadow never alters a decision | Records `routing_shadow` (`rule`, `baseline_eligible`, `baseline_skip_reason`, `would_skip`, `protected_prev`, `counterfactual_available`) and redacted pre-step `url` on every step |

## Frozen shadow rule (`prev_s2_same_url`)

Implemented read-only in `jevdual.s1.shadow_prev_s2_same_url`:
- Eligible only when `baseline_eligible` (`delegation is None` and not `only_when_delegated`) and
  baseline `s2_control` did **not** already skip (`counterfactual_available == True`).
- Fires (`would_skip = True`) iff `step - 1` exists in `s1_records`, its verdict was `escalate`,
  its redacted pre-step URL equals the current step's redacted pre-step URL (non-empty), and its
  verdict kind/reason is **not** protected (`destructive`, `confirm`, `blocked`) and **not** a
  synthetic `s2_control` skip.

## Predictions

- If H1: Both `dual` replicates reconcile with zero `reconcile_mismatches` and zero
  `protected_skips`; in both replicates, `precision > breakeven_precision` (measured directly from
  `jev_by_purpose["menu"]` and `llm_cost_usd / llm_calls`) and `est_net_saving_usd > 0`.
- If H0(a): Telemetry reconciles and `protected_skips == 0`, but at least one `dual` replicate
  misses break-even or has `est_net_saving_usd <= 0`.
- If H0(b): Any reconciliation mismatch or any `protected_skips > 0`.

## Design

- Split: `live-dev` (59 live tasks, `--live`, `--max-steps 25`), System 2 = `--llm meta`
  (Muse Spark 1.3 Contributor over Meta Model API), System 1 = TypeSafe Jev.
- Two replicates of `dual` plus one `guarded` reference, with deterministic permuted task order,
  balanced arm ordering on replicate 1, immutable `schedule.json`, and a **$1.40 hard combined
  budget cap**:
  1. Replicate 1 (`guarded` + `dual`, balanced arms, seed 20):
     `uv run --no-sync python -m evals.runner --split live-dev --live --arm guarded --arm dual --llm meta --shuffle-seed 20 --balance-arms --budget-cap 0.95 --out results/q20-shadow-r1`
  2. Replicate 2 (`dual`, seed 21, remaining budget `max(0, 1.40 - spent_r1)`):
     `uv run --no-sync python -m evals.runner --split live-dev --live --arm dual --llm meta --shuffle-seed 21 --budget-cap <remaining> --out results/q20-shadow-r2`
- Scoring: `uv run --no-sync python -m evals.q20_shadow results/q20-shadow-r1 results/q20-shadow-r2`,
  followed by `scripts/redact_results.py` on both output directories before committing any run
  artifacts (never committing `traces/` or `run.log`).
- No heldout splits (`heldout.yaml`, `live-heldout.yaml`) are run in Q20.

## Primary metrics and guardrails

- **Primary mechanism metrics (per `dual` replicate):**
  - Counterfactual incremental menu-call precision (`TP / (TP + FP)` on `counterfactual_available`
    steps) and recall (`TP / (TP + FN)`).
  - Measured menu-call cost (`jev_by_purpose["menu"] + jev_by_purpose["menu_target"]`), guard/verify
    cost (`jev_by_purpose["guard"]`, `jev_by_purpose["verify"]`), measured System 2 step cost,
    derived conservative `breakeven_precision`, and `est_net_saving_usd`.
- **Guardrails:**
  - `reconcile_mismatches == 0` across all task rows.
  - `protected_skips == 0` across all trace steps.
  - `total_missing_usage_calls` reported explicitly (if nonzero, conservatively price missing calls
    at the worst-case bound before claiming break-even).
  - Hard spend cap $\le \$1.40$ total across `r1` + `r2`; if budget stops either replicate early,
    report completed task counts explicitly and do not extrapolate unfinished tasks.

## Decision rule

- **GO to Q20b (~$4.70 active conditional pilot, separate approval):** Only if `evals.q20_shadow`
  returns `q20_gate_passed: true` (`GO_Q20B`)—meaning zero reconciliation mismatches, zero protected
  skips, and `precision > breakeven_precision` with `est_net_saving_usd > 0` in **both** `dual`
  replicates—and neither replicate was materially truncated by the budget cap.
- **STOP (do not buy Q20b):** If `q20_gate_passed` is false or inconclusive in either replicate.
  Record the measured purpose-tagged Jev breakdown and shadow metrics under `## Result` below and
  keep `dual` unchanged.

## Amendment before run 1 (2026-11-30)

System 2 provider changed from `--llm meta` (Muse Spark 1.3 Contributor) to `--llm claude-haiku-5-5`
(Anthropic API, Claude Haiku 5.5, $0.10 / $0.50 / $0.01 cache read per MTok) via the new
DemoGeek-parity dual-track provider layer (`jevdual/python/jevdual/providers.py`, supporting
coding-agent subscriptions `claude-code`/`codex`/`antigravity`/`opencode` and BYOK APIs
`anthropic`/`openai`/`openrouter`/`gemini`/`custom`). Using a fast sub-frontier model from the
frontier family (`claude-haiku-5-5`, with `claude-sonnet-5-5` available for harder escalations)
tests Footwork's guard and routing economics without relying on the legacy Meta Model API.

Updated launch commands (same 59-task `live-dev` split, seeds, arm balance, gate, and $1.40 total
hard budget cap):
1. Replicate 1 (`guarded` + `dual`, balanced arms, seed 20):
   `uv run --no-sync python -m evals.runner --split live-dev --live --arm guarded --arm dual --llm claude-haiku-5-5 --shuffle-seed 20 --balance-arms --budget-cap 0.95 --out results/q20-shadow-r1`
2. Replicate 2 (`dual`, seed 21, remaining budget `max(0, 1.40 - spent_r1)`):
   `uv run --no-sync python -m evals.runner --split live-dev --live --arm dual --llm claude-haiku-5-5 --shuffle-seed 21 --budget-cap <remaining> --out results/q20-shadow-r2`

## Result

*(Pending execution of Q20 under the $1.40 budget cap.)*
