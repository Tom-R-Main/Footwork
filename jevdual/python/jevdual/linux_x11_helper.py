"""Scoped, closeable isolated helper for repeated Linux X11 window geometry reads.

Opt-in only. Outside an active ``x11_window_context`` (or with ``enabled=False``),
``linux_ax._x11_window`` retains its unchanged one-shot ``python -I linux_x11.py``
path. Inside an active context, repeated queries share one isolated ``python -I``
child over inherited anonymous pipes, eliminating repeated interpreter startup
while preserving live X11 reads, Xlib error-handler isolation, environment
filtering, PID/window/display checks, coordination cancellation, and bounded
timeouts.
"""

from __future__ import annotations

import contextlib
import json
import math
import os
import re
import select
import subprocess
import sys
import threading
import time
import weakref
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, Self

from jevdual.ax import AXError
from jevdual.coordination import checkpoint

__all__ = [
    "DEFAULT_MAX_REQUESTS",
    "DEFAULT_TIMEOUT_S",
    "MAX_TIMEOUT_S",
    "REPLY_LIMIT",
    "REQUEST_LIMIT",
    "SHUTDOWN_TIMEOUT_S",
    "X11WindowHelper",
    "active_helper",
    "x11_environment",
    "x11_window_context",
]

_ENV_KEYS = ("DISPLAY", "HOME", "XAUTHORITY")
_DISPLAY_RE = re.compile(r"(?:unix)?:\d+(?:\.\d+)?")
_HEX_CHARS = frozenset("0123456789abcdef")

REQUEST_LIMIT = 1024
REPLY_LIMIT = 4096
DEFAULT_TIMEOUT_S = 3.0
MAX_TIMEOUT_S = 30.0
DEFAULT_MAX_REQUESTS = 4096
SHUTDOWN_TIMEOUT_S = 1.0
_POLL_SLICE_S = 0.05

_ACTIVE_LOCK = threading.Lock()
_ACTIVE_STACK: list[X11WindowHelper] = []


class _TransportError(Exception):
    """Raised when the isolated helper process or pipe fails unexpectedly."""


class _ProtocolError(Exception):
    """Raised when the isolated helper sends malformed or out-of-sync framing."""


def x11_environment() -> dict[str, str]:
    """Return the exact environment subset permitted for the isolated X11 helper."""
    return {name: os.environ[name] for name in _ENV_KEYS if name in os.environ}


def _encode_frame(obj: dict[str, Any]) -> bytes:
    return json.dumps(obj, allow_nan=False, separators=(",", ":"), sort_keys=True).encode("ascii") + b"\n"


def _decode_reply(raw: bytes, *, expected_seq: int, expected_nonce: str) -> tuple[bool, dict[str, Any]]:
    if not 0 < len(raw) <= REPLY_LIMIT or not raw.endswith(b"\n"):
        raise _ProtocolError("invalid reply framing")
    try:
        envelope = json.loads(raw.decode("ascii"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise _ProtocolError("invalid reply json") from exc
    if not isinstance(envelope, dict) or _encode_frame(envelope) != raw:
        raise _ProtocolError("non-canonical reply")
    if set(envelope) != {"schema_version", "seq", "nonce", "ok", "report"}:
        raise _ProtocolError("invalid reply envelope fields")
    if type(envelope["schema_version"]) is not int or envelope["schema_version"] != 1:
        raise _ProtocolError("invalid reply schema")
    if type(envelope["seq"]) is not int or envelope["seq"] != expected_seq:
        raise _ProtocolError("reply sequence mismatch")
    nonce = envelope["nonce"]
    if not isinstance(nonce, str) or len(nonce) != 32 or set(nonce) - _HEX_CHARS or nonce != expected_nonce:
        raise _ProtocolError("reply nonce mismatch")
    ok = envelope["ok"]
    report = envelope["report"]
    if type(ok) is not bool or not isinstance(report, dict):
        raise _ProtocolError("invalid reply payload")
    return ok, report


def _close_fd(fd: int) -> None:
    if fd >= 0:
        with contextlib.suppress(OSError):
            os.close(fd)


def _close_transport_handles(
    process: subprocess.Popen[bytes],
    send_fd: int,
    receive_fd: int,
    *,
    abort: bool,
) -> None:
    try:
        _close_fd(send_fd)
        if abort:
            if process.poll() is None:
                with contextlib.suppress(OSError):
                    process.kill()
            with contextlib.suppress(OSError, subprocess.TimeoutExpired):
                process.wait(timeout=SHUTDOWN_TIMEOUT_S)
        else:
            try:
                process.wait(timeout=SHUTDOWN_TIMEOUT_S)
            except subprocess.TimeoutExpired:
                with contextlib.suppress(OSError):
                    process.kill()
                with contextlib.suppress(OSError, subprocess.TimeoutExpired):
                    process.wait(timeout=SHUTDOWN_TIMEOUT_S)
    finally:
        if process.poll() is None:
            with contextlib.suppress(OSError):
                process.kill()
            with contextlib.suppress(OSError):
                process.wait()
        _close_fd(receive_fd)


def _default_launch(env: dict[str, str], reader_fd: int, writer_fd: int) -> subprocess.Popen[bytes]:
    helper_script = Path(__file__).with_name("linux_x11.py")
    return subprocess.Popen(
        [sys.executable, "-I", str(helper_script), "--serve", str(reader_fd), str(writer_fd)],
        env=dict(env),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        pass_fds=(reader_fd, writer_fd),
        close_fds=True,
        start_new_session=True,
    )


class _ChildTransport:
    def __init__(
        self,
        env: dict[str, str],
        launcher: Callable[[dict[str, str], int, int], subprocess.Popen[bytes]],
    ) -> None:
        with contextlib.ExitStack() as parent_stack, contextlib.ExitStack() as child_stack:
            child_read, parent_write = os.pipe()
            child_stack.callback(os.close, child_read)
            parent_stack.callback(os.close, parent_write)
            parent_read, child_write = os.pipe()
            child_stack.callback(os.close, child_write)
            parent_stack.callback(os.close, parent_read)
            os.set_blocking(parent_write, False)
            os.set_blocking(parent_read, False)
            process = launcher(dict(env), child_read, child_write)
            parent_stack.pop_all()
        self.process = process
        self.send_fd = parent_write
        self.receive_fd = parent_read
        self.closed = False
        self._finalizer = weakref.finalize(
            self, _close_transport_handles, process, parent_write, parent_read, abort=True
        )

    @property
    def alive(self) -> bool:
        return not self.closed and self.process.poll() is None

    def close(self, *, abort: bool = False) -> None:
        if self.closed:
            return
        self.closed = True
        self._finalizer.detach()
        send_fd, receive_fd = self.send_fd, self.receive_fd
        self.send_fd = -1
        self.receive_fd = -1
        _close_transport_handles(self.process, send_fd, receive_fd, abort=abort)


class X11WindowHelper:
    """Bounded, closeable isolated X11 window geometry helper.

    Use via ``with x11_window_context():`` or ``with X11WindowHelper():``.
    Every query reads live X11 state in the isolated child process; nothing is
    cached across calls and Xlib error handlers never touch the caller process.
    """

    def __init__(
        self,
        *,
        timeout_s: float = DEFAULT_TIMEOUT_S,
        max_requests: int = DEFAULT_MAX_REQUESTS,
        eager: bool = False,
        _launcher: Callable[[dict[str, str], int, int], subprocess.Popen[bytes]] | None = None,
        _clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if (
            isinstance(timeout_s, bool)
            or not isinstance(timeout_s, (int, float))
            or not math.isfinite(timeout_s)
            or not 0 < timeout_s <= MAX_TIMEOUT_S
        ):
            raise ValueError(f"timeout_s must be in (0, {MAX_TIMEOUT_S}]")
        if type(max_requests) is not int or max_requests <= 0:
            raise ValueError("max_requests must be a positive integer")
        if type(eager) is not bool:
            raise ValueError("eager must be a bool")

        self._timeout_s = float(timeout_s)
        self._max_requests = max_requests
        self._eager = eager
        self._launcher = _launcher if _launcher is not None else _default_launch
        self._clock = _clock
        self._pinned_env = x11_environment()

        self._state_lock = threading.Lock()
        self._io_lock = threading.Lock()
        self._transport: _ChildTransport | None = None
        self._seq = 0
        self._spawn_count = 0
        self._request_count = 0
        self._fallback_count = 0
        self._closed = False
        self._broken = False
        self._retired = False
        self._active = False

    @property
    def pinned_env(self) -> dict[str, str]:
        return dict(self._pinned_env)

    @property
    def closed(self) -> bool:
        with self._state_lock:
            return self._closed

    @property
    def broken(self) -> bool:
        with self._state_lock:
            return self._broken

    @property
    def retired(self) -> bool:
        with self._state_lock:
            return self._retired

    @property
    def alive(self) -> bool:
        with self._state_lock:
            return self._transport is not None and self._transport.alive

    @property
    def spawn_count(self) -> int:
        with self._state_lock:
            return self._spawn_count

    @property
    def request_count(self) -> int:
        with self._state_lock:
            return self._request_count

    @property
    def fallback_count(self) -> int:
        with self._state_lock:
            return self._fallback_count

    def __enter__(self) -> Self:
        with self._state_lock:
            if self._closed:
                raise RuntimeError("X11WindowHelper is closed")
            if self._active:
                raise RuntimeError("X11WindowHelper is already active")
            self._active = True
        with _ACTIVE_LOCK:
            _ACTIVE_STACK.append(self)
        try:
            if self._eager:
                self.start()
        except BaseException:
            self.__exit__(None, None, None)
            raise
        return self

    def __exit__(self, *_args: object) -> None:
        with _ACTIVE_LOCK:
            for index in range(len(_ACTIVE_STACK) - 1, -1, -1):
                if _ACTIVE_STACK[index] is self:
                    del _ACTIVE_STACK[index]
                    break
        with self._state_lock:
            self._active = False
        self.close()

    def _acquire_io_lock(self, deadline: float) -> None:
        while True:
            checkpoint()
            remaining = deadline - self._clock()
            if remaining <= 0:
                raise AXError("x11_timeout", "the isolated X11 query exceeded three seconds")
            if self._io_lock.acquire(timeout=min(remaining, _POLL_SLICE_S)):
                return

    def _close_transport_locked(self, *, abort: bool, broken: bool = False, retired: bool = False) -> None:
        with self._state_lock:
            transport = self._transport
            self._transport = None
            if broken:
                self._broken = True
            if retired:
                self._retired = True
        if transport is not None:
            transport.close(abort=abort)

    def _spawn_locked(self) -> _ChildTransport:
        if self._transport is not None:
            return self._transport
        try:
            transport = _ChildTransport(self._pinned_env, self._launcher)
        except OSError as exc:
            with self._state_lock:
                self._broken = True
            raise AXError("x11_unavailable", "the isolated X11 query could not run") from exc
        with self._state_lock:
            self._transport = transport
            self._spawn_count += 1
        return transport

    def start(self) -> None:
        """Eagerly start the isolated helper process after checking display and coordination."""
        checkpoint()
        if not _DISPLAY_RE.fullmatch(self._pinned_env.get("DISPLAY", "")):
            raise AXError("x11_unavailable", "the isolated X11 query refused the original window")
        deadline = self._clock() + self._timeout_s
        self._acquire_io_lock(deadline)
        try:
            checkpoint()
            with self._state_lock:
                if self._closed:
                    raise RuntimeError("X11WindowHelper is closed")
                if self._broken or self._retired:
                    raise AXError("x11_unavailable", "the isolated X11 helper is no longer available")
            if x11_environment() != self._pinned_env:
                self._close_transport_locked(abort=False, retired=True)
                raise AXError("x11_unavailable", "the X11 environment changed before helper startup")
            self._spawn_locked()
        finally:
            self._io_lock.release()

    def invalidate(self, *, abort: bool = True) -> None:
        """Retire and terminate the helper after an invalid or untrusted reply."""
        with self._state_lock:
            self._broken = True
            transport = self._transport
        if abort and transport is not None:
            with contextlib.suppress(OSError):
                if transport.process.poll() is None:
                    transport.process.kill()
        if self._io_lock.acquire(timeout=0.0 if abort else self._timeout_s):
            try:
                self._close_transport_locked(abort=abort, broken=True)
            finally:
                self._io_lock.release()
        else:
            self.close(abort=True)

    def close(self, *, abort: bool = False) -> None:
        """Close the helper pipes and reap the isolated child process (idempotent)."""
        with self._state_lock:
            self._closed = True
            transport = self._transport
        if abort and transport is not None:
            with contextlib.suppress(OSError):
                if transport.process.poll() is None:
                    transport.process.kill()
        acquired = self._io_lock.acquire(timeout=0.0 if abort else self._timeout_s)
        if not acquired:
            with self._state_lock:
                transport = self._transport
            if transport is not None:
                with contextlib.suppress(OSError):
                    if transport.process.poll() is None:
                        transport.process.kill()
            self._io_lock.acquire()
        try:
            self._close_transport_locked(abort=abort)
        finally:
            self._io_lock.release()

    def _assert_idle(self, transport: _ChildTransport) -> None:
        if transport.process.poll() is not None:
            raise _TransportError("isolated X11 helper exited unexpectedly")
        try:
            readable, _, _ = select.select([transport.receive_fd], [], [], 0)
        except OSError as exc:
            raise _TransportError("isolated X11 helper pipe failed") from exc
        if readable:
            raise _ProtocolError("unexpected output on isolated X11 helper pipe")

    def _exchange_locked(
        self,
        transport: _ChildTransport,
        pid: int,
        window_id: int,
        *,
        writer: bool,
        deadline: float,
    ) -> tuple[bool, dict[str, Any]]:
        try:
            self._assert_idle(transport)
        except BaseException:
            self._close_transport_locked(abort=True, broken=True)
            raise

        checkpoint()
        if self._clock() >= deadline:
            self._close_transport_locked(abort=True, broken=True)
            raise TimeoutError("deadline expired before send")

        next_seq = self._seq + 1
        nonce = os.urandom(16).hex()
        pending = _encode_frame({
            "schema_version": 1,
            "seq": next_seq,
            "nonce": nonce,
            "pid": pid,
            "window_id": window_id,
            "writer": writer,
        })
        if len(pending) > REQUEST_LIMIT:
            self._close_transport_locked(abort=True, broken=True)
            raise _ProtocolError("request exceeds bound")

        self._seq = next_seq
        raw = bytearray()
        try:
            while True:
                checkpoint()
                remaining = deadline - self._clock()
                if remaining <= 0:
                    raise TimeoutError("isolated X11 query timed out")
                slice_s = min(remaining, _POLL_SLICE_S)
                try:
                    readable, writable, _ = select.select(
                        [transport.receive_fd],
                        [transport.send_fd] if pending else [],
                        [],
                        slice_s,
                    )
                except OSError as exc:
                    raise _TransportError("select failed on isolated X11 pipe") from exc
                if not readable and not writable:
                    continue
                if readable:
                    try:
                        chunk = os.read(transport.receive_fd, REPLY_LIMIT + 1)
                    except BlockingIOError:
                        continue
                    except OSError as exc:
                        raise _TransportError("read failed on isolated X11 pipe") from exc
                    if pending:
                        raise _ProtocolError("reply arrived before request completed")
                    if not chunk:
                        raise _TransportError("isolated X11 helper closed pipe unexpectedly")
                    if len(raw) + len(chunk) > REPLY_LIMIT:
                        raise _ProtocolError("oversized reply from isolated X11 helper")
                    raw.extend(chunk)
                    newline = raw.find(b"\n")
                    if newline != -1:
                        if newline != len(raw) - 1:
                            raise _ProtocolError("trailing bytes after isolated X11 reply frame")
                        break
                elif writable:
                    try:
                        count = os.write(transport.send_fd, pending)
                    except BlockingIOError:
                        continue
                    except OSError as exc:
                        raise _TransportError("write failed on isolated X11 pipe") from exc
                    if count <= 0:
                        raise _TransportError("short write on isolated X11 pipe")
                    pending = pending[count:]

            checkpoint()
            self._assert_idle(transport)
            return _decode_reply(bytes(raw), expected_seq=next_seq, expected_nonce=nonce)
        except BaseException:
            self._close_transport_locked(abort=True, broken=True)
            raise

    def _execute(
        self,
        pid: int,
        window_id: int,
        *,
        writer: bool,
        allow_fallback: bool,
    ) -> tuple[bool, dict[str, Any]] | None:
        if type(pid) is not int or type(window_id) is not int or not 0 < window_id < 2**32 or pid <= 0:
            raise AXError("window_missing", "invalid process or X11 window identity")
        if type(writer) is not bool:
            raise AXError("window_missing", "invalid writer mode")

        checkpoint()
        env_drifted = x11_environment() != self._pinned_env
        if env_drifted:
            self._retire_for_drift()
            if allow_fallback:
                with self._state_lock:
                    self._fallback_count += 1
                return None
            raise AXError("x11_unavailable", "the X11 environment changed for this helper")

        with self._state_lock:
            ineligible = (
                self._closed
                or self._broken
                or self._retired
                or self._request_count >= self._max_requests
            )
        if ineligible:
            if allow_fallback:
                with self._state_lock:
                    self._fallback_count += 1
                return None
            raise AXError("x11_unavailable", "the isolated X11 helper is closed or retired")

        if not _DISPLAY_RE.fullmatch(self._pinned_env.get("DISPLAY", "")):
            raise AXError("x11_unavailable", "the isolated X11 query refused the original window")

        deadline = self._clock() + self._timeout_s
        self._acquire_io_lock(deadline)
        try:
            checkpoint()
            if x11_environment() != self._pinned_env:
                self._close_transport_locked(abort=False, retired=True)
                if allow_fallback:
                    with self._state_lock:
                        self._fallback_count += 1
                    return None
                raise AXError("x11_unavailable", "the X11 environment changed for this helper")

            with self._state_lock:
                ineligible = (
                    self._closed
                    or self._broken
                    or self._retired
                    or self._request_count >= self._max_requests
                )
            if ineligible:
                if self._request_count >= self._max_requests:
                    self._close_transport_locked(abort=False, retired=True)
                if allow_fallback:
                    with self._state_lock:
                        self._fallback_count += 1
                    return None
                raise AXError("x11_unavailable", "the isolated X11 helper is closed or retired")

            transport = self._spawn_locked()
            with self._state_lock:
                self._request_count += 1
                reached_limit = self._request_count >= self._max_requests

            try:
                outcome = self._exchange_locked(
                    transport,
                    pid,
                    window_id,
                    writer=writer,
                    deadline=deadline,
                )
            except TimeoutError as exc:
                raise AXError("x11_timeout", "the isolated X11 query exceeded three seconds") from exc
            except _TransportError as exc:
                raise AXError("x11_unavailable", "the isolated X11 query could not run") from exc
            except _ProtocolError as exc:
                raise AXError(
                    "geometry_unavailable", "the isolated X11 reply is invalid or incomplete"
                ) from exc

            if reached_limit:
                self._close_transport_locked(abort=False, retired=True)
            return outcome
        finally:
            self._io_lock.release()

    def _retire_for_drift(self) -> None:
        with self._state_lock:
            self._retired = True
            has_transport = self._transport is not None
        if not has_transport:
            return
        if self._io_lock.acquire(timeout=self._timeout_s):
            try:
                self._close_transport_locked(abort=False, retired=True)
            finally:
                self._io_lock.release()
        else:
            self.close(abort=True)

    def try_query(
        self,
        pid: int,
        window_id: int,
        *,
        writer: bool = False,
    ) -> tuple[bool, dict[str, Any]] | None:
        """Run one live query when this helper is eligible, or return ``None`` for one-shot fallback."""
        return self._execute(pid, window_id, writer=writer, allow_fallback=True)

    def query_raw(self, pid: int, window_id: int, *, writer: bool = False) -> tuple[bool, dict[str, Any]]:
        """Run one live query directly on this helper; fail closed if closed, retired, or drifted."""
        outcome = self._execute(pid, window_id, writer=writer, allow_fallback=False)
        assert outcome is not None
        return outcome


def active_helper() -> X11WindowHelper | None:
    """Return the active opt-in X11 window helper for the current process scope, if any."""
    with _ACTIVE_LOCK:
        return _ACTIVE_STACK[-1] if _ACTIVE_STACK else None


@contextlib.contextmanager
def x11_window_context(
    *,
    enabled: bool = True,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    max_requests: int = DEFAULT_MAX_REQUESTS,
    eager: bool = False,
) -> Iterator[X11WindowHelper | None]:
    """Opt in to a bounded, closeable isolated X11 helper for ``linux_ax._x11_window``.

    When ``enabled=False``, yields ``None`` with zero side effects and retains
    the unchanged one-shot ``subprocess.run`` behavior.
    """
    if type(enabled) is not bool:
        raise ValueError("enabled must be a bool")
    if not enabled:
        yield None
        return
    helper = X11WindowHelper(timeout_s=timeout_s, max_requests=max_requests, eager=eager)
    with helper:
        yield helper
