# Reducing idle time between filmed actions

## JP1 · prediction · 2026-12-15 09:46
Question: Which checks still dominate gaps on the final efficient route?
Hypothesis: The full switched app and viewport checks account for more than half of the gaps, with unnecessary full checks adjacent to mandatory in-command checks.
Test: Prepare a fresh bounded Linux guest with the original recorder and CUA pins. Check the accepted archive timings and use a separate rehearsal of the same desktop path as needed to validate the setup. Split host, preflight and boundary costs. Keep any failure.
Predicts: The recorded foreground checks consume more than half the pooled inter-action time. Both prior journeys reconcile to their measured spans. The same disposable runtime can exercise the unchanged nine-step workflow.
Against: A missing or different input prevents comparison, the prior timings do not reconcile, or another cost dominates.
Refs: b1618d5b, results/film-journey-frame-dwell-v1-20261215, results/film-guard-timing-v1-20261215

## JP2 · prediction · 2026-12-15 09:46
Hypothesis: Serial work on the critical path can be reduced with fresh bounded reads and one full recorder check per required boundary. Input authority, observation freshness, monitoring and application verification can remain unchanged.
Test: In offline scenarios inspect every command boundary, including interruptions and evidence failure, and exercise the six negative file edits on complete take pairs. Run the registered comparison on isolated guest displays.
Predicts: The candidate reduces actual time between verified actions under the preregistered rule. Missing ownership, recorder, target, observation or exact readback still stops the workflow. No effect is replayed and no hold or travel time is shortened.
Against: A failed first attempt, a missed guard, a changed reading hold, hidden work in action timestamps, an unassessed guardrail or a missed time target.
Refs: docs/experiments/film-journey-pacing-v1.md, scripts/linux/portable_capture.py, evals/film_take/journey.py
