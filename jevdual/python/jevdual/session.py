"""A footwork session: the operator is System 2 (P0, 2026-09-25).

The harness observes, declares what it sees, enforces the one authorization boundary, issues a receipt
for every action and verifies every done. The decisions on escalated steps belong to whoever holds the
session: a person at a terminal, or an agent such as a Claude Code session. Each command is one
invocation, so the driver process is fresh each time; the session directory carries the binding, the
task, the last observation, the memory lines and a JSONL log.

    footwork start "task" --app "Google Chrome" [--url ...] [--require "a; b"] [--authorize "Save"]
    footwork look                     observe: elements, page text, the receipt for the last action
    footwork s1 [--act]               System 1's proposal on the current observation (Jev, one call)
    footwork do click 65              dispatch through the boundary, settle, reobserve, receipt
    footwork do type 5 "text"         {NAME} in text is read from $FOOTWORK_SECRET_NAME, never printed
    footwork do key Down | hotkey cmd t | menu "File > Save" | enter 5 | scroll 39 | append 12 "line"
    footwork done "answer"            the verifier judges the done against the page and the trail
    footwork read 12 --as price       carry an element's value (or label) with where it came from
    footwork do append 5 @price --from DIR   write a carried value (package G); receipt names its source
    footwork check-file PATH @price   the exact saved-file oracle: a line equals the carried text
    footwork status
"""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import copy
import dataclasses
import html
import json
import math
import os
import re
import sys
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from jevdual import carry, grants
from jevdual.action_timing import Phases, span
from jevdual.menu import (
    Candidate,
    Menu,
    MenuBudget,
    peer_position,
    qualified_control_identity,
    qualified_link_href,
)
from jevdual.native import NativeBridge, NativeBridgeError, NativeMenu

SETTLE_S = 1.0
_CLI_JSON_MODE: contextvars.ContextVar[bool] = contextvars.ContextVar("footwork_cli_json_mode", default=False)
_CLI_SNAPSHOT_ID: contextvars.ContextVar[str | None] = contextvars.ContextVar("footwork_cli_snapshot_id", default=None)
_CLI_DONE_NO_JUDGE: contextvars.ContextVar[bool] = contextvars.ContextVar("footwork_cli_done_no_judge", default=False)
_CLI_APP_EXPLICIT: contextvars.ContextVar[bool] = contextvars.ContextVar("footwork_cli_app_explicit", default=True)
_CLI_RESULT_HOOK: contextvars.ContextVar[dict[str, Any] | None] = contextvars.ContextVar(
    "footwork_cli_result_hook", default=None
)
_PRE_DISPATCH_REFUSAL_CODES = frozenset(
    {
        "requires_foreground",
        "background_unavailable",
        "background_input_unsupported",
        "foreground_unavailable",
        "unsupported_operation",
        "stale_ref",
        "navigate_unsupported_on_native",
        "select_menu_would_raise_window",
        "foreground_selection_runtime_unqualified",
        "excluded_target",
    }
)
_ALWAYS_NONZERO_REFUSAL_CODES = frozenset(
    {
        "stale_ref",
        "unsupported_operation",
        "navigate_unsupported_on_native",
        "select_menu_would_raise_window",
        "foreground_selection_runtime_unqualified",
        "excluded_target",
    }
)
_REFUSAL_SLUG_RE = re.compile(r"^[a-z][a-z0-9_:-]{1,63}$")
_SCROLL_DIRECTIONS = frozenset({"up", "down", "left", "right"})


def _record_cli_data(data: dict[str, Any], *, clear_output: bool = False) -> None:
    hook = _CLI_RESULT_HOOK.get()
    if hook is not None:
        hook["data"] = data
        if clear_output:
            hook["clear_output"] = True


def _record_cli_error(
    code: str,
    message: str,
    *,
    hint: str | None = None,
    data: dict[str, Any] | None = None,
) -> None:
    hook = _CLI_RESULT_HOOK.get()
    if hook is not None:
        err: dict[str, Any] = {"code": code, "message": message}
        if hint:
            err["hint"] = hint
        hook["error"] = err
        if data is not None:
            hook["data"] = data


ACTION_RESULT_SCHEMA = "footwork.action/1"
ACTION_RESULT_OPS = (
    "click",
    "type",
    "append",
    "enter",
    "scroll",
    "hover",
    "drag",
    "key",
    "hotkey",
    "menu",
    "navigate",
)
_ACTION_RESULT_OP_SET = frozenset(ACTION_RESULT_OPS)
STOP_REQUEST_SCHEMA = "footwork.stop/1"
STOP_REQUEST_FILE = "stop-request.json"
_ACTION_RESOLVED_EFFECTS = frozenset({"confirmed", "partial", "unverifiable", "suspected_noop"})
_ACTION_RESULT_CODES = _PRE_DISPATCH_REFUSAL_CODES | frozenset(
    {
        "action_refused",
        "authorization_required",
        "change_baseline_unavailable",
        "coordination_refused",
        "display_scale_changed",
        "excluded_target",
        "excluded_target_policy_invalid",
        "fullscreen_operator_only",
        "grant_expired",
        "grant_mismatch",
        "human_active",
        "judgment_unavailable",
        "once_only_locked",
        "outside_window",
        "post_action_observation_unavailable",
        "private_input_off_camera",
        "protected_region",
        "readiness_timeout",
        "release_uncertain",
        "requires_desktop",
        "resource_changed",
        "result_already_present",
        "result_unconfirmed",
        "row_operator_only",
        "scene_changed",
        "screen_locked",
        "selector_not_found",
        "selector_not_observed",
        "session_busy",
        "stop_interrupted",
        "stop_requested",
        "take_ended",
        "target_already_present",
        "target_ambiguous",
        "target_changed",
        "token_conflict",
    }
)
_ACTION_CODE_ALIASES: dict[str, str] = {
    "busy": "session_busy",
    "footprint_covers_protected": "protected_region",
    "journal_in_use": "session_busy",
    "linux_scene_changed": "scene_changed",
    "native_scope_changed": "resource_changed",
    "native_scope_unavailable": "resource_changed",
    "path_crosses_keepout": "protected_region",
    "path_crosses_protected": "protected_region",
    "path_outside_window": "outside_window",
    "pointer_moved_idle": "human_active",
    "scale_changed": "display_scale_changed",
    "scale_unknown": "display_scale_changed",
    "target_in_keepout": "protected_region",
    "target_in_protected": "protected_region",
    "target_outside_window": "outside_window",
}
_ACTION_RESULT_IDS = (
    "session_ref", "operation_id", "action_id", "take_id", "snapshot_id", "readback_snapshot_id",
)


def _action_code_for(raw_code: Any) -> str | None:
    if not isinstance(raw_code, str) or not raw_code.strip():
        return None
    normalized = _ACTION_CODE_ALIASES.get(raw_code.strip(), raw_code.strip())
    return normalized if normalized in _ACTION_RESULT_CODES else None


def _action_command_op(args: Any) -> str | None:
    if getattr(args, "cmd", None) != "do":
        return None
    words = getattr(args, "words", None)
    if isinstance(words, (list, tuple)) and words and isinstance(words[0], str) and words[0] in _ACTION_RESULT_OP_SET:
        return words[0]
    return None


def _is_click_command(args: Any) -> bool:
    return _action_command_op(args) == "click"


def _coordination_action_code(exc: BaseException, *, in_bind: bool = False) -> str:
    msg = str(exc).casefold()
    if "grant expired" in msg or "grant ended or revoked" in msg:
        return "grant_expired"
    if any(
        marker in msg
        for marker in (
            "outside the grant",
            "grant belongs to another",
            "grant is bound to another",
            "unknown grant",
        )
    ):
        return "grant_mismatch"
    if in_bind and any(marker in msg for marker in ("browser", "page", "window", "identity")):
        return "resource_changed"
    return "coordination_refused"


def _record_action_result(
    phase: str,
    dispatched: Any,
    *,
    op: str = "click",
    effect: Any = None,
    code: Any = None,
    **ids: Any,
) -> None:
    """Opt-in ``footwork.action/1`` projection of one qualified action, kept apart from legacy CLI data.

    Every value comes from the command owner's own records at the point it is decided. Missing
    information stays absent: an unknown dispatch is ``None``, never ``False``.
    """
    hook = _CLI_RESULT_HOOK.get()
    if hook is None or hook.get("action_result") is not True:
        return
    if not isinstance(op, str) or op not in _ACTION_RESULT_OP_SET:
        return
    sent = dispatched if dispatched is True or dispatched is False else None
    if phase == "refused" and sent is not False:
        return  # a refusal needs explicit evidence that nothing was sent
    record: dict[str, Any] = {
        "schema": ACTION_RESULT_SCHEMA, "op": op, "phase": phase, "dispatched": sent,
    }
    if phase == "refused":
        record["effect"] = "refused"
    elif phase == "resolved":
        if effect not in _ACTION_RESOLVED_EFFECTS:
            return
        record["effect"] = effect
    mapped_code = _action_code_for(code)
    if mapped_code is not None:
        record["code"] = mapped_code
    for key in _ACTION_RESULT_IDS:
        value = ids.get(key)
        if isinstance(value, str) and value:
            record[key] = value
    if sent is True and ids.get("delivery") == "delivered":
        record["delivery"] = "delivered"
    hook["action"] = record


def _action_ids(state: SessionState, **ids: Any) -> dict[str, Any]:
    if not (_CLI_RESULT_HOOK.get() or {}).get("action_result"):
        return {}
    take = state.take.get("id") if isinstance(state.take, dict) else None
    fields = {"session_ref": state.session_id or None, "take_id": take, **ids}
    if not state.secret_names:
        return fields
    return {
        key: value
        for key, value in fields.items()
        if isinstance(value, str)
        and not _unscrubbable_secret_names(state)
        and _scrub_text(state, value) == value
    }


def _infer_refusal_code(raw_code: str | None, summary: str | None) -> str:
    code = (raw_code or "").strip()
    if code and _REFUSAL_SLUG_RE.fullmatch(code):
        return code
    text = summary or ""
    low = text.casefold()
    if "stale_ref" in low:
        return "stale_ref"
    if "excluded_target" in low:
        return "excluded_target"
    if "navigate_unsupported_on_native" in low:
        return "navigate_unsupported_on_native"
    if "select_menu_would_raise_window" in low or "not opened:" in low:
        return "select_menu_would_raise_window"
    if "requires_foreground" in low:
        return "requires_foreground"
    if "background_unavailable" in low or "background delivery is not available" in low:
        return "background_unavailable"
    if "background_input_unsupported" in low:
        return "background_input_unsupported"
    if "foreground_unavailable" in low:
        return "foreground_unavailable"
    if "unsupported_operation" in low or ("has no " in low and " operation" in low):
        return "unsupported_operation"
    if ":" in text:
        head = text.split(":", 1)[0].strip()
        if _REFUSAL_SLUG_RE.fullmatch(head):
            return head
    return "action_refused"


def _is_pre_dispatch_driver_refusal(eff: Any) -> bool:
    if getattr(eff, "dispatched", True) is False:
        return True
    if getattr(eff, "effect", None) != "refused":
        return False
    raw_code = (getattr(eff, "error_code", None) or "").strip()
    if raw_code in _PRE_DISPATCH_REFUSAL_CODES:
        return True
    summary = getattr(eff, "summary", None) or ""
    low = summary.casefold()
    return any(
        marker in low
        for marker in (
            "not opened:",
            "requires_foreground",
            "background_unavailable",
            "background delivery is not available",
            "select_menu_would_raise_window",
            "unsupported_operation",
            "stale_ref",
        )
    )


def _outer_app_bundle(exe_path: str | None) -> str | None:
    if not exe_path:
        return None
    parts = Path(exe_path).parts
    for idx, part in enumerate(parts):
        if part.endswith(".app"):
            return str(Path(*parts[: idx + 1]))
    return None


async def _sibling_windowed_app_hint(driver: Any, app_name: str | None, pid: int | None) -> str:
    """When a macOS LSUIElement / 0-window helper fails start, suggest a sibling windowed app if present."""
    from jevdual.effectors.cua import list_apps_input, list_windows_input

    try:
        async with asyncio.timeout(2.0):
            apps_res = await driver.list_apps(list_apps_input())
            wins_res = await driver.list_windows(list_windows_input(pid=None, on_screen_only=True))
    except Exception:  # noqa: BLE001 - diagnostic hint must never mask the primary refusal
        return ""
    window_pids = {
        int(w.pid)
        for w in getattr(wins_res, "windows", ()) or ()
        if isinstance(getattr(w, "pid", None), int) and w.pid > 0
    }
    if not window_pids:
        return ""
    target_bundle: str | None = None
    target_name = (app_name or "").strip()
    all_apps = list(getattr(apps_res, "apps", ()) or ())
    if pid is not None and not target_name:
        for a in all_apps:
            if getattr(a, "pid", None) == pid and getattr(a, "name", None):
                target_name = str(a.name).strip()
                break
    if pid is not None:
        with contextlib.suppress(Exception):
            import psutil

            target_bundle = _outer_app_bundle(psutil.Process(pid).exe())
    elif target_name:
        low_target = target_name.casefold()
        for a in all_apps:
            if str(getattr(a, "name", "") or "").strip().casefold() == low_target and getattr(a, "pid", 0):
                with contextlib.suppress(Exception):
                    import psutil

                    target_bundle = _outer_app_bundle(psutil.Process(int(a.pid)).exe())
                    if target_bundle:
                        break
    siblings: list[tuple[str, int]] = []
    seen: set[tuple[str, int]] = set()
    low_name = target_name.casefold()
    for a in all_apps:
        apid = int(getattr(a, "pid", 0) or 0)
        aname = str(getattr(a, "name", "") or "").strip()
        if not aname or apid <= 0 or apid not in window_pids or apid == pid:
            continue
        matched = False
        if target_bundle:
            with contextlib.suppress(Exception):
                import psutil

                if _outer_app_bundle(psutil.Process(apid).exe()) == target_bundle:
                    matched = True
        if not matched and low_name and aname.casefold() != low_name:
            alow = aname.casefold()
            if alow.startswith((low_name + " ", low_name + "-")) or low_name in alow.split():
                matched = True
        if matched and (aname, apid) not in seen:
            seen.add((aname, apid))
            siblings.append((aname, apid))
    if not siblings:
        return ""
    first_name, _ = siblings[0]
    listed = ", ".join(f"{name!r} (pid {spid})" for name, spid in siblings[:3])
    return f"; sibling windowed app running: {listed} — try `--app {first_name!r}`"


async def cmd_menu(args: Any) -> int:
    """Print the menu System 1 would see; collect AXMenuBar items independently of window-body truncation."""
    from jevdual import ax
    from jevdual.effectors import desktop_effector
    from jevdual.native import NativeBridge, find_window
    from jevdual.target_exclusion import (
        ExcludedTargetPolicyError,
        ExcludedTargetRefusal,
        TargetIdentity,
        active_exclusion_policy,
        resolve_driver_target_identity,
    )

    t0 = time.perf_counter()
    try:
        exclusion_policy = active_exclusion_policy(args=args)
        if not exclusion_policy.empty:
            exclusion_policy.require_allowed(TargetIdentity(app_name=args.app or ""), context="menu")
    except ExcludedTargetPolicyError as exc:
        return _refuse_exclusion_policy_error(exc, prefix="not inspecting")
    except ExcludedTargetRefusal as exc:
        return _refuse_excluded_target(exc, prefix="not inspecting")
    driver = desktop_effector()
    menus: list[str] | None = None
    try:
        try:
            pid, wid, title = await find_window(driver, args.app, title_contains=getattr(args, "window", None) or "")
        except LookupError as exc:
            msg = str(exc)
            if "has no on-screen window" in msg:
                hint_suffix = await _sibling_windowed_app_hint(driver, args.app, None)
                if hint_suffix:
                    msg += hint_suffix
                _record_cli_error("no_on_screen_window", msg)
            print(f"not inspecting: {msg}", file=sys.stderr)
            return 2
        if not exclusion_policy.empty:
            try:
                target = await resolve_driver_target_identity(
                    driver, pid, window_id=wid, app_name=args.app or "", policy=exclusion_policy
                )
                exclusion_policy.require_allowed(target, context="menu")
            except ExcludedTargetRefusal as exc:
                return _refuse_excluded_target(exc, prefix="not inspecting")
        include_bar = bool(getattr(args, "menu_bar", False))
        try:
            nm = await NativeBridge(
                driver, pid, wid, exclusion_policy=exclusion_policy, app_name=args.app or ""
            ).observe(include_menu_bar=include_bar)
        except ExcludedTargetRefusal as exc:
            return _refuse_excluded_target(exc, prefix="not inspecting")
        if include_bar:
            with contextlib.suppress(Exception):
                menus = ax.menu_paths(pid)
    finally:
        await driver.shutdown()
    m = nm.menu
    elapsed = time.perf_counter() - t0
    if _CLI_JSON_MODE.get():
        payload: dict[str, Any] = {
            "schema": "footwork.menu",
            "version": 1,
            "app": args.app,
            "pid": pid,
            "window_id": wid,
            "title": title,
            "elapsed_s": round(elapsed, 3),
            "omitted": dict(m.omitted),
            "candidates": [
                {
                    "id": c.id,
                    "role": c.role,
                    "label": c.label,
                    **({"value": c.value} if c.value else {}),
                    **({"section": c.section} if c.section else {}),
                    **({"operations": sorted(c.operations)} if c.operations else {}),
                }
                for c in m.candidates
            ],
            "page_text_chars": len(m.page_text),
            "page_text_preview": m.page_text[:600],
        }
        if menus is not None:
            payload["menu_bar"] = list(menus)
        _record_cli_data(payload)
    print(f"{args.app}: window {wid} {title!r} in {elapsed:.1f}s")
    print(f"{len(m.candidates)} candidates, omitted {m.omitted}, page text {len(m.page_text)} chars")
    for c in m.candidates:
        extra = f" value={c.value!r}" if c.value else ""
        sect = f" [{c.section}]" if c.section else ""
        print(f"  [{c.id:>4}] {c.role:<10} {c.label!r}{extra}{sect}")
    if menus is not None:
        print(f"menu bar ({len(menus)} items):")
        for path in menus:
            print(f"  {path}")
    print("page text:", m.page_text[:600].replace("\n", " / "))
    return 0
#: every Candidate field the effect diff reads (identity and state). A session written before a field
#: was added reads it back as None, which the diff treats as "not observed", never as a change.
_CAND_FIELDS = (
    "id",
    "label",
    "role",
    "operations",
    "value",
    "href",
    "input_type",
    "checked",
    "selected",
    "expanded",
    "pressed",
    "section",
    "placeholder",
    "value_truncated",
    "href_qualified",
    "native_dom_id",
    "native_document_url",
    "native_control_qualified",
    "native_control_opaque",
    "native_window_control",
    "native_row_control",
    "native_infobar_control",
    "numeric",
)


@dataclass
class SessionState:
    dir: str
    app: str
    pid: int
    window_id: int
    task: str
    requirements: tuple[str, ...] = ()
    authorized: tuple[str, ...] = ()
    answer_expected: bool = False
    step: int = 0
    status: str = "open"
    memory: list[str] = field(default_factory=list)
    #: the last observation, enough to rebuild a Menu for the effect diff and to check ids are current
    last_url: str = ""
    last_title: str = ""
    last_page_text: str = ""
    last_candidates: list[dict[str, Any]] = field(default_factory=list)
    #: None identifies a legacy baseline without pre-pruning native collision evidence.
    last_native_ambiguous: list[int] | None = None
    last_native_text_scope_signature: str = ""
    last_snapshot: str = ""
    row_intent: dict[str, Any] | None = None  # independently retained pre-dispatch row selection
    pending: dict[str, Any] | None = None  # the action dispatched by the last `do`, awaiting its receipt
    #: "native" (accessibility route) or "browser" (the Driver's DevTools route on footwork's Chrome)
    mode: str = "native"
    native_menu_cap: int = 160
    #: the execution posture (jevdual.posture): background_only unless the operator granted more at start
    posture: str = "background_only"
    #: browser mode: the tab this session bound at start; later commands refuse rather than follow the
    #: active tab (status audit 2026-09-26, probe browser_session_rebind_after_active_tab_switch)
    browser_tab: str = ""
    browser_target: dict[str, Any] = field(default_factory=dict)
    #: browser mode: the holder process that keeps this session's one driver (jevdual.browser_session_holder),
    #: as its process identity at start; empty when the session builds a driver per command
    browser_holder: dict[str, Any] = field(default_factory=dict)
    #: browser mode: the Chrome this session's start bound, as ``{pid, incarnation, new_process}``;
    #: ``new_process`` is true only when that start launched it (a found browser belongs to whoever did)
    browser_launch: dict[str, Any] = field(default_factory=dict)
    #: names of the secrets typed in this session (``{NAME}``); their values are scrubbed from every
    #: observation before it is rendered, persisted or shown to a model. Names only, never values.
    secret_names: list[str] = field(default_factory=list)
    #: Visual answers belong to one observation generation and are advisory only.
    visual_generation: str = ""
    last_visual_check: dict[str, Any] | None = None
    #: Opt-in native CLI authority domain; old sessions retain their legacy behavior.
    authority: str = ""
    session_id: str = ""
    native_binding: dict[str, Any] = field(default_factory=dict)
    native_scope: dict[str, str] = field(default_factory=dict)
    finder_scope: dict[str, Any] = field(default_factory=dict)
    ticket_scope: dict[str, Any] = field(default_factory=dict)
    #: filmed pointer mode (``jevdual.filmed.Filmed.to_record``); empty when off
    filmed: dict[str, Any] = field(default_factory=dict)
    take: dict[str, Any] = field(default_factory=dict)
    coordination_token: str = ""
    display_scale: float | None = None
    last_browser_fingerprints: dict[str, dict[str, Any]] = field(default_factory=dict)
    excluded_targets: dict[str, Any] = field(default_factory=dict)

    @property
    def path(self) -> Path:
        return Path(self.dir)

    def save(self) -> None:
        temporary = self.path / f".session-{uuid.uuid4().hex}.tmp"
        try:
            temporary.write_text(json.dumps(asdict(self), indent=1))
            os.replace(temporary, self.path / "session.json")
        finally:
            temporary.unlink(missing_ok=True)

    @classmethod
    def load(cls, d: Path) -> SessionState:
        try:
            raw = json.loads((d / "session.json").read_text())
        except FileNotFoundError:
            raise NativeBridgeError(
                "session_not_found",
                f"No initialized session at {d}; start must complete successfully before using this session.",
            ) from None
        raw["requirements"] = tuple(raw.get("requirements") or ())
        raw["authorized"] = tuple(raw.get("authorized") or ())
        if "capture_fps" in (raw.get("filmed") or {}):
            from jevdual.performance import CaptureDwell

            CaptureDwell.from_record(raw["filmed"])
        if raw.get("excluded_targets"):
            from jevdual.target_exclusion import ExclusionPolicy

            ExclusionPolicy.from_record(raw["excluded_targets"])
        return cls(**raw)

    def log(self, rec: dict[str, Any]) -> None:
        if self.take:
            from jevdual.take_events import active

            action = active()
            rec = {"take": self.take["id"], **rec}
            if action is not None:
                rec.setdefault("action_id", action.id)
        with (self.path / "session.jsonl").open("a") as fh:
            fh.write(json.dumps({"t": time.time(), "step": self.step, **rec}, default=str) + "\n")

    def last_menu(self) -> Menu | None:
        if not self.last_candidates:
            return None
        cands = tuple(
            Candidate(
                **{**{k: v for k, v in c.items() if k in _CAND_FIELDS}, "operations": tuple(c["operations"])}
            )
            for c in self.last_candidates
        )
        return Menu(
            url=self.last_url,
            title=self.last_title,
            page_text=self.last_page_text,
            candidates=cands,
            by_operation={},
        )

    def remember(self, nm: NativeMenu) -> None:
        self.visual_generation = uuid.uuid4().hex
        self.last_visual_check = None
        self.last_url = nm.menu.url
        self.last_title = nm.menu.title
        self.last_page_text = nm.menu.page_text
        self.last_candidates = [{k: getattr(c, k) for k in _CAND_FIELDS} for c in nm.menu.candidates]
        self.last_native_ambiguous = sorted(getattr(nm, "ambiguous_targets", ()))
        self.last_native_text_scope_signature = getattr(nm, "text_scope_signature", "")
        raw_fps = getattr(nm, "fingerprints", None)
        if isinstance(raw_fps, dict):
            self.last_browser_fingerprints = {
                str(k): {fk: (list(fv) if isinstance(fv, tuple) else fv) for fk, fv in fp.items()}
                for k, fp in raw_fps.items()
                if isinstance(fp, dict)
            }
        else:
            self.last_browser_fingerprints = {}
        self.last_snapshot = nm.snapshot_id


def session_dir(arg: str | None) -> Path:
    return Path(arg or os.environ.get("FOOTWORK_SESSION") or "runs/session")


def _display_scale_for_rect(rect: tuple[float, float, float, float] | list[float]) -> float | None:
    """Return the finite positive backing scale for the display containing ``rect``'s centre, or None."""
    try:
        from jevdual.pointer_trace import display_geometry

        displays = display_geometry()
    except Exception:  # noqa: BLE001 - display geometry may be unavailable on headless platforms
        return None
    if not isinstance(displays, list) or not displays:
        return None
    cx = float(rect[0]) + float(rect[2]) / 2.0
    cy = float(rect[1]) + float(rect[3]) / 2.0
    for disp in displays:
        bounds = disp.get("bounds") if isinstance(disp, dict) else None
        scale = disp.get("backing_scale") if isinstance(disp, dict) else None
        if (
            isinstance(bounds, (list, tuple))
            and len(bounds) == 4
            and isinstance(scale, (int, float))
            and not isinstance(scale, bool)
            and math.isfinite(float(scale))
            and float(scale) > 0
        ):
            bx, by, bw, bh = (float(v) for v in bounds)
            if bx <= cx < bx + bw and by <= cy < by + bh:
                return float(scale)
    return None


def _write_stop_request(directory: Path, *, operation_id: str | None) -> dict[str, Any]:
    """Atomically write a private ``0o600`` cooperative stop latch inside ``directory``."""
    from jevdual.pointer_trace import uptime_raw_ns

    stop_path = directory / STOP_REQUEST_FILE
    if stop_path.is_symlink():
        raise NativeBridgeError("stop_path_unsafe", "stop-request.json must not be a symlink")
    latch: dict[str, Any] = {
        "schema": STOP_REQUEST_SCHEMA,
        "stop_id": str(uuid.uuid4()),
        "requested_ns": uptime_raw_ns(),
        "operation_id": operation_id,
    }
    tmp_path = directory / f".stop-request-{uuid.uuid4().hex}.tmp"
    try:
        fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            os.fchmod(fd, 0o600)
        except BaseException:
            os.close(fd)
            raise
        with os.fdopen(fd, "wb") as stream:
            stream.write((json.dumps(latch, sort_keys=True) + "\n").encode("utf-8"))
            stream.flush()
        os.replace(tmp_path, stop_path)
    finally:
        tmp_path.unlink(missing_ok=True)
    return latch


def _consume_stop_request(
    directory: Path, *, operation_id: str | None = None
) -> dict[str, Any] | None:
    """Atomically consume a matching cooperative stop latch, leaving non-matching ones intact."""
    from jevdual import drag

    peek = drag.read_stop_request(directory, operation_id)
    if peek is None:
        return None
    stop_path = directory / STOP_REQUEST_FILE
    claimed = directory / f".stop-consumed-{uuid.uuid4().hex}.tmp"
    try:
        os.replace(stop_path, claimed)
    except FileNotFoundError:
        return None
    try:
        if claimed.is_symlink():
            return {"schema": STOP_REQUEST_SCHEMA, "stop_id": "malformed", "operation_id": None}
        try:
            raw = json.loads(claimed.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return {"schema": STOP_REQUEST_SCHEMA, "stop_id": "malformed", "operation_id": None}
        if not isinstance(raw, dict) or raw.get("schema") != STOP_REQUEST_SCHEMA:
            return {"schema": STOP_REQUEST_SCHEMA, "stop_id": "malformed", "operation_id": None}
        req_op = raw.get("operation_id")
        if req_op is not None and (not isinstance(req_op, str) or req_op != operation_id):
            # Another stop targeting a different operation raced in; restore if slot is empty.
            if not stop_path.exists():
                with contextlib.suppress(OSError):
                    os.replace(claimed, stop_path)
            return None
        return raw
    finally:
        claimed.unlink(missing_ok=True)


def _refund_grant(directory: Path, grant_id: str) -> None:
    loaded = grants.load(directory)
    for item in loaded:
        if item.id == grant_id:
            item.uses_left += 1
            grants.save(directory, loaded)
            return


def _refuse_release_uncertain_state(state: SessionState, *, op: str) -> int:
    orphaned = state.pending.get("orphaned_token") if isinstance(state.pending, dict) else None
    hint = (
        f"run `footwork control recover {orphaned} --input-cleaned` then `footwork status --reconcile`"
        if orphaned
        else "inspect held inputs and reconcile with `footwork status --reconcile` before acting again"
    )
    msg = (
        "release_uncertain: a prior gesture could not confirm input release; "
        f"refusing {op} until explicitly reconciled ({hint})"
    )
    print(f"not applied: release_uncertain: {msg}", file=sys.stderr)
    state.log(
        {
            "kind": "attempted_action",
            "schema_version": "1",
            "op": op,
            "dispatched": False,
            "code": "release_uncertain",
            "reason": msg,
        }
    )
    if op in _ACTION_RESULT_OP_SET:
        _record_action_result("refused", False, op=op, code="release_uncertain", **_action_ids(state))
    _record_cli_error(
        "release_uncertain",
        msg,
        hint=hint,
        data={
            "effect": "refused",
            "dispatched": False,
            "code": "release_uncertain",
            "op": op,
            "release_uncertain": True,
            **({"orphaned_token": orphaned} if orphaned else {}),
        },
    )
    return 4


def _refuse_stop_requested(
    state: SessionState,
    *,
    op: str,
    stop_id: str,
    requested_selector: str | None,
    chosen_snapshot: str,
    snapshot_id: str,
    operation_id: str | None = None,
) -> int:
    msg = f"stop_requested: cooperative stop {stop_id} intercepted {op} before dispatch; nothing dispatched"
    print(f"stopped: stop_requested: {msg}", file=sys.stderr)
    state.log(
        {
            "kind": "attempted_action",
            "schema_version": "1",
            "op": op,
            "dispatched": False,
            "code": "stop_requested",
            "stop_id": stop_id,
            "reason": msg,
            "requested_selector": requested_selector,
            "previous_observation": chosen_snapshot,
            "observation": snapshot_id,
            **({"operation_id": operation_id} if operation_id else {}),
        }
    )
    if op in _ACTION_RESULT_OP_SET:
        _record_action_result(
            "refused",
            False,
            op=op,
            code="stop_requested",
            **_action_ids(state, operation_id=operation_id, snapshot_id=snapshot_id),
        )
    _record_cli_error(
        "stop_requested",
        msg,
        hint="inspect session status before issuing another action",
        data={
            "effect": "refused",
            "dispatched": False,
            "code": "stop_requested",
            "stop_id": stop_id,
            "op": op,
            "snapshot_id": snapshot_id,
            **({"operation_id": operation_id} if operation_id else {}),
        },
    )
    return 7


def _refuse_excluded_target(exc: Any, *, prefix: str = "") -> int:
    msg = str(exc)
    line = f"{prefix}: excluded_target: {msg}" if prefix else f"excluded_target: {msg}"
    print(line, file=sys.stderr)
    _record_cli_error(
        "excluded_target",
        msg,
        hint="choose a non-excluded target application or window",
        data=exc.to_data() if hasattr(exc, "to_data") else {"effect": "refused", "dispatched": False, "code": "excluded_target"},
    )
    return 4


def _refuse_exclusion_policy_error(exc: Exception, *, prefix: str = "") -> int:
    msg = str(exc)
    line = (
        f"{prefix}: excluded_target_policy_invalid: {msg}"
        if prefix
        else f"excluded_target_policy_invalid: {msg}"
    )
    print(line, file=sys.stderr)
    _record_cli_error(
        "excluded_target_policy_invalid",
        msg,
        hint="fix FOOTWORK_EXCLUDE_* environment variables or --exclude-* flags",
    )
    return 2


async def run_command(args: Any) -> int:
    """Serialize state updates and own shared resources through readback and cleanup."""
    from jevdual.coordination import CoordinationError, Coordinator, activated, app_resource
    from jevdual.target_exclusion import ExcludedTargetPolicyError, ExcludedTargetRefusal

    # Cooperative stop must never wait on a session, app, or desktop claim held by an active command.
    if args.cmd == "stop":
        return await args.fn(args)
    # Offline take-proof verification needs no session, app, or desktop claim.
    if args.cmd == "take" and getattr(args, "boundary", None) == "verify":
        return await args.fn(args)
    # cmd_start normally runs inside both the session and desktop claims. Resolve any
    # declared recording rate before requesting either resource, even on a busy desktop.
    if args.cmd == "start" and getattr(args, "capture_fps", None) is not None:
        try:
            _start_motion_options(args)
        except ValueError as exc:
            print(f"not starting: {exc}", file=sys.stderr)
            return 2
    registry = Coordinator()
    if not getattr(args, "_session_command", False):
        try:
            if args.cmd not in {"run", "menu"}:
                return await args.fn(args)
            resources = [app_resource(args.app)]
            if args.cmd == "run" and getattr(args, "mode", "background_only") != "background_only":
                resources.append("desktop")
            async with registry.claim(f"legacy:{os.getpid()}", resources) as claim:
                with activated(claim):
                    if args.cmd == "menu":
                        from jevdual.cli import cmd_menu as _legacy_cmd_menu

                        if getattr(args, "fn", None) is _legacy_cmd_menu:
                            return await cmd_menu(args)
                    return await args.fn(args)
        except ExcludedTargetPolicyError as exc:
            return _refuse_exclusion_policy_error(exc)
        except ExcludedTargetRefusal as exc:
            return _refuse_excluded_target(exc)
    directory = session_dir(args.session).resolve()
    args.session = str(directory)
    owner = str(directory)
    from urllib.parse import quote

    try:
        session_cm = registry.claim(owner, ["session/" + quote(owner, safe="")])
        await session_cm.__aenter__()
    except CoordinationError as exc:
        if (req_op := _action_command_op(args)) is not None:
            meta_path = directory / "session.json"
            sref = None
            if meta_path.exists():
                with contextlib.suppress(OSError, ValueError):
                    sref = json.loads(meta_path.read_text()).get("session_id") or None
            _record_action_result(
                "refused", False, op=req_op, code=_coordination_action_code(exc), session_ref=sref
            )
        from jevdual.cli import _stopped

        return _stopped(args, exc)
    try:
        args._session_owned = True
        entered_handler = False
        raw: dict[str, Any] = {}
        try:
            metadata = directory / "session.json"
            raw = json.loads(metadata.read_text()) if metadata.exists() else {}
            if args.cmd != "start" and raw.get("dir") and Path(raw["dir"]).resolve() != directory:
                if args.cmd in {"inspect-target", "visual-check"}:
                    print("not inspected: session_path_mismatch: session directory binding changed", file=sys.stderr)
                    return 4
                raise CoordinationError("session directory binding changed; refusing writes outside the owned session")
            if args.cmd == "take" and getattr(args, "boundary", None) == "export":
                # Export needs the session and any durable journal, but no live app or desktop.
                return await _run_authority_command(args)
            app = ("Google Chrome" if getattr(args, "browser", False) else
                   getattr(args, "app", "") if args.cmd == "start" else raw.get("app", ""))
            explicit_pid = getattr(args, "pid", None) if args.cmd == "start" else None
            if (
                args.cmd == "start"
                and not getattr(args, "browser", False)
                and explicit_pid is not None
                and (not app or not _CLI_APP_EXPLICIT.get())
            ):
                app = f"pid:{explicit_pid}"
            window = ""
            if raw.get("mode") == "browser" and args.cmd != "start" and raw.get("pid") and raw.get("window_id"):
                window = f"{raw['pid']}/{raw['window_id']}"
            if sys.platform == "linux" and not window and app:
                from jevdual.linux_guards import linux_desktop_aliases

                alias_names = (app, *linux_desktop_aliases(app))
                resources = sorted({app_resource(n) for n in alias_names if n and n.strip()})
            else:
                resources = [app_resource(app, window=window)]
            posture = getattr(args, "mode", None) or raw.get("posture", "background_only")
            mutating = args.cmd in {"start", "do", "park", "point"} or (args.cmd == "s1" and args.act)
            if (
                mutating
                and args.cmd != "start"
                and isinstance(raw.get("pending"), dict)
                and raw["pending"].get("release_uncertain") is True
            ):
                state = SessionState.load(directory)
                op_name = (
                    str(args.words[0])
                    if args.cmd == "do" and getattr(args, "words", None)
                    else str(args.cmd)
                )
                return _refuse_release_uncertain_state(state, op=op_name)
            if mutating and args.cmd != "start" and raw.get("mode") == "browser" and not raw.get("browser_target"):
                raise CoordinationError("legacy browser session lacks a persistent page identity; start a fresh session")
            browser_start = args.cmd == "start" and getattr(args, "browser", False)
            if (mutating and posture != "background_only") or browser_start:
                # Headed Chrome launch/recovery can activate a native window even
                # when later page operations qualify for background delivery.
                resources.append("desktop")
            reservation = raw.get("coordination_token", "")
            if args.cmd == "start" and reservation:
                raise CoordinationError("reserved session cannot be restarted; yield and use a fresh directory")
            # Planning never reconciles or projects durable operations. An ephemeral
            # app claim preserves coordination without starting a desktop reservation.
            if args.cmd == "preflight":
                async with registry.claim(owner, resources, reservation=reservation) as claim:
                    with activated(claim):
                        return await args.fn(args)
            # Status is disk/journal inspection and remains available after revocation or orphaned release.
            if args.cmd == "status" and (
                not getattr(args, "reconcile", False)
                or (
                    not raw.get("authority")
                    and isinstance(raw.get("pending"), dict)
                    and raw["pending"].get("release_uncertain") is True
                )
            ):
                return await _run_authority_command(args)
            async with registry.claim(owner, resources, reservation=reservation) as claim:
                args._coordination_claim = claim
                with activated(claim):
                    entered_handler = True
                    if args.cmd in {"park", "point"} and (raw.get("browser_target") or {}).get("private_grant"):
                        from jevdual.browser_target import resolve

                        _held_operations(SessionState.load(directory), read_only=True)
                        await resolve(raw["pid"], expected=raw["browser_target"])
                    if raw.get("take") and args.cmd in ("do", "park", "point", "s1", "look") and (
                        (args.cmd != "look" or getattr(args, "until", None))
                        and (args.cmd != "s1" or getattr(args, "act", False))
                    ):
                        from jevdual.take_events import action

                        with action(directory, raw, args.cmd) as current:
                            result = await _run_authority_command(args)
                            if current is not None:
                                current.code = result
                    else:
                        result = await _run_authority_command(args)
                    if args.cmd == "done" and raw.get("take") and not raw["take"].get("end_ns"):
                        from jevdual.take_events import end

                        updated = SessionState.load(directory)
                        if updated.status == "done":
                            end(updated)
                if result and getattr(args, "_created_reservation", ""):
                    registry.revoke(args._created_reservation)
                return result
        except (KeyboardInterrupt, SystemExit, asyncio.CancelledError):
            if getattr(args, "_created_reservation", ""):
                registry.revoke(args._created_reservation)
            raise
        except ExcludedTargetPolicyError as exc:
            if getattr(args, "_created_reservation", ""):
                registry.revoke(args._created_reservation)
            return _refuse_exclusion_policy_error(exc)
        except ExcludedTargetRefusal as exc:
            if getattr(args, "_created_reservation", ""):
                registry.revoke(args._created_reservation)
            return _refuse_excluded_target(exc)
        except Exception as exc:  # noqa: BLE001 - record failures while still owning session state
            if getattr(args, "_created_reservation", ""):
                registry.revoke(args._created_reservation)
            if (
                not entered_handler
                and isinstance(exc, CoordinationError)
                and (req_op := _action_command_op(args)) is not None
            ):
                _record_action_result(
                    "refused",
                    False,
                    op=req_op,
                    code=_coordination_action_code(exc),
                    session_ref=raw.get("session_id") or None,
                )
            if args.cmd == "preflight":
                _record_cli_error("preflight_unavailable", "read-only session inspection unavailable")
                print("preflight_unavailable: read-only session inspection unavailable", file=sys.stderr)
                return 4
            from jevdual.cli import _stopped

            return _stopped(args, exc)
        finally:
            args._session_owned = False
    finally:
        await session_cm.__aexit__(None, None, None)


async def _run_authority_command(args: Any) -> int:
    """Own a durable domain before loading or writing any participating session state."""
    from jevdual.capability.journal import JournalError
    from jevdual.session_operations import SessionOperations
    from jevdual.target_exclusion import ExcludedTargetPolicyError, ExcludedTargetRefusal

    if not getattr(args, "_session_command", False):
        return await args.fn(args)
    directory = session_dir(args.session)
    metadata = directory / "session.json"
    raw = json.loads(metadata.read_text()) if metadata.exists() else {}
    authority = getattr(args, "authority", None) or raw.get("authority")
    if not authority:
        return await args.fn(args)
    args._durable_command = True
    if getattr(args, "browser", False) or raw.get("mode") == "browser":
        # Refuse before browser_prepare/launch/navigation, and before mutating a
        # journal that cannot qualify this route's connection-local identities.
        from jevdual.browser_driver import durable_authority_refusal

        print(json.dumps(durable_authority_refusal(), sort_keys=True), file=sys.stderr)
        return 2
    location = Path(authority)
    if not location.is_absolute():
        print("not admitted: authority must be an absolute database path", file=sys.stderr)
        return 7
    location = location.resolve()
    try:
        with SessionOperations(location) as operations:
            args._operations = operations
            args._authority_owned = True
            try:
                # Re-read under ownership; the pre-lock read selected only the domain.
                current = json.loads(metadata.read_text()) if metadata.exists() else {}
                if current.get("authority") and Path(current["authority"]).resolve() != location:
                    raise JournalError("session authority changed while acquiring ownership")
                try:
                    if current.get("authority") and current.get("session_id"):
                        state = SessionState.load(directory)
                        _repair_projection_log(state)
                        for operation in sorted(
                            operations.status(state.session_id), key=lambda op: op.created
                        ):
                            _project_operation(state, operations, operation)
                    return await args.fn(args)
                except (KeyboardInterrupt, SystemExit, ExcludedTargetRefusal, ExcludedTargetPolicyError):
                    raise
                except Exception as exc:  # noqa: BLE001 - stop records remain under ownership
                    from jevdual.cli import _stopped

                    return _stopped(args, exc)
            finally:
                args._authority_owned = False
                args._operations = None
    except JournalError as exc:
        from jevdual.capability.journal import Busy, JournalLocked, TokenConflict

        if (
            isinstance(exc, (TokenConflict, Busy, JournalLocked))
            and (req_op := _action_command_op(args)) is not None
        ):
            _record_action_result(
                "refused",
                False,
                op=req_op,
                code="token_conflict" if isinstance(exc, TokenConflict) else "session_busy",
                session_ref=raw.get("session_id") or None,
                operation_id=getattr(exc, "op_id", None),
            )
        print(f"not admitted: {getattr(exc, 'code', 'journal_error')}: {exc}", file=sys.stderr)
        return 7


def _operations(args: Any, state: SessionState) -> Any:
    operations = getattr(args, "_operations", None)
    if state.authority and (operations is None or not state.session_id or not state.native_binding):
        raise NativeBridgeError("authority_required", "durable session requires domain ownership and binding")
    return operations if state.authority else None


def _check_native_binding(state: SessionState) -> None:
    from jevdual.session_operations import native_identity

    if state.native_binding != native_identity(state.pid, state.window_id):
        raise NativeBridgeError(
            "resource_changed", "native process/window binding changed; start a fresh session"
        )


def _operation_request(args: Any) -> dict[str, Any]:
    request = {
        "words": list(args.words),
        "authorize": getattr(args, "authorize", ""),
        "no_judge": bool(getattr(args, "no_judge", False)),
        "from_session": str(Path(args.from_session).resolve())
        if getattr(args, "from_session", None)
        else None,
        "route": getattr(args, "route", None),
        **({"web_text_delivery": args.web_text_delivery} if getattr(args, "web_text_delivery", None) else {}),
        **({"web_text_range": args.web_text_range} if getattr(args, "web_text_range", None) is not None else {}),
        **({"click_delivery": args.click_delivery} if getattr(args, "click_delivery", None) else {}),
        **(
            {"snapshot_id": getattr(args, "snapshot_id", None) or _CLI_SNAPSHOT_ID.get()}
            if (getattr(args, "snapshot_id", None) or _CLI_SNAPSHOT_ID.get())
            else {}
        ),
        **({"once_only": True} if getattr(args, "once_only", False) else {}),
    }
    for key in ("ready", "until", "condition", "timeout", "hold_ms"):
        value = getattr(args, key, None)
        if value is not None:
            request[key] = value
    if getattr(args, "_native_scope", None):
        request["native_scope"] = dict(args._native_scope)
    if getattr(args, "_finder_scope", None):
        request["finder_scope"] = dict(args._finder_scope)
    if getattr(args, "_ticket_scope", None):
        request["ticket_scope"] = dict(args._ticket_scope)
    return request


def _native_url_parts(value: str) -> tuple[str, str, int, str, str]:
    """Exact loopback scope, without DNS, credentials or fragment aliases."""
    import ipaddress
    from urllib.parse import urlsplit

    try:
        if not isinstance(value, str) or value != value.strip() or any(ord(char) < 32 for char in value):
            raise ValueError("unsupported URL spelling")
        parsed = urlsplit(value)
        if (
            parsed.scheme != "http"
            or parsed.username is not None
            or parsed.password is not None
            or parsed.fragment
            or not parsed.hostname
            or "%" in parsed.hostname
            or not ipaddress.ip_address(parsed.hostname).is_loopback
        ):
            raise ValueError("unsupported URL scope")
        port = 80 if parsed.port is None else parsed.port
        if port <= 0:
            raise ValueError("unsupported port")
        return parsed.scheme, parsed.hostname, port, parsed.path or "/", parsed.query
    except (ValueError, TypeError) as exc:
        raise NativeBridgeError(
            "native_scope_invalid", "native URL scope requires an exact HTTP numeric-loopback URL"
        ) from exc


def _native_scope_guard(scope: dict[str, str]):
    if not isinstance(scope, dict) or set(scope) != {"url", "title"} or not isinstance(scope["title"], str):
        raise NativeBridgeError("native_scope_invalid", "unsupported native browser scope")
    expected = _native_url_parts(scope["url"])

    def check(nm: NativeMenu) -> None:
        if nm.app_name not in ("Google Chrome", "Chrome"):
            raise NativeBridgeError("native_scope_changed", "the observed app is not the scoped Chrome app")
        if scope["title"] and scope["title"] not in nm.menu.title:
            raise NativeBridgeError(
                "native_scope_changed", "the observed window lacks the fixture title nonce"
            )
        evidence = getattr(nm, "chrome_scope", None)
        if (
            not isinstance(evidence, dict)
            or evidence.get("method") != "chrome.ax-toolbar/v1"
            or type(evidence.get("pid")) is not int
            or type(evidence.get("window_id")) is not int
            or evidence.get("pid") != nm.pid
            or evidence.get("window_id") != nm.window_id
            or evidence.get("complete") is not True
            or evidence.get("errors") != []
            or not isinstance(evidence.get("address_bars"), list)
            or len(evidence["address_bars"]) != 1
        ):
            raise NativeBridgeError(
                "native_scope_unavailable", "one unambiguous Chrome address bar is required"
            )
        shown = evidence["address_bars"][0].get("value")
        if not isinstance(shown, str) or not shown:
            raise NativeBridgeError("native_scope_unavailable", "the scoped address bar has no readable URL")
        if "://" not in shown:
            shown = "http://" + shown
        try:
            actual = _native_url_parts(shown)
        except NativeBridgeError as exc:
            raise NativeBridgeError(
                "native_scope_changed", "the observed URL is outside the fixture scope"
            ) from exc
        if actual != expected:
            raise NativeBridgeError(
                "native_scope_changed", "the observed URL differs from the exact fixture scope"
            )

    return check


def _secret_representations(secrets: Any, *, min_len: int = 3) -> tuple[str, ...]:
    """Expand each scrubbable secret (``len >= min_len``) into raw, JSON-escaped (UTF-8 & ASCII),
    and Python ``repr()``-escaped (single- and double-quoted body) spellings, longest first."""
    forms: set[str] = set()
    for raw in secrets:
        if not isinstance(raw, str) or len(raw) < min_len:
            continue
        forms.add(raw)
        for ensure_ascii in (False, True):
            encoded = json.dumps(raw, ensure_ascii=ensure_ascii)[1:-1]
            if len(encoded) >= min_len:
                forms.add(encoded)
        for body in (
            repr(raw)[1:-1],
            repr("'" + raw)[2:-1],
            repr('"' + raw)[2:-1],
        ):
            if len(body) >= min_len:
                forms.add(body)
        full_repr = repr(raw)
        if len(full_repr) >= min_len:
            forms.add(full_repr)
    return tuple(sorted(forms, key=len, reverse=True))


def scrub_secret_text(
    text: str, secrets: Any, *, replacement: str = "{secret}", min_len: int = 3
) -> str:
    """Replace all raw and escaped representations of scrubbable secrets in ``text``."""
    for form in _secret_representations(secrets, min_len=min_len):
        text = text.replace(form, replacement)
    return text


def scrub_secret_value(
    value: Any,
    secrets: Any,
    *,
    replacement: str = "{secret}",
    preserve_tuples: bool = True,
    min_len: int = 3,
) -> Any:
    """Recursively scrub strings, lists, tuples, and dict keys (including tuple keys)/values."""
    forms = _secret_representations(secrets, min_len=min_len)
    if not forms:
        return value

    def _walk(x: Any, *, keep_tuple: bool = preserve_tuples) -> Any:
        if isinstance(x, str):
            for form in forms:
                x = x.replace(form, replacement)
            return x
        if isinstance(x, dict):
            return {_walk(k, keep_tuple=True): _walk(v) for k, v in x.items()}
        if isinstance(x, list):
            return [_walk(item) for item in x]
        if isinstance(x, tuple):
            items = [_walk(item, keep_tuple=keep_tuple) for item in x]
            return tuple(items) if keep_tuple else items
        return x

    return _walk(value)


def _safe_operation_value(state: SessionState, value: Any, secret: str | None = None) -> Any:
    """Scrub string/container values (including dict keys and escaped secret spellings) before persistence."""
    vals = _secret_values(state, secret)
    return scrub_secret_value(value, vals, replacement="{secret}", preserve_tuples=False)


def _safe_field_readback(state: SessionState, readback: dict[str, Any], secret: str | None) -> dict[str, Any]:
    safe = _safe_operation_value(state, readback, secret)
    if safe != readback:
        # Redaction is a lossy projection, not an exact value containing the literal placeholder.
        safe.update(
            complete=False, redacted=True, observed_value=None, expected_value=None, before_value=None
        )
    return safe


def _structured_receipt(state: SessionState, pending: dict[str, Any], nm: Any) -> dict[str, Any]:
    """Facts from actual producers, not from receipt prose or projection previews."""
    from jevdual.operator_evidence import fact_record
    from jevdual.session_operations import native_resource

    binding = pending.get("binding") or state.native_binding
    interval = pending.get("execution_interval") or {"start": time.time(), "end": time.time()}
    operation_id = pending.get("operation_id")
    observation = pending.get("observation") or state.last_snapshot
    resource = native_resource(binding)
    refs = [f"execution:{operation_id}"]
    common = {
        "resource": resource,
        "binding": binding,
        "observation": observation,
        "started_at": interval["start"],
        "ended_at": interval["end"],
        "evidence_refs": refs,
    }
    facts = []
    rb = pending.get("field_readback")
    if (
        isinstance(rb, dict)
        and type(rb.get("schema_version")) is int
        and rb.get("schema_version") == 1
        and rb.get("producer") == {"name": "footwork.native", "version": 1}
        and type(rb["producer"].get("version")) is int
        and rb.get("predicate") == "field_equals"
        and rb.get("complete") is True
        and rb.get("decision_target_id") == pending.get("target_id")
        and type(rb.get("decision_target_id")) is int
        and type(rb.get("target_id")) is int
        and rb.get("decision_snapshot_id") == observation
        and isinstance(rb.get("snapshot_id"), str)
        and rb["snapshot_id"]
        and isinstance(rb.get("observed_value"), str)
        and not pending.get("secret")
    ):
        limits = [] if rb.get("matches") is True else ["the requested field postcondition did not match"]
        roles, frames = getattr(nm, "ax_roles", {}), getattr(nm, "frames", {})
        same = [
            candidate
            for candidate in nm.menu.candidates
            if roles.get(candidate.id) == rb.get("role")
            and rb.get("frame") is not None
            and list(frames.get(candidate.id) or ()) == list(rb["frame"])
        ]
        if len(same) != 1:
            limits.append("the fresh observation cannot bind the field uniquely")
        else:
            # Candidate.value is a lossy display preview. Only the fresh raw value can
            # corroborate the earlier exact readback; prefixes and whitespace changes
            # may be actual edits rather than projection truncation.
            current_value = getattr(nm, "values", {}).get(same[0].id)
            if not isinstance(current_value, str):
                limits.append("the fresh field value is unavailable")
            elif rb["observed_value"] != current_value:
                limits.append("the fresh field projection contradicts the earlier exact readback")
        facts.append(
            fact_record(
                **common,
                kind="current_state",
                predicate="field_equals",
                values=[rb["observed_value"]],
                parameters={
                    "source": ("native.foreground_web_selection_readback"
                               if rb.get("edit_kind") == "selected_range" else "native.ax_insert_ack"),
                    "label": rb.get("label"),
                    "target_id": rb["decision_target_id"],
                    "source_target_id": rb["target_id"],
                    "source_observation": rb["snapshot_id"],
                    "matches": rb.get("matches") is True,
                },
                limits=limits,
            )
        )
    elif pending.get("op") in ("type", "append"):
        facts.append(
            fact_record(
                **common,
                kind="current_state",
                predicate="projection_field",
                values=[],
                parameters={"label": pending.get("target_label"), "target_id": pending.get("target_id")},
                limits=["no complete exact field readback from a qualified producer"],
            )
        )
    saved = pending.get("save_readback")
    if isinstance(saved, dict) and saved.get("ok") is True and isinstance(saved.get("path"), str):
        facts.append(
            fact_record(
                **common,
                kind="persistence",
                predicate="disk_equals_window",
                values=[],
                parameters={"path": saved["path"], "task_postcondition": "not_checked"},
                limits=["window/disk agreement does not establish intended destination or task correctness"],
            )
        )
    return {
        "schema_version": "1",
        "producer": {"name": "footwork.session", "version": 1},
        "session_id": state.session_id,
        "operation_id": operation_id,
        "resource": resource,
        "binding": binding,
        "observation": observation,
        "interval": interval,
        "evidence_refs": refs,
        "facts": facts,
    }


def _repair_projection_log(state: SessionState) -> None:
    """Preserve damaged display bytes before replacing the log with its readable records.

    Called under authority ownership. This repairs only the non-authoritative projection;
    operation admission, custody and replay continue to come from the authority database.
    """
    log = state.path / "session.jsonl"
    if not log.exists():
        return
    original = log.read_bytes()
    readable, damaged = [], []
    for number, line in enumerate(original.splitlines(), 1):
        if not line.strip():
            continue
        try:
            if not isinstance(json.loads(line), dict):
                raise TypeError("projection record is not an object")
        except (TypeError, ValueError, UnicodeError):
            damaged.append(number)
        else:
            readable.append(line + b"\n")
    missing_separator = bool(original and not original.endswith(b"\n"))
    if not damaged and not missing_separator:
        return
    quarantine = state.path / f"session.interrupted-{uuid.uuid4().hex}.jsonl"
    with os.fdopen(os.open(quarantine, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as stream:
        stream.write(original)
    repair = {
        "t": time.time(),
        "step": state.step,
        "kind": "projection_repair",
        "quarantine": quarantine.name,
        "damaged_lines": damaged,
        "missing_terminal_newline": missing_separator,
        "authority": state.authority,
    }
    readable.append(json.dumps(repair).encode() + b"\n")
    temporary = state.path / f".projection-{uuid.uuid4().hex}.tmp"
    try:
        with os.fdopen(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as stream:
            stream.write(b"".join(readable))
        os.replace(temporary, log)
    finally:
        temporary.unlink(missing_ok=True)


def _project_operation(state: SessionState, operations: Any, operation: Any) -> None:
    """Repair a missing JSON projection without repeating the effect or overwriting newer state."""
    projection = operations.projection(operation)
    from jevdual.native_row import admission
    state.row_intent = admission(operations._execution_preparation(operation.id))
    if not projection:
        return
    projection = {**projection, "operation_id": operation.id}
    log = state.path / "session.jsonl"
    records = []
    log_text = log.read_text() if log.exists() else ""
    for line in log_text.splitlines():
        if line.strip():
            records.append(json.loads(line))
    already_logged = any(r.get("kind") == "do" and r.get("operation_id") == operation.id for r in records)
    reconciled = any(
        r.get("kind") == "receipt" and (r.get("action") or {}).get("operation_id") == operation.id
        for r in records
    )
    if not already_logged:
        if log_text and not log_text.endswith("\n"):
            with log.open("a") as stream:
                stream.write("\n")
        state.log({"kind": "do", **projection, "projected_from": operation.id})
    step = int(projection.get("step", state.step))
    if reconciled:
        if state.pending and state.pending.get("operation_id") == operation.id:
            state.pending = None
            state.save()
    elif state.step <= step and (not already_logged or state.pending is None):
        state.step = step
        state.pending = projection
        state.save()


# ---- observation and receipts --------------------------------------------------------------


def receipt_for(
    state: SessionState, nm: NativeMenu, *, secret_value: str | None = None, focus_changed: bool = False
) -> dict[str, Any] | None:
    """The receipt for the pending action: the effect diff between the observation it was taken on and
    this one, in the driver's words. ``nm`` is the raw observation; the diff is taken on its scrubbed
    form (the remembered one is scrubbed), and ``secret_value`` is the secret the command just typed,
    held in memory for the comparison and never written."""
    from jevdual.effects import diff
    from jevdual.receipts import receipt_from_effect, receipt_text

    if state.pending is None:
        return None
    prev = state.last_menu()
    if prev is None:
        return None
    eff = diff(prev, scrub(state, nm, secret_value).menu)
    r = receipt_from_effect(
        state.step,
        (state.pending.get("line", "action"),),
        eff,
        url_after=nm.menu.url,
        error=state.pending.get("error"),
        mutation_class=state.pending.get("mutation_class"),
        once_only_key=state.pending.get("once_only_key"),
    )
    r = _field_receipt(r, state.pending, nm, prev=prev, secret_value=secret_value)
    r = _save_receipt(r, state.pending)
    r = _outside_receipt(r, state.pending, pid=state.pid, window_id=state.window_id, row_intent=state.row_intent)
    if state.pending.get("error") and state.pending.get("dispatched", False) is not False:
        # A failed acknowledgement is not evidence of non-delivery. The diff
        # receipt's error handling historically called every error a refusal.
        r = dataclasses.replace(
            r,
            effect="unverifiable",
            evidence="input outcome unknown after error: " + str(state.pending["error"]),
        )
    wheel = state.pending.get("wheel_timeline") or {}
    if state.pending.get("op") == "scroll" and wheel and state.pending.get("dispatched") is not False:
        measured = wheel.get("moved_px")
        if (wheel.get("outcome") in {"complete", "boundary"} and not state.pending.get("error")
                and state.pending.get("driver_effect") == "confirmed" and state.pending.get("dispatched") is True
                and type(measured) in (int, float) and math.isfinite(measured) and measured):
            r = dataclasses.replace(r, effect="confirmed",
                                    evidence=f"the bound scroll container moved {measured:g} CSS px")
        else:
            r = dataclasses.replace(r, effect="unverifiable", evidence="wheel delivery or movement uncertain")
    focused = (focus_changed and r.effect == "suspected_noop" and state.mode == "browser"
               and state.pending.get("op") == "click" and state.pending.get("dispatched") is True
               and not state.pending.get("error") and not state.pending.get("filmed_note"))
    if focused:
        r = dataclasses.replace(r, effect="confirmed", evidence="the same field changed from unfocused to focused")
    if r.effect == "suspected_noop" and state.pending.get("driver_effect") == "confirmed":
        # the driver confirmed the press but nothing on the menu changed: say both
        text = receipt_text(r) + " The driver reported the press as delivered."
    else:
        text = receipt_text(r)
    out = {"effect": r.effect, "evidence": r.evidence, "text": text}
    # Scrub text fields (including escaped secret spellings) before adding non-text metadata below.
    secret_vals = _secret_values(state, secret_value)
    if secret_vals:
        out = {k: scrub_secret_text(w, secret_vals) for k, w in out.items()}
    if focused:
        out["code"] = "field_focus_changed"
    if "dispatched" in state.pending:
        out["dispatched"] = state.pending["dispatched"]
    if r.mutation_class:
        out["mutation_class"] = r.mutation_class
    if r.once_only_key:
        out["once_only_key"] = r.once_only_key
    if state.authority and state.pending.get("operation_id"):
        out["structured_evidence"] = _safe_operation_value(
            state, _structured_receipt(state, state.pending, nm), secret_value
        )
    return out


def _outside_receipt(r: Any, pending: dict[str, Any], *, pid: int | None = None, window_id: int | None = None, row_intent: dict[str, Any] | None = None) -> Any:
    """Q13a: two effects that happen outside the observed window. A menu item's effect (File > Open) may
    land in another app, so the window's own change cannot confirm it; a save is the exception, confirmed
    by its readback. A browser navigation Chrome ends with ERR_ABORTED is what a navigation that becomes a
    download looks like, so it is not "not applied": what it did is outside the page."""
    from jevdual.native_row import has_row, projection_effect
    if row_intent is not None or has_row(pending):
        try:
            effect = projection_effect(pending, row_intent, pid, window_id)
        except (ValueError, TypeError, KeyError):
            effect = "unverifiable"
        return dataclasses.replace(r, effect=effect, evidence=(
            "qualified row input not sent" if effect == "refused" else
            "row input/application outcome unverified; generic page change is not recipient evidence"))
    # Reserved intent wins before any other family can return a confirmation.
    identity = pending.get("target_identity")
    native_proof = pending.get("native_readback")
    native_delivery = pending.get("native_delivery")
    execution_hint = pending.get("execution_receipt")
    producer_hint = execution_hint.get("producer") if isinstance(execution_hint, dict) else None
    infobar_intent = (
        pending.get("target_id") in (-3, "-3")
        or isinstance(identity, dict) and "native_infobar_control" in identity
        or isinstance(native_proof, dict) and native_proof.get("predicate") == "native_infobar_disappearance"
        or isinstance(native_delivery, dict) and native_delivery.get("delivery_basis") == "ax_infobar_disappearance_readback"
        or isinstance(producer_hint, dict) and producer_hint.get("delivery_basis") == "ax_infobar_disappearance_readback"
    )
    if infobar_intent:
        from jevdual.operator_evidence import EvidenceError, infobar_projection_effect

        try:
            effect = infobar_projection_effect(pending, pid, window_id)
        except (EvidenceError, TypeError, ValueError):
            effect = "unverifiable"
        return dataclasses.replace(r, effect=effect, evidence={
            "confirmed": "qualified infobar state transition",
            "refused": "qualified infobar AXPress not attempted",
            "unverifiable": "infobar action or transition was not independently verified",
        }[effect])
    execution = pending.get("execution_receipt") or {}
    proof = pending.get("native_readback") or {}
    basis = (execution.get("producer") or {}).get("delivery_basis")
    window_control = (pending.get("target_identity") or {}).get("native_window_control")
    if window_control is not None and pending.get("dispatched") is not False:
        from jevdual.operator_evidence import EvidenceError, fullscreen_readback_effect

        delivery = pending.get("native_delivery") or {}
        effect_basis = basis if execution else delivery.get("delivery_basis")
        effect_word = execution.get("effect") if execution else pending.get("driver_effect")
        try:
            read_effect = fullscreen_readback_effect(proof, window_control, pid, window_id)
        except EvidenceError:
            read_effect = "unverifiable"
        confirmed = (effect_word == "confirmed" and effect_basis == "ax_fullscreen_state_readback"
                     and read_effect == "confirmed")
        return dataclasses.replace(
            r, effect="confirmed" if confirmed else "unverifiable",
            evidence="qualified fullscreen state transition" if confirmed else "fullscreen transition was not independently verified",
        )
    if (isinstance(proof, dict) and proof.get("producer") == "footwork.ax.web_field_focus"
            and pending.get("op") == "click" and pending.get("dispatched") is not False):
        # Focus is not on the menu, so an unchanged observation is not a no-op; only the bridge's
        # exact focused-element readback can confirm, and its own delivery basis must agree.
        delivery = pending.get("native_delivery") or {}
        confirmed = (pending.get("driver_effect") == "confirmed" and pending.get("dispatched") is True
                     and delivery.get("delivery_basis") == "ax_focused_element_readback"
                     and proof.get("move_attempted") is True and proof.get("pointer_confirmed") is True
                     and proof.get("click_attempted") is True and proof.get("click_acknowledged") is True
                     and proof.get("focus_confirmed") is True and proof.get("identity_retained") is True
                     and proof.get("value_retained") is True)
        return dataclasses.replace(
            r, effect="confirmed" if confirmed else "unverifiable",
            evidence="the exact web field holds AX focus after one pointer click" if confirmed
            else "a pointer click was sent; exact field focus was not proven, do not retry")
    if execution.get("effect") == "confirmed" and basis in {
        "ax_finder_rename_readback",
        "ax_finder_move_readback",
        "ax_menu_effect_readback",
    }:
        return dataclasses.replace(
            r, effect="confirmed", evidence="qualified native readback: " + str(proof.get("predicate"))
        )
    if pending.get("dispatched") is False:
        return r
    if pending.get("save_readback"):
        return r
    error = str(pending.get("error") or "")
    if pending.get("op") == "navigate" and "ERR_ABORTED" in error:
        return dataclasses.replace(
            r,
            effect="unverifiable",
            evidence="the navigation ended with ERR_ABORTED, as one that becomes a download does; the page did "
            "not change, and a file may have been saved (check the downloads folder)",
        )
    if str(pending.get("app") or "").startswith("Finder") and pending.get("op") in ("type", "append"):
        # E3: writing a Finder name cell shows the new name without renaming the file; Finder renames
        # only when its own edit commits, which this observation does not show
        return dataclasses.replace(
            r,
            effect="unverifiable",
            evidence=f"Finder's name field shows the text ({r.evidence}); whether the file itself was renamed "
            "is not observable here (a written name field is not a committed rename)",
        )
    if pending.get("op") == "menu" and r.effect == "confirmed":
        return dataclasses.replace(
            r,
            effect="unverifiable",
            evidence=f"the window changed ({r.evidence}); a menu item's effect may be in another window or app, "
            "which this observation does not show",
        )
    if (pending.get("op") == "menu" and pending.get("mode", "native") == "native"
            and r.effect == "suspected_noop"):
        return dataclasses.replace(
            r, effect="unverifiable",
            evidence="no visible change after native menu invocation; clipboard, disk or another window may have "
            "changed. Obtain independent readback before retrying",
        )
    return r


def _save_receipt(r: Any, pending: dict[str, Any]) -> Any:
    rb = pending.get("save_readback")
    if not rb:
        return r
    if rb.get("ok") is True:
        return dataclasses.replace(r, effect="confirmed", evidence=f"saved: {rb['detail']}")
    if rb.get("ok") is False:
        return dataclasses.replace(r, effect="partial", evidence=f"save not confirmed: {rb['detail']}")
    return dataclasses.replace(r, effect="unverifiable", evidence=f"save unverifiable: {rb['detail']}")


def _secret_values(state: SessionState, extra: str | None = None) -> list[str]:
    """The values to scrub: every secret named in this session, from the environment, plus the one in
    hand. Values under three characters are not scrubbed (they would erase ordinary text)."""
    vals = [os.environ.get(f"FOOTWORK_SECRET_{n}") or "" for n in state.secret_names]
    if extra:
        vals.append(extra)
    return sorted({v for v in vals if len(v) >= 3}, key=len, reverse=True)


def _unscrubbable_secret_names(state: SessionState) -> list[str]:
    """Secret names remembered by this session whose values cannot be safely scrubbed from text."""
    return [n for n in state.secret_names if len(os.environ.get(f"FOOTWORK_SECRET_{n}") or "") < 3]


def _scrub_text(state: SessionState, text: str) -> str:
    """Replace any scrubbable session secret (raw or escaped) in ``text`` with ``{secret}``."""
    return scrub_secret_text(text, _secret_values(state))


def _scrub_or_withhold(state: SessionState, text: str) -> str:
    """Withhold ``text`` if any session secret cannot be scrubbed; otherwise scrub secret values."""
    if _unscrubbable_secret_names(state):
        return "{secret_withheld}"
    return _scrub_text(state, text)


def scrub(state: SessionState, nm: Any, extra: str | None = None) -> Any:
    """``nm`` with every secret value (raw or escaped) replaced by ``{secret}`` in the page text,
    title, URL, fingerprints, and each element's label/value: what is rendered, persisted, diffed
    and shown to a model."""
    vals = _secret_values(state, extra)
    if not vals:
        return nm
    forms = _secret_representations(vals)

    def s(x: Any) -> Any:
        if not isinstance(x, str):
            return x
        for form in forms:
            x = x.replace(form, "{secret}")
        return x

    def s_nested(x: Any) -> Any:
        if isinstance(x, str):
            return s(x)
        if isinstance(x, list):
            return [s_nested(item) for item in x]
        if isinstance(x, tuple):
            return tuple(s_nested(item) for item in x)
        if isinstance(x, dict):
            return {s_nested(k): s_nested(v) for k, v in x.items()}
        return x

    def has_secret(x: Any) -> bool:
        if isinstance(x, str):
            return any(form in x for form in forms)
        if isinstance(x, (list, tuple)):
            return any(has_secret(item) for item in x)
        if isinstance(x, dict):
            return any(has_secret(k) or has_secret(v) for k, v in x.items())
        return False

    def s_control(ctrl: Any) -> Any:
        if ctrl is None:
            return None
        scrubbed = s_nested(ctrl)
        if (scrubbed != ctrl or has_secret(ctrl)) and isinstance(scrubbed, dict):
            return {**scrubbed, "secret_redacted": True}
        return scrubbed

    m = nm.menu
    candidates = tuple(
        dataclasses.replace(
            c, label=s(c.label), value=s(c.value), section=s(c.section),
            placeholder=s(c.placeholder), href=s(c.href),
            options=(tuple(s(opt) for opt in c.options) if c.options is not None else None),
            native_dom_id=s(c.native_dom_id), native_document_url=s(c.native_document_url),
            native_row_control=s_control(c.native_row_control),
            native_window_control=s_control(c.native_window_control),
            native_infobar_control=s_control(c.native_infobar_control),
            native_control_qualified=(False if has_secret(c.native_dom_id)
                                      or has_secret(c.native_document_url) else c.native_control_qualified),
        )
        for c in m.candidates
    )
    by_id = {c.id: c for c in candidates}
    menu = dataclasses.replace(
        m,
        url=s(m.url),
        title=s(m.title),
        page_text=s(m.page_text),
        full_text=s(m.full_text),
        candidates=candidates,
        by_operation={op: tuple(by_id[c.id] for c in rows) for op, rows in m.by_operation.items()},
    )
    if dataclasses.is_dataclass(nm):
        changes: dict[str, Any] = {"menu": menu}
        if isinstance(getattr(nm, "values", None), dict):
            changes["values"] = {k: s(v) for k, v in nm.values.items()}
        if isinstance(getattr(nm, "fingerprints", None), dict):
            changes["fingerprints"] = {k: s_nested(v) for k, v in nm.fingerprints.items()}
        if getattr(nm, "scope_address_bars", None) is not None:
            changes["scope_address_bars"] = tuple((key, s(value)) for key, value in nm.scope_address_bars)
        if getattr(nm, "chrome_scope", None) is not None:
            changes["chrome_scope"] = s_nested(nm.chrome_scope)
        out = dataclasses.replace(nm, **changes)
    else:
        out = copy.copy(nm)
        out.menu = menu
        if isinstance(getattr(out, "values", None), dict):
            out.values = {k: s(v) for k, v in out.values.items()}
        if getattr(out, "chrome_scope", None) is not None:
            out.chrome_scope = s_nested(out.chrome_scope)
    return out


def _bound_field(menu: Menu | None, pending: dict[str, Any]) -> Candidate | None:
    """The field the action was aimed at: the one text element with its label, or, when several share
    the label, the one with the chosen id. Never the first of several."""
    if menu is None:
        return None
    identity = pending.get("target_identity")
    if isinstance(identity, dict):
        same = [
            c for c in menu.candidates if "type" in c.operations
            and all(identity.get(key) == getattr(c, key) for key in ("role", "label", "section", "placeholder"))
        ]
        return same[0] if len(same) == 1 else None
    low = pending["target_label"].casefold()
    same = [c for c in menu.candidates if c.label.casefold() == low and "type" in c.operations]
    if len(same) == 1:
        return same[0]
    if len(same) > 1:
        return next((c for c in same if c.id == pending.get("target_id")), None)
    return menu.candidate(pending.get("target_id", -1))


#: characters a password field shows in place of what it holds
_MASK_CHARS = frozenset("•●*·∙")


def _bounded_native_value(field: Candidate) -> bool:
    if field.value_truncated is not None:
        return field.value_truncated
    # Old persisted menus have no provenance bit. Their cap-shaped ellipsis
    # cannot distinguish clipping from a literal ellipsis, so retain uncertainty.
    cap = 480 if field.input_type == "textarea" else 120
    return len(field.value or "") == cap and (field.value or "").endswith("…")


def _field_receipt(
    r: Any, pending: dict[str, Any], nm: Any, *, prev: Menu | None = None, secret_value: str | None = None
) -> Any:
    """A receipt for ``type`` or ``append`` states the field's postcondition, not the element count: on
    2026-09-25 typing into Wikipedia's search box added 49 elements (the suggestion list), the receipt
    said confirmed, and the query went out empty. ``type`` is confirmed when the field holds exactly
    the intended text, ``append`` when it holds its earlier value plus the insertion; trailing
    whitespace is not compared, because the Cua Driver strips it from values. A step that was not
    dispatched stays ``refused`` whatever the field holds, and a secret's value is never quoted."""
    if "typing_profile" in pending or "typing" in pending:
        from jevdual.performance_receipt import guarded_receipt

        return guarded_receipt(r, pending, nm, prev)
    if pending.get("op") not in ("type", "append") or not pending.get("target_label"):
        return r
    label = pending["target_label"]
    error = pending.get("error") or getattr(r, "error", None)
    if (
        r.effect == "refused"
        or ("dispatched" not in pending and error)
        or pending.get("dispatched") is False
        or (
            "dispatched" not in pending
            and pending.get("driver_effect") in ("not sent", "not dispatched", "refused")
        )
    ):
        return dataclasses.replace(
            r, effect="refused", evidence=f"not applied: {str(error or pending.get('driver_effect'))[:120]}"
        )
    field = _bound_field(nm.menu, pending)
    if field is None:
        return dataclasses.replace(
            r, effect="unverifiable", evidence=f"{label!r} is not on the fresh observation as one field"
        )
    if field.id in getattr(nm, "ambiguous_targets", ()):
        return dataclasses.replace(
            r, effect="unverifiable", evidence=f"{label!r} has ambiguous identity, including hidden peers"
        )
    if pending.get("mode", "native") == "native" and field.placeholder and (
        not pending.get("target_text_scope_signature")
        or pending["target_text_scope_signature"] != getattr(nm, "text_scope_signature", None)
    ):
        return dataclasses.replace(
            r, effect="unverifiable", evidence="the placeholder field group changed or its prior identity is unavailable"
        )
    secret = bool(pending.get("secret"))
    if field.input_type == "password":
        # a password field exposes whether it holds something, never what: that is not a confirmation
        ok = bool(field.has_value)
        return dataclasses.replace(
            r,
            effect="unverifiable" if ok else "suspected_noop",
            evidence=f"{label!r} holds {'a value' if ok else 'nothing'}; the {{secret}} typed into a "
            "password field cannot be read back",
        )
    holds = field.value or ""
    if secret and holds and set(holds) <= _MASK_CHARS:
        # Q19 R3: a browser password field reads back as bullets and is not marked as a password; it
        # cannot confirm what was typed, only how many characters it holds
        n = len(secret_value) if secret_value else None
        same = ", the length of the {secret}" if n == len(holds) else (f", not the {n} typed" if n else "")
        return dataclasses.replace(
            r,
            effect="unverifiable",
            evidence=f"{label!r} is masked and holds {len(holds)} characters{same}; its content cannot be read back",
        )
    was = _bound_field(prev, pending)
    before = (was.value or "") if was is not None else None
    if secret and secret_value is None:
        changed = before is not None and holds != before
        return dataclasses.replace(
            r,
            effect="unverifiable",
            evidence=f"{label!r} {'changed' if changed else 'did not change'}; a secret is compared only during the command that typed it",
        )
    intended = (secret_value if secret else pending.get("intended")) or ""
    if pending.get("web_text_range") is not None:
        # This operation preserves the raw prefix/suffix, including terminal whitespace.
        # Never feed it through the ordinary preview/rstrip-based replacement receipt.
        rb = pending.get("field_readback")
        if (not isinstance(rb, dict) or rb.get("complete") is not True
                or rb.get("producer") != {"name": "footwork.native", "version": 1}
                or rb.get("predicate") != "field_equals" or rb.get("edit_kind") != "selected_range"
                or rb.get("selected_range") != pending["web_text_range"]
                or rb.get("decision_target_id") != pending.get("target_id")
                or not isinstance(rb.get("expected_value"), str)
                or not isinstance(rb.get("observed_value"), str)
                or field.id not in getattr(nm, "exact_ax_values", ())
                or rb.get("role") != getattr(nm, "ax_roles", {}).get(field.id)
                or rb.get("frame") != list(getattr(nm, "frames", {}).get(field.id) or ())):
            return dataclasses.replace(r, effect="unverifiable", evidence="exact selected-range full-value readback is unavailable")
        exact = getattr(nm, "values", {}).get(field.id)
        if not isinstance(exact, str) or exact != rb["observed_value"]:
            return dataclasses.replace(r, effect="unverifiable", evidence="the fresh field differs from its exact selected-range readback")
        if exact == rb["expected_value"]:
            return dataclasses.replace(r, effect="confirmed",
                                       evidence="the exact full field matches the selected-range edit, preserving prefix and suffix")
        return dataclasses.replace(
            r, effect="suspected_noop" if exact == rb.get("before_value") else "partial",
            evidence="the exact full field does not match the selected-range edit's preserved prefix and suffix",
        )
    if pending.get("mode", "native") == "native":
        if _bounded_native_value(field):
            return dataclasses.replace(
                r, effect="unverifiable",
                evidence=f"{label!r} value preview is truncated; full content comparison is unavailable",
            )
        if pending["op"] == "append" and was is not None and _bounded_native_value(was):
            return dataclasses.replace(
                r, effect="unverifiable",
                evidence=f"{label!r} earlier value preview is truncated; full append comparison is unavailable",
            )
        raw = getattr(nm, "values", {}).get(field.id)
        if (pending["op"] == "type" and field.input_type == "textarea" and not secret
                and isinstance(raw, str) and raw.rstrip() != intended.rstrip()
                and raw.replace("\n", "") == intended.replace("\n", "")):
            return dataclasses.replace(
                r, effect="unverifiable",
                evidence="native multiline readback has a different internal LF pattern while every non-LF character "
                "matches; independent readback is needed, do not retype automatically",
            )
    alternates: tuple[str, ...] = ()
    if pending["op"] == "type":
        expected: str | None = intended
    else:
        expected = None if before is None else before + intended
        if before and pending.get("mode", "native") == "native":
            # the native bridge appends on a new line unless the exact value already ends with one;
            # the Driver strips that trailing newline from ``before``, so either way the field ends
            # up as the earlier text, one line break, and the insertion (G1 pilot, 2026-09-26)
            alternates = (before + "\n" + intended,)

    def show(x: str) -> str:
        return "{secret}" if secret else repr(x[:80])

    if expected is None:
        return dataclasses.replace(
            r, effect="unverifiable", evidence=f"{label!r} holds {show(holds)}; no earlier value to compare"
        )
    if any(holds.rstrip() == e.rstrip() for e in (expected, *alternates)):
        return dataclasses.replace(r, effect="confirmed", evidence=f"{label!r} now holds {show(holds)}")
    if before is not None and holds == before:
        return dataclasses.replace(
            r, effect="suspected_noop", evidence=f"{label!r} still holds {show(holds)}, not {show(expected)}"
        )
    what = "the text typed" if pending["op"] == "type" else "its earlier value plus the insertion"
    return dataclasses.replace(
        r, effect="partial", evidence=f"{label!r} changed and holds {show(holds)}, not {what}"
    )


def render_observation(nm: NativeMenu, *, text_chars: int = 3000, receipt: dict[str, Any] | None) -> str:
    m = nm.menu
    lines = []
    if receipt:
        lines.append(f"receipt: {receipt['text']}")
    flags = ", ".join(
        f"{k} {v}" for k, v in m.omitted.items() if k in ("elements_incomplete", "truncated", "cap")
    )
    lines.append(f"{nm.app_name}: {m.title!r}{'  [' + flags + ']' if flags else ''}")
    if m.omitted.get("elements_incomplete"):
        # Q19 R4: a partial view read as the whole page (D02: 10 of ~117 products)
        lines.append(
            "note: this observation is incomplete; the page holds more than is shown here, and an answer "
            "drawn from it covers only what is shown"
        )
    lines.append(f"{len(m.candidates)} elements:")
    for c in m.candidates:
        extra = f" = {c.value!r}" if c.value else ""
        if c.value_truncated:
            extra += " [value preview truncated]"
        if c.numeric is not None:
            extra += " numeric=" + json.dumps(c.numeric, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        if qualified_link_href(c) is not None:
            extra += f" href={c.href!r}"
        if c.native_row_control is not None:
            extra += " native_row=" + json.dumps(c.native_row_control, sort_keys=True)
        elif c.native_window_control is not None:
            extra += " native_window=" + json.dumps(c.native_window_control, sort_keys=True)
        elif c.native_infobar_control is not None:
            extra += " native_infobar=" + json.dumps(c.native_infobar_control, sort_keys=True)
        elif qualified_control_identity(c) is not None:
            extra += f" dom_id={c.native_dom_id!r} document={c.native_document_url!r}"
        if c.native_control_opaque:
            extra += " [opaque identifier; accessible name empty]"
        for key in ("checked", "pressed", "expanded"):
            if getattr(c, key) is not None:
                extra += f" {key}={getattr(c, key)}"
        if c.selected:
            extra += " selected"
        sect = f"  [{c.section}]" if c.section else ""
        lines.append(f"  [{c.id:>4}] {c.role:<10} {c.label!r}{extra}{sect}")
    txt = m.page_text
    lines.append(
        f"page text ({len(txt)} chars{', first ' + str(text_chars) if len(txt) > text_chars else ''}):"
    )
    lines.append(txt[:text_chars])
    return "\n".join(lines)


def observation_record(
    nm: NativeMenu,
    *,
    text_chars: int = 3000,
    receipt: dict[str, Any] | None,
    state: SessionState | None = None,
) -> dict[str, Any]:
    """Structured JSON mirror of ``render_observation`` using the same scrubbed fields.

    If ``state`` tracks session secrets whose environment values are absent or shorter than the
    3-char scrub floor, raw text/value fields are withheld rather than emitted unredacted.
    """
    m = nm.menu
    withheld = bool(state is not None and _unscrubbable_secret_names(state))
    flags = {
        k: v
        for k, v in m.omitted.items()
        if k in ("elements_incomplete", "truncated", "cap") and v
    }
    elements: list[dict[str, Any]] = []
    for c in m.candidates:
        item: dict[str, Any] = {
            "id": c.id,
            "role": c.role,
            "label": "{secret_withheld}" if withheld else c.label,
        }
        if c.operations:
            item["operations"] = sorted(c.operations)
        if c.value:
            item["value"] = "{secret_withheld}" if withheld else c.value
        if c.value_truncated:
            item["value_truncated"] = True
        if c.numeric is not None:
            item["numeric"] = c.numeric
        if qualified_link_href(c) is not None:
            item["href"] = "{secret_withheld}" if withheld else c.href
        if c.native_row_control is not None:
            item["native_row"] = "{secret_withheld}" if withheld else c.native_row_control
        elif c.native_window_control is not None:
            item["native_window"] = "{secret_withheld}" if withheld else c.native_window_control
        elif c.native_infobar_control is not None:
            item["native_infobar"] = "{secret_withheld}" if withheld else c.native_infobar_control
        elif qualified_control_identity(c) is not None:
            item["dom_id"] = "{secret_withheld}" if withheld else c.native_dom_id
            item["document"] = "{secret_withheld}" if withheld else c.native_document_url
        if c.native_control_opaque:
            item["opaque"] = True
        for key in ("checked", "pressed", "expanded"):
            val = getattr(c, key)
            if val is not None:
                item[key] = val
        if c.selected:
            item["selected"] = True
        if c.section:
            item["section"] = "{secret_withheld}" if withheld else c.section
        elements.append(item)
    receipt_summary: dict[str, Any] | None = None
    if receipt:
        receipt_summary = {}
        for k in ("effect", "evidence", "text", "dispatched"):
            if k not in receipt:
                continue
            val = receipt[k]
            if k != "dispatched" and val is None:
                continue
            if withheld and k in ("evidence", "text") and isinstance(val, str):
                receipt_summary[k] = "{secret_withheld}"
            else:
                receipt_summary[k] = val
    txt = m.page_text
    record: dict[str, Any] = {
        "schema": "footwork.observation",
        "version": 1,
        "snapshot_id": getattr(nm, "snapshot_id", None) or "",
        "app": nm.app_name,
        "title": "{secret_withheld}" if withheld else m.title,
        "incomplete": bool(flags),
        "elements": elements,
        "page_text": {
            "chars": len(txt),
            "shown": "{secret_withheld}" if withheld else txt[:text_chars],
            "truncated": bool(m.omitted.get("truncated")) or len(txt) > text_chars,
        },
    }
    if withheld:
        record["secrets_withheld"] = True
        record["secrets_withheld_reason"] = "unscrubbable_or_missing_env"
    if flags:
        record["flags"] = flags
    if receipt_summary is not None:
        record["receipt"] = receipt_summary
    return record


def _held_operations(state: SessionState, *, read_only: bool = False) -> Any:
    """The session holder's operations when the holder that start recorded is still the live one."""
    if not state.browser_holder:
        if read_only:
            raise NativeBridgeError("browser_holder_unavailable", "planning requires a live holder")
        return None
    from jevdual import browser_session_holder as bsh

    runtime = bsh.recorded_runtime(state.browser_holder, state.path)
    live = bsh.holder_live(runtime)
    if live is None or any(live.get(k) != state.browser_holder.get(k) for k in ("boot", "pid", "start")):
        if read_only:
            raise NativeBridgeError("browser_holder_unavailable", "the original browser holder is unavailable")
        state.log({"kind": "browser_holder_unavailable", "recorded": state.browser_holder.get("pid")})
        print("note: this session's browser holder is gone; this command builds its own driver, which needs "
              "the browser in front to attach", file=sys.stderr)
        return None
    return bsh.RemoteBrowserOperations(runtime)


def _withhold_observation(nm: Any) -> Any:
    """Replace all text/value/control fields of ``nm`` with ``{secret_withheld}`` when any tracked
    session secret cannot be scrubbed (missing or <3 chars), so raw secrets never persist."""
    w = "{secret_withheld}"
    m = nm.menu
    candidates = tuple(
        dataclasses.replace(
            c,
            label=w,
            value=w if c.value is not None else None,
            section=w if c.section is not None else None,
            placeholder=w if c.placeholder is not None else None,
            href=w if c.href is not None else None,
            options=(tuple(w for _ in c.options) if c.options is not None else None),
            native_dom_id=w if c.native_dom_id is not None else None,
            native_document_url=w if c.native_document_url is not None else None,
            native_row_control=None,
            native_window_control=None,
            native_infobar_control=None,
            native_control_qualified=False,
        )
        for c in m.candidates
    )
    by_id = {c.id: c for c in candidates}
    menu = dataclasses.replace(
        m,
        url=w if m.url else "",
        title=w if m.title else "",
        page_text=w if m.page_text else "",
        full_text=w if m.full_text else m.full_text,
        candidates=candidates,
        by_operation={op: tuple(by_id[c.id] for c in rows) for op, rows in m.by_operation.items()},
    )
    if dataclasses.is_dataclass(nm):
        changes: dict[str, Any] = {"menu": menu}
        if isinstance(getattr(nm, "values", None), dict):
            changes["values"] = {k: w for k in nm.values}
        if isinstance(getattr(nm, "fingerprints", None), dict):
            changes["fingerprints"] = {}
        if getattr(nm, "scope_address_bars", None) is not None:
            changes["scope_address_bars"] = tuple((key, w) for key, _ in nm.scope_address_bars)
        if getattr(nm, "chrome_scope", None) is not None:
            changes["chrome_scope"] = None
        return dataclasses.replace(nm, **changes)
    out = copy.copy(nm)
    out.menu = menu
    if isinstance(getattr(out, "values", None), dict):
        out.values = {k: w for k in out.values}
    if isinstance(getattr(out, "fingerprints", None), dict):
        out.fingerprints = {}
    if getattr(out, "chrome_scope", None) is not None:
        out.chrome_scope = None
    return out


async def bind(state: SessionState, *, read_only: bool = False):
    from jevdual.target_exclusion import (
        active_exclusion_policy,
        process_identity,
        resolve_driver_target_identity,
    )

    exclusion_policy = active_exclusion_policy(session_record=state.excluded_targets)
    if state.authority and state.mode == "browser":
        from jevdual.browser_driver import durable_authority_refusal

        refusal = durable_authority_refusal()
        raise NativeBridgeError(refusal["code"], refusal["message"])
    if _unscrubbable_secret_names(state):
        # The live window may still contain previously typed plaintext. Names
        # alone cannot redact it after its value disappears or becomes <3 chars.
        raise NativeBridgeError(
            "secret_unavailable",
            "restore this session's secret values (>=3 characters) before a new observation or action; status and replay remain available",
        )
    if state.mode == "browser":
        if not exclusion_policy.empty:
            browser_target_id = process_identity(
                state.pid,
                window_id=state.window_id,
                app_name=(state.app or "").removesuffix(" (footwork)").strip(),
                include_window_classes=bool(exclusion_policy.wm_classes or exclusion_policy.bundle_ids),
            )
            exclusion_policy.require_allowed(browser_target_id, context="bind")
        from jevdual.browser_driver import BrowserBridge, configured_driver

        current_url = state.last_url or None
        if read_only and state.browser_target.get("private_grant"):
            raise NativeBridgeError("private_preflight_unavailable", "private grant inspection requires a live session")
        if state.browser_target:
            from jevdual.browser_target import resolve

            with span("bind.resolve"):
                _, current_url = await resolve(state.pid, expected=state.browser_target)
        from jevdual.posture import ExecutionPolicy

        with span("bind.holder"):
            held = _held_operations(state, read_only=True) if read_only else _held_operations(state)
        if held is None and state.browser_target.get("private_grant"):
            from jevdual.private_browser import revoke

            revoke(state.browser_target["private_grant"])
            raise NativeBridgeError("private_holder_lost", "workspace holder unavailable, access revoked")
        if held is not None:
            from jevdual.browser_session_holder import HeldDriver

            driver = HeldDriver()
            bridge = BrowserBridge(driver, state.pid, state.window_id, policy=ExecutionPolicy(state.posture),  # type: ignore[arg-type]
                                   operations=held)
        else:
            driver = configured_driver(state.pid)
            bridge = BrowserBridge(driver, state.pid, state.window_id, policy=ExecutionPolicy(state.posture))  # type: ignore[arg-type]
        bridge.target_pin = state.browser_target
        try:
            # Tab handles are new on every get_browser_state call, even on the holder's one driver
            # (BH2), so a session rebinds by page whether or not a holder keeps its driver.
            with span("bind.attach"):
                await bridge.attach(expect_url=current_url)
        except BaseException:
            with contextlib.suppress(Exception):
                await driver.shutdown()
            raise
        state.browser_tab = bridge.tab_id or ""
        _attach_filmed(state, bridge)
        return driver, bridge
    from jevdual.effectors import desktop_effector

    driver = desktop_effector()
    from jevdual.effectors.cua import list_windows_input

    try:
        if not exclusion_policy.empty:
            target_identity = await resolve_driver_target_identity(
                driver,
                state.pid,
                window_id=state.window_id,
                app_name=state.app,
                policy=exclusion_policy,
            )
            exclusion_policy.require_allowed(target_identity, context="bind")
        windows = await driver.list_windows(list_windows_input(pid=state.pid, on_screen_only=True))
        if not any(window.window_id == state.window_id for window in windows.windows):
            raise NativeBridgeError("target_changed", "the original native window is unavailable; nothing dispatched")
    except BaseException:
        with contextlib.suppress(Exception):
            await driver.shutdown()
        raise
    if state.native_scope or state.finder_scope:
        bridge = _native_bridge(
            driver,
            state.pid,
            state.window_id,
            state.posture,
            native_scope=state.native_scope,
            finder_scope=state.finder_scope,
        )
    else:
        bridge = _native_bridge(driver, state.pid, state.window_id, state.posture)
    return driver, _filmed(state, bridge, exclusion_policy=exclusion_policy)


def _filmed(state: SessionState, bridge: Any, *, exclusion_policy: Any = None) -> Any:
    bridge.menu_budget = MenuBudget(native_menu_cap=state.native_menu_cap)
    if exclusion_policy is not None:
        bridge.exclusion_policy = exclusion_policy
    if state.app and not getattr(bridge, "_app_name_hint", ""):
        bridge._app_name_hint = state.app
    _attach_filmed(state, bridge)
    return bridge


def _attach_filmed(state: SessionState, bridge: Any) -> None:
    """Give a native or page bridge the session's filmed pointer, when the take films one."""
    if state.filmed:
        from jevdual.filmed import Filmed

        film_type = Filmed
        if state.mode == "browser" and state.filmed.get("profile", "legacy") != "legacy":
            from jevdual.browser_driver import PacedFilmed, fast_pacing_enabled

            if fast_pacing_enabled() and not state.browser_target.get("private_grant"):
                film_type = PacedFilmed
        bridge.filmed = film_type.from_record(state.filmed)
        bridge.filmed.trace_path = str(state.path / "pointer-gestures.jsonl")
        if state.excluded_targets:
            from jevdual.target_exclusion import ExclusionPolicy

            bridge.filmed._exclusion_policy = ExclusionPolicy.from_record(state.excluded_targets)
        if state.mode == "browser":
            import functools

            from jevdual.filmed import browser_scene_change

            bridge.scene = functools.partial(browser_scene_change, state.pid, state.window_id)


def _native_bridge(
    driver: Any,
    pid: int,
    wid: int,
    posture: str,
    *,
    native_scope: dict[str, str] | None = None,
    finder_scope: dict[str, Any] | None = None,
    exclusion_policy: Any = None,
    app_name: str = "",
) -> NativeBridge:
    """The operator's bridge: the session's posture, and a live identity check before every element
    action (the person may have changed the window since the operator looked)."""
    from jevdual.posture import ExecutionPolicy

    return NativeBridge(
        driver,
        pid,
        wid,
        policy=ExecutionPolicy(posture),
        live_check=True,
        window_controls=True,
        observation_guard=_native_scope_guard(native_scope) if native_scope else None,
        exclusion_policy=exclusion_policy,
        app_name=app_name,
        **({"finder_scope": finder_scope} if finder_scope else {}),
    )  # type: ignore[arg-type]


async def _observe_initial(
    bridge: Any, state: SessionState, *, capture_screenshot: bool
) -> tuple[Any, tuple[float, float]]:
    """Observe once during ``start`` and optionally capture its screenshot without double-observing."""
    import inspect

    shot: str | None = None
    if capture_screenshot and not state.browser_target.get("private_grant"):
        if state.secret_names:
            state.log({"kind": "screenshot withheld", "reason": "the session holds a secret"})
        else:
            shots = state.path / "screenshots"
            shots.mkdir(exist_ok=True)
            shot = str(shots / f"obs-{state.step:03d}-{int(time.time())}.png")
    started_at = time.time()
    fn = bridge.observe
    try:
        sig = inspect.signature(fn)
        accepts_shot = "screenshot_path" in sig.parameters or any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
        )
    except (TypeError, ValueError):
        accepts_shot = True
    if shot is not None and accepts_shot:
        nm = await fn(screenshot_path=shot)
    else:
        nm = await fn()
    return nm, (started_at, time.time())


def _start_cli_data(state: SessionState, nm: Any) -> dict[str, Any]:
    withhold = bool(_unscrubbable_secret_names(state))
    payload: dict[str, Any] = {
        "session": str(state.path),
        "mode": state.mode,
        "app": state.app,
        "pid": state.pid,
        "window_id": state.window_id,
        "posture": state.posture,
        "step": state.step,
        "snapshot_id": getattr(nm, "snapshot_id", state.last_snapshot),
        "title": "{secret_withheld}" if (withhold and nm.menu.title) else nm.menu.title,
        "url": "{secret_withheld}" if (withhold and nm.menu.url) else nm.menu.url,
        "elements_count": len(nm.menu.candidates),
        "elements_complete": bool(getattr(nm, "elements_complete", True)),
        "coordination_token": state.coordination_token or None,
        "filmed": state.filmed,
    }
    if state.take:
        payload["take"] = state.take["id"]
    if state.mode == "browser":
        payload["browser_tab"] = state.browser_tab or None
        payload["browser_target"] = state.browser_target or None
    if state.authority:
        payload["authority"] = state.authority
        payload["session_id"] = state.session_id
    return _safe_operation_value(state, payload)


async def observe(
    state: SessionState, bridge: NativeBridge, *, secret_value: str | None = None,
    unique_capture: bool = False, capture_screenshot: bool = True,
) -> tuple[NativeMenu, dict[str, Any] | None]:
    shot: str | None = None
    if state.browser_target.get("private_grant"):
        state.log({"kind": "screenshot withheld", "reason": "private workspace"})
    elif state.secret_names or secret_value:
        # the observation is scrubbed below, but pixels cannot be: once the session has handled a secret,
        # no screenshot is written. Keyed on the session's own record, not on whether the value is still
        # in the environment or long enough to scrub (secondary audit 2026-09-27, both rounds)
        state.log({"kind": "screenshot withheld", "reason": "the session holds a secret"})
    elif capture_screenshot:
        shots = state.path / "screenshots"
        shots.mkdir(exist_ok=True)
        stamp = time.time_ns() if unique_capture else int(time.time())
        shot = str(shots / f"obs-{state.step:03d}-{stamp}.png")
    started_at = time.time()
    nm = await bridge.observe(screenshot_path=shot)
    return finish_observation(
        state, nm, secret_value=secret_value, observed_interval=(started_at, time.time())
    )


def finish_observation(
    state: SessionState,
    nm: NativeMenu,
    *,
    secret_value: str | None = None,
    generation: str | None = None,
    observed_interval: tuple[float, float] | None = None,
    focus_changed: bool = False,
) -> tuple[NativeMenu, dict[str, Any] | None]:
    """Reconcile the prior action before replacing its observation baseline."""
    if _unscrubbable_secret_names(state):
        nm = _withhold_observation(nm)
    receipt = receipt_for(state, nm, secret_value=secret_value, focus_changed=focus_changed)
    nm = scrub(state, nm, secret_value)
    if receipt is not None and state.pending is not None:
        if state.pending.get("release_uncertain") is True:
            # Fresh window readback cannot prove a possibly held button was released;
            # retain release_uncertain until explicitly cleared/reconciled.
            receipt = None
        else:
            word = receipt["effect"]
            line = state.pending.get("line", "action")
            state.memory.append(f"step {state.step}: {line} -> {word}")
            if state.pending.get("action_id"):
                from jevdual.take_events import active

                receipt["action_id"] = state.pending["action_id"]
                if (current := active()) and current.id == state.pending["action_id"]:
                    current.effect = word
            state.log({"kind": "receipt", "action": state.pending, **receipt})
            state.pending = None
            state.row_intent = None
    state.remember(nm)
    if generation is not None:
        state.visual_generation = generation
    if state.authority:
        from jevdual.session_operations import native_resource

        start, end = observed_interval or (time.time(), time.time())
        state.log(
            {
                "kind": "observation",
                "schema_version": "1",
                "producer": {"name": "footwork.session", "version": 1},
                "session_id": state.session_id,
                "resource": native_resource(state.native_binding),
                "binding": state.native_binding,
                "observation": nm.snapshot_id,
                "generation": state.visual_generation,
                "native_scope": state.native_scope,
                "interval": {"start": start, "end": end},
                "coverage": {
                    "elements_complete": bool(getattr(nm, "elements_complete", False)),
                    "text_truncated": bool(getattr(nm, "text_truncated", False)),
                    "truncated": bool(getattr(nm, "truncated", False)),
                    "degraded": bool(getattr(nm, "degraded", False)),
                    "values_exact": False,
                    "omitted": nm.menu.omitted,
                },
                "text": nm.menu.page_text,
                "elements": [{k: getattr(c, k) for k in _CAND_FIELDS} for c in nm.menu.candidates],
                "limits": ["projection values may be previews; window creation identity is unavailable"],
            }
        )
    state.save()
    return nm, receipt


# ---- commands --------------------------------------------------------------------------------


#: how long a filmed browser start waits for the window to show its web area, how often it reads, and
#: how often it asks the browser to show its web content while none is shown. For about a second after
#: a launch the window of a Chrome may show no web area, and may not accept the request either (FP69,
#: FP84); the Driver, which makes the same request for a native session, allows the page's tree four seconds.
WEB_AREA_WAIT_S = 8.0
WEB_AREA_POLL_S = 0.1
WEB_AREA_ASK_S = 1.0


def _launched_without_page_accessibility(pid: int) -> bool | None:
    """Whether the browser process ``pid`` was launched without the switch that makes Chrome show a
    page's web area (``browser_driver.ACCESSIBILITY_SWITCH``), read from its own command line. None
    when that cannot be read."""
    import psutil

    from jevdual.browser_driver import ACCESSIBILITY_SWITCH

    try:
        return ACCESSIBILITY_SWITCH not in psutil.Process(pid).cmdline()
    except (psutil.Error, OSError, ValueError):
        return None


def _web_area_when_shown(pid: int, window_id: int) -> tuple[Any, str, str | None]:
    """The frame of the browser window's web area, how it was got (for start to print), and why not.

    The window is read for up to ``WEB_AREA_WAIT_S``, whatever else happens. While a reading finds no
    web area the browser is asked to show its web content (``ax.show_web_content``), again every
    ``WEB_AREA_ASK_S`` until one request is accepted; a request the browser does not accept is recorded
    with its answer and decides nothing, because the web area has appeared with no request made and
    has been absent when a request was refused. A browser that shows one already is not written to.
    The frame is recorded once and every page position is mapped from it, so it is taken only when two
    readings ``WEB_AREA_POLL_S`` apart agree. The window is found again for each reading.

    A refusal for a window that never showed one names the likely cause when the browser's own command
    line shows it: launched without the switch that forces page accessibility, which a filmed start
    passes only to a browser it launches."""
    from jevdual import ax

    began = time.monotonic()
    asked: list[str] = []  # each request's answer, in order: the attribute accepted, or the error
    accepted, last_ask, last, seen = False, -math.inf, None, False

    def how() -> str:
        return f"asked {len(asked)} times: {'; '.join(asked)}" if len(asked) > 1 else (
            f"asked: {asked[0]}" if asked else "")

    while True:
        win = ax.window_element(pid, window_id)
        found = ax.web_area_frame(win)
        waited = time.monotonic() - began
        if found is not None and found == last:
            return found, f"web area shown after {waited:.1f} s" + (f", {how()}" if asked else ""), None
        seen, last = seen or found is not None, found
        if waited >= WEB_AREA_WAIT_S:
            why = ("the browser window's web area did not keep one frame" if seen
                   else "the browser window shows no web area to film")
            try:
                shows = ax.outline(win)
            except Exception as exc:  # noqa: BLE001  (saying what the window shows helps; failing to is not the refusal)
                shows = f"nothing readable ({type(exc).__name__})"
            refusal = f"{why} ({how() + ', ' if asked else ''}waited {waited:.1f} s; the window shows {shows})"
            if not seen and _launched_without_page_accessibility(pid):
                # the likely cause, and one the person can act on: a filmed start passes the switch only to
                # a browser it launches itself, and this one was already running (FP90). Said as what was
                # read of this process, not as a rule about Chrome: a browser without the switch has shown
                # a web area before
                from jevdual.browser_driver import ACCESSIBILITY_SWITCH

                refusal += (f". This browser was already running without {ACCESSIBILITY_SWITCH}. Quit Footwork's "
                            "Chrome and start again so this start can launch it with page accessibility forced")
            return None, "", refusal
        if found is None and not accepted and waited - last_ask >= WEB_AREA_ASK_S:
            last_ask = waited
            try:
                asked.append(f"{ax.show_web_content(pid)} accepted at {waited:.1f} s")
                accepted = True
            except ax.AXError as exc:
                asked.append(f"{exc} at {waited:.1f} s")
        time.sleep(WEB_AREA_POLL_S)


def _start_motion_options(args: Any) -> None:
    if getattr(args, "pointer_motion", "off") == "filmed":
        _filmed_options(getattr(args, "mode", None), args)
    elif getattr(args, "timeline", False):
        raise ValueError("--timeline requires --pointer-motion filmed")
    elif getattr(args, "capture_fps", None) is not None:
        raise ValueError("--capture-fps requires --pointer-motion filmed")
    elif any(getattr(args, k, None) is not None for k in (
        "performance_profile", "cursor_footprint", "rest_candidate",
    )):
        raise ValueError("performance options require --pointer-motion filmed")


def _filmed_options(posture: str, args: Any) -> tuple[tuple[float, ...] | None, tuple[float, ...] | None]:
    """A filmed take's keep-out and rest position as given, in viewport CSS px, or ValueError saying why
    the take cannot start. Everything a filmed start refuses that the arguments alone decide, so it can be
    refused before anything is launched, navigated or read (SN8)."""
    from jevdual.filmed import _inside

    if posture != "exclusive_desktop":
        raise ValueError("--pointer-motion filmed moves the real pointer; it needs --mode exclusive_desktop")
    if (rate := getattr(args, "capture_fps", None)) is not None:
        from jevdual.performance import CaptureDwell, resolve

        if sys.platform not in ("darwin", "linux"):
            raise ValueError("--capture-fps is supported on Linux and macOS")
        CaptureDwell(resolve(getattr(args, "performance_profile", None)), rate)

    regions, alternatives, _ = _extra_geometry(args)
    keep = regions[0] if regions else None
    rest = _geometry_tuple(args.rest, 2, "--rest") if getattr(args, "rest", None) is not None else None
    if any(_inside(point, rect) for point in [rest, *alternatives] if point is not None for rect in regions):
        raise ValueError("the rest position is inside the keep-out")
    return keep, rest


def _geometry_tuple(raw: str, count: int, name: str) -> tuple[float, ...]:
    try:
        values = tuple(float(v) for v in raw.split(","))
    except (ValueError, TypeError, AttributeError):
        raise ValueError(f"{name} needs {count} finite numbers") from None
    if len(values) != count:
        raise ValueError(f"{name} needs {count} numbers, got {raw!r}")
    if not all(math.isfinite(n) for n in values):
        raise ValueError(f"{name} needs {count} finite numbers")
    if count == 4 and min(values[2:]) <= 0:
        raise ValueError(f"{name} needs positive width and height")
    return values


def _extra_geometry(args: Any) -> tuple[list, list, tuple | None]:
    regions = getattr(args, "keep_out", None) or []
    if isinstance(regions, str):
        regions = [regions]
    candidates = getattr(args, "rest_candidate", None) or []
    footprint = getattr(args, "cursor_footprint", None)
    if len(regions) > 16 or len(candidates) > 16:
        raise ValueError("at most 16 keep-outs and 16 additional rest positions")
    return ([_geometry_tuple(r, 4, "--keep-out") for r in regions],
            [_geometry_tuple(r, 2, "--rest-candidate") for r in candidates],
            _geometry_tuple(footprint, 4, "--cursor-footprint") if footprint is not None else None)


def _configure_performance(filmed: Any, args: Any) -> None:
    profile = getattr(args, "performance_profile", None)
    rate = getattr(args, "capture_fps", None)
    if rate is not None:
        filmed.configure_profile(profile, capture_fps=rate)
    elif profile:
        filmed.configure_profile(profile)
    regions, candidates, footprint = _extra_geometry(args)
    filmed.protect(*[(*filmed.viewport(x, y), w, h) for x, y, w, h in regions[1:]])
    filmed.rest_candidates = tuple(filmed.viewport(x, y) for x, y in candidates)
    filmed.cursor_footprint = footprint


def _filmed_setup(state: SessionState, args: Any) -> str | None:
    """Record a filmed take's geometry at start: the scene window, its web content origin, and the keep-out
    and rest position converted from viewport CSS px to screen points."""
    try:
        keep, rest = _filmed_options(state.posture, args)
    except ValueError as exc:
        return str(exc)
    if sys.platform == "linux":
        from jevdual.linux_filmed import filmed_setup_linux

        return filmed_setup_linux(state, args, keep=keep, rest=rest)
    from jevdual import ax
    from jevdual.filmed import Filmed

    try:
        win = ax.window_element(state.pid, state.window_id)
        window = ax.frame_of(win)
        if window is None:
            return "the scene window has no frame"
        shown = ""
        if state.mode == "browser":
            # a page position maps to a screen point from the web area's origin; the window's frame is no
            # substitute, and a browser no native session has read does not show its web area until asked
            web, shown, refusal = _web_area_when_shown(state.pid, state.window_id)
            if refusal:
                return refusal
        else:
            web = ax.web_area_frame(win)
    except (ax.AXError, ValueError) as exc:
        return str(exc)
    content = web or window
    origin = (content.x, content.y)
    filmed = Filmed(
        window=(window.x, window.y, window.w, window.h),
        content=(content.x, content.y, content.w, content.h),
        keep_out=(origin[0] + keep[0], origin[1] + keep[1], keep[2], keep[3]) if keep else None,
        rest=(origin[0] + rest[0], origin[1] + rest[1]) if rest else None,
        type_delay_ms=getattr(args, "type_delay_ms", 65),
    )
    if filmed.rest is not None and filmed.keep_out is not None:
        from jevdual.filmed import _inside

        if _inside(filmed.rest, filmed.keep_out):
            return "the rest position is inside the keep-out"
    _configure_performance(filmed, args)
    state.filmed = filmed.to_record()
    state.display_scale = _display_scale_for_rect(filmed.window)
    print(
        f"filmed take: content {content.w:.0f}x{content.h:.0f} at {content.x:.0f},{content.y:.0f}; "
        f"keep-out {filmed.keep_out}; rest {filmed.rest}"
        + (f"; {shown}" if shown else "")
    )
    return None


async def _require_session_target_allowed(state: SessionState, *, context: str) -> None:
    from jevdual.target_exclusion import (
        active_exclusion_policy,
        process_identity,
        resolve_driver_target_identity,
    )

    policy = active_exclusion_policy(session_record=state.excluded_targets)
    if policy.empty:
        return
    clean_app = (state.app or "").removesuffix(" (footwork)").strip()
    target = process_identity(
        state.pid,
        window_id=state.window_id,
        app_name=clean_app,
        include_window_classes=bool(policy.wm_classes or policy.bundle_ids),
    )
    policy.require_allowed(target, context=context)
    if state.mode == "native" and not target.bundle_id and (policy.bundle_ids or policy.wm_classes or policy.app_names):
        from jevdual.effectors import desktop_effector

        driver = desktop_effector()
        try:
            enriched = await resolve_driver_target_identity(
                driver,
                state.pid,
                window_id=state.window_id,
                app_name=clean_app,
                policy=policy,
            )
            policy.require_allowed(enriched, context=context)
        finally:
            with contextlib.suppress(Exception):
                await driver.shutdown()


async def cmd_point(args: Any) -> int:
    """Filmed take: rest the pointer over the one element named LABEL. Nothing is delivered; the page's
    own hover state shows because the real pointer is there. Finds containers the Driver collapses."""
    from jevdual.filmed import Filmed, FilmedRefusal
    from jevdual.target_exclusion import ExcludedTargetPolicyError, ExcludedTargetRefusal

    fmt = getattr(args, "format", "text")
    state = SessionState.load(session_dir(args.session))
    try:
        await _require_session_target_allowed(state, context="point")
    except ExcludedTargetPolicyError as exc:
        if fmt == "json":
            print(json.dumps({"outcome": "refused", "code": exc.code, "reason": str(exc), "dispatched": False}, sort_keys=True))
        return _refuse_exclusion_policy_error(exc, prefix="point refused")
    except ExcludedTargetRefusal as exc:
        if fmt == "json":
            print(json.dumps({"outcome": "refused", **exc.to_data()}, sort_keys=True))
        return _refuse_excluded_target(exc, prefix="point refused")
    if not state.filmed:
        msg = "point needs a filmed take (footwork start ... --pointer-motion filmed)"
        print(msg, file=sys.stderr)
        if fmt == "json":
            print(json.dumps({"outcome": "refused", "code": "requires_filmed_take", "reason": msg}, sort_keys=True))
        return 2
    filmed = Filmed.from_record(state.filmed)
    filmed.trace_path = str(state.path / "pointer-gestures.jsonl")
    if state.excluded_targets:
        from jevdual.target_exclusion import ExclusionPolicy

        filmed._exclusion_policy = ExclusionPolicy.from_record(state.excluded_targets)
    if sys.platform == "linux":
        from jevdual.linux_point import cmd_point as linux_point

        return await linux_point(state, filmed, args.label, fmt=fmt)
    from jevdual import ax

    try:
        hits = await asyncio.to_thread(ax.labelled, ax.window_element(state.pid, state.window_id), args.label)
    except ax.AXError as exc:
        safe_exc = _scrub_or_withhold(state, str(exc))
        print(f"point refused: {safe_exc}", file=sys.stderr)
        if fmt == "json":
            print(json.dumps({"outcome": "refused", "code": "ax_error", "reason": safe_exc}, sort_keys=True))
        return 4
    exact = [h for h in hits if h[1].casefold() == args.label.casefold()]
    hits = exact or hits
    names = sorted({h[1] for h in hits})
    if len(names) != 1:
        safe_names = [_scrub_or_withhold(state, n) for n in names[:4]]
        safe_arg = _scrub_or_withhold(state, args.label)
        why = "no element" if not names else f"{len(names)} elements ({', '.join(repr(n[:40]) for n in safe_names)})"
        safe_reason = f"{why} named {safe_arg!r}"
        print(f"point refused: {safe_reason}", file=sys.stderr)
        if fmt == "json":
            print(
                json.dumps(
                    {
                        "outcome": "refused",
                        "code": "target_not_found" if not names else "target_ambiguous",
                        "reason": safe_reason,
                    },
                    sort_keys=True,
                )
            )
        return 4
    role, name, frame = hits[0]
    safe_name = _scrub_or_withhold(state, name)
    try:
        record = await filmed.approach((frame.x, frame.y, frame.w, frame.h), safe_name)
    except ExcludedTargetRefusal as exc:
        if fmt == "json":
            print(json.dumps({"outcome": "refused", **exc.to_data()}, sort_keys=True))
        return _refuse_excluded_target(exc, prefix="point refused")
    except FilmedRefusal as refusal:
        safe_reason = _scrub_or_withhold(state, refusal.reason)
        state.filmed = filmed.to_record()
        state.log({"kind": "point", "label": safe_name, "refused": refusal.code, "reason": safe_reason})
        state.save()
        print(f"point refused: {refusal.code}: {safe_reason}", file=sys.stderr)
        if fmt == "json":
            print(
                json.dumps(
                    {
                        "outcome": "refused",
                        "code": refusal.code,
                        "reason": safe_reason,
                        "label": safe_name,
                    },
                    sort_keys=True,
                )
            )
        return 4
    state.filmed = filmed.to_record()
    state.log({"kind": "point", "role": role, **record})
    state.save()
    if fmt == "json":
        payload: dict[str, Any] = {
            "outcome": record.get("outcome", "arrived"),
            "kind": "point",
            "role": role,
            "label": safe_name,
            "from": list(record["from"]) if "from" in record else None,
            "to": list(record["to"]) if "to" in record else None,
            "samples": record.get("samples", 0),
        }
        if "motion_telemetry" in record:
            payload["motion_telemetry"] = record["motion_telemetry"]
        print(json.dumps(payload, sort_keys=True))
    else:
        print(f"pointing at {role} {safe_name[:60]!r} ({record.get('samples', 0)} samples)")
    return 0


async def cmd_keep_out(args: Any) -> int:
    """Filmed take: arm the keep-out when the frame it protects appears, or turn it off."""
    from jevdual.filmed import Filmed, _inside

    state = SessionState.load(session_dir(args.session))
    if not state.filmed:
        print("keep-out needs a filmed take (footwork start ... --pointer-motion filmed)", file=sys.stderr)
        return 2
    filmed = Filmed.from_record(state.filmed)
    filmed.trace_path = str(state.path / "pointer-gestures.jsonl")
    if args.rect.strip().lower() == "off":
        filmed.keep_out = None
        filmed.protected = ()
    else:
        try:
            x, y, w, h = _geometry_tuple(args.rect, 4, "keep-out")
        except ValueError:
            print(f"keep-out takes X,Y,W,H or off, got {args.rect!r}", file=sys.stderr)
            return 2
        filmed.keep_out = (filmed.content[0] + x, filmed.content[1] + y, w, h)
        for name, point in (("rest position", filmed.rest), ("pointer", filmed.last_pointer)):
            if point is not None and _inside(tuple(point), filmed.keep_out):
                print(f"keep-out refused: the {name} {point} is inside it", file=sys.stderr)
                return 4
    state.filmed = filmed.to_record()
    state.log({"kind": "keep_out", "rect": filmed.keep_out})
    state.save()
    if _CLI_JSON_MODE.get():
        _record_cli_data(
            _safe_operation_value(
                state,
                {
                    "session": str(state.path),
                    "keep_out": list(filmed.keep_out) if filmed.keep_out is not None else None,
                    "filmed": state.filmed,
                },
            ),
            clear_output=True,
        )
    print(f"keep-out {filmed.keep_out}")
    return 0


async def cmd_park(args: Any) -> int:
    """Filmed take: move the pointer to the rest position, or to X Y in viewport CSS px."""
    from jevdual.filmed import Filmed, FilmedRefusal
    from jevdual.target_exclusion import ExcludedTargetPolicyError, ExcludedTargetRefusal

    fmt = getattr(args, "format", "text")
    state = SessionState.load(session_dir(args.session))
    try:
        await _require_session_target_allowed(state, context="park")
    except ExcludedTargetPolicyError as exc:
        if fmt == "json":
            print(json.dumps({"outcome": "refused", "code": exc.code, "reason": str(exc), "dispatched": False}, sort_keys=True))
        return _refuse_exclusion_policy_error(exc, prefix="park refused")
    except ExcludedTargetRefusal as exc:
        if fmt == "json":
            print(json.dumps({"outcome": "refused", **exc.to_data()}, sort_keys=True))
        return _refuse_excluded_target(exc, prefix="park refused")
    if not state.filmed:
        msg = "park needs a filmed take (footwork start ... --pointer-motion filmed)"
        print(msg, file=sys.stderr)
        if fmt == "json":
            print(json.dumps({"outcome": "refused", "code": "requires_filmed_take", "reason": msg}, sort_keys=True))
        return 2
    if (args.x is None) != (args.y is None):
        msg = "park takes both X and Y, or neither (the rest position)"
        print(msg, file=sys.stderr)
        if fmt == "json":
            print(json.dumps({"outcome": "refused", "code": "arguments_invalid", "reason": msg}, sort_keys=True))
        return 2
    filmed = Filmed.from_record(state.filmed)
    filmed.trace_path = str(state.path / "pointer-gestures.jsonl")
    if state.excluded_targets:
        from jevdual.target_exclusion import ExclusionPolicy

        filmed._exclusion_policy = ExclusionPolicy.from_record(state.excluded_targets)
    point = filmed.viewport(args.x, args.y) if args.x is not None else None
    try:
        if getattr(args, "reveal", None) is not None:
            if point is not None or getattr(args, "place", False):
                print("--reveal cannot be combined with --place or explicit coordinates", file=sys.stderr)
                return 2
            try:
                x, y, w, h = _geometry_tuple(args.reveal, 4, "--reveal")
            except ValueError as exc:
                print(str(exc), file=sys.stderr)
                return 2
            record = await filmed.voluntary_park(
                (*filmed.viewport(x, y), w, h), hover_dependent=args.hover_dependent, force=True
            )
            state.filmed = filmed.to_record()
            state.log(record)
            state.save()
            _record_cli_data(record, clear_output=True)
            print(json.dumps(record, sort_keys=True) if fmt == "json" else f"reveal {record['reason']}")
            return 0 if record["reason"] in ("hover_dependency", "result_clear", "parked") else 4
        if getattr(args, "hover_dependent", False):
            print("--hover-dependent requires --reveal", file=sys.stderr)
            return 2
        record = filmed.place(point) if getattr(args, "place", False) else await filmed.park(point)
    except ExcludedTargetRefusal as exc:
        if fmt == "json":
            print(json.dumps({"outcome": "refused", **exc.to_data()}, sort_keys=True))
        return _refuse_excluded_target(exc, prefix="park refused")
    except FilmedRefusal as refusal:
        safe_reason = _scrub_or_withhold(state, refusal.reason)
        state.filmed = filmed.to_record()
        state.log({"kind": "park", "refused": refusal.code, "reason": safe_reason})
        state.save()
        print(f"park refused: {refusal.code}: {safe_reason}", file=sys.stderr)
        if fmt == "json":
            print(
                json.dumps(
                    {"outcome": "refused", "code": refusal.code, "reason": safe_reason},
                    sort_keys=True,
                )
            )
        return 4
    state.filmed = filmed.to_record()
    state.log({"kind": "park", **record})
    state.save()
    to = record["to"]
    if fmt == "json":
        payload: dict[str, Any] = {
            "outcome": record.get("outcome", "arrived"),
            "kind": record.get("kind", "park"),
            "from": list(record["from"]) if "from" in record else None,
            "to": list(to),
            "samples": record.get("samples", 0),
        }
        if "motion_telemetry" in record:
            payload["motion_telemetry"] = record["motion_telemetry"]
        print(json.dumps(payload, sort_keys=True))
    else:
        print(f"parked at {to[0]:.1f},{to[1]:.1f} ({record.get('samples', 0)} samples)")
    return 0


async def cmd_start(args: Any) -> int:
    """Initialize a replacement separately; a refused start must not erase the prior trail."""
    from jevdual.private_browser import validate_start
    from jevdual.target_exclusion import (
        ExcludedTargetPolicyError,
        ExcludedTargetRefusal,
        TargetIdentity,
        active_exclusion_policy,
        process_identity,
    )

    try:
        validate_start(args)
        _start_motion_options(args)
        exclusion_policy = active_exclusion_policy(args=args)
    except ExcludedTargetPolicyError as exc:
        return _refuse_exclusion_policy_error(exc, prefix="not starting")
    except ValueError as exc:
        print(f"not starting: {exc}", file=sys.stderr)
        return 2
    if not exclusion_policy.empty:
        if getattr(args, "browser", False):
            try:
                exclusion_policy.require_allowed(TargetIdentity(app_name="Google Chrome"), context="start")
            except ExcludedTargetRefusal as exc:
                return _refuse_excluded_target(exc, prefix="not starting")
        else:
            explicit_pid = getattr(args, "pid", None)
            app_explicit = bool(getattr(args, "app", None)) and _CLI_APP_EXPLICIT.get()
            precheck_app = (args.app or "") if (app_explicit or explicit_pid is None) else ""
            try:
                pre_identity = (
                    process_identity(
                        explicit_pid,
                        app_name=precheck_app,
                        include_window_classes=bool(
                            exclusion_policy.wm_classes or exclusion_policy.bundle_ids
                        ),
                    )
                    if explicit_pid is not None
                    else TargetIdentity(app_name=precheck_app)
                )
                exclusion_policy.require_allowed(pre_identity, context="start")
            except ExcludedTargetRefusal as exc:
                return _refuse_excluded_target(exc, prefix="not starting")
    directory = session_dir(args.session)
    names = (
        "session.json",
        "session.jsonl",
        "pointer-gestures.jsonl",
        "take-events.jsonl",
        STOP_REQUEST_FILE,
        carry.CARRIES,
        carry.SNAPSHOTS,
        grants.GRANTS,
    )
    prior = directory / "session.json"
    durable = bool(getattr(args, "authority", None)) or (prior.exists() and SessionState.load(directory).authority)
    try:
        previous_holder = json.loads(prior.read_text()).get("browser_holder") if prior.exists() else None
    except (OSError, ValueError):
        previous_holder = None
    # One driver per browser, and none left behind: the session being replaced keeps its holder's
    # DevTools connection open, which a replacement's holder would see as a second client and refuse
    # to send past. So it is retired before the replacement binds. The prior session's files stay
    # until publication; without its holder its later commands bind a driver of their own, as with
    # FOOTWORK_BROWSER_HOLDER=0.
    try:
        await _retire_holder(previous_holder, directory, required=True)
    except Exception as exc:  # noqa: BLE001 - a holder that may still be connected blocks the start
        print(f"not starting: the replaced session's browser holder did not stop: {exc}", file=sys.stderr)
        return 2
    if durable or not any((directory / name).exists() for name in names):
        return await _start_new(args)
    import shutil
    import tempfile
    with tempfile.TemporaryDirectory(prefix=".footwork-start-", dir=directory.parent) as temporary:
        staged = Path(temporary)
        staged_args = copy.copy(args)
        staged_args.session = str(staged)
        staged_args._staged_start = True
        try:
            code = await _start_new(staged_args)
        except (ExcludedTargetRefusal, ExcludedTargetPolicyError):
            raise
        except Exception as exc:  # noqa: BLE001 - failed replacement diagnostics belong to its staging area
            from jevdual.cli import _stopped

            return _stopped(staged_args, exc)
        finally:
            # run_command revokes a take reservation created by a failed start; it reads the caller's args.
            if getattr(staged_args, "_created_reservation", ""):
                args._created_reservation = staged_args._created_reservation
        if code != 0:
            return code
        replacement = json.loads((staged / "session.json").read_text())
        replacement["dir"] = str(directory)
        (staged / "session.json").write_text(json.dumps(replacement, indent=1))
        # Initialization and driver cleanup succeeded. Publish only owned session files,
        # retaining the old versions until all replacement writes can be rolled back.
        backup = staged / "previous"
        backup.mkdir()
        touched = []
        try:
            for name in names:
                target = directory / name
                if target.exists():
                    os.replace(target, backup / name)
                touched.append(name)
                source = staged / name
                if source.exists():
                    os.replace(source, target)
            shots = staged / "screenshots"
            if shots.exists():
                destination = directory / "screenshots"
                destination.mkdir(exist_ok=True)
                for shot in shots.iterdir():
                    target = destination / shot.name
                    if target.exists():
                        target = destination / f"{shot.stem}-{uuid.uuid4().hex}{shot.suffix}"
                    shutil.move(str(shot), target)
        except Exception as exc:  # noqa: BLE001 - retain old state if publication fails
            for name in touched:
                saved = backup / name
                if saved.exists():
                    os.replace(saved, directory / name)
                else:
                    (directory / name).unlink(missing_ok=True)
            await _retire_holder(replacement.get("browser_holder"), directory)
            from jevdual.cli import _stopped

            return _stopped(staged_args, exc)
    print(f"\nsession: {directory}  (export FOOTWORK_SESSION={directory} to omit --session)")
    return 0


async def _retire_holder(record: Any, directory: Path, *, required: bool = False) -> None:
    """Retire a session's recorded holder. With ``required`` a holder that may still be running
    raises; otherwise this is best-effort cleanup."""
    if not record:
        return  # no holder recorded
    from jevdual import browser_session_holder as bsh

    if not isinstance(record, dict) or not record.get("pid"):
        if required:  # a holder was recorded, but which process it is cannot be established
            raise bsh.HolderRetireUnknown(0, "is recorded without a PID")
        return
    try:
        await bsh.retire_settled(bsh.recorded_runtime(record, directory), expected=record)
    except Exception:
        if required:
            raise


async def _start_new(args: Any) -> int:
    from jevdual.effectors import desktop_effector, require_available
    from jevdual.native import (
        address_bar,
        find_window,
        find_window_for_pid,
        navigate_in_window,
        new_window,
        require_accessibility,
    )
    from jevdual.target_exclusion import (
        ExcludedTargetPolicyError,
        ExcludedTargetRefusal,
        active_exclusion_policy,
        process_identity,
        resolve_driver_target_identity,
    )

    try:
        exclusion_policy = active_exclusion_policy(args=args)
    except ExcludedTargetPolicyError as exc:
        return _refuse_exclusion_policy_error(exc, prefix="not starting")

    # Refuse a missing implementation before resetting any prior session or
    # launching Chrome. Import availability does not create a native runtime.
    require_available("browser" if getattr(args, "browser", False) else "desktop")
    d = session_dir(args.session)
    operations = getattr(args, "_operations", None)
    durable = bool(getattr(args, "authority", None))
    explicit_pid = getattr(args, "pid", None)
    explicit_window_id = getattr(args, "window_id", None)
    if explicit_window_id is not None and (
        explicit_pid is None or type(explicit_window_id) is not int or not 0 < explicit_window_id <= 0xFFFFFFFF
        or getattr(args, "window", None) is not None or getattr(args, "browser", False) or getattr(args, "url", None)
    ):
        print("not starting: --window-id requires a positive native CGWindowID and --pid; "
              "--window, --browser and --url are incompatible", file=sys.stderr)
        return 2
    if getattr(args, "browser", False) and getattr(args, "native_menu_cap", 160) != 160:
        print("not starting: --native-menu-cap requires a native session", file=sys.stderr)
        return 2
    if explicit_pid is not None and (explicit_pid <= 0 or getattr(args, "browser", False)):
        print("not starting: --pid requires a positive native process ID", file=sys.stderr)
        return 2
    native_scope = {}
    finder_scope = {}
    ticket_scope = {}
    if getattr(args, "finder_manifest", None):
        if not durable or getattr(args, "browser", False) or args.app != "Finder":
            print("not starting: --finder-manifest requires durable native Finder", file=sys.stderr)
            return 2
        from jevdual.finder_targets import bind as bind_file

        manifest = json.loads(Path(args.finder_manifest).read_text())
        selector = "file:" + str(Path(manifest["root"]) / manifest["paths"]["source"])
        finder_scope = {"manifest": manifest, "binding": bind_file(manifest, selector).to_record()}
    if getattr(args, "native_url", None) or getattr(args, "native_title", None):
        if (
            not durable
            or getattr(args, "browser", False)
            or args.app not in ("Google Chrome", "Chrome")
            or not getattr(args, "native_url", None)
        ):
            print(
                "not starting: native URL/title scope requires durable native Chrome and --native-url",
                file=sys.stderr,
            )
            return 2
        native_scope = {"url": args.native_url, "title": args.native_title or ""}
        _native_scope_guard(native_scope)
    if getattr(args, "ticket_manifest", None):
        if (
            not durable
            or getattr(args, "browser", False)
            or args.app not in ("Google Chrome", "Chrome")
            or not native_scope
            or not native_scope["title"]
        ):
            raise NativeBridgeError(
                "ticket_scope_invalid",
                "ticket enrollment requires durable native Chrome and exact URL/title scope",
            )
        from jevdual.ticket_evidence import bind as bind_ticket
        from jevdual.ticket_evidence import normalize_origin

        spec = json.loads(Path(args.ticket_manifest).read_text())
        if set(spec) not in (
            {"database", "url", "expected", "artifact", "root"},
            {"database", "url", "expected", "artifact", "root", "completion_policy"},
        ):
            raise NativeBridgeError("ticket_scope_invalid", "ticket manifest has unsupported fields")
        ticket_scope = bind_ticket(**spec)
        if normalize_origin(native_scope["url"]) != ticket_scope["url"]:
            raise NativeBridgeError("ticket_scope_invalid", "ticket origin differs from the native scope")
    old_metadata = d / "session.json"
    if durable or (old_metadata.exists() and SessionState.load(d).authority):
        if getattr(args, "browser", False) or getattr(args, "url", None):
            print(
                "not starting: durable native start binds an existing window; browser/url startup is unsupported",
                file=sys.stderr,
            )
            return 2
        if d.exists() and any(d.iterdir()):
            print(
                "not starting: durable sessions require a fresh directory; history is retained",
                file=sys.stderr,
            )
            return 2
        if operations is None:
            print("not starting: durable authority ownership is required", file=sys.stderr)
            return 2
    if not getattr(args, "browser", False):
        require_accessibility()
    d.mkdir(parents=True, exist_ok=True)
    # a new session inherits nothing: no carried value or destination snapshot from an older one in
    # the same directory can be used as if it were read in this one (secondary audit: stale carries)
    for old in (
        "session.json",
        "session.jsonl",
        "pointer-gestures.jsonl",
        "take-events.jsonl",
        STOP_REQUEST_FILE,
        carry.CARRIES,
        carry.SNAPSHOTS,
        grants.GRANTS,
    ):
        (d / old).unlink(missing_ok=True)
    if getattr(args, "browser", False):
        return await _start_browser(args, d)
    driver = desktop_effector()
    try:
        try:
            if explicit_pid is not None:
                pid = explicit_pid
                wid, title = await find_window_for_pid(
                    driver, pid, title_contains=args.window or "",
                    **({"window_id": explicit_window_id} if explicit_window_id is not None else {}),
                )
            else:
                pid, wid, title = await find_window(driver, args.app, title_contains=args.window or "")
            if finder_scope:
                from jevdual.effectors.cua import list_windows_input
                from jevdual.finder_targets import FinderBinding, FinderTargetError, resolve, resolve_marker

                windows = await driver.list_windows(list_windows_input(pid=pid, on_screen_only=True))
                matches = []
                for window in windows.windows:
                    if explicit_window_id is not None and window.window_id != explicit_window_id:
                        continue
                    if args.window and args.window.casefold() not in window.title.casefold():
                        continue
                    try:
                        resolve(
                            pid,
                            window.window_id,
                            FinderBinding.from_record(finder_scope["binding"]),
                            finder_scope["manifest"],
                        )
                    except FinderTargetError as exc:
                        if exc.reason == "file_target_missing":
                            continue
                        raise
                    matches.append(window)
                if len(matches) != 1:
                    raise LookupError("the owned Finder asset must appear in exactly one complete window")
                wid, title = matches[0].window_id, matches[0].title
                destination = str(
                    Path(finder_scope["manifest"]["root"])
                    / Path(finder_scope["manifest"]["paths"]["organized"]).parent
                )
                destinations = []
                for window in windows.windows:
                    if window.title != Path(destination).name:
                        continue
                    try:
                        destinations.append(
                            resolve_marker(pid, window.window_id, finder_scope["manifest"], destination)
                        )
                    except FinderTargetError as exc:
                        if exc.reason == "file_destination_unverified":
                            continue
                        raise
                if len(destinations) > 1:
                    raise LookupError("the owned Finder destination must appear in exactly one window")
                if destinations:
                    finder_scope["destination_window"] = destinations[0]
        except LookupError as exc:
            # not running, installed but not running, or no on-screen window: say which, no traceback
            msg = str(exc)
            if "has no on-screen window" in msg:
                app_for_hint = args.app if (getattr(args, "app", None) and _CLI_APP_EXPLICIT.get()) else None
                hint_suffix = await _sibling_windowed_app_hint(driver, app_for_hint, explicit_pid)
                if hint_suffix:
                    msg += hint_suffix
                err_code = "no_windows_for_pid" if explicit_pid is not None else "no_on_screen_window"
                _record_cli_error(err_code, msg)
            print(f"not starting: {msg}", file=sys.stderr)
            return 2
        app_explicit = bool(getattr(args, "app", None)) and _CLI_APP_EXPLICIT.get()
        if not exclusion_policy.empty:
            try:
                resolved_identity = await resolve_driver_target_identity(
                    driver,
                    pid,
                    window_id=wid,
                    app_name=(args.app or "") if (app_explicit or explicit_pid is None) else "",
                    policy=exclusion_policy,
                )
                exclusion_policy.require_allowed(resolved_identity, context="start")
            except ExcludedTargetRefusal as exc:
                return _refuse_excluded_target(exc, prefix="not starting")
        state = SessionState(
            dir=str(d),
            app=args.app or "",
            pid=pid,
            window_id=wid,
            task=args.task,
            requirements=_split(args.require, ";"),
            authorized=_split(args.authorize, ","),
            answer_expected=args.answer,
            posture=getattr(args, "mode", None) or "background_only",
            native_menu_cap=getattr(args, "native_menu_cap", 160),
            excluded_targets=exclusion_policy.to_record(),
        )
        if getattr(args, "pointer_motion", "off") == "filmed":
            refusal = _filmed_setup(state, args)
            if refusal:
                print(f"not starting: {refusal}", file=sys.stderr)
                return 2
        if durable:
            from jevdual.session_operations import native_identity

            state.authority = str(Path(args.authority).resolve())
            state.session_id = uuid.uuid4().hex
            state.native_binding = native_identity(pid, wid)
            state.native_scope = native_scope
            state.finder_scope = finder_scope
            state.ticket_scope = ticket_scope
        bridge = _filmed(
            state,
            _native_bridge(
                driver,
                pid,
                wid,
                state.posture,
                native_scope=state.native_scope,
                finder_scope=state.finder_scope,
            ),
            exclusion_policy=exclusion_policy,
        )
        initial = None
        initial_interval: tuple[float, float] | None = None
        if explicit_pid is not None:
            try:
                initial, initial_interval = await _observe_initial(
                    bridge, state, capture_screenshot=not bool(args.url)
                )
            except ExcludedTargetRefusal as exc:
                return _refuse_excluded_target(exc, prefix="not starting")
            if (initial.pid, initial.window_id) != (pid, wid):
                print(
                    "not starting: the observed process/window does not match the requested app and PID",
                    file=sys.stderr,
                )
                return 2
            if not app_explicit:
                inferred = (initial.app_name or "").strip()
                if not inferred:
                    print(
                        f"not starting: could not infer application name for PID {pid}; pass --app explicitly",
                        file=sys.stderr,
                    )
                    return 2
                if not exclusion_policy.empty:
                    try:
                        exclusion_policy.require_allowed(
                            process_identity(
                                pid,
                                window_id=wid,
                                app_name=inferred,
                                include_window_classes=bool(
                                    exclusion_policy.wm_classes or exclusion_policy.bundle_ids
                                ),
                            ),
                            context="start",
                        )
                    except ExcludedTargetRefusal as exc:
                        return _refuse_excluded_target(exc, prefix="not starting")
                args.app = inferred
                state.app = inferred
            elif initial.app_name != args.app:
                print(
                    "not starting: the observed process/window does not match the requested app and PID",
                    file=sys.stderr,
                )
                return 2
        if state.filmed:
            from jevdual.coordination import CoordinationError

            claim = getattr(args, "_coordination_claim", None)
            if claim is None:
                raise CoordinationError("filming requires the coordinated command entrypoint")
            if explicit_pid is not None and not app_explicit:
                from jevdual.point_drag import app_claim_resources

                reserve_resources = app_claim_resources(state.app)
                await claim.expand(reserve_resources)
                state.coordination_token = claim.registry.reserve(claim, reserve_resources)
            else:
                state.coordination_token = claim.registry.reserve(claim, claim.resources)
            args._created_reservation = state.coordination_token
        print(f"bound {args.app} window {wid} {title[:60]!r} ({state.posture})")
        if args.url:
            from urllib.parse import urlsplit

            # the session gets a window of its own; the person keeps theirs
            try:
                wid, title = await new_window(bridge, args.app)
            except RuntimeError as exc:
                if "requires_foreground" in str(exc) or "human_active" in str(exc):
                    print(
                        f"not starting: opening a session window takes the foreground (Command-N) and this "
                        f"session is {state.posture}. Use --browser for a web page, bind a window you opened "
                        "with --window, or grant --mode foreground_permitted.",
                        file=sys.stderr,
                    )
                    return 2
                raise
            state.window_id = wid
            bridge = _filmed(
                state,
                _native_bridge(driver, pid, wid, state.posture),
                exclusion_policy=exclusion_policy,
            )
            print(f"opened a new window {wid} for the session")
            nm = await navigate_in_window(bridge, args.url)
            bar = address_bar(nm)
            shown = (bar.value or "") if bar else ""
            host = urlsplit(args.url).netloc
            if host and host not in shown and host not in nm.menu.page_text:
                print(f"the address bar reads {shown[:80]!r}, not {host}; not starting", file=sys.stderr)
                return 2
            print(f"opened {args.url} in a new tab")
        if getattr(args, "timeline", False):
            from jevdual.take_events import begin

            begin(state)
        state.log({"kind": "start", "task": args.task, "requirements": state.requirements, "app": args.app})
        if initial is not None and not args.url:
            nm, _ = finish_observation(state, initial, observed_interval=initial_interval)
        else:
            try:
                nm, _ = await observe(state, bridge)
            except ExcludedTargetRefusal as exc:
                return _refuse_excluded_target(exc, prefix="not starting")
        if _CLI_JSON_MODE.get():
            _record_cli_data(_start_cli_data(state, nm), clear_output=True)
        print(render_observation(nm, text_chars=args.text, receipt=None))
        if not getattr(args, "_staged_start", False):
            print(f"\nsession: {d}  (export FOOTWORK_SESSION={d} to omit --session)")
    finally:
        await driver.shutdown()
    return 0


#: what a browser launched by a start that has a URL opens on, before the start navigates to it. Not no
#: argument: Chrome then opens its new-tab page, which is a page with requests of its own
START_LAUNCH_PAGE = "about:blank"


async def _start_browser(args: Any, d: Path) -> int:
    """A session on footwork's own Chrome through the Driver's browser mode (jevdual.browser_driver)."""
    from jevdual.browser_driver import bind_footwork_chrome, chrome_pid
    from jevdual.posture import ExecutionPolicy
    from jevdual.target_exclusion import (
        ExcludedTargetPolicyError,
        ExcludedTargetRefusal,
        TargetIdentity,
        active_exclusion_policy,
        process_identity,
    )

    try:
        exclusion_policy = active_exclusion_policy(args=args)
    except ExcludedTargetPolicyError as exc:
        return _refuse_exclusion_policy_error(exc, prefix="not starting")
    if not exclusion_policy.empty:
        try:
            exclusion_policy.require_allowed(TargetIdentity(app_name="Google Chrome"), context="start")
            running_chrome_pid = chrome_pid()
            if running_chrome_pid is not None:
                exclusion_policy.require_allowed(
                    process_identity(
                        running_chrome_pid,
                        app_name="Google Chrome",
                        include_window_classes=bool(
                            exclusion_policy.wm_classes or exclusion_policy.bundle_ids
                        ),
                    ),
                    context="start",
                )
        except ExcludedTargetRefusal as exc:
            return _refuse_excluded_target(exc, prefix="not starting")

    posture = getattr(args, "mode", None) or "background_only"
    from jevdual import browser_session_holder as bsh

    # a filmed take reads the page's web area from the window, which a Chrome shows when launched to
    # (FP88); only that start's launch differs, and only by the one switch
    filmed = getattr(args, "pointer_motion", "off") == "filmed"
    # the start's URL reaches the browser once, by the navigation below, which happens on every path and
    # whose effect this start can refuse on. A browser this start has to launch (or open a window for)
    # opens on a blank page: given the URL as well, it loaded the page and the navigation loaded it again
    launch_url = START_LAUNCH_PAGE if args.url else None
    if filmed or getattr(args, "capture_fps", None) is not None:
        # what a filmed take's own options refuse is refused here, before a browser is launched, bound or
        # navigated: the window is read after the navigation (SN4), and a start that cannot begin should
        # not have replaced the page of a browser that was already running (SN8)
        try:
            _start_motion_options(args)
        except ValueError as exc:
            print(f"not starting: {exc}", file=sys.stderr)
            return 2
    holder: dict[str, Any] = {}
    if bsh.enabled():
        from jevdual.browser_driver import BrowserBridge

        private = getattr(args, "private_grant", None)
        if private:
            identity = await bsh.spawn_owned(url=None, page_accessibility=filmed, private_grant=private)
        else:
            identity = await bsh.spawn_owned(url=launch_url, page_accessibility=filmed)
        holder = {k: identity[k] for k in ("boot", "pid", "start", "runtime")}
        runtime = Path(identity["runtime"])
        driver = bsh.HeldDriver()
        bridge = BrowserBridge(driver, identity["chrome_pid"], identity["window_id"],  # type: ignore[arg-type]
                               policy=ExecutionPolicy(posture), operations=bsh.RemoteBrowserOperations(runtime))
        # said before the attach can fail: a caller that cleans up after a failed start learns here which
        # holder is this start's
        print(f"browser holder pid {identity['pid']} keeps this session's driver", flush=True)
        try:
            if not exclusion_policy.empty:
                exclusion_policy.require_allowed(
                    process_identity(
                        identity["chrome_pid"],
                        window_id=identity["window_id"],
                        app_name="Google Chrome",
                        include_window_classes=bool(
                            exclusion_policy.wm_classes or exclusion_policy.bundle_ids
                        ),
                    ),
                    context="start",
                )
            if private:
                bridge.target_pin = identity["private_pin"]
            await bridge.attach()  # the active tab of the window the holder just bound, as without one
        except ExcludedTargetRefusal as exc:
            with contextlib.suppress(Exception):
                await bsh.retire_settled(runtime, expected=identity)
            return _refuse_excluded_target(exc, prefix="not starting")
        except BaseException:
            try:
                await bsh.retire_settled(runtime, expected=identity)
            except Exception as exc:  # noqa: BLE001 - the attach's failure is the one raised; this one is said
                print(f"browser holder pid {identity['pid']} was not retired after the failed attach: "
                      f"{type(exc).__name__}: {exc}", file=sys.stderr)
            raise
        launch = dict(identity.get("launch_identity") or {})
    else:
        from jevdual.target_exclusion import scoped_exclusion_policy

        try:
            with scoped_exclusion_policy(exclusion_policy):
                driver, bridge = await bind_footwork_chrome(
                    launch_url,
                    policy=ExecutionPolicy(posture),  # type: ignore[arg-type]
                    page_accessibility=filmed,
                )
        except ExcludedTargetRefusal as exc:
            return _refuse_excluded_target(exc, prefix="not starting")
        launch = dict(getattr(bridge, "launch_identity", None) or {})
    try:
        if not exclusion_policy.empty:
            try:
                browser_identity = process_identity(
                    bridge.pid,
                    window_id=bridge.window_id,
                    app_name="Google Chrome",
                    include_window_classes=bool(exclusion_policy.wm_classes or exclusion_policy.bundle_ids),
                )
                exclusion_policy.require_allowed(browser_identity, context="start")
            except ExcludedTargetRefusal as exc:
                if holder:
                    with contextlib.suppress(Exception):
                        await bsh.retire_settled(Path(holder["runtime"]), expected=holder)
                return _refuse_excluded_target(exc, prefix="not starting")
        state = SessionState(
            dir=str(d),
            app="Google Chrome (footwork)",
            pid=bridge.pid,
            window_id=bridge.window_id,
            task=args.task,
            requirements=_split(args.require, ";"),
            authorized=_split(args.authorize, ","),
            answer_expected=args.answer,
            mode="browser",
            posture=posture,
            browser_tab=bridge.tab_id or "",
            browser_holder=holder,
            browser_launch=launch,
            browser_target=dict(identity["private_pin"]) if getattr(args, "private_grant", None) else {},
            excluded_targets=exclusion_policy.to_record(),
        )
        if launch:
            # said before anything below can refuse: a caller that cleans up after a failed start learns
            # here whether the browser is this start's own
            print(f"footwork's Chrome pid {launch.get('pid')} started {launch.get('incarnation')!r}: "
                  + ("launched by this start" if launch.get("new_process") else "already running"))
        print(f"bound footwork's Chrome (pid {bridge.pid}) window {bridge.window_id}, tab {bridge.tab_id}")
        if args.url:
            eff = await bridge.navigate(args.url)
            print(f"navigate {args.url}: {eff.effect} {eff.summary[:80]}")
            if eff.effect == "refused":
                # a session must not start bound to whatever page the browser already showed
                print(f"not starting: the first navigation was refused: {eff.error_code or eff.summary[:120]}",
                      file=sys.stderr)
                if holder:
                    await bsh.retire_settled(Path(holder["runtime"]), expected=holder)
                return 2
            await asyncio.sleep(2.0)
        if filmed:
            # B7: one session films the real pointer over the same window its page operations bind. After
            # the navigation, not before it: the window is read for where the page's content sits, and
            # between the launch and the navigation its tab is on the launch's blank page, in which the
            # one live start that read it then found no web area (SN4)
            refusal = _filmed_setup(state, args)
            if refusal:
                print(f"not starting: {refusal}", file=sys.stderr)
                if holder:
                    await bsh.retire_settled(Path(holder["runtime"]), expected=holder)
                return 2
            from jevdual.coordination import CoordinationError

            claim = getattr(args, "_coordination_claim", None)
            if claim is None:
                raise CoordinationError("filming requires the coordinated command entrypoint")
            state.coordination_token = claim.registry.reserve(claim, claim.resources)
            args._created_reservation = state.coordination_token
        if getattr(args, "timeline", False):
            from jevdual.take_events import begin

            begin(state)
        state.log({"kind": "start", "task": args.task, "requirements": state.requirements, "mode": "browser"})
        initial, initial_interval = await _observe_initial(bridge, state, capture_screenshot=True)
        from jevdual.browser_target import resolve

        if state.browser_target.get("private_grant"):
            state.browser_target, _ = await resolve(state.pid, url=initial.menu.url, expected=state.browser_target)
        else:
            state.browser_target, _ = await resolve(state.pid, url=initial.menu.url)
        bridge.target_pin = state.browser_target
        nm, _ = finish_observation(state, initial, observed_interval=initial_interval)
        if _CLI_JSON_MODE.get():
            _record_cli_data(_start_cli_data(state, nm), clear_output=True)
        print(render_observation(nm, text_chars=args.text, receipt=None))
        if not getattr(args, "_staged_start", False):
            print(f"\nsession: {d}  (export FOOTWORK_SESSION={d} to omit --session)")
    except BaseException:
        if holder:
            with contextlib.suppress(Exception):
                await bsh.retire_settled(Path(holder["runtime"]), expected=holder)
        raise
    finally:
        await driver.shutdown()
    return 0


async def cmd_look(args: Any) -> int:
    until = getattr(args, "until", None)
    timeout = getattr(args, "timeout", None)
    from jevdual import target_wait

    try:
        target_wait.validate(args)
    except ValueError as exc:
        print(f"look: {exc}", file=sys.stderr)
        return 2
    timeout = 10.0 if timeout is None else timeout
    condition = getattr(args, "condition", None) or "appeared"
    state = SessionState.load(session_dir(args.session))
    if condition == "changed" and state.secret_names:
        print("look: value comparisons are unavailable after private input", file=sys.stderr)
        return 4
    if until is not None and state.mode != "native" and not state.browser_target:
        print("look: --until without a persistent tab pin supports native sessions only", file=sys.stderr)
        return 2
    waited = None
    with span("bind"):
        driver, bridge = await bind(state)
    nm, receipt, matches = None, None, []
    timed_out = False

    async def read():
        return await observe(
            state, bridge, unique_capture=until is not None,
            capture_screenshot=not getattr(args, "no_screenshot", False),
        )

    try:
        if until is None:
            with span("observe"):
                nm, receipt = await read()
        else:
            with span("result"):
                waited = await target_wait.wait_for(bridge, until, condition, timeout, read=read)
            nm, receipt = waited.observation, waited.receipt
            timed_out = not waited.satisfied
            matches = range(waited.matches)
            with span("hold"):
                await waited.hold(args, getattr(bridge, "filmed", None))
            if state.take:
                from jevdual.take_events import active

                if current := active():
                    current.wait(waited)
            if condition != "appeared" or getattr(args, "hold_ms", None) is not None:
                state.log({"kind": "wait", **waited.record()})
        menus = None
        if not timed_out and getattr(args, "menu_bar", False) and state.mode == "native":
            # Q19 R4: the app's menu items, so a menu path is chosen from what exists (D09 guessed one); read
            # through AX, since the observation's element cap drops them
            from jevdual import ax

            menus = ax.menu_paths(state.pid)
    finally:
        with span("release"):
            await driver.shutdown()
    withheld = bool(_unscrubbable_secret_names(state))
    safe_until = None if until is None else ("{secret_withheld}" if withheld else _scrub_text(state, until))
    safe_menus = (
        None
        if menus is None
        else (["{secret_withheld}"] if withheld else [_scrub_text(state, path) for path in menus])
    )
    fmt = getattr(args, "format", "text")
    if fmt == "json":
        if nm is not None:
            payload: dict[str, Any] = observation_record(nm, text_chars=args.text, receipt=receipt, state=state)
        else:
            payload = {"schema": "footwork.observation", "version": 1, "observation": None}
            if withheld:
                payload["secrets_withheld"] = True
                payload["secrets_withheld_reason"] = "unscrubbable_or_missing_env"
        if safe_until is not None:
            payload["until"] = {
                "label": safe_until,
                "matches": len(matches),
                "timed_out": timed_out,
                "claim": "appearance_only" if condition == "appeared" else "observation_only",
            }
            if condition != "appeared" or getattr(args, "hold_ms", None) is not None:
                payload["wait"] = waited.record()
        if safe_menus is not None:
            payload["menu_bar"] = safe_menus
        print(json.dumps(payload, ensure_ascii=False, allow_nan=False))
        if safe_until is not None and timed_out:
            print(
                f"look: timed out after {timeout:g}s; exact candidate label {safe_until!r} not observed; "
                f"condition {condition} ({waited.reason}); "
                "absence is not established", file=sys.stderr,
            )
            if nm is None:
                print("look: no observation completed before the deadline", file=sys.stderr)
            return 6
        return 0
    if nm is not None:
        print(render_observation(nm, text_chars=args.text, receipt=receipt))
    if safe_until is not None:
        if timed_out:
            print(
                f"look: timed out after {timeout:g}s; exact candidate label {safe_until!r} not observed; "
                f"condition {condition} ({waited.reason}); "
                "absence is not established", file=sys.stderr,
            )
            if nm is None:
                print("look: no observation completed before the deadline", file=sys.stderr)
            return 6
        count = len(matches)
        if condition != "appeared":
            print(f"condition {condition} observed for {safe_until!r} after {waited.attempts} observations")
        else:
            print(
                f"observed exact candidate label {safe_until!r} ({count} {'match' if count == 1 else 'matches'}); "
                "appearance only, not action authorization or task completion"
            )
    if safe_menus is not None:
        print(f"menu bar ({len(safe_menus)} items):")
        for path in safe_menus:
            print(f"  {path}")
    return 0


async def cmd_inspect_target(args: Any) -> int:
    """Private fresh visual binding. It judges nothing, grants nothing and executes nothing."""
    from jevdual.visual_evidence import Bounds, Surface, bind_visual

    directory = session_dir(args.session)
    state = SessionState.load(directory)

    def refused(reason: str, message: str) -> int:
        print(f"not inspected: {reason}: {message}", file=sys.stderr)
        state.log({"kind": "visual inspection refused", "reason": reason})
        return 4

    if state.path.resolve() != directory.resolve():
        print("not inspected: session_path_mismatch: session directory binding changed", file=sys.stderr)
        return 4
    # This precedes driver creation and capture. Pixels cannot scrub a handled secret.
    if state.secret_names:
        return refused("screenshot_withheld", "the session has handled a secret")
    if state.mode != "native":
        return refused("surface_unsupported", "browser target/capture geometry is not yet qualified")
    if not args.postcondition.strip():
        return refused("postcondition_missing", "provide the required effect to inspect")
    inspection = state.path / "inspection"
    if inspection.is_symlink():
        return refused("inspection_path_unsafe", "inspection directory must stay inside this session")
    inspection.mkdir(exist_ok=True)
    identifier = uuid.uuid4().hex
    screenshot = inspection / f"{identifier}.png"
    driver = None
    nm = None
    capture_failed = False
    try:
        driver, bridge = await bind(state)
        nm = await bridge.observe(screenshot_path=str(screenshot))
    except Exception:  # noqa: BLE001 - no raw driver diagnostics or captured text in this refusal
        capture_failed = True
    finally:
        if driver is not None:
            try:
                await driver.shutdown()
            except Exception:  # noqa: BLE001 - driver cleanup failure also stops this inspection
                capture_failed = True
    if capture_failed or nm is None:
        return refused("capture_failed", "the native driver could not complete the fresh capture")
    if nm.pid != state.pid or nm.window_id != state.window_id:
        return refused("surface_mismatch", "the observation belongs to a different window")
    if nm.truncated or nm.degraded or nm.menu.omitted.get("cap"):
        return refused("observation_incomplete", "the observation is truncated or degraded")
    target = args.target
    if target.lstrip("-").isdigit():
        candidate = nm.menu.candidate(int(target))
    else:
        if not nm.elements_complete or nm.menu.omitted.get("duplicate"):
            return refused(
                "label_search_incomplete",
                "use an observed numeric ID; this AX projection cannot prove label uniqueness",
            )
        resolved, why = resolve_label(nm, target)
        if resolved is None:
            return refused("target_unresolved", why)
        candidate = nm.menu.candidate(resolved)
    if candidate is None:
        return refused("target_missing", "the offered ID is absent from the fresh observation")
    if target.lstrip("-").isdigit():
        previous = next((item for item in state.last_candidates if item["id"] == candidate.id), None)
        if previous and (previous["label"] != candidate.label or previous["role"] != candidate.role):
            return refused(
                "target_identity_changed",
                "the ID identifies a different target than the last session observation",
            )
        if previous and (qualified_control_identity(previous) != qualified_control_identity(candidate)
                         or qualified_link_href(previous) != qualified_link_href(candidate)):
            return refused("target_identity_changed", "the target's qualified native resource or control identity changed")
    if args.operation not in candidate.operations:
        return refused("operation_unsupported", "the fresh target does not offer this operation")
    token = nm.token(candidate.id)
    frame = nm.frames.get(candidate.id)
    if not token or frame is None:
        return refused("target_binding_missing", "the fresh target lacks its token or bounds")
    capture = nm.visual_capture
    if capture is None:
        return refused(
            nm.visual_capture_error or "capture_unavailable", "fresh bound-window capture metadata is missing"
        )
    try:
        evidence = bind_visual(
            png=screenshot.read_bytes(),
            surface=Surface(kind="native", pid=nm.pid, window_id=nm.window_id, tab_id=None),
            observation_id=nm.snapshot_id,
            captured_at=capture.captured_at,
            viewport=Bounds(*capture.viewport),
            target_id=str(candidate.id),
            target_token=token,
            target_bounds=Bounds(*frame),
            operation=args.operation,
            postcondition=args.postcondition,
        )
        record = evidence.to_dict()
        if evidence.dimensions != (capture.width, capture.height):
            return refused(
                "capture_dimensions_mismatch", "PNG dimensions differ from the fresh Driver capture"
            )
    except (ValueError, OSError) as exc:
        return refused(getattr(exc, "code", getattr(exc, "reason", "invalid_visual_evidence")), str(exc))
    manifest = inspection / f"{identifier}.json"
    preview = inspection / f"{identifier}.html"
    record["binding_sha256"] = evidence.binding_sha256
    record["inspection"] = {
        "screenshot": screenshot.name,
        "preview": preview.name,
        "elements_complete": nm.elements_complete,
        "driver_reported_scale": capture.reported_scale,
        "target_label": candidate.label,
        "target_identity": _target_identity(candidate),
        **({"target_numeric": dict(candidate.numeric)} if candidate.numeric is not None else {}),
        "authority": "read-only evidence; no model judgment, dispatch, consent or verified postcondition",
        "coverage_warning": None
        if nm.elements_complete
        else "AX projection proves this observed target's presence, not absence or global label uniqueness",
    }
    manifest.write_text(json.dumps(record, indent=2))
    preview.write_text(_inspection_preview(record, manifest.name), encoding="utf-8")
    state.visual_generation = uuid.uuid4().hex
    state.last_visual_check = None
    state.save()
    state.log(
        {
            "kind": "visual inspection",
            "manifest": str(manifest),
            "preview": str(preview),
            "observation_id": nm.snapshot_id,
            "target_id": candidate.id,
        }
    )
    print(f"inspection: {manifest}")
    print(f"preview: {preview}")
    print("read-only evidence recorded; no action or postcondition was verified")
    return 0


def _inspection_preview(record: dict[str, Any], manifest_name: str) -> str:
    """Static review of the original capture with a CSS target outline; no executable content."""
    escape = html.escape
    image, target = record["image"], record["target"]
    left, top, right, bottom = target["pixel_bounds"]
    width, height = image["width"], image["height"]
    overlay = f"left:{left / width * 100:.8f}%;top:{top / height * 100:.8f}%;width:{(right - left) / width * 100:.8f}%;height:{(bottom - top) / height * 100:.8f}%"
    target_label = record["inspection"]["target_label"]
    scope = f"Read-only native window {record['surface']['window_id']}, process {record['surface']['pid']}; captured {record['captured_at']}. No model judgment, action, consent or postcondition verification."
    warning = (
        record["inspection"]["coverage_warning"]
        or "The driver reported a complete observation; this capture does not check the current live screen."
    )
    identity = escape(json.dumps(record["inspection"].get("target_identity", {}), ensure_ascii=False, sort_keys=True))
    return f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="script-src 'none'; object-src 'none'; base-uri 'none'">
<title>Target {escape(target["id"])} inspection</title>
<style>body{{font:16px system-ui,sans-serif;margin:24px;color:#17202a;background:#fafafa}}h1{{font-size:24px}}dt{{font-weight:600}}dd{{margin:4px 0 16px}}.scope{{max-width:80ch}}figure{{margin:24px 0}}.capture{{position:relative;width:100%;max-width:{width}px}}.capture img{{display:block;width:100%;height:auto}}.target-outline{{position:absolute;outline:3px solid #fa6b0c;pointer-events:none}}figcaption{{margin-top:12px}}</style>
</head><body><h1>Target {escape(target["id"])}: {escape(target_label)}</h1>
<dl><dt>Operation</dt><dd>{escape(target["operation"])}</dd><dt>Required postcondition</dt><dd>{escape(target["postcondition"])}</dd></dl>
<p class="scope">{escape(scope)}</p><p class="scope">{escape(warning)}</p>
<p class="scope">Observed target identity: <code>{identity}</code></p>
<p><a href="{escape(manifest_name, quote=True)}">Capture manifest</a> · <a href="{escape(record["inspection"]["screenshot"], quote=True)}">Original PNG</a></p>
<figure><div class="capture"><img src="{escape(record["inspection"]["screenshot"], quote=True)}" width="{width}" height="{height}" alt="Original bound-window capture">
<div class="target-outline" style="{overlay}" aria-label="Offered target {escape(target["id"], quote=True)}"></div></div>
<figcaption>Orange outline: offered target pixels ({left}, {top}) to ({right}, {bottom}). The original PNG is unchanged.</figcaption></figure>
</body></html>'''


DO_OPERATIONS: dict[str, dict[str, Any]] = {
    "click": {
        "words": "click TARGET",
        "example": ["click", "12"],
        "notes": "TARGET is a numeric id from the last look or a unique label (or section:SECTION::label)",
    },
    "type": {
        "words": "type TARGET TEXT...",
        "example": ["type", "5", "hello"],
        "notes": "replace field value; {NAME} reads $FOOTWORK_SECRET_NAME, @NAME --from DIR carries a read value",
    },
    "append": {
        "words": "append TARGET TEXT...",
        "example": ["append", "5", "next line"],
        "notes": "append to field; supports {NAME} secrets and @NAME --from DIR",
    },
    "move": {
        "words": "move file:SELECTOR DEST",
        "example": ["move", "file:item.txt", "Archive"],
        "scope": "durable Finder manifest only",
    },
    "enter": {
        "words": "enter TARGET",
        "example": ["enter", "5"],
        "notes": "press Enter/Return on TARGET",
    },
    "scroll": {
        "words": "scroll [DIRECTION] [TARGET]",
        "example": ["scroll", "39"],
        "notes": "scroll a direction (up|down|left|right) or TARGET id/label",
    },
    "hover": {
        "words": "hover TARGET",
        "example": ["hover", "12"],
        "notes": "move pointer over TARGET without clicking",
    },
    "drag": {
        "words": "drag SOURCE DEST",
        "example": ["drag", "12", "30"],
        "notes": "drag from SOURCE id/label to DEST id/label",
    },
    "key": {
        "words": "key [MOD...] KEY",
        "example": ["key", "Down"],
        "notes": "send a key press, e.g. key Down or key cmd Down",
    },
    "hotkey": {
        "words": "hotkey KEY...",
        "example": ["hotkey", "cmd", "s"],
        "notes": "send a foreground hotkey chord, e.g. hotkey cmd s or hotkey Return",
    },
    "menu": {
        "words": 'menu "A > B"',
        "example": ["menu", "File > Save"],
        "notes": "invoke a native menu-bar item; `look --menu-bar` lists available paths",
    },
    "navigate": {
        "words": "navigate URL",
        "example": ["navigate", "https://example.com"],
        "notes": "navigate to URL (native adapters may refuse)",
    },
}

_ROUTES = tuple(DO_OPERATIONS)


def parse_do(words: list[str]) -> tuple[str, int | None, str | None, tuple[str, ...], tuple[str, ...]]:
    """``(operation, id, text, keys, path)`` from the command words."""
    if not words or words[0] not in _ROUTES:
        raise SystemExit(f"do takes one of {', '.join(_ROUTES)}")
    op = words[0]
    if op == "key":
        keys = tuple(words[1:])
        if not keys:
            raise SystemExit("key needs a key name, e.g. key Down, key cmd Down")
        return op, None, None, keys, ()
    if op == "hotkey":
        keys = tuple(words[1:])
        if not keys:
            raise SystemExit("hotkey needs keys, e.g. hotkey cmd s, or hotkey Return (foreground route)")
        return op, None, None, keys, ()
    if op == "navigate":
        if len(words) != 2:
            raise SystemExit("navigate needs one URL")
        return op, None, words[1], (), ()
    if op == "menu":
        path = tuple(p.strip() for p in " ".join(words[1:]).split(">") if p.strip())
        if not path:
            raise SystemExit('menu needs a path, e.g. menu "File > Save"')
        return op, None, None, (), path
    if op == "drag":
        if len(words) != 3:
            raise SystemExit('drag needs a source and a destination, e.g. drag 12 30 or drag "Card A" "Done"')
        source = int(words[1]) if words[1].lstrip("-").isdigit() else words[1]
        return op, source, words[2], (), ()  # type: ignore[return-value]
    if op == "scroll":
        if len(words) < 2:
            raise SystemExit(
                'scroll needs a direction (up|down|left|right) or an element id/label, e.g. scroll down or scroll 39'
            )
        first = words[1]
        if first.casefold() in _SCROLL_DIRECTIONS:
            direction = first.casefold()
            if len(words) == 2:
                return op, None, direction, (), ()
            target_tok = words[2]
            target_val = int(target_tok) if target_tok.lstrip("-").isdigit() else target_tok
            return op, target_val, direction, (), ()  # type: ignore[return-value]
        text = " ".join(words[2:]) if len(words) > 2 else None
        if first.lstrip("-").isdigit():
            return op, int(first), text, (), ()
        return op, first, text, (), ()  # type: ignore[return-value]
    if len(words) < 2:
        raise SystemExit(f'{op} needs an element id or a label, e.g. {op} 65 or {op} "Telephone"')
    text = " ".join(words[2:]) if len(words) > 2 else None
    if op in ("type", "append", "move") and text is None:
        raise SystemExit(f"{op} needs text")
    if words[1].lstrip("-").isdigit():
        return op, int(words[1]), text, (), ()
    # a label: resolved against the fresh observation in cmd_do (ids renumber between snapshots)
    return op, words[1], text, (), ()  # type: ignore[return-value]


def resolve_destination(nm: Any, selector: str) -> tuple[Any, str]:
    """A drag's destination on the fresh observation: an element id, or a label as ``resolve_label``."""
    if selector.lstrip("-").isdigit():
        cand = nm.menu.candidate(int(selector))
        return cand, "" if cand is not None else f"destination id {selector} is not on the current observation"
    rid, why = resolve_label(nm, selector)
    return (nm.menu.candidate(rid), "") if rid is not None else (None, f"destination: {why}")


def _selector_candidates(menu: Menu, label: str) -> tuple[list[Candidate], str]:
    """Shared exact-before-substring matching for previous intent and fresh selection."""
    role = None
    section = None
    if label.startswith("section:"):
        section, separator, label = label[len("section:"):].partition("::")
        if not separator or not section or not label:
            return [], "invalid section selector; use section:<exact ancestor>::<label>"
    if label.startswith("label:"):
        label = label[len("label:") :]
    elif ":" in label and label.split(":", 1)[0].isalpha():
        role, label = label.split(":", 1)
    low = label.casefold()
    pool = [c for c in menu.candidates
            if (role is None or c.role == role.casefold())
            and (section is None or (c.section or "").casefold() == section.casefold())]
    exact = [c for c in pool if c.label.casefold() == low]
    return exact or [c for c in pool if low in c.label.casefold()], ""


def resolve_label(nm: Any, label: str, *, op: str | None = None) -> tuple[int | None, str]:
    """Resolve a label, optionally section:<exact ancestor>::<role:label>.

    When multiple elements match ``label`` and ``op`` is given, filter by operation compatibility
    (``op in candidate.operations``) before declaring ``target_ambiguous``.
    """
    hits, invalid = _selector_candidates(nm.menu, label)
    if invalid:
        return None, invalid
    if len(hits) > 1 and op is not None:
        compatible = [c for c in hits if op in c.operations]
        if len(compatible) == 1:
            return compatible[0].id, ""
        if len(compatible) >= 2:
            hits = compatible
    if len(hits) == 1:
        return hits[0].id, ""
    if not hits:
        why = f"no element labelled {label!r} on the current observation"
        if nm.menu.omitted.get("cap"):
            why += "; the current candidate budget excluded controls, so absence is not established"
        elif any(nm.menu.omitted.get(k) for k in ("elements_incomplete", "truncated")):
            why += "; this observation is incomplete, so absence is not established"
        return None, why
    return None, f"{label!r} matches {len(hits)} elements: " + ", ".join(
        f"[{c.id}] {c.label!r} ({c.role})" for c in hits[:6]
    )


def _selector_failure_code(nm: NativeMenu, why: str) -> str:
    if why.startswith("invalid section selector"):
        return "selector_invalid"
    if why.startswith(("no element", "destination id")):
        return (
            "selector_not_observed"
            if any(nm.menu.omitted.get(k) for k in ("cap", "elements_incomplete", "truncated"))
            else "selector_not_found"
        )
    return "target_ambiguous"


def _file_target(state: SessionState, nm: NativeMenu, selector: str) -> Any:
    from jevdual.finder_targets import FinderBinding, candidate_id, rebind, resolve

    if state.app != "Finder" or not state.authority or not state.finder_scope:
        raise NativeBridgeError("file_scope_missing", "file selectors require an owned Finder manifest")
    manifest = state.finder_scope["manifest"]
    binding = rebind(FinderBinding.from_record(state.finder_scope["binding"]), manifest, selector)
    target = resolve(state.pid, state.window_id, binding, manifest)
    return target, candidate_id(target, nm)


def resolve_secrets(text: str | None) -> tuple[str | None, bool]:
    """``{NAME}`` placeholders come from ``$FOOTWORK_SECRET_NAME``; the value never reaches the log."""
    if not text:
        return text, False
    used = False

    def sub(m: re.Match[str]) -> str:
        nonlocal used
        v = os.environ.get(f"FOOTWORK_SECRET_{m.group(1)}")
        if v is None:
            raise SystemExit(f"{{{m.group(1)}}} names no secret: export FOOTWORK_SECRET_{m.group(1)}")
        used = True
        return v

    return re.sub(r"\{([A-Za-z_][A-Za-z0-9_]*)\}", sub, text), used


def _consume_fresh_once_only_grant(
    session_dir: Path, proposal: grants.Proposal, *, prior_step: int, prior_t: float
) -> tuple[grants.Grant | None, list[str]]:
    """Consume one use of a fresh grant issued after the prior once-only dispatch."""
    from jevdual.authorize import is_fresh_once_only_grant

    loaded = grants.load(session_dir)
    reasons: list[str] = []
    for idx, grant in enumerate(loaded):
        why = grants.why_not(grant, proposal)
        if why is not None:
            reasons.append(f"grant {grant.id} ({grant.describe()}): {why}")
            continue
        if not is_fresh_once_only_grant(grant, prior_step=prior_step, prior_t=prior_t):
            reasons.append(
                f"grant {grant.id} ({grant.describe()}): issued before prior once-only dispatch at step {prior_step}"
            )
            continue
        first_matching = next(
            (i for i, item in enumerate(loaded) if grants.why_not(item, proposal) is None),
            None,
        )
        if first_matching == idx:
            return grants.consume(session_dir, proposal)
        grant.uses_left -= 1
        grants.save(session_dir, loaded)
        return grant, []
    return None, reasons


async def cmd_do(args: Any) -> int:
    from jevdual.arbiter import ArbiterPolicy
    from jevdual.authorize import (
        Authorizer,
        _norm_chord,
        action_for,
        classify_mutation,
        focused_candidate,
        is_fresh_once_only_grant,
        once_only_key,
    )
    from jevdual.capability.journal import Busy, TokenConflict
    from jevdual.coordination import CoordinationError, abandon_current
    from jevdual.drag import ButtonMayBeDown, stop_latch_context
    from jevdual.native import NativeBridgeError

    state = SessionState.load(session_dir(args.session))
    operations = _operations(args, state)
    operation = None
    token = getattr(args, "token", None)
    args._native_scope = state.native_scope
    args._finder_scope = state.finder_scope
    args._ticket_scope = state.ticket_scope
    from jevdual import target_wait

    try:
        target_wait.validate(args)
    except ValueError as exc:
        print(f"do: {exc}", file=sys.stderr)
        return 2
    ready = getattr(args, "ready", None)
    until = getattr(args, "until", None)
    condition = getattr(args, "condition", None) or "appeared"
    wait_timeout = getattr(args, "timeout", None) or 10.0
    request = _operation_request(args)
    req_op = _action_command_op(args)
    if operations is not None:
        token = token or uuid.uuid4().hex
        try:
            prior = operations.by_request(state.session_id, token, request)
        except TokenConflict as exc:
            if req_op is not None:
                _record_action_result(
                    "refused", False, op=req_op, code="token_conflict", **_action_ids(state, operation_id=exc.op_id)
                )
            raise
        if prior is not None:
            _project_operation(state, operations, prior)
            replayed = operations.receipt(prior)
            original = replayed.get("projection") if isinstance(replayed.get("projection"), dict) else {}
            replayed_op = original.get("op")
            if isinstance(replayed_op, str) and replayed_op in _ACTION_RESULT_OP_SET:
                # The original operation's own dispatch evidence; no effect is inferred on replay.
                _record_action_result(
                    "replayed",
                    original.get("dispatched"),
                    op=replayed_op,
                    **_action_ids(
                        state,
                        operation_id=prior.id,
                        action_id=original.get("action_id"),
                        take_id=original.get("take_id"),
                        snapshot_id=original.get("observation"),
                    ),
                )
            print(json.dumps({**replayed, "replay": True}, sort_keys=True))
            return 0
        try:
            operations.assert_available()
        except Busy as exc:
            if req_op is not None:
                _record_action_result(
                    "refused", False, op=req_op, code="session_busy", **_action_ids(state, operation_id=exc.op_id)
                )
            raise
        try:
            _check_native_binding(state)
        except NativeBridgeError as exc:
            if req_op is not None and getattr(exc, "dispatched", False) is False:
                _record_action_result("refused", False, op=req_op, code=exc.reason, **_action_ids(state))
            raise
        print(f"operation token: {token}")
    elif token is not None:
        print("--token requires a durable session started with --authority", file=sys.stderr)
        return 2
    explicit_once_only = bool(getattr(args, "once_only", False))
    op, cid, raw_text, keys, path = parse_do(args.words)
    action_op = op if op in _ACTION_RESULT_OP_SET else None
    if isinstance(state.pending, dict) and state.pending.get("release_uncertain") is True:
        return _refuse_release_uncertain_state(state, op=op)
    if ready and (cid is None or str(cid).startswith("file:")):
        print("do: --ready requires a control target", file=sys.stderr)
        return 2
    expected_snapshot = getattr(args, "snapshot_id", None) or _CLI_SNAPSHOT_ID.get()
    if expected_snapshot is not None and expected_snapshot != state.last_snapshot:
        msg = (
            f"stale_ref: requested --snapshot-id {expected_snapshot!r} does not match current session "
            f"snapshot {state.last_snapshot!r}; run `footwork look` and retry."
        )
        print(msg, file=sys.stderr)
        state.log(
            {
                "kind": "attempted_action",
                "schema_version": "1",
                "op": op,
                "dispatched": False,
                "code": "stale_ref",
                "reason": msg,
                "requested_selector": str(cid) if cid is not None else None,
                "expected_snapshot": expected_snapshot,
                "previous_observation": state.last_snapshot,
            }
        )
        if action_op is not None:
            _record_action_result("refused", False, op=action_op, code="stale_ref", **_action_ids(state))
        _record_cli_error(
            "stale_ref",
            msg,
            hint="run `footwork look` to obtain the current snapshot_id",
            data={
                "effect": "refused",
                "dispatched": False,
                "code": "stale_ref",
                "expected_snapshot_id": expected_snapshot,
                "current_snapshot_id": state.last_snapshot,
            },
        )
        return 4
    web_text_delivery = getattr(args, "web_text_delivery", None)
    click_delivery = getattr(args, "click_delivery", None)
    if click_delivery:
        from jevdual.native import require_foreground_click_runtime

        if (state.mode != "native" or op != "click" or raw_text is not None or state.posture == "background_only"
                or getattr(args, "no_judge", False) or str(cid).startswith("file:")
                or getattr(args, "route", None) or web_text_delivery
                or getattr(args, "web_text_range", None) is not None):
            print("foreground click requires native click, foreground posture and normal action gates; "
                  "other operations and delivery options are unsupported", file=sys.stderr)
            return 2
        try:
            require_foreground_click_runtime()
        except NativeBridgeError as exc:
            print(f"foreground click unavailable: {exc}", file=sys.stderr)
            return 2
    web_text_range = None
    range_text = getattr(args, "web_text_range", None)
    if range_text is not None:
        if (web_text_delivery != "foreground" or not re.fullmatch(r"[0-9]{1,5}:[0-9]{1,5}", range_text)):
            print("--web-text-range requires --web-text-delivery foreground and START:LENGTH in UTF-16 units",
                  file=sys.stderr)
            return 2
        web_text_range = tuple(int(part) for part in range_text.split(":"))
        if sum(web_text_range) > 65_536:
            print("--web-text-range START + LENGTH must be at most 65536 UTF-16 units", file=sys.stderr)
            return 2
    if web_text_delivery:
        from jevdual.native import require_foreground_web_text_runtime

        if (state.mode != "native" or op != "type" or state.posture == "background_only"
                or getattr(args, "no_judge", False) or str(cid).startswith("file:")
                or getattr(args, "route", None)):
            print("foreground web text requires native type, foreground posture and normal action gates; "
                  "append and browser/ordinary operations are unsupported", file=sys.stderr)
            return 2
        try:
            require_foreground_web_text_runtime()
        except NativeBridgeError as exc:
            print(f"foreground web text unavailable: {exc}", file=sys.stderr)
            return 2
    if state.mode == "native" and op == "enter" and len(args.words) > 2:
        print(
            "native enter sends Return only and does not accept text. Use do type TARGET TEXT, "
            "then reobserve and verify the field, then do enter TARGET.",
            file=sys.stderr,
        )
        return 2
    carried = None
    ref = carry.is_ref(raw_text) if op in ("type", "append") else None
    if ref is not None:
        # package G: a carried value, from this session or the one named by --from
        src = Path(getattr(args, "from_session", None) or state.dir)
        try:
            carried = carry.load(src, ref)
        except carry.CarryError as exc:
            if action_op is not None:
                _record_action_result("refused", False, op=action_op, code="action_refused", **_action_ids(state))
            print(str(exc), file=sys.stderr)
            return 4
        raw_text = carried.text
        print(f"carrying {carried.provenance()}")
    profiled = state.filmed.get("profile", "legacy") != "legacy"
    paced = profiled and op in ("type", "append")
    text, secret_used = resolve_secrets(raw_text)
    if (profiled or getattr(state, "take", None) or condition == "changed") and (secret_used or state.secret_names):
        message = "Private entry must finish off camera before the recorded session starts."
        print(message, file=sys.stderr)
        if action_op is not None:
            _record_action_result("refused", False, op=action_op, code="private_input_off_camera", **_action_ids(state))
        _record_cli_error("private_input_off_camera", message, data={"dispatched": False})
        return 4
    if secret_used:
        names = re.findall(r"\{([A-Za-z_][A-Za-z0-9_]*)\}", raw_text or "")
        if any(len(os.environ.get(f"FOOTWORK_SECRET_{name}", "")) < 3 for name in names):
            msg = "short_secret_unsupported: secret values must be at least three characters"
            print(f"not admitted: {msg}", file=sys.stderr)
            _record_cli_error("short_secret_unsupported", msg)
            return 2
    shown_text = raw_text if not secret_used else re.sub(r"\{[^}]+\}", "{secret}", raw_text or "")
    if secret_used:
        for name in re.findall(r"\{([A-Za-z_][A-Za-z0-9_]*)\}", raw_text or ""):
            if name not in state.secret_names:
                state.secret_names.append(name)
    if operations is not None:
        args._error_redactor = lambda value: _safe_operation_value(
            state, value, text if secret_used else None
        )
    phases = Phases()
    action_fields: dict[str, Any] | None = None
    action_sent: bool | None = None
    own_readback = False
    with span("bind"):
        try:
            driver, bridge = await bind(state)
        except NativeBridgeError as exc:
            if action_op is not None and getattr(exc, "dispatched", False) is False:
                _record_action_result("refused", False, op=action_op, code=exc.reason, **_action_ids(state))
            raise
        except CoordinationError as exc:
            if action_op is not None:
                _record_action_result(
                    "refused",
                    False,
                    op=action_op,
                    code=_coordination_action_code(exc, in_bind=True),
                    **_action_ids(state),
                )
            raise
    try:
        if op == "navigate" and not callable(getattr(bridge, "navigate", None)):
            if action_op is not None:
                _record_action_result(
                    "refused", False, op=action_op, code="navigate_unsupported_on_native", **_action_ids(state)
                )
            if operations is not None:
                print("not admitted: this native adapter does not support navigate", file=sys.stderr)
                _record_cli_error(
                    "navigate_unsupported_on_native",
                    "this native adapter does not support navigate",
                    hint="use `footwork start --browser --url <URL>` for browser navigation",
                )
                return 2
            msg = (
                "navigate_unsupported_on_native: native sessions do not support `do navigate`; "
                "use `footwork start --browser --url <URL>` for browser navigation, or focus the "
                "app's address bar with `do hotkey cmd l` + `do type` + `do enter`."
            )
            print(msg, file=sys.stderr)
            state.log(
                {
                    "kind": "attempted_action",
                    "schema_version": "1",
                    "op": "navigate",
                    "dispatched": False,
                    "code": "navigate_unsupported_on_native",
                    "reason": msg,
                }
            )
            _record_cli_error(
                "navigate_unsupported_on_native",
                msg,
                hint="use `footwork start --browser --url <URL>` or address-bar `do type` + `do enter`",
                data={
                    "effect": "refused",
                    "dispatched": False,
                    "code": "navigate_unsupported_on_native",
                    "reason": msg,
                },
            )
            return 4
        before = state.last_menu()
        # the ids the operator chose from: the observation before this command, not the fresh one
        chosen_from = {c["id"]: c["label"] for c in state.last_candidates}
        chosen_cands = list(state.last_candidates)
        chosen_ambiguity = state.last_native_ambiguous
        chosen_text_scope = state.last_native_text_scope_signature
        chosen_browser_fps = dict(state.last_browser_fingerprints)
        chosen_snapshot = state.last_snapshot
        numeric_selector = isinstance(cid, int)
        selected_browser_fp: dict[str, Any] | None = None
        requested_selector = str(cid) if cid is not None else None
        try:
            if ready:
                with span("ready"):
                    readiness = await target_wait.wait_for(bridge, cid, ready, wait_timeout, action=True)
                    state.log({"kind": "wait_ready", **readiness.record()})
                    if not readiness.satisfied:
                        message = f"readiness_timeout: {readiness.reason}. No input sent."
                        print(message, file=sys.stderr)
                        if action_op is not None:
                            _record_action_result(
                                "refused", False, op=action_op, code="readiness_timeout", **_action_ids(state)
                            )
                        _record_cli_error("readiness_timeout", message,
                                          data={"dispatched": False, "wait": readiness.record()})
                        return 6
                    nm, receipt = finish_observation(state, readiness.observation)
            else:
                with span("observe"):
                    nm, receipt = await observe(state, bridge)
        except NativeBridgeError as exc:
            if action_op is not None and getattr(exc, "dispatched", False) is False:
                _record_action_result("refused", False, op=action_op, code=exc.reason, **_action_ids(state))
            raise
        phases.switch("targeting")
        if until is not None:
            prior_reason = target_wait.baseline_refusal(nm, until, condition)
            if prior_reason:
                print(f"{prior_reason}: no input sent", file=sys.stderr)
                if action_op is not None:
                    _record_action_result(
                        "refused", False, op=action_op, code=prior_reason,
                        **_action_ids(state, snapshot_id=nm.snapshot_id),
                    )
                _record_cli_error(prior_reason, "the requested result cannot establish a new observation",
                                  data={"dispatched": False, "code": prior_reason})
                return 4

        def targeting_refused(code: str, reason: str, *, destination: str | None = None) -> int:
            # These are attempted commands, not admitted/dispatched operations or receipts. Keep
            # the evidence narrowly scoped: no typed payload, full candidate list or page text.
            record = {
                "kind": "attempted_action",
                "schema_version": "1",
                "op": op,
                "dispatched": False,
                "code": code,
                "reason": reason,
                "requested_selector": requested_selector,
                "previous_observation": chosen_snapshot,
                "observation": nm.snapshot_id,
                "coverage": {
                    "omitted": dict(nm.menu.omitted),
                    "elements_complete": bool(getattr(nm, "elements_complete", False)),
                    "truncated": bool(getattr(nm, "truncated", False)),
                },
                "ambiguity": {
                    "previous_known": chosen_ambiguity is not None,
                    "previous_selected": isinstance(cid, int) and cid in (chosen_ambiguity or ()),
                    "current_selected": isinstance(cid, int) and cid in getattr(nm, "ambiguous_targets", ()),
                },
            }
            if destination is not None:
                record["requested_destination"] = destination
            safe_record = _safe_operation_value(state, record, text if secret_used else None)
            state.log(safe_record)
            if action_op is not None:
                _record_action_result(
                    "refused", False, op=action_op, code=code,
                    **_action_ids(state, snapshot_id=nm.snapshot_id),
                )
            _record_cli_error(
                code,
                str(safe_record.get("reason") or reason),
                data={
                    "effect": "refused",
                    "dispatched": False,
                    "code": code,
                    "reason": str(safe_record.get("reason") or reason),
                    "op": op,
                    "snapshot_id": nm.snapshot_id,
                },
            )
            return 4

        if (
            state.display_scale is not None
            and state.filmed
            and isinstance(state.filmed.get("window"), (list, tuple))
            and len(state.filmed["window"]) == 4
        ):
            current_scale = _display_scale_for_rect(tuple(state.filmed["window"]))
            if current_scale is not None and abs(current_scale - state.display_scale) > 1e-6:
                scale_msg = (
                    f"display_scale_changed: display backing scale changed from "
                    f"{state.display_scale:g} to {current_scale:g}; nothing dispatched"
                )
                print(scale_msg, file=sys.stderr)
                return targeting_refused("display_scale_changed", scale_msg)
        if receipt:
            print(f"receipt (previous action): {receipt['text']}")
        elif before is not None:
            from jevdual.effects import diff

            drift = diff(before, nm.menu)
            if drift.visible_change:
                print(
                    f"note: the window changed since your last look ({drift.summary[:120]}); "
                    "ids below are from the fresh observation"
                )
        selected_row = None
        if state.mode == "native" and before is not None:
            prior_hits = ([before.candidate(cid)] if isinstance(cid, int) and before.candidate(cid) is not None
                          else _selector_candidates(before, str(requested_selector))[0])
            if any(c.native_row_control is not None for c in prior_hits):
                if len(prior_hits) != 1 or qualified_control_identity(prior_hits[0]) is None:
                    return targeting_refused("target_ambiguous", "previous row selector was not unique; observe again")
                previous_row = prior_hits[0]
                current_rows = [c for c in nm.menu.candidates
                                if qualified_control_identity(c) == qualified_control_identity(previous_row)]
                if len(current_rows) != 1 or previous_row.id in (chosen_ambiguity or ()):
                    return targeting_refused("target_changed", "row selector lost its qualified recipient; observe again")
                selected_row = current_rows[0]
        target = None
        file_target = None
        # A selector chosen from a native window action must not fall through to
        # an ordinary SDK control when fresh AX qualification disappears. The
        # caller must observe and select the different control separately.
        prior_hits = []
        if state.mode == "native" and before is not None:
            if isinstance(cid, int):
                previous = before.candidate(cid)
                prior_hits = [previous] if previous is not None else []
            elif isinstance(cid, str):
                prior_hits, _ = _selector_candidates(before, cid)
        selected_window_controls = [
            c for c in prior_hits
            if c.native_window_control is not None or c.native_infobar_control is not None
        ]
        if selected_window_controls:
            previous_control = selected_window_controls[0]
            current_control = nm.menu.candidate(previous_control.id)
            if (len(prior_hits) != 1 or len(selected_window_controls) != 1 or current_control is None
                    or (current_control.native_window_control is None and current_control.native_infobar_control is None)
                    or qualified_control_identity(previous_control) != qualified_control_identity(current_control)):
                return targeting_refused("target_changed", "native fixed control lost qualification since look; observe again")
        if isinstance(cid, str):
            if cid.startswith("file:"):
                file_target, rid = _file_target(state, nm, cid)
                why = ""
            else:
                rid, why = resolve_label(nm, cid, op=op)
            if rid is None:
                print(why, file=sys.stderr)
                return targeting_refused(_selector_failure_code(nm, why), "selector did not resolve uniquely")
            if selected_window_controls and rid != selected_window_controls[0].id:
                return targeting_refused("target_changed", "fullscreen selector changed control kind since look; observe again")
            if selected_row is not None and rid != selected_row.id:
                return targeting_refused("target_changed", "row selector changed recipient since look")
            cid = rid
            chosen_from = {}  # a label is resolved on the fresh observation; nothing to compare
        elif op == "scroll" and cid is None:
            scrollables = [c for c in nm.menu.candidates if "scroll" in c.operations]
            if len(scrollables) == 1:
                cid = scrollables[0].id
                chosen_from = {}
            elif len(scrollables) > 1:
                why = (
                    f"scroll {text or 'down'}: {len(scrollables)} scrollable containers found; pass an explicit target id: "
                    + ", ".join(f"[{c.id}] {c.label!r} ({c.role})" for c in scrollables[:6])
                )
                print(why, file=sys.stderr)
                return targeting_refused("target_ambiguous", why)
            elif not callable(getattr(bridge, "scroll", None)):
                why = (
                    f"scroll {text or 'down'}: no scrollable container on the current observation "
                    "(pass an explicit target id or use `do key PageDown`/`do key PageUp`)"
                )
                print(why, file=sys.stderr)
                code_scroll = (
                    "selector_not_observed"
                    if any(nm.menu.omitted.get(k) for k in ("cap", "elements_incomplete", "truncated"))
                    else "selector_not_found"
                )
                return targeting_refused(code_scroll, why)
        if cid is not None:
            if numeric_selector and expected_snapshot is not None and cid not in chosen_from:
                msg = (
                    f"stale_ref: id {cid} was not present on snapshot {expected_snapshot!r}; "
                    "nothing dispatched. Run `footwork look` and choose from the fresh observation."
                )
                print(msg, file=sys.stderr)
                print(render_observation(nm, text_chars=args.text, receipt=None))
                return targeting_refused("stale_ref", msg)
            if numeric_selector and state.mode == "browser" and chosen_from and cid not in chosen_from:
                msg = (
                    f"stale_ref: id {cid} was not present on prior snapshot {chosen_snapshot!r}; "
                    "nothing dispatched. Run `footwork look` and choose from the fresh observation."
                )
                print(msg, file=sys.stderr)
                print(render_observation(nm, text_chars=args.text, receipt=None))
                return targeting_refused("stale_ref", msg)
            target = nm.menu.candidate(cid)
            known = chosen_from.get(cid)
            if (paced or getattr(state, "take", None)) and target is not None and (
                target.role == "password" or target.input_type == "password"
            ):
                return targeting_refused("private_input_off_camera", "Private fields are excluded from recorded takes.")
            if target is None:
                named = [c for c in nm.menu.candidates if c.label == str(cid)]
                hint = f" (an element is labelled {str(cid)!r}: address it as label:{cid})" if named else ""
                print(
                    f"id {cid} is not on the current observation{hint}; run `footwork look`", file=sys.stderr
                )
                return targeting_refused(
                    "stale_ref" if (numeric_selector and expected_snapshot is not None) else _selector_failure_code(nm, "no element"),
                    "numeric target is not in the current observation",
                )
            if numeric_selector and state.mode == "browser":
                prior_fp = chosen_browser_fps.get(str(cid))
                if isinstance(prior_fp, dict):
                    from jevdual.browser_driver import check_target_identity

                    ok_id, why_id = check_target_identity(prior_fp, nm, cid)
                    if not ok_id:
                        print(f"stale_ref: {why_id}", file=sys.stderr)
                        print(render_observation(nm, text_chars=args.text, receipt=None))
                        return targeting_refused("stale_ref", why_id)
                    selected_browser_fp = prior_fp
            was = peer_position(chosen_cands, cid) if known is not None else None
            now = peer_position(nm.menu.candidates, cid)
            if known is not None and known == target.label and was is not None and was[1] > 1 and was != now:
                # two same-label toggles are both offered: the right label is not enough
                print(
                    f"id {cid} is {target.label!r} {now[0] + 1 if now else '?'} of {now[1] if now else '?'} "
                    f"now; it was {was[0] + 1} of {was[1]} when you looked; the page changed. "
                    "Nothing dispatched. Choose again from the observation below.",
                    file=sys.stderr,
                )
                print(render_observation(nm, text_chars=args.text, receipt=None))
                return targeting_refused("target_changed", "same-label peer position changed since selection")
            if state.mode == "native" and known is not None and (
                chosen_ambiguity is None or cid in chosen_ambiguity
            ):
                print(
                    f"target_ambiguous: id {cid} has no qualified backing identity in the previous "
                    "native observation (including peers hidden by pruning). Nothing dispatched. "
                    "Choose a distinctly labelled or scoped control from a fresh observation.",
                    file=sys.stderr,
                )
                print(render_observation(nm, text_chars=args.text, receipt=None))
                return targeting_refused("target_ambiguous", "previous native identity is ambiguous or unknown")
            if known is not None and known != target.label:
                print(
                    f"id {cid} is now {target.label!r}, it was {known!r} when you looked; the page changed. "
                    "Nothing dispatched. Choose again from the observation below.",
                    file=sys.stderr,
                )
                print(render_observation(nm, text_chars=args.text, receipt=None))
                return targeting_refused("target_changed", "target label changed since selection")
            previous = next((c for c in chosen_cands if c["id"] == cid), None) if known is not None else None
            if state.mode == "native" and previous is not None and qualified_control_identity(previous) != qualified_control_identity(target):
                print("target_changed: the selected native control ID or document scope changed. "
                      "Nothing dispatched. Choose again from a fresh observation.", file=sys.stderr)
                return targeting_refused("target_changed", "native control identity changed since selection")
            if state.mode == "native" and previous is not None and qualified_link_href(previous) != qualified_link_href(target):
                print("target_changed: the selected native link resource changed or lost qualification. "
                      "Nothing dispatched. Choose again from a fresh observation.", file=sys.stderr)
                return targeting_refused("target_changed", "native link resource changed since selection")
            if previous is not None and any(
                previous.get(key) != getattr(target, key) for key in ("role", "section", "placeholder")
            ):
                print(
                    f"id {cid} changed role, section or placeholder since you looked. Nothing dispatched. "
                    "Choose again from a fresh observation.",
                    file=sys.stderr,
                )
                return targeting_refused("target_changed", "target qualification changed since selection")
            if (
                state.mode == "native" and previous is not None and target.placeholder
                and target.role in ("textbox", "searchbox")
                and (not chosen_text_scope or chosen_text_scope != getattr(nm, "text_scope_signature", ""))
            ):
                print(
                    "target_changed: the placeholder field group changed since you looked. "
                    "Nothing dispatched. Choose again from a fresh observation.", file=sys.stderr,
                )
                return targeting_refused("target_changed", "placeholder field group changed since selection")
        if op == "move" and file_target is None:
            raise NativeBridgeError("file_scope_missing", "move requires a manifest-owned file:/ selector")
        destination = None
        if target is not None and target.native_row_control is not None:
            if selected_row is None:
                return targeting_refused("target_changed", "qualified row must first be selected from an observed look")
            if (op != "click" or len(args.words) != 2 or getattr(args, "route", None)
                    or web_text_delivery or click_delivery or web_text_range is not None):
                return targeting_refused("row_operator_only", "row controls require ordinary do click without delivery overrides")
        if target is not None and (target.native_window_control is not None or target.native_infobar_control is not None):
            selector = str(requested_selector).strip().casefold()
            if (op != "click" or len(args.words) != 2
                    or selector not in {str(target.id), target.label.casefold(), "button:" + target.label.casefold()}):
                return targeting_refused("fullscreen_operator_only", "native fixed control requires do click with its exact label or observed ID")
            previous = [c for c in chosen_cands if c.get("label") == target.label and (c.get("native_window_control") or c.get("native_infobar_control"))]
            if len(previous) != 1 or qualified_control_identity(previous[0]) != qualified_control_identity(target):
                return targeting_refused("target_changed", "native fixed control identity changed since look; observe again")

        if op == "drag":
            if state.mode != "native" or not callable(getattr(bridge, "drag", None)):
                if action_op is not None:
                    _record_action_result(
                        "refused",
                        False,
                        op=action_op,
                        code="unsupported_operation",
                        **_action_ids(state, snapshot_id=nm.snapshot_id),
                    )
                print("not admitted: drag is a native route (footwork start --app ...)", file=sys.stderr)
                return 2
            destination, why = resolve_destination(nm, text or "")
            if destination is None:
                print(why, file=sys.stderr)
                return targeting_refused(
                    _selector_failure_code(nm, why.removeprefix("destination: ")),
                    "drag destination did not resolve uniquely", destination=text or "",
                )
            if destination.native_window_control is not None or destination.native_infobar_control is not None:
                return targeting_refused("fullscreen_operator_only", "native window controls cannot be drag endpoints")
            known = chosen_from.get(destination.id)
            if state.mode == "native" and (text or "").lstrip("-").isdigit() and known is not None and (
                chosen_ambiguity is None or destination.id in chosen_ambiguity
            ):
                print(
                    "target_ambiguous: drag destination had no qualified identity in the previous observation. "
                    "Nothing dispatched. Choose again from a fresh observation.", file=sys.stderr,
                )
                return targeting_refused(
                    "target_ambiguous", "previous drag destination identity is ambiguous or unknown",
                    destination=text or "",
                )
            previous = next((c for c in chosen_cands if c["id"] == destination.id), None)
            if known is not None and previous is not None and any(
                previous.get(key) != getattr(destination, key) for key in ("role", "label", "section", "placeholder")
            ):
                print(
                    f"destination id {destination.id} is now {destination.label!r}, it was {known!r} when you "
                    "looked; the page changed. Nothing dispatched.",
                    file=sys.stderr,
                )
                return targeting_refused(
                    "target_changed", "drag destination qualification changed since selection", destination=text or ""
                )
            text = shown_text = destination.label
        judge = None
        client = None
        # every route the authorizer judges (authorize.JUDGED_ROUTES), plus navigation: a key or Return
        # can press the same button a click can (secondary audit 2026-09-27: key and enter were missing)
        from jevdual.authorize import JUDGED_ROUTES

        if not getattr(args, "no_judge", False) and op in (*JUDGED_ROUTES, "navigate"):
            from jevdual.keys import load_keys

            if load_keys().get("TYPESAFE_API_KEY"):
                from typesafe_sdk import AsyncTypeSafeClient

                from jevdual.verify import Verifier

                client = AsyncTypeSafeClient()
                await client.__aenter__()
                judge = Verifier(client).judge_destructive
            else:
                reason = (
                    f"judgment_unavailable: {op} requires configured Jev judgment. "
                    "No action dispatched. Configure judgment access, or deliberately choose "
                    "--no-judge for keyword/replacement-only checks."
                )
                state.memory.append(f"step {state.step + 1}: {op} -> paused before dispatch ({reason})")
                state.log({"kind": "paused", "code": "judgment_unavailable", "op": op, "reason": reason})
                state.save()
                print(f"paused before dispatch: {reason}")
                if action_op is not None:
                    _record_action_result(
                        "refused", False, op=action_op, code="judgment_unavailable",
                        **_action_ids(state, snapshot_id=nm.snapshot_id),
                    )
                _record_cli_error(
                    "judgment_unavailable",
                    reason,
                    hint="export TYPESAFE_API_KEY or pass --no-judge for keyword/replacement-only checks",
                )
                return 3
        if getattr(args, "no_judge", False):
            print("judgment mode: explicit --no-judge; keyword/replacement-only checks, no Jev judgment")
        authorizer = Authorizer(
            policy=ArbiterPolicy.from_toml(),
            authorized_actions=tuple(state.authorized) + _split(args.authorize, ","),
            judge=judge,
        )
        route = "click" if op == "navigate" else op
        action = action_for(
            route, nm, "s2", target=target, text=text if op != "navigate" else None, keys=keys, path=path
        )
        if op == "navigate":
            action = dataclasses.replace(action, label=f"navigate to {shown_text}", route="click")
        line = f"{op}({target.label if target else (shown_text if op in ('navigate', 'scroll') else ('+'.join(keys) if keys else ' > '.join(path)))})"
        if destination is not None and target is not None:
            line = f"drag({target.label} -> {destination.label})"
        if carried is not None:
            line += f" text=@{carried.name} (from {carried.surface} {carried.location or carried.title})"
        elif shown_text and op != "drag":
            line += f" text={shown_text[:60]!r}"
        if operations is not None:
            line = _safe_operation_value(state, line, text if secret_used else None)
        selection = tuple(sorted(c.label for c in nm.menu.candidates if c.selected))
        file_ref_str = (
            json.dumps(file_target.binding.to_record(), sort_keys=True)
            if file_target is not None
            else _element_ref(nm, target)
        )
        mutation_class = classify_mutation(
            action,
            policy=authorizer.policy,
            op=op,
            url=text if op == "navigate" else None,
            once_only=explicit_once_only,
        )
        key_target = target
        key_element_ref = file_ref_str
        if op in ("key", "hotkey") and target is None and _norm_chord(keys) == "return":
            key_target = focused_candidate(nm)
            key_element_ref = _element_ref(nm, key_target)
        candidate_key = once_only_key(
            op=op,
            location=_location(state, nm),
            target=key_target,
            text=text if op in ("navigate", "drag", "move") else None,
            keys=keys,
            path=path,
            selection=selection,
            element_ref=key_element_ref,
        )
        from jevdual.completion import _records, once_only_dispatch, repeat_of

        prior_records = _records(state.path)
        once_only_prior = once_only_dispatch(
            prior_records, candidate_key, pending=state.pending, pending_step=state.step
        )
        if once_only_prior is not None:
            mutation_class = "once_only"
        lock_key = candidate_key if mutation_class == "once_only" else None
        with span("targeting.authorize"):
            hit = await authorizer.check(nm, action, task=state.task)
        if operations is not None and hit:
            hit = _safe_operation_value(state, hit, text if secret_used else None)
        once_only_locked = False
        if once_only_prior is not None:
            once_only_locked = True
            hit = (
                f"once_only_locked: {op} {action.label!r} was already dispatched "
                f"at step {once_only_prior.step} ({once_only_prior.effect}); "
                "issue a fresh single-use grant to retry"
            )
            if operations is not None:
                hit = _safe_operation_value(state, hit, text if secret_used else None)
        elif not hit and op in ("navigate", "click"):
            # U52: a repeat of a submission this session already recorded pauses like any gated effect,
            # whatever the label authorization says; a grant for exactly this action clears it
            hit = repeat_of(
                prior_records,
                op,
                url=text or "" if op == "navigate" else "",
                label=target.label if target else "",
            )
        if client is not None:
            await client.__aexit__(None, None, None)
        if authorizer.judgments:
            j = authorizer.judgments[-1]
            if operations is not None:
                j = _safe_operation_value(state, j, text if secret_used else None)
            print(
                f"destructive judgment: p={j.get('p', 0):.2f} on {j.get('label')!r}"
                if "p" in j
                else f"judgment failed: {j.get('error')}"
            )
        proposal = None
        durable_grant_filter = (
            (
                lambda grant: None
                if is_fresh_once_only_grant(
                    grant, prior_step=once_only_prior.step, prior_t=once_only_prior.t
                )
                else f"issued before prior once-only dispatch at step {once_only_prior.step}"
            )
            if once_only_prior is not None
            else None
        )
        authorization_basis = "existing_policy"
        granted = None
        why: list[str] = []
        if hit:
            # package H: a grant for exactly this effect on exactly this resource clears the pause once
            proposal = _proposal(
                state,
                nm,
                op,
                target,
                text,
                keys,
                path,
                file_ref=file_target.binding.to_record() if file_target else None,
            )
            if operations is not None:
                from jevdual.session_operations import native_binding as binding

                granted, why = operations.matching_grant(
                    state.session_id,
                    proposal,
                    resource=binding(state.native_binding),
                    grant_filter=durable_grant_filter,
                )
            elif once_only_prior is not None:
                granted, why = _consume_fresh_once_only_grant(
                    state.path, proposal, prior_step=once_only_prior.step, prior_t=once_only_prior.t
                )
            else:
                granted, why = grants.consume(state.path, proposal)
            if granted is not None:
                print(f"cleared by grant {granted.id}: {granted.describe()}")
                if operations is None:
                    state.log({"kind": "grant_used", "grant": granted.id, "reason": hit})
                authorization_basis = f"exact_grant: {hit}"
                hit = None
                once_only_locked = False
            else:
                for w in why:
                    print(f"  not cleared by {w}")
        if hit:
            if once_only_locked:
                error_code = "once_only_locked"
            elif hit.startswith("judgment unavailable"):
                error_code = "judgment_unavailable"
            elif why:
                if any("no uses left" not in w and "expired" not in w for w in why):
                    error_code = "grant_mismatch"
                else:
                    error_code = "grant_expired"
            else:
                error_code = "authorization_required"
            state.memory.append(f"step {state.step + 1}: {line} -> paused before dispatch ({hit[:80]})")
            pause_rec: dict[str, Any] = {
                "kind": "paused",
                "code": error_code,
                "line": line,
                "reason": hit,
                "mutation_class": mutation_class,
            }
            if lock_key is not None:
                pause_rec["once_only_key"] = lock_key
            state.log(pause_rec)
            state.save()
            label = action.label
            grant_cmd = f"footwork grant {' '.join(args.words)}"
            print(f"paused before dispatch: {hit}")
            if once_only_locked:
                print(f"to retry this once-only action exactly once: {grant_cmd}")
            else:
                print(
                    f"to allow exactly this, once: {grant_cmd}   "
                    f"(broad: --authorize {label!r}, any {label!r} anywhere)"
                )
            if action_op is not None:
                _record_action_result(
                    "refused", False, op=action_op, code=error_code,
                    **_action_ids(state, snapshot_id=nm.snapshot_id),
                )
            _record_cli_error(
                error_code,
                hit,
                hint=grant_cmd,
                data={
                    "effect": "refused",
                    "dispatched": False,
                    "code": error_code,
                    "mutation_class": mutation_class,
                    **({"once_only_key": lock_key} if lock_key is not None else {}),
                },
            )
            return 3
        stop_req = _consume_stop_request(state.path, operation_id=token)
        if stop_req is not None:
            if operations is None and granted is not None:
                _refund_grant(state.path, granted.id)
            return _refuse_stop_requested(
                state,
                op=op,
                stop_id=str(stop_req.get("stop_id") or ""),
                requested_selector=requested_selector,
                chosen_snapshot=chosen_snapshot,
                snapshot_id=nm.snapshot_id,
            )
        state.step += 1
        if operations is not None:
            from jevdual.session_operations import native_binding as binding
            from jevdual.session_operations import native_resource

            try:
                _check_native_binding(state)
            except NativeBridgeError as exc:
                if action_op is not None and getattr(exc, "dispatched", False) is False:
                    _record_action_result("refused", False, op=action_op, code=exc.reason, **_action_ids(state))
                raise
            prepared = {
                "step": state.step,
                "line": line,
                "driver_effect": "unverifiable",
                "dispatched": None,
                "dispatched_at": time.time(),
                "error": "input outcome unknown; admitted operation has no retained result",
                "op": op,
                "target_id": target.id if target is not None else None,
                "target_label": target.label if target is not None else None,
                "target_identity": _target_identity(target) if target is not None else None,
                "target_text_scope_signature": getattr(nm, "text_scope_signature", None),
                "intended": None if secret_used else text,
                "secret": secret_used,
                "mode": state.mode,
                "app": state.app,
                "native_scope": dict(state.native_scope),
                "mutation_class": mutation_class,
                **({"once_only_key": lock_key} if lock_key is not None else {}),
            }
            prepared = _safe_operation_value(state, prepared, text if secret_used else None)
            prepared["binding"] = dict(state.native_binding)
            prepared["observation"] = nm.snapshot_id
            if state.ticket_scope and op == "click":
                from jevdual.ticket_evidence import prepare as prepare_ticket

                if (
                    args.words != ["click", "button:Register asset"]
                    or target is None
                    or target.label != "Register asset"
                ):
                    raise NativeBridgeError(
                        "ticket_target_invalid", "qualified submission requires click button:Register asset"
                    )
                for label, expected in state.ticket_scope["expected"].items():
                    fields = [c for c in nm.menu.candidates if c.role == "textbox" and c.label == label]
                    if len(fields) != 1 or nm.values.get(fields[0].id, "") != expected:
                        raise NativeBridgeError(
                            "ticket_fields_changed",
                            "the observed form differs from the enrolled ticket intent",
                        )
                prepared["ticket_submission"] = prepare_ticket(state.ticket_scope)
            authorization_basis = _safe_operation_value(
                state, authorization_basis, text if secret_used else None
            )
            try:
                operation = operations.admit(
                    session_id=state.session_id,
                    token=token,
                    request=request,
                    resource=native_resource(state.native_binding),
                    observation=nm.snapshot_id,
                    target=str(target.id) if target is not None else None,
                    move=op,
                    proposal=proposal,
                    grant_resource=binding(state.native_binding),
                    grant_filter=durable_grant_filter,
                    authorization_basis=authorization_basis,
                    projection=prepared,
                )
            except (TokenConflict, Busy) as exc:
                if action_op is not None:
                    _record_action_result(
                        "refused",
                        False,
                        op=action_op,
                        code="token_conflict" if isinstance(exc, TokenConflict) else "session_busy",
                        **_action_ids(state, operation_id=exc.op_id, snapshot_id=nm.snapshot_id),
                    )
                raise
            print(f"operation: {operation.id}")
            op_stop_req = _consume_stop_request(state.path, operation_id=operation.id)
            if op_stop_req is not None:
                operations.start(operation.id)
                operations.finish(
                    operation.id,
                    dispatched=False,
                    effect="refused",
                    evidence={**prepared, "dispatched": False, "code": "stop_requested"},
                    error="stop_requested",
                    phase="not_sent",
                )
                return _refuse_stop_requested(
                    state,
                    op=op,
                    stop_id=str(op_stop_req.get("stop_id") or ""),
                    requested_selector=requested_selector,
                    chosen_snapshot=chosen_snapshot,
                    snapshot_id=nm.snapshot_id,
                    operation_id=operation.id,
                )
            operations.start(operation.id)
        from jevdual.native_row import intent as row_intent_for
        state.row_intent = row_intent_for(target, operation=op) if target is not None and target.native_row_control is not None else None
        t0 = time.perf_counter()
        started_at = time.time()
        if operations is None and mutation_class == "once_only" and lock_key is not None:
            # Write-ahead uncertain pending lock before driver dispatch so a SIGKILL/crash
            # mid-dispatch still leaves a fail-closed once_only_key persisted in session.json.
            state.pending = {
                "step": state.step,
                "line": line,
                "driver_effect": "unverifiable",
                "dispatched": None,
                "dispatched_at": started_at,
                "error": "input outcome unknown; dispatch in progress or interrupted",
                "op": op,
                "target_id": target.id if target is not None else None,
                "target_label": target.label if target is not None else None,
                "mode": state.mode,
                "app": state.app,
                "mutation_class": mutation_class,
                "once_only_key": lock_key,
            }
        state.save()
        phases.switch("dispatch")
        row_dispatches = getattr(bridge, "dispatches", None)
        ended_at = None
        bridge_returned = False
        error = None
        filmed_note = None
        eff = None
        dispatched = None  # a missing acknowledgement cannot establish no-send
        infobar_dispatches = getattr(bridge, "dispatches", None)
        latch_op_id = operation.id if operation is not None else token
        try:
            with stop_latch_context(state.path, latch_op_id):
                if file_target is not None:
                    if op not in ("type", "move"):
                        raise NativeBridgeError(
                            "file_operation_unsupported", "owned file selectors support type to rename or move"
                        )
                    eff = await bridge.act_file(nm, op, "file:" + file_target.binding.path, text)
                elif op == "navigate":
                    eff = await bridge.navigate(text or "")
                elif op == "hotkey":
                    eff = await bridge.hotkey(nm, list(keys))
                elif op == "key":
                    eff = await bridge.key(nm, keys[-1], list(keys[:-1]))
                elif op == "menu":
                    eff = await bridge.menu(nm, list(path))
                elif op == "drag":
                    assert target is not None and destination is not None
                    eff = await bridge.drag(nm, target.id, destination.id)
                elif op == "scroll" and target is None:
                    eff = await bridge.scroll(nm, text or "down")
                else:
                    assert target is not None
                    route_arg = getattr(args, "route", None)
                    browser_exp_kw = (
                        {"expected_target": selected_browser_fp}
                        if (
                            state.mode == "browser"
                            and selected_browser_fp is not None
                            and callable(getattr(bridge, "_validate_target", None))
                        )
                        else {}
                    )
                    if op in ("type", "append") and (
                        (state.mode == "browser" and callable(getattr(bridge, "_validate_target", None)))
                        or (state.mode == "native" and paced)
                    ):
                        browser_exp_kw["secret"] = secret_used
                    if target.native_window_control is not None or target.native_row_control is not None or target.native_infobar_control is not None:
                        eff = await bridge.act(nm, op, target.id, text, operator_window_control=True)
                    elif route_arg and state.mode == "browser":
                        eff = await bridge.act(
                            nm,
                            op,
                            target.id,
                            text,
                            route="dom_event" if route_arg == "dom" else "trusted",
                            **browser_exp_kw,
                        )
                    elif web_text_delivery:
                        eff = await bridge.act(nm, op, target.id, text, web_text_delivery=web_text_delivery,
                                               **({"web_text_range": web_text_range} if web_text_range is not None else {}))
                    elif click_delivery:
                        eff = await bridge.act(nm, op, target.id, text, click_delivery=click_delivery)
                    else:
                        eff = await bridge.act(nm, op, target.id, text, **browser_exp_kw)
            ended_at = time.time()
            bridge_returned = True
            if (
                getattr(eff, "error_code", None) == "drag_aborted:stop_requested"
                or "aborted:stop_requested" in (getattr(eff, "summary", None) or "")
            ):
                stop_req = _consume_stop_request(state.path, operation_id=latch_op_id)
                stop_id = str(stop_req.get("stop_id") or "") if stop_req is not None else None
                if getattr(bridge, "filmed", None) is not None:
                    state.filmed = bridge.filmed.to_record()
                eff_dispatched = bool(getattr(eff, "dispatched", True))
                stop_summary = getattr(eff, "summary", None) or "gesture stopped cooperatively"
                stop_pending: dict[str, Any] = {
                    "step": state.step,
                    "line": line,
                    "driver_effect": "unverifiable",
                    "dispatched": eff_dispatched,
                    "dispatched_at": started_at,
                    "partial": True,
                    "code": "stop_interrupted",
                    "release_status": "released",
                    "release_uncertain": False,
                    "error": f"stop_interrupted: {stop_summary[:140]}",
                    "op": op,
                    "target_id": target.id if target is not None else None,
                    "target_label": target.label if target is not None else None,
                    "mode": state.mode,
                    "app": state.app,
                    "mutation_class": mutation_class,
                    **({"once_only_key": lock_key} if lock_key is not None else {}),
                    **({"stop_id": stop_id} if stop_id else {}),
                    **({"operation_id": operation.id} if operation is not None else {}),
                }
                state.pending = stop_pending
                state.log({"kind": "do_interrupted", **stop_pending})
                state.save()
                if operations is not None and operation is not None:
                    operations.finish(
                        operation.id,
                        dispatched=eff_dispatched,
                        effect="unverifiable",
                        evidence=_safe_operation_value(state, stop_pending, text if secret_used else None),
                        error=stop_pending["error"],
                        phase="ambiguous" if eff_dispatched else "not_sent",
                    )
                msg = (
                    f"stop_interrupted: {stop_summary}; owned input released, "
                    "application outcome remains unconfirmed"
                )
                print(f"stopped: stop_interrupted: {msg}", file=sys.stderr)
                if action_op is not None:
                    _record_action_result(
                        "pending",
                        eff_dispatched,
                        op=action_op,
                        code="stop_interrupted",
                        **_action_ids(
                            state,
                            operation_id=operation.id if operation is not None else None,
                            snapshot_id=nm.snapshot_id,
                        ),
                    )
                _record_cli_error(
                    "stop_interrupted",
                    msg,
                    hint="inspect session status before acting again",
                    data={
                        "phase": "pending",
                        "dispatched": eff_dispatched,
                        "partial": True,
                        "code": "stop_interrupted",
                        "release_status": "released",
                        "release_uncertain": False,
                        "op": op,
                        **({"stop_id": stop_id} if stop_id else {}),
                        **({"operation_id": operation.id} if operation is not None else {}),
                    },
                )
                return 7
            driver_effect = eff.effect
            dispatched = getattr(eff, "dispatched", True)
            if _is_pre_dispatch_driver_refusal(eff):
                # the action itself was not dispatched. A filmed approach may already have moved the
                # pointer before it refused; its summary says so.
                dispatched = False
                driver_effect = "not sent"
                refusal_code = _infer_refusal_code(getattr(eff, "error_code", None), getattr(eff, "summary", None))
                error = f"{refusal_code}: {eff.summary[:140]}"
            elif eff.effect == "refused":
                driver_effect = "unverifiable"
                error = f"input outcome unknown: {eff.error_code or ''} {eff.summary[:100]}".strip()
            elif eff.error_code:
                error = f"{eff.error_code}: {eff.summary[:140]}"
            elif getattr(bridge, "filmed", None) is not None:
                # what a filmed take found about a page action that went: the session says it, because
                # the effect word alone ("unverifiable", or whatever the page's change shows) does not
                from jevdual.filmed import PAGE_MARKS

                marks = [mark for mark in getattr(eff, "evidence", ()) if mark in PAGE_MARKS]
                if any(mark.startswith("click_") for mark in marks):
                    # the click did not complete: some of its events went and no click event is known
                    # to have; what the page did with them is unknown
                    driver_effect = "unverifiable"
                    error = f"{', '.join(marks)}: {eff.summary[:400]}"
                elif marks:
                    filmed_note = f"{', '.join(marks)}: {eff.summary[:400]}"
        except ButtonMayBeDown as exc:
            from jevdual.coordination import abandon_current

            orphaned_token = abandon_current()
            stop_req = _consume_stop_request(state.path, operation_id=latch_op_id)
            stop_id = str(stop_req.get("stop_id") or "") if stop_req is not None else None
            err_code = "stop_interrupted" if stop_req is not None else "release_uncertain"
            if getattr(bridge, "filmed", None) is not None:
                state.filmed = bridge.filmed.to_record()
            recover_cmd = (
                f"footwork control recover {orphaned_token} --input-cleaned"
                if orphaned_token
                else "inspect held inputs before acting again"
            )
            detail = str(exc)
            if orphaned_token and recover_cmd not in detail:
                detail = f"left button may be down; desktop stays claimed until: {recover_cmd} ({detail})"
            uncertain_pending: dict[str, Any] = {
                "step": state.step,
                "line": line,
                "driver_effect": "unverifiable",
                "dispatched": True,
                "dispatched_at": started_at,
                "partial": True,
                "code": err_code,
                "release_status": "uncertain",
                "release_uncertain": True,
                "error": f"{err_code}: {detail}"[:160],
                "op": op,
                "target_id": target.id if target is not None else None,
                "target_label": target.label if target is not None else None,
                "mode": state.mode,
                "app": state.app,
                "mutation_class": mutation_class,
                **({"once_only_key": lock_key} if lock_key is not None else {}),
                **({"orphaned_token": orphaned_token} if orphaned_token else {}),
                **({"stop_id": stop_id} if stop_id else {}),
                **({"operation_id": operation.id} if operation is not None else {}),
            }
            state.pending = uncertain_pending
            state.log({"kind": "do_interrupted", **uncertain_pending})
            if stop_req is None:
                state.log(
                    {
                        "kind": "receipt",
                        "action": uncertain_pending,
                        "effect": "unverifiable",
                        "dispatched": True,
                        "evidence": f"{err_code}: {detail}"[:300],
                        "text": f"unverifiable: {err_code}: {detail}"[:300],
                    }
                )
            state.save()
            if operations is not None and operation is not None:
                operations.finish(
                    operation.id,
                    dispatched=True,
                    effect="unverifiable",
                    evidence=_safe_operation_value(state, uncertain_pending, text if secret_used else None),
                    error=uncertain_pending["error"],
                    phase="ambiguous",
                )
            print(f"dispatched {line}: driver says unverifiable ({err_code}: {detail})")
            print(f"stopped: {err_code}: {detail}", file=sys.stderr)
            if action_op is not None:
                _record_action_result(
                    "pending",
                    True,
                    op=action_op,
                    code=err_code,
                    **_action_ids(
                        state,
                        operation_id=operation.id if operation is not None else None,
                        snapshot_id=nm.snapshot_id,
                    ),
                )
            _record_cli_error(
                err_code,
                detail,
                hint=recover_cmd,
                data={
                    "phase": "pending",
                    "dispatched": True,
                    "partial": True,
                    "code": err_code,
                    "release_status": "uncertain",
                    "release_uncertain": True,
                    "op": op,
                    **({"orphaned_token": orphaned_token} if orphaned_token else {}),
                    **({"stop_id": stop_id} if stop_id else {}),
                    **({"operation_id": operation.id} if operation is not None else {}),
                },
            )
            return 7
        except (NativeBridgeError, RuntimeError) as exc:
            dispatched = getattr(exc, "dispatched", None)
            if state.row_intent is not None and dispatched is False:
                current_dispatches = getattr(bridge, "dispatches", None)
                if type(row_dispatches) is not int or type(current_dispatches) is not int or current_dispatches < row_dispatches:
                    dispatched = None
                elif current_dispatches > row_dispatches:
                    dispatched = True
            if target is not None and target.native_infobar_control is not None and dispatched is False:
                after_dispatches = getattr(bridge, "dispatches", None)
                # This fixed action increments at its sole AXPress site. A
                # default exception flag cannot erase a marker already observed.
                if type(infobar_dispatches) is not int or type(after_dispatches) is not int:
                    dispatched = None
                elif after_dispatches > infobar_dispatches:
                    dispatched = True
                elif after_dispatches != infobar_dispatches:
                    dispatched = None
            driver_effect = "not dispatched" if dispatched is False else "unverifiable"
            error = f"{getattr(exc, 'reason', 'error')}: {exc}"[:160]
        except BaseException as exc:
            film = getattr(bridge, "filmed", None)
            interrupted_dispatched = True if getattr(exc, "dispatched", None) is True else None
            if film is not None and profiled:
                film.take_ended = film.take_ended or "input_interrupted"
                state.filmed = film.to_record()
                interrupted = getattr(bridge, "interrupted_typing", None)
                if operations is None:
                    state.pending = {
                        "step": state.step,
                        "line": f"{op} (interrupted)", "op": op, "driver_effect": "unverifiable",
                        "error": "input interrupted", "dispatched": interrupted_dispatched, "dispatched_at": started_at,
                        "mode": state.mode,
                        "target_id": target.id if target else None,
                        "mutation_class": mutation_class,
                        **({"once_only_key": lock_key} if lock_key is not None else {}),
                        **({"typing": interrupted, "typing_profile": film.profile} if paced else {}),
                    }
                    state.log({"kind": "do_interrupted", **state.pending})
                state.save()
            elif operations is None:
                if film is not None:
                    state.filmed = film.to_record()
                state.pending = {
                    "step": state.step,
                    "line": f"{line} (interrupted)", "op": op, "driver_effect": "unverifiable",
                    "error": "input interrupted", "dispatched": interrupted_dispatched, "dispatched_at": started_at,
                    "mode": state.mode,
                    "target_id": target.id if target else None,
                    "target_label": target.label if target is not None else None,
                    "mutation_class": mutation_class,
                    **({"once_only_key": lock_key} if lock_key is not None else {}),
                }
                state.log({"kind": "do_interrupted", **state.pending})
                state.save()
            if operations is not None and operation is not None:
                operations.finish(
                    operation.id,
                    dispatched=interrupted_dispatched,
                    effect="unverifiable",
                    evidence=prepared,
                    error="input interrupted; execution outcome unknown",
                )
            raise
        exec_ms = (time.perf_counter() - t0) * 1000
        phases.switch("log")
        if getattr(bridge, "filmed", None) is not None:
            state.filmed = bridge.filmed.to_record()
        state.pending = {
            "line": line,
            "driver_effect": driver_effect,
            "dispatched": dispatched,
            "dispatched_at": started_at,
            "error": error,
            "mutation_class": mutation_class,
            **({"once_only_key": lock_key} if lock_key is not None else {}),
            **({"filmed_note": filmed_note} if filmed_note else {}),
            **({"wheel_timeline": eff.wheel_timeline} if getattr(eff, "wheel_timeline", None) else {}),
            **({"typing": getattr(eff, "typing", None), "typing_profile": state.filmed["profile"]}
               if paced else {}),
            "exec_ms": exec_ms,
            "op": op,
            "target_id": target.id if target is not None else None,
            "target_label": target.label if target is not None else None,
            "target_identity": _target_identity(target) if target is not None else None,
            "target_text_scope_signature": getattr(nm, "text_scope_signature", None),
            "intended": None if secret_used else text,
            "secret": secret_used,
            "mode": state.mode,
            "app": state.app,
            # the effector's escalation advice, retained for diagnosis only: it is never printed as
            # a next step, because following it after a send can repeat a late-landing action
            **({"driver_escalation": dict(eff.escalation)} if getattr(eff, "escalation", None) else {}),
            **({"carry": dataclasses.asdict(carried)} if carried is not None else {}),
            **({
                **({"web_text_delivery": web_text_delivery} if web_text_delivery else {}),
                **({"click_delivery": click_delivery} if click_delivery else {}),
                **({"web_text_range": list(web_text_range)} if web_text_range is not None else {}),
                "native_delivery": {
                    key: getattr(eff, key, None) for key in (
                        "delivery", "driver_delivery", "dispatched", "delivered_count", "delivery_basis", "route"
                    )
                },
            } if web_text_delivery or click_delivery or (target is not None and (target.native_window_control is not None or target.native_row_control is not None or target.native_infobar_control is not None)) else {}),
        }
        if state.row_intent is not None and eff is None:
            state.pending["native_delivery"] = {
                "delivery": None, "driver_delivery": None, "route": None,
                "dispatched": dispatched, "delivered_count": 0 if dispatched is False else None,
                "delivery_basis": "qualified_gate" if dispatched is False else "unknown",
            }
        # A bridge exception explicitly marked before dispatch is a producer
        # zero-send fact. Preserve it here instead of asking consumers to infer
        # absence from an empty delivery object. Unknown exceptions stay unknown.
        if (eff is None and dispatched is False and target is not None
                and target.native_infobar_control is not None):
            state.pending["native_delivery"].update(
                dispatched=False, delivery_basis="qualified_gate", delivered_count=0,
            )
        if getattr(eff, "readback", None) is not None:
            state.pending["save_readback"] = eff.readback
        if getattr(eff, "native_readback", None) is not None:
            state.pending["native_readback"] = _safe_operation_value(state, eff.native_readback)
        if (operations is not None or web_text_range is not None) and getattr(eff, "field_readback", None) is not None:
            state.pending["field_readback"] = _safe_field_readback(
                state, eff.field_readback, text if secret_used else None
            )
        if operations is not None and operation is not None:
            state.pending["step"] = state.step
            state.pending["operation_id"] = operation.id
            # Driver errors can quote arguments; resolved secrets never enter the authority store.
            state.pending = _safe_operation_value(state, state.pending, text if secret_used else None)
            state.pending["binding"] = dict(state.native_binding)
            state.pending["native_scope"] = dict(state.native_scope)
            if getattr(nm, "chrome_scope", None) is not None:
                state.pending["chrome_scope_evidence"] = _safe_operation_value(
                    state, nm.chrome_scope, text if secret_used else None
                )
            state.pending["observation"] = nm.snapshot_id
            state.pending["execution_interval"] = {"start": started_at, "end": ended_at or time.time()}
            phase = (
                "not_sent"
                if dispatched is False
                else ("sent" if getattr(eff, "delivered_count", None) else "ambiguous")
            )
            if bridge_returned:
                from jevdual.operator_evidence import execution_record

                basis = getattr(eff, "delivery_basis", "unknown")
                record = execution_record(
                    operation,
                    binding=state.native_binding,
                    started_at=started_at,
                    ended_at=ended_at,
                    producer_evidence={
                        "name": "footwork.native",
                        "version": 1,
                        "delivery_basis": basis,
                        "delivered_count": getattr(eff, "delivered_count", None),
                    },
                    dispatched=dispatched,
                    phase=phase,
                    effect="unverifiable" if basis == "ax_menu_press_ack" else eff.effect,
                    projection=state.pending,
                    error=state.pending.get("error"),
                    admitted_projection=prepared,
                )
                operations.record_execution(operation.id, record)
                finished = operations.finish_from_execution(operation.id)
            else:
                finished = operations.finish(
                    operation.id,
                    dispatched=dispatched,
                    effect="unverifiable",
                    evidence=state.pending,
                    error=state.pending.get("error"),
                    phase=phase,
                )
            state.pending = operations.projection(finished)
            driver_effect = state.pending["driver_effect"]
            error = state.pending.get("error")
        if state.take:
            from jevdual.take_events import active

            if current := active():
                state.pending["action_id"] = current.id
                current.delivery(state.pending)
        state.log({"kind": "do", **state.pending})
        state.save()
        # This action's own saved record and decision observation, for the opt-in projection only.
        if action_op is not None and (_CLI_RESULT_HOOK.get() or {}).get("action_result"):
            action_sent = state.pending.get("dispatched")
            action_fields = _action_ids(
                state,
                operation_id=state.pending.get("operation_id"),
                action_id=state.pending.get("action_id"),
                snapshot_id=nm.snapshot_id,
            )
            count = getattr(eff, "delivered_count", None)
            if (
                action_sent is True
                and type(count) is int
                and count > 0
                and getattr(eff, "delivery_basis", None) == "sdk_delivery_count"
            ):
                action_fields["delivery"] = "delivered"
        verb = "not dispatched" if dispatched is False else "dispatched"
        print(
            f"{verb} {line}: driver says {driver_effect}{(' (' + error + ')') if error else ''} in {exec_ms / 1000:.1f}s"
        )
        if filmed_note:
            # the action went; the film may not show the pointer on it
            print(f"filmed take: {filmed_note}")
        phases.close()
        waiting = dispatched is True and until is not None and not error
        if dispatched is not False and not waiting:
            with span("settle"):
                await asyncio.sleep(args.settle)
        baseline = state.last_snapshot
        waited = None
        try:
            if waiting:
                with span("result"):
                    waited = await target_wait.wait_for(bridge, until, condition, wait_timeout, baseline=nm)
                with span("log"):
                    state.log({"kind": "result_wait", **waited.record()})
                if not waited.satisfied:
                    # Keep pending for explicit reconciliation. A late response must
                    # never trigger an automatic second submission.
                    message = f"result_unconfirmed: {waited.reason}. Input sent. Inspect before retrying."
                    if action_fields is not None and action_op is not None:
                        _record_action_result(
                            "pending", action_sent, op=action_op, code="result_unconfirmed", **action_fields
                        )
                    _record_cli_error("result_unconfirmed", message, data={
                        "dispatched": True, "effect": "unverifiable", "wait": waited.record(),
                    })
                    print(message, file=sys.stderr)
                    return 6
                with span("confirmation"):
                    # Only the live command can join the negative pre-click focus reads to a
                    # new observation. Never reconstruct a focus transition from pending JSON.
                    focus_changed = fast_focus = False
                    if (
                        state.mode == "browser" and profiled and bool(state.take) and op == "click"
                        and condition == "focused" and target is not None and not filmed_note
                        and not secret_used and not state.secret_names and not state.authority
                    ):
                        from jevdual.browser_driver import fast_pacing_enabled

                        with span("confirmation.focus"):
                            focus_changed = target_wait.field_focus_changed(nm, waited, until, target.id, eff)
                        fast_focus = (focus_changed and fast_pacing_enabled()
                                      and not state.browser_target.get("private_grant")
                                      and getattr(args, "hold_ms", None) is None)
                    nm, receipt = finish_observation(
                        state, waited.observation, secret_value=text if secret_used else None, focus_changed=focus_changed
                    )
            else:
                with span("confirmation"):
                    nm, receipt = await observe(state, bridge, secret_value=text if secret_used else None)
        except Exception as exc:
            if state.pending is None or state.last_snapshot != baseline:
                raise  # a later persistence/reconciliation error is not an absent observation
            state.log({
                "kind": "post_action_observation_unavailable", "reason": type(exc).__name__,
                "pid": state.pid, "window_id": state.window_id, "last_observation": baseline,
                "dispatched": state.pending.get("dispatched"),
                "operation_id": state.pending.get("operation_id"),
            })
            if action_fields is not None and action_op is not None:
                _record_action_result(
                    "pending",
                    action_sent,
                    op=action_op,
                    code="post_action_observation_unavailable",
                    **action_fields,
                )
            print("post-action observation unavailable; application outcome remains unverified.")
            print(f"pending action retained (dispatched={state.pending.get('dispatched')!r}); "
                  "no application-effect receipt was produced. Do not retry input until reconciled.")
            print(f"The existing session remains bound to PID {state.pid}, window {state.window_id}; "
                  "the prior observation is not a fresh readback.")
            if state.mode == "native":
                print(f"Read delivery evidence with footwork status --session {state.path}; "
                      f"inventory with footwork windows --pid {state.pid}. If another window must be addressed, "
                      "use its observed exact ID in a fresh session; no parent or replacement was selected.")
            else:
                print("Read retained delivery evidence with footwork status; reconcile the owned browser "
                      "attachment before explicitly starting a fresh session. No replacement tab was selected.")
            return 6
        # The fresh observation reconciled this action's pending record, so ``receipt`` is its own.
        own_readback = receipt is not None and state.pending is None
        if waited is not None:
            with span("hold"):
                if fast_focus and receipt and receipt.get("code") == "field_focus_changed":
                    # Preserve the measured hold interval in the ledger. Yield once
                    # after confirmed focus without imposing a reading delay.
                    waited.hold_start_ns = target_wait.uptime_raw_ns()
                    await asyncio.sleep(0)
                    waited.hold_end_ns = target_wait.uptime_raw_ns()
                else:
                    await waited.hold(args, getattr(bridge, "filmed", None))
            with span("log"):
                if state.take:
                    from jevdual.take_events import active

                    if current := active():
                        current.wait(waited)
                if waited.hold_end_ns is not None:
                    state.log({"kind": "reading_hold", **waited.record()})
                _record_cli_data({"wait": waited.record(), "receipt": receipt, "snapshot_id": nm.snapshot_id})
        elif until is not None and dispatched is not False:
            if action_fields is not None and action_op is not None:
                _record_action_result(
                    "pending", action_sent, op=action_op, code="result_unconfirmed", **action_fields
                )
            _record_cli_error("result_unconfirmed", "input delivery uncertain, no verified result",
                              data={"dispatched": dispatched, "effect": "unverifiable"})
            return 6
    finally:
        phases.close()
        with span("release"):
            await driver.shutdown()
    print(render_observation(nm, text_chars=args.text, receipt=receipt))
    was_pre_dispatch_refusal = dispatched is False or (
        receipt is not None and receipt.get("effect") == "refused" and receipt.get("dispatched") is False
    )
    if action_fields is not None and action_op is not None:
        if own_readback:
            action_fields.update(_action_ids(state, readback_snapshot_id=nm.snapshot_id))
        if not own_readback:
            _record_action_result("pending", action_sent, op=action_op, **action_fields)
        elif not was_pre_dispatch_refusal:
            _record_action_result(
                "resolved",
                receipt.get("dispatched", action_sent),
                op=action_op,
                effect=receipt.get("effect"),
                **action_fields,
            )
    if was_pre_dispatch_refusal:
        refusal_code = _infer_refusal_code(
            getattr(eff, "error_code", None) if eff is not None else None,
            error or (receipt.get("evidence") if receipt else ""),
        )
        if profiled or _CLI_JSON_MODE.get() or refusal_code in _ALWAYS_NONZERO_REFUSAL_CODES:
            reason_msg = error or (receipt.get("evidence") if receipt else "") or "action refused before dispatch"
            print(f"not applied: {refusal_code}: {reason_msg}", file=sys.stderr)
            if action_fields is not None and action_op is not None:
                _record_action_result("refused", False, op=action_op, code=refusal_code, **action_fields)
            _record_cli_error(
                refusal_code,
                reason_msg,
                data={
                    "effect": "refused",
                    "dispatched": False,
                    "code": refusal_code,
                    "reason": reason_msg,
                    "op": op,
                    "snapshot_id": nm.snapshot_id if nm is not None else state.last_snapshot,
                },
            )
            return 4
    if (paced or (profiled and op == "scroll")) and (
        dispatched is not True or (receipt or {}).get("effect") != "confirmed"
    ):
        code = "typing_unverified" if paced else "scroll_unverified"
        reason = "Input may have landed. Inspect the bound application before acting again."
        err_data: dict[str, Any] = {"dispatched": dispatched, "receipt": receipt}
        if isinstance(receipt, dict) and isinstance(receipt.get("effect"), str):
            err_data["effect"] = receipt["effect"]
        elif action_fields is None:
            err_data["effect"] = "unverifiable"
        _record_cli_error(code, reason, data=err_data)
        print(f"{code}: {reason}", file=sys.stderr)
        return 5
    return 0


async def cmd_s1(args: Any) -> int:
    from typesafe_sdk import AsyncTypeSafeClient

    from jevdual.keys import load_keys
    from jevdual.policy import JevPolicy, StepContext

    if not load_keys().get("TYPESAFE_API_KEY"):
        print("TYPESAFE_API_KEY missing", file=sys.stderr)
        _record_cli_error(
            "missing_api_key",
            "TYPESAFE_API_KEY missing",
            hint="export TYPESAFE_API_KEY to use System 1 proposals",
        )
        return 2
    state = SessionState.load(session_dir(args.session))
    operations = _operations(args, state)
    if operations is not None and args.act:
        operations.assert_available()
        _check_native_binding(state)
    driver, bridge = await bind(state)
    try:
        bridge.window_controls = False
        nm, receipt = await observe(state, bridge)
        if receipt:
            print(f"receipt (previous action): {receipt['text']}")
        async with AsyncTypeSafeClient() as client:
            t0 = time.perf_counter()
            decision = await JevPolicy(client).decide(
                nm.menu,
                StepContext(
                    task=state.task,
                    requirements=state.requirements,
                    recent_actions=tuple(state.memory[-8:]),
                    step=state.step + 1,
                ),
            )
            ms = (time.perf_counter() - t0) * 1000
    finally:
        await driver.shutdown()
    if decision.target == -2:
        print("fullscreen_operator_only: use an explicit operator look/do click", file=sys.stderr)
        return 2
    tgt = ""
    if decision.target is not None:
        c = nm.menu.candidate(decision.target)
        tgt = f" on [{decision.target}] {c.label if c else '?'!r} (target p={decision.target_confidence:.2f})"
    print(
        f"System 1 proposes: {decision.operation} (p={decision.operation_confidence:.2f}){tgt}  [{ms:.0f} ms]"
    )
    alts = sorted(decision.target_probabilities.items(), key=lambda kv: -kv[1])[1:4]
    if alts:
        print(
            "  alternatives: "
            + ", ".join(
                f"[{i}] {(nm.menu.candidate(i).label if nm.menu.candidate(i) else '?')!r} {p:.2f}"
                for i, p in alts
            )
        )
    if getattr(decision, "text", None):
        print(f"  text: {decision.text!r}")  # type: ignore[attr-defined]
    state.log(
        {
            "kind": "s1",
            **({"proposal_only": True} if not args.act else {}),
            "operation": decision.operation,
            "p": decision.operation_confidence,
            "target": decision.target,
            "target_p": decision.target_confidence,
        }
    )
    state.save()
    if args.act and decision.operation in ("type", "append") and decision.target is not None:
        # System 1 picks the field; the text is System 2's to supply (the harness never composes it)
        c = nm.menu.candidate(decision.target)
        print(
            f"System 1 would {decision.operation} into [{decision.target}] {c.label if c else '?'!r}; supply the text: "
            f'footwork do {decision.operation} {decision.target} "..."'
        )
        return 0
    if args.act and decision.operation in _ROUTES and decision.target is not None:
        text = getattr(decision, "text", None)
        words = [decision.operation, str(decision.target)] + ([text] if text else [])
        args.words = words
        return await cmd_do(args)
    return 0


def carried_checks(records: list[dict[str, Any]], menu: Menu) -> list[dict[str, Any]]:
    """V5: for each carried value this session typed or appended, whether the field holds it now, checked
    by the harness: a typed field must equal the value, an appended one must end with it as its own line.
    The verifier reads a verdict instead of comparing a trajectory line with the window itself (V4)."""
    out = []
    seen = set()
    for rec in records:
        c = rec.get("carry")
        label = rec.get("target_label")
        if rec.get("kind") != "do" or not c or not label or (label, c["name"]) in seen:
            continue
        seen.add((label, c["name"]))
        field = next((x for x in menu.candidates if x.label == label), None)
        src = f"read at {c['location'] or c['title']}"
        if field is None:
            verdict = (
                f"harness check: {label!r} is not on the current window, so @{c['name']} cannot be checked"
            )
        else:
            value = field.value or ""
            last = value.rstrip("\n").split("\n")[-1]
            ok = value == c["text"] if rec.get("op") == "type" else last == c["text"]
            where = "its value" if rec.get("op") == "type" else "its last line"
            verdict = (
                f"harness check: {label!r} holds @{c['name']} = {c['text']!r} ({src}) as {where}"
                if ok
                else f"harness check: {label!r} does NOT hold @{c['name']} = {c['text']!r} ({src}) as {where}; {where} is {last if rec.get('op') != 'type' else value!r}"
            )
        out.append({"step": "check", "actions": [verdict]})
    return out


def carry_line(name: str, c: dict[str, Any]) -> str:
    """How a carried value reads on the verifier's trajectory: the value, where it was read, and for a
    match which occurrence it was and the lines around it (V6)."""
    line = f"read @{name} = {c['text']!r} at {c['location'] or c['title']} from {c['element_role']} {c['element_label']!r}"
    if c.get("occurrence"):
        line += f"; {c['occurrence']}"
    if c.get("surroundings"):
        line += f"; around it: {c['surroundings']}"
    return line


def _carried_values(own: Path, others: list[str]) -> tuple[str, ...]:
    """The values carried in this session and the sessions it names: facts with a recorded source."""
    out = []
    for d in (own, *[Path(o) for o in others]):
        p = d / carry.CARRIES
        if p.exists():
            out += [c["text"] for c in json.loads(p.read_text()).values()]
    return tuple(out)


def cross_context(d: Path, *, last: int = 12) -> list[dict[str, Any]]:
    """Trajectory entries from another surface's session: each receipt with its evidence, and each value
    carried there with its source, labelled with the surface."""
    if not (d / "session.json").exists():
        return []
    other = SessionState.load(d)
    where = f"{other.app} {other.last_url or other.last_title}".strip()
    out: list[dict[str, Any]] = []
    log_path = d / "session.jsonl"
    if log_path.exists():
        for line in log_path.read_text().splitlines():
            rec = json.loads(line)
            if rec.get("kind") == "receipt":
                act = (rec.get("action") or {}).get("line", "action")
                out.append(
                    {
                        "surface": where,
                        "actions": [f"{act} -> {rec.get('effect')}: {str(rec.get('evidence'))[:160]}"],
                    }
                )
    for name, c in (
        json.loads((d / carry.CARRIES).read_text()) if (d / carry.CARRIES).exists() else {}
    ).items():
        out.append({"surface": where, "actions": [carry_line(name, c)]})
    return out[-last:]


async def cmd_done(args: Any) -> int:
    from jevdual.capability.journal import Busy, JournalError
    from jevdual.session_operations import SessionOperations

    state = SessionState.load(session_dir(args.session))
    owned = _operations(args, state)
    domains = {Path(state.authority).resolve(): owned} if owned is not None else {}

    def unresolved(current: SessionState, operations: Any) -> str | None:
        if operations is not None:
            try:
                operations.assert_available()  # All rows, including unprojected legacy attempts.
            except Busy as exc:
                return str(exc)
        pending = current.pending
        canonical = (
            operations.get(pending["operation_id"])
            if operations is not None and pending and pending.get("operation_id")
            else None
        )
        if (
            pending
            and not (
                canonical is not None and canonical.task == current.session_id and not canonical.unresolved
            )
            and pending.get("dispatched") is not False
            and (pending.get("driver_effect") not in ("confirmed", "partial") or pending.get("error"))
        ):
            return f"pending input in {current.path} has no settled result"
        return None

    # Journal locks are nonblocking: opposing A -> B / B -> A contexts refuse
    # busy ownership instead of waiting while each holds its primary domain.
    with contextlib.ExitStack() as custody:
        sources = [state]
        for directory in getattr(args, "context_from", None) or []:
            current = SessionState.load(Path(directory))
            if current.authority:
                location = Path(current.authority)
                if not location.is_absolute() or not location.exists():
                    raise JournalError("context authority is unavailable")
                location = location.resolve()
                if location not in domains:
                    domains[location] = custody.enter_context(SessionOperations(location))
                reloaded = SessionState.load(Path(directory))
                if reloaded.authority != current.authority or reloaded.session_id != current.session_id:
                    raise JournalError("context session changed while acquiring ownership")
                current = reloaded
            sources.append(current)
        for current in sources:
            operations = domains.get(Path(current.authority).resolve()) if current.authority else None
            reason = unresolved(current, operations)
            if reason:
                print(f"not completed: unresolved custody: {reason}", file=sys.stderr)
                return 5
        for current in sources:
            if current.authority:
                operations = domains[Path(current.authority).resolve()]
                _repair_projection_log(current)
                for operation in sorted(operations.status(current.session_id), key=lambda op: op.created):
                    _project_operation(current, operations, operation)
            else:
                # Legacy sources have no authority ownership for projection repair.
                # Refuse unreadable evidence before app/key/provider work and retain it.
                from jevdual.completion import _records

                try:
                    if any(not isinstance(record, dict) for record in _records(current.path)):
                        raise TypeError("projection record is not an object")
                except (OSError, ValueError, TypeError) as exc:
                    print(
                        f"not completed: context_evidence_unreadable: {current.path} ({type(exc).__name__})",
                        file=sys.stderr,
                    )
                    return 5
        if getattr(args, "no_judge", False) or _CLI_DONE_NO_JUDGE.get():
            return await _cmd_done_unjudged(args, state)
        return await _cmd_done_verified(args, state)


async def _cmd_done_unjudged(args: Any, state: SessionState) -> int:
    """Close a session offline with explicit --no-judge; never claims judged effect verification."""
    raw_answer = getattr(args, "answer", "") or ""
    answer = _scrub_or_withhold(state, raw_answer) if raw_answer else ""
    state.log(
        {
            "kind": "done",
            "answer": answer,
            "band": "not_judged",
            "judge_skipped": True,
            "effect_verification": "not_asserted",
            "reason": "closed with explicit --no-judge; verifier judgment skipped",
        }
    )
    state.status = "done"
    state.memory.append(f"step {state.step + 1}: done closed (--no-judge; effect_verification=not_asserted)")
    state.save()
    if state.browser_holder:
        from jevdual import browser_session_holder as bsh

        try:
            await bsh.retire_settled(
                bsh.recorded_runtime(state.browser_holder, state.path),
                expected=state.browser_holder,
            )
        except bsh.HolderRetireUnknown as exc:
            print(f"note: {exc}; it exits after its idle timeout", file=sys.stderr)
    _record_cli_data(
        _safe_operation_value(
            state,
            {
                "status": "done",
                "session": str(state.path),
                "answer": answer,
                "judge_skipped": True,
                "effect_verification": "not_asserted",
            },
        ),
        clear_output=True,
    )
    print("closed with --no-judge (judge_skipped=true, effect_verification=not_asserted). session closed.")
    return 0


async def _cmd_done_verified(args: Any, state: SessionState) -> int:
    from typesafe_sdk import AsyncTypeSafeClient

    from jevdual.keys import load_keys
    from jevdual.verify import Verifier

    if not load_keys().get("TYPESAFE_API_KEY"):
        print("TYPESAFE_API_KEY missing", file=sys.stderr)
        _record_cli_error(
            "missing_api_key",
            "TYPESAFE_API_KEY missing",
            hint="export TYPESAFE_API_KEY or pass `footwork done --no-judge` to close offline without verification",
        )
        return 2
    driver, bridge = await bind(state)
    try:
        nm, receipt = await observe(state, bridge)
        if receipt:
            print(f"receipt (previous action): {receipt['text']}")
        trajectory = [
            {"step": i + 1, "url": state.last_url, "actions": [m.split(": ", 1)[-1]]}
            for i, m in enumerate(state.memory[-12:])
        ]
        # V4: the other surfaces' receipts and the carried values' sources, so a done that moved a value
        # across surfaces can be judged with where the value came from in view
        context = [e for d in (getattr(args, "context_from", None) or []) for e in cross_context(Path(d))]
        if context:
            trajectory = context + trajectory
        log_path = state.path / "session.jsonl"
        records = [json.loads(ln) for ln in log_path.read_text().splitlines()] if log_path.exists() else []
        trajectory += carried_checks(records, nm.menu)
        # M1/M2: evidence for the requested effect from this session's records and the other surfaces'.
        # Opt-in (FOOTWORK_COMPLETION=effect_evidence) until independently authored cases validate it;
        # the default keeps the decision Q16c adopted (done text is always answer-bearing)
        from jevdual.completion import session_effects

        by_evidence = os.environ.get("FOOTWORK_COMPLETION") == "effect_evidence"
        effects = None
        if by_evidence:
            document = state.last_title.split(" — ")[0] if state.mode == "native" else ""
            effects = session_effects(state.path, document=document)
            for d in getattr(args, "context_from", None) or []:
                effects += session_effects(Path(d))
        async with AsyncTypeSafeClient() as client:
            t0 = time.perf_counter()
            v = await Verifier(client).verify(
                state.task,
                state.requirements,
                nm.menu,
                args.answer or None,
                # M1: with effect evidence, done text is an explanation unless the task asks for an answer
                # (start --answer, or Jev's answer_required); a fact it states is still checked
                answer_expected=state.answer_expected or (bool(args.answer) and not by_evidence),
                trajectory=trajectory or None,
                carried=_carried_values(state.path, getattr(args, "context_from", None) or []),
                effects=tuple(effects) if effects is not None else None,
            )
            ms = (time.perf_counter() - t0) * 1000
    finally:
        await driver.shutdown()
    unmet = v.unmet_effective or v.unmet
    print(f"verifier: {v.band} (complete p={v.complete:.2f}) [{ms:.0f} ms]: {v.reason}")
    for req, p in sorted(unmet.items(), key=lambda kv: -kv[1]):
        print(f"  {'unmet' if p >= 0.5 else 'met  '} p(unmet)={p:.2f}: {req}")
    unsupported = getattr(v, "unsupported_claims", None) or []
    for c in unsupported[:3]:
        print(f"  not found on the page: {str(c)[:120]!r}")
    state.log({"kind": "done", "answer": args.answer, "band": v.band, "reason": v.reason, "unmet": unmet})
    if v.band == "accept":
        state.status = "done"
        state.memory.append(f"step {state.step + 1}: done accepted")
        state.save()
        if state.browser_holder:
            from jevdual import browser_session_holder as bsh

            try:
                await bsh.retire_settled(bsh.recorded_runtime(state.browser_holder, state.path),
                                         expected=state.browser_holder)
            except bsh.HolderRetireUnknown as exc:
                print(f"note: {exc}; it exits after its idle timeout", file=sys.stderr)
        print("accepted. session closed.")
        return 0
    state.memory.append(f"step {state.step + 1}: done refused ({v.reason[:80]})")
    state.save()
    _record_cli_error("verification_refused", v.reason)
    return 5


def _pending_code_from_log(state: SessionState) -> str | None:
    """Derive retained pending failure code from trailing session log events without mutating pending."""
    log_path = state.path / "session.jsonl"
    if not log_path.exists():
        return None
    try:
        lines = log_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    for raw_line in reversed(lines):
        if not raw_line.strip():
            continue
        try:
            rec = json.loads(raw_line)
        except ValueError:
            continue
        if not isinstance(rec, dict):
            continue
        kind = rec.get("kind")
        if kind == "post_action_observation_unavailable":
            return "post_action_observation_unavailable"
        if kind == "result_wait" and rec.get("satisfied") is False:
            return "result_unconfirmed"
        if kind in ("do", "do_interrupted", "receipt", "execution_resolution"):
            return rec.get("code") if isinstance(rec.get("code"), str) else None
    return None


def _record_pending_action(state: SessionState) -> None:
    """Expose a retained qualified action as pending from the saved record alone; no effect is inferred."""
    pending = state.pending
    if isinstance(pending, dict):
        pending_op = pending.get("op")
        if isinstance(pending_op, str) and pending_op in _ACTION_RESULT_OP_SET:
            code = pending.get("code")
            if not code and pending.get("release_uncertain") is True:
                code = "release_uncertain"
            if not code:
                code = _pending_code_from_log(state)
            _record_action_result(
                "pending",
                pending.get("dispatched"),
                op=pending_op,
                code=code if isinstance(code, str) else None,
                **_action_ids(
                    state,
                    operation_id=pending.get("operation_id"),
                    action_id=pending.get("action_id"),
                    snapshot_id=pending.get("observation"),
                ),
            )


_record_pending_click = _record_pending_action


def _orphaned_desktop_token(state: SessionState) -> str | None:
    pending = state.pending
    if not isinstance(pending, dict) or pending.get("release_uncertain") is not True:
        return None
    orphaned_token = pending.get("orphaned_token")
    if not isinstance(orphaned_token, str) or not orphaned_token:
        return None
    from jevdual.coordination import Coordinator

    for row in Coordinator().status().get("requests", []):
        if row.get("token") == orphaned_token and row.get("state") == "orphaned":
            return orphaned_token
    return None


async def cmd_status(args: Any) -> int:
    state = SessionState.load(session_dir(args.session))
    operations = _operations(args, state)
    if operations is not None:
        selected = getattr(args, "operation", None)
        if selected:
            item = operations.get(selected)
            if item is None or item.task != state.session_id:
                raise NativeBridgeError("operation_not_found", "no such operation in this session")
            items = [item]
        else:
            items = operations.status(state.session_id)
        if getattr(args, "reconcile", False):
            still_orphaned = _orphaned_desktop_token(state)
            if still_orphaned is not None:
                hint = f"footwork control recover {still_orphaned} --input-cleaned"
                msg = (
                    f"release_uncertain: desktop claim {still_orphaned} is still orphaned; "
                    f"verify held inputs and run `{hint}` before reconciling"
                )
                print(msg, file=sys.stderr)
                _record_cli_error(
                    "release_uncertain",
                    msg,
                    hint=hint,
                    data={"release_uncertain": True, "orphaned_token": still_orphaned},
                )
                return 4
            reconciled = []
            for prior in items:
                item = operations.reconcile(prior.id)
                if (item.state, item.phase, item.disposition) != (
                    prior.state,
                    prior.phase,
                    prior.disposition,
                ):
                    state.log(
                        {
                            "kind": "execution_resolution",
                            "operation_id": item.id,
                            "prior": {
                                "state": prior.state,
                                "phase": prior.phase,
                                "disposition": prior.disposition,
                            },
                            "resolution": operations.receipt(item),
                        }
                    )
                _project_operation(state, operations, item)
                reconciled.append(item)
            items = reconciled
            if isinstance(state.pending, dict) and state.pending.get("release_uncertain") is True:
                prior_pending = dict(state.pending)
                state.pending = None
                state.log(
                    {
                        "kind": "execution_resolution",
                        "reason": "release_uncertain_reconciled",
                        "prior_pending": prior_pending,
                    }
                )
                state.save()
        print(
            json.dumps(
                {
                    "authority": state.authority,
                    "session_id": state.session_id,
                    "native_scope": state.native_scope,
                    "operations": [operations.receipt(op) for op in items],
                    "domain_unresolved": [operations.receipt(op) for op in operations.domain_unresolved()],
                },
                sort_keys=True,
            )
        )
        if not selected or (state.pending or {}).get("operation_id") == selected:
            _record_pending_action(state)
        return 0
    if getattr(args, "reconcile", False) or getattr(args, "operation", None):
        if (
            getattr(args, "reconcile", False)
            and not getattr(args, "operation", None)
            and isinstance(state.pending, dict)
            and state.pending.get("release_uncertain") is True
        ):
            still_orphaned = _orphaned_desktop_token(state)
            if still_orphaned is not None:
                hint = f"footwork control recover {still_orphaned} --input-cleaned"
                msg = (
                    f"release_uncertain: desktop claim {still_orphaned} is still orphaned; "
                    f"verify held inputs and run `{hint}` before reconciling"
                )
                print(msg, file=sys.stderr)
                _record_cli_error(
                    "release_uncertain",
                    msg,
                    hint=hint,
                    data={"release_uncertain": True, "orphaned_token": still_orphaned},
                )
                return 4
            prior_pending = dict(state.pending)
            state.pending = None
            state.log(
                {
                    "kind": "execution_resolution",
                    "reason": "release_uncertain_reconciled",
                    "prior_pending": prior_pending,
                }
            )
            state.save()
        else:
            print("reconciliation requires a durable session started with --authority", file=sys.stderr)
            return 2
    if _CLI_JSON_MODE.get():
        withhold = bool(_unscrubbable_secret_names(state))
        status_payload: dict[str, Any] = {
            "session": str(state.path),
            "status": state.status,
            "mode": state.mode,
            "app": state.app,
            "pid": state.pid,
            "window_id": state.window_id,
            "posture": state.posture,
            "step": state.step,
            "task": "{secret_withheld}" if (withhold and state.task) else state.task,
            "requirements": ["{secret_withheld}"] if (withhold and state.requirements) else list(state.requirements),
            "snapshot_id": state.last_snapshot or None,
            "coordination_token": state.coordination_token or None,
            "filmed": state.filmed,
            "memory": ["{secret_withheld}"] if (withhold and state.memory) else list(state.memory[-12:]),
            "pending": (
                {"redacted": True, "dispatched": state.pending.get("dispatched")}
                if (withhold and state.pending)
                else state.pending
            ),
        }
        _record_cli_data(_safe_operation_value(state, status_payload), clear_output=True)
    _record_pending_action(state)
    print(
        f"{state.status}: {state.app} window {state.window_id} ({state.posture}), step {state.step}, "
        f"task {state.task!r}"
    )
    print("requirements:", "; ".join(state.requirements) or "(none)")
    for m in state.memory[-12:]:
        print(" ", m)
    if state.pending:
        print("pending receipt for:", state.pending["line"])
    return 0


async def cmd_stop(args: Any) -> int:
    """Signal a cooperative stop for a session without requiring app, desktop, or session claims."""
    from urllib.parse import quote

    from jevdual.coordination import CoordinationError, Coordinator

    directory = session_dir(args.session).resolve()
    if not directory.is_dir():
        raise NativeBridgeError(
            "session_not_found",
            f"No initialized session at {directory}; start must complete successfully before using this session.",
        )
    state = SessionState.load(directory)
    if state.dir and Path(state.dir).resolve() != directory:
        raise CoordinationError("session directory binding changed; refusing stop outside the owned session")
    raw_op = getattr(args, "operation", None)
    operation_id = raw_op.strip() if isinstance(raw_op, str) and raw_op.strip() else None

    latch = _write_stop_request(directory, operation_id=operation_id)

    registry = Coordinator()
    revoked_tokens: list[str] = []
    token = state.coordination_token or ""
    if token:
        rec = registry.reservation_record(token)
        if rec is not None and rec.get("state") == "active":
            with contextlib.suppress(CoordinationError):
                registry.revoke(token)
                revoked_tokens.append(token)

    owner = str(directory)
    session_resource = "session/" + quote(owner, safe="")
    active_claim = False
    for row in registry.status().get("requests", []):
        if row.get("state") in ("active", "waiting") and (
            row.get("owner") == owner or session_resource in (row.get("resources") or [])
        ):
            active_claim = True
            break

    settlement = "pending" if (revoked_tokens or active_claim) else "no_active_command"
    payload: dict[str, Any] = {
        "schema": STOP_REQUEST_SCHEMA,
        "acknowledged": True,
        "stop_id": latch["stop_id"],
        "session_ref": state.session_id or None,
        "operation_id": operation_id,
        "revoked_tokens": revoked_tokens,
        "settlement": settlement,
    }
    _record_cli_data(payload, clear_output=True)
    print(f"stop acknowledged ({latch['stop_id']}): settlement={settlement}")
    return 0


async def cmd_read(args: Any) -> int:
    """Package G: carry one element's value (or label) out of the current observation, with its source."""
    state = SessionState.load(session_dir(args.session))
    driver, bridge = await bind(state)
    try:
        nm, receipt = await observe(state, bridge)
    finally:
        await driver.shutdown()
    if receipt:
        print(f"receipt (previous action): {receipt['text']}")
    target = args.target
    if getattr(args, "match", None):
        try:
            c = carry.take_match(
                args.name,
                args.match,
                nm.menu.page_text,
                surface=state.mode,
                app=state.app,
                location=nm.menu.url,
                title=nm.menu.title,
                step=state.step,
                session=str(state.path),
            )
        except carry.CarryError as exc:
            print(f"not carried: {exc}", file=sys.stderr)
            return 4
        return _keep_carry(state, c)
    if not target:
        print("read needs an element id or label, or --match REGEX", file=sys.stderr)
        return 2
    if target.lstrip("-").isdigit():
        cand = nm.menu.candidate(int(target))
        if cand is None:
            print(f"id {target} is not on the current observation; run `footwork look`", file=sys.stderr)
            return 4
    else:
        rid, why = resolve_label(nm, target)
        if rid is None:
            print(why, file=sys.stderr)
            return 4
        cand = nm.menu.candidate(rid)
    try:
        c = carry.take(
            args.name,
            cand,
            surface=state.mode,
            app=state.app,
            location=nm.menu.url,
            title=nm.menu.title,
            step=state.step,
            session=str(state.path),
            part=args.part,
        )
    except carry.CarryError as exc:
        print(f"not carried: {exc}", file=sys.stderr)
        return 4
    return _keep_carry(state, c)


def _keep_carry(state: SessionState, c: carry.Carry) -> int:
    carry.store(state.path, c)
    state.memory.append(f"step {state.step}: read [{c.element_id}] {c.element_label!r} as @{c.name}")
    state.log({"kind": "read", "carry": dataclasses.asdict(c)})
    state.save()
    if _CLI_JSON_MODE.get():
        _record_cli_data(
            {
                "alias": c.name,
                "value": c.text,
                "part": c.part,
                "surface": c.surface,
                "app": c.app,
                "location": c.location,
                "title": c.title,
                "element_id": c.element_id,
                "element_role": c.element_role,
                "element_label": c.element_label,
                "step": c.step,
                "session": c.session,
            }
        )
    print(f"carried {c.provenance()}")
    return 0


async def cmd_check_file(args: Any) -> int:
    """Package G: the exact saved-file oracle for a carried value; exit 0 when a line equals it, 6 when not."""
    name = carry.is_ref(args.ref)
    if name is None:
        print("check-file takes a carried value as @NAME", file=sys.stderr)
        return 2
    src = Path(args.from_session or session_dir(args.session))
    try:
        c = carry.load(src, name)
    except carry.CarryError as exc:
        print(str(exc), file=sys.stderr)
        return 4
    target = Path(args.path).expanduser()
    if getattr(args, "appended", False):
        try:
            before = carry.load_snapshot(session_dir(args.session), target)
        except carry.CarryError as exc:
            print(str(exc), file=sys.stderr)
            return 4
        result = carry.check_append(target, c, before)
    else:
        result = carry.check_file(target, c)
    text = result.receipt(c)
    print(text)
    own = session_dir(args.session)
    if (own / "session.json").exists():
        state = SessionState.load(own)
        state.memory.append(
            f"step {state.step}: check-file {args.path} @{name} -> {'confirmed' if result.ok else 'failed'}"
        )
        state.log(
            {
                "kind": "check_file",
                "ok": result.ok,
                "path": result.path,
                "line": result.line,
                "detail": result.detail,
                "carry": dataclasses.asdict(c),
            }
        )
        state.save()
    return 0 if result.ok else 6


async def cmd_snapshot_file(args: Any) -> int:
    """Package G: record a destination file before the work, for ``check-file --appended``."""
    d = session_dir(args.session)
    d.mkdir(parents=True, exist_ok=True)
    rec = carry.snapshot(d, Path(args.path).expanduser())
    what = (
        f"{len(rec['text'])} characters, sha256 {rec['sha256'][:12]}"
        if rec["exists"]
        else "does not exist yet"
    )
    print(f"snapshot of {rec['path']}: {what}")
    return 0


def _location(state: SessionState, nm: Any) -> str:
    """Where a grant binds: the page URL, or the native window's document (its file) or else its title."""
    if state.mode == "browser":
        return nm.menu.url
    doc = None
    with contextlib.suppress(Exception):  # no document: the window's own identity is the resource
        from jevdual import ax

        doc = ax.document_path(state.pid, state.window_id)
    if doc:
        return f"file://{doc}"
    return f"{nm.menu.url} window {nm.menu.title!r}"


def _proposal(
    state: SessionState,
    nm: Any,
    op: str,
    target: Any,
    text: str | None,
    keys: tuple[str, ...],
    path: tuple[str, ...],
    *,
    file_ref: dict[str, Any] | None = None,
) -> grants.Proposal:
    arguments = (
        text
        if op in ("type", "append", "move", "navigate", "drag")
        else ("+".join(keys) if keys else " > ".join(path) or None)
    )
    return grants.Proposal(
        op=op,
        location=_location(state, nm),
        element_role=target.role if target is not None else None,
        element_label=target.label if target is not None else None,
        arguments=arguments,
        value=target.value if target is not None else None,
        # a menu item or chord acts on the selection: bind it, so a grant for trashing a.txt does not
        # trash b.txt (the audit's "different selected item")
        selection=tuple(sorted(c.label for c in nm.menu.candidates if c.selected)) if target is None else (),
        element_ref=(json.dumps(file_ref, sort_keys=True) if file_ref else _element_ref(nm, target)),
    )


def _target_identity(target: Any) -> dict[str, Any]:
    return {
        **{key: getattr(target, key) for key in ("role", "label", "section", "placeholder")},
        **({"native_row_control": target.native_row_control} if getattr(target, "native_row_control", None) is not None else {}),
        **({"native_infobar_control": target.native_infobar_control} if getattr(target, "native_infobar_control", None) is not None else {}),
        **({"native_window_control": target.native_window_control} if getattr(target, "native_window_control", None) is not None else {}),
        **({"native_control_opaque": True} if getattr(target, "native_control_opaque", None) is True else {}),
        **({"href": target.href, "href_qualified": True} if qualified_link_href(target) is not None else {}),
        **({key: getattr(target, key) for key in ("native_dom_id", "native_document_url", "native_control_qualified")}
           if qualified_control_identity(target) is not None else {}),
    }


def _element_ref(nm: Any, target: Any) -> str:
    """Q19 R2: "2 of 3" when other elements share the target's role and label (three "Delete draft" links),
    so a grant for one row does not clear another; empty when the element is unique."""
    if target is None:
        return ""
    if qualified_control_identity(target) is not None:
        return json.dumps({"kind": "qualified_native_control", **_target_identity(target)}, sort_keys=True)
    if target.section or target.placeholder:
        # Newly qualified controls bind grants to their semantic context, never their ordinal.
        # Legacy context-free refs remain compatible; an old ordinal grant cannot authorize a
        # newly qualified row merely because that row moved into the same position.
        return json.dumps({
            "kind": "qualified_target",
            **{key: getattr(target, key) for key in ("role", "label", "section", "placeholder")},
            **({"text_scope_signature": getattr(nm, "text_scope_signature", None)} if target.placeholder else {}),
        }, sort_keys=True)
    same = [c.id for c in nm.menu.candidates if c.role == target.role and c.label == target.label]
    return f"{same.index(target.id) + 1} of {len(same)}" if len(same) > 1 else ""


async def cmd_grant(args: Any) -> int:
    """Package H: allow one exact effect on one resource, issued against the current observation."""
    state = SessionState.load(session_dir(args.session))
    operations = _operations(args, state)
    if operations is not None:
        _check_native_binding(state)
    op, cid, raw_text, keys, path = parse_do(args.words)
    ref = carry.is_ref(raw_text) if op in ("type", "append") else None
    if ref is not None:
        try:
            raw_text = carry.load(Path(getattr(args, "from_session", None) or state.dir), ref).text
        except carry.CarryError as exc:
            print(str(exc), file=sys.stderr)
            return 4
    if raw_text and re.search(r"\{[A-Za-z_][A-Za-z0-9_]*\}", raw_text):
        print("a grant never binds a secret's value; grant the field without it", file=sys.stderr)
        return 2
    driver, bridge = await bind(state)
    try:
        nm, _ = await observe(state, bridge)
        target = None
        file_target = None
        if isinstance(cid, str):
            if cid.startswith("file:"):
                file_target, rid = _file_target(state, nm, cid)
                why = ""
            else:
                rid, why = resolve_label(nm, cid, op=op)
            if rid is None:
                print(why, file=sys.stderr)
                return 4
            cid = rid
        if cid is not None:
            target = nm.menu.candidate(cid)
            if target is None:
                print(f"id {cid} is not on the current observation", file=sys.stderr)
                return 4
        if op == "drag":
            destination, why = resolve_destination(nm, raw_text or "")
            if destination is None:
                print(why, file=sys.stderr)
                return 4
            raw_text = destination.label
        g = grants.issue(
            _proposal(
                state,
                nm,
                op,
                target,
                raw_text,
                keys,
                path,
                file_ref=file_target.binding.to_record() if file_target else None,
            ),
            uses=args.uses,
            step=state.step,
        )
    finally:
        await driver.shutdown()
    if operations is not None:
        from jevdual.session_operations import native_binding

        _check_native_binding(state)
        operations.issue_grant(state.session_id, g, resource=native_binding(state.native_binding))
    else:
        grants.record(state.path, g)
    state.log({"kind": "grant", "grant": grants.as_dict(g)})
    state.save()
    print(f"granted {g.id}: {g.describe()}")
    return 0


def _split(s: str | None, sep: str) -> tuple[str, ...]:
    return tuple(x.strip() for x in (s or "").split(sep) if x.strip())
