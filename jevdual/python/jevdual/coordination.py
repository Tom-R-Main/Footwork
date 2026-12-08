"""Cooperative ownership across CLI processes, independent of durable authority databases.

The registry arbitrates resources; a kernel lock keeps an active request owned until
its dispatch, readback and cleanup finish. Revocation fences subsequent RPCs, never
hands an in-flight transaction to a new owner. Reservations deliberately have no TTL.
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
import uuid
from pathlib import Path
from typing import Any


class CoordinationError(RuntimeError):
    code = "coordination_refused"


_CURRENT: contextvars.ContextVar[Any] = contextvars.ContextVar("footwork_owner", default=None)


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
            requests = [
                dict(row) | {"resources": json.loads(row["resources"])}
                for row in db.execute("SELECT * FROM requests")
            ]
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

    def reserve(self, claim: Claim, resources: list[str], *, owner_pid: int | None = None) -> str:
        with self.db() as db:
            claim._check(db)
            if not set(resources).issubset(claim.resources):
                raise CoordinationError("reservation requires ownership of every requested resource")
            token = uuid.uuid4().hex
            pid = None if owner_pid is None else int(owner_pid)
            db.execute(
                "INSERT INTO reservations (token, owner, desktop, resources, state, owner_pid) VALUES (?,?,?,?,?,?)",
                (token, claim.owner, claim.desktop, json.dumps(resources), "active", pid),
            )
            return token

    def claim(self, owner: str, resources: list[str], *, reservation: str = "", timeout: float = 30):
        return Claim(self, owner, resources, reservation, timeout)


def _check_ownership(db, token, owner, reservation, desktop):
    row = db.execute("SELECT state FROM requests WHERE token=?", (token,)).fetchone()
    if row is None or row["state"] != "active":
        raise CoordinationError("ownership revoked; no further input is admitted")
    if reservation:
        row = db.execute("SELECT * FROM reservations WHERE token=?", (reservation,)).fetchone()
        if row is None or row["state"] != "active" or row["owner"] != owner or row["desktop"] != desktop:
            raise CoordinationError("reservation revoked or belongs to another desktop/session")


def check_ownership(*, token, owner, reservation, desktop, registry=None):
    """A claim's check from another process: the session browser holder re-checks the command's
    claim immediately before dispatching on its behalf."""
    with (registry or Coordinator()).db() as db:
        _check_ownership(db, token, owner, reservation, desktop)


class Claim:
    def __init__(self, registry, owner, resources, reservation, timeout):
        self.registry, self.owner, self.resources = registry, owner, sorted(set(resources))
        self.reservation, self.timeout = reservation, timeout
        self.desktop, self.token = desktop_id(), uuid.uuid4().hex
        self.lock = None
        self.abandoned = False

    def _check(self, db):
        _check_ownership(db, self.token, self.owner, self.reservation, self.desktop)

    def check(self):
        with self.registry.db() as db:
            self._check(db)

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
                blocked = False
                for row in db.execute("SELECT * FROM reservations WHERE state='active'"):
                    if row["token"] == self.reservation:
                        continue
                    if self.registry.overlap(self.desktop, add, row):
                        blocked = True
                        break
                if not blocked:
                    for row in db.execute("SELECT * FROM requests WHERE token != ?", (self.token,)):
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
            with self.registry.db() as db:
                db.execute("INSERT INTO requests (token,owner,desktop,resources,state,reservation,pid) "
                           "VALUES (?,?,?,?,?,?,?)", (self.token, self.owner, self.desktop,
                           json.dumps(self.resources), "waiting", self.reservation, os.getpid()))
            deadline = asyncio.get_running_loop().time() + self.timeout
            while True:
                with self.registry.db() as db:
                    self.registry._prune(db)
                    own = db.execute("SELECT * FROM requests WHERE token=?", (self.token,)).fetchone()
                    if own is None or own["state"] == "revoked":
                        raise CoordinationError("waiting request canceled")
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
                             or (row["seq"] < own["seq"] and not blocked_by_reservation))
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


async def owned_thread(fn, *args, **kwargs):
    """Task cancellation cannot abandon a thread that still owns pointer input."""
    task = asyncio.create_task(asyncio.to_thread(fn, *args, **kwargs))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        claim = _CURRENT.get()
        if claim is not None:
            claim.registry.revoke(claim.token)
        # Retain resource ownership until the thread's finally block releases input.
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                continue
            except BaseException:  # noqa: BLE001 - drain worker before inspecting failure
                break
        # Inspect worker failure before re-raising cancellation: if the worker could not establish
        # button release (ButtonMayBeDown), abandon the claim so the desktop stays orphaned.
        if not task.cancelled():
            exc = task.exception()
            if exc is not None:
                from jevdual.drag import ButtonMayBeDown

                if isinstance(exc, ButtonMayBeDown) and claim is not None:
                    claim.abandon()
        raise
