# Frame-aware dwell on a 30 fps operator recording

The [registered decision](../../docs/experiments/film-filter-frame-dwell-v1.md)
passed at `0329ee35`. All four expected moving dwells contained three
distinct in-range display instants on decoded recordings and passed G5.
The declaration alone was never counted as evidence.

| Layout | Actual dwell (ms), scroll and click | Display instants | Decoded lag (frames) | Applicable gates |
| --- | --- | --- | ---: | --- |
| Harbor | 100.053, 100.017 | 3, 3 | 0 | Passed |
| Folio | 100.014, 100.021 | 3, 3 | 0 | Passed |

Each first attempt produced a single 400 CSS px panel scroll followed by
a fresh selection. The app verified the selection after capture. Both
projects reopened eight original members. Each rejected three controlled
edits. Both captures were verified with zero frame loss. The display seam
gate did not apply. The full proof remains `unverifiable` because the
application verdict was intentionally unjudged. There were no participants
or external calls.

The [previous Folio result](../film-filter-linux-efficient-v1-20261215/report.md)
remains a missed dwell on the 60 ms base. The new modes explicitly request
`--performance-profile efficient --capture-fps 30`. Session defaults and
verification thresholds are unchanged. One pair establishes feasibility,
with no estimate of the change in success probability.

The [summary](summary.json) contains durations, dimensions, original hashes,
frame counts and independent gate outcomes. Raw media stays private.
To reproduce in a [prepared isolated guest](../../docs/linux-warm-capture.md),
use the cold modes `capture_dwell_harbor` and `capture_dwell_folio`
instead of the warm journey modes and the full registered revision.
