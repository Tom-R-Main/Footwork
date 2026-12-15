"""Profiled phrase insertion into an already focused, plain native macOS field.

Every write is one AXSelectedText insertion on the retained field. There is no
selection write, focus request, key or replacement fallback. Only fixed codes,
counts and relative timings cross the typing evidence boundary.
"""

from __future__ import annotations

import asyncio
import math
import re
import sys
import time
from pathlib import Path
from typing import Any

from . import coordination
from .filmed import FilmedRefusal
from .menu import Candidate
from .native import AppendPrecondition, NativeBridge, NativeBridgeError, NativeEffect, NativeMenu
from .take_events import note_burst
from .typed_input import MAX_UNITS, PROFILES, plan_typing

_SENSITIVE = re.compile(r"\b(?:password|passcode|pin|otp|one[- ]time code|card number|cvv|cvc)\b", re.IGNORECASE)


class _Stop(Exception):
    """Only fixed guard codes are allowed into the evidence."""


def _require(ok: bool, code: str) -> None:
    if not ok:
        raise _Stop(code)


def _units(value: str) -> int:
    return len(value.encode("utf-16-le")) // 2


def _process_start(pid: int) -> float:
    import psutil

    return psutil.Process(pid).create_time()


def _hit(ax: Any, point: tuple[float, float]) -> Any:
    from ApplicationServices import AXUIElementCopyElementAtPosition

    error, found = AXUIElementCopyElementAtPosition(ax._system_element(), *point, None)
    _require(error == 0 and found is not None, "target_moved")
    return found


def _inside(ax: Any, element: Any, parent: Any) -> bool:
    for _ in range(32):
        if element is None:
            break
        if ax.same_element(element, parent):
            return True
        if ax._attr(element, "AXRole") in ("AXWebArea", "AXWindow", "AXSheet", "AXApplication"):
            break
        element = ax._attr(element, "AXParent")
    return False


def _insert(field: Any, text: str) -> None:
    from ApplicationServices import AXUIElementSetAttributeValue

    # The field already has an independently verified, empty end selection.
    # insert_at_end also writes the selection, which would hide a moved caret.
    coordination.checkpoint()
    if AXUIElementSetAttributeValue(field, "AXSelectedText", text) != 0:
        raise _Stop("typing_delivery_unknown")


def _sensitive(candidate: Candidate, role: str | None) -> bool:
    return bool(role == "AXSecureTextField" or candidate.input_type == "password"
                or candidate.role == "password" or _SENSITIVE.search(candidate.label)
                or _SENSITIVE.search(candidate.placeholder or "")
                or (candidate.value and set(candidate.value) <= set("●•*◦")))


class _Target:
    def __init__(self, bridge: NativeBridge, nm: NativeMenu, cid: int, precondition: AppendPrecondition | None):
        self.bridge = bridge
        self.ax = bridge.ax
        self.film = bridge.filmed
        self.profile = self.film.profile
        self.owner = coordination._CURRENT.get()
        reservation = (self.owner.registry.reservation_record(self.owner.reservation)
                       if self.owner and self.owner.reservation else None)
        _require(reservation is not None and "desktop" in reservation["resources"], "typing_ownership_required")
        self.pid, self.window_id = bridge.pid, bridge.window_id
        self.precondition = precondition
        self.role = nm.ax_roles.get(cid)
        self.frame = nm.frames.get(cid)
        self.window = self.element = self.start = self.document = None
        self.qualify(nm, cid)
        x, y, width, height = self.frame
        self.point = (x + width / 2, y + height / 2)

    def qualify(self, nm: NativeMenu, cid: int) -> None:
        candidate = nm.menu.candidate(cid)
        _require(candidate is not None and nm.pid == self.pid and nm.window_id == self.window_id
                 and self.role == nm.ax_roles.get(cid) and self.frame == nm.frames.get(cid), "target_changed")
        _require(not _sensitive(candidate, self.role), "typing_sensitive")
        _require(self.role in ("AXTextField", "AXTextArea") and cid not in nm.web
                 and "type" in candidate.operations and not candidate.value_truncated
                 and nm.elements_complete and not nm.truncated and not nm.degraded, "typing_unsupported")
        _require(self.frame is not None and len(self.frame) == 4 and all(math.isfinite(v) for v in self.frame)
                 and min(self.frame[2:]) > 0, "frame_unavailable")
        if self.precondition:
            _require(self.frame == self.precondition.frame and self.role == self.precondition.role, "target_changed")

    def check(self) -> None:
        bridge = self.bridge
        self.film.check()
        _require(bridge.filmed is self.film and self.film.profile == self.profile and bridge.ax is self.ax
                 and (bridge.pid, bridge.window_id) == (self.pid, self.window_id), "target_changed")
        _require(self.owner is not None and self.owner is coordination._CURRENT.get()
                 and self.owner.reservation and "desktop" in self.owner.resources, "typing_ownership_required")
        coordination.checkpoint()
        if denied := bridge.policy.permits("desktop"):
            raise _Stop("screen_locked" if denied.code == "screen_locked" else "requires_desktop")
        _require(bridge.policy._activity().frontmost_pid() == self.pid, "target_unfocused")

    def read(self, prefix: str) -> None:
        """Re-resolve the field, but keep using the original AX references for all writes."""
        self.check()
        ax = self.ax
        start = _process_start(self.pid)
        win = ax.window_element(self.pid, self.window_id)
        frame = ax.Frame(*self.frame)
        field = ax.resolve(self.pid, self.window_id, self.role, frame)
        document = ax.document_path(self.pid, self.window_id)
        if self.element is None:
            self.start, self.window, self.element, self.document = start, win, field, document
        _require(self.start == start and self.document == document and ax.same_element(self.window, win)
                 and ax.same_element(self.element, field), "typing_recipient_changed")
        _require(ax.is_main(win) is True and ax.frame_of(win) == ax.Frame(*self.film.window)
                 and ax.frame_of(field) == frame and _inside(ax, field, win)
                 and _inside(ax, _hit(ax, self.point), field), "target_moved")
        _require(ax._attr(field, "AXRole") == self.role
                 and ax._fullscreen_attr(field, "AXSubrole", optional=True) in (None, "", "AXUnknown")
                 and ax._fullscreen_attr(field, "AXProtectedContent", optional=True) in (None, False),
                 "typing_sensitive")
        _require(ax._attr(field, "AXEnabled") is True and ax.can_insert(field), "not_writable")
        if self.precondition:
            if self.precondition.resource_check:
                _require(self.precondition.resource_check() is True, "lost_identity")
            if self.precondition.document:
                _require(bool(document) and Path(document).resolve() == Path(self.precondition.document).resolve(),
                         "lost_identity")
        _require(ax.focused_element_matches(self.pid, self.window_id, field), "target_unfocused")
        _require(ax.value(field) == prefix, "typing_prefix_changed")
        _require(ax.selected_range(field) == (_units(prefix), 0) and ax.selected_text(field) == "",
                 "typing_caret_changed")


async def type_filmed(
    bridge: NativeBridge, nm: NativeMenu, operation: str, candidate: Candidate, text: str, *,
    secret: bool, precondition: AppendPrecondition | None,
) -> NativeEffect:
    """Pace only previously authorized, non-sensitive native type and append operations."""
    cid = candidate.id
    film = bridge.filmed
    profile = film.profile
    started = time.monotonic_ns()
    bridge.interrupted_typing = None
    bridge.dispatches += 1
    if secret or _sensitive(candidate, nm.ax_roles.get(cid)):
        bridge.last = None
        return bridge._not_sent(operation, cid, "private field", "typing_sensitive",
                                "Profiled native typing withholds private input.", "desktop")

    record = {"producer": "footwork.native.typed_input", "version": 1, "profile": profile,
              "operation": operation, "target_id": cid, "planned": 0, "events": []}
    acknowledged = verified = 0
    sending = False
    gestures = len(film.gestures)

    def result(code: str | None = None) -> NativeEffect:
        dispatched = sending or acknowledged > 0
        if code is None:
            outcome, effect = "exact", "confirmed"
            summary = "The full native field and end caret matched after settling."
        elif not dispatched:
            outcome, effect = "not_sent", "refused"
            summary = f"Native typing stopped before text input ({code})."
        else:
            partial = not sending and 0 < verified == acknowledged < record["planned"]
            outcome, effect = ("partial", "partial") if partial else ("unknown", "unverifiable")
            summary = f"Native typing stopped after {verified} verified bursts. Inspect the field before continuing."
        evidence = ("filmed_typing", f"typing_{outcome}")
        if any(g.get("posted") for g in film.gestures[gestures:]):
            evidence += ("pointer_moved",)
        record.update(outcome=outcome, acknowledged=acknowledged, verified=verified, exact=code is None, reason=code)
        return NativeEffect(operation, cid, candidate.label, effect, route="accessibility", summary=summary,
                            evidence=evidence, error_code=code, dispatched=dispatched, delivery="desktop",
                            driver_delivery="background" if acknowledged else None,
                            delivered_count=acknowledged if acknowledged or not dispatched else None,
                            delivery_basis="ax_insert_ack" if acknowledged else "unknown" if dispatched else "qualified_gate",
                            typing=record)

    def send(index: int, burst: Any) -> None:
        nonlocal sending, acknowledged
        target.read(prefix)
        film._hold(target.point)
        target.check()
        event = {"index": index, "pause_ms": burst.pause_ms, "boundary": burst.boundary,
                 "start_ns": time.monotonic_ns() - started, "status": "unknown"}
        record["events"].append(event)
        note_burst(event["index"])
        sending = True
        try:
            _insert(target.element, burst.text)
        finally:
            event["end_ns"] = time.monotonic_ns() - started
        acknowledged += 1
        sending = False
        event["status"] = "acknowledged"

    try:
        film.check()
        _require(sys.platform == "darwin" and profile in PROFILES and not bridge.finder_scope
                 and not bridge.observation_guard, "typing_unsupported")
        target = _Target(bridge, nm, cid, precondition)
        prefix = nm.values.get(cid, "")
        _require(operation != "type" or not prefix, "replace_unfilmed")
        if precondition:
            _require(prefix == precondition.value, "typing_prefix_changed")
        # Native append has always inserted a separating LF unless the source
        # is empty or already ends in an LF. It belongs to the verified plan.
        inserted = ("\n" if operation == "append" and prefix and not prefix.endswith("\n") else "") + text
        final = prefix + inserted
        _require(bool(text) and len(final) <= MAX_UNITS and "\r" not in final and "\x00" not in final
                 and _units(final) <= MAX_UNITS
                 and ("\n" not in final or target.role == "AXTextArea"), "typing_unsupported")
        await coordination.owned_thread(target.read, prefix)
        if bridge.live_check:
            fresh, fid = await bridge._live(nm, cid, operation)
            bridge._require_fresh(fresh, fid)
            target.qualify(fresh, fid)
            _require(fresh.values.get(fid, "") == prefix, "typing_prefix_changed")
            await coordination.owned_thread(target.read, prefix)
        record["field"] = target.role
        plan = plan_typing(inserted, profile)
        record["planned"] = len(plan)
        _require(0 < len(plan) <= 1024, "typing_too_long")
        bridge.last = None
        await film.approach(target.frame, candidate.label)
        target.point = await film.pointer()
        for index, burst in enumerate(plan):
            if index:
                await asyncio.sleep(burst.pause_ms / 1000)
            await film.held(target.point)
            await coordination.owned_thread(send, index, burst)
            prefix += burst.text
            await film.held(target.point)
            await coordination.owned_thread(target.read, prefix)
            verified += 1
            record["events"][-1]["status"] = "verified"
        await asyncio.sleep(.05)
        await coordination.owned_thread(target.read, final)
        await film.held(target.point)
        target.check()
        return result()
    except asyncio.CancelledError:
        result("typing_interrupted")
        bridge.interrupted_typing = record
        if sending or acknowledged:
            film.end_take("typing_interrupted")
        raise
    except _Stop as exc:
        return result(str(exc))
    except FilmedRefusal as exc:
        return result(exc.code if exc.code in {"pointer_moved_idle", "take_ended", "screen_locked"} else "typing_unavailable")
    except coordination.CoordinationError:
        return result("ownership_revoked")
    except NativeBridgeError:
        return result("target_changed")
    except Exception:  # noqa: BLE001 - never retain private app or AX diagnostics, never retry.
        return result("typing_delivery_unknown" if sending else "typing_unavailable")
    finally:
        bridge.last = None
