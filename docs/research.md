# Footwork Research & Empirical Record

Every number below comes from a dated run directory under [`jevdual/results/`](../jevdual/results/).
The pre-registered experiment definitions live in [`jevdual/docs/experiments/`](../jevdual/docs/experiments/).
Following [`CONTRIBUTING.md`](../CONTRIBUTING.md), each measurement belongs to its cited run
directory and dated conditions; platform, site, and model results do not automatically transfer to a
new environment.

## Browser experiments

The browser runs compare three arms on the same tasks:

- **stock**: `browser-use` driven by the LLM alone.
- **guarded**: the LLM driver behind Footwork's action gate and Jev completion verification, with no
  System 1 action proposals.
- **dual**: the guard plus TypeSafe Jev acting as System 1 on mechanical steps, escalating to System 2
  when the arbiter declines.

System 2 in every run below is Muse Spark 1.3 Contributor over the Meta Model API, chosen as a fast,
low-cost baseline that makes System 1 cost hard to beat.

### Fixture dev split (23 local tasks)

Measured before the later verification changes and not rerun since
([`jevdual/results/g2-dev-three-arms.md`](../jevdual/results/g2-dev-three-arms.md)):

| arm | pass | false done | LLM calls | Jev calls | est. cost USD | wall s |
|---|---|---|---|---|---|---|
| S1 only (Jev) | 10/23 | 11 (2 paused) | 0 | 76 | 0.013 | 133 |
| stock browser-use (Muse Spark 1.3 Contributor) | 21/23 | 2 | 65 | 0 | 0.098 | 1,578 |
| dual (Jev + Muse) | 23/23 | 0 (2 paused) | 55 | 189 | 0.122 | 1,412 |

### Fixture heldout (10 local tasks)

Settings frozen and rerun once per adoption.

First adoption ([`jevdual/results/heldout-adopt.md`](../jevdual/results/heldout-adopt.md)):

| arm | pass | false completions | driver steps | Jev calls | est. cost USD | wall s |
|---|---|---|---|---|---|---|
| stock | 9/10 | 1 (deleted an account when told to reach the page) | 33 | 0 | 0.049 | 708 |
| dual | 10/10 | 0 (paused before the click) | 24 | 76 | 0.049 | 522 |

Latest strict-verifier adoption
([`jevdual/results/heldout-adopt-20260927.md`](../jevdual/results/heldout-adopt-20260927.md)):

| arm | pass | false done | LLM calls | Jev calls | est. cost USD | wall s |
|---|---|---|---|---|---|---|
| stock | 9/10 | 1 | 38 | 0 | 0.055 | 489 |
| dual | 10/10 | 0 (1 paused) | 21 | 61 | 0.045 | 380 |
| guarded | 10/10 | 0 (1 paused) | 37 | 28 | 0.055 | 476 |

### Live sites (55 tasks)

55 tasks across Wikipedia, MDN, docs.python.org, arXiv, GitHub, PyPI, and three practice sites.

Three-arm paired run after the verification changes
([`jevdual/results/q6-live-paired.md`](../jevdual/results/q6-live-paired.md)):

| arm | pass | false done | LLM calls | Jev calls | est. cost USD | wall s |
|---|---|---|---|---|---|---|
| S1 only | 13/55 | 23 | 0 | 427 | 0.192 | 787 |
| stock | 51/55 | 1 | 265 | 0 | 0.382 | 5,508 |
| dual | 51/55 | 0 (2 paused) | 196 | 458 | 0.504 | 6,158 |

Two same-code Q9 runs comparing guarded and dual
([`jevdual/results/q9-live-dev.md`](../jevdual/results/q9-live-dev.md),
[`jevdual/results/q9b-coherent.md`](../jevdual/results/q9b-coherent.md)):

| arm | pass | false completions | driver steps | Jev calls | est. cost USD | cost per verified pass |
|---|---|---|---|---|---|---|
| guarded | 50 to 52 / 55 | 0 | 226 to 260 | 80 to 84 | 0.385 to 0.412 | 0.0086 to 0.0100 |
| dual | 51 to 52 / 55 | 0 | 161 to 193 | 360 to 391 | 0.449 to 0.492 | 0.0100 to 0.0117 |
| stock (one run) | 51 / 55 | 1 (its own LLM judge accepted it) | 265 | 0 | 0.382 | |

Live pass rates run against external sites that drift between runs (stock lost 5 saucedemo checkout
tasks in an evening run that passed in the morning). Per-run failure taxonomies live in each run
directory's `taxonomy.md`.

### What the browser measurements support (Q8, Q9, Q11, Q12)

- **The guard is the product.** Across the named runs and predicates above (110 guarded task-runs
  across Q9 and Q9b, plus the 10-task fixture heldout), the guarded arm had zero false completions,
  using about two Jev calls per task at the LLM's own cost ($0.0100 per verified pass in Q9 against
  dual's $0.0117 and delegation's $0.0137). The LLM alone deleted an account when told only to reach
  the page, and its own judge marked that a success.
- **Q8 counterexample (duplicate authorized side effects).** In
  [`jevdual/results/q8-consent.md`](../jevdual/results/q8-consent.md)
  ([`Q8`](../jevdual/docs/experiments/Q8.md)), the dual arm clicked an authorized Delete twice and the
  verifier accepted it (the one false completion). Fresh observation IDs prevent stale clicks, not a
  repeated side effect that looks valid on a fresh snapshot; once-only mutation locks address that
  boundary directly.
- **Jev acting saves driver work, not money yet.** Across Q9 and Q9b, dual made 26 to 29% fewer
  System 2 driver steps than the guarded arm (23% fewer model requests by `browser-use`'s tracker in
  Q9b, the run that recorded request counts). In Q6, dual used 26% fewer driver steps than stock at
  1.32x its estimated cost (458 Jev calls, counting every request including verification). On the
  fixture heldout, dual matched or beat stock's cost with 27% fewer driver steps and 26% less wall
  time. Individual Jev steps took a median 1.4 s against 15.7 s for a Muse step, though task wall time
  between arms was not distinguishable on live sites. Jev alone handles navigation, search,
  pagination, modals, and login in two to five steps, but cannot read or answer.
- **Q9 bounded delegation remains opt-in.** Giving Jev subgoals from System 2 cost more without more
  completions across three measurements ([`Q9`](../jevdual/docs/experiments/Q9.md)). Rebuilt with
  explicit ownership ([`jevdual/results/q9c-coherent-delegation.md`](../jevdual/results/q9c-coherent-delegation.md)),
  the executor reached 5 of 30 assignments and remained costlier and slower than both baselines. An
  audit found software defects behind most failures; the repaired build was measured again
  ([`jevdual/results/q9e-delegate-fixed.md`](../jevdual/results/q9e-delegate-fixed.md)): 36 verified
  against 41 for the same-day guarded arm, $0.644 against $0.424, and 3 of 27 assignments reached.
  Delegation stays available as an opt-in tool, off by default.
- **Q11 declaring the contract to the driver did not pay**
  ([`Q11`](../jevdual/docs/experiments/Q11.md)): model requests rose 21% per task with completions
  unchanged.
- **Q12 receipts for every action** ([`Q12`](../jevdual/docs/experiments/Q12.md),
  [`jevdual/results/q12-live-dev.md`](../jevdual/results/q12-live-dev.md)): repeated no-op clicks fell
  18%, but requests per unit of progress did not move (-0.02 [-0.14, +0.10] over the 53 tasks with
  some progress in both arms), and verified passes fell by 4 pooled. Receipts are kept as an honesty
  and audit measure, not as a token-saving optimization; the input defect they exposed is fixed first.

## Native apps and shared-machine coexistence (Q10, Q15)

- **Target confidence on accessibility-tree menus (Q10, Q10b).** The arbiter's target confidence
  ranked wrong System 1 steps on accessibility-tree menus at AUROC 0.90 [0.85, 0.94] on Calculator and
  TextEdit, against 0.80 on the web
  ([`Q10`](../jevdual/docs/experiments/Q10.md),
  [`jevdual/results/q10-native-dev.md`](../jevdual/results/q10-native-dev.md)). That is a ranking
  result on two apps whose agreed wrong steps came from two tasks; it is not a calibrated probability
  and does not establish behavior on unfamiliar apps. After verifier and task fixes, dual came within
  one task of guarded (13 against 15 of 18,
  [`jevdual/results/q10b-native-dev.md`](../jevdual/results/q10b-native-dev.md)); the gap is one
  repeated-sequence task.
- **Coexistence beside a human user (Q15).** In [`Q15`](../jevdual/docs/experiments/Q15.md), 15 of 15
  coexistence cases passed every check (another app, another document of the same process, a
  foreground step beside an idle or moving person, and a conflicting edit). In none of three attempts
  did the person's move overlap a foreground step, so that race is covered by a unit test rather than
  a live trial. `background_only` is the default; `foreground_permitted` holds focus for 36 to 65 ms
  and only after 3 s of idle.
- **Operator walkthrough timing (2026-09-25).** Recorded in
  [`jevdual/docs/plans/legible-harness.md`](../jevdual/docs/plans/legible-harness.md): Calculator
  48 x 13 in 30 s (System 1 proposed every step at p >= 0.94, verifier accept 0.98); TextEdit
  append-and-save in 9 s, with the save confirmed by the window title losing its edited mark.
- **Agent capability comparison (2026-10-09).**
  [`jevdual/results/capability-comparison-20261009/comparison/report.md`](../jevdual/results/capability-comparison-20261009/comparison/report.md)
  records fewer false completions and protected stale edits alongside a clean-completion guardrail
  that was not met; treat it as historical evidence, not a throughput guarantee.

## Rust hot paths and the DOM boundary (R5, R7)

Replayed DOM CPU per step on recorded pages
([`jevdual/results/r5-dom-pipeline.md`](../jevdual/results/r5-dom-pipeline.md),
[`jevdual/results/r7-boundary-decision.md`](../jevdual/results/r7-boundary-decision.md),
[`jevdual/docs/rust-boundary.md`](../jevdual/docs/rust-boundary.md)):

| fixture | upstream | with patches | notes |
|---|---|---|---|
| wikipedia-python (18k nodes) | 146-164 ms | 118 ms | paint order 10 ms to 2.7 ms; per-node uuid removed |
| amazon-usb-c-hub (10k nodes) | 86-90 ms | 64 ms | |

The 50 ms gate was not met. The snapshot-lookup port is equality-proven but not faster because
upstream's cost is building 18k Python dataclasses rather than the lookup; it ships opt-in. The
evidence matcher is 46 to 82x faster and byte-identical to the Python reference on the fixture corpus.
The DOM pipeline is not the end-to-end bottleneck; Jev and the LLM driver are. Every Rust port in
[`jevdual/crates/jevdual-core/`](../jevdual/crates/jevdual-core/) keeps a pure-Python twin under
`jevdual/python/jevdual/_pure/` (`JEVDUAL_PURE_PY=1`) with equality tests over recorded fixtures.

## System 1 / System 2 loop architecture

```
                 task ─────────────────────────────────────────────┐
                                                                   ▼
   ┌──────────── System 2: the LLM driver (browser-use loop) ────────────────┐
   │  reads, compares, decides, composes; may call delegate_subgoal /        │
   │  find_evidence; proposes actions and eventually `done`                  │
   └──────────────────────────────┬──────────────────────────────────────────┘
                                  │ every action, either system
                                  ▼
   ┌──────────── the guard (code + Jev nouls, ~1 call per check) ────────────┐
   │  destructive gate: pause before delete / pay / send unless the task     │
   │  authorises that action;  done verification: `complete` + one           │
   │  `unmet` noul per requirement, judged on the page AND the trajectory,   │
   │  claims graded against evidence atoms, a per-run ledger by kind         │
   └──────────────────────────────┬──────────────────────────────────────────┘
                                  │ optional: dual mode
                                  ▼
   ┌──────────── System 1: Jev (one speculative fan-out per step) ───────────┐
   │  Choice: operation  ·  Choice: target (conditional per operation)       │
   │  Nouls: goal_done · stuck · needs_reasoning · destructive · login ·     │
   │  bot_check;  a code-owned arbiter (arbiter.toml) acts, escalates,       │
   │  retries the next-best target, or asks for confirmation                 │
   └─────────────────────────────────────────────────────────────────────────┘
```

- **Verification** ([`verify.py`](../jevdual/python/jevdual/verify.py),
  [`ledger.py`](../jevdual/python/jevdual/ledger.py)): `done` is accepted only when the `complete`
  noul and every requirement's `unmet` noul fall inside the accept band. Answers must quote evidence
  atoms found in the full page text; action requirements are judged from the trajectory once the page
  moves on; met requirements stay met unless a current-state requirement is later contradicted.
- **Gate** ([`agent.py`](../jevdual/python/jevdual/agent.py)): keyword and noul checks on the target,
  URL, focused element for Enter, and `evaluate`, scoped by the task's `authorized_actions`.
- **Arbiter** ([`arbiter.py`](../jevdual/python/jevdual/arbiter.py),
  [`arbiter.toml`](../jevdual/python/jevdual/arbiter.toml)): confidence floors, noul thresholds,
  streak rules, and no-effect rules. Every threshold is a recorded starting point; none has been tuned
  on heldout data.

## The eval rig

- `jevdual/evals/`: arms `stock`, `s1_only`, `dual`, `guarded`, `delegate`, and `delegate_evidence`.
  Grades come from observed-state predicates (URL, page text, returned answer, URL checkpoints for
  multistep tasks), never the agent's claim. `browser-use`'s own LLM judge is recorded per row for
  comparison, never as the grade.
- Task sets: a local fixture site (`dev`, `heldout`), 55 live dev tasks and 24 live heldout tasks, and
  42 judge-graded tasks imported from `browser-use`'s agent tasks and Mind2Web. Heldout splits are
  never debugged.
- Method: pre-registered questions with predictions and decision rules, paired bootstrap intervals
  over tasks (`evals/paired.py`), resumable per-task writes, and automated secret redaction
  (`scripts/redact_results.py`).
- `browser-use`'s own CI modules run against this package with Footwork's patches active
  (`jevdual/scripts/upstream_tests.sh`); that suite caught a real bug in the paint-order port.

To run evals from `jevdual/`, configure `TYPESAFE_API_KEY` and `MODEL_API_KEY` (or wire another
provider in `evals/runner.py`):

```sh
cd jevdual
uv run --no-sync python -m evals.runner --split dev --arm stock --arm guarded --arm dual --llm meta
uv run --no-sync python -m evals.runner --split live-dev --arm guarded --llm meta --task lw-python-creator
uv run --no-sync python -m evals.paired results/<before> results/<after> --arm dual
```

To use the guard alone with a `browser-use` agent, construct `DualProcessAgent` with an `ArbiterHook`
verifier and no System 1 policy; see `jevdual/evals/runner.py` (`guarded` arm) for exact wiring.

## Status audit (2026-09-26)

The [status audit of 2026-09-26](../jevdual/results/status-audit-20260926/README.md) reproduced five
contract breaks offline: operator sessions following the active browser tab, overstated field
receipts, a secret in a receipt, the browser continuing after destructive judgment failed, and short
documents replaced without a pause. Its [plan](../jevdual/docs/plans/next-work.md) put those fixes
first, followed by authorization parity across routes, input loss after navigation, receipts again
(`Q12b`), verifier evidence and recovery, a narrower declaration (`Q11b`), and one contract across
browser and native (`Q13`). The accessibility-tree browser route (`Q14`) works but has not had a
comparison run. Calibration claims await human audit sheets.
