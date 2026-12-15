# G2 cadence offline diagnostic: candidate a3beb8a8

Revision `a3beb8a8abbd8bd974c42c298ff04e9f8530ba52`. Planner 0.46.0+footwork.5486b624.cleanup2.focus1.helptag1.connected4.locate10.row4.trace2.parent1.edge1. SQLite 3.54.1. 15 seeds per cell. Simulated poster, no desktop. Lateness is poster timestamp minus due time.

| Ownership / contention / ack lag ms / timing | G2 pass | Lateness p50 | p99 | max | Max excess gap p50 | max | Checks per post | Check p99 max, ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| claim/idle/0.0/DELIBERATE | 14/15 | 2.267 | 4.416 | 8.327 | 3.727 | 7.532 | 3.00 | 1.433 |
| claim/idle/0.0/STEADY | 15/15 | 1.664 | 3.473 | 5.120 | 2.805 | 4.635 | 3.00 | 1.019 |
| claim/idle/2.0/DELIBERATE | 15/15 | 1.683 | 3.230 | 5.970 | 2.734 | 5.663 | 4.99 | 0.798 |
| claim/idle/2.0/STEADY | 14/15 | 1.143 | 5.847 | 27.176 | 1.678 | 26.779 | 4.99 | 1.506 |
| claim/waiter/0.0/DELIBERATE | 14/15 | 2.183 | 4.673 | 10.438 | 3.827 | 9.896 | 3.00 | 1.790 |
| claim/waiter/0.0/STEADY | 14/15 | 1.825 | 3.981 | 15.247 | 3.152 | 13.058 | 3.00 | 1.868 |
| claim/waiter/2.0/DELIBERATE | 15/15 | 1.645 | 3.407 | 6.982 | 2.647 | 5.699 | 4.98 | 0.986 |
| claim/waiter/2.0/STEADY | 15/15 | 1.111 | 2.123 | 4.351 | 1.616 | 2.273 | 4.99 | 0.809 |
| grant/idle/0.0/DELIBERATE | 15/15 | 2.419 | 5.018 | 6.316 | 4.161 | 5.303 | 3.00 | 1.858 |
| grant/idle/0.0/STEADY | 15/15 | 1.847 | 4.073 | 4.499 | 3.180 | 3.945 | 3.00 | 1.345 |
| grant/idle/2.0/DELIBERATE | 14/15 | 1.722 | 3.562 | 7.711 | 2.563 | 7.210 | 4.99 | 1.404 |
| grant/idle/2.0/STEADY | 13/15 | 1.257 | 6.928 | 23.924 | 3.569 | 16.995 | 4.89 | 4.809 |
| grant/waiter/0.0/DELIBERATE | 7/15 | 2.581 | 8.454 | 20.711 | 7.180 | 18.457 | 3.00 | 6.437 |
| grant/waiter/0.0/STEADY | 14/15 | 0.945 | 3.604 | 11.905 | 1.694 | 11.433 | 3.00 | 5.069 |
| grant/waiter/2.0/DELIBERATE | 14/15 | 0.897 | 3.578 | 9.574 | 1.841 | 7.932 | 4.95 | 2.449 |
| grant/waiter/2.0/STEADY | 15/15 | 0.494 | 1.874 | 4.660 | 1.629 | 4.367 | 4.97 | 1.578 |
| none/idle/0.0/DELIBERATE | 15/15 | 1.133 | 3.755 | 5.089 | 3.653 | 4.297 | 0.00 | 0.000 |
| none/idle/0.0/STEADY | 14/15 | 1.494 | 3.193 | 10.447 | 2.691 | 8.993 | 0.00 | 0.000 |
| none/idle/2.0/DELIBERATE | 13/15 | 1.472 | 3.833 | 12.116 | 3.778 | 12.103 | 0.00 | 0.000 |
| none/idle/2.0/STEADY | 14/15 | 0.844 | 5.291 | 22.749 | 3.473 | 22.730 | 0.00 | 0.000 |
| none/waiter/0.0/DELIBERATE | 14/15 | 1.839 | 3.816 | 17.673 | 3.724 | 16.983 | 0.00 | 0.000 |
| none/waiter/0.0/STEADY | 15/15 | 1.473 | 2.899 | 8.313 | 2.681 | 7.928 | 0.00 | 0.000 |
| none/waiter/2.0/DELIBERATE | 14/15 | 1.645 | 3.550 | 8.335 | 2.687 | 6.521 | 0.00 | 0.000 |
| none/waiter/2.0/STEADY | 15/15 | 1.045 | 2.086 | 3.211 | 1.675 | 3.195 | 0.00 | 0.000 |

Offline figures describe this host's registry and scheduler only. They cannot establish the live cause of a miss, WindowServer delivery or a physical press time.
