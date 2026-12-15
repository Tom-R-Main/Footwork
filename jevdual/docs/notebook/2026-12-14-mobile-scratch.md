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
