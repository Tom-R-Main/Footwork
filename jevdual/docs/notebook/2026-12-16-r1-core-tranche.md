## R1W2 · prediction · 2026-12-16 15:46
Question: Where do guarded action refusals, mid-dispatch interruptions, and cooperative stops lose typed state or allow unsafe conclusions?
Hypothesis: In 7d5c06d7, three concrete defects exist under W2 faults: (1) an ordinary non-once-only, non-filmed click interrupted mid-dispatch drops state.pending and do_interrupted; (2) posture, binding, geometry, judgment_unavailable, TokenConflict, and Busy refusals lose typed code or drop data.action under --action-result; and (3) no session-level cooperative stop latch exists to refuse admission before dispatch with zero input or interrupt cancellable pointer segments with bounded release and failure latching.
Alternatives: Existing coordination cancel and session error classification already retain pending state and typed refusal codes for all seven W2 fault classes without owner changes.
Test: Add scenario tests covering all seven W2 fault rows against the simulated Mac and real Coordinator before modifying session/cli code, observe the predicted failures on 7d5c06d7, then implement the session stop latch, mid-dispatch pending retention, and missing refusal projections, and verify zero extra presses and latched uncertainty.
Predicts: On 7d5c06d7, the new scenarios fail on non-once-only interruption pending loss, missing refusal codes for posture/binding/judgment_unavailable/TokenConflict, and absent cooperative stop admission/drag interruption. After the fix, all seven fault classes pass with zero extra presses on refusals, bounded release on drag stop, claim abandonment on uncertain release, and retained pending locks after lost readback.
Against: Existing 7d5c06d7 already passes those scenarios without changes, or the stop latch causes double release, clears a once-only lock, or lets a stale reply unblock a different request.
Refs: 7d5c06d7, python/jevdual/session.py, python/jevdual/agent_cli.py, python/jevdual/coordination.py, python/jevdual/drag.py

## R1W3 · prediction · 2026-12-16 15:46
Question: Can a standalone Rust client crate drive the installed Footwork CLI end-to-end without reading session internals, scraping text, or introducing a second execution authority?
Hypothesis: Wrapping the installed CLI through strict raw-byte contract decoders in footwork-contracts and a single-in-flight footwork-client handle can cover capability discovery, read-only observation/preflight/status, guarded click submission, durable token replay, post-spawn reply-loss reconciliation latching, capability-gated cooperative stop, and cross-process CLI contention while delegating all locking and execution to the existing owner.
Alternatives: Subprocess boundaries or legacy CLI envelopes omit fields needed to separate pre-submission failure from post-spawn reply loss, forcing the client to inspect session files or parse human text.
Test: Exercise footwork-client in Rust integration tests against both fake/fault-injected CLI binaries (older CLI missing action_result/stop, pre-launch failure, post-spawn crash, truncated reply, timeout) and the real Footwork CLI on the simulated Mac, including contending CLI and Rust handles sharing one Coordinator registry.
Predicts: Older CLIs are refused before any mutation; pre-launch failure leaves may_have_dispatched=false while post-spawn loss latches reconciliation_required and blocks resubmission with zero new spawns; durable replay preserves the original operation_id with zero extra presses; CLI and Rust callers serialize through the existing Coordinator with matching backend call counts and no separate lock state.
Against: Any client call reads session.json directly, retries automatically after reply loss, submits a mutation as a status lookup, or bypasses Coordinator contention.
Refs: 7d5c06d7, crates/footwork-contracts/src/action.rs, python/jevdual/agent_cli.py, python/jevdual/session_operations.py

## R1W5A · prediction · 2026-12-16 15:46
Question: Can a standalone Rust offline proof reader in footwork-contracts independently enforce the full four-file take export and external recorder binding contract without Python linkage?
Hypothesis: Implementing raw-byte SHA-256 verification and strict structural validation of take-binding.json, take-events.jsonl, pointer-gestures.jsonl, session.jsonl, and optional original media/capture/frames files in footwork-contracts will accept every clean take exported by take_export.py and recorded-take-v1.json while rejecting every tampered, swapped, malformed, symlinked, leaky, or clock-discontinuous artifact, and explicitly reporting that verification is structural only.
Alternatives: Subtle float formatting, integer/float JSON ambiguity, u128 host-clock ceiling/floor arithmetic, or optional dwell/planning fields cause false rejections on valid exports or false acceptances on negative fixtures.
Test: Run Rust unit/integration tests over recorded-take-v1.json plus cross-language Python-to-Rust tests that export real takes via take_export.py and mutate each W5a failure mode (one-byte tamper, swapped sidecar, wrong window, discontinuous clock, missing/unassessed release, interrupted/truncated write, extra file, symlink, non-private mode, secret block).
Predicts: Every clean export (both CLOCK_UPTIME_RAW and CLOCK_MONOTONIC, with and without CaptureDwell) validates with matching hashes and structural_only=true; every negative mutation is rejected with a typed ProofError without modifying or adding files in the export directory.
Against: A clean take from take_export.py fails Rust validation, a one-byte tamper or swapped sidecar or wrong window or discontinuous clock passes, or verification writes into the proof directory.
Refs: 7d5c06d7, python/jevdual/take_export.py, tests/test_take_export.py, tests/contract/recorded-take-v1.json

## R1WU1 · update · 2026-12-16 17:00
Resolves: R1W2 = held
Observed: Against 54c1deea, all 24 newly added W2 fault-injection tests failed before implementation (dropped data.action on bind/observe/CoordinationError/TokenConflict/Busy, missing refusal codes for posture/geometry/grant_expired/judgment_unavailable/grant_mismatch, missing display_scale_changed check, dropped state.pending on ordinary mid-dispatch CancelledError, absent stop command and drag stop latch, and uncaught failed drag release). After 7a1dc67a, ruff check passed and all 854 scenario/guard/lock/coordination tests plus 92 drag/action-result tests passed with zero extra presses on refusals, bounded release on drag stop, and claim abandonment on release_uncertain.
Next: Verify W2 together with W3 and W5a in the cross-language R1 E2E gate.
Refs: 7a1dc67a, python/jevdual/session.py, python/jevdual/agent_cli.py, python/jevdual/drag.py, tests/test_w2_guarded_cancellation.py

## R1WU2 · update · 2026-12-16 17:00
Resolves: R1W3 = held
Observed: footwork-client and the expanded footwork-contracts decoders (0a6f160d) passed all 30 standalone Rust tests (14 client_lifecycle + 8 action_result + 8 contracts) with zero Python linkage, zero std::fs access, and #![forbid(unsafe_code)]. In the cross-language R1 E2E gate (9e3cf3f0), compiled Rust FootworkClient drove real Python footwork CLI subprocesses across golden click+export+proof, stale/posture refusals, post-spawn truncated-stdout and SIGKILL recovery latching without auto-retry, real multi-process Coordinator contention, and cooperative footwork.stop/1 round-trips (36 contract tests passed).
Next: Keep session locking and input execution solely in the command owner.
Refs: 0a6f160d, 9e3cf3f0, crates/footwork-client/src/client.rs, crates/footwork-contracts/src/status.rs, tests/contract/test_r1_r2_e2e.py

## R1WU3 · update · 2026-12-16 17:00
Resolves: R1W5A = held
Observed: footwork_contracts::proof (df455ac8) passed 22 Rust tests (including recorded-take-v1.json and negative tamper/clock/filesystem mutations) and 69 cross-language Python-to-Rust tests over real take_export.py outputs (both CLOCK_UPTIME_RAW and CLOCK_MONOTONIC plus CaptureDwell) without modifying export directories and always reporting structural_only=true. Independent review caught one initial parity gap (missing gesture_id rejection on take_start/take_end/action_start), which was reproduced and fixed before merge.
Next: Keep structural proof verification distinct from application receipt verdicts and live video quality.
Refs: df455ac8, 9e3cf3f0, crates/footwork-contracts/src/proof.rs, crates/footwork-contracts/tests/take_proof.rs, tests/contract/test_take_proof.py

## R1WS1 · summary · 2026-12-16 17:00
Established: R1 is complete and verified end-to-end on the simulated Mac across W1, W2, W3, and W5a. Rust callers can discover capabilities, observe, preflight, submit one guarded click, request cooperative stop, recover across lost replies without automatic retry, contend through the existing Coordinator, export a closed take, and verify the four-file proof offline without Python linkage. All three predictions held; the discipline caught 24 real pre-fix W2 defects and one W5a boundary-row parity bug during review.
Uncertain: Live physical macOS and Linux desktop hosts remain unqualified by these offline simulated runs.
Decision: Ship R1 as verified on the simulated backend; require separate live-host qualification before claiming physical desktop coverage.
Refs: 7d5c06d7, df455ac8, 0a6f160d, 7a1dc67a, 9e3cf3f0, tests/contract/test_r1_r2_e2e.py
