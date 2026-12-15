# Native CUA build for a disposable Linux ARM64 worker

Registered on 2026-12-14. This build experiment has separate limits from the
[isolated desktop evaluation](portable-linux-v1.md). The evaluation's original
resource, network, evidence and success rules are unchanged.

## Hypothesis and alternatives

The pinned source can build the edge1 SDK and driver for the same Ubuntu ARM64
base as the evaluator. A missing toolchain, incompatible Linux dependency or
unsupported ABI can prevent a usable wheel. A standalone cursor crate alone
cannot establish compatibility with the full Python SDK.

## Design and limits

Use the existing Ubuntu 24.04 ARM64 image with ID
`sha256:562111b88caa79c71391c0c4d3c2114a7d5c35915c20561fd893cb1e07929e6b`.
Export the committed package from `5074681c`. The native archive must match
the digest in its build hook. Keep its original vendor version, patches,
Cargo lock, compiler 1.97.1 and native release target. Precompiling locked
dependencies in parallel is allowed. Use only official package repositories
for build inputs. Use no credential, host mount, system-wide host installation,
desktop access, network service or application launch as part of verification.
All build state lives in a task-owned disposable container, with at most six
CPU cores, 5 GiB memory and 12 GiB temporary storage for this separate build.
After transfer remove only this experiment's temporary objects.

## Primary check and decision rule

The primary check is a verified Linux ARM64 wheel that can execute Footwork's
original `drag.plan_path` through `cua_driver.plan_cursor_move` with no injected
planner. Require a matching wheel tag, distribution version, source and runtime
architecture. Run the same seeded input twice offline. Require identical samples,
finite coordinates, monotonic time and an exact destination. A different target
or reduced-motion setting must also be accepted. Record only version, digest and
bounded planner diagnostics. If the genuine build or verification fails, report
the failed step. Never rename another wheel or use a mock implementation. A
passing result establishes offline planning only. Desktop delivery is a separate
question for the isolated evaluation.

## Result

**Passed for the tested Ubuntu ARM64 runtime.** The [first build](../../results/cua-linux-arm64-build-20261214/verification.json)
and [clean replay](../../results/cua-linux-arm64-build-20261214/replay.json) produced
the same wheel SHA-256 and the same verification report. The genuine driver
executable and SDK both had native AArch64 ELF headers. Installing the wheel
in a clean Python 3.12.3 environment required no additional Python package.

The default motion case produced 75 samples and the reduced-motion case
produced 16. Within each build, repeated requests matched sample for sample
and reached the exact destination with finite, monotonic samples. The first
builder disconnected after Cargo downloaded its inputs. The scripted replay
disconnected after a locked fetch and compiled entirely offline. Both builders
had no host mounts and were removed. The independent desktop evaluator
verified the transferred wheel digest and imported it as an ordinary user.

Run the [isolated build script](../../scripts/linux/build_cua_arm64.sh) from
a checkout containing the recorded input revision. It expects Docker to have
the registered base image available locally. Supply a new output directory.

```sh
jevdual/scripts/linux/build_cua_arm64.sh ./cua-arm64-wheel
```

The output is a local Linux wheel and a verification report. The native
libraries require a compatible glibc runtime with X11, Xi and xkbcommon
libraries. The build emitted a future Rust compatibility warning for the
locked dependency `nom 1.2.4`. The pinned compiler succeeded on both runs.
The wheel has no manylinux audit. Desktop permissions, browser attachment,
dispatch, installed sessions and film quality require separate evidence.
