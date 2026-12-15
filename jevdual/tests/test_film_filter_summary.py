"""Only synthetic data. Never read real recordings from these tests."""

import hashlib
import json
from pathlib import Path

import pytest

from evals.film_take import Refused
from evals.film_take import filter_summary as summary

PRIVATE = "https://private.invalid/UI-TEXT/secret"
SHA = "d" * 64


def put(root, name, data):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data if isinstance(data, bytes) else json.dumps(data).encode())
    path.chmod(0o600)
    return path


@pytest.mark.parametrize("member", summary.MEMBERS)
def test_all_six_original_bytes_are_required(tmp_path, member):
    binding = {}
    for key, name in summary.MEMBERS.items():
        raw = (PRIVATE + key).encode()
        put(tmp_path, name, raw)
        binding[key + "_sha256"] = hashlib.sha256(raw).hexdigest()
    data, digests = summary._join(tmp_path, binding)
    assert "media" not in data and set(digests) == set(summary.MEMBERS)
    assert PRIVATE not in json.dumps(digests)
    path = tmp_path / summary.MEMBERS[member]
    path.write_bytes(b"changed")
    with pytest.raises(Refused, match="source_digest_mismatch"):
        summary._join(tmp_path, binding)
    path.unlink()
    with pytest.raises((OSError, summary.tx.ExportRefused)):
        summary._join(tmp_path, binding)


def test_source_path_cannot_follow_link(tmp_path):
    media = put(tmp_path, "elsewhere", b"fixture")
    link = tmp_path / "input"
    link.symlink_to(media)
    with pytest.raises(summary.tx.ExportRefused):
        summary._media(link)


def assessment():
    return {
        "secret": PRIVATE,
        "recorded_take": {
            "capture_verified": True, "interrupted": False, "events": 8, "actions": 1, "dispatched": 1,
            "confirmed": 1, "arrivals": 1, "aligned_arrivals": 1, "unassessed": 0, "decoded_samples": 2,
            "detected_shapes": {"arrow": 1, "pointing_hand": 1}, "calibrated_shapes": ["arrow", "pointing_hand"],
            "capture": {"capture_verified": True, "decoded_by": "verify-media/iclk-sprite-v1", "legs": 1,
                        "decoded_media_sha256": SHA, "clock_synced": True, "frame_clock_joined": True,
                        "g5_poster_dwell": True, "g8_cadence_ok": True, "g8_clock_synced": True,
                        "g8_decoded_lag_frames": 0, "gates": {"G1": True, "G5": True, "G7": None,
                                                            "G8": True, "G9": True},
                        "unassessed": ["G7: fitts_unregistered"], "ui": PRIVATE},
        },
        "proof_summary": {"verdict": "unverifiable", "confirmed_receipts": 1, "gestures_complete": 1,
                          "gestures_incomplete": 0, "partial_receipts": 0, "refused_or_noop_receipts": 0,
                          "unverifiable_receipts": 0, "unknown_or_ambiguous_ops": 0,
                          "elements_incomplete_observations": 0, "reasons": [PRIVATE]},
        "cinema_poster": {"samples": 4, "legs": 1, "p99_gap_ms": 18.2, "gates_v1": {"G2": False}},
    }


def assess(doc):
    return summary._assess(doc, SHA, 1, 8, 12, 4)


def test_distinct_evidence_and_closed_projection():
    projected = assess(assessment())
    assert projected["capture_verified"] is True and projected["poster_g2"] is False
    assert projected["g7"] == "unassessed" and projected["proof_verdict"] == "unverifiable"
    assert projected["physical_press_timestamp"] is False and PRIVATE not in json.dumps(projected)


@pytest.mark.parametrize(("path", "value"), [
    ("recorded_take.confirmed", True), ("recorded_take.dispatched", -1),
    ("recorded_take.aligned_arrivals", 2), ("recorded_take.unassessed", 1),
    ("recorded_take.decoded_samples", 13), ("recorded_take.detected_shapes.arrow", 2),
    ("recorded_take.events", 7), ("recorded_take.interrupted", True),
    ("recorded_take.capture.capture_verified", False), ("recorded_take.capture.clock_synced", False),
    ("recorded_take.capture.decoded_media_sha256", "a" * 64), ("recorded_take.capture.gates.G7", True),
    ("recorded_take.capture.g8_decoded_lag_frames", 1), ("recorded_take.capture.decoded_by", PRIVATE),
    ("cinema_poster.p99_gap_ms", float("nan")), ("cinema_poster.samples", 3),
    ("proof_summary.verdict", "verified"), ("proof_summary.partial_receipts", 1),
])
def test_inconsistent_assessment_refuses(path, value):
    doc = part = assessment()
    fields = path.split(".")
    for key in fields[:-1]:
        part = part[key]
    part[fields[-1]] = value
    with pytest.raises(Refused):
        assess(doc)


def test_series_and_child_release_are_independent(tmp_path):
    children = ["harbor-visible", "folio-visible", "harbor-panel", "folio-panel"]
    both = {"schema": "film-series/1", "returned": True, "error": "case_unverified",
            "attempted": children, "completed": children[:-1]}
    put(tmp_path, "natural-01/series.json", {**both, "attempted": children[:1], "completed": []})
    put(tmp_path, "natural-02/series.json", both)
    joined = summary._series(tmp_path)
    child = {"schema": "film-take/1", "app": "harbor", "scenario": "visible_filter", "profile": "natural",
             "stage": "complete", "notice": "series", "returned": False, "exported": True, "title": PRIVATE,
             "fixture_verified": True, "recording_finalized": True,
             "cleanup": dict.fromkeys(("browser", "holder", "scratch", "reservation"), True)}
    assert summary._envelope(child, summary.HARBOR, joined["natural-02/harbor-visible"]) == "complete"
    with pytest.raises(Refused):
        summary._envelope(child, summary.HARBOR, joined["natural-01/harbor-visible"])
    for change in ({"returned": True}, {"cleanup": {**child["cleanup"], "holder": False}},
                   {"fixture_verified": False}, {"recording_finalized": False}):
        with pytest.raises(Refused):
            summary._envelope({**child, **change}, summary.HARBOR, True)
    put(tmp_path, "natural-02/series.json", {**both, "returned": False})
    with pytest.raises(Refused):
        summary._series(tmp_path)


def test_changed_setup_refuses_before_result(tmp_path):
    put(tmp_path, "setup.json", b"tampered")
    put(tmp_path, "before.json", {"setup": {"sensitive": PRIVATE}})
    with pytest.raises(Refused, match="setup_invalid"):
        summary._application(tmp_path, summary.HARBOR, "complete")


def test_missing_import_no_private_error_or_partial_publication(tmp_path, capsys):
    source = tmp_path / "PRIVATE"
    code = summary.main([str(source), str(tmp_path / "public"), "--revision", "a" * 40])
    assert code != 0 and not (tmp_path / "public").exists()
    assert "PRIVATE" not in str(capsys.readouterr())


@pytest.mark.parametrize("drift", ["pair", "mark", "duplicate", "missing", None])
def test_denominator_includes_predecessors_and_excludes_setup(monkeypatch, drift):
    monkeypatch.setattr(summary, "_series", lambda root: {})
    winners = {2, 4, 5, 6, 8}

    def attempt(root, case, key, series, *, probe):
        i = next((i for i, (_, name) in enumerate(summary.ATTEMPTS) if key == name),
                 10 + int(key == summary.PROBES[-1]))
        if drift == "missing" and i == 8:
            raise FileNotFoundError(PRIVATE)
        row = {"released": True, "outcome": "preflight_refused", "setup_sha256": SHA}
        if i in winners:
            check = assess(assessment())
            check.update(sha256={"media": hashlib.sha256(str(i).encode()).hexdigest()})
            row.update(outcome="complete", independent_app_effect=True, decoder_check=check)
        if drift == "pair" and i == 4:
            row["setup_sha256"] = "e" * 64
        identity = 0 if drift == "duplicate" else i
        return row, identity, [1, 3 if drift == "mark" and i == 4 else 2]

    monkeypatch.setattr(summary, "_attempt", attempt)
    if drift:
        with pytest.raises(Refused):
            summary.project(Path("."), "a" * 40)
        return
    result = summary.project(Path("."), "a" * 40)
    assert result["scheduled"] == 5 and result["first_pass"] == 2 and result["eventual"] == 5
    assert result["attempts"] == 9 and len(result["setup_probes"]) == 2
    assert not result["qualified"] and not result["viewer_study"]
    assert PRIVATE not in json.dumps(result) + summary.render(result)
