# Footwork mobile scratch sessions

Use `footwork mobile` for an explicitly authorized, disposable test app on an Android Emulator or
iOS Simulator. It attaches to an open app, observes its accessibility tree, sends one requested
touch or text replacement and checks the result in a fresh observation. A mobile receipt describes
touch on a screen. It contains no desktop pointer trajectory, cursor dwell or film quality claim.

```sh
footwork --json mobile capabilities
```

This offline command lists the adapter contract. It does not discover devices or establish runtime
access. The supported CLI grammar is agent-device 0.22.0. See the
[scratch app sources](../evals/mobile_scratch/), [mobile contract tests](../tests/test_mobile.py) and the
[reference revisions, design tradeoffs and remaining tests](mobile-reference-patterns.md).

## Bind a device and grant actions

1. Choose a disposable, installed app with stable accessibility identifiers. Use an isolated emulator
   or simulator. No personal accounts, secrets, purchases, messages or persistent production data
   belong in this workflow.
2. Use T3's `device_list` and `device_open` for the chosen host and device. Keep the raw, trusted
   `device_open` result in a private file outside the checkout. It must include the `device` object
   and the `agentDevice.command`, `agentDevice.session` and `agentDevice.targetArgs` fields. Never
   substitute a shell snippet or an untrusted file. The command is an executable.
3. Open the authorized scratch app first using that exact T3 launcher, in the same device session.
   Leave the device open. Avoid concurrent automation and manual interaction while a gesture is in
   progress. Footwork sends no launch, close, alert, permission or session-transfer commands.
   On Android the driver itself can close and relaunch an unresponsive app during a command.
   See the [recovery boundary](mobile-reference-patterns.md#agent-device).
4. Set `BINDING`, `HOST_ID` and `DEVICE_ID` to the private file path and the exact identities from
   T3. Choose a fresh Footwork session name and fresh operation IDs. The session name is distinct
   from the T3 driver session. Use the identifiers shown by the app's own snapshot.

For the bundled scratch app, iOS identifiers are short names. Android resource IDs include the
package prefix. The examples below use a shell variable to preserve the whole identifier.

```sh
P='org.footwork.Scratch:id/'            # Android
# P=''                                  # iOS with a T3 binding
S=board-example
footwork --json mobile start --session "$S" \
  --binding "$BINDING" --host-id "$HOST_ID" --device-id "$DEVICE_ID" \
  --app-id org.footwork.Scratch --allow-scratch \
  --allow "tap=${P}apply_filter" --allow "read=${P}filter_applied" \
  --allow "tap=${P}project_name" --allow "text=${P}project_name" \
  --allow "tap=${P}save_name" --allow "read=${P}name_saved" \
  --allow "scroll=${P}scroll_panel" --allow "swipe=${P}scroll_panel"
```

Each `--allow` grants exactly one action on one identifier. The `read` grant lets a separate
observer verify a change. A text grant authorizes replacement of that scratch field's value.
The caller is responsible for identifying a disposable build. The adapter checks app identity,
action scope, sensitive-control signals and the existing destructive keyword list. It cannot
inspect what every application handler will do.

The T3 path checks platform, device ID, host, virtual device status, the managed launcher under
`~/.t3/userdata/device/targets/`, the bound selector and config path, and a digest of the executable
and its launcher. Footwork
does not read the T3 credential file or append targeting overrides. Agent-device's session list
must report the same mobile simulator or emulator and creation time. A host restart or changed
launcher invalidates the binding. This is cooperative custody under one user account. It cannot
prevent a different process from interacting with the same device.

### Separately authorized local iOS runner

Only for the dedicated `org.footwork.Scratch` fixture on a local Mac, an already-opened, expressly
authorized iOS runner may replace the binding and both device selectors
in the start example. Use `P=''` for the scratch identifiers.

```sh
--direct-ios --driver-session footwork-ios-example --host-id local --device-id "$SIMULATOR_UUID"
```

Keep the app ID and explicit grants. Supply host and device only once. This path requires a
nonzero simulator UUID, a `footwork-ios-` driver session, the local socket and the managed
`~/.t3/tools/agent-device/0.22.0/node_modules/.bin/agent-device` entry and manifest. It loads
an empty explicit config to avoid inheriting project or user connection settings. The same
device lock and unresolved-operation checks cover both entry points. This route is never
selected automatically.

The [recorded iOS steps](../results/mobile-scratch-20261214/report.md) used this direct
route. In a runner observation with unknown presentation, the focus and visible
keyboard exceptions apply only to the direct scratch fixture and its `project_name`
field. A T3 binding does not grant these exceptions. Stop if a tap or fill cannot
establish the required keyboard, focus or presentation evidence.

## Observe and act

```sh
footwork --json mobile look --session "$S"
```

Read `data.controls` and copy `data.generation` to `G`. Only the granted identifiers, their
geometry and availability are returned. Each operation needs a **new look and a new operation
ID**. The examples are independent command forms. Refresh `G` before running each one.

```sh
footwork --json mobile do tap "${P}apply_filter" --session "$S" \
  --operation-id board-filter-1 --generation "$G" \
  --expect-id "${P}filter_applied" --expect-state appears

# iOS scratch runner with the direct grant described above. Refresh G before each operation.
footwork --json mobile do tap "${P}project_name" --session "$S" \
  --operation-id board-focus-1 --generation "$G" \
  --expect-id "${P}project_name" --expect-state focused --wait-ms 10000

printf '%s' 'Harbor' | footwork --json mobile do text "${P}project_name" --session "$S" \
  --operation-id board-type-1 --generation "$G" --text-stdin --wait-ms 10000

footwork --json mobile do tap "${P}save_name" --session "$S" \
  --operation-id board-save-1 --generation "$G" \
  --expect-id "${P}name_saved" --expect-state appears --wait-ms 10000

footwork --json mobile do scroll "${P}scroll_panel" --session "$S" \
  --operation-id board-scroll-1 --generation "$G" --direction down \
  --distance-percent 15 --expect-id "${P}scroll_panel" --expect-state moved --wait-ms 10000

footwork --json mobile do swipe "${P}scroll_panel" --session "$S" \
  --operation-id board-swipe-1 --generation "$G" --direction up \
  --distance-percent 15 --expect-id "${P}scroll_panel" --expect-state moved --wait-ms 10000
```

| Action | Input and evidence |
| --- | --- |
| `tap` | One press using a fresh generation-pinned ref. Choose `appears`, `focused`, `checked`, `unchecked`, `selected`, `unselected`, `value` or `label`. `focused` is limited to the target field. |
| `text` | One pinned fill with stdin. Confirmation requires the same editable field to expose the exact changed value. |
| `scroll` | One bounded pan in the named panel. The direction describes navigation through content, so `down` moves visible items upward. |
| `swipe` | One bounded contact moving in the stated finger direction. A downward swipe expects items to move down. |

For exact `value` or `label` expectations, supply the comparison string with `--text-stdin`.
That string stays in the client. Input is a single nonempty printable UTF-8 line up to 4096
bytes. One final line feed is removed. Spaces and case are significant. Footwork passes fill
text on stdin and requests `--no-record`. It retains no raw tree, ungranted labels, field
values, stdin, driver stderr or screenshots. The driver and the scratch app may maintain
their own diagnostics. Use non-sensitive fixture data.

For scroll and swipe, `--distance-percent` accepts integers from 10 to 50. The default is 50.
It changes the requested travel along the panel axis, with the same starting point for a
given direction. A shorter contact can preserve overlap on an inertial surface.
The examples use downward navigation followed by an upward finger swipe.
Start with more content below and a clear contact point. The opposite direction
on the original scratch layout intersects a control and can refuse with
`actionable_contact`. A list of full-width buttons may have no safe contact.
A field inside an actionable wrapper can also be refused.

To avoid a known control on the center line, select a clear starting
lane explicitly with `--lane`. Up and down gestures accept `left`, `center`
or `right` at 25%, 50% or 75% across the panel. Left and right gestures
accept `top`, `center` or `bottom` at the same fractions of its height.
The default is `center`. This moves only the cross-axis position. Footwork
still checks the bounds, keyboard, actionable controls and foreign overlays.
A refused contact ends the attempt. It never searches for another lane.

For a slower demonstration, request a pan with `--pan-duration-ms` on
`scroll` only. Accepted values are integers from 100 to 5000 ms. The default
is 450 ms. Here is an independent example for a clear right-hand lane with
content below. Start with a fresh `look` and confirm the lane is suitable.

```sh
footwork --json mobile do scroll "${P}scroll_panel" --session "$S" \
  --operation-id board-paced-1 --generation "$G" --direction down \
  --lane right --pan-duration-ms 1800 --distance-percent 15 \
  --expect-id "${P}scroll_panel" --expect-state moved --wait-ms 10000
```

The [timeline](mobile-interchange.md) identifies an explicit pan duration
as `intent.requested_duration_ms`. Actual contact timing is unknown. The
driver controls finger swipe timing. Text is sent as one fill. The lane
and duration controls have been tested on simulated driver replies.

For `moved`, the observer must be the same panel. At least two distinct visible child positions
must support one consistent displacement in the requested direction. Repeated labels without
distinguishing IDs, changed bounds, disagreement or insufficient overlap leave the movement
unverified. Comparing iOS panel and child dimensions allows one millionth of a point to account
for floating-point representation. Android dimensions are exact. The receipt gives anonymous
support count and observed displacement in Android
pixels or iOS points. This measures visible content movement. It cannot verify a physical
finger path, an exact scroll offset or whether an off-screen destination was reached.

By default there is one post-action observation. `--wait-ms` from 1 to 10000 sets a total
monotonic readback budget after acknowledgement, including the first complete
observation and any settling time. Only an unchanged, scoped observation can
be polled again. An iOS tap with an admitted visible or docked-tree derived
keyboard and at least 1000 ms of budget uses 500 ms before the first read
to allow dismissal. An iOS swipe with at least 2000 ms of budget
uses 1000 ms before the first read for inertia. The thresholds enable a pause.
They can leave too little time for the observation. The scratch examples use
10000 ms to allow for both. An expired readback leaves the operation uncertain
and requires review. A refused scene, scope change, unexpected
value, label fallback or negative hit disclosure stops verification. Waiting never sends input.

## Evidence and recovery

```sh
footwork --json mobile status --session "$S" --operation-id board-save-1
footwork --json mobile cancel --session "$S"
```

Inspect `data.receipt`. For `do`, exit 0 requires a confirmed postcondition. Exit 4 means a
refusal. Exit 5 retains an unknown outcome after possible input. Completion of `status` or
`cancel` makes no claim about the preceding app action.

The timing fields under `details.host_monotonic_ns` bracket the client call, including process
startup, transport and reply handling. `observed` marks completion of the last qualified read.
They are host observations with uncertainty across that interval. They cannot locate a physical
touch on a device or video frame. Backend/version metadata is allowlisted. The private SQLite
journal under `~/.local/state/footwork/mobile/` retains identifiers, grants, binding metadata,
a keyed screen digest, and operation receipts. Operation IDs remain consumed across sessions
on that device. Keep sensitive text out of identifier and session names.

A single writer records pending custody before invoking the driver. Cancellation before that
boundary blocks input. Cancellation afterward permanently blocks new input while the current
operation can still finish its readback. A timeout, crash or lost reply can leave an operation
`pending` or `unknown`. Inspect its receipt and the scratch device before doing anything else.
A narrow set of documented driver admission failures with explicit `dispatched: no` can be
recorded as refused. Missing or contradictory evidence stays uncertain.

A recognized Android app recovery warning returns `driver_recovery_disclosed`. A failed recovery
attempt returns `driver_recovery_failed`. Neither diagnostic includes the original message.
If it arrives during start, no session is created. During a look or a pre-input check, the active
session is cancelled and the requested input is withheld. In that case a refusal describes the
requested input alone. The driver may already have interacted with the app or a system dialog.
If recovery is reported by the action or a later observation, the operation remains unknown and
requires review even when the new screen looks correct. These checks cannot prevent autonomous
driver recovery or identify a silent relaunch.

An unresolved operation blocks another session on that device. After cancellation and manual
review of the exact operation indicated by `data.review_operation_id`, acknowledge it explicitly.

```sh
footwork --json mobile cancel --session "$S" --reviewed-operation "$REVIEWED_ID"
```

The original result stays unknown. The old session remains cancelled. Any subsequent work
requires a fresh session and different operation IDs. Never replay a possibly sent action.

## Limits

The generation expires after 60 seconds and is consumed once. A new unscoped capture must
advance the driver generation by exactly one. The adapter rechecks the app, session, viewport,
controls and screen digest before dispatch. It ignores only two volatile Android status-bar
descriptions on the system clock and network elements. A layout or viewport change invalidates
the plan. Driver 0.22.0 can omit rotation and capture scale. The adapter binds the viewport,
any reported pixel density and any supplied rotation or scale. A rotation that leaves all
observed properties identical cannot be detected.

On a supported scene, a missing keyboard observation requires a separate platform-matched
status reply saying the keyboard is hidden. A tap or fill above a visible keyboard requires a
measured band. A derived band must come from the docked keyboard tree. Scroll and swipe need
a hidden keyboard. An unknown iOS presentation requires a stricter scene check
first. A missing keyboard, visibility-only reply or derived band cannot establish
that scene. If the driver's reference resolution is present for a tap or fill, it must
say the exact ref resolved before dispatch. A warning that XCTest failed the tap cannot be
overridden by a changed screen. A contradictory driver message can also
invalidate a claim that it sent nothing. Record that result as unknown
and review it without replaying.

An empty iOS field can expose its placeholder as its accessibility value. When the expected
field value equals that placeholder, Footwork refuses before sending, or records an unknown
outcome if it discovers the ambiguity after sending. A separately observed label can still
supply evidence for a label predicate. An absent field value without explicit
hint evidence cannot establish an empty starting value.

iOS reports runner-observed foreground state. This cannot prove exclusive visual ownership.
An unknown presentation is admitted only on the named scratch app with a healthy observe-only
capture, one full application scene and positive target hit evidence. A visible additional
keyboard window has a further exception solely on the direct scratch route, with a measured,
owned keyboard subtree and a focused field clear of its band. Known actionable children and
foreign overlays at the planned contact are refused. Accessibility data can miss an overlay
or change between the last observation and dispatch. Physical devices, arbitrary coordinates,
secure fields, general background interaction and automatic retry remain outside this adapter.
