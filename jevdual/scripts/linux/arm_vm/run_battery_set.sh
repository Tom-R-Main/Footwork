#!/bin/bash
# One sequential, fixed-revision batch. Each cell is a new guest. Do not resume or pool attempts.
set -euo pipefail
umask 077
refuse() { echo "desktop batch: $1" >&2; exit 2; }
[[ $# == 2 && $1 == --execute-batch ]] || refuse "expected --execute-batch WHEEL"
wheel=$2
here=$(cd "$(dirname "$0")" && pwd -P)
repo=$(git -C "$here" rev-parse --show-toplevel)
root=$(pwd -P)
[[ $(uname -s) == Darwin && $(uname -m) == arm64 && $UID != 0 ]] || refuse "Apple Silicon user required"
[[ $(stat -f '%u:%Lp' "$root") == "$UID:700" ]] || refuse "private working directory required"
[[ $wheel == /*.whl && -f $wheel && ! -L $wheel && -O $wheel ]] || refuse "absolute private wheel required"
sha=$(git -C "$repo" rev-parse HEAD)
prefix=${sha:0:8}
summary="$root/summary-$prefix"
fresh_source() {
    [[ $(git -C "$repo" rev-parse HEAD) == "$sha" ]] || refuse "revision changed"
    git -C "$repo" diff --quiet "$sha" -- jevdual/scripts/linux jevdual/evals/film_battery jevdual/python/jevdual ||
        refuse "uncommitted sources"
}
fresh_source
for prior in "$prefix"-desk-*; do
    [[ ! -e "$prior" && ! -L "$prior" ]] || refuse "existing attempt"
done
mkdir -m700 "$summary"
for route in visible_filter panel_filter multi_field multiline_document drag_card nested_menu \
    map_exploration export_file switch_apps recover_recording; do
    for layout in harbor folio; do
        fresh_source
        label="$layout-${route//_/-}"
        rc=0
        bash "$here/run_battery.sh" --execute-guest "$layout" "$route" "$wheel" \
            >"$summary/$label.json" 2>"$summary/$label.log" || rc=$?
        printf '%s %s %s\n' "$(date -u +%T)" "$label" "$rc" | tee -a "$summary/outcomes"
        # A guest launch failure with no verdict needs investigation before the next boot.
        [[ -s "$summary/$label.json" ]] || refuse "missing host result"
    done
done
fresh_source
cd "$repo/jevdual"
exec uv run --no-sync python -m scripts.linux.arm_vm.battery_batch --revision "$sha" "$root"
