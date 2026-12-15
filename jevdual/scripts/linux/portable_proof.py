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


def _guest(receipt):
    layout = receipt["record_mode"]
    match = re.fullmatch(r"capture_(warm_)?(harbor|folio)", layout)
    require(match and receipt["scenario"] == "journey_" + match[2] and
            re.fullmatch("[a-f0-9]{40}", receipt["commit"]), "wrong_arm")
    need = {"accessibility", "start", "holder", "geometry", "initial", "journey", "result", "operator",
            "export", "done", "released", "cleanup", "capacity", "descendants"}
    checks = receipt["checks"]
    evidence = receipt["evidence"]
    require(receipt["arm_passed"] is True and receipt["qualified"] is False and not receipt["errors"]
            and need <= checks.keys() and all(value is True for value in checks.values())
            and _count(evidence["denied_before"]) == _count(evidence["denied_after"]), "arm_incomplete")
    worker_checks = {"warm_commands", "worker_exit", "command_stamps"}
    if match[1]:
        status = evidence.get("warm_commands")
        require(worker_checks <= checks.keys() and isinstance(status, dict)
                and status.get("started") is status.get("reaped") is True
                and type(status.get("exit")) is int and status["exit"] == 0
                and isinstance(status.get("stamps_sha256"), str)
                and re.fullmatch("[a-f0-9]{64}", status["stamps_sha256"]), "worker_unconfirmed")
    else:
        require(not worker_checks.intersection(checks) and "warm_commands" not in evidence, "unexpected_worker")
    journey = evidence["journey"]
    focus = _count(journey.get("focus_transitions", 0), 2)
    require(focus in (0, 2) and evidence["verified"] is True and journey["matched_form"] is True
            and journey["mandatory_arrivals"] is True and journey["capture"] == "unassessed"
            and _count(journey["steps"]) == _count(journey["phase"]) == 9 and _count(journey["arrived"]) == 7
            and _count(journey["confirmed"]) == 7 + focus and _count(journey["focus_observed"]) == 2,
            "application_unconfirmed")
    return {"app": match[2], "commands": "warm" if match[1] else "cold", "commit": receipt["commit"],
            "guest_checks": True, "single_save_verified_by_guest": True,
            **({"focus_transitions": focus} if focus else {})}


def _command_stamps(base, guest, events):
    """Check the guest's exact stamp bytes against the exported action intervals.

    Original preflights and the pre-projection ledger were checked on the guest.
    The exported ledger intentionally has a different digest.
    """
    path = base / warm_commands.STAMPS
    if not guest["record_mode"].startswith("capture_warm_"):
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
        warm_commands.verify_intervals(commands, obj["route"], take, actions, read=None)
        probes = [row for row in commands if row["command"] == "preflight"]
        require(all(re.fullmatch("[a-f0-9]{64}", row["preflight_sha256"]) for row in probes), "warm_stamps_invalid")
        return {"commands": len(commands), "preflights": len(probes), "dispatches": len(actions),
                "focus_probes": sum(row["exit_code"] == 4 for row in probes), "stamps_sha256": digest}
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
                    ] and rows[3]["basis"] == "first_matching_observation" and rows[4]["basis"] == "reading_hold"
                    and rows[-1]["application_effect"] == expected and rows[-1]["dispatched"] is True
                    and rows[-1]["status"] == "returned" and _count(rows[-1]["exit_code"]) == 0,
                    "focus_proof_mismatch")


def _actions(session, events, gestures, binding, focus):
    starts = [e for e in events if e["what"] == "action_start"]
    ids = [e["action_id"] for e in starts]
    receipts = [r for r in session if r["kind"] == "receipt"]
    require(len(ids) == len(set(ids)) == len(receipts) == len(gestures) == 9
            and binding["clock"] == "CLOCK_MONOTONIC"
            and all(e["clock"] == binding["clock"] and e["take"] == binding["take"] for e in events)
            and [r["action_id"] for r in receipts] == [g["action_id"] for g in gestures] == ids
            and all(r["take"] == binding["take"] for r in receipts + gestures)
            and all(r["dispatched"] is True for r in receipts)
            and [r.get("band") for r in session if r["kind"] == "done"] == ["not_judged"], "receipt_mismatch")
    _verify_receipts(receipts, events, focus)
    require([e["action_id"] for e in events if e["what"] == "pointer_arrived"] ==
            [ids[i] for i in [0, 1, 2, 3, 4, 6, 8]]
            and [e["action_id"] for e in events if e["what"] == "typed"] == [ids[5], ids[7]]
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
            and meta["clock"] == observed["clock"] == binding["clock"], "recorder_changed")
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


def _analysis(doc, members, event_count, samples, focus=0):
    recorded, poster, verdict = doc["recorded_take"], doc["cinema_poster"], doc["proof_summary"]
    capture = recorded["capture"]
    require(recorded["source_binding_sha256"] == members["take-binding"], "foreign_assessment")
    expected = "unverifiable" if focus == 2 else "failed"
    require(focus in (0, 2) and (not focus or verdict.get("reasons") == [
        "session.jsonl records a done line banded not_judged",
    ]), "incorrect_verdict")
    require(capture["clock_synced"] is capture["frame_clock_joined"] is capture["g8_clock_synced"] is True
            and recorded["capture_verified"] is capture["capture_verified"] is poster["capture_verified"] is False
            and recorded["interrupted"] is False and verdict["verdict"] == expected
            and _count(recorded["actions"]) == _count(recorded["dispatched"]) == _count(poster["legs"]) == 9
            and _count(capture["legs"]) == _count(verdict["gestures_complete"]) == 9
            and _count(recorded["events"]) == event_count and _count(poster["samples"]) == samples
            and _count(recorded["arrivals"]) == 7 and _count(recorded["unassessed"]) == 2
            and _count(recorded["confirmed"]) == _count(verdict["confirmed_receipts"]) == 7 + focus
            and _count(verdict["refused_or_noop_receipts"]) == 2 - focus
            and all(_count(verdict[k]) == 0 for k in ("gestures_incomplete", "partial_receipts",
                                                       "unverifiable_receipts", "unknown_or_ambiguous_ops")),
            "incorrect_verdict")
    aligned = _count(recorded["aligned_arrivals"], 7)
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
    return {"poster_gates": _gates(poster["gates_v1"], ("G1", "G2", "G3", "G4", "G6")),
            "capture_gates": _gates(capture["gates"], ("G1", "G5", "G7", "G8", "G9")),
            "capture_verified": False, "proof_verdict": expected, "poster_p99_gap_ms": p99,
            "poster_samples": samples, "aligned_arrivals": aligned, "arrivals": 7, "decoded_samples": n,
            "detected_shapes": detected, "decoded_lag_frames": lag}


def reconcile(base: Path, receipt: Path, assessment: Path, reopen: Path) -> dict:
    guest = _object(receipt)
    summary = _guest(guest)
    evidence = guest["evidence"]
    raw = {k: tx._read(base / "export" / v, tx.MAX_SIDECAR, private=True) for k, v in PROOF.items()}
    events, gestures, session = (tx._jsonl(raw[k], k) for k in ("take-events", "pointer-gestures", "proof-session"))
    binding = tx._json(raw["take-binding"], "binding")
    focus = summary.get("focus_transitions", 0)
    timing = _actions(session, events, gestures, binding, focus)
    if stamps := _command_stamps(base, guest, events):
        summary["worker"] = stamps
    members, recorder, frames = _verify_recording(base / "capture", binding, evidence, events)
    members.update({k: _sha(v) for k, v in raw.items()})
    for name, role in (("media", "video"), ("capture", "capture"), ("frames", "frames"),
                       ("session", "proof-session"), ("events", "take-events"), ("gestures", "pointer-gestures")):
        key = name + "_sha256"
        require(binding[key] == members[role] == evidence["proof"][key], "binding_mismatch")
    opened = _reopened(_object(reopen), members, recorder, len(events))
    samples = sum(len(row["posted_samples"]) for row in gestures)
    require(_count(evidence["posted_moves"]) == samples, "post_count_mismatch")
    analysis = _analysis(_object(assessment), members, len(events), samples, focus)
    return {**summary, "frames": frames, "timing": timing, "project": opened, "cinema": analysis}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for argument in ("base", "receipt", "assessment", "reopen"):
        parser.add_argument(argument, type=Path)
    try:
        result = reconcile(**vars(parser.parse_args()))
    except Exception:  # noqa: BLE001 - private input must never be copied to stderr
        parser.exit(1, "The original X11 operation and its verification records did not reconcile.\n")
    print(json.dumps(result, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
