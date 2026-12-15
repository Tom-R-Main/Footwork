# How much of a fresh viewport check is spent on accessibility?

Development diagnostic, 2026-12-15.

## Hypothesis

The unmodified X11 browser scene check in the
[guard measurement](film-guard-timing-v1.md) repeatedly verifies top-level
geometry and finds one visible web area through AT-SPI. The latter requires
several synchronous calls per accessible node. If the web-area walk
accounts for most elapsed time, consider reducing redundant bus ownership
round trips within one observation. Otherwise investigate X11 process
startup or other work outside the walk.

## Design

Use the existing detached, non-root Linux ARM64 Xvfb guest with the original
real Chromium and AT-SPI stack. No host mounts, devices, privileges, display,
credentials, external network or judge. Extend only the read-only caption
preflight against the fresh local Harbor fixture. Do not record, focus a
control or post any input. Retain the original page and all checks, including
the absence of action records and unchanged independent pointer.

In a single run alternate plain and measured calls to the same production
scene check for eight adjacent pairs. Reverse the order every pair. Use a
fresh accessibility bus for every call. Start measuring at entry and mark the
bus factory, its return after traversal and the end of the scene inspection.
For the measured calls count and time synchronous methods, by fixed categories.
Record only durations, counts, revision and fixture outcomes. Ensure equal
scene outcomes, a supported X11 layout, positive node count and nonoverlapping
call totals. A failed observation blocks the run. Never retry an input.

## Decision

Primary fraction is total elapsed time in measured accessibility observations
divided by measured scene time. Require over half to prioritize that component.
If name and process checks alone account for at least 15% of measured scene
time, evaluate per-observation proof of a unique bus owner first. Otherwise
inspect the largest other component. If the ratio of measured to plain median
times lies outside 0.85 to 1.15, report instrumentation uncertainty and avoid
adopting a change from this diagnostic. No performance threshold or default
can change on these timings alone.

## Result

At `479801db`, the measured accessibility walk took 89.49% of scene
time. Ownership accounted for 23.34%. The median instrumented to plain
ratio was 1.030. See the [breakdown](../../results/film-viewport-cost-v1-20261215/report.md).
