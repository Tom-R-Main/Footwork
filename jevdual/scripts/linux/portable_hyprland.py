"""Isolated software-rendered Hyprland readiness probe. No host devices or user session."""

import json
import os
import platform
import subprocess
import sys
import time
from contextlib import ExitStack
from pathlib import Path

from jevdual import linux_pointer

RUNTIME = Path("/run/fw")


def readiness(nested):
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
    mode = "nested" if nested else "direct"
    work = RUNTIME / mode
    work.mkdir(mode=0o700)
    server = work / "desktop.lua"
    server.write_text('hl.monitor({output="",mode="preferred",position="auto",scale=1})\n')
    env = {**os.environ, "LIBGL_ALWAYS_SOFTWARE": "1", "XDG_SESSION_TYPE": "wayland"}
    packages = ["hyprland", "mesa", "aquamarine", "dbus"] + (["weston"] if nested else [])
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

        def start(label, *cmd):
            stream = stack.enter_context((work / label).open("wb"))
            proc = subprocess.Popen(cmd, stdout=stream, stderr=stream, env=env)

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

        if nested:
            parent = start(
                "weston",
                "weston",
                "--backend=headless",
                "--renderer=pixman",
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
                "failed to create a backend",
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
    if sys.argv[1:] not in (["direct"], ["nested"]):
        raise ValueError("select direct or nested")
    print(json.dumps(readiness(sys.argv[1] == "nested"), indent=2))
