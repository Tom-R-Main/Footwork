"""The guest-side recording worker: one job at a time, under exclusive guest-local custody.

Runs inside an operator-provisioned guest. It reads prepared jobs from the guest's exchange
directory, takes ``desktop`` and ``worker/recorder`` custody through the guest's own coordination
registry before any tool runs, journals every stage against the guest's boot identity and
monotonic clock, and seals a digest-bound bundle into the exchange outbox.

It never opens a socket, never runs a shell, and never runs a job twice: a job whose journal
exists is never executed again, and a job interrupted by a crash is sealed ``interrupted`` on the
next start while its desktop custody stays orphaned until an operator recovers it. A job task
that is cancelled settles in place: it stops what it started, ends every grant it issued, and
releases custody only when no step was cut off mid-run; otherwise it abandons the custody family
for the same explicit recovery.
"""

from __future__ import annotations

import asyncio
import contextlib
import fcntl
import json
import os
import platform
import re
import shutil
import signal
import sqlite3
import subprocess
import time
from pathlib import Path
from typing import Any

from ..artifacts import ArtifactError, read_regular
from ..coordination import GRANT_ENV, CoordinationError, Coordinator, desktop_id
from .evidence import seal_bundle, write_json_atomic
from .spec import (
    IDENTITY_SCHEMA,
    RESULT_SCHEMA,
    STAND_IN_NOTE,
    VM_NOTE,
    GuestManifest,
    SpecError,
    job_digest,
    parse_job,
    safe_name,
)

MAX_JOB_FILE = 64 * 1024
_JOB_FILE = re.compile(r"([a-z0-9][a-z0-9-]{7,63})\.json\Z")
_PLACEHOLDER = re.compile(r"\{([a-z][a-z0-9_]*)\}")
_POLL = 0.02


def _now() -> dict:
    return {"mono_ns": time.monotonic_ns(), "wall_ns": time.time_ns()}


def _process_start(pid: int) -> float | None:
    import psutil

    try:
        return psutil.Process(pid).create_time()
    except (psutil.Error, OSError, ValueError):
        return None


def isolation_statement(kind: str) -> dict:
    if kind == "stand_in":
        return {"level": "none", "basis": "stand_in", "note": STAND_IN_NOTE}
    return {"level": "operator_declared", "basis": "vm", "note": VM_NOTE}


class Journal:
    """Append-only, fsynced stage log for one job; the only record that a stage happened."""

    def __init__(self, path: Path, boot: str):
        self.path, self.boot = path, boot

    def append(self, stage: str, **data: Any) -> dict:
        event = {"stage": stage, **_now(), "boot": self.boot, "pid": os.getpid(), **data}
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(event, sort_keys=True) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        return event

    def read(self) -> list[dict]:
        events = []
        try:
            lines = self.path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return events
        for line in lines:
            try:
                events.append(json.loads(line))
            except ValueError:
                events.append({"stage": "corrupt_line"})  # a torn final write after a crash
        return events


class _Live:
    """What one job has running now, so an interruption can settle it without awaiting again."""

    def __init__(self) -> None:
        self.step: dict | None = None  # the tool step in flight: index, proc, grant, settled, signalled
        self.recorder: dict | None = None  # the recorder from the moment it is spawned
        self.steps: list[dict] = []
        #: a step was cut off, or a loan could not be settled clean: input state is unknown
        self.uncertain = False


_DIGEST = re.compile(r"[0-9a-f]{64}\Z")


class GuestAgent:
    def __init__(self, manifest: GuestManifest, *, registry: Coordinator | None = None, boot: str | None = None):
        self.m = manifest
        if registry is not None and manifest.isolation != "stand_in":
            raise SpecError("registry_override_refused",
                            "a separate registry is only for stand-ins; a VM guest uses its own default registry")
        self.registry = registry
        self._boot = boot
        self.exchange, self.state = manifest.exchange, manifest.state
        self.inbox, self.claimed = self.exchange / "inbox", self.exchange / "claimed"
        self.outbox, self.control = self.exchange / "outbox", self.exchange / "control"
        self.jobs = self.state / "jobs"
        self._lock = None
        self.stop_all = False

    # -- lifecycle -------------------------------------------------------------------------
    @property
    def boot(self) -> str:
        if self._boot is None:
            from ..platform_identity import boot_identity

            try:
                self._boot = boot_identity()
            except Exception as exc:
                raise SpecError("boot_identity_unavailable", "the guest's kernel boot identity is required "
                                "as its clock domain and is never synthesized") from exc
        return self._boot

    def open(self) -> dict:
        for path in (self.inbox, self.claimed, self.outbox, self.control):
            path.mkdir(parents=True, exist_ok=True)
        self.jobs.mkdir(parents=True, exist_ok=True, mode=0o700)
        # Held for the agent's lifetime; released by close() or process exit.
        self._lock = open(self.state / "agent.lock", "a+")  # noqa: SIM115
        try:
            fcntl.flock(self._lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            self._lock.close()
            self._lock = None
            raise SpecError("agent_running", "another worker agent holds this guest's state directory") from exc
        if self.registry is None:
            self.registry = Coordinator()
        recovered = self.recover_interrupted()
        identity = self.publish_identity()
        return {"identity": identity, "recovered": recovered}

    def close(self) -> None:
        if self._lock is not None:
            self._lock.close()
            self._lock = None

    def publish_identity(self) -> dict:
        identity = {
            "schema": IDENTITY_SCHEMA, "guest_id": self.m.guest_id, "isolation": self.m.isolation,
            "isolation_statement": isolation_statement(self.m.isolation), "boot": self.boot,
            "desktop": desktop_id(), "platform": platform.system().lower(), "agent_pid": os.getpid(),
            "published": _now(), "manifest_digest": self.m.digest, "apps": list(self.m.apps),
            "tools": sorted(self.m.tools), "recorder": self.m.recorder is not None,
            "limits": dict(self.m.limits),
        }
        write_json_atomic(self.exchange / "identity.json", identity)
        return identity

    # -- recovery --------------------------------------------------------------------------
    def recover_interrupted(self) -> list[dict]:
        """Seal every job whose journal never reached ``sealed``; execute nothing again."""
        recovered = []
        for claimed in sorted(self.claimed.glob("*.json")):
            match = _JOB_FILE.fullmatch(claimed.name)
            if match and not (self.jobs / match.group(1)).exists():
                # Claimed but no journal: nothing ran. Still not executed automatically.
                job_id = match.group(1)
                job_dir = self.jobs / job_id
                job_dir.mkdir(mode=0o700)
                journal = Journal(job_dir / "journal.jsonl", self.boot)
                job, digest_, evidence = self._claimed_evidence(job_id, [])
                journal.append("claimed", recovered=True, claim_evidence=evidence,
                               **({"job_digest": digest_} if digest_ else {}))
                recovered.append(self._seal(job_id, job, digest_, journal, status="interrupted",
                                            reason="claimed_before_journal", executed=False,
                                            claim_evidence=evidence))
        for job_dir in sorted(p for p in self.jobs.iterdir() if p.is_dir()):
            journal = Journal(job_dir / "journal.jsonl", self.boot)
            events = journal.read()
            stages = [e.get("stage") for e in events]
            if "sealed" in stages:
                continue
            job_id = job_dir.name
            if (self.outbox / job_id).exists():
                journal.append("sealed", recovered=True)
                continue
            last = next((s for s in reversed(stages) if s not in {"corrupt_line"}), "none")
            recorder = self._stop_orphan_recorder(events, journal)
            claim_token = next((e.get("claim_token") for e in events if e.get("stage") == "custody_acquired"), None)
            job, digest_, evidence = self._claimed_evidence(job_id, events)
            executed = any(s in {"recorder_started", "step_started"} for s in stages)
            stage = self._lent_stage(events)
            journal.append("interrupted", last_stage=last)
            recovered.append(self._seal(
                job_id, job, digest_, journal, status="interrupted", reason="worker_exited_during_job",
                executed=executed, recorder=recorder, custody_token=claim_token, last_stage=last,
                stage_process=stage, claim_evidence=evidence,
                custody_note=("desktop custody stays orphaned until an operator checks held input and runs "
                              "`worker guest recover`") if claim_token and "custody_released" not in stages else None))
        return recovered

    def _stop_orphan_recorder(self, events: list[dict], journal: Journal) -> dict | None:
        started = next((e for e in events if e.get("stage") == "recorder_started"), None)
        if started is None or any(e.get("stage") == "recorder_stopped" for e in events):
            return None
        pid, born = started.get("recorder_pid"), started.get("recorder_create_time")
        info = {"pid": pid, "possibly_running": False, "stopped_on_recovery": False}
        if isinstance(pid, int) and born is not None and _process_start(pid) == born:
            # Same pid and kernel start time: the recorder this guest started is still running.
            info["possibly_running"] = True
            sig = signal.SIGINT if (self.m.recorder and self.m.recorder.stop_signal == "SIGINT") else signal.SIGTERM
            with contextlib.suppress(OSError):
                os.killpg(pid, sig)
            deadline = time.monotonic() + (self.m.recorder.stop_timeout_s if self.m.recorder else 5)
            while time.monotonic() < deadline and _process_start(pid) == born:
                time.sleep(_POLL)
            if _process_start(pid) == born:
                with contextlib.suppress(OSError):
                    os.killpg(pid, signal.SIGKILL)
                info["forced"] = True
            info["stopped_on_recovery"] = _process_start(pid) != born
            journal.append("recorder_stopped", on_recovery=True, forced=info.get("forced", False))
        return info

    @staticmethod
    def _lent_stage(events: list[dict]) -> dict | None:
        """A stage that held lent custody when the agent died. It is reported, never signalled: the
        grant died with the agent's claim, so the stage is fenced at its next checkpoint."""
        lent = [e for e in events if e.get("stage") == "custody_lent"]
        if not lent or any(e.get("stage") == "custody_returned" and e.get("index") == lent[-1].get("index")
                           for e in events):
            return None
        pid, born = lent[-1].get("stage_pid"), lent[-1].get("stage_create_time")
        running = isinstance(pid, int) and born is not None and _process_start(pid) == born
        return {"index": lent[-1].get("index"), "pid": pid, "possibly_running": running}

    def _claimed_evidence(self, job_id: str, events: list[dict]) -> tuple[dict | None, str, str]:
        """The job, digest and evidence verdict an interrupted job is sealed with.

        The digest the journal recorded at claim time is authoritative. Without one, the digest is
        rebuilt only from a claimed file that reads back regular and bounded, parses as a job for this
        guest and names this job id; anything else seals with no digest, so the host cannot match it to
        a dispatched job. The claimed file's own content (its label) is used only when it matches."""
        journaled = {e.get("job_digest") for e in events if e.get("stage") == "claimed" and e.get("job_digest")}
        if len(journaled) > 1 or any(not isinstance(d, str) or not _DIGEST.fullmatch(d) for d in journaled):
            return None, "", "journal_conflict"
        recorded = next(iter(journaled), "")
        path = self.claimed / f"{job_id}.json"
        if not path.exists() and not path.is_symlink():
            return None, recorded, "missing"
        try:
            raw = json.loads(read_regular(path, limit=MAX_JOB_FILE))
        except (ArtifactError, ValueError, OSError):
            return None, recorded, "unreadable"
        if not isinstance(raw, dict):
            return None, recorded, "unreadable"
        if raw.get("job_id") != job_id:
            return None, recorded, "wrong_job"
        try:
            parse_job(raw, self.m)
        except SpecError:
            return None, recorded, "invalid"
        found = job_digest(raw)
        if recorded and found != recorded:
            return None, recorded, "digest_mismatch"
        return raw, found, "valid"

    def recover_custody(self, job_id: str, *, input_cleaned: bool, recorder_stopped: bool) -> dict:
        """Release an interrupted job's orphaned custody after the operator's explicit checks."""
        if not input_cleaned or not recorder_stopped:
            raise SpecError("recovery_unconfirmed", "recovery requires --input-cleaned and --recorder-stopped")
        if not safe_name(job_id) or not _JOB_FILE.fullmatch(f"{job_id}.json"):
            raise SpecError("invalid_job_id", "job id")
        journal = Journal(self.jobs / job_id / "journal.jsonl", self.boot)
        events = journal.read()
        if not any(e.get("stage") in {"interrupted", "custody_abandoned"} for e in events):
            raise SpecError("not_interrupted", "only an interrupted job's custody, or custody a stage left "
                            "held, can be recovered")
        tokens = {e.get("claim_token") for e in events if e.get("stage") == "custody_acquired"}
        if len(tokens) != 1 or not isinstance(token := next(iter(tokens)), str) or not token:
            raise SpecError("no_custody", "this job never acquired exactly one custody request")
        assert self.registry is not None
        owner = f"worker:{self.m.guest_id}:{job_id}"
        parent = next((r for r in self.registry.status()["requests"] if r["token"] == token), None)
        if parent is not None and parent["owner"] != owner:
            # Recovery acts only on this guest's own request for this job, never another owner's orphan.
            raise SpecError("custody_owner_mismatch", "the journaled custody belongs to another owner")
        try:
            # The job's own request and any stage request borrowed under it go together, or not at all.
            released = self.registry.recover_with_borrowers(token)
        except CoordinationError as exc:
            raise SpecError("custody_not_orphaned", str(exc)) from exc
        parent_recovered = token in released
        stage_requests = sum(1 for t in released if t != token)
        journal.append("custody_recovered", claim_token=token, parent_recovered=parent_recovered,
                       stage_requests=stage_requests)
        return {"job_id": job_id, "recovered_token": token, "parent_recovered": parent_recovered,
                "stage_requests": stage_requests}

    # -- intake ----------------------------------------------------------------------------
    def stop_requested(self, job_id: str) -> bool:
        return self.stop_all or (self.control / f"{job_id}.stop").exists()

    def take_next(self) -> str | None:
        for path in sorted(self.inbox.iterdir(), key=lambda p: p.name):
            match = _JOB_FILE.fullmatch(path.name)
            if not match:
                continue
            job_id = match.group(1)
            if (self.jobs / job_id).exists() or (self.claimed / path.name).exists():
                # Seen before: never executed again. Keep it aside for the operator.
                with contextlib.suppress(OSError):
                    os.replace(path, self.claimed / f"{path.name}.duplicate-{time.time_ns()}")
                continue
            try:
                os.rename(path, self.claimed / path.name)  # the claim; one agent wins
            except OSError:
                continue
            return job_id
        return None

    async def run_once(self) -> list[dict]:
        results = []
        while not self.stop_all and (job_id := self.take_next()) is not None:
            results.append(await self.run_job(job_id))
        return results

    async def serve(self, *, poll_s: float = 0.5, max_jobs: int | None = None) -> list[dict]:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            with contextlib.suppress(NotImplementedError, RuntimeError):
                loop.add_signal_handler(sig, self._request_stop_all)
        results: list[dict] = []
        while not self.stop_all and (max_jobs is None or len(results) < max_jobs):
            job_id = self.take_next()
            if job_id is None:
                self.publish_identity()
                await asyncio.sleep(poll_s)
                continue
            results.append(await self.run_job(job_id))
        return results

    def _request_stop_all(self) -> None:
        self.stop_all = True

    # -- one job ---------------------------------------------------------------------------
    async def run_job(self, job_id: str) -> dict:
        job_dir = self.jobs / job_id
        job_dir.mkdir(mode=0o700)  # exclusive: a second run of this id fails here
        journal = Journal(job_dir / "journal.jsonl", self.boot)
        artifacts = job_dir / "artifacts"
        artifacts.mkdir(mode=0o700)
        claimed = self.claimed / f"{job_id}.json"
        try:
            # Never follows a planted symlink, bounded, and refuses a file changing under the read.
            raw = json.loads(read_regular(claimed, limit=MAX_JOB_FILE))
        except (ArtifactError, ValueError) as exc:
            journal.append("claimed")
            journal.append("refused", reason="job_unreadable")
            return self._seal(job_id, None, "", journal, status="refused", reason="job_unreadable",
                              detail=str(exc)[:200])
        digest_ = job_digest(raw) if isinstance(raw, dict) else ""
        journal.append("claimed", job_digest=digest_)
        try:
            job = parse_job(raw, self.m)
            if job["job_id"] != job_id:
                raise SpecError("job_id_mismatch", "file name and job_id differ")
        except SpecError as exc:
            journal.append("refused", reason=exc.code)
            return self._seal(job_id, raw if isinstance(raw, dict) else None, digest_, journal, status="refused",
                              reason=exc.code, detail=exc.detail)
        journal.append("validated")
        from ..point_drag import app_claim_resources

        resources = ["desktop", "worker/recorder", f"worker/guest/{self.m.guest_id}"]
        if job.get("app"):
            resources = sorted(set(resources) | set(app_claim_resources(job["app"])))
        assert self.registry is not None
        claim = self.registry.claim(f"worker:{self.m.guest_id}:{job_id}", resources,
                                    timeout=self.m.limits["custody_wait_s"])
        try:
            await claim.__aenter__()
        except CoordinationError as exc:
            journal.append("refused", reason="custody_unavailable")
            return self._seal(job_id, job, digest_, journal, status="refused", reason="custody_unavailable",
                              detail=str(exc)[:300])
        except BaseException as exc:
            # Interrupted while waiting: the claim withdrew its own request; nothing ran.
            self._seal_interrupted(job_id, job, digest_, journal, _Live(), exc, custody=None)
            raise
        journal.append("custody_acquired", claim_token=claim.token, resources=resources, desktop=claim.desktop)
        live = _Live()
        try:
            outcome = await self._execute(job, claim, journal, artifacts, live)
        except BaseException as exc:
            # Cancelled or failed mid-job. _execute has already stopped what it started and ended every
            # grant; custody is released only when nothing was cut off mid-run.
            custody = self._settle_custody(claim, journal, abandon=live.uncertain)
            self._seal_interrupted(job_id, job, digest_, journal, live, exc, custody=custody)
            raise
        abandon = bool(outcome.pop("abandon_custody", False))
        # A stage left lent custody held, so its input state is unknown: keep the whole family
        # orphaned until an operator checks the guest and recovers it.
        if self._settle_custody(claim, journal, abandon=abandon) == "abandoned":
            outcome["custody_note"] = ("a stage left lent desktop custody held; it stays orphaned until an "
                                       "operator checks held input and runs `worker guest recover`")
        return self._seal(job_id, job, digest_, journal, **outcome)

    @staticmethod
    def _settle_custody(claim, journal: Journal, *, abandon: bool) -> str:
        """Release the job's claim, or abandon it to explicit recovery; never raises past the decision."""
        if not abandon:
            try:
                claim.close()
            except (CoordinationError, sqlite3.Error, OSError):
                # The row may still exist with this process's lock gone: the registry orphans it, and
                # the journal must say so rather than claim a release.
                abandon = True
        if abandon:
            claim.abandon()
        with contextlib.suppress(OSError):
            if abandon:
                journal.append("custody_abandoned", claim_token=claim.token)
            else:
                journal.append("custody_released")
        return "abandoned" if abandon else "released"

    def _seal_interrupted(self, job_id: str, job: dict, digest_: str, journal: Journal, live: _Live,
                          exc: BaseException, *, custody: str | None) -> None:
        """Seal a job whose task ended under it, before the interruption propagates. If sealing fails the
        journal stays unsealed and the next start seals it; nothing is executed again either way."""
        reason = "worker_cancelled" if isinstance(exc, asyncio.CancelledError) else "worker_error"
        steps = list(live.steps)
        for index in range(len(steps), len(job["steps"])):
            steps.append({"index": index, "outcome": "not_run"})
        with contextlib.suppress(Exception):
            events = journal.read()
            stages = [e.get("stage") for e in events]
            journal.append("interrupted", reason=reason, error=type(exc).__name__,
                           last_stage=next((s for s in reversed(stages) if s != "corrupt_line"), "none"))
            self._seal(job_id, job, digest_, journal, status="interrupted", reason=reason,
                       executed=any(s in {"recorder_started", "step_started"} for s in stages), steps=steps,
                       recorder=self._recorder_summary(live.recorder) if live.recorder else None,
                       custody=custody,
                       custody_note=("a step was cut off holding desktop custody; it stays orphaned until an "
                                     "operator checks held input and runs `worker guest recover`")
                       if custody == "abandoned" else None)

    async def _execute(self, job: dict, claim, journal: Journal, artifacts: Path, live: _Live) -> dict:
        job_id = job["job_id"]
        deadline = time.monotonic() + job.get("max_seconds", self.m.limits["max_job_seconds"])
        recorder = None
        steps = live.steps
        status, reason, abandon = "completed", None, False
        try:
            if job.get("record"):
                recorder = await self._start_recorder(job, journal, artifacts, live)
                if recorder.get("error"):
                    return {"status": "failed", "reason": recorder["error"], "steps": steps,
                            "recorder": self._recorder_summary(recorder)}
            for index, step in enumerate(job["steps"]):
                if self.stop_requested(job_id):
                    status, reason = "stopped", "stop_requested"
                    break
                if time.monotonic() >= deadline:
                    status, reason = "failed", "job_deadline"
                    break
                try:
                    claim.check()
                except CoordinationError:
                    status, reason = "stopped", "custody_revoked"
                    break
                if recorder is not None and recorder["proc"].poll() is not None:
                    status, reason = "failed", "recorder_exited"
                    break
                record = await self._run_step(index, step, job, journal, artifacts, deadline, claim, live)
                steps.append(record)
                if record.get("custody_left_held"):
                    status, reason, abandon = "failed", "stage_custody_left_held", True
                    break
                if record["outcome"] == "custody_revoked":
                    status, reason = "stopped", "custody_revoked"
                    break
                if record["outcome"] == "stopped":
                    status, reason = "stopped", "stop_requested"
                    break
                if record["outcome"] == "timeout" and record.get("kind") == "wait":
                    status, reason = "failed", "job_deadline"
                    break
                if record["outcome"] != "exited" or record.get("exit_code") != 0:
                    status, reason = "failed", f"step_{record['outcome']}"
                    break
            summary = None
            if recorder is not None and "proc" in recorder:
                summary = await self._stop_recorder(recorder, journal, artifacts)
        except BaseException:
            # Never await again here: a second cancellation must not leave the recorder running.
            if live.recorder is not None and not live.recorder.get("stopped"):
                self._halt_recorder(live.recorder, journal)
            raise
        for index in range(len(steps), len(job["steps"])):
            steps.append({"index": index, "outcome": "not_run"})
        if status == "completed" and summary is not None:
            if summary["forced"]:
                status, reason = "failed", "recorder_forced"
            elif not summary["stop_requested"]:
                status, reason = "failed", "recorder_exited"
            elif not summary["expected_exit"]:
                status, reason = "failed", "recorder_stop_failed"
            elif not summary.get("output_bytes"):
                status, reason = "failed", "recorder_no_output"
        return {"status": status, "reason": reason, "steps": steps, "recorder": summary,
                **({"abandon_custody": True} if abandon else {})}

    def _env(self, job_id: str, artifacts: Path) -> dict[str, str]:
        env = {"PATH": "/usr/bin:/bin", **self.m.env}
        env.update({"FOOTWORK_WORKER_JOB_ID": job_id, "FOOTWORK_WORKER_ARTIFACTS": str(artifacts),
                    "FOOTWORK_WORKER_GUEST": self.m.guest_id})
        return env

    @staticmethod
    def _render(argv: tuple[str, ...], values: dict[str, str]) -> list[str]:
        return [argv[0], *(_PLACEHOLDER.sub(lambda m: values[m.group(1)], a) for a in argv[1:])]

    def _spawn(self, argv: list[str], job_id: str, artifacts: Path, log_name: str,
               extra_env: dict[str, str] | None = None) -> subprocess.Popen:
        env = self._env(job_id, artifacts) | (extra_env or {})
        with open(artifacts / log_name, "ab") as log:  # the child keeps its own descriptor
            # start_new_session makes the child its own process group and session leader: a lent
            # grant binds to exactly that group, which no other process can join.
            return subprocess.Popen(argv, shell=False, env=env, cwd=artifacts,
                                    stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                    start_new_session=True, close_fds=True)

    async def _start_recorder(self, job: dict, journal: Journal, artifacts: Path, live: _Live) -> dict:
        rec = self.m.recorder
        assert rec is not None
        output = artifacts / rec.output
        argv = self._render(rec.argv, {"artifact_dir": str(artifacts), "job_id": job["job_id"],
                                       "output": str(output), "app": job.get("app") or ""})
        try:
            proc = self._spawn(argv, job["job_id"], artifacts, "recorder.log")
        except OSError:
            journal.append("recorder_failed", reason="spawn_failed")
            return {"error": "recorder_spawn_failed"}
        # Visible to the interruption path before anything else can fail or await.
        live.recorder = recorder = {"proc": proc, "output": output}
        born = _process_start(proc.pid)
        started = journal.append("recorder_started", recorder_pid=proc.pid, recorder_create_time=born)
        recorder["started_mono_ns"] = started["mono_ns"]
        await asyncio.sleep(rec.settle_ms / 1000)
        if proc.poll() is not None:
            recorder["stopped"] = True
            journal.append("recorder_stopped", exit_code=proc.returncode, early=True)
            return {"error": "recorder_exited_early", "exit_code": proc.returncode,
                    "started_mono_ns": started["mono_ns"]}
        journal.append("recorder_ready")
        return recorder

    def _recorder_stopped(self, recorder: dict, journal: Journal, *, requested: bool, forced: bool,
                          **extra: Any) -> dict:
        rec = self.m.recorder
        assert rec is not None
        proc: subprocess.Popen = recorder["proc"]
        recorder["stopped"] = True
        expected = requested and not forced and proc.returncode in rec.stop_exit_codes
        stopped = journal.append("recorder_stopped", exit_code=proc.returncode, forced=forced,
                                 stop_requested=requested, expected_exit=expected, **extra)
        size = None
        with contextlib.suppress(OSError):
            if recorder["output"].is_file() and not recorder["output"].is_symlink():
                size = recorder["output"].stat().st_size
        recorder.update(stopped_mono_ns=stopped["mono_ns"], exit_code=proc.returncode, forced=forced,
                        output_bytes=size, stop_requested=requested, expected_exit=expected)
        return self._recorder_summary(recorder)

    async def _stop_recorder(self, recorder: dict, journal: Journal, artifacts: Path) -> dict:
        rec = self.m.recorder
        assert rec is not None
        proc: subprocess.Popen = recorder["proc"]
        forced = requested = False
        if proc.poll() is None:
            with contextlib.suppress(OSError):
                os.killpg(proc.pid, getattr(signal, rec.stop_signal))
                requested = recorder["stop_signalled"] = True
            deadline = time.monotonic() + rec.stop_timeout_s
            while proc.poll() is None and time.monotonic() < deadline:
                await asyncio.sleep(_POLL)
            if proc.poll() is None:
                forced = True
                with contextlib.suppress(OSError):
                    os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
        return self._recorder_stopped(recorder, journal, requested=requested, forced=forced)

    def _halt_recorder(self, recorder: dict, journal: Journal) -> None:
        """Stop the recorder without awaiting, for a job whose task is being torn down. Bounded by the
        manifest's stop timeout; always journals the stop so recovery never signals a reused pid."""
        rec = self.m.recorder
        assert rec is not None
        proc: subprocess.Popen = recorder["proc"]
        requested, forced = bool(recorder.get("stop_signalled")), False
        if proc.poll() is None:
            if not requested:
                with contextlib.suppress(OSError):
                    os.killpg(proc.pid, getattr(signal, rec.stop_signal))
                    requested = True
            deadline = time.monotonic() + rec.stop_timeout_s
            while proc.poll() is None and time.monotonic() < deadline:
                time.sleep(_POLL)
            if proc.poll() is None:
                forced = True
                with contextlib.suppress(OSError):
                    os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()
        recorder["stopped"] = True
        with contextlib.suppress(OSError):
            self._recorder_stopped(recorder, journal, requested=requested, forced=forced, interrupted=True)

    @staticmethod
    def _recorder_summary(recorder: dict) -> dict:
        return {k: v for k, v in recorder.items() if k not in {"proc", "output", "stopped", "stop_signalled"}} | (
            {"output": recorder["output"].name} if "output" in recorder else {})

    async def _run_step(self, index: int, step: dict, job: dict, journal: Journal, artifacts: Path,
                        deadline: float, claim=None, live: _Live | None = None) -> dict:
        job_id = job["job_id"]
        live = live if live is not None else _Live()
        if "wait_ms" in step:
            start = journal.append("step_started", index=index, kind="wait", wait_ms=step["wait_ms"])
            end_at = time.monotonic() + step["wait_ms"] / 1000
            try:
                while time.monotonic() < min(end_at, deadline):
                    if self.stop_requested(job_id):
                        journal.append("step_finished", index=index, outcome="stopped")
                        return {"index": index, "kind": "wait", "outcome": "stopped",
                                "started_mono_ns": start["mono_ns"]}
                    await asyncio.sleep(_POLL)
            except BaseException:
                # A wait holds no input: its interruption is recorded, and changes nothing about custody.
                live.steps.append({"index": index, "kind": "wait", "outcome": "interrupted",
                                   "started_mono_ns": start["mono_ns"]})
                with contextlib.suppress(OSError):
                    journal.append("step_finished", index=index, outcome="interrupted")
                raise
            outcome = "timeout" if end_at > deadline else "exited"
            end = journal.append("step_finished", index=index, outcome=outcome)
            return {"index": index, "kind": "wait", "outcome": outcome,
                    "exit_code": 0 if outcome == "exited" else None,
                    "started_mono_ns": start["mono_ns"], "ended_mono_ns": end["mono_ns"]}
        tool = self.m.tools[step["tool"]]
        values = {"artifact_dir": str(artifacts), "job_id": job_id, "app": job.get("app") or "",
                  **step.get("params", {})}
        argv = self._render(tool.argv, values)
        timeout = min(tool.timeout_s, max(0.0, deadline - time.monotonic()))
        grant = None
        lent: list[str] = []
        if tool.custody == "inherit":
            assert claim is not None and self.registry is not None
            # Lend the job's desktop and app custody, never the worker's own recorder or guest
            # resources, for no longer than this step may run.
            lent = [r for r in claim.resources if not r.startswith("worker/")]
            try:
                grant = self.registry.issue_grant(claim, lent, ttl_s=max(timeout, 0.05),
                                                  label=f"worker:{self.m.guest_id}:{job_id}:{index}")
            except CoordinationError:
                return {"index": index, "tool": tool.name, "outcome": "custody_revoked"}
        # From here every exit, normal or not, settles this loan exactly once.
        live.step = st = {"index": index, "tool": tool.name, "grant": grant, "proc": None, "settled": grant is None,
                          "signalled": False, "finished": False}
        try:
            start = journal.append("step_started", index=index, kind="tool", tool=tool.name,
                                   **({"custody": "inherited"} if grant else {}))
            st["started_mono_ns"] = start["mono_ns"]
            try:
                st["proc"] = proc = self._spawn(argv, job_id, artifacts, f"step-{index:02d}.log",
                                                {GRANT_ENV: grant} if grant else None)
            except OSError:
                if grant:
                    self._end_grant(st, journal, report=False)
                st["finished"] = True
                journal.append("step_finished", index=index, outcome="spawn_failed")
                return {"index": index, "tool": tool.name, "outcome": "spawn_failed",
                        "started_mono_ns": start["mono_ns"]}
            return await self._wait_step(proc, index, tool, journal, start, timeout, grant, lent, st)
        except BaseException:
            live.steps.append(self._interrupt_step(st, journal, live))
            raise
        finally:
            live.step = None

    def _end_grant(self, st: dict, journal: Journal, *, report: bool = True) -> list[dict]:
        """End this step's grant once; return the borrowed requests it left behind."""
        assert self.registry is not None
        st["settled"] = True  # never retried: a failed end leaves the family to explicit recovery
        left = self.registry.end_grant(st["grant"])
        if report:
            journal.append("custody_returned", index=st["index"], left_held=len(left),
                           left_states=sorted({r["state"] for r in left}))
        return left

    def _interrupt_step(self, st: dict, journal: Journal, live: _Live) -> dict:
        """Settle a step whose job task is being torn down, without awaiting.

        A step still running is killed with its whole process group, so it is never left behind; its
        input state is then unknown. A step that already exited by itself is reaped. Its grant is
        ended in both cases, and anything it left held makes the outcome uncertain."""
        prior, live.uncertain = live.uncertain, True  # until this step is shown settled
        proc: subprocess.Popen | None = st["proc"]
        record = {"index": st["index"], "tool": st["tool"], "outcome": "interrupted"}
        if "started_mono_ns" in st:
            record["started_mono_ns"] = st["started_mono_ns"]
        cut_off = st["signalled"]
        if proc is not None:
            if proc.poll() is None:
                cut_off = True
                with contextlib.suppress(OSError):
                    os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
            record["exit_code"] = proc.returncode
            if cut_off:
                record["effect"] = "uncertain"
        left: list[dict] = []
        ending, unsettled = not st["settled"], False
        if ending:
            try:
                left = self._end_grant(st, journal, report=False)
            except (CoordinationError, sqlite3.Error, OSError):
                unsettled = record["custody_unsettled"] = True
        if st["grant"]:
            record["custody"] = "inherited"
        if left:
            record["custody_left_held"] = len(left)
            record["effect"] = "uncertain"
        live.uncertain = prior or cut_off or bool(left) or unsettled
        with contextlib.suppress(OSError):
            if proc is not None and not st["finished"]:
                journal.append("step_finished", index=st["index"], outcome="interrupted",
                               exit_code=proc.returncode, cut_off=cut_off)
            if ending and not unsettled:
                journal.append("custody_returned", index=st["index"], left_held=len(left),
                               left_states=sorted({r["state"] for r in left}))
        return record

    async def _wait_step(self, proc: subprocess.Popen, index: int, tool, journal: Journal, start: dict,
                         timeout: float, grant: str | None, lent: list[str], st: dict) -> dict:
        if grant:
            assert self.registry is not None
            try:
                self.registry.bind_grant(grant, proc.pid)
            except CoordinationError:
                with contextlib.suppress(OSError):
                    os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
                self._end_grant(st, journal, report=False)
                st["finished"] = True
                journal.append("step_finished", index=index, outcome="custody_bind_failed")
                return {"index": index, "tool": tool.name, "outcome": "custody_bind_failed",
                        "started_mono_ns": start["mono_ns"]}
            journal.append("custody_lent", index=index, resources=lent, stage_pid=proc.pid,
                           stage_create_time=_process_start(proc.pid))
        # A started step is never interrupted by a stop request: it runs to its bounded end so it
        # cannot leave half-delivered input. Its timeout terminates it and marks it uncertain.
        end_at = time.monotonic() + timeout
        while proc.poll() is None and time.monotonic() < end_at:
            await asyncio.sleep(_POLL)
        outcome = "exited"
        if proc.poll() is None:
            outcome = "timeout"
            st["signalled"] = True
            with contextlib.suppress(OSError):
                os.killpg(proc.pid, signal.SIGTERM)
            for _ in range(100):
                if proc.poll() is not None:
                    break
                await asyncio.sleep(_POLL)
            if proc.poll() is None:
                with contextlib.suppress(OSError):
                    os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
        end = journal.append("step_finished", index=index, outcome=outcome, exit_code=proc.returncode)
        st["finished"] = True
        record = {"index": index, "tool": tool.name, "outcome": outcome, "exit_code": proc.returncode,
                  "started_mono_ns": start["mono_ns"], "ended_mono_ns": end["mono_ns"]}
        if outcome == "timeout":
            record["effect"] = "uncertain"
        if grant:
            left = self._end_grant(st, journal, report=False)
            journal.append("custody_returned", index=index, left_held=len(left),
                           left_states=sorted({r["state"] for r in left}))
            st["returned"] = True
            record["custody"] = "inherited"
            if left:
                # The stage (or a process it left behind) still holds, or died holding, lent custody.
                record["custody_left_held"] = len(left)
                record["effect"] = "uncertain"
        return record

    # -- sealing ---------------------------------------------------------------------------
    def _seal(self, job_id: str, job: dict | None, digest_: str, journal: Journal, *, status: str,
              reason: str | None = None, **extra: Any) -> dict:
        events = journal.read()
        boots = sorted({e.get("boot") for e in events if e.get("boot")})
        sealed_now = _now()
        result = {
            "schema": RESULT_SCHEMA, "job_id": job_id, "job_digest": digest_, "guest_id": self.m.guest_id,
            "status": status, "reason": reason, "label": (job or {}).get("label"),
            "isolation": isolation_statement(self.m.isolation),
            "clock": {"domain": "guest_monotonic", "guest_id": self.m.guest_id, "sealed_boot": self.boot,
                      "boots": boots, "boot_changed": len(boots) > 1, "sealed_mono_ns": sealed_now["mono_ns"],
                      "sealed_wall_ns": sealed_now["wall_ns"],
                      "note": "monotonic values compare only within one boot of this guest"},
            "events": events, "manifest_digest": self.m.digest,
            **{k: v for k, v in extra.items() if v is not None},
        }
        staging = self.outbox / f".staging-{job_id}"
        if staging.exists():
            shutil.rmtree(staging)
        artifacts = self.jobs / job_id / "artifacts"
        bundle = seal_bundle(staging=staging, artifacts=artifacts, result=result, job_digest=digest_,
                             boot=self.boot, max_files=self.m.limits["max_files"],
                             max_file_bytes=self.m.limits["max_file_bytes"],
                             max_total_bytes=self.m.limits["max_artifact_bytes"])
        # Sealing can discover that the recording was omitted. Publish its final verdict everywhere.
        status, reason = result["status"], result["reason"]
        os.rename(staging, self.outbox / job_id)
        journal.append("sealed", status=status, binding=bundle["binding"])
        with contextlib.suppress(OSError):
            (self.control / f"{job_id}.stop").unlink()
        return {"job_id": job_id, "status": status, "reason": reason, "binding": bundle["binding"]}

    def status(self) -> dict:
        jobs = []
        if self.jobs.is_dir():
            for job_dir in sorted(p for p in self.jobs.iterdir() if p.is_dir()):
                events = Journal(job_dir / "journal.jsonl", "").read()
                stages = [e.get("stage") for e in events]
                jobs.append({"job_id": job_dir.name, "last_stage": stages[-1] if stages else None,
                             "custody_token": next((e.get("claim_token") for e in events
                                                    if e.get("stage") == "custody_acquired"), None),
                             "custody_recovered": "custody_recovered" in stages})
        registry = self.registry.status() if self.registry is not None else None
        return {"guest_id": self.m.guest_id, "jobs": jobs, "registry": registry}
