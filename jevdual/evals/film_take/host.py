"""Own exactly one fresh Chrome launch. Cleanup never opens a browser or rebinds a session."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

import psutil

from . import Refused, require, save


def trusted(path: Path, name: str) -> Path:
    meta = path.lstat()
    require(
        path.name == name
        and stat.S_ISREG(meta.st_mode)
        and meta.st_uid in (os.getuid(), 0)
        and not meta.st_mode & 0o022
        and os.access(path, os.X_OK),
        "untrusted_tool",
    )
    return path.resolve(strict=True)


def _environment() -> dict[str, str]:
    # No inherited session, provider keys, browser override, proxy or private grants.
    env = {k: os.environ[k] for k in ("HOME", "USER", "LOGNAME", "LANG", "TMPDIR") if k in os.environ}
    env["PATH"] = "/usr/bin:/bin:/usr/sbin:/sbin"
    return env


def notice(script: Path, mode: str, *, series=False, probe=False, mark=False) -> None:
    starting = mode == "start"
    message = (
        "Footwork will drive and record one disposable Chrome window with synthetic orders."
        if starting else "The Footwork rehearsal has stopped."
    )
    if starting and probe:
        message = ("Footwork will check one local test window. "
                   + ("The test page may receive focus and the pointer will move to the starting mark. " if mark else "")
                   + "No clicks, typing or recording.")
    if starting and series:
        message = ("Footwork will run up to four local rehearsals, one disposable Chrome window at a time. "
                   "Only the synthetic app window will be recorded, without audio.")
    result = subprocess.run(
        [str(script), mode, message, "2"],
        stdin=subprocess.DEVNULL, capture_output=True, env=_environment(), timeout=40, check=False,
    )
    require(result.returncode == 0 and result.stdout.strip() == (b"go" if starting else b"shown"),
            "takeover_declined" if starting else "return_unconfirmed")


def _port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _invoke(env, command, args):
    """The normal Footwork CLI. Keep the one-shot URL off argv and its output off the terminal."""
    payload = json.dumps({"command": command, "args": args}).encode()
    with subprocess.Popen(
        [sys.executable, "-m", "jevdual.cli", "invoke"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        env=env, start_new_session=True,
    ) as child:
        try:
            raw, _ = child.communicate(payload, timeout=90)
        except subprocess.TimeoutExpired:
            # Give asyncio.run a chance to unwind the command's own guards before hard shutdown.
            child.send_signal(signal.SIGINT)
            try:
                child.communicate(timeout=20)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
            raise Refused("command_timeout") from None
        return child.returncode, json.loads(raw)


def _early_launch(output: str):
    # Start prints its launch identity before navigation, even if it never publishes session.json.
    match = re.search(
        r"^footwork's Chrome pid (\d+) started (\d+(?:\.\d+)?): launched by this start$",
        output, re.MULTILINE,
    )
    if match:
        return {"pid": int(match[1]), "incarnation": float(match[2]), "new_process": True}
    return None


class Browser:
    """Parent-owned paths plus the immutable identities learned from the single start."""

    def __init__(self, root: Path, scratch: Path, port: int):
        self.root, self.scratch, self.port = root, scratch, port
        self.session = root / "session"
        self.profile = scratch / "profile"
        self.profile.mkdir(mode=0o700)
        self.directories = {path: path.lstat() for path in (root, scratch, self.profile)}
        self.env = {
            **_environment(),
            "TMPDIR": str(scratch),  # private, short holder runtime and socket, even on failed start
            "FOOTWORK_CHROME_PROFILE": str(self.profile),
            "FOOTWORK_CHROME_PORT": str(port),
            "FOOTWORK_BROWSER_HOLDER": "1",
            "PYTHONPATH": str(Path(__file__).resolve().parents[2] / "python"),
        }
        self.launch = self.holder = self.target = self.token = None
        self.binding = self.take_id = None
        self.started = False
        self.journey = False
        self.preflight_only = False
        self.warm = None

    def _intact(self):
        try:
            return all(os.path.samestat(before, path.lstat()) for path, before in self.directories.items())
        except OSError:
            return False

    def _runtime(self, record):
        path = Path(record["runtime"])
        require(
            path.parent == self.scratch / f"fw-bh-{os.getuid()}"
            and path.resolve(strict=True) == path and path.is_dir(),
            "holder_mismatch",
        )
        return path

    def command(self, name: str, *args) -> dict:
        require(self._intact(), "path_replaced")
        if self.preflight_only:
            require(name in ("start", "look", "preflight", "done"), "probe_command_refused")
        if name == "start":
            require(not self.started and not self.session.exists() and not self.session.is_symlink(),
                    "session_not_new")
            self.started = True
        else:
            state = self._state()
            require(
                (not state.take and self.take_id is None) if self.preflight_only else
                (state.take.get("id") == self.take_id and bool(state.take.get("end_ns")) == (name == "done")),
                "take_changed",
            )
            # An offline boundary can still close a failed attempt after loss of the live holder.
            if not (name == "take" and args == ("end",)):
                self._live(state)
        if self.warm is None:
            code, reply = _invoke(self.env, name, [*args, "--session", str(self.session)])
        else:
            code, reply = self.warm.invoke(name, args, _invoke)
        if name == "start":
            self.launch = _early_launch(reply.get("output", ""))
        data = reply.get("data")
        if name == "preflight" and isinstance(data, dict):
            # Preflight's public shape never contains selectors, observations or command output.
            save(self.root / Path(args[1]).name.replace("shot-", "preflight-"), data)
        require(
            code == 0 and reply.get("exit_code") == 0 and reply.get("command_completed") is True
            and reply.get("error") is None and isinstance(data, dict),
            f"{name}_refused",
        )
        return data

    def start(self, url: str, profile: str):
        from jevdual import browser_driver as driver
        from jevdual.coordination import Coordinator
        from jevdual.surface_inspect import load_session

        # An earlier reservation can outlive a deleted output directory. Never adopt its token.
        require(not self._reservations(Coordinator()), "session_already_reserved")
        require(
            driver.PROFILE_DIR == self.profile and driver.PORT == self.port and driver.chrome_pid() is None,
            "browser_not_new",
        )
        task = ("Navigate synthetic orders, filter Closed and save one test project"
                if self.journey else "Filter the synthetic orders once")
        data = self.command(
            "start", task, "--browser", "--url", url,
            "--mode", "exclusive_desktop", "--pointer-motion", "filmed", "--performance-profile", profile,
        )
        state = load_session(self.session)
        launch, target = state.browser_launch, state.browser_target
        self.directories[self.session] = self.session.lstat()
        require(
            data["session"] == str(self.session) and data["url"] == state.last_url == url
            and data["pid"] == state.pid == launch["pid"] == target["pid"]
            and data["window_id"] == state.window_id and data["browser_target"] == target
            and data["coordination_token"] == state.coordination_token and state.coordination_token
            and state.posture == "exclusive_desktop" and state.mode == "browser"
            and state.filmed["profile"] == profile and not state.take and not state.pending
            and launch["new_process"] is True and target["incarnation"] == launch["incarnation"]
            and target["profile"] == str(self.profile) and target["port"] == self.port,
            "start_mismatch",
        )
        self.launch, self.target, self.token = launch, target, state.coordination_token
        self.binding = (state.window_id, url, profile)
        self._live(state)
        self.holder = state.browser_holder
        if self.warm is not None:
            self.warm.bind(state)

    def _state(self):
        from jevdual.surface_inspect import load_session

        require(self._intact(), "path_replaced")
        state = load_session(self.session)
        require(
            state.mode == "browser" and state.posture == "exclusive_desktop" and state.pid == self.launch["pid"]
            and (state.window_id, state.last_url, state.filmed["profile"]) == self.binding
            and state.browser_holder == self.holder and state.browser_launch == self.launch
            and state.browser_target == self.target and state.coordination_token == self.token,
            "binding_changed",
        )
        return state

    def _live(self, state):
        from jevdual import browser_session_holder as holders

        record = state.browser_holder
        live = holders.holder_live(self._runtime(record))
        require(
            live and all(live.get(k) == record[k] for k in ("pid", "boot", "start", "runtime"))
            and live.get("launch_identity") == self.launch and live["port"] == self.port
            and live["chrome_pid"] == state.pid and live["window_id"] == state.window_id,
            "holder_mismatch",
        )

    @contextlib.contextmanager
    def ledger(self):
        """Close the pinned take inside capture, even if begin committed but its reply was lost."""
        from jevdual.take_events import NAME, uptime_raw_ns

        require(not os.path.lexists(self.session / NAME), "take_not_new")
        earliest = uptime_raw_ns()
        try:
            opened = self.command("take", "begin")
            self.take_id = opened.get("take")
            require(self.take_id and opened["boundary"] == "begin", "begin_unconfirmed")
            yield
        finally:
            if not self.take_id and (self.session / NAME).is_file():
                take = self._state().take
                require(take.get("id") and earliest <= take["start_ns"] <= uptime_raw_ns(), "begin_unconfirmed")
                self.take_id = take["id"]
            if self.take_id:
                closed = self.command("take", "end")
                require(closed.get("take") == self.take_id and closed["boundary"] == "end", "end_unconfirmed")

    def _stop_holder(self):
        from jevdual import browser_session_holder as holders

        # The private TMPDIR is unique to this start. An interrupted start can lose its CLI reply.
        base = self.scratch / f"fw-bh-{os.getuid()}"
        require(not base.is_symlink(), "holder_mismatch")
        records = list(base.glob("*/holder.json"))
        require(len(records) <= 1, "holder_ambiguous")
        if records:
            runtime = self._runtime({"runtime": str(records[0].parent)})
            live = holders.holder_live(runtime)
            require(live and live["runtime"] == str(runtime) and live["port"] == self.port, "holder_mismatch")
            launch = live["launch_identity"]
            require(
                launch.get("new_process") is True and launch["pid"] == live["chrome_pid"]
                and repr(launch["incarnation"]) == live["chrome_incarnation"]
                and (not self.launch or launch == self.launch)
                and (not self.holder or all(live.get(k) == v for k, v in self.holder.items())),
                "holder_mismatch",
            )
            self.launch = launch
            self.holder = {key: live[key] for key in ("boot", "pid", "start", "runtime")}
        if self.holder:
            runtime = self._runtime(self.holder)
            asyncio.run(holders.retire_settled(runtime, expected=self.holder))
            require(holders.holder_live(runtime) is None, "holder_survived")

    def _stop_browser(self):
        from jevdual import browser_driver as driver

        pid = driver.chrome_pid()  # checks executable, uid, port, exact profile and uniqueness
        launch = self.launch
        if pid is not None:
            require(launch and launch.get("new_process") is True and pid == launch["pid"], "browser_mismatch")
            process = psutil.Process(pid)
            require(process.create_time() == launch["incarnation"] and driver.chrome_pid() == pid,
                    "browser_replaced")
            # psutil checks PID reuse again at signal time. Never signal a process group.
            process.terminate()
            try:
                process.wait(timeout=10)
            except psutil.TimeoutExpired:
                require(
                    self._intact() and driver.chrome_pid() == pid
                    and driver._incarnation(pid) == launch["incarnation"],
                    "browser_replaced",
                )
                process.kill()
                process.wait(timeout=5)
        elif launch and launch.get("new_process") is True:
            # No profile match could also mean that the process list was incomplete.
            with contextlib.suppress(psutil.NoSuchProcess):
                process = psutil.Process(launch["pid"])
                require(
                    process.create_time() != launch["incarnation"] or process.status() == psutil.STATUS_ZOMBIE,
                    "browser_survived",
                )
        require(driver.chrome_pid() is None, "browser_survived")

    def _reservations(self, registry):
        status = registry.status()
        rows = [r for r in status["reservations"]
                if r["state"] == "active" and r["owner"] == str(self.session)]
        requests = [r for r in status["requests"] if r["owner"] == str(self.session)]
        require(not requests and len(rows) <= 1, "uncertain_ownership")
        return rows

    def _release(self):
        from jevdual.coordination import Coordinator, app_resource, desktop_id
        from jevdual.surface_inspect import load_session

        registry = Coordinator()
        for row in self._reservations(registry):
            if not self.token:
                # The CLI response was lost. Recover the exact token from this launch only.
                state = load_session(self.session)
                require(
                    state.browser_launch == self.launch and state.browser_target["port"] == self.port
                    and state.browser_target["profile"] == str(self.profile),
                    "reservation_mismatch",
                )
                self.token = state.coordination_token
            require(
                row["desktop"] == desktop_id()
                and set(row["resources"]) == {"desktop", app_resource("Google Chrome")}
                and row["token"] == self.token,
                "reservation_mismatch",
            )
            registry.revoke(row["token"])
        require(not self._reservations(registry), "reservation_survived")

    def cleanup(self, status: dict):
        # Keep trying independent exits even when one fails. An uncertain owner retains private bytes.
        for name, operation in (("holder", self._stop_holder), ("browser", self._stop_browser),
                                ("reservation", self._release)):
            try:
                if self.started:
                    if name == "holder":
                        require(os.path.samestat(self.directories[self.scratch], self.scratch.lstat()),
                                "path_replaced")
                    if name == "browser":
                        require(self._intact(), "path_replaced")
                    operation()
                status[name] = True
            except Exception:  # noqa: BLE001 - report which resource needs operator inspection
                status[name] = False
        status["scratch"] = False
        if status["holder"] and status["browser"] and self._intact():
            shutil.rmtree(self.scratch)
            status["scratch"] = True
        require(all(status.values()), "cleanup_incomplete")


@contextlib.contextmanager
def owned_browser(root: Path, status: dict):
    """Configure the parent recorder before it imports browser_driver's module-level binding."""
    require(not os.environ.get("FOOTWORK_CUSTODY_GRANT"), "inherited_custody")
    port = _port()
    scratch = Path(tempfile.mkdtemp(prefix="fw-take-", dir="/tmp")).resolve()
    browser = Browser(root, scratch, port)
    keys = ("FOOTWORK_CHROME_PROFILE", "FOOTWORK_CHROME_PORT", "FOOTWORK_CHROME_EXECUTABLE")
    previous = {name: os.environ.get(name) for name in keys}
    try:
        for name in keys[:2]:
            os.environ[name] = browser.env[name]
        os.environ.pop(keys[2], None)
        save(root / "runtime.json", {"scratch": str(scratch)})
        yield browser
    finally:
        try:
            browser.cleanup(status)
        finally:
            for name, value in previous.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value
