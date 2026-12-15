"""Held recipe proof with real Chromium, direct map controls and a simulated editor effector."""

from __future__ import annotations

import asyncio
import contextlib
import json
from pathlib import Path

import pytest
from jevdual import session
from jevdual.effectors.cdp.operations import CdpBrowserOperations
from jevdual.effectors.cua import CuaBrowserOperations

from tests import test_recipes_browser as harness
from tests.fixtures.typed_input import POINT
from tests.test_recipes_browser import (
    EDITOR,
    TEXT,
    checked_commands,
    journal,
    observe_and_plan,
    run,
    serve,
)

app = harness.app
pytestmark = harness.pytestmark
STATUS = "footwork.map.zoom-in-readout"


class SimulatedEditor:
    """Real observations and fresh ref validation. Only the existing pinned fixture inserts."""

    def __init__(self, reader, page):
        self.reader = reader
        self.page = page
        self.prepare = reader.prepare
        self.bind = reader.bind
        self.snapshot = reader.snapshot

    async def type_text(self, *, target_id, tab_id, ref, text, replace):
        assert replace is False
        bound = await self.reader.validate(target_id=target_id, tab_id=tab_id, ref=ref)
        chosen = await self.page.send("DOM.describeNode", objectId=self.page.object_id)
        assert bound.backend_node_id == chosen["node"]["backendNodeId"]
        # The existing simulated CUA window uses a fixed alias for its single, pinned object.
        return await CuaBrowserOperations(self.page, session="fixture").type_text(
            target_id="cuatarget", tab_id="tab", ref="snap:1", text=text, replace=False, filmed_point=POINT,
        )


@contextlib.asynccontextmanager
async def focused(app, kind="textarea", handler=""):
    markup = ('<div id="field" aria-label="Draft" role="textbox" contenteditable '
              'style="white-space:pre-wrap"><p><br></p></div>' if kind == "blocks"
              else '<textarea aria-label="Draft" id="field"></textarea>')
    await app.page.setup(markup, handler)
    await app.page.evaluate("document.querySelector('#other').remove()")
    reader = await CdpBrowserOperations.connect(app.chrome)
    try:
        adapter = SimulatedEditor(reader, app.page)
        runtime = app.directory / "simulated-cua"
        async with serve(app, adapter, runtime, app.page) as binding:
            state = session.SessionState.load(app.directory)
            state.browser_holder = binding
            state.save()
            yield
    finally:
        await reader.close()


async def editor_plan(app):
    return await observe_and_plan(app, EDITOR, "--input-text", "text=" + TEXT, "--held-proof")


async def prove(app, plan, *, click=False):
    action, look, verify = await checked_commands(app, plan)
    assert "--held-proof" in verify
    assert await run(*action, *(["--no-judge"] if click else [])) == (0, None)
    sent, receipts = journal(app, "do"), journal(app, "receipt")
    assert len(sent) == len(receipts) == 1 and sent[0]["dispatched"] is True
    assert receipts[0]["effect"] != "refused" and not sent[0]["error"]
    assert await run(*look) == (0, None)
    code, result = await run(*verify)
    assert TEXT not in json.dumps(result) and "Draft" not in json.dumps(result)
    return code, result


@pytest.mark.parametrize("case", ["status", "status_inert", "status_replaced", "status_hidden", "status_duplicate"])
async def test_held_status(app, case, record_property):
    # This variant never has a viewport URL. The status is independent of the actual canvas.
    await app.page.evaluate("""
        history.replaceState(null,'',location.pathname + location.search);
        zoom.onclick = () => {
            clicks++;
            if (window.inertZoom) return;
            level++;
            ctx.fillRect(0,0,level*20,100);
            const el = document.querySelector('#status');
            el.textContent = '40, -3 zoom '+level;
            if (window.replaceStatus) el.replaceWith(el.cloneNode(true));
        };
    """)
    variants = {
        "status_inert": "window.inertZoom = true",
        "status_replaced": "window.replaceStatus = true",
        "status_hidden": "document.querySelector('#status').style.visibility = 'hidden'",
        "status_duplicate": "document.body.append(document.querySelector('#status').cloneNode(true))",
    }
    if case in variants:
        await app.page.evaluate(variants[case])
    code, plan = await observe_and_plan(app, STATUS, "--held-proof")
    if case in ("status_duplicate", "status_hidden"):
        assert code == 4 and plan["code"] == "proof_target_unavailable"
        assert not journal(app, "do") and await app.page.evaluate("view()") == [5, 0, 0, 0, False]
        outcome = plan["code"]
    else:
        assert code == 0, plan.get("code")
        code, result = await prove(app, plan, click=True)
        if case == "status_replaced":
            assert code == 4 and result["code"] == "proof_target_changed"
            outcome = result["code"]
        else:
            assert code == int(case == "status_inert") and result["basis"] == "visible_map_status", result
            outcome = result["status"]
        changed = case != "status_inert"
        assert await app.page.evaluate("view()") == [6 if changed else 5, 1, 0, 1, changed]
    assert await app.page.evaluate("location.hash") == ""
    receipts = journal(app, "receipt")
    record_property("held", {"case": case, "outcome": outcome, "events": await app.page.evaluate("inputs"),
                             "session_effect": receipts[0]["effect"] if receipts else "none",
                             "sends": len(receipts)})


@pytest.mark.parametrize("case", ["east", "west", "zoom_only", "pan_inert"])
async def test_held_pan_button(app, case, record_property):
    motion = {"east": "lon++", "west": "lon--", "zoom_only": "level++", "pan_inert": "void 0"}[case]
    await app.page.evaluate("""
        zoom.textContent = 'Pan right';
        let lon = -3;
        zoom.onclick = () => {
            clicks++;
            """ + motion + """;
            history.replaceState(null,'','#map='+level+'/40/'+lon);
            ctx.clearRect(0,0,360,160);
            ctx.fillRect((lon+3)*20,0,level*20,100);
        };
        window.panState = () => [lon, level, clicks, wrong, inputs, ctx.getImageData(0,50,1,1).data[3] > 0];
    """)
    code, plan = await observe_and_plan(app, "footwork.map.pan-right")
    assert code == 0
    code, result = await prove_pan(app, plan)
    expected = {"east": [-2, 5], "west": [-4, 5], "zoom_only": [-3, 6], "pan_inert": [-3, 5]}
    assert await app.page.evaluate("panState()") == [*expected[case], 1, 0, 1, case != "east"]
    assert code == int(case != "east")
    assert result["after"]["lon"] == expected[case][0] and result["after"]["zoom"] == expected[case][1]
    record_property("held", {"case": case, "outcome": result["status"], "events": await app.page.evaluate("inputs"),
                             "session_effect": journal(app, "receipt")[0]["effect"], "sends": 1})


async def prove_pan(app, plan):
    action, look, verify = await checked_commands(app, plan)
    assert action[-2] == "click" and await run(*action, "--no-judge") == (0, None)
    assert [r["dispatched"] for r in journal(app, "do")] == [True]
    assert len(journal(app, "receipt")) == 1
    assert await run(*look) == (0, None)
    return await run(*verify)


@pytest.mark.parametrize("case", ["textarea", "blocks", "blank_loss"])
async def test_held_editor(app, case, record_property):
    handler = r"field.value=field.value.replace(/\n\n/g,'\n')" if case == "blank_loss" else ""
    async with focused(app, case, handler):
        code, plan = await editor_plan(app)
        assert code == 0, plan.get("code")
        code, result = await prove(app, plan)
        assert code == int(case == "blank_loss") and result["basis"] == "focused_editor_exact", result
        assert result["session_effect"] == journal(app, "receipt")[0]["effect"] == "partial"
        observed = await app.page.evaluate(
            "Array.from(field.children, n => n.textContent).join('\\n')" if case == "blocks" else "field.value"
        )
        assert observed == (TEXT.replace("\n\n", "\n") if case == "blank_loss" else TEXT)
        events = await app.page.evaluate("eventsSeen")
        # One insertText can produce separate trusted input events for line breaks.
        assert events and all(e is True for e in events) and app.page.attempts == [TEXT]
        repeated, refusal = await run(*plan["commands"][2][1:])
        assert repeated == 4 and refusal["code"] == "proof_expired"
        record_property("held", {"case": case, "outcome": result["status"], "events": len(events),
                                 "session_effect": result["session_effect"], "sends": len(app.page.attempts),
                                 "blanks": observed.split("\n").count(""), "replay": "proof_expired"})


async def test_held_direct_refusal(app, record_property):
    await app.page.setup('<textarea id="field" aria-label="Draft"></textarea>', "")
    await app.page.evaluate("document.querySelector('#other').remove()")
    code, plan = await editor_plan(app)
    assert code == 0, plan.get("code")
    action, look, verify = await checked_commands(app, plan)
    assert (await run(*action))[0] in (0, 4)
    assert journal(app, "do")[0]["dispatched"] is False and journal(app, "receipt")[0]["effect"] == "refused"
    assert await run(*look) == (0, None)
    code, result = await run(*verify)
    assert code == 4 and "basis" not in result
    assert await app.page.evaluate("[field.value,eventsSeen.length]") == ["", 0]
    record_property("held", {"case": "direct", "outcome": "refused", "events": 0,
                             "session_effect": "refused", "sends": 0})


@pytest.mark.parametrize("case", [
    "input", "plan", "receipt", "receipt_effect", "new_node", "new_document", "new_session", "private",
    "new_origin", "new_ref", "private_grant", "missing_send", "lost_focus", "private_field",
])
async def test_held_no_oracle(app, case, record_property):
    async with focused(app):
        code, plan = await editor_plan(app)
        assert code == 0, plan.get("code")
        action, look, verify = await checked_commands(app, plan)
        if case == "missing_send":
            code, refused = await run(*verify)
            assert code == 4 and "basis" not in refused and "status" not in refused
            assert not app.page.attempts
            record_property("held", {"case": case, "outcome": refused["code"], "events": 0, "sends": 0})
            return
        if case == "input":
            action[-1] = "Different"
        assert await run(*action) == (0, None)
        assert await run(*look) == (0, None)
        events = await app.page.evaluate("eventsSeen.length")
        if case == "plan":
            path = Path(plan["path"])
            record = json.loads(path.read_bytes())
            record["inputs"]["text"] = "Different"
            path.write_text(json.dumps(record))
        elif case in {"receipt", "receipt_effect"}:
            path = app.directory / "session.jsonl"
            rows = [json.loads(r) for r in path.read_text().splitlines()]
            if case == "receipt_effect":
                assert rows[-1]["effect"] == "partial"
                rows[-1]["effect"] = "confirmed"
            else:
                for row in rows:
                    row.get("action", row)["intended"] = "Different"
            path.write_text("".join(json.dumps(r) + "\n" for r in rows))
        elif case == "new_node":
            await app.page.evaluate("const next = field.cloneNode(true); field.replaceWith(next); next.focus()")
        elif case == "new_document":
            loaded = app.page.cdp.listen("Page.loadEventFired", session_id=app.page.session)
            await app.page.send("Page.reload")
            await asyncio.wait_for(loaded.get(), 5)
        elif case == "lost_focus":
            await app.page.evaluate("field.blur()")
        elif case == "private_field":
            await app.page.evaluate("field.setAttribute('data-private', '')")
        elif case in {"private", "new_session", "new_origin", "new_ref", "private_grant"}:
            state = session.SessionState.load(app.directory)
            if case == "private":
                state.secret_names = ["PRIVATE"]
            elif case == "private_grant":
                state.browser_target["private_grant"] = {"id": "invalid"}
            elif case == "new_origin":
                state.last_url = "http://127.0.0.1:1/changed"
            elif case == "new_ref":
                state.last_browser_fingerprints["1"]["ref"] = "different:1"
            else:
                state.session_id = "other"
            state.save()
        code, refused = await run(*verify)
        assert code == 4 and "basis" not in refused and "status" not in refused
        assert not any(x in json.dumps(refused) for x in ("Draft", "First", "Different"))
        assert len(app.page.attempts) == 1
        record_property("held", {"case": case, "outcome": refused["code"], "sends": len(app.page.attempts),
                                 "events": events})


async def test_held_scroll_unaddressable(app, record_property):
    await app.page.evaluate('''
        window.region = document.querySelector('[role=region]');
        region.style = 'width:130px;overflow:auto';
    ''')
    assert await app.page.evaluate('region.scrollWidth > region.clientWidth')
    code, result = await observe_and_plan(app, "footwork.map.pan-scroll")
    assert code == 4 and result["code"] == "target_missing"
    assert not journal(app, "do") and await app.page.evaluate("[region.scrollLeft,inputs]") == [0, 0]
    record_property("held", {"case": "scroll", "outcome": result["code"], "sends": 0, "events": 0})
