"""Deterministic, lossless phrase planning for explicitly profiled filmed takes."""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

from wcwidth import iter_graphemes

from jevdual.action_timing import span

from . import coordination, performance
from .browser_driver import BrowserBridge, BrowserEffect, WebMenu, fast_pacing_enabled
from .effectors.base import BrowserRefusal, BrowserReply
from .effectors.typed_input import MAX_UNITS, valid_identity
from .filmed import FilmedRefusal
from .menu import Candidate
from .take_events import note_burst


@dataclass(frozen=True)
class Burst:
    """One exact insertion, with the minimum pause *before* it. Text stays out of repr and receipts."""

    text: str = field(repr=False)
    pause_ms: int
    boundary: str


_CADENCES = {name: p.typing for name, p in performance.PROFILES.items() if p.typing is not None}
PROFILES = frozenset(_CADENCES)
_SCOPED_CADENCES = frozenset({"natural", "keystroke"})
_PHRASE = frozenset(".,;:!?…—。！？、，；：؟،")
_LINE = frozenset(("\n", "\r", "\r\n"))

# Opt-in deadline-paced programmatic keystroke cadence (~100–115 WPM, organic rhythm).
KEYSTROKE_WITHIN_MS = (105, 95, 115, 100, 120, 95, 110)
KEYSTROKE_WORD_EXTRA_MS = 25
KEYSTROKE_PHRASE_MS = 155
KEYSTROKE_LINE_MS = 210


@dataclass
class _CadenceScope:
    name: str | None


_CADENCE: ContextVar[_CadenceScope | None] = ContextVar("filmed_browser_typing_cadence", default=None)


@contextmanager
def typing_cadence(name: str) -> Iterator[None]:
    """Use a registered scoped cadence ('natural' or 'keystroke') on efficient filmed browser takes only."""
    if type(name) is not str or name not in _SCOPED_CADENCES:
        raise ValueError("unknown journey typing cadence")
    scope = _CadenceScope(name)
    token = _CADENCE.set(scope)
    try:
        yield
    finally:
        # A callback may have copied this context before the command returned.
        scope.name = None
        _CADENCE.reset(token)


def _plan_keystroke(clusters: list[str]) -> tuple[Burst, ...]:
    """Plan deterministic 1-grapheme bursts with subtle organic human inter-keystroke targets."""
    bursts: list[Burst] = []
    for i, current in enumerate(clusters):
        if i == 0:
            boundary, pause = "start", 0
        else:
            previous = clusters[i - 1]
            within = KEYSTROKE_WITHIN_MS[i % len(KEYSTROKE_WITHIN_MS)]
            if previous in _LINE:
                boundary, pause = "line", KEYSTROKE_LINE_MS
            elif previous in _PHRASE or current in _LINE:
                boundary, pause = "phrase", KEYSTROKE_PHRASE_MS
            elif current.isspace():
                boundary, pause = "word", max(125, within + KEYSTROKE_WORD_EXTRA_MS)
            else:
                boundary, pause = "within", within
        bursts.append(Burst(current, pause, boundary))
    return tuple(bursts)


def plan_typing(text: str, profile: str) -> tuple[Burst, ...]:
    """Split only between Unicode extended graphemes, without rewriting any characters.

    Attach ordinary separating spaces to the *next* word for registered profiles. Chrome otherwise
    inserts a nonbreaking space at the temporary end of a rich editor. For the opt-in ``keystroke``
    cadence, emit single-grapheme bursts (rich ``contenteditable`` hosts still attach spaces inside
    ``_editor_bursts``). Newlines get their own insertion so that the editing block may change at
    precisely that boundary. Never synthesize a correction or a key.
    """
    if profile == "keystroke":
        return _plan_keystroke(list(iter_graphemes(text)))
    if profile not in _CADENCES:
        raise ValueError("typing requires a named filmed profile")
    cadence = _CADENCES[profile]
    clusters = list(iter_graphemes(text))
    bursts: list[Burst] = []
    start = 0
    while start < len(clusters):
        previous = clusters[start - 1] if start else ""
        current = clusters[start]
        if not start:
            boundary, pause = "start", 0
        elif previous in _LINE:
            boundary, pause = "line", cadence.line_ms
        elif previous in _PHRASE or current in _LINE:
            boundary, pause = "phrase", cadence.phrase_ms
        elif current.isspace():
            boundary, pause = "word", cadence.word_ms
        else:
            boundary, pause = "within", cadence.within_ms
        end = start + 1
        if current not in _LINE:
            size = cadence.sizes[len(bursts) % len(cadence.sizes)]
            # Include one non-space grapheme even for a one-grapheme cadence.
            if current.isspace():
                size = max(size, 2)
            while end < len(clusters) and end - start < size:
                nxt = clusters[end]
                if nxt in _LINE or clusters[end - 1] in _PHRASE:
                    break
                if nxt.isspace() and not clusters[end - 1].isspace():
                    break
                end += 1
        bursts.append(Burst("".join(clusters[start:end]), pause, boundary))
        start = end
    return tuple(bursts)


def _editor_bursts(plan: tuple[Burst, ...]) -> tuple[Burst, ...]:
    """Open a new populated block in one edit when the preceding line has text.

    In a rich host an LF alone can expose an extra temporary <br> to autosave
    listeners, and an isolated trailing space can be rewritten to &nbsp;.
    Keep leading, blank, indented and terminal lines independent.
    """
    result: list[Burst] = []
    for i, burst in enumerate(plan):
        if (i >= 2 and plan[i - 1].text == "\n" and not plan[i - 2].text.isspace()
                and not burst.text[0].isspace()):
            line = result.pop()
            burst = Burst("\n" + burst.text, line.pause_ms + burst.pause_ms, "line")
        elif (result and result[-1].text.isspace() and result[-1].text not in _LINE
                and not burst.text[0].isspace() and burst.text not in _LINE):
            space = result.pop()
            burst = Burst(space.text + burst.text, space.pause_ms, space.boundary)
        result.append(burst)
    return tuple(result)


@dataclass
class TypingEffect(BrowserEffect):
    """The typing member is a text-free record for the session's exact-readback receipt."""

    typing: dict[str, Any] = field(default_factory=dict)


class _Stopped(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _acknowledged(reply: BrowserReply, count: int) -> bool:
    # The pinned CUA ActionResult reports delivered Unicode scalars separately from its effect.
    # A transport acknowledgement alone (or prose saying "typed") cannot authorize another send.
    delivery = reply.payload.get("delivery")
    return (not reply.refused and reply.status in (None, "ok") and reply.refusal is None
            and reply.dispatched is not False
            and reply.effect in ("unverifiable", "confirmed")
            and isinstance(delivery, dict) and delivery.get("mode") == "background"
            and type(delivery.get("delivered_count")) is int and delivery["delivered_count"] == count)


async def private_insert(operations: Any, **args: Any) -> BrowserReply:
    """One plain driver invocation, with no fragment-bearing diagnostics or retry suggestions."""
    try:
        reply = await operations.type_text(**args)
        if _acknowledged(reply, len(args["text"])):
            return BrowserReply(None, "Private field content withheld.", False, effect="unverifiable")
        unsent = reply.dispatched is False and reply.refusal is not None and reply.refusal.delivery == "not_sent"
    except Exception:  # noqa: BLE001 - even a partial driver error may contain a fragment of the input
        unsent = False
    code = "private_input_refused" if unsent else "private_input_unknown"
    message = "Private input was refused." if unsent else "Private input outcome unknown. Do not retype."
    return BrowserReply("refused", message, True, dispatched=False if unsent else None,
                        refusal=BrowserRefusal(code, message, {"retryable": False,
                                                               "delivery": "not_sent" if unsent else "unknown"}))


def _compare(previous: dict, current: dict, *, inserted: str, first: bool) -> None:
    if any(previous[k] != current[k] for k in ("frame", "loader", "node", "kind")):
        raise _Stopped("typing_recipient_changed")
    if previous["block"] != current["block"]:
        # A leading LF in a bare empty host creates *both* the first and second empty DIV. Only
        # this first exact LF can lack the old terminal block as the new penultimate block.
        initial_split = (first and previous["kind"] in ("contenteditable", "plaintext-only")
                         and previous["block"] == previous["node"]
                         and current["previous"] not in (current["node"], current["block"]))
        populated_split = (not first and previous["kind"] == "contenteditable"
                           and inserted.startswith("\n") and len(inserted) > 1
                           and not inserted[1].isspace() and "\n" not in inserted[1:])
        if ((inserted != "\n" and not populated_split)
                or not (initial_split or current["previous"] == previous["block"])):
            raise _Stopped("typing_block_changed")
    elif previous["previous"] != current["previous"]:
        raise _Stopped("typing_block_changed")
    if not inserted and previous["caret"] != current["caret"]:
        raise _Stopped("typing_caret_changed")


# Only fixed reason codes may enter pacing evidence. Driver diagnostics can contain field text.
_CODES = frozenset({
    "target_changed", "target_unfocused", "target_moved", "typing_sensitive", "typing_unsupported",
    "typing_caret_changed", "typing_prefix_changed", "typing_would_transform", "typing_unavailable",
    "typing_ownership_required", "browser_second_client", "browser_client_check_unavailable",
    "ownership_revoked", "holder_request_invalid", "browser_holder_unavailable",
    "scene_changed", "pointer_moved_idle", "take_ended", "screen_locked", "requires_desktop",
    "typing_block_changed", "typing_recipient_changed",
})


def _reason(code: str | None) -> str:
    return code if code in _CODES else "typing_unavailable"


async def type_filmed(
    bridge: BrowserBridge, nm: WebMenu, operation: str, candidate: Candidate, ref: str, text: str, profile: str,
) -> BrowserEffect:
    """Pace one already admitted operation. Each subsequent insertion must earn a fresh guard.

    The approach is shared with ordinary filmed typing. Every write still goes through the original
    CUA ref, loader, authorization, same-turn focused-point check and holder input fence. Checks on
    either side of the write bracket it; they cannot exclude an edit during the driver RPC.
    """
    filmed = bridge.filmed
    owner = coordination._CURRENT.get()
    pin = dict(bridge.target_pin)
    target, tab, url = bridge.target_id, bridge.tab_id, nm.menu.url
    cid, label = candidate.id, candidate.label
    prefix = (candidate.value or "") if operation == "append" else ""
    final = prefix + text
    started = time.monotonic_ns()
    moved = sending = merged = False
    verified = acknowledged = 0
    record: dict[str, Any] = {
        "producer": "footwork.browser.typed_input", "version": 1, "profile": profile,
        "operation": operation, "target_id": cid, "planned": 0, "events": [],
    }
    bridge._last_typed = None
    bridge._projection_check = None

    def result(code: str | None = None) -> BrowserEffect:
        dispatched = sending or acknowledged > 0
        if code is None:
            outcome, effect, delivery = "exact", "confirmed", "sent"
            summary = "The full field and caret matched the exact intended text after the final burst."
        elif not dispatched:
            outcome, effect, delivery = "not_sent", "refused", "not_sent"
            summary = f"Filmed typing stopped before text input ({code})."
        else:
            # A failed shared guard can leave one acknowledged insertion
            # unverified. Report partial only after at least one burst is
            # verified; zero verified bursts remain unverifiable/unknown.
            partial = (not sending and 0 < verified <= acknowledged < record["planned"]
                       and (verified == acknowledged or merged))
            outcome, effect = ("partial", "partial") if partial else ("unknown", "unverifiable")
            delivery = "unknown"
            summary = (f"Typing stopped ({code}) after {verified} verified bursts. "
                       "Input may have landed. Observe before continuing and do not retype automatically.")
        record.update(outcome=outcome, acknowledged=acknowledged, verified=verified, exact=code is None,
                      reason=code)
        eff = TypingEffect(operation, cid, label, effect, route="cdp", error_code=code,
                           dispatched=dispatched, delivery=delivery, retryable=False,
                           evidence=("filmed_typing", f"typing_{outcome}"), summary=summary, typing=record)
        return bridge._after_approach(eff, moved)

    def check() -> None:
        filmed.check()
        if (not owner or owner is not coordination._CURRENT.get() or not owner.reservation
                or "desktop" not in owner.resources):
            raise _Stopped("typing_ownership_required")
        coordination.checkpoint()
        if denied := bridge.policy.permits("desktop"):
            raise _Stopped(_reason(denied.code))
        if (not target or not tab or not pin or pin.get("pid") != bridge.pid or not url
                or (target, tab, pin) != (bridge.target_id, bridge.tab_id, bridge.target_pin)
                or bridge.filmed is not filmed or getattr(filmed, "profile", "legacy") != profile
                or nm.menu.url != url or nm.refs.get(cid) != ref
                or bridge._validate_target(nm, operation, cid)[2] is not None):
            raise _Stopped("target_changed")

    async def inspect(*, inserted: str = "") -> None:
        nonlocal identity
        check()
        with span("typing.inspect"):
            reply = await bridge.operations.inspect_typing(
                **base, pin=pin, url=url, expected=prefix, units=units, multiline="\n" in final,
                preserve=preserve,
            )
        current = reply.payload.get("identity")
        if reply.refused or reply.refusal is not None or reply.status != "ok" or not valid_identity(current):
            raise _Stopped(_reason(reply.refusal.code if reply.refusal else None))
        if document:
            from .effectors.field_identity import document_id

            if document_id(current["frame"], current["loader"]) != document:
                raise _Stopped("typing_recipient_changed")
        if backend is not None and current["node"] != backend:
            raise _Stopped("typing_recipient_changed")
        if identity is not None:
            _compare(identity, current, inserted=inserted, first=prefix == inserted)
        if merged and current["caret"] != str(len(prefix.encode("utf-16-le")) // 2):
            raise _Stopped("typing_caret_changed")
        identity = current
        record["field"] = current["kind"]

    try:
        check()
        try:
            with span("dispatch.pin"):
                await bridge._validate_pin(url)
        except coordination.CoordinationError:
            return result("target_changed")
        if not callable(getattr(bridge.operations, "inspect_typing", None)):
            return result("typing_unavailable")
        if "type" not in candidate.operations or cid in nm.value_truncated:
            return result("typing_unsupported")
        if operation == "type" and candidate.value:
            return result("replace_unfilmed")
        if not text or "\r" in final or "\x00" in final or len(final) > MAX_UNITS:
            return result("typing_unsupported")
        units = len(final.encode("utf-16-le")) // 2
        if units > MAX_UNITS:
            return result("typing_unsupported")
        preserve = bool(re.search(r"(?m)^ | $| {2}|\t", final))
        backend = (nm.fingerprints.get(cid) or {}).get("backend_node_id")
        document = (nm.fingerprints.get(cid) or {}).get("backend_document")
        identity = None
        with span("dispatch.approach"):
            refused, moved, at = await bridge._filmed_approach(
                operation, cid, candidate, ref, url, paced_typing=True,
            )
        if refused is not None:
            return refused
        if at is None:
            return result("typing_unavailable")
        base = {"target_id": target, "tab_id": tab, "ref": ref, **bridge._filmed_point(at)}
        await inspect()  # Qualify the editing host and sensitivity before planning.
        # Keep profile bound to the actual take for every guard and exact-burst receipt.
        scope = _CADENCE.get()
        cadence = (scope.name if scope is not None and profile == "efficient"
                   and not pin.get("private_grant") else None)
        if cadence is not None:
            record["cadence"] = cadence
        plan = plan_typing(text, cadence or profile)
        if identity["kind"] == "contenteditable":
            plan = _editor_bursts(plan)
        # Plain controls have one exact UTF-16 end offset. Rich hosts can
        # change DOM caret paths without changing their logical text offset,
        # so retain both sides of the pause for those editors.
        merged = (fast_pacing_enabled() and not pin.get("private_grant") and len(plan) > 1
                  and identity["kind"] not in ("contenteditable", "plaintext-only"))
        deadline_paced = cadence == "keystroke" and len(plan) > 1
        record["planned"] = len(plan)
        if len(plan) > 1024:
            return result("typing_too_long")
        prev_send_ns: int | None = None
        for i, burst in enumerate(plan):
            if deadline_paced and i > 0:
                if merged:
                    # Verify the previous insertion and qualify the next character before
                    # computing the remaining deadline sleep so verify cost is subtracted.
                    with span("typing.confirm"):
                        with span("dispatch.scene"):
                            await bridge._scene(url, at)
                        await inspect(inserted=plan[i - 1].text)
                        with span("dispatch.pointer"):
                            await filmed.held(at)
                        check()
                        verified += 1
                        record["events"][-1]["status"] = "verified"
                assert prev_send_ns is not None
                elapsed_ms = (time.monotonic_ns() - prev_send_ns) / 1e6
                remaining_ms = burst.pause_ms - elapsed_ms
                if remaining_ms > 0:
                    with span("typing.pause"):
                        await asyncio.sleep(remaining_ms / 1000)
                    # Re-fence scene, editing host, pointer, and custody after waking from sleep.
                    with span("dispatch.scene"):
                        await bridge._scene(url, at)
                    await inspect()
                    with span("dispatch.pointer"):
                        await filmed.held(at)
                    check()
                elif not merged:
                    with span("dispatch.scene"):
                        await bridge._scene(url, at)
                    await inspect()
                    with span("dispatch.pointer"):
                        await filmed.held(at)
                    check()
            else:
                if i:
                    with span("typing.pause"):
                        await asyncio.sleep(burst.pause_ms / 1000)
                shared = merged and i > 0
                with span("typing.confirm") if shared else nullcontext():
                    if i:
                        # Only the full pre-send scene (including active window and URL)
                        # can both verify the last insertion and qualify the next one.
                        with span("dispatch.scene"):
                            await bridge._scene(url, at)
                        await inspect(inserted=plan[i - 1].text if shared else "")
                    with span("dispatch.pointer"):
                        await filmed.held(at)
                    check()
                    if shared:
                        verified += 1
                        record["events"][-1]["status"] = "verified"
            with span("typing.send"):
                prev_send_ns = time.monotonic_ns()
                event = {"index": i, "pause_ms": burst.pause_ms, "boundary": burst.boundary,
                         "start_ns": prev_send_ns - started, "status": "unknown"}
                record["events"].append(event)
                note_burst(event["index"])
                sending = True
                try:
                    reply = await bridge.operations.type_text(**base, text=burst.text, replace=False)
                finally:
                    event["end_ns"] = time.monotonic_ns() - started
            if reply.refused and reply.dispatched is False and reply.refusal and reply.refusal.delivery == "not_sent":
                sending = False
                event["status"] = "not_sent"
                return result(_reason(reply.refusal.code))
            if not _acknowledged(reply, len(burst.text)):
                return result("typing_delivery_unknown")
            acknowledged += 1
            sending = False
            event["status"] = "acknowledged"
            prefix += burst.text
            if merged and i + 1 < len(plan):
                # Retain the immediate pointer fence. Confirmation follows
                # the pause, before any further input.
                with span("dispatch.pointer"):
                    await filmed.held(at)
                continue
            with span("typing.confirm"):
                with span("dispatch.pointer"):
                    await filmed.held(at)
                with span("dispatch.scene_after"):
                    await bridge._scene(url, at, delivered=True)
                await inspect(inserted=burst.text)
            verified += 1
            event["status"] = "verified"
        # A separate settled read catches deferred handlers even after the very last input event.
        with span("typing.settle"):
            await asyncio.sleep(0.05)
        with span("typing.confirm"):
            await inspect()
            with span("dispatch.scene"):
                await bridge._scene(url, at)
            with span("dispatch.pointer"):
                await filmed.held(at)
            check()
        if prefix != final:
            return result("typing_prefix_changed")
        bridge._last_typed = (nm, cid, text, operation)
        # The pinned CUA semantic reader collapses whitespace, including line
        # breaks. A matching projection only authorizes an extra read, never a
        # confirmation. Preserve the generic menu used for future authorization.
        preview = " ".join(final.split())
        if preview and preview != final and len(final) < 200 and not pin.get("private_grant"):
            async def recheck(fresh: WebMenu) -> None:
                if (not fresh.snapshot_id or fresh.snapshot_id == nm.snapshot_id
                        or not fresh.elements_complete or fresh.truncated or fresh.degraded
                        or fresh.menu.url != url or bridge.filmed is not filmed
                        or (bridge.target_id, bridge.tab_id, bridge.target_pin) != (target, tab, pin)
                        or coordination._CURRENT.get() is not owner):
                    return
                fields = [c for c in fresh.menu.candidates if
                          (c.role, c.label, c.section, c.placeholder, c.input_type) ==
                          (candidate.role, label, candidate.section, candidate.placeholder, candidate.input_type)]
                if len(fields) != 1:
                    return
                item = fields[0]
                new_ref = fresh.refs.get(item.id)
                node = fresh.fingerprints.get(item.id, {}).get("backend_node_id")
                if (not new_ref or new_ref == ref or item.operations != ("type",) or item.offscreen
                        or item.input_type == "password" or item.value_truncated or item.id in fresh.value_truncated
                        or item.value != preview or fresh.values.get(item.id) != preview
                        or (node is not None and node != identity["node"])):
                    return
                try:
                    coordination.checkpoint()
                    await filmed.held(at)
                    await bridge._scene(url, at)
                    answer = await bridge.operations.inspect_typing(
                        **{**base, "ref": new_ref}, pin=pin, url=url, expected=final, units=units,
                        multiline="\n" in final, preserve=preserve,
                    )
                    current = answer.payload.get("identity")
                    if (answer.status != "ok" or answer.refused or answer.refusal is not None
                            or answer.dispatched is not False or not valid_identity(current) or current != identity):
                        return
                    await bridge._scene(url, at)
                    await filmed.held(at)
                    coordination.checkpoint()
                except coordination.CoordinationError:
                    raise
                except Exception:  # noqa: BLE001 - the unconfirmed projection still conflicts with the field
                    return
                fresh.checked_projection = (item.id, final)

            bridge._projection_check = recheck
        return result()
    except asyncio.CancelledError:
        result("typing_interrupted")
        bridge.interrupted_typing = record
        if sending or acknowledged:
            filmed.end_take("typing_interrupted")
        raise
    except _Stopped as stop:
        return result(stop.code)
    except FilmedRefusal as stop:
        return result(_reason(stop.code))
    except coordination.CoordinationError:
        return result("ownership_revoked")
    except Exception:  # noqa: BLE001 - a failed read or lost write must never trigger a second insertion
        return result("typing_delivery_unknown" if sending else "typing_unavailable")
    finally:
        bridge.last = None
