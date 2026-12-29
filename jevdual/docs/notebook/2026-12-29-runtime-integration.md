# Private desktop runtime on the release branch

## FWRIN1 · prediction · 2026-12-29 00:11
Hypothesis: Packaging and downstream probes depend on the public CLI entrypoint. The earlier version test alone uses the feature branch's worker-specific internal router.
Test: Run the packaging tests on the branch based on ad9e9271. If the helper is absent, assert the same identity through the public entrypoint. Build a fresh disk image and repeat the private-runtime-v1 checks with the pinned filming helper.
Predicts: The imported test fails on the missing internal API, then the public command, desktop dependencies, build identity, PATH and downstream helper qualify without carrying the unrelated worker and Capoeira changes.
Against: A required installed path depends on those changes, the reported source is wrong or a downstream probe fails.
Refs: docs/experiments/private-runtime-v1.md, tests/test_private_runtime.py

## FWRINU1 · update · 2026-12-29 00:13
Resolves: FWRIN1 = held
Observed: The transferred test failed on the absent execute_json_envelope. The CLI version and doctor paths and isolated installer checks passed after moving the test to the shared public entrypoint. The integration disk image loaded the pinned filming helper.
Inferred: The private desktop packaging can land independently of the feature branch. Its session worker and act_batch experiments are outside this change.
Next: Keep the standalone check on the macOS arm64 package job, with no private checkout required.
Refs: 68ac8ae4, scripts/check_private_runtime.py

## FWRIN2 · prediction · 2026-12-29 00:13
Hypothesis: The existing macOS 3.14 packaging job can check a private image using the same Python distribution catalog as the local builder.
Test: Pin the matching uv release in that job and run the builder and network-denied checker with the source revision and digest, without the optional consumer checkout.
Predicts: The standalone check passes outside the workspace and preserves the other package profiles.
Against: A private checkout is required, the runner cannot build or mount the image, or the public CLI and isolated module disagree.
Refs: ../.github/workflows/capability-package.yml
