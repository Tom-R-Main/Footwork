# Inter-action time on two recorded workflows

Registered on 15 December 2026. This is a development comparison of the
Linux X11 recording route. It uses neither the fixture heldout nor real accounts.

## Hypothesis

Much of the pause after a confirmed action is spent rechecking the browser's
scene. Faster fresh inspections and a less redundant command schedule should
shorten the gaps while preserving on-screen input and independent outcomes.
If true, both layouts get faster without shifting the cost inside the actions.
If interpreter, browser or scheduler delays dominate, the time target will be
missed or an arm will refuse.

## Design

Use `b1618d5b` and one named, committed candidate. Before the first measured
attempt record the exact candidate, versions and modes. Separate diagnostics
and synthetic fault tests from the comparison. Keep their failures. No
replacement attempt, pooling a revised command with the original, or changing
the media. A changed implementation needs a new registration.

In a disposable Ubuntu ARM64 environment with at most four cores and 4 GiB,
run Harbor baseline then candidate, Folio candidate then baseline. Each arm
gets a new private home, Xvfb, browser, fixture, reservation and recording.
Reap every arm. Package setup can use the network before any repository files
are transferred. Test execution requires zero network interfaces except local
loopback, no mounts, host display, credentials, elevated permissions, devices
or external judge. Don't run builds alongside measured arms.

Use the efficient profile, 30 fps floor, same recorder and Chromium binaries,
warm commands and measurement of foreground checks. The journey must keep
the two focus probes, verified single save, nine effects, independent observer
and application checks, fresh look, preflight and dispatch guards, per-input
ownership, pauses and release. No reusing observed scene results between
commands. Keep the recorder watchdog, its three-second limit and independent
deadlines. Boundaries are unmodified action_start and action_end rows.

## Primary measure and adoption

The primary metric is summed candidate inter-action nanoseconds over summed
baseline inter-action nanoseconds. Each arm has eight gaps. Accept at most
0.70, with improvement on each layout, and require a lower total take time
on both layouts. Report the per-gap distribution, count and duration of checks,
and overall action spans. Do not infer a population effect from single attempts.

All arms must complete their first attempt. Require verified real application
readbacks, closed takes and drained custody, command and check stamps, one
reopened eight-member project per recording and rejection of three altered
copies each. Require seven aligned arrivals, two stationary unassessed typing
steps, zero lost frames, G1 through G5 and G7 through G9 passing. G6 does
not apply on one display. Keep the partial capture status and local-only proof
verdict. Any failed arm fails adoption. Preserve each failure and investigate
separately. Viewer preference, arbitrary apps and other hosts remain unqualified.
