"""Caption-aware button placement on the owned, non-private browser route.

Only the index of a locally computed interior point crosses the holder. The geometry
probe is a composition aid. The current ref's own hit checks still decide delivery.
"""
from __future__ import annotations

import asyncio
import math
from typing import Any

from .effectors.base import BrowserRefusal, BrowserReply
from .effectors.cdp.transport import CdpConnection
from .effectors.typed_input import _browser_url, close_reader
from .filmed import FilmedRefusal


def points(rect):
    x, y, w, h = rect
    if w < 48 or h < 30:
        return ()
    return (
        (x + 0.64 * w, y + h - 6),
        (x + w - 8, y + h * 0.55),
        (x + w / 2, y + h - 6),
        (x + 8, y + h * 0.55),
    )


# A conservative union of the standard arrow and pointing-hand footprints, in points.
# Unsupported markup has no alternative. A stale document or control is a refusal.
_MEASURE = r"""function(url, rect, options) {
    const [x,y,w,h] = rect;
    if (document.URL !== url || document.visibilityState !== 'visible' || document.pointerLockElement) return -2;
    if (!document.hasFocus()) return -3;
    if (window.visualViewport?.scale !== 1) return -4;
    const hit = (a,b) => document.elementFromPoint(a,b);
    const button = hit(x+w/2, y+h/2)?.closest('button');
    if (!button || button.getRootNode() !== document || button.disabled) return -1;
    const r = button.getBoundingClientRect();
    if (![r.x,r.y,r.width,r.height].every((v,i)=>Math.abs(v-rect[i])<=0.25)) return -5;
    const boxes = [], todo = [button];
    let budget = 32;
    while (todo.length) {
        const node = todo.pop();
        if (node.nodeType === Node.TEXT_NODE) {
            if (node.length > 256) return -1;
            if (!node.data.trim()) continue;
            const range = document.createRange();
            range.selectNodeContents(node);
            for (const box of range.getClientRects()) {
                if (boxes.length >= 12 || box.width <= 0 || box.height <= 0) return -1;
                boxes.push(box);
            }
            continue;
        }
        if (node.nodeType !== Node.ELEMENT_NODE || node.shadowRoot ||
            !['BUTTON','SPAN','B','STRONG','I','EM','SMALL'].includes(node.tagName)) return -1;
        for (const pseudo of ['::before','::after']) {
            if (!['none','normal','""'].includes(getComputedStyle(node,pseudo).content)) return -1;
        }
        if (node.childNodes.length > budget) return -1;
        budget -= node.childNodes.length;
        for (const child of node.childNodes) todo.push(child);
    }
    if (!boxes.length) return -1;
    return options.findIndex(([a,b]) => {
        const e = hit(a,b);
        return e && (e===button || button.contains(e)) && ['pointer','default','auto'].includes(
            getComputedStyle(e).cursor) && boxes.every(t =>
            a - 8 > t.right || a + 18 < t.left || b - 4 > t.bottom || b + 25 < t.top);
    });
}"""


async def _read(cdp, pin, url, rect):
    processes = (await cdp.send("SystemInfo.getProcessInfo", timeout=2))["processInfo"]
    if [p["id"] for p in processes if p["type"] == "browser"] != [pin["pid"]]:
        return -6
    attach = await cdp.send("Target.attachToTarget", {"targetId": pin["target"], "flatten": True}, timeout=2)

    async def send(name, args=None):
        return await cdp.send(name, args, session_id=attach["sessionId"], timeout=2)

    frame = (await send("Page.getFrameTree"))["frameTree"]["frame"]
    if frame["url"] + (frame.get("urlFragment") or "") != url or not frame.get("loaderId"):
        return -2
    world = await send("Page.createIsolatedWorld", {"frameId": frame["id"]})
    reply = await send("Runtime.callFunctionOn", {
        "executionContextId": world["executionContextId"], "functionDeclaration": _MEASURE,
        "arguments": [{"value": value} for value in (url, rect, points(rect))], "returnByValue": True,
    })
    last = (await send("Page.getFrameTree"))["frameTree"]["frame"]
    if "exceptionDetails" in reply:
        return -7
    if any(
        frame.get(k) != last.get(k) for k in ("id", "url", "urlFragment", "loaderId")
    ):
        return -2
    return reply["result"].get("value")


# Only these local classifications cross the public preflight boundary. Never echo a
# driver message, the discovery URL, the failed geometry or an arbitrary refusal code.
_PROBE_FAILURES = {
    -2: "caption_document", -3: "caption_focus", -4: "caption_scale",
    -5: "caption_bounds", -6: "caption_process", -7: "caption_script",
}
_REASONS = frozenset({
    *_PROBE_FAILURES.values(),
    "caption_unavailable", "caption_binding", "caption_geometry", "caption_endpoint",
    "caption_probe", "browser_client_check_unavailable",
    "browser_holder_unavailable", "browser_second_client", "ownership_revoked",
})


def refused(code="caption_unavailable"):
    return BrowserReply("refused", "button geometry unavailable", True, refusal=BrowserRefusal(
        code, "button geometry unavailable", {"delivery": "not_sent"}), dispatched=False)


async def inspect_caption(operations, *, target_id, tab_id, ref, pin, url, rect):
    from .browser_driver import located_rect
    from .browser_target import resolve

    stage = "caption_binding"
    try:
        if (not isinstance(rect, list) or len(rect) != 4 or not isinstance(url, str) or not url
                or not all(type(v) in (int, float) and math.isfinite(v) for v in rect)
                or not points(rect) or pin.get("private_grant")):
            return refused()
        await resolve(pin["pid"], url=url, expected=pin)
        stage = "caption_geometry"
        located = await operations.locate(target_id=target_id, tab_id=tab_id, ref=ref)
        current, _ = located_rect(located.payload.get("locate"))
        if located.refused or located.status != "ok" or current != tuple(rect):
            return refused(stage)
        stage = "caption_endpoint"
        endpoint = await asyncio.to_thread(_browser_url, pin["port"])
        conn = await CdpConnection.open(endpoint, timeout=2)
        try:
            stage = "caption_probe"
            choice = await _read(conn, pin, url, rect)
        finally:
            await close_reader(conn)
        if type(choice) is int and choice in _PROBE_FAILURES:
            return refused(_PROBE_FAILURES[choice])
        if type(choice) is not int or choice not in range(-1, len(points(rect))):
            return refused(stage)
        return BrowserReply("ok", "", False, {"choice": choice if choice >= 0 else None}, dispatched=False)
    except Exception:  # noqa: BLE001 - reveal no raw CDP replies
        return refused(stage)


async def aim(bridge: Any, operation, candidate, ref, url, rect):
    """Measure only a simple named-profile button. Return a verified point in viewport units."""
    if (operation != "click" or candidate.role != "button" or not points(rect)
            or bridge.filmed.profile not in {"natural", "presenter", "precise"}
            or bridge.filmed.cursor_footprint is not None):
        return None
    read = getattr(bridge.operations, "inspect_caption", None)
    pin = bridge.target_pin
    if not callable(read) or not pin or pin.get("private_grant") or not url:
        return None
    reply = await read(target_id=bridge.target_id, tab_id=bridge.tab_id, ref=ref, pin=pin,
                       url=url, rect=list(rect))
    if reply.refused or reply.status != "ok" or "choice" not in reply.payload or reply.dispatched is not False:
        code = reply.refusal.code if reply.refusal else None
        if not isinstance(code, str) or code not in _REASONS:
            code = "caption_unavailable"
        raise FilmedRefusal(code, "button caption could not be checked in the current scene")
    choice = reply.payload["choice"]
    if choice is None:
        return None
    if type(choice) is not int or choice not in range(len(points(rect))):
        raise FilmedRefusal("caption_unavailable", "unsupported button geometry")
    point = points(rect)[choice]
    current, _, _ = await bridge._locate(ref, point)
    if current != rect:
        raise FilmedRefusal("target_moved", "the proposed button point did not hit the same target")
    return point
