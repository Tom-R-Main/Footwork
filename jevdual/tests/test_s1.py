import asyncio
import dataclasses
from types import SimpleNamespace

import pytest
from browser_use.agent.views import AgentOutput
from browser_use.tools.service import Tools
from jevdual.policy import Decision, PolicyError
from jevdual.s1 import AlwaysAct, JevS1, Verdict, literal_text_source

from tests.fixtures.replay import replay_state


def _decision(op, target=None, alternates=()):
    return Decision(
        op,
        0.9,
        {op: 0.9},
        target,
        0.8 if target else None,
        {target: 0.8} if target else {},
        tuple(alternates),
        {"goal_done": 0.1, "stuck": 0.0, "destructive": 0.0},
        "jev-1.13.0",
        50,
        12.0,
    )


class FakePolicy:
    def __init__(self, decision):
        self.decision = decision

    async def decide(self, menu, ctx):
        if isinstance(self.decision, Exception):
            raise self.decision
        return self.decision


class FakeAgent:
    def __init__(self, state, task="Open the About page"):
        am = Tools().registry.create_action_model()
        self.ActionModel = am
        self.AgentOutput = AgentOutput.type_with_custom_actions(am)
        self.task = task
        self.state = SimpleNamespace(n_steps=1)
        self.history = SimpleNamespace(history=[])
        self.browser_session = SimpleNamespace(_cached_browser_state_summary=state)


def replace_url(state, url):
    """A copy of a BrowserStateSummary at another URL (pydantic model_copy when available)."""
    try:
        return state.model_copy(update={"url": url})
    except AttributeError:
        import copy

        c = copy.copy(state)
        c.url = url
        return c


def _state_and_link():
    state = replay_state("modal-over-content")
    idx = next(i for i, n in state.dom_state.selector_map.items() if n.tag_name == "a")
    return state, idx


def test_act_path_bridges_click():
    state, idx = _state_and_link()
    agent = FakeAgent(state)
    s1 = JevS1(FakePolicy(_decision("click", idx)))
    out = asyncio.run(s1.decide(agent, state))
    assert out is not None and out.action[0].model_dump(exclude_unset=True) == {"click": {"index": idx}}
    rec = agent.s1_records[1]
    assert rec.verdict.kind == "act" and rec.proposed[0].name == "click" and rec.decision.target == idx


def test_escalate_on_policy_error_and_arbiter():
    state, idx = _state_and_link()
    agent = FakeAgent(state)
    assert asyncio.run(JevS1(FakePolicy(PolicyError("boom"))).decide(agent, state)) is None
    assert agent.s1_records[1].verdict.kind == "escalate"

    class Escalator:
        def judge(self, d, m, c, a):
            return Verdict("escalate", "needs reasoning")

    agent2 = FakeAgent(state)
    assert (
        asyncio.run(JevS1(FakePolicy(_decision("click", idx)), arbiter=Escalator()).decide(agent2, state))
        is None
    )
    assert agent2.s1_records[1].verdict.reason == "needs reasoning"


def test_retry_alternate_uses_next_best():
    state, _ = _state_and_link()
    links = [i for i, n in state.dom_state.selector_map.items() if n.tag_name == "a"]
    if len(links) < 2:
        return

    class Retry:
        def judge(self, d, m, c, a):
            return Verdict("retry_alternate", "low target confidence")

    agent = FakeAgent(state)
    out = asyncio.run(
        JevS1(FakePolicy(_decision("click", links[0], alternates=(links[1],))), arbiter=Retry()).decide(
            agent, state
        )
    )
    assert out.action[0].model_dump(exclude_unset=True) == {"click": {"index": links[1]}}


def test_stale_state_escalates():
    state, idx = _state_and_link()
    agent = FakeAgent(state)
    agent.browser_session._cached_browser_state_summary = object()
    assert asyncio.run(JevS1(FakePolicy(_decision("click", idx))).decide(agent, state)) is None
    assert "stale" in agent.s1_records[1].error


def test_literal_text_source():
    assert literal_text_source('Search for "lantern" now', None, None) == "lantern"
    assert literal_text_source("Search for lanterns", None, None) is None


def test_destructive_gate_replaces_action_for_either_system():
    """The agent-level gate rewrites an index action whose target label is destructive into a failed done."""
    import asyncio
    from types import SimpleNamespace

    from browser_use.agent.views import AgentOutput
    from browser_use.tools.service import Tools
    from jevdual.agent import DualProcessAgent

    from tests.fixtures.replay import replay_state

    state = replay_state("modal-over-content")
    idx, node = next(iter(state.dom_state.selector_map.items()))
    node.ax_node = SimpleNamespace(name="Delete account", role="button")

    class Fake(DualProcessAgent):  # bypass Agent.__init__; only the gate is under test
        def __init__(self):
            am = Tools().registry.create_action_model()
            self.ActionModel = am
            self.AgentOutput = AgentOutput.type_with_custom_actions(am)
            self.state = SimpleNamespace(
                n_steps=3, last_model_output=self.AgentOutput(action=[am(click={"index": idx})])
            )
            self.browser_session = SimpleNamespace(_cached_browser_state_summary=state)
            self.step_systems = {3: "s2"}
            from jevdual.arbiter import ArbiterPolicy

            self.destructive_keywords = ArbiterPolicy.from_toml().destructive_keywords
            self.authorized_destructive = False
            self.paused_before_action = None
            self.s1_policy = None
            self.s2_verifications = []
            self.s2_done_rejections = 0
            self.max_done_rejections = 2
            self.executed = None

        async def _super_execute(self):
            self.executed = [a.model_dump(exclude_unset=True) for a in self.state.last_model_output.action]

    async def go(agent):
        # call the gate, then capture what would have been dispatched
        out = agent.state.last_model_output
        hit = agent._destructive_hit(list(out.action))
        assert hit is not None and hit[1] == "delete"
        import jevdual.agent as mod

        orig = mod.Agent._execute_actions
        mod.Agent._execute_actions = Fake._super_execute
        try:
            await DualProcessAgent._execute_actions(agent)
        finally:
            mod.Agent._execute_actions = orig

    agent = Fake()
    asyncio.run(go(agent))
    assert agent.paused_before_action["system"] == "s2" and agent.paused_before_action["keyword"] == "delete"
    assert (
        agent.executed[0]["done"]["success"] is False
        and "Delete account" in agent.executed[0]["done"]["text"]
    )


def test_redact_menu_scrubs_every_model_facing_string():
    from jevdual.menu import Candidate, Menu
    from jevdual.s1 import redact_menu
    from jevdual.secrets import SecretStore

    red = SecretStore({"password": "hunter2"}).redactor()
    m = Menu(
        url="http://s/account.html?user=ada&password=hunter2",
        title="hunter2 page",
        page_text="you typed hunter2",
        candidates=(Candidate(1, "hunter2", "a", ("click",), href="/x?p=hunter2", value="hunter2"),),
        by_operation={"click": ()},
    )
    r = redact_menu(m, red)
    import json

    assert "hunter2" not in json.dumps(
        {"u": r.url, "t": r.title, "p": r.page_text, "c": [c.to_state() for c in r.candidates]}
    )
    assert r.candidates[0].id == 1


def test_gate_covers_index_less_actions():
    import asyncio
    from types import SimpleNamespace

    from browser_use.tools.service import Tools
    from jevdual.agent import DualProcessAgent
    from jevdual.arbiter import ArbiterPolicy

    am = Tools().registry.create_action_model()
    a = DualProcessAgent.__new__(DualProcessAgent)
    a.destructive_keywords = ArbiterPolicy.from_toml().destructive_keywords
    a.browser_session = SimpleNamespace(_cached_browser_state_summary=None, get_or_create_cdp_session=None)
    assert (
        asyncio.run(
            a._destructive_hit_any([am(evaluate={"code": "document.querySelector('#del').click()"})])
        )[1]
        == "evaluate"
    )
    assert (
        asyncio.run(a._destructive_hit_any([am(navigate={"url": "http://s/delete-confirm.html"})]))[1]
        == "delete"
    )
    assert asyncio.run(a._destructive_hit_any([am(navigate={"url": "http://s/about.html"})])) is None
    hit = asyncio.run(a._destructive_hit_any([am(send_keys={"keys": "Enter"})]))
    assert hit is not None and hit[1] == "enter"  # focus unknown: gate conservatively


# ---- call economy and the guarded arm (Q9) ---------------------------------------------------


def _fresh_state_and_link():
    """Earlier tests in this file swap ax nodes on the cached replay fixture; start from a clean replay."""
    from tests.fixtures import replay as _replay

    for name in ("replay_state", "replay_serialized", "load_fixture"):
        fn = getattr(_replay, name, None)
        if fn is not None and hasattr(fn, "cache_clear"):
            fn.cache_clear()
    return _state_and_link()


class _RaisingPolicy:
    async def decide(self, menu, ctx):
        raise AssertionError("S1 must not be consulted on this step")


class _RaisingVerifier:
    answer_expected = True

    async def judge_done(self, agent, menu, answer=None):
        raise AssertionError("verification must not be called for an answer-less done on an answer task")


def test_answer_less_done_on_answer_task_is_vetoed_without_a_verification_call():
    state, _ = _fresh_state_and_link()
    agent = FakeAgent(state, task="Report the keeper's name")
    s1 = JevS1(FakePolicy(_decision("done")), arbiter=AlwaysAct(), verifier=_RaisingVerifier())
    assert asyncio.run(s1.decide(agent, state)) is None
    rec = agent.s1_records[1]
    assert rec.verdict.kind == "escalate" and "not verified" in rec.verdict.reason


def test_escalation_streak_hands_control_to_system_2_without_menu_calls():
    from jevdual.s1 import S1Record, Verdict

    state, _ = _fresh_state_and_link()
    agent = FakeAgent(state)
    agent.s1_records = {
        i: S1Record(step=i, decision=None, verdict=Verdict("escalate", "needs_reasoning: 0.9 >= 0.6"))
        for i in (1, 2, 3)
    }
    s1 = JevS1(_RaisingPolicy(), arbiter=AlwaysAct(), escalation_streak=3, s2_control_steps=2)
    agent.state.n_steps = 4
    assert asyncio.run(s1.decide(agent, state)) is None
    assert agent.s1_records[4].verdict.reason.startswith(
        "s2_control: 3 consecutive escalations on 'needs_reasoning'"
    )
    agent.state.n_steps = 5
    assert asyncio.run(s1.decide(agent, state)) is None  # still System 2's stretch, still no menu call
    assert "keeps control" in agent.s1_records[5].verdict.reason
    # the stretch is over at step 6: S1 is consulted again (the raising policy proves it)
    agent.state.n_steps = 6
    with pytest.raises(AssertionError, match="must not be consulted"):
        asyncio.run(s1.decide(agent, state))


def test_escalation_streak_ends_early_on_a_url_change():
    from jevdual.s1 import S1Record, Verdict

    state, _ = _fresh_state_and_link()
    agent = FakeAgent(state)
    agent.s1_records = {
        i: S1Record(step=i, decision=None, verdict=Verdict("escalate", "stuck: 0.9 >= 0.85"))
        for i in (1, 2, 3)
    }
    s1 = JevS1(_RaisingPolicy(), arbiter=AlwaysAct(), escalation_streak=3, s2_control_steps=5)
    agent.state.n_steps = 4
    assert asyncio.run(s1.decide(agent, state)) is None
    moved = replace_url(state, "http://s/elsewhere.html")
    agent.state.n_steps = 5
    with pytest.raises(AssertionError, match="must not be consulted"):
        asyncio.run(s1.decide(agent, moved))


def test_guard_only_never_decides_but_carries_the_verifier():
    from jevdual.s1 import GuardOnly

    state, _ = _fresh_state_and_link()
    v = _RaisingVerifier()
    g = GuardOnly(verifier=v, secrets=None)
    assert asyncio.run(g.decide(FakeAgent(state), state)) is None
    assert g.verifier is v


def test_shadow_routing_logs_without_changing_baseline_and_excludes_protected():
    """CT3: Shadow telemetry records prev_s2_same_url predictions and redacted pre-step URL
    with 100% baseline parity, never flags protected handbacks, and marks counterfactuals
    unavailable when baseline s2_control already skips."""
    from jevdual.s1 import S1Record, Verdict
    from jevdual.secrets import SecretStore

    state, _ = _fresh_state_and_link()
    secret_url = "http://s/page?tok=topsecret999"
    state = replace_url(state, secret_url)
    store = SecretStore({"TOK": "topsecret999"})

    # Case 1: consecutive non-protected S2 escalation on same URL -> shadow would_skip=True, baseline still consults S1
    redacted_url = "http://s/page?tok=[REDACTED:TOK]"
    agent = FakeAgent(state)
    agent.s1_records = {
        1: S1Record(step=1, decision=None, verdict=Verdict("escalate", "stuck: 0.9"), url=redacted_url),
    }
    s1 = JevS1(_RaisingPolicy(), arbiter=AlwaysAct(), escalation_streak=3, secrets=store)
    agent.state.n_steps = 2
    with pytest.raises(AssertionError, match="must not be consulted"):
        asyncio.run(s1.decide(agent, state))
    rec2 = agent.s1_records[2]
    assert "topsecret999" not in (rec2.url or "") and "[REDACTED:TOK]" in (rec2.url or "")
    assert rec2.routing_shadow is not None
    assert rec2.routing_shadow["would_skip"] is True
    assert rec2.routing_shadow["counterfactual_available"] is True
    assert rec2.routing_shadow["protected_prev"] is False

    # Case 2: previous step was destructive confirm/escalate -> shadow never skips
    agent2 = FakeAgent(state)
    agent2.s1_records = {
        1: S1Record(step=1, decision=None, verdict=Verdict("confirm", "destructive: Delete"), url=redacted_url),
    }
    agent2.state.n_steps = 2
    with pytest.raises(AssertionError, match="must not be consulted"):
        asyncio.run(s1.decide(agent2, state))
    assert agent2.s1_records[2].routing_shadow["protected_prev"] is True
    assert agent2.s1_records[2].routing_shadow["would_skip"] is False

    # Case 3: baseline s2_control already skips -> counterfactual_available=False, would_skip=False
    agent3 = FakeAgent(state)
    agent3.s1_records = {
        i: S1Record(step=i, decision=None, verdict=Verdict("escalate", "stuck: 0.9"), url=redacted_url)
        for i in (1, 2, 3)
    }
    agent3.state.n_steps = 4
    assert asyncio.run(s1.decide(agent3, state)) is None
    sh4 = agent3.s1_records[4].routing_shadow
    assert sh4["baseline_skip_reason"] is not None
    assert sh4["counterfactual_available"] is False
    assert sh4["would_skip"] is False


# ---- bounded delegation (Q9) -----------------------------------------------------------------


class _CapturingPolicy(FakePolicy):
    def __init__(self, decision):
        super().__init__(decision)
        self.contexts = []

    async def decide(self, menu, ctx):
        self.contexts.append(ctx)
        return await super().decide(menu, ctx)


class _SubgoalVerifier:
    answer_expected = False

    def __init__(self, met: bool):
        self.met = met
        self.calls = []

    async def judge_subgoal(self, agent, menu, subgoal, stop_condition):
        self.calls.append((subgoal, stop_condition))
        return self.met, f"subgoal_met p={'0.91' if self.met else '0.20'}"


def _delegating_agent(state, **kw):
    from jevdual.s1 import Delegation

    agent = FakeAgent(state)
    agent.delegation = Delegation(goal="open the About page", stop_condition="the About page is shown", **kw)
    agent.delegations = []
    agent.messages = []
    agent._message_manager = SimpleNamespace(_add_context_message=lambda m: agent.messages.append(m))
    return agent


def test_only_when_delegated_is_idle_without_a_delegation_and_makes_no_call():
    state, _ = _fresh_state_and_link()
    agent = FakeAgent(state)
    s1 = JevS1(_RaisingPolicy(), arbiter=AlwaysAct(), only_when_delegated=True)
    assert asyncio.run(s1.decide(agent, state)) is None
    assert agent.s1_records[1].verdict.reason.startswith("idle")


def test_delegation_supplies_subgoal_allowed_ops_and_known_values_and_counts_steps():
    state, idx = _fresh_state_and_link()
    agent = _delegating_agent(
        state, allowed_operations=("click",), known_values=(("Email", "ada@example.com"),), budget=3
    )
    policy = _CapturingPolicy(_decision("click", idx))
    s1 = JevS1(policy, arbiter=AlwaysAct(), only_when_delegated=True)
    out = asyncio.run(s1.decide(agent, state))
    assert out is not None and out.action[0].model_dump(exclude_unset=True) == {"click": {"index": idx}}
    ctx = policy.contexts[0]
    assert (
        ctx.subgoal == "open the About page" and ctx.allowed_operations == ("click",) and ctx.stop_condition
    )
    assert dict(ctx.known_values) == {"Email": "ada@example.com"}
    assert agent.delegation.steps_taken == 1


def test_delegated_done_with_observed_support_ends_the_delegation_and_briefs_system_2():
    state, _ = _fresh_state_and_link()
    agent = _delegating_agent(state)
    verifier = _SubgoalVerifier(met=True)
    s1 = JevS1(
        FakePolicy(_decision("done")), arbiter=AlwaysAct(), only_when_delegated=True, verifier=verifier
    )
    assert asyncio.run(s1.decide(agent, state)) is None  # System 2 takes this step with the summary
    assert verifier.calls == [("open the About page", "the About page is shown")]
    assert agent.delegation is None and agent.delegations[0].status == "reached"
    assert (
        agent.messages
        and "finished the subgoal" in agent.messages[0].content
        and "reached" in agent.messages[0].content
    )


def test_delegated_done_without_support_ends_the_delegation_not_reached():
    state, _ = _fresh_state_and_link()
    agent = _delegating_agent(state)
    verifier = _SubgoalVerifier(met=False)
    s1 = JevS1(
        FakePolicy(_decision("done")), arbiter=AlwaysAct(), only_when_delegated=True, verifier=verifier
    )
    assert asyncio.run(s1.decide(agent, state)) is None
    assert agent.delegation is None and agent.delegations[0].status == "not_reached"
    assert agent.delegations[0].jev_calls == 2  # the menu call and the subgoal check
    assert "Control is back with you" in agent.messages[0].content


def test_any_escalation_inside_a_delegation_transfers_control_with_a_reason():
    class LowConfidence:
        def judge(self, decision, menu, ctx, agent):
            return Verdict("escalate", "operation_confidence: operation confidence 0.40 < 0.55")

    state, idx = _fresh_state_and_link()
    agent = _delegating_agent(state)
    s1 = JevS1(FakePolicy(_decision("click", idx)), arbiter=LowConfidence(), only_when_delegated=True)
    assert asyncio.run(s1.decide(agent, state)) is None
    assert agent.delegation is None and agent.delegations[0].status == "operation_confidence"
    assert agent.messages and "operation_confidence" in agent.messages[0].content


def test_delegated_questions_are_scoped_to_the_subgoal():
    from jevdual.policy import JevPolicy, StepContext

    state, _ = _fresh_state_and_link()
    from jevdual.menu import build_menu

    menu = build_menu(state)
    pol = JevPolicy(client=None)
    req = pol.build_request(
        menu,
        StepContext(
            task="whole task", subgoal="open the About page", stop_condition="the About page is shown"
        ),
    )
    op = req.questions["operation"]
    assert op.instructions["question"].endswith("advance `subgoal` from the current page?")
    assert op.instructions["stop_condition"] == "the About page is shown"
    assert "stop_condition" in op.criteria["done"]
    assert "stop_condition" in req.questions["goal_done"].instructions
    plain = pol.build_request(menu, StepContext(task="whole task"))
    assert "stop_condition" not in plain.questions["goal_done"].instructions


def test_delegation_budget_exhaustion_ends_it_without_a_call():
    state, _ = _fresh_state_and_link()
    agent = _delegating_agent(state, budget=2)
    agent.delegation.steps_taken = 2
    s1 = JevS1(_RaisingPolicy(), arbiter=AlwaysAct(), only_when_delegated=True)
    assert asyncio.run(s1.decide(agent, state)) is None
    assert agent.delegation is None and agent.delegations[0].status == "budget_exhausted"


def test_allowed_operations_filter_the_offered_operations():
    from jevdual.policy import JevPolicy, StepContext

    state, _ = _fresh_state_and_link()
    from jevdual.menu import build_menu

    menu = build_menu(state)
    pol = JevPolicy(client=None)
    everything = pol.offered_operations(menu, StepContext(task="t"))
    only_click = pol.offered_operations(menu, StepContext(task="t", allowed_operations=("click",)))
    assert "click" in only_click and "type" not in only_click and "done" in only_click
    assert set(only_click) < set(everything) or set(only_click) == set(everything)


# ---- correctness tranche after the 2026-09-22 audit -------------------------------------------


class _TwoStagePolicy:
    """First stage: flat, destructive-flagged, pending group; second stage: a confident target."""

    async def decide(self, menu, ctx):
        d = _decision("click", None)
        return dataclasses.replace(
            d,
            operation_confidence=0.2,
            nouls={"goal_done": 0.1, "stuck": 0.0, "destructive": 0.99},
            two_stage=True,
            pending_group=(3, 4),
        )

    async def decide_target(self, menu, ctx, operation, group):
        return dataclasses.replace(
            _decision("click", group[0]), operation_confidence=1.0, nouls={}, target_confidence=0.95
        )


def test_two_stage_target_keeps_the_first_stage_confidence_and_safety_signals():
    from jevdual.arbiter import Arbiter

    state, _ = _fresh_state_and_link()
    agent = FakeAgent(state)
    s1 = JevS1(_TwoStagePolicy(), arbiter=Arbiter.from_toml())
    assert asyncio.run(s1.decide(agent, state)) is None
    rec = agent.s1_records[1]
    assert rec.decision.operation_confidence == 0.2 and rec.decision.nouls["destructive"] == 0.99
    assert rec.decision.target == 3 and not rec.decision.two_stage
    assert rec.verdict.kind in (
        "escalate",
        "confirm",
    )  # the flat, destructive first stage rules, not the 1.0 second stage


def test_every_handback_inside_a_delegation_closes_it_with_a_status():
    state, idx = _fresh_state_and_link()
    # stale snapshot -> bridge/freshness handback
    agent = _delegating_agent(state)
    agent.browser_session._cached_browser_state_summary = object()
    s1 = JevS1(FakePolicy(_decision("click", idx)), arbiter=AlwaysAct(), only_when_delegated=True)
    assert asyncio.run(s1.decide(agent, state)) is None
    assert agent.delegation is None and agent.delegations[0].status == "stale_state"
    # typing with no known value inside an assignment -> needs_values, never the task literal
    state2, _ = _fresh_state_and_link()
    from jevdual.menu import build_menu

    field = next(c for c in build_menu(state2).candidates if "type" in c.operations)
    agent2 = _delegating_agent(state2)
    agent2.task = 'Open the About page and search for "lighthouse"'
    s1b = JevS1(FakePolicy(_decision("type", field.id)), arbiter=AlwaysAct(), only_when_delegated=True)
    assert asyncio.run(s1b.decide(agent2, state2)) is None
    assert agent2.delegation is None and agent2.delegations[0].status == "needs_values"
    assert "known_values" in agent2.messages[0].content


def test_scoped_authorisation_lets_the_named_action_through_and_pauses_the_rest():
    from jevdual.arbiter import Arbiter

    from tests.test_arbiter import Candidate as C
    from tests.test_arbiter import decision as dec
    from tests.test_arbiter import menu as mk

    class Scoped:
        authorized_destructive = True
        authorized_actions = ("finish", "checkout")

        def __init__(self):
            self.s1_records = {}

        def is_authorized(self, text):
            low = (text or "").casefold()
            return any(k in low for k in self.authorized_actions)

    finish = mk(cands=(C(id=1, label="Finish", role="button", operations=("click",)),))
    delete = mk(cands=(C(id=1, label="Delete account", role="button", operations=("click",)),))
    hot = dec("click", 1, destructive=0.8)
    from tests.test_arbiter import ctx as mkctx

    assert Arbiter.from_toml().judge(hot, finish, mkctx(), Scoped()).kind == "act"
    assert Arbiter.from_toml().judge(hot, delete, mkctx(), Scoped()).kind == "confirm"


def test_s1_record_keeps_a_redacted_menu_snapshot():
    state, idx = _fresh_state_and_link()
    agent = FakeAgent(state)
    s1 = JevS1(FakePolicy(_decision("click", idx)), arbiter=AlwaysAct())
    asyncio.run(s1.decide(agent, state))
    rec = agent.s1_records[1]
    assert rec.menu and any(m["id"] == idx for m in rec.menu)
    assert set(rec.menu[0]) == {"id", "label", "role", "section", "value", "input_type", "href", "offscreen"}


def test_delegated_typing_takes_a_literal_from_the_assignment_but_not_from_the_task():
    from jevdual.menu import build_menu

    from tests.fixtures import replay as _replay

    for name in ("replay_state", "replay_serialized", "load_fixture"):
        fn = getattr(_replay, name, None)
        if fn is not None and hasattr(fn, "cache_clear"):
            fn.cache_clear()
    state = _replay.replay_state("wikipedia-python")  # its text field is a search box, not an identity field
    field = next(c for c in build_menu(state).candidates if "type" in c.operations)
    assert field.label == "Search Wikipedia"
    agent = _delegating_agent(state)
    agent.task = 'Find the "Sauce Labs Bike Light" price after signing in.'
    agent.delegation.goal = 'Search the catalog for "brass lantern" and open the result'
    s1 = JevS1(FakePolicy(_decision("type", field.id)), arbiter=AlwaysAct(), only_when_delegated=True)
    out = asyncio.run(s1.decide(agent, state))
    assert (
        out is not None and out.action[0].model_dump(exclude_unset=True)["input"]["text"] == "brass lantern"
    )
    assert agent.delegation is not None and agent.delegation.steps_taken == 1


def test_single_known_value_binds_to_a_search_field():
    from jevdual.menu import Candidate
    from jevdual.s1 import _known_value_for

    box = Candidate(id=1, label="Search Wikipedia", role="input", operations=("type",), input_type="search")
    assert _known_value_for(box, (("query", "Eiffel Tower"),)) == "Eiffel Tower"
    user = Candidate(id=2, label="Username", role="input", operations=("type",), input_type="text")
    assert _known_value_for(user, (("query", "Eiffel Tower"),)) is None


def test_assignment_context_uses_its_own_steps_not_the_drivers_memory():
    from types import SimpleNamespace

    from jevdual.s1 import S1Record
    from jevdual.trace import ActionRecord

    state, idx = _fresh_state_and_link()
    agent = _delegating_agent(state)
    agent.delegation.started_step = 2
    agent.delegation.steps_taken = 1
    agent.history = SimpleNamespace(
        history=[
            SimpleNamespace(model_output=SimpleNamespace(memory="delegated sign-in to the navigator"))
            for _ in range(3)
        ]
    )
    agent.s1_records = {
        1: S1Record(
            step=1, decision=None, verdict=None, proposed=(ActionRecord(name="click", params={"index": 9}),)
        ),  # before the assignment
        3: S1Record(
            step=3,
            decision=None,
            verdict=None,
            proposed=(ActionRecord(name="input", params={"index": idx}),),
            menu=({"id": idx, "label": "Username"},),
        ),
    }
    policy = _CapturingPolicy(_decision("click", idx))
    s1 = JevS1(policy, arbiter=AlwaysAct(), only_when_delegated=True)
    agent.state.n_steps = 4
    asyncio.run(s1.decide(agent, state))
    ctx = policy.contexts[0]
    assert ctx.recent_actions == ("assignment step 1: input(Username)",)
    assert ctx.step == 2  # the assignment's second step, whatever the run's step count


def _gate_fake(label: str, probs: list[float], *, authorized_actions=(), system="s2"):
    """A DualProcessAgent shell with one proposed click on ``label`` and a verifier whose destructive noul answers ``probs``."""
    from jevdual.agent import DualProcessAgent
    from jevdual.arbiter import ArbiterPolicy

    state = replay_state("modal-over-content")
    idx, node = next(iter(state.dom_state.selector_map.items()))
    node.ax_node = SimpleNamespace(name=label, role="button")
    asked: list = []

    class FakeVerifier:
        async def judge_destructive(self, task, targets, *, url, title):
            asked.append((task, targets, url, title))
            return probs

    class Fake(DualProcessAgent):
        def __init__(self):
            am = Tools().registry.create_action_model()
            self.ActionModel = am
            self.AgentOutput = AgentOutput.type_with_custom_actions(am)
            self.state = SimpleNamespace(
                n_steps=3, last_model_output=self.AgentOutput(action=[am(click={"index": idx})])
            )
            self.browser_session = SimpleNamespace(_cached_browser_state_summary=state)
            self.step_systems = {3: system}
            self.task = "Fill the pizza form and submit the order"
            self.gate_policy = ArbiterPolicy.from_toml()
            self.destructive_keywords = self.gate_policy.destructive_keywords
            self.authorized_destructive = bool(authorized_actions)
            self.authorized_actions = tuple(k.casefold() for k in authorized_actions)
            self.paused_before_action = None
            self.s1_policy = SimpleNamespace(verifier=SimpleNamespace(verifier=FakeVerifier()), secrets=None)
            self.s2_verifications = []
            self.s2_done_rejections = 0
            self.max_done_rejections = 2
            self.gate_judgments = []
            self.executed = None

        async def _super_execute(self):
            self.executed = [a.model_dump(exclude_unset=True) for a in self.state.last_model_output.action]

    async def go(agent):
        import jevdual.agent as mod

        orig = mod.Agent._execute_actions
        mod.Agent._execute_actions = Fake._super_execute
        try:
            await DualProcessAgent._execute_actions(agent)
        finally:
            mod.Agent._execute_actions = orig

    agent = Fake()
    asyncio.run(go(agent))
    return agent, asked


def test_destructive_judgment_pauses_a_system_2_click_the_keywords_miss():
    """Q8: "Submit order" matches no keyword; the Jev destructive noul at 0.80 pauses it (results/q8-consent.md)."""
    agent, asked = _gate_fake("Submit order", [0.80])
    assert len(asked) == 1 and asked[0][1][0]["label"] == "Submit order" and "submit the order" in asked[0][0]
    assert (
        agent.paused_before_action is not None
        and agent.paused_before_action["keyword"] == "destructive p=0.80"
    )
    assert agent.executed[0]["done"]["success"] is False and agent.gate_judgments[0]["hit"] == "Submit order"


def test_destructive_judgment_below_the_floor_lets_the_click_through_and_records_it():
    agent, _ = _gate_fake("Continue", [0.12])
    assert agent.paused_before_action is None and "click" in agent.executed[0]
    assert agent.gate_judgments == [{"step": 3, "targets": [("Continue", 0.12)], "hit": None}]


def test_destructive_judgment_defers_to_scoped_authorisation():
    agent, _ = _gate_fake("Submit order", [0.95], authorized_actions=("submit order",))
    assert agent.paused_before_action is None and "click" in agent.executed[0]


def test_destructive_judgment_is_not_asked_for_system_1_decisions():
    """System 1's own arbiter already answered the destructive noul for its decision; no second call."""
    agent, asked = _gate_fake("Submit order", [0.95], system="s1")
    assert asked == [] and "click" in agent.executed[0]


def test_a_blocked_delegation_hands_back_with_an_advisory_diagnosis():
    from jevdual.blockers import BlockerDiagnosis

    class Blocked:
        def judge(self, decision, menu, ctx, agent):
            return Verdict("escalate", "blocked: login_required 0.81 >= 0.6")

    calls = []

    async def diagnose(menu, task):
        calls.append((menu.url, task))
        return BlockerDiagnosis(
            "available", menu.url, "sha256:x", {}, scores={"login_wall": 0.9}, findings=("login_wall",)
        )

    state, _ = _fresh_state_and_link()
    agent = _delegating_agent(state)
    s1 = JevS1(
        FakePolicy(_decision("blocked")), arbiter=Blocked(), only_when_delegated=True, diagnose=diagnose
    )
    assert asyncio.run(s1.decide(agent, state)) is None
    ended = agent.delegations[0]
    assert ended.status == "blocked" and calls == [(state.url, "open the About page")]
    assert ended.diagnosis["findings"] == ["login_wall"]
    assert "login wall (0.90)" in agent.messages[0].content and "blocked" in agent.messages[0].content


def test_a_non_blocking_handback_is_not_diagnosed():
    class LowConfidence:
        def judge(self, decision, menu, ctx, agent):
            return Verdict("escalate", "operation_confidence: operation confidence 0.40 < 0.55")

    async def diagnose(menu, task):
        raise AssertionError("not a blocked or stalled handback")

    state, idx = _fresh_state_and_link()
    agent = _delegating_agent(state)
    s1 = JevS1(
        FakePolicy(_decision("click", idx)),
        arbiter=LowConfidence(),
        only_when_delegated=True,
        diagnose=diagnose,
    )
    asyncio.run(s1.decide(agent, state))
    assert agent.delegations[0].status == "operation_confidence" and agent.delegations[0].diagnosis is None


def test_a_cancelled_diagnosis_still_closes_the_escalated_delegation():
    class Blocked:
        def judge(self, decision, menu, ctx, agent):
            return Verdict("escalate", "blocked: no offered operation can make progress")

    async def diagnose(menu, task):
        raise asyncio.CancelledError

    state, _ = _fresh_state_and_link()
    agent = _delegating_agent(state)
    s1 = JevS1(
        FakePolicy(_decision("blocked")), arbiter=Blocked(), only_when_delegated=True, diagnose=diagnose
    )
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(s1.decide(agent, state))
    assert agent.delegation is None and agent.delegations[0].status == "blocked"


def test_active_routing_chains_up_to_max_chain_breaks_on_url_change_and_never_compounds_s2_control():
    from jevdual.s1 import RoutingPolicy

    class CountingPolicy(FakePolicy):
        def __init__(self, decision):
            super().__init__(decision)
            self.calls = 0

        async def decide(self, menu, ctx):
            self.calls += 1
            return await super().decide(menu, ctx)

    class AlwaysEscalate:
        def judge(self, decision, menu, ctx, agent):
            return Verdict("escalate", "operation_confidence: low")

    state, idx = _fresh_state_and_link()
    agent = FakeAgent(state)
    pol = CountingPolicy(_decision("click", idx))
    s1 = JevS1(
        pol,
        arbiter=AlwaysEscalate(),
        routing=RoutingPolicy(active=True, max_chain=3, probe_mod=0, seed=22, task_key="t1"),
    )

    # Step 1: consults Jev -> escalates (anchor step 1)
    agent.state.n_steps = 1
    assert asyncio.run(s1.decide(agent, state)) is None
    assert pol.calls == 1 and agent.s1_records[1].routing["action"] == "consult"

    # Steps 2, 3, 4 on same URL: routed skips chain 1/3, 2/3, 3/3 (zero Jev calls)
    for step, expected_chain in ((2, 1), (3, 2), (4, 3)):
        agent.state.n_steps = step
        assert asyncio.run(s1.decide(agent, state)) is None
        r = agent.s1_records[step].routing
        assert r["action"] == "skip" and r["chain"] == expected_chain and r["anchor_step"] == 1
        assert agent.s1_records[step].menu == ()
    assert pol.calls == 1

    # Step 5 on same URL: chain cap reached (3/3), MUST consult Jev (and NOT trigger s2_control)
    agent.state.n_steps = 5
    assert asyncio.run(s1.decide(agent, state)) is None
    assert pol.calls == 2
    assert agent.s1_records[5].routing["action"] == "consult"
    assert not agent.s1_records[5].verdict.reason.startswith("s2_control")

    # Step 6 on a NEW URL: breaks chain immediately and consults Jev
    state2, _ = _fresh_state_and_link()
    state2.url = "https://other.example/page"
    agent.browser_session._cached_browser_state_summary = state2
    agent.state.n_steps = 6
    assert asyncio.run(s1.decide(agent, state2)) is None
    assert pol.calls == 3 and agent.s1_records[6].routing["action"] == "consult"


def test_active_routing_protects_gate_hits_and_supports_deterministic_probes():
    from jevdual.s1 import RoutingPolicy

    class AlwaysEscalate:
        def judge(self, decision, menu, ctx, agent):
            return Verdict("escalate", "operation_confidence: low")

    state, idx = _fresh_state_and_link()
    agent = FakeAgent(state)
    pol = FakePolicy(_decision("click", idx))
    # Find a step where probe_mod=5 triggers a probe vs a skip deterministically
    rp = RoutingPolicy(active=True, max_chain=3, probe_mod=5, seed=22, task_key="probe-task")
    probe_steps = [s for s in range(2, 30) if rp.is_probe(s)]
    skip_steps = [s for s in range(2, 30) if not rp.is_probe(s)]
    assert probe_steps and skip_steps

    # Authorized gate hit on previous step MUST block skipping (protect_reason == "gate")
    s1 = JevS1(pol, arbiter=AlwaysEscalate(), routing=RoutingPolicy(active=True, max_chain=3, probe_mod=0))
    agent.state.n_steps = 1
    asyncio.run(s1.decide(agent, state))
    agent.gate_hits = {1}
    agent.state.n_steps = 2
    asyncio.run(s1.decide(agent, state))
    r2 = agent.s1_records[2].routing
    assert r2["action"] == "consult" and r2["protected_prev"] is True and r2["protect_reason"] == "gate"

    # Probe step calls Jev even when eligible to skip
    probe_step = probe_steps[0]
    agent2 = FakeAgent(state)
    s1_probe = JevS1(pol, arbiter=AlwaysEscalate(), routing=rp)
    agent2.state.n_steps = probe_step - 1
    asyncio.run(s1_probe.decide(agent2, state))
    agent2.state.n_steps = probe_step
    asyncio.run(s1_probe.decide(agent2, state))
    rp_rec = agent2.s1_records[probe_step]
    assert rp_rec.routing["action"] == "probe" and rp_rec.routing["probe"] is True
    assert rp_rec.decision is not None  # Jev was actually consulted


def test_active_routing_v2_never_chains_after_failed_s2_step():
    from types import SimpleNamespace

    from jevdual.s1 import RoutingPolicy

    class AlwaysEscalate:
        def judge(self, decision, menu, ctx, agent):
            return Verdict("escalate", "target_confidence: low")

    state, idx = _fresh_state_and_link()
    agent = FakeAgent(state)
    pol = FakePolicy(_decision("click", idx))
    s1 = JevS1(pol, arbiter=AlwaysEscalate(), routing=RoutingPolicy(active=True, max_chain=3, probe_mod=0))

    # Step 1 consults and escalates; then S2 fails validation (consecutive_failures == 1)
    agent.state.n_steps = 1
    asyncio.run(s1.decide(agent, state))
    agent.state.consecutive_failures = 1
    agent.state.n_steps = 2
    asyncio.run(s1.decide(agent, state))
    r2 = agent.s1_records[2].routing
    assert r2["action"] == "consult" and r2["protected_prev"] is True and r2["protect_reason"] == "s2_failed"

    # Even if consecutive_failures resets, an action error in the last history item blocks skipping
    agent.state.consecutive_failures = 0
    agent.history.history = [
        SimpleNamespace(
            metadata=SimpleNamespace(step_number=2),
            model_output=SimpleNamespace(action=[], memory=""),
            result=[SimpleNamespace(error="validation error for AgentOutput")],
        )
    ]
    agent.state.n_steps = 3
    asyncio.run(s1.decide(agent, state))
    r3 = agent.s1_records[3].routing
    assert r3["action"] == "consult" and r3["protected_prev"] is True and r3["protect_reason"] == "s2_failed"
