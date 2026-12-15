"""Isolated software-rendered Hyprland readiness probe. No host devices or user session."""

import json
import os
import platform
import re
import subprocess
import sys
import time
from contextlib import ExitStack
from pathlib import Path

from jevdual import linux_pointer

RUNTIME = Path("/run/fw")


def readiness(mode):
    if (
        not Path("/.dockerenv").is_file()
        or os.getuid() == 0
        or os.environ.get("XDG_RUNTIME_DIR") != str(RUNTIME)
        or RUNTIME.stat().st_uid != os.getuid()
        or any(os.environ.get(key) for key in ("DISPLAY", "WAYLAND_DISPLAY", "HYPRLAND_INSTANCE_SIGNATURE"))
        or len(Path("/proc/net/route").read_text().splitlines()) != 1
        or Path("/dev/dri").exists()
    ):
        raise ValueError("requires a dedicated unprivileged, offline container without a display or GPU")
    nested = mode in ("nested", "nested-gl")
    work = RUNTIME / mode
    work.mkdir(mode=0o700)
    server = work / "desktop.lua"
    server.write_text(
        "hl.config({debug={disable_logs=false,enable_stdout_logs=true}})\n"
        'hl.monitor({output="",mode="preferred",position="auto",scale=1})\n'
    )
    env = {**os.environ, "LIBGL_ALWAYS_SOFTWARE": "1", "XDG_SESSION_TYPE": "wayland"}
    packages = ["hyprland", "mesa", "aquamarine", "dbus"] + (["weston"] if nested else [])
    if mode == "sway":
        packages += ["sway", "wlroots0.20", "wayland-utils"]
    result = {
        "os": platform.freedesktop_os_release()["PRETTY_NAME"],
        "architecture": platform.machine(),
        "kernel": platform.release(),
        "packages": subprocess.check_output(["pacman", "-Q", *packages], text=True).splitlines(),
        "mode": mode,
        "status": "unassessed",
        "drm_device": False,
        "non_root": True,
    }

    with ExitStack() as stack:

        def start(label, *cmd, extra=None):
            stream = stack.enter_context((work / label).open("wb"))
            proc = subprocess.Popen(cmd, stdout=stream, stderr=stream, env=env | (extra or {}))

            def stop():
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=3)

            stack.callback(stop)
            return proc

        if mode == "sway":
            config = work / "sway.conf"
            config.write_text("xwayland disable\noutput * mode 1440x960\n")
            existing = set(RUNTIME.glob("wayland-*"))
            # Arch's executable asks for CAP_SYS_NICE. A user copy keeps the same binary
            # and omits the file capabilities. Never add privileges to this container.
            package = Path("/usr/bin/sway")
            ordinary = work / "sway-user"
            ordinary.write_bytes(package.read_bytes())
            ordinary.chmod(0o700)
            if ordinary.read_bytes() != package.read_bytes() or "security.capability" in os.listxattr(
                ordinary
            ):
                raise ValueError("ordinary Sway copy does not match the packaged binary")
            result["sway_copy_without_capabilities"] = True
            parent = start(
                "sway",
                str(ordinary),
                "--config",
                str(config),
                extra={
                    "WLR_BACKENDS": "headless",
                    "WLR_HEADLESS_OUTPUTS": "1",
                    "WLR_RENDERER": "pixman",
                    "WLR_LIBINPUT_NO_DEVICES": "1",
                },
            )
            deadline = time.monotonic() + 12
            sockets = []
            while time.monotonic() < deadline and parent.poll() is None:
                sockets = [p for p in RUNTIME.glob("wayland-*") if p not in existing and p.is_socket()]
                if sockets:
                    break
                time.sleep(0.1)
            if parent.poll() is not None or len(sockets) != 1:
                return {**result, "blocker": "parent_not_ready"}
            env["WAYLAND_DISPLAY"] = sockets[0].name
            info = subprocess.run(
                ["wayland-info"], env=env, capture_output=True, text=True, timeout=5, check=False
            )
            if info.returncode != 0:
                return {**result, "blocker": "parent_protocol_probe_failed"}
            match = re.search(r"interface:\s*'wl_compositor',\s*version:\s*(\d+)", info.stdout)
            result["parent_socket"] = True
            result["parent_compositor_version"] = int(match[1]) if match else None
            result["parent_dma_buf"] = "'zwp_linux_dmabuf_v1'" in info.stdout
            result["parent_output"] = "'wl_output'" in info.stdout

        if nested:
            parent = start(
                "weston",
                "weston",
                "--backend=headless",
                "--renderer=gl" if mode == "nested-gl" else "--renderer=pixman",
                "--socket=fw-parent",
                "--width=1440",
                "--height=960",
                "--idle-time=0",
                "--no-config",
            )
            deadline = time.monotonic() + 12
            while (
                time.monotonic() < deadline
                and parent.poll() is None
                and not (RUNTIME / "fw-parent").is_socket()
            ):
                time.sleep(0.1)
            if parent.poll() is not None or not (RUNTIME / "fw-parent").is_socket():
                return {**result, "blocker": "parent_not_ready"}
            result["parent_socket"] = True
            parent_log = (work / "weston").read_text(errors="replace").lower()
            result["parent_output_enabled"] = "output 'headless' enabled" in parent_log
            result["parent_llvmpipe"] = "llvmpipe" in parent_log
            env["WAYLAND_DISPLAY"] = "fw-parent"

        compositor = start("hyprland", "Hyprland", "--config", str(server))
        deadline = time.monotonic() + 18
        while time.monotonic() < deadline and compositor.poll() is None:
            for ipc in RUNTIME.glob("hypr/*/.socket.sock"):
                try:
                    monitors = linux_pointer.parse_hyprland_monitors(
                        linux_pointer.hyprland_ipc_query("j/monitors", socket_path=ipc)
                    )
                except (ValueError, OSError, linux_pointer.LinuxPointerUnavailable):
                    continue
                if monitors:
                    result.update(status="output_observed", displays=[list(m.bounds) for m in monitors])
                    return result
            time.sleep(0.1)
        result["exit_code"] = compositor.poll()
        result["blocker"] = "no_output" if compositor.poll() is None else "compositor_exited"
        log = (work / "hyprland").read_text(errors="replace").lower()
        # Record only fixed diagnostics. Do not export compositor logs, socket names or host ids.
        result["diagnostics"] = [
            marker
            for marker in (
                "cbackend::create() failed",
                "wayland backend cannot start: missing protocols",
                "cannot open backend: no allocator available",
                "invalid version for global wl_compositor",
                "no drm fd",
                "linux-dmabuf",
                "failed to create a backend",
                "no backend was able to open a seat",
                "could not open a drm fd",
                "failed to gather drm formats",
                "failed to find a suitable gpu",
                "no suitable drm node",
                "failed to get a drm fd",
                "failed to get a drm device",
                "failed to get a render node",
                "zwp_linux_dmabuf_v1",
                "dmabuf",
                "failed to open a seat",
                "no drm",
                "couldn't create a backend",
                "no render node",
                "failed to create renderer",
                "failed to initialize egl",
                "drm backend",
                "failed to start backend",
                "couldn't create the aquamarine backend",
                "no suitable backend",
            )
            if marker in log
        ]
    return result


if __name__ == "__main__":
    if sys.argv[1:] not in (["direct"], ["nested"], ["nested-gl"], ["sway"]):
        raise ValueError("select direct, nested, nested-gl or sway")
    print(json.dumps(readiness(sys.argv[1]), indent=2))
