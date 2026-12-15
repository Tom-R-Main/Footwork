"""Operator-only setup in a fresh Chrome profile, then a one-use workspace handoff.

No driver, tab discovery, screenshot or page observation runs at setup. The
operator consents to inspect one origin after sign-in. Pin the selected document,
and check that pin on both sides of every holder request. A failed check burns
the grant, even if the page later looks the same.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import dataclasses
import fcntl
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .browser_holder import _read_private, _write_private
from .coordination import CoordinationError
from .effectors.base import BrowserRefusal, BrowserReply
from .effectors.cdp.transport import CdpConnection


class PrivateRefusal(CoordinationError):
    """A safe diagnostic. No address, page title, driver text or browser exception."""

    code = "private_browser_refused"

    def __init__(self, message: str = "private workspace unavailable or changed, access withheld"):
        super().__init__(message)


class _ExecutableUnavailable(PrivateRefusal):
    pass


def _root() -> Path:
    return Path(tempfile.gettempdir()) / f"fw-private-{os.getuid()}"


def _directory(key: str) -> Path:
    from .browser_session_holder import _private_socket_dir

    if not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{32}", key):
        raise PrivateRefusal("invalid private browser ID")
    root = _root()
    directory = root / key
    if not directory.is_dir():
        raise PrivateRefusal()
    _private_socket_dir(root)
    _private_socket_dir(directory)
    return directory


def _read(key: str) -> dict:
    try:
        return _read_private(_directory(key) / "grant.json")
    except Exception:  # noqa: BLE001 - never forward driver or browser diagnostics.
        raise PrivateRefusal() from None


def _change(key: str, allowed: tuple[str, ...], state: str, **extra: Any) -> dict:
    """Compare and transition under a separate lock. Never resurrect a revoked grant."""
    directory = _directory(key)
    fd = os.open(directory / "lock", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        row = _read(key)
        if row["state"] not in allowed:
            raise PrivateRefusal("private browser is not in the required handoff state")
        row.update(state=state, **extra)
        _write_private(directory / "grant.json", row)
        return row


def revoke(key: str) -> dict:
    return _change(key, ("setup", "granted", "bound", "revoked"), "revoked")


def _process(key: str, row: dict):
    import psutil

    from .browser_driver import chrome_executable

    process = psutil.Process(row["pid"])
    with process.oneshot():
        flags = {f"--user-data-dir={_directory(key) / 'profile'}", f"--remote-debugging-port={row['port']}",
                 "--remote-debugging-address=127.0.0.1", "--incognito"}
        args = process.cmdline()
        if process.create_time() != row["incarnation"] or process.uids().real != os.getuid():
            raise PrivateRefusal("private browser process identity changed")
        if str(Path(process.exe()).resolve()) != chrome_executable():
            raise _ExecutableUnavailable("private browser executable changed")
        if not flags.issubset(args) or any(arg.startswith("--type=") for arg in args):
            raise PrivateRefusal("private browser launch flags unavailable or changed")
    return process


def _verified_process(key: str, row: dict):
    # During startup macOS sometimes reports a code-signing clone. Never
    # accept the clone. Require the configured executable on a fresh read
    # before granting or cleanup. An active grant ends on the first mismatch.
    for _ in range(10 if row["state"] in {"setup", "revoked"} else 0):
        try:
            return _process(key, row)
        except _ExecutableUnavailable:
            time.sleep(.05)
    return _process(key, row)


def open_private(*, recording_stopped: bool, headless: bool = False) -> str:
    """Launch only a blank browser. Headless is for the isolated integration fixture."""
    from . import browser_driver as browser
    from .browser_session_holder import _private_socket_dir
    from .coordination import checkpoint

    if recording_stopped is not True:
        raise PrivateRefusal("stop recording before private setup and confirm --recording-stopped")
    key = secrets.token_hex(16)
    _private_socket_dir(_root())
    directory = _root() / key
    directory.mkdir(mode=0o700)
    profile = directory / "profile"
    profile.mkdir(mode=0o700)
    # CUA discovers an explicit loopback debugging port from the Chrome root.
    # Check the actual endpoint's process at grant, never trust the port alone.
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    args = browser._chrome_args(page_accessibility=True, ozone_x11=browser._ozone_x11_enabled())
    args = [arg for arg in args if not arg.startswith(("--user-data-dir=", "--remote-debugging-port="))]
    args.extend([f"--user-data-dir={profile}", f"--remote-debugging-port={port}", "--incognito"])
    if headless:
        args.append("--headless=new")
    checkpoint()
    process = subprocess.Popen([*args, "about:blank"], start_new_session=True, stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=browser._chrome_env(profile))
    try:
        row = {"state": "setup", "pid": process.pid, "incarnation": browser._incarnation(process.pid), "port": port}
        deadline = time.monotonic() + 12
        while process.poll() is None and time.monotonic() < deadline:
            try:
                _process(key, row)
            except (OSError, PrivateRefusal):
                time.sleep(.05)
                continue
            _write_private(directory / "grant.json", row)
            return key
        raise PrivateRefusal("isolated Chrome did not start")
    except BaseException:
        browser._stop_launch(process)
        raise


def _origin(url: str, *, origin_only: bool = False) -> str:
    parsed = urlsplit(url)
    host = parsed.hostname
    if (not host or parsed.username is not None or parsed.password is not None
            or parsed.query or parsed.fragment or (origin_only and parsed.path not in ("", "/"))
            or (parsed.scheme != "https" and not (parsed.scheme == "http" and host in {"127.0.0.1", "::1"}))):
        raise PrivateRefusal("use one HTTPS origin or a numeric loopback HTTP origin, without credentials or parameters")
    host = f"[{host}]" if ":" in host else host
    port = parsed.port
    if port == (443 if parsed.scheme == "https" else 80):
        port = None
    return f"{parsed.scheme}://{host}" + (f":{port}" if port is not None else "")


# Isolated-world boolean inspection only. No titles, labels, values or HTML.
_ALLOWED = r"""function(origin) {
  if (location.origin !== origin || document.visibilityState !== "visible" ||
      document.readyState !== "complete" || location.search || location.hash) return null;
  const roots = [document];
  for (const root of roots) {
    if (root.querySelector('iframe,frame,object,embed,input[type=password i],' +
        '[autocomplete~="current-password" i],[autocomplete~="new-password" i],' +
        '[autocomplete~="username" i],[autocomplete~="one-time-code" i]')) return null;
    for (const el of root.querySelectorAll("*")) if (el.shadowRoot) roots.push(el.shadowRoot);
  }
  return document.documentElement;
}"""


async def _inspect(key: str, row: dict, origin: str) -> tuple[dict, str]:
    """Only called after explicit consent. Inspect one page, never choose among peers."""
    from .filmed_scroll import _endpoint

    await asyncio.to_thread(_verified_process, key, row)
    endpoint = await asyncio.to_thread(_endpoint, row["port"])
    conn = await CdpConnection.open(endpoint, timeout=2)
    try:
        info = await conn.send("SystemInfo.getProcessInfo", timeout=2)
        if [p["id"] for p in info["processInfo"] if p["type"] == "browser"] != [row["pid"]]:
            raise PrivateRefusal()
        targets = await conn.send("Target.getTargets", timeout=2)
        pages = [t for t in targets["targetInfos"] if t["type"] == "page"]
        if len(pages) != 1:
            raise PrivateRefusal("leave only the intended workspace tab open before granting access")
        page = pages[0]
        if (_origin(page["url"]) != origin or not page.get("browserContextId")
                or (row.get("pin") and page["targetId"] != row["pin"]["target"])):
            raise PrivateRefusal()
        attached = await conn.send("Target.attachToTarget", {"targetId": page["targetId"], "flatten": True}, timeout=2)

        async def send(method, args=None):
            return await conn.send(method, args, session_id=attached["sessionId"], timeout=2)

        tree = (await send("Page.getFrameTree"))["frameTree"]
        frame = tree["frame"]
        if (tree.get("childFrames") or not frame.get("loaderId") or frame["url"] != page["url"]
                or frame.get("securityOrigin") != origin):
            raise PrivateRefusal()
        world = await send("Page.createIsolatedWorld", {"frameId": frame["id"], "worldName": "footwork-consent"})
        checked = await send("Runtime.callFunctionOn", {
            "executionContextId": world["executionContextId"], "functionDeclaration": _ALLOWED,
            "arguments": [{"value": origin}],
        })
        obj = checked["result"].get("objectId")
        if not obj or checked.get("exceptionDetails"):
            raise PrivateRefusal("workspace must be visible and free of sign-in controls and embedded frames")
        root = (await send("DOM.describeNode", {"objectId": obj}))["node"]["backendNodeId"]
        if type(root) is not int or root <= 0:
            raise PrivateRefusal()
        pin = {"private_grant": key, "pid": row["pid"], "port": row["port"], "incarnation": row["incarnation"],
               "target": page["targetId"], "context": page["browserContextId"], "frame": frame["id"],
               "loader": frame["loaderId"], "document_root": root, "origin": origin}
        return pin, frame["url"]
    finally:
        await conn.close()


async def grant(key: str, origin: str, *, approved: bool) -> None:
    if approved is not True:
        raise PrivateRefusal("explicit --approve-workspace consent is required")
    row = _read(key)
    if row["state"] != "setup":
        raise PrivateRefusal("only a fresh setup can receive consent")
    try:
        pin, _ = await _inspect(key, row, _origin(origin, origin_only=True))
    except PrivateRefusal:
        raise
    except Exception:  # noqa: BLE001 - never forward driver or browser diagnostics.
        raise PrivateRefusal() from None
    _change(key, ("setup",), "granted", pin=pin)


async def resolve(pid: int, *, expected: dict, url: str | None = None) -> tuple[dict, str]:
    """Checks before observation or input never rebind by URL or silently refresh a grant."""
    key = expected["private_grant"]
    try:
        row = _read(key)
        if row["state"] not in {"granted", "bound"}:
            raise PrivateRefusal()
        if row["pid"] != pid or row["pin"] != expected:
            raise PrivateRefusal()
        pin, actual = await _inspect(key, row, expected["origin"])
        if pin != expected or (url is not None and actual != url) or _read(key) != row:
            raise PrivateRefusal()
        return pin, actual
    except Exception:  # noqa: BLE001 - never forward driver or browser diagnostics.
        with contextlib.suppress(Exception):
            revoke(key)
        raise PrivateRefusal() from None


def validate_start(args: Any) -> None:
    """Called before replacing a session. No network, tab inspection or driver construction."""
    from .browser_session_holder import enabled

    key = getattr(args, "private_grant", None)
    if key is None:
        return
    if (not getattr(args, "browser", False) or getattr(args, "url", None) or getattr(args, "authority", None)
            or not enabled()):
        raise ValueError("a private grant requires --browser and the session holder, with no URL or authority")
    try:
        if _read(key)["state"] != "granted":
            raise PrivateRefusal()
    except PrivateRefusal:
        raise ValueError("a fresh, explicitly approved private browser grant is required") from None


def holder_environment(key: str) -> dict[str, str]:
    row = _read(key)
    if row["state"] != "granted":
        raise PrivateRefusal()
    return {"FOOTWORK_CHROME_PROFILE": str(_directory(key) / "profile"), "FOOTWORK_CHROME_PORT": str(row["port"])}


async def bind_holder(key: str, wrap: Any):
    """Attach only to the existing private root. Never launch, recover or navigate."""
    from . import browser_driver as browser
    from .effectors import browser_operations
    from .effectors.cua import list_windows_input

    row = _change(key, ("granted",), "bound")
    pid, pin = row["pid"], row["pin"]
    driver = None
    try:
        _, url = await resolve(pid, expected=pin)
        if browser.chrome_pid() != pid:
            raise PrivateRefusal()
        driver = browser.configured_driver(pid)
        wins = await driver.list_windows(list_windows_input(pid=pid, on_screen_only=True))
        if len(wins.windows) != 1 or wins.windows[0].pid != pid:
            raise PrivateRefusal()
        operations = wrap(browser_operations(driver, session=browser.SESSION_LABEL))
        bridge = browser.BrowserBridge(driver, pid, wins.windows[0].window_id, operations=operations)
        bridge.target_pin = pin
        await resolve(pid, expected=pin, url=url)
        bound = await bridge.attach(expect_url=url)
        if len(bound.get("tabs", [])) != 1:
            raise PrivateRefusal()
        await resolve(pid, expected=pin, url=url)
        return driver, bridge
    except BaseException:
        revoke(key)
        if driver is not None:
            with contextlib.suppress(Exception):
                await driver.shutdown()
        raise


def refusal(*, uncertain: bool = False, denied: bool = False) -> BrowserReply:
    message = "action unavailable in the private workspace" if denied else "private workspace access ended"
    return BrowserReply("refused", message, True, refusal=BrowserRefusal(
        "private_browser_action_denied" if denied else "private_browser_revoked", message,
        {"delivery": "unknown" if uncertain else "not_sent", "retryable": False}),
        dispatched=None if uncertain else False)


def withdraw(key: str) -> bool:
    """Revoke admission first. Close only the same private root, never a recycled PID."""
    import psutil

    row = revoke(key)
    try:
        process = _verified_process(key, row)
        process.terminate()
        process.wait(timeout=4)
    except psutil.NoSuchProcess:
        pass
    except (psutil.Error, OSError, PrivateRefusal):
        return False
    # Only the fresh profile under this private ID is ours. Leave the small
    # revoked record in place so stale attempts remain unambiguously closed.
    profile = _directory(key) / "profile"
    if profile.is_dir() and not profile.is_symlink():
        with contextlib.suppress(OSError):
            shutil.rmtree(profile)
    return True


def add_parser(sub: Any) -> None:
    parser = sub.add_parser("private-browser", help="operator-only setup and workspace handoff in isolated Chrome")
    parser.set_defaults(fn=command)
    commands = parser.add_subparsers(dest="private_action", required=True)
    begin = commands.add_parser("open", help="open a fresh, blank, unobserved private Chrome window")
    begin.add_argument("--recording-stopped", action="store_true", required=True)
    for name in ("grant", "status", "withdraw"):
        action = commands.add_parser(name)
        action.add_argument("private_id", metavar="ID")
        if name == "grant":
            action.add_argument("--origin", required=True)
            action.add_argument("--approve-workspace", action="store_true", required=True)


async def command(args: argparse.Namespace) -> int:
    from .coordination import Coordinator, activated, app_resource
    from .session import _record_cli_data, _record_cli_error

    try:
        action = args.private_action
        key = getattr(args, "private_id", "")
        if action == "open":
            async with Coordinator().claim("private setup", ["desktop", app_resource("Google Chrome")]) as claim:
                with activated(claim):
                    key = await asyncio.to_thread(open_private, recording_stopped=args.recording_stopped)
        elif action == "grant":
            await grant(key, args.origin, approved=args.approve_workspace)
        elif action == "withdraw":
            closed = await asyncio.to_thread(withdraw, key)
        row = _read(key)
        out = {"id": key, "state": row["state"]}
        if action == "withdraw":
            out["browser_closed"] = closed
        if action == "open":
            out["next"] = "Keep recording off. Sign in manually and leave only the intended workspace tab open."
        elif action == "grant":
            out["next"] = "Use footwork start with --browser and --private-grant ID to begin workspace access."
        _record_cli_data(out, clear_output=True)
        print(json.dumps(out))
        return 0
    except Exception as exc:  # noqa: BLE001 - expose only our safe refusals.
        message = str(exc) if isinstance(exc, PrivateRefusal) else "private browser command unavailable"
        _record_cli_error(PrivateRefusal.code, message)
        print(message)
        return 2


class PrivateGuard:
    """Inside the holder's serial lock, couple ephemeral CUA handles to the granted tab."""

    def __init__(self, identity: dict):
        self.pin = identity["private_pin"]
        self.pid = identity["chrome_pid"]
        self.window = identity["window_id"]
        self.handles: tuple[str, str] | None = None
        self.ended = False

    def end(self, *, uncertain: bool = False) -> BrowserReply:
        self.handles = None
        self.ended = True
        with contextlib.suppress(Exception):
            revoke(self.pin["private_grant"])
        return refusal(uncertain=uncertain)

    async def before(self, method: str, args: dict, *, claim: Any, clients: Any) -> BrowserReply | None:
        from .browser_session_holder import SENDING

        if self.ended:
            return refusal()
        if method in {"navigate", "inspect_surface"} or (method in SENDING and (not claim or clients is None)):
            return refusal(denied=True)
        if method in ("prepare", "bind"):
            if args["pid"] != self.pid or args["window_id"] != self.window:
                return self.end()
        elif method == "filmed_wheel":
            if not self.handles or args.get("pin") != self.pin:
                return self.end()
        elif (not self.handles or (args.get("target_id"), args.get("tab_id")) != self.handles
              or (method == "scroll" and args.get("page_target_id") != self.pin["target"])):
            return self.end()
        try:
            if _read(self.pin["private_grant"])["state"] != "bound":
                return self.end()
            await resolve(self.pid, expected=self.pin)
        except PrivateRefusal:
            return self.end()
        return None

    async def after(self, method: str, reply: BrowserReply) -> BrowserReply:
        from .browser_session_holder import SENDING

        uncertain = method in SENDING and reply.dispatched is not False
        try:
            _, url = await resolve(self.pid, expected=self.pin)
            if reply.refused:
                return reply if method == "filmed_wheel" else self.end(uncertain=uncertain)
            payload = reply.payload
            if method == "bind":
                tab, = payload["tabs"]
                if tab["url"] != url or not tab.get("tab_id") or not payload.get("target_id"):
                    raise PrivateRefusal()
                self.handles = (payload["target_id"], tab["tab_id"])
                payload = {"target_id": self.handles[0], "tabs": [
                    {"tab_id": self.handles[1], "url": url, "active": True}]}
            elif method == "snapshot":
                if payload["page"]["url"] != url:
                    raise PrivateRefusal()
                for item in payload.get("refs", ()):
                    states = item.get("states") or {}
                    if (item.get("role") == "password" or item.get("input_type") == "password"
                            or states.get("protected") or states.get("password")):
                        raise PrivateRefusal()
                payload = {k: payload[k] for k in ("page", "refs", "content_refs", "snapshot") if k in payload}
                payload["page"] = {"url": url, "title": payload["page"].get("title", "")}
            elif method == "locate":
                payload = {"locate": payload.get("locate")}
            elif method == "prepare":
                payload = {}
            else:
                return reply
            return dataclasses.replace(reply, text="", payload=payload, evidence=(), hint=None,
                                       next_call=None, escalation=None)
        except (PrivateRefusal, KeyError, AttributeError, TypeError, ValueError):
            stopped = self.end(uncertain=uncertain)
            if method == "filmed_wheel" and "wheel_timeline" in reply.payload:
                # This is the holder's own numeric event ledger. Keep partial
                # delivery evidence even when the grant ends between deltas.
                return dataclasses.replace(stopped, payload={"wheel_timeline": reply.payload["wheel_timeline"]})
            return stopped
