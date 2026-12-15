"""Reconcile the fixed two-layout development journey without issuing any input.

Read private files only from the fixed inventory. Rebuild the exported proof from
the original streams. Publish counts, durations, revision IDs and member digests.
No observation, file path, command argument or unbounded diagnostic is returned.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import tempfile
from pathlib import Path
from types import SimpleNamespace

from jevdual import take_export as tx

from evals.film_battery.oracle import check_effect
from evals.film_battery.server import setup_bytes
from evals.film_recorder import operator

from . import Refused, require
from .filter_summary import _count, _object, _preflight, _rows, _sha
from .journey import _timing

# In order of execution. Earlier refusals remain in the denominator.
ATTEMPTS = (
    ("harbor", 1, "29e1c077"),
    ("harbor", 2, "a8b19d9e"),
    ("harbor", 3, "a8b19d9e"),
    ("harbor", 4, "3d82f7f3"),
    ("folio", 1, "3d82f7f3"),
    ("folio", 2, "30b5df03"),
)
STEPS = (
    ("orders", "click", "Orders", "visible"), ("panel", "scroll", "All orders", "visible"),
    ("filter", "click", "Closed", "result"), ("projects", "click", "Projects", "visible"),
    ("focus_Name", "click", "Name", "focused"), ("Name", "type", "Name", "result"),
    ("focus_City", "click", "City", "focused"), ("City", "type", "City", "result"),
    ("save", "click", "Save", "result"),
)
PROOF = {
    "proof-session": "session.jsonl", "pointer-gestures": "pointer-gestures.jsonl",
    "take-events": "take-events.jsonl", "take-binding": "take-binding.json",
}
STOPS = {
    ("orders", "do_refused"): "pointer_moved_idle",
    ("focus_Name", "field_changed"): "field_changed",
    ("focus_Name", "preflight_refused"): "preflight_refused",
    ("record", "setup_displaced"): "setup_displaced",
    ("panel", "preflight_refused"): "pointer_changed_before_scroll",
}


def _application(base, app, complete):
    first = _object(base / "before.json")
    final = _object(base / ("after.json" if complete else "failure.json"))
    setup = tx._read(base / "setup.json", tx.MAX_SIDECAR, private=True)
    descriptor = first["setup"]
    require(setup == setup_bytes(descriptor) and descriptor["schema"] == "film-battery/1"
            and descriptor["app"] == app and descriptor["scenario"] == "panel_filter"
            and descriptor["journey"] is True and descriptor["before"] == first["before"]
            and first["before"] == first["after"] and not first["events"] and first["verified"] is False
            and re.fullmatch("[a-f0-9]{64}", first["attempt"]), "invalid_setup")
    for row in (first, final):
        require(row["setup"] == descriptor and row["setup_sha256"] == _sha(setup)
                and row["attempt"] == first["attempt"] and row["before"] == first["before"]
                and row["after"]["app"] == app and all(row["checks"][k] is True for k in
                    ("fresh", "settled", "valid_stream", "viewport_requested")), "mismatched_fixture")
    require(final["last_received_ns"] >= first["last_received_ns"], "stale_fixture")
    checks = check_effect(scenario="panel_filter", journey=True, app=app, before=first["before"],
                          after=final["after"], events=final["events"], artifacts=final["artifacts"])
    saves = sum(e["kind"] == "save-project" for e in final["events"])
    require(checks and all(v is True for v in checks.values()) is complete
            and final["verified"] is complete and saves == int(complete)
            and all(final["checks"].get(k) is v for k, v in checks.items()), "oracle_mismatch")
    return first["attempt"], {"setup_sha256": _sha(setup), "fixture_verified": complete,
                              "fixture_events": _count(len(final["events"])), "saves": saves}


def _operation(base, state):
    root = base / "capture"
    marker = tx._read(root / operator.MARKER, tx.MAX_SIDECAR, private=True)
    paths, hashes = operator.OperatorSeal(operator._directory(root), marker).files(root)
    meta = tx._json(marker, "marker")
    capture, frames, journal = (tx._json(tx._read(paths[role], tx.MAX_SIDECAR), role)
                                for role in ("capture", "frames", "take"))
    target = tx._capture(capture, state, paths["video"])
    require(operator.operator_records_ok(target, meta["operation_id"], capture, frames, journal)
            and journal["stopCause"] == "requested" and target["bundle_id"] == "com.google.Chrome"
            and capture["audio_source"]["value"] == "silent" and capture["cursor"]["value"] is True
            and capture["frame_counts"]["lost"] == 0, "unverified_operation")
    members = {k: meta["files"][k]["sha256"] for k in paths}
    # Regenerate the exact redacted proof without writing to the saved run.
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder).resolve() / "export"
        args = SimpleNamespace(media=paths["video"], frames=paths["frames"], capture=paths["capture"], output=tmp)
        tx.export_take(state, args, capture_hashes=hashes)
        require(set(os.listdir(base / "export")) == set(PROOF.values()), "unexpected_proof")
        for role, name in PROOF.items():
            raw = tx._read(base / "export" / name, tx.MAX_SIDECAR, private=True)
            require(raw == tx._read(tmp / name, tx.MAX_SIDECAR, private=True), "different_proof")
            members[role] = _sha(raw)
    return members, meta["recorder"], _count(len(frames["rows"]))


def _reopened(doc, members, binaries, event_count, *, panel_filter=False):
    actions, arrivals = (2, 2) if panel_filter else (len(STEPS), 7)
    recorded = {item["name"]: item["sha256"] for item in binaries}
    require(len(members) == 8 and set(members) == set(PROOF) | set(operator.SUFFIXES)
            and len(binaries) == 2 and set(recorded) == {"capture-mcp", "capture-helper"}
            and all(re.fullmatch("[a-f0-9]{64}", digest) for digest in (*recorded.values(), *members.values()))
            and doc["schema"] == "demogeek.footwork-reopen/1" and doc["members"] == members
            and doc["capture_helper_sha256"] == recorded["capture-helper"]
            and doc["capture_mcp_sha256"] == recorded["capture-mcp"]
            and _count(doc["actions"]) == _count(doc["dispatched"]) == actions
            and _count(doc["events"]) == event_count and _count(doc["arrivals"]) == arrivals
            and doc["interrupted"] is False
            and sorted(doc["rejected_edits"]) == ["take", "take-binding", "take-events"], "registration_mismatch")
    return {"reopened": True, "sha256": members, "recorder_sha256": recorded, "rejected_edits": 3}


def _time_spans(ledger, gestures, *, panel_filter=False):
    """Partition the closed ledger. A gap says nothing about readiness or safe cuts."""
    require(ledger[0]["what"] == "take_start" and ledger[-1]["what"] == "take_end", "not_closed")
    start = ledger[0]["host_ns"]
    cursor = start
    require(all(type(e["host_ns"]) is int and e["host_ns"] >= start for e in ledger)
            and type(start) is int and start >= 0, "bad_clock")
    spans, gaps, holds, movement = [], [], [], []
    current, now, held_at = None, start, None
    actions = set()
    last = start
    for event in ledger[1:-1]:
        t, what = event["host_ns"], event["what"]
        require(t >= last, "reversed_time")
        last = t
        if what == "action_start":
            require(current is None and t >= cursor, "overlapping_actions")
            gaps.append(t - cursor)
            current, now, held_at = event["action_id"], t, None
            require(isinstance(current, str) and current and current not in actions, "duplicate_action")
            actions.add(current)
        else:
            require(current and event["action_id"] == current and t >= now, "orphan_event")
            if what == "held":
                stamp = event["hold_start_ns"]
                require(type(stamp) is int and now <= stamp <= t and len(holds) == len(spans), "bad_hold")
                holds.append(t - stamp)
                held_at = stamp
            elif what == "action_end":
                require(len(holds) == len(spans) + 1 and len(spans) < len(gestures), "missing_hold")
                gesture = gestures[len(spans)]
                require(gesture["action_id"] == current and t >= now + holds[-1], "bad_interval")
                samples = gesture["posted_samples"]
                if samples:
                    previous = now
                    for sample in samples:
                        a, b = sample["t_ns"], sample["post_returned_ns"]
                        require(type(a) is int and type(b) is int and previous <= a <= b <= held_at,
                                "bad_movement")
                        previous = b
                    movement.append(previous - samples[0]["t_ns"])
                spans.append(t - now)
                cursor, current = t, None
    end = ledger[-1]["host_ns"]
    require(current is None and end >= cursor and len(spans) == len(gestures) == (2 if panel_filter else len(STEPS)),
            "unclosed_action")
    require(end - start == sum(gaps) + sum(spans) + end - cursor, "accounting_error")
    return {"take_ns": end - start, "before_ns": gaps[0], "after_ns": end - cursor,
            "inside_actions_ns": sum(spans), "between_actions_ns": gaps[1:],
            "reading_holds_ns": sum(holds), "movement_posting_ns": sum(movement)}


def _actions(base, report, log, events, gestures):
    steps = report["journey_steps"]
    require(len(steps) == len(STEPS) == len(gestures) and len(log) == len(STEPS) * 2, "wrong_step_count")
    snapshots, widths, timing = set(), [], []
    for i, (name, op, label, condition) in enumerate(STEPS):
        step, gesture = steps[i], gestures[i]
        target, snapshot = _preflight(base, i + 1, op)
        require(snapshot not in snapshots, "stale_snapshot")
        snapshots.add(snapshot)
        if condition == "focused":
            key = f"{i + 1}-focus-check"
            _preflight(base, key, "type", ready=False)
            require(_object(base / f"preflight-{key}.json")["first_blocker"]["code"] == "target_unfocused"
                    and step["focus_observed"] is True, "unverified_focus")
        action, receipt = log[2 * i:2 * i + 2]
        aid = action["action_id"]
        require(action["kind"] == "do" and action["op"] == op and action["target_label"] == label
                and action["target_id"] == int(target) and not action["secret"] and not action.get("error")
                and receipt["kind"] == "receipt" and receipt["action_id"] == aid == gesture["action_id"]
                and step["stage"] == name and step["application_effect"] == receipt["effect"]
                and step["dispatched"] is action["dispatched"] is receipt["dispatched"] is True
                and receipt["effect"] in (("confirmed", "suspected_noop") if condition == "focused"
                                          else ("confirmed",)), "action_not_bound")
        rows = [e for e in events if e.get("action_id") == aid]
        expected = "gesture_unassessed" if op == "type" else "pointer_arrived"
        arrivals = [e for e in rows if e["what"] in ("pointer_arrived", "gesture_unassessed")]
        observed = [e for e in rows if e["what"] in ("observed", "appeared")]
        require(rows[0]["what"] == "action_start" and rows[-1]["what"] == "action_end"
                and rows[-1]["application_effect"] == receipt["effect"] and rows[-1]["dispatched"] is True
                and rows[-1]["status"] == "returned" and rows[-1]["exit_code"] == 0
                and gesture["kind"] == "approach" and gesture["completeness"] == "complete"
                and gesture["outcome"] == "arrived" and len(arrivals) == 1
                and arrivals[0]["what"] == step["arrival"] == expected
                and arrivals[0]["gesture_id"] == gesture["gesture_id"]
                and len(observed) == 1 and observed[0]["condition"] == condition, "unjoined_action")
        samples = gesture["posted_samples"]
        if op == "type":
            require(not samples and not gesture.get("posted") and gesture["start"] == gesture["requested_target"]
                    == gesture["final_location"] and sum(e["what"] == "typed" for e in rows) == 1,
                    "unexpected_typing_movement")
        else:
            require(samples and _count(gesture["posted"]) == len(samples), "missing_motion")
        if op == "click":
            click = _timing(rows, op)
            require(step["click_timing"] == click and click != "unmeasured", "missing_click")
            timing.append(click)
            widths.extend(e["uncertainty_ns"] for e in rows if e["what"] in ("pressed", "click_returned"))
        elif op == "scroll":
            require(sum(e["what"] == "scrolled" for e in rows) == 1, "missing_wheel")
    return {"confirmed": sum(r["effect"] == "confirmed" for r in log[1::2]),
            "focus_suspected_noop": sum(r["effect"] == "suspected_noop" for r in log[1::2]),
            "stationary_typing": 2, "browser_acks_within_2ms": timing.count("browser_ack"),
            "click_returns_only": timing.count("return_only"), "max_click_bracket_ns": max(widths),
            "timing": _time_spans(events, gestures)}


def _analysis(doc, members, proof, frames, event_count, samples):
    recorded, poster, verdict = doc["recorded_take"], doc["cinema_poster"], doc["proof_summary"]
    capture = recorded["capture"]
    require(recorded["interrupted"] is False and recorded["capture_verified"] is capture["capture_verified"] is False
            and capture["decoded_by"] == "verify-media/iclk-sprite-v1" and capture["basis"] == "decoded_cursor"
            and capture["decoded_media_sha256"] == members["video"] and capture["clock_synced"] is True
            and capture["frame_clock_joined"] is True and capture["g8_clock_synced"] is True
            and poster["basis"] == "poster_call_entry" and poster["capture_verified"] is False, "decoder_unbound")
    require(_count(recorded["actions"]) == _count(recorded["dispatched"]) == _count(poster["legs"])
            == _count(capture["legs"]) == _count(verdict["gestures_complete"]) == len(STEPS)
            and _count(recorded["events"]) == event_count and _count(poster["samples"]) == samples
            and _count(recorded["arrivals"]) == 7 and _count(recorded["unassessed"]) == 2
            and _count(recorded["aligned_arrivals"]) <= 7 and _count(verdict["gestures_incomplete"]) == 0
            and _count(recorded["confirmed"]) == _count(verdict["confirmed_receipts"]) == proof["confirmed"]
            and _count(verdict["refused_or_noop_receipts"]) == proof["focus_suspected_noop"]
            and all(_count(verdict[k]) == 0 for k in ("partial_receipts", "unverifiable_receipts",
                                                       "unknown_or_ambiguous_ops"))
            and verdict["verdict"] == "failed", "decoder_count_mismatch")
    detected = recorded["detected_shapes"]
    require(set(detected) <= {"arrow", "reference_arrow", "pointing_hand", "i_beam"}
            and sum(_count(n) for n in detected.values()) == _count(recorded["decoded_samples"]) <= frames
            and recorded["aligned_arrivals"] <= recorded["decoded_samples"], "invalid_shapes")
    gates, post = capture["gates"], poster["gates_v1"]
    require(set(gates) == {"G1", "G5", "G7", "G8", "G9"} and gates["G7"] is None
            and set(post) == {"G1", "G2", "G3", "G4", "G6"} and post["G6"] is None
            and all(v is None or type(v) is bool for v in (*gates.values(), *post.values()))
            and type(capture["g8_cadence_ok"]) is bool and type(capture["g5_poster_dwell"]) is bool,
            "invalid_gates")
    p99, lag = poster["p99_gap_ms"], capture["g8_decoded_lag_frames"]
    require(type(p99) in (int, float) and math.isfinite(p99) and 0 <= p99 <= 600_000
            and (lag is None or (type(lag) is int and abs(lag) <= frames))
            and (gates["G8"] is not True or (lag is not None and abs(lag) <= 1
                 and capture["g8_cadence_ok"] and recorded["aligned_arrivals"] == 7))
            and (gates["G5"] is not True or capture["g5_poster_dwell"]), "invalid_measurement")
    return {"frames": frames, "arrivals": 7, "aligned": recorded["aligned_arrivals"],
            "decoded_samples": recorded["decoded_samples"], "shapes": detected, "lag_frames": lag,
            "cadence_ok": capture["g8_cadence_ok"], "capture_gates": gates, "poster_gates": post,
            "proof_verdict": verdict["verdict"], "capture_verified": False,
            "poster_p99_gap_ms": p99, "poster_samples": samples}


def _stopped(base, report, log):
    reason = STOPS.get((report["stage"], report["error"]))
    require(reason is not None and not os.path.lexists(base / "export")
            and not os.path.lexists(base / "capture" / operator.MARKER), "unexpected_stop")
    dispatched = sum(row["dispatched"] is True for row in log[1::2])
    if reason == "pointer_moved_idle":
        require(len(log) == 2 and not dispatched and log[1]["effect"] == "refused"
                and log[0]["error"].startswith("pointer_moved_idle:"), "stop_reason_mismatch")
    elif reason == "pointer_changed_before_scroll":
        _preflight(base, 1, "click")
        _preflight(base, 2, "scroll", ready=False)
        require(_object(base / "preflight-2.json")["first_blocker"]["code"] == "pointer_moved_idle"
                and len(log) == 2 and dispatched == 1 and log[-1]["effect"] == "confirmed", "stop_reason_mismatch")
    elif reason == "setup_displaced":
        require(not log, "unexpected_action")
    else:
        require(len(log) == 10 and dispatched == 5 and log[-1]["effect"] == "suspected_noop",
                "unexpected_action")
    root = base / "capture"
    if not os.path.lexists(root):
        require(reason == "setup_displaced", "expected_capture")
        return {"stopped": reason, "capture_stop": "not_started"}
    tx._no_links(root)
    names = [name for name in os.listdir(root) if name.endswith(".take.json")]
    require(len(names) == 1 and operator.OPERATION.fullmatch(names[0].removesuffix(".take.json")),
            "missing_operator_journal")
    journal = tx._json(tx._read(root / names[0], tx.MAX_SIDECAR), "journal")
    require(journal["operationId"] + ".take.json" == names[0] and journal["state"] == "stopped"
            and journal["stopCause"] == "client_eof" and journal["stopOutcome"] == "confirmed",
            "unverified_abort")
    return {"stopped": reason, "capture_stop": "client_eof"}


def _attempt(base, app, index, revision):
    report = _object(base / "report.json")
    completed = report["stage"] == "complete"
    require(report["schema"] == "film-take/1" and report["app"] == app and report["scenario"] == "panel_filter"
            and report["profile"] == "natural" and report["capture_route"] == "operator"
            and report["scope"] == "engineering-only" and report["cinema"] == "unassessed"
            and report["returned"] is True and set(report["cleanup"]) == {"browser", "holder", "scratch", "reservation"}
            and all(v is True for v in report["cleanup"].values())
            and report["recording_finalized"] is report["exported"] is report["fixture_verified"] is completed
            and ("error" in report) is not completed, "invalid_envelope")
    nonce, app_result = _application(base, app, completed)
    log = [r for r in _rows(base, "session") if r["kind"] in ("do", "receipt")]
    require([r["kind"] for r in log] == ["do", "receipt"] * (len(log) // 2)
            and all(a["action_id"] == r["action_id"] and type(r["dispatched"]) is bool
                    and r["dispatched"] is a["dispatched"] and r["dispatched"] is r["action"]["dispatched"]
                    for a, r in zip(log[::2], log[1::2], strict=True)), "receipt_mismatch")
    result = {"app": app, "attempt": index, "revision": revision, **app_result,
              "dispatched": sum(row["dispatched"] for row in log[1::2]), "reopened": False}
    if not completed:
        return nonce, {**result, **_stopped(base, report, log)}
    state = SimpleNamespace(**_object(base / "session/session.json"), path=base / "session")
    require(state.secret_names == [] and state.filmed["profile"] == "natural"
            and report["form_backend_identity"] == "matched", "invalid_session")
    events, gestures = _rows(base, "events"), _rows(base, "gestures")
    actions = _actions(base, report, log, events, gestures)
    members, binaries, frames = _operation(base, state)
    registration = _reopened(_object(base / "reopen.json"), members, binaries, len(events))
    analysis = _analysis(_object(base / "assessment-unique.json"), members, actions, frames, len(events),
                         sum(len(g["posted_samples"]) for g in gestures))
    return nonce, {**result, **actions, **registration, "decoder": analysis}


def _aggregate(attempts, revision):
    require(re.fullmatch("[0-9a-f]{40}", revision) and
            [(r["app"], r["attempt"], r["revision"]) for r in attempts] == list(ATTEMPTS), "missing_attempt")
    scheduled = [r for r in attempts if r["attempt"] == 1]
    successes = [r for r in attempts if r["fixture_verified"] and r["reopened"] and r["saves"] == 1]
    require(len({r["sha256"]["video"] for r in successes}) == len(successes), "duplicate_recording")
    passed = sum(r["attempt"] == 1 for r in successes)
    return {"schema": "film-journey-summary/1", "projection_revision": revision,
            "scheduled": len(scheduled), "passed_first": passed, "qualified_first": passed == len(scheduled),
            "layouts_reopened": len({r["app"] for r in successes}), "attempts": attempts,
            "viewer_judgment": "not_measured"}


def project(root, revision):
    attempts, nonces = [], set()
    try:
        for app, index, source in ATTEMPTS:
            nonce, result = _attempt(root / f"journey-{app}-{index:02}", app, index, source)
            require(nonce not in nonces, "duplicate_fixture")
            nonces.add(nonce)
            attempts.append(result)
        return _aggregate(attempts, revision)
    except Refused:
        raise
    except Exception:  # noqa: BLE001 - suppress paths and recorder diagnostics
        raise Refused("private_input_invalid") from None


def render(summary):
    scheduled = summary["scheduled"]
    lines = [
        "# Local operator journeys on macOS", "",
        (f"The first attempts met both criteria on **{summary['passed_first']}/{scheduled} layouts**. "
        f"Across all attempts, **{summary['layouts_reopened']}/{scheduled} layouts** saved one fixture project "
        "and reopened with every original member verified. Each recovery uses a fresh browser and operation. "
        "A later success leaves the original decision unchanged."), "",
        "| Layout | Attempt | Footwork | Dispatched | Saves | Recorder and reopen |",
        "|---|---:|---|---:|---:|---|",
    ]
    for row in summary["attempts"]:
        outcome = ("Eight original members verified" if row["reopened"]
                   else f"`{row['stopped']}`, `{row['capture_stop']}`")
        lines.append(f"| {row['app'].title()} | {row['attempt']} | `{row['revision']}` | "
                     f"{row['dispatched']} | {row['saves']} | {outcome} |")
    for row in summary["attempts"]:
        if not row["reopened"]:
            continue
        d, t = row["decoder"], row["timing"]
        lag = "unassessed" if d["lag_frames"] is None else f"{d['lag_frames']} frames"
        lines.extend([
            "", f"## {row['app'].title()} attempt {row['attempt']}", "",
            (f"The fixture verified the filtered rows, both fields, one save and the reopened result. "
            f"Of {row['dispatched']} dispatches, {row['confirmed']} receipts confirmed an effect. "
            f"{row['focus_suspected_noop']} focus receipts remained suspected no-ops. "
            f"The browser returned {row['click_returns_only']} click acknowledgements outside the 2 ms bound. "
            "None of these acknowledgements measures a physical button press."), "",
            (f"DemoGeek aligned {d['aligned']}/{d['arrivals']} moving arrivals from {d['frames']} frames "
            f"with reported lag of {lag}. The two typing gestures stayed stationary and supply no moving arrival. "
            f"The poster reported a p99 gap of {d['poster_p99_gap_ms']:.2f} ms. "
            f"The session proof verdict was `{d['proof_verdict']}`. Capture verification did not pass. "
            "The summary preserves each gate and the missing Fitts assessment."), "",
            (f"The closed timeline lasted {t['take_ns']/1e9:.2f} s. It contained "
            f"{t['inside_actions_ns']/1e9:.2f} s inside actions and {sum(t['between_actions_ns'])/1e9:.2f} s "
            f"between actions. The lead and tail account for {(t['before_ns']+t['after_ns'])/1e9:.2f} s. "
            f"The action intervals include {t['reading_holds_ns']/1e9:.2f} s of explicit holds and "
            f"{t['movement_posting_ns']/1e9:.2f} s from first to last pointer post per movement."), "",
            ("In a fresh local project the verifier checked all eight stored byte strings and their digests. "
            "It rejected separate edits to the operation journal, timeline and binding, then accepted the "
            "restored originals."),
        ])
    lines.extend([
        "", "## Scope", "",
        ("Only the two local layouts, natural profile, silent Chrome window and local checks were in scope. "
        "The times between commands include observation, scene checks and preflight. Their duration alone "
        "cannot tell an editor what can be cut. No viewer preference, deployment reliability or physical "
        "press timing was measured."), "",
        ("The [registration](../../docs/experiments/film-journey-local-v1.md) specifies the primary result. "
        "The [summary](summary.json) lists the source digests and independent measurements. "
        "The private media and session contents stay outside the repository."), "",
    ])
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("private_root", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--revision", required=True)
    args = parser.parse_args(argv)
    try:
        summary = project(args.private_root, args.revision)
        encoded = json.dumps(summary, indent=2, allow_nan=False) + "\n"
        report = render(summary)
        args.output.mkdir(mode=0o700)
        for name, content in (("summary.json", encoded), ("report.md", report)):
            with (args.output / name).open("x") as stream:
                stream.write(content)
    except (Refused, OSError):
        print("summary_unavailable")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
