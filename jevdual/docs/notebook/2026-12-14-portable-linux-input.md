# Disposable Linux holder input checks

## FWLI1 · prediction · 2026-12-14 23:22
Hypothesis: A fresh Footwork CLI session can retain a live pinned CUA browser holder, exclusive desktop reservation and exact web-area identity on an already-open disposable local Chromium profile.
Test: In the same detached Ubuntu setup as cb6c516e, initialize AT-SPI and a private Xvfb session. Use the coordinated CLI start, a local action with --no-judge and done --no-judge. Inspect only bounded state, holder and exit evidence.
Predicts: The session pins the exact active XID, fresh fixture URL, original profile and filmed scene, with an owned holder and reservation. No external service is called.
Against: A refused start, missing holder, unowned process, stale scene, duplicate navigation, unavailable runtime package or unverified cleanup.
Refs: docs/experiments/portable-linux-input-v1.md, docs/filmed-scroll.md

## FWLI2 · prediction · 2026-12-14 23:22
Hypothesis: One filmed 400 CSS pixel scroll over the visible Filters anchor can reveal Closed inside only that panel and preserve the sticky header and page location.
Test: Use a fresh coordinated holder session on panel_filter, require a complete measured wheel timeline and stable panel state, then a fresh, fully exposed target and one confirmed Closed click. Read the fixture independently.
Predicts: Every wheel delta has measured progress, the pointer stays on the anchor through settle, and one filter effect exposes exactly the expected eight rows.
Against: Unavailable route, incomplete wheel proof, page or unrelated scroller movement, clipped target, stale anchor, repeated effect or disagreement between holder and app.
Refs: docs/experiments/portable-linux-input-v1.md, python/jevdual/filmed_scroll.py

## FWLI3 · prediction · 2026-12-14 23:22
Hypothesis: A single focused local Name field can accept one profiled type request with exact burst and final text readback on Linux.
Test: On a separate fresh multi_field profile click Name once then issue one coordinated type request. Check the independent field snapshot, strictly increasing prefixes, unchanged sibling, no save and complete holder acknowledgement.
Predicts: Exact intended final text and caret, no duplicate or unrelated edits, all bursts acknowledged and verified.
Against: Unfocused recipient, partial or repeated input, missing verification, changed sibling, save action or a falsely reported exact result.
Refs: docs/experiments/portable-linux-input-v1.md, python/jevdual/typed_input.py

## FWLI4 · prediction · 2026-12-14 23:24
Revises: FWLI2
Hypothesis: The fixture Filters button is sticky, and filmed_scroll rejects sticky ancestors below the scroller. The initial All orders row is an ordinary movable descendant of the same container and can qualify independently.
Test: Keep the registered sticky arm. Add the separate fresh row arm before either runs. Require identical measured delivery, stable scroller, no viewport change, stationary pointer, full Closed exposure and single confirmed filter effect on a qualifying arm.
Predicts: The sticky arm refuses before input. The ordinary row can reveal the target under the existing guards while the initial screen point remains inside the panel.
Against: A sticky delivery, page movement, moved pointer, rejected or partial ordinary-row workflow, or failure to verify the final exact filter.
Refs: evals/film_battery/style.css, python/jevdual/filmed_scroll.py, docs/experiments/portable-linux-input-v1.md
