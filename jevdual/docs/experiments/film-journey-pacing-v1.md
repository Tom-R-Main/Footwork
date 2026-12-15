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

## Amendment before the first measured arm, 15 December 2026

The baseline is `b1618d5bc2dd6dfd2b006a5e21e2533ac018d037` in
`capture_paced_harbor` / `capture_paced_folio`. The candidate code is
`b67dd8dda80e3e714b62f3abdd4955f36436be0e` in
`capture_flow_harbor` / `capture_flow_folio`. Run it at the commit that
adds this amendment, with identical source and a fresh output name. Neither
of the two Harbor setup diagnostics at `e6225957` and `b67dd8dd` enters the
comparison. The candidate combines the existing command guard schedule
with the rated profile, a persistent isolated X11 reader and pipelined AT-SPI.
There should be 45 full foreground checks between actions compared with 63.
Keep all 37 commands, every readback and the 300 ms independent observer.

The guest uses Ubuntu 24.04.5 ARM64, Python 3.12.3, Jeepney 0.9.0, AT-SPI
2.52.0, Xvfb 21.1.12, the pinned local CUA wheel, and Chrome for Testing
160.0.8195.19. Pin the recorder and browser for the entire series.

| Component | SHA-256 |
| --- | --- |
| Ubuntu image | `562111b88caa79c71391c0c4d3c2114a7d5c35915c20561fd893cb1e07929e6b` |
| Chrome | `efca349dce367922c6f7c5542ceac52f0af9325f1531988e4c26706a954d37b6` |
| CUA wheel | `5f4b6b5f86fa1c06c842e7e0b8ff27a305dd4f33524edfbc03ae682fe565a27c` |
| capture-helper | `75d6de42e8c009a0db3b115661462ac9f826c14146326715d2d25f0b77267b83` |
| capture-mcp | `119a179d9d3a913decafd649c665d196a912fb8cf44dfca88b629401c3a5356f` |

## Result

The [first attempts](../../results/film-journey-pacing-v1-20261215/report.md)
at `b1618d5b` and `a4ae20dd` met the rule. The pooled ratio was 0.4222.
Both inter-action time and elapsed take time decreased on both layouts.
All four projects reopened with the required negative controls. Adopt
the new schedule for these two rated X11 development recordings.
Stationary typing remains unassessed on film and viewer preference is open.
