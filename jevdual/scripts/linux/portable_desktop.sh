#!/bin/sh
# Inside a new, network-detached, unmounted container only. See portable-linux-v1.md.
set -eu
test -f /.dockerenv && test "$(id -u)" != 0 || exit 2
test -z "${DISPLAY-}${WAYLAND_DISPLAY-}${DBUS_SESSION_BUS_ADDRESS-}" || exit 2
test "$(wc -l </proc/net/route)" = 1 || exit 2
case "$1" in writer|mousepad) ;; *) exit 2 ;; esac
umask 077
ulimit -c 0
home=$(mktemp -d /tmp/footwork-x11.XXXXXXXX)
trap 'rm -rf -- "$home"' EXIT
mkdir "$home/runtime"
cd "$home"
# Rebuild the environment. Only the new X server and new D-Bus session reach the app.
env -i HOME="$home" XDG_RUNTIME_DIR="$home/runtime" XDG_SESSION_TYPE=x11 \
    SAL_USE_VCLPLUGIN=gtk3 SAL_ACCESSIBILITY_ENABLED=1 GDK_BACKEND=x11 \
    LANG=C.UTF-8 PATH=/opt/runtime/bin:/usr/bin:/bin NO_AT_BRIDGE=0 \
    PYTHONFAULTHANDLER=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/opt/footwork/python JEVDUAL_PURE_PY=1 \
    timeout 150s xvfb-run --auto-servernum --server-args="-screen 0 1440x960x24 -nolisten tcp -noreset" \
    dbus-run-session -- python /opt/footwork/scripts/linux/portable_desktop.py "$1" "$2" \
    >"$home/startup.log" 2>&1 || {
        status=$?
        env -i HOME="$home" PATH=/opt/runtime/bin:/usr/bin:/bin PYTHONPATH=/opt/footwork/python \
            PYTHONDONTWRITEBYTECODE=1 JEVDUAL_PURE_PY=1 \
            python /opt/footwork/scripts/linux/portable_desktop.py --failure "$1" "$2" "$status"
        exit "$status"
    }
cat "$home/receipt.json"
