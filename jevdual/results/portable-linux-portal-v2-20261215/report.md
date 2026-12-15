# Hardened Linux RemoteDesktop Portal Client Re-Check Report (2026-12-15)

Experiment: [portable-linux-portal-v2.md](../../docs/experiments/portable-linux-portal-v2.md)
Notebook: [2026-12-15-linux-portal-recheck.md](../../docs/notebook/2026-12-15-linux-portal-recheck.md)
Reproduction guide: [portable-linux-portal.md](../../docs/portable-linux-portal.md)

## Scope & Provenance

Re-checked the current production Linux RemoteDesktop portal client
(`python/jevdual/linux_portal_pointer.py` and `python/jevdual/linux_dev_qualify.py`,
integrated at commit `8707ab4a` after `41af2952` / `3403159d`, unmodified during
this run) using the extended pre-grant diagnostic harness committed at `8cda3d57`
(after `3373696c` pre-registration and `a7a13934` harness extension).

- **Host isolation:** strictly separate disposable non-root Ubuntu 24.04.5 LTS
  ARM64 Docker containers (`fw-portal-check-gnome-20261215`, then
  `fw-portal-check-kde-20261215`), one active at a time, `--pull=never`,
  `--init`, `--security-opt no-new-privileges`, `--cpus=2`, `--memory=2g`,
  `--memory-swap=2g`, `--pids-limit=256`, `mount_count=0`, `network_count=0`
  (bridge detached before `git archive` copied any source),
  `published_port_count=0`, `privileged=false`, no `/dev/dri`, zero interaction
  with any other container.
- **Safety invariants (both arms):** `consent_automated=false`,
  `pointer_events_posted=0`, `keyboard_events_posted=0`,
  `recording_started=false`, `restore_tokens_exported=0`, immediate
  `Session.Close` on reply, zero granted sessions used.
- **Base image digest:** `sha256:562111b88caa79c71391c0c4d3c2114a7d5c35915c20561fd893cb1e07929e6b` (Ubuntu 24.04.5 LTS `aarch64`, kernel `7.0.14-linuxkit`).
- **Python runtime versions (both arms):** Python `3.12.3`, `jeepney 0.9.0`,
  `psutil 7.2.2`, `wcwidth 0.8.4`, `orjson 3.13.0`.

## Artifact Digests (SHA-256)

| File | SHA-256 |
| --- | --- |
| [gnome-8cda3d57.json](gnome-8cda3d57.json) | `8e03a69f4e173afdcf2c97fe407e508bd478e37d99e2fd04f6216c4bd5f60a7f` |
| [gnome-8cda3d57-container.json](gnome-8cda3d57-container.json) | `17b372d3155ba6537265c56155c0828f8d074b669ab8f770daf2a68c0c26ad81` |
| [kde-8cda3d57.json](kde-8cda3d57.json) | `ae4d34660b6ee482fc8f9d03696f431870a61210a76fb67b418ac1214491c569` |
| [kde-8cda3d57-container.json](kde-8cda3d57-container.json) | `28bf07630f549b79d7dfbab7bed49fd87f4e38dcede34647e68b20dbed225401` |

## Package Versions

- **GNOME / Mutter (`added_bytes=544100352`):** `mutter 46.2-1ubuntu0.24.04.18`,
  `xdg-desktop-portal 1.18.4-1ubuntu2.24.04.3`, `xdg-desktop-portal-gnome 46.2-0ubuntu1`,
  `libei1 1.2.1-1`, `dbus-daemon 1.14.10-4ubuntu4.2`.
- **KDE / KWin no-PipeWire (`added_bytes=714305536`):** `kwin-wayland 4:5.27.11-0ubuntu3`,
  `xdg-desktop-portal 1.18.4-1ubuntu2.24.04.3`, `xdg-desktop-portal-kde 5.27.11-0ubuntu3`,
  `libei1 1.2.1-1`, `dbus-daemon 1.14.10-4ubuntu4.2`.

## Verification Matrix (Real `jeepney 0.9.0` + Real `xdg-desktop-portal 1.18.4`)

| Check | GNOME / Mutter (`46.2`) | KDE / KWin (`5.27.11`, no PipeWire) |
| --- | --- | --- |
| Software compositor without `/dev/dri` | `mutter --headless --no-x11 --sm-disable --virtual-monitor 1440x960` (`wl_compositor` v6, 27 globals) | capability-free `kwin_wayland --virtual` (`wl_compositor` v5, 40 globals) |
| `zwlr_virtual_pointer_manager_v1` | absent | absent |
| `probe_portal_remote_desktop()` default | `available=true`, `pointer_supported=true`, `frontend_version=2`, `backend_eis_supported=true` (`supported`), `desktop.gnome` v2 (co-resident `desktop.gtk` ignored) | `available=true`, `pointer_supported=true`, `frontend_version=2`, `frontend_connect_to_eis_advertised=true`, `backend_eis_supported=false` (`unsupported_backend`), `desktop.kde` v1 |
| Explicit `env` vs default (`open_dbus_connection(bus=dbus_addr)`) | `explicit_env_matches_default=true`; `JeepneyRemoteDesktopClient(env=...)` `explicit_env_connect_ok=true` | `explicit_env_matches_default=true`; `JeepneyRemoteDesktopClient(env=...)` `explicit_env_connect_ok=true` |
| Empty `env={}` negative control (ambient bus set) | `empty_env_available=false`, `empty_env_host_portal_available=false`, client refused `portal_dbus_unconfigured` | `empty_env_available=false`, `empty_env_host_portal_available=false`, client refused `portal_dbus_unconfigured` |
| `linux_dev_qualify` (`portal`, read-only) | `ready`, `portal_pointer_supported=true`, `portal_backend_eis_supported=true` (`supported`), `libei_available=true` | `ready`, `portal_pointer_supported=true`, `portal_backend_eis_supported=false` (`unsupported_backend`), `libei_available=true` |
| Pre-cancelled `CreateSession` | refused (`PortalRequestCancelled`, `code="portal_cancelled"`) | refused (`PortalRequestCancelled`, `code="portal_cancelled"`) |
| `CreateSession` + `is_session_closed()` open poll | ok (`2.71 ms`), `is_session_closed_while_open=false` | ok (`12.03 ms`), `is_session_closed_while_open=false` |
| `SelectDevices` + `ScreenCast.SelectSources` | ok (`2.0 ms`) | ok (`4.76 ms`) |
| `Start` outcome (production `JeepneyRemoteDesktopClient`) | **cancelled by client** (`847.05 ms`, `PortalRequestCancelled`, `code="portal_cancelled"`) | **`PortalBackendError`** (`5.48 ms`, `code="portal_backend_error"`, `response_code=2`, `is_grant_revoked=false`) |
| `Start` outcome (independent D-Bus) | `request_close_replied_ok=true`, `response_code=null` (`382.84 ms`, cancel sent at `350.56 ms`) | `response_code=2` (`2.68 ms`) |
| `Session.Close` + `is_session_closed()` closed poll | `session_closed=true`, `is_session_closed_after_close=true` | `session_closed=true`, `is_session_closed_after_close=true` |
| Pre-grant cancellation verdict | `passed_pregrant` | `blocked_prerequisite` (no PipeWire / Plasma dialog; backend error + v1 EIS fixes verified) |

No production defect surfaced in either isolated container arm; zero production
code edits were required.

## Audit: Backend `response=1` Cancellation vs Inferred Revocation (with Existing Token)

Inspecting `python/jevdual/linux_portal_pointer.py` (`_handle_portal_response`,
`select_devices`, `start`, and `PortalRemoteDesktopPoster.__init__`) against the
`org.freedesktop.portal.Request::Response` contract surfaces the following
ambiguities, all preserved transparently while maintaining Footwork's original
fail-closed user grant rules:

1. **Wire protocol conflation (`response=1` is not an explicit revocation code):**
   In `xdg-desktop-portal`, `response=1` means *"The user cancelled the
   interaction"* (`results={}`). The wire signal does not distinguish (a) user
   denial after a stale/revoked restore token fell back to a consent dialog, (b)
   a transient user Cancel/Escape on a re-prompted dialog (e.g. monitor layout
   change or compositor policy re-prompt) while a grant was otherwise valid, or
   (c) external/compositor-initiated dialog dismissal emitting `response=1`.
   When `used_restore_token=True`, `_handle_portal_response()` infers
   `PortalGrantRevoked(code="portal_grant_revoked")` and
   `PortalRemoteDesktopPoster` unlinks `token_path` when
   `revoke_token_on_denial=True` (default).
2. **Combined `RemoteDesktop` + `ScreenCast.SelectSources` attribution:**
   `select_devices()` supplies `restore_token` to `RemoteDesktop.SelectDevices`
   and then calls `ScreenCast.SelectSources` without a separate restore token.
   On `Start`, a single `response=1` cannot distinguish rejection of the
   RemoteDesktop restore token from cancellation of ScreenCast monitor selection,
   yet `used_restore_token=True` still invalidates the stored token.
3. **Shared `code="portal_grant_revoked"` without `response_code`:**
   `PortalGrantRevoked` uses `code="portal_grant_revoked"` both for explicit
   D-Bus `AccessDenied`/`NotAllowed` errors (`dbus_error` populated) and for
   inferred `response=1` denials (`dbus_error=None`, no `response_code`
   attribute). Callers inspecting only `exc.code` cannot distinguish explicit
   D-Bus revocation from inferred `response=1` cancellation.
4. **Client cancellation vs external cancellation race:**
   When Footwork's own `cancel_event` is set before a racing `Response(1)` is
   processed, `_check_cancel` raises `PortalRequestCancelled(code="portal_cancelled")`
   first and preserves the stored token (and on GNOME 46.2, `Request.Close`
   suppressed `Response` cleanly). External cancellation before `cancel_event`
   is set still arrives as `response=1` and is inferred as `PortalGrantRevoked`.
5. **Instance-scoped `_used_restore_token`:**
   `JeepneyRemoteDesktopClient._used_restore_token` is tracked per client
   instance rather than per `session_handle` (safe for `PortalRemoteDesktopPoster`,
   which creates one session per client, but a caveat for direct multi-session
   use of `JeepneyRemoteDesktopClient`).

**Original user grant rules maintained:** Footwork intentionally stays
fail-closed on `response=1` when a stored restore token was presented (raising
`PortalGrantRevoked`, refusing input/retries, and invalidating the stored token
unless the caller explicitly passes `revoke_token_on_denial=False`), while
first-time cancellation (`used_restore_token=False`) raises
`PortalRequestCancelled(code="portal_user_cancelled")`, client cancellation
raises `PortalRequestCancelled(code="portal_cancelled")` preserving stored
tokens, and backend errors (`response=2`) raise non-revoking
`PortalBackendError(code="portal_backend_error", response_code=2)` preserving
stored tokens.

## Caveats

- Interactive KDE Plasma consent-dialog cancellation was not exercised (without
  PipeWire, KDE 5.27 returns `response=2`; in any PipeWire KDE run,
  `portable_portal.py` now enforces `stop_before_start=True` because KDE 5.27
  with PipeWire in a minimal container previously returned an immediate
  `response=0` without waiting on a dialog).
- Post-grant EIS (`ConnectToEIS` + `libei`) or D-Bus `NotifyPointer*` input
  delivery, real multi-monitor `PortalOutputMap` resolution, and hardware-GPU
  sessions remain outside this pre-grant scope.
- In `pregrant_independent_default`, `post_close_refused` reported `false` on
  both stacks because `jeepney`'s `send_and_get_reply(unwrap=False)` returns a
  D-Bus `MessageType.error` message rather than raising an exception; the
  production client (`linux_portal_pointer.py`) explicitly checks
  `MessageType.error` on every method reply and is unaffected.
- Production GNOME `Start` self-cancellation elapsed `847.05 ms` (350 ms timer +
  polling slice + first-time GTK/llvmpipe dialog teardown within `close_timeout_s=0.5`),
  still strictly bounded well under the 4 s timeout (`Request.Close` on the
  subsequent independent run replied in `32.28 ms`).
