"""Exercise the real holder wire and a disposable, loopback-only development browser."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from urllib.parse import urlsplit

import psutil
import pytest
from jevdual import browser_driver, browser_target, coordination, session
from jevdual import browser_session_holder as bsh
from jevdual import surface_inspect as surface
from jevdual import surface_inspect_browser as bridge
from jevdual.effectors.base import BrowserReply
from jevdual.effectors.cdp import launch
from jevdual.effectors.cdp.transport import CdpConnection

URL = "http://127.0.0.1:8123/fixture?PRIVATE"
TREE = {"nodes": [{"role": "button", "bounds": [5, 6, 7, 8], "parent": -1}], "gaps": []}


async def inspect(state, capsys, *extra, code=0):
    parser = argparse.ArgumentParser()
    surface.add_parser(parser.add_subparsers(dest="cmd", required=True))
    args = parser.parse_args(["inspect-surface", "--session", str(state.path), *extra])
    assert args.fn is surface.cmd_inspect_surface
    result = await session.run_command(args)
    output = capsys.readouterr()
    assert "PRIVATE" not in output.out + output.err
    record = json.loads(output.out)
    assert result == code, record
    assert record["read_only"] and record["dispatched"] is False
    return record


class BoundWindow:
    def __init__(self, state):
        self.state = state
        self.url = state.last_url
        self.binds = 0
        self.clients = [{"pid": os.getpid()}]

    async def bind(self, *, pid, window_id):
        assert (pid, window_id) == (self.state.pid, self.state.window_id)
        self.binds += 1
        return BrowserReply("ok", "", False, {"tabs": [{"url": self.url, "tab_id": str(self.binds)}]})

    async def shutdown(self):
        pass


@contextlib.asynccontextmanager
async def held(state):
    window = BoundWindow(state)
    runtime = state.path / "holder"
    task = asyncio.create_task(
        bsh.serve(
            runtime,
            driver=window,
            operations=bsh.PrepareOnce(window),
            binding={
                "chrome_pid": state.pid,
                "window_id": state.window_id,
                "port": state.browser_target["port"],
                "chrome_incarnation": repr(state.browser_target["incarnation"]),
            },
            idle_s=60,
            install_signals=False,
            chrome_alive=lambda: True,
            clients=lambda: window.clients,
        )
    )
    try:
        async with asyncio.timeout(4):
            while not (identity := bsh.holder_live(runtime)):
                if task.done():
                    await task
                await asyncio.sleep(0.01)
        state.browser_holder = {k: identity[k] for k in ("pid", "boot", "start", "runtime")}
        state.save()
        yield window
    finally:
        if bsh.holder_live(runtime):
            await bsh.call(runtime, "stop")
        await asyncio.wait_for(task, 5)


@pytest.fixture
def bound(tmp_path, monkeypatch):
    pin = {
        "pid": 77,
        "incarnation": 3.0,
        "profile": str(browser_driver.PROFILE_DIR.resolve()),
        "port": browser_driver.PORT,
        "target": "A" * 32,
    }
    state = session.SessionState(
        str(tmp_path.resolve()),
        "Google Chrome (footwork)",
        77,
        88,
        "PRIVATE",
        last_url=URL,
        browser_target=dict(pin),
        mode="browser",
    )
    pages = [{"id": pin["target"], "url": URL}]
    monkeypatch.setattr(
        browser_target, "_catalog", lambda pid: ({k: v for k, v in pin.items() if k != "target"}, list(pages))
    )
    calls = []

    async def read(page, url, check):
        check()
        calls.append((page, url))
        return TREE

    monkeypatch.setattr(bridge, "_read_page", read)
    return state, pages, calls


async def test_held_inspection_is_read_only_and_requires_real_session_and_window_ownership(bound, capsys):
    state, _, calls = bound
    async with held(state) as window:
        metadata = state.path / "session.json"
        original = metadata.read_bytes()
        record = await inspect(state, capsys)
        assert record["targets"][0]["path"] == "document/button[1]"
        assert window.binds == 2 and calls == [(state.browser_target, URL)]
        assert metadata.read_bytes() == original and not (state.path / "session.jsonl").exists()
        runtime = state.path / "holder"
        for args in ({"script": "PRIVATE"}, {"port": 9999}, {"target": state.browser_target["target"]}):
            result = await bsh.call(runtime, "inspect_surface", args)
            assert result["code"] == "holder_request_invalid"
        result = await bsh.call(runtime, "inspect_surface")
        assert result["reply"]["refusal"]["code"] == "ownership_revoked"
        async with coordination.Coordinator().claim(
            str(state.path), [surface.window_resource(state)]
        ) as claim:
            with coordination.activated(claim):
                result = await bsh.call(runtime, "inspect_surface", claim=bsh.current_claim())
                assert result["reply"]["refusal"]["code"] == "ownership_revoked"
        assert len(calls) == 1


@pytest.mark.parametrize(
    "what",
    [
        "page",
        "url",
        "duplicate",
        "window",
        "port",
        "profile",
        "incarnation",
        "holder",
        "foreign_client",
        "missing_scan",
        "secret",
        "missing_pin",
    ],
)
async def test_no_rebinding_or_fallback_on_unproven_scope(bound, capsys, what):
    state, pages, calls = bound
    async with held(state) as window:
        if what == "page":
            pages[0]["id"] = "B" * 32
        elif what == "url":
            pages[0]["url"] += "new"
        elif what == "duplicate":
            pages.append({"id": "B" * 32, "url": URL})
        elif what == "window":
            window.url = "http://127.0.0.1/different"
        elif what == "holder":
            state.browser_holder["start"] = "stale"
        elif what == "foreign_client":
            window.clients.append({"pid": -1, "command": "PRIVATE"})
        elif what == "missing_scan":
            window.clients = None
        elif what == "secret":
            state.secret_names = ["PRIVATE"]
        elif what == "missing_pin":
            state.browser_target = {}
        else:
            state.browser_target[what] = "wrong"
        state.save()
        result = await inspect(state, capsys, code=4)
        assert "targets" not in result and not calls


@pytest.mark.parametrize(
    "change", ["session", "page", "window", "ownership", "client", "extra_key", "exception"]
)
async def test_discard_response_on_drift_or_untrusted_output(bound, monkeypatch, capsys, change):
    state, pages, calls = bound
    async with held(state) as window:

        async def read(pin, url, check):
            calls.append(url)
            if change == "session":
                state.last_snapshot = "new"
                state.save()
            elif change == "page":
                pages.clear()
            elif change == "window":
                window.url += "new"
            elif change == "ownership":
                registry = coordination.Coordinator()
                request = next(
                    row
                    for row in registry.status()["requests"]
                    if surface.window_resource(state) in row["resources"]
                )
                registry.revoke(request["token"])
            elif change == "client":
                window.clients = []
            elif change == "extra_key":
                return {**TREE, "value": "PRIVATE"}
            else:
                raise RuntimeError("PRIVATE")
            return TREE

        monkeypatch.setattr(bridge, "_read_page", read)
        result = await inspect(state, capsys, code=4)
        assert len(calls) == 1 and "targets" not in result


def test_only_the_server_half_on_the_exact_owned_socket_qualifies(monkeypatch):
    pin = {"pid": 77, "incarnation": 3.0, "port": 9999}
    server, client = ("127.0.0.1", 9999), ("127.0.0.1", 45678)
    sockets = []
    proc = SimpleNamespace(
        create_time=lambda: 3.0, is_running=lambda: True, net_connections=lambda kind: sockets
    )
    monkeypatch.setattr(psutil, "Process", lambda pid: proc)
    for laddr, raddr in [(client, server), (server, ("127.0.0.1", 45679)), (server, ())]:
        sockets.append(SimpleNamespace(laddr=laddr, raddr=raddr, status=psutil.CONN_ESTABLISHED))
        with pytest.raises(surface.Refused):
            bridge._verify_endpoint(pin, client)
    sockets.append(SimpleNamespace(laddr=server, raddr=client, status=psutil.CONN_ESTABLISHED))
    bridge._verify_endpoint(pin, client)
    proc.is_running = lambda: False
    with pytest.raises(surface.Refused):
        bridge._verify_endpoint(pin, client)


_HTML = b"""<!doctype html><meta charset=utf-8><title>PRIVATE</title>
<style>body{margin:0} iframe{width:160px;height:90px} #clip{height:40px;overflow:auto}
[role=row]{height:20px} dialog{position:fixed;left:600px;top:100px}</style>
<div id=clip role=grid>
<div role=row aria-rowindex=17 id=recycle><button>PRIVATE</button></div>
<div role=row aria-rowindex=18><button>PRIVATE</button></div>
<div role=row aria-rowindex=19><button>PRIVATE</button></div>
</div>
<iframe src=/same></iframe>
<iframe src=FOREIGN></iframe>
<iframe sandbox srcdoc="<input type=radio>"></iframe>
<iframe srcdoc="<button>PRIVATE</button>"></iframe>
<div id=host><button aria-label=PRIVATE>PRIVATE</button></div><div id=closed></div>
<table><tr><td><button>PRIVATE</button></td></tr></table>
<div role=menu id=popup><div role=menuitem aria-disabled=true>PRIVATE</div></div>
<dialog open><button>PRIVATE</button></dialog>
<div data-private><input type=checkbox></div><input type=password value=PRIVATE>
<div style="visibility:hidden"><input type=radio></div>
<div style="opacity:0"><input type=radio></div>
<div style="position:absolute;top:6000px"><input type=radio></div>
<script>
document.querySelector('#host').attachShadow({mode:'open'}).innerHTML =
  '<div role="toolbar"><slot></slot></div>';
document.querySelector('#closed').attachShadow({mode:'closed'}).innerHTML = '<input type=range>';
window.changes=0;
for (const event of ['click','scroll','focus','change','input','keydown'])
  addEventListener(event, () => ++window.changes, true);
Element.prototype.getBoundingClientRect = function() { ++window.changes; throw Error('PRIVATE'); };
new MutationObserver(() => ++window.changes).observe(document.body,{attributes:true, childList:true, subtree:true});
</script>"""
_SAME = b"""<!doctype html><div id=nest></div><script>
document.querySelector('#nest').attachShadow({mode:'open'}).innerHTML =
  '<div role="toolbar"><button>PRIVATE</button></div>';
</script>"""


@contextlib.contextmanager
def _server(content):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(_SAME if self.path == "/same" else content)

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=lambda: server.serve_forever(0.05), daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/fixture?PRIVATE"
        finally:
            server.shutdown()
            thread.join(timeout=2)


@pytest.fixture
def disposable(tmp_path, monkeypatch):
    if os.environ.get("JEVDUAL_BROWSER_TESTS") != "1":
        pytest.skip("set JEVDUAL_BROWSER_TESTS=1 for a disposable local headless browser")
    try:
        executable = browser_driver.chrome_executable()
    except RuntimeError as exc:
        pytest.skip(str(exc))
    original = launch.chrome_args

    def local_only(*args, **kwargs):
        return [
            *original(*args, **kwargs)[:-1],
            "--no-proxy-server",
            "--disable-background-networking",
            "--disable-component-update",
            "--disable-sync",
            "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
            "about:blank",
        ]

    monkeypatch.setattr(launch, "chrome_args", local_only)
    chrome = launch.launch(executable, tmp_path / "profile")
    try:
        monkeypatch.setattr(browser_driver, "PROFILE_DIR", chrome.profile_dir)
        monkeypatch.setattr(browser_driver, "PORT", urlsplit(chrome.browser_url).port)
        # This launch uses port=0 + DevToolsActivePort. The ordinary holder's root matcher
        # expects a fixed port in argv. Substitute only that lookup, retaining incarnation checks.
        monkeypatch.setattr(browser_driver, "chrome_pid", lambda: chrome.pid if chrome.alive() else None)
        with (
            _server(b"<input type=checkbox>") as foreign,
            _server(_HTML.replace(b"FOREIGN", foreign.encode())) as url,
        ):
            yield chrome, url
    finally:
        launch.stop(chrome)


@pytest.mark.browser
async def test_disposable_chromium_real_observation_and_recycled_slots(
    disposable, tmp_path, capsys, monkeypatch
):
    chrome, url = disposable
    setup = await CdpConnection.open(chrome.browser_url)
    try:
        page = next(t for t in (await setup.send("Target.getTargets"))["targetInfos"] if t["type"] == "page")
        sid = (await setup.send("Target.attachToTarget", {"targetId": page["targetId"], "flatten": True}))[
            "sessionId"
        ]
        await setup.send("Page.enable", session_id=sid)
        loaded = setup.listen("Page.loadEventFired", session_id=sid)
        await setup.send("Page.navigate", {"url": url}, session_id=sid)
        await asyncio.wait_for(loaded.get(), 5)

        async def fixture(expression):
            reply = await setup.send(
                "Runtime.evaluate", {"expression": expression, "returnByValue": True}, session_id=sid
            )
            assert "exceptionDetails" not in reply
            return reply["result"].get("value")

        pin, _ = await browser_target.resolve(chrome.pid, url=url)
        wrong = {**pin, "pid": os.getpid(), "incarnation": psutil.Process().create_time()}
        with pytest.raises(surface.Refused) as exc:
            await bridge._read_page(wrong, url, lambda: None)
        assert exc.value.code == "browser_pin_changed"
        state = session.SessionState(
            str(tmp_path.resolve()),
            "Google Chrome (footwork)",
            chrome.pid,
            88,
            "fixture",
            last_url=url,
            browser_target=pin,
            mode="browser",
        )
        async with held(state):
            await fixture("window.changes=0")
            first = await inspect(state, capsys)
            paths = {n["path"] for n in first["targets"]}
            assert {
                "document/frame[1]/shadow[1]/toolbar[1]/button[1]",
                "document/frame[4]/button[1]",
                "document/shadow[1]/toolbar[1]/button[1]",
                "document/table[1]/row[1]/cell[1]/button[1]",
                "document/grid[1]/row[1@17]/button[1]",
                "document/grid[1]/row[2@18]/button[1]",
                "document/dialog[1]/button[1]",
                "document/menu[1]/menuitem[1]",
            } <= paths
            assert not ({"checkbox", "radio", "slider", "textbox"} & {n["role"] for n in first["targets"]})
            assert [t["row_index"] for t in first["targets"] if "row_index" in t] == [17, 18]
            assert [t["access"] for t in first["targets"] if t["role"] == "frame"] == [
                "same_origin",
                "opaque",
                "opaque",
                "same_origin",
            ]
            assert set(first["gaps"]) == {"opaque_frame", "private_subtree"}
            assert not first["truncated"]
            old = "document/grid[1]/row[1@17]"
            scoped = await inspect(state, capsys, "--within", old, "--role", "button")
            assert [t["path"] for t in scoped["targets"]] == [old + "/button[1]"]
            assert await fixture("[changes,scrollY,document.querySelector('#clip').scrollTop]") == [0, 0, 0]
            await fixture("""document.querySelector('#recycle').setAttribute('aria-rowindex', '71');
                          document.querySelector('#popup').remove(); document.querySelector('dialog').remove()""")
            assert (await inspect(state, capsys, "--within", old, code=4))["code"] == "scope_missing"
            second = await inspect(state, capsys)
            assert second["observation"] != first["observation"]
            assert not any(t.get("transient") for t in second["targets"])
            assert "document/grid[1]/row[1@71]/button[1]" in {t["path"] for t in second["targets"]}
            await fixture("document.body.innerHTML='<button>PRIVATE</button>'.repeat(500)")
            bounded = await inspect(state, capsys, "--limit", "2")
            assert bounded["truncated"] and len(bounded["targets"]) == 2
            assert {"result_limit", "node_limit"} <= set(bounded["gaps"])
            # Force a real, same-page-ID and same-URL navigation after collection.
            # The holder must discard what is now an obsolete document generation.
            original_send = CdpConnection.send
            methods = []

            async def reload_after_read(self, method, params=None, **kwargs):
                result = await original_send(self, method, params, **kwargs)
                if self is not setup:
                    methods.append(method)
                    if method == "Runtime.callFunctionOn":
                        assert params["functionDeclaration"] == bridge._COLLECT
                        assert params["arguments"] == [{"value": url}]
                        await setup.send("Page.reload", session_id=sid)
                        await asyncio.wait_for(loaded.get(), 5)
                return result

            monkeypatch.setattr(CdpConnection, "send", reload_after_read)
            stale = await inspect(state, capsys, code=4)
            assert stale["code"] == "browser_pin_changed" and "targets" not in stale
            assert methods == [
                "Page.getFrameTree",
                "Page.createIsolatedWorld",
                "Runtime.callFunctionOn",
                "Page.getFrameTree",
            ]
    finally:
        await setup.close()
