# Command reuse in the recorded X11 workflow

Registered on 2026-12-15 before the first paired command run. The earlier
missing-session checks measured CLI startup only. The original, non-reuse
recordings on `20546f2e` are context and are excluded from this comparison.

## Hypothesis

Reusing an isolated CLI child reduces elapsed time between actions without
changing the route, claims, observations, result checks or explicit holds. If
holder and scene checks dominate, the speed difference may be negligible.
Retained state or a failed binding may also block a warm take.

## Design

Use the same isolated Linux guest and recorder as the corrected
[recording experiment](film-journey-linux-capture-v1.md). Keep the task
budget at 512, CPU ceiling at four and memory ceiling at 4 GiB. Use a
single recorded source revision for each pair. Run cold Harbor, warm
Harbor, warm Folio, cold Folio in that order. Each is a new disposable
display, application, browser, private home, command environment and take.
Use the same natural profile, fixture checks and nine-action sequence.
Keep media in a private directory, exclude user accounts, credentials,
external judging and all other displays. No unrelated benchmarks or builds
during recordings. Verify each original operation and the imported members
using the same pinned media tools after recording. Use ordinary cold
commands for independent setup and closure in both arms.

Sum the eight nonoverlapping intervals from an action's end through the
next action's start, calculated from the ordered, closed take ledger.
Report other durations separately, using the same definitions as the
[Mac analysis](film-journey-local-v1.md). Gaps can include observations
and readiness checks. No cut or time edit is implied.

## Decision

The sole primary metric is the median paired ratio of warm to cold total
inter-action time across both layouts. Treat reuse as worth retaining in
this route if both pairs finish, the ratio is below 0.90, neither layout
slows down, both arms produce exactly one confirmed save, and no guardrail
fails. The fixed comparison is a development check on one guest and
provides no basis for changing defaults or claiming viewer preference.

Require all nine dispatches, seven moving arrivals, two stationary typing
operations, unchanged planned reading holds, no additional field mutation,
no new ambiguous outcome, no lost child or holder, no skipped preflight,
no task denial, intact bytes and an independent project reopen. Keep every
attempt in the report. Halt an interrupted attempt and diagnose it. A new
preregistered recovery remains distinct from the original pair. Do not
replay uncertain commands. Report pointer and video quality separately
even if the duration decision passes.

## Amendment 2026-12-15 after the first pair

At `518943fd` cold Harbor completed and warm Harbor stopped on
`other_client` after the first action and the next preflight. The one
dispatch remains the only dispatch. The arm released its claims and reaped
the private worker. The current code cannot distinguish no client snapshot,
a transient catalog request or an unrelated client in this report.

The primary comparison no longer qualifies. Retain the stopped pair. Before
the next attempt separate a failed client scan from an extra client and
simulate a target-catalog read overlapping the guard. In the private guest
only, serialize the short, read-only target list request with its process
scan. Never allow an extra client by process name, PID, lifetime, expected
command or warm status. A missing identity, lock contention past the bound
or scan failure remains a refusal. Keep all recorder checks.

On one frozen correction run a new diagnostic series in the same four-arm
order. The two Folio attempts are still first attempts. Do not pool the
new Harbor attempts with the stopped pair. Report all failures and compare
only intact pairs from one revision.

## Result

The primary comparison failed after an interrupted Harbor pair on
`518943fd`. Both diagnostic pairs at `5adf51c8` completed with a median
warm to cold gap ratio of 0.7104. All five completed takes reopened with
unchanged project members and seven moving arrivals apiece. No complete
take earned full capture verification. Keep command reuse opt-in.
See the [attempts and measurements](../../results/film-x11-command-reuse-v1-20261215/report.md).
