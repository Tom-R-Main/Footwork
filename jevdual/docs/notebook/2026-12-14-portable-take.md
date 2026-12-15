# Portable take development planner comparison

## FWPT1 · prediction · 2026-12-14 22:32
Question: Will the pinned planner distinguish target size for centered approaches while admitting all matched paths?
Hypothesis: Precise's actual rectangle increases DELIBERATE duration for smaller controls. Legacy passes no rectangle and has zero within-seed size difference. The endpoint remains centered in both arms.
Test: Follow a0f8b035 via Filmed.admit with legacy and precise. Match both to precise's arcs (first +0.05), a 1200 by 1000 point scene and horizontal travel from (100,500). Supply decimal seeds at the SDK request boundary because admit normally fixes the seed to filmed. Use the planner's duration including settle, record the raw endpoint before Footwork's correction and the admitted final sample, and check the 1.5 pt guard on both. Test the analysis on invented data separately.
Predicts: All 36 requests yield matched admitted plans. The 95% nearest-rank interval from 10,000 paired resamples of the three ascending distance effects (Python Random(1977).choices) lies above zero, with no guardrail breach.
Against: Missing or mismatched calls, a guardrail breach, a nonzero legacy size difference or a nonpositive lower bound.
Refs: docs/experiments/portable-take-v1.md, python/jevdual/filmed.py, python/jevdual/drag.py, python/jevdual/performance.py

## FWPTU1 · update · 2026-12-14 22:35
Resolves: FWPT1 = held
Observed: The run at 8312a6bd matched every request and both endpoint checks. The legacy size contrast was zero for every seed and the paired interval was wholly positive. The per-distance contrast repeated across seeds. Recomputing the analysis from redacted requests reproduced the summary.
Inferred: Target bounds changed the requested duration in the admitted deliberate path. Distance supplies the variation in the estimated contrast.
Next: Keep the behavior opt-in and leave viewer-facing decisions to the separate study.
Refs: results/portable-take-v1-20261214/, docs/experiments/portable-take-v1.md, tests/test_portable_take.py

## FWPTS1 · summary · 2026-12-14 22:35
Established: The pinned planner distinguished these square sizes without endpoint correction. Tests cover incomplete pairs, guard failures, duration versus final movement, interval boundaries and sanitized failures.
Uncertain: Only three distances were sampled. Host delivery, capture, application outcomes and viewer comprehension remain unmeasured.
Decision: Close the development comparison with no threshold or default changes.
Refs: 6e561e88, 8312a6bd, results/portable-take-v1-20261214/
