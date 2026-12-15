"""Bounded offline dev microbenchmark. Run as python -m tests.film_command_startup."""

from __future__ import annotations

import contextlib
import json
import os
import signal
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from evals.film_take import _command_pipe as transport
from evals.film_take import host, require
from evals.film_take._warm_worker import checked_reply

PROJECT = Path(__file__).resolve().parents[1]
PAIRS, BATCH = 4, 8
# No production worker flag or alternate route. This peer can only request a missing-session refusal.
PEER = """
from pathlib import Path
from evals.film_take._command_pipe import serve
from evals.film_take._warm_worker import invoke

def missing(command):
    session = Path.home().parent / "missing-session"
    if command != "look" or session.exists() or session.is_symlink():
        raise ValueError
    return invoke("look", ["--session", str(session)])

serve(missing)
"""


def _revision():
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=PROJECT, timeout=3, text=True).strip()

    require(not git("status", "--porcelain"), "dirty_checkout")
    return git("rev-parse", "HEAD")


@contextlib.contextmanager
def _owned_children():
    """Leave time for reaping within the two-minute wall budget, even if a peer stalls."""
    children = []
    launch = subprocess.Popen

    def start(args, **kwargs):
        if args[1:5] == ["-s", "-P", "-m", "evals.film_take._warm_worker"]:
            args = [*args[:3], "-c", PEER, *args[5:]]
        else:
            require(args == [sys.executable, "-m", "jevdual.cli", "invoke"], "unexpected_child")
        child = launch(args, **kwargs)
        children.append(child)
        return child

    def stop(*_):
        for child in children:
            if child.poll() is None:
                child.kill()
        raise TimeoutError

    previous = signal.signal(signal.SIGALRM, stop)
    signal.alarm(115)
    try:
        with patch.object(subprocess, "Popen", start):
            yield children
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)
        for child in children:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=2)


def _batch(base, arm):
    home = base / arm
    home.mkdir(mode=0o700)
    env = {
        "HOME": str(home), "TMPDIR": str(home), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
        "PYTHONPATH": os.pathsep.join((str(PROJECT / "python"), str(PROJECT))),
        "PYTHONNOUSERSITE": "1", "PYTHONSAFEPATH": "1",
    }
    session = base / "missing-session"
    require(not os.path.lexists(session), "session_present")
    start = time.perf_counter_ns()
    if arm == "cold":
        replies = [host._invoke(env, "look", ["--session", str(session)]) for _ in range(BATCH)]
    else:
        with contextlib.closing(transport.CommandPipe(env)) as pipe:
            replies = [tuple(pipe.exchange("look")) for _ in range(BATCH)]
    elapsed = time.perf_counter_ns() - start
    for code, reply in replies:
        data = checked_reply(code, reply)
        require(code == 7 and reply["error"]["code"] == "session_not_found" and data is None,
                "unexpected_result")
    database = home / ".local/state/footwork/coordination.sqlite"
    require(database.is_file() and not os.path.lexists(session), "unexpected_state")
    with contextlib.closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as db:
        require(not db.execute("SELECT 1 FROM requests").fetchall()
                and not db.execute("SELECT 1 FROM reservations").fetchall()
                and not db.execute("SELECT 1 FROM grants").fetchall(), "claim_survived")
    return elapsed, replies


def compare(record):
    with _owned_children() as children:
        for index in range(PAIRS):
            order = ("cold", "warm") if index % 2 == 0 else ("warm", "cold")
            pair = {"first": order[0]}
            record["pairs"].append(pair)
            with tempfile.TemporaryDirectory(prefix="film-command-dev-") as tmp:
                baseline = None
                for arm in order:
                    count = len(children)
                    duration, replies = _batch(Path(tmp).resolve(), arm)
                    pair[arm + "_ns"] = duration
                    require(len(children) - count == (BATCH if arm == "cold" else 1)
                            and all(c.poll() is not None for c in children[count:]), "child_survived")
                    baseline = baseline or replies[0]
                    require(replies == [baseline] * BATCH, "response_changed")
            pair["ratio"] = pair["warm_ns"] / pair["cold_ns"]
    metric = statistics.median(p["ratio"] for p in record["pairs"])
    record.update(median_paired_ratio=metric, supported=metric <= 0.70, status="complete",
                  refusal="session_not_found", children_reaped=len(children), active_claims=0)


def main():
    record = {"schema": "film-warm-commands-dev/1", "batch": BATCH, "pairs": [], "status": "inconclusive"}
    try:
        require(len(sys.argv) == 1, "unexpected_arguments")
        record["revision"] = _revision()
        compare(record)
    except (Exception, KeyboardInterrupt) as exc:  # noqa: BLE001 - no raw errors or private paths in the receipt
        record["error"] = type(exc).__name__
    print(json.dumps(record, indent=2, sort_keys=True, allow_nan=False))
    return int(record["status"] != "complete")


if __name__ == "__main__":
    raise SystemExit(main())
