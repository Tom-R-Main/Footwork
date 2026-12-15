# Does the guest's own X11 theme locate recorded arrivals?

Registered 2026-12-15 after the two Linux operations were verified without
a Linux cursor reader. A missing reader returned zero decoded samples. No
decoded frame has been used to choose a shape, distance or time threshold.

## Hypothesis

At an exact 1.2 canvas fit the guest's installed Adwaita theme gives the
existing decoder enough information to locate the recorded cursor hotspot
at each moving arrival. Missing or different sprites, compression artifacts,
occlusion, ambiguous matches or lag may leave arrivals unsupported.

## Design

Freeze the original Harbor recovery and Folio first take from Footwork
`20546f2e`. Keep all eight members unchanged. Check the original media
and bound clocks again in DemoGeek's offline operator verifier, using its
pinned decoder. Compare the already-observed uncalibrated path with a
separate opt-in calibration from the three original Xcursor files for
Adwaita 46.0-1 in the guest. Use the standard 24-pixel nominal size.
Only accept the following digests, in order.

| Name | SHA-256 |
|---|---|
| default | `44c0157202e9dfea5bdcaaac6bc17b1fd049b36359a35b59458b81f2eeffc363` |
| pointer | `d70eb9a65f8ef8d20f7ddbe18907a702ddc35868622f44d7578d44af131e264e` |
| text | `e5f21d66d1f264917b3823f98672eba4216cf3648303d05cbf50790b9642ec83` |

Do not obtain templates from the takes, publish theme assets, move a real
pointer, read a host display or run the guest binaries on the Mac. Refuse
nonmatching bytes. Permit the additional templates only on a matching Linux
clock and geometry. Check synthetic fractional placements and blank and
duplicate controls before consuming recorded frames. The recorded position
may center a search window and never counts as a decoded sample. Use the
existing score, uniqueness, geometry, clock, lag and drift rules.

## Decision

The primary metric is the number of moving arrival events with an independently
decoded unique hotspot at the required position and within one frame. Count
all seven such events per take. Do not replace missing values, include the
stationary typing operations in the denominator or drop a difficult leg.
Require 14 of 14, valid calibration within 0.20 px at this fit, no blank or
duplicate control accepted, and no change to the other verdicts to claim the
reader works across these two takes. Otherwise retain the shortfall as a dev
result. This cannot establish that scrolling, cadence, comprehension or
visual preference passes. A registered project independent of this optional
calibration must remain readable.

## Result

**14 of 14 moving arrivals aligned.** The controlled detector checks passed,
including blank, duplicate and mixed cursors. The original decoder without
these templates returned no decoded samples. With the registered source
bytes the reader located 207 samples on Harbor and 219 on Folio. Each
reported zero frames of lag. The proof and posting verdicts stayed the same.
Supplying this calibration to the Mac recording was refused. Original and
calibrated results are in the [redacted summary](../../results/film-journey-linux-capture-v1-20261215/summary.json).
The [report](../../results/film-journey-linux-capture-v1-20261215/report.md)
details why neither recording earns a cinema pass.
