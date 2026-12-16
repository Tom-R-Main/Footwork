"""Native desktop backend: Cua Driver window snapshots as System 1 menus, and a bridge that
dispatches a decision through the Driver with background delivery.

Cua Driver (MIT, ``external/cua/libs/cua-driver``; consumed as the ``cua-driver`` wheel) owns
capture, target identity, action dispatch and its ``ActionResult`` evidence. This module owns
what the browser side owns too: the menu is built by code, the model only ever picks an ``id``,
and the id is re-validated against the snapshot it came from before anything is dispatched
(RFC 3931's "one capture, one action, then reobserve" rule, which is also ours).

Contract:

* ``menu_from_snapshot`` turns a ``WindowStateOutput`` (or an equivalent dict, so recorded
  snapshots can be replayed offline) into a :class:`NativeMenu`: the ordinary :class:`Menu`
  plus the per-id ``element_token`` map and the snapshot identity.
* ``NativeBridge`` observes a window and executes one ``(operation, id)`` against the menu it
  was decided from, refusing a stale menu. Each :class:`NativeEffect` names its producer:
  SDK results preserve the Driver's account, while bounded AX routes retain their own
  acknowledgement and exact readback predicate. Neither establishes overall task correctness.

Role mapping is conservative: an element becomes a candidate only when the Driver gave it a
token (it advertises an action or a writable value) and its role maps to one of our operations.
The menu bar subtree is excluded by default: it is 110 of 155 elements on Calculator and its
items are reachable through ``invoke_menu`` when we add a ``menu`` operation.
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import hashlib
import json
import logging
import math
import re
import sys
import uuid
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from jevdual import pointer
from jevdual.coordination import checkpoint, owned_thread
from jevdual.menu import (
    Candidate,
    ControlState,
    Menu,
    MenuBudget,
    Operation,
    estimate_tokens,
    peer_position,
    qualified_control_identity,
    qualified_link_href,
)

log = logging.getLogger("jevdual.native")

# Separate semantic window action, never an SDK element index or token.
FULLSCREEN_CONTROL_ID = -2
INFOBAR_CONTROL_ID = -3

#: AX role -> (menu role, operations). Roles absent here fall back to ``click`` when the element
#: advertises AXPress, and are skipped otherwise.
ROLE_MAP: dict[str, tuple[str, tuple[Operation, ...]]] = {
    "AXButton": ("button", ("click",)),
    "AXMenuButton": ("button", ("click",)),
    "AXPopUpButton": ("combobox", ("click",)),
    "AXComboBox": ("combobox", ("type", "click")),
    "AXCheckBox": ("checkbox", ("click",)),
    "AXRadioButton": ("radio", ("click",)),
    "AXTextField": ("textbox", ("type", "enter")),
    "AXSecureTextField": ("textbox", ("type", "enter")),
    "AXTextArea": ("textbox", ("type", "append")),
    "AXSearchField": ("searchbox", ("type", "enter")),
    "AXLink": ("link", ("click",)),
    "AXTab": ("tab", ("click",)),
    "AXMenuItem": ("menuitem", ("click",)),
    "AXMenuBarItem": ("menubar", ("click",)),
    "AXDisclosureTriangle": ("button", ("click",)),
    "AXIncrementor": ("spinbutton", ("click",)),
    "AXSlider": ("slider", ("click",)),
    "AXRow": ("option", ("click",)),
    "AXCell": ("option", ("click",)),
    "AXOutlineRow": ("treeitem", ("click",)),
    "AXScrollArea": ("scrollable", ("scroll",)),
    "AXTable": ("table", ("scroll",)),
    "AXOutline": ("tree", ("scroll",)),
    "AXList": ("list", ("scroll",)),
}
_SECTION_ROLES = frozenset(
    {"AXGroup", "AXToolbar", "AXTabGroup", "AXSheet", "AXDialog", "AXSplitGroup", "AXMenu", "AXMenuBarItem",
     "AXRow", "AXCell", "AXOutlineRow"}
)
_MENU_BAR_ROLES = frozenset({"AXMenuBar", "AXMenuBarItem"})
_CHROME_CONTAINER_ROLES = frozenset({"AXToolbar", "AXTabGroup"})
_DENSE_TABLE_ROLES = frozenset({"AXOutline", "AXTable"})
_POPUP_LIST_ROLES = frozenset({"AXList", "AXMenu", "AXComboBox", "AXPopUpButton"})
_SCROLL_ACTIONS = frozenset({"AXScrollDownByPage", "AXScrollUpByPage", "AXScrollLeftByPage", "AXScrollRightByPage", "scroll"})
_LINUX_DOCUMENT_TEXT_ROLES = frozenset({"paragraph", "document frame", "document_frame", "document text"})
_INDEXED_PARAGRAPH_LINE = re.compile(
    r'^\s*- \[\d+\] (?:paragraph|document frame|document_frame|document text)\s+(?:=\s*)?"([^"]*)"'
    r'(?:\s+\(description\s+"[^"]*"\))?'
    r'(?:\s+value="([^"]*)")?'
    r'(?:\s+\[.*\])?\s*$',
    re.IGNORECASE,
)
_TEXT_ROLES = frozenset({"textbox", "searchbox", "combobox"})
_CHROME_CONTROL_ID_START = -100
_LABEL_CAP = 80
_VALUE_CAP = 120
FOREGROUND_WEB_TEXT_CUA_VERSION = "0.46.0+footwork.5486b624.cleanup2.focus1"
FOREGROUND_HELPTAG_CUA_VERSION = "0.46.0+footwork.5486b624.cleanup2.focus1.helptag1"
#: focus1 and helptag1, plus a connected-node check before a page-route click
FOREGROUND_CONNECTED_CUA_VERSION = "0.46.0+footwork.5486b624.cleanup2.focus1.helptag1.connected4"
#: the pinned release: connected4, plus a read-only locate of one page ref (get_browser_state locate_ref,
#: with clipping, document visibility and an optional point to hit-test)
FOREGROUND_LOCATE_CUA_VERSION = FOREGROUND_CONNECTED_CUA_VERSION + ".locate10"
FOREGROUND_EDGE_CUA_VERSION = FOREGROUND_LOCATE_CUA_VERSION + ".row4.trace2.parent1.edge1"
BACKGROUND_WEB_TEXT_CUA_VERSION = FOREGROUND_EDGE_CUA_VERSION + ".focus2"
BACKGROUND_WEB_TEXT_FOCUS3_CUA_VERSION = FOREGROUND_EDGE_CUA_VERSION + ".focus3"
BACKGROUND_WEB_TEXT_CUA_VERSIONS = frozenset({
    BACKGROUND_WEB_TEXT_CUA_VERSION,
    BACKGROUND_WEB_TEXT_FOCUS3_CUA_VERSION,
})
FOREGROUND_WEB_TEXT_CUA_VERSIONS = frozenset({
    FOREGROUND_WEB_TEXT_CUA_VERSION,
    FOREGROUND_HELPTAG_CUA_VERSION,
    FOREGROUND_CONNECTED_CUA_VERSION,
    FOREGROUND_LOCATE_CUA_VERSION,
    FOREGROUND_EDGE_CUA_VERSION,
    BACKGROUND_WEB_TEXT_CUA_VERSION,
    BACKGROUND_WEB_TEXT_FOCUS3_CUA_VERSION,
})
_PRE_DISPATCH_REFUSAL_CODES = frozenset({
    "select_menu_would_raise_window",
    "background_unavailable",
    "requires_foreground",
})
_ELECTRON_APP_NAMES = frozenset({
    "docker desktop",
    "grok bot",
    "slack",
    "discord",
    "code",
    "visual studio code",
    "cursor",
    "notion",
    "linear",
    "figma",
    "electron",
    "obsidian",
    "spotify",
})
_INVISIBLE = re.compile("[" + "\u200e\u200f\u202a-\u202e\u2066-\u2069" + "]")
_WS = re.compile(r"\s+")
#: ``AXStaticText = "..."`` optionally followed by ``[actions=[...]]`` or other bracketed attributes
#: (Chrome renders those on web content; Calculator and TextEdit do not). The old end-anchored form
#: captured no web text at all, which blinded the verifier on every page (P0, 2026-09-25).
_STATIC_LINE = re.compile(r'AXStaticText = "(.*)"(?:\s+\[.*\])?\s*$')


def _clean(text: Any, cap: int | None = None) -> str:
    if text is None:
        return ""
    s = _WS.sub(" ", _INVISIBLE.sub("", str(text))).strip()
    if cap is not None and len(s) > cap:
        s = s[: cap - 1] + "…"
    return s


_WS_INLINE = re.compile(r"[ \t\r\f\v]+")


def _clean_multiline(text: Any, cap: int | None = None) -> str:
    """Like ``_clean`` but line breaks survive: a document's body is lines, and collapsing them made
    System 2 retype a two-line document ten times (Q10)."""
    if text is None:
        return ""
    raw = _INVISIBLE.sub("", str(text)).replace("\r\n", "\n")
    lines = [_WS_INLINE.sub(" ", ln).strip() for ln in raw.split("\n")]
    s = "\n".join(lines).strip("\n")
    if cap is not None and len(s) > cap:
        s = s[: cap - 1] + "…"
    return s


def _get(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _finite_numeric(value: Any) -> float | None:
    """Snapshot numbers only: no units, locale guesses, booleans or nonfinite JSON values."""
    if type(value) not in (int, float, str):
        return None
    if isinstance(value, str) and (
        len(value) > _VALUE_CAP
        or re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?", value.strip()) is None
    ):
        return None
    try:
        number = float(value)
    except (ValueError, OverflowError):
        return None
    return number if math.isfinite(number) and len(str(value)) <= _VALUE_CAP else None


def _numeric_observation(element: Any) -> dict[str, Any] | None:
    """Read-only SDK metadata; matching AX state is not renderer or persistence proof."""
    out: dict[str, Any] = {}
    for name in ("value", "min", "max"):
        number = _finite_numeric(_get(element, name))
        if number is not None:
            out[name] = number
    description = _get(element, "value_description")
    if isinstance(description, str) and description:
        # Bound the source before normalization; never hide clipping in a units description.
        out["value_description"] = _clean(description[:_VALUE_CAP], _VALUE_CAP)
        out["value_description_truncated"] = len(description) > _VALUE_CAP
    if "min" in out and "max" in out:
        out["range_valid"] = out["min"] <= out["max"]
    return {"source": "cua.window_state", **out} if out else None


@dataclass(frozen=True)
class NativeVisualCapture:
    """Geometry supplied with the same explicit bound-window capture, not action authority."""

    path: str
    captured_at: str
    viewport: tuple[float, float, float, float]
    width: int
    height: int
    reported_scale: float | None


def _visual_capture(snapshot: Any, requested_path: str) -> tuple[NativeVisualCapture | None, str | None]:
    """Refuse geometry that the Driver did not bind to this exact PNG request."""
    if _get(snapshot, "screenshot_frame_valid") is not True:
        return None, "capture_frame_unverified"
    actual_path = _get(snapshot, "screenshot_file_path")
    if not actual_path or Path(str(actual_path)).resolve() != Path(requested_path).resolve():
        return None, "capture_path_mismatch"
    if not Path(requested_path).is_file():
        return None, "capture_png_missing"
    bounds = _get(snapshot, "window_bounds")
    if bounds is None:
        return None, "capture_viewport_missing"
    try:
        viewport = tuple(float(_get(bounds, name)) for name in ("x", "y", "width", "height"))
        width, height = int(_get(snapshot, "screenshot_width")), int(_get(snapshot, "screenshot_height"))
        scale = _get(snapshot, "screenshot_scale")
        scale = float(scale) if scale is not None else None
        if (
            not all(math.isfinite(value) for value in viewport)
            or viewport[2] <= 0
            or viewport[3] <= 0
            or width <= 0
            or height <= 0
            or (scale is not None and (not math.isfinite(scale) or scale <= 0))
        ):
            return None, "capture_geometry_invalid"
        return NativeVisualCapture(
            str(Path(requested_path).resolve()),
            datetime.now(UTC).isoformat(),
            viewport,
            width,
            height,
            scale,
        ), None
    except (TypeError, ValueError):
        return None, "capture_geometry_missing"


@dataclass(frozen=True)
class NativeMenu:
    """A menu plus what is needed to act on it: the token behind each id and the snapshot it came from."""

    menu: Menu
    tokens: dict[int, str]
    snapshot_id: str
    pid: int
    window_id: int
    app_name: str
    elements_complete: bool
    truncated: bool
    degraded: bool
    #: raw element rows kept for redaction-free diagnostics (role, label, frame); never sent to the model
    frames: dict[int, tuple[float, float, float, float]] = field(default_factory=dict)
    #: execution data, never rendered to a model or a trace: each non-secure text element's value as the
    #: Driver reports it (whole, not the 480-character preview; the Driver strips trailing whitespace, so
    #: the append route reads the exact value through ``jevdual.ax``) and each candidate's AX role
    values: dict[int, str] = field(default_factory=dict)
    ax_roles: dict[int, str] = field(default_factory=dict)
    #: ids of elements inside web content (an AXWebArea ancestor): WebKit ignores AXValue writes there
    web: frozenset[int] = frozenset()
    visual_capture: NativeVisualCapture | None = None
    visual_capture_error: str | None = None
    #: Pre-pruning address bars for scope checks; deduplication cannot prove uniqueness.
    scope_address_bars: tuple[tuple[int, str | None], ...] | None = None
    chrome_scope: Any = None
    #: Pre-pruning semantic collisions. Snapshot indices/tokens and geometry do not distinguish
    #: these backing controls across observations, even when pruning leaves just one offered row.
    ambiguous_targets: frozenset[int] = frozenset()
    #: Full pre-pruning text roster; changes invalidate pending placeholder-qualified selections.
    text_scope_signature: str | None = None
    #: Values independently supplemented by direct macOS AX reads, not the SDK's trimmed fallback.
    exact_ax_values: frozenset[int] = frozenset()
    control_states: dict[int, dict[str, bool]] = field(default_factory=dict)

    def token(self, id: int) -> str | None:
        return self.tokens.get(id)


def _checked(value: Any) -> ControlState:
    """An AX checkbox/radio/switch value: 0 off, 1 on, 2 mixed (NSControlStateValueMixed)."""
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    s = str(value).strip().lower()
    if s in ("1", "true", "on", "checked"):
        return True
    if s in ("0", "false", "off", "unchecked"):
        return False
    if s in ("2", "mixed"):
        return "mixed"
    return None


def _in_menu_bar(el: Any, by_index: dict[int, Any]) -> bool:
    cur = el
    seen = 0
    while cur is not None and seen < 64:
        if _get(cur, "role") in _MENU_BAR_ROLES:
            return True
        parent = _get(cur, "parent_index")
        cur = by_index.get(int(parent)) if parent is not None else None
        seen += 1
    return False


def _section_of(el: Any, by_index: dict[int, Any]) -> str | None:
    parent = _get(el, "parent_index")
    seen = 0
    while parent is not None and seen < 64:
        p = by_index.get(int(parent))
        if p is None:
            return None
        if _get(p, "role") in _SECTION_ROLES:
            label = _clean(_get(p, "label"), 60)
            if label:
                return label
        parent = _get(p, "parent_index")
        seen += 1
    return None


def _offscreen(frame: Any, bounds: Any) -> bool:
    if frame is None or bounds is None:
        return False
    fx, fy, fw, fh = (_get(frame, k) for k in ("x", "y", "w", "h"))
    bx, by, bw, bh = (_get(bounds, k) for k in ("x", "y", "width", "height"))
    if None in (fx, fy, fw, fh, bx, by, bw, bh):
        return False
    return fx + fw <= bx or fy + fh <= by or fx >= bx + bw or fy >= by + bh


_TEXT_AX_ROLES = frozenset({"AXTextArea", "AXTextField", "AXComboBox", "AXSearchField"})
#: Web text roles an explicit foreground pointer click may focus. Secure, search and combo fields are excluded.
_WEB_FIELD_FOCUS_ROLES = frozenset({"AXTextArea", "AXTextField"})


def _page_text(tree_markdown: str | None, elements: list[Any], cap: int) -> str:
    """Static text in reading order, from the markdown the Driver renders (leaf text carries no
    token, so it is not in ``elements``), then the current value of every text field and area
    (a document's body is the value of its AXTextArea, not a static-text leaf)."""
    lines: list[str] = []
    for raw in (tree_markdown or "").splitlines():
        m = _STATIC_LINE.search(raw.strip())
        if m:
            t = _clean(m.group(1).replace('\\"', '"'))
            if t:
                lines.append(t)
    for el in elements:
        if _get(el, "role") in _TEXT_AX_ROLES and _get(el, "role") != "AXSecureTextField":
            v = (
                _clean_multiline(_get(el, "value"))
                if _get(el, "role") == "AXTextArea"
                else _clean(_get(el, "value"))
            )
            if v and v not in lines:
                lines.append(v)
    out = "\n".join(lines)
    return out[:cap]


#: Default candidate budget; configurable via MenuBudget.native_menu_cap.
#: A Chrome window offered 296 and Jev refused the request as too large twice per step.
NATIVE_MENU_CAP = 160
#: same-key toggles kept per key: a table of unlabelled checkboxes (labelled by their raw value) must
#: not crowd the window's other controls past the cap
TOGGLE_REPEATS_KEPT = 4


def _prune(
    candidates: list[Candidate],
    tokens: dict[int, str],
    frames: dict[int, tuple[float, float, float, float]],
    omitted: dict[str, int],
    budget: MenuBudget,
) -> tuple[list[Candidate], dict[int, str], dict[int, tuple[float, float, float, float]]]:
    """Drop what System 1 cannot choose between: a control whose label is only its role (``button
    'button'``) unless it is a text field, and repeats of the same (role, label, value, section, qualified href) beyond
    the first (a page with 27 identical "More actions" buttons offers one). A toggle that reports its
    state is kept even when repeated, when its whole group is: two "Enabled" switches are two settings,
    and dropping the second hid its change from the effect diff. Such rows remain observable, but
    generic native actions refuse their ambiguity: peer position is not backing-object identity.
    A group larger than ``TOGGLE_REPEATS_KEPT`` or cut by the cap offers its first member only, as
    any other repeat; its pre-pruning ambiguity is retained separately. Then cap the count."""

    cap = budget.native_menu_cap

    def key_of(c: Candidate) -> tuple[Any, ...]:
        return (c.role, c.label, c.value, c.section, qualified_link_href(c), qualified_control_identity(c))

    named = []
    for c in candidates:
        if c.label == c.role and c.role not in _TEXT_ROLES and c.role != "scrollable":
            omitted["unnamed"] = omitted.get("unnamed", 0) + 1
            continue
        named.append(c)
    group: dict[tuple[Any, ...], int] = {}
    for c in named:
        group[key_of(c)] = group.get(key_of(c), 0) + 1

    def dedupe(
        cands: list[Candidate], whole: set[tuple[Any, ...]]
    ) -> list[Candidate]:
        out: list[Candidate] = []
        seen: set[tuple[Any, ...]] = set()
        for c in cands:
            stateful = c.checked is not None or c.pressed is not None or c.expanded is not None
            if key_of(c) in seen and not (stateful and key_of(c) in whole):
                omitted["duplicate"] = omitted.get("duplicate", 0) + 1
                continue
            seen.add(key_of(c))
            out.append(c)
        return out

    whole = {k for k, n in group.items() if n <= TOGGLE_REPEATS_KEPT}
    kept = dedupe(named, whole)
    if len(kept) > cap:
        # a repeated group the cap would cut stops being offered whole: keep its first member only
        tail = {key_of(c) for c in kept[cap:]}
        if tail & whole:
            omitted.pop("duplicate", None)
            kept = dedupe(named, whole - tail)
    if len(kept) > cap:
        omitted["cap"] = len(kept) - cap
        kept = kept[:cap]
    ids = {c.id for c in kept}
    return kept, {i: t for i, t in tokens.items() if i in ids}, {i: f for i, f in frames.items() if i in ids}


_TREE_LINE = re.compile(r"^(\s*)- \[(\d+)\] (AX\w+)(.*)$")


def child_text_labels(tree_markdown: str | None) -> dict[int, str]:
    """Element index -> the first static-text leaf beneath it, for controls that carry no label of
    their own (System Settings' sidebar rows, Finder's sidebar: an AXRow whose only text is a child
    AXStaticText the Driver renders in the markdown but not in ``elements``)."""
    out: dict[int, str] = {}
    stack: list[tuple[int, int]] = []  # (indent, element index) of open ancestors
    for raw in (tree_markdown or "").splitlines():
        m = _TREE_LINE.match(raw)
        if not m:
            continue
        indent, idx, role = len(m.group(1)), int(m.group(2)), m.group(3)
        while stack and stack[-1][0] >= indent:
            stack.pop()
        if role == "AXStaticText":
            t = _STATIC_LINE.search(raw.strip())
            text = _clean(t.group(1).replace('\\"', '"')) if t else ""
            if text:
                for _, anc in stack:
                    out.setdefault(anc, text)
        stack.append((indent, idx))
    return out


def _in_popup_list(el: Any, by_index: dict[int, Any]) -> bool:
    """True when ``el`` sits inside a popup/dropdown list container (where AXStaticText can be an option)."""
    parent = _get(el, "parent_index")
    seen = 0
    while parent is not None and seen < 16:
        p = by_index.get(int(parent))
        if p is None:
            return False
        role = _get(p, "role")
        if role in _POPUP_LIST_ROLES:
            return True
        if role in ("AXWindow", "AXWebArea", "AXApplication"):
            return False
        parent = _get(p, "parent_index")
        seen += 1
    return False


def menu_from_snapshot(
    snapshot: Any,
    *,
    budget: MenuBudget | None = None,
    include_menu_bar: bool = False,
    linux_text: dict[int, dict[str, Any]] | None = None,
    mac_text: dict[int, dict[str, Any]] | None = None,
    mac_sections: dict[int, str] | None = None,
    mac_links: dict[int, str] | None = None,
    mac_controls: dict[int, tuple[str, str]] | None = None,
    mac_opaque_controls: dict[int, tuple[str, str]] | None = None,
    mac_census_only: set[int] | None = None,
    mac_fullscreen: dict[int, dict[str, Any]] | None = None,
    mac_infobar: dict[int, dict[str, Any]] | None = None,
    mac_chrome: list[dict[str, Any]] | None = None,
) -> NativeMenu:
    """Build the System 1 menu from a Driver ``get_window_state`` result (SDK object or dict)."""
    b = budget or MenuBudget()
    elements = list(_get(snapshot, "elements") or [])
    by_index: dict[int, Any] = {}
    for el in elements:
        idx = _get(el, "element_index")
        if idx is not None:
            by_index[int(idx)] = el
    bounds = _get(snapshot, "window_bounds")
    child_labels = child_text_labels(_get(snapshot, "tree_markdown"))
    candidates: list[Candidate] = []
    tokens: dict[int, str] = {}
    frames: dict[int, tuple[float, float, float, float]] = {}
    values: dict[int, str] = {}
    exact_ax_values: set[int] = set()
    ax_roles: dict[int, str] = {}
    web: set[int] = set()
    omitted: dict[str, int] = {}
    for el in elements:
        token = _get(el, "element_token")
        idx = _get(el, "element_index")
        if not token or idx is None:
            continue
        ax_role = str(_get(el, "role") or "")
        if int(idx) in (mac_census_only or set()):
            omitted["census_only_unframed"] = omitted.get("census_only_unframed", 0) + 1
            continue
        linux_role = linux_text is not None and not ax_role.startswith("AX")
        if ax_role == "AXWindow":
            continue
        if not include_menu_bar and _in_menu_bar(el, by_index):
            omitted["menu_bar"] = omitted.get("menu_bar", 0) + 1
            continue
        actions = {str(a) for a in (_get(el, "actions") or ())}
        mapped = ROLE_MAP.get(ax_role)
        text_proof = (linux_text or {}).get(int(idx), {})
        if linux_role:
            from jevdual.linux_projection import normalize_role, project_element

            norm_linux = normalize_role(ax_role)
            if norm_linux in _LINUX_DOCUMENT_TEXT_ROLES and text_proof.get("writable") is True:
                doc_ops: tuple[Operation, ...] = ("type", "enter", "append") if text_proof.get("multiline") is True else ("type", "enter")
                mapped = ("textbox", doc_ops)
            else:
                mapped = project_element(
                    ax_role, actions,
                    editable=text_proof.get("writable") is True,
                    multiline=text_proof.get("multiline") is True,
                )
            if mapped is None:
                omitted["unmapped_role"] = omitted.get("unmapped_role", 0) + 1
                continue
        if mapped is None and ax_role == "AXImage" and "AXOpen" in actions:
            # a Finder icon-view item: an image that opens (P0 breadth, 2026-09-25); clicking selects it
            mapped = ("file", ("click",))
        if mapped is None and ax_role == "AXGroup" and (actions & _SCROLL_ACTIONS) and "AXPress" not in actions:
            mapped = ("scrollable", ("scroll",))
        if mapped is None and ax_role == "AXStaticText":
            # Exclude non-actionable AccessKit/UI AXStaticText labels (e.g. MaterialCraft)
            # from clickable candidates while keeping selectable popup list options intact.
            if "AXPress" not in actions or (not _in_popup_list(el, by_index) and _get(el, "selected") is None):
                omitted["unmapped_role"] = omitted.get("unmapped_role", 0) + 1
                continue
            mapped = ("statictext", ("click",))
        if mapped is None:
            if "AXPress" not in actions:
                omitted["unmapped_role"] = omitted.get("unmapped_role", 0) + 1
                continue
            mapped = (ax_role.removeprefix("AX").lower() or "element", ("click",))
        role, ops = mapped
        if not linux_role and role == "menuitem" and "AXPress" not in actions and "AXPick" not in actions:
            omitted["inert_menu_item"] = omitted.get("inert_menu_item", 0) + 1
            continue
        if _get(el, "enabled") is False:
            omitted["disabled"] = omitted.get("disabled", 0) + 1
            continue
        mac_proof = (mac_text or {}).get(int(idx), {})
        raw_value = text_proof.get("value") if linux_role else mac_proof.get("value", _get(el, "value"))
        placeholder = _clean(mac_proof.get("placeholder"), _LABEL_CAP) or None
        sensitive = ax_role == "AXSecureTextField" or (linux_role and ax_role.casefold() == "password text")
        multiline = ax_role == "AXTextArea" or (linux_role and text_proof.get("multiline") is True)
        label = _clean(_get(el, "label"), _LABEL_CAP)
        if not label:
            label = _clean(_get(el, "value_description"), _LABEL_CAP)
        if not label and role not in _TEXT_ROLES:
            label = _clean(child_labels.get(int(idx)), _LABEL_CAP)
        if not label and role not in _TEXT_ROLES:
            label = _clean(raw_value, _LABEL_CAP)
        if not label:
            label = "text area" if multiline else role
        if role in _TEXT_ROLES and any(
            value not in (None, "") and label == _clean(value, _LABEL_CAP)
            for value in (raw_value, _get(el, "value"))
        ):
            label = "text area" if multiline else role  # the Driver echoed the content as the label
        if placeholder and mac_proof.get("placeholder_qualified", True) and label in (role, "text area"):
            label = placeholder
        value: str | None = None
        numeric = _numeric_observation(el) if role in ("slider", "spinbutton") else None
        value_truncated = False if role in _TEXT_ROLES and not sensitive else None
        if role in _TEXT_ROLES and not sensitive and raw_value not in (None, ""):
            preview = _clean_multiline(raw_value) if multiline else _clean(raw_value)
            cap = _VALUE_CAP * 4 if multiline else _VALUE_CAP
            value_truncated = len(preview) > cap
            value = preview[:cap - 1] + "…" if value_truncated else preview
        elif numeric is not None and "value" in numeric:
            # Keep the supplied spelling for display; numeric is an approximate float projection.
            # Do not populate NativeMenu.values/exact_ax_values, which authorize editable text.
            value = str(_get(el, "value")).strip()
        checked = _checked(raw_value) if role in ("checkbox", "radio", "switch") else None
        if linux_role and role in ("checkbox", "radio"):
            checked = _get(el, "selected")
        frame = _get(el, "frame")
        sdk_row = _get(el, "expected_row")
        if sdk_row is not None:
            from jevdual.native_row import predicate, section
            try:
                sdk_row = predicate(sdk_row)
                if (sdk_row["pid"] != _get(snapshot, "pid") or sdk_row["window_id"] != _get(snapshot, "window_id")
                        or sdk_row["role"] != ax_role or sdk_row["name"] != label):
                    raise ValueError("SDK row proof differs from snapshot")
            except (TypeError, ValueError):
                omitted["row_unqualified"] = omitted.get("row_unqualified", 0) + 1
                continue
        cand = Candidate(
            id=int(idx),
            label=label,
            role=role,
            operations=("click",) if sdk_row is not None else ops,
            value=value,
            input_type="password" if sensitive else ("textarea" if multiline else None),
            has_value=(raw_value not in (None, "")) if sensitive else None,
            checked=checked,
            selected=_get(el, "selected"),
            section=section(sdk_row) if sdk_row is not None else (mac_sections or {}).get(int(idx)) or _section_of(el, by_index),
            native_row_control=sdk_row,
            offscreen=_offscreen(frame, bounds),
            placeholder=placeholder,
            value_truncated=value_truncated,
            numeric=numeric,
            href=(mac_links or {}).get(int(idx)) if ax_role == "AXLink" else None,
            native_dom_id=(mac_controls or {}).get(int(idx), (None, None))[0]
            if ax_role in ("AXButton", "AXPopUpButton") else None,
            native_document_url=(mac_controls or {}).get(int(idx), (None, None))[1]
            if ax_role in ("AXButton", "AXPopUpButton") else None,
        )
        candidates.append(cand)
        tokens[cand.id] = str(token)
        ax_roles[cand.id] = ax_role
        if _get(el, "in_web_content"):
            web.add(cand.id)
        if role in _TEXT_ROLES and not sensitive and raw_value is not None:
            values[cand.id] = str(raw_value)
            if isinstance(mac_proof.get("value"), str):
                exact_ax_values.add(cand.id)
        if frame is not None:
            fx, fy, fw, fh = (_get(frame, k) for k in ("x", "y", "w", "h"))
            if None not in (fx, fy, fw, fh):
                frames[cand.id] = (float(fx), float(fy), float(fw), float(fh))

    if mac_chrome:
        chrome_id = _CHROME_CONTROL_ID_START
        for item in mac_chrome:
            if item.get("enabled") is False:
                continue
            c_ax_role = str(item.get("role") or "")
            mapped = ROLE_MAP.get(c_ax_role)
            if mapped is None:
                continue
            c_role, _c_ops = mapped
            c_label = _clean(item.get("label"), _LABEL_CAP) or c_role
            if c_label == c_role and c_role not in _TEXT_ROLES:
                continue
            while chrome_id in by_index:
                chrome_id -= 1
            c_val_raw = item.get("value")
            c_sensitive = c_ax_role == "AXSecureTextField" or c_ax_role.casefold() == "password text"
            c_val = (
                _clean(c_val_raw, _VALUE_CAP)
                if c_role in _TEXT_ROLES and not c_sensitive and c_val_raw not in (None, "")
                else None
            )
            c_checked = _checked(c_val_raw) if c_role in ("checkbox", "radio", "switch") else None
            c_frame = item.get("frame")
            candidates.append(
                Candidate(
                    id=chrome_id,
                    label=c_label,
                    role=c_role,
                    # Recovered direct-AX chrome elements have no CUA-issued element token;
                    # publish them as observation-only until a qualified native AX dispatch
                    # route with exact revalidation exists.
                    operations=(),
                    value=c_val,
                    checked=c_checked,
                    selected=item.get("selected"),
                    section=_clean(item.get("section"), 60) or "Toolbar",
                    placeholder=_clean(item.get("placeholder"), _LABEL_CAP) or None,
                    offscreen=_offscreen(c_frame, bounds),
                )
            )
            by_index[chrome_id] = {"element_index": chrome_id, "role": c_ax_role, "_chrome_supplement": True}
            ax_roles[chrome_id] = c_ax_role
            if c_role in _TEXT_ROLES and not c_sensitive and c_val_raw is not None:
                values[chrome_id] = str(c_val_raw)
            if c_frame is not None:
                fx, fy, fw, fh = (_get(c_frame, k) for k in ("x", "y", "w", "h"))
                if None not in (fx, fy, fw, fh):
                    frames[chrome_id] = (float(fx), float(fy), float(fw), float(fh))
            chrome_id -= 1

    if mac_fullscreen and FULLSCREEN_CONTROL_ID not in by_index:
        proof = mac_fullscreen[FULLSCREEN_CONTROL_ID]
        candidates.append(Candidate(
            id=FULLSCREEN_CONTROL_ID, role="button", operations=("click",),
            label="Exit Full Screen" if proof["fullscreen"] else "Enter Full Screen",
            section="Native window", native_window_control=proof,
        ))
        by_index[FULLSCREEN_CONTROL_ID] = {"element_index": FULLSCREEN_CONTROL_ID, "role": "AXButton"}
        ax_roles[FULLSCREEN_CONTROL_ID] = "AXButton"

    if mac_infobar and INFOBAR_CONTROL_ID not in by_index:
        candidates.append(Candidate(
            id=INFOBAR_CONTROL_ID, role="button", operations=("click",), label="Dismiss browser infobar",
            section="Native browser", native_infobar_control=mac_infobar[INFOBAR_CONTROL_ID],
        ))
        by_index[INFOBAR_CONTROL_ID] = {"element_index": INFOBAR_CONTROL_ID, "role": "AXButton"}
        ax_roles[INFOBAR_CONTROL_ID] = "AXButton"

    scope_address_bars = tuple(
        (candidate.id, values.get(candidate.id))
        for candidate in candidates
        if candidate.role in ("textbox", "searchbox")
        and any(hint in candidate.label.casefold() for hint in ADDRESS_BAR_HINTS)
    )
    link_groups: dict[tuple[str, str, str | None], list[Candidate]] = {}
    for candidate in candidates:
        if candidate.role == "link":
            link_groups.setdefault((candidate.role, candidate.label, candidate.section), []).append(candidate)
    qualified_groups = {key for key, peers in link_groups.items() if all(peer.href for peer in peers)}
    candidates = [dataclasses.replace(
        candidate,
        href=candidate.href if (candidate.role, candidate.label, candidate.section) in qualified_groups else None,
        href_qualified=True if (candidate.role, candidate.label, candidate.section) in qualified_groups else None,
    ) if candidate.role == "link" else candidate for candidate in candidates]
    control_groups: dict[tuple[str, str, str | None], list[Candidate]] = {}
    for candidate in candidates:
        if candidate.role in ("button", "combobox"):
            control_groups.setdefault((candidate.role, candidate.label, candidate.section), []).append(candidate)
    qualified_controls = {
        key for key, peers in control_groups.items()
        if all(peer.native_dom_id and peer.native_document_url for peer in peers)
        and len({peer.native_dom_id for peer in peers}) == len(peers)
        and len({peer.native_document_url for peer in peers}) == 1
    }
    candidates = [dataclasses.replace(
        candidate,
        native_dom_id=candidate.native_dom_id if (candidate.role, candidate.label, candidate.section) in qualified_controls else None,
        native_document_url=candidate.native_document_url if (candidate.role, candidate.label, candidate.section) in qualified_controls else None,
        native_control_qualified=True if (candidate.role, candidate.label, candidate.section) in qualified_controls else None,
    ) if candidate.role in ("button", "combobox") else candidate for candidate in candidates]
    # Opaque backing is separately qualified; never use it to relax named peer groups.
    candidates = [dataclasses.replace(
        candidate, label=mac_opaque_controls[candidate.id][0],
        native_dom_id=mac_opaque_controls[candidate.id][0],
        native_document_url=mac_opaque_controls[candidate.id][1],
        native_control_qualified=True, native_control_opaque=True,
    ) if candidate.id in (mac_opaque_controls or {}) else candidate for candidate in candidates]
    identity_counts = Counter((c.role, c.label, c.section, qualified_link_href(c), qualified_control_identity(c)) for c in candidates)
    row_peers = {(c.role, c.label) for c in candidates if c.native_row_control is not None}
    ambiguous_targets = frozenset(
        c.id for c in candidates
        if identity_counts[c.role, c.label, c.section, qualified_link_href(c), qualified_control_identity(c)] > 1
        or (c.native_row_control is None and (c.role, c.label) in row_peers)
    )
    text_roster = sorted(
        (c.role, c.label, c.section or "", c.placeholder or "")
        for c in candidates if c.role in _TEXT_ROLES
    )
    text_scope_signature = hashlib.sha256(json.dumps(text_roster).encode()).hexdigest()
    # Popup descendants are commonly emitted after hundreds of ordinary page links. A budget must
    # not drop those choices simply because they were late in traversal. Use actual ancestry, not
    # label guesses or invented focus flags (the pinned Driver does not expose focus/expanded).
    popup_roles = {"AXComboBox", "AXPopUpButton", "AXMenu"}
    selected_lists = {
        int(_get(row, "parent_index")) for row in elements
        if _get(row, "selected") is True and _get(row, "parent_index") is not None
        and _get(by_index.get(int(_get(row, "parent_index"))), "role") == "AXList"
    }

    def priority(candidate: Candidate) -> tuple[int, bool]:
        current = by_index[candidate.id]
        if _get(current, "_chrome_supplement"):
            return 1, candidate.offscreen
        seen: set[int] = set()
        in_chrome = candidate.role == "tab" and candidate.id not in web
        in_dense_table = False
        while current is not None:
            index = int(_get(current, "element_index"))
            if index in seen:
                break
            seen.add(index)
            cur_role = _get(current, "role")
            if cur_role in popup_roles or index in selected_lists:
                return 0, candidate.offscreen
            if cur_role in _CHROME_CONTAINER_ROLES and candidate.id not in web:
                in_chrome = True
            if cur_role in _DENSE_TABLE_ROLES:
                in_dense_table = True
            parent = _get(current, "parent_index")
            current = by_index.get(int(parent)) if parent is not None else None
        if in_chrome:
            return 1, candidate.offscreen
        if candidate.role in _TEXT_ROLES and not in_dense_table:
            return 2, candidate.offscreen
        if in_dense_table and candidate.role in ("option", "treeitem"):
            return 4, candidate.offscreen
        return 3, candidate.offscreen

    candidates.sort(key=priority)
    candidates, tokens, frames = _prune(candidates, tokens, frames, omitted, b)
    kept = {c.id for c in candidates}
    values = {i: v for i, v in values.items() if i in kept}
    ax_roles = {i: r for i, r in ax_roles.items() if i in kept}
    app_name = str(_get(snapshot, "app_name") or "")
    title = _clean(_get(snapshot, "window_title"), 120)
    page_text = _page_text(_get(snapshot, "tree_markdown"), elements, b.max_page_text_chars)
    if linux_text is not None and any(not str(_get(e, "role") or "").startswith("AX") for e in elements):
        from jevdual.linux_static_text import project_static_text

        # Passive display text is an explicitly marked preview. Editable values
        # come from independent complete reads, never CUA's 4096-char preview.
        static = project_static_text(_get(snapshot, "tree_markdown"), max_chars=b.max_page_text_chars)
        parts = [*static.lines, *(str(p["value"]) for p in linux_text.values() if p.get("value"))]
        # Indexed AT-SPI paragraph / document_frame lines (e.g. LibreOffice Writer) are counted as
        # ambiguous by project_static_text because of the [N] prefix; extract their display text
        # into page_text when not already covered by qualified linux_text reads.
        extracted_indexed = 0
        for raw_ln in (_get(snapshot, "tree_markdown") or "").splitlines():
            m = _INDEXED_PARAGRAPH_LINE.match(raw_ln)
            if m:
                txt = (m.group(1) or m.group(2) or "").strip()
                if txt:
                    if txt not in parts:
                        parts.append(txt)
                    extracted_indexed += 1
        page_text = "\n".join(parts)
        if static.lines or extracted_indexed:
            omitted["static_text_preview"] = 1
        remaining_ambiguous = max(0, static.ambiguous_records - extracted_indexed)
        if remaining_ambiguous:
            omitted["static_text_ambiguous"] = remaining_ambiguous
        if static.input_truncated or static.output_truncated:
            omitted["text_truncated"] = 1
        if len(page_text) > b.max_page_text_chars:
            omitted["text_truncated"] = 1
            page_text = page_text[:b.max_page_text_chars]
    if not _get(snapshot, "elements_complete", True):
        omitted["elements_incomplete"] = 1
    if _get(snapshot, "truncated"):
        omitted["truncated"] = 1
    by_op: dict[Operation, tuple[Candidate, ...]] = {}
    for c in candidates:
        for op in c.operations:
            by_op.setdefault(op, ())
            by_op[op] = by_op[op] + (c,)
    cands = tuple(candidates)
    menu = Menu(
        url=f"app://{app_name}",
        title=title or app_name,
        page_text=page_text,
        candidates=cands,
        by_operation=by_op,
        omitted=omitted,
        estimated_tokens=estimate_tokens(page_text, cands, b.chars_per_token),
        full_text=page_text,
    )
    return NativeMenu(
        menu=menu,
        tokens=tokens,
        snapshot_id=str(_get(snapshot, "snapshot_id") or ""),
        pid=int(_get(snapshot, "pid") or 0),
        window_id=int(_get(snapshot, "window_id") or 0),
        app_name=app_name,
        elements_complete=bool(_get(snapshot, "elements_complete", True)),
        truncated=bool(_get(snapshot, "truncated") or False),
        degraded=bool(_get(snapshot, "degraded") or False),
        frames=frames,
        values=values,
        exact_ax_values=frozenset(exact_ax_values & kept),
        control_states={
            idx: {key: value for key in ("enabled", "focused")
                  if isinstance(value := _get(by_index[idx], key), bool)}
            for idx in kept if idx in by_index
        },
        ax_roles=ax_roles,
        web=frozenset(i for i in web if i in kept),
        scope_address_bars=scope_address_bars,
        ambiguous_targets=ambiguous_targets & kept,
        text_scope_signature=text_scope_signature,
    )


# ---------------------------------------------------------------------------
# Execution through the Driver
# ---------------------------------------------------------------------------


class NativeBridgeError(Exception):
    def __init__(self, reason: str, message: str, *, dispatched: bool = False, diagnostic: dict[str, Any] | None = None):
        super().__init__(message)
        self.reason = reason
        self.dispatched = dispatched
        self.diagnostic = diagnostic


_FOREGROUND_INTENT_CODES = frozenset({
    "bring_to_front_exact_window_verified", "bring_to_front_exact_window_unverified",
    "bring_to_front_process_verified", "bring_to_front_process_unverified",
    "bring_to_front_pid_out_of_range", "bring_to_front_window_id_out_of_range",
    "bring_to_front_pid_not_found", "bring_to_front_window_not_found",
    "bring_to_front_window_pid_mismatch", "bring_to_front_window_not_ordinary",
})


def _foreground_intent_diagnostic(outcome: Any, record: Any, *, pid: int, window_id: int) -> dict[str, Any]:
    """Finite typed metadata only; never copy tool text, arbitrary codes, URLs or other identities."""
    def recognized(value: Any, allowed: Any) -> str | None:
        if value is None:
            return None
        return value if isinstance(value, str) and value in allowed else "unrecognized"

    def boolean(value: Any) -> bool | None:
        return value if type(value) is bool else None

    def matches(value: Any, expected: int) -> bool | None:
        return value == expected if type(value) is int else None

    valid = isinstance(record, dict)
    record = record if valid else {}
    observed = record.get("observed")
    observed = observed if isinstance(observed, dict) else {}
    exact = record.get("exact_window_effect")
    exact = exact if isinstance(exact, dict) else {}
    action = getattr(outcome, "action", None)
    return {"producer": "footwork.native", "kind": "foreground_intent_diagnostic", "foreground_intent": {
        "structured_present": getattr(outcome, "structured_json", None) is not None,
        "structured_valid": valid,
        "code": recognized(record.get("code"), _FOREGROUND_INTENT_CODES),
        "status": recognized(record.get("status"), {"activated", "partial", "failed"}),
        "request_accepted": boolean(record.get("request_accepted")),
        "action_effect": recognized(_enum_name(getattr(action, "effect", None)),
                                    {"confirmed", "refused", "unverifiable", "partial", "suspected_noop"}),
        "is_error": boolean(getattr(outcome, "is_error", None)),
        "error_code": recognized(getattr(outcome, "error_code", None), _FOREGROUND_INTENT_CODES),
        "action_error_code": recognized(getattr(getattr(action, "error", None), "code", None), _FOREGROUND_INTENT_CODES),
        "requested": {"pid": pid, "window_id": window_id},
        "record_pid_matches_requested": matches(record.get("pid"), pid),
        "record_window_id_matches_requested": matches(record.get("window_id"), window_id),
        "exact_window_effect": {key: boolean(exact.get(key)) for key in (
            "verified", "focused", "front_in_process_on_display", "frontmost_ordinary", "target_visible_ordinary")},
        "observed": {**{key + "_matches_requested": matches(observed.get(key), expected) for key, expected in (
            ("frontmost_pid", pid), ("workspace_frontmost_pid", pid), ("focused_window_id", window_id),
            ("frontmost_ordinary_window_id", window_id), ("process_front_window_on_display", window_id))},
            "front_process_matches_target": boolean(observed.get("front_process_matches_target"))},
    }}


def accessibility_status() -> str:
    """Read the current host permission without prompting or changing it."""
    from jevdual.capability.setup import permission_status

    return permission_status()["accessibility"]


def require_accessibility() -> None:
    status = accessibility_status()
    if sys.platform == "linux" and status == "not_checked":
        # Linux has no macOS permission API. Actual scoped CUA/AT-SPI reads
        # qualify availability; environment presence never grants it.
        return
    if status not in ("granted", "unsupported"):
        raise NativeBridgeError(
            "accessibility_not_granted" if status == "not_granted" else "accessibility_unavailable",
            "Native observation requires Accessibility permission for the process hosting Footwork. "
            "Check System Settings > Privacy & Security > Accessibility, then run footwork doctor "
            "from the same host before retrying.",
        )


def _foreground_web_text_version() -> str:
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version("cua-driver")
    except PackageNotFoundError:
        return ""


def has_foreground_web_text_capability(ver: str) -> bool:
    """True only when ``cua-driver`` matches an explicitly qualified pinned version."""
    return isinstance(ver, str) and ver.strip() in FOREGROUND_WEB_TEXT_CUA_VERSIONS


def require_foreground_web_text_runtime() -> None:
    ver = _foreground_web_text_version()
    if sys.platform != "darwin" or not has_foreground_web_text_capability(ver):
        raise NativeBridgeError(
            "foreground_web_text_runtime_unqualified",
            f"requires macOS and a qualified Footwork desktop driver build (got {ver!r}); no input sent",
        )


def require_foreground_click_runtime() -> None:
    if sys.platform != "darwin":
        raise NativeBridgeError("foreground_click_platform_unsupported", "explicit foreground click requires native macOS")


@dataclass(frozen=True)
class NativeEffect:
    """One native producer's account of an action and its declared local predicate.
    ``effect`` uses confirmed, partial, unverifiable, suspected_noop or refused.
    ``delivery_basis`` identifies the SDK or source-qualified AX route.

    ``delivery`` is how the bridge declared it would reach the target before sending anything
    (background, foreground, desktop; see ``jevdual.posture``) and ``driver_delivery`` how the Driver says
    it did. ``dispatched`` is False when nothing was sent: the posture refused the step
    (``requires_foreground``, ``requires_desktop``, ``human_active``) or the Driver refused before
    delivering (``same_pid_keyboard_ambiguity``). ``foreground`` carries the front app before and after a
    foreground step."""

    operation: str
    target: int
    label: str
    effect: str
    route: str | None = None
    evidence: tuple[str, ...] = ()
    summary: str = ""
    error_code: str | None = None
    delivery: str | None = None
    driver_delivery: str | None = None
    dispatched: bool = True
    foreground: dict[str, Any] | None = None
    #: package G: after a save, the file the window names read against its text (``save_readback``)
    readback: dict[str, Any] | None = None
    #: Qualified acknowledged-input lower bound; uncounted SDK input is excluded.
    #: Dispatched alone only means input was attempted.
    delivered_count: int | None = None
    #: Producer of qualified delivery; an attempted input has basis ``unknown``.
    delivery_basis: str = "unknown"
    #: Exact AX current-state readback, separate from disk/window persistence.
    field_readback: dict[str, Any] | None = None
    #: Source-qualified non-text UI predicates, never task-correctness claims.
    native_readback: dict[str, Any] | None = None
    #: Text-free phrase timing and independently verified prefix counts.
    typing: dict[str, Any] | None = None

    @property
    def ok(self) -> bool:
        return self.effect in ("confirmed", "partial", "unverifiable")

    def to_record(self) -> dict[str, Any]:
        rec = {
            "operation": self.operation,
            "target": self.target,
            "label": self.label,
            "effect": self.effect,
            "route": self.route,
            "evidence": list(self.evidence),
            "summary": self.summary[:200],
            "error_code": self.error_code,
            "delivery": self.delivery,
            "driver_delivery": self.driver_delivery,
            "dispatched": self.dispatched,
            "delivered_count": self.delivered_count,
            "delivery_basis": self.delivery_basis,
        }
        if self.foreground is not None:
            rec["foreground"] = dict(self.foreground)
        if self.field_readback is not None:
            rec["field_readback"] = dict(self.field_readback)
        if self.native_readback is not None:
            rec["native_readback"] = dict(self.native_readback)
        if self.typing is not None:
            rec["typing"] = self.typing
        return rec


def _enum_name(v: Any) -> str | None:
    if v is None:
        return None
    name = getattr(v, "name", None)
    return str(name).lower() if name is not None else str(v).lower()


def _pre_dispatch_refusal(result: Any) -> tuple[str, str] | None:
    """Detect explicit pre-dispatch CUA driver refusals where zero input was sent.

    Returns ``(code, reason)`` for qualified pre-dispatch refusals (``Not opened:``,
    ``select_menu_would_raise_window``, ``background_unavailable``, ``requires_foreground``,
    ``Background delivery is not available``), or ``None`` for opaque/uncertain errors.
    """
    if isinstance(result, BaseException):
        # Only typed SDK tool errors (e.g. cua_driver.DriverError.Tool with error_code/tool)
        # carry pre-dispatch refusal semantics; generic RuntimeError stays uncertain.
        err_code = getattr(result, "error_code", None)
        has_tool_attr = hasattr(result, "tool")
        if err_code is None and not has_tool_attr:
            return None
        msg = str(getattr(result, "message", None) or result)
        if isinstance(err_code, str) and err_code in _PRE_DISPATCH_REFUSAL_CODES:
            return err_code, msg
        if msg.startswith("Not opened:") or "select_menu_would_raise_window" in msg:
            return (
                str(err_code) if isinstance(err_code, str) and err_code else "select_menu_would_raise_window",
                msg,
            )
        if "Background delivery is not available" in msg:
            return (
                str(err_code) if isinstance(err_code, str) and err_code else "background_unavailable",
                msg,
            )
        if has_tool_attr and "requires_foreground" in msg:
            return (
                str(err_code) if isinstance(err_code, str) and err_code else "requires_foreground",
                msg,
            )
        return None

    action = getattr(result, "action", None)
    count = getattr(getattr(action, "delivery", None), "delivered_count", None)
    if type(count) is int and count > 0:
        return None
    action_effect = _enum_name(getattr(action, "effect", None))
    if action_effect not in (None, "refused"):
        return None

    summary = str(getattr(action, "summary", None) or getattr(result, "text", "") or "")
    code = getattr(result, "error_code", None) or getattr(getattr(action, "error", None), "code", None)
    structured = getattr(result, "structured_json", None)
    if structured is not None:
        try:
            record = json.loads(structured) if isinstance(structured, str) else structured
        except (TypeError, ValueError):
            record = None
        if isinstance(record, dict):
            rec_code = record.get("code")
            if isinstance(rec_code, str) and rec_code in _PRE_DISPATCH_REFUSAL_CODES and (
                record.get("effect") in ("refused", "none")
                or record.get("dispatched") is False
                or isinstance(record.get("escalation"), dict)
                or isinstance(record.get("suggestion"), str)
            ):
                return rec_code, summary or str(record.get("detail") or record.get("reason") or rec_code)

    if getattr(result, "is_error", False):
        if summary.startswith("Not opened:") or "select_menu_would_raise_window" in summary:
            return str(code or "select_menu_would_raise_window"), summary
        if "Background delivery is not available" in summary:
            return str(code or "background_unavailable"), summary
        if code == "requires_foreground" and "foreground" in summary.casefold():
            return "requires_foreground", summary
    return None


def check_stale_numeric_ref(prior: NativeMenu, current: NativeMenu, id: int) -> str | None:
    """Verify numeric ``id`` in ``current`` still names the same control as in ``prior``.

    Returns a clear refusal message naming old vs new label/role when the numeric ID
    shifted or vanished across snapshots, or ``None`` when identity still matches.
    """
    old = prior.menu.candidate(id)
    if old is None:
        return None
    cur = current.menu.candidate(id)
    if cur is None:
        return (
            f"[{id}] was {old.label!r} ({old.role}) in snapshot {prior.snapshot_id!r}, "
            f"now missing in {current.snapshot_id!r}; nothing dispatched"
        )
    old_key = (old.role, old.label, old.section, qualified_link_href(old), qualified_control_identity(old))
    cur_key = (cur.role, cur.label, cur.section, qualified_link_href(cur), qualified_control_identity(cur))
    if old_key != cur_key:
        return (
            f"[{id}] shifted from {old.label!r} ({old.role}) in snapshot {prior.snapshot_id!r} "
            f"to {cur.label!r} ({cur.role}) in {current.snapshot_id!r}; nothing dispatched"
        )
    return None


def verify_typed_field_match(
    before_cand: Candidate,
    after: NativeMenu,
    before: NativeMenu,
    id: int,
    intended: str,
) -> tuple[Candidate | None, str | None, bool]:
    """Match a typed field in ``after`` across placeholder->value shifts and cleared placeholder readbacks.

    Returns ``(matched_candidate, observed_value, matches_intended)``.
    """
    same = after.menu.candidate(id)
    identity = (before_cand.role, before_cand.label, before_cand.section, before_cand.placeholder)
    qualified = id not in after.ambiguous_targets and (
        not before_cand.placeholder or before.text_scope_signature == after.text_scope_signature
    )
    matched: Candidate | None = None
    if qualified and same is not None and (same.role, same.label, same.section, same.placeholder) == identity:
        matched = same
    else:
        # Handle placeholder->value label shifts (e.g. Google Maps 'Search Google Maps' -> 'combobox',
        # Notion 'textbox' -> 'text area') when the field stays uniquely identifiable by role/section/frame.
        before_frame = before.frames.get(id)
        generic_labels = {before_cand.role, "text area"}
        prior_label_ephemeral = (
            before_cand.label in generic_labels
            or (before_cand.placeholder is not None and before_cand.label == before_cand.placeholder)
            or (before_cand.role in _TEXT_ROLES and same is not None and same.label in generic_labels)
        )

        def _same_frame(cid: int) -> bool:
            if before_frame is None:
                return False
            af = after.frames.get(cid)
            if af is None:
                return False
            return all(abs(a - b) <= 3.0 for a, b in zip(before_frame, af, strict=True))

        if prior_label_ephemeral:
            if (
                same is not None
                and same.id not in after.ambiguous_targets
                and same.role == before_cand.role
                and same.section == before_cand.section
                and (_same_frame(same.id) or before_frame is None)
                and (
                    same.label in generic_labels
                    or same.label == before_cand.label
                    or (before_cand.placeholder and same.placeholder == before_cand.placeholder)
                )
            ):
                matched = same
            elif before_frame is not None:
                frame_hits = [
                    c
                    for c in after.menu.candidates
                    if c.id not in after.ambiguous_targets
                    and c.role == before_cand.role
                    and c.section == before_cand.section
                    and _same_frame(c.id)
                ]
                if len(frame_hits) == 1:
                    matched = frame_hits[0]
    if matched is None:
        return None, None, False
    got = after.values.get(matched.id, "")
    if got.strip() == intended.strip():
        return matched, got, True
    # Cleared-to-placeholder readback (e.g. egui/MaterialCraft reporting placeholder 'Search' as AXValue).
    if intended == "":
        placeholders = {
            p.strip()
            for p in (before_cand.placeholder, matched.placeholder)
            if isinstance(p, str) and p.strip()
        }
        if got.strip() in placeholders:
            return matched, got, True
    return matched, got, False


def effect_from_action_result(operation: str, target: int, label: str, result: Any) -> NativeEffect:
    """Map an SDK ``ActionResult`` (or a ``ToolResult`` carrying one) to :class:`NativeEffect`."""
    refusal = _pre_dispatch_refusal(result)
    if refusal is not None:
        ref_code, ref_msg = refusal
        action = getattr(result, "action", None) or result
        delivered = _enum_name(getattr(getattr(action, "delivery", None), "mode", None))
        return NativeEffect(
            operation,
            target,
            label,
            "refused",
            None,
            (),
            ref_msg[:200],
            ref_code,
            driver_delivery=delivered,
            dispatched=False,
            delivered_count=0,
            delivery_basis="qualified_gate",
        )
    action = getattr(result, "action", None) or result
    effect = _enum_name(getattr(action, "effect", None)) or "unverifiable"
    route = _enum_name(getattr(action, "route", None))
    evidence = tuple(
        f"{_enum_name(getattr(e, 'kind', None))}: {getattr(e, 'detail', '') or ''}".strip()
        for e in (getattr(action, "evidence", None) or ())
    )
    summary = str(getattr(action, "summary", None) or getattr(result, "text", "") or "")
    code = getattr(result, "error_code", None) or getattr(getattr(action, "error", None), "code", None)
    delivered = _enum_name(getattr(getattr(action, "delivery", None), "mode", None))
    if getattr(result, "is_error", False) and effect != "refused":
        # An error reply alone cannot establish that input was never delivered.
        effect = "unverifiable"
    count = getattr(getattr(action, "delivery", None), "delivered_count", None)
    count = count if type(count) is int and count >= 0 else None
    if effect == "refused" and count is not None and count > 0:
        effect = "unverifiable"
    return NativeEffect(
        operation,
        target,
        label,
        effect,
        route,
        evidence,
        summary,
        code,
        driver_delivery=delivered,
        dispatched=effect != "refused",
        delivered_count=count,
        delivery_basis=(
            "qualified_gate"
            if effect == "refused"
            else "sdk_delivery_count"
            if count is not None and count > 0
            else "unknown"
        ),
    )


_MENU_NOT_PRESSED = frozenset({"not_key", "menu_missing", "menu_ambiguous", "menu_disabled"})
#: what a menu press through AX returns: delivered, no readback (the receipt's reobservation decides)
_PRESSED = type(
    "Pressed",
    (),
    {"action": None, "text": "menu item pressed through AX", "is_error": False, "error_code": None},
)()

#: the Driver's refusal when a process owns several eligible windows and a process-scoped key event
#: cannot be proven to reach the bound one (measured 2026-09-25: an element token does not lift it)
AMBIGUITY = "same_pid_keyboard_ambiguity"
_TEXT_EDIT_ROLES = frozenset({"AXTextArea", "AXTextField", "AXComboBox", "AXSearchField"})


def _linux_foreground_no_send(outcome: Any) -> bool:
    """Recognize the pinned X11 activation gate, never an opaque error message.

    platform-linux input/foreground.rs returns CODE_UNAVAILABLE before its
    input body; tools/impl_.rs input_error_result publishes the core fields.
    recovery_hint.rs then adds optional advisory hint/next_call metadata;
    neither field is interpreted or executed here.
    Timeout and post-dispatch failures retain uncertain delivery semantics.
    """
    if (getattr(outcome, "action", None) is not None
            or getattr(outcome, "is_error", None) is not True
            or getattr(outcome, "error_code", None) != "foreground_unavailable"):
        return False
    structured = getattr(outcome, "structured_json", None)
    if not isinstance(structured, str):
        return False
    try:
        record = json.loads(structured)
    except ValueError:
        return False
    return (isinstance(record, dict)
            and {"code", "detail", "effect", "suggestion"} <= set(record)
            <= {"code", "detail", "effect", "suggestion", "hint", "next_call"}
            and record["code"] == "foreground_unavailable" and record["effect"] == "none"
            and isinstance(record["detail"], str) and isinstance(record["suggestion"], str))


def _keyboard_ambiguity_no_send(outcome: Any, effect: NativeEffect, pid: int, window_id: int) -> bool:
    if isinstance(outcome, BaseException) or effect.error_code != AMBIGUITY:
        return False
    if not effect.dispatched:
        return True
    if getattr(outcome, "action", None) is not None or not getattr(outcome, "is_error", False):
        return False
    # The pinned SDK leaves action=None for error replies. Its native background
    # gate publishes this exact target-bound shape before running an actuator.
    structured = getattr(outcome, "structured_json", None)
    try:
        record = json.loads(structured) if isinstance(structured, str) else structured
    except (TypeError, ValueError):
        return False
    return (
        isinstance(record, dict)
        and set(record) <= {"code", "effect", "pid", "window_id", "reason", "escalation"}
        and record.get("code") == AMBIGUITY
        and record.get("effect") == "refused"
        and all(
            type(record.get(key)) is int and record[key] == expected
            for key, expected in (("pid", pid), ("window_id", window_id))
        )
    )


def _norm_tail(s: str) -> str:
    """The comparison the Driver's value supports: it strips trailing whitespace."""
    return s.rstrip()


@dataclass(frozen=True)
class AppendPrecondition:
    """An exact AX baseline for callers that have independently qualified a field."""

    value: str
    role: str
    frame: tuple[float, float, float, float]
    document: str | None = None
    resource_check: Callable[[], bool] | None = field(default=None, repr=False, compare=False)


def preview_menu_readback(path: list[str], before: Any, after: Any) -> dict[str, Any] | None:
    """Qualify only the named Preview UI transition, independently of image correctness."""
    if not isinstance(before, dict) or not isinstance(after, dict):
        return None
    for item in (before, after):
        identity = item.get("identity")
        if (
            not isinstance(item.get("document"), str)
            or not Path(item["document"]).is_absolute()
            or not isinstance(identity, dict)
            or set(identity) != {"device", "inode"}
            or any(type(value) is not int or value < 0 for value in identity.values())
            or any(type(item.get(key)) is not int or item[key] <= 0 for key in ("pid", "window_id"))
            or not isinstance(item.get("undo"), list)
            or any(not isinstance(title, str) for title in item["undo"])
        ):
            return None
    if (
        not before.get("document")
        or not before.get("identity")
        or before.get("document") != after.get("document")
        or before["pid"] != after["pid"]
        or before["window_id"] != after["window_id"]
    ):
        return None
    predicate = None
    if path in (["Tools", "Rotate Left"], ["Tools", "Rotate Right"]):
        undo = f"Undo {path[1]}"
        if (
            before.get("identity") == after.get("identity")
            and undo not in before.get("undo", [])
            and undo in after.get("undo", [])
        ):
            predicate = "preview_rotate_" + path[1].split()[-1].lower() + "_ui_transition"
    elif path == ["File", "Save"] and before.get("edited") is True and after.get("edited") is False:
        predicate = "preview_save_ui_transition"
    elif (
        path == ["File", "Save"]
        and all(
            isinstance(item.get("sha256"), str) and re.fullmatch(r"[0-9a-f]{64}", item["sha256"])
            for item in (before, after)
        )
        and before["sha256"] != after["sha256"]
    ):
        predicate = "preview_save_file_transition"
    if predicate is None:
        return None
    return {
        "schema_version": 1,
        "producer": "footwork.ax.preview",
        "predicate": predicate,
        "before": before,
        "after": after,
    }


class NativeBridge:
    """Observe one native window through the Driver and execute menu decisions against it.

    Every dispatch declares its delivery and asks the session's :class:`~jevdual.posture.ExecutionPolicy`
    before anything is sent; the default is ``background_only``. With ``live_check`` every element action
    first reobserves and requires the target to be the same element in the same state (identity and
    precondition), then acts on the fresh token."""

    def __init__(
        self,
        driver: Any,
        pid: int,
        window_id: int,
        *,
        session: str | None = None,
        policy: Any = None,
        live_check: bool = False,
        window_controls: bool = False,
        ax: Any = None,
        observation_guard: Callable[[NativeMenu], None] | None = None,
        finder_scope: dict[str, Any] | None = None,
        exclusion_policy: Any = None,
        app_name: str = "",
    ):
        from jevdual.posture import ExecutionPolicy

        self.driver = driver
        self.pid = pid
        self.window_id = window_id
        # CUA's screenshot file authorization rebuilds the request from public
        # arguments. Its implicit-direct binding is lost at that boundary;
        # an explicit runtime-scoped session survives and binds the capture.
        self.session = session or f"footwork-native-{uuid.uuid4().hex}"
        self.policy = policy if policy is not None else ExecutionPolicy("background_only")
        self.live_check = live_check
        self.window_controls = window_controls
        self.observation_guard = observation_guard
        #: filmed pointer mode (``jevdual.filmed``): the pointer travels to each target before an action
        self.filmed: Any = None
        self.interrupted_typing: dict[str, Any] | None = None
        self.finder_scope = finder_scope
        self.exclusion_policy = exclusion_policy
        self._app_name_hint = app_name
        self._foreground_inputs = 0
        self._ax = ax
        self.last: NativeMenu | None = None
        self._snapshots: dict[str, NativeMenu] = {}
        self._chrome_refs: dict[int, Any] = {}
        self.dispatches = 0

    async def _require_target_allowed(self, *, context: str = "", app_name: str = "") -> None:
        from jevdual.target_exclusion import active_exclusion_policy, resolve_driver_target_identity

        policy = active_exclusion_policy()
        if self.exclusion_policy is not None:
            policy = policy.union(self.exclusion_policy)
        if policy.empty:
            return
        hint_name = app_name or self._app_name_hint or (getattr(self.last, "app_name", "") if self.last is not None else "")
        target = await resolve_driver_target_identity(
            self.driver,
            self.pid,
            window_id=self.window_id,
            app_name=hint_name,
            policy=policy,
        )
        policy.require_allowed(target, context=context)

    @property
    def ax(self) -> Any:
        if self._ax is None:
            if sys.platform == "linux":
                from jevdual import linux_ax as _ax
            else:
                from jevdual import ax as _ax

            self._ax = _ax
        return self._ax

    async def observe(
        self,
        *,
        query: str | None = None,
        max_elements: int | None = None,
        include_menu_bar: bool = False,
        budget: MenuBudget | None = None,
        screenshot_path: str | None = None,
        read_only: bool = False,
    ) -> NativeMenu:
        from jevdual.effectors import require_available

        require_available("desktop")
        from jevdual.effectors.cua import row_snapshot_options, window_state_input

        budget = budget or getattr(self, "menu_budget", None)

        if self.policy.locked():
            # nothing on a locked screen can be observed, so nothing can be decided or sent: stop and say why
            raise NativeBridgeError("screen_locked", "the screen is locked; unlock it to continue")
        await self._require_target_allowed(context="observe")
        require_accessibility()
        # Scope must be checked before retaining pixels. This bounded route uses
        # AX observations only rather than capture a possibly changed page.
        capture_path = screenshot_path if self.observation_guard is None else None
        from jevdual.row_trace import configuration, retain

        if read_only and screenshot_path is not None:
            raise ValueError("a read-only planning observation cannot retain a screenshot")
        trace = configuration(self.pid, self.window_id) if self.window_controls and not read_only else None
        snap = await self.driver.get_window_state(
            window_state_input(
                pid=self.pid,
                window_id=self.window_id,
                session=self.session,
                query=query,
                include_accessibility_tree=True,
                include_screenshot=capture_path is not None,
                screenshot_out_file=capture_path,
                max_elements=max_elements,
                max_depth=None,
                max_dimension=None,
                max_image_dimension=None,
                # Compact SDK defaults omit the structured elements and static-text detail.
                full_output=True,
                **(row_snapshot_options() if self.window_controls else {}),
                **({"row_trace_url": trace[1]} if trace else {}),
            )
        )
        electron_ax_asleep = False
        snap_app_name = str(_get(snap, "app_name") or "").strip()
        if snap_app_name:
            self._app_name_hint = snap_app_name
            await self._require_target_allowed(context="observe", app_name=snap_app_name)
        if sys.platform == "darwin" and not read_only:
            raw_els = list(_get(snap, "elements") or [])
            app_label = str(_get(snap, "app_name") or "")
            has_web = any(_get(el, "in_web_content") for el in raw_els)
            if not has_web and self._is_electron_app(app_label) and callable(getattr(self.ax, "show_web_content", None)):
                try:
                    await asyncio.to_thread(self.ax.show_web_content, self.pid)
                except Exception as exc:  # noqa: BLE001 - best-effort wake
                    log.debug("Electron AX wake ignored for pid %s: %s", self.pid, exc)
                await asyncio.sleep(0.15)
                snap = await self.driver.get_window_state(
                    window_state_input(
                        pid=self.pid,
                        window_id=self.window_id,
                        session=self.session,
                        query=query,
                        include_accessibility_tree=True,
                        include_screenshot=capture_path is not None,
                        screenshot_out_file=capture_path,
                        max_elements=max_elements,
                        max_depth=None,
                        max_dimension=None,
                        max_image_dimension=None,
                        full_output=True,
                        **(row_snapshot_options() if self.window_controls else {}),
                        **({"row_trace_url": trace[1]} if trace else {}),
                    )
                )
                if not any(_get(el, "in_web_content") for el in (_get(snap, "elements") or [])):
                    electron_ax_asleep = True
        self.last = None
        linux_text = None
        if sys.platform == "linux":
            from jevdual.linux_projection import PASSWORD_ROLES, TEXT_ROLES, normalize_role

            qualifiable_roles = TEXT_ROLES | _LINUX_DOCUMENT_TEXT_ROLES
            linux_text = {}
            deadline = asyncio.get_running_loop().time() + 12.0
            attempts = 0
            for element in _get(snap, "elements") or []:
                role = str(_get(element, "role") or "")
                index = _get(element, "element_index")
                frame = _get(element, "frame")
                norm_role = normalize_role(role)
                if (norm_role not in qualifiable_roles or norm_role in PASSWORD_ROLES
                        or index is None or frame is None or not _get(element, "element_token")):
                    continue
                if attempts >= 32 or asyncio.get_running_loop().time() >= deadline:
                    linux_text[int(index)] = {}
                    continue
                attempts += 1

                def qualify(element_role: str = role, element_frame: Any = frame) -> dict[str, Any]:
                    coordinates = [_get(element_frame, k) for k in ("x", "y", "w", "h")]
                    if any(value is None for value in coordinates):
                        return {}
                    target = self.ax.resolve(self.pid, self.window_id, element_role, self.ax.Frame(*coordinates))
                    proof = self.ax.text_capabilities(target)
                    if proof["readable"]:
                        proof["value"] = self.ax.value(target)
                    return proof

                try:
                    linux_text[int(index)] = await asyncio.to_thread(qualify)
                except self.ax.AXError:
                    linux_text[int(index)] = {}
        mac_text = None
        mac_sections = None
        mac_links = None
        mac_controls = None
        mac_opaque_controls = None
        mac_census_only = None
        mac_fullscreen = None
        mac_infobar = None
        mac_chrome = None
        self._infobar_refs = {}
        self._fullscreen_refs = {}
        self._chrome_refs = {}
        if sys.platform == "darwin":
            mac_fullscreen = await asyncio.to_thread(self._fullscreen_identity, snap)
            mac_infobar = await asyncio.to_thread(self._infobar_identity, snap)
            ax_resolve, cached_win = await asyncio.to_thread(self._build_ax_resolver, snap)
            mac_text = await asyncio.to_thread(self._web_text_attributes, snap, ax_resolve)
            mac_sections = await asyncio.to_thread(self._web_control_sections, snap, ax_resolve)
            mac_links = await asyncio.to_thread(self._link_resources, snap, ax_resolve)
            mac_controls = await asyncio.to_thread(self._control_identities, snap, mac_sections, ax_resolve)
            mac_opaque_controls, mac_census_only = await asyncio.to_thread(
                self._opaque_control_identities, snap, ax_resolve, cached_win
            )
            mac_chrome = await asyncio.to_thread(self._truncated_chrome_supplement, snap)
        observed = menu_from_snapshot(
            snap, budget=budget, include_menu_bar=include_menu_bar, linux_text=linux_text,
            mac_text=mac_text,
            mac_sections=mac_sections,
            mac_links=mac_links,
            mac_controls=mac_controls,
            mac_opaque_controls=mac_opaque_controls,
            mac_census_only=mac_census_only,
            mac_fullscreen=mac_fullscreen,
            mac_infobar=mac_infobar,
            mac_chrome=mac_chrome,
        )
        if electron_ax_asleep:
            observed.menu.omitted["electron_ax_asleep_requires_foreground"] = 1
        if linux_text is not None:
            # Linux window managers may report the desktop ID as the app name.
            # Resolve its display name only through a unique same-process row;
            # an unrelated name or different PID must still fail caller scope.
            if (observed.pid == self.pid and "." in observed.app_name
                    and callable(getattr(self.driver, "list_apps", None))):
                from jevdual.effectors.cua import list_apps_input

                apps = (await self.driver.list_apps(list_apps_input())).apps
                matches = [app for app in apps if app.pid == self.pid and observed.app_name.casefold() in {
                    str(app.name or "").casefold(), str(getattr(app, "bundle_id", None) or "").casefold()
                }]
                if len(matches) == 1 and matches[0].name:
                    observed = dataclasses.replace(
                        observed, app_name=matches[0].name,
                        menu=dataclasses.replace(observed.menu, url=f"app://{matches[0].name}"),
                    )
            unavailable = sum("value" not in proof for proof in linux_text.values())
            if unavailable:
                observed.menu.omitted["exact_text_unqualified"] = unavailable
        if self.observation_guard is not None and observed.app_name in {"Chrome", "Google Chrome"}:
            from jevdual.chrome_scope import capture

            observed = dataclasses.replace(
                observed, chrome_scope=capture(observed.pid, observed.window_id).to_record()
            )
        if self.observation_guard is not None:
            self.observation_guard(observed)
        if capture_path is not None:
            capture, error = _visual_capture(snap, capture_path)
            observed = dataclasses.replace(observed, visual_capture=capture, visual_capture_error=error)
        elif screenshot_path is not None:
            observed = dataclasses.replace(observed, visual_capture_error="scope_guard_withheld_pixels")
        if trace:
            retain(trace[0], {"pid": self.pid, "window_id": self.window_id, "row_trace_url": trace[1],
                              "qualify_rows": True, "full_output": True, "include_accessibility_tree": True,
                              "max_elements": max_elements, "query": query}, snap, observed.menu.candidates)
        self.last = observed
        if observed.snapshot_id:
            self._snapshots[observed.snapshot_id] = observed
            if len(self._snapshots) > 16:
                oldest = next(iter(self._snapshots))
                del self._snapshots[oldest]
        return self.last

    def _is_electron_app(self, app_name: str) -> bool:
        """Best-effort check whether ``self.pid`` / ``app_name`` is an Electron/Chromium desktop app."""
        if app_name.strip().casefold() in _ELECTRON_APP_NAMES:
            return True
        try:
            import psutil

            proc = psutil.Process(self.pid)
            exe = proc.exe() or ""
            if "electron" in exe.casefold():
                return True
            parent_dir = Path(exe).resolve().parent.parent
            if (parent_dir / "Frameworks" / "Electron Framework.framework").exists() or (
                parent_dir / "Resources" / "app.asar"
            ).exists():
                return True
        except Exception as exc:  # noqa: BLE001 - test pids or exited procs are never Electron
            log.debug("Electron detection skipped for pid %s: %s", self.pid, exc)
        return False

    def _build_ax_resolver(self, snapshot: Any) -> tuple[Callable[[str, Any], Any], Any]:
        """Build a per-observation single-walk AX resolver to eliminate redundant O(N) root walks."""
        rows = list(_get(snapshot, "elements") or [])
        needed_roles: set[str] = set()
        for row in rows:
            role = _get(row, "role")
            if not _get(row, "element_token") or _get(row, "element_index") is None:
                continue
            if (role in _TEXT_AX_ROLES and _get(row, "in_web_content")) or (
                role in ("AXLink", "AXButton", "AXPopUpButton") and _get(row, "enabled") is not False
            ):
                needed_roles.add(role)
        indexer = getattr(self.ax, "index_window_roles", None)
        if not needed_roles or not callable(indexer):
            return (lambda role, frame: self.ax.resolve(self.pid, self.window_id, role, frame)), None
        from jevdual import ax as _real_ax

        if self.ax is _real_ax and (
            self.ax.resolve is not _real_ax._REAL_RESOLVE
            or self.ax.window_element is not _real_ax._REAL_WINDOW_ELEMENT
        ):
            return (lambda role, frame: self.ax.resolve(self.pid, self.window_id, role, frame)), None
        try:
            win, by_role = indexer(self.pid, self.window_id, needed_roles)
        except Exception:  # noqa: BLE001 - fall back to direct resolve on error
            return (lambda role, frame: self.ax.resolve(self.pid, self.window_id, role, frame)), None
        frame_cache: dict[int, Any] = {}

        def _cached_frame(el: Any) -> Any:
            key = id(el)
            if key not in frame_cache:
                frame_cache[key] = self.ax.frame_of(el)
            return frame_cache[key]

        def resolve_cached(role: str, frame: Any) -> Any:
            cands = by_role.get(role)
            if cands is None:
                return self.ax.resolve(self.pid, self.window_id, role, frame)
            hits = cands
            if frame is not None and len(cands) > 1:
                hits = [e for e in cands if (f := _cached_frame(e)) is not None and f.near(frame)]
            if len(hits) != 1:
                raise self.ax.AXError(
                    "element_ambiguous" if hits else "element_missing",
                    f"{len(hits)} {role} elements match in window {self.window_id}"
                    + (f" at {frame}" if frame is not None else ""),
                )
            return hits[0]

        return resolve_cached, win

    def _truncated_chrome_supplement(self, snapshot: Any) -> list[dict[str, Any]]:
        """When a macOS snapshot is truncated/incomplete and contains no AXToolbar/AXTabGroup
        chrome (e.g. Activity Monitor's 521-row AXOutline starving AXToolbar), read top-level
        window chrome directly via bounded AX traversal."""
        if not (_get(snapshot, "truncated") or not _get(snapshot, "elements_complete", True)):
            return []
        rows = _get(snapshot, "elements") or []
        if any(_get(r, "role") in _CHROME_CONTAINER_ROLES for r in rows):
            return []
        getter = getattr(self.ax, "window_chrome_elements", None)
        if not callable(getter):
            return []
        try:
            items = getter(self.pid, self.window_id)
        except Exception:  # noqa: BLE001 - unreadable chrome never breaks observation
            return []
        return list(items) if isinstance(items, list) else []

    def _fullscreen_identity(self, snapshot: Any) -> dict[int, dict[str, Any]]:
        """Project independent native window semantics, never infer a cached SDK token by geometry."""
        if (not self.window_controls or _get(snapshot, "pid") != self.pid or _get(snapshot, "window_id") != self.window_id
                or _get(snapshot, "truncated") or _get(snapshot, "degraded")
                or any(_get(row, "element_index") == FULLSCREEN_CONTROL_ID
                       for row in _get(snapshot, "elements") or [])):
            return {}
        try:
            win, button, proof = self.ax.fullscreen_control(self.pid, self.window_id)
            self._fullscreen_refs[FULLSCREEN_CONTROL_ID] = (win, button)
            return {FULLSCREEN_CONTROL_ID: proof}
        except Exception:  # noqa: BLE001 - unreadable native semantics never expose a new control
            return {}

    def _infobar_identity(self, snapshot: Any) -> dict[int, dict[str, Any]]:
        """Project independent native window semantics, never infer a cached SDK token by geometry."""
        if (not self.window_controls or _get(snapshot, "pid") != self.pid or _get(snapshot, "window_id") != self.window_id
                or _get(snapshot, "truncated") or _get(snapshot, "degraded")
                or any(_get(row, "element_index") == INFOBAR_CONTROL_ID
                       for row in _get(snapshot, "elements") or [])):
            return {}
        try:
            win, button, tabs, proof = self.ax.infobar_control(self.pid, self.window_id)
            self._infobar_refs[INFOBAR_CONTROL_ID] = (win, button, tabs)
            return {INFOBAR_CONTROL_ID: proof}
        except Exception:  # noqa: BLE001 - unreadable native semantics never expose a new control
            return {}

    def _web_text_attributes(self, snapshot: Any, resolve_fn: Callable[[str, Any], Any] | None = None) -> dict[int, dict[str, Any]]:
        """Read real AX values and placeholders before deduplication and identity classification.

        The pinned CUA contract substitutes AXPlaceholderValue for an empty AXValue and omits a
        separate placeholder field. This bounded, read-only supplement keeps them separate even
        after typing. Secure fields are never read. Unresolved fields retain conservative projection.
        """
        resolve_el = resolve_fn or (lambda r, f: self.ax.resolve(self.pid, self.window_id, r, f))
        out: dict[int, dict[str, Any]] = {}
        attempts = 0
        rows = list(_get(snapshot, "elements") or [])
        by_index = {int(_get(row, "element_index")): row for row in rows
                    if _get(row, "element_index") is not None}
        peers: dict[tuple[str, str, str | None], list[int]] = {}
        for row in rows:
            role, index, frame = _get(row, "role"), _get(row, "element_index"), _get(row, "frame")
            if (role not in _TEXT_AX_ROLES or not _get(row, "in_web_content")
                    or index is None or not _get(row, "element_token")):
                continue
            projected_role = ROLE_MAP[role][0]
            label = (_clean(_get(row, "label"), _LABEL_CAP)
                     or _clean(_get(row, "value_description"), _LABEL_CAP) or projected_role)
            if _get(row, "value") not in (None, "") and label == _clean(_get(row, "value"), _LABEL_CAP):
                label = "text area" if role == "AXTextArea" else projected_role
            peers.setdefault((projected_role, label, _section_of(row, by_index)), []).append(int(index))
            if frame is None or attempts >= 32:
                continue
            attempts += 1
            try:
                coordinates = [_get(frame, key) for key in ("x", "y", "w", "h")]
                if any(value is None for value in coordinates):
                    continue
                element = resolve_el(role, self.ax.Frame(*coordinates))
                actual = self.ax.value(element)
                placeholder = self.ax.placeholder(element)
                proof = {"value": actual}
                if placeholder:
                    proof["placeholder"] = placeholder
                out[int(index)] = proof
            except Exception:  # noqa: BLE001, S112 - unreadable keeps the SDK representation
                continue
        for indices in peers.values():
            if any(index not in out for index in indices):
                # An unreadable generic peer may carry the same placeholder. Retain the hint as
                # descriptive evidence but do not let a successful partial read prove uniqueness.
                for index in indices:
                    if index in out:
                        out[index]["placeholder_qualified"] = False
        return out

    def _link_resources(self, snapshot: Any, resolve_fn: Callable[[str, Any], Any] | None = None) -> dict[int, str]:
        """Read exact bound AXLink URLs before pruning; incomplete peer groups stay ambiguous."""
        resolve_el = resolve_fn or (lambda r, f: self.ax.resolve(self.pid, self.window_id, r, f))
        out: dict[int, str] = {}
        attempts = 0
        for row in _get(snapshot, "elements") or []:
            index, frame = _get(row, "element_index"), _get(row, "frame")
            if (_get(row, "role") != "AXLink" or index is None or frame is None
                    or not _get(row, "element_token") or _get(row, "enabled") is False or attempts >= 64):
                continue
            attempts += 1
            try:
                coordinates = [_get(frame, key) for key in ("x", "y", "w", "h")]
                if any(value is None for value in coordinates):
                    continue
                element = resolve_el("AXLink", self.ax.Frame(*coordinates))
                label = _get(row, "label") or _get(row, "value_description")
                if not isinstance(label, str) or not label:
                    continue
                url = self.ax.link_url(element, label=label)
                if isinstance(url, str) and url:
                    out[int(index)] = url
            except Exception:  # noqa: BLE001, S112 - unreadable peers cannot qualify one another
                continue
        return out

    def _control_identities(
        self, snapshot: Any, sections: dict[int, str], resolve_fn: Callable[[str, Any], Any] | None = None
    ) -> dict[int, tuple[str, str]]:
        resolve_el = resolve_fn or (lambda r, f: self.ax.resolve(self.pid, self.window_id, r, f))
        rows = list(_get(snapshot, "elements") or [])
        by_index = {int(_get(row, "element_index")): row for row in rows if _get(row, "element_index") is not None}
        groups: dict[tuple[str, str, str | None], list[Any]] = {}
        for row in rows:
            role, index = _get(row, "role"), _get(row, "element_index")
            if (role not in ("AXButton", "AXPopUpButton") or index is None
                    or not _get(row, "element_token") or _get(row, "enabled") is False):
                continue
            label = _clean(_get(row, "label"), _LABEL_CAP) or _clean(_get(row, "value_description"), _LABEL_CAP) or ROLE_MAP[role][0]
            if ROLE_MAP[role][0] in _TEXT_ROLES and _get(row, "value") not in (None, "") and label == _clean(_get(row, "value"), _LABEL_CAP):
                label = ROLE_MAP[role][0]
            groups.setdefault((ROLE_MAP[role][0], label, sections.get(int(index)) or _section_of(row, by_index)), []).append(row)
        out: dict[int, tuple[str, str]] = {}
        attempts = 0
        for peers in sorted(groups.values(), key=lambda group: len(group) == 1):
            if attempts + len(peers) > 64:
                continue
            proofs = []
            for row in peers:
                attempts += 1
                try:
                    frame, label = _get(row, "frame"), _get(row, "label") or _get(row, "value_description")
                    coordinates = [_get(frame, key) for key in ("x", "y", "w", "h")]
                    if any(value is None for value in coordinates) or not isinstance(label, str) or not label:
                        break
                    expected_frame = self.ax.Frame(*coordinates)
                    element = resolve_el(_get(row, "role"), expected_frame)
                    actual_frame = self.ax.frame_of(element)
                    if actual_frame is None or not actual_frame.near(expected_frame):
                        break
                    proof = self.ax.control_identity(element, label=label)
                    if not proof:
                        break
                    proofs.append(proof)
                except Exception:  # noqa: BLE001 - partial group evidence never clears ambiguity
                    break
            if len(proofs) != len(peers):
                continue
            try:
                if (len({proof["dom_id"] for proof in proofs}) != len(peers)
                        or len({proof["document_url"] for proof in proofs}) != 1
                        or not all(self.ax.same_element(proofs[0]["web_area"], proof["web_area"]) for proof in proofs)):
                    continue
            except Exception:  # noqa: BLE001, S112 - unknown ancestor equality cannot qualify the group
                continue
            out.update({int(_get(row, "element_index")): (proof["dom_id"], proof["document_url"])
                        for row, proof in zip(peers, proofs, strict=True)})
        return out

    def _opaque_control_identities(
        self, snapshot: Any, resolve_fn: Callable[[str, Any], Any] | None = None, cached_win: Any = None
    ) -> tuple[dict[int, tuple[str, str]], set[int]]:
        """Bounded all-observed web-button census, including named/disabled ID collisions."""
        resolve_el = resolve_fn or (lambda r, f: self.ax.resolve(self.pid, self.window_id, r, f))
        rows = [row for row in (_get(snapshot, "elements") or [])
                if _get(row, "in_web_content") and _get(row, "role") in ("AXButton", "AXPopUpButton")]
        if not rows or len(rows) > 64:
            return {}, set()
        # Skip this additional direct-AX census when no potentially unnamed control exists.
        if not any(not _get(row, "label") and not _get(row, "value_description") for row in rows):
            return {}, set()
        proofs, census_only = [], set()
        try:
            window = cached_win if cached_win is not None else self.ax.window_element(self.pid, self.window_id)
            for row in rows:
                index, frame = _get(row, "element_index"), _get(row, "frame")
                coordinates = [_get(frame, key) for key in ("x", "y", "w", "h")]
                if index is None or not _get(row, "element_token"):
                    return {}, set()
                named_peer = any(v is None for v in coordinates)
                label = _get(row, "label") or _get(row, "value_description")
                if named_peer:
                    element = self.ax.unique_named_control(window, pid=self.pid, role=_get(row, "role"), label=label)
                    census_only.add(int(index))
                else:
                    expected = self.ax.Frame(*coordinates)
                    element = resolve_el(_get(row, "role"), expected)
                    actual = self.ax.frame_of(element)
                    if actual is None or not actual.near(expected):
                        return {}, set()
                proof = self.ax.control_backing(element, pid=self.pid, window=window, role=_get(row, "role"))
                if not proof or (named_peer and not self.ax.exact_control_name(element, role=_get(row, "role"), label=label)):
                    return {}, set()
                proofs.append(proof)
            if census_only and len({proof["document_url"] for proof in proofs}) != 1:
                return {}, set()
            # Distinct document objects claiming the same URL cannot qualify one another.
            for left in proofs:
                if any(left["document_url"] == right["document_url"]
                       and not self.ax.same_element(left["web_area"], right["web_area"]) for right in proofs):
                    return {}, set()
            counts = Counter((proof["document_url"], proof["dom_id"]) for proof in proofs if proof["dom_id"])
            if census_only and any(count > 1 for count in counts.values()):
                return {}, set()
            return {int(_get(row, "element_index")): (proof["dom_id"], proof["document_url"])
                    for row, proof in zip(rows, proofs, strict=True)
                    if proof["unnamed"] and proof["dom_id"] and counts[proof["document_url"], proof["dom_id"]] == 1
                    and not _get(row, "label") and not _get(row, "value_description")
                    and _get(row, "value") in (None, "") and _get(row, "enabled") is True
                    and int(_get(row, "element_index")) not in census_only
                    and "AXPress" in (_get(row, "actions") or ())}, census_only
        except Exception:  # noqa: BLE001 - unreadable census never grants opaque identity
            return {}, set()

    def _web_control_sections(
        self, snapshot: Any, resolve_fn: Callable[[str, Any], Any] | None = None
    ) -> dict[int, str]:
        """Recover explicit AX ancestor labels for repeated web controls whose groups CUA drops.

        Qualification is all-or-none per duplicate group. An unreadable peer might have the same
        section as the selected control; keeping only a successful read would hide that ambiguity.
        """
        resolve_el = resolve_fn or (lambda r, f: self.ax.resolve(self.pid, self.window_id, r, f))
        groups: dict[tuple[str, str], list[Any]] = {}
        for row in _get(snapshot, "elements") or []:
            role = _get(row, "role")
            label = (_clean(_get(row, "label"), _LABEL_CAP)
                     or _clean(_get(row, "value_description"), _LABEL_CAP)
                     or _clean(_get(row, "value"), _LABEL_CAP))
            if (role in {"AXLink", "AXButton"} and label and _get(row, "in_web_content")
                    and _get(row, "element_token")):
                groups.setdefault((role, label), []).append(row)
        out: dict[int, str] = {}
        attempts = 0
        for (role, _), rows in groups.items():
            if len(rows) < 2 or attempts + len(rows) > 32:
                continue
            qualified: dict[int, str] = {}
            for row in rows:
                attempts += 1
                try:
                    frame = _get(row, "frame")
                    coordinates = [_get(frame, key) for key in ("x", "y", "w", "h")]
                    if any(value is None for value in coordinates):
                        continue
                    element = resolve_el(role, self.ax.Frame(*coordinates))
                    section = _clean(self.ax.semantic_section(element), 60)
                    if section:
                        qualified[int(_get(row, "element_index"))] = section
                except Exception:  # noqa: BLE001, S112 - no guessed identity on an unreadable peer
                    continue
            if len(qualified) == len(rows):
                out.update(qualified)
        return out

    def _target(self) -> Any:
        from jevdual.effectors.cua import window_target

        return window_target(pid=self.pid, window_id=self.window_id)

    def _require_fresh(self, nm: NativeMenu, id: int) -> tuple[Candidate, str]:
        if self.last is None or nm.snapshot_id != self.last.snapshot_id:
            raise NativeBridgeError(
                "stale",
                f"decision came from snapshot {nm.snapshot_id!r}, current is "
                f"{getattr(self.last, 'snapshot_id', None)!r}; reobserve",
            )
        cand = nm.menu.candidate(id)
        token = nm.token(id)
        if (cand is not None and id == FULLSCREEN_CONTROL_ID and cand.native_window_control is not None
                and qualified_control_identity(cand) is not None):
            return cand, ""  # native semantic action; never passed to the SDK
        if (cand is not None and id == INFOBAR_CONTROL_ID and cand.native_infobar_control is not None
                and qualified_control_identity(cand) is not None):
            return cand, ""
        if cand is None or token is None:
            raise NativeBridgeError("target_missing", f"id {id} is not on the menu from {nm.snapshot_id}")
        return cand, token

    def _require_unambiguous(self, nm: NativeMenu, id: int) -> None:
        peers = peer_position(nm.menu.candidates, id)
        if id in nm.ambiguous_targets or (peers is not None and peers[1] > 1):
            cand = nm.menu.candidate(id)
            raise NativeBridgeError(
                "target_ambiguous",
                f"[{id}] {cand.label if cand else ''!r} has alike native controls without qualified "
                "backing identity; position, state and a fresh token cannot distinguish them. "
                "Nothing dispatched. Use a distinctly labelled or scoped control.",
            )

    async def _live(self, nm: NativeMenu, id: int, operation: str) -> tuple[NativeMenu, int]:
        """Reobserve and find the decided unique element again: the same (role, label, section), its
        id kept when it still names it, else the unique element that does. Ambiguous controls refuse
        because their identity is unavailable. A changed text value or checkbox state, or a missing
        control, also refuses the step."""
        self._require_unambiguous(nm, id)
        fresh = await self.observe()
        return fresh, self._rematch(nm, fresh, id, operation)

    def _rematch(self, nm: NativeMenu, fresh: NativeMenu, id: int, operation: str) -> int:
        """The id in ``fresh`` of the decided element ``id`` of ``nm``, under ``_live``'s rules."""
        cand = nm.menu.candidate(id)
        assert cand is not None
        if any(
            isinstance(ctrl, dict) and ctrl.get("secret_redacted")
            for ctrl in (cand.native_row_control, cand.native_window_control, cand.native_infobar_control)
        ):
            raise NativeBridgeError(
                "target_secret_redacted",
                "the selected native control identity contained a redacted secret and cannot be re-targeted",
            )
        self._require_unambiguous(nm, id)
        key = (cand.role, cand.label, cand.section, cand.placeholder, qualified_link_href(cand), qualified_control_identity(cand))
        same = fresh.menu.candidate(id)
        if same is not None and qualified_control_identity(cand) is not None and qualified_control_identity(same) != qualified_control_identity(cand):
            raise NativeBridgeError("target_changed", "the selected native control identity changed or lost document qualification")
        if same is not None and qualified_link_href(cand) is not None and qualified_link_href(same) != qualified_link_href(cand):
            raise NativeBridgeError("target_changed", "the selected native link resource changed or lost qualification")
        if same is not None and (same.role, same.label, same.section, same.placeholder, qualified_link_href(same), qualified_control_identity(same)) == key:
            hit = same
        else:
            matches = [c for c in fresh.menu.candidates
                       if (c.role, c.label, c.section, c.placeholder, qualified_link_href(c), qualified_control_identity(c)) == key]
            if len(matches) != 1:
                shifted = (
                    f" (now occupied by {same.label!r} ({same.role}))"
                    if same is not None and (same.role, same.label) != (cand.role, cand.label)
                    else ""
                )
                raise NativeBridgeError(
                    "target_changed",
                    f"[{id}] {cand.label!r} is {'gone' if not matches else 'no longer unique'} in the window now{shifted}",
                )
            hit = matches[0]
        self._require_unambiguous(fresh, hit.id)
        if cand.placeholder and nm.text_scope_signature != fresh.text_scope_signature:
            raise NativeBridgeError(
                "target_changed", "the form's text fields changed since the decision; choose again"
            )
        if operation in ("type", "append", "enter") and _norm_tail(nm.values.get(id, "")) != _norm_tail(
            fresh.values.get(hit.id, "")
        ):
            raise NativeBridgeError(
                "precondition_changed", f"[{id}] {cand.label!r} holds different text than when decided"
            )
        if (cand.checked is not None and hit.checked != cand.checked) or (
            cand.pressed is not None and hit.pressed != cand.pressed
        ):
            raise NativeBridgeError(
                "precondition_changed", f"[{id}] {cand.label!r} changed state since the decision"
            )
        return hit.id

    def _not_sent(
        self, operation: str, target: int, label: str, code: str, reason: str, delivery: str
    ) -> NativeEffect:
        return NativeEffect(
            operation,
            target,
            label,
            "refused",
            None,
            (),
            reason[:200],
            code,
            delivery=delivery,
            dispatched=False,
            delivered_count=0,
            delivery_basis="qualified_gate",
        )

    def _effect(self, operation: str, target: int, label: str, outcome: Any, delivery: str) -> NativeEffect:
        if isinstance(outcome, NativeEffect):
            return dataclasses.replace(outcome, delivery=delivery)
        if isinstance(outcome, BaseException):
            refusal = _pre_dispatch_refusal(outcome)
            if refusal is not None:
                ref_code, ref_msg = refusal
                return self._not_sent(operation, target, label, ref_code, ref_msg, delivery)
            code = (
                getattr(outcome, "error_code", None)
                or getattr(outcome, "code", None)
                or getattr(outcome, "reason", None)
                or type(outcome).__name__
            )
            from jevdual.ax import AXError

            if (isinstance(outcome, NativeBridgeError) and not outcome.dispatched) or (
                isinstance(outcome, AXError) and code in _MENU_NOT_PRESSED
            ):
                return dataclasses.replace(
                    self._not_sent(operation, target, label, str(code), str(outcome), delivery),
                    native_readback=getattr(outcome, "diagnostic", None),
                )
            return NativeEffect(
                operation,
                target,
                label,
                "unverifiable",
                None,
                (),
                str(outcome)[:200],
                str(code),
                delivery=delivery,
            )
        if outcome is _PRESSED:
            return NativeEffect(
                operation,
                target,
                label,
                "unverifiable",
                route="accessibility",
                summary="menu item press acknowledged; application effect not verified",
                delivery=delivery,
                delivered_count=1,
                delivery_basis="ax_menu_press_ack",
            )
        eff = effect_from_action_result(operation, target, label, outcome)
        return dataclasses.replace(eff, delivery=delivery)

    async def _foreground(
        self, operation: str, target: int, label: str, call: Any, *, why: str
    ) -> NativeEffect:
        """One foreground step: asked of the posture first, the front app read before and after."""
        await self._require_target_allowed(context=operation)
        refusal = self.policy.permits("foreground", why=why)
        if refusal is not None:
            return self._not_sent(operation, target, label, refusal.code, refusal.reason, "foreground")
        if sys.platform == "linux":
            # CUA verifies the exact X11 active window and core focus itself.
            # An exclusive desktop has no shared-user restoration contract.
            if self.policy.mode != "exclusive_desktop":
                return self._not_sent(operation, target, label, "platform_posture_unavailable",
                                      "Linux foreground input requires exclusive_desktop", "foreground")
            try:
                outcome = await call()
            except Exception as exc:  # noqa: BLE001 - never retry uncertain input
                outcome = exc
            if _linux_foreground_no_send(outcome):
                return self._not_sent(operation, target, label, "foreground_unavailable",
                                      str(outcome.text), "foreground")
            return self._effect(operation, target, label, outcome, "foreground")
        from jevdual.drag import ButtonMayBeDown

        before = self.policy.before_foreground()
        prior_inputs = self._foreground_inputs
        try:
            outcome = await call()
        except ButtonMayBeDown:
            # Stop observing without activating anything while the button may be held.
            with contextlib.suppress(Exception):
                self.policy.after_foreground(before)
            raise
        except Exception as exc:  # noqa: BLE001 - delivery may be uncertain
            outcome = exc
        # Give the front back when our window still holds it (bring_to_front leaves it there, and
        # invoke_menu re-activated our app 34 ms after the person had moved away, Q15 smoke 2026-09-25).
        # It goes to the person's latest choice during the step, never to where they were before it.
        act = self.policy._activity()
        if act.frontmost_pid() == self.pid:
            restore_target = self.policy.persons_choice(self.pid, before.get("front_before"))
            if restore_target not in (None, self.pid):
                ok = act.activate(int(restore_target))  # type: ignore[arg-type]
                before = {**before, "handed_back": restore_target, "hand_back_ok": ok}
        rec = self.policy.after_foreground(before)
        eff = self._effect(operation, target, label, outcome, "foreground")
        if not eff.dispatched and self._foreground_inputs != prior_inputs:
            # A failed menu/chord gate cannot erase a title-bar click already attempted.
            eff = dataclasses.replace(
                eff,
                effect="unverifiable",
                dispatched=True,
                delivery_basis="unknown",
                delivered_count=None,
            )
        note = "front app restored" if rec.get("restored") else "front app changed"
        return dataclasses.replace(eff, foreground=rec, summary=f"foreground ({note}); {eff.summary}"[:200])

    def _web_focus_stop(
        self, target: int, label: str, result: Any, delivery: str, *, selection: bool = False
    ) -> NativeEffect | None:
        """Distinguish a proven pre-dispatch focus refusal from uncertain input."""
        try:
            proof = json.loads(getattr(result, "structured_json", None) or "{}")
        except (TypeError, ValueError):
            proof = {}
        if not isinstance(proof, dict):
            proof = {}
        code = "target_focus_unconfirmed"
        action = getattr(result, "action", None)
        codes = (proof.get("code"), getattr(result, "error_code", None),
                 getattr(getattr(action, "error", None), "code", None))
        if code not in codes:
            return None
        dispatch = getattr(action, "delivery", None)
        delivered = getattr(dispatch, "delivered_count", None)
        count = "delivered_keys" if selection else "delivered_chars"
        if not (
            getattr(result, "is_error", False) is True
            and proof.get("code") == code and all(c in (None, code) for c in codes)
            and proof.get("effect") == "refused" and proof.get("dispatched") is False
            and type(proof.get(count)) is int and proof[count] == 0
            and ("delivered_chars" if selection else "delivered_keys") not in proof
            and proof.get("delivery_mode", "foreground") == delivery
            and _enum_name(getattr(action, "effect", None)) in (None, "refused")
            and _enum_name(getattr(dispatch, "mode", None)) in (None, delivery)
            and (delivered is None or type(delivered) is int and delivered == 0)
        ):
            return NativeEffect(
                "type", target, label, "unverifiable", error_code=code, delivery=delivery,
                summary="the focus failure did not establish whether input was sent",
            )
        step = "selection" if selection else "text"
        return dataclasses.replace(
            self._not_sent("type", target, label, code,
                           f"the driver could not confirm focus on the exact web field before {step}", delivery),
            native_readback={
                "producer": "cua_driver", "kind": f"{delivery}_web_text_delivery",
                f"{step}_dispatch": {key: proof[key] for key in ("code", "effect", "dispatched", count)},
            },
        )

    async def _key_route(
        self, operation: str, target: int, label: str, key: str, mods: list[str], token: str | None
    ) -> NativeEffect:
        """A key posted to the bound process in the background, focusing ``token`` first when given (one
        Driver call, so the element and the key cannot come apart). When the process owns other windows
        the Driver refuses; the step then needs the foreground, which the posture grants or refuses."""
        args: dict[str, Any] = {
            "pid": self.pid,
            "window_id": self.window_id,
            "key": key,
            "delivery_mode": "background",
        }
        if mods:
            args["modifiers"] = list(mods)
        if token is not None:
            args["element_token"] = token
        if self.session:
            args["session"] = self.session
        if sys.platform == "linux":
            # Linux has no background keyboard delivery; match hotkey(): escalate to foreground
            # when posture permits (exclusive_desktop), or return a truthful pre-dispatch refusal.
            if self.policy.mode == "background_only":
                return self._not_sent(
                    operation,
                    target,
                    label,
                    "background_input_unsupported",
                    "Linux background key delivery is not available; use exclusive_desktop foreground posture",
                    "background",
                )
            fg_args = {**args, "delivery_mode": "foreground"}

            async def linux_foreground_call() -> Any:
                if self.observation_guard is not None:
                    await self.observe()
                return await self.driver.call_tool("press_key", json.dumps(fg_args))

            return await self._foreground(
                operation,
                target,
                label,
                linux_foreground_call,
                why=f"{label} (Linux key delivery requires foreground)",
            )
        try:
            outcome = await self.driver.call_tool("press_key", json.dumps(args))
        except Exception as exc:  # noqa: BLE001 - delivery may be uncertain
            outcome = exc
        if operation == "type":
            stop = self._web_focus_stop(target, label, outcome, "background", selection=True)
            if stop is not None:
                return stop
        background = self._effect(operation, target, label, outcome, "background")
        # Only the SDK's structured no-send refusal authorizes another input.
        # Prose, exceptions and contradictory positive delivery stay uncertain.
        if not _keyboard_ambiguity_no_send(outcome, background, self.pid, self.window_id):
            return background
        fg = {**args, "delivery_mode": "foreground"}

        async def foreground_call() -> Any:
            if self.observation_guard is not None:
                await self.observe()
            key_result = await self.driver.call_tool("press_key", json.dumps(fg))
            if operation == "type":
                stop = self._web_focus_stop(target, label, key_result, "foreground", selection=True)
                if stop is not None:
                    return stop
            return key_result

        eff = await self._foreground(
            operation,
            target,
            label,
            foreground_call,
            why=f"{label} (the process owns other windows, so a background key cannot be proven to reach this one; {AMBIGUITY})",
        )
        if not eff.dispatched:
            return dataclasses.replace(eff, evidence=(*eff.evidence, f"background: {AMBIGUITY}"))
        return eff

    async def _append(
        self,
        nm: NativeMenu,
        id: int,
        cand: Candidate,
        text: str,
        precondition: AppendPrecondition | None = None,
        *,
        delivery_check: Callable[[], None] | None = None,
    ) -> NativeEffect:
        """Insert at the end of the exact value through AX and require ``after == before + inserted``.
        Nothing is rebuilt from a preview; a value that no longer matches the decision is refused before
        writing."""
        role = nm.ax_roles.get(id, "AXTextArea")
        frame = nm.frames.get(id)
        ax = self.ax
        insertion_started = False
        try:
            if precondition is not None and (role != precondition.role or frame != precondition.frame):
                return self._not_sent(
                    "append",
                    id,
                    cand.label,
                    "target_changed",
                    "the original field role or frame changed; nothing written",
                    "background",
                )
            el = ax.resolve(self.pid, self.window_id, role, ax.Frame(*frame) if frame else None)
            if precondition is not None:
                if ax.frame_of(el) != ax.Frame(*precondition.frame):
                    return self._not_sent(
                        "append",
                        id,
                        cand.label,
                        "target_changed",
                        "the original field frame changed; nothing written",
                        "background",
                    )
                if not ax.can_insert(el):
                    return self._not_sent(
                        "append",
                        id,
                        cand.label,
                        "not_writable",
                        "exact insertion is no longer available; nothing written",
                        "background",
                    )
            exact = ax.value(el)
            changed = (
                exact != precondition.value
                if precondition is not None
                else (exact != nm.values.get(id) if sys.platform == "linux"
                      else _norm_tail(exact) != _norm_tail(nm.values.get(id, "")))
            )
            if changed:
                return self._not_sent(
                    "append",
                    id,
                    cand.label,
                    "precondition_changed",
                    "the field holds different text than when the step was decided; nothing written",
                    "background",
                )
            if precondition is not None:
                # The higher-level adapter supplies a trusted readonly check of
                # process/file identity. It runs after live observation and field reads.
                if precondition.resource_check is not None and not precondition.resource_check():
                    return self._not_sent(
                        "append",
                        id,
                        cand.label,
                        "lost_identity",
                        "the original resource changed; nothing written",
                        "background",
                    )
                document = self.document_path(precondition.document)
                if precondition.document is not None and (
                    not document or Path(document).resolve() != Path(precondition.document).resolve()
                ):
                    return self._not_sent(
                        "append",
                        id,
                        cand.label,
                        "lost_identity",
                        "the original document changed; nothing written",
                        "background",
                    )
                if ax.frame_of(el) != ax.Frame(*precondition.frame) or not ax.can_insert(el):
                    return self._not_sent(
                        "append",
                        id,
                        cand.label,
                        "target_changed",
                        "the original field changed; nothing written",
                        "background",
                    )
            sep = "" if exact == "" or exact.endswith("\n") else "\n"
            if delivery_check is not None:
                delivery_check()
            insertion_started = True
            before, after = ax.insert_at_end(el, sep + text, expect=exact)
        except ax.AXError as exc:
            # insert_at_end checks these preconditions before its first write. Other errors
            # from inside insertion may originate from the readback after a successful write.
            not_sent = not insertion_started or exc.reason in (
                "precondition_changed",
                "insert_unsupported_libreoffice",
            )
            return NativeEffect(
                "append",
                id,
                cand.label,
                "refused" if not_sent else "unverifiable",
                "accessibility",
                (),
                str(exc)[:200],
                exc.reason,
                delivery="background",
                dispatched=not not_sent,
                delivered_count=0 if not_sent else None,
                delivery_basis="qualified_gate" if not_sent else "unknown",
            )
        inserted = sep + text
        want = before + inserted
        complete = all(len(value) <= 65_536 for value in (before, after, want))
        readback = {
            "schema_version": 1,
            "producer": {"name": "footwork.native", "version": 1},
            "predicate": "field_equals",
            "before_value": before if complete else None,
            "observed_value": after if complete else None,
            "expected_value": want if complete else None,
            "matches": after == want,
            "complete": complete,
            "target_id": id,
            "label": cand.label,
            "role": role,
            "frame": list(frame) if frame is not None else None,
            "snapshot_id": nm.snapshot_id,
        }
        if after == before + inserted:
            return NativeEffect(
                "append",
                id,
                cand.label,
                "confirmed",
                "accessibility",
                (
                    f"value_readback: {len(before)} characters kept exactly, {len(inserted)} inserted at the end",
                ),
                "appended",
                delivery="background",
                driver_delivery="background",
                delivered_count=1,
                delivery_basis="ax_insert_ack",
                field_readback=readback,
            )
        diverge = next((i for i, (a, b) in enumerate(zip(after, want, strict=False)) if a != b), None)
        at = diverge if diverge is not None else min(len(after), len(want))
        return NativeEffect(
            "append",
            id,
            cand.label,
            "partial",
            "accessibility",
            (
                f"value_readback: expected {len(before) + len(inserted)} characters, read {len(after)}; first difference at {at}",
            ),
            "the field does not read back as the old text plus the insertion",
            "content_mismatch",
            delivery="background",
            driver_delivery="background",
            delivered_count=1,
            delivery_basis="ax_insert_ack",
            field_readback=readback,
        )

    def document_path(self, expected: str | None = None) -> str | None:
        """Linux document authority requires an explicitly scoped app contract."""
        if sys.platform != "linux":
            return self.ax.document_path(self.pid, self.window_id)
        from jevdual import linux_documents

        binding = getattr(self, "_linux_document", None)
        if binding is None:
            if expected is None:
                return None
            binding = linux_documents.bind(self.pid, self.window_id, expected)
            self._linux_document = binding
        if expected is not None and binding.path != expected:
            raise self.ax.AXError("lost_identity", "the scoped document changed")
        linux_documents.revalidate(binding)
        return binding.path

    def _type_linux(
        self, nm: NativeMenu, id: int, cand: Candidate, text: str, *,
        delivery_check: Callable[[], None] | None = None,
    ) -> NativeEffect:
        """Replace through the qualified object once, then compare complete exact text."""
        started = False
        try:
            frame = nm.frames.get(id)
            if frame is None or id not in nm.values:
                return self._not_sent("type", id, cand.label, "value_unavailable",
                                      "exact observed text and geometry are required", "background")
            target = self.ax.resolve(self.pid, self.window_id, nm.ax_roles[id], self.ax.Frame(*frame))
            if self.ax.value(target) != nm.values[id] or not self.ax.can_set_value(target):
                return self._not_sent("type", id, cand.label, "precondition_changed",
                                      "the original editable value changed", "background")
            if delivery_check is not None:
                delivery_check()
            started = True
            self.ax.set_value_ack(target, text)
            after = self.ax.value(target)
            return NativeEffect(
                "type", id, cand.label, "confirmed" if after == text else "partial", "accessibility",
                ("exact value readback matches" if after == text else "exact value readback differs",),
                "replaced text" if after == text else "text replacement differs",
                delivery="background", driver_delivery="background", delivered_count=1,
                delivery_basis="ax_set_value_ack",
            )
        except self.ax.AXError as exc:
            if not started:
                return self._not_sent("type", id, cand.label, exc.reason, str(exc), "background")
            return self._effect("type", id, cand.label, exc, "background")

    async def _type_web(
        self, nm: NativeMenu, id: int, cand: Candidate, token: str, text: str
    ) -> NativeEffect:
        """Type into a field inside web content. WebKit ignores AXValue writes there (Safari, 2026-09-25:
        the form was submitted empty), so the text is inserted with ``type_text`` (AX insertion, or the
        Driver's character synthesis where the page does not take it); a field that already holds text is
        selected first with Command-A on that element, through the key route and so through the posture.
        The field is read back: ``confirmed`` only when it holds the text."""
        label = cand.label
        # Older builds may synthesize input into a different web frame after
        # an acknowledged focus request. Check the pin before even Select All.
        if sys.platform == "darwin" and _foreground_web_text_version() not in BACKGROUND_WEB_TEXT_CUA_VERSIONS:
            return self._not_sent(
                "type", id, label, "background_web_text_runtime_unqualified",
                "background web text requires the pinned driver with exact focus checks", "background",
            )
        selected = False
        if nm.values.get(id, "").strip():
            sel = await self._key_route("type", id, label, "a", ["ctrl" if sys.platform == "linux" else "cmd"], token)
            if not sel.dispatched or sel.effect != "confirmed" or sel.error_code:
                return dataclasses.replace(sel, summary=f"select-all before typing: {sel.summary}"[:200])
            selected = True
            fresh = await self._observe_after_input()
            try:
                id = self._rematch(nm, fresh, id, "type")
                cand, token = self._require_fresh(fresh, id)
                nm = fresh
            except NativeBridgeError as exc:
                # Selection was delivered; it cannot be reported as a proven no-send even though
                # the changed form prevents the subsequent insertion. Never reuse the old token.
                raise NativeBridgeError(exc.reason, str(exc), dispatched=True) from exc
        args: dict[str, Any] = {
            "pid": self.pid,
            "window_id": self.window_id,
            "element_token": token,
            "text": text,
            "delivery_mode": "background",
        }
        if self.filmed is not None:
            args["delay_ms"] = self.filmed.type_delay_ms
        elif sys.platform == "darwin":
            # cua #7077: delay_ms=0 triggers type_text_batched which silently drops 0/620 chars
            # in background Chromium/Electron; positive pacing lands reliably.
            args["delay_ms"] = 1
        if self.session:
            args["session"] = self.session
        try:
            outcome: Any = await self.driver.call_tool("type_text", json.dumps(args))
        except Exception as exc:  # noqa: BLE001 - delivery may be uncertain
            outcome = exc
        stop = self._web_focus_stop(id, label, outcome, "background")
        eff = stop if stop is not None else self._effect("type", id, label, outcome, "background")
        typing_refused = not eff.dispatched
        if selected and not eff.dispatched:
            eff = dataclasses.replace(
                eff,
                effect="unverifiable",
                dispatched=True,
                delivery_basis="unknown",
                delivered_count=None,
            )
        if typing_refused or eff.error_code or getattr(outcome, "is_error", False):
            return eff
        after = await self._observe_after_input()
        self.last = None
        matched, got, matches_text = verify_typed_field_match(cand, after, nm, id, text)
        if matches_text:
            return dataclasses.replace(
                eff, effect="confirmed", evidence=(*eff.evidence, "value_readback: the field holds the text")
            )
        if matched is None:
            return dataclasses.replace(
                eff, effect="unverifiable",
                evidence=(*eff.evidence, "value_readback unavailable: field identity is no longer qualified"),
            )
        return dataclasses.replace(
            eff,
            effect="suspected_noop",
            evidence=(
                *eff.evidence,
                f"value_readback: the field holds {len(got or '')} characters, not the text",
            ),
        )

    async def _observe_after_input(self) -> NativeMenu:
        try:
            return await self.observe()
        except NativeBridgeError as exc:
            raise NativeBridgeError(exc.reason, str(exc), dispatched=True) from exc

    async def _type_web_foreground(
        self, nm: NativeMenu, id: int, cand: Candidate, text: str, *, text_range: tuple[int, int] | None = None
    ) -> NativeEffect:
        """Explicit foreground type, never a fallback from an uncertain background operation."""
        selection_attempted = False
        focus_preparation = None
        text_attempted = False

        async def call() -> Any:
            nonlocal selection_attempted, focus_preparation, text_attempted
            await self._front_and_key()
            current, target_id = await self._live(nm, id, "type")
            target, token = self._require_fresh(current, target_id)
            if target_id not in current.web:
                raise NativeBridgeError("web_field_changed", "the target is no longer a qualified web text field")
            if target_id not in current.values:
                raise NativeBridgeError(
                    "field_value_unreadable", "the target's current value is unreadable; selection and typing withheld"
                )
            before = current.values[target_id]
            expected = None
            if text_range is not None:
                role, frame = current.ax_roles.get(target_id), current.frames.get(target_id)
                if role is None or frame is None or nm.values.get(id) != before:
                    raise NativeBridgeError("selection_unqualified", "the exact field/value changed or is unavailable")
                element = self.ax.resolve(self.pid, self.window_id, role, self.ax.Frame(*frame))
                start, length = text_range
                try:
                    raw = before.encode("utf-16-le")
                    if len(raw) // 2 > 65_536 or start + length > len(raw) // 2:
                        raise ValueError("range outside bounded value")
                    prefix = raw[:start * 2].decode("utf-16-le")
                    selected_text = raw[start * 2:(start + length) * 2].decode("utf-16-le")
                    suffix = raw[(start + length) * 2:].decode("utf-16-le")
                    expected = prefix + text + suffix
                    if len(expected.encode("utf-16-le")) // 2 > 65_536:
                        raise ValueError("result exceeds bounded readback")
                except (UnicodeError, ValueError) as exc:
                    raise NativeBridgeError("selection_unqualified", "range splits UTF-16 text or exceeds the readable value") from exc
                focus_preparation = {"attempted": True, "acknowledged": False, "confirmed": False}
                self.ax.focus_text_field_ack(element)
                focus_preparation["acknowledged"] = True
                deadline = asyncio.get_running_loop().time() + 0.2
                while not self.ax.focused_element_matches(self.pid, self.window_id, element):
                    if asyncio.get_running_loop().time() >= deadline:
                        raise NativeBridgeError("focus_unconfirmed", "the exact bound field did not acquire independent focus")
                    await asyncio.sleep(0.02)
                current, target_id = await self._live(current, target_id, "type")
                target, token = self._require_fresh(current, target_id)
                role, frame = current.ax_roles.get(target_id), current.frames.get(target_id)
                if (role is None or frame is None or target_id not in current.web
                        or current.values.get(target_id) != before):
                    raise NativeBridgeError("selection_unqualified", "focus preparation changed the exact field/value")
                element = self.ax.resolve(self.pid, self.window_id, role, self.ax.Frame(*frame))
                if (self.policy._activity().frontmost_pid() != self.pid
                        or not self.ax.focused_element_matches(self.pid, self.window_id, element)):
                    raise NativeBridgeError("focus_unconfirmed", "the freshly resolved bound field no longer holds focus")
                focus_preparation["confirmed"] = True
                from jevdual.ax import AXError

                try:
                    selection_matches = (self.ax.value(element) == before
                                         and self.ax.selected_range(element) == text_range
                                         and self.ax.selected_text(element) == selected_text)
                except AXError as exc:
                    raise NativeBridgeError("selection_unqualified", "the exact selected range/text is unreadable") from exc
                if not selection_matches:
                    raise NativeBridgeError("selection_unqualified", "the exact selected range/text does not match the request")
            elif before:
                if _foreground_web_text_version() not in BACKGROUND_WEB_TEXT_CUA_VERSIONS:
                    return self._not_sent(
                        "type",
                        id,
                        cand.label,
                        "foreground_selection_runtime_unqualified",
                        "Replacing web text requires the qualified Footwork desktop driver build with exact focus checks before Select All.",
                        "foreground",
                    )
                selection_attempted = True
                outcome = await self.driver.call_tool("press_key", json.dumps({
                    "pid": self.pid, "window_id": self.window_id, "element_token": token,
                    "key": "a", "modifiers": ["cmd"], "delivery_mode": "foreground", "session": self.session,
                }))
                selected = self._web_focus_stop(target_id, target.label, outcome, "foreground", selection=True)
                if selected is None:
                    selected = self._effect("type", target_id, target.label, outcome, "foreground")
                if not selected.dispatched or selected.error_code or getattr(outcome, "is_error", False):
                    selection_attempted = selected.dispatched
                    return selected
                current, target_id = await self._live(current, target_id, "type")
                target, token = self._require_fresh(current, target_id)
                role, frame = current.ax_roles.get(target_id), current.frames.get(target_id)
                if role is None or frame is None:
                    raise NativeBridgeError("selection_unqualified", "the selected field has no qualified role/frame")
                element = self.ax.resolve(self.pid, self.window_id, role, self.ax.Frame(*frame))
                if self.ax.value(element) != before or self.ax.selected_range(element) != (
                    0, len(before.encode("utf-16-le")) // 2
                ):
                    raise NativeBridgeError("selection_unqualified", "the exact field/value is not wholly selected")
            text_attempted = True
            outcome = await self.driver.call_tool("type_text", json.dumps({
                "pid": self.pid, "window_id": self.window_id, "element_token": token,
                # Positive pacing disables the SDK's batched native-tail retry,
                # including when web ancestry becomes unreadable during delivery.
                "text": text, "delay_ms": 1, "delivery_mode": "foreground", "session": self.session,
            }))
            stop = self._web_focus_stop(target_id, target.label, outcome, "foreground")
            if stop is not None:
                return stop
            if text_range is None:
                return outcome
            sent = self._effect("type", target_id, target.label, outcome, "foreground")
            if not sent.dispatched or sent.error_code or getattr(outcome, "is_error", False):
                return sent
            # Read a fresh, independently resolved field after the single text call. A new
            # value is the postcondition, so rematch identity/roster without a pre-value gate.
            try:
                after = await self.observe()
                after_id = self._rematch(current, after, target_id, "readback")
                after_role, after_frame = after.ax_roles.get(after_id), after.frames.get(after_id)
                if after_role != role or after_frame is None or after_id not in after.values:
                    raise NativeBridgeError("readback_unqualified", "the edited field's exact value is unavailable")
                after_element = self.ax.resolve(self.pid, self.window_id, after_role, self.ax.Frame(*after_frame))
                actual = self.ax.value(after_element)
                if actual != after.values[after_id] or len(actual.encode("utf-16-le")) // 2 > 65_536:
                    raise NativeBridgeError("readback_unqualified", "the fresh exact field reads disagree or exceed bounds")
            except Exception:  # noqa: BLE001 - input happened; never retry an unavailable readback
                return dataclasses.replace(sent, effect="unverifiable",
                                           evidence=(*sent.evidence, "exact selected-range postcondition is unavailable"))
            finally:
                self.last = None
            readback = {
                "schema_version": 1, "producer": {"name": "footwork.native", "version": 1},
                "predicate": "field_equals", "edit_kind": "selected_range", "selected_range": list(text_range),
                "before_value": before, "observed_value": actual, "expected_value": expected,
                "matches": actual == expected, "complete": True, "target_id": after_id,
                "label": target.label, "role": after_role, "frame": list(after_frame),
                "snapshot_id": after.snapshot_id, "decision_snapshot_id": nm.snapshot_id, "decision_target_id": id,
            }
            return dataclasses.replace(
                sent, effect="confirmed" if actual == expected else "partial", field_readback=readback,
                evidence=(*sent.evidence, "exact selected-range full-value readback "
                          + ("matches" if actual == expected else "differs")),
            )

        effect = await self._foreground("type", id, cand.label, call, why=f"explicit foreground web text {cand.label!r}")
        if selection_attempted and not effect.dispatched:
            effect = dataclasses.replace(
                effect, effect="unverifiable", dispatched=True, delivery_basis="unknown", delivered_count=None,
                evidence=(*effect.evidence, "selection was attempted; subsequent typing was withheld"),
            )
        if focus_preparation is not None:
            proof = effect.native_readback or {"producer": "footwork.native", "kind": "foreground_web_text_selection"}
            proof = {**proof, "focus_preparation": focus_preparation}
            if not text_attempted:
                proof["text_dispatch"] = {"producer": "footwork.native", "dispatched": False, "delivered_chars": 0,
                                          "basis": "type_text boundary not reached"}
            effect = dataclasses.replace(effect, native_readback=proof)
            if not effect.dispatched:
                effect = dataclasses.replace(
                    effect, effect="unverifiable", dispatched=True, delivery_basis="unknown", delivered_count=None,
                    evidence=(*effect.evidence, "focus preparation was attempted; this is not proven no input"),
                )
        return effect

    async def _click_row(self, nm: NativeMenu, id: int, cand: Candidate) -> NativeEffect:
        from jevdual.native_row import action_receipt, same

        expected = cand.native_row_control
        if (qualified_control_identity(cand) is None or expected is None
                or expected["pid"] != self.pid or expected["window_id"] != self.window_id):
            raise NativeBridgeError("target_changed", "row predicate is not bound to this native window")
        if self.filmed is not None:
            return self._not_sent("click", id, cand.label, "row_filmed_unsupported",
                                  "row predicate does not authorize a filmed pointer approach", "foreground")
        self._require_unambiguous(nm, id)

        attempted = False

        async def dispatch() -> NativeEffect:
            nonlocal attempted
            # Only ordinary exact-window fronting; no key/click fallback.
            await self._front()
            if (self.policy._activity().frontmost_pid() != self.pid
                    or self.ax.focused_window_id(self.pid) != self.window_id):
                raise NativeBridgeError("not_key", "row window is not exactly front/key")
            current, target_id = await self._live(nm, id, "click")
            target, token = self._require_fresh(current, target_id)
            if not same(target.native_row_control, expected):
                raise NativeBridgeError("target_changed", "fresh row predicate differs")
            from jevdual.effectors.cua import element_position, foreground_delivery, row_click_input
            request = row_click_input(target=self._target(), position=element_position(element_token=token),
                                      delivery_mode=foreground_delivery(), session=self.session,
                                      button=None, count=1, expected_row=expected)
            checkpoint()
            self.last = None
            self.dispatches += 1
            attempted = True
            result = await self.driver.click(request)
            try:
                proof = action_receipt(result, expected)
            except (TypeError, ValueError) as exc:
                return NativeEffect("click", id, cand.label, "unverifiable", delivery="foreground",
                                    summary="SDK row outcome unsupported; do not retry", error_code=str(exc))
            return NativeEffect(
                "click", id, cand.label, proof["effect"], route="accessibility",
                dispatched=proof["dispatched"], delivered_count=1 if proof["acknowledged"] else (None if proof["dispatched"] else 0),
                delivery_basis="sdk_row_press_ack" if proof["acknowledged"] else ("unknown" if proof["dispatched"] else "qualified_gate"),
                summary="row AXPress acknowledged; application effect unverified" if proof["acknowledged"] else proof["error"],
                error_code=None if proof["acknowledged"] else "row_unverified" if proof["dispatched"] else "row_refused",
                native_readback={"schema_version": 1, "producer": "cua.sdk.row", "predicate": "sdk_row_recipient", "receipt": proof},
            )

        async def call() -> NativeEffect:
            try:
                return await dispatch()
            except Exception as exc:  # noqa: BLE001 - distinguish pre-RPC refusal from lost reply
                if not attempted:
                    return self._not_sent("click", id, cand.label, getattr(exc, "reason", "row_preinput_refused"),
                                          str(exc)[:160], "foreground")
                return NativeEffect("click", id, cand.label, "unverifiable", dispatched=True,
                                    delivery="foreground", delivery_basis="unknown", delivered_count=None,
                                    summary="row SDK reply unavailable; do not retry", error_code="row_outcome_unknown")

        return await self._foreground("click", id, cand.label, call, why="qualified table row action")

    async def _click_foreground(self, nm: NativeMenu, id: int, cand: Candidate) -> NativeEffect:
        refused = await self._filmed_gate("click", id, cand.label, nm.frames.get(id))
        if refused is not None:
            return refused

        async def call() -> Any:
            await self._front_and_key()
            current, target_id = await self._live(nm, id, "click")
            target, token = self._require_fresh(current, target_id)
            if "click" not in target.operations:
                raise NativeBridgeError("target_changed", "the fresh target no longer offers click")
            self.last = None
            self.dispatches += 1
            frame = current.frames.get(target_id)
            target_point = (frame[0] + frame[2] / 2, frame[1] + frame[3] / 2) if frame else None
            return await self._click_token(token, foreground=True, target_point=target_point)

        return await self._foreground("click", id, cand.label, call, why=f"explicit foreground click {cand.label!r}")

    async def _focus_web_field_foreground(self, nm: NativeMenu, id: int, cand: Candidate) -> NativeEffect:
        """One explicit real pointer click that moves AX focus to a qualified web text field.

        AXFocused and AXPress can leave the outer composer focused. Use only the
        tested screen point. SDK screenshot coordinates depend on a separate resize ratio.
        Never type or retry a click here.
        """
        from jevdual import drag

        role, frame = nm.ax_roles.get(id), nm.frames.get(id)
        if (role not in _WEB_FIELD_FOCUS_ROLES or cand.role != "textbox" or "type" not in cand.operations
                or cand.offscreen or frame is None or frame[2] <= 0 or frame[3] <= 0
                or nm.control_states.get(id, {}).get("enabled") is False):
            hint = ("secure fields are never pointer-focused by this route" if role == "AXSecureTextField"
                    else "to enter text use `do type <field> <text> --web-text-delivery foreground`")
            return self._not_sent(
                "click", id, cand.label, "foreground_click_unsupported",
                "foreground click focuses only a visible, enabled, non-secret web AXTextArea or AXTextField; "
                + hint, "foreground")
        if self.filmed is not None:
            return self._not_sent("click", id, cand.label, "web_field_focus_filmed_unsupported",
                                  "web field focus is not part of a filmed take; prepare it before filming", "foreground")
        self._require_unambiguous(nm, id)
        attempted = False
        readback: dict[str, Any] = {
            "schema_version": 1, "producer": "footwork.ax.web_field_focus",
            "predicate": "focused_element_equals", "decision_snapshot_id": nm.snapshot_id,
            "decision_target_id": id, "role": role, "click_attempted": False, "click_acknowledged": False,
            "focus_confirmed": False, "identity_retained": False, "value_retained": False,
        }

        async def main_display() -> tuple[float, float, float]:
            outcome = await self.driver.call_tool("get_screen_size", json.dumps({"session": self.session}))
            scale = pointer.main_display_scale(outcome)
            try:
                record = json.loads(getattr(outcome, "structured_json", None) or "{}")
                width, height = record["width"], record["height"]
            except (TypeError, ValueError, KeyError) as exc:
                raise NativeBridgeError("scale_unknown", "the main display geometry is unreadable") from exc
            if (scale not in (1.0, 2.0) or isinstance(width, bool) or isinstance(height, bool)
                    or not isinstance(width, (int, float)) or not isinstance(height, (int, float))
                    or not (math.isfinite(width) and math.isfinite(height)) or width <= 0 or height <= 0):
                raise NativeBridgeError("scale_unknown", "the main display geometry is not a qualified 1x/2x display")
            return float(width), float(height), scale

        async def dispatch() -> NativeEffect:
            nonlocal attempted
            await self._front_and_key()
            current, target_id = await self._live(nm, id, "click")
            target, _ = self._require_fresh(current, target_id)
            fresh_role, fresh_frame = current.ax_roles.get(target_id), current.frames.get(target_id)
            if (fresh_role != role or target_id not in current.web or target.role != "textbox"
                    or "type" not in target.operations or target.offscreen or fresh_frame is None
                    or current.control_states.get(target_id, {}).get("enabled") is False):
                raise NativeBridgeError("web_field_changed", "the target is no longer a qualified web text field")
            element = self.ax.resolve(self.pid, self.window_id, fresh_role, self.ax.Frame(*fresh_frame))
            live = self.ax.frame_of(element)
            if live is None or live.w <= 0 or live.h <= 0 or not live.near(self.ax.Frame(*fresh_frame)):
                raise NativeBridgeError("target_changed", "the exact field's live frame differs from the observation")
            window = self.ax.frame_of(self.ax.window_element(self.pid, self.window_id))
            width, height, scale = await main_display()
            x, y = live.x + live.w / 2, live.y + live.h / 2
            if (window is None or window.w <= 0 or window.h <= 0 or window.x < 0 or window.y < 0
                    or window.x + window.w > width or window.y + window.h > height
                    or not (window.x <= x < window.x + window.w and window.y <= y < window.y + window.h)):
                raise NativeBridgeError(
                    "web_field_focus_geometry_unqualified",
                    "the bound window must lie wholly on the main display with the field centre inside it")
            if not self.ax.same_element(self.ax.element_at(x, y), element):
                raise NativeBridgeError("target_covered", "a hit test at the field centre does not find the exact field")
            from jevdual.coordination import CoordinationError, abandon_current

            readback.update(target_id=target_id, frame=[live.x, live.y, live.w, live.h],
                            screen_point=[x, y], scale=scale, pointer_confirmed=False)

            def post() -> None:
                import time

                nonlocal attempted
                poster = drag.QuartzPoster()

                def clear() -> None:
                    checkpoint()
                    if (self.policy._activity().frontmost_pid() != self.pid
                            or self.ax.focused_window_id(self.pid) != self.window_id):
                        raise NativeBridgeError("not_key", "the bound window lost front/key before the click")
                    if (self.ax.frame_of(element) != live
                            or self.ax.frame_of(self.ax.window_element(self.pid, self.window_id)) != window):
                        raise NativeBridgeError("target_changed", "the field or window moved before the click")
                    if not self.ax.same_element(self.ax.element_at(x, y), element):
                        raise NativeBridgeError("target_covered", "the exact field is no longer under the point")
                    if poster.foreign_input() or poster.left_button_down():
                        raise NativeBridgeError("foreign_input", "another input or a held button blocks the click")

                def on_point() -> bool:
                    at = poster.location()
                    return (math.dist(at, (x, y)) <= 1.0
                            and self.ax.same_element(self.ax.element_at(*at), element))

                clear()
                self.last = None
                self.dispatches += 1
                attempted = True
                readback["move_attempted"] = True
                poster.move(x, y)
                deadline = time.monotonic() + 0.15
                while not on_point():
                    if time.monotonic() >= deadline:
                        raise NativeBridgeError("pointer_unconfirmed", "pointer missed the exact field")
                    time.sleep(0.005)
                clear()
                if not on_point():
                    raise NativeBridgeError("pointer_unconfirmed", "pointer left the exact field")
                readback["click_attempted"] = True
                release = True
                try:
                    try:
                        poster.down(x, y)
                    except CoordinationError:
                        release = False
                        readback["click_attempted"] = False
                        raise
                    time.sleep(0.03)
                finally:
                    if release:
                        try:
                            poster.up(x, y)
                            deadline = time.monotonic() + 0.15
                            while poster.left_button_down() is not False:
                                if time.monotonic() >= deadline:
                                    raise TimeoutError("left button still held")
                                time.sleep(0.005)
                        except BaseException as exc:
                            token = abandon_current()
                            warning = "left button may be down"
                            if token:
                                warning += f". After checking input run footwork control recover {token} --input-cleaned"
                            raise drag.ButtonMayBeDown(warning, type(exc).__name__) from exc
                readback["click_acknowledged"] = True
                readback["pointer_confirmed"] = on_point() and not poster.foreign_input()

            await owned_thread(post)
            sent = NativeEffect("click", target_id, target.label, "unverifiable", route="global_input",
                                delivery="foreground", dispatched=True, delivered_count=1)
            deadline = asyncio.get_running_loop().time() + 0.5
            while not self.ax.focused_element_matches(self.pid, self.window_id, element):
                if asyncio.get_running_loop().time() >= deadline:
                    break
                await asyncio.sleep(0.02)
            try:
                after = await self.observe()
                after_id = self._rematch(current, after, target_id, "readback")
                after_role, after_frame = after.ax_roles.get(after_id), after.frames.get(after_id)
                if after_role != role or after_frame is None:
                    raise NativeBridgeError("readback_unqualified", "the focused field's role or frame is unavailable")
                after_element = self.ax.resolve(self.pid, self.window_id, after_role, self.ax.Frame(*after_frame))
                readback["identity_retained"] = self.ax.same_element(after_element, element)
                readback["value_retained"] = (target_id in current.values and after_id in after.values
                                              and after.values[after_id] == current.values[target_id])
                readback["focus_confirmed"] = (readback["identity_retained"]
                                               and self.ax.focused_element_matches(self.pid, self.window_id,
                                                                                   after_element))
                readback["snapshot_id"] = after.snapshot_id
            except Exception as exc:  # noqa: BLE001 - input happened; report it, never retry
                readback["error"] = str(exc)[:160]
            finally:
                self.last = None
            confirmed = (readback["focus_confirmed"] and readback["value_retained"]
                         and readback["pointer_confirmed"])
            return dataclasses.replace(
                sent, effect="confirmed" if confirmed else "unverifiable",
                delivery_basis="ax_focused_element_readback" if confirmed else "unknown",
                error_code=None if confirmed else "focus_unconfirmed",
                summary=("one foreground pointer click; the exact web field holds AX focus" if confirmed
                         else "one foreground pointer click sent; exact field focus not proven, do not retry"),
            )

        async def call() -> NativeEffect:
            try:
                return await dispatch()
            except drag.ButtonMayBeDown:
                raise
            except Exception as exc:  # noqa: BLE001 - distinguish a pre-input refusal from a lost reply
                if not attempted:
                    return self._not_sent("click", id, cand.label, getattr(exc, "reason", "web_field_focus_refused"),
                                          str(exc)[:160], "foreground")
                return NativeEffect("click", id, cand.label, "unverifiable", dispatched=True, delivery="foreground",
                                    delivery_basis="unknown", delivered_count=None,
                                    error_code=getattr(exc, "reason", "focus_outcome_unknown"),
                                    summary="web field pointer input attempted, outcome unknown, do not retry")

        effect = await self._foreground("click", id, cand.label, call,
                                        why=f"explicit foreground pointer focus {cand.label!r}")
        if attempted and not effect.dispatched:
            effect = dataclasses.replace(effect, effect="unverifiable", dispatched=True, delivery_basis="unknown",
                                         delivered_count=None)
        return dataclasses.replace(effect, native_readback=readback)

    async def _click_fullscreen(self, nm: NativeMenu, id: int, cand: Candidate) -> NativeEffect:
        expected = cand.native_window_control
        if (qualified_control_identity(cand) is None or expected is None
                or expected["pid"] != self.pid or expected["window_id"] != self.window_id):
            raise NativeBridgeError("target_changed", "fullscreen identity does not match the bound native window")
        if self.filmed is not None:
            return self._not_sent("click", id, cand.label, "cross_window",
                                  "fullscreen preparation must be outside a filmed take", "foreground")
        initial_refs = None
        before_window = None
        attempted = False

        async def call() -> Any:
            nonlocal before_window, attempted
            await self._front()
            if (self.policy._activity().frontmost_pid() != self.pid
                    or self.ax.focused_window_id(self.pid) != self.window_id):
                raise NativeBridgeError("not_key", "the exact fullscreen window is not front/key; no click fallback")
            current, target_id = await self._live(nm, id, "click")
            self._require_fresh(current, target_id)
            refs = self._fullscreen_refs.get(target_id)
            win, button, proof = self.ax.fullscreen_control(self.pid, self.window_id)
            if (proof != expected or refs is None or not self.ax.same_element(win, refs[0])
                    or not self.ax.same_element(button, refs[1])
                    or not self.ax.same_element(win, initial_refs[0])
                    or not self.ax.same_element(button, initial_refs[1])):
                raise NativeBridgeError("target_changed", "fullscreen control changed before dispatch")
            before_window = win

            def check_ready() -> None:
                checkpoint()
                if (self.policy._activity().frontmost_pid() != self.pid
                        or self.ax.focused_window_id(self.pid) != self.window_id):
                    raise NativeBridgeError("not_key", "fullscreen window lost front/key ownership before dispatch")

            def on_dispatch() -> None:
                nonlocal attempted
                self.last = None
                self.dispatches += 1
                attempted = True

            await owned_thread(self.ax.press_fullscreen, self.pid, self.window_id, expected,
                               (win, button), check_ready=check_ready, on_dispatch=on_dispatch)
            return _PRESSED

        try:
            # Requalify before even bringing a window forward; a stale decision must not cause input.
            _, initial_id = await self._live(nm, id, "click")
            initial_refs = self._fullscreen_refs.get(initial_id)
            if initial_refs is None:
                raise NativeBridgeError("target_changed", "fullscreen reference is unavailable")
            effect = await self._foreground("click", id, cand.label, call, why="native window fullscreen preparation")
        except Exception as exc:  # noqa: BLE001 - the fixed action's dispatch marker decides delivery, never retry
            effect = self._effect("click", id, cand.label, exc, "foreground")
        if not attempted:
            # Unlike a generic SDK call, this route has exactly one input site,
            # marked immediately before AXPress. Census/preemption errors cannot
            # imply that input was attempted merely because _effect defaults so.
            return dataclasses.replace(
                effect, effect="refused", dispatched=False, delivery_basis="qualified_gate", delivered_count=0,
                summary="fullscreen AXPress not attempted; " + effect.summary,
            )
        acknowledged = effect.delivered_count == 1 and effect.error_code is None
        readback: dict[str, Any] = {
            "schema_version": 1, "producer": "footwork.ax.fullscreen",
            "predicate": "native_fullscreen_state_transition", "before": expected, "after": None,
            "press_acknowledged": acknowledged, "transition_observed": False,
        }
        deadline = asyncio.get_running_loop().time() + 2.0
        while True:
            try:
                after = self.ax.fullscreen_readback(self.pid, self.window_id, before_window)
                readback["after"] = after
                readback["transition_observed"] = after["fullscreen"] is not expected["fullscreen"]
            except Exception as exc:  # noqa: BLE001 - input already attempted, never retry it
                readback["error"] = str(exc)
                break
            if readback["transition_observed"] or asyncio.get_running_loop().time() >= deadline:
                break
            await asyncio.sleep(0.05)
        confirmed = acknowledged and readback["transition_observed"]
        return dataclasses.replace(
            effect, effect="confirmed" if confirmed else "unverifiable", dispatched=True,
            delivery_basis="ax_fullscreen_state_readback" if acknowledged else "unknown",
            delivered_count=1 if acknowledged else None,
            native_readback=readback,
            summary="native fullscreen state changed" if confirmed else "fullscreen click attempted; transition unverified",
        )

    async def _click_infobar(self, nm: NativeMenu, id: int, cand: Candidate) -> NativeEffect:
        expected = cand.native_infobar_control
        if (qualified_control_identity(cand) is None or expected is None
                or expected["pid"] != self.pid or expected["window_id"] != self.window_id):
            raise NativeBridgeError("target_changed", "infobar identity does not match the bound native window")
        if self.filmed is not None:
            return self._not_sent("click", id, cand.label, "cross_window",
                                  "infobar preparation must be outside a filmed take", "foreground")
        initial_refs = None
        before_window = None
        attempted = False

        async def call() -> Any:
            nonlocal before_window, attempted
            await self._front()
            if (self.policy._activity().frontmost_pid() != self.pid
                    or self.ax.focused_window_id(self.pid) != self.window_id):
                raise NativeBridgeError("not_key", "the exact infobar window is not front/key; no click fallback")
            current, target_id = await self._live(nm, id, "click")
            self._require_fresh(current, target_id)
            refs = self._infobar_refs.get(target_id)
            win, button, tabs, proof = self.ax.infobar_control(self.pid, self.window_id)
            if (proof != expected or refs is None or not self.ax.same_element(win, refs[0])
                    or not self.ax.same_element(button, refs[1])
                    or not self.ax.same_element(win, initial_refs[0])
                    or not self.ax.same_element(button, initial_refs[1])
                    or len(tabs) != len(initial_refs[2])
                    or any(not self.ax.same_element(a, b) for a, b in zip(tabs, initial_refs[2], strict=True))):
                raise NativeBridgeError("target_changed", "infobar control changed before dispatch")
            before_window = (win, button, tabs)

            def check_ready() -> None:
                checkpoint()
                if (self.policy._activity().frontmost_pid() != self.pid
                        or self.ax.focused_window_id(self.pid) != self.window_id):
                    raise NativeBridgeError("not_key", "infobar window lost front/key ownership before dispatch")

            def on_dispatch() -> None:
                nonlocal attempted
                self.last = None
                self.dispatches += 1
                attempted = True

            await owned_thread(self.ax.press_infobar, self.pid, self.window_id, expected,
                               (win, button, tabs), check_ready=check_ready, on_dispatch=on_dispatch)
            return _PRESSED

        try:
            # Requalify before even bringing a window forward; a stale decision must not cause input.
            _, initial_id = await self._live(nm, id, "click")
            initial_refs = self._infobar_refs.get(initial_id)
            if initial_refs is None:
                raise NativeBridgeError("target_changed", "infobar reference is unavailable")
            effect = await self._foreground("click", id, cand.label, call, why="native window infobar preparation")
        except Exception as exc:  # noqa: BLE001 - the fixed action's dispatch marker decides delivery, never retry
            effect = self._effect("click", id, cand.label, exc, "foreground")
        if not attempted:
            # Unlike a generic SDK call, this route has exactly one input site,
            # marked immediately before AXPress. Census/preemption errors cannot
            # imply that input was attempted merely because _effect defaults so.
            return dataclasses.replace(
                effect, effect="refused", dispatched=False, delivery_basis="qualified_gate", delivered_count=0,
                summary="infobar AXPress not attempted; " + effect.summary,
            )
        acknowledged = effect.delivered_count == 1 and effect.error_code is None
        readback: dict[str, Any] = {
            "schema_version": 1, "producer": "footwork.ax.infobar",
            "predicate": "native_infobar_disappearance", "before": expected, "after": None,
            "press_acknowledged": acknowledged, "transition_observed": False,
        }
        deadline = asyncio.get_running_loop().time() + 2.0
        while True:
            try:
                after = self.ax.infobar_readback(self.pid, self.window_id, before_window, expected)
                readback["after"] = after
                readback["transition_observed"] = after["infobar_absent"] and after["window_retained"] and after["tabs_retained"]
            except Exception as exc:  # noqa: BLE001 - input already attempted, never retry it
                readback["error"] = str(exc)
                break
            if readback["transition_observed"] or asyncio.get_running_loop().time() >= deadline:
                break
            await asyncio.sleep(0.05)
        confirmed = acknowledged and readback["transition_observed"]
        return dataclasses.replace(
            effect, effect="confirmed" if confirmed else "unverifiable", dispatched=True,
            delivery_basis="ax_infobar_disappearance_readback" if acknowledged else "unknown",
            delivered_count=1 if acknowledged else None,
            native_readback=readback,
            summary="native infobar state changed" if confirmed else "infobar click attempted; transition unverified",
        )

    async def _click_token(self, token: str, *, foreground: bool = False, target_point: Any = None) -> Any:
        from jevdual.effectors.cua import (
            background_delivery,
            click_input,
            element_position,
            foreground_delivery,
        )

        async def call() -> Any:
            return await self.driver.click(
                click_input(
                    target=self._target(),
                    position=element_position(element_token=token),
                    delivery_mode=foreground_delivery() if foreground else background_delivery(),
                    session=self.session,
                    button=None,
                    count=None,
                )
            )

        if foreground and self.filmed is not None and getattr(self.filmed, "trace_path", None):
            return await self.filmed.observe_sdk("foreground_click", token, target_point, call)
        return await call()

    def resolve_file(self, nm: NativeMenu, selector: str) -> tuple[Any, int]:
        """Resolve the exact retained Finder inode in this fresh window."""
        from jevdual.finder_targets import FinderBinding, candidate_id, rebind, resolve

        if not self.finder_scope or nm.app_name != "Finder":
            raise NativeBridgeError("file_scope_missing", "an owned Finder manifest is required")
        binding = FinderBinding.from_record(self.finder_scope["binding"])
        binding = rebind(binding, self.finder_scope["manifest"], selector)
        target = resolve(self.pid, self.window_id, binding, self.finder_scope["manifest"])
        return target, candidate_id(target, nm)

    async def act_file(
        self, nm: NativeMenu, operation: str, selector: str, text: str | None = None
    ) -> NativeEffect:
        """Rename or move the exact owned file through Finder's front/key UI."""
        await self._require_target_allowed(context=operation, app_name=getattr(nm, "app_name", "") or "")
        if self.filmed is not None:
            raise NativeBridgeError("cross_window", "file operations are refused in a filmed take")
        target, id = self.resolve_file(nm, selector)
        self._require_fresh(nm, id)
        if operation == "move":
            self._move_plan(target.binding, text)

        async def call() -> NativeEffect:
            await self._front_and_key()
            # These routes use fresh strict AX file/inode/frame resolution, not
            # SDK element tokens. Do not interpose another SDK capture after
            # acquiring the key window; it can introduce another focus lifecycle.
            if operation == "move":
                return await self._move_file(nm, selector, text)
            return await self._rename_file(nm, operation, selector, text)

        return await self._foreground(
            operation, id, target.value, call, why="Finder file editing requires its front/key window"
        )

    def _move_plan(self, binding: Any, directory: str | None) -> tuple[dict[str, Any], str, dict[str, Any]]:
        from jevdual.finder_targets import file_identity, move_destination

        if not isinstance(directory, str):
            raise NativeBridgeError("file_destination_invalid", "move requires one absolute owned directory")
        destination = move_destination(self.finder_scope["manifest"], directory)
        path = str(Path(directory) / Path(binding.path).name)
        if path != str(
            Path(self.finder_scope["manifest"]["root"]) / self.finder_scope["manifest"]["paths"]["organized"]
        ):
            raise NativeBridgeError(
                "file_destination_invalid", "move must produce the declared organized path"
            )
        if Path(path).exists() or Path(path).is_symlink() or path == binding.path:
            raise NativeBridgeError("file_destination_exists", "the owned move destination must be empty")
        self._move_destination_window(directory)
        return destination, path, file_identity(self.finder_scope["manifest"], binding)

    def _move_destination_window(self, directory: str) -> dict[str, Any]:
        """Revalidate the pre-bound second window before any move preparation."""
        from jevdual.finder_targets import resolve_marker

        registered = self.finder_scope.get("destination_window")
        if (
            not isinstance(registered, dict)
            or type(registered.get("pid")) is not int
            or registered["pid"] != self.pid
            or type(registered.get("window_id")) is not int
            or registered["window_id"] <= 0
            or registered["window_id"] == self.window_id
        ):
            raise NativeBridgeError(
                "file_destination_window_missing",
                "one separately pre-bound owned destination window is required",
            )
        current = resolve_marker(self.pid, registered["window_id"], self.finder_scope["manifest"], directory)
        if current != registered:
            raise NativeBridgeError(
                "file_destination_window_changed", "the pre-bound destination window identity changed"
            )
        return current

    async def _move_file(self, nm: NativeMenu, selector: str, directory: str | None) -> NativeEffect:
        """Copy the owned source and Move Item Here in its pre-bound destination window."""
        from jevdual.finder_targets import file_identity, move_destination, rebind

        target, id = self.resolve_file(nm, selector)
        self._require_fresh(nm, id)
        destination, path, source = self._move_plan(target.binding, directory)
        assert directory is not None
        registered = self._move_destination_window(directory)
        destination_window_id = registered["window_id"]
        self.last = None
        self.dispatches += 1
        count = 0
        active_window_id = self.window_id
        proof: dict[str, Any] = {
            "schema_version": 1,
            "producer": "footwork.ax.finder",
            "predicate": "finder_move_same_inode",
            "transfer_route": "prebound_destination_window",
            "before": target.to_record(),
            "source_identity": source,
            "destination_directory": destination,
            "destination": path,
            "destination_window_binding": registered,
            "acknowledgements": [],
        }

        def front() -> None:
            context = self.ax.finder_window_context(self.pid)
            proof["last_window_context"] = {**context, "front_pid": self.policy._activity().frontmost_pid()}
            if (
                proof["last_window_context"]["front_pid"] != self.pid
                or context["main_window_id"] != active_window_id
                or context["focused_window_id"] != active_window_id
            ):
                raise self.ax.AXError(
                    "file_move_lost_focus", "the exact owned Finder move window lost foreground"
                )

        def unchanged_source() -> None:
            if file_identity(self.finder_scope["manifest"], target.binding) != source:
                raise self.ax.AXError(
                    "file_source_changed", "the owned source changed during move preparation"
                )
            if move_destination(self.finder_scope["manifest"], directory) != destination:
                raise self.ax.AXError(
                    "file_destination_changed", "the owned destination changed during move preparation"
                )
            if Path(path).exists() or Path(path).is_symlink():
                raise self.ax.AXError(
                    "file_destination_changed", "the destination appeared before Move Item Here"
                )

        def acknowledge(name: str) -> None:
            nonlocal count
            count += 1
            proof["acknowledgements"].append(name)

        async def menu(path_parts: list[str], label: str, verify: Any = None) -> None:
            front()
            enabled = False
            for _ in range(20):
                enabled = self.ax.menu_item_enabled(self.pid, path_parts)
                if enabled:
                    break
                await asyncio.sleep(0.05)
            if not enabled:
                raise self.ax.AXError(
                    "file_move_menu_disabled", "the exact move workflow menu item is disabled"
                )
            front()
            if verify is not None:
                verify()
            self.ax.press_menu(self.pid, path_parts)
            acknowledge(label)

        try:
            front()
            self.ax.select_finder_row_ack(target.element)
            acknowledge("exact_row_selected")
            if not self.ax.finder_selection_state(target.element).get("exact_row_only"):
                raise self.ax.AXError(
                    "file_selection_unverified", "the owned file must be the sole selected row"
                )
            before_clipboard = self.ax.pasteboard_change_count()
            self.ax.press_menu(self.pid, ["Edit"])
            acknowledge("edit_menu_opened_for_copy")
            copy_titles = {"Copy", f"Copy “{target.value}”", f'Copy "{target.value}"'}
            copy_paths = [
                item.split(" > ")
                for item in self.ax.menu_paths(self.pid)
                if item.split(" > ")[:-1] == ["Edit"] and item.split(" > ")[-1] in copy_titles
            ]
            if len(copy_paths) != 1:
                raise self.ax.AXError(
                    "file_copy_menu_ambiguous", "one exact Copy item for the owned filename is required"
                )
            proof["copy_menu_path"] = copy_paths[0]

            def copy_precondition() -> None:
                unchanged_source()
                if not self.ax.finder_selection_state(target.element).get("exact_row_only"):
                    raise self.ax.AXError(
                        "file_selection_changed", "the sole selected source changed before Copy"
                    )

            await menu(copy_paths[0], "copy_menu_pressed", copy_precondition)
            copied_count = before_clipboard
            for _ in range(20):
                copied_count = self.ax.pasteboard_change_count()
                if copied_count != before_clipboard:
                    break
                await asyncio.sleep(0.05)
            if copied_count <= before_clipboard:
                raise self.ax.AXError(
                    "file_clipboard_stale", "Copy did not produce a new clipboard generation"
                )
            if self.ax.pasteboard_file_paths() != [target.binding.path]:
                raise self.ax.AXError(
                    "file_clipboard_mismatch", "Copy did not expose the exact owned file URL"
                )
            proof["clipboard"] = {
                "before_change_count": before_clipboard,
                "after_change_count": copied_count,
                "paths": [target.binding.path],
            }
            unchanged_source()
            self._move_destination_window(directory)
            destination_bridge = NativeBridge(
                self.driver,
                self.pid,
                destination_window_id,
                policy=self.policy,
                ax=self.ax,
                session=self.session + "-destination",
            )
            try:
                await destination_bridge._front_and_key()
            finally:
                self._foreground_inputs += destination_bridge._foreground_inputs
            active_window_id = destination_window_id
            proof["navigation"] = self._move_destination_window(directory)
            front()
            self.ax.press_menu(self.pid, ["Edit"])
            acknowledge("edit_menu_opened_for_move")

            def move_precondition() -> None:
                unchanged_source()
                if self.ax.pasteboard_change_count() != copied_count or self.ax.pasteboard_file_paths() != [
                    target.binding.path
                ]:
                    raise self.ax.AXError(
                        "file_clipboard_changed", "the copied file changed before Move Item Here"
                    )
                self._move_destination_window(directory)
                front()

            await menu(["Edit", "Move Item Here"], "move_item_here_pressed", move_precondition)
            rebound = None
            for _ in range(40):
                try:
                    rebound = rebind(target.binding, self.finder_scope["manifest"], "file:" + path)
                    if not Path(target.binding.path).exists() and not Path(target.binding.path).is_symlink():
                        break
                except self.ax.AXError:
                    rebound = None
                await asyncio.sleep(0.05)
            if (
                rebound is None
                or Path(target.binding.path).exists()
                or Path(target.binding.path).is_symlink()
            ):
                raise self.ax.AXError("file_move_unverified", "the exact same-inode move was not established")
            after = file_identity(self.finder_scope["manifest"], rebound)
            if after["sha256"] != source["sha256"] or after["size"] != source["size"]:
                raise self.ax.AXError("file_move_contents_changed", "the moved file's bytes changed")
            if move_destination(self.finder_scope["manifest"], directory) != destination:
                raise self.ax.AXError(
                    "file_destination_changed", "the destination directory changed during the move"
                )
            proof["after"] = rebound.to_record()
            proof["after_identity"] = after
            return NativeEffect(
                "move",
                id,
                target.value,
                "confirmed",
                route="accessibility",
                summary="owned same-inode move observed after Finder UI input; count is acknowledged-input lower bound",
                delivered_count=count,
                delivery_basis="ax_finder_move_readback",
                native_readback=proof,
            )
        except Exception as exc:  # noqa: BLE001 - acknowledged inputs cannot be erased by missing readback
            return NativeEffect(
                "move",
                id,
                target.value,
                "unverifiable",
                route="accessibility",
                summary=str(exc)[:200],
                error_code=getattr(exc, "reason", type(exc).__name__),
                delivered_count=count or None,
                delivery_basis="ax_finder_move_readback" if count else "unknown",
                native_readback=proof,
            )

    async def _rename_file(
        self, nm: NativeMenu, operation: str, selector: str, text: str | None = None
    ) -> NativeEffect:
        """Source-qualified rename producer; called only after front/key qualification."""
        from jevdual.finder_targets import rebind, resolve

        target, id = self.resolve_file(nm, selector)
        self._require_fresh(nm, id)
        if (
            operation != "type"
            or not text
            or Path(text).name != text
            or text in {".", ".."}
            or "\x00" in text
        ):
            raise NativeBridgeError(
                "file_operation_unsupported", "Finder filename input requires one basename"
            )
        destination = str(Path(target.binding.path).with_name(text))
        if destination == target.binding.path or Path(destination).exists() or Path(destination).is_symlink():
            raise NativeBridgeError("file_destination_exists", "the destination must be a fresh owned path")
        # Check the destination is a declared fixture path before any input.
        from jevdual.app_oracles import OracleError, _asset_path

        try:
            _asset_path(self.finder_scope["manifest"], destination)
        except OracleError as exc:
            raise NativeBridgeError(
                "file_scope_invalid", "destination is outside declared fixture paths"
            ) from exc
        target, id = self.resolve_file(nm, selector)
        self.last = None
        self.dispatches += 1
        count = 0
        proof = {
            "schema_version": 1,
            "producer": "footwork.ax.finder",
            "predicate": "finder_rename_same_inode",
            "before": target.to_record(),
            "destination": destination,
            "acknowledgements": [],
        }

        def context() -> dict[str, Any]:
            try:
                selection = self.ax.finder_selection_state(target.element)
            except self.ax.AXError as exc:
                selection = {"exact_row_only": False, "error": exc.reason}
            return {
                **self.ax.finder_window_context(self.pid),
                "front_pid": self.policy._activity().frontmost_pid(),
                "selection": selection,
            }

        def selection_owned(current: dict[str, Any], *, menu_focus: bool = False) -> bool:
            # Opening our File menu can move AX focus to the application. Only
            # this acknowledged menu stage permits a missing focused window;
            # the exact front/main window and sole owned row remain mandatory.
            focused = current["focused_window_id"] == self.window_id or (
                menu_focus
                and current["focused_window_id"] is None
                and current["focused_role"] == "AXApplication"
            )
            return (
                current["front_pid"] == self.pid
                and current["main_window_id"] == self.window_id
                and focused
                and current["selection"]["exact_row_only"]
            )

        try:
            proof["before_selection"] = context()
            self.ax.select_finder_row_ack(target.element)
            count += 1
            proof["acknowledgements"].append("exact_row_selected")
            proof["before_menu"] = context()
            if not selection_owned(proof["before_menu"]):
                raise self.ax.AXError(
                    "file_selection_unverified",
                    "the exact bound row is not the sole selected row in the front window",
                )
            self.ax.press_menu(self.pid, ["File"])
            count += 1
            proof["acknowledgements"].append("file_menu_opened")
            rename_enabled = False
            for _ in range(20):
                rename_enabled = self.ax.menu_item_enabled(self.pid, ["File", "Rename"])
                if rename_enabled:
                    break
                await asyncio.sleep(0.05)
            proof["rename_enabled"] = rename_enabled
            if not rename_enabled:
                raise self.ax.AXError("file_rename_disabled", "the opened File menu did not enable Rename")
            proof["before_rename"] = context()
            if not selection_owned(proof["before_rename"], menu_focus=True):
                raise self.ax.AXError(
                    "file_selection_unverified",
                    "the bound Finder window or sole selection changed before Rename",
                )
            self.ax.press_menu(self.pid, ["File", "Rename"])
            count += 1
            proof["acknowledgements"].append("rename_menu_pressed")
            proof["after_menu"] = context()
            editor = None
            for _ in range(20):
                try:
                    editor = self.ax.focused_finder_editor(
                        self.pid, self.window_id, target.frame, target.value
                    )
                    if self.ax.value(editor) == target.value:
                        break
                except self.ax.AXError as exc:
                    proof["editor_error"] = {"reason": exc.reason, "detail": str(exc)[:200]}
                    editor = None
                await asyncio.sleep(0.05)
            if editor is None or self.ax.value(editor) != target.value or not self.ax.can_set_value(editor):
                proof["editor_failure_context"] = context()
                raise self.ax.AXError("file_editor_missing", "the actual rename editor was not established")
            proof["editor"] = {
                "pid": self.pid,
                "window_id": self.window_id,
                "role": "AXTextField",
                "before_value": self.ax.value(editor),
            }
            current_editor = self.ax.focused_finder_editor(
                self.pid, self.window_id, target.frame, target.value
            )
            proof["before_editor_write"] = context()
            current = proof["before_editor_write"]
            if (
                current["front_pid"] != self.pid
                or current["main_window_id"] != self.window_id
                or current["focused_window_id"] not in (None, self.window_id)
                or (
                    not current["selection"]["exact_row_only"]
                    and current["selection"].get("error") != "file_row_missing"
                )
                or current_editor != editor
            ):
                raise self.ax.AXError(
                    "file_editor_lost_focus", "the exact owned rename editor changed before its value write"
                )
            # Finder replaces the filename row with this already qualified
            # transient editor. Its absence cannot replace the editor/window
            # checks above or the exact original inode check before writing.
            rebind(target.binding, self.finder_scope["manifest"], selector)
            self.ax.set_value_ack(editor, text)
            count += 1
            proof["acknowledgements"].append("editor_value_set")
            if self.ax.value(editor) != text:
                raise self.ax.AXError(
                    "file_editor_unverified", "the actual editor did not retain the new name"
                )
            rebind(target.binding, self.finder_scope["manifest"], selector)
            current_editor = self.ax.focused_finder_editor(self.pid, self.window_id, target.frame, text)
            if self.policy._activity().frontmost_pid() != self.pid or current_editor != editor:
                raise self.ax.AXError(
                    "file_editor_lost_focus", "the bound rename window lost foreground before commit"
                )
            if Path(destination).exists() or Path(destination).is_symlink():
                raise self.ax.AXError(
                    "file_destination_changed", "the rename destination appeared before commit"
                )
            outcome = await self.driver.call_tool(
                "hotkey",
                json.dumps(
                    {
                        "pid": self.pid,
                        "window_id": self.window_id,
                        "keys": ["Return"],
                        "delivery_mode": "foreground",
                        "session": self.session,
                    }
                ),
            )
            commit = effect_from_action_result("enter", id, target.value, outcome)
            proof["commit"] = {
                "route": "sdk_foreground_return",
                "effect": commit.effect,
                "delivered_count": commit.delivered_count,
            }
            if commit.delivered_count:
                count += commit.delivered_count
            if not commit.dispatched or commit.error_code:
                raise self.ax.AXError(
                    "file_commit_uncertain", "the rename commit did not return a successful acknowledgement"
                )
            rebound = None
            for _ in range(20):
                try:
                    rebound = rebind(target.binding, self.finder_scope["manifest"], "file:" + destination)
                    if not Path(target.binding.path).exists() and not Path(target.binding.path).is_symlink():
                        break
                except self.ax.AXError:
                    rebound = None
                await asyncio.sleep(0.05)
            if (
                rebound is None
                or Path(target.binding.path).exists()
                or Path(target.binding.path).is_symlink()
            ):
                raise self.ax.AXError("rename_unverified", "same-inode rename is not established")

            def completion_owned(*, allow_current_editor: bool = False) -> bool:
                current = self.ax.finder_window_context(self.pid)
                proof["completion_context"] = {
                    **current,
                    "front_pid": self.policy._activity().frontmost_pid(),
                }
                if (
                    proof["completion_context"]["front_pid"] != self.pid
                    or current["main_window_id"] != self.window_id
                ):
                    return False
                if current["focused_window_id"] == self.window_id:
                    return True
                if allow_current_editor and current["focused_window_id"] is None:
                    return self.ax.finder_completion_editor(self.pid, self.window_id, text) is not None
                return False

            if not completion_owned(allow_current_editor=True):
                raise self.ax.AXError(
                    "file_completion_lost_focus", "the owned rename window lost foreground before completion"
                )
            proof["completion_reacquire_context"] = dict(proof["completion_context"])
            await self._front_and_key()
            completion = None
            for _ in range(20):
                if not completion_owned():
                    raise self.ax.AXError(
                        "file_completion_lost_focus",
                        "the owned rename window lost foreground during completion",
                    )
                try:
                    completion = resolve(self.pid, self.window_id, rebound, self.finder_scope["manifest"])
                    if completion_owned():
                        break
                    completion = None
                except self.ax.AXError:
                    completion = None
                await asyncio.sleep(0.05)
            if completion is None:
                raise self.ax.AXError(
                    "file_completion_unverified",
                    "the renamed file's exact filename target did not become ready",
                )
            proof["completion_target"] = completion.to_record()
            proof["after"] = rebound.to_record()
            return NativeEffect(
                operation,
                id,
                target.value,
                "confirmed",
                route="accessibility",
                summary="rename editor input acknowledged; same-inode rename observed; count is acknowledged-input lower bound",
                delivered_count=count,
                delivery_basis="ax_finder_rename_readback",
                native_readback=proof,
            )
        except Exception as exc:  # noqa: BLE001 - a write may have landed
            return NativeEffect(
                operation,
                id,
                target.value,
                "unverifiable",
                route="accessibility",
                summary=str(exc)[:200],
                error_code=getattr(exc, "reason", type(exc).__name__),
                delivered_count=count or None,
                delivery_basis="ax_finder_rename_readback" if count else "unknown",
                native_readback=proof,
            )

    async def _filmed_gate(
        self, operation: str, id: int, label: str, frame: Any, *, approach: bool = False
    ) -> NativeEffect | None:
        """In a filmed take: refuse once the take ended, else travel to the target first when asked."""
        if self.filmed is None:
            return None
        from jevdual.filmed import FilmedRefusal

        try:
            if sys.platform == "linux":
                # Target-bound Linux actions have a separate qualified path in act().
                # Untargeted keys and menu actions have no pointer recipient proof.
                self.filmed.check()
                raise FilmedRefusal("linux_filmed_unsupported", "no qualified Linux filmed delivery for this action")
            if approach:
                if frame is None or frame[2] <= 0 or frame[3] <= 0:
                    raise FilmedRefusal("frame_unavailable", f"{label!r} has no frame to travel to")
                await self.filmed.approach(tuple(frame), label)
            else:
                self.filmed.check()
        except FilmedRefusal as refusal:
            return self._not_sent(operation, id, label, refusal.code, refusal.reason, "desktop")
        return None

    async def drag(self, nm: NativeMenu, source: int, destination: int) -> NativeEffect:
        """Drag the real pointer from ``source``'s centre to ``destination``'s centre (``jevdual.drag``).

        Desktop-scoped: it moves the person's pointer and holds its button, so it runs only in
        exclusive_desktop. Both targets are re-found after one live re-observation. The approach to the
        source is a planned pointer move; once the button is down every exit releases it."""
        from jevdual import drag as d

        await self._require_target_allowed(context="drag", app_name=getattr(nm, "app_name", "") or "")
        src, _ = self._require_fresh(nm, source)
        dst, _ = self._require_fresh(nm, destination)
        if any(c.native_window_control is not None or c.native_infobar_control is not None for c in (src, dst)):
            raise NativeBridgeError("fullscreen_operator_only", "native window controls cannot be drag endpoints")
        label = f"{src.label} -> {dst.label}"
        if sys.platform == "linux" and self.filmed is not None:
            # A pair of preflight checks cannot protect an entire drag under button custody.
            return self._not_sent("drag", source, label, "linux_filmed_unsupported",
                                  "native Linux filmed drag lacks a continuous window guard", "desktop")
        if source == destination:
            raise NativeBridgeError("drag_same_target", f"[{source}] {src.label!r} is both ends of the drag")
        if any(nm.menu.candidate(i) is not None and nm.menu.candidate(i).native_row_control is not None for i in (source, destination)):
            raise NativeBridgeError("row_operator_only", "row-qualified controls cannot be drag endpoints")
        self._require_unambiguous(nm, source)
        self._require_unambiguous(nm, destination)
        refusal = self.policy.permits("desktop", why=f"drag {label!r} (it moves the real pointer and holds its button)")
        if refusal is not None:
            return self._not_sent("drag", source, label, refusal.code, refusal.reason, "desktop")
        if self.live_check or self.observation_guard is not None:
            fresh = await self.observe()
            source, destination = (
                self._rematch(nm, fresh, source, "drag"),
                self._rematch(nm, fresh, destination, "drag"),
            )
            nm = fresh
        self.last = None
        self.dispatches += 1
        frames = [nm.frames.get(i) for i in (source, destination)]
        if any(f is None or f[2] <= 0 or f[3] <= 0 for f in frames):
            return self._not_sent("drag", source, label, "frame_unavailable", "a drag needs both targets' frames", "desktop")
        (sx, sy, sw, sh), (tx, ty, tw, th) = frames  # type: ignore[misc]
        start, end = (sx + sw / 2, sy + sh / 2), (tx + tw / 2, ty + th / 2)
        settings = d.DragSettings()
        seed = f"{self.session}|{nm.snapshot_id}|{source}|{destination}"
        try:
            plan = d.plan_drag(start, end, settings, seed=seed)
        except d.DragRefused as exc:
            return self._not_sent("drag", source, label, exc.code, str(exc), "desktop")
        poster, clock = d.default_poster(), d.MonotonicClock()
        here = poster.location()
        approach = None
        if self.filmed is not None:
            refused = await self._filmed_gate("drag", source, label, frames[0], approach=True)
            if refused is not None:
                return refused
            here = start
        if math.dist(here, start) >= 1.0:
            approach = await owned_thread(
                d.play_move, d.plan_path(here, start, settings, seed=seed + "|approach"), poster, clock, settings
            )
            if approach.outcome != "arrived":
                return NativeEffect(
                    "drag", source, label, "unverifiable", "desktop_pointer",
                    (f"approach {approach.outcome} after {approach.posted_drags} moves; button never pressed",),
                    f"drag approach {approach.outcome}", f"drag_{approach.outcome}",
                    delivery="desktop", dispatched=True,
                )
        def play() -> Any:
            from jevdual import point_drag
            from jevdual.coordination import CoordinationError, abandon_current
            from jevdual.pointer_trace import GestureTrace

            trace = (GestureTrace(self.filmed, "drag", label, start, end, plan)
                     if self.filmed is not None and getattr(self.filmed, "trace_path", None) else None)
            recording = trace.poster(poster) if trace else poster
            press_may_have_landed = False

            class _TrackPress:
                def down(self, x: float, y: float) -> Any:
                    nonlocal press_may_have_landed
                    press_may_have_landed = True
                    try:
                        return recording.down(x, y)
                    except CoordinationError:
                        press_may_have_landed = False
                        raise

                def __getattr__(self, name: str) -> Any:
                    return getattr(recording, name)

            result = None
            drag_exc: BaseException | None = None
            readback_exc: d.ButtonMayBeDown | None = None
            try:
                result = d.play_drag(plan, _TrackPress(), clock, settings, trace=trace)
                return result
            except BaseException as exc:
                drag_exc = exc
                raise
            finally:
                if (
                    press_may_have_landed
                    and not isinstance(drag_exc, d.ButtonMayBeDown)
                    and callable(getattr(poster, "left_button_down", None))
                ):
                    try:
                        up, _ = point_drag._button_up(poster, None)
                    except BaseException as exc:  # noqa: BLE001 - unreadable button state abandons custody
                        readback_exc = d.ButtonMayBeDown(
                            f"button state could not be read after release ({type(exc).__name__})",
                            type(exc).__name__,
                        )
                    else:
                        if not up:
                            extra_err: str | None = None
                            try:
                                at = poster.location()
                                recording.up(*at)
                            except BaseException as exc:  # noqa: BLE001 - bounded extra cleanup
                                extra_err = type(exc).__name__
                            try:
                                up, _ = point_drag._button_up(poster, None)
                            except BaseException as exc:  # noqa: BLE001 - unreadable button state abandons custody
                                readback_exc = d.ButtonMayBeDown(
                                    f"button state unreadable after extra release ({type(exc).__name__})",
                                    extra_err or type(exc).__name__,
                                )
                            else:
                                if not up:
                                    readback_exc = d.ButtonMayBeDown(
                                        "left button still reads down after bounded extra release",
                                        extra_err or "button_still_down",
                                    )
                    if readback_exc is not None:
                        drag_exc = readback_exc
                if isinstance(drag_exc, d.ButtonMayBeDown):
                    abandon_current()
                if trace is not None:
                    outcome = (
                        "button_may_be_down"
                        if isinstance(drag_exc, d.ButtonMayBeDown)
                        else (result.outcome if result else "exception")
                    )
                    try:
                        trace.finish(poster, outcome, result)
                    except BaseException:
                        if drag_exc is None:
                            raise
                if readback_exc is not None:
                    raise readback_exc

        try:
            result = await owned_thread(play)
        except d.ButtonMayBeDown as exc:
            # the desktop is not given back with the button possibly down (PTD12): the registry holds
            # it until someone has looked and recovers this command's request by its token
            from jevdual.coordination import abandon_current

            token = abandon_current()
            # short, and the command first: a receipt keeps only the start of an error
            said = (f"left button may be down; desktop stays claimed until: footwork control recover {token} "
                    f"--input-cleaned ({exc})" if token else str(exc))
            raise d.ButtonMayBeDown(said, exc.release_error) from exc
        if self.filmed is not None:
            self.filmed.last_pointer = result.released_at
            if result.outcome != "dropped":
                self.filmed.end_take(result.outcome.removeprefix("aborted:"))
        evidence = (
            f"approach {approach.posted_drags if approach else 0} moves",
            f"pressed at {start[0]:.1f},{start[1]:.1f}",
            f"{result.posted_drags} drags, largest gap {result.max_gap_s * 1000:.1f} ms",
            f"released at {result.released_at[0]:.1f},{result.released_at[1]:.1f}" if result.released_at else "not released",
            *(["escape sent before release"] if result.escape_sent else []),
        )
        return NativeEffect(
            "drag", source, label, "unverifiable", "desktop_pointer", evidence,
            f"drag {result.outcome}", None if result.outcome == "dropped" else f"drag_{result.outcome}",
            delivery="desktop", dispatched=True,
        )

    async def act(
        self,
        nm: NativeMenu,
        operation: str,
        id: int,
        text: str | None = None,
        *,
        append_precondition: AppendPrecondition | None = None,
        secret: bool = False,
        web_text_delivery: str | None = None,
        web_text_range: tuple[int, int] | None = None,
        click_delivery: str | None = None,
        operator_window_control: bool = False,
        prior: NativeMenu | None = None,
        snapshot_id: str | None = None,
        expected_label: str | None = None,
        expected_role: str | None = None,
    ) -> NativeEffect:
        """Dispatch exactly one operation. The caller must reobserve afterwards; ``self.last`` is
        cleared so a second act on the same snapshot is refused as stale."""
        await self._require_target_allowed(context=operation, app_name=getattr(nm, "app_name", "") or "")
        if append_precondition is not None and operation != "append":
            raise NativeBridgeError(
                "unknown_operation", "An exact append precondition only applies to append"
            )
        if prior is None and snapshot_id is not None and snapshot_id != nm.snapshot_id:
            prior = self._snapshots.get(snapshot_id)
            if prior is None:
                cur_cand = nm.menu.candidate(id)
                return self._not_sent(
                    operation,
                    id,
                    cur_cand.label if cur_cand is not None else "",
                    "stale_ref",
                    f"stale_ref: [{id}] came from snapshot {snapshot_id!r}, current is {nm.snapshot_id!r}; nothing dispatched",
                    "background",
                )
        if prior is not None:
            mismatch = check_stale_numeric_ref(prior, nm, id)
            if mismatch is not None:
                cur_cand = nm.menu.candidate(id)
                old_cand = prior.menu.candidate(id)
                return self._not_sent(
                    operation,
                    id,
                    cur_cand.label if cur_cand is not None else (old_cand.label if old_cand is not None else ""),
                    "stale_ref",
                    mismatch,
                    "background",
                )
        if expected_label is not None or expected_role is not None:
            cur_cand = nm.menu.candidate(id)
            if cur_cand is None:
                return self._not_sent(
                    operation,
                    id,
                    expected_label or "",
                    "stale_ref",
                    f"stale_ref: [{id}] expected {expected_label!r} ({expected_role or '?'}), now missing; nothing dispatched",
                    "background",
                )
            if (expected_label is not None and cur_cand.label != expected_label) or (
                expected_role is not None and cur_cand.role != expected_role
            ):
                return self._not_sent(
                    operation,
                    id,
                    cur_cand.label,
                    "stale_ref",
                    f"stale_ref: [{id}] shifted from {expected_label or cur_cand.label!r} ({expected_role or cur_cand.role}) "
                    f"to {cur_cand.label!r} ({cur_cand.role}); nothing dispatched",
                    "background",
                )
        cur_obs = nm.menu.candidate(id)
        if (
            cur_obs is not None
            and not cur_obs.operations
            and id not in nm.tokens
            and cur_obs.native_row_control is None
            and cur_obs.native_window_control is None
            and cur_obs.native_infobar_control is None
        ):
            return self._not_sent(
                operation,
                id,
                cur_obs.label,
                "unsupported_operation",
                f"recovered chrome control [{id}] {cur_obs.label!r} is observation-only "
                "(no driver-issued element token); nothing dispatched",
                "background",
            )
        cand, token = self._require_fresh(nm, id)
        linux_filmed = sys.platform == "linux" and self.filmed is not None
        if linux_filmed and (
            operation not in ("click", "type", "append")
            or click_delivery is not None or web_text_delivery is not None or web_text_range is not None
            or cand.native_row_control is not None or cand.native_window_control is not None
            or cand.native_infobar_control is not None or id in nm.web
        ):
            return self._not_sent(operation, id, cand.label, "linux_filmed_unsupported",
                                  "Linux filmed delivery requires a qualified native token", "desktop")
        if cand.native_row_control is not None:
            if (not self.window_controls or not operator_window_control or operation != "click"
                    or web_text_delivery is not None or web_text_range is not None or click_delivery is not None):
                raise NativeBridgeError("row_operator_only", "qualified rows require explicit operator do click")
            return await self._click_row(nm, id, cand)
        if cand.native_window_control is not None:
            if not self.window_controls or not operator_window_control:
                raise NativeBridgeError("fullscreen_operator_only", "fullscreen requires explicit operator do click")
            if operation != "click" or web_text_delivery is not None or web_text_range is not None:
                raise NativeBridgeError("unknown_operation", "native fullscreen control only supports click")
            return await self._click_fullscreen(nm, id, cand)
        if cand.native_infobar_control is not None:
            if not self.window_controls or not operator_window_control:
                raise NativeBridgeError("infobar_operator_only", "infobar requires explicit operator do click")
            if (operation != "click" or text is not None or web_text_delivery is not None
                    or web_text_range is not None or click_delivery is not None):
                raise NativeBridgeError("unknown_operation", "native infobar control only supports click")
            return await self._click_infobar(nm, id, cand)
        if click_delivery is not None:
            require_foreground_click_runtime()
            if (click_delivery == "foreground" and operation == "click" and "click" not in cand.operations
                    and id in nm.web and web_text_delivery is None and web_text_range is None):
                return await self._focus_web_field_foreground(nm, id, cand)
            if (click_delivery != "foreground" or operation != "click" or "click" not in cand.operations
                    or web_text_delivery is not None or web_text_range is not None):
                return self._not_sent(operation, id, cand.label, "foreground_click_unsupported",
                                      "explicit foreground delivery supports native click controls and visible, "
                                      "enabled, non-secret web text fields only", "foreground")
            self._require_unambiguous(nm, id)
            return await self._click_foreground(nm, id, cand)
        if web_text_range is not None and (
            web_text_delivery != "foreground" or not isinstance(web_text_range, tuple) or len(web_text_range) != 2
            or any(type(value) is not int or value < 0 for value in web_text_range) or sum(web_text_range) > 65_536
        ):
            raise NativeBridgeError("web_text_range_invalid", "a bounded UTF-16 range requires foreground web type")
        if web_text_delivery is not None:
            if operation in ("type", "append") and getattr(self.filmed, "profile", "legacy") != "legacy":
                return self._not_sent(operation, id, cand.label, "typing_unsupported",
                                      "Profiled native typing requires a plain native field.", "desktop")
            require_foreground_web_text_runtime()
            if (web_text_delivery != "foreground" or operation != "type" or id not in nm.web
                    or "type" not in cand.operations):
                return self._not_sent(operation, id, cand.label, "web_text_route_unsupported",
                                      "foreground web text supports only a qualified native web type target", "foreground")
            self._require_unambiguous(nm, id)
            if text is None:
                raise NativeBridgeError("text_required", "foreground web type needs text")
            return await self._type_web_foreground(nm, id, cand, text, text_range=web_text_range)
        if operation not in cand.operations:
            raise NativeBridgeError(
                "unknown_operation", f"{operation!r} is not offered on [{id}] {cand.label!r} ({cand.role})"
            )
        if operation in ("type", "append") and text is None:
            raise NativeBridgeError("text_required", f"{operation} on [{id}] needs a value")
        self._require_unambiguous(nm, id)
        if linux_filmed:
            from .linux_delivery import act_native

            return await act_native(self, nm, operation, id, text, secret=secret, precondition=append_precondition)
        if operation in ("type", "append") and getattr(self.filmed, "profile", "legacy") != "legacy":
            from .native_typing import type_filmed

            return await type_filmed(self, nm, operation, cand, text or "", secret=secret,
                                     precondition=append_precondition)
        decision_snapshot, decision_target = nm.snapshot_id, id
        if self.live_check or self.observation_guard is not None:
            decided_values = nm.values
            nm, fresh_id = await self._live(nm, id, operation)
            # the text the decision was based on is what the append compares against
            nm = dataclasses.replace(nm, values={**nm.values, fresh_id: decided_values.get(id, "")})
            id = fresh_id
            cur_obs = nm.menu.candidate(id)
        if (
            cur_obs is not None
            and not cur_obs.operations
            and id not in nm.tokens
            and cur_obs.native_row_control is None
            and cur_obs.native_window_control is None
            and cur_obs.native_infobar_control is None
        ):
            return self._not_sent(
                operation,
                id,
                cur_obs.label,
                "unsupported_operation",
                f"recovered chrome control [{id}] {cur_obs.label!r} is observation-only "
                "(no driver-issued element token); nothing dispatched",
                "background",
            )
        cand, token = self._require_fresh(nm, id)
        self.last = None
        self.dispatches += 1
        label = cand.label
        refused = await self._filmed_gate(operation, id, label, nm.frames.get(id), approach=operation != "enter")
        if refused is not None:
            return refused
        if operation == "append":
            assert text is not None
            result = await self._append(nm, id, cand, text, append_precondition)
            if result.field_readback is not None:
                result = dataclasses.replace(
                    result,
                    field_readback={
                        **result.field_readback,
                        "decision_snapshot_id": decision_snapshot,
                        "decision_target_id": decision_target,
                    },
                )
            return result
        if operation in ("enter",):
            return await self._key_route("enter", id, label, "return", [], token)
        if operation == "hover":
            refusal = self.policy.permits("desktop", why=f"hover on {label!r} (it moves the real pointer)")
            if refusal is not None:
                return self._not_sent("hover", id, label, refusal.code, refusal.reason, "desktop")
            fx, fy, fw, fh = nm.frames.get(id, (0.0, 0.0, 0.0, 0.0))
            # CUA's desktop scope takes screenshot pixels and divides by the main display's backing
            # scale; read that same scale rather than assume one (notebook PM1).
            try:
                scale = pointer.main_display_scale(
                    await self.driver.call_tool("get_screen_size", json.dumps({"session": self.session}))
                )
            except Exception:  # noqa: BLE001
                scale = None
            if scale is None:
                return self._not_sent(
                    "hover",
                    id,
                    label,
                    "scale_unknown",
                    "the main display's backing scale could not be read; the pointer was not moved",
                    "desktop",
                )
            at = pointer.desktop_pixels(fx + fw / 2, fy + fh / 2, scale)
            try:
                async def call() -> Any:
                    return await self.driver.call_tool(
                        "move_cursor",
                        json.dumps({"x": at.x, "y": at.y, "scope": "desktop", "session": self.session}),
                    )

                if self.filmed is not None and getattr(self.filmed, "trace_path", None):
                    outcome = await self.filmed.observe_sdk("hover_sdk", label, (fx + fw / 2, fy + fh / 2), call)
                else:
                    outcome = await call()
            except Exception as exc:  # noqa: BLE001
                outcome = exc
            return self._effect("hover", id, label, outcome, "desktop")
        try:
            if operation == "click":
                outcome: Any = await self._click_token(token)
            elif operation == "type" and sys.platform == "linux":
                return await owned_thread(self._type_linux, nm, id, cand, text or "")
            elif operation == "type" and id in nm.web:
                return await self._type_web(nm, id, cand, token, text or "")
            elif operation == "type":
                args = {"element_token": token, "value": text, "pid": self.pid}
                if self.session:
                    args["session"] = self.session
                outcome = await self.driver.call_tool("set_value", json.dumps(args))
            elif operation == "scroll":
                direction = (text or "").strip().casefold()
                if direction not in ("up", "down", "left", "right"):
                    direction = "down"
                args = {
                    "pid": self.pid,
                    "window_id": self.window_id,
                    "element_token": token,
                    "direction": direction,
                    "by": "page",
                    "amount": 1,
                    "delivery_mode": "background",
                }
                if self.session:
                    args["session"] = self.session
                outcome = await self.driver.call_tool("scroll", json.dumps(args))
                if not effect_from_action_result(operation, id, label, outcome).dispatched:
                    # a wheel the Driver will not aim at this element: Page Down/Up to the element instead,
                    # through the key route and so through the posture (2026-09-25: a Chrome list refused)
                    fallback_key = {"up": "pageup", "down": "pagedown", "left": "left", "right": "right"}[direction]
                    return await self._key_route("scroll", id, label, fallback_key, [], token)
            else:
                raise NativeBridgeError("unsupported", f"{operation!r} has no native dispatch yet")
        except NativeBridgeError:
            raise
        except Exception as exc:  # noqa: BLE001 - input may have landed before the error
            log.info("native %s on [%s] outcome unknown: %s", operation, id, exc)
            return self._effect(operation, id, label, exc, "background")
        return self._effect(operation, id, label, outcome, "background")

    async def key(self, nm: NativeMenu, key: str, modifiers: list[str] | None = None) -> NativeEffect:
        """Press one key or chord in the window in the background (System 2 only; System 1's menu has no
        key operation). Needs the foreground only when the process owns other windows."""
        mods = [{"command": "cmd", "option": "alt", "control": "ctrl"}.get(m, m) for m in (modifiers or [])]
        await self._require_target_allowed(context="key", app_name=getattr(nm, "app_name", "") or "")
        if self.last is None or nm.snapshot_id != self.last.snapshot_id:
            raise NativeBridgeError("stale", "key press decided on a stale snapshot; reobserve")
        if (refused := await self._filmed_gate("key", -1, "+".join([*mods, key]), None)) is not None:
            return refused
        if self.observation_guard is not None:
            await self.observe()
        self.last = None
        self.dispatches += 1
        return await self._key_route("key", -1, "+".join([*mods, key]), key, mods, None)

    async def _front(self) -> None:
        """Declare exact foreground intent to the SDK, then establish native activation.

        The supported intent boundary ends the SDK's background restoration tails;
        native foreground/key readback remains required before application input.
        Callers obtain posture permission before entering this boundary.
        """
        if self.observation_guard is not None:
            await self.observe()
        await self._require_target_allowed(context="bring_to_front")
        try:
            outcome = await self.driver.call_tool(
                "bring_to_front",
                json.dumps({"pid": self.pid, "window_id": self.window_id, "session": self.session}),
            )
        except Exception as exc:
            raise NativeBridgeError(
                "foreground_intent_failed", "the SDK foreground intent failed; application input not sent",
                diagnostic=_foreground_intent_diagnostic(None, None, pid=self.pid, window_id=self.window_id),
            ) from exc
        effect = effect_from_action_result("foreground_intent", -1, "foreground", outcome)
        record = None
        structured = getattr(outcome, "structured_json", None)
        if structured is not None:
            try:
                record = json.loads(structured) if isinstance(structured, str) else structured
                if not isinstance(record, dict) or any(
                    key in record and (type(record[key]) is not int or record[key] != expected)
                    for key, expected in (("pid", self.pid), ("window_id", self.window_id))
                ):
                    raise ValueError("foreground intent identity differs")
            except (TypeError, ValueError) as exc:
                raise NativeBridgeError(
                    "foreground_intent_target_changed", "the SDK foreground intent identity was not exact",
                    diagnostic=_foreground_intent_diagnostic(outcome, record, pid=self.pid, window_id=self.window_id),
                ) from exc
        verified_activation = (
            isinstance(record, dict)
            and record.get("code") == "bring_to_front_exact_window_verified"
            and record.get("status") == "activated"
            and record.get("request_accepted") is True
            and record.get("pid") == self.pid
            and record.get("window_id") == self.window_id
            and isinstance(record.get("exact_window_effect"), dict)
            and record["exact_window_effect"].get("verified") is True
            and isinstance(record.get("observed"), dict)
            and record["observed"].get("focused_window_id") == self.window_id
            and record["observed"].get("frontmost_pid") == self.pid
        )
        # ToolResult.error_code also lifts informational structured `code`
        # values. Only this exact success contract can override that field.
        if (
            getattr(outcome, "is_error", False)
            or effect.effect == "refused"
            or getattr(getattr(outcome, "action", None), "error", None) is not None
            or (
                effect.error_code
                and not (verified_activation and effect.error_code == "bring_to_front_exact_window_verified")
            )
        ):
            diagnostic = _foreground_intent_diagnostic(outcome, record, pid=self.pid, window_id=self.window_id)
            status = diagnostic["foreground_intent"]["status"]
            raise NativeBridgeError(
                "foreground_intent_refused", f"the SDK foreground intent refused (status={status}); application input not sent",
                diagnostic=diagnostic,
            )
        # activate first, then raise: activating the app re-keys whichever of its windows was key, so a raise
        # made before it is undone (Q19 frozen re-drive: the bound TextEdit document never became key)
        checkpoint()
        await owned_thread(self.policy._activity().activate, self.pid)
        self.ax.raise_window(self.pid, self.window_id)

    async def _front_and_key(self) -> None:
        """Front the bound window and wait until it is its app's key window, or refuse: a menu item or a chord
        acts on the key window, so if that is another window nothing is sent (Q19: a Command-S dispatched to
        one TextEdit document saved another)."""
        await self._front()
        act = self.policy._activity()

        async def keyed() -> bool:
            for _ in range(30):
                if act.frontmost_pid() == self.pid and self.ax.focused_window_id(self.pid) == self.window_id:
                    return True
                await asyncio.sleep(0.02)
            return False

        if await keyed():
            return
        # some apps (TextEdit) reorder their windows on a programmatic raise but change the key window only
        # on real input: one click on the bound window's own title bar, where a hit test says it is ours
        # (Q19 U48, R6); this step already has the posture's foreground permission
        point = await asyncio.to_thread(self.ax.title_bar_point, self.pid, self.window_id)
        if point is None:
            raise NativeBridgeError(
                "not_key",
                "the bound window did not become the key window and its title bar is covered; not pressed",
            )
        self._foreground_inputs += 1
        if self.filmed is not None and getattr(self.filmed, "trace_path", None):
            from jevdual import drag
            from jevdual.pointer_trace import GestureTrace

            poster = drag.QuartzPoster()
            trace = GestureTrace(self.filmed, "title_bar_click", "key window", poster.location(), point)
            trace.record["clock_mapping_uncertainty_ns"] = 0
            outcome = "exception"
            try:
                await owned_thread(self.ax.click_at, *point, trace=trace)
                outcome = "returned"
            finally:
                trace.finish(poster, outcome)
        else:
            await owned_thread(self.ax.click_at, *point)
        if await keyed():
            return
        raise NativeBridgeError(
            "not_key",
            "the bound window did not become the key window after a title-bar click; chord not pressed",
            dispatched=True,
        )

    async def hotkey(self, nm: NativeMenu, keys: list[str]) -> NativeEffect:
        """Press a chord with the Driver's explicit foreground delivery (it fronts the window, acts, and
        restores the previous frontmost app): the route for native menu key-equivalents, which ignore a
        background chord. Asked of the posture first; ``key`` is the background route for a chord."""
        await self._require_target_allowed(context="hotkey", app_name=getattr(nm, "app_name", "") or "")
        if self.last is None or nm.snapshot_id != self.last.snapshot_id:
            raise NativeBridgeError("stale", "hotkey decided on a stale snapshot; reobserve")
        if (refused := await self._filmed_gate("hotkey", -1, "+".join(keys), None)) is not None:
            return refused
        if self.observation_guard is not None:
            await self.observe()
        self.last = None
        self.dispatches += 1
        label = "+".join(keys)
        args: dict[str, Any] = {
            "keys": list(keys),
            "pid": self.pid,
            "window_id": self.window_id,
            "delivery_mode": "foreground",
        }
        if self.session:
            args["session"] = self.session

        async def call() -> Any:
            if sys.platform != "linux":
                await self._front_and_key()
            if self.observation_guard is not None:
                await self.observe()
            return await self.driver.call_tool("hotkey", json.dumps(args))

        eff = await self._foreground("hotkey", -1, label, call, why=f"hotkey {label} (a menu key-equivalent)")
        return await self._after_save(eff, keys=keys)

    async def _after_save(self, eff: NativeEffect, *, keys: Any = (), path: Any = ()) -> NativeEffect:
        if not is_save(keys, path) or not eff.dispatched or eff.effect == "refused":
            return eff
        if sys.platform == "linux":
            return with_save_readback(eff, {
                "ok": None,
                "detail": "Linux automatic saved-document discovery is unavailable; use check-file or "
                          "check-artifact with the explicitly selected path for persistence proof",
            })
        # the app writes the file after the menu action returns; in G5 four of six first Command-S
        # readbacks at 0.5 s read "differs" and the File > Save right after read "saved", so the disk is
        # polled for up to 3 s before a save is called partial
        rb: dict[str, Any] = {}
        for _ in range(6):
            await asyncio.sleep(0.5)
            rb = save_readback(self.ax, self.pid, self.window_id)
            if rb.get("ok") is not False:
                break
        return with_save_readback(eff, rb)

    async def menu(self, nm: NativeMenu, path: list[str]) -> NativeEffect:
        """Invoke an application menu item by path (``["File", "Save"]``). A menu action goes to the app's
        key window and only while the app is active, so this is a foreground step, asked of the posture:
        the bound window is brought to the front, and once it is the app's key window and the person has
        not moved away, the item is pressed through AX, which never re-activates the app (the Driver's
        invoke_menu did, 846 ms after the person had left, Q15 smoke). The front is then handed back.
        invoke_menu remains the route only in exclusive_desktop, for a path AX cannot resolve."""
        await self._require_target_allowed(context="menu", app_name=getattr(nm, "app_name", "") or "")
        if self.last is None or nm.snapshot_id != self.last.snapshot_id:
            raise NativeBridgeError("stale", "menu decided on a stale snapshot; reobserve")
        if (refused := await self._filmed_gate("menu", -1, " > ".join(path), None)) is not None:
            return refused
        if self.observation_guard is not None:
            await self.observe()
        self.last = None
        self.dispatches += 1
        label = " > ".join(path)
        if sys.platform == "linux":
            from jevdual.effectors import require_available

            require_available("desktop")
            from jevdual.effectors.cua import invoke_menu_input

            refusal = self.policy.permits("background", why=f"menu {label}")
            if refusal is not None:
                return self._not_sent("menu", -1, label, refusal.code, refusal.reason, "background")
            try:
                outcome = await self.driver.invoke_menu(invoke_menu_input(
                    pid=self.pid, window_id=self.window_id, path=list(path), session=self.session
                ))
            except Exception as exc:  # noqa: BLE001 - delivery may be uncertain
                outcome = exc
            return await self._after_save(self._effect("menu", -1, label, outcome, "background"), path=path)
        ax = self.ax
        preview_path = nm.app_name == "Preview" and path in (
            ["Tools", "Rotate Left"],
            ["Tools", "Rotate Right"],
            ["File", "Save"],
        )

        def preview_owned() -> bool:
            return (
                self.policy._activity().frontmost_pid() == self.pid
                and ax.focused_window_id(self.pid) == self.window_id
            )

        async def call() -> Any:
            preview_before = None
            await self._front_and_key()
            if self.observation_guard is not None:
                await self.observe()
            if preview_path:
                try:
                    if preview_owned():
                        preview_before = ax.preview_document_state(self.pid, self.window_id)
                        if not preview_owned():
                            preview_before = None
                except (ax.AXError, OSError):
                    preview_before = None
            try:
                if preview_path and not preview_owned():
                    raise NativeBridgeError(
                        "not_key", "the exact Preview window lost foreground/key ownership; menu not pressed"
                    )
                ax.press_menu(self.pid, list(path))
            except ax.AXError as exc:
                if exc.reason == "menu_missing" and self.policy.mode == "exclusive_desktop":
                    from jevdual.effectors.cua import invoke_menu_input

                    return await self.driver.invoke_menu(
                        invoke_menu_input(
                            pid=self.pid, window_id=self.window_id, path=list(path), session=self.session
                        )
                    )
                raise
            if preview_before is not None:
                for _ in range(20):
                    try:
                        if not preview_owned():
                            break
                        after = ax.preview_document_state(self.pid, self.window_id)
                        if not preview_owned():
                            break
                        proof = preview_menu_readback(path, preview_before, after)
                    except (ax.AXError, OSError):
                        proof = None
                    if proof is not None:
                        acknowledged = self._effect("menu", -1, label, _PRESSED, "foreground")
                        return dataclasses.replace(
                            acknowledged,
                            effect="confirmed",
                            delivery_basis="ax_menu_effect_readback",
                            native_readback=proof,
                            evidence=(*acknowledged.evidence, "native_ui_readback: " + proof["predicate"]),
                        )
                    await asyncio.sleep(0.05)
            return _PRESSED

        eff = await self._foreground(
            "menu", -1, label, call, why=f"menu {label} (a menu acts on the key window)"
        )
        eff = dataclasses.replace(eff, route=eff.route or ("accessibility" if eff.dispatched else None))
        if eff.delivery_basis == "ax_menu_effect_readback":
            return eff
        if not eff.dispatched:
            return eff
        if is_save(path=path):
            return await self._after_save(eff, path=path)
        if (
            not preview_path
            and eff.delivery_basis == "ax_menu_press_ack"
            and self.driver is not None
            and callable(getattr(self.driver, "get_window_state", None))
        ):
            try:
                from jevdual.effects import diff

                after = await self.observe()
                delta = diff(nm.menu, after.menu)
                if delta.visible_change:
                    # Keep ax_menu_press_ack as unverifiable: an arbitrary window diff is
                    # diagnostic evidence only, never proof of the menu item's intended effect.
                    eff = dataclasses.replace(
                        eff,
                        evidence=(*eff.evidence, f"window_diff: {delta.summary}"),
                        summary=f"{eff.summary}; {delta.summary}"[:200],
                    )
            except Exception as exc:  # noqa: BLE001 - observation failure leaves ack honest as unverifiable
                log.debug("post-menu observation diff unavailable: %s", exc)
            finally:
                self.last = None
        return eff

    async def verify(self, predicates: list[Any], *, timeout_ms: int | None = None) -> tuple[str, str]:
        """Run the Driver's ``verify_state`` and return ``(status, text)`` with status one of
        satisfied / unsatisfied / unknown. ``unknown`` never means success."""
        await self._require_target_allowed(context="verify")
        from jevdual.effectors.cua import verify_state_input

        res = await self.driver.verify_state(
            verify_state_input(
                pid=self.pid,
                window_id=self.window_id,
                expect=predicates,
                session=self.session,
                timeout_ms=timeout_ms,
                stable_samples=None,
                include_screenshot=False,
            )
        )
        ver = getattr(res, "verification", None)
        status = _enum_name(getattr(ver, "status", None)) or "unknown"
        return status, str(getattr(res, "text", "") or "")


def is_save(keys: list[str] | tuple[str, ...] = (), path: list[str] | tuple[str, ...] = ()) -> bool:
    """Command-S, or a menu path ending in Save."""
    if keys:
        choices = ({"ctrl", "s"}, {"control", "s"}) if sys.platform == "linux" else ({"cmd", "s"}, {"command", "s"})
        return {k.casefold() for k in keys} in choices
    return bool(path) and path[-1].strip().casefold() == "save"


def save_readback(ax: Any, pid: int, window_id: int) -> dict[str, Any]:
    """After a save: the file the window names (AXDocument) against the window's exact text. A save
    changes nothing a window diff sees, and the Driver reports a chord as ``unverifiable``, so without
    this the verifier cannot tell a saved document from an unsaved one (Q17: every failure on dual and
    guarded was a saved append the verifier would not accept). ``ok`` is True, False or None (no file,
    not one text area, unreadable)."""
    from pathlib import Path

    try:
        path = ax.document_path(pid, window_id)
        values = ax.text_area_values(pid, window_id)
    except Exception as exc:  # noqa: BLE001 - no readback is an honest "unverifiable"
        return {"ok": None, "detail": f"could not read the window: {exc}"[:160]}
    if not path:
        return {"ok": None, "detail": "the window names no file (unsaved document)"}
    if len(values) != 1:
        return {"ok": None, "path": path, "detail": f"the window has {len(values)} text areas"}
    try:
        disk = Path(path).read_text()
    except (OSError, UnicodeDecodeError) as exc:
        return {"ok": None, "path": path, "detail": f"{path} is not readable as text: {exc}"[:160]}
    shown = values[0]
    if disk == shown:
        return {
            "ok": True,
            "path": path,
            "detail": f"{path} holds the window's text exactly ({len(disk)} characters)",
        }
    at = next(
        (i for i, (a, b) in enumerate(zip(disk, shown, strict=False)) if a != b), min(len(disk), len(shown))
    )
    return {"ok": False, "path": path, "detail": f"{path} differs from the window's text at character {at}"}


def with_save_readback(eff: NativeEffect, rb: dict[str, Any]) -> NativeEffect:
    """The save's effect read from the disk: confirmed, partial, or unverifiable, with the reason."""
    word = {True: "confirmed", False: "partial"}.get(rb.get("ok"), "unverifiable")
    prefix = {True: "saved", False: "save not confirmed"}.get(rb.get("ok"), "save unverifiable")
    return dataclasses.replace(
        eff,
        effect=word,
        evidence=(*eff.evidence, f"save_readback: {rb['detail']}"),
        # the foreground report stays first: a save does not erase "front app not restored"
        summary=f"{eff.summary}; {prefix}: {rb['detail']}" if eff.summary else f"{prefix}: {rb['detail']}",
        readback=rb,
    )


class NativeWaylandWindow(LookupError):
    """Raised on Linux when an app's mapped Hyprland window is native Wayland (not XWayland)."""

    code = "window_native_wayland"
    hint = "relaunch with GDK_BACKEND=x11 / QT_QPA_PLATFORM=xcb"


def _native_wayland_hyprland_class(pid: int) -> str:
    """Return the class of a mapped non-hidden native Wayland Hyprland client for ``pid``, or ``""``."""
    if not sys.platform.startswith("linux"):
        return ""
    from jevdual.linux_guards import parse_hyprland_clients
    from jevdual.linux_pointer import LinuxPointerUnavailable, hyprland_ipc_query, hyprland_socket_path

    sock = hyprland_socket_path()
    if sock is None:
        return ""
    try:
        clients = parse_hyprland_clients(hyprland_ipc_query("j/clients", socket_path=sock))
    except (OSError, ValueError, TypeError, LinuxPointerUnavailable):
        return ""
    for c in clients:
        if c.mapped and not c.hidden and c.pid == pid and c.xwayland is False:
            return str(c.app_class or c.initial_class or "").strip()
    return ""


def _has_native_wayland_hyprland_window(pid: int) -> bool:
    """True when live Hyprland IPC reports a mapped non-hidden native Wayland client for ``pid``."""
    if sys.platform != "linux":
        return False
    from jevdual.linux_guards import parse_hyprland_clients
    from jevdual.linux_pointer import LinuxPointerUnavailable, hyprland_ipc_query, hyprland_socket_path

    sock = hyprland_socket_path()
    if sock is None:
        return False
    try:
        clients = parse_hyprland_clients(hyprland_ipc_query("j/clients", socket_path=sock))
    except (OSError, ValueError, TypeError, LinuxPointerUnavailable):
        return False
    return any(c.mapped and not c.hidden and c.pid == pid and c.xwayland is False for c in clients)


def _resolve_linux_hyprland_app_clients(
    apps_list: list[Any], app_name: str
) -> tuple[list[dict[str, Any]], dict[int, set[str]], dict[int, set[str]]]:
    """Resolve ``app_name`` through the same live Hyprland + ``.desktop`` census as ``footwork apps``.

    Returns ``(matched_clients, competing_names_by_pid, competing_titles_by_pid)``, where each matched
    client carries ``(pid, title, address, resolved_name, xwayland)``. Raises ``LookupError`` on
    ambiguous app-name matches across distinct resolved identities.
    """
    if not sys.platform.startswith("linux"):
        return [], {}, {}
    from jevdual.cli import _hyprland_window_clients
    from jevdual.linux_guards import resolve_hyprland_app_identity

    clients, ok = _hyprland_window_clients()
    if not ok or not clients:
        return [], {}, {}
    clients_by_pid: dict[int, list[Any]] = {}
    for client in clients:
        if client.mapped and client.pid > 0:
            clients_by_pid.setdefault(client.pid, []).append(client)
    if not clients_by_pid:
        return [], {}, {}

    target_cf = app_name.strip().casefold()
    exact_name_matches: dict[str, list[dict[str, Any]]] = {}
    alias_matches: dict[str, list[dict[str, Any]]] = {}
    all_resolved_by_pid: dict[int, list[dict[str, Any]]] = {}
    for row in apps_list:
        pid = int(getattr(row, "pid", 0) or 0)
        if pid <= 0 or getattr(row, "running", True) is False:
            continue
        pid_clients = clients_by_pid.get(pid, [])
        if not pid_clients:
            continue
        visible_clients = [c for c in pid_clients if not c.hidden] or pid_clients
        bundle_id = getattr(row, "bundle_id", None) or ""
        for client in visible_clients:
            ident = resolve_hyprland_app_identity(
                client.app_class,
                initial_class=getattr(client, "initial_class", ""),
                fallback_name=str(getattr(row, "name", "") or ""),
                fallback_bundle_id=bundle_id,
            )
            r_name = str(ident.get("name") or getattr(row, "name", "") or "").strip()
            r_bundle = str(ident.get("bundle_id") or "").strip()
            r_class = str(ident.get("window_class") or "").strip()
            r_aliases = [str(al).strip() for al in (ident.get("aliases") or ()) if str(al).strip()]
            rec = {
                "pid": pid,
                "title": str(getattr(client, "title", "") or "").strip(),
                "address": str(getattr(client, "address", "") or "").strip(),
                "resolved_name": r_name or r_class or str(getattr(row, "name", "") or pid),
                "window_class": r_class or str(getattr(client, "app_class", "") or getattr(client, "initial_class", "") or "").strip(),
                "xwayland": getattr(client, "xwayland", None),
            }
            all_resolved_by_pid.setdefault(pid, []).append(rec)
            if r_name and r_name.casefold() == target_cf:
                exact_name_matches.setdefault(r_name, []).append(rec)
                continue
            secondary = {s.casefold() for s in (r_bundle, r_class, *r_aliases) if s}
            if target_cf in secondary:
                key = rec["resolved_name"]
                alias_matches.setdefault(key, []).append(rec)

    chosen = exact_name_matches or alias_matches
    if len(chosen) > 1:
        distinct = sorted(chosen.keys(), key=str.casefold)
        raise LookupError(f"{app_name!r} is ambiguous (matches {', '.join(repr(n) for n in distinct)})")
    if not chosen:
        return [], {}, {}
    chosen_key, matched_recs = next(iter(chosen.items()))
    chosen_key_cf = chosen_key.casefold()
    competing_names: dict[int, set[str]] = {}
    competing_titles: dict[int, set[str]] = {}
    matched_pids = {rec["pid"] for rec in matched_recs}
    for pid in matched_pids:
        for rec in all_resolved_by_pid.get(pid, ()):
            if rec["resolved_name"].casefold() != chosen_key_cf:
                competing_names.setdefault(pid, set()).add(rec["resolved_name"])
                if rec["title"]:
                    competing_titles.setdefault(pid, set()).add(rec["title"])
    return matched_recs, competing_names, competing_titles


async def find_window(driver: Any, app_name: str, *, title_contains: str = "") -> tuple[int, int, str]:
    """``(pid, window_id, title)`` of the largest on-screen titled window of a running app (whose title
    contains ``title_contains`` when given), or raise ``LookupError``."""
    from jevdual.effectors.cua import list_apps_input, list_windows_input

    apps = await driver.list_apps(list_apps_input())
    match = [a for a in apps.apps if a.name == app_name]
    if not match:
        target_cf = app_name.strip().casefold()
        match = [a for a in apps.apps if isinstance(a.name, str) and a.name.strip().casefold() == target_cf]
        distinct = sorted({a.name for a in match})
        if len(distinct) > 1:
            raise LookupError(f"{app_name!r} is ambiguous (matches {', '.join(repr(n) for n in distinct)})")
    running_pids: list[int] = []
    matched_clients_by_pid: dict[int, list[dict[str, Any]]] = {}
    competing_names_by_pid: dict[int, set[str]] = {}
    competing_titles_by_pid: dict[int, set[str]] = {}
    if match:
        for row in match:
            pid = row.pid
            if pid and pid > 0 and getattr(row, "running", True) is not False and pid not in running_pids:
                running_pids.append(pid)
    if not running_pids and sys.platform.startswith("linux"):
        matched_clients, competing_names_by_pid, competing_titles_by_pid = _resolve_linux_hyprland_app_clients(
            list(apps.apps), app_name
        )
        for rec in matched_clients:
            pid = rec["pid"]
            matched_clients_by_pid.setdefault(pid, []).append(rec)
            if pid not in running_pids:
                running_pids.append(pid)
    if not running_pids:
        if match:
            # the Driver lists installed apps too, with pid 0: say so instead of a window-discovery error
            raise LookupError(f"{app_name!r} is installed but not running; open it first")
        raise LookupError(f"{app_name!r} is not running (Driver list_apps)")
    saw_any_window = False
    shared_pid_unresolvable: list[tuple[int, set[str]]] = []
    titled_candidates: list[tuple[int, Any]] = []
    untitled_candidates: list[tuple[int, Any]] = []
    for pid in running_pids:
        wins = await driver.list_windows(list_windows_input(pid=pid, on_screen_only=True))
        if wins.windows:
            saw_any_window = True
        pid_windows = list(wins.windows)
        competing_names = competing_names_by_pid.get(pid)
        if competing_names:
            # Shared PID (e.g. LibreOffice Writer/Calc on soffice.bin or Chromium PWAs): never bind
            # a window belonging to another app on the same PID.
            matched_titles = {
                rec["title"] for rec in matched_clients_by_pid.get(pid, ()) if rec.get("title")
            }
            other_titles = competing_titles_by_pid.get(pid, set())
            disambiguated_titles = matched_titles - other_titles
            if pid_windows:
                filtered = [w for w in pid_windows if w.title and w.title.strip() in disambiguated_titles]
                if not filtered:
                    shared_pid_unresolvable.append((pid, competing_names))
                    continue
                pid_windows = filtered
        elif pid in matched_clients_by_pid and pid_windows:
            matched_titles = {
                rec["title"] for rec in matched_clients_by_pid[pid] if rec.get("title")
            }
            if matched_titles:
                titled_hits = [w for w in pid_windows if w.title and w.title.strip() in matched_titles]
                if titled_hits:
                    pid_windows = titled_hits
        for w in pid_windows:
            if title_contains:
                if w.title and title_contains.casefold() in w.title.casefold():
                    titled_candidates.append((pid, w))
            elif w.title:
                titled_candidates.append((pid, w))
            else:
                untitled_candidates.append((pid, w))
    chosen_pool = titled_candidates or ([] if title_contains else untitled_candidates)
    if chosen_pool:
        pid, w = max(
            chosen_pool,
            key=lambda pw: (pw[1].bounds.width * pw[1].bounds.height, pw[0], pw[1].window_id),
        )
        return pid, w.window_id, w.title
    if shared_pid_unresolvable:
        spid, others = shared_pid_unresolvable[0]
        listed = ", ".join(repr(n) for n in sorted(others, key=str.casefold))
        raise LookupError(
            f"{app_name!r} is ambiguous on shared pid {spid} (also hosts {listed}); "
            "pass `--window` or `--window-id` to disambiguate"
        )
    if not saw_any_window:
        for pid in running_pids:
            if _has_native_wayland_hyprland_window(pid):
                from jevdual.linux_guards import native_wayland_relaunch_hint, x11_display_socket_status

                app_class = ""
                for rec in matched_clients_by_pid.get(pid, ()):
                    if rec.get("window_class"):
                        app_class = str(rec["window_class"])
                        break
                if not app_class:
                    app_class = _native_wayland_hyprland_class(pid)
                x11_status = x11_display_socket_status() if sys.platform.startswith("linux") else None
                hint = native_wayland_relaunch_hint(app_name, app_class=app_class, x11_status=x11_status)
                raise NativeWaylandWindow(
                    f"window_native_wayland: {app_name!r} (pid {pid}) is a native Wayland window that "
                    f"X11/AT-SPI cannot bind; {hint}"
                )
    raise LookupError(
        f"{app_name!r} (pid {running_pids[0]}) has no on-screen window"
        + (f" titled {title_contains!r}" if title_contains else "")
    )


async def find_window_for_pid(
    driver: Any, pid: int, *, title_contains: str = "", window_id: int | None = None
) -> tuple[int, str]:
    """``(window_id, title)`` of the largest on-screen titled window of one process (whose title contains
    ``title_contains`` when given), or raise ``LookupError``. Used after ``launch_app`` returned the pid of a
    fresh instance: ``list_apps`` reports one pid per bundle, so a second instance is invisible to it."""
    from jevdual.effectors.cua import list_windows_input

    if window_id is not None and (type(window_id) is not int or not 0 < window_id <= 0xFFFFFFFF or title_contains):
        raise LookupError("exact native window selection needs a positive CGWindowID without a title filter")
    wins = await driver.list_windows(list_windows_input(pid=pid, on_screen_only=True))
    if window_id is not None:
        matches = [window for window in wins.windows if window.window_id == window_id]
        if len(matches) != 1:
            raise LookupError(f"pid {pid} has {len(matches)} on-screen windows matching exact CGWindowID {window_id}; no fallback")
        return matches[0].window_id, matches[0].title or ""
    titled = [w for w in wins.windows if w.title]
    if title_contains:
        titled = [w for w in titled if title_contains.casefold() in w.title.casefold()]
    if not titled:
        raise LookupError(
            f"pid {pid} has no on-screen window" + (f" titled {title_contains!r}" if title_contains else "")
        )
    w = max(titled, key=lambda w: w.bounds.width * w.bounds.height)
    return w.window_id, w.title


BROWSER_APPS = {
    "Google Chrome": "Google Chrome",
    "Safari": "Safari",
    "Chromium": "Chromium",
    "Brave Browser": "Brave Browser",
}


async def open_url(app_name: str, url: str, *, settle_s: float = 3.0) -> str:
    """Open ``url`` in a **new window** of ``app_name`` (AppleScript; Chrome and Safari expose this and
    the Driver has no navigate), wait ``settle_s``, and return the tab's title. A new window lands on
    the current Space in front, so the Driver's on-screen window list gains exactly one id; a new tab
    would go to the app's front window, which can sit on another Space (2026-09-25: the Driver then
    bound the visible window and the run never saw the page)."""
    import asyncio
    import subprocess

    if app_name not in BROWSER_APPS:
        raise ValueError(f"open_url knows Chrome, Safari, Chromium and Brave, not {app_name!r}")
    esc = url.replace("\\", "\\\\").replace('"', '\\"')
    if app_name == "Safari":
        script = (
            f'tell application "Safari"\nactivate\nmake new document with properties {{URL:"{esc}"}}\n'
            f"delay {settle_s}\nget name of current tab of front window\nend tell"
        )
    else:
        script = (
            f'tell application "{app_name}"\nactivate\nset w to make new window\n'
            f'set URL of active tab of w to "{esc}"\ndelay {settle_s}\n'
            f"get title of active tab of w\nend tell"
        )
    proc = await asyncio.create_subprocess_exec(
        "osascript", "-e", script, stdout=subprocess.PIPE, stderr=subprocess.PIPE
    )
    out, err = await proc.communicate()
    if proc.returncode != 0:
        raise RuntimeError(f"open_url failed: {err.decode(errors='replace').strip()[:200]}")
    return out.decode(errors="replace").strip()


async def app_windows(driver: Any, app_name: str) -> tuple[int, list[tuple[int, str, float]]]:
    """``(pid, [(window_id, title, area)])`` of an app's on-screen windows, as the Driver lists them."""
    from jevdual.effectors.cua import list_apps_input, list_windows_input

    apps = await driver.list_apps(list_apps_input())
    match = [a for a in apps.apps if a.name == app_name]
    if not match:
        raise LookupError(f"{app_name!r} is not running (Driver list_apps)")
    pid = match[0].pid
    wins = await driver.list_windows(list_windows_input(pid=pid, on_screen_only=True))
    return pid, [(w.window_id, w.title or "", float(w.bounds.width * w.bounds.height)) for w in wins.windows]


ADDRESS_BAR_HINTS = ("address", "search or", "url", "location")


def address_bar(nm: NativeMenu) -> Candidate | None:
    """The browser window's address bar on the menu, by label."""
    for c in nm.menu.candidates:
        if c.role in ("textbox", "searchbox") and any(h in c.label.casefold() for h in ADDRESS_BAR_HINTS):
            return c
    return None


async def navigate_in_window(bridge: NativeBridge, url: str, *, settle_s: float = 3.0) -> NativeMenu:
    """Open ``url`` in a new tab of the window the bridge is bound to, through the window itself:
    Command-T, type the URL into the address bar, Return. AppleScript cannot be used for this: with
    two Chrome processes running it addresses one of them and the Driver lists the other
    (2026-09-25, pids 10143 and 18365), and a new tab in the wrong process is a window the Driver
    never sees. Returns the observation after the page had ``settle_s`` to load."""
    import asyncio

    nm = await bridge.observe()
    if address_bar(nm) is None:
        raise LookupError(f"no address bar on {nm.app_name!r}'s window; --url needs a browser window")
    eff = await bridge.hotkey(nm, ["cmd", "t"])
    if not eff.dispatched or eff.effect == "refused":
        # never type the URL into whatever tab is current: that is the person's tab
        raise RuntimeError(f"Command-T not sent ({eff.error_code}): {eff.summary[:120]}")
    await asyncio.sleep(0.8)
    nm = await bridge.observe()
    bar = address_bar(nm)
    if bar is None:
        raise LookupError("no address bar after Command-T")
    await bridge.act(nm, "type", bar.id, text=url)
    nm = await bridge.observe()
    bar = address_bar(nm) or bar
    await bridge.act(nm, "enter", bar.id)
    await asyncio.sleep(settle_s)
    return await bridge.observe()


async def new_window(bridge: NativeBridge, app_name: str, *, settle_s: float = 1.5) -> tuple[int, str]:
    """Open a new window of the bound app through the window itself (Command-N by the foreground route)
    and return ``(window_id, title)`` of the window that appeared in the Driver's on-screen list. A
    session that drives a person's active window fights the person for the tab bar (2026-09-25: the
    active tab changed twice between two commands); its own window keeps the two apart."""
    import asyncio

    _, before = await app_windows(bridge.driver, app_name)
    nm = await bridge.observe()
    eff = await bridge.hotkey(nm, ["cmd", "n"])
    if eff.effect == "refused":
        raise RuntimeError(f"Command-N refused ({eff.error_code}): {eff.summary[:120]}")
    await asyncio.sleep(settle_s)
    _, after = await app_windows(bridge.driver, app_name)
    fresh = [w for w in after if w[0] not in {b[0] for b in before}]
    if not fresh:
        raise LookupError("no new window appeared after Command-N")
    wid, title, _ = fresh[0]
    return wid, title
