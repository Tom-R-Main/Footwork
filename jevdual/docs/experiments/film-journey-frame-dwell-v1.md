# Efficient 30 fps X11 journeys with recorded observation intervals

Development registration, 2026-12-15. The
[filter study](film-filter-frame-dwell-v1.md) exercised two approaches per take.
The [full workflow](film-viewport-journey-v1.md) exercised seven with a
different profile. The longer workflow also contains two already-focused
stationary typing gestures.

## Hypothesis

A requested minimum of three nominal capture frames on efficient moving
approaches allows both layouts to retain Fitts timing and a measurable
rest before acting. The shorter base rhythm may instead leave insufficient
sampling, or the longer sequence may fail another existing check. A
completed observer interval longer than three seconds must fail the
recording even with a delayed watchdog.

## Design

Exercise the complete Harbor and Folio journeys in that order once per
layout on one committed revision. Use the efficient profile and 30 fps
declaration on moving approaches. Use the same 30 fps silent recorder,
original warm schedule and detached non-root ARM64 guest as the full
workflow. Isolate each arm with its own home, browser, display, app, job
and reservation. No host mounts, devices, network, credentials, external
judge, unrelated builds or tests during recording. No reruns. Retain a
failed attempt in the denominator. Keep media and raw logs private.

Test rejected profile, timing and observer evidence offline. Check the
37 command stamps, motion provenance, actual guest outcome and three
controlled file edits per complete project. Keep all 63 foreground checks
and the independent watchdog enabled. Report successful observation count,
maximum gap in completed observations and time under monitoring. Assess
original files using the same independent Adwaita 46 cursor library and
timebase. Preserve the seven moving arrivals and the two stationary
steps separately. Never treat the planning rate as video evidence.

## Decision

Primary metric is the number of first attempts with all seven moving
arrivals aligned within one frame, G5 and G7 passing, and no failed
poster or capture gate. Require two of two with G1 through G5 and G7
through G9 observed, single-display G6 inapplicable, no dropped frames,
nine confirmed actions including two field focus changes and one save,
all command, custody and monitoring checks, at most three seconds
between successful observer checks, project reopen and three refused
edits per layout. A stalled recording, missing qualification or
unassessed required gate counts against the prediction. Keep stationary
gestures unassessed, the full capture flag and local-only completion
verdict independent, and all thresholds unchanged. No profile will
become a new default from this run.

## Result

At `590d8b7a` the [registered test](../../results/film-journey-frame-dwell-v1-20261215/report.md)
passed 2/2. All 14 moving arrivals aligned at zero frames of lag and all
applicable gates passed. The longest completed observer gap was 536.19 ms.
The full recordings retained unassessed stationary approaches and the
independent local-only verdict.
