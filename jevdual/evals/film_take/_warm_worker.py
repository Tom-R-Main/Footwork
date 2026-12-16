"""Only the three short commands of one registered rehearsal, over inherited pipes."""

from __future__ import annotations

import contextlib
import contextvars
import hashlib
import io
import json
import logging
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from jevdual.pointer_trace import uptime_raw_ns

from . import Refused, require
from ._command_pipe import serve


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def binding(state, *, x11_mode=None):
    """Commit the launch identities, including the disposable directories, before the first look."""
    from jevdual.performance import PROFILE_NAMES

    target, launch, holder = state.browser_target, state.browser_launch, state.browser_holder
    fixture = re.fullmatch(r"http://127\.0\.0\.1:([1-9][0-9]{0,4})/[a-f0-9]{32}/", state.last_url)
    profile, runtime = Path(target["profile"]), Path(holder["runtime"])
    directories = []
    if x11_mode is None:
        require(launch["new_process"] is True and profile.name == "profile", "warm_binding_invalid")
        scratch = profile.parent
    else:
        # Only the detached Linux harness owns Chrome before start. Pin its display too.
        require(sys.platform == "linux" and launch["new_process"] is False, "warm_binding_invalid")
        from scripts.linux.portable_capture import warm_scratch

        scratch, display = warm_scratch(state, x11_mode)
        directories.append((x11_mode, display))
    require(
        state.mode == "browser" and state.posture == "exclusive_desktop" and state.coordination_token
        and state.filmed["profile"] in PROFILE_NAMES and state.filmed["profile"] != "legacy"
        and not state.authorized and not state.secret_names and not state.pending
        and not state.filmed.get("take_ended") and not state.authority
        and fixture and int(fixture[1]) <= 65535
        and re.fullmatch("[a-fA-F0-9]{32}", target["target"])
        and set(target) == {"pid", "incarnation", "profile", "port", "target"}
        and set(holder) == {"pid", "boot", "start", "runtime"}
        and launch["pid"] == target["pid"] == state.pid
        and launch["incarnation"] == target["incarnation"]
        and runtime.parent == scratch / f"fw-bh-{os.getuid()}"
        and state.path.name == "session", "warm_binding_invalid",
    )
    for path in (state.path.parent, state.path, scratch, profile, runtime):
        meta = path.lstat()
        require(path.resolve(strict=True) == path and path.is_dir() and meta.st_uid == os.getuid()
                and not meta.st_mode & 0o077, "warm_binding_invalid")
        directories.append((meta.st_dev, meta.st_ino))
    return digest([directories, state.dir, state.task, state.window_id, state.last_url, state.filmed["profile"],
                   launch, holder, target, state.coordination_token])


@dataclass(frozen=True)
class Shot:
    number: int
    op: str
    label: str
    expected: str
    condition: str
    probe: bool

    @property
    def suffix(self):
        return f"{self.number}-focus-check" if self.probe else str(self.number)

    def arguments(self, session, name, target, snapshot):
        from jevdual.preflight import MAX_BYTES
        from jevdual.take_export import _read

        path = session.parent / f"shot-{self.suffix}.json"
        step = {"op": self.op, "target": target}
        extra = []
        if self.op == "scroll":
            step["direction"] = "down"
            extra = ["down", "400"]
        elif self.op == "type":
            step["verify"] = "field"
            extra = [self.expected, "--ready", "focused"]
        elif self.label == "Save":
            extra = ["--hold-ms", "500"]
        plan = {"schema": "shot/1", "film": True, "steps": [step], "snapshot_id": snapshot}
        require(_read(path, MAX_BYTES, private=True) == (json.dumps(plan, sort_keys=True) + "\n").encode(),
                "warm_plan_changed")
        if name == "preflight":
            return ["--plan", str(path)]
        return [self.op, str(target), *extra, "--snapshot-id", snapshot, "--no-judge",
                "--until", self.expected, "--condition", self.condition, "--timeout", "5"]


def script(route):
    """Generate the next *allowed* invocation. Only a host request can actually run it."""
    require(route in ("journey", "panel_filter", "visible_filter"), "warm_route_invalid")
    number = 1

    def step(op, label, expected, condition, *, probe=False):
        nonlocal number
        shot = Shot(number, op, label, expected, condition, probe)
        yield "look", None
        if not (yield "preflight", shot):
            require(probe, "warm_preflight_failed")
            return False
        yield "do", shot
        number += 1
        if op == "click" and condition == "result":
            yield "look", None
        return True

    if route == "visible_filter":
        yield from step("click", "Open", "4 open orders", "result")
        return
    if route == "journey":
        yield from step("click", "Orders", "All orders", "visible")
    yield from step("scroll", "All orders", "Closed", "visible")
    yield from step("click", "Closed", "8 closed orders", "result")
    if route == "journey":
        yield from step("click", "Projects", "Name", "visible")
        for label, text in (("Name", "Atlas"), ("City", "Lima")):
            if not (yield from step("type", label, text, "result", probe=True)):
                yield from step("click", label, label, "focused")
                yield from step("type", label, text, "result")
        yield from step("click", "Save", "Atlas · Lima", "result")


def _unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "warm_reply_invalid")
    return obj


def invoke(command, args, *, phases=None, fast=False, mixed=False, cadence=None, scene_session=None):
    """Exactly one JSON router call. Its stdin ends at the request, never at the next frame."""
    from jevdual import cli

    effective_cadence = cadence if cadence is not None else ("natural" if mixed else None)
    payload = json.dumps({"command": command, "args": args})
    require(len(payload) <= 65536, "warm_request_oversize")
    stdin, root = sys.stdin, logging.getLogger()
    handlers, level = root.handlers, root.level
    environment = dict(os.environ)
    root.handlers = []
    try:
        with io.StringIO(payload) as source, io.StringIO() as output, contextlib.redirect_stdout(output):
            sys.stdin = source
            if phases is None and not fast and effective_cadence is None and scene_session is None:
                code = contextvars.Context().run(cli.main, ["invoke"])
            else:
                def run():
                    with contextlib.ExitStack() as stack:
                        if scene_session is not None:
                            stack.enter_context(scene_session.bind())
                        if fast:
                            from jevdual.browser_driver import fast_pacing

                            stack.enter_context(fast_pacing())
                        if effective_cadence is not None:
                            from jevdual.typed_input import typing_cadence

                            stack.enter_context(typing_cadence(effective_cadence))
                        if phases is None:
                            return cli.main(["invoke"])
                        from jevdual.action_timing import collect

                        with collect() as spans:
                            result = cli.main(["invoke"])
                        phases.extend(spans)
                        return result

                code = contextvars.Context().run(run)
            reply = json.loads(output.getvalue(), object_pairs_hook=_unique)
    finally:
        sys.stdin = stdin
        # cli._legacy_main uses basicConfig inside the router's temporary stderr redirect.
        # An old StreamHandler would retain that command's diagnostics and swallow the next one's.
        new_handlers, root.handlers = root.handlers, handlers
        root.setLevel(level)
        for handler in new_handlers:
            handler.close()
    require(dict(os.environ) == environment, "warm_environment_changed")
    return code, reply


def checked_reply(code, reply):
    require(
        type(code) is int and 0 <= code <= 255 and isinstance(reply, dict)
        and set(reply) == {"schema_version", "exit_code", "command_completed", "effect_verification",
                           "output", "diagnostics", "data", "error"}
        and reply["schema_version"] == "1" and type(reply["exit_code"]) is int and reply["exit_code"] == code
        and reply["command_completed"] is (code == 0) and reply["effect_verification"] == "not_asserted"
        and isinstance(reply["output"], str) and isinstance(reply["diagnostics"], str), "warm_reply_invalid",
    )
    error = reply["error"]
    if code:
        require(isinstance(error, dict) and isinstance(error.get("code"), str)
                and isinstance(error.get("message"), str), "warm_reply_invalid")
    else:
        require(error is None and isinstance(reply["data"], dict), "warm_reply_invalid")
    return reply["data"]


def _check_held(state, *, x11_mode=None):
    from jevdual import browser_driver as driver
    from jevdual import browser_session_holder as holders

    holder = state.browser_holder
    runtime = Path(holder["runtime"])
    target = state.browser_target
    profile = Path.home() / "chrome" if x11_mode else Path(os.environ["TMPDIR"]) / "profile"
    require(driver.PROFILE_DIR == profile == Path(target["profile"])
            and driver.PORT == target["port"] and holders.enabled(), "warm_profile_invalid")
    live = holders.holder_live(runtime)
    require(live and not live.get("private_pin") and all(live[k] == v for k, v in holder.items())
            and live["launch_identity"] == state.browser_launch and live["port"] == driver.PORT
            and live["window_id"] == state.window_id and live["chrome_pid"] == state.pid,
            "warm_holder_changed")


class Worker:
    """Retain the route position and pins only. Reload session state for each invocation."""

    def __init__(self, *, fast=False, mixed=False, cadence=None, scene_session=None):
        self.fast = fast
        self.mixed = mixed
        self.cadence = cadence if cadence is not None else ("natural" if mixed else None)
        self.scene_session = scene_session
        self.identity = self.take = self.snapshot = self.prepared = None
        self.count = 0

    def __call__(self, request):
        from jevdual.surface_inspect import load_session

        require(set(request) == {"session", "route", "binding", "take", "digest"}, "warm_request_invalid")
        session = Path(request["session"])
        identity = (session, request["route"], request["binding"])
        if self.identity is None:
            self.identity = identity
            self.script = script(request["route"])
            self.expected = next(self.script)
        require(identity == self.identity and self.expected is not None, "warm_session_changed")
        state = load_session(session)
        mode = os.environ.get("FOOTWORK_X11_WARM_CAPTURE")
        require(mode is None or request["route"] == "journey", "warm_route_invalid")
        require(binding(state, x11_mode=mode) == request["binding"], "warm_session_changed")
        _check_held(state, x11_mode=mode)
        if self.count < 2:
            require(not state.take and request["take"] is None, "warm_take_changed")
        else:
            require(state.take["id"] and request["take"] == state.take["id"] and not state.take.get("end_ns")
                    and self.take in (None, state.take), "warm_take_changed")
            self.take = state.take
        name, shot = self.expected
        args = []
        if shot:
            target, snapshot = self._target(state, shot)
            if name == "preflight":
                self.prepared = (target, snapshot)
            require((target, snapshot) == self.prepared, "warm_target_changed")
            args = shot.arguments(session, name, target, snapshot)
        args += ["--session", str(session)]
        require(request["digest"] == digest([name, args]), "warm_command_mismatch")
        self.count += 1
        if self.fast or self.cadence is not None or self.scene_session is not None:
            require(request["route"] == "journey", "warm_route_invalid")
        phases = None
        if mode and os.environ.get("FOOTWORK_X11_PHASES") == "1":
            from scripts.linux.portable_supervisor import FLOW_MODES

            if mode in FLOW_MODES:
                phases = []
        started = uptime_raw_ns()
        if self.fast or self.cadence is not None or self.scene_session is not None:
            code, reply = invoke(
                name, args, phases=phases, fast=self.fast, cadence=self.cadence, scene_session=self.scene_session,
            )
        elif phases is None:
            code, reply = invoke(name, args)
        else:
            code, reply = invoke(name, args, phases=phases)
        ended = uptime_raw_ns()
        data = checked_reply(code, reply)
        if name == "look" and code == 0:
            self.snapshot = data["snapshot_id"]
        if code and not (name == "preflight" and shot.probe and code == 4
                         and reply["error"]["code"] == "target_unfocused"
                         and data["first_blocker"]["code"] == "target_unfocused" and data["ready"] is False):
            self.expected = None
        else:
            try:
                self.expected = self.script.send(code == 0)
            except StopIteration:
                self.expected = None
        answer = {"code": code, "reply": reply, "started_ns": started, "ended_ns": ended}
        if phases is not None:
            answer["phases"] = phases
        return answer

    def _target(self, state, shot):
        field = shot.label in ("Name", "City")
        current = [c for c in state.last_candidates if c["label"] == shot.label
                   and (field or c["role"] == "button")]
        require(len(current) == 1 and self.snapshot and self.snapshot == state.last_snapshot,
                "warm_target_changed")
        item = current[0]
        target = item["id"]
        require(type(target) is int and target >= 0 and sum(c["id"] == target for c in state.last_candidates) == 1,
                "warm_target_changed")
        if field:
            require(item["role"] == "textbox" and item["operations"] == ["type"]
                    and not item.get("value") and not item.get("value_truncated"), "warm_target_changed")
        else:
            require("click" in item["operations"], "warm_target_changed")
        return target, self.snapshot


def _no_driver(*args, **kwargs):
    raise Refused("warm_holder_required")


def main():
    from jevdual import effectors

    # In this disposable interpreter only. If the holder dies *inside* CLI bind, the normal
    # recovery factories cannot open another connection or a native driver in its place.
    effectors.browser_effector = effectors.desktop_effector = _no_driver
    mode = os.environ.get("FOOTWORK_X11_WARM_CAPTURE")
    if mode:
        from scripts.linux.portable_capture import geometry_reader
        from scripts.linux.portable_supervisor import PERSISTENT_MODES, PKEYSTROKE_MODES, PMIXED_MODES

        cadence = (
            "keystroke" if mode in PKEYSTROKE_MODES
            else "natural" if mode in PMIXED_MODES
            else None
        )
        with geometry_reader(mode) as scene_session:
            serve(Worker(
                fast=mode in PERSISTENT_MODES,
                cadence=cadence,
                scene_session=scene_session,
            ))
    else:
        serve(Worker())


if __name__ == "__main__":
    main()
