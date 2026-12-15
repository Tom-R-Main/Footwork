"""Offline, fixed-inventory projection of the pre-registered local filter takes.

Never discover additional attempts or follow a pathname supplied by an artifact.
Only the named export, metadata and application records are read. Video is hashed only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import stat
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace

from jevdual import take_export as tx

from evals.film_battery.oracle import check_effect
from evals.film_battery.server import setup_bytes

from . import Refused, require

# A closed list also fixes the denominator when an expected member is missing.
LEGACY = "harbor_visible_legacy"
HARBOR = "harbor_visible_natural"
FOLIO = "folio_visible_natural"
H_PANEL = "harbor_panel_natural"
F_PANEL = "folio_panel_natural"
SCHEDULE = (LEGACY, HARBOR, FOLIO, H_PANEL, F_PANEL)
ATTEMPTS = (
    (LEGACY, "harbor-legacy-01"),
    (LEGACY, "harbor-legacy-02"),
    (LEGACY, "harbor-legacy-03"),
    (HARBOR, "natural-01/harbor-visible"),
    (HARBOR, "natural-02/harbor-visible"),
    (FOLIO, "natural-02/folio-visible"),
    (H_PANEL, "natural-02/harbor-panel"),
    (F_PANEL, "natural-02/folio-panel"),
    (F_PANEL, "folio-panel-03"),
)
PROBES = ("geometry-01", "geometry-02")
STOPS = {
    ("starting_mark", "starting_mark_refused"): "starting_mark_refused",
    ("record", "helper_exit_failed"): "recorder_stopped",
    ("preflight", "preflight_refused"): "preflight_refused",
    ("click", "do_refused"): "click_refused_after_scroll",
}
MEMBERS = {
    "media": "capture/take.mp4", "capture": "capture/take.capture.json", "frames": "capture/take.frames.json",
    "session": "export/session.jsonl", "gestures": "export/pointer-gestures.jsonl", "events": "export/take-events.jsonl",
}


def _count(value, upper=100_000):
    require(type(value) is int and 0 <= value <= upper, "invalid_count")
    return value


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _object(path):
    return tx._json(tx._read(path, tx.MAX_SIDECAR, private=True), "record")


def _rows(directory, key):
    path = directory / "session" / Path(MEMBERS[key]).name
    return tx._jsonl(tx._read(path, tx.MAX_SIDECAR, private=True), key)


def _media(path):
    fd = os.open(tx._no_links(path), os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as stream:
        s = os.fstat(fd)
        require(stat.S_ISREG(s.st_mode) and s.st_uid == os.getuid() and s.st_nlink == 1
                and 0 < s.st_size <= tx.MAX_MEDIA, "media_unavailable")
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
        after = os.fstat(fd)
        require((s.st_size, s.st_mtime_ns, s.st_ctime_ns) ==
                (after.st_size, after.st_mtime_ns, after.st_ctime_ns), "media_changed")
        return digest


def _join(base, binding):
    # The capture names and export names come from this module, never the binding.
    data = {key: tx._read(base / filename, tx.MAX_SIDECAR, private=True)
            for key, filename in MEMBERS.items() if key != "media"}
    sums = {key: _sha(raw) for key, raw in data.items()}
    sums["media"] = _media(base / MEMBERS["media"])
    require(all(binding[key + "_sha256"] == value for key, value in sums.items()), "source_digest_mismatch")
    return data, sums


def _series(root):
    completed = {}
    for name in ("natural-01", "natural-02"):
        summary = _object(root / name / "series.json")
        planned = [key.split("/")[1] for _, key in ATTEMPTS if key.startswith(name + "/")]
        require(summary["schema"] == "film-series/1" and summary["attempted"] == planned
                and summary["completed"] == planned[:-1] and summary.get("error") == "case_unverified"
                and summary["returned"] is True, "series_incomplete")
        completed.update({name + "/" + key: key in summary["completed"] for key in planned})
    return completed


def _envelope(report, case, joint, *, probe=False):
    app, shot, profile = case.split("_")
    cleanup = report["cleanup"]
    require(report["schema"] == "film-take/1" and report["app"] == app and report["scenario"] == shot + "_filter"
            and report["profile"] == profile and set(cleanup) == {"browser", "holder", "reservation", "scratch"}
            and all(v is True for v in cleanup.values()), "identity_or_release")
    # A series child does not present the notice. Its enclosing process must have returned it.
    require(report["returned"] is (joint is None) and report.get("notice") == (
        "series" if joint is not None else None), "notice_unverified")
    stage = report["stage"]
    complete = stage == "complete"
    require((joint is None or joint is complete) and all(report[k] is complete for k in (
        "exported", "fixture_verified", "recording_finalized")), "report_inconsistent")
    if complete or stage == "checked":
        require("error" not in report and complete is not probe
                and report.get("preflight_only", False) is probe, "unexpected_result")
        return "complete" if complete else "preflight_only"
    stop = STOPS.get((stage, report.get("error")))
    require(stop is not None and (not probe or stage == "preflight"), "unexpected_stop")
    return stop


def _application(base, case, outcome):
    app, shot, _ = case.split("_")
    setup = tx._read(base / "setup.json", tx.MAX_SIDECAR, private=True)
    initial = _object(base / "before.json")
    digest = _sha(setup)
    descriptor = initial["setup"]
    require(setup_bytes(descriptor) == setup and descriptor["schema"] == "film-battery/1"
            and descriptor["scenario"] == shot + "_filter" and descriptor["app"] == app
            and descriptor["journey"] is False and descriptor["before"] == initial["before"]
            and re.fullmatch("[0-9a-f]{64}", initial["attempt"]) and initial["after"] == initial["before"]
            and initial["verified"] is False and not initial["events"], "setup_invalid")

    def sample(row):
        require(row["attempt"] == initial["attempt"] and row["setup"] == descriptor and row["setup_sha256"] == digest
                and row["before"] == initial["before"] and row["after"]["app"] == app
                and all(row["checks"][k] is True for k in ("fresh", "settled", "valid_stream", "viewport_requested")),
                "sample_changed")

    sample(initial)
    if outcome == "preflight_only":
        return digest, initial["attempt"], 0
    complete = outcome == "complete"
    final = _object(base / ("after.json" if complete else "failure.json"))
    sample(final)
    panel_events = []
    if shot == "panel":
        panel = _object(base / "panel.json")
        sample(panel)
        panel_events = panel["events"]
        screen = panel["after"]
        require(panel_events and all(e["kind"] == "panel" for e in panel_events)
                and panel_events[-1]["value"] == screen["data"]["panel"] == 400
                and screen["data"]["selection"] is None and screen["targets"]["Closed"]["visible"] is True
                and initial["last_received_ns"] < panel["last_received_ns"], "panel_not_revealed")
    events = final["events"]
    require(events[:len(panel_events)] == panel_events and len(events) == len(panel_events) + int(complete)
            and final["verified"] is complete, "unexpected_mutation")
    if complete:
        checks = check_effect(scenario=descriptor["scenario"], journey=False, app=app, before=initial["before"],
                              after=final["after"], events=events, artifacts=final["artifacts"])
        require(checks.get("ordered_once") is True and all(value is True and final["checks"].get(key) is True
                                                          for key, value in checks.items())
                and all(v is True for v in final["checks"].values()) and events[-1]["kind"] == "filter"
                and final["last_received_ns"] > events[-1]["received_ns"] > initial["last_received_ns"],
                "independent_effect_missing")
    return digest, initial["attempt"], len(panel_events)


def _preflight(base, index, op, ready=True):
    report = _object(base / f"preflight-{index}.json")
    require(report["schema"] == "shot_preflight/1" and report["ready"] is ready
            and report["authorized"] is False and report["dispatched"] is False, "preflight_invalid")
    if not ready:
        return None
    shot = _object(base / f"shot-{index}.json")
    row, = report["steps"]
    step, = shot["steps"]
    require(report["first_blocker"] is None and report["route"] == "owned-browser" and report["recheck_at_dispatch"]
            and row["action"] == op == step["op"] and row["level"] == "filmable" and shot["film"] is True
            and row["permission"] == "exclusive_desktop" and shot["snapshot_id"]
            and all(row[k] == "available" for k in ("observe", "interact", "verify", "film"))
            and (op != "scroll" or step["direction"] == "down"), "preflight_unverified")
    return step["target"], shot["snapshot_id"]


def _actions(base, state, report, records, panel_events, complete):
    take = state["take"]
    events, actions = tx._ledger(_rows(base, "events"), take)
    seen = set()
    gestures = [tx._gesture(g, take, actions, seen) for g in _rows(base, "gestures")]
    expected = ["scroll", "click"] if panel_events else ["click"]
    sent = [r for r in records if r["kind"] == "do"]
    receipts = [r for r in records if r["kind"] == "receipt"]
    waits = [r for r in records if r["kind"] == "result_wait"]
    ends = [r for r in events if r["what"] == "action_end"]
    require(events[0]["profile"] == report["profile"] == state["filmed"]["profile"]
            and events[-1]["interrupted"] is False and events[-1]["pending"] is False
            and [r["op"] for r in sent] == expected and len(ends) == len(gestures) == len(actions) == len(receipts)
            == len(expected) and len(waits) == len(expected) - int(not complete)
            and report["starting_mark_pt"] == gestures[0]["start"], "operation_count_mismatch")
    snapshots = set()
    timeline = ["take_start"]
    for i, (op, action_id) in enumerate(zip(expected, actions, strict=True)):
        action, receipt, end, gesture = sent[i], receipts[i], ends[i], gestures[i]
        target, snapshot = _preflight(base, i + 1, op)
        delivered = complete or op == "scroll"
        effect = "confirmed" if delivered else "refused"
        require(snapshot not in snapshots and target == action["target_id"] and action["mode"] == "browser"
                and action["secret"] is False and bool(action["error"]) is not delivered
                and all(row["action_id"] == action_id for row in (action, receipt, end, gesture))
                and action["dispatched"] is receipt["dispatched"] is end["dispatched"] is delivered
                and receipt["effect"] == end["application_effect"] == effect and end["gesture_count"] == 1
                and end["status"] == "returned" and end["exit_code"] == (0 if delivered else 4)
                and gesture["kind"] == "approach" and gesture["outcome"] == "arrived"
                and gesture["completeness"] == "complete" and gesture["geometry_complete"] is True
                and _count(gesture["posted"]) == len(gesture["posted_samples"]) > 0, "delivery_mismatch")
        snapshots.add(snapshot)
        timeline.extend(("action_start", "pointer_arrived"))
        if delivered:
            condition = "visible" if op == "scroll" else "result"
            wait = waits[i]
            require(wait["action_id"] == action_id and wait["satisfied"] is True and wait["matches"] == 1
                    and wait["condition"] == condition, "wait_unverified")
            timeline.extend(("scrolling", "scrolled", "observed") if op == "scroll" else ("click_returned", "appeared"))
            if report["profile"] == "natural":
                timeline.append("held")
        timeline.append("action_end")
    require([r["what"] for r in events] == [*timeline, "take_end"], "unexpected_timeline")
    if panel_events:
        require(events[3]["outcome"] == "complete" and events[3]["wheel_events"] == panel_events
                and events[4]["moved_px"] == 400, "wheel_unverified")
    return {"session": tx._session(records, take, actions), "gestures": gestures, "events": events}


def _assess(doc, media_sha, actions, events, frames, samples):
    rec, proof = doc["recorded_take"], doc["proof_summary"]
    capture, poster = rec["capture"], doc["cinema_poster"]
    require(rec["capture_verified"] is capture["capture_verified"] is True and rec["interrupted"] is False
            and capture["decoded_by"] == "verify-media/iclk-sprite-v1" and capture["decoded_media_sha256"] == media_sha
            and all(capture[k] is True for k in ("clock_synced", "frame_clock_joined", "g5_poster_dwell",
                                                "g8_cadence_ok", "g8_clock_synced"))
            and capture["gates"]["G7"] is None and capture["unassessed"] == ["G7: fitts_unregistered"]
            and all(capture["gates"][k] is True for k in ("G1", "G5", "G8", "G9")), "decoder_incomplete")
    require(all(_count(rec[k]) == actions for k in ("actions", "dispatched", "confirmed", "arrivals",
                                                    "aligned_arrivals"))
            and _count(rec["unassessed"]) == 0 and _count(rec["events"]) == events
            and _count(capture["legs"]) == _count(poster["legs"]) == actions
            and _count(poster["samples"]) == samples and _count(capture["g8_decoded_lag_frames"]) == 0,
            "decoder_count_mismatch")
    detected = rec["detected_shapes"]
    require(set(detected) <= {"arrow", "pointing_hand"} <= set(rec["calibrated_shapes"])
            and 0 < _count(rec["decoded_samples"], frames) == sum(_count(v, frames) for v in detected.values()),
            "invalid_samples")
    require(proof["verdict"] == "unverifiable" and _count(proof["confirmed_receipts"]) ==
            _count(proof["gestures_complete"]) == actions
            and all(_count(proof[k]) == 0 for k in ("gestures_incomplete", "partial_receipts",
                    "refused_or_noop_receipts", "unverifiable_receipts", "unknown_or_ambiguous_ops",
                    "elements_incomplete_observations")), "proof_inconsistent")
    gap = poster["p99_gap_ms"]
    require(type(gap) in (float, int) and math.isfinite(gap) and 0 <= gap <= 1000
            and type(poster["gates_v1"]["G2"]) is bool, "invalid_timing")
    return {"arrivals": actions, "aligned": actions, "decoded_samples": rec["decoded_samples"],
            "decoded_lag_frames": 0, "frames": frames, "poster_p99_gap_ms": round(gap, 2),
            "poster_g2": poster["gates_v1"]["G2"], "capture_verified": True, "g7": "unassessed",
            "proof_verdict": "unverifiable", "physical_press_timestamp": False}


def _export(base, state, recovered, assessment):
    take = state["take"]
    binding = _object(base / "export/take-binding.json")
    data, sums = _join(base, binding)
    require(binding["schema"] == tx.SCHEMA and binding["take"] == take["id"] and binding["clock"] == take["clock"]
            and binding["window_id"] == state["window_id"] and binding["window"] == state["filmed"]["window"]
            and binding["content"] == state["filmed"]["content"], "binding_mismatch")
    # The exported JSONL files are redacted projections. Reconstruct them independently
    # from the private streams as well as checking their exact original export bytes.
    for key, rows in recovered.items():
        require(tx._jsonl(data[key], key) == rows, "export_source_mismatch")
    capture, frames = (tx._json(data[k], k) for k in ("capture", "frames"))
    target = tx._capture(capture, SimpleNamespace(window_id=state["window_id"]), base / MEMBERS["media"])
    tx._frames(frames, take, capture["capture_stop_host_ticks"])
    written = _count(capture["frame_counts"]["written"])
    require(target["bundle_id"] == "com.google.Chrome" and capture["audio_source"]["value"] == "silent"
            and capture["canvas"]["value"] == {"width": 1920, "height": 1080} and capture["cursor"]["value"] is True
            and capture["fps"]["value"] == {"num": 30, "den": 1} and _count(capture["frame_counts"]["lost"]) == 0
            and written == len(frames["rows"]), "capture_mismatch")
    checked = _assess(_object(base / assessment), sums["media"], len(recovered["gestures"]),
                      len(recovered["events"]), written, sum(g["posted"] for g in recovered["gestures"]))
    return {**checked, "sha256": sums, "decoder": "verify-media/iclk-sprite-v1",
            "later_decoder": assessment == "assessment-18.json"}


def _attempt(root, case, key, series, *, probe=False):
    base = root / key
    report = _object(base / "report.json")
    outcome = _envelope(report, case, series.get(key), probe=probe)
    setup, identity, panel_events = _application(base, case, outcome)
    records = _rows(base, "session")
    state = _object(base / "session/session.json")
    require(state["mode"] == "browser" and not state["secret_names"] and not state["pending"],
            "unexpected_session")
    complete = outcome == "complete"
    result = {"outcome": outcome, "setup_sha256": setup, "released": True,
              "notice": "series" if key in series else "individual", "independent_app_effect": complete,
              "wheel_operations": int(bool(panel_events)), "selection_dispatches": int(complete)}
    if complete or outcome == "click_refused_after_scroll":
        projection = _actions(base, state, report, records, panel_events, complete)
        if panel_events:
            result.update(panel_css_px=400, wheel_events=panel_events)
        if complete:
            require(state["status"] == "done" and records[-1]["kind"] == "done"
                    and records[-1]["judge_skipped"] is True and records[-1]["effect_verification"] == "not_asserted",
                    "unexpected_judgment")
            assessment = "assessment-18.json" if key == "harbor-legacy-03" else "assessment.json"
            result["decoder_check"] = _export(base, state, projection, assessment)
    else:
        require(not panel_events and [r["kind"] for r in records] ==
                (["start", "done"] if outcome == "preflight_only" else ["start"]), "unexpected_input")
        if outcome != "starting_mark_refused":
            _preflight(base, 1, "click", ready=outcome != "preflight_refused")
    return result, identity, report.get("starting_mark_pt")


def _aggregate(groups, probes, source):
    require(re.fullmatch("[a-f0-9]{40}", source) and set(groups) == set(SCHEDULE)
            and [len(groups[k]) for k in SCHEDULE] == [3, 2, 1, 1, 2] and len(probes) == 2, "inventory_incomplete")
    complete = []
    first = 0
    for case in SCHEDULE:
        rows = groups[case]
        successes = [row for row in rows if row["outcome"] == "complete"]
        require(len(successes) <= 1 and all(r["released"] is True for r in rows), "attempt_out_of_scope")
        if successes:
            winner, = successes
            require(winner is rows[-1] and winner["independent_app_effect"] is True
                    and winner["decoder_check"]["capture_verified"] is True, "incomplete_success")
            complete.append(winner["decoder_check"])
            first += int(rows[0] is winner)
    require(len({x["sha256"]["media"] for x in complete}) == len(complete), "reused_capture")
    return {"schema": "film-filter-summary/1", "projection_revision": source, "scheduled": len(SCHEDULE),
            "attempts": sum(map(len, groups.values())), "first_pass": first, "eventual": len(complete),
            "qualified": first == len(SCHEDULE), "matched_visible_harbor_setup": True,
            "arrivals": sum(x["arrivals"] for x in complete), "aligned": sum(x["aligned"] for x in complete),
            "recording": {"width": 1920, "height": 1080, "fps": 30, "audio": "silent"},
            "proof_verdict": "unverifiable", "physical_press_timestamp": False,
            "viewer_study": False, "cases": dict(groups), "setup_probes": probes}


def project(root, source):
    """All private records stay in this process. Fail closed before emitting either report."""
    try:
        series, groups, seen, pair, probes = _series(root), defaultdict(list), set(), [], []
        for case, key in (*ATTEMPTS, *((HARBOR, name) for name in PROBES)):
            probe = key in PROBES
            row, identity, mark = _attempt(root, case, key, series, probe=probe)
            require(identity not in seen, "reused_fixture")
            seen.add(identity)
            (probes if probe else groups[case]).append(row)
            if case in (LEGACY, HARBOR) and row["outcome"] == "complete":
                pair.append((row["setup_sha256"], mark))
        require(len(pair) == 2 and pair[0] == pair[1], "unmatched_harbor_pair")
        return _aggregate(groups, probes, source)
    except Refused:
        raise
    except Exception:  # noqa: BLE001 - private paths, UI values and decoder messages never cross this boundary
        raise Refused("missing_or_invalid_evidence") from None


def render(summary):
    verdict = "qualified" if summary["qualified"] else "did not qualify"
    lines = [
        "# Isolated Mac filter recordings",
        "",
        (f"**The battery {verdict}.** {summary['first_pass']} of {summary['scheduled']} scheduled cases met "
        f"every requirement on the first attempt. {summary['eventual']} eventually completed across "
        f"{summary['attempts']} attempts. The decision required all five on their first attempt."),
        "",
        "The [bounded projection](summary.json) keeps failed predecessors. Setup probes are separate.",
        "",
        "| Layout and motion | Attempts in order | Frames | Aligned arrivals | Poster p99 gap, ms | Poster G2 |",
        "|---|---|---:|---:|---:|---|",
    ]
    for case, rows in summary["cases"].items():
        outcomes = " → ".join(row["outcome"].replace("_", " ") for row in rows)
        result = rows[-1].get("decoder_check")
        entries = (f"{result['frames']} | {result['aligned']}/{result['arrivals']} | "
                   f"{result['poster_p99_gap_ms']:.2f} | {'pass' if result['poster_g2'] else 'fail'}"
                   if result else "— | — | — | —")
        lines.append(f"| {case.replace('_', ' ').capitalize()} | {outcomes} | {entries} |")
    lines.extend([
        "",
        ("The first Folio panel attempt moved the panel by 400 CSS pixels. Its selection was refused before "
        "dispatch. The retry used a fresh fixture. Both successful panel cases required a fresh target after "
        "the scroll. The two setup probes recorded no selection or film. The first stopped at preflight and "
        "the second passed that check."),
        "",
        (f"The pinned decoder aligned {summary['aligned']} of {summary['arrivals']} eventual arrivals at zero "
        "reported frames of lag. The legacy export uses its later decoder assessment. The earlier assessment "
        "could not establish alignment. These are existing decoder results. This projection hashes the original "
        "media, checks the six source digests and compares exported records with independent reconstructions "
        "from each session. No media is decoded or copied by this projection."),
        "",
        ("The successful visible Harbor pair matched exact setup bytes and starting mark. Poster timing describes "
        "the submission of pointer samples. It cannot time a physical press. The decoder left G7 unassessed. "
        "The proof verdict remained unverifiable even where the application and capture checks passed."),
        "",
        "No viewer study was conducted. These observations support neither a preference claim nor a default change.",
        "",
    ])
    if summary.get("operator_spot_check"):
        lines.extend([
            "### Operator observation",
            "",
            ("At six frames after final pointer arrival, the operator saw the hand obscure the target label "
             "in the completed legacy clip and leave it clear in the four completed natural clips. "
             "This single-frame check was supplied separately. It contributes nothing to the qualification "
             "count or decoder verdict."),
            "",
        ])
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("private_root", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--operator-reviewed-frame-6", action="store_true",
                        help="include the registered operator's separately supplied descriptive observation")
    args = parser.parse_args(argv)
    try:
        summary = project(args.private_root, args.revision)
        if args.operator_reviewed_frame_6:
            require(summary["eventual"] == 5, "operator_set_incomplete")
            summary["operator_spot_check"] = {
                "basis": "operator_supplied", "frames_after_final_arrival": 6, "legacy_obscured": 1,
                "natural_clear": 4, "included_in_decision": False,
            }
        report = render(summary)
        args.output.mkdir(mode=0o700)
        with (args.output / "summary.json").open("x") as stream:
            json.dump(summary, stream, indent=2, allow_nan=False)
            stream.write("\n")
        with (args.output / "report.md").open("x") as stream:
            stream.write(report)
    except Refused as exc:
        print(str(exc))
        return 1
    except OSError:
        print("output_unavailable")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
