# Exact macOS focus before addressed CUA text and selection

## CMF1 · prediction · 2026-12-15 10:05
Hypothesis: On edge1 the background text guard can synthesize into the host responder after a failed focus request. The targeted Command-A routes can accept the field's AXFocused bit even when the application reports a different recipient. An exact application-focused AX element check at the dispatch boundary can prevent both paths, including a web field that reaches an AX fallback.
Test: Trace the pinned driver's token resolution, AX mutation and keyboard paths. Run offline Rust regressions with simulated focus errors, mismatched and matching recipients, loss around dispatch and possible previous writes. Check the selection and text error contracts in both modes, other key and untargeted controls, the pinned SDK seam and deterministic archive replay. No live inputs or application access.
Predicts: The edge1 background guard reaches a fake sender with unconfirmed focus. With the change only confirmed targets reach it. A refusal before any input carries target_focus_unconfirmed and an explicit zero count. A possible earlier write cannot lead to replay or a zero-dispatch claim. Replaying from the historical base yields the pinned bytes without Linux or binding changes.
Against: Edge1 already blocks the simulated mismatch, an addressed route still dispatches on weak or absent evidence, an exact positive control cannot send, a possible write gets a zero-dispatch result or another attempt, or the archived sources cannot be rebuilt exactly.
Refs: a4ae20dd, vendor/cua-driver/patches/foreground-text-focus.patch, scripts/cua_source_chain.py, tests/contract/test_cua_driver_seams.py, tests/test_cua_source_chain.py.

## CMFU1 · update · 2026-12-15 10:08
Observed: With only the background regression tests changed in a private extraction of edge1, each simulated sender ran once, including on a failed setter and mismatched focus. Source inspection found an earlier AXSelectedText write, a second synthesis of the tail on some partial reads, and a space and backspace after a successful document write. The real focus_element helper also masks AX setter errors.
Inferred: Changing only the initial CGEvent focus helper leaves other ways to send to a different responder or to report a no-send after an earlier mutation.
Next: Guard the addressed AX and selection paths, choose a single insertion route before any write, and stop on focus loss between key pairs. Distinguish a stop after possible input from the first pre-dispatch refusal.
Refs: 4b73cb80, background_text_mismatched_focus_emits_no_text, background_text_focus_error_emits_no_text, platform-macos/src/tools/type_text.rs, platform-macos/src/document_edit.rs, platform-macos/src/input/ax_actions.rs.
