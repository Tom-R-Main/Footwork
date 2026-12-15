"""Sample the disposable guest while a single recording runs (no host mounts).

Use as a wrapper for portable_browser.sh. Counters are diagnostic only. No
process identities, command lines or browser data are persisted.
"""

import json
import math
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


class QuietHostTimeout(TimeoutError):
    """Raised before a block/run starts when host/guest load does not settle in time."""

    def __init__(self, telemetry: dict[str, object]) -> None:
        self.telemetry = telemetry
        super().__init__(
            f"quiet_host_timeout: waited {telemetry['waited_s']:.2f}s "
            f"(last_load1={telemetry['last_load1']}, max_load1={telemetry['max_load1']})"
        )


def _parse_loadavg_text(text: str) -> tuple[float, float, float]:
    """Parse ``(load1, load5, load15)`` from ``/proc/loadavg`` or ``sysctl -n vm.loadavg``."""
    cleaned = text.strip().lstrip("{").rstrip("}").strip()
    parts = cleaned.split()
    if len(parts) < 3:
        raise ValueError(f"unparseable loadavg: {text!r}")
    values = (float(parts[0]), float(parts[1]), float(parts[2]))
    if not all(math.isfinite(v) and v >= 0.0 for v in values):
        raise ValueError(f"non-finite or negative loadavg: {values!r}")
    return values


def read_loadavg(path: Path | None = None) -> tuple[float, float, float]:
    """Return ``(load1, load5, load15)`` from ``/proc/loadavg``, ``os.getloadavg()``, or ``sysctl``."""
    target = path if path is not None else Path("/proc/loadavg")
    if target.exists():
        return _parse_loadavg_text(target.read_text(encoding="utf-8"))
    if path is not None:
        raise FileNotFoundError(path)
    try:
        load1, load5, load15 = os.getloadavg()
        values = (float(load1), float(load5), float(load15))
        if all(math.isfinite(v) and v >= 0.0 for v in values):
            return values
    except (AttributeError, OSError):
        pass
    out = subprocess.check_output(["sysctl", "-n", "vm.loadavg"], text=True, timeout=5)
    return _parse_loadavg_text(out)


def measure_wake_lateness_ms(
    *,
    samples: int = 12,
    interval_s: float = 0.008,
    sleep_fn=time.sleep,
    clock_ns=time.monotonic_ns,
) -> dict[str, float]:
    """Short pre-block idle timer probe returning nearest-rank ``p95_ms`` and ``max_ms``."""
    if samples < 1 or not math.isfinite(interval_s) or interval_s <= 0:
        raise ValueError("samples must be >= 1 and interval_s must be finite and positive")
    interval_ns = round(interval_s * 1e9)
    lateness_ms: list[float] = []
    for _ in range(samples):
        before = clock_ns()
        sleep_fn(interval_s)
        after = clock_ns()
        lateness_ms.append(max(0.0, (after - before - interval_ns) / 1e6))
    ordered = sorted(lateness_ms)
    idx = min(len(ordered) - 1, max(0, math.ceil(0.95 * len(ordered)) - 1))
    return {"p95_ms": ordered[idx], "max_ms": ordered[-1]}


def wait_for_quiet_host(
    *,
    max_load1: float = 12.0,
    require_load5_nonrising: bool = False,
    max_wake_late_p95_ms: float | None = None,
    timeout_s: float = 120.0,
    poll_interval_s: float = 1.0,
    read_load=None,
    probe_wake_p95_ms=None,
    clock=time.monotonic,
    sleep=time.sleep,
) -> dict[str, object]:
    """Opt-in pre-block wait gate: wait for quiet host/guest load BEFORE starting a block/run.

    Never drops or replaces started attempts: callers invoke this only before launching a block or
    run, and retain every attempt once started. Raises ``QuietHostTimeout`` with observed telemetry
    if conditions are not met before ``timeout_s``.
    """
    if not math.isfinite(max_load1) or max_load1 <= 0:
        raise ValueError("max_load1 must be finite and positive")
    if not math.isfinite(timeout_s) or timeout_s < 0:
        raise ValueError("timeout_s must be finite and non-negative")
    if not math.isfinite(poll_interval_s) or poll_interval_s <= 0:
        raise ValueError("poll_interval_s must be finite and positive")
    if max_wake_late_p95_ms is not None and (not math.isfinite(max_wake_late_p95_ms) or max_wake_late_p95_ms <= 0):
        raise ValueError("max_wake_late_p95_ms must be finite and positive")

    load_reader = read_load or read_loadavg
    wake_probe = probe_wake_p95_ms or (lambda: measure_wake_lateness_ms()["p95_ms"])

    started = clock()
    deadline = started + timeout_s
    polls = 0
    initial_load1: float | None = None
    initial_load5: float | None = None
    prev_load5: float | None = None
    min_load1 = math.inf
    max_observed_load1 = -math.inf
    last_wake_p95_ms: float | None = None

    while True:
        load1, load5, load15 = load_reader()
        polls += 1
        if initial_load1 is None:
            initial_load1 = load1
            initial_load5 = load5
        min_load1 = min(min_load1, load1)
        max_observed_load1 = max(max_observed_load1, load1)

        load_ok = load1 <= max_load1
        if load_ok and require_load5_nonrising:
            load_ok = (load1 <= load5) if prev_load5 is None else (load5 <= prev_load5 + 1e-9)
        prev_load5 = load5

        wake_ok = True
        if load_ok and max_wake_late_p95_ms is not None:
            last_wake_p95_ms = float(wake_probe())
            wake_ok = last_wake_p95_ms <= max_wake_late_p95_ms

        now = clock()
        telemetry: dict[str, object] = {
            "ready": bool(load_ok and wake_ok),
            "timed_out": False,
            "waited_s": max(0.0, now - started),
            "polls": polls,
            "max_load1": max_load1,
            "require_load5_nonrising": require_load5_nonrising,
            "max_wake_late_p95_ms": max_wake_late_p95_ms,
            "timeout_s": timeout_s,
            "initial_load1": initial_load1,
            "initial_load5": initial_load5,
            "last_load1": load1,
            "last_load5": load5,
            "last_load15": load15,
            "min_load1": min_load1,
            "max_observed_load1": max_observed_load1,
            "last_wake_late_p95_ms": last_wake_p95_ms,
        }
        if load_ok and wake_ok:
            return telemetry
        if now >= deadline:
            telemetry["timed_out"] = True
            raise QuietHostTimeout(telemetry)
        sleep(min(poll_interval_s, max(0.0, deadline - now)))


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


def _parse_quiet_flags(args: list[str]) -> tuple[dict[str, object] | None, list[str], bool]:
    """Parse optional pre-run quiet-host wait flags without affecting default 4-arg calls."""
    enabled = False
    quiet_only = False
    max_load1 = 12.0
    timeout_s = 120.0
    poll_interval_s = 1.0
    max_wake_p95_ms: float | None = None
    require_load5_nonrising = False
    rest: list[str] = []
    idx = 0
    while idx < len(args):
        arg = args[idx]
        if arg == "--wait-quiet":
            enabled = True
        elif arg == "--wait-quiet-only":
            enabled = True
            quiet_only = True
        elif arg == "--wait-quiet-load5-nonrising":
            enabled = True
            require_load5_nonrising = True
        elif arg in (
            "--wait-quiet-max-load1",
            "--wait-quiet-timeout-s",
            "--wait-quiet-max-wake-p95-ms",
            "--wait-quiet-poll-s",
        ):
            if idx + 1 >= len(args):
                raise ValueError(f"missing value for {arg}")
            enabled = True
            idx += 1
            val = float(args[idx])
            if arg == "--wait-quiet-max-load1":
                max_load1 = val
            elif arg == "--wait-quiet-timeout-s":
                timeout_s = val
            elif arg == "--wait-quiet-max-wake-p95-ms":
                max_wake_p95_ms = val
            else:
                poll_interval_s = val
        else:
            rest.append(arg)
        idx += 1
    if not enabled:
        return None, rest, False
    return {
        "max_load1": max_load1,
        "require_load5_nonrising": require_load5_nonrising,
        "max_wake_late_p95_ms": max_wake_p95_ms,
        "timeout_s": timeout_s,
        "poll_interval_s": poll_interval_s,
    }, rest, quiet_only


def main(args):
    try:
        quiet_cfg, positional, quiet_only = _parse_quiet_flags(list(args))
    except ValueError:
        return 2
    if quiet_only:
        if positional or quiet_cfg is None:
            return 2
        try:
            quiet_telemetry = wait_for_quiet_host(**quiet_cfg)
        except ValueError:
            return 2
        except QuietHostTimeout as exc:
            print(json.dumps(exc.telemetry, sort_keys=True), file=sys.stderr)
            return 3
        print(json.dumps(quiet_telemetry, sort_keys=True))
        return 0
    if os.getuid() == 0 or not Path("/.dockerenv").exists() or len(positional) != 4:
        return 2
    os.umask(0o077)
    quiet_telemetry = None
    if quiet_cfg is not None:
        try:
            quiet_telemetry = wait_for_quiet_host(**quiet_cfg)
        except ValueError:
            return 2
        except QuietHostTimeout:
            return 3
    output, mode, revision, chrome = positional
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
        payload = {"hz": os.sysconf("SC_CLK_TCK"), "period_ns": PERIOD_NS, "samples": readings,
                   "cpu_max": (GROUP / "cpu.max").read_text().strip(),
                   "cpus": sorted(os.sched_getaffinity(0))}
        if quiet_telemetry is not None:
            payload["quiet_host_gate"] = quiet_telemetry
        json.dump(payload, stream)
    return proc.returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
