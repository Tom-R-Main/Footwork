# Private desktop runtime on the release branch

## FWRIN1 · prediction · 2026-12-29 00:11
Hypothesis: Packaging and downstream probes depend on the public CLI entrypoint. The earlier version test alone uses the feature branch's worker-specific internal router.
Test: Run the packaging tests on the branch based on ad9e9271. If the helper is absent, assert the same identity through the public entrypoint. Build a fresh disk image and repeat the private-runtime-v1 checks with the pinned filming helper.
Predicts: The imported test fails on the missing internal API, then the public command, desktop dependencies, build identity, PATH and downstream helper qualify without carrying the unrelated worker and Capoeira changes.
Against: A required installed path depends on those changes, the reported source is wrong or a downstream probe fails.
Refs: docs/experiments/private-runtime-v1.md, tests/test_private_runtime.py
