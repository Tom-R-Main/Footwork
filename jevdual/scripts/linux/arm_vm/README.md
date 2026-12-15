# Native Writer guest check

This development harness boots a disposable Arch Linux ARM desktop on Apple
Silicon. It needs the macOS Virtualization framework, a Swift toolchain,
Docker, zstd, a local trusted package source and several GiB of private
scratch space. It never attaches to an existing Wayland socket. The
[experiment](../../../docs/experiments/portable-linux-vm-v1.md) and
[results](../../../results/portable-linux-vm-v1-20261215/report.md)
identify the desktop and the earlier development failures.

## Prepare the guest

Use an ordinary host account and a fresh mode-0700 working directory on
a clone-capable volume. The builder is a separate disposable, unprivileged
ARM64 container with the Arch Linux ARM base image identified in the
results. Give it no mounts, host devices, host IPC or ports. Retain
the container ID as `box`. During package staging only, update the
distribution and use its signed repositories to install these packages.

```text
linux-aarch64 mkinitcpio kmod e2fsprogs cpio busybox seatd hyprland mesa mesa-utils
libinput libei wayland-utils drm-info dbus at-spi2-core libreoffice-fresh gtk3
ttf-dejavu python python-jeepney python-psutil python-regex python-gobject
python-yaml python-pillow xorg-server-xvfb xorg-xprop xorg-xwininfo xorg-xauth
wmctrl openbox mousepad python-wcwidth python-orjson python-packaging
python-websockets python-pydantic xorg-xrandr ffmpeg libxtst
```

Verify package signatures, then disconnect all networks before staging.
Do not export a personal system image or a credentialed container.
From the new private host directory, set `repo` to the absolute checkout
path and use the full ID of only that disposable builder. The following
commands use Bash. The root stage refuses a non-container host.

```bash
set -euo pipefail
umask 077
test "$(docker inspect --format '{{len .Mounts}} {{len .NetworkSettings.Networks}} {{.HostConfig.Privileged}} {{len .HostConfig.Devices}}' "$box")" = '0 0 false 0'
here="$repo/jevdual/scripts/linux/arm_vm"
docker exec -i "$box" bash -se < "$here/stage.sh"
docker exec "$box" zstd -T2 -q -2 -c /tmp/fw-guest.raw | zstd -d --sparse -q -o base.raw
docker cp "$box:/boot/Image" Image
chmod 600 Image base.raw
shasum -a 256 Image base.raw
swiftc -warnings-as-errors -parse-as-library "$here/Boot.swift" -o launch-guest
codesign --sign - --entitlements "$here/entitlements.plist" --force launch-guest
codesign -v launch-guest
```

The generated root has locked accounts, an empty home, a new machine
identity and no host network, authentication material or shared folders.
A systemd oneshot starts the probe as an ordinary guest user. The
Virtio display runs without a host window. Standard output goes to a
private guest console file. The upper limits are 450 seconds for the
service and less than ten minutes for the VM. The boot helper has no
interactive device or network channel.

## Run one arm

Use a committed, reviewed source revision. The four modes are `probe`
(display only), `inspect` (read-only tree), `writer` (one authorized
in-memory append) and `fractional` (workspace controls and one append
through the CLI). The direct API check exercises the document route.
The command check also exercises the coordination registry. All actions
are scoped to the synthetic guest app. Never reuse a directory or disk.

```bash
rev=$(git -C "$repo" rev-parse HEAD)
mode=fractional
run=${rev:0:8}-$mode
mkdir -m700 "$run"
(
  cd "$run"
  cp -c ../Image Image
  cp -c ../base.raw guest.raw
  d="/tmp/fw-$run"
  docker exec "$box" mkdir -m755 "$d"
  git -C "$repo" archive "$rev:jevdual" python/jevdual scripts/linux evals/film_battery evals/__init__.py |
    docker exec -i "$box" tar x -C "$d"
  docker exec "$box" sh -ec '
    printf "%s\n" "$1" >"$2/revision"
    printf "%s\n" "$3" >"$2/mode"
    truncate -s 64M "$2.raw"
    mke2fs -q -t ext4 -F -d "$2" "$2.raw"
  ' sh "$rev" "$d" "$mode"
  docker exec "$box" zstd -c -2 -q "$d.raw" | zstd -d --sparse -q -o source.raw
  chmod 600 Image guest.raw source.raw
  ../launch-guest --disposable >boot.log 2>&1
)
boot="$PWD/$run"
(cd "$repo/jevdual" && uv run --no-sync python -m scripts.linux.arm_vm.receipts "$boot")
```

Supply all boot directories in order to the collector when reporting a
series. It rejects reused boot identities and malformed or ambiguous
evidence. Only `qualified: true` marks an exact verified edit. An active
display, exit zero from the launcher or a focus acknowledgement alone is
insufficient. Do not publish the console logs. After verifying the
projection, stop and remove the disposable builder and discard scratch
images. The base and each writable copy are single-purpose test material.
