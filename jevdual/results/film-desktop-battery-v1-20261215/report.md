# Isolated desktop recordings on Harbor and Folio

**All 20 replacement recordings passed on the first attempt.** The
[original batch](original.json) passed 12 of 20. Each batch exercised
the same ten development workflows on two layouts, with one new offline
guest per case. The app reached the intended result in all 40 attempts.
The [replacement batch](replacement.json) also passed a second check of
all 20 original manifests.

The table reports the number of decoded frames in each accepted original.
A refusal stays visible even when its app result was correct.

| Workflow | Original Harbor | Original Folio | Replacement Harbor | Replacement Folio |
|---|---:|---:|---:|---:|
| Visible filter | Pass · 182 | Shutdown fault | Pass · 169 | Pass · 169 |
| Scroll and reacquire | Frame rate | Frame rate | Pass · 313 | Pass · 301 |
| Multi-field form | Frame rate | Pass · 626 | Pass · 578 | Pass · 578 |
| Multiline note | Pass · 434 | Frame rate | Pass · 421 | Pass · 421 |
| Drag card | Pass · 121 | Frame rate | Pass · 121 | Pass · 121 |
| Nested menu | Pass · 422 | Pass · 397 | Pass · 397 | Pass · 397 |
| Map | Pass · 398 | Pass · 410 | Pass · 385 | Pass · 385 |
| CSV export | Pass · 434 | Pass · 434 | Pass · 397 | Pass · 397 |
| App switch fixture | Pass · 397 | Pass · 398 | Pass · 373 | Pass · 373 |
| Playback recovery fixture | Frame rate | Frame rate | Pass · 577 | Pass · 565 |

## Why the first batch failed

At `12cf43b9`, the Arch 7.3.8-2-aarch64-ARCH kernel ran on one virtual CPU
and the recorder had a reduced scheduling priority. Seven silent H.264
movies had an average frame rate below 24/1. A separate guest reported a
kernel error during shutdown after returning its terminal application
record. Twelve cases met every check. An application pass did not repair
the missing capture or shutdown evidence.

At `6d73e1c2`, the same private userspace ran on the pinned 7.0.14-linuxkit
kernel with two vCPUs and normal recorder priority. Kernel arguments
suppressed default adapters. The guest had no network device except
loopback and checked that in two processes. It used the same
[ARM64 wheel](../cua-linux-arm64-build-20261214/verification.json),
application code, CLI, `efficient` profile with `--capture-fps 24`,
single-window recorder and qualification thresholds. Multiple conditions
changed, so these runs cannot isolate a cause or estimate reliability.

## How to read the evidence

The accepted replacement cases contain 56 requested operations,
48 moving gestures, 8 stationary gestures
and 7,438 decoded frames. The semantic menu alone missed
4 effects. The host required the exact application event and
result for those pans or note saves. Their generic receipts retained
`suspected_noop`. Card drops required one press, movement and one release
plus a readback of the destination. No alternate controller or retry
inside a case was allowed.

The [application harness](../../evals/film_battery/README.md) checks
ordered interaction and final state. The [host verifier](../../scripts/linux/arm_vm/battery_evidence.py)
binds actions, post times, app observations, boot identity, sealed bytes,
clean release and the complete silent 1440 × 960 movie. A changed picture
and a 24/1 average do not prove perfect cadence or cursor alignment.
These are browser tasks. The file dialog, app switch and recovery are
fixture simulations. Native OS dialogs, cross-process transfers and
recovery of an external recorder remain unassessed.

The [development log](development.json) lists 27 earlier probes in
both environments, including a staging refusal before boot. Only the
terminal flags from those probes are reported. A missing flag is not a
negative app measurement. Early probes predate the host seal and are
excluded from both denominators. See the
[engineering notebook](../../docs/notebook/2026-12-15-desktop-battery.md)
for the initial failures and controls.

Follow the [reproduction guide](../../scripts/linux/arm_vm/README.md#run-the-desktop-development-battery)
and [registered decision](../../docs/experiments/film-desktop-battery-v1.md).
The raw exchange, video and console logs stay in private storage.
The [DemoGeek panel captures](../film-filter-frame-dwell-v1-20261215/report.md)
are a different experiment with a recorder clock and decoded cursor evidence.
No participant judgments were collected.
