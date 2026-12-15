# Linux browser holder input on two disposable local fixtures

Registered 2026-12-14. Development runs only. The question is whether
Footwork's coordinated CLI and persistent holder can deliver measured
wheel input and exact paced text on an accessible Linux desktop.

## Hypothesis and alternatives

Stable X11 geometry, a verified owned Chromium process and an active
reservation should support both inputs. A missing holder, competing
client, scene drift, changed scroller or unreliable field identity could
independently prevent either workflow.

## Design

Run one fresh profile per scenario per named archive and dependency
configuration. Use the [isolated Chromium setup](portable-linux-browser-v1.md)
with a new Xvfb, Openbox, private screen-reader service, fresh session
bus and loopback-only film_battery page. Open a coordinated browser
session with the real CLI, exclusive desktop, filmed precise profile,
timeline and default browser holder. Retain all ownership and delivery
guards. All local actions and closure use explicit `--no-judge`.

1. On `panel_filter` require Closed initially absent. Scroll the
   currently visible Filters anchor down by 400 CSS pixels once.
   Require a complete measured wheel timeline with exact signed deltas
   and acknowledgements. After settling require the matching panel offset
   in two fresh samples, the same page location, sticky header and pointer
   on the same anchor. Require Closed fully visible, then select it once
   on a fresh observation. Require the fixture's independent verification,
   exactly one filter effect, and the correct eight rows.
2. On `multi_field` require Name and City initially blank. Click Name,
   type the fixture value Atlas once, then stop. Require every planned
   burst acknowledged and verified, the holder's exact final field and
   caret, independent exact Name readback, strictly increasing prefixes,
   an unchanged City and zero saves. This is a field check only. The
   complete form's save oracle must stay false.

## Primary metric and decision rule

Report complete qualifying holder workflows out of two on the same
named source build. Report earlier attempts and unassessed stages
separately. Require the intended owner, active session holder, matching
web area at unit scale, expected CLI exits, exact independent readback
and successful cleanup. One refusal or missing stage disqualifies the
corresponding workflow. A driver acknowledgement alone is insufficient.

## Guardrails

Keep the same offline, ordinary-user, no-privilege, no-mount, no-device
limits. No paid service, model, heldout, account, external judge or
network service outside the container. Do not repeat uncertain actions,
override gates, invoke a save, write clipboard data or inject page state.
Keep raw sessions, logs, screenshots and traces private to the ephemeral
home. Export bounded evidence only, including counts and hashes for text.
Do not claim a physical wheel, a video or human-rated appearance.

## Amendment on 2026-12-14 before either run

Static inspection found the fixture's Filters button has sticky
positioning. The production recipient check refuses a sticky descendant
before reaching its scrollable ancestor. Preserve the registered attempt
and denominator. Add a distinct, descriptive `panel_row` arm in a new
fresh profile, using the same `panel_filter` fixture and 400 CSS pixel
request anchored on the visible All orders row. This row moves with the
content. Require the original stationary screen point to remain inside
the same measured scroll container, each wheel event at that point, and
the sticky Filters header itself to stay fixed. Apply the same independent
offset, full Closed target, single selection and postcondition checks.
Fulfilling this control cannot qualify a failed sticky arm. Do not retry
any action in a profile or change the production route.
