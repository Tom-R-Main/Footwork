"""Use a T3 device_open launcher or one opt-in, pinned, local scratch simulator session."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import signal
import sys
from dataclasses import dataclass
from itertools import chain
from pathlib import Path
from uuid import UUID

from jevdual.platform_identity import boot_identity

KINDS = {"ios": "simulator", "android": "emulator"}
DRIVER_VERSION = "0.22.0"
SCRATCH_APP = "org.footwork.Scratch"
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
DRIVER_TIMEOUT = 25
_DRIVER_ERRORS = frozenset({
    "DEVICE_IN_USE", "INVALID_ARGS", "APP_NOT_INSTALLED", "OBSERVATION_UNAVAILABLE",
    "UNSUPPORTED_OPERATION", "SESSION_NOT_FOUND", "AMBIGUOUS_MATCH", "TEXT_ENTRY_MISMATCH",
    "TEXT_INPUT_NOT_FOCUSED", "TEXT_INPUT_SYNTHESIS_UNAVAILABLE", "TEXT_INPUT_COMMIT_NOT_OBSERVED",
    "TEXT_INPUT_CLEAR_NOT_OBSERVED", "TEXT_INPUT_SYNTHESIS_BUDGET_EXCEEDED", "XCTEST_RECORDED_FAILURE",
    "NO_TEXT_INPUT_AT_POINT", "ELEMENT_OFFSCREEN", "APP_NOT_RUNNING", "RUNNER_BUSY",
})


class Refusal(Exception):
    """Codes are authored here. Driver text, device content and filenames never become diagnostics."""


class NotDispatched(Refusal):
    """A driver refusal that affirmatively certifies pre-input admission failure."""


class DriverRecovery(Refusal):
    """The driver attempted app recovery. A matching screen can belong to a new instance."""


def _recovery(block, *, error=False) -> DriverRecovery | None:
    """Read only the 0.22.0 daemon's diagnostic fields, never the UI tree or success message."""
    if not isinstance(block, dict):
        return None
    warnings = block.get("warnings")
    entries = warnings if isinstance(warnings, list) else ()
    for message in chain((block.get("warning"), block.get("message") if error else None), entries):
        if not isinstance(message, str):
            continue
        # The daemon can append this warning to other diagnostics. Do not echo any of them.
        if "Recovered Android app ANR before " in message or (
            "Android app ANR appeared after " in message and "was closed and relaunched" in message
        ):
            return DriverRecovery("driver_recovery_disclosed")
        if "Android app ANR blocked " in message and "Automatic recovery failed" in message:
            return DriverRecovery("driver_recovery_failed")
    return None


_TAP_UNCONFIRMED = re.compile(
    r"XCTest reported the tap as failed|treating the tap as landed",
    re.IGNORECASE,
)
_NOT_DISPATCHED_CONTRADICTION = re.compile(
    r"\bxctest\b.*\b(?:fail(?:ed|ure)?|succeed(?:ed|s)?|success|landed|recorded|synthesis"
    r"|tap(?:ped)?|press(?:ed)?|fill(?:ed)?|dispatch(?:ed)?)\b"
    r"|\b(?:fail(?:ed|ure)?|succeed(?:ed|s)?|success|landed|tap(?:ped)?|press(?:ed)?|fill(?:ed)?|dispatch(?:ed)?)\b.*\bxctest\b"
    r"|treating the tap as landed"
    r"|the tap likely escaped the app"
    r"|tapped via non-hittable coordinate fallback"
    r"|\b(?:tap|press|fill)\s+(?:succeeded|landed|dispatched)\b"
    r"|\b(?:tapped\s+@e\d+|filled\s+\d+\s+chars?)\b"
    r"|^\s*(?:tapped|filled)\b",
    re.IGNORECASE | re.DOTALL,
)


def _check_tap_reply(block, *, error: bool = False) -> None:
    # A same-scope tree change can make 0.22.0 report success after XCTest failed.
    # Neither this evidence nor a later predicate match identifies the tapped control.
    if not isinstance(block, dict):
        if error:
            raise Refusal("driver_unconfirmed")
        return
    warning = block.get("warning")
    if warning is not None and not isinstance(warning, str):
        raise Refusal("driver_unconfirmed")
    warnings = block.get("warnings")
    if warnings is not None and (not isinstance(warnings, list) or not all(isinstance(w, str) for w in warnings)):
        raise Refusal("driver_unconfirmed")
    messages = [warning] if isinstance(warning, str) else []
    if warnings:
        messages.extend(warnings)
    if error:
        message = block.get("message")
        if message is not None and not isinstance(message, str):
            raise Refusal("driver_unconfirmed")
        if isinstance(message, str):
            messages.append(message)
    pattern = _NOT_DISPATCHED_CONTRADICTION if error else _TAP_UNCONFIRMED
    for text in messages:
        if pattern.search(text):
            raise Refusal("driver_unconfirmed")


def _driver_error(err, action: str) -> Refusal:
    if not isinstance(err, dict):
        return Refusal("driver_refused")
    code, details = err.get("code"), err.get("details")
    if recovery := _recovery(err, error=True) or _recovery(details):
        return recovery
    if (action in ("press", "fill") and code in ("COMMAND_FAILED", "INVALID_ARGS", "ELEMENT_NOT_FOUND")
            and isinstance(details, dict) and details.get("dispatched") == "no"
            and err.get("dispatched", "no") == "no" and "dispatchedSteps" not in details
            and details.get("reason") in ("ref_not_found", "target_bounds_invalid",
                                          "tap_keyboard_occludes_target", "target_still_moving")):
        try:
            _check_tap_reply(err, error=True)
            _check_tap_reply(details, error=True)
        except Refusal as exc:
            return exc
        return NotDispatched(details["reason"])
    if isinstance(code, str) and code in _DRIVER_ERRORS:
        return Refusal(code.lower())
    return Refusal("driver_refused")


def require(condition, code: str) -> None:
    if not condition:
        raise Refusal(code)


def _object(pairs: list) -> dict:
    data = dict(pairs)
    require(len(data) == len(pairs), "duplicate_json_keys")
    return data


def decode(raw: bytes) -> dict:
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_object)
        require(isinstance(data, dict), "malformed_json")
        return data
    except (ValueError, RecursionError) as exc:
        raise Refusal("malformed_json") from exc


def _read(path: Path) -> bytes:
    require(path.is_file(), "binding_unavailable")
    with path.open("rb") as stream:
        raw = stream.read(65537)
    require(0 < len(raw) <= 65536, "invalid_binding")
    return raw


def _launcher_digest(command: Path) -> str:
    # The executable is a small shim. Its sibling launcher contains the actual target arguments.
    managed = Path.home() / ".t3/userdata/device/targets"
    require(command.name == "agent-device" and command.parent.parent == managed
            and command.resolve().parent.parent == Path.home().resolve() / ".t3/userdata/device/targets",
            "unbound_launcher")
    companion = command.with_name("agent-device-launcher.mjs")
    for path in (command, companion):
        require(path.is_absolute() and not path.is_symlink() and path.is_file(), "binding_unavailable")
        st = path.stat()
        require(st.st_uid == os.getuid() and not st.st_mode & 0o022, "untrusted_launcher")
    require(os.access(command, os.X_OK), "binding_unavailable")
    return hashlib.sha256(_read(command) + b"\0" + _read(companion)).hexdigest()


def _direct_command() -> Path:
    return Path.home() / ".t3/tools/agent-device" / DRIVER_VERSION / "node_modules/.bin/agent-device"


def _direct_digest(command: Path) -> str:
    require(command == _direct_command(), "untrusted_launcher")
    package = command.parents[1] / "agent-device"
    entry = package / "bin/agent-device.mjs"
    require(command.resolve() == Path.home().resolve() / entry.relative_to(Path.home())
            and os.access(command, os.X_OK), "untrusted_launcher")
    for path in (entry, package / "package.json"):
        st = path.stat()
        require(st.st_uid == os.getuid() and not st.st_mode & 0o022, "untrusted_launcher")
    manifest = decode(_read(package / "package.json"))
    require(manifest.get("name") == "agent-device" and manifest.get("version") == DRIVER_VERSION,
            "driver_version_mismatch")
    return hashlib.sha256(_read(entry)).hexdigest()


def _direct_config() -> str:
    # An explicit empty config disables inherited user/project targets and remote daemon URLs.
    path = Path.home() / ".local/state/footwork/mobile/local-ios.json"
    try:
        with path.open("xb") as f:
            f.write(b"{}")
    except FileExistsError:
        pass
    require(not path.is_symlink() and _read(path) == b"{}", "invalid_local_config")
    return str(path)


@dataclass(frozen=True)
class Binding:
    platform: str
    host: str
    device: str
    app: str
    address: str
    command: str
    launcher_digest: str
    boot: str
    direct_ios: bool = False

    @classmethod
    def local_ios(cls, host: str, device: str, app: str, address: str | None) -> Binding:
        require(sys.platform == "darwin" and host == "local" and app == SCRATCH_APP,
                "direct_ios_scratch_only")
        require(address and re.fullmatch(r"footwork-ios-[a-zA-Z0-9_-]{1,64}", address),
                "dedicated_session_required")
        require(re.fullmatch(r"[a-fA-F0-9-]{36}", device), "invalid_simulator_id")
        try:
            value = UUID(device)
        except ValueError as exc:
            raise Refusal("invalid_simulator_id") from exc
        require(value.int and str(value) == device.lower(), "invalid_simulator_id")
        command = _direct_command()
        return cls("ios", host, device, app, address, str(command), _direct_digest(command),
                   boot_identity(), True)

    @classmethod
    def from_open(cls, file: Path, host: str, device: str, app: str) -> Binding:
        """Take a trusted device_open result, never a shell command or unbound agent-device."""
        obj = decode(_read(file))
        d, agent = obj.get("device"), obj.get("agentDevice")
        require(isinstance(d, dict) and isinstance(agent, dict), "invalid_binding")
        platform = d.get("platform")
        require(isinstance(platform, str) and platform in KINDS, "unsupported_platform")
        require(d.get("physical") is False and d.get("booted") is True, "virtual_device_required")
        require(host and d.get("hostId") == host and device and d.get("id") == device, "wrong_device")
        require(re.fullmatch(r"[A-Za-z][\w-]*(?:\.[\w-]+)+", app, re.ASCII), "invalid_app_id")
        address, args = agent.get("session"), agent.get("targetArgs")
        require(isinstance(address, str) and re.fullmatch(r"t3-[\w-]+", address), "invalid_binding")
        require(isinstance(agent.get("command"), str), "invalid_binding")
        command = Path(agent["command"])
        require(command.parts[-4:] == ("device", "targets", address, "agent-device"), "unbound_launcher")
        flag = "--udid" if platform == "ios" else "--serial"
        require(isinstance(args, list) and len(args) == 8 and isinstance(args[5], str), "invalid_binding")
        require(args == ["--platform", platform, flag, device, "--config", args[5], "--session", address],
                "wrong_device")
        # The config contains T3 credentials. Only compare its location, never open it.
        require(Path(args[5]).parent == command.parents[2] / "hosts"
                and Path(args[5]).suffix == ".json", "wrong_device")
        digest = _launcher_digest(command)
        launcher = _read(command.with_name("agent-device-launcher.mjs"))
        bound = re.search(rb"^const bound = (\[.*\]);$", launcher, re.MULTILINE)
        require(bound and decode(b'{"argv":' + bound[1] + b'}')["argv"] == args, "unbound_launcher")
        return cls(platform, host, device, app, address, str(command), digest, boot_identity())

    @property
    def key(self) -> str:
        device = self.device.lower() if self.platform == "ios" else self.device
        return hashlib.sha256(json.dumps([self.host, self.platform, device]).encode()).hexdigest()


async def _invoke(command: str, args: tuple[str, ...], stdin: bytes) -> dict:
    """One bounded call. Cancellation kills this local invocation, never the daemon or its session."""
    env = {k: v for k, v in os.environ.items() if k in ("HOME", "PATH", "LANG", "TMPDIR", "USER")}
    proc = await asyncio.create_subprocess_exec(
        command, *args, "--json", "--no-record", stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        start_new_session=True, env=env,
    )
    try:
        async with asyncio.timeout(DRIVER_TIMEOUT):
            proc.stdin.write(stdin)
            await proc.stdin.drain()
            proc.stdin.close()
            try:
                await proc.stdout.readexactly(MAX_RESPONSE_BYTES + 1)
            except asyncio.IncompleteReadError as exc:
                raw = exc.partial
            else:
                raise Refusal("driver_reply_too_large")
            code = await proc.wait()
    except BaseException:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        await proc.communicate()
        raise
    if not raw:
        raise Refusal("driver_unavailable")
    reply = decode(raw)
    if recovery := _recovery(reply):
        raise recovery
    if recovery := _recovery(reply.get("data")):
        raise recovery
    if args[0] in ("press", "fill"):
        _check_tap_reply(reply)
    if code != 0 or reply.get("success") is not True or "error" in reply:
        err = reply.get("error")
        error = _driver_error(err, args[0])
        if isinstance(error, NotDispatched):
            # A conflicting tap disclosure overrides even an explicit no-dispatch code.
            _check_tap_reply(reply, error=True)
        # Only a coherent failure may certify no dispatch. Recovery evidence still
        # invalidates an otherwise contradictory response.
        if isinstance(error, DriverRecovery) or (reply.get("success") is False and code != 0 and "data" not in reply):
            raise error
        raise Refusal("driver_refused")
    require(isinstance(reply.get("data"), dict), "malformed_driver_reply")
    return reply["data"]


class AgentDevice:
    """Do not append overrides to a T3 launcher. Pin all selectors for the local scratch runner."""

    def __init__(self, binding: Binding):
        self.binding = binding

    async def call(self, *args: str, stdin: bytes = b"") -> dict:
        try:
            b = self.binding
            if b.direct_ios:
                require(Binding.local_ios(b.host, b.device, b.app, b.address) == b, "launcher_changed")
                args += ("--platform", "ios", "--udid", b.device, "--session", b.address,
                         "--config", _direct_config(), "--daemon-transport", "socket")
            else:
                require(_launcher_digest(Path(b.command)) == b.launcher_digest, "launcher_changed")
            data = await _invoke(b.command, args, stdin)
            if recovery := _recovery(data):
                raise recovery
            if args[0] in ("press", "fill"):
                _check_tap_reply(data)
            return data
        except TimeoutError as exc:
            raise Refusal("driver_timeout") from exc
        except OSError as exc:
            raise Refusal("driver_unavailable") from exc

    async def identity(self) -> int:
        b = self.binding
        require(boot_identity() == b.boot, "host_restarted")
        entries = (await self.call("session", "list")).get("sessions")
        require(isinstance(entries, list), "session_uncertain")
        matches = [s for s in entries if isinstance(s, dict) and s.get("address", s.get("name")) == b.address]
        require(len(matches) == 1, "session_uncertain")
        row = matches[0]
        require(row.get("platform") == b.platform and row.get("id") == b.device and
                row.get("kind") == KINDS[b.platform] and row.get("target") == "mobile", "wrong_device")
        created = row.get("createdAt")
        require(type(created) is int and created > 0, "session_uncertain")
        return created

    async def foreground(self) -> str:
        b = self.binding
        state = await self.call("appstate")
        require(state.get("platform") == b.platform, "wrong_device")
        if b.platform == "android":
            require(state.get("package") == b.app, "wrong_app")
            activity = state.get("activity")
            require(isinstance(activity, str) and activity, "foreground_uncertain")
            return activity
        require(state.get("device_udid") == b.device, "wrong_device")
        require(state.get("appBundleId") == b.app and state.get("surface") == "app", "wrong_app")
        require(state.get("source") == "runner" and state.get("state") == "runningForeground",
                "foreground_uncertain")
        return b.app

    async def read(self, created: int) -> tuple[str, dict]:
        require(await self.identity() == created, "session_changed")
        activity = await self.foreground()
        options = ("--observe-only",) if self.binding.platform == "ios" else ()
        data = await self.call("snapshot", *options)
        require(await self.foreground() == activity, "foreground_changed")
        require(await self.identity() == created, "session_changed")
        require(data.get("appBundleId") == self.binding.app, "wrong_app")
        if self.binding.platform == "ios":
            observation = data.get("observation")
            require(isinstance(observation, dict) and observation.get("mode") == "observe-only" and
                    observation.get("activationPerformed") is False and
                    observation.get("appState") == "runningForeground" and
                    observation.get("appStateSource") == "xcuiapplication-state", "foreground_uncertain")
        return activity, data
