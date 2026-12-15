# Where the pauses occur

**Host work between command responses and requests accounted for 66.71%**
of the 93.31 seconds between actions. Look and preflight execution together
accounted for **32.07%**, below the registered majority prediction.

| Interval | Seconds across the four takes | Share |
|---|---:|---:|
| Host work outside command brackets | 62.246 | 66.71% |
| Preflight execution | 24.048 | 25.77% |
| Look execution | 5.875 | 6.30% |
| Request transfer and worker preparation | 0.632 | 0.68% |
| Action command overhead outside the ledger interval | 0.486 | 0.52% |
| Return transfer and caller processing | 0.023 | 0.02% |

These intervals partition all 32 gaps to the nanosecond. Each take
reproduced its earlier verified digest and verdict without the extra timing
output. The totals exclude all time inside the actions, including intentional
reading holds and pointer movement.

The host category includes the application observer, recorder checks,
custody checks and ordinary work between calls. The stamps cannot separate
those causes. Measure that work before changing a check. A quiet interval
alone does not establish that it can be removed.

**Sources** include the two complete warm
[reuse diagnostic runs](../film-x11-command-reuse-v1-20261215/report.md)
and the two complete [focus recordings](../film-focus-transition-v1-20261215/report.md).
This includes the Harbor diagnostic. Failed attempts lacked complete
stamps and are excluded as registered. This selection answers a timing
question only. See the [registration](../../docs/experiments/film-gap-accounting-v1.md)
and [per-gap durations](summary.json).
