# Reproducing the Linux desktop checks

The [registered experiment](experiments/portable-linux-v1.md) measures an
isolated X11 document workflow. The [run directory](../results/portable-linux-v1-20261214/)
keeps the source revision on each receipt. An early failure and a later
success belong to different runs. The final document pair uses `5074681c`.

## Local container

Start from `jevdual/`. Use a local Docker engine with a cached Ubuntu
24.04 ARM64 image containing the ordinary `ubuntu` account. The recorded
[container](../results/portable-linux-v1-20261214/x11-container.json)
pins the image digest and limits. Do not bind any mounts, devices, X
sockets, environment files or published ports. Use a **new** container.
The following commands run in a dedicated Bash shell. Docker returns the
new container ID used for cleanup. Package downloads are the only step
that requires networking.

```bash
set -euo pipefail
rev=$(git rev-parse '5074681c^{commit}')
image=sha256:562111b88caa79c71391c0c4d3c2114a7d5c35915c20561fd893cb1e07929e6b
box=$(docker run --pull=never --detach --init --security-opt no-new-privileges \
  --cpus=2 --memory=2g --memory-swap=2g --pids-limit=256 "$image" sleep 5400)
trap 'docker stop --timeout 3 "$box" >/dev/null && docker rm "$box" >/dev/null' EXIT
docker exec -i "$box" sh -se <<'SETUP'
export DEBIAN_FRONTEND=noninteractive
apt-get -o Acquire::Languages=none update -qq
apt-get -y --no-install-recommends install xvfb xauth openbox dbus-x11 \
  at-spi2-core libreoffice-writer libreoffice-gtk3 mousepad x11-utils wmctrl \
  python3-venv python3-pyatspi ca-certificates fonts-dejavu-core
apt-get clean
python3 -m venv --system-site-packages /opt/runtime
/opt/runtime/bin/pip install --no-cache-dir --only-binary=:all: \
  jeepney==0.9.0 psutil==7.2.2 wcwidth==0.8.4 orjson==3.13.0
install -d -m 1777 /tmp/.X11-unix
install -d -m 755 /opt/footwork
SETUP
docker network disconnect bridge "$box"
test "$(docker inspect --format '{{len .Mounts}} {{len .NetworkSettings.Networks}} {{.HostConfig.Privileged}}' "$box")" = '0 0 false'
git archive "$rev" python/jevdual scripts/linux/portable_desktop.{sh,py} |
  docker exec -i "$box" tar -C /opt/footwork -xf -
out=$(mktemp -d results/portable-linux-dev.XXXXXXXX)
for app in writer mousepad; do
  docker exec --user ubuntu "$box" /opt/footwork/scripts/linux/portable_desktop.sh \
    "$app" "$rev" >"$out/x11-$app-${rev:0:8}.json"
done
uv run --no-sync python scripts/redact_results.py "$out"
```

The wrapper rejects inherited displays and an existing session bus,
requires an ordinary process in an offline container, and creates a fresh
private home for each application. It launches Xvfb with TCP disabled, a
new D-Bus session and Openbox. No user desktop is involved. A zero shell
exit means the probe returned a receipt. Inspect `qualified`, `checks`
and `errors` before interpreting the outcome. Check the actual versions
in each receipt when comparing package revisions.

## Reading the result

The independent reader accesses AT-SPI's text range via libatspi and
reports length and digest. It shares the application accessibility
backend with the tested route. It does not establish persistence to
disk. The append call count records attempts made with the expected
prior value. The wrong-prior-value check is separate. A refused append
cannot pass the post-edit digest check, even if the probe correctly
establishes that no text changed.

For Writer, diagnostic projections retain only ownership comparisons,
role and state enums, bounded tree indices and rectangles. They make
asymmetric parents auditable without exposing accessibility paths or
document text. An earlier native crash has a bounded failure receipt.
The package [notebook](notebook/2026-12-14-portable-linux.md) records
why the Writer fixture and application route changed between revisions.

## Checking the X11 pointer recipient

The document pair above predates the fix to the separate pointer lookup
in `53f8d66d`. For a glide, `app_at` walks viewable windows from the top of
the stack. If Openbox wraps the client in a frame without a class, lookup
continues in the frame's coordinate system. It normalizes the client's
`WM_CLASS`, falling back to the instance name when the class is absent
or empty. This identifies a candidate app. The [worker check](experiments/portable-linux-worker-v1.md)
separately measures custody, movement and the final pointer location.

Both scene and recipient checks use the same `XGetClassHint` reader. Keep
the original addresses as `c_void_p` fields and copy the text with
`ctypes.string_at`. Reading a `c_char_p` field produces Python bytes whose
address is invalid for `XFree`. Release each distinct non-null allocation
once, including storage for an empty string. The caller also releases
the child arrays from `XQueryTree` on early return.

From `jevdual/`, compare the original and released addresses without an
X server or input events using the simulated Xlib scenarios.

```bash
uv run pytest -q tests/test_session_scenarios.py \
  -k 'linux_app_at_releases_class_and_tree_allocations or linux_x11_scene_frees_the_original_class_hint_buffers'
```

## Optional compositor readiness

The native Hyprland arm requires a real compositor. The separate
[Arch container](../results/portable-linux-v1-20261214/arch-container.json)
used the same resource limits, no mounts and no GPU. With Arch Linux ARM's
signed packages `hyprland mesa dbus python weston sway wayland-utils`,
an ordinary account and an owned mode-0700 directory `/run/fw`, archive
`python/jevdual` and `scripts/linux/portable_hyprland.py` at `683bfa00`.
Disconnect networking first. Inside a fresh container session run one
of `direct`, `nested`, `nested-gl` or `sway` as that user, for example

```bash
env -i HOME=/home/qualifier PATH=/usr/bin:/bin XDG_RUNTIME_DIR=/run/fw \
  PYTHONPATH=/opt/footwork/python PYTHONDONTWRITEBYTECODE=1 JEVDUAL_PURE_PY=1 \
  dbus-run-session -- python /opt/footwork/scripts/linux/portable_hyprland.py sway
```

An observed output only establishes compositor startup. A nested
parent's output alone never qualifies a Hyprland document. The Sway
probe uses an ordinary copy without file capabilities. No privilege or
device is added when a compositor cannot obtain a seat or allocator.
