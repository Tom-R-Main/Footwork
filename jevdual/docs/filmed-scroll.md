# Filmed scrolling in owned Chrome

A recorded walkthrough can scroll a page or a panel under a visible control. Footwork
moves the pointer to the control without clicking it, then sends a short series of
wheel deltas while measuring the same scroll container. Each delta waits for the
previous movement to land.

## Using it

Use a fresh owned Chrome session with the browser holder enabled, a reserved
desktop, 100% page zoom and a performance profile. The `legacy` default still
refuses filmed scrolling. The other profiles are `natural`, `presenter`, `precise`,
`reduced-motion` and `efficient`. They adjust wheel spacing and how the distance is
divided. A reduced-motion take uses even increments.

For example, in a shell with `DEMO_URL` set to your demo page and `FOOTWORK_SESSION`
set to a fresh session directory, start a take and inspect the current controls.

```sh
footwork start "Show the activity panel" --browser --url "$DEMO_URL" \
  --mode exclusive_desktop --pointer-motion filmed --performance-profile presenter
footwork look
```

If the panel contains a visible control with ID 17, this moves the nearest
scrollable ancestor down up to 180 CSS pixels.

```sh
footwork --json do scroll 17 down 180
```

Use a fresh ID or unique label from the current observation. For example,
`footwork do scroll down "Show details"` uses a 600 px default. Requests above
1,200 px are refused. Without a target, `footwork do scroll down`
uses the existing session rules for selecting a unique scrollable container.
When the session requests the viewport, the page must be the scroll recipient at
the viewport centre. A panel there causes a refusal. To scroll that panel, choose
a visible anchor inside it. At a boundary Footwork stops without continuing into
a parent panel or the page.

## What the checks establish

The read-only `preflight_scroll` helper checks the current snapshot, pin, desktop
policy, holder and scene. It probes the page in an isolated world with no pointer
motion or wheel input. A ready result expires with the observation. An action
repeats those checks, moves the pointer, and asks the driver to locate the same
target at the actual landing point. The holder verifies Chrome's process and tab,
the document generation, the original hit node and the scroller's identity,
geometry and offsets again before starting the wheel burst.

Each send checks for competing browser clients, verifies the native scene and
pointer, remeasures the scroll recipient, and checks the command's ownership.
Editable fields, frames, canvas, hidden pointers and ambiguous nested recipients
can cause a refusal. Moving rows may pass under the stationary pointer as long as
the original anchor remains connected and the same container receives the wheel.
A replaced panel, a changed layout or an unobserved delta stops further input.
These reads bracket separate browser commands. A page can intercept a wheel or
change between checks.

## Evidence for a take

`wheel_timeline` uses the pointer trace clock and records signed CSS pixel deltas.
Each event has a send time `t_ns` and the offset `before_px`. Acknowledgement adds
`ack_ns`. Exact readback adds `after_px` and `measured_ns`. The timeline omits
page text, URLs and field values.

- `complete` means the requested movement was observed. `boundary` means only the
  available travel was requested and observed.
- `refused` means no wheel input was sent. An approach may already have moved the
  pointer.
- `partial` means an acknowledged send was interrupted or its movement was
  uncertain. `unknown` means the send or reply could not be established. A lost
  holder reply leaves `events` null. Inspect the current scene before continuing.
  Footwork never retries an uncertain wheel automatically.

The timeline always sets `capture_verified` to false. To judge the captured
motion, review the recording against the timestamps.

## Local verification

Run the following from `jevdual/` with a local Chrome installation.

```sh
JEVDUAL_BROWSER_TESTS=1 uv run --no-sync pytest -q tests/test_filmed_scroll.py
```

The browser tests use a disposable headless profile and an in-memory page. They
exercise real wheel input, scroll offsets and the local holder socket. The test
supplies desktop geometry, focus, pointer readings, target location and client
inventory. It cannot establish how a live desktop recording looks.
