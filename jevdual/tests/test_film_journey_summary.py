"""Fault controls for the fixed operator-journey projection. No access to private recordings."""
import json

import pytest

from evals.film_take import Refused
from evals.film_take import journey_summary as summary
from tests.test_film_filter_summary import PRIVATE, SHA, put

MEMBERS = {key: SHA for key in (*summary.PROOF, *summary.operator.SUFFIXES)}
BINS = [{"name": "capture-mcp", "sha256": SHA}, {"name": "capture-helper", "sha256": SHA}]


def registration():
    return {"schema": "demogeek.footwork-reopen/1", "members": dict(MEMBERS),
            "capture_mcp_sha256": SHA, "capture_helper_sha256": SHA,
            "rejected_edits": ["take", "take-events", "take-binding"], "actions": 9,
            "dispatched": 9, "arrivals": 7, "events": 59, "interrupted": False, "private": PRIVATE}


def analysis():
    return {
        "recorded_take": {
            "interrupted": False, "actions": 9, "dispatched": 9, "confirmed": 7,
            "events": 59, "arrivals": 7, "unassessed": 2, "aligned_arrivals": 7,
            "decoded_samples": 100, "detected_shapes": {"i_beam": 40, "pointing_hand": 60},
            "capture_verified": False,
            "capture": {"capture_verified": False, "legs": 9, "basis": "decoded_cursor",
                        "clock_synced": True, "frame_clock_joined": True, "g8_clock_synced": True,
                        "decoded_by": "verify-media/iclk-sprite-v1", "decoded_media_sha256": SHA,
                        "g8_decoded_lag_frames": 0, "g8_cadence_ok": False, "g5_poster_dwell": True,
                        "gates": {"G1": True, "G5": True, "G7": None, "G8": False, "G9": True},
                        "private": PRIVATE}},
        "cinema_poster": {"samples": 700, "legs": 9, "p99_gap_ms": 22.5, "basis": "poster_call_entry",
                          "capture_verified": False,
                          "gates_v1": {"G1": True, "G2": False, "G3": True, "G4": True, "G6": None}},
        "proof_summary": {"verdict": "failed", "gestures_complete": 9, "gestures_incomplete": 0,
                          "confirmed_receipts": 7, "refused_or_noop_receipts": 2, "reasons": [PRIVATE],
                          "partial_receipts": 0, "unverifiable_receipts": 0, "unknown_or_ambiguous_ops": 0},
    }


def assess(doc):
    return summary._analysis(doc, MEMBERS, {"confirmed": 7, "focus_suspected_noop": 2}, 1200, 59, 700)


@pytest.mark.parametrize("key", MEMBERS)
def test_original_recorder_and_proof_members_are_all_required(key):
    doc = registration()
    doc["members"][key] = "1" * 64
    with pytest.raises(Refused, match="registration_mismatch"):
        summary._reopened(doc, MEMBERS, BINS, 59)


@pytest.mark.parametrize(("key", "value"), [
    ("schema", "unknown"), ("arrivals", 9), ("actions", 1), ("dispatched", 8), ("events", 58),
    ("interrupted", True), ("capture_helper_sha256", "a" * 64), ("capture_mcp_sha256", "c" * 64),
    ("rejected_edits", ["take", "take", "take-events"]),
])
def test_unverified_registration_is_not_equivalent_to_video(key, value):
    with pytest.raises(Refused):
        summary._reopened({**registration(), key: value}, MEMBERS, BINS, 59)


@pytest.mark.parametrize(("path", "value"), [
    ("recorded_take.aligned_arrivals", 8), ("recorded_take.unassessed", 0), ("recorded_take.decoded_samples", 99),
    ("recorded_take.detected_shapes", {PRIVATE: 100}), ("recorded_take.capture.gates.G8", True),
    ("recorded_take.capture.decoded_media_sha256", "a" * 64), ("recorded_take.capture.gates.G7", True),
    ("recorded_take.capture.gates.G5", PRIVATE), ("recorded_take.capture.g8_decoded_lag_frames", 3000),
    ("recorded_take.capture.frame_clock_joined", False), ("proof_summary.verdict", "passed"),
    ("cinema_poster.p99_gap_ms", float("inf")), ("cinema_poster.samples", 500),
    ("proof_summary.confirmed_receipts", 9), ("proof_summary.refused_or_noop_receipts", 0),
    ("proof_summary.unknown_or_ambiguous_ops", 1), ("recorded_take.capture_verified", True),
])
def test_unsupported_decoder_claims_are_refused(path, value):
    doc = node = analysis()
    *keys, last = path.split(".")
    for key in keys:
        node = node[key]
    node[last] = value
    with pytest.raises(Refused):
        assess(doc)


def clock_data():
    events = [{"what": "take_start", "host_ns": 1}]
    gestures = []
    for i, (_, op, _, _) in enumerate(summary.STEPS):
        start = i * 100 + 10
        aid = str(i)
        events.extend([
            {"what": "action_start", "host_ns": start, "action_id": aid},
            {"what": "held", "host_ns": start + 70, "action_id": aid, "hold_start_ns": start + 50},
            {"what": "action_end", "host_ns": start + 75, "action_id": aid},
        ])
        posts = [] if op == "type" else [{"t_ns": start + 5, "post_returned_ns": start + 15}]
        gestures.append({"action_id": aid, "posted_samples": posts})
    return [*events, {"what": "take_end", "host_ns": 900}], gestures


def test_duration_is_partitioned_once():
    data = summary._time_spans(*clock_data())
    assert data == {"take_ns": 899, "before_ns": 9, "after_ns": 15, "between_actions_ns": [25] * 8,
                    "inside_actions_ns": 675, "reading_holds_ns": 180, "movement_posting_ns": 70}


@pytest.mark.parametrize("fault", [
    "missing_end", "open", "backwards", "overlap", "prehold", "overrun", "hold_overlap",
    "repeated", "future_movement", "crossed", "reversed", "reordered",
])
def test_impossible_duration_is_never_averaged_in(fault):
    rows, gestures = clock_data()
    if fault == "missing_end":
        rows.pop()
    elif fault == "open":
        rows.pop(-2)
    elif fault == "backwards":
        rows[-1]["host_ns"] = 2
    elif fault == "overlap":
        rows[4]["host_ns"] = 71
    elif fault == "prehold":
        rows[2]["hold_start_ns"] = 9
    elif fault == "overrun":
        rows[2]["hold_start_ns"] = 88
    elif fault == "hold_overlap":
        gestures[0]["posted_samples"][0]["post_returned_ns"] = 61
    elif fault == "repeated":
        rows[4]["action_id"] = "0"
    elif fault == "future_movement":
        gestures[0]["posted_samples"][0]["post_returned_ns"] = 901
    elif fault == "crossed":
        gestures[0]["action_id"] = "1"
    elif fault == "reversed":
        gestures[0]["posted_samples"][0]["t_ns"] = 28
    elif fault == "reordered":
        rows[3]["host_ns"] = 71
    with pytest.raises(Refused):
        summary._time_spans(rows, gestures)


def test_first_attempt_denominator_and_source_privacy():
    rows = []
    for app, i, source in summary.ATTEMPTS:
        row = {"app": app, "attempt": i, "revision": source, "dispatched": 0,
               "fixture_verified": False, "saves": 0, "reopened": False,
               "stopped": "pointer_moved_idle", "capture_stop": "client_eof"}
        if (app, i) == ("harbor", 4):
            row.update(summary._reopened(registration(), MEMBERS, BINS, 59))
            row.update(fixture_verified=True, saves=1, dispatched=9, confirmed=7, focus_suspected_noop=2,
                       decoder=assess(analysis()), timing=summary._time_spans(*clock_data()), click_returns_only=6)
        rows.append(row)
    doc = summary._aggregate(rows, "d" * 40)
    assert doc["scheduled"] == 2 and doc["passed_first"] == 0 and not doc["qualified_first"]
    assert doc["layouts_reopened"] == 1 and doc["viewer_judgment"] == "not_measured"
    assert PRIVATE not in json.dumps(doc) + summary.render(doc)
    assert doc["attempts"][3]["decoder"]["capture_verified"] is False
    for reduced in (rows[1:], rows[::-1], rows * 2):
        with pytest.raises(Refused):
            summary._aggregate(reduced, "d" * 40)


def test_missing_or_inconsistent_evidence_emits_no_private_data(tmp_path, capsys):
    put(tmp_path, "journey-harbor-01/report.json", {"schema": PRIVATE})
    output = tmp_path / "public"
    assert summary.main([str(tmp_path), str(output), "--revision", "0" * 40]) == 1
    assert not output.exists()
    assert capsys.readouterr().out == "summary_unavailable\n"
