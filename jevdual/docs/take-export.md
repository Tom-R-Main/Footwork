# Take export for DemoGeek

`jevdual.take_export` turns one closed filmed take into a private directory that DemoGeek's
proof parsers can read. It writes no text from the session: no labels, URLs, page content,
answers, diagnostics or device names. The video and the recorder's own files stay where they
are; only their SHA-256 hashes are exported.

## API

- `add_arguments(parser)` adds `--media FILE`, `--frames FILE`, `--capture FILE` and
  `--output DIR` to a parent parser. All four are optional on the parser but must be given
  together to export.
- `export_take(state, args) -> dict` reads the loaded `SessionState` and returns
  `{"output", "files", "binding"}`. It raises `ExportRefused` (a `ValueError` with `.reason`)
  and leaves nothing behind when any check fails.

## Inputs

| Input | Bound | Checked |
|---|---|---|
| media | 1 byte to 32 MiB | regular file, no symbolic link on its path, basename equals the CaptureRecord `path` basename |
| capture | 2 MiB | DemoGeek `CaptureRecord`: finalized (no `finalize_error`; scale, encoder, profile and audio source observed), `stop_reason` is `requested`, `target.window_id` equals the session's window |
| frames | 2 MiB | DemoGeek `FramesFile`: rows strictly increasing by index and never going back in display ticks. Converted with `timebase`, the take's start and end fall between the first frame and `capture_stop_host_ticks` (or the last frame when that is absent) |
| session take files | 2 MiB each | `take-events.jsonl` and `pointer-gestures.jsonl` are private (0600, owned by the user, one link); none of the files may be a symbolic link |

The take must be closed (`take.end_ns` set, matching the ledger's `take_end`), on
`CLOCK_UPTIME_RAW` or `CLOCK_MONOTONIC`, with no secret names in the session and no
`<secret>…</secret>` block in any input.

## Output

`--output` must not exist. It is created 0700, holding exactly these files at 0600:

- `session.jsonl`: one row per DemoGeek-readable line, keeping only `t, step, kind, effect,
  dispatched, band, coverage, take, action_id` and the enum codes `refused, code,
  driver_effect, status`. `do_interrupted` becomes DemoGeek's `attempted_action`, which can
  only lower a verdict. `wait`, `result_wait`, `wait_ready` and `reading_hold` are omitted;
  the take ledger records their observations. A receipt keeps its exact top-level
  `dispatched`. It is refused if that value disagrees with the nested `action.dispatched`, or
  if it claims a confirmed or partial effect while `dispatched` is false.
- `pointer-gestures.jsonl`: the take's `pointer_gesture/1` rows, unaltered in name and value,
  restricted to geometry, timing, clock, outcome and enum fields. `label` is the action's
  opaque target UUID. Free text such as `posted_basis` and string notes in `planning` is
  dropped. Every gesture belongs to a ledger action, is assessed exactly once there, and its
  host times fall inside that action.
- `take-events.jsonl`: the `footwork.take/1` ledger, validated, with original field names
  and timing. The validation covers order, anchors, `t_s`, opaque ids, the gesture counts in
  each `action_end`, and the known event names, including `pressed` and `click_returned`.
  Interrupted actions stay.
- `take-binding.json`: `{schema: "footwork.binding/1", take, clock, window_id, window,
  content, media_sha256, capture_sha256, frames_sha256, session_sha256, gestures_sha256,
  events_sha256}`. `window` and `content` are the filmed global `[x, y, w, h]`. The first three
  hashes cover the supplied bytes; the last three cover the exported bytes.

Every action row in `session.jsonl` and every pointer gesture must carry this take's id and an
action the ledger knows. A row or gesture from before the take refuses the export.

## Known gaps

- A take with no pointer gestures exports an empty `pointer-gestures.jsonl`. DemoGeek's
  `parse_pointer_gestures` rejects empty input, so the consumer must treat that file as absent.
- The DemoGeek rules are mirrored in `tests/test_take_export.py`. The Rust parsers are not run
  here.
