# Command reuse shortened the gaps in two Linux rehearsals

**The original comparison failed.** At `518943fd` the ordinary Harbor
recording finished. The warm run stopped with `other_client` after one
action and a second preflight. The worker exited, the ledger closed and the
claim was released. No interrupted input was replayed. With no complete
pair, the primary metric is unavailable.

A separate [registered diagnostic](../../docs/experiments/film-x11-command-reuse-v1.md)
at `5adf51c8` completed all four recordings. The median ratio of warm to
cold time between actions was **0.7104**. Command reuse stays opt-in.
The [summary](summary.json) retains the failed attempt, five complete timing
breakdowns, project member digests and verification results.

| Order | Layout and commands | Between actions | Ledger | Reading holds | Pointer movement | Frames |
|---:|---|---:|---:|---:|---:|---:|
| 1 | Harbor, separate processes | 31.79 s | 62.31 s | 5.31 s | 4.54 s | 1,912 |
| 2 | Harbor, reused process | 22.51 s | 50.82 s | 5.31 s | 4.54 s | 1,570 |
| 3 | Folio, reused process | 22.51 s | 51.39 s | 5.31 s | 5.01 s | 1,586 |
| 4 | Folio, separate processes | 31.59 s | 62.35 s | 5.31 s | 5.01 s | 1,916 |

## What changed

A read of the browser's target list was able to overlap the recorder's
client scan in a controlled reproduction. The first failure did not record
enough detail to prove its cause. In the new diagnostic guest, the read
and the scan take turns under a bounded lock. A second client, an ambiguous
scan or a lock timeout still stops the run. Both modes use the same guards.

Each pair used a single non-root ARM64 guest with four CPUs, 4 GiB memory,
512 tasks and no network, host devices or host mounts during execution. Each
take used its own Xvfb display and local Chromium window. The natural profile,
application checks, reading holds and script stayed the same. The apps are
two layouts of a shared fixture. A single repetition per layout cannot tell us
how a production deployment would perform.

## What was verified

Each complete run had nine actions, one save, two independently observed
focus changes and seven confirmed effects. The two focus clicks still
have suspected no-op receipts. Both warm runs recorded 37 timed commands,
including 11 preflights and two expected focus blockers. The guest checked
the original preflights. The host independently checked the file digest,
order, exit codes and the timing of every dispatch against the exported ledger.

DemoGeek reopened eight original members in each project and rejected three
separate edits per project. Its decoder located all seven moving arrivals in
each recording with zero reported frame lag. No output frames were lost.
The natural profile used STEADY timing. G7 had no registered Fitts model,
two stationary typing approaches remained unassessed, and the overall proof
failed. Every proposed review range fell between confirmed actions and
excluded the reading holds. No frames were removed or retimed.

Time between actions includes real observation, preflight and result checks.
The experiment measured elapsed time. No viewer rated these recordings.
