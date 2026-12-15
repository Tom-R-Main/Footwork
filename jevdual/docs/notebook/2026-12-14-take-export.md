# DemoGeek take export

## TX1 · prediction · 2026-12-14 22:52
Question: can a closed Footwork take be exported for DemoGeek, without private text, as exactly four files bound to the original recorder bytes by hash?
Hypothesis: The three take files can be projected to allowlists that DemoGeek's public parsers accept, keeping no text: session.jsonl as kind/t/step/effect/dispatched/band/coverage plus take/action_id, pointer-gestures.jsonl as pointer_gesture/1 rows, and the take ledger as is. Opaque ids, the host-clock window and the capture window id join them to a finalized CaptureRecord and its Frames file, so no new evidence is invented.
Alternatives: some Footwork session kinds (do_interrupted, wait, reading_hold) fall outside DemoGeek's SessionKind enum, so the projection has to drop or lower them; or the recorder's host ticks cannot be compared with the take clock offline.
Test: tests/test_take_export.py drives the real take ledger producer through a simulated take (take_events.begin/action/gesture/end), then builds fixture media, CaptureRecord and Frames bytes and runs export_take. It checks file set, modes, digests, the binding fields, schema shapes mirrored from proof_bundle.rs and the absence of sentinel text. Negative cases, one at a time: open take, gesture or action outside the take, unknown ledger event, label not equal to the ledger target, secret block, symlinked or oversized input, existing output, unfinalized capture, window id mismatch, take outside the frame span, receipt claiming an unsent effect.
Predicts: the clean take exports four 0600 files in a fresh 0700 directory, whose rows parse under the mirrored DemoGeek rules and carry no sentinel string. Each negative case refuses, writes no output directory and leaves inputs unchanged. Interrupted actions stay present as attempted_action and action_end status interrupted.
Against: a sentinel string, URL or label survives in an exported file; a negative case still produces output; an interrupted action disappears; or the export can only pass by synthesizing timestamps or positives absent from the inputs.
Refs: python/jevdual/take_events.py, /Users/thomasmain/demogeek/app/src/proof_bundle.rs, capture/crates/capture-proto/src/lib.rs

## TXU1 · update · 2026-12-14 22:58
Resolves: TX1 = held
Observed: tests/test_take_export.py passes. Clean takes export on both clocks, from the take_events producer and from the real `start --timeline` / `do click` / `take end` commands. Each of the 28 single faults refuses and leaves no output directory, and the inputs are unchanged. A write failure removes the partial directory. The interrupted action survives as attempted_action and as action_end status interrupted. The rows pass the DemoGeek session and gesture rules mirrored in the test.
Inferred: Projection is enough; the export synthesized no timestamp or effect. The DemoGeek enum gap (do_interrupted and the wait kinds) is real and is handled by lowering or omitting those rows.
Changes: python/jevdual/take_export.py, docs/take-export.md
Next: the parent wires the CLI. Open questions: whether an empty pointer-gestures.jsonl should be omitted or refused for DemoGeek, and whether the Rust parsers should run on a fixture export.

## TXS1 · summary · 2026-12-14 22:58
Established: a closed take exports as four 0600 files in a fresh 0700 directory, bound by SHA-256 to the supplied media, CaptureRecord and Frames bytes. The DemoGeek rules mirrored in the test accept it.
Uncertain: the DemoGeek Rust parsers were not run on an export; a take with no gestures exports an empty gestures file, which DemoGeek rejects.
Decision: hand the API to the parent for CLI integration; the consumer decides what an empty gestures file means.
Refs: tests/test_take_export.py, docs/take-export.md
