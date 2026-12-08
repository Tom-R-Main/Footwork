"""The bounded native-button activation route, not CUA's pointer/mouse event sequence.

Only directly named, plain ``button[type=button]`` controls are qualified. The DOM snapshot supplies
the entire bounded fingerprint; the isolated-world function compares it immediately before native
activation. No host-supplied script, selector replacement, pointer fallback or retry is exposed.
"""

from __future__ import annotations

import json
import unicodedata
from dataclasses import dataclass
from typing import Any

from .snapshot import _clean

ROUTE = "dom_event_native_button"
MAX_FINGERPRINT = 8192
MAX_ATTRIBUTES = 64
MAX_ANCESTORS = 64
MAX_TEXT_NODES = 128

_ARIA_CLICK_ROLES = frozenset({"button", "menuitem", "tab"})
_DISALLOWED_ARIA_TAGS = frozenset({
    "button", "input", "select", "textarea", "form", "iframe", "object", "embed", "script", "style",
})
_INTERACTIVE_DESCENDANT_TAGS = frozenset({"button", "input", "select", "textarea", "form"})


@dataclass(frozen=True)
class ButtonTarget:
    fingerprint_json: str

    def argument(self) -> dict[str, Any]:
        return json.loads(self.fingerprint_json)


def _has_interactive_descendant(children: list[dict[str, Any]]) -> bool:
    stack = list(children)
    seen = 0
    while stack:
        seen += 1
        if seen > MAX_TEXT_NODES:
            return True
        child = stack.pop()
        if child.get("shadowRoots"):
            return True
        if child.get("nodeType") == 1:
            ctag = str(child.get("nodeName") or "").lower()
            if ctag in _INTERACTIVE_DESCENDANT_TAGS:
                return True
            if ctag == "a":
                raw = child.get("attributes") or []
                if any(str(raw[i]).lower() == "href" for i in range(0, len(raw) - 1, 2)):
                    return True
        stack.extend(child.get("children") or [])
    return False


def button_targets(document: dict[str, Any], refs: list[dict[str, Any]], backend: dict[str, int]) -> dict[int, ButtonTarget]:
    """Extract directly named plain ``button[type=button]`` and qualified main-document ARIA
    ``button``/``menuitem``/``tab`` controls whose complete direct name matches the offered AX label."""
    offered = {backend[r["ref"]]: r for r in refs if r.get("ref") in backend}
    out = {}

    def attrs(node):
        raw = node.get("attributes") or []
        if len(raw) > MAX_ATTRIBUTES * 2 or sum(len(str(v)) for v in raw) > MAX_FINGERPRINT:
            return None
        return sorted([[str(raw[i]), str(raw[i + 1])] for i in range(0, len(raw) - 1, 2)])

    def walk(node, ancestors):
        tag = str(node.get("nodeName") or "").lower()
        attributes = attrs(node)
        if attributes is None or len(ancestors) > MAX_ANCESTORS:
            return
        mapping = dict(attributes)
        lower_mapping = {k.lower(): v for k, v in attributes}
        children = node.get("children") or []
        row = offered.get(node.get("backendNodeId"))
        row_disabled = bool((row.get("states") or {}).get("disabled")) if isinstance(row, dict) else False
        aria_disabled_here = (
            lower_mapping.get("aria-disabled", "").strip().lower() == "true"
            or any(
                any(str(k).lower() == "aria-disabled" and str(v).strip().lower() == "true" for k, v in a["attrs"])
                for a in ancestors
            )
        )
        if row is not None and not row_disabled and not aria_disabled_here and tag == "button" and mapping.get("type", "").lower() == "button":
            blocked = {"role", "aria-labelledby", "form", "popovertarget", "command", "commandfor"}
            pieces = [str(c.get("nodeValue") or "") for c in children if c.get("nodeType") == 3]
            if len(children) > MAX_TEXT_NODES or sum(map(len, pieces)) > MAX_FINGERPRINT:
                return
            text = "".join(pieces)
            raw_name = mapping.get("aria-label", text)
            bad_char = any(unicodedata.category(c) in {"Cf", "Co", "Cc"} and c not in "\t\n\r" for c in raw_name)
            name = _clean(raw_name)
            form = any(a["tag"] == "form" for a in ancestors)
            if (not blocked.intersection(mapping) and not form and not bad_char
                    and not any(c.get("nodeType") == 1 for c in children)
                    and not node.get("shadowRoots") and name and len(name) <= 120
                    and name == row.get("name") and row.get("role") == "button"
                    and "click" in (row.get("actions") or [])):
                fingerprint = {"tag": tag, "attrs": attributes, "text": text, "ancestors": ancestors}
                encoded = json.dumps(fingerprint, ensure_ascii=False, separators=(",", ":"))
                if len(encoded.encode()) <= MAX_FINGERPRINT:
                    out[node["backendNodeId"]] = ButtonTarget(encoded)
        elif (row is not None and not row_disabled and not aria_disabled_here
              and tag not in _DISALLOWED_ARIA_TAGS
              and not (tag == "a" and "href" in lower_mapping)):
            aria_role = lower_mapping.get("role", "").strip().lower()
            if aria_role in _ARIA_CLICK_ROLES and row.get("role") == aria_role and "click" in (row.get("actions") or []):
                blocked_aria = {"aria-labelledby", "form", "popovertarget", "command", "commandfor"}
                pieces = [str(c.get("nodeValue") or "") for c in children if c.get("nodeType") == 3]
                if len(children) > MAX_TEXT_NODES or sum(map(len, pieces)) > MAX_FINGERPRINT:
                    return
                text = "".join(pieces)
                has_aria_label = "aria-label" in lower_mapping
                raw_name = lower_mapping["aria-label"] if has_aria_label else text
                bad_char = any(unicodedata.category(c) in {"Cf", "Co", "Cc"} and c not in "\t\n\r" for c in raw_name)
                name = _clean(raw_name)
                form = any(a["tag"] == "form" for a in ancestors)
                children_ok = (
                    not _has_interactive_descendant(children)
                    if has_aria_label
                    else not any(c.get("nodeType") == 1 for c in children)
                )
                if (not blocked_aria.intersection(lower_mapping) and not form and not bad_char
                        and children_ok and not node.get("shadowRoots")
                        and name and len(name) <= 120 and name == row.get("name")):
                    fingerprint = {
                        "tag": tag, "attrs": attributes, "text": text, "ancestors": ancestors,
                        "aria_role": aria_role, "has_aria_label": has_aria_label,
                    }
                    encoded = json.dumps(fingerprint, ensure_ascii=False, separators=(",", ":"))
                    if len(encoded.encode()) <= MAX_FINGERPRINT:
                        out[node["backendNodeId"]] = ButtonTarget(encoded)
        next_ancestors = [*ancestors, {"tag": tag, "attrs": attributes}] if node.get("nodeType") == 1 else ancestors
        for child in children:
            walk(child, next_ancestors)
        # Shadow roots and contentDocument belong to unsupported naming/frame scopes.

    walk(document.get("root") or {}, [])
    return out


# Numeric execution context IDs can be reused by another renderer. This single private slot is
# replaced on observation, never action; retaining both document and root also rejects document.open
# when Chrome preserves the Document/global/context but replaces its root element.
MARK_DOCUMENT = r"""function(key, token) {
    if (!document.documentElement) return {status: 'document_unavailable'};
    const marker = Object.freeze({token, document, root: document.documentElement});
    Object.defineProperty(globalThis, key, {value: marker, writable: true, configurable: false});
    return {status: 'document_marked', token};
}"""


# The object is resolved into the observation's existing isolated context. The marker proves that
# its numeric ID still names the observed realm/document/root, rather than a new renderer's world.
# Validation and activation share this synchronous turn. Page click handlers still execute and can
# have arbitrary effects; the acknowledgement establishes no business postcondition.
ACTIVATE = r"""function(expected, key, token) {
    const reject = code => ({status: 'refused', code});
    try {
        const marker = Object.getOwnPropertyDescriptor(globalThis, key)?.value;
        if (!marker || marker.token !== token || marker.document !== document
            || !marker.root || marker.root !== document.documentElement || !Object.isFrozen(marker))
            return reject('document_changed');
        let budget = 8192;
        const take = value => {
            budget -= value.length;
            if (budget < 0) throw new Error('fingerprint bound');
            return value;
        };
        const attrNames = Element.prototype.getAttributeNames;
        const attr = Element.prototype.getAttribute;
        const attributes = node => {
            if (node.attributes.length > 64) throw new Error('attribute bound');
            return attrNames.call(node).sort().map(name => [take(name), take(attr.call(node, name))]);
        };
        if (!this.isConnected || this.ownerDocument !== document || Node.prototype.getRootNode.call(this) !== document)
            return reject('stale_ref');
        const isAria = typeof expected.aria_role === 'string';
        let ariaRole = null;
        if (isAria) {
            ariaRole = (attr.call(this, 'role') || '').trim().toLowerCase();
            if (!['button', 'menuitem', 'tab'].includes(ariaRole) || ariaRole !== expected.aria_role)
                return reject('button_changed');
            if (this.localName !== expected.tag || this.localName === 'button' || this.shadowRoot !== null
                || Element.prototype.closest.call(this, 'form')
                || (this.localName === 'a' && Element.prototype.hasAttribute.call(this, 'href')))
                return reject('button_changed');
            for (const name of ['aria-labelledby', 'form', 'popovertarget', 'command', 'commandfor'])
                if (Element.prototype.hasAttribute.call(this, name)) return reject('button_changed');
            if (expected.has_aria_label) {
                if (!Element.prototype.hasAttribute.call(this, 'aria-label')) return reject('button_changed');
                if (Element.prototype.querySelector.call(this, 'a[href],button,input,select,textarea,form'))
                    return reject('button_changed');
            } else if (this.childElementCount !== 0) {
                return reject('button_changed');
            }
        } else {
            if (this.localName !== 'button' || attr.call(this, 'type')?.toLowerCase() !== 'button'
                || this.childElementCount !== 0 || this.shadowRoot !== null || this.form !== null)
                return reject('button_changed');
            for (const name of ['role', 'aria-labelledby', 'form', 'popovertarget', 'command', 'commandfor'])
                if (Element.prototype.hasAttribute.call(this, name)) return reject('button_changed');
        }
        if (Element.prototype.matches.call(this, ':disabled')
            || Element.prototype.closest.call(this, '[inert], [aria-disabled="true"], [aria-hidden="true"]'))
            return reject('button_disabled');
        const isVis = el => Element.prototype.checkVisibility.call(el, {checkOpacity: true, checkVisibilityCSS: true});
        if (!isVis(this)) {
            const cs = getComputedStyle(this);
            const isContents = cs.display === 'contents' && cs.visibility !== 'hidden' && parseFloat(cs.opacity) > 0;
            let contentsVis = false;
            if (isContents) {
                for (const child of this.children) {
                    if (isVis(child)) { contentsVis = true; break; }
                }
                if (!contentsVis && this.parentElement && isVis(this.parentElement)) {
                    const range = document.createRange();
                    range.selectNodeContents(this);
                    const rect = range.getBoundingClientRect();
                    contentsVis = rect.width > 0 && rect.height > 0;
                }
            }
            if (!contentsVis) return reject('button_hidden');
        }
        for (const pseudo of ['::before', '::after']) {
            const content = getComputedStyle(this, pseudo).content;
            if (!['none', 'normal', '""', "''"].includes(content)) return reject('button_changed');
        }
        const ancestors = [];
        for (let p = this.parentElement; p; p = p.parentElement) {
            ancestors.unshift({tag: take(p.localName), attrs: attributes(p)});
            if (ancestors.length > 64) return reject('button_changed');
        }
        if (this.childNodes.length > 128) return reject('button_changed');
        let text = '';
        for (const child of this.childNodes) {
            if (child.nodeType === Node.TEXT_NODE) {
                if (child.length > budget) return reject('button_changed');
                text += take(child.data);
            }
        }
        const actual = isAria
            ? {tag: take(this.localName), attrs: attributes(this), text, ancestors, aria_role: ariaRole,
               has_aria_label: Boolean(expected.has_aria_label)}
            : {tag: take(this.localName), attrs: attributes(this), text, ancestors};
        if (JSON.stringify(actual) !== JSON.stringify(expected)) return reject('button_changed');
    } catch (_) {
        return reject('button_validation_unavailable');
    }
    HTMLElement.prototype.click.call(this);
    return {status: 'invoked'};
}"""
