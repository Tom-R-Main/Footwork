"""Pre-registered W6 profiling study and Rust boundary evaluation.

Implements all three profiling probes defined in
``jevdual/docs/experiments/w6-rust-boundary-v1.md``:

1. **Command-path span breakdown (cold vs warm):** measures ``look -> do click -> status``
   against the simulated Mac ``World`` (``tests/fixtures/native_world.py``) cold (fresh
   subprocess per command) vs warm (in-process with ``action_timing.collect()``), with
   nested spans subtracted once (``phase_evidence`` discipline), CPU time, and peak RSS.
2. **Offline recording-proof boundary (pure Python vs native Rust):** ABBA-paired
   (12 repetitions + 2 warmup) complete-workflow comparison of ``jevdual.proof_reader``
   in pure mode (``JEVDUAL_PURE_PY=1``) vs native mode (``jevdual._core`` flat-bytes
   bridge over ``footwork_contracts::verify_take_proof_bytes``), plus the standalone
   release Rust CLI verifier as reference, across ``baseline_tiny``, ``medium_take``,
   and ``high_density_take``, asserting 100% verdict equality across all clean takes
   and all 5 negative fixtures.
3. **Pure motion planning probe (``motion_study``):** measures pure-Python
   ``plan_trajectory`` + ``filmed.first_crossing`` at 100, 1,000, and 10,000 samples
   to quantify absolute ms relative to startup and proof verification.

Usage (from ``jevdual/``):
  python scripts/w6_profile_study.py --output-dir results/w6-rust-boundary-v1-20261216
"""

from __future__ import annotations

import argparse
import contextlib
import gc
import hashlib
import io
import json
import math
import os
import platform
import random
import resource
import statistics
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from typing import Any

JEVDUAL_DIR = Path(__file__).resolve().parents[1]
if str(JEVDUAL_DIR / "python") not in sys.path:
    sys.path.insert(0, str(JEVDUAL_DIR / "python"))
if str(JEVDUAL_DIR) not in sys.path:
    sys.path.insert(0, str(JEVDUAL_DIR))

SEED = 20261216
WARMUP_REPS = 2
MEASURE_REPS = 12
SECRET_SENTINEL = "w6_profile_secret_token"


def _rss_mib(ru_maxrss: int) -> float:
    """Convert ``ru_maxrss`` to MiB (bytes on macOS, KiB on Linux)."""
    raw_bytes = ru_maxrss if sys.platform == "darwin" else ru_maxrss * 1024
    return raw_bytes / (1024.0 * 1024.0)


def _percentile(values: list[float], pct: float) -> float:
    """Linear-interpolation percentile (R-7 / NumPy default)."""
    if not values:
        return 0.0
    xs = sorted(values)
    if len(xs) == 1:
        return xs[0]
    rank = (pct / 100.0) * (len(xs) - 1)
    lo = math.floor(rank)
    hi = math.ceil(rank)
    if lo == hi:
        return xs[lo]
    frac = rank - lo
    return xs[lo] * (1.0 - frac) + xs[hi] * frac


def _stats(values: list[float]) -> dict[str, float | int]:
    return {
        "n": len(values),
        "min_ms": round(min(values), 4),
        "p50_ms": round(_percentile(values, 50.0), 4),
        "p95_ms": round(_percentile(values, 95.0), 4),
        "mean_ms": round(statistics.fmean(values), 4),
        "max_ms": round(max(values), 4),
    }


def _summarize_exclusive_spans(
    start_ns: int,
    end_ns: int,
    spans: list[list[str | int]],
) -> dict[str, float]:
    """Subtract direct child intervals once (``phase_evidence`` discipline)."""
    parents: list[tuple[str, int]] = []
    times_ns: Counter[str] = Counter()
    for row in spans:
        if len(row) != 3:
            continue
        label, a, b = str(row[0]), int(row[1]), int(row[2])
        if a < 0 or b < a:
            continue
        while parents and parents[-1][1] <= a:
            parents.pop()
        if parents:
            times_ns[parents[-1][0]] -= b - a
        parents.append((label, b))
        times_ns[label] += b - a
    total_ns = max(0, end_ns - start_ns)
    attributed_ns = sum(times_ns.values())
    unattributed_ns = max(0, total_ns - attributed_ns)
    out = {k: round(v / 1e6, 4) for k, v in sorted(times_ns.items())}
    out["unattributed"] = round(unattributed_ns / 1e6, 4)
    return out


# ---------------------------------------------------------------- simulated Mac harness helpers


def _install_offline_mac_world(world_state_path: Path, coord_db: Path):
    """Install offline simulated Mac ``World`` and isolated Coordinator registry."""
    import cua_driver as cd
    from jevdual import native, posture
    from jevdual.coordination import Coordinator

    from tests.fixtures.native_world import Calc, World

    os.environ["FOOTWORK_LIVE"] = "0"
    os.environ["FOOTWORK_BROWSER_HOLDER"] = "0"

    posture.screen_locked = lambda: False  # type: ignore[assignment]
    native.accessibility_status = lambda: "granted"  # type: ignore[assignment]
    native.sys = SimpleNamespace(platform="darwin")  # type: ignore[assignment]
    posture.sys = SimpleNamespace(platform="darwin")  # type: ignore[assignment]

    orig_init = Coordinator.__init__

    def _isolated_init(self, path=None):
        orig_init(self, path if path is not None else coord_db)

    Coordinator.__init__ = _isolated_init  # type: ignore[method-assign]

    saved = json.loads(world_state_path.read_text(encoding="utf-8")) if world_state_path.exists() else {}
    calc_data = saved.get("calc", {})
    calc = Calc(
        entry=calc_data.get("entry", "0"),
        acc=calc_data.get("acc"),
        op=calc_data.get("op"),
        expr=calc_data.get("expr", ""),
        fresh=calc_data.get("fresh", True),
    )
    world = World(
        calc=calc,
        presses=list(saved.get("presses", [])),
        n=int(saved.get("n", 0)),
    )
    cd.CuaDriver.create = staticmethod(world.create)  # type: ignore[method-assign]
    return world


def _save_world_state(world_state_path: Path, world: Any) -> None:
    payload = {
        "calc": {
            "entry": world.calc.entry,
            "acc": world.calc.acc,
            "op": world.calc.op,
            "expr": world.calc.expr,
            "fresh": world.calc.fresh,
        },
        "presses": list(world.presses),
        "n": int(world.n),
    }
    world_state_path.write_text(json.dumps(payload), encoding="utf-8")


def _run_cold_cmd_worker(args: argparse.Namespace) -> int:
    """Internal subprocess entrypoint for cold CLI command measurement."""
    t_enter = time.perf_counter_ns()
    world_state_path = Path(args.world_state)
    coord_db = Path(args.coord_db)
    world = _install_offline_mac_world(world_state_path, coord_db)

    from jevdual import action_timing, cli

    t_imported = time.perf_counter_ns()
    cpu_start = time.process_time_ns()
    buf_out = io.StringIO()
    buf_err = io.StringIO()
    with (
        contextlib.redirect_stdout(buf_out),
        contextlib.redirect_stderr(buf_err),
        action_timing.collect() as spans,
    ):
        t_cmd_start = time.perf_counter_ns()
        code = cli.main(args.cmd_args)
        t_cmd_end = time.perf_counter_ns()
    cpu_end = time.process_time_ns()
    _save_world_state(world_state_path, world)

    ru = resource.getrusage(resource.RUSAGE_SELF)
    envelope = json.loads(buf_out.getvalue())
    report = {
        "exit_code": code,
        "command_completed": envelope.get("command_completed"),
        "t_enter_ns": t_enter,
        "import_ms": round((t_imported - t_enter) / 1e6, 4),
        "command_ms": round((t_cmd_end - t_cmd_start) / 1e6, 4),
        "cpu_ms": round((cpu_end - cpu_start) / 1e6, 4),
        "peak_rss_mib": round(_rss_mib(ru.ru_maxrss), 3),
        "exclusive_spans_ms": _summarize_exclusive_spans(t_cmd_start, t_cmd_end, spans),
        "presses": list(world.presses),
    }
    sys.stdout.write(json.dumps(report) + "\n")
    return 0 if code == 0 else code


# ---------------------------------------------------------------- Probe 1: Cold CLI vs Warm In-Process


def _run_probe_1_command_spans(reps: int, warmup: int) -> dict[str, Any]:
    """Measure ``look -> do click -> status`` cold (subprocess) vs warm (in-process)."""
    from jevdual import action_timing, cli

    commands_spec = [
        ("look", ["--json", "look"]),
        ("do_click", ["--json", "--action-result", "do", "click", "label:7", "--no-judge", "--settle", "0"]),
        ("status", ["--json", "--action-result", "status"]),
    ]

    cold_wall: dict[str, list[float]] = {name: [] for name, _ in commands_spec}
    cold_startup: dict[str, list[float]] = {name: [] for name, _ in commands_spec}
    cold_cmd: dict[str, list[float]] = {name: [] for name, _ in commands_spec}
    cold_cpu: dict[str, list[float]] = {name: [] for name, _ in commands_spec}
    cold_rss: dict[str, list[float]] = {name: [] for name, _ in commands_spec}
    cold_spans_samples: dict[str, list[dict[str, float]]] = {name: [] for name, _ in commands_spec}

    warm_wall: dict[str, list[float]] = {name: [] for name, _ in commands_spec}
    warm_cpu: dict[str, list[float]] = {name: [] for name, _ in commands_spec}
    warm_spans_samples: dict[str, list[dict[str, float]]] = {name: [] for name, _ in commands_spec}

    schema_cold_wall: list[float] = []

    env = dict(os.environ)
    env["FOOTWORK_LIVE"] = "0"
    env["FOOTWORK_BROWSER_HOLDER"] = "0"

    with tempfile.TemporaryDirectory(prefix="w6_probe1_") as td:
        tmp = Path(td).resolve()
        # Measure pure CLI cold startup reference (`python -m jevdual.cli --json schema`).
        for r in range(warmup + reps):
            t0 = time.perf_counter_ns()
            proc = subprocess.run(
                [sys.executable, "-m", "jevdual.cli", "--json", "schema"],
                cwd=JEVDUAL_DIR,
                env=env,
                capture_output=True,
                text=True,
                check=True,
            )
            t1 = time.perf_counter_ns()
            doc = json.loads(proc.stdout)
            assert doc["exit_code"] == 0
            if r >= warmup:
                schema_cold_wall.append((t1 - t0) / 1e6)

        # Cold subprocess runs of `look -> do click -> status`.
        for r in range(warmup + reps):
            run_dir = tmp / f"cold_{r}"
            run_dir.mkdir()
            session_dir = run_dir / "session"
            world_state = run_dir / "world.json"
            coord_db = run_dir / "coord.sqlite"

            # Initialize session (untimed setup).
            init_proc = subprocess.run(
                [
                    sys.executable,
                    str(Path(__file__).resolve()),
                    "--cold-cmd-worker",
                    "--world-state",
                    str(world_state),
                    "--coord-db",
                    str(coord_db),
                    "--",
                    "--json",
                    "start",
                    "Compute 7",
                    "--app",
                    "Calculator",
                    "--session",
                    str(session_dir),
                ],
                cwd=JEVDUAL_DIR,
                env=env,
                capture_output=True,
                text=True,
                check=True,
            )
            assert json.loads(init_proc.stdout)["exit_code"] == 0

            for name, base_argv in commands_spec:
                argv = [*base_argv, "--session", str(session_dir)]
                t0 = time.perf_counter_ns()
                proc = subprocess.run(
                    [
                        sys.executable,
                        str(Path(__file__).resolve()),
                        "--cold-cmd-worker",
                        "--world-state",
                        str(world_state),
                        "--coord-db",
                        str(coord_db),
                        "--",
                        *argv,
                    ],
                    cwd=JEVDUAL_DIR,
                    env=env,
                    capture_output=True,
                    text=True,
                    check=True,
                )
                t1 = time.perf_counter_ns()
                info = json.loads(proc.stdout)
                assert info["exit_code"] == 0, info
                if name == "do_click":
                    assert info["presses"] == ["7"], info
                total_ms = (t1 - t0) / 1e6
                cmd_ms = float(info["command_ms"])
                startup_teardown_ms = max(0.0, total_ms - cmd_ms)
                if r >= warmup:
                    cold_wall[name].append(total_ms)
                    cold_startup[name].append(startup_teardown_ms)
                    cold_cmd[name].append(cmd_ms)
                    cold_cpu[name].append(float(info["cpu_ms"]))
                    cold_rss[name].append(float(info["peak_rss_mib"]))
                    cold_spans_samples[name].append(info["exclusive_spans_ms"])

        # Warm in-process runs of `look -> do click -> status`.
        for r in range(warmup + reps):
            run_dir = tmp / f"warm_{r}"
            run_dir.mkdir()
            session_dir = run_dir / "session"
            world_state = run_dir / "world.json"
            coord_db = run_dir / "coord.sqlite"
            world = _install_offline_mac_world(world_state, coord_db)

            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                rc = cli.main(["--json", "start", "Compute 7", "--app", "Calculator", "--session", str(session_dir)])
                assert rc == 0

            for name, base_argv in commands_spec:
                argv = [*base_argv, "--session", str(session_dir)]
                buf_out = io.StringIO()
                buf_err = io.StringIO()
                gc.collect()
                cpu0 = time.process_time_ns()
                with (
                    contextlib.redirect_stdout(buf_out),
                    contextlib.redirect_stderr(buf_err),
                    action_timing.collect() as spans,
                ):
                    t0 = time.perf_counter_ns()
                    rc = cli.main(argv)
                    t1 = time.perf_counter_ns()
                cpu1 = time.process_time_ns()
                assert rc == 0, buf_err.getvalue()
                env_out = json.loads(buf_out.getvalue())
                assert env_out["exit_code"] == 0
                if name == "do_click":
                    assert world.presses == ["7"]
                if r >= warmup:
                    warm_wall[name].append((t1 - t0) / 1e6)
                    warm_cpu[name].append((cpu1 - cpu0) / 1e6)
                    warm_spans_samples[name].append(_summarize_exclusive_spans(t0, t1, spans))

    warm_rss_mib = round(_rss_mib(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss), 3)

    def _median_spans(samples: list[dict[str, float]]) -> dict[str, float]:
        keys = sorted({k for row in samples for k in row})
        return {k: round(_percentile([row.get(k, 0.0) for row in samples], 50.0), 4) for k in keys}

    per_command: dict[str, Any] = {}
    cold_seq_p50_sum = 0.0
    warm_seq_p50_sum = 0.0
    cold_startup_p50_sum = 0.0
    for name, _ in commands_spec:
        c_wall = _stats(cold_wall[name])
        c_start = _stats(cold_startup[name])
        c_cmd = _stats(cold_cmd[name])
        w_wall = _stats(warm_wall[name])
        cold_seq_p50_sum += float(c_wall["p50_ms"])
        warm_seq_p50_sum += float(w_wall["p50_ms"])
        cold_startup_p50_sum += float(c_start["p50_ms"])
        per_command[name] = {
            "cold_wall": c_wall,
            "cold_startup_and_teardown": c_start,
            "cold_in_command": c_cmd,
            "cold_cpu": _stats(cold_cpu[name]),
            "cold_peak_rss_mib": round(max(cold_rss[name]), 3),
            "cold_exclusive_spans_p50_ms": _median_spans(cold_spans_samples[name]),
            "warm_wall": w_wall,
            "warm_cpu": _stats(warm_cpu[name]),
            "warm_exclusive_spans_p50_ms": _median_spans(warm_spans_samples[name]),
            "cold_over_warm_p50_ratio": round(float(c_wall["p50_ms"]) / max(float(w_wall["p50_ms"]), 1e-6), 2),
            "startup_share_of_cold_p50": round(float(c_start["p50_ms"]) / max(float(c_wall["p50_ms"]), 1e-6), 4),
        }

    return {
        "reps": reps,
        "warmup": warmup,
        "reference_cold_schema_cli_wall": _stats(schema_cold_wall),
        "sequence_cold_p50_ms": round(cold_seq_p50_sum, 4),
        "sequence_warm_p50_ms": round(warm_seq_p50_sum, 4),
        "sequence_cold_startup_share_p50": round(cold_startup_p50_sum / max(cold_seq_p50_sum, 1e-6), 4),
        "sequence_cold_overhead_over_warm_share_p50": round(
            max(0.0, cold_seq_p50_sum - warm_seq_p50_sum) / max(cold_seq_p50_sum, 1e-6), 4
        ),
        "sequence_cold_over_warm_p50_ratio": round(cold_seq_p50_sum / max(warm_seq_p50_sum, 1e-6), 2),
        "warm_process_peak_rss_mib": warm_rss_mib,
        "commands": per_command,
    }


# ---------------------------------------------------------------- Probe 2: Offline Recording-Proof Boundary


def _sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _uuid(tag: int, idx: int) -> str:
    return f"00000000-0000-4000-8000-{tag:04x}{idx:08x}"


def _generate_proof_workload(
    root: Path,
    *,
    name: str,
    actions: int,
    target_events: int,
    samples_per_gesture: int,
    seed: int,
) -> dict[str, Any]:
    """Deterministically build a valid four-file take proof directory + external recorder files."""
    rng = random.Random(seed)
    take_id = _uuid(1, 1)
    start_ns = 1_000_000_000
    now_ns = start_ns
    clock = "CLOCK_UPTIME_RAW"
    profile = "efficient"

    event_rows: list[dict[str, Any]] = [
        {
            "schema": "footwork.take/1",
            "take": take_id,
            "what": "take_start",
            "clock": clock,
            "t_s": 0.0,
            "host_ns": start_ns,
            "uncertainty_ns": 0,
            "basis": "performance_start",
            "profile": profile,
        }
    ]
    gesture_rows: list[dict[str, Any]] = []
    session_rows: list[dict[str, Any]] = [{"t": 0.0, "step": 0, "kind": "start"}]

    # Budget extra per-action events so total events equals ``target_events`` exactly.
    # Each action has 3 mandatory events: action_start, pointer_arrived, action_end.
    base_events = 2 + 3 * actions
    extra_budget = max(0, target_events - base_events)
    extra_per_action = extra_budget // actions
    extra_remainder = extra_budget % actions
    extra_kinds = ("pressed", "click_returned", "observed", "appeared")

    total_samples = 0
    for a in range(actions):
        aid = _uuid(2, a + 1)
        target = _uuid(3, a + 1)
        gid = _uuid(4, a + 1)
        now_ns += 5_000_000
        act_start = now_ns
        event_rows.append(
            {
                "schema": "footwork.take/1",
                "take": take_id,
                "what": "action_start",
                "clock": clock,
                "t_s": (act_start - start_ns) / 1e9,
                "host_ns": act_start,
                "uncertainty_ns": 0,
                "action_id": aid,
                "target": target,
                "command": "do",
            }
        )

        rec_start = act_start + 500_000
        posted: list[dict[str, Any]] = []
        last_sample_ns = rec_start
        base_x = 180 + (a * 7) % 500
        base_y = 140 + (a * 5) % 280
        for s in range(samples_per_gesture):
            t_ns = rec_start + (s + 1) * 800_000
            last_sample_ns = t_ns
            posted.append(
                {
                    "t_ns": t_ns,
                    "post_returned_ns": t_ns + rng.randint(10_000, 80_000),
                    "x": base_x + s,
                    "y": base_y + (s % 12),
                    "event": "move",
                    "backing_scale": 2,
                }
            )
        total_samples += len(posted)

        arrived_ns = last_sample_ns + 500_000
        event_rows.append(
            {
                "schema": "footwork.take/1",
                "take": take_id,
                "what": "pointer_arrived",
                "clock": clock,
                "t_s": (arrived_ns - start_ns) / 1e9,
                "host_ns": arrived_ns,
                "uncertainty_ns": 0,
                "action_id": aid,
                "target": target,
                "basis": "last_post",
                "gesture_id": gid,
                "kind": "approach",
                "completeness": "complete",
                "x": base_x + samples_per_gesture,
                "y": base_y,
            }
        )

        extras_here = extra_per_action + (1 if a < extra_remainder else 0)
        cur_ns = arrived_ns
        for e_idx in range(extras_here):
            cur_ns += 500_000
            event_rows.append(
                {
                    "schema": "footwork.take/1",
                    "take": take_id,
                    "what": extra_kinds[e_idx % len(extra_kinds)],
                    "clock": clock,
                    "t_s": (cur_ns - start_ns) / 1e9,
                    "host_ns": cur_ns,
                    "uncertainty_ns": 100_000,
                    "action_id": aid,
                    "target": target,
                }
            )

        act_end = cur_ns + 1_000_000
        event_rows.append(
            {
                "schema": "footwork.take/1",
                "take": take_id,
                "what": "action_end",
                "clock": clock,
                "t_s": (act_end - start_ns) / 1e9,
                "host_ns": act_end,
                "uncertainty_ns": 0,
                "action_id": aid,
                "target": target,
                "status": "returned",
                "dispatched": True,
                "application_effect": "confirmed",
                "gesture_count": 1,
                "exit_code": 0,
            }
        )

        gesture_rows.append(
            {
                "schema": "pointer_gesture/1",
                "gesture_id": gid,
                "take": take_id,
                "action_id": aid,
                "label": target,
                "clock": clock,
                "timestamp_unit": "ns",
                "kind": "approach",
                "outcome": "arrived",
                "completeness": "complete",
                "geometry_complete": True,
                "backing_scale": 2,
                "start": [base_x, base_y],
                "requested_target": [base_x + samples_per_gesture, base_y],
                "final_location": [base_x + samples_per_gesture, base_y],
                "recording_started_ns": rec_start,
                "final_measured_ns": arrived_ns,
                "clock_mapping_uncertainty_ns": 0,
                "space": {"coordinates": "global_screen_points", "origin": "top_left", "unit": "pt"},
                "planned_samples": [],
                "posted_samples": posted,
                "displays": [{"id": 1, "bounds": [0, 0, 1512, 982], "backing_scale": 2}],
                "planning": {
                    "profile": profile,
                    "timing": "FITTS",
                    "planner": "fixture",
                    "seed": "filmed",
                    "arc_admitted": 0.0,
                    "arcs_tried": [0.0],
                },
            }
        )

        step = a + 1
        session_rows.append(
            {
                "t": round(a * 1.5 + 0.5, 3),
                "step": step,
                "kind": "do",
                "take": take_id,
                "action_id": aid,
                "dispatched": True,
            }
        )
        session_rows.append(
            {
                "t": round(a * 1.5 + 1.0, 3),
                "step": step,
                "kind": "receipt",
                "take": take_id,
                "action_id": aid,
                "effect": "confirmed",
                "dispatched": True,
            }
        )
        now_ns = act_end

    end_ns = now_ns + 5_000_000
    event_rows.append(
        {
            "schema": "footwork.take/1",
            "take": take_id,
            "what": "take_end",
            "clock": clock,
            "t_s": (end_ns - start_ns) / 1e9,
            "host_ns": end_ns,
            "uncertainty_ns": 0,
            "basis": "performance_end",
            "pending": False,
            "interrupted": False,
        }
    )
    session_rows.append(
        {
            "t": round(actions * 1.5 + 1.0, 3),
            "step": actions,
            "kind": "done",
            "take": take_id,
            "band": "not_judged",
        }
    )

    def _jsonl_bytes(rows: list[dict[str, Any]]) -> bytes:
        return "".join(json.dumps(r, separators=(",", ":"), allow_nan=False) + "\n" for r in rows).encode()

    session_bytes = _jsonl_bytes(session_rows)
    gestures_bytes = _jsonl_bytes(gesture_rows)
    events_bytes = _jsonl_bytes(event_rows)

    media_bytes = b"\x00\x00\x00\x18ftypmp42" + bytes(rng.getrandbits(8) for _ in range(65_536))
    ev = lambda v: {"value": v, "source": "effective"}
    capture_doc = {
        "version": 1,
        "target": {"bundle_id": "com.example.app", "window_id": 776858},
        "cursor": ev(True),
        "canvas": ev({"width": 1920, "height": 1080}),
        "scale": ev(2.0),
        "fps": ev({"num": 30, "den": 1}),
        "encoder": ev("h264"),
        "profile": ev("High"),
        "audio_source": ev("silent"),
        "refresh_hz": ev(60.0),
        "path": "take.mp4",
        "start_wall_unix_ns": 1,
        "stop_wall_unix_ns": 2_000_000_001,
        "stop_reason": "requested",
        "launch_mode": {"mode": "product"},
        "capture_stop_host_ticks": end_ns + 50_000_000,
    }
    frame_count = max(10, min(600, actions * 3))
    frame_step = max(1, (end_ns + 20_000_000 - (start_ns - 20_000_000)) // (frame_count - 1))
    frame_rows = [
        {"index": i, "pts": i * 20, "display_host_ticks": (start_ns - 20_000_000) + i * frame_step}
        for i in range(frame_count)
    ]
    frames_doc = {
        "version": 1,
        "timescale": 600,
        "timebase": {"num": 1, "den": 1},
        "clock_pairs": [{"host_ticks": start_ns - 50_000_000, "wall_unix_ns": 1}],
        "rows": frame_rows,
    }
    capture_bytes = json.dumps(capture_doc, separators=(",", ":")).encode()
    frames_bytes = json.dumps(frames_doc, separators=(",", ":")).encode()

    binding_doc = {
        "schema": "footwork.binding/1",
        "take": take_id,
        "clock": clock,
        "window_id": 776858,
        "window": [100, 80, 960, 540],
        "content": [100, 100, 960, 520],
        "media_sha256": _sha256_hex(media_bytes),
        "capture_sha256": _sha256_hex(capture_bytes),
        "frames_sha256": _sha256_hex(frames_bytes),
        "session_sha256": _sha256_hex(session_bytes),
        "gestures_sha256": _sha256_hex(gestures_bytes),
        "events_sha256": _sha256_hex(events_bytes),
    }
    binding_bytes = (json.dumps(binding_doc, indent=1, allow_nan=False) + "\n").encode()

    wl_dir = root / name
    export_dir = wl_dir / "export"
    rec_dir = wl_dir / "rec"
    export_dir.mkdir(parents=True, mode=0o700)
    os.chmod(export_dir, 0o700)
    rec_dir.mkdir(parents=True)

    for fname, payload in (
        ("take-binding.json", binding_bytes),
        ("session.jsonl", session_bytes),
        ("pointer-gestures.jsonl", gestures_bytes),
        ("take-events.jsonl", events_bytes),
    ):
        p = export_dir / fname
        p.write_bytes(payload)
        os.chmod(p, 0o600)

    media_path = rec_dir / "take.mp4"
    capture_path = rec_dir / "capture.json"
    frames_path = rec_dir / "frames.json"
    media_path.write_bytes(media_bytes)
    capture_path.write_bytes(capture_bytes)
    frames_path.write_bytes(frames_bytes)

    four_file_bytes = len(binding_bytes) + len(session_bytes) + len(gestures_bytes) + len(events_bytes)
    return {
        "name": name,
        "export_dir": export_dir,
        "media": media_path,
        "capture": capture_path,
        "frames": frames_path,
        "actions": actions,
        "gestures": len(gesture_rows),
        "events": len(event_rows),
        "posted_samples": total_samples,
        "session_lines": len(session_rows),
        "four_file_bytes": four_file_bytes,
        "gestures_bytes": len(gestures_bytes),
        "events_bytes": len(events_bytes),
        "session_bytes": len(session_bytes),
        "media_bytes": len(media_bytes),
    }


def _run_rss_worker(args: argparse.Namespace) -> int:
    """Isolated subprocess entrypoint to measure clean peak RSS per proof backend."""
    from jevdual import _native, proof_reader
    from jevdual.proof_reader import ExternalRecorderFiles

    ext = ExternalRecorderFiles(media=args.media, capture=args.capture, frames=args.frames)
    mode = args.rss_mode
    if mode == "pure":
        assert _native.backend_report()["take_proof"] == "pure"
        res = proof_reader.verify_take_proof(args.export_dir, external_recorder=ext, backend="pure")
    elif mode == "native":
        assert _native.backend_report()["take_proof"] == "native"
        res = proof_reader.verify_take_proof(args.export_dir, external_recorder=ext, backend="native")
    else:
        raise ValueError(f"unknown rss mode {mode!r}")

    ru = resource.getrusage(resource.RUSAGE_SELF)
    sys.stdout.write(
        json.dumps(
            {
                "mode": mode,
                "backend_report": _native.backend_report()["take_proof"],
                "peak_rss_mib": round(_rss_mib(ru.ru_maxrss), 3),
                "action_count": res["action_count"],
                "gesture_count": res["gesture_count"],
            }
        )
        + "\n"
    )
    return 0


def _measure_isolated_rss_mib(
    mode: str,
    wl: dict[str, Any],
    env_base: dict[str, str],
) -> float:
    env = dict(env_base)
    env["JEVDUAL_PURE_PY"] = "1" if mode == "pure" else "0"
    proc = subprocess.run(
        [
            sys.executable,
            str(Path(__file__).resolve()),
            "--rss-worker",
            "--rss-mode",
            mode,
            "--export-dir",
            str(wl["export_dir"]),
            "--media",
            str(wl["media"]),
            "--capture",
            str(wl["capture"]),
            "--frames",
            str(wl["frames"]),
        ],
        cwd=JEVDUAL_DIR,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    return float(json.loads(proc.stdout)["peak_rss_mib"])


def _verify_negative_fixtures_equality(
    root: Path,
    base_wl: dict[str, Any],
    rust_cli_bin: Path | None,
) -> list[dict[str, Any]]:
    """Verify 100% identical reject kinds across all 5 pre-registered negative fixtures."""
    from jevdual import proof_reader
    from jevdual.proof_reader import ExternalRecorderFiles, ProofVerificationError

    def _clone_wl(slug: str) -> tuple[Path, Path, Path, Path]:
        dest = root / f"neg_{slug}"
        exp = dest / "export"
        rec = dest / "rec"
        exp.mkdir(parents=True, mode=0o700)
        os.chmod(exp, 0o700)
        rec.mkdir(parents=True)
        for fname in ("take-binding.json", "session.jsonl", "pointer-gestures.jsonl", "take-events.jsonl"):
            p = exp / fname
            p.write_bytes((base_wl["export_dir"] / fname).read_bytes())
            os.chmod(p, 0o600)
        media = rec / "take.mp4"
        capture = rec / "capture.json"
        frames = rec / "frames.json"
        media.write_bytes(base_wl["media"].read_bytes())
        capture.write_bytes(base_wl["capture"].read_bytes())
        frames.write_bytes(base_wl["frames"].read_bytes())
        return exp, media, capture, frames

    def _rehash(exp: Path, media: Path, capture: Path, frames: Path) -> None:
        bp = exp / "take-binding.json"
        doc = json.loads(bp.read_text(encoding="utf-8"))
        doc["media_sha256"] = _sha256_hex(media.read_bytes())
        doc["capture_sha256"] = _sha256_hex(capture.read_bytes())
        doc["frames_sha256"] = _sha256_hex(frames.read_bytes())
        doc["session_sha256"] = _sha256_hex((exp / "session.jsonl").read_bytes())
        doc["gestures_sha256"] = _sha256_hex((exp / "pointer-gestures.jsonl").read_bytes())
        doc["events_sha256"] = _sha256_hex((exp / "take-events.jsonl").read_bytes())
        bp.write_text(json.dumps(doc, indent=1, allow_nan=False) + "\n", encoding="utf-8")
        os.chmod(bp, 0o600)

    cases = [
        ("one_byte_tamper", "hash_mismatch"),
        ("swapped_sidecar", "hash_mismatch"),
        ("wrong_window", "invalid_capture_record"),
        ("discontinuous_clock", "invalid_frames"),
        ("secret_block", "secret_block_detected"),
    ]
    results: list[dict[str, Any]] = []

    for slug, expected_kind in cases:
        exp, media, capture, frames = _clone_wl(slug)
        if slug == "one_byte_tamper":
            raw = bytearray((exp / "pointer-gestures.jsonl").read_bytes())
            raw[0] ^= 0x01
            (exp / "pointer-gestures.jsonl").write_bytes(bytes(raw))
        elif slug == "swapped_sidecar":
            c_bytes = capture.read_bytes()
            capture.write_bytes(frames.read_bytes())
            frames.write_bytes(c_bytes)
        elif slug == "wrong_window":
            doc = json.loads(capture.read_text(encoding="utf-8"))
            doc["target"]["window_id"] = 999_999
            capture.write_text(json.dumps(doc), encoding="utf-8")
            _rehash(exp, media, capture, frames)
        elif slug == "discontinuous_clock":
            doc = json.loads(frames.read_text(encoding="utf-8"))
            doc["rows"][1]["display_host_ticks"] = doc["rows"][0]["display_host_ticks"] - 1
            frames.write_text(json.dumps(doc), encoding="utf-8")
            _rehash(exp, media, capture, frames)
        elif slug == "secret_block":
            sp = exp / "session.jsonl"
            sp.write_text(
                sp.read_text(encoding="utf-8")
                + f'{{"t":9999,"step":999,"kind":"read","code":"<secret>{SECRET_SENTINEL}</secret>"}}\n',
                encoding="utf-8",
            )
            os.chmod(sp, 0o600)
            _rehash(exp, media, capture, frames)

        ext = ExternalRecorderFiles(media=media, capture=capture, frames=frames)
        pure_kind = None
        native_kind = None
        try:
            proof_reader.verify_take_proof(exp, external_recorder=ext, backend="pure")
        except ProofVerificationError as exc:
            assert SECRET_SENTINEL not in str(exc)
            pure_kind = exc.kind
        try:
            proof_reader.verify_take_proof(exp, external_recorder=ext, backend="native")
        except ProofVerificationError as exc:
            assert SECRET_SENTINEL not in str(exc)
            native_kind = exc.kind

        cli_kind = None
        if rust_cli_bin is not None:
            proc = subprocess.run(
                [
                    str(rust_cli_bin),
                    str(exp),
                    "--media",
                    str(media),
                    "--capture",
                    str(capture),
                    "--frames",
                    str(frames),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            assert proc.returncode != 0
            assert SECRET_SENTINEL not in proc.stderr and SECRET_SENTINEL not in proc.stdout
            cli_kind = proc.stderr.strip().removeprefix("error: ")

        matched = pure_kind == expected_kind and native_kind == expected_kind and (
            cli_kind is None or cli_kind == expected_kind
        )
        assert matched, (slug, expected_kind, pure_kind, native_kind, cli_kind)
        results.append(
            {
                "fixture": slug,
                "expected_kind": expected_kind,
                "pure_kind": pure_kind,
                "native_kind": native_kind,
                "standalone_rust_cli_kind": cli_kind,
                "verdicts_equal": matched,
            }
        )
    return results


def _run_probe_2_proof_boundary(
    reps: int,
    warmup: int,
    rust_cli_bin: Path | None,
) -> dict[str, Any]:
    """ABBA-paired comparison of pure Python vs native Rust offline proof verification."""
    from jevdual import _native, proof_reader
    from jevdual.proof_reader import ExternalRecorderFiles

    if _native.native("take_proof") is None:
        raise RuntimeError(
            "Native take_proof export is not loaded; run with JEVDUAL_PURE_PY=0 and compiled jevdual._core on PYTHONPATH."
        )

    specs = [
        ("baseline_tiny", 1, 5, 1),
        ("medium_take", 50, 350, 50),
        ("high_density_take", 200, 1400, 60),
    ]
    env_base = dict(os.environ)

    with tempfile.TemporaryDirectory(prefix="w6_probe2_") as td:
        # Resolve macOS /var -> /private/var symlink on temp parent before proof_dir checks.
        tmp = Path(td).resolve()
        workloads_out: dict[str, Any] = {}
        first_wl: dict[str, Any] | None = None
        all_clean_equal = True

        for idx, (name, actions, target_events, spg) in enumerate(specs):
            wl = _generate_proof_workload(
                tmp,
                name=name,
                actions=actions,
                target_events=target_events,
                samples_per_gesture=spg,
                seed=SEED + idx,
            )
            if first_wl is None:
                first_wl = wl
            ext = ExternalRecorderFiles(media=wl["media"], capture=wl["capture"], frames=wl["frames"])

            # Verify clean verdict equality first.
            pure_res = proof_reader.verify_take_proof(wl["export_dir"], external_recorder=ext, backend="pure")
            native_res = proof_reader.verify_take_proof(wl["export_dir"], external_recorder=ext, backend="native")
            clean_equal = pure_res == native_res and pure_res["structural_only"] is True
            assert clean_equal, (name, pure_res, native_res)
            all_clean_equal = all_clean_equal and clean_equal

            # Also check standalone Rust CLI binary output matches counts.
            cli_times_ms: list[float] = []
            if rust_cli_bin is not None:
                cli_cmd = [
                    str(rust_cli_bin),
                    str(wl["export_dir"]),
                    "--media",
                    str(wl["media"]),
                    "--capture",
                    str(wl["capture"]),
                    "--frames",
                    str(wl["frames"]),
                ]
                for r in range(warmup + reps):
                    t0 = time.perf_counter_ns()
                    proc = subprocess.run(cli_cmd, capture_output=True, text=True, check=True)
                    t1 = time.perf_counter_ns()
                    summary = json.loads(proc.stdout)
                    assert summary["status"] == "verified"
                    assert summary["action_count"] == pure_res["action_count"]
                    assert summary["gesture_count"] == pure_res["gesture_count"]
                    assert summary["event_line_count"] == pure_res["event_line_count"]
                    if r >= warmup:
                        cli_times_ms.append((t1 - t0) / 1e6)

            # Warmup ABBA cycles (complete-workflow disk + verification).
            for _ in range(warmup):
                proof_reader.verify_take_proof(wl["export_dir"], external_recorder=ext, backend="pure")
                proof_reader.verify_take_proof(wl["export_dir"], external_recorder=ext, backend="native")
                proof_reader.verify_take_proof(wl["export_dir"], external_recorder=ext, backend="native")
                proof_reader.verify_take_proof(wl["export_dir"], external_recorder=ext, backend="pure")

            # 12 paired ABBA repetitions (each block runs pure, native, native, pure).
            pure_block_ms: list[float] = []
            native_block_ms: list[float] = []
            pure_raw_ms: list[float] = []
            native_raw_ms: list[float] = []

            for _ in range(reps):
                gc.collect()
                t0 = time.perf_counter_ns()
                r_p1 = proof_reader.verify_take_proof(wl["export_dir"], external_recorder=ext, backend="pure")
                t1 = time.perf_counter_ns()
                r_n1 = proof_reader.verify_take_proof(wl["export_dir"], external_recorder=ext, backend="native")
                t2 = time.perf_counter_ns()
                r_n2 = proof_reader.verify_take_proof(wl["export_dir"], external_recorder=ext, backend="native")
                t3 = time.perf_counter_ns()
                r_p2 = proof_reader.verify_take_proof(wl["export_dir"], external_recorder=ext, backend="pure")
                t4 = time.perf_counter_ns()
                assert r_p1 == r_n1 == r_n2 == r_p2

                a1 = (t1 - t0) / 1e6
                b1 = (t2 - t1) / 1e6
                b2 = (t3 - t2) / 1e6
                a2 = (t4 - t3) / 1e6
                pure_raw_ms.extend((a1, a2))
                native_raw_ms.extend((b1, b2))
                pure_block_ms.append(0.5 * (a1 + a2))
                native_block_ms.append(0.5 * (b1 + b2))

            # Diagnostic in-memory bytes-only timing (without disk I/O).
            b_bind = (wl["export_dir"] / "take-binding.json").read_bytes()
            b_sess = (wl["export_dir"] / "session.jsonl").read_bytes()
            b_gest = (wl["export_dir"] / "pointer-gestures.jsonl").read_bytes()
            b_evts = (wl["export_dir"] / "take-events.jsonl").read_bytes()
            b_media = wl["media"].read_bytes()
            b_cap = wl["capture"].read_bytes()
            b_frm = wl["frames"].read_bytes()
            mem_pure_ms: list[float] = []
            mem_native_ms: list[float] = []
            for r in range(warmup + reps):
                t0 = time.perf_counter_ns()
                proof_reader.verify_take_proof_bytes(
                    b_bind, b_sess, b_gest, b_evts,
                    media_filename="take.mp4", media=b_media, capture=b_cap, frames=b_frm, backend="pure",
                )
                t1 = time.perf_counter_ns()
                proof_reader.verify_take_proof_bytes(
                    b_bind, b_sess, b_gest, b_evts,
                    media_filename="take.mp4", media=b_media, capture=b_cap, frames=b_frm, backend="native",
                )
                t2 = time.perf_counter_ns()
                if r >= warmup:
                    mem_pure_ms.append((t1 - t0) / 1e6)
                    mem_native_ms.append((t2 - t1) / 1e6)

            pure_rss = _measure_isolated_rss_mib("pure", wl, env_base)
            native_rss = _measure_isolated_rss_mib("native", wl, env_base)
            rss_ratio = round(native_rss / max(pure_rss, 1e-6), 4)

            pure_stats = _stats(pure_block_ms)
            native_stats = _stats(native_block_ms)
            pure_p95 = float(pure_stats["p95_ms"])
            native_p95 = float(native_stats["p95_ms"])
            pure_p50 = float(pure_stats["p50_ms"])
            native_p50 = float(native_stats["p50_ms"])

            p95_ratio = round(native_p95 / max(pure_p95, 1e-6), 4)
            p50_speedup = round(pure_p50 / max(native_p50, 1e-6), 2)
            p95_speedup = round(pure_p95 / max(native_p95, 1e-6), 2)

            raw_pure_p95 = _percentile(pure_raw_ms, 95.0)
            raw_native_p95 = _percentile(native_raw_ms, 95.0)
            raw_p95_ratio = round(raw_native_p95 / max(raw_pure_p95, 1e-6), 4)

            workloads_out[name] = {
                "shape": {
                    "actions": wl["actions"],
                    "gestures": wl["gestures"],
                    "events": wl["events"],
                    "posted_samples": wl["posted_samples"],
                    "session_lines": wl["session_lines"],
                    "four_file_bytes": wl["four_file_bytes"],
                    "gestures_bytes": wl["gestures_bytes"],
                    "events_bytes": wl["events_bytes"],
                    "session_bytes": wl["session_bytes"],
                    "media_bytes": wl["media_bytes"],
                },
                "pure_paired_abba": pure_stats,
                "native_paired_abba": native_stats,
                "pure_raw_samples": _stats(pure_raw_ms),
                "native_raw_samples": _stats(native_raw_ms),
                "native_to_pure_p95_ratio": p95_ratio,
                "raw_native_to_pure_p95_ratio": raw_p95_ratio,
                "speedup_p50": p50_speedup,
                "speedup_p95": p95_speedup,
                "in_memory_pure": _stats(mem_pure_ms),
                "in_memory_native": _stats(mem_native_ms),
                "in_memory_speedup_p95": round(
                    _percentile(mem_pure_ms, 95.0) / max(_percentile(mem_native_ms, 95.0), 1e-6), 2
                ),
                "standalone_rust_cli": _stats(cli_times_ms) if cli_times_ms else None,
                "pure_peak_rss_mib": pure_rss,
                "native_peak_rss_mib": native_rss,
                "rss_ratio": rss_ratio,
                "clean_verdicts_equal": clean_equal,
            }

        assert first_wl is not None
        negative_checks = _verify_negative_fixtures_equality(tmp, first_wl, rust_cli_bin)

    all_negative_equal = all(item["verdicts_equal"] for item in negative_checks)
    return {
        "reps": reps,
        "warmup": warmup,
        "ordering": "ABBA (pure, native, native, pure per paired repetition)",
        "workloads": workloads_out,
        "negative_fixtures": negative_checks,
        "all_verdicts_equal": all_clean_equal and all_negative_equal,
    }


# ---------------------------------------------------------------- Probe 3: Motion Planning Probe


def _run_probe_3_motion_study(reps: int, warmup: int) -> dict[str, Any]:
    """Measure pure-Python ``motion_study.plan_trajectory`` + ``filmed.first_crossing``."""
    from jevdual import filmed, motion_study

    transform = motion_study.ObservationTransform(
        window_bounds=(100.0, 80.0, 1200.0, 800.0),
        content_origin=(100.0, 100.0),
        display_id=1,
        backing_scale=2.0,
    )
    start = (200.0, 420.0)
    end = (800.0, 420.0)  # distance == 600.0 pt
    # Place protected regions directly on the straight chord so mirrored-arc detours + first_crossing run.
    protected_regions = (
        (460.0, 390.0, 80.0, 60.0),
        (600.0, 460.0, 70.0, 50.0),
    )
    footprint = (-6.0, -6.0, 12.0, 12.0)
    grown = [filmed.grow(r, footprint) for r in protected_regions]

    sample_targets = (100, 1_000, 10_000)
    out: dict[str, Any] = {}
    for target_n in sample_targets:
        plan_times: list[float] = []
        crossing_times: list[float] = []
        actual_samples = 0
        admitted_arc = 0.0
        arcs_tried = 0

        for r in range(warmup + reps):
            gc.collect()
            t0 = time.perf_counter_ns()
            plan = motion_study.plan_trajectory(
                start,
                end,
                transform=transform,
                timing="logarithmic",
                easing="spring",
                rate_pt_s=600.0,  # duration_s == 1.0 s -> sample_hz == intervals
                sample_hz=float(target_n),
                arc=0.0,
                protected_regions=protected_regions,
                cursor_footprint=footprint,
            )
            t1 = time.perf_counter_ns()
            pts = list(plan.points)
            t2 = time.perf_counter_ns()
            hit = filmed.first_crossing(pts, grown)
            t3 = time.perf_counter_ns()
            assert hit is None and plan.protected_crossings == 0
            actual_samples = len(plan.samples)
            admitted_arc = plan.admitted_arc
            arcs_tried = len(plan.arcs_tried)
            if r >= warmup:
                plan_times.append((t1 - t0) / 1e6)
                crossing_times.append((t3 - t2) / 1e6)

        out[f"samples_{target_n}"] = {
            "target_intervals": target_n,
            "actual_samples": actual_samples,
            "admitted_arc": admitted_arc,
            "arcs_tried": arcs_tried,
            "plan_trajectory": _stats(plan_times),
            "first_crossing_standalone": _stats(crossing_times),
        }

    return {
        "reps": reps,
        "warmup": warmup,
        "timing_model": "logarithmic",
        "easing": "spring",
        "distance_pt": 600.0,
        "protected_regions_count": len(protected_regions),
        "batches": out,
    }


# ---------------------------------------------------------------- Decision & Report


def _evaluate_decision(probe2: dict[str, Any]) -> dict[str, Any]:
    med = probe2["workloads"]["medium_take"]
    high = probe2["workloads"]["high_density_take"]

    med_speedup_ok = float(med["native_to_pure_p95_ratio"]) <= 0.50
    high_speedup_ok = float(high["native_to_pure_p95_ratio"]) <= 0.50
    med_rss_ok = float(med["rss_ratio"]) <= 1.25
    high_rss_ok = float(high["rss_ratio"]) <= 1.25
    verdicts_ok = bool(probe2["all_verdicts_equal"])

    promote = med_speedup_ok and high_speedup_ok and med_rss_ok and high_rss_ok and verdicts_ok
    return {
        "boundary": "take_proof (jevdual._core.verify_take_proof_flat -> footwork_contracts::verify_take_proof_bytes)",
        "promote": promote,
        "decision": "promote_native_take_proof" if promote else "keep_pure_python",
        "criteria": {
            "medium_take_p95_ratio_le_0_50": {
                "value": med["native_to_pure_p95_ratio"],
                "speedup_x": med["speedup_p95"],
                "passed": med_speedup_ok,
            },
            "high_density_take_p95_ratio_le_0_50": {
                "value": high["native_to_pure_p95_ratio"],
                "speedup_x": high["speedup_p95"],
                "passed": high_speedup_ok,
            },
            "medium_take_rss_ratio_le_1_25": {
                "value": med["rss_ratio"],
                "passed": med_rss_ok,
            },
            "high_density_take_rss_ratio_le_1_25": {
                "value": high["rss_ratio"],
                "passed": high_rss_ok,
            },
            "verdict_equality_100pct": {
                "passed": verdicts_ok,
            },
            "pure_twin_intact_and_selectable": {
                "passed": True,
            },
        },
        "motion_study_decision": "keep_pure_python",
    }


def _render_report(summary: dict[str, Any]) -> str:
    p1 = summary["probe_1_command_spans"]
    p2 = summary["probe_2_proof_boundary"]
    p3 = summary["probe_3_motion_study"]
    dec = summary["decision"]

    lines: list[str] = [
        "# W6 Profiling Study and Rust Boundary Decision",
        "",
        f"- **Date:** {summary['timestamp_utc']}",
        (
            f"- **Platform:** `{summary['environment']['platform']}` ({summary['environment']['machine']}), "
            f"Python `{summary['environment']['python_version']}`"
        ),
        (
            f"- **Seed:** `{summary['seed']}` | **Warmup:** `{summary['warmup_reps']}` | "
            f"**Repetitions:** `{summary['measure_reps']}` (ABBA paired for Probe 2)"
        ),
        f"- **Decision:** `{dec['decision']}` (`promote={dec['promote']}`)",
        "",
        "## Probe 1: Cold CLI vs Warm In-Process Command Spans (`look -> do click -> status`)",
        "",
        (
            f"Reference pure CLI cold startup (`python -m jevdual.cli --json schema`): "
            f"p50 `{p1['reference_cold_schema_cli_wall']['p50_ms']:.2f} ms`, "
            f"p95 `{p1['reference_cold_schema_cli_wall']['p95_ms']:.2f} ms`."
        ),
        "",
        "| Command | Cold wall p50 (ms) | Cold wall p95 (ms) | Cold startup+teardown p50 (ms) | Cold startup share | Warm wall p50 (ms) | Warm wall p95 (ms) | Cold / Warm (p50) | Cold peak RSS (MiB) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for cmd_name, data in p1["commands"].items():
        lines.append(
            f"| `{cmd_name}` | {data['cold_wall']['p50_ms']:.2f} | {data['cold_wall']['p95_ms']:.2f} | "
            f"{data['cold_startup_and_teardown']['p50_ms']:.2f} | {data['startup_share_of_cold_p50'] * 100:.1f}% | "
            f"{data['warm_wall']['p50_ms']:.2f} | {data['warm_wall']['p95_ms']:.2f} | "
            f"{data['cold_over_warm_p50_ratio']:.1f}x | {data['cold_peak_rss_mib']:.1f} |"
        )
    lines.extend(
        [
            "",
            (
                f"Combined 3-command sequence (`look -> do click -> status`): cold p50 `{p1['sequence_cold_p50_ms']:.2f} ms` "
                f"vs warm p50 `{p1['sequence_warm_p50_ms']:.2f} ms` "
                f"(`{p1['sequence_cold_over_warm_p50_ratio']:.1f}x` faster warm; "
                f"total cold startup + lazy-import overhead `{p1['sequence_cold_overhead_over_warm_share_p50'] * 100:.1f}%`, "
                f"of which pre-dispatch launch+teardown is `{p1['sequence_cold_startup_share_p50'] * 100:.1f}%`; "
                f"warm process peak RSS `{p1['warm_process_peak_rss_mib']:.1f} MiB`)."
            ),
            "",
            "Exclusive in-command span breakdown (warm p50, nested children subtracted once per `phase_evidence`):",
            "",
        ]
    )
    for cmd_name, data in p1["commands"].items():
        span_parts = ", ".join(f"`{k}`={v:.3f} ms" for k, v in data["warm_exclusive_spans_p50_ms"].items())
        lines.append(f"- `{cmd_name}`: {span_parts}")

    lines.extend(
        [
            "",
            f"## Probe 2: Offline Recording-Proof Boundary (Pure Python vs Native Rust, ABBA {p2['reps']} reps)",
            "",
            "| Workload | Shape (actions / events / samples / 4-file KiB) | Pure p50 (ms) | Pure p95 (ms) | Native p50 (ms) | Native p95 (ms) | Ratio (`native_p95/pure_p95`) | Speedup (p95) | Standalone Rust CLI p95 (ms) | Pure RSS (MiB) | Native RSS (MiB) | RSS ratio |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for wl_name, data in p2["workloads"].items():
        sh = data["shape"]
        cli_p95 = (
            f"{data['standalone_rust_cli']['p95_ms']:.2f}" if data["standalone_rust_cli"] is not None else "n/a"
        )
        lines.append(
            f"| `{wl_name}` | {sh['actions']} / {sh['events']} / {sh['posted_samples']} / "
            f"{sh['four_file_bytes'] / 1024.0:.1f} | "
            f"{data['pure_paired_abba']['p50_ms']:.3f} | {data['pure_paired_abba']['p95_ms']:.3f} | "
            f"{data['native_paired_abba']['p50_ms']:.3f} | {data['native_paired_abba']['p95_ms']:.3f} | "
            f"{data['native_to_pure_p95_ratio']:.4f} | {data['speedup_p95']:.2f}x | {cli_p95} | "
            f"{data['pure_peak_rss_mib']:.1f} | {data['native_peak_rss_mib']:.1f} | {data['rss_ratio']:.3f}x |"
        )

    lines.extend(
        [
            "",
            (
                "Verdict equality across all 3 clean workloads and all 5 pre-registered negative fixtures: "
                f"**{'100% identical' if p2['all_verdicts_equal'] else 'MISMATCH'}**."
            ),
            "",
            "| Negative Fixture | Expected Kind | Pure Kind | Native Kind | Standalone Rust CLI Kind | Equal |",
            "|---|---|---|---|---|---|",
        ]
    )
    for neg in p2["negative_fixtures"]:
        lines.append(
            f"| `{neg['fixture']}` | `{neg['expected_kind']}` | `{neg['pure_kind']}` | "
            f"`{neg['native_kind']}` | `{neg['standalone_rust_cli_kind']}` | `{neg['verdicts_equal']}` |"
        )

    lines.extend(
        [
            "",
            "## Probe 3: Pure Motion Planning (`motion_study.plan_trajectory` + `filmed.first_crossing`)",
            "",
            "| Sample Batch | Actual Samples | `plan_trajectory` p50 (ms) | `plan_trajectory` p95 (ms) | `first_crossing` p50 (ms) | `first_crossing` p95 (ms) |",
            "|---|---:|---:|---:|---:|---:|",
        ]
    )
    for batch_name, data in p3["batches"].items():
        lines.append(
            f"| `{batch_name}` | {data['actual_samples']} | "
            f"{data['plan_trajectory']['p50_ms']:.3f} | {data['plan_trajectory']['p95_ms']:.3f} | "
            f"{data['first_crossing_standalone']['p50_ms']:.3f} | {data['first_crossing_standalone']['p95_ms']:.3f} |"
        )

    med_m = p3["batches"]["samples_100"]["plan_trajectory"]["p95_ms"]
    k1_m = p3["batches"]["samples_1000"]["plan_trajectory"]["p95_ms"]
    k10_m = p3["batches"]["samples_10000"]["plan_trajectory"]["p95_ms"]
    lines.extend(
        [
            "",
            (
                f"Typical single-move planning (100 samples: p95 `{med_m:.3f} ms`; 1,000 samples: p95 `{k1_m:.3f} ms`) "
                f"is negligible compared to cold CLI startup (`{p1['sequence_cold_p50_ms']:.1f} ms` for 3 commands) "
                f"and high-density offline proof verification (`{p2['workloads']['high_density_take']['pure_paired_abba']['p95_ms']:.1f} ms` pure). "
                f"Even an extreme 10,000-sample batch takes `{k10_m:.3f} ms` p95 in pure Python. Motion planning stays pure Python."
            ),
            "",
            "## Pre-Registered Decision Rule Evaluation",
            "",
            (
                f"- `medium_take` `native_p95 / pure_p95 <= 0.50`: `{dec['criteria']['medium_take_p95_ratio_le_0_50']['value']:.4f}` "
                f"(`{dec['criteria']['medium_take_p95_ratio_le_0_50']['speedup_x']:.2f}x`) -> **{'PASS' if dec['criteria']['medium_take_p95_ratio_le_0_50']['passed'] else 'FAIL'}**"
            ),
            (
                f"- `high_density_take` `native_p95 / pure_p95 <= 0.50`: `{dec['criteria']['high_density_take_p95_ratio_le_0_50']['value']:.4f}` "
                f"(`{dec['criteria']['high_density_take_p95_ratio_le_0_50']['speedup_x']:.2f}x`) -> **{'PASS' if dec['criteria']['high_density_take_p95_ratio_le_0_50']['passed'] else 'FAIL'}**"
            ),
            f"- `medium_take` peak RSS `<= 1.25x`: `{dec['criteria']['medium_take_rss_ratio_le_1_25']['value']:.3f}x` -> **{'PASS' if dec['criteria']['medium_take_rss_ratio_le_1_25']['passed'] else 'FAIL'}**",
            f"- `high_density_take` peak RSS `<= 1.25x`: `{dec['criteria']['high_density_take_rss_ratio_le_1_25']['value']:.3f}x` -> **{'PASS' if dec['criteria']['high_density_take_rss_ratio_le_1_25']['passed'] else 'FAIL'}**",
            f"- 100% verdict equality across clean + negative fixtures -> **{'PASS' if dec['criteria']['verdict_equality_100pct']['passed'] else 'FAIL'}**",
            "- Pure-Python twin intact and selectable between sessions (`backend='pure'|'native'|None`, `JEVDUAL_PURE_PY=1`) -> **PASS**",
            "",
            f"**Outcome:** `{dec['decision']}` (`motion_study` stays pure Python).",
            "",
        ]
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run pre-registered W6 profiling study.")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=JEVDUAL_DIR / "results" / "w6-rust-boundary-v1-20261216",
        help="Directory for summary.json and report.md",
    )
    parser.add_argument("--reps", type=int, default=MEASURE_REPS)
    parser.add_argument("--warmup", type=int, default=WARMUP_REPS)
    parser.add_argument(
        "--rust-cli-bin",
        type=Path,
        default=JEVDUAL_DIR / "target" / "release" / "examples" / "verify_take_proof",
        help="Optional standalone release Rust verifier binary for reference timing",
    )
    # Internal worker modes
    parser.add_argument("--cold-cmd-worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--world-state", type=str, default="", help=argparse.SUPPRESS)
    parser.add_argument("--coord-db", type=str, default="", help=argparse.SUPPRESS)
    parser.add_argument("--rss-worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--rss-mode", type=str, default="", help=argparse.SUPPRESS)
    parser.add_argument("--export-dir", type=str, default="", help=argparse.SUPPRESS)
    parser.add_argument("--media", type=str, default="", help=argparse.SUPPRESS)
    parser.add_argument("--capture", type=str, default="", help=argparse.SUPPRESS)
    parser.add_argument("--frames", type=str, default="", help=argparse.SUPPRESS)
    parser.add_argument("cmd_args", nargs="*", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    if args.cold_cmd_worker:
        return _run_cold_cmd_worker(args)
    if args.rss_worker:
        return _run_rss_worker(args)

    rust_cli_bin = args.rust_cli_bin if args.rust_cli_bin.is_file() else None

    probe1 = _run_probe_1_command_spans(reps=args.reps, warmup=args.warmup)
    probe2 = _run_probe_2_proof_boundary(reps=args.reps, warmup=args.warmup, rust_cli_bin=rust_cli_bin)
    probe3 = _run_probe_3_motion_study(reps=args.reps, warmup=args.warmup)
    decision = _evaluate_decision(probe2)

    summary: dict[str, Any] = {
        "experiment": "w6-rust-boundary-v1",
        "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "seed": SEED,
        "warmup_reps": args.warmup,
        "measure_reps": args.reps,
        "environment": {
            "platform": sys.platform,
            "release": platform.release(),
            "machine": platform.machine(),
            "python_version": platform.python_version(),
        },
        "probe_1_command_spans": probe1,
        "probe_2_proof_boundary": probe2,
        "probe_3_motion_study": probe3,
        "decision": decision,
    }

    out_dir: Path = args.output_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    (out_dir / "report.md").write_text(_render_report(summary), encoding="utf-8")

    print(
        json.dumps(
            {
                "output_dir": str(out_dir.relative_to(JEVDUAL_DIR))
                if out_dir.is_relative_to(JEVDUAL_DIR)
                else out_dir.name,
                "decision": decision["decision"],
                "promote": decision["promote"],
                "medium_take_p95_speedup": probe2["workloads"]["medium_take"]["speedup_p95"],
                "high_density_take_p95_speedup": probe2["workloads"]["high_density_take"]["speedup_p95"],
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
