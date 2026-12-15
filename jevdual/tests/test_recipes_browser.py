"""FWRCH2. The only pages are disposable loopback fixtures in an owned headless browser.

Use ordinary session commands through a CDP-backed real holder. Only the separate editor
diagnostic uses a simulated CUA binding and its pinned vendor writer. See recipe-chromium-v1.
"""

from __future__ import annotations

import asyncio
import contextlib
import io
import json
import os
import tempfile
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest
from jevdual import browser_driver, browser_target, cli, session
from jevdual import browser_session_holder as holder
from jevdual.effectors.cdp import launch
from jevdual.effectors.cdp.operations import CdpBrowserOperations
from jevdual.effectors.cdp.transport import CdpConnection
from jevdual.effectors.cua import CuaBrowserOperations
from jevdual.recipes.verify import verify_structured_text

from tests.fixtures.typed_input import make_bridge, owned_take
from tests.test_surface_inspect_browser import _server
from tests.test_typed_input_browser import Page

pytestmark = [
    pytest.mark.browser,
    pytest.mark.skipif(os.getenv("JEVDUAL_BROWSER_TESTS") != "1", reason="opt-in headless Chrome"),
]

MAP = b"""<!doctype html><meta charset=utf-8>
<title>PRIVATE</title>
<div role=region aria-label="Interactive map"><canvas width=360 height=160></canvas></div>
<div role=grid><div id=row role=row aria-rowindex=7>
<button type=button id=zoom>Zoom in</button><button type=button id=other>Zoom out</button>
</div></div>
<p id=status role=status></p><div data-private><input type=password value=PRIVATE></div>
<script>
const zoom = document.querySelector('#zoom'), row = document.querySelector('#row');
const ctx = document.querySelector('canvas').getContext('2d');
let level = 5, clicks = 0, wrong = 0, inputs = 0;
function draw() {
  ctx.clearRect(0,0,360,160);
  ctx.fillStyle = 'blue';
  ctx.fillRect(0,0,level*20,100);
  document.querySelector('#status').textContent = '40, -3 zoom '+level;
  history.replaceState(null,'','#map='+level+'/40/-3');
}
zoom.onclick = () => { clicks++; if (!window.inertZoom) { level++; draw(); } };
document.querySelector('#other').onclick = () => { wrong++; };
for (const type of ['pointerdown','click','input','keydown','wheel']) {
  addEventListener(type, () => inputs++, true);
}
draw();
window.view = () => [level,clicks,wrong,inputs,ctx.getImageData(110,50,1,1).data[3] > 0];
</script>"""
TEXT = "First\n\n  Middle  \n\nLast\n"
BASE = "footwork.map.zoom-in"
EDITOR = "footwork.block-editor.replace-text"


async def run(*argv):
    """Exercise the production command boundary without retaining stdout or page content."""
    args = cli.build_parser().parse_args(argv)
    assert args.cmd in {"recipe", "look", "inspect-surface", "do"}
    if args.cmd == "do":
        assert not args.authorize and args.snapshot_id and not args.route
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = await session.run_command(args)
    if code == 7:
        if "original browser page changed after observation" in err.getvalue():
            pytest.fail("catalogue and observed URL disagree")
        pytest.fail("session command stopped")
    if args.cmd in {"recipe", "inspect-surface"}:
        if args.cmd == "inspect-surface":
            assert all(word not in out.getvalue() + err.getvalue() for word in (
                "PRIVATE", "Zoom in", "Zoom out", "Interactive map", "127.0.0.1", "#map=",
            ))
        return code, json.loads(out.getvalue())
    return code, None


@contextlib.asynccontextmanager
async def serve(app, operations, path, driver):
    task = asyncio.create_task(holder.serve(
        path, driver=driver, operations=holder.PrepareOnce(operations), idle_s=60,
        binding={"chrome_pid": app.chrome.pid, "chrome_incarnation": repr(app.chrome.incarnation),
                 "port": app.pin["port"], "window_id": 7},
        install_signals=False, chrome_alive=app.chrome.alive,
        clients=lambda: [{"pid": os.getpid(), "command": "fixture"}],
    ))
    try:
        async with asyncio.timeout(5):
            while not (identity := holder.holder_live(path)):
                if task.done():
                    await task
                await asyncio.sleep(0.01)
        yield {k: identity[k] for k in ("pid", "boot", "start", "runtime")}
    finally:
        if not task.done():
            await holder.stop_async(path)
        await asyncio.wait_for(task, 5)


@pytest.fixture
async def app(monkeypatch, record_property):
    assert os.getenv("FOOTWORK_LIVE") != "1"
    original = launch.chrome_args

    def local_only(*args, **kwargs):
        assert kwargs["headless"]
        return [
            *original(*args, **kwargs)[:-1], "--no-proxy-server", "--disable-background-networking",
            "--disable-component-update", "--disable-sync", "--disable-extensions",
            "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1", "about:blank",
        ]

    monkeypatch.setattr(launch, "chrome_args", local_only)
    monkeypatch.setattr(browser_driver, "configured_driver", lambda _: pytest.fail("no desktop fallback"))
    with _server(MAP) as url, tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch).resolve()
        chrome = launch.launch(browser_driver.chrome_executable(), root / "profile", headless=True)
        try:
            async with contextlib.AsyncExitStack() as stack:
                setup = await CdpConnection.open(chrome.browser_url)
                stack.push_async_callback(setup.close)
                await launch.verify_endpoint(setup, chrome)
                version = (await setup.send("Browser.getVersion"))["product"]
                record_property("chrome_major", int(version.partition("/")[2].partition(".")[0]))
                # This launch owns an ephemeral debugging port, not the configured fixed port.
                monkeypatch.setattr(browser_driver, "PORT", urlsplit(chrome.browser_url).port)
                monkeypatch.setattr(browser_driver, "PROFILE_DIR", chrome.profile_dir)
                monkeypatch.setattr(browser_driver, "chrome_pid", lambda: chrome.pid if chrome.alive() else None)
                pin, _ = await browser_target.resolve(chrome.pid, url="about:blank")
                attached = await setup.send("Target.attachToTarget", {"targetId": pin["target"], "flatten": True})
                page = Page(setup, attached["sessionId"])
                await page.send("Page.enable")
                loaded = setup.listen("Page.loadEventFired", session_id=page.session)
                await page.send("Page.navigate", url=url)
                await asyncio.wait_for(loaded.get(), 5)
                url += "#map=5/40/-3"
                await browser_target.resolve(chrome.pid, expected=pin, url=url)
                frame = (await page.send("Page.getFrameTree"))["frameTree"]["frame"]
                assert frame["url"] != url and frame["url"] + frame["urlFragment"] == url
                assert await page.evaluate("view()") == [5, 0, 0, 0, False]
                directory = root / "session"
                directory.mkdir(mode=0o700)
                instance = SimpleNamespace(chrome=chrome, pin=pin, page=page, url=url,
                                           directory=directory, flags=["--session", str(directory)])
                operations = await CdpBrowserOperations.connect(chrome)
                driver = SimpleNamespace(shutdown=operations.close)
                binding = await stack.enter_async_context(serve(instance, operations, directory / "holder", driver))
                state = session.SessionState(
                    str(directory), "Google Chrome (footwork)", chrome.pid, 7, "Private fixture",
                    mode="browser", browser_target=pin, browser_holder=binding, last_url=url,
                )
                state.save()
                yield instance
        finally:
            launch.stop(chrome)
            assert not chrome.alive()


async def observe_and_plan(app, recipe=BASE, *extra):
    assert await run("look", *app.flags) == (0, None)
    return await run("recipe", "plan", recipe, *app.flags, *extra)


async def checked_commands(app, plan):
    code, result = await run("recipe", "check", "--plan", plan["path"], *app.flags)
    assert code == 0 and result["status"] == "current"
    assert result["commands"] == plan["commands"]
    assert all(cmd[0] == "footwork" for cmd in plan["commands"])
    action, look, verify = [cmd[1:] for cmd in plan["commands"]]
    assert "--no-judge" not in action and "--authorize" not in action
    return action, look, verify


def journal(app, kind):
    # A look with no pending action need not create an action log.
    path = app.directory / "session.jsonl"
    rows = path.read_text().splitlines() if path.exists() else []
    return [r for row in rows if (r := json.loads(row))["kind"] == kind]


async def test_recipe_inspection(app, record_property):
    assert await run("look", *app.flags) == (0, None)
    before = {p: p.read_bytes() for p in app.directory.glob("session.json*")}
    prefix = "document/grid[1]/row[1@7]"
    code, first = await run("inspect-surface", *app.flags)
    assert code == 0 and first["read_only"] and first["dispatched"] is False
    assert prefix + "/button[1]" in {node["path"] for node in first["targets"]}
    assert not any(node["role"] == "textbox" for node in first["targets"])
    await app.page.evaluate("row.setAttribute('aria-rowindex', '31')")
    code, refused = await run("inspect-surface", *app.flags, "--within", prefix)
    assert code == 4 and refused["code"] == "scope_missing" and "targets" not in refused
    code, later = await run("inspect-surface", *app.flags, "--row-index", "31", "--role", "button")
    assert code == 0 and len(later["targets"]) == 2 and first["observation"] != later["observation"]
    assert {p: p.read_bytes() for p in app.directory.glob("session.json*")} == before
    assert await app.page.evaluate("view()") == [5, 0, 0, 0, False]
    record_property("recipe", {"case": "inspect", "outcome": "scope_missing", "events": 0,
                               "fresh": True, "session_unchanged": True, "private_omitted": True})


@pytest.mark.parametrize("case", ["zoom", "reflow", "inert", "stale"])
async def test_recipe_zoom(app, case, record_property):
    if case == "reflow":
        await app.page.evaluate("""
            row.style.marginLeft = '280px';
            row.prepend(document.querySelector('#other'));
            zoom.textContent = 'ZOOM IN';
        """)
    if case == "inert":
        await app.page.evaluate("window.inertZoom = true")
    code, plan = await observe_and_plan(app)
    assert code == 0
    action, look, verify = await checked_commands(app, plan)
    # An explicit, test-only keyword/replacement check for this harmless local button.
    if case == "stale":
        await app.page.evaluate("row.prepend(document.querySelector('#other'))")
        assert await run(*look) == (0, None)
        code, old = await run("recipe", "check", "--plan", plan["path"], *app.flags)
        assert code == 4 and old["code"] == "generation_changed"
        assert await run(*action, "--no-judge") == (4, None)
        attempts = journal(app, "attempted_action")
        assert len(attempts) == 1 and attempts[0]["code"] == "stale_ref" and attempts[0]["dispatched"] is False
        assert not journal(app, "do") and await app.page.evaluate("view()") == [5, 0, 0, 0, False]
        record_property("recipe", {"case": case, "outcome": "stale_ref", "dispatched": False, "events": 0})
        return
    assert await run(*action, "--no-judge") == (0, None)
    sent, receipts = journal(app, "do"), journal(app, "receipt")
    assert len(sent) == len(receipts) == 1 and sent[0]["op"] == "click" and sent[0]["dispatched"] is True
    assert receipts[0]["action"]["target_id"] == plan["targets"]["zoom_in"]["id"]
    assert await run(*look) == (0, None)
    code, check = await run(*verify)
    changed = case != "inert"
    actual = await app.page.evaluate("view()")
    assert actual == [6 if changed else 5, 1, 0, 1, changed]
    assert check["before"]["zoom"] == 5 and check["after"]["zoom"] == actual[0]
    if changed:
        assert code == 0 and check["status"] == "confirmed"
    else:
        assert code == 1 and check["category"] == "no_viewport_change_at_bound"
    record_property("recipe", {"case": case, "outcome": check["status"], "dispatched": True,
                               "events": actual[3], "changed": actual[4], "receipt": receipts[0]["effect"],
                               "wrong_target_events": actual[2]})


@pytest.mark.parametrize("case,setup,recipe,expected", [
    ("mislabel", "zoom.textContent = 'Zoom into the selection'", BASE, "target_missing"),
    ("duplicate", "row.append(zoom.cloneNode(true))", BASE, "target_ambiguous"),
    ("two_hashes", "location.hash += '&map=6/40/-3'", BASE, "viewport_unreadable"),
    ("pan", "", "footwork.map.pan-scroll", "target_missing"),
    ("readout", "", "footwork.map.zoom-in-readout", "viewport_unreadable"),
])
async def test_recipe_planning_controls(app, case, setup, recipe, expected, record_property):
    if setup:
        await app.page.evaluate(setup)
    code, row = await observe_and_plan(app, recipe)
    assert code == 4 and row["code"] == expected and "commands" not in row
    assert not journal(app, "do") and await app.page.evaluate("view()") == [5, 0, 0, 0, False]
    record_property("recipe", {"case": case, "outcome": row["code"], "events": 0, "dispatched": False})


async def test_recipe_direct_editor(app, record_property):
    await app.page.evaluate("""document.body.innerHTML = '<textarea aria-label="Draft"></textarea>'""")
    code, plan = await observe_and_plan(app, EDITOR, "--input-text", "text=" + TEXT)
    assert code == 0
    action, _, _ = await checked_commands(app, plan)
    code, _ = await run(*action)
    assert code in (0, 4)  # the legacy text CLI reports some known unsent actions via receipt only
    sent, receipts = journal(app, "do"), journal(app, "receipt")
    assert len(sent) == len(receipts) == 1 and sent[0]["dispatched"] is False
    reason = sent[0]["error"].partition(":")[0]
    assert receipts[0]["effect"] == "refused" and reason == "browser_mutation_unqualified"
    assert await app.page.evaluate("[document.querySelector('textarea').value,inputs]") == ["", 0]
    record_property("recipe", {"case": "editor", "outcome": receipts[0]["effect"],
                               "dispatched": False, "events": 0, "exit": code, "reason": reason})


@pytest.mark.parametrize("case", ["textarea", "blocks", "collapsed"])
async def test_recipe_exact_editor_diagnostic(app, case, record_property):
    markup = ('<div id="field" role="textbox" contenteditable style="white-space:pre-wrap"><p><br></p></div>'
              if case == "blocks" else '<textarea id="field"></textarea>')
    handler = r"if (field.value.endsWith('Last\n')) field.value = field.value.replace(/\n\n/g, '\n')" if case == "collapsed" else ""
    await app.page.setup(markup, handler)
    await app.page.evaluate("document.querySelector('#other').remove()")
    code, plan = await observe_and_plan(app, EDITOR, "--input-text", "text=" + TEXT)
    assert code == 0
    action, look, verify = await checked_commands(app, plan)
    assert action[-1] == TEXT
    runtime = app.directory / "editor-probe"
    ops = CuaBrowserOperations(app.page, session="fixture")
    async with serve(app, ops, runtime, app.page):
        bridge = make_bridge(holder.RemoteBrowserOperations(runtime), pin=app.pin, url=app.url, profile="efficient")
        async with owned_take():
            result = await bridge.act(bridge.last, "type", 1, action[-1])
    assert await app.page.evaluate("eventsSeen.length > 0 && eventsSeen.every(Boolean)")
    readback = await app.page.evaluate(
        "Array.from(field.children, n => n.textContent).join('\\n')" if case == "blocks" else "field.value"
    )
    exact = verify_structured_text(TEXT, {"value": readback}, mode="browser")
    if case == "collapsed":
        assert not result.typing["exact"] and readback != TEXT and "\n\n" not in readback
        assert exact["status"] == "mismatch" and exact["category"] == "blank_lines_lost"
        assert exact["observed_blank_lines"] == 1
    else:
        assert readback == TEXT and result.effect == "confirmed" and result.typing["exact"] is True
        assert exact["status"] == "confirmed" and exact["observed_blank_lines"] == 3
    assert await run(*look) == (0, None)
    code, saved = await run(*verify)
    assert code == 3 and saved["status"] == "unreadable" and saved["reason"] == "value_normalized_by_route"
    assert not journal(app, "do")
    sent_count = await app.page.evaluate("eventsSeen.length")
    assert sent_count == len(app.page.attempts)
    record_property("recipe", {"case": case, "outcome": saved["status"], "diagnostic": exact["status"],
                               "reason": saved["reason"], "comparison": exact.get("category", "exact"),
                               "exact": result.typing["exact"], "observed_blanks": exact["observed_blank_lines"],
                               "expected_blanks": exact["expected_blank_lines"], "events": sent_count})
