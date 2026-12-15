"""Read-only filmed locate and exact under-pointer synthetic DOM click over direct CDP.

Both functions execute in the observation's pinned isolated world (out of reach of page-world
prototype overrides) and verify the frozen private document marker established during snapshot
observation. Nothing scrolls into view, brings the browser or tab to the foreground, substitutes a
hover-only action, falls back to element center, guesses by label, or retries.
"""

from __future__ import annotations

import json
import math
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

FILMED_ROUTE = "dom_event_filmed_pointer"
MAX_FINGERPRINT = 8192
MAX_TEXT_NODES = 128
SCALE_TOLERANCE = 1e-3

HOVER_EVENTS = frozenset({
    "pointerover",
    "pointerenter",
    "mouseover",
    "mouseenter",
    "pointermove",
    "mousemove",
})
PRESS_EVENTS = frozenset({"pointerdown", "mousedown", "pointerup", "mouseup"})
UNFOCUSED_NOTE = (
    ". The press moved no focus: the element a press would focus holds the ref's node and is not "
    "part of it. Click that element to focus it"
)

_HIT_VALUES = frozenset({"target", "descendant", "other", "none"})
_PRE_SEND_STOP_CODES = frozenset({
    "document_changed",
    "frame_mismatch",
    "detached",
    "document_hidden",
    "target_disabled",
    "target_hidden",
    "target_changed",
    "invalid_filmed_point",
    "not_under_pointer",
})


def _finite_number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    result = float(value)
    return result if math.isfinite(result) else None


def parse_point(value: Any) -> tuple[float, float] | None:
    """Parse ``(x, y)``, ``[x, y]`` or ``{"x": x, "y": y}`` of finite numbers; else None."""
    if isinstance(value, Mapping):
        if "x" not in value or "y" not in value:
            return None
        x = _finite_number(value.get("x"))
        y = _finite_number(value.get("y"))
    elif isinstance(value, (tuple, list)) and len(value) == 2:
        x = _finite_number(value[0])
        y = _finite_number(value[1])
    else:
        return None
    if x is None or y is None:
        return None
    return (x, y)


def _quad_center_of(box_model: Any, quad_name: str) -> tuple[float, float] | None:
    if not isinstance(box_model, Mapping):
        return None
    model = box_model.get("model")
    if not isinstance(model, Mapping):
        return None
    quad = model.get(quad_name)
    if not isinstance(quad, list) or len(quad) < 8:
        return None
    nums = [_finite_number(v) for v in quad[:8]]
    if any(n is None for n in nums):
        return None
    xs = (nums[0], nums[2], nums[4], nums[6])
    ys = (nums[1], nums[3], nums[5], nums[7])
    return (sum(xs) / 4.0, sum(ys) / 4.0)  # type: ignore[arg-type]


def border_center(box_model: Any) -> tuple[float, float] | None:
    """Center of the border quad from ``DOM.getBoxModel``, falling back to content quad."""
    return _quad_center_of(box_model, "border") or _quad_center_of(box_model, "content")


def viewport_scale(metrics: Any) -> tuple[float | None, float | None]:
    """Read finite ``(zoom, scale)`` from ``Page.getLayoutMetrics.cssVisualViewport``."""
    if not isinstance(metrics, Mapping):
        return (None, None)
    vp = metrics.get("cssVisualViewport")
    if not isinstance(vp, Mapping):
        return (None, None)
    return (_finite_number(vp.get("zoom")), _finite_number(vp.get("scale")))


def is_unit_viewport_scale(metrics: Any) -> tuple[bool, tuple[float | None, float | None]]:
    zoom, scale = viewport_scale(metrics)
    ok = (
        zoom is not None
        and scale is not None
        and abs(zoom - 1.0) <= SCALE_TOLERANCE
        and abs(scale - 1.0) <= SCALE_TOLERANCE
    )
    return ok, (zoom, scale)


@dataclass(frozen=True)
class FilmedTarget:
    """Bounded recipient identity captured at observation time for filmed under-pointer click."""

    fingerprint_json: str
    actions: tuple[str, ...]

    def argument(self) -> dict[str, Any]:
        return json.loads(self.fingerprint_json)


def _has_bad_control_char(text: str) -> bool:
    return any(unicodedata.category(c) in {"Cf", "Co", "Cc"} and c not in "\t\n\r" for c in text)


def _normalize_text(text: str) -> str:
    return " ".join(text.split())


def _collect_text(children: list[dict[str, Any]]) -> str | None:
    pieces: list[str] = []
    stack = list(reversed(children))
    seen = 0
    total = 0
    while stack:
        seen += 1
        if seen > MAX_TEXT_NODES:
            return None
        child = stack.pop()
        if child.get("shadowRoots") or child.get("contentDocument"):
            return None
        ntype = child.get("nodeType")
        if ntype == 3:
            val = str(child.get("nodeValue") or "")
            if _has_bad_control_char(val):
                return None
            total += len(val)
            if total > MAX_FINGERPRINT:
                return None
            pieces.append(val)
        elif ntype == 1:
            stack.extend(reversed(child.get("children") or []))
    return _normalize_text("".join(pieces))


def filmed_targets(
    document: dict[str, Any],
    refs: list[dict[str, Any]],
    backend: dict[str, int],
) -> dict[int, FilmedTarget]:
    """Build bounded recipient fingerprints for main-frame refs declaring click or type."""
    offered = {backend[r["ref"]]: r for r in refs if isinstance(r, dict) and r.get("ref") in backend}
    out: dict[int, FilmedTarget] = {}

    def walk(node: dict[str, Any], *, aria_disabled: bool, in_shadow: bool) -> None:
        raw_attrs = node.get("attributes") or []
        lower_attrs = {
            str(raw_attrs[i]).lower(): str(raw_attrs[i + 1])
            for i in range(0, len(raw_attrs) - 1, 2)
        }
        aria_disabled_here = aria_disabled or lower_attrs.get("aria-disabled", "").strip().lower() == "true"
        bid = node.get("backendNodeId")
        row = offered.get(bid) if isinstance(bid, int) else None
        if row is not None and node.get("nodeType") == 1:
            actions = tuple(str(a) for a in (row.get("actions") or ()))
            row_disabled = bool((row.get("states") or {}).get("disabled"))
            declared = "click" in actions or "type" in actions
            if declared and not row_disabled and not aria_disabled_here and "aria-labelledby" not in lower_attrs:
                tag = str(node.get("nodeName") or "").lower()
                aria_label = lower_attrs.get("aria-label")
                editable = "type" in actions
                text: str | None = None
                valid = True
                if aria_label is not None and _has_bad_control_char(aria_label):
                    valid = False
                if valid and not editable:
                    text = _collect_text(node.get("children") or [])
                    if text is None or _has_bad_control_char(text):
                        valid = False
                if valid:
                    fp = {
                        "tag": tag,
                        "role_attr": lower_attrs.get("role", "").strip().lower(),
                        "type_attr": lower_attrs.get("type", "").strip().lower(),
                        "id_attr": lower_attrs.get("id"),
                        "name_attr": lower_attrs.get("name"),
                        "aria_label": aria_label,
                        "href_attr": lower_attrs.get("href"),
                        "placeholder_attr": lower_attrs.get("placeholder"),
                        "check_text": not editable,
                        "text": text,
                        "check_pseudo": not editable,
                        "in_shadow": in_shadow,
                    }
                    encoded = json.dumps(fp, ensure_ascii=False, separators=(",", ":"))
                    if len(encoded.encode("utf-8")) <= MAX_FINGERPRINT:
                        out[bid] = FilmedTarget(encoded, actions)
        for child in node.get("children") or []:
            walk(child, aria_disabled=aria_disabled_here, in_shadow=in_shadow)
        for shadow in node.get("shadowRoots") or []:
            if shadow.get("shadowRootType") != "user-agent":
                walk(shadow, aria_disabled=aria_disabled_here, in_shadow=True)
        # contentDocument belongs to a child frame: never qualified here.

    walk(document.get("root") or {}, aria_disabled=False, in_shadow=False)
    return out


def build_locate_block(
    located: Any,
    box_center: tuple[float, float] | None,
    metrics: Any,
    *,
    expected_point: tuple[float, float] | None = None,
) -> dict[str, Any]:
    """Build the ``locate`` dict consumed by ``browser_driver.located_rect``.

    Returns plain ``dict`` objects (not MappingProxyType) so ``isinstance(locate, dict)`` checks in
    ``BrowserBridge`` succeed unchanged.
    """
    if not isinstance(located, Mapping) or located.get("status") != "ok":
        reason = located.get("reason") if isinstance(located, Mapping) else None
        return {"available": False, "reason": str(reason) if isinstance(reason, str) and reason else "unreadable"}

    def numbers(field: str, length: int) -> list[float] | None:
        raw = located.get(field)
        if not isinstance(raw, list) or len(raw) != length:
            return None
        parsed = [_finite_number(v) for v in raw]
        if any(v is None for v in parsed):
            return None
        return [v for v in parsed if v is not None]

    rect = numbers("rect", 4)
    hit = located.get("hit")
    if rect is None or hit not in _HIT_VALUES:
        return {"available": False, "reason": "unreadable"}
    if rect[2] <= 0.0 or rect[3] <= 0.0:
        return {"available": False, "reason": "no_box"}
    if located.get("transformed") is True:
        return {"available": False, "reason": "transformed"}

    inner = numbers("inner", 2)
    zoom, scale = viewport_scale(metrics)

    point_block: dict[str, Any] | None = None
    raw_point = located.get("point")
    if expected_point is not None and isinstance(raw_point, list) and len(raw_point) == 4:
        px = _finite_number(raw_point[0])
        py = _finite_number(raw_point[1])
        phit = raw_point[2]
        pcursor = raw_point[3] if isinstance(raw_point[3], str) else None
        if (
            px is not None
            and py is not None
            and abs(px - expected_point[0]) <= 1e-6
            and abs(py - expected_point[1]) <= 1e-6
            and phit in _HIT_VALUES
        ):
            point_block = {"x": px, "y": py, "hit": phit, "cursor": pcursor}

    raw_focus = located.get("focus")
    focused = raw_focus[0] if isinstance(raw_focus, list) and len(raw_focus) == 2 and isinstance(raw_focus[0], bool) else None
    page_focused = raw_focus[1] if isinstance(raw_focus, list) and len(raw_focus) == 2 and isinstance(raw_focus[1], bool) else None
    cursor = located.get("cursor")
    clipped = located.get("clipped")
    visibility = located.get("visibility")

    return {
        "available": True,
        "rect": {"x": rect[0], "y": rect[1], "width": rect[2], "height": rect[3]},
        "center": {"x": rect[0] + rect[2] / 2.0, "y": rect[1] + rect[3] / 2.0},
        "hit": hit,
        "cursor": cursor if isinstance(cursor, str) else None,
        "box_center": {"x": box_center[0], "y": box_center[1]} if box_center is not None else None,
        "viewport": {
            "width": inner[0] if inner is not None else None,
            "height": inner[1] if inner is not None else None,
            "zoom": zoom,
            "scale": scale,
        },
        "clipped": clipped if isinstance(clipped, bool) else None,
        "visibility_state": visibility if isinstance(visibility, str) else None,
        "focused": focused,
        "page_focused": page_focused,
        "world": "isolated",
        "filmed_delivery": True,
        "point": point_block,
    }


# Read-only isolated-world locate evaluated ON the resolved node.
# Checks the frozen private document marker and same main-frame document first, then reads geometry,
# clipping, transforms, visibility, cursor, focus, and optional exact point hit-test without
# scrolling, focusing, or dispatching anything.
LOCATE_NODE = r"""function(key, token, px, py) {
    const marker = Object.getOwnPropertyDescriptor(globalThis, key)?.value;
    if (!marker || marker.token !== token || marker.document !== document
        || !marker.root || marker.root !== document.documentElement || !Object.isFrozen(marker))
        return {status: 'refused', code: 'document_changed'};
    const node = this;
    if (!node || node.isConnected !== true)
        return {status: 'refused', code: 'stale_ref'};
    if (node.ownerDocument !== document)
        return {status: 'refused', code: 'frame_mismatch'};
    const doc = node.ownerDocument, view = doc.defaultView;
    if (!view) return {status: 'unavailable', reason: 'unreadable'};
    const r = Element.prototype.getBoundingClientRect.call(node);
    const x = r.left + r.width / 2, y = r.top + r.height / 2;
    const root = Node.prototype.getRootNode.call(node);
    const contains = (outer, inner) => Boolean(outer && inner && Node.prototype.contains.call(outer, inner));
    const probe = (qx, qy) => {
        const at = ('elementFromPoint' in root) ? root.elementFromPoint(qx, qy) : null;
        return !at ? 'none' : (at === node ? 'target' : (contains(node, at) ? 'descendant' : 'other'));
    };
    const cursor = (qx, qy) => {
        const at = ('elementFromPoint' in root) ? root.elementFromPoint(qx, qy) : null;
        if (!contains(node, at)) return null;
        return doc.pointerLockElement ? 'none' : view.getComputedStyle(at).cursor;
    };
    const up = (el) => el.assignedSlot || el.parentElement || (Node.prototype.getRootNode.call(el).host || null);
    const shows = (style) => style.overflowX === 'visible' && style.overflowY === 'visible';
    const free = (style) => (style.contain || 'none') === 'none'
        && (style.containerType || 'normal') === 'normal'
        && (style.contentVisibility || 'visible') === 'visible';
    const turned = (style) => {
        if ((style.rotate || 'none') !== 'none') return true;
        if ((style.offsetPath || 'none') !== 'none') return true;
        const scale = style.scale || 'none';
        if (scale !== 'none' && scale.split(' ').some((part) => !(Number(part) > 0))) return true;
        const t = style.transform || 'none';
        if (t === 'none') return false;
        if (!t.startsWith('matrix(')) return true;
        const m = t.slice(7, -1).split(',').map(Number);
        return !(m[0] > 0 && m[3] > 0 && Math.abs(m[1]) < 1e-6 && Math.abs(m[2]) < 1e-6);
    };
    const rootStyle = view.getComputedStyle(doc.documentElement);
    const bodyIsViewport = !!doc.body && shows(rootStyle) && free(rootStyle)
        && free(view.getComputedStyle(doc.body));
    let clipped = false, transformed = turned(view.getComputedStyle(node));
    for (let el = up(node); el; el = up(el)) {
        const style = view.getComputedStyle(el);
        if (turned(style)) transformed = true;
        if (clipped || el === doc.documentElement) continue;
        if (el === doc.body && bodyIsViewport) continue;
        if (shows(style)) continue;
        const b = Element.prototype.getBoundingClientRect.call(el);
        let left = b.left, top = b.top, width = b.width, height = b.height;
        if (typeof el.offsetWidth === 'number' && el.offsetWidth > 0 && el.offsetHeight > 0) {
            const sx = b.width / el.offsetWidth, sy = b.height / el.offsetHeight;
            left += el.clientLeft * sx; top += el.clientTop * sy;
            width = el.clientWidth * sx; height = el.clientHeight * sy;
        }
        clipped = r.left < left - 0.5 || r.top < top - 0.5
            || r.right > left + width + 0.5 || r.bottom > top + height + 0.5;
    }
    const point = (typeof px === 'number' && Number.isFinite(px) && typeof py === 'number' && Number.isFinite(py))
        ? [px, py, probe(px, py), cursor(px, py)] : null;
    const active = ('activeElement' in root) ? root.activeElement === node : false;
    return {
        status: 'ok',
        rect: [r.left, r.top, r.width, r.height],
        hit: probe(x, y),
        cursor: cursor(x, y),
        inner: [view.innerWidth, view.innerHeight],
        clipped,
        transformed,
        visibility: doc.visibilityState,
        focus: [active, doc.hasFocus() === true],
        point,
    };
}"""


# Exact under-pointer synthetic DOM click sequence evaluated ON the resolved node in the
# observation's isolated world. Proves the frozen private document marker, main-frame ownership,
# visibility, enabled state, recipient identity, exact received filmed_point, live hit and visible
# cursor immediately before delivery and re-verifies under-pointer hit, visibility and cursor before
# every single dispatched event and before focus. Never scrolls, focuses outside the target,
# substitutes hover-only, falls back to element center, or retries.
FILMED_CLICK = r"""function(expected, key, token, px, py) {
    let count = 0, last = '', retargeted = false, hidden = false, unfocused = false;
    const stop = (stopped) => ({complete: false, stopped, count, last, retargeted, hidden});
    const marker = Object.getOwnPropertyDescriptor(globalThis, key)?.value;
    if (!marker || marker.token !== token || marker.document !== document
        || !marker.root || marker.root !== document.documentElement || !Object.isFrozen(marker))
        return stop('document_changed');
    const el = this;
    if (!el || el.isConnected !== true) return stop('detached');
    if (el.ownerDocument !== document) return stop('frame_mismatch');
    const doc = el.ownerDocument, view = doc.defaultView;
    if (!view) return stop('document_changed');
    if (typeof px !== 'number' || typeof py !== 'number' || !Number.isFinite(px) || !Number.isFinite(py))
        return stop('invalid_filmed_point');
    const root = Node.prototype.getRootNode.call(el);
    const contains = (outer, inner) => Boolean(outer && inner && Node.prototype.contains.call(outer, inner));
    const isVis = (node) => {
        if (typeof Element.prototype.checkVisibility === 'function') {
            if (Element.prototype.checkVisibility.call(node, {
                checkOpacity: true, checkVisibilityCSS: true,
                opacityProperty: true, visibilityProperty: true,
            })) return true;
            const cs = view.getComputedStyle(node);
            if (cs.display === 'contents' && cs.visibility !== 'hidden' && parseFloat(cs.opacity) > 0) {
                for (const child of node.children) if (isVis(child)) return true;
                if (node.parentElement && isVis(node.parentElement)) {
                    const range = doc.createRange();
                    range.selectNodeContents(node);
                    const rr = range.getBoundingClientRect();
                    return rr.width > 0 && rr.height > 0;
                }
            }
            return false;
        }
        const cs = view.getComputedStyle(node);
        if (!cs) return true;
        if (cs.display === 'none' || cs.visibility === 'hidden') return false;
        if (cs.opacity !== undefined && cs.opacity !== '' && !(parseFloat(cs.opacity) > 0)) return false;
        return true;
    };
    try {
        if (doc.visibilityState !== 'visible') return stop('document_hidden');
        if (Element.prototype.matches.call(el, ':disabled')
            || Element.prototype.closest.call(el, '[inert], [aria-disabled="true"], [aria-hidden="true"]'))
            return stop('target_disabled');
        if (!isVis(el)) return stop('target_hidden');
        const attr = Element.prototype.getAttribute;
        if (!expected || typeof expected !== 'object') return stop('target_changed');
        if (expected.in_shadow ? (root === doc || !root.host) : root !== doc) return stop('target_changed');
        if (el.localName !== expected.tag) return stop('target_changed');
        if ((attr.call(el, 'role') || '').trim().toLowerCase() !== expected.role_attr) return stop('target_changed');
        if ((attr.call(el, 'type') || '').trim().toLowerCase() !== expected.type_attr) return stop('target_changed');
        if (attr.call(el, 'id') !== expected.id_attr) return stop('target_changed');
        if (attr.call(el, 'name') !== expected.name_attr) return stop('target_changed');
        if (attr.call(el, 'aria-label') !== expected.aria_label) return stop('target_changed');
        if (attr.call(el, 'href') !== expected.href_attr) return stop('target_changed');
        if (attr.call(el, 'placeholder') !== expected.placeholder_attr) return stop('target_changed');
        if (Element.prototype.hasAttribute.call(el, 'aria-labelledby')) return stop('target_changed');
        if (expected.check_pseudo) {
            for (const pseudo of ['::before', '::after']) {
                const content = view.getComputedStyle(el, pseudo).content;
                if (content !== undefined && !['none', 'normal', '""', "''"].includes(content))
                    return stop('target_changed');
            }
        }
        if (expected.check_text) {
            let budget = 8192, seen = 0, text = '';
            const stack = [];
            for (let i = el.childNodes.length - 1; i >= 0; i -= 1) stack.push(el.childNodes[i]);
            while (stack.length) {
                seen += 1;
                if (seen > 128) return stop('target_changed');
                const child = stack.pop();
                if (child.shadowRoot) return stop('target_changed');
                if (child.nodeType === 3) {
                    const data = String(child.data || '');
                    budget -= data.length;
                    if (budget < 0) return stop('target_changed');
                    text += data;
                } else if (child.nodeType === 1) {
                    for (let i = child.childNodes.length - 1; i >= 0; i -= 1) stack.push(child.childNodes[i]);
                }
            }
            if (text.replace(/\s+/g, ' ').trim() !== expected.text) return stop('target_changed');
        }
    } catch (_) {
        return stop('target_changed');
    }
    const aim = () => {
        if (doc.visibilityState !== 'visible' || !isVis(el)) return null;
        const q = Element.prototype.getBoundingClientRect.call(el);
        const h = ('elementFromPoint' in root) ? root.elementFromPoint(px, py) : null;
        if (!(q.width > 0 && q.height > 0 && px >= q.left && px <= q.right && py >= q.top && py <= q.bottom
              && h && contains(el, h))) return null;
        const c = doc.pointerLockElement ? 'none' : view.getComputedStyle(h).cursor;
        if (!(typeof c === 'string' && /^[a-z-]+$/.test(c) && c !== 'none')) { hidden = true; return null; }
        return h;
    };
    const first = aim();
    if (!first) return stop('not_under_pointer');
    let target = first;
    const sx = px + (view.screenX || 0), sy = py + (view.screenY || 0);
    const base = {
        bubbles: true, cancelable: true, composed: true, view,
        clientX: px, clientY: py, screenX: sx, screenY: sy, button: 0,
    };
    const DETACHED = {}, LEFT = {};
    const under = (receiver) => {
        if (el.isConnected !== true || el.ownerDocument !== document) throw DETACHED;
        const h = aim();
        if (!(h && contains(el, receiver) && contains(receiver, h))) throw LEFT;
        return h;
    };
    const send = (type, event) => {
        under(target);
        const kept = EventTarget.prototype.dispatchEvent.call(target, event);
        count += 1;
        last = type;
        return kept;
    };
    const P = (type, buttons, extra) => send(type, new view.PointerEvent(type, {
        ...base, buttons, pointerId: 1, pointerType: 'mouse', isPrimary: true,
        width: 1, height: 1, pressure: buttons ? 0.5 : 0, ...extra,
    }));
    const M = (type, buttons, extra) => send(type, new view.MouseEvent(type, { ...base, buttons, ...extra }));
    try {
        P('pointerover', 0);
        P('pointerenter', 0, { bubbles: false, cancelable: false });
        M('mouseover', 0);
        M('mouseenter', 0, { bubbles: false, cancelable: false });
        P('pointermove', 0);
        M('mousemove', 0);
        target = under(el);
        const compat = P('pointerdown', 1);
        const down = target;
        if (compat && M('mousedown', 1, { detail: 1 })) {
            under(target);
            const focusable = Element.prototype.closest.call(
                target,
                'a[href],button,input,select,textarea,summary,[tabindex],[contenteditable=""],[contenteditable="true"]'
            );
            if (focusable && focusable.isConnected && typeof focusable.focus === 'function') {
                if (!contains(el, focusable)) unfocused = true;
                else { under(focusable); focusable.focus({ preventScroll: true }); }
            }
        }
        target = under(el);
        P('pointerup', 0);
        const up = target;
        if (compat) M('mouseup', 0, { detail: 1 });
        let both = down;
        while (both && !contains(both, up)) both = both.parentElement;
        target = (both && contains(el, both)) ? both : el;
        M('click', 0, { detail: 1 });
    } catch (error) {
        if (error === DETACHED) return stop('detached');
        if (error === LEFT) return stop('left_pointer');
        throw error;
    }
    return {complete: true, stopped: null, count, last, retargeted, unfocused};
}"""
