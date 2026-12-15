# Blinded evaluation of filmed workflows

## FWEV1 · prediction · 2026-12-14 21:52
Question: Can reviewers judge a performance without seeing method labels or learning a task by watching the other arms, while failed first attempts still affect the verdict?
Hypothesis: Grouping reviewers into counterbalanced triples, generating only one anonymous clip per task per viewer, and keeping the first-attempt ledger independent of the selected clips will allow exact scoring of complete packets without hiding lost takes or exposing private source metadata.
Test: Offline fixtures with delayed successes, intentionally swapped answer IDs and stale media, a private metadata marker, planned and accidental route reversals, missing safety evidence and incomplete response sets. Exercise packet preparation, aggregate scoring and timing analysis. Keep all synthetic fixtures outside measured runs.
Predicts: Each triple covers the three arms once per task. A missed answer component gives zero full credit. A scrapped first attempt stays in the denominator after a retake. A missing or stale binding prevents a score. The anonymous material and aggregate output omit the private marker.
Against: Any duplicated exposure, substituted video accepted as original, metadata or answer key exposed to reviewers, positive score on an incomplete study, lost failed attempt, or promotion from a pilot contradicts the hypothesis.
Refs: docs/experiments/film-comprehension-v1.md, docs/rubric-verdict-ledger.md, docs/pointer-records.md
