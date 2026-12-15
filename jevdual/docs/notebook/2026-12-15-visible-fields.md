# Replaying visible field transitions from the synthetic journey movies

## VFM1 · prediction · 2026-12-15 16:53
Hypothesis: Persistent focus and ink in fixed field regions can identify the visible typing boundaries independently of action timestamps. The last glyph can distinguish a partial phrase from the complete field.
Test: Decode the four prior viewing movies in display order and compare the automatic transitions with the reported indices. Check simulated partial, transient and missing cues.
Predicts: All eight focus and first-text pairs agree exactly. A single burst yields matching first and last glyph frames. A sustained prefix yields a positive interval until the last glyph.
Against: A false focus or ink cue, a shifted transition, or a sustained prefix counted as the full value.
Refs: results/film-early-journey-v1-20261215/report.md, results/film-early-journey-v1-20261215/summary.json

## VFMU1 · update · 2026-12-15 16:55
Resolves: VFM1 = held
Observed: The four viewing movies reproduced every published focus and first-text index. The last-glyph cue appeared with the first text in all eight fields. In simulated frames, persistent partial text produced a six-frame interval and two-frame flashes did not trigger a cue. Missing completion, lost focus and reversed fields were refused.
Inferred: These movies support measuring the two endpoints from pixels independently of command timing. The prefix control tests the rule on synthetic pixels only.
Next: Apply the same regions and thresholds to new original recordings after fixture and recording checks.
Refs: c132e3d5, 46557628, results/film-early-journey-v1-20261215/summary.json, tests/test_visible_fields.py

## VFMS1 · summary · 2026-12-15 16:55
Established: The fixed layouts support reproducible visible field timing for the prior viewing set.
Uncertain: The last-glyph stripe depends on field contents and geometry. Real phrase bursts still need validation. The method provides no measure of viewer preference or whole-screen stillness.
Decision: Use the first and last ink transitions only for the known values and fixed layouts, alongside the independent application oracle.
Refs: 46557628, evals/film_take/visible_fields.py
