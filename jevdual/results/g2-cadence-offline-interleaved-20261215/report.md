# G2 cadence offline diagnostic: interleaved b52a98ee vs a3beb8a8

Revision `da55177b00c31e180dcc24122ef9991eb9b35b56`. Planner 0.46.0+footwork.5486b624.cleanup2.focus1.helptag1.connected4.locate10.row4.trace2.parent1.edge1. SQLite 3.54.1. 15 seeds per cell. Simulated poster, no desktop. Lateness is poster timestamp minus due time.

| Ownership / contention / ack lag ms / timing | G2 pass | Lateness p50 | p99 | max | Max excess gap p50 | max | Checks per post | Check p99 max, ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| baseline/claim/idle/0.0/DELIBERATE | 9/15 | 1.276 | 6.563 | 36.454 | 5.111 | 35.209 | 3.00 | 46.233 |
| baseline/claim/idle/0.0/STEADY | 13/15 | 0.892 | 2.576 | 13.319 | 1.326 | 12.397 | 3.00 | 4.090 |
| baseline/claim/idle/2.0/DELIBERATE | 15/15 | 0.842 | 2.042 | 9.086 | 0.968 | 4.932 | 4.99 | 2.168 |
| baseline/claim/idle/2.0/STEADY | 13/15 | 0.500 | 3.635 | 27.289 | 0.526 | 26.501 | 4.99 | 3.017 |
| baseline/claim/waiter/0.0/DELIBERATE | 13/15 | 1.344 | 6.460 | 12.936 | 3.236 | 9.866 | 3.00 | 6.311 |
| baseline/claim/waiter/0.0/STEADY | 9/15 | 1.022 | 9.323 | 28.132 | 6.824 | 27.489 | 3.00 | 9.932 |
| baseline/claim/waiter/2.0/DELIBERATE | 11/15 | 0.872 | 5.564 | 13.637 | 4.132 | 12.905 | 4.94 | 4.836 |
| baseline/claim/waiter/2.0/STEADY | 14/15 | 0.486 | 3.521 | 11.016 | 2.473 | 9.145 | 4.96 | 3.404 |
| baseline/grant/idle/0.0/DELIBERATE | 14/15 | 1.452 | 4.657 | 15.471 | 3.096 | 10.814 | 3.00 | 4.349 |
| baseline/grant/idle/0.0/STEADY | 15/15 | 1.044 | 4.763 | 9.198 | 3.850 | 7.358 | 3.00 | 4.365 |
| baseline/grant/idle/2.0/DELIBERATE | 11/15 | 1.594 | 8.221 | 23.065 | 4.500 | 21.704 | 4.95 | 6.281 |
| baseline/grant/idle/2.0/STEADY | 11/15 | 1.180 | 7.242 | 22.448 | 5.748 | 20.890 | 4.94 | 3.677 |
| baseline/grant/waiter/0.0/DELIBERATE | 1/15 | 1.625 | 22.007 | 39.946 | 20.810 | 35.580 | 3.00 | 17.845 |
| baseline/grant/waiter/0.0/STEADY | 9/15 | 1.114 | 9.487 | 96.527 | 4.766 | 94.144 | 3.00 | 33.470 |
| baseline/grant/waiter/2.0/DELIBERATE | 12/15 | 0.923 | 3.934 | 11.515 | 2.932 | 11.039 | 4.92 | 4.102 |
| baseline/grant/waiter/2.0/STEADY | 15/15 | 0.476 | 1.820 | 4.323 | 1.344 | 3.972 | 4.96 | 1.514 |
| candidate/claim/idle/0.0/DELIBERATE | 11/15 | 1.292 | 5.280 | 46.820 | 3.175 | 43.078 | 3.00 | 9.300 |
| candidate/claim/idle/0.0/STEADY | 14/15 | 0.911 | 4.271 | 33.048 | 2.350 | 32.718 | 3.00 | 6.130 |
| candidate/claim/idle/2.0/DELIBERATE | 13/15 | 0.869 | 7.683 | 25.121 | 2.176 | 24.269 | 4.98 | 2.555 |
| candidate/claim/idle/2.0/STEADY | 15/15 | 0.485 | 2.111 | 7.782 | 0.958 | 6.866 | 4.98 | 2.027 |
| candidate/claim/waiter/0.0/DELIBERATE | 12/15 | 1.421 | 7.813 | 27.811 | 2.901 | 24.169 | 3.00 | 4.450 |
| candidate/claim/waiter/0.0/STEADY | 11/15 | 1.243 | 23.615 | 39.606 | 5.738 | 34.139 | 3.00 | 24.438 |
| candidate/claim/waiter/2.0/DELIBERATE | 11/15 | 0.920 | 6.237 | 14.818 | 4.966 | 12.969 | 4.96 | 20.726 |
| candidate/claim/waiter/2.0/STEADY | 15/15 | 0.495 | 1.697 | 7.377 | 0.711 | 6.556 | 4.99 | 1.412 |
| candidate/grant/idle/0.0/DELIBERATE | 15/15 | 1.510 | 3.671 | 6.636 | 2.140 | 5.195 | 3.00 | 3.289 |
| candidate/grant/idle/0.0/STEADY | 13/15 | 1.163 | 4.667 | 18.556 | 3.311 | 18.095 | 3.00 | 4.139 |
| candidate/grant/idle/2.0/DELIBERATE | 10/15 | 1.707 | 5.610 | 27.671 | 3.909 | 26.265 | 4.97 | 2.274 |
| candidate/grant/idle/2.0/STEADY | 9/15 | 1.200 | 16.347 | 39.148 | 5.786 | 29.461 | 4.92 | 6.734 |
| candidate/grant/waiter/0.0/DELIBERATE | 4/15 | 1.695 | 31.543 | 47.368 | 20.664 | 39.311 | 3.01 | 82.305 |
| candidate/grant/waiter/0.0/STEADY | 14/15 | 1.257 | 7.060 | 26.406 | 5.365 | 16.622 | 3.00 | 4.252 |
| candidate/grant/waiter/2.0/DELIBERATE | 15/15 | 0.888 | 2.203 | 7.185 | 1.433 | 5.946 | 4.98 | 1.472 |
| candidate/grant/waiter/2.0/STEADY | 15/15 | 0.500 | 1.598 | 5.338 | 1.094 | 4.728 | 4.98 | 1.467 |
- baseline claim+grant idle: G2 101/120, lateness p50 0.959 ms, p99 5.178 ms, median check p99 0.857 ms
- baseline claim+grant waiter: G2 84/120, lateness p50 0.896 ms, p99 8.828 ms, median check p99 1.742 ms
- candidate claim+grant idle: G2 100/120, lateness p50 1.015 ms, p99 5.933 ms, median check p99 0.858 ms
- candidate claim+grant waiter: G2 97/120, lateness p50 0.912 ms, p99 12.176 ms, median check p99 1.412 ms

Decision inputs: {"baseline_contended_rise_ms": 3.65, "contended_gain_ms": -3.348, "idle_p99_delta_ms": 0.755, "gain_at_least_half_rise": false, "idle_within_0_2_ms": false, "check_p99_lower_contended": true}

Offline figures describe this host's registry and scheduler only. They cannot establish the live cause of a miss, WindowServer delivery or a physical press time.
