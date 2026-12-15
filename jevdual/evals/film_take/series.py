"""Run the ordered natural filter cases under one short operator notice."""

from __future__ import annotations

import argparse
import json
import multiprocessing
import os
import sys
import time
from pathlib import Path

from evals.film_recorder import RecordingRefused

from . import Refused, require, save
from .__main__ import _interrupts, _Parser, _rehearse, _report
from .host import notice, trusted
from .workflow import export

CASES = ("harbor-visible", "folio-visible", "harbor-panel", "folio-panel")
_CLEAN = {"browser": True, "holder": True, "scratch": True, "reservation": True}


def _case(options, parent, deadline):
    # Only invoked by a fresh spawned process. Every case owns its port, imported
    # browser configuration, scratch storage, desktop claim, ledger and window.
    os.umask(0o077)
    report = _report(options)
    report["notice"] = "series"
    try:
        with _interrupts() as interrupted:
            def check():
                interrupted()
                require(os.getppid() == parent and time.monotonic() < deadline, "series_expired")

            _rehearse(options, options.output, report, check)
            check()
            require(report["cleanup"] == _CLEAN, "cleanup_unverified")
            report["stage"] = "export"
            export(options.output)
            report.update(stage="complete", exported=True)
    except (RecordingRefused, Refused) as exc:
        report["error"] = str(exc)
        if isinstance(exc, RecordingRefused) and hasattr(exc, "recorder"):
            report["recorder"] = exc.recorder
    except (Exception, KeyboardInterrupt):  # noqa: BLE001 - withhold local state
        report["error"] = "operation_failed"
    save(options.output / "report.json", report)


def _one(options, deadline, check):
    check()
    require(time.monotonic() < deadline, "series_expired")
    options.output.mkdir(mode=0o700)
    child = multiprocessing.get_context("spawn").Process(target=_case, args=(options, os.getpid(), deadline))
    child.start()
    interrupted = False
    while child.is_alive():
        try:
            check()
            require(time.monotonic() < deadline, "series_expired")
        except Refused:
            if not interrupted and child.is_alive():
                # Allow a guarded operation to finish and the child's own finally blocks to run.
                child.terminate()
                interrupted = True
        child.join(timeout=0.2)
    child.join()
    require(child.exitcode == 0 and not interrupted, "child_interrupted")
    path = options.output / "report.json"
    require(not path.is_symlink() and path.is_file() and path.stat().st_size <= 16_384, "report_unavailable")
    return json.loads(path.read_bytes())


def _series(args, root, summary, check):
    require(sys.platform == "darwin", "macos_required")
    helper, script = trusted(args.helper, "capture-helper"), trusted(args.takeover, "takeover.sh")
    require(script.parent.name == "tools", "untrusted_tool")
    check()
    notice(script, "start", series=True)
    try:
        deadline = time.monotonic() + 110
        for case in CASES[CASES.index(args.first):]:
            check()
            app, scenario = case.split("-")
            options = argparse.Namespace(app=app, scenario=scenario + "_filter", profile="natural",
                                         output=root / case, helper=helper, starting_mark=True)
            summary["attempted"].append(case)
            report = _one(options, deadline, check)
            require("error" not in report and report.get("stage") == "complete"
                    and report.get("app") == app and report.get("scenario") == options.scenario
                    and report.get("profile") == options.profile and report.get("cleanup") == _CLEAN
                    and all(report.get(k) is True for k in ("recording_finalized", "fixture_verified", "exported")),
                    "case_unverified")
            summary["completed"].append(case)
    finally:
        notice(script, "done", series=True)
        summary["returned"] = True


def main(argv=None):
    parser = _Parser(description=__doc__, allow_abbrev=False)
    for key in ("helper", "takeover", "output"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--first", choices=CASES, default=CASES[0])
    parser.add_argument("--execute-live", action="store_true", required=True)
    args = parser.parse_args(argv)
    summary = {"schema": "film-series/1", "attempted": [], "completed": [], "returned": False}
    previous = os.umask(0o077)
    try:
        require(args.output.name not in ("", ".", ".."), "output_required")
        root = args.output.parent.resolve(strict=True) / args.output.name
        root.mkdir(mode=0o700)
        try:
            with _interrupts() as check:
                _series(args, root, summary, check)
        except Refused as exc:
            summary["error"] = str(exc)
        except (Exception, KeyboardInterrupt):  # noqa: BLE001 - no tracebacks or session data
            summary["error"] = "series_unavailable"
        save(root / "series.json", summary)
    except (OSError, Refused):
        summary["error"] = "output_unavailable"
    finally:
        os.umask(previous)
    print(json.dumps(summary, sort_keys=True))
    return int("error" in summary)


if __name__ == "__main__":
    raise SystemExit(main())

