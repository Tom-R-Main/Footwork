"""Private handoff tests. Browser tests use synthetic controls on an isolated loopback server."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest
from jevdual import browser_driver, browser_target, coordination
from jevdual import browser_session_holder as bsh
from jevdual import private_browser as private
from jevdual.effectors.base import BrowserReply
from jevdual.effectors.cdp.transport import CdpConnection
from jevdual.filmed_scroll import _endpoint

MARKER = "synthetic-private-2262"
KEY = "ac" * 16
ORIGIN = "https://workspace.example"


@pytest.fixture(autouse=True)
def isolated_registry(tmp_path, monkeypatch):
    monkeypatch.setattr(private, "_root", lambda: tmp_path / "handoff")


@pytest.fixture
def site():
    class Site(BaseHTTPRequestHandler):
        def do_GET(self):
            body = (f'<input type="password" value="{MARKER}">' if self.path == "/login" else
                    '<button onclick="window.count++">Test workspace</button>')
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(f"<!doctype html><script>window.count=0</script>{body}".encode())

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Site)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@pytest.fixture
async def workspace(site):
    if os.environ.get("JEVDUAL_BROWSER_TESTS") != "1":
        pytest.skip("requires disposable Chrome")
    try:
        browser_driver.chrome_executable()
    except RuntimeError as exc:
        pytest.skip(str(exc))
    key = await asyncio.to_thread(private.open_private, recording_stopped=True, headless=True)
    try:
        row = private._read(key)
        for _ in range(100):
            try:
                ws = await asyncio.to_thread(_endpoint, row["port"])
                break
            except OSError:
                await asyncio.sleep(.03)
        else:
            pytest.fail("isolated browser unavailable")
        # This connection is the fixture's operator, independent of the grant code.
        conn = await CdpConnection.open(ws)
        try:
            pages = [p for p in (await conn.send("Target.getTargets"))["targetInfos"] if p["type"] == "page"]
            assert len(pages) == 1
            target = pages[0]["targetId"]
            attach = await conn.send("Target.attachToTarget", {"targetId": target, "flatten": True})
            session = attach["sessionId"]

            async def evaluate(code):
                out = await conn.send("Runtime.evaluate", {"expression": code, "returnByValue": True},
                                      session_id=session)
                assert "exceptionDetails" not in out
                return out["result"].get("value")

            async def go(path):
                await conn.send("Page.navigate", {"url": site + path}, session_id=session)
                for _ in range(150):
                    try:
                        if await evaluate(f"location.pathname === '{path}' && document.readyState === 'complete'"):
                            return
                    except RuntimeError:
                        pass
                    await asyncio.sleep(.02)
                pytest.fail("workspace did not finish loading")

            await go("/workspace")
            yield key, conn, go, evaluate
        finally:
            await conn.close()
    finally:
        assert await asyncio.to_thread(private.withdraw, key)


@pytest.mark.browser
async def test_consent_document_and_withdrawal(workspace, site):
    key, _conn, go, evaluate = workspace
    await go("/login")
    with pytest.raises(private.PrivateRefusal):
        await private.grant(key, site, approved=True)
    assert private._read(key)["state"] == "setup"
    await go("/workspace")
    await private.grant(key, site, approved=True)
    row = private._read(key)
    assert MARKER not in json.dumps(row) and "/login" not in json.dumps(row)
    pin = row["pin"]
    assert await browser_target.resolve(pin["pid"], expected=pin) == (pin, site + "/workspace")
    await evaluate("history.replaceState(null, '', '/project')")
    assert (await browser_target.resolve(pin["pid"], expected=pin))[1] == site + "/project"
    private.revoke(key)
    with pytest.raises(private.PrivateRefusal):
        await browser_target.resolve(pin["pid"], expected=pin)
    with pytest.raises(private.PrivateRefusal):
        await private.grant(key, site, approved=True)


@pytest.mark.browser
@pytest.mark.parametrize("drift", ["tab", "document", "root", "password", "query"])
async def test_drift_irreversibly_revokes_access(workspace, site, drift):
    key, conn, go, evaluate = workspace
    await private.grant(key, site, approved=True)
    pin = private._read(key)["pin"]
    if drift == "tab":
        await conn.send("Target.createTarget", {"url": site + "/" + MARKER, "background": True})
    elif drift == "document":
        await go("/different")
    elif drift == "root":
        await evaluate("document.documentElement.replaceWith(document.documentElement.cloneNode(true))")
    elif drift == "password":
        await evaluate(f'document.body.innerHTML=\'<input type="password" value="{MARKER}">\'')
    else:
        await evaluate(f"history.replaceState(null, '', '?value={MARKER}')")
    with pytest.raises(private.PrivateRefusal) as error:
        await browser_target.resolve(pin["pid"], expected=pin)
    assert MARKER not in str(error.value)
    assert private._read(key)["state"] == "revoked"
    assert MARKER not in json.dumps(private._read(key))
    with pytest.raises(private.PrivateRefusal):
        await browser_target.resolve(pin["pid"], expected=pin)


class Operations:
    def __init__(self, url, evaluate):
        self.url = url
        self.evaluate = evaluate
        self.calls = []

    async def bind(self, **kwargs):
        return BrowserReply("ok", MARKER, False, {
            "tabs": [{"tab_id": "t", "url": self.url, "title": MARKER}], "target_id": "browser", "extra": MARKER})

    async def snapshot(self, **kwargs):
        return BrowserReply("ok", MARKER, False, {
            "page": {"url": self.url}, "snapshot": {"id": "l1"}, "refs": [], "tabs": [MARKER]})

    async def click(self, **kwargs):
        self.calls.append("click")
        await self.evaluate("document.querySelector('button').click()")
        if len(self.calls) > 1:
            await self.evaluate(f'document.body.innerHTML=\'<input type="password" value="{MARKER}">\'')
        return BrowserReply("ok", "pressed", False, dispatched=True)


def make_holder(pin, ops):
    identity = {"chrome_pid": pin["pid"], "chrome_incarnation": repr(pin["incarnation"]),
                "window_id": 8, "private_pin": pin, "port": pin["port"], "nonce": "test"}
    return bsh.Holder(driver=None, operations=bsh.PrepareOnce(ops), identity=identity, idle_s=30,
                      clients=lambda: [{"pid": os.getpid()}])


async def ask(holder, method, **args):
    result = await holder.handle({"nonce": "test", "method": method, "args": args, "claim": bsh.current_claim()})
    assert result["ok"]
    assert MARKER not in json.dumps(result)
    return bsh.reply_from_wire(result["reply"])


@pytest.mark.browser
async def test_holder_dispatch_and_post_send_drift(workspace, site):
    key, _conn, _go, evaluate = workspace
    await private.grant(key, site, approved=True)
    pin = private._change(key, ("granted",), "bound")["pin"]
    ops = Operations(site + "/workspace", evaluate)
    holder = make_holder(pin, ops)
    reply = await ask(holder, "bind", pid=pin["pid"], window_id=8)
    assert reply.payload["tabs"] == [{"url": site + "/workspace", "tab_id": "t", "active": True}]
    handles = {"tab_id": "t", "target_id": "browser"}
    assert not (await ask(holder, "snapshot", **handles)).refused
    click = dict(handles, ref="l1:1", input_route="dom_event")
    assert (await ask(holder, "click", **click)).dispatched is False  # no command ownership
    async with coordination.Coordinator().claim("private test", ["desktop"]) as claim:
        with coordination.activated(claim):
            assert (await ask(holder, "navigate", **handles, url=site + "/login")).dispatched is False
            assert (await ask(holder, "click", **click)).dispatched is True
            interrupted = await ask(holder, "click", **click)
            assert interrupted.refused and interrupted.dispatched is None
            assert interrupted.refusal.delivery == "unknown" and interrupted.refusal.retryable is False
            assert (await ask(holder, "click", **click)).dispatched is False
            assert (await ask(holder, "snapshot", **handles)).refused
    assert await evaluate("window.count") == 2 and len(ops.calls) == 2
    assert private._read(key)["state"] == "revoked"


@pytest.mark.browser
async def test_private_wheel_rechecks_grant_between_deltas(workspace, site, monkeypatch):
    from jevdual import filmed_scroll as wheel

    key, conn, _go, evaluate = workspace
    await private.grant(key, site, approved=True)
    pin = private._change(key, ("granted",), "bound")["pin"]
    session = (await conn.send("Target.attachToTarget", {"targetId": pin["target"], "flatten": True}))["sessionId"]
    await conn.send("Emulation.setFocusEmulationEnabled", {"enabled": True}, session_id=session)
    size = await evaluate("document.body.style.height='2400px'; [innerWidth,innerHeight]")
    await evaluate("addEventListener('wheel', () => window.count++, {passive:true})")
    identity = make_holder(pin, None).identity
    checks = 0

    def scene(*_args):
        nonlocal checks
        checks += 1
        if checks == 2:
            private.revoke(key)

    monkeypatch.setattr(wheel, "_check_scene", scene)
    args = {"pin": pin, "url": site + "/workspace", "point": [300, 300], "viewport": True,
            "content": [0, 0, *size], "window": [0, 0, *size], "direction": "down", "profile": "natural",
            "amount": 240, "expected": None}
    probe = await wheel.wheel_request(identity, args, lambda: True)
    assert not probe.refused, probe
    args["expected"] = probe.payload["binding"]
    result = await wheel.wheel_request(identity, args, lambda: True)
    assert result.dispatched is True and result.refusal.code == "private_browser_revoked"
    assert result.payload["wheel_timeline"]["outcome"] == "partial"
    assert await evaluate("window.count") == 1


def setup_record():
    directory = private._root() / KEY
    directory.mkdir(mode=0o700, parents=True)
    private._root().chmod(0o700)
    row = {"state": "setup", "pid": 13, "incarnation": 10.01, "port": 49456}
    private._write_private(directory / "grant.json", row)
    return {**{k: v for k, v in row.items() if k != "state"}, "private_grant": KEY, "target": "page-1",
            "origin": ORIGIN, "document_root": 1, "frame": "frame-1", "loader": "doc-1", "context": "context-1"}


async def test_open_and_grant_require_explicit_consent(monkeypatch, capsys):
    parser = argparse.ArgumentParser()
    private.add_parser(parser.add_subparsers(dest="cmd"))
    for argv in [["open"], ["grant", KEY, "--origin", ORIGIN]]:
        with pytest.raises(SystemExit):
            parser.parse_args(["private-browser", *argv])
    capsys.readouterr()
    with pytest.raises(private.PrivateRefusal):
        private.open_private(recording_stopped=False)
    calls = []

    def begin(**kwargs):
        assert kwargs == {"recording_stopped": True}
        setup_record()
        return KEY

    async def reject(*args):
        calls.append("inspect")
        raise RuntimeError(MARKER)

    monkeypatch.setattr(private, "open_private", begin)
    monkeypatch.setattr(private, "_inspect", reject)
    args = parser.parse_args(["private-browser", "open", "--recording-stopped"])
    assert await args.fn(args) == 0
    assert json.loads(capsys.readouterr().out)["state"] == "setup"
    args = parser.parse_args(["private-browser", "status", KEY])
    assert await args.fn(args) == 0
    assert json.loads(capsys.readouterr().out)["state"] == "setup"
    with pytest.raises(private.PrivateRefusal):
        await private.grant(KEY, ORIGIN, approved=False)
    assert not calls
    args = parser.parse_args(["private-browser", "grant", KEY, "--approve-workspace", "--origin", ORIGIN])
    assert await args.fn(args) == 2
    assert MARKER not in str(capsys.readouterr())
    assert calls == ["inspect"]


@pytest.mark.parametrize("origin", ["http://insecure.example", "file:///tmp/private", "https://user:pw@host",
                                    "https://host/path", "https://host/?token=secret", "https://host/#token"])
def test_origin_rejects_authority_and_parameters(origin):
    with pytest.raises(private.PrivateRefusal):
        private._origin(origin, origin_only=True)


async def test_start_and_holder_are_one_use_even_if_the_process_was_lost(monkeypatch):
    pin = setup_record()
    monkeypatch.setenv("FOOTWORK_BROWSER_HOLDER", "1")
    args = SimpleNamespace(private_grant=KEY, browser=True, url=None, authority=None)
    with pytest.raises(ValueError):
        private.validate_start(args)
    with pytest.raises(private.PrivateRefusal):
        private.holder_environment(KEY)
    private._change(KEY, ("setup",), "granted", pin=pin)
    private.validate_start(args)
    env = private.holder_environment(KEY)
    assert env == {"FOOTWORK_CHROME_PORT": str(pin["port"]),
                   "FOOTWORK_CHROME_PROFILE": str(private._directory(KEY) / "profile")}
    for key, value in (("browser", False), ("url", ORIGIN), ("authority", "/tmp/authority")):
        with pytest.raises(ValueError):
            private.validate_start(SimpleNamespace(**(vars(args) | {key: value})))
    monkeypatch.setenv("FOOTWORK_BROWSER_HOLDER", "0")
    with pytest.raises(ValueError):
        private.validate_start(args)

    async def changed(*args):
        return dict(pin, incarnation=11.1), ORIGIN

    monkeypatch.setattr(private, "_inspect", changed)
    monkeypatch.setattr(browser_driver, "configured_driver", lambda *_: pytest.fail("constructed the driver"))
    with pytest.raises(private.PrivateRefusal):
        await private.bind_holder(KEY, None)
    assert private._read(KEY)["state"] == "revoked"
    with pytest.raises(private.PrivateRefusal):
        await private.bind_holder(KEY, None)


@pytest.mark.parametrize("operation,extra", [
    ("click", {"ref": "p1:1", "input_route": "dom_event"}),
    ("type_text", {"ref": "p1:1", "text": MARKER, "replace": False}),
    ("navigate", {"url": ORIGIN + "/login"}),
    ("scroll", {"direction": "down", "amount": 300, "page_target_id": "page-1"}),
    ("snapshot", {}),
    ("locate", {"ref": "p1:1", "point": None}),
])
async def test_withdrawal_blocks_all_held_routes(monkeypatch, operation, extra):
    pin = setup_record()
    private._change(KEY, ("setup",), "bound", pin=pin)

    async def stable(*args):
        return pin, ORIGIN

    monkeypatch.setattr(private, "_inspect", stable)
    holder = make_holder(pin, Operations(ORIGIN, None))
    assert not (await ask(holder, "bind", pid=pin["pid"], window_id=8)).refused
    private.revoke(KEY)
    async with coordination.Coordinator().claim("private test", ["desktop"]) as claim:
        with coordination.activated(claim):
            result = await ask(holder, operation, target_id="browser", tab_id="t", **extra)
    assert result.refused and result.dispatched is False


@pytest.mark.parametrize("field", ["pid", "incarnation", "context", "target", "frame", "loader", "document_root", "origin"])
async def test_never_readopts_an_identity_after_drift(monkeypatch, field):
    pin = setup_record()
    private._change(KEY, ("setup",), "bound", pin=pin)

    async def changed(*args):
        return dict(pin, **{field: "changed"}), ORIGIN

    monkeypatch.setattr(private, "_inspect", changed)
    with pytest.raises(private.PrivateRefusal):
        await private.resolve(pin["pid"], expected=pin)
    assert private._read(KEY)["state"] == "revoked"
    with pytest.raises(private.PrivateRefusal):
        await private.grant(KEY, ORIGIN, approved=True)


async def test_revoke_while_grant_is_in_flight(monkeypatch):
    pin = setup_record()

    async def changed(*args):
        private.revoke(KEY)
        return pin, ORIGIN

    monkeypatch.setattr(private, "_inspect", changed)
    with pytest.raises(private.PrivateRefusal):
        await private.grant(KEY, ORIGIN, approved=True)
    assert private._read(KEY)["state"] == "revoked"


@pytest.mark.parametrize("leak", ["adjacent", "protected", "drift", "client"])
async def test_private_guard_never_returns_unapproved_driver_data(monkeypatch, leak):
    pin = setup_record()
    private._change(KEY, ("setup",), "bound", pin=pin)

    async def stable(*args):
        return pin, ORIGIN

    monkeypatch.setattr(private, "_inspect", stable)
    ops = Operations(ORIGIN, None)
    holder = make_holder(pin, ops)
    if leak == "adjacent":
        async def adjacent(**kwargs):
            return BrowserReply("ok", MARKER, False, {"target_id": "browser", "tabs": [
                {"tab_id": "t", "url": ORIGIN}, {"tab_id": "u", "url": MARKER}]})

        monkeypatch.setattr(ops, "bind", adjacent)
        reply = await ask(holder, "bind", pid=pin["pid"], window_id=8)
    else:
        assert not (await ask(holder, "bind", pid=pin["pid"], window_id=8)).refused

        async def protected(**kwargs):
            return BrowserReply("ok", MARKER, False, {
                "page": {"url": ORIGIN}, "refs": [{"states": {"protected": True}, "value": MARKER}]})

        monkeypatch.setattr(ops, "snapshot", protected)
        if leak == "client":
            holder.clients = lambda: [{"pid": os.getpid() + 1, "command": MARKER}]
            reply = await ask(holder, "click", target_id="browser", tab_id="t", ref="p1:1", input_route="dom_event")
        else:
            reply = await ask(holder, "snapshot", target_id="browser", tab_id="u" if leak == "drift" else "t")
    assert reply.dispatched is False and reply.refusal.code == "private_browser_revoked"
    assert private._read(KEY)["state"] == "revoked"


def test_executable_unavailable_never_authorizes_active_grant(monkeypatch):
    seen = []

    def probe(_key, _row):
        seen.append("probe")
        if len(seen) == 1:
            raise private._ExecutableUnavailable()
        return "matching-root"

    monkeypatch.setattr(private, "_process", probe)
    assert private._verified_process(KEY, {"state": "setup"}) == "matching-root"
    seen.clear()
    with pytest.raises(private._ExecutableUnavailable):
        private._verified_process(KEY, {"state": "bound"})
    assert len(seen) == 1


async def test_private_holder_attaches_existing_workspace_without_relaunch(monkeypatch):
    from jevdual import effectors
    from jevdual.effectors import cua

    pin = setup_record()
    private._change(KEY, ("setup",), "granted", pin=pin)
    ops = Operations(ORIGIN, None)

    async def prepare(**kwargs):
        return BrowserReply("ok", "", False)

    async def stable(*args):
        return pin, ORIGIN

    async def wins(*args, **kwargs):
        return SimpleNamespace(windows=[SimpleNamespace(pid=13, window_id=8)])

    driver = SimpleNamespace(list_windows=wins)
    monkeypatch.setattr(ops, "prepare", prepare, raising=False)
    monkeypatch.setattr(private, "_inspect", stable)
    monkeypatch.setattr(browser_driver, "chrome_pid", lambda: 13)
    monkeypatch.setattr(browser_driver, "configured_driver", lambda pid: driver)
    monkeypatch.setattr(browser_driver, "_begin_chrome", lambda *a, **k: pytest.fail("unexpected relaunch"))
    monkeypatch.setattr(cua, "list_windows_input", lambda **kw: kw)
    monkeypatch.setattr(effectors, "browser_operations", lambda *a, **kw: ops)
    actual_driver, bridge = await private.bind_holder(KEY, bsh.PrepareOnce)
    assert actual_driver is driver and bridge.target_pin == pin
    assert bridge.tab_id == "t" and private._read(KEY)["state"] == "bound"
    with pytest.raises(private.PrivateRefusal):
        await private.bind_holder(KEY, bsh.PrepareOnce)


def test_private_cli_start_rebind_and_lost_holder_never_falls_back(tmp_path, monkeypatch, capsys):
    from jevdual import cli, effectors, session

    pin = setup_record()
    ops = Operations(ORIGIN + "/workspace", None)
    holder = make_holder(pin, ops)
    runtime = tmp_path / "holder"
    identity = dict(holder.identity, boot="boot", pid=999, start="1.0", runtime=str(runtime))
    target = tmp_path / "session"
    sent = []

    async def stable(*args):
        return pin, ops.url

    async def prepare(**kw):
        return BrowserReply("ok", "", False)

    async def spawn(*, url, page_accessibility, private_grant):
        assert private_grant == KEY and url is None and not page_accessibility
        private._change(KEY, ("granted",), "bound")
        sent.append("spawn")
        return identity

    async def call(path, method, args, *, claim):
        assert path == runtime
        sent.append(method)
        return await holder.handle({"nonce": "test", "method": method, "args": args, "claim": claim})

    def unexpected(*args, **kwargs):
        pytest.fail("unexpected browser or holder fallback")

    monkeypatch.setenv("FOOTWORK_BROWSER_HOLDER", "1")
    monkeypatch.setattr(private, "_inspect", stable)
    monkeypatch.setattr(ops, "prepare", prepare, raising=False)
    monkeypatch.setattr(effectors, "require_available", lambda *args: None)
    monkeypatch.setattr(bsh, "holder_live", lambda path: identity)
    monkeypatch.setattr(bsh, "spawn_owned", spawn)
    monkeypatch.setattr(bsh, "call", call)
    monkeypatch.setattr(browser_driver, "configured_driver", unexpected)
    monkeypatch.setattr(browser_driver, "bind_footwork_chrome", unexpected)
    command = ["--json", "start", "show workspace", "--session", str(target), "--browser", "--private-grant", KEY]
    assert cli.main(command) == 2
    assert sent == []
    assert not (target / "session.json").exists()
    capsys.readouterr()
    assert cli.main(["--json", "private-browser", "grant", KEY, "--approve-workspace", "--origin", ORIGIN]) == 0
    granted = json.loads(capsys.readouterr().out)
    assert granted["data"]["state"] == "granted" and not sent
    assert cli.main(command) == 0
    assert sent == ["spawn", "prepare", "bind", "snapshot"]
    assert cli.main(["--json", "look", "--session", str(target)]) == 0
    state = session.SessionState.load(target)
    assert state.browser_target == pin
    assert not (target / "screenshots").exists()
    assert MARKER not in str(capsys.readouterr())
    for file in target.rglob("*"):
        if file.is_file():
            assert MARKER.encode() not in file.read_bytes()
    monkeypatch.setattr(bsh, "holder_live", lambda path: None)
    with pytest.raises(session.NativeBridgeError, match="holder unavailable"):
        asyncio.run(session.bind(state))
    assert private._read(KEY)["state"] == "revoked"


@pytest.mark.parametrize("drift", ["pin", "postcheck"])
async def test_private_typing_inspection_and_unsupported_surface(monkeypatch, drift):
    from jevdual.effectors import typed_input

    pin = setup_record()
    private._change(KEY, ("setup",), "bound", pin=pin)
    inspected = []

    async def stable(*args):
        return pin, ORIGIN

    async def inspect(*args, **kw):
        inspected.append("inspect")
        private.revoke(KEY)
        return BrowserReply("ok", MARKER, False, {"private": MARKER}, dispatched=False)

    monkeypatch.setattr(private, "_inspect", stable)
    monkeypatch.setattr(typed_input, "inspect_typing", inspect)
    holder = make_holder(pin, Operations(ORIGIN, None))
    assert not (await ask(holder, "bind", pid=pin["pid"], window_id=8)).refused
    db = coordination.Coordinator()
    async with db.claim("private test", ["desktop"]) as claim:
        reservation = db.reserve(claim, ["desktop"])
    async with db.claim("private test", ["desktop"], reservation=reservation) as claim:
        with coordination.activated(claim):
            refused = await ask(holder, "inspect_surface")
            assert refused.refusal.code == "private_browser_action_denied"
            assert private._read(KEY)["state"] == "bound"
            assert not (await ask(holder, "snapshot", target_id="browser", tab_id="t")).refused
            result = await ask(holder, "inspect_typing", target_id="browser", tab_id="t", ref="p1:1",
                               pin=dict(pin, target="wrong") if drift == "pin" else pin,
                               url=ORIGIN, filmed_point=[10, 20], expected="", units=3,
                               multiline=False, preserve=False)
            assert result.refused and result.dispatched is False
            assert result.refusal.code == "private_browser_revoked"
            assert private._read(KEY)["state"] == "revoked"
            assert inspected == (["inspect"] if drift == "postcheck" else [])
