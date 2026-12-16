"""Opt-in execution and offline command timing evidence for a single disposable take."""

from __future__ import annotations

import hashlib
import json

from jevdual.pointer_trace import CLOCK, uptime_raw_ns

from . import Refused, require, save
from ._command_pipe import CommandPipe
from ._warm_worker import binding, checked_reply, digest, script

STAMPS = "command-stamps.json"
SCHEMA = "film-command-stamps/1"


def _saved_digest(value):
    """Hash the exact bytes expected from save(), independently of any subsequent disk read."""
    raw = (json.dumps(value, sort_keys=True, allow_nan=False) + "\n").encode()
    return hashlib.sha256(raw).hexdigest()


class WarmCommands:
    def __init__(self, browser, options, report):
        require(not browser.preflight_only and options.profile != "legacy", "warm_route_invalid")
        self.browser = browser
        self.route = "journey" if options.journey else options.scenario
        self.status = report["warm_commands"] = {"started": False, "reaped": False}
        self.pipe = None
        self.rows = []
        if browser.env.get("FOOTWORK_X11_PHASES") == "1":
            self.status["phase_mode"] = browser.env["FOOTWORK_X11_WARM_CAPTURE"]

    def __enter__(self):
        return self

    def bind(self, state):
        require(self.pipe is None and not state.take, "warm_already_started")
        self.pin = binding(state, x11_mode=self.browser.env.get("FOOTWORK_X11_WARM_CAPTURE"))
        self.pipe = CommandPipe(self.browser.env)
        self.status["started"] = True

    def invoke(self, name, args, one_shot):
        browser = self.browser
        complete = [*args, "--session", str(browser.session)]
        row = {"command": name, "request_ns": uptime_raw_ns()}
        if name in ("start", "take", "done"):
            if name == "take":
                require(args in (("begin",), ("end",)), "warm_command_invalid")
                row["command"] += " " + args[0]
            if name == "done":
                require(args == ("--no-judge",), "warm_command_invalid")
            code, reply = one_shot(browser.env, name, complete)
            if not code:
                checked_reply(code, reply)
        else:
            require(name in ("look", "preflight", "do") and self.pipe is not None, "warm_command_invalid")
            answer = self.pipe.exchange({
                "session": str(browser.session), "route": self.route, "binding": self.pin,
                "take": browser.take_id, "digest": digest([name, complete]),
            })
            require(isinstance(answer, dict), "warm_reply_invalid")
            if "phase_mode" in self.status:
                row["phases"] = answer.pop("phases", None)
                row["phase_mode"] = self.status["phase_mode"]
            require(set(answer) == {"code", "reply", "started_ns", "ended_ns"},
                    "warm_reply_invalid")
            code, reply = answer["code"], answer["reply"]
            data = checked_reply(code, reply)
            start, end = answer["started_ns"], answer["ended_ns"]
            require(type(start) is type(end) is int and row["request_ns"] <= start <= end <= uptime_raw_ns(),
                    "warm_clock_invalid")
            row.update(started_ns=start, ended_ns=end)
            if name == "do" and not code:
                row["action_id"] = data["receipt"]["action_id"]
            if name == "preflight":
                row["preflight_sha256"] = _saved_digest(data)
                if code:
                    # Only a genuine focus blocker can be handled by the journey's probe.
                    require(code == 4 and data["ready"] is False
                            and reply["error"]["code"] == data["first_blocker"]["code"], "warm_reply_invalid")
        row.update(return_ns=uptime_raw_ns(), exit_code=code)
        self.rows.append(row)
        return code, reply

    def __exit__(self, exc_type, exc, tb):
        if self.pipe is not None:
            try:
                self.pipe.close()
            finally:
                self.status["reaped"] = self.pipe.process.poll() is not None
        if exc_type is None:
            require(self.status["reaped"] and self.browser._intact(), "warm_cleanup_incomplete")
            root = self.browser.root
            stamps = {"schema": SCHEMA, "clock": CLOCK, "route": self.route,
                      "ledger_sha256": hashlib.sha256(_ledger(root)).hexdigest(), "commands": self.rows}
            self.status["stamps_sha256"] = _saved_digest(stamps)
            save(root / STAMPS, stamps)


def _ledger(root):
    from jevdual import take_events, take_export

    return take_export._read(root / "session" / take_events.NAME, take_export.MAX_SIDECAR, private=True)


def verify_stamps(root, *, report=None):
    """Check against the in-memory report before export, or its private copy for offline review."""
    from jevdual.take_export import _read

    try:
        if report is None:
            report = json.loads(_read(root / "report.json", 65_536, private=True))
        status = report["warm_commands"]
        checksum = _verify(root, phase_mode=status.get("phase_mode"))
        require(status["started"] is status["reaped"] is True and checksum == status["stamps_sha256"],
                "warm_stamps_invalid")
        return checksum
    except Exception:  # noqa: BLE001 - do not expose paths or private content from damaged evidence
        raise Refused("warm_stamps_invalid") from None


def _verify(root, *, phase_mode=None):
    """Rejoin saved intervals to the original closed ledger, including every focus decision."""
    from jevdual import take_export

    def read(path):
        return take_export._read(root / path, take_export.MAX_SIDECAR, private=True)

    stamp_bytes = read(STAMPS)
    stamps = json.loads(stamp_bytes)
    setup = json.loads(read("setup.json"))
    state = json.loads(read("session/session.json"))
    ledger = _ledger(root)
    take = state["take"]
    route = "journey" if setup["journey"] else setup["scenario"]
    require(set(stamps) == {"schema", "clock", "route", "ledger_sha256", "commands"}
            and stamps["schema"] == SCHEMA and stamps["route"] == route and state["status"] == "done"
            and stamps["clock"] == take["clock"] == CLOCK
            and stamps["ledger_sha256"] == hashlib.sha256(ledger).hexdigest(), "warm_stamps_invalid")
    rows = take_export._jsonl(ledger, "take")
    _, actions = take_export._ledger(rows, take)
    require(not state["pending"] and rows[-1]["pending"] is rows[-1]["interrupted"] is False
            and all(row["command"] == "do" for row in rows if row["what"] == "action_start")
            and all(a["end"]["status"] == "returned" and a["end"]["dispatched"] is True
                    and a["end"]["exit_code"] == 0 for a in actions.values()), "warm_stamps_invalid")
    verify_intervals(stamps["commands"], route, take, actions, read=read, phase_mode=phase_mode)
    return hashlib.sha256(stamp_bytes).hexdigest()


def verify_intervals(commands, route, take, actions, *, read, phase_mode=None):
    """Join each timed command to its action. Only the guest can reread original preflights.

    A host with the fixed nine-action X11 export can check the exact sequence and
    timings, including the two failed focus probes, without the original session.
    """
    require(isinstance(commands, list), "warm_stamps_invalid")
    phases = []
    mixed = keystroke = False
    if phase_mode is not None:
        from scripts.linux.portable_supervisor import FLOW_MODES, PKEYSTROKE_MODES, PMIXED_MODES

        from .phase_evidence import summarize

        require(route == "journey" and phase_mode in FLOW_MODES, "wrong_phase_mode")
        mixed = phase_mode in PMIXED_MODES
        keystroke = phase_mode in PKEYSTROKE_MODES
    entries = iter(commands)
    last = 1

    def read_row(command, *, warm=False, code=0):
        nonlocal last
        row = next(entries, None)
        require(row and row["command"] == command and type(row["exit_code"]) is int
                and row["exit_code"] == code, "warm_stamps_invalid")
        fields = ["request_ns", "return_ns"]
        if warm:
            fields[1:1] = ["started_ns", "ended_ns"]
        keys = {"command", "exit_code", *fields}
        if command == "do":
            keys.add("action_id")
        if command == "preflight":
            keys.add("preflight_sha256")
        if warm and phase_mode is not None:
            keys.update(("phases", "phase_mode"))
            require(row.get("phase_mode") == phase_mode, "wrong_phase_mode")
        require(set(row) == keys, "warm_stamps_invalid")
        for key in fields:
            require(type(row[key]) is int and last <= row[key], "warm_stamps_invalid")
            last = row[key]
        return row

    read_row("start")
    seen = []
    plan = script(route)
    expected = next(plan)
    while expected:
        name, shot = expected
        if name == "do" and not seen:
            begin = read_row("take begin")
            require(begin["request_ns"] <= take["start_ns"] <= begin["return_ns"], "warm_stamps_invalid")
        ready = True
        if name == "preflight" and read is None:
            require(route == "journey" and len(actions) == 9, "warm_route_invalid")
            ready = not shot.probe
        elif name == "preflight":
            raw = read(f"preflight-{shot.suffix}.json")
            preflight = json.loads(raw)
            ready = preflight["ready"]
            require(preflight["schema"] == "shot_preflight/1" and preflight["route"] == "owned-browser"
                    and preflight["dispatched"] is preflight["authorized"] is False
                    and preflight["recheck_at_dispatch"] is True and len(preflight["steps"]) == 1
                    and preflight["steps"][0]["action"] == shot.op, "warm_stamps_invalid")
            if ready is not True:
                require(ready is False and shot.probe and preflight["first_blocker"]["code"] == "target_unfocused",
                        "warm_stamps_invalid")
        row = read_row(name, warm=True, code=0 if ready else 4)
        if phase_mode is not None:
            phases.append(summarize(row, shot=shot, mixed=mixed, keystroke=keystroke))
        if name == "preflight" and read is not None:
            require(row["preflight_sha256"] == hashlib.sha256(raw).hexdigest(), "warm_stamps_invalid")
        if name == "do":
            aid = row["action_id"]
            action = actions[aid]
            require(row["started_ns"] <= action["start_ns"] <= action["end_ns"] <= row["ended_ns"],
                    "warm_stamps_invalid")
            seen.append(aid)
        try:
            expected = plan.send(ready)
        except StopIteration:
            break
    end = read_row("take end")
    read_row("done")
    require(end["request_ns"] <= take["end_ns"] <= end["return_ns"] and seen == list(actions)
            and not list(entries), "warm_stamps_invalid")
    return phases
