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
import stat
import sys
import threading

_X_LOCK = threading.Lock()
_DISPLAY_RE = re.compile(r"(?:unix)?:\d+(?:\.\d+)?")
_SERVE_REQUEST_LIMIT = 1024
_SERVE_REPLY_LIMIT = 4096
_HEX_CHARS = frozenset("0123456789abcdef")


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


def _validate_query_inputs(pid: int, window_id: int) -> None:
    if not _DISPLAY_RE.fullmatch(os.environ.get("DISPLAY", "")):
        raise ProbeError("x11_unavailable", "a local X11 display is required for exact window binding")
    if type(pid) is not int or type(window_id) is not int or not 0 < window_id < 2**32 or pid <= 0:
        raise ProbeError("window_missing", "invalid process or X11 window identity")


def _load_query_lib():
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
    return lib


def _query_with_lib(lib, pid: int, window_id: int, *, writer: bool = False) -> dict:
    pointer, ulong, uint, integer = ctypes.c_void_p, ctypes.c_ulong, ctypes.c_uint, ctypes.c_int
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


def query(pid: int, window_id: int, *, writer: bool = False) -> dict:
    """Query the client XID, not a title or window-list ordinal."""
    _validate_query_inputs(pid, window_id)
    return _query_with_lib(_load_query_lib(), pid, window_id, writer=writer)


class _XWindowAttributes(ctypes.Structure):
    _fields_ = [
        ("x", ctypes.c_int),
        ("y", ctypes.c_int),
        ("width", ctypes.c_int),
        ("height", ctypes.c_int),
        ("border_width", ctypes.c_int),
        ("depth", ctypes.c_int),
        ("visual", ctypes.c_void_p),
        ("root", ctypes.c_ulong),
        ("c_class", ctypes.c_int),
        ("bit_gravity", ctypes.c_int),
        ("win_gravity", ctypes.c_int),
        ("backing_store", ctypes.c_int),
        ("backing_planes", ctypes.c_ulong),
        ("backing_pixel", ctypes.c_ulong),
        ("save_under", ctypes.c_int),
        ("colormap", ctypes.c_ulong),
        ("map_installed", ctypes.c_int),
        ("map_state", ctypes.c_int),
        ("all_event_masks", ctypes.c_long),
        ("your_event_mask", ctypes.c_long),
        ("do_not_propagate_mask", ctypes.c_long),
        ("override_redirect", ctypes.c_int),
        ("screen", ctypes.c_void_p),
    ]


class _XClassHint(ctypes.Structure):
    # c_char_p fields convert to Python bytes on access, losing the address
    # that XGetClassHint allocated and that we must return to XFree.
    _fields_ = [("res_name", ctypes.c_void_p), ("res_class", ctypes.c_void_p)]


_IS_VIEWABLE = 2
_XA_CARDINAL = 6
_XA_WINDOW = 33
_ALL_DESKTOPS = 0xFFFFFFFF


def _read_x11_prop(lib, display, win: int, name: bytes, prop_type: int, size: int) -> tuple[int, ...] | None:
    ulong, integer, pointer = ctypes.c_ulong, ctypes.c_int, ctypes.c_void_p
    actual, kind, count, remaining, data = ulong(), integer(), ulong(), ulong(), pointer()
    atom = lib.XInternAtom(display, name, 1)
    if not atom:
        return None
    status = lib.XGetWindowProperty(
        display, win, atom, 0, size, 0, prop_type,
        ctypes.byref(actual), ctypes.byref(kind), ctypes.byref(count),
        ctypes.byref(remaining), ctypes.byref(data),
    )
    try:
        if status or actual.value == 0 or count.value == 0:
            return None
        if actual.value != prop_type or kind.value != 32 or remaining.value or count.value != size or not data:
            return None
        values = ctypes.cast(data, ctypes.POINTER(ulong))
        return tuple(int(values[index]) for index in range(size))
    finally:
        if data:
            lib.XFree(data)


def _read_x11_class(lib, display, win: int) -> str:
    hint = _XClassHint()
    if lib.XGetClassHint(display, win, ctypes.byref(hint)):
        try:
            for address in (hint.res_class, hint.res_name):
                if address and (raw := ctypes.string_at(address)):
                    return raw.decode("utf-8", errors="replace").strip()
        finally:
            if hint.res_name:
                lib.XFree(hint.res_name)
            if hint.res_class and hint.res_class != hint.res_name:
                lib.XFree(hint.res_class)
    return ""


def query_scene_state(pid: int, window_id: int) -> dict:
    """Read X11 viewability, EWMH desktop membership, active window, and WM_CLASS for ``window_id``."""
    if not re.fullmatch(r"(?:unix)?:\d+(?:\.\d+)?", os.environ.get("DISPLAY", "")):
        raise ProbeError("x11_unavailable", "a local X11 display is required for X11 scene state")
    if type(pid) is not int or type(window_id) is not int or not 0 < window_id < 2**32 or pid <= 0:
        raise ProbeError("window_missing", "invalid process or X11 window identity")
    try:
        lib = ctypes.CDLL("libX11.so.6")
    except OSError as exc:
        raise ProbeError("x11_unavailable", "libX11 is unavailable") from exc
    pointer, ulong, integer = ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int
    lib.XOpenDisplay.argtypes, lib.XOpenDisplay.restype = [ctypes.c_char_p], pointer
    lib.XCloseDisplay.argtypes = [pointer]
    lib.XDefaultRootWindow.argtypes, lib.XDefaultRootWindow.restype = [pointer], ulong
    lib.XInternAtom.argtypes, lib.XInternAtom.restype = [pointer, ctypes.c_char_p, integer], ulong
    lib.XGetWindowProperty.argtypes = [
        pointer, ulong, ulong, ctypes.c_long, ctypes.c_long,
        integer, ulong, ctypes.POINTER(ulong), ctypes.POINTER(integer),
        ctypes.POINTER(ulong), ctypes.POINTER(ulong), ctypes.POINTER(pointer),
    ]
    lib.XGetWindowAttributes.argtypes = [pointer, ulong, ctypes.POINTER(_XWindowAttributes)]
    lib.XGetWindowAttributes.restype = integer
    lib.XGetClassHint.argtypes = [pointer, ulong, ctypes.POINTER(_XClassHint)]
    lib.XGetClassHint.restype = integer
    lib.XFree.argtypes = [pointer]
    lib.XSync.argtypes = [pointer, integer]
    lib.XSetErrorHandler.argtypes, lib.XSetErrorHandler.restype = [pointer], pointer

    errors: list[bool] = []
    callback_type = ctypes.CFUNCTYPE(integer, pointer, pointer)
    callback = callback_type(lambda _display, _event: errors.append(True) or 0)
    with _X_LOCK:
        display = lib.XOpenDisplay(None)
        if not display:
            raise ProbeError("x11_unavailable", "the X11 display could not be opened")
        previous = lib.XSetErrorHandler(ctypes.cast(callback, pointer))
        try:
            owner = _read_x11_prop(lib, display, window_id, b"_NET_WM_PID", _XA_CARDINAL, 1)
            if owner != (pid,):
                raise ProbeError("lost_identity", "the X11 client does not belong to the original process")
            attrs = _XWindowAttributes()
            ok_attrs = lib.XGetWindowAttributes(display, window_id, ctypes.byref(attrs))
            lib.XSync(display, 0)
            if errors or not ok_attrs:
                raise ProbeError("window_missing", "the X11 window attributes are unavailable")
            viewable = attrs.map_state == _IS_VIEWABLE
            root = int(lib.XDefaultRootWindow(display))
            win_desk_val = _read_x11_prop(lib, display, window_id, b"_NET_WM_DESKTOP", _XA_CARDINAL, 1)
            cur_desk_val = _read_x11_prop(lib, display, root, b"_NET_CURRENT_DESKTOP", _XA_CARDINAL, 1)
            active_val = _read_x11_prop(lib, display, root, b"_NET_ACTIVE_WINDOW", _XA_WINDOW, 1)
            win_desktop = win_desk_val[0] if win_desk_val is not None else None
            cur_desktop = cur_desk_val[0] if cur_desk_val is not None else None
            on_active_desktop: bool | None = None
            if win_desktop is not None and cur_desktop is not None:
                on_active_desktop = win_desktop == _ALL_DESKTOPS or win_desktop == cur_desktop
            active_win = active_val[0] if active_val is not None else None
            is_active = (active_win == window_id) if active_win is not None else None
            app_class = _read_x11_class(lib, display, window_id)
            return {
                "schema_version": 1,
                "viewable": viewable,
                "window_desktop": win_desktop,
                "current_desktop": cur_desktop,
                "on_active_desktop": on_active_desktop,
                "active_window_id": active_win,
                "is_active": is_active,
                "app_class": app_class,
            }
        finally:
            lib.XSync(display, 0)
            lib.XSetErrorHandler(previous)
            lib.XCloseDisplay(display)


def _topmost_window_hit(lib, display, parent: int, px: float, py: float, depth: int = 0) -> dict | None:
    if depth > 4:
        return None
    ulong, uint = ctypes.c_ulong, ctypes.c_uint
    root_ret, parent_ret = ulong(), ulong()
    children = ctypes.POINTER(ulong)()
    nchildren = uint(0)
    if not lib.XQueryTree(
        display, parent, ctypes.byref(root_ret), ctypes.byref(parent_ret),
        ctypes.byref(children), ctypes.byref(nchildren),
    ):
        return None
    try:
        for idx in range(nchildren.value - 1, -1, -1):
            child = int(children[idx])
            attrs = _XWindowAttributes()
            if not lib.XGetWindowAttributes(display, child, ctypes.byref(attrs)):
                continue
            if attrs.map_state != _IS_VIEWABLE or attrs.width <= 0 or attrs.height <= 0:
                continue
            if not (attrs.x <= px < attrs.x + attrs.width and attrs.y <= py < attrs.y + attrs.height):
                continue
            owner = _read_x11_prop(lib, display, child, b"_NET_WM_PID", _XA_CARDINAL, 1)
            cls = _read_x11_class(lib, display, child)
            if attrs.override_redirect:
                return {
                    "window_id": child,
                    "pid": owner[0] if owner is not None else None,
                    "app_class": cls,
                    "override_redirect": True,
                }
            if owner is not None or cls:
                return {
                    "window_id": child,
                    "pid": owner[0] if owner is not None else None,
                    "app_class": cls,
                    "override_redirect": False,
                }
            nested = _topmost_window_hit(lib, display, child, px - attrs.x, py - attrs.y, depth + 1)
            if nested is not None:
                return nested
            # Fail closed: a viewable top-level surface covering the point is never skipped.
            return {
                "window_id": child,
                "pid": None,
                "app_class": "",
                "override_redirect": False,
            }
        return None
    finally:
        if children:
            lib.XFree(children)


def window_at(point: tuple[float, float]) -> dict:
    """Return the topmost viewable X11 window owner/class covering ``point`` (fail-closed)."""
    if not re.fullmatch(r"(?:unix)?:\d+(?:\.\d+)?", os.environ.get("DISPLAY", "")):
        raise ProbeError("x11_unavailable", "a local X11 display is required for X11 hit test")
    try:
        lib = ctypes.CDLL("libX11.so.6")
    except OSError as exc:
        raise ProbeError("x11_unavailable", "libX11 is unavailable") from exc
    pointer, ulong, uint, integer = ctypes.c_void_p, ctypes.c_ulong, ctypes.c_uint, ctypes.c_int
    lib.XOpenDisplay.argtypes, lib.XOpenDisplay.restype = [ctypes.c_char_p], pointer
    lib.XCloseDisplay.argtypes = [pointer]
    lib.XDefaultRootWindow.argtypes, lib.XDefaultRootWindow.restype = [pointer], ulong
    lib.XInternAtom.argtypes, lib.XInternAtom.restype = [pointer, ctypes.c_char_p, integer], ulong
    lib.XGetWindowProperty.argtypes = [
        pointer, ulong, ulong, ctypes.c_long, ctypes.c_long,
        integer, ulong, ctypes.POINTER(ulong), ctypes.POINTER(integer),
        ctypes.POINTER(ulong), ctypes.POINTER(ulong), ctypes.POINTER(pointer),
    ]
    lib.XQueryTree.argtypes = [
        pointer, ulong, ctypes.POINTER(ulong), ctypes.POINTER(ulong),
        ctypes.POINTER(ctypes.POINTER(ulong)), ctypes.POINTER(uint),
    ]
    lib.XQueryTree.restype = integer
    lib.XGetWindowAttributes.argtypes = [pointer, ulong, ctypes.POINTER(_XWindowAttributes)]
    lib.XGetWindowAttributes.restype = integer
    lib.XGetClassHint.argtypes = [pointer, ulong, ctypes.POINTER(_XClassHint)]
    lib.XGetClassHint.restype = integer
    lib.XFree.argtypes = [pointer]
    lib.XSync.argtypes = [pointer, integer]
    lib.XSetErrorHandler.argtypes, lib.XSetErrorHandler.restype = [pointer], pointer

    errors: list[bool] = []
    callback_type = ctypes.CFUNCTYPE(integer, pointer, pointer)
    callback = callback_type(lambda _display, _event: errors.append(True) or 0)
    px, py = float(point[0]), float(point[1])
    with _X_LOCK:
        display = lib.XOpenDisplay(None)
        if not display:
            raise ProbeError("x11_unavailable", "the X11 display could not be opened")
        previous = lib.XSetErrorHandler(ctypes.cast(callback, pointer))
        try:
            root = int(lib.XDefaultRootWindow(display))
            hit = _topmost_window_hit(lib, display, root, px, py)
            lib.XSync(display, 0)
            if hit is None:
                raise ProbeError("window_missing", f"no viewable X11 window covers {px:g},{py:g}")
            return hit
        finally:
            lib.XSync(display, 0)
            lib.XSetErrorHandler(previous)
            lib.XCloseDisplay(display)



def _encode_frame(obj: dict) -> bytes:
    return json.dumps(obj, allow_nan=False, separators=(",", ":"), sort_keys=True).encode("ascii") + b"\n"


def _decode_request(raw: bytes, expected_seq: int) -> tuple[int, str, int, int, bool]:
    if not 0 < len(raw) <= _SERVE_REQUEST_LIMIT or not raw.endswith(b"\n"):
        raise ValueError("invalid request frame")
    packet = json.loads(raw.decode("ascii"))
    if not isinstance(packet, dict) or _encode_frame(packet) != raw:
        raise ValueError("non-canonical request frame")
    if set(packet) != {"schema_version", "seq", "nonce", "pid", "window_id", "writer"}:
        raise ValueError("invalid request fields")
    if type(packet["schema_version"]) is not int or packet["schema_version"] != 1:
        raise ValueError("invalid request schema")
    seq = packet["seq"]
    nonce = packet["nonce"]
    pid = packet["pid"]
    window_id = packet["window_id"]
    writer = packet["writer"]
    if type(seq) is not int or seq != expected_seq:
        raise ValueError("invalid request sequence")
    if not isinstance(nonce, str) or len(nonce) != 32 or set(nonce) - _HEX_CHARS:
        raise ValueError("invalid request nonce")
    if type(pid) is not int or type(window_id) is not int or type(writer) is not bool:
        raise ValueError("invalid request parameters")
    return seq, nonce, pid, window_id, writer


def _serve(read_fd: int, write_fd: int, *, query_fn=None) -> int:
    """Serve live one-at-a-time X11 geometry queries over inherited anonymous pipes.

    Never caches geometry or Display connections across requests; only the
    loaded libX11 handle and Python interpreter survive between queries.
    """
    if type(read_fd) is not int or type(write_fd) is not int or read_fd <= 2 or write_fd <= 2 or read_fd == write_fd:
        return 1
    try:
        for fd in (read_fd, write_fd):
            if not stat.S_ISFIFO(os.fstat(fd).st_mode):
                return 1
            os.set_inheritable(fd, False)
    except OSError:
        return 1

    cached_lib = None

    def run_query(pid: int, window_id: int, writer: bool) -> dict:
        nonlocal cached_lib
        if query_fn is not None:
            return query_fn(pid, window_id, writer=writer)
        _validate_query_inputs(pid, window_id)
        if cached_lib is None:
            cached_lib = _load_query_lib()
        return _query_with_lib(cached_lib, pid, window_id, writer=writer)

    requests = None
    responses = None
    try:
        requests = os.fdopen(read_fd, "rb")
        read_fd = -1
        responses = os.fdopen(write_fd, "wb")
        write_fd = -1
        expected_seq = 0
        while raw := requests.readline(_SERVE_REQUEST_LIMIT + 1):
            expected_seq += 1
            seq, nonce, pid, window_id, writer = _decode_request(raw, expected_seq)
            try:
                report = run_query(pid, window_id, writer)
                ok = True
            except ProbeError as exc:
                report = {"schema_version": 1, "error": {"code": exc.reason, "message": str(exc)}}
                ok = False
            except (ValueError, OSError, OverflowError):
                report = {"schema_version": 1, "error": {"code": "x11_unavailable",
                                                         "message": "X11 query could not be completed"}}
                ok = False
            frame = _encode_frame({
                "schema_version": 1,
                "seq": seq,
                "nonce": nonce,
                "ok": ok,
                "report": report,
            })
            if len(frame) > _SERVE_REPLY_LIMIT:
                return 1
            responses.write(frame)
            responses.flush()
            del raw, seq, nonce, pid, window_id, writer, report, ok, frame
        return 0
    except (ValueError, OSError, UnicodeDecodeError, BrokenPipeError):
        return 1
    finally:
        if responses is not None:
            try:
                responses.close()
            except OSError:
                pass
        elif write_fd >= 0:
            try:
                os.close(write_fd)
            except OSError:
                pass
        if requests is not None:
            try:
                requests.close()
            except OSError:
                pass
        elif read_fd >= 0:
            try:
                os.close(read_fd)
            except OSError:
                pass


def main() -> int:
    if len(sys.argv) == 4 and sys.argv[1] == "--serve":
        try:
            read_fd = int(sys.argv[2])
            write_fd = int(sys.argv[3])
        except ValueError:
            return 1
        return _serve(read_fd, write_fd)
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
