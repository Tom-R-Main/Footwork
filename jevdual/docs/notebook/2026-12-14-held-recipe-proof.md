# Exact recipe checks through an owned holder

## FWHRP1 · prediction · 2026-12-14 23:59
Hypothesis: A plan-specific observation in the holder can verify a guarded write without exposing an arbitrary field reader. Bind one immutable first-party plan to a session, pinned page, document, original element, fresh ref and actual command input digest. Consume the comparison once. Browser semantic normalization and ordinary authority need not change.
Test: Check tampered plan, journal and session records, wrong input and wrong ref, another owner or document, secret and private scope, replacement, intervening or missing dispatch and replay. Test exact, changed and dropped blank lines in real scratch controls using the existing pinned vendor writer behind a simulated CUA binding. Keep direct CDP text unsupported.
Predicts: Only a fresh matching action reaches the fixed comparison. Loss is distinguishable from a verified match. A different input, target, session or stale result cannot get a comparison. No raw observed text leaves the read-only holder call.
Against: Any false confirmation, arbitrary equality probe, replayed proof, broader write or read authority, leaked value, or inability to establish a positive real field comparison.
Refs: docs/experiments/held-recipe-proof-v1.md, tests/test_recipes_browser.py, docs/notebook/2026-12-14-recipe-chromium.md FWRCHS1

## FWHRP2 · prediction · 2026-12-14 23:59
Hypothesis: A unique visible status read twice under the same holder proof can settle zoom without relying on a hash. A distinct labelled pan button can confirm eastward longitude at unchanged zoom and latitude, without routing a missing scroll ref to the page.
Test: Use ordinary guarded commands and real native-button CDP activation on loopback-only Chromium. Compare against independent app counters and drawing state. Reject ambiguous or hidden status, replacement, wrong-way pan, inert controls and zoom-only changes. Retain the scroll recipe's missing-target refusal.
Predicts: Both supported cases finish with independent corroboration. Unsupported and negative cases never count as complete. No wheel or fallback and no secret access.
Against: A missing or hidden status confirms, stale map scope survives, a wrong direction or zoom confirms, a command reaches another recipient, or verification needs a new mutation.
Refs: docs/experiments/held-recipe-proof-v1.md, python/jevdual/browser_session_holder.py, python/jevdual/surface_inspect_browser.py

## FWHRPU1 · update · 2026-12-15 00:05
Observed: The first development pass delivered the real hash-free map zoom and verified the visible status. The simulated CUA textarea command logged a dispatch, then failed held verification with proof_record_invalid.
Inferred: The ordinary session calls a changed preview that differs from the requested text partial. Its whitespace-folded preview can disagree with a complete typed field. My observer currently rejects all partial receipts and does not separately require a complete CUA delivery count.
Next: FWHRP3. Do not change or relabel the session receipt.
Refs: tests/test_held_recipe_browser.py test_held_editor, python/jevdual/session.py _field_receipt, python/jevdual/typed_input.py _acknowledged

## FWHRP3 · prediction · 2026-12-15 00:05
Hypothesis: Complete delivery and an exact match or mismatch can be established separately from the older partial semantic receipt. Require the existing CUA scalar-count acknowledgement, exact digest of the one admitted send, a contiguous receipt and the normalized preview expected from that text before comparing the live field. A partial or uncertain delivery remains disqualifying.
Test: Reproduce the partial-receipt rejection in the simulated session scenarios and check incomplete, uncertain and wrong-count deliveries. Compare positive and blank-line-loss controls through the ordinary do path. Keep producer and reader outcomes separate.
Predicts: The original observer rejects a genuine normalized preview and admits a short delivery into its witness. The corrected observer compares only after a full send and reports both the original session effect and the separate comparison.
Against: The failure is not a partial receipt, any actual partial send unlocks a comparison, a changed field confirms, or the original session receipt is modified.
Refs: FWHRPU1, tests/test_session_scenarios.py

## FWHRPU2 · update · 2026-12-15 00:10
Resolves: FWHRP3 = held
Observed: The simulated session lost the complete normalized preview and let both missing and short delivery counts into the witness before the change. The three scenarios pass in 922e8604. The headless development tests retained the original partial receipt on both complete scratch fields and detected intentional blank-line loss. A single vendor insertion emitted several trusted DOM input events.
Inferred: Count submitted operations separately from DOM events. The producer effect and exact comparison answer different questions.
Next: Exercise additional record, origin, scope and target controls, then freeze and measure.
Refs: tests/test_session_scenarios.py test_held_editor_proof_requires_delivery_before_resolving_a_partial_preview, tests/test_held_recipe_browser.py

## FWHRP4 · prediction · 2026-12-15 00:10
Hypothesis: The observed final look is a point at which the holder can seal the contiguous log suffix. Subsequent changes to even a valid-looking receipt effect will then invalidate proof without changing the session protocol. Retaining only a closed set of measured outcomes keeps the evidence safe to publish.
Test: Change one permissible effect into another after the final look. Check scope and binding mismatches, record edits, malformed receipts and the report whitelist. Check that the optional real guest launcher rejects a nonisolated environment without starting anything.
Predicts: After sealing, only an unchanged suffix passes. The hardened report rejects unexpected data and incomplete sets. Local checks can exercise the isolated guest fixture without qualifying actual CUA transport.
Against: Altered records return a field comparison, unbounded fields reach the report, the launcher attempts local desktop access, or fixture-only results are attributed to a real guest.
Refs: FWHRP1, docs/experiments/held-recipe-proof-v1.md

## FWHRPU3 · update · 2026-12-15 00:13
Observed: An adversarial journal-only edit from partial to confirmed passed before the new final-look seal. The simulated session reproducer and the loopback Chromium regression both reject that edit in dfd9dc7e.
Inferred: Delivery identity alone cannot authenticate the subsequently reported producer effect.
Next: Keep the sealed receipt gate in the frozen run and test the bounded evidence writer.
Refs: tests/test_session_scenarios.py test_held_editor_rejects_receipt_rewritten_after_fresh_look, FWHRP4

## FWHRP5 · prediction · 2026-12-15 00:13
Hypothesis: A real installed CUA driver attached to an ordinary Footwork-owned Chromium window in the detached guest can provide the same authoritative ref and delivery envelope as the simulated editor.
Test: Ask the parent to run the committed isolated Linux guest launcher once on a new disposable loopback textarea. Require initial empty focus, one ordinary type operation, no intervention, independent exact trusted input and fresh comparison. Check holder shutdown and reservation release.
Predicts: Both editor checks agree on the full input, the producer effect is reported separately, and no extra input or desktop activity is required.
Against: Missing identity, unsupported insertion or claim, uncertain count, lost blank lines, disagreement, leakage or a cleanup failure. A guest refusal stays unqualified.
Refs: docs/experiments/held-recipe-proof-v1.md, scripts/linux/portable_input.py

## FWHRPU4 · update · 2026-12-15 00:18
Resolves: FWHRP5 = failed
Observed: At eed1a9e1 the independent guest launched an actual CUA holder, entered the text once, checked it independently and confirmed the comparison while preserving a partial session receipt. The holder stopped. The final control yield returned coordination_refused, leaving release unproved. The headless report at 1dc4014e also stopped without emitting data when the session secret control returned the existing secret_withheld enum.
Inferred: The guest check copied the filmed-session yield protocol. Ordinary browser sessions use per-command claims and have no durable token to yield. The bounded reporter omitted an existing early privacy refusal.
Next: FWHRP6. Retain the earlier unqualified guest receipt. Admit only the named secret refusal to the report, then start a new named run.
Refs: results/portable-linux-recipe-v1-20261215, scripts/linux/recipe_holder.py, python/jevdual/session.py cmd_start_browser, python/jevdual/surface_inspect.py load_session

## FWHRP6 · prediction · 2026-12-15 00:18
Revises: FWHRP5
Hypothesis: Requiring no reservation at any point and proving an empty isolated registry after the holder exits will remove the unnecessary empty yield without weakening cleanup.
Test: Reproduce the ordinary-session cleanup failure in the session scenario suite. Check refusal on an unexpected token or residual request, grant or reservation. Re-run the registered guest with a new source and unchanged editor criteria.
Predicts: The original protocol attempts to yield an empty token. The corrected test checks the actual private registry without mutating it or requesting a yield. The guest release and all original action criteria pass.
Against: Any unexpected token, retained registry entry, changed delivery or verification, inability to prove the registry belongs to this run or cleanup failure.
Refs: FWHRPU4, tests/test_session_scenarios.py

## FWHRPU5 · update · 2026-12-15 00:22
Resolves: FWHRP1 = held
Observed: At fee51627, both focused simulated CUA editor shapes retained the complete multiline sample and matched independent DOM reads. Blank loss was a mismatch. Input, target, scope and journal substitutions, missing dispatch, private fields and replay provided no confirmation. Direct CDP text refused before input.
Inferred: The holder can establish the field-specific comparison while preserving producer semantics. A complete editor comparison requires a real write path.
Next: Keep direct CDP text and ordinary saved browser previews unqualified.
Refs: results/held-recipe-proof-v1-20261215/summary.json, tests/test_held_recipe_proof.py, 74913a8d

## FWHRPU6 · update · 2026-12-15 00:22
Resolves: FWHRP2 = held
Observed: Visible status zoom and the distinct eastward button agreed with the independent recipients and drawing state. Westward and zoom-only changes had confirmed producer effects but failed their recipe check. The scroll region had no addressable ref and received no input.
Inferred: A successful button action cannot establish direction. The independent readout is necessary for that claim.
Next: Keep scroll and button plans separate. Require an explicit recipe choice.
Refs: results/held-recipe-proof-v1-20261215/summary.json, docs/experiments/held-recipe-proof-v1.md

## FWHRPU7 · update · 2026-12-15 00:22
Resolves: FWHRP4 = held
Observed: The sealed journal rejected edited actions and effects. The bounded evidence tests rejected unknown fields, invalid counts and incomplete cases. The initial exporter refused even an unlisted legitimate secret-session code. After admitting that one enum the complete named matrix passed, with no text or coordinates retained. The local guest guard stopped an unsafe launch.
Inferred: Refusing unknown data at export kept the failed attempt from producing a misleading partial report.
Next: Preserve the seal and the closed set of output fields.
Refs: dfd9dc7e, fee51627, tests/test_held_recipe_proof.py, tests/test_recipe_holder_guest.py

## FWHRPU8 · update · 2026-12-15 00:22
Resolves: FWHRP6 = held
Observed: The simulated session reproduced the empty-token cleanup refusal. The corrected launcher stopped on a changed registry, token, request, grant or reservation. At 82cda1af the parent-run real guest verified the same exact text after one ordinary submission, preserved the partial session effect, stopped the holder and reported an empty registry.
Inferred: The earlier cleanup failure belonged to the launcher protocol. A filmed reservation is unnecessary for an ordinary session.
Next: Keep both guest receipts, including the first unqualified attempt.
Refs: tests/test_session_scenarios.py test_ordinary_recipe_guest_cleanup_without_filmed_reservation, results/portable-linux-recipe-v1-20261215, 82cda1af

## FWHRPS1 · summary · 2026-12-15 00:22
Established: The five-case headless matrix completed four workflows and all controls avoided false confirmation. The separate Linux guest established the focused textarea route with a real driver. The final focused suite passed 860 offline checks, 16 original or guest headless checks and the 28 registered headless cases. The notebook, static checks, shell syntax and result redaction passed.
Uncertain: Real CUA paragraph-editor behavior, wheel panning without an addressable scroll reference, general third-party apps, remote persistence and private sessions remain outside the evidence.
Decision: Keep held verification opt-in, retain all existing action and grant boundaries, and display the original session effect beside the independent comparison. The parent publishes both guest receipts.
Refs: docs/experiments/held-recipe-proof-v1.md, docs/recipes.md, results/held-recipe-proof-v1-20261215, results/portable-linux-recipe-v1-20261215, 74913a8d
