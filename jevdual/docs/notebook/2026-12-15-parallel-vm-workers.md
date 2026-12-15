# Parallel recording in independent virtual machines

## FWVG1 · prediction · 2026-12-15 04:38
Hypothesis: A private, per-guest VirtioFS exchange supports the atomic publication and transfer semantics required by the worker protocol while the source disk remains read-only.
Test: Stage the guest package prerequisites. Start a fresh development VM with only an empty private exchange and a separate mode. Verify network absence, kernel identity, filesystem support, hard links, atomic rename, visibility, separate UID access and orderly exit. Reject existing nonempty, linked or permissive host exchanges and attempts without explicit worker opt-in.
Predicts: The unprivileged guest can exchange an allowlisted marker atomically on the share. No data is sent to or read from any parent directories.
Against: Missing kernel driver, refused user access, ambiguous ownership, unintended mount, weakened isolation or inconsistent guest and host evidence.
Refs: docs/experiments/parallel-vm-workers-v1.md, scripts/linux/arm_vm/Boot.swift, python/jevdual/workers/host.py

## FWVGU1 · update · 2026-12-15 04:42
Resolves: FWVG1 = held
Observed: At 1f321b21 one guest verified only its own new private writeable exchange and the read-only source mount, created a hard link, verified the link count, unlinked and renamed a file and directory. The host read the expected marker and observed a single link. Boot and shutdown were clean. The launcher rejected pre-existing, broad and symlinked exchange names as well as an invalid launch mode. The seven additional packages including Chromium were signature validated offline.
Inferred: A fresh macOS VirtioFS exchange supports the essential operations. Concurrent recorder publication is still untested.
Next: Validate each bounded Chromium and worker integration point with no access to host content.
Refs: 1f321b21, scripts/linux/arm_vm/worker.py, docs/experiments/parallel-vm-workers-v1.md

## FWVG2 · prediction · 2026-12-15 04:42
Hypothesis: A disposable private X server with one local Chromium fixture provides a stable window-only capture subject in the new Arch guest, and the real guest agent can execute an inherited glide without a second actor.
Test: Run an unrecorded integration guest first. Use an empty Xvfb with no TCP listener and one disposable Chromium app window. Verify exact document, safe target, mapped size, true browser events, fresh display pointer, exactly one trace, no button or app mutation, registry release and shutdown. Inspect recording dependencies and require window-specific X11 support. Use offline negative tests for the fixture and trace boundaries.
Predicts: The agent's single authorized step produces a complete XTest glide with independent matching browser and display positions. No other client, profile, recorder or job remains active.
Against: Window mismatch, full-screen recording fallback, credential or host access, wrong application, excess or missing dispatch, a detached stage, or no valid confirmation.
Refs: FWVG1, scripts/linux/portable_worker.py, scripts/linux/portable_browser.py, docs/experiments/parallel-vm-workers-v1.md

## FWVGU2 · update · 2026-12-15 04:44
Resolves: FWVG2 = inconclusive
Observed: At 735fe3bd the display process returned CalledProcessError at prerequisites, before a browser, agent or recording started. The builder's installed ffmpeg reports the window_id option. The helper called wmctrl -m immediately after spawning Openbox.
Inferred: Waiting on the window manager reply before X publishes the supporting WM can race startup. The original guest code did not retain the failed subcommand name.
Next: Check X's supporting WM property first and pin the failure site. Continue without any recording.
Refs: 735fe3bd, scripts/linux/portable_browser.py

## FWVG3 · prediction · 2026-12-15 04:44
Hypothesis: Waiting on the independent X root property before wmctrl -m resolves the race, and the rest of the single-app rehearsal can be measured separately.
Test: Re-run FWVG2 after the bounded startup barrier, checking the installed window-only demuxer, window list, app geometry, exact claim resources and independent readback. Retain only bounded stage names and codes.
Predicts: Openbox reaches ready. The guest either completes the single glide or identifies the precise next blocked prerequisite.
Against: Prerequisite failure without attribution, unintended write, relaxed custody or missing release evidence.
Refs: FWVG2, scripts/linux/arm_vm/worker_display.py

## FWVGU3 · update · 2026-12-15 04:45
Resolves: FWVG3 = held
Observed: At f9c34445 X11, Openbox and Chromium reached the single full-window target. The agent acquired and lent the correct custody. The actual glide command refused point_covered with zero posts because this package reports Chromium-browser as its WM_CLASS. The fixture had declared Chromium. Both claims released.
Inferred: The failure is in the fixture declaration. The exact app guard correctly prevented delivery.
Next: Pin this installed build's exact class and confirm it before scheduling any motion. Keep the production alias and identity guards unchanged.
Refs: f9c34445, scripts/linux/arm_vm/worker_display.py, python/jevdual/glide.py

## FWVG4 · prediction · 2026-12-15 04:45
Hypothesis: The exact class name from this installed package agrees with its X11 hit and the guest's own grant.
Test: In a new guest, require the independently observed window class in addition to the owning PID and full visible client. Run the same unrecorded single glide with that exact name. Check motion samples, page event sequence, no click or mutation, registry and agent completion. Exercise changed evidence offline.
Predicts: All three observations agree, exactly one complete glide, no keyboard or button event and no residual claim.
Against: Wrong target, additional action, empty trace, other app, no acknowledged completion or lost evidence.
Refs: FWVG3, docs/experiments/parallel-vm-workers-v1.md

## FWVGU4 · update · 2026-12-15 04:49
Resolves: FWVG4 = failed
Observed: At 3f6f3094 the exact X11 class and app grant agreed. The command then refused with effector_unavailable and no delivery. The source disk and image do not contain the native Linux CUA wheel. The planner in drag.plan_path imports it before it posts anything.
Inferred: This is a genuine required dependency of the motion planner on this route even though XTest posts the events.
Next: Rebuild the registered native wheel, check its digest against the original result, provision it privately in the read-only source image and repeat the rehearsal in a fresh VM.
Refs: 3f6f3094, python/jevdual/drag.py, scripts/linux/build_cua_arm64.sh

## FWVG5 · prediction · 2026-12-15 04:49
Hypothesis: The same pinned Linux ARM64 planner verified on Ubuntu works on the Arch guest and enables the ordinary granted glide with XTest.
Test: Use the existing isolated source wheel recipe, compare with the committed release digest and inspect the installed distribution before repeating the unrecorded trial in a new VM with the same class and screen checks. Verify the command, trace, page sequence and custody independently.
Predicts: Identical wheel SHA, one complete acknowledged movement at the requested point, no button event or application mutation, no live claims and a clean halt.
Against: A different digest, unavailable native library, refusal, extra action or any missing evidence.
Refs: FWVGU4, docs/experiments/cua-linux-arm64-build-v1.md, results/cua-linux-arm64-build-20261214/verification.json

## FWVG6 · prediction · 2026-12-15 04:52
Hypothesis: With a working single-guest movement, the normal host dispatcher can send and verify two independently recorded glide jobs while both guest recorders are live.
Test: Check the guest and host evidence projections against synthetic faults. Only after the rehearsal qualifies, launch two clean VMs with independent exchanges on the same registered revision. Wait for both recorder stages to report ready, then publish both releases. Check the one inherited command per guest, app pointer stream and end state, full recording interval, distinct guest boots, frozen digests, successful host collection, decoded H.264 motion and both guest shutdowns. Attempt duplicate dispatch and corrupt only a disposable copy in each arm.
Predicts: Both boot identities differ from each other and the host. The two recording intervals contain the shared barrier. Both guests complete once, release custody, and shut down. Both originals verify and decode with visible motion, and both duplicate and altered controls refuse.
Against: Any false acceptance, idle recorder, missing motion, shared desktop evidence, identity drift, duplicate input, host timeouts or incomplete cleanup.
Refs: FWVG5, docs/experiments/parallel-vm-workers-v1.md, python/jevdual/workers/host.py, python/jevdual/workers/guest.py

## FWVGU5 · update · 2026-12-15 04:53
Resolves: FWVG5 = held
Observed: The registered ARM64 build repeated the 5f4b6b5f86fa1c06c842e7e0b8ff27a305dd4f33524edfbc03ae682fe565a27c wheel SHA. At a90e1631 the unmodified glide moved from (720,480) to (545,240) with 80 XTest move posts, 41 independent browser moves, no button events or changed state. One claimed command exited successfully. Inspection found no remaining claims, no repeated job, one complete record, and clean shutdown.
Inferred: The same planner is usable on this Arch guest via the read-only application disk. Browser moves are coalesced so counts need not equal the number of XTest calls.
Next: Check the registered two-guest recording and controls.
Refs: a90e1631, FWVG6, results/cua-linux-arm64-build-20261214/verification.json, scripts/linux/arm_vm/worker_display.py

## FWVGU6 · update · 2026-12-15 04:58
Resolves: FWVG6 = failed
Observed: All 66 synthetic VM and notebook checks passed. In the first paired boot at a87cfb2f Folio failed the combined app and empty-event check at setup, Harbor timed out waiting for a job, and the host refused with identity_timeout. Neither job ran. Both guests shut down.
Inferred: The initial HTTP response can race kiosk resizing or visibility notifications. The combined reason cannot distinguish this from a wrong app, so the cause remains uncertain.
Next: Defer serving the first response until the owned X11 window has its final client geometry. Split wrong layout from unexpected startup events and keep the existing zero-event condition.
Refs: FWVG6, a87cfb2f, evals/film_battery/server.py, scripts/linux/arm_vm/worker_display.py

## FWVG7 · prediction · 2026-12-15 04:58
Hypothesis: A stable owned fullscreen client before serving the first fixture response permits simultaneous empty event streams on both layouts.
Test: With fresh boot disks and job identities, gate serving by the exact active client. Check zero prior app events and the existing dual recording and collection conditions. Keep mismatched layout and setup drift as separate refusals.
Predicts: Both clients are pinned and observed without startup events. The pair meets the existing overlap, capture, endpoint, readback, tamper, duplicate and clean-shutdown checks.
Against: A shifted initial state, any failure to collect both valid videos or a missed negative control.
Refs: FWVGU6, docs/experiments/parallel-vm-workers-v1.md

## FWVGU7 · update · 2026-12-15 05:00
Resolves: FWVG7 = held
Observed: All 69 offline controls passed. At 5bf0cba8 both guests reached the barrier inside the same recorder process on their own boot. The host collected two verified bundles, decoded 109 H.264 frames per window with no audio and measured the sequential patch crossings. Each altered copy and duplicate send was rejected. The guests recorded one completed glide each, X11 and page endpoints agreed, and both halted with no claims. Both FFmpeg recorders exited 255 on the requested SIGINT.
Inferred: Delaying fixture serving is sufficient on this revision. The dual-host test demonstrates overlapping controlled recording in independent guest boots. It does not prove the exact earlier startup event or general recorder finalization.
Next: Distinguish an expected signal-driven recorder exit from a truncated file or unexpectedly stopped recorder. Check the ordinary worker status independent of the stricter host decoding protocol.
Refs: 5bf0cba8, scripts/linux/arm_vm/worker_host.py, scripts/linux/arm_vm/worker_media.py

## FWVG8 · prediction · 2026-12-15 05:00
Hypothesis: The generic worker considers any previously nonempty file sufficient on its final step, even after recorder failure or when the recording is omitted during sealing. A wait cut short by the job deadline may also report completed.
Test: Use the registered CLI and disposable local scripts with a recorder that exits during the last wait, fails on stop, ignores stop, exceeds an artifact limit or finalizes with an expected status. Check a wait beyond its deadline. Compare sealed, reported and journaled verdicts, no replay and safe custody. Exercise invalid manifest and tamper controls. Repeat the registered isolated pair on the result, allowing the recorded 255 only for the qualified FFmpeg stop contract.
Predicts: The current worker falsely reports success on at least one fault. With the correction, all faults fail explicitly with evidence preserved. Normal and declared stop exits work with no new default acceptance. Both guests still pass all the original checks.
Against: Any dropped evidence, unexpected exit accepted, replay after failure, missing recorder considered complete, or change to the authorized use of a successfully finalized guest.
Refs: FWVGU7, python/jevdual/workers/guest.py, python/jevdual/workers/evidence.py, tests/test_workers.py

## FWVGU8 · update · 2026-12-15 05:02
Resolves: FWVG8 = held
Observed: The original CLI reported completed for all five injected failures. At c39a05b4 the same six cases including normal completion, the worker and custody suites, and 12 exit contract controls passed. Both actual FFmpeg processes returned the declared 255 after SIGINT. The second verified pair passed the same independent checks, with 97 frames per recording.
Inferred: Sealing and shutdown checks close concrete false-completion cases. Output that passes these checks still needs decoding before anyone claims playback.
Next: Make the qualified operator sequence reproducible without relying on a task-local shell transcript.
Refs: c39a05b4, tests/test_session_scenarios.py, tests/test_workers.py, scripts/linux/arm_vm/worker_host.py

## FWVG9 · prediction · 2026-12-15 05:02
Hypothesis: An operator can stage and launch the same pair from the registered revision with a small local script that refuses a reused workspace, unsafe builder or unpinned wheel and waits for both exits.
Test: Check syntax and pre-execution refusals for missing explicit launch, insecure directory, bad wheel, and occupied run paths. Run the script on a clean private clone of the staged inputs. Confirm the same isolation and paired host checks, boot uniqueness and final recorder seals.
Predicts: The negative inputs never start guests, and the clean script records two verified concurrent glides from the exact committed revision.
Against: Any refusal control creates a job or launches a guest, the script loses a child, the wheel differs or either recording is missing or unverified.
Refs: FWVGU8, scripts/linux/arm_vm/stage.sh, scripts/linux/arm_vm/worker_host.py

## FWVGU9 · update · 2026-12-15 05:05
Resolves: FWVG9 = failed
Observed: At d5ee59d9 all five script refusals returned 2 before creating a guest. The clean script built two pinned source disks and waited for both shutdowns. Harbor reported startup_geometry despite the X11 client check. Folio waited then timed out, the host reported identity_timeout, and there was no send.
Inferred: Openbox had established its final size but a browser resize or visibility event could still follow the first app sample. The earlier successful revision is insufficient to claim reliable cold startup.
Next: Observe the stable client from an inert staging page before loading the unmodified fixture. Preserve the zero-event condition and separate failure categories.
Refs: d5ee59d9, FWVGU7, scripts/linux/arm_vm/worker_display.py

## FWVG10 · prediction · 2026-12-15 05:05
Hypothesis: Waiting for the browser's own first visible, focused fullscreen frames on a static localhost entry page prevents the initial kiosk transition from leaking into the recorded fixture.
Test: Check that the gate leaves fixture state, assets and setup digest untouched and the release is local. Run two further clean, scheduled paired boots of the scripted operator path with fresh root disks and exchanges. Check unmodified zero-event setup, movement, custody, decoded video, duplicate and tamper controls in each.
Predicts: Both pairs pass all original checks on the first scheduled attempts. The entry page never writes to the observer and no setup events are excused.
Against: Any changed initial condition, incorrect origin, missed startup mutation, failed overlap, lost recorder or unverified evidence.
Refs: FWVGU9, evals/film_battery/server.py, docs/experiments/parallel-vm-workers-v1.md

## FWVGU10 · update · 2026-12-15 05:07
Resolves: FWVG10 = held
Observed: All 71 offline checks passed, including a simulated browser that lost focus, resized, then became hidden. Both clean scheduled pairs at af4bd36d and 8dbd9493 met every registered check with the unmodified fixture and zero setup events. Each recording decoded to 109 silent frames. All 17 kernel boot identities across preparation and paired attempts differed. The frozen worker root digest was unchanged.
Inferred: A stable page before the first app observation removes the specific first-paint ambiguity in these two trials, without accepting any new setup event or adjusting playback thresholds.
Next: Retain both refusals and all verified results. Discard intermediate guest disks after the operator checks.
Refs: af4bd36d, 8dbd9493, results/parallel-vm-workers-v1-20261215/summary.json

## FWVGS1 · summary · 2026-12-15 05:07
Established: The worker exchange, real simultaneous claims, independent recorders, one-time dispatch, host collection and ordered movement all worked on two unprivileged Linux guest kernels. The CLI controls exposed and fixed five false completions on deadline or recording faults.
Uncertain: Other applications, Windows, macOS guests, general recorder contracts and capture timing have no matching result. The host provisions isolation. Two moving patches do not independently validate the precise cursor path.
Decision: Keep the gated two-guest script and distinguish completed recording work from a video quality claim. Preserve negative arms and the original labeled evidence.
Refs: FWVGU8, FWVGU9, FWVGU10, results/parallel-vm-workers-v1-20261215/report.md, scripts/linux/arm_vm/README.md
