# What accounts for the remaining pauses between actions?

Development registration, 2026-12-15. This is a read-only reanalysis of
previously recorded development runs. The aggregate gap lengths and the
extra time around focus probes are already known from the
[reuse diagnostic](../../results/film-x11-command-reuse-v1-20261215/report.md)
and [focus trials](../../results/film-focus-transition-v1-20261215/report.md).
We have not inspected the division of those intervals among timed commands.

## Hypothesis

Fresh observations and preflight work together account for a majority
of the time between actions, even with imports reused. If true, prioritize
investigating observation overhead. If false, prioritize the largest
remaining measured category. An interval containing multiple operations
cannot establish which particular call is expensive.

## Design

Use all four previously accepted warm exports from these two packages
(two layouts per package, including the separately labelled Harbor focus
diagnostic). Failed takes have no complete stamps and stay excluded. Recheck
the published digests, 37-command script, action boundaries, eight original
project members, preflight order and focus outcomes first. Do not use raw
recording content, accounts, the operator's desktop or fresh input for
this question.

Partition each gap from action end to the next action start into disjoint
host-monotonic intervals. Use these categories.

- Previous and following action command work outside the action ledger.
- Return transport and host processing inside command-response brackets.
- Host time between one reply and the next request, including the fixture
  observer and custody checks.
- Request transport, worker preparation and admission before command start.
- Execution of each look and each preflight, reported separately.

Aggregate nanoseconds by category and by gap. Compare with the original
ledger measures. Report only durations, ordinals, counts and known public
source identifiers. Never infer application readiness from a gap.

## Decision

Primary metric is the fraction of the pooled gap time spent executing
look and preflight between worker start and end. Above 50%, next investigate
observation cost. Otherwise inspect the largest other category. Every
nanosecond must be attributed exactly once. Reject overlaps, disordered
or missing timings, inconsistent digests, unmatched action IDs, excluded
commands or changed evidence. One incomplete case invalidates the pooled
metric. This is a diagnostic and cannot authorize a timing change, removal
of safety checks or a claim about human perception.

## Result

The prediction failed. Look and preflight together took 32.07% of pooled
gap time across all four complete warm takes. The host intervals accounted
for 66.71%. Next measure the actual host operations. All original ledger
durations and projections were reproduced.
See the [gap accounting](../../results/film-gap-accounting-v1-20261215/report.md).
