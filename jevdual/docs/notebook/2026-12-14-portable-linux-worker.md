# Real move-only command in a local stand-in worker

## FWLG1 · prediction · 2026-12-14 23:28
Hypothesis: A real glide command can acquire the worker's desktop and Mousepad resources only when authorized to inherit custody. The handoff will end at stage completion.
Test: On a private X server and a new scratch window run the same move without and with an inherited grant through two local stand-in jobs. Verify the sealed bundles, actual X11 cursor, move-only trace, journal order and empty registry after each.
Predicts: The ungranted stage refuses desktop_busy and never moves. The granted stage completes one approach with no button action, the pointer reaches the requested coordinate and the worker returns custody with nothing left held.
Against: Missing CLI or desktop prerequisites, a busy or unverified granted result, any ungranted movement or post, stale custody, wrong owner, modified scratch contents or incomplete evidence.
Refs: docs/recording-workers.md, tests/test_worker_custody_handoff.py, docs/experiments/portable-linux-worker-v1.md

## FWLG2 · prediction · 2026-12-14 23:29
Hypothesis: The class hint reader called by glide in linux_guards still converts allocated XClassHint addresses through c_char_p before XFree. This resembles the already observed linux_x11 invalid-free crash.
Test: Run the negative worker job first in its own child with the original unmodified source and Python fatal diagnostics enabled. Project only native abort flags and fixed source sites if the command dies. Stop the pair if the expected clean refusal is missing.
Predicts: The unmodified stage may abort at the class read before reaching coordination. The pointer and document remain unchanged without any trace.
Against: A normal desktop_busy refusal or a different failure location. A corrected source must be measured separately.
Refs: a133aaad, python/jevdual/linux_guards.py, e7b64ab6

## FWLGU1 · update · 2026-12-14 23:31
Resolves: FWLG2 = inconclusive
Observed: The simulated app_at scenario reproduced incorrect ownership in the original version. The allocation-safe class reader is already integrated. No attempt was made to repeat the suspected native abort in an earlier guest.
Inferred: The clean negative control must be tested on corrected code. The offline address check is independent of the native worker.
Next: Run the full FWLG1 pair in the isolated stand-in with a named corrected archive. Include isolated fault tests for the trace validator.
Refs: 53f8d66d, tests/test_session_scenarios.py

## FWLGU2 · update · 2026-12-14 23:32
Resolves: FWLG1 = failed
Observed: The first named pair failed in the initial independent observer before any job or pointer input. The worker used a footwork-worker private home while the reused child observer expressly requires a footwork-x11 prefix. The accessibility registry and owned client were present.
Inferred: The observer's isolation precondition is independent of the worker and can be satisfied without loosening it.
Next: Align the stand-in's private directory with the existing observer scope, then check the custody pair on a new archive.
Refs: fe8ff107, scripts/linux/portable_desktop.py, scripts/linux/portable_worker.sh

## FWLG3 · prediction · 2026-12-14 23:32
Hypothesis: A fresh child under the established X11 scratch prefix will read the same target and allow both stages of the original registered pair to be tested.
Test: Reuse the same disconnected, ordinary-user container and X11 launcher with a new private subdirectory name. Run one negative and one explicitly granted job and inspect only the fixed-field receipt. Fault-test the custody and trace checks.
Predicts: Both jobs have independent document readback, an ungranted desktop_busy refusal and an inherited single verified move with no button events, residual claims or scratch changes.
Against: An unavailable observer, a missing refusal, a partial run or an incorrect endpoint. Preserve each result separately.
Refs: docs/experiments/portable-linux-worker-v1.md, scripts/linux/portable_worker.py

## FWLGU3 · update · 2026-12-14 23:37
Resolves: FWLG3 = held
Observed: The private X11 observer could read the scratch document. The ordinary stage refused before moving, the lent stage reached the waypoint with only XTest moves, and the monitor verified both bundles, the original document, custody chronology and an empty registry. The offline tests reject altered custody, endpoint, trace and button evidence.
Inferred: The worker's process-bound grant is sufficient for this specific CLI command and correctly excludes an ordinary stage in this local environment.
Next: Keep machine isolation, recording and independent guest exports unqualified.
Refs: f964cbe8, results/portable-linux-worker-v1-20261214/, tests/test_portable_linux_worker.py

## FWLGS1 · summary · 2026-12-14 23:37
Established: One real grant and return passed with a private Mousepad client in a network-disconnected Linux ARM64 stand-in. The original harness failure is retained alongside the corrected archive result.
Uncertain: A shared host kernel says nothing about independent guest boots, real VM mounts, recorder shutdown or compositor support. The original class reader was exercised only in a simulation.
Decision: Publish the scoped handoff evidence while retaining the stand-in classification and requiring opt-in for custody inheritance.
Refs: docs/experiments/portable-linux-worker-v1.md, docs/recording-workers.md, results/portable-linux-worker-v1-20261214/
