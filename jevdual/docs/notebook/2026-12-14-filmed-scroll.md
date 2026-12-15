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

## FWSCRU2 · update · 2026-12-14 22:08
Resolves: FWSCR1 = held
Observed: With JEVDUAL_BROWSER_TESTS=1 the six focused browser, holder and filmed modules passed all 345 tests. The Chrome fixture logged exactly the acknowledged wheel deltas, with the chosen panel moving and its sibling and page holding still. The real local holder socket carried a no-input preflight followed by an observed panel movement. The stale pin, changed recipient, editable field and missing reservation checks withheld input. A blocked wheel, changed geometry, competing client or lost acknowledgement stopped the burst after one event.
Inferred: The isolated world can bind the recipient across the pointer approach and measure wheel effects on this fixture. Acknowledgement alone does not establish movement. The profile interval is a lower bound because each step waits for an observation.
Next: Keep the opt-in boundary and evaluate captured footage independently.
Refs: 29718d86, 7c834c8e, d1017066. Tests in tests/test_filmed_scroll.py, tests/test_browser_session_holder.py, tests/test_filmed_page_pointer.py, tests/test_filmed_session.py, tests/test_browser_target.py and tests/test_round3_browser_cdp.py.

## FWSCRS1 · summary · 2026-12-14 22:08
Established: The browser bridge offers a read-only preflight and profiled wheel delivery through the owned Chrome holder. The timeline distinguishes measured movement, a boundary, withheld input, interrupted delivery and uncertainty. The legacy filmed route still refuses.
Uncertain: The headless fixture supplies focus, target location, native window and pointer readings and client inventory. Native desktop appearance and arbitrary page interception between measurements remain unqualified. No recorded frames were evaluated.
Decision: Hand off the bridge, holder and wheel evidence to the session integrator. Keep the default unchanged and require fresh checks for every command.
Refs: FWSCRU1, FWSCRU2, d1017066, docs/filmed-scroll.md.
