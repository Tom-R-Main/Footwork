# Isolated Linux virtual display and document qualification

## FWVM1 · prediction · 2026-12-15 04:07
Hypothesis: A host-local, isolated Linux ARM64 guest can expose a real DRM display and system seat which the earlier unprivileged Docker sessions lacked.
Test: Inspect the signed guest package and kernel options in a disposable build container. Boot the selected kernel with the local system virtualization framework, no active network or host shares, and a bounded serial diagnostic. Check ordinary-user Hyprland output and native client readiness separately from the document action.
Predicts: The guest has a different boot identity and one DRM scanout. A valid native Wayland monitor may still be unavailable if the virtual device has no supported renderer.
Against: No usable guest kernel, isolation failure, no DRM output, or desktop startup requiring any host authority.
Refs: docs/experiments/portable-linux-vm-v1.md, docs/portable-linux-qualification.md, scripts/linux/portable_hyprland.py

## FWVMU1 · update · 2026-12-15 04:16
Resolves: FWVM1 = held
Observed: The offline guest at e8cbc2e7 showed a connected virtual scanout and one render node. Hyprland opened a focused 1600 by 1000 monitor at unit scale as guest UID 1000, then closed normally.
Inferred: A separate kernel and virtual graphics device remove the earlier compositor startup blocker. Client and document identity remain separate questions.
Next: Launch a native Writer client with an isolated profile.
Refs: e8cbc2e7, scripts/linux/arm_vm/probe.py, docs/experiments/portable-linux-vm-v1.md

## FWVM2 · prediction · 2026-12-15 04:16
Hypothesis: Native GTK Writer on this guest exposes enough compositor, AT-SPI document and editing evidence for the existing guarded scratch append.
Test: In a new offline boot of the registered VM, launch one synthetic Writer document. Check native client identity, foreground geometry and independent text readback, refuse a stale edit and try the registered single append if admitted. Close the process group. Exercise the probe's boundaries offline.
Predicts: A native client binds, unchanged text survives the refused request and exactly one authorized append is independently confirmed. The private process group and compositor release.
Against: Missing editable or identity evidence, text mismatch, uncertain delivery, leftover processes, or a non-native window.
Refs: FWVM1, docs/experiments/portable-linux-vm-v1.md, python/jevdual/linux_wayland_writer.py, scripts/linux/portable_desktop.py

## FWVMU2 · update · 2026-12-15 04:18
Resolves: FWVM2 = inconclusive
Observed: At e05446c0, the accessibility service set and returned IsEnabled. The container browser helper's next Set call for ScreenReaderEnabled raised DBusErrorResponse before a client started. The installed at-spi2-core 2.62.2-1 launcher contains IsEnabled but no ScreenReaderEnabled string.
Inferred: The newer VM accessibility service needs a Writer-specific setup. The failed operation tested an extra browser setting without reaching Writer.
Next: Set and verify IsEnabled and the registry for GTK, leaving the container browser implementation alone.
Refs: e05446c0, scripts/linux/portable_browser.py, scripts/linux/arm_vm/writer.py

## FWVM3 · prediction · 2026-12-15 04:18
Hypothesis: Enabling accessibility through the supported service property and activating the AT-SPI registry permits GTK3 Writer and libatspi to expose a native paragraph.
Test: Repeat FWVM2 in a fresh guest with the supported setup. Keep both wrong-precondition and independent final-read controls. Simulate stale refusal, ambiguous or unreadable results and exact readback offline.
Predicts: IsEnabled and registry identity are confirmed. A native, focused, process-owned document has one independently readable paragraph. Any unproven document or action stops the run without a second attempt.
Against: A bus setup failure, no native client, failed independent read, false confirmation or a second dispatch after uncertain delivery.
Refs: FWVM2, scripts/linux/arm_vm/writer.py

## FWVMU3 · update · 2026-12-15 04:19
Resolves: FWVM3 = held
Observed: At 49bb1ca7 one native, foreground Writer client in the owned group had the expected title, tagged geometry, process start and a single libatspi paragraph with the expected digest. The observer visited 2110 nodes. The production bind refused at atspi_tree_incomplete, before any edit. Writer and Hyprland released. Seven offline controls pass.
Inferred: The native client and independent read are available. The production traversal bound is 2048, and that refusal can also indicate a cycle or excess depth. Other preconditions are untested.
Next: Inspect the unmodified Writer tree independently and without dispatch before deciding on a change.
Refs: 49bb1ca7, tests/test_portable_arm_vm.py, python/jevdual/linux_wayland_writer.py

## FWVM4 · prediction · 2026-12-15 04:19
Hypothesis: LibreOffice 26.8 exports a large, acyclic tree and a single text document. GTK may expose the same asymmetric accessibility edge and missing paragraph write flags observed on X11.
Test: Start a new isolated desktop. Read the full owned tree under the independent observer limit of 4096, retaining only shape, state flags and interface checks. Compare forward and reverse links. Exercise no input or edit.
Predicts: The walk reaches over 2048 distinct nodes, with one document and one paragraph. Any repeated nodes or divergent parents are accounted for explicitly.
Against: A shallow or cyclic tree, hidden additional document, incomplete traversal, or failed independent read.
Refs: FWVM3, scripts/linux/portable_desktop.py, python/jevdual/linux_ax.py

## FWVMU4 · update · 2026-12-15 04:20
Resolves: FWVM4 = held
Observed: The diagnostic at 24084dc2 traversed 2110 distinct nodes, one document text and one paragraph on gtk. All eight ancestry edges agreed. The focused, focusable, enabled, showing, visible and editable paragraph supplied Text and EditableText without SENSITIVE. Its showing, visible, editable and enabled document lacked SENSITIVE too. The nine panel slots had no visible state. No input was issued.
Inferred: The existing search bound is inadequate for this real native tree. The earlier X11 asymmetric edge does not occur here. A separate, strict GTK case is testable on this precise shape.
Next: Reproduce the failure through the actual CLI. Qualify a bounded single-paragraph case with all ancestry and focus checks then repeat the guest run.
Refs: 24084dc2, scripts/linux/arm_vm/writer.py, FWVM3

## FWVM5 · prediction · 2026-12-15 04:20
Hypothesis: A finite Writer-specific frame traversal and a strict additional check for the observed native GTK document can admit this explicit scratch append while refusing changes in focus, tree or identity.
Test: Model the observed hierarchy and large UI in a real wayland-writer CLI scenario. See it fail first. Exercise parents, modal and visibility, non-text contents, duplicate nodes, toolkit, focus loss before dispatch, stale text, excessive tree and unknown delivery. Then run FWVM2 again in a new guest.
Predicts: The full-size synthetic native window permits a single correct append and the contradictory cases never claim confirmation. The fresh guest either confirms exactly one append and retrieves the independent digest or reports a specific refusal with no replay.
Against: Unjustified admission, delivery after a guard failure, incomplete content counted as exact, silent fallback, hidden test failure or the real application rejecting the proposed path.
Refs: FWVM4, tests/test_session_scenarios.py, tests/test_linux_wayland_writer.py, docs/experiments/portable-linux-vm-v1.md

## FWVMU5 · update · 2026-12-15 04:23
Resolves: FWVM5 = failed
Observed: Both large and reduced CLI simulations reproduced the bind or edit refusal before the change. With a4d828ab all 35 focused checks passed, including changing the evidence immediately before input. The real guest read the initial text and refused at the modal check during bind, before either action. Both processes released.
Inferred: The first read-only diagnostic omitted children, location and owner evidence for nine GTK panels whose modal bit was set. Zero visible flags alone do not establish that these are closed popovers. The register's positive workflow remains open.
Next: Identify the actual shape without issuing input.
Refs: a4d828ab, FWVM4, scripts/linux/arm_vm/writer.py

## FWVM6 · prediction · 2026-12-15 04:23
Hypothesis: The extra GTK panels represent inactive menu roots with content rather than truly empty slots. They should be distinguishable from a visible or focus-taking dialog by geometry and ancestry.
Test: In a fresh inspection-only boot, capture bounded counts and allowlisted flags for each modal or dialog role, including child counts, visibility, focus, owner, indices and coordinates. Verify the native document path is still unique.
Predicts: Each unexpected modal has one identifiable type and at least one reports children or a distinct control edge. The document is unique.
Against: Unattributed visible active dialogs, ambiguous ownership, evidence of a blinding omission in tree traversal, or no modal matching the refusal.
Refs: FWVM5, scripts/linux/arm_vm/writer.py, scripts/linux/portable_desktop.py

## FWVMU6 · update · 2026-12-15 04:24
Resolves: FWVM6 = held
Observed: At 12be7e7a all nine panel roots had identical single-pixel sentinel extents at the minimum signed 32-bit coordinate, an empty name and index -1. Each reported one child without SHOWING, MODAL, ACTIVE or FOCUSED. Each parent was a distinct, same-owner, non-showing toggle button. Every reverse toolbar path joined the same panel under this frame's content pane. One document was independently readable. No dispatch.
Inferred: Assuming all closed menus lack children produced the earlier refusal. The child subtree and exact owner references can be checked without treating any displayed modal as harmless.
Next: Establish the child closure, role and state requirements for the observed menu roots.
Refs: 12be7e7a, FWVM5

## FWVM7 · prediction · 2026-12-15 04:24
Hypothesis: Each offscreen slot owns an unshown, provably inactive menu subtree with stable links. It can be distinguished from a presented or changing popup.
Test: Inspect descendants read-only in a new guest and aggregate counts, roles, flags, owner and parent relationships. Do not sample raw text or dispatch input.
Predicts: No active, focused, modal or showing descendant. All menu owners and forward edges agree and the content has a bounded shape.
Against: Any active or ambiguous popup, foreign owner or unknown menu path.
Refs: FWVM6, scripts/linux/arm_vm/writer.py

## FWVMU7 · update · 2026-12-15 04:25
Resolves: FWVM7 = held
Observed: In 9e8cfc08 every panel had exactly one filler leaf with matching parent and owner, no descendants, no active or showing flags, and state 1627390208. The root and the handle path were unique. All nine controls were separate closed toggles. The diagnostic was read-only.
Inferred: The single filler leaf is a precise alternative to the earlier empty-slot assumption. Its owner, index, state and shape can be rechecked.
Next: Model the exact panel in the CLI and test hidden-to-visible mutations at dispatch.
Refs: 9e8cfc08, FWVM6, scripts/linux/arm_vm/writer.py

## FWVM8 · prediction · 2026-12-15 04:25
Hypothesis: A narrow, pinned GTK exception for this exact offscreen slot, closed toggle and one inert filler permits admission without allowing visible or ambiguous panels.
Test: Add the real tree shape to a new CLI case and see it refuse before the change. Require exact ownership, flags, location, relationships and immutable menu identity across the action, with negative controls for each. Retest an authorized single append under FWVM2.
Predicts: Cases changing those facts stop before dispatch. The fresh real application confirms the exact append once, including the libatspi digest. No hidden modal becomes eligible if opened or made ambiguous.
Against: A bypass of modal, workspace or document checks, changed content after a refusal, an unproven guard reported as success or an unqualified real edit.
Refs: FWVM5, FWVM7, tests/test_session_scenarios.py, docs/experiments/portable-linux-vm-v1.md

## FWVMU8 · update · 2026-12-15 04:27
Resolves: FWVM8 = failed
Observed: The new CLI case failed with the recorded modal error before the change. All 51 focused tests then passed. The d1a23332 VM bound the exact native document and refused the stale expectation with no change. The paragraph lacked keyboard focus on both independent reads. Footwork declined the requested append as not_writable with no dispatch. After both clients closed, the guest kernel reported a filemap error during unmount and powered off after a sync timeout.
Inferred: Window focus alone is insufficient. Document focus has differed between fresh boots. The shutdown error independently invalidates this attempt for the primary metric.
Next: Use an explicit, guest-only setup focus operation when needed on the proven paragraph, then repeat all admission checks. Require a clean guest shutdown independently of the application verdict.
Refs: d1a23332, 9e8cfc08, 12be7e7a, tests/test_linux_wayland_writer.py

## FWVM9 · prediction · 2026-12-15 04:27
Hypothesis: When Writer opens with an unfocused paragraph, a single explicit focus request to the sole verified synthetic paragraph can establish the same state as a focused startup.
Test: In fresh isolated guests, use at most one AT-SPI GrabFocus during setup if the independently bound, single, exact paragraph lacks focus. Require an affirmative reply and fresh, matching focused evidence, both document and window. Stop on uncertainty without retry. Run the unchanged stale-text control, single append and independent readback. Check each guest log for unmount faults. Test focus and refusal branches offline.
Predicts: A focused startup bypasses setup input. A focus refusal cannot reach mutation. A supported native startup permits a single edit with the exact digest and clean shutdown.
Against: Any automatic input outside the scratch fixture, missing identity or text checks, action despite uncertain focus, wrong result, or no clean positive guest.
Refs: FWVM8, scripts/linux/arm_vm/writer.py, docs/experiments/portable-linux-vm-v1.md

## FWVMU9 · update · 2026-12-15 04:29
Resolves: FWVM9 = held
Observed: The fresh f270c4ce guest opened the focused field without a setup input. It bound, read, rejected the stale value with no change, dispatched exactly one AT-SPI append and observed matching 28-character text through the production reader and separate libatspi process. Writer and the compositor released and the guest powered down without a kernel or sync error. All 57 focused offline tests passed.
Inferred: The unit-scale scratch workflow meets the primary metric in this guest. The explicit setup focus path has synthetic coverage only so far. Earlier refusals and the unmount fault still count.
Next: Exercise scale and workspace checks before publication.
Refs: f270c4ce, FWVM8, tests/test_portable_arm_vm.py, docs/experiments/portable-linux-vm-v1.md

## FWVM10 · prediction · 2026-12-15 04:29
Hypothesis: The native Writer binding and filmed scene guards preserve logical geometry at 1.25 scale and independently reject a switch to another workspace.
Test: Start a new private guest with one 1600 by 1000 scanout at 1.25. Confirm 1280 by 800 logical bounds and an intact native window. Switch just this guest to an empty workspace. Verify a scene refusal, no delivery on the bound text and unchanged content after returning. With a new observation perform the standard single-append workflow. Exercise bad scale, workspace and acknowledgement controls offline.
Predicts: The intact scene verifies before the switch, the inactive scene and edit refuse after it, and both identity and text survive. The supported focused edit has exact independent readback.
Against: Device pixels used as logical points, a stale workspace admitted, an attempted second dispatch, changed document content before the approved edit, or unclean release.
Refs: FWVM9, python/jevdual/linux_filmed.py, scripts/linux/arm_vm/writer.py

## FWVM11 · prediction · 2026-12-15 04:29
Hypothesis: The native writer command currently uses an ordinary task thread without explicitly acquiring desktop and application custody. Another command's exclusive claim or an interrupted edit may not reliably fence the writer.
Test: Drive the top-level parser with simulated Writer peers and a conflicting registry owner. Exercise stale custody, cancellation during a blocked operation and the standalone entry point. Verify no early release and no second dispatch. Retain fresh application identity and exact postconditions.
Predicts: At baseline at least one conflicting case gets through. A correctly coordinated path refuses conflicts and holds the owner until the worker returns, with no change to read-only commands.
Against: A write admitted while another owner holds the same resources, a stranded thread or release before return, or an inaccurate delivery verdict.
Refs: python/jevdual/linux_wayland_writer_cli.py, python/jevdual/coordination.py, tests/test_session_scenarios.py

## FWVMU10 · update · 2026-12-15 04:32
Resolves: FWVM10 = inconclusive
Observed: At 0a76a845 the 1.25 scale and logical 1280 by 800 window scene matched. Moving away produced both a filmed scene refusal and window_not_on_active_workspace with no dispatch. The original content and scene were intact upon return. GrabFocus returned an affirmative reply, but a separate process could not confirm focus. No append was attempted. Shutdown was clean.
Inferred: Geometry, inactive workspace and the refusal path were verified. A positive edit in this arm is still unproven. The first affirmative reply was insufficient evidence.
Next: Test the fractional control logic and allow a bounded observation period for focus, without another request.
Refs: 0a76a845, FWVM9, scripts/linux/arm_vm/writer.py

## FWVMU11 · update · 2026-12-15 04:32
Resolves: FWVM11 = held
Observed: Both real command routers dispatched into the simulated Writer while a competing owner held the desktop. After dc8daaad both refused, as did an app-only conflict. Cancelling during a blocked edit retained the resource until return. Mid-operation revocation before input refused and after input yielded unknown. Read-only calls remained available. The 63 focused tests passed.
Inferred: Explicit command custody and owned-thread cancellation are necessary for operations outside the session router.
Next: Include an actual CLI invocation in the new guest qualification and keep the direct fixture API distinct.
Refs: dc8daaad, tests/test_linux_wayland_writer.py, tests/test_session_scenarios.py

## FWVM12 · prediction · 2026-12-15 04:32
Hypothesis: A fresh real CLI invocation inside the guest can claim, bind, dispatch and verify one edit at 1.25 scale. A positive focus reply may need an extra bounded independent read, but never another focus request.
Test: In another isolated 1.25 boot, repeat the workspace controls, then wait for fresh identity, exact text and focused paragraph evidence under a fixed deadline. Attempt at most one sanctioned setup focus. Use the real wayland-writer append command with the private scratch path and exact precondition. Check the effect independently and verify clean release. Run simulated negative, delayed and inconsistent arms.
Predicts: The command either edits exactly once with a separate exact digest and no ownership leak or stops before mutation on an unproven focus. An observed window and paragraph allow the edit.
Against: No supported positive, repeated input, admitted inactive workspace, mismatch, or an unqualified control credited as success.
Refs: FWVM10, FWVM11, tests/test_portable_arm_vm.py

## FWVMU12 · update · 2026-12-15 04:33
Resolves: FWVM12 = held
Observed: At 98ee0851 the guest confirmed 1280 by 800 logical bounds at 1.25. Inactive scene and edit checks refused and the content was unchanged after switching back. A freshly focused paragraph required no setup input. The stale expectation failed, the command exited zero, the registry had no requests or reservations and the independent text digest matched. No guest shutdown error. All 19 probe controls passed.
Inferred: Fractional geometry, loss of workspace, CLI custody and one measured edit have real coverage on this version. No successful focus restoration was measured. Acknowledgement alone remains insufficient.
Next: Seal bounded results and a reproducible guest procedure with all development attempts, including the guest-kernel issue.
Refs: 98ee0851, scripts/linux/arm_vm/writer.py, tests/test_portable_arm_vm.py

## FWVM13 · prediction · 2026-12-15 04:33
Hypothesis: A strict receipt projection can preserve the reproducible evidence of all attempts without disclosing raw serial, IPC endpoints, document names, local addresses or guest boot identifiers.
Test: Convert the existing serial data and launcher completions into bounded receipts. Require unique boot digests, known revisions, independent hashes, expected no-send outcomes, ownership and verified release. Test changed hashes, repeated boots, ambiguous signals, failure and cleanup controls. Run notebook, redaction and offline checks.
Predicts: Only f270c4ce and 98ee0851 meet their respective complete checks. A guest kernel error or any missing required value prevents confirmation. The first attempt remains in the recorded denominator.
Against: A malformed or unclean boot qualifies, invalid fields escape into results, or an earlier failure is dropped.
Refs: FWVM9, FWVM12, docs/experiments/portable-linux-vm-v1.md

## FWVMU13 · update · 2026-12-15 04:36
Resolves: FWVM13 = held
Observed: The f6627a36 collector kept 11 distinct guest reports with two qualifying edits, separated inspections, refusers and the unmount warning. All 34 offline probe and collection tests passed. The redactor changed zero files.
Inferred: The bounded reports establish an exact edit for the recorded single paragraph on the two display configurations. They cannot establish reliability for repeated runs, other toolkits or arbitrary documents.
Next: Preserve the base package and use a separate protocol for concurrent workers.
Refs: f6627a36, results/portable-linux-vm-v1-20261215/report.md, scripts/linux/arm_vm/README.md

## FWVMS1 · summary · 2026-12-15 04:36
Uncertain: Both positive cases started focused. Unfocused startup, the single guest kernel issue and older refusals remain explicit.
Established: A virtual DRM device and guest-local seat enabled real Hyprland. The native GTK arm needed a supported registry property, a larger bounded tree, exact inactive popover evidence and coordinated mutation. Checks do not relax any X11, portal or general desktop permission.
Decision: Close the registered guest and supplemental fractional check. Keep direct API and CLI evidence separate. Further compositor, device and focus recovery qualifications require fresh development cases.
Refs: FWVM1, FWVM9, FWVM12, FWVM13, docs/experiments/portable-linux-vm-v1.md, results/portable-linux-vm-v1-20261215/report.md
