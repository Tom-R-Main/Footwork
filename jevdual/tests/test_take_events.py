"""The public film contract distinguishes a post from app and capture evidence."""
# ruff: noqa: F811
from __future__ import annotations

import json
import time
import uuid

import pytest
from jevdual import pointer_trace, session, take_events
from jevdual.filmed import Filmed

from tests.test_filmed_session import _start, filmed  # noqa: F401
from tests.test_session_scenarios import _id, _state, fw, world  # noqa: F401


def rows(directory, name=take_events.NAME):
    return [json.loads(line) for line in (directory / name).read_text().splitlines()]


def display(monkeypatch):
    monkeypatch.setattr(pointer_trace, "display_geometry", lambda: [
        {"id": 1, "bounds": [0, 0, 2400, 2000], "backing_scale": 2}
    ])


def test_cli_repeated_labels_join_once_and_exactly_to_posts(fw, world, filmed, monkeypatch):
    display(monkeypatch)
    out = _start(fw, "--timeline", "--performance-profile", "presenter")
    for label in ("7", "8", "7"):
        code, _, err = fw("do", "click", str(_id(out, label)), "--no-judge")
        assert code == 0, err
    assert fw("take", "end")[0] == 0
    ledger = rows(fw.session)
    assert ledger[0]["what"] == "take_start" and ledger[-1]["what"] == "take_end"
    assert len({uid := str(uuid.UUID(r["take"])) for r in ledger}) == 1
    assert uid == _state(fw)["take"]["id"]
    assert [r["host_ns"] for r in ledger] == sorted(r["host_ns"] for r in ledger)
    assert all(r["t_s"] == (r["host_ns"] - ledger[0]["host_ns"]) / 1e9 for r in ledger)
    actions = [r["action_id"] for r in ledger if r["what"] == "action_start"]
    assert len(set(actions)) == 3
    assert [r["action_id"] for r in ledger if r["what"] == "action_end"] == actions
    arrived = [r for r in ledger if r["what"] == "pointer_arrived"]
    assert len(arrived) == 3, ledger
    assert [r["action_id"] for r in arrived] == actions
    records = rows(fw.session, "pointer-gestures.jsonl")
    assert len(records) == 3
    for item, event in zip(records, arrived, strict=True):
        assert item["gesture_id"] == event["gesture_id"]
        assert item["action_id"] == event["action_id"] and item["label"] == event["target"]
        assert event["host_ns"] == item["posted_samples"][-1]["t_ns"]
        assert item["dwell"]["end_ns"] >= item["dwell"]["start_ns"] >= event["host_ns"]
        assert event["rect"]["w"] == item["planning"]["target_rect"][2]
        plan = item["planning"]
        assert plan["effective_width_pt"] >= 4 and event["uncertainty_ns"] <= 2_000_000
        assert plan["arcs_tried"] == [r["arc"] for r in plan["arcs_rejected"]] + [plan["arc_admitted"]]
    log = rows(fw.session, "session.jsonl")
    assert [row["action_id"] for row in log if row["kind"] == "receipt"] == actions
    assert all(r["what"] != "pressed" for r in ledger)
    assert fw("do", "click", str(_id(out, "8")), "--no-judge")[0] != 0
    assert world.presses == ["7", "8", "7"]


def test_begin_after_start_done_once_and_legacy_off(fw, world, filmed):
    _start(fw)
    path = fw.session / take_events.NAME
    assert not path.exists()
    assert fw("take", "begin")[0] == 0 and path.stat().st_mode & 0o077 == 0
    assert fw("take", "begin")[0] != 0
    code, out, err = fw("done", "--no-judge")
    assert code == 0, (out, err)
    assert [r["what"] for r in rows(fw.session)] == ["take_start", "take_end"]


@pytest.mark.parametrize("fault", ["missing", "torn", "symlink", "unclosed", "mode"])
def test_invalid_ledger_cannot_authorize_new_input(fw, world, filmed, tmp_path, fault):
    out = _start(fw, "--timeline")
    path = fw.session / take_events.NAME
    old = path.read_bytes()
    if fault == "missing":
        path.unlink()
    elif fault == "torn":
        path.write_bytes(old[:-1])
    elif fault == "mode":
        path.chmod(0o644)
    elif fault == "unclosed":
        row = rows(fw.session)[0]
        row.update(action_id="interrupted", what="action_start")
        path.write_bytes(old + json.dumps(row).encode() + b"\n")
    else:
        path.rename(tmp_path / "other")
        path.symlink_to(tmp_path / "other")
    assert fw("do", "click", str(_id(out, "7")), "--no-judge")[0] != 0
    assert not world.presses and not filmed.events


@pytest.mark.parametrize("fault", ["clean", "late", "interrupted", "unavailable_sdk", "missing",
                                   "bad_clock", "unreleased", "repeated_release", "mislanded"])
def test_optional_capabilities_and_release_never_fabricate_an_arrival(tmp_path, fault):
    s = session.SessionState(str(tmp_path), "Scratch", 1, 2, "demo",
                             filmed=Filmed((100, 30, 400, 300), (110, 60, 380, 260)).to_record())
    take_events.begin(s)
    with take_events.action(tmp_path, vars(s), "drag-points") as a:
        now = pointer_trace.uptime_raw_ns()
        post = {"x": 150, "y": 92, "t_ns": now, "post_returned_ns": now + (2_100_000 if fault == "late" else 0)}
        a.gesture({"kind": "drag", "gesture_id": str(uuid.uuid4()),
                   "posted_samples": [] if fault == "missing" else [{**post, "event": kind} for kind in ("down", "drag", "up")],
                   "completeness": "unavailable_sdk_samples" if fault == "unavailable_sdk" else "complete",
                   "geometry_complete": True, "label": "PRIVATE_SENTINEL", "final_measured_ns": now,
                   "clock_mapping_uncertainty_ns": 2_000_001 if fault == "bad_clock" else 1,
                   "requested_target": [150, 92], "final_location": [154 if fault == "mislanded" else 150, 92],
                   "claim_kept": fault == "unreleased", "extra_release": fault == "repeated_release",
                   "outcome": "interrupted" if fault == "interrupted" else "dropped"})
        if fault == "late":
            time.sleep(0.004)
    ledger = rows(tmp_path)
    assert "PRIVATE_SENTINEL" not in str(ledger)
    assert sum(r["what"] == "pointer_arrived" for r in ledger) == int(fault == "clean")
    if fault in ("repeated_release", "unreleased"):
        assert next(r for r in ledger if r["what"] == "release")["status"] == "uncertain"

