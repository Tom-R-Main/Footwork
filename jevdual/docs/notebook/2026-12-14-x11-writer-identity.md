# Exact Writer paragraph identity on X11

## FWXI1 · prediction · 2026-12-14 22:47
Question: Can the GTK Writer root pane's two parents be verified on one bound X11 window without admitting stale or ambiguous descendants?
Hypothesis: The current reverse-parent equality rule rejects the observed split before reading the paragraph. Only a reproducible alternate frame with an independent link to the original window, exact retained object paths, complete bidirectional child checks on both routes, one active document and a focused visible paragraph can safely qualify. Without that link, retain refusal with a specific diagnosis.
Test: First reproduce the real hierarchy with the simulated CLI in tests/test_session_scenarios.py and the X11 adapter in tests/test_linux_ax_writer.py. Use the isolated evaluator's role and link diagnostics to select a qualified case or a typed refusal. Check ambiguity, owner, process lifetime, geometry, focus, modal, altered ancestry, stale content, cancellation and lost reply. Ask the evaluator to rerun the named source archive on fresh disposable Writer and Mousepad profiles.
Predicts: The current adapter rejects the split at _validate. A verifiable split permits one guarded append and an independent read with no retry. Unlinked frames and all changed or contradictory bindings receive no write. Unrelated symmetric X11 controls retain their behavior.
Against: Accepting an unproven reverse parent, a wrong or repeated write, a stale or incomplete read judged exact, a failure to reproduce the rejection, or a regression on the original X11 controls.
Refs: docs/notebook/2026-12-14-portable-linux.md FWLQU5 and FWLQ7, results/portable-linux-v1-20261214/x11-writer-77095ca1.json, python/jevdual/linux_ax.py.

## FWXIU1 · update · 2026-12-14 22:49
Resolves: FWXI1 = failed
Observed: Before production changes, the new CLI scenario omitted the independent exact text and the direct probe raised lost_identity in resolve at _validate. The independent Ubuntu observer reported one root pane listed by the inner panel and by a distinct active frame without a parent. The document and paragraph lack the required SENSITIVE state, even though both expose EDITABLE and ENABLED. The original synthetic fixture inherited SENSITIVE from its generic control.
Inferred: The observed graph can support a much more constrained read. Neither this structure nor the actual state evidence qualifies it for a write. The initial prediction of a guarded append is unsupported.
Next: Preserve the failing CLI scenario. Correct the simulated states and reverse frame geometry to the observed contract, and test explicit refusal of both mutations even if the state later gains SENSITIVE.
Refs: b9399c23, tests/test_session_scenarios.py test_linux_writer_gtk_embedded_frame_qualifies_exact_focused_paragraph, tests/test_linux_ax_writer.py, results/portable-linux-v1-20261214/x11-writer-98dda13b.json.

## FWXI2 · prediction · 2026-12-14 22:49
Revises: FWXI1
Hypothesis: A separately retained read-only relationship can verify the split pane by exact same-process and bus-owner links, both child lists, one active X11 window, matching primary, root and alternate frame names and observed geometry, GTK toolkit, exact chain and visible focused paragraph. The split cannot independently authorize writes.
Test: Keep the existing CLI expectation. Match the synthetic topology and flags to the isolated report. Exercise missing and drifting links, modal and focus changes, metadata, content uncertainty, ambiguous or changed identity, cancellation and both write paths. Compare the evaluator's fresh named X11 archive with the independent read.
Predicts: The real and simulated Writer paragraph is readable with two agreeing complete reads and the same bindings before and after them. The stale precondition refuses and no mutation is possible. A changed link or uncertain state remains unqualified. Mousepad still verifies mutation.
Against: A wrong or uncertain read, stale binding, any Writer mutation on the new route, a valid read still failing, or a regression on a symmetric X11 control.
Refs: results/portable-linux-v1-20261214/x11-writer-98dda13b.json, results/portable-linux-v1-20261214/atspi-states.json, results/portable-linux-v1-20261214/atspi-modal.json.

## FWXIU2 · update · 2026-12-14 22:55
Observed: The original simulated CLI and exact read now pass, with no candidate mutation offered. The 632 passing offline checks include drift, cancellation, repeated content, existing symmetric delivery and the merged scene guard. The first isolated 401f99c0 launch exited before a receipt. The merged X11 scene reader uses c_char_p for two Xlib-owned class-hint fields. Reading either field constructs a Python byte string.
Inferred: The native scene guard may be passing a copied Python buffer to XFree. Without a completed isolated run the new Writer route remains unassessed there.
Next: Test native pointer ownership using a fake allocator and disposer. Reverify the named source with the isolated evaluator.
Refs: 0f1d4cff, f0471514, 401f99c0, python/jevdual/linux_x11.py _read_x11_class.

## FWXI3 · prediction · 2026-12-14 22:55
Hypothesis: Accessing a c_char_p structure field converts an allocated class hint to Python bytes, so the current XFree receives a different address. Retaining each original pointer as c_void_p and decoding only a separate copy can free the real Xlib buffers exactly once.
Test: Drive a simulated scene class query in tests/test_session_scenarios.py using non-freeing Xlib stubs and compare returned addresses with the allocated addresses before any production change. Include missing, empty, malformed and fallback property cases. Rerun the isolated Ubuntu probe through the evaluator on a committed source archive.
Predicts: The original simulated addresses differ. Both original pointers, including an empty allocation, are released exactly once after the fix. The fresh isolated launch reaches a receipt without an invalid free at the query.
Against: The original implementation frees the correct two pointers, an address is lost or freed twice, or the corrected reader still aborts at this location.
Refs: f0471514, python/jevdual/linux_x11.py _XClassHint and _read_x11_class, docs/notebook/2026-12-14-portable-linux.md FWLQ10.

## FWXIU3 · update · 2026-12-14 22:57
Resolves: FWXI3 = held
Observed: Four simulated cases released the wrong address before the change. An empty allocated class name was also skipped. The isolated fault handler reported an abort at the first XFree in _read_x11_class. All five ownership cases now pass, and the isolated archives for Writer and Mousepad reached receipts without an abort. The 637 focused offline checks passed.
Inferred: Keeping Xlib addresses through decoding fixes this class-hint failure. The scene query now permits independent evaluation of the document check.
Next: Diagnose the remaining Writer refusal on the new read path.
Refs: 3d2926cd, e7b64ab6, tests/test_session_scenarios.py test_linux_x11_scene_frees_the_original_class_hint_buffers, results/portable-linux-v1-20261214/x11-writer-5fd4559c.json.

## FWXIU4 · update · 2026-12-14 22:57
Resolves: FWXI2 = failed
Observed: The simulated Writer cases passed. In the isolated e7b64ab6 archive, Mousepad passed all registered checks. Writer passed geometry, setup and negative controls, but resolve refused writer_identity_unqualified at line 448 before the split-pane verification. The independent reader again saw a single focused paragraph. No mutation was attempted.
Inferred: An additional condition in the full window scan differs from the synthetic path. The aggregated refusal alone cannot identify whether a conflicting document, a modal or a frame discrepancy is present.
Next: Obtain a role and state projection from the full window without authorizing any action.
Refs: e7b64ab6, results/portable-linux-v1-20261214/x11-writer-e7b64ab6.json, results/portable-linux-v1-20261214/x11-mousepad-e7b64ab6.json.

## FWXI4 · prediction · 2026-12-14 22:57
Hypothesis: A non-showing child with a dialog-like role in the large GTK window is counted as a blocking dialog, even though it is not active or modal. The document and paragraph counts, exact frame and unlisted parent should agree.
Test: Compare the evaluator's role-only full-window diagnostic with the line 448 predicates. If there is a proven inactive control, first reproduce the failure in the simulated scenario. Retain refusal on any modal, active dialog, running overlay or uncertain evidence and require the same read-only checks as FWXI2.
Predicts: A dormant role accounts for the remaining refusal. A genuinely blocking modal or ambiguous recipient never qualifies.
Against: No such element, actual modal evidence, or a failure due to one of the other predicates.
Refs: 401f99c0, e7b64ab6, python/jevdual/linux_ax.py resolve, docs/notebook/2026-12-14-portable-linux.md FWLQ13.

## FWXIU5 · update · 2026-12-14 22:58
Resolves: FWXI4 = failed
Observed: The isolated full-window diagnostic reported a single exact document and paragraph, the expected unlisted reverse frame and a matching null-sentinel owner. No dialog, alert or file chooser was present. Nine leaf panels directly beneath the primary frame had the MODAL bit. None were showing, visible or active.
Inferred: A role-only diagnosis was wrong. The newly introduced read-only gate treats every inactive GTK modal placeholder as a live overlay. The direct sibling relationship, state, absence of children and independent window and paragraph focus can be checked together.
Next: Reproduce this exact leaf-panel layout and prove that activating or populating any of them prevents a read.
Refs: fafba4c0, results/portable-linux-v1-20261214/x11-writer-fafba4c0.json.

## FWXI5 · prediction · 2026-12-14 22:58
Revises: FWXI4
Hypothesis: On the read-only split-pane path, inactive, hidden, unfocused, childless same-owner panel siblings of the content panel can be positively distinguished from blocking overlays. A modal bit elsewhere or a blocking role anywhere remains disqualifying. An identity or state change during the read prevents completion.
Test: Add the observed nine leaves to a simulated CLI scenario before changes. Test active, visible, showing, focused, nonempty, reparented, dialog, nested, replaced and mid-read changes, and require no write capability. Verify a new named Ubuntu archive through the evaluator under the existing workflow rule.
Predicts: The scenario initially fails with no exact value. Retaining the exact sibling IDs and rechecking both topology and inactive state permits the stable read alone. Every conflict stops exposure. Writer refuses append as not_writable and Mousepad still completes its isolated workflow.
Against: A successful read with a possibly active overlay, a state change or contradictory owner, a mutation, an unexplained refusal or a regression on the symmetric control.
Refs: results/portable-linux-v1-20261214/x11-writer-fafba4c0.json, tests/test_session_scenarios.py, tests/test_linux_ax_writer.py.

## FWXIU6 · update · 2026-12-14 23:01
Resolves: FWXI5 = failed
Observed: The added simulated CLI first omitted the value, then admitted the hidden leaves and withheld the value after a panel started showing. All 667 focused checks passed. The isolated 942d30bf Writer run cleared the initial gate but failed in the sibling panel verifier. Mousepad passed. The Writer attempt never reached mutation.
Inferred: At least one state, owner, parent or membership assumption about the hidden panel leaves differs from the simulated GTK layout. The full-window observation alone cannot prove their links.
Next: Inspect bounded role and equality evidence for the sibling panels before deciding whether a verified read exists.
Refs: 90b7ff32, 942d30bf, results/portable-linux-v1-20261214/x11-writer-942d30bf.json, results/portable-linux-v1-20261214/x11-mousepad-942d30bf.json.

## FWXI6 · prediction · 2026-12-14 23:01
Hypothesis: The hidden GTK sibling panels also use an asymmetric Parent relation. A single stable same-owner alternative shared by these inert leaves may provide a provable connection to the retained window. Any active, foreign, changing or unlinked alternative must retain the refusal.
Test: Compare the evaluator's bounded panel-state and reverse-link report with the recorded rejection. If independently verifiable, reproduce the actual topology in a CLI scenario before any change and repeat isolated checks on a new named archive. Otherwise retain the refusal and document the blocking mismatch.
Predicts: The observed disagreement is a consistent reverse parent, with no active panels and no unrelated owner. Any resolved route stays strictly read-only and requires both stable membership and the exact original focused paragraph.
Against: A conflicting or foreign owner, uncertainty about activity, a different failure site, a changed object accepted or any input delivered to Writer.
Refs: 942d30bf, python/jevdual/linux_ax.py _writer_read, docs/notebook/2026-12-14-portable-linux.md FWLQ16.

## FWXIU7 · update · 2026-12-14 23:05
Resolves: FWXI6 = failed
Observed: The independent bounded walk found nine distinct toggle buttons as the reverse Parents, not one common Parent. Each inactive panel has only the enabled, sensitive and modal flags, no name or children, offscreen sentinel geometry and index -1. Every toggle has a reciprocal chain of indexed children through a toolbar to one common hidden scroll pane. Its Parent is the exact retained root pane, at an unlisted position equal to the number of listed children. The controls and containers have one bus owner and no active or showing state.
Inferred: The two off-tree endpoints and all reciprocal links between them can be checked independently of the target ancestry. No title or sibling count alone could prove this relationship.
Next: Verify this restricted hidden-toolbar path on each read with no changes to the actual target traversal or write policy.
Refs: results/portable-linux-v1-20261214/x11-writer-6107c1c7.json, results/portable-linux-v1-20261214/x11-writer-1da7439d.json, results/portable-linux-v1-20261214/x11-writer-8eeb642e.json.

## FWXI7 · prediction · 2026-12-14 23:05
Revises: FWXI6
Hypothesis: Hidden GTK toolbar popovers can be positively identified from the offscreen empty panel, exact untoggled control, all same-owner indexed reciprocal intermediate edges, and common nonvisible scroll pane ending at the original root pane. Retaining the exact path, state and indices around reads should distinguish them from active dialogs or drifting targets.
Test: Reproduce the isolated hidden-toggle path in the CLI before editing production. Verify owner, geometry, topology, index, closure, state and hidden-pane changes before and after the bind. Recheck the fresh named archive with the isolated evaluator.
Predicts: The simulated scenario initially lacks the exact value. Only a fully proven inactive route exposes the two matching paragraph reads. Actual modal surfaces, unproven target links and writes stay blocked. The isolated Writer confirms its text unchanged after refusal, while Mousepad still qualifies.
Against: An unresolved positive read, an unproven panel admitted, a write allowed on the split route, a timeout under the original bounds or a regression in Mousepad.
Refs: results/portable-linux-v1-20261214/x11-writer-8eeb642e.json, tests/test_session_scenarios.py, tests/test_linux_ax_writer.py.

## FWXIU8 · update · 2026-12-14 23:09
Resolves: FWXI7 = held
Observed: The original sibling scenario passed while the new hidden-toolbar CLI case first failed. With the exact reverse closure, 694 offline checks passed, including varying panel counts and broken, active or changed toolbar links. The isolated ARM64 Linux probe on 5074681c read Writer's exact paragraph and refused the stale precondition. It reported the split route as readable and non-writable, refused append with not_writable and rejected both moved scene and stale element. The fresh independent digest matched the original and differed from the expected edited text. Mousepad passed the complete workflow.
Inferred: The GTK layout permits the constrained read. The registered Writer workflow remains unqualified because its completion requires mutation and fresh edited text.
Next: Retain the full-workflow failure and publish only this bounded read result.
Refs: 3e44160d, 5074681c, tests/test_linux_ax_writer.py, tests/test_linux_x11_writer.py, tests/test_session_scenarios.py, results/portable-linux-v1-20261214/x11-writer-5074681c.json, results/portable-linux-v1-20261214/x11-mousepad-5074681c.json.

## FWXIS1 · summary · 2026-12-14 23:09
Established: The isolated X11 scene reader now releases its original Xlib allocations. The GTK Writer adapter can read a single focused paragraph in the tested dual-parent layout. It retains the hidden panel endpoints and exact toolbar ancestry during repeated checks. Both mutation paths stay refused there. The sibling diagnostic predictions failed several times because the initial test double represented only the target path. Independent projections established the omitted GTK structure.
Uncertain: No live installed CLI, native Wayland session, saved-document identity, broader Writer layout, timing or filming quality was measured. AT-SPI reads are separate calls and cannot detect every transient change.
Decision: Keep all Writer editability and modal protections. Report the verified read-only subset separately from the failed write workflow. Keep the original traversal bounds, deadlines and symmetric X11 behavior.
Refs: FWXIU3, FWXIU8, docs/linux-x11-writer.md, 6f826be7, docs/notebook/2026-12-14-portable-linux.md.
