# Operator-only browser setup and workspace handoff

## FWAU1 · prediction · 2026-12-14 22:10
Question: Can operator-only sign-in stay outside Footwork evidence while a later workspace session refuses stale access?
Hypothesis: A separate private Chrome launch, explicit recording-stopped acknowledgement and workspace consent, a single visible signed-in tab, and repeated checks of process, browser context, page, document and origin can bound the handoff without retaining login observations. Drift or withdrawal irreversibly invalidates that grant.
Test: Use simulated launch, holder, ownership and session adapters plus disposable loopback Chromium with synthetic workspace and private markers. Inspect setup and grant evidence, measure input calls before and after consent, add a competing tab and a password control, replace the document, change process identity, lose the holder, interrupt scrolling and withdraw. Run focused browser regressions.
Predicts: Setup launches without driver attachment or page capture. A consented workspace can be observed and acted on while unchanged. Unapproved, ambiguous, sensitive or stale pages cannot dispatch or contribute data, even if a later check would match again. Post-send drift preserves uncertainty.
Against: A private marker reaches evidence, ungranted access starts the driver, any stale grant permits an additional input, or an in-flight change is mislabeled unsent.
Refs: FWPW4, python/jevdual/browser_target.py, python/jevdual/browser_session_holder.py, python/jevdual/filmed_scroll.py.
