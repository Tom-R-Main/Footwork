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
