# Native phrase typing on focused scratch fields

## FWNT1 · prediction · 2026-12-14 22:31
Question: Can a profiled filmed take reuse the grapheme planner on exact, focused native text fields without silently replacing text, drifting recipients or overstating completion?
Hypothesis: Bind the focused macOS AX field and window, exact value and collapsed UTF-16 caret before motion. Recheck them, ownership, process and frame around every AXSelectedText insertion. Reuse browser phrase boundaries, preserve native append's line separator and require a separate settled read for exact completion. Reject sensitive, ambiguous and unqualified routes before input.
Test: Exercise a synthetic NativeBridge with the normal command ownership, simulated AX field and pointer. Vary profiles, multiline input, combining characters and emoji, hidden or masked fields, stale values and resources, lost focus, selection, same-frame replacement, movement, other windows, failed acknowledgements, cancellation and delayed mutation. Check independent event metadata and the legacy path. Run focused offline native, filmed, redaction and planner suites.
Predicts: The exact test field receives every planned burst once, each newline stays separate, the caret advances in UTF-16 and the evidence has ordered timings without field text or driver diagnostics. No unsafe first write, changed-recipient continuation or retry occurs. A verified prefix or ambiguous send cannot yield exact completion.
Against: A split grapheme, unexpected selection or focus write, modified secret, stale or duplicate insertion, evidence containing private content, changed legacy behavior or false exact receipt.
Refs: docs/filmed-typing.md, python/jevdual/native.py NativeBridge.act, python/jevdual/typed_input.py plan_typing, python/jevdual/ax.py selected_range and can_insert.

## FWNTU1 · update · 2026-12-14 22:42
Resolves: FWNT1 = held
Observed: All 70 dedicated simulated native typing cases passed within 891 passing offline tests. The retained field received the planned insertions with independent UTF-16 caret and value reads. Changes to focus, recipient, ownership, geometry, selection or prefix stopped input. Uncertain sends were never retried. Exact receipts passed the shared operation and target checks. Partial, uncertain and mismatched records remained unverified. The secret path avoided both the planner and driver. The default route still used the original driver.
Inferred: The synthetic bridge and AX contract distinguish an acknowledged write from a verified prefix and a matching final field. The tests establish those distinctions within the simulated state transitions only.
Next: Qualify a disposable native app and review captured cadence separately before making a live compatibility or visual claim.
Refs: 142ad7f4, facb263e, 3a758703, tests/test_native_typing.py, tests/test_filmed_session.py, tests/test_native_receipts.py, tests/test_typed_input.py, tests/test_session_scenarios.py, tests/test_secrets.py.

## FWNTS1 · summary · 2026-12-14 22:42
Established: Profiled native type and append use the same deterministic phrase plan and event schema as browser typing. Each write is an AXSelectedText insertion on the verified field. Narrow simulated cases had specified guard outcomes and all passed.
Uncertain: No desktop, live app or recording was exercised. AX checks and writes are separate calls. Changes between calls or after the final read can escape detection, and a matching field does not show persistence.
Decision: Keep the route opt-in and restricted to reserved macOS desktop sessions with focused plain scratch fields and a verifiable empty end selection. Refuse unsupported or sensitive targets and preserve legacy delivery.
Refs: FWNTU1, docs/native-filmed-typing.md, facb263e.
