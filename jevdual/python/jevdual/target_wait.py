"""Wait for localized observations without calling an input route.

The latest observation is returned to the session. Intermediates are transient, and
only the final read can reconcile a pending operation. An observed predicate is
separate from the action receipt and from any proof of a visible video frame.
"""
from __future__ import annotations

import asyncio
import math
import re
import sys
from dataclasses import dataclass
from typing import Any

from jevdual.action_timing import span
from jevdual.pointer_trace import uptime_raw_ns

CONDITIONS = ("appeared", "unique", "visible", "enabled", "stable", "focused", "changed", "result")
READY_CONDITIONS = ("visible", "enabled", "stable", "focused")
POLL_S = 0.10
STABLE_S = 0.15
Rect = tuple[float, float, float, float]


def arguments(parser, *, action: bool = False) -> None:
    if action:
        parser.add_argument("--ready", choices=READY_CONDITIONS,
                            help="before input, wait for this state on the exact action target")
    parser.add_argument("--until", help="observe an exact control label or result line, without resending input")
    parser.add_argument("--condition", choices=CONDITIONS, help="required observation (default appeared)")
    parser.add_argument("--timeout", type=float, help="deadline per wait in seconds (0.1 to 60, default 10)")
    parser.add_argument("--hold-ms", type=int, help="reading hold after the expected observation (0 to 10000)")


def validate(args: Any) -> None:
    until = getattr(args, "until", None)
    ready = getattr(args, "ready", None)
    timeout = getattr(args, "timeout", None)
    hold = getattr(args, "hold_ms", None)
    if timeout is not None:
        if until is None and not ready:
            raise ValueError("--timeout requires --until or --ready")
        if not math.isfinite(timeout) or not 0.1 <= timeout <= 60:
            raise ValueError("--timeout must be finite and between 0.1 and 60 seconds")
    if hold is not None and not 0 <= hold <= 10_000:
        raise ValueError("--hold-ms must be between 0 and 10000")
    if until is None:
        if getattr(args, "condition", None) or hold is not None:
            raise ValueError("--condition and --hold-ms require --until")
    elif (not until or until.strip() != until or len(until) > 80
          or any(ord(c) < 32 or ord(c) == 127 for c in until)):
        raise ValueError("--until needs an exact nonempty label of at most 80 characters without control characters")


def _rect(value: Any) -> Rect | None:
    if (not isinstance(value, (tuple, list)) or len(value) != 4 or
            not all(type(c) in (float, int) and math.isfinite(c) for c in value)
            or min(value[2:]) <= 0):
        return None
    return tuple(value)


async def measure(bridge: Any, nm: Any, c: Any, condition: str) -> tuple[Rect | None, dict[str, bool]]:
    states = dict(getattr(nm, "control_states", {}).get(c.id, {}))
    box = _rect(getattr(nm, "frames", {}).get(c.id))
    if hasattr(nm, "refs"):
        states.pop("focused_at_location", None)
        ref = nm.refs.get(c.id)
        if not ref or not callable(getattr(bridge, "_locate", None)):
            return None, states
        measured, _, block = await bridge._locate(ref)
        box = _rect(measured)
        if box and isinstance(block, dict):
            if condition == "focused":
                states["focused_at_location"] = (block.get("page_focused") is True
                                                 and block.get("focused") is True and states.get("focused") is not False)
            for key in ("focused", "enabled"):
                if isinstance(block.get(key), bool):
                    states[key] = block[key]
            if "page_focused" in block and block["page_focused"] is not True:
                states["focused"] = False
            if block.get("disabled") is True:
                states["enabled"] = False
    elif (condition == "focused" and "focused" not in states and box
          and sys.platform == "darwin" and getattr(nm, "ax_roles", {}).get(c.id)):
        # Focus is a distinct observation. Do not focus the field to test it.
        from jevdual import ax

        def focused() -> bool:
            field = ax.resolve(nm.pid, nm.window_id, nm.ax_roles[c.id], ax.Frame(*box))
            return ax.focused_element_matches(nm.pid, nm.window_id, field)

        try:
            states["focused"] = await asyncio.to_thread(focused)
        except ax.AXError:
            pass
    return box, states


def _key(nm: Any, c: Any) -> tuple:
    fp = getattr(nm, "fingerprints", {}).get(c.id) or {}
    return (nm.menu.url, c.label, c.role, c.section, c.placeholder, c.native_dom_id,
            fp.get("backend_node_id") or c.id)


def _value(nm: Any, c: Any) -> tuple | None:
    if c.input_type == "password" or c.value_truncated or c.id in getattr(nm, "value_truncated", ()):
        return None
    values = getattr(nm, "values", {})
    value = values.get(c.id, c.value)
    signals = (value, c.checked, c.selected, c.pressed, c.expanded)
    return signals if any(v is not None for v in signals) else None


def _find(nm: Any, selector: str | int, *, action: bool) -> list:
    if isinstance(selector, int):
        c = nm.menu.candidate(selector)
        return [] if c is None else [c]
    if action:
        from jevdual.session import _selector_candidates

        choices, _ = _selector_candidates(nm.menu, selector)
        return choices
    return [c for c in nm.menu.candidates if c.label == selector]


def result_lines(nm: Any, label: str) -> int:
    return sum(part.strip() == label for part in nm.menu.page_text.splitlines())


@dataclass
class Outcome:
    condition: str
    observation: Any = None
    receipt: dict | None = None
    attempts: int = 0
    matches: int = 0
    reason: str = "no_observation"
    observed_ns: int | None = None
    rect: Rect | None = None
    hold_start_ns: int | None = None
    hold_end_ns: int | None = None
    measured_focus_id: int | None = None

    @property
    def satisfied(self) -> bool:
        return self.observed_ns is not None

    def record(self) -> dict:
        return {"condition": self.condition, "observations": self.attempts, "matches": self.matches,
                "reason": self.reason, "observed_ns": self.observed_ns, "rect": self.rect,
                "hold_start_ns": self.hold_start_ns, "hold_end_ns": self.hold_end_ns,
                "claim": "observation_only", "satisfied": self.satisfied}

    async def hold(self, args: Any, filmed: Any = None) -> None:
        if not self.satisfied:
            return
        milliseconds = getattr(args, "hold_ms", None)
        if milliseconds is not None:
            seconds = milliseconds / 1000
        else:
            performance = getattr(filmed, "performance", None)
            seconds = performance().reading_pause_s if callable(performance) else 0
        if seconds:
            self.hold_start_ns = uptime_raw_ns()
            await asyncio.sleep(seconds)
            self.hold_end_ns = uptime_raw_ns()


async def wait_for(
    bridge: Any, selector: str | int, condition: str, timeout: float, *,
    baseline: Any = None, action: bool = False, read=None,
) -> Outcome:
    """Poll an observation factory only. Preserve an inner driver's own timeout."""
    outcome = Outcome(condition)
    prior = []
    stamp = None
    stable_since = 0.0
    deadline = asyncio.timeout(timeout)
    try:
        async with deadline:
            if condition == "changed":
                # A look with no pre-action observation needs a live baseline. Charge
                # it against the same deadline and use the same observation projection.
                if baseline is None:
                    with span("wait.observe"):
                        if read is None:
                            baseline = await bridge.observe(screenshot_path=None)
                        else:
                            baseline, outcome.receipt = await read()
                    outcome.observation = baseline
                    outcome.attempts += 1
                prior = _find(baseline, selector, action=False)
                if (len(prior) != 1 or prior[0].id in getattr(baseline, "ambiguous_targets", ())
                        or _value(baseline, prior[0]) is None):
                    outcome.reason = "change_baseline_unavailable"
                    return outcome
            while True:
                with span("wait.observe"):
                    if read is None:
                        nm = await bridge.observe(screenshot_path=None)
                    else:
                        nm, receipt = await read()
                        if receipt is not None:
                            outcome.receipt = receipt
                outcome.observation = nm
                outcome.attempts += 1
                candidates = _find(nm, selector, action=action)
                outcome.matches = len(candidates)
                outcome.rect = None
                ready = False
                if condition == "result":
                    outcome.matches = result_lines(nm, selector)
                    ready = outcome.matches == 1
                    outcome.reason = "result_ambiguous" if outcome.matches else "result_not_observed"
                elif condition == "appeared":
                    ready = bool(candidates)
                    outcome.reason = "target_not_observed"
                elif len(candidates) != 1 or candidates[0].id in getattr(nm, "ambiguous_targets", ()):
                    outcome.reason = "target_ambiguous" if candidates else "target_not_observed"
                    stamp = None
                else:
                    c = candidates[0]
                    if condition == "unique":
                        ready = True
                    elif condition == "changed":
                        if _key(nm, c) != _key(baseline, prior[0]):
                            outcome.reason = "target_changed"
                            return outcome
                        value = _value(nm, c)
                        ready = value is not None and value != _value(baseline, prior[0])
                        outcome.reason = "value_unchanged" if value is not None else "value_unavailable"
                    else:
                        with span("wait.measure"):
                            rect, states = await measure(bridge, nm, c, condition)
                        outcome.rect = rect
                        if c.offscreen or (not rect and condition in ("visible", "stable")):
                            stamp = None
                            outcome.reason = "geometry_unavailable"
                        elif condition == "stable":
                            now = asyncio.get_running_loop().time()
                            current = (_key(nm, c), rect)
                            if current != stamp:
                                stamp, stable_since = current, now
                            ready = now - stable_since >= STABLE_S
                            outcome.reason = "bounds_unstable"
                        elif condition == "visible":
                            ready = True
                        else:
                            ready = states.get(condition) is True
                            if ready and condition == "focused" and states.get("focused_at_location") is True:
                                outcome.measured_focus_id = c.id
                            outcome.reason = f"{condition}_unconfirmed"
                if ready:
                    outcome.observed_ns = uptime_raw_ns()
                    outcome.reason = "observed"
                    return outcome
                with span("wait.sleep"):
                    await asyncio.sleep(POLL_S)
    except TimeoutError:
        if not deadline.expired():
            raise
    return outcome


def field_focus_changed(before: Any, waited: Outcome, selector: str, target: int, effect: Any) -> bool:
    """A measured transition on one owned field, beyond the condition wait and menu diff."""
    field = getattr(effect, "unfocused_field", None)
    after = waited.observation
    if (waited.condition != "focused" or not waited.satisfied or waited.matches != 1 or
            waited.measured_focus_id is None or not _rect(field) or waited.rect != field or
            effect.operation != "click" or effect.target != target or effect.label != selector or
            effect.dispatched is not True or effect.effect not in ("confirmed", "unverifiable") or
            effect.error_code or not before.snapshot_id or not after.snapshot_id or
            before.snapshot_id == after.snapshot_id or not before.menu.url or before.menu.url != after.menu.url):
        return False
    keys = []
    for menu, cid in ((before, target), (after, waited.measured_focus_id)):
        candidates = _find(menu, selector, action=False)
        if len(candidates) != 1 or not menu.elements_complete or menu.degraded or menu.truncated:
            return False
        c = candidates[0]
        fp = menu.fingerprints.get(cid) or {}
        node, doc = fp.get("backend_node_id"), fp.get("backend_document")
        if (c.id != cid or c.role != "textbox" or c.operations != ("type",) or c.offscreen or
                cid in getattr(menu, "ambiguous_targets", ()) or not menu.refs.get(cid) or
                c.input_type == "password" or fp.get("isolated_plain_field") is not True or
                c.value_truncated or cid in menu.value_truncated or
                type(node) is not int or node <= 0 or not isinstance(doc, str) or
                not re.fullmatch("[a-f0-9]{64}", doc) or
                sum(item.get("backend_node_id") == node for item in menu.fingerprints.values()) != 1):
            return False
        keys.append((doc, node, c.section, c.placeholder, c.native_dom_id, c.input_type, c.value))
    return keys[0] == keys[1] and before.control_states.get(target, {}).get("focused") is not True


def baseline_refusal(nm: Any, selector: str, condition: str) -> str | None:
    """Reject stale success and unmeasurable change before an irreversible send."""
    if condition == "appeared" and _find(nm, selector, action=False):
        return "target_already_present"
    if condition == "result" and result_lines(nm, selector):
        return "result_already_present"
    if condition == "changed":
        prior = _find(nm, selector, action=False)
        if (len(prior) != 1 or prior[0].id in getattr(nm, "ambiguous_targets", ())
                or _value(nm, prior[0]) is None):
            return "change_baseline_unavailable"
    return None
