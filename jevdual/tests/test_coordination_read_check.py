"""Ownership checks on the input path read the registry without its write lock (GPC1).

Each test uses a real disposable registry; the cross-process ones use real processes. No desktop."""
from __future__ import annotations

import asyncio
import multiprocessing
import os
import sqlite3
import time

import pytest
from jevdual import drag
from jevdual.coordination import (
    CoordinationError,
    Coordinator,
    activated,
    cancelled,
    check_ownership,
    checkpoint,
)

CTX = multiprocessing.get_context("spawn")


def _hold_write_lock(path, began, release):
    db = sqlite3.connect(path, timeout=5, isolation_level=None)
    db.execute("BEGIN IMMEDIATE")
    began.set()
    release.wait(5)
    db.rollback()
    db.close()


def _revoke(path, token):
    Coordinator(path).revoke(token)


def _stage(path, grant, conn):
    """A stage process in its own session, holding inherited custody; answers each "check"."""
    os.setsid()

    async def run():
        async with Coordinator(path).claim("stage", ["desktop"], timeout=5, grant=grant) as claim:
            conn.send("active")
            while conn.recv() == "check":
                try:
                    claim.check()
                    conn.send("ok")
                except CoordinationError as exc:
                    conn.send(str(exc))
            conn.send("closing")
    try:
        asyncio.run(run())
    except CoordinationError as exc:
        conn.send(f"refused: {exc}")


def _start_stage(registry, parent, path, *, ttl_s=60.0):
    token = registry.issue_grant(parent, ["desktop"], ttl_s=ttl_s, label="test")
    ours, theirs = CTX.Pipe()
    proc = CTX.Process(target=_stage, args=(path, token, theirs))
    proc.start()
    registry.bind_grant(token, proc.pid)
    assert ours.poll(10) and ours.recv() == "active"
    return token, proc, ours


def _ask(conn):
    conn.send("check")
    assert conn.poll(10)
    return conn.recv()


def _stop(proc, conn):
    conn.send("stop")
    proc.join(10)
    assert proc.exitcode == 0


async def test_check_does_not_queue_behind_another_process_write_lock(tmp_path):
    path = tmp_path / "registry.sqlite"
    registry = Coordinator(path)
    async with registry.claim("film", ["desktop"]) as claim:
        began, release = CTX.Event(), CTX.Event()
        holder = CTX.Process(target=_hold_write_lock, args=(path, began, release))
        holder.start()
        try:
            assert began.wait(10)
            started = time.monotonic()
            claim.check()
            check_ownership(token=claim.token, owner=claim.owner, reservation="", desktop=claim.desktop,
                            registry=registry)
            read_s = time.monotonic() - started
            # the write path still waits for the lock: the mechanism the read path avoids
            timer = asyncio.get_running_loop().call_later(0.3, release.set)
            started = time.monotonic()
            with registry.db():
                pass
            write_s = time.monotonic() - started
            timer.cancel()
        finally:
            release.set()
            holder.join(10)
        assert read_s < 0.1
        assert write_s >= 0.25


async def test_revocation_from_another_process_stops_the_next_sample(tmp_path):
    path = tmp_path / "registry.sqlite"
    async with Coordinator(path).claim("film", ["desktop"]) as claim:
        posts = []

        class Clock:
            t = 0.0

            def now(self):
                return self.t

            def sleep_until(self, t):
                self.t = max(self.t, t)

        class Poster:
            loc = (0.0, 0.0)

            def location(self):
                return self.loc

            def foreign_input(self):
                return None

            def move(self, x, y):
                checkpoint()
                posts.append((x, y))
                self.loc = (x, y)
                if len(posts) == 2:  # another process revokes between two samples
                    proc = CTX.Process(target=_revoke, args=(path, claim.token))
                    proc.start()
                    proc.join(10)

        samples = tuple(drag.Sample(i * 0.01, float(i), 0.0) for i in range(6))
        plan = drag.DragPlan((0.0, 0.0), (5.0, 0.0), samples, "test", 1.0)
        with activated(claim):
            result = drag.play_move(plan, Poster(), Clock())
            assert cancelled()
            with pytest.raises(CoordinationError, match="ownership revoked"):
                claim.check()
        assert result.outcome == "aborted:cancelled"
        assert posts == [(1.0, 0.0), (2.0, 0.0)]


async def test_inherited_custody_check_refuses_expiry_end_revocation_and_a_dead_parent(tmp_path):
    path = tmp_path / "registry.sqlite"
    registry = Coordinator(path)

    # expiry
    async with registry.claim("worker", ["desktop"]) as parent:
        token, proc, conn = _start_stage(registry, parent, path, ttl_s=1.0)
        assert _ask(conn) == "ok"
        await asyncio.sleep(1.1)
        assert "grant expired" in _ask(conn)
        _stop(proc, conn)

    # ended grant
    async with registry.claim("worker", ["desktop"]) as parent:
        token, proc, conn = _start_stage(registry, parent, path)
        assert _ask(conn) == "ok"
        registry.end_grant(token)
        assert "ownership revoked" in _ask(conn)
        _stop(proc, conn)

    # parent revoked from another process
    async with registry.claim("worker", ["desktop"]) as parent:
        token, proc, conn = _start_stage(registry, parent, path)
        assert _ask(conn) == "ok"
        revoker = CTX.Process(target=_revoke, args=(path, parent.token))
        revoker.start()
        revoker.join(10)
        assert "ownership revoked" in _ask(conn)
        _stop(proc, conn)

    # parent gone: its kernel lock is released while its row still says active
    async with registry.claim("worker", ["desktop"]) as parent:
        token, proc, conn = _start_stage(registry, parent, path)
        assert _ask(conn) == "ok"
        parent.lock.close()
        parent.lock = None
        assert "granting owner is no longer active" in _ask(conn)
        _stop(proc, conn)


async def test_a_replaced_registry_refuses(tmp_path):
    path = tmp_path / "registry.sqlite"
    async with Coordinator(path).claim("film", ["desktop"]) as claim:
        claim.check()
        Coordinator(tmp_path / "other.sqlite")
        os.replace(tmp_path / "other.sqlite", path)
        with pytest.raises(CoordinationError, match="ownership revoked"):
            claim.check()
        with activated(claim):
            assert cancelled()


async def test_a_removed_registry_refuses_and_is_not_recreated_by_a_check(tmp_path):
    path = tmp_path / "registry.sqlite"
    claim = await Coordinator(path).claim("film", ["desktop"]).__aenter__()
    try:
        path.unlink()
        with pytest.raises(sqlite3.OperationalError):
            claim.check()
        assert not path.exists()
    finally:
        claim.lock.close()
        claim.lock = None


async def test_the_check_transaction_cannot_write(tmp_path):
    registry = Coordinator(tmp_path / "registry.sqlite")
    async with registry.claim("film", ["desktop"]) as claim:
        with pytest.raises(sqlite3.OperationalError), registry.read() as db:
            db.execute("UPDATE requests SET state='revoked' WHERE token=?", (claim.token,))
        claim.check()


async def test_cleanup_and_orphaning_are_unchanged(tmp_path):
    registry = Coordinator(tmp_path / "registry.sqlite")
    async with registry.claim("film", ["desktop"]) as claim:
        claim.check()
    assert registry.status()["requests"] == []
    assert not (registry.locks / claim.token).exists()

    abandoned = await registry.claim("film", ["desktop"]).__aenter__()
    abandoned.check()
    abandoned.abandon()
    abandoned.close()
    rows = registry.status()["requests"]
    assert [(r["token"], r["state"]) for r in rows] == [(abandoned.token, "orphaned")]
    with pytest.raises(CoordinationError):
        abandoned.check()
    registry.recover(abandoned.token)
    assert registry.status()["requests"] == []


async def test_diagnostic_poster_fences_before_its_recorded_post(tmp_path):
    from evals.g2_cadence import SimPoster, _gesture_points

    registry = Coordinator(tmp_path / "registry.sqlite")
    async with registry.claim("film", ["desktop"]) as claim:
        recorded = []

        class Trace:
            def post(self, event, x, y, call):
                recorded.append(event)
                return call()

        poster = SimPoster((0.0, 0.0), 0.0)
        poster.record_posts(Trace())
        with activated(claim):
            poster.move(1.0, 1.0)
            registry.revoke(claim.token)
            with pytest.raises(CoordinationError):
                poster.move(2.0, 2.0)
        assert recorded == ["move"]
        assert poster.location() == (1.0, 1.0)
    start, end, target = _gesture_points(3)
    assert _gesture_points(3) == (start, end, target)
    assert 300 <= ((start[0] - end[0]) ** 2 + (start[1] - end[1]) ** 2) ** 0.5 <= 900
