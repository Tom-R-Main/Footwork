"""Qualification requires a complete move and a verifiable grant and return."""
import copy

import pytest

from scripts.linux import portable_worker as probe
from scripts.linux.portable_desktop import Blocked


def test_worker_custody_rejects_chronology_and_scope_faults():
    user = ["desktop", "app/mousepad"]
    entry = {"stage": "custody_acquired", "mono_ns": 0,
             "resources": [*user, "worker/recorder", "worker/guest/" + probe.GUEST]}
    end = {"stage": "custody_released", "mono_ns": 3}
    loan = {"stage": "custody_lent", "mono_ns": 1, "resources": user}
    back = {"stage": "custody_returned", "mono_ns": 2, "left_held": 0}
    assert len(probe.handoff([entry, end], False)) == 2
    events = [entry, loan, back, end]
    assert len(probe.handoff(events, True)) == 4
    for index, field, value in [
        (0, "resources", user), (1, "mono_ns", 3), (1, "resources", user[1:]),
        (1, "resources", entry["resources"]), (2, "left_held", 1), (3, "stage", "failed"),
    ]:
        after = copy.deepcopy(events)
        after[index][field] = value
        with pytest.raises(Blocked):
            probe.handoff(after, True)
    with pytest.raises(Blocked):
        probe.handoff(events, False)


def test_move_only_worker_requires_agreement_between_cursor_and_all_trace_sources():
    start = (720, 480)
    x, y = probe.TARGET
    posts = [{"event": "move", "x": x + 10, "y": y}, {"event": "move", "x": x, "y": y}]
    record = {
        "schema": "pointer_gesture/1", "kind": "glide", "outcome": "arrived", "clock": "CLOCK_MONOTONIC",
        "start": start, "posted": 2, "posted_samples": posts, "posted_basis": "XTest",
        "completeness": "complete", "geometry_complete": True, "requested_target": probe.TARGET,
        "final_location": probe.TARGET,
    }
    assert probe.trace_evidence(record, probe.TARGET, start)["buttons"] == 0
    for key, value in [
        ("kind", "drag"), ("outcome", "partial"), ("posted", 3), ("posted_basis", "submitted"),
        ("posted_samples", [posts[0] | {"event": "down"}, posts[1]]),
        ("posted_samples", posts[::-1]), ("completeness", "partial"), ("geometry_complete", False),
        ("post_errors", ["unknown"]), ("requested_target", start), ("final_location", start),
    ]:
        with pytest.raises(Blocked):
            probe.trace_evidence(record | {key: value}, probe.TARGET, start)
    with pytest.raises(Blocked):
        probe.trace_evidence(record, start, start)

