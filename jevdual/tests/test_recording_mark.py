"""The starting mark runs only before the camera and never inside a user session."""
from __future__ import annotations

import contextlib
import json
from types import SimpleNamespace

import pytest
from jevdual import coordination, drag, filmed
from jevdual.session import SessionState
from jevdual.take_events import begin

from evals.film_recorder import mark


@pytest.fixture
def desk(tmp_path, monkeypatch):
    url = "http://127.0.0.1:12345/" + "e" * 32 + "/"
    root = tmp_path.resolve()
    state = SessionState(str(root), "Google Chrome", 10, 21, "scratch", mode="browser", last_url=url,
                         posture="exclusive_desktop", coordination_token="dummy", browser_target={"target": "own"},
                         filmed=filmed.Filmed((100, 100, 850, 700), (110, 170, 800, 600)).to_record())
    state.save()
    events = []

    @contextlib.asynccontextmanager
    async def claim(owner, resources, **kwargs):
        assert owner == str(root)
        if "desktop" in resources:
            assert kwargs["reservation"] == "dummy" and coordination.app_resource("Google Chrome") in resources
            events.append("claimed")
        yield SimpleNamespace(check=lambda: None)

    def move(x, y):
        events.append((x, y))

    poster = SimpleNamespace(move=move, foreign_input=lambda: None,
                             location=lambda: events[-1] if isinstance(events[-1], tuple) else (20, 30))
    guard = SimpleNamespace(session=root, url=url, check=lambda **_: events.append("checked"))
    monkeypatch.setattr(coordination, "Coordinator", lambda: SimpleNamespace(claim=claim))
    monkeypatch.setattr(mark, "Guard", lambda *_: guard)
    monkeypatch.setattr(mark, "_free_pointer", lambda: True)
    monkeypatch.setattr(filmed, "browser_scene_change", lambda *_a, **_kw: None)
    monkeypatch.setattr(drag, "default_poster", lambda: poster)
    return guard, poster, events


def test_one_mark_is_off_camera_and_the_first_visible_action_still_opens_cleanly(desk):
    guard, _, events = desk
    pos = mark.starting_mark(guard.session, guard.url, lambda: None)
    assert list(pos) == [710, 620]
    assert events == ["claimed", "checked", (710, 620), "checked"]
    file = guard.session / "starting-mark.jsonl"
    assert file.stat().st_mode & 0o777 == 0o600
    assert [json.loads(s)["kind"] for s in file.read_text().splitlines()] == ["setup_pending", "off_camera"]
    assert not (guard.session / "pointer-gestures.jsonl").exists()
    with pytest.raises(mark.RecordingRefused):
        mark.starting_mark(guard.session, guard.url, lambda: None)
    state = SessionState.load(guard.session)
    assert state.filmed["last_pointer"] == [710, 620]
    begin(state)


@pytest.mark.parametrize("fault", ["wrong_readback", "after_scene", "lost_scope", "lost_claim", "busy", "private",
                                   "before_scene", "foreign_url", "pending", "existing_take"])
def test_setup_refusal_never_sends_twice_or_continues_an_uncertain_mark(monkeypatch, desk, fault):
    guard, poster, events = desk
    state = SessionState.load(guard.session)
    if fault == "private":
        state.browser_target["private_grant"] = "private"
    elif fault == "foreign_url":
        state.last_url = "other"
    elif fault == "pending":
        state.pending = {"op": "press"}
    elif fault == "existing_take":
        state.take = {"id": "another"}
    elif fault == "busy":
        monkeypatch.setattr(mark, "_free_pointer", lambda: False)
    elif fault == "wrong_readback":
        poster.location = lambda: (20, 30)
    elif fault in ("before_scene", "after_scene"):
        monkeypatch.setattr(filmed, "browser_scene_change",
                            lambda *_a, **kw: kw.get("delivered", False) == (fault == "after_scene"))
    elif fault == "lost_claim":
        def lost():
            raise RuntimeError
        monkeypatch.setattr(coordination, "checkpoint", lost)
    else:
        calls = iter((None, RuntimeError()))
        def scope(**_kwargs):
            if error := next(calls):
                raise error
        guard.check = scope
    state.save()
    with pytest.raises(mark.RecordingRefused):
        mark.starting_mark(guard.session, guard.url, lambda: None)
    posted = fault in ("wrong_readback", "after_scene", "lost_scope")
    assert sum(isinstance(i, tuple) for i in events) == int(posted)
    if posted:
        with pytest.raises(Exception, match="fresh filmed"):
            begin(SessionState.load(guard.session))

