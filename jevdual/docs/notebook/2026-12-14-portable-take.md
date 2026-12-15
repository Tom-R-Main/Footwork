# Portable take development planner comparison

## FWPT1 · prediction · 2026-12-14 22:32
Question: Will the pinned planner distinguish target size for centered approaches while admitting all matched paths?
Hypothesis: Precise's actual rectangle increases DELIBERATE duration for smaller controls. Legacy passes no rectangle and has zero within-seed size difference. The endpoint remains centered in both arms.
Test: Follow a0f8b035 via Filmed.admit with legacy and precise. Match both to precise's arcs (first +0.05), a 1200 by 1000 point scene and horizontal travel from (100,500). Supply decimal seeds at the SDK request boundary because admit normally fixes the seed to filmed. Use the planner's duration including settle, record the raw endpoint before Footwork's correction and the admitted final sample, and check the 1.5 pt guard on both. Test the analysis on invented data separately.
Predicts: All 36 requests yield matched admitted plans. The 95% nearest-rank interval from 10,000 paired resamples of the three ascending distance effects (Python Random(1977).choices) lies above zero, with no guardrail breach.
Against: Missing or mismatched calls, a guardrail breach, a nonzero legacy size difference or a nonpositive lower bound.
Refs: docs/experiments/portable-take-v1.md, python/jevdual/filmed.py, python/jevdual/drag.py, python/jevdual/performance.py
