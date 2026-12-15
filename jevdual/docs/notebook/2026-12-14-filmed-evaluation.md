# Blinded evaluation of filmed workflows

## FWEV1 · prediction · 2026-12-14 21:52
Question: Can reviewers judge a performance without seeing method labels or learning a task by watching the other arms, while failed first attempts still affect the verdict?
Hypothesis: Grouping reviewers into counterbalanced triples, generating only one anonymous clip per task per viewer, and keeping the first-attempt ledger independent of the selected clips will allow exact scoring of complete packets without hiding lost takes or exposing private source metadata.
Test: Offline fixtures with delayed successes, intentionally swapped answer IDs and stale media, a private metadata marker, planned and accidental route reversals, missing safety evidence and incomplete response sets. Exercise packet preparation, aggregate scoring and timing analysis. Keep all synthetic fixtures outside measured runs.
Predicts: Each triple covers the three arms once per task. A missed answer component gives zero full credit. A scrapped first attempt stays in the denominator after a retake. A missing or stale binding prevents a score. The anonymous material and aggregate output omit the private marker.
Against: Any duplicated exposure, substituted video accepted as original, metadata or answer key exposed to reviewers, positive score on an incomplete study, lost failed attempt, or promotion from a pilot contradicts the hypothesis.
Refs: docs/experiments/film-comprehension-v1.md, docs/rubric-verdict-ledger.md, docs/pointer-records.md

## FWEVU1 · update · 2026-12-14 22:04
Resolves: FWEV1 = held
Observed: The synthetic complete schedule covered all three methods per block and task. A missed result received no full credit. Retry fixtures retained failed first takes. Corrupted materials, crossed answer IDs and incomplete responses were refused. The FFmpeg fixture removed private metadata and audio. Planned and excess reversals separated on the trace fixtures.
Inferred: A coordinator can exercise preparation, redaction checks and scoring locally. This does not establish performance quality, participant behavior or actual end-to-end recording success.
Next: Check approved development recordings and the prepared pages locally before recruiting viewers under the registered protocol.
Refs: a5c1f0a5, 5e23ac4e, 63cd7782, tests/test_film_study.py, docs/experiments/film-comprehension-v1.md

## FWEVS1 · summary · 2026-12-14 22:04
Established: The ten-workflow inventory, frozen repeated design, offline pack generator, technical audit, blinded scoring and descriptive motion diagnostics are available through python -m evals.film_study. The instrument and notebook tests passed with Ruff. A separate temporary build from thirty synthetic FFmpeg test patterns exercised the full pilot preparation path.
Uncertain: Operator consent and oracle judgments require independent checks. No live application, interactive viewer session or human study ran. Static packs cannot enforce unique enrollment or measure attention.
Decision: Hand off collection separately. Keep the current behavior unchanged pending the preregistered evidence. The synthetic suite tested instrument conformance and made no prediction of viewer preference.
Refs: 63cd7782, docs/film-study.md, evals/film_study/scenarios.json, tests/test_film_study.py
