"""Hyprland / wlroots Wayland real-pointer poster backends (FW-L3).

Primary backend: ``WlrVirtualPointerPoster`` binds ``zwlr_virtual_pointer_manager_v1`` (and
``zwp_virtual_keyboard_manager_v1`` for Escape aborts) directly over the Wayland ``AF_UNIX`` wire
protocol so the compositor moves the real hardware cursor in compositor logical coordinates inside
``ScreenCast`` v6 embedded-cursor captures, with no root ``/dev/uinput`` access and no extra pip
dependencies.

Guarded fallback: ``HyprctlFallbackPoster`` uses Hyprland IPC ``dispatch movecursor`` *only* when
``zwlr_virtual_pointer_manager_v1`` is absent from the Wayland registry. Its ``posted_basis``
explicitly discloses fallback status, and button press/drag/release refuse rather than faking input.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import socket
import struct
import tempfile
import time
from pathlib import Path
from typing import Any

from jevdual.coordination import checkpoint
from jevdual.linux_pointer import (
    DesktopExtent,
    LinuxPointerUnavailable,
    desktop_extent,
    hyprland_ipc_query,
    hyprland_monitors,
    hyprland_socket_path,
    logical_to_virtual_pointer,
)

# Linux input-event-codes.h constants
BTN_LEFT = 0x110
KEY_ESC = 1

# Wayland core opcodes
_WL_DISPLAY_ID = 1
_WL_DISPLAY_SYNC = 0
_WL_DISPLAY_GET_REGISTRY = 1
_WL_DISPLAY_EVENT_ERROR = 0
_WL_DISPLAY_EVENT_DELETE_ID = 1

_WL_REGISTRY_BIND = 0
_WL_REGISTRY_EVENT_GLOBAL = 0
_WL_REGISTRY_EVENT_GLOBAL_REMOVE = 1

_WL_CALLBACK_EVENT_DONE = 0

# zwlr_virtual_pointer_manager_v1 / zwlr_virtual_pointer_v1 opcodes
_WLR_VP_MGR_CREATE = 0
_WLR_VP_MGR_DESTROY = 1
_WLR_VP_MOTION_ABSOLUTE = 1
_WLR_VP_BUTTON = 2
_WLR_VP_FRAME = 4
_WLR_VP_DESTROY = 8

# zwp_virtual_keyboard_manager_v1 / zwp_virtual_keyboard_v1 opcodes
_ZWP_VK_MGR_CREATE = 0
_ZWP_VK_KEYMAP = 0
_ZWP_VK_KEY = 1
_ZWP_VK_DESTROY = 3
_WL_KEYBOARD_KEYMAP_FORMAT_XKB_V1 = 1

_MINIMAL_ESC_XKB_KEYMAP = (
    b'xkb_keymap {\n'
    b'  xkb_keycodes "(unnamed)" {\n'
    b'    minimum = 8;\n'
    b'    maximum = 255;\n'
    b'    <ESC> = 9;\n'
    b'  };\n'
    b'  xkb_types "(unnamed)" {\n'
    b'    virtual_modifiers NumLock;\n'
    b'    type "ONE_LEVEL" { modifiers = none; level_name[Level1] = "Any"; };\n'
    b'  };\n'
    b'  xkb_compatibility "(unnamed)" {\n'
    b'    interpret.useModMapMods = AnyLevel;\n'
    b'    interpret.repeat = False;\n'
    b'  };\n'
    b'  xkb_symbols "(unnamed)" {\n'
    b'    key <ESC> { [ Escape ] };\n'
    b'  };\n'
    b'};\n'
)


class WaylandProtocolError(RuntimeError):
    """Raised when the Wayland compositor returns a ``wl_display.error`` event or disconnects."""


class WaylandDisplayUnavailable(LinuxPointerUnavailable):
    """Raised when ``WAYLAND_DISPLAY`` is unset or its Wayland Unix socket cannot be resolved."""

    code = "wayland_display_missing"


class WlrVirtualPointerUnavailable(LinuxPointerUnavailable):
    """Raised when ``zwlr_virtual_pointer_manager_v1`` is not advertised by the Wayland compositor."""

    code = "wlr_virtual_pointer_unavailable"


class HyprlandFallbackUnsupported(LinuxPointerUnavailable):
    """Raised when Hyprland IPC ``dispatch movecursor`` is unsupported (e.g. Hyprland >= 0.56 Lua breakage)."""

    code = "hyprland_movecursor_unsupported"


_HYPR_VERSION_RE = re.compile(r"v?(\d+)\.(\d+)(?:\.(\d+))?")
_HYPR_LUA_ERROR_RE = re.compile(
    r"(?:lua|parse\s+error|syntax\s+error|unexpected\s+symbol|invalid\s+dispatcher|unknown\s+request)",
    re.IGNORECASE,
)


def parse_hyprland_version(payload: Any) -> tuple[int, int, int] | None:
    """Parse ``j/version`` JSON or a version string into ``(major, minor, patch)``, or ``None``."""
    data = payload
    if isinstance(payload, (str, bytes, bytearray)):
        text = payload.decode("utf-8", errors="replace") if isinstance(payload, (bytes, bytearray)) else payload
        stripped = text.strip()
        if not stripped:
            return None
        if stripped.startswith("{"):
            try:
                data = json.loads(stripped)
            except ValueError:
                return None
        else:
            match = _HYPR_VERSION_RE.search(stripped)
            if not match:
                return None
            return (int(match.group(1)), int(match.group(2)), int(match.group(3) or 0))
    if isinstance(data, dict):
        for field in ("version", "tag"):
            val = data.get(field)
            if isinstance(val, str):
                match = _HYPR_VERSION_RE.search(val)
                if match:
                    return (int(match.group(1)), int(match.group(2)), int(match.group(3) or 0))
    return None


def hyprland_version(*, socket_path: Path | None = None) -> tuple[int, int, int] | None:
    """Query Hyprland IPC ``j/version`` and return ``(major, minor, patch)`` or ``None``."""
    try:
        raw = hyprland_ipc_query("j/version", socket_path=socket_path)
    except (OSError, ValueError, LinuxPointerUnavailable):
        return None
    return parse_hyprland_version(raw)


def require_wayland_socket_path(env: dict[str, str] | None = None) -> Path:
    """Resolve the active Wayland display Unix socket path or fail closed with ``WaylandDisplayUnavailable``."""
    source = os.environ if env is None else env
    display = source.get("WAYLAND_DISPLAY", "").strip()
    if not display:
        raise WaylandDisplayUnavailable(
            "wayland_display_missing: WAYLAND_DISPLAY is not set; cannot connect to Wayland compositor"
        )
    sock = wayland_socket_path(source)
    if sock is None:
        raise WaylandDisplayUnavailable(
            f"wayland_display_missing: WAYLAND_DISPLAY={display!r} socket not found"
        )
    return sock


def wayland_socket_path(env: dict[str, str] | None = None) -> Path | None:
    """Resolve the active Wayland display Unix socket path safely."""
    source = os.environ if env is None else env
    display = source.get("WAYLAND_DISPLAY", "")
    if not display:
        return None
    disp_path = Path(display)
    if disp_path.is_absolute():
        return disp_path if disp_path.exists() else None
    if len(disp_path.parts) != 1 or disp_path.parts[0] in (".", ".."):
        return None
    rt = source.get("XDG_RUNTIME_DIR", "")
    if not rt:
        return None
    candidate = Path(rt) / display
    return candidate if candidate.exists() else None


def _wl_pack_string(text: str) -> bytes:
    raw = text.encode("utf-8") + b"\x00"
    pad = (4 - (len(raw) % 4)) % 4
    return struct.pack("=I", len(raw)) + raw + (b"\x00" * pad)


def _wl_unpack_string(payload: bytes, offset: int) -> tuple[str, int]:
    if offset + 4 > len(payload):
        raise WaylandProtocolError("truncated Wayland string length")
    (length,) = struct.unpack_from("=I", payload, offset)
    offset += 4
    padded = (length + 3) & ~3
    if length == 0 or offset + padded > len(payload):
        raise WaylandProtocolError(f"invalid Wayland string length {length}")
    raw = payload[offset : offset + length - 1]
    return raw.decode("utf-8", errors="replace"), offset + padded


def _wl_pack_msg(object_id: int, opcode: int, payload: bytes = b"") -> bytes:
    size = 8 + len(payload)
    if size > 0xFFFF or size % 4 != 0:
        raise ValueError(f"invalid Wayland message size {size}")
    return struct.pack("=II", object_id, (size << 16) | (opcode & 0xFFFF)) + payload


def _monotonic_ms_u32() -> int:
    return (time.clock_gettime_ns(time.CLOCK_MONOTONIC) // 1_000_000) & 0xFFFFFFFF


class WaylandWireClient:
    """Minimal synchronous Wayland wire-protocol client over ``AF_UNIX``."""

    def __init__(self, socket_path: Path, *, timeout_s: float = 2.0) -> None:
        self.socket_path = socket_path
        self._sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._sock.settimeout(timeout_s)
        self._sock.connect(str(socket_path))
        self._next_id = 2
        self._buf = bytearray()
        self.globals: dict[str, tuple[int, int]] = {}
        self._registry_id = self._alloc_id()
        self._send(_wl_pack_msg(_WL_DISPLAY_ID, _WL_DISPLAY_GET_REGISTRY, struct.pack("=I", self._registry_id)))
        self.roundtrip()

    def _alloc_id(self) -> int:
        obj_id = self._next_id
        self._next_id += 1
        return obj_id

    def _send(self, data: bytes, *, fds: list[int] | None = None) -> None:
        if not fds:
            self._sock.sendall(data)
            return
        ancillary = [(socket.SOL_SOCKET, socket.SCM_RIGHTS, struct.pack(f"={len(fds)}i", *fds))]
        sent = self._sock.sendmsg([data], ancillary)
        if sent < len(data):
            self._sock.sendall(data[sent:])

    def _recv_exact(self, nbytes: int) -> bytes:
        while len(self._buf) < nbytes:
            chunk = self._sock.recv(65536)
            if not chunk:
                raise WaylandProtocolError("Wayland compositor closed the connection")
            self._buf.extend(chunk)
        out = bytes(self._buf[:nbytes])
        del self._buf[:nbytes]
        return out

    def _read_event(self) -> tuple[int, int, bytes]:
        header = self._recv_exact(8)
        obj_id, size_op = struct.unpack("=II", header)
        size = size_op >> 16
        opcode = size_op & 0xFFFF
        if size < 8 or size % 4 != 0:
            raise WaylandProtocolError(f"malformed Wayland event header size={size}")
        payload = self._recv_exact(size - 8) if size > 8 else b""
        return obj_id, opcode, payload

    def roundtrip(self) -> None:
        """Send ``wl_display.sync`` and process events until the compositor replies ``done``."""
        cb_id = self._alloc_id()
        self._send(_wl_pack_msg(_WL_DISPLAY_ID, _WL_DISPLAY_SYNC, struct.pack("=I", cb_id)))
        while True:
            obj_id, opcode, payload = self._read_event()
            if obj_id == _WL_DISPLAY_ID and opcode == _WL_DISPLAY_EVENT_ERROR:
                target_id, code = struct.unpack_from("=II", payload, 0)
                message, _ = _wl_unpack_string(payload, 8)
                raise WaylandProtocolError(f"wl_display error {code} on object {target_id}: {message}")
            if obj_id == _WL_DISPLAY_ID and opcode == _WL_DISPLAY_EVENT_DELETE_ID:
                continue
            if obj_id == self._registry_id and opcode == _WL_REGISTRY_EVENT_GLOBAL:
                (name,) = struct.unpack_from("=I", payload, 0)
                interface, off = _wl_unpack_string(payload, 4)
                (version,) = struct.unpack_from("=I", payload, off)
                self.globals[interface] = (name, version)
                continue
            if obj_id == self._registry_id and opcode == _WL_REGISTRY_EVENT_GLOBAL_REMOVE:
                (removed_name,) = struct.unpack_from("=I", payload, 0)
                for iface, (gname, _ver) in list(self.globals.items()):
                    if gname == removed_name:
                        del self.globals[iface]
                continue
            if obj_id == cb_id and opcode == _WL_CALLBACK_EVENT_DONE:
                return

    def bind(self, interface: str, *, max_version: int) -> int:
        if interface not in self.globals:
            raise WaylandProtocolError(f"Wayland global {interface!r} not advertised")
        name, advertised_version = self.globals[interface]
        version = min(advertised_version, max_version)
        new_id = self._alloc_id()
        payload = struct.pack("=I", name) + _wl_pack_string(interface) + struct.pack("=II", version, new_id)
        self._send(_wl_pack_msg(self._registry_id, _WL_REGISTRY_BIND, payload))
        return new_id

    def send_request(self, object_id: int, opcode: int, payload: bytes = b"", *, fds: list[int] | None = None) -> None:
        self._send(_wl_pack_msg(object_id, opcode, payload), fds=fds)

    def close(self) -> None:
        with contextlib.suppress(OSError):
            self._sock.close()


def _create_keymap_fd(keymap_bytes: bytes) -> int:
    if hasattr(os, "memfd_create"):
        fd = os.memfd_create("footwork-xkb", 0)
        os.write(fd, keymap_bytes)
        os.lseek(fd, 0, os.SEEK_SET)
        return fd
    with tempfile.TemporaryFile() as tmp:
        tmp.write(keymap_bytes)
        tmp.flush()
        tmp.seek(0)
        return os.dup(tmp.fileno())


def hyprland_cursorpos(*, socket_path: Path | None = None) -> tuple[float, float]:
    """Read current compositor logical cursor position via Hyprland IPC ``j/cursorpos``."""
    raw = hyprland_ipc_query("j/cursorpos", socket_path=socket_path)
    data = json.loads(raw)
    if not isinstance(data, dict) or "x" not in data or "y" not in data:
        raise LinuxPointerUnavailable(f"unexpected Hyprland j/cursorpos response: {raw[:120]!r}")
    return (float(data["x"]), float(data["y"]))


class WlrVirtualPointerPoster:
    """Real-pointer poster over ``zwlr_virtual_pointer_manager_v1`` (with ``zwp_virtual_keyboard_v1`` Escape)."""

    posted_basis = "zwlr_virtual_pointer_v1 motion_absolute/button/frame; not compositor delivery"

    def __init__(
        self,
        *,
        wayland_socket: Path | None = None,
        hypr_socket: Path | None = None,
        extent: DesktopExtent | None = None,
        timeout_s: float = 2.0,
    ) -> None:
        wl_path = wayland_socket if wayland_socket is not None else require_wayland_socket_path()
        self._hypr_socket = hypr_socket if hypr_socket is not None else hyprland_socket_path()
        if extent is not None:
            self._extent = extent
        elif self._hypr_socket is not None:
            self._extent = desktop_extent(hyprland_monitors(socket_path=self._hypr_socket))
        else:
            raise LinuxPointerUnavailable("cannot determine compositor logical desktop extent without Hyprland IPC")

        self._client = WaylandWireClient(wl_path, timeout_s=timeout_s)
        self._pointer_trace: Any = None
        self._left_down = False
        self._button_uncertain = False
        self._closed = False
        self._last_posted: tuple[float, float] | None = None
        self._vptr_mgr_id: int | None = None
        self._vptr_id: int | None = None
        self._vkbd_id: int | None = None
        from jevdual.linux_guards import HyprlandInputGuard

        self._input_guard: Any = (
            HyprlandInputGuard(socket_path=self._hypr_socket) if self._hypr_socket is not None else None
        )

        try:
            if "zwlr_virtual_pointer_manager_v1" not in self._client.globals:
                raise WlrVirtualPointerUnavailable(
                    "compositor does not advertise zwlr_virtual_pointer_manager_v1"
                )
            seat_id = self._client.bind("wl_seat", max_version=1) if "wl_seat" in self._client.globals else 0
            self._vptr_mgr_id = self._client.bind("zwlr_virtual_pointer_manager_v1", max_version=2)
            self._vptr_id = self._client._alloc_id()
            self._client.send_request(
                self._vptr_mgr_id,
                _WLR_VP_MGR_CREATE,
                struct.pack("=II", seat_id, self._vptr_id),
            )
            if seat_id and "zwp_virtual_keyboard_manager_v1" in self._client.globals:
                vkbd_mgr_id = self._client.bind("zwp_virtual_keyboard_manager_v1", max_version=1)
                self._vkbd_id = self._client._alloc_id()
                self._client.send_request(
                    vkbd_mgr_id,
                    _ZWP_VK_MGR_CREATE,
                    struct.pack("=II", seat_id, self._vkbd_id),
                )
                keymap_fd = _create_keymap_fd(_MINIMAL_ESC_XKB_KEYMAP)
                try:
                    self._client.send_request(
                        self._vkbd_id,
                        _ZWP_VK_KEYMAP,
                        struct.pack("=II", _WL_KEYBOARD_KEYMAP_FORMAT_XKB_V1, len(_MINIMAL_ESC_XKB_KEYMAP)),
                        fds=[keymap_fd],
                    )
                finally:
                    os.close(keymap_fd)
            self._client.roundtrip()
        except Exception:
            self._client.close()
            raise

    def record_posts(self, trace: Any) -> None:
        self._pointer_trace = trace

    def _post_motion_absolute(self, x: float, y: float, *, event_name: str, button_state: int | None = None) -> None:
        if self._closed or self._vptr_id is None:
            raise LinuxPointerUnavailable("WlrVirtualPointerPoster is closed")
        vx, vy, x_extent, y_extent = logical_to_virtual_pointer(x, y, self._extent)
        vptr_id = self._vptr_id

        def send() -> None:
            t_ms = _monotonic_ms_u32()
            self._client.send_request(
                vptr_id,
                _WLR_VP_MOTION_ABSOLUTE,
                struct.pack("=IIIII", t_ms, vx, vy, x_extent, y_extent),
            )
            if button_state is not None:
                self._client.send_request(
                    vptr_id,
                    _WLR_VP_BUTTON,
                    struct.pack("=III", t_ms, BTN_LEFT, button_state),
                )
            self._client.send_request(vptr_id, _WLR_VP_FRAME)
            self._client.roundtrip()

        if self._pointer_trace is None:
            send()
        else:
            self._pointer_trace.post(event_name, x, y, send)
        self._last_posted = (x, y)

    def move(self, x: float, y: float) -> None:
        checkpoint()
        self._post_motion_absolute(x, y, event_name="move")

    def down(self, x: float, y: float) -> None:
        checkpoint()
        self._post_motion_absolute(x, y, event_name="down", button_state=1)
        self._left_down = True

    def drag(self, x: float, y: float) -> None:
        checkpoint()
        self._post_motion_absolute(x, y, event_name="drag")

    def up(self, x: float, y: float) -> None:
        try:
            self._post_motion_absolute(x, y, event_name="up", button_state=0)
        except Exception:
            self._button_uncertain = True
            raise
        self._left_down = False
        self._button_uncertain = False

    def escape(self) -> None:
        if self._closed:
            return
        if self._vkbd_id is not None:
            t_ms = _monotonic_ms_u32()
            self._client.send_request(self._vkbd_id, _ZWP_VK_KEY, struct.pack("=III", t_ms, KEY_ESC, 1))
            self._client.send_request(self._vkbd_id, _ZWP_VK_KEY, struct.pack("=III", t_ms + 1, KEY_ESC, 0))
            self._client.roundtrip()
            return
        if self._hypr_socket is not None:
            hyprland_ipc_query("dispatch sendshortcut ,ESCAPE,", socket_path=self._hypr_socket)

    def location(self) -> tuple[float, float]:
        if self._hypr_socket is not None:
            return hyprland_cursorpos(socket_path=self._hypr_socket)
        if self._last_posted is not None:
            return self._last_posted
        raise LinuxPointerUnavailable("cursor position readback requires Hyprland IPC")

    def location_matches(self, loc: tuple[float, float], expected: tuple[float, float]) -> bool:
        """Hyprland ``j/cursorpos`` quantizes logical coordinates to integer pixels."""
        return abs(loc[0] - expected[0]) <= 1.0 and abs(loc[1] - expected[1]) <= 1.0

    def foreign_input(self) -> str | None:
        if self._input_guard is not None:
            return self._input_guard.foreign_input()
        return None

    def left_button_down(self) -> bool:
        if self._button_uncertain:
            raise RuntimeError("button_state_unreadable: release post failed; physical button state unknown")
        return self._left_down

    def close(self) -> None:
        if self._closed:
            return
        try:
            if self._left_down and self._vptr_id is not None:
                t_ms = _monotonic_ms_u32()
                with contextlib.suppress(OSError, WaylandProtocolError):
                    self._client.send_request(
                        self._vptr_id, _WLR_VP_BUTTON, struct.pack("=III", t_ms, BTN_LEFT, 0)
                    )
                    self._client.send_request(self._vptr_id, _WLR_VP_FRAME)
                    self._client.roundtrip()
                self._left_down = False
            if self._vptr_id is not None:
                with contextlib.suppress(OSError, WaylandProtocolError):
                    self._client.send_request(self._vptr_id, _WLR_VP_DESTROY)
            if self._vkbd_id is not None:
                with contextlib.suppress(OSError, WaylandProtocolError):
                    self._client.send_request(self._vkbd_id, _ZWP_VK_DESTROY)
            if self._vptr_mgr_id is not None:
                with contextlib.suppress(OSError, WaylandProtocolError):
                    self._client.send_request(self._vptr_mgr_id, _WLR_VP_MGR_DESTROY)
            with contextlib.suppress(OSError, WaylandProtocolError):
                self._client.roundtrip()
        finally:
            self._closed = True
            self._client.close()

    def __del__(self) -> None:
        with contextlib.suppress(Exception):
            self.close()


class HyprctlFallbackPoster:
    """Guarded fallback poster using Hyprland IPC ``dispatch movecursor`` ONLY when
    ``zwlr_virtual_pointer_manager_v1`` is unavailable. Motion-only: press/drag/release refuse."""

    posted_basis = (
        "hyprctl dispatch movecursor fallback (zwlr_virtual_pointer_manager_v1 unavailable); "
        "not compositor delivery"
    )

    def __init__(
        self,
        *,
        wayland_socket: Path | None = None,
        hypr_socket: Path | None = None,
        extent: DesktopExtent | None = None,
        hypr_version: tuple[int, int, int] | None = None,
    ) -> None:
        if wayland_socket is None:
            require_wayland_socket_path()
        self._hypr_socket = hypr_socket if hypr_socket is not None else hyprland_socket_path()
        if self._hypr_socket is None:
            raise LinuxPointerUnavailable("Hyprland IPC socket not found for movecursor fallback")
        detected_version = (
            hypr_version if hypr_version is not None else hyprland_version(socket_path=self._hypr_socket)
        )
        if detected_version is not None and detected_version >= (0, 56, 0):
            ver_str = ".".join(str(part) for part in detected_version)
            raise HyprlandFallbackUnsupported(
                f"hyprland_movecursor_unsupported: Hyprland {ver_str} breaks legacy "
                "'dispatch movecursor' with Lua parse errors; enable zwlr_virtual_pointer_manager_v1"
            )
        self._extent = (
            extent if extent is not None else desktop_extent(hyprland_monitors(socket_path=self._hypr_socket))
        )
        self._pointer_trace: Any = None

    def record_posts(self, trace: Any) -> None:
        self._pointer_trace = trace

    def move(self, x: float, y: float) -> None:
        checkpoint()
        # Validate logical bounds consistently with WlrVirtualPointerPoster
        logical_to_virtual_pointer(x, y, self._extent)
        cmd = f"dispatch movecursor {round(x)} {round(y)}"

        def send() -> None:
            reply = hyprland_ipc_query(cmd, socket_path=self._hypr_socket).strip()
            if reply and reply.lower() != "ok":
                if _HYPR_LUA_ERROR_RE.search(reply):
                    raise HyprlandFallbackUnsupported(
                        f"hyprland_movecursor_unsupported: Hyprland rejected 'dispatch movecursor' "
                        f"({reply[:120]}); enable zwlr_virtual_pointer_manager_v1"
                    )
                raise LinuxPointerUnavailable(f"Hyprland movecursor failed: {reply[:120]}")

        if self._pointer_trace is None:
            send()
        else:
            self._pointer_trace.post("move", x, y, send)

    def down(self, x: float, y: float) -> None:
        raise LinuxPointerUnavailable(
            "hyprctl dispatch movecursor fallback supports cursor motion only; "
            "zwlr_virtual_pointer_manager_v1 is required for press/drag/release"
        )

    def drag(self, x: float, y: float) -> None:
        raise LinuxPointerUnavailable(
            "hyprctl dispatch movecursor fallback supports cursor motion only; "
            "zwlr_virtual_pointer_manager_v1 is required for press/drag/release"
        )

    def up(self, x: float, y: float) -> None:
        raise LinuxPointerUnavailable(
            "hyprctl dispatch movecursor fallback supports cursor motion only; "
            "zwlr_virtual_pointer_manager_v1 is required for press/drag/release"
        )

    def escape(self) -> None:
        hyprland_ipc_query("dispatch sendshortcut ,ESCAPE,", socket_path=self._hypr_socket)

    def location(self) -> tuple[float, float]:
        return hyprland_cursorpos(socket_path=self._hypr_socket)

    def location_matches(self, loc: tuple[float, float], expected: tuple[float, float]) -> bool:
        return abs(loc[0] - expected[0]) <= 1.0 and abs(loc[1] - expected[1]) <= 1.0

    def foreign_input(self) -> str | None:
        return None

    def left_button_down(self) -> bool:
        return False
