# Inspect a surface without input

Use `footwork inspect-surface` to answer a structural question about an **open, already bound**
session. For example, which visible row contains a button, or is a menu still inside the sheet?
The command reads once, prints JSON and exits. It never starts an app, switches tabs, clicks,
scrolls, types, captures pixels, calls a model or updates the session's observation or action log.

```sh
footwork inspect-surface --session runs/page
footwork inspect-surface --session runs/page --role frame
footwork inspect-surface --session runs/page --within 'document/grid[1]' --row-index 17
footwork inspect-surface --session runs/page --within 'document/grid[1]/row[1@17]' --role button
footwork inspect-surface --session runs/app --within 'window/sheet[1]' --role menuitem
```

`--session` also follows the usual `FOOTWORK_SESSION` and `runs/session` defaults. Use
`footwork --json inspect-surface ...` for the agent envelope. The data object has schema
`footwork.surface`, version `1`. Exit 0 means the command returned an observation, possibly partial.
Exit 4 means a typed refusal with no targets. Invalid CLI arguments exit 2.

## Read the hierarchy

* Each invocation has a new `observation`. Paths start at `document` or `window`. Each component
  names the role and its one-based occurrence among visible, projected siblings of that role.
  Filters preserve the original numbering. For example, `document/frame[1]/shadow[1]/toolbar[1]/button[2]`
  is the second button in the toolbar of an open root in the first frame.
* `--within` includes the named node and descendants in a **fresh** observation. A missing path
  refuses with `scope_missing`. A role or row filter with no matches returns an empty list.
  A clipped, skipped or unvisited target may still exist. No result proves absence.
* `row[1@17]` means the first observed row in that parent declared `aria-rowindex="17"`.
  If the page reuses that physical slot for row 71, the old path no longer matches.
  `--row-index 17` includes that row and its descendants. Row indices are app claims and can repeat
  across tables. Narrow to a parent first. Without a declared index, `row[1]` describes only the
  visible slot. Replacement, sorting or different content with the same structure can go undetected.
  Paths never grant input authority or identify a durable underlying record.
* Bounds are `[x, y, width, height]` relative to the top viewport in CSS pixels or the native window
  in SDK units. Bounds describe geometric visibility after clipping. They are not a hit test.
  Overlays, occlusion, unusual transforms, custom drawing and accessibility omissions limit coverage.
  Menu, listbox, popover, dialog and sheet containers carry `transient: true`. A later inspection
  reads the current tree again and never reopens a dismissed menu.
* Only enumerated roles, geometry, structural states and row indices are projected. There are no
  labels, text, URLs, field contents, arbitrary attributes, SDK tokens or executable selectors.
  Password controls, marked private subtrees (`data-private`, `data-sensitive`,
  `data-footwork-private`) and native web subtrees are skipped. A session that has handled a secret
  refuses inspection. Treat even layout information as local evidence.

## Boundaries

The normal session and resource claims, including any reservation, are held across observation
and revalidation. The command refuses a moved, closed or changed session. For durable native
sessions it acquires the existing journal exclusion lock and verifies the protocol read-only.
It neither recovers nor reconciles outstanding operations. Finder-manifest and ticket scopes are
unsupported. No structural observation certifies an action, a business effect or permission.

**Browser.** Use an ordinary `start --browser` session with the current holder and an HTTP(S) page.
Older holders, unpinned sessions, `browser cdp` and Lightpanda have no fallback. The holder takes
no target arguments. It checks the active session and window claims, browser process incarnation,
configured profile and port, client census, unique original page ID, window membership and saved
exact URL on both sides of a read. After navigation, use the normal `look` to refresh the session
before inspecting again. The accepted socket must belong to that browser process. A fixed isolated
world function reads the pinned main document, checking its loader before and after. Child frames
are entered only through same-origin DOM access. Each frame reports `same_origin`, `opaque` or
`unsupported_geometry`. The observer never attaches to child targets or asks for universal access.
Closed shadow roots cannot be enumerated or reliably distinguished from absent roots.

**Native.** The desktop adapter checks access, screen lock where supported, process incarnation,
on-screen window, app and title around one bounded SDK accessibility snapshot. Durable enrollment
also checks the saved process binding and any Chrome toolbar URL/title guard. Ordinary sessions
have no cross-command process-birth proof. Window-number reuse within a process remains possible.
Only window-scoped SDK elements with usable geometry and parent evidence participate. The global
menu bar and separate windows are excluded. No Electron accessibility wake-up is attempted.

**Limits.** `--limit` defaults to 80 and accepts 1–256. The collector caps projected nodes at 256
and depth at 24. The DOM walk checks a 2,048-element and 200 ms budget between visits. The SDK
request caps elements at 1,024 and requests a four-second timeout. The command has a 25-second
cooperative deadline, with transport cleanup allowed to finish under coordination. Results are
bounded to 128 KiB. Check `truncated` for budget stops and `gaps` for skipped or incomplete evidence.
Narrowing only filters the collected tree. It never scrolls to fetch more rows or bypasses a bound.

## Cooperating Electron applications

An application owner can explicitly serve one trusted, already-loaded HTTP(S) renderer from
its main process with the bundled [adapter](../python/jevdual/surface_inspect_electron.cjs) and
[fixed collector](../python/jevdual/surface_inspect_dom.js). Keep both files together.
Supply a private, owner-only directory, a fresh Unix socket path, the expected URL chosen by
the application, and a function that reads the native window number used by the platform SDK.
Electron's own BrowserWindow ID is a separate identifier. Reserve isolated world 17423 for the
adapter. The app controls opt-in and can close the server at any time.

```js
const {serveSurface} = require("./surface_inspect_electron.cjs");
const server = serveSurface({
  window: scratchWindow,
  nativeWindowId: readPlatformWindowNumber,
  expectedURL: trustedURL,
  socketPath: privateSocketPath,
});
server.on("error", handleObservationError);
// Share the private socket path and scratchWindow.webContents.id with the operator locally.
// End the opt-in with server.close(). Navigation also retires the server.
```

For a native Footwork session bound to that same window, supply **both** flags.

```sh
footwork inspect-surface --session runs/app --electron-socket "$APP_OBSERVATION_SOCKET" \
  --renderer-id "$APP_WEB_CONTENTS_ID"
```

The socket must be private and owned by the session app's main PID and user. The app first
announces `footwork.renderer.ready/1` with `window_id` and `renderer_id`. Footwork issues one
`footwork.renderer.observe/1` request with those IDs and a fresh nonce. The app echoes that
envelope plus a bounded structural `tree`. The adapter checks window, renderer, main frame and
URL around its fixed read. The client validates the nonce, recipients and every node, including
filtered-out branches. The exchange has a three-second deadline and a 64 KiB line limit.
The cooperating app must report its own state honestly. There is no port scan, debugging switch,
script argument, unsolicited attachment, retry or fallback to another observation route.

## Development qualification

The [local map experiment](experiments/recipe-chromium-v1.md) exercised the production CLI parser,
session claims and holder with headless Chromium. Reusing a row under a different declared index
retired its old path. A new scoped read found both buttons, while the session files and page input
counters stayed unchanged. The [receipt](../results/recipe-chromium-v1-20261214/summary.json) records
this separately from the subsequent recipe trials. Recipe actions use IDs from `look` only.

[Browser tests](../tests/test_surface_inspect_browser.py) run the real holder socket with a
simulated CUA window and client census. With `JEVDUAL_BROWSER_TESTS=1` they use disposable
headless Chromium, two loopback fixture origins and the real page connection. The test substitutes
the disposable launch's port-zero root lookup. It covers same-origin and sandboxed/foreign frames,
open and closed roots, slots, clipping, recycled rows, transient dismissal, an incorrect socket
owner and a same-URL reload during collection. [Native and renderer tests](../tests/test_surface_inspect.py)
use simulated window records, private sockets, a real Node process with simulated Electron
webContents, and a disposable native journal. They do not qualify live desktop accessibility,
an installed Electron application, headed Chrome, other hosts or end-to-end task completion.
See the [engineering notebook](notebook/2026-12-14-inspect-surface.md).
