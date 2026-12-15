# Mobile development qualification

Run on 2026-12-14 local time against the [disposable boards](../../evals/mobile_scratch/).
The [redacted evidence](summary.json) is an allowlisted projection of retained Footwork
receipts and post-cancellation responses. Each bracket spans the host's call into the driver.
It is an upper bound on timing uncertainty for the command, never a device contact timestamp.
Earlier development records reflect the metadata available when the action was attempted.

| Fresh session | Android Emulator | iOS Simulator |
| --- | --- | --- |
| Filter | Appeared | Appeared |
| Field | Exact replacement | Focus observed, then exact replacement |
| Save | Independent result appeared | Independent result appeared |
| Scroll down | −371 px, 10 shared anchors | −97 pt, 13 shared anchors |
| Swipe up | −1099 px, 6 shared anchors | −385 pt, 5 shared anchors |
| Look after cancellation | Refused | Refused |

On Android, an additional planned downward swipe contacted a button and was refused before
delivery. The subsequent upward swipe was a new operation over inert content. Both platforms
used 15% contact travel and an explicit 10 s verification budget. Output magnitudes include
inertia. They are measured content offsets, and are not comparable across screen sizes or units.

## What changed during development

* A changing Android status caption initially invalidated an unchanged recipient. After a
  fresh read and a narrow system caption exclusion, the app saved once. An earlier long pan
  and return swipe also produced distinct readbacks.
* The iOS runner initially required an explicit focus step. The first save while dismissing
  its keyboard remained uncertain. Later reads of the scratch app were used for review only.
  A new run with a settling allowance confirmed the result.
* A fractional difference in the iOS panel height previously left a scroll unknown. On
  the next run the panel was measured, a proposed start over a child was rejected, and a
  new upward swipe returned an incomplete first tree. The session was cancelled and reviewed.
  A separate run with an initial pause for inertia confirmed each step. No unknown receipt
  was rewritten as successful.
* Each attempt used a fresh generation and operation ID. The journal blocked further input
  after uncertain delivery. The final sessions were cancelled and refused further observations.

Only the two named synthetic apps and an app-scoped accessibility observer were exercised.
Android panel screenshots failed and were excluded. No recording, decoded contact, physical
device, authentication, different app or background interaction is qualified by this result.
