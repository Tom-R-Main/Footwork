# Real move-only command in a local stand-in worker

## FWLG1 · prediction · 2026-12-14 23:28
Hypothesis: A real glide command can acquire the worker's desktop and Mousepad resources only when authorized to inherit custody. The handoff will end at stage completion.
Test: On a private X server and a new scratch window run the same move without and with an inherited grant through two local stand-in jobs. Verify the sealed bundles, actual X11 cursor, move-only trace, journal order and empty registry after each.
Predicts: The ungranted stage refuses desktop_busy and never moves. The granted stage completes one approach with no button action, the pointer reaches the requested coordinate and the worker returns custody with nothing left held.
Against: Missing CLI or desktop prerequisites, a busy or unverified granted result, any ungranted movement or post, stale custody, wrong owner, modified scratch contents or incomplete evidence.
Refs: docs/recording-workers.md, tests/test_worker_custody_handoff.py, docs/experiments/portable-linux-worker-v1.md

## FWLG2 · prediction · 2026-12-14 23:29
Hypothesis: The class hint reader called by glide in linux_guards still converts allocated XClassHint addresses through c_char_p before XFree. This resembles the already observed linux_x11 invalid-free crash.
Test: Run the negative worker job first in its own child with the original unmodified source and Python fatal diagnostics enabled. Project only native abort flags and fixed source sites if the command dies. Stop the pair if the expected clean refusal is missing.
Predicts: The unmodified stage may abort at the class read before reaching coordination. The pointer and document remain unchanged without any trace.
Against: A normal desktop_busy refusal or a different failure location. A corrected source must be measured separately.
Refs: a133aaad, python/jevdual/linux_guards.py, e7b64ab6
