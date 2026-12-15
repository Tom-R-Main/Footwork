"""``footwork do drag <source> <destination>`` end to end on the simulated Mac (notebook PD2).

The poster and clock are replaced, so the scenarios see every pointer event the command would post; the
rest of the command (observation, resolution, posture, judgment, authorization, receipts) is real.
"""

# ruff: noqa: F811  (the scenario fixtures are imported by name)
from __future__ import annotations

from typing import ClassVar

import pytest

pytest.importorskip("cua_driver")

from tests.test_session_scenarios import _id, _mac_selectors, _state, fw, world  # noqa: F401


class Poster:
    events: ClassVar[list[tuple[str, float, float]]] = []

    def __init__(self) -> None:
        self.pointer = (10.0, 10.0)

    def move(self, x, y):
        Poster.events.append(("move", x, y))
        self.pointer = (x, y)

    def down(self, x, y):
        Poster.events.append(("down", x, y))

    def drag(self, x, y):
        Poster.events.append(("drag", x, y))
        self.pointer = (x, y)

    def up(self, x, y):
        Poster.events.append(("up", x, y))

    def escape(self):
        Poster.events.append(("escape", 0.0, 0.0))

    def location(self):
        return self.pointer

    def foreign_input(self):
        return None


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def now(self):
        return self.t

    def sleep_until(self, t):
        self.t = max(self.t, t)


@pytest.fixture
def poster(monkeypatch):
    from jevdual import drag

    Poster.events = []
    monkeypatch.setattr(drag, "QuartzPoster", Poster)
    monkeypatch.setattr(drag, "MonotonicClock", Clock)
    return Poster


def _centre(world, label):
    el = next(e for e in world.base["elements"] if e.get("label") == label)
    f = el["frame"]
    return (f["x"] + f["w"] / 2, f["y"] + f["h"] / 2)


def _kinds(events):
    out = []
    for kind, _, _ in events:
        if not out or out[-1] != kind:
            out.append(kind)
    return out


def test_a_drag_approaches_presses_on_the_source_and_releases_on_the_destination(world, fw, poster):
    _, out, _ = fw("start", "Drag a key", "--app", "Calculator", "--mode", "exclusive_desktop")
    seven, eight = _id(out, "7"), _id(out, "8")
    code, out, err = fw("do", "drag", str(seven), str(eight), "--no-judge")
    assert code == 0, err
    assert _kinds(poster.events) == ["move", "down", "drag", "up"]
    down = next(e for e in poster.events if e[0] == "down")
    assert down[1:] == _centre(world, "7")
    assert poster.events[-1] == ("up", *_centre(world, "8"))
    assert sum(1 for e in poster.events if e[0] == "drag") > 5
    assert "dispatched drag(7 -> 8)" in out
    assert _state(fw)["memory"][-1].startswith("step 1: drag(7 -> 8)")


def test_background_only_posts_nothing_and_says_the_drag_needs_the_desktop(world, fw, poster):
    _, out, _ = fw("start", "Drag a key", "--app", "Calculator")
    _, out, _ = fw("do", "drag", str(_id(out, "7")), str(_id(out, "8")), "--no-judge")
    assert poster.events == []
    assert "requires_desktop" in out


def test_a_destination_not_on_the_observation_posts_nothing(world, fw, poster):
    _, out, _ = fw("start", "Drag a key", "--app", "Calculator", "--mode", "exclusive_desktop")
    code, _, err = fw("do", "drag", str(_id(out, "7")), "9999", "--no-judge")
    assert code == 4 and "9999" in err and poster.events == []


def test_dropping_onto_delete_pauses_before_anything_is_posted(world, fw, poster):
    _, out, _ = fw("start", "Drag a key", "--app", "Calculator", "--mode", "exclusive_desktop")
    code, out, _ = fw("do", "drag", str(_id(out, "7")), "Delete", "--no-judge")
    assert code == 3 and "paused before dispatch" in out and poster.events == []


def test_a_drag_needs_two_targets(world, fw, poster):
    fw("start", "Drag a key", "--app", "Calculator", "--mode", "exclusive_desktop")
    code, out, err = fw("do", "drag", "7", "--no-judge")
    assert code != 0, (code, out, err)
    assert "drag needs a source and a destination" in out + err
    assert poster.events == []


def test_a_drag_whose_release_cannot_be_posted_keeps_the_desktop_claimed(world, fw, poster, monkeypatch):
    """PTD12: when both posts of the release failed, the session's command gave its claim back like any
    other error, with the button possibly down. It abandons the claim instead: the registry holds the
    desktop until someone recovers it by the token the error names."""
    from jevdual.coordination import Coordinator

    def up(self, x, y):
        raise OSError("the release's post failed")

    _, out, _ = fw("start", "Drag a key", "--app", "Calculator", "--mode", "exclusive_desktop")
    monkeypatch.setattr(Poster, "up", up)
    code, out, err = fw("do", "drag", str(_id(out, "7")), str(_id(out, "8")), "--no-judge")
    assert not [e for e in poster.events if e[0] == "up"] and "unverifiable" in out, (code, out[:300], err)
    held = [row for row in Coordinator().status()["requests"] if "desktop" in row["resources"]]
    assert len(held) == 1 and held[0]["state"] == "orphaned", Coordinator().status()["requests"]
    # the receipt keeps only the start of an error, so the command to run comes first in it
    assert f"footwork control recover {held[0]['token']} --input-cleaned" in out


def test_owned_thread_cancellation_preserves_button_may_be_down_custody(tmp_path):
    """CT1: Task cancellation while play_drag fails to release must abandon the desktop claim
    while keeping CancelledError visible, blocking any subsequent conflicting owner."""
    import asyncio
    import threading

    from jevdual.coordination import CoordinationError, Coordinator, activated, owned_thread
    from jevdual.drag import DragPlan, Sample, play_drag

    reg = Coordinator(tmp_path / "coord.sqlite")
    entered = threading.Event()
    proceed = threading.Event()

    class StuckPoster(Poster):
        def drag(self, x, y):
            entered.set()
            proceed.wait(timeout=2.0)
            super().drag(x, y)

        def up(self, x, y):
            raise OSError("up failed during cancellation")

    plan = DragPlan((0.0, 0.0), (20.0, 0.0),
                    (Sample(0.0, 0.0, 0.0), Sample(0.01, 10.0, 0.0), Sample(0.02, 20.0, 0.0)), "t", 10.0)

    async def scenario():
        async def runner():
            async with reg.claim("owner-a", ["desktop"], timeout=1.0) as claim:
                with activated(claim):
                    await owned_thread(play_drag, plan, StuckPoster(), Clock())

        task = asyncio.create_task(runner())
        while not entered.is_set():
            await asyncio.sleep(0.005)
        task.cancel()
        await asyncio.sleep(0.02)
        proceed.set()
        with pytest.raises(asyncio.CancelledError):
            await task

        # Desktop must remain orphaned, blocking a second owner
        held = [row for row in reg.status()["requests"] if "desktop" in row["resources"]]
        assert len(held) == 1 and held[0]["state"] == "orphaned", held
        with pytest.raises(CoordinationError):
            async with reg.claim("owner-b", ["desktop"], timeout=0.05):
                pass

    asyncio.run(scenario())


def test_session_drag_keeps_desktop_claimed_when_button_still_reads_down(world, fw, poster, monkeypatch):
    """CT1: If poster exposes left_button_down() and it stays down even after a bounded extra
    release, native drag must abandon the desktop claim rather than trusting the returned post."""
    from jevdual import point_drag
    from jevdual.coordination import Coordinator

    monkeypatch.setattr(point_drag, "BUTTON_UP_WAIT_S", 0.01)
    monkeypatch.setattr(Poster, "left_button_down", lambda self: True, raising=False)

    _, out, _ = fw("start", "Drag a key", "--app", "Calculator", "--mode", "exclusive_desktop")
    code, out, err = fw("do", "drag", str(_id(out, "7")), str(_id(out, "8")), "--no-judge")
    assert "unverifiable" in out, (code, out[:300], err)
    assert sum(1 for e in poster.events if e[0] == "up") == 2  # initial + 1 bounded extra release
    held = [row for row in Coordinator().status()["requests"] if "desktop" in row["resources"]]
    assert len(held) == 1 and held[0]["state"] == "orphaned", Coordinator().status()["requests"]


@pytest.mark.usefixtures("mac_filmed_contract")
def test_session_drag_trace_finalizer_error_does_not_mask_button_may_be_down(world, fw, poster, monkeypatch):
    """CT1: A failing GestureTrace.finish() must not mask ButtonMayBeDown or release desktop custody."""
    from jevdual import ax
    from jevdual.coordination import Coordinator
    from jevdual.pointer_trace import GestureTrace

    window = (420.0, 300.0, 300.0, 480.0)
    content = (420.0, 330.0, 300.0, 450.0)
    monkeypatch.setattr(ax, "window_element", lambda pid, wid: object())
    monkeypatch.setattr(ax, "frame_of", lambda el: ax.Frame(*window))
    monkeypatch.setattr(ax, "web_area_frame", lambda el: ax.Frame(*content))
    orig_init = Poster.__init__

    def filmed_init(self):
        orig_init(self)
        self.pointer = (600.0, 400.0)

    def broken_up(self, x, y):
        raise OSError("release failed")

    def broken_finish(self, *args, **kwargs):
        if len(args) >= 2 and args[1] in ("exception", "button_may_be_down"):
            raise RuntimeError("trace write failed")

    monkeypatch.setattr(Poster, "__init__", filmed_init)
    monkeypatch.setattr(Poster, "up", broken_up)
    monkeypatch.setattr(GestureTrace, "finish", broken_finish)

    code, out, err = fw(
        "start", "Drag a key", "--app", "Calculator", "--mode", "exclusive_desktop",
        "--pointer-motion", "filmed", "--rest", "20,40",
    )
    assert code == 0, (code, out, err)
    code, out, err = fw("do", "drag", str(_id(out, "7")), str(_id(out, "8")), "--no-judge")
    assert "unverifiable" in out, (code, out[:300], err)
    held = [row for row in Coordinator().status()["requests"] if "desktop" in row["resources"]]
    assert len(held) == 1 and held[0]["state"] == "orphaned", Coordinator().status()["requests"]


def test_exception_after_press_still_reads_button_state_and_abandons_when_down(world, fw, poster, monkeypatch):
    """P0-1: if play_drag raises after pressing and its up() returned without delivering release,
    native.py must still verify left_button_down() and abandon desktop custody before finishing."""
    from jevdual.coordination import Coordinator

    orig_drag = Poster.drag
    readbacks = []

    def fail_on_drag(self, x, y):
        orig_drag(self, x, y)
        raise RuntimeError("injected drag failure after press")

    def stuck_down(self):
        readbacks.append(True)
        return True

    monkeypatch.setattr(Poster, "drag", fail_on_drag)
    monkeypatch.setattr(Poster, "left_button_down", stuck_down, raising=False)

    code, out, err = fw("start", "Drag a key", "--app", "Calculator", "--mode", "exclusive_desktop")
    assert code == 0, (code, out, err)
    code, out, err = fw("do", "drag", str(_id(out, "7")), str(_id(out, "8")), "--no-judge")
    assert readbacks, "left_button_down() readback must run on exception exit after press"
    assert "unverifiable" in out, (code, out[:300], err)
    held = [row for row in Coordinator().status()["requests"] if "desktop" in row["resources"]]
    assert len(held) == 1 and held[0]["state"] == "orphaned", Coordinator().status()["requests"]
