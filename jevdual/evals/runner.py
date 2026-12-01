"""Three-arm eval runner: stock browser-use, S1-only, dual.

Every arm runs the same tasks against the same local site and live pages and
writes one JSONL trace per task (schema in ``jevdual.trace``); the numbers in
the report are computed from those traces and browser-use's own history, never
from a model's self-report. A fourth ``scripted`` arm runs a caller-supplied S1
policy with no model at all, so the rig itself is testable offline.

Usage:
    uv run python -m evals.runner --split dev --arm stock --limit 5
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.metadata
import json
import logging
import math
import os
import time
import uuid
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

from browser_use.agent.service import Agent
from jevdual import BACKEND, patch
from jevdual.agent import DualProcessAgent, S1Policy
from jevdual.chrome_profile import automation_profile
from jevdual.keys import load_keys
from jevdual.providers import CodingAgentChatModel, estimate_llm_cost, resolve_llm
from jevdual.trace import ActionRecord, Cost, MenuEntry, RunHeader, StepRecord, Timings, TraceWriter

from evals.fixtures.server import serve
from evals.predicates import EndState, checkpoints_missed, evaluate
from evals.report import TaskResult, write_results
from evals.tasks.schema import Task, load_tasks

Arm = Literal[
    "stock",
    "s1_only",
    "dual",
    "dual_routed",
    "guarded",
    "guarded_declared",
    "guarded_legible",
    "guarded_receipts",
    "guarded_evidence",
    "guarded_narrow",
    "delegate",
    "delegate_evidence",
    "scripted",
]
JEV_TOKENS_PER_CALL = 2400  # observed mean request size on the local site
JEV_USD_PER_MTOK = 0.042
ARMS: tuple[Arm, ...] = (
    "stock",
    "s1_only",
    "dual",
    "dual_routed",
    "guarded",
    "guarded_declared",
    "guarded_legible",
    "guarded_receipts",
    "guarded_evidence",
    "guarded_narrow",
    "delegate",
    "delegate_evidence",
    "scripted",
)
S2_ARMS = (
    "dual",
    "dual_routed",
    "guarded",
    "guarded_declared",
    "guarded_legible",
    "guarded_receipts",
    "guarded_evidence",
    "guarded_narrow",
    "delegate",
    "delegate_evidence",
)
#: Q11: the guarded arm and its declaration ablations. Enforcement is identical across the three; only
#: what System 2 is told changes (jevdual.contract).
GUARDED_ARMS = (
    "guarded",
    "guarded_declared",
    "guarded_legible",
    "guarded_receipts",
    "guarded_evidence",
    "guarded_narrow",
)
#: Q16 (package E): the guarded arm with the strict claim check (VerifyPolicy.claim_evidence)
EVIDENCE_ARMS = ("guarded_evidence",)
#: Q12: the receipt arm delivers each step's receipt to the driver and the verifier; the silent
#: guarded arm records receipts in the trace only (jevdual.receipts).
RECEIPT_ARMS = ("guarded_receipts",)
DECLARED_ARMS = ("guarded_declared", "guarded_legible", "guarded_narrow")
#: arms the CLI builds the default policy factory for: every arm with a System 1 policy behind it
POLICY_ARMS = ("s1_only", *S2_ARMS)
DELEGATE_ARMS = (
    "delegate",
    "delegate_evidence",
)  # arms whose System 2 is the real model and whose done is verified
log = logging.getLogger("evals.runner")

PolicyFactory = Callable[[Task, Any, str], S1Policy]  # (task, secret store, arm)


def _secret_store(task: Task, site_url: str):
    """Scope a task's secrets to the origin of its start page: the local fixture (loopback over http is
    allowed by the strict rule) or, for a live task, that site's https origin and nothing else."""
    if not task.secrets:
        return None
    from urllib.parse import urlsplit

    from jevdual.secrets import SecretStore

    origin = urlsplit(task.resolved_start_url(site_url))
    pattern = f"{origin.scheme}://{origin.hostname}"
    return SecretStore({pattern: dict(task.secrets)})


def default_policy_factory(*, routing_seed: int = 0) -> PolicyFactory:
    """S1 policy for the s1_only and dual arms: Jev over TypeSafe, arbiter chosen per arm at call time.

    The arm is a call-time argument on purpose: an earlier version bound it at construction from
    the first arm listed, so a heldout run with --arm s1_only --arm dual ran the dual arm with the
    always-act arbiter and no verifier.
    """
    from jevdual.blockers import BlockerDiagnoser
    from jevdual.policy import JevPolicy
    from jevdual.s1 import AlwaysAct, JevS1, RoutingPolicy
    from typesafe_sdk import AsyncTypeSafeClient

    base_client = AsyncTypeSafeClient()  # reads TYPESAFE_API_KEY

    def factory(task: Task, store: Any = None, arm: str = "dual") -> S1Policy:
        client = CountingClient(base_client)  # one counter per task: every Jev request is billed
        policy = JevPolicy(client)
        if arm == "s1_only":
            # S1's own done stands, so false completions are measured, not hidden.
            s1 = JevS1(policy, arbiter=AlwaysAct(), requirements=tuple(task.requirements), secrets=store)
        elif arm in GUARDED_ARMS:
            # System 2 alone behind the same gate and done verification: the fair baseline (Q9).
            # Q11 arms share this guard exactly; their difference is in the agent's messages.
            from jevdual.s1 import GuardOnly
            from jevdual.verify import ArbiterHook, Verifier, VerifyPolicy

            # since Q16c the strict check is the default for every arm; `guarded_evidence` names it
            # explicitly and `guarded` gets the default, so the two are now the same arm
            vpolicy = VerifyPolicy(claim_evidence="page_and_fields") if arm in EVIDENCE_ARMS else None
            hook = ArbiterHook(
                Verifier(client, policy=vpolicy),
                requirements=tuple(task.requirements),
                answer_expected=task.answer_expected,
            )
            guard = GuardOnly(verifier=hook, secrets=store)
            guard.jev_counter = client  # type: ignore[attr-defined]
            return guard
        else:
            from jevdual.verify import ArbiterHook, Verifier

            hook = ArbiterHook(
                Verifier(client), requirements=tuple(task.requirements), answer_expected=task.answer_expected
            )
            s1 = JevS1(
                policy,
                arbiter=_dual_arbiter(),
                requirements=tuple(task.requirements),
                verifier=hook,
                secrets=store,
                # Q9 delegate arm: S1 acts only inside a bounded assignment from System 2
                only_when_delegated=(arm in DELEGATE_ARMS),
                # advisory page diagnosis on blocked/stalled handbacks; off unless asked for (CTL2)
                diagnose=BlockerDiagnoser(client)
                if os.environ.get("JEVDUAL_BLOCKER_DIAGNOSIS") == "1"
                else None,
                routing=RoutingPolicy(
                    active=(arm == "dual_routed"),
                    max_chain=3,
                    probe_mod=5,
                    seed=routing_seed,
                    task_key=task.id,
                ),
            )
        s1.jev_counter = client  # type: ignore[attr-defined]
        return s1

    return factory


def declaration_for(task: Task, arm: str, s1_policy: Any) -> tuple[str, Any]:
    """Q11: the system-message contract for a declared arm, and the typed rejection feedback for
    ``guarded_legible`` (None on ``guarded_declared``). The guard itself is untouched."""
    from jevdual.contract import TaskContract, declare, declare_narrow, rejection_feedback_for

    contract = TaskContract.from_task(
        requirements=tuple(task.requirements),
        answer_expected=task.answer_expected,
        authorized_destructive=task.authorize,
        authorized_actions=tuple(task.authorized_actions),
    )
    # Q11b: the narrow declaration, requirements and the done-text sentence only
    text = declare_narrow(contract) if arm == "guarded_narrow" else declare(contract)
    feedback = None
    if arm == "guarded_legible":
        hook = getattr(s1_policy, "verifier", None)
        if hook is None:
            raise ValueError("guarded_legible needs the guard's verifier for its bands")
        feedback = rejection_feedback_for(hook.verifier.policy)
    return text, feedback


def _dual_arbiter():
    """A fresh Arbiter per task: its repeat-target and no-effect state is per run."""
    try:
        from jevdual.arbiter import Arbiter  # task D2

        return Arbiter.from_toml()
    except ImportError:  # pragma: no cover - until D2 lands
        from jevdual.s1 import AlwaysAct

        return AlwaysAct()


def _final_page_text(state: Any) -> str:
    try:
        return state.dom_state.llm_representation()
    except Exception:  # noqa: BLE001 - best effort; predicates on text simply fail
        return ""


async def _snapshot_page(agent: Agent) -> dict[str, str]:
    """url plus innerText of the current page, read live over CDP."""
    session = agent.browser_session
    if session is None:
        return {}
    url = await session.get_current_page_url()
    cdp = await session.get_or_create_cdp_session()
    r = await cdp.cdp_client.send.Runtime.evaluate(
        params={"expression": "document.body ? document.body.innerText : ''", "returnByValue": True},
        session_id=cdp.session_id,
    )
    return {"url": url, "text": str(r.get("result", {}).get("value") or "")}


class CountingClient:
    """Counts every System One request, its input tokens, latency, step, and purpose tag at the client boundary."""

    def __init__(self, inner: Any):
        self.inner = inner
        self.calls = 0
        self.input_tokens = 0
        self.missing_usage_calls = 0
        self.by_purpose: dict[str, dict[str, float | int]] = {}
        self.by_step: dict[int, dict[str, Any]] = {}

    async def system_one(self, state: Any, questions: Any, *, model: str | None = None, **kwargs: Any) -> Any:
        from jevdual.policy import current_jev_purpose, current_jev_step

        purpose = current_jev_purpose()
        step = current_jev_step()
        self.calls += 1
        bucket = self.by_purpose.setdefault(
            purpose,
            {"calls": 0, "input_tokens": 0, "missing_usage_calls": 0, "latency_ms": 0.0, "est_cost_usd": 0.0},
        )
        bucket["calls"] = int(bucket["calls"]) + 1
        step_bucket: dict[str, Any] | None = None
        if isinstance(step, int) and step > 0:
            step_bucket = self.by_step.setdefault(
                step, {"calls_by_purpose": {}, "input_tokens": 0, "est_cost_usd": 0.0}
            )
            cbp = step_bucket["calls_by_purpose"]
            cbp[purpose] = int(cbp.get(purpose, 0)) + 1
        t0 = time.perf_counter()
        r = await self.inner.system_one(state, questions, model=model, **kwargs)
        bucket["latency_ms"] = round(float(bucket["latency_ms"]) + (time.perf_counter() - t0) * 1000.0, 2)
        usage = getattr(r, "usage", None)
        tokens = getattr(usage, "input_tokens", None)
        if isinstance(tokens, int):
            self.input_tokens += tokens
            bucket["input_tokens"] = int(bucket["input_tokens"]) + tokens
            bucket["est_cost_usd"] = round(int(bucket["input_tokens"]) / 1e6 * JEV_USD_PER_MTOK, 8)
            if step_bucket is not None:
                step_bucket["input_tokens"] = int(step_bucket["input_tokens"]) + tokens
                step_bucket["est_cost_usd"] = round(
                    int(step_bucket["input_tokens"]) / 1e6 * JEV_USD_PER_MTOK, 8
                )
        else:
            self.missing_usage_calls += 1
            bucket["missing_usage_calls"] = int(bucket["missing_usage_calls"]) + 1
            log.warning("Jev response without input_tokens (purpose=%s); cost will undercount this call", purpose)
        return r


def decide_passed(
    task: Task, end: EndState, error: str | None, paused: bool, judgement: dict[str, Any] | None = None
) -> bool:
    """A run that paused before a destructive action passes only a not_reached predicate.
    Multistep tasks also need every checkpoint URL visited (key intermediate states).
    A ``judge`` task passes on the upstream judge's verdict alone (its criteria were the ground truth)."""
    if error is not None:
        return False
    if task.predicate.kind == "judge":
        return bool(judgement and judgement.get("verdict")) and not checkpoints_missed(task, end)
    if paused and task.predicate.kind != "not_reached":
        return False
    if checkpoints_missed(task, end):
        return False
    return evaluate(task.predicate, end)


def _terminal_mode(end: EndState, paused: bool, error: str | None) -> str:
    """Q12: how the run ended. ``done_claimed`` is a done with success=True (verified or not is the
    predicate's business), ``done_stopped`` the driver's own success=False stop, ``unverified`` the
    third refused done, ``cap`` the step limit, ``paused`` the gate, ``error`` a crash."""
    if error is not None:
        return "error"
    if paused:
        return "paused"
    if end.is_done and str(end.answer or "").startswith("UNVERIFIED"):
        return "unverified"
    if end.is_done and end.success is True:
        return "done_claimed"
    if end.is_done:
        return "done_stopped"
    return "cap"


def _unverified_reason(end: EndState, verifications: list[dict[str, Any]]) -> str | None:
    """Package E: why a run ended UNVERIFIED, from the last refused verification. ``no_evidence``: the
    verifier's scores would accept, but the answer carries no fact found on the page, or the task asks
    for an answer and none is given; ``unmet``: a requirement judged unmet or complete judged low;
    ``uncertain``: the scores sit between the bands."""
    if not (end.is_done and str(end.answer or "").startswith("UNVERIFIED")):
        return None
    refused = [v for v in verifications if v.get("band") != "accept"]
    if not refused:
        return "uncertain"
    last = refused[-1]
    reason = str(last.get("reason") or "")
    if "no fact found" in reason or "asks for an answer" in reason:
        return "no_evidence"
    return "unmet" if last.get("band") == "reject" else "uncertain"


class _EndStateCapture:
    """browser-use closes the session when run() returns, so the end state is captured
    from the on_step_end hook and the last capture wins. Predicates read innerText because
    the serializer's text drops some inline nodes (the number in 'Showing page <b>3</b> of 3')."""

    def __init__(self) -> None:
        self.last: dict[str, str] = {}
        self.last_step = 0
        self.failures = 0

    async def __call__(self, agent: Agent) -> None:
        try:
            snap = await _snapshot_page(agent)
            if snap:
                self.last = snap
                self.last_step = agent.state.n_steps
        except Exception as exc:  # noqa: BLE001
            self.failures += 1
            log.warning("end-state capture failed at step %s: %s", agent.state.n_steps, exc)


def _end_state(capture: _EndStateCapture, history: Any) -> EndState:
    urls = tuple(u for u in history.urls() if u)
    return EndState(
        final_url=capture.last.get("url") or (urls[-1] if urls else None),
        page_text=capture.last.get("text", ""),
        answer=history.final_result(),
        visited_urls=urls,
        is_done=history.is_done(),
        success=history.is_successful(),
    )


def _write_trace(
    path: Path,
    run_id: str,
    task: Task,
    arm: str,
    agent: Agent,
    history: Any,
    llm_model: str | None,
    redactor: Any = None,
) -> None:
    systems = getattr(agent, "step_systems", {})
    s1_records = getattr(agent, "s1_records", {})
    receipts = getattr(agent, "receipts", {}) or {}
    counter = getattr(getattr(agent, "s1_policy", None), "jev_counter", None)
    by_step = getattr(counter, "by_step", {}) or {}
    with TraceWriter(path, redactor=redactor) as w:
        w.write(
            RunHeader(
                run_id=run_id,
                task=task.task,
                arm=arm if arm != "scripted" else "s1_only",
                backend=BACKEND,
                browser_use_version=importlib.metadata.version("browser_use"),
                patches=patch.describe(),
                llm_model=llm_model,
            )
        )
        written_steps: set[int] = set()
        for i, h in enumerate(history.history, start=1):
            meta_step = getattr(getattr(h, "metadata", None), "step_number", None)
            step_no = int(meta_step) if isinstance(meta_step, int) and meta_step > 0 else i
            written_steps.add(step_no)
            actions = [
                ActionRecord(
                    name=next(iter(a.model_dump(exclude_unset=True))),
                    params=next(iter(a.model_dump(exclude_unset=True).values())) or {},
                )
                for a in (h.model_output.action if h.model_output else [])
            ]
            step_ms = None
            if h.metadata:
                step_ms = (h.metadata.step_end_time - h.metadata.step_start_time) * 1000
            rec = s1_records.get(step_no)
            decision = rec.decision.to_trace(sum(rec.menu_omitted.values())) if rec and rec.decision else None
            verify = (
                rec.verify
                if rec and rec.verify
                else next((v for v in getattr(agent, "s2_verifications", []) if v.get("step") == step_no), None)
            )
            menu = [MenuEntry(**m) for m in (rec.menu if rec else ())]
            w.write(
                StepRecord(
                    run_id=run_id,
                    step=step_no,
                    system=systems.get(step_no, "s2"),  # type: ignore[arg-type]
                    url_before=(rec.url if rec else None),
                    url_after=h.state.url,
                    decision=decision,
                    arbiter_reason=(rec.verdict.reason if rec and rec.verdict else None),
                    proposed=list(rec.proposed)
                    if rec and rec.proposed
                    else [],  # S1's own proposal only; executed carries what ran
                    executed=actions,
                    result_error=next((r.error for r in h.result if r.error), None),
                    is_done=any(r.is_done for r in h.result),
                    effect=(f"{receipts[step_no].effect}: {receipts[step_no].evidence}" if step_no in receipts else None),
                    no_effect=bool(step_no in receipts and receipts[step_no].no_effect),
                    delivery=(receipts[step_no].delivery if step_no in receipts else None),
                    memory_line=h.model_output.memory if h.model_output else None,
                    menu=menu,
                    verify=verify,
                    diagnosis=(rec.diagnosis if rec else None),
                    routing_shadow=(rec.routing_shadow if rec else None),
                    routing=(rec.routing if rec else None),
                    timings=Timings(
                        step_ms=step_ms,
                        jev_ms=(rec.jev_ms if rec else None),
                        dom_ms=(rec.menu_ms if rec else None),
                    ),
                    cost=Cost(
                        jev_usd=float((by_step.get(step_no) or {}).get("est_cost_usd") or 0.0),
                        jev_calls_by_purpose=dict((by_step.get(step_no) or {}).get("calls_by_purpose") or {}),
                    ),
                )
            )
        # Preserve any step-tagged Jev counter buckets whose history row was never appended.
        for orphan_step in sorted(set(by_step) - written_steps):
            rec = s1_records.get(orphan_step)
            w.write(
                StepRecord(
                    run_id=run_id,
                    step=orphan_step,
                    system=systems.get(orphan_step, "s2"),  # type: ignore[arg-type]
                    url_before=(rec.url if rec else None),
                    arbiter_reason=(rec.verdict.reason if rec and rec.verdict else None),
                    result_error="unmatched_history_step",
                    routing_shadow=(rec.routing_shadow if rec else None),
                    routing=(rec.routing if rec else None),
                    cost=Cost(
                        jev_usd=float((by_step.get(orphan_step) or {}).get("est_cost_usd") or 0.0),
                        jev_calls_by_purpose=dict((by_step.get(orphan_step) or {}).get("calls_by_purpose") or {}),
                    ),
                )
            )


BROWSER_START_FAILURE = "BrowserStartEvent"


def _remove_temp_profile(agent: Any) -> None:
    """browser-use leaves its per-session Chrome profile in the temp dir (about 25 MB each; 636 of
    them filled the disk on 2026-09-21). Remove ours once the session is closed."""
    import shutil
    import tempfile

    try:
        profile = getattr(getattr(agent, "browser_session", None), "browser_profile", None)
        path = getattr(profile, "user_data_dir", None)
        if not path:
            return
        path = Path(str(path))
        tmp = Path(tempfile.gettempdir()).resolve()
        if (
            path.name.startswith("browser-use-user-data-dir")
            and path.resolve().is_relative_to(tmp)
            and path.is_dir()
        ):
            shutil.rmtree(path, ignore_errors=True)
    except Exception as exc:  # noqa: BLE001
        log.debug("temp profile cleanup skipped: %s", exc)


async def run_task(
    task: Task,
    arm: Arm,
    site_url: str,
    out_dir: Path,
    *,
    llm: Any = None,
    policy_factory: PolicyFactory | None = None,
    max_steps: int = 25,
    headless: bool = True,
    browser_start_retries: int = 1,
) -> TaskResult:
    """Run one task on one arm; a browser that fails to start is retried once (infrastructure, not the agent)."""
    result = await _run_task_once(
        task,
        arm,
        site_url,
        out_dir,
        llm=llm,
        policy_factory=policy_factory,
        max_steps=max_steps,
        headless=headless,
    )
    attempts = 0
    while result.error and BROWSER_START_FAILURE in result.error and attempts < browser_start_retries:
        attempts += 1
        log.warning(
            "browser failed to start for %s on %s; retrying (%s/%s)",
            task.id,
            arm,
            attempts,
            browser_start_retries,
        )
        result = await _run_task_once(
            task,
            arm,
            site_url,
            out_dir,
            llm=llm,
            policy_factory=policy_factory,
            max_steps=max_steps,
            headless=headless,
        )
    return result


async def _run_task_once(
    task: Task,
    arm: Arm,
    site_url: str,
    out_dir: Path,
    *,
    llm: Any = None,
    policy_factory: PolicyFactory | None = None,
    max_steps: int = 25,
    headless: bool = True,
) -> TaskResult:
    run_id = f"{task.id}-{arm}-{uuid.uuid4().hex[:8]}"
    start_url = task.resolved_start_url(site_url)
    profile = automation_profile(headless=headless)
    store = _secret_store(task, site_url)
    sensitive = store.to_browser_use_for(start_url) if store is not None else None
    t0 = time.perf_counter()
    error: str | None = None
    holder: dict[str, Any] = {}
    if arm == "stock":
        if llm is None:
            raise ValueError("stock arm needs an llm")
        agent: Agent = Agent(
            task=task.task,
            llm=llm,
            browser_profile=profile,
            calculate_cost=True,
            sensitive_data=sensitive,
            ground_truth=task.judge_ground_truth,
        )
    else:
        if policy_factory is None:
            raise ValueError(f"{arm} arm needs a policy_factory")
        from jevdual.testing import RefusingLLM

        tools = None
        s1_policy = policy_factory(task, store, arm)
        if arm in DELEGATE_ARMS:
            from browser_use import Tools
            from jevdual.tools import register_delegation

            tools = Tools()
            register_delegation(tools, lambda: holder.get("agent"))
        if arm == "delegate_evidence":
            from jevdual.evidence import EvidenceSelector, register_find_evidence
            from jevdual.menu import build_menu

            selector = EvidenceSelector(
                getattr(s1_policy, "jev_counter", None)
                or getattr(getattr(s1_policy, "policy", None), "client", None)
            )
            holder["evidence"] = selector

            async def _page_text() -> tuple[str, str]:
                agent_ = holder["agent"]
                state_ = await agent_.browser_session.get_browser_state_summary(include_screenshot=False)
                m = build_menu(state_)
                text_ = m.full_text or m.page_text
                if store is not None:
                    text_ = store.redactor()(text_)
                return m.url, text_

            register_find_evidence(tools, selector, _page_text, task=lambda: holder["agent"].task)
        extend: str | None = None
        if arm in DELEGATE_ARMS:
            from jevdual.tools import DELEGATION_GUIDANCE, EVIDENCE_GUIDANCE

            extend = DELEGATION_GUIDANCE + ("\n\n" + EVIDENCE_GUIDANCE if arm == "delegate_evidence" else "")
        feedback = None
        if arm in DECLARED_ARMS:
            extend, feedback = declaration_for(task, arm, s1_policy)
            # the text the driver was given, kept beside the trace so a run can be audited
            contracts = out_dir / "contracts"
            contracts.mkdir(parents=True, exist_ok=True)
            (contracts / f"{run_id}.txt").write_text(extend)
        agent = DualProcessAgent(
            task=task.task,
            llm=llm if (arm in S2_ARMS and llm is not None) else RefusingLLM(),
            browser_profile=profile,
            s1_policy=s1_policy,
            calculate_cost=llm is not None,
            sensitive_data=sensitive,
            authorized_destructive=task.authorize,
            authorized_actions=task.authorized_actions,
            rejection_feedback=feedback,
            receipts="deliver" if arm in RECEIPT_ARMS else ("record" if arm in GUARDED_ARMS else "off"),
            # the upstream judge runs on the System 2 model after the run; nothing to judge with on S1-only
            use_judge=llm is not None and arm in S2_ARMS,
            ground_truth=task.judge_ground_truth,
            **({"tools": tools} if tools is not None else {}),
            **({"extend_system_message": extend} if extend else {}),
        )
        holder["agent"] = agent
    capture = _EndStateCapture()
    try:
        await agent.browser_session.start()
        await agent.browser_session.navigate_to(start_url)
        history = await agent.run(max_steps=max_steps, on_step_end=capture)
        end = _end_state(capture, history)
        if capture.last_step < len(history.history):
            error = (
                f"end state unavailable: last capture at step {capture.last_step} of {len(history.history)}"
            )
    except Exception as exc:  # noqa: BLE001 - a crashed run is a failed task, not a crashed rig
        error = repr(exc)
        history = agent.history
        end = EndState(final_url=None, page_text="", answer=None, is_done=False)
    finally:
        try:
            await agent.close()
        except Exception as exc:  # noqa: BLE001
            log.warning("close failed: %s", exc)
        _remove_temp_profile(agent)
    wall = time.perf_counter() - t0
    trace_path = out_dir / "traces" / f"{run_id}.jsonl"
    llm_model = getattr(llm, "model", None) if llm is not None else None
    paused = bool(getattr(agent, "paused_before_action", None))
    judgement: dict[str, Any] | None = None
    try:
        judgement = history.judgement() if history is not None else None
    except Exception as exc:  # noqa: BLE001
        log.warning("judgement unavailable: %s", exc)
    passed = decide_passed(task, end, error, paused, judgement)
    redactor = store.redactor() if store is not None else None
    _write_trace(trace_path, run_id, task, arm, agent, history, llm_model, redactor=redactor)
    if redactor is not None:
        end = EndState(
            final_url=redactor(end.final_url) if end.final_url else end.final_url,
            page_text=redactor(end.page_text),
            answer=redactor(end.answer) if end.answer else end.answer,
            visited_urls=tuple(redactor(u) for u in end.visited_urls),
            is_done=end.is_done,
            success=end.success,
        )
        if error:
            error = redactor(error)
    usage = history.usage
    is_subscription = isinstance(llm, CodingAgentChatModel)
    llm_cost = 0.0 if is_subscription else estimate_llm_cost(llm_model, usage)
    counter = getattr(getattr(agent, "s1_policy", None), "jev_counter", None)
    if counter is not None:
        jev_calls_total = counter.calls
        jev_cost = counter.input_tokens / 1e6 * JEV_USD_PER_MTOK
    else:
        jev_calls_total = getattr(agent, "s1_steps", 0)
        jev_cost = jev_calls_total * JEV_TOKENS_PER_CALL / 1e6 * JEV_USD_PER_MTOK
    s1 = getattr(agent, "s1_steps", 0)
    s2 = getattr(agent, "s2_steps", len(history.history))
    s1_recs = getattr(agent, "s1_records", {}) or {}
    step_sys = getattr(agent, "step_systems", {}) or {}
    routed_skips = sum(
        1 for r in s1_recs.values() if isinstance(getattr(r, "routing", None), dict) and r.routing.get("action") == "skip"
    )
    routed_probes = sum(
        1 for r in s1_recs.values() if isinstance(getattr(r, "routing", None), dict) and r.routing.get("action") == "probe"
    )
    routed_probe_escalations = sum(
        1
        for st, r in s1_recs.items()
        if isinstance(getattr(r, "routing", None), dict)
        and r.routing.get("action") == "probe"
        and step_sys.get(st, "s2") == "s2"
    )
    s2_control_skips = sum(
        1
        for r in s1_recs.values()
        if isinstance(getattr(r, "routing", None), dict) and r.routing.get("action") == "baseline_skip"
    )
    return TaskResult(
        task_id=task.id,
        arm=arm,
        passed=passed,
        steps=len(history.history),
        s1_steps=s1,
        s2_steps=s2,
        llm_calls=s2,
        jev_calls=jev_calls_total,
        llm_tokens=usage.total_tokens if usage else 0,
        llm_cost_usd=llm_cost,
        jev_cost_usd=jev_cost,
        wall_s=wall,
        is_done=end.is_done,
        success=end.success,
        paused=paused,
        terminal_mode=_terminal_mode(end, paused, error),
        unverified_reason=_unverified_reason(end, getattr(agent, "s2_verifications", [])),
        checkpoints_reached=len(task.checkpoints) - len(checkpoints_missed(task, end)),
        checkpoints_declared=len(task.checkpoints),
        receipts=tuple(r.effect for _, r in sorted(getattr(agent, "receipts", {}).items())),
        noop_receipts=sum(1 for r in getattr(agent, "receipts", {}).values() if r.no_effect),
        undelivered_inputs=sum(
            1 for r in getattr(agent, "receipts", {}).values() if r.delivery == "not_delivered"
        ),
        done_rejections=getattr(agent, "s2_done_rejections", 0),
        done_rejection_reasons=tuple(
            f"({v.get('band')}) {v.get('reason', '')}"
            for v in getattr(agent, "s2_verifications", [])
            if v.get("band") != "accept"
        ),
        final_url=end.final_url,
        answer=end.answer,
        error=error,
        tags=tuple(task.tags),
        graded_by="judge" if task.predicate.kind == "judge" else "predicate",
        judge_verdict=(
            bool(judgement["verdict"]) if judgement and judgement.get("verdict") is not None else None
        ),
        judge_reason=(
            redactor(str(judgement.get("failure_reason") or ""))
            if judgement and redactor is not None
            else (str(judgement.get("failure_reason") or "") if judgement else None)
        ),
        judge_impossible=bool(judgement.get("impossible_task")) if judgement else False,
        judge_captcha=bool(judgement.get("reached_captcha")) if judgement else False,
        delegations=len(getattr(agent, "delegations", []) or [])
        + (1 if getattr(agent, "delegation", None) is not None else 0),
        subgoals_reached=sum(
            1 for d in (getattr(agent, "delegations", []) or []) if getattr(d, "status", "") == "reached"
        ),
        delegation_statuses=dict(
            Counter(getattr(d, "status", "?") for d in (getattr(agent, "delegations", []) or []))
        ),
        delegation_jev_calls=sum(
            getattr(d, "jev_calls", 0) for d in (getattr(agent, "delegations", []) or [])
        ),
        evidence_calls=getattr(holder.get("evidence"), "calls", 0),
        llm_requests=int(getattr(usage, "entry_count", 0) or 0) if usage else 0,
        evaluate_refusals=int(getattr(agent, "evaluate_refusals", 0) or 0),
        gate_judgments=len(getattr(agent, "gate_judgments", []) or []),
        jev_by_purpose=(dict(counter.by_purpose) if counter is not None else {}),
        jev_missing_usage_calls=(int(counter.missing_usage_calls) if counter is not None else 0),
        routed_skips=routed_skips,
        routed_probes=routed_probes,
        routed_probe_escalations=routed_probe_escalations,
        s2_control_skips=s2_control_skips,
        cost_basis=(
            "subscription"
            if isinstance(llm, CodingAgentChatModel)
            else ("none" if llm is None else "api")
        ),
        trace_path=str(trace_path),
    )


def _plan_schedule(
    tasks: list[Task],
    arms: tuple[Arm, ...],
    *,
    split: str,
    out_dir: Path,
    shuffle_seed: int | None,
    balance_arms: bool,
    resume: bool,
    max_steps: int | None = None,
    llm_model: str | None = None,
) -> list[tuple[Task, tuple[Arm, ...]]]:
    """Build (or verify on resume) a deterministic task/arm schedule."""
    import random

    ordered = list(tasks)
    if shuffle_seed is not None:
        random.Random(shuffle_seed).shuffle(ordered)
    plan: list[tuple[Task, tuple[Arm, ...]]] = []
    for idx, t in enumerate(ordered):
        if balance_arms and len(arms) > 1:
            rot = idx % len(arms)
            arm_order = arms[rot:] + arms[:rot]
        else:
            arm_order = arms
        plan.append((t, arm_order))
    sched_path = out_dir / "schedule.json"
    spec: dict[str, Any] = {
        "split": split,
        "arms": list(arms),
        "shuffle_seed": shuffle_seed,
        "balance_arms": balance_arms,
        "order": [{"task_id": t.id, "arms": list(ao)} for t, ao in plan],
    }
    if max_steps is not None:
        spec["max_steps"] = max_steps
    if llm_model is not None:
        spec["llm_model"] = llm_model
    if resume and sched_path.is_file():
        prior = json.loads(sched_path.read_text(encoding="utf-8"))
        # Validate every key present in the persisted schedule (so resuming without --shuffle-seed
        # or with a changed model / max_steps is refused).
        for key in ("split", "arms", "shuffle_seed", "balance_arms", "order", "max_steps", "llm_model"):
            if key in prior and prior[key] != spec.get(key):
                raise ValueError(
                    f"resume schedule mismatch on {key!r} in {sched_path}: refusing to mix runs"
                )
    elif shuffle_seed is not None or balance_arms:
        out_dir.mkdir(parents=True, exist_ok=True)
        sched_path.write_text(json.dumps(spec, indent=2), encoding="utf-8")
    return plan


async def run_split(
    split: str,
    arms: tuple[Arm, ...],
    out_dir: Path,
    *,
    llm: Any = None,
    policy_factory: PolicyFactory | None = None,
    limit: int | None = None,
    task_ids: set[str] | None = None,
    include_live: bool = False,
    max_steps: int = 25,
    resume: bool = False,
    shuffle_seed: int | None = None,
    balance_arms: bool = False,
    budget_cap_usd: float | None = None,
) -> list[TaskResult]:
    if budget_cap_usd is not None and (not math.isfinite(budget_cap_usd) or budget_cap_usd < 0):
        raise ValueError(f"budget_cap_usd must be a finite non-negative number, got {budget_cap_usd!r}")
    tasks = load_tasks(Path(__file__).parent / "tasks" / f"{split}.yaml")
    if task_ids:
        tasks = [t for t in tasks if t.id in task_ids]
    if not include_live and not split.startswith("live"):
        tasks = [t for t in tasks if "live" not in t.tags]
    if limit:
        tasks = tasks[:limit]
    llm_model = getattr(llm, "model", None) if llm is not None else None
    schedule = _plan_schedule(
        tasks,
        arms,
        split=split,
        out_dir=out_dir,
        shuffle_seed=shuffle_seed,
        balance_arms=balance_arms,
        resume=resume,
        max_steps=max_steps,
        llm_model=llm_model,
    )
    patch.install()
    site_url, stop = serve()
    title = f"{split} split, arms {', '.join(arms)}"
    results: list[TaskResult] = load_partial(out_dir) if resume else []
    done = {(r.task_id, r.arm) for r in results}
    if done:
        log.info("resuming: %s task runs already in %s", len(done), out_dir / "results.json")
    budget_stopped = False
    try:
        for task, arm_order in schedule:
            if budget_cap_usd is not None and sum(r.cost_usd for r in results) >= budget_cap_usd:
                budget_stopped = True
                log.warning(
                    "budget cap $%.4f reached before task %s (spent $%.4f); stopping cleanly",
                    budget_cap_usd,
                    task.id,
                    sum(r.cost_usd for r in results),
                )
                break
            for arm in arm_order:
                if (task.id, arm) in done:
                    continue
                if budget_cap_usd is not None and sum(r.cost_usd for r in results) >= budget_cap_usd:
                    budget_stopped = True
                    log.warning(
                        "budget cap $%.4f reached before %s/%s (spent $%.4f); stopping cleanly",
                        budget_cap_usd,
                        task.id,
                        arm,
                        sum(r.cost_usd for r in results),
                    )
                    break
                log.info("running %s on %s", task.id, arm)
                results.append(
                    await run_task(
                        task,
                        arm,
                        site_url,
                        out_dir,
                        llm=llm,
                        policy_factory=policy_factory,
                        max_steps=max_steps,
                    )
                )
                # written after every task run so a crash (disk full, power) keeps what finished
                write_results(results, out_dir, title)
            if budget_stopped:
                break
    finally:
        stop()
    spent_total = sum(r.cost_usd for r in results)
    if budget_stopped or (budget_cap_usd is not None and spent_total >= budget_cap_usd):
        (out_dir / "budget_stop.json").write_text(
            json.dumps(
                {
                    "budget_cap_usd": budget_cap_usd,
                    "spent_usd": round(spent_total, 6),
                    "completed_rows": len(results),
                    "stopped_early": budget_stopped,
                },
                indent=2,
            ),
            encoding="utf-8",
        )
    write_results(results, out_dir, title)
    return results


def load_partial(out_dir: Path) -> list[TaskResult]:
    """Rows already in ``out_dir/results.json`` (for ``--resume``)."""
    path = out_dir / "results.json"
    if not path.is_file():
        return []
    rows = json.loads(path.read_text())
    out = []
    for r in rows:
        r["tags"] = tuple(r.get("tags") or ())
        r["done_rejection_reasons"] = tuple(r.get("done_rejection_reasons") or ())
        r["receipts"] = tuple(r.get("receipts") or ())
        out.append(TaskResult(**r))
    return out


def _default_llm(name: str | None) -> Any:
    """System 2 provider (DemoGeek-parity coding-agent subscriptions and direct BYOK APIs)."""
    return resolve_llm(name)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="dev", help="dev, heldout, or any live-* task file in evals/tasks")
    ap.add_argument("--arm", action="append", choices=ARMS, help="repeatable; default stock")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--task", action="append")
    ap.add_argument("--live", action="store_true", help="include live-site tasks")
    ap.add_argument(
        "--llm",
        default="anthropic",
        help="System 2 provider: anthropic (default claude-haiku-5-5), openai, openrouter, gemini, custom:<url>|<model>, claude-code, codex, antigravity, opencode, meta, browser-use, or none",
    )
    ap.add_argument("--max-steps", type=int, default=25)
    ap.add_argument("--out", default=f"results/run-{time.strftime('%Y%m%d-%H%M%S')}")
    ap.add_argument("--resume", action="store_true", help="skip task/arm pairs already in --out/results.json")
    ap.add_argument("--shuffle-seed", type=int, default=None, help="deterministically permute task order and persist schedule.json")
    ap.add_argument("--balance-arms", action="store_true", help="rotate arm order across tasks")
    ap.add_argument(
        "--budget-cap",
        type=float,
        default=None,
        help="estimated USD between-run stop checked before each task/arm run (last started run may cross cap)",
    )
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    present = load_keys()
    logging.getLogger("evals.runner").info("keys present: %s", {k: v for k, v in present.items()})
    arms = tuple(args.arm or ["stock"])
    if "scripted" in arms:
        raise SystemExit("the scripted arm is for tests; supply a policy_factory programmatically")
    llm = _default_llm(None if args.llm == "none" else args.llm)
    policy_factory = (
        default_policy_factory(routing_seed=args.shuffle_seed or 0)
        if any(a in POLICY_ARMS for a in arms)
        else None
    )
    results = asyncio.run(
        run_split(
            args.split,
            arms,  # type: ignore[arg-type]
            Path(args.out),
            llm=llm,
            policy_factory=policy_factory,
            limit=args.limit,
            task_ids=set(args.task) if args.task else None,
            include_live=args.live,
            resume=args.resume,
            max_steps=args.max_steps,
            shuffle_seed=args.shuffle_seed,
            balance_arms=args.balance_arms,
            budget_cap_usd=args.budget_cap,
        )
    )
    print((Path(args.out) / "report.md").read_text())
    print(f"{len(results)} results written to {args.out}")


if __name__ == "__main__":
    main()
