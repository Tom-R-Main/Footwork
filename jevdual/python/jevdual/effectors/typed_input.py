"""Read-only checks for the focused ref of an owned, filmed CUA browser.

The driver alone delivers input. Its semantic snapshot omits the backend node ID and trims
values. A fixed isolated-world predicate compares the whole field in Chrome and returns only
the result and opaque identities. No arbitrary expression, selector, endpoint or value reader
is exposed by the holder.
"""

from __future__ import annotations

import asyncio
import json
import re
from http.client import HTTPConnection
from typing import Any

from .base import BrowserRefusal, BrowserReply
from .cdp.transport import CdpConnection

MAX_UNITS = 8192
_REASONS = frozenset({
    "target_changed", "target_unfocused", "target_moved", "typing_sensitive",
    "typing_unsupported", "typing_caret_changed", "typing_prefix_changed", "typing_would_transform",
})
_KINDS = frozenset({"text", "search", "tel", "url", "textarea", "contenteditable", "plaintext-only"})

# One synchronous read in the main frame's isolated world. The first line can be bare inline
# content, followed by Chromium's DIV siblings. A P/DIV with only a BR is one empty line.
# Reject unknown structures instead of flattening them with textContent or guessing from innerText.
_CHECK_FIELD = r"""function(point, url, expected, units, multiline, preserve, rect) {
    const doc = document, el = doc.activeElement;
    if (doc.URL !== url || doc.visibilityState !== "visible") return "target_changed";
    if (!doc.hasFocus() || !el || !el.isConnected || el.getRootNode() !== doc)
        return "target_unfocused";
    const bounds = el.getBoundingClientRect();
    if ([bounds.x, bounds.y, bounds.width, bounds.height].some((v, i) => Math.abs(v - rect[i]) > 0.5))
        return "target_moved";
    const [x, y] = point, hit = doc.elementFromPoint(x, y);
    if (!hit || !el.contains(hit) || doc.pointerLockElement) return "target_moved";
    const cursor = getComputedStyle(hit).cursor;
    if (!/^[a-z-]+$/.test(cursor) || cursor === "none") return "target_moved";
    const sensitive = /(?:^|\s)(?:current-password|new-password|one-time-code|cc-\S+)(?:$|\s)/i;
    if (el.type === "password" || sensitive.test(el.getAttribute("autocomplete") || "") ||
        getComputedStyle(el).webkitTextSecurity !== "none") return "typing_sensitive";
    if (el.matches(":disabled,[readonly]") || el.closest("[inert],[aria-readonly=true],[aria-disabled=true]"))
        return "typing_unsupported";
    if (el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement) {
        const kind = el.type;
        if (!["text", "search", "tel", "url", "textarea"].includes(kind)) return "typing_unsupported";
        if ((multiline && kind !== "textarea") || (el.maxLength >= 0 && el.maxLength < units) ||
            (kind === "url" && preserve)) return "typing_would_transform";
        if (el.value !== expected) return "typing_prefix_changed";
        if (el.selectionStart !== expected.length || el.selectionEnd !== expected.length)
            return "typing_caret_changed";
        return [el, el, kind, el, String(el.selectionEnd)];
    }
    if (!el.isContentEditable || !el.hasAttribute("contenteditable") || el.parentElement?.isContentEditable ||
        el === doc.body || doc.designMode === "on") return "typing_unsupported";
    const selection = doc.getSelection();
    if (!selection || selection.rangeCount !== 1 || !selection.isCollapsed ||
        !el.contains(selection.anchorNode)) return "typing_caret_changed";
    let budget = 4096;
    const safe = n => {
        const s = getComputedStyle(n);
        return n.isContentEditable && !n.hasAttribute("contenteditable") &&
            s.display !== "none" && s.visibility === "visible" && s.opacity !== "0";
    };
    function inline(node, depth) {
        if (--budget < 0 || depth > 8) throw Error();
        if (node.nodeType === Node.TEXT_NODE) return node.data;
        if (node.nodeType !== Node.ELEMENT_NODE || !safe(node)) throw Error();
        if (node.tagName === "BR") return "\n";
        if (!["SPAN", "B", "I", "U", "S", "STRONG", "EM", "CODE", "MARK"].includes(node.tagName) ||
            getComputedStyle(node).display !== "inline") throw Error();
        let value = "";
        for (const child of node.childNodes) value += inline(child, depth + 1);
        return value;
    }
    const placeholder = n => n.childNodes.length === 1 && n.firstChild.nodeName === "BR";
    const lines = [], blocks = [];
    try {
        for (const child of el.childNodes) {
            if (child.nodeName === "DIV" || child.nodeName === "P") {
                if (--budget < 0 || !safe(child) || getComputedStyle(child).display !== "block")
                    return "typing_unsupported";
                let value = "";
                for (const n of child.childNodes) value += inline(n, 0);
                lines.push(placeholder(child) ? "" : value);
                blocks.push(child);
            } else {
                if (blocks.length === 0) { blocks.push(el); lines.push(""); }
                if (blocks[0] !== el || blocks.length !== 1) return "typing_unsupported";
                lines[0] += inline(child, 0);
            }
        }
    } catch { return "typing_unsupported"; }
    if (placeholder(el)) lines[0] = "";
    if (lines.join("\n") !== expected) return "typing_prefix_changed";
    const last = blocks.at(-1) || el;
    if (!last.contains(selection.anchorNode)) return "typing_caret_changed";
    const tail = doc.createRange();
    tail.setStart(selection.anchorNode, selection.anchorOffset);
    tail.setEnd(last, last.childNodes.length);
    const suffix = tail.cloneContents();
    if (suffix.textContent !== "" || (suffix.querySelector("br") && !placeholder(last)))
        return "typing_caret_changed";
    if (preserve && !["pre", "pre-wrap", "break-spaces"].includes(getComputedStyle(last).whiteSpace))
        return "typing_would_transform";
    const kind = el.contentEditable === "plaintext-only" ? "plaintext-only" : "contenteditable";
    // A text-end and the boundary in its parent can have the same logical offset. A selection
    // move between them during a pause still invalidates the verified insertion position.
    const path = [selection.anchorOffset];
    for (let n = selection.anchorNode; n !== last; n = n.parentNode)
        path.push(Array.prototype.indexOf.call(n.parentNode.childNodes, n));
    return [el, last, kind, blocks.at(-2) || el, path.join(".")];
}"""


def refused(code: str) -> BrowserReply:
    return BrowserReply("refused", "Cannot verify the filmed field.", True, dispatched=False,
                        refusal=BrowserRefusal(code, "Cannot verify the filmed field.",
                                               {"delivery": "not_sent", "retryable": False}))


def _browser_url(port: int) -> str:
    """Discover the owned browser socket without proxy, redirect or server-selected authority."""
    from jevdual.browser_target import catalog_guard

    with catalog_guard():
        return _discover(port)


def _discover(port: int) -> str:
    conn = HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        conn.request("GET", "/json/version")
        response = conn.getresponse()
        raw = response.read(65537)
        if response.status != 200 or len(raw) > 65536:
            raise ValueError("invalid browser discovery")
        url = json.loads(raw)["webSocketDebuggerUrl"]
        if not re.fullmatch(rf"ws://127\.0\.0\.1:{port}/devtools/browser/[a-zA-Z0-9-]+", url):
            raise ValueError("invalid browser endpoint")
        return url
    finally:
        conn.close()


async def close_reader(conn: CdpConnection) -> None:
    """Keep a normal holder socket open until a concurrent X11 ownership scan finishes.

    The recorder must be able to inspect the connection throughout an observation
    or a wheel gesture. Only discovery and final teardown use the directory lock.
    """
    from jevdual.browser_target import catalog_guard

    closing = False
    try:
        with catalog_guard():
            closing = True
            await conn.close()
    finally:
        # A lost or busy guard still requires release. Propagate the guard error.
        if not closing:
            await conn.close()


async def _read(cdp: CdpConnection, pin: dict, params: list) -> BrowserReply:
    processes = await cdp.send("SystemInfo.getProcessInfo", timeout=2)
    browsers = [p["id"] for p in processes["processInfo"] if p["type"] == "browser"]
    if browsers != [pin["pid"]]:
        return refused("target_changed")
    attached = await cdp.send("Target.attachToTarget", {"targetId": pin["target"], "flatten": True}, timeout=2)

    async def send(method: str, args: dict | None = None) -> dict:
        return await cdp.send(method, args, session_id=attached["sessionId"], timeout=2)

    frame = (await send("Page.getFrameTree"))["frameTree"]["frame"]
    context = await send("Page.createIsolatedWorld", {"frameId": frame["id"]})
    checked = await send("Runtime.callFunctionOn", {
        "executionContextId": context["executionContextId"], "functionDeclaration": _CHECK_FIELD,
        "arguments": [{"value": arg} for arg in params],
    })
    if "exceptionDetails" in checked:
        return refused("typing_unavailable")
    result = checked["result"]
    if result.get("type") == "string" and result.get("value") in _REASONS:
        return refused(result["value"])
    if result.get("subtype") != "array":
        return refused("typing_unavailable")
    props = await send("Runtime.getProperties", {"objectId": result["objectId"], "ownProperties": True})
    parts = {p["name"]: p["value"] for p in props["result"] if p["name"] in {"0", "1", "2", "3", "4"}}

    async def node(index: str) -> int:
        if parts[index]["subtype"] != "node":
            raise ValueError("unidentified field")
        desc = await send("DOM.describeNode", {"objectId": parts[index]["objectId"], "depth": 0})
        return desc["node"]["backendNodeId"]

    identity = {"frame": frame["id"], "loader": frame["loaderId"], "kind": parts["2"]["value"],
                "caret": parts["4"]["value"],
                "node": await node("0"), "block": await node("1"), "previous": await node("3")}
    if not valid_identity(identity):
        return refused("typing_unavailable")
    return BrowserReply("ok", "", False, {"identity": identity}, dispatched=False)


def valid_identity(identity: Any) -> bool:
    return (isinstance(identity, dict)
            and set(identity) == {"frame", "loader", "kind", "node", "block", "previous", "caret"}
            and isinstance(identity["kind"], str) and identity["kind"] in _KINDS
            and isinstance(identity["caret"], str)
            and re.fullmatch(r"[0-9]{1,5}(?:\.[0-9]{1,5}){0,10}", identity["caret"]) is not None
            and all(isinstance(identity[k], str) and identity[k] for k in ("frame", "loader"))
            and all(type(identity[k]) is int and identity[k] > 0 for k in ("node", "block", "previous")))


async def inspect_typing(
    operations: Any, *, target_id: str, tab_id: str, ref: str, pin: dict, url: str,
    filmed_point: list[float], expected: str, units: int, multiline: bool, preserve: bool,
) -> BrowserReply:
    """Check the driver's focused ref and compare a bounded prefix on that same unique page."""
    from jevdual.browser_driver import located_rect
    from jevdual.browser_target import resolve

    try:
        if (not isinstance(pin, dict) or type(pin.get("pid")) is not int or type(pin.get("port")) is not int
                or not isinstance(url, str) or not url or not isinstance(expected, str)
                or type(units) is not int or not len(expected) <= units <= MAX_UNITS
                or type(multiline) is not bool or type(preserve) is not bool):
            return refused("typing_unavailable")
        await resolve(pin["pid"], url=url, expected=pin)
        located = await operations.locate(target_id=target_id, tab_id=tab_id, ref=ref, point=filmed_point)
        block = located.payload.get("locate")
        rect, _ = located_rect(block, tuple(filmed_point))
        if located.refused or located.status != "ok" or rect is None:
            return refused("target_moved")
        if block.get("focused") is not True or block.get("page_focused") is not True:
            return refused("target_unfocused")
        endpoint = await asyncio.to_thread(_browser_url, pin["port"])
        conn = await CdpConnection.open(endpoint, timeout=2)
        try:
            return await _read(conn, pin, [filmed_point, url, expected, units, multiline, preserve, rect])
        finally:
            await close_reader(conn)
    except Exception:  # noqa: BLE001 - no exception strings or page data cross this predicate's boundary
        return refused("typing_unavailable")
