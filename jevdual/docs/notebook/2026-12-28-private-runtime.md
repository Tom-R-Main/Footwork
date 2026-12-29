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
