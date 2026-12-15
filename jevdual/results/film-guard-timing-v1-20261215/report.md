# Where the pauses occur in warm X11 recordings

At `29e677b3` both registered first attempts completed. Foreground
recorder calls accounted for **99.35% of host time between commands**
inside the eight gaps per take, or 31.407 of 31.611 s pooled. The
[registration](../../docs/experiments/film-guard-timing-v1.md) required
over half. These calls occupy 65.8% of the 47.735 s between actions. The
denominator excludes action time, including typing and reading holds.

| Layout | Take (s) | Between actions (s) | Host (s) | Foreground checks (s) | Other host time (s) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Harbor | 51.165 | 22.717 | 15.124 | 15.025 | 0.100 |
| Folio | 54.029 | 25.018 | 16.486 | 16.382 | 0.104 |

Each take had 63 foreground checks in 29 intervals between verified
commands. The scene check took 21.842 s pooled, including fresh window
geometry and AT-SPI viewport identification. Another 6.008 s elapsed
before entering the guard, which includes any time waiting for the
observer's lock. The catalog took 2.067 s. This breakdown does not
separate bus latency, scheduling or lock wait inside each phase.
See [the exact durations and hashes](summary.json).

Both apps independently confirmed nine actions including two focus
transitions and a single save. Both projects reopened eight original
members, rejected three single-member edits and matched seven moving
arrivals with zero measured frames of lag. The frame-index check recovered
eight review windows per layout, without changing the media. Two typing
approaches were stationary per take. G7 was unregistered for the natural
profile. The overall capture remained unverified and the application
verdict unjudged. Both runs released their resources. No viewer ratings.

The shared journey calls a check before preparation and before dispatch.
On the Linux path the command wrapper immediately checks the same recorder
again before each command. Assess elimination of duplicate calls separately.
Retain fresh command checks, the background observer, deadline, custody
and all application and receipt checks. No scene result is reusable.
