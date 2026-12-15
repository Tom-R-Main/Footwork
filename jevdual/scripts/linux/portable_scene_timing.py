"""Read-only timing in the isolated X11 caption fixture. No argument or reply logging."""

from __future__ import annotations

import time
from statistics import median

from jevdual import linux_ax, linux_filmed

from scripts.linux.portable_desktop import require

_GROUPS = {
    "GetNameOwner": "owners", "GetConnectionUnixProcessID": "owners",
    "GetState": "state", "GetRoleName": "role", "GetExtents": "bounds",
    "Get": "property", "GetChildren": "children", "GetAttributeValue": "document",
    "GetAddress": "setup", "GetId": "setup",
}


def _observe(pid, xid, film, url, *, measured, bus_type=linux_filmed._ViewportBus, now=time.monotonic_ns):
    elapsed, calls = {}, {}
    boundary = []

    class TimedBus(bus_type):
        def __init__(self):
            boundary.append(now())
            super().__init__()

        def __exit__(self, *args):
            super().__exit__(*args)
            boundary.append(now())

        def _call(self, connection, ref, interface, method, *args, **kwargs):
            group = _GROUPS.get(method, "other")
            first = now()
            try:
                return super()._call(connection, ref, interface, method, *args, **kwargs)
            finally:
                elapsed[group] = elapsed.get(group, 0) + now() - first
                calls[group] = calls.get(group, 0) + 1

    start = now()
    reason = linux_filmed.linux_filmed_scene_change(
        pid, xid, film, mode="browser", url=url, bus_factory=TimedBus if measured else None,
    )
    end = now()
    require(reason is None, "scene_changed")
    require(0 < start < end, "scene_clock")
    item = {"measured": measured, "total_ns": end - start}
    if measured:
        require(len(boundary) == 2 and start <= boundary[0] < boundary[1] <= end, "scene_scope")
        walk = boundary[1] - boundary[0]
        require(calls.get("state", 0) == calls.get("role", 0) > 0 and calls.get("owners", 0)
                and all(n >= 0 for n in elapsed.values()) and 0 < sum(elapsed.values()) <= walk,
                "scene_incomplete")
        item.update(before_ns=boundary[0] - start, walk_ns=walk, after_ns=end - boundary[1],
                    calls=calls, method_ns=elapsed)
    return item


def measure(pid, xid, film, url):
    rows = [_observe(pid, xid, film, url, measured=marked) for pair in range(8)
            for marked in ((True, False) if pair % 2 else (False, True))]
    timed = [r for r in rows if r["measured"]]
    plain = [r for r in rows if not r["measured"]]
    total = sum(r["total_ns"] for r in timed)
    return {"schema": "footwork.scene-time/1", "samples": rows,
            "walk_fraction": sum(r["walk_ns"] for r in timed) / total,
            "ownership_fraction": sum(r["method_ns"]["owners"] for r in timed) / total,
            "median_ratio": median(r["total_ns"] for r in timed) / median(r["total_ns"] for r in plain)}


def compare_owners(pid, xid, film, url):
    rows, ratios = [], []
    reduced = True
    for pair in range(12):
        by_arm = {}
        for candidate in ((True, False) if pair % 2 else (False, True)):
            bus = linux_filmed._ViewportBus if candidate else linux_ax._Bus
            sample = _observe(pid, xid, film, url, measured=True, bus_type=bus)
            rows.append({**sample, "candidate": candidate})
            by_arm[candidate] = sample
        control, trial = by_arm[False], by_arm[True]
        counts = control["calls"].copy()
        counts["setup"] = counts.get("setup", 0) + 1
        counts["owners"] = trial["calls"]["owners"]
        require(trial["calls"] == counts, "scene_coverage_changed")
        reduced &= 5 * counts["owners"] <= control["calls"]["owners"]
        ratios.append(trial["total_ns"] / control["total_ns"])
    return {"schema": "footwork.scene-owner/1", "samples": rows,
            "median_paired_ratio": median(ratios), "owner_reduction_met": reduced}
