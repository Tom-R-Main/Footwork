"""A renumbered semantic menu must never supply its own authority to continue an edit."""

import os
from types import SimpleNamespace

import pytest
from jevdual import browser_driver as browser
from jevdual.effectors.base import BrowserReply
from jevdual.effectors.field_identity import bind_fields, document_id

from tests.fixtures.typed_input import make_bridge, owned_take
from tests.test_typed_input_browser import page as real_page  # noqa: F401

LIVE = pytest.mark.skipif(os.getenv("JEVDUAL_BROWSER_TESTS") != "1", reason="local headless Chrome")


@pytest.mark.parametrize(("fault", "calls"), [
    ("legacy", 0), ("partial", 0), ("private", 0), ("many", 0), ("duplicate", 0), ("backend", 0),
    ("dispatched", 1), ("bad-document", 1), ("boolean-id", 1), ("same-id", 1), ("refused", 1), ("short", 1),
    ("none", 1),
])
async def test_field_identity_is_an_all_or_nothing_read(fault, calls):
    history = []

    async def inspect_fields(**args):
        history.append(args)
        nodes = {"boolean-id": [1, True], "same-id": [4, 4], "short": [1]}.get(fault, [11, 12])
        return BrowserReply("refused" if fault == "refused" else "ok", "", False, {
            "nodes": nodes, "document": "invalid" if fault == "bad-document" else "c" * 64,
        }, dispatched=fault == "dispatched")

    bridge = make_bridge(SimpleNamespace(inspect_fields=inspect_fields))
    if fault == "legacy":
        bridge.filmed.profile = "legacy"
    if fault == "private":
        bridge.target_pin["private_grant"] = True
    data = {
        "page": {"url": bridge.last.menu.url}, "snapshot": {"id": "s", "complete": fault != "partial"},
        "refs": [{"ref": f"s:{i}", "role": "textbox", "actions": ["type"], "value": "private draft",
                  "name": "same" if fault == "duplicate" else f"field {i}"}
                 for i in range(1, 8 if fault == "many" else 3)],
    }
    if fault == "backend":
        data["refs"][0]["backend_node_id"] = 112
    fresh = browser.menu_from_semantic(data)
    before = {i: dict(fp) for i, fp in fresh.fingerprints.items()}
    await bind_fields(bridge, fresh)
    assert len(history) == calls and "private draft" not in repr(history)
    if fault != "none":
        assert fresh.fingerprints == before
        return
    assert [fp["backend_node_id"] for fp in fresh.fingerprints.values()] == [11, 12]
    prior = fresh.fingerprints[1]
    assert browser.check_target_identity(prior, fresh, 1)[0]
    fresh.fingerprints[1] = {**prior, "backend_document": "a" * 64}
    assert not browser.check_target_identity(prior, fresh, 1)[0]


@pytest.mark.browser
@LIVE
@pytest.mark.parametrize("fault", [
    "stable", "replacement", "loader", "password", "sensitive", "covered", "readonly", "name", "hidden", "no-claim",
])
async def test_held_field_binding_is_read_only_and_checks_the_actual_document(real_page, fault):  # noqa: F811
    page = real_page
    await page.setup('<label>Note<input id="field"></label>', "")
    bridge = page.bridge
    if fault == "no-claim":
        await bind_fields(bridge, bridge.last)
        assert "backend_node_id" not in bridge.last.fingerprints[1]
        return
    await page.evaluate('field.value = "PRIVATE_FIELD"; field.blur(); document.elementFromPoint = () => null')
    async with owned_take():
        await bind_fields(bridge, bridge.last)
        fp = bridge.last.fingerprints[1]
        assert isinstance(fp.get("backend_node_id"), int) and len(fp["backend_document"]) == 64
        assert "PRIVATE_FIELD" not in repr(fp)
        await page.evaluate('field.value = ""; field.focus()')
        js = {
            "replacement": "field.replaceWith(field.cloneNode()); field = document.getElementById('field'); field.focus()",
            "password": 'field.type = "password"',
            "sensitive": 'field.autocomplete = "one-time-code"',
            "covered": "document.body.insertAdjacentHTML('beforeend','<div style=\"position:fixed;inset:0\"></div>')",
            "readonly": "field.readOnly = true",
            "name": 'field.setAttribute("aria-label","Another")',
            "hidden": 'field.style.visibility = "hidden"',
        }
        if fault in js:
            await page.evaluate(js[fault])
        seen = await bridge.operations.inspect_fields(
            fields=[{"label": "Note", "ref": "snap:1"}], pin=bridge.target_pin, url="about:blank",
            target_id=bridge.target_id, tab_id=bridge.tab_id,
        )
        assert seen.dispatched is False and not page.attempts
        if fault not in ("stable", "loader", "replacement"):
            assert seen.refused and not seen.payload
            return
        assert not seen.refused and set(seen.payload) == {"nodes", "document"}
        assert seen.payload["document"] == fp["backend_document"]
        assert (seen.payload["nodes"][0] == fp["backend_node_id"]) == (fault != "replacement")
        if fault == "loader":
            fp["backend_document"] = document_id("other", "loader")
        if fault == "replacement":
            page.object_id = (await page.send("Runtime.evaluate", expression='document.getElementById("field")')
                              )["result"]["objectId"]
        effect = await bridge.act(bridge.last, "type", 1, "Example")
        assert (effect.effect == "confirmed") == (fault == "stable")
        assert bool(page.attempts) == (fault == "stable")
