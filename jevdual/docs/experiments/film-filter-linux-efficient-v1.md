# Can a short recorded X11 filter operation meet all movement gates?

Development registration, 2026-12-15.

## Hypothesis

Two real movements in the existing standalone panel fixture can be timed
and measured without a stationary approach. The named efficient profile
uses the planner's target-width law. It can therefore exercise the existing
G7 timing criterion, which is unregistered for the natural profile.

If true, the app observer and the video will establish both the scroll
and the subsequent selection on two fresh layouts. All applicable motion
and capture gates will be assessed and pass. If false, a missing dwell
sample, target or timing discrepancy, incomplete recorder evidence, or
incorrect readback will leave at least one take unverified.

## Design

Use the existing detached Linux ARM64 guest with its verified operator
recorder, a new non-root Xvfb desktop, user home, profile, application,
reservation, browser, evidence directory and session per arm. No host
mounts, devices, display, credentials, external network, external judge or
privileges. Scope each silent recording to the one scratch window. Only
the two local fixture layouts are allowed. Keep the same geometry, display
scale, recorder, cursor theme, calibrated Adwaita shapes, release checks
and existing pinned verifier as the [full journeys](film-journey-linux-capture-v1.md).
Do not alter any planning setting or quality threshold.

Use the standalone `panel_filter` operation, first Harbor then Folio once
each at one committed revision. Use individual CLI processes throughout.
Preflight the nonsticky All orders anchor. Scroll down by 400 CSS px,
check the actual displacement in the panel and the outer page, reacquire
Closed in a fresh snapshot, preflight, select and verify the result using
the app observer, retained event stream, wait and fresh readback. Keep both
existing reading holds. The only profile is `efficient`. Probe the new
route and refusals with synthetic peers before launching either live arm.

Reopen the original recording and four projected files in DemoGeek, check
the digests and controlled edits, measure cursor timing from decoded
frames and reconcile both application receipts and motion settings with the
take ledger. No build, unrelated experiment or benchmark during a take.

## Decision

The primary metric is first-attempt takes with verified **capture** out of
two planned. Require 2/2, both application effects confirmed per arm, one
selection, correct row set, two complete moving approaches, no duplicate
or wrong-target input, no lost frames, all eight members reopened unchanged,
all three controlled edits refused and clean release. G1–G4 on the posting
side and G1, G5, G7, G8 and G9 on the capture side must pass. A display
seam is absent so G6 is inapplicable. The operator's unjudged completion
must stay unverifiable independently of the video. Keep all failed attempts.
Stop on lost ownership, unexpected input, changed scope or ambiguous
delivery. Do not replay any input.

This is a test of one supported configuration. It provides no comparison
of viewer preferences, profiles or production reliability. It cannot qualify
typing, the longer form workflow or another host.

## Pre-run clarification, 2026-12-15

Review of the wheel implementation found that even when the anchor was
located and entirely inside the recipient, the approach used the same
one-point square as an untargeted viewport scroll. Before the registered
arms, pass the measured anchor bounds on target-aware profiles. Keep the
same geometric center, exact recheck, wheel and recipient. Require the
resulting plan to carry the measured bounds. Keep viewport and legacy
behavior and all existing timing coefficients unchanged. No live filter
arms have run under this registration.

## Result

At `af0ebccf`, 2/2 first attempts had verified capture and 1/2 met all
the guardrails. The decision failed because the second Folio dwell had
only one display instant and G5 was unassessed. Both layouts used measured
42-point widths and passed G7. No threshold or profile was changed.
See the [report](../../results/film-filter-linux-efficient-v1-20261215/report.md).
