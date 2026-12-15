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

## Record two application windows concurrently

Use this second recipe on an Apple Silicon host to test the normal
`worker` dispatcher and guest agent. Read the
[protocol](../../../docs/experiments/parallel-vm-workers-v1.md)
and the [worker trust model](../../../docs/recording-workers.md#trust-model).
Each VM gets a different writable root, its own kernel and desktop, and
one empty private exchange. The guests have no network adapters.
Only the launcher starts VMs. The production worker protocol uses files.

Use the package list and private builder above, **adding Chromium** before
disconnection. Use a fresh private directory for the worker pair. Build
the exact Linux ARM64 CUA wheel in its own disposable builder with
[`build_cua_arm64.sh`](../build_cua_arm64.sh). The script checks the
wheel against the committed digest. The host needs `ffmpeg`, `ffprobe`,
the project environment, sufficient space for two independent clones,
and 8 GiB for guests. Each guest receives two CPUs and 4 GiB.

```bash
set -euo pipefail
umask 077
# repo is the absolute path of the checkout. box is the full ID of
# the staged offline builder with private IPC and no attached devices.
here="$repo/jevdual/scripts/linux/arm_vm"
"$repo/jevdual/scripts/linux/build_cua_arm64.sh" "$PWD/pinned-cua"
docker exec -i "$box" bash -se -- --worker < "$here/stage.sh"
docker exec "$box" zstd -T2 -q -2 -c /tmp/fw-worker.raw | zstd -d --sparse -q -o worker.raw
docker cp "$box:/boot/Image" Image
chmod 600 Image worker.raw
swiftc -warnings-as-errors -parse-as-library "$here/Boot.swift" -o launch-worker
codesign --sign - --entitlements "$here/entitlements.plist" --force launch-worker
bash "$here/run_pair.sh" --execute-pair "$box" "$PWD"/pinned-cua/*.whl
```

The script expects committed sources. It stages both sets of disks
before launch and refuses reused run names. Each virtual desktop runs a
single kiosk window on a new local server. A blank startup page waits
for focused, stable fullscreen frames before the untouched test app
loads. The observer must see zero setup events. Each recorder is
restricted to that X11 client with audio disabled. A guest checks the
same FFmpeg process and window on both sides of a host barrier.
No comparison of raw monotonic times across guests is valid.

The host requires two distinct boot identities, matched job and
manifest digests, the normal claim handoff, an independently observed
move, decoded transient changes in order at two interior path positions,
and clean shutdown. An altered copy must fail verification. A repeat
send must fail before publication. This is a movement check, without
a DemoGeek capture decision or a viewer rating.

Expect a bounded `REV-report.json`, private `REV-pool` evidence and
one `REV-worker-APP` boot directory per layout. The report must say
`passed: true` and both launchers must exit successfully. Retain failed
attempts. Inspect the private report before discarding any intermediate
disks. Never copy an exchange, state directory or a used guest image
into a new attempt. Stop and remove the isolated builder afterwards.
