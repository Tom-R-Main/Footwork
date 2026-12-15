"""Worker-to-Footwork custody handoff: an authorized stage acquires under the worker's claim (FWCH1).

Offline and synthetic. The guest is a stand-in whose registry sits at the production default path
under a disposable ``HOME``; the manifest passes that ``HOME`` to each stage, so a stage resolves the
registry exactly as a Footwork command does (``Coordinator()``). Stages are Python fixture scripts that
acquire through the production path a pointer command uses (``Coordinator().claim`` over
``app_claim_resources``, ``timeout=0.0``) and fence on ``checkpoint()``. Nothing touches a real
desktop, recorder or input device.
"""

from __future__ import annotations

import asyncio
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
from jevdual.coordination import GRANT_ENV, CoordinationError, Coordinator, activated, checkpoint
from jevdual.workers.guest import GuestAgent, Journal
from jevdual.workers.spec import GUEST_SCHEMA, JOB_SCHEMA, SpecError, parse_manifest

PYTHON_DIR = Path(__file__).resolve().parents[1] / "python"

STAGE = """#!{py}
import asyncio, os, signal, subprocess, sys, time
from jevdual.coordination import CoordinationError, Coordinator, activated, checkpoint
from jevdual.point_drag import app_claim_resources

log, mode, app = sys.argv[1], sys.argv[2], sys.argv[3]

def note(text):
    with open(log, "a") as fh:
        fh.write(f"{{mode}} {{text}}\\n")

async def acquire(resources):
    claim = Coordinator().claim(f"stage:{{os.getpid()}}", resources, timeout=0.0)
    await claim.__aenter__()
    return claim

async def probe(resources):
    try:
        claim = await acquire(resources)
    except CoordinationError as exc:
        note(f"refused {{exc}}")
        return None
    note("ADMITTED")
    return claim

async def main():
    if "STAGE_START_DELAY" in os.environ:
        time.sleep(float(os.environ["STAGE_START_DELAY"]))
        note("ready")
        grant = sys.stdin.readline().strip()
        if not grant:
            sys.exit(6)
        os.environ["FOOTWORK_CUSTODY_GRANT"] = grant
    note("grant-present" if os.environ.get("FOOTWORK_CUSTODY_GRANT") else "grant-absent")
    if mode == "delayed":
        time.sleep(float(os.environ.get("STAGE_DELAY", "0.5")))
    if mode == "probe-recorder":
        claim = await probe(["worker/recorder"])
    elif mode == "probe-other-app":
        claim = await probe(app_claim_resources("Safari"))
    elif mode == "probe-outsider":
        # A process outside the stage's process group and session, holding the same reference.
        child = subprocess.run([sys.executable, sys.argv[0], log, "outsider", app], env=os.environ,
                               start_new_session=True)
        claim = None
    elif mode == "probe-reserve":
        claim = await acquire(app_claim_resources(app))
        try:
            Coordinator().reserve(claim, ["desktop"])
            note("ADMITTED reservation")
        except CoordinationError as exc:
            note(f"refused {{exc}}")
    else:
        try:
            claim = await acquire(app_claim_resources(app))
        except CoordinationError as exc:
            note(f"refused {{exc}}")
            sys.exit(4)
        note("acquired")
    if claim is None:
        return 0
    if mode == "stuck":
        # Holds lent custody inside one long operation, never reaching a checkpoint, and ignores
        # SIGTERM: only the step timeout's SIGKILL ends it, so it dies holding the claim.
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        time.sleep(float(os.environ.get("STAGE_HOLD", "20")))
    if mode == "hold":
        end = time.monotonic() + float(os.environ.get("STAGE_HOLD", "20"))
        with activated(claim):
            while time.monotonic() < end:
                try:
                    checkpoint()
                except CoordinationError as exc:
                    note(f"fenced {{exc}}")
                    await claim.__aexit__(None, None, None)
                    sys.exit(5)
                time.sleep(0.02)
    with activated(claim):
        checkpoint()
    note("checkpoint-ok")
    await claim.__aexit__(None, None, None)
    note("released")
    return 0

if mode == "outsider":
    try:
        asyncio.run(acquire(app_claim_resources(app)))
        note("ADMITTED")
    except CoordinationError as exc:
        note(f"refused {{exc}}")
    sys.exit(0)
sys.exit(asyncio.run(main()))
"""


@pytest.fixture
def fx(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stage = bin_dir / "fixture-stage"
    stage.write_text(STAGE.format(py=sys.executable))
    stage.chmod(0o755)
    home = tmp_path / "home"
    home.mkdir()
    return {"stage": stage, "log": tmp_path / "stage.log", "root": tmp_path, "home": home}


def stage_env(fx, **extra) -> dict[str, str]:
    env = {"LANG": "C", "HOME": str(fx["home"]), "PYTHONPATH": str(PYTHON_DIR)}
    for key in ("DISPLAY", "WAYLAND_DISPLAY"):  # the desktop id a stage computes must match the worker's
        if os.environ.get(key):
            env[key] = os.environ[key]
    return env | extra


def manifest_dict(fx, guest_id="g-handoff", **env_extra) -> dict:
    root = fx["root"] / guest_id
    stage, log = str(fx["stage"]), str(fx["log"])
    argv = [stage, log, "{mode}", "{app}"]
    mode = {"mode": "[a-z-]{1,32}"}
    return {
        "schema": GUEST_SCHEMA, "guest_id": guest_id, "isolation": "stand_in",
        "exchange": str(root / "exchange"), "state": str(root / "state"),
        "apps": ["TextEdit"], "env": stage_env(fx, **env_extra),
        "limits": {"custody_wait_s": 0, "max_step_seconds": 10},
        "tools": {
            "stage": {"argv": argv, "params": mode, "custody": "inherit", "timeout_s": 10},
            "plain-stage": {"argv": argv, "params": mode, "timeout_s": 10},
            "short-stage": {"argv": argv, "params": mode, "custody": "inherit", "timeout_s": 1},
        },
    }


def registry_path(fx) -> Path:
    # The production default location, resolved under the disposable HOME the stages also see.
    return fx["home"] / ".local/state/footwork/coordination.sqlite"


def agent_for(fx, guest_id="g-handoff", **env_extra) -> GuestAgent:
    manifest = parse_manifest(manifest_dict(fx, guest_id, **env_extra))
    return GuestAgent(manifest, registry=Coordinator(registry_path(fx)))


def job(job_id, steps, **kw) -> dict:
    return {"schema": JOB_SCHEMA, "job_id": job_id, "steps": steps, "app": "TextEdit", **kw}


def put_inbox(agent: GuestAgent, raw: dict) -> None:
    (agent.inbox / f"{raw['job_id']}.json").write_text(json.dumps(raw))


def result_of(agent: GuestAgent, job_id: str) -> dict:
    return json.loads((agent.outbox / job_id / "result.json").read_text())


def lines(fx) -> list[str]:
    return fx["log"].read_text().splitlines() if fx["log"].exists() else []


def wait_for(predicate, timeout=15.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    raise AssertionError("condition not reached")


def stage(mode: str, tool: str = "stage") -> dict:
    return {"tool": tool, "params": {"mode": mode}}


def capture_grants(agent: GuestAgent) -> list[str]:
    """Record the grant references the agent issues, so evidence can be searched for them."""
    issued: list[str] = []
    original = agent.registry.issue_grant

    def issue(*a, **kw):
        token = original(*a, **kw)
        issued.append(token)
        return token

    agent.registry.issue_grant = issue  # type: ignore[method-assign]
    return issued


# -- manifest ------------------------------------------------------------------------------------

def test_manifest_custody_opt_in_is_validated_and_the_grant_variable_is_reserved(fx):
    assert parse_manifest(manifest_dict(fx)).tools["stage"].custody == "inherit"
    assert parse_manifest(manifest_dict(fx)).tools["plain-stage"].custody == "none"
    raw = manifest_dict(fx)
    raw["tools"]["stage"]["custody"] = "share"
    with pytest.raises(SpecError, match="invalid_custody"):
        parse_manifest(raw)
    with pytest.raises(SpecError, match="reserved_env"):
        parse_manifest(manifest_dict(fx, **{GRANT_ENV: "x"}))


# -- the handoff through a worker job --------------------------------------------------------------

async def test_authorized_stage_acquires_under_the_worker_and_leaves_no_reference(fx):
    agent = agent_for(fx)
    agent.open()
    try:
        issued = capture_grants(agent)
        put_inbox(agent, job("job-handoff1", [stage("acquire"), stage("acquire")]))
        [res] = await agent.run_once()
        assert res["status"] == "completed", result_of(agent, "job-handoff1")
        assert lines(fx).count("acquire acquired") == 2 and lines(fx).count("acquire released") == 2
        assert lines(fx).count("acquire grant-present") == 2
        result = result_of(agent, "job-handoff1")
        assert [s["custody"] for s in result["steps"]] == ["inherited", "inherited"]
        stages = [e["stage"] for e in result["events"]]
        assert stages.count("custody_lent") == 2 and stages.count("custody_returned") == 2
        lent = next(e for e in result["events"] if e["stage"] == "custody_lent")
        assert "desktop" in lent["resources"] and not any(r.startswith("worker/") for r in lent["resources"])
        assert all(e["left_held"] == 0 for e in result["events"] if e["stage"] == "custody_returned")
        # Nothing stays behind in the registry, and the references never reach evidence or the journal.
        status = agent.registry.status()
        assert status["requests"] == [] and status["reservations"] == []
        assert len(issued) == 2
        for path in [*(agent.outbox / "job-handoff1").iterdir(), agent.jobs / "job-handoff1" / "journal.jsonl",
                     *(agent.jobs / "job-handoff1" / "artifacts").iterdir()]:
            text = path.read_bytes()
            assert not any(token.encode() in text for token in issued), path.name
    finally:
        agent.close()


async def test_unauthorized_stage_is_refused_at_once_instead_of_deadlocking(fx):
    agent = agent_for(fx)
    agent.open()
    try:
        put_inbox(agent, job("job-noinher1", [stage("acquire", "plain-stage")]))
        began = time.monotonic()
        [res] = await agent.run_once()
        assert time.monotonic() - began < 8
        assert res["status"] == "failed" and res["reason"] == "step_exited"
        assert "acquire grant-absent" in lines(fx)
        assert any(line.startswith("acquire refused resources busy") for line in lines(fx))
        assert "custody_lent" not in [e["stage"] for e in result_of(agent, "job-noinher1")["events"]]
    finally:
        agent.close()


async def test_a_grant_lends_nothing_outside_its_resources_process_group_or_lifetime(fx):
    agent = agent_for(fx)
    agent.open()
    try:
        steps = [stage("probe-recorder"), stage("probe-other-app"), stage("probe-outsider"),
                 stage("probe-reserve")]
        put_inbox(agent, job("job-scoped01", steps))
        [res] = await agent.run_once()
        assert res["status"] == "completed", result_of(agent, "job-scoped01")
        log = lines(fx)
        assert not any("ADMITTED" in line for line in log), log
        assert any(line.startswith("probe-recorder refused inherited custody refused (outside the grant")
                   for line in log)
        assert any(line.startswith("probe-other-app refused inherited custody refused (outside the grant")
                   for line in log)
        assert any(line.startswith("outsider refused inherited custody refused (grant is bound to another "
                                   "process group)") for line in log)
        assert any(line.startswith("probe-reserve refused inherited custody cannot be reserved") for line in log)
        assert agent.registry.status()["reservations"] == []
    finally:
        agent.close()


async def test_stage_killed_holding_lent_custody_fails_the_job_and_blocks_until_recovery(fx):
    agent = agent_for(fx)
    agent.open()
    try:
        put_inbox(agent, job("job-lefthel1", [stage("stuck", "short-stage"), stage("acquire")]))
        [res] = await agent.run_once()
        assert res["status"] == "failed" and res["reason"] == "stage_custody_left_held"
        result = result_of(agent, "job-lefthel1")
        assert result["steps"][0]["outcome"] == "timeout" and result["steps"][0]["effect"] == "uncertain"
        assert result["steps"][0]["custody_left_held"] == 1
        assert result["steps"][1]["outcome"] == "not_run" and "custody_note" in result
        stages = [e["stage"] for e in result["events"]]
        assert "custody_abandoned" in stages and "custody_released" not in stages
        assert lines(fx).count("acquire acquired") == 0

        put_inbox(agent, job("job-blocked1", [stage("acquire")]))
        [blocked] = await agent.run_once()
        assert blocked["reason"] == "custody_unavailable"
        with pytest.raises(SpecError, match="recovery_unconfirmed"):
            agent.recover_custody("job-lefthel1", input_cleaned=True, recorder_stopped=False)
        recovered = agent.recover_custody("job-lefthel1", input_cleaned=True, recorder_stopped=True)
        assert recovered["stage_requests"] == 1
        put_inbox(agent, job("job-afterrc1", [stage("acquire")]))
        [ok] = await agent.run_once()
        assert ok["status"] == "completed"
    finally:
        agent.close()


def _serve(fx, *, once=False) -> subprocess.Popen:
    path = fx["root"] / "manifest.json"
    path.write_text(json.dumps(manifest_dict(fx)))
    cmd = [sys.executable, "-m", "jevdual.workers", "guest", "serve", "--manifest", str(path),
           "--registry", str(registry_path(fx)), "--poll", "0.05"]
    if once:
        cmd.append("--once")
    env = dict(os.environ, PYTHONPATH=str(PYTHON_DIR))
    env.pop(GRANT_ENV, None)
    return subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


async def test_worker_killed_mid_stage_fences_the_stage_and_recovers_parent_and_stage_together(fx):
    proc = _serve(fx)
    exchange = fx["root"] / "g-handoff" / "exchange"
    wait_for(lambda: (exchange / "identity.json").exists())
    (exchange / "inbox" / "job-crashstg.json").write_text(json.dumps(job("job-crashstg", [stage("hold")])))
    wait_for(lambda: "hold acquired" in lines(fx))
    os.kill(proc.pid, signal.SIGKILL)
    proc.communicate(timeout=10)
    # The grant died with the worker's claim: the stage is fenced at its next checkpoint.
    wait_for(lambda: any(line.startswith("hold fenced inherited custody ended (granting owner is no longer "
                                         "active)") for line in lines(fx)))
    journal = fx["root"] / "g-handoff" / "state" / "jobs" / "job-crashstg" / "journal.jsonl"
    lent = next(e for e in Journal(journal, "").read() if e["stage"] == "custody_lent")
    wait_for(lambda: _gone(lent["stage_pid"]))

    restart = _serve(fx, once=True)
    out, err = restart.communicate(timeout=30)
    assert restart.returncode == 0, err
    [recovered] = json.loads(out.splitlines()[0])["recovered"]
    assert recovered["status"] == "interrupted"
    result = json.loads((exchange / "outbox" / "job-crashstg" / "result.json").read_text())
    assert result["last_stage"] == "custody_lent" and result["executed"] is True
    assert result["stage_process"] == {"index": 0, "pid": lent["stage_pid"], "possibly_running": False}
    assert lines(fx).count("hold acquired") == 1  # never run again

    agent = agent_for(fx)
    agent.open()
    try:
        put_inbox(agent, job("job-afterkl1", [stage("acquire")]))
        [blocked] = await agent.run_once()
        assert blocked["reason"] == "custody_unavailable"
        recovered = agent.recover_custody("job-crashstg", input_cleaned=True, recorder_stopped=True)
        # The fenced stage released its own request on the way out; the worker's orphan remained.
        assert recovered["stage_requests"] == 0
        put_inbox(agent, job("job-afterkl2", [stage("acquire")]))
        [ok] = await agent.run_once()
        assert ok["status"] == "completed"
    finally:
        agent.close()


def _gone(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


# -- the grant itself, through the production claim path -------------------------------------------

async def _parent(registry: Coordinator):
    claim = registry.claim("worker:test", ["desktop", "app/textedit", "worker/recorder"], timeout=0)
    await claim.__aenter__()
    return claim


def _spawn_stage(fx, mode: str, grant: str | None, **env) -> subprocess.Popen:
    if grant is not None:
        env[GRANT_ENV] = grant
    return subprocess.Popen([str(fx["stage"]), str(fx["log"]), mode, "TextEdit"],
                            env=stage_env(fx, **env), start_new_session=True,
                            stdin=subprocess.PIPE if grant is None else None)


async def test_expiry_revocation_and_binding_each_refuse_or_fence_a_stage(fx):
    registry = Coordinator(registry_path(fx))
    parent = await _parent(registry)
    try:
        # Start the one-second real grant after imports, even on hosts slower than its lifetime.
        stage_proc = _spawn_stage(fx, "hold", None, STAGE_START_DELAY="1.1")
        try:
            wait_for(lambda: "hold ready" in lines(fx) or stage_proc.poll() is not None)
            assert "hold ready" in lines(fx)
            grant = registry.issue_grant(parent, ["desktop", "app/textedit"], ttl_s=1.0)
            registry.bind_grant(grant, stage_proc.pid)
            stage_proc.stdin.write((grant + "\n").encode())
            stage_proc.stdin.close()
            wait_for(lambda: "hold acquired" in lines(fx) or stage_proc.poll() is not None)
            assert "hold acquired" in lines(fx), lines(fx)
            with pytest.raises(CoordinationError):
                await registry.claim("bystander", ["desktop"], timeout=0).__aenter__()
            assert stage_proc.wait(timeout=10) == 5
        finally:
            stage_proc.stdin.close()
            if stage_proc.poll() is None:
                stage_proc.kill()
                stage_proc.wait(timeout=5)
        assert any(line.startswith("hold fenced inherited custody ended (grant expired)") for line in lines(fx))
        assert registry.end_grant(grant) == []

        # Expiry before the stage claims.
        grant = registry.issue_grant(parent, ["desktop", "app/textedit"], ttl_s=0.1)
        stage_proc = _spawn_stage(fx, "delayed", grant, STAGE_DELAY="0.5")
        registry.bind_grant(grant, stage_proc.pid)
        assert stage_proc.wait(timeout=10) == 4
        assert any(line.startswith("delayed refused inherited custody refused (grant expired)") for line in lines(fx))

        # A grant never bound to the stage admits nothing.
        grant = registry.issue_grant(parent, ["desktop", "app/textedit"], ttl_s=10)
        stage_proc = _spawn_stage(fx, "acquire", grant)
        assert stage_proc.wait(timeout=15) == 4
        assert any(line.startswith("acquire refused inherited custody refused (grant never bound)")
                   for line in lines(fx))
        with pytest.raises(CoordinationError, match="binds once"):
            registry.end_grant(grant)
            registry.bind_grant(grant, stage_proc.pid)

        # An unknown reference, and the parent's own process (another process group), are refused.
        stage_proc = _spawn_stage(fx, "acquire", "0" * 32)
        assert stage_proc.wait(timeout=10) == 4
        assert any(line.startswith("acquire refused inherited custody refused (unknown grant)") for line in lines(fx))
        grant = registry.issue_grant(parent, ["desktop"], ttl_s=10)
        registry.bind_grant(grant, os.getpid() + 100000)
        with pytest.raises(CoordinationError, match="another process group"):
            await registry.claim("in-process", ["desktop"], timeout=0, grant=grant).__aenter__()

        # Onward grants and grants beyond the parent's resources are refused at issue.
        with pytest.raises(CoordinationError, match="only resources its parent holds"):
            registry.issue_grant(parent, ["app/safari"], ttl_s=1)

        # Revoking the parent (an operator's `control yield`) fences a live stage.
        grant = registry.issue_grant(parent, ["desktop", "app/textedit"], ttl_s=30)
        fx["log"].unlink()
        stage_proc = _spawn_stage(fx, "hold", grant)
        registry.bind_grant(grant, stage_proc.pid)
        wait_for(lambda: "hold acquired" in lines(fx))
        registry.revoke(parent.token)
        assert stage_proc.wait(timeout=10) == 5
        assert any(line.startswith("hold fenced ownership revoked") for line in lines(fx))
    finally:
        await parent.__aexit__(None, None, None)
    assert registry.status()["requests"] == []


async def test_a_borrowed_claim_keeps_the_parents_queue_position(fx):
    """A waiter queued behind the worker does not block the worker's own stage, and is not overtaken
    by anyone else: it still gets the desktop once the worker releases."""
    registry = Coordinator(registry_path(fx))
    parent = await _parent(registry)
    waiter = registry.claim("operator-take", ["desktop"], timeout=20)
    waiting = asyncio.create_task(waiter.__aenter__())
    await asyncio.sleep(0.2)
    assert not waiting.done()
    grant = registry.issue_grant(parent, ["desktop", "app/textedit"], ttl_s=10)
    stage_proc = _spawn_stage(fx, "acquire", grant)
    registry.bind_grant(grant, stage_proc.pid)
    assert await asyncio.to_thread(stage_proc.wait, 15) == 0
    assert "acquire released" in lines(fx)
    assert not waiting.done()
    registry.end_grant(grant)
    await parent.__aexit__(None, None, None)
    await asyncio.wait_for(waiting, 10)
    with activated(waiter):
        checkpoint()
    await waiter.__aexit__(None, None, None)
