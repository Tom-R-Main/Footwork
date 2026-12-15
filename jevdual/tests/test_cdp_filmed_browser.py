"""Disposable local headless Chromium tests for CdpBrowserOperations filmed locate and exact click.

Uses only disposable profiles, loopback synthetic pages and evals.film_battery fixtures, with
non-loopback network resolution disabled. No desktop input, credentials, user profiles or external
calls.
"""

from __future__ import annotations

import asyncio
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from jevdual.browser_driver import BrowserBridge, chrome_executable, located_rect
from jevdual.effectors.cdp import launch
from jevdual.effectors.cdp.filmed import FILMED_ROUTE
from jevdual.effectors.cdp.operations import CdpBrowserOperations
from jevdual.effectors.cdp.transport import CdpConnection
from jevdual.filmed import Filmed
from jevdual.posture import ExecutionPolicy

from evals.film_battery.__main__ import _read
from evals.film_battery.server import serving

pytestmark = [
    pytest.mark.browser,
    pytest.mark.skipif(os.getenv("JEVDUAL_BROWSER_TESTS") != "1", reason="set JEVDUAL_BROWSER_TESTS=1"),
]

SYNTHETIC_HTML = b"""<!doctype html>
<meta charset="utf-8">
<title>CDP Filmed Click Fixture</title>
<style>
  body { margin: 0; font: 15px system-ui; height: 2200px; }
  .btn { position: absolute; width: 140px; height: 44px; cursor: pointer; }
</style>
<button type="button" id="alpha" class="btn" style="left: 40px; top: 40px">Alpha</button>
<button type="button" id="nested" class="btn" aria-label="Orders" style="left: 40px; top: 110px">
  <span id="badge" aria-hidden="true">02</span>Orders
</button>
<input type="text" id="field" aria-label="Search" style="position: absolute; left: 40px; top: 180px; width: 180px; height: 32px; box-sizing: border-box">
<button type="button" id="covered" class="btn" style="left: 40px; top: 240px">Covered</button>
<div id="cover" style="position: absolute; left: 40px; top: 240px; width: 140px; height: 44px; background: #ccc"></div>
<div id="scroller" style="position: absolute; left: 240px; top: 40px; width: 180px; height: 60px; overflow: auto">
  <div style="height: 200px; position: relative">
    <button type="button" id="clipped" style="position: absolute; left: 10px; top: 34px; width: 120px; height: 40px">Clipped</button>
  </div>
</div>
<button type="button" id="turned" class="btn" style="left: 240px; top: 130px; transform: rotate(10deg)">Turned</button>
<button type="button" id="ghost" class="btn" style="left: 240px; top: 200px; cursor: none">Ghost</button>
<button type="button" id="drawn" class="btn" style="left: 240px; top: 260px; cursor: url('data:image/gif;base64,R0lGODlhAQABAAAAACH5BAEKAAEALAAAAAABAAEAAAICTAEAOw=='), auto">Drawn</button>
<button type="button" id="invisible" class="btn" style="left: 240px; top: 320px; opacity: 0">Invisible</button>
<div id="row" tabindex="0" style="position: absolute; left: 460px; top: 40px; width: 220px; height: 64px">
  <div id="inrow" role="button" style="position: absolute; left: 10px; top: 10px; width: 140px; height: 44px; cursor: pointer">In row</div>
</div>
<button type="button" id="shy" class="btn" style="left: 460px; top: 130px">Shy</button>
<button type="button" id="dodge" class="btn" style="left: 460px; top: 200px">Dodge</button>
<button type="button" id="vanish" class="btn" style="left: 460px; top: 270px">Vanish</button>
<button type="button" id="detach" class="btn" style="left: 460px; top: 340px">Detach</button>
<button type="button" id="sentinel" class="btn" style="left: 720px; top: 40px">Sentinel</button>
<button type="button" id="gamma1" class="btn" style="left: 720px; top: 110px">Gamma</button>
<button type="button" id="gamma2" class="btn" style="left: 720px; top: 180px">Gamma</button>
<div id="shadow-host" style="position: absolute; left: 720px; top: 250px; width: 180px; height: 120px"></div>
<div id="shadow-veil" style="position: absolute; left: 720px; top: 310px; width: 160px; height: 50px; background: #c55"></div>
<button type="button" id="low" class="btn" style="left: 40px; top: 1100px">Low button</button>
<script>
  window.__events = [];
  window.__clicks = [];
  const host = document.getElementById('shadow-host');
  const sr = host.attachShadow({mode: 'open'});
  sr.innerHTML = '<button type="button" id="sh-open" style="position:absolute;left:0;top:0;width:140px;height:44px;cursor:pointer">Shadow Open</button>'
    + '<button type="button" id="sh-covered" style="position:absolute;left:0;top:60px;width:140px;height:44px;cursor:pointer">Shadow Covered</button>';
  for (const el of [...document.querySelectorAll('button, input, [role="button"]'), ...sr.querySelectorAll('button')]) {
    for (const kind of ['pointerover', 'pointerdown', 'mousedown', 'pointerup', 'mouseup', 'click']) {
      el.addEventListener(kind, (e) => {
        window.__events.push({id: el.id, target: e.target.id || e.target.tagName, type: kind, x: e.clientX, y: e.clientY});
        if (kind === 'click') window.__clicks.push(el.id);
      });
    }
  }
  document.getElementById('shy').addEventListener('pointerover', (e) => {
    e.currentTarget.style.top = '520px';
  });
  document.getElementById('dodge').addEventListener('mousedown', (e) => {
    e.currentTarget.style.top = '580px';
  });
  document.getElementById('vanish').addEventListener('pointerover', (e) => {
    e.currentTarget.style.cursor = 'none';
  });
  document.getElementById('detach').addEventListener('mousedown', (e) => {
    e.currentTarget.remove();
  });
</script>
"""


@pytest.fixture(scope="module")
def chrome():
    try:
        executable = chrome_executable()
    except RuntimeError as exc:
        pytest.skip(str(exc))
    orig_args = launch.chrome_args

    def local_only(*args, **kwargs):
        cmd = orig_args(*args, **kwargs)
        assert "--headless=new" in cmd
        cmd[1:1] = [
            "--disable-background-networking",
            "--disable-component-update",
            "--disable-sync",
            "--disable-extensions",
            "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
        ]
        return cmd

    with TemporaryDirectory() as root, pytest.MonkeyPatch.context() as patch:
        patch.setattr(launch, "chrome_args", local_only)
        owned = launch.launch(executable, Path(root) / "profile", headless=True)
        try:
            yield owned
        finally:
            launch.stop(owned)


@pytest.fixture
def synthetic_server():
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(SYNTHETIC_HTML)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=lambda: server.serve_forever(poll_interval=0.05), daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}/synthetic"
    server.shutdown()
    server.server_close()
    thread.join(timeout=2)


class HeadlessHarness:
    """Separate setup connection + product CdpBrowserOperations + simulated Filmed coordinate bridge."""

    def __init__(self, chrome, ops: CdpBrowserOperations, setup: CdpConnection, session: str):
        self.chrome = chrome
        self.ops = ops
        self.setup = setup
        self.session = session
        self.bridge = BrowserBridge(None, chrome.pid, 0, operations=ops, policy=ExecutionPolicy("background_only"))
        self.origin = (100.0, 80.0)
        self.land_offset = (0.0, 0.0)
        self.land_override: tuple[float, float] | None = None

    @classmethod
    async def open(cls, chrome, url: str) -> HeadlessHarness:
        ops = await CdpBrowserOperations.connect(chrome)
        setup = await CdpConnection.open(chrome.browser_url)
        try:
            page = next(t for t in (await setup.send("Target.getTargets"))["targetInfos"] if t["type"] == "page")
            session = (await setup.send("Target.attachToTarget", {
                "targetId": page["targetId"], "flatten": True,
            }))["sessionId"]
            await setup.send("Page.enable", session_id=session)
            await setup.send("Emulation.setDeviceMetricsOverride", {
                "width": 1000, "height": 700, "deviceScaleFactor": 1, "mobile": False,
            }, session_id=session)
            await setup.send("Emulation.setPageScaleFactor", {"pageScaleFactor": 1.0}, session_id=session)
            loaded = setup.listen("Page.loadEventFired", session_id=session)
            await setup.send("Page.navigate", {"url": url}, session_id=session)
            await asyncio.wait_for(loaded.get(), 5)
            setup.unlisten(loaded)
            h = cls(chrome, ops, setup, session)
            await h.bridge.attach()
            h._attach_simulated_filmed()
            return h
        except BaseException:
            await setup.close()
            await ops.close()
            raise

    def _attach_simulated_filmed(self) -> None:
        ox, oy = self.origin
        filmed = Filmed(window=(ox, oy, 1000.0, 700.0), content=(ox, oy, 1000.0, 700.0))

        async def approach(frame, label):
            filmed.check()
            filmed.gestures.append({"kind": "approach", "label": label, "posted": 4})
            cx = frame[0] + frame[2] / 2.0 + self.land_offset[0]
            cy = frame[1] + frame[3] / 2.0 + self.land_offset[1]
            filmed.last_pointer = self.land_override if self.land_override is not None else (cx, cy)
            return filmed.gestures[-1]

        async def pointer():
            return filmed.last_pointer

        async def held(at=None):
            return None

        filmed.approach = approach  # type: ignore[method-assign]
        filmed.pointer = pointer  # type: ignore[method-assign]
        filmed.held = held  # type: ignore[method-assign]
        self.bridge.filmed = filmed
        self.bridge.scene = lambda *args, **kwargs: None

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        await self.setup.send("Emulation.setPageScaleFactor", {"pageScaleFactor": 1.0}, session_id=self.session)
        await self.setup.send("Page.navigate", {"url": "about:blank"}, session_id=self.session)
        await self.setup.close()
        await self.ops.close()

    async def eval(self, expression: str):
        res = await self.setup.send("Runtime.evaluate", {"expression": expression, "returnByValue": True},
                                    session_id=self.session)
        assert not res.get("exceptionDetails"), res
        return res["result"].get("value")

    async def reload(self):
        loaded = self.setup.listen("Page.loadEventFired", session_id=self.session)
        try:
            await self.setup.send("Page.reload", session_id=self.session)
            await asyncio.wait_for(loaded.get(), 5)
        finally:
            self.setup.unlisten(loaded)

    async def observe(self, label: str):
        nm = await self.bridge.observe()
        cand = next(c for c in nm.menu.candidates if c.label == label)
        return nm, cand.id


def test_filmed_locate_exact_point_click_focus_and_scrolled_page(chrome, synthetic_server):
    async def run():
        async with await HeadlessHarness.open(chrome, synthetic_server) as h:
            # 1. Exact off-center filmed click on Alpha (+17, -9 from center)
            h.land_offset = (17.0, -9.0)
            nm, cid = await h.observe("Alpha")
            eff = await h.bridge.act(nm, "click", cid)
            assert eff.dispatched is True and eff.route == FILMED_ROUTE
            events = await h.eval("window.__events")
            alpha_clicks = [e for e in events if e["id"] == "alpha" and e["type"] == "click"]
            assert len(alpha_clicks) == 1
            # Alpha is at (40, 40, 140, 44) -> center (110, 62) + (17, -9) = (127, 53)
            assert alpha_clicks[0]["x"] == pytest.approx(127.0, abs=0.5)
            assert alpha_clicks[0]["y"] == pytest.approx(53.0, abs=0.5)
            assert not any(m.startswith("Input.") for m in h.ops.conn.sent)

            # 2. Nested <span> child button (Orders) clicks cleanly at exact point
            h.land_offset = (0.0, 0.0)
            nm, cid = await h.observe("Orders")
            eff = await h.bridge.act(nm, "click", cid)
            assert eff.dispatched is True and eff.route == FILMED_ROUTE
            assert "nested" in await h.eval("window.__clicks")

            # 3. Filmed click on text field focuses it (enabling subsequent filmed typing)
            nm, cid = await h.observe("Search")
            eff = await h.bridge.act(nm, "click", cid)
            assert eff.dispatched is True and eff.route == FILMED_ROUTE
            assert await h.eval("document.activeElement && document.activeElement.id") == "field"

            # 4. Control inside focusable container completes without focusing container and reports focus_not_given
            await h.eval("document.getElementById('field').blur()")
            nm, cid = await h.observe("In row")
            eff = await h.bridge.act(nm, "click", cid)
            assert eff.dispatched is True and "focus_not_given" in eff.evidence
            assert await h.eval("document.activeElement && document.activeElement.id") != "row"
            assert "inrow" in await h.eval("window.__clicks")

            # 5. Scrolled page: DOM.getBoxModel and getBoundingClientRect agree after scrolling down
            await h.eval("window.scrollTo(0, 900)")
            nm, cid = await h.observe("Low button")
            loc = await h.ops.locate(target_id=h.bridge.target_id, tab_id=h.bridge.tab_id, ref=nm.refs[cid])
            assert loc.status == "ok" and loc.dispatched is False
            rect, why = located_rect(loc.payload["locate"])
            assert rect is not None and why == "", why
            eff = await h.bridge.act(nm, "click", cid)
            assert eff.dispatched is True and "low" in await h.eval("window.__clicks")

    asyncio.run(run())


@pytest.mark.parametrize("label", ["Covered", "Clipped", "Turned", "Ghost", "Drawn"])
def test_ineligible_controls_refuse_without_sending_events(chrome, synthetic_server, label):
    async def run():
        async with await HeadlessHarness.open(chrome, synthetic_server) as h:
            nm, cid = await h.observe(label)
            eff = await h.bridge.act(nm, "click", cid)
            assert eff.effect == "refused" and eff.dispatched is False
            assert await h.eval("window.__events") == []

    asyncio.run(run())


def test_direct_filmed_click_refuses_off_point_hidden_and_zoomed(chrome, synthetic_server):
    async def run():
        async with await HeadlessHarness.open(chrome, synthetic_server) as h:
            # Direct off-point call on Alpha refuses not_under_pointer, zero events
            nm, cid = await h.observe("Alpha")
            off = await h.ops.click(
                target_id=h.bridge.target_id, tab_id=h.bridge.tab_id, ref=nm.refs[cid],
                input_route="dom_event", filmed_point=(5.0, 5.0),
            )
            assert off.refused and off.refusal.code == "not_under_pointer" and off.dispatched is False
            assert await h.eval("window.__events") == []

            # Direct call on Ghost (cursor: none) refuses pointer_hidden, zero events
            nm, cid = await h.observe("Ghost")
            ghost = await h.ops.click(
                target_id=h.bridge.target_id, tab_id=h.bridge.tab_id, ref=nm.refs[cid],
                input_route="dom_event", filmed_point=(310.0, 222.0),
            )
            assert ghost.refused and ghost.refusal.code == "pointer_hidden" and ghost.dispatched is False
            assert await h.eval("window.__events") == []

            # Element hidden via opacity: 0 after observation refuses target_hidden, zero events
            nm, cid = await h.observe("Alpha")
            await h.eval("document.getElementById('alpha').style.opacity = '0'")
            inv = await h.ops.click(
                target_id=h.bridge.target_id, tab_id=h.bridge.tab_id, ref=nm.refs[cid],
                input_route="dom_event", filmed_point=(110.0, 62.0),
            )
            assert inv.refused and inv.refusal.code == "target_hidden" and inv.dispatched is False
            assert await h.eval("window.__events") == []
            await h.eval("document.getElementById('alpha').style.opacity = '1'")

            # Non-unit page scale refuses viewport_scale_mismatch, zero events
            nm, cid = await h.observe("Alpha")
            await h.setup.send("Emulation.setPageScaleFactor", {"pageScaleFactor": 1.5}, session_id=h.session)
            zoomed = await h.ops.click(
                target_id=h.bridge.target_id, tab_id=h.bridge.tab_id, ref=nm.refs[cid],
                input_route="dom_event", filmed_point=(110.0, 62.0),
            )
            assert zoomed.refused and zoomed.refusal.code == "viewport_scale_mismatch" and zoomed.dispatched is False
            assert await h.eval("window.__events") == []

    asyncio.run(run())


def test_page_world_overrides_cannot_forge_locate_or_redirect_filmed_click(chrome, synthetic_server):
    async def run():
        async with await HeadlessHarness.open(chrome, synthetic_server) as h:
            nm, cid = await h.observe("Alpha")
            await h.eval("""(() => {
                const sentinel = document.getElementById('sentinel');
                Element.prototype.getBoundingClientRect = () => ({left: 0, top: 0, width: 10, height: 10, right: 10, bottom: 10});
                Document.prototype.elementFromPoint = () => sentinel;
                EventTarget.prototype.dispatchEvent = () => { window.__clicks.push('forged'); return true; };
                HTMLElement.prototype.click = () => { window.__clicks.push('forged'); };
            })()""")
            eff = await h.bridge.act(nm, "click", cid)
            assert eff.dispatched is True and eff.route == FILMED_ROUTE
            assert await h.eval("window.__clicks") == ["alpha"]

    asyncio.run(run())


def test_mid_sequence_movement_cursor_hiding_and_detachment_stop_immediately(chrome, synthetic_server):
    async def run():
        async with await HeadlessHarness.open(chrome, synthetic_server) as h:
            # Shy moves away on pointerover -> refused hover_only, zero press/click
            nm, cid = await h.observe("Shy")
            eff_shy = await h.bridge.act(nm, "click", cid)
            assert eff_shy.effect == "refused" and eff_shy.delivery == "hover_only" and eff_shy.dispatched is True
            shy_types = [e["type"] for e in await h.eval("window.__events") if e["id"] == "shy"]
            assert shy_types == ["pointerover"]

            # Vanish hides cursor on pointerover -> refused pointer_hidden, hover_only, zero press/click
            nm, cid = await h.observe("Vanish")
            eff_van = await h.bridge.act(nm, "click", cid)
            assert eff_van.effect == "refused" and eff_van.error_code == "pointer_hidden" and eff_van.delivery == "hover_only"
            van_types = [e["type"] for e in await h.eval("window.__events") if e["id"] == "vanish"]
            assert van_types == ["pointerover"]

            # Dodge moves away on mousedown -> partial click_stopped_after_press, zero pointerup/click
            nm, cid = await h.observe("Dodge")
            eff_dodge = await h.bridge.act(nm, "click", cid)
            assert eff_dodge.effect == "unverifiable" and "click_stopped_after_press" in eff_dodge.evidence
            dodge_types = [e["type"] for e in await h.eval("window.__events") if e["id"] == "dodge"]
            assert "mousedown" in dodge_types and "pointerup" not in dodge_types and "click" not in dodge_types

            # Detach removes itself on mousedown -> partial click_stopped_after_press, zero click
            nm, cid = await h.observe("Detach")
            eff_det = await h.bridge.act(nm, "click", cid)
            assert eff_det.effect == "unverifiable" and "click_stopped_after_press" in eff_det.evidence
            det_types = [e["type"] for e in await h.eval("window.__events") if e["id"] == "detach"]
            assert "mousedown" in det_types and "click" not in det_types

    asyncio.run(run())


@pytest.mark.parametrize("mutation", [
    "alpha.textContent = 'Delete'",
    "alpha.setAttribute('aria-label', 'Delete')",
    "alpha.setAttribute('type', 'submit')",
    "alpha.disabled = true",
    "document.body.setAttribute('inert', '')",
    "let s=document.createElement('style'); s.textContent='#alpha::before{content:\"Delete \"}'; document.head.append(s)",
])
def test_mutated_target_refuses_no_send(chrome, synthetic_server, mutation):
    async def run():
        async with await HeadlessHarness.open(chrome, synthetic_server) as h:
            nm, cid = await h.observe("Alpha")
            await h.eval("const alpha = document.getElementById('alpha'); " + mutation)
            reply = await h.ops.click(
                target_id=h.bridge.target_id, tab_id=h.bridge.tab_id, ref=nm.refs[cid],
                input_route="dom_event", filmed_point=(110.0, 62.0),
            )
            assert reply.refused and reply.dispatched is False
            assert await h.eval("window.__events") == []

    asyncio.run(run())


def test_reload_and_document_open_refuse_locate_and_filmed_click(chrome, synthetic_server):
    async def run():
        async with await HeadlessHarness.open(chrome, synthetic_server) as h:
            nm, cid = await h.observe("Alpha")
            await h.reload()
            loc = await h.ops.locate(target_id=h.bridge.target_id, tab_id=h.bridge.tab_id, ref=nm.refs[cid])
            assert loc.refused and loc.refusal.code == "document_changed" and loc.dispatched is False
            clk = await h.ops.click(
                target_id=h.bridge.target_id, tab_id=h.bridge.tab_id, ref=nm.refs[cid],
                input_route="dom_event", filmed_point=(110.0, 62.0),
            )
            assert clk.refused and clk.refusal.code == "document_changed" and clk.dispatched is False

            nm2, cid2 = await h.observe("Alpha")
            await h.eval(f"""(() => {{
                const orig = document.getElementById('alpha');
                document.open(); document.write({json.dumps(SYNTHETIC_HTML.decode())}); document.close();
                document.getElementById('alpha').replaceWith(orig);
            }})()""")
            clk2 = await h.ops.click(
                target_id=h.bridge.target_id, tab_id=h.bridge.tab_id, ref=nm2.refs[cid2],
                input_route="dom_event", filmed_point=(110.0, 62.0),
            )
            assert clk2.refused and clk2.refusal.code == "document_changed" and clk2.dispatched is False
            assert await h.eval("window.__clicks") == []

    asyncio.run(run())


def test_film_battery_visible_filter_and_recycled_panel_slot(chrome):
    async def run():
        # 1. visible_filter: filmed locate + exact click on Open verifies filter change once
        with serving("visible_filter") as server:
            url = server.info()["url"]
            async with await HeadlessHarness.open(chrome, url) as h:
                deadline = asyncio.get_running_loop().time() + 5
                while _read(url, reset=False)["before"] is None:
                    assert asyncio.get_running_loop().time() < deadline
                    await asyncio.sleep(0.05)
                nm, cid = await h.observe("Open")
                eff = await h.bridge.act(nm, "click", cid)
                assert eff.dispatched is True and eff.route == FILMED_ROUTE
                deadline = asyncio.get_running_loop().time() + 5
                while True:
                    report = _read(url, reset=False)
                    if report["verified"]:
                        break
                    assert asyncio.get_running_loop().time() < deadline, report
                    await asyncio.sleep(0.05)
                assert report["after"]["data"]["filter"] == "Open"
                assert [(e["kind"], e["value"]) for e in report["events"]] == [("filter", "Open")]

        # 2. panel_filter: recycled DOM slot rejects old filmed ref with zero filter events
        with serving("panel_filter") as server:
            url = server.info()["url"]
            async with await HeadlessHarness.open(chrome, url) as h:
                deadline = asyncio.get_running_loop().time() + 5
                while _read(url, reset=False)["before"] is None:
                    assert asyncio.get_running_loop().time() < deadline
                    await asyncio.sleep(0.05)
                nm, cid = await h.observe("$250 – $499")
                old_ref = nm.refs[cid]
                loc_before = await h.ops.locate(target_id=h.bridge.target_id, tab_id=h.bridge.tab_id, ref=old_ref)
                assert loc_before.status == "ok"
                # Scroll the filter rail so the same DOM slot recycles into "Closed"
                await h.eval("document.getElementById('filters').scrollTop = 400")
                await asyncio.sleep(0.2)
                closed_rect = await h.eval("""(() => {
                    const b = document.querySelector('#pool [data-target="Closed"]');
                    const r = b.getBoundingClientRect();
                    return [r.left + r.width / 2, r.top + r.height / 2];
                })()""")
                refused = await h.ops.click(
                    target_id=h.bridge.target_id, tab_id=h.bridge.tab_id, ref=old_ref,
                    input_route="dom_event", filmed_point=closed_rect,
                )
                assert refused.refused and refused.dispatched is False
                assert refused.refusal.code in ("target_changed", "not_under_pointer")
                await asyncio.sleep(0.2)
                report = _read(url, reset=False)
                assert not report["verified"] and report["after"]["data"]["filter"] == "All"

    asyncio.run(run())


def test_shadow_dom_duplicate_labels_hover_attr_and_concurrent_filmed_click(chrome, synthetic_server):
    async def run():
        async with await HeadlessHarness.open(chrome, synthetic_server) as h:
            # 1. Shadow DOM: uncovered shadow button clicks, externally covered shadow button refuses
            nm, open_id = await h.observe("Shadow Open")
            eff_open = await h.bridge.act(nm, "click", open_id)
            assert eff_open.dispatched is True and eff_open.route == FILMED_ROUTE
            assert "sh-open" in await h.eval("window.__clicks")

            nm, cov_id = await h.observe("Shadow Covered")
            eff_cov = await h.bridge.act(nm, "click", cov_id)
            assert eff_cov.effect == "refused" and eff_cov.dispatched is False
            assert "sh-covered" not in await h.eval("window.__clicks")

            # 2. Duplicate labels: two "Gamma" buttons addressed by exact ref click only the second one
            nm = await h.bridge.observe()
            gammas = [c for c in nm.menu.candidates if c.label == "Gamma"]
            assert len(gammas) == 2
            eff_g2 = await h.bridge.act(nm, "click", gammas[1].id)
            assert eff_g2.dispatched is True
            clicks = await h.eval("window.__clicks")
            assert "gamma2" in clicks and "gamma1" not in clicks

            # 3. Legitimate hover-induced aria-expanded change does not falsely refuse filmed click
            nm, cid = await h.observe("Alpha")
            await h.eval("document.getElementById('alpha').setAttribute('aria-expanded', 'true')")
            eff_exp = await h.bridge.act(nm, "click", cid)
            assert eff_exp.dispatched is True and "alpha" in await h.eval("window.__clicks")

            # 4. Concurrent filmed clicks on one ref dispatch at most once
            await h.eval("window.__clicks = []")
            nm, cid = await h.observe("Alpha")
            args = {
                "target_id": h.bridge.target_id, "tab_id": h.bridge.tab_id,
                "ref": nm.refs[cid], "input_route": "dom_event", "filmed_point": (110.0, 62.0),
            }
            replies = await asyncio.gather(h.ops.click(**args), h.ops.click(**args))
            assert sorted(r.status for r in replies) == ["ok", "refused"]
            assert await h.eval("window.__clicks") == ["alpha"]

    asyncio.run(run())
