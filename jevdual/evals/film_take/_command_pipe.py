"""A single outstanding request to an owned child. No listener, queue or retry."""

from __future__ import annotations

import contextlib
import json
import os
import select
import signal
import stat
import subprocess
import sys
import time
from pathlib import Path

from . import Refused, require

REQUEST_LIMIT = 65_536
REPLY_LIMIT = 8 * 1024 * 1024
COMMAND_SECONDS = 90
UNWIND_SECONDS = 20


def _line(obj):
    return json.dumps(obj, allow_nan=False, separators=(",", ":"), sort_keys=True).encode() + b"\n"


def _decode(raw, limit):
    require(0 < len(raw) <= limit, "warm_frame_invalid")
    obj = json.loads(raw.decode("ascii"))
    # Both writers use the same encoding. Reject duplicate fields, trailing bytes and extra frames.
    require(isinstance(obj, dict) and _line(obj) == raw, "warm_frame_invalid")
    return obj


def serve(handle):
    """Only inherited anonymous pipes carry protocol bytes. FD 0, 1 and 2 are /dev/null."""
    reader, writer = map(int, sys.argv[1:])
    for fd in (reader, writer):
        require(fd > 2 and stat.S_ISFIFO(os.fstat(fd).st_mode), "warm_pipe_required")
        os.set_inheritable(fd, False)
    with os.fdopen(reader, "rb") as requests, os.fdopen(writer, "wb") as responses:
        sequence = 0
        while raw := requests.readline(REQUEST_LIMIT + 1):
            packet = _decode(raw, REQUEST_LIMIT)
            sequence += 1
            require(set(packet) == {"seq", "nonce", "request"} and type(packet["seq"]) is int
                    and packet["seq"] == sequence and isinstance(packet["nonce"], str)
                    and len(packet["nonce"]) == 32, "warm_request_invalid")
            answer = handle(packet["request"])
            line = _line({"seq": sequence, "nonce": packet["nonce"], "answer": answer})
            require(len(line) <= REPLY_LIMIT, "warm_reply_oversize")
            responses.write(line)
            responses.flush()
            del packet, answer, line


def _launch(env, reader, writer):
    project = Path(__file__).resolve().parents[2]
    return subprocess.Popen(
        [sys.executable, "-s", "-P", "-m", "evals.film_take._warm_worker", str(reader), str(writer)],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        env={**env, "PYTHONPATH": os.pathsep.join((str(project / "python"), str(project)))},
        pass_fds=(reader, writer), start_new_session=True,
    )


class CommandPipe:
    def __init__(self, env):
        self.seq = 0
        self.closed = False
        with contextlib.ExitStack() as parent, contextlib.ExitStack() as child:
            reader, self.send = os.pipe()
            child.callback(os.close, reader)
            self._input = parent.enter_context(os.fdopen(self.send, "wb", buffering=0))
            self.receive, writer = os.pipe()
            child.callback(os.close, writer)
            parent.callback(os.close, self.receive)
            os.set_blocking(self.send, False)
            os.set_blocking(self.receive, False)
            self.process = _launch(env, reader, writer)
            self._ends = parent.pop_all()

    def _idle(self):
        require(self.process.poll() is None and not select.select([self.receive], [], [], 0)[0],
                "warm_unexpected_output")

    def _exchange(self, request):
        self._idle()
        self.seq += 1
        nonce = os.urandom(16).hex()
        data = _line({"seq": self.seq, "nonce": nonce, "request": request})
        require(len(data) <= REQUEST_LIMIT, "warm_request_oversize")
        deadline = time.monotonic() + COMMAND_SECONDS
        raw = bytearray()
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError
            readable, writable, _ = select.select([self.receive], [self.send] if data else [], [], remaining)
            if not readable and not writable:
                raise TimeoutError
            if readable:
                chunk = os.read(self.receive, 65_536)
                require(not data and chunk and len(raw) + len(chunk) <= REPLY_LIMIT, "warm_reply_lost")
                raw.extend(chunk)
                if b"\n" in chunk:
                    break
            elif writable:
                count = os.write(self.send, data)
                require(count, "warm_request_lost")
                data = data[count:]
        packet = _decode(raw, REPLY_LIMIT)
        require(set(packet) == {"seq", "nonce", "answer"} and type(packet["seq"]) is int
                and packet["seq"] == self.seq and packet["nonce"] == nonce, "warm_reply_mismatch")
        self._idle()
        return packet["answer"]

    def exchange(self, request):
        require(not self.closed, "warm_worker_closed")
        try:
            return self._exchange(request)
        except BaseException as exc:
            # Finish unwinding before the host attempts its independent one-shot ledger end.
            self.close(abort=True)
            if isinstance(exc, TimeoutError):
                raise Refused("command_timeout") from None
            if isinstance(exc, (KeyboardInterrupt, SystemExit, Refused)):
                raise
            raise Refused("warm_protocol_failed") from None

    def close(self, *, abort=False):
        if self.closed:
            return
        self.closed = True
        with self._ends:
            if abort:
                self.process.send_signal(signal.SIGINT)
            self._input.close()
            try:
                code = self.process.wait(timeout=UNWIND_SECONDS)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
                require(abort, "warm_shutdown_failed")
                return
            require(abort or (code == 0 and os.read(self.receive, 1) == b""), "warm_shutdown_failed")
