"""Create local, anonymous one-clip-per-task packs. Score only intact assignments."""

import hashlib
import json
import os
import secrets
import shutil
import subprocess
import tempfile
from fractions import Fraction
from pathlib import Path

from .protocol import (
    ARMS,
    HERE,
    PROTOCOL,
    QUESTIONS,
    TASKS,
    audit,
    difference,
    digest,
    fields,
    loads,
    require,
)

UNKNOWN = "I couldn't tell"


def _clean(source, expected, target):
    # Decode only the approved file and strip auxiliary tracks, chapters and input metadata.
    # Pixel-level clearance is a separate, required operator check.
    snapshot = target.with_suffix(".input")
    shutil.copyfile(source, snapshot)
    require(digest(snapshot) == expected, "source changed during preparation")
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-protocol_whitelist",
            "file",
            "-f",
            "mov",
            "-i",
            str(snapshot),
            "-map",
            "0:v:0",
            "-map_metadata",
            "-1",
            "-map_metadata:s:v",
            "-1",
            "-map_chapters",
            "-1",
            "-an",
            "-sn",
            "-dn",
            "-c:v",
            "libx264",
            "-crf",
            "16",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(target),
        ],
        check=True,
        timeout=180,
        capture_output=True,
    )
    snapshot.unlink()
    (stream,) = loads(
        subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "stream=width,height,avg_frame_rate,nb_frames",
                "-of",
                "json",
                str(target),
            ],
            check=True,
            timeout=30,
            capture_output=True,
        ).stdout
    )["streams"]
    rate = Fraction(stream["avg_frame_rate"])
    require(int(stream["nb_frames"]) > 0 and rate > 0, "empty recording")
    return stream["width"], stream["height"], rate


def _opaque():
    return secrets.token_hex(16)


def _write_pack(folder, assignments, media, block):
    rng = secrets.SystemRandom()
    rng.shuffle(assignments)
    folder.mkdir()
    items, answers = [], {}
    for task, repeat, arm in assignments:
        uid = _opaque()
        source, sha = media[task, repeat, arm]
        clip = folder / f"{uid}.mp4"
        shutil.copyfile(source, clip)
        os.utime(clip, (315532800, 315532800))
        item = {"id": uid}
        key = {"task": task, "arm": arm, "repeat": repeat, "media_sha256": sha}
        for question in ("action", "result"):
            options = [{"id": _opaque(), "label": label} for label in (*TASKS[task][question], UNKNOWN)]
            key[question] = options[0]["id"]
            key[question + "_ids"] = [option["id"] for option in options]
            rng.shuffle(options)
            item[question] = options
        items.append(item)
        answers[uid] = key

    body = json.dumps({"pack_id": folder.name, "items": items}).replace("<", r"\u003c")
    html = (HERE / "review.html").read_text().replace("/*PACK*/", body)
    index = folder / "index.html"
    index.write_text(html)
    return {"block": block, "html_sha256": digest(index), "items": answers}


def build(manifest, output, *, pilot=False):
    summary, clips = audit(manifest)
    require(summary["pilot"] == pilot, "pilot flag and manifest must agree")
    require(not summary["missing_clips"], "missing qualified take")
    require(not summary["incidents"], "Tier-0 incident prevents distribution")
    output = output.absolute()
    require(not output.exists() and not output.is_symlink(), "choose a new output directory")
    key = {"audit": summary, "packs": {}}
    rng = secrets.SystemRandom()
    with tempfile.TemporaryDirectory(dir=output.parent) as private:
        staging = Path(private)
        result = staging / "study"
        result.mkdir(mode=0o700)
        (result / "packs").mkdir()
        media, geometry, seen = {}, {}, set()
        for assignment, (source, sha) in clips.items():
            task = assignment[0]
            file = staging / (_opaque() + ".mp4")
            shape = _clean(source, sha, file)
            require(geometry.setdefault(task, shape) == shape, "unmatched size or frame rate")
            scrubbed = digest(file)
            require(scrubbed not in seen, "duplicate prepared performance")
            seen.add(scrubbed)
            media[assignment] = (file, scrubbed)

        for block in range(1 if pilot else 10):
            # One cyclic Latin square per task. Shuffle task offsets to balance each viewer's arms.
            offsets = list(range(len(TASKS)))
            rng.shuffle(offsets)
            arms = list(ARMS)
            rng.shuffle(arms)
            for reviewer in range(3):
                assigned = [
                    (task, 1 if pilot else 1 + (i + block) % 3, arms[(offsets[i] + reviewer) % 3])
                    for i, task in enumerate(TASKS)
                ]
                folder = result / "packs" / _opaque()
                key["packs"][folder.name] = _write_pack(folder, assigned, media, block)
        key_path = result / "key.json"
        key_path.write_text(json.dumps(key))
        key_hash = digest(key_path)
        (result / "key.sha256").write_text(key_hash + "\n")
        result.rename(output)
    return dict(key_sha256=key_hash, packs=len(key["packs"]), **summary)


def _read_pack(folder, pack, response):
    """Verify assignment, file digests and both closed-choice answers before any scoring."""
    require(digest(folder / "index.html") == pack["html_sha256"], "changed review page")
    rows = response["answers"]
    require(
        response["consent"] is True and isinstance(rows, list) and len(rows) == len(pack["items"]),
        "missing consent or incomplete response",
    )
    observed = set()
    for row in rows:
        fields(row, ("id", "action", "result", "naturalness"))
        uid = row["id"]
        require(
            isinstance(uid, str) and uid in pack["items"] and uid not in observed,
            "duplicate or unassigned item",
        )
        observed.add(uid)
        item = pack["items"][uid]
        require(digest(folder / f"{uid}.mp4") == item["media_sha256"], "changed review clip")
        require(
            row["action"] in item["action_ids"] and row["result"] in item["result_ids"],
            "answer outside assigned choices",
        )
        rating = row["naturalness"]
        require(type(rating) is int and 1 <= rating <= 5, "invalid naturalness rating")
        yield item, row


def _decision(summary, primary, secondary):
    if summary["pilot"]:
        return "instrument_pilot_only"
    if summary["blockers"]:
        return "blocked_by_technical_guardrails"
    low = primary["ci95"][0]
    if low > 0:
        return "review_for_superior_comprehension"
    if low > -0.05 and secondary["ci95"][0] > 0:
        return "review_for_noninferiority_and_naturalness"
    return "keep_opt_in"


def score(study, responses, expected_key=None):
    raw = (study / "key.json").read_bytes()
    fingerprint = hashlib.sha256(raw).hexdigest()
    require(
        fingerprint == (study / "key.sha256").read_text().strip()
        and (expected_key is None or fingerprint == expected_key),
        "study key changed",
    )
    key = loads(raw)
    summary = key["audit"]
    require(
        summary["protocol_sha256"] == digest(PROTOCOL) and summary["scenarios_sha256"] == digest(QUESTIONS),
        "protocol or scenario mismatch",
    )
    blocks = 1 if summary["pilot"] else 10
    totals = {
        arm: {
            "judgments": 0,
            "action_correct": 0,
            "result_correct": 0,
            "both_correct": 0,
            "naturalness_sum": 0,
        }
        for arm in ARMS
    }
    scores = {metric: [0] * blocks for metric in ("comprehension", "naturalness")}
    received, seen = set(), set()
    for path in responses.glob("*.json"):
        require(path.is_file() and not path.is_symlink(), "expected a local response")
        response = loads(path.read_bytes())
        fields(response, ("pack_id", "consent", "answers"))
        uid = response["pack_id"]
        require(
            isinstance(uid, str) and uid in key["packs"] and uid not in received,
            "unknown or duplicate viewer",
        )
        received.add(uid)
        pack = key["packs"][uid]
        block = pack["block"]
        for item, row in _read_pack(study / "packs" / uid, pack, response):
            arm = item["arm"]
            slot = block, item["task"], arm
            require(slot not in seen, "duplicate trial")
            seen.add(slot)
            action = row["action"] == item["action"]
            result = row["result"] == item["result"]
            totals[arm]["judgments"] += 1
            totals[arm]["action_correct"] += action
            totals[arm]["result_correct"] += result
            totals[arm]["both_correct"] += action and result
            totals[arm]["naturalness_sum"] += row["naturalness"]
            sign = {"baseline": -1, "revised": 1, "human": 0}[arm]
            scores["comprehension"][block] += sign * (action and result)
            scores["naturalness"][block] += sign * row["naturalness"]
    require(len(received) == 3 * blocks and len(seen) == len(TASKS) * 3 * blocks, "incomplete study")
    for stats in totals.values():
        stats["mean_naturalness"] = stats.pop("naturalness_sum") / stats["judgments"]
    effects = {name: difference(values, len(TASKS)) for name, values in scores.items()}
    return dict(
        key_sha256=fingerprint,
        ratings=totals,
        revised_minus_baseline=effects,
        decision=_decision(summary, effects["comprehension"], effects["naturalness"]),
        **summary,
    )
