# Motion profiles, protected regions and voluntary parking

Phase 1 motion for filmed sessions (`--pointer-motion filmed`). Everything here is opt-in: a take
whose record has no `profile`, or `profile: "legacy"`, plans, admits, dwells and records as it did
before, plus three additive record keys (`gesture_id`, `planning`, `dwell`; see
[pointer records](pointer-records.md)). Notebook: `docs/notebook/2026-12-14-motion-profiles.md`.

This package owns `jevdual.performance` and the `Filmed` API below. Session wiring (a `start`
flag, a `profile` command, when to call `voluntary_park`, timeline correlation) belongs to the
session and is not in this package.

## Profiles (`jevdual.performance`)

| name | timing | arcs | dwell s | type ms | reading s | scroll px / interval s / settle s | target bounds | reduced motion | voluntary park |
|---|---|---|---|---|---|---|---|---|---|
| `legacy` (default) | DELIBERATE | .18 .1 .05 0 | 0.18 | 65 | 0 | 100 / .05 / .15 | no | no | no |
| `efficient` | FITTS | .1 .05 0 | 0.06 | 25 | 0.2 | 160 / .03 / .1 | yes | no | no |
| `natural` | STEADY | .18 .1 .05 0 | 0.18 | 65 | 0.6 | 100 / .05 / .2 | yes | no | no |
| `presenter` | CALM | .18 .1 .05 0 | 0.45 | 110 | 1.2 | 60 / .08 / .4 | yes | no | yes |
| `precise` | DELIBERATE | .05 0 | 0.25 | 65 | 0.4 | 40 / .06 / .25 | yes | no | no |
| `reduced-motion` | DELIBERATE | 0 | 0.12 | 65 | 0.6 | 200 / 0 / .2 | yes | yes | no |

These are recorded starting points; changing one is a settings change (CONTRIBUTING.md).

- `performance.PROFILE_NAMES`: accepted names, `legacy` first.
- `performance.resolve(name) -> MotionProfile`: `None` or blank means `legacy`; case, `_` and `-`
  are normalized. Anything else raises `performance.UnknownProfile` (a `ValueError`, `code ==
  "profile_unknown"`).
- `MotionProfile.to_record()`, `performance.describe()`: JSON-safe settings for logs and `--json`.
- `scroll` and `reading_pause_s` are settings for whoever delivers wheel input or paces a script;
  `Filmed` itself does not scroll or read.

## `Filmed`

- `configure_profile(name) -> MotionProfile`: sets `profile`, `timing`, `arcs`, `dwell_s`,
  `type_delay_ms`; an unknown name raises and changes nothing. Persisted in `to_record()`;
  `from_record()` of an older record loads as `legacy`.
- `performance() -> MotionProfile`: the take's resolved profile.
- `approach(frame, label)`: still ends exactly on the centre of `frame` (the hit-tested point). On a
  target-aware profile `frame` is also handed to the planner as `CursorMotionRect`; on `legacy` the
  planner request is the same as before. A frame that does not hold the centre is refused
  (`target_rect_mismatch`). The gesture record gets `target_rect` in every case.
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
- `scroll` and `reading_pause_s` are read by callers; this package does not deliver wheel input.
