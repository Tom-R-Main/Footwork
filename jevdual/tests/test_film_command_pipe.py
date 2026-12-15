"""Private anonymous pipes and real, short-lived Python peers. No browser or desktop."""

from __future__ import annotations

import contextvars
import logging
import os
import signal
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest
from jevdual import cli

from evals.film_take import Refused
from evals.film_take import _command_pipe as transport
from evals.film_take import _warm_worker as worker


@pytest.fixture
def env(tmp_path):
    return {"HOME": str(tmp_path), "TMPDIR": str(tmp_path), "PATH": "/usr/bin:/bin"}


def install_peer(monkeypatch, body):
    popen = subprocess.Popen

    def start(args, **kwargs):
        assert args[:5] == [sys.executable, "-s", "-P", "-m", "evals.film_take._warm_worker"]
        assert list(map(int, args[5:])) == list(kwargs["pass_fds"])
        assert kwargs["stdin"] == kwargs["stdout"] == kwargs["stderr"] == subprocess.DEVNULL
        assert kwargs["start_new_session"] is True
        assert "SECRET" not in kwargs["env"]
        return popen([*args[:3], "-c", body, *args[5:]], **kwargs)

    monkeypatch.setattr(transport.subprocess, "Popen", start)


def assert_closed(pipe):
    assert pipe.closed and pipe.process.poll() is not None
    for fd in (pipe.send, pipe.receive):
        with pytest.raises(OSError):
            os.fstat(fd)
    with pytest.raises(Refused, match="warm_worker_closed"):
        pipe.exchange({"again": True})
    pipe.close()


def test_production_worker_has_no_generic_invocation(env):
    pipe = transport.CommandPipe(env)
    with pytest.raises(Refused):
        pipe.exchange({"command": "tools", "args": []})
    assert_closed(pipe)


def test_single_child_one_frame_at_a_time_without_console_or_inherited_credentials(env, monkeypatch):
    monkeypatch.setenv("SECRET", "private-sentinel")
    install_peer(monkeypatch, '''
import os, sys
from evals.film_take._command_pipe import serve
def reply(request):
    assert os.read(0, 1) == b"" and "SECRET" not in os.environ
    assert all(not os.get_inheritable(int(fd)) for fd in sys.argv[1:])
    return {"pid": os.getpid(), "request": request, "large": "A" * 200000}
serve(reply)
''')
    pipe = transport.CommandPipe(env)
    try:
        for request in ({"name": "ñ"}, {"text": "x" * 65000}):
            assert pipe.exchange(request) == {"request": request, "pid": pipe.process.pid, "large": "A" * 200000}
    finally:
        pipe.close()
    assert_closed(pipe)


@pytest.mark.parametrize("fault", [
    "lost", "partial", "garbage", "sequence", "boolean", "nonce", "oversize", "repeated", "duplicate", "extra",
])
def test_broken_response_aborts_without_replay(env, monkeypatch, fault):
    install_peer(monkeypatch, f"fault={fault!r}\n" + '''
import json, os, sys
from pathlib import Path
from evals.film_take._command_pipe import _line
r, w = map(int, sys.argv[1:])
request = json.loads(os.fdopen(r, "rb").readline())
Path(os.environ["HOME"], "dispatched").write_text(str(request["seq"]))
answer = {"answer": {}, "seq": request["seq"], "nonce": request["nonce"]}
if fault == "sequence":
    answer["seq"] += 1
if fault == "boolean":
    answer["seq"] = True
if fault == "nonce":
    answer["nonce"] = "unrelated"
if fault == "extra":
    answer["message"] = "private-sentinel"
line = _line(answer)
raw = {"lost": b"", "partial": line[:-1], "garbage": b"private-sentinel\\n", "oversize": b"a"*2000,
       "duplicate": b'{"seq":1,' + line[1:], "repeated": line*2}.get(fault, line)
os.write(w, raw)
''')
    monkeypatch.setattr(transport, "REPLY_LIMIT", 1000)
    pipe = transport.CommandPipe(env)
    with pytest.raises(Refused) as error:
        pipe.exchange({"once": True})
    assert "private-sentinel" not in str(error.value)
    assert_closed(pipe)
    assert (Path(env["HOME"]) / "dispatched").read_text() == "1"


@pytest.mark.parametrize("ignore", [False, True])
def test_deadline_interrupts_before_escalating_and_reaps(env, monkeypatch, ignore):
    assert transport.COMMAND_SECONDS == 90 and transport.UNWIND_SECONDS == 20
    install_peer(monkeypatch, f"ignore={ignore!r}\n" + '''
import os, signal
from pathlib import Path
from evals.film_take._command_pipe import serve
signal.alarm(10)
if ignore:
    signal.signal(signal.SIGINT, signal.SIG_IGN)
def handle(request):
    if request:
        try:
            signal.pause()
        except KeyboardInterrupt:
            Path(os.environ["HOME"], "unwound").touch()
            raise
    return {}
serve(handle)
''')
    pipe = transport.CommandPipe(env)
    assert pipe.exchange(False) == {}
    monkeypatch.setattr(transport, "COMMAND_SECONDS", 0.2)
    monkeypatch.setattr(transport, "UNWIND_SECONDS", 0.5)
    with pytest.raises(Refused, match="command_timeout"):
        pipe.exchange(True)
    assert_closed(pipe)
    assert (Path(env["HOME"]) / "unwound").exists() is not ignore
    assert (pipe.process.returncode == -signal.SIGKILL) is ignore


@pytest.mark.parametrize("after", ["raise SystemExit(3)", "os.write(duplicate, b'x')", "signal.pause()"])
def test_shutdown_requires_clean_exit_and_no_extra_reply(env, monkeypatch, after):
    install_peer(monkeypatch, '''
import os, signal, sys
from evals.film_take._command_pipe import serve
signal.alarm(10)
duplicate = os.dup(int(sys.argv[2]))
serve(lambda request: {})
''' + after)
    pipe = transport.CommandPipe(env)
    assert pipe.exchange({}) == {}
    monkeypatch.setattr(transport, "UNWIND_SECONDS", 0.5)
    with pytest.raises(Refused, match="warm_shutdown_failed"):
        pipe.close()
    assert_closed(pipe)


def test_refuse_oversized_input_without_writing(env, monkeypatch):
    install_peer(monkeypatch, '''
import signal
signal.alarm(10)
signal.pause()
''')
    pipe = transport.CommandPipe(env)
    with pytest.raises(Refused, match="warm_request_oversize"):
        pipe.exchange({"long": "x" * 65_536})
    assert_closed(pipe)


def test_launch_failure_closes_all_descriptors(env, monkeypatch):
    allocated = []
    original = os.pipe

    def allocate():
        fds = original()
        allocated.extend(fds)
        return fds

    monkeypatch.setattr(transport.os, "pipe", allocate)
    monkeypatch.setattr(transport, "_launch", Mock(side_effect=OSError))
    with pytest.raises(OSError):
        transport.CommandPipe(env)
    assert len(allocated) == 4
    for fd in allocated:
        with pytest.raises(OSError):
            os.fstat(fd)


def test_cli_uses_separate_input_logging_and_context(monkeypatch):
    from jevdual import coordination, session

    marker = contextvars.ContextVar("private_marker", default="clean")
    root, stdin = logging.getLogger(), sys.stdin
    handlers, level = root.handlers, root.level
    calls = []

    def legacy(argv):
        assert sys.stdin.read() == ""
        assert marker.get() == "clean" and coordination._CURRENT.get() is None
        assert session._CLI_JSON_MODE.get() and session._CLI_RESULT_HOOK.get() == {}
        assert not root.handlers
        calls.append(argv)
        marker.set("private")
        logging.basicConfig(level=logging.WARNING)
        logging.getLogger(__name__).warning("diagnostic-%d", len(calls))
        session._record_cli_data({"call": len(calls)})
        return 0

    monkeypatch.setattr(cli, "_legacy_main", legacy)
    for index in (1, 2):
        code, reply = worker.invoke("look", ["--session", "fake"])
        assert worker.checked_reply(code, reply) == {"call": index}
        assert reply["diagnostics"].strip().endswith(f"diagnostic-{index}")
        assert root.handlers is handlers and root.level == level and sys.stdin is stdin
        assert marker.get() == "clean" and session._CLI_RESULT_HOOK.get() is None
    assert calls == [["look", "--format", "json", "--session", "fake"]] * 2


def test_cli_unwinds_after_interruption_and_refuses_duplicate_output(monkeypatch):
    root = logging.getLogger()
    original = root.handlers, root.level, sys.stdin, sys.stdout

    def interrupted(argv):
        logging.basicConfig(level=logging.ERROR)
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "main", interrupted)
    with pytest.raises(KeyboardInterrupt):
        worker.invoke("look", [])
    assert (root.handlers, root.level, sys.stdin, sys.stdout) == original
    monkeypatch.setattr(cli, "main", lambda _: print('{"a":1,"a":2}'))
    with pytest.raises(Refused):
        worker.invoke("look", [])
    assert (root.handlers, root.level, sys.stdin, sys.stdout) == original
