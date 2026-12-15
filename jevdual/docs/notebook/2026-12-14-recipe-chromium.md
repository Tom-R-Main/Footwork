# Recipe planning, readback and structural inspection in disposable Chromium

## FWRCH1 · prediction · 2026-12-14 23:43
Hypothesis: Session look records a normalized AX value on browser routes, and the generation and target checks in the current recipes leave gaps. A flattened value may falsely confirm a single-line goal. A fresh observation can leave prior do argv usable, while rotating a CUA handle can invalidate a plan for the same pinned page. Duplicate viewport hashes are read as one position.
Test: Reproduce the identified issues in recipe-specific offline tests before changing the code. Require a snapshot-bound do, a stable digest of the full persistent page pin across transient handles, a refusal on changed pins and duplicate readouts, and an unreadable result for a saved lossy browser value.
Predicts: Current recipes fail each new check. Recipe-local guards fix them without additional authority, private data reads or changes to adapters.
Against: Existing checks already enforce the constraints, new plans fail under the product parser, an unpinned tab change passes, or a changed persistent page is accepted.
Refs: python/jevdual/recipes/{observation,plan,verify}.py, python/jevdual/effectors/cdp/snapshot.py _clean, vendor/cua-driver/native-source.tar.gz semantic.rs clean_semantic_text, docs/notebook/2026-12-14-recipe-system.md FWRPS1

## FWRCH2 · prediction · 2026-12-14 23:43
Hypothesis: In a disposable headless browser the ordinary session, inspection and recipe commands can verify an actual URL-driven map zoom and reject stale or ambiguous targets. A focused simulated CUA binding using the pinned writer can independently verify blank lines in real editable fields where saved semantic values cannot. Unsupported probes must stay unqualified.
Test: Run the registered recipe-chromium-v1 matrix against pinned, isolated loopback pages, a real holder and independent fixture reads. Count actual do attempts separately from editing diagnostics.
Predicts: A map zoom survives layout and label changes. No-op and stale controls stay negative. The exact independent checks distinguish preserved and collapsed blank lines. Readout and pan lack selectors on the direct adapter.
Against: No successful real zoom, incorrect readback, inspection dispatch or leak, any stale or wrong target movement, an unsupported operation counted as delivered, or a false confirmation.
Refs: docs/experiments/recipe-chromium-v1.md, tests/test_typed_input_browser.py, tests/test_surface_inspect_browser.py

## FWRCHU1 · update · 2026-12-14 23:45
Resolves: FWRCH1 = held
Observed: All eight new offline examples failed against the original recipes. In particular the same semantic value was both falsely confirmed and reported as a mismatch depending on the expected line breaks. A rotated tab handle refused even with the same pin. The ordinary parser received no snapshot, and misleading labels and duplicate URL viewport claims planned actions. All 64 recipe tests and the focused linter passed after the change.
Inferred: The saved browser value cannot settle exact readback. The prior synthetic exact examples supplied verbatim values unavailable on the actual browser routes. Those positive unit cases now use native observations. An independent reader can still test the exact comparison.
Next: Run FWRCH2 against the corrected recipes and keep independent readback separate from session confirmation.
Refs: 3042ac31, 56bcb3c8, tests/test_recipes.py

## FWRCHU2 · update · 2026-12-14 23:47
Observed: The first development run stopped in the inspection fixture at the initial look with exit 7. The local page had rendered, the exact catalogue pin resolved and the holder served one prepare, bind and snapshot. No do ran.
Inferred: The CDP observation constructs the menu from frame.url alone. The separate structural observer adds frame.urlFragment. The page uses a URL hash, so the menu may disagree with the catalogue.
Next: FWRCH3. Preserve exact pin comparison and test before any change.
Refs: 56bcb3c8, tests/test_recipes_browser.py test_recipe_inspection

## FWRCH3 · prediction · 2026-12-14 23:47
Hypothesis: Page.getFrameTree splits the fragment from the page URL used by the target catalogue. Omitting that component prevents a hash-based map from passing ordinary look. A URL change during collection would currently miss the loader-only comparison.
Test: Check the actual frame keys and bounded reason for the failed look, then simulate CDP frame reads with a stable fragment and with a fragment change under one loader before any fix. Check the normal browser suite and repeat the disposable workflows.
Predicts: The separated URL with its fragment matches the pin and the shorter value does not. The original snapshot omits the fragment or misses drift. Preserving the whole URL on a stable read and refusing when it changes gives fresh exact observations with unchanged identity guards.
Against: Fragment already present, failure unrelated to the exact URL, an accepted mid-read URL change or inability to reach a fresh recipe plan.
Refs: python/jevdual/effectors/cdp/operations.py _snapshot, python/jevdual/surface_inspect_browser.py _document, python/jevdual/browser_target.py _resolve

## FWRCHU3 · update · 2026-12-14 23:49
Resolves: FWRCH3 = held
Observed: The headless page returned a separate fragment which exactly completed the catalogue URL. The failed lookup reported the catalogue mismatch. Both initial simulated CLI look cases failed before the change. Afterward the stable and changed-fragment scenarios and nearby offline CDP tests passed. Inspection, both zoom layouts, the inert button and the stale-command control passed in development. A planning-only case exposed an absent optional action log in the test helper. The direct editor attempt then recorded unknown holder delivery instead of a qualified refusal.
Inferred: A loader does not identify a hash state. Compare URL components too. An absence of action log before any action is normal and can count as no actions only alongside the independent event check.
Next: FWRCH4. Keep the direct text operation unqualified and do not repeat an uncertain attempt on the same page.
Refs: 68cb5a58, tests/test_session_scenarios.py test_cdp_look_preserves_map_fragment_and_refuses_mid_snapshot_drift, tests/test_recipes_browser.py test_recipe_direct_editor

## FWRCH4 · prediction · 2026-12-14 23:49
Hypothesis: The holder's reply_to_wire converts a refusal through dataclasses.asdict, which attempts to copy immutable MappingProxyType details from both browser adapters. This loses the typed pre-send refusal and the caller must then report delivery unknown.
Test: With the actual CDP refusal and CUA adapter translation, compare holder wire round trips on immutable details including nested structure. Exercise the real socket in a fresh headless unsupported text trial. Retain unknown handling for actual lost responses.
Predicts: The current serialization raises TypeError before encoding. Projecting fields through the existing plain-JSON mapping conversion preserves code, details and dispatched=false. The fresh unsupported text action makes no page input and records the typed refusal.
Against: An original successful round trip, evidence of a sent action, rewritten refusal, loss classified as a definite refusal, or a different holder failure site.
Refs: python/jevdual/browser_session_holder.py reply_to_wire, python/jevdual/effectors/cdp/operations.py _refused, python/jevdual/effectors/cua.py browser_reply

## FWRCHU4 · update · 2026-12-14 23:55
Resolves: FWRCH4 = held
Observed: Both simulated adapter responses came back as browser_holder_response_unknown before the fix. Direct serialization raised TypeError when asdict tried to copy the immutable mapping. Both round trips, the neighboring lost-response cases and the fresh direct text trial passed after changing the projection. The editor trial reported browser_mutation_unqualified with dispatched false and zero page input, even though the plain command exited 0.
Inferred: The refusal had reached the holder correctly. Losing it while encoding the reply created an avoidable unknown outcome. A plain command exit code alone cannot establish delivery.
Next: Use the receipt and independent page state to assess delivery. Retain unknown classification on actual transport loss.
Refs: ed842354, tests/test_session_scenarios.py test_browser_holder_preserves_frozen_typed_refusals, tests/test_browser_session_holder.py, results/recipe-chromium-v1-20261214/summary.json

## FWRCHU5 · update · 2026-12-14 23:55
Resolves: FWRCH2 = held
Observed: On 6392d6cc both zoom layouts completed through the guarded command, receipt, later observation and verify. The inert button received one click and produced a mismatch. Stale, ambiguous, misleading and duplicate-readout cases made no input. The recycled row lost its old inspection path. The pan and visible-readout recipes could not select the required candidates, and direct typing refused. Both independent focused editor comparisons matched exactly, and the deliberate blank-line removal failed the guarded and independent comparisons. All saved editor values were unreadable for exact verification. Fourteen Chromium cases and 875 neighboring offline tests passed. The redactor changed no receipt files.
Inferred: The two completed workflows qualify the URL zoom only within these synthetic layouts. The other three positive probes establish limitations. Structural visibility confers neither a selector nor input authority. Exact isolated typing evidence and a normalized saved field are distinct.
Next: Preserve the negative cases. Treat a lossless, bounded saved-value proof and any broader adapter qualification as separate work.
Refs: 6392d6cc, 3193baa7, docs/experiments/recipe-chromium-v1.md, results/recipe-chromium-v1-20261214/summary.json

## FWRCHS1 · summary · 2026-12-14 23:55
Established: The local matrix now exercises real session receipts, browser actions and inspection. Recipe argv carries the snapshot ID, stable page scope survives transient handle changes and the holder preserves typed refusal details. The full browser URL is rechecked during observation.
Uncertain: The headless experiment substituted window metadata, client census and root discovery. The editor diagnostic also simulated CUA binding, scene and pointer. No direct browser text route, general map pan, static readout action, desktop application or production workflow was qualified. All predictions held after fixing two unexpected transport defects during development.
Decision: Keep the bundled recipes at candidate status. Publish the bounded run and supported subset. Do not use plain text-mode exit status as an action receipt.
Refs: FWRCHU1, FWRCHU3, FWRCHU4, FWRCHU5, docs/recipes.md, docs/inspect-surface.md
