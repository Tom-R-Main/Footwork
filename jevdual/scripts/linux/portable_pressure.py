"""Sample the disposable guest while a single recording runs (no host mounts).

Use as a wrapper for portable_browser.sh. Counters are diagnostic only. No
process identities, command lines or browser data are persisted.
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

GROUP = Path("/sys/fs/cgroup")
PERIOD_NS = 200_000_000


GROUPS = {"chrome": "browser", "capture-helper": "recorder", "capture-mcp": "recorder",
          "ffmpeg": "recorder", "python": "python", "python3": "python",
          "Xvfb": "desktop", "openbox": "desktop", "dbus-daemon": "desktop",
          "at-spi-bus-laun": "desktop", "at-spi2-registr": "desktop"}


def sample(previous, totals):
    start = time.monotonic_ns()
    values = {k: int(n) for k, n in (s.split() for s in (GROUP / "cpu.stat").read_text().splitlines())}
    pressure = {line.split()[0]: int(line.split("total=")[1])
                for line in (GROUP / "cpu.pressure").read_text().splitlines()}
    cpu = Path("/proc/stat").read_text().splitlines()[0].split()
    current = {}
    for pid in (GROUP / "cgroup.procs").read_text().splitlines():
        try:
            stat = Path(f"/proc/{pid}/stat").read_text()
            group = GROUPS.get(stat.partition("(")[2].rpartition(")")[0])
            if group:
                fields = stat.rpartition(")")[2].split()
                key = (pid, fields[19], group)
                current[key] = (int(fields[11]), int(fields[12]))
                if key in previous:
                    for i in range(2):
                        totals[group][i] += max(0, current[key][i] - previous[key][i])
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            continue
    previous.clear()
    previous.update(current)
    load, _, _, queue, _ = Path("/proc/loadavg").read_text().split()
    return [start, values["usage_usec"], values["throttled_usec"], values["nr_throttled"],
            pressure["some"], pressure["full"], int(cpu[8]), {k: v.copy() for k, v in totals.items()},
            time.monotonic_ns() - start, float(load), int(queue.split("/")[0]),
            int((GROUP / "memory.current").read_text()), int((GROUP / "memory.peak").read_text())]


def main(args):
    if os.getuid() == 0 or not Path("/.dockerenv").exists() or len(args) != 4:
        return 2
    os.umask(0o077)
    output, mode, revision, chrome = args
    prev, totals = {}, {k: [0, 0] for k in sorted(set(GROUPS.values()))}
    before = sample(prev, totals)
    readings = [before]
    deadline = before[0] + PERIOD_NS
    with open(output, "x", encoding="utf-8") as stream:
        with subprocess.Popen(["sh", "/opt/footwork/scripts/linux/portable_browser.sh",
                               mode, revision, chrome, "--measure-phases"]) as proc:
            while proc.poll() is None:
                time.sleep(max(0, deadline - time.monotonic_ns()) / 1e9)
                readings.append(sample(prev, totals))
                deadline += PERIOD_NS
                if deadline <= readings[-1][0]:
                    deadline = readings[-1][0] + PERIOD_NS
        json.dump({"hz": os.sysconf("SC_CLK_TCK"), "period_ns": PERIOD_NS, "samples": readings,
                   "cpu_max": (GROUP / "cpu.max").read_text().strip(),
                   "cpus": sorted(os.sched_getaffinity(0))}, stream)
    return proc.returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
