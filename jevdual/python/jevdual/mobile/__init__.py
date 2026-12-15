"""Opt-in scratch application sessions on T3-bound iOS simulators and Android emulators."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import sys
import time
from argparse import Namespace
from contextlib import closing
from dataclasses import replace
from pathlib import Path

from .driver import (
    DRIVER_VERSION,
    SCRATCH_APP,
    AgentDevice,
    Binding,
    DriverRecovery,
    NotDispatched,
    Refusal,
    require,
)
from .export import add_options as add_export_options
from .export import export_session
from .gestures import ACTIONS, DIRECTIONS, EXPECT, LANES, PAN_DURATION_MS, Request, Screen, grants
from .journal import GENERATION_TTL_S, Journal

MAX_WAIT_MS = 10000


def capabilities() -> dict:
    """Describe code support without inferring that a host or a device is ready."""
    return {
        "schema": "footwork.mobile/1", "transport": "t3_device_open", "qualification": "unverified",
        "agent_device_version": DRIVER_VERSION,
        "direct_ios": {"host": "local", "app_id": SCRATCH_APP, "session_prefix": "footwork-ios-"},
        "platforms": {
            "ios": {"kind": "simulator", "unit": "points", "foreground": "xcuiapplication_state"},
            "android": {"kind": "emulator", "unit": "pixels", "foreground": "package_activity"},
        },
        "actions": {"tap": "pinned_press", "text": "pinned_fill_stdin", "swipe": "finger_direction",
                    "scroll": "content_direction_pan"},
        "readback": list(EXPECT), "generation_ttl_s": GENERATION_TTL_S, "max_wait_ms": MAX_WAIT_MS,
        "distance_percent": {"minimum": 10, "maximum": 50, "default": 50},
        "pan_duration_ms": dict(PAN_DURATION_MS, actions=["scroll"], basis="requested_not_measured"),
        "lanes": {"vertical": ["left", "center", "right"], "horizontal": ["top", "center", "bottom"],
                  "default": "center", "actions": ["scroll", "swipe"], "selection": "explicit_only"},
        "scope": "explicit_scratch_app_and_controls",
        "unsupported": ["physical_devices", "desktop_pointer", "filmed_cursor", "background_input",
                        "secure_fields", "unbound_coordinates", "app_launch", "automatic_retry"],
    }


def add_parser(sub):
    mobile = sub.add_parser("mobile", help="consented scratch controls on Android emulators and iOS simulators")
    mobile.set_defaults(fn=cmd_mobile)
    commands = mobile.add_subparsers(dest="mobile_cmd", required=True)
    commands.add_parser("capabilities", help="offline support contract, no device access")

    def command(name, help_text):
        p = commands.add_parser(name, help=help_text, allow_abbrev=False)
        p.add_argument("--session", required=True, help="private Footwork session name, not a directory")
        return p

    start = command("start", "attach to a scratch app already open through T3's device_open launcher")
    binding = start.add_mutually_exclusive_group(required=True)
    binding.add_argument("--binding", type=Path, help="trusted raw device_open JSON result")
    binding.add_argument("--direct-ios", action="store_true", help="local org.footwork.Scratch simulator only")
    start.add_argument("--driver-session", help="direct iOS only, pre-opened footwork-ios-... session")
    start.add_argument("--host-id", required=True)
    start.add_argument("--device-id", required=True)
    start.add_argument("--app-id", required=True, help="exact package or bundle ID")
    start.add_argument("--allow-scratch", action="store_true", required=True,
                       help="consent to the following actions in this disposable scratch app")
    start.add_argument("--allow", action="append", required=True, metavar="ACTION=ID",
                       help="repeat for each tap, text, scroll, swipe or read accessibility identifier")
    command("look", "observe granted controls and issue a short-lived generation")
    do = command("do", "admit one gesture and check one explicit postcondition")
    do.add_argument("action", choices=ACTIONS)
    do.add_argument("target", help="exact granted accessibility identifier")
    do.add_argument("--operation-id", required=True, help="unique per device, never replayed")
    do.add_argument("--generation", required=True, help="single-use token from look")
    do.add_argument("--direction", choices=DIRECTIONS, help="finger for swipe, content for scroll")
    do.add_argument("--distance-percent", type=int, help="scroll/swipe fraction of panel axis, 10–50 (default 50)")
    do.add_argument("--pan-duration-ms", type=int,
                    help=f"scroll pan duration request, {PAN_DURATION_MS['minimum']}–{PAN_DURATION_MS['maximum']} ms "
                         f"(default {PAN_DURATION_MS['default']}), not a measured contact time")
    do.add_argument("--lane", choices=tuple(LANES),
                    help="scroll/swipe start across the panel: left|center|right when vertical, "
                         "top|center|bottom when horizontal (default center)")
    do.add_argument("--expect-id", help="read-granted ID or the same target, required except for text")
    do.add_argument("--expect-state", choices=EXPECT, help="required except for text, must change")
    do.add_argument("--text-stdin", action="store_true", help="single line for text or exact label/value")
    do.add_argument("--wait-ms", type=int, default=0,
                    help="total readback budget including settling and the first observation, "
                         "1–10000 ms (default 0 for one observation)")
    command("status", "inspect retained receipts offline").add_argument("--operation-id")
    add_export_options(command("export", "write a private, redacted timing and intent timeline offline"))
    command("cancel", "permanently revoke this session without closing the device").add_argument(
        "--reviewed-operation", help="after cancellation and manual review, acknowledge this unknown operation")


def _request(args) -> Request:
    text = None
    if args.text_stdin:
        require(not sys.stdin.isatty(), "piped_text_required")
        try:
            text = sys.stdin.buffer.read(4098).removesuffix(b"\n").decode()
        except UnicodeError as exc:
            raise Refusal("invalid_text") from exc
    return Request(args.action, args.target, args.direction, args.expect_id, args.expect_state, text,
                   args.distance_percent, args.pan_duration_ms, args.lane)


async def _screen(driver: AgentDevice, row) -> Screen:
    activity, data = await driver.read(row["created"])
    b = driver.binding
    return Screen.parse(b.app, b.platform, activity, data, direct_ios=b.direct_ios)


async def _observe(journal, driver, row, req, before, details):
    """Poll an unchanged observer only. This function has no path to input dispatch."""
    timing = details["host_monotonic_ns"]
    wait_ms = details["wait_ms"]
    last = before.epoch
    deadline_ns = timing["call_end"] + wait_ms * 1_000_000
    remaining = (deadline_ns - time.monotonic_ns()) / 1e9
    async with asyncio.timeout(remaining if wait_ms else None):
        # The first observed scene is authoritative. If the operator budgeted a wait,
        # allow an already-visible iOS keyboard time to dismiss before observing a tap.
        if (wait_ms >= 1000 and before.platform == "ios" and req.action == "tap"
                and before.keyboard.get("kind") in ("visible", "derived")
                and before.keyboard.get("visible", True) is True):
            details["pre_read_settle_ms"] = 500
            await asyncio.sleep(0.5)
        elif wait_ms >= 2000 and before.platform == "ios" and req.action == "swipe":
            # The simulator may acknowledge contact before the inertial glide ends.
            # Keep the first read authoritative, including missing / incomplete trees.
            details["pre_read_settle_ms"] = 1000
            await asyncio.sleep(1)
        while True:
            after = await _screen(driver, row)
            timing["observed"] = time.monotonic_ns()
            require(not wait_ms or timing["observed"] <= deadline_ns, "readback_timeout")
            require(after.epoch > last and (last == before.epoch or after.epoch == last + 1),
                    "readback_scope_changed")
            last = details["readback_epoch"] = after.epoch
            details["readback_snapshot"] = after.backend
            details["readback_viewport"] = after.size
            details["observations"] += 1
            if req.readback(before, after, details):
                return
            require(wait_ms, "readback_mismatch")
            await asyncio.sleep(0.05)
            require(not journal.session()["cancelled"], "readback_cancelled")


async def _perform(journal: Journal, driver: AgentDevice, args) -> dict:
    op = args.operation_id
    journal.unused(op)
    try:
        row = journal.current(args.generation)
        require(0 <= args.wait_ms <= MAX_WAIT_MS, "invalid_wait")
        req = _request(args)
        req.validate(json.loads(row["grants"]))
        before = await _screen(driver, row)
        # A full, unscoped CLI snapshot advances the driver's epoch by one. Extra observations
        # invalidate old plans even if the controls look identical when read again.
        require(before.epoch == row["epoch"] + 1 and before.fingerprint(row["salt"]) == row["digest"],
                "stale_screen")
        if not before.keyboard:
            kb = await driver.call("keyboard", "status")
            require(kb.get("platform") == driver.binding.platform and kb.get("action") == "status" and
                    kb.get("visible") is False, "keyboard_uncertain")
            before = replace(before, keyboard={"kind": "absent"})
        plan = req.plan(before)
        details = {"target": req.target, "observer": req.observer or req.target,
                   "predicate": req.predicate or "value", "viewport": before.size, "epoch": before.epoch,
                   "platform": driver.binding.platform, "device_key": driver.binding.key,
                   "app_id": driver.binding.app, "direction": req.direction,
                   "snapshot": before.backend, "wait_ms": args.wait_ms, "observations": 0,
                   "unit": capabilities()["platforms"][driver.binding.platform]["unit"], "plan": plan}
        if req.action in ("swipe", "scroll"):
            details["distance_percent"] = req.distance_percent or 50
            # Record only explicit choices, so default receipts and exports keep their legacy shape.
            if req.lane is not None:
                details["lane"] = req.lane
            if req.pan_duration_ms is not None:
                details["pan_duration_ms"] = req.pan_duration_ms
        journal.record(op, req.action, generation=args.generation, details=details)
    except Refusal as exc:
        if isinstance(exc, DriverRecovery):
            # No requested input yet. Retire this grant before publishing its refusal.
            journal.cancel()
        journal.record(op, args.action, refused=str(exc))
        return journal.receipt(op)

    # A dispatch acknowledgement does not prove an effect. A killed process leaves pending
    # durable, and no following operation may proceed until an explicit disposition.
    reason = None
    not_sent = False
    try:
        stdin = req.text.encode() if req.action == "text" else b""
        # Bracket the client call, including process startup and transport. No device-clock inference.
        timing = details["host_monotonic_ns"] = {"call_start": time.monotonic_ns()}
        try:
            reply = await driver.call(*plan, stdin=stdin)
        except NotDispatched:
            not_sent = True
            details["dispatch_basis"] = "driver_dispatched_no"
            raise
        finally:
            timing["call_end"] = time.monotonic_ns()
        require(reply.get("targetHittable", True) is True, "target_unconfirmed")
        if "resolution" in reply:
            resolution = reply["resolution"]
            require(isinstance(resolution, dict) and resolution.get("kind") != "label-fallback",
                    "target_unconfirmed")
            if req.action in ("text", "tap"):
                require(resolution.get("source") == "ref" and resolution.get("kind") == "exact"
                        and resolution.get("phase") == "pre-action", "target_unconfirmed")
        require(not reply.get("targetActivation") and reply.get("verification") != "unconfirmed",
                "driver_unconfirmed")
        await _observe(journal, driver, row, req, before, details)
    except Refusal as exc:
        reason = str(exc)
    except TimeoutError:
        reason = "readback_timeout"
    except (ValueError, OSError, sqlite3.Error):
        reason = "readback_unavailable"
    try:
        return journal.finish(op, reason, details, not_sent=not_sent)
    except sqlite3.Error:
        # The durable pending row still fences the device.
        return {"outcome": "unknown", "reason": "receipt_unavailable", "potentially_sent": True,
                "verified": False, "id": op}


async def run(args: Namespace) -> dict:
    if args.mobile_cmd == "capabilities":
        return capabilities()
    if args.mobile_cmd == "export":
        return export_session(args)
    with closing(Journal(args.session)) as journal:
        if args.mobile_cmd == "cancel":
            return journal.cancel(args.reviewed_operation)
        if args.mobile_cmd == "status":
            return journal.status(args.operation_id)
        if args.mobile_cmd == "start":
            require(args.allow_scratch is True, "scratch_consent_required")
            allowed = grants(args.allow)
            if args.direct_ios:
                binding = Binding.local_ios(args.host_id, args.device_id, args.app_id, args.driver_session)
            else:
                require(args.driver_session is None, "no_session_override")
                binding = Binding.from_open(args.binding, args.host_id, args.device_id, args.app_id)
            with journal.claim(binding.key):
                journal.check_start(binding.key)
                driver = AgentDevice(binding)
                created = await driver.identity()
                await driver.foreground()
                journal.start(binding, created, allowed)
                return journal.status()

        row = journal.session()
        binding = Binding(**json.loads(row["binding"]))
        require(row["device"] == binding.key, "invalid_binding")
        with journal.claim(binding.key):
            driver = AgentDevice(binding)
            if args.mobile_cmd == "do":
                receipt = await _perform(journal, driver, args)
                return {"session": journal.name, "receipt": receipt}
            require(args.mobile_cmd == "look", "unsupported_operation")
            journal.active()
            journal.forget()
            try:
                screen = await _screen(driver, row)
            except DriverRecovery:
                journal.cancel()
                raise
            generation = journal.remember(screen.epoch, screen.fingerprint(row["salt"]))
            return {"session": journal.name, "platform": binding.platform, "generation": generation,
                    "viewport": screen.size, "unit": capabilities()["platforms"][binding.platform]["unit"],
                    "controls": screen.controls(json.loads(row["grants"]))}


async def cmd_mobile(args: Namespace) -> int:
    from jevdual.session import _record_cli_error

    code = 0
    try:
        result = await run(args)
        if args.mobile_cmd == "do":
            receipt = result["receipt"]
            if receipt["outcome"] != "confirmed":
                code = 4 if receipt["outcome"] == "refused" else 5
                _record_cli_error("mobile_" + receipt["reason"], "Review the mobile operation receipt")
    except (Refusal, OSError, sqlite3.Error, ValueError) as exc:
        code = 4
        reason = str(exc) if isinstance(exc, Refusal) else "state_unavailable"
        result = {"outcome": "refused", "reason": reason}
        _record_cli_error("mobile_" + reason, "Mobile command refused")
    print(json.dumps(result, allow_nan=False))
    return code
