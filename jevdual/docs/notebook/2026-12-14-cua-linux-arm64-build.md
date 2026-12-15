# Native CUA motion wheel for an isolated ARM64 worker

## FWCB1 · prediction · 2026-12-14 23:10
Hypothesis: A disposable native Ubuntu ARM64 builder with Rust 1.97.1 and Footwork's pinned CUA source archive can produce the genuine edge1 wheel and run the real Footwork trajectory planner in isolation.
Test: Build the unchanged vendor/cua-driver package at 5074681c using its integrity check and Cargo lockfile. Only public official package downloads are in scope. Verify distribution version, wheel tag, runtime ABI and repeated headless drag.plan_path output in an isolated worker without giving it a display or credentials. Coordinate transfer of only the verified wheel to the Linux evaluator.
Predicts: A matching native wheel loads on Ubuntu 24.04 ARM64 with Python 3.12 and plans identical bounded motion for identical input. The builder stays within its separate temporary disk limit. No runtime, credential or global installation on the host is necessary.
Against: Missing pinned packages, source or build incompatibility, a mismatched or incomplete wheel, nondeterministic or invalid motion, a required host change, or exhaustion of the declared resources.
Refs: docs/experiments/cua-linux-arm64-build-v1.md, vendor/cua-driver/PROVENANCE.md, vendor/cua-driver/build_support.py, scripts/linux/Dockerfile, python/jevdual/drag.py.

## FWCBU1 · update · 2026-12-14 23:15
Resolves: FWCB1 = held
Observed: The pinned archive verified, Cargo completed the optimized release and the vendor hook packaged the full driver and SDK. A new disconnected Python 3.12 environment installed the Linux ARM64 wheel without dependencies. Both native artifacts had AArch64 ELF headers. Footwork's actual planner repeated each path exactly, with monotonic finite samples and the requested endpoint. The builder had no mounts and used under 3 GiB of temporary storage at final inspection.
Inferred: Ubuntu ARM64 can run the source-pinned planner without any host installation. This check establishes neither the browser operation nor pointer delivery.
Next: Verify a standalone build recipe with a fresh container and transfer the wheel to the separate evaluator.
Refs: f7dacc77, 5074681c, docs/experiments/cua-linux-arm64-build-v1.md, results/cua-linux-arm64-build-20261214/verification.json.

## FWCB2 · prediction · 2026-12-14 23:15
Hypothesis: A scripted clean build with a separate locked fetch before network disconnection yields the same native planner behavior and removes its temporary container on exit.
Test: Run the checked-in recipe on the same pinned Ubuntu base and revision with an empty output directory, no mounts, no caches and no additional privileges. Compare the distribution, native architecture, planner counts, durations, repeatability and destination with the first build. Record whether the wheel digests also match.
Predicts: The standalone recipe completes offline after the fetch, both trajectories match the first run, and no experiment-owned container is left behind. Byte-for-byte equality is an additional observation only.
Against: The fresh script needs a host runtime change, wider network access, altered sources, a different planner result or leaves its container running.
Refs: scripts/linux/build_cua_arm64.sh, docs/experiments/cua-linux-arm64-build-v1.md.
