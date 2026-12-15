# Read-only shot preflight

## FWPF1 · prediction · 2026-12-14 22:10
Question: Can a bounded shot report distinguish real session and target blockers without invoking dispatch or persisting a new observation?
Hypothesis: Reading the pinned binding through existing observation and admission guards, with separate observation, interaction, verification and filming judgments, will expose missing permission and stale targets without granting authority. Screens after an action require new evidence.
Test: Instrument simulated native, Wayland, owned browser and headless routes, malformed and ambiguous steps, changed targets, missing grants, unavailable filming and a disposable local Chromium document. Compare bytes and app event counters, fail on dispatch, screenshot, authority or receipt writes, and check output for a private marker.
Predicts: A currently observed safe target has a qualified route. An unbound, ambiguous or unavailable target blocks or stays unknown, and later screens cannot inherit verified readiness. No app event, new authority, checkpoint, desktop claim or sensitive label appears.
Against: An unsupported route is called available, the first blocker lacks a safe next step, the preflight alters state or inputs, or output contains a raw target, path, exception or private field value.
Refs: FWPW1 in docs/notebook/2026-12-14-portable-workflows.md, python/jevdual/session.py, python/jevdual/filmed_scroll.py

## FWPFU1 · update · 2026-12-14 22:22
Observed: Both direct preflight requests revalidated the retained ref without input, but the same running loopback holder returned browser_holder_unavailable through the shot CLI. The simulated native and page tests passed.
Inferred: The direct request keeps the original socket pathname while session.run_command resolves the session directory first. A second spelling of the same macOS temporary directory can therefore miss the strict descriptor pathname check.
Next: FWPF2. Keep FWPF1 open while testing the public path.
Refs: 977b6d14, tests/test_preflight_cdp.py test_owned_loopback_preflight_can_recheck_the_same_ref_without_input

## FWPF2 · prediction · 2026-12-14 22:22
Hypothesis: Checking a private holder's recorded socket parent against the canonical session directory before passing the original pathname to the existing authenticated request will resolve a directory alias while retaining the session and peer checks.
Test: Re-run the disposable loopback CLI preflight from the canonical session path and simulate an untrusted descriptor pointing to another root. Check original file bytes, input counter and holder authentication.
Predicts: The same held ref qualifies for inspection. Completion remains unavailable. Another directory cannot supply the socket.
Against: The original holder stays unavailable, the ref is consumed, the app receives input or a peer outside the original session is contacted.
Refs: python/jevdual/browser_holder.py request, python/jevdual/session.py run_command
