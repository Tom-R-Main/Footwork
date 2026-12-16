# Opt-in pacing for filmed browser commands

## PTF1 · prediction · 2026-12-15 17:49
Hypothesis: The focus wait and the second scene and field reads in the gap between insertions explain avoidable work in the visible pacing study. A single fresh boundary read can verify the last acknowledged insertion and qualify the next.
Test: Simulate stationary and moving approaches, focused and result waits, and multiburst typing with the mode on and off. Perturb scene, custody, field, transport and settled readback. Check refusal priority, timing spans and exact receipts.
Predicts: The opt-in path removes only the implicit focus reading hold, one scene per successful stationary approach or preflight and one scene and inspection per gap. Every injected persistent fault stops further input without retry or unearned verification.
Against: Motion without a prior scene, altered default behavior, a missing final read, acceptance of a bad prefix or treating an acknowledgment alone as exact.
Refs: results/film-visible-pacing-v1-20261215/report.md, results/film-visible-pacing-v1-20261215/typing.json

## PTF2 · prediction · 2026-12-15 17:49
Hypothesis: The warm holder already retains the connection. Reusing the bridge alone cannot eliminate reattachment safely because tab handles change independently of the pinned page.
Test: Trace bind, attach, ownership, client checks and handle lifetime through the warm worker and holder. Check existing rebind evidence.
Predicts: A cached bridge would need new validation or fresh handles on every command.
Against: An existing stable handle and atomic identity proof allow bypassing attach with identical refusal behavior.

## PTFU1 · update · 2026-12-15 17:57
Resolves: PTF1 = failed
Observed: In the first simulation, pointer loss during the pause stopped the next send but credited one verified insertion before the pointer fence. Moving verification after the fence and ownership check left that event acknowledged with zero verified. A later failure preserved only the earlier verified prefix. Both focused clicks retained their proof and measured intervals. The simulated journey used eleven preflight scene reads instead of twenty, including the two refused probes.
Inferred: A shared read is sufficient for a plain field only when the entire pre-send guard succeeds. The receipt must distinguish partial dispatch from verified text. Rich hosts can have multiple DOM paths to the same logical offset and still need both inspections.
Next: Keep the corrected path opt-in. Compare guard costs on an isolated guest before drawing conclusions about viewer timing.
Refs: 554cd3f4, fe258801, tests/test_persistent_pacing_guards.py (test_one_ack_never_authorizes_a_second_send, test_later_partial_preserves_only_verified_prefix, test_only_proven_focus_skips_reading_delay, test_guards_and_exact_ledger)

## PTFU2 · update · 2026-12-15 17:57
Resolves: PTF2 = held
Observed: The warm worker checks its binding and live holder before invoking the CLI. HeldDriver.shutdown leaves the holder and its PrepareOnce attachment alive. BrowserBridge.attach binds fresh CUA handles by the unique page URL after browser_target.resolve checks the process and pinned target. BH2 observed different handles on one held driver. The typing inspector opens and closes a separate bounded reader.
Inferred: Caching the bridge would retain transient tab and snapshot state. It cannot replace the fresh catalog, client or ownership checks. Run 25 spent about 575 ms resolving and attaching across 33 commands, plus 89 ms validating at dispatch.
Next: Keep bind and dispatch pin checks. A future holder operation would have to return fresh handles under its lock, check the same holder incarnation, PID, window, profile, port, unique target and URL, and fence clients and command ownership. The worker must still rehydrate the current filmed state and policy and discard prior refs.
Refs: docs/notebook/2026-11-11-browser-holder.md (BH2), results/film-visible-pacing-v1-20261215/runs.jsonl, python/jevdual/session.py (bind), python/jevdual/browser_session_holder.py (Holder.handle, PrepareOnce), tests/test_browser_target.py

## PTFS1 · summary · 2026-12-15 17:57
Established: The corrected mode skips the default sleep only for a proven field focus transition. Explicit holds and all state-revealing waits remain. The no-post path refuses to enter motion without a scene check. The shared plain-field guard removes a scene and an inspection per gap while retaining final confirmation, settle, exact ledger and text-free timings. The requested offline suites passed, as did the wider regression run with six skips.
Uncertain: No new guest timing or movie was collected. A transient edit or loss of focus that resolves between samples can escape observation. The separate Linux scene work has not been integrated here.
Decision: Leave registered schedules unchanged. Construct Worker(fast=True) for an independently identified journey treatment and enable natural cadence separately. Enter any context-local Linux scene scope inside invoke's fresh context alongside fast_pacing. Early and Discard still require a reading interval for their prepared observations.
Refs: fe258801, tests/test_persistent_pacing_guards.py, evals/film_take/_warm_worker.py, results/film-visible-pacing-v1-20261215/typing.json

## PTFU3 · update · 2026-12-15 18:24
Observed: Review caught that `typed_input.py` reported `effect="partial"` and `outcome="partial"` under `merged=True` when burst 0 was acknowledged (`acknowledged=1`) and failed its post-send or shared guard (`verified=0`). Requiring `0 < verified <= acknowledged < planned` aligns zero-verified stops with `tests/test_filmed_typing.py` and `receipts.py` (`effect="unverifiable"`, `outcome="unknown"`), while preserving `partial` once at least one earlier burst is verified (`acknowledged=2, verified=1`).
Inferred: Acknowledgment without any verified burst proves dispatch happened, not that any change was observed; `partial` belongs strictly to cases with at least one verified burst followed by an unverified stop.
Next: Verify all offline typing, preflight, worker, and motion-stability suites on the integrated `feat/persistent-pacing-v2` branch.
Refs: python/jevdual/typed_input.py, python/jevdual/receipts.py, tests/test_filmed_typing.py, tests/test_persistent_pacing_guards.py (test_one_ack_never_authorizes_a_second_send, test_later_partial_preserves_only_verified_prefix)
