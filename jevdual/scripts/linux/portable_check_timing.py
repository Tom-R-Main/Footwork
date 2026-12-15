"""Opt-in monotonic accounting for the foreground calls of the isolated X11 recorder."""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from itertools import pairwise

from jevdual import take_export as tx

from evals.film_take import require

NAME = "guard-stamps.json"
SCHEMA = "film-x11-guard-stamps/1"
PHASES = ("before_guard", "display", "binding", "catalog", "fixture", "scene", "window", "status")
MAX_CHECKS = 192


def _monotonic_ns():
    # Use the clock named by the Linux command ledger, including on simulation hosts.
    return time.clock_gettime_ns(time.CLOCK_MONOTONIC)


class Checks:
    """Time successful calls on one thread. The independent observer has no timing dependency."""

    def __init__(self, clock=_monotonic_ns):
        self.thread = threading.current_thread()
        self.clock = clock
        self.rows = []
        self.current = None

    def mark(self, name):
        if threading.current_thread() is not self.thread or self.current is None:
            return
        require(len(self.current) <= len(PHASES) and name == PHASES[len(self.current) - 1], "guard_phase_invalid")
        self.current.append(self.clock())

    def check(self, callback):
        require(threading.current_thread() is self.thread and self.current is None and len(self.rows) < MAX_CHECKS,
                "guard_scope_invalid")
        self.current = [self.clock()]
        try:
            callback()
            self.mark("status")
            require(len(self.current) == len(PHASES) + 1, "guard_phase_missing")
            self.rows.append(self.current)
        finally:
            self.current = None

    def publish(self, root):
        require(self.current is None and self.rows, "guard_phase_missing")
        payload = {"schema": SCHEMA, "clock": "CLOCK_MONOTONIC", "phases": list(PHASES), "timestamps": self.rows}
        fd = os.open(root / NAME, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, allow_nan=False, sort_keys=True)
            stream.write("\n")
        return _read(root)[1]


def _read(root):
    raw = tx._read(root / NAME, tx.MAX_SIDECAR, private=True)
    data = tx._json(raw, "guard_stamps")
    require(set(data) == {"schema", "clock", "phases", "timestamps"} and data["schema"] == SCHEMA
            and data["clock"] == "CLOCK_MONOTONIC" and data["phases"] == list(PHASES), "guard_schema_invalid")
    return data["timestamps"], hashlib.sha256(raw).hexdigest()


def _expected(commands, schedule):
    """Exact counts for the verified journey, including the two result reads."""
    require(schedule in ("command", "outer_and_command"), "wrong_guard_schedule")
    expected = {}
    action = 0
    for left, right in pairwise(commands):
        a, b = left["command"], right["command"]
        if a == "do":
            action += 1
        if a != "take begin" and not action:
            if (a, b) == ("look", "preflight"):
                # The first target is prepared before the recorder opens.
                expected[left["return_ns"], right["request_ns"]] = 0
            continue
        # Every in-take command goes through the same recorder wrapper.
        n = int(b in ("look", "preflight", "do"))
        read_result = a == "do" and action in (3, 9)
        # The first check follows the action. The second follows the settled
        # fixture, including a separate look when filter or save has a result.
        if a == "do":
            n += 1 if read_result else 2
        if a == "look" and b in ("look", "take end"):
            n += 1
        if schedule == "outer_and_command" and (b == "do" or (b == "look" and not read_result)):
            n += 1
        expected[left["return_ns"], right["request_ns"]] = n
        if b == "take end":
            break
    return expected


def project(root, digest, commands, *, schedule=None):
    """Use only complete calls between two commands, after verification of the warm schedule."""
    rows, actual = _read(root)
    require(actual == digest and isinstance(rows, list) and 0 < len(rows) <= MAX_CHECKS, "guard_digest_invalid")
    intervals = [(a["return_ns"], b["request_ns"]) for a, b in pairwise(commands)
                 if a["command"] in ("take begin", "look", "preflight", "do")
                 and b["command"] in ("look", "preflight", "do", "take end")]
    starts = [i for i, r in enumerate(commands) if r["command"] == "do"]
    require(len(starts) == 9, "guard_actions_invalid")
    first, last = commands[starts[0]]["return_ns"], commands[starts[-1]]["request_ns"]
    windows = [(a, b) for a, b in intervals if first <= a <= b <= last]
    totals = dict.fromkeys(PHASES, 0)
    counts = dict.fromkeys(windows, 0)
    all_counts = dict.fromkeys(intervals, 0)
    previous = 0
    peak = 0
    for row in rows:
        require(isinstance(row, list) and len(row) == len(PHASES) + 1
                and all(type(t) is int for t in row) and previous <= row[0] < row[-1]
                and all(a <= b for a, b in pairwise(row)), "guard_clock_invalid")
        previous = row[-1]
        joined = [(a, b) for a, b in intervals if a <= row[0] and row[-1] <= b]
        require(len(joined) == 1, "guard_outside_gap")
        all_counts[joined[0]] += 1
        if joined[0] not in counts:
            continue
        counts[joined[0]] += 1
        peak = max(peak, row[-1] - row[0])
        for phase, (a, b) in zip(PHASES, pairwise(row), strict=True):
            totals[phase] += b - a
    require(counts and all(counts.values()), "guard_coverage_missing")
    if schedule is not None:
        require(all_counts == _expected(commands, schedule), "guard_schedule_incomplete")
    host = sum(b - a for a, b in windows)
    measured = sum(totals.values())
    require(0 < measured <= host, "guard_budget_invalid")
    return {**({"schedule": schedule} if schedule else {}), "per_phase_ns": totals, "host_ns": host, "checks_ns": measured,
            "remaining_ns": host - measured,
            "checks": sum(counts.values()), "host_intervals": len(windows), "max_check_ns": peak, "sha256": actual}
