"""Window-only accessibility and explicit renderer cooperation. No AX writes or wake-up."""

from __future__ import annotations

import asyncio
import contextlib
import json
import math
import os
import secrets
import stat
from types import SimpleNamespace

from . import coordination, effectors, native, posture, session, session_operations
from .browser_holder import _peer_credentials
from .effectors.cua import list_windows_input, window_state_input
from .native import _get
from .point_drag import same_app
from .surface_inspect import MAX_DEPTH, MAX_NODES, MAX_WIRE, Refused, require, validate

_AX_LIMIT = 1024
_ROLES = {
    "group": "group",
    "panel": "group",
    "splitgroup": "group",
    "scrollarea": "group",
    "scrollpane": "group",
    "toolbar": "toolbar",
    "tabgroup": "tablist",
    "tab": "tab",
    "outline": "treegrid",
    "tree": "tree",
    "table": "table",
    "row": "row",
    "tablerow": "row",
    "cell": "cell",
    "tablecell": "cell",
    "list": "list",
    "listitem": "listitem",
    "menu": "menu",
    "popupmenu": "menu",
    "menuitem": "menuitem",
    "sheet": "sheet",
    "popover": "popover",
    "dialog": "dialog",
    "button": "button",
    "pushbutton": "button",
    "popupbutton": "button",
    "menubutton": "button",
    "disclosuretriangle": "button",
    "checkbox": "checkbox",
    "radiobutton": "radio",
    "combobox": "combobox",
    "slider": "slider",
    "textfield": "textbox",
    "textarea": "textbox",
    "entry": "textbox",
    "searchfield": "searchbox",
    "link": "link",
    "scrollbar": "scrollbar",
    "switch": "switch",
}
_WEB = {"webarea", "webview", "documentweb", "documentframe", "htmlcontainer", "embedded"}
_PRIVATE = {"securetextfield", "passwordtext", "password"}
_SCOPE = "native_scope_changed"


def _rect(obj, *, window=False):
    names = ("x", "y", "width", "height") if window else ("x", "y", "w", "h")
    coords = tuple(_get(obj, k) for k in names)
    if not all(type(n) in (int, float) and math.isfinite(n) for n in coords):
        return None
    x, y, w, h = coords
    return (x, y, x + w, y + h) if w > 0 and h > 0 else None


def _accessibility_tree(snapshot) -> dict:
    """Retain only structural SDK fields. Missing parents cannot promote descendants to the root."""
    window = _rect(_get(snapshot, "window_bounds"), window=True)
    require(window is not None, "native_unavailable")
    rows = _get(snapshot, "elements")
    require(isinstance(rows, (list, tuple)) and len(rows) <= _AX_LIMIT)
    nodes, gaps = [], set()
    if _get(snapshot, "elements_complete") is not True or _get(snapshot, "degraded"):
        gaps.add("incomplete_accessibility")
    if _get(snapshot, "truncated"):
        gaps.add("accessibility_limit")
    # An excluded ancestor excludes the entire branch, even if a child has a plausible frame.
    ancestry = {None: (-1, window, 0)}
    for row in rows:
        idx, parent = _get(row, "element_index"), _get(row, "parent_index")
        require(type(idx) is int and idx >= 0 and idx not in ancestry)
        require(parent is None or (type(parent) is int and parent >= 0 and parent != idx))
        ancestry[idx] = None
        if parent not in ancestry:
            gaps.add("unresolved_parent")
        if ancestry.get(parent) is None:
            continue
        target, clip, depth = ancestry[parent]
        if depth >= MAX_DEPTH:
            gaps.add("depth_limit")
            continue
        key = str(_get(row, "role") or "")[:64].removeprefix("AX").lower().replace(" ", "").replace("_", "")
        if _get(row, "in_web_content") is True or key in _WEB:
            gaps.add("embedded_web")
            continue
        if key in _PRIVATE:
            gaps.add("private_subtree")
            continue
        if key in {"menubar", "menubaritem", "application"}:
            continue
        role = _ROLES.get(key)
        if not role:
            ancestry[idx] = (target, clip, depth + 1)
            continue
        frame = _rect(_get(row, "frame"))
        if not frame:
            gaps.add("unlocated")
            continue
        x, y = max(frame[0], clip[0]), max(frame[1], clip[1])
        right, bottom = min(frame[2], clip[2]), min(frame[3], clip[3])
        if right <= x or bottom <= y:
            continue
        if len(nodes) == MAX_NODES:
            gaps.add("node_limit")
            break
        left, top = math.floor(x - window[0]), math.floor(y - window[1])
        bounds = [left, top, math.ceil(right - window[0]) - left, math.ceil(bottom - window[1]) - top]
        node = {"parent": target, "role": role, "bounds": bounds}
        if type(_get(row, "enabled")) is bool:
            node["disabled"] = not _get(row, "enabled")
        if type(_get(row, "selected")) is bool:
            node["selected"] = _get(row, "selected")
        if key in {"scrollarea", "scrollpane", "table", "list", "outline"}:
            clip = (x, y, right, bottom)
        ancestry[idx] = (len(nodes), clip, depth + 1)
        nodes.append(node)
    return validate({"nodes": nodes, "gaps": sorted(gaps)}, native=True)


async def _renderer(state, path, renderer_id, check):
    """One nonce challenge to the app's main process. No debugger, endpoint search or script request."""
    code = "renderer_unavailable"
    try:
        require(path.is_absolute() and not path.is_symlink(), code)
        directory, sock = path.parent.stat(), path.lstat()
        require(
            stat.S_ISSOCK(sock.st_mode)
            and directory.st_uid == sock.st_uid == os.getuid()
            and not (directory.st_mode & 0o077 or sock.st_mode & 0o077),
            code,
        )
        recipient = {"window_id": state.window_id, "renderer_id": renderer_id}
        request = {"schema": "footwork.renderer.observe/1", "nonce": secrets.token_hex(16), **recipient}
        async with asyncio.timeout(3):
            reader, writer = await asyncio.open_unix_connection(path, limit=MAX_WIRE)
            try:
                require(_peer_credentials(writer) == (state.pid, os.getuid()), code)
                # An unrelated socket of the same application must never receive a request.
                hello = json.loads(await reader.readuntil(b"\n"))
                require(
                    hello == {"schema": "footwork.renderer.ready/1", **recipient}
                    and all(type(hello[k]) is int for k in recipient),
                    code,
                )
                check()
                writer.write(json.dumps(request, separators=(",", ":")).encode() + b"\n")
                await writer.drain()
                response = json.loads(await reader.readuntil(b"\n"))
                require(isinstance(response, dict) and set(response) == set(request) | {"tree"}, code)
                require(
                    all(type(response[k]) is type(v) and response[k] == v for k, v in request.items()), code
                )
                return validate(response["tree"])
            finally:
                writer.close()
                with contextlib.suppress(OSError):
                    await writer.wait_closed()
    except (Refused, coordination.CoordinationError):
        raise
    except Exception as exc:
        raise Refused(code) from exc


async def _window(driver, state):
    windows = await driver.list_windows(list_windows_input(pid=state.pid, on_screen_only=True))
    same = [w for w in windows.windows if w.window_id == state.window_id]
    require(len(same) == 1, _SCOPE)
    w = same[0]
    require(
        w.pid == state.pid
        and same_app(w.app_name, state.app)
        and w.is_on_screen is True
        and w.minimized is not True
        and w.on_current_space is not False,
        _SCOPE,
    )
    title = native._clean(w.title, 120) or w.app_name
    require(not state.last_title or state.last_title == title, _SCOPE)
    if state.native_scope:
        from .chrome_scope import capture

        evidence = await asyncio.to_thread(capture, state.pid, state.window_id)
        session._native_scope_guard(state.native_scope)(
            SimpleNamespace(
                pid=state.pid,
                window_id=state.window_id,
                app_name=w.app_name,
                menu=SimpleNamespace(title=title),
                chrome_scope=evidence.to_record(),
            )
        )
    return title


async def native_tree(state, args, check) -> dict:
    try:
        require(not posture.screen_locked(), "native_unavailable")
        native.require_accessibility()
        identity = session_operations.native_identity(state.pid, state.window_id)
        require(not state.native_binding or identity == state.native_binding, _SCOPE)
        require(not (args.electron_socket and state.native_scope), "scope_unsupported")
        driver = effectors.desktop_effector()
        try:
            before = await _window(driver, state)
            check()
            if args.electron_socket:
                tree = await _renderer(state, args.electron_socket, args.renderer_id, check)
            else:
                # NativeBridge.observe may wake Electron or retain optional debug traces.
                # Request one bounded SDK snapshot with both screenshots and row traces off.
                snapshot = await driver.get_window_state(
                    window_state_input(
                        pid=state.pid,
                        window_id=state.window_id,
                        session="footwork-inspect-" + secrets.token_hex(12),
                        query=None,
                        include_accessibility_tree=True,
                        include_screenshot=False,
                        screenshot_out_file=None,
                        max_elements=_AX_LIMIT,
                        max_depth=MAX_DEPTH,
                        max_dimension=None,
                        max_image_dimension=None,
                        timeout_ms=4000,
                        full_output=True,
                    )
                )
                require(
                    _get(snapshot, "pid") == state.pid
                    and _get(snapshot, "window_id") == state.window_id
                    and same_app(_get(snapshot, "app_name"), state.app)
                    and _get(snapshot, "snapshot_id"),
                    _SCOPE,
                )
                require(
                    (native._clean(_get(snapshot, "window_title"), 120) or _get(snapshot, "app_name"))
                    == before,
                    _SCOPE,
                )
                tree = _accessibility_tree(snapshot)
            check()
            require(await _window(driver, state) == before, _SCOPE)
        finally:
            await driver.shutdown()
        require(session_operations.native_identity(state.pid, state.window_id) == identity, _SCOPE)
        require(not posture.screen_locked(), "native_unavailable")
        return tree
    except (Refused, coordination.CoordinationError):
        raise
    except native.NativeBridgeError as exc:
        raise Refused(_SCOPE if exc.reason.startswith("native_scope") else "native_unavailable") from exc
    except Exception as exc:
        raise Refused("native_unavailable") from exc
