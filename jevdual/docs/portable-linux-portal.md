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

## Production integration gaps observed

1. **`linux_portal_pointer.py:901-904,1424-1426` (`response=2` misclassified as grant revocation):**
   `JeepneyRemoteDesktopClient._call_request` maps any non-zero `Response` code
   other than `1` to `PortalGrantRevoked`, and `PortalRemoteDesktopPoster`
   deletes any stored restore token on `PortalGrantRevoked`. On KDE 5.27
   without PipeWire, `Start` returned `response=2` (backend/PipeWire error),
   which should raise a non-revoking backend error rather than revoking a valid
   restore token.
2. **`linux_portal_pointer.py:783-799` & `linux_dev_qualify.py:125-128,239-268` (frontend vs backend capability overstatement):**
   `portal_remote_desktop_available()` checks only XML substring presence and
   neither verifies `AvailableDeviceTypes & 2` nor distinguishes
   `xdg-desktop-portal` 1.18.4's v2/`ConnectToEIS` frontend XML from a v1
   backend such as `xdg-desktop-portal-kde 5.27.11` (`connect_to_eis_method_present=false`).
   Additionally, `probe_linux_host(env=...)` calls `portal_remote_desktop_available()`,
   which reads `os.environ` instead of the passed `env`.
3. **`linux_portal_pointer.py:852-858` (latent `jeepney` early-signal drop):**
   `send_and_get_reply` discards signals arriving before the matching method
   reply serial and ignores the returned request handle path `reply.body[0]`.
   While Ubuntu 24.04 did not trigger an early signal in these runs, reading
   method replies and `Request.Response` signals in a single receive loop
   eliminates the race.
