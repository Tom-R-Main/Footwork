# Re-check of hardened Linux RemoteDesktop portal client against isolated GNOME/Mutter and KDE/KWin hosts

Registered 2026-12-15. Following the initial qualification campaign
([portable-linux-portal-v1.md](portable-linux-portal-v1.md), commit `5a49062d`)
and the offline production portal fixes integrated at commit `8707ab4a` (after
`41af2952` / `3403159d`), this experiment re-checks the current production
portal client (`python/jevdual/linux_portal_pointer.py` and
`python/jevdual/linux_dev_qualify.py`) against real isolated software-rendered
GNOME/Mutter and KDE/KWin Wayland hosts with real `jeepney 0.9.0` and real
`xdg-desktop-portal` daemons.

No consent automation, pointer/keyboard input posting, screen recording,
restore-token acquisition, external judge, or heldout task is involved.

## Hypothesis and alternatives

Against real isolated Ubuntu 24.04 ARM64 GNOME/Mutter (`46.2`) and KDE/KWin
(`5.27.11`) hosts running real `jeepney 0.9.0` and `xdg-desktop-portal 1.18.4`:

1. **GNOME / Mutter arm (native pending cancellation):** Production
   `probe_portal_remote_desktop(env=...)` and `linux_dev_qualify` will verify
   pointer capability (`AvailableDeviceTypes & 2`), report
   `backend_eis_supported=True` (`backend_eis_status="supported"`) from
   `org.freedesktop.impl.portal.desktop.gnome` v2 (ignoring co-resident
   `desktop.gtk`), match default vs explicit `DBUS_SESSION_BUS_ADDRESS` `env`
   routing while refusing empty `env={}`, and production
   `JeepneyRemoteDesktopClient` will complete `CreateSession`, non-blocking
   `is_session_closed()` checks, `SelectDevices` + `ScreenCast.SelectSources`,
   pending `Start` self-cancellation via `Request.Close`
   (`PortalRequestCancelled`, `code="portal_cancelled"`) before timeout, and
   `Session.Close` with zero grants, input, or tokens.
2. **KDE / KWin no-PipeWire arm (backend error and v1 EIS honesty):** Production
   `probe_portal_remote_desktop(env=...)` and `linux_dev_qualify` will verify
   pointer capability and report `backend_eis_supported=False`
   (`backend_eis_status="unsupported_backend"`) from
   `org.freedesktop.impl.portal.desktop.kde` v1 despite frontend v2/`ConnectToEIS`
   XML, honor explicit `env` and reject empty `env={}`, and production
   `JeepneyRemoteDesktopClient` will complete `CreateSession`, non-blocking
   `is_session_closed()` checks, `SelectDevices` + `ScreenCast.SelectSources`,
   and on `Start` classify KDE's real missing-PipeWire `response=2` as
   non-revoking `PortalBackendError` (`code="portal_backend_error"`,
   `response_code=2`, not `PortalGrantRevoked`), followed by immediate
   `Session.Close` with zero input, retries, or tokens.

Alternatively, real `jeepney 0.9.0` wire behavior (explicit `bus=dbus_addr`
parsing, `HeaderFields` integer field lookups, `_send_and_await_reply`
signal/reply ordering, `AddMatch`/`RemoveMatch` replies, `receive(timeout=0.0)`
inside `is_session_closed()`, or bounded `Request.Close` cleanup) or real
portal daemon responses may expose a production defect not caught by the
offline fake-Jeepney tests.

## Design

Use strictly separate disposable ordinary-user Docker guests named
`fw-portal-check-*` created from the cached Ubuntu 24.04 ARM64 image
(`sha256:562111b88caa79c71391c0c4d3c2114a7d5c35915c20561fd893cb1e07929e6b`),
with at most one guest active at any time and zero interaction with any other
container on the host.

Enforce on every guest:
- `--pull=never --detach --init --security-opt no-new-privileges --cpus=2 --memory=2g --memory-swap=2g --pids-limit=256`
- Zero host mounts, zero host sockets, zero published ports, zero `/dev`
  devices, no credentials, `Privileged=false`.
- Preparation phase only (network attached): install signed public Ubuntu
  packages (`apt-get`) and pinned pure-Python wheels (`jeepney==0.9.0`,
  `psutil==7.2.2`, `wcwidth==0.8.4`, `orjson==3.13.0`); no repository source or
  user data enters the container while networking is attached.
- Detach networking (`docker network disconnect bridge`) and verify
  `Mounts=0`, `Networks=0`, `Privileged=false`, and single-line
  `/proc/net/route` before archiving the committed source revision into
  `/opt/footwork`.
- Run all compositor, portal, and client checks as ordinary non-root user
  `ubuntu` inside a private `mktemp -d`, mode-0700 `XDG_RUNTIME_DIR`, clean
  `env -i`, and fresh `dbus-run-session`.

Arms:
1. **`gnome` (`fw-portal-check-gnome-*`):** Headless `mutter` +
   `xdg-desktop-portal` + `xdg-desktop-portal-gnome`. Runs discovery,
   production `probe_portal_remote_desktop(env=...)` (default, explicit, empty
   negative control), `linux_dev_qualify` read-only probe (plus empty `env={}`
   negative control), `JeepneyRemoteDesktopClient` explicit/empty `env` checks,
   pre-cancelled `CreateSession`, `CreateSession`, `is_session_closed()`,
   `SelectDevices` + `ScreenCast.SelectSources`, pending `Start` cancellation
   via `Request.Close`, and immediate `Session.Close`, alongside independent
   D-Bus verification.
2. **`kde` no-PipeWire (`fw-portal-check-kde-*`):** Capability-free virtual
   `kwin_wayland` + `xdg-desktop-portal` + `xdg-desktop-portal-kde` (without
   PipeWire). Runs the same discovery, capability/backend-EIS/explicit-`env`
   probes, `CreateSession`, `is_session_closed()`, `SelectDevices` +
   `ScreenCast.SelectSources`, and `Start` expecting real `response=2` ->
   `PortalBackendError(code="portal_backend_error", response_code=2)` followed
   by immediate `Session.Close`. In any PipeWire KDE run, the harness stops
   before `Start` (preventing KDE 5.27's previously observed immediate
   `response=0` reply).

Additionally, inspect `linux_portal_pointer.py` for backend `response=1`
cancellation versus inferred revocation when a stored restore token was
presented, flagging protocol/code ambiguities while preserving Footwork's
original user grant rules.

Remove each guest immediately after its arm completes. Run
`scripts/redact_results.py` and `assert_receipt_sanitized` on all saved results
before commit.

## Primary metric and decision rule

Report per-arm verification outcomes (`2` arms: `gnome` pre-grant cancellation,
`kde` no-PipeWire backend-error & v1 backend-EIS verification) plus real
`jeepney 0.9.0` path checks:

- **GNOME arm passes** iff compositor/portal start cleanly,
  `probe_portal_remote_desktop` and `linux_dev_qualify` report
  `available=True`, `pointer_supported=True`, `backend_eis_supported=True`
  (`supported`), explicit `env` matches default and empty `env={}` returns
  unavailable, and `JeepneyRemoteDesktopClient` passes pre-cancel,
  `CreateSession`, `is_session_closed` open/closed checks, `SelectDevices` +
  `SelectSources`, pending `Start` self-cancellation (`code="portal_cancelled"`),
  and `Session.Close` with zero grants, input, or tokens.
- **KDE no-PipeWire arm passes its backend-error & backend-EIS verification**
  iff compositor/portal start cleanly, `probe_portal_remote_desktop` and
  `linux_dev_qualify` report `available=True`, `pointer_supported=True`,
  `frontend_version=2`, `frontend_connect_to_eis_advertised=True`,
  `backend_eis_supported=False` (`unsupported_backend`), explicit `env` matches
  default and empty `env={}` returns unavailable, and
  `JeepneyRemoteDesktopClient` completes `CreateSession`, `is_session_closed`,
  `SelectDevices` + `SelectSources`, and raises `PortalBackendError`
  (`code="portal_backend_error"`, `response_code=2`, not `PortalGrantRevoked`)
  on `Start` (matching independent D-Bus `response=2`) with immediate
  `Session.Close` and zero input/tokens. (Overall pre-grant cancellation
  verdict on KDE 5.27 remains `blocked_prerequisite` because no interactive
  consent dialog is held open without PipeWire/Plasma.)
- **If any real-container failure reveals a production portal defect:** preserve
  the failing redacted receipt, reproduce the defect first as a failing
  simulated Mac scenario in `tests/test_session_scenarios.py`, narrowly fix
  Linux portal code/tests, and re-run the affected isolated container arm on
  the new named commit.

## Guardrails

- Zero consent automation, fake approval, UI clicking, or portal bypasses.
- Zero pointer motion, button press/release, keyboard keycode posts, or screen
  recording.
- Zero restore tokens requested, persisted, or exported; immediate
  `Session.Close` on any reply; zero use of any granted session.
- Never invoke `Start` in any KDE + PipeWire case.
- Zero host mounts, sockets, credentials, devices, ports, privileged flags, or
  interaction with other containers.
- Zero raw D-Bus unique sender names, session/request paths, socket addresses,
  or host paths in committed receipts.
- Maintain original user grant rules; do not weaken fail-closed revocation or
  edit tests/docs outside Linux portal.

## Result

At harness commit `8cda3d57` (exercising unmodified production portal code from
`8707ab4a` / `41af2952` / `3403159d` with real `jeepney 0.9.0` and real
`xdg-desktop-portal 1.18.4`), **both re-check arms verified cleanly** inside
strictly separate, unprivileged, offline, GPU-free Ubuntu 24.04.5 ARM64
containers (`fw-portal-check-gnome-20261215` and `fw-portal-check-kde-20261215`,
one active at a time, `mount_count=0`, `network_count=0`, `privileged=false`,
zero consent automation, zero input posted, zero recording, zero restore
tokens). See [report.md](../../results/portable-linux-portal-v2-20261215/report.md)
and [2026-12-15-linux-portal-recheck.md](../notebook/2026-12-15-linux-portal-recheck.md).

- **GNOME / Mutter (`46.2`, `verdict="passed_pregrant"`):**
  [gnome-8cda3d57.json](../../results/portable-linux-portal-v2-20261215/gnome-8cda3d57.json)
  and [gnome-8cda3d57-container.json](../../results/portable-linux-portal-v2-20261215/gnome-8cda3d57-container.json).
  Production `probe_portal_remote_desktop()` and `linux_dev_qualify` reported
  `available=true`, `pointer_supported=true`, `frontend_version=2`,
  `backend_eis_supported=true` (`supported`) from
  `org.freedesktop.impl.portal.desktop.gnome` v2 while ignoring co-resident
  `desktop.gtk`. Explicit `env={"DBUS_SESSION_BUS_ADDRESS": ...}` matched
  default `"SESSION"` (`explicit_env_matches_default=true`,
  `explicit_env_connect_ok=true`), while empty `env={}` ignored the ambient bus
  (`empty_env_available=false`, `empty_env_host_portal_available=false`,
  `empty_env_refused_code="portal_dbus_unconfigured"`). Production
  `JeepneyRemoteDesktopClient` passed pre-cancelled `CreateSession`,
  `CreateSession` (`2.71 ms`), `is_session_closed_while_open=false`,
  `SelectDevices` + `ScreenCast.SelectSources` (`2.0 ms`), pending `Start`
  self-cancellation via `Request.Close` (`847.05 ms`, `PortalRequestCancelled`,
  `code="portal_cancelled"`), and `Session.Close`
  (`is_session_closed_after_close=true`), agreeing with independent D-Bus
  (`request_close_replied_ok=true`, `response_code=null`).
- **KDE / KWin no-PipeWire (`5.27.11`, backend-error & v1 EIS fixes verified;
  pre-grant cancellation verdict remains `blocked_prerequisite`):**
  [kde-8cda3d57.json](../../results/portable-linux-portal-v2-20261215/kde-8cda3d57.json)
  and [kde-8cda3d57-container.json](../../results/portable-linux-portal-v2-20261215/kde-8cda3d57-container.json).
  Production `probe_portal_remote_desktop()` and `linux_dev_qualify` reported
  `available=true`, `pointer_supported=true`, `frontend_version=2`,
  `frontend_connect_to_eis_advertised=true`, and
  **`backend_eis_supported=false` (`unsupported_backend`)** from
  `org.freedesktop.impl.portal.desktop.kde` v1, with
  `explicit_env_matches_default=true`, `explicit_env_connect_ok=true`, and empty
  `env={}` rejected cleanly. Production `JeepneyRemoteDesktopClient` passed
  pre-cancelled `CreateSession`, `CreateSession` (`12.03 ms`),
  `is_session_closed_while_open=false`, `SelectDevices` +
  `ScreenCast.SelectSources` (`4.76 ms`), and on `Start` classified KDE's real
  missing-PipeWire `response=2` as non-revoking **`PortalBackendError`**
  (`code="portal_backend_error"`, `response_code=2`, `is_grant_revoked=false`,
  `5.48 ms`), matching independent D-Bus (`response_code=2`, `2.68 ms`),
  followed by immediate `Session.Close` (`is_session_closed_after_close=true`).
- **`response=1` cancellation vs inferred revocation audit:** Documented five
  protocol/client ambiguities (wire conflation of user cancel vs token
  revocation, combined `RemoteDesktop` + `ScreenCast.SelectSources` attribution,
  shared `portal_grant_revoked` code without `response_code`, external
  cancellation race, and instance-scoped `_used_restore_token`) in
  [report.md](../../results/portable-linux-portal-v2-20261215/report.md) while
  preserving Footwork's original fail-closed user grant rules without modifying
  production code. No production defect appeared in either container arm.
