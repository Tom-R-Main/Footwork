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
