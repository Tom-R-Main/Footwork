"""Reconcile a private recorded X11 dev journey. Never publish paths, IDs or text."""

import argparse
import json
import math
import re
from pathlib import Path
from types import SimpleNamespace

from jevdual import take_export as tx

from evals.film_recorder import operator
from evals.film_take import Refused, require, warm_commands
from evals.film_take.filter_summary import _count, _object, _sha
from evals.film_take.journey_summary import PROOF, _reopened, _time_spans
from scripts.linux.portable_supervisor import (
    DWELL_MODES,
    FILTER_MODES,
    MODES,
    ONCE_MODES,
    PACED_MODES,
    PKEYSTROKE_MODES,
    PMIXED_MODES,
    RATED_MODES,
    WARM_MODES,
)


def _guest(receipt):
    layout = receipt["record_mode"]
    require(layout in MODES and layout != "capture_probe", "wrong_arm")
    panel = layout in FILTER_MODES
    require(receipt["scenario"] == ("panel_filter" if panel else "journey_" + MODES[layout]) and
            re.fullmatch("[a-f0-9]{40}", receipt["commit"]), "wrong_arm")
    need = {"accessibility", "start", "holder", "geometry", "initial", "filter" if panel else "journey", "result", "operator",
            "export", "done", "released", "cleanup", "capacity", "descendants"}
    checks = receipt["checks"]
    evidence = receipt["evidence"]
    require(receipt["arm_passed"] is True and receipt["qualified"] is False and not receipt["errors"]
            and need <= checks.keys() and all(value is True for value in checks.values())
            and _count(evidence["denied_before"]) == _count(evidence["denied_after"]), "arm_incomplete")
    worker_checks = {"warm_commands", "worker_exit", "command_stamps"}
    if layout in WARM_MODES:
        status = evidence.get("warm_commands")
        require(worker_checks <= checks.keys() and isinstance(status, dict)
                and status.get("started") is status.get("reaped") is True
                and type(status.get("exit")) is int and status["exit"] == 0
                and isinstance(status.get("stamps_sha256"), str)
                and re.fullmatch("[a-f0-9]{64}", status["stamps_sha256"]), "worker_unconfirmed")
    else:
        require(not worker_checks.intersection(checks) and "warm_commands" not in evidence, "unexpected_worker")
    if panel:
        details = evidence["filter"]
        framed = layout in DWELL_MODES
        require(details.get("capture_fps") == 30 if framed else "capture_fps" not in details, "bad_capture_rate")
        require(evidence["verified"] is evidence["final_page_unchanged"] is True
                and evidence["all_approaches_complete"] is True and _count(evidence["approaches"]) == 2
                and [r["status"] for r in evidence["motion"]] == ["arrived", "arrived"]
                and details["profile"] == "efficient" and details["post_capture_readback"] is True
                and _count(details["selection_count"]) == 1 and _count(details["displacement_px"]) == 400
                and 0 < _count(details["panel_events"]) == _count(evidence["final_events"]) - 1
                and "journey" not in evidence and "journey" not in checks, "application_unconfirmed")
        return {"app": FILTER_MODES[layout], "commands": "cold", "commit": receipt["commit"],
                "guest_checks": True, "scenario": "panel_filter", "profile": "efficient",
                "single_selection_verified_by_guest": True, **({"capture_fps": 30} if framed else {})}
    journey = evidence["journey"]
    focus = _count(journey.get("focus_transitions", 0), 2)
    require(focus in (0, 2) and evidence["verified"] is True and journey["matched_form"] is True
            and journey["mandatory_arrivals"] is True and journey["capture"] == "unassessed"
            and _count(journey["steps"]) == _count(journey["phase"]) == 9 and _count(journey["arrived"]) == 7
            and _count(journey["confirmed"]) == 7 + focus and _count(journey["focus_observed"]) == 2,
            "application_unconfirmed")
    if layout in PACED_MODES:
        rate = evidence.get("recording", {}).get("fps")
        schedule = "command" if layout in ONCE_MODES else "outer_and_command"
        require(focus == 2 and "observer" in evidence and evidence.get("guard_schedule") == schedule
                and rate == operator.FPS and all(type(v) is int for v in rate.values()),
                "paced_recording_incomplete")
    return {"app": MODES[layout], "commands": "warm" if layout in WARM_MODES else "cold", "commit": receipt["commit"],
            **({"profile": "efficient", "capture_fps": 30} if layout in PACED_MODES else {}),
            "guest_checks": True, "single_save_verified_by_guest": True,
            **({"focus_transitions": focus} if focus else {})}


def _command_stamps(base, guest, events, *, gaps=False):
    """Check the guest's exact stamp bytes against the exported action intervals.

    Original preflights and the pre-projection ledger were checked on the guest.
    The exported ledger intentionally has a different digest.
    """
    path = base / warm_commands.STAMPS
    mode = guest["record_mode"]
    schedule = guest["evidence"].get("guard_schedule")
    if mode in ONCE_MODES:
        require(schedule == "command", "missing_guard_schedule")
    elif schedule is not None:
        require(mode in WARM_MODES and schedule == "outer_and_command", "wrong_guard_schedule")
    if mode not in WARM_MODES:
        require(not gaps, "gap_measurements_unavailable")
        require(not path.exists() and not path.is_symlink(), "unexpected_worker")
        return None
    try:
        raw = tx._read(path, tx.MAX_SIDECAR, private=True)
        digest = _sha(raw)
        obj = tx._json(raw, "stamps")
        require(digest == guest["evidence"]["warm_commands"]["stamps_sha256"]
                and set(obj) == {"schema", "route", "clock", "commands", "ledger_sha256"}
                and obj["schema"] == warm_commands.SCHEMA and obj["clock"] == "CLOCK_MONOTONIC"
                and obj["route"] == "journey" and re.fullmatch("[a-f0-9]{64}", obj["ledger_sha256"]),
                "warm_stamps_invalid")
        actions = {}
        for event in events:
            if event["what"] == "action_start":
                aid = event["action_id"]
                require(aid not in actions, "warm_stamps_invalid")
                actions[aid] = {"start_ns": event["host_ns"]}
            elif event["what"] == "action_end":
                action = actions[event["action_id"]]
                require("end_ns" not in action, "warm_stamps_invalid")
                action["end_ns"] = event["host_ns"]
        require(len(actions) == 9 and events[0]["what"] == "take_start" and events[-1]["what"] == "take_end",
                "warm_stamps_invalid")
        take = {"start_ns": events[0]["host_ns"], "end_ns": events[-1]["host_ns"]}
        commands = obj["commands"]
        phase_mode = guest["evidence"]["warm_commands"].get("phase_mode")
        require(phase_mode is None or phase_mode == mode, "wrong_phase_mode")
        phases = warm_commands.verify_intervals(
            commands, obj["route"], take, actions, read=None, phase_mode=phase_mode,
        )
        probes = [row for row in commands if row["command"] == "preflight"]
        require(all(re.fullmatch("[a-f0-9]{64}", row["preflight_sha256"]) for row in probes), "warm_stamps_invalid")
        summary = {"commands": len(commands), "preflights": len(probes), "dispatches": len(actions),
                   "focus_probes": sum(row["exit_code"] == 4 for row in probes), "stamps_sha256": digest}
        if phases:
            summary["exclusive_phases_ns"] = phases
        from scripts.linux import portable_check_timing

        timing_digest = guest["evidence"].get("guard_stamps_sha256")
        path = base / portable_check_timing.NAME
        if timing_digest is not None:
            measured = portable_check_timing.project(base, timing_digest, commands, schedule=schedule)
        else:
            require(schedule is None and not path.exists() and not path.is_symlink(), "unexpected_guard_timing")
        if gaps:
            from scripts.linux.portable_gaps import split_verified

            summary["accounting"] = split_verified(commands, actions)
            if timing_digest is not None:
                require(summary["accounting"]["totals"]["host_ns"] == measured["host_ns"],
                        "guard_accounting_error")
                summary["guard_checks"] = measured
        return summary
    except (KeyError, TypeError, IndexError, ValueError, OSError, AttributeError):
        raise Refused("warm_stamps_invalid") from None


def _verify_receipts(receipts, events, focus):
    from evals.film_take.journey import _timing

    require(focus in (0, 2) and len(receipts) == 9, "receipt_mismatch")
    for i, receipt in enumerate(receipts):
        field = i in (4, 6)
        expected = "suspected_noop" if field and not focus else "confirmed"
        proof = field and focus == 2
        require(receipt["effect"] == expected and (receipt.get("code") == "field_focus_changed") is proof,
                "receipt_mismatch")
        if proof:
            rows = [event for event in events if event.get("action_id") == receipt["action_id"]]
            require(len(rows) == 6 and _timing(rows, "click") in ("browser_ack", "return_only")
                    and [e["what"] for e in rows] == [
                        "action_start", "pointer_arrived", rows[2]["what"], "observed", "held", "action_end",
                    ] and rows[3].get("condition") == "focused"
                    and rows[3]["basis"] == "first_matching_observation" and rows[4]["basis"] == "reading_hold"
                    and rows[-1]["application_effect"] == expected and rows[-1]["dispatched"] is True
                    and rows[-1]["status"] == "returned" and _count(rows[-1]["exit_code"]) == 0,
                    "focus_proof_mismatch")


def _dwell_matches(dwell, framed):
    if not isinstance(dwell, dict):
        return False
    if not framed:
        return (dwell.get("planned_s") == 0.06
                and not {"capture_fps", "base_dwell_s", "minimum_frames"}.intersection(dwell))
    start, end, actual = (dwell.get(k) for k in ("start_ns", "end_ns", "actual_s"))
    return (dwell.get("capture_fps") == 30 and dwell.get("base_dwell_s") == 0.06
            and type(dwell.get("minimum_frames")) is int and dwell["minimum_frames"] == 3
            and dwell.get("planned_s") == 0.1 and type(actual) in (int, float)
            and type(start) is int and type(end) is int and 0 < start < end <= 2**63 - 1
            and end - start >= 100_000_000 and 0.1 <= actual <= (end - start + 1) / 1e9)


def _efficient_leg(gesture, framed):
    plan = gesture.get("planning")
    require(isinstance(plan, dict) and plan["timing"] == "FITTS" and plan["profile"] == "efficient"
            and plan["planner_target_known"] is True and plan["target_rect"] == gesture["target_rect"]
            and plan["effective_width_pt"] == max(4, min(plan["target_rect"][2:]))
            and _dwell_matches(gesture.get("dwell"), framed) and gesture["posted_samples"]
            and gesture["kind"] == "approach" and gesture["outcome"] == "arrived"
            and gesture["completeness"] == "complete", "wrong_motion_profile")


def _journey_profile(gestures, framed):
    for i, gesture in enumerate(gestures):
        if not framed:
            require("capture_fps" not in gesture.get("dwell", {}), "bad_capture_rate")
        elif i in (5, 7):
            require(gesture["kind"] == "approach" and gesture["outcome"] == "arrived"
                    and gesture["completeness"] == "complete"
                    and gesture["planned_samples"] == gesture["posted_samples"] == []
                    and "dwell" not in gesture and "planning" not in gesture, "stationary_changed")
        else:
            _efficient_leg(gesture, True)


def _filter_receipts(session, receipts, ids, events, gestures, *, framed=False):
    commands = [r for r in session if r["kind"] == "do"]
    require([r["action_id"] for r in commands] == ids
            and all(r["dispatched"] is True and r["take"] == gestures[0]["take"] for r in commands)
            and all(r["effect"] == "confirmed" and not r.get("code") for r in receipts), "receipt_mismatch")
    for i, gesture in enumerate(gestures):
        _efficient_leg(gesture, framed)
        rows = [r for r in events if r.get("action_id") == ids[i]]
        if i == 0:
            require(len(rows) == 7 and rows[2]["what"] == "scrolling" and _count(rows[2]["wheel_events"]) > 0
                    and rows[3]["what"] == "scrolled" and rows[3]["moved_px"] == 400
                    and rows[4]["what"] == "observed" and rows[4]["condition"] == "visible", "scroll_mismatch")
        else:
            from evals.film_take.journey import _timing

            require(len(rows) == 6 and _timing(rows, "click") in ("browser_ack", "return_only")
                    and rows[3]["what"] == "appeared" and rows[3]["condition"] == "result", "click_mismatch")
        require(rows[0]["what"] == "action_start" and rows[0]["command"] == "do"
                and rows[1]["what"] == "pointer_arrived" and rows[1]["gesture_id"] == gesture["gesture_id"]
                and rows[1]["basis"] == "last_post" and 0 <= _count(rows[1]["uncertainty_ns"], 2_000_000)
                and rows[-3]["basis"] == "first_matching_observation" and rows[-2]["what"] == "held"
                and rows[-2]["basis"] == "reading_hold" and rows[-1]["what"] == "action_end"
                and rows[-1]["application_effect"] == "confirmed" and rows[-1]["dispatched"] is True
                and rows[-1]["status"] == "returned" and _count(rows[-1]["exit_code"]) == 0, "ledger_mismatch")


def _actions(session, events, gestures, binding, focus, *, panel=False, framed=False, mixed=False, keystroke=False):
    starts = [e for e in events if e["what"] == "action_start"]
    ids = [e["action_id"] for e in starts]
    receipts = [r for r in session if r["kind"] == "receipt"]
    require(len(ids) == len(set(ids)) == len(receipts) == len(gestures) == (2 if panel else 9)
            and binding["clock"] == "CLOCK_MONOTONIC"
            and all(e["clock"] == binding["clock"] and e["take"] == binding["take"] for e in events)
            and [r["action_id"] for r in receipts] == [g["action_id"] for g in gestures] == ids
            and all(r["take"] == binding["take"] for r in receipts + gestures)
            and all(r["dispatched"] is True for r in receipts)
            and [r.get("band") for r in session if r["kind"] == "done"] == ["not_judged"], "receipt_mismatch")
    if panel:
        _filter_receipts(session, receipts, ids, events, gestures, framed=framed)
        return _time_spans(events, gestures, panel_filter=True)
    _journey_profile(gestures, framed)
    _verify_receipts(receipts, events, focus)
    typed_bursts = [e.get("bursts") for e in events if e["what"] == "typed"]
    require([e["action_id"] for e in events if e["what"] == "pointer_arrived"] ==
            [ids[i] for i in [0, 1, 2, 3, 4, 6, 8]]
            and [e["action_id"] for e in events if e["what"] == "typed"] == [ids[5], ids[7]]
            and (not mixed or typed_bursts == [2, 2])
            and (not keystroke or typed_bursts == [5, 4])
            and [e["action_id"] for e in events if e["what"] == "scrolled"] == [ids[1]]
            and [e["action_id"] for e in events if e["what"] == "held"] == ids, "ledger_mismatch")
    return _time_spans(events, gestures)


def _verify_recording(root, binding, evidence, events):
    raw = tx._read(root / operator.MARKER, tx.MAX_SIDECAR, private=True)
    paths, hashes = operator.OperatorSeal(operator._directory(root), raw).files(root)
    meta = tx._json(raw, "marker")
    observed = evidence["recording"]
    require(hashes == observed["sha256"]
            and observed["take_sha256"] == meta["files"]["take"]["sha256"]
            and observed["recorder"] == meta["recorder"] and not observed["probe"]
            and binding["window"] == meta["window_pt"] and binding["content"] == meta["content_pt"]
            and meta["clock"] == observed["clock"] == binding["clock"]
            and meta["fps"] == observed["fps"] == operator.FPS, "recorder_changed")
    cap, frames, take = (_object(paths[role]) for role in ("capture", "frames", "take"))
    target = tx._capture(cap, SimpleNamespace(window_id=binding["window_id"]), paths["video"])
    tx._frames(frames, {"start_ns": events[0]["host_ns"], "end_ns": events[-1]["host_ns"]},
               cap["capture_stop_host_ticks"])
    pairs, rows = frames["clock_pairs"], frames["rows"]
    require(operator.operator_records_ok(target, meta["operation_id"], cap, frames, take)
            and take["stopCause"] == "requested" and target["bundle_id"] == "Chromium-browser"
            and cap["audio_source"]["value"] == "silent" and cap["cursor"]["value"] is True
            and frames["timebase"] == {"num": 1, "den": 1} and len(pairs) == 2
            and pairs[0]["host_ticks"] <= rows[0]["display_host_ticks"] <= rows[-1]["display_host_ticks"]
            <= pairs[1]["host_ticks"] and pairs[0]["wall_unix_ns"] < pairs[1]["wall_unix_ns"]
            and len(rows) == _count(cap["frame_counts"]["written"]) == _count(observed["frames"])
            and _count(cap["frame_counts"]["lost"]) == 0, "recorder_inconsistent")
    return ({role: meta["files"][role]["sha256"] for role in paths}, meta["recorder"],
            {k: _count(cap["frame_counts"][k]) for k in ("written", "lost", "repeated", "superseded")})


def _gates(values, expected):
    require(set(values) == set(expected) and all(type(v) is bool or v is None for v in values.values()),
            "unknown_gate")
    return values


def _analysis(doc, members, event_count, samples, focus=0, *, panel=False):
    recorded, poster, verdict = doc["recorded_take"], doc["cinema_poster"], doc["proof_summary"]
    capture = recorded["capture"]
    require(recorded["source_binding_sha256"] == members["take-binding"], "foreign_assessment")
    total, moving, confirmed = (2, 2, 2) if panel else (9, 7, 7 + focus)
    expected = "unverifiable" if confirmed == total else "failed"
    verified = recorded["capture_verified"]
    require(type(verified) is bool and (panel or not verified) and focus in (0, 2) and not (panel and focus)
            and (confirmed < total or verdict.get("reasons") == [
        "session.jsonl records a done line banded not_judged",
    ]), "incorrect_verdict")
    require(capture["clock_synced"] is capture["frame_clock_joined"] is capture["g8_clock_synced"] is True
            and capture["capture_verified"] is verified and poster["capture_verified"] is False
            and recorded["interrupted"] is False and verdict["verdict"] == expected
            and _count(recorded["actions"]) == _count(recorded["dispatched"]) == _count(poster["legs"]) == total
            and _count(capture["legs"]) == _count(verdict["gestures_complete"]) == total
            and _count(recorded["events"]) == event_count and _count(poster["samples"]) == samples
            and _count(recorded["arrivals"]) == moving and _count(recorded["unassessed"]) == total - moving
            and _count(recorded["confirmed"]) == _count(verdict["confirmed_receipts"]) == confirmed
            and _count(verdict["refused_or_noop_receipts"]) == total - confirmed
            and all(_count(verdict[k]) == 0 for k in ("gestures_incomplete", "partial_receipts",
                                                       "unverifiable_receipts", "unknown_or_ambiguous_ops")),
            "incorrect_verdict")
    aligned = _count(recorded["aligned_arrivals"], moving)
    detected = recorded["detected_shapes"]
    n = _count(recorded["decoded_samples"])
    require(set(detected) <= {"default", "pointer", "text"} and sum(_count(v) for v in detected.values()) == n
            and aligned <= n, "bad_shape_counts")
    if recorded["calibrated_shapes"]:
        require(recorded["calibrated_shapes"] == ["default", "pointer", "text"]
                and capture["decoded_by"] == "verify-media/iclk-sprite-v1"
                and capture["basis"] == "decoded_cursor"
                and capture["decoded_media_sha256"] == members["video"], "decoded_unbound")
    else:
        require(n == 0 and capture["basis"] == "capture_frame_clock" and capture["gates"]["G8"] is None,
                "spurious_alignment")
    lag = capture["g8_decoded_lag_frames"]
    p99 = poster["p99_gap_ms"]
    require(type(p99) in (float, int) and math.isfinite(p99) and p99 >= 0
            and (lag is None or type(lag) is int), "bad_telemetry")
    posting = _gates(poster["gates_v1"], ("G1", "G2", "G3", "G4", "G6"))
    gates = _gates(capture["gates"], ("G1", "G5", "G7", "G8", "G9"))
    decision = {}
    if panel:
        require(posting["G6"] is None and poster["seam_crossed"] is False, "unexpected_seam")
        if verified:
            require(aligned == moving and gates["G1"] is gates["G8"] is True and False not in gates.values()
                    and capture["g8_cadence_ok"] is True and lag in (-1, 0, 1)
                    and capture["g5_poster_dwell"] is not False, "incorrect_verdict")
        # The development criterion requires an assessment on every applicable gate.
        decision["all_required_gates"] = (verified and all(gates.values()) and capture["g5_poster_dwell"] is True
                                          and all(value for k, value in posting.items() if k != "G6"))
    return {"poster_gates": posting, "capture_gates": gates, **decision,
            "capture_verified": verified, "proof_verdict": expected, "poster_p99_gap_ms": p99,
            "poster_samples": samples, "aligned_arrivals": aligned, "arrivals": moving, "decoded_samples": n,
            "detected_shapes": detected, "decoded_lag_frames": lag}


def _observer(report, take_ns):
    require(isinstance(report, dict) and set(report) == {"completed", "max_gap_ns", "elapsed_ns"}
            and all(type(v) is int for v in report.values()), "observer_invalid")
    count, gap, elapsed = report["completed"], report["max_gap_ns"], report["elapsed_ns"]
    require(count >= 2 and 0 < gap <= min(3_000_000_000, elapsed)
            and take_ns <= elapsed <= min(600_000_000_000, count * gap), "observer_invalid")
    return {"completed": count, "max_gap_ns": gap, "elapsed_ns": elapsed}


def reconcile(base: Path, receipt: Path, assessment: Path, reopen: Path, *, gaps=False) -> dict:
    guest = _object(receipt)
    summary = _guest(guest)
    evidence = guest["evidence"]
    raw = {k: tx._read(base / "export" / v, tx.MAX_SIDECAR, private=True) for k, v in PROOF.items()}
    events, gestures, session = (tx._jsonl(raw[k], k) for k in ("take-events", "pointer-gestures", "proof-session"))
    binding = tx._json(raw["take-binding"], "binding")
    focus = summary.get("focus_transitions", 0)
    panel = guest["record_mode"] in FILTER_MODES
    timing = _actions(
        session, events, gestures, binding, focus,
        panel=panel, framed=guest["record_mode"] in RATED_MODES,
        mixed=guest["record_mode"] in PMIXED_MODES,
        keystroke=guest["record_mode"] in PKEYSTROKE_MODES,
    )
    if "observer" in evidence:
        summary["observer"] = _observer(evidence["observer"], timing["take_ns"])
    if stamps := _command_stamps(base, guest, events, gaps=gaps):
        if gaps:
            require([r["total_ns"] for r in stamps["accounting"]["gaps"]] == timing["between_actions_ns"],
                    "gap_accounting_error")
        summary["worker"] = stamps
    members, recorder, frames = _verify_recording(base / "capture", binding, evidence, events)
    members.update({k: _sha(v) for k, v in raw.items()})
    for name, role in (("media", "video"), ("capture", "capture"), ("frames", "frames"),
                       ("session", "proof-session"), ("events", "take-events"), ("gestures", "pointer-gestures")):
        key = name + "_sha256"
        require(binding[key] == members[role] == evidence["proof"][key], "binding_mismatch")
    opened = _reopened(_object(reopen), members, recorder, len(events), panel_filter=panel)
    samples = sum(len(row["posted_samples"]) for row in gestures)
    require(_count(evidence["posted_moves"]) == samples, "post_count_mismatch")
    analysis = _analysis(_object(assessment), members, len(events), samples, focus, panel=panel)
    return {**summary, "frames": frames, "timing": timing, "project": opened, "cinema": analysis}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gaps", action="store_true",
                        help="break down inter-action time using a warm X11 journey's verified command stamps")
    for argument in ("base", "receipt", "assessment", "reopen"):
        parser.add_argument(argument, type=Path)
    try:
        result = reconcile(**vars(parser.parse_args()))
    except Exception:  # noqa: BLE001 - private input must never be copied to stderr
        parser.exit(1, "The original X11 operation and its verification records did not reconcile.\n")
    print(json.dumps(result, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
