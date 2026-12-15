"""Isolated read-only Xlib helper. Its caller must impose a process timeout.

Run by linux_ax with an isolated interpreter and only X11 authentication/display
settings. The process-global Xlib error handler never affects the host driver.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import sys
import threading

_X_LOCK = threading.Lock()


class ProbeError(Exception):
    def __init__(self, reason: str, message: str):
        super().__init__(message)
        self.reason = reason


def _writer_title_digest(lib, display, window_id: int) -> str:
    """Keep window names inside this process. Accept only a complete UTF-8 title."""
    atom = lib.XInternAtom(display, b"_NET_WM_NAME", 1)
    utf8 = lib.XInternAtom(display, b"UTF8_STRING", 1)
    if not atom or not utf8:
        raise ProbeError("lost_identity", "Writer window title is unavailable")
    actual, kind, count = ctypes.c_ulong(), ctypes.c_int(), ctypes.c_ulong()
    remaining, data = ctypes.c_ulong(), ctypes.c_void_p()
    status = lib.XGetWindowProperty(display, window_id, atom, 0, 1024, 0, utf8,
                                    ctypes.byref(actual), ctypes.byref(kind), ctypes.byref(count),
                                    ctypes.byref(remaining), ctypes.byref(data))
    try:
        if (status or actual.value != utf8 or kind.value != 8 or remaining.value
                or not 0 < count.value <= 4096 or not data):
            raise ProbeError("lost_identity", "Writer window title is incomplete")
        title = ctypes.string_at(data, count.value)
        if b"\x00" in title:
            raise ProbeError("lost_identity", "Writer window title is malformed")
        title.decode("utf-8")
        return hashlib.sha256(title).hexdigest()
    except UnicodeDecodeError:
        raise ProbeError("lost_identity", "Writer window title is malformed") from None
    finally:
        if data:
            lib.XFree(data)


def query(pid: int, window_id: int, *, writer: bool = False) -> dict:
    """Query the client XID, not a title or window-list ordinal."""
    if not re.fullmatch(r"(?:unix)?:\d+(?:\.\d+)?", os.environ.get("DISPLAY", "")):
        raise ProbeError("x11_unavailable", "a local X11 display is required for exact window binding")
    if type(pid) is not int or type(window_id) is not int or not 0 < window_id < 2**32 or pid <= 0:
        raise ProbeError("window_missing", "invalid process or X11 window identity")
    try:
        lib = ctypes.CDLL("libX11.so.6")
    except OSError as exc:
        raise ProbeError("x11_unavailable", "libX11 is unavailable") from exc
    pointer, ulong, uint, integer = ctypes.c_void_p, ctypes.c_ulong, ctypes.c_uint, ctypes.c_int
    lib.XOpenDisplay.argtypes, lib.XOpenDisplay.restype = [ctypes.c_char_p], pointer
    lib.XCloseDisplay.argtypes = [pointer]
    lib.XInternAtom.argtypes, lib.XInternAtom.restype = [pointer, ctypes.c_char_p, integer], ulong
    lib.XGetWindowProperty.argtypes = [pointer, ulong, ulong, ctypes.c_long, ctypes.c_long,
                                     integer, ulong, ctypes.POINTER(ulong), ctypes.POINTER(integer),
                                     ctypes.POINTER(ulong), ctypes.POINTER(ulong), ctypes.POINTER(pointer)]
    lib.XGetGeometry.argtypes = [pointer, ulong, ctypes.POINTER(ulong), ctypes.POINTER(integer),
                                ctypes.POINTER(integer), ctypes.POINTER(uint), ctypes.POINTER(uint),
                                ctypes.POINTER(uint), ctypes.POINTER(uint)]
    lib.XTranslateCoordinates.argtypes = [pointer, ulong, ulong, integer, integer,
                                         ctypes.POINTER(integer), ctypes.POINTER(integer), ctypes.POINTER(ulong)]
    lib.XFree.argtypes = [pointer]
    lib.XSync.argtypes = [pointer, integer]
    lib.XSetErrorHandler.argtypes, lib.XSetErrorHandler.restype = [pointer], pointer
    errors = []
    callback_type = ctypes.CFUNCTYPE(integer, pointer, pointer)
    callback = callback_type(lambda _display, _event: errors.append(True) or 0)
    with _X_LOCK:
        display = lib.XOpenDisplay(None)
        if not display:
            raise ProbeError("x11_unavailable", "the X11 display could not be opened")
        previous = lib.XSetErrorHandler(ctypes.cast(callback, pointer))
        try:
            def property32(name: bytes, size: int, xid: int = window_id, type_atom: int = 6) -> tuple[int, ...] | None:
                actual, kind, count, remaining, data = ulong(), integer(), ulong(), ulong(), pointer()
                atom = lib.XInternAtom(display, name, 1)
                if not atom:
                    return None
                status = lib.XGetWindowProperty(display, xid, atom, 0, size, 0, type_atom,
                                               ctypes.byref(actual), ctypes.byref(kind), ctypes.byref(count),
                                               ctypes.byref(remaining), ctypes.byref(data))
                try:
                    if status:
                        raise ProbeError("window_missing", "the X11 window property is unavailable")
                    if actual.value == 0 and count.value == 0:
                        return None
                    if actual.value != type_atom or kind.value != 32 or remaining.value or count.value != size or not data:
                        raise ProbeError("geometry_unavailable", "the X11 window property is malformed")
                    values = ctypes.cast(data, ctypes.POINTER(ulong))
                    return tuple(values[index] for index in range(size))
                finally:
                    if data:
                        lib.XFree(data)

            owner = property32(b"_NET_WM_PID", 1)
            if owner != (pid,):
                raise ProbeError("lost_identity", "the X11 client does not belong to the original process")
            extents = property32(b"_NET_FRAME_EXTENTS", 4)
            root, child = ulong(), ulong()
            x, y, screen_x, screen_y = integer(), integer(), integer(), integer()
            width, height, border, depth = uint(), uint(), uint(), uint()
            geometry = lib.XGetGeometry(display, window_id, ctypes.byref(root), ctypes.byref(x),
                                       ctypes.byref(y), ctypes.byref(width), ctypes.byref(height),
                                       ctypes.byref(border), ctypes.byref(depth))
            translated = lib.XTranslateCoordinates(display, window_id, root.value, 0, 0,
                                                  ctypes.byref(screen_x), ctypes.byref(screen_y),
                                                  ctypes.byref(child)) if geometry else 0
            extra = {}
            if writer and translated:
                # _NET_ACTIVE_WINDOW on the root has type WINDOW (XA_WINDOW = 33).
                if property32(b"_NET_ACTIVE_WINDOW", 1, root.value, 33) != (window_id,):
                    raise ProbeError("lost_identity", "Writer is not the active X11 window")
                extra["writer_title_digest"] = _writer_title_digest(lib, display, window_id)
            lib.XSync(display, 0)
            if errors or not geometry or not translated or width.value == 0 or height.value == 0:
                raise ProbeError("window_missing", "the original X11 client geometry is unavailable")
            return {"schema_version": 1,
                    "client": [screen_x.value, screen_y.value, width.value, height.value],
                    "frame_extents": extents, **extra}
        finally:
            lib.XSync(display, 0)
            lib.XSetErrorHandler(previous)
            lib.XCloseDisplay(display)



def main() -> int:
    try:
        writer = sys.argv[3:] == ["--writer"]
        if len(sys.argv) != 3 and not writer:
            raise ValueError("expected pid and window")
        report = query(int(sys.argv[1]), int(sys.argv[2]), writer=writer)
    except ProbeError as exc:
        print(json.dumps({"schema_version": 1, "error": {"code": exc.reason, "message": str(exc)}}))
        return 1
    except (ValueError, OSError, OverflowError):
        print(json.dumps({"schema_version": 1, "error": {"code": "x11_unavailable",
                                                        "message": "X11 query could not be completed"}}))
        return 1
    print(json.dumps(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
