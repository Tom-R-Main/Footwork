#!/bin/bash
# Qualify the two disposable worker guests. Run from the private staging directory.
set -euo pipefail
umask 077

refuse() { echo "worker-pair: $1" >&2; exit 2; }
[[ $# == 3 && $1 == --execute-pair ]] || refuse "expected --execute-pair BUILDER_ID WHEEL"
box=$2
wheel=$3
[[ $box =~ ^[0-9a-f]{64}$ ]] || refuse "expected a full builder ID"
[[ $(uname -s) == Darwin && $(uname -m) == arm64 && $UID != 0 ]] || refuse "Apple Silicon user required"
root=$(pwd -P)
[[ $(stat -f '%u:%Lp' "$root") == "$UID:700" ]] || refuse "private working directory required"
here=$(cd "$(dirname "$0")" && pwd -P)
repo=$(git -C "$here" rev-parse --show-toplevel)
rev=$(git -C "$repo" rev-parse HEAD)
git -C "$repo" diff --quiet HEAD -- jevdual/python jevdual/scripts/linux jevdual/evals ||
    refuse "commit host and guest changes before comparing them"
stem=${rev:0:8}
for name in "$stem"-{worker-harbor,worker-folio,pool,report.json}; do
    [[ ! -e $name && ! -L $name ]] || refuse "existing run path"
done
for file in Image worker.raw launch-worker "$wheel"; do
    [[ -f "$file" && ! -L "$file" && -O "$file" ]] || refuse "missing or untrusted input"
done
[[ -x launch-worker ]] || refuse "missing launcher"
codesign -v launch-worker
digest=$(shasum -a 256 "$wheel" | cut -d' ' -f1)
pin=$(git -C "$repo" show "$rev:jevdual/results/cua-linux-arm64-build-20261214/verification.json" |
    python3 -c 'import json,sys; print(json.load(sys.stdin)["wheel_sha256"])')
[[ "$digest" == "$pin" ]] || refuse "unverified CUA wheel"
safety='{{len .Mounts}} {{len .NetworkSettings.Networks}} {{.HostConfig.Privileged}} {{len .HostConfig.Devices}} {{.HostConfig.PidMode}}:{{.HostConfig.IpcMode}}'
[[ $(docker inspect --format "$safety" "$box") == '0 0 false 0 :private' ]] ||
    refuse "expected an offline unmounted private builder"

stage() (
    mode=worker-$1
    run=$stem-$mode
    mkdir -m700 "$run"
    cp -c Image "$run/Image"
    cp -c worker.raw "$run/guest.raw"
    dir="/tmp/fw-$run"
    docker exec "$box" mkdir -m755 "$dir"
    git -C "$repo" archive "$rev:jevdual" python/jevdual scripts/linux evals/film_battery evals/__init__.py |
        docker exec -i "$box" tar x -C "$dir"
    docker cp "$wheel" "$box:$dir/driver.whl"
    docker exec "$box" sh -ec '
        cd "$1"
        printf "%s  driver.whl\n" "$2" | sha256sum -c -
        python -m zipfile -e driver.whl python
        rm driver.whl
        chmod 755 python/cua_driver/bin/*
        chmod -R a+rX python/cua_driver*
        test -s python/cua_driver/libcua_driver_sdk.so
        printf "%s\n" "$3" >revision
        printf "%s\n" "$4" >mode
        truncate -s 192M "$1.raw"
        mke2fs -q -t ext4 -F -d "$1" "$1.raw"
    ' sh "$dir" "$digest" "$rev" "$mode"
    docker exec "$box" zstd -c -2 -q "$dir.raw" | zstd -d --sparse -q -o "$run/source.raw"
    chmod 600 "$run/Image" "$run/guest.raw" "$run/source.raw"
)
boot() (
    cd "$stem-worker-$1"
    exec ../launch-worker --worker >boot.log 2>&1
)

stage harbor
stage folio
boot harbor & harbor=$!
boot folio & folio=$!
# A refused host check must still let both finite, independent launchers finish.
status=0
(
    cd "$repo/jevdual"
    uv run --no-sync python -m scripts.linux.arm_vm.worker_host --execute-pair \
        --root "$root" --revision "$rev"
) | tee "$stem-report.json" || status=1
wait "$harbor" || status=1
wait "$folio" || status=1
exit "$status"
