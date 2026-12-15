"""Pure subprocess and signal doubles. Never invoke a host tool or send an OS signal."""

from __future__ import annotations

import contextlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest

from evals.film_take import Refused, host
from evals.film_take import __main__ as main


@pytest.mark.parametrize(
    ("mode", "code", "reply", "accepted"),
    [
        ("start", 0, b"go\n", True),
        ("start", 1, b"go\n", False),
        ("start", 0, b"cancelled\n", False),
        ("start", 0, b"go\nextra\n", False),
        ("done", 0, b"shown\n", True),
        ("done", 0, b"go\n", False),
        ("done", 1, b"shown\n", False),
    ],
)
def test_host_notice_requires_success_and_expected_reply(monkeypatch, mode, code, reply, accepted):
    run = Mock(return_value=SimpleNamespace(returncode=code, stdout=reply, stderr=b"private"))
    monkeypatch.setattr(host, "subprocess", SimpleNamespace(run=run, DEVNULL=-3))
    monkeypatch.setenv("FOOTWORK_SESSION", "private")
    monkeypatch.setenv("TYPESAFE_API_KEY", "private")
    script = Path("/tools/takeover.sh")
    with contextlib.nullcontext() if accepted else pytest.raises(Refused, match="takeover_declined|return_unconfirmed"):
        host.notice(script, mode)
    assert run.call_args.args[0][:2] == [str(script), mode]
    assert run.call_args.kwargs["capture_output"] and run.call_args.kwargs["stdin"] == -3
    assert not {"FOOTWORK_SESSION", "TYPESAFE_API_KEY"} & run.call_args.kwargs["env"].keys()


@pytest.mark.parametrize("timeouts", [0, 1, 2])
def test_private_cli_envelope_and_bounded_child_cleanup(monkeypatch, timeouts):
    child = Mock(returncode=0)
    child.communicate.side_effect = [TimeoutError] * timeouts + [(b'{"test":1}', None)]
    popen = Mock(return_value=contextlib.nullcontext(child))
    monkeypatch.setattr(host, "subprocess", SimpleNamespace(
        Popen=popen, PIPE=-1, DEVNULL=-3, TimeoutExpired=TimeoutError,
    ))
    env = {"HOME": "/private"}
    args = ["--url", "private-sentinel"]
    if timeouts:
        with pytest.raises(Refused, match="command_timeout"):
            host._invoke(env, "start", args)
    else:
        assert host._invoke(env, "start", args) == (0, {"test": 1})
    popen.assert_called_once_with([sys.executable, "-m", "jevdual.cli", "invoke"],
                                  stdin=-1, stdout=-1, stderr=-3, env=env, start_new_session=True)
    initial = child.communicate.call_args_list[0]
    assert json.loads(initial.args[0]) == {"command": "start", "args": args}
    assert initial.kwargs["timeout"] > 0
    if timeouts:
        child.send_signal.assert_called_once_with(host.signal.SIGINT)
        assert child.communicate.call_args_list[1] == call(timeout=20)
    else:
        child.send_signal.assert_not_called()
    assert child.kill.call_count == child.wait.call_count == int(timeouts == 2)


def test_defer_cancellation_and_restore_signal_handlers(monkeypatch):
    handlers = {1: "previous", 2: "previous", 15: "previous"}

    def install(sig, fn):
        prior, handlers[sig] = handlers[sig], fn
        return prior

    monkeypatch.setattr(main, "signal", SimpleNamespace(signal=install, SIGHUP=1, SIGINT=2, SIGTERM=15))
    with main._interrupts() as check:
        check()
        handlers[2]()
        with pytest.raises(Refused, match="interrupted"):
            check()
    assert set(handlers.values()) == {"previous"}
