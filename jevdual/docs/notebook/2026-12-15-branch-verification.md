# Portable workflow integration checks

## FWV1 · prediction · 2026-12-15 10:20
Question: Does the worker stop test request a stop before the fixture has produced evidence?
Hypothesis: Its fixed 500 ms delay can expire before a busy recorder has opened the output file. The test for stopping a running recorder must synchronize with that file and the wait stage rather than a sleep.
Test: Delay the fixture recorder startup beyond 500 ms, confirm the original failure, then require a flushed frame and the started wait stage under a bounded deadline. Repeat under normal and delayed startup. Do not change production recorder rules.
Predicts: Before synchronization a delayed fixture produces no recording, while after synchronization both variants seal a recording, acknowledge the stop and never launch the subsequent step.
Against: A delayed fixture passes the original test reliably, a missing frame after synchronization or a subsequent step running.
Refs: a4ae20dd, tests/test_workers.py, python/jevdual/workers/guest.py

## FWV2 · prediction · 2026-12-15 10:20
Hypothesis: The integrated profile, flow, mobile and focus changes preserve unfilmed contracts, recorded take compatibility and the established CLI refusals with a freshly installed pinned driver.
Test: Sync the project with the new pin after integration. Run the offline suite, disposable browser suite and seam checks, preserving all failures. Check the shared recording contract and the four archived imports in the reconciled consumer.
Predicts: No additional regressions on the installed host, consistent pins and identical recorded contract bytes and derived movie evidence.
Against: A functional regression, new typed action sent to another recipient, mismatched archive or incompatible records.
Refs: 261c0027, 030d52ea, tests/contract, tests/test_session_scenarios.py, results/film-journey-pacing-v1-20261215

## FWVU1 · update · 2026-12-15 10:21
Resolves: FWV1 = held
Observed: A delayed fixture gave output_bytes=None on the old stop schedule while the fast control passed. Both cases passed with a bounded wait for a flushed frame and the started step. The wider run found a second startup race in the exit-code test, which observed SIGINT rather than its fixture's declared exit code 255.
Inferred: The stop test was using elapsed time as a substitute for observed progress. The independent exit-code fixture also relies on the recorder installing its handler quickly.
Next: Synchronize the exit-code cases with actual output before ending the recorded step.
Refs: 3c7702d4, tests/test_workers.py

## FWV3 · prediction · 2026-12-15 10:21
Hypothesis: The exit-code test can send SIGINT before its fixture installs its signal handler. A real bounded fixture step that observes an initial frame should keep the test focused on interpreting exit status.
Test: Force recorder startup past the old 350 ms stop time. Run both configured exit-code cases before and after the change, then the worker and custody suites.
Predicts: Before the change at least one case reports the raw signal. Afterward both report exit 255, only the manifest allowing 255 succeeds, and partial-output and bundle tests remain strict.
Against: The delayed case never fails, an unauthorized status succeeds, a missing artifact is accepted or any duplicate action occurs.
Refs: 3c7702d4, tests/test_workers.py
