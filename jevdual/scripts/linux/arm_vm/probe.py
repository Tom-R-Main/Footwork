"""A bounded, output-only development check on a disposable offline Linux VM."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import platform
import re
import socket
import stat
import subprocess
import time
from pathlib import Path

ROOT = Path("/opt/footwork")
CONFIG = """hl.config({debug={disable_logs=false,enable_stdout_logs=true}})
hl.monitor({output="",mode="preferred",position="auto",scale=1})
"""
DIAGNOSTICS = (
    "failed to open a seat",
    "no backend",
    "no render node",
    "no drm device",
    "failed to create a backend",
    "cbackend::create() failed",
    "no gpu",
    "egl_not_initialized",
    "egl_bad",
    "failed to create renderer",
    "failed to open drm",
    "no monitors",
    "failed to initialize",
    "failed to load",
    "permission denied",
    "llvmpipe",
    "software renderer",
    "libseat",
    "libinput",
    "no allocator",
    "dma-buf",
    "booted up",
    "parse error",
)


class Stop(Exception):
    pass


def require(value, reason):
    if not value:
        raise Stop(reason)


def check_interfaces(report, names):
    if names == {"lo"}:
        return
    report["loopback"] = "lo" in names
    counts = {}
    for name in names - {"lo"}:
        match = re.fullmatch(
            r"(dummy|bond|teql|tunl|sit|ip6tnl|ip_vti|ip6_vti|erspan|ip6erspan|"
            r"gre|ip6gre|gretap|ip6gretap|ifb|nlmon|can|vcan|bat|ham|hwsim|rmnet|eth)[0-9]+",
            name,
        )
        kind = match[1] if match else "unknown"
        counts[kind] = counts.get(kind, 0) + 1
    report["extra_devices"] = counts
    raise Stop("network_device")


def check_network(report, net=Path("/sys/class/net")):
    # A built-in bonding driver can expose a class control file beside the links.
    names = set()
    try:
        for entry in net.iterdir():
            if entry.name == "bonding_masters" and stat.S_ISREG(entry.lstat().st_mode):
                with os.fdopen(os.open(entry, os.O_RDONLY | os.O_NOFOLLOW), "rb") as stream:
                    require(stream.read(2) in (b"", b"\n"), "network_device")
                continue
            names.add(entry.name)
        check_interfaces(report, names)
        indexes = socket.if_nameindex()
        require(
            (net / "lo").is_dir() and len(indexes) == 1 and indexes[0][0] > 0 and indexes[0][1] == "lo",
            "network_device",
        )
    except OSError as exc:
        raise Stop("network_device") from exc


def check_isolation(report, *, worker=False):
    report["uid"] = os.getuid()
    kernel = platform.release()
    require(re.fullmatch(r"[a-zA-Z0-9.+_-]{1,90}", kernel), "kernel")
    report["kernel"] = kernel
    require(
        platform.machine() == "aarch64" and os.getuid() == 1000 and not Path("/.dockerenv").exists(),
        "wrong_guest",
    )
    check_network(report)
    require(
        Path("/sys/block/vda/ro").read_text().strip() == "0"
        and Path("/sys/block/vdb/ro").read_text().strip() == "1",
        "guest_drives",
    )
    mounts = [line.split() for line in Path("/proc/mounts").read_text().splitlines()]
    require(
        [row[:3] for row in mounts if row[2] in {"9p", "virtiofs", "nfs", "cifs"}]
        == ([["fw_exchange", "/exchange", "virtiofs"]] if worker else [])
        and (
            not worker
            or any(
                row[1] == "/exchange" and {"rw", "nodev", "nosuid", "noexec"}.issubset(row[3].split(","))
                for row in mounts
            )
        )
        and any(row[:3] == ["/dev/vdb", str(ROOT), "ext4"] and "ro" in row[3].split(",") for row in mounts),
        "guest_mounts",
    )
    require(
        not any(os.environ.get(k) for k in ("DISPLAY", "WAYLAND_DISPLAY", "HYPRLAND_INSTANCE_SIGNATURE")),
        "existing_session",
    )
    runtime = Path(os.environ.get("XDG_RUNTIME_DIR", "/"))
    require(
        runtime == Path("/run/user/1000")
        and runtime.stat().st_uid == os.getuid()
        and runtime.stat().st_mode & 0o777 == 0o700
        and not list(runtime.glob("wayland-*")),
        "runtime",
    )
    report["isolated"] = True
    report["boot_digest"] = hashlib.sha256(Path("/proc/sys/kernel/random/boot_id").read_bytes()).hexdigest()
    return runtime


def displays(report):
    deadline = time.monotonic() + 6
    while time.monotonic() < deadline:
        if list(Path("/dev/dri").glob("card*")) and Path("/run/seatd.sock").is_socket():
            break
        time.sleep(0.1)
    report.update(
        cards=len(list(Path("/dev/dri").glob("card*"))),
        render_nodes=len(list(Path("/dev/dri").glob("renderD*"))),
        seat=Path("/run/seatd.sock").is_socket(),
        drivers=sorted(
            {
                entry.resolve().name
                for entry in Path("/sys/class/drm").glob("card*/device/driver")
                if re.fullmatch("virtio_gpu|virtio-pci|simple-framebuffer", entry.resolve().name)
            }
        ),
    )
    report["connectors"] = [
        {
            "connected": (p / "status").read_text().strip() == "connected",
            "modes": [
                s for s in (p / "modes").read_text().splitlines() if re.fullmatch(r"[0-9]{2,5}x[0-9]{2,5}", s)
            ][:6],
        }
        for p in Path("/sys/class/drm").glob("card*-*")
        if (p / "status").exists()
    ]
    require(
        report["seat"] and report["cards"] and any(c["connected"] for c in report["connectors"]),
        "display_prerequisite",
    )


@contextlib.contextmanager
def desktop(report, runtime, *, fractional=False):
    from jevdual import linux_pointer

    config = runtime / "desktop.lua"
    config.write_text(CONFIG.replace("scale=1", "scale=1.25") if fractional else CONFIG)
    os.environ.update(
        XDG_SESSION_TYPE="wayland",
        XDG_CURRENT_DESKTOP="Hyprland",
        LIBGL_ALWAYS_SOFTWARE="1",
        GDK_BACKEND="wayland",
        NO_AT_BRIDGE="0",
    )
    output = runtime / "compositor.log"
    with output.open("xb") as log:
        proc = subprocess.Popen(
            ["Hyprland", "--config", str(config)],
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
    try:
        deadline = time.monotonic() + 18
        while time.monotonic() < deadline and proc.poll() is None:
            endpoints = list(runtime.glob("hypr/*/.socket.sock"))
            displays = [p for p in runtime.glob("wayland-*") if p.is_socket()]
            if len(endpoints) == len(displays) == 1:
                os.environ.update(
                    HYPRLAND_INSTANCE_SIGNATURE=endpoints[0].parent.name, WAYLAND_DISPLAY=displays[0].name
                )
                try:
                    mons = json.loads(linux_pointer.hyprland_ipc_query("j/monitors"))
                    if len(mons) == 1 and mons[0]["width"] > 0 and mons[0]["height"] > 0:
                        mon = mons[0]
                        report["monitor"] = {k: mon.get(k) for k in ("width", "height", "scale", "focused")}
                        require(
                            all(type(n) in (int, float, bool) for n in report["monitor"].values()),
                            "monitor_unavailable",
                        )
                        break
                except (ValueError, OSError, linux_pointer.LinuxPointerUnavailable):
                    pass
            time.sleep(0.1)
        else:
            raise Stop("compositor_exited" if proc.poll() is not None else "monitor_missing")
        yield
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=3)
                report["forced"] = True
        report["exit_code"] = proc.returncode
        text = output.read_bytes()[-262144:].decode(errors="replace").lower()
        report["diagnostics"] = [key for key in DIAGNOSTICS if key in text]


def main():
    report = {"schema": "footwork.arm-display/1", "status": "unassessed"}
    try:
        rev = (ROOT / "revision").read_text().strip()
        require(re.fullmatch("[0-9a-f]{40}", rev), "revision")
        report["commit"] = rev
        runtime = check_isolation(report)
        displays(report)
        mode = (ROOT / "mode").read_text().strip()
        with desktop(report, runtime, fractional=mode == "fractional"):
            if mode == "probe":
                report["status"] = "active_output"
            elif mode in {"writer", "inspect", "fractional"}:
                from scripts.linux.arm_vm import writer

                report["writer"] = {}
                if mode == "fractional":
                    require(report["monitor"]["scale"] == 1.25, "wrong_scale")
                if writer.run(
                    report["writer"], runtime, inspect_only=mode == "inspect", fractional=mode == "fractional"
                ):
                    report["status"] = "inspected" if mode == "inspect" else "native_writer_confirmed"
            else:
                raise Stop("unknown_mode")
        require(not report.get("forced"), "forced_exit")
    except Stop as exc:
        report.update(status="unassessed", reason=str(exc))
    except Exception as exc:  # noqa: BLE001 - never publish paths, subprocess output or identifiers
        report.update(status="unassessed", reason="unavailable", error_type=type(exc).__name__)
    print("FOOTWORK_ARM " + json.dumps(report, allow_nan=False, sort_keys=True), flush=True)


if __name__ == "__main__":
    main()
