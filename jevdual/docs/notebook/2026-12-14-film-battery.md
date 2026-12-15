# Deterministic scratch applications for filmed workflows

## FWBT1 · prediction · 2026-12-14 21:58
Question: Can two distinct local layouts present the registered tasks at repeatable starting positions, including a genuinely below-fold filter in a recycled list?
Hypothesis: A sticky heading, fixed row geometry and a bounded reusable row pool will let a wheel reveal Closed while the document stays fixed. Fresh navigation and independent resets can reproduce each start and expose exact named targets in Chromium.
Test: Drive loopback-only scratch apps from a disposable headless Chromium project fixture. Check the initial viewport, sticky header, recycled element identity, wheel isolation, fresh target observations, exact field entry, navigation, named results and reset across layouts and viewport sizes. Repeat from a clean state.
Predicts: Open is fully visible at reset. Closed starts wholly below the panel fold, becomes fully visible by an inner wheel, and selects only the eight closed orders. Reset restores the initial geometry, empty history and records. The other registered tasks expose actionable controls without hidden setup.
Against: Closed starts visible, the outer page scrolls with the panel, a recycled item still acts on its previous identity, a fresh read cannot locate the intended control, or the next repetition inherits an effect.
Refs: docs/experiments/film-comprehension-v1.md, evals/film_study/scenarios.json (study lead's read-only draft), tests/test_round3_browser_cdp.py

## FWBT2 · prediction · 2026-12-14 21:58
Question: Can effect checks for the ten workflows distinguish a good final screen from duplicate, stale or out-of-order work independently of an input driver's success claim?
Hypothesis: An ordered history of semantic changes paired with actual rendered state and reopened disposable artifacts can reject the same final screen reached by wrong or duplicate effects. File, app-switch and recorder stand-ins can make their limited scope explicit.
Test: Exercise each workflow through the UI. Contrast positive evidence with repeated and reordered actions, wrong values and targets, invalid resets, stale reads, hidden results, mismatched on-disk data, and a failed recorder start. Verify an independently readable document, an exact single CSV and a playable test clip, and inspect loopback isolation and cleanup.
Predicts: Correct single effects qualify in the fixture scope, even across clean repeats. Missing, reordered or duplicate effects, wrong data, artifacts from a failed start, or evidence from another setup do not. A browser stand-in supplies no claim about native behavior or capture quality.
Against: A positive workflow is unverifiable in scope, an ambiguous or duplicate effect qualifies, the oracle relies on driver success, or any fixture reads unrelated data or mutates beyond its disposable workspace.
Refs: docs/experiments/film-comprehension-v1.md, docs/rubric-verdict-ledger.md
