# Reducing idle time between filmed actions

## JP1 · prediction · 2026-12-15 09:46
Question: Which checks still dominate gaps on the final efficient route?
Hypothesis: The full switched app and viewport checks account for more than half of the gaps, with unnecessary full checks adjacent to mandatory in-command checks.
Test: Prepare a fresh bounded Linux guest with the original recorder and CUA pins. Check the accepted archive timings and use a separate rehearsal of the same desktop path as needed to validate the setup. Split host, preflight and boundary costs. Keep any failure.
Predicts: The recorded foreground checks consume more than half the pooled inter-action time. Both prior journeys reconcile to their measured spans. The same disposable runtime can exercise the unchanged nine-step workflow.
Against: A missing or different input prevents comparison, the prior timings do not reconcile, or another cost dominates.
Refs: b1618d5b, results/film-journey-frame-dwell-v1-20261215, results/film-guard-timing-v1-20261215

## JP2 · prediction · 2026-12-15 09:46
Hypothesis: Serial work on the critical path can be reduced with fresh bounded reads and one full recorder check per required boundary. Input authority, observation freshness, monitoring and application verification can remain unchanged.
Test: In offline scenarios inspect every command boundary, including interruptions and evidence failure, and exercise the six negative file edits on complete take pairs. Run the registered comparison on isolated guest displays.
Predicts: The candidate reduces actual time between verified actions under the preregistered rule. Missing ownership, recorder, target, observation or exact readback still stops the workflow. No effect is replayed and no hold or travel time is shortened.
Against: A failed first attempt, a missed guard, a changed reading hold, hidden work in action timestamps, an unassessed guardrail or a missed time target.
Refs: docs/experiments/film-journey-pacing-v1.md, scripts/linux/portable_capture.py, evals/film_take/journey.py

## JPU1 · update · 2026-12-15 09:54
Resolves: JP1 = held
Observed: The archived pair reconciled to 24.99 seconds of foreground checks in 39.69 seconds between actions. The first disposable probe lacked a recorder library. Installing the three missing PipeWire packages from a separate throwaway guest, without reconnecting the runner, restored capture. A fresh diagnostic at e6225957 verified nine actions and an eight-member reopened project. It also showed a long recorder queue after field focus and missed G2 and G3. It is excluded from the registered comparison by design.
Inferred: Both the cost of each real scene read and the number of back-to-back reads matter. Queuing behind the independent reader can magnify a slow read. This host is also subject to scheduling stalls. Browser observations already avoid PNG work.
Next: Exercise the command-only foreground schedule with the efficient profile at 30 fps and bounded batches on a fresh bus. Preserve the earlier schedules as controls. Retain the failed setup probe and diagnostic in the results.
Refs: b1618d5b, e6225957, results/film-journey-frame-dwell-v1-20261215, tests/test_linux_atspi_pipeline.py

## JP3 · prediction · 2026-12-15 09:55
Hypothesis: The Jeepney surface test on the Linux runtime fails because its synthetic interface has no dot. A legal interface name suffices for the real encoder and leaves production admission unchanged.
Test: Repeat the isolated pipeline suite with Jeepney 0.9.0 after correcting only the fixture. Check the real transport on the recorded development journey separately.
Predicts: The surface test and the other 74 tests pass on this installed binding.
Against: A binding method or message format still fails on the unchanged transport.
Refs: 6d11aa1b, tests/test_linux_atspi_pipeline.py, python/jevdual/linux_atspi_pipeline.py

## JPU2 · update · 2026-12-15 09:55
Resolves: JP3 = held
Observed: On the disconnected Linux guest, the original interface name failed in the Jeepney constructor. With the corrected interface, all 75 pipeline tests passed under Jeepney 0.9.0, including the message round trip. An intermediate unprivileged collection attempt could not read the copied test module. The test-only copy was made readable before execution.
Inferred: The missing coverage was a fixture issue. The offline test does not establish live bus performance.
Next: Exercise the opt-in path on real isolated Chromium.
Refs: tests/test_linux_atspi_pipeline.py, fdc4e302

## JPU3 · update · 2026-12-15 10:11
Resolves: JP2 = held
Observed: The measured gap ratio was 0.4222 with shorter full takes on both layouts. All four first attempts passed the applicable gates. Seven moving approaches aligned per take with two stationary steps. Each project reopened and refused all three edited members. Each reconciliation rejected all six further edits. The reconciled consumer based on DemoGeek 288c688d produced the same aggregate checks as the initial verifier build.
Inferred: The combination reduces critical-path work in the measured guest. Separate savings from batching, helper reuse and command scheduling were not isolated. The data do not decide human preference or new-application support.
Next: Publish the narrow opt-in and retain the original routes for comparison.
Refs: b1618d5b, b67dd8dd, a4ae20dd, results/film-journey-pacing-v1-20261215, tests/test_portable_linux_warm.py, tests/test_portable_linux_proof.py

## JPS1 · summary · 2026-12-15 10:12
Established: The two new isolated X11 modes reduce measured idle time between real operations while preserving the observed application results, the measured motion and the separate proof status. Reconciliation checks the old and new schedules independently.
Uncertain: The timings come from two fixtures on one display. The individual optimization effects, other platforms, external adjudication, stationary cursor grading and human preference are open.
Decision: Recommend the flow variants for these fixtures. Keep the original modes available for comparison and the ordinary X11 route opt-in.
Refs: docs/linux-warm-capture.md, docs/experiments/film-journey-pacing-v1.md, results/film-journey-pacing-v1-20261215

## JP4 · prediction · 2026-12-15 10:13
Hypothesis: The new timing claims can be inspected locally without editing the recordings, revealing identifiers or opening public hosting. All four ledgers should map to the same nine control points for side-by-side playback.
Test: Check private movie hashes, audio samples, frame counts and first-on-or-after host-frame joins against the exact take and both import outputs. Open an offline comparison in isolated headless Chromium with all remote requests blocked. Exercise synchronized elapsed-time playback, individual action jumps, both layouts, replay, seeking, narrow layout and normal-speed defaults.
Predicts: All four original movies match their receipts and play. All 36 markers agree with their own ledger, and each pair can be aligned at any of the nine actions without changing playback speed. There is no request for an external resource.
Against: A changed media digest, a missing or unmet anchor, a misleading offset, a non-silent track, an external request or an unreachable control.
Refs: results/film-journey-pacing-v1-20261215, 030d52ea, docs/demogeek-handoff.md

## JPU4 · update · 2026-12-15 10:16
Resolves: JP4 = failed
Observed: All four hash, frame, silence and action joins passed. Scrubbing to the end in the first browser test stopped short of the end of the container because the silent audio track extends slightly past the last video frame. The local player now uses the media duration for seeking and frame timestamps for action alignment. The unchanged test subsequently passed all jumps, replay and nine viewport widths on both layouts.
Inferred: Media duration and the timestamp of the last decoded frame serve different purposes. Seeking must allow the silent tail.
Next: Verify that normal uninterrupted playback of both pairs advances to the end and that the longer clip continues by itself. Check the private output against the original hash again.
Refs: e3243942, results/film-journey-pacing-v1-20261215

## JP5 · prediction · 2026-12-15 10:16
Hypothesis: Using actual media duration for the end control will let both comparisons finish naturally without stopping when the shorter recording ends.
Test: Run an offline, normal-speed replay of each full pair. Observe the transition after the second clip ends and before the first ends. Confirm both can then restart and the original hashes are unchanged.
Predicts: The shorter clip finishes alone and each longer clip continues to its end. A new play starts both from the opening. Neither clip is modified.
Against: A freeze, speed change, overwritten file, missed restart or early stop.
Refs: e3243942, results/film-journey-pacing-v1-20261215

## JPU5 · update · 2026-12-15 10:20
Resolves: JP5 = held
Observed: Both private comparison pairs played through at the original rate. The longer clip continued after its partner finished and Play restarted both from the opening. The four recording digests still match the sealed inputs.
Inferred: Using each actual media duration also handles the silent audio tail in uninterrupted playback.
Next: Keep the player private and publish only the redacted timing aggregates.
Refs: 9f11cede, results/film-journey-pacing-v1-20261215

## JPS2 · summary · 2026-12-15 10:20
Established: Original-speed comparison, jump controls and full replay passed on both layouts. The registered four runs show shorter preparation gaps under isolated X11 with the same 37 commands.
Uncertain: Perceived naturalness, desktop performance beyond this setup and cinema quality of stationary gestures remain untested.
Decision: Retain flow as an opt-in route on this rehearsal. Keep serial defaults elsewhere and retain every refusal and quality threshold.
Refs: 030d52ea, 9f11cede, results/film-journey-pacing-v1-20261215, docs/experiments/film-journey-pacing-v1.md
