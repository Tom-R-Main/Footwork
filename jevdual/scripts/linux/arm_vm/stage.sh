#!/usr/bin/env bash
# Run only in a fresh offline, unmounted Arch ARM build container after package setup.
set -euo pipefail
umask 022
test -f /.dockerenv && test "$(uname -m)" = aarch64 && test "$(id -u)" = 0 || exit 2
test "$(wc -l </proc/net/route)" = 1
test ! -e /dev/dri && test -z "${DISPLAY:-}${WAYLAND_DISPLAY:-}${DBUS_SESSION_BUS_ADDRESS:-}" || exit 2
test -f /boot/Image && test -e /usr/bin/Hyprland && test -x /usr/bin/libreoffice || exit 2
test "$#" -le 1
case "${1:-}" in
    "") root=/tmp/fw-rootfs; image=/tmp/fw-guest.raw ;;
    --worker)
        test -x /usr/lib/chromium/chromium && test -x /usr/bin/ffmpeg || exit 2
        root=/tmp/fw-workerfs
        image=/tmp/fw-worker.raw
        ;;
    *) exit 2 ;;
esac
test ! -e "$root" && test ! -e "$image" || exit 2
mkdir -m755 "$root"
mkdir -m755 "$root"/{boot,dev,home,mnt,opt,proc,run,srv,sys,tmp,root,var}
mkdir -m755 "$root"/opt/footwork "$root"/var/{cache,lib,log,spool,tmp}
chmod 0700 "$root/root"
chmod 1777 "$root/tmp" "$root/var/tmp"
tar -C / --exclude=etc/resolv.conf --exclude=etc/hosts --exclude=etc/hostname \
    --exclude=etc/machine-id --exclude=etc/pacman.d/gnupg --exclude=etc/ssh \
    --exclude=etc/shadow --exclude=etc/gshadow --exclude=etc/shadow- --exclude=etc/gshadow- \
    --exclude=etc/credstore --exclude=etc/credstore.encrypted \
    -cf - bin sbin lib usr etc var/lib/pacman/local | tar -C "$root" -xf -
# Locked accounts, no inherited passwords or machine identity.
awk -F : '{print $1":!:1::::::"}' "$root/etc/passwd" >"$root/etc/shadow"
awk -F : '{print $1":!::"$4}' "$root/etc/group" >"$root/etc/gshadow"
chmod 0600 "$root/etc/shadow" "$root/etc/gshadow"
useradd --root "$root" --no-log-init -u 1000 -m -U -G seat,video,render,input -s /bin/bash qualifier
chmod 0700 "$root/home/qualifier"
echo fw-private-guest >"$root/etc/hostname"
echo '127.0.0.1 localhost fw-private-guest' >"$root/etc/hosts"
: >"$root/etc/machine-id"
d="$root/etc/systemd/system"
mkdir -p "$d/seatd.service.d" "$root/etc/modules-load.d"
echo virtio_gpu >"$root/etc/modules-load.d/virtio.conf"
cat >"$d/seatd.service.d/virtual-display.conf" <<'UNIT'
[Service]
Environment=SEATD_VTBOUND=0
UNIT
cat >"$d/opt-footwork.mount" <<'UNIT'
[Unit]
Description=Read-only Footwork revision
[Mount]
What=/dev/vdb
Where=/opt/footwork
Type=ext4
Options=ro,nodev,nosuid
UNIT
cat >"$d/footwork-check.target" <<'UNIT'
[Unit]
Description=Bounded disposable desktop qualification
Requires=basic.target
Wants=footwork-check.service
After=basic.target
UNIT
cat >"$d/footwork-check.service" <<'UNIT'
[Unit]
Description=Run one isolated Footwork qualification as a desktop user
Requires=opt-footwork.mount
Wants=seatd.service systemd-logind.service dbus.service systemd-user-sessions.service
After=opt-footwork.mount seatd.service systemd-logind.service dbus.service systemd-user-sessions.service
SuccessAction=poweroff
FailureAction=poweroff
[Service]
Type=oneshot
User=qualifier
PAMName=login
WorkingDirectory=/home/qualifier
Environment=XDG_SESSION_TYPE=wayland
Environment=LIBSEAT_BACKEND=seatd
Environment=PYTHONPATH=/opt/footwork/python:/opt/footwork
Environment=JEVDUAL_PURE_PY=1
Environment=LANG=C.UTF-8
UMask=0077
StandardInput=null
StandardOutput=tty
StandardError=journal
TTYPath=/dev/hvc0
NoNewPrivileges=yes
ExecStart=/usr/bin/python -B /opt/footwork/scripts/linux/arm_vm/probe.py
TimeoutStartSec=450
TimeoutStopSec=15
UNIT
if [ "${1:-}" = --worker ]; then
    mkdir -m755 "$root/exchange" "$d/footwork-check.service.d"
    cat >"$d/exchange.mount" <<'UNIT'
[Unit]
Description=One private worker exchange
[Mount]
What=fw_exchange
Where=/exchange
Type=virtiofs
Options=rw,nodev,nosuid,noexec
UNIT
    cat >"$d/footwork-check.service.d/worker.conf" <<'UNIT'
[Unit]
Requires=exchange.mount
After=exchange.mount
[Service]
ExecStart=
ExecStart=/usr/bin/python -B /opt/footwork/scripts/linux/arm_vm/worker.py
UNIT
fi
truncate -s 5G "$image"
mke2fs -q -t ext4 -m0 -d "$root" -F "$image"
e2fsck -fn "$image" | tail -1
