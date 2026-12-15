"""Offline negative controls for the two-step panel film, independent of the nine-step journey."""

import contextlib
from copy import deepcopy
from types import SimpleNamespace

import pytest

from evals.film_recorder import RecordingRefused
from evals.film_take import Refused
from scripts.linux import portable_capture as capture
from scripts.linux import portable_proof as proof
from scripts.linux.portable_supervisor import DWELL_MODES, FILTER_MODES, WARM_MODES
from tests.test_portable_linux_proof import arm, verdict


def panel():
    report = arm()
    report.update(record_mode="capture_filter_harbor", scenario="panel_filter")
    for old in ("warm_commands", "worker_exit", "command_stamps", "journey"):
        del report["checks"][old]
    report["checks"]["filter"] = True
    ledger = {
        "take_start": 1,
        "take_end": 1,
        "action_start": 2,
        "action_end": 2,
        "pointer_arrived": 2,
        "typing": 0,
        "typed": 0,
        "gesture_unassessed": 0,
        "scrolling": 1,
        "scrolled": 1,
    }
    report["evidence"] = {
        "denied_before": 0,
        "denied_after": 0,
        "verified": True,
        "final_page_unchanged": True,
        "ledger": ledger,
        "motion": [{"status": "arrived"}, {"status": "arrived"}],
        "approaches": 2,
        "all_approaches_complete": True,
        "final_events": 3,
        "filter": {
            "profile": "efficient",
            "selection_count": 1,
            "displacement_px": 400,
            "post_capture_readback": True,
            "panel_events": 2,
        },
    }
    return report


@pytest.mark.parametrize("mode", FILTER_MODES)
def test_distinct_cold_filter_modes(tmp_path, monkeypatch, mode):
    report = panel() | {"record_mode": mode}
    assert mode not in WARM_MODES
    if mode in DWELL_MODES:
        with pytest.raises(Refused, match="bad_capture_rate"):
            proof._guest(report)
        report["evidence"]["filter"]["capture_fps"] = 30
        assert proof._guest(report)["capture_fps"] == 30
    else:
        assert "capture_fps" not in proof._guest(report)
        report["evidence"]["filter"]["capture_fps"] = 30
        with pytest.raises(Refused, match="bad_capture_rate"):
            proof._guest(report)
        del report["evidence"]["filter"]["capture_fps"]
    assert proof._guest(report)["app"] == FILTER_MODES[mode]
    capture.verify_filter_ledger(report["evidence"])
    browser = capture._Browser({"take": {}}, report)
    assert browser.profile == "efficient"
    monkeypatch.setattr(capture, "isolated", lambda: None)
    monkeypatch.setattr(capture, "destination", lambda result: tmp_path / "take")
    with pytest.raises(RecordingRefused, match="layout_mismatch"):
        capture.rehearse(
            report, {"take": {}}, None, next(v for v in FILTER_MODES.values() if v != FILTER_MODES[mode])
        )
    with pytest.raises(RecordingRefused, match="filter_scope"):
        capture.rehearse(report, {"take": {}, "filmed": {"profile": "natural"}}, None, FILTER_MODES[mode])
    with pytest.raises(RecordingRefused, match="warm_mode_mismatch"):
        capture.rehearse(report, {"take": {}}, None, FILTER_MODES[mode], warm=object())


@pytest.mark.parametrize(
    "change",
    [
        lambda r: r.update(scenario="journey_harbor"),
        lambda r: r["checks"].update(journey=True),
        lambda r: r["checks"].update(filter=False),
        lambda r: r["evidence"].update(warm_commands={}),
        lambda r: r["evidence"].update(final_page_unchanged=False),
        lambda r: r["evidence"]["filter"].update(selection_count=2),
        lambda r: r["evidence"]["filter"].update(displacement_px=399),
        lambda r: r["evidence"]["filter"].update(post_capture_readback=False),
        lambda r: r["evidence"]["filter"].update(profile="natural"),
        lambda r: r["evidence"]["motion"][1].update(status="post_bracket"),
    ],
)
def test_filters_never_claim_a_form_or_a_partial_success(change):
    report = panel()
    change(report)
    with pytest.raises(Refused):
        proof._guest(report)


@pytest.mark.parametrize("fault", ["lost_marker", "late_change", "twice", "wide_post", None])
def test_filter_must_survive_close_and_late_readback(monkeypatch, tmp_path, fault):
    report = panel()
    report["checks"].clear()
    report["evidence"].pop("filter")
    order = []
    browser = SimpleNamespace(result=report, check=lambda: None, ledger=contextlib.nullcontext,
                              check_recorder=lambda: browser.recorder.check())
    held = {
        "after": {"data": {"panel": 400, "filter": "Closed"}},
        "events": [{"kind": "panel"}, {"kind": "panel"}, {"kind": "filter"}],
        "last_received_ns": 22,
        "checks": {"filtered_rows": True},
        "verified": True,
    }

    @contextlib.contextmanager
    def recording(**kwargs):
        order.append("opening")
        yield SimpleNamespace(check=lambda: None, seal=None if fault == "lost_marker" else object(),
                              observer_health=lambda: {"completed": 3, "elapsed_ns": 6, "max_gap_ns": 3})
        order.append("closed")

    def settled(stage, **kwargs):
        order.append(stage)
        if stage == "after":
            assert kwargs == {"since": 12, "newer_than": 22}
            observed = deepcopy(held)
            if fault == "late_change":
                observed["after"]["data"]["filter"] = "All"
            return observed

    def perform(browser, observer, current, check, first):
        check()
        assert first == "prepared"
        order.append("performed")
        if fault == "twice":
            held["events"].append({"kind": "filter"})
        return 12, held

    monkeypatch.setattr(capture.operator, "_record_guarded", recording)
    monkeypatch.setattr(capture.workflow, "filter_actions", perform)

    def record():
        capture._record(browser, SimpleNamespace(settled=settled), "prepared", {}, object(), tmp_path, False)
        if fault == "wide_post":
            report["evidence"]["ledger"].update(pointer_arrived=1, gesture_unassessed=1)
        capture.verify_filter_ledger(report["evidence"])

    if fault is None:
        record()
        assert report["checks"] == {"filter": True, "result": True}
        assert order == ["opening", "before", "performed", "closed", "after"]
        assert report["evidence"]["filter"]["selection_count"] == 1
    else:
        with pytest.raises(RecordingRefused):
            record()
        assert order.count("performed") == 1


def measured():
    doc = verdict()
    doc["proof_summary"].update(
        confirmed_receipts=2,
        refused_or_noop_receipts=0,
        gestures_complete=2,
        verdict="unverifiable",
        reasons=["session.jsonl records a done line banded not_judged"],
    )
    doc["cinema_poster"].update(legs=2, seam_crossed=False)
    doc["cinema_poster"]["gates_v1"].update(G2=True, G3=True)
    recording = doc["recorded_take"]
    recording.update(
        actions=2,
        dispatched=2,
        events=15,
        arrivals=2,
        unassessed=0,
        confirmed=2,
        aligned_arrivals=2,
        calibrated_shapes=["default", "pointer", "text"],
        decoded_samples=7,
        detected_shapes={"default": 5, "pointer": 2},
        capture_verified=True,
    )
    recording["capture"].update(
        legs=2,
        capture_verified=True,
        decoded_by="verify-media/iclk-sprite-v1",
        g8_decoded_lag_frames=0,
        g8_cadence_ok=True,
        g5_poster_dwell=True,
        basis="decoded_cursor",
        decoded_media_sha256="a" * 64,
    )
    recording["capture"]["gates"].update(G5=True, G7=True, G8=True)
    return doc


def analyze(doc):
    return proof._analysis(doc, {"take-binding": "c" * 64, "video": "a" * 64}, 15, 99, panel=True)


@pytest.mark.parametrize(
    "change",
    [
        lambda d: d["proof_summary"].update(verdict="verified"),
        lambda d: d["recorded_take"].update(aligned_arrivals=1),
        lambda d: d["recorded_take"]["capture"].update(g8_decoded_lag_frames=2),
        lambda d: d["recorded_take"]["capture"].update(decoded_media_sha256="0" * 64),
        lambda d: d["recorded_take"]["capture"]["gates"].update(G5=False),
        lambda d: d["recorded_take"]["capture"].update(capture_verified=False),
    ],
)
def test_assessed_clip_still_needs_honest_judgement_and_frame_evidence(change):
    doc = measured()
    confirmed = analyze(doc)
    assert confirmed["all_required_gates"] and confirmed["proof_verdict"] == "unverifiable"
    change(doc)
    with pytest.raises(Refused):
        analyze(doc)


@pytest.mark.parametrize("gate", ["G5", "G7", "G9"])
def test_missing_measurement_fails_the_registered_decision_even_if_capture_says_yes(gate):
    doc = measured()
    doc["recorded_take"]["capture"]["gates"][gate] = None
    assert analyze(doc)["all_required_gates"] is False


@pytest.mark.parametrize(
    "fault",
    [
        None,
        "missing",
        "wrong_action",
        "no_op",
        "ack",
        "late",
        "offset",
        "stale_target",
        "profile",
        "timing",
        "dwell",
        "width",
        "hold",
        "claimed_judged",
    ],
)
def test_every_filter_action_joins_its_movement_receipt_and_hold(fault):
    pin = {"clock": "CLOCK_MONOTONIC", "take": "one"}
    events = [pin | {"what": "take_start", "host_ns": 0}]
    session, gestures = [], []
    for i in (1, 2):
        action = pin | {"action_id": str(i)}
        session.extend(
            [
                action | {"kind": "do", "dispatched": True},
                action | {"kind": "receipt", "dispatched": True, "effect": "confirmed"},
            ]
        )
        plan = {
            "timing": "FITTS",
            "profile": "efficient",
            "target_rect": [0, 0, 60, 40],
            "planner_target_known": True,
            "effective_width_pt": 40,
        }
        t = i * 100
        gestures.append(
            action
            | {
                "planning": plan,
                "target_rect": list(plan["target_rect"]),
                "gesture_id": str(i),
                "kind": "approach",
                "outcome": "arrived",
                "completeness": "complete",
                "posted_samples": [{"t_ns": t + 1, "post_returned_ns": t + 2}],
                "dwell": {"planned_s": 0.06},
            }
        )
        events.extend(
            [
                action | {"what": "action_start", "host_ns": t, "command": "do"},
                action
                | {
                    "what": "pointer_arrived",
                    "basis": "last_post",
                    "host_ns": t + 1,
                    "gesture_id": str(i),
                    "uncertainty_ns": 1,
                },
            ]
        )
        if i == 1:
            events.extend(
                [
                    action | {"what": "scrolling", "host_ns": t + 3, "wheel_events": 4},
                    action | {"what": "scrolled", "host_ns": t + 4, "moved_px": 400},
                ]
            )
        else:
            events.append(
                action
                | {"what": "pressed", "host_ns": t + 4, "uncertainty_ns": 1, "basis": "browser_press_ack"}
            )
        events.extend(
            [
                action
                | {
                    "what": "observed" if i == 1 else "appeared",
                    "basis": "first_matching_observation",
                    "host_ns": t + 5,
                    "condition": "visible" if i == 1 else "result",
                },
                action | {"what": "held", "basis": "reading_hold", "host_ns": t + 8, "hold_start_ns": t + 6},
                action
                | {
                    "what": "action_end",
                    "host_ns": t + 9,
                    "dispatched": True,
                    "exit_code": 0,
                    "status": "returned",
                    "application_effect": "confirmed",
                },
            ]
        )
    events.append(pin | {"what": "take_end", "host_ns": 240})
    session.append({"kind": "done", "band": "not_judged"})
    if fault is None:
        assert proof._actions(session, events, gestures, pin, 0, panel=True)["between_actions_ns"] == [91]
        with pytest.raises(Refused):
            proof._actions(session, events, gestures, pin, 0)
        return
    {
        "missing": lambda: gestures.pop(),
        "wrong_action": lambda: session[2].update(action_id="1"),
        "no_op": lambda: session[1].update(effect="suspected_noop"),
        "ack": lambda: events[10].update(basis="fake"),
        "late": lambda: events[2].update(uncertainty_ns=2_000_001),
        "offset": lambda: events[4].update(moved_px=399),
        "stale_target": lambda: gestures[1].update(target_rect=[0, 0, 2, 2]),
        "profile": lambda: plan.update(profile="natural"),
        "timing": lambda: plan.update(timing="STEADY"),
        "dwell": lambda: gestures[0]["dwell"].update(planned_s=0),
        "width": lambda: plan.update(effective_width_pt=1),
        "hold": lambda: events[6].update(hold_start_ns=115),
        "claimed_judged": lambda: session[-1].update(band="success"),
    }[fault]()
    with pytest.raises(Refused):
        proof._actions(session, events, gestures, pin, 0, panel=True)


@pytest.mark.parametrize("change", [
    {"capture_fps": None}, {"minimum_frames": 3.0}, {"minimum_frames": 2},
    {"base_dwell_s": 0.1}, {"planned_s": 0.06}, {"actual_s": 0.05}, {"actual_s": 0.12},
    {"start_ns": 5_000_001}, {"end_ns": 80_000_000}, {"actual_s": True}, {"end_ns": None},
])
def test_frame_dwell_requires_recorded_plan_and_measured_interval(change):
    dwell = {"capture_fps": 30, "minimum_frames": 3, "base_dwell_s": 0.06, "planned_s": 0.1, "actual_s": 0.101,
                 "start_ns": 1_000_000, "end_ns": 103_000_000}
    assert proof._dwell_matches(dwell, framed=True)
    assert not proof._dwell_matches(dwell | change, framed=True)
    assert not proof._dwell_matches(dwell | {"planned_s": 0.06}, framed=False)
    assert not proof._dwell_matches({"planned_s": 0.1}, framed=True)


def test_window_must_recheck_the_rate_on_each_inspection():
    recorded = {"profile": "efficient", "capture_fps": 30, "dwell_s": 0.1}
    for mode in FILTER_MODES:
        assert capture._rate_matches(recorded, mode) == (mode in DWELL_MODES)
        assert capture._rate_matches({"dwell_s": 0.06}, mode) == (mode not in DWELL_MODES)
        assert not capture._rate_matches(recorded | {"dwell_s": 0.06}, mode)
        assert not capture._rate_matches(recorded | {"capture_fps": 20}, mode)



@pytest.mark.parametrize("mode", FILTER_MODES)
def test_dwell_declaration_goes_only_to_registered_starts(monkeypatch, mode):
    from scripts.linux import portable_input

    class EndOfProbe(Exception):
        pass

    def stop(result, *words):
        assert words[0] == "start"
        assert words[words.index("--performance-profile") + 1] == "efficient"
        if mode in DWELL_MODES:
            assert words.count("--capture-fps") == 1 and words[-2:] == ("--capture-fps", "30")
        else:
            assert "--capture-fps" not in words
        raise EndOfProbe

    monkeypatch.setattr(portable_input, "cli", stop)
    with pytest.raises(EndOfProbe):
        portable_input.measure(panel() | {"record_mode": mode}, None, "http://127.0.0.1:1234/")
