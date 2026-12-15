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
