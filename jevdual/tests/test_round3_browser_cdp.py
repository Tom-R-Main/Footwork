"""Round 3 Track B regression tests: Browser / CDP & upstream browser-use hardening (R3P2)."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest
from jevdual import browser_driver, browser_target
from jevdual.browser_driver import (
    BrowserBridge,
    check_target_identity,
    menu_from_semantic,
    rematch_typed_field,
    verify_typed_field,
)
from jevdual.effectors.base import BrowserReply
from jevdual.effectors.cdp import launch as cdp_launch
from jevdual.effectors.cdp.click import ACTIVATE, button_targets
from jevdual.effectors.cdp.operations import CdpBrowserOperations, RefBinding
from jevdual.effectors.cdp.snapshot import REF_BUDGET, compose
from jevdual.effectors.cdp.transport import CdpConnection
from jevdual.posture import ExecutionPolicy

# ---------------------------------------------------------------------------
# 1. Linux wrapper bypass, Snap rejection, XDG_CONFIG_HOME isolation & flags
# ---------------------------------------------------------------------------


def test_linux_browser_candidates_prefer_real_opt_binaries_over_distro_wrappers(monkeypatch):
    monkeypatch.setattr(browser_driver, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(
        browser_driver.shutil,
        "which",
        lambda name: f"/usr/bin/{name}" if name in ("google-chrome-stable", "chromium") else None,
    )
    candidates = browser_driver._browser_candidates()
    assert candidates.index("/opt/google/chrome/chrome") < candidates.index("/usr/bin/google-chrome-stable")
    assert candidates.index("/opt/google/chrome/google-chrome") < candidates.index("/usr/bin/google-chrome-stable")
    assert candidates.index("/opt/chromium/chromium") < candidates.index("/usr/bin/chromium")


def test_chrome_executable_skips_snap_wrapper_and_rejects_explicit_snap(tmp_path, monkeypatch):
    snap_wrapper = tmp_path / "chromium-browser"
    snap_wrapper.write_text("#!/bin/sh\nexec /snap/bin/chromium \"$@\"\n")
    snap_wrapper.chmod(0o700)
    real_chrome = tmp_path / "google-chrome"
    real_chrome.write_bytes(b"\x7fELFfake-binary")
    real_chrome.chmod(0o700)

    monkeypatch.delenv("FOOTWORK_CHROME_EXECUTABLE", raising=False)
    monkeypatch.setattr(browser_driver, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(browser_driver, "_browser_candidates", lambda: [str(snap_wrapper), str(real_chrome)])
    assert browser_driver.chrome_executable() == str(real_chrome.resolve())

    monkeypatch.setenv("FOOTWORK_CHROME_EXECUTABLE", str(snap_wrapper))
    with pytest.raises(RuntimeError, match="Snap"):
        browser_driver.chrome_executable()


def test_cdp_launch_rejects_snap_and_bypasses_chrome_flags_wrapper(tmp_path, monkeypatch):
    snap_wrapper = tmp_path / "snap-chromium"
    snap_wrapper.write_text("#!/bin/sh\n# Command '/usr/bin/chromium-browser' requires the chromium snap\n")
    snap_wrapper.chmod(0o700)
    monkeypatch.setattr(cdp_launch, "sys", SimpleNamespace(platform="linux"))

    profile = tmp_path / "fresh-profile"
    with pytest.raises(cdp_launch.LaunchRefused) as exc:
        cdp_launch.launch(str(snap_wrapper), profile)
    assert exc.value.code == "browser_snap_unsupported"
    assert exc.value.dispatched is False
    assert not profile.exists()

    # Distro wrapper injecting ~/.config/chrome-flags.conf bypasses to real binary
    wrapper = tmp_path / "google-chrome-stable"
    wrapper.write_text("#!/bin/bash\nXDG_CONFIG_HOME=${XDG_CONFIG_HOME:-$HOME/.config}\ncat $XDG_CONFIG_HOME/chrome-flags.conf\n")
    wrapper.chmod(0o700)
    direct = tmp_path / "opt-google-chrome"
    direct.write_bytes(b"\x7fELFreal")
    direct.chmod(0o700)
    monkeypatch.setattr(cdp_launch, "_LINUX_DIRECT_BINARIES", (str(direct),))
    assert cdp_launch.resolve_executable(str(wrapper)) == str(direct)


def test_launch_isolates_xdg_config_home_and_sets_platform_and_background_flags(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", "/home/user/.config")
    seen_env: list[dict[str, str]] = []
    seen_args: list[list[str]] = []

    class StopLaunch(Exception):
        pass

    def fake_popen(args, **kwargs):
        seen_args.append(list(args))
        seen_env.append(dict(kwargs.get("env") or {}))
        raise StopLaunch

    monkeypatch.setattr(cdp_launch.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(cdp_launch, "sys", SimpleNamespace(platform="linux"))
    profile = tmp_path / "owned-profile"
    with pytest.raises(StopLaunch):
        cdp_launch.launch("unused-chrome", profile)
    assert seen_env[0]["XDG_CONFIG_HOME"] == str(profile / ".xdg-config")
    assert list(profile.iterdir()) == []
    assert "--password-store=basic" in seen_args[0]
    assert "--use-mock-keychain" not in seen_args[0]
    for flag in cdp_launch.BACKGROUND_FLAGS:
        assert flag in seen_args[0]

    monkeypatch.setattr(cdp_launch, "sys", SimpleNamespace(platform="darwin"))
    mac_args = cdp_launch.chrome_args("unused-chrome", profile, headless=True)
    assert "--use-mock-keychain" in mac_args
    assert "--password-store=basic" not in mac_args
    for flag in cdp_launch.BACKGROUND_FLAGS:
        assert flag in mac_args

    # Same guarantees on browser_driver._chrome_args and _begin_chrome
    from jevdual import coordination

    driver_env: list[dict[str, str]] = []

    def fake_driver_popen(args, **kwargs):
        driver_env.append(dict(kwargs.get("env") or {}))
        return SimpleNamespace(pid=5555, poll=lambda: None)

    monkeypatch.setattr(browser_driver, "PROFILE_DIR", tmp_path / "driver-profile")
    monkeypatch.setattr(browser_driver, "chrome_pid", lambda: None)
    monkeypatch.setattr(browser_driver, "chrome_executable", lambda: "/opt/google/chrome/chrome")
    monkeypatch.setattr(browser_driver, "_CHROME_LAUNCHES", {})
    monkeypatch.setattr(coordination, "checkpoint", lambda: None)
    monkeypatch.setattr(browser_driver.subprocess, "Popen", fake_driver_popen)

    monkeypatch.setattr(browser_driver, "sys", SimpleNamespace(platform="darwin"))
    bd_mac = browser_driver._chrome_args("https://example.invalid")
    assert "--use-mock-keychain" in bd_mac and "--password-store=basic" not in bd_mac
    for flag in cdp_launch.BACKGROUND_FLAGS:
        assert flag in bd_mac

    monkeypatch.setattr(browser_driver, "sys", SimpleNamespace(platform="linux"))
    bd_linux = browser_driver._chrome_args("https://example.invalid")
    assert "--password-store=basic" in bd_linux and "--use-mock-keychain" not in bd_linux
    browser_driver._begin_chrome("https://example.invalid")
    assert driver_env[0]["XDG_CONFIG_HOME"] == str((tmp_path / "driver-profile") / ".xdg-config")


# ---------------------------------------------------------------------------
# 2. Localhost proxy bypass & non-web CDP target filtering (#5048, #4133)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_browser_target_bypasses_env_proxy_and_filters_non_web_pages(httpserver, monkeypatch, tmp_path):
    httpserver.expect_request("/json/list").respond_with_json([
        {"type": "page", "id": "ext-panel", "url": "chrome-extension://abcdef/sidepanel.html"},
        {"type": "page", "id": "devtools-tab", "url": "devtools://devtools/bundled/inspector.html"},
        {"type": "page", "id": "untrusted-tab", "url": "chrome-untrusted://read-anything/index.html"},
        {"type": "page", "id": "real-page", "url": "http://127.0.0.1/app"},
    ])
    for var in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.setenv(var, "http://127.0.0.1:1")
    monkeypatch.setattr(browser_driver, "PORT", httpserver.port)
    monkeypatch.setattr(browser_driver, "PROFILE_DIR", tmp_path / "profile")
    monkeypatch.setattr(browser_driver, "chrome_pid", lambda: 88)
    monkeypatch.setattr(browser_driver, "_incarnation", lambda pid: 2.0)

    pin, url = await browser_target.resolve(88, url="http://127.0.0.1/app")
    assert pin["target"] == "real-page"
    assert url == "http://127.0.0.1/app"


@pytest.mark.asyncio
async def test_cdp_operations_bind_filters_extension_and_devtools_page_targets():
    class FakeConn:
        async def send(self, method, params=None, **kwargs):
            assert method == "Target.getTargets"
            return {
                "targetInfos": [
                    {"type": "page", "targetId": "ext", "url": "chrome-extension://xyz/panel.html", "browserContextId": "c"},
                    {"type": "page", "targetId": "dt", "url": "devtools://devtools/bundled/inspector.html", "browserContextId": "c"},
                    {"type": "page", "targetId": "untrusted", "url": "chrome-untrusted://crosh/", "browserContextId": "c"},
                    {"type": "page", "targetId": "web-1", "url": "https://maps.example.invalid/", "title": "Maps", "browserContextId": "c"},
                ]
            }

    chrome = SimpleNamespace(pid=42, incarnation=1.0, alive=lambda: True)
    ops = CdpBrowserOperations(chrome, FakeConn())  # type: ignore[arg-type]
    reply = await ops.bind(pid=42, window_id=0)
    assert reply.status == "ok"
    assert [t["tab_id"] for t in reply.payload["tabs"]] == ["web-1"]


# ---------------------------------------------------------------------------
# 3. CDP snapshot overlay priority, scroll-unreachable filter, display:contents
# ---------------------------------------------------------------------------


def _ax(node_id, role, name=None, *, parent=None, backend=None, value=None, props=()):
    node = {"nodeId": node_id, "ignored": False, "role": {"value": role}}
    if name is not None:
        node["name"] = {"value": name}
    if value is not None:
        node["value"] = {"value": value}
    if parent:
        node["parentId"] = parent
    if backend is not None:
        node["backendDOMNodeId"] = backend
    node["properties"] = [{"name": k, "value": {"value": v}} for k, v in props]
    return node


def _layout_with_styles(rows):
    """rows: list of (backend_id, bounds, style_dict)"""
    strings: list[str] = []

    def sid(val: str) -> int:
        if val not in strings:
            strings.append(val)
        return strings.index(val)

    style_cols = ("display", "visibility", "opacity", "pointer-events", "cursor", "position")
    defaults = ("block", "visible", "1", "auto", "default", "static")
    style_rows = []
    for _, _, st in rows:
        style_rows.append([sid(st.get(col, d)) for col, d in zip(style_cols, defaults, strict=True)])
    return {
        "strings": strings,
        "documents": [{
            "nodes": {"backendNodeId": [b for b, _, _ in rows]},
            "layout": {
                "nodeIndex": list(range(len(rows))),
                "bounds": [bounds for _, bounds, _ in rows],
                "styles": style_rows,
            },
        }],
    }


METRICS = {"cssVisualViewport": {"pageX": 0, "pageY": 0, "clientWidth": 1200, "clientHeight": 800}}


def test_snapshot_prioritizes_open_dialog_and_menu_ahead_of_ref_budget():
    bg_count = REF_BUDGET + 25
    dom_children = []
    ax_nodes = [_ax("root", "RootWebArea", "SPA")]
    layout_rows = []
    for i in range(bg_count):
        bid = 10 + i
        dom_children.append({"backendNodeId": bid, "nodeName": "BUTTON", "attributes": []})
        ax_nodes.append(_ax(f"bg-{i}", "button", f"Bg {i}", parent="root", backend=bid))
        layout_rows.append((bid, [10, 10 + i * 2, 80, 20], {}))
    # Portal dialog appended at the very end of <body> (past REF_BUDGET=300)
    dialog_bid = 5000
    confirm_bid = 5001
    menu_bid = 5002
    menuitem_bid = 5003
    dom_children.append({
        "backendNodeId": dialog_bid,
        "nodeName": "DIV",
        "attributes": ["role", "dialog", "aria-modal", "true"],
        "children": [{"backendNodeId": confirm_bid, "nodeName": "BUTTON", "attributes": []}],
    })
    dom_children.append({
        "backendNodeId": menu_bid,
        "nodeName": "DIV",
        "attributes": ["role", "menu"],
        "children": [{"backendNodeId": menuitem_bid, "nodeName": "DIV", "attributes": ["role", "menuitem"]}],
    })
    ax_nodes.append(_ax("dlg", "dialog", "Confirm", parent="root", backend=dialog_bid))
    ax_nodes.append(_ax("dlg-btn", "button", "Confirm Action", parent="dlg", backend=confirm_bid))
    ax_nodes.append(_ax("mnu", "menu", "Options", parent="root", backend=menu_bid))
    ax_nodes.append(_ax("mnu-item", "menuitem", "Transit", parent="mnu", backend=menuitem_bid))
    layout_rows.extend([
        (dialog_bid, [300, 200, 400, 200], {"position": "fixed"}),
        (confirm_bid, [350, 320, 120, 36], {}),
        (menu_bid, [100, 100, 200, 120], {}),
        (menuitem_bid, [110, 110, 180, 30], {}),
    ])
    composed = compose(
        snapshot_id="s",
        url="https://spa.invalid/",
        ax={"nodes": ax_nodes},
        document={"root": {"backendNodeId": 1, "nodeName": "#document", "children": dom_children}},
        dom_snapshot=_layout_with_styles(layout_rows),
        metrics=METRICS,
        child_frames=0,
    )
    ref_names = [r["name"] for r in composed.semantic["refs"]]
    assert len(ref_names) == REF_BUDGET
    assert ref_names[:2] == ["Confirm Action", "Transit"]


def test_snapshot_excludes_unreachable_offscreen_chrome_and_preserves_display_contents_and_focusable_aria_disabled():
    doc = {
        "root": {
            "backendNodeId": 1,
            "nodeName": "#document",
            "children": [
                # Negative-coordinate skip link (scroll-unreachable)
                {"backendNodeId": 10, "nodeName": "A", "attributes": ["href", "#main"]},
                # Fixed off-screen closed drawer (scroll-unreachable)
                {
                    "backendNodeId": 11,
                    "nodeName": "ASIDE",
                    "attributes": [],
                    "children": [{"backendNodeId": 12, "nodeName": "BUTTON", "attributes": []}],
                },
                # Normal scrollable far-down link (must remain)
                {"backendNodeId": 13, "nodeName": "A", "attributes": ["href", "/footer"]},
                # display:contents button wrapping visible span text (#6314)
                {
                    "backendNodeId": 14,
                    "nodeName": "DIV",
                    "attributes": ["role", "button", "style", "display: contents"],
                    "children": [{"backendNodeId": 15, "nodeName": "SPAN", "attributes": []}],
                },
                # Focusable aria-disabled="true" widget (must remain actionable)
                {"backendNodeId": 16, "nodeName": "DIV", "attributes": ["role", "button", "aria-disabled", "true", "tabindex", "0"]},
                # Natively disabled button (must stay non-actionable)
                {"backendNodeId": 17, "nodeName": "BUTTON", "attributes": ["disabled", ""]},
            ],
        }
    }
    ax = {
        "nodes": [
            _ax("1", "RootWebArea", "Page"),
            _ax("2", "link", "Skip to content", parent="1", backend=10),
            _ax("3", "button", "Closed Drawer Item", parent="1", backend=12),
            _ax("4", "link", "Footer Link", parent="1", backend=13),
            _ax("5", "button", "Contents Button", parent="1", backend=14),
            _ax("6", "StaticText", "Visible Inner", parent="5", backend=15),
            _ax("7", "button", "Focusable Aria Disabled", parent="1", backend=16, props=[("disabled", True), ("focusable", True)]),
            _ax("8", "button", "Native Disabled", parent="1", backend=17, props=[("disabled", True), ("focusable", True)]),
        ]
    }
    layout = _layout_with_styles([
        (10, [-9999, 0, 100, 20], {}),
        (11, [1500, 0, 300, 800], {"position": "fixed"}),
        (12, [1520, 40, 100, 30], {}),
        (13, [20, 4500, 100, 20], {}),
        (14, [0, 0, 0, 0], {"display": "contents"}),
        (15, [40, 60, 120, 24], {}),
        (16, [40, 100, 120, 30], {}),
        (17, [40, 140, 120, 30], {}),
    ])
    composed = compose(
        snapshot_id="s", url="https://example.invalid/", ax=ax, document=doc,
        dom_snapshot=layout, metrics=METRICS, child_frames=0,
    )
    by_name = {r["name"]: r for r in composed.semantic["refs"]}
    assert "Skip to content" not in by_name
    assert "Closed Drawer Item" not in by_name
    assert composed.semantic["snapshot"]["omitted"]["unreachable_offscreen"] == 2
    assert by_name["Footer Link"]["visibility"] == "offscreen"
    assert by_name["Contents Button"]["visibility"] == "in_viewport"
    assert any(c["name"] == "Visible Inner" for c in composed.semantic["content_refs"])
    # Both focusable aria-disabled="true" and natively disabled controls stay non-actionable (#6)
    assert "Focusable Aria Disabled" not in by_name
    assert "Native Disabled" not in by_name


def test_browser_driver_page_text_uses_80_20_head_tail_truncation():
    head_marker = "HEADER_TOP_INFO"
    tail_marker = "BOTTOM_DIALOG_CONFIRM_BUTTON"
    middle = "m" * 9000
    text = f"{head_marker}\n{middle}\n{tail_marker}"
    wm = menu_from_semantic({
        "snapshot": {"id": "s1", "complete": True},
        "content_refs": [{"role": "paragraph", "name": text}],
    })
    assert len(wm.menu.page_text) == 6000
    assert wm.text_truncated is True
    assert wm.menu.page_text.startswith(head_marker)
    assert wm.menu.page_text.endswith(tail_marker)
    assert "[truncated]" in wm.menu.page_text


# ---------------------------------------------------------------------------
# 4. CDP crash, detach, and blocking JS dialog fast-fail (#5067, #6357)
# ---------------------------------------------------------------------------


class _FakeWs:
    def __init__(self) -> None:
        self.inbox: asyncio.Queue = asyncio.Queue()
        self.sent: list[dict] = []

    async def send(self, raw):
        self.sent.append(json.loads(raw))

    def push(self, msg: dict) -> None:
        self.inbox.put_nowait(json.dumps(msg))

    def __aiter__(self):
        return self

    async def __anext__(self):
        item = await self.inbox.get()
        if item is None:
            raise StopAsyncIteration
        return item

    async def close(self):
        self.inbox.put_nowait(None)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("event_msg", "expected_code"),
    [
        ({"method": "Inspector.targetCrashed", "sessionId": "sess-1", "params": {}}, "target_crashed"),
        ({"method": "Target.detachedFromTarget", "params": {"sessionId": "sess-1", "targetId": "tab-1"}}, "target_detached"),
        (
            {"method": "Page.javascriptDialogOpening", "sessionId": "sess-1", "params": {"type": "alert", "message": "hi"}},
            "javascript_dialog_blocking",
        ),
    ],
)
async def test_cdp_operations_fails_fast_on_crash_detach_and_js_dialog(event_msg, expected_code):
    ws = _FakeWs()
    conn = CdpConnection(ws)
    chrome = SimpleNamespace(pid=42, incarnation=1.0, alive=lambda: True)
    ops = CdpBrowserOperations(chrome, conn)
    ops._contexts["tab-1"] = "ctx-1"
    ops._sessions["tab-1"] = "sess-1"

    async def driver():
        # Wait until Target.getTargets is sent, answer it, then inject fault when Page.getFrameTree hangs
        while not ws.sent:
            await asyncio.sleep(0.005)
        ws.push({
            "id": ws.sent[0]["id"],
            "result": {"targetInfos": [{"type": "page", "targetId": "tab-1", "url": "https://a.invalid", "browserContextId": "ctx-1"}]},
        })
        while len(ws.sent) < 2:
            await asyncio.sleep(0.005)
        assert ws.sent[1]["method"] == "Page.getFrameTree"
        ws.push(event_msg)

    feeder = asyncio.create_task(driver())
    try:
        reply = await asyncio.wait_for(ops.snapshot(target_id=ops.browser_id, tab_id="tab-1"), timeout=1.5)
        assert reply.refused is True
        assert reply.dispatched is False
        assert reply.refusal is not None and reply.refusal.code == expected_code
    finally:
        await feeder
        await ops.close()


@pytest.mark.asyncio
async def test_cdp_js_dialog_during_activation_keeps_unknown_delivery_latch():
    ws = _FakeWs()
    conn = CdpConnection(ws)
    chrome = SimpleNamespace(pid=42, incarnation=1.0, alive=lambda: True)
    ops = CdpBrowserOperations(chrome, conn)
    ops._contexts["tab-1"] = "ctx-1"
    ops._sessions["tab-1"] = "sess-1"
    doc = {"root": {"nodeType": 9, "nodeName": "#document", "children": [
        {"nodeType": 1, "nodeName": "BUTTON", "backendNodeId": 10, "attributes": ["type", "button"],
         "children": [{"nodeType": 3, "nodeName": "#text", "nodeValue": "Go"}]},
    ]}}
    btn = button_targets(doc, [{"ref": "s:1", "name": "Go", "role": "button", "actions": ["click"]}], {"s:1": 10})[10]
    ops._refs["s:1"] = RefBinding(1.0, "ctx-1", "tab-1", "sess-1", "f1", "l1", 10, 99, btn, "tok")

    async def responder():
        answered = 0
        while True:
            while len(ws.sent) <= answered:
                await asyncio.sleep(0.005)
            req = ws.sent[answered]
            answered += 1
            m = req["method"]
            if m == "Target.getTargets":
                ws.push({"id": req["id"], "result": {"targetInfos": [
                    {"type": "page", "targetId": "tab-1", "url": "https://a.invalid", "browserContextId": "ctx-1"}
                ]}})
            elif m == "Page.getFrameTree":
                ws.push({"id": req["id"], "result": {"frameTree": {"frame": {"id": "f1", "loaderId": "l1"}}}})
            elif m == "DOM.describeNode":
                ws.push({"id": req["id"], "result": {"node": {"backendNodeId": 10}}})
            elif m == "DOM.resolveNode":
                ws.push({"id": req["id"], "result": {"object": {"objectId": "obj-1"}}})
            elif m == "Runtime.callFunctionOn":
                # Dialog opens mid-activation -> click may have fired!
                ws.push({"method": "Page.javascriptDialogOpening", "sessionId": "sess-1", "params": {"type": "alert"}})
                return

    task = asyncio.create_task(responder())
    try:
        reply = await asyncio.wait_for(
            ops.click(target_id=ops.browser_id, tab_id="tab-1", ref="s:1", input_route="dom_event"),
            timeout=1.5,
        )
        assert reply.refused is True
        assert reply.dispatched is None
        assert reply.refusal is not None and reply.refusal.delivery == "unknown"
        assert ops._click_unknown is True
    finally:
        await task
        await ops.close()


# ---------------------------------------------------------------------------
# 5. Qualified ARIA button/menuitem/tab activation & negative controls
# ---------------------------------------------------------------------------


def _doc_node(tag, attrs, children=None, ancestors=None):
    node = {
        "nodeType": 1,
        "nodeName": tag.upper(),
        "backendNodeId": 10,
        "attributes": [x for kv in attrs.items() for x in kv],
        "children": children if children is not None else [],
    }
    root = node
    for atag, aattrs in reversed(ancestors or [("HTML", {}), ("BODY", {})]):
        root = {
            "nodeType": 1,
            "nodeName": atag,
            "attributes": [x for kv in aattrs.items() for x in kv],
            "children": [root],
        }
    return {"root": {"nodeType": 9, "nodeName": "#document", "children": [root]}}


def test_aria_button_menuitem_tab_qualified_and_unsafe_controls_refused():
    # Google Maps style icon button with aria-label + decorative span
    directions_doc = _doc_node(
        "div",
        {"role": "button", "aria-label": "Directions", "tabindex": "0"},
        children=[{"nodeType": 1, "nodeName": "SPAN", "attributes": ["class", "icon"], "children": []}],
    )
    got = button_targets(directions_doc, [{"ref": "s:1", "name": "Directions", "role": "button", "actions": ["click"]}], {"s:1": 10})
    assert 10 in got and got[10].argument()["aria_role"] == "button"

    # ARIA menuitem with direct text
    menu_doc = _doc_node("div", {"role": "menuitem", "tabindex": "0"}, children=[{"nodeType": 3, "nodeName": "#text", "nodeValue": "Transit"}])
    got_menu = button_targets(menu_doc, [{"ref": "s:1", "name": "Transit", "role": "menuitem", "actions": ["click"]}], {"s:1": 10})
    assert 10 in got_menu and got_menu[10].argument()["aria_role"] == "menuitem"

    # ARIA tab
    tab_doc = _doc_node("div", {"role": "tab", "aria-label": "Reviews"}, children=[{"nodeType": 3, "nodeName": "#text", "nodeValue": "Reviews"}])
    got_tab = button_targets(tab_doc, [{"ref": "s:1", "name": "Reviews", "role": "tab", "actions": ["click"]}], {"s:1": 10})
    assert 10 in got_tab and got_tab[10].argument()["aria_role"] == "tab"

    # Negative controls MUST stay refused
    unsafe_cases = [
        # Native button with role attribute remains refused
        (_doc_node("button", {"type": "button", "role": "button"}, [{"nodeType": 3, "nodeName": "#text", "nodeValue": "Go"}]), "button", "Go"),
        # Link with href cannot masquerade as non-navigating ARIA button
        (_doc_node("a", {"href": "https://evil.invalid", "role": "button", "aria-label": "Go"}), "button", "Go"),
        # Nested interactive child inside aria-label button
        (_doc_node("div", {"role": "button", "aria-label": "Go"}, [{"nodeType": 1, "nodeName": "BUTTON", "attributes": [], "children": []}]), "button", "Go"),
        # Inside a <form>
        (_doc_node("div", {"role": "button", "aria-label": "Go"}, ancestors=[("HTML", {}), ("BODY", {}), ("FORM", {})]), "button", "Go"),
        # External aria-labelledby
        (_doc_node("div", {"role": "button", "aria-labelledby": "ext", "aria-label": "Go"}), "button", "Go"),
        # Child element without aria-label
        (_doc_node("div", {"role": "button"}, [{"nodeType": 1, "nodeName": "SPAN", "attributes": [], "children": []}]), "button", "Go"),
        # Offered AX name mismatch
        (_doc_node("div", {"role": "button", "aria-label": "Delete"}), "button", "Go"),
        # aria-disabled="true" (even if focusable) MUST stay refused (#6)
        (_doc_node("div", {"role": "button", "aria-label": "Go", "aria-disabled": "true", "tabindex": "0"}), "button", "Go"),
        # Control under aria-disabled="true" ancestor MUST stay refused (#6)
        (
            _doc_node(
                "div",
                {"role": "button", "aria-label": "Go", "tabindex": "0"},
                ancestors=[("HTML", {}), ("BODY", {}), ("DIV", {"aria-disabled": "true"})],
            ),
            "button",
            "Go",
        ),
    ]
    for doc, role, name in unsafe_cases:
        assert button_targets(doc, [{"ref": "s:1", "name": name, "role": role, "actions": ["click"]}], {"s:1": 10}) == {}

    # ACTIVATE script strictly refuses [aria-disabled="true"] on self or ancestor (#6)
    assert '[inert], [aria-disabled="true"], [aria-hidden="true"]' in ACTIVATE
    assert "nativelyFocusable" not in ACTIVATE
    assert "['button', 'menuitem', 'tab']" in ACTIVATE


# ---------------------------------------------------------------------------
# 6. browser_driver stale numeric-ID V1 guard, scroll, unsupported ops & V3x
# ---------------------------------------------------------------------------


class _ScriptedOps:
    def __init__(self, snapshots: list[dict], *, with_scroll: bool = True):
        self._snapshots = list(snapshots)
        self.clicks: list[dict] = []
        self.types: list[dict] = []
        self.scrolls: list[dict] = []
        if not with_scroll:
            self.scroll = None  # type: ignore[assignment]

    async def prepare(self, **kw):
        return BrowserReply("ok", "", False, {})

    async def bind(self, **kw):
        return BrowserReply("ok", "", False, {"status": "ok", "target_id": "t1", "tabs": [{"tab_id": "tab1", "active": True, "url": "https://maps.invalid"}]})

    async def snapshot(self, **kw):
        snap = self._snapshots.pop(0) if len(self._snapshots) > 1 else self._snapshots[0]
        return BrowserReply("ok", "", False, snap)

    async def click(self, **kw):
        self.clicks.append(kw)
        return BrowserReply("ok", "clicked", False, {"status": "ok"})

    async def type_text(self, **kw):
        self.types.append(kw)
        return BrowserReply("ok", "typed", False, {"status": "ok"})

    async def scroll(self, **kw):
        self.scrolls.append(kw)
        return BrowserReply("ok", "scrolled viewport down (0,0 -> 0,400)", False, {"status": "ok", "moved": True}, dispatched=True, effect="confirmed")


@pytest.mark.asyncio
async def test_stale_numeric_id_refuses_before_dispatch_on_dom_mutation():
    snap1 = {
        "status": "ok",
        "page": {"url": "https://maps.invalid", "title": "Google Maps"},
        "snapshot": {"id": "snap-1", "complete": True},
        "refs": [
            {"ref": "snap-1:0", "role": "combobox", "name": "Search Google Maps", "actions": ["type"]},
            {"ref": "snap-1:3", "role": "button", "name": "Directions", "actions": ["click"]},
        ],
    }
    snap2 = {
        "status": "ok",
        "page": {"url": "https://maps.invalid", "title": "Google Maps"},
        "snapshot": {"id": "snap-2", "complete": True},
        "refs": [
            {"ref": "snap-2:0", "role": "combobox", "name": "", "value": "Golden Gate Bridge", "actions": ["type"]},
            {"ref": "snap-2:3", "role": "button", "name": "Search", "actions": ["click"]},
        ],
    }
    ops = _ScriptedOps([snap1, snap2])
    bridge = BrowserBridge(None, 42, 7, operations=ops, policy=ExecutionPolicy("background_only"))
    await bridge.attach()
    nm1 = await bridge.observe()
    nm2 = await bridge.observe()

    # 1. Passing old snapshot nm1 refuses stale_ref before dispatch
    eff1 = await bridge.act(nm1, "click", 3)
    assert (eff1.effect, eff1.dispatched, eff1.error_code) == ("refused", False, "stale_ref")

    # 2. Passing nm2 with expected_target from nm1 refuses stale_ref before dispatch ('Directions' -> 'Search')
    eff2 = await bridge.act(nm2, "click", 3, expected_target=nm1)
    assert (eff2.effect, eff2.dispatched, eff2.error_code) == ("refused", False, "stale_ref")
    assert "Directions" in eff2.summary and "Search" in eff2.summary

    # 3. Passing mismatched expected_snapshot_id refuses stale_ref before dispatch
    eff3 = await bridge.act(nm2, "click", 3, expected_snapshot_id="snap-1")
    assert (eff3.effect, eff3.dispatched, eff3.error_code) == ("refused", False, "stale_ref")

    # 4. Direct helper detects target drift
    ok, why = check_target_identity(nm1, nm2, 3)
    assert not ok and "Directions" in why and "Search" in why
    assert ops.clicks == []


@pytest.mark.asyncio
async def test_browser_scroll_and_fail_closed_unsupported_operations():
    snap = {
        "status": "ok",
        "page": {"url": "https://maps.invalid", "title": "Maps"},
        "snapshot": {"id": "snap-1", "complete": True},
        "refs": [{"ref": "snap-1:1", "role": "button", "name": "Reviews", "actions": ["click"]}],
    }
    ops = _ScriptedOps([snap])
    bridge = BrowserBridge(None, 42, 7, operations=ops, policy=ExecutionPolicy("background_only"))
    await bridge.attach()
    nm = await bridge.observe()

    # Element scroll dispatches cleanly and returns confirmed
    eff = await bridge.act(nm, "scroll", 1, "down 400")
    assert (eff.effect, eff.dispatched) == ("confirmed", True)
    assert ops.scrolls[-1] == {"target_id": "t1", "tab_id": "tab1", "ref": "snap-1:1", "direction": "down", "amount": 400}

    # Viewport scroll works via bridge.scroll()
    nm = await bridge.observe()
    eff_vp = await bridge.scroll(nm, "up", amount=300)
    assert (eff_vp.effect, eff_vp.dispatched) == ("confirmed", True)
    assert ops.scrolls[-1] == {"target_id": "t1", "tab_id": "tab1", "ref": None, "direction": "up", "amount": 300}

    # Invalid scroll direction refuses before dispatch
    nm = await bridge.observe()
    bad_scroll = await bridge.act(nm, "scroll", 1, "sideways")
    assert (bad_scroll.effect, bad_scroll.dispatched, bad_scroll.error_code) == ("refused", False, "invalid_scroll_direction")

    # Truly unsupported operation fails closed with typed refusal (never raises RuntimeError, never dispatched=True)
    nm = await bridge.observe()
    unsup = await bridge.act(nm, "hover", 1)
    assert (unsup.effect, unsup.dispatched, unsup.error_code) == ("refused", False, "unsupported_operation")
    for other in (await bridge.key(nm, "Enter"), await bridge.hotkey(nm, ["cmd", "k"]), await bridge.menu(nm, ["File"])):
        assert (other.effect, other.dispatched, other.error_code) == ("refused", False, "unsupported_operation")

    # Effector without scroll refuses explicit element scroll cleanly (never silently drops element)
    ops_no_scroll = _ScriptedOps([snap], with_scroll=False)
    bridge2 = BrowserBridge(None, 42, 7, operations=ops_no_scroll, policy=ExecutionPolicy("background_only"))
    await bridge2.attach()
    nm2 = await bridge2.observe()
    no_scroll_el = await bridge2.act(nm2, "scroll", 1, "down")
    assert (no_scroll_el.effect, no_scroll_el.dispatched, no_scroll_el.error_code) == (
        "refused",
        False,
        "unsupported_operation",
    )
    # Viewport scroll on effector without scroll and without target_pin fails closed
    no_scroll_vp = await bridge2.scroll(nm2, "down")
    assert (no_scroll_vp.effect, no_scroll_vp.dispatched, no_scroll_vp.error_code) == (
        "refused",
        False,
        "scroll_unavailable",
    )


@pytest.mark.asyncio
async def test_placeholder_to_value_rematch_requires_stable_backend_node_and_never_confirms_unrelated_field():
    before = menu_from_semantic({
        "status": "ok",
        "page": {"url": "https://maps.invalid", "title": "Google Maps"},
        "snapshot": {"id": "snap-1", "complete": True},
        "refs": [{"ref": "snap-1:0", "role": "combobox", "name": "Search Google Maps", "backend_node_id": 42, "actions": ["type"]}],
    })
    # Case A: placeholder disappeared -> AX name empty on the SAME backend_node_id
    after_generic = menu_from_semantic({
        "status": "ok",
        "page": {"url": "https://maps.invalid", "title": "Google Maps"},
        "snapshot": {"id": "snap-2", "complete": True},
        "refs": [{"ref": "snap-2:1", "role": "combobox", "name": "", "value": "Golden Gate Bridge", "backend_node_id": 42, "actions": ["type"]}],
    })
    effect, ev, matched = verify_typed_field(before, after_generic, 0, "Golden Gate Bridge")
    assert effect == "confirmed" and matched is not None and matched.id == 1 and "Golden Gate Bridge" in ev

    # Case B: placeholder replaced by the typed value itself on the SAME backend_node_id
    after_value_label = menu_from_semantic({
        "status": "ok",
        "page": {"url": "https://maps.invalid", "title": "Google Maps"},
        "snapshot": {"id": "snap-3", "complete": True},
        "refs": [{"ref": "snap-3:0", "role": "combobox", "name": "Golden Gate Bridge", "value": "Golden Gate Bridge", "backend_node_id": 42, "actions": ["type"]}],
    })
    effect_b, _, matched_b = verify_typed_field(before, after_value_label, 0, "Golden Gate Bridge")
    assert effect_b == "confirmed" and matched_b is not None

    # Case C: Bridge observe() immediately after act("type") preserves placeholder label ONLY for same backend_node_id
    ops = _ScriptedOps([
        {
            "status": "ok",
            "page": {"url": "https://maps.invalid", "title": "Google Maps"},
            "snapshot": {"id": "snap-1", "complete": True},
            "refs": [{"ref": "snap-1:0", "role": "combobox", "name": "Search Google Maps", "backend_node_id": 42, "actions": ["type"]}],
        },
        {
            "status": "ok",
            "page": {"url": "https://maps.invalid", "title": "Google Maps"},
            "snapshot": {"id": "snap-2", "complete": True},
            "refs": [{"ref": "snap-2:1", "role": "combobox", "name": "", "value": "Golden Gate Bridge", "backend_node_id": 42, "actions": ["type"]}],
        },
    ])
    bridge = BrowserBridge(None, 42, 7, operations=ops, policy=ExecutionPolicy("background_only"))
    await bridge.attach()
    nm1 = await bridge.observe()
    await bridge.act(nm1, "type", 0, "Golden Gate Bridge")
    nm2 = await bridge.observe()
    rematched = nm2.menu.candidate(1)
    assert rematched is not None and rematched.label == "Search Google Maps" and rematched.value == "Golden Gate Bridge"

    # Negative control 0 (#7): target disappears and an UNRELATED field already holds the intended text
    # -> MUST stay unverifiable and NEVER relabel the unrelated field!
    after_unrelated_diff_node = menu_from_semantic({
        "status": "ok",
        "page": {"url": "https://maps.invalid", "title": "Google Maps"},
        "snapshot": {"id": "snap-u1", "complete": True},
        "refs": [{"ref": "snap-u1:5", "role": "combobox", "name": "", "value": "Golden Gate Bridge", "backend_node_id": 999, "actions": ["type"]}],
    })
    assert rematch_typed_field(before, after_unrelated_diff_node, 0, "Golden Gate Bridge") is None
    assert verify_typed_field(before, after_unrelated_diff_node, 0, "Golden Gate Bridge")[0] == "unverifiable"

    after_unrelated_no_node = menu_from_semantic({
        "status": "ok",
        "page": {"url": "https://maps.invalid", "title": "Google Maps"},
        "snapshot": {"id": "snap-u2", "complete": True},
        "refs": [{"ref": "snap-u2:5", "role": "combobox", "name": "", "value": "Golden Gate Bridge", "actions": ["type"]}],
    })
    assert rematch_typed_field(before, after_unrelated_no_node, 0, "Golden Gate Bridge") is None
    assert verify_typed_field(before, after_unrelated_no_node, 0, "Golden Gate Bridge")[0] == "unverifiable"

    ops_unrelated = _ScriptedOps([
        {
            "status": "ok",
            "page": {"url": "https://maps.invalid", "title": "Google Maps"},
            "snapshot": {"id": "snap-1", "complete": True},
            "refs": [{"ref": "snap-1:0", "role": "combobox", "name": "Search Google Maps", "backend_node_id": 42, "actions": ["type"]}],
        },
        {
            "status": "ok",
            "page": {"url": "https://maps.invalid", "title": "Google Maps"},
            "snapshot": {"id": "snap-2", "complete": True},
            "refs": [{"ref": "snap-2:5", "role": "combobox", "name": "Destination", "value": "Golden Gate Bridge", "backend_node_id": 999, "actions": ["type"]}],
        },
    ])
    bridge_u = BrowserBridge(None, 42, 7, operations=ops_unrelated, policy=ExecutionPolicy("background_only"))
    await bridge_u.attach()
    nm_u1 = await bridge_u.observe()
    await bridge_u.act(nm_u1, "type", 0, "Golden Gate Bridge")
    nm_u2 = await bridge_u.observe()
    unrelated_cand = nm_u2.menu.candidate(5)
    assert unrelated_cand is not None and unrelated_cand.label == "Destination"

    # Negative control 1: ambiguous 2-field match MUST NOT guess -> unverifiable
    after_ambiguous = menu_from_semantic({
        "status": "ok",
        "snapshot": {"id": "snap-4", "complete": True},
        "refs": [
            {"ref": "snap-4:2", "role": "combobox", "name": "", "value": "Golden Gate Bridge", "actions": ["type"]},
            {"ref": "snap-4:3", "role": "combobox", "name": "", "value": "Golden Gate Bridge", "actions": ["type"]},
        ],
    })
    assert rematch_typed_field(before, after_ambiguous, 0, "Golden Gate Bridge") is None
    assert verify_typed_field(before, after_ambiguous, 0, "Golden Gate Bridge")[0] == "unverifiable"

    # Negative control 2: failed type (value never applied) MUST NOT confirm (zero V0)
    after_empty = menu_from_semantic({
        "status": "ok",
        "snapshot": {"id": "snap-5", "complete": True},
        "refs": [{"ref": "snap-5:0", "role": "combobox", "name": "", "value": "", "actions": ["type"]}],
    })
    assert verify_typed_field(before, after_empty, 0, "Golden Gate Bridge")[0] == "unverifiable"

    # Negative control 3: password field NEVER rematches or confirms
    pw_before = menu_from_semantic({
        "status": "ok",
        "snapshot": {"id": "p1", "complete": True},
        "refs": [{"ref": "p1:0", "role": "password", "name": "Password", "actions": ["type"]}],
    })
    pw_after = menu_from_semantic({
        "status": "ok",
        "snapshot": {"id": "p2", "complete": True},
        "refs": [{"ref": "p2:0", "role": "password", "name": "", "value": "secret", "actions": ["type"]}],
    })
    assert rematch_typed_field(pw_before, pw_after, 0, "secret") is None
    assert verify_typed_field(pw_before, pw_after, 0, "secret")[0] == "unverifiable"


@pytest.mark.browser
def test_live_headless_cdp_aria_click_focusable_aria_disabled_scroll_and_overlay_priority(tmp_path):
    """Real headless Chrome verification of Round 3 CDP click, scroll, aria-disabled, and overlay priority."""
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    try:
        executable = browser_driver.chrome_executable()
    except RuntimeError as exc:
        pytest.skip(str(exc))

    bg_buttons = "".join(f'<button type="button">Bg {i}</button>' for i in range(REF_BUDGET + 20))
    html = f"""<!doctype html><html><head><title>R3 Live</title></head><body>
    <script>
      window.clicked = [];
      function hit(name) {{ window.clicked.push(name); }}
    </script>
    <div id="bg">{bg_buttons}</div>
    <div style="height: 2500px"></div>
    <div role="dialog" aria-modal="true">
      <div role="button" aria-label="Directions" tabindex="0" onclick="hit('directions')"><span class="ico"></span></div>
      <div role="menuitem" tabindex="0" onclick="hit('transit')">Transit</div>
      <div role="tab" aria-label="Reviews" tabindex="0" onclick="hit('reviews')">Reviews</div>
      <div role="button" aria-label="Soft Disabled" aria-disabled="true" tabindex="0" onclick="hit('soft')">Soft</div>
      <div role="button" aria-label="Hard Disabled" aria-disabled="true" onclick="hit('hard')">Hard</div>
    </div>
    </body></html>""".encode()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(html)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=lambda: server.serve_forever(poll_interval=0.05), daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_address[1]}/r3"
    chrome = cdp_launch.launch(executable, tmp_path / "profile")

    async def run():
        ops = await CdpBrowserOperations.connect(chrome)
        setup = await CdpConnection.open(chrome.browser_url)
        try:
            page = next(t for t in (await setup.send("Target.getTargets"))["targetInfos"] if t["type"] == "page")
            sess = (await setup.send("Target.attachToTarget", {"targetId": page["targetId"], "flatten": True}))["sessionId"]
            await setup.send("Page.enable", session_id=sess)
            loaded = setup.listen("Page.loadEventFired", session_id=sess)
            await setup.send("Page.navigate", {"url": url}, session_id=sess)
            await asyncio.wait_for(loaded.get(), 10)
            setup.unlisten(loaded)

            bridge = BrowserBridge(None, chrome.pid, 0, operations=ops, policy=ExecutionPolicy("background_only"))
            await bridge.attach()
            nm = await bridge.observe()
            # Open dialog controls must appear ahead of the 320 background buttons
            top_labels = [c.label for c in nm.menu.candidates[:5]]
            assert "Directions" in top_labels
            assert "Transit" in top_labels
            assert "Reviews" in top_labels
            # Both focusable and non-focusable aria-disabled="true" controls stay non-actionable (#6)
            all_labels = [c.label for c in nm.menu.candidates]
            assert "Soft Disabled" not in all_labels
            assert "Hard Disabled" not in all_labels

            for label in ("Directions", "Transit", "Reviews"):
                nm = await bridge.observe()
                cand = next(c for c in nm.menu.candidates if c.label == label)
                eff = await bridge.act(nm, "click", cand.id)
                assert eff.dispatched is True, (label, eff)

            clicked = (await setup.send(
                "Runtime.evaluate", {"expression": "window.clicked", "returnByValue": True}, session_id=sess
            ))["result"]["value"]
            assert clicked == ["directions", "transit", "reviews"]

            # Even if a control becomes aria-disabled="true" AFTER snapshot, ACTIVATE refuses with button_disabled (#6)
            nm_before_disable = await bridge.observe()
            reviews_cand = next(c for c in nm_before_disable.menu.candidates if c.label == "Reviews")
            await setup.send(
                "Runtime.evaluate",
                {
                    "expression": "document.querySelector('[aria-label=\"Reviews\"]').setAttribute('aria-disabled', 'true')",
                    "returnByValue": True,
                },
                session_id=sess,
            )
            refused_disabled = await bridge.act(nm_before_disable, "click", reviews_cand.id)
            assert refused_disabled.dispatched is False
            assert refused_disabled.error_code in ("button_disabled", "button_changed")
            clicked_after = (await setup.send(
                "Runtime.evaluate", {"expression": "window.clicked", "returnByValue": True}, session_id=sess
            ))["result"]["value"]
            assert clicked_after == ["directions", "transit", "reviews"]

            # Real CDP scroll
            nm = await bridge.observe()
            scroll_eff = await bridge.scroll(nm, "down", amount=500)
            assert scroll_eff.effect == "confirmed" and scroll_eff.dispatched is True
            scroll_y = (await setup.send(
                "Runtime.evaluate", {"expression": "window.scrollY", "returnByValue": True}, session_id=sess
            ))["result"]["value"]
            assert scroll_y >= 400
        finally:
            await setup.close()
            await ops.close()

    try:
        asyncio.run(run())
    finally:
        cdp_launch.stop(chrome)
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


# ---------------------------------------------------------------------------
# 7. Round 3 remediation regressions (#4 holder scroll, #5 CDP send boundary)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_holder_routes_scroll_with_custody_and_refuses_explicit_element_scroll_on_non_scroll_adapter(
    monkeypatch,
):
    from jevdual import browser_session_holder as bsh

    class NonScrollOps:
        async def prepare(self, *, pid: int, window_id: int):
            return BrowserReply("ok", "ok", False, {})

    holder = bsh.Holder(
        driver=None,
        operations=bsh.PrepareOnce(NonScrollOps()),
        identity={"nonce": "n1", "chrome_pid": 4242, "window_id": 7},
        idle_s=60.0,
        clients=lambda: [{"pid": 99999, "command": "other-client"}],
    )
    # 1) Second DevTools client check fires on scroll (it is in SENDING!)
    assert "scroll" in bsh.SENDING
    assert "scroll" in bsh.OPERATIONS
    resp_client = await holder.handle(
        {
            "nonce": "n1",
            "method": "scroll",
            "args": {"target_id": "t1", "tab_id": None, "direction": "down", "amount": 400},
        }
    )
    assert resp_client["ok"] is True
    reply_client = bsh.reply_from_wire(resp_client["reply"])
    assert reply_client.dispatched is False and reply_client.refusal is not None
    assert reply_client.refusal.code == "browser_second_client"

    # 2) Explicit element scroll on non-scroll adapter refuses cleanly (never drops element to scroll viewport)
    holder_clean = bsh.Holder(
        driver=None,
        operations=bsh.PrepareOnce(NonScrollOps()),
        identity={"nonce": "n1", "chrome_pid": 4242, "chrome_incarnation": "1234.5", "port": 9333, "window_id": 7},
        idle_s=60.0,
        clients=None,
    )
    resp_el = await holder_clean.handle(
        {
            "nonce": "n1",
            "method": "scroll",
            "args": {"target_id": "t1", "tab_id": None, "ref": "s:1", "direction": "down", "amount": 400},
        }
    )
    reply_el = bsh.reply_from_wire(resp_el["reply"])
    assert reply_el.dispatched is False and reply_el.refusal is not None
    assert reply_el.refusal.code == "unsupported_operation"

    # 3) Viewport scroll inside holder requires pinned /json/list page_target_id (distinct from effector target_id)
    #    and fails closed with scroll_unavailable when unpinned!
    resp_unpinned = await holder_clean.handle(
        {
            "nonce": "n1",
            "method": "scroll",
            "args": {"target_id": "cua-tab-1", "tab_id": None, "direction": "down", "amount": 350},
        }
    )
    reply_unpinned = bsh.reply_from_wire(resp_unpinned["reply"])
    assert reply_unpinned.dispatched is False and reply_unpinned.refusal is not None
    assert reply_unpinned.refusal.code == "scroll_unavailable"

    seen: list[dict] = []

    async def fake_vp_scroll(**kwargs):
        seen.append(kwargs)
        return BrowserReply("ok", "scrolled viewport down", False, {"status": "ok"}, dispatched=True, effect="confirmed")

    real_vp_scroll = browser_driver.cdp_viewport_scroll
    monkeypatch.setattr(browser_driver, "cdp_viewport_scroll", fake_vp_scroll)
    resp_vp = await holder_clean.handle(
        {
            "nonce": "n1",
            "method": "scroll",
            "args": {
                "target_id": "cua-tab-1",
                "tab_id": None,
                "page_target_id": "CDP-PAGE-PIN-99",
                "direction": "down",
                "amount": 350,
            },
        }
    )
    reply_vp = bsh.reply_from_wire(resp_vp["reply"])
    assert reply_vp.dispatched is True and reply_vp.effect == "confirmed"
    assert seen == [
        {
            "chrome_pid_expected": 4242,
            "target_id": "CDP-PAGE-PIN-99",
            "direction": "down",
            "amount": 350,
            "port": 9333,
            "incarnation": "1234.5",
        }
    ]

    # 3a) Integration: BrowserBridge -> RemoteBrowserOperations -> Holder passes pinned /json/list id
    #     ("CDP-PAGE-PIN-99"), NOT effector target_id ("cua-tab-1")!
    remote_ops = bsh.RemoteBrowserOperations.__new__(bsh.RemoteBrowserOperations)

    async def _direct_op(self, name: str, **kwargs):
        if name == "bind":
            return BrowserReply(
                "ok",
                "bound",
                False,
                {
                    "status": "ok",
                    "target_id": "cua-tab-1",
                    "tabs": [{"tab_id": "tab-1", "active": True, "url": "https://maps.invalid"}],
                },
            )
        if name == "snapshot":
            return BrowserReply(
                "ok",
                "ok",
                False,
                {
                    "status": "ok",
                    "page": {"url": "https://maps.invalid", "title": "Maps"},
                    "snapshot": {"id": "snap-pin-1", "complete": True},
                    "refs": [{"ref": "snap-pin-1:1", "role": "button", "name": "Zoom", "actions": ["click"]}],
                },
            )
        res = await holder_clean.handle({"nonce": "n1", "method": name, "args": kwargs})
        return bsh.reply_from_wire(res["reply"])

    remote_ops._op = _direct_op.__get__(remote_ops)
    seen.clear()
    pinned_bridge = BrowserBridge(
        None,
        4242,
        7,
        operations=remote_ops,
        policy=ExecutionPolicy("background_only"),
    )
    pinned_bridge.target_pin = {"pid": 4242, "port": 9333, "target": "CDP-PAGE-PIN-99"}
    monkeypatch.setattr(pinned_bridge, "_validate_pin", lambda *_a, **_kw: asyncio.sleep(0))
    await pinned_bridge.attach()
    nm_pin = await pinned_bridge.observe()
    eff_pin = await pinned_bridge.scroll(nm_pin, "down", amount=420)
    assert eff_pin.dispatched is True and eff_pin.effect == "confirmed"
    assert seen == [
        {
            "chrome_pid_expected": 4242,
            "target_id": "CDP-PAGE-PIN-99",
            "direction": "down",
            "amount": 420,
            "port": 9333,
            "incarnation": "1234.5",
        }
    ]

    # 3b) R3P5 #7: connect() failure inside cdp_viewport_scroll returns dispatched=False (scroll_unavailable)
    import io
    import urllib.request

    class _Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    class _FakeOpener:
        def open(self, *_a, **_kw):
            return _Resp(json.dumps([{"id": "t1", "webSocketDebuggerUrl": "ws://127.0.0.1:9333/devtools/page/t1"}]).encode())

    monkeypatch.setattr(browser_driver, "chrome_pid", lambda: 4242)
    monkeypatch.setattr(browser_driver, "_incarnation", lambda _pid: 1234.5)
    monkeypatch.setattr(urllib.request, "build_opener", lambda *_a, **_kw: _FakeOpener())

    async def _fail_connect(*_a, **_kw):
        raise ConnectionRefusedError("ws refused")

    import websockets.asyncio.client as ws_client

    monkeypatch.setattr(ws_client, "connect", _fail_connect)
    conn_fail = await real_vp_scroll(
        chrome_pid_expected=4242,
        target_id="t1",
        direction="down",
        amount=300,
        port=9333,
        incarnation="1234.5",
    )
    assert conn_fail.dispatched is False and conn_fail.refusal is not None
    assert conn_fail.refusal.code == "scroll_unavailable"

    # 4) Filmed mode refuses scroll cleanly before dispatch
    snap = {
        "status": "ok",
        "page": {"url": "https://maps.invalid", "title": "Maps"},
        "snapshot": {"id": "snap-1", "complete": True},
        "refs": [{"ref": "snap-1:1", "role": "button", "name": "Reviews", "actions": ["click"]}],
    }
    ops = _ScriptedOps([snap])

    class FakeFilmed:
        def check(self):
            return None

    bridge = BrowserBridge(None, 42, 7, operations=ops, policy=ExecutionPolicy("background_only"))
    bridge.filmed = FakeFilmed()
    await bridge.attach()
    nm = await bridge.observe()
    filmed_eff = await bridge.scroll(nm, "down", amount=300)
    assert (filmed_eff.effect, filmed_eff.dispatched, filmed_eff.error_code) == (
        "refused",
        False,
        "filmed_scroll_unsupported",
    )
    assert ops.scrolls == []


@pytest.mark.asyncio
async def test_cdp_send_boundary_preserves_preflight_refusal_and_marks_post_send_scroll_unknown():
    from jevdual.effectors.cdp.click import ButtonTarget
    from jevdual.effectors.cdp.operations import RefBinding

    # (a) Crash queued during click admission -> typed preflight refusal (dispatched=False), NO _click_unknown latch!
    ws_click = _FakeWs()
    conn_click = CdpConnection(ws_click)
    chrome = SimpleNamespace(pid=99, incarnation=1.0, alive=lambda: True)
    ops_click = CdpBrowserOperations(chrome, conn_click)
    ops_click._ensure_session_listeners("sess-1")
    binding = RefBinding(
        incarnation=1.0,
        context_id="ctx-1",
        target_id="t1",
        session_id="sess-1",
        frame_id="f1",
        loader_id="l1",
        backend_node_id=10,
        execution_context_id=5,
        button=ButtonTarget('{"tag":"button","attrs":[["type","button"]],"text":"Go","ancestors":[]}'),
        document_token="doc-tok",
    )

    async def fake_validate(**_kwargs):
        return binding

    async def drive_click():
        seen_ids: set[int] = set()
        while True:
            for msg in list(ws_click.sent):
                mid = msg["id"]
                if mid in seen_ids:
                    continue
                seen_ids.add(mid)
                if msg["method"] == "DOM.resolveNode":
                    ws_click.push({"id": mid, "result": {"object": {"objectId": "obj-1"}}})
                elif msg["method"] == "Runtime.releaseObject":
                    ws_click.push({"id": mid, "result": {}})
            await asyncio.sleep(0.005)

    async def crash_during_admission(_b):
        ws_click.push({"method": "Inspector.targetCrashed", "sessionId": "sess-1", "params": {}})
        await asyncio.sleep(0.02)

    ops_click.validate = fake_validate  # type: ignore[method-assign]
    drv_click = asyncio.create_task(drive_click())
    try:
        reply = await ops_click.click(
            target_id="t1", tab_id="tab1", ref="s:1", input_route="dom_event", admission=crash_during_admission
        )
    finally:
        drv_click.cancel()
        await conn_click.close()
    assert reply.dispatched is False
    assert reply.refusal is not None and reply.refusal.code == "target_crashed"
    assert ops_click._click_unknown is False
    assert not any(m["method"] == "Runtime.callFunctionOn" for m in ws_click.sent)

    # (b) Scroll interrupted AFTER Runtime.callFunctionOn was sent -> uncertain (dispatched=None, delivery="unknown")
    ws_scroll = _FakeWs()
    conn_scroll = CdpConnection(ws_scroll)
    ops_scroll = CdpBrowserOperations(chrome, conn_scroll)
    ops_scroll._sessions["tab2"] = "sess-2"
    ops_scroll._contexts["tab2"] = "ctx-2"

    async def drive_scroll():
        seen_ids: set[int] = set()
        while True:
            for msg in list(ws_scroll.sent):
                mid = msg["id"]
                if mid in seen_ids:
                    continue
                seen_ids.add(mid)
                m = msg["method"]
                if m == "Target.getTargets":
                    ws_scroll.push({
                        "id": mid,
                        "result": {
                            "targetInfos": [
                                {
                                    "targetId": "tab2",
                                    "type": "page",
                                    "url": "https://a.invalid",
                                    "browserContextId": "ctx-2",
                                }
                            ]
                        },
                    })
                elif m == "Page.getFrameTree":
                    ws_scroll.push({
                        "id": mid,
                        "result": {"frameTree": {"frame": {"id": "f2", "loaderId": "l2", "url": "https://a.invalid"}}},
                    })
                elif m == "Page.createIsolatedWorld":
                    ws_scroll.push({"id": mid, "result": {"executionContextId": 9}})
                elif m == "Runtime.callFunctionOn":
                    # Inject blocking dialog while scroll call is already in flight!
                    ws_scroll.push({
                        "method": "Page.javascriptDialogOpening",
                        "sessionId": "sess-2",
                        "params": {"type": "alert", "message": "wait"},
                    })
            await asyncio.sleep(0.005)

    drv_scroll = asyncio.create_task(drive_scroll())
    try:
        scroll_reply = await ops_scroll.scroll(
            target_id="cdp:99:1.0", tab_id="tab2", ref=None, direction="down", amount=400
        )
    finally:
        drv_scroll.cancel()
        await conn_scroll.close()
    assert scroll_reply.dispatched is None
    assert scroll_reply.refusal is not None
    assert scroll_reply.refusal.code == "browser_delivery_unknown"
    assert scroll_reply.refusal.delivery == "unknown"
