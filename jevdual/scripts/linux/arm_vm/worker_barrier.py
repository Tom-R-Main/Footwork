"""Guest-only rendezvous inside the lifetime of a single-window recorder."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

from scripts.linux.arm_vm.worker import EXCHANGE, ROOT
from scripts.linux.portable_browser import active_window, screen_bounds
from scripts.linux.portable_desktop import command, require


def marker(directory: Path, name: str, job_id: str):
    """Publish one complete marker in a new exchange, without replacing a peer."""
    tmp = directory / ("." + name)
    with tmp.open("xb") as stream:
        stream.write((job_id + "\n").encode("ascii"))
        stream.flush()
        os.fsync(stream.fileno())
    os.link(tmp, directory / name)
    tmp.unlink()


def marked(directory: Path, name: str, job_id: str) -> bool:
    from jevdual.artifacts import read_regular

    path = directory / name
    if not path.exists():
        return False
    require(read_regular(path, limit=128) == (job_id + "\n").encode("ascii"), "marker_mismatch")
    return True


def main():
    os.umask(0o077)
    job = os.environ["FOOTWORK_WORKER_JOB_ID"]
    pid, xid = map(int, sys.argv[1:])
    mode = (ROOT / "mode").read_text().strip()
    require(
        os.getuid() == 1000
        and mode in {"worker-harbor", "worker-folio"}
        and os.environ["FOOTWORK_WORKER_GUEST"] == mode
        and os.environ["XDG_SESSION_TYPE"] == "x11"
        and {node.name for node in Path("/sys/class/net").iterdir()} == {"lo"},
        "wrong_runtime",
    )

    def check():
        require(active_window(pid) == xid and len(command("wmctrl", "-lp").splitlines()) == 1, "owner")
        require(screen_bounds(xid)[0] == (0, 0, 1440, 960), "changed_window")
        # Require one live peer of this tool, started by the same worker. It must be
        # capturing this window in the job's artifact directory, with no audio.
        import psutil

        matches = [p for p in psutil.Process(os.getppid()).children() if p.name() == "ffmpeg"]
        require(len(matches) == 1, "recorder_count")
        argv = matches[0].cmdline()
        require(
            argv[argv.index("-window_id") + 1] == str(xid)
            and argv[argv.index("-i") + 1] == os.environ["DISPLAY"]
            and argv[-1] == str(Path(os.environ["FOOTWORK_WORKER_ARTIFACTS"]) / "recording.mp4")
            and "-an" in argv,
            "scope_changed",
        )
        return matches[0].pid, matches[0].create_time()

    peer = check()
    require(not (EXCHANGE / "release").exists(), "early_release")
    marker(EXCHANGE, "ready", job)
    end = time.monotonic() + 25
    while not marked(EXCHANGE, "release", job):
        require(time.monotonic() < end, "overlap_timeout")
        time.sleep(0.04)
    require(check() == peer, "recorder_changed")


if __name__ == "__main__":
    main()
