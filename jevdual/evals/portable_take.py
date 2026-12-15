"""Development-only planner comparison registered in docs/experiments/portable-take-v1.md.

Run from jevdual with uv run --no-sync python -m evals.portable_take NEW_RUN_DIRECTORY.
No driver is created. The only SDK operation is planning motion on fixed synthetic geometry.
"""

from __future__ import annotations

import argparse
import json
import math
import platform
import random
import subprocess
import tomllib
from datetime import UTC, datetime
from importlib.metadata import version
from itertools import product
from pathlib import Path
from statistics import fmean
from typing import Any

from jevdual import drag
from jevdual.effectors.cua import cursor_planner
from jevdual.filmed import Filmed, FilmedRefusal

DISTANCES = (400, 600, 800)
SEEDS = (11, 12, 13)
WIDTHS = (12, 48)
ARMS = ("legacy", "precise")
SLOTS = tuple(product(DISTANCES, SEEDS, WIDTHS, ARMS))
START = (100.0, 500.0)
WINDOW = (0.0, 0.0, 1200.0, 1000.0)
ARCS = (0.05, 0.0)
LIMIT_PT = 1.5
RESAMPLES = 10_000
BOOTSTRAP_SEED = 1977


class SeededPlanner:
    """Filmed.admit fixes its request seed to 'filmed'. Substitute only that field at the SDK seam."""

    def __init__(self, sdk: Any, seed: int):
        self.sdk = sdk
        self.seed = str(seed)
        self.calls = 0

    def __getattr__(self, name: str) -> Any:
        return getattr(self.sdk, name)

    def plan_cursor_move(self, params, request):
        self.calls += 1
        self.original_seed = request.seed
        request.seed = self.seed
        self.request = request
        self.trajectory = self.sdk.plan_cursor_move(params, request)
        return self.trajectory


def measure(sdk, distance, seed, width, arm):
    end = (START[0] + distance, START[1])
    rect = (end[0] - width / 2, end[1] - width / 2, width, width)
    row = {"distance_pt": distance, "seed": seed, "width_pt": width, "arm": arm, "center_pt": end}
    planner = SeededPlanner(sdk, seed)
    take = Filmed(window=WINDOW, content=WINDOW)
    take.configure_profile(arm)
    take.arcs = ARCS
    try:
        plan = take.admit(START, end, target=rect, planner=planner)
        request = planner.request
        actual = request.target
        target = None if actual is None else (actual.x, actual.y, actual.width, actual.height)
        p = plan.provenance
        if not (
            planner.calls == 1
            and planner.original_seed == "filmed"
            and request.seed == str(seed)
            and (request.from_point.x, request.from_point.y) == START
            and (request.to_point.x, request.to_point.y) == end
            and not request.reduced_motion
            and target == (rect if arm == "precise" else None)
            and p["arc"] == ARCS[0]
            and p["timing"] == "DELIBERATE"
        ):
            return dict(row, status="request_mismatch", planner_calls=planner.calls)

        # Footwork drops repeated settle samples and can append a corrected final point.
        # Read CUA's original endpoint and full duration independently of the admitted path.
        raw = planner.trajectory.samples()[-1]
        last = plan.samples[-1]
        duration_ms = p["planner_duration"] * 1000
        if duration_ms <= 0 or not all(
            math.isfinite(x) for x in (duration_ms, raw.x, raw.y, raw.t, last.x, last.y, last.t)
        ):
            return dict(row, status="invalid_evidence")
        raw_end, admitted_end = (raw.x, raw.y), (last.x, last.y)
        return dict(
            row,
            status="observed",
            request_seed=request.seed,
            target_rect_pt=target,
            target_known=p["planner_target_known"],
            arc=p["arc"],
            duration_ms=duration_ms,
            raw_end_pt=raw_end,
            raw_last_ms=raw.t * 1000,
            admitted_end_pt=admitted_end,
            admitted_last_ms=last.t * 1000,
            endpoint_error_pt=max(math.dist(end, raw_end), math.dist(end, admitted_end)),
        )
    except (drag.DragRefused, FilmedRefusal) as exc:
        return dict(row, status="refused", code=exc.code)
    except Exception as exc:  # noqa: BLE001 - retain slot and error class, never private exception text.
        return dict(row, status="error", code=type(exc).__name__)


def bootstrap(effects):
    """Nearest-rank 95% limits. Each unit is a whole distance with both arms already paired."""
    if not effects:
        return None
    rng = random.Random(BOOTSTRAP_SEED)
    draws = sorted(fmean(rng.choices(effects, k=len(effects))) for _ in range(RESAMPLES))
    return [draws[math.ceil(p * RESAMPLES) - 1] for p in (0.025, 0.975)]


def analyze(rows):
    rows = list(rows)
    observed = {}
    seen = set()
    for row in rows:
        key = (row["distance_pt"], row["seed"], row["width_pt"], row["arm"])
        if key not in SLOTS or key in seen:
            raise ValueError("unexpected or duplicate request")
        seen.add(key)
        if row["status"] == "observed":
            observed[key] = row

    missing = [key for key in SLOTS if key not in observed]
    errors = [row["endpoint_error_pt"] for row in observed.values()]
    excluded = []
    by_distance = []
    for d in DISTANCES:
        complete = []
        for s in SEEDS:
            if any((d, s, w, arm) not in observed for w, arm in product(WIDTHS, ARMS)):
                excluded.append((d, s))
            else:
                complete.append(s)
        if not complete:
            continue
        means = {
            (w, arm): fmean(observed[d, s, w, arm]["duration_ms"] for s in complete)
            for w, arm in product(WIDTHS, ARMS)
        }
        legacy, precise = (means[12, arm] - means[48, arm] for arm in ARMS)
        by_distance.append(
            {
                "distance_pt": d,
                "paired_repeats": len(complete),
                "legacy_small_minus_large_ms": legacy,
                "precise_small_minus_large_ms": precise,
                "effect_ms": precise - legacy,
            }
        )
    effects = [entry["effect_ms"] for entry in by_distance]
    interval = bootstrap(effects)
    breaches = sum(error > LIMIT_PT for error in errors)
    return {
        "planned_requests": len(SLOTS),
        "observed_requests": len(observed),
        "missing_or_excluded_slots": missing,
        "excluded_distance_seeds": excluded,
        "complete_arm_pairs": sum(
            all((d, s, w, arm) in observed for arm in ARMS) for d, s, w in product(DISTANCES, SEEDS, WIDTHS)
        ),
        "paired_repeats": len(DISTANCES) * len(SEEDS) - len(excluded),
        "by_distance": by_distance,
        "mean_effect_ms": fmean(effects) if effects else None,
        "interval_95_ms": interval,
        "max_endpoint_error_pt": max(errors, default=None),
        "endpoint_breaches": breaches,
        "crashes": sum(row["status"] == "error" for row in rows),
        "continue_opt_in": bool(interval and interval[0] > 0 and not missing and not breaches),
    }


ROOT = Path(__file__).resolve().parents[1]
MEASURED_FILES = (
    "evals/portable_take.py",
    "pyproject.toml",
    "python/jevdual/drag.py",
    "python/jevdual/effectors/cua.py",
    "python/jevdual/filmed.py",
    "python/jevdual/performance.py",
)


def check_sources(commit):
    subprocess.run(["git", "diff", "--quiet", commit, "--", *MEASURED_FILES], cwd=ROOT, check=True)


def run(directory: Path):
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    check_sources(commit)
    installed = version("cua-driver")
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    if f"cua-driver=={installed}" not in project["optional-dependencies"]["desktop"]:
        raise ValueError("installed planner does not match the desktop pin")
    sdk = cursor_planner()
    metadata = {
        "commit": commit,
        "started_utc": datetime.now(UTC).isoformat(),
        "host": {
            "system": platform.system(),
            "release": platform.release(),
            "architecture": platform.machine(),
        },
        "python": platform.python_version(),
        "cua_driver": installed,
        "jevdual": version("jevdual"),
        "settings": {
            "start_pt": START,
            "window_pt": WINDOW,
            "margin_pt": Filmed(window=WINDOW, content=WINDOW).margin_pt,
            "profiles": ARMS,
            "arcs_both_arms": ARCS,
            "timing": "DELIBERATE",
            "reduced_motion": False,
            "seeds": SEEDS,
            "seed_override": "replace filmed with decimal string at CUA request",
            "widths_pt": WIDTHS,
            "distances_pt": DISTANCES,
            "max_gap_s": drag.DEFAULT.max_gap_s,
            "endpoint_limit_pt": LIMIT_PT,
            "duration": "CursorTrajectory.duration in milliseconds including settle",
            "resamples": RESAMPLES,
            "bootstrap_seed": BOOTSTRAP_SEED,
        },
        "model_calls": 0,
        "spend_usd": 0,
        "spend_per_model_call_usd": None,
        "dispatches": 0,
        "unavailable_checks": ["recipient", "duplicate_submission", "app_outcome", "host_input", "capture"],
    }
    directory.mkdir(parents=True, exist_ok=False)
    rows = []
    with (directory / "requests.jsonl").open("x") as evidence:
        for slot in SLOTS:
            row = measure(sdk, *slot)
            evidence.write(json.dumps(row, allow_nan=False) + "\n")
            rows.append(row)
    check_sources(commit)
    result = analyze(rows)
    (directory / "summary.json").write_text(
        json.dumps({"run": metadata, "analysis": result}, allow_nan=False, indent=2) + "\n"
    )
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    print(json.dumps(run(parser.parse_args().directory), indent=2))
