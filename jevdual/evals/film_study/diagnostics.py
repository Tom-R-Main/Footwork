"""Descriptive planning vs. posting measures. No labels, absolute times or coordinates leave here."""

import itertools
import math
from collections import Counter

from .protocol import loads, require


def _number(value):
    require(type(value) in (int, float) and math.isfinite(value), "invalid coordinate")
    return value


def _measure(samples, origin, goal):
    """Count direction changes along the target axis after excursions of >=1 logical unit."""
    dx, dy = goal[0] - origin[0], goal[1] - origin[1]
    distance = math.hypot(dx, dy)
    length = peak = 0.0
    sign = reversals = 0
    prev = origin
    times = []
    for point in samples:
        t = point["t_ns"]
        require(type(t) is int and t >= 0 and (not times or t >= times[-1]), "invalid sample clock")
        times.append(t)
        xy = _number(point["x"]), _number(point["y"])
        length += math.dist(prev, xy)
        prev = xy
        if distance < 1:
            continue
        position = ((xy[0] - origin[0]) * dx + (xy[1] - origin[1]) * dy) / distance
        delta = position - peak
        if sign * delta > 0:
            peak = position
        elif abs(delta) >= 1:
            reversals += int(sign != 0)
            sign = 1 if delta > 0 else -1
            peak = position
    return length, reversals, times


def diagnose(path):
    counts = Counter()
    gaps = []
    legs = []
    clock = None
    with path.open("rb") as stream:
        for line in stream:
            row = loads(line)
            require(
                row["schema"] == "pointer_gesture/1"
                and row["timestamp_unit"] == "ns"
                and row["clock"] in ("CLOCK_MONOTONIC", "CLOCK_UPTIME_RAW"),
                "wrong trace schema",
            )
            require(clock is None or row["clock"] == clock, "mixed trace clocks")
            clock = row["clock"]
            counts["rows"] += 1
            if row["completeness"] != "complete" or row.get("geometry_complete") is not True:
                counts["incomplete"] += 1
                continue
            if row["outcome"] not in ("arrived", "dropped") or row.get("post_errors"):
                counts["unconfirmed"] += 1
                continue
            posts = [p for p in row["posted_samples"] if p["event"] in ("move", "drag")]
            if not posts or not row["planned_samples"]:
                counts["no_paired_motion"] += 1
                continue
            start, target = (tuple(map(_number, row[k])) for k in ("start", "requested_target"))
            require(len(start) == len(target) == 2, "invalid point")
            plan, intended, scheduled = _measure(row["planned_samples"], start, target)
            actual, turns, times = _measure(posts, start, target)
            anchor = row["t0_ns"]
            require(type(anchor) is int and 0 <= anchor <= times[0], "invalid motion anchor")
            gaps.extend((b - a) / 1e6 for a, b in itertools.pairwise(times))
            direct = math.dist(start, target)
            legs.append(
                {
                    "planned_ms": (scheduled[-1] - scheduled[0]) / 1e6,
                    "posted_ms": (times[-1] - anchor) / 1e6,
                    "direct_distance": direct,
                    "planned_length": plan,
                    "posted_length": actual,
                    "planned_reversals": intended if direct >= 1 else None,
                    "posted_reversals": turns if direct >= 1 else None,
                    "excess_reversals": max(0, turns - intended) if direct >= 1 else None,
                }
            )
    require(counts["rows"], "empty trace")
    return {
        "basis": "poster_call_entry",
        "capture_verified": False,
        "counts": counts,
        "measured_legs": len(legs),
        "pooled_p99_gap_ms": sorted(gaps)[math.ceil(0.99 * len(gaps)) - 1] if len(gaps) >= 100 else None,
        "max_gap_ms": max(gaps, default=None),
        "legs": legs,
    }
