"""The drag player against a fake poster and clock: event order, timing, and one release on every exit."""

from __future__ import annotations

import math

import pytest

pytest.importorskip("cua_driver")

import itertools

from jevdual.drag import DragPlan, DragRefused, DragSettings, Sample, plan_drag, play_drag


class FakeClock:
    def __init__(self) -> None:
        self.t = 100.0
        #: extra seconds a sleep_until overshoots by, keyed by call number
        self.oversleep: dict[int, float] = {}
        self.calls = 0

    def now(self) -> float:
        return self.t

    def sleep_until(self, t: float) -> None:
        self.calls += 1
        self.t = max(self.t, t) + self.oversleep.get(self.calls, 0.0)


class FakePoster:
    """Records events; the pointer follows each post unless a test moves it."""

    def __init__(self) -> None:
        self.events: list[tuple[str, float, float]] = []
        self.pointer = (0.0, 0.0)
        self.foreign: str | None = None
        self.foreign_after: int | None = None  # report foreign input once this many drags were posted
        self.raise_after: int | None = None

    def down(self, x, y):
        self.events.append(("down", x, y))
        self.pointer = (x, y)

    def drag(self, x, y):
        if self.raise_after is not None and self.drags() >= self.raise_after:
            raise RuntimeError("CGEventPost failed")
        self.events.append(("drag", x, y))
        self.pointer = (x, y)

    def up(self, x, y):
        self.events.append(("up", x, y))

    def escape(self):
        self.events.append(("escape", 0.0, 0.0))

    def location(self):
        return self.pointer

    def foreign_input(self):
        if self.foreign_after is not None and self.drags() >= self.foreign_after:
            return self.foreign
        return None

    def drags(self) -> int:
        return sum(1 for e in self.events if e[0] == "drag")

    def kinds(self) -> list[str]:
        out: list[str] = []
        for kind, _, _ in self.events:
            if not out or out[-1] != kind:
                out.append(kind)
        return out


START, END = (100.0, 200.0), (500.0, 260.0)


def _plan() -> DragPlan:
    return plan_drag(START, END, seed="t")


def test_a_drag_presses_moves_settles_and_releases_at_the_drop_point():
    plan, poster, clock = _plan(), FakePoster(), FakeClock()
    result = play_drag(plan, poster, clock)
    assert result.outcome == "dropped" and not result.escape_sent
    assert poster.kinds() == ["down", "drag", "up"]
    assert poster.events[0] == ("down", *START) and poster.events[-1] == ("up", *END)
    assert poster.events[-2] == ("drag", *END)
    assert result.posted_drags == len(plan.samples) - 1
    assert result.max_gap_s <= DragSettings().max_gap_s


def test_the_first_drag_waits_for_the_press_hold_and_samples_keep_their_schedule():
    plan, poster, clock = _plan(), FakePoster(), FakeClock()
    start = clock.t
    result = play_drag(plan, poster, clock)
    hold = DragSettings().press_hold_s
    # the fake clock never runs late, so every post is on time
    assert max(result.lateness_s) == pytest.approx(0.0)
    assert clock.t == pytest.approx(start + hold + plan.samples[-1].t + DragSettings().settle_s)


def test_plan_drops_repeated_endpoints_and_ends_exactly_on_the_drop_point():
    plan = _plan()
    points = [(s.x, s.y) for s in plan.samples]
    assert all(a != b for a, b in itertools.pairwise(points))
    assert points[0] == START and points[-1] == END
    assert len(points) > 60  # about 1 s at 120 Hz


def test_a_drag_too_short_to_register_is_refused_before_anything_is_posted():
    with pytest.raises(DragRefused) as err:
        plan_drag((10.0, 10.0), (13.0, 12.0))
    assert err.value.code == "drag_too_short"


def test_cancel_sends_escape_then_releases_where_the_pointer_is():
    plan, poster, clock = _plan(), FakePoster(), FakeClock()
    result = play_drag(plan, poster, clock, cancelled=lambda: poster.drags() >= 10)
    assert result.outcome == "aborted:cancelled" and result.escape_sent
    assert poster.kinds() == ["down", "drag", "escape", "up"]
    last_drag = [e for e in poster.events if e[0] == "drag"][-1]
    assert poster.events[-1] == ("up", last_drag[1], last_drag[2])
    assert [e[0] for e in poster.events].count("up") == 1


def test_a_stalled_schedule_aborts_without_posting_late_and_releases():
    plan, poster, clock = _plan(), FakePoster(), FakeClock()
    clock.oversleep[20] = 0.2  # one wake-up arrives 200 ms late
    result = play_drag(plan, poster, clock)
    assert result.outcome == "aborted:playback_stall"
    assert poster.drags() < len(plan.samples) - 1
    assert [e[0] for e in poster.events].count("up") == 1 and poster.events[-1][0] == "up"


def test_foreign_key_input_aborts_and_releases():
    plan, poster, clock = _plan(), FakePoster(), FakeClock()
    poster.foreign, poster.foreign_after = "key_down", 15
    result = play_drag(plan, poster, clock)
    assert result.outcome == "aborted:pointer_contended:key_down"
    assert poster.drags() == 15 and poster.events[-2:] == [("escape", 0.0, 0.0), ("up", *poster.pointer)]


def test_a_pointer_moved_by_someone_else_aborts_the_drag():
    plan, poster, clock = _plan(), FakePoster(), FakeClock()

    class Moved(FakePoster):
        def location(self):
            if self.drags() >= 25:
                return (self.pointer[0] + 80.0, self.pointer[1])
            return self.pointer

    poster = Moved()
    result = play_drag(plan, poster, clock)
    assert result.outcome.startswith("aborted:pointer_contended:pointer_moved")
    assert poster.drags() == 25 and [e[0] for e in poster.events].count("up") == 1


def test_an_exception_mid_drag_still_releases_the_button_once():
    plan, poster, clock = _plan(), FakePoster(), FakeClock()
    poster.raise_after = 30
    with pytest.raises(RuntimeError):
        play_drag(plan, poster, clock)
    assert [e[0] for e in poster.events].count("up") == 1 and poster.events[-1][0] == "up"


def test_a_press_that_raises_after_posting_is_released(monkeypatch):
    """PTD9: the press was posted before the block that guarantees the release, so a press whose post
    went and then raised left the button down. Whether it went is not known: it is released."""
    plan, poster, clock = _plan(), FakePoster(), FakeClock()
    press = poster.down

    def down(x, y):
        press(x, y)
        raise RuntimeError("the post did not return")

    monkeypatch.setattr(poster, "down", down)
    with pytest.raises(RuntimeError):
        play_drag(plan, poster, clock)
    assert poster.events == [("down", *START), ("up", *START)]


def test_a_press_refused_for_ownership_posts_nothing_and_releases_nothing(monkeypatch):
    """The real poster checks ownership before it posts a press: nothing is down, so the one-release
    rule has nothing to release, and no Escape is sent into whatever has the keyboard."""
    from jevdual.coordination import CoordinationError

    plan, poster, clock = _plan(), FakePoster(), FakeClock()

    def down(x, y):
        raise CoordinationError("ownership revoked; no further input is admitted")

    monkeypatch.setattr(poster, "down", down)
    result = play_drag(plan, poster, clock)
    assert poster.events == [] and result.outcome == "aborted:cancelled"
    assert result.press_attempted is False and result.release_posted is False and result.escape_sent is False


@pytest.mark.parametrize("cancel", [False, True])
def test_a_release_whose_post_raises_is_posted_once_more(monkeypatch, cancel):
    """PTD9: a release was marked done before its post returned, so one that raised was never tried
    again, on the drop or on a cancel."""
    plan, poster, clock = _plan(), FakePoster(), FakeClock()
    release, failures = poster.up, [RuntimeError("the post failed")]

    def up(x, y):
        if failures:
            raise failures.pop()
        release(x, y)

    monkeypatch.setattr(poster, "up", up)
    if cancel:
        poster.foreign, poster.foreign_after = "key_down", 10
    result = play_drag(plan, poster, clock)
    assert [e[0] for e in poster.events].count("up") == 1 and poster.events[-1][0] == "up"
    assert result.release_posted is True and result.release_error == "RuntimeError"
    assert result.outcome == ("aborted:pointer_contended:key_down" if cancel else "dropped")
    assert result.released_at == poster.events[-1][1:]


def test_a_release_that_fails_twice_is_raised_and_not_tried_a_third_time(monkeypatch):
    """Two posts, then the caller is told: the button may be down, and that is not this function's to hide."""
    plan, poster, clock = _plan(), FakePoster(), FakeClock()
    tried = []

    def up(x, y):
        tried.append((x, y))
        raise RuntimeError("the post failed")

    monkeypatch.setattr(poster, "up", up)
    with pytest.raises(RuntimeError):
        play_drag(plan, poster, clock)
    assert tried == [END, END]


class TimedPoster(FakePoster):
    """Also keeps the clock's time at each post."""

    def __init__(self, clock: FakeClock) -> None:
        super().__init__()
        self.clock, self.times = clock, []

    def drag(self, x, y):
        super().drag(x, y)
        self.times.append(("drag", self.clock.t))

    def up(self, x, y):
        super().up(x, y)
        self.times.append(("up", self.clock.t))

    def escape(self):
        super().escape()
        self.times.append(("escape", self.clock.t))


def test_a_stopped_drag_holds_its_release_until_the_last_drag_event_has_been_taken():
    """PTD24: live, a stopped drag's release was posted straight behind its last drag post, and the page
    saw a move with no button before the release. Escape goes at once; the release waits 50 ms after
    the last drag post, so an application takes that event while the button is still down."""
    clock = FakeClock()
    plan, poster = _plan(), TimedPoster(clock)
    result = play_drag(plan, poster, clock, cancelled=lambda: poster.drags() >= 10)
    last_drag = [t for kind, t in poster.times if kind == "drag"][-1]
    assert [kind for kind, _ in poster.times[-2:]] == ["escape", "up"]
    assert dict(poster.times)["escape"] == last_drag  # nothing waits to say stop
    assert dict(poster.times)["up"] - last_drag == pytest.approx(0.05)
    assert result.outcome == "aborted:cancelled" and result.release_after_last_post_s == pytest.approx(0.05)


def test_a_stalled_drag_is_not_held_back_further():
    """A stall is found because more than the limit has already passed since the last post."""
    clock = FakeClock()
    plan, poster = _plan(), TimedPoster(clock)
    clock.oversleep[20] = 0.2
    result = play_drag(plan, poster, clock)
    assert result.outcome == "aborted:playback_stall" and result.release_after_last_post_s > 0.05
    assert dict(poster.times)["up"] == dict(poster.times)["escape"]


def test_a_drag_stopped_before_its_first_drag_event_releases_at_once():
    clock, asked = FakeClock(), []
    plan, poster = _plan(), TimedPoster(clock)

    def cancelled() -> bool:
        asked.append(1)
        return len(asked) > 1  # not before the press; at the first check after it

    result = play_drag(plan, poster, clock, cancelled=cancelled)
    assert poster.kinds() == ["down", "escape", "up"] and result.release_after_last_post_s is None
    assert dict(poster.times)["up"] == dict(poster.times)["escape"]


def test_a_completed_drag_still_rests_before_its_release():
    clock = FakeClock()
    plan, poster = _plan(), TimedPoster(clock)
    result = play_drag(plan, poster, clock)
    assert result.outcome == "dropped" and result.release_after_last_post_s == pytest.approx(0.15)


def test_a_cancel_already_asked_for_presses_nothing():
    """PTD12: ownership was checked before the press and the caller's cancel only after it, so a stop
    that arrived before the worker ran still pressed, held 120 ms, and released."""
    plan, poster, clock = _plan(), FakePoster(), FakeClock()
    result = play_drag(plan, poster, clock, cancelled=lambda: True)
    assert poster.events == [] and result.outcome == "aborted:cancelled"
    assert result.press_attempted is False and result.escape_sent is False and result.released_at is None


def test_two_failed_releases_raise_an_error_that_says_the_button_may_be_down(monkeypatch):
    """PTD12: the other caller of the engine could not tell this from any other failure."""
    from jevdual.drag import ButtonMayBeDown

    plan, poster, clock = _plan(), FakePoster(), FakeClock()

    def up(x, y):
        raise OSError("the post failed")

    monkeypatch.setattr(poster, "up", up)
    with pytest.raises(ButtonMayBeDown) as raised:
        play_drag(plan, poster, clock)
    assert raised.value.release_error == "OSError" and isinstance(raised.value.__cause__, OSError)


def test_a_completed_drag_reports_its_press_and_one_posted_release():
    plan, poster, clock = _plan(), FakePoster(), FakeClock()
    result = play_drag(plan, poster, clock)
    assert result.press_attempted and result.release_posted and result.release_error is None
    assert [e[0] for e in poster.events].count("up") == 1


def test_a_schedule_with_a_long_interval_is_refused_at_planning():
    class Planner:
        """Stands in for cua_driver with a trajectory that has one 80 ms interval."""

        class _T:
            def samples(self):
                from types import SimpleNamespace

                return [
                    SimpleNamespace(t=i * 0.0083 + (0.08 if i > 5 else 0), x=float(i * 10), y=0.0)
                    for i in range(12)
                ]

        def default_cursor_motion_params(self):
            from types import SimpleNamespace

            return SimpleNamespace(arc_size=0.25)

        def plan_cursor_move(self, params, request):
            return self._T()

        def CursorMoveRequest(self, **kw):
            return kw

        def CursorMotionPoint(self, **kw):
            return kw

    with pytest.raises(DragRefused) as err:
        plan_drag((0.0, 0.0), (110.0, 0.0), planner=Planner())
    assert err.value.code == "schedule_exceeds_gap"


def test_samples_follow_the_planned_path_within_its_largest_step():
    plan = _plan()
    straight = math.dist(START, END)
    assert plan.max_step_pt < straight / 20
    assert isinstance(plan.samples[0], Sample)


def test_move_stall_records_failed_interval_separately_from_successful_posts():
    from jevdual.drag import play_move

    plan = DragPlan((0., 0.), (20., 0.),
                    (Sample(0, 0, 0), Sample(.01, 10, 0), Sample(.02, 20, 0)), 'test', 10)
    clock = FakeClock()
    clock.oversleep[1] = .2
    poster = FakePoster()
    poster.move = poster.drag
    result = play_move(plan, poster, clock)
    assert result.outcome == 'aborted:playback_stall'
    assert result.stall_gap_s == pytest.approx(.21)
    assert result.max_gap_s == 0 and result.posted_drags == 0 and poster.events == []


@pytest.mark.parametrize('delay_stage', ['check', 'post'])
def test_move_records_post_cost_without_hiding_slow_check_or_post(delay_stage):
    from jevdual.drag import play_move

    plan = DragPlan((0., 0.), (20., 0.),
                    (Sample(0, 0, 0), Sample(.01, 10, 0), Sample(.02, 20, 0)), 'test', 10)
    clock, poster = FakeClock(), FakePoster()

    def move(x, y):
        poster.drag(x, y)
        if delay_stage == 'post':
            clock.t += .2
    poster.move = move

    def cancel():
        if delay_stage == 'check':
            clock.t += .2
        return False
    result = play_move(plan, poster, clock, cancelled=cancel)
    assert result.outcome == 'aborted:playback_stall'
    assert result.stall_gap_s >= .2
    assert result.max_post_s == pytest.approx(.2 if delay_stage == 'post' else 0)
    assert result.posted_drags == (1 if delay_stage == 'post' else 0)


def test_release_base_exception_retries_and_raises_button_may_be_down():
    from jevdual.drag import ButtonMayBeDown

    plan = DragPlan((0.0, 0.0), (20.0, 0.0),
                    (Sample(0.0, 0.0, 0.0), Sample(0.01, 10.0, 0.0), Sample(0.02, 20.0, 0.0)), "t", 10.0)
    poster, clock = FakePoster(), FakeClock()
    attempts = 0

    def up(x, y):
        nonlocal attempts
        attempts += 1
        raise KeyboardInterrupt("signal during release")

    poster.up = up
    with pytest.raises(ButtonMayBeDown) as err:
        play_drag(plan, poster, clock)
    assert attempts == 2 and err.value.release_error == "KeyboardInterrupt"


def test_release_clock_failure_does_not_skip_up_or_consume_retry():
    plan = DragPlan((0.0, 0.0), (20.0, 0.0),
                    (Sample(0.0, 0.0, 0.0), Sample(0.01, 10.0, 0.0), Sample(0.02, 20.0, 0.0)), "t", 10.0)
    poster, clock = FakePoster(), FakeClock()
    fail_clock = False
    up_calls = 0

    orig_drag = poster.drag

    def drag(x, y):
        nonlocal fail_clock
        orig_drag(x, y)
        if poster.drags() == 2:
            fail_clock = True

    orig_now = clock.now

    def now():
        if fail_clock and clock.calls >= 4:
            raise RuntimeError("clock read failed during release")
        return orig_now()

    def up(x, y):
        nonlocal up_calls
        up_calls += 1
        if up_calls == 1:
            raise OSError("transient up failure")
        poster.events.append(("up", x, y))

    poster.drag = drag
    poster.up = up
    clock.now = now
    result = play_drag(plan, poster, clock)
    assert result.release_posted is True and up_calls == 2
    assert [e[0] for e in poster.events].count("up") == 1


def _run_fault_schedule(plan: DragPlan, sched: tuple[str, ...]) -> None:
    from jevdual.drag import ButtonMayBeDown

    fset = set(sched)
    poster, clock = FakePoster(), FakeClock()
    pressed_attempted = False
    up_returned = False
    up_attempts = 0
    in_settle_or_release = False

    def down(x, y):
        nonlocal pressed_attempted
        pressed_attempted = True
        if "down_err" in fset:
            raise OSError("down failed")
        poster.events.append(("down", x, y))
        poster.pointer = (x, y)

    def drag(x, y):
        nonlocal in_settle_or_release
        if "drag_err" in fset and poster.drags() >= 1:
            in_settle_or_release = True
            raise OSError("drag failed")
        poster.events.append(("drag", x, y))
        poster.pointer = (x, y)
        if poster.drags() >= 2:
            in_settle_or_release = True

    def escape():
        if "escape_err" in fset:
            raise KeyboardInterrupt("escape interrupted")
        poster.events.append(("escape", 0.0, 0.0))

    def up(x, y):
        nonlocal up_attempts, up_returned
        up_attempts += 1
        if "up_base_exc" in fset:
            raise KeyboardInterrupt("up interrupted")
        if up_attempts == 1 and "up_first_err" in fset:
            raise OSError("up1 failed")
        if up_attempts == 2 and "up_second_err" in fset:
            raise OSError("up2 failed")
        poster.events.append(("up", x, y))
        up_returned = True

    orig_now = clock.now

    def now():
        if "clock_release_err" in fset and in_settle_or_release:
            raise RuntimeError("clock failed")
        return orig_now()

    poster.down = down
    poster.drag = drag
    poster.escape = escape
    poster.up = up
    clock.now = now

    raised: BaseException | None = None
    try:
        play_drag(plan, poster, clock, cancelled=(lambda: "cancel_mid" in fset and poster.drags() >= 1))
    except BaseException as exc:  # noqa: BLE001
        raised = exc

    if pressed_attempted and not up_returned:
        assert isinstance(raised, ButtonMayBeDown), (
            f"schedule={sched} exited with {type(raised).__name__ if raised else 'return'} "
            f"without ButtonMayBeDown (up_attempts={up_attempts})"
        )


def test_play_drag_two_fault_injection_preserves_button_invariant():
    """CT1: Over every pair of up to 2 faults across distinct play_drag boundaries,
    never exit without either (a) no press attempted, (b) a returned up post, or (c) ButtonMayBeDown."""
    plan = DragPlan((0.0, 0.0), (20.0, 0.0),
                    (Sample(0.0, 0.0, 0.0), Sample(0.01, 10.0, 0.0), Sample(0.02, 20.0, 0.0)), "t", 10.0)
    faults = (
        "down_err",
        "drag_err",
        "escape_err",
        "clock_release_err",
        "up_first_err",
        "up_second_err",
        "up_base_exc",
        "cancel_mid",
    )
    schedules: list[tuple[str, ...]] = [()]
    schedules.extend((f,) for f in faults)
    schedules.extend(itertools.combinations(faults, 2))
    for sched in schedules:
        _run_fault_schedule(plan, sched)
