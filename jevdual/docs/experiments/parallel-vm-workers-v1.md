# Two local recording guests with separate clocks

Development qualification, 2026-12-15. This extends the [single local
worker](portable-linux-worker-v1.md) and [virtual display](portable-linux-vm-v1.md)
checks. Use fresh numbered attempts and retain unsuccessful attempts.

## Hypothesis and alternatives

A real host pool can hand one job to each of two distinct offline
Linux virtual machines, retain exclusive application, display and
recorder custody in each, and collect two playable bundles through
separate scratch exchanges. The hypervisor may lack the necessary
file operations, the launchers may not overlap, the recorder may
not finalize, or one stage may lose custody. A local process or a
pair of containers would not answer this question.

## Procedure

Use two ARM64 guests with separate writable boot disks, their own
unprivileged desktop users and kernel identities. No network devices,
input devices connected to the host, user files, pre-existing profiles,
host display or host directory access outside a fresh private exchange
per guest. Never run a job or artifact received from another party.
Allow only a single fresh empty directory as each guest's read-write
VirtioFS share, under its own private boot directory, separate from
source and state. Use an immutable source disk. Start with a
non-recording exchange test. Require independent identities and check
all content and job IDs on the host. Keep one registered job per guest,
no repeat after uncertainty. Jobs have no credentials, URLs or commands.

Use only signed public packages for the isolated guests. Network is for
package staging only. The first choice is a single disposable Chromium
window per guest on the existing loopback Harbor or Folio fixture, under
a private X server. The recorder must be scoped to the single disposable
app. No audio or other windows. Verify the target and display in each
guest. Use local checks only. If window-specific recording is unavailable,
a generated video test signal may diagnose the recorder, but does not
count as a successful app capture. Check independent playback in the
host and a controlled tampered copy. Leave original bundles private.
Declare isolation as operator-provisioned. Limit each guest to two CPUs,
4 GiB and ten minutes. No host installation or setting change.

## Decision

Primary metric is successful collection of **both** recordings from
overlapping jobs on different guest kernels with a separate private
exchange each. Require distinct boot identities versus each other and
the host. Confirm actual simultaneous activity with a host-observed
barrier inside both running recorder intervals, never by comparing
unmapped guest monotonic clocks. Each recorder must start and finalize,
each operation must produce the expected effect exactly once, the
host must verify all bundle members and decode the media, and both
guests must release their resources and shut down cleanly. Repeated job
IDs and altered evidence must be refused. Report missing evidence,
failed cleanups and non-overlap as such. This establishes neither
DemoGeek cinema quality nor any human preference or security isolation
beyond the explicitly provisioned resources.

## Result

The [attempt history and receipts](../../results/parallel-vm-workers-v1-20261215/report.md)
include both refusals before dispatch and four successful pairs. The
initial revision failed. The final browser readiness revision and a
repeat with the same executable sources both met the registered decision
on fresh boots. The host observed simultaneous recording, verified both
application readbacks and decoded both videos. Each negative control
refused. The worker now reports incomplete recorder shutdowns, omitted
recordings and deadline-truncated waits as failed jobs. Retain the
specific X11/Chromium procedure as a development qualification. No
general playback or perceived quality claim follows.
