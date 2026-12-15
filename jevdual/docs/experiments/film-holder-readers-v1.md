# Can recorded journeys retain positive owner evidence across transient reads?

Development registration, 2026-12-15. The preceding
[command guard comparison](film-command-guards-v1.md) had two interrupted
Harbor recordings. That original decision stands.

## Hypothesis

The temporary HTTP connection to discover a held browser and the closure
of an inspection socket can race a recorder scan that reads sockets before
their owners. Serializing those short intervals in the detached guest and
requiring attribution for every established socket should support both
workflows while retaining the original positive controller evidence.
A transient connection from another route, a slow close or a genuinely
unreadable process can still stop a recording.

## Design

Use the same detached ARM64 X11 guest, profiles, fixed operator pair,
30 fps silent single-window recording and independent verification.
The guest has no host network, display, device, privileges, credentials,
host mounts or external judge. Exercise the original warm controls with
foreground instrumentation on Harbor then Folio once each on one committed
revision. Every attempt starts with a new isolated desktop, home, browser,
app, recording, session and reservation. Use no concurrent builds, benchmarks
or other live runs. Stop on a guard failure without resending input.
Keep a failed attempt in the denominator.

Before capture, reproduce the ordering problems on synthetic peers.
Check that a second client, incomplete scan, expired lock and changed
directory still refuse. During a field read the observer must remain able
to check ownership. Keep all normal recording and CLI checks enabled,
including 63 foreground checks in the 29 between-command intervals,
the independent background observer and its deadline. The 37 command
stamps and eight action gaps must reconcile to the original ledger.

## Decision

Count complete projects that reach independent re-open with continuous
guard coverage. Require two of two on the first attempt and on each
require nine effects, two focus proofs, one save, seven decoded arrivals
within the existing lag budget, the two stationary approaches, three
rejected edits and full release. Report other capture and motion gates
independently. This does not identify the cause of either earlier failure,
qualify performance, change the default or establish a viewer preference.

## Result

At `c786f449` the registered decision failed at 1/2 projects. Neither run
reported an incomplete controller census. Folio refused at Save before
any pointer posts in that approach. Its cause is unclassified. See the
[report](../../results/film-holder-readers-v1-20261215/report.md).
