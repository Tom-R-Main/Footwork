"""Offline G2 cadence diagnostic: registry checks, scheduling and poster timestamps (GPC1).

Drives the real ``drag.play_move`` with the real ``MonotonicClock``, the pinned ``cua_driver`` planner,
a disposable registry in a temporary directory, and a simulated poster without a desktop. Like
``QuartzPoster``, the simulated ``move`` calls ``checkpoint()`` before it records the poster timestamp
through the real ``GestureTrace.post``. G2 is the unchanged ``pointer_trace.motion_telemetry``.

Nothing here touches a desktop, app, device, recorder or network. The registry is created under a fresh
temporary directory and removed afterwards. Design: ``docs/experiments/g2-pointer-cadence-offline-v1.md``.

    nice -n 10 python -m evals.g2_cadence --out results/<dir> [--seeds 15]
"""
from __future__ import annotations

import argparse
import asyncio
import itertools
import json
import math
import os
import platform
import random
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
OWNERSHIP = ("none", "claim", "grant")
CONTENTION = ("idle", "waiter")
ACK_LAG_MS = (0.0, 2.0)
TIMINGS = ("DELIBERATE", "STEADY")
LAYOUT = (1920.0, 1080.0)
DWELL_S = 0.18
STATUS_HZ = 10.0


def _nearest_rank(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(q * len(ordered)) - 1)]


# ---- the stage: plays gestures under the requested ownership ---------------------------------------


class SimPoster:
    """A no-desktop poster with ``QuartzPoster``'s fence order: checkpoint, then the recorded post."""

    posted_basis = "simulated poster call entry; no desktop"

    def __init__(self, start: tuple[float, float], ack_lag_s: float) -> None:
        self._loc = (float(start[0]), float(start[1]))
        self._pending: tuple[float, tuple[float, float]] | None = None
        self._lag = ack_lag_s
        self._trace: Any = None
        self.locations = 0

    def record_posts(self, trace: Any) -> None:
        self._trace = trace

    def _land(self, x: float, y: float) -> None:
        if self._lag > 0:
            self._pending = (time.monotonic() + self._lag, (x, y))
        else:
            self._loc = (x, y)

    def move(self, x: float, y: float) -> None:
        from jevdual.coordination import checkpoint

        checkpoint()
        self._trace.post("move", x, y, lambda: self._land(x, y))

    def location(self) -> tuple[float, float]:
        self.locations += 1
        if self._pending is not None and time.monotonic() >= self._pending[0]:
            self._loc, self._pending = self._pending[1], None
        return self._loc

    def foreign_input(self) -> str | None:
        return None


def _gesture_points(seed: int) -> tuple[tuple[float, float], tuple[float, float], tuple[float, ...]]:
    rng = random.Random(seed)
    w, h = LAYOUT
    while True:
        start = (round(rng.uniform(120, w - 120), 1), round(rng.uniform(120, h - 120), 1))
        end = (round(rng.uniform(160, w - 160), 1), round(rng.uniform(160, h - 160), 1))
        if 300 <= math.dist(start, end) <= 900:
            break
    target = (end[0] - 40.0, end[1] - 15.0, 80.0, 30.0)
    return start, end, target


def _plan(timing: str, seed: int) -> Any:
    from jevdual import drag

    start, end, target = _gesture_points(seed)
    settings = drag.DragSettings(arc_size=0.18)
    if timing == "DELIBERATE":  # the legacy profile's request: no target
        return drag.plan_path(start, end, settings, seed="filmed", timing=timing)
    return drag.plan_path(start, end, settings, seed="filmed", timing=timing, target=target)


class _Filmed:
    trace_path = None
    window = (0.0, 0.0, *LAYOUT)
    content = (0.0, 0.0, *LAYOUT)


_CHECK_MS: list[float] = []


def _install_check_counter() -> None:
    """Time every ``Claim.check`` (the body of ``checkpoint`` and ``cancelled``) once per process."""
    from jevdual import coordination

    original = coordination.Claim.check
    if getattr(original, "_g2_counted", False):
        return

    def counted(self: Any) -> None:
        began = time.perf_counter()
        try:
            original(self)
        finally:
            _CHECK_MS.append((time.perf_counter() - began) * 1000.0)

    counted._g2_counted = True  # type: ignore[attr-defined]
    coordination.Claim.check = counted  # type: ignore[method-assign]


def _play_cell(cell: dict[str, Any], seeds: list[int]) -> list[dict[str, Any]]:
    from jevdual import drag, pointer_trace

    # Fixed geometry: the real display query reads the window server.
    pointer_trace.display_geometry = lambda: [{"id": 1, "bounds": [0.0, 0.0, *LAYOUT], "backing_scale": 2.0}]
    rows = []
    clock = drag.MonotonicClock()
    _install_check_counter()
    for seed in seeds:
        plan = _plan(cell["timing"], seed)
        _CHECK_MS.clear()
        stats = {"check_ms": _CHECK_MS}
        poster = SimPoster(plan.start, cell["ack_lag_ms"] / 1000.0)
        trace = pointer_trace.GestureTrace(_Filmed(), "approach", "diag", plan.start, plan.end, plan)
        poster.record_posts(trace)
        result = drag.play_move(plan, poster, clock, drag.DragSettings(arc_size=0.0), trace=trace)
        clock.sleep_until(clock.now() + DWELL_S)
        t0 = trace.record["t0_ns"]
        moves = [p for p in trace.posts if p[4] == "move"]
        lateness_ms = [(began - (t0 + round(s.t * 1e9))) / 1e6 for (began, *_), s in zip(moves, plan.samples[1:])]
        planned = [(b.t - a.t) * 1000.0 for a, b in itertools.pairwise(plan.samples[1:])]
        posted = [(b[0] - a[0]) / 1e6 for a, b in itertools.pairwise(moves)]
        excess = [p - q for p, q in zip(posted, planned)]
        telemetry = pointer_trace.motion_telemetry(
            trace.posts, lateness_s=result.lateness_s, planned=plan.samples, target=plan.end,
            final=poster.location(), displays=trace.record["displays"], completeness="complete",
            geometry_complete=True, post_errors=len(trace.errors), outcome_ok=result.outcome == "arrived")
        rows.append({
            **{k: cell[k] for k in ("ownership", "contention", "ack_lag_ms", "timing")},
            "seed": seed, "outcome": result.outcome, "samples": len(plan.samples), "posts": len(moves),
            "planned_gap_ms": round(max(planned, default=0.0), 3),
            "p99_gap_ms": telemetry["p99_gap_ms"], "max_gap_ms": telemetry["max_gap_ms"],
            "g2": telemetry["gates_v1"]["G2"],
            "max_excess_gap_ms": round(max(excess, default=0.0), 3),
            "post_lateness_ms": [round(v, 3) for v in lateness_ms],
            "checks": len(stats["check_ms"]),
            "check_ms_p50": round(_nearest_rank(stats["check_ms"], 0.5) or 0.0, 4),
            "check_ms_p99": round(_nearest_rank(stats["check_ms"], 0.99) or 0.0, 4),
            "check_ms_max": round(max(stats["check_ms"], default=0.0), 4),
            "max_ack_ms": round(result.max_ack_s * 1000.0, 3),
        })
    return rows


async def _stage(args: argparse.Namespace) -> None:
    from jevdual.coordination import Coordinator, activated, owned_thread

    cell = json.loads(args.cell)
    seeds = [int(s) for s in args.seeds.split(",")]
    go = Path(args.ready).with_name("go")

    async def started() -> None:
        Path(args.ready).write_text("active")
        while not go.exists():  # contention, when any, is queued before the first gesture
            await asyncio.sleep(0.01)

    if cell["ownership"] == "none":
        await started()
        rows = _play_cell(cell, seeds)
    else:
        registry = Coordinator(Path(args.registry))
        grant = None if cell["ownership"] == "grant" else ""
        async with registry.claim("diag-stage", ["desktop"], timeout=10, grant=grant) as claim:
            await started()
            with activated(claim):
                rows = await owned_thread(_play_cell, cell, seeds)
    import jevdual
    from jevdual.coordination import Coordinator as Imported

    expected = Path(args.expect_root).resolve() if args.expect_root else ROOT / "python"
    if not Path(jevdual.__file__).resolve().is_relative_to(expected):
        raise SystemExit(f"jevdual imported from {jevdual.__file__}, not {expected}")
    for row in rows:
        row.update(import_verified=True, has_read=hasattr(Imported, "read"))
    Path(args.rows).write_text("".join(json.dumps(r, separators=(",", ":")) + "\n" for r in rows))


# ---- contention: a queued conflicting claim plus a status poller ------------------------------------


async def _waiter(args: argparse.Namespace) -> None:
    from jevdual.coordination import CoordinationError, Coordinator

    registry = Coordinator(Path(args.registry))
    stop = threading.Event()

    def poll() -> None:
        while not stop.wait(1.0 / STATUS_HZ):
            registry.status()

    poller = threading.Thread(target=poll, daemon=True)
    poller.start()
    try:
        async with registry.claim("diag-waiter", ["desktop"], timeout=3600):
            raise SystemExit("the waiter acquired the desktop: the holder was gone")
    except CoordinationError:
        pass
    finally:
        stop.set()


# ---- the orchestrator ------------------------------------------------------------------------------


def _spawn(mode: str, *extra: str, grant: str | None = None, python_root: Path | None = None) -> subprocess.Popen:
    from jevdual.coordination import GRANT_ENV

    env = os.environ | {"PYTHONPATH": os.pathsep.join([str(python_root or ROOT / "python"), str(ROOT)])}
    env.pop(GRANT_ENV, None)
    if grant is not None:  # only the opaque reference travels, as a recording worker passes it
        env[GRANT_ENV] = grant
    return subprocess.Popen([sys.executable, "-m", "evals.g2_cadence", "--mode", mode, *extra],
                            cwd=ROOT, env=env, start_new_session=True)


def _wait_file(path: Path, proc: subprocess.Popen, timeout: float) -> None:
    deadline = time.monotonic() + timeout
    while not path.exists():
        if proc.poll() is not None or time.monotonic() > deadline:
            raise RuntimeError(f"stage did not become active (exit {proc.poll()})")
        time.sleep(0.01)


async def _run_cell(cell: dict[str, Any], seeds: list[int], tmp: Path, *, python_root: Path | None = None,
                    tag: str = "") -> list[dict[str, Any]]:
    """One stage over ``seeds`` in a fresh registry. ``python_root`` is the jevdual tree the stage imports
    (an arm); the orchestrator, parent claim, grant and waiter always use this checkout."""
    from jevdual.coordination import Coordinator

    name = "-".join(str(cell[k]) for k in ("ownership", "contention", "ack_lag_ms", "timing")) + tag
    work = tmp / name
    work.mkdir()
    registry_path = work / "coordination.sqlite"
    registry = Coordinator(registry_path)
    rows_path, ready = work / "rows.jsonl", work / "ready"
    stage_args = ["--cell", json.dumps(cell), "--seeds", ",".join(map(str, seeds)),
                  "--registry", str(registry_path), "--rows", str(rows_path), "--ready", str(ready)]
    if python_root is not None:
        stage_args += ["--expect-root", str(python_root)]
    waiter = None
    parent = None
    try:
        if cell["ownership"] in {"none", "grant"}:
            parent = await registry.claim("diag-parent", ["desktop"], timeout=10).__aenter__()
        if cell["ownership"] == "grant":
            token = registry.issue_grant(parent, ["desktop"], ttl_s=600, label="g2-cadence")
            stage = _spawn("stage", *stage_args, grant=token, python_root=python_root)
            registry.bind_grant(token, stage.pid)
        else:
            stage = _spawn("stage", *stage_args, python_root=python_root)
        _wait_file(ready, stage, 15)
        if cell["contention"] == "waiter":
            # A desktop owner is active (the stage's claim or the parent's), so the waiter queues behind it.
            waiter = _spawn("waiter", "--registry", str(registry_path))
            await asyncio.sleep(0.5)
            if waiter.poll() is not None:
                raise RuntimeError(f"waiter exited {waiter.returncode} before the gestures")
        (work / "go").write_text("go")
        if stage.wait(timeout=900) != 0:
            raise RuntimeError(f"stage {name} exited {stage.returncode}")
    finally:
        if waiter is not None:
            waiter.terminate()
            waiter.wait(timeout=10)
        if parent is not None:
            parent.close()
    return [json.loads(line) for line in rows_path.read_text().splitlines()]


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=False).stdout.strip()


def _summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    cells: dict[str, Any] = {}

    def cell_key(r: dict[str, Any]) -> tuple:
        return ((r["arm"],) if "arm" in r else ()) + (r["ownership"], r["contention"], r["ack_lag_ms"], r["timing"])

    for key, group in itertools.groupby(sorted(rows, key=cell_key), key=cell_key):
        group = list(group)
        lateness = [v for r in group for v in r["post_lateness_ms"]]
        checks = [r["checks"] for r in group]
        cells["/".join(map(str, key))] = {
            "gestures": len(group),
            "arrived": sum(r["outcome"] == "arrived" for r in group),
            "g2_pass": sum(r["g2"] is True for r in group),
            "post_lateness_ms_p50": round(_nearest_rank(lateness, 0.5), 3),
            "post_lateness_ms_p99": round(_nearest_rank(lateness, 0.99), 3),
            "post_lateness_ms_max": round(max(lateness), 3),
            "p99_gap_ms_max": max(r["p99_gap_ms"] for r in group),
            "max_excess_gap_ms_p50": round(_nearest_rank([r["max_excess_gap_ms"] for r in group], 0.5), 3),
            "max_excess_gap_ms_max": round(max(r["max_excess_gap_ms"] for r in group), 3),
            "checks_per_post": round(sum(checks) / max(1, sum(r["posts"] for r in group)), 2),
            "check_ms_p99_max": round(max(r["check_ms_p99"] for r in group), 4),
            "check_ms_max": round(max(r["check_ms_max"] for r in group), 4),
        }
    return cells


def _pooled(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Pooled claim and grant figures per contention level: the registered primary metric's inputs."""
    out: dict[str, Any] = {}
    for contention in CONTENTION:
        sel = [r for r in rows if r["ownership"] in {"claim", "grant"} and r["contention"] == contention]
        if not sel:
            continue
        lateness = [v for r in sel for v in r["post_lateness_ms"]]
        out[contention] = {
            "gestures": len(sel), "g2_pass": sum(r["g2"] is True for r in sel),
            "post_lateness_ms_p50": round(_nearest_rank(lateness, 0.5), 3),
            "post_lateness_ms_p99": round(_nearest_rank(lateness, 0.99), 3),
            "check_ms_p99_median": round(_nearest_rank([r["check_ms_p99"] for r in sel], 0.5), 4),
        }
    return out


def _decision(pooled: dict[str, Any], baseline: str, candidate: str) -> dict[str, Any]:
    b, c = pooled[baseline], pooled[candidate]
    rise = b["waiter"]["post_lateness_ms_p99"] - b["idle"]["post_lateness_ms_p99"]
    gain = b["waiter"]["post_lateness_ms_p99"] - c["waiter"]["post_lateness_ms_p99"]
    idle_delta = c["idle"]["post_lateness_ms_p99"] - b["idle"]["post_lateness_ms_p99"]
    return {
        "baseline_contended_rise_ms": round(rise, 3), "contended_gain_ms": round(gain, 3),
        "idle_p99_delta_ms": round(idle_delta, 3),
        "gain_at_least_half_rise": gain >= rise / 2, "idle_within_0_2_ms": idle_delta <= 0.2,
        "check_p99_lower_contended": c["waiter"]["check_ms_p99_median"] < b["waiter"]["check_ms_p99_median"],
    }


def _report(summary: dict[str, Any]) -> str:
    dirty = " (dirty)" if summary["dirty"] else ""
    lines = [f"# G2 cadence offline diagnostic: {summary['label']}", "",
             (f"Revision `{summary['revision']}`{dirty}. Planner {summary['planner']}. SQLite {summary['sqlite']}. "
              f"{summary['seeds']} seeds per cell. Simulated poster, no desktop. "
              "Lateness is poster timestamp minus due time."), "",
             ("| Ownership / contention / ack lag ms / timing | G2 pass | Lateness p50 | p99 | max "
              "| Max excess gap p50 | max | Checks per post | Check p99 max, ms |"),
             "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for name, c in summary["cells"].items():  # an arm, when present, leads the name
        lines.append(f"| {name} | {c['g2_pass']}/{c['gestures']} | {c['post_lateness_ms_p50']:.3f} "
                     f"| {c['post_lateness_ms_p99']:.3f} | {c['post_lateness_ms_max']:.3f} "
                     f"| {c['max_excess_gap_ms_p50']:.3f} | {c['max_excess_gap_ms_max']:.3f} "
                     f"| {c['checks_per_post']:.2f} | {c['check_ms_p99_max']:.3f} |")
    for arm, pooled in summary.get("pooled", {}).items():
        for contention, p in pooled.items():
            lines.append(f"- {arm} claim+grant {contention}: G2 {p['g2_pass']}/{p['gestures']}, lateness p50 "
                         f"{p['post_lateness_ms_p50']:.3f} ms, p99 {p['post_lateness_ms_p99']:.3f} ms, "
                         f"median check p99 {p['check_ms_p99_median']:.3f} ms")
    if "decision" in summary:
        lines += ["", "Decision inputs: " + json.dumps(summary["decision"])]
    lines += ["", ("Offline figures describe this host's registry and scheduler only. They cannot establish the "
                   "live cause of a miss, WindowServer delivery or a physical press time."), ""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--mode", default="run", choices=("run", "stage", "waiter"))
    parser.add_argument("--out")
    parser.add_argument("--label", default="")
    parser.add_argument("--seeds", default="15")
    parser.add_argument("--only", default="", help="comma-separated ownership values to run")
    parser.add_argument("--cell")
    parser.add_argument("--registry")
    parser.add_argument("--rows")
    parser.add_argument("--ready")
    parser.add_argument("--expect-root")
    parser.add_argument("--arms", default="",
                        help="baseline=REV,candidate=REV: interleave stages importing each revision, ABBA per cell")
    args = parser.parse_args(argv)
    if args.mode == "stage":
        asyncio.run(_stage(args))
        return 0
    if args.mode == "waiter":
        asyncio.run(_waiter(args))
        return 0
    import jevdual

    if not str(Path(jevdual.__file__).resolve()).startswith(str(ROOT)):
        raise SystemExit(f"jevdual imported from {jevdual.__file__}, not this checkout")
    from jevdual.drag import _planner_version
    from jevdual.effectors.cua import cursor_planner

    seeds = list(range(1, int(args.seeds) + 1))
    only = set(filter(None, args.only.split(","))) or set(OWNERSHIP)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    arms = dict(item.split("=", 1) for item in filter(None, args.arms.split(",")))
    if arms and (list(arms) != ["baseline", "candidate"] or "none" in args.only.split(",")):
        raise SystemExit("--arms takes baseline=REV,candidate=REV and only the claim and grant cells")
    if arms:
        only &= {"claim", "grant"}
    rows: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="g2-cadence-") as tmp:
        roots: dict[str, Path] = {}
        for arm, rev in arms.items():
            roots[arm] = Path(tmp) / f"arm-{arm}"
            roots[arm].mkdir()
            archive = subprocess.run(["git", "archive", rev, "python"], cwd=ROOT, capture_output=True, check=True)
            subprocess.run(["tar", "-x", "-C", str(roots[arm])], input=archive.stdout, check=True)
            roots[arm] = roots[arm] / "python"
        half = (len(seeds) + 1) // 2
        blocks = [("baseline", seeds[:half]), ("candidate", seeds[:half]),
                  ("candidate", seeds[half:]), ("baseline", seeds[half:])]
        for ownership, contention, lag, timing in itertools.product(OWNERSHIP, CONTENTION, ACK_LAG_MS, TIMINGS):
            if ownership not in only:
                continue
            cell = {"ownership": ownership, "contention": contention, "ack_lag_ms": lag, "timing": timing}
            if not arms:
                rows += asyncio.run(_run_cell(cell, seeds, Path(tmp)))
            for i, (arm, block) in enumerate(blocks if arms else []):
                got = asyncio.run(_run_cell(cell, block, Path(tmp), python_root=roots[arm], tag=f"-{i}-{arm}"))
                rows += [r | {"arm": arm, "block": i} for r in got]
            print(json.dumps(cell), file=sys.stderr, flush=True)
    pooled = {arm: _pooled([r for r in rows if r.get("arm") == arm]) for arm in arms}
    summary = {
        "schema": "g2-cadence-offline/1", "label": args.label, "revision": _git("rev-parse", "HEAD"),
        "dirty": bool(_git("status", "--porcelain", "--", "python", "evals/g2_cadence.py")),
        "planner": _planner_version(cursor_planner()), "sqlite": sqlite3.sqlite_version,
        "python": platform.python_version(), "platform": sys.platform, "machine": platform.machine(),
        "seeds": len(seeds), "dwell_s": DWELL_S, "status_hz": STATUS_HZ, "cells": _summarize(rows),
    }
    if arms:
        summary |= {"arms": {arm: _git("rev-parse", rev) for arm, rev in arms.items()}, "order": "ABBA",
                    "pooled": pooled, "decision": _decision(pooled, "baseline", "candidate"),
                    "has_read": {arm: sorted({r["has_read"] for r in rows if r["arm"] == arm}) for arm in arms}}
    else:
        summary["pooled"] = {"all": _pooled(rows)}
    (out / "rows.jsonl").write_text("".join(json.dumps(r, separators=(",", ":")) + "\n" for r in rows))
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    (out / "report.md").write_text(_report(summary))
    print(_report(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
