"""Private, single-writer device custody. SQLite transactions never span a driver call."""

from __future__ import annotations

import json
import os
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path

from .driver import Binding, Refusal, require

GENERATION_TTL_S = 60


def check_name(name: str) -> None:
    require(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}", name), "invalid_name")


class Journal:
    def __init__(self, session: str):
        check_name(session)
        self.name = session
        self.root = Path.home() / ".local/state/footwork/mobile"
        self.root.mkdir(mode=0o700, exist_ok=True, parents=True)
        st = self.root.stat()
        require(not self.root.is_symlink() and st.st_uid == os.getuid() and not st.st_mode & 0o077,
                "private_state_required")
        path = self.root / "authority.sqlite"
        require(not path.is_symlink(), "private_state_required")
        self.db = sqlite3.connect(path, isolation_level=None, timeout=3)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS sessions (
                name TEXT PRIMARY KEY, device TEXT NOT NULL, binding TEXT NOT NULL, created INTEGER NOT NULL,
                grants TEXT NOT NULL, salt BLOB NOT NULL, cancelled INTEGER NOT NULL DEFAULT 0,
                generation TEXT, epoch INTEGER, digest TEXT, observed REAL, wall REAL
            );
            CREATE UNIQUE INDEX IF NOT EXISTS active_device ON sessions(device) WHERE cancelled=0;
            CREATE TABLE IF NOT EXISTS operations (
                device TEXT NOT NULL, id TEXT NOT NULL, session TEXT NOT NULL, action TEXT NOT NULL,
                outcome TEXT NOT NULL, reason TEXT NOT NULL, details TEXT NOT NULL, started_ns INTEGER NOT NULL,
                finished_ns INTEGER, reviewed_ns INTEGER, PRIMARY KEY(device, id)
            );
        """)

    def close(self):
        self.db.close()

    @contextmanager
    def _transaction(self):
        self.db.execute("BEGIN IMMEDIATE")
        with self.db:
            yield

    @contextmanager
    def claim(self, device: str):
        import fcntl

        with (self.root / f"{device}.lock").open("a+") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise Refusal("device_busy") from exc
            yield

    def session(self):
        row = self.db.execute("SELECT * FROM sessions WHERE name=?", (self.name,)).fetchone()
        require(row, "session_not_found")
        return row

    def _unresolved(self, key):
        return self.db.execute("""SELECT id, session FROM operations WHERE device=? AND
            outcome IN ('pending','unknown') AND reviewed_ns IS NULL""", (key,)).fetchone()

    def check_start(self, key):
        require(not self._unresolved(key), "review_required")
        require(not self.db.execute("SELECT 1 FROM sessions WHERE name=?", (self.name,)).fetchone(),
                "session_exists")
        require(not self.db.execute("SELECT 1 FROM sessions WHERE device=? AND cancelled=0", (key,)).fetchone(),
                "device_reserved")

    def start(self, binding: Binding, created: int, allowed: dict):
        with self._transaction():
            self.check_start(binding.key)
            self.db.execute("INSERT INTO sessions(name,device,binding,created,grants,salt) VALUES(?,?,?,?,?,?)",
                            (self.name, binding.key, json.dumps(asdict(binding)), created, json.dumps(allowed),
                             secrets.token_bytes(32)))

    def active(self):
        row = self.session()
        require(not row["cancelled"], "session_cancelled")
        require(not self._unresolved(row["device"]), "review_required")
        return row

    def forget(self):
        self.db.execute("UPDATE sessions SET generation=NULL, digest=NULL WHERE name=?", (self.name,))

    def remember(self, epoch, digest) -> str:
        token = secrets.token_hex(16)
        with self._transaction():
            self.active()
            self.db.execute("""UPDATE sessions SET generation=?,epoch=?,digest=?,observed=?,wall=?
                WHERE name=?""", (token, epoch, digest, time.monotonic(), time.time(), self.name))
        return token

    def current(self, generation: str):
        row = self.active()
        require(row["generation"] == generation and 0 <= time.monotonic() - row["observed"] < GENERATION_TTL_S
                and 0 <= time.time() - row["wall"] < GENERATION_TTL_S, "stale_generation")
        return row

    def unused(self, op: str):
        check_name(op)
        found = self.db.execute("SELECT 1 FROM operations WHERE device=? AND id=?",
                                (self.session()["device"], op)).fetchone()
        require(not found, "operation_exists")

    def record(self, op, action, *, generation=None, refused=None, details=None):
        # Linearization point for cancel vs input. Once pending is committed, conservatively
        # assume the device may have received input even if the local process is killed.
        with self._transaction():
            self.unused(op)
            if not refused:
                self.current(generation)
            now = time.time_ns()
            self.db.execute("""INSERT INTO operations
                (device,id,session,action,outcome,reason,details,started_ns,finished_ns)
                VALUES(?,?,?,?,?,?,?,?,?)""", (self.session()["device"], op, self.name, action,
                "refused" if refused else "pending", refused or "dispatch_unresolved",
                json.dumps(details or {}), now, now if refused else None))
            self.forget()

    def finish(self, op: str, reason: str | None, details: dict, *, not_sent: bool = False):
        outcome = "refused" if not_sent else "unknown" if reason else "confirmed"
        evidence = "focus_observed" if details["predicate"] == "focused" else "changed_as_expected"
        self.db.execute("""UPDATE operations SET outcome=?,reason=?,finished_ns=?,details=?
                WHERE id=? AND session=? AND outcome='pending'""", (
            outcome, reason or evidence, time.time_ns(),
            json.dumps(details), op, self.name))
        return self.receipt(op)

    def receipt(self, op=None):
        row = self.db.execute("""SELECT id,action,outcome,reason,details,started_ns,finished_ns,reviewed_ns
            FROM operations WHERE session=? AND (? IS NULL OR id=?) ORDER BY rowid DESC LIMIT 1""",
                              (self.name, op, op)).fetchone()
        if row is None:
            require(op is None, "operation_not_found")
            return None
        data = dict(row)
        data["details"] = json.loads(data["details"])
        data["potentially_sent"] = row["outcome"] != "refused"
        data["verified"] = row["outcome"] == "confirmed"
        return data

    def status(self, op=None):
        row = self.session()
        info = Binding(**json.loads(row["binding"]))
        unresolved = self._unresolved(row["device"])
        return {"session": self.name, "platform": info.platform, "app_id": info.app,
                "device_key": info.key, "cancelled": bool(row["cancelled"]),
                "review_operation_id": unresolved["id"] if unresolved and unresolved["session"] == self.name else None,
                "review_required": bool(unresolved), "receipt": self.receipt(op)}

    def cancel(self, reviewed=None):
        if reviewed is None:
            with self._transaction():
                self.session()
                self.db.execute("UPDATE sessions SET cancelled=1 WHERE name=?", (self.name,))
                self.forget()
        else:
            row = self.session()
            require(row["cancelled"], "cancel_first")
            with self.claim(row["device"]), self._transaction():
                result = self.db.execute("""UPDATE operations SET reviewed_ns=?,
                    outcome='unknown' WHERE session=? AND id=? AND outcome IN ('pending','unknown')
                    AND reviewed_ns IS NULL""", (time.time_ns(), self.name, reviewed))
                require(result.rowcount == 1, "review_mismatch")
        return self.status(reviewed)
