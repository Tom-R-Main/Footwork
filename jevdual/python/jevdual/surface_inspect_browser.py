"""The only route from inspection to CDP runs inside the recorded browser holder."""

from __future__ import annotations

import asyncio
import re
import socket
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import quote, urlsplit

from . import browser_session_holder as bsh
from . import browser_target, coordination
from .effectors.base import BrowserRefusal, BrowserReply
from .effectors.cdp.transport import CdpConnection
from .surface_inspect import Refused, load_session, positive, require, validate, window_resource

_COLLECT = Path(__file__).with_name("surface_inspect_dom.js").read_text(encoding="utf-8")
_HOLDER_KEYS = ("boot", "pid", "start", "runtime")


def _check_record(state, identity) -> None:
    record = state.browser_holder
    require(
        record and identity and all(record.get(k) and record[k] == identity.get(k) for k in _HOLDER_KEYS),
        "browser_holder_unavailable",
    )
    require(
        state.mode == "browser"
        and identity.get("chrome_pid") == state.pid
        and identity.get("window_id") == state.window_id,
        "browser_pin_changed",
    )


async def browser_tree(state) -> dict:
    require(state.browser_holder, "browser_holder_unavailable")
    runtime = bsh.recorded_runtime(state.browser_holder, state.path)
    _check_record(state, bsh.holder_live(runtime))
    # RemoteBrowserOperations holds ownership through cancellation and socket cleanup.
    reply = await bsh.RemoteBrowserOperations(runtime)._op("inspect_surface")
    if reply.refused:
        code = reply.refusal.code if reply.refusal else None
        if code in {"holder_request_invalid", "holder_nonce_mismatch", "holder_peer_mismatch"}:
            code = "browser_holder_unavailable"
        raise Refused(code or "browser_unavailable")
    _check_record(state, bsh.holder_live(runtime))
    require(reply.status == "ok" and reply.dispatched is False and set(reply.payload) == {"tree"})
    return validate(reply.payload["tree"])


def _owned_session(holder, claim):
    """A live command for this exact window must also hold its session lock.

    The normal ownership checkpoint verifies liveness. Verify membership as well
    before opening the session path, since this RPC takes no target arguments.
    """
    error = "ownership_revoked"
    require(
        not holder.stopping.is_set() and isinstance(claim, dict) and set(claim) == bsh.CLAIM_FIELDS, error
    )
    require(
        all(isinstance(v, str) for v in claim.values()) and claim["desktop"] == coordination.desktop_id(),
        error,
    )
    owner = claim["owner"]
    require(owner and Path(owner).is_absolute() and bsh.ownership_refusal(claim) is None, error)
    requests = coordination.Coordinator().status()["requests"]
    active = [
        r
        for r in requests
        if r["state"] == "active" and r["owner"] == owner and r["desktop"] == claim["desktop"]
    ]
    command = next((r for r in active if r["token"] == claim["token"]), None)
    require(command and command["reservation"] == claim["reservation"], error)
    require(
        any(
            "session/" + quote(owner, safe="") in r["resources"] and r["pid"] == command["pid"]
            for r in active
        ),
        error,
    )
    state = load_session(Path(owner))
    require(
        state.coordination_token == claim["reservation"] and window_resource(state) in command["resources"],
        error,
    )
    _check_record(state, holder.identity)
    return state


async def _pin(holder, state) -> None:
    """Correlate the saved page ID and exact URL with the original native window."""
    from . import browser_driver

    error = "browser_pin_changed"
    pin = state.browser_target
    url = urlsplit(state.last_url)
    require(
        url.scheme in {"http", "https"}
        and url.hostname
        and url.username is None
        and url.password is None
        and len(state.last_url) <= 16384,
        error,
    )
    require(
        isinstance(pin, dict)
        and pin.get("pid") == state.pid
        and positive(pin.get("port"), 65535)
        and pin["port"] == holder.identity.get("port") == browser_driver.PORT
        and pin.get("profile") == str(browser_driver.PROFILE_DIR.resolve())
        and repr(pin.get("incarnation")) == holder.identity.get("chrome_incarnation")
        and isinstance(pin.get("target"), str)
        and re.fullmatch("[0-9A-Fa-f]{32}", pin["target"]),
        error,
    )
    try:
        await browser_target.resolve(state.pid, expected=pin, url=state.last_url)
        binding = await holder.operations.bind(pid=state.pid, window_id=state.window_id)
        tabs = binding.payload.get("tabs")
        require(
            binding.status == "ok"
            and not binding.is_error
            and isinstance(tabs, (list, tuple))
            and sum(t.get("url") == state.last_url for t in tabs) == 1,
            error,
        )
    except Exception as exc:
        raise Refused(error) from exc


async def _document(connection, target: str, url: str) -> str:
    result = await connection.send("Page.getFrameTree", timeout=2)
    frame = result["frameTree"]["frame"]
    require(
        frame.get("id") == target
        and frame.get("loaderId")
        and frame.get("url", "") + frame.get("urlFragment", "") == url,
        "browser_pin_changed",
    )
    return frame["loaderId"]


def _verify_endpoint(pin, client_address) -> None:
    """The server half of this exact TCP connection must belong to the pinned Chrome root."""
    import psutil

    try:
        process = psutil.Process(pin["pid"])
        require(
            process.create_time() == pin["incarnation"]
            and any(
                conn.laddr == ("127.0.0.1", pin["port"])
                and conn.raddr == client_address
                and conn.status == psutil.CONN_ESTABLISHED
                for conn in process.net_connections(kind="tcp4")
            )
            and process.is_running(),
            "browser_pin_changed",
        )
    except (psutil.Error, OSError) as exc:
        raise Refused("browser_pin_changed") from exc


@asynccontextmanager
async def verified_page(pin, url, check):
    """Connect to the validated page only. No endpoint URL from a catalogue or caller."""
    from websockets.asyncio.client import connect

    port, target = pin["port"], pin["target"]
    # A preconnected socket prevents redirect handling from choosing a different endpoint.
    raw = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    raw.setblocking(False)
    try:
        await asyncio.get_running_loop().sock_connect(raw, ("127.0.0.1", port))
        client_address = raw.getsockname()
        ws = await connect(
            f"ws://127.0.0.1:{port}/devtools/page/{target}",
            sock=raw,
            open_timeout=2,
            proxy=None,
            compression=None,
            ping_interval=None,
            max_size=1_048_576,
        )
    except BaseException:
        raw.close()
        raise
    connection = CdpConnection(ws)
    try:
        await asyncio.to_thread(_verify_endpoint, pin, client_address)
        loader = await _document(connection, target, url)
        world = await connection.send(
            "Page.createIsolatedWorld",
            {
                "frameId": target,
                "worldName": "footwork-inspect-surface",
            },
            timeout=2,
        )
        context = world.get("executionContextId")
        require(positive(context), "browser_unavailable")
        check()
        yield connection, context, loader
        check()
        require(loader == await _document(connection, target, url), "browser_pin_changed")
    finally:
        await connection.close()


async def _read_page(pin, url, check) -> dict:
    async with verified_page(pin, url, check) as (connection, context, _):
        result = await connection.send(
            "Runtime.callFunctionOn",
            {
                "executionContextId": context,
                "functionDeclaration": _COLLECT,
                "arguments": [{"value": url}],
                "returnByValue": True,
                "awaitPromise": False,
            },
            timeout=2,
        )
        require(not result.get("exceptionDetails"), "browser_unavailable")
        tree = result["result"].get("value")
        require(tree is not None, "browser_pin_changed")
        return validate(tree)


async def _inspect(holder, claim) -> dict:
    state = _owned_session(holder, claim)

    def check():
        require(_owned_session(holder, claim) == state, "session_changed")

    async def boundary():
        require(holder.clients is not None, "browser_second_client")
        refusal = bsh.second_client_refusal(await asyncio.to_thread(holder.clients))
        require(refusal is None, "browser_second_client")
        check()
        await _pin(holder, state)
        check()

    await boundary()
    tree = await _read_page(state.browser_target, state.last_url, check)
    await boundary()
    return tree


async def inspect_held(holder: bsh.Holder, claim: dict | None) -> BrowserReply:
    """Called only under Holder.lock. No free-form arguments or fallback to a new driver."""
    try:
        async with asyncio.timeout(12):
            tree = await _inspect(holder, claim)
    except Refused as exc:
        code = exc.code
    except TimeoutError:
        code = "timeout"
    except Exception:  # noqa: BLE001 - do not put driver errors on the wire
        code = "browser_unavailable"
    else:
        return BrowserReply("ok", "", False, {"tree": tree}, dispatched=False)
    return BrowserReply("refused", "", True, refusal=BrowserRefusal(code, "", {}), dispatched=False)
