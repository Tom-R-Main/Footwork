"""A thread that owns input does not wait seconds for the registry's write lock (BLW1).

Another process's open ``BEGIN IMMEDIATE`` used to hold an in-flight ownership check for the whole
5 s busy timeout. During that time a stop went unseen and a drag kept its button down, and then
``sqlite3.OperationalError`` escaped where the poster contract expects ``CoordinationError``. A check
made inside ``owned_thread`` now waits at most ``LIVE_CHECK_WAIT_S`` and then refuses, as a revocation
does. Every other check and every registry write keeps the 5 s wait.

Each test uses a disposable registry, a real second process holding the write lock, and the real
``play_drag``/``play_move`` with a synthetic poster. No desktop."""
from __future__ import annotations

import asyncio
import multiprocessing
import sqlite3
import threading

import pytest
from jevdual import coordination, drag
from jevdual.coordination import (
    CoordinationError,
    Coordinator,
    _mono,
    activated,
    cancelled,
    checkpoint,
    owned_thread,
)

CTX = multiprocessing.get_context("spawn")
SAMPLES = tuple(drag.Sample(i * 0.01, float(i), 0.0) for i in range(8))
PLAN = drag.DragPlan((0.0, 0.0), (7.0, 0.0), SAMPLES, "test", 1.0)


def _hold(path, take, began, release, hold_s, released_at):
    """Another process's write transaction: opened on ``take``, kept until ``release`` or ``hold_s``."""
    db = sqlite3.connect(path, timeout=5, isolation_level=None)
    take.wait(30)
    db.execute("BEGIN IMMEDIATE")
    began.set()
    release.wait(hold_s)
    released_at.value = _mono()
    db.rollback()
    db.close()


class Holder:
    def __init__(self, path, *, hold_s=10.0):
        self.take, self.began, self.release = CTX.Event(), CTX.Event(), CTX.Event()
        self.released_at = CTX.Value("d", 0.0)
        self.proc = CTX.Process(target=_hold, args=(path, self.take, self.began, self.release, hold_s,
                                                    self.released_at))
        self.proc.start()
        self.taken_at = None

    def acquire(self):
        """Return once the other process holds the registry's write lock."""
        if self.taken_at is None:
            self.take.set()
            assert self.began.wait(15)
            self.taken_at = _mono()

    def stop(self):
        self.take.set()
        self.release.set()
        self.proc.join(15)
        assert self.proc.exitcode == 0


class Clock:
    """Sleeps return at once: only the registry's own wait takes real time."""

    t = 0.0

    def now(self):
        return self.t

    def sleep_until(self, t):
        self.t = max(self.t, t)


class Poster:
    """Checks ownership before every move, down and drag post, as QuartzPoster does. The release and
    Escape are not gated. ``errors`` keeps what ``GestureTrace.post`` keeps: the event and the type name."""

    def __init__(self, on_drag=None):
        self.loc = (0.0, 0.0)
        self.posts: list[tuple[str, float]] = []
        self.errors: list[dict] = []
        self.on_drag = on_drag

    def _post(self, event, x, y, *, gated=True):
        try:
            if gated:
                checkpoint()
        except BaseException as exc:
            self.errors.append({"event": event, "error": type(exc).__name__})
            raise
        self.posts.append((event, _mono()))
        self.loc = (x, y)

    def move(self, x, y):
        self._post("move", x, y)

    def down(self, x, y):
        self._post("down", x, y)

    def drag(self, x, y):
        self._post("drag", x, y)
        if self.on_drag is not None:
            self.on_drag(sum(event == "drag" for event, _ in self.posts))

    def up(self, x, y):
        self._post("up", x, y, gated=False)

    def escape(self):
        self.posts.append(("escape", _mono()))

    def location(self):
        return self.loc

    def foreign_input(self):
        return None

    def events(self, since=float("-inf")):
        return [event for event, t in self.posts if t >= since]

    def time_of(self, event):
        return next(t for e, t in self.posts if e == event)


async def test_a_held_registry_lock_mid_drag_releases_the_button_within_the_bound(tmp_path):
    path = tmp_path / "registry.sqlite"
    registry = Coordinator(path)
    holder = Holder(path)
    stop = threading.Event()

    def on_drag(n):
        if n == 2:
            holder.acquire()
            threading.Timer(0.1, stop.set).start()  # a stop signal arrives while the next check waits

    poster = Poster(on_drag)
    async with registry.claim("film", ["desktop"]) as claim:
        failure = None
        try:
            with activated(claim):
                result = await owned_thread(drag.play_drag, PLAN, poster, Clock(), cancelled=stop.is_set)
        except Exception as exc:  # noqa: BLE001 - reported by the assertion below
            failure = exc
        finally:
            ended = _mono()
            holder.stop()
        waited = ended - holder.taken_at
        assert failure is None, f"{type(failure).__name__} after {waited:.2f} s, events {poster.events()}"
        assert result.outcome == "aborted:cancelled"
        assert result.escape_sent and result.release_posted
        assert poster.events(since=holder.taken_at) == ["escape", "up"]
        assert poster.time_of("up") - holder.taken_at < 1.0
        assert poster.time_of("up") < holder.released_at.value
        # no further input is admitted under this claim, even with the registry free again
        with pytest.raises(CoordinationError, match="registry stayed locked"):
            claim.check()


@pytest.mark.parametrize("when", ["before the gesture", "at the press"])
async def test_a_held_registry_lock_before_the_press_posts_nothing(tmp_path, when):
    path = tmp_path / "registry.sqlite"
    registry = Coordinator(path)
    holder = Holder(path)

    def probe():
        # play_drag reads its stop flag after its own ownership check and before the press's check
        holder.acquire()
        return False

    poster = Poster()
    async with registry.claim("drag", ["desktop"]) as claim:
        failure, result = None, None
        try:
            if when == "before the gesture":
                holder.acquire()
            with activated(claim):
                result = await owned_thread(drag.play_drag, PLAN, poster, Clock(), cancelled=probe)
        except Exception as exc:  # noqa: BLE001 - examined below
            failure = exc
        finally:
            ended = _mono()
            holder.stop()
        waited = ended - holder.taken_at
        assert not isinstance(failure, sqlite3.OperationalError), (
            f"{failure!r} after {waited:.2f} s, events {poster.events()}, errors {poster.errors}")
        assert waited < 1.0
        assert poster.posts == []
        # point_drag keeps (abandons) the claim only for a down error other than CoordinationError
        assert all(e["error"] == "CoordinationError" for e in poster.errors if e["event"] == "down")
        if when == "before the gesture":
            assert isinstance(failure, CoordinationError) and poster.errors == []
        else:
            assert failure is None
            assert poster.errors == [{"event": "down", "error": "CoordinationError"}]
            assert result.outcome == "aborted:cancelled"
            assert not result.press_attempted and not result.release_posted and not result.escape_sent


async def test_a_cancelled_task_stops_input_before_a_held_lock_is_given_back(tmp_path):
    path = tmp_path / "registry.sqlite"
    registry = Coordinator(path)
    holder = Holder(path, hold_s=1.0)  # gives the lock back by itself after 1 s
    loop = asyncio.get_running_loop()
    taken = asyncio.Event()

    def on_drag(n):
        if n == 2:
            holder.acquire()
            loop.call_soon_threadsafe(taken.set)

    poster = Poster(on_drag)
    async with registry.claim("film", ["desktop"]) as claim:
        try:
            with activated(claim):
                task = asyncio.create_task(owned_thread(drag.play_drag, PLAN, poster, Clock()))
                await taken.wait()
                task.cancel()  # owned_thread revokes, then waits for the worker's cleanup
                with pytest.raises(asyncio.CancelledError):
                    await task
        finally:
            holder.stop()
        assert poster.events(since=holder.taken_at) == ["escape", "up"]
        assert poster.time_of("up") < holder.released_at.value
        assert [r["state"] for r in registry.status()["requests"]] == ["revoked"]
    assert registry.status()["requests"] == []


async def test_checks_outside_owned_threads_and_registry_writes_still_wait(tmp_path):
    path = tmp_path / "registry.sqlite"
    registry = Coordinator(path)
    async with registry.claim("film", ["desktop"]) as claim:
        await owned_thread(claim.check)  # a live check passes while the registry is free

        for where in ("event loop", "plain thread"):
            holder = Holder(path, hold_s=0.3)
            holder.acquire()
            with activated(claim):
                if where == "event loop":
                    checkpoint()
                else:
                    await asyncio.to_thread(checkpoint)
            done = _mono()
            holder.stop()
            assert done >= holder.released_at.value, where

        holder = Holder(path, hold_s=0.3)
        holder.acquire()
        registry.status()
        done = _mono()
        holder.stop()
        assert done >= holder.released_at.value
        claim.check()


async def test_a_refused_live_check_latches_and_cleanup_and_orphaning_are_unchanged(tmp_path):
    path = tmp_path / "registry.sqlite"
    registry = Coordinator(path)
    async with registry.claim("film", ["desktop"]) as claim:
        holder = Holder(path)
        holder.acquire()
        try:
            with pytest.raises(CoordinationError, match="registry stayed locked"):
                await owned_thread(claim.check)
        finally:
            holder.stop()
        with pytest.raises(CoordinationError, match="registry stayed locked"):
            claim.check()
        with pytest.raises(CoordinationError, match="registry stayed locked"):
            await owned_thread(claim.check)
        with activated(claim):
            assert cancelled()
        # the refusal wrote nothing: the request is still the owner's until it closes
        assert [r["state"] for r in registry.status()["requests"]] == ["active"]
    assert registry.status()["requests"] == []
    assert not (registry.locks / claim.token).exists()

    abandoned = await registry.claim("film", ["desktop"]).__aenter__()
    holder = Holder(path)
    holder.acquire()
    try:
        with pytest.raises(CoordinationError):
            await owned_thread(abandoned.check)
    finally:
        holder.stop()
    abandoned.abandon()
    abandoned.close()
    rows = registry.status()["requests"]
    assert [(r["token"], r["state"]) for r in rows] == [(abandoned.token, "orphaned")]
    registry.recover(abandoned.token)
    assert registry.status()["requests"] == []


def _revoke(path, token):
    Coordinator(path).revoke(token)


async def test_revocation_from_another_process_stops_the_next_sample_in_an_owned_thread(tmp_path):
    path = tmp_path / "registry.sqlite"
    async with Coordinator(path).claim("film", ["desktop"]) as claim:
        def on_move(n):
            if n == 2:
                proc = CTX.Process(target=_revoke, args=(path, claim.token))
                proc.start()
                proc.join(15)

        class MovePoster(Poster):
            def move(self, x, y):
                super().move(x, y)
                on_move(sum(event == "move" for event, _ in self.posts))

        poster = MovePoster()
        with activated(claim):
            result = await owned_thread(drag.play_move, PLAN, poster, Clock())
        assert result.outcome == "aborted:cancelled"
        assert poster.events() == ["move", "move"]
        with pytest.raises(CoordinationError, match="ownership revoked"):
            claim.check()


async def test_a_registry_error_other_than_a_held_lock_is_not_rewritten(tmp_path):
    path = tmp_path / "registry.sqlite"
    claim = await Coordinator(path).claim("film", ["desktop"]).__aenter__()
    try:
        path.unlink()
        with pytest.raises(sqlite3.OperationalError, match="no such table"):
            await owned_thread(claim.check)
    finally:
        claim.lock.close()
        claim.lock = None


def test_the_live_wait_is_inside_the_gap_a_moving_gesture_may_go_without_a_post():
    assert 0 < coordination.LIVE_CHECK_WAIT_S <= drag.DEFAULT.max_gap_s


async def test_cancel_services_loop_while_writer_blocks_revocation(tmp_path):
    path = tmp_path / "registry.sqlite"
    registry = Coordinator(path)
    holder = Holder(path, hold_s=1.5)
    loop = asyncio.get_running_loop()
    taken = asyncio.Event()

    def on_drag(n):
        if n == 2:
            holder.acquire()
            loop.call_soon_threadsafe(taken.set)

    poster = Poster(on_drag)
    async with registry.claim("film", ["desktop"]) as claim:
        try:
            with activated(claim):
                task = asyncio.create_task(owned_thread(drag.play_drag, PLAN, poster, Clock()))
                await taken.wait()
                task.cancel()
                # This heartbeat must run while the writer is still inside its transaction.
                await asyncio.sleep(0.025)
                before_unlock = not holder.released_at.value
                task.cancel()
                still_draining = not task.done()
                locally_fenced = claim.unconfirmed is not None
                holder.release.set()
                with pytest.raises(asyncio.CancelledError):
                    await task
        finally:
            holder.stop()
        assert before_unlock and locally_fenced and still_draining
        assert poster.events(since=holder.taken_at) == ["escape", "up"]
        assert [r["state"] for r in registry.status()["requests"]] == ["revoked"]
    assert registry.status()["requests"] == []


@pytest.mark.parametrize(("write_fails", "button_uncertain"), [(True, True), (True, False), (False, True)])
async def test_cancel_drains_and_orphans_even_if_revocation_fails(
        tmp_path, monkeypatch, write_fails, button_uncertain):
    registry = Coordinator(tmp_path / "registry.sqlite")
    started, finish, cleaned, attempted = (threading.Event() for _ in range(4))
    original = registry.revoke
    checks = []

    def revoke(token):
        attempted.set()
        if write_fails:
            raise sqlite3.OperationalError("database is locked")
        original(token)

    def worker():
        started.set()
        finish.wait(5)
        checks.append(cancelled())
        cleaned.set()
        if button_uncertain:
            raise drag.ButtonMayBeDown("release uncertain")

    monkeypatch.setattr(registry, "revoke", revoke)
    async with registry.claim("film", ["desktop"]) as claim:
        with activated(claim):
            task = asyncio.create_task(owned_thread(worker))
            try:
                assert await asyncio.to_thread(started.wait, 3)
                task.cancel()
                assert await asyncio.to_thread(attempted.wait, 3)
                task.cancel()
                await asyncio.sleep(0)
                pending = not task.done() and claim.lock is not None
            finally:
                finish.set()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert pending and cleaned.is_set() and checks == [True]
            assert claim.abandoned and claim.lock is None
            # A browser holder may recheck the claim before status() can mark it orphaned.
            with pytest.raises(CoordinationError):
                coordination.check_ownership(registry=registry, token=claim.token, owner=claim.owner,
                                             reservation=None, desktop=claim.desktop)
    assert [r["state"] for r in registry.status()["requests"]] == ["orphaned"]
    with pytest.raises(CoordinationError, match="busy"):
        async with registry.claim("other", ["desktop"], timeout=0):
            pytest.fail("admitted a second owner")
    registry.recover(claim.token)
    assert registry.status()["requests"] == []


async def test_cancel_locally_fences_while_the_revocation_worker_is_queued(tmp_path, monkeypatch):
    registry = Coordinator(tmp_path / "registry.sqlite")
    running, resume, revoking, release = (threading.Event() for _ in range(4))
    original = registry.revoke
    seen = []

    def delayed(token):
        revoking.set()
        release.wait(2)
        original(token)

    def worker():
        running.set()
        resume.wait(3)
        seen.append(cancelled())

    monkeypatch.setattr(registry, "revoke", delayed)
    async with registry.claim("film", ["desktop"]) as claim:
        with activated(claim):
            task = asyncio.create_task(owned_thread(worker))
            try:
                assert await asyncio.to_thread(running.wait, 3)
                task.cancel()
                assert await asyncio.to_thread(revoking.wait, 3)
                resume.set()
                await asyncio.sleep(0.05)
                draining = not task.done() and cancelled()
            finally:
                resume.set()
                release.set()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert draining and seen == [True]
        assert not claim.abandoned

