#!/bin/sh
# Build the source-pinned CUA wheel without installing tools on the host.
# Run from this checkout, with the registered Ubuntu base already present.
# Pass a new output directory. Only the wheel and bounded verification report leave the builder.
set -eu
test "$#" -eq 1 || { echo "usage: $0 new-output-directory" >&2; exit 2; }
umask 077
mkdir -- "$1"
out=$(cd "$1" && pwd)
root=$(git rev-parse --show-toplevel)
revision=5074681cddfd87d5b47b30032e82e4b4621c10ef
image=sha256:562111b88caa79c71391c0c4d3c2114a7d5c35915c20561fd893cb1e07929e6b
builder=$(docker create --platform linux/arm64 --memory=5g --memory-swap=5g --cpus=6 \
    --pids-limit 512 --security-opt no-new-privileges --env HTTP_PROXY= --env HTTPS_PROXY= \
    --env ALL_PROXY= --env http_proxy= --env https_proxy= --env all_proxy= \
    --entrypoint /bin/sleep "$image" 10800)
trap 'docker rm -f "$builder" >/dev/null' EXIT
trap 'exit 1' INT TERM HUP
test "$(docker inspect --format '{{len .Mounts}}' "$builder")" = 0
docker start "$builder" >/dev/null
git -C "$root" archive "$revision" -- jevdual/vendor/cua-driver jevdual/python/jevdual \
    | docker exec -i "$builder" sh -ec 'mkdir /build && cd /build && tar xf -'

docker exec -i -e DEBIAN_FRONTEND=noninteractive "$builder" sh -se <<'SETUP'
test "$(uname -m)" = aarch64
apt-get -qq -o Acquire::Retries=2 update
apt-get -o Acquire::Retries=2 install --no-install-recommends -qy ca-certificates curl \
    gcc g++ make pkg-config cmake libdbus-1-dev libx11-dev libxi-dev libxtst-dev \
    libxext-dev libwayland-dev libxkbcommon-dev libssl-dev python3-venv rustup
useradd -m wheelbuilder
chown -R wheelbuilder:wheelbuilder /build
apt-get clean
rm -rf /var/lib/apt/lists/*
SETUP

run_builder() {
    docker exec -i -u wheelbuilder -w /build/jevdual/vendor/cua-driver \
        -e FOOTWORK_CUA_BUILD_CACHE=/build/cache -e CARGO_TARGET_DIR=/build/cache/target \
        -e CARGO_NET_RETRY=4 "$builder" sh -se
}

run_builder <<'FETCH'
rustup toolchain install 1.97.1 --profile minimal --no-self-update
python3 -m venv /build/tools
/build/tools/bin/pip install -i https://pypi.org/simple --only-binary=:all: --no-cache-dir \
    --disable-pip-version-check hatchling==1.32.4 psutil==7.2.2
python3 - <<'PY'
import os
from pathlib import Path
import build_support as b

archive = Path("native-source.tar.gz")
b.verify(archive, b.SOURCE_SHA256)
source = Path(os.environ["FOOTWORK_CUA_BUILD_CACHE"]) / f"source-{b.SOURCE_SHA256[:12]}"
b.extract_source(archive, source)
PY
cd /build/cache/source-19ca3b1ccd7d/libs/cua-driver/rust
cargo +1.97.1 fetch --locked --target aarch64-unknown-linux-gnu
FETCH

docker network disconnect bridge "$builder"
test "$(docker inspect --format '{{len .NetworkSettings.Networks}}' "$builder")" = 0
run_builder <<'BUILD'
export CARGO_NET_OFFLINE=true
export CUA_DRIVER_GIT_SHA=$(python3 -c 'import build_support as b; print(b.SOURCE_COMMIT)')
# Prime the release cache with the same packages. The unmodified build hook
# independently checks the archive and invokes its normal locked Cargo command.
(cd /build/cache/source-19ca3b1ccd7d/libs/cua-driver/rust && \
    cargo +1.97.1 build --release --locked --jobs 6 -p cua-driver -p cua-driver-sdk)
mkdir /build/out
/build/tools/bin/python -m hatchling build -t wheel -d /build/out
BUILD

run_builder <<'VERIFY'
python3 -m venv /build/check
/build/check/bin/pip install --no-index --no-deps /build/out/*.whl
PYTHONPATH=/build/jevdual/python JEVDUAL_PURE_PY=1 /build/check/bin/python - <<'PY'
import hashlib
import importlib.metadata
import json
import math
import os
import platform
import sys
from pathlib import Path

import build_support as source
import cua_driver
from jevdual.drag import plan_path

wheel, = Path("/build/out").glob("*.whl")
dist = importlib.metadata.distribution("cua-driver")
assert dist.version == source.VERSION and not dist.requires
assert wheel.name.endswith("-py3-none-linux_aarch64.whl")
assert sys.platform == "linux" and platform.machine() == "aarch64" and sys.version_info[:2] == (3, 12)
assert not any(os.environ.get(k) for k in ("DISPLAY", "WAYLAND_DISPLAY", "DBUS_SESSION_BUS_ADDRESS"))
sdk = Path(cua_driver.__file__).with_name("libcua_driver_sdk.so")
for artifact in (sdk, cua_driver.get_binary_path()):
    with artifact.open("rb") as stream:
        header = stream.read(20)
    assert header[:6] == b"\x7fELF\x02\x01" and int.from_bytes(header[18:20], "little") == 183
with wheel.open("rb") as stream:
    wheel_sha256 = hashlib.file_digest(stream, "sha256").hexdigest()
report = {
    "source_commit": source.SOURCE_COMMIT,
    "source_sha256": source.SOURCE_SHA256,
    "version": dist.version,
    "python": platform.python_version(),
    "architecture": platform.machine(),
    "wheel": wheel.name,
    "wheel_sha256": wheel_sha256,
    "cases": [],
}
for reduced in (False, True):
    def plan():
        return plan_path((80.0, 80.0), (420.0, 260.0), seed="arm64-check", timing="DELIBERATE",
                         target=(380, 240, 80, 40), reduced_motion=reduced)

    first, second = plan(), plan()
    samples = first.samples
    assert first.provenance["planner_version"] == source.VERSION
    assert len(samples) > 1 and samples == second.samples
    assert all(math.isfinite(v) for s in samples for v in (s.x, s.y, s.t))
    assert samples[0].t >= 0 and all(a.t <= b.t for a, b in zip(samples, samples[1:]))
    assert (samples[-1].x, samples[-1].y) == (420.0, 260.0)
    report["cases"].append({"reduced_motion": reduced, "samples": len(samples),
                            "duration_s": samples[-1].t, "repeat_equal": True, "exact_end": True})
Path("/build/out/verification.json").write_text(json.dumps(report, indent=2) + "\n")
print(json.dumps(report))
PY
VERIFY

test "$(docker inspect --size --format '{{.SizeRw}}' "$builder")" -lt 12884901888
docker cp "$builder:/build/out/." "$out/"
