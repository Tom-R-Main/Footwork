# Reproducing the isolated Linux Wayland portal pre-grant checks

The [registered experiment](experiments/portable-linux-portal-v1.md) exercises
real software-rendered GNOME/Mutter and KDE/KWin Wayland portal stacks inside
strictly separate, unprivileged, offline Ubuntu 24.04 ARM64 Docker guests
without host mounts, devices, GPUs, consent automation, input posting, screen
recording, or restore tokens. All receipts live under
[results/portable-linux-portal-v1-20261215/](../results/portable-linux-portal-v1-20261215/).

## Opt-in developer diagnostic

On an existing isolated Linux Wayland session, `portable_portal.py` is
read-only by default (Wayland registry, D-Bus frontend/backend portal
discovery, version and capability properties, `libei.so.1` symbols, and
production `linux_dev_qualify`):

```bash
cd jevdual
PYTHONPATH=python python3 scripts/linux/portable_portal.py --probe-existing
```

To explicitly opt in to pre-grant request lifecycle and self-cancellation
(`CreateSession`, `SelectDevices` + `ScreenCast.SelectSources`, `Start`
cancelled by our own `Request.Close` before any human grant, followed by
`Session.Close`):

```bash
PYTHONPATH=python python3 scripts/linux/portable_portal.py \
  --probe-existing --test-request-cancel --cancel-delay-ms 350
```

Never automate consent dialogs or post pointer/keyboard events during this
check. On macOS or non-Wayland hosts, `--probe-existing` reports `unassessed`
and never substitutes simulated doubles.

## Reproducing the isolated offline container arms

Start from `jevdual/`. Run **one** disposable guest at a time from the cached
Ubuntu 24.04 ARM64 image, with no mounts, no devices, no published ports, no
privileged flags, and all networking disconnected before any compositor or
portal process starts.

### GNOME / Mutter arm

```bash
set -euo pipefail
rev=$(git rev-parse '5a49062d^{commit}')
image=sha256:562111b88caa79c71391c0c4d3c2114a7d5c35915c20561fd893cb1e07929e6b
box=$(docker run --name fw-portal-gnome-repro --pull=never --detach --init \
  --security-opt no-new-privileges --cpus=2 --memory=2g --memory-swap=2g \
  --pids-limit=256 "$image" sleep 3600)
trap 'docker stop --timeout 3 "$box" >/dev/null && docker rm "$box" >/dev/null' EXIT
docker exec -i "$box" sh -se <<'SETUP'
set -eu
export DEBIAN_FRONTEND=noninteractive
apt-get -o Acquire::Languages=none update -qq
apt-get -y --no-install-recommends install \
  mutter xdg-desktop-portal xdg-desktop-portal-gnome libei1 \
  dbus-x11 libgl1-mesa-dri libegl-mesa0 python3-venv ca-certificates fonts-dejavu-core
apt-get clean
python3 -m venv --system-site-packages /opt/runtime
/opt/runtime/bin/pip install --no-cache-dir --only-binary=:all: \
  jeepney==0.9.0 psutil==7.2.2 wcwidth==0.8.4 orjson==3.13.0
install -d -m 755 /opt/footwork
SETUP
docker network disconnect bridge "$box"
test "$(docker inspect --format '{{len .Mounts}} {{len .NetworkSettings.Networks}} {{.HostConfig.Privileged}}' "$box")" = '0 0 false'
git archive "$rev" python/jevdual scripts/linux/portable_portal.sh scripts/linux/portable_portal.py |
  docker exec -i "$box" tar -C /opt/footwork -xf -
out=$(mktemp -d results/portable-portal-dev.XXXXXXXX)
docker exec --user ubuntu "$box" /opt/footwork/scripts/linux/portable_portal.sh gnome "$rev" \
  >"$out/gnome-${rev:0:8}.json"
uv run --no-sync python scripts/redact_results.py "$out"
```

### KDE / KWin arm

After removing the GNOME guest, repeat with `kwin-wayland`,
`xdg-desktop-portal-kde`, `qtwayland5`, and optionally `pipewire` (passing
`--start-pipewire` as the third argument to `portable_portal.sh`). Because
Ubuntu's packaged `/usr/bin/kwin_wayland` carries `cap_sys_resource=ep`, the
harness copies it byte-identically into a private user directory without
`security.capability` so it runs under `--security-opt no-new-privileges`
without adding capabilities.

## Observed matrix on Ubuntu 24.04.5 ARM64 (`5a49062d`)

| Check | GNOME / Mutter (`46.2`) | KDE / KWin (`5.27.11`, no PipeWire) | KDE / KWin (`5.27.11` + `pipewire 1.0.5`) |
| --- | --- | --- | --- |
| Software compositor without `/dev/dri` | `mutter --headless --no-x11 --sm-disable --virtual-monitor 1440x960` (`wl_compositor` v6) | capability-free `kwin_wayland --virtual` (`wl_compositor` v5) | capability-free `kwin_wayland --virtual` (`wl_compositor` v5) |
| `zwlr_virtual_pointer_manager_v1` | absent | absent | absent |
| Frontend `RemoteDesktop` (`xdg-desktop-portal 1.18.4`) | v2, `AvailableDeviceTypes=7`, `ConnectToEIS` listed | v2, `AvailableDeviceTypes=7`, `ConnectToEIS` listed | v2, `AvailableDeviceTypes=7`, `ConnectToEIS` listed |
| Backend impl `RemoteDesktop` | `desktop.gnome` **v2**, `ConnectToEIS` **present** | not queried at `f2a3007f` | `desktop.kde` **v1**, `ConnectToEIS` **absent** |
| `ScreenCast` capabilities | v5, sources `monitor/window/virtual` (`7`) | v5, sources `monitor/window` (`3`) | v5, sources `monitor/window` (`3`) |
| `linux_dev_qualify` (`portal`) | `ready` (`libei_available=true`) | `ready` (`libei_available=true`) | `ready` (`libei_available=true`) |
| `CreateSession` + `SelectDevices` + `SelectSources` | pass (`2.9 ms` / `2.32 ms`) | pass (`7.19 ms` / `2.95 ms`) | pass (`5.11 ms` / `1.94 ms`) |
| Pre-grant `Start` self-cancellation (`Request.Close`) | **passed** (`445.42 ms`, `PortalRequestCancelled`, `request_close_replied_ok=true`) | **blocked** (`response=2`, missing PipeWire context) | **blocked** (immediate `response=0` in `3.46 ms`, no interactive consent dialog; zero input/tokens, immediate `Session.Close`) |
| Verdict | `passed_pregrant` | `blocked_prerequisite` | `blocked_prerequisite` |

## Production integration gaps observed (and follow-up fixes)

All three production integration gaps identified at `5a49062d` were addressed in
`3403159d` (integrated at `8707ab4a`) and verified both offline with fake-Jeepney
scenario/negative-control tests (`tests/test_session_scenarios.py`,
`tests/test_linux_portal_pointer.py`, `tests/test_linux_portal_qualify.py`,
`tests/test_linux_dev_qualify.py`) and live against real isolated GNOME/Mutter
`46.2` and KDE/KWin `5.27.11` (no-PipeWire) containers with real `jeepney 0.9.0`
in [portable-linux-portal-v2.md](experiments/portable-linux-portal-v2.md)
([results/portable-linux-portal-v2-20261215/report.md](../results/portable-linux-portal-v2-20261215/report.md)):

1. **`response=2` misclassified as grant revocation (fixed in `3403159d`, live re-checked at `8cda3d57`):**
   At `5a49062d`, `JeepneyRemoteDesktopClient._call_request` mapped `response=2`
   (such as KDE 5.27 without PipeWire) to `PortalGrantRevoked`, causing
   `PortalRemoteDesktopPoster` to delete stored restore tokens. Production code
   now raises a non-revoking `PortalBackendError` (`code="portal_backend_error"`,
   `response_code=2`) on `response=2` and D-Bus backend/protocol errors, scopes
   `response=1` revocation strictly to calls where a stored restore token was
   actually presented (never `CreateSession` or `ScreenCast.SelectSources`), and
   preserves valid stored restore tokens across backend errors, timeouts, and
   cancellations while still invalidating them on true denial/revocation
   (`PortalGrantRevoked`). Re-checking on real KDE 5.27 without PipeWire
   (`kde-8cda3d57.json`) confirmed `PortalBackendError(code="portal_backend_error", response_code=2)`
   with `is_grant_revoked=false` in `5.48 ms`.
2. **Frontend vs backend capability overstatement and explicit `env` (fixed in `3403159d`, live re-checked at `8cda3d57`):**
   `probe_portal_remote_desktop(env=...)` and `portal_remote_desktop_available(env=...)`
   now parse introspection XML strictly (rejecting substring/comment matches),
   require `AvailableDeviceTypes & 2` (pointer bit), inspect active
   `org.freedesktop.impl.portal.desktop.*` backends exposing
   `org.freedesktop.impl.portal.RemoteDesktop` (reporting `backend_eis_supported`
   as `True` only on verified v2 + `ConnectToEIS` backends, `False` on KDE 5.27
   v1 backends, and `None` / `unverified_backend` or `ambiguous_backends` when
   backend EIS cannot be established from frontend XML alone), and honor an
   explicit `env` mapping in `linux_dev_qualify.probe_linux_host(env=...)`.
   Live re-check confirmed `backend_eis_supported=true` (`supported`) on GNOME
   46.2 (ignoring co-resident `desktop.gtk`), `backend_eis_supported=false`
   (`unsupported_backend`) on KDE 5.27 behind frontend v2 XML, exact agreement
   between default `"SESSION"` and explicit `env={"DBUS_SESSION_BUS_ADDRESS": ...}`,
   and clean refusal (`available=false` / `portal_dbus_unconfigured`) on `env={}`.
3. **`jeepney` early-signal drop, returned request path validation, and bounded cancellation (fixed in `3403159d`, live re-checked at `8cda3d57`):**
   `JeepneyRemoteDesktopClient._call_request` now reads method replies,
   `Request.Response` signals, and `Session.Closed` signals in a single receive
   loop so early `Response` signals arriving before `method_return` are buffered
   rather than discarded, validates the actual returned request object path
   against the caller's D-Bus sender (failing closed on malformed/foreign paths
   and subscribing/closing on the actual path when it differs from the predicted
   token), performs strictly bounded race-safe `Request.Close` and `RemoveMatch`
   cleanup on pre-reply or in-flight cancellations without accepting racing
   grants, and refuses further input or blind retries on uncertain outcomes
   (`ConnectToEIS` timeout, malformed responses, or failed button press/release).
   Live re-check on GNOME 46.2 (`gnome-8cda3d57.json`) confirmed real `jeepney 0.9.0`
   `CreateSession`, non-blocking `is_session_closed()` open/closed polls,
   `SelectDevices` + `ScreenCast.SelectSources`, pending `Start` self-cancellation
   via `Request.Close` (`847.05 ms`, `code="portal_cancelled"`), and `Session.Close`.

## Re-check (`v2`, `8cda3d57` over `8707ab4a`) and `response=1` ambiguity notes

- Use disposable container names `fw-portal-check-gnome-*` and
  `fw-portal-check-kde-*` (one at a time, `<=2 CPUs`, `2 GiB` RAM, zero mounts,
  networking detached before `git archive`, non-root `--user ubuntu`), and use
  the no-PipeWire KDE arm to test real `response=2` backend-error classification.
- In any KDE + PipeWire run (`--start-pipewire`), `portable_portal.py` now
  enforces `--stop-before-start` automatically so `RemoteDesktop.Start` is never
  invoked against KDE 5.27's minimal-container immediate-reply path.
- **`response=1` cancellation vs inferred revocation:** Per the
  `org.freedesktop.portal.Request::Response` spec, `response=1` only indicates
  user cancellation (`results={}`) and cannot distinguish a revoked/stale
  restore token from a transient dialog cancel (including on combined
  `RemoteDesktop` + `ScreenCast.SelectSources` prompts) or an external desktop
  dismissal. Maintaining Footwork's original fail-closed user grant rules,
  `linux_portal_pointer.py` infers `PortalGrantRevoked(code="portal_grant_revoked")`
  and unlinks `token_path` when `used_restore_token=True` and
  `revoke_token_on_denial=True`; see
  [results/portable-linux-portal-v2-20261215/report.md](../results/portable-linux-portal-v2-20261215/report.md)
  for the full five-point ambiguity audit.
