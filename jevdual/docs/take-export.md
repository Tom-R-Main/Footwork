# Take export for DemoGeek

`jevdual.take_export` turns one closed filmed take into a private directory that DemoGeek's
proof parsers can read. It writes no text from the session: no labels, URLs, page content,
answers, diagnostics or device names. The video and the recorder's own files stay where they
are; only their SHA-256 hashes are exported.

The [DemoGeek handoff](demogeek-handoff.md) covers recorder setup, offline decoding
and the difference between a confirmed app result and a graded recording.

## Export a take

Start a fresh filmed session. Start recording the selected application window and wait for its
first frame. Bound the performance with `footwork take begin --session "$session"` and
`footwork take end --session "$session"`, stop the recorder, and finish the session. Keep the
recording and the export in separate, private directories. A closed take can be exported
after yielding the desktop. Export still acquires the session lock and honors any durable
journal. It does not open the application, deliver input or require a live desktop reservation.

```sh
footwork take export --session "$session" --media "$capture/take.mp4" \
  --capture "$capture/take.capture.json" --frames "$capture/take.frames.json" \
  --output "$new_directory"
```

Export requires a new directory and at least one gesture. A timeline on its own cannot verify a
recorded pointer path. A successful export only establishes structural consistency. DemoGeek
must still decode the video. A digest checks that the supplied bytes agree with one another.
It does not prove custody or operator identity.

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
  only lower a verdict. A `voluntary_park` becomes a `park` with the original action identity,
  including when hover dependence suppresses the move. A proposal explicitly marked as
  read-only has no delivery to count. The export omits that proposal and the wait and hold
  rows whose observations already appear in the ledger. A receipt keeps its exact top-level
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

## Compatibility

[The shared contract fixture](../tests/contract/recorded-take-v1.json) contains the exact
producer bytes and an intentionally undecodable media placeholder. The Python contract test
rebuilds it with a deterministic clock and synthetic geometry. The editor's tests use the same
fixture and independently test decoded pixels, incorrect bindings and shifted or absent cursors.
The fixture never substitutes for a real recording.

A browser click receives a `pressed` row only when the driver acknowledges the exact reference
and the call bracket is at most 2 ms. A wider acknowledged bracket is a `click_returned` event.
The returned time is an upper bound on delivery. A drag arrival uses the last motion sample
and requires a separate clean release. No post, click or release establishes an application effect.
