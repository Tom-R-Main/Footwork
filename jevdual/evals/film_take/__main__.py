"""Operator entry point for one local, private macOS film rehearsal."""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import signal
import sys
from pathlib import Path

from evals.film_battery.catalog import APPS
from evals.film_battery.server import serving
from evals.film_recorder import RecordingRefused

from . import Refused, require, save
from .host import notice, owned_browser, trusted
from .workflow import export, perform


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse echoes unknown flags and rejected values, including any mistakenly pasted URL.
        super().error("invalid arguments (see --help)")


def parse(argv):
    from jevdual.performance import PROFILE_NAMES

    parser = _Parser(prog="python -m evals.film_take", description=__doc__, allow_abbrev=False)
    parser.add_argument("--scenario", choices=("visible_filter", "panel_filter"), required=True)
    parser.add_argument("--app", choices=APPS, required=True)
    parser.add_argument("--journey", action="store_true",
                        help="run the registered engineering journey on panel_filter only")
    parser.add_argument("--warm-commands", action="store_true",
                        help="reuse one private CLI interpreter for this named-profile take")
    parser.add_argument("--starting-mark", action="store_true",
                        help="prepare document focus on named profiles and place the pointer once off camera")
    parser.add_argument("--profile", choices=PROFILE_NAMES, required=True,
                        help="motion profile (legacy supports visible_filter only)")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--helper", type=Path, help="trusted native capture-helper")
    parser.add_argument("--capture-mcp", type=Path,
                        help="use DemoGeek's native operator recorder alongside --helper")
    mode.add_argument("--preflight-only", action="store_true",
                      help="check the first target and stop before capture, input or export")
    parser.add_argument("--takeover", type=Path, required=True, help="host tools/takeover.sh")
    parser.add_argument("--output", type=Path, required=True, help="new directory in an existing private parent")
    parser.add_argument("--execute-live", action="store_true", required=True,
                        help="allow one live isolated local take with a real pointer and window recording")
    options = parser.parse_args(argv)
    if options.warm_commands and (options.preflight_only or options.profile == "legacy"):
        parser.error("warm commands require a named-profile recording")
    if options.preflight_only and options.capture_mcp is not None:
        parser.error("operator recording requires --helper")
    if options.preflight_only and options.journey:
        parser.error("the geometry probe is limited to standalone scenarios")
    if options.journey and options.scenario != "panel_filter":
        parser.error("the engineering journey requires panel_filter")
    if options.profile == "legacy" and options.scenario == "panel_filter":
        parser.error("filmed scrolling requires a non-legacy profile")
    return options


@contextlib.contextmanager
def _interrupts():
    # Defer a host interrupt through an in-flight guarded command. Never start another action.
    interrupted = False

    def stop(*_):
        nonlocal interrupted
        interrupted = True

    def check():
        require(not interrupted, "interrupted")

    handlers = {sig: signal.signal(sig, stop) for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)}
    try:
        yield check
    finally:
        for sig, previous in handlers.items():
            signal.signal(sig, previous)


def _rehearse(options, root, report, check):
    check()
    report["stage"] = "fixture"
    journey = getattr(options, "journey", False)
    with (
        serving(options.scenario, app=options.app, **({"journey": True} if journey else {})) as server,
        owned_browser(root, report["cleanup"]) as browser,
        contextlib.ExitStack() as commands,
    ):
        browser.preflight_only = getattr(options, "preflight_only", False)
        if getattr(options, "warm_commands", False):
            from .warm_commands import WarmCommands

            browser.warm = commands.enter_context(WarmCommands(browser, options, report))
        if journey:
            from .journey import perform as perform_journey

            browser.journey = True
            perform_journey(options, browser, server, report, check)
        else:
            perform(options, browser, server, report, check)


def _run(options, root, report, check):
    require(sys.platform == "darwin", "macos_required")
    if not options.preflight_only:
        options.helper = trusted(options.helper, "capture-helper")
        if options.capture_mcp is not None:
            options.capture_mcp = trusted(options.capture_mcp, "capture-mcp")
            report["capture_route"] = "operator"
    script = trusted(options.takeover, "takeover.sh")
    require(script.parent.name == "tools", "untrusted_tool")
    report["stage"] = "takeover"
    check()
    if options.preflight_only:
        notice(script, "start", probe=True, mark=options.starting_mark)
    else:
        notice(script, "start")
    try:
        _rehearse(options, root, report, check)
    finally:
        notice(script, "done")
        report["returned"] = True
    check()
    if options.preflight_only:
        require(report.get("preflight_only") is True, "probe_unconfirmed")
        report["stage"] = "checked"
        return
    report["stage"] = "export"
    if getattr(options, "warm_commands", False):
        from .warm_commands import verify_stamps

        verify_stamps(root, report=report)
    if options.capture_mcp is not None:
        require(getattr(options, "operator_seal", None) is not None, "operator_not_finalized")
        export(root, operator_seal=options.operator_seal)
    else:
        export(root)
    report.update(stage="complete", exported=True)


def _report(options):
    return {
        "schema": "film-take/1", "scenario": options.scenario, "app": options.app,
        "profile": options.profile, "stage": "output", "fixture_verified": False,
        "recording_finalized": False, "exported": False, "returned": False, "cleanup": {},
        "cinema": "unassessed",
    }


def main(argv=None):
    options = parse(argv)
    report = _report(options)
    previous = os.umask(0o077)
    try:
        require(options.execute_live and options.output.name not in ("", ".", ".."), "output_required")
        root = options.output.parent.resolve(strict=True) / options.output.name
        root.mkdir(mode=0o700)
        try:
            with _interrupts() as check:
                _run(options, root, report, check)
        except Refused as exc:
            report["error"] = str(exc)
        except RecordingRefused as exc:
            # The adapter only emits closed reason codes, never helper stderr or fixture data.
            report["error"] = str(exc)
            if hasattr(exc, "recorder"):
                report["recorder"] = exc.recorder
        except (Exception, KeyboardInterrupt):  # noqa: BLE001 - never expose process or session details
            report["error"] = "operation_failed"
        save(root / "report.json", report)
    except (OSError, Refused):
        report["error"] = "output_unavailable"
    finally:
        os.umask(previous)
    print(json.dumps(report, sort_keys=True))
    return int("error" in report)


if __name__ == "__main__":
    raise SystemExit(main())
