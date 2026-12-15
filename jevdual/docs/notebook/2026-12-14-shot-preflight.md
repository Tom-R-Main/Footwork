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

## FWPFU2 · update · 2026-12-14 22:28
Resolves: FWPF2 = held
Observed: The disposable loopback holder revalidated the same ref through both the private socket and public JSON CLI. The CLI reported a qualified button but unavailable completion. The wrong-root descriptor and detached-session controls refused without a new attachment. The local ingress list stayed empty.
Inferred: The CLI can preserve both the canonical session identity and the original authenticated socket spelling on this host.
Next: Keep the normal holder authentication and dispatch checks in force.
Refs: a0d142de, 3d4ab6e1, tests/test_preflight_cdp.py

## FWPFU3 · update · 2026-12-14 22:28
Resolves: FWPF1 = held
Observed: The focused and surrounding tests passed, including an unchanged synthetic native session, a filmed Chrome scene double, stale native IDs and browser node identity, an unspent exact grant, protected and unavailable paths, guarded wheel inspection, disabled controls, future screens, private and durable exclusions, native Wayland refusal and the live disposable headless control. The broader run with JEVDUAL_BROWSER_TESTS=1 passed 803 tests.
Inferred: Local eligibility probes can identify current blockers without providing dispatch authority. The public holder integration required the FWPF2 correction before reaching this outcome.
Next: Revalidate each action at dispatch and re-plan each new screen.
Refs: 977b6d14, 3d4ab6e1, tests/test_preflight.py, tests/test_preflight_cdp.py, tests/test_browser_holder.py, tests/test_browser_cdp_cli.py, tests/test_filmed_scroll.py, tests/test_filmed_page_pointer.py, tests/test_browser_target.py, tests/test_session_scenarios.py, tests/test_notebook.py

## FWPFS1 · summary · 2026-12-14 22:28
Established: The bounded shot/1 file reports four independent axes, required delivery posture, level and first remedy. The ordinary browser path needs the original holder. Headless preflight never replaces refs, invokes judgment or reconciles the journal. The instrument refuses raw action payload fields and omits private selectors and errors.
Uncertain: Native desktop behavior, Wayland hardware, captured video and arbitrary business results were not measured. Private grants and durable native journals remain unassessed. Static policy cannot establish a future judgment or grant dispatch.
Decision: Hand off the command to the CLI integrator as advisory evidence only. No live desktop, device, account or paid service was used.
Refs: 1d100779, 977b6d14, a0d142de, 3d4ab6e1, docs/shot-preflight.md
