# Operator-only browser setup and workspace handoff

## FWAU1 · prediction · 2026-12-14 22:10
Question: Can operator-only sign-in stay outside Footwork evidence while a later workspace session refuses stale access?
Hypothesis: A separate private Chrome launch, explicit recording-stopped acknowledgement and workspace consent, a single visible signed-in tab, and repeated checks of process, browser context, page, document and origin can bound the handoff without retaining login observations. Drift or withdrawal irreversibly invalidates that grant.
Test: Use simulated launch, holder, ownership and session adapters plus disposable loopback Chromium with synthetic workspace and private markers. Inspect setup and grant evidence, measure input calls before and after consent, add a competing tab and a password control, replace the document, change process identity, lose the holder, interrupt scrolling and withdraw. Run focused browser regressions.
Predicts: Setup launches without driver attachment or page capture. A consented workspace can be observed and acted on while unchanged. Unapproved, ambiguous, sensitive or stale pages cannot dispatch or contribute data, even if a later check would match again. Post-send drift preserves uncertainty.
Against: A private marker reaches evidence, ungranted access starts the driver, any stale grant permits an additional input, or an in-flight change is mislabeled unsent.
Refs: FWPW4, python/jevdual/browser_target.py, python/jevdual/browser_session_holder.py, python/jevdual/filmed_scroll.py.

## FWAUU1 · update · 2026-12-14 22:17
Observed: The first login-field and withdrawal test passed. Two longer disposable Chromium runs refused admission on different parameter cases before the intended drift. The diagnostic split placed the second refusal at the Chrome executable path comparison. The separate short process-only probes did not reproduce it. The other headless cases included a stopped wheel burst after withdrawal.
Inferred: Treat this as a possible readiness or process-inspection issue. No test should accept an unmatched executable to get past startup.
Next: Exercise the production identity checks under the full loopback fixture and identify the mismatch. Keep checks conservative on unverified process identity.
Refs: 68ee7ba0, tests/test_private_browser.py test_drift_irreversibly_revokes_access, python/jevdual/private_browser.py _process.

## FWAUU2 · update · 2026-12-14 22:24
Resolves: FWAU1 = held
Observed: The process diagnostic in the full loopback fixture caught macOS reporting a code-signing clone path during startup. The implementation now waits briefly for the configured executable during initial grant or cleanup. It admits only an exact match, and a mismatch under active access still ends the grant immediately. The focused browser, holder and filmed suites passed 386 tests with the shared session and CLI hooks. Loopback Chromium refused password controls and detected a second tab, a new document, a changed root and a query. An acknowledged operation that exposed a password field returned unknown delivery, then further input was refused. Withdrawal between wheel deltas left a single observed wheel. The simulated CLI exercised setup refusal, approval, start, look and holder loss without a screenshot or private marker in session output.
Inferred: The stop at executable verification was a conservative launch-time refusal. The consent, process and document checks support this single-tab handoff in the tested fixture. They cannot guarantee privacy against transient changes between browser calls.
Next: Keep the private mode optional and qualify a real external recorder and native operator handoff separately.
Refs: 68ee7ba0, dc3f729e, 8c139918. tests/test_private_browser.py, tests/test_filmed_scroll.py, tests/test_browser_session_holder.py, tests/test_browser_target.py, tests/test_browser_startup_cli.py, tests/test_round3_browser_cdp.py, tests/test_filmed_session.py, tests/test_filmed_page_pointer.py.

## FWAUS1 · summary · 2026-12-14 22:24
Established: Private setup launches an isolated blank Chrome profile with no Footwork driver attached. Explicit consent can bind one visible workspace to a one-use holder. The holder checks the grant around operations and rejects navigation, unapproved content, drift and reuse. Explicit withdrawal ends access before attempting browser shutdown.
Uncertain: The tests used synthetic loopback content, simulated CUA and CLI binding, and no actual user sign-in or live desktop. An external recorder must be stopped by the operator. Chrome still exposes a loopback debugging port. Closed shadow trees, custom-drawn credentials and unobserved changes between checks remain outside the qualification.
Decision: Hand off the optional private-browser command, browser target guard and holder integration to the session owner. Keep operator attestation, fresh-profile and single-document restrictions explicit.
Refs: FWAUU1, FWAUU2, docs/private-browser.md, 8c139918.

## FWAUU3 · update · 2026-12-14 22:27
Observed: After the typing and surface inspection integrations, 513 focused tests passed. The added private holder cases refused a different typing pin before field inspection, discarded a field reply after withdrawal, and allowed the ordinary workspace snapshot following a refused surface inspection. Browser discovery now shares the bounded, loopback-only endpoint reader.
Inferred: Surface inspection has no CUA handles to bind to a private document. It must be denied explicitly so an unsupported read cannot consume an otherwise valid grant.
Next: Keep private workspace observations on the guarded standard route.
Refs: aa32b000, a654cd42, 4d37ab8e. tests/test_private_browser.py test_private_typing_inspection_and_unsupported_surface, tests/test_filmed_typing.py, tests/test_typed_input_browser.py, tests/test_surface_inspect_browser.py.

## FWAUS2 · summary · 2026-12-14 22:27
Established: The integrated holder preserves the private boundary across standard operations, profiled typing and filmed wheel bursts. An unavailable surface inspection leaves the handoff intact.
Uncertain: The additional fixtures did not exercise real credentials, a native desktop or an external recorder.
Decision: Retain the operator-only handoff and use the regular workspace observation for supported reads.
Refs: FWAUS1, FWAUU3, 4d37ab8e.
