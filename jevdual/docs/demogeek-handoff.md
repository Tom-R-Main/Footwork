# Verify a Footwork recording in DemoGeek

Use an authorized test window. Keep the original capture, session and
export in separate private directories outside Git. A movie on its own
is suitable for viewing. Importing its evidence requires the original
recorder files and the bound Footwork export.

## Record a development take

For macOS use the [operator recorder](../evals/film_recorder/OPERATOR.md)
and the [take harness](../evals/film_take/README.md). This example moves
the real pointer and records one new, disposable window. Run it only when
the desktop operator has agreed, with local keyword and replacement
checks explicitly selected for these fixtures. Use absolute paths to the
trusted native tools from the same DemoGeek build. `TAKES` is a private
parent with mode 0700. Each attempt uses a new output name.

```sh
cd "$FOOTWORK/jevdual"
umask 077
uv run --no-sync python -m evals.film_take \
  --scenario visible_filter --app harbor --profile natural \
  --takeover "$DEMOGEEK/tools/takeover.sh" \
  --helper "$HELPER" --capture-mcp "$CAPTURE_MCP" \
  --starting-mark --output "$TAKES/harbor-open-01" --execute-live
```

The operator controls the handoff. Cancel if any other workspace or
information may enter the recording. The harness also accepts `folio`
and `panel_filter`. The latter exercises a real wheel and a new
observation of the newly exposed control. For the two Linux fixtures use the
[isolated X11 flow modes](linux-warm-capture.md#shorter-pauses-between-actions).
The [pacing comparison](../results/film-journey-pacing-v1-20261215/report.md)
includes all four first attempts with the original action boundaries. The separate
[desktop battery](experiments/film-desktop-battery-v1.md) uses a plain
window recorder and supplies no DemoGeek frame clock.

## Check the files

The harness performs the [private export](take-export.md) after the
recorder has finalized. Keep the following members unchanged.

| Directory | Required members |
| --- | --- |
| `capture/` | `operator.json` and one matching operation's `.mp4`, `.capture.json`, `.frames.json` and `.take.json` files, retaining their original names |
| `export/` | `session.jsonl`, `pointer-gestures.jsonl`, `take-events.jsonl` and `take-binding.json` |

The binding joins the exact source hashes, target window, scene and host
clock. Each movement belongs to one action within one take. Display
timestamps use the recorder's timebase. An acknowledged press whose time
is too uncertain to locate precisely is logged as `click_returned`. It
is unsafe to infer the time of a hardware click from that return.

## Run the offline reader

This uses the matching DemoGeek checkout and its `operator-takes` feature.
Run from the repository root with the local dependency cache populated.
Set `TAKE` to the completed attempt, `VERIFY_ROOT` to an existing private
0700 workspace, and `FFMPEG` and `FFPROBE` to trusted absolute paths.
Use the approved build digests for `FFMPEG_SHA256` and `FFPROBE_SHA256`.
The decoder retains private working files. Use a separate fresh destination
for each analysis.

```sh
cd "$DEMOGEEK"
umask 077
cargo run --offline --locked -p demogeek-app --features operator-takes \
  --bin footwork-capture -- \
  "$TAKE/capture" "$TAKE/export" "$VERIFY_ROOT" \
  "$FFMPEG" "$FFMPEG_SHA256" "$FFPROBE" "$FFPROBE_SHA256" \
  --operator
```

For the supported X11 capture, insert `--adwaita46 "$CURSOR_DIR"` just before
`--operator`. Use a private directory containing regular files named `default`,
`pointer` and `text` copied from the original Adwaita 46 theme. The reader
checks their digests and image structure. Use the native cursor reader on
macOS. Do not select a theme by appearance or substitute a template made
from the recorded take.

The command reads evidence and prints JSON. It does not register an edit.
When importing through DemoGeek's development operator workflow, include
both the timeline and binding. An older capture can omit both. Supplying
just one fails. The detailed project importer verifies the recording and
retains the action and binding records alongside the recorder evidence.
Reopen the project and verify its stored members before archiving the take.

## Interpret the answer

| Question | Evidence |
| --- | --- |
| Did the app change? | `recorded_take.confirmed` and the independent application readback. A dispatched operation can fail or have no observed effect. |
| Did the pointer arrive on film? | `recorded_take.aligned_arrivals`, `decoded_samples`, calibrated shapes and per-gate capture results. The measured cursor must agree with the trajectory. |
| Can the entire capture be graded? | Inspect `capture_verified`, `interrupted` and `unassessed` together. A stationary type step has no moving trajectory. |
| Where should an editor look for pauses? | `inter_action_review` gives half-open frame ranges from `start_frame` through the frame before `end_frame_exclusive`. Inspect them in context, including narration and reading time. No cuts are applied. |
| Did an independent judge approve the task or a viewer prefer the result? | Check the separate proof verdict and [viewer study](film-study.md). Local-only runs can leave the overall verdict unverifiable despite a correct application result. |

The [short panel takes](../results/film-filter-frame-dwell-v1-20261215/report.md)
and [long form journeys](../results/film-journey-frame-dwell-v1-20261215/report.md)
show the difference between a fully measured path and a take with stationary
steps. The [cross-language fixture](../tests/contract/recorded-take-v1.json)
exercises the parser contract and intentionally contains no decodable movie.
