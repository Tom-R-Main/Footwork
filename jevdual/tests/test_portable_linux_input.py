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
