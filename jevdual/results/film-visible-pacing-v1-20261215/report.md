# When does the viewer see the next action?

The [registered study](../../docs/experiments/film-visible-pacing-v1.md) scheduled 40 first attempts at `8a9f23df`. Keep Flow as the comparison baseline. None of the candidates qualified. The clearest visible change was partial typing in every Mixed field. It also made some waits substantially longer.

- **Mixed** completed all eight journeys. In seven matched pairs against Flow it took 12.9% longer to show the first letters, 35.5% longer to finish the words and 14.9% longer to finish the take. Against Verify, which isolates the typing change, first text took 5.04% longer, complete text 26.3% longer and the take 16.4% longer. Movement posting time differed by less than 0.1% per layout in the latter comparison. The missing Verify partner prevents a full eight-pair assessment.
- **Early** completed all eight. In seven pairs against Flow it saved 0.56 s per journey in look commands and 0.10 s per field to first ink, winning three pairs. The matched takes ran 5.0% longer. Even an otherwise clean 4.4% first-ink improvement would miss the 15% threshold.
- **Discard** added a hold-time read to Flow and kept the fresh look. In five pairs the first text took 2.2% longer and gaps grew 12.1%. Early saved 0.70 s of look time against Discard in six pairs, but only 14 ms per field to first ink. Two of 56 Early reads and one of 42 completed Discard reads exceeded their holds. The largest overruns were 86 and 92 ms. Extra work, direct overruns and scheduling effects cannot be separated by this contrast alone.
- **Verify** preserved fresh checks and batched bus operations. It won two of six matched pairs against Flow. First ink took 16.4% longer and foreground scene checks consumed 0.16 s more per journey. The twelve-app simulation overstates the available savings on a guest with one browser. The mode, phase stamp and frozen implementation identify the treatment, but there was no independent count of bus calls in the recorded takes.

## What the typing looked like

Inspection of adjacent frames from all 16 Mixed fields found a partial word between the empty and complete states. The other 56 completed fields displayed the entire word at once. The intermediate state lasted 10–35 frames (0.33–1.17 s), median 13 frames (0.43 s). These are two short words on two synthetic forms. There was no viewer preference study.

The mean interval between send starts was **513 ms**. Of that time, 65 ms was the intended pause, 292 ms was in the two scene checks, 116 ms was spent inspecting text and caret state, and 40 ms covered the first send and remaining work. These are exclusive span means across 16 fields. They measure host calls rather than display frames. The most useful next comparison would separate the cost of each fresh scene check from the time spent waiting for CPU, while retaining the checks before any further input.

For an example with similar first-ink times of the visible change, compare Folio runs 25 (Flow) and 27 (Mixed) in block three. Both passed the assessed motion checks, and the sums of the two empty-field waits differed by one frame. In block one, compare runs 6 and 4 to see a long Mixed delay. Neither pair replaces the full set.

## Evidence and limits

- All 36 complete journeys registered and reopened as eight-member bundles in DemoGeek. Each confirmed nine actions, two focus transitions and one save. Each rejected three registration edits and six changes to timing, ledger, binding or schedule evidence. All moving arrivals aligned, with zero lost, repeated or superseded frames. Stationary typing remains outside the motion verdict, aggregate capture verification is false and there was no external judge.
- Only **23 of 40** attempts passed every assessed motion gate. Of the completed movies, 13 missed G2 (posting gaps), including seven that also missed G3 (posting latency). Runs 11, 12 and 38 stopped on pointer stalls. Run 13 stopped during recorder monitoring. All four workers exited and released custody. No attempts were replaced.
- Four guest CPUs were fixed to logical CPUs 2–5. No cgroup throttling was reported. The shared host's sampled one-minute load ranged from 5.37 to 72.79. After subtracting each condition/layout mean, guest CPU pressure and first-ink delay had Pearson r = 0.87, compared with r = 0.15 for run index. These are exploratory associations among completed runs. Guest isolation did not eliminate host scheduling variation. Missing attempts also break perfect order balance in the observed pairs.
- The frame clock matters. In run 10 the Name wait was 117 displayed frames, or 3.90 s in the constant-rate movie, but 2.69 s between guest display stamps. The video stream timestamps independently confirm the 3.90 s playback interval. Runs 7 and 31 also had a field with a difference above one frame. Use displayed frames for viewer time and monotonic spans for engineering diagnosis.
- Guest phase stamps were matched to their condition, verified in command order, and joined to ledger holds. The observed send counts match both typed event counts on every completed journey. The guest separately verifies burst receipts before deleting its scratch home. CPU samples are joined by directory and monotonic interval, with a separate digest computed during analysis. They are diagnostic and outside DemoGeek's binding.

[Per-run data](runs.csv) · [Verified measurements](runs.jsonl) · [Aggregate decisions and contrasts](summary.json) · [Time between typing sends](typing.json)

The CSV reports durations in seconds except for columns marked in milliseconds. CPU cores and load are unitless. The JSONL uses timing keys with explicit units. A false condition in the decision object can reflect missing partners even when the observed subset falls within a threshold. Diagnostic ratios below use only available pairs.

## Completed movies

All 40 attempts count toward the decision. Each row below uses the completed movies for that condition. Timing columns are means in seconds. First, complete and partial refer to one field, averaged over Name and City. The last two columns cover the entire journey. The motion column counts takes passing every applicable motion check.

| Mode | Finished | Motion passes | First text | Complete text | Partial word | Eight gaps | Full take |
|---|---|---|---|---|---|---|---|
| Flow | 7/8 | 5 | 2.286 | 2.286 | 0.000 | 9.257 | 24.874 |
| Early | 8/8 | 3 | 2.175 | 2.175 | 0.000 | 9.388 | 25.437 |
| Discard | 6/8 | 4 | 2.244 | 2.244 | 0.000 | 9.732 | 25.229 |
| Verify | 7/8 | 6 | 2.550 | 2.550 | 0.000 | 9.470 | 25.474 |
| Mixed | 8/8 | 5 | 2.587 | 3.104 | 0.517 | 10.481 | 28.750 |

## Matched comparisons

Each pair shares a layout and block. Missing partners are excluded from that contrast and retained as failures for adoption. Ratios divide the first condition by the second. Values below one mean less time. A win means a strictly shorter combined empty-field wait. The three deltas give the change in seconds per field for first text and per take for look commands and foreground scene checks.

| Contrast | Pairs | Wins | First | Complete | Gaps | Take | Δ first | Δ look | Δ scene |
|---|---|---|---|---|---|---|---|---|---|
| early vs flow | 7 | 3/7 | 0.956 | 0.956 | 1.057 | 1.050 | -0.100 | -0.560 | 0.304 |
| discard vs flow | 5 | 1/5 | 1.022 | 1.022 | 1.121 | 1.061 | 0.050 | 0.070 | 0.385 |
| early vs discard | 6 | 3/6 | 0.994 | 0.994 | 0.938 | 0.991 | -0.014 | -0.697 | 0.003 |
| verify vs flow | 6 | 2/6 | 1.164 | 1.164 | 1.051 | 1.044 | 0.372 | 0.016 | 0.156 |
| mixed vs flow | 7 | 3/7 | 1.129 | 1.355 | 1.159 | 1.149 | 0.295 | 0.197 | 0.351 |
| mixed vs verify | 7 | 3/7 | 1.050 | 1.263 | 1.156 | 1.164 | 0.129 | 0.244 | 0.291 |

## By layout

Field values are medians in seconds with the 25th–75th percentile range, using inclusive linear interpolation. Take time is the mean. The sample is too small to estimate tail behavior reliably.

| Layout | Mode | n | Name empty | City empty | Name partial | City partial | Take |
|---|---|---|---|---|---|---|---|
| Harbor | Flow | 3 | 2.80 (2.37–2.93) | 2.17 (2.03–2.45) | 0.00 (0.00–0.00) | 0.00 (0.00–0.00) | 25.593 |
| Harbor | Early | 4 | 2.00 (1.99–2.24) | 2.38 (2.12–2.72) | 0.00 (0.00–0.00) | 0.00 (0.00–0.00) | 25.941 |
| Harbor | Discard | 4 | 2.03 (1.98–2.17) | 1.97 (1.93–2.20) | 0.00 (0.00–0.00) | 0.00 (0.00–0.00) | 23.036 |
| Harbor | Verify | 4 | 2.82 (2.00–4.12) | 2.02 (1.98–2.23) | 0.00 (0.00–0.00) | 0.00 (0.00–0.00) | 25.136 |
| Harbor | Mixed | 4 | 2.58 (1.98–3.35) | 2.25 (2.06–2.65) | 0.48 (0.36–0.62) | 0.57 (0.42–0.82) | 30.752 |
| Folio | Flow | 4 | 2.15 (1.99–2.35) | 2.13 (1.98–2.32) | 0.00 (0.00–0.00) | 0.00 (0.00–0.00) | 24.335 |
| Folio | Early | 4 | 1.98 (1.96–2.00) | 2.03 (1.98–2.08) | 0.00 (0.00–0.00) | 0.00 (0.00–0.00) | 24.933 |
| Folio | Discard | 2 | 2.90 (2.40–3.40) | 1.98 (1.98–1.99) | 0.00 (0.00–0.00) | 0.00 (0.00–0.00) | 29.613 |
| Folio | Verify | 3 | 2.47 (2.22–2.48) | 2.20 (2.03–2.45) | 0.00 (0.00–0.00) | 0.00 (0.00–0.00) | 25.924 |
| Folio | Mixed | 4 | 2.18 (1.96–2.42) | 2.13 (1.94–3.13) | 0.38 (0.33–0.56) | 0.38 (0.33–0.44) | 26.748 |

## Within a visible pause

The three consecutive spans below run from the blue focus outline to the end of the focus action, through the ledger gap, and from the typing action start to first visible ink. Values are mean seconds per field. Boundaries map to the first displayed frame on or after the respective host timestamp.

| Mode | Finishing focus | Gap | Typing before ink |
|---|---|---|---|
| Flow | 0.824 | 0.976 | 0.486 |
| Early | 0.858 | 0.842 | 0.475 |
| Discard | 0.875 | 0.922 | 0.447 |
| Verify | 0.845 | 1.114 | 0.591 |
| Mixed | 0.873 | 1.071 | 0.644 |

## Cost breakdown

Mean seconds per completed journey. The host column includes scene checks. Actions include holds and movement. Within-action phases below are exclusive of nested child spans. Some internal browser and scroll work remains grouped within its enclosing phase.

| Mode | Look | Preflight | Host | Scene | Actions | Holds | Pointer | Read overrun |
|---|---|---|---|---|---|---|---|---|
| Flow | 1.603 | 3.966 | 3.329 | 1.800 | 14.570 | 2.104 | 3.496 | 0.000 |
| Early | 0.981 | 4.224 | 3.685 | 2.040 | 14.980 | 2.108 | 3.453 | 0.016 |
| Discard | 1.562 | 4.183 | 3.697 | 2.040 | 14.541 | 2.107 | 3.361 | 0.015 |
| Verify | 1.583 | 4.021 | 3.526 | 1.897 | 15.037 | 2.107 | 3.412 | 0.000 |
| Mixed | 1.751 | 4.428 | 3.925 | 2.098 | 16.962 | 2.105 | 3.453 | 0.000 |

| Mode | Bind | Observe | Ready | Target | Dispatch | Typing | Result | Confirm | Log | Release | Unattributed |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Flow | 0.197 | 0.554 | 0.003 | 0.012 | 10.116 | 0.402 | 0.000 | 0.016 | 0.015 | 0.000 | 0.334 |
| Early | 0.195 | 0.568 | 0.002 | 0.013 | 10.469 | 0.377 | 0.000 | 0.015 | 0.016 | 0.000 | 0.476 |
| Discard | 0.192 | 0.579 | 0.004 | 0.012 | 10.067 | 0.387 | 0.000 | 0.015 | 0.015 | 0.000 | 0.232 |
| Verify | 0.197 | 0.540 | 0.004 | 0.014 | 10.352 | 0.467 | 0.001 | 0.019 | 0.018 | 0.000 | 0.278 |
| Mixed | 0.213 | 0.610 | 0.009 | 0.024 | 11.566 | 0.945 | 0.001 | 0.018 | 0.021 | 0.000 | 0.326 |

Mean pause in seconds following each of the first eight actions.

| Mode | Orders | Scroll | Closed | Projects | Focus Name | Type Atlas | Focus City | Type Lima |
|---|---|---|---|---|---|---|---|---|
| Flow | 1.337 | 0.864 | 1.103 | 1.469 | 1.018 | 1.581 | 0.935 | 0.948 |
| Early | 1.382 | 1.146 | 1.409 | 1.708 | 0.811 | 1.364 | 0.864 | 0.705 |
| Discard | 1.189 | 1.221 | 1.268 | 2.184 | 0.850 | 1.310 | 0.866 | 0.844 |
| Verify | 1.238 | 0.925 | 1.013 | 1.469 | 1.294 | 1.723 | 0.926 | 0.882 |
| Mixed | 1.464 | 1.036 | 1.100 | 1.457 | 0.960 | 2.095 | 1.214 | 1.155 |

## Scheduling and CPU

| Mode | CPU seconds | Mean cores | CPU pressure ms/s | Throttle ms | Wake p95 ms | VM load 1m |
|---|---|---|---|---|---|---|
| Flow | 39.610 | 1.586 | 70.494 | 0.000 | 0.422 | 2.269 |
| Early | 41.730 | 1.622 | 77.533 | 0.000 | 0.634 | 2.434 |
| Discard | 42.017 | 1.628 | 82.495 | 0.000 | 0.671 | 2.960 |
| Verify | 42.095 | 1.636 | 79.371 | 0.000 | 0.449 | 2.374 |
| Mixed | 49.676 | 1.675 | 93.226 | 0.000 | 1.175 | 2.844 |

Counters use samples nearest the ledger boundaries at 5 Hz. CPU pressure is time with at least one runnable task delayed. CPU use includes the sampler. Process attribution is a lower bound because short-lived tasks and edges can fall between samples. The residual includes those tasks and rounding. The one-minute load, runnable queue and steal ticks are VM-wide. Cgroup memory peak is cumulative over the guest lifetime. Per-take maximum sampled usage is separate. No inference of host scheduling cause follows from these proxies alone.

## All scheduled attempts

| Run | Block | Layout | Mode | Outcome or missed gates | First text (s) | Gaps (s) | Take (s) |
|---|---|---|---|---|---|---|---|
| 1 | 1 | harbor | flow | assessed gates passed | 1.917 | 8.113 | 22.419 |
| 2 | 1 | folio | verify | assessed gates passed | 1.917 | 7.488 | 22.063 |
| 3 | 1 | harbor | early | G2 | 1.933 | 8.283 | 23.054 |
| 4 | 1 | folio | mixed | G2, G3 | 4.017 | 15.237 | 35.608 |
| 5 | 1 | harbor | discard | assessed gates passed | 2.017 | 8.301 | 23.153 |
| 6 | 1 | folio | flow | assessed gates passed | 2.000 | 7.914 | 23.456 |
| 7 | 1 | harbor | verify | assessed gates passed | 3.817 | 12.580 | 29.949 |
| 8 | 1 | folio | early | G2, G3 | 2.067 | 7.759 | 24.419 |
| 9 | 1 | harbor | mixed | assessed gates passed | 2.167 | 9.303 | 25.487 |
| 10 | 1 | folio | discard | G2, G3 | 2.933 | 17.591 | 37.406 |
| 11 | 2 | folio | verify | playback_stall | — | — | — |
| 12 | 2 | harbor | flow | playback_stall | — | — | — |
| 13 | 2 | folio | discard | recording_interrupted | — | — | — |
| 14 | 2 | harbor | mixed | G2, G3 | 2.633 | 8.748 | 29.942 |
| 15 | 2 | folio | early | G2, G3 | 2.017 | 11.596 | 28.700 |
| 16 | 2 | harbor | verify | assessed gates passed | 2.000 | 7.529 | 22.121 |
| 17 | 2 | folio | flow | assessed gates passed | 2.383 | 8.866 | 24.476 |
| 18 | 2 | harbor | discard | assessed gates passed | 1.983 | 7.680 | 21.844 |
| 19 | 2 | folio | mixed | assessed gates passed | 1.950 | 7.203 | 22.351 |
| 20 | 2 | harbor | early | assessed gates passed | 2.100 | 6.614 | 20.705 |
| 21 | 3 | folio | discard | G2 | 1.950 | 7.399 | 21.820 |
| 22 | 3 | harbor | mixed | assessed gates passed | 1.967 | 7.645 | 22.369 |
| 23 | 3 | folio | early | assessed gates passed | 1.933 | 6.939 | 21.816 |
| 24 | 3 | harbor | verify | assessed gates passed | 1.967 | 7.356 | 21.263 |
| 25 | 3 | folio | flow | assessed gates passed | 1.933 | 7.200 | 21.808 |
| 26 | 3 | harbor | discard | assessed gates passed | 1.883 | 7.249 | 21.154 |
| 27 | 3 | folio | mixed | assessed gates passed | 1.917 | 7.530 | 22.601 |
| 28 | 3 | harbor | early | G2 | 2.583 | 7.763 | 23.097 |
| 29 | 3 | folio | verify | assessed gates passed | 2.350 | 10.547 | 28.253 |
| 30 | 3 | harbor | flow | G2, G3 | 2.900 | 11.492 | 28.108 |
| 31 | 4 | harbor | early | assessed gates passed | 2.767 | 17.435 | 36.908 |
| 32 | 4 | folio | mixed | assessed gates passed | 2.400 | 8.946 | 26.432 |
| 33 | 4 | harbor | discard | assessed gates passed | 2.700 | 10.169 | 25.995 |
| 34 | 4 | folio | flow | assessed gates passed | 2.383 | 10.681 | 27.600 |
| 35 | 4 | harbor | verify | assessed gates passed | 3.217 | 10.090 | 27.210 |
| 36 | 4 | folio | early | G2 | 2.000 | 8.717 | 24.800 |
| 37 | 4 | harbor | mixed | G2, G3 | 3.650 | 19.235 | 45.211 |
| 38 | 4 | folio | discard | playback_stall | — | — | — |
| 39 | 4 | harbor | flow | G2 | 2.483 | 10.530 | 26.252 |
| 40 | 4 | folio | verify | G2 | 2.583 | 10.702 | 27.458 |
