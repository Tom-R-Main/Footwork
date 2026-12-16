# Preparing the next observation during a filmed journey

The [registered comparison](../../docs/experiments/film-early-journey-v1.md) failed. Keep Early opt-in. [Redacted measurements](summary.json) separate the first attempts from the subsequent viewing set. No film was sped up, trimmed or spliced.

## Original four attempts at 56629c8d

| Layout | Mode | Actions confirmed | Eight gaps (s) | Take (s) | Failed motion checks |
| --- | --- | ---: | ---: | ---: | --- |
| Harbor | Flow | 9 | 14.709 | 31.926 | None |
| Harbor | Early | 9 | 14.752 | 33.296 | G2, G3 |
| Folio | Early | 6 | incomplete | incomplete | No export |
| Folio | Flow | 9 | 10.786 | 27.925 | G2, G3 |

On Harbor, time inside gap look commands fell by 0.842 s. Preflight grew by 1.017 s. One early read ran about 33 ms past its hold. The checks and action spans vary, so this pair cannot isolate the effect of the earlier read. Timing differences here include all work between the corresponding ledger boundaries.

Early Folio stopped at recorder status following the first typing action. The recorder reported a helper poll timeout and a monitoring gap. The worker exited and released custody. There is no comparable full take, so the original pooled ratio is undefined. The missing take remains a failure. Host load varied and no cause has been established for the timeout.

## Separate viewing set at 1c842aea

Only the experiment and notebook changed between revisions. The four new sessions ran in the same order. The comparison player uses these four originals at 1× speed, aligned either at the start of each file or at a selected action. Ledger times exclude the recorder's additional lead and tail frames.

| Layout | Mode | Eight gaps (s) | Longest gap (s) | Inside actions (s) | Holds within actions (s) | Movement posting (s) | Take (s) | Frames | Failed motion checks |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Harbor | Flow | 8.559 | 1.563 | 14.137 | 2.108 | 3.169 | 23.690 | 734 | G2 |
| Harbor | Early | 6.806 | 1.174 | 13.560 | 2.113 | 3.167 | 22.525 | 694 | None |
| Folio | Early | 12.068 | 2.260 | 18.652 | 2.109 | 3.734 | 32.219 | 1,024 | G2 |
| Folio | Flow | 8.366 | 1.404 | 14.849 | 2.106 | 3.736 | 24.127 | 744 | G2, G3 |

Harbor shortened every gap, with the largest reduction after opening Projects. Folio lengthened every gap, especially between focusing City and the type command. Pooled inter-action time increased 11.5% and elapsed take time increased 14.5%. The same decision rule would reject this set too.

Thirteen of fourteen reads finished within their holds. The exception overran by 43 ms. Gap time inside look commands fell by 0.842 s in Harbor and 0.351 s in Folio. On Folio the host work between commands grew by 2.001 s and preflight by 1.855 s. Time inside actions grew by another 3.803 s. A comparison of one pair per layout cannot separate layout effects from run order, scheduling or recorder load.

### Pause after each action, in seconds

| Previous action | Harbor Flow | Harbor Early | Folio Flow | Folio Early |
| --- | ---: | ---: | ---: | ---: |
| Open Orders | 1.347 | 1.124 | 1.378 | 2.024 |
| Scroll | 0.703 | 0.578 | 1.031 | 1.146 |
| Select Closed | 0.827 | 0.803 | 0.891 | 1.305 |
| Open Projects | 1.563 | 1.042 | 1.404 | 1.667 |
| Focus Name | 0.919 | 0.698 | 0.828 | 1.014 |
| Type Atlas | 1.435 | 1.174 | 1.364 | 2.260 |
| Focus City | 0.900 | 0.717 | 0.744 | 1.736 |
| Type Lima | 0.865 | 0.671 | 0.726 | 0.916 |

### What changed on screen

| Empty focused field | Flow frames | Early frames | Flow (s) | Early (s) |
| --- | ---: | ---: | ---: | ---: |
| Harbor Name | 66 | 58 | 2.20 | 1.93 |
| Harbor City | 67 | 58 | 2.23 | 1.93 |
| Folio Name | 65 | 78 | 2.17 | 2.60 |
| Folio City | 58 | 111 | 1.93 | 3.70 |

This exploratory count includes time within both actions, from the visible focus ring to the first visible text. In the private player choose Focus City and Play both. In Folio, the additional empty-field delay is 53 frames. All four recordings show the closed-order list, the focused input, both typed values and the saved project.

To reproduce with the private originals, decode all frames in order at 1920×1080 in RGB24. Use zero-based display indices and 30 fps. For Harbor use x=280 and y=545 for Name or 661 for City. For Folio use x=1000 and y=496 or 612. Starting at each focus action, count blue pixels (blue minus red above 80) at y+2 from x+65 through x+144. Require at least 64. Count dark pixels (red below 140) from x+74 through x+133 and y+24 through y+50, away from the initial caret. Require at least eight. Use the first of three consecutive qualifying frames for each cue. Inspect the preceding and matching frames for both cues. The frame indices are in each viewing arm's `displayed_fields` object in [summary.json](summary.json).

## Evidence and limits

Across the two sets, all seven completed exports registered and reopened in DemoGeek with eight matching members each. The guest confirmed nine actions, two focus transitions and one save per completed journey. Every completed take aligned seven moving arrivals and reported zero lost, repeated or superseded frames. G2 measures gaps between pointer posts and G3 measures posting latency. These can fail even with aligned arrivals. The two stationary typing steps remain unassessed for motion. Aggregate capture verification remains false and external judgment is absent. Each complete bundle also rejected the three edited registration controls and six independent changes to command, guard, ledger, source, member and schedule evidence.

These were silent, synthetic, isolated Ubuntu X11 recordings with Chromium, the efficient profile and 30 fps. There was no viewer study. No host, app or model gained qualification. Keep Flow as the baseline. Before changing scheduling, repeat counterbalanced pairs under measured load and time preflight and host checks individually. Preserve independent fresh observations at verification and dispatch.
