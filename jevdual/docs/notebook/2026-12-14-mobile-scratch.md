# Android Emulator and iOS Simulator scratch sessions

## FWMB1 · prediction · 2026-12-14 21:49
Question: Can one explicitly bound agent-device adapter support a scratch workflow on both mobile platforms without guessing a device, app or recipient?
Hypothesis: Device/session and foreground-app checks plus a short-lived snapshot bound to screen, rotation and target identity can refuse drift before input while preserving exact readback on a stable scratch app.
Test: Exercise the mobile command through simulated iOS and Android agent-device replies, with positive tap, scroll, swipe and text cases, wrong host/device/app, rotation, stale target, sensitive-control and malformed output cases. Inspect the installed driver command and response contracts before wiring it.
Predicts: Stable scratch operations are admitted and report the observed outcome. The negative controls send no gesture or text, the adapter never picks another session and no input or unrelated UI text enters the Footwork journal.
Against: A valid operation cannot use the installed contract, an ambiguous, stale or unbound target receives input, or a privacy marker reaches the retained state.
Refs: jevdual/python/jevdual/mobile/; jevdual/tests/test_mobile*.py

## FWMB2 · prediction · 2026-12-14 21:49
Question: Will pending-operation custody survive a lost reply, cancellation and repeated invocations?
Hypothesis: A persisted pending operation before the driver call and a single writer per authority can prevent a second send after an interrupted mutation, independently of the result reader.
Test: Simulate timeout, loss of foreground, missing postcondition, re-entry, cancellation and restart. Count input calls, reopen the session and check unknown/refusal/confirmed dispositions and readback independently.
Predicts: A possibly sent action without qualified readback remains uncertain, blocks additional input and is never replayed. A cancellation before dispatch sends nothing. A successful readback of the intended changed value is confirmed.
Against: A replay emits a second input, a lost or unchanged result is reported as successful, a pre-dispatch stop sends an event, or a manual cancellation allows subsequent input.
Refs: jevdual/python/jevdual/mobile/; jevdual/tests/test_mobile*.py

## FWMBU1 · update · 2026-12-14 22:05
Resolves: FWMB1 = failed
Observed: Offline cases in tests/test_mobile.py passed using the available 0.21.41 command spelling. The newly installed T3 agent-device 0.22.0 help and sdk-snapshot.js explicitly retire the old pin separator for all interactive press and fill invocations.
Inferred: A fixture that copies the 0.21.41 spelling can report a false positive on T3's current version.
Next: Require 0.22.0 pins in the fixture and implementation. Exercise the subprocess transport and recheck acceptance without changing any SDK or app.

## FWMBU2 · update · 2026-12-14 22:05
Resolves: FWMB2 = held
Observed: test_uncertainty_survives_restart_and_blocks_new_session read the pending or unknown operation after each synthetic interruption and rejected a new device owner until explicit review. test_refuse_drift_before_dispatch stopped input on cancellation. test_cancel_after_admission_preserves_readback_and_blocks_next_action kept the exact readback and rejected further input.
Inferred: The durable dispatch boundary can preserve uncertainty even when a request ends during the driver call. These tests use scripted replies only.
Next: Retain the same custody rules for the separately authorized local iOS runner.

## FWMB3 · prediction · 2026-12-14 22:05
Revises: FWMB1
Hypothesis: The installed 0.22.0 command grammar can drive the same bounded workflow through a T3 binding or a specifically consented local simulator session.
Test: Repeat both platform fixture suites with 0.22.0 pins. Exercise strict JSON, private stdin, transport failures and a separate direct iOS path limited to the pinned local binary, disposable app, dedicated session, exact simulator and local host.
Predicts: The same acceptance and refusal cases hold. Requests outside the direct scratch scope cannot dispatch. Driver stdout, stderr and text never enter receipts. Existing device custody covers either route.
Against: An accepted invocation uses unsupported grammar, a driver override selects an unintended app or device, transport errors invite a replay, or private payloads enter Footwork records.
Refs: tests/test_mobile*.py; python/jevdual/mobile/

## FWMB4 · prediction · 2026-12-14 22:09
Hypothesis: iOS tree captures may report an unknown presentation even while the simulator runner positively observes the scratch app. A narrow admission rule can distinguish the observed single-scene case from unsafe ambiguity.
Test: Reproduce the live scratch look refusal through the real CLI in tests/test_session_scenarios.py. Exercise an unknown presentation with a healthy single scene, and vary window ownership, overlay, coverage, hit evidence and quality independently before dispatch.
Predicts: The initial simulated look reproduces incomplete_snapshot. Only the qualified scratch path with a stable on-screen target dispatches once. A foreign window, a second scene, a covered target or weak evidence does not receive input.
Against: The scenario already passes, or any unsafe variation can send an action after the change.
Refs: tests/test_session_scenarios.py; tests/test_mobile.py

## FWMBU4 · update · 2026-12-14 22:11
Resolves: FWMB4 = held
Observed: test_mobile_ios_observe_only_single_scene[none] failed at look with incomplete_snapshot before the change. The scenario then passed the one qualified path and refused seven negative controls.
Inferred: On a healthy runner-observed scratch app the single full-screen accessibility root and positive hit evidence support limited admission. This does not establish exclusive visual ownership or qualify other applications.
Next: Keep this exception app-scoped. Separately verify scrolling against short, intermediate movement.

## FWMB5 · prediction · 2026-12-14 22:11
Hypothesis: A bounded one-finger scroll can be checked before a destination marker appears by measuring displacement of stable visible descendants in the granted panel.
Test: Compare scripted pre- and post-action trees for both directions, unchanged and wrong-axis movement, repeated labels, replacement content and a moving container. Record only measured displacement, units and anonymous support count.
Predicts: Distinct visible descendants that move together in the commanded content direction support changed-state readback. A moving viewport, missing or conflicting evidence or a different direction remains unknown.
Against: A retry is sent, an unrelated movement is accepted or labels are retained in a receipt.
Refs: tests/test_mobile.py; python/jevdual/mobile/gestures.py

## FWMB6 · prediction · 2026-12-14 22:13
Hypothesis: The local iOS scratch app's measured software keyboard can be distinguished from a second application window after an explicitly granted field-focus tap. A runner-reported input failure must stay uncertain even if focus is visible.
Test: Reproduce the live visible-keyboard scene through the CLI in tests/test_session_scenarios.py before changing admission. Vary subtree ownership, geometry, focused field, direct versus T3 binding and the driver failure independently.
Predicts: A grant-bound focus tap admits the verified keyboard scene only on the dedicated scratch simulator. A target overlapping the band, an unrelated window or an unowned keyboard fails. A text_input_not_focused driver error preserves uncertainty and does not cause an automatic retry.
Against: Unknown ownership grants access, an on-screen keyboard obscures a target that still receives input or a failed fill is reported as applied.
Refs: tests/test_session_scenarios.py; tests/test_mobile.py

## FWMB7 · prediction · 2026-12-14 22:13
Hypothesis: Android status-bar clock and network descriptions can change while the app target remains unchanged. Matching the OS package, status-bar role and exact system resource IDs will let the screen digest ignore only those volatile strings.
Test: Reproduce a fresh generation refused by clock and mobile_combo label/contentDescription changes in tests/test_session_scenarios.py. Repeat after changing the status geometry, resource identity, app text, system role and package separately.
Predicts: Only the two vetted system nodes' volatile descriptions can change without making the operation stale. Geometry and app evidence stay bound.
Against: Unrelated controls or status-bar geometry can change without revoking input, or the two legitimate status updates still fail admission.
Refs: tests/test_session_scenarios.py

## FWMBU5 · update · 2026-12-14 22:17
Resolves: FWMB5 = held
Observed: test_displacement_readback accepted correlated shifts of distinct stable children in the requested direction and refused or withheld verification for repeated labels, movement on the wrong axis, unchanged content, conflicting shifts, replaced text and a moved panel.
Inferred: This establishes displacement of observed content. It cannot establish the requested destination, gesture fidelity or a physical scroll offset.
Next: Preserve this narrow evidence and guard the initial contact geometry independently.

## FWMBU6 · update · 2026-12-14 22:17
Resolves: FWMB6 = held
Observed: The direct keyboard scene and focused-flag scenarios initially refused scene_uncertain and readback_unavailable. Narrow qualification passed the positive cases. Tests failed closed on unsigned keyboard measurements, misplaced chrome, wrong session type, missing post-focus and a runner refusal after admission.
Inferred: Only the positive focused flag can confirm focus. Its absence before a tap, together with a tree-bound absence of the keyboard, is limited to the disposable app and does not establish a general negative.
Next: Keep a focus tap and a text replacement separate operations.

## FWMBU7 · update · 2026-12-14 22:17
Resolves: FWMB7 = held
Observed: test_mobile_android_status_caption_drift initially returned stale_screen. After suppressing the two specific status descriptions all seven cases passed, including changed app text, role, package, resource ID, geometry and value.
Inferred: A complete screen digest can tolerate this one observed Android status variation without ignoring all status-bar or third-party text.
Next: Continue treating every other change as stale.

## FWMB8 · prediction · 2026-12-14 22:17
Hypothesis: Bounded monotonic readback after dispatch can recognize delayed exact state without repeating input. A qualified pre-send refusal, an uncertain dispatch and a changed recipient should remain distinguishable.
Test: Simulate a first unchanged observer followed by the expected change, an expired wait, scope loss, wrong text, contradictory resolution disclosures, confirmed no-dispatch, an overlay at the planned start, and malformed backend metadata. Count driver actions and reads, check ordered host intervals and retained data.
Predicts: Only a single input is sent. Only unchanged scoped observations may be polled again. Overlay admission sends nothing. Missing or conflicting dispatch evidence remains uncertain. No caller-supplied free text is retained as a backend name.
Against: A secondary send occurs, a different target is confirmed, an explicitly unknown dispatch can be retried, or a measured host interval is presented as device time.
Refs: agent-device contracts/fixtures/dispatch-disclosure.json and ios-presented-surface.json; AXe AgentTypedTextSettle.swift and AgentModePathAdmissionGuard.swift; tests/test_mobile.py

## FWMBU8 · update · 2026-12-14 22:22
Resolves: FWMB8 = held
Observed: test_observe_only_after_one_dispatch exercised a transient unchanged observer, a wrong recipient, deadline expiry, conflicting driver evidence and a classified pre-dispatch refusal. Each path submitted one command and the unchanged observer alone qualified for another observation. The contact and metadata tests rejected actionable/foreign overlaps and omitted arbitrary backend names.
Inferred: An opt-in readback window can accommodate delayed state without extending the input grant. It does not make a just-closed keyboard window trustworthy.
Next: Check the timing of the first observation after an acknowledged tap with a previously visible keyboard.

## FWMB9 · prediction · 2026-12-14 22:22
Hypothesis: The iOS scratch save action can complete while the keyboard is leaving. When the operator opts into a sufficient wait budget, a short delay before the first read may avoid the transient scene without accepting an uncertain observation.
Test: Reproduce a single save press followed by an ambiguous scene with the real CLI in tests/test_session_scenarios.py. Contrast the default immediate path, a budgeted read after dismissal and persistent ambiguity.
Predicts: The default path and persistent ambiguity stay unknown, one acknowledged press with sufficient budget sees a verified marker after settling and no branch reads again after a scene refusal.
Against: A second input is dispatched, an ambiguous scene becomes accepted, a post-scope refusal is polled again or the wait budget is exceeded without withholding verification.
Refs: tests/test_session_scenarios.py

## FWMBU9 · update · 2026-12-14 22:25
Resolves: FWMB9 = held
Observed: test_mobile_ios_keyboard_dismissal_first_read[settled] initially failed with scene_uncertain. With an operator-supplied budget the first read followed dismissal and confirmed the marker. Immediate and persistently ambiguous cases retained unknown after one read.
Inferred: Delaying the first observation is distinct from admitting a weak snapshot or retrying a possibly sent action.
Next: Keep immediate readback by default. Check identity across measured subpixel iOS bounds.

## FWMB10 · prediction · 2026-12-14 22:25
Hypothesis: iOS point dimensions can differ by floating-point representation between otherwise matching captures. An absolute millionth of a point allowance for the panel and anchor dimensions can preserve geometry checks without masking real movement.
Test: Reproduce panel_changed in tests/test_session_scenarios.py with the same iOS panel and two displaced descendants. Vary a dimension beyond the allowance, remove a shared descendant and inject the same perturbation in Android integer coordinates.
Predicts: Only a stable iOS panel and two or more matching descendants support verification. Changed panel dimensions, a single anchor and Android drift remain unverified.
Against: The representation-only change still refuses or any negative control qualifies.
Refs: tests/test_session_scenarios.py; tests/test_mobile.py

## FWMBU10 · update · 2026-12-14 22:26
Resolves: FWMB10 = held
Observed: test_mobile_ios_scroll_bounds_roundoff[ulp] initially failed with panel_changed. The geometry and displacement scenarios then passed, including a one-anchor unknown and a strict Android negative control.
Inferred: Point representation can explain a false panel mismatch. It does not qualify an inertial movement that leaves only one common child.
Next: Let a caller request a shorter bounded contact before dispatch.

## FWMB11 · prediction · 2026-12-14 22:26
Hypothesis: Scaling a bounded gesture's displacement while preserving its admitted start can reduce the requested travel without weakening readback. Restricting the T3 launcher to its managed directory can reject a similarly named executable elsewhere.
Test: Compare the default contact with 10, 15 and 50 percent plans on each platform. Reject invalid distances and non-gesture distance use, maintain the two-anchor requirement and check an out-of-directory launcher with an otherwise matching binding.
Predicts: Shorter contacts keep the same start and stay inside the granted panel. Invalid distances and forged launcher locations do not dispatch. The default plans remain unchanged.
Against: The start changes, a shorter contact leaves the panel, single-anchor evidence becomes sufficient or an untrusted command runs.
Refs: tests/test_mobile.py

## FWMBU3 · update · 2026-12-14 22:29
Resolves: FWMB3 = held
Observed: The 0.22.0 command fixtures in 0fc10cbd check pinned refs and stdin, negative binding and user-environment cases, malformed driver replies, cancellation and exact postconditions. The simulated CLI scenarios cover both app identity paths and the observed keyboard and status-bar regressions.
Inferred: The revised grammar and dedicated simulator route support the bounded contract under the tested responses. Unit tests cannot establish a device is ready.
Next: Keep host-specific observations and any unresolved delivery in the separate portable workflows qualification record.

## FWMBU11 · update · 2026-12-14 22:29
Resolves: FWMB11 = held
Observed: test_short_contacts_preserve_start and test_distance_is_not_a_tap_option passed on both platform fixtures. test_t3_launcher_outside_managed_root refused the copied launcher before any call. The agent CLI, mobile, session scenario and notebook tests passed together at 0fc10cbd.
Inferred: Requested contact distance can be selected without moving the admitted start or relaxing the readback policy. App inertia still decides how far content travels.
Next: Keep conservative unknown outcomes whenever too few distinct descendants remain visible.

## FWMBS1 · summary · 2026-12-14 22:29
Established: 0fc10cbd adds opt-in scratch sessions, device-bound custody and explicit observation and delivery receipts. Offline contract and scenario checks passed. The initial pin prediction failed against the newer driver. The later cases narrow observed platform differences without a blind retry.
Uncertain: Runtime readiness is per host, session, app and control. A runner foreground observation cannot establish exclusive ownership and unchanged viewport bounds cannot rule out every orientation change. A client timing bracket cannot locate the physical touch. This package exercised no live device itself.
Decision: Hand off the adapter to the portable workflows session for live qualification with its scratch apps. Retain explicit support limits and review requirements in docs/mobile.md.
Refs: 0fc10cbd; tests/test_mobile.py; tests/test_session_scenarios.py; docs/mobile.md; docs/notebook/2026-12-14-portable-workflows.md
