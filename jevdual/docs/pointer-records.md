# Filmed pointer records

`footwork park X Y --session S` (an initialized native `--pointer-motion filmed`
session) appends one compact JSON line to **`S/pointer-gestures.jsonl`**. `point`,
automatic approaches before actions, and filmed drags use the same file. The old
summary/stdout and latest-50 summary list are unchanged; the separate JSONL has no
retention cap. A filmed start reserves the desktop, and a reserved session cannot
be restarted in place: start each take in a fresh session directory, after
`footwork control yield TOKEN` for the previous one. A refused start leaves the
old file intact. No filesystem work runs per sample.

Each line has `schema: "pointer_gesture/1"`. This is the D1 series subset of the
pointer-motion plan's proposed record, not a claim that all of plan section 3.6
is implemented (planner provenance is now recorded as `planning`; the series hash
remains future work).

- `clock`: `CLOCK_UPTIME_RAW` on macOS (convertible to mach host ticks with the
  machine's timebase) and `CLOCK_MONOTONIC` on Linux (matching DemoGeek Linux
  `capture-helper` `frames.json` `timebase = 1/1` host ticks directly with zero
  epoch offset; see the
  [Linux real-pointer acceptance report](../results/linux-real-pointer-acceptance-20261129/report.md));
  `timestamp_unit`: `ns`.
- `recording_started_ns`: recording-context start before display metadata reads.
  `playback_started_ns`: scheduler start for a planned move, or the first owned
  post boundary for a drag/one-shot. It is null for no-input and opaque SDK rows.
  `t0_ns`: scheduler motion-start anchor; for a drag, this is **after** its
  button-down/press hold; for an owned one-shot, the first post boundary. The scheduler still uses its original
  `time.monotonic()` clock; a bracketed clock pairing maps its start into the
  platform trace clock (`CLOCK_UPTIME_RAW` on macOS, `CLOCK_MONOTONIC` on Linux).
  `clock_mapping_uncertainty_ns` is the width of that pairing interval (`0` on direct
  trace-clock one-shots and zero-motion records such as `place`, `title_bar_click`, and
  `<1 pt` approaches that perform no scheduler clock conversion).
- `planned_samples`: objects `{t_ns,x,y}` at absolute scheduled trace-clock times. The
  initial start sample is admitted but is not posted again. `posted_samples`:
  `{t_ns,post_returned_ns,x,y,event,backing_scale}`. For the real macOS Quartz
  poster, entry/return bracket **CGEventPost**; for Linux real-pointer posters
  (`WlrVirtualPointerPoster`, `PortalRemoteDesktopPoster`, `XTestPoster`), they
  bracket the native Wayland/portal/XTest post call; fake posters bracket the
  fixture method. `posted_basis` says which. Events include `move`, `down`,
  `drag`, `up`, `warp`. They prove posting calls, not OS delivery or the
  continuous physical path.
- `start`, `requested_target`, `final_location`: `[x,y]` in global screen points
  (macOS global points or Linux compositor logical coordinates);
  `final_measured_ns` dates the fresh final pointer read. Moves measure after
  their existing dwell; drag measures after its existing settle/release. No new
  wait or pointer correction is introduced. A final read is not arrival proof.
- `space`: `{coordinates:"global_screen_points",origin:"top_left",unit:"pt"}` on macOS
  and `{coordinates:"compositor_logical",origin:"top_left",unit:"logical_px"}` on Linux;
  `window_origin`, `content_origin`: recorded filmed geometry used for viewport
  CSS-pixel conversion at 100% zoom. `displays`: actual active display IDs,
  global logical bounds and each display's backing scale (`NSScreen.backingScaleFactor`
  on macOS; compositor output scale such as `1.25` on fractional-HiDPI Wayland on Linux);
  root `backing_scale` is the requested target's display scale, and each posted sample
  names its own scale. These metadata are read before playback, not per post.
- `outcome`, `posted`, `max_gap_s`, `lateness_s`, `causes` retain player results;
  `post_errors` means a call raised and delivery of that attempt is unknown.
  Partial successful calls are kept when playback aborts or raises.
- `gesture_id`: a UUID4 unique to the gesture, also on the session's own gesture
  record (`filmed.gestures`, the `point` log entry), on each `glide` leg and on the
  `drag-points` report, so a timeline can name the same gesture.
  `planning`: present when a planned path was played: the planner
  (`cua_driver.plan_cursor_move` and its installed version), `timing`, `arc`, `seed`,
  `target_rect` (the bounds handed to the planner, null when none), `reduced_motion`,
  `planned_duration_s`, the planner's own `planner_target_known`/`planner_arrival_t`/
  `planner_duration`, and for filmed moves the `profile`, `arcs_tried`, `arcs_rejected`
  (with why), `protected_regions` and `cursor_footprint`. `dwell` on a filmed move is
  `{planned_s, actual_s}`, the pause on the target as measured on the scheduler clock.
  All three are additive: the schema string, `motion_telemetry` and the sample lists
  are unchanged. See [motion profiles](motion-profiles.md).
- `completeness:"complete"` means owned post capture is complete;
  `geometry_complete` independently identifies missing display metadata.
  `completeness:"post_error_outcome_unknown"` marks an uncertain failed post.

**Current SDK gap.** A filmed hover still does its ordinary CUA `move_cursor`
after its approach, and explicit foreground click uses CUA's native click.
Those SDK internals do not expose their samples. Their additional lines have
`completeness:"unavailable_sdk_samples"`, `planned_samples:null`,
`posted_samples:null`, raw `call_started_ns`/`call_returned_ns`, and measured
before/after locations. They are **not complete D1 paths**. Capture requires a
separate native SDK telemetry build; nothing substitutes or refuses those inputs.
The owned title-bar fallback records its down/up and restore warp separately.

Recording failures print `pointer recording failed` on stderr and do not change
the pointer action's existing outcome. No success should be inferred for a
missing or incomplete artifact. The JSONL may hold page labels and geometry;
it belongs with private take traces rather than published source fixtures.

## A drag between two points (`drag-points`), standalone or with `--session`

`footwork drag-points X0 Y0 X1 Y1 --mode exclusive_desktop [--session DIR] [--record FILE]`
appends the same `pointer_gesture/1` line to `FILE`, with `kind: "drag"` and
`label: "drag-points"`. When `--session DIR` points to an active filmed session, `drag-points`
inherits the session's `window_origin`/`content_origin` geometry and defaults `--record` to
`DIR/pointer-gestures.jsonl` when `--record` is omitted; genuinely windowless invocations
without a filmed session keep `window_origin` and `content_origin` as `[null, null]`. Its points
are already global screen points. Only the drag is recorded (`down`, the `drag` posts, `up`);
the approach to the start, when there is one, is not. Each `pointer-gestures.jsonl` drag record
also persists boolean `claim_kept` and `extra_release` so downstream proof consumers can
distinguish clean `outcome: "dropped"` drags (`claim_kept: false`, `extra_release: false`) from
aborted or held-button drags. The command's own JSON on stdout gives the press and release points
and the raw-uptime time of the call that posted each (`pressed_ns`, `released_ns`), which are
post times, not delivery. A drag stopped before the press writes its line with
`outcome: "not_pressed"` and no posted samples.

The command's exit says how far it got, and the JSON says the rest:

| Exit | Meaning | In the JSON |
|---|---|---|
| 0 | Pressed at the start, released at the end, the button reads up. | `outcome: "dropped"` |
| 4 | Nothing was posted. | `outcome: "refused"`, `code`, `reason` |
| 5 | The pointer was moved; the button was never pressed. | `outcome: "approach_aborted:<cause>"` |
| 6 | Pressed, and released otherwise than asked; the button reads up. | `outcome`, `released_at`, `escape_sent`, `stopped_by`, `error`, `extra_release` |
| 8 | Pressed, and the command cannot say the button is up. | `claim_kept` (the registry token), `button_up`, `releases_posted` |

After exit 8 the desktop stays claimed in the coordination registry, and every other
owner of it is refused, until someone has looked at the button and run
`footwork control recover TOKEN --input-cleaned`. The command comes to exit 8 only after
posting a second release where the pointer is: when no release's post returned, when
the button still read down 250 ms after one did, or when the button could not be read
(`button_read_error`). From the moment the press is dispatched the claim is kept unless
the command knows that nothing was pressed or that the button reads up after a posted
release.

A session's `footwork do drag` uses the same engine. When neither post of its release
returns, its command's claim is kept in the same way, and the receipt's error begins
with the recover command and the token.

`no_stop_signals` (exit 4) is refused for the same reason: the command cannot take the
stop signals when it is not on its process's main thread.

### Where the press goes

`--app NAME` is required unless inferred from `--session DIR`. It names the application both points are in. The command
presses only when a recipient hit test at the start point and at the end
point both find that application (system-wide accessibility on macOS; Hyprland
active-workspace window/overlay-layer IPC—with optional `FOOTWORK_IGNORE_OVERLAY_NAMESPACES`
for known pass-through overlays—or X11 stacking geometry on Linux). It
reads them before anything is posted and again immediately before the press. On
Wayland/portal backends that cannot query global OS button state after an errored
release, `left_button_down()` fails closed (`button_state_unreadable`) so exit 8
retains the desktop claim until manual recovery.

| Refusal | When |
|---|---|
| `app_required` (exit 4) | No `--app`. |
| `point_covered` (exit 4; exit 5 as `approach_aborted:point_covered` after an approach) | A hit test at one end found another application: a system prompt, an alert, another application's window. `reason` names the end, what was found and what was named. |
| `recipient_unreadable` (exit 4 or 5) | The hit test could not be read. |

What this does and does not establish:

- It refuses a press where the hit test finds a system prompt or another application at
  either end. The names are compared as names (case apart; "Chrome" is taken for "Google
  Chrome"), not as the registry compares resources: Chromium is not Google Chrome.
- It does not refuse for a window that only overlaps a point and passes input through
  (a dictation or recording overlay): the hit test does not find such a window.
- It is accessibility's answer at two points at two moments. It is not the event
  system's own routing, it does not cover the path between the points, and a window that
  appears after the second reading is not seen.
- It establishes the application, not what inside it is at the point. A menu, a popover
  or a dialog of the same application passes. That is the caller's to know.

A caller filming a take should still look at the screen before it starts. The command's
own check narrows what that look has to catch at the two points; it does not replace it.

SIGINT, SIGTERM and SIGHUP stop a drag the way foreign input does (Escape, then one
release where the drag had got to), and the command still prints its JSON; `stopped_by`
names the signal. On any such stop Escape is posted at once and the release is held until
50 ms after the last drag post, so the application takes that last event while the button
is still down: a browser reads the button's state when it handles a move, not when the
move was posted, and showed a page a move with no button when the release came straight
behind. `release_after_last_drag_ms` reports the interval (about 150 for a completed
drag, which rests before its release). SIGKILL cannot be handled: the registry then marks the request
orphaned, and the button is whatever it was.

`button_up_ms_after_release` is the time from the return of the release's post to the
reading that said the button was up. `requested` lists the resources the command intends to
claim (desktop plus `--app` and any fail-closed Linux `.desktop` aliases); `claimed` is `[]`
on every pre-claim refusal (`no_stop_signals`, `app_busy`, `desktop_busy`) and populated only
after the registry grants the claim. `--duration` takes at most 30 s, and a slower drag has
more posts along the same path, none planned further apart than the plain drag's.

### Choreography controls, `glide`, and inline `motion_telemetry`

- `drag-points` accepts bounded choreography flags: `--timing` (`CALM`, `DELIBERATE`, `FITTS`,
  `FIXED`, `NATIVE`, `RELAXED`, `STEADY`), `--arc` (`auto` or float in `[-0.5, 0.5]`),
  `--press-hold` (`[0.05, 1.0]` s), and `--settle` (`[0.05, 2.0]` s). Out-of-range values
  refuse with `choreography_out_of_range` (exit 4, zero posts). Planned paths that leave active
  displays refuse with `path_off_display` (with `--arc auto` trying mirrored arcs first).
- `footwork glide X0 Y0 [X1 Y1 ...] --mode exclusive_desktop [--session DIR] [--app NAME]` glides
  smoothly through 1 to 16 waypoints (total planned time `<=60` s, optional `--dwell` in `[0, 5]` s)
  without ever pressing a mouse button. When `--session DIR` names an active filmed session, `glide`
  reuses its custody reservation, inherits `window_origin`/`content_origin`, and defaults `--record`
  to `DIR/pointer-gestures.jsonl`. It reports `button_state_basis`, refuses `button_down` at start,
  hit-tests every waypoint before posting and before each leg, refuses `path_hot_corner` (`<=8` pt
  from a display corner), and exits `0` (arrived), `4` (nothing posted), or `5` (moved then stopped).
- `drag-points`, `glide`, `park --format json`, and `point --format json` emit compact
  `motion_telemetry` (`<=600` B, `basis: "poster_call_entry"`, `capture_verified: false`) with
  `p99_gap_ms`, `max_gap_ms`, `lateness_p95_ms`, `lateness_max_ms`, `landing_err_pt`, display-seam
  metrics (`seam_crossed`, `seam_jump_pt`, `seam_vel_ratio_50ms`, `seam_vel_ratio_planned`), and
  poster-boundary `gates_v1` (`G1`, `G2`, `G3`, `G4`, `G6`). `G6` `seam_jump_pt` estimates pre-seam
  velocity over a smoothed same-display window (up to 50 ms) and falls back to spatial continuity
  when the crossing sample interval is severely jittered (`dt < 0.75*dt_avg` or `dt > 1.35*dt_avg`).
  Telemetry failures never alter command exit codes.
- Filmed `Filmed.admit()` tries mirrored negative arcs `(0.18, 0.1, 0.05, -0.18, -0.1, -0.05, 0.0)`
  before falling back to a straight line when a one-sided keep-out blocks positive arcs.
