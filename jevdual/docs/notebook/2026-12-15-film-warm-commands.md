# Reusing command imports within one isolated filmed take

## FWWC1 · prediction · 2026-12-15 01:20
Question: Can the host reuse a Python interpreter for the short commands without keeping a browser controller, authority or verification result between them?
Hypothesis: One private child, bound only after a successful scratch start, can run each registered look, preflight and do through the complete JSON CLI in a fresh context. The existing workflow can still require every independent observation, receipt, gesture and hold. Keeping start, both ledger boundaries and done one-shot leaves an independent path to close an interrupted take.
Test: Exercise synthetic Harbor and Folio journeys, focused and unfocused fields and filter routes with fake browser, fixture and capture peers. Exercise the real router, parser, coordination and ledger. Separately exercise bounded inherited pipes with isolated test processes. Change identities, arguments, plan, cancellation, replies, deadlines and cleanup. Test sequential commands for leaked logging, input, context and prior responses. No live hardware, desktop, recorder, browser, account, network or private attempt.
Predicts: Clean routes keep the original ordered sidecars, independently checkable command boundaries and offline closure. An unexpected route or identity is refused before input. Lost or invalid acknowledgements cannot authorize the next action, repeat an input or prevent the ordinary matched end attempt. A later command gets no previous result or claim.
Against: A guard, reading hold or check is skipped, a damaged result advances the take, an action is replayed, a secret reaches diagnostics, a child outlives normal cleanup or cross-command state changes a later decision.
Refs: evals/film_take/host.py, evals/film_take/journey.py, python/jevdual/agent_cli.py, python/jevdual/session.py, docs/notebook/2026-12-14-portable-workflows.md FWPW44

## FWWC2 · prediction · 2026-12-15 01:20
Hypothesis: Reusing imports cuts a material part of repeated command startup even while parsing arguments and reacquiring coordination for every request.
Test: Run the separately registered bounded offline comparison on a frozen commit with a fresh temporary home and a fixed missing-session look. Compare the same controlled CLI refusal through the one-shot path and the private child's invocation mechanism, including startup and shutdown.
Predicts: The repeated-command batch meets the pre-registered relative time threshold and preserves the exact refusal on every command.
Against: A batch leaks state or differs in outcome, the time threshold is missed, or the comparison requires a live effector or changes to a production guard.
Refs: docs/experiments/film-warm-commands-dev-v1.md

## FWWCU1 · update · 2026-12-15 01:35
Resolves: FWWC1 = held
Observed: The in-memory worker ran both layouts and both focus paths across every named profile through the JSON CLI. The standalone routes also exported. Simulated changes to the session, holder, plan, command, receipt, probe refusal or hold stopped the attempt. With a lost action response only the one-shot end followed. A revoked reservation stopped subsequent work and the same offline end was attempted. In separate child-process tests, truncated, wrong, repeated and oversized replies and missed deadlines closed the pipes and reaped the child. The verifier rejected reordered or out-of-ledger command intervals even after replacing the outer file hash.
Inferred: A private worker can keep imports without borrowing the prior invocation's claim or result. The separate simulations do not yet test serialization, child startup, claim boundaries and evidence joins together.
Next: FWWC3. Keep the original workflow, timing and admission rules fixed.
Refs: f5f09539, tests/test_film_command_pipe.py, tests/test_film_warm_commands.py

## FWWC3 · prediction · 2026-12-15 01:35
Hypothesis: A real isolated interpreter can exchange all commands of the synthetic journey with the host while independently taking and releasing coordination claims on each CLI call. Parent and child can join the same private ledger and command clock without an extra controller.
Test: Exercise the private pipes with a test-only child using the synthetic held-browser peer, simulated observer packets and a temporary coordination registry. Keep the actual CLI, session on disk, shot files, host state checks and exporter. Lose a response after an executed simulated action and interrupt the child between commands. Use no network or real desktop, device, browser, recorder, credentials or private run.
Predicts: One child handles every short command of a complete journey with a new active claim on each invocation. Its successful stamps verify after closure. With a lost response or early exit there is no further input or export and the matching take can still close.
Against: An interpreter boundary changes a decision, affects the next command's state, leaves a claim, requires a relaxed timeout or lets the host issue a replacement input after losing contact.
Refs: FWWCU1, evals/film_take/_command_pipe.py, evals/film_take/_warm_worker.py

## FWWCU2 · update · 2026-12-15 01:38
Resolves: FWWC3 = held
Observed: The full synthetic journey passed through one real child and the parent's one-shot boundaries. Each invocation activated a distinct claim under the original reservation. The child's raw temporary registry had no requests at each response. The parent rechecked the ledger and command stamps and exported. With the first executed response lost or the child stopped before the next command, the first action was the last input, the ledger closed and no export was written.
Inferred: The private process boundary can preserve the per-command CLI lifecycle under these simulated conditions. This still exercises no physical driver or host recording.
Next: Run the pre-registered, bounded missing-session comparison on a frozen revision. Keep the speed result separate from the synthetic functional evidence.
Refs: 66e01f5a, tests/test_film_warm_commands.py test_host_and_real_worker_share_only_registered_evidence, tests/_film_warm_peer.py

## FWWCU3 · update · 2026-12-15 01:41
Resolves: FWWC2 = held
Observed: All scheduled refusal batches completed on 85b9d212. The independently recomputed paired metric met the registered threshold, the responses were equal in each pair, and all children and claims retired.
Inferred: Repeated import and startup costs are avoidable on this dev path. It provides no measurement of time saved in a live ledger gap. The original gaps include checks the worker continues to run.
Next: Keep the option off by default. FWWC4 checks a separate release-time evidence boundary.
Refs: docs/experiments/film-warm-commands-dev-v1.md Result, temporary jevdual/results/film-warm-commands-dev-v1-85b9d212/summary.json

## FWWC4 · prediction · 2026-12-15 01:41
Hypothesis: Stamp verification at worker shutdown alone leaves a gap before export while independent resource cleanup and the return notice run. A replacement during that gap can be detected offline but still accompany a host success.
Test: Substitute a timestamp file or change a recorded preflight at the simulated return notice, after the worker exits. Check the ordinary exporter and the independent stamp reader. Exercise intact synthetic operator and helper paths, failed starting marks before and during capture, and unopened or refused attempts.
Predicts: The initial host can export a changed stamp or contradictory preflight. Rechecking the original digest and joins at export will refuse the changed inputs, leaving the original ledger and capture untouched. The unaffected routes should pass without extra CLI commands or changes to any hold.
Against: The original host already refuses the replacement, the new host accepts it, an honest take is blocked, or another recorded action or read is required.
Refs: f5f09539, evals/film_take/warm_commands.py, evals/film_take/__main__.py _run

## FWWCU4 · update · 2026-12-15 01:42
Observed: On 8fab3b3e the independent reader rejected all four late changes, but the host reported a completed export in every case. A first simulated operator control also stopped before opening capture. Its saved mark disagreed with the fixed pointer peer and the ordinary preflight reported pointer_moved_idle. Keeping that discrepancy as a separate negative control and using a consistent mark on the other routes allowed the unchanged operator and both mark checks to run.
Inferred: The stamp reader already has the evidence for a late refusal. The host needs to compare the expected stamp bytes and original preflight data again after handback, immediately before calling the exporter. No change to preflight or the starting mark is indicated.
Next: Apply the release-time check and rerun these cases before resolving FWWC4.
Refs: tests/test_film_warm_commands.py test_late_evidence_change_before_export_blocks_host_success, test_existing_mark_checks_and_operator_files_are_preserved

## FWWCU5 · update · 2026-12-15 01:45
Resolves: FWWC4 = held
Observed: The host now rejects a plausible interval change, an absent or linked stamp file, a contradictory preflight and a byte-only preflight rewrite during the return notice. Each completed ledger and capture remained available without a new action or export. The intact helper and simulated operator routes passed. The starting-mark mismatch was still refused at preflight and later simulated displacement was refused at either original mark check.
Inferred: A digest computed from each response and the intended stamp bytes before handback can be checked against disk and the original ledger at the existing export boundary.
Next: Hand off the opt-in path with the checks and limits documented.
Refs: ae0d899e, tests/test_film_warm_commands.py test_late_evidence_change_before_export_blocks_host_success, test_existing_mark_checks_and_operator_files_are_preserved

## FWWCS1 · summary · 2026-12-15 01:45
Established: The ordinary one-shot path is still the default. One optional private child handles the three registered short commands, retaining no browser controller or active claim. Complete synthetic journeys passed across real pipes. The startup-only dev comparison met its pre-registered rule on 85b9d212. The focused take, host, journey, operator, series, worker and notebook checks passed together after the release-time correction.
Uncertain: No live desktop, browser, device, recorder, account, network, private attempt or heldout was used. Real timing, input, recording quality and native library behavior remain unmeasured. The command stamps are consistency evidence against the retained report and ledger, with no independent signature. They do not classify silence in an existing recording.
Decision: Keep warm commands opt-in for named-profile single takes. Preserve every existing hold, observer, guard and independent offline boundary. Fail on missing or inconsistent replies and retain the original evidence on failure. Any live comparison needs a separately authorized and registered run.
Refs: 3921b7c3, f5f09539, 66e01f5a, 85b9d212, ae0d899e, docs/film-warm-commands.md, docs/experiments/film-warm-commands-dev-v1.md, tests/test_film_command_pipe.py, tests/test_film_warm_commands.py
