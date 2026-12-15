# The filter worked twice. Only one recording measured every gate.

Both first attempts at `af0ebccf` scrolled the inner panel by 400 CSS pixels,
selected Closed once, returned the expected rows and retained the result
after recording stopped. Both passed DemoGeek's capture check. **One of
two** passed every applicable gate in the
[registered decision](../../docs/experiments/film-filter-linux-efficient-v1.md).

| Layout | Moving arrivals | Decoded lag | Display instants during each dwell | G5 dwell | G7 timing | Frames lost |
|---|---:|---:|---|---|---|---:|
| Harbor | 2/2 | 0 frames | 2, 2 | Pass | Pass | 0 |
| Folio | 2/2 | 0 frames | 2, 1 | Unassessed | Pass | 0 |

The second Folio dwell lasted 60.01 ms. At 30 frames per second its
actual interval contained just one distinct display timestamp. G5 needs
two decoded positions to measure drift. DemoGeek permits an unassessed
dwell when the mandatory capture checks pass. The development decision
requires the measurement. All other applicable gates passed on both.
G6 has no display seam here.

Both controls on each layout were 42 points high. Each movement used the
measured target rectangle, a 42-point effective width and the unchanged
Fitts coefficients. Both projects reopened all eight original members
and rejected three edited members each. The two session verdicts remain
`unverifiable` under local-only checks. These were two isolated X11 layouts
of one fixture. No person assessed the recordings.

See the [timings, gate states and project digests](summary.json).
Recordings, application content and raw command records remain private.
