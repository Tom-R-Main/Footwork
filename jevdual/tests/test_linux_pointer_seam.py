"""Cross-platform pointer seam and Linux CLOCK_MONOTONIC trace tests (FW-L1)."""

from __future__ import annotations

import sys
import time
from types import SimpleNamespace

import pytest
from jevdual import drag, linux_pointer, point_drag, pointer_trace


def test_clock_selection_matches_platform() -> None:
    if sys.platform == "darwin" and hasattr(time, "CLOCK_UPTIME_RAW"):
        assert pointer_trace.CLOCK == "CLOCK_UPTIME_RAW"
    else:
        assert pointer_trace.CLOCK == "CLOCK_MONOTONIC"
    before = time.clock_gettime_ns(getattr(time, pointer_trace.CLOCK))
    sample = pointer_trace.uptime_raw_ns()
    after = time.clock_gettime_ns(getattr(time, pointer_trace.CLOCK))
    assert before <= sample <= after


def test_default_poster_honors_quartz_monkeypatch_on_any_platform(monkeypatch: pytest.MonkeyPatch) -> None:
    created = []

    class FakePoster:
        def __init__(self) -> None:
            created.append(self)

    monkeypatch.setattr(drag, "QuartzPoster", FakePoster)
    monkeypatch.setattr(drag.sys, "platform", "linux")
    poster = drag.default_poster()
    assert isinstance(poster, FakePoster) and created == [poster]


def test_default_poster_dispatches_to_linux_factory(monkeypatch: pytest.MonkeyPatch) -> None:
    sentinel = object()
    monkeypatch.setattr(drag.sys, "platform", "linux")
    monkeypatch.setattr(linux_pointer, "create_linux_poster", lambda: sentinel)
    assert drag.default_poster() is sentinel


def test_default_poster_refuses_unsupported_platform(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(drag.sys, "platform", "plan9")
    with pytest.raises(RuntimeError, match="plan9"):
        drag.default_poster()


def test_display_geometry_dispatches_on_linux(monkeypatch: pytest.MonkeyPatch) -> None:
    expected = [{"id": 0, "name": "HDMI-A-1", "bounds": [0.0, 0.0, 1920.0, 1080.0], "backing_scale": 1.0}]
    monkeypatch.setattr(pointer_trace.sys, "platform", "linux")
    monkeypatch.setattr(linux_pointer, "linux_display_geometry", lambda: expected)
    assert pointer_trace.display_geometry() == expected


def test_app_at_dispatches_on_linux(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(point_drag.sys, "platform", "linux")
    monkeypatch.setattr(linux_pointer, "linux_app_at", lambda pt: f"chrome@{pt[0]:.0f},{pt[1]:.0f}")
    assert point_drag.app_at((120.0, 240.0)) == "chrome@120,240"


def test_gesture_trace_preserves_custom_posted_basis_and_linux_space(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    monkeypatch.setattr(pointer_trace.sys, "platform", "linux")
    monkeypatch.setattr(
        linux_pointer,
        "linux_display_geometry",
        lambda: [{"id": 1, "name": "DP-1", "bounds": [1920.0, 0.0, 2048.0, 1152.0], "backing_scale": 1.25}],
    )

    class CustomPoster:
        posted_basis = "zwlr_virtual_pointer_v1 motion_absolute/button/frame; not compositor delivery"

        def __init__(self) -> None:
            self._trace = None
            self._pos = (2000.0, 100.0)

        def record_posts(self, trace) -> None:
            self._trace = trace

        def move(self, x: float, y: float) -> None:
            self._pos = (x, y)
            if self._trace is not None:
                self._trace.post("move", x, y, lambda: None)

        def location(self) -> tuple[float, float]:
            return self._pos

    filmed = SimpleNamespace(trace_path=str(tmp_path / "g.jsonl"), window=(1920, 0, 2048, 1152), content=(1920, 0))
    poster = CustomPoster()
    trace = pointer_trace.GestureTrace(filmed, "park", "rest", (2000.0, 100.0), (2100.0, 200.0))
    wrapped = trace.poster(poster)
    wrapped.move(2100.0, 200.0)
    record = trace.finish(poster, "arrived")
    assert record["space"] == {"coordinates": "compositor_logical", "origin": "top_left", "unit": "logical_px"}
    assert record["posted_basis"] == CustomPoster.posted_basis
    assert record["backing_scale"] == 1.25
    assert record["geometry_complete"] is True
    assert len(record["posted_samples"]) == 1
    assert record["posted_samples"][0]["backing_scale"] == 1.25


def test_play_move_honors_poster_location_matches_for_integer_quantization() -> None:
    class QuantizedPoster:
        def __init__(self) -> None:
            self._pos = (10.0, 20.0)
            self.moves: list[tuple[float, float]] = []

        def move(self, x: float, y: float) -> None:
            self.moves.append((x, y))
            self._pos = (float(round(x)), float(round(y)))

        def down(self, x: float, y: float) -> None:
            pass

        def drag(self, x: float, y: float) -> None:
            self.move(x, y)

        def up(self, x: float, y: float) -> None:
            pass

        def escape(self) -> None:
            pass

        def location(self) -> tuple[float, float]:
            return self._pos

        def foreign_input(self) -> str | None:
            return None

        def location_matches(self, loc: tuple[float, float], expected: tuple[float, float]) -> bool:
            return abs(loc[0] - expected[0]) <= 1.0 and abs(loc[1] - expected[1]) <= 1.0

    class FakeClock:
        def __init__(self) -> None:
            self.t = 0.0

        def now(self) -> float:
            return self.t

        def sleep_until(self, target: float) -> None:
            self.t = max(self.t, target)

    plan = drag.DragPlan(
        start=(10.0, 20.0),
        end=(20.4, 30.6),
        samples=(drag.Sample(0.0, 10.0, 20.0), drag.Sample(0.01, 15.3, 25.7), drag.Sample(0.02, 20.4, 30.6)),
        seed="quantized",
        max_step_pt=8.0,
    )
    poster = QuantizedPoster()
    result = drag.play_move(plan, poster, FakeClock(), drag.DragSettings())
    assert result.outcome == "arrived"
    assert result.posted_drags == 2
