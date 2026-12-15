"""Offline contract tests for direct CDP filmed locate and exact under-pointer click.

Exercises CdpBrowserOperations.locate() and CdpBrowserOperations.click(..., filmed_point=...)
against fake CDP connections and runs LOCATE_NODE / FILMED_CLICK in Node on stand-in DOM trees.
No browser, desktop input, network, or credentials are used.
"""

from __future__ import annotations

import asyncio
import json
import math
import shutil
import subprocess
from dataclasses import replace
from types import SimpleNamespace

import pytest
from jevdual.browser_driver import BrowserBridge, located_rect, menu_from_semantic
from jevdual.effectors.cdp.click import ACTIVATE, MARK_DOCUMENT, ROUTE, button_targets
from jevdual.effectors.cdp.filmed import (
    FILMED_CLICK,
    FILMED_ROUTE,
    LOCATE_NODE,
    border_center,
    build_locate_block,
    filmed_targets,
    parse_point,
    viewport_scale,
)
from jevdual.effectors.cdp.operations import CdpBrowserOperations, RefBinding
from jevdual.effectors.cdp.transport import CdpClosed, CdpError, CdpUnknownOutcome
from jevdual.filmed import Filmed

# ---- helpers


def _dom_button(
    *,
    tag: str = "BUTTON",
    attrs: dict[str, str] | None = None,
    text: str = "Open",
    children: list[dict] | None = None,
    backend_id: int = 10,
    in_shadow: bool = False,
) -> dict:
    el = {
        "nodeType": 1,
        "nodeName": tag,
        "backendNodeId": backend_id,
        "attributes": [x for pair in (attrs if attrs is not None else {"type": "button", "id": "go"}).items() for x in pair],
        "children": children if children is not None else [{"nodeType": 3, "nodeName": "#text", "nodeValue": text}],
    }
    if in_shadow:
        host = {
            "nodeType": 1,
            "nodeName": "DIV",
            "backendNodeId": 9,
            "attributes": [],
            "children": [],
            "shadowRoots": [{"nodeType": 11, "nodeName": "#document-fragment", "shadowRootType": "open", "children": [el]}],
        }
        body = {"nodeType": 1, "nodeName": "BODY", "attributes": [], "children": [host]}
    else:
        body = {"nodeType": 1, "nodeName": "BODY", "attributes": [], "children": [el]}
    html = {"nodeType": 1, "nodeName": "HTML", "attributes": [], "children": [body]}
    return {"root": {"nodeType": 9, "nodeName": "#document", "children": [html]}}


def _filmed_target(doc: dict | None = None, *, role: str = "button", name: str = "Open", actions: list[str] | None = None):
    return filmed_targets(
        doc or _dom_button(),
        [{"ref": "s:1", "role": role, "name": name, "actions": ["click"] if actions is None else actions}],
        {"s:1": 10},
    )


def _locate_js_ok(point: tuple[float, float] | None = None, **overrides) -> dict:
    value = {
        "status": "ok",
        "rect": [40.0, 100.0, 80.0, 30.0],
        "hit": "target",
        "cursor": "pointer",
        "inner": [800.0, 600.0],
        "clipped": False,
        "transformed": False,
        "visibility": "visible",
        "focus": [False, True],
        "point": [point[0], point[1], "target", "pointer"] if point is not None else None,
    }
    value.update(overrides)
    return {"result": {"value": value}}


def _box_model(cx: float = 80.0, cy: float = 115.0, w: float = 80.0, h: float = 30.0) -> dict:
    x0, y0 = cx - w / 2.0, cy - h / 2.0
    x1, y1 = cx + w / 2.0, cy + h / 2.0
    return {"model": {"border": [x0, y0, x1, y0, x1, y1, x0, y1]}}


def _metrics(zoom: float = 1.0, scale: float = 1.0) -> dict:
    return {"cssVisualViewport": {"pageX": 0.0, "pageY": 0.0, "clientWidth": 800.0, "clientHeight": 600.0,
                                  "zoom": zoom, "scale": scale}}


class FakeConn:
    def __init__(self, *, locate_reply=None, click_reply=None, metrics=None, box_model=None):
        self.locate_reply = locate_reply
        self.click_reply = (
            {"result": {"value": {"complete": True, "stopped": None, "count": 11, "last": "click",
                                  "retargeted": False, "unfocused": False}}}
            if click_reply is None else click_reply
        )
        self.metrics = _metrics() if metrics is None else metrics
        self.box_model = _box_model() if box_model is None else box_model
        self.sent: list[tuple[str, dict | None, dict]] = []
        self.listeners: list[tuple[str, str | None, asyncio.Queue]] = []
        self.frame_id = "frame"
        self.loader_id = "loader"
        self.loader_after_call: str | None = None
        self.resolve_error: BaseException | None = None
        self.box_error: BaseException | None = None
        self.metrics_error: BaseException | None = None
        self.entered = asyncio.Event()
        self.release: asyncio.Event | None = None
        self.cleanup_entered = asyncio.Event()
        self.hang_cleanup = False

    def listen(self, method: str, *, session_id: str | None = None) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue()
        self.listeners.append((method, session_id, q))
        return q

    def unlisten(self, queue: asyncio.Queue) -> None:
        self.listeners = [entry for entry in self.listeners if entry[2] is not queue]

    def emit(self, method: str, params: dict, *, session_id: str | None = None) -> None:
        for name, sid, q in self.listeners:
            if name == method and sid in (None, session_id):
                q.put_nowait(params)

    async def send(self, method: str, params: dict | None = None, **kwargs):
        self.sent.append((method, params, kwargs))
        if method == "Target.getTargets":
            return {"targetInfos": [{"type": "page", "targetId": "tab", "browserContextId": "ctx"}]}
        if method == "Page.getFrameTree":
            return {"frameTree": {"frame": {"id": self.frame_id, "loaderId": self.loader_id}}}
        if method == "DOM.describeNode":
            return {"node": {"backendNodeId": 10}}
        if method == "DOM.resolveNode":
            if self.resolve_error is not None:
                raise self.resolve_error
            return {"object": {"objectId": "obj-1", "subtype": "node"}}
        if method == "DOM.getBoxModel":
            if self.box_error is not None:
                raise self.box_error
            return self.box_model
        if method == "Page.getLayoutMetrics":
            if self.metrics_error is not None:
                raise self.metrics_error
            return self.metrics
        if method == "Runtime.releaseObject":
            if self.hang_cleanup:
                self.cleanup_entered.set()
                await asyncio.Event().wait()
            return {}
        if method == "Runtime.callFunctionOn":
            fn = (params or {}).get("functionDeclaration")
            if fn == MARK_DOCUMENT:
                return {"result": {"value": {"status": "document_marked", "token": params["arguments"][1]["value"]}}}
            if fn == LOCATE_NODE:
                if self.loader_after_call is not None:
                    self.loader_id = self.loader_after_call
                if isinstance(self.locate_reply, BaseException):
                    raise self.locate_reply
                if self.locate_reply is not None:
                    return self.locate_reply
                args = params.get("arguments") or []
                pt = (args[2]["value"], args[3]["value"]) if len(args) >= 4 else None
                return _locate_js_ok(pt)
            if fn == FILMED_CLICK:
                self.entered.set()
                if self.release is not None:
                    await self.release.wait()
                if isinstance(self.click_reply, BaseException):
                    raise self.click_reply
                return self.click_reply
            if fn == ACTIVATE:
                return {"result": {"value": {"status": "invoked"}}}
        return {}

    async def close(self):
        pass


def _ops(conn: FakeConn, *, doc: dict | None = None, actions: tuple[str, ...] = ("click",), with_filmed: bool = True):
    chrome = SimpleNamespace(pid=42, incarnation=7.0, alive=lambda: True)
    ops = CdpBrowserOperations(chrome, conn)
    ops._contexts["tab"] = "ctx"
    ops._sessions["tab"] = "session"
    d = doc or _dom_button()
    ft = _filmed_target(d, actions=list(actions)).get(10) if with_filmed else None
    bt = button_targets(d, [{"ref": "s:1", "name": "Open", "role": "button", "actions": list(actions)}], {"s:1": 10}).get(10)
    ops._refs["s:1"] = RefBinding(
        7.0, "ctx", "tab", "session", "frame", "loader", 10, 99, bt, "doc-token", actions, ft
    )
    return ops


def _filmed_click_calls(conn: FakeConn) -> list[dict]:
    return [p for m, p, _ in conn.sent if m == "Runtime.callFunctionOn" and (p or {}).get("functionDeclaration") == FILMED_CLICK]


# ---- pure helper unit tests


@pytest.mark.parametrize("raw,expected", [
    ((10, 20), (10.0, 20.0)),
    ([12.5, -3.25], (12.5, -3.25)),
    ({"x": 0, "y": 4.5}, (0.0, 4.5)),
])
def test_parse_point_accepts_finite_pairs_and_mappings(raw, expected):
    assert parse_point(raw) == expected


@pytest.mark.parametrize("bad", [
    None, "10,20", 42, (1,), (1, 2, 3), (True, 2), (1, False),
    (math.nan, 1), (1, math.inf), (-math.inf, 0), {"x": 1}, {"y": 2}, {"x": "1", "y": 2}, {"x": True, "y": 2},
])
def test_parse_point_rejects_malformed_values(bad):
    assert parse_point(bad) is None


def test_border_center_and_viewport_scale_reject_malformed_and_bool_values():
    assert border_center(_box_model(80.0, 115.0)) == (80.0, 115.0)
    assert border_center({"model": {"content": [0, 0, 10, 0, 10, 20, 0, 20]}}) == (5.0, 10.0)
    assert border_center({"model": {"border": [0, 0, True, 0, 10, 20, 0, 20]}}) is None
    assert border_center({"model": {"border": [0, 0, 10]}}) is None
    assert viewport_scale(_metrics(1.0, 1.0)) == (1.0, 1.0)
    assert viewport_scale({"cssVisualViewport": {"zoom": True, "scale": 1.0}}) == (None, 1.0)
    assert viewport_scale({"cssVisualViewport": {"zoom": math.nan, "scale": 1.0}}) == (None, 1.0)


def test_filmed_targets_bounds_and_eligibility():
    nested_span = _dom_button(
        attrs={"type": "button", "aria-label": "Orders"},
        children=[{"nodeType": 1, "nodeName": "SPAN", "attributes": [], "children": [{"nodeType": 3, "nodeValue": "02"}]},
                  {"nodeType": 3, "nodeValue": "Orders"}],
    )
    ft = _filmed_target(nested_span, name="Orders")[10]
    assert ft.argument()["text"] == "02Orders" and ft.argument()["aria_label"] == "Orders" and ft.argument()["check_text"] is True

    text_input = _dom_button(tag="INPUT", attrs={"type": "text", "name": "city", "placeholder": "City"}, children=[])
    ft_input = _filmed_target(text_input, role="textbox", name="City", actions=["type"])[10]
    assert ft_input.argument()["check_text"] is False and ft_input.argument()["check_pseudo"] is False

    shadow_btn = _dom_button(in_shadow=True)
    ft_shadow = _filmed_target(shadow_btn)[10]
    assert ft_shadow.argument()["in_shadow"] is True

    # Disqualified controls: aria-labelledby, control char, oversized text, disabled, upload-only
    assert _filmed_target(_dom_button(attrs={"type": "button", "aria-labelledby": "ext"})) == {}
    assert _filmed_target(_dom_button(text="Op\u200ben")) == {}
    assert _filmed_target(_dom_button(text="x" * 9000)) == {}
    assert _filmed_target(_dom_button(attrs={"type": "button", "aria-disabled": "true"})) == {}
    assert _filmed_target(_dom_button(), actions=["upload"]) == {}


def test_build_locate_block_matches_browser_bridge_located_rect():
    block = build_locate_block(
        _locate_js_ok((75.0, 112.0))["result"]["value"],
        (80.0, 115.0),
        _metrics(1.0, 1.0),
        expected_point=(75.0, 112.0),
    )
    assert type(block) is dict
    rect, why = located_rect(block, (75.0, 112.0))
    assert rect == (40.0, 100.0, 80.0, 30.0) and why == ""
    # Mismatched returned point is withheld so located_rect refuses
    bad = build_locate_block(
        _locate_js_ok((99.0, 99.0))["result"]["value"],
        (80.0, 115.0),
        _metrics(1.0, 1.0),
        expected_point=(75.0, 112.0),
    )
    assert bad["point"] is None
    assert located_rect(bad, (75.0, 112.0))[0] is None


# ---- locate() contract tests


def test_locate_succeeds_without_mutating_or_clearing_refs():
    async def run():
        conn = FakeConn()
        ops = _ops(conn)
        r1 = await ops.locate(target_id=ops.browser_id, tab_id="tab", ref="s:1")
        r2 = await ops.locate(target_id=ops.browser_id, tab_id="tab", ref="s:1", point=(75.0, 112.0))
        assert r1.status == "ok" and r1.dispatched is False
        assert r2.status == "ok" and r2.dispatched is False
        assert "s:1" in ops._refs  # locate must preserve refs for the subsequent click
        assert located_rect(r1.payload["locate"])[0] == (40.0, 100.0, 80.0, 30.0)
        assert located_rect(r2.payload["locate"], (75.0, 112.0))[0] == (40.0, 100.0, 80.0, 30.0)
        methods = [m for m, _, _ in conn.sent]
        assert not any(m.startswith("Input.") for m in methods)
        assert "DOM.scrollIntoViewIfNeeded" not in methods
        assert "Page.bringToFront" not in methods
        assert "DOM.focus" not in methods
        assert methods.count("Runtime.releaseObject") == 2

    asyncio.run(run())


def test_locate_refuses_malformed_point_before_touching_cdp():
    async def run():
        conn = FakeConn()
        ops = _ops(conn)
        reply = await ops.locate(target_id=ops.browser_id, tab_id="tab", ref="s:1", point=(math.nan, 10.0))
        assert reply.refused and reply.refusal.code == "invalid_point" and reply.dispatched is False
        assert conn.sent == []

    asyncio.run(run())


@pytest.mark.parametrize("js_reply,expected_code", [
    ({"result": {"value": {"status": "refused", "code": "document_changed"}}}, "document_changed"),
    ({"result": {"value": {"status": "refused", "code": "frame_mismatch"}}}, "frame_mismatch"),
    ({"result": {"value": {"status": "refused", "code": "stale_ref"}}}, "stale_ref"),
])
def test_locate_refuses_typed_on_isolated_world_guards(js_reply, expected_code):
    async def run():
        conn = FakeConn(locate_reply=js_reply)
        ops = _ops(conn)
        reply = await ops.locate(target_id=ops.browser_id, tab_id="tab", ref="s:1")
        assert reply.refused and reply.refusal.code == expected_code and reply.dispatched is False
        assert any(m == "Runtime.releaseObject" for m, _, _ in conn.sent)

    asyncio.run(run())


def test_locate_refuses_when_loader_changes_mid_locate():
    async def run():
        conn = FakeConn()
        conn.loader_after_call = "loader-2"
        ops = _ops(conn)
        reply = await ops.locate(target_id=ops.browser_id, tab_id="tab", ref="s:1")
        assert reply.refused and reply.refusal.code == "document_changed" and reply.dispatched is False

    asyncio.run(run())


def test_locate_refuses_on_session_faults_and_missing_marker():
    async def run():
        conn = FakeConn()
        ops = _ops(conn)
        ops._refs["s:1"] = replace(ops._refs["s:1"], document_token=None)
        r_doc = await ops.locate(target_id=ops.browser_id, tab_id="tab", ref="s:1")
        assert r_doc.refused and r_doc.refusal.code == "document_unavailable" and r_doc.dispatched is False

        conn2 = FakeConn()
        ops2 = _ops(conn2)
        ops2._ensure_session_listeners("session")
        conn2.emit("Page.javascriptDialogOpening", {"type": "alert"}, session_id="session")
        r_dlg = await ops2.locate(target_id=ops2.browser_id, tab_id="tab", ref="s:1")
        assert r_dlg.refused and r_dlg.refusal.code == "javascript_dialog_blocking" and r_dlg.dispatched is False

        conn3 = FakeConn(locate_reply=CdpClosed("closed"))
        ops3 = _ops(conn3)
        r_closed = await ops3.locate(target_id=ops3.browser_id, tab_id="tab", ref="s:1")
        assert r_closed.refused and r_closed.refusal.code == "browser_connection_closed" and r_closed.dispatched is False

    asyncio.run(run())


# ---- filmed click() contract tests


def test_filmed_click_delivers_exact_point_and_consumes_refs():
    async def run():
        conn = FakeConn()
        ops = _ops(conn)
        reply = await ops.click(
            target_id=ops.browser_id, tab_id="tab", ref="s:1", input_route="dom_event", filmed_point=(75.25, 112.5)
        )
        assert reply.status == "ok" and reply.dispatched is True and reply.route == FILMED_ROUTE
        assert reply.text.startswith("dispatched synthetic DOM click on s:1 in tab;")
        assert not ops._refs and not ops._click_unknown
        calls = _filmed_click_calls(conn)
        assert len(calls) == 1
        assert calls[0]["arguments"][1:] == [
            {"value": ops._document_key},
            {"value": "doc-token"},
            {"value": 75.25},
            {"value": 112.5},
        ]
        methods = [m for m, _, _ in conn.sent]
        assert not any(m.startswith("Input.") for m in methods)
        assert "DOM.scrollIntoViewIfNeeded" not in methods
        assert "Page.bringToFront" not in methods
        assert "DOM.focus" not in methods
        # Ref is consumed; second call refuses stale_ref with nothing sent
        again = await ops.click(
            target_id=ops.browser_id, tab_id="tab", ref="s:1", input_route="dom_event", filmed_point=(75.25, 112.5)
        )
        assert again.refused and again.refusal.code == "stale_ref" and again.dispatched is False
        assert len(_filmed_click_calls(conn)) == 1

    asyncio.run(run())


def test_filmed_click_pre_send_validation_refusals_send_nothing():
    async def run():
        # Non-dom_event route
        conn = FakeConn()
        ops = _ops(conn)
        r = await ops.click(target_id=ops.browser_id, tab_id="tab", ref="s:1", input_route="trusted", filmed_point=(10, 10))
        assert r.refused and r.refusal.code == "browser_route_unqualified" and r.dispatched is False
        assert _filmed_click_calls(conn) == []

        # Malformed point
        r = await ops.click(target_id=ops.browser_id, tab_id="tab", ref="s:1", input_route="dom_event", filmed_point=(True, 10))
        assert r.refused and r.refusal.code == "invalid_filmed_point" and r.dispatched is False
        assert _filmed_click_calls(conn) == []

        # Non-unit zoom/scale
        conn_zoom = FakeConn(metrics=_metrics(zoom=1.25, scale=1.0))
        ops_zoom = _ops(conn_zoom)
        r = await ops_zoom.click(target_id=ops_zoom.browser_id, tab_id="tab", ref="s:1", input_route="dom_event", filmed_point=(75, 112))
        assert r.refused and r.refusal.code == "viewport_scale_mismatch" and r.dispatched is False
        assert _filmed_click_calls(conn_zoom) == [] and "s:1" in ops_zoom._refs

        # Undeclared action (upload-only)
        conn_up = FakeConn()
        ops_up = _ops(conn_up, actions=("upload",), with_filmed=False)
        r = await ops_up.click(target_id=ops_up.browser_id, tab_id="tab", ref="s:1", input_route="dom_event", filmed_point=(75, 112))
        assert r.refused and r.refusal.code == "browser_action_unavailable" and r.dispatched is False
        assert _filmed_click_calls(conn_up) == []

        # Unbounded target identity (e.g. aria-labelledby)
        conn_unb = FakeConn()
        ops_unb = _ops(conn_unb, actions=("click",), with_filmed=False)
        r = await ops_unb.click(target_id=ops_unb.browser_id, tab_id="tab", ref="s:1", input_route="dom_event", filmed_point=(75, 112))
        assert r.refused and r.refusal.code == "browser_mutation_unqualified" and r.dispatched is False
        assert _filmed_click_calls(conn_unb) == []

    asyncio.run(run())


@pytest.mark.parametrize("stopped,hidden,expected_code", [
    ("document_changed", False, "document_changed"),
    ("frame_mismatch", False, "frame_mismatch"),
    ("detached", False, "stale_ref"),
    ("document_hidden", False, "document_hidden"),
    ("target_disabled", False, "target_disabled"),
    ("target_hidden", False, "target_hidden"),
    ("target_changed", False, "target_changed"),
    ("invalid_filmed_point", False, "invalid_filmed_point"),
    ("not_under_pointer", False, "not_under_pointer"),
    ("not_under_pointer", True, "pointer_hidden"),
])
def test_filmed_click_zero_event_stops_report_not_sent_and_clear_unknown_latch(stopped, hidden, expected_code):
    async def run():
        conn = FakeConn(click_reply={"result": {"value": {
            "complete": False, "stopped": stopped, "count": 0, "last": "", "retargeted": False, "hidden": hidden,
        }}})
        ops = _ops(conn)
        reply = await ops.click(target_id=ops.browser_id, tab_id="tab", ref="s:1", input_route="dom_event", filmed_point=(75, 112))
        assert reply.refused and reply.refusal.code == expected_code
        assert reply.dispatched is False and reply.refusal.delivery == "not_sent"
        assert reply.refusal.message.startswith("no event was sent:")
        assert not ops._click_unknown

    asyncio.run(run())


def test_filmed_click_hover_only_partial_and_unfocused_accounting_through_bridge():
    async def run():
        async def drive(click_reply):
            conn = FakeConn(click_reply=click_reply)
            ops = _ops(conn)
            bridge = BrowserBridge(None, 42, 0, operations=ops)
            bridge.target_id, bridge.tab_id = ops.browser_id, "tab"
            bridge.filmed = Filmed(window=(0.0, 0.0, 800.0, 600.0), content=(0.0, 0.0, 800.0, 600.0))
            bridge.scene = lambda *a, **kw: None
            bridge.filmed.approach = lambda frame, label: asyncio.sleep(0)  # type: ignore[method-assign]
            bridge.filmed.pointer = lambda: asyncio.sleep(0, result=(80.0, 115.0))  # type: ignore[method-assign]
            bridge.filmed.held = lambda at=None: asyncio.sleep(0)  # type: ignore[method-assign]
            bridge.last = menu_from_semantic({
                "status": "ok",
                "page": {"url": "http://127.0.0.1/test"},
                "snapshot": {"id": "s", "complete": True},
                "refs": [{"ref": "s:1", "role": "button", "name": "Open", "actions": ["click"]}],
            })
            return await bridge.act(bridge.last, "click", 1), ops

        # Hover-only stop -> refused, dispatched=True (hover events ran), delivery=hover_only
        eff_hover, ops_hover = await drive({"result": {"value": {
            "complete": False, "stopped": "left_pointer", "count": 2, "last": "pointerenter",
            "retargeted": False, "hidden": False,
        }}})
        assert eff_hover.effect == "refused" and eff_hover.dispatched is True and eff_hover.delivery == "hover_only"
        assert "no press or click was sent" in eff_hover.summary and not ops_hover._click_unknown

        # Post-press stop -> unverifiable with click_stopped_after_press mark
        eff_press, ops_press = await drive({"result": {"value": {
            "complete": False, "stopped": "left_pointer", "count": 8, "last": "mousedown",
            "retargeted": False, "hidden": False,
        }}})
        assert eff_press.effect == "unverifiable" and eff_press.dispatched is True
        assert "click_stopped_after_press" in eff_press.evidence and not ops_press._click_unknown

        # Detached on hover -> unverifiable with click_stopped_before_press mark
        eff_det, ops_det = await drive({"result": {"value": {
            "complete": False, "stopped": "detached", "count": 3, "last": "mouseover",
            "retargeted": False, "hidden": False,
        }}})
        assert eff_det.effect == "unverifiable" and eff_det.dispatched is True
        assert "click_stopped_before_press" in eff_det.evidence and not ops_det._click_unknown

        # Completed without focusing outer container -> focus_not_given note
        eff_unfoc, ops_unfoc = await drive({"result": {"value": {
            "complete": True, "stopped": None, "count": 11, "last": "click",
            "retargeted": False, "unfocused": True,
        }}})
        assert eff_unfoc.effect == "unverifiable" and eff_unfoc.dispatched is True
        assert "focus_not_given" in eff_unfoc.evidence and eff_unfoc.route == FILMED_ROUTE
        assert not ops_unfoc._click_unknown

    asyncio.run(run())


@pytest.mark.parametrize("bad_result", [
    {"result": {"value": {"complete": True, "stopped": None, "count": 0, "last": "click"}}},
    {"result": {"value": {"complete": False, "stopped": "left_pointer", "count": 1, "last": "bogus"}}},
    {"result": {"value": {"complete": True, "stopped": None, "count": 11, "last": "click"}}, "exceptionDetails": {"text": "boom"}},
    {"result": []},
    CdpError("Runtime.callFunctionOn", -32000, "context lost"),
    CdpUnknownOutcome("Runtime.callFunctionOn", "timeout"),
    RuntimeError("transport loss"),
])
def test_filmed_click_ambiguous_outcome_latches_unknown_and_blocks_subsequent_clicks(bad_result):
    async def run():
        conn = FakeConn(click_reply=bad_result)
        ops = _ops(conn)
        reply = await ops.click(target_id=ops.browser_id, tab_id="tab", ref="s:1", input_route="dom_event", filmed_point=(75, 112))
        assert reply.refused and reply.refusal.code == "browser_delivery_unknown"
        assert reply.refusal.delivery == "unknown" and reply.refusal.retryable is False
        assert reply.dispatched is None and ops._click_unknown is True

        # Even a fresh ref cannot clear the unknown latch for either filmed or unfilmed click
        ops._refs["s:2"] = replace(ops._refs["s:1"] if "s:1" in ops._refs else _ops(conn)._refs["s:1"])
        b1 = await ops.click(target_id=ops.browser_id, tab_id="tab", ref="s:2", input_route="dom_event", filmed_point=(75, 112))
        b2 = await ops.click(target_id=ops.browser_id, tab_id="tab", ref="s:2", input_route="dom_event")
        assert b1.refusal.code == "browser_delivery_unknown" and b1.dispatched is False
        assert b2.refusal.code == "browser_delivery_unknown" and b2.dispatched is False
        assert len(_filmed_click_calls(conn)) == 1

    asyncio.run(run())


def test_filmed_click_in_flight_dialog_latches_unknown_and_cancellation_preserves_latch():
    async def run():
        # In-flight JS dialog during FILMED_CLICK -> unknown
        conn = FakeConn()
        conn.release = asyncio.Event()
        ops = _ops(conn)
        ops._ensure_session_listeners("session")
        task = asyncio.create_task(
            ops.click(target_id=ops.browser_id, tab_id="tab", ref="s:1", input_route="dom_event", filmed_point=(75, 112))
        )
        await conn.entered.wait()
        conn.emit("Page.javascriptDialogOpening", {"type": "alert"}, session_id="session")
        reply = await task
        assert reply.refused and reply.refusal.code == "browser_delivery_unknown"
        assert reply.dispatched is None and ops._click_unknown is True

        # Cancellation during Runtime.releaseObject cleanup latches unknown
        conn2 = FakeConn()
        conn2.hang_cleanup = True
        ops2 = _ops(conn2)
        t2 = asyncio.create_task(
            ops2.click(target_id=ops2.browser_id, tab_id="tab", ref="s:1", input_route="dom_event", filmed_point=(75, 112))
        )
        await conn2.cleanup_entered.wait()
        t2.cancel()
        with pytest.raises(asyncio.CancelledError):
            await t2
        assert ops2._click_unknown is True

    asyncio.run(run())


def test_filmed_click_admission_refusal_releases_handle_without_sending():
    async def run():
        conn = FakeConn()
        ops = _ops(conn)

        async def deny(_binding):
            raise PermissionError("guard refused")

        with pytest.raises(PermissionError):
            await ops.click(
                target_id=ops.browser_id, tab_id="tab", ref="s:1", input_route="dom_event",
                filmed_point=(75, 112), admission=deny,
            )
        assert "s:1" in ops._refs and not ops._click_unknown
        assert _filmed_click_calls(conn) == []
        assert any(m == "Runtime.releaseObject" for m, _, _ in conn.sent)

    asyncio.run(run())


def test_unfilmed_click_stays_unchanged_without_layout_metrics_or_filmed_script():
    async def run():
        conn = FakeConn()
        ops = _ops(conn)
        reply = await ops.click(target_id=ops.browser_id, tab_id="tab", ref="s:1", input_route="dom_event")
        assert reply.status == "ok" and reply.route == ROUTE and reply.dispatched is True
        assert _filmed_click_calls(conn) == []
        assert not any(m == "Page.getLayoutMetrics" for m, _, _ in conn.sent)
        assert any(m == "Runtime.callFunctionOn" and (p or {}).get("functionDeclaration") == ACTIVATE for m, p, _ in conn.sent)

    asyncio.run(run())


# ---- Node execution tests of LOCATE_NODE and FILMED_CLICK page functions


_NODE_CLICK_HARNESS = r"""
const input = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const fn = eval('(' + input.source + ')');
const out = input.cases.map((spec) => {
  const sent = [];
  class Event { constructor(type, init) { this.type = type; Object.assign(this, init); } }
  const page = {
    rect: spec.rect || [60, 330, 140, 44],
    hit: spec.hit || 'target',
    connected: spec.connected !== false,
    cursor: ('cursor' in spec) ? spec.cursor : 'pointer',
    lock: spec.lock === true,
    visibility: spec.visibility || 'visible',
    visible: spec.visible !== false,
    disabled: spec.disabled === true,
    text: ('text' in spec) ? spec.text : 'Open',
    ariaLabel: ('ariaLabel' in spec) ? spec.ariaLabel : null,
    gone: [],
  };
  const view = {
    PointerEvent: class extends Event {},
    MouseEvent: class extends Event {},
    screenX: 100,
    screenY: 50,
    getComputedStyle: (el, pseudo) => {
      if (pseudo) return { content: spec.pseudoContent || 'none' };
      return {
        cursor: page.cursor,
        display: page.visible ? 'inline-block' : 'none',
        visibility: page.visible ? 'visible' : 'hidden',
        opacity: page.visible ? '1' : '0',
      };
    },
  };
  const doc = {
    defaultView: view,
    documentElement: { tag: 'html' },
    get visibilityState() { return page.visibility; },
    get pointerLockElement() { return page.lock ? {} : null; },
  };
  globalThis.document = doc;
  const key = '__fw_marker';
  const token = 'tok-1';
  const marker = Object.freeze({ token: spec.badMarker ? 'other' : token, document: doc, root: doc.documentElement });
  Object.defineProperty(globalThis, key, { value: marker, writable: true, configurable: true });
  const holds = (outer, inner) => {
    for (let o = inner; o; o = o.parentElement) if (o === outer) return true;
    return false;
  };
  globalThis.Node = {
    prototype: {
      getRootNode() { return this._root; },
      contains(other) { return holds(this, other); },
    },
  };
  globalThis.Element = {
    prototype: {
      getBoundingClientRect() {
        const [left, top, width, height] = page.rect;
        return { left, top, width, height, right: left + width, bottom: top + height };
      },
      matches(sel) { return sel === ':disabled' && page.disabled; },
      closest(sel) {
        if (sel.includes('[inert]')) return spec.inert ? {} : null;
        if (spec.focusable === 'outside') return outer;
        if (spec.focusable === 'node') return node;
        if (spec.focusable === 'self') return this;
        return null;
      },
      getAttribute(name) {
        if (name === 'type') return 'button';
        if (name === 'id') return 'go';
        if (name === 'aria-label') return page.ariaLabel;
        return null;
      },
      hasAttribute(name) { return name === 'aria-labelledby' && spec.ariaLabelledBy === true; },
      checkVisibility() { return page.visible; },
    },
  };
  globalThis.EventTarget = {
    prototype: {
      dispatchEvent(event) {
        const [px, py] = spec.point;
        const [left, top, width, height] = page.rect;
        const h = hits[page.hit] || null;
        const shown = !page.lock && /^[a-z-]+$/.test(page.cursor) && page.cursor !== 'none';
        const ok = page.connected && page.visibility === 'visible' && page.visible
          && px >= left && px <= left + width && py >= top && py <= top + height
          && !!h && holds(node, h) && shown && holds(this, h) && holds(node, this);
        sent.push({ to: this.name, type: event.type, at: [event.clientX, event.clientY], under: ok });
        if (spec.on && spec.on.event === event.type) Object.assign(page, spec.on.then);
        if (spec.cancel === event.type) return false;
        return true;
      },
    },
  };
  const make = (name, parent, extra) => Object.assign({
    name,
    localName: 'button',
    ownerDocument: spec.foreignFrame ? { defaultView: view } : doc,
    _root: doc,
    get parentElement() { return (parent && !page.gone.includes(name)) ? parent : null; },
    get isConnected() { return page.connected && !page.gone.includes(name); },
    get childNodes() { return name === 'target' ? [{ nodeType: 3, data: page.text }] : []; },
    focus() {
      const [px, py] = spec.point;
      const [left, top, width, height] = page.rect;
      const h = hits[page.hit] || null;
      const shown = !page.lock && /^[a-z-]+$/.test(page.cursor) && page.cursor !== 'none';
      const ok = page.connected && page.visibility === 'visible' && page.visible
        && px >= left && px <= left + width && py >= top && py <= top + height
        && !!h && holds(node, h) && shown && holds(this, h) && holds(node, this);
      sent.push({ to: name, type: 'focus()', under: ok });
      if (spec.onFocus) Object.assign(page, spec.onFocus);
    },
  }, extra || {});
  const outer = make('outer', null);
  const node = make('target', outer);
  const icon = make('icon', node);
  const other = make('other', outer);
  const hits = { target: node, descendant: icon, other, none: null };
  doc.elementFromPoint = () => hits[page.hit] || null;
  const expected = {
    tag: 'button', role_attr: '', type_attr: 'button', id_attr: 'go', name_attr: null,
    aria_label: null, href_attr: null, placeholder_attr: null, check_text: true, text: 'Open',
    check_pseudo: true, in_shadow: false,
  };
  const receipt = fn.call(node, expected, key, token, spec.point[0], spec.point[1]);
  return { receipt, sent };
});
process.stdout.write(JSON.stringify(out));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node to execute FILMED_CLICK stand-ins")
def test_filmed_click_js_invariant_holds_across_pre_send_and_mid_sequence_disturbances():
    point = [72.5, 341.25]
    cases = [
        {"name": "clean", "point": point},
        {"name": "descendant", "point": point, "hit": "descendant"},
        {"name": "bad_marker", "point": point, "badMarker": True},
        {"name": "foreign_frame", "point": point, "foreignFrame": True},
        {"name": "doc_hidden", "point": point, "visibility": "hidden"},
        {"name": "target_disabled", "point": point, "disabled": True},
        {"name": "target_inert", "point": point, "inert": True},
        {"name": "target_hidden", "point": point, "visible": False},
        {"name": "text_mutated", "point": point, "text": "Delete"},
        {"name": "pseudo_spoof", "point": point, "pseudoContent": '"Delete "'},
        {"name": "off_point", "point": [10.0, 10.0]},
        {"name": "covered", "point": point, "hit": "other"},
        {"name": "cursor_none", "point": point, "cursor": "none"},
        {"name": "cursor_image", "point": point, "cursor": 'url("a.png"), auto'},
        {"name": "pointer_lock", "point": point, "lock": True},
        {"name": "move_on_pointerover", "point": point, "on": {"event": "pointerover", "then": {"rect": [60, 700, 140, 44]}}},
        {"name": "hide_on_mousemove", "point": point, "on": {"event": "mousemove", "then": {"visible": False}}},
        {"name": "cursor_hide_on_mousedown", "point": point, "on": {"event": "mousedown", "then": {"cursor": "none"}}},
        {"name": "move_on_focus", "point": point, "focusable": "node", "onFocus": {"rect": [60, 700, 140, 44]}},
        {"name": "detach_on_pointerup", "point": point, "on": {"event": "pointerup", "then": {"connected": False}}},
        {"name": "focusable_outside", "point": point, "focusable": "outside"},
    ]
    proc = subprocess.run(
        ["node", "-e", _NODE_CLICK_HARNESS],
        input=json.dumps({"source": FILMED_CLICK, "cases": cases}),
        capture_output=True, text=True, timeout=30, check=False,
    )
    assert proc.returncode == 0, proc.stderr[-2000:]
    results = dict(zip([c["name"] for c in cases], json.loads(proc.stdout), strict=True))

    # Every single event and focus call in every case must have targeted an element under the exact pointer
    for name, res in results.items():
        for ev in res["sent"]:
            assert ev["under"] is True, (name, ev)
            if ev["type"] != "focus()":
                assert ev["at"] == point, (name, ev)

    assert results["clean"]["receipt"] == {"complete": True, "stopped": None, "count": 11, "last": "click",
                                           "retargeted": False, "unfocused": False}
    assert results["descendant"]["receipt"]["complete"] is True
    assert {e["to"] for e in results["descendant"]["sent"]} == {"icon"}

    expected_zero = {
        "bad_marker": ("document_changed", False),
        "foreign_frame": ("frame_mismatch", False),
        "doc_hidden": ("document_hidden", False),
        "target_disabled": ("target_disabled", False),
        "target_inert": ("target_disabled", False),
        "target_hidden": ("target_hidden", False),
        "text_mutated": ("target_changed", False),
        "pseudo_spoof": ("target_changed", False),
        "off_point": ("not_under_pointer", False),
        "covered": ("not_under_pointer", False),
        "cursor_none": ("not_under_pointer", True),
        "cursor_image": ("not_under_pointer", True),
        "pointer_lock": ("not_under_pointer", True),
    }
    for name, (stopped, hidden) in expected_zero.items():
        r = results[name]["receipt"]
        assert results[name]["sent"] == [], name
        assert (r["complete"], r["stopped"], r["count"], r["hidden"]) == (False, stopped, 0, hidden), (name, r)

    assert results["move_on_pointerover"]["receipt"]["stopped"] == "left_pointer"
    assert results["move_on_pointerover"]["receipt"]["last"] == "pointerover"
    assert results["hide_on_mousemove"]["receipt"]["stopped"] == "left_pointer"
    assert results["hide_on_mousemove"]["receipt"]["last"] == "mousemove"
    assert results["cursor_hide_on_mousedown"]["receipt"]["stopped"] == "left_pointer"
    assert results["cursor_hide_on_mousedown"]["receipt"]["hidden"] is True
    assert results["cursor_hide_on_mousedown"]["receipt"]["last"] == "mousedown"
    assert results["move_on_focus"]["receipt"]["stopped"] == "left_pointer"
    assert results["move_on_focus"]["receipt"]["last"] == "mousedown"
    assert results["detach_on_pointerup"]["receipt"]["stopped"] == "detached"
    assert results["detach_on_pointerup"]["receipt"]["last"] == "pointerup"
    assert results["focusable_outside"]["receipt"]["complete"] is True
    assert results["focusable_outside"]["receipt"]["unfocused"] is True
    assert not any(e["type"] == "focus()" for e in results["focusable_outside"]["sent"])
