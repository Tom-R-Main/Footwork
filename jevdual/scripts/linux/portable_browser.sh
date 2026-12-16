#!/bin/sh
# Only for a new, ordinary-user, detached container. No existing display, bus or profile.
set -eu
test -f /.dockerenv && test "$(id -u)" != 0 || exit 2
test -z "${DISPLAY-}${WAYLAND_DISPLAY-}${DBUS_SESSION_BUS_ADDRESS-}" || exit 2
test "$(wc -l </proc/net/route)" = 1 || exit 2
case "$1" in
  cdp-filmed|cdp-control|motion|cua-filmed) runner=portable_browser.py ;;
  panel_filter|multi_field|panel_row|caption_check|journey_harbor|journey_folio) runner=portable_input.py ;;
  capture_probe|capture_harbor|capture_folio|capture_warm_harbor|capture_warm_folio|capture_paced_harbor|capture_paced_folio|capture_flow_harbor|capture_flow_folio|capture_pflow_harbor|capture_pflow_folio|capture_pmixed_harbor|capture_pmixed_folio|capture_pkeystroke_harbor|capture_pkeystroke_folio|capture_once_harbor|capture_once_folio|capture_filter_harbor|capture_filter_folio|capture_dwell_harbor|capture_dwell_folio) runner=portable_input.py ;;
  *) exit 2 ;;
esac
test -x "$3" || exit 2
measure_checks=0
measure_phases=0
measure_scene=0
if [ "$#" = 4 ] && [ "$4" = --measure-scene ] && [ "$1" = caption_check ]; then
  measure_scene=1
elif [ "$#" = 4 ] && [ "$4" = --compare-owners ] && [ "$1" = caption_check ]; then
  measure_scene=2
elif [ "$#" = 4 ] && [ "$4" = --measure-phases ]; then
  case "$1" in capture_flow_harbor|capture_flow_folio|capture_pflow_harbor|capture_pflow_folio|capture_pmixed_harbor|capture_pmixed_folio|capture_pkeystroke_harbor|capture_pkeystroke_folio) measure_phases=1 ;; *) exit 2 ;; esac
elif [ "$#" != 3 ]; then
  test "$#" = 4 && test "$4" = --measure-checks || exit 2
  case "$1" in capture_warm_harbor|capture_warm_folio|capture_paced_harbor|capture_paced_folio|capture_flow_harbor|capture_flow_folio|capture_pflow_harbor|capture_pflow_folio|capture_pmixed_harbor|capture_pmixed_folio|capture_pkeystroke_harbor|capture_pkeystroke_folio|capture_once_harbor|capture_once_folio) measure_checks=1 ;; *) exit 2 ;; esac
fi
umask 077
ulimit -c 0
home=$(mktemp -d /tmp/footwork-browser.XXXXXXXX)
trap 'rm -rf -- "$home"' EXIT
mkdir "$home/runtime"
cd "$home"
chrome=$3
mode=$1
set -- timeout 150s xvfb-run --auto-servernum --server-args="-screen 0 1440x960x24 -nolisten tcp -noreset" \
  dbus-run-session -- python "/opt/footwork/scripts/linux/$runner" "$1" "$2"
case "$mode" in
  capture_*) set -- python /opt/footwork/scripts/linux/portable_supervisor.py "$@" ;;
esac
env -i HOME="$home" XDG_RUNTIME_DIR="$home/runtime" XDG_SESSION_TYPE=x11 \
  LANG=C.UTF-8 PATH=/opt/runtime/bin:/usr/bin:/bin NO_AT_BRIDGE=0 GDK_BACKEND=x11 \
  FOOTWORK_CHROME_PROFILE="$home/chrome" FOOTWORK_CHROME_EXECUTABLE="$chrome" FOOTWORK_CHROME_OZONE=x11 \
  FOOTWORK_X11_MEASURE_SCENE="$measure_scene" \
  FOOTWORK_X11_PHASES="$measure_phases" FOOTWORK_X11_MEASURE_CHECKS="$measure_checks" PYTHONFAULTHANDLER=1 PYTHONDONTWRITEBYTECODE=1 \
  PYTHONPATH=/opt/footwork/python:/opt/footwork JEVDUAL_PURE_PY=1 \
  "$@" >"$home/startup.log" 2>&1 || {
    code=$?
    # Export no Chromium, AT-SPI, D-Bus, URL, user or Python diagnostic payload.
    printf '{"qualified":false,"startup_exit":%s}\n' "$code"
    exit "$code"
  }
cat "$home/receipt.json"
