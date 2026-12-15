"""Public session commands with delayed views and exact control predicates."""
# ruff: noqa: F811
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest
from jevdual import session, target_wait
from jevdual.browser_driver import menu_from_semantic
from jevdual.filmed import Filmed

from tests.test_filmed_session import _start, filmed  # noqa: F401
from tests.test_session_scenarios import _id, _state, fw, world  # noqa: F401


def view(value="Old", *, backend=100, state=None, mirror=False, text="busy"):
    row = {"role": "textbox", "name": "Order", "ref": "n:1", "value": value, "states": state or {},
           "backend_node_id": backend}
    return menu_from_semantic({"refs": [row] + ([{**row, "ref": "n:2", "backend_node_id": 101}] if mirror else []),
                               "page": {"url": "https://scratch.test/", "title": "Orders"},
                               "content_refs": [{"role": "heading", "name": text}]})


class Pages:
    def __init__(self, items):
        self.items = list(items)
        self.calls = 0

    async def observe(self, *, screenshot_path):
        assert screenshot_path is None
        self.calls += 1
        return self.items[min(self.calls - 1, len(self.items) - 1)]

    async def _locate(self, ref):
        return (min(self.calls, 2), 20, 10, 10), "", {"focused": self.calls >= 2}


@pytest.mark.parametrize(("condition", "calls"), [("appeared", 1), ("unique", 1), ("enabled", 2),
                                                  ("visible", 1), ("focused", 2), ("stable", 4),
                                                  ("changed", 2)])
async def test_browser_guards_wait_for_only_the_named_field(condition, calls):
    pages = Pages([view(), *[view("New", text=f"spinner {i}", state={"enabled": True}) for i in range(7)]])
    result = await target_wait.wait_for(pages, "Order", condition, 2, baseline=view())
    assert result.satisfied and pages.calls >= calls
    assert result.record()["claim"] == "observation_only"
    assert "New" not in json.dumps(result.record())


async def test_different_backend_is_not_a_value_change():
    result = await target_wait.wait_for(Pages([view("New", backend=202)]), "Order", "changed", 1, baseline=view())
    assert result.reason == "target_changed" and not result.satisfied


async def test_duplicate_value_or_label_does_not_qualify_a_change():
    result = await target_wait.wait_for(Pages([view("New", mirror=True)]), "Order", "changed", .12, baseline=view())
    assert result.reason == "target_ambiguous" and not result.satisfied
    assert target_wait.baseline_refusal(view(mirror=True), "Order", "changed")
    assert target_wait.baseline_refusal(view(text="Saved"), "Saved", "result")
    assert not target_wait.baseline_refusal(view(text="Saved separately"), "Saved", "result")


async def test_exact_result_line_ignores_other_page_activity_and_starts_hold_later(monkeypatch):
    pages = Pages([view(text="Fourteen orders"), view(text="Four orders")])
    result = await target_wait.wait_for(pages, "Four orders", "result", 1)
    assert result.satisfied and pages.calls == 2
    waits = []
    async def sleep(duration):
        waits.append(duration)

    monkeypatch.setattr(asyncio, "sleep", sleep)
    f = Filmed(window=(0, 0, 200, 200), content=(0, 0, 200, 200))
    f.configure_profile("presenter")
    await result.hold(SimpleNamespace(), f)
    assert result.observed_ns <= result.hold_start_ns <= result.hold_end_ns
    assert waits == [1.2]


def test_ready_timeout_never_presses_or_admits_a_mutation(fw, world):
    assert fw("start", "Check calculator", "--app", "Calculator")[0] == 0
    code, _, _ = fw("do", "click", "label:7", "--no-judge", "--ready", "focused", "--timeout", "0.1")
    assert code == 6 and world.presses == [] and _state(fw)["step"] == 0


def test_missing_result_after_one_press_is_unknown_and_pending(fw, world):
    assert fw("start", "Check calculator", "--app", "Calculator")[0] == 0
    code, _, err = fw("do", "click", "label:7", "--no-judge", "--until", "Missing",
                      "--timeout", "0.1", "--hold-ms", "800")
    assert code == 6 and "result_unconfirmed" in err and world.presses == ["7"]
    assert _state(fw)["pending"]["dispatched"] is True
    assert "reading_hold" not in (fw.session / "session.jsonl").read_text()


def test_native_wait_delayed_result_submits_once_with_separate_hold(fw, world, monkeypatch):
    assert fw("start", "Check calculator", "--app", "Calculator")[0] == 0
    original = world.get_window_state
    samples = 0

    async def delay(inp):
        nonlocal samples
        snap = await original(inp)
        if world.presses:
            samples += 1
            if samples >= 2:
                for e in snap["elements"]:
                    if e.get("label") == "8":
                        e["label"] = "Filtered"
        return snap

    monkeypatch.setattr(world, "get_window_state", delay)
    code, out, err = fw("do", "click", "label:7", "--no-judge", "--until", "Filtered",
                         "--condition", "unique", "--hold-ms", "5", "--timeout", "1")
    assert code == 0, (out, err)
    assert world.presses == ["7"] and samples == 2 and not _state(fw)["pending"]
    records = [json.loads(line) for line in (fw.session / "session.jsonl").read_text().splitlines()]
    status, = [r for r in records if r["kind"] == "reading_hold"]
    assert status["hold_start_ns"] >= status["observed_ns"] and status["hold_end_ns"] > status["hold_start_ns"]


def test_browser_look_until_requires_persistent_pin_but_no_native_handle(tmp_path, monkeypatch, capsys):
    state = session.SessionState(str(tmp_path), "Chrome", 123, 456, "wait", mode="browser",
                                 browser_target={"target": "page"})
    state.save()
    pages = Pages([view(), view(state={"enabled": True})])

    async def bind(state):
        return SimpleNamespace(shutdown=shutdown), pages

    async def shutdown():
        pass

    async def observe(state, bridge, **kwargs):
        return await pages.observe(screenshot_path=None), None

    monkeypatch.setattr(session, "bind", bind)
    monkeypatch.setattr(session, "observe", observe)
    rc = asyncio.run(session.cmd_look(SimpleNamespace(session=str(tmp_path), until="Order", condition="enabled",
                                                       timeout=1, format="json", text=100)))
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["wait"]["observations"] == 2 and payload["wait"]["satisfied"]


def test_multiple_protected_regions_and_voluntary_parking_on_profile(fw, world, filmed):
    out = _start(fw, "--performance-profile", "presenter", "--keep-out", "0,0,2,2",
                 "--keep-out", "12,12,4,4", "--rest-candidate", "40,40")
    f = _state(fw)["filmed"]
    assert f["profile"] == "presenter" and f["type_delay_ms"] == 110
    assert f["protected"] == [[432, 342, 4, 4]] and f["rest_candidates"] == [[460, 370]]
    assert fw("do", "click", str(_id(out, "7")), "--no-judge")[0] == 0
    count = len(filmed.events)
    assert fw("park", "--reveal", "20,210,60,50", "--hover-dependent")[0] == 0
    assert len(filmed.events) == count
    assert fw("park", "--reveal", "20,210,60,50")[0] == 0
    assert len(filmed.events) > count


@pytest.mark.parametrize("extra", [("--keep-out", "0,0,nan,10"), ("--keep-out", "2,2,-1,1"),
                                   ("--rest-candidate", "nan,5"), ("--cursor-footprint", "0,0,50,inf")])
def test_invalid_geometry_is_rejected_before_start(fw, world, extra):
    code, _, _ = fw("start", "Observe", "--app", "Calculator", "--mode", "exclusive_desktop",
                    "--pointer-motion", "filmed", *extra)
    assert code == 2 and world.n == 0


@pytest.mark.parametrize(("outcome", "effect"), [("complete", "confirmed"), ("boundary", "confirmed"),
                                                 ("partial", "unverifiable"), ("unknown", "unverifiable")])
def test_wheel_receipt_only_confirms_measured_complete_motion(tmp_path, outcome, effect):
    state = session.SessionState(str(tmp_path), "Chrome", 123, 456, "scroll", mode="browser")
    nm = view()
    state.remember(nm)
    state.pending = {"op": "scroll", "line": "scroll down", "driver_effect": "confirmed", "dispatched": True,
                     "wheel_timeline": {"outcome": outcome, "moved_px": 300}}
    receipt = session.receipt_for(state, nm)
    assert receipt["effect"] == effect and "press as delivered" not in receipt["text"]


async def test_changed_baseline_is_inside_the_absolute_deadline():
    class Blocked:
        async def observe(self, **kwargs):
            await asyncio.sleep(1)
            pytest.fail("read outlived wait")

    result = await target_wait.wait_for(Blocked(), "Order", "changed", 0.1)
    assert not result.satisfied and result.observed_ns is None


def test_stale_postcondition_refuses_before_input(fw, world):
    assert fw("start", "Check calculator", "--app", "Calculator")[0] == 0
    code, out, err = fw("do", "click", "label:7", "--no-judge", "--until", "8")
    assert code == 4 and not world.presses, (out, err)


@pytest.mark.parametrize("name", ["mobile", "private-browser", "worker", "wayland-writer",
                                  "recipe", "inspect-surface", "preflight"])
def test_opt_in_commands_have_discoverable_schemas(name):
    from jevdual.agent_cli import _schema

    assert _schema([name])["command"] == [name]
    if name == "mobile":
        phone = _schema(["mobile", "do"])
        assert "grammar" not in phone and "generation" in [x["name"] for x in phone["arguments"]]



@pytest.mark.parametrize("focus", [False, None, 1, "true", True])
async def test_active_element_in_blurred_document_is_not_keyboard_focus(focus):
    async def locate(ref):
        return (2, 20, 10, 10), "", {"focused": True, "page_focused": focus}

    screen = view(state={"focused": True})
    _, states = await target_wait.measure(SimpleNamespace(_locate=locate), screen, screen.menu.candidate(1), "focused")
    assert states["focused"] is states["focused_at_location"] is (focus is True)
