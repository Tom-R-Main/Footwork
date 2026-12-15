"""Guest worker custody when its job task is interrupted, and recovery of claim-time crashes (FWGC1, FWGC2).

Offline and synthetic, like ``test_worker_custody_handoff``: a stand-in guest whose registry sits
under a disposable ``HOME``, fixture stage and recorder scripts, no desktop, recorder or network.
Cancellation is delivered to the job's asyncio task at the exact await the review named: while an
inherited stage holds lent custody, during the post-timeout SIGTERM grace, after a stage exited but
before its grant was ended, and during the recorder's settle wait.
"""

from __future__ import annotations

import asyncio
import json
import os
import signal
import time

import psutil
import pytest
from jevdual.coordination import Coordinator
from jevdual.workers.evidence import EvidenceError, verify_bundle
from jevdual.workers.guest import GuestAgent, Journal
from jevdual.workers.spec import SpecError, job_digest, parse_manifest

from tests.test_worker_custody_handoff import (
    STAGE,
    _gone,
    job,
    lines,
    manifest_dict,
    put_inbox,
    registry_path,
    result_of,
    stage,
)
from tests.test_workers import RECORDER, _script

GUEST = "g-handoff"


@pytest.fixture
def fx(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stage_script = _script(bin_dir / "fixture-stage", STAGE)
    home = tmp_path / "home"
    home.mkdir()
    return {"stage": stage_script, "log": tmp_path / "stage.log", "root": tmp_path, "home": home}


def agent_with(fx, *, settle_ms: int = 100, **env) -> GuestAgent:
    raw = manifest_dict(fx, GUEST, **env)
    recorder = _script(fx["root"] / "bin" / "fixture-recorder", RECORDER)
    raw["recorder"] = {"argv": [str(recorder), "{output}", str(fx["root"] / "recorder.log")],
                       "output": "recording.txt", "settle_ms": settle_ms, "stop_timeout_s": 3}
    raw["tools"]["quick-stage"] = {"argv": raw["tools"]["stage"]["argv"], "params": {"mode": "[a-z-]{1,32}"},
                                   "custody": "inherit", "timeout_s": 1}
    return GuestAgent(parse_manifest(raw), registry=Coordinator(registry_path(fx)))


def events(agent: GuestAgent, job_id: str) -> list[dict]:
    return Journal(agent.jobs / job_id / "journal.jsonl", "").read()


def stages(agent: GuestAgent, job_id: str) -> list[str]:
    return [e.get("stage") for e in events(agent, job_id)]


async def until(predicate, timeout=15.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("condition not reached")


async def cancel(task: asyncio.Task) -> None:
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


def grants(agent: GuestAgent) -> list[dict]:
    with agent.registry.db() as db:
        return [dict(row) for row in db.execute("SELECT token,state FROM grants")]


def issued(agent: GuestAgent) -> tuple[list[str], list[str]]:
    """Record issued and ended grant references, so every loan can be checked as settled."""
    made, ended = [], []
    issue, end = agent.registry.issue_grant, agent.registry.end_grant

    def issue_(*a, **kw):
        made.append(issue(*a, **kw))
        return made[-1]

    def end_(token):
        ended.append(token)
        return end(token)

    agent.registry.issue_grant, agent.registry.end_grant = issue_, end_  # type: ignore[method-assign]
    return made, ended


async def clean_next_job(agent: GuestAgent, job_id: str) -> dict:
    put_inbox(agent, job(job_id, [stage("acquire")]))
    [res] = await agent.run_once()
    return res


def owner_rows(agent: GuestAgent) -> list[dict]:
    return agent.registry.status()["requests"]


# -- FWGC1: cancellation ----------------------------------------------------------------------------

async def test_cancel_while_a_stage_holds_lent_custody_abandons_the_family_until_recovery(fx):
    agent = agent_with(fx, STAGE_HOLD="30")
    agent.open()
    try:
        made, ended = issued(agent)
        put_inbox(agent, job("job-cancelhd", [stage("hold"), stage("acquire")]))
        task = asyncio.create_task(agent.run_once())
        await until(lambda: "hold acquired" in lines(fx))
        lent = next(e for e in events(agent, "job-cancelhd") if e["stage"] == "custody_lent")
        await cancel(task)

        # The stage was stopped, its loan ended exactly once, and nothing was released as safe.
        assert _gone(lent["stage_pid"])
        assert made and ended == made and all(g["state"] == "ended" for g in grants(agent))
        seen = stages(agent, "job-cancelhd")
        assert "custody_released" not in seen and "custody_abandoned" in seen
        returned = next(e for e in events(agent, "job-cancelhd") if e["stage"] == "custody_returned")
        assert returned["left_held"] == 1
        assert sorted(r["state"] for r in owner_rows(agent)) == ["orphaned", "orphaned"]
        result = result_of(agent, "job-cancelhd")
        assert result["status"] == "interrupted" and result["reason"] == "worker_cancelled"
        assert result["executed"] is True and "custody_note" in result
        assert [s["outcome"] for s in result["steps"]] == ["interrupted", "not_run"]
        assert lines(fx).count("acquire acquired") == 0
    finally:
        agent.close()

    # Restart: nothing reruns, the family stays orphaned until an operator recovers it once.
    agent = agent_with(fx)
    opened = agent.open()
    try:
        assert opened["recovered"] == []
        assert (await clean_next_job(agent, "job-blockedc"))["reason"] == "custody_unavailable"
        with pytest.raises(SpecError, match="recovery_unconfirmed"):
            agent.recover_custody("job-cancelhd", input_cleaned=False, recorder_stopped=True)
        recovered = agent.recover_custody("job-cancelhd", input_cleaned=True, recorder_stopped=True)
        assert recovered["parent_recovered"] is True and recovered["stage_requests"] == 1
        assert stages(agent, "job-cancelhd")[-1] == "custody_recovered"
        with pytest.raises(SpecError, match="custody_not_orphaned"):
            agent.recover_custody("job-cancelhd", input_cleaned=True, recorder_stopped=True)
        assert owner_rows(agent) == []
        assert (await clean_next_job(agent, "job-afterccl"))["status"] == "completed"
        assert lines(fx).count("hold acquired") == 1
    finally:
        agent.close()


async def test_cancel_during_the_sigterm_grace_kills_the_stage_and_keeps_custody(fx, monkeypatch):
    agent = agent_with(fx, STAGE_HOLD="30")
    agent.open()
    try:
        made, ended = issued(agent)
        sent: list[int] = []
        killpg = os.killpg

        def record(pgid, sig):
            sent.append(sig)
            return killpg(pgid, sig)

        monkeypatch.setattr(os, "killpg", record)
        put_inbox(agent, job("job-cancelgr", [stage("stuck", "quick-stage")]))
        task = asyncio.create_task(agent.run_once())
        await until(lambda: signal.SIGTERM in sent)
        await cancel(task)
        lent = next(e for e in events(agent, "job-cancelgr") if e["stage"] == "custody_lent")
        assert signal.SIGKILL in sent and _gone(lent["stage_pid"])
        assert ended == made and len(made) == 1
        seen = stages(agent, "job-cancelgr")
        assert "custody_abandoned" in seen and "custody_released" not in seen
        assert result_of(agent, "job-cancelgr")["status"] == "interrupted"
        recovered = agent.recover_custody("job-cancelgr", input_cleaned=True, recorder_stopped=True)
        assert recovered == {"job_id": "job-cancelgr", "recovered_token": recovered["recovered_token"],
                             "parent_recovered": True, "stage_requests": 1}
        assert (await clean_next_job(agent, "job-aftergrc"))["status"] == "completed"
    finally:
        agent.close()


async def test_cancel_after_the_stage_exited_on_its_own_still_ends_its_grant(fx):
    agent = agent_with(fx, STAGE_DELAY="0.5")
    agent.open()
    try:
        made, ended = issued(agent)
        put_inbox(agent, job("job-cancelex", [stage("delayed"), stage("acquire")]))
        task = asyncio.create_task(agent.run_once())
        # The stage waits 0.5 s before acquiring: block the loop from then until it has acquired,
        # released and exited, so the worker has not seen it end.
        await until(lambda: "delayed grant-present" in lines(fx))
        lent = next(e for e in events(agent, "job-cancelex") if e["stage"] == "custody_lent")
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and "delayed released" not in lines(fx):
            time.sleep(0.01)  # noqa: ASYNC251 - the loop must not run until the stage has exited
        while time.monotonic() < deadline and psutil.Process(lent["stage_pid"]).status() != psutil.STATUS_ZOMBIE:
            time.sleep(0.01)  # noqa: ASYNC251 - exited, not yet reaped by the worker
        assert "custody_returned" not in stages(agent, "job-cancelex")
        await cancel(task)

        assert made and ended == made and all(g["state"] == "ended" for g in grants(agent))
        # It let go by itself and left nothing held: custody is released, no recovery is needed.
        seen = stages(agent, "job-cancelex")
        assert "custody_released" in seen and "custody_abandoned" not in seen
        assert owner_rows(agent) == []
        result = result_of(agent, "job-cancelex")
        assert result["status"] == "interrupted" and "custody_note" not in result
        assert [s["outcome"] for s in result["steps"]] == ["interrupted", "not_run"]
        with pytest.raises(SpecError, match="custody_not_orphaned"):
            agent.recover_custody("job-cancelex", input_cleaned=True, recorder_stopped=True)
        assert (await clean_next_job(agent, "job-afterexc"))["status"] == "completed"
        assert lines(fx).count("delayed acquired") == 1
        assert lines(fx).count("acquire acquired") == 1  # the cancelled job's second step never ran
    finally:
        agent.close()


async def test_cancel_during_recorder_settle_stops_and_journals_the_recorder(fx):
    agent = agent_with(fx, settle_ms=5000)
    agent.open()
    try:
        put_inbox(agent, job("job-cancelrc", [stage("acquire")], record=True))
        task = asyncio.create_task(agent.run_once())
        await until(lambda: "recorder_started" in stages(agent, "job-cancelrc"))
        started = next(e for e in events(agent, "job-cancelrc") if e["stage"] == "recorder_started")
        recording = agent.jobs / "job-cancelrc" / "artifacts" / "recording.txt"
        await until(lambda: recording.exists() and recording.stat().st_size > 0)
        assert "recorder_ready" not in stages(agent, "job-cancelrc")
        await cancel(task)
        assert _gone(started["recorder_pid"])
        stopped = [e for e in events(agent, "job-cancelrc") if e["stage"] == "recorder_stopped"]
        assert len(stopped) == 1 and stopped[0]["interrupted"] is True
        seen = stages(agent, "job-cancelrc")
        assert "custody_released" in seen and "step_started" not in seen
        result = result_of(agent, "job-cancelrc")
        assert result["status"] == "interrupted" and result["recorder"]["exit_code"] is not None
        assert "recording.txt" in result["files"]
        assert owner_rows(agent) == []
    finally:
        agent.close()
    agent = agent_with(fx)
    assert agent.open()["recovered"] == []  # sealed already; restart never touches it again
    try:
        assert (await clean_next_job(agent, "job-afterrec"))["status"] == "completed"
    finally:
        agent.close()


async def test_cancel_during_a_wait_step_releases_custody_without_recovery(fx):
    agent = agent_with(fx)
    agent.open()
    try:
        put_inbox(agent, job("job-cancelwt", [{"wait_ms": 20_000}]))
        task = asyncio.create_task(agent.run_once())
        await until(lambda: "step_started" in stages(agent, "job-cancelwt"))
        await cancel(task)
        seen = stages(agent, "job-cancelwt")
        assert "custody_released" in seen and seen[-1] == "sealed"
        assert [s["outcome"] for s in result_of(agent, "job-cancelwt")["steps"]] == ["interrupted"]
        assert owner_rows(agent) == []
        assert (await clean_next_job(agent, "job-afterwtc"))["status"] == "completed"
    finally:
        agent.close()


async def test_recovery_refuses_a_journal_pointing_at_another_owners_custody(fx):
    agent = agent_with(fx)
    agent.open()
    try:
        other = agent.registry.claim("someone-else", ["desktop"], timeout=0)
        await other.__aenter__()
        other.abandon()
        job_dir = agent.jobs / "job-forgedcs"
        job_dir.mkdir(mode=0o700)
        journal = Journal(job_dir / "journal.jsonl", agent.boot)
        journal.append("custody_acquired", claim_token=other.token)
        journal.append("interrupted", last_stage="custody_acquired")
        with pytest.raises(SpecError, match="custody_owner_mismatch"):
            agent.recover_custody("job-forgedcs", input_cleaned=True, recorder_stopped=True)
        assert [r["state"] for r in owner_rows(agent)] == ["orphaned"]
    finally:
        agent.close()


# -- FWGC2: crash between claim and journal -----------------------------------------------------------

def _valid(job_id: str) -> dict:
    return job(job_id, [stage("acquire")], label="claim-time crash")


def _claim_file(agent: GuestAgent, job_id: str, content: str) -> None:
    (agent.claimed / f"{job_id}.json").write_text(content)


def _verifies(agent: GuestAgent, job_id: str, digest_: str) -> bool:
    try:
        verify_bundle(agent.outbox / job_id, job_id=job_id, job_digest=digest_, guest_id=GUEST, boot=None)
    except EvidenceError:
        return False
    return True


@pytest.mark.parametrize("journal_state", ["absent", "no_journal", "empty", "claimed_without_digest"])
async def test_claim_time_crash_seals_a_verifiable_unexecuted_bundle_for_a_valid_job(fx, journal_state):
    agent = agent_with(fx)
    agent.exchange.mkdir(parents=True)
    for sub in ("claimed", "inbox", "outbox", "control"):
        (agent.exchange / sub).mkdir()
    agent.jobs.mkdir(parents=True, mode=0o700)
    raw = _valid("job-clmcrash")
    _claim_file(agent, "job-clmcrash", json.dumps(raw))
    if journal_state != "absent":
        (agent.jobs / "job-clmcrash").mkdir(mode=0o700)
    if journal_state == "empty":
        (agent.jobs / "job-clmcrash" / "journal.jsonl").write_text("")
    if journal_state == "claimed_without_digest":
        Journal(agent.jobs / "job-clmcrash" / "journal.jsonl", "earlier-boot").append("claimed")
    [sealed] = agent.open()["recovered"]
    try:
        assert sealed["status"] == "interrupted"
        result = result_of(agent, "job-clmcrash")
        assert result["executed"] is False and result["job_digest"] == job_digest(raw)
        assert result["label"] == "claim-time crash"
        assert _verifies(agent, "job-clmcrash", job_digest(raw))
        assert lines(fx) == []  # nothing ran
        assert (await clean_next_job(agent, "job-afterclm"))["status"] == "completed"
    finally:
        agent.close()


@pytest.mark.parametrize("case", ["malformed", "not_object", "wrong_job", "invalid_job", "symlink"])
@pytest.mark.parametrize("journal_state", ["absent", "empty"])
async def test_claim_time_crash_never_lends_a_digest_to_bad_claimed_evidence(fx, tmp_path, case, journal_state):
    agent = agent_with(fx)
    agent.exchange.mkdir(parents=True)
    for sub in ("claimed", "inbox", "outbox", "control"):
        (agent.exchange / sub).mkdir()
    agent.jobs.mkdir(parents=True, mode=0o700)
    other = _valid("job-otherjob")
    bad_tool = job("job-badclaim", [stage("acquire", "not-a-tool")])
    content = {"malformed": "{not json", "not_object": "[1, 2]", "wrong_job": json.dumps(other),
               "invalid_job": json.dumps(bad_tool), "symlink": None}[case]
    if content is None:
        target = tmp_path / "elsewhere.json"
        target.write_text(json.dumps(_valid("job-badclaim")))
        (agent.claimed / "job-badclaim.json").symlink_to(target)
    else:
        _claim_file(agent, "job-badclaim", content)
    if journal_state == "empty":
        (agent.jobs / "job-badclaim").mkdir(mode=0o700)
        (agent.jobs / "job-badclaim" / "journal.jsonl").write_text("")
    [sealed] = agent.open()["recovered"]
    try:
        assert sealed["status"] == "interrupted"
        result = result_of(agent, "job-badclaim")
        assert result["job_digest"] == "" and result["executed"] is False
        assert result["claim_evidence"] != "valid" and result.get("label") is None
        for candidate in (job_digest(other), job_digest(bad_tool), job_digest(_valid("job-badclaim"))):
            assert not _verifies(agent, "job-badclaim", candidate)
    finally:
        agent.close()


async def test_a_claimed_file_swapped_after_its_digest_was_journaled_keeps_the_journaled_digest(fx):
    agent = agent_with(fx)
    agent.exchange.mkdir(parents=True)
    for sub in ("claimed", "inbox", "outbox", "control"):
        (agent.exchange / sub).mkdir()
    agent.jobs.mkdir(parents=True, mode=0o700)
    original, swapped = _valid("job-swapclmd"), _valid("job-swapclmd") | {"label": "swapped in"}
    (agent.jobs / "job-swapclmd").mkdir(mode=0o700)
    Journal(agent.jobs / "job-swapclmd" / "journal.jsonl", "b").append("claimed", job_digest=job_digest(original))
    _claim_file(agent, "job-swapclmd", json.dumps(swapped))
    assert len(agent.open()["recovered"]) == 1
    try:
        result = result_of(agent, "job-swapclmd")
        assert result["job_digest"] == job_digest(original) and result["claim_evidence"] == "digest_mismatch"
        assert result.get("label") is None
        assert _verifies(agent, "job-swapclmd", job_digest(original))
        assert not _verifies(agent, "job-swapclmd", job_digest(swapped))
    finally:
        agent.close()


async def test_conflicting_journaled_digests_fail_closed(fx):
    agent = agent_with(fx)
    agent.exchange.mkdir(parents=True)
    for sub in ("claimed", "inbox", "outbox", "control"):
        (agent.exchange / sub).mkdir()
    agent.jobs.mkdir(parents=True, mode=0o700)
    raw = _valid("job-twodigst")
    (agent.jobs / "job-twodigst").mkdir(mode=0o700)
    journal = Journal(agent.jobs / "job-twodigst" / "journal.jsonl", "b")
    journal.append("claimed", job_digest=job_digest(raw))
    journal.append("claimed", job_digest="0" * 64)
    _claim_file(agent, "job-twodigst", json.dumps(raw))
    agent.open()
    try:
        result = result_of(agent, "job-twodigst")
        assert result["job_digest"] == "" and result["claim_evidence"] == "journal_conflict"
        assert not _verifies(agent, "job-twodigst", job_digest(raw))
    finally:
        agent.close()
