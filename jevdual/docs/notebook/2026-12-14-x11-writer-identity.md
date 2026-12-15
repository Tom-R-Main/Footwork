# Exact Writer paragraph identity on X11

## FWXI1 · prediction · 2026-12-14 22:47
Question: Can the GTK Writer root pane's two parents be verified on one bound X11 window without admitting stale or ambiguous descendants?
Hypothesis: The current reverse-parent equality rule rejects the observed split before reading the paragraph. Only a reproducible alternate frame with an independent link to the original window, exact retained object paths, complete bidirectional child checks on both routes, one active document and a focused visible paragraph can safely qualify. Without that link, retain refusal with a specific diagnosis.
Test: First reproduce the real hierarchy with the simulated CLI in tests/test_session_scenarios.py and the X11 adapter in tests/test_linux_ax_writer.py. Use the isolated evaluator's role and link diagnostics to select a qualified case or a typed refusal. Check ambiguity, owner, process lifetime, geometry, focus, modal, altered ancestry, stale content, cancellation and lost reply. Ask the evaluator to rerun the named source archive on fresh disposable Writer and Mousepad profiles.
Predicts: The current adapter rejects the split at _validate. A verifiable split permits one guarded append and an independent read with no retry. Unlinked frames and all changed or contradictory bindings receive no write. Unrelated symmetric X11 controls retain their behavior.
Against: Accepting an unproven reverse parent, a wrong or repeated write, a stale or incomplete read judged exact, a failure to reproduce the rejection, or a regression on the original X11 controls.
Refs: docs/notebook/2026-12-14-portable-linux.md FWLQU5 and FWLQ7, results/portable-linux-v1-20261214/x11-writer-77095ca1.json, python/jevdual/linux_ax.py.
