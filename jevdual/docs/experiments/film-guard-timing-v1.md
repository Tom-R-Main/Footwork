# Estimate foreground recording checks in the host intervals

Development registration, 2026-12-15, after the
[gap accounting](film-gap-accounting-v1.md).

## Question

How much time between commands goes into synchronous recorder checks?
If these checks explain most host time, the foreground brackets will
cover over half of host time between actions. Otherwise the remaining
work, such as fixture verification, custody calls outside these checks
and file handling, needs separate measurement.

## Design

Instrument only the opt-in, isolated Linux warm recording guest. Reuse
the [same two nine-action journeys](film-focus-transition-v1.md) under
the natural profile, on a fresh Xvfb desktop, browser and synthetic
account-free app for each attempt. Take one Harbor then one Folio on
one clean revision. Keep the detached guest, no host mounts, displays,
credentials, network or devices, recorder binary pair, silent single
scratch window, target and release checks and local-only checks.
No builds or other experiments during recording. Stop on drift, loss
of custody or uncertain input. No replay.

Bracket foreground checks on the calling thread using the same monotonic
clock as the command stamps. Partition each into time before the guard,
display, identity, approved client and page census, fixture, scene, window
and the tail (including recorder status). Other threads must not contribute
timestamps. Avoid per-call file I/O. Store a bounded file of timings only
after the take. Join it to the unchanged command stamps, then check the
export, receipt and reopened project separately. Use only whole checks
contained in the host interval after one command returns and before the
next one starts. Exclude times outside the eight gaps. Publish counts,
durations and digests only. Reject malformed records, negative intervals,
partial or overlapping brackets, gaps which do not add up, missing checks
or differences in the verified command script or application outcome.
Do not turn a failed check into a timing sample.

## Decision

Primary metric is pooled foreground recorder check time divided by the
pooled host time in the eight gaps per take. Require both exports to be
usable before interpreting the pooled value. If over one half, inspect the
dominant check component and whether there are back-to-back duplicate
checks. Otherwise examine host work outside the recorder. Check nine
confirmed effects, both verified focus transitions, single save, seven
decoded moving arrivals, complete release and unchanged project on both
layouts. Preserve the two stationary approaches and unjudged verdict.
This diagnostic authorizes no weakening of the checks, no timing
threshold change and no inference about a viewer's experience.

## Result

Both first attempts at `29e677b3` met the quality controls for this
diagnostic. Foreground recorder checks occupied 99.35% of the pooled host
time inside the action gaps. The scene check was the largest part.
The [breakdown](../../results/film-guard-timing-v1-20261215/report.md)
separates these intervals from command and reading time.
