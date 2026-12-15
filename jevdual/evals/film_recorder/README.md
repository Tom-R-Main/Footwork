# Film battery window recorder for macOS

`record_scratch` borrows the existing DemoGeek native recorder for local engineering takes of
`visible_filter`, `panel_filter` and the combined journey on Harbor or Folio. The caller owns
the isolated desktop, fixture, fresh Chrome profile, session, actions and cleanup. The adapter
never launches Chrome, attaches a browser controller, sends input or selects a replacement window.

## Prerequisites

- Use an authorized, isolated Mac desktop with macOS 14 or newer, the Footwork desktop
  dependencies and the host app's Accessibility and Screen Recording permissions. Apply the
  DemoGeek operator takeover protocol when applicable.
- Supply the trusted, locally built DemoGeek `capture-helper` executable with the
  `native-macos` feature. The executable must be owned by you or root and must have no group
  or world write bit. The adapter uses the v1 stdio protocol in development mode. It does
  not discover helpers, open a display stream or use the source backend.
- Before importing Footwork modules or starting any command, set `FOOTWORK_CHROME_PROFILE` to
  an absolute, new, disposable profile path. Use the same environment and unique, available
  `FOOTWORK_CHROME_PORT` for all commands. The session must launch a new Chrome process and
  own a single page. Keep the window wholly on one display and leave page zoom at 100%.
- Use only synthetic fixture data. Never visit another page or open a private or signed-in
  workspace in this browser. Keep the entire directory private. The video includes Chrome's
  address bar and may show the live one-shot fixture grant. Retire that grant after preserving
  the fixture evidence. Keep the originals local, even after retirement.

## Record a take

From `jevdual/`, follow the [battery setup](../film_battery/README.md) through the initial
`footwork --json look` and a settled setup export. Use `--browser --url` with the descriptor's
exact URL, `--mode exclusive_desktop`, and `--pointer-motion filmed` on a new session.
Keep the browser frontmost, with no actions yet in the attempt. Run the following in the same
Python operator that owns the take. The parent of `output` must exist and the leaf must be new.

```python
from evals.film_recorder import RecordingRefused, record_scratch

with record_scratch(
    session=session_dir,
    url=descriptor["url"],
    output=take_dir / "capture",
    helper=native_capture_helper,
) as recording:
    for step in planned_steps:
        recording.check()
        perform_and_verify_once(step)
    hold_visible_result()
    recording.check()
```

The three action functions and the step list belong to the operator. The example describes the
integration boundary. Use the existing authorized Footwork action and readback process for them.
Any refused, unknown or interrupted action should raise out of the block. A `RecordingRefused`
also ends the attempt. There is no automatic repeat. Keep evidence of the failure apart from a new
attempt. On clean exit, save `film_battery evidence --check`, the original pointer records and
the take ledger separately. Retire the fixture before reviewing video. Close only the owned
browser and session using the normal operator cleanup.

The adapter checks the active session reservation, process incarnation, persistent page ID and
exact URL, live foreground AX window and web area, WindowServer owner and bounds, viewport,
fixture revision, setup digest and monotonic freshness. A temporary CUA tab handle can change
across commands. The persistent page ID cannot. The observer checks during recording, with a
300 ms pause between samples. It closes the helper's input on observed scope loss, a three-second
observation lapse or the ten-minute development limit. The observer checks
both deadlines on entry, after the guard and before accepting a status
reply. A delayed watchdog cannot extend the observation deadline. A clean
monitor exposes only a completion count, the maximum gap between checks
(including startup) and elapsed time. The Linux guest includes these
aggregates in its local evidence. This is a sampled guard. It cannot prove
the absence of transient content between samples. Isolation and synthetic inputs are essential.

## Artifacts and interpretation

Only a clean context exit accepts a recording. The helper records a single
ScreenCaptureKit desktop-independent window with the macOS cursor enabled and audio capture off.
Its video encoder also writes a synthetic silent AAC track. The adapter retains the original
files without transcoding, renaming or reconstructing frame times.

| File | Meaning |
| --- | --- |
| `take.mp4` | Original 1920×1080, 30 fps helper output. |
| `take.frames.json` | Original capture-proto `FramesFile`. Each row preserves index, PTS and host display ticks. |
| `take.capture.json` | Original `CaptureRecord` plus the helper's absolute path, media identity and lifecycle fields. Keep the directory in place. |
| `geometry.json` | Window and web area in global macOS points, backing and capture scales, mapping to video pixels, and a nested `page_geometry` shaped for verify-media. |

Convert display ticks to host nanoseconds with the frame file's `timebase.num / timebase.den`.
Rows can repeat the same display tick while their PTS advances. Preserve those repeats.
For each global screen point, multiply both axes by `screen_to_canvas.scale` and add
`screen_to_canvas.offset_px`. The origin is at the top left. `window_scale` expresses video pixels
per window point. `capture_scale` is the helper's frame scale per backing pixel.
`page_geometry` describes the measured content offset within the window. DemoGeek's calibration
page tests additionally require a 1280×720 CSS canvas and their own markers. A battery page is
not a calibration page.

The adapter verifies the protocol, private file identity, MP4 signature, observed settings,
frame row consistency and confirmed stream stop. Media decoding, cursor visibility, fixture
success and any viewer or cinema grade require independent checks. A hard process crash can leave
private partial files. Never accept them based solely on file existence.

Offline checks use synthetic pipe responses without starting the helper or touching a desktop.

```sh
uv run --no-sync pytest -q tests/test_film_recorder.py tests/test_notebook.py
uv run --no-sync ruff check evals/film_recorder tests/test_film_recorder.py
```

## Watching an owned browser without competing for input

A held session checks its one permitted page through the original holder's private
socket. The observer sends a digest of the expected target and URL. The holder
uses its own fixed loopback catalog and returns a membership bit. This read runs
outside the driver's action queue. Catalog reads and client scans exclude each
other so a short inspection connection cannot satisfy the scan's requirement
for a live driver. The recorder still checks ownership, window geometry, the
active app and live fixture evidence. A stale or unsupported holder stops
capture. An observer never attaches a second controller or exempts another PID.
