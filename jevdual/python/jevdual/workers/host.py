"""The host-side dispatcher: send each prepared job once, collect and verify sealed bundles.

The only channel to a guest is its exchange directory, a folder the operator shares between host
and guest (a VM shared folder, for example). The dispatcher opens no socket and holds no guest
credentials. A durable ledger records each send before the job file appears and is never
rewound: a job that was sent is never sent again, whatever happened to the guest or to the
dispatcher. Concurrency comes from independent guests; each guest gets at most one job in flight.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import shutil
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .evidence import EvidenceError, copy_bundle, hash_regular, verify_bundle
from .spec import (
    IDENTITY_SCHEMA,
    STAND_IN_NOTE,
    VM_NOTE,
    SpecError,
    job_digest,
    parse_job,
    parse_pool,
)

INFLIGHT = ("sending", "sent")


def default_ledger() -> Path:
    return Path.home() / ".local/state/footwork/worker/ledger.sqlite"


class Ledger:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with self.db() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS jobs (
                job_id TEXT PRIMARY KEY, guest_id TEXT NOT NULL, job_digest TEXT NOT NULL,
                state TEXT NOT NULL, sent_boot TEXT, sent_wall_ns INTEGER, collected_wall_ns INTEGER,
                status TEXT, reason TEXT, binding TEXT, detail TEXT)""")

    @contextlib.contextmanager
    def db(self):
        db = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def begin_send(self, job_id: str, guest_id: str, digest_: str, boot: str | None) -> None:
        with self.db() as db:
            row = db.execute("SELECT state FROM jobs WHERE job_id=?", (job_id,)).fetchone()
            if row is not None and row["state"] != "not_sent":
                raise SpecError("already_dispatched", f"{job_id} was already dispatched ({row['state']}); "
                                "jobs are never resent: prepare a new job")
            db.execute("INSERT OR REPLACE INTO jobs (job_id, guest_id, job_digest, state, sent_boot, sent_wall_ns) "
                       "VALUES (?,?,?,?,?,?)", (job_id, guest_id, digest_, "sending", boot, time.time_ns()))

    def set(self, job_id: str, **values: Any) -> None:
        keys = sorted(values)
        with self.db() as db:
            db.execute(f"UPDATE jobs SET {', '.join(k + '=?' for k in keys)} WHERE job_id=?",
                       (*[values[k] for k in keys], job_id))

    def rows(self, *states: str) -> list[dict]:
        with self.db() as db:
            query = "SELECT * FROM jobs"
            if states:
                query += f" WHERE state IN ({','.join('?' * len(states))})"
            return [dict(r) for r in db.execute(query + " ORDER BY sent_wall_ns", states)]

    def get(self, job_id: str) -> dict | None:
        with self.db() as db:
            row = db.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
            return dict(row) if row else None


@dataclass
class GuestView:
    guest_id: str
    kind: str
    exchange: Path
    identity: dict | None
    refusals: list[str]

    @property
    def eligible(self) -> bool:
        return not self.refusals

    def statement(self) -> dict:
        if self.kind == "stand_in":
            return {"level": "none", "basis": "stand_in", "note": STAND_IN_NOTE}
        return {"level": "operator_declared", "basis": "vm", "note": VM_NOTE}


def read_identity(exchange: Path) -> dict | None:
    path = exchange / "identity.json"
    try:
        hash_regular(path, limit=256 * 1024)
        identity = json.loads(path.read_bytes())
    except (EvidenceError, OSError, ValueError):
        return None
    if not isinstance(identity, dict) or identity.get("schema") != IDENTITY_SCHEMA:
        return None
    return identity


def load_pool(path: Path) -> list[dict]:
    try:
        raw = json.loads(Path(path).read_text())
    except (OSError, ValueError) as exc:
        raise SpecError("pool_unreadable", str(exc)) from exc
    return parse_pool(raw)["guests"]


def assess_pool(guests: list[dict], *, host_boot: str | None, allow_stand_in: bool) -> list[GuestView]:
    """Decide which guests may take work. Fail closed on any identity inconsistency."""
    views = []
    for guest in guests:
        exchange = Path(guest["exchange"])
        identity = read_identity(exchange)
        refusals = []
        if identity is None:
            refusals.append("guest_unavailable")
        else:
            if identity.get("guest_id") != guest["guest_id"]:
                refusals.append("identity_mismatch")
            if identity.get("isolation") != guest["kind"]:
                refusals.append("isolation_kind_mismatch")
            if not isinstance(identity.get("boot"), str) or not identity["boot"]:
                refusals.append("boot_identity_missing")
        if guest["kind"] == "stand_in" and not allow_stand_in:
            refusals.append("stand_in_not_allowed")
        if guest["kind"] == "vm" and identity is not None:
            if host_boot is None:
                refusals.append("host_boot_unavailable")
            elif identity.get("boot") == host_boot:
                refusals.append("guest_is_host")
        views.append(GuestView(guest["guest_id"], guest["kind"], exchange, identity, refusals))
    # Two VM guests reporting one kernel boot are not independent; neither may take work.
    boots: dict[str, list[GuestView]] = {}
    for view in views:
        if view.kind == "vm" and view.identity and isinstance(view.identity.get("boot"), str):
            boots.setdefault(view.identity["boot"], []).append(view)
    for shared in boots.values():
        if len(shared) > 1:
            for view in shared:
                view.refusals.append("shared_boot_identity")
    return views


def load_job(path: Path) -> dict:
    try:
        data = Path(path).read_bytes()
        if len(data) > 64 * 1024:
            raise SpecError("job_too_large", "job files are at most 65536 bytes")
        raw = json.loads(data)
    except (OSError, ValueError) as exc:
        raise SpecError("job_unreadable", str(exc)) from exc
    return parse_job(raw)


def _guest_accepts(view: GuestView, job: dict) -> list[str]:
    identity = view.identity or {}
    reasons = []
    if job.get("guest") not in (None, view.guest_id):
        reasons.append("addressed_elsewhere")
    tools = set(identity.get("tools") or [])
    for step in job["steps"]:
        if "tool" in step and step["tool"] not in tools:
            reasons.append("tool_not_offered")
            break
    if job.get("app") and job["app"] not in (identity.get("apps") or []):
        reasons.append("app_not_offered")
    if job.get("record") and not identity.get("recorder"):
        reasons.append("no_recorder")
    return reasons


class Dispatcher:
    def __init__(self, pool: list[dict], ledger: Ledger, results: Path, *, allow_stand_in: bool = False,
                 host_boot: str | None = None, resolve_host_boot: bool = True):
        if host_boot is None and resolve_host_boot:
            from ..platform_identity import boot_identity

            with contextlib.suppress(Exception):
                host_boot = boot_identity()
        self.pool, self.ledger, self.results = pool, ledger, Path(results)
        self._exchanges = {g["guest_id"]: Path(g["exchange"]) for g in pool}
        self.allow_stand_in, self.host_boot = allow_stand_in, host_boot
        self.results.mkdir(parents=True, exist_ok=True)

    def views(self) -> dict[str, GuestView]:
        return {v.guest_id: v for v in assess_pool(self.pool, host_boot=self.host_boot,
                                                    allow_stand_in=self.allow_stand_in)}

    def _pool_rows(self, *states: str) -> list[dict]:
        """Select this pool's jobs without settling another pool's pending sends."""
        return [row for row in self.ledger.rows(*states) if row["guest_id"] in self._exchanges]

    # -- send ------------------------------------------------------------------------------
    def reconcile(self) -> list[dict]:
        """Settle sends interrupted between the ledger write and the job file appearing."""
        settled = []
        for row in self._pool_rows("sending"):
            exchange = self._exchanges[row["guest_id"]]
            job_id = row["job_id"]
            seen = any(p.exists() for p in (exchange / "inbox" / f"{job_id}.json",
                                            exchange / "claimed" / f"{job_id}.json", exchange / "outbox" / job_id))
            with contextlib.suppress(OSError):
                (exchange / "inbox" / f".{job_id}.sending").unlink()
            state = "sent" if seen else "not_sent"
            self.ledger.set(job_id, state=state)
            settled.append({"job_id": job_id, "state": state})
        return settled

    def send(self, job: dict, view: GuestView) -> dict:
        job_id, digest_ = job["job_id"], job_digest(job)
        if not view.eligible:
            raise SpecError("guest_refused", f"{view.guest_id}: {', '.join(view.refusals)}")
        assert view.identity is not None
        self.ledger.begin_send(job_id, view.guest_id, digest_, view.identity.get("boot"))
        inbox = view.exchange / "inbox"
        tmp = inbox / f".{job_id}.sending"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(job, fh, sort_keys=True)
            fh.flush()
            os.fsync(fh.fileno())
        try:
            os.link(tmp, inbox / f"{job_id}.json")  # never replaces an existing job file
        finally:
            tmp.unlink(missing_ok=True)
        self.ledger.set(job_id, state="sent")
        return {"job_id": job_id, "guest_id": view.guest_id, "job_digest": digest_, "state": "sent"}

    def stop(self, job_id: str) -> dict:
        row = self.ledger.get(job_id)
        if row is None or row["state"] != "sent":
            raise SpecError("not_in_flight", "only a sent, uncollected job can be asked to stop")
        if row["guest_id"] not in self._exchanges:
            raise SpecError("unknown_guest", "the job's guest is outside the selected pool")
        control = self._exchanges[row["guest_id"]] / "control"
        control.mkdir(exist_ok=True)
        (control / f"{job_id}.stop").write_text("stop\n")
        return {"job_id": job_id, "stop_requested": True}

    # -- collect ---------------------------------------------------------------------------
    def collect(self) -> list[dict]:
        collected = []
        views = None
        for row in self._pool_rows("sent"):
            exchange = self._exchanges[row["guest_id"]]
            source = exchange / "outbox" / row["job_id"]
            if not source.is_dir() or source.is_symlink():
                continue
            target_dir = self.results / row["guest_id"]
            target_dir.mkdir(exist_ok=True)
            target = target_dir / row["job_id"]
            record: dict[str, Any] = {"job_id": row["job_id"], "guest_id": row["guest_id"]}
            try:
                if target.exists():
                    shutil.rmtree(target)
                copy_bundle(source, target)
                checked = verify_bundle(target, job_id=row["job_id"], job_digest=row["job_digest"],
                                        guest_id=row["guest_id"], boot=None)
            except (EvidenceError, OSError) as exc:
                rejected = target_dir / f"{row['job_id']}.rejected"
                if target.exists():
                    shutil.rmtree(rejected, ignore_errors=True)
                    os.rename(target, rejected)
                code = getattr(exc, "code", "copy_failed")
                self.ledger.set(row["job_id"], state="collected", status="verify_failed", reason=code,
                                collected_wall_ns=time.time_ns(), detail=str(exc)[:300])
                collected.append(record | {"status": "verify_failed", "reason": code})
                continue
            result, bundle = checked["result"], checked["bundle"]
            notes = []
            if row["sent_boot"] and bundle.get("boot") != row["sent_boot"]:
                notes.append("guest_rebooted_since_send")
            if views is None:
                views = self.views()
            view = views.get(row["guest_id"])
            isolation = view.statement() if view else result.get("isolation")
            self.ledger.set(row["job_id"], state="collected", status=result.get("status"), reason=result.get("reason"),
                            binding=bundle["binding"], collected_wall_ns=time.time_ns(),
                            detail=json.dumps(notes) if notes else None)
            collected.append(record | {"status": result.get("status"), "reason": result.get("reason"),
                                       "binding": bundle["binding"], "files": [f["name"] for f in bundle["files"]],
                                       "isolation": isolation, "notes": notes, "path": str(target)})
        return collected

    # -- loop ------------------------------------------------------------------------------
    async def run(self, jobs: list[dict], *, wait: bool = True, timeout_s: float = 3600,
                  poll_s: float = 0.25) -> dict:
        self.reconcile()
        report: dict[str, Any] = {"sent": [], "collected": [], "not_dispatched": [], "pending": []}
        queue = []
        for job in jobs:
            row = self.ledger.get(job["job_id"])
            if row is not None and row["state"] != "not_sent":
                report["not_dispatched"].append({"job_id": job["job_id"], "reasons": ["already_dispatched"]})
            else:
                queue.append(job)
        deadline = time.monotonic() + timeout_s
        while True:
            views = self.views()
            busy = {r["guest_id"] for r in self._pool_rows(*INFLIGHT)}
            remaining = []
            for job in queue:
                candidates = [v for v in views.values() if job.get("guest") in (None, v.guest_id)]
                if not candidates:
                    report["not_dispatched"].append({"job_id": job["job_id"], "reasons": ["unknown_guest"]})
                    continue
                reasons = {v.guest_id: v.refusals + _guest_accepts(v, job) for v in candidates}
                ready = [v for v in candidates if not reasons[v.guest_id]]
                if not ready:
                    report["not_dispatched"].append({"job_id": job["job_id"], "reasons": reasons})
                    continue
                free = [v for v in ready if v.guest_id not in busy]
                if not free:
                    remaining.append(job)
                    continue
                try:
                    report["sent"].append(self.send(job, free[0]))
                except SpecError as exc:
                    report["not_dispatched"].append({"job_id": job["job_id"], "reasons": [exc.code]})
                    continue
                busy.add(free[0].guest_id)
            queue = remaining
            report["collected"].extend(self.collect())
            inflight = self._pool_rows(*INFLIGHT)
            if not wait or (not queue and not inflight) or time.monotonic() >= deadline:
                report["pending"] = [j["job_id"] for j in queue]
                report["in_flight"] = [{"job_id": r["job_id"], "guest_id": r["guest_id"]} for r in inflight]
                return report
            await asyncio.sleep(poll_s)
