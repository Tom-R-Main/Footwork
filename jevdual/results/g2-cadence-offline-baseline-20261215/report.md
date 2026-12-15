# G2 cadence offline diagnostic: baseline b52a98ee

Revision `b52a98eefc6c0980e13aa2c072e7ae5a28e52963`. Planner 0.46.0+footwork.5486b624.cleanup2.focus1.helptag1.connected4.locate10.row4.trace2.parent1.edge1. SQLite 3.54.1. 15 seeds per cell. Simulated poster, no desktop. Lateness is poster timestamp minus due time.

| Ownership / contention / ack lag ms / timing | G2 pass | Lateness p50 | p99 | max | Max excess gap p50 | max | Checks per post | Check p99 max, ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| claim/idle/0.0/DELIBERATE | 13/15 | 1.328 | 3.372 | 11.485 | 1.988 | 9.002 | 3.00 | 2.052 |
| claim/idle/0.0/STEADY | 13/15 | 0.929 | 2.477 | 9.687 | 1.296 | 9.267 | 3.00 | 2.887 |
| claim/idle/2.0/DELIBERATE | 14/15 | 1.033 | 2.927 | 7.466 | 2.417 | 6.630 | 4.99 | 0.917 |
| claim/idle/2.0/STEADY | 15/15 | 1.187 | 2.148 | 5.038 | 1.523 | 3.579 | 5.00 | 0.480 |
| claim/waiter/0.0/DELIBERATE | 15/15 | 2.270 | 4.426 | 7.227 | 3.758 | 5.878 | 3.00 | 1.797 |
| claim/waiter/0.0/STEADY | 14/15 | 1.565 | 6.238 | 50.099 | 3.103 | 26.731 | 3.00 | 7.603 |
| claim/waiter/2.0/DELIBERATE | 13/15 | 0.740 | 3.596 | 28.274 | 2.720 | 27.181 | 4.96 | 1.912 |
| claim/waiter/2.0/STEADY | 14/15 | 0.429 | 1.917 | 10.205 | 1.647 | 9.846 | 4.97 | 1.569 |
| grant/idle/0.0/DELIBERATE | 15/15 | 1.330 | 2.457 | 4.939 | 1.491 | 4.451 | 3.00 | 1.323 |
| grant/idle/0.0/STEADY | 15/15 | 0.901 | 2.295 | 3.668 | 1.438 | 2.997 | 3.00 | 1.466 |
| grant/idle/2.0/DELIBERATE | 15/15 | 0.853 | 1.508 | 2.195 | 0.919 | 1.372 | 5.00 | 0.560 |
| grant/idle/2.0/STEADY | 15/15 | 0.512 | 1.955 | 3.327 | 1.191 | 2.720 | 4.98 | 1.421 |
| grant/waiter/0.0/DELIBERATE | 13/15 | 1.348 | 4.246 | 10.085 | 2.402 | 9.099 | 3.00 | 2.538 |
| grant/waiter/0.0/STEADY | 13/15 | 0.974 | 4.893 | 18.416 | 2.823 | 15.601 | 3.00 | 4.190 |
| grant/waiter/2.0/DELIBERATE | 14/15 | 0.902 | 3.891 | 17.884 | 1.980 | 13.398 | 4.94 | 2.688 |
| grant/waiter/2.0/STEADY | 9/15 | 1.076 | 12.174 | 37.748 | 5.718 | 36.599 | 4.78 | 4.933 |
| none/idle/0.0/DELIBERATE | 15/15 | 0.559 | 4.396 | 7.811 | 1.474 | 5.495 | 0.00 | 0.000 |
| none/idle/0.0/STEADY | 15/15 | 0.468 | 3.317 | 7.851 | 0.853 | 6.569 | 0.00 | 0.000 |
| none/idle/2.0/DELIBERATE | 15/15 | 0.608 | 1.328 | 5.324 | 0.857 | 3.162 | 0.00 | 0.000 |
| none/idle/2.0/STEADY | 15/15 | 0.264 | 0.768 | 3.064 | 0.379 | 3.050 | 0.00 | 0.000 |
| none/waiter/0.0/DELIBERATE | 15/15 | 0.504 | 1.626 | 4.537 | 1.395 | 3.456 | 0.00 | 0.000 |
| none/waiter/0.0/STEADY | 15/15 | 0.636 | 0.879 | 5.829 | 0.854 | 5.164 | 0.00 | 0.000 |
| none/waiter/2.0/DELIBERATE | 15/15 | 0.657 | 1.820 | 3.608 | 0.944 | 3.593 | 0.00 | 0.000 |
| none/waiter/2.0/STEADY | 15/15 | 0.274 | 0.854 | 3.358 | 0.354 | 3.329 | 0.00 | 0.000 |

Offline figures describe this host's registry and scheduler only. They cannot establish the live cause of a miss, WindowServer delivery or a physical press time.
