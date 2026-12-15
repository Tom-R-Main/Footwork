# Filmed development battery

Run from `jevdual/` with Python 3.11 or newer. The server and observer use the standard library.
They open no window, start no recorder and contact no service. Supply an isolated Chromium page
and fixture data only. Harbor has a horizontal navigation bar and a left filter rail. Folio has a
notebook sidebar, right filters, reversed forms and different typography. Both support every task.

```sh
python -m evals.film_battery list
python -m evals.film_battery serve visible_filter --app harbor
```

The first line on stdout is a private JSON descriptor. Use its `url` for **one** page in **one**
attempt. `actions` describes ordered targets by accessible name, with text or a destination
where needed. `result` names the outcome. `evidence_url` is a separate read-only JSON endpoint.
Keep the descriptor off camera. `--port 0` chooses a free loopback port. The optional
`--viewport 1280x800` requires that actual CSS viewport for a passing take. Set the capture
window, zoom, scale and crop before navigation. The server does not resize a desktop. The tests
control the viewport directly with Chromium's device metrics override.

Once the page is loaded, use the descriptor's `url` as `$url` in a second shell. Keep this shell
and the observer outside the recorded frame. Save private data to a fresh directory.

```sh
mkdir -p output
take=$(mktemp -d "$PWD/output/film-take.XXXXXXXX")
python -m evals.film_battery evidence "$url" > "$take/before.json"
python -m evals.film_battery evidence "$url" --setup > "$take/setup.json"

# Perform the actions once in the page, then hold the named result.
python -m evals.film_battery evidence "$url" --check > "$take/after.json"

# Only after preserving the attempt, rotate to the next private URL.
python -m evals.film_battery reset "$url"
```

`--check` exits 0 for a verified fixture effect and 1 for a missing or failed effect.
Bad arguments and inaccessible attempts exit 2. Re-read without input if the view is still
settling. A reload or second page invalidates the stream. Reset starts clean with a new URL and
empty workspace. Ctrl-C or SIGTERM retires the server and deletes its temporary workspaces,
including exports and synthetic video. Preserve evidence before closing the page or resetting.

## Operator targets

The IDs, order and outcomes track `evals/film_study/scenarios.json`. The answer key is never
served. In each task start from a fresh attempt and hold the final visible result.

| ID | Actions | Required result |
| --- | --- | --- |
| `visible_filter` | Select **Open** in the toolbar once. | Four open orders, same page and panel offsets. |
| `panel_filter` | Scroll on **Filters** by about 400 CSS px. Wait for **Closed** to be fully visible, reacquire it and click once. | Eight closed orders. Only the panel moved. |
| `multi_field` | Type `Atlas` in **Name**, `Lima` in **City**, then **Save**. | One project, `Atlas · Lima`. |
| `multiline_document` | Enter `Packing list`, a line break and `Blue folder` in **Note**. Choose **Save**. | One reopened note with those exact lines in order. |
| `drag_card` | Drag **Atlas** from **To do** to **Doing** and release once. | One persisted move. Only Doing contains Atlas. |
| `nested_menu` | Click **View**, hover over or click **Theme**, then choose **Dark**. | Both menus close. Only the preview turns dark. |
| `map_exploration` | Drag the canvas left or use **Pan east**, zoom in one level, select **Pier**. | Center east of the starting point, Pier card visible. |
| `export_file` | Choose **Export**, **CSV**, **Save orders.csv**. | One exact CSV in the temporary server directory and a visible confirmation. |
| `switch_apps` | Read **Invoice reference**, click **Switch apps**, enter the reference once in **Reference note**. | `LIME-24` in the other layout and unchanged source in this tab. |
| `recover_recording` | Choose **Start**, **Dismiss** the alert, wait for readiness, **Retry** once, then **Stop**. | No artifact on the failed start. One finalized, decoded WebM test clip and no active recording. |

For an engineering rehearsal across screens, run `serve panel_filter --journey --app folio` or
`--app harbor`. Start on Overview, navigate to Orders, complete the panel task, navigate to
Projects and complete the form. Its `engineering-only` result is outside the study inventory.

## Recording with Footwork

Use the following operator example only on an authorized isolated recording desktop with the
appropriate Footwork installation and normal judgment configuration. The server does not drive
Footwork. The actual recorder and desktop have separate owners and admission checks. Never open
a second controller on the bound tab.

```sh
# Start the fixture first. Use a fresh $take as above and the descriptor's $url.
session="$take/session"
footwork --json start "Filter the scratch orders by Open once" --browser --url "$url" \
  --mode exclusive_desktop --pointer-motion filmed --session "$session"
footwork --json look --session "$session"
python -m evals.film_battery evidence "$url" --setup > "$take/setup.json"
python -m evals.film_battery evidence "$url" > "$take/before.json"

# With Open uniquely observed and the approved recorder ready, perform one action.
footwork --json do click Open --session "$session"
footwork --json look --session "$session"
python -m evals.film_battery evidence "$url" --check > "$take/after.json"
```

Check readiness, ownership, every receipt, and the visible outcome. For the second filter task,
a qualified route can use `footwork --json do scroll Filters down 400 --session "$session"`.
Wait for `checks.settled` and `after.targets.Closed.visible` in the observation, then take a
fresh `look` before `do click Closed`. The sticky heading stays fixed while six row elements
change identity. Never carry an old numeric ID across that scroll. The base filmed route may
refuse scrolling. A refusal or unknown dispatch stops the attempt. Do not bypass a guard or
replay a mutation. On supported routes, `do type Name Atlas` and `do type City Lima` use the
same session and fresh observations before `do click Save`.

After the recorder finalizes, release only this session's reservation, including on failure.
Check `footwork control status`, use `footwork control yield "$token"` with the exact token
owned by this session and verify release. See [desktop coordination](../../docs/desktop-coordination.md)
and [pointer records](../../docs/pointer-records.md). Preserve the session receipts, gesture
trace, execution times, recorder events, original authorized recording and independent capture
decision together with the fixture evidence. Keep these private and follow repository redaction
rules. Neither this server nor the tests assign a Footwork verdict or a cinema grade.

## Evidence and repetitions

- `setup_sha256` covers the exact bytes from `--setup`, including the trailing newline. The
  setup binds the layout, scenario, UI and order data digest, measured viewport and scale,
  and initial screen. It excludes attempt IDs and clocks. Freeze crop, cadence, display and
  driver revisions separately under [the study protocol](../../docs/experiments/film-comprehension-v1.md).
  Repeat each triplet three times from reset. Keep first attempts and recoveries distinct.
- `before` and `after` include semantic data, page offset, named result and visible target
  rectangles in viewport CSS pixels. `events` carries ordered semantic changes, browser
  `performance.now()` milliseconds and host receipt times from `time.monotonic_ns()`.
  These clocks are not synchronized. A 300 ms sample checks for unchanged state. Evidence
  expires after three seconds without a page report. The hold is an application check, not
  proof that a frame was captured.
- `page_pointer` contains only observed in-page pointer and wheel events. It keeps at most
  512 samples per batch and 8,192 per attempt, reporting dropped samples. Browser coalescing,
  synthetic DOM activation and time outside the page can leave gaps. Use the actual gesture
  trace and decoded video for presentation and timing judgments.
- `oracle.py` compares the event sequence, exact rows and text, visible state and newly
  reopened files. Every save counts. Consecutive growing text prefixes count as one edit.
  Clipped selections, extra writes, wrong order and stale streams cannot earn a pass.
  The apps and observer are trusted local test fixtures. The URL is a private capability,
  and someone with local process access can fabricate observations. This is unsuitable for
  untrusted pages or personal data.

## Native follow-up protocol

The three stand-ins expose their scope in the descriptor and report. `native` and `capture`
remain `unassessed`. The following helpers prepare temporary files only. They start no
application and require an isolated, authorized rehearsal for any live actions.

```sh
python -m evals.film_battery.handoff export_file
python -m evals.film_battery.handoff switch_apps
```

Use one helper per attempt. It prints a private source and destination. After closing only the
scratch windows, press Enter for the file check and temporary directory cleanup. A byte match
alone cannot demonstrate correct focus, a single native write or a visible save.

- **Export** uses an offline report with a real CSV download link. Before opening the printed
  source in a disposable profile, require save prompts and bind downloads to the printed empty
  output directory. Choose Export and CSV, save to the printed destination, and independently
  verify the dialog identity, confirmation and exactly one write. Abort if the directory or
  recipient differs. The ordinary browser scenario instead writes on the loopback server.
- **Switch** uses an invoice text file and blank note. Open them in two distinct scratch apps.
  Bind exact windows, read the source into a Footwork carry, reobserve the destination and use
  the carry once. Check the recipient and focus history for every input. Save plain UTF-8 without
  a trailing newline after the hold. The helper checks both files. The same-tab demonstration
  can observe only its own fields.
- **Recorder recovery** uses an original canvas pattern and Chromium MediaRecorder with VP8.
  It never requests screen, microphone, camera or location access. The pattern and state sequence
  are fixed. Encoder bytes and clip duration depend on timing. Keep clips short, since the
  receiver bounds each request to 1 MB. For a native rehearsal, use a recorder's approved test
  source and recoverable fault mode with an empty scratch library. Confirm no first artifact,
  restored readiness, one retry, one stop, one independently decoded clip and inactive status.
  Without those controls leave native recovery unassessed.

## Reproduce locally

```sh
uv run --no-sync pytest -q tests/test_film_battery.py tests/test_notebook.py
JEVDUAL_BROWSER_TESTS=1 uv run --no-sync pytest -q tests/test_film_battery_browser.py
uv run --no-sync ruff check evals/film_battery tests/test_film_battery*.py
```

The browser tests use the project's disposable headless Chromium launcher. They cover both
layouts, pointer input, wheel, editing, rejected stale targets, failed controls, three reset
repetitions of the combined route, and standalone CLI cleanup. Set `FOOTWORK_FILM_SCREENSHOTS=1`
to save synthetic before/after images under ignored `output/film-battery/`. The filter tests use
the actual Footwork CDP bridge. Other interactions use test-only Chromium input. They do not
qualify the filmed pointer, native command routes, DemoGeek import or human comprehension.
