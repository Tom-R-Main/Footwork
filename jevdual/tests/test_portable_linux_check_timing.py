"""Foreground checks must be whole and disjoint from commands and the background observer."""
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from itertools import count, pairwise

import pytest

from evals.film_recorder import RecordingRefused
from evals.film_take import Refused
from scripts.linux import portable_check_timing as timing
from scripts.linux import portable_proof as proof
from scripts.linux.portable_capture import _Browser
from tests.test_portable_linux_proof import arm, save_stamps, stamped_take


def test_foreground_only_preserves_refusal_and_rejects_nesting():
    calls = []
    sample = timing.Checks(clock=count(1).__next__)

    def check():
        calls.append("checked")
        for name in timing.PHASES[:-1]:
            sample.mark(name)

    def refuse():
        sample.mark("before_guard")
        raise RecordingRefused("other_client")

    with pytest.raises(RecordingRefused, match="other_client"):
        sample.check(refuse)
    with pytest.raises(Refused):
        sample.check(lambda: sample.check(check))
    assert sample.rows == [] and sample.current is None and not calls
    with ThreadPoolExecutor(max_workers=1) as pool:
        sample.check(lambda: (pool.submit(check).result(), check()))
    assert len(calls) == 2 and len(sample.rows) == 1
    assert sample.rows[0] == list(range(4, 13))
    with pytest.raises(Refused):
        sample.check(lambda: sample.mark("scene"))
    with pytest.raises(Refused):
        sample.check(lambda: None)
    assert len(sample.rows) == 1


def test_explicit_warm_only_mode(monkeypatch):
    monkeypatch.delenv("FOOTWORK_X11_MEASURE_CHECKS", raising=False)
    assert _Browser(None, {"record_mode": "capture_warm_harbor"}).timing is None
    monkeypatch.setenv("FOOTWORK_X11_MEASURE_CHECKS", "1")
    assert isinstance(_Browser(None, {"record_mode": "capture_warm_folio"}).timing, timing.Checks)
    with pytest.raises(RecordingRefused):
        _Browser(None, {"record_mode": "capture_filter_folio"})


@pytest.mark.parametrize("fault", [
    None, "missing", "overlap", "digest", "name", "outside", "reverse", "unregistered", "secret", "foreign",
])
def test_checked_measurement_is_conserved(tmp_path, fault):
    receipt = arm()
    stamps, events = stamped_take()
    save_stamps(tmp_path, receipt, stamps)
    sample = timing.Checks()
    commands = stamps["commands"]
    bounds = [i for i, row in enumerate(commands) if row["command"] == "do"]
    for a, b in pairwise(commands[bounds[0]:bounds[-1] + 1]):
        sample.clock = count(a["return_ns"] + 1).__next__
        sample.check(lambda: [sample.mark(p) for p in timing.PHASES[:-1]])
    path = tmp_path / timing.NAME
    path.touch(mode=0o600)
    payload = {"schema": timing.SCHEMA, "clock": "CLOCK_MONOTONIC", "phases": list(timing.PHASES),
               "timestamps": sample.rows}
    if fault == "missing":
        sample.rows.pop(3)
    if fault == "overlap":
        sample.rows.insert(2, sample.rows[1])
    if fault == "outside":
        sample.rows[0][-1] += 2
    if fault == "reverse":
        sample.rows[0][4] -= 2
    if fault == "name":
        payload["phases"][0] = "customer"
    if fault == "secret":
        payload["text"] = "PRIVATE_TOKEN"
    if fault == "foreign":
        payload["clock"] = "CLOCK_REALTIME"
    data = json.dumps(payload).encode()
    path.write_bytes(data)
    if fault != "unregistered":
        receipt["evidence"]["guard_stamps_sha256"] = "a"*64 if fault == "digest" else hashlib.sha256(data).hexdigest()
    if fault is not None:
        with pytest.raises(Refused):
            proof._command_stamps(tmp_path, receipt, events, gaps=True)
        return
    info = proof._command_stamps(tmp_path, receipt, events, gaps=True)
    report = info["guard_checks"]
    assert report["checks"] == report["host_intervals"] == len(sample.rows)
    assert report["checks_ns"] == sum(report["per_phase_ns"].values()) == 8 * len(sample.rows)
    assert report["remaining_ns"] == 2 * len(sample.rows)
    assert report["host_ns"] == info["accounting"]["totals"]["host_ns"]
    assert "act_" not in str(report) and "timestamps" not in report
    path.unlink()
    assert sample.publish(tmp_path)
    assert path.stat().st_mode & 0o777 == 0o600
    with pytest.raises(FileExistsError):
        sample.publish(tmp_path)
    assert json.loads(path.read_bytes()) == payload
