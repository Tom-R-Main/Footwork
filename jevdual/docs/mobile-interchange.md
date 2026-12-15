# Mobile intent and timing for postproduction

`footwork mobile export` projects the private [mobile receipt journal](mobile.md) into a versioned
timeline. A video editor or a DemoGeek importer can use it to align the **intended** action with
the host call that requested it. Neither the CLI acknowledgement nor an accessibility readback
reveals a finger's actual location or contact time.

The exporter is offline. It reads one consistent SQLite snapshot with read-only access. It opens
no device, app or media file. It can run after the simulator closes or a session is cancelled.
An export does not acknowledge, recover, retry or resolve an operation.

## Export existing receipts

Choose a new directory under an existing private parent. Avoid putting session and operation names
in filenames or sharing the source journal. The following examples use shell variables for local
identifiers.

```sh
footwork --json mobile export --session "$SESSION" --output "$PRIVATE_PARENT/take-one"
```

The new directory has mode `0700` and each file has mode `0600`. Existing destinations are
refused, including symlinks. The CLI returns file names and counts only. Retain these files
privately. Even without content or identities, gesture geometry and timing may be sensitive.

By default all operations in the session are exported in insertion order. To select a sequence,
repeat `--operation-id` with distinct operation IDs in the desired order.

```sh
footwork --json mobile export --session "$SESSION" --output "$PRIVATE_PARENT/take-selection" \
  --operation-id "$SCROLL_ACTION" --operation-id "$SAVE_ACTION"
```

An absent requested operation gets a `missing` row in its requested position. An absent session
refuses the export. The command accepts up to 256 selected IDs or 10,000 rows per full session.
For identical inputs and options, output files are byte-identical. There is no export wall time,
machine identity, file path, user label, real operation or session ID, device key, app identifier,
driver ref, field content, recorded text, review token or raw driver message.

## Read the timeline

`mobile-timeline.json` has schema `footwork.mobile.timeline/1`. Its top level carries
`session_cancelled`, `clock`, `interval_basis`, `device_contacts`, `coordinates`, optional
`clip_mapping` and an ordered `events` array. Each event has the following fields.

| Field | Interpretation |
| --- | --- |
| `action_id` | Local ordinal such as `action-00001`. Join it to a cue in the same export. Reordering or filtering changes the numbering. |
| `action` | `tap`, `text`, `scroll`, `swipe` or `unknown`. |
| `outcome` | The source disposition, including `confirmed`, `refused`, `pending`, `unknown`, `cancelled` or `missing`. Unrecognized outcomes map to `unknown`. |
| `cancelled` | True when this operation records cancellation. The independent top-level flag preserves a later session cancellation without rewriting an earlier outcome. |
| `timing` | A host client-call bracket and its width, with independent readback time when available. |
| `intent` | Explicit normalized driver endpoints and command direction, or null when the receipt cannot support them. |
| `cue` | A calibrated interval in integer milliseconds or a controlled `withheld` reason. |

Read nanoseconds with an integer-preserving decoder. The clock is the client host's Python
`time.monotonic_ns()`. It may differ from a capture clock or a remote device clock.
`timing.call_start_ns` and `timing.call_end_ns` enclose the driver invocation, including process
startup and transport. `interval_width_ns` is their difference. `readback_ns` is when the host
finished its last recorded observation. A readback observation by itself does not prove success.
The status is `observed`, `call_only`, `invalid_observation`, `missing` or `invalid`.
Older receipts can lack timing entirely. No wall time is substituted.

Only a validated numeric `swipe` or `gesture pan` plan yields `intent`. Its basis is
`requested_driver_endpoints`. The two `[x, y]` pairs are fractions of the observed viewport,
origin at top left, increasing rightward and downward. A scroll direction describes content
navigation, so scroll down has an upward finger plan. The viewport may be a cropped app window.
A consumer drawing over a recording needs an independent mapping of that viewport to the frame
and must account for crop, orientation and letterboxing. Neither a semantic tap ref nor a field
fill establishes numeric endpoints. Both export null geometry. No interpolated contacts, synthetic
press timestamps, pointer events, platform replay commands or keyboard contents are generated.

A scroll requested with `--pan-duration-ms` (100–5000, default 450) records that value beside its
plan. Its `intent` then adds `requested_duration_ms`, the duration argument passed to the driver's
`gesture pan`. It is a request, not a measured contact time. The host call interval still bounds
any cue, and nothing reports how long the finger was in contact. A receipt written without the
option has a final pan argument of 450, no declaration and no `requested_duration_ms`, so older
and default exports are unchanged. A final argument other than 450 must equal a declared integer
inside the admitted range. An undeclared, mismatched, non-integer or out-of-range value, or a
duration declared on a swipe, makes `intent` null and withholds the cue as `no_numeric_plan`.
A `--lane` choice only moves the start across the panel, so the normalized endpoints already
include it and the exporter adds no lane field.

A pending or unsuccessful operation may still have a requested plan. Keep the outcome with it.
A confirmed operation means the specified app postcondition was observed. It does not qualify
the recorded pixels, prove a delivery time or certify an editor's cut.

## Add an optional WebVTT cue track

Use a clip whose timing has an independently established mapping to the same monotonic host clock.
Set the first frame's host timestamp, the duration of the uncut clip, and an absolute error bound
valid across that clip. The mapping assumes the original playback rate and contiguous time.
For an edited, retimed, differently clocked or uncalibrated clip, omit these options.

```sh
footwork --json mobile export --session "$SESSION" --output "$PRIVATE_PARENT/take-timed" \
  --clip-start-host-ns "$FIRST_FRAME_HOST_NS" --clip-duration-ns "$DURATION_NS" \
  --clock-error-ns "$KNOWN_MAPPING_ERROR_NS"
```

Supply all three values together. For an eligible operation, the exporter subtracts the clip
origin from the host call interval, expands both ends by the clock error, then rounds the start
down and the end up to whole milliseconds. It never uses the midpoint as a touch timestamp.
The complete expanded interval and the readback must fit the clip.

The optional `mobile-intent.vtt` is a separate caption track. An example caption is
`Intent · scroll down`. It contains no video or location overlay. Only confirmed, uncancelled
operations with validated numeric intent, complete timing and a usable clip mapping qualify.
If none qualify, the exporter omits the cue file and records the withholding reason on each
timeline row. The JSON timeline is written last. A failed write removes the partial output.

## Reference boundaries

The design draws on Glidex's versioned recording and normalized-coordinate model and on
agent-device's distinction between native capture and derived artifacts. These are separate
interchange formats. This file describes a downstream editorial input. It does not assert
compatibility with Glidex's replay decoder or a desktop pointer-proof parser. See
[the offline contract tests](../tests/test_mobile_export.py) for the privacy, uncertainty,
calibration and failure cases.
