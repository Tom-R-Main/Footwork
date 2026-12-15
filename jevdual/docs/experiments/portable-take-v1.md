# Target-aware approach and observed result, development battery

Registered 2026-12-14. The question is whether using the actual hit rectangle
improves target-size differentiation without changing where a movement lands.
This engineering comparison is separate from the consented viewer experiment.

## Hypothesis and alternatives

For matched travel distance, the deliberate planner will request more time
for a small control than a large one. With the prior fallback rectangle, both
moves should take the same time. If hit geometry is discarded, clamped or
misprojected, the change will be flat, reversed or outside the control.

## Design

Run the same pinned planner with the legacy and target-aware request at the
same start and endpoint, matched timing, arc and seed. Use 12 and 48 point
square targets at 400, 600 and 800 logical points. Use seeds 11, 12 and 13
for three paired repeats at every distance. Keep all endpoints at center.
Record the package, host, settings and raw duration and endpoint evidence in
a development run directory. Analyze complete pairs only and report all
missing records and exclusions. Use the nearest-rank 95% paired bootstrap
interval over distances with 10,000 resamples and seed 1977.

## Primary metric and decision rule

Mean within-distance difference between small and large requested durations
in milliseconds, revised minus baseline. Average the repeats before the
paired comparison. Continue as an opt-in implementation only if the lower
bound exceeds zero and all planned requests are observed with no guardrail
breach. Report counts and the interval. Do not infer viewer preference,
decoded motion, recording quality or app success from planner timing.

## Guardrails

No wrong recipient, duplicate submission, private output, unsupported
success, crash or endpoint error above 1.5 pt. Keep planner and admission
checks intact. These calls use no paid model services. Report spend and
model calls, and leave ratios with a zero denominator undefined. Record
unavailable host or capture checks separately. The separately registered
viewer study governs any change to defaults.

## Result

**Continue as an opt-in implementation.** In the
[development run](../../results/portable-take-v1-20261214/) at `8312a6bd`,
the mean increase in the small-minus-large duration difference was
**196.03 ms**. The nearest-rank 95% paired bootstrap interval was
**192.16 to 199.16 ms**. All 36 requests were admitted, with 18 complete
legacy/precise pairs and nine complete distance/seed repeats. No records
were missing or excluded.

| Travel (pt) | Legacy, either width (ms) | Precise, 12 pt (ms) | Precise, 48 pt (ms) | Paired effect (ms) |
| ---: | ---: | ---: | ---: | ---: |
| 400 | 1,097.15 | 1,195.52 | 1,003.35 | 192.16 |
| 600 | 1,172.39 | 1,272.36 | 1,075.59 | 196.77 |
| 800 | 1,228.85 | 1,329.64 | 1,130.49 | 199.16 |

The table uses unrounded inputs to compute each effect. The size difference
was identical across seeds at each distance. The interval describes the
three tested distances, with limited evidence for other distances.

[Each request](../../results/portable-take-v1-20261214/requests.jsonl)
went through production `Filmed.admit` and its normal window and schedule
checks. Both profiles used the precise arc list and admitted the first
arc (+0.05). The harness replaced the fixed `filmed` seed at the CUA
request boundary with the registered decimal seed. Legacy sent no bounds
and precise sent the centered square. Requested duration is CUA's
`CursorTrajectory.duration()`, including settle. Footwork drops repeated
samples at rest, so its last scheduled sample can be earlier.

The maximum error was 0 pt for both the raw and admitted endpoints.
No planner crash, unsupported success or private output was observed.
The redaction script changed zero files. There were zero model calls,
$0 spend and no defined cost per call. No input was dispatched.
Recipient identity, duplicate submission, application outcome, host input,
capture quality and viewer comprehension were outside this planner run.
The default stays unchanged.

[Run settings and analysis](../../results/portable-take-v1-20261214/summary.json)
include the package pin and host. To repeat on the measured revision,
run `uv run --no-sync python -m evals.portable_take NEW_RUN_DIRECTORY`
from `jevdual` with the pinned desktop dependency installed.
