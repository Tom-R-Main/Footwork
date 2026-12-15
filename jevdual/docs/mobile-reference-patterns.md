# Mobile reference patterns and remaining tests

Footwork uses **agent-device 0.22.0** to reach a named Android Emulator or iOS Simulator.
The other seven codebases are design comparisons. They add no dependencies, device permissions
or evidence of a successful run. Paths under each reference heading are relative to the root
of that checkout at the listed revision. This review read local sources without running them.

The [scratch session guide](mobile.md) describes the command surface. The important separation
is between **requested input**, **observed application change** and **what appears in a video**.
A confirmed mobile receipt supports the second claim only for the named postcondition.

## agent-device

The supported tag `v0.22.0` resolves to `2978c592c987`. The local checkout at `6bbe304bbb0b`
declares `0.22.5-dev` in `package.json`. The managed local scratch executable has a 0.22.0
manifest. [Binding and transport](../python/jevdual/mobile/driver.py) verify that manifest on
the direct iOS route. The T3 path relies on the trusted device-open result, exact target
arguments and managed launcher digest. This does not attest the version of a remote daemon.

| Footwork operation | Driver contract at the pinned tag | Where to verify it |
| --- | --- | --- |
| Bind and observe | Match the open session, device, platform and creation time. Bracket a snapshot with foreground and session reads. iOS uses `snapshot --observe-only` and requires no activation. | `packages/command-surface/src/capture/snapshot.ts`, `packages/command-registry/src/flag-definitions-workflow.ts`, `contracts/fixtures/ios-presented-surface.json` |
| Tap or replace text | Join the plain response ref to its `refsGeneration` as `press @eN-sG` or `fill @eN-sG --text-stdin`. A Footwork generation is a separate, single-use local grant. | `packages/daemon/src/core/ref-frame.ts`, `packages/daemon/src/execution/ref-positionals.ts`, `packages/command-surface/src/interaction/interactions.ts` |
| Scroll or swipe | Send one `gesture pan x y dx dy 450` for content navigation or one `swipe x1 y1 x2 y2` in the requested finger direction. The pan takes a delta, the swipe takes an endpoint. A fifth swipe duration is retired. | `packages/gestures/src/gesture-normalization.ts`, `packages/command-surface/src/interaction/gesture.ts` |
| Interpret the response | Request `--json --no-record`. Keep possible delivery uncertain unless the driver's negative disclosure and a narrow pre-dispatch reason agree. A successful command still needs fresh readback. | `packages/command-registry/src/flag-definitions-action.ts`, `contracts/fixtures/dispatch-disclosure.json` |

The older `~s` pin spelling caused a [false positive in an early fixture](notebook/2026-12-14-mobile-scratch.md).
There is no fallback to a bare ref. The ref-frame, gesture normalization and interaction CLI readers
above are unchanged between the tag and this checkout. Other behavior has moved. The newer
`apple/runner/AgentDeviceRunner/AgentDeviceRunnerUITests/RunnerTests+TextEntryFocus.swift`
opens a focus confirmation window after the tap returns. The dispatch fixture adds
`ALERT_NOT_LAUNCH_CONFIRMATION`. Neither observation widens Footwork's no-send allowlist.

**Android recovery boundary.** In `packages/daemon/src/execution/android-system-dialog.ts`,
readiness can close and relaunch a non-provider session's own unresponsive app. Under
`packages/daemon/src/execution/interaction/internal/`,
`interaction-touch-android-readiness.ts` checks the expired ref frame, while
`interaction-gesture.ts` can continue a coordinate gesture and attach a warning. One Footwork
request may therefore entail extra driver activity. A changed tree can reveal the problem,
but an identical replacement screen is insufficient to rule it out. Do not treat this route
as guaranteeing uninterrupted app lifetime.

Footwork checks the pinned warning strings and error messages at the response boundary.
The singular `warning` and plural `warnings` fields are composed in
`packages/command-output/src/output-common.ts` and `packages/kernel/src/success-text.ts`.
A matching start response grants no session. On an existing pre-input read the grant is retired.
At or after a possible send the receipt stays unknown, even with a conflicting no-send assertion.
Only a fixed reason code is retained. The [recovery scenarios](notebook/2026-12-15-mobile-recovery.md)
use simulated responses. A warning omitted by the daemon or changed in a future version may
escape this check. Neither a capture nor a fresh snapshot can reconstruct undisclosed driver actions.

Before changing the pin, exercise both grammar versions with expired refs, unsupported swipe
arity, lost or conflicting delivery evidence, recovery warnings, a replacement foreground app
and the keyboard-visible iOS form. Verify that no possibly delivered action is replayed.
See the [adapter contracts](../tests/test_mobile.py) and [mobile scenarios](../tests/test_session_scenarios.py).

## Session and observation design

### appium · `36a7e8e1de8f`

`packages/base-driver/lib/basedriver/capabilities.ts` validates requested capabilities and
rejects conflicting keys when merging candidates. `packages/base-driver/lib/basedriver/driver.ts`
creates and retires a session. Footwork applies the narrower part of this pattern in
[capabilities and start](../python/jevdual/mobile/__init__.py). Capability discovery is offline,
the app must already be open, and identity and grants are validated before use. It does not
negotiate W3C alternatives, install drivers or create device sessions. Test two host bindings
with the same visible device name and a recreated driver session with the old name. Require
a refusal before either can inherit an old generation.

### mobilerun · `4b9a33389165`

`mobilerun/core/screen/snapshot.py` keeps pixels and native element handles out of the serialized
view while retaining a fingerprint. `mobilerun/utils/tools/dispatch.py` authorizes calls using
task-local metadata. Footwork similarly keeps a keyed screen digest and returns only granted
controls. The [journal](../python/jevdual/mobile/journal.py) records pending custody before the
external call and preserves unresolved operations across restart. There is no screenshot grid,
model-selected fallback or autonomous retry. Exercise a crash after delivery and before readback
from two processes. Only one writer may send, the second must stop, and a review must preserve
the original uncertainty without exposing values.

### uiautomator2 · `827f20e002ce`

`uiautomator2/_selector.py` separates element waits from input. `uiautomator2/__init__.py`
scopes operations to a display and bounds a swipe-based long press against its RPC timeout.
`uiautomator2/core.py` can retry a failed JSON-RPC call after restarting the server. Footwork
adopts a stricter split. A bounded wait can repeat an unchanged, scoped observation only.
It never resends input, changes display or pastes via the clipboard. Check a late reply after the
client timeout and a display switch with unchanged dimensions. A late result cannot authorize
a second input. Require an explicit display binding before supporting secondary displays.

## Touch and picture geometry

### AXe · `ecbc4f831eae`

`Sources/AXe/Utilities/AgentModePathAdmissionGuard.swift` checks target identity, native
freshness and competing recipients along a gesture. `Sources/AXe/Utilities/AgentTypedTextSettle.swift`
allows time for asynchronous edits. Footwork's [gesture planner](../python/jevdual/mobile/gestures.py)
checks the granted panel, keyboard, path bounds and actionable or foreign controls at the start.
It requires exact text equality and verifies movement with shared visible descendants.
A stable wrong value, a suffix match or a single surviving row cannot qualify. There is no
continuous native path monitor or multi-contact injection. Test an actionable overlay that
appears after the last tree read and a formatter that accepts a prefix then changes it.
Until an independent receiver observation exists, a single snapshot cannot exclude that race.

### mobile-mcp · `2e10ec1450e5`

`src/server.ts` uses `src/coordinate-mapping.ts` to explain screenshot scaling, clipping
offsets and orientation. Footwork retains Android pixels and iOS points in driver space.
It rejects nonzero viewport origins and invalidates a changed observed surface, including
reported rotation changes with the same dimensions. It never turns a screenshot into input.
Test portrait, landscape, 180-degree rotation, a cropped simulator and unequal horizontal
and vertical scale using independent fiducials. Withhold a spatial overlay whenever any
mapping is ambiguous. An unreported rotation can still escape observation.

### Glidex · `225798f9a29c`

`Sources/GlidexCore/GestureRecording.swift` bounds versioned events and source dimensions.
`Sources/GlidexCore/GestureRecorder.swift` normalizes anchors and contacts, and
`Sources/GlidexCapture/OverlayCalibration.swift` scopes alignment to display geometry.
The [Footwork exporter](../python/jevdual/mobile/export.py) borrows the explicit source space
and versioned format. It emits normalized **requested** pan and swipe endpoints only.
A ref-only tap or fill has no coordinate. There are no invented intermediate contacts, finger
IDs, replay streams or pixel overlays. Test the [interchange](mobile-interchange.md) against a
consumer that keeps missing, refused, cancelled and unknown events distinct and never draws a
contact from a caption.

### scrcpy · `3d624f8bab12`

`server/src/main/java/com/genymobile/scrcpy/video/ScreenCapture.java` composes crop and
orientation transforms. `server/src/main/java/com/genymobile/scrcpy/control/PositionMapper.java`
rejects stale video dimensions. `app/src/recorder.c` rebases and rescales media timestamps.
Footwork likewise keeps time and geometry explicit, with no scrcpy transport or capture
backend. Its host-monotonic call bracket includes process and transport time. The optional
WebVTT track requires an independent clip origin, duration and bounded clock error.
Test a trimmed or retimed clip, an origin discontinuity and drift across a long recording.
A mapping valid only at the first frame must not qualify the rest of the clip.

## What was actually observed

The [development report](../results/mobile-scratch-20261214/report.md) and
[redacted receipts](../results/mobile-scratch-20261214/summary.json) cover one synthetic app
on Android 16 API 36 and iOS Simulator 27.2. They record the filter, exact edit, save,
directional movement and post-cancellation refusal. The displacement estimates describe
visible content, including inertia. Early uncertain operations remain in the evidence.
The summary records the exercised revisions under `source`. The scratch app
used `fef2d158`, the adapter used `0fc10cbd` and the swipe revision was `83548827`.
The [surface and helper guards](notebook/2026-12-14-mobile-evidence.md),
[interchange](notebook/2026-12-14-mobile-interchange.md) and
[additional checks at `61829fa7` (FWPW57)](notebook/2026-12-14-portable-workflows.md)
have separate offline coverage.

**Mobile film remains unassessed.** Android panel screenshots failed and were excluded. These
runs did not establish a recording, a frame clock, a physical contact or a successful DemoGeek
import. A production check still needs an authorized recording of each scratch layout, a
measured viewport-to-frame transform, independent synchronization throughout the uncut clip
and a consumer round trip that preserves timing uncertainty. Compare the original media bytes
before and after import. The optional intent captions must remain separate from the raw film.
