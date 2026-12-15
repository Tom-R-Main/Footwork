"""Narrow development recorder for an already open, exclusive film_battery session."""

from __future__ import annotations

import contextlib
import json
import os
import threading
import time
from pathlib import Path

from .protocol import FILES, Native, verify
from .scope import Guard, RecordingRefused, require

__all__ = ["RecordingRefused", "record_scratch"]


@contextlib.contextmanager
def _sanitize():
    """Avoid leaking exception text from JSON, paths, sockets or the local process table."""
    try:
        yield
    except RecordingRefused:
        raise
    except Exception:  # noqa: BLE001 - redact every observer diagnostic at this boundary
        raise RecordingRefused("recorder_unavailable") from None


@contextlib.contextmanager
def _destination(output):
    with _sanitize():
        root = Path(output)
        require(root.name not in ("", ".", ".."), "output_required")
        root = root.parent.resolve(strict=True) / root.name
        require(not root.exists() and not root.is_symlink(), "output_exists")
        root.mkdir(mode=0o700)
        opened = root.stat()
    try:
        yield root
    except BaseException:
        # Remove only our own known products in the original directory. Never follow a replacement.
        with contextlib.suppress(OSError):
            if os.path.samestat(opened, root.lstat()):
                for name in FILES:
                    (root / name).unlink(missing_ok=True)
                root.rmdir()
        raise


class Recording:
    """The observer owns no input route. Call check before each authorized action."""

    def __init__(self, guard, native):
        self._guard, self._native = guard, native
        self._lock = threading.Lock()
        self._done = threading.Event()
        self._failed = None
        self._status = threading.Lock()
        self._started = self._last = time.monotonic_ns()
        self._completed = self._max_gap = 0
        self._closed_cleanly = False

    def _revoke(self, reason):
        with self._status:
            if self._failed is not None:
                return
            self._failed = reason
        # The watchdog must be able to abort even while a guard or status call is stuck.
        self._native.abort()

    def _check_time(self, *, complete=False):
        with self._status:
            if self._failed:
                raise RecordingRefused(self._failed)
            now = time.monotonic_ns()
            gap = now - self._last
            require(0 <= gap <= 3_000_000_000 and now - self._started <= 600_000_000_000,
                    "observer_timeout")
            if complete:
                self._completed += 1
                self._max_gap = max(self._max_gap, gap)
                self._last = now

    def observer_health(self):
        """Aggregate successful observer completions, including lock holders on either thread."""
        with self._status:
            require(self._closed_cleanly and self._failed is None, "observer_incomplete")
            return {"completed": self._completed, "max_gap_ns": self._max_gap,
                    "elapsed_ns": self._last - self._started}

    def check(self):
        with self._lock:
            if self._failed:
                raise RecordingRefused(self._failed)
            require(not self._done.is_set(), "take_closed")
            try:
                with _sanitize():
                    self._check_time()
                    self._guard.check()
                    self._check_time()
                    self._native.check()
                    self._check_time(complete=True)
            except RecordingRefused as exc:
                self._revoke(str(exc))
                raise

    def _observe(self):
        while not self._done.wait(0.3):
            try:
                self.check()
            except RecordingRefused:
                return

    def _deadline(self):
        while not self._done.wait(0.1):
            try:
                self._check_time()
            except RecordingRefused as exc:
                self._revoke(str(exc))
                return

    @contextlib.contextmanager
    def monitor(self):
        threads = [threading.Thread(target=fn, daemon=True) for fn in (self._observe, self._deadline)]
        for thread in threads:
            thread.start()
        try:
            self.check()
            yield
            self.check()
        finally:
            self._done.set()
            for thread in threads:
                thread.join(timeout=3)
        require(not any(t.is_alive() for t in threads), "observer_timeout")
        with self._status:
            if self._failed:
                raise RecordingRefused(self._failed)
            self._closed_cleanly = True


@contextlib.contextmanager
def record_scratch(*, session, url, output, helper):
    """Record one approved live scratch window. A clean return is required for acceptance.

    Use the same environment as the filmed Footwork session. The destination leaf must
    be new. Action failures should propagate out of the context to invalidate the take.
    """
    with _sanitize():
        guard = Guard(session, url)
        scene = guard.check(opening=True)
    with _destination(output) as root:
        with _sanitize():
            native = Native(helper, root)
        try:
            with _sanitize():
                native.prepare(scene)
                guard.check(opening=True)
                native.start()
                recording = Recording(guard, native)
            with recording.monitor():
                yield recording
            with _sanitize():
                readback = native.finish()
                guard.check()
        except BaseException as primary:
            shutdown = None
            try:
                with _sanitize():
                    native.close()
            except RecordingRefused as secondary:
                shutdown = str(secondary)
            if isinstance(primary, RecordingRefused):
                primary.recorder = {"command": native.command, "exit": native.exit_code, "close": shutdown}
                if native.diagnostics:
                    primary.recorder["issues"] = native.diagnostics
            raise
        else:
            with _sanitize():
                native.close()
        with _sanitize():
            geometry = verify(root, scene, native, readback)
            # Geometry is the final acceptance marker. A failed, canceled or partial take lacks it.
            with (root / "geometry.json").open("x") as file:
                json.dump(geometry, file, sort_keys=True, allow_nan=False)
                file.write("\n")
            for name in FILES:
                (root / name).chmod(0o600, follow_symlinks=False)
