# Motion profiles, protected regions and voluntary parking

Choose a profile at session start with `--pointer-motion filmed --performance-profile natural`.
Omitting the profile keeps the legacy behavior. A profile changes presentation only. The
application, target, permission and result checks still apply.

Use `footwork --json schema start` to inspect `data.performance_profiles`. The driver
and the machine-readable schema use the same settings in `jevdual.performance`.
`performance.resolve(name)` returns a profile and `performance.describe()` returns
all six. A blank name resolves to legacy. Unknown names raise `profile_unknown`.

## Pointer and reading time

| Profile | Planner | Arc magnitudes in order | Dwell in seconds | Reading hold in seconds |
|---|---|---|---:|---:|
| legacy | DELIBERATE | .18 .1 .05 0 | .18 | 0 |
| efficient | FITTS | .1 .05 0 | .06 | .2 |
| natural | STEADY | .18 .1 .05 0 | .18 | .6 |
| presenter | CALM | .18 .1 .05 0 | .45 | 1.2 |
| precise | DELIBERATE | .05 0 | .25 | .4 |
| reduced-motion | DELIBERATE | 0 | .12 | .6 |

All five named profiles pass target bounds to the planner. Reduced motion requests
the planner's simplified path. The dwell comes before dispatch. Reading holds begin
after an explicit wait observes its result. `--hold-ms` overrides the reading hold.
Neither pause implies a successful application action.

## Declaring a recording rate

On Linux and macOS, add `--capture-fps RATE` when you know the intended recording
rate. For example, this starts a filmed browser session for a 30 fps recording.

```sh
footwork browser start "Show the filter" --session ./filter-take \
  --mode exclusive_desktop --pointer-motion filmed \
  --performance-profile efficient --capture-fps 30
```

The rate must be a finite number from 12 through 240, including fractional rates
such as `29.97`. Choose a profile explicitly. The default and `legacy` reject the
option. Omit the rate to keep the original profile dwell. The bounds and required
options are available in `data.capture_fps` from `footwork --json schema start`.

After a moving approach, the planned pause in seconds is
`max(profile.dwell_s, 3 / capture_fps)`. At 30 fps this extends the efficient
pause from 60 to 100 ms and leaves the natural pause at 180 ms. A pointer
already on the target stays still and its arrival remains unassessed. Parking,
reading holds, typing, wheel pacing and permissions keep their usual behavior.

The flag neither starts a recorder nor verifies any frames. A
[30 fps recording](../results/film-filter-linux-efficient-v1-20261215/report.md)
contained just one distinct display timestamp during a 60 ms pause. Reserving
three frame periods gives the recorder more time. The existing checks still
need decoded positions to assess drift.

With the option set, a moving approach's `dwell` in the gesture record and
private pointer export adds `capture_fps`, `base_dwell_s` and `minimum_frames`
(3) alongside `planned_s` and the elapsed `actual_s`. The frame count describes
the request. The measured time can differ, for example after an interruption.

## Wheel and phrase pacing

| Profile | Relative wheel increments | Minimum interval in ms | Graphemes per burst | Within word / word / phrase / line pauses in ms |
|---|---|---:|---|---|
| efficient | 2 3 3 2 | 36 | 6 5 7 | 30 / 65 / 130 / 175 |
| natural | 1 3 4 3 2 1 | 48 | 3 2 4 3 | 65 / 115 / 235 / 310 |
| presenter | 1 2 3 4 4 3 2 1 | 75 | 3 4 2 | 85 / 160 / 360 / 475 |
| precise | 1 2 2 2 2 2 2 1 | 60 | 1 2 1 | 90 / 145 / 250 / 330 |
| reduced-motion | 1 1 1 1 1 1 | 90 | 12 | 20 / 40 / 90 / 120 |

The legacy profile has no filmed wheel or phrase schedule. The browser rounds
cumulative wheel distances to whole CSS pixels, skips zero increments and waits
for each measured offset. A slow observation can extend the interval. The final
position is checked again. For example, a natural scroll of 140 CSS pixels uses
10, 30, 40, 30, 20 and 10 when the full requested distance is available.

[Phrase typing](filmed-typing.md) preserves graphemes and actual text. Its first
insertion has no pause. Word and line breaks can shorten bursts. The separate
`type_delay_ms` value applies to native single-call typing routes that accept
a character delay. Protected inputs never become demonstrative typing samples.

## Result placement

Declare one or more viewport rectangles with repeated `--keep-out X,Y,W,H` options
and allowed landing sites with `--rest-candidate X,Y`. A caller that knows the
result rectangle can request `footwork park --reveal X,Y,W,H`. Use
`--hover-dependent` for a result that would disappear if the pointer left it.
The CLI checks the request on any profile. The API's default voluntary behavior
is enabled only for `presenter`.

## `Filmed`

- `configure_profile(name, *, capture_fps=None) -> MotionProfile` sets `profile`,
  `timing`, `arcs`, effective `dwell_s`, `type_delay_ms` and the optional rate.
  Omitting the rate clears a previous declaration. Invalid settings leave the
  take unchanged. `to_record()` omits an unset rate and `from_record()` checks a
  declared rate against the profile and effective pause. Records from before
  profiles load as `legacy`.
- `performance() -> MotionProfile`: the take's resolved profile.
- `approach(frame, label, at=...)` defaults to the center of a visible target. A named
  profile can supply an interior landing point. The planner still gets the original
  rectangle. A point outside the target is refused. A legacy request keeps its original
  center and planner behavior. Both record `target_rect`.
- On eligible simple buttons in an owned, non-private browser, `natural`, `presenter`
  and `precise` can place the hand clear of the caption. An isolated read measures
  rendered text and returns only a candidate index. The current ref must still hit the
  chosen point before and after movement. A custom cursor footprint skips this aid.
- `protect(*rects)` / `protected`: any number of protected regions (screen points). Each planned
  segment is clipped against each region grown by `cursor_footprint` (`grow`, `segment_hits_rect`),
  so a step that jumps a thin region, or a cursor image that hangs into one, is refused. Codes:
  `target_in_protected`, `footprint_covers_protected`, `path_crosses_protected`. The legacy
  `keep_out` keeps its sample-only check on `legacy` and joins the segment check on every other
  profile.
- `cursor_footprint`: `(dx, dy, w, h)`, the cursor image relative to its hotspot; `None` (default) is
  a point cursor. No default image size is assumed.
- `rest_candidates`: rest points for voluntary parking, besides `rest`.
- `await voluntary_park(result, *, hover_dependent=False, candidates=None, force=False) -> dict`:
  after an action, move off its result if the cursor covers it. Returns
  `{kind, moved, reason, profile, result_rect, rejected[], from?, to?, gesture_id?, gesture?}`.
  `reason` is one of `hover_dependency` (checked first: no pointer read, no post),
  `profile_disabled` (only `presenter` parks unless `force`), `take_ended`, `no_result_rect`,
  `result_clear`, `no_rest_candidates`, `no_admissible_rest`, `parked`. Candidates are tried nearest
  first; each refusal is listed with `covers_result`, `covers_protected`, `path_reenters_result` or
  the admission's refusal code. A pointer someone else moved still ends the take
  (`pointer_moved_idle`), as on every filmed move.

## Limitations

- On the planner's reduced-motion path the pinned planner accepts the target bounds
  (`planner_target_known: true`) but returns the same samples as without them.
- Voluntary parking checks re-entry over the result only for the arc that admission picks first; a
  candidate refused for re-entry is not retried on the mirrored arc.
- Protected regions and footprint are static per take; nothing tracks a region that moves.
- The standard hand and arrow margin is a composition aid for plain buttons. Small
  buttons and unsupported markup can retain the center. Check the actual recorded
  hand, especially with enlarged or customized system cursors.
