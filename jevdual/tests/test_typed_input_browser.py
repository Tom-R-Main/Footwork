"""Disposable headless Chrome. The CUA desktop binding, scene and pointer are simulated.

The holder socket, isolated reader, browser identities, editing operations, event handlers and
readback are real. The only fixture writer runs the pinned vendor's DOM_FILMED_INSERT verbatim on
the original object in an isolated world. No desktop event, account or external page is involved.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import tarfile
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest
from jevdual import browser_driver, browser_target
from jevdual import browser_session_holder as holder
from jevdual.effectors.cdp import launch
from jevdual.effectors.cdp.transport import CdpConnection
from jevdual.effectors.cua import CuaBrowserOperations
from jevdual.typed_input import plan_typing

from tests.fixtures.typed_input import POINT, located, make_bridge, owned_take

pytestmark = [
    pytest.mark.browser,
    pytest.mark.skipif(os.getenv("JEVDUAL_BROWSER_TESTS") != "1", reason="opt-in local headless Chrome"),
]


def _pinned_insert():
    archive = Path(__file__).parents[1] / "vendor/cua-driver/native-source.tar.gz"
    with tarfile.open(archive) as source:
        raw = source.extractfile("libs/cua-driver/rust/crates/cua-driver-core/src/browser/tools.rs").read()
    body = raw.decode().split('const DOM_FILMED_INSERT: &str = "', 1)[1].split('}";', 1)[0] + "}"
    return re.sub(r"\\\n\s*", "", body)


class Page:
    def __init__(self, cdp, session):
        self.cdp, self.session = cdp, session
        self.insert = _pinned_insert()
        self.attempts = []

    async def send(self, method, **args):
        return await self.cdp.send(method, args, session_id=self.session)

    async def evaluate(self, js):
        out = await self.send("Runtime.evaluate", expression=js, returnByValue=True)
        assert "exceptionDetails" not in out
        return out["result"].get("value")

    async def setup(self, markup, handler):
        await self.evaluate(f"""
            document.body.innerHTML = {json.dumps(markup + '<input id="other">')};
            window.field = document.getElementById("field");
            window.eventsSeen = [];
            field.style.cssText += ';position:absolute;left:10px;top:10px;width:200px;height:120px;box-sizing:border-box';
            field.focus();
            field.addEventListener('input', event => {{
                eventsSeen.push(event.isTrusted);
                {handler}
            }});
        """)
        assert await self.evaluate("document.activeElement === field")
        if not await self.evaluate("document.hasFocus()"):
            # This headless test has no focused desktop window. Never emulate focus in production.
            await self.send("Emulation.setFocusEmulationEnabled", enabled=True)
        assert await self.evaluate("document.hasFocus() && document.activeElement === field")
        frame = (await self.send("Page.getFrameTree"))["frameTree"]["frame"]["id"]
        world = (await self.send("Page.createIsolatedWorld", frameId=frame))["executionContextId"]
        el = await self.send("Runtime.evaluate", expression='document.getElementById("field")', contextId=world)
        self.object_id = el["result"]["objectId"]

    async def sibling_value(self):
        # The hostile-page control replaces every input getter in the main world.
        out = await self.send("Runtime.callFunctionOn", objectId=self.object_id, returnByValue=True,
                              functionDeclaration="function(){return document.getElementById('other').value}")
        return out["result"]["value"]

    async def call_tool(self, name, arguments):
        args = json.loads(arguments)
        assert (args["target_id"], args["tab_id"]) == ("cuatarget", "tab")
        if name == "get_browser_state":
            assert args["locate_ref"] in ("snap:1", getattr(self, "post_edit_ref", "snap:1"))
            check = await self.send("Runtime.callFunctionOn", objectId=self.object_id, returnByValue=True,
                                    functionDeclaration="function(){return this === document.activeElement}")
            point = POINT if "locate_point" in args else None
            data = dict(located(point, focused=check["result"]["value"]).payload, status="ok")
        else:
            assert name == "browser_type" and args["ref"] == "snap:1"
            assert args["mode"] == "insert_text" and args["replace"] is False
            assert args["filmed_point"] == {"x": POINT[0], "y": POINT[1]}
            self.attempts.append(args["text"])
            out = await self.send("Runtime.callFunctionOn", objectId=self.object_id, returnByValue=True,
                                  functionDeclaration=self.insert,
                                  arguments=[{"value": v} for v in (*POINT, args["text"])])
            assert out["result"]["value"]["inserted"] is True
            data = {"effect": "unverifiable", "route": "trusted_input",
                    "delivery": {"mode": "background", "delivered_count": len(args["text"])}}
        return SimpleNamespace(structured_json=json.dumps(data), text="", is_error=False)

    async def shutdown(self):
        pass


@pytest.fixture
async def page(monkeypatch, tmp_path):
    chrome = launch.launch(browser_driver.chrome_executable(), tmp_path / "fresh", headless=True)
    try:
        cdp = await CdpConnection.open(chrome.browser_url)
        try:
            await launch.verify_endpoint(cdp, chrome)
            port = urlsplit(chrome.browser_url).port
            # This launch owns an ephemeral --remote-debugging-port=0 instead of a fixed port.
            monkeypatch.setattr(browser_driver, "chrome_pid", lambda: chrome.pid if chrome.alive() else None)
            monkeypatch.setattr(browser_driver, "PORT", port)
            monkeypatch.setattr(browser_driver, "PROFILE_DIR", chrome.profile_dir)
            pin, url = await browser_target.resolve(chrome.pid, url="about:blank")
            attached = await cdp.send("Target.attachToTarget", {"targetId": pin["target"], "flatten": True})
            fixture = Page(cdp, attached["sessionId"])
            ops = CuaBrowserOperations(fixture, session="fixture")
            runtime = tmp_path / "holder"
            runtime.mkdir(mode=0o700)
            task = asyncio.create_task(holder.serve(
                runtime, driver=fixture, operations=holder.PrepareOnce(ops), install_signals=False, idle_s=60,
                binding={"chrome_pid": chrome.pid, "chrome_incarnation": repr(chrome.incarnation),
                         "port": port, "window_id": 7}, chrome_alive=chrome.alive,
                clients=lambda: [{"pid": os.getpid(), "command": "fixture"}]))
            try:
                for _ in range(100):
                    if holder.holder_live(runtime):
                        break
                    await asyncio.sleep(0.02)
                assert holder.holder_live(runtime)
                fixture.bridge = make_bridge(holder.RemoteBrowserOperations(runtime), pin=pin, url=url,
                                             profile="efficient")
                yield fixture
            finally:
                if not task.done():
                    await holder.stop_async(runtime)
                await asyncio.wait_for(task, 5)
        finally:
            await cdp.close()
    finally:
        launch.stop(chrome)


@pytest.mark.parametrize("markup,text", [
    ('<input id="field">', "Chloë 🧑🏽‍💻,  é "),
    ('<textarea id="field"></textarea>', "αβ\n\nゼロ 🇳🇱  \n"),
    ('<div id="field" contenteditable></div>', "Hello world!\n\nNext"),
    ('<div id="field" contenteditable style="white-space:pre-wrap"><p><br></p></div>', "One\n\n 二  \n"),
    ('<div id="field" contenteditable="plaintext-only"></div>', "Keep  spaces.\nNext "),
    ('<textarea id="field"></textarea>', "👨‍👩‍👧‍👦" * 34 + "\nlast"),
])
async def test_exact_qualified_readback_in_chromium(page, markup, text):
    await page.setup(markup, "")
    async with owned_take():
        eff = await page.bridge.act(page.bridge.last, "type", 1, text)
    assert eff.effect == "confirmed", (eff.error_code, eff.summary, len(page.attempts))
    assert eff.typing["exact"] is True
    assert page.attempts == [b.text for b in plan_typing(text, "efficient")]
    assert await page.evaluate("eventsSeen.length > 0 && eventsSeen.every(Boolean)")
    assert await page.sibling_value() == ""
    if "contenteditable" not in markup:
        assert await page.evaluate("field.value") == text
    elif "<p>" in markup:
        assert await page.evaluate("Array.from(field.children, n => n.textContent).join('\\n')") == text
    else:
        assert await page.evaluate("Array.from(field.childNodes, n => n.textContent).join('\\n')") == text


@pytest.mark.parametrize("markup,handler", [
    ('<input id="field">', "field.setSelectionRange(0, 0)"),
    ('<textarea id="field"></textarea>', "field.value = field.value.toUpperCase()"),
    ('<input id="field">', "other.focus()"),
    ('<input id="field">', "field.replaceWith(field.cloneNode(true))"),
    ('<div id="field" contenteditable><p><br></p></div>', """
        let p = field.firstChild; p.replaceWith(p.cloneNode(true));
        document.getSelection().collapse(field.firstChild, 1);
    """),
    ('<div id="field" contenteditable></div>', """
        field.innerHTML = '<p>' + field.textContent + '</p><p><br></p>';
        document.getSelection().collapse(field.lastChild, 0);
    """),
    ('<input id="field">', """
        Object.defineProperty(HTMLInputElement.prototype, 'value', {get(){return "zebra";}});
        HTMLInputElement.prototype.setRangeText.call(field, "X", 0, 1, "end");
    """),
])
async def test_changed_recipient_caret_or_structure_stops_real_chromium_input(page, markup, handler):
    await page.setup(markup, handler)
    async with owned_take():
        eff = await page.bridge.act(page.bridge.last, "type", 1, "zebra orchard")
    assert eff.effect == "unverifiable" and eff.dispatched and not eff.retryable, eff
    assert page.attempts == ["zebra"]
    assert await page.sibling_value() == ""


@pytest.mark.parametrize("markup,text", [
    ('<input id="field" type="password">', "ordinary phrase"),
    ('<input id="field" autocomplete="one-time-code">', "ordinary phrase"),
    ('<input id="field" maxlength="3">', "too many"),
    ('<input id="field">', "not\nsingle"),
    ('<div id="field" contenteditable></div>', "spaces  fold"),
    ('<div id="field" contenteditable><img></div>', "unsupported"),
])
async def test_unqualified_field_sends_nothing(page, markup, text):
    await page.setup(markup, "")
    async with owned_take():
        eff = await page.bridge.act(page.bridge.last, "type", 1, text)
    assert eff.effect == "refused" and eff.dispatched is False
    assert not page.attempts and not await page.evaluate("eventsSeen.length")


async def test_leading_empty_lines_are_structural(page):
    await page.setup('<div id="field" contenteditable></div>', "")
    async with owned_take():
        eff = await page.bridge.act(page.bridge.last, "type", 1, "\n\nThird")
    assert eff.effect == "confirmed", (eff.error_code, await page.evaluate("field.innerHTML"))
    assert await page.evaluate("Array.from(field.children, n => n.textContent)") == ["", "", "Third"]


async def test_occupied_terminal_block_supports_exact_append_only_at_end(page):
    await page.setup('<div id="field" contenteditable><p>Earlier</p><p>End</p></div>', "")
    await page.evaluate("document.getSelection().collapse(field.lastChild.firstChild, 3)")
    bridge = make_bridge(page.bridge.operations, pin=page.bridge.target_pin, url="about:blank", value="Earlier\nEnd",
                         profile="efficient")
    async with owned_take():
        eff = await bridge.act(bridge.last, "append", 1, " more")
    assert eff.effect == "confirmed", eff.error_code
    assert page.attempts == [" more"]
    assert await page.evaluate("field.innerHTML") == "<p>Earlier</p><p>End more</p>"


async def test_same_offset_different_caret_boundary_cannot_resume(page, monkeypatch):
    await page.setup('<div id="field" contenteditable><p><br></p></div>', "")
    inspect = page.bridge.operations.inspect_typing
    changed = False

    async def move_boundary(**args):
        nonlocal changed
        if changed:
            await page.evaluate("document.getSelection().collapse(field.firstChild, 1)")
        result = await inspect(**args)
        if args["expected"] == "zebra":
            changed = True
        return result

    monkeypatch.setattr(page.bridge.operations, "inspect_typing", move_boundary)
    async with owned_take():
        eff = await page.bridge.act(page.bridge.last, "type", 1, "zebra orchard")
    assert eff.effect == "partial" and eff.error_code == "typing_caret_changed", eff.error_code
    assert page.attempts == ["zebra"]


@pytest.mark.parametrize("changed", [False, True])
async def test_pinned_semantic_preview_loses_the_real_block_separator(page, monkeypatch, changed):
    from jevdual.effectors.base import BrowserReply
    text = "Packing list\nBlue folder"
    await page.setup('<div id="field" role="textbox" aria-label="Note" contenteditable></div>',
                     "(window.intermediate ||= []).push(field.innerText)")
    async with owned_take():
        eff = await page.bridge.act(page.bridge.last, "type", 1, text)
        assert eff.effect == "confirmed" and eff.typing["exact"]
        assert await page.evaluate("field.innerText") == text
        prefixes = await page.evaluate("window.intermediate")
        assert all(text.startswith(value) for value in prefixes), prefixes
        tree = await page.send("Accessibility.getFullAXTree")
        node, = [item for item in tree["nodes"] if item.get("name", {}).get("value") == "Note"
                 and item.get("role", {}).get("value") == "textbox"]
        # Verify the adapter revision still uses its lossy transformer on values.
        archive = Path(__file__).parents[1] / "vendor/cua-driver/native-source.tar.gz"
        with tarfile.open(archive) as source:
            rust = source.extractfile("libs/cua-driver/rust/crates/cua-driver-core/src/browser/semantic.rs").read()
        assert b'ax_value_string(ax.get("value")).and_then(clean_semantic_text)' in rust
        assert b".split_whitespace()" in rust
        preview = " ".join(node["value"]["value"].split())
        assert preview == "Packing list Blue folder"
        page.post_edit_ref = "fresh:1"

        async def snapshot(**kw):
            if changed:
                await page.evaluate("field.textContent = 'Packing list Blue folder'; "
                                    "getSelection().collapse(field.firstChild, field.textContent.length)")
            return BrowserReply("ok", "", False, {
                "snapshot": {"id": "fresh", "complete": True}, "page": {"url": "about:blank"},
                "refs": [{"ref": page.post_edit_ref, "role": "textbox", "name": "Note", "value": preview,
                          "frame": "main", "backend_node_id": node["backendDOMNodeId"], "actions": ["type"]}],
            }, dispatched=False)

        monkeypatch.setattr(page.bridge.operations, "snapshot", snapshot)
        fresh = await page.bridge.observe()
        assert fresh.values[1] == preview
        assert fresh.checked_projection == (None if changed else (1, text))
        assert "".join(page.attempts) == text
        assert (await page.bridge.observe()).checked_projection is None
