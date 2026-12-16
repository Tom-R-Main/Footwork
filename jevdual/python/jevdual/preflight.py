"""Read-only shot planning. No execution, grants, captured pixels or retained observations."""

from __future__ import annotations

import asyncio
import json
import math
import os
import stat
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import coordination, native, session
from .action_timing import span
from .authorize import JUDGED_ROUTES

MAX_BYTES = 32_768
MAX_STEPS = 32
MAX_SELECTOR = 256
AXES = ("observe", "interact", "verify", "film")
READS = {"look", "read"}
TARGETED = {"click", "type", "append", "enter", "hover", "drag", "point", "read"}
ACTIONS = TARGETED | {"look", "scroll", "key", "hotkey", "menu", "navigate", "move"}
LEVELS = ("none", "observed", "interactive", "verifiable", "filmable")
AVAILABLE, BLOCKED, UNKNOWN = "available", "blocked", "unknown"

# Keep every value crossing the CLI boundary closed. Exceptions may contain page and field content.
HINTS = {
    "invalid_plan": "Use a bounded shot/1 JSON plan with selectors only and no action payloads.",
    "session_not_found": "Start a session and pass its original directory.",
    "session_unavailable": "Inspect session status and restore the original binding before planning.",
    "session_pending": "Resolve the previous action and inspect its receipt before planning.",
    "authority_unassessed": "Review the durable operation ledger separately before dispatch.",
    "private_preflight_unavailable": "Check the private handoff from its own guarded workflow.",
    "unsupported_route": "Choose a qualified app or browser session for this operation.",
    "window_native_wayland": "Use the dedicated Wayland Writer checks for Writer or a qualified XWayland session.",
    "browser_holder_unavailable": "Start a new owned browser session with a live holder.",
    "browser_client_check_unavailable": "Check that the holder is the only attached browser client.",
    "browser_second_client": "Return to a dedicated browser without competing clients.",
    "browser_operation_unresolved": "Inspect the retained operation before any further action.",
    "browser_observation_required": "Use an opaque ref from the latest footwork browser cdp look.",
    "browser_mutation_unqualified": "Select a directly named native button in the main document.",
    "headless_unfilmed": "Use a qualified headed session to film a visible interaction.",
    "completion_unavailable": "Use an independent completion reader for the intended result.",
    "screen_locked": "Unlock the intended screen and check again.",
    "permission_unavailable": "Check existing accessibility access with footwork doctor.",
    "requires_foreground": "Review the foreground requirement before starting another session.",
    "requires_desktop": "Review exclusive desktop requirements before starting another session.",
    "human_active": "Wait for the foreground to become idle and check again.",
    "platform_posture_unavailable": "Choose an execution posture supported on this host.",
    "authorization_required": "Review the proposed effect and any existing exact grant before dispatch.",
    "once_only_locked": "This once-only mutation was already dispatched; issue a fresh single-use footwork grant to retry.",
    "future_screen": "Check again after the previous action and a fresh observation.",
    "target_changed": "Reobserve the intended app, window or page and confirm its identity.",
    "stale_ref": "Use a current snapshot and matching target from a fresh observation.",
    "selector_not_observed": "Inspect a complete observation with the intended control in view.",
    "selector_not_found": "Check the current screen and use a visible control.",
    "selector_invalid": "Use a label or section:SECTION::LABEL selector.",
    "target_ambiguous": "Choose a unique role or section-qualified label.",
    "caption_binding": "Check the original session, tab and dedicated browser process.",
    "caption_geometry": "Wait for the original button to settle and recheck its whole rectangle.",
    "caption_endpoint": "Check the owned browser's local read-only connection.",
    "caption_process": "Check that the connection belongs to the reserved Chrome process.",
    "caption_focus": "Give focus to the visible document before composing the take.",
    "caption_scale": "Restore normal browser scale before composing the take.",
    "caption_bounds": "Wait for the button bounds to agree with the original observation.",
    "caption_script": "Check isolated-world support on the bound browser.",
    "caption_document": "Restore the original visible, focused document at normal zoom.",
    "caption_probe": "Check the browser's isolated button geometry reader.",
    "caption_unavailable": "Check the current holder's button geometry support.",
    "ownership_revoked": "Check the original exclusive reservation before attempting a new take.",
    "target_unlocated": "Expose the whole target at normal zoom and check its hit area.",
    "target_unfocused": "Check the focused field before the typing step.",
    "target_disabled": "Wait for the intended control to become enabled and observe again.",
    "sensitive_target": "Move sensitive data entry outside the filmed workflow.",
    "append_unavailable": "Use an empty browser field or review the full replacement separately.",
    "replace_unfilmed": "Use an empty field for filmed browser typing.",
    "filming_disabled": "Start a fresh session configured for filmed pointer motion.",
    "reservation_unavailable": "Check the original session's exclusive desktop reservation.",
    "take_ended": "Start a fresh take after reviewing the interruption.",
    "scene_changed": "Restore the bound window, foreground recipient and scene geometry.",
    "pointer_unavailable": "Check the current pointer and platform support without posting input.",
    "pointer_moved_idle": "Review the changed pointer position and start a new take.",
    "path_unavailable": "Check scene bounds and protected regions before planning another path.",
    "filmed_scroll_unsupported": "Use an opted-in filmed browser profile and wheel-capable holder.",
    "wheel_unavailable": "Check the holder, desktop reservation and requested scroll direction.",
    "wheel_recipient_unsafe": "Use a fully visible anchor inside the intended scroll container.",
    "verification_unavailable": "Choose a target with readable effect evidence or an independent check.",
    "excluded_target": "Choose a non-excluded target application or window.",
    "excluded_target_policy_invalid": "Fix FOOTWORK_EXCLUDE_* environment variables or --exclude-* flags.",
    "inspection_unavailable": "Check session and host readiness, then observe again.",
}


class Issue(Exception):
    def __init__(self, code: str, *, unknown: bool = False):
        self.code = code if isinstance(code, str) and code in HINTS else "inspection_unavailable"
        self.status = UNKNOWN if unknown or self.code == "inspection_unavailable" else BLOCKED


@dataclass(frozen=True)
class Step:
    op: str
    target: int | str | None = None
    destination: int | str | None = None
    direction: str = "down"
    ref: str | None = None
    verify: str = "receipt"
    once_only: bool = False


@dataclass(frozen=True)
class Plan:
    steps: tuple[Step, ...]
    film: bool
    snapshot_id: str | None


def _valid(condition: Any) -> None:
    if not condition:
        raise Issue("invalid_plan")


def _bounded(text: Any) -> bool:
    return (
        isinstance(text, str)
        and 0 < len(text) <= MAX_SELECTOR
        and text.strip() == text
        and text.isprintable()
    )


def _selector(value: Any, snapshot: str | None) -> int | str:
    if type(value) is int:
        _valid(snapshot and -(2**31) <= value < 2**31)
    else:
        _valid(_bounded(value) and not value.lstrip("-").isdigit() and not value.startswith(("file:", "{")))
    return value


def _step(raw: Any, snapshot: str | None) -> Step:
    _valid(isinstance(raw, dict) and (("op" in raw) != ("action" in raw)))
    op = raw.get("op", raw.get("action"))
    _valid(isinstance(op, str) and op in ACTIONS)
    keys = {"op", "action", "once_only"}
    _valid(type(raw.get("once_only", False)) is bool)
    if op not in ("look", "point"):
        keys.add("verify")
    target = destination = None
    if op in TARGETED or op == "scroll":
        keys.add("target")
        if "target" in raw:
            target = _selector(raw["target"], snapshot)
    if op == "click":
        keys.add("ref")
    if op == "drag":
        keys.add("destination")
        destination = _selector(raw.get("destination"), snapshot)
    if op == "scroll":
        keys.add("direction")
        _valid(raw.get("direction", "down") in ("up", "down", "left", "right"))
    if "ref" in raw:
        _valid(_bounded(raw["ref"]) and target is None)
    _valid(op not in TARGETED or target is not None or "ref" in raw)
    _valid(
        raw.keys() <= keys and raw.get("verify", "receipt") in ("receipt", "field", "checked", "completion")
    )
    return Step(
        op,
        target,
        destination,
        raw.get("direction", "down"),
        raw.get("ref"),
        raw.get("verify", "receipt"),
        raw.get("once_only", False),
    )


def load_plan(path: Path) -> Plan:
    """Refuse symlinks, FIFOs, duplicate keys, unbounded values and executable/payload fields."""

    def unique(pairs):
        obj = dict(pairs)
        _valid(len(obj) == len(pairs))
        return obj

    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        _valid(stat.S_ISREG(os.fstat(stream.fileno()).st_mode))
        data = stream.read(MAX_BYTES + 1)
    _valid(len(data) <= MAX_BYTES)
    raw = json.loads(data.decode("utf-8"), object_pairs_hook=unique)
    _valid(isinstance(raw, dict) and raw.keys() <= {"schema", "steps", "film", "snapshot_id"})
    _valid(raw.get("schema", "shot/1") == "shot/1" and type(raw.get("film", True)) is bool)
    _valid("snapshot_id" not in raw or _bounded(raw["snapshot_id"]))
    _valid(isinstance(raw.get("steps"), list) and 1 <= len(raw["steps"]) <= MAX_STEPS)
    snapshot = raw.get("snapshot_id")
    return Plan(tuple(_step(step, snapshot) for step in raw["steps"]), raw.get("film", True), snapshot)


def _row(index: int, step: Step, *, film: bool) -> dict:
    required = ["observe"]
    if step.op not in READS:
        required.append("interact")
    if step.op not in ("look", "point"):
        required.append("verify")
    if step.op == "point" or (film and step.op not in READS):
        required.append("film")
    return {
        "step": index,
        "action": step.op,
        "permission": "unknown",
        "mutation_class": "once_only" if step.once_only else ("read_nav" if step.op in READS else "unknown"),
        "once_only_locked": False,
        "judgment_at_dispatch": step.op in (*JUDGED_ROUTES, "navigate"),
        "required": required,
        **dict.fromkeys(AXES, UNKNOWN),
        "reasons": {},
    }


def _mark(row, axis, code, *, unknown=False):
    issue = Issue(code, unknown=unknown)
    row[axis] = issue.status
    row["reasons"][axis] = issue.code


def _unresolved(row, issue):
    for axis in AXES:
        if row[axis] == UNKNOWN and axis not in row["reasons"]:
            _mark(row, axis, issue.code, unknown=issue.status == UNKNOWN)


def _report(rows: list[dict], route: str) -> dict:
    first = None
    for row in rows:
        reached = 0
        for index, axis in enumerate(AXES, 1):
            if axis in row["required"] and row[axis] != AVAILABLE:
                break
            if row[axis] == AVAILABLE:
                reached = index
        row["level"] = LEVELS[reached]
        unresolved = [axis for axis in row["required"] if row[axis] != AVAILABLE]
        if unresolved and first is None:
            axis = next((axis for axis in unresolved if row[axis] == BLOCKED), unresolved[0])
            reason = row["reasons"].get(axis, "inspection_unavailable")
            first = {
                "step": row["step"],
                "axis": axis,
                "status": row[axis],
                "code": reason,
                "remediation": HINTS[reason],
            }
    return {
        "schema": "shot_preflight/1",
        "route": route,
        "dispatched": False,
        "authorized": False,
        "recheck_at_dispatch": True,
        "ready": first is None,
        "first_blocker": first,
        "steps": rows,
    }


def _rows(plan, *, filmed=False):
    rows = []
    future = False
    for index, step in enumerate(plan.steps, 1):
        row = _row(index, step, film=plan.film or filmed)
        if future:
            _unresolved(row, Issue("future_screen", unknown=True))
        rows.append(row)
        future |= step.op not in READS
    return rows


def _failure(rows, route, issue):
    for row in rows:
        _unresolved(row, issue)
    return _report(rows, route)


def _as_issue(exc):
    code = exc.reason if isinstance(exc, native.NativeBridgeError) else getattr(exc, "code", None)
    if not isinstance(code, str):
        return Issue("inspection_unavailable")
    code = {
        "accessibility_not_granted": "permission_unavailable",
        "accessibility_unavailable": "permission_unavailable",
        "browser_window_native_wayland": "window_native_wayland",
        "stale": "stale_ref",
        "target_missing": "stale_ref",
        "resource_changed": "target_changed",
        "browser_identity_mismatch": "target_changed",
        "document_changed": "target_changed",
        "browser_validation_unavailable": "stale_ref",
    }.get(code, code)
    return Issue(code)


def _choose(state, nm, value, op):
    if isinstance(value, str):
        cid, why = session.resolve_label(nm, value, op=op)
        if cid is None:
            code = session._selector_failure_code(nm, why)
            raise Issue(code, unknown=code == "selector_not_observed")
    elif value is not None:
        cid = value
        before = state.last_menu()
        prior = before.candidate(cid) if before else None
        current = nm.menu.candidate(cid)
        if not prior or not current or prior.placeholder != current.placeholder:
            raise Issue("stale_ref")
        if state.mode == "native":
            from dataclasses import replace

            if state.last_native_ambiguous is None or cid in state.last_native_ambiguous:
                raise Issue("target_ambiguous")
            if native.check_stale_numeric_ref(
                replace(nm, menu=before, snapshot_id=state.last_snapshot), nm, cid
            ):
                raise Issue("stale_ref")
            if (
                current.placeholder
                and current.role in ("textbox", "searchbox")
                and (
                    not state.last_native_text_scope_signature
                    or state.last_native_text_scope_signature != nm.text_scope_signature
                )
            ):
                raise Issue("stale_ref")
        else:
            from .browser_driver import check_target_identity

            previous = state.last_browser_fingerprints.get(str(cid))
            if not previous or not check_target_identity(previous, nm, cid)[0]:
                raise Issue("stale_ref")
        peers = session.peer_position(before.candidates, cid)
        if peers and peers[1] > 1 and peers != session.peer_position(nm.menu.candidates, cid):
            raise Issue("target_changed")
    elif op == "scroll":
        containers = [candidate for candidate in nm.menu.candidates if "scroll" in candidate.operations]
        if len(containers) > 1:
            raise Issue("target_ambiguous")
        if containers:
            return containers[0]
        if state.mode == "native":
            raise Issue("selector_not_found")
        return None
    else:
        return None
    return nm.menu.candidate(cid)


def _classify_step(state, nm, step, target, destination=None):
    """Deterministically classify a step and inspect once-only lock state without spending grants."""
    from . import grants
    from .arbiter import ArbiterPolicy
    from .authorize import (
        action_for,
        classify_mutation,
        focused_candidate,
        is_fresh_once_only_grant,
        once_only_key,
    )
    from .completion import _records, once_only_dispatch

    if step.op in READS or step.op == "point":
        return ("once_only" if step.once_only else "read_nav"), False, None
    pol = ArbiterPolicy.from_toml()
    dest_text = destination.label if destination is not None else (
        str(step.destination) if step.destination is not None else None
    )
    route = "click" if step.op == "navigate" else step.op
    action = action_for(
        route,
        nm,
        "s2",
        target=target,
        text=dest_text if step.op == "drag" else (step.direction if step.op == "scroll" else None),
    )
    mclass = classify_mutation(action, policy=pol, op=step.op, once_only=step.once_only)
    selection = tuple(sorted(c.label for c in nm.menu.candidates if c.selected))
    key_target = target if target is not None else (focused_candidate(nm) if step.op in ("key", "hotkey") else None)
    key = once_only_key(
        op=step.op,
        location=session._location(state, nm),
        target=key_target,
        text=dest_text if step.op in ("drag", "move") else None,
        selection=selection,
        element_ref=session._element_ref(nm, key_target),
    )
    prior = once_only_dispatch(_records(state.path), key, pending=state.pending, pending_step=state.step)
    if prior is not None:
        mclass = "once_only"
        has_fresh = False
        if step.op not in ("type", "append"):
            proposal = session._proposal(
                state, nm, step.op, target, dest_text if step.op == "drag" else None, (), ()
            )
            has_fresh = any(
                grants.why_not(grant, proposal) is None
                and is_fresh_once_only_grant(grant, prior_step=prior.step, prior_t=prior.t)
                for grant in grants.load(state.path)
            )
        return mclass, (not has_fresh), prior
    return mclass, False, None


async def _check_policy(state, nm, step, target, *, destination=None, once_only_locked=False, prior=None):
    """Run deterministic policy without model calls, plaintext substitutions or grant consumption."""
    from . import grants
    from .arbiter import ArbiterPolicy
    from .authorize import Authorizer, action_for
    from .completion import _records, repeat_of

    if step.op in READS or step.op == "point":
        return
    if once_only_locked:
        raise Issue("once_only_locked")
    if prior is not None:
        # Cleared by an unspent fresh single-use grant issued after the prior dispatch.
        return
    authorizer = Authorizer(policy=ArbiterPolicy.from_toml(), authorized_actions=state.authorized)
    text = destination.label if destination is not None else (
        str(step.destination) if step.destination is not None else None
    )
    action = action_for(step.op, nm, "s2", target=target, text=text)
    paused = await authorizer.check(nm, action, task=state.task)
    if not paused and step.op == "click":
        paused = repeat_of(_records(state.path), "click", url="", label=target.label)
    if not paused:
        return
    if step.op not in ("type", "append"):
        proposal = session._proposal(state, nm, step.op, target, text, (), ())
        if any(grants.why_not(grant, proposal) is None for grant in grants.load(state.path)):
            return
    raise Issue("authorization_required")


def _operation(bridge, nm, step, cand, destination, *, browser):
    op = step.op
    if op in READS:
        return
    if op not in ({"click", "type", "append", "scroll"} if browser else TARGETED | {"scroll"}):
        raise Issue("unsupported_route")
    if cand and nm.control_states.get(cand.id, {}).get("enabled") is False:
        raise Issue("target_disabled")
    if browser:
        _, _, denied = bridge._validate_target(nm, op, cand.id if cand else -1)
        if denied:
            raise Issue("stale_ref")
        if op == "scroll":
            if cand and not callable(getattr(bridge.operations, "scroll", None)) and not bridge.filmed:
                raise Issue("unsupported_route")
            return
        if op == "append" and cand.value:
            raise Issue("append_unavailable")
        if op == "type" and cand.value and bridge.filmed:
            raise Issue("replace_unfilmed")
        # The holder inserts into an empty field for append and admits a filmed click
        # on the type ref to focus it. Neither is a separate semantic action token.
        if "type" in cand.operations and (op == "append" or (op == "click" and bridge.filmed)):
            return
    else:
        for control in (cand, destination):
            if control is None:
                continue
            if any(
                (control.native_window_control, control.native_infobar_control, control.native_row_control)
            ):
                raise Issue("unsupported_route")
            bridge._require_fresh(nm, control.id)
            bridge._require_unambiguous(nm, control.id)
        if op == "drag":
            if cand.id == destination.id or not callable(getattr(bridge, "drag", None)):
                raise Issue("unsupported_route")
            if not all(_usable_frame(nm.frames.get(c.id)) for c in (cand, destination)):
                raise Issue("target_unlocated")
            return
        if op == "point":
            if (
                not bridge.filmed
                or not isinstance(step.target, str)
                or sys.platform != "darwin"
                or step.target.casefold() != cand.label.casefold()
            ):
                raise Issue("unsupported_route")
            return
    if cand is None or op not in cand.operations:
        raise Issue("unsupported_route")


def _delivery(step, cand, *, filmed, browser):
    if step.op in READS:
        return "background"
    if filmed or step.op in ("drag", "hover", "point"):
        return "desktop"
    if (
        step.op == "hotkey"
        or (browser and step.op == "type" and cand and cand.value)
        or (not browser and step.op == "enter" and sys.platform == "linux")
    ):
        return "foreground"
    return "background"


def _verification(row, step, cand, *, browser, filmed):
    # A receipt or state reader can exist even when the intended operation is withheld.
    if step.verify == "completion":
        _mark(row, "verify", "completion_unavailable", unknown=True)
    elif step.verify == "field" or (step.verify == "receipt" and step.op in ("type", "append")):
        if cand and "type" in cand.operations and cand.value_truncated is not True:
            row["verify"] = AVAILABLE
        else:
            _mark(row, "verify", "verification_unavailable")
    elif step.verify == "checked":
        if cand and cand.checked is not None:
            row["verify"] = AVAILABLE
        else:
            _mark(row, "verify", "verification_unavailable")
    elif step.op in ("hover", "point", "drag", "enter") or (step.op == "scroll" and not (browser and filmed)):
        _mark(row, "verify", "verification_unavailable", unknown=True)
    elif step.op in ("click", "scroll", "read"):
        row["verify"] = AVAILABLE


def _usable_frame(frame):
    return (
        isinstance(frame, (list, tuple))
        and len(frame) == 4
        and all(type(v) in (int, float) and math.isfinite(v) for v in frame)
        and frame[2] > 0
        and frame[3] > 0
    )


def _has_reservation(state):
    """Read the active claim without invoking reservation_record's stale-owner cleanup."""
    claim = coordination._CURRENT.get()
    if not state.coordination_token or claim is None or claim.reservation != state.coordination_token:
        return False
    if claim.owner != str(state.path.resolve()):
        return False
    with claim.registry.db() as db:
        claim._check(db)
        reserved = db.execute(
            "SELECT resources FROM reservations WHERE token=?", (claim.reservation,)
        ).fetchone()
    resources = json.loads(reserved["resources"])
    app = coordination.app_resource(state.app)
    return "desktop" in resources and (
        app in resources or f"{app}/window/{state.pid}/{state.window_id}" in resources
    )


def _read_pointer():
    """A read only. Creating a generic Linux poster could open a portal consent dialog."""
    if sys.platform == "darwin":
        import Quartz

        p = Quartz.CGEventGetLocation(Quartz.CGEventCreate(None))
        return p.x, p.y
    if sys.platform == "linux":
        if os.environ.get("WAYLAND_DISPLAY"):
            from .linux_wayland_pointer import hyprland_cursorpos

            return hyprland_cursorpos()
        if os.environ.get("DISPLAY"):
            from .linux_x11_pointer import _CtypesXTestBackend

            reader = _CtypesXTestBackend(None)
            try:
                return reader.query_pointer()[:2]
            finally:
                reader.close()
    raise Issue("pointer_unavailable", unknown=True)


def _native_scene(state, film, point):
    if sys.platform == "linux":
        from .linux_filmed import linux_filmed_scene_change

        return not linux_filmed_scene_change(
            state.pid, state.window_id, film, point=point, expected_app=state.app
        )
    if sys.platform != "darwin":
        return False
    from . import ax, point_drag, posture
    from .target_exclusion import active_exclusion_policy

    win = ax.frame_of(ax.window_element(state.pid, state.window_id))
    hit = point_drag.app_identity_at(point)
    policy = active_exclusion_policy(session_record=state.excluded_targets)
    if not policy.empty:
        policy.require_allowed(hit, context="preflight")
    return (
        win is not None
        and max(abs(a - b) for a, b in zip((win.x, win.y, win.w, win.h), film.window, strict=True)) <= 1
        and posture.frontmost_pid() == state.pid
        and ax.focused_window_id(state.pid) == state.window_id
        and point_drag.same_app(hit.app_name, state.app)
    )


async def _browser_aim(bridge, nm, step, cand):
    from .browser_driver import unfocused

    film = bridge.filmed
    with span("preflight.locate"):
        rect, _, locate = await bridge._locate(nm.refs[cand.id])
    if not _usable_frame(rect):
        raise Issue("target_unlocated")
    if step.op in ("type", "append") and unfocused(locate):
        raise Issue("target_unfocused")
    frame = (*film.viewport(*rect[:2]), *rect[2:])
    if not _usable_frame(frame) or cand.offscreen:
        raise Issue("target_unlocated")
    if step.op == "click":
        from .caption import aim

        with span("preflight.caption"):
            inset = await aim(bridge, step.op, cand, nm.refs[cand.id], nm.menu.url, rect)
        if inset is not None:
            return frame, film.viewport(*inset)
    return frame, (frame[0] + frame[2] / 2, frame[1] + frame[3] / 2)


async def _film(state, bridge, nm, step, cand):
    from .filmed import FilmedRefusal

    film = bridge.filmed
    if film is None:
        raise Issue("filming_disabled")
    if step.op not in ("click", "type", "append", "scroll", "point"):
        raise Issue("unsupported_route", unknown=step.op in ("hover", "drag", "enter"))
    with span("preflight.reservation"):
        if not _has_reservation(state):
            raise Issue("reservation_unavailable")
        film.check()
    if step.op == "scroll":
        if state.mode != "browser" or getattr(film, "profile", "legacy") == "legacy":
            raise Issue("filmed_scroll_unsupported")
        from .filmed_scroll import preflight_scroll

        with span("preflight.scroll"):
            outcome = await preflight_scroll(bridge, nm, cand.id if cand else -1, step.direction)
        if outcome.effect != "ready" or outcome.dispatched is not False:
            raise Issue(outcome.error_code if outcome.error_code in HINTS else "wheel_unavailable")
    if state.mode == "browser" and cand is not None:
        from .browser_driver import fast_pacing_enabled

        deferred = (fast_pacing_enabled() and getattr(film, "profile", "legacy") != "legacy"
                    and not state.browser_target.get("private_grant"))
        if not deferred:
            with span("preflight.scene"):
                await bridge._scene(nm.menu.url)
        try:
            frame, at = await _browser_aim(bridge, nm, step, cand)
        except Exception:
            # No point check will follow. Preserve scene_changed precedence
            # over an unavailable, unfocused or otherwise unusable target.
            if deferred:
                with span("preflight.scene"):
                    await bridge._scene(nm.menu.url)
            raise
    else:
        frame = film.content if state.mode == "browser" else nm.frames.get(cand.id)
        if not _usable_frame(frame) or (cand and cand.offscreen):
            raise Issue("target_unlocated")
        at = (frame[0] + frame[2] / 2, frame[1] + frame[3] / 2)
    if step.op == "scroll":
        frame = (at[0] - 0.5, at[1] - 0.5, 1, 1)
    with span("preflight.scene"):
        if state.mode == "browser":
            await bridge._scene(nm.menu.url, at)
        elif not await asyncio.to_thread(_native_scene, state, film, at):
            raise Issue("scene_changed")
    try:
        with span("preflight.pointer"):
            here = await asyncio.to_thread(_read_pointer)
    except Exception as exc:
        raise Issue("pointer_unavailable", unknown=True) from exc
    if film.last_pointer and math.dist(here, film.last_pointer) > film.continuity_pt:
        raise Issue("pointer_moved_idle")
    try:
        with span("preflight.path"):
            if not film.stationary(here, at, target=frame):
                film.admit(here, at, target=frame)
    except FilmedRefusal as exc:
        raise Issue("path_unavailable") from exc


def _clients(state):
    from .browser_session_holder import devtools_clients

    clients = devtools_clients(state.browser_target["port"])
    if not clients:
        raise Issue("browser_client_check_unavailable", unknown=True)
    if any(client["pid"] != state.browser_holder["pid"] for client in clients):
        raise Issue("browser_second_client")


async def _current(row, state, bridge, nm, step):
    browser = state.mode == "browser"
    if step.ref:
        raise Issue("unsupported_route")
    cand = _choose(state, nm, step.target, step.op)
    dest = _choose(state, nm, step.destination, "destination") if step.op == "drag" else None
    row["observe"] = AVAILABLE
    if cand and (cand.role == "password" or cand.input_type == "password"):
        raise Issue("sensitive_target")
    delivery = _delivery(step, cand, filmed=bool(bridge.filmed), browser=browser)
    row["permission"] = {
        "background": "background_only",
        "foreground": "foreground_permitted",
        "desktop": "exclusive_desktop",
    }[delivery]
    mclass, locked, prior = _classify_step(state, nm, step, cand, dest)
    row["mutation_class"] = mclass
    row["once_only_locked"] = locked
    if step.op in READS:
        if step.op == "read":
            _verification(row, step, cand, browser=browser, filmed=False)
        return
    try:
        _operation(bridge, nm, step, cand, dest, browser=browser)
        if denied := bridge.policy.permits(delivery, why="shot preflight"):
            raise Issue(denied.code)
        if browser:
            with span("preflight.clients"):
                await asyncio.to_thread(_clients, state)
        with span("preflight.policy"):
            await _check_policy(
                state, nm, step, cand, destination=dest, once_only_locked=locked, prior=prior
            )
    except Issue as issue:
        _unresolved(row, issue)
        return
    row["interact"] = AVAILABLE
    _verification(row, step, cand, browser=browser, filmed=bool(bridge.filmed))
    try:
        with span("preflight.film"):
            await _film(state, bridge, nm, step, cand)
    except Exception as exc:  # noqa: BLE001 - no raw scene or page errors cross the command boundary
        issue = exc if isinstance(exc, Issue) else _as_issue(exc)
        _mark(row, "film", issue.code, unknown=issue.status == UNKNOWN)
        if bridge.filmed:
            # A session already in filmed mode cannot fall back to an ordinary action.
            _mark(row, "interact", issue.code, unknown=issue.status == UNKNOWN)
            if step.op == "scroll":
                _mark(row, "verify", issue.code, unknown=issue.status == UNKNOWN)
    else:
        row["film"] = AVAILABLE


async def _headless(directory, rows, plan):
    from . import browser_holder

    # The common CLI resolves directory aliases. The CDP holder authenticates its original
    # absolute socket spelling too (e.g. /tmp vs /private/tmp on macOS). Never follow a
    # descriptor outside this exact, private directory or relax request's peer checks.
    try:
        browser_holder._private_directory(directory)
        descriptor = browser_holder._read_private(directory / browser_holder.HOLDER_FILE)
        socket = Path(descriptor["socket"])
        if (
            not socket.is_absolute()
            or socket.name != browser_holder.SOCKET_FILE
            or socket.parent.resolve(strict=True) != directory.resolve(strict=True)
        ):
            raise Issue("browser_holder_unavailable")
    except (browser_holder.HolderRefused, OSError, ValueError, KeyError, TypeError, Issue):
        return _failure(rows, "owned-headless-cdp", Issue("browser_holder_unavailable"))
    for row, step in zip(rows, plan.steps, strict=True):
        if row["reasons"]:
            continue
        row["permission"] = "guarded_headless"
        _mark(row, "film", "headless_unfilmed")
        _mark(row, "verify", "completion_unavailable")
        if step.op != "click":
            _mark(row, "interact", "browser_mutation_unqualified")
            if step.op not in READS:
                _mark(row, "observe", "browser_observation_required", unknown=True)
                continue
        try:
            result = await browser_holder.request(socket.parent, "preflight", ref=step.ref)
            if not result.get("ok"):
                code = result.get("code")
                if code in ("target_changed", "document_changed", "stale_ref"):
                    raise Issue("stale_ref")
                raise Issue(code if code in HINTS else "browser_holder_unavailable")
            if result.get("observed") is not True or result.get("dispatched") is not False:
                raise Issue("inspection_unavailable")
            row["observe"] = AVAILABLE
            if step.op == "click":
                if result.get("button_eligible") is True:
                    row["interact"] = AVAILABLE
                else:
                    _mark(row, "interact", "browser_mutation_unqualified")
        except Exception as exc:  # noqa: BLE001 - never surface private socket paths or responses
            _unresolved(row, exc if isinstance(exc, Issue) else Issue("browser_holder_unavailable"))
    return _report(rows, "owned-headless-cdp")


async def _guard_session(state, plan, directory):
    if state.path.resolve() != directory.resolve() or state.status != "open":
        raise Issue("session_unavailable")
    if state.mode not in ("native", "browser"):
        raise Issue("window_native_wayland" if state.mode == "wayland" else "unsupported_route")
    if state.pending:
        raise Issue("session_pending")
    if plan.snapshot_id and plan.snapshot_id != state.last_snapshot:
        raise Issue("stale_ref")
    if "private_grant" in state.browser_target:
        raise Issue("private_preflight_unavailable", unknown=True)
    if state.authority:
        raise Issue("authority_unassessed", unknown=True)
    if sys.platform not in ("darwin", "linux"):
        raise Issue("unsupported_route")
    if sys.platform == "linux" and os.environ.get("WAYLAND_DISPLAY"):
        from .browser_driver import _hyprland_native_wayland_chrome

        probe = (
            _hyprland_native_wayland_chrome
            if state.mode == "browser"
            else native._has_native_wayland_hyprland_window
        )
        if await asyncio.to_thread(probe, state.pid):
            raise Issue("window_native_wayland")
    if state.mode == "browser" and not state.browser_target:
        raise Issue("target_changed")
    if state.mode == "native" and state.native_binding:
        session._check_native_binding(state)


async def inspect_plan(directory: Path, plan: Plan) -> dict:
    """Return a closed report only. The only mutation is to the command's private in-memory state."""
    from .browser_holder import CONFIG_FILE

    route = "unsupported"
    rows = _rows(plan)
    try:
        if (directory / CONFIG_FILE).exists():
            if (directory / "session.json").exists():
                raise Issue("session_unavailable")
            return await _headless(directory, rows, plan)
        with span("preflight.guard"):
            state = session.SessionState.load(directory)
            rows = _rows(plan, filmed=bool(state.filmed))
            route = {"native": "native", "browser": "owned-browser", "wayland": "wayland"}.get(state.mode, route)
            await _guard_session(state, plan, directory)
        with span("preflight.bind"):
            driver, bridge = await session.bind(state, read_only=True)
        try:
            with span("preflight.observe"):
                nm = await bridge.observe(screenshot_path=None, read_only=True)
            if state.mode == "native":
                from .point_drag import same_app

                if (nm.pid, nm.window_id) != (state.pid, state.window_id) or not same_app(
                    nm.app_name, state.app
                ):
                    raise Issue("target_changed")
            for row, step in zip(rows, plan.steps, strict=True):
                if row["reasons"]:
                    continue
                try:
                    with span("preflight.step"):
                        await _current(row, state, bridge, nm, step)
                except Exception as exc:  # noqa: BLE001 - emit a fixed code for every bridge refusal
                    _unresolved(row, exc if isinstance(exc, Issue) else _as_issue(exc))
        finally:
            with span("preflight.release"):
                await driver.shutdown()
    except Exception as exc:  # noqa: BLE001 - preserve privacy for bind, observe and cleanup failures
        issue = exc if isinstance(exc, Issue) else _as_issue(exc)
        if issue.code == "window_native_wayland":
            route = "wayland"
        return _failure(_rows(plan), route, issue)
    return _report(rows, route)


async def cmd_preflight(args: Any) -> int:
    """0 qualified for the current route, 4 blocked or unknown, 2 malformed plan."""
    try:
        with span("preflight.load"):
            plan = load_plan(Path(args.plan))
    except (OSError, ValueError, TypeError, Issue, RecursionError):
        result = {
            "schema": "shot_preflight/1",
            "ready": False,
            "dispatched": False,
            "authorized": False,
            "steps": [],
            "first_blocker": {"code": "invalid_plan", "remediation": HINTS["invalid_plan"]},
        }
        exit_code = 2
    else:
        try:
            async with asyncio.timeout(20):
                result = await inspect_plan(session.session_dir(args.session), plan)
        except TimeoutError:
            result = _failure(_rows(plan), "unknown", Issue("inspection_unavailable"))
        exit_code = 0 if result["ready"] else 4
    if exit_code:
        blocker = result["first_blocker"]
        session._record_cli_error(
            blocker["code"], "Shot preflight needs attention.", hint=blocker["remediation"], data=result
        )
    session._record_cli_data(result, clear_output=True)
    print(json.dumps(result, sort_keys=True))
    return exit_code
