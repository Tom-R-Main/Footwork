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
