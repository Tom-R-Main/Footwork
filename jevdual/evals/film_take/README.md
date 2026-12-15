# One private filmed filter rehearsal

Run this command only on an authorized, isolated Mac desktop with the project desktop
dependencies and the trusted DemoGeek native macOS helper. Follow the
[recorder prerequisites](../film_recorder/README.md). The operator must have Accessibility
and Screen Recording permission. Use a local, private parent directory outside version control.
The output leaf must be new. One invocation performs one attempt, with no retry.

From `jevdual/`, set `DEMOGEEK` to the host checkout, `HELPER` to its native
`capture-helper` executable and `TAKES` to the existing private parent.

```sh
uv run --no-sync python -m evals.film_take \
  --scenario visible_filter --app harbor --profile natural \
  --takeover "$DEMOGEEK/tools/takeover.sh" --helper "$HELPER" \
  --output "$TAKES/harbor-open-01" --starting-mark --execute-live
```

Use `--scenario panel_filter` for the wheel and reacquisition route, or `--app folio`
for the other layout. The motion profile is passed to Footwork as `--performance-profile`.
The legacy profile supports only the visible filter. The recorder admits these two tasks
and a separate engineering journey. This command covers the two registered filter tasks.
It accepts no caller-supplied URL, profile directory, port, arbitrary command or field value.

The harness calls the host takeover script itself. Cancel its start prompt to decline.
Once accepted, leave the mouse, keyboard and window alone until the done prompt. For matched takes, `--starting-mark` places the real pointer once at 75% of the viewport
width and height. This happens after window ownership is checked and before preflight and
recording. The separate private `session/starting-mark.jsonl` receipt is outside the camera
timeline. Omitting the option leaves the pointer where it is. A blocked path or background
window can fail preflight. There is no foreground recovery or second start.

- A loopback battery and a fresh holder-backed Chrome session run under an exclusive desktop
  reservation. The commands use Footwork's JSON stdin router. Only these isolated synthetic
  actions and offline closure use the authorized `--no-judge` mode.
- The current semantic ID and snapshot are preflighted together before capture. The visible
  filter clicks Open and verifies four open orders. For a panel, the wheel targets the
  nonsticky All orders row and requests 400 CSS pixels down. A settled, fully exposed Closed
  row, fresh look and second preflight are required before the click. The result must show
  eight closed orders.
- Each receipt must match its own action and recorded pointer approach. The measured wheel
  movement must agree with the panel offset. The application must hold the expected change
  through a fresh CLI readback and the end of recording.
- The helper must report a written frame before `take begin`. The action ledger ends inside
  the recording. On success the adapter confirms stop and readback, Footwork closes offline,
  the owned components are retired and the host gets the done notice before local export.
- A stop signal is deferred until the guarded command returns. No further input is requested.
  If the holder exits or the begin reply is lost, the harness attempts an offline `take end`
  for the same session and timeline. Such attempts still fail and cannot export.
- Check the exit status and `report.json`. A nonzero status means the attempt failed.
  Keep failed attempts separate. If cleanup is incomplete, inspect the recorded resource
  flags, private session and `runtime.json` before another attempt. Never recover by
  terminating unrelated Chrome or yielding a different desktop reservation.

Keep the entire output private. The session and raw video can contain the ephemeral fixture
URL. The battery is retired before export. The folder contains the original `session/`,
`setup.json`, `before.json`, shot plans and preflight reports, `panel.json` when applicable,
`after.json` or available failure evidence, and the recorder's original `capture/` files.
A failure inside the recorder discards partial capture files according to its contract.
A clean run also writes the four bound files to `export/`. The fixture verdict concerns
the ordered application effects. Media decode, captured pointer visibility, presentation
quality and human comprehension still need independent review.

Offline tests use an in-memory battery, simulated CLI browser operations and a pipe peer.
They open no application, desktop, network listener or capture stream.

```sh
FOOTWORK_LIVE=0 uv run --no-sync pytest -q tests/test_film_take*.py tests/test_notebook.py
uv run --no-sync ruff check evals/film_take tests/test_film_take*.py
```

## Natural filter sequence

For the registered cases after the legacy reference, `python -m evals.film_take.series` takes
`--takeover`, `--helper`, a new `--output` and `--execute-live`. It asks once before any input
and returns the screen once at the end. It runs the visible filter in Harbor and Folio, then
the panel filter in Harbor and Folio. The starting mark is mandatory. Each case uses a separate
process, profile, session, reservation and window. The parent refuses another launch on a
missing or incomplete report, any cleanup issue, cancellation or expiry. The limit on new
input is 110 seconds. Cleanup may take longer.

`series.json` records the operator handback for the whole sequence. Each child's report has
`notice: series` and leaves its own handback flag false. After a registered correction, use
`--first` with a named case and an entirely new output directory to run the remaining suffix.
The command never schedules an automatic retry. Decode and assess each export independently.

## Check the first target without a recording

For a standalone scenario, replace `--helper PATH` with `--preflight-only`. The
operator notice still applies. The command opens the same disposable window, takes
one observation, checks the proposed first action and confirms an unchanged fixture.
It skips recording and ledger creation, and refuses action commands. Omit
`--starting-mark` to avoid repositioning the pointer. A successful check reports
`stage: checked` and cannot count as an application result.

For the combined navigation, filtering and form workflow, see the
[engineering journey](JOURNEY.md).

On a named profile, `--starting-mark` first checks keyboard focus on the disposable
page. It can request focus on the one visible web area before moving the pointer.
The original tab, exact URL and focused window must remain bound. The web area
must report focus before movement. Any uncertainty aborts setup. The journal
records this off-camera preparation independently of the recorded action timeline.
