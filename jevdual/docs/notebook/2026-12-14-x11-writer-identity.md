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
