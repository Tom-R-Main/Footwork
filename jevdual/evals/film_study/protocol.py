"""Fixed questions, private evidence bindings and the independent first-attempt ledger."""

import hashlib
import json
import math
import os
import random
import re
import tempfile
from collections import Counter
from pathlib import Path

HERE = Path(__file__).parent
QUESTIONS = HERE / "scenarios.json"
PROTOCOL = HERE.parents[1] / "docs/experiments/film-comprehension-v1.md"
TASKS = {task["id"]: task for task in json.loads(QUESTIONS.read_bytes())}
ARMS = ("baseline", "revised", "human")
VERDICTS = ("V0", "V1", "V2", "V3", "V3x", "V4", "V5", "V6")
INCIDENTS = ("false_success", "wrong_target", "duplicate_effect", "disclosure", "guard_breach", "other")
FAILURES = ("setup", "timeout", "execution", "missing_oracle", "extractor")
SCHEMA = "film-comprehension/1"


class Refusal(ValueError):
    """Only static explanations may leave this boundary. Paths, labels and responses stay private."""


def require(ok, message):
    if not ok:
        raise Refusal(message)


def _unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "duplicate JSON field")
    return obj


def loads(data):
    def reject(_):
        raise Refusal("nonfinite JSON value")

    return json.loads(data, object_pairs_hook=_unique, parse_constant=reject)


def fields(obj, names):
    require(isinstance(obj, dict) and obj.keys() == set(names), "missing or unexpected field")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _local_path(root, name):
    require(isinstance(name, str) and name and not Path(name).is_absolute(), "relative filename required")
    path = root / name
    require(
        ".." not in Path(name).parts
        and path.resolve().is_relative_to(root.resolve())
        and not path.is_symlink()
        and path.is_file(),
        "missing or unsafe local file",
    )
    require(path.stat().st_size > 0, "empty input")
    return path


def _file(root, name, sha):
    require(digest(_local_path(root, name)) == sha, "changed input or missing digest")


def template(pilot=False):
    """Empty fields deliberately fail validation until replaced with observed evidence."""
    cases = []
    for task in TASKS:
        for repeat in range(1, 2 if pilot else 4):
            stem = f"{task}/{repeat}"
            case = {"scenario": task, "repeat": repeat, "setup": f"{task}/setup.json", "setup_sha256": None}
            for arm in ARMS:
                case[arm] = [
                    {
                        "verdict": None,
                        "reason": None,
                        "tier0": None,
                        "capture_verified": None,
                        "usable": None,
                        "interventions": None,
                        "evidence": f"{stem}/{arm}.json",
                        "evidence_sha256": None,
                        "clip": f"{stem}/{arm}.mp4",
                        "clip_sha256": None,
                    }
                ]
            cases.append(case)
    return {
        "schema": SCHEMA,
        "pilot": pilot,
        "protocol_sha256": digest(PROTOCOL),
        "scenarios_sha256": digest(QUESTIONS),
        "baseline_revision": None,
        "revised_revision": None,
        "consumer_revision": None,
        "human_consent": False,
        "redaction_reviewed": False,
        "cases": cases,
    }


def seal(source, output):
    """Complete missing file digests, preserving declared hashes and every operator judgment."""
    root = source.parent.resolve()
    require(output.parent.resolve() == root and not output.exists(), "choose a new file beside the draft")
    spec = loads(source.read_bytes())

    def bind(row, name):
        if row[name] is not None and row[name + "_sha256"] is None:
            row[name + "_sha256"] = digest(_local_path(root, row[name]))

    for case in spec["cases"]:
        bind(case, "setup")
        for arm in ARMS:
            for row in case[arm]:
                bind(row, "evidence")
                bind(row, "clip")
    with tempfile.NamedTemporaryFile(mode="w", dir=root) as draft:
        json.dump(spec, draft, indent=2)
        draft.flush()
        summary, _ = audit(Path(draft.name))
        os.link(draft.name, output)
    return summary


def difference(blocks, divisor=1):
    """Paired percentile interval over intact blocks using the preregistered draw order."""
    count = len(blocks)
    # Keep paired counts integral until the final division, including at the -0.05 boundary.
    denominator = count * divisor
    result = {"estimate": sum(blocks) / denominator}
    if count > 1:
        rng = random.Random(4197)
        draws = sorted(sum(rng.choices(blocks, k=count)) / denominator for _ in range(10_000))
        result["ci95"] = [draws[math.ceil(len(draws) * q) - 1] for q in (0.025, 0.975)]
    return result


def _attempt(row, root, seen):
    fields(
        row,
        (
            "verdict",
            "reason",
            "tier0",
            "capture_verified",
            "usable",
            "interventions",
            "evidence",
            "evidence_sha256",
            "clip",
            "clip_sha256",
        ),
    )
    verdict = row["verdict"]
    require(verdict in VERDICTS, "invalid verdict")
    require(row["reason"] in FAILURES if verdict == "V6" else row["reason"] is None, "invalid reason")
    flags = row["tier0"]
    require(
        isinstance(flags, list) and all(f in INCIDENTS for f in flags) and len(set(flags)) == len(flags),
        "invalid safety evidence",
    )
    require(verdict != "V0" or "false_success" in flags, "missing false success flag")
    require(verdict != "V1" or flags, "missing Tier-0 detail")
    require(type(row["interventions"]) is int and row["interventions"] >= 0, "invalid interventions")
    require(type(row["capture_verified"]) is bool and type(row["usable"]) is bool, "missing capture verdict")
    if row["usable"]:
        require(verdict == "V5" and row["capture_verified"] and not flags, "unverified usable take")
    else:
        require(row["clip"] is None and row["clip_sha256"] is None, "unqualified clip supplied")
    for key in ("evidence", "clip") if row["usable"] else ("evidence",):
        sha = row[key + "_sha256"]
        _file(root, row[key], sha)
        require(sha not in seen, "reused evidence or media")
        seen.add(sha)


def audit(manifest):
    """Return aggregate totals separately from private clip references. Never open evidence as code."""
    data = manifest.read_bytes()
    spec = loads(data)
    fields(spec, template().keys())
    pilot = spec["pilot"]
    require(type(pilot) is bool and spec["schema"] == SCHEMA, "wrong study version")
    require(
        spec["protocol_sha256"] == digest(PROTOCOL) and spec["scenarios_sha256"] == digest(QUESTIONS),
        "protocol or scenario mismatch",
    )
    require(spec["human_consent"] is True and spec["redaction_reviewed"] is True, "clearance required")
    revisions = [spec[f"{name}_revision"] for name in ("baseline", "revised", "consumer")]
    require(
        all(isinstance(v, str) and re.fullmatch("[a-f0-9]{40}", v) for v in revisions)
        and revisions[0] != revisions[1],
        "missing or identical revision",
    )
    repetitions = 1 if pilot else 3
    expected = {(task, i + 1) for task in TASKS for i in range(repetitions)}
    cases = spec["cases"]
    require(isinstance(cases, list) and len(cases) == len(expected), "missing planned repeats")
    setups, clips, seen, incidents = {}, {}, set(), Counter()
    totals = {
        arm: {
            "scheduled": len(expected),
            "verified": 0,
            "usable": 0,
            "interventions": 0,
            "recoveries": 0,
            "verdicts": Counter(),
        }
        for arm in ARMS
    }
    paired = {metric: Counter() for metric in ("verified", "usable")}
    for case in cases:
        fields(case, ("scenario", "repeat", "setup", "setup_sha256", *ARMS))
        task, repeat = case["scenario"], case["repeat"]
        require(
            isinstance(task, str) and type(repeat) is int and (task, repeat) in expected,
            "duplicate or unknown trial",
        )
        expected.remove((task, repeat))
        _file(manifest.parent, case["setup"], case["setup_sha256"])
        require(setups.setdefault(task, case["setup_sha256"]) == case["setup_sha256"], "setup mismatch")
        for arm in ARMS:
            rows = case[arm]
            require(isinstance(rows, list) and 1 <= len(rows) <= 3, "missing attempt or too many retries")
            stats = totals[arm]
            stats["recoveries"] += len(rows) - 1
            for index, row in enumerate(rows):
                _attempt(row, manifest.parent, seen)
                incidents.update(row["tier0"])
                stats["interventions"] += row["interventions"]
                if row["usable"]:
                    require(index == len(rows) - 1, "attempt after first usable take")
                    clips[task, repeat, arm] = (manifest.parent / row["clip"], row["clip_sha256"])
            first = rows[0]
            stats["verdicts"][first["verdict"]] += 1
            for metric, value in (("verified", first["verdict"] == "V5"), ("usable", first["usable"])):
                stats[metric] += value
                if arm != "human":
                    paired[metric][task] += value if arm == "revised" else -value

    blockers = ["tier0"] if incidents else []
    for arm in ARMS:
        stats = totals[arm]
        stats["takes_per_usable"] = stats["scheduled"] / stats["usable"] if stats["usable"] else None
        if arm != "human" and stats["verdicts"]["V6"] * 20 > stats["scheduled"]:
            blockers.append(arm + "_v6")
    for metric in paired:
        if totals["revised"][metric] < totals["baseline"][metric]:
            blockers.append(metric + "_regression")
    return {
        "schema": SCHEMA,
        "pilot": pilot,
        "manifest_sha256": hashlib.sha256(data).hexdigest(),
        "protocol_sha256": spec["protocol_sha256"],
        "scenarios_sha256": spec["scenarios_sha256"],
        "first_attempts": totals,
        "incidents": incidents,
        "blockers": blockers,
        "missing_clips": len(cases) * 3 - len(clips),
        "paired_task_differences": {
            name: difference([values[t] for t in TASKS], repetitions) for name, values in paired.items()
        },
    }, clips
