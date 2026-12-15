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
