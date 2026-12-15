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
