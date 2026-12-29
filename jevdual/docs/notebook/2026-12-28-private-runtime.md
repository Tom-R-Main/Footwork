# Private runtime for the desktop CLI

## PRVRT1 · prediction · 2026-12-28 23:09
Question: Can a user run desktop Footwork and the DemoGeek discovery and filming probes without installing Python?
Hypothesis: A private standalone CPython base and a new local environment created from that base at the destination can satisfy both isolated module and console launches.
Test: Build the desktop distribution, install in a fresh path with spaces under an empty home, remove build inputs from the launch environment, run a clean-shell CLI and the actual downstream filming probe. Inspect interpreter origins and test tampering and collisions.
Predicts: The console and isolated module agree on the build, the SDK loads, the helper advertises keystroke cadence and installation fails closed on damaged input.
Against: Host Python, package resolution, a checkout or a writable external interpreter is required, or the helper cannot load its imports.
Refs: docs/experiments/private-runtime-v1.md, scripts/build_capability_wheel.py

## PRVRTU1 · update · 2026-12-28 23:17
Observed: All five backend import cases fail before optional extension detection because the simulated wheel copies only the old two-file package.
Inferred: The minimal fixture no longer models the installed wheel with its build identity member.
Next: Include the identity member in the fixture and repeat its original assertions.
Refs: tests/test_backend_import.py, 8c7c7659

## PRVRTU2 · update · 2026-12-28 23:20
Resolves: PRVRT1 = held
Observed: The network-denied fresh install passes the registered checks on this host. Adding its entire bin directory to PATH would also expose private Python commands. Inspection found builder paths in the managed sysconfig data and an unused libpython install name.
Inferred: The runtime works but the printed guidance risks changing unrelated tools' interpreter selection.
Next: Expose only product names, remove transient Python paths and requalify a new image.
Refs: eae81c35, scripts/check_private_runtime.py

## PRVRT2 · prediction · 2026-12-28 23:20
Hypothesis: Product-only launcher links preserve DemoGeek's canonical executable layout while leaving interpreter discovery unchanged. The managed interpreter can run independently of the unused shared libpython.
Test: Repeat the same private install gate from the advertised directory and compare Python resolution before and after. Check that sysconfig reports a local base library path.
Predicts: Both CLI names resolve, python3 resolves exactly as before and the actual helper and both doctor modes still work.
Against: A linker error, stale configuration, changed python3 selection, or helper refusal.
Refs: scripts/private_install.zsh, scripts/check_private_runtime.py

## PRVRTU3 · update · 2026-12-28 23:23
Resolves: PRVRT2 = held
Observed: The first image fails the new PATH scenario. The second passes the full install checks, including both launcher names, system python3 resolution, configuration, doctor and the downstream helper.
Next: Exercise the session MCP handshake and a simulated action against the installed package.
Refs: f710159f, fd4303e9

## PRVRT3 · prediction · 2026-12-28 23:23
Hypothesis: The packaged desktop extras suffice for the session MCP catalog and a guarded local desktop command, independently of the research environment.
Test: Run the existing session MCP handshake and Calculator scenario against the installed artifact with network denied, loading only the simulated driver fixture and its data from tests.
Predicts: The six session tools are available and a guarded click changes the simulated display.
Against: Missing agent-only imports, incomplete schemas, or a zero exit without an observed display change.
Refs: tests/test_core_host_seams.py, tests/fixtures/native_world.py

## PRVRTU4 · update · 2026-12-28 23:24
Resolves: PRVRT3 = failed
Observed: The handshake reached tools/list but the six-name prediction contradicted the seventh registered act_batch operation.
Inferred: The module header had a stale enumeration. The executable catalog is the reference.
Next: Compare the complete ordered list and every schema before exercising the simulated action.
Refs: python/jevdual/session_mcp.py, tests/test_core_host_seams.py

## PRVRT4 · prediction · 2026-12-28 23:24
Revises: PRVRT3
Hypothesis: The installed server advertises all seven registered operations and can support a desktop scenario with its packaged dependencies.
Test: Repeat the offline stdio probe with the seven-tool expectation, then run the simulated Calculator scenario.
Predicts: Every entry matches the contract, including act_batch, and the simulated click changes the display.
Against: Any schema mismatch, missing dependency or unchanged display.

## PRVRTU5 · update · 2026-12-28 23:24
Resolves: PRVRT4 = failed
Observed: All seven schemas matched. The click dispatched, but target 2 is All Clear and left the initial zero unchanged.
Inferred: The parity fixture's target is a control index, not a digit. The effect oracle correctly rejected dispatch alone.
Next: Select the digit by AX role and label, then clear as a second control.
Refs: tests/fixtures/native/calculator.json

## PRVRT5 · prediction · 2026-12-28 23:24
Revises: PRVRT4
Hypothesis: Clicking the digit button and then clearing it produces two independently observable display transitions.
Test: Reobserve before each guarded action, use the simulated AXButton for the digit and All Clear, and read the underlying calculator state.
Predicts: Zero changes to two, then returns to zero, with both actions dispatched.
Against: Any refusal or wrong value.

## PRVRTU6 · update · 2026-12-28 23:30
Resolves: PRVRT5 = held
Observed: The simulated display changed from zero to two and back. The installed MCP server returned all seven tool schemas. The offline suite reported the five fixture failures plus two timing failures during concurrent builds. The corrected fixture and the worker tests all passed on focused rerun with the original assertions.
Next: Retain the artifact as an internal candidate and keep live qualification separate.
Refs: results/private-runtime-v1-20261228/report.md, 1aee63d4, fd4303e9

## PRVRTS1 · summary · 2026-12-28 23:30
Established: The private interpreter removes the need for a host Python setup on this installation path. The artifact passes the registered checks and the downstream helper and contract probes without modifying the downstream checkout.
Uncertain: Live macOS input, independent fresh-machine qualification, signing, notarization, absence of attempted network traffic, managed upgrades and downstream recording import remain unqualified.
Decision: Continue the private-runtime approach for the first release. Keep the current disk image internal.
Refs: fd4303e9, fd84f287, docs/private-runtime.md
