"""Cooperative ownership across CLI processes, independent of durable authority databases.

The registry arbitrates resources; a kernel lock keeps an active request owned until
its dispatch, readback and cleanup finish. Revocation fences subsequent RPCs, never
hands an in-flight transaction to a new owner. Reservations deliberately have no TTL.
A thread that owns input checks ownership with a short bounded wait for the registry's
write lock (``LIVE_CHECK_WAIT_S``) and refuses past it; every other access waits up to 5 s.
"""
from __future__ import annotations

import asyncio
import contextlib
import contextvars
import fcntl
import json
import os
import socket
import sqlite3
import sys
import threading
import time
import urllib.parse
import uuid
from pathlib import Path
from typing import Any


class CoordinationError(RuntimeError):
    code = "coordination_refused"


_CURRENT: contextvars.ContextVar[Any] = contextvars.ContextVar("footwork_owner", default=None)

# Inherited custody: a parent owner (a recording worker) lets one stage process group acquire a
# subset of the parent's resources under the parent's active request. Only the opaque grant
# reference travels, in this environment variable; it is honoured only by a process whose process
# group and session are the ones the parent bound, only while the parent request is active, only
# for the granted resources, and only until the grant's monotonic deadline.
GRANT_ENV = "FOOTWORK_CUSTODY_GRANT"
GRANT_BIND_WAIT_S = 3.0
GRANT_MAX_TTL_S = 3600.0

#: How long an ownership check made inside ``owned_thread`` waits for another process's registry write
#: transaction (BLW1). It equals ``drag.DragSettings.max_gap_s``: a gesture sample whose check waits that
#: long is refused as a stall anyway. Past it the check refuses as a revocation would, and the refusal
#: holds for the rest of the claim. Checks outside an owned thread and every registry write still wait up
#: to the 5 s busy timeout, so a stuck or stopped registry writer no longer holds a live gesture for
#: seconds, with its button possibly down, before a stop can be seen.
LIVE_CHECK_WAIT_S = 0.05
_LIVE_INPUT: contextvars.ContextVar[bool] = contextvars.ContextVar("footwork_live_input", default=False)
_READONLY_GLIDE_DB: contextvars.ContextVar[dict[str, Any] | None] = contextvars.ContextVar(
    "footwork_readonly_glide_db", default=None
)
_SCHEMA_INIT_LOCK = threading.Lock()
_INITIALIZED_SCHEMAS: set[tuple[str, int, int]] = set()


def _mono() -> float:
    # System-wide per boot on Linux and macOS, so comparable across the parent and stage processes.
    return time.clock_gettime(time.CLOCK_MONOTONIC)


def covered(resource: str, granted: list[str]) -> bool:
    """A resource is covered by a grant when it is a granted resource or lies beneath one."""
    return any(resource == g or resource.startswith(g + "/") for g in granted)


def desktop_id() -> str:
    # A viewing stream, session name or authority database is not another desktop.
    if sys.platform.startswith("linux"):
        wayland = os.environ.get("WAYLAND_DISPLAY", "").strip()
        if wayland:
            # Wayland compositor owns the physical pointer regardless of XWayland DISPLAY differences.
            name = Path(wayland).name if "/" in wayland else wayland
            return f"wayland:{name or wayland}"
        display = os.environ.get("DISPLAY", "unavailable")
        host, separator, number = display.rpartition(":")
        number, point, screen = number.partition(".")
        if separator and number.isdigit() and (not point or screen.isdigit()):
            # X screens share the server's core pointer. Local transport/host
            # aliases also do not create independent desktops. No DNS lookup.
            host = host.casefold()
            if host.startswith("unix/") or host.endswith("/unix"):
                host = ""
            for prefix in ("tcp/", "inet/", "inet6/"):
                host = host.removeprefix(prefix)
            local = {"", "unix", "localhost", "127.0.0.1", "::1", "[::1]", socket.gethostname().casefold()}
            if host in local:
                host = ""
            return f"x11:{host}:{int(number)}"
        return "x11:" + display
    return "console"


def app_resource(app: str, *, window: str = "") -> str:
    name = app.casefold().removesuffix(" (footwork)")
    if name in {"chrome", "chromium", "google chrome"}:
        name = "google chrome"
    # Encode components so names cannot introduce parent/child relationships.
    from urllib.parse import quote

    root = "app/" + quote(name, safe="")
    return root + ("/window/" + window if window else "")


def conflicts(left: list[str], right: list[str]) -> bool:
    return any(a == b or a.startswith(b + "/") or b.startswith(a + "/") for a in left for b in right)


def pid_alive(pid: int | None) -> bool:
    """Return whether ``pid`` currently names a live OS process (fail-closed False when unknown)."""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


class Coordinator:
    def __init__(self, path: Path | None = None):
        # Production entrypoints always use this one location, regardless of --authority.
        self.path = path or Path.home() / ".local/state/footwork/coordination.sqlite"
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.locks = self.path.parent / (self.path.name + ".locks")
        self.locks.mkdir(mode=0o700, exist_ok=True)
        resolved = str(self.path.resolve())
        try:
            st = os.stat(self.path)
            schema_key: tuple[str, int, int] | None = (resolved, st.st_dev, st.st_ino) if st.st_size > 0 else None
        except FileNotFoundError:
            schema_key = None
        if schema_key is not None:
            with _SCHEMA_INIT_LOCK:
                if schema_key in _INITIALIZED_SCHEMAS:
                    return
        with self.db() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS requests (
                seq INTEGER PRIMARY KEY AUTOINCREMENT, token TEXT UNIQUE NOT NULL,
                owner TEXT NOT NULL, desktop TEXT NOT NULL, resources TEXT NOT NULL,
                state TEXT NOT NULL, reservation TEXT NOT NULL, pid INTEGER NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS reservations (
                token TEXT PRIMARY KEY, owner TEXT NOT NULL, desktop TEXT NOT NULL,
                resources TEXT NOT NULL, state TEXT NOT NULL, owner_pid INTEGER)""")
            cols = {row["name"] for row in db.execute("PRAGMA table_info(reservations)")}
            if "owner_pid" not in cols:
                db.execute("ALTER TABLE reservations ADD COLUMN owner_pid INTEGER")
            cols = {row["name"] for row in db.execute("PRAGMA table_info(requests)")}
            if "grant_token" not in cols:
                db.execute("ALTER TABLE requests ADD COLUMN grant_token TEXT")
            db.execute("""CREATE TABLE IF NOT EXISTS grants (
                token TEXT PRIMARY KEY, parent TEXT NOT NULL, desktop TEXT NOT NULL,
                resources TEXT NOT NULL, state TEXT NOT NULL, pgid INTEGER,
                expires REAL NOT NULL, label TEXT NOT NULL)""")
        try:
            st = os.stat(self.path)
            if st.st_size > 0:
                with _SCHEMA_INIT_LOCK:
                    _INITIALIZED_SCHEMAS.add((resolved, st.st_dev, st.st_ino))
        except FileNotFoundError:
            pass

    @contextlib.contextmanager
    def db(self, *, wait: float = 5):
        db = sqlite3.connect(self.path, timeout=wait, isolation_level=None)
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

    def _prune(self, db):
        for row in db.execute("SELECT * FROM requests").fetchall():
            with (self.locks / row["token"]).open("a+") as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    continue
                if "desktop" in json.loads(row["resources"]) and row["state"] in {"active", "revoked", "orphaned"}:
                    # A hard-killed pointer owner cannot run its finally blocks.
                    # Require explicit recovery after checking/releasing held input.
                    db.execute("UPDATE requests SET state='orphaned' WHERE token=?", (row["token"],))
                    continue
                db.execute("DELETE FROM requests WHERE token=?", (row["token"],))
                # Unique request tokens are never reused, so late cleanup cannot
                # unlock or delete a newer request's inode.
                (self.locks / row["token"]).unlink(missing_ok=True)
        # A grant outlives neither its parent nor its last borrowed request.
        db.execute("DELETE FROM grants WHERE parent NOT IN (SELECT token FROM requests) "
                   "AND token NOT IN (SELECT grant_token FROM requests WHERE grant_token IS NOT NULL)")

    @staticmethod
    def overlap(desktop, resources, row):
        same_desktop = row["desktop"] == desktop
        existing = json.loads(row["resources"])
        return any(
            (a == b or a.startswith(b + "/") or b.startswith(a + "/"))
            and (same_desktop or (a.startswith("session/") and b.startswith("session/")))
            for a in resources
            for b in existing
        )

    def status(self) -> dict:
        with self.db() as db:
            self._prune(db)
            requests = []
            for row in db.execute("SELECT * FROM requests"):
                item = dict(row) | {"resources": json.loads(row["resources"])}
                # The grant reference is a capability for its stage; status reports only that one exists.
                item["inherited"] = bool(item.pop("grant_token", None))
                requests.append(item)
            reservations = []
            for row in db.execute("SELECT * FROM reservations"):
                item = dict(row) | {"resources": json.loads(row["resources"])}
                owner_pid = item.get("owner_pid")
                # Only a reservation explicitly bound to a durable holder PID has a liveness check;
                # short-lived CLI commands (`start`, `control reserve`) store owner_pid=None so live
                # session reservations are never misreported as dead.
                alive = None if owner_pid is None else pid_alive(owner_pid)
                item["creator_alive"] = alive
                item["owner_alive"] = alive
                reservations.append(item)
            return {"requests": requests, "reservations": reservations}

    def reservation_record(self, token: str) -> dict[str, Any] | None:
        """Return one reservation row with decoded ``resources``, or ``None`` if absent."""
        with self.db() as db:
            self._prune(db)
            row = db.execute("SELECT * FROM reservations WHERE token=?", (token,)).fetchone()
            if row is None:
                return None
            item = dict(row) | {"resources": json.loads(row["resources"])}
            owner_pid = item.get("owner_pid")
            alive = None if owner_pid is None else pid_alive(owner_pid)
            item["creator_alive"] = alive
            item["owner_alive"] = alive
            return item

    def reservation_record_readonly(self, token: str) -> dict[str, Any] | None:
        """Read one reservation row without DDL/PRAGMA init, ``_prune()``, or a write lock."""
        return read_reservation(token, path=self.path)

    def recover(self, token: str) -> None:
        with self.db() as db:
            self._prune(db)
            row = db.execute("SELECT state FROM requests WHERE token=?", (token,)).fetchone()
            if row is None or row["state"] != "orphaned":
                raise CoordinationError("recovery requires an orphaned request token; a live owner cannot be recovered")
            db.execute("DELETE FROM requests WHERE token=?", (token,))

    def revoke(self, token: str) -> None:
        with self.db() as db:
            reservation = db.execute("UPDATE reservations SET state='revoked' WHERE token=?", (token,))
            request = db.execute("UPDATE requests SET state='revoked' WHERE token=? AND state != 'orphaned'", (token,))
            if reservation.rowcount + request.rowcount == 0:
                raise CoordinationError("unknown ownership token")
            db.execute("UPDATE requests SET state='revoked' WHERE reservation=? AND state != 'orphaned'", (token,))
            # A revoked parent ends every grant it issued and fences the stages borrowing under it.
            for grant in db.execute("SELECT token FROM grants WHERE parent=?", (token,)).fetchall():
                db.execute("UPDATE grants SET state='revoked' WHERE token=?", (grant["token"],))
                db.execute("UPDATE requests SET state='revoked' WHERE grant_token=? AND state != 'orphaned'",
                           (grant["token"],))

    def reserve(self, claim: Claim, resources: list[str], *, owner_pid: int | None = None) -> str:
        with self.db() as db:
            claim._check(db)
            if claim.grant:
                raise CoordinationError("inherited custody cannot be reserved; a grant ends with its stage")
            if not set(resources).issubset(claim.resources):
                raise CoordinationError("reservation requires ownership of every requested resource")
            token = uuid.uuid4().hex
            pid = None if owner_pid is None else int(owner_pid)
            db.execute(
                "INSERT INTO reservations (token, owner, desktop, resources, state, owner_pid) VALUES (?,?,?,?,?,?)",
                (token, claim.owner, claim.desktop, json.dumps(resources), "active", pid),
            )
            return token

    def claim(self, owner: str, resources: list[str], *, reservation: str = "", timeout: float = 30,
              grant: str | None = None):
        """``grant`` defaults to the inherited reference in ``FOOTWORK_CUSTODY_GRANT``, if any."""
        return Claim(self, owner, resources, reservation, timeout, grant)

    # -- inherited custody ---------------------------------------------------------------------
    def issue_grant(self, parent: Claim, resources: list[str], *, ttl_s: float, label: str = "") -> str:
        """Create an unbound grant for ``resources`` (a subset of ``parent``'s) that expires in ``ttl_s``.

        It admits nothing until ``bind_grant`` names the stage's process group."""
        if not 0 < ttl_s <= GRANT_MAX_TTL_S:
            raise CoordinationError("grant lifetime must be positive and bounded")
        resources = sorted(set(resources))
        if not resources or not set(resources).issubset(parent.resources):
            raise CoordinationError("a grant covers only resources its parent holds")
        if parent.grant:
            raise CoordinationError("inherited custody cannot be granted onward")
        with self.db() as db:
            self._prune(db)
            parent._check(db)
            token = uuid.uuid4().hex
            db.execute("INSERT INTO grants (token,parent,desktop,resources,state,pgid,expires,label) "
                       "VALUES (?,?,?,?,?,?,?,?)", (token, parent.token, parent.desktop, json.dumps(resources),
                                                     "pending", None, _mono() + ttl_s, label[:120]))
            return token

    def bind_grant(self, token: str, pgid: int) -> None:
        """Bind a pending grant to the stage's process group (and session) once, right after spawn."""
        if not isinstance(pgid, int) or isinstance(pgid, bool) or pgid <= 1:
            raise CoordinationError("a grant binds to a real process group")
        with self.db() as db:
            updated = db.execute("UPDATE grants SET state='bound', pgid=? WHERE token=? AND state='pending'",
                                 (pgid, token))
            if updated.rowcount != 1:
                raise CoordinationError("grant is not pending; it binds once")

    def end_grant(self, token: str) -> list[dict]:
        """End a grant; return the borrowed requests still present (held or orphaned) after its stage."""
        with self.db() as db:
            db.execute("UPDATE grants SET state='ended' WHERE token=? AND state IN ('pending','bound')", (token,))
            db.execute("UPDATE requests SET state='revoked' WHERE grant_token=? AND state='active'", (token,))
            self._prune(db)
            return [dict(row) | {"resources": json.loads(row["resources"])}
                    for row in db.execute("SELECT token,state,resources,pid FROM requests WHERE grant_token=?",
                                          (token,))]

    def recover_with_borrowers(self, parent_token: str) -> list[str]:
        """Recover an orphaned parent together with its orphaned borrowed requests, atomically.

        Refused while any of them is still live: a live stage could still hold input."""
        with self.db() as db:
            self._prune(db)
            parent = db.execute("SELECT state FROM requests WHERE token=?", (parent_token,)).fetchone()
            rows = db.execute(
                "SELECT r.token,r.state FROM requests r JOIN grants g ON r.grant_token=g.token WHERE g.parent=?",
                (parent_token,)).fetchall()
            tokens = ([parent_token] if parent is not None else []) + [row["token"] for row in rows]
            states = ([parent["state"]] if parent is not None else []) + [row["state"] for row in rows]
            if not tokens or any(state != "orphaned" for state in states):
                raise CoordinationError("recovery requires every parent and stage request to be orphaned; "
                                        "a live owner cannot be recovered")
            for token in tokens:
                db.execute("DELETE FROM requests WHERE token=?", (token,))
            db.execute("DELETE FROM grants WHERE parent=?", (parent_token,))
            return tokens


_ORIG_COORDINATOR_CLS = Coordinator
_ORIG_COORDINATOR_INIT = Coordinator.__init__


def read_reservation(token: str, path: Path | None = None) -> dict[str, Any] | None:
    """Read one reservation row without DDL/PRAGMA init, ``_prune()``, or a write lock."""
    db_path = path or (Path.home() / ".local/state/footwork/coordination.sqlite")
    if not db_path.exists():
        return None
    uri = "file:" + urllib.parse.quote(str(db_path), safe="/") + "?mode=ro"
    try:
        db = sqlite3.connect(uri, uri=True, timeout=5, isolation_level=None)
    except sqlite3.OperationalError:
        return None
    db.row_factory = sqlite3.Row
    try:
        db.execute("BEGIN DEFERRED")
        row = db.execute("SELECT * FROM reservations WHERE token=?", (token,)).fetchone()
        if db.in_transaction:
            db.execute("COMMIT")
    except sqlite3.OperationalError:
        with contextlib.suppress(sqlite3.Error):
            if db.in_transaction:
                db.execute("ROLLBACK")
        return None
    finally:
        db.close()
    if row is None:
        return None
    item = dict(row) | {"resources": json.loads(row["resources"])}
    owner_pid = item.get("owner_pid")
    alive = None if owner_pid is None else pid_alive(owner_pid)
    item["creator_alive"] = alive
    item["owner_alive"] = alive
    return item


def _lock_held(path: Path) -> bool:
    """Whether some live process holds the request lock at ``path`` (the registry's liveness proof)."""
    try:
        fd = os.open(path, os.O_RDWR)
    except OSError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    except OSError:
        return False
    else:
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    finally:
        os.close(fd)


def _grant_problem(db, token: str, desktop: str, *, bound_to_self: bool,
                   locks: Path | None = None) -> tuple[str, Any] | None:
    """``(reason, grant row)`` when ``token`` cannot carry inherited custody now; None when it can."""
    grant = db.execute("SELECT * FROM grants WHERE token=?", (token,)).fetchone()
    if grant is None:
        return "unknown grant", None
    if grant["state"] == "pending":
        return "pending", grant
    if grant["state"] != "bound":
        return "grant ended or revoked", grant
    if _mono() >= grant["expires"]:
        return "grant expired", grant
    if grant["desktop"] != desktop:
        return "grant belongs to another desktop", grant
    if bound_to_self:
        try:
            ours = os.getpgid(0) == grant["pgid"] and os.getsid(0) == grant["pgid"]
        except OSError:
            ours = False
        if not ours:
            return "grant is bound to another process group", grant
    parent = db.execute("SELECT state FROM requests WHERE token=?", (grant["parent"],)).fetchone()
    if parent is None or parent["state"] != "active" or (locks is not None and not _lock_held(locks / grant["parent"])):
        # A hard-killed parent cannot mark its own row; its released kernel lock says it is gone.
        return "granting owner is no longer active", grant
    return None


def _lock_wait_expired(exc: sqlite3.OperationalError) -> bool:
    """Whether SQLite gave up waiting for another connection's lock (SQLITE_BUSY), not any other error."""
    code = getattr(exc, "sqlite_errorcode", None)
    return isinstance(code, int) and code & 0xFF == sqlite3.SQLITE_BUSY


def _check_ownership(db, token, owner, reservation, desktop, locks=None):
    row = db.execute("SELECT * FROM requests WHERE token=?", (token,)).fetchone()
    if row is None or row["state"] != "active":
        raise CoordinationError("ownership revoked; no further input is admitted")
    grant = row["grant_token"]
    if grant:
        # A holder process re-checking on the stage's behalf is not in the stage's process group;
        # the binding was proven when the claim became active.
        problem = _grant_problem(db, grant, desktop, bound_to_self=False, locks=locks)
        if problem is not None:
            raise CoordinationError(f"inherited custody ended ({problem[0]}); no further input is admitted")
    if reservation:
        row = db.execute("SELECT * FROM reservations WHERE token=?", (reservation,)).fetchone()
        if row is None or row["state"] != "active" or row["owner"] != owner or row["desktop"] != desktop:
            raise CoordinationError("reservation revoked or belongs to another desktop/session")


def check_ownership(*, token, owner, reservation, desktop, registry=None):
    """A claim's check from another process: the session browser holder re-checks the command's
    claim immediately before dispatching on its behalf."""
    registry = registry or Coordinator()
    with registry.db() as db:
        _check_ownership(db, token, owner, reservation, desktop, registry.locks)
        # A failed cancellation write can leave an active row until the next prune.
        # Never dispatch on another process's behalf once its kernel lock has gone.
        if not _lock_held(registry.locks / token):
            raise CoordinationError("ownership ended; no further input is admitted")


class Claim:
    def __init__(self, registry, owner, resources, reservation, timeout, grant=None):
        self.registry, self.owner, self.resources = registry, owner, sorted(set(resources))
        self.reservation, self.timeout = reservation, timeout
        self.desktop, self.token = desktop_id(), uuid.uuid4().hex
        self.grant = (os.environ.get(GRANT_ENV, "") if grant is None else grant).strip()
        self.lock = None
        self.abandoned = False
        #: why a live check could not confirm ownership; once set, every later check refuses
        self.unconfirmed: str | None = None

    def _parent_waiver(self, db, resources) -> tuple[str, int] | None:
        """The parent request token and queue position this claim may pass, or None without a grant.

        Raises when a grant was offered but cannot be honoured: inherited custody fails closed."""
        if not self.grant:
            return None
        problem = _grant_problem(db, self.grant, self.desktop, bound_to_self=True, locks=self.registry.locks)
        if problem is not None:
            raise CoordinationError(f"inherited custody refused ({problem[0]})")
        grant = db.execute("SELECT * FROM grants WHERE token=?", (self.grant,)).fetchone()
        granted = json.loads(grant["resources"])
        parent = db.execute("SELECT * FROM requests WHERE token=?", (grant["parent"],)).fetchone()
        # Strict scope: a stage acquires only what was lent to it, plus its own session bookkeeping.
        outside = [r for r in resources if not covered(r, granted) and not r.startswith("session/")]
        if outside:
            raise CoordinationError(f"inherited custody refused (outside the grant: {sorted(outside)})")
        return grant["parent"], parent["seq"]

    async def _await_binding(self) -> None:
        # The parent binds the grant right after spawning the stage; wait for that, not for owners.
        deadline = asyncio.get_running_loop().time() + GRANT_BIND_WAIT_S
        while True:
            with self.registry.db() as db:
                problem = _grant_problem(db, self.grant, self.desktop, bound_to_self=True)
            if problem is None or problem[0] != "pending":
                return
            if asyncio.get_running_loop().time() >= deadline:
                raise CoordinationError("inherited custody refused (grant never bound)")
            await asyncio.sleep(0.01)

    def _check(self, db):
        if self.unconfirmed:
            raise CoordinationError(self.unconfirmed)
        _check_ownership(db, self.token, self.owner, self.reservation, self.desktop, self.registry.locks)

    def _check_readonly(self, cache: dict[str, Any]) -> None:
        path = self.registry.path
        wait = LIVE_CHECK_WAIT_S if _LIVE_INPUT.get() else 5
        try:
            st = os.stat(path)
        except FileNotFoundError:
            _close_glide_cache(cache)
            with self.registry.db(wait=wait) as db:
                self._check(db)
            return
        key = (str(path), st.st_dev, st.st_ino)
        db = cache.get("db")
        try:
            if db is None or cache.get("key") != key:
                _close_glide_cache(cache)
                db = None
                uri = "file:" + urllib.parse.quote(str(path), safe="/") + "?mode=ro"
                db = sqlite3.connect(uri, uri=True, timeout=wait, isolation_level=None)
                db.row_factory = sqlite3.Row
                cache["db"] = db
                cache["key"] = key
            db.execute("BEGIN DEFERRED")
            self._check(db)
            if db.in_transaction:
                db.execute("COMMIT")
        except sqlite3.OperationalError as exc:
            if db is not None:
                with contextlib.suppress(sqlite3.Error):
                    if db.in_transaction:
                        db.execute("ROLLBACK")
            if _LIVE_INPUT.get() and _lock_wait_expired(exc):
                self.unconfirmed = (
                    f"ownership not confirmed: the registry stayed locked for "
                    f"{LIVE_CHECK_WAIT_S * 1000:.0f} ms; no further input is admitted"
                )
                raise CoordinationError(self.unconfirmed) from exc
            raise
        except BaseException:
            if db is not None:
                with contextlib.suppress(sqlite3.Error):
                    if db.in_transaction:
                        db.execute("ROLLBACK")
            raise

    def check(self):
        if self.unconfirmed:
            raise CoordinationError(self.unconfirmed)
        glide_cache = _READONLY_GLIDE_DB.get()
        if glide_cache is not None:
            self._check_readonly(glide_cache)
            return
        if not _LIVE_INPUT.get():
            with self.registry.db() as db:
                self._check(db)
            return
        # Still BEGIN IMMEDIATE and the same reads: only the wait for another writer is bounded.
        try:
            with self.registry.db(wait=LIVE_CHECK_WAIT_S) as db:
                self._check(db)
        except sqlite3.OperationalError as exc:
            if not _lock_wait_expired(exc):
                raise
            self.unconfirmed = (f"ownership not confirmed: the registry stayed locked for "
                                f"{LIVE_CHECK_WAIT_S * 1000:.0f} ms; no further input is admitted")
            raise CoordinationError(self.unconfirmed) from exc

    async def expand(self, extra_resources: list[str]) -> list[str]:
        """Add ``extra_resources`` to this active claim once no other owner conflicts."""
        add = sorted(set(extra_resources) - set(self.resources))
        if not add:
            return list(self.resources)
        combined = sorted(set(self.resources) | set(add))
        deadline = asyncio.get_running_loop().time() + self.timeout
        while True:
            with self.registry.db() as db:
                self.registry._prune(db)
                self._check(db)
                waiver = self._parent_waiver(db, add)
                blocked = False
                for row in db.execute("SELECT * FROM reservations WHERE state='active'"):
                    if row["token"] == self.reservation:
                        continue
                    if self.registry.overlap(self.desktop, add, row):
                        blocked = True
                        break
                if not blocked:
                    for row in db.execute("SELECT * FROM requests WHERE token != ?", (self.token,)):
                        if waiver is not None and row["token"] == waiver[0]:
                            continue
                        if row["state"] in {"active", "revoked", "orphaned"} and self.registry.overlap(
                            self.desktop, add, row
                        ):
                            blocked = True
                            break
                if not blocked:
                    db.execute("UPDATE requests SET resources=? WHERE token=?", (json.dumps(combined), self.token))
                    self.resources = combined
                    return list(self.resources)
            if asyncio.get_running_loop().time() >= deadline:
                raise CoordinationError("resources busy; inspect footwork control status for owners and waiters")
            await asyncio.sleep(0.025)

    async def __aenter__(self):
        self.lock = (self.registry.locks / self.token).open("a+")
        fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            if self.grant:
                await self._await_binding()
            with self.registry.db() as db:
                db.execute("INSERT INTO requests (token,owner,desktop,resources,state,reservation,pid,grant_token) "
                           "VALUES (?,?,?,?,?,?,?,?)", (self.token, self.owner, self.desktop,
                           json.dumps(self.resources), "waiting", self.reservation, os.getpid(),
                           self.grant or None))
            deadline = asyncio.get_running_loop().time() + self.timeout
            while True:
                with self.registry.db() as db:
                    self.registry._prune(db)
                    own = db.execute("SELECT * FROM requests WHERE token=?", (self.token,)).fetchone()
                    if own is None or own["state"] == "revoked":
                        raise CoordinationError("waiting request canceled")
                    # A stage queues where its granting parent stands, not behind the parent's waiters.
                    waiver = self._parent_waiver(db, self.resources)
                    position = own["seq"] if waiver is None else waiver[1]
                    saved = None
                    if self.reservation:
                        saved = db.execute("SELECT * FROM reservations WHERE token=?",
                                           (self.reservation,)).fetchone()
                        if (saved is None or saved["state"] != "active" or saved["owner"] != self.owner
                                or saved["desktop"] != self.desktop):
                            raise CoordinationError("reservation unavailable; explicit handoff required")
                    blocked = False
                    blocking_reservations: list[dict[str, Any]] = []
                    for row in db.execute("SELECT * FROM reservations WHERE state='active'"):
                        if row["token"] == self.reservation:
                            continue
                        if self.registry.overlap(self.desktop, self.resources, row):
                            blocked = True
                            blocking_reservations.append(dict(row))
                    for row in db.execute("SELECT * FROM requests WHERE token != ?", (self.token,)):
                        if waiver is not None and row["token"] == waiver[0]:
                            continue
                        # Active revoked commands retain ownership through cleanup.
                        # A waiter blocked by our reservation cannot go first:
                        # making this owner wait would prevent the take continuing.
                        # Same-reservation waiters are not blocked by that token
                        # and retain their normal FIFO position.
                        blocked_by_reservation = (
                            saved is not None and row["state"] == "waiting"
                            and row["reservation"] != self.reservation
                            and self.registry.overlap(row["desktop"], json.loads(row["resources"]), saved)
                        )
                        if ((row["state"] in {"active", "revoked", "orphaned"}
                             or (row["seq"] < position and not blocked_by_reservation))
                                and self.registry.overlap(self.desktop, self.resources, row)):
                            blocked = True
                    if not blocked:
                        db.execute("UPDATE requests SET state='active' WHERE token=?", (self.token,))
                        return self
                if asyncio.get_running_loop().time() >= deadline:
                    stale = next(
                        (
                            r
                            for r in blocking_reservations
                            if r.get("owner_pid") is not None and not pid_alive(r.get("owner_pid"))
                        ),
                        None,
                    )
                    if stale is not None:
                        pid_desc = f"holder owner_pid={stale['owner_pid']} is no longer running"
                        raise CoordinationError(
                            f"resources busy; held by active reservation {stale['token']} "
                            f"(owner={stale['owner']!r}, {pid_desc}); "
                            f"inspect `footwork control status` and release if stale with "
                            f"`footwork control yield {stale['token']}`"
                        )
                    if blocking_reservations:
                        held = blocking_reservations[0]
                        raise CoordinationError(
                            f"resources busy; held by active reservation {held['token']} "
                            f"(owner={held['owner']!r}, owner_pid={held.get('owner_pid')}); "
                            f"inspect `footwork control status` for owners and waiters or release with "
                            f"`footwork control yield {held['token']}`"
                        )
                    raise CoordinationError("resources busy; inspect footwork control status for owners and waiters")
                await asyncio.sleep(0.025)
        except BaseException:
            self.close()
            raise

    def close(self):
        if self.abandoned:
            return
        try:
            with self.registry.db() as db:
                db.execute("DELETE FROM requests WHERE token=?", (self.token,))
        finally:
            if self.lock is not None:
                self.lock.close()
                self.lock = None
            (self.registry.locks / self.token).unlink(missing_ok=True)

    def abandon(self):
        """Stop holding the request without giving its resources up: the row stays, and once this
        process's lock is gone the registry marks a desktop owner's row orphaned, which blocks every
        other owner until ``footwork control recover TOKEN --input-cleaned``. For an owner that cannot
        say it let go of the input it held. Closing the claim afterwards changes nothing: no caller
        has to remember not to."""
        self.abandoned = True
        if self.lock is not None:
            self.lock.close()
            self.lock = None

    async def __aexit__(self, *exc):
        self.close()


@contextlib.contextmanager
def activated(claim):
    token = _CURRENT.set(claim)
    try:
        yield
    finally:
        _CURRENT.reset(token)


def _close_glide_cache(cache: dict[str, Any]) -> None:
    db = cache.pop("db", None)
    cache.pop("key", None)
    if db is not None:
        with contextlib.suppress(sqlite3.Error):
            db.close()


@contextlib.contextmanager
def readonly_glide_checks():
    """Reuse one inode-checked read-only SQLite handle across ``play_move`` samples."""
    if _READONLY_GLIDE_DB.get() is not None:
        yield
        return
    cache: dict[str, Any] = {}
    token = _READONLY_GLIDE_DB.set(cache)
    try:
        yield
    finally:
        _READONLY_GLIDE_DB.reset(token)
        _close_glide_cache(cache)


def checkpoint() -> None:
    claim = _CURRENT.get()
    if claim is not None:
        claim.check()


def abandon_current() -> str | None:
    """Abandon the claim the running command acts under (see ``Claim.abandon``); its token, or None
    when the command acts under none."""
    claim = _CURRENT.get()
    if claim is None:
        return None
    claim.abandon()
    return claim.token


def cancelled() -> bool:
    try:
        checkpoint()
        return False
    except CoordinationError:
        return True


class GuardedDriver:
    """Fence RPC boundaries. An already admitted SDK RPC finishes under ownership.

    SDK shutdown and release operations remain available for owned-input cleanup.
    """
    def __init__(self, driver):
        self._driver = driver

    def __getattr__(self, name):
        value = getattr(self._driver, name)
        if not callable(value) or name in {"shutdown", "close"}:
            return value

        async def call(*args, **kwargs):
            readonly = name in {"list_apps", "list_windows", "get_window_state", "verify_state"}
            if name == "call_tool" and args:
                readonly = args[0] in {"get_browser_state", "get_screen_size", "get_window_state", "screenshot"}
            if not readonly:
                checkpoint()
            return await value(*args, **kwargs)
        return call


def guard_driver(driver):
    return GuardedDriver(driver) if _CURRENT.get() is not None else driver


def _owning_input(fn, /, *args, **kwargs):
    # asyncio.to_thread runs this in a copy of the caller's context: the mark stays in the worker.
    _LIVE_INPUT.set(True)
    return fn(*args, **kwargs)


async def owned_thread(fn, *args, **kwargs):
    """Task cancellation cannot abandon a thread that still owns pointer input.

    The thread's ownership checks wait at most ``LIVE_CHECK_WAIT_S`` for the registry's write lock."""
    task = asyncio.create_task(asyncio.to_thread(_owning_input, fn, *args, **kwargs))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        claim = _CURRENT.get()
        # Fence the shared claim before yielding. Make the normal durable write off the
        # event loop so a locked registry never blocks stop signals or worker cleanup.
        pending = [task]
        if claim is not None:
            claim.unconfirmed = claim.unconfirmed or "ownership cancelled; no further input is admitted"
            pending.append(asyncio.create_task(asyncio.to_thread(claim.registry.revoke, claim.token)))
        # Repeated cancellation must not detach the writer or the input owner. Keep the
        # kernel lock until both are done, even if the writer itself fails.
        draining = asyncio.gather(*pending, return_exceptions=True)
        while not draining.done():
            try:
                await asyncio.shield(draining)
            except asyncio.CancelledError:
                continue
        if claim is not None:
            from jevdual.drag import ButtonMayBeDown

            worker, revoke = draining.result()
            if isinstance(revoke, BaseException) or isinstance(worker, ButtonMayBeDown):
                claim.abandon()
        raise
