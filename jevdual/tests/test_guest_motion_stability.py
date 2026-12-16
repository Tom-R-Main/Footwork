"""Offline proofs for guest motion-gate and CPU stabilization (GMS1, GMS2).

Verifies:
1. XTestPoster X11 round-trips per sample drop from 7.00 -> <= 4.01 (minimal XTestBackend)
   and <= 3.01 (combined motion_and_query_pointer) while preserving every foreign-input and
   X11-error check.
2. SQLite BEGIN IMMEDIATE write locks, DDL, and PRAGMA calls drop to 0 during a 90-sample
   play_move plus concurrent scope._reservation observer checks while preserving immediate
   next-sample detection of cross-process revocation, reservation revocation, grant expiry,
   foreign row deletion, and replaced registries.
3. portable_browser.active_window uses in-process X11 queries with 0 subprocess forks on the
   happy path and fails closed with preserved error codes on ambiguity/errors.
4. portable_pressure.wait_for_quiet_host gates strictly pre-run with wait/load telemetry and
   clean timeout refusal.
"""

from __future__ import annotations

import ctypes
import json
import multiprocessing
import os
import sqlite3
import subprocess
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import ClassVar

import pytest
from jevdual import coordination, drag, linux_x11
from jevdual.coordination import (
    CoordinationError,
    Coordinator,
    activated,
    app_resource,
    owned_thread,
)
from jevdual.linux_pointer import DesktopExtent, LinuxPointerUnavailable
from jevdual.linux_x11_pointer import (
    BUTTON1_MASK,
    BUTTON2_MASK,
    BUTTON3_MASK,
    XTestPoster,
    _CtypesXTestBackend,
)

from evals.film_recorder import RecordingRefused, scope
from scripts.linux import portable_browser as browser
from scripts.linux import portable_pressure as pressure

CTX = multiprocessing.get_context("spawn")
EXTENT = DesktopExtent(0.0, 0.0, 1440.0, 960.0)


class _FakeClock:
    def __init__(self) -> None:
        self.t = 0.0

    def now(self) -> float:
        return self.t

    def sleep_until(self, target: float) -> None:
        self.t = max(self.t, target)


def _glide_plan(num_moves: int = 90) -> drag.DragPlan:
    dt = 1.0 / 120.0
    samples = tuple(
        drag.Sample(i * dt, 100.0 + i * 5.0, 100.0 + i * 2.0)
        for i in range(num_moves + 1)
    )
    return drag.DragPlan(
        start=(samples[0].x, samples[0].y),
        end=(samples[-1].x, samples[-1].y),
        samples=samples,
        seed="gms-90",
        max_step_pt=6.0,
    )


class _CountingXTestBackend:
    """Minimal 6-method XTestBackend that counts every synchronous X11 round-trip."""

    def __init__(self, *, initial_mask: int = 0) -> None:
        self.pos = [100.0, 100.0]
        self.mask = initial_mask
        self.keymap = bytes(32)
        self.counts: dict[str, int] = {
            "motion": 0,
            "motion_and_query_pointer": 0,
            "button": 0,
            "escape": 0,
            "query_pointer": 0,
            "query_keymap": 0,
        }
        self.closed = False
        self.on_motion = None
        self.on_query_pointer = None
        self.on_query_keymap = None

    def reset_counts(self) -> None:
        for k in self.counts:
            self.counts[k] = 0

    @property
    def total_round_trips(self) -> int:
        return sum(self.counts.values())

    def motion(self, x: int, y: int) -> None:
        self.counts["motion"] += 1
        self.pos = [float(x), float(y)]
        if self.on_motion is not None:
            self.on_motion(self.counts["motion"], x, y)

    def button(self, button: int, pressed: bool) -> None:
        self.counts["button"] += 1
        if button == 1:
            if pressed:
                self.mask |= BUTTON1_MASK
            else:
                self.mask &= ~BUTTON1_MASK

    def escape(self) -> None:
        self.counts["escape"] += 1

    def query_pointer(self) -> tuple[float, float, int]:
        self.counts["query_pointer"] += 1
        if self.on_query_pointer is not None:
            self.on_query_pointer(self.counts["query_pointer"])
        return (self.pos[0], self.pos[1], self.mask)

    def query_keymap(self) -> bytes:
        self.counts["query_keymap"] += 1
        if self.on_query_keymap is not None:
            self.on_query_keymap(self.counts["query_keymap"])
        return self.keymap

    def close(self) -> None:
        self.closed = True


class _CombinedCountingXTestBackend(_CountingXTestBackend):
    """Models _CtypesXTestBackend's single-round-trip XTestFakeMotionEvent + XQueryPointer."""

    def motion_and_query_pointer(self, x: int, y: int) -> tuple[float, float, int]:
        self.counts["motion_and_query_pointer"] += 1
        self.pos = [float(x), float(y)]
        if self.on_motion is not None:
            self.on_motion(self.counts["motion_and_query_pointer"], x, y)
        return (self.pos[0], self.pos[1], self.mask)


# ---------------------------------------------------------------------------
# 1. XTestPoster X11 round-trips & foreign-input / X11-error parity
# ---------------------------------------------------------------------------


def test_xtest_poster_round_trips_drop_from_7_to_at_most_3_and_4_per_sample() -> None:
    plan = _glide_plan(90)
    baseline_per_sample = 7  # 4x XQueryPointer + 2x XQueryKeymap + 1x motion+XSync
    baseline_total = 90 * baseline_per_sample

    # Minimal 6-method XTestBackend (no motion_and_query_pointer)
    basic_backend = _CountingXTestBackend()
    basic_poster = XTestPoster(backend=basic_backend, extent=EXTENT)
    basic_backend.reset_counts()
    res_basic = drag.play_move(plan, basic_poster, _FakeClock(), drag.DragSettings())
    assert res_basic.outcome == "arrived"
    assert res_basic.posted_drags == 90
    # 90 pre-move (query_pointer + query_keymap) + 90 motion + 90 ack query_pointer + 1 final keymap = 361
    assert basic_backend.total_round_trips == 361
    assert basic_backend.total_round_trips / 90 <= 4.02
    assert basic_backend.total_round_trips < baseline_total

    # Combined backend matching _CtypesXTestBackend (motion_and_query_pointer)
    combined_backend = _CombinedCountingXTestBackend()
    combined_poster = XTestPoster(backend=combined_backend, extent=EXTENT)
    combined_backend.reset_counts()
    res_combined = drag.play_move(plan, combined_poster, _FakeClock(), drag.DragSettings())
    assert res_combined.outcome == "arrived"
    assert res_combined.posted_drags == 90
    # 90 pre-move (query_pointer + query_keymap) + 90 combined motion+query + 1 final keymap = 271
    assert combined_backend.total_round_trips == 271
    assert combined_backend.total_round_trips / 90 <= 3.02
    assert combined_backend.counts["query_pointer"] == 90
    assert combined_backend.counts["query_keymap"] == 91
    assert combined_backend.counts["motion_and_query_pointer"] == 90
    assert combined_backend.counts["motion"] == 0


@pytest.mark.parametrize("backend_cls", [_CountingXTestBackend, _CombinedCountingXTestBackend])
@pytest.mark.parametrize(
    ("fault", "expected_prefix"),
    [
        ("foreign_move_pre", "aborted:pointer_contended:pointer_moved"),
        ("foreign_move_post", "aborted:pointer_contended:pointer_moved"),
        ("left_down", "aborted:pointer_contended:left_down"),
        ("middle_down", "aborted:pointer_contended:other_down"),
        ("right_down", "aborted:pointer_contended:right_down"),
        ("modifier_post", "aborted:pointer_contended:key_down"),
        ("key_pre", "aborted:pointer_contended:key_down"),
        ("key_final_sample", "aborted:pointer_contended:key_down"),
    ],
)
def test_xtest_poster_catches_all_foreign_input_faults(backend_cls, fault: str, expected_prefix: str) -> None:
    # Include CapsLock (LockMask = 1 << 1) in baseline mask to verify no false positives on baseline locks.
    backend = backend_cls(initial_mask=1 << 1)
    poster = XTestPoster(backend=backend, extent=EXTENT)
    plan = _glide_plan(20)

    def on_motion(n: int, x: int, y: int) -> None:
        if fault == "foreign_move_pre" and n == 5:
            # Move cursor right after motion 5 so sample 6's pre-move check sees it.
            # Delay injection via a one-shot query_pointer hook for sample 6.
            def bump_next(q_count: int) -> None:
                if q_count >= backend.counts["query_pointer"]:
                    backend.pos = [x + 120.0, float(y)]
                    backend.on_query_pointer = None

            backend.on_query_pointer = bump_next
        elif fault == "foreign_move_post" and n == 5:
            backend.pos = [x + 120.0, float(y)]
        elif fault == "left_down" and n == 5:
            backend.mask |= BUTTON1_MASK
        elif fault == "middle_down" and n == 5:
            backend.mask |= BUTTON2_MASK
        elif fault == "right_down" and n == 5:
            backend.mask |= BUTTON3_MASK
        elif fault == "modifier_post" and n == 5:
            backend.mask |= 1 << 0  # ShiftMask
        elif fault == "key_pre" and n == 5:
            backend.keymap = b"\x04" + bytes(31)
        elif fault == "key_final_sample" and n == 20:
            backend.keymap = b"\x08" + bytes(31)

    backend.on_motion = on_motion
    res = drag.play_move(plan, poster, _FakeClock(), drag.DragSettings())
    assert res.outcome.startswith(expected_prefix), (fault, res.outcome)
    if fault == "key_final_sample":
        assert res.posted_drags == 20
    else:
        assert res.posted_drags <= 5


def test_ctypes_xtest_backend_motion_and_query_pointer_and_errors() -> None:
    calls: list[str] = []
    fail_motion = False
    fail_query = False

    class _FakeX11:
        def XSync(self, _dpy, _discard):
            calls.append("XSync")
            return 1

        def XQueryPointer(self, _dpy, _root, _rr, _cr, rx, ry, _wx, _wy, mask):
            calls.append("XQueryPointer")
            if fail_query:
                return 0
            rx._obj.value = 321
            ry._obj.value = 654
            mask._obj.value = BUTTON1_MASK
            return 1

    class _FakeXtst:
        def XTestFakeMotionEvent(self, _dpy, _scr, _x, _y, _delay):
            calls.append("XTestFakeMotionEvent")
            return 0 if fail_motion else 1

    backend = object.__new__(_CtypesXTestBackend)
    backend._x11 = _FakeX11()
    backend._xtst = _FakeXtst()
    backend._dpy = ctypes.c_void_p(0x1234)
    backend._root = 1

    assert backend.motion_and_query_pointer(321, 654) == (321.0, 654.0, BUTTON1_MASK)
    # Single round-trip: XTestFakeMotionEvent followed directly by XQueryPointer, no redundant XSync.
    assert calls == ["XTestFakeMotionEvent", "XQueryPointer"]

    fail_motion = True
    with pytest.raises(LinuxPointerUnavailable, match="XTestFakeMotionEvent"):
        backend.motion_and_query_pointer(10, 20)
    fail_motion = False

    fail_query = True
    with pytest.raises(LinuxPointerUnavailable, match="XQueryPointer"):
        backend.motion_and_query_pointer(10, 20)
    fail_query = False

    backend._dpy = None
    with pytest.raises(LinuxPointerUnavailable, match="closed"):
        backend.motion_and_query_pointer(10, 20)


# ---------------------------------------------------------------------------
# 2. SQLite BEGIN IMMEDIATE / PRAGMA / DDL counts + mid-glide revocation fences
# ---------------------------------------------------------------------------


def _revoke_in_child(path: str, token: str) -> None:
    Coordinator(Path(path)).revoke(token)


async def test_sqlite_write_locks_ddl_and_pragmas_zero_during_glide_and_observer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "coordination.sqlite"
    registry = Coordinator(db_path)
    session_dir = str(tmp_path / "session")

    # Seed reservation & claim before starting SQL tracing.
    async with registry.claim(session_dir, ["desktop", app_resource("Google Chrome")]) as seed_claim:
        res_token = registry.reserve(seed_claim, ["desktop", app_resource("Google Chrome")], owner_pid=os.getpid())

    # Route scope._reservation's default Coordinator path to our disposable registry.
    orig_read = coordination.read_reservation
    monkeypatch.setattr(
        coordination,
        "read_reservation",
        lambda token, path=None: orig_read(token, path=db_path if path is None else path),
    )

    sql_lock = threading.Lock()
    stats = {
        "connects": 0,
        "begin_immediate": 0,
        "begin_deferred": 0,
        "ddl": 0,
        "pragma": 0,
    }
    orig_connect = sqlite3.connect

    def traced_connect(*args, **kwargs):
        conn = orig_connect(*args, **kwargs)
        with sql_lock:
            stats["connects"] += 1

        def trace(stmt: str) -> None:
            upper = stmt.strip().upper()
            with sql_lock:
                if upper.startswith("BEGIN IMMEDIATE"):
                    stats["begin_immediate"] += 1
                elif upper.startswith("BEGIN DEFERRED"):
                    stats["begin_deferred"] += 1
                elif upper.startswith(("CREATE TABLE", "ALTER TABLE")):
                    stats["ddl"] += 1
                elif upper.startswith("PRAGMA"):
                    stats["pragma"] += 1

        conn.set_trace_callback(trace)
        return conn

    state = SimpleNamespace(coordination_token=res_token, dir=session_dir)
    plan = _glide_plan(90)
    backend = _CombinedCountingXTestBackend()
    poster = XTestPoster(backend=backend, extent=EXTENT)

    async with registry.claim(
        session_dir, ["desktop", app_resource("Google Chrome")], reservation=res_token
    ) as claim:
        # Reset tracing AFTER claim acquisition so we measure the 90-sample glide + 20 observer checks.
        monkeypatch.setattr(sqlite3, "connect", traced_connect)
        monkeypatch.setattr(coordination.sqlite3, "connect", traced_connect)

        observer_errors: list[BaseException] = []
        observer_count = 0

        def run_observers() -> None:
            nonlocal observer_count
            try:
                for _ in range(20):
                    scope._reservation(state)
                    observer_count += 1
            except BaseException as exc:  # noqa: BLE001
                observer_errors.append(exc)

        obs_thread = threading.Thread(target=run_observers)
        obs_thread.start()
        with activated(claim):
            result = await owned_thread(drag.play_move, plan, poster, _FakeClock(), drag.DragSettings())
        obs_thread.join(timeout=10)
        assert not obs_thread.is_alive()

        # Assert before exiting `async with registry.claim(...)`, whose close() deletes the request row.
        assert result.outcome == "arrived" and result.posted_drags == 90
        assert observer_count == 20 and not observer_errors
        assert stats["begin_immediate"] == 0, stats
        assert stats["ddl"] == 0, stats
        assert stats["pragma"] == 0, stats
        # 1 reused ro connection for all 90 glide samples + 20 ro observer checks = 21 connects total
        assert stats["connects"] == 21, stats
        # 90 glide checks (1 per sample) + 20 observer checks = 110 deferred reads
        assert stats["begin_deferred"] == 110, stats


def test_coordinator_skips_ddl_pragma_on_already_initialized_inode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "coord.sqlite"
    Coordinator(db_path)

    statements: list[str] = []
    orig_connect = sqlite3.connect

    def traced_connect(*args, **kwargs):
        conn = orig_connect(*args, **kwargs)
        conn.set_trace_callback(statements.append)
        return conn

    monkeypatch.setattr(coordination.sqlite3, "connect", traced_connect)
    # Re-instantiating Coordinator on the same initialized inode skips DDL/PRAGMA/BEGIN IMMEDIATE.
    Coordinator(db_path)
    assert statements == []

    # Replacing the file with a fresh empty file re-runs DDL cleanly.
    replacement = tmp_path / "replacement.sqlite"
    replacement.write_bytes(b"")
    os.replace(replacement, db_path)
    Coordinator(db_path)
    assert any("CREATE TABLE" in s.upper() for s in statements)


async def test_mid_glide_cross_process_revocation_stops_next_sample_immediately(tmp_path: Path) -> None:
    db_path = tmp_path / "coordination.sqlite"
    registry = Coordinator(db_path)
    plan = _glide_plan(90)
    backend = _CombinedCountingXTestBackend()
    poster = XTestPoster(backend=backend, extent=EXTENT)

    def revoke_after_15(n: int, _x: int, _y: int) -> None:
        if n == 15:
            proc = CTX.Process(target=_revoke_in_child, args=(str(db_path), claim.token))
            proc.start()
            proc.join(15)
            assert proc.exitcode == 0

    backend.on_motion = revoke_after_15
    async with registry.claim("film", ["desktop"]) as claim:
        with activated(claim):
            result = await owned_thread(drag.play_move, plan, poster, _FakeClock(), drag.DragSettings())
        assert result.outcome == "aborted:cancelled"
        assert result.posted_drags == 15
        with pytest.raises(CoordinationError, match="ownership revoked"):
            claim.check()


async def test_mid_glide_reservation_revocation_and_foreign_takeover_stop_immediately(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "coordination.sqlite"
    registry = Coordinator(db_path)
    session_dir = str(tmp_path / "session")

    async with registry.claim(session_dir, ["desktop", app_resource("Google Chrome")]) as seed:
        res_token = registry.reserve(seed, ["desktop", app_resource("Google Chrome")], owner_pid=os.getpid())

    orig_read = coordination.read_reservation
    monkeypatch.setattr(
        coordination,
        "read_reservation",
        lambda token, path=None: orig_read(token, path=db_path if path is None else path),
    )
    state = SimpleNamespace(coordination_token=res_token, dir=session_dir)
    scope._reservation(state)

    # 1) Reservation revoked mid-glide stops the next sample AND scope._reservation refuses immediately.
    plan = _glide_plan(40)
    backend = _CombinedCountingXTestBackend()
    poster = XTestPoster(backend=backend, extent=EXTENT)

    def revoke_reservation(n: int, _x: int, _y: int) -> None:
        if n == 10:
            registry.revoke(res_token)

    backend.on_motion = revoke_reservation
    async with registry.claim(
        session_dir, ["desktop", app_resource("Google Chrome")], reservation=res_token
    ) as claim:
        with activated(claim):
            result = await owned_thread(drag.play_move, plan, poster, _FakeClock(), drag.DragSettings())
    assert result.outcome == "aborted:cancelled"
    assert result.posted_drags == 10
    with pytest.raises(RecordingRefused, match="reservation_lost"):
        scope._reservation(state)

    # 2) Registry replaced on disk (os.replace) mid-glide stops the next sample immediately.
    other_path = tmp_path / "other.sqlite"
    Coordinator(other_path)
    backend2 = _CombinedCountingXTestBackend()
    poster2 = XTestPoster(backend=backend2, extent=EXTENT)

    def replace_registry(n: int, _x: int, _y: int) -> None:
        if n == 7:
            os.replace(other_path, db_path)

    backend2.on_motion = replace_registry
    async with registry.claim("film", ["desktop"]) as claim2:
        with activated(claim2):
            result2 = await owned_thread(drag.play_move, plan, poster2, _FakeClock(), drag.DragSettings())
        assert result2.outcome == "aborted:cancelled"
        assert result2.posted_drags == 7


async def test_mid_glide_grant_expiry_stops_next_sample_immediately(tmp_path: Path) -> None:
    db_path = tmp_path / "coordination.sqlite"
    registry = Coordinator(db_path)

    async with registry.claim("parent", ["desktop"]) as parent:
        grant = registry.issue_grant(parent, ["desktop"], ttl_s=60.0, label="glide-test")
        registry.bind_grant(grant, os.getpgid(0))
        # Also verify bound_to_self check passes when sid==pgid or bypass via direct DB update if needed
        # In test processes pgid may != sid; directly insert an active borrowed request to test mid-glide expiry.
        with registry.db() as db:
            db.execute("UPDATE grants SET expires=? WHERE token=?", (coordination._mono() + 60.0, grant))

        claim = registry.claim("stage", ["desktop"], grant=grant)
        claim.lock = (registry.locks / claim.token).open("a+")
        with registry.db() as db:
            db.execute(
                "INSERT INTO requests (token,owner,desktop,resources,state,reservation,pid,grant_token) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (claim.token, claim.owner, claim.desktop, '["desktop"]', "active", "", os.getpid(), grant),
            )
        try:
            plan = _glide_plan(30)
            backend = _CombinedCountingXTestBackend()
            poster = XTestPoster(backend=backend, extent=EXTENT)

            def expire_grant(n: int, _x: int, _y: int) -> None:
                if n == 6:
                    with registry.db() as db:
                        db.execute(
                            "UPDATE grants SET expires=? WHERE token=?",
                            (coordination._mono() - 1.0, grant),
                        )

            backend.on_motion = expire_grant
            with activated(claim):
                result = await owned_thread(drag.play_move, plan, poster, _FakeClock(), drag.DragSettings())
            assert result.outcome == "aborted:cancelled"
            assert result.posted_drags == 6
        finally:
            claim.close()


async def test_readonly_glide_connect_busy_marks_claim_unconfirmed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "coordination.sqlite"
    registry = Coordinator(db_path)

    async with registry.claim("worker", ["desktop"]) as claim:
        real_connect = coordination.sqlite3.connect

        def busy_connect(*args, **kwargs):
            if kwargs.get("uri"):
                err = sqlite3.OperationalError("database is locked")
                err.sqlite_errorcode = sqlite3.SQLITE_BUSY
                raise err
            return real_connect(*args, **kwargs)

        monkeypatch.setattr(coordination.sqlite3, "connect", busy_connect)

        def run_check() -> None:
            with coordination.readonly_glide_checks():
                claim.check()

        with activated(claim), pytest.raises(CoordinationError, match="ownership not confirmed"):
            await owned_thread(run_check)
        assert claim.unconfirmed is not None
        with pytest.raises(CoordinationError, match="ownership not confirmed"):
            claim.check()


# ---------------------------------------------------------------------------
# 3. portable_browser.py in-process X11 query replacement
# ---------------------------------------------------------------------------


class _FakeX11Lib:
    """In-memory libX11 stand-in exercising real ctypes property buffers."""

    ROOT = 100
    ATOMS: ClassVar[dict[bytes, int]] = {
        b"_NET_CLIENT_LIST": 10,
        b"_NET_WM_PID": 11,
        b"_NET_ACTIVE_WINDOW": 12,
    }

    def __init__(
        self,
        *,
        client_list: list[int] | None = None,
        pids: dict[int, int] | None = None,
        active: int | None = None,
        open_fails: bool = False,
        missing_atoms: set[bytes] | None = None,
        client_list_status: int = 0,
        client_list_remaining: int = 0,
        client_list_type: int = linux_x11._XA_WINDOW,
        client_list_xerror: bool = False,
        active_status: int = 0,
        active_type: int = linux_x11._XA_WINDOW,
        active_xerror: bool = False,
    ) -> None:
        self.client_list = client_list
        self.pids = pids or {}
        self.active = active
        self.open_fails = open_fails
        self.missing_atoms = missing_atoms or set()
        self.client_list_status = client_list_status
        self.client_list_remaining = client_list_remaining
        self.client_list_type = client_list_type
        self.client_list_xerror = client_list_xerror
        self.active_status = active_status
        self.active_type = active_type
        self.active_xerror = active_xerror
        self._buffers: dict[int, object] = {}
        self.freed = 0
        self.closed = 0
        self._error_cb = None

    def XOpenDisplay(self, _name):
        return 0 if self.open_fails else 0x5555

    def XCloseDisplay(self, _dpy):
        self.closed += 1

    def XDefaultRootWindow(self, _dpy):
        return self.ROOT

    def XSetErrorHandler(self, cb):
        prev = self._error_cb
        self._error_cb = cb
        return prev or 0

    def XSync(self, _dpy, _discard):
        return 1

    def XInternAtom(self, _dpy, name: bytes, _only_if_exists: int):
        if name in self.missing_atoms:
            return 0
        return self.ATOMS.get(name, 0)

    def _trigger_xerror(self) -> None:
        if self._error_cb:
            fn = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)(self._error_cb.value)
            fn(0, 0)

    def _alloc(self, values: list[int]) -> int:
        arr = (ctypes.c_ulong * len(values))(*values)
        addr = ctypes.addressof(arr)
        self._buffers[addr] = arr
        return addr

    def XGetWindowProperty(
        self, _dpy, win, atom, _off, _length, _delete, _req_type,
        actual_p, kind_p, count_p, rem_p, data_p,
    ):
        actual = actual_p._obj
        kind = kind_p._obj
        count = count_p._obj
        rem = rem_p._obj
        data = data_p._obj

        if atom == self.ATOMS[b"_NET_CLIENT_LIST"] and win == self.ROOT:
            if self.client_list_xerror:
                self._trigger_xerror()
            if self.client_list_status:
                return self.client_list_status
            if self.client_list is None:
                actual.value = 0
                count.value = 0
                return 0
            actual.value = self.client_list_type
            kind.value = 32
            count.value = len(self.client_list)
            rem.value = self.client_list_remaining
            data.value = self._alloc(self.client_list) if self.client_list else 0
            return 0

        if atom == self.ATOMS[b"_NET_WM_PID"]:
            pid = self.pids.get(win)
            if pid is None:
                actual.value = 0
                count.value = 0
                return 0
            actual.value = linux_x11._XA_CARDINAL
            kind.value = 32
            count.value = 1
            rem.value = 0
            data.value = self._alloc([pid])
            return 0

        if atom == self.ATOMS[b"_NET_ACTIVE_WINDOW"] and win == self.ROOT:
            if self.active_xerror:
                self._trigger_xerror()
            if self.active_status:
                return self.active_status
            if self.active is None:
                actual.value = 0
                count.value = 0
                return 0
            actual.value = self.active_type
            kind.value = 32
            count.value = 1
            rem.value = 0
            data.value = self._alloc([self.active])
            return 0

        return 1

    def XFree(self, ptr):
        self.freed += 1
        addr = ptr.value if isinstance(ptr, ctypes.c_void_p) else int(ptr)
        self._buffers.pop(addr, None)


def test_portable_browser_active_window_in_process_zero_forks_and_fail_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DISPLAY", ":99")

    def forbid_subprocess(*args, **kwargs):
        pytest.fail(f"subprocess fork must not run on in-process X11 path: {args!r}")

    monkeypatch.setattr(subprocess, "run", forbid_subprocess)
    monkeypatch.setattr(subprocess, "Popen", forbid_subprocess)

    # Happy path: active owned window returns XID with 0 subprocess forks and frees X11 buffers.
    xlib = _FakeX11Lib(client_list=[0x101, 0x202], pids={0x101: 999, 0x202: 4242}, active=0x202)
    monkeypatch.setattr(browser, "_load_x11_lib", lambda: xlib)
    assert browser.active_window(4242) == 0x202
    assert xlib.closed == 1 and xlib.freed >= 3 and not xlib._buffers

    # Non-active owned window returns None.
    xlib_inactive = _FakeX11Lib(client_list=[0x101, 0x202], pids={0x101: 999, 0x202: 4242}, active=0x101)
    monkeypatch.setattr(browser, "_load_x11_lib", lambda: xlib_inactive)
    assert browser.active_window(4242) is None

    # No matching window returns None.
    xlib_none = _FakeX11Lib(client_list=[0x101], pids={0x101: 999}, active=0x101)
    monkeypatch.setattr(browser, "_load_x11_lib", lambda: xlib_none)
    assert browser.active_window(4242) is None

    # Ambiguous owner (two windows with same PID) fails closed with ambiguous_owner.
    xlib_ambig = _FakeX11Lib(client_list=[0x201, 0x202], pids={0x201: 4242, 0x202: 4242}, active=0x202)
    monkeypatch.setattr(browser, "_load_x11_lib", lambda: xlib_ambig)
    with pytest.raises(browser.Blocked) as ambig_err:
        browser.active_window(4242)
    assert browser.failure_code(ambig_err.value) == "ambiguous_owner"

    # Missing _NET_CLIENT_LIST property (Openbox startup): _launch_window returns None, active_window refuses.
    xlib_missing = _FakeX11Lib(client_list=None)
    monkeypatch.setattr(browser, "_load_x11_lib", lambda: xlib_missing)
    assert browser._launch_window(4242) is None
    with pytest.raises(browser.Blocked) as missing_err:
        browser.active_window(4242)
    assert browser.failure_code(missing_err.value) == "wmctrl_unavailable"

    # Hard client-list errors (status != 0, remaining != 0, wrong type, X11 error, open failure) fail closed everywhere.
    for bad_lib in (
        _FakeX11Lib(client_list=[0x202], client_list_status=1),
        _FakeX11Lib(client_list=[0x202], client_list_remaining=8),
        _FakeX11Lib(client_list=[0x202], client_list_type=999),
        _FakeX11Lib(client_list=[0x202], client_list_xerror=True),
        _FakeX11Lib(open_fails=True),
    ):
        monkeypatch.setattr(browser, "_load_x11_lib", lambda lib=bad_lib: lib)
        for fn in (browser.active_window, browser._launch_window):
            with pytest.raises(browser.Blocked) as err:
                fn(4242)
            assert browser.failure_code(err.value) == "wmctrl_unavailable"

    # Unreadable/malformed _NET_ACTIVE_WINDOW fails closed with xprop_unavailable.
    for bad_active in (
        _FakeX11Lib(client_list=[0x202], pids={0x202: 4242}, active=0x202, active_status=1),
        _FakeX11Lib(client_list=[0x202], pids={0x202: 4242}, active=0x202, active_type=999),
        _FakeX11Lib(client_list=[0x202], pids={0x202: 4242}, active=0x202, active_xerror=True),
        _FakeX11Lib(client_list=[0x202], pids={0x202: 4242}, missing_atoms={b"_NET_ACTIVE_WINDOW"}),
    ):
        monkeypatch.setattr(browser, "_load_x11_lib", lambda lib=bad_active: lib)
        with pytest.raises(browser.Blocked) as err:
            browser.active_window(4242)
        assert browser.failure_code(err.value) == "xprop_unavailable"

    # Invalid DISPLAY fails closed without opening X11.
    monkeypatch.setenv("DISPLAY", "evil:0")
    with pytest.raises(browser.Blocked) as disp_err:
        browser.active_window(4242)
    assert browser.failure_code(disp_err.value) == "wmctrl_unavailable"


# ---------------------------------------------------------------------------
# 4. portable_pressure.py opt-in pre-block quiet-host wait gate
# ---------------------------------------------------------------------------


def test_quiet_host_wait_gate_proceeds_immediately_when_quiet() -> None:
    now = 100.0
    slept: list[float] = []

    def clock() -> float:
        return now

    def sleep(s: float) -> None:
        nonlocal now
        slept.append(s)
        now += s

    telemetry = pressure.wait_for_quiet_host(
        max_load1=12.0,
        max_wake_late_p95_ms=1.0,
        timeout_s=30.0,
        poll_interval_s=2.0,
        read_load=lambda: (6.5, 7.0, 7.5),
        probe_wake_p95_ms=lambda: 0.42,
        clock=clock,
        sleep=sleep,
    )
    assert telemetry["ready"] is True
    assert telemetry["timed_out"] is False
    assert telemetry["polls"] == 1
    assert telemetry["waited_s"] == 0.0
    assert telemetry["initial_load1"] == 6.5
    assert telemetry["last_load1"] == 6.5
    assert telemetry["last_wake_late_p95_ms"] == 0.42
    assert slept == []


def test_quiet_host_wait_gate_waits_for_load_and_wake_then_proceeds() -> None:
    now = 0.0
    loads = iter([
        (22.4, 15.0, 12.0),  # above max_load1
        (14.1, 15.5, 12.0),  # still above max_load1
        (11.0, 16.0, 12.0),  # load1 <= 12.0, but load5 still rising (15.5 -> 16.0)
        (10.5, 15.8, 12.0),  # load1 <= 12.0 and load5 falling, but wake probe high
        (9.2, 15.4, 12.0),   # load1 <= 12.0, load5 falling, wake probe <= 1.0 -> ready!
    ])
    wakes = iter([2.4, 0.55])

    def clock() -> float:
        return now

    def sleep(s: float) -> None:
        nonlocal now
        now += s

    telemetry = pressure.wait_for_quiet_host(
        max_load1=12.0,
        require_load5_nonrising=True,
        max_wake_late_p95_ms=1.0,
        timeout_s=30.0,
        poll_interval_s=2.0,
        read_load=lambda: next(loads),
        probe_wake_p95_ms=lambda: next(wakes),
        clock=clock,
        sleep=sleep,
    )
    assert telemetry["ready"] is True
    assert telemetry["timed_out"] is False
    assert telemetry["polls"] == 5
    assert telemetry["waited_s"] == pytest.approx(8.0)
    assert telemetry["initial_load1"] == 22.4
    assert telemetry["last_load1"] == 9.2
    assert telemetry["min_load1"] == 9.2
    assert telemetry["max_observed_load1"] == 22.4
    assert telemetry["last_wake_late_p95_ms"] == 0.55


def test_quiet_host_wait_gate_times_out_cleanly_when_load_stays_high() -> None:
    now = 10.0

    def clock() -> float:
        return now

    def sleep(s: float) -> None:
        nonlocal now
        now += s

    with pytest.raises(pressure.QuietHostTimeout) as exc_info:
        pressure.wait_for_quiet_host(
            max_load1=12.0,
            timeout_s=5.0,
            poll_interval_s=2.0,
            read_load=lambda: (25.0, 20.0, 15.0),
            clock=clock,
            sleep=sleep,
        )
    t = exc_info.value.telemetry
    assert t["ready"] is False
    assert t["timed_out"] is True
    assert t["waited_s"] == pytest.approx(5.0)
    assert t["polls"] == 4  # t=10, 12, 14, 15
    assert t["last_load1"] == 25.0
    assert t["max_observed_load1"] == 25.0


def test_portable_pressure_opt_in_cli_gate_runs_only_before_launch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out_file = tmp_path / "pressure.json"
    monkeypatch.setattr(pressure.os, "getuid", lambda: 1000)
    monkeypatch.setattr(pressure.Path, "exists", lambda self: str(self) == "/.dockerenv")

    def forbid_launch(*args, **kwargs):
        pytest.fail("timed-out pre-run gate must never start the recording subprocess")

    monkeypatch.setattr(pressure.subprocess, "Popen", forbid_launch)
    monkeypatch.setattr(
        pressure,
        "wait_for_quiet_host",
        lambda **kw: (_ for _ in ()).throw(
            pressure.QuietHostTimeout({"waited_s": 5.0, "last_load1": 24.0, "max_load1": kw["max_load1"]})
        ),
    )
    rc = pressure.main([
        "--wait-quiet",
        "--wait-quiet-max-load1", "12.0",
        "--wait-quiet-timeout-s", "5.0",
        str(out_file), "capture_flow", "a" * 40, "/usr/bin/chromium",
    ])
    assert rc == 3
    assert not out_file.exists()


def test_read_loadavg_supports_proc_os_getloadavg_and_macos_sysctl(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    proc_file = tmp_path / "loadavg"
    proc_file.write_text("4.25 3.50 2.75 2/210 999\n", encoding="utf-8")
    assert pressure.read_loadavg(proc_file) == (4.25, 3.50, 2.75)

    # Without /proc/loadavg, os.getloadavg() is used first (macOS host happy path).
    monkeypatch.setattr(pressure.Path, "exists", lambda self: False)
    monkeypatch.setattr(pressure.os, "getloadavg", lambda: (3.73, 4.32, 6.73))
    assert pressure.read_loadavg() == (3.73, 4.32, 6.73)

    # If os.getloadavg() fails, fallback parses macOS `sysctl -n vm.loadavg` brace format.
    def fail_getloadavg():
        raise OSError("unavailable")

    monkeypatch.setattr(pressure.os, "getloadavg", fail_getloadavg)
    monkeypatch.setattr(pressure.subprocess, "check_output", lambda cmd, **kw: "{ 10.05 7.20 7.15 }\n")
    assert pressure.read_loadavg() == (10.05, 7.20, 7.15)

    with pytest.raises(ValueError):
        pressure._parse_loadavg_text("{ -1.0 2.0 3.0 }")


def test_wait_quiet_only_works_on_macos_host_outside_docker(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Explicitly outside Docker (/.dockerenv absent); never invokes Popen.
    monkeypatch.setattr(pressure.Path, "exists", lambda self: False)
    monkeypatch.setattr(
        pressure.subprocess, "Popen", lambda *a, **kw: pytest.fail("quiet-only must never Popen")
    )
    monkeypatch.setattr(pressure.os, "getloadavg", lambda: (3.5, 4.0, 5.0))
    rc = pressure.main([
        "--wait-quiet-only",
        "--wait-quiet-max-load1", "12.0",
        "--wait-quiet-load5-nonrising",
        "--wait-quiet-timeout-s", "5.0",
    ])
    assert rc == 0
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert payload["ready"] is True
    assert payload["timed_out"] is False
    assert payload["last_load1"] == pytest.approx(3.5)

    # Timeout exits 3 with telemetry on stderr and zero Popen calls.
    monkeypatch.setattr(pressure.os, "getloadavg", lambda: (25.0, 20.0, 15.0))
    rc_timeout = pressure.main([
        "--wait-quiet-only",
        "--wait-quiet-max-load1", "12.0",
        "--wait-quiet-timeout-s", "0.0",
    ])
    assert rc_timeout == 3
    err_payload = json.loads(capsys.readouterr().err)
    assert err_payload["ready"] is False
    assert err_payload["timed_out"] is True
    assert err_payload["last_load1"] == pytest.approx(25.0)

    # Extra positional args or missing flag value exit 2 cleanly.
    assert pressure.main(["--wait-quiet-only", "unexpected_arg"]) == 2
    assert pressure.main(["--wait-quiet-only", "--wait-quiet-max-load1"]) == 2
