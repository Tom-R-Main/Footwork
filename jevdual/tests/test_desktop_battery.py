"""Independent controls for the isolated live development battery."""

import copy

import pytest

from scripts.linux.arm_vm import battery
from scripts.linux.portable_desktop import Blocked


def base():
    screen = {"active": True, "viewport": [1440, 960, 1], "visible": True}
    return {
        "before": screen,
        "after": copy.deepcopy(screen),
        "setup": {"app": "harbor", "scenario": "visible_filter"},
        "events": [],
        "page_pointer": {"samples": [], "dropped": 0},
        "attempt": "a",
        "setup_sha256": "x",
    }


@pytest.mark.parametrize("fault", ["stale", "mutated", "wrong", "invisible", "button", "scale", "dropped"])
def test_initial_state(fault):
    row = base()
    battery.check_start(row, "harbor", "visible_filter")
    if fault == "stale":
        row["after"]["changed"] = True
    if fault == "mutated":
        row["events"].append({"kind": "resize"})
    if fault == "wrong":
        row["setup"]["app"] = "folio"
    if fault == "invisible":
        row["after"]["active"] = False
    if fault == "button":
        row["page_pointer"]["samples"].append([0, "pointerdown"])
    if fault == "scale":
        row["after"]["viewport"][2] = 2
    if fault == "dropped":
        row["page_pointer"]["dropped"] = 1
    with pytest.raises(Blocked):
        battery.check_start(row, "harbor", "visible_filter")


@pytest.mark.parametrize(
    "fault", ["attempt", "setup_sha256", "events", "held", "oracle", "movement", "missing"]
)
def test_external_result(fault):
    row = base()
    row.update(checks={"ordered_once": True}, verified=True)
    row["page_pointer"]["samples"] = [[300, "pointermove", 4, 6]]
    battery.check_end(base(), row)
    if fault in ("attempt", "setup_sha256"):
        row[fault] = "different"
    if fault == "events":
        row["checks"]["ordered_once"] = False
    if fault == "held":
        row["after"]["visible"] = False
    if fault == "oracle":
        row["verified"] = False
    if fault == "movement":
        row["page_pointer"]["samples"] = []
    if fault == "missing":
        row["page_pointer"]["dropped"] = 1
    with pytest.raises(Blocked):
        battery.check_end(base(), row)


def test_unknown_mode_never_launches(monkeypatch):
    monkeypatch.setattr(battery, "owned_process", lambda *unused: pytest.fail("launched"))
    with pytest.raises(Blocked):
        battery.operate({}, "harbor", "unsupported")


def test_one_route_for_each_frozen_scenario():
    assert set(battery.ROUTES) == set(battery.SCENARIOS)
    for scenario, route in battery.ROUTES.items():
        assert route
        for step in route:
            assert step[0] in {"click", "drag", "scroll", "type"}
            assert step[1] in battery.SCENARIOS[scenario].targets or step[1] == "All orders"
    assert battery.ROUTES["multiline_document"][1][2] == "Packing list\nBlue folder"


@pytest.mark.parametrize("fault", ["overlap", "hidden", "clipped", "outside"])
def test_card_must_have_two_separate_visible_endpoints(fault):
    left = {"x": 200, "y": 240, "width": 100, "height": 80, "visible": True}
    right = dict(left, x=520)
    view = {"targets": {"Atlas": left, "Doing": right}}
    assert battery.contact(view) == [250, 280, 570, 280]
    if fault == "overlap":
        right["x"] = 200
    if fault == "hidden":
        left["visible"] = False
    if fault == "clipped":
        right["height"] = 1440
    if fault == "outside":
        left["x"] = -1
    with pytest.raises(Blocked):
        battery.contact(view)


@pytest.mark.parametrize(
    "change",
    ["complete", "stale", "changed", "order", "invisible", "timeout", "wrong_clip", "missing", "bytes"],
)
def test_playback_completion_is_read_only_and_bounded(monkeypatch, change):
    first = base()
    first["events"] = [{"kind": "finalize", "value": "take-1.webm"}]
    first["after"]["data"] = {"stage": "finalizing", "active": False, "count": 1, "played": True}
    first["checks"] = {"fresh": True, "settled": True, "ordered_once": True, "playable": False}
    first["verified"] = False
    first["after"]["visible"] = False
    first["artifacts"] = {"library": {"take-1.webm": {"size": 100, "sha256": "x"}}}
    first["events"][0]["clip_sha256"] = "x"
    reads = []
    now = [123.0]

    def read(url, *, reset):
        assert reset is False and url == "fixture"
        reads.append(len(reads))
        row = copy.deepcopy(first)
        if change == "missing" or change == "complete" and len(reads) == 3:
            row["after"]["data"]["stage"] = "saved"
            row["after"]["visible"] = change == "complete"
            row.update(verified=True, checks={k: True for k in row["checks"]})
        if change == "stale":
            row["attempt"] = "b"
        if change == "changed":
            row["setup_sha256"] = "y"
        if change == "order":
            row["checks"]["ordered_once"] = False
        if change == "invisible":
            row["after"]["active"] = False
        if change == "bytes":
            row["artifacts"]["library"]["take-1.webm"]["sha256"] = "y"
        if change == "wrong_clip":
            row["events"][-1]["value"] = "take-2.webm"
        return row

    monkeypatch.setattr(battery, "_read", read)
    monkeypatch.setattr(battery.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(battery.time, "sleep", lambda secs: now.__setitem__(0, now[0] + secs))
    if change == "complete":
        assert battery.await_playback("fixture", base(), first)["verified"] is True
        assert len(reads) == 3
    else:
        with pytest.raises(Blocked):
            battery.await_playback("fixture", base(), first)
        if change == "timeout":
            assert 138 <= now[0] < 139
        else:
            assert len(reads) == 1


@pytest.mark.parametrize("name", ["map_exploration", "multiline_document"])
@pytest.mark.parametrize(
    "fault", ["none", "changed", "duplicate", "loss", "other", "wrong", "missing", "refusal", "partial"]
)
def test_silent_menu_always_needs_independent_app_proof(name, fault):
    first = base()
    first["setup"]["scenario"] = name
    end = copy.deepcopy(first)
    if name == "map_exploration":
        first["after"]["data"] = {"center": [0, 0], "level": 1, "selected": ""}
        end["after"]["data"] = {"center": [210, 0], "level": 1, "selected": ""}
        end["events"] = [{"kind": "pan", "value": [210, 0]}]
        step = ("click", "Pan east")
    else:
        value = "Packing list\nBlue folder"
        first["after"]["data"] = {"text": value, "recent": []}
        end["after"]["data"] = {"text": value, "recent": [value]}
        end["artifacts"] = {"records": [{"kind": "save-note", "text": value}]}
        end["verified"] = True
        end["events"] = [{"kind": "save-note", "value": value}]
        step = ("click", "Save")
    if fault == "none":
        assert battery.step_proof(first, end, step, "suspected_noop") in ("app_pan", "app_note")
        return
    if fault == "changed":
        end["attempt"] = "changed"
    if fault == "duplicate":
        end["events"] *= 2
    if fault == "loss":
        end["after"]["data"] = first["after"]["data"]
    if fault == "other":
        step = ("click", "Other")
    if fault == "wrong":
        end["events"][0]["value"] = "other"
    if fault == "missing":
        end["events"] = []
    with pytest.raises(Blocked):
        battery.step_proof(first, end, step, fault if fault in ("partial", "refusal") else "suspected_noop")
