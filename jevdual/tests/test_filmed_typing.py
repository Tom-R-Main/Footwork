"""Composition of the profiled route with the browser bridge, holder, and ownership boundary."""

from __future__ import annotations

import asyncio
import json
import os
from dataclasses import asdict, replace

import pytest
from jevdual import browser_session_holder as holder
from jevdual import browser_target, typed_input
from jevdual.effectors import typed_input as probe
from jevdual.effectors.base import BrowserRefusal, BrowserReply

from tests.fixtures.typed_input import PIN, POINT, URL, ack, located, make_bridge, owned_take

IDENTITY = {"frame": "f", "loader": "l", "kind": "textarea", "node": 3, "block": 3, "previous": 3, "caret": "0"}
TEXT = "zebra🦓 orchard, unusual\n  é 🌧️ "


class Operations:
    def __init__(self):
        self.sent = []
        self.probes = []
        self.fail_at = None
        self.stop = None
        self.value = ""
        self.focused = True

    async def locate(self, *, point, **args):
        return located(point, focused=self.focused)

    async def inspect_typing(self, **args):
        self.probes.append(args)
        assert args["filmed_point"] == POINT and args["expected"] == self.value
        if self.fail_at == len(self.probes):
            return self.stop()
        return BrowserReply("ok", "", False, {"identity": IDENTITY}, dispatched=False)

    async def type_text(self, **args):
        self.sent.append(args)
        self.value += args["text"]
        return ack(args["text"])


@pytest.fixture
def ops(monkeypatch):
    monkeypatch.setattr(browser_target, "_catalog", lambda pid: (
        {k: v for k, v in PIN.items() if k != "target"}, [{"id": PIN["target"], "url": URL}]))
    monkeypatch.setattr(typed_input, "asyncio", type("Fast", (), {
        "sleep": staticmethod(lambda seconds: asyncio.sleep(0)), "CancelledError": asyncio.CancelledError,
    }))
    return Operations()


@pytest.mark.parametrize("profile", sorted(typed_input.PROFILES))
@pytest.mark.parametrize("initial", ["", "preexisting"])
async def test_focused_field_is_guarded_for_every_burst_without_replacement(ops, profile, initial):
    bridge = make_bridge(ops, profile=profile, value=initial)
    ops.value = initial
    plan = typed_input.plan_typing(TEXT, profile)
    async with owned_take():
        eff = await bridge.act(bridge.last, "append" if initial else "type", 1, TEXT)
    assert eff.effect == "confirmed" and eff.dispatched and eff.typing["exact"] is True
    assert eff.typing["verified"] == eff.typing["acknowledged"] == len(plan)
    assert ops.value == initial + TEXT
    assert [a["text"] for a in ops.sent] == [b.text for b in plan]
    assert len(ops.probes) == 2 * len(plan) + 1 and ops.probes[-1]["expected"] == initial + TEXT
    assert all(a == {"target_id": "cuatarget", "tab_id": "tab", "ref": "snap:1",
                     "text": burst.text, "replace": False, "filmed_point": POINT}
               for a, burst in zip(ops.sent, plan, strict=True))
    assert len(bridge.filmed.gestures) == 1 and bridge.last is None
    assert all(e["status"] == "verified" and e["end_ns"] >= e["start_ns"] for e in eff.typing["events"])
    assert "zebra" not in json.dumps(asdict(eff)) and "orchard" not in repr(eff)


@pytest.mark.parametrize("profile,role,secret", [
    ("legacy", "textbox", False), ("unnamed", "textbox", False),
    ("natural", "textbox", True), ("precise", "password", False),
])
async def test_plain_paths_do_not_plan_or_inspect(ops, monkeypatch, profile, role, secret):
    bridge = make_bridge(ops, profile=profile, role=role)
    monkeypatch.setattr(typed_input, "plan_typing", lambda *a: pytest.fail("unexpected paced plan"))
    await bridge.act(bridge.last, "type", 1, TEXT, secret=secret)
    assert not ops.probes and [a["text"] for a in ops.sent] == [TEXT]


@pytest.mark.parametrize("case", ["missing_claim", "no_pin", "unfocused", "held", "clipped", "long",
                                  "empty", "crlf", "wrong_backend", "no_reader", "sensitive", "posture"])
async def test_stops_before_the_first_insertion(ops, case):
    bridge = make_bridge(ops, value={"held": "held", "clipped": "x" * 201}.get(case, ""),
                         backend=4 if case == "wrong_backend" else None)
    if case == "no_pin":
        bridge.target_pin = {}
    if case == "unfocused":
        ops.focused = False
    if case == "posture":
        bridge.policy.mode = "background_only"
    if case == "no_reader":
        ops.inspect_typing = None
    if case == "sensitive":
        ops.fail_at, ops.stop = 1, lambda: probe.refused("typing_sensitive")
    value = {"long": "a" * 8193, "empty": "", "crlf": "a\r\nb"}.get(case, TEXT)
    if case == "missing_claim":
        eff = await bridge.act(bridge.last, "type", 1, value)
    else:
        async with owned_take():
            eff = await bridge.act(bridge.last, "append" if case == "clipped" else "type", 1, value)
    assert not ops.sent and eff.dispatched is False and eff.effect == "refused"
    assert bridge.last is None


@pytest.mark.parametrize("field,new", [
    ("node", 8), ("frame", "changed"), ("loader", "new"), ("kind", "text"),
    ("block", 5), ("previous", 9), ("node", True), ("loader", ""), ("caret", "1.0"), ("caret", "invalid"),
])
async def test_mutated_or_unproven_identity_after_pause_stops_continuation(ops, field, new):
    bridge = make_bridge(ops)
    ops.fail_at = 3
    ops.stop = lambda: BrowserReply("ok", "", False, {"identity": {**IDENTITY, field: new}})
    async with owned_take():
        eff = await bridge.act(bridge.last, "type", 1, TEXT)
    assert len(ops.sent) == 1 and eff.dispatched and not eff.typing["exact"]
    assert eff.effect == "partial" and eff.retryable is False and eff.delivery == "unknown"


@pytest.mark.parametrize("code", ["target_unfocused", "typing_caret_changed", "typing_prefix_changed",
                                  "typing_block_changed", "browser_second_client", "target_changed"])
@pytest.mark.parametrize("when", [2, 3])
async def test_failed_readback_or_guard_never_resumes(ops, when, code):
    bridge = make_bridge(ops)
    ops.fail_at, ops.stop = when, lambda: probe.refused(code)
    async with owned_take():
        eff = await bridge.act(bridge.last, "type", 1, TEXT)
    assert len(ops.sent) == 1 and eff.dispatched is True and eff.delivery == "unknown"
    assert eff.effect == ("partial" if when == 3 else "unverifiable")
    assert eff.typing["acknowledged"] == 1 and eff.typing["verified"] == when - 2
    assert bridge._last_typed is None and not eff.retryable


@pytest.mark.parametrize("fault", ["lost", "unknown", "missing", "short", "partial", "bad_count",
                                    "not_sent", "ambiguous_refusal", "unknown_mode", "wrong_status"])
async def test_no_replay_after_ambiguous_delivery_and_no_raw_diagnostics(ops, fault):
    bridge = make_bridge(ops)
    original = ops.type_text

    async def inject(**args):
        reply = await original(**args)
        if fault == "lost":
            raise RuntimeError("zebra truncated " + TEXT)
        if fault == "unknown":
            return holder.unknown_reply("type_text", TEXT)
        if fault == "not_sent":
            return probe.refused("ownership_revoked")
        if fault == "ambiguous_refusal":
            return BrowserReply("refused", TEXT, True, refusal=BrowserRefusal("zebra", TEXT))
        if fault == "missing":
            return BrowserReply(None, TEXT, False)
        if fault == "partial":
            return replace(reply, effect="partial")
        if fault == "wrong_status":
            return replace(reply, status="refused")
        detail = dict(reply.payload["delivery"])
        if fault == "short":
            detail["delivered_count"] -= 1
        if fault == "bad_count":
            detail["delivered_count"] = True
        if fault == "unknown_mode":
            detail["mode"] = "unknown"
        return replace(reply, payload={"delivery": detail})

    ops.type_text = inject
    async with owned_take():
        eff = await bridge.act(bridge.last, "type", 1, TEXT)
    assert len(ops.sent) == 1 and bridge.last is None
    assert eff.dispatched is (fault != "not_sent") and not eff.retryable
    assert eff.effect == ("refused" if fault == "not_sent" else "unverifiable")
    assert "zebra" not in json.dumps(asdict(eff)) and "orchard" not in repr(eff)


@pytest.mark.parametrize("fault", ["scene", "pointer", "pin", "tab", "reservation", "take", "target"])
async def test_interruption_while_waiting_stops_even_if_the_prefix_was_exact(ops, monkeypatch, fault):
    bridge = make_bridge(ops)
    async with owned_take() as claim:
        async def interrupt(seconds):
            if fault == "scene":
                bridge.filmed.covered = True
            elif fault == "pointer":
                bridge.filmed.left = True
            elif fault == "pin":
                bridge.target_pin["target"] = "replaced"
            elif fault == "tab":
                bridge.tab_id = "other"
            elif fault == "take":
                bridge.filmed.end_take("interrupted")
            elif fault == "target":
                bridge.last = None
            else:
                claim.registry.revoke(claim.reservation)

        monkeypatch.setattr(typed_input.asyncio, "sleep", interrupt)
        eff = await bridge.act(bridge.last, "type", 1, TEXT)
    assert len(ops.sent) == 1 and eff.effect == "partial" and eff.typing["verified"] == 1
    assert not eff.retryable and eff.dispatched


async def test_cancellation_propagates_and_invalidates_the_snapshot(ops):
    bridge = make_bridge(ops)

    async def cancel(**args):
        ops.sent.append(args)
        raise asyncio.CancelledError

    ops.type_text = cancel
    async with owned_take():
        with pytest.raises(asyncio.CancelledError):
            await bridge.act(bridge.last, "type", 1, TEXT)
    assert len(ops.sent) == 1 and bridge.last is None and bridge.filmed.take_ended == "typing_interrupted"
    assert bridge.interrupted_typing["outcome"] == "unknown" and not bridge.interrupted_typing["exact"]
    assert bridge.interrupted_typing["events"][0]["end_ns"] > 0
    assert "zebra" not in json.dumps(bridge.interrupted_typing)


async def test_settled_read_can_disprove_the_last_acknowledged_burst(ops):
    bridge = make_bridge(ops)
    ops.fail_at, ops.stop = 3, lambda: probe.refused("typing_prefix_changed")
    async with owned_take():
        eff = await bridge.act(bridge.last, "type", 1, "a")
    assert eff.effect == "unverifiable" and eff.delivery == "unknown" and not eff.typing["exact"]
    assert eff.typing["verified"] == 1 and len(ops.sent) == 1


async def test_holder_checks_ownership_pin_clients_and_exact_method_shape(ops, monkeypatch):
    clients = [{"pid": os.getpid(), "command": "fixture"}]
    server = holder.Holder(driver=None, operations=holder.PrepareOnce(ops), idle_s=10,
                           identity={"nonce": "n", "chrome_pid": 42, "chrome_incarnation": "1.0",
                                     "port": 9333, "window_id": 7}, clients=lambda: clients)
    args = {"target_id": "cuatarget", "tab_id": "tab", "ref": "snap:1", "pin": PIN,
            "url": URL, "filmed_point": POINT, "expected": "", "units": 5, "multiline": False, "preserve": False}
    request = {"nonce": "n", "method": "inspect_typing", "args": args}
    seen = []

    async def inspect(inner, **kw):
        seen.append(kw)
        return BrowserReply("ok", "", False, {"identity": IDENTITY})

    monkeypatch.setattr(probe, "inspect_typing", inspect)

    async def refused(req):
        response = await server.handle(req)
        return holder.reply_from_wire(response["reply"]).refusal.code

    assert await refused(request) == "typing_ownership_required"
    async with owned_take() as claim:
        request["claim"] = holder.current_claim()
        assert (await server.handle(request))["reply"]["payload"]["identity"] == IDENTITY
        extra = {**args, "expression": "not permitted"}
        assert (await server.handle({**request, "args": extra}))["code"] == "holder_request_invalid"
        for key in ("pid", "incarnation", "port"):
            wrong = {**args, "pin": {**PIN, key: 55}}
            assert await refused({**request, "args": wrong}) == "target_changed"
        clients.append({"pid": 999999, "command": "other"})
        assert await refused(request) == "browser_second_client"
        clients.pop()
        claim.registry.revoke(claim.reservation)
        assert await refused(request) == "ownership_revoked"
    assert len(seen) == 1 and not ops.sent


@pytest.mark.parametrize("mode", ["exception", "refusal", "success"])
async def test_private_insertion_never_retains_a_partial_secret_or_driver_advice(ops, mode, monkeypatch):
    bridge = make_bridge(ops)
    fragment = "PRIVATE-fragment"
    value = fragment + "-trailing-secret"

    async def insert(**kwargs):
        ops.sent.append(kwargs)
        if mode == "exception":
            raise RuntimeError(fragment)
        reply = ack(value)
        if mode == "refusal":
            reply = replace(reply, status="refused", refusal=BrowserRefusal(fragment, fragment))
        return replace(reply, text=fragment, evidence=(fragment,), hint=fragment,
                       escalation={"detail": fragment}, next_call={"argument": fragment})

    ops.type_text = insert
    monkeypatch.setattr(typed_input, "plan_typing", lambda *a: pytest.fail("secret reached planner"))
    eff = await bridge.act(bridge.last, "type", 1, value, secret=True)
    assert [a["text"] for a in ops.sent] == [value] and not ops.probes
    assert bridge._last_typed is None and bridge.last is None
    assert not hasattr(eff, "typing") and fragment not in json.dumps(asdict(eff))
    if mode != "success":
        assert eff.dispatched and eff.delivery == "unknown" and eff.retryable is False


async def test_original_page_pin_missing_before_approach_is_a_no_send(ops, monkeypatch):
    bridge = make_bridge(ops)
    monkeypatch.setattr(browser_target, "_catalog", lambda pid: (
        {k: v for k, v in PIN.items() if k != "target"}, [{"id": "replacement", "url": URL}]))
    async with owned_take():
        eff = await bridge.act(bridge.last, "type", 1, TEXT)
    assert eff.effect == "refused" and eff.dispatched is False
    assert not bridge.filmed.gestures and not ops.sent and not ops.probes


async def test_unheld_cua_reader_requires_the_owning_command_and_no_other_client(monkeypatch):
    from jevdual.effectors.cua import CuaBrowserOperations

    adapter = CuaBrowserOperations(None, session="fixture")
    seen = []

    async def read(inner, **args):
        seen.append(inner)
        return BrowserReply("ok", "", False)

    monkeypatch.setattr(probe, "inspect_typing", read)
    clients = [{"pid": os.getpid(), "command": "fixture"}]
    monkeypatch.setattr(holder, "devtools_clients", lambda port: clients)
    assert (await adapter.inspect_typing()).refusal.code == "typing_ownership_required"
    async with owned_take() as claim:
        assert (await adapter.inspect_typing()).status == "ok"
        clients.append({"pid": -1, "command": "foreign"})
        assert (await adapter.inspect_typing()).refusal.code == "browser_second_client"
        clients.pop()
        claim.registry.revoke(claim.reservation)
        assert (await adapter.inspect_typing()).refusal.code == "ownership_revoked"
    assert seen == [adapter]


@pytest.mark.parametrize("endpoint", ["ws://example.invalid/devtools/browser/abc", "ws://127.0.0.1:9334/devtools/browser/abc",
                                      "ws://127.0.0.1:9333/devtools/browser/abc?query=1",
                                      "ws://127.0.0.1:9333/devtools/page/foo",
                                      "ws://user@127.0.0.1:9333/devtools/browser/abc"])
def test_browser_discovery_cannot_redirect_or_supply_another_authority(monkeypatch, endpoint):
    class Connection:
        def __init__(self, host, port, timeout):
            assert host == "127.0.0.1" and port == 9333 and timeout < 5

        def request(self, method, path):
            assert (method, path) == ("GET", "/json/version")

        def getresponse(self):
            return self

        status = 200

        def read(self, size):
            return json.dumps({"webSocketDebuggerUrl": endpoint}).encode()

        def close(self):
            pass

    monkeypatch.setattr(probe, "HTTPConnection", Connection)
    with pytest.raises(ValueError):
        probe._browser_url(9333)


async def test_wrong_browser_process_is_rejected_before_attaching_to_the_tab():
    class Endpoint:
        async def send(self, method, **kwargs):
            assert method == "SystemInfo.getProcessInfo"
            return {"processInfo": [{"type": "browser", "id": 999999}]}

    assert (await probe._read(Endpoint(), PIN, [])).refusal.code == "target_changed"


async def test_cancel_during_pause_preserves_only_verified_prefix_counts(ops, monkeypatch):
    bridge = make_bridge(ops)

    async def stop(seconds):
        raise asyncio.CancelledError

    monkeypatch.setattr(typed_input.asyncio, "sleep", stop)
    async with owned_take():
        with pytest.raises(asyncio.CancelledError):
            await bridge.act(bridge.last, "type", 1, TEXT)
    assert len(ops.sent) == 1 and bridge.interrupted_typing["verified"] == 1
    assert bridge.interrupted_typing["outcome"] == "partial" and not bridge.interrupted_typing["exact"]
    assert bridge.filmed.take_ended == "typing_interrupted" and bridge.last is None


async def test_confirmed_no_send_after_an_earlier_burst_stays_partial(ops):
    bridge = make_bridge(ops)
    original = ops.type_text

    async def revoke(**args):
        if ops.sent:
            return probe.refused("ownership_revoked")
        return await original(**args)

    ops.type_text = revoke
    async with owned_take():
        eff = await bridge.act(bridge.last, "type", 1, TEXT)
    assert eff.dispatched and eff.effect == "partial" and eff.delivery == "unknown"
    assert len(ops.sent) == 1 and [e["status"] for e in eff.typing["events"]] == ["verified", "not_sent"]
    assert not eff.retryable and eff.typing["reason"] == "ownership_revoked"
