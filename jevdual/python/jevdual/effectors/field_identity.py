"""Read-only DOM identities for small visible labelled forms in an owned filmed browser."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re

from .base import BrowserReply
from .cdp.transport import CdpConnection
from .typed_input import _browser_url, close_reader, refused

MAX_FIELDS = 6
_FIELDS = r"""function(url, fields) {
    const doc = document;
    if (doc.URL !== url || doc.visibilityState !== 'visible' || !doc.hasFocus() ||
        doc.pointerLockElement || !visualViewport || visualViewport.scale !== 1) return null;
    const found = [];
    for (const {rect, label} of fields) {
        const [x,y,w,h] = rect;
        const el = doc.elementFromPoint(x+w/2, y+h/2);
        if (!el || !el.isConnected || el.getRootNode() !== doc || found.includes(el)) return null;
        const plain = (el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement) &&
            ['text','textarea','search'].includes(el.type);
        // Focus only. A populated editing host needs a separate structural reader.
        const emptyHost = el instanceof HTMLDivElement && el.getAttribute('role') === 'textbox' &&
            el.getAttribute('aria-multiline') === 'true' && el.hasAttribute('aria-label') &&
            ['true', 'plaintext-only'].includes(el.contentEditable) && el.isContentEditable &&
            !el.parentElement?.isContentEditable && !el.hasChildNodes() &&
            !el.hasAttribute('aria-activedescendant') && !el.hasAttribute('type') &&
            !el.hasAttribute('autocomplete') && !el.hasAttribute('disabled');
        if ((!plain && !emptyHost) || el.matches(':disabled,[readonly]') ||
            el.closest('[inert],[aria-hidden=true],[aria-readonly=true],[aria-disabled=true]') ||
            el.hasAttribute('aria-labelledby') || el.hasAttribute('aria-owns') ||
            /(?:^|\s)(?:current-password|new-password|one-time-code|cc-\S+)(?:$|\s)/i.test(el.autocomplete) ||
            getComputedStyle(el).webkitTextSecurity !== 'none') return null;
        const box = el.getBoundingClientRect();
        if ([box.x,box.y,box.width,box.height].some((v,i) => Math.abs(v-rect[i]) > 0.5)) return null;
        const labels = el.labels;
        const name = el.getAttribute('aria-label') ||
            (labels?.length === 1 && labels[0].control === el ? labels[0].textContent : '');
        if (!name || name.trim().replace(/\s+/g, ' ') !== label) return null;
        found.push(el);
    }
    return found;
}"""


def document_id(frame: str, loader: str) -> str:
    if not all(isinstance(value, str) and value for value in (frame, loader)):
        raise ValueError("unidentified document")
    return hashlib.sha256(json.dumps([frame, loader]).encode()).hexdigest()


def _valid(fields):
    return (isinstance(fields, list) and 0 < len(fields) <= MAX_FIELDS
            and all(isinstance(x, dict) and set(x) == {"ref", "label"}
                    and isinstance(x["ref"], str) and 0 < len(x["ref"]) <= 512
                    and isinstance(x["label"], str) and 0 < len(x["label"]) <= 120 for x in fields)
            and all(len({x[key] for x in fields}) == len(fields) for key in ("ref", "label")))


async def _nodes(cdp, pin, url, fields):
    processes = (await cdp.send("SystemInfo.getProcessInfo", timeout=2))["processInfo"]
    if [p["id"] for p in processes if p["type"] == "browser"] != [pin["pid"]]:
        return None
    attach = await cdp.send("Target.attachToTarget", {"targetId": pin["target"], "flatten": True}, timeout=2)

    async def send(method, args=None):
        return await cdp.send(method, args, session_id=attach["sessionId"], timeout=2)

    frame = (await send("Page.getFrameTree"))["frameTree"]["frame"]
    if frame["url"] + (frame.get("urlFragment") or "") != url:
        return None
    document = document_id(frame["id"], frame["loaderId"])
    world = await send("Page.createIsolatedWorld", {"frameId": frame["id"]})
    result = await send("Runtime.callFunctionOn", {
        "executionContextId": world["executionContextId"], "functionDeclaration": _FIELDS,
        "arguments": [{"value": url}, {"value": fields}],
    })
    if "exceptionDetails" in result or result["result"].get("subtype") != "array":
        return None
    props = await send("Runtime.getProperties", {"objectId": result["result"]["objectId"], "ownProperties": True})
    parts = {p["name"]: p["value"] for p in props["result"] if p["name"].isdigit()}
    if len(parts) != len(fields):
        return None
    nodes = []
    for i in range(len(fields)):
        elem = parts[str(i)]
        if elem.get("subtype") != "node":
            return None
        node = (await send("DOM.describeNode", {"objectId": elem["objectId"], "depth": 0}))["node"]
        ident = node["backendNodeId"]
        if type(ident) is not int or ident <= 0 or ident in nodes:
            return None
        nodes.append(ident)
    last = (await send("Page.getFrameTree"))["frameTree"]["frame"]
    if any(frame.get(k) != last.get(k) for k in ("id", "loaderId", "url", "urlFragment")):
        return None
    return {"nodes": nodes, "document": document}


async def inspect_fields(operations, *, target_id, tab_id, fields, pin, url):
    from jevdual.browser_driver import located_rect
    from jevdual.browser_target import resolve
    from jevdual.coordination import CoordinationError

    try:
        if not _valid(fields) or not isinstance(url, str) or not url or pin.get("private_grant"):
            return refused("target_changed")
        async with asyncio.timeout(5):
            await resolve(pin["pid"], url=url, expected=pin)
            checks = []
            for item in fields:
                located = await operations.locate(target_id=target_id, tab_id=tab_id, ref=item["ref"])
                rect, _ = located_rect(located.payload.get("locate"))
                if located.status != "ok" or located.refused or rect is None:
                    return refused("target_moved")
                checks.append({"rect": rect, "label": item["label"]})
            endpoint = await asyncio.to_thread(_browser_url, pin["port"])
            cdp = await CdpConnection.open(endpoint, timeout=2)
            try:
                payload = await _nodes(cdp, pin, url, checks)
            finally:
                await close_reader(cdp)
            if payload:
                return BrowserReply("ok", "", False, payload, dispatched=False)
    except CoordinationError:
        raise
    except Exception:  # noqa: BLE001 - never propagate a page value, endpoint or browser diagnostic
        return refused("typing_unavailable")
    return refused("target_changed")


async def bind_fields(bridge, menu):
    """Enrich a fresh observation without transferring input authority or remapping action IDs."""
    read = getattr(bridge.operations, "inspect_fields", None)
    pin = bridge.target_pin
    if (getattr(bridge.filmed, "profile", "legacy") == "legacy" or not pin or pin.get("private_grant")
            or not callable(read) or not menu.menu.url or not menu.elements_complete):
        return
    candidates = [c for c in menu.menu.candidates if c.role == "textbox" and c.operations == ("type",)
                  and not c.offscreen]
    if not candidates or len(candidates) > MAX_FIELDS:
        return
    fields = [{"label": c.label, "ref": menu.refs.get(c.id)} for c in candidates]
    if not _valid(fields) or any("backend_node_id" in menu.fingerprints[c.id] for c in candidates):
        return
    answer = await read(target_id=bridge.target_id, tab_id=bridge.tab_id, fields=fields, pin=pin, url=menu.menu.url)
    nodes, document = answer.payload.get("nodes"), answer.payload.get("document")
    if (answer.status != "ok" or answer.refused or answer.dispatched is not False
            or not isinstance(document, str) or not re.fullmatch("[a-f0-9]{64}", document)
            or not isinstance(nodes, list) or len(nodes) != len(fields)
            or not all(type(n) is int and n > 0 for n in nodes) or len(set(nodes)) != len(nodes)):
        return
    for candidate, node in zip(candidates, nodes, strict=True):
        menu.fingerprints[candidate.id].update(
            backend_node_id=node, backend_document=document, isolated_plain_field=True,
        )
