"""Offline checks for the fixed X11 publication projection."""

import hashlib
import json
from copy import deepcopy

import pytest

from evals.film_take import Refused
from scripts.linux import portable_proof as proof


def arm():
    checks = dict.fromkeys(("accessibility", "start", "holder", "geometry", "initial", "journey", "result",
                            "operator", "export", "done", "released", "cleanup", "capacity", "descendants",
                            "warm_commands", "worker_exit", "command_stamps"), True)
    return {
        "record_mode": "capture_warm_harbor", "scenario": "journey_harbor", "commit": "c" * 40,
        "checks": checks, "errors": {}, "arm_passed": True, "qualified": False, "input": "PRIVATE_TOKEN",
        "evidence": {"warm_commands": {"started": True, "reaped": True, "exit": 0, "stamps_sha256": "a" * 64},
                     "denied_before": 4, "denied_after": 4, "verified": True, "journey": {
            "matched_form": True, "mandatory_arrivals": True, "capture": "unassessed", "steps": 9, "phase": 9,
            "arrived": 7, "confirmed": 7, "focus_observed": 2, "private": "PRIVATE_TOKEN",
        }},
    }


@pytest.mark.parametrize("change", [
    lambda r: r["checks"].update(released=False),
    lambda r: r["checks"].pop("operator"),
    lambda r: r["checks"].pop("worker_exit"),
    lambda r: r["checks"].pop("command_stamps"),
    lambda r: r["checks"].pop("warm_commands"),
    lambda r: r.update(record_mode="capture_harbor"),
    lambda r: r["evidence"].pop("warm_commands"),
    lambda r: r["evidence"]["warm_commands"].update(started=False),
    lambda r: r["evidence"]["warm_commands"].update(reaped=False),
    lambda r: r["evidence"]["warm_commands"].update(exit=False),
    lambda r: r["evidence"]["warm_commands"].update(exit=1),
    lambda r: r["evidence"]["warm_commands"].update(stamps_sha256="wrong"),
    lambda r: r.update(record_mode="capture_folio"),
    lambda r: r["evidence"].update(verified=False),
    lambda r: r["evidence"].update(denied_after=5),
    lambda r: r["evidence"]["journey"].update(confirmed=9),
    lambda r: r["evidence"]["journey"].update(matched_form=False),
])
def test_only_checked_application_counts_cross_the_boundary(change):
    source = arm()
    allowed = proof._guest(source)
    assert allowed["app"] == "harbor" and allowed["commands"] == "warm"
    assert "PRIVATE_TOKEN" not in str(allowed)
    change(source)
    with pytest.raises(Refused):
        proof._guest(source)


def verdict():
    return {
        "recorded_take": {
            "source_binding_sha256": "c" * 64, "capture_verified": False, "interrupted": False,
            "actions": 9, "dispatched": 9, "events": 59, "arrivals": 7, "unassessed": 2, "confirmed": 7,
            "aligned_arrivals": 0, "calibrated_shapes": [], "detected_shapes": {}, "decoded_samples": 0,
            "capture": {"clock_synced": True, "frame_clock_joined": True, "g8_clock_synced": True, "legs": 9,
                        "g8_decoded_lag_frames": None, "capture_verified": False, "basis": "capture_frame_clock",
                        "gates": {"G1": True, "G5": None, "G7": None, "G8": None, "G9": True}},
        },
        "cinema_poster": {"capture_verified": False, "samples": 99, "legs": 9, "p99_gap_ms": 10.0,
                          "gates_v1": {"G1": True, "G2": False, "G3": False, "G4": True, "G6": None}},
        "proof_summary": {"confirmed_receipts": 7, "refused_or_noop_receipts": 2, "gestures_complete": 9,
                          "verdict": "failed", "gestures_incomplete": 0, "partial_receipts": 0,
                          "unverifiable_receipts": 0, "unknown_or_ambiguous_ops": 0},
    }


@pytest.mark.parametrize("change", [
    lambda r: r["proof_summary"].update(verdict="confirmed"),
    lambda r: r["recorded_take"].update(source_binding_sha256="b" * 64),
    lambda r: r["recorded_take"].update(events=60),
    lambda r: r["recorded_take"]["capture"].update(frame_clock_joined=False),
    lambda r: r["recorded_take"]["capture"]["gates"].update(G8=True),
    lambda r: r["recorded_take"].update(aligned_arrivals=1),
    lambda r: r["recorded_take"].update(confirmed=9),
    lambda r: r["cinema_poster"].update(p99_gap_ms=float("nan")),
])
def test_cannot_publish_a_changed_or_overstated_verdict(change):
    members = {"take-binding": "c" * 64, "video": "d" * 64}
    doc = verdict()
    reference = deepcopy(doc)
    result = proof._analysis(doc, members, 59, 99)
    assert doc == reference
    assert result["capture_verified"] is False and result["aligned_arrivals"] == 0
    change(doc)
    with pytest.raises(Refused):
        proof._analysis(doc, members, 59, 99)


def test_decoded_position_requires_same_media():
    members = {"take-binding": "c" * 64, "video": "d" * 64}
    doc = verdict()
    recorded = doc["recorded_take"]
    recorded.update(calibrated_shapes=["default", "pointer", "text"], decoded_samples=30,
                    detected_shapes={"text": 3, "pointer": 27}, aligned_arrivals=5)
    recorded["capture"].update(decoded_by="verify-media/iclk-sprite-v1", basis="decoded_cursor",
                               decoded_media_sha256=members["video"])
    assert proof._analysis(doc, members, 59, 99)["aligned_arrivals"] == 5
    members["video"] = "a" * 64
    with pytest.raises(Refused, match="decoded_unbound"):
        proof._analysis(doc, members, 59, 99)


def stamped_take():
    commands, events = [], []

    def add(command, code=0):
        start = 100 * (len(commands) + 1)
        row = {"command": command, "exit_code": code, "request_ns": start, "return_ns": start + 90}
        if command in ("look", "preflight", "do"):
            row.update(started_ns=start+10, ended_ns=start+80)
        if command == "preflight":
            row.update(preflight_sha256="b" * 64)
        if command == "do":
            ref = "act_" + str(len(commands))
            row.update(action_id=ref)
            events.extend([{"action_id": ref, "what": "action_start", "host_ns": start+15},
                           {"action_id": ref, "what": "action_end", "host_ns": start+60}])
        if command.startswith("take "):
            events.append({"what": "take_start" if command == "take begin" else "take_end", "host_ns": start+40})
        commands.append(row)

    add("start")
    for i in range(9):
        if i in (4, 6):
            add("look")
            add("preflight", 4)
        add("look")
        add("preflight")
        if not i:
            add("take begin")
        add("do")
        if i in (2, 8):
            add("look")
    add("take end")
    add("done")
    return {"schema": "film-command-stamps/1", "clock": "CLOCK_MONOTONIC", "ledger_sha256": "c" * 64,
            "route": "journey", "commands": commands}, events


def save_stamps(base, receipt, obj):
    raw = json.dumps(obj).encode()
    dest = base / "command-stamps.json"
    dest.write_bytes(raw)
    dest.chmod(0o600)
    receipt["evidence"]["warm_commands"]["stamps_sha256"] = hashlib.sha256(raw).hexdigest()


@pytest.mark.parametrize("change", [
    lambda stamps, rows: stamps.update(clock="CLOCK_UPTIME_RAW"),
    lambda stamps, rows: stamps.update(route="panel_filter"),
    lambda stamps, rows: stamps.update(ledger_sha256=""),
    lambda stamps, rows: rows[2].pop("preflight_sha256"),
    lambda stamps, rows: rows[2].update(preflight_sha256="private"),
    lambda stamps, rows: rows[3].update(return_ns=433),
    lambda stamps, rows: rows[4].update(started_ns=521),
    lambda stamps, rows: rows[4].update(ended_ns=550),
    lambda stamps, rows: rows[4].update(action_id=rows[7]["action_id"]),
    lambda stamps, rows: rows[5].update(request_ns=580),
    lambda stamps, rows: rows[7].update(exit_code=False),
    lambda stamps, rows: rows[7].update(secret="PRIVATE_TOKEN"),
    lambda stamps, rows: rows.pop(5),
    lambda stamps, rows: rows.insert(-2, rows[4]),
    lambda stamps, rows: rows.append(rows[1]),
    lambda stamps, rows: next(r for r in rows if r["exit_code"] == 4).update(exit_code=0),
    lambda stamps, rows: rows[-2].update(request_ns=rows[-2]["return_ns"]),
])
def test_exported_warm_schedule_checks_even_rehashed_commands(tmp_path, change):
    receipt = arm()
    stamps, events = stamped_take()
    save_stamps(tmp_path, receipt, stamps)
    valid = proof._command_stamps(tmp_path, receipt, events)
    assert valid["dispatches"] == 9 and valid["preflights"] == 11
    assert "act_" not in str(valid)
    change(stamps, stamps["commands"])
    save_stamps(tmp_path, receipt, stamps)
    with pytest.raises(Refused):
        proof._command_stamps(tmp_path, receipt, events)


def test_missing_replaced_and_mislabeled_command_evidence(tmp_path):
    receipt = arm()
    stamps, events = stamped_take()
    with pytest.raises(Refused):
        proof._command_stamps(tmp_path, receipt, events)
    save_stamps(tmp_path, receipt, stamps)
    receipt["evidence"]["warm_commands"]["stamps_sha256"] = "e" * 64
    with pytest.raises(Refused):
        proof._command_stamps(tmp_path, receipt, events)
    receipt["record_mode"] = "capture_harbor"
    del receipt["evidence"]["warm_commands"]
    for check in ("command_stamps", "worker_exit", "warm_commands"):
        del receipt["checks"][check]
    assert proof._guest(receipt)["commands"] == "cold"
    with pytest.raises(Refused):
        proof._command_stamps(tmp_path, receipt, events)
    (tmp_path / "command-stamps.json").unlink()
    assert proof._command_stamps(tmp_path, receipt, events) is None


@pytest.mark.parametrize("corrupt", ["missing", "moved", "uncertain", "late", "inferred", "press", "extra",
                                      "unfocused", "unspecified"])
def test_focused_receipts_require_matching_code_and_acknowledgement(corrupt):
    receipts = [{"action_id": i, "effect": "confirmed"} for i in range(9)]
    rows = []
    for i in (4, 6):
        receipts[i]["code"] = "field_focus_changed"
        for event in (
            {"what": "action_start"}, {"what": "pointer_arrived"},
            {"what": "click_returned", "basis": "browser_press_ack", "uncertainty_ns": 5_000_000},
            {"what": "observed", "basis": "first_matching_observation", "condition": "focused"},
            {"what": "held", "basis": "reading_hold"},
            {"what": "action_end", "application_effect": "confirmed", "dispatched": True,
             "status": "returned", "exit_code": 0},
        ):
            rows.append({"action_id": i, **event})
    proof._verify_receipts(receipts, rows, 2)
    if corrupt == "missing":
        del receipts[6]["code"]
    elif corrupt == "moved":
        receipts[3]["code"] = receipts[4]["code"]
    elif corrupt == "uncertain":
        rows[-1]["dispatched"] = None
    elif corrupt == "late":
        rows[2]["what"] = "pressed"
    elif corrupt == "inferred":
        rows[3]["basis"] = "guessed"
    elif corrupt == "press":
        del rows[2]
    elif corrupt == "unfocused":
        rows[3]["condition"] = "visible"
    elif corrupt == "unspecified":
        del rows[3]["condition"]
    else:
        rows.append(rows[2])
    with pytest.raises(Refused):
        proof._verify_receipts(receipts, rows, 2)


def test_focus_qualification_preserves_unjudged_outcome():
    source = arm()
    fields = source["evidence"]["journey"]
    fields.update(confirmed=9, focus_transitions=2)
    assert proof._guest(source)["focus_transitions"] == 2
    fields.update(confirmed=8, focus_transitions=1)
    with pytest.raises(Refused):
        proof._guest(source)
    doc = verdict()
    doc["recorded_take"]["confirmed"] = 9
    summary = doc["proof_summary"]
    summary.update(confirmed_receipts=9, refused_or_noop_receipts=0, verdict="unverifiable",
                   reasons=["session.jsonl records a done line banded not_judged"])
    members = {"take-binding": "c" * 64}
    assert proof._analysis(doc, members, 59, 99, 2)["proof_verdict"] == "unverifiable"
    with pytest.raises(Refused):
        proof._analysis(doc, members, 59, 99)
    summary["verdict"] = "verified"
    with pytest.raises(Refused):
        proof._analysis(doc, members, 59, 99, 2)
    summary.update(verdict="unverifiable", reasons=[])
    with pytest.raises(Refused):
        proof._analysis(doc, members, 59, 99, 2)


def test_verified_gap_durations_partition_without_ids_or_absolute_times(tmp_path):
    stamps, events = stamped_take()
    receipt = arm()
    save_stamps(tmp_path, receipt, stamps)
    ordinary = proof._command_stamps(tmp_path, receipt, events)
    measured = proof._command_stamps(tmp_path, receipt, events, gaps=True)
    parts = measured.pop("accounting")
    assert ordinary == measured
    gaps = parts["gaps"]
    assert len(gaps) == 8 and gaps[0] == {
        "after_action": 1, "action_overhead_ns": 25, "return_ns": 30, "host_ns": 30, "preparation_ns": 30,
        "look_ns": 70, "preflight_ns": 70, "total_ns": 255,
    }
    assert [row["after_action"] for row in gaps if row["preflight_ns"] == 140] == [4, 6]
    assert parts["total_ns"] == sum(row["total_ns"] for row in gaps) == sum(parts["totals"].values())
    assert parts["totals"] == {key: sum(row[key] for row in gaps) for key in parts["totals"]}
    assert not any(k in str(parts) for k in ("act_", "PRIVATE_TOKEN", "started_ns", "host_ticks", "sha256"))
    for row in stamps["commands"] + events:
        for k in ("request_ns", "started_ns", "ended_ns", "return_ns", "host_ns"):
            if k in row:
                row[k] += 12_345_678_900
    save_stamps(tmp_path, receipt, stamps)
    assert proof._command_stamps(tmp_path, receipt, events, gaps=True)["accounting"] == parts


@pytest.mark.parametrize("fault", ["cold", "digest", "overlap", "missing", "orphan", "misordered", "mismatch"])
def test_gap_analysis_rejects_invalid_or_missing_evidence(tmp_path, fault):
    stamps, events = stamped_take()
    receipt = arm()
    commands = stamps["commands"]
    if fault == "cold":
        receipt["record_mode"] = "capture_harbor"
    elif fault == "overlap":
        commands[5]["request_ns"] = commands[4]["return_ns"] - 1
    elif fault == "missing":
        commands.pop(5)
    elif fault == "orphan":
        events[1]["action_id"] = "unknown"
    elif fault == "misordered":
        commands[5:7] = commands[5:7][::-1]
    elif fault == "mismatch":
        commands[4]["action_id"] = commands[7]["action_id"]
    if fault != "cold":
        save_stamps(tmp_path, receipt, stamps)
        if fault == "digest":
            receipt["evidence"]["warm_commands"]["stamps_sha256"] = "e" * 64
    with pytest.raises(Refused):
        proof._command_stamps(tmp_path, receipt, events, gaps=True)


@pytest.mark.parametrize("change", [
    {"completed": True}, {"completed": 1}, {"max_gap_ns": 3_000_000_001}, {"elapsed_ns": 0},
    {"elapsed_ns": 600_000_000_001, "completed": 300}, {"elapsed_ns": 7_000_000_000},
    {"extra": "PRIVATE"}, {"max_gap_ns": 6, "elapsed_ns": 3}, {"elapsed_ns": 3_000_000_000},
])
def test_recording_observer_receipt_owns_only_bounded_aggregates(change):
    info = {"completed": 2, "max_gap_ns": 3_000_000_000, "elapsed_ns": 6_000_000_000}
    assert proof._observer(info, 4_000_000_000) == info
    with pytest.raises(Refused, match="observer_invalid"):
        proof._observer({**info, **change}, 4_000_000_000)


@pytest.mark.parametrize("change", [
    lambda e: e.pop("observer"),
    lambda e: e.update(guard_schedule="outer_and_command" if e["guard_schedule"] == "command" else "command"),
    lambda e: e["recording"].update(fps=30),
    lambda e: e["recording"].update(fps={"num": 30, "den": True}),
    lambda e: e["recording"].update(fps={"num": 60, "den": 1}),
    lambda e: e["journey"].update(focus_transitions=0, confirmed=7),
])
@pytest.mark.parametrize("mode", ["paced", "flow"])
def test_rated_arm_requires_its_exact_schedule_and_recorder_rate(change, mode):
    report = arm()
    report["record_mode"] = f"capture_{mode}_harbor"
    e = report["evidence"]
    e.update(observer={"completed": 3, "max_gap_ns": 2, "elapsed_ns": 5},
             guard_schedule="command" if mode == "flow" else "outer_and_command",
             recording={"fps": {"num": 30, "den": 1}})
    e["journey"].update(focus_transitions=2, confirmed=9)
    assert proof._guest(report)["capture_fps"] == 30
    change(e)
    with pytest.raises(Refused):
        proof._guest(report)


@pytest.mark.parametrize("change", [
    lambda g: g[0]["dwell"].update(capture_fps=20),
    lambda g: g[1].pop("dwell"),
    lambda g: g[2]["planning"].update(profile="natural"),
    lambda g: g[3]["planning"].update(timing="STEADY"),
    lambda g: g[4].update(posted_samples=[]),
    lambda g: g[5].update(dwell=g[0]["dwell"]),
    lambda g: g[6]["planning"].update(planner_target_known=False),
    lambda g: g[7].update(planned_samples=[{}]),
    lambda g: g[8]["planning"].update(effective_width_pt=50),
])
def test_paced_journey_requires_seven_evidenced_moves_and_two_stationary_typing_steps(change):
    still = {"kind": "approach", "outcome": "arrived", "completeness": "complete",
             "planned_samples": [], "posted_samples": []}
    rect = [24, 15, 99, 32]
    move = {**still, "posted_samples": [{"event": "move"}], "target_rect": rect,
            "planning": {"timing": "FITTS", "profile": "efficient", "planner_target_known": True,
                         "target_rect": rect, "effective_width_pt": 32},
            "dwell": {"capture_fps": 30, "minimum_frames": 3, "base_dwell_s": 0.06, "planned_s": 0.1,
                      "actual_s": 0.101, "start_ns": 1_000_000, "end_ns": 103_000_000}}
    rows = [deepcopy(still if i in (5, 7) else move) for i in range(9)]
    proof._journey_profile(rows, True)
    with pytest.raises(Refused, match="bad_capture_rate"):
        proof._journey_profile(rows, False)
    change(rows)
    with pytest.raises(Refused):
        proof._journey_profile(rows, True)
