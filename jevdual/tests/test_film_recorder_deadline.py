"""A stalled observer may never extend its own recording window."""
import threading
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from evals import film_recorder as module
from evals.film_recorder import Recording, RecordingRefused
from evals.film_recorder.operator import OperatorRecording

SECOND = 10**9


@pytest.fixture(params=[Recording, OperatorRecording])
def scene(request, monkeypatch):
    class Clock:
        elapsed = SECOND

        def monotonic_ns(self):
            return self.elapsed

        def monotonic(self):
            return self.elapsed / SECOND

    clock = Clock()
    monkeypatch.setattr(module, "time", clock)
    guard, native = Mock(), Mock()
    return SimpleNamespace(clock=clock, rec=request.param(guard, native), guard=guard, native=native)


@pytest.mark.parametrize("phase", ["before", "guard", "status"])
def test_delayed_watchdog_cannot_turn_a_late_check_into_success(scene, phase):
    scene.rec.check()

    def expire():
        scene.clock.elapsed += 3 * SECOND + 1

    if phase == "before":
        expire()
    else:
        target = scene.guard if phase == "guard" else scene.native
        target.check.side_effect = expire
    with pytest.raises(RecordingRefused, match="observer_timeout"):
        scene.rec.check()
    with pytest.raises(RecordingRefused, match="observer_timeout"):
        scene.rec.check()
    assert scene.guard.check.call_count == (1 if phase == "before" else 2)
    assert scene.native.check.call_count == (2 if phase == "status" else 1)
    scene.native.abort.assert_called_once_with()


def test_periodic_renewals_cannot_exceed_the_total_limit(scene):
    for _ in range(200):
        scene.clock.elapsed += 3 * SECOND
        scene.rec.check()
    scene.clock.elapsed += 1
    with pytest.raises(RecordingRefused, match="observer_timeout"):
        scene.rec.check()
    scene.native.abort.assert_called_once_with()


def test_status_reply_after_revocation_cannot_approve_the_next_input(scene):
    entered = threading.Event()
    release = threading.Event()

    def status():
        entered.set()
        assert release.wait(2)

    def revoke():
        if entered.wait(2):
            scene.rec._revoke("observer_timeout")
            release.set()

    scene.native.check.side_effect = status
    thread = threading.Thread(target=revoke, daemon=True)
    thread.start()
    try:
        with pytest.raises(RecordingRefused, match="observer_timeout"):
            scene.rec.check()
    finally:
        release.set()
        thread.join(3)
    assert not thread.is_alive()
    scene.native.abort.assert_called_once_with()


def test_clean_monitor_only_counts_completed_observations(scene):
    with pytest.raises(RecordingRefused):
        scene.rec.observer_health()
    with scene.rec.monitor():
        scene.clock.elapsed += 2 * SECOND
        scene.rec.check()
        scene.clock.elapsed += SECOND
        with pytest.raises(RecordingRefused):
            scene.rec.observer_health()
    health = scene.rec.observer_health()
    assert set(health) == {"completed", "max_gap_ns", "elapsed_ns"}
    assert health["completed"] >= 3
    assert health["max_gap_ns"] == 2 * SECOND
    assert health["elapsed_ns"] == 3 * SECOND
    with pytest.raises(RecordingRefused, match="take_closed"):
        scene.rec.check()


def test_abandoned_monitor_is_never_reported_as_clean(scene):
    with pytest.raises(ValueError), scene.rec.monitor():
        raise ValueError
    with pytest.raises(RecordingRefused):
        scene.rec.observer_health()


def test_early_guard_refusal_retains_first_reason_and_no_health(scene):
    scene.guard.check.side_effect = RecordingRefused("owner_changed")
    with pytest.raises(RecordingRefused, match="owner_changed"), scene.rec.monitor():
        pytest.fail("unexpected entry")
    scene.rec._revoke("observer_timeout")
    with pytest.raises(RecordingRefused, match="owner_changed"):
        scene.rec.check()
    with pytest.raises(RecordingRefused):
        scene.rec.observer_health()
    scene.native.abort.assert_called_once_with()
    scene.native.check.assert_not_called()
