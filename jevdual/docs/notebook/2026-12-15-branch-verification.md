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

## FWVU3 · update · 2026-12-15 10:23
Resolves: FWV3 = held
Observed: Both tests failed with a 600 ms delay, including a raw SIGINT exit on the refusal case. With a first-frame fixture step the worker cases passed, including both manifest policies. The wider run exposed a separate custody timing assumption. The stand-in logged grant expired before the first claim in the expiry-while-held test.
Inferred: Recorded steps now exercise stop status after an actual frame. On a busy machine interpreter startup can consume the entire short grant before that test reaches its intended state.
Next: Start the expiry timer after fixture imports to exercise the intended transition.
Refs: 9d6219fc, tests/test_workers.py, tests/test_worker_custody_handoff.py

## FWV4 · prediction · 2026-12-15 10:23
Hypothesis: The one-second grant is racing with process startup. A readiness handshake before issuing that test grant can keep the original one-second interval while reliably exercising expiry during a claim.
Test: Add a bounded test-only startup delay longer than the grant and reproduce the premature expiry. Issue and bind the real grant after child import readiness. Exercise the held and pre-claim expiry cases, revocation, sibling scope and orphan cleanup.
Predicts: With a delayed start the original loses its grant before the claim. Once synchronized the same production grant fences a live stage, an expired grant still refuses before acquiring, and the remaining custody tests pass.
Against: No premature expiry before the fix, admission with an expired grant, a missing fence or retained custody after cleanup.
Refs: tests/test_worker_custody_handoff.py, python/jevdual/coordination.py

## FWVU4 · update · 2026-12-15 10:26
Resolves: FWV4 = held
Observed: With a 1.1 s startup the original child logged grant expired before acquisition. After the import handshake all 42 recorder and custody cases passed. The expiry and revocation case passed again after sharing the stage launcher.
Inferred: The expiry test now observes a real held grant ending after one second, independently of interpreter startup.
Next: Rerun the installed suite with the updated CUA patch.
Refs: 642cb6ea, tests/test_worker_custody_handoff.py, tests/test_workers.py

## FWV5 · prediction · 2026-12-15 10:32
Question: Can an operator export a closed take after yielding the desktop, including a guarded reveal?
Hypothesis: An offline export unnecessarily claims the desktop, voluntary park rows have no consumer projection, and runtimes lacking no-follow chmod can fail before writing. Earlier isolated Linux recordings did export, so an unconditional Linux failure is unlikely.
Test: Exercise real CLI scenarios on simulated window and recorder data, including a revoked reservation, moved and suppressed reveals and an ordinary take with no-follow chmod unavailable. Exercise mismatched action IDs, failures partway through output and swapped directory entries. Compare the guest runtime's chmod behavior separately.
Predicts: The unmodified code refuses at least a released reservation and an unrecognized park kind. A session-locked offline export and an action-bound park projection produce the same four private files. Descriptor-relative writes leave no output on ordinary failure and cannot be redirected into a replacement directory.
Against: An existing export already works for both cases, an unbound action is accepted, a live action escapes coordination, a marker authorizes unrelated input, or a symlink redirects output.
Refs: 5f396d5a, tests/test_take_export.py, tests/test_session_scenarios.py, python/jevdual/take_export.py

## FWV6 · prediction · 2026-12-15 10:32
Hypothesis: An in-flight job for a guest missing from the selected pool causes a lookup exception, including during unrelated collection, because multiple pools share the default ledger.
Test: Place sending and sent rows from one guest in the same ledger as a second active pool. Reconcile and collect the selected pool and request a stop for the excluded guest. Test mixed and disjoint rows without real guest machines.
Predicts: The old dispatcher raises StopIteration or RuntimeError. The corrected dispatcher leaves unselected rows untouched, completes selected jobs, and refuses cross-pool stop with a typed code and no side effects.
Against: No prior lookup error, changing another pool's ledger entries or files, an unexpected send, or silently treating an unselected guest as eligible.
Refs: tests/test_workers.py, python/jevdual/workers/host.py

## FWVU6 · update · 2026-12-15 10:35
Resolves: FWV6 = held
Observed: The shared-ledger case raised RuntimeError from a missing guest iterator on the old dispatcher. Pool-scoped reconciliation, collection, busy and completion checks, and the cross-pool stop refusal passed all four selected dispatcher and pool tests.
Inferred: A guest outside the selected set needs no action and must not extend the wait for this pool. The ledger still protects job IDs globally.
Next: Keep pool identity explicit in the docs and rerun the integrated worker suites.
Refs: fe095cdc, tests/test_workers.py, python/jevdual/workers/host.py

## FWVU5 · update · 2026-12-15 10:36
Resolves: FWV5 = held
Observed: The five scenarios reproduced a revoked reservation refusal, two rejected reveal records, missing chmod support on a simulated runtime and an unlinked proposal. The actual isolated Ubuntu runtime supported chmod. After the changes all five scenarios passed, as did the swap, zero-write and action-link controls within 147 focused checks. Live actions still refused after revocation.
Inferred: A closed take needs session ownership but no desktop claim. Descriptor-relative creation avoids relying on one runtime's chmod support and prevents files following a replaced directory. Both forms of reveal are park actions. Only a separately marked suggestion without action, delivery or effect data can be omitted.
Next: Retain the existing authority journal path and rerun with the integrated pin.
Refs: fe095cdc, tests/test_session_scenarios.py, tests/test_take_export.py, python/jevdual/session.py, python/jevdual/take_export.py

## FWV7 · prediction · 2026-12-15 10:37
Hypothesis: The final-step CLI scenario ends the recording after a fixed 280 ms. A busy host can stop the fixture before the first frame, so its nominal success branch fails for the same reason as FWV1.
Test: Add delayed startup on the successful case and reproduce the failure. Run a real first-frame fixture step for recorded variants and retest every outcome, including an incomplete final wait.
Predicts: A 600 ms delay changes the original success to failure. After synchronization only a successful stop with complete evidence counts as completed. All five error cases still fail with the original reasons.
Against: The slow recorder succeeds before synchronization, a missing frame is accepted, or a documented refusal changes.
Refs: bd67989e, tests/test_session_scenarios.py, tests/test_workers.py

## FWVU7 · update · 2026-12-15 10:38
Resolves: FWV7 = held
Observed: The delayed recorder changed the previously successful path to failure. When the recorded cases waited for the first actual fixture frame, all six CLI outcomes matched their original expectations. Earlier production and test deadlines are intact.
Inferred: First-frame detection also separates the intended exit behavior from setup time in the CLI suite. These are controlled fixture checks.
Next: Exercise the whole installed suite.
Refs: 14c0ced2, tests/test_session_scenarios.py, tests/test_workers.py

## FWVU2 · update · 2026-12-15 10:57
Resolves: FWV2 = held
Observed: On 8d14cf9c the installed offline suite passed 8752 with 351 skips and the browser suite passed 225 with 6 skips. The merged worker and notebook checks passed 70. The clean offline wheel check succeeded at 82824ff6. DemoGeek read the same shared fixture bytes and replayed the four archived recordings with matching audit results.
Inferred: Compatibility held in the tested configurations. Review identified additional fault paths outside this coverage. The signed foreground case predates the new driver build.
Next: Exercise the release, legacy selection and export findings separately.
Refs: 8d14cf9c, 82824ff6, tests/contract/recorded-take-v1.json, results/film-journey-pacing-v1-20261215

## FWV8 · prediction · 2026-12-15 10:57
Hypothesis: Foreground click recovery loses the stuck-button warning or permits restoration on failed release, and the receipt checker omits pointer evidence.
Test: Inject a failed up, stuck and unreadable post-release button state in the CLI simulation with another app originally frontmost. Alter the proof after a successful click. Check recovery, activation, and the receipt decision.
Predicts: Current handling loses recovery information or custody and the edited proof can confirm. After correction only an observed release permits normal handback, uncertain release preserves the claim and recovery instructions, and incomplete evidence cannot confirm.
Against: Any handback with uncertain release, automatic replay, or confirmation without verified pointer placement after correction.
Refs: 5f396d5a, tests/test_session_scenarios.py, python/jevdual/native.py, python/jevdual/session.py

## FWV9 · prediction · 2026-12-15 10:57
Hypothesis: An earlier qualified foreground driver is still allowed to select text without the exact-focus fix.
Test: Simulate a pre-focus2 build on a nonempty web editor with the outer composer focused. Check for a key or text dispatch. Repeat the normal path with the installed pin.
Predicts: The earlier build can attempt Select All now. Requiring focus2 for replacement prevents any selection or typing there and preserves current driver behavior.
Against: Any selection attempted with the unqualified build or current-build regression.
Refs: 261c0027, 629eb3cb, tests/test_session_scenarios.py

## FWV10 · prediction · 2026-12-15 10:57
Hypothesis: A read-only proposal just before explicit take start is unmarked, and races removing the destination can escape export as operating system errors.
Test: Drive a proposal before a take, then export. Remove the destination between creation and open in a controlled test. Check altered rows and normal exports.
Predicts: The unmarked proposal blocks export and a removed destination leaks an exception now. Marking only read-only proposals and translating output errors will allow the legitimate export and refuse changed destinations cleanly.
Against: A dispatched, unknown or mislabeled action omitted, any redirected write, or a successful export to a changed destination.
Refs: bd67989e, tests/test_take_export.py, tests/test_session_scenarios.py

## FWVU8 · update · 2026-12-15 11:07
Resolves: FWV8 = held
Observed: Four release faults activated the prior app. Both incomplete placement proofs confirmed. The normal control also activates the intended app first, which the initial test expectation missed. A trailing click argument was silently accepted. After correction a clear release alone reaches handback, each release fault leaves the recovery token and an orphaned claim, altered proofs do not confirm, and trailing text is refused.
Inferred: Checking the release even after a failed down post and rethrowing the stuck-button signal through both handlers preserves custody. These faults were simulated.
Next: Keep the signed focus evidence scoped to normal delivery at its tested revision.
Refs: 60a3150e, tests/test_session_scenarios.py, python/jevdual/native.py

## FWVU9 · update · 2026-12-15 11:07
Resolves: FWV9 = held
Observed: The old pin dispatched a selection and replacement in the simulated editor. The new check initially withheld both but the plain CLI still returned its legacy zero exit. A typed nonzero refusal now accompanies zero dispatch. Focused current-pin and legacy checks passed together.
Inferred: Whole-field replacement that needs Command-A requires the exact-focus driver. Older supported foreground builds may still address an empty field.
Next: Keep the exact-focus pin on the installed path.
Refs: 60a3150e, tests/test_session_scenarios.py, docs/unified-cli.md

## FWVU10 · update · 2026-12-15 11:07
Resolves: FWV10 = held
Observed: The explicit-boundary scenario refused a proposal with no action id. Directory removal and link substitution between mkdir and open escaped as filesystem exceptions. With the changes all three cases matched expectations. The 54 focused checks on the final edits passed.
Inferred: Proposal classification belongs to the operation itself. Directory identity errors can be refused without following the replacement.
Next: Preserve the private-output and action-link controls in compatibility runs.
Refs: 50730543, 60a3150e, tests/test_session_scenarios.py, tests/test_take_export.py

## FWVS1 · summary · 2026-12-15 11:07
Established: The installed checks covered the two original X11 layouts, the previous private recorded-take replay, worker cancellation, export after yield and the simulated web recipient corrections. Desktop input and recording tests remain opt-in.
Uncertain: Timing on other hosts, live failure recovery, the new driver in a real nested frame, physical phones and human viewing judgments were not established by these checks.
Decision: Publish the opt-in changes with the qualification matrix. Keep follow-up review and integration checks distinct from the original measured recordings.
Refs: 8d14cf9c, 83fc8395, 50730543, 60a3150e, docs/portable-workflows.md, results/film-journey-pacing-v1-20261215
