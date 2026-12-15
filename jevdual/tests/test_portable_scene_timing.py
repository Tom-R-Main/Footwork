"""Only counts and clock intervals from known phases may leave the guest."""

import json
from itertools import count

import pytest
from jevdual import linux_ax

from scripts.linux import portable_input
from scripts.linux import portable_scene_timing as timing
from scripts.linux.portable_desktop import Blocked


@pytest.mark.parametrize(("outcome", "reason"), [
    ("aborted:playback_stall", "playback_stall"), ("aborted:cancelled", "cancelled"),
    ("aborted:pointer_contended:PRIVATE 48,32", "pointer_contended"),
    ("exception:dwell", "dwell_interrupted"), ("aborted:playback_stall PRIVATE", "unclassified"),
    ({"foo": "PRIVATE"}, "unclassified"), (None, "unclassified"),
])
def test_stopped_motion_never_yields_raw_data(outcome, reason):
    report = portable_input._motion_check(1, {"outcome": outcome, "kind": "approach",
                                            "completeness": "complete"}, {})
    assert report["stop"] == reason and report["status"] == "incomplete"
    assert "PRIVATE" not in json.dumps(report)


@pytest.fixture
def scene(monkeypatch):
    def simulated(pid, xid, film, mode, url, bus_factory):
        assert pid == 41 and xid == 22 and mode == "browser" and url == "PRIVATE"
        if film == "lost_owner":
            return "linux_window_identity_lost: PRIVATE"
        if bus_factory and film != "skipped":
            bus = bus_factory()
            for method in ("GetNameOwner", "GetState", "GetRoleName", "PRIVATE"):
                if film == "no_role" and method == "GetRoleName":
                    continue
                bus._call(None, (url, url), "PRIVATE", method)
            bus.__exit__(None, None, None)
        return None

    monkeypatch.setattr(timing.linux_filmed, "linux_filmed_scene_change", simulated)
    monkeypatch.setattr(linux_ax._Bus, "_call", lambda *args: ("PRIVATE",))


@pytest.mark.parametrize("fault", ["lost_owner", "skipped", "no_role", "reversed"])
def test_invalid_observations_stop_accounting(scene, fault):
    now = count(100, -1 if fault == "reversed" else 1).__next__
    with pytest.raises(Blocked) as error:
        timing._observe(41, 22, fault, "PRIVATE", measured=True, now=now)
    assert "PRIVATE" not in str(error.value)


def test_unknown_method_and_payload_are_never_recorded(scene):
    report = timing.measure(41, 22, "normal", "PRIVATE")
    assert [r["measured"] for r in report["samples"]] == [False, True, True, False] * 4
    assert 0 < report["ownership_fraction"] < report["walk_fraction"] < 1
    assert "PRIVATE" not in json.dumps(report)
    for row in report["samples"]:
        if row["measured"]:
            assert row["total_ns"] == row["before_ns"] + row["walk_ns"] + row["after_ns"]
            assert row["walk_ns"] >= sum(row["method_ns"].values())
            assert row["calls"] == {"owners": 1, "role": 1, "state": 1, "other": 1}
        else:
            assert set(row) == {"total_ns", "measured"}


@pytest.mark.parametrize("fault", ["coverage", "few", None])
def test_owner_comparison_validates_coverage_and_pairing(monkeypatch, fault):
    arms = []

    def sample(pid, xid, film, url, *, measured, bus_type):
        candidate = bus_type is timing.linux_filmed._ViewportBus
        assert measured and (candidate or bus_type is linux_ax._Bus)
        pair = len(arms) // 2
        arms.append(candidate)
        cost = (1000 + 100 * pair) * ((0.5 if pair < 6 else 0.9) if candidate else 1)
        calls = {"owners": (21 if fault == "few" else 20) if candidate else 100,
                 "setup": 1 + int(candidate), "state": 3, "role": 3}
        if candidate and fault == "coverage":
            del calls["state"]
        return {"calls": calls, "total_ns": cost}

    monkeypatch.setattr(timing, "_observe", sample)
    if fault == "coverage":
        with pytest.raises(Blocked):
            timing.compare_owners(41, 22, "film", "url")
        return
    report = timing.compare_owners(41, 22, "film", "url")
    assert arms == [False, True, True, False] * 6
    assert [r["candidate"] for r in report["samples"]] == arms
    assert report["owner_reduction_met"] is (fault != "few")
    assert report["median_paired_ratio"] == pytest.approx(0.7)


def test_default_instrumented_arm_wraps_the_adopted_x11_reader(monkeypatch):
    def check(pid, xid, film, **kwargs):
        assert issubclass(kwargs["bus_factory"], timing.linux_filmed._ViewportBus)
        return "stop"

    monkeypatch.setattr(timing.linux_filmed, "linux_filmed_scene_change", check)
    with pytest.raises(Blocked):
        timing._observe(1, 2, None, None, measured=True)
