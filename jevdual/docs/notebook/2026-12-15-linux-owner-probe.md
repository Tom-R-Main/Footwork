# Isolate the Linux qualification owner probe

## FWOP1 · prediction · 2026-12-15 12:23
Hypothesis: The Ubuntu failure came from a synthetic window owner sharing a PID with a real inaccessible process. The window command alone was simulated, leaving executable and group evidence dependent on the host.
Test: Isolate the executable and process group reads alongside the window listing. Exercise an explicit wrong executable, a correct match, a wrong group, access denial, a missing link and a disappearing process during the group check. Run the other portable Linux qualification tests.
Predicts: The current probe leaks OS exceptions or mislabels unavailable evidence. After correction it will return a fixed refusal when evidence cannot be read, retain the two mismatch codes, and admit only the positive control. No host process lookup will be needed in the fixture.
Against: Any wrong or unreadable owner admitted, a failure containing private OS diagnostics, or a valid owner rejected.
Refs: 2d92f0c2, PR 41 Actions job 152727650159, scripts/linux/portable_desktop.py, tests/test_portable_linux_desktop.py

## FWOPU1 · update · 2026-12-15 12:24
Resolves: FWOP1 = held
Observed: The rerun on Ubuntu passed all 154 previously failing cases. Its only remaining failure was permission denial reading the runner's real executable link for the PID in a simulated window listing. Injected executable and group failures produced four raw OS exceptions before the correction. The three existing-behavior controls passed. With the correction, the portable Linux, film geometry, scene and notebook selection passed 381 tests including all seven owner cases.
Inferred: Both ownership reads must be isolated from unrelated runner processes. Strict executable resolution makes missing evidence fail explicitly. The desktop harness now refuses access errors without carrying OS text into results.
Next: Use the full Ubuntu job to confirm the updated branch.
Refs: 8089faa6, 2d92f0c2, PR 41 Actions job 152727650159, tests/test_portable_linux_desktop.py

## FWOPS1 · summary · 2026-12-15 12:24
Established: An exact owner and matching process group are both required. A wrong executable, wrong group and unavailable owner have distinct fixed diagnoses. The simulated test never consults a real PID.
Uncertain: The local run does not establish live application behavior in another guest.
Decision: Keep the guard strict and the fixture independent of host processes.
Refs: 8089faa6, scripts/linux/portable_desktop.py, tests/test_portable_linux_desktop.py
