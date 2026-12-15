# Filmed contracts on a Linux CI runner

## FWHC1 · prediction · 2026-12-15 11:56
Hypothesis: The simulated Mac cases leave some of the dispatch modules on the host platform. An AX or Chrome fixture can then select Linux geometry, point delivery or text handling. A separate export case selects a clock name independently of the actual host clock.
Test: Replay the failing command and test cases with Linux routing selectors and a clock provider without CLOCK_UPTIME_RAW, then correct the explicit Mac fixtures. Check all failed node IDs from the Ubuntu job, Linux-specific routes, default-host controls, and the unchanged Ubuntu suite on CI. Retain both clock labels and geometry refusals.
Predicts: The mismatched selectors and unavailable timer reproduce at the original revision. After correction simulated AX routes no longer read the Linux host desktop, actual Linux fixtures retain their checks, and all failed cases can run without a real display.
Against: A production route still depends on another host, selectors leak outside their tests, or any case needs a skip or a weakened guard.
Refs: 2b0f462c, PR 41 Actions job 152700063877, tests/conftest.py, tests/test_filmed_session.py, tests/test_native_typing.py, tests/test_take_export.py

## FWHCU1 · update · 2026-12-15 11:59
Resolves: FWHC1 = held
Observed: The complete job log named 154 failing pytest node IDs across 11 files. A temporary local pytest plugin selected exactly those IDs and modeled Linux module selectors, the monotonic clock label and a time provider without CLOCK_UPTIME_RAW. All 154 failed before the patch and passed after it. A wider simulation including Linux coordination, browser, drag, preflight and CLI routing also passed all 154. The normal targeted run passed 685 tests including the Linux film and delivery controls. Ruff and whitespace checks passed.
Inferred: The simulated AX and Chrome fixtures selected unintended host code. The export test also assumed that choosing a wire label made a macOS timer available. These are test fixture defects. Production behavior and the CI selection have not changed.
Next: Check the actual new Ubuntu job. The local selector replay does not establish a Linux runner result.
Refs: 7d8b6480, PR 41 Actions job 152700063877, tests/conftest.py, tests/test_native_typing.py, tests/test_take_export.py, tests/test_linux_scene_integration.py

## FWHCS1 · summary · 2026-12-15 11:59
Established: Scoped fixtures restore the intended host model in the local replay and retain both wire label cases. The tests still use real CLI and bridge implementations with simulated devices.
Uncertain: Host packages and the rest of the Ubuntu environment require the external runner.
Decision: Keep real Linux routing, desktop admission rules and clock selection unchanged. Use the replacement CI run for the merge decision.
Refs: 7d8b6480, .github/workflows/ci.yml, tests/test_filmed_session.py
