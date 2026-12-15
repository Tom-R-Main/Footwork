# Mobile helper evidence, geometry and exported intent

## FWME1 · prediction · 2026-12-14 23:12
Hypothesis: The current mobile guard reads the top-level app, size and helper version but can overlook an explicitly foreign foreground window, unreliable helper tree, a nonzero viewport origin or a same-size orientation or scale change.
Test: Exercise the real mobile command path with isolated scripted agent-device snapshots. Keep the granted control and app stable while varying one helper or geometry fact before dispatch and on readback. Compare old replies without optional fields and verify no raw descriptions or helper identifiers escape.
Predicts: At least one contradictory helper or transform reaches a send or confirmation before the patch. Afterwards conflicting evidence withholds input before dispatch and leaves the single attempted delivery unknown afterwards. Ordinary zero-origin, unscaled requests remain compatible.
Against: All of these conflicts already stop, or preserving a compatible request requires admitting a conflicting window.
Refs: python/jevdual/mobile/gestures.py, python/jevdual/mobile/__init__.py, agent-device packages/platform-android/src/snapshot.ts and packages/kernel/src/snapshot-types.ts, Glidex Sources/GlidexCore/SimulatorAutomationTarget.swift

## FWME2 · prediction · 2026-12-14 23:12
Hypothesis: A confirmed row carrying contradictory readback geometry, helper version or dispatch evidence can still produce a timed cue because cue admission checks only the command viewport, host interval and outcome.
Test: Supply a confirmed synthetic journal row with each contradictory input independently and verify both command intent and cue eligibility. Compare a consistent current row and a legacy row with no additive metadata.
Predicts: A conflict currently admits a cue. With additional checks the exporter retains the original outcome and requested intent, withholds the conflicting cue, emits no provenance strings and continues to accept consistent legacy evidence.
Against: The prior exporter already withholds every conflicting cue or the fix changes earlier valid cue intervals, alters custody or leaks app or helper identity.
Refs: python/jevdual/mobile/export.py, tests/test_mobile_export.py, docs/mobile-interchange.md

## FWMEU1 · update · 2026-12-14 23:14
Resolves: FWME1 = failed
Observed: The baseline confirmed a synthetic tap despite a foreign helper foreground package. After adding helper, geometry and strict backend continuity checks the new drift scenarios passed. Two existing direct iOS focus scenarios then failed on the first read showing the keyboard. The initial healthy snapshot omitted a backend and the healthy keyboard snapshot reported tree.
Inferred: An absent backend becoming explicit on the first direct iOS focus transition is not a contradiction. Requiring backend equality on that transition discards independent, positive keyboard and control evidence.
Next: Allow that transition only for the existing direct scratch focus path, retaining the geometry checks and refusal on contradictory known backends.
Refs: tests/test_mobile.py::test_android_helper_conflicting_evidence, tests/test_session_scenarios.py::test_mobile_ios_focus_with_missing_false

## FWME3 · prediction · 2026-12-14 23:14
Revises: FWME1
Hypothesis: A first direct scratch iOS focus observation with a verified, visible keyboard can qualify a previously absent backend becoming tree while all reported geometry stays bound.
Test: Repeat the existing focus, keyboard, mobile CLI and helper-conflict scenarios with the scoped allowance, including a known conflicting backend and a new backend outside that transition.
Predicts: The existing positive focus scenario confirms. Conflicting helpers, changed coordinate spaces and unsupported backend switches remain refused before dispatch or unknown after dispatch.
Against: An unreported helper can switch freely on an unrelated action, or an existing valid focus still loses its independent readback.
Refs: tests/test_session_scenarios.py, tests/test_mobile.py

## FWMEU2 · update · 2026-12-14 23:16
Resolves: FWME2 = held
Observed: Every contradictory synthetic cue case initially emitted a caption. The revised exporter preserves each requested plan and existing outcome but withholds the cue on conflicting reported viewport, backend, helper, send status, epoch or observation count. Consistent legacy and current rows keep their rounded timing interval. The tests check that arbitrary strings do not reach either output.
Inferred: The exporter can test internal consistency without reading app data, opening a device or changing the journal.
Next: Require an independent clip mapping and video-space calibration before visually aligning an overlay.
Refs: ac7960d6, tests/test_mobile_export.py::test_inconsistent_mobile_receipt_never_draws_a_cue, tests/test_mobile_export.py::test_consistent_provenance_keeps_the_original_cue

## FWMEU3 · update · 2026-12-14 23:16
Resolves: FWME3 = held
Observed: The existing positive direct iOS keyboard and focus scenarios passed, including runner refusal on the next text action. Unreported and known backends switching on unrelated taps yielded unknown after exactly one send. The helper conflict and same-size viewport drift cases passed on their respective platform fixtures.
Inferred: The narrow disclosed-backend exception preserves this scratch focus workflow while other changes still interrupt delivery or confirmation.
Next: Leave live device qualification to the parent session. No live app or device was opened for this review.
Refs: 68a95187, tests/test_mobile.py::test_backend_transition_is_not_accepted_for_ordinary_taps, tests/test_session_scenarios.py::test_mobile_ios_focus_with_missing_false

## FWMES1 · summary · 2026-12-14 23:16
Established: Simulated Android helper and viewport conflicts now block the next send or retain an uncertain effect. Receipts record measured readback size. Conflicting calibrated receipts cannot produce a caption. The filtered mobile tests, agent CLI and notebook checks passed.
Uncertain: The guards see only facts the helper reports. An unreported rotation or an overlay appearing between observation and input may remain invisible. The trusted raw launcher and host binding remain prerequisites. Prior device runs predate this guard revision.
Decision: Keep the current session, operation and gesture command forms. Reobserve before input after deployment because the generation fingerprint now includes additional surface facts. The sidecar still offers requested intent only.
Refs: c28cfe79, 799ce6f6, 68a95187, ac7960d6, docs/mobile.md, docs/mobile-interchange.md
