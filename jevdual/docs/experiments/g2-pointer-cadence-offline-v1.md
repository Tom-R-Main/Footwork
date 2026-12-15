# Registry checks and poster cadence, offline comparison

Registered 2026-12-15. The question is whether the ownership checks made for
every filmed pointer sample add enough delay to poster timestamps to explain
the G2 misses in `results/film-filter-local-v1-20261214`. A second question is
whether a read-only check transaction removes that delay without weakening a
fence. This is an engineering comparison. It runs no desktop, recorder, app,
device or network.

## Hypothesis and alternatives

Each sample in `play_move` runs at least three registry transactions:
`_check_pointer` before the post, `QuartzPoster.move`'s checkpoint, and one or
more in `_acknowledge`. Each opens a fresh SQLite connection and starts
`BEGIN IMMEDIATE`, which takes the write lock even for a read. The first two
lie between a sample's due time and its poster timestamp. When another process
writes to the registry, for example a queued conflicting claim polling every
25 ms, a check waits in SQLite's busy handler. That handler sleeps for 1 ms,
then 2 ms, then 5 ms. The hypothesis is that this adds millisecond-scale tails
to poster gaps. A deferred (read) transaction should not wait for another
process's reserved lock, so it should remove most of that tail.

Alternatives: WindowServer acknowledgement lag, scheduler preemption,
garbage collection or recorder load produce the live gaps, and registry cost
is negligible. None of these can be measured offline except as simulated
acknowledgement lag.

## Design

`python -m evals.g2_cadence` drives the real `drag.play_move` with the real
`MonotonicClock`, a pinned `cua_driver` planner, a real disposable registry
in a temporary directory, and a simulated poster without a desktop. Like
`QuartzPoster`, its `move` calls `checkpoint()` and then records the poster
timestamp through `GestureTrace.post`. Its `location` returns the last posted
point after a configured acknowledgement lag.

Factors: ownership `none`, `claim` (a direct desktop claim) or `grant` (a
stage process in its own session holding inherited custody from a parent
claim); contention `idle` or `waiter` (another process holding a queued
conflicting claim, polling as `Claim.__aenter__` does, plus
`Coordinator.status()` at 10 Hz); acknowledgement lag 0 or 2 ms; timing
`DELIBERATE` (legacy, no target) or `STEADY` (natural, with a target
rectangle). Fixed start and end points on a 1920x1080 layout, seeds 1 to 15
per cell. Run the baseline at the commit that holds this file and the
diagnostic. Run the candidate at the commit that changes the check
transaction. The process runs under `nice`.

## Primary metric and decision rule

Primary metric: the pooled nearest-rank p99 of post lateness, the poster
timestamp minus the sample's due time, in contended `claim` and `grant`
cells, candidate minus baseline. Secondary: G2 pass fraction from the
unchanged `motion_telemetry`, maximum excess gap over planned gap, and check
transaction counts.

Adopt the candidate only if (1) it lowers the contended p99 post lateness by
at least half of the baseline's contended-minus-idle increase, (2) idle cells
are no worse by more than 0.2 ms, and (3) every safety test passes: revocation
from another process is refused at the next check, a grant that expires, is
ended or whose parent dies is refused, a replaced registry file refuses, and
cleanup and orphaning are unchanged. Otherwise keep the diagnostic and
results and change no production code.

## Guardrails

No threshold, timestamp basis, gate, timing limit, cancellation check, rights
check or single-attempt rule changes. The G2 computation is the unchanged
`pointer_trace.motion_telemetry`. No live desktop, app, device, network,
recorder, judge or agent. Offline results describe this host's registry and
scheduler only. They cannot establish the live cause of a miss or a physical
press time.

## Amendment 2026-12-15: interleaved arms

The baseline (b52a98ee) and candidate (a3beb8a8) runs were sequential. The
control cells without ownership checks run no changed code. Their median post
lateness still rose from 0.30 to 1.23 ms between the runs, so host load
drifted and the two runs cannot be compared (notebook GPCU1). The decision now
rests on one further run with interleaved arms. The two sequential runs stay
as recorded.

Design: run only the `claim` and `grant` cells (16 cells). For each cell,
split seeds 1 to 15 into blocks 1 to 8 and 9 to 15. Run the stage in ABBA
order: baseline on block one, candidate on block one, candidate on block
two, baseline on block two. Each arm's stage imports `git archive <rev>
python` from a temporary directory and records its own import path and whether
`Coordinator.read` exists. The orchestrator, parent claim, grant and waiter
use the working tree, whose write paths the candidate does not change.

The primary metric and decision rule are unchanged, now computed within this
one run. The baseline's contended-minus-idle rise comes from its own arm in
the same run.

## Result

Interleaved run `results/g2-cadence-offline-interleaved-20261215` (da55177b,
480 gestures, every stage import verified): pooled claim and grant p99 post
lateness was 5.18 ms idle and 8.83 ms contended in the baseline (rise
3.65 ms). The candidate had 5.93 and 12.18 ms. The contended gain was
-3.35 ms against a required +1.83 ms. The idle delta was +0.76 ms against an
allowed 0.2 ms. The candidate is not adopted. Secondary: contended G2 passed
97/120 (candidate) and 84/120 (baseline), and the median per-gesture check
p99 was 1.41 and 1.74 ms. Load average rose from 8.9 to 14.1 on 12 cores,
and single checks reached 82 ms in both arms' tails. The two sequential runs
(`results/g2-cadence-offline-baseline-20261215`,
`results/g2-cadence-offline-candidate-20261215`) are confounded by drift in
their control cells and are not used for the decision.
