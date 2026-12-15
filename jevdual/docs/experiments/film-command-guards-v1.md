# Can a single fresh check at each command shorten pauses?

Development registration on 2026-12-15. The
[foreground check measurement](film-guard-timing-v1.md) attributed most
host time between commands to these calls.

## Hypothesis

The command wrapper checks the recorder before every in-take look,
preflight and do. The shared journey also checks it immediately before
preparation and immediately before calling do. Each preparation begins
with a look. Removing only those duplicate foreground recorder calls
should materially shorten the eight pauses. If the background observer
or other work takes up the time, a reduction in calls may not shorten
the gaps.

## Design

Compare two explicit warm guest modes on one committed revision.
The original checks stay unchanged in control. In the candidate, retain
the browser custody check before preparation and dispatch. Require the
real guarded wrapper for the command. Keep checks after dispatch and
after observation. The observer and deadline threads, recorder status,
catalog and client checks, binding, target evidence, setup and teardown,
application verification, fixed script, motion and holds remain identical.
No cached approvals and no changes to defaults or thresholds.

Use the same isolated non-root ARM64 X11 guest, 30 fps operator pair,
two local fixtures, natural motion and warm worker as in the preceding
experiment. No external connection, credentials, judge, host mounts,
desktop or device. New scratch home, session, display, reservation,
Chrome, app, recorder operation and evidence directory per attempt.
One attempt per cell, in this order, without concurrent builds or runs.

1. Harbor control
2. Harbor candidate
3. Folio candidate
4. Folio control

Instrument both modes, verify the exact command stamps and attribute
only complete foreground calls. Expect 63 control and 45 candidate calls
in the 29 between-command intervals inside the eight gaps. The candidate
has one check for every command and two after each completed action.
Preserve the additional result look for filter and save. Reject a missing
or substituted schedule. Reopen and decode the original captures and
independently validate the frame review windows. A safety failure stops
the arm without repeating any dispatch. Retain failures in the denominator.
Before recording, test refusal before commands, after actions, other
controllers, unavailable scans, absent recorder, malformed evidence,
abnormal shutdown and the unchanged observer deadline.

## Decision

Primary ratio is pooled candidate inter-action time divided by pooled
control inter-action time. Require at most 0.90 and an improvement in
both layouts, with all four attempts passing the checks below. If any
attempt fails, retain the control as default and report the failure.
If both pass the timing rule, keep the variant available explicitly.
Do not promote it to the general desktop without separate qualification.

Each attempt must confirm nine application effects including two focused
fields, save exactly once and show two stationary approaches, seven
decoded moving arrivals within the existing lag budget, intact export and
unchanged project, three rejected edits and full release. Report other
motion checks independently. Keep the unjudged verdict. This small paired
test estimates performance on the fixture and says nothing about viewers.

## Result

The [first four attempts](../../results/film-command-guards-v1-20261215/report.md)
at `e6f3fa74` failed the decision. Neither Harbor recording qualified,
and the Folio candidate was slower despite fewer foreground checks.
The pooled ratio cannot be computed. The existing schedule stays the default.
