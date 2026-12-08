"""Compose a semantic page snapshot from Chrome's accessibility tree, DOM and layout.

The output is the ``semantic_v2`` shape ``browser_driver.menu_from_semantic`` already reads (``page``,
``snapshot``, ``refs``, ``content_refs``), so the bridge, menus and receipts do not change with the
effector. The role, action, state, visibility and hiding rules follow CUA's
``cua-driver-core/src/browser/semantic.rs`` at d5373879 (``compose_accessibility_tree``,
``action_kinds``, ``ax_states``, ``classify_visibility``, ``statically_hidden``,
``remove_redundant_static_text``). Not ported, and therefore reported rather than assumed: page
occlusion, DOM-supplemented custom click targets, scroll and pointer actions, query ranking.

Only the main frame is observed. Child-frame content is counted in ``snapshot.omitted.child_frames``
and the snapshot is marked incomplete, never silently absent.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

#: computed styles requested from DOMSnapshot, in this order
STYLES = ("display", "visibility", "opacity", "pointer-events", "cursor", "position")
#: CUA's DEFAULT_SEMANTIC_NODE_BUDGET and MAX_SEMANTIC_TEXT_CHARS
REF_BUDGET = 300
MAX_TEXT = 1000
NEAR_VIEWPORT_MARGIN = 1000.0
#: browser-use 0.13.14 dom/enhanced_snapshot.py _SENSITIVE_INPUT_TYPES/_AUTOCOMPLETE_PREFIXES, the rule
#: jevdual.menu applies today. Chrome reports a password's value as one bullet per character, so the
#: whole value is withheld, length included.
SENSITIVE_INPUT_TYPES = frozenset({"password", "file", "hidden"})
SENSITIVE_AUTOCOMPLETE_PREFIXES = ("cc-", "one-time-code")

_CLICK_ROLES = frozenset({
    "button", "link", "checkbox", "radio", "switch", "tab", "menuitem", "menuitemcheckbox",
    "menuitemradio", "option", "treeitem", "slider", "spinbutton", "combobox", "listbox", "summary",
})
_OVERLAY_ROLES = frozenset({"dialog", "alertdialog", "menu", "listbox"})
_KEPT_STATES = ("checked", "disabled", "editable", "expanded", "focused", "focusable", "pressed", "required",
                "selected")
_CONTENT_ROLES = frozenset({"statictext", "heading", "link", "listitem", "cell", "paragraph"})
_ZERO_WIDTH = dict.fromkeys(map(ord, "﻿\u200b‌‍⁠   "), " ")


@dataclass
class DomMeta:
    tag: str
    attrs: dict[str, str]
    order: int
    hidden: bool
    transparent: bool
    in_overlay: bool = False
    fixed: bool = False
    display_contents: bool = False
    aria_disabled: bool = False
    parent_backend: int | None = None
    child_backends: tuple[int, ...] = ()


@dataclass
class Layout:
    bounds: tuple[float, float, float, float] | None
    styles: dict[str, str] = field(default_factory=dict)


def _attributes(node: dict[str, Any]) -> dict[str, str]:
    raw = node.get("attributes") or []
    return {str(raw[i]).lower(): str(raw[i + 1]) for i in range(0, len(raw) - 1, 2)}


def _hiding_style(prop: str, value: str) -> bool:
    value = value.strip().removesuffix("!important").strip().lower()
    prop = prop.strip().lower()
    if prop == "display":
        # display:contents removes only the element's own box, never hiding visible children (#6314).
        return value == "none"
    if prop == "visibility":
        return value == "hidden"
    if prop == "opacity":
        try:
            return float(value) <= 0
        except ValueError:
            return False
    return False


def _style_value(inline: list[tuple[str, str]], prop: str) -> str:
    found = ""
    for p, v in inline:
        if p.strip().lower() == prop:
            found = v.strip().removesuffix("!important").strip().lower()
    return found


def _inline(attrs: dict[str, str]) -> list[tuple[str, str]]:
    out = []
    for declaration in attrs.get("style", "").split(";"):
        if ":" in declaration:
            prop, _, value = declaration.partition(":")
            out.append((prop, value))
    return out


def dom_index(document: dict[str, Any]) -> dict[int, DomMeta]:
    """Main-frame elements by backend node id, in document order (semantic.rs build_dom_index)."""
    index: dict[int, DomMeta] = {}
    order = 0

    def walk(
        node: dict[str, Any],
        hidden: bool,
        transparent: bool,
        in_overlay: bool,
        fixed: bool,
        aria_disabled: bool,
        parent_backend: int | None,
    ) -> int | None:
        nonlocal order
        tag = str(node.get("nodeName") or "").lower()
        attrs = _attributes(node)
        inline = _inline(attrs)
        hidden = hidden or "hidden" in attrs or attrs.get("aria-hidden") == "true" or any(
            _hiding_style(p, v) for p, v in inline
        )
        transparent = transparent or any(p.strip().lower() == "opacity" and _hiding_style(p, v)
                                         for p, v in inline)
        display_contents = _style_value(inline, "display") == "contents"
        node_fixed = fixed or _style_value(inline, "position") == "fixed"
        node_aria_disabled = aria_disabled or attrs.get("aria-disabled", "").strip().lower() == "true"
        is_overlay = not hidden and (
            attrs.get("role", "").strip().lower() in _OVERLAY_ROLES
            or attrs.get("aria-modal", "").strip().lower() == "true"
            or (tag == "dialog" and "open" in attrs)
        )
        node_in_overlay = (in_overlay or is_overlay) and not hidden
        backend = node.get("backendNodeId")
        my_backend = backend if isinstance(backend, int) else None
        if my_backend is not None:
            index[my_backend] = DomMeta(
                tag,
                attrs,
                order,
                hidden,
                transparent,
                in_overlay=node_in_overlay,
                fixed=node_fixed,
                display_contents=display_contents,
                aria_disabled=node_aria_disabled,
                parent_backend=parent_backend,
            )
            order += 1
        next_parent = my_backend if my_backend is not None else parent_backend
        child_ids: list[int] = []
        for child in node.get("children") or []:
            cid = walk(child, hidden, transparent, node_in_overlay, node_fixed, node_aria_disabled, next_parent)
            if cid is not None:
                child_ids.append(cid)
        for shadow in node.get("shadowRoots") or []:
            if shadow.get("shadowRootType") != "user-agent":
                cid = walk(shadow, hidden, transparent, node_in_overlay, node_fixed, node_aria_disabled, next_parent)
                if cid is not None:
                    child_ids.append(cid)
        # contentDocument belongs to a child frame: not observed here
        if my_backend is not None and child_ids:
            index[my_backend].child_backends = tuple(child_ids)
        return my_backend

    walk(document.get("root") or {}, False, False, False, False, False, None)
    return index


def layout_index(snapshot: dict[str, Any]) -> dict[int, Layout]:
    strings = snapshot.get("strings") or []
    documents = snapshot.get("documents") or []
    if not documents:
        return {}
    doc = documents[0]  # the main frame's document
    backend_ids = (doc.get("nodes") or {}).get("backendNodeId") or []
    layout = doc.get("layout") or {}
    out: dict[int, Layout] = {}
    for j, node_index in enumerate(layout.get("nodeIndex") or []):
        if not 0 <= node_index < len(backend_ids):
            continue
        bounds = (layout.get("bounds") or [])[j] if j < len(layout.get("bounds") or []) else None
        styles = {}
        row = (layout.get("styles") or [])[j] if j < len(layout.get("styles") or []) else []
        for name, idx in zip(STYLES, row, strict=False):
            if isinstance(idx, int) and 0 <= idx < len(strings):
                styles[name] = strings[idx]
        out[backend_ids[node_index]] = Layout(
            tuple(bounds[:4]) if isinstance(bounds, list) and len(bounds) >= 4 else None, styles
        )
    return out


def _clean(value: Any) -> str | None:
    if isinstance(value, bool):
        value = str(value).lower()
    elif isinstance(value, (int, float)):
        value = str(value)
    if not isinstance(value, str):
        return None
    text = " ".join(value.translate(_ZERO_WIDTH).split())
    text = "".join(" " if "" <= ch <= "" else ch for ch in text)
    return text[:MAX_TEXT] or None


def _ax_value(prop: Any) -> Any:
    return prop.get("value") if isinstance(prop, dict) else None


def _states(node: dict[str, Any]) -> dict[str, Any]:
    out = {}
    for prop in node.get("properties") or []:
        name = prop.get("name")
        if name in _KEPT_STATES:
            out[name] = _ax_value(prop.get("value"))
    return out


def _visibility(
    dom: DomMeta | None,
    layout: Layout | None,
    viewport: tuple[float, float, float, float] | None,
    *,
    is_fixed: bool = False,
    fallback_bounds: tuple[float, float, float, float] | None = None,
) -> str:
    own_bounds = layout.bounds if layout is not None else None
    own_rendered = own_bounds is not None and own_bounds[2] > 0 and own_bounds[3] > 0
    bounds = own_bounds if own_rendered else fallback_bounds
    rendered = bounds is not None and bounds[2] > 0 and bounds[3] > 0
    if (dom is not None and (dom.transparent or (dom.hidden and not rendered))) or (
        layout is not None and any(_hiding_style(p, v) for p, v in layout.styles.items())
    ):
        return "css_hidden"
    if not rendered:
        return "unknown" if layout is None else "no_layout"
    if viewport is None:
        return "unknown"
    x, y, w, h = bounds  # type: ignore[misc]
    vx, vy, vw, vh = viewport

    def meets(m: float) -> bool:
        return x < vx + vw + m and x + w > vx - m and y < vy + vh + m and y + h > vy - m

    if meets(0):
        return "in_viewport"
    # Exclude scroll-unreachable off-screen chrome (#6635): negative document coordinates
    # cannot be scrolled above/left of (0, 0), and fixed elements outside the viewport stay off-screen.
    if x + w <= 0 or y + h <= 0:
        return "unreachable_offscreen"
    if is_fixed:
        return "unreachable_offscreen"
    return "near_viewport" if meets(NEAR_VIEWPORT_MARGIN) else "offscreen"


def _actions(role: str, dom: DomMeta | None, states: dict[str, Any]) -> list[str]:
    if states.get("disabled") is True or (dom is not None and ("disabled" in dom.attrs or dom.aria_disabled)):
        return []
    actions = ["click"] if role in _CLICK_ROLES else []
    tag = dom.tag if dom else ""
    editable = states.get("editable")
    editable = editable is True or (isinstance(editable, str) and editable != "false") or (
        dom is not None and dom.attrs.get("contenteditable", "x").lower() in ("", "true")
    )
    if tag == "input" and dom is not None and dom.attrs.get("type", "").lower() == "file":
        actions.append("upload")
    elif role in ("textbox", "searchbox") or tag in ("input", "textarea") or editable:
        actions.append("type")
    return actions


def _sensitive(dom: DomMeta | None) -> bool:
    if dom is None or dom.tag != "input":
        return False
    # HTML autocomplete is a whitespace-separated token list. Section and address-mode tokens may
    # precede the field token; checking only the prefix exposes valid billing/shipping fields.
    tokens = dom.attrs.get("autocomplete", "").lower().split()
    return dom.attrs.get("type", "").lower() in SENSITIVE_INPUT_TYPES or any(
        token.startswith(SENSITIVE_AUTOCOMPLETE_PREFIXES) for token in tokens
    )


@dataclass(frozen=True)
class Composed:
    semantic: dict[str, Any]
    #: ref -> backend DOM node id, for the caller's identity binding
    backend: dict[str, int]


def compose(
    *, snapshot_id: str, url: str, ax: dict[str, Any], document: dict[str, Any], dom_snapshot: dict[str, Any],
    metrics: dict[str, Any], child_frames: int,
) -> Composed:
    dom = dom_index(document)
    layout = layout_index(dom_snapshot)
    vp = metrics.get("cssVisualViewport") or metrics.get("cssLayoutViewport") or {}
    viewport = (
        (float(vp.get("pageX", 0)), float(vp.get("pageY", 0)), float(vp["clientWidth"]), float(vp["clientHeight"]))
        if "clientWidth" in vp and "clientHeight" in vp else None
    )
    nodes = ax.get("nodes")
    if not isinstance(nodes, list):
        return Composed({"status": "ok", "page": {"url": url},
                         "snapshot": {"id": snapshot_id, "complete": False}, "refs": []}, {})
    names = {n.get("nodeId"): _clean(_ax_value(n.get("name"))) for n in nodes if isinstance(n, dict)}
    ax_by_id = {n.get("nodeId"): n for n in nodes if isinstance(n, dict) and n.get("nodeId")}
    fixed_cache: dict[int, bool] = {}

    def is_fixed_node(backend: int | None) -> bool:
        if backend is None:
            return False
        if backend in fixed_cache:
            return fixed_cache[backend]
        seen: list[int] = []
        cur: int | None = backend
        result = False
        while cur is not None and cur not in fixed_cache and len(seen) < 128:
            seen.append(cur)
            m = dom.get(cur)
            lay = layout.get(cur)
            if (m is not None and m.fixed) or (
                lay is not None and lay.styles.get("position", "").strip().lower() == "fixed"
            ):
                result = True
                break
            cur = m.parent_backend if m is not None else None
        if cur is not None and cur in fixed_cache:
            result = fixed_cache[cur]
        for bid in seen:
            fixed_cache[bid] = result
        return result

    contents_bounds_cache: dict[int, tuple[float, float, float, float] | None] = {}

    def contents_fallback_bounds(backend: int | None) -> tuple[float, float, float, float] | None:
        if backend is None:
            return None
        m = dom.get(backend)
        lay = layout.get(backend)
        is_contents = (m is not None and m.display_contents) or (
            lay is not None and lay.styles.get("display", "").strip().lower() == "contents"
        )
        if not is_contents or m is None:
            return None
        if backend in contents_bounds_cache:
            return contents_bounds_cache[backend]
        # Union visible descendant boxes so display:contents wrappers inherit rendered geometry (#6314).
        stack = list(m.child_backends)
        visited: set[int] = {backend}
        min_x = min_y = float("inf")
        max_x = max_y = float("-inf")
        found = False
        while stack and len(visited) < 256:
            cid = stack.pop()
            if cid in visited:
                continue
            visited.add(cid)
            cm = dom.get(cid)
            clay = layout.get(cid)
            if cm is not None and (cm.hidden or cm.transparent):
                continue
            if clay is not None and any(_hiding_style(p, v) for p, v in clay.styles.items()):
                continue
            if clay is not None and clay.bounds is not None and clay.bounds[2] > 0 and clay.bounds[3] > 0:
                bx, by, bw, bh = clay.bounds
                min_x = min(min_x, bx)
                min_y = min(min_y, by)
                max_x = max(max_x, bx + bw)
                max_y = max(max_y, by + bh)
                found = True
            elif cm is not None and cm.child_backends:
                stack.extend(cm.child_backends)
        result = (min_x, min_y, max_x - min_x, max_y - min_y) if found else None
        contents_bounds_cache[backend] = result
        return result

    ax_overlay_cache: dict[str, bool] = {}

    def in_ax_overlay(node_id: Any) -> bool:
        if not isinstance(node_id, str):
            return False
        if node_id in ax_overlay_cache:
            return ax_overlay_cache[node_id]
        trail: list[str] = []
        cur: Any = node_id
        found = False
        while isinstance(cur, str) and cur not in ax_overlay_cache and len(trail) < 128:
            trail.append(cur)
            ax_node = ax_by_id.get(cur)
            if ax_node is None:
                break
            ax_role = (_clean(_ax_value(ax_node.get("role"))) or "").lower()
            if ax_role in _OVERLAY_ROLES:
                found = True
                break
            cur = ax_node.get("parentId")
        if isinstance(cur, str) and cur in ax_overlay_cache:
            found = ax_overlay_cache[cur]
        for nid in trail:
            ax_overlay_cache[nid] = found
        return found

    title = None
    composed = []
    for fallback, node in enumerate(nodes):
        if not isinstance(node, dict) or node.get("ignored") is True or not node.get("nodeId"):
            continue
        role = (_clean(_ax_value(node.get("role"))) or "unknown").lower()
        if role == "inlinetextbox":
            continue
        name = names.get(node["nodeId"])
        if role in ("rootwebarea", "webarea"):
            title = title or name
        if role in ("statictext", "text") and (name is None or names.get(node.get("parentId")) == name):
            continue  # semantic.rs remove_redundant_static_text
        backend = node.get("backendDOMNodeId")
        if isinstance(backend, int) and backend not in dom:
            # The node lies in a user-agent shadow tree: a control's own internals, such as an input's
            # inner editor and its text. They are part of the host control, never candidates or labels;
            # a password's inner text is one bullet per character. Observed on Chrome 156, 2026-10-31.
            continue
        meta = dom.get(backend) if isinstance(backend, int) else None
        lay = layout.get(backend) if isinstance(backend, int) else None
        states = _states(node)
        value = None if _sensitive(meta) else _clean(_ax_value(node.get("value")))
        vis = _visibility(
            meta,
            lay,
            viewport,
            is_fixed=is_fixed_node(backend if isinstance(backend, int) else None),
            fallback_bounds=contents_fallback_bounds(backend if isinstance(backend, int) else None),
        )
        composed.append({
            "order": meta.order if meta else len(dom) + fallback,
            "backend": backend if isinstance(backend, int) else None,
            "role": role, "name": name, "value": value, "states": states,
            "visibility": vis,
            "actions": _actions(role, meta, states),
            "in_overlay": bool((meta is not None and meta.in_overlay) or in_ax_overlay(node.get("nodeId"))),
        })
    composed.sort(key=lambda n: n["order"])
    visible = [n for n in composed if n["visibility"] not in ("css_hidden", "unreachable_offscreen")]
    actionable = [n for n in visible if n["actions"] and n["backend"] is not None]
    # Prioritize controls inside open overlays/dialogs/menus ahead of background page controls
    # before REF_BUDGET truncation (#6524). Relative DOM order within each group is preserved.
    prioritized = [n for n in actionable if n["in_overlay"]] + [n for n in actionable if not n["in_overlay"]]
    refs, backend_of = [], {}
    for i, n in enumerate(prioritized[:REF_BUDGET], start=1):
        ref = f"{snapshot_id}:{i}"
        backend_of[ref] = n["backend"]
        entry = {"ref": ref, "role": n["role"], "name": n["name"], "actions": n["actions"],
                 "states": n["states"], "visibility": n["visibility"], "backend_node_id": n["backend"]}
        if n["value"] is not None:
            entry["value"] = n["value"]
        refs.append(entry)
    content = [{"role": n["role"], "name": n["name"]} for n in visible
               if n["name"] and n["role"] in _CONTENT_ROLES]
    omitted = {
        "css_hidden": sum(1 for n in composed if n["visibility"] == "css_hidden"),
        "unreachable_offscreen": sum(1 for n in composed if n["visibility"] == "unreachable_offscreen"),
        "offscreen": sum(1 for n in visible if n["visibility"] == "offscreen"),
        "no_layout": sum(1 for n in visible if n["visibility"] == "no_layout"),
        "unknown": sum(1 for n in visible if n["visibility"] == "unknown"),
        "budget": max(0, len(actionable) - REF_BUDGET),
        "child_frames": child_frames,
        "custom_controls_unobserved": 1,  # semantic.rs supplement_dom_actions and occlusion are not ported
    }
    return Composed(
        {
            "status": "ok",
            "page": {"url": url, "title": title or ""},
            "snapshot": {"id": snapshot_id, "complete": False,
                         "omitted": omitted},
            "refs": refs,
            "content_refs": content,
        },
        backend_of,
    )
