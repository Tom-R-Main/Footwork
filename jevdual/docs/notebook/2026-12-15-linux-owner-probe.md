# Isolate the Linux qualification owner probe

## FWOP1 · prediction · 2026-12-15 12:23
Hypothesis: The Ubuntu failure came from a synthetic window owner sharing a PID with a real inaccessible process. The window command alone was simulated, leaving executable and group evidence dependent on the host.
Test: Isolate the executable and process group reads alongside the window listing. Exercise an explicit wrong executable, a correct match, a wrong group, access denial, a missing link and a disappearing process during the group check. Run the other portable Linux qualification tests.
Predicts: The current probe leaks OS exceptions or mislabels unavailable evidence. After correction it will return a fixed refusal when evidence cannot be read, retain the two mismatch codes, and admit only the positive control. No host process lookup will be needed in the fixture.
Against: Any wrong or unreadable owner admitted, a failure containing private OS diagnostics, or a valid owner rejected.
Refs: 2d92f0c2, PR 41 Actions job 152727650159, scripts/linux/portable_desktop.py, tests/test_portable_linux_desktop.py
