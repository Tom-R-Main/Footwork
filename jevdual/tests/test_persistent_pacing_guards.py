"""Opt-in pacing on simulated browser, pointer and journey peers."""

import asyncio
import contextvars
import json
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from jevdual import (
    action_timing,
    browser_target,
    drag,
    pointer_trace,
    preflight,
    session,
    take_events,
    take_export,
    target_wait,
    typed_input,
)
from jevdual.browser_driver import fast_pacing, fast_pacing_enabled
from jevdual.effectors.base import BrowserReply
from jevdual.effectors.typed_input import refused
from jevdual.filmed import FilmedRefusal
from jevdual.performance_receipt import exact_bursts

from evals.film_take import _warm_worker, phase_evidence
from tests import test_film_journey
from tests.fixtures.typed_input import PIN, POINT, URL, make_bridge, owned_take
from tests.test_action_timing import _check
from tests.test_filmed_typing import IDENTITY, Operations


class FocusVisit(test_film_journey.Visit):
    """Supply the live adapter's focus evidence in the simulated rehearsal."""

    def observation(self):
        nm = super().observation()
        for fp in nm.fingerprints.values():
            if fp["role"] == "textbox":
                fp.update(backend_document="c" * 64, isolated_plain_field=True)
        return nm

    async def locate(self, *args):
        rect, reason, block = await super().locate(*args)
        return rect, reason, {**block, "page_focused": True}

    async def act(self, *args, **kwargs):
        effect = await super().act(*args, **kwargs)
        if effect.label in ("Name", "City") and effect.operation == "click":
            effect.unfocused_field = (60, 70, 100, 45)
            take_events.active().add("pressed", pointer_trace.uptime_raw_ns(), basis="browser_press_ack",
                                     uncertainty_ns=1000)
        return effect


class Field(Operations):
    kind = "text"
    fault = None

    async def inspect_typing(self, **args):
        self.probes.append(args)
        if not self.focused:
            return refused("target_unfocused")
        if args["expected"] != self.value:
            return refused("typing_prefix_changed")
        if self.fault == "sensitive":
            return refused("typing_sensitive")
        identity = dict(IDENTITY, kind=self.kind, caret=str(len(self.value.encode("utf-16-le")) // 2))
        if self.fault:
            identity.update(self.fault)
        return BrowserReply("ok", "", False, {"identity": identity}, dispatched=False)


@pytest.fixture
def field(monkeypatch):
    monkeypatch.setattr(browser_target, "_catalog", lambda pid: (
        {k: v for k, v in PIN.items() if k != "target"}, [{"id": PIN["target"], "url": URL}]))
    ops = Field()
    ops.sleep = AsyncMock()
    monkeypatch.setattr(typed_input, "asyncio", SimpleNamespace(
        sleep=ops.sleep, CancelledError=asyncio.CancelledError,
    ))
    return ops


def pending(effect):
    return {"mode": "browser", "op": "type", "target_id": 1, "typing": effect.typing,
            "typing_profile": "efficient", "dispatched": effect.dispatched, "driver_effect": effect.effect}


@pytest.mark.parametrize("fast", [False, True])
async def test_guards_and_exact_ledger(field, tmp_path, fast):
    bridge = make_bridge(field, profile="efficient")
    state = session.SessionState(str(tmp_path), "Scratch", 1, 2, "demo", filmed=bridge.filmed.to_record())
    take_events.begin(state)
    with take_events.action(tmp_path, vars(state), "do") as action:
        async with owned_take():
            with (fast_pacing() if fast else nullcontext()), typed_input.typing_cadence("natural"), \
                    action_timing.collect() as spans:
                effect = await bridge.act(bridge.last, "type", 1, "Atlas")
        assert exact_bursts(pending(effect))
        action.delivery(pending(effect))
    take_events.end(state)
    rows, _ = take_export._ledger(
        [json.loads(line) for line in (tmp_path / take_events.NAME).read_text().splitlines()], state.take,
    )
    assert [r["what"] for r in rows] == [
        "take_start", "action_start", "typing", "typed", "action_end", "take_end",
    ]
    assert rows[3]["basis"] == "settled_field" and rows[3]["bursts"] == 2
    assert [call.args for call in field.sleep.await_args_list] == [(0.065,), (0.05,)]
    assert [a["text"] for a in field.sent] == ["Atl", "as"]
    assert [a["expected"] for a in field.probes] == [""] + ["Atl"] * (1 if fast else 2) + ["Atlas"] * 2
    labels = _check(spans)
    first, second = [i for i, label in enumerate(labels) if label == "typing.send"]
    assert spans[first][1] <= rows[2]["host_ns"] <= spans[first][2]
    gap = labels[first + 1:second]
    assert gap.count("typing.inspect") == 1 + int(not fast)
    assert gap.count("dispatch.scene_after") == int(not fast)
    assert gap.count("dispatch.scene") == 1
    if fast:
        assert gap == ["dispatch.pointer", "typing.pause", "typing.confirm", "dispatch.scene",
                       "typing.inspect", "dispatch.pointer"]
    assert labels[second + 1:] == [
        "typing.confirm", "dispatch.pointer", "dispatch.scene_after", "typing.inspect",
        "typing.settle", "typing.confirm", "typing.inspect", "dispatch.scene", "dispatch.pointer",
    ]
    assert "Atl" not in repr((spans, rows, effect.typing))


@pytest.mark.parametrize("when", ["send", "pause"])
@pytest.mark.parametrize("fault,code", [
    ("focus", "target_unfocused"), ("recipient", "typing_recipient_changed"),
    ("loader", "typing_recipient_changed"), ("block", "typing_block_changed"),
    ("prefix", "typing_prefix_changed"), ("caret", "typing_caret_changed"),
    ("sensitive", "typing_sensitive"), ("scene", "scene_changed"),
    ("pointer", "pointer_moved_idle"), ("revoked", "ownership_revoked"),
    ("pin", "target_changed"), ("tab", "target_changed"),
])
async def test_one_ack_never_authorizes_a_second_send(field, when, fault, code):
    bridge = make_bridge(field, profile="efficient")
    send = field.type_text

    def mutate():
        if fault == "focus":
            field.focused = False
        elif fault == "prefix":
            field.value += "!"
        elif fault == "scene":
            bridge.filmed.covered = True
        elif fault == "pointer":
            bridge.filmed.left = True
        elif fault == "revoked":
            claim.registry.revoke(claim.reservation)
        elif fault == "pin":
            bridge.target_pin["target"] = "other"
        elif fault == "tab":
            bridge.tab_id = "other"
        else:
            field.fault = {"recipient": {"node": 9}, "loader": {"loader": "other"},
                           "block": {"block": 8}, "caret": {"caret": "2"}, "sensitive": "sensitive"}[fault]

    async def insert(**kwargs):
        reply = await send(**kwargs)
        if when == "send":
            mutate()
        return reply

    field.type_text = insert
    if when == "pause":
        field.sleep.side_effect = lambda seconds: mutate()
    async with owned_take() as claim:
        with fast_pacing(), typed_input.typing_cadence("natural"):
            effect = await bridge.act(bridge.last, "type", 1, "Atlas")
    assert [a["text"] for a in field.sent] == ["Atl"]
    assert effect.error_code == code and effect.dispatched is True and effect.delivery == "unknown"
    assert effect.effect == "unverifiable" and effect.typing["outcome"] == "unknown"
    assert not effect.retryable and not exact_bursts(pending(effect)) and bridge._last_typed is None
    assert effect.typing["acknowledged"] == 1 and effect.typing["verified"] == 0
    assert [event["status"] for event in effect.typing["events"]] == ["acknowledged"]


async def test_later_partial_preserves_only_verified_prefix(field):
    bridge = make_bridge(field, profile="efficient")

    def interfere(seconds):
        if len(field.sent) == 2:
            field.value = "edited"

    field.sleep.side_effect = interfere
    async with owned_take():
        with fast_pacing(), typed_input.typing_cadence("natural"):
            effect = await bridge.act(bridge.last, "type", 1, "Atlas chart")
    assert effect.effect == effect.typing["outcome"] == "partial" and effect.error_code == "typing_prefix_changed"
    assert not effect.retryable and not exact_bursts(pending(effect))
    assert effect.typing["acknowledged"] == len(field.sent) == 2 and effect.typing["verified"] == 1
    assert [e["status"] for e in effect.typing["events"]] == ["verified", "acknowledged"]


@pytest.mark.parametrize("failure", ["lost", "missing", "refused"])
async def test_no_pause_or_replay_without_ack(field, failure):
    bridge = make_bridge(field, profile="efficient")

    async def send(**kwargs):
        field.sent.append(kwargs)
        if failure == "lost":
            raise OSError(kwargs["text"])
        if failure == "missing":
            return BrowserReply(None, kwargs["text"], False)
        return refused("ownership_revoked")

    field.type_text = send
    async with owned_take():
        with fast_pacing(), typed_input.typing_cadence("natural"):
            effect = await bridge.act(bridge.last, "type", 1, "Atlas")
    assert len(field.sent) == 1 and not effect.retryable and not exact_bursts(pending(effect))
    assert not effect.typing["acknowledged"] and "Atl" not in repr(effect)
    field.sleep.assert_not_awaited()
    if failure == "refused":
        assert effect.typing["outcome"] == effect.delivery == "not_sent" and not effect.dispatched
    else:
        assert effect.error_code == "typing_delivery_unknown" and effect.delivery == "unknown"


@pytest.mark.parametrize("kind", ["text", "contenteditable", "plaintext-only"])
async def test_later_guard_and_settle(field, kind):
    field.kind = kind
    bridge = make_bridge(field, value="🦓", profile="efficient")
    field.value = "🦓"

    def settle(seconds):
        if seconds == 0.05:
            field.value += "!"

    field.sleep.side_effect = settle
    async with owned_take():
        with fast_pacing(), typed_input.typing_cadence("natural"):
            effect = await bridge.act(bridge.last, "append", 1, "Atlas chart")
    n = effect.typing["planned"]
    assert n > 2 and len(field.sent) == effect.typing["verified"] == n
    assert len(field.probes) == (n + 2 if kind == "text" else 2 * n + 1)
    assert effect.error_code == "typing_prefix_changed" and effect.effect == "unverifiable"
    assert not effect.retryable and not effect.typing["exact"]


@pytest.mark.parametrize("role,secret", [("password", False), ("textbox", True)])
async def test_private_has_no_pacing_or_text_in_evidence(field, role, secret):
    bridge = make_bridge(field, profile="efficient", role=role)
    with fast_pacing(), typed_input.typing_cadence("natural"), action_timing.collect() as spans:
        effect = await bridge.act(bridge.last, "type", 1, "private string", secret=secret)
    assert [a["text"] for a in field.sent] == ["private string"] and not field.probes
    assert not hasattr(effect, "typing") and "private string" not in repr((spans, effect))
    assert not any(label.startswith("typing.") for label in _check(spans))
    field.sleep.assert_not_awaited()


@pytest.mark.parametrize("fast,moving,covered", [
    (False, False, False), (True, False, False), (True, False, True), (True, True, True),
])
async def test_approach_never_posts_without_scene(field, tmp_path, monkeypatch, fast, moving, covered):
    bridge = make_bridge(field, profile="efficient")
    state = session.SessionState(str(tmp_path), "Scratch", 42, 7, "demo", mode="browser",
                                 filmed=bridge.filmed.to_record(), browser_target=PIN)
    # Motion within the continuity tolerance can invalidate a previous stationary sample.
    here = (POINT[0] + 1.5, POINT[1]) if moving else POINT
    poster = SimpleNamespace(location=lambda: here)
    monkeypatch.setattr(drag, "default_poster", lambda: poster)
    monkeypatch.setattr(drag, "play_move", lambda *a, **kw: pytest.fail("unexpected movement"))
    scenes = []

    def scene(film, url, point, **kw):
        scenes.append((point, kw.get("delivered", False)))
        return "changed" if covered else None

    async with owned_take():
        with (fast_pacing() if fast else nullcontext()), action_timing.collect() as spans:
            session._attach_filmed(state, bridge)
            bridge.filmed.last_pointer = POINT
            bridge.scene = scene
            effect = await bridge.act(bridge.last, "type", 1, "abc")
    if covered:
        assert effect.error_code == "scene_changed" and not field.sent
        assert scenes == [(None if moving else POINT, False)]
        assert len(bridge.filmed.gestures) == int(not moving)
    else:
        assert exact_bursts(pending(effect))
        assert scenes == ([] if fast else [(None, False)]) + [(POINT, False), (POINT, True), (POINT, False)]
        assert bridge.filmed.gestures[0]["samples"] == 0
        labels = _check(spans)
        assert labels.count("dispatch.locate") == 2
        assert labels[labels.index("dispatch.motion"):labels.index("typing.send")] == [
            "dispatch.motion", "dispatch.pointer", "dispatch.locate", "dispatch.scene",
            "dispatch.pointer", "typing.inspect", "dispatch.pointer",
        ]


@pytest.mark.parametrize("fast", [True, False])
@pytest.mark.parametrize("fault", ["none", "covered", "focus", "both", "unlocated"])
async def test_preflight_full_point_check_and_refusal_priority(field, monkeypatch, fast, fault):
    bridge = make_bridge(field, profile="efficient")
    state = SimpleNamespace(mode="browser", browser_target=PIN)
    nm = bridge.last
    monkeypatch.setattr(preflight, "_has_reservation", lambda state: True)
    monkeypatch.setattr(preflight, "_read_pointer", lambda: POINT)
    field.focused = fault not in ("focus", "both")
    if fault == "unlocated":
        bridge._locate = AsyncMock(return_value=(None, "gone", {}))
    bridge.filmed.covered = fault in ("covered", "both")
    bridge._scene = AsyncMock(wraps=bridge._scene)
    with fast_pacing() if fast else nullcontext():
        check = preflight._film(state, bridge, nm, SimpleNamespace(op="type"), nm.menu.candidate(1))
        if fault == "none":
            await check
        else:
            with pytest.raises((preflight.Issue, FilmedRefusal)) as exc:
                await check
            assert exc.value.code == {"focus": "target_unfocused", "unlocated": "target_unlocated"}.get(
                fault, "scene_changed")
    calls = [c.args for c in bridge._scene.await_args_list]
    if fault == "none":
        assert calls == ([(URL, POINT)] if fast else [(URL,), (URL, POINT)])
    else:
        assert calls == ([(URL, POINT)] if fast and fault == "covered" else [(URL,)])


def test_scope_retired_even_in_copied_worker_context(monkeypatch):
    from jevdual import cli

    seen = []

    def main(args):
        seen.append((fast_pacing_enabled(), contextvars.copy_context()))
        print("{}")
        return 0

    monkeypatch.setattr(cli, "main", main)
    _warm_worker.invoke("look", [], fast=True)
    _warm_worker.invoke("look", [])
    assert [active for active, _ in seen] == [True, False]
    assert not any(context.run(fast_pacing_enabled) for _, context in seen)


@pytest.mark.parametrize("fast,proof,explicit", [
    (True, True, False), (True, False, False), (False, True, False), (True, True, True),
])
def test_only_proven_focus_skips_reading_delay(tmp_path, monkeypatch, fast, proof, explicit):
    if proof:
        monkeypatch.setattr(test_film_journey, "Visit", FocusVisit)
    world = test_film_journey.rehearsal_visit(tmp_path, monkeypatch)
    delays, preflights = [], []
    sleep, invoke = asyncio.sleep, world.invoke

    def timed(env, command, args):
        if command == "do" and explicit and args[args.index("--condition") + 1] == "focused":
            args = [*args[:-2], "--hold-ms", "375", *args[-2:]]
        with action_timing.collect() as spans:
            result = invoke(env, command, args)
        if command == "preflight" or (command == "do" and args[0] != "type"):
            summary = phase_evidence.summarize({"command": command, "started_ns": spans[0][1],
                                                "ended_ns": spans[-1][2], "phases": spans})
            assert sum(summary.values()) == spans[-1][2] - spans[0][1]
        if command == "preflight":
            preflights.append(_check(spans).count("preflight.scene"))
        if command == "do":
            [(_, start, end)] = [row for row in spans if row[0] == "hold"]
            wait = result[1]["data"]["wait"]
            assert start <= wait["hold_start_ns"] < wait["hold_end_ns"] <= end
        return result

    monkeypatch.setattr(world, "invoke", timed)

    async def measure(seconds):
        delays.append(seconds)
        await sleep(seconds)

    monkeypatch.setattr(target_wait, "asyncio", SimpleNamespace(sleep=measure, timeout=asyncio.timeout))
    with fast_pacing() if fast else nullcontext():
        world.run(profile="efficient")
    holds = [0.2] * 8 + [0.5]
    if explicit:
        holds[4] = holds[6] = 0.375
    elif fast and proof:
        del holds[6], holds[4]
    assert delays == holds
    assert len(preflights) == 11 and sum(preflights) == (11 if fast else 20)
    rows = [json.loads(line) for line in (world.root / "session" / take_events.NAME).read_text().splitlines()]
    assert len([r for r in rows if r["what"] == "held" and r["host_ns"] >= r["hold_start_ns"]]) == 9
    assert sum(bool(step.get("focus_transition")) for step in world.report["journey_steps"]) == 2 * proof
