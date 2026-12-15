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
