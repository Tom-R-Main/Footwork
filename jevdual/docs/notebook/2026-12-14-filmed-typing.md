# Guarded phrase typing for filmed browser takes

## FWTP1 · prediction · 2026-12-14 21:53
Question: Can an explicitly profiled take insert the original text incrementally and verify a stable field including a contenteditable editing host without relying on the semantic value preview?
Hypothesis: Grapheme boundaries and word or punctuation gaps can be planned deterministically. A scoped, isolated read of the pinned recipient can establish exact prefix, caret and final structure even when AX loses line breaks or truncates the value.
Test: Check reconstruction and timing across the five profiles with Unicode, preserved whitespace and multiline fixtures. Exercise empty and occupied fields, pre-existing append, structural line breaks and transformed content in offline controls and a disposable local headless Chromium with simulated filmed geometry. Include legacy and sensitive input controls.
Predicts: Every plan rejoins byte for byte and never splits a grapheme. Stable supported fields end with the expected exact structure. Truncation or normalization is never called exact. An unprofiled call retains the existing single insertion and sensitive input never gets a paced plan.
Against: A stable supported field cannot be verified through the owned scope, a cluster splits, readback hides a whitespace or structural difference, or the legacy or sensitive path acquires paced input.
Refs: python/jevdual/browser_driver.py BrowserBridge.act and _filmed_approach, python/jevdual/browser_session_holder.py Holder.handle, tests/test_filmed_page_pointer.py.

## FWTP2 · prediction · 2026-12-14 21:53
Question: Can an interruption in the middle of a sequence keep the original authorization and avoid replay?
Hypothesis: Requiring the same owned page, document, focused editable, caret, prefix and filmed point before each continuation, and distinguishing pre-send failure from uncertainty after a possible send, prevents automatic retries or silent retargeting.
Test: Exercise changed focus, block, caret, node, page, text, ownership, cancellation, guard failures and lost or ambiguous replies around burst boundaries. Count attempted insertions and inspect effect and evidence for delivery status and unintended content.
Predicts: A failed initial guard sends no text. After a possible send, failure stops further input with an explicit incomplete or uncertain result. No raw input fragments or page values are needed in the pacing evidence.
Against: A continuation reaches a changed recipient, input is replayed, a possible send is reported as unsent or confirmed without qualified readback, or private fragments reach pacing evidence.
Refs: python/jevdual/browser_driver.py BrowserEffect and _validate_pin, python/jevdual/effectors/cua.py CuaBrowserOperations, python/jevdual/coordination.py checkpoint.

## FWTP-U1 · update · 2026-12-14 21:56
Observed: A disposable Chrome headless probe using the pinned driver's insertText command kept a leading space inserted together with the next word after ordinary text. In a default rich host, a space at the beginning or end of a line and repeated spaces produced nonbreaking spaces. The pre-wrap and plaintext-only controls preserved them. Newlines produced sibling DIV or P elements with a solitary BR in a new empty block. The pinned semantic wire omits the backend node ID.
Inferred: A plan that ends bursts on a space can manufacture a mismatch on an ordinary rich editor. Exact readback needs explicit block separators and cannot equate nonbreaking and ordinary spaces.
Next: Keep inter-word spaces with the following burst and reject predictable transformations before sending. Re-prove the focused ref through the existing driver and retain the isolated document, node and block identities independently. Exercise those cases in the local headless tests.
Refs: vendor/cua-driver/patches/ref-locate.patch DOM_FILMED_INSERT, vendor/cua-driver/native-source.tar.gz browser/tools.rs semantic_ref_value, tests/test_typed_input_browser.py.

## FWTP-U2 · update · 2026-12-14 22:05
Observed: The first local headless positive control refused target_unfocused on its first inspection after two successful simulated focused-ref locates. No insertion reached the page. The offline bridge, planner and related browser, holder and filmed tests passed.
Next: Separate document focus from field focus on this headless host before attributing the refusal to the structural reader.
Refs: tests/test_typed_input_browser.py test_exact_qualified_readback_in_chromium, tests/test_filmed_typing.py.

## FWTP3 · prediction · 2026-12-14 22:05
Hypothesis: The fresh background headless document lacks window focus even though the editable element is its active element. Simulating only window focus on the disposable test connection should admit that control and preserve all recipient checks.
Test: Inspect document.hasFocus and the active element independently. If needed enable Chrome's focus emulation on the fixture connection only, require real active-element equality and the isolated reader, and exercise the changed-focus negative control.
Predicts: The first element is active and the document initially reports no focus. With emulation the same guard succeeds and moving focus to the sibling still stops subsequent input.
Against: The document is already focused, emulation leaves that refusal unchanged, or the new focus is accepted as the original recipient.
Refs: tests/test_typed_input_browser.py Page.setup and test_changed_recipient_caret_or_structure_stops_real_chromium_input.

## FWTP-U3 · update · 2026-12-14 22:07
Resolves: FWTP3 = held
Observed: The active-element assertion held before test-only emulation, the fixture reported missing document focus, and all six input, textarea and contenteditable positive controls passed after enabling emulation in headless Chrome. Focusing the sibling stopped input after the first burst. The hostile page prototype control also stopped after one burst but its page-world sibling assertion read the forged value.
Inferred: No production focus exception is warranted. The page-world sibling assertion cannot independently establish the sibling's content when the fixture deliberately overrides all input getters.
Next: Read the sibling in the fixture's isolated world and rerun the negative controls. Keep emulation confined to the disposable fixture.
Refs: tests/test_typed_input_browser.py Page.setup and test_changed_recipient_caret_or_structure_stops_real_chromium_input.

## FWTP-U4 · update · 2026-12-14 22:11
Observed: With the independent sibling read, the headless controls passed including the forged getter, actual multiline and long-value readbacks, lost focus, caret movement, changed markup and blocked fields. The offline suite also rejects unsafe or unacknowledged bursts and withholds driver diagnostics on the private route.
Next: Challenge two remaining rich-editor boundaries before closing the package, a leading empty line and a caret moved to a different DOM boundary that has the same textual offset.
Refs: tests/test_typed_input_browser.py, tests/test_filmed_typing.py.

## FWTP4 · prediction · 2026-12-14 22:11
Hypothesis: A leading newline can create two new block nodes in an empty rich host. Physical block continuity alone would reject that first insertion, while testing only the caret's logical end can miss a selection moved from a text node to its parent between bursts.
Test: Exercise leading consecutive empty lines in a real headless plain rich host, an exact append to an existing terminal block, and a same-text caret boundary change between verified reads. Check that the host, document, block and exact full prefix still bind each continuation.
Predicts: A leading newline can change the penultimate node from the host to a fresh empty block. The earlier guard misses an equivalent-offset relocation in the same block. A collapsed caret at an unmodified exact end permits append without a replacement.
Against: The host stays the penultimate node, an equivalent-offset relocation is already rejected, or the stable end cannot support direct append.
Refs: python/jevdual/typed_input.py _compare, python/jevdual/effectors/typed_input.py _CHECK_FIELD, tests/test_typed_input_browser.py.

## FWTP-U5 · update · 2026-12-14 22:16
Resolves: FWTP4 = held
Observed: The first leading-LF control stopped after Chromium created two empty DIVs. The same-offset caret move went undetected and the ordinary append control passed. After a25d57c8's checks, the leading-empty-lines control finishes exactly, the caret move stops before a second insertion, and appending to the unchanged terminal paragraph still preserves the prefix.
Inferred: The first LF in a bare empty host needs a specific block transition. A path to the anchor and its offset distinguish equivalent text positions across a pause.
Next: Keep the first-LF allowance restricted to an independently verified single-LF prefix in the original editing host.
Refs: tests/test_typed_input_browser.py test_leading_empty_lines_are_structural, test_same_offset_different_caret_boundary_cannot_resume, test_occupied_terminal_block_supports_exact_append_only_at_end.

## FWTP-U6 · update · 2026-12-14 22:16
Resolves: FWTP1 = held
Observed: The planner on 6e61bb09 preserved the tested Unicode clusters and strings in every profile. On the tree committed as a25d57c8 the real holder socket and isolated reader verified the pinned insert function in disposable Chrome, including input, textarea, simple rich and plaintext-only hosts, direct append, blank lines, terminal spaces and a value beyond the menu preview limit. Predictable transformations and unsupported fields sent no text. Legacy and explicitly private cases made a single plain call without planning.
Inferred: Exact full-prefix comparison avoids treating an AX preview or whitespace-equivalent value as proof. Headless focus emulation was confined to the fixture. The desktop binding, actual pointer and real CUA action-result publication have not been qualified live.
Next: Integrate the named profile and private flag at the session boundary, preserving the exact result separately from preview comparisons.
Refs: tests/test_typed_input.py, tests/test_filmed_typing.py, tests/test_typed_input_browser.py, docs/filmed-typing.md.

## FWTP-U7 · update · 2026-12-14 22:16
Resolves: FWTP2 = held
Observed: The focused interruption and ownership controls stopped on lost replies, incomplete counts, stale or blocked recipients, changed caret or block, a lost reservation, a competing client and cancellation. A certified refusal after an earlier verified burst remained partial. The ambiguous first-send controls reported uncertainty with no replay, and private driver diagnostic fragments did not enter the effect.
Inferred: The driver's existing same-turn focus and point check plus the bracketing reads protect the tested boundaries. They cannot rule out a transient change during the driver call or guarantee against later application mutations.
Next: Carry the text-free progress and interruption latch through session persistence. Withhold partial private observations as well as whole input values.
Refs: a25d57c8, tests/test_filmed_typing.py test_no_replay_after_ambiguous_delivery_and_no_raw_diagnostics, test_cancel_during_pause_preserves_only_verified_prefix_counts, test_private_insertion_never_retains_a_partial_secret_or_driver_advice.

## FWTP-S1 · summary · 2026-12-14 22:16
Established: The tree at a25d57c8 passed 980 offline planner, bridge, browser, filmed, session, notebook and contract checks and 22 isolated headless cases. The source and test paths pass Ruff and git diff checks. The lock check accepts the existing wcwidth version as a direct grapheme dependency. The predictions held within a bounded set of editors and explicit failure cases. The leading-LF and equivalent-caret controls first exposed real gaps, and an initial headless refusal and a forged test getter both required fixing the fixture.
Uncertain: No real desktop input, account, external service, native phrase route or headed take was exercised. The extra reader brackets CUA dispatch. It makes no durable application or process-death recovery claim.
Decision: Hand off the profiled browser implementation, the private single-insert flag and the text-free receipt contract for integration. Leave native delivery and the session, CLI and filmed profile definition to their owners.
Refs: 43bad851, 6e61bb09, a25d57c8, docs/filmed-typing.md, tests/test_filmed_typing.py, tests/test_typed_input_browser.py.
