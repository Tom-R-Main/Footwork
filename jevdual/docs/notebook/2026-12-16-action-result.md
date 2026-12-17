## FAR1 · prediction · 2026-12-16 15:12
Hypothesis: The session owner already has enough evidence to distinguish an ordinary click from a refusal and lost readback. The JSON router loses the ordinary receipt, so a client cannot make that distinction from completion alone.
Test: Compare legacy and opt-in JSON from the real router against the simulated driver's action count, saved pending state and receipt log. Exercise a normal click, a waited click, stale snapshot, interrupted input, lost readback and durable replay. Check a Rust reader against the shared synthetic cases, a deliberately false success and router output.
Predicts: The ordinary legacy reply lacks a structured effect despite a logged receipt. An opt-in projection can preserve that effect, leave lost readback unresolved, and replay a durable operation without new input. The reader rejects contradictory evidence and never promotes an absent result to success.
Against: The ordinary reply already carries that receipt, a projected result conflicts with the log or driver, replay sends new input, or the reader accepts a false confirmation for a known refusal.
Refs: cbea9276, python/jevdual/agent_cli.py, python/jevdual/session.py, tests/test_session_scenarios.py

## FAR2 · update · 2026-12-16 15:25
Observed: The standalone Rust example read the ordinary click, stale refusal and legacy reply from the simulated Calculator. It rejected the wait timeout as conflicting_effect after the display changed to 7 and the driver recorded one press.
Inferred: The legacy result_unconfirmed marker describes uncertainty, not an observation receipt. Comparing it as a settled effect discards valid pending evidence.
Next: Accept only the pending wait's legacy unverifiable marker. Retain the rejection of contradictory receipts and rerun the cross-language check.
Refs: aa2a91c7, tests/contract/test_action_result.py, crates/footwork-contracts/src/action.rs

## FAR3 · prediction · 2026-12-16 15:27
Hypothesis: The first projection drops a qualified delivery count when the display stays unchanged. Durable status can also project the session's pending click when asked for a different operation.
Test: Compare a simulated press with and without an acknowledged count, keeping the display unchanged. In one durable session complete a click, leave a second click pending, then query each operation ID. Feed the replies to the Rust example.
Predicts: Before correction, the first click lacks delivery despite the SDK count, and the older operation's status carries the newer pending ID. After correction only the counted click reports delivery and only the pending operation carries the pending projection.
Against: The SDK does not preserve the count up to the owner, the existing output already differentiates the counts, or the selected operation already excludes unrelated pending evidence.
Refs: tests/fixtures/native_world.py, python/jevdual/native.py, python/jevdual/session.py, tests/contract/test_action_result.py

## FAR4 · update · 2026-12-16 15:30
Observed: The simulated SDK returned one acknowledged press with sdk_delivery_count. The projection omitted delivery both with and without that count. Status selected the older completed operation in operations but returned the newer pending click in action.
Inferred: The SDK count survives up to the owner. The projection needs both a qualified delivery source and an operation filter, not a change to execution or the journal.
Next: Report delivery only for a positive qualified count. Restrict pending evidence to the selected operation and repeat both controls.
Refs: a6599c38, tests/contract/test_action_result.py, python/jevdual/native.py

## FAR5 · update · 2026-12-16 15:36
Resolves: FAR1 = held
Observed: The ordinary legacy click logged a confirmed receipt and returned null data. The opt-in reply matched the receipt. Stale selection caused no press, an interrupted once-only retry stayed blocked, and durable replay used the original operation with no extra press. The Rust reader rejected a false confirmation and accepted the pending wait after the FAR2 correction.
Next: Keep the original envelope and opt-in click projection. Do not infer results from console text.
Refs: aa2a91c7, tests/test_session_scenarios.py, tests/contract/test_action_result.py, crates/footwork-contracts/tests/action_result.rs

## FAR6 · update · 2026-12-16 15:36
Resolves: FAR3 = held
Observed: The counted press now reports delivery alongside suspected_noop. The same press without a qualified count omits delivery. The selected pending operation returns its own ID, while the older completed operation has no pending projection. Neither status call added a press.
Next: Keep the qualified count and operation filter. Do not promote a route name to evidence of delivery.
Refs: a6599c38, tests/contract/test_action_result.py

## FAR7 · summary · 2026-12-16 15:36
Established: The JSON router and the standalone Rust reader agree on the tested click, pending status, refusal and legacy replies against the simulated Calculator. Discovery advertises the opt-in prefix. Existing session code still owns input, receipts and the journal.
Uncertain: These checks do not qualify a live desktop, recorded take, other action families, cooperative stop or a client transport. A missing projection after submission still requires reconciliation.
Decision: Keep the first slice limited to click and pending status. Qualify other operations separately before extending discovery.
Refs: docs/action-result.md, tests/fixtures/action_result_v1.json, tests/test_agent_cli.py, tests/test_session_scenarios.py, tests/contract/test_action_result.py, crates/footwork-contracts/src/action.rs
