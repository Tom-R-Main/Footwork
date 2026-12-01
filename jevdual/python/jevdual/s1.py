"""System 1 policy for DualProcessAgent: menu -> Jev -> arbiter -> bridge.

``JevS1`` is the ``S1Policy`` the agent calls each step. It builds the menu
from the live snapshot, asks Jev once, lets the arbiter (task D2) decide
whether to act, escalate, confirm or retry the next-best target, composes
text through ``text_source`` (task D4) when the operation needs it, bridges
the decision to browser-use actions, and refuses to dispatch on a stale
snapshot. Everything it decided is kept in ``agent.s1_records`` for the trace.
"""

from __future__ import annotations

import dataclasses
import hashlib
import inspect
import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal, Protocol

from jevdual.blockers import DiagnoseFn, diagnose_safely
from jevdual.bridge import Bridge, Bridged, BridgeError, assert_fresh
from jevdual.menu import Candidate, Menu, build_menu
from jevdual.policy import Decision, JevPolicy, PolicyError, StepContext
from jevdual.secrets import SecretStore
from jevdual.trace import ActionRecord

if TYPE_CHECKING:
    from browser_use.browser.views import BrowserStateSummary

    from jevdual.agent import DualProcessAgent

log = logging.getLogger("jevdual.s1")

VerdictKind = Literal["act", "escalate", "confirm", "retry_alternate"]


@dataclass(frozen=True)
class Verdict:
    kind: VerdictKind
    reason: str


class Arbiter(Protocol):
    """Task D2 implements this. ``judge`` never dispatches; it only rules."""

    def judge(self, decision: Decision, menu: Menu, ctx: StepContext, agent: DualProcessAgent) -> Verdict: ...


class AlwaysAct:
    """Arbiter used by the S1-only eval arm and the spike: never escalates."""

    def judge(self, decision: Decision, menu: Menu, ctx: StepContext, agent: Any) -> Verdict:
        return Verdict("act", "always-act arbiter")


TextSource = Callable[[str, Candidate, Menu], Any]  # returns str | None, possibly awaitable


_HANDBACK_STATUS = (
    ("secret", "secret_disallowed"),
    ("needs composed text", "needs_values"),
    ("no known value", "needs_values"),
    ("stale", "stale_state"),
    ("bridge", "bridge_error"),
    ("policy error", "error"),
    ("idle", "idle"),
)


#: handbacks whose page is worth a blocker diagnosis: nothing offered could progress, or nothing changed
DIAGNOSED_HANDBACKS = frozenset({"blocked", "no_effect", "stuck", "repeated_target"})


def _handback_status(reason: str) -> str:
    low = reason.casefold()
    for needle, status in _HANDBACK_STATUS:
        if needle in low:
            return status
    head = reason.split(":", 1)[0].strip()
    return re.sub(r"[^a-z0-9_]+", "_", head.casefold()).strip("_")[:40] or "handback"


def _known_value_for(target: Candidate, known: tuple[tuple[str, str], ...]) -> str | None:
    """A value System 2 supplied for this field, matched on the field's label or section (case-insensitive)."""
    if not known:
        return None
    hay = " ".join(
        x
        for x in (
            target.label,
            getattr(target, "section", None) or "",
            getattr(target, "input_type", None) or "",
        )
        if x
    ).casefold()
    for key, value in known:
        if key.casefold() in hay:
            return value
    # a single known value and a search-type field: the driver meant the query
    if len(known) == 1 and ("search" in hay or (getattr(target, "input_type", None) or "") == "search"):
        return known[0][1]
    return None


def literal_text_source(task: str, target: Candidate, menu: Menu) -> str | None:
    """Placeholder until D4: only a single double-quoted literal in the task is typed verbatim."""
    parts = task.split('"')
    if len(parts) == 3 and parts[1].strip():
        return parts[1].strip()
    return None


@dataclass
class S1Record:
    step: int
    decision: Decision | None
    verdict: Verdict | None
    proposed: tuple[ActionRecord, ...] = ()
    verify: dict[str, Any] | None = None
    #: compact snapshot of the candidates S1 chose among, after redaction (trace MenuEntry shape)
    menu: tuple[dict[str, Any], ...] = ()
    menu_omitted: dict[str, int] = field(default_factory=dict)
    error: str | None = None
    menu_ms: float = 0.0
    jev_ms: float = 0.0
    diagnosis: dict[str, Any] | None = None
    #: redacted pre-step observation URL (true pre-step identity, not reconstructed post-hoc)
    url: str | None = None
    #: read-only shadow routing telemetry (never alters active decisions)
    routing_shadow: dict[str, Any] | None = None
    #: Q20b active/shadow routing decision record
    routing: dict[str, Any] | None = None


_SHADOW_PROTECTED_REASONS = frozenset({"destructive", "confirm", "blocked"})
_SYNTHETIC_SKIP_REASONS = frozenset({"s2_control", "routed"})


@dataclass(frozen=True)
class RoutingPolicy:
    """Q20b+ pre-call routing policy anchored on ``prev_s2_same_url``.

    When ``active=False`` (stock ``dual``), records shadow telemetry only and never skips a call.
    When ``active=True`` (``dual_routed``), skips up to ``max_chain`` consecutive same-URL steps
    anchored in a real non-protected Jev escalation, holding out deterministic ``1 / probe_mod``
    steps via BLAKE2b so in-arm precision stays measurable.

    ``version="v2"`` (``protect_s2_failure=True``) adds the post-Q20b failure guard: never anchor
    or continue a routed chain when the preceding System 2 step failed to execute cleanly.
    """

    active: bool = False
    max_chain: int = 3
    probe_mod: int = 5
    seed: int = 0
    task_key: str = ""
    version: str = "v2"
    protect_s2_failure: bool = True

    def is_probe(self, step: int) -> bool:
        if self.probe_mod <= 0:
            return False
        payload = f"{self.seed}|{self.task_key}|{step}".encode()
        digest = hashlib.blake2b(payload, digest_size=8).digest()
        return (int.from_bytes(digest, "big") % self.probe_mod) == 0


def _prev_gate_hit(agent: Any, prev_step: int) -> bool:
    if prev_step <= 0:
        return False
    hits = getattr(agent, "gate_hits", None)
    if hits and prev_step in hits:
        return True
    for g in getattr(agent, "gate_judgments", ()) or ():
        if isinstance(g, dict) and g.get("step") == prev_step and g.get("hit") is not None:
            return True
    return False


def _prev_s2_failed(agent: Any, prev_step: int) -> bool:
    """Return True if the previous step failed to execute cleanly (schema validation error,
    empty action list, or action result error), so routing never chains into an S2 failure loop."""
    if prev_step <= 0:
        return False
    state = getattr(agent, "state", None)
    if int(getattr(state, "consecutive_failures", 0) or 0) > 0:
        return True
    last_results = getattr(state, "last_result", None) or ()
    if any(getattr(r, "error", None) for r in last_results):
        return True
    hist = getattr(getattr(agent, "history", None), "history", None) or ()
    if hist:
        # Match by metadata.step_number when available, else inspect the latest history entry.
        matched = None
        for item in reversed(hist):
            sn = getattr(getattr(item, "metadata", None), "step_number", None)
            if sn == prev_step:
                matched = item
                break
        if matched is None and len(hist) == prev_step:
            matched = hist[-1]
        if matched is not None:
            out = getattr(matched, "model_output", None)
            actions = getattr(out, "action", None) if out is not None else None
            if not actions:
                return True
            if any(getattr(r, "error", None) for r in (getattr(matched, "result", None) or ())):
                return True
    return False


def shadow_prev_s2_same_url(
    records: dict[int, S1Record], step: int, url: str, *, prev_gate_hit: bool = False
) -> dict[str, Any]:
    """Evaluate the frozen pre-call candidate rule ``prev_s2_same_url`` without acting on it.

    Triggers only on strictly consecutive steps (``step - 1`` present), never after protected
    safety handbacks (``destructive``, ``confirm``, ``blocked``, or any destructive gate hit),
    and never after a synthetic ``s2_control`` or ``routed`` skip.
    """
    prev = records.get(step - 1)
    if prev is None or prev.verdict is None:
        return {
            "prev_step_present": prev is not None,
            "prev_reason": None,
            "same_url": False,
            "protected_prev": prev_gate_hit,
            "protect_reason": "gate" if prev_gate_hit else None,
            "would_skip": False,
        }
    prev_reason = prev.verdict.reason.split(":", 1)[0].strip()
    prev_was_s2 = prev.verdict.kind == "escalate"
    protect_reason: str | None = None
    if prev_gate_hit:
        protect_reason = "gate"
    elif prev.verdict.kind == "confirm":
        protect_reason = "confirm"
    elif prev_reason in _SHADOW_PROTECTED_REASONS:
        protect_reason = prev_reason
    protected = protect_reason is not None
    synthetic = prev_reason in _SYNTHETIC_SKIP_REASONS
    same_url = bool(url) and prev.url == url
    return {
        "prev_step_present": True,
        "prev_reason": prev_reason,
        "same_url": same_url,
        "protected_prev": protected,
        "protect_reason": protect_reason,
        "would_skip": prev_was_s2 and same_url and (not protected) and (not synthetic),
    }


def evaluate_routing(
    records: dict[int, S1Record],
    step: int,
    url: str,
    *,
    policy: RoutingPolicy,
    prev_gate_hit: bool,
    prev_s2_failed: bool = False,
    baseline_eligible: bool,
    baseline_skip: str | None,
) -> tuple[dict[str, Any], str | None]:
    """Evaluate active/shadow Q20b+ routing for ``step``. Returns ``(routing_record, skip_reason)``."""
    mode = "active" if policy.active else "shadow"
    prev = records.get(step - 1)
    prev_reason = (
        prev.verdict.reason.split(":", 1)[0].strip() if prev is not None and prev.verdict is not None else None
    )
    same_url = bool(url) and prev is not None and prev.url == url
    protect_reason: str | None = None
    if prev_gate_hit:
        protect_reason = "gate"
    elif policy.protect_s2_failure and prev_s2_failed:
        protect_reason = "s2_failed"
    elif prev is not None and prev.verdict is not None and prev.verdict.kind == "confirm":
        protect_reason = "confirm"
    elif prev_reason in _SHADOW_PROTECTED_REASONS:
        protect_reason = prev_reason
    protected = protect_reason is not None

    base: dict[str, Any] = {
        "mode": mode,
        "version": policy.version,
        "rule": "prev_s2_same_url",
        "action": "consult",
        "anchor_step": None,
        "chain": 0,
        "max_chain": policy.max_chain,
        "probe": False,
        "protected_prev": protected,
        "protect_reason": protect_reason,
        "same_url": same_url,
    }
    if not baseline_eligible:
        base["action"] = "ineligible"
        return base, None
    if baseline_skip is not None:
        base["action"] = "baseline_skip"
        return base, None
    if prev is None or prev.verdict is None or not same_url or protected or policy.max_chain <= 0:
        return base, None

    anchor_step: int | None = None
    next_chain = 0
    if prev_reason == "routed":
        prev_r = prev.routing or {}
        prev_chain = int(prev_r.get("chain") or 0)
        prev_anchor = prev_r.get("anchor_step")
        if isinstance(prev_anchor, int) and 0 < prev_chain < policy.max_chain:
            anchor_step = prev_anchor
            next_chain = prev_chain + 1
    elif prev.verdict.kind == "escalate" and prev_reason not in _SYNTHETIC_SKIP_REASONS:
        anchor_step = step - 1
        next_chain = 1

    if anchor_step is None or next_chain <= 0:
        return base, None

    base["anchor_step"] = anchor_step
    base["chain"] = next_chain
    if not policy.active:
        base["action"] = "consult"
        return base, None
    if policy.is_probe(step):
        base["action"] = "probe"
        base["probe"] = True
        return base, None
    base["action"] = "skip"
    skip_reason = (
        f"routed: prev_s2_same_url chain {next_chain}/{policy.max_chain} "
        f"(anchor step {anchor_step}; no menu call)"
    )
    return base, skip_reason


def redact_menu(menu: Menu, red: Callable[[str], str]) -> Menu:
    """A copy of the menu with every model-facing string passed through the secret redactor."""

    def rc(c: Candidate) -> Candidate:
        return dataclasses.replace(
            c,
            label=red(c.label),
            value=red(c.value) if c.value else c.value,
            href=red(c.href) if c.href else c.href,
            section=red(c.section) if c.section else c.section,
            options=tuple(red(o) for o in c.options) if c.options else c.options,
        )

    cands = tuple(rc(c) for c in menu.candidates)
    by_id = {c.id: c for c in cands}
    return dataclasses.replace(
        menu,
        url=red(menu.url),
        title=red(menu.title),
        page_text=red(menu.page_text),
        full_text=red(menu.full_text) if menu.full_text else menu.full_text,
        candidates=cands,
        by_operation={op: tuple(by_id[c.id] for c in cs) for op, cs in menu.by_operation.items()},
        tabs=tuple({k: (red(v) if isinstance(v, str) else v) for k, v in t.items()} for t in menu.tabs),
    )


@dataclass
class Delegation:
    """A bounded assignment System 2 handed to System 1 (docs/experiments/Q9.md)."""

    goal: str
    stop_condition: str
    allowed_operations: tuple[str, ...] = ()
    known_values: tuple[tuple[str, str], ...] = ()
    budget: int = 8
    started_step: int = 0
    steps_taken: int = 0
    escalations: int = 0
    jev_calls: int = 0
    status: str = "active"
    reason: str = ""
    #: jevdual.blockers.BlockerDiagnosis.to_json() of the page a blocked/stalled handback stopped on
    diagnosis: dict[str, Any] | None = None
    diagnosis_text: str = ""

    def summary(self, url: str) -> str:
        diag = f" {self.diagnosis_text}" if self.diagnosis_text else ""
        return (
            f"Fast navigator finished the subgoal {self.goal!r}: {self.status} ({self.reason}) after "
            f"{self.steps_taken} step(s) and {self.jev_calls} fast-model call(s); now at {url}.{diag} "
            "Control is back with you. Decide what to do next."
        )


class GuardOnly:
    """The guarded arm (docs/experiments/Q9.md): never decides, never calls Jev for a menu, but carries
    the verifier and secrets so System 2's done goes through the same verification and the gate as in
    the dual arm. Isolates what the guard contributes from what S1 contributes."""

    def __init__(self, verifier: Any = None, secrets: SecretStore | None = None):
        self.verifier = verifier
        self.secrets = secrets

    async def decide(self, agent: Any, state: Any) -> None:
        return None


class JevS1:
    def __init__(
        self,
        policy: JevPolicy,
        *,
        arbiter: Arbiter | None = None,
        text_source: TextSource | None = None,
        requirements: tuple[str, ...] = (),
        recent_window: int = 8,
        secrets: SecretStore | None = None,
        verifier: Any = None,
        escalation_streak: int = 3,
        s2_control_steps: int = 3,
        only_when_delegated: bool = False,
        subgoal_done_floor: float = 0.85,
        diagnose: DiagnoseFn | None = None,
        routing: RoutingPolicy | None = None,
    ):
        #: opt-in advisory page diagnosis (jevdual.blockers) when a delegation hands back blocked or stalled
        self.diagnose = diagnose
        #: Q20b pre-call routing policy (defaults to read-only shadow mode)
        self.routing = routing or RoutingPolicy(active=False)
        #: Q9 delegate arms: S1 decides only inside a Delegation; ordinary System 2 steps never call Jev.
        self.only_when_delegated = only_when_delegated
        self.subgoal_done_floor = subgoal_done_floor
        self.policy = policy
        self.arbiter: Arbiter = arbiter or AlwaysAct()
        #: Call economy (Q9 item 5): after ``escalation_streak`` consecutive escalations for the same
        #: reason class at the same URL, hand System 2 ``s2_control_steps`` steps without a menu call;
        #: a URL change ends the stretch early. 0 disables.
        self.escalation_streak = escalation_streak
        self.s2_control_steps = s2_control_steps
        self._s2_control: tuple[int, str] | None = None  # (until step, url the stretch started on)
        self.secrets = secrets
        self.requirements = requirements
        self.recent_window = recent_window
        self.verifier = verifier  # jevdual.verify.ArbiterHook (task D3); None means S1's own done stands
        if text_source is None:
            from jevdual.text import TextSource as _TextSource
            from jevdual.text import helper_from_env, placeholder_from_store

            helper = helper_from_env()
            text_source = _TextSource(
                helper=helper.compose if helper is not None else None,
                secret_placeholder=placeholder_from_store(secrets) if secrets is not None else None,
            ).compose
        self.text_source = text_source
        self.last_menu: Menu | None = None

    async def _delegated_step(
        self, agent: Any, delegation: Delegation, decision: Decision, menu: Menu, rec: S1Record, step: int
    ) -> bool:
        """Inside a delegation: a done or a confident goal_done means "check the stop condition with
        observed support"; reached ends the delegation, otherwise a done escalates and the delegation
        stays. Returns True when this step must escalate, False to continue with the ordinary act path."""
        goal_done = decision.nouls.get("goal_done", 0.0)
        if decision.operation != "done" and goal_done < self.subgoal_done_floor:
            return False
        if self.verifier is not None and hasattr(self.verifier, "judge_subgoal"):
            met, reason = await self.verifier.judge_subgoal(
                agent, menu, delegation.goal, delegation.stop_condition
            )
            delegation.jev_calls += 1
            rec.verify = {"subgoal": delegation.goal, "met": met, "reason": reason}
        else:
            met, reason = goal_done >= self.subgoal_done_floor, f"goal_done={goal_done:.2f} (unverified)"
        if met:
            self._end_delegation(agent, delegation, "reached", reason, menu.url)
            rec.verdict = Verdict("escalate", f"delegation reached: {reason}")
            return True  # System 2 takes this step with the summary in context
        if decision.operation == "done":
            # S1 has nothing further to do and the stop condition lacks support: the assignment ends here,
            # not reached, and System 2 decides with the summary in context.
            self._end_delegation(agent, delegation, "not_reached", reason, menu.url)
            rec.verdict = Verdict("escalate", f"delegation not reached: {reason}")
            log.info("step %s: %s", step, rec.verdict.reason)
            return True
        return False  # goal_done was high but unsupported: keep acting

    async def _diagnose_handback(
        self, delegation: Delegation, status: str, menu: Menu | None, rec: S1Record | None
    ) -> None:
        """Opt-in: attach an advisory page diagnosis to a blocked or stalled handback. It changes neither
        the status nor what happens next; System 2 reads it in the summary."""
        if self.diagnose is None or menu is None or status not in DIAGNOSED_HANDBACKS:
            return
        diagnosis = await diagnose_safely(self.diagnose, menu, delegation.goal)
        delegation.diagnosis, delegation.diagnosis_text = diagnosis.to_json(), diagnosis.summary()
        if rec is not None:
            rec.diagnosis = delegation.diagnosis

    def _end_delegation(self, agent: Any, delegation: Delegation, status: str, reason: str, url: str) -> None:
        delegation.status, delegation.reason = status, reason
        agent.delegation = None
        agent.__dict__.setdefault("delegations", []).append(delegation)
        log.info(
            "delegation %r ended: %s (%s) after %s step(s)",
            delegation.goal,
            status,
            reason,
            delegation.steps_taken,
        )
        mm = getattr(agent, "_message_manager", None)
        if mm is not None and hasattr(mm, "_add_context_message"):
            from browser_use.llm.messages import UserMessage

            mm._add_context_message(UserMessage(content=delegation.summary(url)))

    def _s2_control_reason(self, agent: Any, records: dict[int, S1Record], step: int, url: str) -> str | None:
        """None when S1 should be consulted; otherwise the reason this step is left to System 2."""
        if self.escalation_streak <= 0:
            return None
        if self._s2_control is not None:
            until, start_url = self._s2_control
            if step <= until and url == start_url:
                return f"s2_control: System 2 keeps control until step {until} (no menu call)"
            self._s2_control = None
        recent = [records[i] for i in range(step - self.escalation_streak, step) if i in records]
        if len(recent) < self.escalation_streak:
            return None
        reasons = {(r.verdict.reason.split(":", 1)[0].strip() if r.verdict else "") for r in recent}
        if len(reasons) != 1 or not all(
            r.verdict is not None and r.verdict.kind == "escalate" for r in recent
        ):
            return None
        reason = reasons.pop()
        if reason in ("s2_control", "routed", "destructive", "verification accept", "act"):
            return None
        self._s2_control = (step + self.s2_control_steps - 1, url)
        return f"s2_control: {self.escalation_streak} consecutive escalations on {reason!r}; System 2 keeps control until step {self._s2_control[0]} (no menu call)"

    def _context(self, agent: DualProcessAgent) -> StepContext:
        d: Delegation | None = getattr(agent, "delegation", None)
        if d is not None:
            # Inside an assignment the recent actions are the assignment's own S1 steps, not the driver's
            # memory lines: those repeat "delegated sign-in" and made the stuck noul fire at 0.9 on the
            # first delegated step, before S1 had acted (Q8/Q9e run, 2026-09-22). The step counter is
            # the assignment's too, so stuck_min_step counts assignment steps.
            records: dict[int, S1Record] = agent.__dict__.get("s1_records", {})
            lines = []
            for i in sorted(records):
                rec = records[i]
                if i <= d.started_step or not rec.proposed:
                    continue
                labels = {m["id"]: m["label"] for m in rec.menu}
                acts = ", ".join(
                    f"{a.name}({labels.get(a.params.get('index'), a.params.get('index', ''))})"
                    for a in rec.proposed
                )
                lines.append(f"assignment step {len(lines) + 1}: {acts}")
            if self.secrets is not None:
                red = self.secrets.redactor()
                lines = [red(line) for line in lines]
            return StepContext(
                task=agent.task,
                requirements=self.requirements,
                recent_actions=tuple(lines[-self.recent_window :]),
                step=d.steps_taken + 1,
                secrets_names=self.secrets.names() if self.secrets is not None else (),
                subgoal=d.goal,
                allowed_operations=d.allowed_operations,
                known_values=d.known_values,
                stop_condition=d.stop_condition,
            )
        lines = [
            h.model_output.memory for h in agent.history.history if h.model_output and h.model_output.memory
        ]
        if self.secrets is not None:
            red = self.secrets.redactor()
            lines = [red(line) for line in lines]
        return StepContext(
            task=agent.task,
            requirements=self.requirements,
            recent_actions=tuple(lines[-self.recent_window :]),
            step=agent.state.n_steps,
            secrets_names=self.secrets.names() if self.secrets is not None else (),
        )

    async def decide(self, agent: DualProcessAgent, state: BrowserStateSummary) -> Any | None:
        """One S1 step. Inside a delegation every handback closes the assignment: whatever path
        returned None (arbiter, verifier, text, secrets, bridge, freshness, policy error) the
        assignment ends with a status derived from the step's reason, so System 1 never resumes an
        assignment System 2 acted in."""
        delegation: Delegation | None = getattr(agent, "delegation", None)
        out = await self._decide(agent, state)
        if out is None and delegation is not None and getattr(agent, "delegation", None) is delegation:
            rec = agent.__dict__.get("s1_records", {}).get(agent.state.n_steps)
            reason = (
                rec.verdict.reason
                if rec is not None and rec.verdict is not None
                else (rec.error if rec is not None else None)
            ) or "handback"
            self._end_delegation(
                agent, delegation, _handback_status(reason), reason, getattr(state, "url", "") or ""
            )
        return out

    async def _decide(self, agent: DualProcessAgent, state: BrowserStateSummary) -> Any | None:
        step = agent.state.n_steps
        records: dict[int, S1Record] = agent.__dict__.setdefault("s1_records", {})
        raw_url = getattr(state, "url", "") or ""
        red_url = self.secrets.redactor()(raw_url) if self.secrets is not None else raw_url
        rec = S1Record(step=step, decision=None, verdict=None, url=red_url)
        records[step] = rec

        delegation: Delegation | None = getattr(agent, "delegation", None)
        if self.only_when_delegated and delegation is None:
            rec.routing_shadow = {
                "rule": "prev_s2_same_url",
                "baseline_eligible": False,
                "baseline_skip_reason": "idle: no delegation",
                "would_skip": False,
                "counterfactual_available": False,
                "answer_expected_would_skip": False,
            }
            rec.routing, _ = evaluate_routing(
                records,
                step,
                red_url,
                policy=self.routing,
                prev_gate_hit=_prev_gate_hit(agent, step - 1),
                baseline_eligible=False,
                baseline_skip="idle: no delegation",
            )
            rec.verdict = Verdict("escalate", "idle: no delegation from System 2 (no menu call)")
            return None
        if delegation is not None and delegation.steps_taken >= delegation.budget:
            self._end_delegation(
                agent,
                delegation,
                "budget_exhausted",
                f"{delegation.budget} step budget used",
                raw_url,
            )
            rec.verdict = Verdict("escalate", "delegation ended: budget_exhausted")
            return None

        skip = (
            None
            if delegation is not None
            else self._s2_control_reason(agent, records, step, raw_url)
        )
        baseline_eligible = delegation is None and not self.only_when_delegated
        prev_gate = _prev_gate_hit(agent, step - 1)
        prev_failed = _prev_s2_failed(agent, step - 1)
        shadow = shadow_prev_s2_same_url(records, step, red_url, prev_gate_hit=prev_gate)
        answer_expected = bool(getattr(self.verifier, "answer_expected", False))
        would_skip_shadow = bool(shadow["would_skip"]) and baseline_eligible and skip is None
        rec.routing_shadow = {
            "rule": "prev_s2_same_url",
            "baseline_eligible": baseline_eligible,
            "baseline_skip_reason": skip,
            "would_skip": would_skip_shadow,
            "prev_step_present": shadow["prev_step_present"],
            "prev_reason": shadow["prev_reason"],
            "same_url": shadow["same_url"],
            "protected_prev": shadow["protected_prev"],
            "protect_reason": shadow["protect_reason"],
            "counterfactual_available": baseline_eligible and skip is None,
            "answer_expected_would_skip": (
                answer_expected
                and baseline_eligible
                and skip is None
                and (not shadow["protected_prev"])
                and (not would_skip_shadow)
            ),
        }
        rec.routing, route_skip = evaluate_routing(
            records,
            step,
            red_url,
            policy=self.routing,
            prev_gate_hit=prev_gate,
            prev_s2_failed=prev_failed,
            baseline_eligible=baseline_eligible,
            baseline_skip=skip,
        )
        if skip is not None:
            rec.verdict = Verdict("escalate", skip)
            log.info("step %s: %s", step, skip)
            return None
        if route_skip is not None:
            rec.verdict = Verdict("escalate", route_skip)
            log.info("step %s: %s", step, route_skip)
            return None

        t0 = time.perf_counter()
        menu = build_menu(state)
        live_url = menu.url
        if self.secrets is not None:
            # Nothing model-facing may carry a secret value, however it got onto the page.
            menu = redact_menu(menu, self.secrets.redactor())
        rec.menu_ms = (time.perf_counter() - t0) * 1000
        rec.menu_omitted = dict(menu.omitted)
        rec.menu = tuple(
            {
                "id": c.id,
                "label": c.label[:120],
                "role": c.role,
                "section": (c.section or None),
                "value": (c.value[:80] if c.value else None),
                "input_type": c.input_type,
                "href": (c.href[:160] if c.href else None),
                "offscreen": c.offscreen,
            }
            for c in menu.candidates
        )
        self.last_menu = menu
        ctx = self._context(agent)

        try:
            decision = await self.policy.decide(menu, ctx)
            if decision.two_stage and decision.pending_group:
                # The second stage refines the target only; the first stage's operation confidence and
                # situation nouls (destructive, stuck, needs_reasoning, goal_done) must survive it. The
                # previous code replaced the whole decision, so a 0.20-confidence, destructive=0.99 step
                # reached the arbiter as confidence 1.0 with no signals (audit, 2026-09-22).
                second = await self.policy.decide_target(
                    menu, ctx, decision.operation, decision.pending_group
                )
                decision = dataclasses.replace(
                    decision,
                    target=second.target,
                    target_confidence=second.target_confidence,
                    target_probabilities=second.target_probabilities,
                    alternates=second.alternates,
                    two_stage=False,
                    pending_group=(),
                    request_tokens=(decision.request_tokens or 0) + (second.request_tokens or 0),
                    latency_ms=decision.latency_ms + second.latency_ms,
                    raw=second.raw,
                )
        except PolicyError as exc:
            rec.error = f"policy: {exc}"
            rec.verdict = Verdict("escalate", f"policy error: {exc}")
            log.warning("step %s: %s; escalating", step, rec.error)
            if delegation is not None:
                self._end_delegation(agent, delegation, "error", str(exc)[:120], menu.url)
            return None
        rec.jev_ms = decision.latency_ms
        rec.decision = decision
        if delegation is not None:
            delegation.jev_calls += 1

        done_text: str | None = None
        if delegation is not None and await self._delegated_step(
            agent, delegation, decision, menu, rec, step
        ):
            return None
        if (
            delegation is None
            and decision.operation == "done"
            and self.verifier is not None
            and getattr(self.verifier, "answer_expected", False)
        ):
            # S1 cannot compose an answer, so its done on an answer task is refused every time; skip the
            # verification call (14 of 77 S1 vetoes on the post-ledger live run were exactly this).
            rec.verdict = Verdict("escalate", "done without an answer on an answer task; not verified")
            log.info("step %s: done vetoed without a call, %s", step, rec.verdict.reason)
            return None
        if delegation is None and decision.operation == "done" and self.verifier is not None:
            band, reason = await self.verifier.judge_done(agent, menu)
            last = getattr(self.verifier, "last", None)
            rec.verify = (
                last.to_trace()
                if last is not None and hasattr(last, "to_trace")
                else {"band": band, "reason": reason}
            )
            if band != "accept":
                rec.verdict = Verdict("escalate", f"verification {band}: {reason}")
                log.info("step %s: done vetoed, %s", step, rec.verdict.reason)
                return None
            done_text = getattr(last, "supported_answer", None) or None
            verdict = Verdict("act", f"verification accept: {reason}")
        else:
            verdict = self.arbiter.judge(decision, menu, ctx, agent)
        if verdict.kind == "retry_alternate" and decision.alternates:
            decision = dataclasses.replace(
                decision, target=decision.alternates[0], alternates=decision.alternates[1:]
            )
            rec.decision = decision
            verdict = Verdict("act", f"retry_alternate: {verdict.reason}")
        rec.verdict = verdict
        if verdict.kind in ("escalate", "confirm"):
            log.info("step %s: %s (%s)", step, verdict.kind, verdict.reason)
            if delegation is not None:
                # Explicit ownership: while a delegation is active only S1 acts; anything S1 cannot resolve
                # ends the assignment with that status and hands control back with a reason. System 2 never
                # acts inside someone else's assignment.
                head = verdict.reason.split(":", 1)[0].strip()
                delegation.escalations += 1
                status = head if verdict.kind != "confirm" else "paused_before_action"
                try:
                    await self._diagnose_handback(delegation, status, menu, rec)
                finally:  # a cancelled diagnosis must not leave an escalated assignment open
                    self._end_delegation(agent, delegation, status, verdict.reason, menu.url)
            return None

        text = None
        if decision.operation in ("type", "select") and decision.target is not None:
            target = menu.candidate(decision.target)
            if target is not None:
                text = _known_value_for(target, delegation.known_values) if delegation is not None else None
                if text is not None and (getattr(target, "value", None) or "") == text:
                    # the field already holds this value: typing it again is the loop that ended seven
                    # sign-in assignments as stuck (Q9c); hand the assignment back instead
                    rec.verdict = Verdict(
                        "escalate", f"known value already in field {decision.target}; nothing left to type"
                    )
                    self._end_delegation(agent, delegation, "not_reached", rec.verdict.reason, menu.url)
                    return None
                if text is None and delegation is not None:
                    # inside an assignment the driver owns the values: known_values first, then a quoted
                    # literal in the assignment text itself (the driver's own spec, e.g. Search for
                    # "Python (programming language)"), never a literal from the whole task (that typed a
                    # product name into Username twice on 2026-09-22)
                    from jevdual.text import literal_from_task

                    text = literal_from_task(delegation.goal, target)
                    if text is None:
                        rec.verdict = Verdict(
                            "escalate",
                            f"no known value for field {decision.target} ({target.label[:40]!r}); the assignment needs known_values",
                        )
                        return None
                if text is None:
                    text = self.text_source(agent.task, target, menu)
                if inspect.isawaitable(text):
                    text = await text
            if text is None:
                rec.verdict = Verdict("escalate", f"{decision.operation} needs composed text")
                return None
            if isinstance(text, str) and text.startswith("<secret>") and self.secrets is not None:
                name = text[len("<secret>") : text.index("</secret>")] if "</secret>" in text else ""
                if not name or not self.secrets.allowed_for(live_url, name):
                    rec.verdict = Verdict("escalate", f"secret {name!r} is not allowed on {live_url}")
                    log.warning("step %s: refusing to type secret %r on %s", step, name, live_url)
                    return None

        try:
            bridged: Bridged = Bridge(agent.ActionModel, agent.AgentOutput).build(
                decision, menu, step=step, text=text, done_text=done_text
            )
            assert_fresh(agent, state, menu, decision)
        except BridgeError as exc:
            rec.error = f"bridge/{exc.reason}: {exc}"
            rec.verdict = Verdict("escalate", rec.error)
            log.warning("step %s: %s; escalating", step, rec.error)
            return None
        rec.proposed = bridged.proposed
        if delegation is not None:
            delegation.steps_taken += 1
        return bridged.output
