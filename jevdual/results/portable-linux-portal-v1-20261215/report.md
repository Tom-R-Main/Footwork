# Portable Linux Wayland Portal Pre-Grant Qualification Report (2026-12-15)

Experiment: [portable-linux-portal-v1.md](../../docs/experiments/portable-linux-portal-v1.md)  
Notebook: [2026-12-15-portable-linux-portal.md](../../docs/notebook/2026-12-15-portable-linux-portal.md)  
Reproduction guide: [portable-linux-portal.md](../../docs/portable-linux-portal.md)

## Headline result

- **1 of 2 real Wayland portal stacks passed all pre-grant milestones** at commit `5a49062d` (Ubuntu 24.04.5 ARM64, offline, non-root, no mounts/devices/GPUs, <=2 CPUs / 2 GiB RAM, one guest active at once, zero consent automation, zero input posted, zero recording, zero restore tokens):
  - **GNOME / Mutter (`mutter 46.2`, `xdg-desktop-portal-gnome 46.2`):** `passed_pregrant` ([gnome-5a49062d.json](gnome-5a49062d.json), [gnome-5a49062d-container.json](gnome-5a49062d-container.json); also reproduced at `62f48765` in [gnome-62f48765.json](gnome-62f48765.json), [gnome-container.json](gnome-container.json)).
  - **KDE / KWin (`kwin-wayland 4:5.27.11`, `xdg-desktop-portal-kde 5.27.11`):** `blocked_prerequisite` for pre-grant `Start` self-cancellation, with real compositor startup, portal discovery, frontend/backend capability inspection, `linux_dev_qualify` agreement, pre-cancelled `CreateSession`, `CreateSession`, `SelectDevices`, and `ScreenCast.SelectSources` all verified ([kde-f2a3007f.json](kde-f2a3007f.json), [kde-container.json](kde-container.json); with private `pipewire 1.0.5` in [kde-pw-5a49062d.json](kde-pw-5a49062d.json), [kde-pw-container.json](kde-pw-container.json)).

## Historical / intermediate runs retained

- [gnome-823e211c.json](gnome-823e211c.json): Mutter created a surfaceless renderer and virtual monitor `Meta-0`, then exited with `SIGTRAP` (`-5`) attempting XWayland without `--no-x11`.
- [kde-6801709d.json](kde-6801709d.json): Capability-free copy `kwin_wayland-nocap` with inherited `QT_QPA_PLATFORM=wayland` failed Qt static `wayland-org.kde.kwin.qpa` plugin loading (`-6`).

## Key empirical findings & production integration gaps

1. **`response=2` misclassified as `PortalGrantRevoked` (`linux_portal_pointer.py:901-904,1424-1426`):** On real KDE 5.27 without PipeWire (`kde-f2a3007f.json`), `Start` returned `response=2` (`OTHER`), which production `JeepneyRemoteDesktopClient` raised as `PortalGrantRevoked` (`portal_grant_revoked`) — a path that invalidates stored restore tokens in `PortalRemoteDesktopPoster`.
2. **Frontend vs backend v2/EIS overstatement (`linux_portal_pointer.py:783-799`, `linux_dev_qualify.py:125-128,239-268`):** `xdg-desktop-portal 1.18.4` advertises `RemoteDesktop` v2 and `ConnectToEIS` on `org.freedesktop.portal.Desktop` even when `org.freedesktop.impl.portal.desktop.kde` (5.27.11) only implements v1 without `ConnectToEIS` (`kde-pw-5a49062d.json`), whereas `org.freedesktop.impl.portal.desktop.gnome` (46.2) genuinely implements v2 with `ConnectToEIS` (`gnome-5a49062d.json`).
3. **Remaining KDE 5.27 prerequisite:** A minimal offline container with `kwin-wayland`, `xdg-desktop-portal-kde`, and `pipewire` does not hold `Start` open on an interactive Plasma consent dialog (without PipeWire it returns `response=2`; with PipeWire it returns `response=0` in `3.46 ms` without waiting for a human click). Verifying interactive pre-grant `Start` cancellation on KDE requires a full Plasma consent-dialog environment (or Plasma 6 / KWin 6).
