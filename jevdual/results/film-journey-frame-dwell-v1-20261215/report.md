# Verified motion over two complete browser journeys

The [registered decision](../../docs/experiments/film-journey-frame-dwell-v1.md)
passed on both first attempts at `590d8b7a`. The [summary](summary.json)
contains the per-layout measurements, source commit, original SHA-256
digests and independent verdicts. All raw recordings remain private.

| Check | Harbor | Folio |
| --- | ---: | ---: |
| Confirmed application effects | 9/9 | 9/9 |
| Field focus transitions | 2 | 2 |
| Saves | 1 | 1 |
| Moving arrivals aligned to the video | 7/7 | 7/7 |
| Worst decoded lag (frames) | 0 | 0 |
| Stationary typing steps | 2 | 2 |
| Cursor samples matched in the video | 150 | 164 |
| Completed guard and recorder checks | 152 | 157 |
| Maximum time between completed checks | 536.19 ms | 479.83 ms |
| Dropped frames | 0 | 0 |
| Reopened project members | 8/8 | 8/8 |
| Deliberately altered copies rejected | 3/3 | 3/3 |
| Take duration | 37.65 s | 40.21 s |
| Time between actions | 18.95 s | 20.74 s |
| Complete frames available for review | 561 | 614 |

The browser selected a filter, scrolled a panel, selected a newly
observed target, navigated to the project form, focused and filled
each field and saved. Both layouts passed the final application checks.
The recorder and worker closed on each layout. Each operation reconciled
37 command stamps, 63 foreground checks and eight separate review windows.
The independent decoder used the original silent 30 fps video and
pinned Adwaita 46 default, hand and text cursor shapes.

The efficient profile requested three nominal frames of rest at 30 fps.
G1 to G5 and G7 to G9 passed in both takes. G6 did not apply on the
single display. Neither text replacement involved a new approach.
These stationary gestures correctly remain unassessed. DemoGeek retained
`capture_verified=false` for each entire journey. Its proof verdict
remains `unverifiable` because local completion used `--no-judge`.
The separate [two-step recordings](../film-filter-frame-dwell-v1-20261215/report.md)
each had two moving approaches and a verified capture.

For reproduction use the [paced guest modes](../../docs/linux-warm-capture.md)
in an isolated Xvfb environment with a fresh profile per attempt.
The long-lived disposable container had exited processes waiting to
be reaped after earlier desktop arms. No live browser, recorder or X
server remained at teardown. The container was stopped and removed.
Use a reaping init for the outer container as well as the per-arm supervisor.

This establishes engineering feasibility in two local apps, with one
attempt each. It gives no viewer preference, production reliability
estimate or matched comparison of complete journey speed. The timestamps
identify candidate review intervals. No frames were removed.
