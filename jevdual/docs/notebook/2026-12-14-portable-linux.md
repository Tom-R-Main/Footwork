# Isolated Linux filmed geometry and scratch document qualification

## FWLQ1 · prediction · 2026-12-14 22:37
Question: How much of the offline Linux contract holds on a real, isolated X11 desktop?
Hypothesis: Openbox decoration extents and a fresh AT-SPI owner will let filmed setup bind the Writer window and the exact-text adapter append once to a single scratch paragraph. The pre-existing Mousepad path should provide a working control.
Test: Run a named source archive against Xvfb, Openbox, D-Bus, LibreOffice GTK and Mousepad. Compare geometry with xwininfo and xprop, require a stale precondition refusal, exact independent AT-SPI readback and moved-window and wrong-PID refusals. Inspect unprivileged headless Hyprland package and renderer availability separately.
Predicts: Both X11 documents admit the named checks. Writer does not bind as a web area or a native Hyprland document on X11.
Against: A geometry mismatch, incomplete read, wrong or repeated write, false grant of a different backend or refusal of an otherwise supported positive control.
Refs: docs/experiments/portable-linux-v1.md, docs/notebook/2026-12-14-linux-wayland-filmed-portal.md, python/jevdual/linux_filmed.py, python/jevdual/linux_ax.py

## FWLQ2 · prediction · 2026-12-14 22:37
Hypothesis: A software-rendered Hyprland may be unavailable in a bounded local arm64 Docker environment. If a native scene is available the production binding should match exactly one owned document and verify a single scratch edit.
Test: Check repositories for a packaged compositor and attempt a headless, non-root Wayland session within the same limits when available. Only test native Writer on a real mapped non-XWayland client.
Predicts: Missing software or compositor prerequisites produce an explicitly unassessed result. A complete native session admits geometry and the guard-authorized edit with exact fresh readback.
Against: A working compositor refuses the real document, a guard allows an unauthorized mutation, or an X11 sample is promoted to Wayland evidence.
Refs: docs/experiments/portable-linux-v1.md, python/jevdual/linux_wayland_writer.py

## FWLQU1 · update · 2026-12-14 22:42
Resolves: FWLQ1 = inconclusive
Observed: Both Openbox apps passed the window, filmed setup, wrong-PID and moved-scene controls. The Writer window also refused web area and Hyprland binding. Both initial independent observers stopped with TypeError before either application received an append. Installed introspection describes Accessible.get_text(self) as an interface getter and Text.get_text(self, start_offset, end_offset) as the read operation.
Inferred: This is an observer binding error. The first run gives no evidence about either production document write.
Next: Use the explicit Text interface and fresh scratch documents in a new run.
Refs: 8eb5bbb9, results/portable-linux-v1-20261214/x11-writer-8eb5bbb9.json, results/portable-linux-v1-20261214/x11-mousepad-8eb5bbb9.json

## FWLQ3 · prediction · 2026-12-14 22:42
Revises: FWLQ1
Hypothesis: The explicit libatspi Text method will read the same fixed scratch text in a new process and leave production checks independent of the oracle.
Test: Repeat the registered X11 development probe at a new harness revision with fresh desktop sessions and files. Keep production defaults, roles, timeouts, predicates and decision rule intact.
Predicts: The oracle provides initial exact hashes, each authorized append result matches a fresh independent read, and all applicable positive and negative controls pass.
Against: The oracle still fails, a production operation refuses, or any fresh read or control disagrees.
Refs: docs/experiments/portable-linux-v1.md, scripts/linux/portable_desktop.py

## FWLQU2 · update · 2026-12-14 22:43
Resolves: FWLQ3 = failed
Observed: Mousepad passed all checks including fresh exact readback and stale-element refusal. Writer again passed geometry and backend controls but the independent paragraph read returned 329 characters instead of the fixed 20. The harness withheld both mutation calls.
Inferred: The explicit text interface works. Writer may have interpreted the entire flat XML file as plain text.
Next: Compare the independent initial digest to the supplied fixture bytes and use a packaged OpenDocument fixture with the same paragraph.
Refs: 094c3a46, results/portable-linux-v1-20261214/x11-writer-094c3a46.json, results/portable-linux-v1-20261214/x11-mousepad-094c3a46.json

## FWLQ4 · prediction · 2026-12-14 22:43
Revises: FWLQ3
Hypothesis: The first Writer fixture lacks an unambiguous import format marker. Its original XML digest will match the independent read. A valid ODT container with an uncompressed mimetype, manifest and content will restore the intended exact paragraph.
Test: Reconstruct the old fixture in a temporary directory, compare its digest to the receipt, then exercise a fresh named source archive with just the Writer fixture encoding changed. Check both documents against the same pre-registered initial and final values.
Predicts: The earlier hash matches the XML. Both app workflows meet all required checks in a fresh run.
Against: A different digest, disagreement on initial text, a blocked write, failed control or mismatched after-state.
Refs: docs/experiments/portable-linux-v1.md, scripts/linux/portable_desktop.py

## FWLQU3 · update · 2026-12-14 22:44
Resolves: FWLQ4 = failed
Observed: The earlier Writer digest matched the original XML bytes. The ODT paragraph then matched the intended 20 characters independently, but the production initial Writer access failed with lost_identity. No append was attempted there. The Mousepad workflow passed completely.
Inferred: The Writer refusal now occurs after correct import. The public code alone does not distinguish an unrelated stale descendant from actual process, window or ancestry drift.
Next: Locate the exact rejecting production branch on the same workload using a bounded code-location summary.
Refs: 97581d01, results/portable-linux-v1-20261214/x11-writer-97581d01.json, results/portable-linux-v1-20261214/x11-mousepad-97581d01.json

## FWLQ5 · prediction · 2026-12-14 22:44
Hypothesis: The Writer frame contains a stale or defunct descendant. The production full-window walk rejects it before it can bind even a visible paragraph.
Test: Repeat the same registered probes and retain only static linux_ax function names and line numbers for AX failures. Check the independent GTK tree for defunct or stale states, their presence on the single paragraph and the actual X11 Writer title convention. No text, object path, PID or bus name may leave the desktop.
Predicts: Writer again refuses in linux_ax._state during resolve and the independently visible paragraph is present. Mousepad passes and access is never forced after a refusal.
Against: A different rejecting branch, failure to reproduce, or mismatched independent initial observation.
Refs: python/jevdual/linux_ax.py, scripts/linux/portable_desktop.py

## FWLQU4 · update · 2026-12-14 22:46
Resolves: FWLQ5 = failed
Observed: Writer's independent tree had 1,954 nodes and zero defunct or stale states. Its focused visible paragraph again matched. The production refusal occurred in resolve at _validate's reverse Parent comparison. The GTK title also failed the configured Writer suffix test. AT-SPI 2.52's exported focused and visible indices differed from the corresponding constants in the two new modules. Mousepad passed all checks.
Inferred: The binding needs a diagnosis at the exact parent-child edge. Separate metadata discrepancies warrant production review independently of the Writer refusal.
Next: Record role-only forward and reverse ancestry and a bounded title convention classification. Share these diagnostics with the production owner.
Refs: b5303ceb, results/portable-linux-v1-20261214/x11-writer-b5303ceb.json, results/portable-linux-v1-20261214/x11-mousepad-b5303ceb.json, results/portable-linux-v1-20261214/atspi-states.json

## FWLQ6 · prediction · 2026-12-14 22:46
Hypothesis: LibreOffice GTK exposes an additional wrapper in the top-down chain which is absent or different in the upward Parent property. The visible English title likely uses a Unicode dash.
Test: On the same registered Writer fixture, after production refusal, run a separate bounded read-only walk checking each parent edge. Export a small vocabulary of role codes, equality flags and a title separator enum only. Test the diagnostic projection for disagreement and redaction.
Predicts: At least one edge is consistently asymmetric and the title uses a non-ASCII separator. No additional append is attempted.
Against: A fully symmetric live chain, unexplained title variation, or evidence of drift instead of consistent asymmetry.
Refs: docs/experiments/portable-linux-v1.md, python/jevdual/linux_ax.py, python/jevdual/linux_wayland_writer.py

## FWLQU5 · update · 2026-12-14 22:47
Resolves: FWLQ6 = held
Observed: The second panel lists the root pane once. Its Parent property points to a different frame outside the forward path and that frame also lists the root pane once. The remaining edges agree. The title used an em dash. Writer received no input and Mousepad again passed.
Inferred: The GTK wrapper and internal Writer frame expose different ancestry. Accepting arbitrary mismatches would lose the retained identity guarantee.
Next: Characterize the hidden frame and the reverse path before deciding whether there is a narrow verifiable exception.
Refs: 77095ca1, results/portable-linux-v1-20261214/x11-writer-77095ca1.json

## FWLQ7 · prediction · 2026-12-14 22:47
Hypothesis: The root pane's alternative Parent is a stable frame in the same AT-SPI owner as the listed panel. Its child list, states, geometry or relation to the real frame may narrowly distinguish this structure from unrelated reparenting.
Test: In a fresh scratch Writer attempt retain role codes, safe state flags, frame coordinates, owner and title equality flags, child indices, repeated Parent equality and bounded reverse links. Stop at the original chain, null, different owner, loop or depth guard. Keep admission unchanged.
Predicts: The pane's Parent repeats exactly, names a frame of the same process and bus owner, and reciprocally lists the pane. The listed route still rejects mutation.
Against: A different owner, unstable or non-reciprocal relation, different initial refusal, or an undetected write.
Refs: results/portable-linux-v1-20261214/x11-writer-77095ca1.json

## FWLQU6 · update · 2026-12-14 22:49
Resolves: FWLQ7 = held
Observed: The separate frame shares the process, bus owner and exact title with the original frame and the root pane. It has a stable null Parent, index -1, and the root pane as its only child. Both frames are active and showing. The paragraph is focused, editable and enabled, with no SENSITIVE flag. No mutation was attempted.
Inferred: A stable GTK wrapper exists outside the ordinary ancestor chain. Its identity and independent editability policy each need explicit handling before this document can qualify.
Next: Hand the unchanged evidence to the production owners. Use a named revision and fresh prediction for any subsequent verification.
Refs: 98dda13b, results/portable-linux-v1-20261214/x11-writer-98dda13b.json, results/portable-linux-v1-20261214/atspi-modal.json

## FWLQ8 · prediction · 2026-12-14 22:50
Hypothesis: The alternate frame has the standard AT-SPI null sentinel. Openbox still reports the original XID active. Both raw bus state and independent libatspi will agree that the target is editable but lacks SENSITIVE.
Test: Repeat the unchanged Writer qualification. On the previously observed refusal record only the exact null-convention booleans, active-XID equality, toolkit enum, relevant interfaces and the independent flags.
Predicts: Null path and empty bus name, active original XID, a GTK toolkit, and no SENSITIVE on the exact paragraph through either API.
Against: A real reverse parent, no X11 activation, inconsistent state or mutation after refusal.
Refs: results/portable-linux-v1-20261214/x11-writer-98dda13b.json, scripts/linux/portable_desktop.py

## FWLQU7 · update · 2026-12-14 22:51
Resolves: FWLQ8 = failed
Observed: The path is the canonical AT-SPI null sentinel but the bus name was nonempty. The original XID was active, toolkit spelling was gtk, and the paragraph exposed both Text and EditableText. Two APIs agreed on editable without SENSITIVE. No edit was attempted.
Inferred: Testing for an empty name alone would misclassify this frame. A successful read would leave the existing write policy binding.
Next: Preserve strict edit policy and re-run when a narrowly qualified read path is available.
Refs: 958df13a, results/portable-linux-v1-20261214/x11-writer-958df13a.json

## FWLQU8 · update · 2026-12-14 22:54
Observed: Ubuntu 24.04 and Fedora 45 package metadata had no compositor. Arch Linux ARM provided Hyprland and Mesa. Direct launch as an ordinary user in a disconnected container with no DRM devices exited during CBackend creation. No output was observed.
Inferred: A packaged binary and software OpenGL alone did not supply a usable display backend.
Next: Try the preregistered nested alternative with a real Weston headless parent, retaining all isolation requirements.
Refs: a813c3e8, results/portable-linux-v1-20261214/hyprland-direct-a813c3e8.json

## FWLQ9 · prediction · 2026-12-14 22:54
Hypothesis: Weston can serve a software-rendered Wayland socket, but the nested Hyprland backend may still require a graphics device.
Test: Launch the same archived probe in nested mode with a 1440 by 960 Weston headless pixman output. Require at least one real monitor from Hyprland IPC before running any Writer action.
Predicts: The parent starts and Hyprland remains unassessed if it cannot initialize a renderer or output.
Against: Hyprland advertises a usable monitor, or the parent itself fails.
Refs: scripts/linux/portable_hyprland.py, docs/experiments/portable-linux-v1.md

## FWLQU9 · update · 2026-12-14 22:54
Resolves: FWLQ9 = held
Observed: Weston started its headless pixman output and exposed the parent socket. Hyprland exited during CBackend creation with no monitor evidence.
Inferred: A parent socket alone was insufficient. A software OpenGL parent may expose different graphics capabilities.
Next: Before closing native Wayland, try an OpenGL parent and retain a bounded backend diagnostic.
Refs: a813c3e8, results/portable-linux-v1-20261214/hyprland-nested-a813c3e8.json

## FWLQ10 · prediction · 2026-12-14 22:54
Hypothesis: The qualified read-only split-parent route in 401f99c0 should bind and read the exact Writer paragraph while still withholding edit permission. Mousepad should remain writable.
Test: Run the unchanged archived probe against 401f99c0 on the same disconnected Ubuntu desktop with fresh documents. Keep every registered control and the full workflow rule.
Predicts: Writer initial and stale-precondition checks pass, append refuses not_writable, fresh independent text remains unchanged and the retained handle refuses after movement. Mousepad passes completely.
Against: A failed initial bind, missed refusal, any Writer change, or broken Mousepad control.
Refs: 401f99c0, docs/experiments/portable-linux-v1.md

## FWLQ11 · prediction · 2026-12-14 22:54
Hypothesis: A software OpenGL Weston parent can expose a real Wayland display but may still lack the device or buffer capabilities required by Aquamarine.
Test: Try a fresh nested-gl mode with software GL, bounded Hyprland diagnostics, and the existing monitor IPC requirement. Never grant hardware access or synthesize a monitor result.
Predicts: Weston starts, Hyprland reports an initialization failure and no monitor is observed.
Against: A real monitor is available, or the parent fails first.
Refs: results/portable-linux-v1-20261214/hyprland-nested-a813c3e8.json

## FWLQU10 · update · 2026-12-14 22:56
Resolves: FWLQ10 = inconclusive
Observed: The new integrated 401f99c0 desktop exited before a Writer receipt was available. The launcher suppressed private diagnostics and returned status 1. Mousepad did not start. Import checks succeeded separately. This attempt has no app outcome.
Inferred: The new X11 scene query reads C-owned class hints through c_char_p fields and frees pointers converted from Python bytes. A native abort before geometry evidence would explain the early exit.
Next: Retain only fault-handler module/line identifiers and launcher exit status. Repeat on a fresh isolated session with the affected code before attempting a fix.
Refs: 401f99c0, python/jevdual/linux_x11.py, scripts/linux/portable_desktop.sh

## FWLQ12 · prediction · 2026-12-14 22:56
Hypothesis: Freeing the wrong XClassHint buffer aborts the probe during the first scene query.
Test: Use a named source archive with the exact affected linux_x11.py, Linux faulthandler output enabled and a redacted failure-only receipt. Retain source basename, line, function and exit status only. The independent harness must never recreate an absent write result.
Predicts: The fault stack identifies _read_x11_class reached from query_scene_state before any document operation.
Against: A completed probe, import or fixture error, different native failure, or missing diagnostic.
Refs: 401f99c0, python/jevdual/linux_x11.py

## FWLQU11 · update · 2026-12-14 22:56
Resolves: FWLQ12 = held
Observed: The archived Writer probe exited with code 134. Fault-handler source locations identify linux_x11._read_x11_class line 209, called from query_scene_state during the first filmed geometry check. This is the first class-hint XFree. No app evidence was produced.
Inferred: The pointer release at the scene query is the immediate failure site. The X11 owner's independent pointer-identity regression test supplies the mechanism.
Next: Re-run on e7b64ab6 with the corrected class-hint pointer handling.
Refs: 5fd4559c, e7b64ab6, results/portable-linux-v1-20261214/x11-writer-5fd4559c.json

## FWLQ13 · prediction · 2026-12-14 22:56
Revises: FWLQ10
Hypothesis: Preserving C-owned string addresses until XFree across the new scene query permits real geometry and the split-parent read-only check to finish.
Test: Fresh scratch sessions on e7b64ab6 with the same registered guardrails. Inspect both receipts and retained states after movement.
Predicts: Neither app aborts. Writer binds and reads the exact initial value, refuses the stale precondition and then the requested append, and remains unchanged. Mousepad passes all checks.
Against: A crash, failed initial read or geometry, accidental Writer write, missing refusal or incomplete Mousepad sequence.
Refs: 401f99c0, e7b64ab6, docs/experiments/portable-linux-v1.md

## FWLQU12 · update · 2026-12-14 22:57
Resolves: FWLQ13 = failed
Observed: The corrected X11 release allowed both desktops to complete without abort. Mousepad passed, but Writer stopped at resolve's ambiguity and modal gate before the split-frame verifier. The independent sample matched and no append ran.
Inferred: A duplicate role, modal marker, exact frame difference or separate reference to the secondary frame still blocks the new route.
Next: Classify each of those predicates on a fresh bounded read-only walk.
Refs: e7b64ab6, results/portable-linux-v1-20261214/x11-writer-e7b64ab6.json, results/portable-linux-v1-20261214/x11-mousepad-e7b64ab6.json

## FWLQ14 · prediction · 2026-12-14 22:57
Hypothesis: A hidden modal-role descendant or embedded second document role prevents the strict Writer read path from being selected.
Test: Repeat with diagnostics for the two document roles, paragraphs, modal bits and roles, bounded role ancestry, showing and active states, exact frame equality, alternate frame visibility in the forward tree and the null owner's identity. Do not store names or paths or retry a rejected operation.
Predicts: One of the additional roles is present despite the single visible, focused paragraph.
Against: A coordinate mismatch or an alternate frame in the forward tree alone, or an unreproduced failure.
Refs: python/jevdual/linux_ax.py, results/portable-linux-v1-20261214/x11-writer-e7b64ab6.json

## FWLQU13 · update · 2026-12-14 22:58
Resolves: FWLQ14 = held
Observed: The GTK frame has nine childless panel siblings marked MODAL with ACTIVE, SHOWING and VISIBLE all absent. There are no dialog, alert or file chooser roles. One document text and one paragraph were observed. The requested frame matches and the alternate frame is absent from the forward search. Its null sentinel belongs to the same process and bus owner.
Inferred: The intentionally broad modal guard blocks a read in this concrete Writer topology. Any narrower handling must distinguish inactive leaves from a real blocker and remain read-only.
Next: Share the sanitized projection and await the production owner's guarded revision.
Refs: fafba4c0, results/portable-linux-v1-20261214/x11-writer-fafba4c0.json

## FWLQU14 · update · 2026-12-14 22:59
Resolves: FWLQ11 = held
Observed: Weston 15 enabled the headless output with llvmpipe. Hyprland's DRM backend lacked a seat, and the nested Wayland request for wl_compositor v6 failed against the maximum advertised v5. Aquamarine reported no allocator. No usable Hyprland display appeared.
Inferred: This distinguishes real parent startup from child acceptance. A software wlroots parent can check whether the remaining limitation is specific to Weston.
Next: Probe a headless Sway parent on the same disconnected unprivileged image.
Refs: ce7f42c6, results/portable-linux-v1-20261214/hyprland-nested-gl-ce7f42c6.json, results/portable-linux-v1-20261214/arch-backends.jsonl

## FWLQ15 · prediction · 2026-12-14 22:59
Hypothesis: Sway on headless wlroots can supply the newer Wayland compositor protocol but may still not provide a render node or DMA-BUF allocator.
Test: Start unprivileged Sway with the headless backend and software pixman in the same isolated container, verify the advertised wl_compositor version with wayland-info and attempt the same Hyprland IPC monitor check. Inspect fixed diagnostics only.
Predicts: Sway starts and the v5/v6 mismatch goes away. Hyprland still has no usable output without a render device or DMA-BUF provider.
Against: No working parent, the same protocol mismatch, or usable Hyprland IPC with a real monitor.
Refs: results/portable-linux-v1-20261214/arch-backends.jsonl

## FWLQU15 · update · 2026-12-14 23:00
Resolves: FWLQ15 = inconclusive
Observed: The Arch Sway executable carries cap_sys_nice=ep. Under the existing container restrictions process creation failed with EPERM before parent startup. No monitor or protocol result was produced.
Inferred: The packaged binary asks for a capability unavailable inside this ordinary container.
Next: Use a user-owned byte-identical executable copy without the package's requested file capabilities. Grant no additional privileges.
Refs: 152a9245, scripts/linux/portable_hyprland.py

## FWLQ16 · prediction · 2026-12-14 23:00
Revises: FWLQ13
Hypothesis: The dedicated read-only path in 942d30bf can distinguish inactive panel leaves from an actual modal blocker, without granting a write on the split-parent branch.
Test: Run the same two fresh archived desktop workflows on 942d30bf. Use exact before and after digests and check all moved-window refusals.
Predicts: Both initial reads pass. Writer refuses append and stays unchanged. Mousepad still completes one append. No native crash or stale-read success occurs.
Against: A failed initial read, false Writer edit success, changed text, incorrect geometry, stale-element acceptance or regression on the Mousepad control.
Refs: 942d30bf, docs/experiments/portable-linux-v1.md

## FWLQ17 · prediction · 2026-12-14 23:00
Revises: FWLQ15
Hypothesis: A nonprivileged Sway binary can start its headless pixman output and expose a new enough protocol, but Aquamarine still needs a usable allocator.
Test: Retry the Sway probe on a byte-identical user-owned executable with no file capabilities. Use the original Docker caps and no devices, mounts or network.
Predicts: The parent advertises wl_compositor v6 or later and an output, while Hyprland fails without the required graphics capabilities.
Against: An unavailable parent, v5 protocol, or working child output.
Refs: 152a9245, docs/experiments/portable-linux-v1.md

## FWLQU16 · update · 2026-12-14 23:01
Resolves: FWLQ16 = failed
Observed: The new gate reached the split-frame verifier but halted on the inactive-panel predicate at linux_ax._writer_read lines 318–321. Geometry and all Mousepad checks passed. Writer remained unchanged before append.
Inferred: A panel property is distinct from the assumed ordinary frame child.
Next: Inspect the inert slots' reverse links, owner and indices with the same bounded projection.
Refs: 942d30bf, results/portable-linux-v1-20261214/x11-writer-942d30bf.json, results/portable-linux-v1-20261214/x11-mousepad-942d30bf.json

## FWLQ18 · prediction · 2026-12-14 23:01
Hypothesis: Hidden modal panel slots may be unparented in the reverse direction despite unique membership in the frame, similar to the internal Writer frame.
Test: Add private-data-free panel owner, focused and state flags, geometry, reverse index, duplicate counts, parent and null-link comparisons on a fresh refused Writer verification. Keep production checks unchanged.
Predicts: At least one otherwise inactive slot has an absent or different Parent, while remaining a unique same-owner frame child.
Against: All slot links are symmetric, a live visible blocker exists, a slot belongs to another owner or a duplicate slot is present.
Refs: 942d30bf, scripts/linux/portable_desktop.py

## FWLQU17 · update · 2026-12-14 23:02
Resolves: FWLQ18 = held
Observed: The nine inactive panel leaves were each listed once in positions 1 through 9. Each had state bits 8,16,24, an empty name, no children, sentinel offscreen geometry, and index -1. The repeated non-null Parent belongs to the same owner but is neither window nor app and lists the slot zero times.
Inferred: A direct Parent check cannot establish the actual GTK slot relationship. The exact identity of each referenced control is needed.
Next: Classify reverse targets using the installed numerical AT-SPI role enum and forward-path indices, with no text retained.
Refs: 6107c1c7, results/portable-linux-v1-20261214/x11-writer-6107c1c7.json

## FWLQ19 · prediction · 2026-12-14 23:02
Hypothesis: Inactive GTK panel slots refer to the associated in-tree toolbar controls even though the main frame lists these slots separately.
Test: On a new refused Writer probe, classify each slot's stable reverse parent by numeric AT-SPI role mapped by the installed enum. Check unique forward membership, same owner, active flags, title-free ancestry and control indices.
Predicts: Stable same-owner button-like controls under the original frame can be distinguished from foreign objects. No Writer mutation occurs.
Against: A parent outside the bound frame tree, unexplained aliasing, mismatched roles, drift or an attempted write.
Refs: results/portable-linux-v1-20261214/x11-writer-6107c1c7.json

## FWLQU18 · update · 2026-12-14 23:03
Resolves: FWLQ19 = failed
Observed: All nine reverse parents are distinct toggle buttons. Each has the same owner as the original application and states enabled, focusable, sensitive and visible, without showing, active, focused or checked. Each has a nonempty name, no children and no relations. None is in the forward tree. The controls group reports same_owner false for an absent forward path. The modal_nodes group separately confirms the actual Parent owner match.
Inferred: The control role was predictable. A reciprocal path through the forward tree cannot be assumed.
Next: Bound an upward-only walk to determine whether these controls are unparented, part of another wrapper or connected to an existing node.
Refs: 1da7439d, results/portable-linux-v1-20261214/x11-writer-1da7439d.json

## FWLQ20 · prediction · 2026-12-14 23:03
Hypothesis: The off-tree toggle buttons are hidden popover anchors whose parents either resolve to the original frame or terminate at GTK's canonical null sentinel.
Test: On the same refused read, bound the upward walk by depth, same owner, exact UID-qualified process identity and a cycle check. Export only role and state enums, nonsecret indices and reference equality flags. Keep every production guard.
Predicts: All nine anchors are structurally alike, with no active, checked or showing toggle. The upward paths terminate at known references or the same-owner null sentinel.
Against: Unbounded, foreign or uncertain ancestry, conflicting reverse paths or a visible active anchor.
Refs: 1da7439d, scripts/linux/portable_desktop.py

## FWLQU19 · update · 2026-12-14 23:04
Resolves: FWLQ20 = inconclusive
Observed: Each reverse control traverses a stable, reciprocal toggle-button, filler, panel and toolbar path into a shared scroll pane. The diagnostic projection stopped at twelve levels without reaching the root.
Inferred: The independent display cap obscures the rest of the ancestry. No additional application authority follows from the partial tree.
Next: Inspect up to the production depth bound, keeping the same process, bus, node and time constraints and preserving all prior evidence.
Refs: c68292e1, results/portable-linux-v1-20261214/x11-writer-c68292e1.json

## FWLQ21 · prediction · 2026-12-14 23:04
Revises: FWLQ20
Hypothesis: The shared scroll pane has a short remaining upward path which terminates at the known tree or an unparented wrapper.
Test: Use the production depth cap only for the diagnostic projection. Never modify production traversal, admission or timing. Check termination and reciprocity through the final links.
Predicts: All nine paths terminate consistently and safely within the existing production depth and owner bounds.
Against: Ambiguous, foreign or drifting parentage, absent termination or diagnostic timeout.
Refs: c68292e1, docs/experiments/portable-linux-v1.md

## FWLQU20 · update · 2026-12-14 23:04
Resolves: FWLQ21 = held
Observed: The nine reverse paths all converge on the exact retained root pane after 16 or 17 nodes. Roles match the numerical enums. The same owner and stable parent checks hold throughout. Every intermediate index agrees except the common last hidden scroll pane, whose index equals the root's child count and whose reference does not occur in that list.
Inferred: There is a consistent GTK signature for this revision, with an explicit final asymmetry. An arbitrary reverse link would still be insufficient evidence.
Next: Return this diagnostic to the production owner and retain the read-only scope.
Refs: 8eeb642e, results/portable-linux-v1-20261214/x11-writer-8eeb642e.json

## FWLQU21 · update · 2026-12-14 23:08
Resolves: FWLQ17 = held
Observed: A plain byte-identical copy of Sway started a headless parent with a v6 compositor and real output but no DMA-BUF. The unprivileged Hyprland child again exited on missing protocols, allocator and seat availability.
Inferred: Correcting the parent protocol version cannot supply the missing graphics backend.
Next: Keep the optional Wayland arm unassessed and preserve the startup receipts.
Refs: 683bfa00, results/portable-linux-v1-20261214/hyprland-sway-683bfa00.json, results/portable-linux-v1-20261214/arch-container.json

## FWLQU22 · update · 2026-12-14 23:08
Resolves: FWLQ2 = inconclusive
Observed: The packaged compositor failed directly and with real unprivileged Weston and Sway parents. None exposed a native Hyprland Writer client.
Inferred: This host cannot establish the native document result inside the registered isolation limits.
Next: Leave Wayland document and portal qualification to an authorized desktop with suitable graphics support.
Refs: docs/experiments/portable-linux-v1.md, results/portable-linux-v1-20261214/

## FWLQ22 · prediction · 2026-12-14 23:08
Revises: FWLQ16
Hypothesis: The final reverse-ownership checks on the inactive toolbar popup anchors now identify the exact split-parent Writer paragraph for readback, without conferring write authority.
Test: Run the same two X11 archives from 5074681c against new disposable documents with all original guards and deadlines.
Predicts: Both initial reads pass. Writer refuses the bad precondition and the append with unchanged text. Mousepad qualifies for all checks. Both reject the moved scene and element.
Against: A failed initial read, missed refusal, incorrect edit or content, native crash, stale acceptance or Mousepad regression.
Refs: 5074681c, docs/experiments/portable-linux-v1.md

## FWLQU23 · update · 2026-12-14 23:09
Resolves: FWLQ22 = held
Observed: Both 5074681c desktop archives verified initial exact text, a stale append precondition, original window geometry and moved-scene and element refusals. Writer refused the authorized attempt with not_writable. Its independent post-attempt digest matched the original content. Mousepad alone met every workflow check.
Inferred: The narrow Writer fix supports an exact read on this GTK build. It leaves the original writable-document prediction unsatisfied.
Next: Close the document comparison and preserve both qualified and unqualified evidence.
Refs: 5074681c, results/portable-linux-v1-20261214/x11-writer-5074681c.json, results/portable-linux-v1-20261214/x11-mousepad-5074681c.json

## FWLQS1 · summary · 2026-12-14 23:11
Established: Xvfb and Openbox established real application geometry, scene invalidation and exact text readback. The final 5074681c Mousepad workflow qualifies. The split-parent Writer path is read-only and correctly leaves the original digest unchanged. Startup diagnostics establish an unavailable native Hyprland backend within the isolation limits.
Uncertain: Hardware-backed Wayland, portal consent, other GTK versions, Writer editing, persistence and video quality remain outside the verified evidence.
Decision: Keep the X11 result scoped to this GTK configuration. Use a separate registered experiment for the Chromium window and real pointer.
Refs: docs/experiments/portable-linux-v1.md, docs/portable-linux-qualification.md, results/portable-linux-v1-20261214/, tests/test_portable_linux_desktop.py
