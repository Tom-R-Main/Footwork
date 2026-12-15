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
