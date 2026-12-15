# Deterministic scratch applications for filmed workflows

## FWBT1 · prediction · 2026-12-14 21:58
Question: Can two distinct local layouts present the registered tasks at repeatable starting positions, including a genuinely below-fold filter in a recycled list?
Hypothesis: A sticky heading, fixed row geometry and a bounded reusable row pool will let a wheel reveal Closed while the document stays fixed. Fresh navigation and independent resets can reproduce each start and expose exact named targets in Chromium.
Test: Drive loopback-only scratch apps from a disposable headless Chromium project fixture. Check the initial viewport, sticky header, recycled element identity, wheel isolation, fresh target observations, exact field entry, navigation, named results and reset across layouts and viewport sizes. Repeat from a clean state.
Predicts: Open is fully visible at reset. Closed starts wholly below the panel fold, becomes fully visible by an inner wheel, and selects only the eight closed orders. Reset restores the initial geometry, empty history and records. The other registered tasks expose actionable controls without hidden setup.
Against: Closed starts visible, the outer page scrolls with the panel, a recycled item still acts on its previous identity, a fresh read cannot locate the intended control, or the next repetition inherits an effect.
Refs: docs/experiments/film-comprehension-v1.md, evals/film_study/scenarios.json (study lead's read-only draft), tests/test_round3_browser_cdp.py

## FWBT2 · prediction · 2026-12-14 21:58
Question: Can effect checks for the ten workflows distinguish a good final screen from duplicate, stale or out-of-order work independently of an input driver's success claim?
Hypothesis: An ordered history of semantic changes paired with actual rendered state and reopened disposable artifacts can reject the same final screen reached by wrong or duplicate effects. File, app-switch and recorder stand-ins can make their limited scope explicit.
Test: Exercise each workflow through the UI. Contrast positive evidence with repeated and reordered actions, wrong values and targets, invalid resets, stale reads, hidden results, mismatched on-disk data, and a failed recorder start. Verify an independently readable document, an exact single CSV and a playable test clip, and inspect loopback isolation and cleanup.
Predicts: Correct single effects qualify in the fixture scope, even across clean repeats. Missing, reordered or duplicate effects, wrong data, artifacts from a failed start, or evidence from another setup do not. A browser stand-in supplies no claim about native behavior or capture quality.
Against: A positive workflow is unverifiable in scope, an ambiguous or duplicate effect qualifies, the oracle relies on driver success, or any fixture reads unrelated data or mutates beyond its disposable workspace.
Refs: docs/experiments/film-comprehension-v1.md, docs/rubric-verdict-ledger.md

## FWBTU1 · update · 2026-12-14 22:10
Resolves: FWBT1 = failed
Observed: In the first Harbor visible_filter attempt Chromium rendered and hit Open and the list changed to the four expected rows. The independent check rejected it. Every rounded toolbar and navigation button reported invisible while the plain result text passed.
Inferred: The corner probes can land outside a rounded border even when the whole control is on screen.
Next: FWBT3. Check edges away from the rounded corners and contrast clipped rows with fully exposed ones.
Refs: tests/test_film_battery_browser.py::test_scenario, evals/film_battery/app.js bounds

## FWBT3 · prediction · 2026-12-14 22:10
Revises: FWBT1
Hypothesis: Using the midpoint of each edge and the center for hit testing, together with viewport containment, can tell a clipped recycled button apart from a rounded but fully visible one.
Test: In disposable Chromium check Open, then scroll enough to partially expose Closed, then fully expose it. Reobserve and click through the actual browser bridge. Repeat the two-layout route from a new URL three times.
Predicts: Open and the fully exposed Closed are measured visible, a clipped Closed is rejected, and filter selection, geometry isolation and repeatability hold in each layout.
Against: A clipped row qualifies, a visible button cannot be acted on, or the repeated setup, row identity, selected rows, sticky position or page offset drift.
Refs: tests/test_film_battery_browser.py

## FWBTU2 · update · 2026-12-14 22:10
Resolves: FWBT2 = failed
Observed: Both Chromium layouts produced one saved two-line note, but each single multiline insertion emitted three input notifications carrying the identical final value. The ordered edit check rejected them. The menu and map attempts also reached their intended semantic state but failed visibility. Both synthetic clips played from the disposable library.
Inferred: Counting every rich editor notification as a separate changed value conflates unchanged observations with duplicate effects. The menu and map probes share the corner geometry failure in FWBTU1.
Next: FWBT4 alongside the visibility change in FWBT3.
Refs: tests/test_film_battery_browser.py::test_scenario, evals/film_battery/oracle.py

## FWBT4 · prediction · 2026-12-14 22:10
Revises: FWBT2
Hypothesis: Recording a rich editor notification only when its exact text changes, while retaining every save and the ordered edits of other fields, separates a single multiline insert from duplicate effects.
Test: Rerun both layouts through real Chromium input and the revised visibility probe. Include multiline insertion and separate line edits, repeated saves, duplicate filters, reversed fields, wrong content, hidden results, artifact tampering, stale evidence and reset isolation.
Predicts: A correct single note is verified after a fresh file read. Duplicate and reordered effects still fail. The ten final screens and their changes are distinguishable in the stated scratch scopes.
Against: A legitimate edit or any positive workflow still fails, a duplicate write, wrong or missing effect qualifies, or the recording, native scope or driver result is inferred from app evidence.
Refs: tests/test_film_battery_browser.py, tests/test_film_battery.py

## FWBTU3 · update · 2026-12-14 22:12
Resolves: FWBT3 = failed
Observed: The revised probe fixed Open, the preview and the map. A partially clipped Closed was rejected and a subsequent read saw it fully visible. Both wheel and browser bridge selection returned eight correct rows, but every panel verdict failed its revealed check with the page and sticky header fixed.
Inferred: The check combines a transient scroll callback's observation with the settled result. Those two readings need to be inspected separately.
Next: FWBT5.
Refs: tests/test_film_battery_browser.py::test_scenario, test_combined_workflow_recycles_rows_and_resets, test_footwork_observes_and_activates_fresh_filter

## FWBTU4 · update · 2026-12-14 22:12
Resolves: FWBT4 = failed
Observed: The document, menu and map checks now pass in both apps. The panel exception remains a false negative for a valid single effect.
Next: Keep the multiline observer and rerun all positive and negative cases after FWBT5.
Refs: tests/test_film_battery_browser.py::test_scenario

## FWBT5 · prediction · 2026-12-14 22:12
Revises: FWBT3
Hypothesis: A recycled row may not yet hit-test during its scroll callback. Checking exposure at selection and at the final result, together with the preceding scroll history and unchanged page, will distinguish a settled selection from a clipped one.
Test: Inspect the callback, selection and settled geometry separately. Exercise both wheel and Footwork bridge routes, including a deliberately clipped activation. Re-run both apps, the repeated navigation route and FWBT4's negative controls.
Predicts: The callback can report a false hit test even when the click-time and result checks are positive. Deferring the exposure requirement to selection admits the observed successful actions and rejects clipped, stale, wrong, reordered and duplicate effects.
Against: The failure has another cause, the clipped selection is accepted, the exposure check misses a fully visible row, or any of the other positive or negative controls is wrong.
Refs: evals/film_battery/app.js, evals/film_battery/oracle.py, tests/test_film_battery_browser.py

## FWBTU5 · update · 2026-12-14 22:14
Resolves: FWBT5 = failed
Observed: Callback exposure was false on a successful wheel attempt whose later sample and selection both read true. Both full routes then passed three clean repetitions. The bridge test waited only for positive displacement, dispatched before a positive exposure reading and recorded exposure false at selection, true after settling.
Inferred: Displacement alone is too weak a gate for that test. Without a settled hit test it cannot distinguish a transient scroll overlay from the expected result.
Next: FWBT6. Preserve selection-time checks, leave room for a persistent scrollbar and require positive exposure before the bridge reobserves.
Refs: tests/test_film_battery_browser.py::test_footwork_observes_and_activates_fresh_filter, test_combined_workflow_recycles_rows_and_resets

## FWBT6 · prediction · 2026-12-14 22:14
Revises: FWBT5
Hypothesis: Giving the filter buttons a clear right margin and waiting for a fully exposed Closed before reacquiring its semantic identity is sufficient for the project bridge and raw wheel paths, including the two-layout route.
Test: Run the positive scenarios, explicit clipped activation, duplicate effects, reversed field order, wrong values, stale or corrupted artifacts and resets. Verify that an old reused DOM identity cannot qualify as a fresh target, and check both the bridge's response and the independently reopened result.
Predicts: The positive routes reach their expected result. A clipped, out-of-order or stale request does not earn the verdict and repeated saves still fail.
Against: The settled positive control is rejected, the wrong row is activated, or any incomplete, hidden, stale or duplicated evidence qualifies.
Refs: tests/test_film_battery_browser.py, tests/test_film_battery.py

## FWBTU6 · update · 2026-12-14 22:17
Resolves: FWBT6 = held
Observed: All ten tasks passed on Harbor and Folio. The combined route on each layout reproduced its setup across three fresh attempts. Footwork's CDP bridge activated Open and the reacquired Closed and refused the stale identity of the slot now showing Closed. Clipped, duplicated, reordered and tampered cases failed the effect checks even with an apparently correct visible result.
Inferred: In these local controls the new checks distinguish target availability from displacement and correct effects from dispatch. The evidence does not qualify a desktop, native recipient, external recorder or real pointer.
Next: Check the CLI, frozen setup and recording handoff boundary.
Refs: tests/test_film_battery_browser.py::test_recycled_button_rejects_old_footwork_identity, test_combined_workflow_recycles_rows_and_resets, test_scenario, test_changed_artifact_overrides_successful_screen, tests/test_film_battery.py

## FWBT7 · prediction · 2026-12-14 22:17
Question: Can a recorder use a standalone process and anonymous setup bytes to match repeated starts while keeping app-local pointer and timing observations separate from the application effect?
Hypothesis: A canonical setup without per-attempt identity or clocks can be exported verbatim with a reproducible digest. Bounded page-only pointer observations and timestamps can be retained without qualifying unaudited recordings or making fresh repeated setups differ.
Test: Drive a launched CLI process from disposable Chromium, export a setup and an effect, compare setup bytes across reset, verify scope, independent gesture history and cleanup on process termination. Check invalid control URLs, page reload, mismatched viewport, dropped or duplicated observations, direct per-key multiline entry and the named results on compact and wide viewports.
Predicts: Matching starts have identical setup hashes and distinct evidence IDs. The gesture record reflects delivered page events, remains bounded and never supplies a missing effect. Old URLs and reloads cannot continue an attempt. Normal shutdown retires the scratch files.
Against: A reset or pointer motion changes the setup hash, evidence can be reused after a reload, malformed requests or page events can create a verified outcome without the required changes, or a normal exit leaks the owned scratch directory.
Refs: evals/film_battery/__main__.py, evals/film_battery/server.py, tests/test_film_battery_browser.py

## FWBTU7 · update · 2026-12-14 22:19
Observed: The CLI exported identical setup bytes after reset, rejected reloads and retired its scratch folder on SIGTERM. The panel pointer samples and action guards passed. A direct Enter key while entering the document character by character exposed two trailing line breaks transiently, followed by one line separator and the next letter. The saved note was exact but prefix validation rejected that intermediate observation.
Inferred: Chromium's temporary empty paragraph is contributing one placeholder break to the editable element's innerText.
Next: FWBT8. Restrict any adjustment to the intermediate paragraph notification. Never trim the saved content.
Refs: tests/test_film_battery_browser.py::test_document_typed_with_enter_and_per_key_changes, test_standalone_cli_setup_reset_and_shutdown

## FWBT8 · prediction · 2026-12-14 22:19
Hypothesis: Recognizing Chromium's empty paragraph placeholder only during an Enter event will admit the single progressive edit without hiding an intentional extra blank line.
Test: Inspect the paragraph DOM immediately after Enter and run character-by-character, whole-note, two-insertion and extra-blank-line cases. Verify the exact stored and rendered strings in each.
Predicts: The paragraph ends with a sole placeholder break. All three intended entry methods produce a passing two-line artifact. An extra blank line or second save remains disqualifying.
Against: The intermediate paragraph lacks that structure, an intended entry still fails, or the saved note is normalized and the wrong line count passes.
Refs: tests/test_film_battery_browser.py, evals/film_battery/app.js

## FWBTU8 · update · 2026-12-14 22:20
Resolves: FWBT8 = held
Observed: Enter ended in an empty div with a single break. A check confined to the intermediate insertParagraph event admitted the one-call, two-call and character-by-character positive paths. The extra paragraph stayed present in both rendered and reopened text and failed verification. No file normalization was needed.
Next: Keep the exact artifact check and verify the operator protocol.
Refs: tests/test_film_battery_browser.py::test_document_typed_with_enter_and_per_key_changes, test_two_line_edit_and_wrong_exact_text, test_repeat_effect_rejected_even_when_last_result_looks_right

## FWBT9 · prediction · 2026-12-14 22:20
Question: Can the recording handoff present exact targets and supply optional native scratch materials without treating a file or a successful command as proof of a desktop action?
Hypothesis: Disposable inputs and fixed output names allow independent byte checks for CSV export and an invoice transfer. A separate protocol can require native receipts, focus history, decoded media and recorder state even if all file checks pass.
Test: Exercise the CLI and optional handoff with fixture bytes only. Test absent, changed, duplicate and linked files and verify cleanup. Run the full headless suite with the operator catalog checked against the study lead's file. No system save dialog, app switch, microphone, desktop capture or live data.
Predicts: Only the specific expected scratch bytes pass artifact checks. Critical extra evidence stays unassessed. The CLI lists the ten IDs and both layouts expose the intended targets, including the named fields and controls.
Against: An invalid artifact passes, any file-only check indicates native or capture success, the fixture leaks outside its temporary directory, or the controls do not match the stated targets.
Refs: evals/film_battery/, tests/test_film_battery.py, tests/test_film_battery_browser.py

## FWBTU9 · update · 2026-12-14 22:25
Resolves: FWBT7 = held
Observed: The standalone process exported setup bytes whose hash matched its evidence, reused the same bytes after reset with a distinct attempt ID, refused reload and removed its workspaces on termination. Browser pointer and wheel samples stayed separate from effect checks. A truncated batch reported its drops and could not supply a missing filter event.
Inferred: The setup and result records can be collected without a second controller on the bound browser tab. In-page pointer positions provide no timing correspondence with an external recording.
Next: Keep the recording scope explicit in the handoff.
Refs: 6e4decb5, tests/test_film_battery_browser.py::test_standalone_cli_setup_reset_and_shutdown, tests/test_film_battery.py::test_pointer_is_bounded_and_never_replaces_an_effect

## FWBTU10 · update · 2026-12-14 22:25
Resolves: FWBT9 = held
Observed: The public catalog matched the study lead's operator definition digest. The disposable Chromium tests observed named controls in the accessibility tree, two layouts and correct final outcomes for all ten tasks. Hand-off artifact checks rejected missing, changed, duplicated and linked files. Matching bytes left both native action and capture unassessed.
Next: Hand off the loopback interface and the isolated native rehearsal protocol.
Refs: 6e4decb5, evals/film_battery/README.md, tests/test_film_battery.py::test_registered_inventory_and_cli, test_handoff_exact_bytes_no_claim_of_native_action, tests/test_film_battery_browser.py::test_scenario

## FWBTS1 · summary · 2026-12-14 22:25
Established: The two deterministic local layouts and their effect checks are ready for development recording. A real Footwork browser bridge can reobserve and activate the two filter paths in disposable Chromium. The checks preserve visible results, ordered application changes and separately reopened scratch data across clean repeats. The failed predictions identified rounded-edge hit testing, intermediate editable text notifications and premature selection while scrolling.
Uncertain: No native dialog, cross-process switch, external source fault, desktop pointer, synchronized recording, DemoGeek import or viewer outcome was measured. The synthetic clip is a playable local test source. Page events cannot prove presentation quality or absence of input to unrelated applications.
Decision: Close the fixture package and hand off the recording protocol. Preserve failed attempts separately, freeze matched setups and collect native and recording evidence only on authorized isolated surfaces.
Refs: 74db4189, 15503c64, f7a7cef8, 51ade2e8, f7cdeab1, 115e1298, 8e588eb7, 6e4decb5, docs/experiments/film-comprehension-v1.md, evals/film_battery/README.md
