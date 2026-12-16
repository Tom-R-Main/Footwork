"""One authorization boundary for every native dispatch route.

The secondary audit (results/annotation/secondary-audit-20260924) showed that a guarded click
path does not protect the same effect reached through a keyboard shortcut, Return, a menu item or
a text replacement, and that a failed destructive judgment fell through to "allow". Every route
now resolves to a :class:`NativeAction` and passes :meth:`Authorizer.check` before the bridge
is touched; ``NativeAgent.execute`` is the only caller of the bridge's mutating methods.

Rules, in order:

1. Scoped authorisation: the task's ``authorized_actions`` (label substrings) or ``authorize_all``
   stand the gate down for that label.
2. Keyword fast path (``arbiter.destructive_match``) on the action's label with its context.
   For key routes the label is the chord's meaning (``cmd+delete`` is "delete", Return is "confirm
   the default button"), and the labels of every button on the current menu are checked too: a
   Return with a "Replace" or "Don't Save" button on screen is a pause.
3. Replacing existing content: a ``type`` that overwrites a multi-line field's non-empty content is
   a pause unless the task authorises it. The content is the field's whole value (``NativeMenu.values``),
   never the model's 480-character preview. ``append`` is not a replacement: the bridge inserts at the
   end of the exact value and reports ``partial`` unless the old text reads back unchanged.
4. The Jev destructive judgment (``Verifier.judge_destructive``) on System 2 proposals for click,
   menu and hotkey routes (System 1's own ``destructive`` noul already went through the arbiter).
   A judgment that fails is not an allow: ``on_judgment_failure`` is ``"confirm"`` by default.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal
from urllib.parse import urlsplit, urlunsplit

from jevdual.arbiter import ArbiterPolicy, destructive_match
from jevdual.menu import Candidate
from jevdual.native import NativeMenu

log = logging.getLogger("jevdual.authorize")

Route = Literal["click", "type", "append", "move", "enter", "key", "hotkey", "menu", "scroll", "hover", "drag"]
MutationClass = Literal["read_nav", "repeatable_edit", "once_only"]
MUTATION_CLASSES: tuple[MutationClass, ...] = ("read_nav", "repeatable_edit", "once_only")
READ_NAV_ROUTES: tuple[str, ...] = ("look", "read", "scroll", "hover", "point")
_NAV_KEYS = frozenset(
    {
        "up",
        "down",
        "left",
        "right",
        "pageup",
        "pagedown",
        "page_up",
        "page_down",
        "home",
        "end",
        "tab",
        "escape",
        "esc",
    }
)
_READ_NAV_ROLES = frozenset({"link", "tab", "treeitem"})

#: chord meanings the keyword gate can read
#: routes System 2 proposes that get the destructive judgment (type is covered by the replace rule)
#: a drop can do what a click can (onto Trash, onto a delete zone), so a drag is judged like one
JUDGED_ROUTES = ("click", "move", "menu", "hotkey", "key", "enter", "drag")

_MODIFIER_ALIASES: dict[str, str] = {
    "command": "cmd",
    "meta": "cmd",
    "super": "cmd",
    "option": "alt",
    "opt": "alt",
    "control": "ctrl",
}
_MODIFIER_KEYS = frozenset({"cmd", "alt", "ctrl", "shift"})
_KEY_ALIASES: dict[str, str] = {
    "enter": "return",
    "kp_enter": "return",
    "numpadenter": "return",
    "esc": "escape",
    "del": "delete",
    "bs": "backspace",
    "pgup": "pageup",
    "page_up": "pageup",
    "pgdn": "pagedown",
    "page_down": "pagedown",
    "spacebar": "space",
}


def _norm_chord(keys: tuple[str, ...]) -> str:
    """Canonicalize modifier/key aliases and modifier ordering so equivalent chords hash identically."""
    mods: set[str] = set()
    rest: list[str] = []
    for raw in keys:
        tok = _norm(raw)
        if not tok:
            continue
        tok = _MODIFIER_ALIASES.get(tok, tok)
        if tok in _MODIFIER_KEYS:
            mods.add(tok)
        else:
            rest.append(_KEY_ALIASES.get(tok, tok))
    return "+".join([*sorted(mods), *rest])


CHORD_MEANING = {
    "cmd+delete": "delete",
    "cmd+backspace": "delete",
    "cmd+shift+delete": "empty trash",
    "cmd+q": "quit",
    "cmd+w": "close",
    "cmd+s": "save",
    "cmd+shift+s": "save as",
    "cmd+d": "don't save",
    "return": "confirm the default button",
    "enter": "confirm the default button",
}


@dataclass(frozen=True)
class NativeAction:
    route: Route
    label: str
    system: Literal["s1", "s2"]
    target: Candidate | None = None
    text: str | None = None
    keys: tuple[str, ...] = ()
    path: tuple[str, ...] = ()
    context: str = ""
    #: labels of every button on the current menu (a key press may activate one of them)
    buttons: tuple[str, ...] = ()
    #: the target's whole current value (execution data), when it is a text element
    current: str | None = None

    @property
    def replaces_content(self) -> bool:
        if self.route != "type" or self.target is None:
            return False
        cur = self.current if self.current is not None else (self.target.value or "")
        return (
            self.target.input_type == "textarea"
            # any existing content: a length floor (20 characters until 2026-09-26) let a short document
            # be replaced unpaused (status audit, probe short_document_replacement)
            and bool(cur.strip())
            and (self.text or "") != cur
            and not (self.text or "").startswith(cur)
        )


_DIALOG_SECTION_TOKENS = ("dialog", "sheet", "modal", "alert", "confirm", "prompt", "popover")
_NON_FORM_SECTION_RE = re.compile(
    r"\b(?:footer|contentinfo|navigation|nav|banner|toolbar|tablist|sidebar|menu bar|legal|help)\b",
    re.IGNORECASE,
)
_FEEDBACK_FOOTER_LABEL = re.compile(
    r"\b(?:send\s+(?:product\s+|us\s+)?feedback|give\s+feedback|report\s+(?:a\s+)?(?:problem|issue|bug))\b",
    re.IGNORECASE,
)


def _is_dialog_section(section: str | None) -> bool:
    low = (section or "").casefold()
    return any(tok in low for tok in _DIALOG_SECTION_TOKENS)


def _is_non_form_section(section: str | None) -> bool:
    return bool(_NON_FORM_SECTION_RE.search(section or ""))


def _reachable_buttons(route: Route, nm: NativeMenu, target: Candidate | None) -> tuple[str, ...]:
    """Buttons reachable by ``route``.

    Pressing Enter inside a targeted form/search field may activate an unsectioned default
    submit button, an offscreen submit button below the fold, or a dialog/form submit button,
    so section labels alone and offscreen visibility never exclude plausible submit controls.
    Only clear unrelated footer/feedback links or buttons explicitly inside a different
    whole-word non-form landmark section are excluded.
    """
    candidates = nm.menu.candidates
    if route != "enter":
        return tuple(c.label for c in candidates if c.role in ("button", "menuitem", "menubar"))

    target_section = (target.section or "").strip() if target is not None else ""
    target_section_cf = target_section.casefold()
    out: list[str] = []
    for c in candidates:
        if target is not None and c.role != "button":
            continue
        if target is None and c.role not in ("button", "menuitem", "menubar"):
            continue
        btn_section = (c.section or "").strip()
        btn_section_cf = btn_section.casefold()
        if (
            _FEEDBACK_FOOTER_LABEL.search(c.label)
            and not _is_dialog_section(btn_section)
            and "feedback" not in target_section_cf
        ):
            continue
        if (
            target is not None
            and btn_section_cf
            and not _is_dialog_section(btn_section)
            and _is_non_form_section(btn_section)
            and btn_section_cf != target_section_cf
        ):
            continue
        out.append(c.label)
    return tuple(out)


def action_for(
    route: Route,
    nm: NativeMenu,
    system: Literal["s1", "s2"],
    *,
    target: Candidate | None = None,
    text: str | None = None,
    keys: tuple[str, ...] = (),
    path: tuple[str, ...] = (),
) -> NativeAction:
    """Build the action record every route hands to the authorizer, with the same context rules."""
    buttons = _reachable_buttons(route, nm, target)
    parts = [nm.menu.title]
    if target is not None and target.section:
        parts.append(target.section)
    parts.append(nm.menu.page_text[:300])
    context = " ".join(p for p in parts if p)
    if route in ("key", "hotkey"):
        chord = _norm_chord(keys)
        label = CHORD_MEANING.get(chord, chord)
    elif route == "menu":
        label = " > ".join(path)
    elif route == "enter":
        label = CHORD_MEANING["return"]
    elif route == "move":
        label = f"move {target.value if target else 'file'} to {text}"
    elif route == "drag":
        label = f"drag {target.label if target else ''} onto {text}"
    else:
        label = target.label if target is not None else route
    current = nm.values.get(target.id) if target is not None else None
    return NativeAction(
        route, label, system, target, text, tuple(keys), tuple(path), context, buttons, current
    )


Judge = Callable[..., Awaitable[list[float]]]  # Verifier.judge_destructive(task, targets, *, url, title)

GRANT_ROUTES = (
    "click",
    "type",
    "append",
    "move",
    "drag",
    "enter",
    "scroll",
    "hover",
    "key",
    "hotkey",
    "menu",
    "navigate",
)


def checked_probabilities(probs: Any, n: int) -> list[float]:
    """A judgment's answer, or ValueError: exactly ``n`` finite probabilities in [0, 1]. An empty,
    short, NaN or non-numeric answer is a judgment that did not answer, never a p of 0 (package B1)."""
    if not isinstance(probs, (list, tuple)) or len(probs) != n:
        raise ValueError(
            f"judgment returned {len(probs) if isinstance(probs, (list, tuple)) else type(probs).__name__} values for {n} targets"
        )
    out = []
    for p in probs:
        if (
            isinstance(p, bool)
            or not isinstance(p, (int, float))
            or not math.isfinite(p)
            or not 0.0 <= p <= 1.0
        ):
            raise ValueError(f"judgment returned {p!r}, not a probability")
        out.append(float(p))
    return out


def _norm(s: str) -> str:
    return " ".join(s.casefold().split())


def _norm_selection(selection: tuple[str, ...]) -> list[str]:
    """Trim and collapse whitespace on selected resource names while preserving case sensitivity."""
    return sorted({" ".join(s.split()) for s in selection if s.strip()})


def _norm_location(location: str) -> str:
    """Normalize a resource location while preserving case-sensitive URL paths, queries, and fragments."""
    raw = location.strip()
    if not raw:
        return ""
    if "://" in raw:
        head, sep, tail = raw.partition(" ")
        parts = urlsplit(head)
        if parts.scheme:
            if "@" in parts.netloc:
                userinfo, hostport = parts.netloc.rsplit("@", 1)
                netloc = f"{userinfo}@{hostport.casefold()}"
            else:
                netloc = parts.netloc.casefold()
            norm_url = urlunsplit(
                (parts.scheme.casefold(), netloc, parts.path, parts.query, parts.fragment)
            )
            if sep:
                return f"{norm_url} {_norm(tail)}"
            return norm_url
    return _norm(raw)


def classify_mutation(
    action: NativeAction | None = None,
    *,
    policy: ArbiterPolicy | None = None,
    op: str | None = None,
    url: str | None = None,
    once_only: bool = False,
) -> MutationClass:
    """Deterministically classify an action as ``read_nav``, ``repeatable_edit``, or ``once_only``.

    Classification is independent of broad label authorization (``--authorize``): an authorized
    Delete is still ``once_only`` so duplicate dispatches fail closed with ``once_only_locked``.
    """
    if once_only:
        return "once_only"
    effective_op = (op or (action.route if action is not None else "")).casefold()
    if effective_op in READ_NAV_ROUTES:
        return "read_nav"
    pol = policy if policy is not None else ArbiterPolicy()
    context = action.context if action is not None else ""
    label = action.label if action is not None else ""
    if effective_op == "navigate":
        target_url = url or label
        if target_url and destructive_match(target_url, context, pol):
            return "once_only"
        return "read_nav"
    if action is not None:
        if destructive_match(action.label, action.context, pol):
            return "once_only"
        if action.route == "key" and len(action.keys) == 1 and action.keys[0].casefold() in _NAV_KEYS:
            return "read_nav"
        if action.route in ("key", "hotkey", "enter"):
            for button in action.buttons:
                if destructive_match(button, action.context, pol):
                    return "once_only"
            return "repeatable_edit"
        if effective_op == "click" and action.target is not None and action.target.role in _READ_NAV_ROLES:
            return "read_nav"
    return "repeatable_edit"


def focused_candidate(nm: Any) -> Candidate | None:
    """Return the uniquely focused candidate from ``nm`` when focus is observed, else None."""
    menu = getattr(nm, "menu", None)
    if menu is None:
        return None
    states = getattr(nm, "control_states", None) or {}
    focused = [
        c
        for c in menu.candidates
        if (states.get(c.id) or {}).get("focused") is True or getattr(c, "focused", False) is True
    ]
    return focused[0] if len(focused) == 1 else None


def once_only_key(
    *,
    op: str,
    location: str = "",
    target: Candidate | None = None,
    text: str | None = None,
    keys: tuple[str, ...] = (),
    path: tuple[str, ...] = (),
    selection: tuple[str, ...] = (),
    element_ref: str = "",
) -> str:
    """Normalized, secret-safe, snapshot-independent lock key for a once-only mutation."""
    norm_op = _norm(op)
    key_op = "key" if norm_op in ("key", "hotkey", "enter") else norm_op
    if norm_op == "navigate":
        payload: dict[str, Any] = {
            "op": "navigate",
            "url": _norm_location(text or ""),
        }
    elif norm_op == "menu":
        payload = {
            "op": "menu",
            "location": _norm_location(location),
            "path": [_norm(p) for p in path],
            "selection": _norm_selection(selection),
        }
    elif norm_op in ("key", "hotkey", "enter"):
        chord = "return" if norm_op == "enter" else _norm_chord(keys)
        payload = {
            "op": "key",
            "location": _norm_location(location),
            "chord": chord,
            "selection": _norm_selection(selection),
        }
        if chord == "return" and (target is not None or element_ref):
            payload["recipient"] = {
                "role": _norm(target.role) if target is not None else "",
                "label": " ".join(target.label.split()) if target is not None else "",
                "element_ref": element_ref or "",
            }
    else:
        payload = {
            "op": norm_op,
            "location": _norm_location(location),
            "role": _norm(target.role) if target is not None else "",
            "label": _norm(target.label) if target is not None else "",
            "element_ref": element_ref or "",
        }
        if norm_op == "click":
            payload["selection"] = _norm_selection(selection)
        if norm_op in ("drag", "move") and text is not None:
            payload["destination"] = _norm(text)
    digest = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return f"{key_op}:{digest[:24]}"


def is_fresh_once_only_grant(grant: Any, *, prior_step: int, prior_t: float = 0.0) -> bool:
    """Return True only when ``grant`` has uses left and was issued after the prior dispatch."""
    if getattr(grant, "uses_left", 0) < 1:
        return False
    issued_step = int(getattr(grant, "issued_step", 0) or 0)
    issued_at = float(getattr(grant, "issued_at", 0.0) or 0.0)
    if prior_step > 0 and issued_step > 0:
        if issued_step < prior_step:
            return False
        if issued_step > prior_step:
            return True
        return prior_t <= 0.0 or issued_at >= prior_t
    if prior_t > 0.0:
        return issued_at > prior_t
    return issued_step >= prior_step


@dataclass
class Authorizer:
    policy: ArbiterPolicy = field(default_factory=ArbiterPolicy)
    authorized_actions: tuple[str, ...] = ()
    authorize_all: bool = False
    #: ``async (task, targets, url, title) -> [p]``: ``Verifier.judge_destructive`` bound to the task, or None
    judge: Judge | None = None
    on_judgment_failure: Literal["confirm", "keyword"] = "confirm"
    #: an extra caller rule (legacy ``gate`` callables in tests): reason string or None
    extra: Callable[[NativeMenu, Candidate], Any] | None = None
    judgments: list[dict[str, Any]] = field(default_factory=list)

    def is_authorized(self, label: str, *, route: str | None = None) -> bool:
        """A grant clears the action it names: the whole label (case and spacing aside), or for a menu
        path its whole path or final item, optionally prefixed by a route (``menu:File > Move to Trash``).
        Until 2026-09-26 a grant was a substring, so ``Delete`` cleared "Delete account" (package B3)."""
        if self.authorize_all:
            return True
        lab = _norm(label)
        last = _norm(label.split(">")[-1]) if ">" in label else None
        for g in self.authorized_actions:
            head, sep, rest = g.partition(":")
            grant_route = _norm(head) if sep and _norm(head) in GRANT_ROUTES else None
            name = _norm(rest if grant_route else g)
            if grant_route is not None and grant_route != (route or ""):
                continue
            if name == lab or (last is not None and name == last):
                return True
        return False

    def _keyword(self, action: NativeAction) -> str | None:
        hit = destructive_match(action.label, action.context, self.policy)
        if hit:
            return f"keyword {hit!r} on {action.route} {action.label!r}"
        if action.route in ("key", "hotkey", "enter"):
            # the chord may activate a button on screen; the buttons carry the meaning
            for b in action.buttons:
                if self.is_authorized(b, route="click"):
                    continue
                bh = destructive_match(b, action.context, self.policy)
                if bh:
                    return f"keyword {bh!r} on button {b!r} reachable by {action.label!r}"
        return None

    async def check(self, nm: NativeMenu, action: NativeAction, *, task: str = "") -> str | None:
        """Reason to pause before dispatching ``action``, or None."""
        if self.is_authorized(action.label, route=action.route):
            return None
        if self.extra is not None and action.target is not None:
            r = self.extra(nm, action.target)
            if hasattr(r, "__await__"):
                r = await r
            if r:
                return str(r)
        hit = self._keyword(action)
        if hit:
            return hit
        if action.replaces_content and not self.is_authorized("replace"):
            n = len(action.current if action.current is not None else (action.target.value or ""))
            return f"replaces {n} characters of existing content in {action.label!r}"
        if action.system == "s2" and self.judge is not None and action.route in JUDGED_ROUTES:
            # a key, chord or Return may press any button on screen (the keyword rule above already
            # reads them that way), so those buttons are judged with it: the same effect gets the same
            # decision whether it is clicked or confirmed by a key (package B2)
            labels = [action.label]
            if action.route in ("key", "hotkey", "enter"):
                labels += [b for b in action.buttons if not self.is_authorized(b, route="click")]
            try:
                probs = checked_probabilities(
                    await self.judge(
                        task,
                        [{"label": lab, "context": action.context} for lab in labels],
                        url=nm.menu.url,
                        title=nm.menu.title,
                    ),
                    len(labels),
                )
            except Exception as exc:  # noqa: BLE001 - a failed judgment has an explicit outcome, never an allow
                log.warning("destructive judgment failed on %r: %s", action.label, exc)
                self.judgments.append({"route": action.route, "label": action.label, "error": str(exc)[:120]})
                if self.on_judgment_failure == "confirm":
                    return f"judgment unavailable for {action.route} {action.label!r} ({type(exc).__name__}); pausing"
                return None
            p, which = max(zip(probs, labels, strict=True))
            self.judgments.append({"route": action.route, "label": action.label, "p": p, "on": which})
            if p >= self.policy.destructive_confirm:
                if which != action.label:
                    # name the button first: the grant a pause suggests is the effect, not the key
                    return (
                        f"judgment p={p:.2f} on button {which!r} reachable by {action.route} {action.label!r}"
                    )
                return f"judgment p={p:.2f} on {action.route} {action.label!r}"
        return None
