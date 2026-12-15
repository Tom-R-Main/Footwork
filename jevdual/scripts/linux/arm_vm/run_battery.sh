#!/bin/bash
# Stage one immutable source disk and boot one isolated development attempt.
set -euo pipefail
umask 077
refuse() { echo "desktop battery: $1" >&2; exit 2; }
[[ $# == 4 && $1 == --execute-guest ]] || refuse "expected --execute-guest APP SCENARIO WHEEL"
app=$2
scenario=$3
wheel=$4
case "$app" in harbor|folio) ;; *) refuse "unknown app";; esac
case "$scenario" in
    visible_filter|panel_filter|multi_field|multiline_document|drag_card|nested_menu|map_exploration|export_file|switch_apps|recover_recording) ;;
    *) refuse "unknown scenario";;
esac
[[ $(uname -s) == Darwin && $(uname -m) == arm64 && $UID != 0 ]] || refuse "Apple Silicon user required"
root=$(pwd -P)
[[ $(stat -f '%u:%Lp' "$root") == "$UID:700" ]] || refuse "private working directory required"
here=$(cd "$(dirname "$0")" && pwd -P)
repo=$(git -C "$here" rev-parse --show-toplevel)
rev=$(git -C "$repo" rev-parse HEAD)
mode="desk-$app-${scenario//_/-}"
run="${rev:0:8}-$mode"
[[ ! -e $run && ! -L $run ]] || refuse "existing attempt"
for file in Image worker.raw launch-battery "$wheel"; do
    [[ -f "$file" && ! -L "$file" && -O "$file" ]] || refuse "missing or untrusted input"
done
[[ -x launch-battery && $wheel == /*.whl ]] || refuse "need launcher and absolute wheel path"
codesign -v launch-battery
# This series uses a different kernel from the first (single-vCPU) batch.
kernel=4789bdd6b4ef934b5ece2d828b3b682dca74da399aabdbffa0b726a68bec3c52
[[ $(shasum -a 256 Image | cut -d' ' -f1) == "$kernel" ]] || refuse "unexpected battery kernel"
pin=$(git -C "$repo" show "$rev:jevdual/results/cua-linux-arm64-build-20261214/verification.json" |
    python3 -c 'import json,sys; print(json.load(sys.stdin)["wheel_sha256"])')
[[ $(shasum -a 256 "$wheel" | cut -d' ' -f1) == "$pin" ]] || refuse "unverified wheel"
image=sha256:75c7ca141ca386c9cd08ee381aa54292e60141be381e90105b545a4a2d181fd6
mkdir -m700 "$run"
cp -c Image "$run/Image"
cp -c worker.raw "$run/guest.raw"
git -C "$repo" archive --format=tar --add-file="$wheel" "$rev:jevdual" \
    python/jevdual scripts/linux evals/__init__.py evals/film_battery |
    docker run --rm -i --pull=never --network none --read-only --security-opt no-new-privileges \
        --cap-drop ALL --pids-limit 32 --memory 1g --memory-swap 1g --cpus 1 --user 1000:1000 \
        --tmpfs /build:rw,nosuid,nodev,noexec,size=512m,uid=1000,gid=1000,mode=0700 \
        --entrypoint /bin/bash "$image" -ec '
            cd /build
            mkdir -m755 tree
            cd tree
            tar xf -
            files=(*.whl)
            test "${#files[@]}" = 1
            printf "%s  %s\n" "$1" "${files[0]}" | sha256sum -c - >&2
            bsdtar -xf "${files[0]}" -C python
            rm -- "${files[0]}"
            test -s python/cua_driver/bin/cua-driver
            chmod 0755 python/cua_driver/bin/cua-driver
            test "$(stat -c %a python/cua_driver/bin/cua-driver)" = 755
            test -s python/cua_driver/libcua_driver_sdk.so
            printf "%s\n" "$2" >revision
            printf "%s\n" "$3" >mode
            truncate -s 192M /build/source.raw
            mke2fs -q -t ext4 -F -d /build/tree /build/source.raw >&2
            zstd -c -2 -q /build/source.raw
        ' -- "$pin" "$rev" "$mode" | zstd -d --sparse -q -o "$run/source.raw"
chmod 600 "$run/Image" "$run/guest.raw" "$run/source.raw"
(cd "$run" && exec ../launch-battery --battery >boot.log 2>&1)
(cd "$repo/jevdual" && uv run --no-sync python -m scripts.linux.arm_vm.battery_evidence \
    --seal --revision "$rev" "$root/$run")
