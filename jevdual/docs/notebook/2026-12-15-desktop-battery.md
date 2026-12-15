# Actual CLI and isolated single-window development battery

## FWDB1 · prediction · 2026-12-15 05:09
Hypothesis: The Arch worker's signed Chromium build and ARM64 CUA wheel support an ordinary pinned browser session, preflight, real pointer motion and one observed click on the fully visible Orders control.
Test: Prepare the operator harness without changing the app or the production guards. Test receipt and capture controls offline, then run visible_filter on Harbor on a fresh offline VM and independently check the state and private silent video. No external judge or alternate controller.
Predicts: One held browser session, one dispatched click, a complete movement and a verified independent app result. The recorder and browser exit, custody is released, and the host can decode a changed picture.
Against: A dependency failure, stale or incorrect target, failed or extra dispatch, missing interaction evidence, wrong capture, nonempty reservation or contradictory verification.
Refs: docs/experiments/film-desktop-battery-v1.md, scripts/linux/arm_vm/worker_display.py, scripts/linux/portable_input.py

## FWDBU1 · update · 2026-12-15 05:12
Resolves: FWDB1 = failed
Observed: At 7055d214 fifteen offline controls passed. The VM stopped before browser startup with DBusErrorResponse at the accessibility stage. No input was attempted.
Inferred: The Ubuntu test helper requests ScreenReaderEnabled. This build of AT-SPI only exposes IsEnabled, as seen in the working native Writer VM.
Next: Use the same VM-specific registry startup as Writer, keeping the exact IsEnabled, registry-owner and page checks.
Refs: 7055d214, scripts/linux/arm_vm/writer.py, scripts/linux/portable_browser.py

## FWDB2 · prediction · 2026-12-15 05:12
Hypothesis: The guest-native setup can initialize the Arch accessibility registry and allow a normal held session.
Test: Repeat the same registered scenario on a new guest and committed revision. Require the original independent receipt, application result, recording and cleanup checks. Retain all unsuccessful attempts.
Predicts: Registry and Chromium start successfully and a single click is verified with the original checks.
Against: Any missing evidence, additional dispatch, error, changed app or failure of the independent checks.
Refs: FWDBU1, docs/experiments/film-desktop-battery-v1.md

## FWDBU2 · update · 2026-12-15 05:13
Resolves: FWDB2 = failed
Observed: At bfdeae80 the actual held session dispatched a single click with one confirmed receipt. The app oracle returned true with 32 browser moves. All 169 frames of the single H.264 track decoded. The supervisor returned JSONDecodeError and could not attest clean completion.
Inferred: The worker supervisor assumes stdout contains exactly one JSON object. A desktop activation peer can share the same output stream. The precise extra bytes were not retained.
Next: Use an exclusive result file in the new private VM home for this helper only. Suppress auxiliary stdout and reject missing, linked or wrong files.
Refs: bfdeae80, scripts/linux/arm_vm/worker.py, scripts/linux/arm_vm/battery.py

## FWDB3 · prediction · 2026-12-15 05:13
Hypothesis: A separate bounded result can preserve the outer supervisor decision without accepting incidental process output.
Test: Repeat the same registered scenario on a new guest and committed revision. Require the original independent receipt, application result, recording and cleanup checks. Retain all unsuccessful attempts.
Predicts: The same app, command and recording checks pass, with shutdown and final release also verified.
Against: Any missing evidence, additional dispatch, error, changed app or failure of the independent checks.
Refs: FWDBU2, docs/experiments/film-desktop-battery-v1.md

## FWDBU3 · update · 2026-12-15 05:14
Resolves: FWDB3 = held
Observed: At e3c11449 one held session preflighted and dispatched one click. The CLI and independent app confirmed. The browser observed 32 moves, and the host decoded a single 169-frame 1440×960 H.264 track with no audio. One arrival and the click joined the ledger, the holder and reservation were released and the VM halted cleanly.
Inferred: The independent private result restores an explicit status. This supersedes only the missing supervisor evidence for the new attempt.
Next: Extend the prepared VM runner to the remaining named workflows. Reuse the application oracle, keep support limits explicit and count each development failure.
Refs: e3c11449, scripts/linux/arm_vm/battery.py

## FWDB4 · prediction · 2026-12-15 05:14
Hypothesis: The same held session, focus check, wait and typing path can qualify the panel, new project, exact multiline note, menus, map control, local export, switch between layouts and synthetic recorder recovery.
Test: Bind each independently in fresh offline VMs, retaining preflight, foreground owner, placement, receipt, event order, independent readback, video and cleanup evidence. Validate frozen targets and edited evidence offline. No retries or alternative input after a refusal or uncertain delivery.
Predicts: Each supported combination completes its declared steps exactly once. A missing control, unresolved action, altered projection or unsupported field fails with an attributable reason. All eight scenarios can produce a verified result on Harbor.
Against: Any necessary action is refused, any route loses evidence or a negative case qualifies.
Refs: FWDBU3, evals/film_battery/README.md, docs/experiments/film-desktop-battery-v1.md

## FWDB5 · prediction · 2026-12-15 05:14
Hypothesis: The public drag-points route can move the single card in the full-viewport isolated window using two currently visible endpoints without browser synthesis or a second controller.
Test: In a separate guest without a concurrent browser session or reservation, validate both endpoints against the owned window twice, preflight the button state, run one guarded physical drag with its own trace, then check X11, page-level contact, reopened application outcome, custody and decoded video. Refuse changed or hidden endpoints.
Predicts: One drag, one release, one move to Doing, no click replay or remaining hold. The drag's own action and trace have independent monotonic bounds. No browser-session ledger is claimed for this stand-alone command.
Against: An unverified recipient, duplicate movement, held button, missing or contradictory evidence or a refusal.
Refs: FWDBU3, python/jevdual/point_drag.py, evals/film_battery/app.js

## FWDB6 · prediction · 2026-12-15 05:14
Hypothesis: The registered helper can be packaged into a single opt-in CLI per scenario with no long-lived builder, and a host can report only simultaneous proof from command, app, motion, video and cleanup.
Test: Stage the exact committed source and verified ARM64 wheel with the pinned base and a fresh offline, automatically discarded utility container. Check independent host projection, valid and changed evidence, bounded path and source controls. Qualify the frozen battery only after development failures are recorded.
Predicts: The launcher refuses mismatched inputs, and verified runs retain fresh private evidence. A stale, edited, absent, truncated or contradictory source cannot qualify the corresponding case.
Against: Any incomplete run qualifies, any unsafe reuse or the host discards a failed attempt.
Refs: FWDBU3, docs/experiments/film-desktop-battery-v1.md, scripts/linux/arm_vm/run_pair.sh

## FWDBU4 · update · 2026-12-15 05:19
Resolves: FWDB4 = failed
Observed: The panel, form and menu finished on Harbor. In the note case the insertion reader checked all six bursts but the field in the next observation contradicted the expected value. The CLI refused to confirm and the attempt ended before Save. This guest also logged a kernel fault during shutdown after delivering its failed-CLI report. Exclude that boot; keep its records.
Inferred: The field projection for a multi-block contenteditable needs independent examination. The app, producer and menu may each expose different views.
Next: Reproduce in a simulated session and headless development case before repairing any production path. Continue other independent probes once each.
Refs: ac2e2510, python/jevdual/performance_receipt.py, evals/film_battery/app.js

## FWDB7 · prediction · 2026-12-15 05:19
Hypothesis: A generic browser menu flattens block separators in a plain contenteditable even though the isolated reader and the actual saved note agree about newlines. The discrepancy is a lossy projection and not an edit in this example.
Test: Compare the real pinned browser projection with the independent reader in a disposable development page. Reproduce through the simulated CLI first. Require a fresh exact observation of the same focused recipient after the generic view, with negative tests for actual drift, identity, missing evidence, stale observations and secrets. Try a fresh Harbor note case on the committed change.
Predicts: The baseline stops after a verified multiburst edit. With specific independent proof the note saves once and exactly, but no unrelated, stale, shifted or unchecked field is confirmed.
Against: The projections agree; the bug is a different producer error; a wrong value can confirm; or the new attempt fails.
Refs: FWDBU4, tests/test_session_scenarios.py, tests/test_paced_receipts.py, python/jevdual/effectors/typed_input.py

## FWDB8 · prediction · 2026-12-15 05:22
Hypothesis: The recover flow's four acknowledged commands can precede the end of playback. A settled app report during playback is not the saved result.
Test: In the caller, wait under a fixed monotonic deadline for the very same recording to reach saved with the existing independent oracle. Test stale attempts, invalid evidence, permanent playback and delayed completion before the next disposable real guest. Never send Stop again.
Predicts: The incomplete state waits only while finalizing on one attempt. Once the original clip ends, the original oracle confirms without a second write. Stale, interrupted or timed out evidence stays unverified.
Against: Playback never finishes, any fresh additional input is required, or a partial result qualifies.
Refs: ac2e2510, evals/film_battery/media.js, evals/film_battery/oracle.py, scripts/linux/arm_vm/battery.py

## FWDB9 · prediction · 2026-12-15 05:22
Hypothesis: Limiting only the battery guests to one virtual CPU retains sufficient browser capacity and gives an independent way to check shutdown stability after two failed development attempts reported kernel faults at shutdown.
Test: Use a distinct battery boot mode and retain the original worker and Wayland configurations. Validate missing files, identities, clock order, clean stop and guest error controls. Use the unmodified guest kernel and guest protections. Test a fresh pair of affected development scenarios separately. Keep failed boots and never reuse their shares or replay.
Predicts: Two new battery boots power off cleanly. Any missing stop, kernel fault or truncated log is rejected even if the application succeeded.
Against: Another guest kernel fault, recurring ownership or timing refusal or a false pass. A clean pair alone cannot establish a kernel fault's cause.
Refs: ac2e2510, FWDBU4, scripts/linux/arm_vm/Boot.swift

## FWDB10 · prediction · 2026-12-15 05:24
Hypothesis: The focus transition already measured for small labelled forms can qualify an explicitly named empty multiline contenteditable textbox on the main document, without admitting an existing rich document or treating a successful press by itself as proof.
Test: Use the existing missing-plain-field CLI scenario from the note diagnosis, the isolated Chromium reader and a real fresh note guest. Check exact label, empty root, document, visible bounds, node continuity and before/after focus. Reject inherited editing hosts, changed labels, secret controls, disabled, filled or nested structures.
Predicts: The empty labelled textbox gains the same narrow identity proof before and after focus, and only the actual focus transition earns a confirmed click. Other cases remain unassessed or refused. A type still needs separate exact readback.
Against: An ineligible field gains evidence, a reader mutates focus or a real note click stays unconfirmed.
Refs: FWDBU4, tests/test_session_scenarios.py::test_filmed_focus_only_click_proves_same_field_transition, tests/test_film_field_identity.py

## FWDBU5 · update · 2026-12-15 05:26
Resolves: FWDB6 = failed
Observed: The checksum passed. The staging pipeline then ended without a source disk, launch, exchange or input. In the isolated read-only container the extracted binary had mode 0644. Executability cannot be checked by attempting execution on a noexec scratch mount. The raw ext4 builder itself worked.
Inferred: The archive reader omitted the wheel's Unix executable mode. Keep the builder's noexec policy and verify the executable's stored mode instead.
Next: Restore the expected mode on just the verified binary before packing the disk. Exercise host checks at the corrected revision.
Refs: a110ef42, scripts/linux/arm_vm/run_battery.sh

## FWDB11 · prediction · 2026-12-15 05:26
Hypothesis: Setting the verified binary's disk mode explicitly while keeping the ephemeral builder non-executable is enough to launch the isolated guest and retain inspectable inputs for a host verifier.
Test: Repeat FWDB6 from a new directory and revision. Verify the binary mode, failed source controls, one-boot limit, and projected application, movement, custody, video and shutdown evidence independently. Mutate copies of the evidence, including the manifest and guest shutdown record.
Predicts: Both affected scenarios can launch. An existing directory, unverified binary or wrong request stops before boot. Changed evidence cannot yield an accepted host projection.
Against: The source cannot be staged correctly, a failure is discarded, or an invalid projection is credited.
Refs: FWDBU5, FWDB6, FWDB9

## FWDBU6 · update · 2026-12-15 05:28
Resolves: FWDB7 = held
Observed: The simulated CLI reproduced typing_unverified before the change. Chromium showed the block break in innerText and the pinned semantic transformation collapsed it. Six scenarios and two headless cases distinguish a true exact value from the same preview after an intervening edit, stale read, missing proof, different node or other value. The fresh guest confirmed typing and reopened precisely the intended note once. A different failure remained in the application's intermediate event history.
Inferred: The semantic preview needed an independent check. It still cannot prove success alone.
Next: Keep the menu unchanged. Investigate the transient empty line separately.
Refs: 12cdd274, 45e18acc, tests/test_typed_input_browser.py, tests/test_session_scenarios.py

## FWDBU7 · update · 2026-12-15 05:28
Resolves: FWDB10 = held
Observed: The reader first failed the empty-host positive case. It now admits only the named empty root under the tested constraints, with the other eleven controls refused. The initial note click confirmed on a measured focus transition. Save was dispatched and observed by the local app but the generic CLI had no visible diff for it.
Inferred: Focus proof and application outcome are separate claims.
Next: Retain that distinction in the host verification.
Refs: c8f13567, 45e18acc, tests/test_film_field_identity.py

## FWDBU8 · update · 2026-12-15 05:28
Resolves: FWDB8 = failed
Observed: The local fixture tests overlooked that after.visible is the result's visibility. It was false during playback with after.active true. The first check therefore refused before the new wait.
Inferred: A visible success message is necessary for qualification but cannot be a prerequisite to wait for it.
Next: Check the active page and fixed file during playback. Require the message for the final result.
Refs: 45e18acc, evals/film_battery/app.js, evals/film_battery/oracle.py

## FWDB12 · prediction · 2026-12-15 05:28
Hypothesis: Sending a nonempty line's first text with the preceding LF in a qualified block editing host will avoid publishing a transient extra empty line through innerText. The unchanged development observer can then see a monotonic edit, including the saved note.
Test: In the existing CLI scenario and Chromium page capture a line-ending-only insert followed by more text. See the non-monotonic sequence before changing the typing plan. Combine only an interior single break and the immediately following text when the editing host is eligible. Require exact content, prior terminal block continuity, document, caret and claim. Test blank, leading and trailing lines and substitutions, then a new real guest.
Predicts: An unambiguous single break between ordinary words produces only growing prefixes. Every saved line matches, append and structural controls still stop on drift, other fields keep their original pacing.
Against: Intermediate text still shrinks, insertion changes the intended bytes, an extra write occurs or a replaced terminal block is accepted.
Refs: FWDBU6, tests/test_typed_input_browser.py, python/jevdual/typed_input.py, evals/film_battery/app.js

## FWDB13 · prediction · 2026-12-15 05:28
Hypothesis: The original recover result appears after the same clip plays to completion, including a period with no visible success message.
Test: Simulate an active page with a hidden result during playback, an inactive page, a result still missing at completion and a changed artifact. Re-run the committed guest once. Keep the original 15 second budget, result and reopened file requirements.
Predicts: One successful save after the hidden period and exact playback completion. Inactive or changed evidence cannot qualify.
Against: The same clip never reaches a visible saved state, or a missing result or changed clip is accepted.
Refs: FWDBU8, scripts/linux/arm_vm/battery.py

## FWDBU9 · update · 2026-12-15 05:31
Resolves: FWDB13 = held
Observed: The prior wait refused the simulated hidden result. With the correction 29 battery tests passed. A new guest confirmed all four operations and the original oracle saw a visible saved result after decoding the same reopened clip.
Inferred: The early report was an intermediate observation. The recording itself was usable.
Next: Include the playback checkpoint and final byte fingerprint in host verification.
Refs: 45ebcd94, scripts/linux/arm_vm/battery.py, tests/test_desktop_battery.py

## FWDBU10 · update · 2026-12-15 05:31
Resolves: FWDB12 = inconclusive
Observed: Eight CLI and Chromium cases reproduced the transient line. All eight passed after grouping the two bursts, with the original block and caret proof. The next real guest confirmed the focus and typing operations but its approach to Save stopped with playback_stall. There was no Save delivery or reopened result.
Inferred: Intermediate prefixes were correct in controlled tests, but this attempt cannot establish the complete recorded workflow.
Next: Test the live route with less CPU competition. Keep this refusal and never resume it.
Refs: 9fb29259, tests/test_typed_input_browser.py, python/jevdual/drag.py

## FWDB14 · prediction · 2026-12-15 05:31
Hypothesis: A single guest with no concurrent host tests and a lower scheduling priority for its recorder has enough CPU budget to execute the complete note and map at the original playback limits.
Test: Run one fresh development guest per affected route on the new revision. Check recording throughput, application events and saved state, end-of-input, guard, and all terminal logs. Maintain 24 fps, the same encoder and no-retry or tolerance changes.
Predicts: The complete note and map can finish without an aborted leg, the note reopens once with monotone prefixes, and each recording decodes fully. This is a feasibility check, not a comparison assigning cause.
Against: Either recording loses coherence, a note prefix shrinks, an approach aborts or a control is bypassed.
Refs: FWDBU10, scripts/linux/arm_vm/worker_display.py, scripts/linux/arm_vm/battery.py

## FWDB15 · prediction · 2026-12-15 05:31
Hypothesis: A canvas pan and the note Save can be measured by the app even where a semantic menu sees no diff. That application evidence must be proved before continuing, while retaining any suspected_noop in the CLI.
Test: Before any next input, require the same settled attempt, unchanged preceding event history, a single requested pan and matching center, or a single note save and the full original oracle. Reject all unrelated suspected or ambiguous outcomes. Retain an action and app checkpoint pair and verify again on the host. Test changed targets, extra events, receipts, and edited state.
Predicts: Only these exact app-proven changes can proceed after a silent menu, neither projected as CLI confirmed. Any mismatch stops before the next input.
Against: Any unmeasured or replayed action advances, or these two independent app changes cannot be verified.
Refs: ac2e2510, FWDBU7, evals/film_battery/oracle.py

## FWDBU11 · update · 2026-12-15 05:34
Resolves: FWDB14 = held
Observed: Both new guest routes completed on the same source. The note had five increasing prefix events and one exact reopened record. The map advanced east, zoomed and selected the pier. Both private H.264 files decoded completely.
Inferred: These two flows are feasible at the existing input limits. The observation does not attribute the earlier failure to CPU scheduling.
Next: Bind every exchanged file digest to the guest terminal record and check on the host.
Refs: 793ae700, tests/test_desktop_battery.py, scripts/linux/arm_vm/battery.py

## FWDBU12 · update · 2026-12-15 05:39
Resolves: FWDB5 = held
Observed: The isolated command returned dropped, one release and a button-up observation. Chromium saw one down, moves and one up. The reopened card was in Doing. All 121 video frames decoded. The post-hoc semantic host check accepted the original gesture and the release controls refused missing or contradictory evidence.
Inferred: One physical X11 drag can qualify this layout independently of browser input. This exploratory run predates the guest digest manifest.
Next: Require a new sealed drag on each layout.
Refs: ac2e2510, 3400fb2d, tests/test_desktop_battery_evidence.py

## FWDBU13 · update · 2026-12-15 05:39
Resolves: FWDB9 = held
Observed: The single-CPU guests for both affected cases stopped cleanly, including the attempts that failed the app checks. On review the earlier two-CPU panel attempt also had a kernel error despite a guest stop. The guard rejected it. The new single-CPU panel and Folio recovery guests stopped and verified.
Inferred: The new boot configuration is usable for development. The cause of the earlier shutdown faults remains unassigned.
Next: Exclude every boot with a kernel fault even after a verified application change.
Refs: ac2e2510, 45e18acc, 3400fb2d, scripts/linux/arm_vm/Boot.swift

## FWDBU14 · update · 2026-12-15 05:39
Resolves: FWDB11 = held
Observed: The offline staging command produced new private disk images without running the driver in the builder. A bad wheel, unexpected app, unknown scenario and existing attempt refused before launch. A new panel and Folio recovery attempt both sealed successfully. The panel checks rejected sixteen internal changes with recomputed file digests plus five independent file substitutions or truncations in a private copy, including a different playable MP4. The original still verified.
Inferred: The checks detect both byte and semantic contradictions. The local digest record assumes trusted guest and host code and is not an externally signed attestation.
Next: Freeze the complete browser development run.
Refs: 45e18acc, 3400fb2d, scripts/linux/arm_vm/battery_evidence.py, tests/test_desktop_battery_evidence.py

## FWDBU15 · update · 2026-12-15 05:39
Resolves: FWDB15 = held
Observed: Both the map pan and the note Save had one new matching app event and independently verified state while the original generic receipt stayed suspected_noop. The two check paths refused changed history, duplicates, missing events, stale attempts, unrelated targets and uncertain outcomes.
Inferred: In those two exact cases a silent menu cannot distinguish failure from success. An application readback can. The CLI claim was not changed.
Next: Keep each evidence source distinct in the full report.
Refs: 793ae700, 3400fb2d, tests/test_desktop_battery.py

## FWDB16 · prediction · 2026-12-15 05:39
Hypothesis: All ten browser scenarios can complete on the two declared layouts from one immutable checkout, with no reruns per case and no extra controller.
Test: At this prediction commit run every route once per layout in fresh isolated single-CPU guests, sequentially, Harbor then Folio for each route in ROUTES order. Seal only fully verified attempts and re-open their manifests independently. Do not edit the benchmark, relax checks, retry or skip a refusal. If any attempt fails, retain its evidence and report that combination separately even if a later diagnostic passes.
Predicts: 20 distinct guest boots, 20 application and host passes, no kernel or custody fault and no unverified delivery. Generic silent clicks will be reported separately where proven only by the app. The recordings remain ungraded for cinema.
Against: Any case fails even one required check, or a silent click proceeds without exact application evidence.
Refs: docs/experiments/film-desktop-battery-v1.md, 3400fb2d, scripts/linux/arm_vm/run_battery.sh

## FWDBU16 · update · 2026-12-15 05:52
Resolves: FWDB16 = failed
Observed: Twelve of the twenty original boots at 12cf43b9 sealed. All twenty guests returned application success and released. The host rejected seven clips at video_format. Their average rates differed from 24/1. The Folio visible-filter guest reported a kernel BUG in mm/filemap.c on shutdown after emitting its terminal record. No attempt was retried.
Inferred: A single CPU does not eliminate this kernel fault, despite the smaller FWDB9 probe. The average-rate failures are consistent with contention. These results do not identify a cause or qualify an entire batch.
Next: Retain the rejected attempts, check the app records independently, and test a separate guest configuration under the same acceptance rules.
Refs: 12cf43b9, FWDBU13, scripts/linux/arm_vm/battery_evidence.py, docs/experiments/film-desktop-battery-v1.md

## FWDB17 · prediction · 2026-12-15 05:52
Revises: FWDB9
Hypothesis: A different signed VM kernel with the same private userspace and a dedicated second vCPU can isolate the shutdown problem while meeting the existing frame requirement without manipulating presentation times.
Test: Launch fresh guests on the available LinuxKit 7.0.14 ARM64 kernel, first on Harbor panel and then on Folio multiline if the first boots. Check the exact driver pin, private mount, non-root account, no networking, independent application and input records, 24/1 H.264 average, full decode and clean kernel exit. Stop if its required boot drivers or service prerequisites are absent.
Predicts: Both attempts boot, prove one delivery per action and seal at the unchanged rate, with no kernel fault on exit.
Against: A launch, identity or service failure, missing input evidence, a recording refusal, a kernel error or dirty shutdown.
Refs: FWDBU16, docs/experiments/film-desktop-battery-v1.md, scripts/linux/arm_vm/Boot.swift

## FWDB18 · prediction · 2026-12-15 05:52
Hypothesis: The failed batch can be summarized with separately reproducible app and recording diagnoses without accidentally admitting a failed original, edited copy or duplicate boot.
Test: Independently verify the recorded before/after app state with the existing oracle for each original attempt. Reopen all accepted manifests, retaining the original failures and safe reason codes. Exercise invalid file digests, missing cases, malformed results, failed shutdown, bad movie and duplicated boots. Only a complete set with all original verified records may pass.
Predicts: The public aggregate reconciles the original outcomes, reports only independently checked results, contains no private app state or raw guest data and never counts a rejected attempt as verified.
Against: A missing, edited, repeated or refused case enters the verified count, or a private value escapes.
Refs: 12cf43b9, scripts/linux/arm_vm/battery_evidence.py, tests/test_desktop_battery_evidence.py

## FWDBU17 · update · 2026-12-15 05:52
Resolves: FWDB17 = failed
Observed: The 7.0.14-linuxkit image reached the unprivileged account and stopped with network_device on the Harbor probe. The launcher provided no network device. No browser, recording or action started. Its kernel image contains the built-in fb_tunnels option and tunnel drivers.
Inferred: A default kernel-created tunnel is a candidate explanation. It is unsafe to accept an extra interface based on its apparent type.
Next: Test a boot option to avoid creating fallback tunnel interfaces. Keep the exact loopback-only admission predicate, empty VM network configuration and remaining controls.
Refs: 7e4bac1f, scripts/linux/arm_vm/probe.py check_isolation

## FWDB19 · prediction · 2026-12-15 05:52
Revises: FWDB17
Hypothesis: Suppressing the kernel's default fallback tunnels on the dedicated battery boot will produce a loopback-only guest.
Test: Use fb_tunnels=none for battery only with no emulated NIC, recompile and sign the launcher. Repeat the planned two cases in fresh guests on the next commit if the first can start. Retain a refusal on any non-loopback interface, dirty exit or missing evidence.
Predicts: Both guests satisfy the existing isolation checks and produce verified panel and multiline recordings at 24/1.
Against: An additional interface remains, a guest cannot run the app, or either host fails to seal the original evidence.
Refs: FWDBU17, scripts/linux/arm_vm/Boot.swift, scripts/linux/arm_vm/probe.py

## FWDBU18 · update · 2026-12-15 05:54
Resolves: FWDB19 = failed
Observed: The LinuxKit worker again stopped at network_device with the amended boot line and no emulated network hardware. No action or clip was produced.
Inferred: The fallback tunnel option alone is insufficient on this kernel.
Next: Diagnose the category of extra interfaces without publishing arbitrary interface names or addresses.
Refs: e2d75fcf, FWDB17

## FWDB20 · prediction · 2026-12-15 05:54
Hypothesis: One or more built-in, non-tunnel virtual adapters are present at boot.
Test: Add a fixed allowlist of virtual interface categories to the existing refusal only. Test a clean guest, missing loopback, several familiar classes and an unrecognized private label. Boot another disposable guest. No change to the sole-loopback requirement.
Predicts: The diagnostic returns at least one known additional virtual adapter. No arbitrary name is emitted and the browser cannot start.
Against: Only unknown, physical or tunnel interfaces, no class evidence, disclosure of arbitrary text or any acceptance of a non-loopback interface.
Refs: FWDBU18, scripts/linux/arm_vm/probe.py

## FWDBU19 · update · 2026-12-15 05:55
Resolves: FWDB20 = held
Observed: The new guest stopped before opening a window. The fixed projection reported one each of bond, dummy, teql and an unclassified entry, plus loopback. All interface tests passed. The built-in kernel options include bonding.max_bonds, dummy.numdummies and sch_teql.max_equalizers. The same image contains the sysfs class attribute bonding_masters.
Inferred: The earlier probe treated every directory entry as a network device. A non-interface file may account for the remaining entry. The known adapters must be absent regardless.
Next: Disable creation of each default adapter and compare sysfs with an independent interface enumeration. Preserve a strict refusal for anything besides actual loopback and a structurally checked empty kernel metadata file.
Refs: 108a2101, scripts/linux/arm_vm/probe.py, tests/test_portable_arm_vm.py

## FWDB21 · prediction · 2026-12-15 05:55
Revises: FWDB19
Hypothesis: A kernel with the default virtual adapters disabled can satisfy the loopback-only requirement. The remaining entry may be the empty bonding class attribute, which has no interface index.
Test: Set the three default device counts to zero on the disposable battery launcher only. Require both system interface indexes and the sysfs device tree to agree on loopback alone. Accept the known attribute only as an empty regular file without following a link. Exercise non-empty, renamed, symlinked, indexed, unreadable and extraneous entries. Probe the panel and multiline cases in new guests, checking full recordings on any passing route.
Predicts: No adapter is present beyond loopback. An indexed or non-empty extra entry refuses before input. Both attempts pass their independent host checks.
Against: Any interface escapes either check, any unexpected device is present at boot, or the original recording and execution checks fail.
Refs: FWDBU19, scripts/linux/arm_vm/Boot.swift, scripts/linux/arm_vm/probe.py

## FWDBU20 · update · 2026-12-15 05:56
Resolves: FWDB21 = failed
Observed: The 125 focused checks passed. The first process at e5b89f83 confirmed a loopback-only guest in both views, then the separate X11 app worker refused with wrong_guest before issuing any commands. Its own sysfs test and two more VM helpers use the old raw entry comparison.
Inferred: A second check in the app process still mistakes a class attribute for a network device. Other prerequisites are also checked at this boundary.
Next: Apply the same two-source test afresh in each guest process.
Refs: e5b89f83, scripts/linux/arm_vm/battery.py operate

## FWDB22 · prediction · 2026-12-15 05:56
Revises: FWDB21
Hypothesis: The second isolation check accounts for the startup refusal.
Test: Require the independent loopback and file checks in the battery, VM display and barrier processes. Inject a new network device on the second check in offline tests, and run the two separate live diagnostic cases on the pinned kernel without changing a drive, credential or recorder check.
Predicts: A rejected check reaches no app. The independent panel and multiline recordings seal with the existing host verifier, with exactly loopback at both checks.
Against: A stale network check is reused, an action reaches a rejected guest, wrong_guest persists or any required host evidence fails.
Refs: FWDBU20, scripts/linux/arm_vm/worker_display.py, scripts/linux/arm_vm/worker_barrier.py

## FWDBU21 · update · 2026-12-15 06:00
Resolves: FWDB22 = held
Observed: All 126 focused tests passed after preserving route validation before the interface check. The replacement guests at 326c299a passed both interface reads. The Harbor panel sealed 301 frames and two verified actions. The Folio note sealed 410 frames and three actions, with exact application evidence for its otherwise silent Save. Both shut down cleanly.
Inferred: These two diagnostic cases can proceed on this specific replacement guest with zero extra interfaces. Neither is a substitute for its corresponding first-batch failure.
Next: Use a separate revision for all twenty.
Refs: 326c299a, scripts/linux/arm_vm/battery.py, tests/test_portable_arm_vm.py

## FWDBU22 · update · 2026-12-15 06:00
Resolves: FWDB18 = held
Observed: All 93 battery checks passed including substitution, omitted cases, repeated boot and media, unexpected results and unrecognized data. The new offline reader rechecked the original application outcomes on twenty distinct boots. It reopened twelve sealed records and retained the seven video format failures and one shutdown fault. It returned incomplete with exit code 1.
Inferred: Every original app readback passed independently. The first full recording decision is still a failure.
Next: Use the identical batch reader on the replacement configuration and commit both bounded projections.
Refs: bb8c95eb, 12cf43b9, tests/test_desktop_battery_batch.py

## FWDB23 · prediction · 2026-12-15 06:00
Revises: FWDB16
Hypothesis: The independent replacement guest configuration supports a complete frozen set of application and recording evidence with the original checks.
Test: Execute run_battery_set.sh once at this commit using the LinuxKit 7.0.14 kernel, two vCPUs, normal recorder priority, unchanged userspace and ARM64 wheel, no competing test workload and the same original order. Reopen all original summaries, app state and sealed files. Report every failure. Do not pool with or overwrite the first batch.
Predicts: All twenty attempts on twenty separate boots qualify in this batch alone, with no kernel error and no reused movie or receipt.
Against: Any rejection, incomplete attempt, modified evidence, replayed action, missing app proof or guest isolation violation.
Refs: FWDBU16, FWDBU21, FWDBU22, docs/experiments/film-desktop-battery-v1.md

## FWDBU23 · update · 2026-12-15 06:10
Resolves: FWDB23 = held
Observed: Every one of the twenty consecutive guests at 6d73e1c2 qualified on first execution. The second independent opening of the entire set matched the script's projection. All 56 requested operations and 7438 decoded frames are represented. Two silent note saves and two map pans retained suspected_noop while matching the exact app-level oracle. Both card drops had independent input and release evidence.
Inferred: The complete browser battery is feasible on the documented replacement configuration. The combined kernel, CPU and scheduling changes cannot be attributed to any one parameter.
Next: Preserve every failed case alongside the separate passing batch.
Refs: 6d73e1c2, results/film-desktop-battery-v1-20261215, scripts/linux/arm_vm/run_battery_set.sh

## FWDBS1 · summary · 2026-12-15 06:10
Established: All ten application tasks have fresh evidence on both layouts. The primary decision held only in the replacement environment. Distinct boot, media and app evidence are rechecked at reopening. Refused or altered records cannot upgrade a run.
Uncertain: Long-term reliability, native file and application handling, synchronization to real cursor pixels and viewer perception. This experiment measured none of them.
Decision: Retain the opt-in isolated script with its unchanged acceptance limits. Use the separate DemoGeek handoff for clocked recordings and leave the ordinary CLI defaults alone.
Refs: FWDBU16, FWDBU21, FWDBU22, FWDBU23, results/film-desktop-battery-v1-20261215/report.md, docs/experiments/film-desktop-battery-v1.md
