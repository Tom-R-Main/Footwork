"""Round 3 Track C regression tests: native AX reliability, real-app targeting, safety & upstream cua fixes."""

from __future__ import annotations

import asyncio
import ctypes
import json
import sys
import tomllib
from pathlib import Path
from types import SimpleNamespace

import pytest
from jevdual import ax, native
from jevdual.arbiter import ArbiterPolicy
from jevdual.authorize import Authorizer, action_for
from jevdual.menu import (
    Candidate,
    Menu,
    MenuBudget,
    filter_actionable_candidates,
    is_non_actionable_statictext,
    read_candidate_text,
)
from jevdual.native import (
    NativeBridge,
    NativeBridgeError,
    check_stale_numeric_ref,
    effect_from_action_result,
    has_foreground_web_text_capability,
    menu_from_snapshot,
    require_foreground_web_text_runtime,
    verify_typed_field_match,
)
from jevdual.posture import ExecutionPolicy, LinuxActivity


def _cua_stub(monkeypatch):
    stub = SimpleNamespace(
        GetWindowStateInput=lambda **kw: kw,
        ClickInput=lambda **kw: kw,
        PressKeyInput=lambda **kw: kw,
        InvokeMenuInput=lambda **kw: kw,
        HotkeyInput=lambda **kw: kw,
        ClickPosition=SimpleNamespace(ELEMENT=lambda element_token: ("element", element_token)),
        InputDeliveryMode=SimpleNamespace(BACKGROUND="background", FOREGROUND="foreground"),
        ActionTarget=SimpleNamespace(WINDOW=lambda pid, window_id: ("window", pid, window_id)),
    )
    monkeypatch.setitem(sys.modules, "cua_driver", stub)


def _ok_result(effect="CONFIRMED", route="ACCESSIBILITY", mode="BACKGROUND", count=1, summary="ok"):
    return SimpleNamespace(
        action=SimpleNamespace(
            effect=SimpleNamespace(name=effect),
            route=SimpleNamespace(name=route),
            delivery=SimpleNamespace(mode=SimpleNamespace(name=mode), delivered_count=count),
            evidence=[],
            summary=summary,
            error=None,
        ),
        text=summary,
        is_error=False,
        error_code=None,
    )


def _snap(elements, *, snap_id="s00000001", app="Google Chrome", title="Google Maps", pid=77, wid=101, **extra):
    return {
        "snapshot_id": snap_id,
        "pid": pid,
        "window_id": wid,
        "app_name": app,
        "window_title": title,
        "elements_complete": True,
        "truncated": False,
        "degraded": False,
        "tree_markdown": "",
        "elements": elements,
        **extra,
    }


def _el(index, role, label="", *, parent=None, actions=("AXPress",), **extra):
    return {
        "element_index": index,
        "element_token": f"tok:{index}",
        "role": role,
        "label": label,
        "parent_index": parent,
        "actions": list(actions),
        "enabled": True,
        **extra,
    }


# ---------------------------------------------------------------------------
# 1. P0 — Stale numeric ID wrong-target dispatch (V1 -> V4 stale_ref)
# ---------------------------------------------------------------------------


def test_stale_numeric_id_refused_before_dispatch_on_google_maps_shift(monkeypatch, mac_native_contract):
    """After Zoom in mutates the DOM so [41] shifts from 'Layers' to 'Show imagery',
    dispatching numeric ID 41 against the prior snapshot refuses with stale_ref before input."""
    _cua_stub(monkeypatch)
    snap1 = _snap(
        [_el(36, "AXButton", "Zoom in"), _el(41, "AXButton", "Layers")],
        snap_id="s00000001",
    )
    snap2 = _snap(
        [_el(36, "AXButton", "Zoom in"), _el(41, "AXButton", "Show imagery")],
        snap_id="s00000002",
    )
    calls = []

    class Driver:
        def __init__(self):
            self.snaps = [snap1, snap2]

        async def get_window_state(self, _inp):
            return self.snaps.pop(0) if len(self.snaps) > 1 else self.snaps[0]

        async def click(self, inp):
            calls.append(("click", inp))
            return _ok_result()

    bridge = NativeBridge(Driver(), pid=77, window_id=101, ax=SimpleNamespace())
    nm1 = asyncio.run(bridge.observe())
    nm2 = asyncio.run(bridge.observe())

    # 1a. Refuses via explicit prior=nm1
    eff_prior = asyncio.run(bridge.act(nm2, "click", 41, prior=nm1))
    assert eff_prior.dispatched is False
    assert eff_prior.effect == "refused"
    assert eff_prior.error_code == "stale_ref"
    assert eff_prior.delivered_count == 0
    assert eff_prior.delivery_basis == "qualified_gate"
    assert "Layers" in eff_prior.summary and "Show imagery" in eff_prior.summary
    assert calls == []

    # 1b. Refuses via snapshot_id lookup in bridge history
    eff_snap = asyncio.run(bridge.act(nm2, "click", 41, snapshot_id="s00000001"))
    assert eff_snap.dispatched is False and eff_snap.effect == "refused" and eff_snap.error_code == "stale_ref"
    assert "Layers" in eff_snap.summary and "Show imagery" in eff_snap.summary
    assert calls == []

    # 1c. Refuses via expected_label / expected_role
    eff_exp = asyncio.run(bridge.act(nm2, "click", 41, expected_label="Layers", expected_role="button"))
    assert eff_exp.dispatched is False and eff_exp.effect == "refused" and eff_exp.error_code == "stale_ref"
    assert calls == []

    # 1d. Unchanged ID [36] ('Zoom in') still dispatches cleanly
    eff_ok = asyncio.run(bridge.act(nm2, "click", 36, prior=nm1))
    assert eff_ok.dispatched is True and eff_ok.effect == "confirmed"
    assert len(calls) == 1


def test_check_stale_numeric_ref_reports_missing_and_shifted():
    nm1 = menu_from_snapshot(_snap([_el(41, "AXButton", "Layers")], snap_id="s1"))
    nm_shifted = menu_from_snapshot(_snap([_el(41, "AXButton", "Show imagery")], snap_id="s2"))
    nm_missing = menu_from_snapshot(_snap([_el(99, "AXButton", "Other")], snap_id="s3"))
    msg_shift = check_stale_numeric_ref(nm1, nm_shifted, 41)
    assert msg_shift and "Layers" in msg_shift and "Show imagery" in msg_shift
    msg_miss = check_stale_numeric_ref(nm1, nm_missing, 41)
    assert msg_miss and "Layers" in msg_miss and "missing" in msg_miss
    assert check_stale_numeric_ref(nm1, nm1, 41) is None


# ---------------------------------------------------------------------------
# 2. P0 — Pre-dispatch CUA driver refusals (V0[field_untruthful] eliminated)
# ---------------------------------------------------------------------------


def test_pre_dispatch_cua_refusals_classify_as_not_dispatched(monkeypatch, mac_native_contract):
    _cua_stub(monkeypatch)

    # 2a. Typed DriverError.Tool from driver.click on Notion AXPopUpButton ('Not opened:')
    class FakeToolError(Exception):
        def __init__(self, tool, message, error_code):
            super().__init__(message)
            self.tool = tool
            self.message = message
            self.error_code = error_code

    class ClickRefusalDriver:
        def __init__(self):
            self.obs_count = 0

        async def get_window_state(self, _inp):
            self.obs_count += 1
            return _snap([_el(14, "AXPopUpButton", "New page", in_web_content=True)], app="Google Chrome", title="Notion")

        async def click(self, _inp):
            raise FakeToolError(
                "click",
                'Not opened: [14] AXPopUpButton "New page" is a web dropdown (<select>).',
                "select_menu_would_raise_window",
            )

    driver = ClickRefusalDriver()
    bridge = NativeBridge(driver, pid=77, window_id=101, ax=SimpleNamespace())
    nm = asyncio.run(bridge.observe())
    assert driver.obs_count == 1
    eff = asyncio.run(bridge.act(nm, "click", 14))
    assert eff.dispatched is False
    assert eff.effect == "refused"
    assert eff.error_code == "select_menu_would_raise_window"
    assert eff.delivered_count == 0
    assert eff.delivery_basis == "qualified_gate"
    assert driver.obs_count == 1  # no post-action AX re-observation on refusal

    # 2b. ToolResult with 'Background delivery is not available' (Grok Bot type_text)
    bg_refusal = SimpleNamespace(
        action=None,
        is_error=True,
        error_code="background_unavailable",
        text="Background delivery is not available.",
        structured_json=json.dumps({
            "code": "background_unavailable",
            "suggestion": "Retry with delivery_mode: foreground",
            "escalation": {"recommended": "foreground", "reason": "electron"},
        }),
    )
    eff_bg = effect_from_action_result("type", 5, "Prompt", bg_refusal)
    assert eff_bg.dispatched is False
    assert eff_bg.effect == "refused"
    assert eff_bg.error_code == "background_unavailable"
    assert eff_bg.delivered_count == 0
    assert eff_bg.delivery_basis == "qualified_gate"

    # 2c. ToolResult with 'Not opened:' text (without structured_json)
    not_opened = SimpleNamespace(
        action=None,
        is_error=True,
        error_code=None,
        text='Not opened: [14] AXPopUpButton "New page" is a web dropdown (<select>)',
    )
    eff_no = effect_from_action_result("click", 14, "New page", not_opened)
    assert eff_no.dispatched is False
    assert eff_no.effect == "refused"
    assert eff_no.error_code == "select_menu_would_raise_window"

    # 2d. Structured requires_foreground refusal
    req_fg = SimpleNamespace(
        action=None,
        is_error=True,
        error_code="requires_foreground",
        text="This action requires_foreground delivery.",
        structured_json=json.dumps({"code": "requires_foreground", "effect": "refused"}),
    )
    eff_fg = effect_from_action_result("menu", -1, "View > All Processes", req_fg)
    assert eff_fg.dispatched is False and eff_fg.effect == "refused" and eff_fg.error_code == "requires_foreground"

    # 2e. Negative control: opaque unstructured error stays uncertain (dispatched=True)
    opaque = SimpleNamespace(action=None, text="nope", is_error=True, error_code="background_unavailable")
    eff_opaque = effect_from_action_result("click", 1, "x", opaque)
    assert eff_opaque.effect == "unverifiable" and eff_opaque.dispatched is True


def test_type_web_skips_post_action_observe_when_driver_refuses(monkeypatch, mac_native_contract):
    _cua_stub(monkeypatch)
    obs_calls = 0

    class RefusingTypeDriver:
        async def get_window_state(self, _inp):
            nonlocal obs_calls
            obs_calls += 1
            return _snap([_el(5, "AXTextArea", "Prompt", in_web_content=True, actions=[])], app="Grok Bot")

        async def call_tool(self, name, _args):
            assert name == "type_text"
            return SimpleNamespace(
                action=None,
                is_error=True,
                error_code="background_unavailable",
                text="Background delivery is not available.",
                structured_json=json.dumps({
                    "code": "background_unavailable",
                    "escalation": {"recommended": "foreground"},
                }),
            )

    bridge = NativeBridge(RefusingTypeDriver(), pid=77, window_id=101, ax=SimpleNamespace())
    nm = asyncio.run(bridge.observe())
    assert obs_calls == 1
    eff = asyncio.run(bridge.act(nm, "type", 5, "hello"))
    assert eff.dispatched is False and eff.effect == "refused" and eff.error_code == "background_unavailable"
    assert obs_calls == 1  # skipped expensive post-action AX re-observe!


# ---------------------------------------------------------------------------
# 3. P0 — --web-text-delivery foreground capability check
# ---------------------------------------------------------------------------


def test_foreground_web_text_capability_accepts_pinned_and_future_versions(monkeypatch):
    pyproject = Path(__file__).resolve().parents[1] / "pyproject.toml"
    proj = tomllib.loads(pyproject.read_text())["project"]
    all_deps = [*proj.get("dependencies", ()), *(d for group in proj.get("optional-dependencies", {}).values() for d in group)]
    pinned = next(d.split("==", 1)[1].split(";", 1)[0].strip() for d in all_deps if d.startswith("cua-driver=="))

    # Current pinned build (...locate10.row4.trace2.parent1.edge1) and earlier qualified pins MUST pass!
    assert has_foreground_web_text_capability(pinned) is True
    assert has_foreground_web_text_capability("0.46.0+footwork.5486b624.cleanup2.focus1") is True

    # Arbitrary/unpinned versions (including forged focus1 or untested 0.80.0) MUST fail closed!
    assert has_foreground_web_text_capability("0.10.0+forged.focus1") is False
    assert has_foreground_web_text_capability("0.80.0") is False
    assert has_foreground_web_text_capability("0.46.0+footwork.5486b624.cleanup2") is False
    assert has_foreground_web_text_capability("0.46.0") is False
    assert has_foreground_web_text_capability("0.72.9") is False
    assert has_foreground_web_text_capability("") is False

    monkeypatch.setattr(native, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(native, "_foreground_web_text_version", lambda: pinned)
    require_foreground_web_text_runtime()  # must not raise

    monkeypatch.setattr(native, "sys", SimpleNamespace(platform="linux"))
    with pytest.raises(NativeBridgeError) as exc:
        require_foreground_web_text_runtime()
    assert exc.value.reason == "foreground_web_text_runtime_unqualified"


# ---------------------------------------------------------------------------
# 4. P0 — Upstream cua macOS AX & typing safety (#7077, #9253, #9135, #8980)
# ---------------------------------------------------------------------------


def test_type_web_sets_delay_ms_1_on_unfilmed_macos(monkeypatch, mac_native_contract):
    """cua #7077: delay_ms=0 drops 0/620 chars silently in background Chrome; pass delay_ms=1."""
    _cua_stub(monkeypatch)
    sent = []

    class TypingDriver:
        def __init__(self):
            self.typed = ""

        async def get_window_state(self, _inp):
            return _snap([
                _el(7, "AXTextField", "Search", value=self.typed, in_web_content=True, actions=[]),
            ])

        async def call_tool(self, name, args_json):
            args = json.loads(args_json)
            sent.append((name, args))
            self.typed = args["text"]
            return _ok_result()

    bridge = NativeBridge(TypingDriver(), pid=77, window_id=101, ax=SimpleNamespace())
    nm = asyncio.run(bridge.observe())
    eff = asyncio.run(bridge.act(nm, "type", 7, "Golden Gate"))
    assert eff.effect == "confirmed"
    assert len(sent) == 1 and sent[0][0] == "type_text"
    assert sent[0][1]["delay_ms"] == 1


def test_ax_applies_bounded_messaging_timeout(monkeypatch):
    """cua #9253: app and system AX elements get AXUIElementSetMessagingTimeout."""
    timeouts = []
    app_obj = {"AXRole": "AXApplication", "AXWindows": []}
    sys_obj = {"AXRole": "AXSystemWide"}

    monkeypatch.setitem(sys.modules, "objc", SimpleNamespace(pyobjc_id=id))
    monkeypatch.setitem(
        sys.modules,
        "ApplicationServices",
        SimpleNamespace(
            AXUIElementCreateApplication=lambda pid: app_obj,
            AXUIElementCreateSystemWide=lambda: sys_obj,
            AXUIElementSetMessagingTimeout=lambda el, secs: timeouts.append((el, secs)) or 0,
            AXUIElementSetAttributeValue=lambda el, name, val: 0,
            AXUIElementCopyElementAtPosition=lambda el, x, y, _: (-25212, None),
        ),
    )
    monkeypatch.setattr(ax, "_attr", lambda el, name: el.get(name) if isinstance(el, dict) else None)

    assert ax.show_web_content(77) == "AXManualAccessibility"
    assert ax.menu_paths(77) == []
    assert ax.web_area_at(10.0, 10.0) == (None, False)
    assert any(el is app_obj and 0.5 <= secs <= 3.0 for el, secs in timeouts)
    assert any(el is sys_obj and 0.5 <= secs <= 3.0 for el, secs in timeouts)


def test_ax_insert_at_end_guards_against_macos_libreoffice(monkeypatch, mac_native_contract):
    """cua #9135: writing AXSelectedText crashes LibreOffice ImpEditEngine::ImpInsertText."""
    writes = []
    lo_app = {"AXRole": "AXApplication", "AXTitle": "LibreOffice"}
    lo_field = {"AXRole": "AXTextArea", "AXValue": "hello", "_pid": 55, "AXParent": lo_app}

    monkeypatch.setitem(
        sys.modules,
        "ApplicationServices",
        SimpleNamespace(
            AXUIElementCreateApplication=lambda pid: lo_app,
            AXUIElementGetPid=lambda el, _: (0, el.get("_pid", 55)),
            AXUIElementIsAttributeSettable=lambda el, name, _: (0, True),
            AXUIElementSetAttributeValue=lambda *args: writes.append(args) or 0,
            AXValueCreate=lambda *args: ("range", args),
            kAXValueCFRangeType=1,
        ),
    )
    monkeypatch.setitem(sys.modules, "Foundation", SimpleNamespace(NSMakeRange=lambda loc, length: (loc, length)))
    monkeypatch.setattr(ax, "_attr", lambda el, name: el.get(name) if isinstance(el, dict) else None)

    assert ax.can_insert(lo_field) is False
    with pytest.raises(ax.AXError) as exc:
        ax.insert_at_end(lo_field, " world")
    assert exc.value.reason == "insert_unsupported_libreoffice"
    assert writes == []  # zero AX writes attempted!

    # NativeBridge._append treats insert_unsupported_libreoffice as refused (dispatched=False)
    class LOBridgeAX:
        AXError = ax.AXError
        Frame = ax.Frame

        def resolve(self, pid, wid, role, frame):
            return lo_field

        def value(self, el):
            return "hello"

        def insert_at_end(self, el, text, *, expect=None):
            return ax.insert_at_end(el, text, expect=expect)

    nm = menu_from_snapshot(_snap([_el(1, "AXTextArea", "Document", value="hello", actions=[])], app="LibreOffice"))
    bridge = NativeBridge(SimpleNamespace(), pid=55, window_id=101, ax=LOBridgeAX())
    bridge.last = nm
    eff = asyncio.run(bridge.act(nm, "append", 1, "world"))
    assert eff.dispatched is False
    assert eff.effect == "refused"
    assert eff.error_code == "insert_unsupported_libreoffice"


def test_ax_window_element_falls_back_to_focused_and_main_window_off_space(monkeypatch):
    """cua #8980: off-Space windows absent from AXWindows resolve via AXFocusedWindow/AXMainWindow."""
    off_space_focused = {"AXRole": "AXWindow", "_pid": 77, "_wid": 50001}
    off_space_main = {"AXRole": "AXWindow", "_pid": 77, "_wid": 50002}
    foreign_window = {"AXRole": "AXWindow", "_pid": 99, "_wid": 50003}
    app = {
        "AXWindows": [],  # empty because windows are on another Space
        "AXFocusedWindow": off_space_focused,
        "AXMainWindow": off_space_main,
    }
    pointers = {}

    def ptr(el):
        pointers[id(el)] = el
        return id(el)

    def get_win(p, out):
        wid = pointers[p].get("_wid", 0)
        ctypes.cast(out, ctypes.POINTER(ctypes.c_uint32))[0] = wid
        return 0 if wid else -25212

    monkeypatch.setitem(sys.modules, "objc", SimpleNamespace(pyobjc_id=ptr))
    monkeypatch.setitem(sys.modules, "CoreFoundation", SimpleNamespace(CFEqual=lambda a, b: a is b))
    monkeypatch.setitem(
        sys.modules,
        "ApplicationServices",
        SimpleNamespace(
            AXUIElementCreateApplication=lambda pid: app,
            AXUIElementGetPid=lambda el, _: (0, el.get("_pid")),
        ),
    )
    monkeypatch.setattr(ax, "_hi", lambda: get_win)
    monkeypatch.setattr(ax, "_attr", lambda el, name: el.get(name) if isinstance(el, dict) else None)

    assert ax.window_element(77, 50001) is off_space_focused
    assert ax.window_element(77, 50002) is off_space_main

    # Foreign PID must never resolve!
    app["AXFocusedWindow"] = foreign_window
    with pytest.raises(ax.AXError) as exc:
        ax.window_element(77, 50003)
    assert exc.value.reason == "window_missing"


# ---------------------------------------------------------------------------
# 5. P1 — Linux NativeBridge.key() foreground escalation
# ---------------------------------------------------------------------------


def test_linux_key_escalates_to_foreground_or_refuses_truthfully(monkeypatch):
    monkeypatch.setattr(native, "sys", SimpleNamespace(platform="linux"))
    _cua_stub(monkeypatch)
    calls = []

    class LinuxKeyDriver:
        async def call_tool(self, name, args_json):
            calls.append((name, json.loads(args_json)))
            return _ok_result(effect="UNVERIFIABLE", mode="FOREGROUND", count=1)

    snap = _snap([_el(1, "push button", "OK", actions=["click"])], app="LibreOffice")
    nm = menu_from_snapshot(snap, linux_text={})

    # 5a. background_only -> truthful refusal background_input_unsupported, zero calls
    b_bg = NativeBridge(LinuxKeyDriver(), pid=77, window_id=101, policy=ExecutionPolicy("background_only", activity=LinuxActivity()))
    b_bg.last = nm
    eff_bg = asyncio.run(b_bg.key(nm, "Return"))
    assert eff_bg.dispatched is False
    assert eff_bg.effect == "refused"
    assert eff_bg.error_code == "background_input_unsupported"
    assert calls == []

    # 5b. foreground_permitted on Linux -> platform_posture_unavailable, zero calls
    b_fp = NativeBridge(LinuxKeyDriver(), pid=77, window_id=101, policy=ExecutionPolicy("foreground_permitted", activity=LinuxActivity()))
    b_fp.last = nm
    eff_fp = asyncio.run(b_fp.key(nm, "Return"))
    assert eff_fp.dispatched is False
    assert eff_fp.effect == "refused"
    assert eff_fp.error_code == "platform_posture_unavailable"
    assert calls == []

    # 5c. exclusive_desktop -> dispatches press_key with delivery_mode="foreground"
    b_ex = NativeBridge(LinuxKeyDriver(), pid=77, window_id=101, policy=ExecutionPolicy("exclusive_desktop", activity=LinuxActivity()))
    b_ex.last = nm
    eff_ex = asyncio.run(b_ex.key(nm, "Return", ["ctrl"]))
    assert eff_ex.dispatched is True
    assert eff_ex.delivery == "foreground"
    assert calls == [("press_key", {
        "pid": 77,
        "window_id": 101,
        "key": "Return",
        "modifiers": ["ctrl"],
        "delivery_mode": "foreground",
        "session": b_ex.session,
    })]


# ---------------------------------------------------------------------------
# 6. P1 — Real-app observation, chrome preservation, AX cache, Electron wake,
#         statictext/paragraph/AXScrollArea, Authorizer enter, V3x fixes
# ---------------------------------------------------------------------------


def test_window_chrome_toolbar_and_tabgroup_survive_dense_body_cap():
    """Activity Monitor AXToolbar and Chrome AXTabGroup must never be evicted by dense bodies."""
    # Chrome: 200 AXWebArea links BEFORE AXTabGroup tabs & AXToolbar buttons
    chrome_els = [_el(1, "AXWebArea", "GitHub", actions=[])]
    chrome_els += [_el(10 + i, "AXLink", f"Repo link {i}", parent=1, in_web_content=True) for i in range(200)]
    chrome_els += [
        _el(300, "AXTabGroup", "Tabs", actions=[]),
        _el(301, "AXRadioButton", "Meetings | Notion", parent=300),
        _el(302, "AXRadioButton", "Google Maps", parent=300),
        _el(400, "AXToolbar", "Navigation", actions=[]),
        _el(401, "AXButton", "Back", parent=400),
    ]
    nm_chrome = menu_from_snapshot(_snap(chrome_els), budget=MenuBudget(native_menu_cap=15))
    chrome_labels = {c.label for c in nm_chrome.menu.candidates}
    assert {"Meetings | Notion", "Google Maps", "Back"} <= chrome_labels

    # Activity Monitor: 200 AXOutline rows BEFORE AXToolbar tabs & Search
    am_els = [_el(1, "AXOutline", "Processes", actions=[])]
    am_els += [_el(10 + i, "AXOutlineRow", f"proc_{i}", parent=1) for i in range(200)]
    am_els += [
        _el(500, "AXToolbar", "Toolbar", actions=[]),
        _el(501, "AXRadioButton", "CPU", parent=500),
        _el(502, "AXRadioButton", "Memory", parent=500),
        _el(503, "AXSearchField", "Search", parent=500, actions=[]),
    ]
    nm_am = menu_from_snapshot(_snap(am_els, app="Activity Monitor"), budget=MenuBudget(native_menu_cap=15))
    am_labels = {c.label for c in nm_am.menu.candidates}
    assert {"CPU", "Memory", "Search"} <= am_labels


def test_truncated_activity_monitor_supplements_toolbar_via_direct_ax(monkeypatch, mac_native_contract):
    """When cua-driver exhausts its budget inside AXOutline (0 elements, truncated=True),
    NativeBridge.observe recovers AXToolbar controls via ax.window_chrome_elements."""
    _cua_stub(monkeypatch)

    class TruncatedDriver:
        async def get_window_state(self, _inp):
            return _snap([], app="Activity Monitor", title="Activity Monitor", elements_complete=False, truncated=True)

    chrome_ax = SimpleNamespace(
        window_chrome_elements=lambda pid, wid: [
            {"role": "AXRadioButton", "label": "CPU", "section": "Toolbar", "enabled": True, "selected": True, "frame": {"x": 100.0, "y": 40.0, "w": 60.0, "h": 24.0}},
            {"role": "AXSearchField", "label": "Search", "section": "Toolbar", "enabled": True, "value": "", "frame": {"x": 700.0, "y": 40.0, "w": 180.0, "h": 24.0}},
        ]
    )
    bridge = NativeBridge(TruncatedDriver(), pid=77, window_id=101, ax=chrome_ax)
    nm = asyncio.run(bridge.observe())
    labels = {c.label for c in nm.menu.candidates}
    assert {"CPU", "Search"} <= labels


def test_observe_uses_single_walk_ax_role_index_instead_of_per_element_resolve(monkeypatch, mac_native_contract):
    """Observing rich pages should walk the AX tree ONCE via index_window_roles instead of O(N) root walks."""
    _cua_stub(monkeypatch)
    index_calls = []
    resolve_calls = []
    els = [
        _el(i, "AXLink", f"Link {i}", frame={"x": float(i * 10), "y": 10.0, "w": 8.0, "h": 12.0}, in_web_content=True)
        for i in range(1, 16)
    ]

    class FakeAXEl:
        def __init__(self, idx):
            self.idx = idx

    fake_nodes = [FakeAXEl(i) for i in range(1, 16)]

    class IndexedAX:
        AXError = ax.AXError
        Frame = ax.Frame

        def index_window_roles(self, pid, wid, roles):
            index_calls.append((pid, wid, set(roles)))
            return "win", {"AXLink": fake_nodes}

        def resolve(self, *args):
            resolve_calls.append(args)
            raise AssertionError("should not fall back to per-element resolve when indexed")

        def frame_of(self, el):
            return ax.Frame(float(el.idx * 10), 10.0, 8.0, 12.0)

        def link_url(self, el, *, label=None):
            return f"https://example.test/{el.idx}"

    class Driver:
        async def get_window_state(self, _inp):
            return _snap(els)

    bridge = NativeBridge(Driver(), pid=77, window_id=101, ax=IndexedAX())
    nm = asyncio.run(bridge.observe())
    assert len(index_calls) == 1
    assert resolve_calls == []
    assert nm.menu.candidate(1).href == "https://example.test/1"
    assert nm.menu.candidate(15).href == "https://example.test/15"


def test_electron_ax_wake_and_asleep_diagnostic(monkeypatch, mac_native_contract):
    """Electron windows with 0 web elements call ax.show_web_content(pid) and retry once;
    if still empty, surface electron_ax_asleep_requires_foreground."""
    _cua_stub(monkeypatch)
    woke_pids = []

    class AsleepDriver:
        def __init__(self, wake_on_second: bool):
            self.wake_on_second = wake_on_second
            self.calls = 0

        async def get_window_state(self, _inp):
            self.calls += 1
            if self.wake_on_second and self.calls >= 2:
                return _snap([_el(1, "AXButton", "Containers", in_web_content=True)], app="Docker Desktop")
            return _snap([], app="Docker Desktop", elements_complete=False)

    fake_ax = SimpleNamespace(show_web_content=lambda pid: woke_pids.append(pid) or "AXManualAccessibility")

    # Case A: wakes up on retry
    d_wake = AsleepDriver(wake_on_second=True)
    nm_wake = asyncio.run(NativeBridge(d_wake, pid=61958, window_id=2879, ax=fake_ax).observe())
    assert woke_pids == [61958] and d_wake.calls == 2
    assert any(c.label == "Containers" for c in nm_wake.menu.candidates)
    assert "electron_ax_asleep_requires_foreground" not in nm_wake.menu.omitted

    # Case B: stays occluded/asleep -> actionable diagnostic flag
    woke_pids.clear()
    d_asleep = AsleepDriver(wake_on_second=False)
    nm_asleep = asyncio.run(NativeBridge(d_asleep, pid=61958, window_id=2879, ax=fake_ax).observe())
    assert woke_pids == [61958] and d_asleep.calls == 2
    assert nm_asleep.menu.omitted.get("electron_ax_asleep_requires_foreground") == 1


def test_accesskit_statictext_excluded_while_popup_list_statictext_kept():
    """MaterialCraft AccessKit [129] AXStaticText 'Label' must not collide with [130] AXTextField 'Label',
    while dropdown AXList AXStaticText options remain clickable."""
    mc_snap = _snap(
        [
            _el(129, "AXStaticText", "Label", actions=["AXPress"]),
            _el(130, "AXTextField", "Label", value="Concrete", actions=[]),
            _el(200, "AXList", "Options", actions=[]),
            _el(201, "AXStaticText", "Basic DNS", parent=200, selected=True, actions=["AXPress"]),
            _el(202, "AXStaticText", "Custom DNS", parent=200, actions=["AXPress"]),
        ],
        app="MaterialCraft",
    )
    nm = menu_from_snapshot(mc_snap)
    label_hits = [c for c in nm.menu.candidates if c.label == "Label"]
    assert len(label_hits) == 1 and label_hits[0].id == 130 and label_hits[0].role == "textbox"
    assert {201, 202} <= {c.id for c in nm.menu.candidates}

    # menu.py helper filters display-only statictext collisions too
    c_static = Candidate(id=129, label="Label", role="statictext", operations=("click",))
    c_box = Candidate(id=130, label="Label", role="textbox", operations=("type", "enter"))
    assert is_non_actionable_statictext(c_static) is True
    assert is_non_actionable_statictext(c_box) is False
    assert filter_actionable_candidates([c_static, c_box], operation="type") == [c_box]


def test_linux_atspi_paragraph_and_document_frame_projected(monkeypatch):
    """Editable Linux AT-SPI paragraph/document_frame projects into page_text and targetable textbox."""
    monkeypatch.setattr(native, "sys", SimpleNamespace(platform="linux"))
    _cua_stub(monkeypatch)
    snap = _snap(
        [
            _el(1, "paragraph", "Body", frame={"x": 10.0, "y": 20.0, "w": 400.0, "h": 100.0}, actions=[]),
            _el(2, "document frame", "Doc", frame={"x": 10.0, "y": 140.0, "w": 400.0, "h": 200.0}, actions=[]),
        ],
        app="LibreOffice Writer",
        tree_markdown='  - [1] paragraph = "Draft paragraph line"\n',
    )

    class LinuxDocAX:
        AXError = ax.AXError
        Frame = ax.Frame

        def resolve(self, pid, wid, role, frame):
            return (role, int(frame.y))

        def text_capabilities(self, target):
            return {"readable": True, "writable": True, "multiline": True}

        def value(self, target):
            return "Hello LibreOffice" if target[0] == "paragraph" else "Document body"

    class Driver:
        async def get_window_state(self, _inp):
            return snap

    bridge = NativeBridge(
        Driver(), pid=77, window_id=101, ax=LinuxDocAX(), policy=ExecutionPolicy("background_only", activity=LinuxActivity())
    )
    nm = asyncio.run(bridge.observe())
    assert "Hello LibreOffice" in nm.menu.page_text
    assert "Draft paragraph line" in nm.menu.page_text
    assert nm.menu.candidate(1) is not None and nm.menu.candidate(1).role == "textbox"
    assert "type" in nm.menu.candidate(1).operations and "append" in nm.menu.candidate(1).operations
    assert nm.menu.candidate(2) is not None and nm.menu.candidate(2).role == "textbox"
    assert nm.menu.omitted.get("static_text_ambiguous", 0) == 0


def test_unnamed_axscrollarea_and_scrollable_group_survive_pruning():
    """Google Maps Reviews sidebar AXScrollArea (often unlabelled) must stay scrollable, not pruned as unnamed."""
    snap = _snap(
        [
            _el(50, "AXScrollArea", "", actions=[]),
            _el(51, "AXGroup", "Reviews", actions=["AXScrollDownByPage"]),
            _el(52, "AXButton", "", actions=["AXPress"]),  # unnamed button is still pruned!
        ]
    )
    nm = menu_from_snapshot(snap)
    by_id = {c.id: c for c in nm.menu.candidates}
    assert 50 in by_id and by_id[50].role == "scrollable" and "scroll" in by_id[50].operations
    assert 51 in by_id and by_id[51].role == "scrollable" and "scroll" in by_id[51].operations
    assert 52 not in by_id and nm.menu.omitted["unnamed"] == 1


def test_authorizer_enter_scopes_out_unrelated_footer_send_feedback():
    """Google Maps Directions 'do enter 28' must not pause on unrelated footer 'Send Product Feedback',
    while real dialog Replace / same-form Send / direct click still pause."""
    directions_input = Candidate(id=28, label="Choose starting point", role="combobox", operations=("type", "enter"), section="Directions")
    transit_btn = Candidate(id=29, label="Transit", role="button", operations=("click",), section="Directions")
    feedback_btn = Candidate(id=90, label="Send Product Feedback", role="button", operations=("click",), section="Footer")
    nm = SimpleNamespace(
        menu=Menu(
            url="app://Google Chrome",
            title="Google Maps",
            page_text="Directions",
            candidates=(directions_input, transit_btn, feedback_btn),
            by_operation={},
        ),
        values={28: "San Francisco City Hall"},
    )
    auth = Authorizer(policy=ArbiterPolicy.from_toml())

    # Pressing Enter in Directions input is NOT blocked by footer 'Send Product Feedback'
    assert asyncio.run(auth.check(nm, action_for("enter", nm, "s1", target=directions_input))) is None

    # Even without a section on the footer button, 'Send Product Feedback' does not block Directions enter
    feedback_no_sec = Candidate(id=91, label="Send Product Feedback", role="button", operations=("click",))
    nm_nosec = SimpleNamespace(
        menu=Menu(
            url="app://Google Chrome",
            title="Google Maps",
            page_text="Directions",
            candidates=(Candidate(id=28, label="Choose starting point", role="combobox", operations=("type", "enter")), feedback_no_sec),
            by_operation={},
        ),
        values={28: "City Hall"},
    )
    assert asyncio.run(auth.check(nm_nosec, action_for("enter", nm_nosec, "s1", target=nm_nosec.menu.candidate(28)))) is None

    # Direct click on 'Send Product Feedback' STILL pauses!
    assert "send" in (asyncio.run(auth.check(nm, action_for("click", nm, "s1", target=feedback_btn))) or "").lower()

    # Same-form 'Send' button STILL pauses on Enter!
    compose_input = Candidate(id=10, label="Message", role="textbox", operations=("type", "enter"), section="Compose")
    send_btn = Candidate(id=11, label="Send", role="button", operations=("click",), section="Compose")
    nm_chat = SimpleNamespace(
        menu=Menu(url="app://Mail", title="New Message", page_text="", candidates=(compose_input, send_btn), by_operation={}),
        values={10: "hi"},
    )
    hit = asyncio.run(auth.check(nm_chat, action_for("enter", nm_chat, "s1", target=compose_input)))
    assert hit and "Send" in hit


def test_v3x_fixes_placeholder_shift_clear_menu_diff_and_empty_textbox_read(monkeypatch, mac_native_contract):
    _cua_stub(monkeypatch)

    # (a1) Consistent unlabelled AXTextArea label before & after typing (no 'textbox' -> 'text area' shift)
    before_ta = menu_from_snapshot(_snap([_el(51, "AXTextArea", "", value="", actions=[])]))
    after_ta = menu_from_snapshot(_snap([_el(51, "AXTextArea", "[Footwork Stress Test]", value="[Footwork Stress Test]", actions=[])]))
    assert before_ta.menu.candidate(51).label == "text area"
    assert after_ta.menu.candidate(51).label == "text area"

    # (a2) Placeholder -> generic label shift (Google Maps 'Search Google Maps' -> 'combobox') confirms in _type_web
    frame = {"x": 20.0, "y": 30.0, "w": 300.0, "h": 40.0}
    before_maps = menu_from_snapshot(
        _snap([_el(13, "AXComboBox", "Search Google Maps", value="", frame=frame, in_web_content=True)], snap_id="s1"),
        mac_text={13: {"value": "", "placeholder": "Search Google Maps"}},
    )
    after_maps = menu_from_snapshot(
        _snap([_el(13, "AXComboBox", "Golden Gate Bridge", value="Golden Gate Bridge", frame=frame, in_web_content=True)], snap_id="s2"),
        mac_text={13: {"value": "Golden Gate Bridge"}},
    )
    matched, got, ok = verify_typed_field_match(before_maps.menu.candidate(13), after_maps, before_maps, 13, "Golden Gate Bridge")
    assert ok is True and matched is not None and got == "Golden Gate Bridge"

    # (a3) Cleared field reporting placeholder as AXValue (MaterialCraft 'Search') confirms!
    before_mc = menu_from_snapshot(
        _snap([_el(40, "AXTextField", "Search the library", value="brick", frame=frame)], snap_id="s1"),
        mac_text={40: {"value": "brick", "placeholder": "Search"}},
    )
    after_mc = menu_from_snapshot(
        _snap([_el(40, "AXTextField", "Search the library", value="Search", frame=frame)], snap_id="s2"),
        mac_text={40: {"value": "Search", "placeholder": "Search"}},
    )
    matched_mc, _, ok_mc = verify_typed_field_match(before_mc.menu.candidate(40), after_mc, before_mc, 40, "")
    assert ok_mc is True and matched_mc is not None

    # (b) Post-menu observation diff confirms menu action when window visibly changes
    class MenuDiffDriver:
        def __init__(self):
            self.opened = False

        async def get_window_state(self, _inp):
            if self.opened:
                return _snap([_el(1, "AXButton", "Close shortcuts")], snap_id="s2", app="Grok Bot", title="Keyboard Shortcuts")
            return _snap([_el(1, "AXButton", "Toggle sidebar"), _el(2, "AXTextArea", "Prompt", actions=[])], snap_id="s1", app="Grok Bot")

    drv = MenuDiffDriver()

    class MenuAX:
        AXError = ax.AXError

        def press_menu(self, pid, path):
            drv.opened = True

    class MenuBridge(NativeBridge):
        async def _front_and_key(self):
            pass

        async def _foreground(self, operation, target, label, call, *, why):
            return self._effect(operation, target, label, await call(), "foreground")

    mb = MenuBridge(drv, pid=77, window_id=101, ax=MenuAX())
    nm_before = asyncio.run(mb.observe())
    eff_menu = asyncio.run(mb.menu(nm_before, ["Help", "Keyboard Shortcuts"]))
    assert eff_menu.effect == "unverifiable"
    assert eff_menu.delivery_basis == "ax_menu_press_ack"
    assert any("window_diff:" in e for e in eff_menu.evidence)

    # (c) read --part auto on empty textbox does NOT silently return the field's label
    empty_prompt = Candidate(id=5, label="Prompt", role="textbox", operations=("type", "append"), value=None)
    assert read_candidate_text(empty_prompt, part="auto") == (None, "value")
    assert read_candidate_text(empty_prompt, part="label") == ("Prompt", "label")
    filled_prompt = Candidate(id=5, label="Prompt", role="textbox", operations=("type", "append"), value="hello")
    assert read_candidate_text(filled_prompt, part="auto") == ("hello", "value")
    btn = Candidate(id=6, label="Submit", role="button", operations=("click",))
    assert read_candidate_text(btn, part="auto") == ("Submit", "label")


def test_r3_remediation_authorize_enter_keeps_unsectioned_default_submit():
    """#2 & R3P5 #1: Unsectioned Send, offscreen submits below the fold, and sections containing
    'table'/'tab' ('Data table', 'Account settings tab') MUST all pause on enter; only unrelated
    footer/feedback chrome is excluded."""
    cands = (
        Candidate(id=1, label="Body", role="textbox", operations=("type", "enter"), section="Message"),
        Candidate(id=2, label="Preview", role="button", operations=("click",), section="Message"),
        Candidate(id=3, label="Send", role="button", operations=("click",), section=None),
        Candidate(id=4, label="Send Product Feedback", role="button", operations=("click",), section="Footer"),
    )
    nm = native.NativeMenu(
        menu=Menu(url="app://Mail", title="Compose", page_text="", candidates=cands, by_operation={}),
        tokens={},
        snapshot_id="s-auth",
        pid=1,
        window_id=1,
        app_name="Mail",
        elements_complete=True,
        truncated=False,
        degraded=False,
    )
    act = action_for("enter", nm, "s2", target=cands[0])
    assert "Send" in act.buttons
    assert "Send Product Feedback" not in act.buttons
    auth = Authorizer(policy=ArbiterPolicy.from_toml())
    assert asyncio.run(auth.check(nm, act)) is not None  # unsectioned Send blocks unapproved enter

    # Offscreen submit below the fold MUST pause on enter
    for sec, btn_label, offscreen in (
        ("Danger Zone", "Delete this repository", True),
        ("Data table", "Delete row", False),
        ("Account settings tab", "Delete account", False),
    ):
        box = Candidate(id=10, label="Confirm name", role="textbox", operations=("type", "enter"), section="Form")
        danger = Candidate(id=11, label=btn_label, role="button", operations=("click",), section=sec, offscreen=offscreen)
        nm_case = native.NativeMenu(
            menu=Menu(url="app://App", title="Settings", page_text="", candidates=(box, danger), by_operation={}),
            tokens={},
            snapshot_id="s-case",
            pid=1,
            window_id=1,
            app_name="App",
            elements_complete=True,
            truncated=False,
            degraded=False,
        )
        act_case = action_for("enter", nm_case, "s2", target=box)
        assert btn_label in act_case.buttons
        assert asyncio.run(auth.check(nm_case, act_case)) is not None


def test_r3_remediation_recovered_chrome_controls_are_observation_only_and_refuse_dispatch(monkeypatch):
    """#3: Direct-AX recovered toolbar controls publish operations=() and no fake ax-chrome: token."""
    monkeypatch.setattr(native, "sys", SimpleNamespace(platform="darwin"))
    snap = _snap(
        [_el(1, "AXOutline", "Processes", actions=["scroll"])],
        snap_id="snap-chrome-ro",
        app="Activity Monitor",
        title="Activity Monitor",
        truncated=True,
    )
    mac_chrome = [
        {"role": "AXButton", "label": "Quit", "section": "Toolbar", "enabled": True, "frame": {"x": 10, "y": 10, "w": 40, "h": 24}},
        {"role": "AXSecureTextField", "label": "Passphrase", "value": "top-secret-pw", "section": "Toolbar", "enabled": True},
    ]
    nm = menu_from_snapshot(snap, mac_chrome=mac_chrome)
    quit_cand = next(c for c in nm.menu.candidates if c.label == "Quit")
    assert quit_cand.operations == ()
    assert quit_cand.id not in nm.tokens
    assert not any(tok.startswith("ax-chrome:") for tok in nm.tokens.values())
    pw_cand = next(c for c in nm.menu.candidates if c.label == "Passphrase")
    assert pw_cand.value is None
    assert pw_cand.id not in nm.values

    class _NoCallDriver:
        def __init__(self):
            self.called = False

        async def call_tool(self, *args, **kwargs):
            self.called = True
            raise AssertionError("observation-only recovered chrome must never dispatch to CUA")

    drv = _NoCallDriver()
    bridge = NativeBridge(drv, pid=77, window_id=101)
    bridge._last = nm
    eff = asyncio.run(bridge.act(nm, "click", quit_cand.id))
    assert eff.dispatched is False
    assert eff.effect == "refused"
    assert eff.error_code == "unsupported_operation"
    assert drv.called is False


def test_r3_remediation_linux_find_window_resolves_hyprland_desktop_display_names(monkeypatch):
    """#8: find_window resolves Linux Hyprland + .desktop display names emitted by footwork apps."""
    from jevdual import cli as fw_cli
    from jevdual import linux_guards
    from jevdual.native import NativeWaylandWindow, find_window

    monkeypatch.setattr(native, "sys", SimpleNamespace(platform="linux"))

    clients = [
        SimpleNamespace(pid=501, app_class="soffice.bin", initial_class="libreoffice-writer", mapped=True, hidden=False, xwayland=True),
        SimpleNamespace(pid=502, app_class="chrome-photos", initial_class="chrome-photos", mapped=True, hidden=False, xwayland=False),
    ]
    monkeypatch.setattr(fw_cli, "_hyprland_window_clients", lambda: (clients, True))
    monkeypatch.setattr(
        linux_guards,
        "resolve_hyprland_app_identity",
        lambda app_class, initial_class="", fallback_name="", fallback_bundle_id="": (
            {"name": "LibreOffice Writer", "bundle_id": "libreoffice-writer.desktop", "window_class": "soffice.bin", "aliases": ["Writer"]}
            if app_class == "soffice.bin"
            else {"name": "Google Photos", "bundle_id": "google-photos.desktop", "window_class": "chrome-photos", "aliases": []}
        ),
    )
    monkeypatch.setattr(native, "_has_native_wayland_hyprland_window", lambda pid: pid == 502)

    class FakeLinuxDriver:
        async def list_apps(self, _inp):
            return SimpleNamespace(
                apps=[
                    SimpleNamespace(name="soffice.bin", pid=501, running=True, bundle_id=""),
                    SimpleNamespace(name="chrome", pid=502, running=True, bundle_id=""),
                ]
            )

        async def list_windows(self, inp):
            pid = inp.pid if hasattr(inp, "pid") else inp["pid"]
            if pid == 501:
                return SimpleNamespace(
                    windows=[
                        SimpleNamespace(
                            window_id=9001,
                            title="Untitled 1 - LibreOffice Writer",
                            bounds=SimpleNamespace(width=1200, height=800),
                        )
                    ]
                )
            return SimpleNamespace(windows=[])

    drv = FakeLinuxDriver()
    pid, wid, title = asyncio.run(find_window(drv, "LibreOffice Writer"))
    assert (pid, wid, title) == (501, 9001, "Untitled 1 - LibreOffice Writer")

    # Native Wayland app resolved by .desktop display name reaches window_native_wayland instead of "not running"
    with pytest.raises(NativeWaylandWindow, match="window_native_wayland"):
        asyncio.run(find_window(drv, "Google Photos"))

    # R3P5 #2: Shared PID (LibreOffice Writer + Calc on soffice.bin PID 501) disambiguates by title
    # and raises ambiguity LookupError when Calc's window cannot be distinguished from Writer's!
    shared_clients = [
        SimpleNamespace(
            pid=501,
            app_class="libreoffice-writer",
            initial_class="libreoffice-writer",
            title="Report.odt - LibreOffice Writer",
            address="0x111",
            mapped=True,
            hidden=False,
            xwayland=True,
        ),
        SimpleNamespace(
            pid=501,
            app_class="libreoffice-calc",
            initial_class="libreoffice-calc",
            title="Budget.ods - LibreOffice Calc",
            address="0x222",
            mapped=True,
            hidden=False,
            xwayland=True,
        ),
    ]
    monkeypatch.setattr(fw_cli, "_hyprland_window_clients", lambda: (shared_clients, True))
    monkeypatch.setattr(
        linux_guards,
        "resolve_hyprland_app_identity",
        lambda app_class, initial_class="", fallback_name="", fallback_bundle_id="": (
            {"name": "LibreOffice Calc", "bundle_id": "libreoffice-calc.desktop", "window_class": "libreoffice-calc", "aliases": []}
            if "calc" in app_class
            else {"name": "LibreOffice Writer", "bundle_id": "libreoffice-writer.desktop", "window_class": "libreoffice-writer", "aliases": []}
        ),
    )

    class SharedPidDriver:
        def __init__(self, windows: list):
            self._windows = windows

        async def list_apps(self, _inp):
            return SimpleNamespace(apps=[SimpleNamespace(name="soffice.bin", pid=501, running=True, bundle_id="")])

        async def list_windows(self, _inp):
            return SimpleNamespace(windows=self._windows)

    # Case A: Both windows present -> Calc binds ONLY Budget.ods, NEVER the larger Report.odt Writer window
    both_drv = SharedPidDriver([
        SimpleNamespace(window_id=9001, title="Report.odt - LibreOffice Writer", bounds=SimpleNamespace(width=1920, height=1080)),
        SimpleNamespace(window_id=9002, title="Budget.ods - LibreOffice Calc", bounds=SimpleNamespace(width=800, height=600)),
    ])
    assert asyncio.run(find_window(both_drv, "LibreOffice Calc")) == (501, 9002, "Budget.ods - LibreOffice Calc")

    # Case B: Only Writer's window appears in list_windows -> Calc refuses with ambiguity LookupError (never binds Writer!)
    writer_only_drv = SharedPidDriver([
        SimpleNamespace(window_id=9001, title="Report.odt - LibreOffice Writer", bounds=SimpleNamespace(width=1920, height=1080)),
    ])
    with pytest.raises(LookupError, match="ambiguous on shared pid 501"):
        asyncio.run(find_window(writer_only_drv, "LibreOffice Calc"))
