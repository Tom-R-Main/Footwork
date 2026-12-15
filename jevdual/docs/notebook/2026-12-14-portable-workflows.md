# Portable performance and evidence integration

## FWPW1 · prediction · 2026-12-14 21:57
Question: Can the same session guard decisions provide useful per-step planning without granting future authority?
Hypothesis: An admission-only evaluation against the current observation and bound route, with per-axis unknowns for future or unsupported evidence, will distinguish the supported paths without mutating the app, session revision or desktop.
Test: CLI fixtures for owned browser, native tab, headless and Wayland, plus missing, ambiguous and future recipients. Change focus after planning and exercise the normal action route.
Predicts: Planning sends no input and never upgrades an unsupported route. A missing qualification or stale recipient prevents an optimistic ready result. Normal dispatch independently refuses drift.
Against: New authority or session state appears, a blocked step is green, or a stale action is dispatched.
Refs: python/jevdual/session.py, python/jevdual/browser_driver.py, tests/test_session_scenarios.py

## FWPW2 · prediction · 2026-12-14 21:57
Hypothesis: Matching only the named control and its geometry across observations, under a fixed monotonic deadline, will allow delayed results and transient animations without retrying the operation or waiting for unrelated motion.
Test: Simulated native and browser sessions with delayed state changes, changing bounds, ambiguous targets, a moving sibling and no result. Count submissions, observations and holds.
Predicts: A stable result resolves once and a hold starts after that observation. An absent result after dispatch remains uncertain. A pre-action timeout submits nothing.
Against: A duplicate input, early success, ignored recipient drift, a hold before evidence, or a wait extended by unrelated changes.
Refs: python/jevdual/session.py, tests/test_session_scenarios.py

## FWPW3 · prediction · 2026-12-14 21:57
Hypothesis: Take-scoped identifiers, monotonic host samples with explicit uncertainty and independent frame evidence can identify repeated actions without exposing user text or promoting a posted input to a captured or successful result.
Test: Produce fresh timeline fixtures and run the DemoGeek import and capture checks. Exercise repeated labels, interrupted legs, wrong video, ambiguous mapping, large clock uncertainty, missing samples, uncertain release and legacy inputs.
Predicts: Every eligible arrival binds once. Absent or inconsistent measurements fail or remain unassessed, legacy proof digests stay stable and the timeline contains no private marker.
Against: A row is joined twice, an unsupported observation gains a pass, a legacy proof changes, or a private marker crosses into the export.
Refs: docs/pointer-records.md, docs/rubric-verdict-ledger.md, DemoGeek app/src/proof_bundle.rs and app/direction/src/take_log.rs

## FWPW4 · prediction · 2026-12-14 21:57
Hypothesis: Keeping private setup outside the recorded session and pinning a grant to the current owned process, page, document and approved origin will exclude sign-in activity and stop later authority drift.
Test: Simulate an owned headful holder and exercise the isolated loopback browser fixture. Attempt input before grant, after a tab switch, after document replacement, after explicit withdrawal and after process loss. Check evidence for private markers.
Predicts: Only an unchanged, explicitly authorized workspace can receive input. No sign-in page, password or neighboring page is exported. A revoked binding cannot resume with stale state.
Against: An out-of-scope send, retained secret or private observation, or reuse of a revoked binding.
Refs: docs/desktop-coordination.md, python/jevdual/browser_session_holder.py

## FWPW5 · prediction · 2026-12-14 21:57
Hypothesis: Making the new performance and capability routes opt-in preserves legacy behavior while exposing the same contracts through the direct CLI and its structured interface.
Test: Exercise new commands, typed flags and structured envelopes with simulated sessions. Run the existing CLI, redaction and session suites, headless Chromium tests and resource checks.
Predicts: The opt-in profiles reach their selected consumer, refusal and uncertain exit semantics persist, and legacy invocations and public schemas remain interoperable.
Against: A new bypass of session ownership or privacy, a silent capability upgrade, a duplicate mutation or a broken existing invocation.
Refs: python/jevdual/cli.py, python/jevdual/agent_cli.py, docs/unified-cli.md

## FWPW6 · prediction · 2026-12-14 21:57
Hypothesis: A disposable app exposing the same stable control identifiers on Android and iOS will supply a reproducible mobile qualification target independent of existing accounts and shared desktop interactions.
Test: Build isolated scratch apps, attempt installation and qualification using only the assigned emulator or simulator and bound commands. Check screen readback before and after the authorized action and review app state after cancellation.
Predicts: Each available runtime exposes the scratch app and a fresh, single-action outcome. An unavailable runner remains explicitly unqualified.
Against: A claimed pass without device readback, an effect in another app, lost custody, or incompatible identifier semantics on a working runtime.
Refs: docs/notebook/2026-12-14-mobile-scratch.md, python/jevdual/mobile/

## FWPWU1 · update · 2026-12-14 22:24
Resolves: FWPW5 = failed
Observed: The first integrated CLI run failed four cases in tests/test_start_single_navigation.py. The parser rejected the inputs before launch but changed two established diagnostics for coordinate length. The other 632 tests passed in that run.
Inferred: The error string belongs to the filmed-start compatibility contract.
Next: Restore the existing errors for wrong lengths and retain new refusals for nonfinite coordinates.

## FWPW7 · prediction · 2026-12-14 22:24
Revises: FWPW5
Hypothesis: Distinguishing length errors from nonfinite values will preserve legacy errors without weakening geometry admission or changing the opt-in boundaries.
Test: Repeat the session and single-navigation matrix and exercise opt-in wait, profile, protection and new command discovery tests.
Predicts: Legacy strings match, no invalid geometry causes launch, and the new commands remain available with no default profile change.
Against: A legacy failure, a nonfinite target reaching a driver, a missing command or a default route change.

## FWPW8 · prediction · 2026-12-14 22:32
Hypothesis: A quick iOS swipe can return before inertial animation ends. A short settling interval charged against an explicit wait budget can avoid a transiently incomplete first read without consuming a second permission or discarding evidence of foreground drift.
Test: In tests/test_session_scenarios.py model a swipe with an incomplete accessibility tree during motion, a persistent incomplete tree, a short budget and a changed panel. Check the current failure first. Then use a new iOS scratch session with an inertial swipe over inert rows.
Predicts: One send and a settled displacement from at least two matching anchors in the transient case. Incomplete or changed observations stay unknown. No input is retried.
Against: A false confirmation, a second send, a budget extension or production evidence still insufficient on the fresh trial.
Refs: docs/mobile.md, tests/test_session_scenarios.py, python/jevdual/mobile/__init__.py

## FWPW9 · prediction · 2026-12-14 22:32
Hypothesis: Carrying the browser and native guarded typing result through session persistence will keep a partial write uncertain even when a trimmed field preview agrees. Separated private setup and early refusal can keep private input out of recorded sessions.
Test: Exercise the public session with generated exact, partial, interrupted and unknown receipts, missing or wrong target and contradictory values, secret input and profiled selection. Repeat installed browser and legacy compatibility tests.
Predicts: Confirmations require matching identity and complete evidence. The session never automatically resends or reports partial as exact. Pre-dispatch refusals send no text.
Against: A preview upgrades an uncertain write, any secret enters filmed evidence, a duplicate insertion, or a profiled failure exits as successful.
Refs: docs/filmed-typing.md, python/jevdual/session.py, python/jevdual/typed_input.py

## FWPWU2 · update · 2026-12-14 22:35
Resolves: FWPW6 = held
Observed: Fresh app runs on Android Emulator API 36 and iOS Simulator 27.2 confirmed the filter, exact edit, save and two bounded gestures. A downward contact over a child was refused. Both cancelled sessions rejected look. The simulator swipe scenario first failed with an incomplete tree. The explicit wait in 83548827 allowed a fresh displacement measurement, while a changed panel and truncated tree stayed uncertain. The mobile and mobile-scenario suite passed 215 tests after restoring the existing post-cancellation readback rule.
Inferred: This establishes scoped accessibility readback for the two disposable builds. There is no video or general mobile app claim.
Next: Preserve uncertain development receipts as such. Evaluate film independently.
Refs: results/mobile-scratch-20261214/, fef2d158, 83548827

## FWPWU3 · update · 2026-12-14 22:35
Resolves: FWPW8 = held
Observed: The inertial read scenario reproduced an incomplete first tree in two cases before the change. With the pause taken out of the original time budget, the final simulator swipe moved five anchors by 385 points. Persistent truncation, changed bounds and insufficient time stayed unknown in tests.
Next: Keep contact intent distinct from measured displacement and independently decoded video.
Refs: tests/test_session_scenarios.py, results/mobile-scratch-20261214/summary.json, 83548827

## FWPWU4 · update · 2026-12-14 22:41
Resolves: FWPW1 = held
Observed: Tests in tests/test_preflight.py and tests/test_preflight_cdp.py exercised both the structured command and a disposable pinned browser. The holder retained its original reference and session bytes. A changed surface stayed blocked and dispatch kept its own guards.
Next: Include the preflight output alongside the two recorded workflow attempts.
Refs: 3d4ab6e1, docs/shot-preflight.md

## FWPWU5 · update · 2026-12-14 22:41
Resolves: FWPW2 = held
Observed: tests/test_portable_waits.py covered a delayed result, multiple matches, stable geometry, inline readback, timeout and an unresponsive baseline. The action scenario showed one send with a later observation and hold. Preexisting results and readiness timeouts sent nothing.
Next: Export observation and hold times on the action clock.

## FWPWU6 · update · 2026-12-14 22:41
Resolves: FWPW4 = held
Observed: Disposable Chromium and simulated ownership covered stale tabs, withdrawal, document replacement and scope loss. The integrated session checks the holder and private binding after ownership before an explicit pointer action. No live credentials or external recorder were involved.
Next: Preserve the one-workspace boundary and the requirement for an operator to stop recording.
Refs: 8c139918, 4d37ab8e, docs/private-browser.md

## FWPWU7 · update · 2026-12-14 22:41
Resolves: FWPW7 = held
Observed: The combined CLI and session matrix passed 1269 cases with disposable Chromium enabled, including the restored argument diagnostics and all seven added commands in schema discovery. The first browser test double lacked a persistent page pin and was correctly rejected by coordination. The corrected fixture supplies a test identity.
Next: Include timeline discovery and resource synchronization in the final sweep.

## FWPWU8 · update · 2026-12-14 22:41
Resolves: FWPW9 = held
Observed: The same run covered the exact field verifier, delivery loss, interruption and identity mismatch, and the public command retained its takeover latch on cancellation. A matching preview without a matching producer stayed unverifiable and private placeholders were refused. The native bridge has separate fixture coverage.
Next: Confirm time and geometry handling with the cross-repository consumer.
Refs: tests/test_paced_receipts.py, tests/test_typed_input_browser.py, docs/filmed-typing.md

## FWPWU9 · update · 2026-12-14 22:48
Observed: The first integrated timeline run found schema drift. Fifteen native burst assertions rejected a new timing key on sessions that did not request a timeline. The profile suite also found two different dwell representations on the same gesture. An earlier synthetic late-post fixture placed its return time in the future and the host interval check correctly refused it.
Inferred: Absolute host bounds belong to the take. They should not change the preexisting burst record or make the trace disagree with its matching session gesture.
Next: Keep first-burst times in the active action and write identical dwell records in both projections. Repeat this integration matrix before resolving FWPW3.
Refs: tests/test_native_typing.py, tests/test_motion_profiles.py, tests/test_take_events.py

## FWPW10 · prediction · 2026-12-14 22:51
Hypothesis: A local, disposable browser and a window-scoped native recorder can demonstrate the complete producer-to-consumer route without recording the operator's desktop, a different application or a secret field.
Test: Use the Harbor and Folio engineering fixtures under isolated owned Chrome profiles with an explicit desktop reservation, single-window capture, scoped preflight and fresh result checks. Record the raw take and the redacted ledger in private directories, stop before leaving the fixture, then check a media-bound import. Exercise unsafe scope and contradictory binding in simulations.
Predicts: Filter and panel operations are measured on the application, independent of the timeline and capture checks. Missing captures and incomplete gestures remain visible and unverified.
Against: Unrelated pixels enter a take, more than one action is sent for a step, results depend on a controller acknowledgment, or an incomplete recording is silently promoted.
Refs: evals/film_battery/, evals/film_recorder/, docs/shot-preflight.md

## FWPW11 · prediction · 2026-12-14 22:51
Hypothesis: A small allowlisted export and the original media, capture and frame SHA-256 bindings will keep raw session text out of the editor while rejecting stale evidence.
Test: Attempt a normal export and test malformed or missing records, different media and frame bytes, swapped windows, unclosed or repeated sessions, secret-bearing actions, stale geometry and incomplete telemetry. Compare the event times with the posts and independently measured frames. Check the existing consumer against the new sidecars and legacy fixtures.
Predicts: The binding matches exactly the sanitized bytes it covers. Neither the public artifact nor the report requires field contents, page text, screenshots or credentials.
Against: A raw string appears in an exported field, contradictory bytes verify, or a purported capture is inferred from the input log alone.
Refs: python/jevdual/take_events.py, tests/test_take_events.py

## FWPW12 · prediction · 2026-12-14 23:02
Hypothesis: Exposing the bound export on the real command router and using the same four private files on the Rust side will reveal mismatches which shape-only mocks missed. An empty gesture file has no valid interpretation under the existing consumer.
Test: Run the actual export using disposable CLI fixtures, including a receipt, drag, no movement, stale and contradictory joins. Test digest, origin, dispatch, coverage and non-unit host ticks on the consumer. Use the pinned decoder with verified media and controlled cursor pixels. Check existing imports with no sidecars.
Predicts: A real compatible proof is readable. A missing or contradictory join and a take without pointer records cannot silently pass. Only a measured hotspot can independently establish arrival on film. An interrupted release remains unassessed.
Against: Adding the timeline breaks the old three-member proof, or a changed record or blank video yields a verified take.
Refs: tests/test_take_export.py, tests/test_take_events.py, docs/take-export.md

## FWPW13 · prediction · 2026-12-14 23:02
Hypothesis: The integrated CLI can publish the Linux dev qualifier, the measured browser click interval and the actual profile parameters without changing the named profiles' opt-in boundaries.
Test: Run public command discovery and simulated browser acknowledgments including no press and an interrupted press. Measure the emitted scroll and typing plans against profile metadata. Exercise the qualifier without a real host.
Predicts: Only a known press is reported with its timing interval. Unsupported environments return structured evidence without posting. The documented pacing matches actual input.
Against: A missing receipt looks like a press, a tool posts during inspection, or the same profile describes timing it does not use.
Refs: python/jevdual/browser_driver.py, python/jevdual/linux_dev_qualify.py, python/jevdual/performance.py

## FWPWU10 · update · 2026-12-14 23:16
Observed: The first shared fixture showed that the export dropped FITTS and dotted planner identifiers while the planner emitted the full list of possible arcs as tried. The Linux qualifier's synchronous parser function could not be awaited by the application router.
Inferred: A producer-only shape check cannot tell whether the editor can reconstruct settings or whether a command registered in a standalone parser runs end to end.
Next: Retain the narrowly typed planner metadata and actual attempted prefix, compare exact emitted bytes across languages and keep the installed router async. The updated public command and exporter suites passed.
Refs: fd1a50c3, tests/contract/test_recorded_take.py, tests/test_take_events.py

## FWPW14 · prediction · 2026-12-14 23:16
Hypothesis: A repeatable one-move starting mark before preflight and recording lets the scratch fixture start from the same on-screen location without changing application state or adding an unbound gesture to the camera ledger.
Test: Exercise an exact disposable scene and reservation under a simulated pointer. Reject untrusted sessions, changed window/URL, lost ownership, wrong or missing readback and repeat placement. Use the same position on the two locally approved engineering fixtures.
Predicts: One off-camera move is recorded separately, before the timeline. After any uncertainty the session cannot produce a take. Captured actions have no startup gesture.
Against: The mark is placed in an unverified or private window, mutates the fixture or silently loses evidence of an attempted move.
Refs: evals/film_recorder/scope.py, python/jevdual/filmed.py, python/jevdual/take_events.py

## FWPWU11 · update · 2026-12-14 23:17
Observed: The shared fixture passed the Rust structural, timing and substitution checks. The first controlled RGB run found the correct arrival and G8 lag but rejected dwell. G5 adds the two localization uncertainty radii to measured drift. Giving every sample an arbitrary 1 px radius makes even a stationary 2 px/pt cursor fail.
Inferred: The uncertainty needs evidence. The decoder already tests a specific reference arrow in H.264 at 1x and 2x. Those examples do not bound all window fits, backgrounds or pointer shapes.
Next: Check an independently specified conservative localization envelope and retain a refusal for unqualified fits. Preserve the original dwell threshold.
Refs: d1c793a7, tests/contract/test_recorded_take.py, DemoGeek verify-media cursor tests

## FWPW15 · prediction · 2026-12-14 23:17
Hypothesis: The existing native arrow detector at explicitly exercised window scales has at most 0.20 pixel radial error on a controlled, stationary high-contrast reference cursor and can reject absent and displaced cursors.
Test: Use the existing detector's real H.264 round trip at 1 and 2 px/pt, plus independent fractional fits at 1.2 and 1.5 px/pt on known generated poses. Run the full pinned video and frame verifier with a two-second synthetic clip and contrast its claims with a shifted and absent cursor. Report unknown for uncovered scale and template conditions and test stale identity and digest cases independently.
Predicts: Each supported scale stays within 0.20 px for the registered stationary reference positions. The active receipt and app proof never supply the decoded samples. G5 retains the 0.5 pt cap and G8 retains the one-frame cap.
Against: A centered reference clip cannot produce a measured arrival, a held pose exceeds the assumed bound, or a missing, shifted or unsuitable template verifies the take.
Refs: tests/contract/recorded-take-v1.json, DemoGeek verify-media and proof_bundle/recording

## FWPWU12 · update · 2026-12-14 23:27
Resolves: FWPW14 = failed
Observed: The first Harbor legacy rehearsal opened the scoped Chrome window, passed the scene and button checks and wrote setup_pending at (922,720). It then refused the starting mark without recording, saving a confirmed endpoint or opening a take. The holder, owned Chrome, scratch directory and reservation were all released. The combined error code hides whether the post failed, the pointer read was stale or the scene changed.
Inferred: The synchronous simulated poster does not represent Quartz when its call returns before delivery. The guard correctly prevented continuing an uncertain take.
Next: Exercise a delayed and a displaced pointer in the real routed session scenario. Keep the first attempt in the denominator. Add a closed diagnostic for each stage.
Refs: 30d9f0e8, 08ec0d32, evals/film_recorder/mark.py, tests/test_pointer_delivery.py

## FWPW16 · prediction · 2026-12-14 23:27
Hypothesis: A single off-camera move may initially read as the exact old position before the new position arrives. One bounded acknowledgement can handle this without permitting arbitrary motion or retrying input.
Test: Run the real rehearsal router with a delayed point, an unexpected intermediate point, no delivery, and a failed readback. Require confirmation inside the ordinary motion gap and one post only. Test the correction on a new isolated Harbor legacy session after the failing scenario. Retain the original study failure.
Predicts: Delayed exact acknowledgement admits only the expected point, all contradictory samples or timeouts end the take, and a new rehearsal either crosses the mark or records a precise privacy-safe reason.
Against: A second post occurs, an unconfirmed point is used for a subsequent take or any private input appears in diagnostic output.
Refs: tests/test_session_scenarios.py, tests/test_film_take.py, python/jevdual/drag.py

## FWPWU13 · update · 2026-12-14 23:30
Resolves: FWPW16 = held
Observed: Before the correction the routed queued case gave starting_mark_refused. The queued and four negative cases now distinguish delay, displacement, no movement, missing read and concurrent input with one post. Harbor recovery acknowledged (922,720) and passed preflight. Its helper exited unsuccessfully in the record stage before the first command. No media survived and all four cleanup checks passed.
Inferred: A bounded read is sufficient for this sample. The recorder close path can obscure the initiating error.
Next: Separate launch/protocol diagnosis from desktop work. Do not infer a failed permission check from a process exit alone.
Refs: 82dcae23, tests/test_session_scenarios.py, evals/film_recorder/protocol.py

## FWPW17 · prediction · 2026-12-14 23:30
Hypothesis: The native helper invoked from Python has an untested startup, protocol or build constraint. A clean non-capture status and EOF probe can distinguish launch failures from prepare and start failures. A secondary exit error should never erase the primary diagnostic.
Test: Call status and close with a new empty local job directory and the same executable, arguments and minimal environment. Inspect only local helper diagnostics. Confirm the wire shape from producer definitions, simulate primary and close faults through the session harness, and verify the correction before the next fresh Harbor case.
Predicts: Privacy-safe stage codes identify the failed boundary. A clean launch emits a protocol status and exits successfully without opening a stream. The corrected live path can reach a registered action or report an independent refusal.
Against: The status probe starts a recording, an unverifiable operation is accepted, a diagnostic includes private payloads, or more than one click is issued.
Refs: evals/film_recorder/__init__.py, evals/film_recorder/protocol.py, tests/test_film_take.py

## FWPWU14 · update · 2026-12-14 23:36
Resolves: FWPW17 = held
Observed: Idle status and an absent-target prepare returned the expected protocol replies, no files, and successful shutdown. Two routed faults demonstrated loss of the original refusal on exit. After preserving both codes, a new Harbor legacy rehearsal selected Open, verified the result, returned all resources and bound a 119-frame silent take. The earlier helper's primary failure remains unknown.
Inferred: Startup is available. The native 1200 by 887 point window is not an exact tested detector fit. The first decoder report bound the clock, files and one confirmed receipt but had no cursor measurements. Its lack of a sample says nothing about the actual recorded cursor pixels.
Next: Evaluate the window fit and the native pointer appearance without replaying input. Preserve the first-attempt and recovery evidence separately.
Refs: ec601b1b, docs/experiments/film-filter-local-v1.md, tests/test_session_scenarios.py

## FWPW18 · prediction · 2026-12-14 23:36
Hypothesis: The integrated editor should be able to use a fractional window fit and the system pointing hand as well as the arrow. A scale verified against independent reference positions and an observed system cursor shape can supply decoded evidence without trusting a controller position as truth.
Test: Inspect only the approved window recording and system cursor templates. Check a range of exact fractional fits, contrast and subpixel phases with the real decoder before accepting a localization bound. Include blank footage, a shifted target, unrelated marks and a shape transition. Use only the measured pixels for dwell and arrival. Preserve the existing clock, spatial and lag limits. Recheck the original media and remaining planned cases. Verify that registering the operator proof and reopening it bind both new members.
Predicts: A detector with evidence at the actual fit and shape can recover a visible cursor, or report a specific unassessed condition. Blank, ambiguous, mismatched or shifted frames cannot become proof by matching a hint alone. Mutating either stored timeline member fails verification.
Against: An undocumented scale assumption, a false acceptance of a negative control, an error larger than the claimed bound, any new threshold selected from the live take or the lost integrity of a stored member.
Refs: docs/experiments/film-filter-local-v1.md, tests/contract/test_recorded_take.py, DemoGeek verify-media and project tests

## FWPW19 · prediction · 2026-12-14 23:41
Hypothesis: The legacy center of a padded button can cover its caption for the whole result. Reading visible text bounds in the held tab's isolated world can identify a clear interior point on a simple button without reducing the existing targeting guarantees.
Test: Reproduce a hand over a centered label through the simulated session. Check label bounds and selected points with an isolated headless Chromium fixture including a moved target, nested glyphs, a covered alternative, a small button and a private session. Compare preflight and dispatch, and inspect the independently decoded natural filter takes. Keep the center reference for controls without a qualified alternative.
Predicts: Legacy is unchanged. An admitted natural button with generous padding has an under-pointer exact hit and a clear caption. No element ID, label, text, grant or arbitrary target comes back from the additional geometry read. A post-movement mismatch blocks input.
Against: A click is sent to a neighbor, a label is still covered on the padded fixture, a stale alternate point is used, a secret enters telemetry or preflight predicts a different destination.
Refs: python/jevdual/browser_driver.py, python/jevdual/preflight.py, evals/film_battery/style.css

## FWPW20 · prediction · 2026-12-14 23:41
Hypothesis: A short, fixed sequence of independent rehearsals can use one operator notice without sharing a session, overriding consent or inadvertently driving a surviving window.
Test: Simulate cancellation, interruption, a failed starting mark, orphaned cleanup, a failed export and four clean first attempts. Only enter the next child after the preceding child exited and verified cleanup. Use the fixed natural order from the registered study with a fresh interpreter, output, Chrome and reservation for each.
Predicts: Exactly one notice before any input and one handback afterwards. No subsequent window after any refusal or unknown cleanup. The individual case reports remain separate.
Against: A switch allows a public caller to suppress the notice, an unclean child is followed by another take, or unrequested input/recording occurs.
Refs: evals/film_take/__main__.py, docs/experiments/film-filter-local-v1.md

## FWPWU15 · update · 2026-12-14 23:53
Resolves: FWPW19 = failed
Observed: The padded-button scenario and isolated Chromium checks passed. The first natural Harbor attempt stopped at preflight with target_unlocated before recording or clicking. The sequence stopped after this case, removed the fresh browser and holder and returned the desktop. No natural caption is yet qualified.
Inferred: The single refusal can be emitted by the original locator, the new probe, or the exact landing test. The simulated geometry adapter does not establish the live CUA response shape.
Next: Separate these failure boundaries, exercise the real holder read and recheck the registered cases only after a demonstrated correction.
Refs: fde4ba6d, 6bfd8526, tests/test_caption.py, docs/experiments/film-filter-local-v1.md

## FWPW21 · prediction · 2026-12-14 23:53
Hypothesis: The live held browser returns a different locator or scene binding than the synthetic caption peer. A stage-specific, closed refusal code and a real held page will localize the discrepancy without returning any raw payload.
Test: Reproduce the lost reason with a simulated Mac command, examine the real CUA and CDP contracts, and run the holder against the approved local fixtures in an isolated desktop where available. Check identity changes, document drift, zoom, obscuring elements and exact point refusal. After correction rerun the remaining natural cases with fresh owned profiles and assess only their recorded window.
Predicts: A failed preflight names the boundary, delivers no input and leaks no page data. A passing one reacquires that button at the same interior point before sending. Real footage can independently test the caption clearance.
Against: A mismatch triggers a fallback after movement, raw URLs, text or exceptions appear in reports, or the landing is outside the verified button.
Refs: python/jevdual/caption.py, python/jevdual/browser_session_holder.py, python/jevdual/preflight.py, tests/test_session_scenarios.py

## FWPW22 · prediction · 2026-12-14 23:53
Hypothesis: Only the existing combined panel fixture can opt into a bounded multi-step take. An explicit journey flag can reuse the single-window lifecycle, observer, typed-input checks and export without extending which pages a recorder may see.
Test: Exercise the public harness against synthetic peers on both layouts, including incompatible options and interruption. If those hold, run the separately registered engineering checks on scratch-only inputs with the same preflight and local checks, and inspect the produced exports.
Predicts: Each registered action runs at most once, with independent field and result checks. Legacy, wrong scenario or a scope mismatch is refused. Only fully observed outcomes proceed to export.
Against: Broadening recorder scope, inferring a press from a focus change, repeating input or dropping any incomplete dispatch to obtain a complete result.
Refs: evals/film_take/__main__.py, evals/film_take/host.py, evals/film_recorder/scope.py, evals/film_battery/catalog.py

## FWPW23 · prediction · 2026-12-14 23:57
Hypothesis: A disposable Linux window can resize between the first fixture render and the persistent holder's initial observation. Preflight can diagnose a real held button on the settled current screen even when this invalidates a scored first frame.
Test: Keep the panel control's initial_shift refusal (observed at 4cfe769e before wheel dispatch). Add a separate read-only visible-filter check of Open. Record a closed list of startup event categories, require no change over the probe, no posted input or receipt, reservation release and holder shutdown. Never qualify a shifted panel as a baseline.
Predicts: The independent probe determines which geometry check is supported without replaying any action. Public diagnostics exclude page content, profile paths and URLs. A resize is distinguishable from an app action.
Against: The probe moves the cursor or changes application state, a non-resize app event is discarded as startup noise or the original baseline is silently replaced.
Refs: scripts/linux/portable_input.py, scripts/linux/portable_browser.sh, tests/test_portable_linux_input.py

## FWPWU16 · update · 2026-12-14 23:58
Resolves: FWPW23 = inconclusive
Observed: The held Ubuntu Chromium control at 403e6921 passed the click preflight. The original screen, journal and pointer were unchanged. No startup event was observed in that fresh process. The earlier profile's source did not record which event caused the initial shift. Both sessions released their holders and reservations.
Inferred: The Linux holder accepts the real geometry check. A startup resize is plausible but not established. A macOS-specific cause or a transient state remains possible.
Next: Repeat the geometry read only on the approved Mac fixture and separate process, focus, document, zoom and rectangle failures before another recording.
Refs: 4cfe769e, 403e6921, tests/test_portable_linux_input.py

## FWPW24 · prediction · 2026-12-14 23:58
Hypothesis: A no-recording local preflight can isolate the Mac-specific geometry discrepancy without dispatching a click or opening the recorder. The first operation may encounter a visible tab whose content does not yet have keyboard focus.
Test: Distinguish a changed renderer process, focus, scale, read exception and text-box mismatch with a fixed vocabulary. Exercise a preflight-only route through the simulated CLI, prove no take begins and validate an unchanged fixture after the probe. Use one fresh Harbor window with the original starting mark if the desktop is available. Apply the same stop and cleanup rules as a regular take.
Predicts: Preflight either passes or names a bounded geometry failure. Any refused or cancelled readiness check yields no recording, proof bundle, form input or click. The desktop is handed back.
Against: A blocked probe becomes a send, affects the app, or exports a take. A private value appears in a diagnostic.
Refs: evals/film_take/__main__.py, evals/film_take/workflow.py, tests/test_film_take.py, tests/test_caption.py

## FWPWU17 · update · 2026-12-15 00:02
Resolves: FWPW24 = held
Observed: The first no-recorder Mac check returned caption_focus on Harbor. Chrome and the window were foreground, the starting position was verified and the isolated document reported hasFocus false. No click, typing or recorder request ran. All four cleanup flags were true. No scratch process or reservation survived.
Inferred: The browser window's focus and keyboard focus in its visible web content are separate. The Linux document had focus at preflight. Synthetic button dispatch does not guarantee that a subsequent wheel or key targets the web content.
Next: Explicitly prepare the bound web area once off camera and retain the independent in-document check. No focus change inside public preflight.
Refs: c2e88dc6, docs/notebook/2026-11-12-filmed-page-pointer.md, python/jevdual/filmed_scroll.py

## FWPW25 · prediction · 2026-12-15 00:02
Hypothesis: In a newly owned Chrome window, a single off-camera AXFocused request on the unique URL-matched web area can hand the keyboard from browser chrome to the web content before the starting mark. This should satisfy the unchanged isolated-world focus guard without a click, text insertion or synthetic focus emulation.
Test: Reproduce caption_focus through the simulated Mac path. Exercise missing, ambiguous, stale and non-settable web areas, cancellation and lost focus acknowledgments. Under the existing exclusive reservation, admit only the disposable single-window fixture at its original revision before the first mark. Journal the request before sending and require the retained window and an independent fresh content focus check. Use a fresh Mac probe first. No fallback or second focus request after a send.
Predicts: The verified focus precedes the starting mark. The original button passes the content-focus check. Any unmeasured change, scene loss or acknowledgment failure ends preparation and prevents a take.
Against: Focus changes on a different page, the keyboard enters a field, any action is repeated, or the preflight starts changing focus on its own.
Refs: evals/film_recorder/mark.py, evals/film_recorder/scope.py, tests/test_session_scenarios.py

## FWPWU18 · update · 2026-12-15 00:05
Resolves: FWPW25 = held
Observed: The simulated address-bar case failed before the change. Seven document states now pass their expected outcomes, including no second focus request after a denied or lost acknowledgment. At 5070aeac the fresh Harbor check recorded one off-camera web-area focus request, a focused element match, one confirmed mark and a successful isolated button preflight. No action, capture or export. The holder, browser, scratch area and reservation were released.
Inferred: Frontmost Chrome alone was insufficient. Off-camera focus on the exact registered page resolved the independent content-focus refusal. Public shot preflight remains read-only. This does not yet establish delivery, naturalness or video alignment.
Next: Resume the four registered natural filter rehearsals on this source revision, keeping the first failure in the denominator.
Refs: 5070aeac, c2e88dc6, tests/test_session_scenarios.py, tests/test_film_recorder.py

## FWPWU19 · update · 2026-12-15 00:08
Resolves: FWPW20 = held
Observed: At 5070aeac one parent notice preceded four independent scratch sessions. Both visible cases and the Harbor panel passed application, export and cleanup checks. In the Folio panel the six measured wheel increments reached the correct offset, then the click was refused after the pointer arrived because a second Python client was connected to DevTools. No filter effect occurred. The sequence stopped, gave the desktop back and left no matching process, reservation or scratch profile.
Inferred: Sequencing, fresh profiles and cleanup held. The public static checks did not establish that the live recorder is transparent to the single-client guard. The first three exports yielded four decoded arrivals with zero measured frame lag.
Next: Reproduce the conflict between the capture observer and the holder without relaxing the secondary-client rule.
Refs: 6bfd8526, 5070aeac, docs/experiments/film-filter-local-v1.md, tests/test_film_series.py

## FWPW26 · prediction · 2026-12-15 00:08
Hypothesis: The recorder watchdog's short /json/list connection from outside the holder can overlap a guarded send. It then looks exactly like a second DevTools client. The logged process type and timing support this mechanism but do not establish the past process identity.
Test: Force the same overlap with simulated Mac rehearsal and an independent holder scan. Give the sole live holder a fixed read-only exclusive-page check on its own configured catalog. Check an exact target and URL match without exposing either in the RPC. Verify fresh checks while its operation lock is held, extra pages, stale browser or holder, malformed payload, timeouts, private bindings, and refusal of unrelated clients. Recheck the interrupted Folio case only in a fresh profile after correction.
Predicts: The recorder makes no direct DevTools connections while a holder exists. The control has no navigation, target selection, input or mutation capability, never resets the holder timeout and still stops a mismatched recording. The new Folio case can reach a guarded selection or surface a separate refusal.
Against: Exempting any other PID, holding the observer behind the action it watches, admitting a missing or reordered response, or silently repeating any prior dispatch.
Refs: evals/film_recorder/scope.py, python/jevdual/browser_session_holder.py, tests/test_session_scenarios.py, tests/test_browser_session_holder.py

## FWPWU20 · update · 2026-12-15 00:14
Resolves: FWPW26 = held
Observed: The interleaved simulation reproduced the guard refusal on an observer GET. At b93ecbc4 an independent unowned client still blocked the simulated send and an extra page stopped the watch. The real fresh Folio panel completed one wheel action and one selection, returned all resources, and verified two arrivals against decoded frames at zero measured lag.
Inferred: The holder can serve the bounded observation safely outside the operation queue. A separate scan lock excludes internal catalog reads as proof of a connected driver. This demonstrates a mechanism and a clean recovery without establishing who held the original conflicting socket.
Next: Keep the failed first attempt in the scheduled battery and use the new observer with the original operator recorder.
Refs: b93ecbc4, tests/test_observer_binding.py, tests/test_session_scenarios.py, docs/experiments/film-filter-local-v1.md

## FWPWU21 · update · 2026-12-15 00:14
Resolves: FWPW13 = held
Observed: The integrated command router distinguishes a known press from a returned click without timing. Tests exercised the qualifier without a Linux host. The original profile metadata used independent unused wheel step sizes and delays. At d209973c the start schema reports the relative wheel increments, minimum intervals and exact grapheme schedules that both adapters read. Legacy exposes neither named schedule. The integrated motion, phrase, wheel, public CLI and wait regression tests passed.
Inferred: Pacing metadata is now descriptive of the actual planner inputs. Delivery time can exceed a planned pause. A controller return still does not establish a visible press.
Next: Keep these settings opt-in pending the preregistered viewer comparison.
Refs: d209973c, fd1a50c3, tests/test_motion_profiles.py, docs/motion-profiles.md

## FWPW27 · prediction · 2026-12-15 00:14
Hypothesis: A bounded projection of the completed rehearsal evidence can recount all first attempts and distinguish operator verification, measured alignment and local application state without carrying raw media, session, title or UI values into results.
Test: Check the recorded envelopes and all six source digests in each successful private export. Enumerate every case and failed predecessor, separately mark the two unrecorded setup checks and compare Harbor setup fingerprints. Require complete independent evidence before any case is called successful. Exercise missing imports, impossible counts, digest mutation and record privacy.
Predicts: The first-attempt count remains two of five even with successful later takes. Technical alignment and application success cannot become a human preference, keyboard event, physical press or external verdict.
Against: A failed attempt disappears, a changed digest counts, a complete take needs a raw trace in the run directory, or one of the descriptive diagnostics changes the registered decision.
Refs: docs/experiments/film-filter-local-v1.md, evals/film_take/, scripts/redact_results.py

## FWPW28 · prediction · 2026-12-15 00:14
Hypothesis: The real operator recorder can supply its own immutable operation journal and original filenames for the same narrowly authorized single-window journey. The pinned DemoGeek import should accept the exact journal and Footwork sidecars together and fail after an independent member changes.
Test: Check the recorder peer and routing under simulated ownership and faults. Verify source hashes at export and consumer import, preserve original names and binary identity, and exercise the real installed pinned verifier in an isolated scratch project with local recording evidence when available. Require exact scope before any input, no recorder fallback and no operation journal reconstruction.
Predicts: Only a complete genuine operation can be registered. Standalone direct captures remain readable as technical evidence, unsupported registration fails closed, and an interrupted or contradicted take is never silently promoted.
Against: A mismatched member, missing activity, conflicting output name or unfinished journal is accepted. A different window or microphone is recorded. An invalid operator recording authorizes fallback or a repeated command.
Refs: evals/film_recorder/OPERATOR.md, evals/film_take/JOURNEY.md, python/jevdual/take_export.py, DemoGeek app/src/mission/operator_take.rs

## FWPWU22 · update · 2026-12-15 00:24
Observed: The first Harbor operator journey at 29e1c077 delivered Orders, a 400 CSS pixel panel movement, Closed and Projects. The Name focus click was dispatched with a suspected-noop receipt and positive focused observation. Its last two preflight plans refer to field 7. The new observation refers to field 1 with the same semantics and no backend node. Trail refused field_changed before the first insertion. The original operation journal reports a confirmed client EOF stop. The holder, profile, reservation and browser were released. No successful export or accepted marker exists.
Inferred: A semantic index can change when focus changes. The retained evidence cannot distinguish reordering from replacement. Dropping the equality check would allow a different recipient. Keep this first-attempt failure in the denominator.
Next: FWPW29. Check independently measured DOM identity and the document generation even across a fresh focus observation.
Refs: 29e1c077, evals/film_take/journey.py Trail.bind_form, docs/experiments/film-journey-local-v1.md

## FWPW29 · prediction · 2026-12-15 00:24
Hypothesis: A bounded read on the held browser can join a CUA field ref to the same visible, labelled text control in an isolated main-frame world before and after focus. Node and document identity can remain stable when the numeric menu reference changes.
Test: Reproduce a focus-driven reference change in the simulated Mac first. Check the holder and isolated reader with real disposable Chromium for a focused field, a replacement, an obscured field, a fresh loader, ambiguous fields and secret controls. Check name, document, frame, geometry and recipient evidence across fresh observations. Then attempt a new approved local Harbor journey from a fresh setup if those checks support it.
Predicts: A verified node and document can survive the change. Replacement, an unavailable previous identity, an overlay, a changed loader or conflicting identities never authorize insertion. No recorded field value leaves the browser via the identity reader. A new run either reaches verified typing or identifies a separate boundary without replay.
Against: Accepting a weaker label-only match, authorizing a different page or field, granting new input authority, exposing field values or repeating a prior operation.
Refs: FWPWU22, tests/test_session_scenarios.py, python/jevdual/browser_session_holder.py, python/jevdual/effectors/typed_input.py, evals/film_take/journey.py

## FWPWU23 · update · 2026-12-15 00:31
Observed: The changed-number scenario failed at the same focus readback before a8b19d9e. It now passes with independent node and document identity, refusing missing evidence, a different loader and a replaced field. Disposable Chromium rejected covered, sensitive or replaced controls. The second fresh Harbor operator attempt stopped at Orders with pointer_moved_idle, no dispatch and zero fixture events. The browser, holder, scratch directory and desktop reservation were released.
Inferred: The pointer continuity guard worked as intended. The new field reader was never exercised in this attempt. A user or some other process may have moved the pointer. This observation cannot establish which.
Next: Exercise the complete shared journey in a detached guest, then only consider fresh Mac input after a quiet period and the normal cancellable notice. Keep the earlier refusal, do not change any continuity threshold, and do not reuse the interrupted session.
Refs: a8b19d9e, tests/test_session_scenarios.py, tests/test_film_field_identity.py, docs/experiments/film-journey-local-v1.md

## FWPW30 · prediction · 2026-12-15 00:31
Hypothesis: The same registered multi-step script can qualify interactions in a detached Ubuntu guest using production browser and X11 routes, independent of access to the Mac pointer.
Test: Bind the pre-existing isolated browser launcher and its checks to the shared journey. Exercise the wrapper offline with incomplete and successful evidence. Run the two registered layouts from a named revision in the guest. Require fresh plans, no repeated dispatch, independent readback, complete timing joins and verified teardown.
Predicts: The registered steps complete or the guest returns an actionable, bounded category with all prior partial evidence intact. Late refusal cannot yield a successful result.
Against: A different window, duplicate or unobserved input, ambiguous receipt attributed as success, skipped save, leaked browser, claim or profile, or private fields in output.
Refs: docs/experiments/film-journey-linux-v1.md, scripts/linux/portable_input.py, evals/film_take/journey.py

## FWPW31 · prediction · 2026-12-15 00:31
Hypothesis: After the independent field checks and a quiet interval on the host, a fresh operator rehearsal should either exercise the original workflow from start to finish or stop without retry at a measured boundary.
Test: First check the host is idle and session resources have been released. Use the normal explicit notice, exactly the approved isolated Chrome window, no audio and natural pacing. Inspect release independently and inspect the recorder journal, fixture and member digests on any completed take. Preserve intervention and refusal counts.
Predicts: Changing a numeric field reference alone no longer aborts if the measured node and document match. Unexpected pointer movement, scene or identity loss still ends the run. Missing proof is never promoted.
Against: Input on a busy desktop, continuation after observed interference, a changed recipient, false proof or overwriting earlier evidence.
Refs: FWPWU23, FWPW29, docs/experiments/film-journey-local-v1.md

## FWPWU24 · update · 2026-12-15 00:34
Resolves: FWPW27 = held
Observed: The projection at 8c9aab05 independently rebuilt the sanitized streams, checked thirty file digests, verified both paired setup fingerprints and checked the local observer and release. It retained nine attempts across five cases and the two setup-only checks. Two scheduled first attempts and all five eventual recordings met the application and arrival checks. The first-attempt decision failed. Three of the five eventual takes also missed the poster interval gate.
Inferred: Seven decoded arrivals aligned within the frame budget. This neither proves an exact physical press instant nor establishes that people prefer the pacing. A successful recovery cannot qualify the original attempt.
Next: Keep the original disposition and opt-in profiles. Investigate timing gaps using distinct development inputs.
Refs: 8c9aab05, 053c3678, results/film-filter-local-v1-20261214, docs/experiments/film-filter-local-v1.md

## FWPWU25 · update · 2026-12-15 00:34
Resolves: FWPW10 = held
Observed: The registered fixture's independent state changed on both layouts and on both successful panel journeys after reacquisition. The partial Folio attempt proves the distinction. A verified movement of 400 CSS pixels did not establish the refused selection. Recorder, setup and preflight failures remained failed.
Inferred: Application state and dispatch are assessed separately. This mechanism worked even though the five-case release criterion failed.
Next: Keep combined save evidence in a separate registered experiment.
Refs: results/film-filter-local-v1-20261214, evals/film_take/filter_summary.py, evals/film_battery

## FWPWU26 · update · 2026-12-15 00:34
Resolves: FWPW11 = held
Observed: Each eventual direct take bound the original video, frames and capture records and the three regenerated sanitized streams. Mutated, missing and contradictory members failed the exporter, projection or consumer tests. No UI text, path, original trace or media entered the public summary. A take without a pointer record cannot export as pointer proof.
Inferred: The six digests provide a consistent join across these files. They do not authenticate recorder ownership or replace a capture journal.
Next: Verify the original operation journal and trusted binaries separately.
Refs: tests/test_take_export.py, tests/test_film_operator_take.py, results/film-filter-local-v1-20261214, 29e1c077

## FWPWU27 · update · 2026-12-15 00:34
Resolves: FWPW21 = held
Observed: The bounded checks named the document focus failure before input. A new setup probe passed after scoped document focus. The held bridge checked the chosen point again. The paired Harbor clips have matching setup bytes and starting mark. The manually inspected later frame in each natural clip left the control text readable. The matching legacy cursor covered the visible label.
Inferred: The approach can expose the result in these specific padded controls. The operator observations are descriptive. They are not a viewer experiment or evidence about other controls.
Next: Keep the final hit test and stop when the checked geometry changes.
Refs: c2e88dc6, 5070aeac, tests/test_caption.py, results/film-filter-local-v1-20261214/report.md

## FWPWU28 · update · 2026-12-15 00:35
Observed: At de2756f6 the first real X11 Harbor journey completed all nine commands, exercised the two focused form controls with independently measured identities and recorded exactly one save. Folio had a single application event before any input. The scene check refused before the first action. Its ledger opened and closed without input. Both guests released the holder, claim and profile.
Inferred: The startup browser was launched directly on the application URL. A surface exposed to window manager initialization may resize or change visibility while the fixture records its opening scene. The bounded report does not distinguish the event kind. The recorded mismatch cannot be waived.
Next: FWPW32. Use the application only after browser startup, without deleting any observation from its history.
Refs: de2756f6, scripts/linux/portable_browser.py chrome_process, evals/film_recorder/scope.py _fixture

## FWPW32 · prediction · 2026-12-15 00:35
Hypothesis: Launching the controlled guest browser on a blank page and having the held session perform its one ordinary navigation after the window is ready separates window initialization from the measured fixture.
Test: Reproduce the guest launcher exposing the app too early in the simulated Mac suite first. Check one start navigation and one fixture load, without sending its URL in process arguments. Keep refusal on the original scene-change control. Run a fresh Folio attempt on the registered guest and preserve its failed predecessor.
Predicts: The new browser and its blank tab are ready before any request for the fixture. The measured scene does not include a startup change and still rejects a later size or visibility change. The checks can reach form submission or identify a separate blocker.
Against: A second visit, preflight or input before binding the held session, ignoring scene changes, publishing a test URL, or a startup that cannot establish the initial scene.
Refs: FWPWU28, docs/experiments/film-journey-linux-v1.md, tests/test_session_scenarios.py

## FWPWU29 · update · 2026-12-15 00:38
Resolves: FWPW32 = held
Observed: The simulated launcher exposed the application on its process command line before startup. With 1bdb30b3 the launch opened a blank page, followed by one ordinary held start navigation by standard input. Folio established an unchanged initial scene and recorded zero application events. The first read-only preflight then stopped with caption_focus before any dispatch. All resources were released.
Inferred: The scene guard held with an initial blank browser. Reaching preflight does not establish keyboard focus in the document.
Next: FWPW33. Exercise a guarded focus request on the uniquely identified guest web document. Preserve this second failed attempt.
Refs: 1bdb30b3, tests/test_session_scenarios.py, scripts/linux/portable_browser.py

## FWPW33 · prediction · 2026-12-15 00:38
Hypothesis: On the detached X11 guest Chromium may leave focus on its own controls after blank-page startup. AT-SPI can request keyboard focus on the unique visible document before preflight under the existing exclusive claim.
Test: Reproduce an unfocused document with the guest journey wrapper in the simulated session first. Require the current reservation, one bound URL, exact window and document identity, no inputs yet and no previously attempted transition. Exercise focusable, already focused, replacement, denial and uncertainty controls. If safe, use a fresh Folio guest and verify unchanged application state, preflight and the complete measured journey.
Predicts: Setup needs at most one document focus request before any action. The real isolated script check must independently see document focus. No pointer displacement, keystroke or page input is sent for the setup. A refusal leaves the guest unqualified.
Against: Unowned focus, application events during preparation, a second request, substituting focused-window identity for document focus or continuing after document loss.
Refs: FWPWU29, scripts/linux/portable_journey.py, python/jevdual/linux_filmed.py, python/jevdual/caption.py

## FWPWU30 · update · 2026-12-15 00:44
Resolves: FWPW29 = held
Observed: In the simulated CLI, changing the snapshot reference defeated the old form binding on the first focus. With a8b19d9e a matching node and document survive renumbering, and missing, replaced and changed documents fail. The real Harbor rehearsal accepted both controls after focusing Name. Its next preflight refused path_unavailable before any insertion.
Inferred: The newly measured identity solves the original binding problem. The last gesture ended exactly at the next control's centre. The planner is asked for a path even though execution would stay still.
Next: FWPW34. Reproduce before changing either path.
Refs: 75c13d0e, a8b19d9e, tests/test_session_scenarios.py, tests/test_film_field_identity.py, docs/experiments/film-journey-local-v1.md

## FWPWU31 · update · 2026-12-15 00:44
Resolves: FWPW31 = held
Observed: The third fresh Harbor attempt began after the idle and reservation checks and cancellable notice. Five actions ran, including one independently verified focus. Both identity checks held. Preflight refused the first type. No text went to the application, no operation marker was published and the recorder, browser and claims closed. The prior interruption remains a separate failed attempt.
Inferred: The document and focus survived, while the independent motion check refused. This run cannot serve as a complete recording.
Next: Confirm how the stationary position is checked in the simulated CLI.
Refs: FWPWU30, evals/film_take/journey.py, python/jevdual/preflight.py

## FWPW34 · prediction · 2026-12-15 00:44
Hypothesis: Asking the moving planner for a path of zero length can refuse a valid already focused typing location. The execution path makes no posts for distances below one point. Both paths can share an explicit stationary admission check.
Test: First reproduce a focused typing preflight with the prior measured endpoint and pinned planner in a simulated Mac journey. Compare the saved geometry offline. Check stationary and subpoint cases, bounds, protected footprint, wrong target, continuity and moving plans. Exercise the actual no-post record. If these hold, try a new approved Harbor operation on a quiet host under the same notice and fixture guards.
Predicts: A position inside the admissible target with no movement requires no trajectory. An invalid location still refuses, and a zero-post approach remains unassessed for motion. A fresh rehearsal reaches typing or a separate measured blocker.
Against: Disabling the location or scene checks, accepting a changed recipient, reporting movement without posts, widening tolerances or admitting a protected position.
Refs: FWPWU30, python/jevdual/filmed.py, python/jevdual/preflight.py, tests/test_session_scenarios.py

## FWPWU32 · update · 2026-12-15 00:44
Resolves: FWPW33 = inconclusive
Observed: The focused and denial controls passed offline. In e6b98151 the fresh Folio guest stopped before the AT-SPI request with document_binding. The ledger closed with zero actions. The program launched the guest's private browser before starting Footwork, which attached the holder to that process.
Inferred: The recorder's membership RPC requires a process created by the holder. A guest-launched process does not meet that convention. No evidence yet establishes whether the document accepts focus.
Next: FWPW35. Validate the already bound guest process while the holder is idle in the reserved setup only.
Refs: e6b98151, scripts/linux/portable_journey.py, python/jevdual/browser_session_holder.py

## FWPW35 · prediction · 2026-12-15 00:44
Hypothesis: In the detached test guest only, the owner can check the same exact target and URL catalog directly before the first input under its own session and desktop claim. The production recorder's new-process requirement should remain unchanged.
Test: Reproduce the attached-launch refusal in the simulated CLI suite first. Require exact live holder and browser identity, original process and window, one page, no other clients, unchanged state, pointer and document on both sides of focus. Try a new detached Folio guest and retain all earlier attempts.
Predicts: No observer connection overlaps an input. Mismatches refuse. The document focus check runs or the report narrows a distinct setup failure.
Against: Opening a second control channel during delivery, relaxing recorder membership or bypassing a failed identity or scene check.
Refs: FWPWU32, scripts/linux/portable_input.py, docs/experiments/film-journey-linux-v1.md

## FWPWU33 · update · 2026-12-15 00:49
Resolves: FWPW34 = held
Observed: The simulated Mac stopped before the type, as the real journey did. On the saved geometry the pinned planner produced a 75 ms gap for exactly zero displacement. With 3d82f7f3 the no-post guard and both endpoint checks held. The new live Harbor operation confirmed one save, matched both fields, and exported the original recording and proof. The two stationary gestures remain unassessed. The two focus commands have separate positive focus evidence. Independent cleanup found no remaining claim, process or profile.
Inferred: This is the first complete application journey on the Mac. Both simultaneous offline verification processes reached DemoGeek's media deadline. Neither reported an accepted import. A finished capture is not sufficient.
Next: FWPW37. Keep the original bytes and exercise the decoder without further input.
Refs: 48af6a08, 3d82f7f3, tests/test_session_scenarios.py, tests/test_motion_profiles.py, docs/experiments/film-journey-local-v1.md

## FWPWU34 · update · 2026-12-15 00:49
Resolves: FWPW35 = failed
Observed: The guest-owned launch case failed in the simulated suite before the change and passed after it. On a real detached Folio startup at dac37d73, document_binding still refused before focus had been attempted. No page events, inputs or pointer posts were recorded.
Inferred: The new predicate equates a CUA target handle with the Chrome page ID. These belong to different interfaces. Exact CDP membership is available independently of that handle.
Next: FWPW36. Keep the original holder identity and use only the pinned Chrome ID in the page catalog. Split diagnostics by the failed check without showing browser data.
Refs: dac37d73, python/jevdual/browser_target.py, python/jevdual/browser_driver.py, scripts/linux/portable_journey.py

## FWPW36 · prediction · 2026-12-15 00:49
Hypothesis: A CUA binding and a persistent CDP page pin can coexist with unequal identifiers. Binding the single-page catalog to the actual CDP pin while requiring the original live holder, launch and window permits exact document checks without equating the two.
Test: Reproduce the mismatch in the simulated guest first. Require an exact catalog, release of the read socket and unchanged owner and claim. Retain all mismatch controls. Use a fresh detached Folio guest with the normal preflight, scene and application guards.
Predicts: Unequal connection and page identifiers by themselves no longer prevent checking document focus. An unrelated page or holder still refuses and never launches a second attempt.
Against: Authorizing an imprecise catalog, trusting a connection handle as a page pin, an unguarded request or failing to reach a specific document check.
Refs: FWPWU34, tests/test_session_scenarios.py, docs/experiments/film-journey-linux-v1.md

## FWPW37 · prediction · 2026-12-15 00:49
Hypothesis: The existing nonblocking reader sleeps for a fixed interval whenever the decoded pixel pipe briefly empties. With several GiB of original frames, this can exceed the same deadline even if the decoder is fast. Waiting for pipe readiness should preserve the existing limit and full media coverage.
Test: Time a single untouched Harbor import in isolation. Reproduce the pump bottleneck with bounded output on the same reader and compare readiness waiting. Run the reader's timeout, bad-exit, stderr, cancellation, cleanup, pin and size tests. Recheck the real bytes serially with separate workspaces. Preserve both initial deadline failures.
Predicts: Readiness wakeups remove fixed empty-read pauses. The exact pinned verifier either completes both checks under its original deadline or names an independent blocker. All frames, silence, digests and original safety limits remain mandatory.
Against: Skipping any media check, unbounded I/O, raising a budget, accepting a timeout as success, or an unconfirmed process cleanup.
Refs: FWPWU33, DemoGeek app/src/media_verifier.rs, app/src/proof_bundle/recording.rs, docs/experiments/film-journey-local-v1.md

## FWPWU35 · update · 2026-12-15 00:52
Resolves: FWPW36 = held
Observed: With a distinct connection-local handle the simulated setup failed at document_binding. After 4ee4fd1d the guest verified the bound process, window and exact catalog, released its observer and ran an ordinary look. AT-SPI reported the web document already focused. The isolated caption probe independently reported caption_focus. Preflight refused and the take closed without input.
Inferred: AT-SPI FOCUSED and document.hasFocus can disagree. Chromium can retain omnibox focus when its first surface is about:blank. No accessibility focus call was made on this attempt.
Next: FWPW38. Change the guest's inert startup page, with no change to the fixture, production launch, recorder or caption requirement.
Refs: 4ee4fd1d, scripts/linux/portable_browser.py, python/jevdual/caption.py

## FWPW38 · prediction · 2026-12-15 00:52
Hypothesis: Launching the isolated guest with a static empty HTML document instead of Chromium's special about:blank surface lets the initially active browser hold keyboard focus in the document while still deferring all application work until the held navigation.
Test: In the simulated guest first, model the initial browser control focus for about:blank. Require a title-only data document with zero script, content or request capability, followed by the same single ordinary fixture navigation on stdin. Test the first caption focus refusal remains enforced. Keep all earlier attempts. Run one fresh detached Folio rehearsal.
Predicts: The inert document has no application or network activity. The new held document passes the existing independent focus and scene checks and can progress to ordinary action preflight.
Against: Sending a keystroke, dismissing the browser UI, injecting code, changing measured fixture events, authorizing a less exact page, or another caption_focus refusal.
Refs: FWPWU35, tests/test_session_scenarios.py, docs/experiments/film-journey-linux-v1.md

## FWPWU36 · update · 2026-12-15 00:54
Resolves: FWPW38 = held
Observed: The simulated startup test reproduced the special page selection. With 431a1044 the one title-only data document preceded one navigation, and the real Folio guest passed the unchanged focus, preflight and delivery checks. Nine actions produced seven measured arrivals and two unassessed stationary approaches. The observer verified a single save and the holder, reservation and profile closed.
Inferred: A neutral startup works for this Chromium and desktop combination. The earlier failures and the original first-attempt rate still stand.
Next: FWPW39. Compare fresh rehearsals from the same committed archive on both layouts.
Refs: 431a1044, tests/test_session_scenarios.py, docs/experiments/film-journey-linux-v1.md

## FWPW39 · prediction · 2026-12-15 00:54
Hypothesis: The isolated X11 startup, exact field checks, focused typing and save can work on both layouts from one archive across resets, independently of any host desktop permissions.
Test: Use the six fresh, paired rehearsals specified by the registered amendment. Require isolated homes, X servers and profiles and the existing readback, ledger and release guardrails. Check all source revisions on disk and redact copies before publication.
Predicts: Each layout completes three times with exactly one independently observed save and no unresolved dispatch. Every failed attempt stays in the denominator.
Against: Any interrupted, missing, repeated, wrongly attributed or incomplete effect, guard refusal or leaked resource.
Refs: FWPWU36, FWPW30, docs/experiments/film-journey-linux-v1.md

## FWPWU37 · update · 2026-12-15 00:57
Resolves: FWPW30 = held
Observed: Harbor completed the original nine-action script. The first Folio run refused before input. After the separately recorded setup corrections, Folio at 431a1044 preserved all nine distinct actions, including one panel scroll, two matching field readbacks and a single independently verified save. No failed run received a pass. Both application journeys are possible on X11.
Inferred: This confirms the interaction path and refusal behavior. The registered first-attempt measure remains one of two. It does not establish repeatability, recording or human perception.
Next: Keep the later repetition diagnostic distinct.
Refs: FWPWU28, FWPWU36, docs/experiments/film-journey-linux-v1.md

## FWPWU38 · update · 2026-12-15 00:57
Resolves: FWPW39 = failed
Observed: All 323 archived files in the guest matched 431a1044. The first new Harbor run completed nine actions. The application verified the result. All nine pointer records were complete and 553 motions were posted. Six arrivals were established and three approaches were unassessed. The journey failed qualification. The series stopped with five missing slots as registered.
Inferred: The evidence did not distinguish clock uncertainty, location error or unavailable geometry. The total of six arrivals cannot show which of seven expected moves was affected. Counting only arrivals would also let a moving typing approach hide an unrelated unassessed movement.
Next: FWPW40. Add bounded diagnostics and verify the expected moving steps individually. Keep all previous denominators frozen.
Refs: a0191bdf, scripts/linux/portable_input.py, python/jevdual/take_events.py, docs/experiments/film-journey-linux-v1.md

## FWPW40 · prediction · 2026-12-15 00:57
Hypothesis: A per-approach join between the private pointer journal and ledger can explain missing evidence without granting credit for an unobserved arrival. The two type commands may legitimately be stationary. Every other approach in this registered sequence should be independently established.
Test: Simulate a missing arrival and a compensating typing movement first. Check wide or missing clock evidence, incomplete geometry, wide last-post intervals, location disagreement, stationary records, missing or repeated joins, and receipt privacy. Require every moving leg and no fabricated stationary motion. Run the new separate pair of diagnostic rehearsals on the same guest after this change.
Predicts: A missing mandatory arrival refuses even when the overall count is seven. The redacted receipt shows only controlled reasons, ordinal position, counts and bounded timing measures. Unknown or contradictory evidence cannot promote a result.
Against: Inferring a reason for an old aggregate, counting a failed move as stationary, omitting a failed run, outputting page data, or widening any gate.
Refs: FWPWU38, scripts/linux/portable_journey.py, tests/test_session_scenarios.py

## FWPW41 · prediction · 2026-12-15 00:57
Hypothesis: The registered operator journey can be independently summarized from the original recorder operation, exported members, application oracle and separately run decoder without publishing customer content. Registration and reopening require separate evidence.
Test: Check one new private local project per successful operation and retain the actual member and decoder checks. Verify source hashes and application state mechanically. Refuse damaged inputs or contradictory counts. Exercise arrival, dwell and partial evidence on the unmodified media. When the first operation is reconciled, perform the planned second layout under the same notice and idle restrictions.
Predicts: Counts for input, app effects, media, registration, motion and unresolved evidence remain independent. Failed predecessors are kept. No new operation is needed to retry a media read.
Against: Replacing a failed predecessor, promoting stationary gestures, treating the output as a viewer judgment, or including private identifiers, field contents, URLs or recordings in the published summary.
Refs: FWPW28, FWPW37, docs/experiments/film-journey-local-v1.md, evals/film_take/filter_summary.py

## FWPWU39 · update · 2026-12-15 01:01
Resolves: FWPW37 = held
Observed: The original pinned registration also timed out on its own at 60 seconds. A bounded 512 MiB stream delivered 99,680,256 bytes in three seconds and failed. With readiness waiting the same test consumed every byte in 0.21 seconds and twelve ordinary reader checks passed. The unchanged Harbor capture registered, reopened, matched all eight files and rejected three altered stored members in 28.12 seconds. The independent verifier then completed on the same media. Five of seven arrivals aligned and the measured capture did not qualify.
Inferred: Per-read sleeps were an infrastructure bottleneck. The new full decode exposes genuine unresolved evidence. It does not reverse any earlier failure.
Next: FWPW42. Examine the missing text-field cursor poses while preserving the actual output, media, clock and motion gates.
Refs: FWPWU33, DemoGeek app/src/media_verifier.rs, mission/project_tests.rs, docs/experiments/film-journey-local-v1.md

## FWPW42 · prediction · 2026-12-15 01:01
Hypothesis: Text fields can display a system I-beam that neither the arrow nor the pointing hand can locate. A new detector is only admissible if the same isolated calibration and negative controls establish its hotspot. Two distinct plausible positions must withhold an ambiguous match.
Test: Inspect the original local journey at the measured field and button arrivals. Check the immutable media against the native system cursor loaded by the same verifier on the main thread. Exercise the real fit and unsupported scales, shifted, repeated, conflicting, low-evidence and blank controls. Recheck the same take with unchanged geometry and time thresholds. Retain the initial result.
Predicts: A measured hotspot at the expected time may recover a supported shape. Otherwise the positions remain unassessed. No endpoint prediction alone becomes evidence. A credible competing location or unsupported scale yields no evidence.
Against: Tuning a detector threshold to a take, relabeling a negative control as an arrival, substituting a timestamp for pixel evidence, treating a wide call as an observed press, or allowing a test to change the original recording.
Refs: FWPW15, FWPW18, DemoGeek app/src/proof_bundle/recording/shapes.rs, capture/crates/verify-media/src/cursor.rs

## FWPWU40 · update · 2026-12-15 01:02
Resolves: FWPW40 = held
Observed: The prior aggregate accepted the simulated unmeasured save when a typing movement supplied a seventh arrival. The new per-step checks reject it. Both independent diagnostic runs on 8e3452cb matched seven required movements and two stationary types. The widest measured final poster call was 377,958 ns. Every registration, recovery, stopped repetition and diagnostic receipt is retained.
Inferred: The path can complete on both layouts on a common revision and diagnose later missing evidence. The original two-layout and six-run acceptance decisions are unchanged. The missing movement on the older run remains unexplained.
Next: Preserve the independent scope of the desktop and operator evidence.
Refs: 99db226f, 8e3452cb, results/film-journey-linux-v1-20261215/report.md, docs/experiments/film-journey-linux-v1.md

## FWPWU41 · update · 2026-12-15 01:06
Observed: The scheduled Folio operator attempt used the same frozen producer, a fresh authorized notice and an idle, unreserved host. Preflight passed. Before the first click, the pointer was no longer at the verified starting mark. The continuity latch stopped the action with no dispatch or fixture event. The recorder confirmed client_eof and no accepted operation marker was written. The browser, scratch profile and reservation were independently absent after release.
Inferred: This is a legitimate interrupted attempt. Searching for the cause on the desktop would be inappropriate. A quiet check before the notice cannot guarantee continuing custody. There is a window between preflight and the first dispatch during which a marked take can be stopped earlier.
Next: FWPW43. Retain this failure and do not use a new live window while the desktop is occupied.
Refs: FWPW41, FWPW31, evals/film_take/journey.py, evals/film_recorder/mark.py

## FWPW43 · prediction · 2026-12-15 01:06
Hypothesis: Checking the original measured starting mark again after preflight and immediately before the ledger opens can detect displaced input without issuing another move or starting an avoidable recording.
Test: First reproduce displacement after preflight and during recorder initialization in simulated Mac sessions. Require exact current coordinates, the original mark on disk, unchanged session status and no held buttons. Test stale, unavailable and unchanged positions on both harness routes. Keep the ordinary action-time checks. Use the authorized second layout only after an extended quiet interval with no claim, a fresh cancellable notice and intact production checks.
Predicts: Earlier displacement prevents capture. Displacement during preparation prevents the first ledger action and cannot publish a clean marker. Normal preparation still performs exactly one move. A real recovery if possible is accounted for separately.
Against: A second move, ignoring interference or a refusal, a fabricated success, an action after an unreadable check, or recording anything outside the isolated window.
Refs: FWPWU41, evals/film_take/workflow.py, tests/test_session_scenarios.py, docs/experiments/film-journey-local-v1.md

## FWPWU42 · update · 2026-12-15 01:12
Observed: All five simulated mark faults used to reach a false completion with a fake effector. They now stop before action or ledger entry with one setup move. Both harnesses check the fresh saved mark and current pointer before opening the recorder and again after its first complete custody check. All 362 selected harness and scenario checks passed, including the unchanged-position, withdrawn and unreadable cases.
Inferred: A displaced or unreadable mark is a reason to stop, never permission to move the pointer a second time. The ordinary guards remain necessary for the entire take.
Next: Use a frozen 30b5df03 source and a fresh scratch profile for a single recovery on Folio when host availability permits.
Refs: FWPW43, 30b5df03, tests/test_film_journey.py, tests/test_session_scenarios.py

## FWPW44 · prediction · 2026-12-15 01:12
Hypothesis: A bounded, read-only diagram of actual action and wait intervals can distinguish the time consumed by physical movement and intentional reading holds from time between commands, without attributing all quiet video to a specific cause.
Test: Reconcile the exact closed source ledger and the recorded media timebase on the authorized local operator journeys. Derive nonoverlapping durations from action boundaries and retain explicit reading holds and independent playback uncertainty. Test inverted or overlapping times, absent ends and inconsistent joins. Compare any proposed trimmed intervals to the existing DemoGeek timing constraints before offering them.
Predicts: The action intervals and intervening quiet periods sum to the ledger duration. A preview of available time never expands into a movement, a requested hold, an unresolved action or media outside the registered take. No turn or unregistered interval becomes automatic permission to edit.
Against: Inferring app readiness from a gap alone, moving a cut into a required hold, rewriting a source, negative durations or presenting a viewer score from engineering evidence.
Refs: FWPW41, evals/film_take/journey.py, docs/experiments/film-journey-local-v1.md, DemoGeek app/src/director/timing.rs

## FWPWU43 · update · 2026-12-15 01:22
Resolves: FWPW43 = held
Observed: The second Folio operation passed both fresh mark checks and independently verified the first navigation. At the next preflight continuity failed before the wheel. The first measured final position agreed with the saved intended endpoint to much less than one thousandth of a point, below the unchanged two-point guard. One input, one navigation and no scroll or save were recorded. The recorder confirmed client EOF, no accepted marker remained and all four resources were released.
Inferred: Both gates helped distinguish setup from a later interruption. There is no evidence of an initial landing error large enough to explain the later change. Desktop cause is unknown. Keep this separate from simulated displaced marks and do not infer user intent.
Next: End the scheduled local attempts with the original denominator. Respect the input guard and the limited scope of the recording.
Refs: 30b5df03, results/film-journey-local-v1-20261215/report.md, FWPWU42

## FWPWU44 · update · 2026-12-15 01:22
Resolves: FWPW41 = held
Observed: The private projection regenerated the four exported members and checked all four original recorder members, the project reopen hashes, three corruption checks, the fixture oracle, frame report and action records. Its negative controls and the filter controls passed. The first-attempt decision is negative. Across six attempts one operation reopened, five were interrupted.
Inferred: The summary can report the successful application result and failed cinema checks without erasing either, including the distinct suspected no-ops and the two stationary typing approaches.
Next: Use the separate timing evidence only for engineering diagnosis.
Refs: 6fd52fc8, results/film-journey-local-v1-20261215/report.md, docs/experiments/film-journey-local-v1.md

## FWPWU45 · update · 2026-12-15 01:22
Resolves: FWPW22 = held
Observed: The integrated journey harness retained each interrupted operation and only exported the complete one. The closed observer report verifies initial blank fields, the filtered rows, both edits, one save and the reopened fixture. Both focus clicks retained suspected-no-op receipts. The simulated harness checks for incompatible options and interrupted steps passed.
Inferred: Independent form readback proved that one workflow without turning an observed focus into an inferred physical press. This does not show first-attempt reliability.
Next: Preserve the engineering-only label and leave the human comparison separate.
Refs: tests/test_film_journey.py, evals/film_take/JOURNEY.md, results/film-journey-local-v1-20261215/report.md

## FWPWU46 · update · 2026-12-15 01:22
Resolves: FWPW28 = held
Observed: A private project registered the original operator take, reopened it and checked the eight stored members byte for byte. Changing the journal, ledger or binding one by one broke project verification. The original restored objects verified again. The journal-free scratch captures have a distinct route and none of the five interrupted operations received an acceptance marker.
Inferred: The operator path works on genuine recorder evidence. Neither a controller receipt nor editorial registration establishes good capture timing.
Next: Keep the direct helper route for technical measurements only.
Refs: FWPW41, results/film-journey-local-v1-20261215/summary.json, results/film-filter-local-v1-20261214/report.md, DemoGeek app/src/mission/project_tests.rs

## FWPWU47 · update · 2026-12-15 01:22
Resolves: FWPW42 = held
Observed: A two-sprite control exposed an ambiguous first match. The revised localizer rejects separated credible answers within a template and across templates. The fractional-scale positive, duplicated, shifted and blank controls passed. All eight recording tests passed including the pinned H.264 round trip. The same Harbor media now localizes both text fields with an I-beam and aligns all seven moving arrivals. The two stationary gestures, failed G2 and G8 and unassessed G7 remain explicit.
Inferred: A missing appearance model accounted for the text-field misses. The classifier supplies evidence only from measured pixels. It does not prove reliable timing, viewer preference or recovery of every possible OS cursor.
Next: Keep the shape and fit controls in the consumer regression.
Refs: DemoGeek app/src/proof_bundle/recording/tests.rs, capture/crates/verify-media/src/cursor.rs, results/film-journey-local-v1-20261215/summary.json

## FWPW45 · prediction · 2026-12-15 01:24
Hypothesis: The native Linux capture pair can be built offline from the unchanged DemoGeek helper, recorder and declared dependency sources. A guest-only adapter can select the verified private X11 browser with its original WM_CLASS and host clock.
Test: Verify the isolated dependency setup and build. Inspect Linux requirements and run the recorder against only the authorized disposable window in a private Xvfb system. Test the scope and output refusal path before any workflow. Keep startup probes out of the primary count.
Predicts: A valid native pair can see the chosen client, confirm cursor and silent output and finalize its own journal. An unsupported launch or record fails visibly without opening an alternative.
Against: A host desktop link, unsupported source change, a display-wide recorder, fabricated journal, expanded application scope, unmeasured clock represented as measured or silent promotion of an invalid result.
Refs: docs/experiments/film-journey-linux-capture-v1.md, scripts/linux/portable_input.py, evals/film_recorder/operator.py, DemoGeek capture/crates/capture-helper/src/linux

## FWPW46 · prediction · 2026-12-15 01:24
Hypothesis: The existing X11 journey can begin its ledger inside the recorder interval, verify all application results independently and export the original operation for a real consumer check.
Test: Follow the registered native Linux operator experiment in isolation. Exercise both layouts in separate new sessions and negative cases for unjoined or changed evidence. Preserve the macOS decision.
Predicts: If the host qualifies, both scheduled takes supply continuous records for the right browser and a single verified save per layout. An unsupported cursor shape cannot certify an alignment.
Against: A missing precondition bypassed, a failed attempt omitted, a new action after uncertainty, replayed input, silent substitution, an unbound file accepted or a clock mixed between machines.
Refs: FWPW45, docs/experiments/film-journey-linux-capture-v1.md, results/film-journey-linux-v1-20261215/report.md

## FWPWU48 · update · 2026-12-15 01:33
Observed: The original recorder and helper built offline. The synthetic Linux and Mac recorder checks passed. Native setup-only probe 568e7688 found the active XID and passed ordinary ownership, geometry and preflight, but the additional centre hit and client class guard returned x11_owner. No recorder opened, no input or ledger event was posted. Holder, reservation and disposable browser closed.
Inferred: This groups three cases together. The hit could belong to a different window, a different process or the exact browser with a different WM_CLASS literal.
Next: FWPW47. Keep the original refusal, determine which condition failed without starting another recorder and exercise the precise mismatch before any correction.
Refs: FWPW45, 568e7688, scripts/linux/portable_capture.py, tests/test_portable_linux_capture.py

## FWPW47 · prediction · 2026-12-15 01:33
Hypothesis: The actual Google Chrome for Testing X11 client class differs from the three anticipated literal values. The browser XID, PID, process executable and topmost hit still agree on this guest.
Test: Inspect just the XID identity and centre hit of a new blank local test client in the same network-detached, ordinary-user Xvfb guest without input or capture. Compare native class with the current allowlist. If discrepant, reproduce the exact finding first on the simulator and compare with a different owner, changed class and overlay. Preserve the raw class when checking the recorder target. Run another setup-only probe.
Predicts: The process and topmost hit match. The new class, if present, is from the installed test binary and the other-owner checks continue to refuse. Only then may the native recorder initialize.
Against: Another owner, title, live app, broad class matching, or a substituted recorder identity.
Refs: FWPWU48, scripts/linux/portable_browser.py, python/jevdual/linux_x11.py, tests/test_session_scenarios.py

## FWPWU49 · update · 2026-12-15 01:36
Resolves: FWPW47 = held
Observed: A fresh no-input client gave Chromium-browser for the same XID and PID, independently confirmed by the executable and the centre hit. The simulated Mac case failed with x11_owner before d9ea2da1. The correction pins the binary, profile and exact native class, and the owner and overlay negative controls pass. The second probe was stopped normally but the adapter refused the frame record.
Inferred: The class spelling was the first issue. The original Linux helper leaves clock_pairs empty. It does not supply the two independent clock domains needed for the complete evidence format.
Next: FWPW48. Preserve this operation as refused. Do not infer any missing clock measurement.
Refs: d9ea2da1, tests/test_session_scenarios.py, DemoGeek capture/crates/capture-helper/src/linux/backend.rs

## FWPWU50 · update · 2026-12-15 01:36
Resolves: FWPW45 = failed
Observed: The unchanged offline native build selected and recorded the exact Chromium window. Its output contained no clock pairs. The existing frame checks rejected that operation and no accepted marker was created. Both setup-only attempts had no input, and both cleaned up.
Inferred: Build, ownership and silent recording are possible but an unchanged native recorder does not yet produce the required complete evidence.
Next: Test explicitly measured live clock pairs at the producer, without weakening the checks or editing the old recording.
Refs: FWPWU49, docs/experiments/film-journey-linux-capture-v1.md

## FWPW48 · prediction · 2026-12-15 01:36
Hypothesis: Sampling the same native CLOCK_MONOTONIC around a wall reading on either side of the recording supplies real, bounded Linux clock evidence. The recorder can meet the existing export checks without compensating for missing data after capture.
Test: Reproduce the original empty-pair case in the simulated suite and the Linux helper test before implementing. Bracket wall reads, reject invalid clock values and require the pairs to enclose the original frame times. Test the loss of either anchor, inverted and implausibly wide source brackets, rerun the native synthetic helper and a new setup-only recording.
Predicts: The original probe stays refused. The corrected helper emits two measured pairs with ordered positive host ticks bounding every frame. The new isolated probe can finalize.
Against: Backfilling or accepting an empty sample list, substituting a wall time for a host position, assigning a capture pass from this clock check alone or accepting a non-unit Linux timebase.
Refs: FWPW45, docs/experiments/film-journey-linux-capture-v1.md, evals/film_recorder/protocol.py, DemoGeek capture/crates/capture-helper/src/linux/clock.rs

## FWPWU51 · update · 2026-12-15 01:38
Resolves: FWPW48 = held
Observed: The native synthetic take originally reported zero pairs where the test required two. The simulated consumer also lacked a specific rejection for insufficient Linux anchors. With the measured clock reads at start and finish all 143 Linux helper library tests and the 32 targeted producer checks passed. The next no-input probe at a7f641b2 wrote 106 silent, cursor-enabled frames with no loss or repeated frames. Two ordered pairs enclose the frame stamps. The original empty list remains unaccepted.
Inferred: A complete native recording is possible on this guest. Capture itself establishes no application or physical click result.
Next: Run the scheduled Harbor and Folio journeys. Check the original media, operation and exported proof on the other platform without assuming a macOS clock.
Refs: FWPW46, a7f641b2, docs/experiments/film-journey-linux-capture-v1.md, DemoGeek capture/crates/capture-helper/src/linux/clock.rs and backend.rs

## FWPW49 · prediction · 2026-12-15 01:38
Hypothesis: The same independent verifier can read a Linux operation copied privately into a fresh local test project if the import checks the actual guest recorder digests independently from the local verifier binaries.
Test: In the ignored test helper only, take a fixed guest helper directory containing non-executed copies. Refuse the wrong digest. Import every original member, verify the project after reopening, edit the three independently bound members in the disposable object store in turn and verify the restored originals. Keep the pinned media verifier unchanged. Compare with the normal macOS test.
Predicts: Genuine cross-platform evidence can be registered without impersonating a Mac recorder. Unavailable decoded positions stay unassessed and no recording is changed during a verifier retry.
Against: Trusting a path from a proof file, treating a Linux guest program as executable on the host, changing any app delivery rules, or accepting the wrong bytes or clock.
Refs: FWPW28, FWPW46, DemoGeek app/src/mission/project_tests.rs

## FWPWU52 · update · 2026-12-15 01:42
Observed: The first scheduled Harbor run at a7f641b2 aborted on recorder status before take start. The private operation recorded helper_stopped with a finalize error claiming that no recording was active. There was no media and no journey action. The guest cgroup reported one denied task, peak 384 of 384, no memory kills and 107 zombies. The first-attempt decision can no longer pass.
Inferred: The guest has little spare task capacity and orphaned helpers accumulate between runs. A retry of stop can also overwrite the cause after consuming the first result. Neither proves which process failed to start.
Next: Keep this attempt. Separate guest capacity from recorder terminal-error behavior before any new attempt.
Refs: FWPW46, docs/experiments/film-journey-linux-capture-v1.md, DemoGeek capture/crates/capture-helper/src/linux/backend.rs

## FWPW50 · prediction · 2026-12-15 01:42
Hypothesis: Giving an isolated guest bounded task headroom and an ordinary-user child subreaper stops repeated setup runs from exhausting the task budget.
Test: Model one cgroup task rejection and lingering descendants in the simulated suite. Exercise the guest supervisor with a child exiting early. Raise the task ceiling to 512 and count new cgroup rejections and outstanding descendants around a fresh setup and both registered runs.
Predicts: The supervisor refuses a nominal success if any new task is denied or any child survives. With headroom, no new task is denied and the no-input operation seals again.
Against: Another limit hit, orphan accumulation, a positive receipt despite a denied task or incomplete teardown, or dropping the original refusal code.
Refs: FWPW46, FWPWU52, scripts/linux/portable_browser.sh

## FWPW51 · prediction · 2026-12-15 01:42
Hypothesis: The Linux worker's first terminal error is lost because the first stop consumes the receiver and the next stop attempts to consume it again.
Test: Drive the native backend with a failed worker result, call stop twice and require the identical original error. Retain timeout semantics and check a complete take and a fresh preparation.
Predicts: Caching successful and failed terminal results only until the next preparation returns the original cause on both calls. A timeout with a live worker is still retriable.
Against: No reproducible loss of the cause, a stale result reused for a new take, or changing the outcome of a normal recording.
Refs: FWPWU52, DemoGeek capture/crates/capture-helper/src/linux/backend.rs

## FWPWU53 · update · 2026-12-15 01:44
Resolves: FWPW51 = held
Observed: Injecting a terminal encoder failure into the native synthetic backend returned that failure on the first stop and No active Linux recording on the second. Caching the terminal Result restored the original error on both calls. A fresh prepare clears it. All 143 native helper tests passed. The guest supervisor also reproduced a provisional recorder success before the process checks, now refused. A real orphaned test child was collected without a new rejection or zombie. The 74 focused Footwork checks passed.
Inferred: Subsequent operations can report a worker failure reliably. This does not recover the first Harbor error.
Next: Use the new helper in a fresh no-input probe and count descendants and task rejections.
Refs: FWPW50, FWPWU52, DemoGeek capture/crates/capture-helper/src/linux/backend.rs, tests/test_session_scenarios.py

## FWPWU54 · update · 2026-12-15 01:51
Resolves: FWPW50 = held
Observed: At 20546f2e the no-input probe, Harbor recovery and Folio first attempt each drained their child tree. The denied task count stayed at one throughout. The cgroup later reported peak 413, 107 pre-existing zombies and zero memory kills. The new guest captures contain 106, 1960 and 1967 frames respectively. The two journeys completed with seven observed movements and nine dispatches each.
Inferred: A small bounded increase in task headroom with child collection works here. The first Harbor cause remains unknown.
Next: Preserve the original results and cross-check the imported bytes.
Refs: FWPW46, docs/experiments/film-journey-linux-capture-v1.md

## FWPWU55 · update · 2026-12-15 01:51
Resolves: FWPW49 = held
Observed: DemoGeek independently registered and reopened both original Linux operations and the prior Mac Harbor recording. Each verified all eight original members, refused a wrong recorder digest and three single-member edits, and accepted restored bytes. With the existing decoder both Linux clocks joined but neither operation yielded measured cursor positions. The app proof verdict remained failed.
Inferred: Cross-host import works without executing anything from the guest or changing the media. The registration test establishes integrity independently of presentation.
Next: Test a separate calibration with the guest theme while preserving these original outcomes.
Refs: FWPW46, DemoGeek app/src/mission/project_tests.rs, docs/experiments/film-x11-cursor-v1.md

## FWPW52 · prediction · 2026-12-15 01:51
Hypothesis: The guest's own arrow, hand and text theme files allow independent decoded hotspot evidence in both Linux operators at this exact 1.2 fit.
Test: Use the three predeclared Xcursor hashes, synthetic calibration, human-independent ambiguity controls and immutable operations per the registered design. Run the existing Mac controls and compare original and calibrated reports.
Predicts: All fourteen moving arrivals are independently located within the existing one-frame rule, without changing proof integrity or counting stationary typing as motion.
Against: Any ambiguity accepted, excessive calibration error, unlocated arrival or missed lag bound, changes to existing verdicts outside cursor evidence, or an unregistered template admitted.
Refs: FWPWU55, docs/experiments/film-x11-cursor-v1.md

## FWPW53 · prediction · 2026-12-15 01:53
Hypothesis: A private CLI child can reuse imports across the nine-step recording without carrying an earlier target, observation, authority or stale session into another command.
Test: Compare matched, freshly reset warm and cold captures with the constraints and independent proof checks in film-x11-command-reuse-v1. Exercise synthetic late reply, identity, guard and shutdown faults first.
Predicts: Both layouts finish with the same nine dispatches, one save, two exact field results, seven moving arrivals and intended holds. All workers exit. The median paired ratio of the intervening gaps is below 0.90.
Against: A slower pair, a broken safeguard, a surviving worker, an altered source member, omitted action or command reuse without a verified application result.
Refs: FWPW44, FWPW46, docs/experiments/film-x11-command-reuse-v1.md, results/film-warm-commands-dev-v1-85b9d212/summary.json

## FWPW54 · prediction · 2026-12-15 01:54
Hypothesis: A local reconciliation tool can check the Linux guest's bounded receipt against the private operator marker, eight original bytes, CLI receipts and local project evidence without copying credentials, session content or operation names.
Test: Reconcile the two originals and test swapped proof or media, contradictory receipt and event counts, failed cleanup, a false input verdict and clock contradictions on synthetic records or disposable copies. Recompute exact event spans and independently check that each source remains unchanged.
Predicts: Both intact guest records yield separate application, recording integrity and cinema facts. Edited members and inflated verdicts fail before a summary can be issued.
Against: A corrupt member, unsupported measurement or failure can be reported as successful, the provenance for an observed count is missing, or the output contains private free text.
Refs: FWPW44, FWPW46, FWPW49, FWPW52, FWPW53, evals/film_take/journey_summary.py

## FWPWU56 · update · 2026-12-15 02:00
Resolves: FWPW46 = failed
Observed: One of the two scheduled first attempts met the independent fixture and project checks. The first Harbor recorder stopped before any journey input, the recovery succeeded and Folio succeeded on its first attempt. Each complete operation had one save, nine dispatches and seven confirmed effects. Both projects reopened and rejected changed members.
Inferred: End-to-end recording and import work on both layouts under the revised guest conditions. First-attempt repeatability did not meet the registered decision.
Next: Keep application, import, cadence and viewer conclusions distinct in the usage guide.
Refs: FWPWU52, FWPWU54, FWPWU55, results/film-journey-linux-capture-v1-20261215/report.md

## FWPWU57 · update · 2026-12-15 02:00
Resolves: FWPW52 = held
Observed: Both original Linux takes reported no decoded samples without the selected theme. Adwaita at 1.2 fit passed all three shape calibrations and negative controls. The calibrated reader found 207 and 219 samples and located 14 of 14 moving arrivals with zero frames of reported lag. Mac geometry was refused. Registered project integrity, posting gates and the failed proof verdicts did not change.
Inferred: Explicitly selected, digest-pinned X11 templates qualify for this one fit and setup. Stationary typing does not count as a moving arrival.
Next: Keep unsupported Linux recordings unassessed and retain the earlier native Mac controls.
Refs: docs/experiments/film-x11-cursor-v1.md, results/film-journey-linux-capture-v1-20261215/summary.json, DemoGeek app/src/proof_bundle/recording/adwaita.rs

## FWPWU58 · update · 2026-12-15 02:00
Resolves: FWPW54 = held
Observed: Both controlled reports reconcile to the eight original files, recorder identities, fresh project results, observed outcomes and nine ordered action intervals. The new assessment includes the verified binding digest, including for undecoded takes. Private disposable copies with each of eight individual changes and two foreign analyses were refused. The restored copy passed and original hashes stayed unchanged. Sixty-five focused tests passed and the result scan changed zero files.
Inferred: The guest and project facts can be published together without admitting a different assessment, mirroring a positive fixture check into an overall verdict or disclosing the originals.
Next: Retain the fixed reporting scope for the paired command exercise.
Refs: 62af0c68, tests/test_portable_linux_proof.py, results/film-journey-linux-capture-v1-20261215/summary.json

## FWPW55 · prediction · 2026-12-15 02:01
Hypothesis: A read-only DemoGeek assessment can mark complete frame intervals between two confirmed actions for review, provided the previous action includes an observed result and completed reading hold. No time is implied to be disposable.
Test: Derive intervals inside the verified timeline only after the exact receipt join. Bound both neighbors by all their uncertain event times. Test boundary rounding with non-unit clock ratios, missing or inverted holds, an interrupted take, wide uncertainty, duplicate boundaries, absent receipts and unresolved neighbors. Recheck authorized copies of the original operator recordings.
Predicts: Returned half-open ranges include only full source frames strictly inside the gap. Durations and timestamps remain unchanged. No range adjacent to the two suspected focus actions is presented for review.
Against: Claiming an automatic cut, changing the source or the director's fixed duration, extending a range into the display interval of an action, relying on an absent result or approving a gap next to an unresolved operation.
Refs: FWPW44, FWPWU55, DemoGeek app/src/director/timing.rs and app/src/proof_bundle/recording.rs

## FWPWU59 · update · 2026-12-15 02:07
Resolves: FWPW53 = failed
Observed: The 196 integrated synthetic checks passed. The 518943fd cold Harbor take completed all nine actions and recorded 1867 frames. Warm Harbor completed one action and another observation and preflight. Its recorder refused other_client before the scroll. It independently closed the ledger, reaped the child and released custody. No stamps or positive save verdict were issued. There was one dispatch and no replay.
Inferred: The primary comparison cannot meet its completion guardrail. A transient local HTTP read of the pinned page can overlap the guard's socket census. No original PID evidence identifies the offending connection.
Next: Reproduce the overlap and distinguish extra, missing and unmeasurable clients. Retain this first pair as stopped.
Refs: docs/experiments/film-x11-command-reuse-v1.md, 518943fd, scripts/linux/portable_capture.py

## FWPW56 · prediction · 2026-12-15 02:07
Hypothesis: An ordinary synchronous browser_target catalog GET can overlap a concurrent recorder client census in either cold or warm commands. Bounded serialization of just the GET and census can keep the self-read out of the census without allowing an extra controller.
Test: With the existing observer and simulated owned browser, hold the actual catalog read across a concurrent census. Verify that completion precedes the scan, a persistent second client still refuses, an unknown or empty census refuses distinctly and a busy or replaced synchronization resource fails closed. Check a separate four-arm recovery only after these controls.
Predicts: No observer accepts unaudited connection ownership. The original holder alone is required. The new diagnostic series can finish both pairs without an extra client, holder change, missing stamp or replay.
Against: A real additional controller escapes the guard, any dispatch is replayed, the observer waits without a deadline, command checks are skipped or another diagnostic series fails a safeguard.
Refs: FWPWU59, docs/experiments/film-x11-command-reuse-v1.md, python/jevdual/browser_target.py

## FWPW57 · prediction · 2026-12-15 02:10
Hypothesis: A placeholder exposed as the iOS accessibility value, an unmeasurable keyboard, or a driver warning that converts a failed tap to success on unrelated tree change can defeat otherwise exact readback.
Test: Reproduce with the mobile CLI's simulated devices. Use value and placeholder equality, different keyboard states from the installed 0.22.0 contract, and a matching postcondition alongside a corroborated-failure warning or contradictory resolution. Check exact refs, ordinary silent replies, the verified iOS keyboard, Android hint state, stale-view guards, persisted unknown outcomes, private exports and no replays. No device commands.
Predicts: Indeterminate contact surfaces refuse before posting. A missing unambiguous field value or driver contradiction after sending stays unknown and blocks the next input. Unambiguous text and readable focus remain supported with no content in public records.
Against: Any misleading confirmation, an overlapping target admitted, reissue of uncertain input, exposing literal text or losing a previously verified clean shape without contrary evidence.
Refs: python/jevdual/mobile/gestures.py, python/jevdual/mobile/driver.py, tests/test_mobile.py, installed agent-device 0.22.0 interaction2.js and RunnerTests+SnapshotAcquisition.swift

## FWPW58 · prediction · 2026-12-15 02:16
Hypothesis: Synchronous cancellation revocation still blocks the event loop behind a writer. A failed revoke can skip the worker's release checks and allow a caller to close a desktop that is still unsafe.
Test: Exercise cancellation in owned_thread using a real competing SQLite writer, delayed cleanup, repeated task cancellation, a simulated ButtonMayBeDown and an injected revoke failure. Test the same registry from another caller, including after ownership has been abandoned. Keep the normal write wait policy. Check the claim, worker and drag suites without any desktop input.
Predicts: The loop services a heartbeat before the writer releases. The owned thread sees cancellation immediately even if the registry is unavailable. Cancellation never completes ahead of cleanup or a pending write. A failed revoke or uncertain button release fences the old owner and holds the desktop until explicit recovery.
Against: A late post, loop starvation, a swallowed cancellation, a worker running after its owner exits, an orphan that can still act, an unbounded retry, or any weakened grant or reservation fence.
Refs: BLW1, tests/test_coordination_live_check.py, python/jevdual/coordination.py

## FWPW59 · prediction · 2026-12-15 02:16
Hypothesis: Full-suite visual path checks depend on the test process umask. Making the broad-directory fixture explicitly 0755 will exercise the same refusal under either common mask.
Test: Drive the fixture under umask 077 and 022 before and after specifying its mode explicitly. Check the entire visual suite and repository lint. No change to the path guard or product permissions.
Predicts: Only a restrictive umask defeats the fixture before correction. Both masks refuse before taking a screenshot after correction.
Against: The broad directory is admitted, the test needs a product change, or its failure persists on an explicit broad directory.
Refs: tests/test_visual_native.py, tests/test_film_recorder.py

## FWPW60 · prediction · 2026-12-15 02:16
Hypothesis: The Linux guest already checks its warm command stamps, but the external proof can accept a warm receipt with missing or changed stamps unless it independently checks the file and ledger.
Test: Compare cold and warm receipts with the portable proof validator. Substitute missing, reordered, retimed and rehashed stamps, inconsistent warm flags, unverified exits and extra dispatches. Check the original five completed transfers with their exact exported bytes and reopen each in DemoGeek. Preserve the stopped primary arm.
Predicts: The host can reject incomplete or contradictory warm evidence while preserving cold receipts. The nine dispatches and all preflights in each successful warm run are inside monotone worker intervals and each operation joins the corresponding ledger action. Only public counts, times and hashes are disclosed.
Against: A contradictory stamp or extra action passes, an original complete take cannot be explained, cold proofs lose compatibility, or any disclosure of private field or app data.
Refs: FWPW53, FWPW56, docs/experiments/film-x11-command-reuse-v1.md, scripts/linux/portable_proof.py

## FWPWU60 · update · 2026-12-15 02:17
Resolves: FWPW59 = held
Observed: test_preexisting_broad_readable_capture_directory_refuses failed under umask 077 and passed under 022 before the fixture explicitly set 0755. All 154 visual and recorder tests passed under each mask afterwards. Repository lint passed after combining the two nested recorder contexts.
Inferred: The mask silently turned the test directory into an allowed one. The product guard was correct.
Next: Keep the explicit fixture permission in the full run.
Refs: tests/test_visual_native.py, tests/test_film_recorder.py

## FWPWU61 · update · 2026-12-15 02:19
Resolves: FWPW57 = held
Observed: Before the change 46 of the 54 new CLI cases failed, including corroborated warnings and keyboard uncertainty. Two additional cases accepted contradictory no-dispatch replies with nested XCTest warnings. After correction 387 mobile and related tests passed, including ordinary silent replies, direct-scratch focus, warning privacy and the review fence.
Inferred: Neither a screen change after a failed tap nor an accessibility value equal to the iOS placeholder proves a specific successful action. Contacts without a measured keyboard state must check it first. The pinned driver can omit rotation or scale.
Next: Keep the prior device recordings scoped to their own revision. This correction used no live device.
Refs: FWPW57, tests/test_mobile.py, docs/mobile.md, docs/mobile-reference-patterns.md

## FWPWU62 · update · 2026-12-15 02:22
Resolves: FWPW58 = held
Observed: Four of the five new tests failed on 1a5011a3. The writer starved a scheduled heartbeat and a failed revoke escaped past cleanup. The five checks and 254 related tests passed after 315a0d6c, including repeated cancellation, an injected failed revoke, a delayed worker and owner recheck before pruning.
Inferred: The in-process fence must precede the first yield. Keeping the original write wait off the loop and waiting for both outcomes allows cancellation to stay responsive without giving the resource to another owner.
Next: Keep the explicit recovery path on either unsafe result. The ordinary write timeout and the 50 ms check bound are unchanged.
Refs: tests/test_coordination_live_check.py, docs/desktop-coordination.md, BLW1, 315a0d6c

## FWPWU63 · update · 2026-12-15 02:26
Resolves: FWPW55 = held
Observed: The corrected two-action fixture admits one gap. An unshifted reading hold on a shifted action, missing receipt, uncertain span, interrupted take or duplicate boundary leaves no range. Independent rational arithmetic found exactly the same complete frames on all five recorded X11 command runs. The authorized Mac journey has 550 pairs of equal display timestamps and no proposed gap under the first implementation.
Inferred: A strict timebase protects the source but loses all review intervals when the recorder duplicates a frame, even for a gap well outside those repetitions.
Next: Check whether independent capture counts support complete groups of repeated frames. Keep action boundaries, all holds, uncertainty and fixed-duration editing unchanged.
Refs: DemoGeek app/src/proof_bundle/recording/review.rs, docs/experiments/film-x11-command-reuse-v1.md, FWPW44

## FWPW61 · prediction · 2026-12-15 02:26
Hypothesis: With recorder-confirmed repeats, each maximal run of equal source ticks shares one displayed image. Its entire half-open interval ends at the next distinct tick. Strictly interior groups can be proposed for review without treating repeated PTS as a new observation.
Test: Require observed repeats to match the recorder count exactly, unique ascending video PTS, ordered host ticks, contiguous frame indexes and no lost frames. Exercise boundary repeats, runs across either bound, backwards ticks, all-equal times, unmatched repeat counts and interruptions. Compare every range from the authorized local Mac and guest takes to an independent enumeration of complete source groups using exact rational timebase arithmetic.
Predicts: An uncorroborated or non-monotone clock never supplies review ranges. The Mac source can yield a range while all existing X11 intervals stay identical. No group is split and no timestamp, gate, cut or media is changed.
Against: A retained frame straddles either neighbor's uncertainty, a single repeated group is split, a malformed source is admitted, a prior valid result is lost, or a review range is treated as a proposed cut.
Refs: FWPWU63, DemoGeek app/direction/src/take_log.rs, DemoGeek app/src/proof_bundle/recording/review.rs

## FWPWU64 · update · 2026-12-15 02:28
Resolves: FWPW56 = held
Observed: 5adf51c8 serialized a controlled target-list/census overlap without admitting another client. Busy and missing identity cases refused. The new Harbor and Folio pairs all completed and verified on that build. The original interrupted Harbor attempt still has one dispatch, a closed ledger and no completed export.
Inferred: Short reads are one plausible explanation for the original refusal. That attempt did not identify a client and the primary comparison failed.
Next: Keep reuse opt-in. Preserve refusal on any extra client or unavailable census.
Refs: FWPWU59, results/film-x11-command-reuse-v1-20261215, docs/experiments/film-x11-command-reuse-v1.md

## FWPWU65 · update · 2026-12-15 02:28
Resolves: FWPW60 = held
Observed: Prior to correction ten incomplete worker receipts were accepted. The corrected host verifier checked 37 command intervals per warm run, including 11 preflights, two focus probes and nine dispatched actions. All 256 targeted tests passed, including rehashed negative cases. Each completed project reopened all eight members and rejected three individual edits.
Inferred: The host can verify membership, order and timing of the warm sequence. Only the guest can reread original preflights and the pre-projection ledger. The median diagnostic ratio was 0.7104.
Next: Preserve the guest-only evidence boundary in the runbook and keep the diagnostic separate from the stopped primary comparison.
Refs: 97ae854a, results/film-x11-command-reuse-v1-20261215, tests/test_portable_linux_proof.py, docs/linux-warm-capture.md

## FWPW62 · prediction · 2026-12-15 02:30
Hypothesis: A filmed click that only focuses a field can legitimately produce no menu diff. Two unfocused isolated reads during the approach, the exact delivery acknowledgement and a fresh focused observation on the same document and backend node can prove a specific focus change without relying on the label or click alone.
Test: First reproduce the suspected no-op through the real CLI and simulated film journey. Check an already focused field, missing backend proof, a replacement field or document, stale or ambiguous snapshots, geometry drift, an incomplete press, an unrelated wait, a private input and an unfilmed action. Run the browser holder, readback, export and isolated Chromium development tests. No desktop input or accounts.
Predicts: Only an explicit focused wait for the same eligible field with fresh before and after measurements can confirm the transition. No pending marker, other operation, input retry or unverified focus becomes a success. Existing receipts remain unchanged on disk.
Against: A positive transition on a different field, a click or matching label alone becomes proof, changing a failed delivery, persisted private content, additional input, changing a prior result or weakening the scene or readback checks.
Refs: FWPW60, results/film-x11-command-reuse-v1-20261215, python/jevdual/target_wait.py, python/jevdual/effectors/field_identity.py, tests/test_session_scenarios.py

## FWPWU66 · update · 2026-12-15 02:32
Resolves: FWPW61 = held
Observed: The Mac original contains 550 repeated source ticks and precisely 550 declared repeats across 1722 video frames. It yields 290 frames in four review ranges. All six checked X11 recordings retained their original assessments byte for byte after JSON parsing. Independent enumeration agreed on every retained frame. All 13 recording tests passed including the pinned H.264 positive, shifted and blank controls.
Inferred: Equal ticks in a monotone source can safely travel together when independently accounted for. A repeated source is still one observation regardless of how many output frames show it.
Next: Leave intervals advisory and retain the recorder count and clock requirements. No automatic edit or verdict change.
Refs: DemoGeek app/src/proof_bundle/recording/review.rs, results/film-journey-local-v1-20261215, results/film-x11-command-reuse-v1-20261215

## FWPW63 · prediction · 2026-12-15 02:36
Hypothesis: The two focus-only receipts can be confirmed under the registered route using the actual pinned CUA result and unchanged scoped observations. Unjudged sessions still cannot yield an accepted DemoGeek proof.
Test: Exercise the transferred proof validator with contradictory counts and invented focus receipts. On the committed revision run the two isolated recording arms in the focus transition registration. Check both applications, frame timing, private command stamps and the independently reopened members. Use only local checks.
Predicts: All four new receipts have a specific field_focus_changed code and agree with the session, ledger and separate readback. An original seven-confirmation run still reports failed. Clean nine-confirmation runs remain unverifiable at the session level without an external judgement.
Against: A focus claim without the matching code, confirmed action or field checks, a skipped or repeated action, changed earlier verdict, missing evidence, invalid recording, or false full proof.
Refs: FWPW62, docs/experiments/film-focus-transition-v1.md, scripts/linux/portable_proof.py

## FWPW64 · prediction · 2026-12-15 02:37
Hypothesis: A simulated Linux launch leaks three guest environment values into the parent test process. The next pinned-driver extraction then tries to create a file under the obsolete temporary directory.
Test: In the combined suite the patch command failed after 750 passing tests with a path in the earlier test_filmed_guest_journey_starts_on_a_blank_surface_then_visits_the_fixture_once. Run the two tests in sequence, assert the caller's environment survives the simulated command, then test both a normal return and an exception. Repeat the larger test group.
Predicts: The guest uses its own three values during execution only. The caller retains absent, empty, and populated settings. Native-source extraction runs without the leaked path.
Against: Any leaked value, the guest failing to use its own environment, or another failure of extraction after restoration.
Refs: tests/test_session_scenarios.py, tests/test_filmed_click_invariant.py, scripts/linux/portable_input.py

## FWPWU67 · update · 2026-12-15 02:41
Resolves: FWPW64 = held
Observed: The simulated launcher ran under its scratch settings and restored the caller on return and on exception. All 22 launch and subsequent source extraction checks passed together. The combined run with local Chromium then passed all 1459 checks.
Inferred: The patch failure came from test process environment leakage. The source patch and native driver did not need changing.
Next: Keep the failed-run regression in the cross-suite run.
Refs: b4c6b442, scripts/linux/portable_input.py, tests/test_session_scenarios.py, tests/test_filmed_click_invariant.py

## FWPWU68 · update · 2026-12-15 02:41
Resolves: FWPW62 = held
Observed: The CLI reproduction initially returned suspected_noop. With the two pre-click reads and the same-field post-click observation it confirmed the focus change. Both a status-based acknowledgement and the pinned action result with a typed effect passed. Relabelled, replaced, ambiguous, stale, private, already active and unsuccessful cases did not earn this proof. The combined run with isolated Chromium passed all 1459 checks. The separate Linux proof and journey selection passed 261 checks and the five earlier private reports reproduced unchanged.
Inferred: A menu comparison can miss a focus-only change. The isolated before and after reads supply independent evidence when the click and identity also match. This is a claim about observed field focus only.
Next: Check against the production recorder and reopened projects in FWPW63.
Refs: 1b245066, 078aabb4, tests/test_session_scenarios.py, tests/test_portable_linux_proof.py, docs/experiments/film-focus-transition-v1.md

## FWPWU69 · update · 2026-12-15 02:44
Resolves: FWPW63 = failed
Observed: Both original guests returned nine confirmed actions, two new focus codes and a verified application result. Harbor's first approach had an end post bracket of 3085792 ns. Its ledger counted six moving arrivals and three unassessed gestures. The recorder closed on EOF without accepting it. The worker exited and the guest released custody. Folio met all guest checks with seven eligible arrivals and two stationary approaches.
Inferred: All four focus changes were independently observed by the application harness. The registered first-attempt criterion includes reopening both projects. It failed because Harbor lacks an eligible recording. The measured duration includes the X11 synchronization call and does not isolate what caused the wait.
Next: Check Folio's project and one separately registered fresh Harbor diagnostic. Preserve the failure and the two millisecond cap.
Refs: 078aabb4, python/jevdual/take_events.py, python/jevdual/linux_x11_pointer.py, docs/experiments/film-focus-transition-v1.md

## FWPW65 · prediction · 2026-12-15 02:44
Hypothesis: The excess final post duration is intermittent. The same code can independently verify focused fields, reported actions, cursor pixels and project identities on both layouts.
Test: Reconcile the first Folio export. Perform exactly the registered fresh Harbor diagnostic. Compare the unopened originals with the reopened projects, tamper controls and recorded command brackets. Independently enumerate complete review intervals around confirmed receipts from the original timebases.
Predicts: Both usable takes show two confirmed focus changes and one save each. Seven moving arrivals align to the measured cursor, the two stationary actions produce no invented arrivals, and all eight intervening gaps have conservative review intervals. A local unjudged completion remains unverifiable.
Against: Disputed identity, another missing mandatory arrival, lost custody, failed project check, any automatic promotion to a verified demonstration or overlap with an action.
Refs: FWPW63, docs/experiments/film-focus-transition-v1.md, scripts/linux/portable_proof.py

## FWPWU70 · update · 2026-12-15 02:47
Resolves: FWPW65 = held
Observed: Both accepted takes reopened each of the eight original members, rejected all three edits and independently verified 37 command brackets. Each had nine confirmed effects, two focus transitions, seven of seven moving arrivals aligned at zero frames and two stationary gestures. Independent enumeration agreed on all eight gaps for each take. The session verdict remained unverifiable and capture verification remained incomplete.
Inferred: The prior overrun was intermittent. Its cause is unknown. A real focus transition can be proven even when a later or unrelated recording fails. Complete review intervals preserve all intended holds but may contain useful activity.
Next: Keep the original failed first-attempt decision. Evaluate an independent movement-only example under a profile whose timing registers G7.
Refs: 078aabb4, 9ef138d5, results/film-focus-transition-v1-20261215, docs/experiments/film-focus-transition-v1.md

## FWPW66 · prediction · 2026-12-15 02:48
Hypothesis: The standalone panel fixture can use the Linux operator and the existing isolated filter action sequence with the efficient profile. The guest can distinguish this operation from a form journey with no extra controls, label shortcuts or weaker evidence.
Test: Add a guarded guest mode for each layout, sharing the original scroll, reacquisition and late observation code. Exercise mode mixups, wrong profile, changed scene, stale result, incomplete markers and altered proof evidence. Run the film, Linux and browser suites. Then run the registered first attempts on a clean committed revision.
Predicts: Both actions use the actual target width, and all movement and capture criteria applicable to a single display are assessed and pass on both layouts. No failed or unjudged session gains an overall success verdict. Existing modes retain their contracts.
Against: Missing or manufactured arrivals, unsupported timing, a new permissive route, a changed original result or any failure of the registered criteria.
Refs: docs/experiments/film-filter-linux-efficient-v1.md, evals/film_take/workflow.py, scripts/linux/portable_capture.py, results/film-focus-transition-v1-20261215

## FWPW67 · prediction · 2026-12-15 02:52
Hypothesis: The targeted wheel branch throws away the measured control size when selecting the same center point as a viewport scroll. Passing the already admitted bounds lets the planner use the correct width while preserving every delivery guard.
Test: Exercise the isolated browser bridge with a shifted window, a valid anchored panel, target-aware, legacy and viewport requests. Check frame and pointer, drift and missing-reply cases, then run local Chromium. Confirm the measured rect in the registered panel trace.
Predicts: A measured 80 by 40 control now reaches the planner at that size on named profiles. Both axes match the old endpoint. Legacy and unanchored scroll keep the original one-point marker. A changed control still refuses before wheel delivery.
Against: A changed dispatch point or recipient, accepting a moved field, resizing the synthetic viewport anchor or recording a width unrelated to the control.
Refs: python/jevdual/filmed_scroll.py, tests/test_filmed_scroll.py, docs/experiments/film-filter-linux-efficient-v1.md

## FWPWU71 · update · 2026-12-15 02:52
Observed: The early legacy return in the outer wheel driver refuses before computing an anchor. The preceding prediction incorrectly grouped legacy with unanchored input.
Inferred: Preserve the existing legacy refusal with no approach. Only an admitted viewport request retains the one-point marker.
Next: Check all three paths against the corrected contract before the live registration.
Refs: FWPW67, python/jevdual/filmed_scroll.py

## FWPW68 · prediction · 2026-12-15 02:56
Hypothesis: Verified command stamps plus exported action intervals permit exact, private accounting of all eight gaps without conflating them with pointer movement or requested holds.
Test: Verify a controlled example including blocked focus probes. Inject timing overlap, reordered, missing and contradictory action rows. Add an opt-in summary to the Linux proof reader. Compare fresh projections of all four eligible exports with their earlier published reports before applying the registered gap analysis.
Predicts: All totals agree to the nanosecond and no identifier or time origin appears. Missing evidence or a malformed sequence is refused. The default output remains byte-equivalent.
Against: A negative, overlapping or unassigned duration, any unknown action, stale evidence accepted, changed existing verdict or leaked source information.
Refs: docs/experiments/film-gap-accounting-v1.md, evals/film_take/warm_commands.py, scripts/linux/portable_proof.py

## FWPWU72 · update · 2026-12-15 03:01
Resolves: FWPW67 = held
Observed: Five anchored profile cases first showed the synthetic one-point square. After the fix the bridge retained the full measured 80 by 40 bounds at a fractional, negative display origin with the identical hit point. Both legacy cases still refused and unanchored points retained their marker. The focused group passed 331 checks including Chromium. Both live layouts then exported a 42 point effective width on both movements.
Inferred: Width was lost between location and planning. The larger bounds can be used without changing the chosen coordinate or the delivery checks.
Next: Retain the true-width tests independently of recorder timing.
Refs: FWPWU71, d3c1223e, results/film-filter-linux-efficient-v1-20261215

## FWPWU73 · update · 2026-12-15 03:01
Resolves: FWPW66 = failed
Observed: The combined film and Linux suite passed 1487 checks. Both first attempts confirmed the selection and both qualified for capture. All four moving arrivals aligned at zero frames. G7 passed twice. Folio's second 60 ms dwell contained only one distinct display instant so G5 was unassessed. One of the two met all registered gates.
Inferred: A fixed hold shorter than two frame periods cannot reliably yield two samples. Capture verification and complete presentation assessment have different requirements.
Next: Test whether a declared capture rate can guide a voluntary minimum dwell with the same existing frame evaluator.
Refs: af0ebccf, docs/experiments/film-filter-linux-efficient-v1.md, results/film-filter-linux-efficient-v1-20261215

## FWPWU74 · update · 2026-12-15 03:01
Resolves: FWPW68 = held
Observed: Across all 32 intervals, every duration matched the original action boundaries exactly. Missing, altered and overlapping intervals were refused. Time translation left the results unchanged. The default projection matched existing reports. The separate experiment's majority prediction failed. Host time outside command brackets took 66.71 percent.
Inferred: The unexplained host category is the next measurement target. Command reuse and CLI startup alone cannot address this cost.
Next: Measure recorder checks and contention directly. Preserve one-command-at-a-time delivery and current authorization.
Refs: d869fb63, docs/experiments/film-gap-accounting-v1.md, results/film-gap-accounting-v1-20261215

## FWPW69 · prediction · 2026-12-15 03:03
Hypothesis: A synthetic click acknowledgement prefix can also occur when a dialog interrupted the sequence. DOM activeElement alone can remain set when the page loses keyboard focus. Both ambiguities can be excluded without affecting a measured successful press.
Test: Reproduce each through simulated field clicks, an isolated driver acknowledgement, and post-receipt ledger checks. Exercise failed status, a real partial after down, missing or false page focus, unsupported input, a late scene change and mismatched observation predicates. Use a confirmed plain-field indicator from the existing isolated identity read rather than the projected role alone. Recheck the prior projects, binder, typing and Chromium tests.
Predicts: A dialog or unsupported reply cannot create a press marker. A proved partial down stays distinguishable. No interrupted or page-blurred input can earn field_focus_changed. A focused predicate must agree on both projections. The registered earlier clean exports remain usable.
Against: Losing an acknowledged complete press, claiming an unknown press, mistake on a password, accepting a mislabeled predicate or changing prior verdicts.
Refs: 1b245066, 078aabb4, tests/test_session_scenarios.py, tests/test_filmed_page_pointer.py, python/jevdual/effectors/field_identity.py

## FWPW70 · prediction · 2026-12-15 03:07
Hypothesis: The foreground recorder's guarded snapshots can be measured in the guest independently of the asynchronous observer, then joined exactly to the verified host command intervals.
Test: Add opt-in instrumentation local to the private X11 guest. Test scheduling, nested or interrupted checks, background activity, malformed private files, unexpected command overlaps, and an unchanged run with instrumentation off. Perform the two registered dev arms and compare the host and ledger projection against the original.
Predicts: The measured phases sum to each check. Checks in all eight gaps fit entirely between the command brackets. Verification and the release decisions remain unchanged. No private content crosses into the totals.
Against: Altered verification behavior, false attribution to a different thread or an unsound, partial or overlapping interval, extra input or exposure of private evidence.
Refs: docs/experiments/film-guard-timing-v1.md, scripts/linux/portable_gaps.py, evals/film_recorder/__init__.py

## FWPWU75 · update · 2026-12-15 03:08
Observed: A combined test run stopped after 1461 passes. The catalog interleaving scenario bypasses the guest window constructor and its simulated observer lacked the newly explicit profile. The new live modes constructed the real observer successfully.
Inferred: The fixture no longer matches the production observer. A default in the production guard would hide uninitialized state.
Next: Construct the observer through the real initializer and rerun the concurrency assertion.
Refs: FWPW66, FWPW69, af0ebccf, tests/test_session_scenarios.py

## FWPW71 · prediction · 2026-12-15 03:08
Hypothesis: Using the normal observer constructor with a synthetic loopback URL will retain the exact catalog interleaving contract and initialize the guarded profile correctly.
Test: Rerun the reader versus observer scenario with the existing mock Chromium census and unchanged expected close then scan sequence, plus the broader suites.
Predicts: The simulated target read closes before the recorder scans. A second controller is still refused by the negative controls.
Against: A new production exception, bypass, reordered census or acceptance of a second controller.
Refs: FWPWU75, tests/test_session_scenarios.py, tests/test_portable_linux_capture.py

## FWPWU76 · update · 2026-12-15 03:13
Resolves: FWPW69 = held
Observed: Twelve pre-fix negative cases exposed the unsupported press and focus evidence. The corrected matrix passed 1596 cases, including the driver, session, ledger, export and Chromium tests. Seven earlier X11 proofs still matched on re-read. One negative browser fixture needed to hide its field after the initial focus, and the dialog was stopped at refusal before projection.
Inferred: An eligible click can still produce press evidence. A dialog, invalid response, lost keyboard focus, unsupported field or inconsistent receipt cannot prove that effect. Browser checks establish state, with no claim about what viewers notice.
Next: Recheck the new focus evidence in the two registered recorder runs.
Refs: FWPW69, f0481a7c, 529b7d4a, tests/test_filmed_page_pointer.py, tests/test_session_scenarios.py

## FWPWU77 · update · 2026-12-15 03:13
Resolves: FWPW71 = held
Observed: The real observer constructor fixed the catalog fixture. The 33 focused controls and then all 1596 combined cases passed. The reader closes before inspection and second-controller refusals remain in force.
Inferred: The fixture was stale. No change to ownership or admission was needed.
Next: Retain both exclusion and close-order controls when measuring the foreground guard.
Refs: FWPW71, 09158449, tests/test_session_scenarios.py, tests/test_portable_linux_capture.py

## FWPW72 · prediction · 2026-12-15 03:15
Hypothesis: An explicit nominal rate can extend the two measured movement dwells in a standalone filter rehearsal while retaining the original route and independent clock and frame checks.
Test: Register two new guest modes with an explicit rate. Verify the declaration, profile floor, evidence and independent timestamps in both positive and negative tests, including absent, mislabeled or conflicting records, and recheck earlier unmarked proofs. Reopen and independently decode both registered recordings.
Predicts: Both new guest modes demand 30 fps and 0.10 s, with a 0.06 s base and three-frame planning floor. Existing modes stay at their base. Each measured interval on the new recordings has at least two distinct in-range display instants, meets G5 and passes the other registered requirements.
Against: An altered default, an accepted missing or inconsistent field, a failed guard, an unverified application, a single-instant dwell or any missed gate.
Refs: docs/experiments/film-filter-frame-dwell-v1.md, scripts/linux/portable_proof.py, results/film-filter-linux-efficient-v1-20261215/report.md

## FWPWU78 · update · 2026-12-15 03:17
Resolves: FWPW70 = held
Observed: All 166 focused cases passed, then 146 with an explicit 022 umask after the private write change. Both first attempts at 29e677b3 confirmed the nine effects. All 11 private hashes per layout matched. DemoGeek reopened eight members per project, rejected the three edits and aligned all 14 moving arrivals. The 126 whole calls in 58 intervals added up exactly and the independent frame grouping found eight review windows per take.
Inferred: Foreground checking accounted for 99.35% of the time outside the command brackets within the action gaps. The scene check dominated. Time preceding the guard includes lock wait and other work. No single bus operation has yet been timed.
Next: Assess back-to-back checks separately with fresh command, custody and release checks preserved.
Refs: FWPW70, 29e677b3, results/film-guard-timing-v1-20261215/report.md, scripts/linux/portable_check_timing.py

## FWPWU79 · update · 2026-12-15 03:20
Resolves: FWPW72 = held
Observed: The opt-in Linux modes and producer passed 371 focused controls. Re-reading the prior 60 ms records matched exactly. At 0329ee35 all four dwells included three distinct frame times and passed G5. Both capture verdicts were verified and every applicable gate passed. Both apps verified the 400 px panel displacement and the single selection. Both projects reopened and rejected all three altered members.
Inferred: A declared 30 fps planning floor makes these efficient approaches measurable on the tested recorder. The declaration does not establish any clock or frame evidence.
Next: Keep the explicit request optional and keep decoding actual dwell windows. The first pair cannot establish viewer preference.
Refs: FWPW72, fe96ee14, 0329ee35, results/film-filter-frame-dwell-v1-20261215/report.md

## FWPW73 · prediction · 2026-12-15 03:21
Hypothesis: In the Linux warm recording guest, the command wrapper already checks the same recorder before every look, preflight and do. A custody-only outer check at the two immediately repeated sites can preserve the mandatory guard ordering and shorten gaps.
Test: Exercise the opt-in mode with an absent recorder, injected refusals, client census, warm subprocess, timing and cleanup controls. Run the registered paired comparison with independent project reopens, application and video checks.
Predicts: Each candidate retains a successful foreground inspection before every in-take command, both post-dispatch checks and the independent background observer. In the eight gaps this accounts for 45 calls. Both layouts improve, reaching the registered pooled ratio of at most 0.90.
Against: Admission without a fresh inspection, duplicate dispatch, accepted incomplete evidence, any guard failure, unchanged or increased pauses or a missed timing criterion.
Refs: FWPWU78, docs/experiments/film-command-guards-v1.md, evals/film_take/journey.py, scripts/linux/portable_capture.py

## FWPWU80 · update · 2026-12-15 03:23
Observed: The first simulated control failed guard_outside_gap. The guest fixture uses explicit CLOCK_MONOTONIC via clock_gettime_ns for all command stamps. On this Mac time.monotonic_ns() uses a different epoch, over 400,000 seconds apart. The earlier real Linux timestamps fitted exactly.
Inferred: On a simulated Linux guest, naming the same OS clock for guard and command stamps is necessary. Projecting unverified offsets would be unsafe.
Next: Read the named clock explicitly. Keep all interval checks and prior Linux evidence unchanged.
Refs: FWPW73, python/jevdual/pointer_trace.py, tests/test_portable_linux_warm.py

## FWPW74 · prediction · 2026-12-15 03:23
Hypothesis: Selecting CLOCK_MONOTONIC by name for the Linux-specific check recorder will put its timestamps on the exact warm command timebase under simulation.
Test: Rerun full simulated operator workflows for both schedules on both layouts, retaining the original checks for malformed and missing stamps. Reconcile earlier guest recordings.
Predicts: Every foreground timestamp falls in the original command gaps. Re-hashing a file with a deleted check still fails. Earlier Linux results remain byte reproducible.
Against: Any changed timestamp needs an offset, overlaps a command, or makes missing evidence look complete.
Refs: FWPWU80, scripts/linux/portable_check_timing.py

## FWPWU81 · update · 2026-12-15 03:23
Observed: After selecting the explicit clock, all timestamps joined. The exact call-count assertion still failed. Replaying the comparator on the original Harbor Linux stamps found all 68 expected calls in their expected intervals. The list of candidate intervals also included one zero-count look to preflight before take begin.
Inferred: A structurally present pre-take interval has no recording. Its mandatory count is zero, which differs from omitting it when comparing dictionaries. The interval must still reject any inserted measurement.
Next: Include an explicit zero in the expected schedule for the initial preparation and run both layouts.
Refs: FWPW73, FWPW74, scripts/linux/portable_check_timing.py, tests/test_portable_linux_warm.py

## FWPWU82 · update · 2026-12-15 03:26
Resolves: FWPW74 = held
Observed: Nine focused paired-schedule and interruption tests and then all 753 recorder, guest, workflow and notebook cases passed. Four catalog and observer scenarios also passed. Both prior real projects produced the same guard timings. The explicit schedule matched the original 68 foreground calls per take including the pre-first and post-last checks.
Inferred: Reading the declared clock fixes simulation without a compensating offset. Exact counts also distinguish the two schedules and reject a rehashed missing check.
Next: Proceed with the live guest comparison and retain the older raw evidence.
Refs: FWPW74, FWPWU81, tests/test_portable_linux_warm.py, results/film-guard-timing-v1-20261215/summary.json

## FWPWU83 · update · 2026-12-15 03:31
Resolves: FWPW73 = failed
Observed: The Harbor control and candidate stopped on client_scan_unavailable after six and nine confirmed actions. Both closed the ledger and released custody without an export. Both Folio projects reopened and the schedule changed from 63 to 45 checks. Candidate pauses totaled 24.275 s against 23.385 s with the existing schedule. Its longest check lasted 2.655 s and it missed G2 and G3.
Inferred: The paired ratio is undefined. Reducing the count did not ensure an improvement. A scan failure cannot be reclassified as evidence that the holder was alone.
Next: Preserve the default and reproduce the in-flight inspector connection race separately. Keep the exact schedule comparison available as a diagnostic.
Refs: FWPW73, e6f3fa74, results/film-command-guards-v1-20261215/report.md

## FWPW75 · prediction · 2026-12-15 03:31
Hypothesis: A holder-internal read can close a short /json/version connection or a temporary field-reader socket during the recorder's client census, even though the separate /json/list read is serialized. This can make an established client impossible to attribute. A census missing an inode is incomplete whether or not another process denied access.
Test: Reproduce the overlap in the simulated session scenarios with the real reader and recorder guard and a blocked synthetic endpoint. Demonstrate the partial inode result on synthetic procfs. Protect the bounded discovery and normal reader shutdown intervals in a detached guest without pausing the observer across field reads, wheel input, waits or user input. Recheck interruption, changed directory, contended lock, missing client, genuine second client, browser regressions and exact release. Do not assume the live failure's cause from the interleaving alone.
Predicts: The observer cannot inspect during the short connection teardown, still refuses uncertain ownership and never accepts a partial match. The guard remains available throughout the long middle of the read. Disabled guests retain their normal discovery behavior.
Against: Ignoring an unidentified socket, holding the guard through an interaction, replaying an action, accepting a negative control or leaking a reader after an exception.
Refs: FWPWU83, python/jevdual/effectors/typed_input.py, python/jevdual/browser_session_holder.py, tests/test_session_scenarios.py

## FWPW76 · prediction · 2026-12-15 03:35
Hypothesis: The reader lifetime correction can retain the established-controller requirement on both layouts while leaving the full command and observer schedules in place.
Test: After negative and positive synthetic controls, run the registered two new Linux guest attempts on fresh sessions. Independently reconcile the media, private command and guard stamps, application state and project receipts.
Predicts: Two complete exports with 63 in-gap foreground checks each, no incomplete controller census and seven decoded arrivals per take.
Against: A second or unknown client accepted, a guard refusal or missing check, any interrupted session, a failed project or a replay.
Refs: FWPW75, docs/experiments/film-holder-readers-v1.md, results/film-command-guards-v1-20261215

## FWPWU84 · update · 2026-12-15 03:35
Resolves: FWPW75 = held
Observed: Before the fix both discovery and shutdown triggered client_scan_unavailable in the simulated field inspector. With one vanished inode the procfs reader returned the holder alone. The simultaneous middle read correctly admitted a scan. After the fix all four controls and 363 browser and recorder checks passed, including genuine second clients, damaged inputs, busy guards and interruption cleanup.
Inferred: Discovery and final close must be serialized with a detached recording census, while the field read stays inspectable. Any established socket left unattributed invalidates this scan. The synthetic fault is a plausible mechanism, without proof of the cause of the two previous refusals.
Next: Reopen and independently inspect both new operator attempts.
Refs: FWPW75, tests/test_session_scenarios.py, tests/test_portable_linux_capture.py, python/jevdual/effectors/typed_input.py

## FWPW77 · prediction · 2026-12-15 03:37
Hypothesis: The short discovery surface lost mobile when the full catalog added it. The scratch swipe example and iOS operator handoff currently invite refused actions. Clear surface discovery and platform-specific examples can match the actual parser and the existing delivery boundary without changing permissions or action outcomes.
Test: Exercise ordinary help, default tools, default schema, explicit full catalog and mobile discovery without a connected device. Parse the documented action examples against the CLI and cross-check their directional and keyboard claims with the public scratch receipts. Preserve the brief byte limits and uncertainty cases.
Predicts: A user can find the scratch-only surface without full detail. The examples use a 15 percent upward finger gesture, distinct input and observation scopes, a total wait budget and a separately authorized direct iOS exception. No live request serves as a test.
Against: Missing or contradictory commands, an example outside the existing grant grammar, unbounded wait, excessive catalog size or an unsupported qualification claim.
Refs: docs/mobile.md, docs/mobile-reference-patterns.md, python/jevdual/agent_cli.py, results/mobile-scratch-20261214/summary.json

## FWPWU85 · update · 2026-12-15 03:40
Resolves: FWPW76 = failed
Observed: Harbor reopened with all nine effects and seven aligned arrivals, 37 commands and 63 measured checks. Folio refused the ninth action with zero posts and no specific retained reason. Both released custody and neither reported a controller scan refusal.
Inferred: The controller interleaving correction survived these cases, but the two-project criterion failed. The evidence cannot assign the Folio refusal to a specific motion check.
Next: Project known stop families separately from an unknown condition. Measure the cost of fresh viewport checks without live input.
Refs: FWPW76, c786f449, results/film-holder-readers-v1-20261215/report.md

## FWPWU86 · update · 2026-12-15 03:40
Resolves: FWPW77 = held
Observed: Both examples parsed with the existing grants and the corrected upward 15 percent swipe. Brief tools and schema now include the mobile surface. The initial test expected a top-level qualification, but the JSON envelope carries the offline status inside data. All five discovery and brevity tests passed with the envelope checked separately.
Inferred: The mobile commands can be found without a full tool listing, and the scratch guide reflects the two actual driver paths. This adds no runtime qualification.
Next: Cover any later presentation options in the same guide after their offline tests.
Refs: FWPW77, tests/test_mobile_discovery.py, docs/mobile.md, results/mobile-scratch-20261214/summary.json

## FWPW78 · prediction · 2026-12-15 03:41
Hypothesis: Static stop codes can distinguish stalled, cancelled and contended approaches on future failed guest attempts without exposing coordinates or driver text.
Test: Check motion projections on known, unknown, non-string and truncated outcomes. Keep successful and stationary projections identical and re-read earlier complete projects.
Predicts: Only a bounded vocabulary is exported on a failed approach. No raw value reaches the receipt and no failure changes verdict.
Against: A raw diagnostic, a failed attempt reported as arrived or any change in a successful legacy projection.
Refs: FWPWU85, scripts/linux/portable_input.py, python/jevdual/drag.py

## FWPW79 · prediction · 2026-12-15 03:41
Hypothesis: The existing scene checker and a measured accessibility bus can partition fresh browser scene time on an isolated X11 host without altering admission, evidence or application state. The new stricter display and extent checks can pass on that guest.
Test: Verify the measurement code on simulated bus probes including a changed and incomplete scene, unknown method, changed owner and invalid elapsed times. Run the registered real caption preflight with paired scene observations.
Predicts: Every observation has the same verdict, measured time and counts add up, the app and pointer remain unchanged and the instrumentation ratio lies between 0.85 and 1.15.
Against: Admission changes, a missing check, an input, exposed arguments, inconsistent duration or overhead outside the registered limits.
Refs: FWPWU85, f4934282, docs/experiments/film-viewport-cost-v1.md

## FWPWU87 · update · 2026-12-15 03:43
Resolves: FWPW78 = held
Observed: The bounded motion codes and viewport tests passed in a 219-case selection. Unknown, truncated and non-string outcomes projected as unclassified. A contention detail was reduced to its fixed category. Re-reading the earlier complete X11 measurement and frame-aware filter pairs matched.
Inferred: A future interrupted take can distinguish the major recorded stop categories. No additional evidence exists for the earlier Folio stop.
Next: Keep the stop reason diagnostic only.
Refs: FWPW78, 479801db, tests/test_portable_scene_timing.py

## FWPWU88 · update · 2026-12-15 03:43
Resolves: FWPW79 = held
Observed: At 479801db all 16 scene checks, caption preflight and cleanup passed. The pointer, page and action logs were unchanged. Eight measured walks each included 237 state, 237 role and 477 ownership calls. Accessibility took 89.49% of scene time, and ownership 23.34%. The instrumentation ratio was 1.030.
Inferred: Repeating proof of the same unique bus owner in a single viewport walk is worth measuring separately. Display and extent guards did not block this guest.
Next: Exercise an observation-local ownership proof and keep the live state, extent, role, identity and child probes.
Refs: FWPW79, 479801db, results/film-viewport-cost-v1-20261215/report.md

## FWPW80 · prediction · 2026-12-15 03:43
Hypothesis: Repeated AT-SPI owner checks of the same unique bus name within a single observed browser scene can be bracketed without dropping any node or trusting an alias on another observation.
Test: Exercise the owner map and rechecks against forged/malformed refs, changing process and bus identity, aliases, disappearance, cycles, deadlines and a second observation. Compare both variants on fresh scene checks in the registered isolated X11 caption preflight.
Predicts: Only the redundant owner reads fall away. A new observation and a final recheck both require live ownership evidence. The paired median scene ratio is at most 0.90, and controls and cleanup pass.
Against: Accepting a changed owner, skipping another probe, sharing evidence between walks or failing the time or coverage rule.
Refs: FWPWU88, docs/experiments/film-viewport-owner-v1.md, python/jevdual/linux_ax.py, python/jevdual/linux_filmed.py

## FWPWU89 · update · 2026-12-15 03:49
Resolves: FWPW80 = held
Observed: 551 offline tests passed. At 86fd2d85 the 24 real scene reads all passed with identical node counters. Median paired ratio 0.7612 and 477 to seven owner calls. An initial resize preceded the sample. Both measurement boundaries agreed and no action occurred.
Inferred: Bracketing exact unique names is supported for one isolated X11 browser walk. Aggregate since-load activity includes startup and is a different interval.
Next: Adopt this on that basis only and recheck the full recorded workflow.
Refs: FWPW80, results/film-viewport-owner-v1-20261215/report.md, tests/test_linux_viewport_owners.py

## FWPW81 · prediction · 2026-12-15 03:49
Hypothesis: The scoped owner proof can serve the real isolated X11 browser reader while keeping the other desktop and injected boundaries unchanged.
Test: Select each window basis, include injected readers on X11, and exercise successive default walks with changed document and process identity. Run the existing Linux and timing suites.
Predicts: Only the uninjected isolated X11 browser uses the bracket. A later walk observes a changed document or owner. Comparison arms stay explicit and both members of the instrumentation check use the same default algorithm.
Against: Any change of the other readers, a stale observation accepted, or a missing bracket at a successful X11 admission.
Refs: FWPWU89, python/jevdual/linux_filmed.py, scripts/linux/portable_scene_timing.py

## FWPWU90 · update · 2026-12-15 03:50
Resolves: FWPW81 = held
Observed: 933 Linux, portable and notebook checks passed and 31 platform cases skipped. The default isolated X11 reader uses the bracket, including the corresponding timing arm. Injected readers and both Hyprland bases retained their original configuration. Fresh process and document changes refused.
Inferred: The selection boundary is correct on these controls. Concurrent recording still needs a separate real check.
Next: Exercise fresh full journeys on both layouts.
Refs: FWPW81, tests/test_linux_viewport_owners.py, tests/test_portable_scene_timing.py

## FWPW82 · prediction · 2026-12-15 03:50
Hypothesis: Isolated X11 browser scene checks can bracket their ownership proof for the duration of each live walk while preserving complete delivery and verified recordings on both layouts.
Test: Use the committed warm Harbor and Folio arms once each with the original guard schedule. Reopen each complete take in the real consumer and check the decoded track, effects, stamps, motion gates and refusal controls.
Predicts: Two independently reopened projects on first attempts. Each retains all nine effects including both focus transitions, one save, guard and cleanup evidence, seven aligned moving arrivals, two stationary observations and three refused edits.
Against: One or more missing projects or unmet conditions. No speedup claim follows from a complete take.
Refs: FWPWU90, docs/experiments/film-viewport-journey-v1.md

## FWPW83 · prediction · 2026-12-15 03:50
Hypothesis: The new mobile lane and pacing options can be shown in the main CLI and scratch guide without widening the supported surfaces or implying measured contact timing.
Test: Parse the guide's bounded pan on both ID conventions and verify operation grants, default behavior, explicit request bounds and total wait semantics against the real CLI and offline receipts.
Predicts: Both guides agree with mobile capabilities and help. Default travel is unchanged and the new example requests the explicit lane and duration. The existing dismissal, scope and contradictory-response controls pass together.
Against: A guide command fails to parse, the CLI implies a fresh budget after the initial read, or a timing request substitutes for physical contact evidence.
Refs: FWMSS1, MPSL1, MPSL2, docs/mobile.md, tests/test_mobile_discovery.py

## FWPWU91 · update · 2026-12-15 03:54
Resolves: FWPW82 = held
Observed: Both first attempts at 89a03d48 reopened. Each had nine verified effects, two focus transitions, one save, 37 command stamps, 63 foreground checks, clean release and three refused edits. All fourteen moving arrivals aligned with zero frames of lag. Stationary approaches and G7 remain unassessed.
Inferred: The scoped X11 owner proof is compatible with these recordings. The 3.68 s longest Harbor foreground interval included 1.61 s before guard entry. Aggregate data cannot directly prove the spacing of background samples.
Next: Keep the paired static speed result separate from recorded compatibility and examine the recorder deadline on delayed checks.
Refs: FWPW82, results/film-viewport-journey-v1-20261215/report.md

## FWPWU92 · update · 2026-12-15 03:54
Resolves: FWPW83 = held
Observed: The mobile discovery, action, pacing, safety, export and notebook tests passed together, including parsing the examples with each platform's identifier prefix and checking the actual help and capabilities. The documented requested pan and contact lane do not change the defaults.
Inferred: The combined interface is consistent on the synthetic fixtures. The earlier live app data does not measure the explicit duration or new lane.
Next: Keep this distinction in the platform matrix.
Refs: FWPW83, tests/test_mobile_discovery.py, docs/mobile.md, docs/unified-cli.md, docs/mobile-interchange.md

## FWPW84 · prediction · 2026-12-15 03:55
Hypothesis: A polling watchdog alone can miss an expired observation if the polling thread is delayed until after an in-flight check resets the last success time. A timeout concurrent with a status reply may also be hidden from the caller of that check.
Test: Drive Recording and OperatorRecording with controlled monotonic time and stalled fake observers, including delayed entry, a stalled guard, a late status, the exact three- and 600-second boundaries, orderly shutdown and a concurrent revoke. Run before and after a synchronous completion fence. Verify a count and maximum gap only after clean monitoring.
Predicts: Before correction, a delayed observer can renew an expired interval or return from a revoked check. Afterward those checks refuse, abort once and never release a successful health report, while successful overlapping checks count only the gaps between completed observations.
Against: No initial reproduction, any late success, a hung cancellation, double abort, unredacted health data or a change to the actual limits.
Refs: FWPWU91, evals/film_recorder/__init__.py, scripts/linux/portable_capture.py

## FWPW85 · prediction · 2026-12-15 03:57
Hypothesis: The efficient profile with a declared 30 fps moving dwell can retain verifiable timing across the full nine-action X11 workflows and the synchronous guard can qualify observation spacing on each.
Test: Reject missing, edited and relabeled rate, stationary and observer evidence offline. Run one registered capture per layout, then independently decode and reopen the original files and attempt the existing edits.
Predicts: Both first attempts pass all required moving-motion gates, keep two stationary approaches unassessed and satisfy the full registered application, release, observer and original-file controls.
Against: Any required gate failing or lacking evidence, dropped frames, a missing project or any attempt that stops short of a required check.
Refs: FWPW84, FWPWU91, docs/experiments/film-journey-frame-dwell-v1.md

## FWPWU93 · update · 2026-12-15 03:58
Resolves: FWPW84 = held
Observed: All ten delayed expiry and concurrent revoke cases failed before the change. All sixteen deadline and clean-exit tests and 622 combined recorder, journey, Linux and notebook checks passed after it. Deadlines now apply on entry, after the guard and on accepting the status reply. Clean monitor reports contain three integers only.
Inferred: The polling thread can remain independent of a stalled guard without allowing an expired observation to reset its clock. A foreground interval alone cannot tell whether another thread completed a check.
Next: Validate the emitted aggregate in the new full journey study.
Refs: FWPW84, tests/test_film_recorder_deadline.py, scripts/linux/portable_proof.py

## FWPWU94 · update · 2026-12-15 04:05
Resolves: FWPW85 = held
Observed: After teaching the test recorder to model the declared rate and actual dwell, 564 offline checks passed. Both first attempts at 590d8b7a confirmed all nine effects and reopened eight members. G1–5 and G7–9 passed, with G6 inapplicable. All fourteen moving arrivals aligned at zero frames of lag. Maximum observer gaps were 536.19 and 479.83 ms. Each three-edit set was rejected.
Inferred: The 30 fps efficient route has support on both layouts. Two stationary typing steps remain unassessed per take. The independent full proof stays unjudged. Both layouts still have substantial reviewable time between actions.
Next: Keep the raw timing and the opt-in profile. Do not draw viewer conclusions.
Refs: FWPW85, results/film-journey-frame-dwell-v1-20261215/report.md, docs/linux-warm-capture.md

## FWPW86 · prediction · 2026-12-15 04:06
Hypothesis: The integrated browser, gesture, proof, mobile, Linux and worker changes can coexist in the main checkout with the pinned browser and native dependencies installed, including under a private default umask.
Test: Run the full non-live Footwork suite, disposable Chromium suite, Ruff, notebook, contract, diff and package checks. Exercise DemoGeek library, agent and independent video tests offline with operator-takes enabled and compatibility without the feature.
Predicts: All applicable tests pass at an integrated revision. The changed file set is clean of whitespace errors. Default offline workflows and the unchanged three-member legacy proof remain supported.
Against: A regression, an undisclosed skipped prerequisite represented as coverage, a contract drift or a working tree mixed with unrelated project changes.
Refs: CONTRIBUTING.md, tests/contract/test_recorded_take.py, tests/test_notebook.py, docs/take-export.md

## FWPWU95 · update · 2026-12-15 04:20
Resolves: FWPW86 = failed
Observed: At ef9aaa5b the private-umask run passed 8341 and skipped 510. The runtime audit test alone failed at its supposedly public directory. DemoGeek's default check, operator library, media library, agent, Clippy and thirteen explicit recording cases passed, including independent decoding. The browser opt-in and final packaging checks still need completion.
Inferred: The audit fixture requests 0755 through mkdir. A restrictive umask is expected to turn this into a valid private directory, the opposite of this negative control.
Next: Reproduce both modes explicitly. Set the intended permissions in the fixture and recheck the integrated package.
Refs: ef9aaa5b, tests/test_capability_install_isolation.py, tests/contract/test_recorded_take.py

## FWPW87 · prediction · 2026-12-15 04:20
Hypothesis: The installed-runtime audit refusal works under either default umask when the fixture actually presents a public directory.
Test: Run the single audit test with umask 077 and 022 before changing the fixture. Set mode 0755 explicitly and repeat both, then run the entire integrated offline and opt-in disposable browser suites, notebook, lint, whitespace and package checks with the local pinned dependencies.
Predicts: Only the private-umask case fails before correction. Both pass afterwards without a production permission change. All available checks pass and new harness changes do not regress default behavior.
Against: The audit writes to genuinely public storage, either mode continues to fail, the integrated build breaks, or the opt-in checks expose a regression.
Refs: FWPW86, tests/test_capability_install_isolation.py, python/jevdual/capability/runtime.py

## FWPWU96 · update · 2026-12-15 04:50
Resolves: FWPW87 = failed
Observed: Both audit modes passed with explicit fixture permissions. At 0ac2f83e the opt-in Chromium marker passed 211 tests with six skips. The f6627a36 integrated suite had 8418 passes, 510 skips and one failure in the simulated unmeasured focus transition. The request was marked confirmed.
Inferred: The simulated fault is conditional on the last item in an event log that the independent recorder also appends to. A status reply between the command and the measurement could suppress the intended fault.
Next: Interleave a real helper-status notification in the fake runner and check that missing evidence still forces an unconfirmed result. Keep production verification and recorder frequency fixed.
Refs: 0ac2f83e, f6627a36, tests/test_session_scenarios.py, tests/test_film_take.py

## FWPW88 · prediction · 2026-12-15 04:50
Hypothesis: Interleaved helper status can skip a test-only fault because the synthetic driver uses a shared event log for command identity.
Test: Force a simulated status notification between a click and the follow-up location check in the unmeasured and moved cases. Run the affected scenarios before replacing command identification with a synchronous command marker. Exercise all related fixture controls and rerun the full suite, package checks and lint.
Predicts: The old fixtures incorrectly confirm both cases when interrupted. The corrected fixtures always exercise the measurement failures, both stay suspected and positive checks still confirm. The integrated suite passes without weakening a production rule.
Against: The missing measurement is actually being fed to verification and still confirming, the fault is independent of status notifications or any integrated regression remains.
Refs: FWPWU96, tests/test_film_journey.py, python/jevdual/target_wait.py

## FWPWU97 · update · 2026-12-15 05:49
Resolves: FWPW3 = held
Observed: The Python byte fixture and the Rust import tests agree on the take, opaque action and gesture joins. The operator takes distinguish a zero-displacement approach from a measured arrival. Missing or ambiguous timing stayed unassessed. Foreign members, contradictory records and private markers were refused. Legacy proof tests and the consumer suite passed.
Inferred: Repeated actions can be identified without using labels as keys. Timing or receipt evidence cannot independently establish a visible cursor.
Next: Keep the timeline opt-in and the original three-member reader available.
Refs: tests/contract/test_recorded_take.py, tests/test_take_export.py, results/film-journey-frame-dwell-v1-20261215, DemoGeek app/src/proof_bundle/recording/tests.rs

## FWPWU98 · update · 2026-12-15 05:49
Resolves: FWPW12 = held
Observed: Real command exports were accepted on both platforms. The operator project retained eight members per accepted journey and rejected edits when reopened. Negative controls included a missing gesture, changed evidence, blank video and an unknown release. The Rust decoder admitted the compressed reference and withheld the shifted and blank controls.
Inferred: The four projected files work with the real importer. A valid digest alone never establishes an observed effect or synchronized arrival.
Next: Retain the closed-take and original-capture requirements.
Refs: tests/test_take_export.py, results/film-journey-frame-dwell-v1-20261215, results/film-filter-local-v1-20261214, DemoGeek app/src/mission/project_tests.rs

## FWPWU99 · update · 2026-12-15 05:49
Resolves: FWPW15 = held
Observed: The stationary reference test bounded the worst radial error at 0.20 px for the four generated poses at each of 1, 1.2, 1.5 and 2 px per point. The separate H.264 round-trip cases and full operator reference, blank and displaced controls passed. The reference-only reader initially lacked the shape needed for some live arrivals.
Inferred: The controlled poses support the prediction within the tested range. Those results do not provide an uncertainty bound for an arbitrary sprite, codec, background or display scale.
Next: Require shape-specific calibration and rejection of nonunique candidates in live recordings.
Refs: DemoGeek app/src/proof_bundle/recording/tests.rs stationary_reference_hotspots_have_a_measured_bound_at_registered_scales, capture/crates/verify-media/src/cursor.rs iclk_h264_bt709_round_trip_dwell_and_mutations, FWPW18

## FWPWU100 · update · 2026-12-15 05:49
Resolves: FWPW18 = held
Observed: The pinned shape reader recovered the seven eventual arrivals in the five completed Mac filter recordings. The Linux theme reader also aligned the fourteen moving approaches across the two later X11 journeys. Unsupported and duplicate shapes remained unassessed. Every reopened journey rejected altered evidence. The original misses remain in the reports.
Inferred: A measured, uniquely located shape can support an arrival at the exercised fit. An endpoint hint alone is inadequate, and unknown shapes need separate calibration.
Next: Keep the measured path and individual capture gates separate from task and presentation verdicts.
Refs: results/film-filter-local-v1-20261214, results/film-journey-frame-dwell-v1-20261215, DemoGeek app/src/proof_bundle/recording/shapes.rs, FWPWU99

## FWPWU101 · update · 2026-12-15 05:49
Resolves: FWPW44 = held
Observed: The closed journey totals reconciled to the intervening time and actual action spans. Independent frame enumeration matched the retained review ranges, including groups whose original Mac source frames repeated. Tests rejected misordered times, incomplete frame groups, missing holds and unconfirmed neighbors.
Inferred: An editor can inspect pauses outside actions and requested reading holds. The interval alone cannot show that narration, animations or a viewer have finished.
Next: Keep inter_action_review advisory. No source bytes, timing or edits are changed by the preview.
Refs: FWPW61, results/film-gap-accounting-v1-20261215, results/film-journey-frame-dwell-v1-20261215, evals/film_take/journey_summary.py, DemoGeek app/src/proof_bundle/recording/review.rs

## FWPW89 · prediction · 2026-12-15 06:10
Hypothesis: A local review page can navigate the four original X11 clips by action and by DemoGeek review interval without changing the underlying movies, mapping the last frame beyond its bounds or reaching any external endpoint.
Test: Build the standalone review artifact from the hash-checked project members, trigger every action selector and interval on both layouts in disposable offline Chromium, check playback, seek limits and frame stepping, and compare the embedded media hashes to the original reports. Inspect compact and wide layout for overflow. These are artifact checks with no human participants.
Predicts: Every selector moves to the derived frame, each player can decode and advance, all frame counts agree with the receipts and no resource leaves the local artifact.
Against: A changed video, a crossed action boundary in a review interval, unreachable or incorrect controls, layout overflow or a nonlocal request.
Refs: results/film-filter-frame-dwell-v1-20261215, results/film-journey-frame-dwell-v1-20261215, FWPWU101

## FWPW90 · prediction · 2026-12-15 06:10
Hypothesis: The installed CLI can expose the new portable routes offline through the same entry point, without granting authority or opening an app during discovery.
Test: Check the operator guides for missing local links and compare the new commands and flags with offline schemas. Run the reproducible wheel and clean installation check, validate the bundle contents and execute command discovery in a separate installation from the packaged bytes.
Predicts: A reproducible wheel contains the new modules. The controls and top-level discovery commands work with the documented spelling. No extra desktop package or device access is required for metadata and no in-repo installation shadows the wheel under test.
Against: A missing command, broken example, missing module, undetected source import or side effect during discovery.
Refs: scripts/capability_package_check.py, python/jevdual/agent_cli.py, docs/portable-workflows.md, docs/demogeek-handoff.md

## FWPWU102 · update · 2026-12-15 06:15
Resolves: FWPW90 = held
Observed: The clean offline build made two identical 280-member pure-Python wheels. The installed executable passed discovery from a directory containing shadow modules. A second isolated check included twelve metadata and schema calls, five bundled recipes, both mobile platforms and no capability claim. All 205 checked local document paths exist. The public command is schema take with export as a boundary choice. Worker host operations are directly under worker.
Inferred: A clean light install can explain the available routes without starting the native backends. That check alone cannot qualify input.
Next: Retain the discovery checks in the standard package test and publish the operator guide.
Refs: c2ada4b4, eede2485, scripts/capability_package_check.py, output/footwork-qualification-6d73e1c2-discovery/receipt.json

## FWPWU103 · update · 2026-12-15 06:15
Resolves: FWPW89 = inconclusive
Observed: All four embedded video source hashes matched. Every navigation and layout case completed on three of four original videos. The longer Folio duration assertion used a rounded HTML media duration. Chrome reported 41.685333 s, exactly the silent AAC stream duration. The video track is 41.666667 s and the display table contains frames 0 through 1249. A separate seek reached that last frame and ended playback normally.
Inferred: Inferring the video count from total container time is unsound for these fragmented files. The player already uses the actual video frame table. Full-window review also shows the surrounding test-browser controls and letterbox, complicating inspection of the app.
Next: Check decoded video frames independently and add an optional viewport-only framing control with the unchanged full-window view available.
Refs: FWPW89, results/film-journey-frame-dwell-v1-20261215/summary.json, docs/demogeek-handoff.md

## FWPW91 · prediction · 2026-12-15 06:15
Revises: FWPW89
Hypothesis: A reviewer can inspect just the authorized application at the bound window fit with unchanged clocks and embedded source bytes, and switch back to the complete capture. Decoded video counts explain the observed discrepancy independently of the container duration.
Test: Hash original frame maps, capture, binding and events. Compute a view from the measured content and window fit on all four captures. Decode the video frames and check the silent audio samples. Test every action, seekable frame limit, pause, framing control and both supported layouts under disposable offline Chromium. Compare view dimensions and review ranges against original evidence and check narrow and wide layouts. Reject nonlocal media.
Predicts: Every frame count agrees with the corresponding recorder and all 22 action entries and 18 pause ranges are reachable. The player crops only its own viewport, restores the original window and neither edits the clip nor removes any time.
Against: Missing or displaced content, modified bytes, nonzero audio, wrong action identity, a broken control, unviewable output or any network request.
Refs: FWPWU103, results/film-journey-frame-dwell-v1-20261215, results/film-filter-frame-dwell-v1-20261215

## FWPWU104 · update · 2026-12-15 06:21
Resolves: FWPW91 = held
Observed: The four embedded files match the source digests. Independent decoding found 422 and 417 video frames for the panel takes and 1168 and 1250 for the journeys. All four audio tracks decoded to silence. The local review player reached all 22 action entries, 18 pause ranges and four last video frames. Both window views passed the narrow and wide layout checks without an external request.
Inferred: The additional Folio time belongs to its audio track. The video table provides the correct end and the original container can stay intact.
Next: Keep the self-contained player and its four original recordings in the private delivery directory. The user can inspect the pauses without committing a cut.
Refs: 89022558, FWPWU103, results/film-journey-frame-dwell-v1-20261215/summary.json, results/film-filter-frame-dwell-v1-20261215/summary.json

## FWPW92 · prediction · 2026-12-15 06:23
Hypothesis: Reviewers can inspect the same verified action under the natural and efficient profiles without treating the recordings as a matched timing experiment.
Test: Check the two natural takes at 89a03d48 against their published hashes, effective profile, frame table, ledger, silent samples and app bounds. Add a profile control for the nine-step journeys only. In an offline browser verify all six media payloads, chapter and pause links, matching-action profile switches, stationary typing annotations, window framing, responsive layout and last frames. Confirm the two-step clips still expose only their recorded profile.
Predicts: Each profile switch seeks to the corresponding action in the other recording of that app. All original source bytes, independent grades and profile labels agree. Both natural takes have a verified app change at each step with seven aligned arrivals.
Against: An unsubstantiated profile, cross-app seek, missing evidence, misaligned marker, leaked remote request, lost timing or an integrity or presentation regression.
Refs: FWPWU104, results/film-viewport-journey-v1-20261215, results/film-journey-frame-dwell-v1-20261215, docs/demogeek-handoff.md

## FWPW93 · prediction · 2026-12-15 06:24
Hypothesis: In addition to full action chapters, every moving approach can expose its recorded arrival and measured dwell in the review player. Each stationary typing action can instead show the start of text input without claiming a new arrival.
Test: Join each action, its single gesture and the event carrying that gesture ID in the six private recordings. Compare arrival and typing-start markers to the first display frame at or after the relevant event. Require a measured dwell only for a moving approach. Check the independent recording verdict and navigate to the corresponding frame on both layouts, including across a profile change.
Predicts: The four journeys supply 28 aligned arrivals and eight stationary typing spans. The short takes add four aligned arrivals. Every marker remains inside its own action. The player preserves the distinction between a host event and an assessment of the entire recording.
Against: A mislabeled or misplaced event, an absent or reused identifier, invented dwell, an earlier displayed frame, a changed grade or an ambiguous profile comparison.
Refs: FWPW92, docs/demogeek-handoff.md, docs/pointer-records.md

## FWPWU105 · update · 2026-12-15 06:28
Resolves: FWPW88 = held
Observed: Forced helper status messages reproduced both missing synthetic faults. The synchronous marker retained the unmeasured and moved refusals and positive controls. The integrated suite at bd8cdef3 passed 8634 tests with 524 skips. A separate disposable Chromium run at 89022558 passed 225 with six skips for the external pinned Lightpanda executable. The clean installed package check, lint, lock and whitespace checks passed.
Inferred: The false confirmation came from command identification in the test doubles. The delivered verifier still requires its measured focus change.
Next: Keep the interleaved fault regressions and the unchanged production checks.
Refs: f09ba8fd, bd8cdef3, c2ada4b4, tests/test_film_journey.py, tests/test_film_take.py

## FWPWU106 · update · 2026-12-15 06:28
Resolves: FWPW92 = held
Observed: All six private videos passed digest, audio, frame count and independent result checks. The browser reached all 40 action entries and 34 recorded pauses. Each journey profile switch preserved the app, action or pause identity, and landed at the corresponding frame in the selected take. The panel controls admitted only the recorded efficient mode. Layouts from 320 to 1440 pixels passed with no external requests.
Inferred: The video comparisons can illustrate timing and layout differences. Different host conditions and revisions prevent a causal comparison of the profiles.
Next: Keep the six videos separate from the development battery. Label each profile and preserve its source bytes.
Refs: 79aaaf55, FWPWU104, results/film-viewport-journey-v1-20261215, results/film-journey-frame-dwell-v1-20261215

## FWPWU107 · update · 2026-12-15 06:28
Resolves: FWPW93 = held
Observed: The 32 arrival links and eight stationary typing markers each joined one event and gesture to the selected action. The offline browser reached the first frame at or after each event, and matched arrival or typing identity across both profile switches. Unassessed typing kept its partial capture coverage and had no dwell.
Inferred: An arrival and a host-side insertion start can be reviewed separately without treating the latter as motion or measuring a physical keystroke.
Next: Keep the grade, host event and independent app result separate when sharing the local player.
Refs: 0c60dc96, docs/demogeek-handoff.md, results/film-filter-frame-dwell-v1-20261215, FWPWU106

## FWPW94 · prediction · 2026-12-15 06:28
Hypothesis: Reviewers can compare all ten workflows on both layouts in a private offline page without modifying the accepted movies or implying frame alignment, native execution or a viewer verdict.
Test: Compare both post-cleanup audits against their frozen batch summaries. Bind the revised batch only by the exact case set and media hashes. Check every silent movie against the decoded dimensions and frame counts. In a disposable offline Chromium browser exercise every case, paired and independent playback, seeking, narrow and wide layouts and errors. Inspect the opening and resulting views for unrelated content. Reject tampered or duplicate inputs, any remote resource or a missing clip.
Predicts: The two frozen audit counts remain unchanged. The gallery contains 20 distinct verified originals with 7438 video frames, the expected per-case operation counts and four explicit suspected-noop qualifications. Fixture simulations remain marked.
Against: An incorrect hash, a private overlay, missing recording, unreported assessment gap, incorrect app identity, lost or added frames, layout overflow or remote dependency.
Refs: 6d96ee6b, results/film-desktop-battery-v1-20261215, scripts/linux/arm_vm/battery_batch.py, FWDB23

## FWPWU108 · update · 2026-12-15 06:31
Resolves: FWPW94 = held
Observed: Both audit files after disk removal equal their published summaries. The replacement gallery admitted only the 20 expected, individually hashed silent H.264 videos. The independent decoder found 7438 frames. Five malformed input sets were refused. The browser played each pair together and independently, reached every final frame and rejected a corrupted stream. Initial and final views showed only the expected fixtures. The 320 to 1440 pixel layouts passed, though native transport controls cover some lower pixels while paused.
Inferred: A two-layout comparison helps show how movement and path length change with the app. The test cannot establish human preference or exact synchronization between guests.
Next: Keep transport controls outside the frame for inspection of the map and lower controls.
Refs: dc7640e6, results/film-desktop-battery-v1-20261215, scripts/linux/arm_vm/battery_evidence.py

## FWPW95 · prediction · 2026-12-15 06:31
Hypothesis: Putting each gallery transport below its player will expose the entire result and permit replay after an end-frame jump while keeping keyboard navigation and independent playback.
Test: Check every case under the same offline browser test with independent seek, reset, replay from the last frame, pause, corrupted input, rapid layout switches and narrow screens. Inspect the transport bounds against the uncropped video.
Predicts: The paired control starts both clips again from the result, each individual slider and play control operates only on its own video and the full canvas remains visible without a transport overlay in the normal view.
Against: An added source, network dependency, incorrect restart, lost independent control, forced playback, covered content or unreachable mobile layout.
Refs: FWPWU108, results/film-desktop-battery-v1-20261215/replacement.json

## FWPWU109 · update · 2026-12-15 06:35
Resolves: FWPW95 = held
Observed: Each browser pair reached a clean replay after a result jump. The slider test moved either member in isolation and the other clip remained at its own frame. Across all ten workflows at ten widths, transport bounds stayed below the uncropped video. Faulted controls stayed disabled until the pair was successfully reloaded.
Inferred: The new controls permit unobstructed inspection without altering the source media. Simultaneous playback does not imply shared frame timestamps or a matched performance experiment.
Next: Deliver both pages as private standalone files, outside the package and repository history.
Refs: ed7a2941, FWPWU108, results/film-desktop-battery-v1-20261215

## FWPW96 · prediction · 2026-12-15 06:35
Hypothesis: The wheel still advertises just the browser and macOS. A concise package summary naming the additional scoped routes will be discoverable in the installed distribution without changing executable content, dependencies or platform capability claims.
Test: Read the previous wheel metadata and install two clean builds through the existing offline package audit after the edit. Check the new installed summary and compare both wheels with the previous accepted build. Check dependency resolution and lint.
Predicts: Only Summary in METADATA and its RECORD digest and length change from the previous consumer wheel. Both builds have identical hashes. Discovery still works without host drivers and reports no native qualification.
Against: Any change outside those metadata entries, a different runtime import, a missing platform, a failed discovery assertion or a new native readiness claim.
Refs: FWPWU102, scripts/build_capability_wheel.py, scripts/capability_package_check.py, pyproject.toml

## FWPWU110 · update · 2026-12-15 06:36
Resolves: FWPW96 = held
Observed: The previous wheel explicitly listed macOS and the browser. Both 5275c38b builds had SHA-256 946a44d309b24c6d20fbc9e36717cb6e1dbd6479e1a25d04f5e83ee5228e375b. Both clean offline installations reported all scoped platforms. Only the Summary and its RECORD entry differed from the previous 280-member wheel. The package audit passed all discovery checks and retained native_qualification=false. Lint and the offline lock check passed.
Inferred: Consumer discovery can describe the available routes accurately while host-specific drivers and permissions remain separate.
Next: Keep verification scoped to the installed host and command.
Refs: 5275c38b, c2ada4b4, scripts/capability_package_check.py, docs/quickstart.md

## FWPWS1 · summary · 2026-12-15 06:36
Established: The integrated branch implements target-aware movement, bounded waits and holds, guarded typing and scrolling, shot checks, private handoff, workflow recipes, scoped inspection, mobile scratch operations and recording workers. The private export and the local DemoGeek reader joined two panel takes and four journeys to original media with 32 aligned moving arrivals. Eight stationary typing actions retained a separate assessment. The revised isolated browser battery passed its 20 first attempts. Application evidence, capture evidence and external judgment remained separate. Offline, browser and installed-wheel validation are recorded in FWPWU105 and FWPWU110.
Uncertain: Neither viewer preference nor a general first-attempt success rate follows from these development examples. Mac first attempts missed the registered goals. Later mobile refinements have offline coverage only. Physical devices, post-consent portal input, real sign-in, cross-process switching, arbitrary app coverage and native dialog or recorder recovery are outside the demonstrated results. The local-only task verdict is unverifiable.
Decision: Retain opt-in profiles, independent readback, explicit custody and original failure records. Keep Windows on the later backlog. Use the matched viewer protocol with permission before deciding on new defaults. Keep original captures and local players private, and leave DemoGeek changes in its working tree.
Refs: docs/portable-workflows.md, docs/demogeek-handoff.md, docs/film-study.md, results/film-desktop-battery-v1-20261215, results/film-journey-frame-dwell-v1-20261215, results/film-viewport-journey-v1-20261215, results/mobile-scratch-20261214, results/portable-linux-vm-v1-20261215, results/portable-linux-portal-v2-20261215, results/parallel-vm-workers-v1-20261215
