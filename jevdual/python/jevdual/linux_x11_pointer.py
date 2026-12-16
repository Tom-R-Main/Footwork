"""Linux X11 XTest real-pointer poster backend (FW-L5).

Uses ``libX11.so.6`` and ``libXtst.so.6`` (``XTestFakeMotionEvent`` / ``XTestFakeButtonEvent`` /
``XTestFakeKeyEvent``) with ``XQueryPointer`` real cursor & ``Button1Mask`` readback and
``XQueryKeymap`` foreign-key detection.
"""

from __future__ import annotations

import contextlib
import ctypes
import os
import re
import threading
from typing import Any, Protocol

from jevdual.coordination import checkpoint
from jevdual.linux_pointer import (
    DesktopExtent,
    LinuxPointerUnavailable,
    desktop_extent,
    logical_to_virtual_pointer,
    x11_display_geometry,
)

_X_LOCK = threading.Lock()

# X11 mask constants
MODIFIER_MASK = 0xFF    # Shift..Mod5 modifier bits returned by XQueryPointer
BUTTON1_MASK = 1 << 8   # 0x100
BUTTON2_MASK = 1 << 9   # 0x200
BUTTON3_MASK = 1 << 10  # 0x400
XK_ESCAPE = 0xFF1B


class XTestBackend(Protocol):
    """Minimal X11 + XTest backend contract (implemented by ctypes or test fakes)."""

    def motion(self, x: int, y: int) -> None: ...
    def button(self, button: int, pressed: bool) -> None: ...
    def escape(self) -> None: ...
    def query_pointer(self) -> tuple[float, float, int]: ...
    def query_keymap(self) -> bytes: ...
    def close(self) -> None: ...


class _CtypesXTestBackend:
    """Direct ctypes bindings to ``libX11.so.6`` and ``libXtst.so.6``."""

    def __init__(self, display_name: str | None = None) -> None:
        dname = os.environ.get("DISPLAY", "") if display_name is None else display_name
        if not re.fullmatch(r"(?:unix)?:\d+(?:\.\d+)?", dname):
            raise LinuxPointerUnavailable(f"a local X11 DISPLAY is required for XTest (got {dname!r})")
        try:
            self._x11 = ctypes.CDLL("libX11.so.6")
            self._xtst = ctypes.CDLL("libXtst.so.6")
        except OSError as exc:
            raise LinuxPointerUnavailable("libX11.so.6 or libXtst.so.6 is unavailable") from exc

        ptr, ulong, uint, integer = ctypes.c_void_p, ctypes.c_ulong, ctypes.c_uint, ctypes.c_int
        self._x11.XOpenDisplay.argtypes, self._x11.XOpenDisplay.restype = [ctypes.c_char_p], ptr
        self._x11.XCloseDisplay.argtypes = [ptr]
        self._x11.XDefaultRootWindow.argtypes, self._x11.XDefaultRootWindow.restype = [ptr], ulong
        self._x11.XSync.argtypes = [ptr, integer]
        self._x11.XKeysymToKeycode.argtypes, self._x11.XKeysymToKeycode.restype = [ptr, ulong], ctypes.c_ubyte
        self._x11.XQueryPointer.argtypes = [
            ptr, ulong, ctypes.POINTER(ulong), ctypes.POINTER(ulong),
            ctypes.POINTER(integer), ctypes.POINTER(integer),
            ctypes.POINTER(integer), ctypes.POINTER(integer),
            ctypes.POINTER(uint),
        ]
        self._x11.XQueryPointer.restype = integer
        self._x11.XQueryKeymap.argtypes = [ptr, ctypes.c_char * 32]
        self._x11.XQueryKeymap.restype = integer

        self._xtst.XTestQueryExtension.argtypes = [
            ptr, ctypes.POINTER(integer), ctypes.POINTER(integer),
            ctypes.POINTER(integer), ctypes.POINTER(integer),
        ]
        self._xtst.XTestQueryExtension.restype = integer
        self._xtst.XTestFakeMotionEvent.argtypes = [ptr, integer, integer, integer, ulong]
        self._xtst.XTestFakeMotionEvent.restype = integer
        self._xtst.XTestFakeButtonEvent.argtypes = [ptr, uint, integer, ulong]
        self._xtst.XTestFakeButtonEvent.restype = integer
        self._xtst.XTestFakeKeyEvent.argtypes = [ptr, uint, integer, ulong]
        self._xtst.XTestFakeKeyEvent.restype = integer

        with _X_LOCK:
            dpy = self._x11.XOpenDisplay(dname.encode("utf-8"))
            if not dpy:
                raise LinuxPointerUnavailable(f"could not open X11 display {dname!r}")
            ev, err, maj, mn = integer(), integer(), integer(), integer()
            has_xtest = self._xtst.XTestQueryExtension(
                dpy, ctypes.byref(ev), ctypes.byref(err), ctypes.byref(maj), ctypes.byref(mn)
            )
            if not has_xtest:
                self._x11.XCloseDisplay(dpy)
                raise LinuxPointerUnavailable("X11 XTest extension is not available on this display")
            self._dpy = dpy
            self._root = int(self._x11.XDefaultRootWindow(dpy))
            self._esc_keycode = int(self._x11.XKeysymToKeycode(dpy, XK_ESCAPE))

    def _require_open(self) -> ctypes.c_void_p:
        if not self._dpy:
            raise LinuxPointerUnavailable("XTest display connection is closed")
        return self._dpy

    def motion(self, x: int, y: int) -> None:
        with _X_LOCK:
            dpy = self._require_open()
            if not self._xtst.XTestFakeMotionEvent(dpy, -1, int(x), int(y), 0):
                raise LinuxPointerUnavailable(f"XTestFakeMotionEvent({x}, {y}) failed")
            self._x11.XSync(dpy, 0)

    def motion_and_query_pointer(self, x: int, y: int) -> tuple[float, float, int]:
        """Post XTest motion and read back pointer + mask in one X11 round-trip."""
        with _X_LOCK:
            dpy = self._require_open()
            if not self._xtst.XTestFakeMotionEvent(dpy, -1, int(x), int(y), 0):
                raise LinuxPointerUnavailable(f"XTestFakeMotionEvent({x}, {y}) failed")
            root_ret, child_ret = ctypes.c_ulong(), ctypes.c_ulong()
            rx, ry, wx, wy = ctypes.c_int(), ctypes.c_int(), ctypes.c_int(), ctypes.c_int()
            mask = ctypes.c_uint()
            ok = self._x11.XQueryPointer(
                dpy, self._root, ctypes.byref(root_ret), ctypes.byref(child_ret),
                ctypes.byref(rx), ctypes.byref(ry), ctypes.byref(wx), ctypes.byref(wy),
                ctypes.byref(mask),
            )
            if not ok:
                raise LinuxPointerUnavailable("XQueryPointer failed")
            return (float(rx.value), float(ry.value), int(mask.value))

    def button(self, button: int, pressed: bool) -> None:
        with _X_LOCK:
            dpy = self._require_open()
            if not self._xtst.XTestFakeButtonEvent(dpy, int(button), 1 if pressed else 0, 0):
                raise LinuxPointerUnavailable(f"XTestFakeButtonEvent({button}, {pressed}) failed")
            self._x11.XSync(dpy, 0)

    def escape(self) -> None:
        with _X_LOCK:
            dpy = self._require_open()
            if self._esc_keycode <= 0:
                raise LinuxPointerUnavailable("XK_Escape keycode is unavailable on this X11 display")
            self._xtst.XTestFakeKeyEvent(dpy, self._esc_keycode, 1, 0)
            self._xtst.XTestFakeKeyEvent(dpy, self._esc_keycode, 0, 0)
            self._x11.XSync(dpy, 0)

    def query_pointer(self) -> tuple[float, float, int]:
        with _X_LOCK:
            dpy = self._require_open()
            root_ret, child_ret = ctypes.c_ulong(), ctypes.c_ulong()
            rx, ry, wx, wy = ctypes.c_int(), ctypes.c_int(), ctypes.c_int(), ctypes.c_int()
            mask = ctypes.c_uint()
            ok = self._x11.XQueryPointer(
                dpy, self._root, ctypes.byref(root_ret), ctypes.byref(child_ret),
                ctypes.byref(rx), ctypes.byref(ry), ctypes.byref(wx), ctypes.byref(wy),
                ctypes.byref(mask),
            )
            if not ok:
                raise LinuxPointerUnavailable("XQueryPointer failed")
            return (float(rx.value), float(ry.value), int(mask.value))

    def query_keymap(self) -> bytes:
        with _X_LOCK:
            dpy = self._require_open()
            buf = (ctypes.c_char * 32)()
            self._x11.XQueryKeymap(dpy, buf)
            return bytes(buf)

    def close(self) -> None:
        with _X_LOCK:
            if self._dpy:
                self._x11.XCloseDisplay(self._dpy)
                self._dpy = None


class XTestPoster:
    """Real-pointer poster over X11 ``XTest`` implementing ``drag.Poster``."""

    posted_basis = "XTestFakeMotionEvent/XTestFakeButtonEvent; not X11 delivery"
    _fences_own_post = True

    def __init__(
        self,
        *,
        backend: XTestBackend | None = None,
        extent: DesktopExtent | None = None,
        display_name: str | None = None,
    ) -> None:
        self._extent = extent if extent is not None else desktop_extent(x11_display_geometry())
        self._backend: XTestBackend = backend if backend is not None else _CtypesXTestBackend(display_name)
        self._pointer_trace: Any = None
        self._owned_left_down = False
        self._closed = False
        self._base_keymap = self._backend.query_keymap()
        _rx, _ry, base_mask = self._backend.query_pointer()
        self._base_mod_mask = int(base_mask) & MODIFIER_MASK
        self._last_motion_pointer: tuple[float, float, int] | None = None

    def record_posts(self, trace: Any) -> None:
        self._pointer_trace = trace

    def _validate(self, x: float, y: float) -> tuple[int, int]:
        if self._closed:
            raise LinuxPointerUnavailable("XTestPoster is closed")
        logical_to_virtual_pointer(x, y, self._extent)
        return (round(x), round(y))

    def _run_traced(self, event_name: str, x: float, y: float, fn: Any) -> None:
        if self._pointer_trace is None:
            fn()
        else:
            self._pointer_trace.post(event_name, x, y, fn)

    def _post_motion(self, ix: int, iy: int) -> None:
        self._last_motion_pointer = None
        combined = getattr(self._backend, "motion_and_query_pointer", None)
        if callable(combined):
            self._last_motion_pointer = combined(ix, iy)
        else:
            self._backend.motion(ix, iy)

    def _foreign_from_mask(self, mask: int) -> str | None:
        if mask & BUTTON3_MASK:
            return "right_down"
        if mask & BUTTON2_MASK:
            return "other_down"
        if not self._owned_left_down and (mask & BUTTON1_MASK):
            return "left_down"
        if (mask & MODIFIER_MASK) & ~self._base_mod_mask:
            return "key_down"
        return None

    def move(self, x: float, y: float) -> None:
        self._last_motion_pointer = None
        checkpoint()
        ix, iy = self._validate(x, y)
        self._run_traced("move", x, y, lambda: self._post_motion(ix, iy))

    def down(self, x: float, y: float) -> None:
        self._last_motion_pointer = None
        checkpoint()
        ix, iy = self._validate(x, y)

        def send() -> None:
            self._backend.motion(ix, iy)
            self._backend.button(1, True)

        self._run_traced("down", x, y, send)
        self._owned_left_down = True

    def drag(self, x: float, y: float) -> None:
        self._last_motion_pointer = None
        checkpoint()
        ix, iy = self._validate(x, y)
        self._run_traced("drag", x, y, lambda: self._post_motion(ix, iy))

    def up(self, x: float, y: float) -> None:
        self._last_motion_pointer = None
        ix, iy = self._validate(x, y)

        def send() -> None:
            self._backend.motion(ix, iy)
            self._backend.button(1, False)

        self._run_traced("up", x, y, send)
        self._owned_left_down = False

    def escape(self) -> None:
        self._last_motion_pointer = None
        if not self._closed:
            self._backend.escape()

    def location(self) -> tuple[float, float]:
        self._last_motion_pointer = None
        rx, ry, _mask = self._backend.query_pointer()
        return (rx, ry)

    def location_matches(self, loc: tuple[float, float], expected: tuple[float, float]) -> bool:
        return abs(loc[0] - expected[0]) <= 1.0 and abs(loc[1] - expected[1]) <= 1.0

    def left_button_down(self) -> bool:
        self._last_motion_pointer = None
        _rx, _ry, mask = self._backend.query_pointer()
        return bool(mask & BUTTON1_MASK)

    def inspect_pointer(
        self,
        *,
        check_keymap: bool = True,
        consume_post_snapshot: bool = False,
    ) -> tuple[tuple[float, float], str | None]:
        """Return ``((x, y), foreign_cause)`` in one pointer read plus optional keymap check."""
        if consume_post_snapshot and self._last_motion_pointer is not None:
            rx, ry, mask = self._last_motion_pointer
            self._last_motion_pointer = None
        else:
            self._last_motion_pointer = None
            rx, ry, mask = self._backend.query_pointer()
        cause = self._foreign_from_mask(mask)
        if cause is None and check_keymap:
            keymap = self._backend.query_keymap()
            if any((cur & ~base) for cur, base in zip(keymap, self._base_keymap, strict=False)):
                cause = "key_down"
        return ((rx, ry), cause)

    def foreign_input(self) -> str | None:
        _loc, cause = self.inspect_pointer(check_keymap=True, consume_post_snapshot=False)
        return cause

    def close(self) -> None:
        self._last_motion_pointer = None
        if self._closed:
            return
        try:
            if self._owned_left_down:
                with contextlib.suppress(Exception):
                    self._backend.button(1, False)
                self._owned_left_down = False
        finally:
            self._closed = True
            with contextlib.suppress(Exception):
                self._backend.close()

    def __del__(self) -> None:
        with contextlib.suppress(Exception):
            self.close()
