# Isolated Linux virtual display and document qualification

## FWVM1 · prediction · 2026-12-15 04:07
Hypothesis: A host-local, isolated Linux ARM64 guest can expose a real DRM display and system seat which the earlier unprivileged Docker sessions lacked.
Test: Inspect the signed guest package and kernel options in a disposable build container. Boot the selected kernel with the local system virtualization framework, no active network or host shares, and a bounded serial diagnostic. Check ordinary-user Hyprland output and native client readiness separately from the document action.
Predicts: The guest has a different boot identity and one DRM scanout. A valid native Wayland monitor may still be unavailable if the virtual device has no supported renderer.
Against: No usable guest kernel, isolation failure, no DRM output, or desktop startup requiring any host authority.
Refs: docs/experiments/portable-linux-vm-v1.md, docs/portable-linux-qualification.md, scripts/linux/portable_hyprland.py
