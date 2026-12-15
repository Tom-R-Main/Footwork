"""Disposable Chromium only. No desktop input, user profile, recording tool or external page."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from jevdual.browser_driver import BrowserBridge, chrome_executable
from jevdual.effectors.cdp import launch
from jevdual.effectors.cdp.operations import CdpBrowserOperations
from jevdual.effectors.cdp.transport import CdpConnection

from evals.film_battery.__main__ import _read
from evals.film_battery.catalog import APPS, SCENARIOS
from evals.film_battery.oracle import check_effect
from evals.film_battery.server import serving

pytestmark = [
    pytest.mark.browser,
    pytest.mark.skipif(os.getenv("JEVDUAL_BROWSER_TESTS") != "1", reason="set JEVDUAL_BROWSER_TESTS=1"),
]


@pytest.fixture(scope="module")
def chrome():
    try:
        executable = chrome_executable()
    except RuntimeError as error:
        pytest.skip(str(error))
    flags = launch.chrome_args

    def local_only(*args, **kwargs):
        command = flags(*args, **kwargs)
        assert "--headless=new" in command
        command[1:1] = [
            "--disable-background-networking",
            "--disable-component-update",
            "--disable-sync",
            "--disable-extensions",
            "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
        ]
        return command

    with TemporaryDirectory() as root, pytest.MonkeyPatch.context() as patch:
        patch.setattr(launch, "chrome_args", local_only)
        owned = launch.launch(executable, Path(root) / "profile", headless=True)
        try:
            yield owned
        finally:
            launch.stop(owned)


class Page:
    """Drive actual input at independently measured UI coordinates. Never inject a result."""

    def __init__(self, connection, session_id):
        self.connection = connection
        self.session_id = session_id

    async def command(self, method, **params):
        return await self.connection.send(method, params, session_id=self.session_id)

    async def observe(self, expression):
        reply = await self.command("Runtime.evaluate", expression=expression, returnByValue=True)
        assert "exceptionDetails" not in reply, reply
        return reply["result"].get("value")

    async def visit(self, url, viewport=(1280, 800)):
        self.url = url
        await self.command(
            "Emulation.setDeviceMetricsOverride",
            width=viewport[0],
            height=viewport[1],
            deviceScaleFactor=1,
            mobile=False,
        )
        await self.command("Page.navigate", url=url)
        return await self.until(lambda report: report["before"] is not None)

    async def until(self, condition):
        deadline = asyncio.get_running_loop().time() + 6
        while True:
            evidence = _read(self.url, reset=False)
            if condition(evidence):
                return evidence
            if asyncio.get_running_loop().time() >= deadline:
                pytest.fail(
                    str(
                        {
                            "after": (evidence["after"] or {}).get("data"),
                            "events": [(e["kind"], e["value"]) for e in evidence["events"]],
                            "panel": [e for e in evidence["events"] if e["kind"] == "panel"],
                            "closed": (evidence["after"] or {}).get("targets", {}).get("Closed"),
                            "selected": [
                                e["screen"]["targets"].get("Closed")
                                for e in evidence["events"]
                                if e["kind"] == "filter"
                            ],
                            "artifacts": evidence["artifacts"],
                            "checks": evidence["checks"],
                        }
                    )
                )
            await asyncio.sleep(0.04)

    async def point(self, label):
        selector = json.dumps(f'[data-target="{label}"]')
        for _ in range(80):
            point = await self.observe(f"""(() => {{
                const node = [...document.querySelectorAll({selector})].find(n => n.checkVisibility());
                if (!node) return null;
                const rect = node.getBoundingClientRect();
                const x = rect.x + rect.width/2, y = rect.y + rect.height/2;
                return node.contains(document.elementFromPoint(x,y)) ? {{x,y}} : null;
            }})()""")
            if point:
                # A private DOM hook cannot substitute for an accessible operator target.
                tree = await self.command("Accessibility.getFullAXTree")
                assert label in {
                    node.get("name", {}).get("value") for node in tree["nodes"] if not node["ignored"]
                }
                return point
            await asyncio.sleep(0.025)
        pytest.fail(f"no visible hit for {label}")

    async def click(self, label):
        point = await self.point(label)
        await self.command("Input.dispatchMouseEvent", type="mouseMoved", **point)
        for kind in ("mousePressed", "mouseReleased"):
            await self.command("Input.dispatchMouseEvent", type=kind, button="left", clickCount=1, **point)

    async def type(self, label, text):
        await self.click(label)
        await self.command("Input.insertText", text=text)

    async def drag(self, label, destination):
        start = await self.point(label)
        end = await self.point(destination) if isinstance(destination, str) else destination
        await self.command("Input.dispatchMouseEvent", type="mousePressed", button="left", buttons=1, **start)
        for fraction in (0.25, 0.5, 0.75, 1):
            point = {axis: start[axis] + (end[axis] - start[axis]) * fraction for axis in ("x", "y")}
            await self.command(
                "Input.dispatchMouseEvent", type="mouseMoved", button="left", buttons=1, **point
            )
        await self.command("Input.dispatchMouseEvent", type="mouseReleased", button="left", **end)

    async def wheel(self, step=400):
        await self.command(
            "Input.dispatchMouseEvent",
            type="mouseWheel",
            deltaX=0,
            deltaY=step,
            **await self.point("Filters"),
        )
        await self.until(lambda r: r["after"]["targets"].get("Closed", {}).get("visible"))

    async def shot(self, name):
        if os.getenv("FOOTWORK_FILM_SCREENSHOTS") == "1":
            folder = Path("output/film-battery")
            folder.mkdir(parents=True, exist_ok=True)
            data = await self.command("Page.captureScreenshot", format="png")
            (folder / f"{name}.png").write_bytes(base64.b64decode(data["data"]))


@pytest.fixture
async def page(chrome):
    connection = await CdpConnection.open(chrome.browser_url)
    try:
        targets = (await connection.send("Target.getTargets"))["targetInfos"]
        [tab] = [t for t in targets if t["type"] == "page"]
        session_id = (
            await connection.send(
                "Target.attachToTarget",
                {
                    "targetId": tab["targetId"],
                    "flatten": True,
                },
            )
        )["sessionId"]
        page = Page(connection, session_id)
        yield page
        await page.command("Page.navigate", url="about:blank")
    finally:
        await connection.close()


async def fill_project(page):
    await page.type("Name", "Atlas")
    await page.type("City", "Lima")
    await page.click("Save")


async def perform(page, scenario):
    if scenario == "panel_filter":
        await page.wheel()
        await page.click("Closed")
    elif scenario == "multi_field":
        await fill_project(page)
    elif scenario == "multiline_document":
        await page.type("Note", "Packing list\nBlue folder")
        await page.click("Save")
    elif scenario == "drag_card":
        await page.drag("Atlas", "Doing")
    elif scenario == "switch_apps":
        reference = await page.observe("document.querySelector('#reference').value")
        await page.click("Switch apps")
        await page.type("Reference note", reference)
    elif scenario == "recover_recording":
        await page.click("Start")
        failed = await page.until(lambda r: r["after"]["data"]["stage"] == "alert")
        assert failed["artifacts"]["library"] == {} and not failed["verified"]
        assert await page.observe("document.querySelector('dialog').open")
        await page.click("Dismiss")
        await page.click("Retry")
        await page.click("Stop")
    else:
        for target in SCENARIOS[scenario].targets:
            await page.click(target)


@pytest.mark.parametrize("scenario", SCENARIOS)
@pytest.mark.parametrize(("app", "viewport"), [("harbor", (1280, 800)), ("folio", (1024, 700))])
async def test_scenario(page, scenario, app, viewport):
    with serving(scenario, app=app, viewport=viewport) as server:
        before = await page.visit(server.info()["url"], viewport)
        assert not before["verified"] and not before["events"]
        assert before["before"]["viewport"] == [*viewport, 1]
        await page.shot(f"{app}-{scenario}-before")
        await perform(page, scenario)
        after = await page.until(lambda r: r["verified"])
        await page.shot(f"{app}-{scenario}-after")
        assert after["after"]["result"] == SCENARIOS[scenario].result
        assert after["after"]["resultBounds"]["visible"] is True
        assert after["before"] == before["before"]
        assert after["capture"] == after["native"] == "unassessed"
        assert after["scope"] == SCENARIOS[scenario].scope
        assert all(after["checks"].values())
        assert all(b["seq"] > a["seq"] for a, b in zip(after["events"], after["events"][1:]))
        points = after["page_pointer"]
        assert not points["dropped"]
        assert {"pointerdown", "pointerup"} <= {p[1] for p in points["samples"]}
        assert all(b[0] >= a[0] for a, b in zip(points["samples"], points["samples"][1:]))
        if scenario == "panel_filter":
            assert any(p[1] == "wheel" and p[5] > 0 for p in points["samples"])
        # Preserve each successful screen but change the supporting evidence.
        observation = {k: after[k] for k in ("before", "after", "events", "artifacts")}
        observation.update(scenario=scenario, app=app, journey=False)
        events = after["events"]
        for wrong in (events[:-1], [*events, events[-1]], list(reversed(events)) if len(events) > 1 else []):
            assert not all(check_effect(**{**observation, "events": wrong}).values())
        hidden = {**after["after"], "visible": False}
        assert not all(check_effect(**{**observation, "after": hidden}).values())


@pytest.mark.parametrize("app", APPS)
async def test_combined_workflow_recycles_rows_and_resets(page, app):
    with serving("panel_filter", app=app, journey=True) as server:
        setup = None
        for _ in range(3):
            before = await page.visit(server.info()["url"])
            assert before["events"] == [] and before["artifacts"]["records"] == []
            if setup:
                assert setup == before["setup_sha256"]
            setup = before["setup_sha256"]
            await page.click("Orders")
            original = await page.until(lambda e: e["after"]["view"] == "orders")
            assert original["after"]["targets"]["Open"]["visible"]
            assert "Closed" not in original["after"]["targets"]
            assert await page.observe("document.documentElement.scrollHeight > innerHeight")
            root = (await page.command("DOM.getDocument"))["root"]["nodeId"]
            slots = (await page.command("DOM.querySelectorAll", nodeId=root, selector="#pool button"))[
                "nodeIds"
            ]
            await page.command(
                "Input.dispatchMouseEvent",
                type="mouseWheel",
                deltaX=0,
                deltaY=264,
                **await page.point("Filters"),
            )
            clipped = await page.until(lambda e: "Closed" in e["after"]["targets"])
            rect = clipped["after"]["targets"]["Closed"]
            assert rect["y"] < clipped["after"]["data"]["fold"] < rect["y"] + rect["height"]
            assert not rect["visible"]
            await page.wheel(step=136)
            current = await page.command(
                "DOM.querySelector", nodeId=root, selector='#pool [data-target="Closed"]'
            )
            assert current["nodeId"] in slots
            await page.click("Closed")
            await page.click("Projects")
            await fill_project(page)
            report = await page.until(lambda r: r["verified"])
            assert report["scope"] == "engineering-only"
            assert report["after"]["data"]["rows"] == [{"name": "Atlas", "city": "Lima"}]
            fresh = _read(page.url, reset=True)
            assert fresh["url"] != page.url
            with pytest.raises(ValueError, match="unavailable"):
                _read(page.url, reset=False)


@pytest.mark.parametrize("scenario", ["visible_filter", "panel_filter"])
async def test_footwork_observes_and_activates_fresh_filter(chrome, page, scenario):
    with serving(scenario) as server:
        await page.visit(server.info()["url"])
        operations = await CdpBrowserOperations.connect(chrome)
        try:
            bridge = BrowserBridge(None, chrome.pid, 0, operations=operations)
            await bridge.attach(expect_url=page.url)
            snapshot = await bridge.observe()
            controls = {c.label: c for c in snapshot.menu.candidates}
            assert "Open" in controls and "Filters" in controls and "Closed" not in controls
            label = "Open"
            if scenario == "panel_filter":
                moved = await bridge.act(snapshot, "scroll", controls["Filters"].id, "400")
                assert moved.dispatched and moved.effect == "confirmed"
                await page.until(lambda e: e["after"]["targets"].get("Closed", {}).get("visible"))
                snapshot = await bridge.observe()
                controls = {c.label: c for c in snapshot.menu.candidates}
                label = "Closed"
            effect = await bridge.act(snapshot, "click", controls[label].id)
            assert effect.dispatched
            await page.until(lambda r: r["verified"])
        finally:
            await operations.close()


async def test_partially_exposed_target_does_not_qualify(page):
    with serving("panel_filter") as server:
        await page.visit(server.info()["url"])
        await page.command(
            "Input.dispatchMouseEvent", type="mouseWheel", deltaX=0, deltaY=272, **await page.point("Filters")
        )
        partial = await page.until(lambda r: "Closed" in r["after"]["targets"] and r["checks"]["settled"])
        assert not partial["after"]["targets"]["Closed"]["visible"]
        await page.click("Closed")  # center is exposed, lower edge remains clipped
        report = await page.until(
            lambda r: r["after"]["data"]["filter"] == "Closed" and r["checks"]["settled"]
        )
        assert not report["verified"] and not report["checks"]["exposed_at_selection"]


@pytest.mark.parametrize("scenario", ["visible_filter", "multi_field", "multiline_document", "export_file"])
async def test_repeat_effect_rejected_even_when_last_result_looks_right(page, scenario):
    with serving(scenario) as server:
        await page.visit(server.info()["url"])
        await perform(page, scenario)
        first = await page.until(lambda r: r["verified"])
        if scenario == "visible_filter":
            await page.click("Open")
        elif scenario == "export_file":
            await perform(page, scenario)
        else:
            await page.click("Save")
        second = await page.until(
            lambda r: len(r["events"]) > len(first["events"]) and r["checks"]["settled"]
        )
        assert not second["verified"] and not second["checks"]["ordered_once"]
        if scenario != "visible_filter":
            assert not second["checks"]["reopened"]


@pytest.mark.parametrize("scenario", ["multiline_document", "export_file", "recover_recording"])
async def test_changed_artifact_overrides_successful_screen(page, scenario):
    with serving(scenario) as server:
        await page.visit(server.info()["url"])
        await perform(page, scenario)
        await page.until(lambda r: r["verified"])
        [saved] = [f for f in server.current.workspace.root.rglob("*") if f.is_file()]
        saved.write_bytes(b"{}")
        report = _read(page.url, reset=False)
        assert not report["verified"]
        assert report["checks"]["named_result"]


async def test_out_of_order_project_with_correct_fields_fails(page):
    with serving("multi_field") as server:
        await page.visit(server.info()["url"])
        await page.type("City", "Lima")
        await page.type("Name", "Atlas")
        await page.click("Save")
        report = await page.until(lambda r: r["after"]["result"] and r["checks"]["settled"])
        assert report["checks"]["named_result"] and report["checks"]["reopened"]
        assert not report["checks"]["ordered_once"] and not report["verified"]


async def test_two_line_edit_and_wrong_exact_text(page):
    with serving("multiline_document") as server:
        await page.visit(server.info()["url"])
        await page.type("Note", "Packing list")
        await page.command("Input.insertText", text="\nBlue folder")
        await page.click("Save")
        await page.until(lambda r: r["verified"])
    with serving("switch_apps") as server:
        await page.visit(server.info()["url"])
        await page.click("Switch apps")
        await page.type("Reference note", "LIME-42")
        report = await page.until(lambda r: r["after"]["result"] and r["checks"]["settled"])
        assert not report["verified"] and not report["checks"]["note"]


async def test_map_canvas_drag_and_real_wheel_zoom(page):
    with serving("map_exploration") as server:
        await page.visit(server.info()["url"])
        start = await page.point("Harbor map")
        await page.drag("Harbor map", {**start, "x": start["x"] - 190})
        await page.command("Input.dispatchMouseEvent", type="mouseWheel", deltaX=0, deltaY=-90, **start)
        await page.until(lambda r: r["after"]["data"]["level"] == 2)
        await page.click("Pier")
        await page.until(lambda r: r["verified"])


async def test_recycled_button_rejects_old_footwork_identity(chrome, page):
    with serving("panel_filter") as server:
        await page.visit(server.info()["url"])
        operations = await CdpBrowserOperations.connect(chrome)
        try:
            bridge = BrowserBridge(None, chrome.pid, 0, operations=operations)
            await bridge.attach(expect_url=page.url)
            snapshot = await bridge.observe()
            old = next(c for c in snapshot.menu.candidates if c.label == "$250 – $499")
            await page.wheel()  # the same DOM slot now represents Closed
            refused = await bridge.act(snapshot, "click", old.id)
            assert refused.dispatched is False
            report = await page.until(lambda r: r["checks"]["settled"])
            assert not report["verified"] and report["after"]["data"]["filter"] == "All"
            assert [e["kind"] for e in report["events"]] == ["panel"]
        finally:
            await operations.close()


async def test_standalone_cli_setup_reset_and_shutdown(page, tmp_path):
    env = {**os.environ, "TMPDIR": str(tmp_path)}
    command = [sys.executable, "-m", "evals.film_battery"]
    process = await asyncio.create_subprocess_exec(
        *command, "serve", "visible_filter", "--viewport", "1280x800", env=env, stdout=asyncio.subprocess.PIPE
    )

    async def run_cli(*args):
        cli = await asyncio.create_subprocess_exec(*command, *args, env=env, stdout=asyncio.subprocess.PIPE)
        output, _ = await asyncio.wait_for(cli.communicate(), timeout=10)
        assert cli.returncode == 0
        return output

    try:
        launch_info = json.loads(await asyncio.wait_for(process.stdout.readline(), timeout=10))
        assert list(tmp_path.glob("film-battery-*"))
        url = launch_info["url"]
        original = await page.visit(url)
        frozen = await run_cli("evidence", url, "--setup")
        assert json.loads(frozen) == original["setup"]
        assert hashlib.sha256(frozen).hexdigest() == original["setup_sha256"]
        await page.click("Open")
        await page.until(lambda report: report["verified"])
        result = json.loads(await run_cli("evidence", url, "--check"))
        assert result["verified"] and result["page_pointer"]["samples"]
        assert await run_cli("evidence", url, "--setup") == frozen
        next_url = json.loads(await run_cli("reset", url))["url"]
        repeat = await page.visit(next_url)
        assert repeat["attempt"] != original["attempt"] and not repeat["events"]
        assert await run_cli("evidence", next_url, "--setup") == frozen
        await page.command("Page.reload")
        invalid = await page.until(lambda r: not r["checks"]["valid_stream"])
        assert not invalid["verified"]
    finally:
        if process.returncode is None:
            process.terminate()
        await asyncio.wait_for(process.wait(), timeout=5)
    assert process.returncode == 0 and not list(tmp_path.glob("film-battery-*"))


@pytest.mark.parametrize("lines", [2, 3])
async def test_document_typed_with_enter_and_per_key_changes(page, lines):
    with serving("multiline_document") as server:
        await page.visit(server.info()["url"])
        await page.click("Note")
        text = "Packing list" + "\n" * (lines - 1) + "Blue folder"
        for char in text:
            if char == "\n":
                await page.command(
                    "Input.dispatchKeyEvent",
                    type="keyDown",
                    key="Enter",
                    code="Enter",
                    windowsVirtualKeyCode=13,
                    text="\r",
                )
                await page.command(
                    "Input.dispatchKeyEvent",
                    type="keyUp",
                    key="Enter",
                    code="Enter",
                    windowsVirtualKeyCode=13,
                )
                block = await page.observe(
                    "document.querySelector('[contenteditable]').lastElementChild.outerHTML"
                )
                assert block == "<div><br></div>"
            else:
                await page.command("Input.insertText", text=char)
        await page.click("Save")
        report = await page.until(lambda r: r["after"]["result"] and r["checks"]["settled"])
        rendered = await page.observe("document.querySelector('[contenteditable]').innerText")
        assert report["after"]["result"] == report["artifacts"]["records"][0]["text"] == rendered
        if lines == 2:
            assert rendered == text
        else:
            assert "\n\n" in rendered  # Chromium may add a break for the interior empty block too.
        assert report["verified"] is (lines == 2)
