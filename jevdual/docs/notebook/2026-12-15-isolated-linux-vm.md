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
