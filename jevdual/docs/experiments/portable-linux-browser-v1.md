# Footwork on X11 with a headful Chromium window

Registered 2026-12-14 before browser installation and the first attempt.
Development evidence only. No private browser, external page, model or judge.

## Hypothesis and alternatives

A fresh, accessible Chromium window can provide a stable, owned AT-SPI
web area consistent with the X11 and CDP viewport. An admitted filmed
approach can place the real pointer on the visible Open control before
one action changes the correct filter. Missing native motion support,
accessibility, coordinate mapping or scene identity may prevent this.

## Design

Use one freshly launched ordinary-user Chromium profile in a disposable
Xvfb and Openbox session on Linux arm64, forced accessibility, one display
at unit scale and a private session bus. Use only the loopback
`evals.film_battery` visible_filter page inside an unmounted, detached
container. Bound the container to two CPUs, 2 GiB memory and 3 GB added
disk. Install packages before desktop execution. No network or published
ports during the run, apart from container-internal loopback. Record the
binary version, named source archive and bounded stage evidence.

Run one attempt per source and dependency configuration. Compare owned
X11 client and frame bounds with independent window information. Require
a stable web area with the actual viewport dimensions, unit scale, the
correct active owner, an unchanged scene, a distinct wrong-PID refusal
and a fresh, fully visible Open target. Use the production filmed browser
path and its unchanged guards once. Check a complete pointer trace with
an admitted destination, at least two posted samples, actual pointer
readback within one X11 pixel per axis of the final sample, and an
independent fixture report with verified exactly-once ordered effect.
Move the window after the outcome and require rejection of the retained
scene. Do not repeat a click or synthesize a result.

## Primary metric and decision rule

A complete qualifying visible_filter workflow out of one. Every stage
must pass on the same named archive and attempt. Keep all attempts,
including partial evidence and failed controls, distinct by configuration.
A missing prerequisite leaves dependent operations unassessed. A refusal
is unqualified. A geometry-only or split-planner diagnostic cannot
qualify the integrated workflow.

## Guardrails

Use no user data, mounts, credentials, privileged access, host display,
live device, paid model, heldout or external service. A disposable browser
may run without the Chromium sandbox only inside this ordinary-user,
isolated, offline container. Do not change production policies or inject
admissions. No private page, endpoint, URL token, trace, title, path or
profile escapes the container. A wrong recipient, repeated input, false
pass or exported private data blocks qualification. No conclusion follows
about visual playback quality, human behavior, other apps or Wayland.

## Amendment on 2026-12-14 before the first browser run

Inspection of `CdpBrowserOperations` shows no filmed `locate` method.
Preserve the integrated refusal if observed. Add two secondary controls
on **separate fresh profiles**, each limited to the same single fixture.

- In an ordinary, unfilmed CDP control, require all of the same geometry,
  visibility and scene guards, then check one ordinary Footwork click
  against the independent fixture oracle. A successful control isolates
  the missing filmed capability.
- In a movement-only control, require the same fresh ownership, viewport,
  visible target, full bounds and independent DOM center hit before
  calling production `Filmed.approach`. Require a complete trace, a real
  X11 endpoint inside the same target, fresh hit and scene agreement,
  an unchanged fixture and zero clicks. A missing pinned native planner
  leaves this control unassessed. No alternate planner or action may be
  substituted in this control.

These are descriptive controls. Neither contributes to the primary
workflow metric. Repeat the integrated arm on a distinct named build if
a full pinned browser driver becomes available. Keep the configuration,
revision and result of each arm separate.

## Result

On the [recorded Linux ARM64 environment](../../results/portable-linux-browser-v1-20261214/container.json)
at `cb6c516e`, the [pinned CUA filmed arm](../../results/portable-linux-browser-v1-20261214/cua-filmed-cb6c516e.json)
qualified **one of one**. Production X11 geometry matched the active
1200 × 900 client. AT-SPI located a distinct 1192 × 696 web area at
(14, 210) matching the unit-scale viewport. An independently measured
Open target received one admitted approach using the precise profile.
The record contains 70 XTest move calls over 767,814,292 ns. X11
reported (425, 404) against the final requested (424.9453125, 404.015625).
The page captured 48 trusted pointer movements. A CUA DOM click was
confirmed and the independent fixture verified one ordered filter effect,
with the exact four expected rows. The original scene was rejected after
the window moved. The click was a DOM action. The recording covers the
approach, not a physical button press or a video.

The [direct CDP filmed arm](../../results/portable-linux-browser-v1-20261214/cdp-filmed-cb6c516e.json)
at that same revision qualified **zero of one**. It had no filmed locate
method and refused with `target_unlocated`. There were no gestures, events
or state changes. The [ordinary CDP control](../../results/portable-linux-browser-v1-20261214/cdp-control-cb6c516e.json)
reported an unverifiable dispatch. The fixture independently verified the
single correct effect. The [movement-only control](../../results/portable-linux-browser-v1-20261214/motion-cb6c516e.json)
verified pointer placement and zero application events. Controls do not
count as integrated workflows.

The [earlier attempts](../../results/portable-linux-browser-v1-20261214/)
include an unowned accessibility registry on bare Openbox. This desktop
needed a private accessibility bus, explicit screen-reader and toolkit
status, registry activation and forced renderer accessibility. The first
[pinned CUA profile](../../results/portable-linux-browser-v1-20261214/cua-filmed-b2ddd293.json)
stopped on a changed pre-action screen. The cause did not reproduce on
the subsequent instrumented build. These single attempts on successive
revisions cannot estimate a success rate, film quality or performance on
other applications and compositors.

### Direct CDP recheck at a133aaad

After the direct locate and exact-point implementation in `5e16569a`
was integrated, the [same direct filmed arm](../../results/portable-linux-browser-v1-20261214/cdp-filmed-a133aaad.json)
qualified **one of one** on `a133aaad`. The existing script and fixture
were unchanged. The trace contained 70 XTest move posts, and the page
recorded 48 trusted pointer movements. X11 measured (425, 404). The
bridge dispatched and reported an **unverifiable** effect. The fixture
independently verified exactly one ordered filter change with the correct
four rows. The original scene was rejected after the window moved.
This is evidence for `CdpBrowserOperations` through `BrowserBridge`.
It does not establish a new CLI mode, a physical click or visual quality.
