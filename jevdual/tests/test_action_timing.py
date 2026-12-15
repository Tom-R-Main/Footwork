"""Only simulated commands. No browser, recorder or desktop required."""

# ruff: noqa: F811
import asyncio
import contextvars
import json
from unittest.mock import AsyncMock

import pytest
from jevdual import action_timing as timing
from jevdual import session, take_events, typed_input
from jevdual.effectors.base import BrowserReply

from evals.film_take import Refused
from tests.fixtures.typed_input import make_bridge, owned_take
from tests.test_film_journey import rehearsal_visit
from tests.test_filmed_typing import ops  # noqa: F401


def test_command_scope_and_faults(monkeypatch):
    ticks = iter(range(1, 7))
    monkeypatch.setattr(timing, "uptime_raw_ns", lambda: next(ticks))

    def read():
        with timing.span("observe"):
            pass

    read()  # disabled
    error = asyncio.CancelledError()
    with pytest.raises(asyncio.CancelledError) as raised, timing.collect() as outer:
        copied = contextvars.copy_context()
        with timing.span("dispatch"):
            contextvars.Context().run(read)
            with timing.collect() as inner:
                read()
            with timing.span("typing.send"):
                raise error
    assert raised.value is error
    copied.run(read)  # An inherited context must not reopen the finished command.
    read()
    assert outer == [["dispatch", 1, 6], ["typing.send", 4, 5]]
    assert inner == [["observe", 2, 3]]


def test_closed_labels_and_failed_clock(monkeypatch):
    def unavailable():
        raise OSError("private message")

    monkeypatch.setattr(timing, "uptime_raw_ns", unavailable)
    with timing.collect() as rows:
        with pytest.raises(ValueError, match="^unknown action timing label$"), timing.span("page content"):
            pytest.fail("accepted caller text")
        with pytest.raises(RuntimeError, match="^driver$"), timing.span("bind"):
            raise RuntimeError("driver")
    assert rows == [["bind", -1, -1]]


def _check(rows):
    stack = []
    previous = 1
    for label, start, end in rows:
        assert label in timing.LABELS and type(start) is type(end) is int
        assert previous <= start <= end
        while stack and start >= stack[-1]:
            stack.pop()
        assert not stack or end <= stack[-1]
        stack.append(end)
        previous = start
    return [label for label, _, _ in rows]


@pytest.mark.parametrize("drift", [False, True])
def test_action_and_preflight_in_simulated_journey(tmp_path, monkeypatch, drift):
    world = rehearsal_visit(tmp_path, monkeypatch)
    invoke = world.invoke
    phases = {"do": [], "preflight": [], "look": []}

    def timed(env, command, args):
        with timing.collect() as rows:
            code, reply = invoke(env, command, args)
        if command in phases:
            phases[command].append(_check(rows))
        if command == "do":
            wait = reply["data"]["wait"]
            [(_, start, end)] = [row for row in rows if row[0] == "hold"]
            assert start <= wait["hold_start_ns"] < wait["hold_end_ns"] <= end
        return code, reply

    monkeypatch.setattr(world, "invoke", timed)
    if drift:
        with pytest.raises(Refused):
            world.run(fault="focus-drift")
        assert len(world.sent) == 5
        assert phases["preflight"][-1][-2:] == ["preflight.locate", "preflight.release"]
        assert not (world.root / "export").exists()
        return

    world.run()
    assert len(world.sent) == len(phases["do"]) == 9
    assert world.report["fixture_verified"] and world.report["recording_finalized"]
    binding = ["bind", "bind.resolve", "bind.holder", "bind.attach"]
    assert phases["look"][0] == [*binding, "observe", "release"]
    for index in (4, 6):
        focus, entry = phases["do"][index:index + 2]
        assert focus[:6] == [*binding, "observe", "targeting"]
        assert "confirmation.focus" in focus
        assert entry[:8] == [*binding, "ready", "wait.observe", "wait.measure", "targeting"]
        assert "confirmation.focus" not in entry
        for labels in (focus, entry):
            order = [labels.index(label) for label in (
                "targeting.authorize", "dispatch", "log", "result", "confirmation", "hold", "release",
            )]
            assert order == sorted(order)
    assert {
        "preflight.bind", "preflight.observe", "preflight.clients", "preflight.policy",
        "preflight.reservation", "preflight.scene", "preflight.locate", "preflight.caption",
        "preflight.pointer", "preflight.path", "preflight.release",
    } <= set(phases["preflight"][0])


async def test_field_click_keeps_its_own_acknowledgement_window(ops, tmp_path):
    bridge = make_bridge(ops, profile="efficient")
    ops.focused = False
    ops.click = AsyncMock(return_value=BrowserReply("ok", "clicked snap:1", False, effect="confirmed"))
    state = session.SessionState(str(tmp_path), "Scratch", 1, 2, "demo", filmed=bridge.filmed.to_record())
    take_events.begin(state)
    with take_events.action(tmp_path, vars(state), "do") as action, timing.collect() as spans:
        effect = await bridge.act(bridge.last, "click", 1)
    take_events.end(state)
    assert effect.effect == "confirmed" and ops.click.await_count == 1
    labels = _check(spans)
    assert labels == [
        "dispatch.pin", "dispatch.approach", "dispatch.scene", "dispatch.locate", "dispatch.motion",
        "dispatch.pointer", "dispatch.locate", "dispatch.scene", "dispatch.pointer", "dispatch.click",
        "dispatch.pointer", "dispatch.scene_after",
    ]
    _, start, end = spans[labels.index("dispatch.click")]
    [ack] = action.events
    assert ack["basis"] == "browser_press_ack"
    assert start <= ack["host_ns"] - ack["uncertainty_ns"] <= ack["host_ns"] <= end


@pytest.mark.parametrize(("profile", "expected_typing"), [
    ("efficient", [
        "typing.inspect", "typing.send", "typing.confirm", "typing.inspect",
        "typing.settle", "typing.confirm", "typing.inspect",
    ]),
    ("natural", [
        "typing.inspect", "typing.send", "typing.confirm", "typing.inspect",
        "typing.pause", "typing.inspect", "typing.send", "typing.confirm", "typing.inspect",
        "typing.settle", "typing.confirm", "typing.inspect",
    ]),
])
async def test_filmed_typing_spans_cover_guarded_bursts_without_leaking_text(
    ops, profile, expected_typing, monkeypatch,
):
    bridge = make_bridge(ops, profile=profile)
    monkeypatch.setattr(typed_input.asyncio, "sleep", AsyncMock())
    async with owned_take():
        with timing.collect() as spans:
            effect = await bridge.act(bridge.last, "type", 1, "Atlas")
    labels = _check(spans)
    assert labels[0] == "dispatch.typing"
    assert [label for label in labels if label.startswith("typing.")] == expected_typing
    assert all(spans[0][1] <= start <= end <= spans[0][2] for _, start, end in spans)
    assert "Atl" not in json.dumps([spans, effect.typing])


@pytest.mark.parametrize(("secret", "role"), [(True, "textbox"), (False, "password")])
async def test_private_input_stays_off_typing_spans(ops, secret, role):
    bridge = make_bridge(ops, profile="efficient", role=role)
    with timing.collect() as spans:
        effect = await bridge.act(bridge.last, "type", 1, "withheld", secret=secret)
    assert [item["text"] for item in ops.sent] == ["withheld"]
    assert not ops.probes and not hasattr(effect, "typing")
    assert "withheld" not in repr(spans) and not any(label.startswith("typing.") for label, _, _ in spans)
