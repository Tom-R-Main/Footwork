# Mobile driver recovery disclosures

## FWMR1 · prediction · 2026-12-15 00:03
Hypothesis: The Android driver can disclose app recovery on a successful command or its following read. The current adapter ignores that warning and can confirm an effect on a replacement app instance. A read carrying the same warning can leave a generation usable for another action.
Test: Inject pinned agent-device 0.22.0 readiness warnings into scripted JSON success and error envelopes, including composed warnings and nested error details. Run the actual mobile command parser, journal, transport decoder and observer with only simulated subprocesses. Exercise start, look, fresh preflight reads, action reply and delayed readback. Compare an otherwise exact visible change, a clean negative admission and conflicting evidence. No live drivers, network or devices.
Predicts: At least one disclosed recovery initially escapes a guard. A disclosure before the requested mutation must refuse the operation and retire the affected live grant. A disclosure after possible input must leave an unknown, review-required operation, without another input or readback poll. A failed start grants no session.
Against: Existing checks already fence all cases, stale custody remains usable afterward, any command replays, or ordinary explicit no-send outcomes become uncertain without contradictory evidence.
Refs: 594c2a53, python/jevdual/mobile/driver.py, python/jevdual/mobile/__init__.py, python/jevdual/mobile/journal.py, agent-device 2978c592c987 packages/daemon/src/execution/android-system-dialog.ts, contracts/fixtures/dispatch-disclosure.json

## FWMR2 · prediction · 2026-12-15 00:03
Hypothesis: Exact recovery disclosures can be classified from bounded driver metadata without consulting accessibility field content or persisting warning messages.
Test: Add private sentinels to nested and composed warnings, unrelated warnings, ordinary labels and error messages. Check CLI, database bytes, status and offline export. Retain the existing dispatch and failed-session tests as controls.
Predicts: Only an authoritative recovery disclosure blocks the route. Unrelated warnings and an identical phrase in a user-controlled label do not change an ordinary operation. The resulting diagnostic uses a fixed code. Warning text never appears in the source journal, output or interchange.
Against: A missing or opaque disclosure is reported as a known recovery, a false positive blocks ordinary input, or any untrusted warning crosses the operator boundary.
Refs: tests/test_mobile.py, tests/test_mobile_export.py, docs/mobile-reference-patterns.md

## FWMRU1 · update · 2026-12-15 00:04
Observed: Before changing production code, the simulated recovery disclosures were ignored on successful start and read responses. A visible effect could confirm despite a recovery warning. A composed warning on a later unchanged read reached the deadline instead of stopping the observer. On the error route a negative dispatch assertion could still win despite a contradictory recovery disclosure. The two unrelated-warning controls passed.
Inferred: The first common decision point is the response boundary, before trusting the envelope's delivery assertion or using new screen state. A later digest comparison alone cannot detect an identical replacement tree.
Next: Recognize the pinned diagnostics in driver-owned fields, terminate the grant for a pre-input read, preserve unknown after possible input and rerun the offline controls.
Refs: 3a873de1, tests/test_mobile.py test_recovery_creates_no_initial_grant, test_recovery_on_observation_retires_the_grant, test_recovery_after_possible_delivery_is_not_confirmation, test_ordinary_metadata_and_labels_are_not_recovery

## FWMRU2 · update · 2026-12-15 00:07
Resolves: FWMR1 = held
Observed: With the pinned diagnostic check, simulated start reads returned no grant. Existing look, session-list, app-state, snapshot and keyboard reads that disclosed recovery cancelled the stale grant before any requested input. Recovery warnings after the requested command or during a later read left exactly one driver input and an unknown receipt. An immediately matching screen, a mixed success/error envelope and a conflicting no-send claim did not override recovery. Clean pre-dispatch refusals retained their no-send classification.
Inferred: Detecting the specific response evidence before interpreting a mutation lets the existing cancellation and unresolved-operation rules enforce the appropriate boundary. A refusal before the requested mutation is silent about any internal app recovery already performed by the driver.
Next: Retain these controls when changing the driver version.
Refs: 3a873de1, 2b62002c, tests/test_mobile.py test_recovery_after_possible_delivery_is_not_confirmation, test_recovery_on_observation_retires_the_grant

## FWMRU3 · update · 2026-12-15 00:07
Resolves: FWMR2 = held
Observed: The control warning and the same recovery phrase inside a simulated UI label or ordinary success message did not change the dispatch. Private warning text was absent from the captured command output, authority database and exported timeline. The offline mobile tests, mobile scenarios, CLI and notebook checks passed.
Inferred: The two documented warning fields and the relevant error shapes are sufficient for these driver disclosures. There is no need to inspect element content or retain driver text.
Next: Keep the diagnostic recognizer narrow and use a new fixture if the pinned producer changes its vocabulary.
Refs: 2b62002c, tests/test_mobile.py test_ordinary_metadata_and_labels_are_not_recovery, test_recovery_after_possible_delivery_is_not_confirmation

## FWMRS1 · summary · 2026-12-15 00:07
Established: An agent-device recovery disclosure now fences an otherwise matching application read. The protocol still accepts a normal negative admission and distinguishes a withheld requested command from possible delivery. Reference paths, the pinned driver comparison and the scope of prior scratch results are recorded in the mobile reference guide.
Uncertain: No real device, driver, network or reference program was run. Warning-only detection depends on the upstream producer preserving its disclosure. The adapter cannot turn off autonomous Android readiness recovery or prove that an undisclosed relaunch did not happen. The recorded mobile development evidence predates this correction and contains no film qualification.
Decision: Keep this correction in the offline-tested mobile path. A future live qualification needs an independently approved isolated device and a producer contract that covers any recovery side effects.
Refs: 594c2a53, 3a873de1, 2b62002c, docs/mobile-reference-patterns.md, docs/mobile.md, results/mobile-scratch-20261214/
