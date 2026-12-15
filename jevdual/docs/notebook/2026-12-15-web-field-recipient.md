# Confirming the recipient of addressed macOS web text

## WFR1 · prediction · 2026-12-15 10:05
Question: Can a field in an embedded web frame send a background replacement to a different focused control?
Hypothesis: On the current macOS pin, a synthetic text event after an unsuccessful focus attempt can reach the outer composer. A later value mismatch is too late. Requiring the runtime with exact in-driver focus proof before selection and typing, plus checking structured refusals, should stop this route.
Test: Drive the real session commands against a simulated Mac with a nested field and a distinct composer. Reproduce the old call before editing. Test empty and nonempty fields, old and unknown drivers, focus refusals at both boundaries, a delivered selection followed by refusal, malformed and contradictory replies, unchanged successful readback and previous explicit routes.
Predicts: An unqualified runtime posts neither Select All nor text. A qualified zero-delivery refusal causes no fallback or retry. An earlier selection or an ambiguous reply is never reported as a proven zero-input action. The fresh exact field is still required to confirm.
Against: An unqualified web dispatch, a contradictory refusal treated as a safe no-send, a replay or a false positive readback.
Refs: a4ae20dd, python/jevdual/native.py, tests/test_session_scenarios.py, vendor/cua-driver/PROVENANCE.md

## WFRU1 · update · 2026-12-15 10:10
Resolves: WFR1 = held
Observed: At 7ffc7d09 the embedded note scenarios put the synthetic payload into the outer composer for both an empty field and a replacement. With a strict focus2 runtime gate and structured receipt checks, the combined embedded-note and explicit foreground subset passed 52 cases. The only accepted error envelopes proved zero keys or zero characters. The selection and text steps keep distinct receipts.
Inferred: The Python adapter now prevents this call on the older runtime and does not erase an acknowledged prior selection. These simulations cannot establish the behavior of the rebuilt driver or a live nested web frame.
Next: Integrate the patched driver, run its contract checks, and rerun the wider CLI and posture suites.
Refs: 7ffc7d09, tests/test_session_scenarios.py, python/jevdual/native.py

## WFR2 · prediction · 2026-12-15 10:29
Question: Can the guarded foreground click go outside the hit-tested field on a Retina display?
Hypothesis: A window-local SDK pixel click is scaled twice when a thumbnail snapshot is active. The backing factor alone cannot recover that coordinate system. A fresh absolute screen-point post, with an exact hit test and key-window check at the point of input, should preserve the hit-tested location independently of thumbnail size.
Test: Reproduce the signed host report through the real CLI with a simulated 2x main display, an offset 1280 by 820 window and a 383 by 41 text area. Model the SDK resize step and capture the final physical click point before changing the bridge. Add controls for 1x and 2x, an already focused field, a covered field, front/key or frame changes, an unconfirmed pointer position, no input and uncertain post. Recheck the signed scratch workflow through the operator only after the simulation passes.
Predicts: The existing conversion misses the center on a downsampled view. With a direct screen point, exactly one press/release pair lands at the tested center or input is refused before the press. Confirmation requires retained identity, unchanged value, exact focus and a matching pointer position.
Against: A click outside the field, a second click, a successful verdict without cursor and focus proof, or a dispatch after the target changes.
Refs: b1f74ebd, tests/test_session_scenarios.py, python/jevdual/native.py, python/jevdual/ax.py, vendor/cua-driver/native-source.tar.gz

## WFRU2 · update · 2026-12-15 10:35
Resolves: WFR2 = held
Observed: The simulated thumbnail conversion missed at both display scales, reproducing an off-window press despite an exact AX hit. The absolute point path passed the two reproductions and 25 controls. On the signed ChatGPT/Codex integration the operator reported the earlier click had been acknowledged but had lost focus. With 5f396d5a a new attempt at the exact center confirmed cursor location, focus, identity and retained value. The separate foreground type confirmed 28 characters. The outer editor stayed empty and a separately approved save produced one committed review with unchanged project bytes.
Inferred: Screen points remove the ambiguous thumbnail conversion. The signed check used the existing edge1 foreground driver with the new Python route. It does not establish a live background guarantee for focus2.
Next: Verify the installed pin and keep other display arrangements, background cross-frame delivery and filmed clicks outside this qualification.
Refs: 1686aaa2, 5f396d5a, tests/test_session_scenarios.py, docs/unified-cli.md, operator report for signed review UI d4d0e04c

## WFRS1 · summary · 2026-12-15 10:38
Established: Foreground web field focus uses a guarded absolute screen point. On the operator's signed integration the separate click, foreground typing and save succeeded without changing the outer field. The new focus2 driver was installed on this host, and the private wheel passed the independent task's offline guards and byte replay.
Uncertain: Cross-frame background focus on a live app, other screens, changes between a final check and event posting, and filmed pointer focus remain outside this evidence.
Decision: Keep the explicit click and type as separate steps and retain the pre-dispatch refusal for older background drivers. Review the full branch checks separately.
Refs: 5f396d5a, 24060a01, docs/notebook/2026-12-15-cua-macos-text-focus.md, docs/unified-cli.md
