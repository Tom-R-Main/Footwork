#!/bin/sh
# Run inside a fresh, network-detached, unmounted, non-root Docker guest only.
# See jevdual/docs/experiments/portable-linux-portal-v1.md.
set -eu
test -f /.dockerenv && test "$(id -u)" != 0 || exit 2
test -z "${DISPLAY-}${WAYLAND_DISPLAY-}${DBUS_SESSION_BUS_ADDRESS-}" || exit 2
test "$(wc -l </proc/net/route)" = 1 || exit 2
test ! -e /dev/dri || exit 2
case "${1-}" in gnome|kde) ;; *) exit 2 ;; esac
stack="$1"
rev="${2:-unknown}"
shift 2 || exit 2
extra=""
for arg in "$@"; do
    case "$arg" in
        --start-pipewire|--stop-before-start)
            extra="$extra $arg"
            ;;
        *)
            exit 2
            ;;
    esac
done
umask 077
ulimit -c 0
home=$(mktemp -d /tmp/footwork-portal.XXXXXXXX)
trap 'rm -rf -- "$home"' EXIT
mkdir -m 700 "$home/runtime"
cd "$home"
env -i HOME="$home" XDG_RUNTIME_DIR="$home/runtime" \
    LANG=C.UTF-8 PATH=/opt/runtime/bin:/usr/bin:/bin \
    PYTHONFAULTHANDLER=1 PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH=/opt/footwork/python JEVDUAL_PURE_PY=1 \
    timeout 90s dbus-run-session -- \
    python /opt/footwork/scripts/linux/portable_portal.py \
    --stack "$stack" --revision "$rev" $extra --output "$home/receipt.json" \
    >"$home/startup.log" 2>&1
cat "$home/receipt.json"
