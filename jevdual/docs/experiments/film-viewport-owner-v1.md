# One AT-SPI owner check per unique connection and observation

Development comparison, 2026-12-15, following the
[viewport cost probe](film-viewport-cost-v1.md).

## Hypothesis

The isolated browser window exposes hundreds of descendants of the
same AT-SPI connection. A D-Bus unique name identifies one connection
during its lifetime. Within one walk on one bus, a process check for
that exact unique name can cover descendants using the same identifier.
Bracket the walk with fresh resolution of each such owner. Continue to
resolve every alias and every new name separately, reject invalid paths
and require a live response from every node. A lost connection, missing
node, wrong owner or invalid reply must still stop the observation.

If repeated bus-daemon round trips are the cost measured in the preceding
probe, this should save over a tenth of scene time. If other checks or
scheduling dominate, the change may have little effect.

## Design

Run twelve adjacent pairs on the unchanged isolated X11 caption fixture.
Alternate which variant goes first. Apply identical elapsed-clock
instrumentation to both. Use the original bus and a candidate subclass,
on a new connection per observation. Keep the original state, role,
child, frame, visibility, document, process, window and display checks.
Verify identical method counts except ownership queries and a final bus
identity read. The observation owns the temporary owner map. Never
share it across observations, buses, threads, native Writer, other
desktops or app sessions. Test malformed paths, foreign processes,
alias changes, mid-walk connection loss, incomplete trees, cancellation
and two consecutive observations before the comparison.

Use the same non-root detached ARM64 guest and real Chromium, fresh
profile, app, session, Xvfb desktop and runtime. No host mounts, network,
devices, credentials, recording or input. Require a complete, unchanged
page, pointer and action journal, all original holder, scene and cleanup
checks, and no repeated attempts. Store aggregate timings and counters
only. Keep the production route unchanged during the comparison.

## Decision

Primary metric is the median of the twelve paired candidate scene
time divided by control scene time ratios. Adopt for the isolated X11
browser scene only if at most 0.90, with at least 80% fewer ownership
queries in every pair, no missing non-owner probes, no change to
admission, all refusal controls passing and clean release. Otherwise
retain the original. A faster viewport read alone says nothing about
motion quality or a viewer's experience.

## Result

[All twelve pairs](../../results/film-viewport-owner-v1-20261215/report.md)
at `86fd2d85` met the rule. Median paired ratio 0.7612, owner calls
477 to seven and no loss of other probes. The app had an initial resize
before the pair series. Its state and events were identical at both
measurement boundaries. Adopt on the isolated X11 browser path.
