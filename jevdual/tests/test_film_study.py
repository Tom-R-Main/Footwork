"""Synthetic instrument tests only. No viewer outcomes, real user input, browser or network."""

import json
import re
import shutil
import subprocess
from collections import Counter, defaultdict

import pytest

from evals.film_study import review
from evals.film_study.__main__ import main
from evals.film_study.diagnostics import diagnose
from evals.film_study.protocol import ARMS, TASKS, Refusal, audit, difference, digest, loads, template

MARKER = "PRIVATE_metadata_marker_37"


def _write(path, obj):
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text(json.dumps(obj))
    return path


def _fixture(root, *, pilot=True):
    spec = template(pilot)
    spec.update(
        human_consent=True,
        redaction_reviewed=True,
        baseline_revision="1" * 40,
        revised_revision="2" * 40,
        consumer_revision="3" * 40,
    )
    for case in spec["cases"]:
        case["setup_sha256"] = digest(_write(root / case["setup"], {"name": MARKER, "id": case["scenario"]}))
        for arm in ARMS:
            (row,) = case[arm]
            row.update(verdict="V5", tier0=[], capture_verified=True, usable=True, interventions=0)
            for field in ("clip", "evidence"):
                path = _write(root / row[field], [row[field], MARKER])
                row[field + "_sha256"] = digest(path)
    return _write(root / "manifest.json", spec)


def _miss(path, obj, index=0, *, verdict="V5", flags=()):
    attempts = obj["cases"][index]["revised"]
    evidence = f"lost-{index}.json"
    sha = digest(_write(path.parent / evidence, {"id": index, "error": MARKER}))
    attempts.insert(
        0,
        dict(
            attempts[0],
            evidence=evidence,
            evidence_sha256=sha,
            clip=None,
            clip_sha256=None,
            verdict=verdict,
            reason="setup" if verdict == "V6" else None,
            usable=False,
            capture_verified=False,
            tier0=list(flags),
            interventions=2,
        ),
    )


@pytest.fixture
def local_media(monkeypatch):
    # Stand-in for raw decoders. The real video-only transcode is exercised separately.
    def clean(source, sha, target):
        assert digest(source) == sha
        target.write_text(sha)
        return 160, 90, 30

    monkeypatch.setattr(review, "_clean", clean)


def _responses(study, responses):
    key = loads((study / "key.json").read_bytes())
    for uid, pack in key["packs"].items():
        answers = []
        for item_id, entry in pack["items"].items():
            # Synthetic pattern with only the second component missed in one arm.
            baseline = entry["arm"] == "baseline"
            answers.append(
                {
                    "id": item_id,
                    "action": entry["action"],
                    "result": entry["result_ids"][1] if baseline else entry["result"],
                    "naturalness": 2 if baseline else 3,
                }
            )
        _write(responses / f"{uid}.json", {"pack_id": uid, "consent": True, "answers": answers})
    return key


def test_inventory_templates_and_cli(capsys):
    assert main(["scenarios"]) == 0
    tasks = loads(capsys.readouterr().out)
    assert [row["id"] for row in tasks][:2] == ["visible_filter", "panel_filter"]
    assert len(TASKS) == len(tasks) == 10
    assert all(len(set(row[q])) == 3 for q in ("action", "result") for row in tasks)
    assert main(["template"]) == 0
    assert len(loads(capsys.readouterr().out)["cases"]) == 30
    assert main(["template", "--pilot"]) == 0
    assert loads(capsys.readouterr().out) == template(True)


def test_recovery_cannot_erase_scraps_or_unscorable_trials(tmp_path):
    manifest = _fixture(tmp_path, pilot=False)
    spec = loads(manifest.read_bytes())
    _miss(manifest, spec)
    _miss(manifest, spec, 1, verdict="V6")
    summary, _ = audit(_write(manifest, spec))
    assert not summary["missing_clips"]
    assert summary["blockers"] == ["verified_regression", "usable_regression"]
    assert summary["first_attempts"]["revised"]["verified"] == 29
    _miss(manifest, spec, 2, verdict="V6")
    summary, _ = audit(_write(manifest, spec))
    first = summary["first_attempts"]["revised"]
    assert (first["scheduled"], first["verified"], first["usable"], first["recoveries"]) == (30, 28, 27, 3)
    assert first["interventions"] == 6 and first["takes_per_usable"] == 30 / 27
    assert "revised_v6" in summary["blockers"]
    assert summary["paired_task_differences"]["usable"]["estimate"] == pytest.approx(-3 / 30)
    assert MARKER not in json.dumps(summary)


def test_unqualified_attempt_counts_but_never_distributes(tmp_path):
    path = _fixture(tmp_path)
    spec = loads(path.read_bytes())
    _miss(path, spec, verdict="V3")
    spec["cases"][0]["revised"].pop()
    assert audit(_write(path, spec))[0]["missing_clips"] == 1
    with pytest.raises(Refusal, match="qualified"):
        review.build(path, tmp_path / "study", pilot=True)


@pytest.mark.parametrize(
    ("verdict", "flags"), [("V0", ["false_success"]), ("V1", ["wrong_target", "guard_breach"])]
)
def test_safety_beats_any_retakes(tmp_path, verdict, flags):
    path = _fixture(tmp_path)
    spec = loads(path.read_bytes())
    _miss(path, spec, verdict=verdict, flags=flags)
    summary, _ = audit(_write(path, spec))
    assert summary["incidents"] == Counter(flags)
    with pytest.raises(Refusal, match="Tier-0"):
        review.build(path, tmp_path / "study", pilot=True)


@pytest.mark.parametrize(
    "defect",
    [
        "consent",
        "privacy",
        "revision",
        "missing_case",
        "duplicate_case",
        "unknown_field",
        "reused_clip",
        "reused_receipt",
        "changed_receipt",
        "path",
        "missing_safety",
        "retry",
        "disposition",
        "bool",
        "capture",
        "setup",
        "protocol",
        "task_digest",
        "missing_trial",
    ],
)
def test_refuses_invalid_input_without_paths(tmp_path, defect, capsys):
    path = _fixture(tmp_path)
    spec = loads(path.read_bytes())
    case = spec["cases"][0]
    row = case["revised"][0]
    if defect == "consent":
        spec["human_consent"] = 1
    elif defect == "privacy":
        spec["redaction_reviewed"] = False
    elif defect == "revision":
        spec["revised_revision"] = spec["baseline_revision"]
    elif defect == "missing_case":
        spec["cases"].pop()
    elif defect == "duplicate_case":
        spec["cases"][1] = case
    elif defect == "unknown_field":
        row[MARKER] = True
    elif defect in ("reused_clip", "reused_receipt"):
        field = "clip" if defect == "reused_clip" else "evidence"
        for name in (field, field + "_sha256"):
            row[name] = case["baseline"][0][name]
    elif defect == "changed_receipt":
        (tmp_path / row["evidence"]).write_text(MARKER)
    elif defect == "path":
        row["evidence"] = "../" + MARKER
    elif defect == "missing_safety":
        del row["tier0"]
    elif defect == "retry":
        case["revised"].append(row)
    elif defect == "disposition":
        row["verdict"] = "V3"
    elif defect == "bool":
        row["interventions"] = True
    elif defect == "capture":
        row["capture_verified"] = False
    elif defect == "setup":
        case["setup_sha256"] = "f" * 64
    elif defect == "protocol":
        spec["protocol_sha256"] = "f" * 64
    elif defect == "task_digest":
        spec["scenarios_sha256"] = "f" * 64
    elif defect == "missing_trial":
        case["human"] = []
    _write(path, spec)
    assert main(["audit", str(path)]) == 2
    out, err = capsys.readouterr()
    assert not out and MARKER not in err and str(tmp_path) not in err
    assert "refused" in loads(err)


def test_packs_balance_and_score_a_complete_synthetic_schedule(tmp_path, local_media):
    manifest = _fixture(tmp_path, pilot=False)
    study, responses = tmp_path / "study", tmp_path / "responses"
    built = review.build(manifest, study)
    assert built["packs"] == 30
    key = _responses(study, responses)
    blocks = defaultdict(list)
    for uid, pack in key["packs"].items():
        folder = study / "packs" / uid
        html = (folder / "index.html").read_text()
        assert not any(text in html for text in (MARKER, *ARMS, *TASKS, "media_sha256", "correct"))
        assert all(MARKER.encode() not in clip.read_bytes() for clip in folder.glob("*.mp4"))
        payload = loads(re.search(r"const pack = (.+);", html).group(1))
        assert payload["pack_id"] == uid
        assert {item["id"] for item in payload["items"]} == pack["items"].keys()
        assert all(set(item) == {"id", "action", "result"} for item in payload["items"])
        assert sorted(Counter(item["arm"] for item in pack["items"].values()).values()) == [3, 3, 4]
        assert Counter(item["task"] for item in pack["items"].values()) == Counter(TASKS.keys())
        blocks[pack["block"]].extend(pack["items"].values())
    assert len(blocks) == 10
    for block, items in blocks.items():
        assert Counter((e["task"], e["arm"], e["repeat"]) for e in items) == Counter(
            (t, a, 1 + (i + block) % 3) for i, t in enumerate(TASKS) for a in ARMS
        )
    result = review.score(study, responses, built["key_sha256"])
    assert result["ratings"]["baseline"] == {
        "judgments": 100,
        "action_correct": 100,
        "result_correct": 0,
        "both_correct": 0,
        "mean_naturalness": 2,
    }
    for metric in ("comprehension", "naturalness"):
        assert result["revised_minus_baseline"][metric] == {"estimate": 1, "ci95": [1, 1]}
    assert result["decision"] == "review_for_superior_comprehension"
    assert MARKER not in json.dumps(result)
    assert not any(uid in json.dumps(result) for uid in key["packs"])


def test_pilot_never_recommends(tmp_path, local_media, capsys):
    study, responses = tmp_path / "study", tmp_path / "responses"
    args = ["build", str(_fixture(tmp_path)), str(study)]
    assert main(args) == 2
    assert main([*args, "--pilot"]) == 0
    captured = capsys.readouterr()
    key_hash = loads(captured.out)["key_sha256"]
    _responses(study, responses)
    assert main(["score", str(study), str(responses), "--expected-key", key_hash]) == 0
    result = loads(capsys.readouterr().out)
    assert result["decision"] == "instrument_pilot_only"
    assert result["revised_minus_baseline"]["comprehension"] == {"estimate": 1}
    with pytest.raises(Refusal, match="key"):
        review.score(study, responses, "0" * 64)
    with pytest.raises(Refusal, match="new output"):
        review.build(tmp_path / "manifest.json", study, pilot=True)


@pytest.mark.parametrize(
    "issue",
    [
        "missing_viewer",
        "duplicate_viewer",
        "missing_answer",
        "swapped_ids",
        "duplicate_item",
        "bad_rating",
        "wrong_group",
        "no_consent",
        "changed_html",
        "changed_video",
        "duplicate_key",
        "private_note",
    ],
)
def test_no_partial_scores(tmp_path, local_media, issue, capsys):
    study, responses = tmp_path / "study", tmp_path / "responses"
    review.build(_fixture(tmp_path), study, pilot=True)
    _responses(study, responses)
    path = next(responses.glob("*.json"))
    data = loads(path.read_bytes())
    folder = study / "packs" / data["pack_id"]
    row = data["answers"][0]
    if issue == "missing_viewer":
        path.unlink()
    elif issue == "duplicate_viewer":
        shutil.copyfile(path, responses / "other.json")
    elif issue == "changed_html":
        (folder / "index.html").write_text(MARKER)
    elif issue == "changed_video":
        (folder / (row["id"] + ".mp4")).write_text(MARKER)
    elif issue == "duplicate_key":
        path.write_text('{"consent":true,' + path.read_text()[1:])
    else:
        if issue == "missing_answer":
            data["answers"].pop()
        elif issue == "swapped_ids":
            row["action"], row["result"] = row["result"], row["action"]
        elif issue == "duplicate_item":
            data["answers"][1] = row
        elif issue == "bad_rating":
            row["naturalness"] = True
        elif issue == "wrong_group":
            data["pack_id"] = MARKER
        elif issue == "no_consent":
            data["consent"] = False
        elif issue == "private_note":
            row["note"] = MARKER
        _write(path, data)
    assert main(["score", str(study), str(responses)]) == 2
    out, err = capsys.readouterr()
    assert not out and MARKER not in err and "refused" in loads(err)


@pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="FFmpeg unavailable")
def test_real_video_transcode_removes_private_metadata_audio_and_stream_tags(tmp_path):
    source = tmp_path / (MARKER + ".mov")
    clean = tmp_path / "clean.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=red:s=48x32:r=30:d=0.1",
            "-f",
            "lavfi",
            "-i",
            "sine=duration=0.1",
            "-c:v",
            "mpeg4",
            "-c:a",
            "aac",
            "-metadata",
            "title=" + MARKER,
            "-metadata:s:v",
            "handler_name=" + MARKER,
            str(source),
        ],
        check=True,
    )
    assert MARKER.encode() in source.read_bytes()
    assert review._clean(source, digest(source), clean) == (48, 32, 30)
    assert MARKER.encode() not in clean.read_bytes()
    (stream,) = loads(
        subprocess.check_output(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(clean)])
    )["streams"]
    assert stream["codec_type"] == "video" and stream["codec_name"] == "h264"
    assert MARKER not in json.dumps(stream)


def test_media_failures_leave_no_half_packs(monkeypatch, tmp_path):
    manifest = _fixture(tmp_path)
    output = tmp_path / "out"
    shapes = iter([(2, 2, 30), (4, 4, 30)])

    def prepare(source, sha, target):
        target.write_text(sha)
        return next(shapes)

    monkeypatch.setattr(review, "_clean", prepare)
    before = set(tmp_path.iterdir())
    with pytest.raises(Refusal, match="unmatched"):
        review.build(manifest, output, pilot=True)
    assert set(tmp_path.iterdir()) == before


def test_decision_uses_strict_bounds_and_respects_guardrails():
    frozen = {"pilot": False, "blockers": []}
    good = difference([1] * 10)
    zero = difference([0] * 10)
    assert review._decision(frozen, zero, good) == "review_for_noninferiority_and_naturalness"
    assert review._decision(frozen, zero, zero) == "keep_opt_in"
    assert review._decision(frozen, difference([-1] * 5 + [0] * 5, 10), good) == "keep_opt_in"
    assert (
        review._decision({**frozen, "blockers": ["revised_v6"]}, good, good)
        == "blocked_by_technical_guardrails"
    )
    assert difference([1, -1]) == {"estimate": 0, "ci95": [-1, 1]}


def _motion(plan, posted):
    def samples(points):
        return [{"t_ns": i * 10_000_000, "x": x, "y": 0, "event": "move"} for i, x in enumerate(points)]

    return {
        "schema": "pointer_gesture/1",
        "clock": "CLOCK_UPTIME_RAW",
        "timestamp_unit": "ns",
        "label": MARKER,
        "start": [0, 0],
        "requested_target": [10, 0],
        "completeness": "complete",
        "geometry_complete": True,
        "t0_ns": 0,
        "outcome": "arrived",
        "planned_samples": samples(plan),
        "posted_samples": samples(posted),
    }


def test_motion_diagnostics_preserve_deliberate_reversals_and_flag_excess(tmp_path, capsys):
    row = _motion([0, 5, 10], [0, 6, 4, 10])
    rows = [
        row,
        _motion([0, 6, 4, 10], [0, 6, 4, 10]),
        _motion([0, 5, 10], [0, 5, 4.6, 10]),
        {**row, "completeness": "unavailable_sdk_samples", "posted_samples": None},
        {**row, "outcome": "aborted"},
        {**row, "posted_samples": []},
    ]
    trace = tmp_path / "trace.jsonl"
    trace.write_text("\n".join(map(json.dumps, rows)))
    assert main(["diagnose", str(trace)]) == 0
    out, err = capsys.readouterr()
    assert MARKER not in out and not err
    result = loads(out)
    assert result["counts"] == {"rows": 6, "incomplete": 1, "unconfirmed": 1, "no_paired_motion": 1}
    assert result["measured_legs"] == 3 and result["pooled_p99_gap_ms"] is None
    assert result["capture_verified"] is False and result["max_gap_ms"] == 10
    assert [leg["excess_reversals"] for leg in result["legs"]] == [2, 0, 0]
    leg = result["legs"][0]
    assert leg["planned_length"] == 10 and leg["posted_length"] == 14
    assert leg["planned_ms"] == 20 and leg["posted_ms"] == 30
    assert result["legs"][1]["planned_reversals"] == 2


def test_motion_gaps_never_span_legs_and_refuse_regressing_clock(tmp_path):
    row = _motion([0, 10], [i / 10 for i in range(101)])
    trace = tmp_path / "trace.jsonl"
    assert diagnose(_write(trace, row))["pooled_p99_gap_ms"] == 10
    row["posted_samples"][-1]["t_ns"] = 0
    with pytest.raises(Refusal, match="clock"):
        diagnose(_write(trace, row))


def test_seal_fills_only_missing_digests_and_never_overwrites(tmp_path, capsys):
    draft = _fixture(tmp_path)
    original = loads(draft.read_bytes())
    spec = loads(draft.read_bytes())
    _miss(draft, spec)
    spec["cases"][0]["setup_sha256"] = None
    row = spec["cases"][0]["human"][0]
    row.update(evidence_sha256=None, clip_sha256=None)
    sealed = tmp_path / "bound.json"
    _write(draft, spec)
    assert main(["seal", str(draft), str(sealed)]) == 0
    audit_report = loads(capsys.readouterr().out)
    assert audit_report["manifest_sha256"] == digest(sealed)
    assert audit_report["first_attempts"]["revised"]["recoveries"] == 1
    assert not sealed.stat().st_mode & 0o077
    assert loads(sealed.read_bytes())["cases"][0]["human"] == original["cases"][0]["human"]
    assert main(["seal", str(draft), str(sealed)]) == 2
    bad = tmp_path / "stale.json"
    row["clip_sha256"] = "f" * 64
    _write(draft, spec)
    assert main(["seal", str(draft), str(bad)]) == 2
    assert not bad.exists() and not capsys.readouterr().out


@pytest.mark.skipif(not shutil.which("node"), reason="optional JavaScript parser unavailable")
def test_static_review_script_parses_without_network(tmp_path, local_media):
    study = tmp_path / "study"
    review.build(_fixture(tmp_path), study, pilot=True)
    page = next((study / "packs").glob("*/index.html")).read_text()
    assert "default-src 'none'" in page
    script = page.split("<script>")[1].split("</script>")[0]
    subprocess.run(["node", "--check", "-"], input=script, text=True, check=True)
