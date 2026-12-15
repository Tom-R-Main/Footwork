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
