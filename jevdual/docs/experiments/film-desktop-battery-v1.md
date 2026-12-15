# Full desktop rehearsal of the development scenarios

Registered 2026-12-15. This is a separate development exercise from the
[blinded viewer study](../film-study.md). Use the existing ten local
[workflows](../../evals/film_battery/README.md) on Harbor and Folio.
Do not alter the benchmark or silently omit a failed action.

## Question

Can the real Footwork commands perform the full browser development
battery, including forms, pointer interactions and recovery, with
recordings that are playable and linked to independent application
results? Headless scenario tests alone cannot answer this. A genuine
held desktop introduces focus, rendering, ownership and timing
constraints. Some steps may be unsupported or may need explicit
fresh observations before they work.

## Design

Use separate fresh ARM64 Linux VMs from the isolated worker procedure
with their own root disk, no network interface except loopback and a
new empty export directory per boot. Use only the authorized local
Chromium test apps. One ephemeral kiosk with a private profile on
an unprivileged X11 desktop. No input, audio, windows, accounts or
settings from the host. Use the pinned ARM64 planner and driver and
the real CLI, with local checks only. No simulated user, direct DOM
mutation, second browser controller or extra fallback route. Allow
one attempt per scenario per revision per layout. Run focused
development probes first, keep their outcomes and then attempt a
complete frozen revision. Record all refusals and retries separately.
Do not use a heldout split. A new boot always starts a new attempt.

Allow a single X11-window FFmpeg recording with no audio. Confirm
owner, class, viewport, unique client, page, custody and fresh targets.
Preserve the before and after app summary, action record, pointer
trajectory, timing and private original file. Refuse to reuse any
ambiguous state or repeat an input. Read application evidence from the
benchmark's own observer and file checks. Require its original
`verified` decision, including order and exact final state. The task
to recover a recording uses only the fixture's generated canvas and
private loopback WebM. A map button is an allowed alternative to a
map pan. The card task requires a real held button and drag.
The browser stand-ins never count as proof of native-dialog
interaction, cross-process transfer or real recorder recovery.

## Decision rule

The primary metric is the number of scenario and layout combinations
with a verified application result, single delivery per requested
operation, a valid independent movement observation, decoded silent
window video and clean release at the frozen revision, out of twenty.
Report the first attempt and later verified attempts separately.
Any exposed credential, wrong-target mutation, extra input or ignored
uncertainty blocks adoption. Require all twenty before describing full
browser battery coverage. A partial result qualifies only the named
combinations. Preserve any disagreement between the CLI receipt, the
app, the pointer log and the recording. This exercise supplies no
DemoGeek synchronization grade or naturalness preference.

## Amendment · 2026-12-15 · Resolve guest and recorder faults separately

The first complete freeze at `12cf43b9` encountered an Arch kernel
shutdown fault and multiple clips whose reported average frame rate
did not equal the existing 24/1 requirement. Keep its complete results
as the first attempt. The following second test concerns the same
development cases on a replacement guest configuration. It cannot
overwrite the first one or supply a missing case to another batch.

First probe a separate, locally available signed LinuxKit kernel with
the same Arch userspace and two virtual CPUs, using an ordinary-priority
recorder. If that kernel lacks the required built-in drivers or system
services, qualify a compatible packaged kernel in isolation before
freezing. Keep the native application, driver wheel, video geometry,
frame rate, encoder, timing tolerances, app verifier and clean-shutdown
rule unchanged. Do not synthesize frames, edit or re-encode a rejected
file, change media time or replay actions. Use separate, unused disks
and shares for every boot. Record diagnostic attempts separately.

After successful development probes register a new immutable revision
before running all twenty cells in the original order. Require all
twenty in that single batch, including independent manifest reopening.
If the new environment does not address these failures, expect further
frame-rate or shutdown refusals. An accepted batch would demonstrate
coverage on its named configuration. It would neither attribute a
causal effect to one guest parameter nor establish a reliability rate.
Per-case application checks on rejected evidence are diagnostics only.

## Result

The [first frozen batch](../../results/film-desktop-battery-v1-20261215/original.json)
failed the full decision at `12cf43b9`. Twelve attempts met every check,
seven recordings missed the original rate requirement and a separate VM
reported a kernel shutdown fault. The independent readback agreed on every
app outcome.

All twenty [replacement attempts](../../results/film-desktop-battery-v1-20261215/replacement.json)
at `6d73e1c2` met the same requirements, including separate boot
identities and a fresh reopening of the original manifests. The
[case table and limitations](../../results/film-desktop-battery-v1-20261215/report.md)
apply only to this browser battery on the documented configuration. This
does not establish an effect of any single guest parameter, native handoff
coverage, DemoGeek capture alignment or viewer preference.
