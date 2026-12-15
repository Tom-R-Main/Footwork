# Operator take through DemoGeek capture-mcp (development only, opt-in)

`record_operator` records the same scratch window as [`record_scratch`](README.md). It records
through DemoGeek's own `capture-mcp`, which drives its own `capture-helper`. The result is a
genuine `<operation>.take.json` journal beside the helper's capture, frame and media files.
DemoGeek's operator import (`MissionProject::import_operator_take`) needs that journal. Nothing
here registers a take. The caller hands the original files to DemoGeek's trusted host.

The prerequisites, session setup, fixture rules and cleanup are the same as in the
[scratch recorder guide](README.md). Read that guide first. This adapter adds a single
requirement. Use the installed operator binaries together for registration against a local
bundle. For a development-only build, build both binaries locally from `capture/` with
`cargo build --offline --locked -p capture-mcp -p capture-helper --features capture-helper/native-macos`.
Pass the two resulting executables, named exactly `capture-mcp` and `capture-helper`. Each must be
a regular file, not a symlink, owned by you or root, with no group or world write bit on the file
or its directory.

```python
from evals.film_recorder import RecordingRefused
from evals.film_recorder.operator import record_operator

with record_operator(
    session=session_dir,
    url=descriptor["url"],
    output=take_dir / "capture",
    helper=build / "capture-helper",
    mcp=build / "capture-mcp",
) as recording:
    for step in planned_steps:
        recording.check()
        perform_and_verify_once(step)
    hold_visible_result()
    recording.check()

recording.files    # {"video", "capture", "frames", "take"} -> original paths
recording.marker   # operator.json, the acceptance marker
```

## What it does

1. It runs the existing `Guard` opening check, pins both binaries by SHA-256 and file identity,
   and creates a new 0700 job directory.
2. It launches `capture-mcp --job-dir DIR --helper HELPER --launch-mode development` with only
   `HOME`, `TMPDIR`, `LANG` and `USER` in the environment. The recorder never receives a URL, a
   session, a source witness, a fixture catalogue or a test variable.
3. It sends `initialize` (MCP `2025-06-18`) and `tools/list`. The server must be
   `demogeek-capture` and offer exactly the five profile-v4 tools.
4. It previews and then applies `obs-capture-window` with the bound window ID as a decimal
   string. Each reply must echo that ID and nothing else. The Guard runs again before
   selection and again before start.
5. It sends `obs-take-start` with `maxDurationSeconds: 600`. The reply must contain only an
   operation ID.
6. The existing `Recording` watch is unchanged. `check()` and the 300 ms observer run the Guard
   and then `obs-take-status`, which must report `recording`, a running take and only the
   `monitoring_unavailable` warning. On scope loss, an observation lapse of three seconds or
   the ten-minute limit, the watch closes the MCP's input.
7. On a clean exit it sends `obs-take-stop`. The stop must report `requested`, `confirmed`, the
   expected path and no `finalizeError`. The Guard runs once more. Then it closes the MCP's
   input and requires exit 0 within 7 s. Otherwise it kills the process and refuses.
8. It verifies the original files where they are. It writes `operator.json` only after every
   check passes.

No marks are sent. The adapter never writes, renames, re-encodes or deletes a recorder file.

## Files

| File | Written by | Meaning |
| --- | --- | --- |
| `<op>.mp4` | capture-helper | Original media, ≤ 32 MiB (DemoGeek `MAX_VIDEO`). |
| `<op>.capture.json` | capture-helper | Original `CaptureRecord` with lifecycle and media identity fields. |
| `<op>.frames.json` | capture-helper | Original `FramesFile`. |
| `<op>.take.json` | capture-mcp | The take journal. Its `operationId` is the DemoGeek operation. |
| `operator.json` | Footwork | Acceptance marker, mode 0600. It gives each original's basename, SHA-256 and length, the SHA-256 of `capture-mcp` and `capture-helper` for `OperatorRecording`, and the scratch recorder's geometry and clock mapping. |

`<op>` is capture-mcp's `take-<pid>-<ticks>-<n>`. Keep the basenames: DemoGeek requires
`capture.path` to end in `<operationId>.mp4`. Each record must stay ≤ 2 MiB.

Before writing the marker, the adapter applies everything the scratch recorder checks. It also
applies a Python twin of DemoGeek's `check_operator_records` (`operator_records_ok`). Footwork is
stricter than DemoGeek in five ways. It accepts only `stopCause: requested`, because a
`max_duration` stop means the ten-minute limit ended the take. It requires empty marks,
chapters, events and source receipts. It requires exactly the four files in the directory.
It requires the bound Chrome window and a silent audio source. It requires both binaries to be
unchanged after the take.

## Refusals

Each refusal is a fixed `RecordingRefused` code. No recorder message, path or window title
appears in it. `exc.recorder` carries the last command, the exit status, the close outcome
and fixed stderr categories. A refused or interrupted take keeps whatever the recorder wrote,
in place and without `operator.json`. An interrupted take's journal says `client_eof`, so
DemoGeek also refuses it. Keep that directory as evidence apart from any new attempt. Never
register a directory that lacks the marker.

## Limits

- **Status during the take has no frame count.** The scratch recorder confirms
  `frames_written > 0` at every check. capture-mcp's status reports only state, running,
  duration and warnings, so frame counts are checked only at acceptance, from the helper's
  records. A stalled stream that the helper does not end itself goes unnoticed until then.
- **The prepared plan is not visible before start.** capture-mcp does not return the helper's
  effective `prepare` result. The scale and canvas are checked after the take, against
  `capture.prepared` and the observed settings. A mismatch refuses the take but cannot prevent
  recording the bound window.
- **Window resolution enumerates titles.** capture-mcp reads the CoreGraphics window list,
  including titles, to resolve the ID. It does not persist titles. It refuses an ID that also
  matches another window's title.
- **A prepared next helper.** After a take, capture-mcp may launch another helper that runs
  only `prepare`. That helper opens no stream and is closed with the server.
- **Trust model.** As in the scratch recorder, a same-user process that rewrites every file
  defeats these checks. The binary digests show which builds produced the take. They do not
  attest to the take.

Tests start a synthetic `capture-mcp` script that speaks the same JSON-RPC. They start no
desktop, helper, browser or live MCP.

```sh
uv run --no-sync pytest -q tests/test_film_recorder_operator.py tests/test_film_recorder.py tests/test_notebook.py
uv run --no-sync ruff check evals/film_recorder tests/test_film_recorder_operator.py
```
