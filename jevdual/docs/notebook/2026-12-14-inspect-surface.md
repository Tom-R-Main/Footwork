# Read-only inspection of scoped browser and native surfaces

## FWSP1 · prediction · 2026-12-14 21:56
Question: Can one bounded observation distinguish nested and recycled targets without granting new input or revealing private content?
Hypothesis: Reading a pinned browser document in an isolated world and projecting scoped native accessibility evidence into a structural hierarchy can distinguish visible rows, containers and transient subtrees. An explicit cooperating renderer can supply the same bounded evidence without discovering a debugger.
Test: Exercise the live observation path on disposable local headless Chromium with nested same-origin and foreign frames, open and closed roots, repeated controls, clipped and recycled rows, menus, sheets and private markers. Use synthetic sessions and renderer and native transports to check binding, stale observations, truncation, malformed replies and refusal before or after authority changes. Check that no input or private content leaves the observer.
Predicts: The result identifies scope and ancestry for each visible target, changes with row reuse and transient dismissal, and withholds inaccessible or unproven content. Lost ownership, a replaced pin or window, an uncooperative renderer and bound violations fail closed or are explicitly incomplete, with no implicit retry or mutation.
Against: A stale or out-of-scope projection is returned as current, two distinct visible paths collapse, inaccessible or sensitive material appears in a receipt, or the observer needs arbitrary script input, new debug access or input dispatch.
Refs: python/jevdual/browser_session_holder.py, python/jevdual/browser_target.py, python/jevdual/session.py, docs/desktop-coordination.md

## FWSP2 · prediction · 2026-12-14 22:13
Question: Can a page connection be bound to the actual owned process independently of the catalogue and the configured port?
Hypothesis: The owned Chrome root exposes the accepted loopback connection to process-scoped socket inspection on this host. The exact local and remote pair can be verified after the handshake and before the first page RPC.
Test: Compare the real connection in the disposable Chromium test with a mismatched process and a synthetic missing or swapped socket. Also invalidate a same-URL document generation during collection and check that the projection is discarded.
Predicts: The original connection is accepted and the wrong process, unavailable socket proof or changed document is refused, without falling back to a catalogue-provided endpoint.
Against: The Chrome process does not expose the accepted socket, another process passes the same check, or a changed document still yields an observation.
Refs: python/jevdual/surface_inspect_browser.py, tests/test_surface_inspect_browser.py

## FWSU1 · update · 2026-12-14 22:18
Resolves: FWSP1 = held
Observed: The local Chromium fixture reached the same-origin and open-root targets, skipped the foreign and sandboxed contents, distinguished two visible rows, lost the old path after reuse and lost the transient branches on dismissal. Its input, scroll and mutation counters stayed unchanged during inspection. Synthetic window and socket cases rejected drift, private fields and a revoked claim. Inspection left a pending durable operation and session files unchanged.
Inferred: A content-free structural projection is useful for these scoped queries. It cannot distinguish unindexed records that occupy the same slot or tell whether an overlay obscures a control.
Next: Retain the development-only scope. A real headed window, native app and cooperating Electron application need their own qualification before a broader coverage claim.
Refs: 9b35fb50, cbf77443, tests/test_surface_inspect_browser.py::test_disposable_chromium_real_observation_and_recycled_slots, tests/test_surface_inspect.py::test_native_scoped_private_no_writes_and_fresh_transients, tests/test_surface_inspect.py::test_reference_electron_main_adapter_with_a_simulated_webcontents, tests/test_surface_inspect.py::test_durable_lock_is_respected_without_recovery_or_projection

## FWSU2 · update · 2026-12-14 22:18
Resolves: FWSP2 = held
Observed: The disposable Chrome root exposed the accepted TCP pair. Substituting the client process failed. Reversed, missing and wrong-port synthetic sockets failed too. Reloading the same URL after the fixed isolated read invalidated the projection even though the original page ID and URL survived.
Inferred: The local socket and loader checks add evidence that the catalogue and URL alone cannot supply. They sample identity at the observation boundaries and provide no later execution guarantee.
Next: Keep missing process or connection evidence fail-closed. Verify socket visibility on each additional host before claiming support there.
Refs: 766ff5a4, cbf77443, tests/test_surface_inspect_browser.py::test_only_the_server_half_on_the_exact_owned_socket_qualifies, tests/test_surface_inspect_browser.py::test_disposable_chromium_real_observation_and_recycled_slots

## FWSS1 · summary · 2026-12-14 22:18
Established: The inspect-surface parser and async command use existing custody, a zero-argument holder observation, typed window reads or an opt-in private renderer socket. Focused and neighboring offline suites passed with the disposable Chromium case. An offline wheel contained the exact observer sources and returned a typed refusal through the registration seam.
Uncertain: The browser development fixture substitutes the root lookup, client census and CUA window. Native SDK responses and Electron webContents are simulated. A real desktop, installed Electron app, other platforms, arbitrary web pages and action safety remain unqualified.
Decision: Hand the local commits to the integrating branch for top-level CLI registration. Keep these paths observation-only. No heldout run, external site, live desktop input or device operation was used.
Refs: cbf77443, docs/inspect-surface.md, tests/test_surface_inspect.py, tests/test_surface_inspect_browser.py, tests/test_browser_session_holder.py, tests/test_browser_target.py, tests/test_browser_contract.py, tests/test_session_scenarios.py, tests/test_coordination.py, tests/test_agent_cli.py
