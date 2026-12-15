# Check a shot before recording

`footwork preflight --session SESSION --plan shot.json` checks the **current** bound screen.
Use it before starting a take and again after each action that may have changed the screen.
It does not run a sequence or reserve an action for later.

For the [visible Orders filter](../evals/film_study/scenarios.json), put this in `shot.json`.

```json
{
  "schema": "shot/1",
  "steps": [
    {"op": "look"},
    {"op": "click", "target": "Open"},
    {"op": "read", "target": "4 open orders"}
  ]
}
```

```sh
footwork --json preflight --session "$session" --plan shot.json
```

If the current Open control qualifies, the third step is still unknown. Its result belongs to
a future screen. Check the action separately, use the normal guarded command if appropriate,
and inspect the resulting screen before preparing another shot. The planner does not perform
the click or assert that a filter changed.

For a Closed option below a panel fold, choose a **visible** control inside the intended
scrolling panel as an anchor. First check just the scroll.

```json
{"schema":"shot/1","steps":[{"action":"scroll","target":"Status filters","direction":"down"}]}
```

The [filmed scroll probe](filmed-scroll.md) checks the pin, scene, wheel recipient, panel
geometry and available travel. The pointer path is checked without playback. A legacy filmed
profile cannot scroll. After scrolling and checking the result, preflight a fresh step targeting
Closed. A hidden option cannot serve as a visible anchor.

## What the report means

Exit 0 means all *required* checks have a locally available route. Exit 4 withholds readiness
for a blocked or unknown check. Exit 2 rejects the plan. In structured mode read
`data.first_blocker` for the one-based step, axis, code and suggested remedy. Each
`data.steps` entry gives its required axes, individual statuses, reasons and permission.
Future steps stay unknown even if a control with the same label happens to exist now.

| Axis | What an available result establishes |
| --- | --- |
| `observe` | A fresh bound observation or retained CDP reference passed the relevant identity checks. |
| `interact` | The operation has a local route under the present delivery policy and the deterministic guards checked here. |
| `verify` | A receipt or requested readback mechanism exists. The outcome itself has not been measured. |
| `film` | The active session's recorded scene, reservation and pointer route passed the applicable pre-input checks. Recorded frames and capture timing still need separate review. |

Levels summarize the strongest established evidence in order from `none` to `observed`,
`interactive`, `verifiable` and `filmable`. Read `required` and the individual axes for
read-only operations. Permission describes the delivery posture the route needs. It may be
`background_only`, `foreground_permitted`, `exclusive_desktop`, `guarded_headless` or
`unknown`. An available route never constitutes permission to act. The report always has
`authorized: false`, `dispatched: false` and, for valid plans, `recheck_at_dispatch: true`.

## Input contract

* Use a regular UTF-8 JSON file up to 32 KiB with one to 32 steps. A plan can specify
  `schema` (defaults to `shot/1`), `film` (defaults to true), `snapshot_id` and `steps`.
  Set `film` to false to assess ordinary sessions. This cannot bypass an active filmed take.
* Each step uses either `op` or `action`. Selectors are nonempty printable labels up to
  256 characters, optionally scoped by role or `section:SECTION::LABEL`. For numeric
  IDs use a JSON integer and the last observation's `snapshot_id` at plan level. The
  ID is checked again on the fresh observation. A literal digit label uses `label:7`.
* `click`, `read`, `type`, `append`, `enter`, `hover` and `point` use `target`. A `drag`
  also takes `destination`. `scroll` accepts an optional target and direction (up, down,
  left or right). If omitted, selection follows the session's single-container rule.
  `look` needs no selector. `key`, `hotkey`, `menu`, `move` and `navigate` are recognized
  but lack an admission-only route in this format. Use the dedicated guarded workflows.
* `verify` defaults to `receipt`. Request `checked` to require observable toggle state,
  `field` for a text reader, or `completion` to explicitly require a task-specific
  completion oracle. A general completion oracle is unavailable. Verification remains
  unknown for gestures such as a drag without independent result evidence.
* Never include passwords, text to be entered, URLs to open, scripts, paths, input tokens or
  grants in a plan. The schema rejects payload fields, duplicate keys and unknown options.
  Use safe control labels. The report omits selector text, values, refs, URLs, file paths,
  raw exception messages and secret names.

## Route limitations

Native checks use an accessibility observation with no screenshot, Electron wake or trace
retention. Ordinary browser checks require the original pinned page and a live owned holder.
Missing holders cannot trigger driver startup. Desktop checks reuse the session claim and
read the current reservation. They do not request a new desktop reservation or open a portal
permission dialog. Ordinary app coordination is transient. An unsupported native Wayland
binding is reported explicitly. An XWayland window still needs qualified identity and
geometry. Dedicated Writer or mobile workflows do not gain generic session support here.

For `footwork browser cdp`, use the latest opaque ref inside a locally stored plan, for
example `{"film":false,"steps":[{"op":"click","ref":"CURRENT_OPAQUE_REF"}]}`. The holder
checks its unresolved-operation gate, retained session, frame, loader, backend node and
native-button eligibility. It preserves the reference and skips fresh snapshot allocation,
guard adapters, journal reconciliation and activation. A valid reference has no qualified
completion reader or filmed pointer, so a click still returns exit 4.

A durable native session or private browser handoff remains unassessed when a fresh check
could repair a journal, consume authority or revoke a private grant. A pending operation
must be resolved separately. Static permission checks use existing policy and inspect
matching grants without spending them. `judgment_at_dispatch` identifies operations that
normally require model judgment. Preflight makes no such call. Payload-sensitive checks,
judgment, permissions, ownership, scene and target identity remain authoritative at
dispatch. Do not replay an uncertain action based on a later successful preflight.
