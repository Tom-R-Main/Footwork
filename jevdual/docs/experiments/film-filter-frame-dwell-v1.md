# Can both filter selections be measured at a declared 30 fps?

Development registration, 2026-12-15. This follows the single-instant
Folio measurement in [the original filter run](film-filter-linux-efficient-v1.md).

## Question

Will an opt-in dwell floor of three nominal frame periods retain at least
two distinct display instants inside every moving approach's hold? A 60 ms
hold can include just one at 30 fps. Planning 100 ms leaves some room for
sampling phase. If the frame clock or scheduling is too irregular, even
the longer interval can be unmeasurable or the independent capture and
motion checks can fail. A declaration does not establish a frame rate.

## Design

Keep the prior offline, non-root ARM64 Xvfb operator guest, fixed binary
pair, theme, geometry, isolated account-free fixture and recording scope.
No host display, mounts, devices, credentials, external network, judge or
other window. Keep the existing individual CLI processes and efficient
profile, target widths, pointer approach, verified 400 px scroll,
freshly reacquired Closed selection, two reading holds and exact application
readback. Declare 30 fps only for the new modes. Check the saved rate and
both planned and actual dwell intervals against the producer's event
times. Verify that no declaration appears on the existing modes.
Do not change any verifier, motion threshold or default. Exercise positive
and negative synthetic controls before recording.

One first attempt on Harbor followed by one on Folio at a single clean
revision, with fresh apps, profiles, sessions, evidence and displays. Stop
on scope drift or uncertain delivery. Do not repeat a dispatch. Keep failed
attempts in the denominator. Independently reopen the originals with the
pinned DemoGeek verifier, compare the ledger to the receipts, reject three
controlled edits, decode the video and check the actual display time groups.
Do not count repeated presentation timestamps as independent samples.

## Decision

The primary count is how many of the four expected moving dwell windows
contain two or more distinct display instants and pass G5. Require four
of four, with verified application result, guard and worker release,
project reopen and capture, both moving arrivals and all applicable
motion and capture gates passing on each take. Any miss fails the decision.
This establishes feasibility on these fixtures. It cannot establish a
viewer preference, smoothness on other hosts or reliability over repeated
use.

## Result

At `0329ee35`, all four dwells had three distinct frame times and passed
G5. Both first attempts met the registered guardrails. See the
[reconciled report](../../results/film-filter-frame-dwell-v1-20261215/report.md).
