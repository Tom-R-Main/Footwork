# Portable workflows and recorded demonstrations

Start with the result the audience should see. For example, a filter demo
ends when the matching orders are visible. A press alone only establishes
that the driver sent input.

## Pick the route

| Goal | Entry point | Evidence and limits |
| --- | --- | --- |
| Explain a browser interaction | [Filmed performance profiles](motion-profiles.md) and [preflight](shot-preflight.md) | [Two Linux panel takes](../results/film-filter-frame-dwell-v1-20261215/report.md) passed the applicable capture checks. [Mac rehearsals](../results/film-filter-local-v1-20261214/report.md) needed additional attempts. |
| Demonstrate a form | [Field focus and phrase typing](filmed-typing.md) | [Both recorded nine-step journeys](../results/film-journey-frame-dwell-v1-20261215/report.md) confirmed every app effect. Stationary typing gives no moving arrival to grade. |
| Explain a local editor or map | [Data-only recipes](recipes.md), [surface inspection](inspect-surface.md) | [Map and editor checks](experiments/held-recipe-proof-v1.md) use exact readback. The recipes are candidates for a new app until its controls and postconditions are checked. |
| Interact with a native document | [Linux setup](linux-support.md), [X11 Writer](linux-x11-writer.md), [native typing](native-filmed-typing.md) | [Hyprland Writer](../results/portable-linux-vm-v1-20261215/report.md) verified a scoped edit on a scratch document at unit and fractional scale. It did not verify a disk save or an arbitrary Wayland app. |
| Check GNOME or KDE availability | [Portal discovery and consent boundaries](portable-linux-portal.md) | [Live isolated backends](../results/portable-linux-portal-v2-20261215/report.md) exercised negotiation, cancellation and error handling. Post-grant pointer delivery remains unqualified. |
| Demonstrate a phone workflow | [Mobile guide](mobile.md), [cue export](mobile-interchange.md) | [Android Emulator and iOS Simulator](../results/mobile-scratch-20261214/report.md) exercised the two scratch boards. Each operation has a host time bracket. No general mobile recording or device contact timestamp is implied. |
| Work on two independent desktops | [Recording workers](recording-workers.md) and [coordination](desktop-coordination.md) | [Two-VM recording](../results/parallel-vm-workers-v1-20261215/report.md) used separate boots and real recorders. Desktop commands still serialize within each guest. |

Use the [installation guide](quickstart.md) for dependencies. On a new host,
these commands inspect the available tools and contracts without starting a take.

```sh
footwork doctor
footwork --json tools
footwork --json schema start
footwork --json schema take
footwork --json schema worker
footwork recipe list
footwork --json mobile capabilities
```

## Rehearse one result at a time

1. Choose an owned scratch window and obtain permission for what the recorder will
   see. For sign-in, follow the [private browser handoff](private-browser.md)
   with recording stopped. Keep credentials out of plans, command arguments,
   traces and recordings.
2. Choose a [profile](motion-profiles.md). `natural` suits an ordinary walkthrough.
   `presenter` allows more room to read. `efficient` was used for the
   [inter-action comparison](../results/film-journey-pacing-v1-20261215/report.md).
   For these X11 fixtures, [flow mode](linux-warm-capture.md#shorter-pauses-between-actions)
   shortens the gaps while preserving the reading holds.
   Leave the option unset for the legacy path. Supply `--capture-fps` only for a
   known recording rate. The declaration changes planned rest time, never a grade.
3. Use `look`, then [preflight the current shot](shot-preflight.md). Check the
   observation, interaction, verification and filming results separately. An
   unresolved target still needs a new observation. A ready shot grants no input
   permission.
4. Put the pointer on a safe part of the actual target. Mark protected
   regions and use `park --reveal` when a result would otherwise be covered.
   For a [scroll](filmed-scroll.md), verify movement of the intended container
   and reacquire the next label. Never carry an old row ID across a scroll.
5. Wait for the expected visible change with `--until` and `--condition`.
   A reading hold starts after the condition is observed. Focus a field
   before typing and check the complete text. A trimmed preview cannot prove
   exact whitespace. Stop on partial or unknown delivery, including a lost
   reply. Reconcile state before considering further input.
6. Keep the [motion records](pointer-records.md), action timeline and original
   silent recording together. Follow the [DemoGeek handoff](demogeek-handoff.md)
   for capture, export, verification and the meaning of the grades.

### Example · Select a filter and show the count

Use the [visible filter fixture](../evals/film_battery/README.md) with a fresh
session and an active take. Check the [shot](shot-preflight.md) first. Set
`OPEN_ID` to the current, unique Open button from `look`. If the operator has
explicitly chosen local checks for this harmless test, the following command
may send one click.

```sh
footwork --json do click "$OPEN_ID" --session "$SESSION" --no-judge \
  --until "4 open orders" --condition result --timeout 10 --hold-ms 600
```

The result line must be new. The reading hold follows the observation.
A timeout after dispatch leaves an unresolved outcome. Inspect the receipt
and current state before doing anything else. Verify the actual filtered
rows separately using the fixture's evidence endpoint.

Use `--ready visible|enabled|stable|focused` to wait on the intended control
**before** dispatch. Use `--until` with `--condition` after dispatch, or
with a read-only `look`. The two deadlines are separate. The available
conditions are `appeared`, `unique`, `visible`, `enabled`, `stable`, `focused`,
`changed` and `result`. Missing focus or enabled evidence can block a route.
A stable rectangle says nothing about whether data has finished loading.

## Introducing another app

Inspect the hierarchy from the current, bound session. The examples below use
the current installation and never dispatch an action.

```sh
footwork inspect-surface --session "$SESSION"
footwork recipe select --session "$SESSION" --role textbox --operation type
footwork --json preflight --session "$SESSION" --plan "$SHOT_JSON"
```

Use stable role, label and section information. A frame, a sheet, a virtualized
row or a cooperating Electron surface may require its own scope. If only pixels
are available, a local region proposal is advisory. It cannot become an executable
target by itself. A [recipe](recipes.md) may propose a guardable command, then
verify a newer observation. Record a separate result for each layout. Retain the
original driver receipt when the app knows more than the generic menu.

For mobile targets start from [the disposable boards](../evals/mobile_scratch/README.md).
A tap, exact fill, scroll and swipe each consume fresh device evidence. On long lists
choose a visible contact lane that avoids actionable children. The requested duration
describes how long the pan should take. Actual contact timing is unknown. [Mobile reference notes](mobile-reference-patterns.md)
identify the upstream versions checked and where Footwork is deliberately narrower.

## Read the results

An operation can have a valid dispatch, a confirmed app change, a usable
video and an inconclusive overall verdict at the same time. Look at each
source before deciding whether to use a clip.

* The [ten development workflows](../evals/film_battery/README.md) supply
  resettable application state and an independent oracle. The [isolated
  guest procedure](../scripts/linux/arm_vm/README.md) adds real commands,
  pointer traces and silent desktop recordings. The [desktop results](../results/film-desktop-battery-v1-20261215/report.md)
  keep rejected recordings and application checks separate. The fixtures
  substitute for native dialogs, real cross-process switching and actual
  recorder failures.
* The [short operator takes](../results/film-filter-frame-dwell-v1-20261215/report.md)
  exercise decoded cursor placement and dwell. The [longer journeys](../results/film-journey-frame-dwell-v1-20261215/report.md)
  add form work, application receipts and candidate review windows.
* The [held editor and map experiment](experiments/held-recipe-proof-v1.md#result)
  includes a deliberate direct CDP text refusal. In the [isolated X11 editor](../results/portable-linux-recipe-v1-20261215/report.md)
  the app and holder both proved the exact content even though the generic
  session reported a partial effect. A recipe preserves that distinction.
* The [viewer protocol](film-study.md) separates comprehension from preference.
  The development recordings are engineering evidence. A matched human reference,
  consent and blinded responses are still needed to measure perceived naturalness.
