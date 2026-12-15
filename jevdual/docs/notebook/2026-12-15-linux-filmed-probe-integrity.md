# Linux filmed geometry and page probes

## LFPI1 · prediction · 2026-12-15 03:32
Hypothesis: Ignoring a failed AT-SPI extent can make the remaining frame or visible web area appear unique. Losing a real X11 display probe can likewise let two reads agree on an unknown layout. Both holes can close without requiring optional document metadata or a desktop behind an injected reader.
Test: Use synthetic siblings with failing, nonfinite or invalid extents, hidden states and bad owner references. Stub the default X11 probes for missing and valid layouts and exercise the injected window seam. Check unsupported DocURL, an explicit probe failure, fragment changes and redacted disagreement in scene validation.
Predicts: Before the fix an unreadable competitor and missing real display geometry each allow admission. Afterwards incomplete evidence refuses, a genuinely hidden web area cannot veto a valid sibling, and valid geometry survives absent optional metadata. Clear probe failures and conflicting URLs refuse without disclosing page values.
Against: A complete reading is blocked by the optional attribute or a hidden web area, the injected reader needs an ambient desktop, a failed probe still allows a sibling to win, or either URL appears in a refusal.
Refs: python/jevdual/linux_filmed.py, tests/test_linux_filmed.py, tests/test_linux_scene_integration.py, docs/linux-support.md

## LFPIU1 · update · 2026-12-15 03:35
Observed: On the unchanged reader at 70c1dc03 the new test_linux_filmed_probes.py cases admitted a second candidate after an extent error and accepted an empty or invalid X11 layout. A URL mismatch included both page values, a timeout was ignored and an injected window consulted the ambient display. Hidden web siblings and invalid references already behaved correctly.
Inferred: A missing extent gives no evidence against a second match. Only explicit visibility and ownership checks justify excluding a web sibling.
Next: Require readable geometry for every candidate and the default X11 path. Keep optional metadata separate from failed probes and retain the injected reader seam.

## LFPIU2 · update · 2026-12-15 03:40
Resolves: LFPI1 = held
Observed: At a6025fe8 all 234 focused offline cases passed, including 38 new checks. Both orders of a competing frame or visible web area refused on unreadable bounds. A hidden web sibling still passed. Losing the layout on the second sample refused, and an injected window reader used no desktop probes. A D-Bus unknown method passed while a timeout and a conflicting URL returned separate redacted reasons.
Inferred: Candidate uniqueness depends on rejecting incomplete geometry before selection. The optional document attribute can be absent without weakening that condition.
Next: Retain the negative controls and the separate browser identity checks.
Refs: 70c1dc03, a6025fe8, tests/test_linux_filmed_probes.py, tests/test_linux_scene_integration.py, tests/test_linux_film_delivery.py, tests/test_portable_linux_browser.py

## LFPIS1 · summary · 2026-12-15 03:40
Established: The synthetic reproductions failed before the fix and passed afterwards. The source findings identified the affected branches in advance. No display, input or browser was driven.
Uncertain: The set of D-Bus errors used by untested toolkits for an unsupported attribute remains unqualified. These checks do not measure live behavior or probe timing.
Decision: Keep the real X11 layout and candidate extents mandatory. Preserve hidden web-area exclusion, optional DocURL support and fresh reads. Close the source review with no changes to delivery protocols or thresholds.
Refs: a6025fe8, docs/linux-support.md, tests/test_linux_filmed_probes.py
