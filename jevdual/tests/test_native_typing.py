"""Native profiled typing against simulated AX objects, with no desktop input."""

from __future__ import annotations

import asyncio
import dataclasses
import json
import sys
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from jevdual import coordination, native, native_typing
from jevdual.posture import ExecutionPolicy
from jevdual.typed_input import PROFILES, plan_typing

from tests.test_posture import Activity, FakeDriver, doc_snapshot

TEXT = "Orchard 茶 👨‍👩‍👦, e\u0301!\n\n  finish  "
PRIVATE = "SyntheticOnlyFragment"


class Film:
    window = (0, 0, 700, 500)
    profile = "natural"
    take_ended = None
    type_delay_ms = 50

    def __init__(self):
        self.gestures = []

    def check(self):
        from jevdual.filmed import FilmedRefusal

        if self.take_ended:
            raise FilmedRefusal("take_ended", PRIVATE)

    def end_take(self, reason):
        self.take_ended = reason

    async def approach(self, frame, label):
        self.gestures.append({"posted": 1})
        self.here = (frame[0] + frame[2] / 2, frame[1] + frame[3] / 2)

    async def pointer(self):
        return self.here

    async def held(self, point):
        self._hold(point)

    def _hold(self, point):
        self.check()
        assert point == self.here


class Field:
    def __init__(self, value, frame, role):
        self.value = value
        self.frame = frame
        self.role = role
        self.starts = []
        self.sent = []
        self.caret = (len(value.encode("utf-16-le")) // 2, 0)
        self.selected = ""
        self.focused = self.writable = self.enabled = True
        self.protected = False
        self.subrole = None

    def insert(self, name, text):
        assert name == "AXSelectedText"
        assert self.selected == "" and self.focused and self.writable and not self.protected
        assert self.caret == (len(self.value.encode("utf-16-le")) // 2, 0)
        self.starts.append(self.caret)
        self.sent.append(text)
        self.value += text
        self.caret = (len(self.value.encode("utf-16-le")) // 2, 0)
        return 0


class AX:
    window = object()
    document = None
    incarnation = 1
    covered = False
    main = True
    value_reads = 0

    def __init__(self, field):
        self.field = field

    @staticmethod
    def Frame(*args):
        return tuple(args)

    def resolve(self, pid, window_id, role, frame):
        assert pid == 1 and window_id == 2
        return self.field

    def is_main(self, window):
        return window is self.window and self.main

    def window_element(self, pid, window):
        return self.window

    def document_path(self, pid, window):
        return self.document

    def frame_of(self, obj):
        return Film.window if obj is self.window else obj.frame

    def _system_element(self):
        return self

    def _attr(self, obj, name):
        return {"AXParent": self.window, "AXRole": self.field.role, "AXEnabled": self.field.enabled}[name]

    def _fullscreen_attr(self, obj, name, *, optional=False):
        return {"AXSubrole": obj.subrole, "AXProtectedContent": obj.protected}[name]

    def value(self, obj):
        self.value_reads += 1
        return obj.value

    def focused_element_matches(self, pid, wid, obj):
        return obj is self.field and obj.focused

    @staticmethod
    def same_element(one, two):
        return one is two

    @staticmethod
    def can_insert(obj):
        return obj.writable

    @staticmethod
    def selected_range(obj):
        return obj.caret

    @staticmethod
    def selected_text(obj):
        return obj.selected


@asynccontextmanager
async def reserved():
    db = coordination.Coordinator()
    async with db.claim("typing", ["desktop"]) as claim:
        reservation = db.reserve(claim, ["desktop"])
    async with db.claim("typing", ["desktop"], reservation=reservation) as claim:
        with coordination.activated(claim):
            yield claim


@pytest.fixture
def scene(monkeypatch, mac_native_contract):
    def make(initial="", *, cid=1, profile="natural"):
        snapshot = doc_snapshot(initial)
        menu = native.menu_from_snapshot(snapshot)
        field = Field(initial, menu.frames[cid], menu.ax_roles[cid])
        ax = AX(field)
        driver = FakeDriver(snapshot)
        bridge = native.NativeBridge(driver, 1, 2, ax=ax, live_check=True,
                                     policy=ExecutionPolicy("exclusive_desktop", activity=Activity(fronts=(1,))))
        bridge.filmed = Film()
        bridge.filmed.profile = profile
        bridge.last = menu

        async def observe():
            bridge.last = native.menu_from_snapshot(doc_snapshot(initial, snap="s00000002"))
            return bridge.last

        async def pause(_):
            return None

        def hit(root, x, y, _):
            assert root is ax
            return (0, object() if ax.covered else ax.field)

        # Exercise the real AXSelectedText setter and system hit-test wrappers.
        fake = SimpleNamespace(AXUIElementCopyElementAtPosition=hit,
                               AXUIElementSetAttributeValue=lambda target, name, text: target.insert(name, text))
        monkeypatch.setitem(sys.modules, "ApplicationServices", fake)
        monkeypatch.setattr(native_typing, "sys", SimpleNamespace(platform="darwin"))
        monkeypatch.setattr(native_typing, "_process_start", lambda pid: ax.incarnation)
        monkeypatch.setattr(native_typing, "asyncio", SimpleNamespace(sleep=pause, CancelledError=asyncio.CancelledError))
        monkeypatch.setattr(bridge, "observe", observe)
        return bridge, field

    return make


@pytest.mark.parametrize("profile", sorted(PROFILES))
@pytest.mark.parametrize("initial", ["", "prior", "prior\n"])
async def test_exact_graphemes_native_append_and_monotonic_evidence(scene, profile, initial):
    bridge, field = scene(initial, profile=profile)
    operation = "append" if initial else "type"
    inserted = ("\n" if initial == "prior" else "") + TEXT
    plan = plan_typing(inserted, profile)
    async with reserved():
        effect = await bridge.act(bridge.last, operation, 1, TEXT)
    assert effect.effect == "confirmed" and effect.dispatched, effect.to_record()
    assert effect.delivered_count == len(plan) and effect.delivery_basis == "ax_insert_ack"
    assert field.sent == [burst.text for burst in plan]
    assert field.value == initial + inserted and field.caret == (native_typing._units(field.value), 0)
    assert bridge.last is None and not bridge.driver.calls
    record = effect.typing
    assert record["producer"] == "footwork.native.typed_input" and record["version"] == 1
    assert record["outcome"] == "exact" and record["exact"] is True
    assert record["planned"] == record["acknowledged"] == record["verified"] == len(plan)
    assert record["operation"] == operation and record["target_id"] == 1
    assert record["field"] == "AXTextArea" and record["profile"] == profile
    assert len(bridge.filmed.gestures) == 1
    times = []
    for i, (event, burst) in enumerate(zip(record["events"], plan, strict=True)):
        assert set(event) == {"index", "start_ns", "end_ns", "pause_ms", "boundary", "status"}
        assert event["index"] == i and event["pause_ms"] == burst.pause_ms
        assert event["boundary"] == burst.boundary and event["status"] == "verified"
        times += [event["start_ns"], event["end_ns"]]
    assert times == sorted(times)
    assert "Orchard" not in json.dumps(effect.to_record(), allow_nan=False)
    assert "prior" not in repr(effect) and "finish" not in repr(effect)


async def test_single_line_field_and_utf16_caret(scene):
    bridge, field = scene(cid=2, profile="precise")
    async with reserved():
        effect = await bridge.act(bridge.last, "type", 2, "👩‍💻a")
    assert effect.typing["outcome"] == "exact"
    assert field.starts == [(0, 0), (5, 0)]
    assert field.sent == ["👩‍💻", "a"]


@pytest.mark.parametrize("unsafe", [
    "secret", "secure", "masked", "subrole", "protected", "caret", "selection", "selected_text", "disabled",
    "unwritable", "focus", "value", "web", "frontmost", "covered", "window", "moved", "missing_reservation",
    "single_line", "nul", "cr", "empty", "length", "bursts", "replace", "truncated", "platform", "ended", "locked",
])
async def test_unsafe_field_never_plans_or_inserts_before_qualification(scene, monkeypatch, unsafe):
    cid = 2 if unsafe == "single_line" else 1
    initial = {"masked": "●●●", "replace": "kept"}.get(unsafe, "")
    bridge, field = scene(initial, cid=cid)
    ax = bridge.ax
    text = {"single_line": "no\n", "nul": "a\x00b", "empty": "", "cr": "a\r\nb",
            "length": "🙂" * 4097, "bursts": "a " * 1026}.get(unsafe, PRIVATE)
    if unsafe == "secure":
        bridge.last.ax_roles[cid] = "AXSecureTextField"
    if unsafe == "subrole":
        field.subrole = "AXSecureTextField"
    if unsafe == "protected":
        field.protected = True
    if unsafe == "caret":
        field.caret = (1, 0)
    if unsafe == "selection":
        field.caret = (0, 1)
    if unsafe == "selected_text":
        field.selected = PRIVATE
    if unsafe == "disabled":
        field.enabled = False
    if unsafe == "unwritable":
        field.writable = False
    if unsafe == "focus":
        field.focused = False
    if unsafe == "frontmost":
        bridge.policy.activity.fronts = [6]
    if unsafe == "value":
        field.value = PRIVATE
    if unsafe == "web":
        bridge.last = dataclasses.replace(bridge.last, web=frozenset({cid}))
    if unsafe == "covered":
        ax.covered = True
    if unsafe == "window":
        ax.main = False
    if unsafe == "moved":
        field.frame = (10, 11, 10, 5)
    if unsafe == "truncated":
        bridge.last = dataclasses.replace(bridge.last, truncated=True)
    if unsafe == "platform":
        monkeypatch.setattr(native_typing, "sys", SimpleNamespace(platform="linux"))
    if unsafe == "ended":
        bridge.filmed.end_take("cancelled")
    if unsafe == "locked":
        bridge.policy.activity.screen_locked = lambda: True
    if unsafe not in ("bursts",):
        monkeypatch.setattr(native_typing, "plan_typing", lambda *_: pytest.fail("planned unsafe input"))
    if unsafe == "missing_reservation":
        effect = await bridge.act(bridge.last, "type", cid, text)
    else:
        async with reserved():
            effect = await bridge.act(bridge.last, "type", cid, text, secret=unsafe == "secret")
    assert not effect.dispatched and effect.effect == "refused"
    assert not bridge.driver.calls and not field.sent and not bridge.filmed.gestures
    assert PRIVATE not in repr(effect)
    if unsafe in ("secret", "secure", "subrole", "protected", "masked"):
        assert effect.error_code == "typing_sensitive" and not ax.value_reads
    if effect.typing:
        assert effect.typing["outcome"] == "not_sent" and not effect.typing["events"]


@pytest.mark.parametrize("change", [
    "caret", "focus", "field", "process", "window", "frame", "prefix", "document", "resource", "ownership",
])
async def test_between_bursts_drift_is_partial_without_a_second_send(scene, monkeypatch, change):
    bridge, field = scene("old")
    ax = bridge.ax
    ax.document = "/tmp/scratch"
    valid = True
    proof = native.AppendPrecondition("old", field.role, field.frame, ax.document, lambda: valid)

    async def pause(_):
        nonlocal valid
        if change == "caret":
            field.caret = (0, 0)
        elif change == "focus":
            field.focused = False
        elif change == "field":
            ax.field = Field(field.value, field.frame, field.role)
        elif change == "process":
            ax.incarnation += 1
        elif change == "window":
            ax.window = object()
        elif change == "frame":
            field.frame = (100, 100, 100, 100)
        elif change == "prefix":
            field.value = field.value.rstrip()
        elif change == "document":
            ax.document = "/tmp/different"
        elif change == "resource":
            valid = False
        else:
            claim.registry.revoke(claim.reservation)

    monkeypatch.setattr(native_typing.asyncio, "sleep", pause)
    async with reserved() as claim:
        effect = await bridge.act(bridge.last, "append", 1, PRIVATE, append_precondition=proof)
    assert field.sent == ["\n"] and not bridge.driver.calls
    assert effect.effect == "partial" and effect.dispatched and effect.delivered_count == 1
    assert effect.typing["verified"] == effect.typing["acknowledged"] == 1
    assert effect.typing["outcome"] == "partial" and PRIVATE not in repr(effect)
    assert bridge.last is None


@pytest.mark.parametrize("change", ["lost_ack", "transform", "partial_ack", "late", "error"])
async def test_unverified_writes_never_replay_or_leak_driver_text(scene, monkeypatch, change):
    bridge, field = scene()
    insert = field.insert

    def fail(name, text):
        insert(name, text)
        if change == "lost_ack":
            raise RuntimeError(PRIVATE)
        if change == "transform":
            field.value = "changed"
        if change == "partial_ack":
            return -25205
        if change == "error":
            field.focused = False
        return 0

    async def settle(_):
        field.value = "changed late"

    monkeypatch.setattr(field, "insert", fail)
    monkeypatch.setattr(native_typing.asyncio, "sleep", settle)
    async with reserved():
        effect = await bridge.act(bridge.last, "type", 1, "abc")
    assert effect.dispatched and effect.effect == "unverifiable"
    assert not effect.typing["exact"] and effect.typing["outcome"] == "unknown"
    assert field.sent == ["abc"] and not bridge.driver.calls
    assert PRIVATE not in repr(effect)
    assert effect.typing["verified"] == int(change == "late")
    assert effect.typing["acknowledged"] == int(change not in ("lost_ack", "partial_ack"))


@pytest.mark.parametrize("when", ["approach", "pause", "send"])
async def test_cancellation_keeps_only_sanitized_progress_and_ends_active_take(scene, monkeypatch, when):
    bridge, field = scene()

    async def cancel(*_args):
        raise asyncio.CancelledError

    def cancelled_insert(*_args):
        field.sent.append("attempted")
        raise asyncio.CancelledError

    if when == "approach":
        monkeypatch.setattr(bridge.filmed, "approach", cancel)
    elif when == "pause":
        monkeypatch.setattr(native_typing.asyncio, "sleep", cancel)
    else:
        monkeypatch.setattr(field, "insert", cancelled_insert)
    async with reserved():
        with pytest.raises(asyncio.CancelledError):
            await bridge.act(bridge.last, "type", 1, PRIVATE)
    record = bridge.interrupted_typing
    assert record["outcome"] == {"approach": "not_sent", "pause": "partial", "send": "unknown"}[when]
    assert record["verified"] == int(when == "pause")
    assert bool(bridge.filmed.take_ended) == (when != "approach")
    assert len(field.sent) == int(when != "approach")
    assert PRIVATE not in json.dumps(record) and bridge.last is None


async def test_anchor_change_after_pointer_travel_stops_before_input(scene, monkeypatch):
    bridge, field = scene()
    approach = bridge.filmed.approach

    async def move(*args):
        await approach(*args)
        field.focused = False

    monkeypatch.setattr(bridge.filmed, "approach", move)
    async with reserved():
        effect = await bridge.act(bridge.last, "type", 1, TEXT)
    assert effect.error_code == "target_unfocused" and effect.dispatched is False
    assert "pointer_moved" in effect.evidence
    assert not field.sent and not bridge.driver.calls


async def test_legacy_native_type_stays_on_its_original_one_call_route(scene, monkeypatch):
    bridge, field = scene(profile="legacy")
    monkeypatch.setattr(native_typing, "plan_typing", lambda *_: pytest.fail("legacy planned"))
    monkeypatch.setattr(native, "sys", SimpleNamespace(platform="darwin"))
    effect = await bridge.act(bridge.last, "type", 1, "ordinary")
    assert bridge.driver.names() == ["set_value"]
    assert effect.typing is None and "typing" not in effect.to_record()
    assert not field.sent


@pytest.mark.parametrize("operation,initial", [("type", ""), ("append", "existing")])
async def test_bound_native_receipt_qualifies_exact_only(scene, operation, initial):
    from jevdual import performance_receipt, session

    bridge, field = scene(initial)
    before = bridge.last
    async with reserved():
        result = await bridge.act(before, operation, 1, "second line")
    after = native.menu_from_snapshot(doc_snapshot(field.value, snap="s3"))
    candidate = before.menu.candidate(1)
    pending = {"op": operation, "target_label": candidate.label, "target_id": 1,
               "target_identity": session._target_identity(candidate), "intended": "second line",
               "mode": "native", "typing_profile": "natural", "typing": result.typing,
               "driver_effect": result.effect, "dispatched": result.dispatched}
    assert performance_receipt.exact_bursts(pending)
    assert performance_receipt.guarded_receipt(result, pending, after, before.menu).effect == "confirmed"
    for stale in ({"outcome": "partial"}, {"outcome": "unknown"}, {"target_id": 2}, {"verified": 0}):
        pending["typing"] = {**result.typing, **stale}
        assert performance_receipt.guarded_receipt(result, pending, after, before.menu).effect == "unverifiable"


async def test_guard_rematches_one_fresh_id_but_receipt_stays_bound_to_decision(scene, monkeypatch):
    bridge, _field = scene()
    snapshot = doc_snapshot("", snap="s2")
    snapshot["elements"][1].update(element_index=18, element_token="s2:18")

    async def observe():
        bridge.last = native.menu_from_snapshot(snapshot)
        return bridge.last

    monkeypatch.setattr(bridge, "observe", observe)
    async with reserved():
        result = await bridge.act(bridge.last, "type", 1, "hello")
    assert result.effect == "confirmed"
    assert result.target == result.typing["target_id"] == 1


async def test_pointer_departure_before_another_send(scene, monkeypatch):
    from jevdual.filmed import FilmedRefusal

    bridge, field = scene()

    def hold(position):
        if field.sent:
            bridge.filmed.end_take("pointer_moved_idle")
            raise FilmedRefusal("pointer_moved_idle", PRIVATE)

    monkeypatch.setattr(bridge.filmed, "_hold", hold)
    async with reserved():
        effect = await bridge.act(bridge.last, "type", 1, TEXT)
    assert len(field.sent) == 1 and effect.typing["outcome"] == "unknown"
    assert effect.error_code == "pointer_moved_idle" and PRIVATE not in repr(effect)
    assert bridge.filmed.take_ended == "pointer_moved_idle"


async def test_app_only_reservation_cannot_stand_in_for_desktop_custody(scene):
    bridge, field = scene()
    db = coordination.Coordinator()
    async with db.claim("typing", ["app/scratch"]) as claim:
        reservation = db.reserve(claim, ["app/scratch"])
    async with db.claim("typing", ["desktop", "app/scratch"], reservation=reservation) as claim:
        with coordination.activated(claim):
            effect = await bridge.act(bridge.last, "type", 1, PRIVATE)
    assert effect.dispatched is False and effect.error_code == "typing_ownership_required"
    assert not bridge.filmed.gestures and not field.sent
