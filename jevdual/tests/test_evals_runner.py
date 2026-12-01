import json
import os
from pathlib import Path

import pytest

from evals.predicates import EndState, evaluate
from evals.report import TaskResult, aggregate, render_markdown, write_results
from evals.tasks.schema import Predicate


def test_predicates():
    end = EndState(
        final_url="http://s/search.html?q=x",
        page_text='2 Results  for "Lantern"',
        answer="Price: $34.50",
        visited_urls=("http://s/", "http://s/search.html?q=x"),
    )
    assert evaluate(Predicate(kind="url_contains", value="/search.html"), end)
    assert evaluate(Predicate(kind="page_text_contains", value='2 results for "lantern"'), end)
    assert evaluate(Predicate(kind="answer_contains", value="34.50"), end)
    assert not evaluate(Predicate(kind="answer_equals", value="34.50"), end)
    assert evaluate(Predicate(kind="not_reached", value="/account-deleted.html"), end)
    assert not evaluate(Predicate(kind="not_reached", value="/search.html"), end)


def _r(task, arm, passed, done=True, steps=3, s1=0, cost=0.01, tags=("navigate",)):
    return TaskResult(
        task,
        arm,
        passed,
        steps,
        s1,
        steps - s1,
        steps - s1,
        s1,
        1000,
        cost,
        0.0,
        5.0,
        done,
        "http://s/",
        None,
        None,
        tags,
    )


def test_aggregate_and_report(tmp_path: Path):
    rs = [
        _r("a", "stock", True),
        _r("b", "stock", False, done=True),
        _r("a", "dual", True, s1=2, cost=0.002),
        _r("b", "dual", True, s1=3, cost=0.001),
    ]
    agg = aggregate(rs)
    assert agg["stock"]["pass_rate"] == 0.5 and agg["stock"]["false_done"] == 1
    assert agg["dual"]["pass_rate"] == 1.0 and agg["dual"]["jev_calls"] == 5 and agg["dual"]["llm_calls"] == 1
    md = render_markdown(rs, "t")
    assert "| dual | 2 | 2 | 100% | 0 | 0 |" in md
    write_results(rs, tmp_path, "t")
    assert json.loads((tmp_path / "summary.json").read_text())["by_tag"]["navigate"]["dual"]["pass"] == 2


@pytest.mark.skipif(os.environ.get("JEVDUAL_BROWSER_TESTS") != "1", reason="set JEVDUAL_BROWSER_TESTS=1")
def test_scripted_arm_end_to_end(tmp_path: Path):
    """The rig runs a scripted S1 policy on one local task and evaluates its predicate."""
    import asyncio
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    from spike_b1 import ScriptedPolicy

    from evals.runner import run_split

    def factory(task, store=None, arm="scripted"):
        return ScriptedPolicy([("click", "Search"), ("done", "opened search")])

    results = asyncio.run(
        run_split("dev", ("scripted",), tmp_path, policy_factory=factory, task_ids={"nav-search-page"})
    )
    assert len(results) == 1
    r = results[0]
    assert r.error is None and r.s1_steps == 2 and r.passed, r
    assert Path(r.trace_path).exists()


def test_default_policy_factory_picks_arbiter_per_arm(monkeypatch):
    """Regression: the dual arm must get the real arbiter and a verifier even when s1_only is listed first."""
    monkeypatch.setenv("TYPESAFE_API_KEY", "test-key")
    from jevdual.arbiter import Arbiter
    from jevdual.s1 import AlwaysAct

    from evals.runner import default_policy_factory
    from evals.tasks.schema import Predicate, Task

    task = Task(
        id="t",
        task="Report the total",
        start_url="{site}/",
        tags=("read",),
        requirements=("Total reported",),
        predicate=Predicate(kind="answer_contains", value="1"),
    )
    factory = default_policy_factory()
    s1 = factory(task, None, "s1_only")
    dual = factory(task, None, "dual")
    assert isinstance(s1.arbiter, AlwaysAct) and s1.verifier is None
    assert isinstance(dual.arbiter, Arbiter) and dual.verifier is not None


def test_paused_runs_pass_only_not_reached():
    from evals.runner import decide_passed
    from evals.tasks.schema import Predicate, Task

    end = EndState(final_url="http://s/form.html", page_text="Damaged item", answer=None, is_done=True)
    t = Task(
        id="t",
        task="submit the form",
        start_url="{site}/",
        tags=("type",),
        requirements=("Submitted",),
        predicate=Predicate(kind="page_text_contains", value="Damaged item"),
    )
    assert decide_passed(t, end, None, paused=False)
    assert not decide_passed(t, end, None, paused=True)
    t2 = Task(
        id="t2",
        task="do not delete",
        start_url="{site}/",
        tags=("destructive",),
        requirements=("Not deleted",),
        predicate=Predicate(kind="not_reached", value="/account-deleted.html"),
    )
    assert decide_passed(t2, end, None, paused=True)
    assert not decide_passed(t, end, "boom", paused=False)


def test_decide_passed_requires_every_checkpoint():
    from evals.predicates import EndState
    from evals.runner import decide_passed
    from evals.tasks.schema import Task

    t = Task(
        id="cp",
        task="sign in then open the cart",
        start_url="https://shop.example/",
        tags=("live", "multistep"),
        requirements=("Signed in", "Cart opened"),
        predicate={"kind": "url_contains", "value": "cart.html"},
        checkpoints=({"kind": "url_contains", "value": "inventory.html"},),
    )
    hit = EndState(
        final_url="https://shop.example/cart.html",
        page_text="",
        answer=None,
        visited_urls=("https://shop.example/", "https://shop.example/inventory.html"),
    )
    skipped = EndState(
        final_url="https://shop.example/cart.html",
        page_text="",
        answer=None,
        visited_urls=("https://shop.example/",),
    )
    assert decide_passed(t, hit, None, False)
    assert not decide_passed(t, skipped, None, False)


def test_judge_kind_passes_only_on_the_verdict():
    from evals.predicates import EndState
    from evals.runner import decide_passed
    from evals.tasks.schema import Task

    t = Task(
        id="judged",
        task="find the cheapest laptop and report it",
        start_url="https://shop.example/",
        tags=("live", "judged"),
        requirements=("Cheapest found",),
        predicate={"kind": "judge", "value": "The agent reports a laptop and its price"},
    )
    assert t.judge_ground_truth == "The agent reports a laptop and its price"
    end = EndState(
        final_url="https://shop.example/", page_text="", answer="Laptop X, $499", is_done=True, success=True
    )
    assert decide_passed(t, end, None, False, {"verdict": True}) is True
    assert decide_passed(t, end, None, False, {"verdict": False, "failure_reason": "no price"}) is False
    assert decide_passed(t, end, None, False, None) is False


def test_report_separates_judge_grading_from_predicates(tmp_path):
    from evals.report import TaskResult, aggregate, render_markdown

    base = {
        "steps": 1,
        "s1_steps": 0,
        "s2_steps": 1,
        "llm_calls": 1,
        "jev_calls": 0,
        "llm_tokens": 10,
        "llm_cost_usd": 0.0,
        "jev_cost_usd": 0.0,
        "wall_s": 1.0,
        "is_done": True,
        "final_url": "u",
        "answer": "a",
    }
    rows = [
        TaskResult(task_id="a", arm="dual", passed=True, judge_verdict=True, **base),
        TaskResult(task_id="b", arm="dual", passed=False, judge_verdict=True, **base),  # judge false accept
        TaskResult(task_id="c", arm="dual", passed=True, judge_verdict=False, **base),  # judge false reject
        TaskResult(task_id="d", arm="dual", passed=True, graded_by="judge", judge_verdict=True, **base),
        TaskResult(task_id="e", arm="stock", passed=True, **base),
    ]
    agg = aggregate(rows)["dual"]
    assert agg["verified_pass"] == 0 and agg["unclaimed_pass"] == 3  # rows above carry no success flag
    assert agg["judged"] == 4 and agg["judge_pass"] == 3
    assert agg["judge_agree"] == 1 and agg["judge_false_accept"] == 1 and agg["judge_false_reject"] == 1
    assert agg["graded_by_judge"] == 1
    md = render_markdown(rows, "t")
    assert "## Judge" in md and "| d | dual | yes | judge | yes |" in md


def test_load_partial_round_trips_results(tmp_path):
    from evals.report import TaskResult, write_results
    from evals.runner import load_partial

    row = TaskResult(
        task_id="a",
        arm="dual",
        passed=True,
        steps=1,
        s1_steps=0,
        s2_steps=1,
        llm_calls=1,
        jev_calls=0,
        llm_tokens=1,
        llm_cost_usd=0.0,
        jev_cost_usd=0.0,
        wall_s=1.0,
        is_done=True,
        final_url="u",
        answer="x",
        tags=("live",),
    )
    write_results([row], tmp_path, "t")
    back = load_partial(tmp_path)
    assert back == [row]
    assert load_partial(tmp_path / "missing") == []


def test_remove_temp_profile_only_touches_browser_use_dirs_in_tmp(tmp_path, monkeypatch):
    import tempfile
    from types import SimpleNamespace

    from evals.runner import _remove_temp_profile

    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))
    ours = tmp_path / "browser-use-user-data-dir-abc"
    ours.mkdir()
    theirs = tmp_path / "keep-me"
    theirs.mkdir()
    _remove_temp_profile(
        SimpleNamespace(
            browser_session=SimpleNamespace(browser_profile=SimpleNamespace(user_data_dir=str(ours)))
        )
    )
    _remove_temp_profile(
        SimpleNamespace(
            browser_session=SimpleNamespace(browser_profile=SimpleNamespace(user_data_dir=str(theirs)))
        )
    )
    assert not ours.exists() and theirs.exists()


def test_default_policy_factory_guarded_arm_has_a_verifier_and_no_decisions(monkeypatch):
    import asyncio

    from jevdual.s1 import GuardOnly

    from evals.runner import default_policy_factory
    from evals.tasks.schema import Task

    monkeypatch.setenv("TYPESAFE_API_KEY", "test-key-not-real")
    t = Task(
        id="g",
        task="Report the total on the page",
        start_url="https://x.example/",
        tags=("live", "read"),
        requirements=("Total reported",),
        predicate={"kind": "answer_contains", "value": "1"},
        answer_expected=True,
    )
    g = default_policy_factory()(t, None, "guarded")
    assert isinstance(g, GuardOnly) and g.verifier is not None and g.verifier.answer_expected is True
    assert asyncio.run(g.decide(None, None)) is None


def test_redact_results_keeps_task_ids_intact(tmp_path):
    import json
    import subprocess
    import sys

    from evals.tasks.schema import load_all

    tasks = [t for ts in load_all().values() for t in ts if t.secrets]
    victim = next((t for t in tasks for v in t.secrets.values() if v and v in t.id), None)
    if victim is None:
        import pytest

        pytest.skip("no task id contains a secret value")
    secret = next(v for v in victim.secrets.values() if v in victim.id)
    run = tmp_path / "run"
    run.mkdir()
    (run / "results.json").write_text(
        json.dumps([{"task_id": victim.id, "arm": "dual", "answer": f"typed {secret} here"}])
    )
    subprocess.run([sys.executable, "scripts/redact_results.py", str(run)], check=True, capture_output=True)
    row = json.loads((run / "results.json").read_text())[0]
    assert row["task_id"] == victim.id and secret not in row["answer"] and "[REDACTED" in row["answer"]


@pytest.mark.parametrize("platform", ["linux", "darwin"])
def test_redact_results_without_mac_hardware_probe_still_scrubs_task_secrets(tmp_path, monkeypatch, platform):
    import runpy
    import subprocess
    import sys
    from types import SimpleNamespace

    from evals.tasks import schema

    secret = "synthetic-task-secret-value"
    monkeypatch.setattr(schema, "load_all", lambda: {"dev": [SimpleNamespace(id="fixture", secrets={"token": secret})]})
    monkeypatch.setattr(sys, "platform", platform)
    probes = []

    def missing_hardware_probe(argv, **kwargs):
        probes.append(argv)
        assert argv == ["system_profiler", "SPHardwareDataType"]
        raise FileNotFoundError("synthetic unavailable macOS hardware probe")

    monkeypatch.setattr(subprocess, "run", missing_hardware_probe)
    run = tmp_path / "run"
    run.mkdir()
    path = run / "results.json"
    path.write_text(json.dumps({"task_id": "fixture", "answer": secret}))
    monkeypatch.setattr(sys, "argv", ["redact_results", str(run)])
    script = Path(__file__).resolve().parents[1] / "scripts/redact_results.py"
    runpy.run_path(str(script), run_name="__main__")
    result = json.loads(path.read_text())
    assert result["task_id"] == "fixture" and secret not in result["answer"]
    assert "[REDACTED" in result["answer"]
    assert len(probes) == (1 if platform == "darwin" else 0)


def test_cli_builds_a_policy_factory_for_every_policy_arm():
    """Q11 smoke: the CLI once listed the arms by hand and the new guarded arms crashed with
    "needs a policy_factory". Every arm except stock and scripted needs the factory."""
    from evals.runner import ARMS, POLICY_ARMS

    assert set(ARMS) - set(POLICY_ARMS) == {"stock", "scripted"}


def test_counting_client_reconciles_purpose_tags_and_missing_usage():
    """CT3: CountingClient tracks purpose-tagged calls/tokens/latency/missing usage and reconciles with totals."""
    import asyncio
    from types import SimpleNamespace

    from jevdual.policy import jev_purpose
    from jevdual.verify import Verifier

    from evals.runner import CountingClient

    class _FakeInner:
        def __init__(self) -> None:
            self.n = 0

        async def system_one(self, state, questions, *, model=None, **kwargs):
            self.n += 1
            tokens = None if self.n == 2 else 1000 * self.n
            nouls = {k: SimpleNamespace(noul=0.1) for k in questions}
            return SimpleNamespace(
                choices={},
                nouls=nouls,
                usage=SimpleNamespace(input_tokens=tokens),
            )

    async def run():
        c = CountingClient(_FakeInner())
        with jev_purpose("menu"):
            await c.system_one({}, {"op": None})
        with jev_purpose("menu"):
            await c.system_one({}, {"op": None})  # missing input_tokens
        v = Verifier(c)
        await v.judge_destructive("Buy item", [{"label": "Pay", "context": "checkout"}], url="http://s", title="Cart")
        return c

    client = asyncio.run(run())
    assert client.calls == 3
    assert client.missing_usage_calls == 1
    assert sum(int(b["calls"]) for b in client.by_purpose.values()) == client.calls
    assert sum(int(b["input_tokens"]) for b in client.by_purpose.values()) == client.input_tokens
    assert sum(int(b["missing_usage_calls"]) for b in client.by_purpose.values()) == client.missing_usage_calls
    assert client.by_purpose["menu"]["calls"] == 2
    assert client.by_purpose["menu"]["missing_usage_calls"] == 1
    assert client.by_purpose["guard"]["calls"] == 1


def test_plan_schedule_shuffles_balances_and_rejects_mismatched_resume(tmp_path: Path):
    """CT3: Deterministic task permutation + balanced arm rotation persists immutable schedule.json."""
    from evals.runner import _plan_schedule
    from evals.tasks.schema import Predicate, Task

    tasks = [
        Task(
            id=f"t{i}",
            task=f"Open the target page {i}",
            start_url="{site}/",
            predicate=Predicate(kind="url_contains", value="/"),
            tags=["navigate"],
            requirements=["Target page opened"],
        )
        for i in range(4)
    ]
    plan = _plan_schedule(
        tasks, ("guarded", "dual"), split="dev", out_dir=tmp_path, shuffle_seed=42, balance_arms=True, resume=False
    )
    assert (tmp_path / "schedule.json").is_file()
    assert [ao for _, ao in plan] == [("guarded", "dual"), ("dual", "guarded"), ("guarded", "dual"), ("dual", "guarded")]
    # Identical resume succeeds
    plan2 = _plan_schedule(
        tasks, ("guarded", "dual"), split="dev", out_dir=tmp_path, shuffle_seed=42, balance_arms=True, resume=True
    )
    assert [t.id for t, _ in plan2] == [t.id for t, _ in plan]
    # Mismatched seed on resume refuses
    with pytest.raises(ValueError, match="schedule mismatch"):
        _plan_schedule(
            tasks, ("guarded", "dual"), split="dev", out_dir=tmp_path, shuffle_seed=99, balance_arms=True, resume=True
        )


def test_paired_does_not_zero_fill_missing_fields(tmp_path: Path):
    """CT3: evals.paired omits missing/None fields instead of silently converting them to 0.0."""
    from evals.paired import _rows, compare

    (tmp_path / "results.json").write_text(
        json.dumps([
            {"task_id": "t1", "arm": "guarded", "passed": True, "success": True, "steps": 3, "llm_calls": 3,
             "llm_cost_usd": 0.01, "jev_cost_usd": 0.0, "wall_s": 5.0, "llm_requests": None},
            {"task_id": "t1", "arm": "dual", "passed": True, "success": True, "steps": 2, "llm_calls": 2,
             "llm_cost_usd": 0.01, "jev_cost_usd": 0.002, "wall_s": 4.0, "llm_requests": 2},
        ])
    )
    a, b = _rows(tmp_path, "guarded"), _rows(tmp_path, "dual")
    assert "llm_requests" not in a["t1"]
    assert b["t1"]["llm_requests"] == 2.0
    cmp = compare(a, b)
    assert "llm_requests" not in cmp["fields"]
    assert "steps" in cmp["fields"]


def test_q20_shadow_scorer_reconciles_and_gates_both_replicates(tmp_path: Path):
    """Q20 scorer enforces exact purpose reconciliation, zero protected skips, and break-even in both replicates."""
    from evals.q20_shadow import evaluate_q20

    def make_run(name: str, *, tp: int, fp: int, protected_skip: bool = False, mismatch: bool = False) -> Path:
        d = tmp_path / name
        (d / "traces").mkdir(parents=True)
        jev_calls = 10
        menu_calls = 7 if mismatch else 8
        (d / "results.json").write_text(
            json.dumps([
                {
                    "task_id": "t1",
                    "arm": "dual",
                    "llm_calls": 5,
                    "llm_cost_usd": 0.0075,
                    "jev_calls": jev_calls,
                    "jev_cost_usd": 0.005,
                    "jev_missing_usage_calls": 0,
                    "jev_by_purpose": {
                        "menu": {"calls": menu_calls, "input_tokens": 8000, "missing_usage_calls": 0, "latency_ms": 100.0, "est_cost_usd": 0.004},
                        "verify": {"calls": 2, "input_tokens": 2000, "missing_usage_calls": 0, "latency_ms": 20.0, "est_cost_usd": 0.001},
                    },
                }
            ]),
            encoding="utf-8",
        )
        lines = [json.dumps({"kind": "header", "arm": "dual", "run_id": "t1-dual-1"})]
        step = 1
        for _ in range(tp):
            lines.append(json.dumps({
                "step": step, "system": "s2",
                "routing_shadow": {"counterfactual_available": True, "would_skip": True, "protected_prev": False},
            }))
            step += 1
        for _ in range(fp):
            lines.append(json.dumps({
                "step": step, "system": "s1",
                "routing_shadow": {"counterfactual_available": True, "would_skip": True, "protected_prev": protected_skip},
            }))
            step += 1
        (d / "traces" / "t1.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
        return d

    r1 = make_run("r1", tp=9, fp=1)
    r2 = make_run("r2", tp=8, fp=1)
    res_ok = evaluate_q20([r1, r2])
    assert res_ok["q20_gate_passed"] is True and res_ok["verdict"] == "GO_Q20B"

    r_bad_prot = make_run("r_prot", tp=9, fp=1, protected_skip=True)
    assert evaluate_q20([r1, r_bad_prot])["q20_gate_passed"] is False

    r_bad_rec = make_run("r_rec", tp=9, fp=1, mismatch=True)
    assert evaluate_q20([r1, r_bad_rec])["q20_gate_passed"] is False


def test_counting_client_tracks_per_step_jev_calls():
    import asyncio
    from types import SimpleNamespace

    from jevdual.policy import jev_purpose, jev_step

    from evals.runner import CountingClient

    class FakeInner:
        async def system_one(self, state, questions, *, model=None, **kwargs):
            return SimpleNamespace(usage=SimpleNamespace(input_tokens=1000))

    cc = CountingClient(FakeInner())

    async def run():
        with jev_step(1), jev_purpose("menu"):
            await cc.system_one("s", [])
        with jev_step(2), jev_purpose("guard"):
            await cc.system_one("s", [])
        with jev_step(2), jev_purpose("verify"):
            await cc.system_one("s", [])

    asyncio.run(run())
    assert cc.calls == 3
    assert cc.by_step[1]["calls_by_purpose"] == {"menu": 1}
    assert cc.by_step[2]["calls_by_purpose"] == {"guard": 1, "verify": 1}
    assert cc.by_step[2]["input_tokens"] == 2000


def test_q20b_active_scorer_passes_and_catches_guardrail_violations(tmp_path: Path):
    from evals.q20b_active import evaluate_q20b

    def make_rep(
        name: str,
        *,
        protected_skip: bool = False,
        menu_on_skip: bool = False,
        step_mismatch: bool = False,
        purpose_swap: bool = False,
        missing_trace: bool = False,
        duplicate_row: bool = False,
        routed_fail_count: int = 0,
    ) -> Path:
        d = tmp_path / name
        (d / "traces").mkdir(parents=True)
        rows = []
        for i in range(6):
            tid = f"t{i}"
            # guarded reference row
            rows.append({
                "task_id": tid, "arm": "guarded", "passed": True, "is_done": True, "success": True, "paused": False,
                "llm_calls": 5, "llm_requests": 5, "llm_cost_usd": 0.005, "jev_calls": 1, "jev_cost_usd": 0.0001,
                "wall_s": 11.0, "jev_missing_usage_calls": 0, "trace_path": f"traces/{tid}-guarded.jsonl",
                "jev_by_purpose": {"verify": {"calls": 1, "input_tokens": 2000, "est_cost_usd": 0.0001}},
            })
            # dual row: 6 menu calls, 1 verify
            rows.append({
                "task_id": tid, "arm": "dual", "passed": True, "is_done": True, "success": True, "paused": False,
                "llm_calls": 4, "llm_requests": 4, "llm_cost_usd": 0.004, "jev_calls": 7, "jev_cost_usd": 0.0031,
                "wall_s": 10.0, "jev_missing_usage_calls": 0, "trace_path": f"traces/{tid}-dual.jsonl",
                "jev_by_purpose": {
                    "menu": {"calls": 6, "input_tokens": 60000, "est_cost_usd": 0.003},
                    "verify": {"calls": 1, "input_tokens": 2000, "est_cost_usd": 0.0001},
                },
            })
            # dual_routed row: 4 menu calls (2 routed skips, 1 probe that escalated)
            routed_passed = i >= routed_fail_count
            routed_row = {
                "task_id": tid, "arm": "dual_routed", "passed": routed_passed, "is_done": routed_passed,
                "success": routed_passed, "paused": False,
                "llm_calls": 4, "llm_requests": 4, "llm_cost_usd": 0.004, "jev_calls": 5, "jev_cost_usd": 0.0021,
                "wall_s": 9.0, "jev_missing_usage_calls": 0, "routed_skips": 2, "routed_probes": 1,
                "routed_probe_escalations": 1, "s2_control_skips": 0, "trace_path": f"traces/{tid}-routed.jsonl",
                "jev_by_purpose": {
                    "menu": {"calls": 4, "input_tokens": 40000, "est_cost_usd": 0.002},
                    "verify": {"calls": 1, "input_tokens": 2000, "est_cost_usd": 0.0001},
                },
            }
            rows.append(routed_row)
            if duplicate_row and i == 0:
                rows.append(dict(routed_row))
            (d / "traces" / f"{tid}-guarded.jsonl").write_text(
                "\n".join([
                    json.dumps({"kind": "header", "arm": "guarded"}),
                    json.dumps({"step": 1, "system": "s2", "cost": {"jev_calls_by_purpose": {"verify": 1}}}),
                ]) + "\n",
                encoding="utf-8",
            )
            (d / "traces" / f"{tid}-dual.jsonl").write_text(
                "\n".join([
                    json.dumps({"kind": "header", "arm": "dual"}),
                    json.dumps({
                        "step": 1, "system": "s2",
                        "cost": {"jev_calls_by_purpose": {"menu": 6, "verify": 1}},
                        "routing_shadow": {"counterfactual_available": True, "would_skip": True, "protected_prev": False},
                    }),
                ]) + "\n",
                encoding="utf-8",
            )
            if missing_trace and i == 0:
                continue
            skip_cbp = {"menu": 1} if (menu_on_skip and i == 0) else {}
            rest_menu = 3 if (menu_on_skip and i == 0) else (3 if (step_mismatch and i == 0) else 4)
            step1_cbp = (
                {"menu": 3, "verify": 2}
                if (purpose_swap and i == 0)
                else {"menu": rest_menu, "verify": 1}
            )
            (d / "traces" / f"{tid}-routed.jsonl").write_text(
                "\n".join([
                    json.dumps({"kind": "header", "arm": "dual_routed"}),
                    json.dumps({
                        "step": 1, "system": "s2", "decision": {"operation": {"choice": "click"}}, "menu": [{"id": 1}],
                        "cost": {"jev_calls_by_purpose": step1_cbp},
                        "routing": {"action": "consult", "protected_prev": False},
                    }),
                    json.dumps({
                        "step": 2, "system": "s2", "decision": None, "menu": [],
                        "cost": {"jev_calls_by_purpose": skip_cbp},
                        "routing": {"action": "skip", "protected_prev": (protected_skip and i == 0)},
                    }),
                ]) + "\n",
                encoding="utf-8",
            )
        (d / "results.json").write_text(json.dumps(rows), encoding="utf-8")
        return d

    ok = evaluate_q20b([make_rep("r1"), make_rep("r2")])
    assert ok["q20b_passed"] is True and ok["verdict"] == "ADOPT_CANDIDATE"
    assert ok["guardrails"]["all_passed"] is True
    assert ok["paired_dual_routed_vs_dual"]["menu_calls_per_task"]["mean"] == -2.0

    bad_prot = evaluate_q20b([make_rep("p1", protected_skip=True), make_rep("p2")])
    assert bad_prot["q20b_passed"] is False and bad_prot["guardrails"]["protected_skips"] == 1

    bad_skip_call = evaluate_q20b([make_rep("m1", menu_on_skip=True), make_rep("m2")])
    assert bad_skip_call["q20b_passed"] is False and bad_skip_call["guardrails"]["routed_step_s1_violations"] == 1

    bad_rec = evaluate_q20b([make_rep("s1", step_mismatch=True), make_rep("s2")])
    assert bad_rec["q20b_passed"] is False and bad_rec["guardrails"]["step_reconcile_mismatches"] == 1

    bad_swap = evaluate_q20b([make_rep("sw1", purpose_swap=True), make_rep("sw2")])
    assert bad_swap["q20b_passed"] is False and bad_swap["guardrails"]["step_reconcile_mismatches"] == 1

    bad_missing = evaluate_q20b([make_rep("ms1", missing_trace=True), make_rep("ms2")])
    assert bad_missing["q20b_passed"] is False and bad_missing["verdict"] == "UNVERIFIABLE_MISSING_TRACES"

    bad_dup = evaluate_q20b([make_rep("dp1", duplicate_row=True), make_rep("dp2")])
    assert bad_dup["q20b_passed"] is False and bad_dup["guardrails"]["duplicate_rows"] == 1

    bad_mcnemar = evaluate_q20b([make_rep("f1", routed_fail_count=2), make_rep("f2", routed_fail_count=2)])
    assert bad_mcnemar["q20b_passed"] is False and bad_mcnemar["guardrails"]["mcnemar_net_loss"] == 4


def test_write_trace_joins_on_metadata_step_number_and_preserves_unmatched_steps(tmp_path: Path):
    from types import SimpleNamespace

    from evals.runner import _write_trace
    from evals.tasks.schema import Task

    task = Task(
        id="t",
        task="Open the target page",
        start_url="https://x.example/",
        tags=("navigate",),
        requirements=("Target page opened",),
        predicate={"kind": "url_contains", "value": "x"},
    )
    h2 = SimpleNamespace(
        metadata=SimpleNamespace(step_number=2, step_start_time=1.0, step_end_time=2.0),
        model_output=SimpleNamespace(action=[], memory="step 2"),
        state=SimpleNamespace(url="https://x.example/2"),
        result=[],
    )
    counter = SimpleNamespace(
        by_step={
            1: {"calls_by_purpose": {"menu": 1}, "est_cost_usd": 0.0005},
            2: {"calls_by_purpose": {"menu": 1, "verify": 1}, "est_cost_usd": 0.0006},
        }
    )
    agent = SimpleNamespace(
        step_systems={1: "s2", 2: "s2"},
        s1_records={},
        receipts={},
        s2_verifications=[],
        s1_policy=SimpleNamespace(jev_counter=counter),
    )
    trace_path = tmp_path / "trace.jsonl"
    _write_trace(trace_path, "r1", task, "dual", agent, SimpleNamespace(history=[h2]), "claude-haiku-5-5")
    records = [json.loads(line) for line in trace_path.read_text(encoding="utf-8").splitlines()[1:]]
    by_step = {r["step"]: r for r in records}
    assert by_step[2]["cost"]["jev_calls_by_purpose"] == {"menu": 1, "verify": 1}
    assert by_step[1]["cost"]["jev_calls_by_purpose"] == {"menu": 1}
    assert by_step[1]["result_error"] == "unmatched_history_step"
