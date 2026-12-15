# One owner proof per X11 browser observation

The [registered comparison](../../docs/experiments/film-viewport-owner-v1.md)
met its decision rule at `86fd2d85`. See the [twelve pairs](summary.json).
On the non-root, disconnected ARM64 guest with its own Xvfb and Chromium,
all twelve candidate observations took less time. The paired median
candidate to control ratio was 0.7612 (range 0.6322–0.8556), below 0.90.
Separate scene-time medians were 162.96 ms for the control and 122.21 ms
for the candidate.

Each control made 477 owner calls. Every candidate made seven, including
a final recheck, and read the bus identity once more. Both variants made
237 state, 237 role, 238 property, 78 child list, two bounds and one
document probe per scene. All 24 observations succeeded. The synthetic
controls include a changed process, a changed bus, a disconnected owner,
incomplete trees, cancellation and aliases. See
[test_linux_viewport_owners.py](../../tests/test_linux_viewport_owners.py).

Chromium resized once **before** the pre-measurement sample, so the
receipt's unchanged-since-load flag is false. The caption check compares
the actual pre-measurement sample with a newer sample after the probe.
It requires identical state and event arrays, and passed with the same
single startup event. The pointer and journal were unchanged. No actions
were posted and release and cleanup succeeded.

Adopt this for isolated X11 browser scenes only. Costs vary with tree
size and host load. These are repeated observations of one page, with
no input or capture. A complete recorded journey needs its own check.
