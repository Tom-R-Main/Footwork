# Native CUA motion wheel for an isolated ARM64 worker

## FWCB1 · prediction · 2026-12-14 23:10
Hypothesis: A disposable native Ubuntu ARM64 builder with Rust 1.97.1 and Footwork's pinned CUA source archive can produce the genuine edge1 wheel and run the real Footwork trajectory planner in isolation.
Test: Build the unchanged vendor/cua-driver package at 5074681c using its integrity check and Cargo lockfile. Only public official package downloads are in scope. Verify distribution version, wheel tag, runtime ABI and repeated headless drag.plan_path output in an isolated worker without giving it a display or credentials. Coordinate transfer of only the verified wheel to the Linux evaluator.
Predicts: A matching native wheel loads on Ubuntu 24.04 ARM64 with Python 3.12 and plans identical bounded motion for identical input. The builder stays within its separate temporary disk limit. No runtime, credential or global installation on the host is necessary.
Against: Missing pinned packages, source or build incompatibility, a mismatched or incomplete wheel, nondeterministic or invalid motion, a required host change, or exhaustion of the declared resources.
Refs: docs/experiments/cua-linux-arm64-build-v1.md, vendor/cua-driver/PROVENANCE.md, vendor/cua-driver/build_support.py, scripts/linux/Dockerfile, python/jevdual/drag.py.
