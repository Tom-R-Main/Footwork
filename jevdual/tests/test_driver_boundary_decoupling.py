"""Driver boundary decoupling tests (OS-PR 2).

Verifies that Footwork's core execution, menu, browser-driver, direct CDP, and
receipt modules import and execute cleanly with zero ``browser_use`` and zero
``cua_driver`` installed, while keeping machine-readable contract fields intact
and keeping upstream branding out of user-facing Footwork errors and hints.
"""

from __future__ import annotations

import ast
import asyncio
import builtins
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
PKG_ROOT = ROOT / "python" / "jevdual"


def _is_type_checking_test(node: ast.expr) -> bool:
    return (isinstance(node, ast.Name) and node.id == "TYPE_CHECKING") or (
        isinstance(node, ast.Attribute) and node.attr == "TYPE_CHECKING"
    )


def _runtime_imports(path: Path, top_level: str) -> list[str]:
    """Return ``file:line`` for runtime (non-TYPE_CHECKING) imports of ``top_level``."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    hits: list[str] = []

    class Visitor(ast.NodeVisitor):
        def visit_If(self, node: ast.If) -> None:
            if _is_type_checking_test(node.test):
                for stmt in node.orelse:
                    self.visit(stmt)
                return
            self.generic_visit(node)

        def visit_Import(self, node: ast.Import) -> None:
            for alias in node.names:
                if alias.name == top_level or alias.name.startswith(f"{top_level}."):
                    hits.append(f"{path.relative_to(PKG_ROOT)}:{node.lineno}")

        def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
            mod = node.module or ""
            if mod == top_level or mod.startswith(f"{top_level}."):
                hits.append(f"{path.relative_to(PKG_ROOT)}:{node.lineno}")

    Visitor().visit(tree)
    return hits


def test_cua_driver_runtime_imports_exist_only_in_effectors_cua():
    """Runtime ``cua_driver`` imports are strictly isolated to ``effectors/cua.py``."""
    outside: list[str] = []
    inside: list[str] = []
    for path in sorted(PKG_ROOT.rglob("*.py")):
        hits = _runtime_imports(path, "cua_driver")
        if path == PKG_ROOT / "effectors" / "cua.py":
            inside.extend(hits)
        else:
            outside.extend(hits)
    assert outside == [], f"Unexpected runtime cua_driver imports outside effectors/cua.py: {outside}"
    assert len(inside) >= 1, "Expected runtime cua_driver adapter import in effectors/cua.py"


def test_no_browser_use_or_cua_driver_runtime_imports_in_menu_or_cdp():
    """Core ``menu.py`` and ``effectors/cdp/*`` have zero runtime upstream imports."""
    targets = [PKG_ROOT / "menu.py", *sorted((PKG_ROOT / "effectors" / "cdp").rglob("*.py"))]
    assert len(targets) >= 2
    bad_bu: list[str] = []
    bad_cua: list[str] = []
    for path in targets:
        bad_bu.extend(_runtime_imports(path, "browser_use"))
        bad_cua.extend(_runtime_imports(path, "cua_driver"))
    assert bad_bu == [], f"Unexpected browser_use runtime imports: {bad_bu}"
    assert bad_cua == [], f"Unexpected cua_driver runtime imports: {bad_cua}"


def test_menu_sensitive_constants_match_cdp_snapshot():
    """``menu.py`` and ``effectors/cdp/snapshot.py`` enforce identical sensitive-field filters."""
    from jevdual import menu
    from jevdual.effectors.cdp import snapshot

    assert menu._SENSITIVE_INPUT_TYPES == snapshot.SENSITIVE_INPUT_TYPES
    assert menu._SENSITIVE_AUTOCOMPLETE_PREFIXES == snapshot.SENSITIVE_AUTOCOMPLETE_PREFIXES


def test_core_footwork_modules_import_and_execute_with_upstream_blocked():
    """Core Footwork modules import and run with ``browser_use`` and ``cua_driver`` blocked."""
    code = r'''
import importlib
import importlib.abc
import sys
from types import SimpleNamespace

BLOCKED = ("browser_use", "cua_driver")


class BlockUpstream(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        root = fullname.split(".", 1)[0]
        if root in BLOCKED:
            raise ModuleNotFoundError(f"blocked upstream module: {fullname}", name=fullname)
        return None


sys.meta_path.insert(0, BlockUpstream())

CORE_MODULES = (
    "jevdual.menu",
    "jevdual.browser_driver",
    "jevdual.effectors.cdp",
    "jevdual.effectors.cdp.launch",
    "jevdual.effectors.cdp.transport",
    "jevdual.effectors.cdp.snapshot",
    "jevdual.effectors.cdp.click",
    "jevdual.effectors.cdp.filmed",
    "jevdual.effectors.cdp.operations",
    "jevdual.preflight",
    "jevdual.receipts",
    "jevdual.typed_input",
    "jevdual.effectors.typed_input",
    "jevdual.filmed",
    "jevdual.coordination",
    "jevdual.take_export",
    "jevdual.install_profile",
    "jevdual.drag",
    "jevdual.native",
    "jevdual.effectors.cua",
)

loaded = {name: importlib.import_module(name) for name in CORE_MODULES}

# 1. Execute menu.build_menu (including sensitive-input stripping and _page_text) with zero browser_use.
menu_mod = loaded["jevdual.menu"]


class _FakeNode:
    def __init__(
        self,
        node_name,
        *,
        node_type=1,
        node_value="",
        attributes=None,
        children=None,
        parent=None,
        is_visible=True,
    ):
        self.node_name = node_name
        self.node_type = node_type
        self.node_value = node_value
        self.attributes = attributes or {}
        self.children = list(children or [])
        self.children_and_shadow_roots = self.children
        self.content_document = None
        self.parent_node = parent
        self.ax_node = None
        self.absolute_position = None
        self.snapshot_node = None
        self.is_visible = is_visible
        self.is_scrollable = False
        for ch in self.children:
            ch.parent_node = self

    def get_all_children_text(self):
        return " ".join(c.node_value for c in self.children if c.node_type == 3).strip()


txt = _FakeNode("#text", node_type=3, node_value="Welcome to Footwork")
pwd = _FakeNode("INPUT", attributes={"type": "password", "aria-label": "Password", "value": "TOPSECRET"})
cc = _FakeNode("INPUT", attributes={"type": "text", "autocomplete": "cc-number", "aria-label": "Card", "value": "4111"})
user = _FakeNode("INPUT", attributes={"type": "text", "aria-label": "Email", "value": "user@example.com"})
btn = _FakeNode("BUTTON", children=[_FakeNode("#text", node_type=3, node_value="Continue")])
body = _FakeNode("BODY", children=[txt, pwd, cc, user, btn])
state = SimpleNamespace(
    url="https://example.test/login",
    title="Login",
    page_info=SimpleNamespace(viewport_width=1280, viewport_height=800, scroll_x=0, scroll_y=0),
    dom_state=SimpleNamespace(
        _root=SimpleNamespace(original_node=body),
        selector_map={1: pwd, 2: cc, 3: user, 4: btn},
    ),
    tabs=[],
)
built = menu_mod.build_menu(state)
assert "Welcome to Footwork" in built.page_text, built.page_text
assert built.candidate(1).value is None, "password value leaked"
assert built.candidate(2).value is None, "cc-number value leaked"
assert built.candidate(3).value == "user@example.com"
assert built.candidate(4).label == "Continue"

# 2. Execute browser_driver semantic snapshot parsing, identity check, and filmed locate validation.
bd = loaded["jevdual.browser_driver"]
wm = bd.menu_from_semantic({
    "page": {"url": "https://example.test/app", "title": "App"},
    "snapshot": {"id": "snap-1", "complete": True},
    "refs": [
        {"ref": "snap-1:1", "role": "button", "name": "Submit", "actions": ["click"], "visibility": "in_viewport"},
    ],
    "content_refs": [{"role": "heading", "name": "Checkout"}],
})
ok, reason = bd.check_target_identity(wm, wm, 1)
assert ok and reason == "", (ok, reason)
rect, why = bd.located_rect(None)
assert rect is None and "cua-driver" not in why and "locate10" not in why, why

# 3. Execute receipts, filmed, install_profile, take_export, and drag planner provenance without upstream.
receipts_mod = loaded["jevdual.receipts"]
rec = receipts_mod.Receipt(step=1, actions=("click(Submit)",), effect="confirmed", evidence="clicked")
assert not rec.no_effect

filmed_mod = loaded["jevdual.filmed"]
film = filmed_mod.Filmed((0, 0, 1280, 800), (0, 80, 1280, 720))
assert film.window == (0, 0, 1280, 800)

profile = loaded["jevdual.install_profile"].installation()
assert "footwork[desktop]" in profile["full_install"]
assert "cua-driver" not in profile["full_install"]

assert "take-binding.json" in loaded["jevdual.take_export"].FILES

drag_mod = loaded["jevdual.drag"]


class _FakePlanner:
    __name__ = "fake_planner"

    class CursorMotionTiming:
        DELIBERATE = "DELIBERATE"

    @staticmethod
    def default_cursor_motion_params():
        return SimpleNamespace(arc_size=0.1, timing="FITTS")

    @staticmethod
    def CursorMotionPoint(x, y):
        return (x, y)

    @staticmethod
    def CursorMoveRequest(**kwargs):
        return kwargs

    @staticmethod
    def plan_cursor_move(_params, req):
        s, e = req["from_point"], req["to_point"]
        pts = [SimpleNamespace(t=0.0, x=s[0], y=s[1]), SimpleNamespace(t=0.02, x=e[0], y=e[1])]
        return SimpleNamespace(samples=lambda: pts)


plan = drag_mod.plan_path((0.0, 0.0), (100.0, 50.0), planner=_FakePlanner())
assert plan.provenance["planner"] == "cua_driver.plan_cursor_move"

# 4. Confirm zero upstream modules were loaded at any point.
leaked = [m for m in sys.modules if m.split(".", 1)[0] in BLOCKED]
assert leaked == [], f"Upstream modules leaked into sys.modules: {leaked}"
print("core-decoupled-ok")
'''
    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONPATH": str(ROOT / "python"), "JEVDUAL_PURE_PY": "1"},
        cwd=ROOT,
        check=False,
    )
    assert result.returncode == 0, f"stderr:\n{result.stderr}\nstdout:\n{result.stdout}"
    assert result.stdout.strip() == "core-decoupled-ok"


@pytest.mark.parametrize(
    ("locate", "expected_fragment"),
    [
        (None, "no position"),
        (
            {
                "available": True,
                "world": "main",
                "filmed_delivery": True,
                "rect": {"x": 10, "y": 10, "width": 50, "height": 20},
                "viewport": {"width": 500, "height": 500, "zoom": 1.0, "scale": 1.0},
                "box_center": {"x": 35, "y": 20},
                "visibility_state": "visible",
                "clipped": False,
                "hit": "target",
                "cursor": "pointer",
            },
            "out of reach of the page's own script",
        ),
        (
            {
                "available": True,
                "world": "isolated",
                "filmed_delivery": False,
                "rect": {"x": 10, "y": 10, "width": 50, "height": 20},
                "viewport": {"width": 500, "height": 500, "zoom": 1.0, "scale": 1.0},
                "box_center": {"x": 35, "y": 20},
                "visibility_state": "visible",
                "clipped": False,
                "hit": "target",
                "cursor": "pointer",
            },
            "does not say it checks the pointer's position when it delivers",
        ),
        (
            {
                "available": True,
                "world": "isolated",
                "filmed_delivery": True,
                "rect": {"x": 10, "y": 10, "width": 50, "height": 20},
                "viewport": {"width": 500, "height": 500, "zoom": 1.0, "scale": 1.0},
                "box_center": {"x": 35, "y": 20},
                "visibility_state": None,
                "clipped": False,
                "hit": "target",
                "cursor": "pointer",
            },
            "whether the page is showing",
        ),
        (
            {
                "available": True,
                "world": "isolated",
                "filmed_delivery": True,
                "rect": {"x": 10, "y": 10, "width": 50, "height": 20},
                "viewport": {"width": 500, "height": 500, "zoom": 1.0, "scale": 1.0},
                "box_center": {"x": 35, "y": 20},
                "visibility_state": "visible",
                "clipped": None,
                "hit": "target",
                "cursor": "pointer",
            },
            "whether a container clips it",
        ),
        (
            {
                "available": True,
                "world": "isolated",
                "filmed_delivery": True,
                "rect": {"x": 10, "y": 10, "width": 50, "height": 20},
                "viewport": {"width": 500, "height": 500, "zoom": 1.0, "scale": 1.0},
                "box_center": {"x": 35, "y": 20},
                "visibility_state": "visible",
                "clipped": False,
                "hit": "target",
                "cursor": None,
            },
            "did not say what the pointer looks like over it",
        ),
    ],
)
def test_browser_driver_filmed_locate_errors_use_footwork_capability_language(locate, expected_fragment):
    from jevdual import browser_driver

    rect, why = browser_driver.located_rect(locate)
    assert rect is None
    assert expected_fragment in why
    assert "Footwork desktop driver" in why
    assert "cua-driver" not in why
    assert "locate10" not in why


def test_browser_driver_unfocused_error_uses_footwork_capability_language():
    from jevdual import browser_driver

    why = browser_driver.unfocused({})
    assert why is not None
    assert "did not say whether it has focus" in why
    assert "Footwork desktop driver" in why
    assert "cua-driver" not in why
    assert "locate10" not in why


def test_install_profile_and_cua_hint_use_footwork_desktop_branding_while_preserving_contracts(monkeypatch):
    from jevdual import install_profile
    from jevdual.effectors import EffectorUnavailable, cua

    profile = install_profile.installation()
    assert "footwork[desktop]" in profile["full_install"]
    assert "matching full Footwork bundle" in profile["full_install"]
    assert "cua-driver" not in profile["full_install"]

    original = builtins.__import__

    def missing(name, *args, **kwargs):
        if name == "cua_driver":
            raise ModuleNotFoundError("missing optional SDK", name=name)
        return original(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", missing)
    with pytest.raises(EffectorUnavailable) as exc:
        cua.require_available("desktop")
    assert exc.value.code == "effector_unavailable"
    assert exc.value.distribution == "cua-driver"
    assert "matching full Footwork bundle" in exc.value.install_hint
    assert "footwork[desktop]" in exc.value.install_hint
    assert "cua-driver" not in exc.value.install_hint
    assert "pip install" not in exc.value.install_hint


def test_native_error_prose_uses_footwork_language_while_preserving_error_codes(monkeypatch):
    from jevdual import native
    from jevdual.menu import Candidate, Menu

    monkeypatch.setattr(native, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(native, "_foreground_web_text_version", lambda: "0.0.0-unqualified")
    with pytest.raises(native.NativeBridgeError) as exc:
        native.require_foreground_web_text_runtime()
    assert exc.value.reason == "foreground_web_text_runtime_unqualified"
    msg = str(exc.value)
    assert "Footwork desktop driver" in msg
    assert "cua-driver" not in msg
    assert "FOREGROUND_WEB_TEXT_CUA_VERSIONS" not in msg

    # Exercise foreground web-text replacement refusal without focus2 branding leak.
    cand = Candidate(id=1, label="Notes", role="textbox", operations=("type",), value="existing")
    nm = native.NativeMenu(
        menu=Menu(url="", title="App", page_text="existing", candidates=(cand,), by_operation={"type": (cand,)}),
        snapshot_id="s1",
        tokens={1: "s1:1"},
        pid=10,
        window_id=20,
        app_name="App",
        elements_complete=True,
        truncated=False,
        degraded=False,
        web=frozenset({1}),
        frames={1: (10.0, 20.0, 200.0, 40.0)},
        ax_roles={1: "AXTextArea"},
        values={1: "existing"},
    )
    policy = SimpleNamespace(
        locked=lambda: False,
        _activity=lambda: SimpleNamespace(frontmost_pid=lambda: 10),
        permits=lambda *a, **kw: None,
        before_foreground=dict,
        persons_choice=lambda *a: None,
        after_foreground=lambda b: {"restored": True},
    )
    bridge = native.NativeBridge(SimpleNamespace(), 10, 20, policy=policy)
    bridge.last = nm
    bridge._front_and_key = lambda: asyncio.sleep(0)  # type: ignore[method-assign]
    bridge._live = lambda cur, tid, op: asyncio.sleep(0, result=(cur, tid))  # type: ignore[method-assign]
    bridge._ax = SimpleNamespace(
        Frame=lambda *a: a,
        resolve=lambda *a: object(),
        value=lambda *a: "existing",
        focused_element_matches=lambda *a: True,
    )

    effect = asyncio.run(bridge._type_web_foreground(nm, 1, cand, "replacement"))
    assert effect.dispatched is False
    assert effect.error_code == "foreground_selection_runtime_unqualified"
    assert "Footwork desktop driver" in effect.summary
    assert "focus2" not in effect.summary
