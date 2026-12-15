# Comparing two recording schedules

The [registered decision](../../docs/experiments/film-command-guards-v1.md)
failed at `e6f3fa74`. Both Harbor attempts stopped on an unavailable
controller census. The primary ratio is undefined. All four first
attempts remain in the [summary](summary.json). The default is unchanged.

| Layout | Schedule | Confirmed actions | Export | Time between actions (s) |
| --- | --- | ---: | --- | ---: |
| Harbor | Existing | 6 | Refused | — |
| Harbor | Command | 9 | Refused | — |
| Folio | Command | 9 | Reopened | 24.275 |
| Folio | Existing | 9 | Reopened | 23.385 |

Both Harbor attempts ended with `client_scan_unavailable`. An incomplete
scan cannot distinguish a legitimate short connection from another
controller. The recording guard stopped both attempts, closed the take
and released the reservation without replay. No proof export survived.

Both Folio attempts completed a single save. Each reopened eight original
members, rejected the three edits and aligned seven moving arrivals with
zero frames of measured lag. Both had two stationary approaches and
unregistered G7 under the natural profile. The command schedule missed
G2 and G3. Checks in the eight gaps fell from 63 to 45, as predicted.
The longest individual foreground check was 2.655 s under the command
schedule and 0.460 s under the existing schedule. These are wall times
including any lock and scheduling delays. Fewer calls did not shorten
Folio's pauses. No external judge or viewer study ran.
