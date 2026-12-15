#!/bin/sh
# Local stand-in. Never run a stage on an existing display or against a user desktop.
set -eu
test -f /.dockerenv && test "$(id -u)" != 0 || exit 2
test -z "${DISPLAY-}${WAYLAND_DISPLAY-}${DBUS_SESSION_BUS_ADDRESS-}" || exit 2
test "$(wc -l </proc/net/route)" = 1 || exit 2
umask 077
ulimit -c 0
home=$(mktemp -d /tmp/footwork-x11.worker-XXXXXXXX)
trap 'rm -rf -- "$home"' EXIT
mkdir "$home/runtime"
cd "$home"
env -i HOME="$home" XDG_RUNTIME_DIR="$home/runtime" XDG_SESSION_TYPE=x11 \
  LANG=C.UTF-8 PATH=/opt/runtime/bin:/usr/bin:/bin GDK_BACKEND=x11 NO_AT_BRIDGE=0 \
  PYTHONFAULTHANDLER=1 PYTHONDONTWRITEBYTECODE=1 \
  PYTHONPATH=/opt/footwork/python:/opt/footwork JEVDUAL_PURE_PY=1 \
  timeout 100s xvfb-run --auto-servernum --server-args="-screen 0 1440x960x24 -nolisten tcp -noreset" \
  dbus-run-session -- python /opt/footwork/scripts/linux/portable_worker.py "$1" \
  >"$home/startup.log" 2>&1 || {
    code=$?
    printf '{"qualified":false,"startup_exit":%s}\n' "$code"
    exit "$code"
  }
cat "$home/receipt.json"
