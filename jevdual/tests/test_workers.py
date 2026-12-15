"""Recording workers: guest-local custody, send-once dispatch, crash interruption and evidence.

Everything here is synthetic and offline. The "guests" are stand-ins: separate exchange, state and
registry directories on this one machine, sometimes in separate processes. They exercise the
protocol and custody rules only; a stand-in never establishes desktop or VM isolation, and every
stand-in result must say so. Tools are short Python fixture scripts; nothing records a screen.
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
from jevdual.coordination import Coordinator
from jevdual.workers import add_parser, cmd_worker
from jevdual.workers.evidence import EvidenceError, verify_bundle
from jevdual.workers.guest import GuestAgent, Journal
from jevdual.workers.host import Dispatcher, Ledger, assess_pool, load_pool
from jevdual.workers.spec import (
    GUEST_SCHEMA,
    JOB_SCHEMA,
    POOL_SCHEMA,
    STAND_IN_NOTE,
    SpecError,
    job_digest,
    parse_job,
    parse_manifest,
)

PYTHON_DIR = Path(__file__).resolve().parents[1] / "python"

TOOL = """#!{py}
import os, sys, time
log, kind = sys.argv[1], sys.argv[2]
with open(log, "a") as fh:
    fh.write(f"{{kind}} {{os.environ['FOOTWORK_WORKER_JOB_ID']}}\\n")
if kind == "note":
    with open(os.path.join(sys.argv[3], "note.txt"), "a") as fh:
        fh.write(sys.argv[4] + "\\n")
elif kind == "first-frame":
    from pathlib import Path
    recording = Path(sys.argv[3]) / "recording.txt"
    deadline = time.monotonic() + 4
    while not (recording.is_file() and b"frame\\n" in recording.read_bytes()):
        if time.monotonic() >= deadline:
            sys.exit(4)
        time.sleep(0.02)
elif kind == "sleep":
    time.sleep(float(sys.argv[3]))
elif kind == "fail":
    sys.exit(3)
elif kind == "symlink":
    os.symlink("/etc/hosts", os.path.join(sys.argv[3], "leak.txt"))
    os.mkdir(os.path.join(sys.argv[3], "subdir"))
    with open(os.path.join(sys.argv[3], "ok.txt"), "w") as fh:
        fh.write("fine\\n")
"""

RECORDER = """#!{py}
import os, signal, sys, time
out, log = sys.argv[1], sys.argv[2]
with open(log, "a") as fh:
    fh.write(f"recorder {{os.environ['FOOTWORK_WORKER_JOB_ID']}}\\n")
stop = False
def handle(*_):
    global stop
    stop = True
signal.signal(signal.SIGINT, handle)
signal.signal(signal.SIGTERM, handle)
with open(out, "w") as fh:
    fh.write("header\\n")
    fh.flush()
    while not stop:
        fh.write("frame\\n")
        fh.flush()
        time.sleep(0.02)
    fh.write("end\\n")
"""


def _script(path: Path, body: str) -> Path:
    path.write_text(body.format(py=sys.executable))
    path.chmod(0o755)
    return path


@pytest.fixture
def fixtures(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    tool = _script(bin_dir / "fixture-tool", TOOL)
    recorder = _script(bin_dir / "fixture-recorder", RECORDER)
    return {"tool": tool, "recorder": recorder, "log": tmp_path / "launches.log", "root": tmp_path}


def manifest_dict(fx, guest_id, *, kind="stand_in", **over):
    root = fx["root"] / guest_id
    tool, log = str(fx["tool"]), str(fx["log"])
    raw = {
        "schema": GUEST_SCHEMA, "guest_id": guest_id, "isolation": kind,
        "exchange": str(root / "exchange"), "state": str(root / "state"),
        "apps": ["TextEdit"], "env": {"LANG": "C"},
        "limits": {"custody_wait_s": 0, "max_step_seconds": 5},
        "tools": {
            "note": {"argv": [tool, log, "note", "{artifact_dir}", "{text}"], "params": {"text": "[a-z ]{1,40}"}},
            "sleep": {"argv": [tool, log, "sleep", "{seconds}"], "params": {"seconds": r"[0-9](\.[0-9])?"}},
            "fail": {"argv": [tool, log, "fail"]},
            "first-frame": {"argv": [tool, log, "first-frame", "{artifact_dir}"]},
            "slow": {"argv": [tool, log, "sleep", "5"], "timeout_s": 1},
            "symlink": {"argv": [tool, log, "symlink", "{artifact_dir}"]},
            "open-app": {"argv": [tool, log, "note", "{artifact_dir}", "{app}"], "params": {"app": "@apps"}},
        },
        "recorder": {"argv": [str(fx["recorder"]), "{output}", log], "output": "recording.txt",
                     "settle_ms": 100, "stop_timeout_s": 3},
    }
    raw.update(over)
    return raw


def write_manifest(fx, guest_id, **kw) -> Path:
    raw = manifest_dict(fx, guest_id, **kw)
    path = fx["root"] / f"{guest_id}.json"
    path.write_text(json.dumps(raw))
    return path


def job(job_id, steps, **kw):
    return {"schema": JOB_SCHEMA, "job_id": job_id, "steps": steps, **kw}


def launches(fx) -> list[str]:
    return fx["log"].read_text().splitlines() if fx["log"].exists() else []


def agent_for(fx, guest_id, **kw) -> GuestAgent:
    manifest = parse_manifest(manifest_dict(fx, guest_id, **kw))
    return GuestAgent(manifest, registry=Coordinator(fx["root"] / guest_id / "registry.sqlite"))


def put_inbox(agent: GuestAgent, raw: dict) -> None:
    (agent.inbox / f"{raw['job_id']}.json").write_text(json.dumps(raw))


def result_of(agent: GuestAgent, job_id: str) -> dict:
    return json.loads((agent.outbox / job_id / "result.json").read_text())


def pool_file(fx, guests: list[tuple[str, str]]) -> Path:
    path = fx["root"] / "pool.json"
    path.write_text(json.dumps({"schema": POOL_SCHEMA, "guests": [
        {"guest_id": g, "kind": k, "exchange": str(fx["root"] / g / "exchange")} for g, k in guests]}))
    return path


def serve(fx, guest_id, *, once=False) -> subprocess.Popen:
    cmd = [sys.executable, "-m", "jevdual.workers", "guest", "serve", "--manifest",
           str(write_manifest(fx, guest_id)), "--registry", str(fx["root"] / guest_id / "registry.sqlite"),
           "--poll", "0.05"]
    if once:
        cmd.append("--once")
    env = dict(os.environ, PYTHONPATH=str(PYTHON_DIR))
    return subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def wait_for(predicate, timeout=15.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    raise AssertionError("condition not reached")


# -- validation -----------------------------------------------------------------------------

def test_manifest_refuses_shells_secrets_writable_and_undeclared_placeholders(fixtures, tmp_path):
    for argv, code in ((["/bin/sh", "-c", "echo"], "executable_refused"),
                       (["/usr/bin/env", "python3"], "executable_refused"),
                       (["relative/tool"], "executable_not_absolute"),
                       ([str(fixtures["tool"]), "{nope}"], "unknown_placeholder")):
        raw = manifest_dict(fixtures, "g-one")
        raw["tools"] = {"t": {"argv": argv}}
        with pytest.raises(SpecError) as err:
            parse_manifest(raw)
        assert err.value.code == code
    writable = _script(tmp_path / "bin" / "loose", TOOL)
    writable.chmod(0o777)
    raw = manifest_dict(fixtures, "g-one")
    raw["tools"] = {"t": {"argv": [str(writable)]}}
    with pytest.raises(SpecError, match="executable_writable"):
        parse_manifest(raw)
    raw = manifest_dict(fixtures, "g-one", env={"API_TOKEN": "x"})
    with pytest.raises(SpecError, match="secret_field"):
        parse_manifest(raw)
    raw = manifest_dict(fixtures, "g-one", limits={"max_steps": 10_000})
    with pytest.raises(SpecError, match="out_of_bounds"):
        parse_manifest(raw)


def test_job_refuses_unlisted_tools_bad_params_network_and_secrets(fixtures):
    manifest = parse_manifest(manifest_dict(fixtures, "g-one"))
    cases = [
        (job("job-00000001", [{"tool": "rm-rf"}]), "tool_not_allowlisted"),
        (job("job-00000002", [{"tool": "note", "params": {"text": "x; rm -rf /"}}]), "param_rejected"),
        (job("job-00000003", [{"tool": "note", "params": {}}]), "params_mismatch"),
        (job("job-00000004", [{"tool": "open-app", "params": {"app": "Terminal"}}]), "app_not_allowlisted"),
        (job("job-00000005", [{"tool": "note", "params": {"text": "https://example.com"}}]), "network_reference"),
        (job("job-00000006", [{"wait_ms": 1}], label="password: hunter2", cookie="x"), "unknown_field"),
        (job("job-00000007", [{"wait_ms": 1}], label="Bearer abcdefghijklmnop"), "secret_value"),
        (job("job-00000008", [{"wait_ms": 1}], guest="g-two"), "wrong_guest"),
        (job("job-00000009", [{"wait_ms": 120_000}]), "out_of_bounds"),
        (job("job-0000000a", [{"tool": "note", "params": {"text": "a"}, "shell": "ls"}]), "unknown_field"),
    ]
    for raw, code in cases:
        with pytest.raises(SpecError) as err:
            parse_job(raw, manifest)
        assert err.value.code == code, raw
    secret_key = job("job-0000000b", [{"tool": "note", "params": {"api_key": "abc"}}])
    with pytest.raises(SpecError, match="secret_field"):
        parse_job(secret_key)


def test_add_parser_registers_worker_with_async_cmd_worker():
    import argparse
    import inspect

    parser = argparse.ArgumentParser()
    add_parser(parser.add_subparsers(dest="cmd"))
    args = parser.parse_args(["worker", "pool", "--pool", "/tmp/p.json"])
    assert args.fn is cmd_worker and inspect.iscoroutinefunction(cmd_worker)


def test_prepare_writes_a_new_job_file_once(fixtures, tmp_path):
    from jevdual.workers.cli import prepare

    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps({"job_id": "job-prepared1", "steps": [{"wait_ms": 10}], "record": True}))
    out = prepare(spec, tmp_path / "jobs")
    prepared = json.loads(Path(out["path"]).read_text())
    assert prepared["schema"] == JOB_SCHEMA and out["job_digest"] == job_digest(prepared)
    with pytest.raises(SpecError, match="job_exists"):
        prepare(spec, tmp_path / "jobs")


# -- guest custody and refusal --------------------------------------------------------------

async def test_busy_guest_refuses_before_any_tool_runs(fixtures):
    agent = agent_for(fixtures, "g-busy")
    agent.open()
    try:
        # Another Footwork command in this guest holds the desktop.
        async with agent.registry.claim("operator", ["desktop"], timeout=1):
            put_inbox(agent, job("job-busy0001", [{"tool": "note", "params": {"text": "hi"}}], record=True))
            [sealed] = await agent.run_once()
        assert sealed["status"] == "refused" and sealed["reason"] == "custody_unavailable"
        assert launches(fixtures) == []
        result = result_of(agent, "job-busy0001")
        assert [e["stage"] for e in result["events"]][-1] == "refused"
        assert result["isolation"]["level"] == "none" and result["isolation"]["note"] == STAND_IN_NOTE
    finally:
        agent.close()


async def test_refused_and_duplicate_jobs_run_no_process(fixtures):
    agent = agent_for(fixtures, "g-refuse")
    agent.open()
    try:
        put_inbox(agent, job("job-refuse01", [{"tool": "fail"}, {"tool": "not-declared"}]))
        put_inbox(agent, {"schema": JOB_SCHEMA, "job_id": "job-refuse02", "steps": [{"wait_ms": 1}],
                          "label": "x", "argv": ["/bin/sh"]})
        sealed = await agent.run_once()
        assert [s["reason"] for s in sealed] == ["tool_not_allowlisted", "unknown_field"]
        assert launches(fixtures) == []
        # A completed job's id arriving again is set aside, never run.
        put_inbox(agent, job("job-ranonce1", [{"tool": "note", "params": {"text": "once"}}]))
        assert [s["status"] for s in await agent.run_once()] == ["completed"]
        put_inbox(agent, job("job-ranonce1", [{"tool": "note", "params": {"text": "once"}}]))
        assert await agent.run_once() == []
        assert launches(fixtures) == ["note job-ranonce1"]
        assert list(agent.claimed.glob("job-ranonce1.json.duplicate-*"))
    finally:
        agent.close()


async def test_symlinked_or_oversize_job_files_are_refused_unread(fixtures, tmp_path):
    agent = agent_for(fixtures, "g-planted")
    agent.open()
    try:
        private = tmp_path / "guest-private.json"
        private.write_text(json.dumps(job("job-planted1", [{"tool": "note", "params": {"text": "x"}}],
                                          label="guest private")))
        (agent.inbox / "job-planted1.json").symlink_to(private)
        (agent.inbox / "job-oversize.json").write_text(" " * (70 * 1024) + "{}")
        sealed = await agent.run_once()
        assert {(s["job_id"], s["status"], s["reason"]) for s in sealed} == {
            ("job-planted1", "refused", "job_unreadable"), ("job-oversize", "refused", "job_unreadable")}
        assert launches(fixtures) == []
        assert result_of(agent, "job-planted1")["label"] is None
    finally:
        agent.close()


async def test_second_agent_on_one_guest_state_is_refused(fixtures):
    first, second = agent_for(fixtures, "g-lock"), agent_for(fixtures, "g-lock")
    first.open()
    try:
        with pytest.raises(SpecError, match="agent_running"):
            second.open()
    finally:
        first.close()


async def test_vm_guest_cannot_use_a_private_registry(fixtures):
    manifest = parse_manifest(manifest_dict(fixtures, "g-vm", kind="vm"))
    with pytest.raises(SpecError, match="registry_override_refused"):
        GuestAgent(manifest, registry=Coordinator(fixtures["root"] / "r.sqlite"))


async def test_step_failure_and_timeout_are_sealed_distinctly(fixtures):
    agent = agent_for(fixtures, "g-steps")
    agent.open()
    try:
        put_inbox(agent, job("job-failstep", [{"tool": "fail"}, {"tool": "note", "params": {"text": "never"}}]))
        put_inbox(agent, job("job-timeout1", [{"tool": "slow"}]))
        failed, timed = await agent.run_once()
        assert (failed["status"], failed["reason"]) == ("failed", "step_exited")
        assert [s["outcome"] for s in result_of(agent, "job-failstep")["steps"]] == ["exited", "not_run"]
        assert (timed["status"], timed["reason"]) == ("failed", "step_timeout")
        assert result_of(agent, "job-timeout1")["steps"][0]["effect"] == "uncertain"
    finally:
        agent.close()


@pytest.mark.parametrize("startup_delay", [0, 0.8])
async def test_stop_during_recorded_wait_seals_partial_output(fixtures, startup_delay):
    _script(fixtures["recorder"], RECORDER.replace("stop = False", f"time.sleep({startup_delay})\nstop = False"))
    agent = agent_for(fixtures, "g-steps")
    agent.open()
    try:
        put_inbox(agent, job("job-stopped1", [{"wait_ms": 20_000}, {"tool": "note", "params": {"text": "late"}}],
                             record=True))

        async def request_stop():
            root = agent.jobs / "job-stopped1"
            recording = root / "artifacts" / "recording.txt"
            journal = Journal(root / "journal.jsonl", "")
            while not (recording.is_file() and b"frame\n" in recording.read_bytes() and any(
                event["stage"] == "step_started" and event["kind"] == "wait" for event in journal.read()
            )):
                await asyncio.sleep(0.02)
            (agent.control / "job-stopped1.stop").write_text("stop\n")

        async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
            tasks.create_task(request_stop())
            [stopped] = await agent.run_once()
        result = result_of(agent, "job-stopped1")
        assert (stopped["status"], stopped["reason"]) == ("stopped", "stop_requested")
        assert result["recorder"]["forced"] is False and result["recorder"]["output_bytes"] > 0
        assert "recording.txt" in result["files"]
        assert "note job-stopped1" not in launches(fixtures)
        assert not (agent.control / "job-stopped1.stop").exists()
    finally:
        agent.close()


async def test_revoked_custody_stops_the_job_between_steps(fixtures):
    agent = agent_for(fixtures, "g-revoke")
    agent.open()
    try:
        put_inbox(agent, job("job-revoked1", [{"wait_ms": 300}, {"tool": "note", "params": {"text": "after"}}]))

        async def revoke():
            await asyncio.sleep(0.15)
            [req] = agent.registry.status()["requests"]
            agent.registry.revoke(req["token"])  # `footwork control yield TOKEN` inside the guest

        task = asyncio.create_task(revoke())
        [sealed] = await agent.run_once()
        await task
        assert (sealed["status"], sealed["reason"]) == ("stopped", "custody_revoked")
        assert launches(fixtures) == []
    finally:
        agent.close()


async def test_symlinks_subdirectories_and_unsafe_names_never_enter_a_bundle(fixtures):
    agent = agent_for(fixtures, "g-links")
    agent.open()
    try:
        put_inbox(agent, job("job-symlink1", [{"tool": "symlink"}]))
        [sealed] = await agent.run_once()
        result = result_of(agent, "job-symlink1")
        assert sealed["status"] == "completed"
        assert sorted(result["files"]) == ["ok.txt", "step-00.log"]
        assert {o["name"]: o["reason"] for o in result["omitted"]} == {"leak.txt": "not_regular",
                                                                      "subdir": "not_regular"}
        outbox = agent.outbox / "job-symlink1"
        assert not (outbox / "leak.txt").exists()
        verify_bundle(outbox, job_id="job-symlink1", job_digest=result["job_digest"], guest_id="g-links", boot=None)
    finally:
        agent.close()


# -- evidence ---------------------------------------------------------------------------------

async def test_tampered_truncated_and_unlisted_bundles_fail_verification(fixtures, tmp_path):
    import shutil

    agent = agent_for(fixtures, "g-tamper")
    agent.open()
    try:
        put_inbox(agent, job("job-tamper01", [
            {"tool": "first-frame"}, {"tool": "note", "params": {"text": "evidence"}},
        ], record=True))
        await agent.run_once()
    finally:
        agent.close()
    source = agent.outbox / "job-tamper01"
    result = result_of(agent, "job-tamper01")
    expected = {"job_id": "job-tamper01", "job_digest": result["job_digest"], "guest_id": "g-tamper"}
    verify_bundle(source, boot=None, **expected)

    def mutate(name, fn):
        copy = tmp_path / name
        shutil.copytree(source, copy, symlinks=True)
        fn(copy)
        with pytest.raises(EvidenceError) as err:
            verify_bundle(copy, boot=None, **expected)
        return err.value.code

    assert mutate("flip", lambda d: (d / "note.txt").write_text("evidencE\n")) == "digest_mismatch"
    assert mutate("trunc", lambda d: (d / "recording.txt").write_text("")) == "digest_mismatch"
    assert mutate("extra", lambda d: (d / "extra.txt").write_text("x")) == "unlisted_file"
    assert mutate("gone", lambda d: (d / "note.txt").unlink()) == "unreadable"

    def link(d):
        (d / "note.txt").unlink()
        (d / "note.txt").symlink_to(source / "note.txt")
    assert mutate("link", link) == "unreadable"

    def relabel(d):
        data = json.loads((d / "result.json").read_text())
        data["status"] = "completed"
        data["isolation"] = {"level": "vm"}
        (d / "result.json").write_text(json.dumps(data))
    assert mutate("relabel", relabel) == "digest_mismatch"

    def escape(d):
        bundle = json.loads((d / "bundle.json").read_text())
        bundle["files"].append({"name": "../outside", "bytes": 0, "sha256": "0" * 64})
        (d / "bundle.json").write_text(json.dumps(bundle))
    assert mutate("escape", escape) == "unsafe_entry"
    with pytest.raises(EvidenceError, match="binding_mismatch"):
        verify_bundle(source, boot=None, **(expected | {"job_digest": "f" * 64}))


# -- pool assessment ---------------------------------------------------------------------------

def _identity(fx, guest_id, *, kind, boot, gid=None):
    exchange = fx["root"] / guest_id / "exchange"
    exchange.mkdir(parents=True, exist_ok=True)
    (exchange / "identity.json").write_text(json.dumps({
        "schema": "footwork.worker.identity/1", "guest_id": gid or guest_id, "isolation": kind, "boot": boot,
        "tools": ["note"], "apps": [], "recorder": False}))


def test_pool_refuses_stand_ins_without_flag_and_colliding_or_host_boots(fixtures):
    fx = fixtures
    _identity(fx, "vm-a", kind="vm", boot="boot-a")
    _identity(fx, "vm-b", kind="vm", boot="boot-shared")
    _identity(fx, "vm-c", kind="vm", boot="boot-shared")
    _identity(fx, "vm-d", kind="vm", boot="boot-host")
    _identity(fx, "vm-e", kind="vm", boot="boot-e", gid="vm-x")
    _identity(fx, "vm-f", kind="stand_in", boot="boot-f")
    _identity(fx, "sand", kind="stand_in", boot="boot-host")
    guests = load_pool(pool_file(fx, [("vm-a", "vm"), ("vm-b", "vm"), ("vm-c", "vm"), ("vm-d", "vm"),
                                      ("vm-e", "vm"), ("vm-f", "vm"), ("sand", "stand_in"), ("gone", "vm")]))
    views = {v.guest_id: v for v in assess_pool(guests, host_boot="boot-host", allow_stand_in=False)}
    assert views["vm-a"].eligible and views["vm-a"].statement()["level"] == "operator_declared"
    assert views["vm-b"].refusals == ["shared_boot_identity"] == views["vm-c"].refusals
    assert views["vm-d"].refusals == ["guest_is_host"]
    assert views["vm-e"].refusals == ["identity_mismatch"]
    assert views["vm-f"].refusals == ["isolation_kind_mismatch"]
    assert views["sand"].refusals == ["stand_in_not_allowed"]
    assert views["gone"].refusals == ["guest_unavailable"]
    allowed = {v.guest_id: v for v in assess_pool(guests, host_boot="boot-host", allow_stand_in=True)}
    assert allowed["sand"].eligible and allowed["sand"].statement() == {
        "level": "none", "basis": "stand_in", "note": STAND_IN_NOTE}
    unknown_host = {v.guest_id: v for v in assess_pool(guests, host_boot=None, allow_stand_in=True)}
    assert unknown_host["vm-a"].refusals == ["host_boot_unavailable"]


def test_pool_refuses_shared_exchange_directories(fixtures):
    with pytest.raises(SpecError, match="shared_exchange"):
        from jevdual.workers.spec import parse_pool

        parse_pool({"schema": POOL_SCHEMA, "guests": [
            {"guest_id": "one", "kind": "vm", "exchange": "/tmp/x"},
            {"guest_id": "two", "kind": "vm", "exchange": "/tmp/x/"}]})


# -- end to end with two stand-ins ---------------------------------------------------------------

@pytest.mark.timeout(60)
async def test_two_stand_ins_record_concurrently_and_collect_verified_bundles(fixtures):
    fx = fixtures
    procs = [serve(fx, "g-alpha"), serve(fx, "g-beta")]
    try:
        for gid in ("g-alpha", "g-beta"):
            wait_for(lambda gid=gid: (fx["root"] / gid / "exchange" / "identity.json").exists())
        pool = load_pool(pool_file(fx, [("g-alpha", "stand_in"), ("g-beta", "stand_in")]))
        ledger = Ledger(fx["root"] / "ledger.sqlite")
        jobs = [job(f"job-concur-{g}", [{"tool": "note", "params": {"text": g}}, {"wait_ms": 700}],
                    record=True, guest=f"g-{g}", app="TextEdit") for g in ("alpha", "beta")]

        refused = await Dispatcher(pool, ledger, fx["root"] / "results", host_boot="host").run(jobs, wait=False)
        assert [n["reasons"] for n in refused["not_dispatched"]] == [
            {"g-alpha": ["stand_in_not_allowed"]}, {"g-beta": ["stand_in_not_allowed"]}]
        assert ledger.rows() == []

        dispatcher = Dispatcher(pool, ledger, fx["root"] / "results", allow_stand_in=True, host_boot="host")
        report = await dispatcher.run(jobs, timeout_s=30, poll_s=0.05)
    finally:
        for proc in procs:
            proc.send_signal(signal.SIGTERM)
        for proc in procs:
            proc.communicate(timeout=10)
    assert report["not_dispatched"] == [] and len(report["sent"]) == 2
    collected = {c["guest_id"]: c for c in report["collected"]}
    assert {c["status"] for c in collected.values()} == {"completed"}
    windows = {}
    for gid, item in collected.items():
        assert item["isolation"]["level"] == "none" and item["isolation"]["note"] == STAND_IN_NOTE
        assert {"recording.txt", "note.txt", "recorder.log"} <= set(item["files"])
        result = json.loads((Path(item["path"]) / "result.json").read_text())
        assert result["clock"]["domain"] == "guest_monotonic" and not result["clock"]["boot_changed"]
        events = {e["stage"]: e["mono_ns"] for e in result["events"]}
        windows[gid] = (events["recorder_ready"], events["recorder_stopped"])
    # Stand-ins share this machine's monotonic clock, so their windows are comparable here only.
    (a0, a1), (b0, b1) = windows["g-alpha"], windows["g-beta"]
    assert a0 < b1 and b0 < a1, "the two stand-in recorders never overlapped"
    assert {r["state"] for r in ledger.rows()} == {"collected"}


@pytest.mark.timeout(60)
async def test_crash_mid_recording_is_interrupted_never_rerun_and_blocks_until_recovery(fixtures):
    fx = fixtures
    gid = "g-crash"
    proc = serve(fx, gid)
    wait_for(lambda: (fx["root"] / gid / "exchange" / "identity.json").exists())
    pool = load_pool(pool_file(fx, [(gid, "stand_in")]))
    ledger = Ledger(fx["root"] / "ledger.sqlite")
    dispatcher = Dispatcher(pool, ledger, fx["root"] / "results", allow_stand_in=True, host_boot="host")
    crash_job = job("job-crashed1", [{"tool": "note", "params": {"text": "before"}}, {"wait_ms": 20_000},
                                     {"tool": "note", "params": {"text": "after"}}], record=True)
    await dispatcher.run([crash_job], wait=False)
    journal = fx["root"] / gid / "state" / "jobs" / "job-crashed1" / "journal.jsonl"
    wait_for(lambda: any(e.get("stage") == "step_started" and e.get("index") == 1
                         for e in Journal(journal, "").read()))
    os.kill(proc.pid, signal.SIGKILL)
    proc.communicate(timeout=10)
    events = Journal(journal, "").read()
    recorder_pid = next(e["recorder_pid"] for e in events if e["stage"] == "recorder_started")
    os.kill(recorder_pid, 0)  # the recorder outlived the worker (own session)

    # Restart: the interrupted job is sealed, its recorder stopped, nothing runs again.
    restart = serve(fx, gid, once=True)
    out, err = restart.communicate(timeout=30)
    assert restart.returncode == 0, err
    ready = json.loads(out.splitlines()[0])
    assert [r["status"] for r in ready["recovered"]] == ["interrupted"]
    assert launches(fx).count("note job-crashed1") == 1 and launches(fx).count("recorder job-crashed1") == 1
    with pytest.raises(ProcessLookupError):
        for _ in range(100):
            os.kill(recorder_pid, 0)
            await asyncio.sleep(0.02)

    report = await dispatcher.run([], wait=False)
    [collected] = report["collected"]
    assert collected["status"] == "interrupted"
    result = json.loads((Path(collected["path"]) / "result.json").read_text())
    assert result["last_stage"] == "step_started" and result["executed"] is True
    assert result["recorder"]["possibly_running"] is True and result["recorder"]["stopped_on_recovery"] is True
    assert "recording.txt" in collected["files"] and "note.txt" in collected["files"]
    assert "custody_note" in result

    # No resend, from this dispatcher or a restarted one.
    again = await Dispatcher(pool, ledger, fx["root"] / "results", allow_stand_in=True,
                             host_boot="host").run([crash_job], wait=False)
    assert again["not_dispatched"] == [{"job_id": "job-crashed1", "reasons": ["already_dispatched"]}]
    assert not (fx["root"] / gid / "exchange" / "inbox" / "job-crashed1.json").exists()

    # The orphaned desktop custody refuses the next job until an operator recovers it.
    agent = agent_for(fx, gid)
    agent.open()
    try:
        put_inbox(agent, job("job-afterkil", [{"tool": "note", "params": {"text": "next"}}]))
        [blocked] = await agent.run_once()
        assert blocked["reason"] == "custody_unavailable"
        with pytest.raises(SpecError, match="recovery_unconfirmed"):
            agent.recover_custody("job-crashed1", input_cleaned=True, recorder_stopped=False)
        agent.recover_custody("job-crashed1", input_cleaned=True, recorder_stopped=True)
        put_inbox(agent, job("job-recovrd1", [{"tool": "note", "params": {"text": "next"}}]))
        [ok] = await agent.run_once()
        assert ok["status"] == "completed"
    finally:
        agent.close()


async def test_dispatcher_restart_settles_sends_and_never_rewrites_the_inbox(fixtures):
    fx = fixtures
    agent = agent_for(fx, "g-resend")
    agent.open()
    agent.close()
    pool = load_pool(pool_file(fx, [("g-resend", "stand_in")]))
    ledger = Ledger(fx["root"] / "ledger.sqlite")
    first = Dispatcher(pool, ledger, fx["root"] / "results", allow_stand_in=True, host_boot="host")
    sent_job = job("job-sentonce", [{"tool": "note", "params": {"text": "x"}}])
    await first.run([sent_job], wait=False)
    inbox_file = agent.inbox / "job-sentonce.json"
    before = inbox_file.stat()

    # Crash windows: ledger says sending, but the file did or did not appear.
    ledger.begin_send("job-neversnt", "g-resend", "d" * 64, None)
    ledger.begin_send("job-landed01", "g-resend", "e" * 64, None)
    (agent.inbox / "job-landed01.json").write_text("{}")
    restarted = Dispatcher(pool, ledger, fx["root"] / "results", allow_stand_in=True, host_boot="host")
    settled = {s["job_id"]: s["state"] for s in restarted.reconcile()}
    assert settled == {"job-neversnt": "not_sent", "job-landed01": "sent"}
    report = await restarted.run([sent_job], wait=False)
    assert report["not_dispatched"] == [{"job_id": "job-sentonce", "reasons": ["already_dispatched"]}]
    after = inbox_file.stat()
    assert (before.st_ino, before.st_mtime_ns) == (after.st_ino, after.st_mtime_ns)
    with pytest.raises(SpecError, match="not_in_flight"):
        restarted.stop("job-neversnt")
    assert restarted.stop("job-sentonce")["stop_requested"]


async def test_collect_quarantines_a_tampered_outbox(fixtures):
    fx = fixtures
    agent = agent_for(fx, "g-quar")
    agent.open()
    pool = load_pool(pool_file(fx, [("g-quar", "stand_in")]))
    ledger = Ledger(fx["root"] / "ledger.sqlite")
    dispatcher = Dispatcher(pool, ledger, fx["root"] / "results", allow_stand_in=True, host_boot="host")
    try:
        await dispatcher.run([job("job-quarant1", [{"tool": "note", "params": {"text": "x"}}])], wait=False)
        await agent.run_once()
    finally:
        agent.close()
    (agent.outbox / "job-quarant1" / "note.txt").write_text("swapped\n")
    report = await dispatcher.run([], wait=False)
    assert report["collected"] == [{"job_id": "job-quarant1", "guest_id": "g-quar", "status": "verify_failed",
                                    "reason": "digest_mismatch"}]
    assert (fx["root"] / "results" / "g-quar" / "job-quarant1.rejected").is_dir()
    assert not (fx["root"] / "results" / "g-quar" / "job-quarant1").exists()


def test_documented_examples_parse(tmp_path):
    from jevdual.workers.cli import prepare
    from jevdual.workers.spec import parse_pool

    examples = Path(__file__).resolve().parents[1] / "docs" / "workers"
    for name in ("guest-macos.example.json", "guest-linux.example.json"):
        manifest = parse_manifest(json.loads((examples / name).read_text()), check_paths=False)
        assert manifest.isolation == "vm" and manifest.recorder is not None
    parse_pool(json.loads((examples / "pool.example.json").read_text()))
    out = prepare(examples / "job.example.json", tmp_path)
    mac = parse_manifest(json.loads((examples / "guest-macos.example.json").read_text()), check_paths=False)
    parse_job(json.loads(Path(out["path"]).read_text()), mac)


@pytest.mark.parametrize("codes", [0, "255", None, [], [True], [-1], [256], [1.0], [1, 1], list(range(9))])
def test_recorder_exit_contract_is_explicit_and_bounded(fixtures, codes):
    raw = manifest_dict(fixtures, "g-codes")
    assert parse_manifest(raw).recorder.stop_exit_codes == (0,)
    raw["recorder"]["stop_exit_codes"] = codes
    with pytest.raises(SpecError, match="invalid_stop_codes"):
        parse_manifest(raw)


@pytest.mark.parametrize(("codes", "accepted"), [([0], False), ([0, 255], True)])
async def test_recorder_only_accepts_declared_stop_status(fixtures, codes, accepted):
    slow_start = RECORDER.replace("stop = False", "time.sleep(0.6)\nstop = False")
    _script(fixtures["recorder"], slow_start + "\nsys.exit(255)\n")
    manifest = manifest_dict(fixtures, "g-signal")
    manifest["recorder"].update(stop_exit_codes=codes, settle_ms=250)
    agent = agent_for(fixtures, "g-signal", recorder=manifest["recorder"])
    agent.open()
    try:
        key = "job-sigint"
        put_inbox(agent, job(key, [{"tool": "first-frame"}], record=True))
        [sealed] = await agent.run_once()
        result = result_of(agent, key)
        assert sealed["status"] == result["status"] == ("completed" if accepted else "failed")
        assert result["recorder"]["stop_requested"] is True
        assert result["steps"][0]["exit_code"] == 0
        assert result["recorder"]["expected_exit"] is accepted
        assert result["recorder"]["exit_code"] == 255
        assert "recording.txt" in result["files"]
        assert not await agent.run_once()
    finally:
        agent.close()


async def test_shared_ledger_excludes_other_pools_including_stop_and_wait(fixtures):
    ledger = Ledger(fixtures["root"] / "shared.sqlite")
    other = agent_for(fixtures, "g-remote")
    other.open()
    other.close()
    (other.inbox / ".job-remote-a.sending").write_text("untouched")
    ledger.begin_send("job-remote-a", "g-remote", "e" * 64, None)
    ledger.begin_send("job-remote-b", "g-remote", "f" * 64, None)
    ledger.set("job-remote-b", state="sent")
    before = ledger.rows()
    agent = agent_for(fixtures, "g-local")
    agent.open()
    try:
        pool = load_pool(pool_file(fixtures, [("g-local", "stand_in")]))
        dispatcher = Dispatcher(pool, ledger, fixtures["root"] / "results", allow_stand_in=True, host_boot="host")
        assert dispatcher.reconcile() == []
        assert dispatcher.collect() == []
        with pytest.raises(SpecError, match="unknown_guest"):
            dispatcher.stop("job-remote-b")
        assert ledger.rows() == before
        assert (other.inbox / ".job-remote-a.sending").read_text() == "untouched"
        assert not (other.control / "job-remote-b.stop").exists()
        task = job("job-local-1", [{"tool": "note", "params": {"text": "hello"}}])
        report = await dispatcher.run([task], wait=False)
        assert report["in_flight"] == [{"job_id": "job-local-1", "guest_id": "g-local"}]
        [result] = await agent.run_once()
        assert result["status"] == "completed"
        report = await asyncio.wait_for(dispatcher.run([], timeout_s=60), 5)
        assert report["in_flight"] == []
        assert [r["job_id"] for r in report["collected"]] == ["job-local-1"]
        assert ledger.rows("sending", "sent") == before
    finally:
        agent.close()
