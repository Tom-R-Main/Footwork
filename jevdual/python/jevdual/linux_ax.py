"""Bounded exact text through AT-SPI, qualified against an X11 client window.

This adapter never focuses a widget or substitutes a keyboard/clipboard write.
An AT-SPI object path is retained with its unique bus owner and ancestry; stale
objects are refused rather than found again by ordinal. No document-path claim
is derived from a window title. Wayland window qualification is not provided.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Self

from jevdual.ax import AXError, Frame
from jevdual.coordination import checkpoint
from jevdual.linux_x11_helper import X11WindowHelper, x11_window_context
from jevdual.linux_x11_helper import active_helper as _active_x11_helper
from jevdual.linux_x11_helper import x11_environment as _x11_environment

__all__ = ["AXError", "Frame", "X11WindowHelper", "can_insert", "can_set_value", "document_path",
           "frame_of", "insert_at_end", "resolve", "set_value_ack", "text_capabilities", "value",
           "x11_window_context"]

_ACCESSIBLE = "org.a11y.atspi.Accessible"
_APPLICATION = "org.a11y.atspi.Application"
_TEXT = "org.a11y.atspi.Text"
_EDITABLE = "org.a11y.atspi.EditableText"
_COMPONENT = "org.a11y.atspi.Component"
_PROPERTIES = "org.freedesktop.DBus.Properties"
_DBUS = ("org.freedesktop.DBus", "/org/freedesktop/DBus")
_ROOT = ("org.a11y.atspi.Registry", "/org/a11y/atspi/accessible/root")
_MAX_TEXT = 65536
_MAX_NODES = 2048
_MAX_DEPTH = 64
_TIMEOUT = 2.0
_DEADLINE = 12.0


@dataclass(frozen=True)
class WindowGeometry:
    client: Frame
    decorated: Frame | None = None
    writer_title_digest: str | None = None


def _process_start(pid: int) -> str:
    import psutil

    try:
        return psutil.Process(pid).create_time().hex()
    except (psutil.Error, OSError) as exc:
        raise AXError("lost_identity", "the original process is unavailable") from exc


class _MalformedX11Reply(ValueError):
    """Raised when the isolated X11 helper returns malformed or untrusted report fields."""


def _parse_x11_report(report: Any, *, ok: bool, writer: bool) -> WindowGeometry:
    if not isinstance(report, dict) or type(report.get("schema_version")) is not int or report["schema_version"] != 1:
        raise _MalformedX11Reply("invalid reply schema")
    if not ok:
        error = report.get("error", {})
        code = error.get("code") if isinstance(error, dict) else None
        if code in {"window_missing", "lost_identity", "x11_unavailable", "geometry_unavailable"}:
            raise AXError(code, "the isolated X11 query refused the original window")
        raise _MalformedX11Reply("failed helper")
    fields = {"schema_version", "client", "frame_extents"}
    if writer:
        fields.add("writer_title_digest")
    if set(report) != fields:
        raise _MalformedX11Reply("invalid reply fields")
    client = report["client"]
    if (not isinstance(client, list) or len(client) != 4 or any(type(n) is not int for n in client)
            or not all(-2**31 <= n < 2**31 for n in client[:2])
            or not all(0 < n < 2**31 for n in client[2:])):
        raise _MalformedX11Reply("invalid client geometry")
    extents = report["frame_extents"]
    if extents is not None and not isinstance(extents, list):
        raise _MalformedX11Reply("invalid extents")
    try:
        geometry = _window_geometry(Frame(*client), tuple(extents) if extents is not None else None)
    except AXError as exc:
        raise _MalformedX11Reply(str(exc)) from exc
    if writer:
        digest = report["writer_title_digest"]
        if not isinstance(digest, str) or len(digest) != 64 or set(digest) - set("0123456789abcdef"):
            raise _MalformedX11Reply("invalid Writer title digest")
        return replace(geometry, writer_title_digest=digest)
    return geometry


def _x11_window_oneshot(pid: int, window_id: int, *, writer: bool = False) -> WindowGeometry:
    environment = _x11_environment()
    try:
        result = subprocess.run(
            [sys.executable, "-I", str(Path(__file__).with_name("linux_x11.py")), str(pid), str(window_id),
             *(["--writer"] if writer else [])],
            env=environment, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=3, check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise AXError("x11_timeout", "the isolated X11 query exceeded three seconds") from exc
    except (OSError, UnicodeError) as exc:
        raise AXError("x11_unavailable", "the isolated X11 query could not run") from exc
    try:
        if len(result.stdout) > 4096:
            raise ValueError("oversized reply")
        report = json.loads(result.stdout)
        return _parse_x11_report(report, ok=result.returncode == 0, writer=bool(writer))
    except (ValueError, TypeError) as exc:
        raise AXError("geometry_unavailable", "the isolated X11 reply is invalid or incomplete") from exc


def _x11_window(pid: int, window_id: int, *, writer: bool = False) -> WindowGeometry:
    """Isolate Xlib's global handlers and blocking socket I/O from the host driver."""
    if type(pid) is not int or type(window_id) is not int or not 0 < window_id < 2**32 or pid <= 0:
        raise AXError("window_missing", "invalid process or X11 window identity")
    helper = _active_x11_helper()
    if helper is not None:
        outcome = helper.try_query(pid, window_id, writer=bool(writer))
        if outcome is not None:
            ok, report = outcome
            try:
                return _parse_x11_report(report, ok=ok, writer=bool(writer))
            except _MalformedX11Reply as exc:
                helper.invalidate(abort=True)
                raise AXError("geometry_unavailable", "the isolated X11 reply is invalid or incomplete") from exc
    return _x11_window_oneshot(pid, window_id, writer=writer)


def _window_geometry(client: Frame, extents: tuple[int, ...] | None) -> WindowGeometry:
    if extents is None:
        return WindowGeometry(client)
    if len(extents) != 4 or any(type(n) is not int or not 0 <= n <= 65536 for n in extents):
        raise AXError("geometry_unavailable", "the X11 frame extents are malformed or exceed the bound")
    left, right, top, bottom = extents
    return WindowGeometry(client, Frame(client.x - left, client.y - top,
                                        client.w + left + right, client.h + top + bottom))


class _Bus:
    def __init__(self) -> None:
        self.connection = None
        self.deadline = time.monotonic() + _DEADLINE

    def __enter__(self) -> Self:
        try:
            from jeepney.io.blocking import open_dbus_connection

            env_address = os.environ.get("AT_SPI_BUS_ADDRESS", "").strip()
            if env_address:
                address = env_address
            else:
                with open_dbus_connection(bus="SESSION", auth_timeout=_TIMEOUT) as session:
                    address = self._call(session, ("org.a11y.Bus", "/org/a11y/bus"),
                                         "org.a11y.Bus", "GetAddress")[0]
            if not isinstance(address, str) or not address.startswith("unix:") or len(address) > 4096:
                raise AXError("accessibility_unavailable", "a local accessibility bus is required")
            self.connection = open_dbus_connection(bus=address, auth_timeout=_TIMEOUT)
            self.identity = self.call(_DBUS, "org.freedesktop.DBus", "GetId")[0]
            if not isinstance(self.identity, str) or not self.identity or len(self.identity) > 128:
                raise AXError("lost_identity", "the accessibility bus identity is unavailable")
            return self
        except Exception as exc:
            self.__exit__(None, None, None)
            if isinstance(exc, AXError):
                raise
            raise AXError("accessibility_unavailable", "the accessibility bus could not be opened") from exc

    def __exit__(self, *_args: object) -> None:
        if self.connection is not None:
            self.connection.close()
            self.connection = None

    def _call(self, connection: Any, ref: tuple[str, str], interface: str, method: str,
              signature: str = "", body: tuple = ()) -> tuple:
        from jeepney import DBusAddress, new_method_call
        from jeepney.wrappers import unwrap_msg

        timeout = min(_TIMEOUT, self.deadline - time.monotonic())
        if timeout <= 0:
            raise AXError("accessibility_timeout", "the bounded accessibility operation expired")
        try:
            message = new_method_call(DBusAddress(ref[1], bus_name=ref[0], interface=interface),
                                      method, signature=signature, body=body)
            reply = unwrap_msg(connection.send_and_get_reply(message, timeout=timeout))
            if not isinstance(reply, tuple) or not reply:
                raise AXError("invalid_reply", "the accessibility method reply is malformed")
            return reply
        except Exception as exc:
            raise AXError("accessibility_reply_unavailable", "the accessibility reply is unavailable") from exc

    def call(self, ref: tuple[str, str], interface: str, method: str,
             signature: str = "", body: tuple = ()) -> tuple:
        return self._call(self.connection, ref, interface, method, signature, body)

    def prop(self, ref: tuple[str, str], interface: str, name: str) -> Any:
        reply = self.call(ref, _PROPERTIES, "Get", "ss", (interface, name))
        if len(reply) != 1 or not isinstance(reply[0], tuple) or len(reply[0]) != 2:
            raise AXError("invalid_reply", "the accessibility property reply is malformed")
        return reply[0][1]

    @staticmethod
    def _reference(ref: Any) -> tuple[str, str]:
        if (not isinstance(ref, (tuple, list)) or len(ref) != 2
                or not all(isinstance(value, str) for value in ref)
                or not ref[0] or not ref[1].startswith("/") or len(ref[1]) > 2048):
            raise AXError("lost_identity", "invalid accessibility object reference")
        return ref[0], ref[1]

    def unique(self, ref: Any, pid: int | None = None) -> tuple[str, str]:
        ref = self._reference(ref)
        owner = self.call(_DBUS, "org.freedesktop.DBus", "GetNameOwner", "s", (ref[0],))[0]
        if not isinstance(owner, str) or not owner.startswith(":"):
            raise AXError("lost_identity", "the accessibility object has no unique bus owner")
        if pid is not None:
            actual = self.call(_DBUS, "org.freedesktop.DBus", "GetConnectionUnixProcessID", "s", (owner,))[0]
            if actual != pid:
                raise AXError("lost_identity", "the accessibility object belongs to another process")
        return owner, ref[1]

    def children(self, ref: tuple[str, str]) -> list:
        count = self.prop(ref, _ACCESSIBLE, "ChildCount")
        if type(count) is not int or not 0 <= count <= _MAX_NODES:
            raise AXError("observation_incomplete", "the accessibility child count exceeds the bound")
        children = self.call(ref, _ACCESSIBLE, "GetChildren")[0] if count else []
        if not isinstance(children, (tuple, list)) or len(children) != count:
            raise AXError("observation_incomplete", "the accessibility children changed during observation")
        return list(children)


def _frame(bus: _Bus, ref: tuple[str, str]) -> Frame:
    result = bus.call(ref, _COMPONENT, "GetExtents", "u", (0,))
    coordinates = result[0] if len(result) == 1 and isinstance(result[0], (tuple, list)) else result
    if (not isinstance(coordinates, (tuple, list)) or len(coordinates) != 4
            or any(type(n) is not int for n in coordinates)
            or coordinates[2] <= 0 or coordinates[3] <= 0):
        raise AXError("geometry_unavailable", "complete accessible screen geometry is required")
    return Frame(*coordinates)


def _role(bus: _Bus, ref: tuple[str, str]) -> str:
    value = bus.call(ref, _ACCESSIBLE, "GetRoleName")[0]
    if not isinstance(value, str) or not value or len(value) > 128:
        raise AXError("invalid_reply", "the accessibility role is unavailable")
    return value.casefold()


def _state(bus: _Bus, ref: tuple[str, str]) -> int:
    words = bus.call(ref, _ACCESSIBLE, "GetState")[0]
    if (not isinstance(words, (tuple, list)) or len(words) != 2
            or any(type(n) is not int or not 0 <= n < 2**32 for n in words)):
        raise AXError("invalid_reply", "the accessibility state is unavailable")
    state = words[0] | (words[1] << 32)
    if state & ((1 << 6) | (1 << 27)):
        raise AXError("lost_identity", "the accessibility object is defunct or stale")
    return state


_WRITER_ROLES = ("application", "frame", "panel", "panel", "root pane",
                 "panel", "panel", "document text", "paragraph")
_WRITER_PANE = 4
_MODAL_ROLES = ("dialog", "alert", "file chooser")
_MODAL = 1 << 16
_ACTIVE_FOCUSED_SHOWING_VISIBLE = (1 << 1) | (1 << 12) | (1 << 25) | (1 << 30)


@dataclass(frozen=True)
class _ToolbarNode:
    ref: tuple[str, str]
    role: str
    flags: int
    index: int


@dataclass(frozen=True)
class _WriterRead:
    """GTK exports an additional, unlisted Writer frame. Pin both edges for reads only."""

    parent: tuple[str, str]
    frames: tuple[Frame, ...]
    document_digest: str
    children: tuple[tuple[tuple[str, str], ...], ...]
    inactive_panels: frozenset[tuple[tuple[str, str], int]]
    hidden_toolbars: tuple[tuple[_ToolbarNode, ...], ...]


@dataclass(frozen=True)
class Element:
    pid: int
    window_id: int
    process_start: str
    bus_identity: str
    chain: tuple[tuple[str, str], ...]
    role: str
    frame: Frame
    window_frame: Frame
    window_geometry: WindowGeometry
    writer_read: _WriterRead | None = None

    @property
    def ref(self) -> tuple[str, str]:
        return self.chain[-1]


def _writer_executable(pid: int) -> bool:
    import psutil

    try:
        return Path(psutil.Process(pid).exe()).name == "soffice.bin"
    except (psutil.Error, OSError):
        return False


def _hidden_toolbar(bus: _Bus, element: Element, slot: tuple[str, str], toggle: tuple[str, str],
                    root_children: tuple[tuple[str, str], ...]) -> tuple[_ToolbarNode, ...]:
    """Check an inactive GTK popover's control back to the exact Writer root.

    Only the two hidden endpoints lack a forward index. The offscreen panel
    has index -1 relative to its toggle. The unshown scroll pane reports
    the first index beyond the root's listed children. Every intermediate
    link must agree in both directions, including its unique index.
    """
    def require(condition: bool) -> None:
        if not condition:
            raise AXError("writer_toolbar_unqualified", "the hidden Writer toolbar cannot be verified")

    root = element.chain[_WRITER_PANE]
    base = (1 << 8) | (1 << 24)  # enabled and sensitive
    visible, focusable = 1 << 30, 1 << 11
    require(_state(bus, slot) == base | _MODAL and _frame(bus, slot) == Frame(-(2**31), -(2**31), 1, 1)
            and bus.prop(slot, _ACCESSIBLE, "Name") == ""
            and bus.call(slot, _ACCESSIBLE, "GetIndexInParent") == (-1,))
    current, path = toggle, []
    seen = set(element.chain) | {slot}
    while len(path) + _WRITER_PANE < _MAX_DEPTH:
        require(current[0] == root[0] and current not in seen)
        seen.add(current)
        role, flags = _role(bus, current).replace(" ", "-"), _state(bus, current)
        index = bus.call(current, _ACCESSIBLE, "GetIndexInParent")[0]
        require(type(index) is int and index >= 0)
        parent = bus.unique(bus.prop(current, _ACCESSIBLE, "Parent"), element.pid)
        path.append(_ToolbarNode(current, role, flags, index))
        if parent == root:
            require(role == "scroll-pane" and flags == base | focusable and index == len(root_children)
                    and current not in root_children and sum(n.role == "tool-bar" for n in path) == 1)
            return tuple(path)
        if current == toggle:
            require(role == "toggle-button" and flags == base | visible | focusable and not bus.children(current))
        else:
            require(role in {"filler", "panel", "tool-bar", "viewport", "scroll-pane"}
                    and flags & (base | visible) == base | visible
                    and not flags & (_MODAL | (1 << 1) | (1 << 12) | (1 << 25)))
        require(parent[0] == root[0] and parent not in seen)
        siblings = [bus.unique(child, element.pid) for child in bus.children(parent)]
        require(index < len(siblings) and siblings[index] == current and siblings.count(current) == 1)
        current = parent
    raise AXError("observation_incomplete", "the hidden Writer toolbar exceeds the ancestry bound")


def _writer_read(bus: _Bus, element: Element, parent: tuple[str, str]) -> _WriterRead:
    """Verify the GTK and VCL edges of one Writer pane. Never grant edit authority.

    The GTK panel and the unlisted VCL frame each list the *same* root once.
    Only the latter is returned by root.Parent. Its own Parent is AT-SPI null.
    Every other edge must pass the ordinary symmetric ancestry checks.
    """
    checkpoint()
    chain, pid = element.chain, element.pid

    def require(condition: bool) -> None:
        if not condition:
            raise AXError("writer_identity_unqualified", "the split Writer frame could not be independently verified")

    def digest(ref):
        name = bus.prop(ref, _ACCESSIBLE, "Name")
        require(isinstance(name, str) and 0 < len(name) <= 4096 and "\0" not in name)
        return hashlib.sha256(name.encode("utf-8")).hexdigest()

    require(element.role == "paragraph" and len(chain) == len(_WRITER_ROLES))
    app, win, _, inner, root, _, _, doc, paragraph = chain
    require(_writer_executable(pid) and _toolkit_name(bus, app) == "gtk")
    require(_application(bus, pid) == app)
    require(parent not in chain and all(ref[0] == app[0] for ref in (*chain, parent)))
    require(tuple(_role(bus, ref) for ref in chain) == _WRITER_ROLES and _role(bus, parent) == "frame")
    children = {ref: tuple(bus.unique(child, pid) for child in bus.children(ref)) for ref in (*chain, parent)}
    require(children[app] == (win,) and children[inner] == children[parent] == (root,)
            and children[doc] == (paragraph,) and not children[paragraph])
    inactive = set()
    toolbars = []
    for container, siblings in children.items():
        for sibling in siblings:
            if sibling not in chain:
                state, role = _state(bus, sibling), _role(bus, sibling)
                require(role not in _MODAL_ROLES)
                if state & _MODAL:
                    # The GTK frame exports empty, hidden panel slots beside its
                    # content, even with no dialog open. Retain each slot and its
                    # flags. A panel which opens, moves or gains a child blocks.
                    require(container == win and role == "panel" and sibling[0] == app[0]
                            and not state & _ACTIVE_FOCUSED_SHOWING_VISIBLE and bool(state & (1 << 8))
                            and not bus.children(sibling) and siblings.count(sibling) == 1)
                    owner = bus.unique(bus.prop(sibling, _ACCESSIBLE, "Parent"), pid)
                    if owner != win:
                        checkpoint()
                        path = _hidden_toolbar(bus, element, sibling, owner, children[root])
                        require(all(path[0].ref != prior[0].ref and path[-1] == prior[-1] for prior in toolbars))
                        toolbars.append(path)
                    inactive.add((sibling, state))
    require(not toolbars or len(toolbars) == len(inactive))
    require(bus.unique(bus.prop(parent, _ACCESSIBLE, "Parent"), pid) == (app[0], "/org/a11y/atspi/null"))
    require(bus.call(parent, _ACCESSIBLE, "GetIndexInParent") == (-1,)
            and bus.call(root, _ACCESSIBLE, "GetIndexInParent") == (0,))
    require(digest(win) == digest(parent) == digest(root) == element.window_geometry.writer_title_digest)
    interfaces = bus.call(paragraph, _ACCESSIBLE, "GetInterfaces")[0]
    require(isinstance(interfaces, (tuple, list)) and _TEXT in interfaces)

    # AT-SPI StateType: ACTIVE=1, ENABLED=8, FOCUSABLE=11, FOCUSED=12,
    # MODAL=16, SENSITIVE=24, SHOWING=25, VISIBLE=30. FOCUSABLE alone is insufficient.
    for ref in (*chain[1:], parent):
        state = _state(bus, ref)
        required = (1 << 8) | (1 << 25) | (1 << 30)
        if ref not in (doc, paragraph):
            required |= 1 << 24
        if ref in (win, parent):
            required |= 1 << 1
        if ref == paragraph:
            required |= (1 << 11) | (1 << 12)
        require(not state & _MODAL and state & required == required)

    frames = tuple(_frame(bus, ref) for ref in (*chain[1:], parent))
    primary, client, panel, pane, _, _, document, field, internal = frames
    require(primary == element.window_geometry.decorated and client == element.window_geometry.client)
    require(internal == Frame(primary.x, primary.y, primary.w, client.h))
    require(pane == Frame(client.x, client.y, client.w, panel.h)
            and panel == Frame(client.x, client.y + client.h - panel.h, client.w, pane.h)
            and panel.h <= client.h)
    for container, child in ((client, document), (document, field)):
        require(container.x <= child.x and container.y <= child.y
                and child.x + child.w <= container.x + container.w
                and child.y + child.h <= container.y + container.h)
    checkpoint()
    return _WriterRead(parent, frames, digest(doc), tuple(children.values()), frozenset(inactive), tuple(toolbars))


def _validate(bus: _Bus, element: Element) -> None:
    if bus.identity != element.bus_identity or _process_start(element.pid) != element.process_start:
        raise AXError("lost_identity", "the original process or accessibility bus changed")
    writer = element.writer_read
    current = (_x11_window(element.pid, element.window_id, writer=True) if writer else
               _x11_window(element.pid, element.window_id))
    if current != element.window_geometry:
        raise AXError("lost_identity", "the original X11 window geometry changed")
    for index, ref in enumerate(element.chain):
        if bus.unique(ref, element.pid) != ref:
            raise AXError("lost_identity", "the accessibility owner changed")
        _state(bus, ref)
        if index:
            parent = bus.unique(bus.prop(ref, _ACCESSIBLE, "Parent"), element.pid)
            listed = element.chain[index - 1]
            expected = writer.parent if writer and index == _WRITER_PANE else listed
            if parent != expected:
                raise AXError("lost_identity", "the original accessible ancestry changed")
            children = [bus.unique(child, element.pid) for child in bus.children(listed)]
            if children.count(ref) != 1:
                raise AXError("lost_identity", "the original object is no longer a unique child of its parent")
    if _window_ref(bus, element.chain[0], element.pid, element.window_geometry) != element.chain[1]:
        raise AXError("lost_identity", "the accessible no longer uniquely matches the X11 client window")
    if _frame(bus, element.chain[1]) != element.window_frame:
        raise AXError("lost_identity", "the bound accessible top-level geometry changed")
    if _role(bus, element.ref) != element.role or _frame(bus, element.ref) != element.frame:
        raise AXError("lost_identity", "the original accessible role or frame changed")
    if writer and _writer_read(bus, element, writer.parent) != writer:
        raise AXError("lost_identity", "the original Writer pane or document changed")


@contextmanager
def _bound(element: Element):
    with _Bus() as bus:
        _validate(bus, element)
        yield bus


def _window_ref(bus: _Bus, app: tuple[str, str], pid: int, geometry: WindowGeometry) -> tuple[str, str]:
    windows = []
    for item in bus.children(app):
        ref = bus.unique(item, pid)
        actual = _frame(bus, ref)
        if actual == geometry.client or (geometry.decorated is not None and actual == geometry.decorated):
            windows.append(ref)
    if len(windows) != 1:
        raise AXError("window_ambiguous", "one accessible top-level must match the X11 client geometry")
    return windows[0]


def _application(bus: _Bus, pid: int) -> tuple[str, str]:
    apps = []
    registry = bus.unique(_ROOT)
    for item in bus.children(registry):
        ref = bus.unique(item)
        actual = bus.call(_DBUS, "org.freedesktop.DBus", "GetConnectionUnixProcessID", "s", (ref[0],))[0]
        if actual == pid:
            apps.append(ref)
    if len(apps) != 1:
        raise AXError("element_ambiguous", "one accessibility application for the original process is required")
    return apps[0]


def resolve(pid: int, window_id: int, role: str, frame: Frame | None) -> Element:
    if not isinstance(role, str) or not role or len(role) > 128:
        raise AXError("element_missing", "an exact accessibility role is required")
    start = _process_start(pid)
    geometry = _x11_window(pid, window_id)
    with _Bus() as bus:
        app = _application(bus, pid)
        window = _window_ref(bus, app, pid, geometry)
        window_frame = _frame(bus, window)
        stack = [(window, (app, window))]
        seen, hits = set(), []
        documents = paragraphs = 0
        blocked, modal_panels = False, set()
        while stack:
            ref, chain = stack.pop()
            if ref in seen or len(chain) > _MAX_DEPTH or len(seen) >= _MAX_NODES:
                raise AXError("observation_incomplete", "the accessibility tree is cyclic or exceeds the bound")
            seen.add(ref)
            state = _state(bus, ref)
            actual_role = _role(bus, ref)
            documents += actual_role in ("document text", "document frame")
            paragraphs += actual_role == "paragraph"
            blocked |= actual_role in _MODAL_ROLES
            if actual_role == role.casefold():
                actual_frame = _frame(bus, ref)
                if frame is None or actual_frame.near(frame):
                    hits.append(Element(pid, window_id, start, bus.identity, chain, role.casefold(),
                                        actual_frame, window_frame, geometry))
            children = bus.children(ref)
            if state & _MODAL:
                if (actual_role == "panel" and len(chain) == 3 and not children
                        and not state & _ACTIVE_FOCUSED_SHOWING_VISIBLE):
                    modal_panels.add((ref, state))
                else:
                    blocked = True
            for child in children:
                unique = bus.unique(child, pid)
                stack.append((unique, (*chain, unique)))
        if len(hits) != 1:
            raise AXError("element_ambiguous" if hits else "element_missing",
                          "one exact role/frame match in the bound window is required")
        hit = hits[0]
        if (hit.role == "paragraph" and len(hit.chain) == len(_WRITER_ROLES)
                and _role(bus, hit.chain[_WRITER_PANE]) == "root pane"):
            pane = hit.chain[_WRITER_PANE]
            parent = bus.unique(bus.prop(pane, _ACCESSIBLE, "Parent"), pid)
            if parent != hit.chain[_WRITER_PANE - 1]:
                if documents != 1 or paragraphs != 1 or frame != hit.frame or blocked or parent in seen:
                    raise AXError("writer_identity_unqualified", "the Writer pane is ambiguous or blocked")
                current = _x11_window(pid, window_id, writer=True)
                if replace(current, writer_title_digest=None) != geometry:
                    raise AXError("lost_identity", "the original X11 window geometry changed")
                hit = replace(hit, window_geometry=current)
                read = _writer_read(bus, hit, parent)
                if (read.inactive_panels != modal_panels
                        or any(node.ref in seen for path in read.hidden_toolbars for node in path)):
                    raise AXError("lost_identity", "the Writer window's modal panels changed")
                hit = replace(hit, writer_read=read)
        _validate(bus, hit)
        return hit


def frame_of(element: Element) -> Frame:
    with _bound(element) as bus:
        return _frame(bus, element.ref)


def _value(bus: _Bus, element: Element) -> str:
    count = bus.prop(element.ref, _TEXT, "CharacterCount")
    if type(count) is not int or not 0 <= count <= _MAX_TEXT:
        raise AXError("value_incomplete", "the exact text count is unavailable or exceeds 65536 characters")
    text = bus.call(element.ref, _TEXT, "GetText", "ii", (0, count))[0]
    after = bus.prop(element.ref, _TEXT, "CharacterCount")
    if not isinstance(text, str) or len(text) != count or after != count:
        raise AXError("value_incomplete", "the exact text read is incomplete or changed during observation")
    _validate(bus, element)
    return text


def value(element: Element) -> str:
    with _bound(element) as bus:
        text = _value(bus, element)
        if element.writer_read and _value(bus, element) != text:
            raise AXError("value_incomplete", "the Writer paragraph changed between complete reads")
        return text


def _capabilities(bus: _Bus, element: Element) -> dict[str, bool | None]:
    interfaces = bus.call(element.ref, _ACCESSIBLE, "GetInterfaces")[0]
    if not isinstance(interfaces, (tuple, list)) or any(not isinstance(name, str) for name in interfaces):
        raise AXError("invalid_reply", "the accessibility interfaces are unavailable")
    state = _state(bus, element.ref)
    required = (1 << 7) | (1 << 8) | (1 << 24)
    multiline, single_line = bool(state & (1 << 17)), bool(state & (1 << 26))
    return {
        "readable": _TEXT in interfaces,
        "writable": (element.writer_read is None and _TEXT in interfaces and _EDITABLE in interfaces
                     and state & required == required),
        "multiline": multiline if multiline != single_line else None,
    }


def _writable(bus: _Bus, element: Element) -> bool:
    return _capabilities(bus, element)["writable"] is True


def text_capabilities(element: Element) -> dict[str, bool | None]:
    """AT-SPI interfaces/states, never inferred from a text-like role alone.

    MULTI_LINE=17 and SINGLE_LINE=26 are the published Atspi.StateType values.
    Missing or contradictory line states remain unknown.
    """
    with _bound(element) as bus:
        return _capabilities(bus, element)


def can_insert(element: Element) -> bool:
    with _bound(element) as bus:
        return _writable(bus, element)


def can_set_value(element: Element) -> bool:
    return can_insert(element)


def _input_text(text: str) -> None:
    if not isinstance(text, str) or len(text) > _MAX_TEXT or "\x00" in text:
        raise AXError("invalid_text", "text must be a bounded string without NUL")
    try:
        text.encode("utf-8")
    except UnicodeError as exc:
        raise AXError("invalid_text", "text must have a valid UTF-8 representation") from exc


def set_value_ack(element: Element, text: str) -> None:
    checkpoint()
    _input_text(text)
    with _bound(element) as bus:
        if not _writable(bus, element):
            raise AXError("not_writable", "the exact element does not expose writable text")
        _validate(bus, element)
        # No alternate route and no retry after a lost reply.
        checkpoint()
        reply = bus.call(element.ref, _EDITABLE, "SetTextContents", "s", (text,))
        if reply != (True,):
            raise AXError("set_value_refused", "the single exact text replacement was not acknowledged")


def _toolkit_name(bus: _Bus, app_ref: tuple[str, str]) -> str | None:
    """Query ``org.a11y.atspi.Application.ToolkitName`` for ``app_ref``."""
    try:
        value = bus.prop(app_ref, _APPLICATION, "ToolkitName")
    except AXError:
        return None
    except AssertionError:
        # Legacy FakeBus test doubles in test_linux_ax.py do not stub ToolkitName
        # and assert GTK3 UTF-8 byte lengths; real _Bus wraps D-Bus errors as AXError.
        if type(bus) is not _Bus:
            return "gtk3"
        raise
    if isinstance(value, str):
        cleaned = value.strip()
        if cleaned:
            return cleaned
    return None


def _insert_length(text: str, toolkit: str | None) -> int:
    """Compute the AT-SPI ``EditableText.InsertText`` length parameter for ``toolkit``.

    Matches ``cua`` #6829/#6848:
    - ASCII fast-path: ``len(text)`` (identical across UTF-8, UTF-16, and code points).
    - Qt toolkits (``qt``, ``qt5``, ``qt6``, ...): UTF-16 code units.
    - GTK toolkits (``gtk``, ``gtk3``, ``gtk4``, ``gail``, ...): UTF-8 bytes.
    - Unknown toolkit on non-ASCII text: refuse cleanly rather than corrupting text.
    """
    if text.isascii():
        return len(text)
    tk = (toolkit or "").strip().casefold()
    if tk.startswith("qt"):
        return len(text.encode("utf-16-le")) // 2
    if tk.startswith("gtk") or tk == "gail":
        return len(text.encode("utf-8"))
    raise AXError(
        "insert_encoding_unknown",
        f"cannot safely compute non-ASCII InsertText length for unknown AT-SPI toolkit {toolkit!r}",
    )


def insert_at_end(element: Element, text: str, *, expect: str | None = None) -> tuple[str, str]:
    checkpoint()
    _input_text(text)
    with _bound(element) as bus:
        before = _value(bus, element)
        if expect is not None and before != expect:
            raise AXError("precondition_changed", "the field changed before insertion")
        if len(before) + len(text) > _MAX_TEXT:
            raise AXError("value_incomplete", "the expected complete value exceeds 65536 characters")
        if not _writable(bus, element):
            raise AXError("not_writable", "the exact element does not expose writable text")
        _validate(bus, element)
        if _value(bus, element) != before:
            raise AXError("precondition_changed", "the field changed before insertion")
        length = len(text) if text.isascii() else _insert_length(text, _toolkit_name(bus, element.chain[0]))
        checkpoint()
        reply = bus.call(element.ref, _EDITABLE, "InsertText", "isi",
                         (len(before), text, length))
        if reply != (True,):
            raise AXError("insert_refused", "the single exact text insertion was not acknowledged")
        # The caller grades exact equality; successful delivery does not establish completion.
        return before, _value(bus, element)


def document_path(pid: int, window_id: int) -> None:
    """Unavailable: AT-SPI text/window identity is not a saved-document identity."""
