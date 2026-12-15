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

## CMFU2 · update · 2026-12-15 10:30
Resolves: CMF1 = held
Observed: At 629eb3cb both edge1 regressions stopped before the simulated sender. Matching focus allowed delivery. A private probe of the archived paced and batched loops with fake AX and event calls stopped on lost focus, completed the open pair and never resumed. A later event construction failure also produced uncertainty. All 68 selected macOS and 49 token and snapshot Rust tests passed offline. Replaying from focus1 matched the pinned bytes. Only four macOS files changed from edge1. All 83 SDK seam, callback, chain, build and notebook tests passed with the privately built arm64 wheel. An in-memory SDK channel preserved the structured error, absent action and explicit zero or omitted count in six synthetic responses.
Inferred: Strict recipient equality gates both the AX write and the start of each addressed key pair. Command-A uses the same equality check even when the control reports its own focus. The SDK can add recovery advice without changing this evidence.
Next: Hand off the build and per-call proof to the Python integration. Preserve any earlier selection when classifying an insertion refusal.
Refs: ac104f56, 629eb3cb, addressed_ax_write_cannot_fall_through_to_synthesis, addressed_text_stops_before_the_next_pair_without_claiming_zero_after_a_post, event_construction_failure_after_a_post_is_uncertain, select_all_uses_the_posted_command_chord, tests/contract/test_cua_driver_seams.py, tests/test_cua_driver_build.py, vendor/cua-driver/patches/addressed-text-focus.json. Private macOS arm64 wheel SHA256 1bc90c41bd0973fc418f10a3fa7c5362db82bedf3d677fb2da83770aa4302103.

## CMFS1 · summary · 2026-12-15 10:30
Established: The narrow prediction held against a failing edge1 control. The focus2 driver distinguishes a focus refusal before input from a possible prior write, retains observed partial delivery and removes addressed replay. Document targets use checked synthesis subject to its budget to avoid an implicit space and backspace after an AX write.
Uncertain: No live app, desktop or device was used. AX equality and posting remain separate operations. The offline tests cannot establish renderer acceptance, app-specific timing, persistence or the destination of a live iframe edit.
Decision: Pin edge1.focus2 and hand off primary installation and integration separately. A zero count applies to one call only. Keep the existing unsafe Electron refusal.
Refs: 4b73cb80, ac104f56, 629eb3cb, vendor/cua-driver/PROVENANCE.md, scripts/cua_source_chain.py.
