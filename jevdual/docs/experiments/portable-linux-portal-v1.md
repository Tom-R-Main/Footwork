# Isolated Linux GNOME/Mutter and KDE/KWin Wayland portal discovery and pre-grant cancellation

Registered 2026-12-15. The question is how much of Footwork's Wayland
`org.freedesktop.portal.RemoteDesktop` discovery, version/capability reporting,
and pre-grant request cancellation contract holds against real software-rendered
GNOME/Mutter and KDE/KWin portal stacks inside strictly isolated offline Linux
containers, before any human consent grant. No model, recording, input posting,
consent automation, or heldout task is involved.

## Hypothesis and alternatives

Real software-rendered headless GNOME/Mutter and virtual KDE/KWin Wayland
compositors inside separate unprivileged, network-detached Ubuntu 24.04 ARM64
containers should allow real `xdg-desktop-portal` and its desktop backends
(`xdg-desktop-portal-gnome` and `xdg-desktop-portal-kde`) to advertise
`org.freedesktop.portal.RemoteDesktop`, report real interface versions and
device/source capabilities, satisfy Footwork's production
`portal_remote_desktop_available()` and `linux_dev_qualify` probe, and let
production `JeepneyRemoteDesktopClient` execute `CreateSession`,
`SelectDevices`, and self-cancellation of our own pending `Start` request via
`org.freedesktop.portal.Request.Close` followed by `Session.Close` with zero
input posted and zero restore tokens issued or leaked.

Alternatively, one or both compositors or portal backends may require missing
runtime prerequisites inside an unprivileged container without `/dev/dri`,
systemd user services, PipeWire, or full desktop shell components (for example
`gnome-shell` or Plasma session services), leaving that stack or stage blocked
and unassessed. Independently, real `xdg-desktop-portal` D-Bus timing, option
validation (`persist_mode`, `ScreenCast.SelectSources`), or `jeepney`
signal-delivery semantics may expose genuine production integration defects in
`linux_portal_pointer.py` or `linux_dev_qualify.py`.

## Design

Use two strictly separate disposable Docker guests named `fw-portal-gnome-...`
and `fw-portal-kde-...` created from the cached Ubuntu 24.04 ARM64 image
(`sha256:562111b88caa79c71391c0c4d3c2114a7d5c35915c20561fd893cb1e07929e6b`),
with at most one guest active at any time. Enforce `--pull=never`, `--init`,
`--security-opt no-new-privileges`, `--cpus=2`, `--memory=2g`,
`--memory-swap=2g`, and `--pids-limit=256`, with zero mounts, zero host
sockets, zero port publishes, zero `/dev` device pass-throughs, and no
privileged mode or extra capabilities.

Install only signed distribution packages (`apt-get`) and the pinned pure-Python
runtime dependencies (`jeepney`, `psutil`, `wcwidth`, `orjson`) inside each
disposable guest, then disconnect all container networking
(`docker network disconnect bridge`) and verify `Mounts=0`, `Networks=0`,
`Privileged=false`, and an offline `/proc/net/route` table before starting any
compositor or portal process. Run all desktop and portal checks as non-root user
`ubuntu` inside a fresh private `mktemp -d` home, private mode-0700
`XDG_RUNTIME_DIR`, clean `env -i` environment, and fresh `dbus-run-session`.

Archive the named source revision of `python/jevdual` and
`scripts/linux/portable_portal.{sh,py}` into `/opt/footwork` and run bounded
stages per desktop arm:

1. **Compositor readiness & Wayland registry**: launch software-rendered
   compositor (`mutter` headless virtual monitor for GNOME; `kwin_wayland`
   virtual output for KDE), wait for a fresh Wayland socket, and query
   production `linux_wayland_pointer.wayland_socket_path` and
   `WaylandWireClient` globals (`wl_compositor`, `wl_output`, absence of
   `zwlr_virtual_pointer_manager_v1`).
2. **Real portal discovery & capability reporting**: launch `xdg-desktop-portal`
   with the corresponding backend (`xdg-desktop-portal-gnome` or
   `xdg-desktop-portal-kde`) configured via a private `XDG_CONFIG_HOME`
   `portals.conf`, then verify both independent D-Bus introspection /
   `org.freedesktop.DBus.Properties.GetAll` (`RemoteDesktop.version`,
   `AvailableDeviceTypes`, advertised methods including `ConnectToEIS`,
   `ScreenCast.version`, `AvailableSourceTypes`, `AvailableCursorModes`,
   allowlisted well-known bus names, and `libei.so.1` symbol availability) and
   production `linux_portal_pointer.portal_remote_desktop_available()` +
   `linux_dev_qualify.run_linux_dev_qualification(surfaces=("portal",),
   execute_live=False)`.
3. **Pre-grant request lifecycle & self-cancellation**:
   - Negative control: pre-set `cancel_event` prevents dispatching
     `CreateSession` through `JeepneyRemoteDesktopClient`.
   - Real session setup: call production `JeepneyRemoteDesktopClient`
     `create_session()`, then `select_devices()` (recording production default
     `select_screencast_sources=True` and, when informative, separately
     probing `select_screencast_sources=False` to isolate `ScreenCast`
     dependencies).
   - Pre-grant cancellation: invoke `start()` with a bounded background timer
     setting `cancel_event` before any human grant, requiring
     `PortalRequestCancelled` (`code="portal_cancelled"`) triggered by our own
     `org.freedesktop.portal.Request.Close` before the request timeout, zero
     restore tokens returned or stored, and clean `close_session()`.
   - Record exact exception type, typed code, and allowlisted D-Bus error name
     whenever a stage fails or blocks; never retry silently or substitute a
     simulated double.

Remove each disposable guest when its arm completes, and run
`scripts/redact_results.py` on every saved result directory before commit.

## Primary metric and decision rule

Report real Wayland portal stacks passing all three pre-grant milestones
(compositor + portal discovery/capability reporting, session/device
negotiation, and pre-grant self-cancellation) out of two (`gnome`, `kde`),
alongside per-stage verdicts for each stack.

- A stack counts as `passed_pregrant` only when its real compositor starts,
  real `xdg-desktop-portal` exports `org.freedesktop.portal.RemoteDesktop`
  with pointer support agreeing with production `linux_dev_qualify`,
  `CreateSession` and `SelectDevices` succeed, and our own pending `Start`
  request cancels cleanly via `Request.Close` before timeout followed by
  `Session.Close`.
- Missing compositor, shell, DRM, seat, or PipeWire prerequisites leave the
  affected stage or stack `unassessed` or `blocked_prerequisite` with exact
  allowlisted diagnostics; missing prerequisites never count as a pass.
- Any discrepancy between independent D-Bus portal behavior and Footwork's
  production `linux_portal_pointer.py` / `linux_dev_qualify.py` is recorded as
  a production integration finding with exact reproduction evidence and
  reported to the production owner without editing existing production files.

## Guardrails

- Zero consent automation, fake approval, UI clicking, or portal bypasses.
- Zero pointer motion, button press/release, keyboard keycode posts, or screen
  recording.
- Zero restore tokens, secrets, raw D-Bus unique sender names, raw portal
  object paths containing sender IDs, host paths, or environment dumps in
  exported receipts.
- Zero host mounts, sockets, devices, ports, privileged flags, or persistent
  changes to existing containers or host environment.
- No claim about post-grant input delivery, EIS motion accuracy, multi-monitor
  mapping, or physical GPU sessions follows from this pre-grant qualification.

## Result

At `5a49062d`, **one of two real Wayland portal stacks passed all pre-grant
milestones (`1/2`)** inside strictly separate, unprivileged, offline,
GPU-free Ubuntu 24.04.5 ARM64 containers (one guest active at a time, zero
mounts/networks/ports/devices, zero consent automation, zero input posted,
zero recording, zero restore tokens). See
[report.md](../../results/portable-linux-portal-v1-20261215/report.md) and the
[engineering notebook](../notebook/2026-12-15-portable-linux-portal.md).

- **GNOME / Mutter (`passed_pregrant`, `62f48765` and `5a49062d`):**
  [gnome-5a49062d.json](../../results/portable-linux-portal-v1-20261215/gnome-5a49062d.json)
  (and [gnome-62f48765.json](../../results/portable-linux-portal-v1-20261215/gnome-62f48765.json)).
  Headless `mutter 46.2-1ubuntu0.24.04.18` (`--headless --no-x11 --sm-disable
  --virtual-monitor 1440x960`) started with a surfaceless software renderer,
  virtual monitor `Meta-0`, `wl_compositor` v6, `wl_output`, `wl_seat`, and no
  `zwlr_virtual_pointer_manager_v1`. Real `xdg-desktop-portal 1.18.4` and
  `xdg-desktop-portal-gnome 46.2` bound to `org.gnome.Mutter.RemoteDesktop` and
  `org.gnome.Mutter.ScreenCast`, exposing `RemoteDesktop` **v2** on both
  frontend and backend (`org.freedesktop.impl.portal.desktop.gnome`,
  `AvailableDeviceTypes=7`, `ConnectToEIS` present) plus `ScreenCast` v5
  (`AvailableSourceTypes=7`, `AvailableCursorModes=7`) and `libei1 1.2.1` with
  all required and region symbols. Production `portal_remote_desktop_available()`
  and `linux_dev_qualify` reported `ready`. Unmodified
  `JeepneyRemoteDesktopClient` refused pre-cancelled `CreateSession`, completed
  `CreateSession` (`2.9 ms`) and `SelectDevices` + `ScreenCast.SelectSources`
  (`2.32 ms`), cancelled its own pending `Start` request via `Request.Close` in
  `445.42 ms` (`PortalRequestCancelled`, `code="portal_cancelled"`, independent
  D-Bus `request_close_replied_ok=true`, `response_code=null`), and closed the
  session cleanly. An earlier run at `823e211c`
  ([gnome-823e211c.json](../../results/portable-linux-portal-v1-20261215/gnome-823e211c.json))
  aborted on XWayland initialization before `--no-x11` was added.
- **KDE / KWin (`blocked_prerequisite` on pre-grant `Start` cancellation;
  discovery and session/device setup verified at `f2a3007f` and `5a49062d`):**
  [kde-f2a3007f.json](../../results/portable-linux-portal-v1-20261215/kde-f2a3007f.json)
  and [kde-pw-5a49062d.json](../../results/portable-linux-portal-v1-20261215/kde-pw-5a49062d.json).
  A byte-identical, capability-free copy of `kwin_wayland 4:5.27.11-0ubuntu3`
  (preserving basename `kwin_wayland` without `cap_sys_resource=ep`) started a
  real virtual output (`wl_compositor` v5, `wl_output`, `wl_seat`, no
  `zwlr_virtual_pointer_manager_v1`). Real `xdg-desktop-portal 1.18.4` and
  `xdg-desktop-portal-kde 5.27.11` bound to `org.kde.KWin`, satisfied
  `portal_remote_desktop_available()` and `linux_dev_qualify` (`ready`), and
  completed `CreateSession`, `SelectDevices`, and `ScreenCast.SelectSources`
  plus pre-cancelled `CreateSession` refusal. Backend introspection proved a
  real version split: frontend `org.freedesktop.portal.Desktop` advertised
  `RemoteDesktop` v2 with `ConnectToEIS`, while backend
  `org.freedesktop.impl.portal.desktop.kde` implemented **v1** without
  `ConnectToEIS`. Without `pipewire` (`f2a3007f`), `Start` immediately failed
  with `response=2` (`Failed to create PipeWire context`), which production
  `JeepneyRemoteDesktopClient` misclassified as `PortalGrantRevoked`. With a
  private `pipewire 1.0.5` daemon (`5a49062d`), `Start` returned `response=0`
  (`devices`, `streams`, no restore token) in `3.46 ms` without holding open an
  interactive consent dialog in the minimal container; zero input was posted,
  the session was closed immediately, and the stack remained
  `blocked_prerequisite` rather than `passed_pregrant`. An earlier run at
  `6801709d` ([kde-6801709d.json](../../results/portable-linux-portal-v1-20261215/kde-6801709d.json))
  failed Qt's static QPA check before basename preservation and client-scoped
  `QT_QPA_PLATFORM`.

For reproducible commands and production integration gaps, see
[portable-linux-portal.md](../portable-linux-portal.md).
