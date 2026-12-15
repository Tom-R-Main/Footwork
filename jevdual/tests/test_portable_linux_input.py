"""Negative controls for the real CLI holder experiment."""

import copy

import pytest

from scripts.linux import portable_input as probe


@pytest.mark.parametrize("scenario", probe.SCENARIOS)
def test_absent_ownership_or_readback_cannot_qualify(scenario):
    entries = dict.fromkeys(probe.COMMON + probe.SPECIAL[scenario], True)
    assert probe.qualifies(scenario, entries)
    for key in entries:
        assert not probe.qualifies(scenario, entries | {key: False})
        assert not probe.qualifies(scenario, {k: v for k, v in entries.items() if k != key})


def test_measurements_require_all_deltas_and_temporal_continuity():
    timeline = {
        "schema": "footwork.wheel/1",
        "clock": "CLOCK_MONOTONIC",
        "timestamp_unit": "ns",
        "capture_verified": False,
        "profile": "precise",
        "direction": "down",
        "outcome": "complete",
        "requested_px": 400,
        "moved_px": 400,
        "viewport": False,
        "events": [
            {"before_px": 0, "after_px": 150, "delta_px": 150, "t_ns": 1, "ack_ns": 3, "measured_ns": 4},
            {"before_px": 150, "after_px": 400, "delta_px": 250, "t_ns": 5, "ack_ns": 6, "measured_ns": 7},
        ],
    }
    assert probe.wheel_evidence(timeline)["deltas_px"] == [150, 250]
    for field in ("before_px", "after_px", "delta_px", "t_ns", "ack_ns", "measured_ns"):
        changed = copy.deepcopy(timeline)
        changed["events"][-1][field] = 0
        with pytest.raises(probe.Blocked):
            probe.wheel_evidence(changed)
    for change in ({"events": []}, {"outcome": "partial"}, {"viewport": True}, {"moved_px": 399}):
        with pytest.raises(probe.Blocked):
            probe.wheel_evidence(timeline | change)


def test_text_requires_increasing_exact_prefixes_and_untouched_sibling():
    def report(*items):
        return {
            "after": {"data": {"name": probe.FIELD, "city": "", "rows": []}},
            "verified": False,
            "events": [{"kind": "input", "value": {"field": "Name", "text": s}} for s in items],
        }

    summary = probe.exact_text(report("A", "Atl", "Atla", probe.FIELD))
    assert summary["characters"] == 5 and probe.FIELD not in str(summary)
    for bad in ((), ("Atl",), ("A", "A", probe.FIELD), ("Z", probe.FIELD)):
        with pytest.raises(probe.Blocked):
            probe.exact_text(report(*bad))
    for key, value in (("name", "other"), ("city", "other"), ("rows", [{}])):
        changed = report(probe.FIELD)
        changed["after"]["data"][key] = value
        with pytest.raises(probe.Blocked):
            probe.exact_text(changed)


def test_startup_reports_geometry_only_and_never_dismisses_an_app_event():
    assert probe.startup_kinds({"events": [
        {"kind": "visibility"}, {"kind": "resize"}, {"kind": "filter"}, {"kind": "not-safe"}, {},
    ]}) == ["visibility", "resize", "other", "other", "other"]


@pytest.mark.parametrize("fault", ["state", "input", "gesture", "journal", "refused", "frozen", "clean"])
def test_read_only_caption_check_demands_an_independent_unchanged_result(tmp_path, monkeypatch, fault):
    monkeypatch.chdir(tmp_path)
    result = {"checks": {}, "calls": [], "evidence": {}, "errors": {}}
    sample = {"events": [{"kind": "resize"}], "last_received_ns": 10,
              "after": {"targets": {"Open": {"visible": True}}}}
    after = copy.deepcopy(sample)
    if fault != "frozen":
        after["last_received_ns"] += 1
    if fault == "state":
        after["events"].append({"kind": "filter"})
    points = iter([(1, 2), (1 if fault != "input" else 4, 2)])
    monkeypatch.setattr(probe, "fixture", lambda url: after)
    monkeypatch.setattr(probe, "independent_pointer", lambda: next(points))
    monkeypatch.setattr(probe, "journal", lambda name: [1] if (
        fault == "gesture" and name.startswith("pointer") or fault == "journal" and result["calls"]
    ) else [])

    def cli(log, *args):
        assert args == ("preflight", "--plan", "caption.json")
        log["calls"].append({"ready": fault != "refused"})
        return 0

    monkeypatch.setattr(probe, "cli", cli)
    if fault != "clean":
        with pytest.raises(probe.Blocked):
            probe.check_caption(result, "fixture", sample)
    else:
        probe.check_caption(result, "fixture", sample)
        assert result["checks"]["result"]
    assert len(result["calls"]) == 1


def test_guest_journey_requires_exact_steps_and_matched_form():
    from scripts.linux.portable_desktop import Blocked
    from scripts.linux.portable_journey import ORDER, complete, summarize

    steps = [{"stage": phase, "arrival": "pointer_arrived", "application_effect": "confirmed",
              "focus_observed": phase.startswith("focus_"), "raw": "do not export"}
             for phase in ORDER]
    report = {"journey_steps": steps, "form_backend_identity": "matched", "stage": "save"}
    result = summarize(report)
    assert "do not export" not in str(result)
    assert result["steps"] == 9 and result["capture"] == "unassessed"
    complete(result)
    for update in ({"steps": 8}, {"arrived": 6}, {"matched_form": False}, {"confirmed": 5}, {"focus_observed": 1}):
        with pytest.raises(Blocked, match="journey_incomplete"):
            complete(result | update)
    with pytest.raises(Blocked, match="step_order"):
        summarize(report | {"journey_steps": [*steps, steps[-1]]})
    with pytest.raises(Blocked, match="step_order"):
        summarize(report | {"journey_steps": steps[1:]})


def test_guest_stdin_navigation_keeps_the_fixture_route_private(monkeypatch):
    import json
    from types import SimpleNamespace

    commands = []

    def run(words, **kwargs):
        commands.append((words, json.loads(kwargs["input"])))
        return SimpleNamespace(returncode=0, stdout='{"exit_code":0}')

    monkeypatch.setattr(probe, "subprocess", SimpleNamespace(DEVNULL=-3, run=run))
    result = {"calls": []}
    url = "http://127.0.0.1:8833/private-setup/"
    assert probe.cli(result, "start", "task", "--url", url) == 0
    (argv, payload), = commands
    assert argv[-1] == "invoke" and url not in str(argv) and url not in str(result)
    assert payload == {"command": "start", "args": ["task", "--url", url]}


@pytest.mark.parametrize(("fault", "count", "status"), [
    ("none", 1, "acknowledged"), ("focused", 0, "already"), ("lost", 0, None),
    ("dialog", 0, None), ("denied", 1, "pending"), ("uncertain", 1, "pending"),
    ("after", 1, "acknowledged"), ("hidden", 0, None), ("not_focusable", 0, None),
])
def test_atspi_document_focus_is_single_shot_and_keeps_uncertain_state(monkeypatch, fault, count, status):
    from contextlib import nullcontext
    from types import SimpleNamespace

    from scripts.linux import portable_journey as guest
    from scripts.linux.portable_desktop import Blocked

    requests = []
    ref = (":1.10", "/document")
    state = (1 << 25) | (1 << 30)
    if fault != "not_focusable":
        state |= (1 << 11)
    if fault == "focused":
        state |= (1 << 12)
    if fault == "hidden":
        state &= ~(1 << 30)

    def call(target, iface, method):
        requests.append((target, iface, method))
        if fault == "uncertain":
            raise OSError
        return (fault != "denied",)

    def check():
        if fault == "lost" or (fault == "after" and requests):
            raise Blocked("document_changed")

    bus = SimpleNamespace(unique=lambda r: r, call=call)
    monkeypatch.setattr(guest.linux_ax, "_Bus", lambda: nullcontext(bus))
    monkeypatch.setattr(guest.linux_ax, "_role", lambda *_: "dialog" if fault == "dialog" else "document web")
    monkeypatch.setattr(guest.linux_ax, "_state", lambda *_: state)
    journal = {}
    with (nullcontext() if fault in ("none", "focused") else pytest.raises((Blocked, OSError))):
        guest._prepare_once(ref, check, journal)
    if status is not None:
        with pytest.raises(Blocked, match="document_already_checked"):
            guest._prepare_once(ref, check, journal)
    assert requests == [(ref, "org.a11y.atspi.Component", "GrabFocus")] * count
    assert journal.get("document_focus") == status


def _motion_sample(n=1):
    link = {"gesture_id": f"private-{n}", "action_id": f"private-op-{n}", "take": "private-take"}
    trace = dict(link, kind="approach", outcome="arrived", completeness="complete", geometry_complete=True,
                 clock_mapping_uncertainty_ns=1000, start=[5, 1], requested_target=[9, 1], final_location=[9, 1],
                 posted=1, posted_samples=[{"event": "move", "x": 9, "y": 1, "t_ns": 100, "post_returned_ns": 900}],
                 label="private", planned_samples=[{}])
    return trace, dict(link, what="pointer_arrived", host_ns=100, uncertainty_ns=1000)


@pytest.mark.parametrize(("edit", "reason"), [
    ({}, "arrived"), ({"post_errors": ["private"]}, "incomplete"),
    ({"geometry_complete": False}, "geometry"), ({"clock_mapping_uncertainty_ns": None}, "clock"),
    ({"clock_mapping_uncertainty_ns": 2_000_001}, "clock"),
    ({"final_location": [9, 2.51]}, "landing"), ({"posted": 0}, "last_post"),
    ({"posted_samples": []}, "missing_motion"), ({"posted_samples": [
        {"event": "move", "x": 9, "y": 1, "t_ns": 100, "post_returned_ns": 2_000_101}]}, "post_bracket"),
])
def test_guest_motion_failure_classification_withholds_content(edit, reason):
    trace, event = _motion_sample()
    result = probe.motion_evidence([trace | edit], [event])
    assert result[0]["status"] == reason
    assert "private" not in str(result)


def test_guest_motion_needs_unique_joins_and_precise_arrival_evidence():
    a, ta = _motion_sample()
    b, tb = _motion_sample(2)
    for traces, events in [
        ([a, b], [ta]), ([a, a], [ta, ta]), ([a], [tb]), ([a], [ta | {"take": "replacement"}]),
        ([a, b], [tb, ta]), ([a, b | {"action_id": a["action_id"]}], [ta, tb | {"action_id": a["action_id"]}]),
    ]:
        assert probe.motion_evidence(traces, events) == [{"status": "join"}]
    for key, value in (("host_ns", 200), ("uncertainty_ns", 1001), ("what", "gesture_unassessed")):
        assert probe.motion_evidence([a], [ta | {key: value}])[0]["status"] == "unconfirmed"
    a["posted_samples"][0]["post_returned_ns"] = 2_000_100
    assert probe.motion_evidence([a], [ta | {"uncertainty_ns": 2_000_000}])[0]["status"] == "arrived"


def test_guest_no_posts_allowed_only_for_a_still_type():
    trace, event = _motion_sample()
    trace.update(posted_samples=[], posted=0, planned_samples=[], start=[9, 1])
    event.update(what="gesture_unassessed")
    for index in range(1, 10):
        expected = "stationary" if index in (6, 8) else "missing_motion"
        assert probe._motion_check(index, trace, event)["status"] == expected
    for edit in ({"start": [8, 1]}, {"planned_samples": [{}]}, {"posted": 1}, {"final_location": [9, 1.5]}):
        assert probe._motion_check(6, trace | edit, event)["status"] != "stationary"
