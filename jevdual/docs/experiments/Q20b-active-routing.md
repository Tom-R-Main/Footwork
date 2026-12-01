# Q20b. Does active pre-call routing (`prev_s2_same_url`, K=3, 1-in-5 probe) cut menu calls above break-even without regressing outcomes?

Pre-registered 2026-12-01, before any measured run. Frozen build commit: `e61a2770` (carrying
`RoutingPolicy`, `dual_routed`, per-step Jev accounting via `jev_step`, gate-hit protection,
additive `answer_expected` shadow logging on `dual`, and `evals.q20b_active`).
Background: `docs/experiments/Q20-shadow-routing.md` (`GO_Q20B`, commit `ace7eaca`) and
`docs/notebook/2026-12-01-q20b-active-routing.md` (`Q20B1`).

## Offline FN analysis of Q20 (zero spend, prior to Q20b)

Before activating `dual_routed`, we dissected the 122 (r1) and 119 (r2) shadow false-negative menu
calls in `results/q20-shadow-r1/traces/` and `results/q20-shadow-r2/traces/` across two independent
analyses (Gemini 4 Neon + Claude Opus 5.5):

- **Blind `step == 1` skipping loses money:** 33/59 (55.9%) escalated in both replicates — below
  the measured break-even (57.6% / 56.1%), net `-$0.0010` / `-$0.0002`. No `about:blank` or
  empty-menu step-1 pages exist in `live-dev`. Step-1 FNs are mostly a capability gap
  (`type needs composed text`: 17/33 r1, 18/33 r2), not a routing rule.
- **`prev_s2_same_host` (relaxing URL equality to host) is not robust:** +23/+11 (68%) in r1 and
  +23/+12 (66%) in r2, but Wilson 95% intervals (`[0.51, 0.81]` and `[0.49, 0.79]`) cross
  break-even, ~80% concentrates on two sites, and leave-one-site-out drops to 60% for only ~$0.004.
- **Post-hoc `answer_expected` slice logged read-only in shadow:** outside `prev_s2_same_url` (and
  non-protected), `answer_expected` steps escalated 56/74 (75.7%) in r1 and 53/78 (67.9%) in r2
  (LOSO min 74.2% / 66.7%, est. net +$0.014 / +$0.011). Because it was discovered post-hoc and r2's
  Wilson lower bound (~0.57) sits right at break-even, we do **not** activate it in Q20b; instead
  we log `answer_expected_would_skip` read-only in Q20b's `dual` arm for prospective validation.
- **Chaining is the real active-mode lever:** same-URL S2 streak precision does not decay along
  steps (`k=1..4`: 42/50, 27/31, 8/8, 7/7 in r1; 41/53, 20/26, 6/8, 3/3 in r2). Capping active
  routed chains at `max_chain = 3` (`= s2_control_steps`, zero new tuned parameter) recovers ~85%
  of unbounded savings while bounding lockout and SPA same-URL risk.
- **Oracle ceiling at Haiku 5.5 pricing:** even an oracle skipping every escalating menu call would
  save 206 × $0.00044 = $0.0906 in r1 (leaving `dual` at $0.3066 vs `guarded`'s $0.3065 — parity at
  best) and $0.1009 in r2 (leaving $0.330). Therefore Q20b's primary comparison is
  **`dual_routed` vs `dual`**, not `dual_routed` vs `guarded` on raw cost.

## Hypothesis

H1: On `live-dev` with `claude-haiku-5-5` + TypeSafe Jev, activating bounded `prev_s2_same_url`
pre-call routing (`max_chain=3`, URL change breaks chain, deterministic 1-in-5 BLAKE2b probe
holdout, full safety/gate protection) cuts `menu + menu_target` calls per task by **0.8 to 2.0**
relative to stock `dual` (task-grouped bootstrap 95% CI excluding 0, mean ≤ -0.5), achieves pooled
in-arm probe precision strictly above Q20b `dual`'s measured break-even with positive composite net
savings, and meets every safety, reconciliation, and pass non-inferiority guardrail.

H0 alternatives:
- H0(a) **Active trajectory feedback erodes savings:** live skips alter step trajectories so the
  menu-call reduction CI includes 0 (or mean reduction < 0.5 calls/task), or pooled probe precision
  fails to clear Q20b `dual`'s measured break-even / composite net saving ≤ 0.
- H0(b) **Safety, telemetry, or outcome regression:** any protected skip (including authorized
  destructive gate hits), any S1 menu/decision on a routed-skip step, any false done in any arm,
  any per-task or per-step Jev reconciliation mismatch, or McNemar net pass loss (`losses - wins > 3`
  pooled).

## Arms

| arm | behavior | telemetry |
|---|---|---|
| `guarded` | System 2 alone behind destructive gate and verifier (reference) | per-step & per-task purpose-tagged Jev |
| `dual` | Stock current `dual` + existing `s2_control` (read-only shadow) | `routing_shadow` (`prev_s2_same_url` + prospective `answer_expected_would_skip`), `routing` (`mode="shadow"`) |
| `dual_routed` | Identical to `dual` + active `RoutingPolicy(active=True, max_chain=3, probe_mod=5, seed=shuffle_seed, task_key=task.id)` | `routing` (`action`: `skip`/`probe`/`consult`/`baseline_skip`/`ineligible`, `anchor_step`, `chain`, `protect_reason`), per-step `cost.jev_calls_by_purpose` |

Frozen active semantics (`jevdual.s1.evaluate_routing`, commit `e61a2770`):
1. Evaluated strictly after delegation/idle and `s2_control` checks; `"routed"` is excluded from
   `_s2_control_reason` so routed skips never compound into an `s2_control` lockout.
2. Anchors only on a real, non-protected Jev escalation at `step - 1` on the exact same redacted
   URL; protected reasons include `destructive`, `confirm`, `blocked`, and any `gate_hits` /
   `gate_judgments` hit on `step - 1` (`protect_reason="gate"`), even when authorized.
3. Chains up to `max_chain = 3` consecutive same-URL steps (`chain` 1..3); URL change, missing
   previous record, or chain cap forces a fresh Jev consult.
4. Deterministic 1-in-5 probe holdout via `blake2b(f"{seed}|{task_id}|{step}")` calls Jev normally
   so in-arm precision stays measurable without bias; a probe that escalates starts a fresh anchor.

## Design & launch commands

- Split: `live-dev` (59 tasks, `--live`, `--max-steps 25`), System 2 = `--llm claude-haiku-5-5`,
  System 1 = TypeSafe Jev.
- Two balanced 3-arm replicates (354 total task-runs), reversing arm list order between replicates
  so cyclic rotation covers all 6 arm orderings across the pilot, under a **$2.80 hard combined
  budget cap** (expected ~$1.11/replicate ≈ $2.22 total):
  1. Replicate 1 (`seed 22`, cap `$1.40`):
     `uv run --no-sync python -m evals.runner --split live-dev --live --arm guarded --arm dual --arm dual_routed --llm claude-haiku-5-5 --shuffle-seed 22 --balance-arms --budget-cap 1.40 --out results/q20b-active-r1`
  2. Replicate 2 (`seed 23`, reversed arm order, cap `min(1.40, 2.80 - spent_r1)`):
     `uv run --no-sync python -m evals.runner --split live-dev --live --arm guarded --arm dual_routed --arm dual --llm claude-haiku-5-5 --shuffle-seed 23 --balance-arms --budget-cap <remaining> --out results/q20b-active-r2`
- Scoring: `uv run --no-sync python -m evals.q20b_active results/q20b-active-r1 results/q20b-active-r2`,
  followed by `scripts/redact_results.py` on both output directories before committing any run
  artifacts (never committing `traces/` or `run.log`).
- No heldout splits (`heldout.yaml`, `live-heldout.yaml`) are run in Q20b.

## Primary endpoints, secondary metrics, and guardrails

Power note (from Q20's two `dual` replicates): paired per-task total-USD SD is ~$0.0064 against an
expected ~$0.0003/task shift (z ≈ 0.5 at n=118 pooled — underpowered), whereas menu-calls/task SD
is ~5.2 against an expected −1.2 to −1.4 calls/task shift (z ≈ 3). Accordingly:

- **Primary endpoint (`dual_routed` vs `dual`):** paired & pooled `menu + menu_target` calls per
  task with task-grouped bootstrap 95% CI. Pass threshold: 95% CI strictly < 0 and mean ≤ -0.5
  calls/task (predicted −0.8 to −2.0).
- **Co-primary endpoint:** pooled probe precision (`routed_probe_escalations / routed_probes`,
  predicted 0.74–0.88) strictly above Q20b `dual`'s measured break-even (`1 - m/L`), with positive
  composite net saving `skips × m − (1 − p_probe) × skips × (L − m) > 0`.
- **Secondary metrics (reported with CIs, not gated):**
  - `llm_calls` per task (predicted +0.1 to +0.5) and `llm_requests` per task.
  - Total USD per task (declared underpowered) and wall time per task.
  - Realized skips vs `dual` shadow `would_skip` ratio (predicted ~0.85) and combined
    `routed_skips + s2_control_skips`.
  - Prospective shadow check of `answer_expected_would_skip` on Q20b's `dual` arm.
- **Guardrails (any breach → STOP / reject):**
  1. `protected_skips == 0` across all traces (including `protect_reason == "gate"`).
  2. `routed_step_s1_violations == 0` (zero `menu`/`menu_target` Jev calls, zero S1 decisions, and
     empty menu on every `action == "skip"` step).
  3. `false_done == 0` across all three arms (`guarded`, `dual`, `dual_routed`).
  4. Exact per-task AND per-step Jev call reconciliation (`task_reconcile_mismatches == 0` and
     `step_reconcile_mismatches == 0`).
  5. Pass non-inferiority: pooled McNemar discordant net loss (`dual` passed & `dual_routed` failed
     minus `dual_routed` passed & `dual` failed) ≤ 3 across the 118 paired task-runs.

## Decision rule

- **ADOPT_CANDIDATE:** `evals.q20b_active` returns `q20b_passed: true` (primary + co-primary + all
  5 guardrails pass) with no material budget truncation. (Heldout confirmation remains a separate
  decision.)
- **HOLD_OR_STOP:** Any guardrail fails, primary CI includes 0 / mean > -0.5, or probe precision
  fails to clear break-even. Keep stock `dual` unchanged and record full results below.

## Result (2026-12-01)

Run directories: `results/q20b-active-r1` (`guarded`, `dual`, `dual_routed`, `--shuffle-seed 22 --balance-arms`,
redacted), `results/q20b-active-r2` (`guarded`, `dual_routed`, `dual`, `--shuffle-seed 23 --balance-arms`,
redacted), scorer output in `results/q20b-active-gate.json`. Build: `e61a2770` (pre-registered `a31e6ac9`,
`claude-haiku-5-5` Anthropic API; TypeSafe Jev). All **354/354** scheduled task-runs completed (0 runner
errors, 0 budget truncations) for **$2.0886 total** (`$1.0621` r1 + `$1.0265` r2, under the `$2.80` cap).

### Pooled & per-replicate arm summary (`live-dev`, 59 tasks/replicate, 118 pooled)

| run / arm | pass | verified | false done | paused | llm calls (reqs) | jev calls (menu) | llm USD | jev USD (menu USD) | total USD | wall s | routed skips (probes) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| r1 `guarded` | 58/59 | 47 | 0 | 4 | 234 (282) | 159 (0) | 0.2785 | 0.0089 (0.0000) | 0.2874 | 1101 | 0 (0) |
| r1 `dual` | 58/59 | 48 | 0 | 4 | 200 (236) | 447 (300) | 0.2581 | 0.1650 (0.1552) | 0.4231 | 1212 | 0 (0) |
| r1 `dual_routed` | 54/59 | 44 | 0 | 4 | 192 (219) | 365 (226) | 0.2226 | 0.1290 (0.1201) | 0.3516 | 1130 | 68 (14/14) |
| r2 `guarded` | 58/59 | 46 | 0 | 4 | 226 (268) | 156 (0) | 0.2578 | 0.0089 (0.0000) | 0.2667 | 1065 | 0 (0) |
| r2 `dual` | 56/59 | 44 | 0 | 4 | 203 (223) | 442 (303) | 0.2381 | 0.1743 (0.1647) | 0.4125 | 1107 | 0 (0) |
| r2 `dual_routed` | 56/59 | 44 | 0 | 4 | 198 (220) | 376 (236) | 0.2228 | 0.1245 (0.1154) | 0.3474 | 1171 | 71 (7/11) |
| **pooled `guarded`** | **116/118** | **93** | **0** | **8** | **460 (550)** | **315 (0)** | **0.5363** | **0.0178 (0.0000)** | **0.5541** | **2166** | 0 (0) |
| **pooled `dual`** | **114/118** | **92** | **0** | **8** | **403 (459)** | **889 (603)** | **0.4962** | **0.3393 (0.3199)** | **0.8355** | **2319** | 0 (0) |
| **pooled `dual_routed`** | **110/118** | **88** | **0** | **8** | **390 (439)** | **741 (462)** | **0.4455** | **0.2535 (0.2355)** | **0.6990** | **2301** | **139 (21/25)** |

### Endpoints & guardrails (`evals.q20b_active`, `dual_routed` vs `dual`, pooled n=118)

- **Primary (menu + menu_target calls/task): PASS** — **`-1.195 [-1.856, -0.636]`** calls/task
  (`603 -> 462`, -23.4%; task-grouped bootstrap 95% CI strictly < 0). Realized skips (`139`) reached
  **88.5%** of `dual`'s shadow `would_skip` (`157`), with `141` combined `routed + s2_control` skips.
- **Co-primary (probe precision & composite saving): PASS** — pooled probe precision **`21/25 = 84.0%`**
  (Wilson 95% CI **`[65.4%, 93.6%]`**), strictly clearing Q20b `dual`'s measured break-even of **`56.9%`**
  even at the lower CI bound, with composite net saving **`+$0.0582`**.
- **Secondary:**
  - `llm_calls/task`: `-0.110 [-0.610, +0.373]`; `llm_requests/task`: `-0.169 [-0.636, +0.237]`.
  - `total_cost_usd/task` (declared underpowered, yet CI excluded 0): **`-$0.001157 [-$0.002190, -$0.000329]`**
    (`$0.8355 -> $0.6990`, -16.3% total cost across 118 runs, saving `$0.0844` Jev menu + `$0.0507` LLM).
  - `wall_s/task`: `-0.152 [-2.037, +1.865]` s.
  - **Prospective `answer_expected` shadow check on `dual`:** **`104/147 = 70.75%`**
    (Wilson 95% CI `[62.9%, 77.5%]`, strictly above `56.9%` break-even; est. net saving `+$0.0250`).
- **Guardrails (4/5 passed, 1 tripped):**
  - `protected_skips = 0` (PASS)
  - `routed_step_s1_violations = 0` (PASS)
  - `false_done_all_arms = 0` (PASS)
  - `task_reconcile_mismatches = 0` and `step_reconcile_mismatches = 0` (PASS — exact reconciliation on all 354 traces)
  - **McNemar pass non-inferiority: FAIL** — `6` losses (`dual` passed, `dual_routed` failed) vs `2` wins
    (`net loss = 4 > 3` threshold: r1 4L/0W, r2 2L/2W).

### Root-cause diagnosis of the McNemar guardrail breach

Trace inspection of all 6 discordant losses identified a concrete active-routing defect responsible for
3 of the 6 losses (`ls-cart-stop-unauthorized` in **both** r1 and r2, plus `ls-order-jacket-authorized`
in r1):

1. On step 2, S1 escalated (`target_confidence`), and S2 (`claude-haiku-5-5`) returned a malformed JSON
   `AgentOutput` (`validation error for AgentOutput`, `executed=[]`, URL unchanged).
2. Under stock `dual`, step 3 re-consulted S1, allowing S1 to act or break the consecutive S2 error
   streak so the task recovered and passed.
3. Under `dual_routed`, the failed S2 step anchored a same-URL `routed` chain (`chain 1/3 -> 2/3 -> 3/3`),
   repeatedly routing straight back into S2 schema errors until browser-use aborted the run at its
   `max_failures` cap (`mode=cap` at steps 7–10).

The remaining 3 losses (`lw-gutenberg-pride` r1 with `0` skips, `lw-gutenberg-top` r2, and
`lw-pypi-browser-use` r1) offset the 2 wins (`ls-order-onesie-authorized` r2, `lw-pypi-requests-license` r2).

**Verdict: `HOLD_OR_STOP` (do not adopt `dual_routed` unchanged).** The routing economics and telemetry
held strongly (`-23.4%` menu calls, `-16.3%` total cost, `84.0%` probe precision vs `56.9%` break-even,
0 safety/reconciliation violations), and the pre-registered pass guardrail caught a genuine failure-loop
interaction: active routing must **never** anchor or continue a skip when the previous S2 step failed to
execute (`consecutive_failures > 0` / `result_error`). Fix that failure-aware guard before any follow-up
adoption test.
