# Guarded filmed Chrome scrolling

## FWSCR1 · prediction · 2026-12-14 21:49
Question: Can a profiled, filmed browser session scroll a visible nested panel by wheel input while retaining the browser holder's ownership and uncertainty guarantees?
Hypothesis: A fresh isolated-world hit test at the observed anchor, a pinned page and process, stable scroller identity and bounds, and readback after each bounded wheel delta will move only the intended scroll container and stop on drift. The default filmed route remains closed.
Test: Exercise the bridge and holder protocol in tests/test_filmed_scroll.py, including missing ownership, competing client, stale target, changed geometry, no progress and lost delivery. Send bounded CDP wheel input to disposable local headless Chromium with nested panels, a sibling and editable field, using synthetic desktop scene and pointer readings. Check the existing browser, filmed pointer and holder tests.
Predicts: In the positive case the selected panel moves in the requested direction, the page and sibling stay fixed, and acknowledged movement has an ordered, JSON-safe event record. An unsafe first point or invalid pin sends no wheel event. A mid-scroll change or lost reply stops the burst with partial or unknown evidence and no automatic retry.
Against: A neighboring panel or editable value changes in the positive control, stale admission sends input, a partial or unknown result is called complete or unsent, or the legacy filmed refusal changes.
Refs: jevdual/python/jevdual/browser_driver.py BrowserBridge.act; jevdual/python/jevdual/browser_session_holder.py Holder.handle; jevdual/docs/repo-learning/app-adaptation/REPORT.md step D.

## FWSCRU1 · update · 2026-12-14 21:57
Observed: The disposable headless about:blank document in test_chromium_nested_wheel_and_page_scroll reported visible and unfocused. The first probe refused with wheel_recipient_unsafe. With headless focus explicitly emulated in the fixture, that test and the blocked-wheel and panel-drift controls passed. The terminal runner observed actual Chromium wheel events and offsets.
Inferred: Focus and visibility differ on this host. Keeping the production focus check and simulating only the missing fixture focus exercises real wheel input without claiming native desktop qualification.
Next: Complete bridge, holder and interruption checks for FWSCR1.
Refs: 29718d86; tests/test_filmed_scroll.py headless fixture.
