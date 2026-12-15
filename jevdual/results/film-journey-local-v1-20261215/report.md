# Local operator journeys on macOS

The first attempts met both criteria on **0/2 layouts**. Across all attempts, **1/2 layouts** saved one fixture project and reopened with every original member verified. Each recovery uses a fresh browser and operation. A later success leaves the original decision unchanged.

| Layout | Attempt | Footwork | Dispatched | Saves | Recorder and reopen |
|---|---:|---|---:|---:|---|
| Harbor | 1 | `29e1c077` | 5 | 0 | `field_changed`, `client_eof` |
| Harbor | 2 | `a8b19d9e` | 0 | 0 | `pointer_moved_idle`, `client_eof` |
| Harbor | 3 | `a8b19d9e` | 5 | 0 | `preflight_refused`, `client_eof` |
| Harbor | 4 | `3d82f7f3` | 9 | 1 | Eight original members verified |
| Folio | 1 | `3d82f7f3` | 0 | 0 | `pointer_moved_idle`, `client_eof` |
| Folio | 2 | `30b5df03` | 1 | 0 | `pointer_changed_before_scroll`, `client_eof` |

## Harbor attempt 4

The fixture verified the filtered rows, both fields, one save and the reopened result. Of 9 dispatches, 7 receipts confirmed an effect. 2 focus receipts remained suspected no-ops. The browser returned 6 click acknowledgements outside the 2 ms bound. None of these acknowledgements measures a physical button press.

DemoGeek aligned 7/7 moving arrivals from 1722 frames with reported lag of 0 frames. The two typing gestures stayed stationary and supply no moving arrival. The poster reported a p99 gap of 20.42 ms. The session proof verdict was `failed`. Capture verification did not pass. The summary preserves each gate and the missing Fitts assessment.

The closed timeline lasted 56.55 s. It contained 30.83 s inside actions and 24.12 s between actions. The lead and tail account for 1.60 s. The action intervals include 5.31 s of explicit holds and 4.67 s from first to last pointer post per movement.

In a fresh local project the verifier checked all eight stored byte strings and their digests. It rejected separate edits to the operation journal, timeline and binding, then accepted the restored originals.

## Scope

Only the two local layouts, natural profile, silent Chrome window and local checks were in scope. The times between commands include observation, scene checks and preflight. Their duration alone cannot tell an editor what can be cut. No viewer preference, deployment reliability or physical press timing was measured.

The [registration](../../docs/experiments/film-journey-local-v1.md) specifies the primary result. The [summary](summary.json) lists the source digests and independent measurements. The private media and session contents stay outside the repository.
