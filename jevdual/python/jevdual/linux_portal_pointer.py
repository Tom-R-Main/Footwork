"""GNOME / KDE Wayland RemoteDesktop portal real-pointer poster (FW-L4).

Primary transport: ``org.freedesktop.portal.RemoteDesktop`` ``ConnectToEIS`` + ``libei``
(``libei.so.1``) sender for logical-coordinate absolute motion, button, and Escape events.

Fallback transport: when ``ConnectToEIS`` or ``libei`` is unavailable, explicitly falls back to
D-Bus ``NotifyPointerMotionAbsolute`` / ``NotifyPointerButton`` / ``NotifyKeyboardKeycode`` and
discloses the fallback in ``posted_basis``. Restore tokens are wrapped in ``RedactedToken`` so
credentials never appear in logs, exceptions, or trace files.
"""

from __future__ import annotations

import contextlib
import ctypes
import json
import os
import select
import tempfile
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from jevdual.coordination import checkpoint
from jevdual.linux_pointer import DesktopExtent, LinuxPointerUnavailable, logical_to_virtual_pointer

BTN_LEFT = 0x110
KEY_ESC = 1

_PORTAL_BUS = "org.freedesktop.portal.Desktop"
_PORTAL_PATH = "/org/freedesktop/portal/desktop"
_RD_IFACE = "org.freedesktop.portal.RemoteDesktop"
_REQ_IFACE = "org.freedesktop.portal.Request"
_SESSION_IFACE = "org.freedesktop.portal.Session"

# libei constants (libei 1.x ABI)
_EI_DEVICE_CAP_POINTER_ABSOLUTE = 1 << 1
_EI_DEVICE_CAP_KEYBOARD = 1 << 2
_EI_DEVICE_CAP_BUTTON = 1 << 5

_EI_EVENT_CONNECT = 1
_EI_EVENT_DISCONNECT = 2
_EI_EVENT_SEAT_ADDED = 3
_EI_EVENT_DEVICE_ADDED = 5
_EI_EVENT_DEVICE_RESUMED = 7


class PortalRemoteDesktopUnavailable(LinuxPointerUnavailable):
    """Raised when ``org.freedesktop.portal.RemoteDesktop`` is unavailable or refused."""


class PortalEisUnavailable(LinuxPointerUnavailable):
    """Raised when ``ConnectToEIS`` or ``libei`` cannot be initialized (triggers D-Bus fallback)."""


class RedactedToken:
    """Credential wrapper ensuring portal restore tokens never appear in ``repr``, ``str``, or logs."""

    __slots__ = ("_secret",)

    def __init__(self, secret: str) -> None:
        if not secret:
            raise ValueError("restore token must be non-empty")
        self._secret = secret

    def reveal(self) -> str:
        return self._secret

    def __repr__(self) -> str:
        return "<redacted restore_token>"

    def __str__(self) -> str:
        return "<redacted restore_token>"


def load_restore_token(path: Path) -> RedactedToken | None:
    """Load a private (0600, owned by euid) restore token if present."""
    try:
        st = os.lstat(path)
    except OSError:
        return None
    if not os.path.isfile(path) or (st.st_mode & 0o077) != 0 or st.st_uid != os.geteuid():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    token = data.get("token") if isinstance(data, dict) else None
    return RedactedToken(token) if isinstance(token, str) and token else None


def save_restore_token(path: Path, token: RedactedToken) -> None:
    """Atomically persist a rotated restore token with mode 0600."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps({"token": token.reveal()}).encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(prefix=".rd-token-", dir=str(path.parent))
    try:
        os.fchmod(fd, 0o600)
        os.write(fd, payload)
        os.fsync(fd)
        os.close(fd)
        fd = -1
        os.replace(tmp_name, path)
    finally:
        if fd >= 0:
            os.close(fd)
        with contextlib.suppress(OSError):
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)


@dataclass(frozen=True)
class PortalSessionInfo:
    """Metadata returned by ``RemoteDesktop.Start``."""

    session_handle: str
    devices: int
    stream_node_id: int = 0
    restore_token: RedactedToken | None = None


class PortalRemoteDesktopClient(Protocol):
    """D-Bus ``org.freedesktop.portal.RemoteDesktop`` client contract."""

    def create_session(self) -> str: ...
    def select_devices(
        self, session_handle: str, *, restore_token: RedactedToken | None = None, persist_mode: int = 2
    ) -> None: ...
    def start(self, session_handle: str, *, parent_window: str = "") -> PortalSessionInfo: ...
    def connect_to_eis(self, session_handle: str) -> int: ...
    def notify_pointer_motion_absolute(
        self, session_handle: str, stream_node_id: int, x: float, y: float
    ) -> None: ...
    def notify_pointer_button(self, session_handle: str, button: int, state: int) -> None: ...
    def notify_keyboard_keycode(self, session_handle: str, keycode: int, state: int) -> None: ...
    def close_session(self, session_handle: str) -> None: ...


class EisSenderTransport(Protocol):
    """Minimal libei sender interface for absolute pointer + button + keyboard injection."""

    def motion_absolute(self, x: float, y: float) -> None: ...
    def button(self, button: int, pressed: bool) -> None: ...
    def key(self, keycode: int, pressed: bool) -> None: ...
    def close(self) -> None: ...


def portal_remote_desktop_available() -> bool:
    """Return True iff ``org.freedesktop.portal.RemoteDesktop`` is introspectable on the session D-Bus."""
    if not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
        return False
    try:
        from jeepney import DBusAddress, new_method_call
        from jeepney.io.blocking import open_dbus_connection
    except ImportError:
        return False
    try:
        with open_dbus_connection(bus="SESSION") as conn:
            addr = DBusAddress(_PORTAL_PATH, bus_name=_PORTAL_BUS, interface="org.freedesktop.DBus.Introspectable")
            reply = conn.send_and_get_reply(new_method_call(addr, "Introspect"), timeout=2.0)
            xml = reply.body[0] if reply.body else ""
            return _RD_IFACE in str(xml)
    except Exception:  # noqa: BLE001 - unavailability probe must never crash caller
        return False


class JeepneyRemoteDesktopClient:
    """Real session-bus ``org.freedesktop.portal.RemoteDesktop`` client backed by ``jeepney``."""

    def __init__(self, *, timeout_s: float = 5.0) -> None:
        try:
            from jeepney.io.blocking import open_dbus_connection
        except ImportError as exc:
            raise PortalRemoteDesktopUnavailable("jeepney is required for RemoteDesktop portal") from exc
        self._timeout_s = timeout_s
        try:
            self._conn = open_dbus_connection(bus="SESSION", enable_fds=True)
        except Exception as exc:
            raise PortalRemoteDesktopUnavailable(f"could not connect to session D-Bus: {exc}") from exc

    def _call_request(self, method: str, signature: str, body: tuple[Any, ...], token: str) -> dict[str, Any]:
        from jeepney import DBusAddress, MatchRule, MessageType, new_method_call
        from jeepney.bus_messages import message_bus

        sender = self._conn.unique_name.lstrip(":").replace(".", "_")
        req_path = f"/org/freedesktop/portal/desktop/request/{sender}/{token}"
        rule = MatchRule(type="signal", interface=_REQ_IFACE, member="Response", path=req_path)
        self._conn.send_and_get_reply(message_bus.AddMatch(rule), timeout=2.0)
        try:
            addr = DBusAddress(_PORTAL_PATH, bus_name=_PORTAL_BUS, interface=_RD_IFACE)
            self._conn.send_and_get_reply(new_method_call(addr, method, signature, body), timeout=self._timeout_s)
            deadline = time.monotonic() + self._timeout_s
            while time.monotonic() < deadline:
                msg = self._conn.receive(timeout=max(0.05, deadline - time.monotonic()))
                if (
                    msg.header.message_type == MessageType.signal
                    and msg.header.fields.get(1) == req_path
                    and msg.header.fields.get(3) == "Response"
                ):
                    code, results = msg.body
                    if code != 0:
                        raise PortalRemoteDesktopUnavailable(f"RemoteDesktop.{method} refused (response={code})")
                    return {k: v[1] for k, v in results.items()}
            raise PortalRemoteDesktopUnavailable(f"RemoteDesktop.{method} timed out waiting for portal Response")
        finally:
            with contextlib.suppress(Exception):
                self._conn.send_and_get_reply(message_bus.RemoveMatch(rule), timeout=1.0)

    def create_session(self) -> str:
        tok = f"fw_{uuid.uuid4().hex[:12]}"
        sess_tok = f"fws_{uuid.uuid4().hex[:12]}"
        opts = {"handle_token": ("s", tok), "session_handle_token": ("s", sess_tok)}
        res = self._call_request("CreateSession", "a{sv}", (opts,), tok)
        handle = res.get("session_handle")
        if not isinstance(handle, str) or not handle:
            raise PortalRemoteDesktopUnavailable("RemoteDesktop.CreateSession returned no session_handle")
        return handle

    def select_devices(
        self, session_handle: str, *, restore_token: RedactedToken | None = None, persist_mode: int = 2
    ) -> None:
        tok = f"fw_{uuid.uuid4().hex[:12]}"
        opts: dict[str, tuple[str, Any]] = {
            "handle_token": ("s", tok),
            "types": ("u", 1 | 2),  # keyboard + pointer
            "persist_mode": ("u", persist_mode),
        }
        if restore_token is not None:
            opts["restore_token"] = ("s", restore_token.reveal())
        self._call_request("SelectDevices", "oa{sv}", (session_handle, opts), tok)

    def start(self, session_handle: str, *, parent_window: str = "") -> PortalSessionInfo:
        tok = f"fw_{uuid.uuid4().hex[:12]}"
        opts = {"handle_token": ("s", tok)}
        res = self._call_request("Start", "osa{sv}", (session_handle, parent_window, opts), tok)
        raw_tok = res.get("restore_token")
        tok_obj = RedactedToken(raw_tok) if isinstance(raw_tok, str) and raw_tok else None
        streams = res.get("streams") or []
        stream_node = int(streams[0][0]) if streams and isinstance(streams[0], (list, tuple)) else 0
        return PortalSessionInfo(
            session_handle=session_handle,
            devices=int(res.get("devices", 0)),
            stream_node_id=stream_node,
            restore_token=tok_obj,
        )

    def connect_to_eis(self, session_handle: str) -> int:
        from jeepney import DBusAddress, new_method_call

        addr = DBusAddress(_PORTAL_PATH, bus_name=_PORTAL_BUS, interface=_RD_IFACE)
        try:
            reply = self._conn.send_and_get_reply(
                new_method_call(addr, "ConnectToEIS", "oa{sv}", (session_handle, {})),
                timeout=self._timeout_s,
            )
            fd_obj = reply.body[0]
            return fd_obj.to_raw_fd() if hasattr(fd_obj, "to_raw_fd") else int(fd_obj)
        except Exception as exc:
            raise PortalEisUnavailable(f"RemoteDesktop.ConnectToEIS unavailable: {type(exc).__name__}") from exc

    def notify_pointer_motion_absolute(
        self, session_handle: str, stream_node_id: int, x: float, y: float
    ) -> None:
        from jeepney import DBusAddress, new_method_call

        addr = DBusAddress(_PORTAL_PATH, bus_name=_PORTAL_BUS, interface=_RD_IFACE)
        self._conn.send_and_get_reply(
            new_method_call(
                addr, "NotifyPointerMotionAbsolute", "oa{sv}udd", (session_handle, {}, stream_node_id, x, y)
            ),
            timeout=2.0,
        )

    def notify_pointer_button(self, session_handle: str, button: int, state: int) -> None:
        from jeepney import DBusAddress, new_method_call

        addr = DBusAddress(_PORTAL_PATH, bus_name=_PORTAL_BUS, interface=_RD_IFACE)
        self._conn.send_and_get_reply(
            new_method_call(addr, "NotifyPointerButton", "oa{sv}iu", (session_handle, {}, button, state)),
            timeout=2.0,
        )

    def notify_keyboard_keycode(self, session_handle: str, keycode: int, state: int) -> None:
        from jeepney import DBusAddress, new_method_call

        addr = DBusAddress(_PORTAL_PATH, bus_name=_PORTAL_BUS, interface=_RD_IFACE)
        self._conn.send_and_get_reply(
            new_method_call(addr, "NotifyKeyboardKeycode", "oa{sv}iu", (session_handle, {}, keycode, state)),
            timeout=2.0,
        )

    def close_session(self, session_handle: str) -> None:
        from jeepney import DBusAddress, new_method_call

        with contextlib.suppress(Exception):
            addr = DBusAddress(session_handle, bus_name=_PORTAL_BUS, interface=_SESSION_IFACE)
            self._conn.send_and_get_reply(new_method_call(addr, "Close"), timeout=1.0)
        with contextlib.suppress(Exception):
            self._conn.close()


class LibeiSenderTransport:
    """``libei.so.1`` sender transport over an EIS socket FD obtained from ``ConnectToEIS``."""

    def __init__(self, eis_fd: int, *, timeout_s: float = 3.0) -> None:
        try:
            lib = ctypes.CDLL("libei.so.1")
        except OSError as exc:
            os.close(eis_fd)
            raise PortalEisUnavailable("libei.so.1 is unavailable") from exc
        self._lib = lib
        ptr, c_int, c_uint, c_double, c_u64 = (
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_uint32,
            ctypes.c_double,
            ctypes.c_uint64,
        )
        lib.ei_new_sender.argtypes, lib.ei_new_sender.restype = [ptr], ptr
        lib.ei_unref.argtypes, lib.ei_unref.restype = [ptr], ptr
        lib.ei_configure_name.argtypes = [ptr, ctypes.c_char_p]
        lib.ei_setup_backend_fd.argtypes, lib.ei_setup_backend_fd.restype = [ptr, c_int], c_int
        lib.ei_get_fd.argtypes, lib.ei_get_fd.restype = [ptr], c_int
        lib.ei_dispatch.argtypes = [ptr]
        lib.ei_get_event.argtypes, lib.ei_get_event.restype = [ptr], ptr
        lib.ei_event_unref.argtypes, lib.ei_event_unref.restype = [ptr], ptr
        lib.ei_event_get_type.argtypes, lib.ei_event_get_type.restype = [ptr], c_int
        lib.ei_event_get_seat.argtypes, lib.ei_event_get_seat.restype = [ptr], ptr
        lib.ei_event_get_device.argtypes, lib.ei_event_get_device.restype = [ptr], ptr
        lib.ei_seat_bind_capabilities.argtypes = [ptr, c_uint, c_uint, c_uint, c_uint]
        lib.ei_device_has_capability.argtypes, lib.ei_device_has_capability.restype = [ptr, c_uint], ctypes.c_bool
        lib.ei_device_ref.argtypes, lib.ei_device_ref.restype = [ptr], ptr
        lib.ei_device_unref.argtypes, lib.ei_device_unref.restype = [ptr], ptr
        lib.ei_device_start_emulating.argtypes = [ptr, c_uint]
        lib.ei_device_stop_emulating.argtypes = [ptr]
        lib.ei_device_pointer_motion_absolute.argtypes = [ptr, c_double, c_double]
        lib.ei_device_button_button.argtypes = [ptr, c_uint, ctypes.c_bool]
        lib.ei_device_keyboard_key.argtypes = [ptr, c_uint, ctypes.c_bool]
        lib.ei_device_frame.argtypes = [ptr, c_u64]
        lib.ei_now.argtypes, lib.ei_now.restype = [ptr], c_u64

        self._ei = lib.ei_new_sender(None)
        if not self._ei:
            os.close(eis_fd)
            raise PortalEisUnavailable("ei_new_sender failed")
        lib.ei_configure_name(self._ei, b"footwork")
        rc = lib.ei_setup_backend_fd(self._ei, eis_fd)
        if rc != 0:
            lib.ei_unref(self._ei)
            self._ei = None
            raise PortalEisUnavailable(f"ei_setup_backend_fd failed (rc={rc})")

        self._pointer_dev: ctypes.c_void_p | None = None
        self._keyboard_dev: ctypes.c_void_p | None = None
        self._seq = 1
        self._negotiate(timeout_s)

    def _negotiate(self, timeout_s: float) -> None:
        lib = self._lib
        fd = int(lib.ei_get_fd(self._ei))
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline and self._pointer_dev is None:
            rlist, _, _ = select.select([fd], [], [], max(0.02, min(0.1, deadline - time.monotonic())))
            if rlist:
                lib.ei_dispatch(self._ei)
            while True:
                ev = lib.ei_get_event(self._ei)
                if not ev:
                    break
                try:
                    ev_type = int(lib.ei_event_get_type(ev))
                    if ev_type == _EI_EVENT_DISCONNECT:
                        raise PortalEisUnavailable("EIS server disconnected during handshake")
                    if ev_type == _EI_EVENT_SEAT_ADDED:
                        seat = lib.ei_event_get_seat(ev)
                        lib.ei_seat_bind_capabilities(
                            seat,
                            _EI_DEVICE_CAP_POINTER_ABSOLUTE,
                            _EI_DEVICE_CAP_BUTTON,
                            _EI_DEVICE_CAP_KEYBOARD,
                            0,
                        )
                    elif ev_type in (_EI_EVENT_DEVICE_ADDED, _EI_EVENT_DEVICE_RESUMED):
                        dev = lib.ei_event_get_device(ev)
                        if dev and self._pointer_dev is None and lib.ei_device_has_capability(
                            dev, _EI_DEVICE_CAP_POINTER_ABSOLUTE
                        ):
                            self._pointer_dev = lib.ei_device_ref(dev)
                            if ev_type == _EI_EVENT_DEVICE_RESUMED:
                                lib.ei_device_start_emulating(self._pointer_dev, self._seq)
                                self._seq += 1
                        if dev and self._keyboard_dev is None and lib.ei_device_has_capability(
                            dev, _EI_DEVICE_CAP_KEYBOARD
                        ):
                            self._keyboard_dev = lib.ei_device_ref(dev)
                            if ev_type == _EI_EVENT_DEVICE_RESUMED:
                                lib.ei_device_start_emulating(self._keyboard_dev, self._seq)
                                self._seq += 1
                finally:
                    lib.ei_event_unref(ev)
        if self._pointer_dev is None:
            self.close()
            raise PortalEisUnavailable("EIS server provided no absolute pointer device before timeout")

    def motion_absolute(self, x: float, y: float) -> None:
        self._lib.ei_device_pointer_motion_absolute(self._pointer_dev, float(x), float(y))
        self._lib.ei_device_frame(self._pointer_dev, int(self._lib.ei_now(self._ei)))

    def button(self, button: int, pressed: bool) -> None:
        self._lib.ei_device_button_button(self._pointer_dev, int(button), bool(pressed))
        self._lib.ei_device_frame(self._pointer_dev, int(self._lib.ei_now(self._ei)))

    def key(self, keycode: int, pressed: bool) -> None:
        if self._keyboard_dev is None:
            return
        self._lib.ei_device_keyboard_key(self._keyboard_dev, int(keycode), bool(pressed))
        self._lib.ei_device_frame(self._keyboard_dev, int(self._lib.ei_now(self._ei)))

    def close(self) -> None:
        if self._pointer_dev is not None:
            with contextlib.suppress(Exception):
                self._lib.ei_device_stop_emulating(self._pointer_dev)
                self._lib.ei_device_unref(self._pointer_dev)
            self._pointer_dev = None
        if self._keyboard_dev is not None:
            with contextlib.suppress(Exception):
                self._lib.ei_device_stop_emulating(self._keyboard_dev)
                self._lib.ei_device_unref(self._keyboard_dev)
            self._keyboard_dev = None
        if self._ei is not None:
            with contextlib.suppress(Exception):
                self._lib.ei_unref(self._ei)
            self._ei = None


class PortalRemoteDesktopPoster:
    """GNOME / KDE Wayland real-pointer poster backed by ``org.freedesktop.portal.RemoteDesktop``."""

    def __init__(
        self,
        *,
        portal: PortalRemoteDesktopClient | None = None,
        eis_factory: Any = LibeiSenderTransport,
        extent: DesktopExtent | None = None,
        token_path: Path | None = None,
        stream_node_id: int | None = None,
    ) -> None:
        self._portal: PortalRemoteDesktopClient = portal if portal is not None else JeepneyRemoteDesktopClient()
        self._extent = extent
        self._token_path = token_path
        self._pointer_trace: Any = None
        self._left_down = False
        self._button_uncertain = False
        self._closed = False
        self._last_posted: tuple[float, float] = (0.0, 0.0)
        self._eis: EisSenderTransport | None = None

        stored = load_restore_token(token_path) if token_path is not None else None
        self._session_handle = self._portal.create_session()
        try:
            self._portal.select_devices(self._session_handle, restore_token=stored)
            self._session_info = self._portal.start(self._session_handle)
            if token_path is not None and self._session_info.restore_token is not None:
                save_restore_token(token_path, self._session_info.restore_token)
            self._stream_node_id = (
                stream_node_id if stream_node_id is not None else self._session_info.stream_node_id
            )
            try:
                eis_fd = self._portal.connect_to_eis(self._session_handle)
                self._eis = eis_factory(eis_fd)
                self.transport_mode = "eis"
                self.posted_basis = "xdg-desktop-portal RemoteDesktop ConnectToEIS/libei; not compositor delivery"
            except (PortalEisUnavailable, OSError):
                self._eis = None
                self.transport_mode = "dbus_fallback"
                self.posted_basis = (
                    "xdg-desktop-portal RemoteDesktop D-Bus NotifyPointer fallback (EIS unavailable); "
                    "not compositor delivery"
                )
        except Exception:
            self._portal.close_session(self._session_handle)
            raise

    def record_posts(self, trace: Any) -> None:
        self._pointer_trace = trace

    def _validate(self, x: float, y: float) -> None:
        if self._closed:
            raise LinuxPointerUnavailable("PortalRemoteDesktopPoster is closed")
        if self._extent is not None:
            logical_to_virtual_pointer(x, y, self._extent)

    def _run_traced(self, event_name: str, x: float, y: float, fn: Any) -> None:
        if self._pointer_trace is None:
            fn()
        else:
            self._pointer_trace.post(event_name, x, y, fn)

    def _send_motion(self, x: float, y: float) -> None:
        if self._eis is not None:
            self._eis.motion_absolute(x, y)
        else:
            self._portal.notify_pointer_motion_absolute(self._session_handle, self._stream_node_id, x, y)

    def _send_button(self, pressed: bool) -> None:
        if self._eis is not None:
            self._eis.button(BTN_LEFT, pressed)
        else:
            self._portal.notify_pointer_button(self._session_handle, BTN_LEFT, 1 if pressed else 0)

    def move(self, x: float, y: float) -> None:
        checkpoint()
        self._validate(x, y)
        self._run_traced("move", x, y, lambda: self._send_motion(x, y))
        self._last_posted = (x, y)

    def down(self, x: float, y: float) -> None:
        checkpoint()
        self._validate(x, y)

        def send() -> None:
            self._send_motion(x, y)
            self._send_button(True)

        self._run_traced("down", x, y, send)
        self._last_posted = (x, y)
        self._left_down = True

    def drag(self, x: float, y: float) -> None:
        checkpoint()
        self._validate(x, y)
        self._run_traced("drag", x, y, lambda: self._send_motion(x, y))
        self._last_posted = (x, y)

    def up(self, x: float, y: float) -> None:
        self._validate(x, y)

        def send() -> None:
            self._send_motion(x, y)
            self._send_button(False)

        try:
            self._run_traced("up", x, y, send)
        except Exception:
            self._button_uncertain = True
            raise
        self._last_posted = (x, y)
        self._left_down = False
        self._button_uncertain = False

    def escape(self) -> None:
        if self._closed:
            return
        if self._eis is not None:
            self._eis.key(KEY_ESC, True)
            self._eis.key(KEY_ESC, False)
        else:
            self._portal.notify_keyboard_keycode(self._session_handle, KEY_ESC, 1)
            self._portal.notify_keyboard_keycode(self._session_handle, KEY_ESC, 0)

    def location(self) -> tuple[float, float]:
        return self._last_posted

    def location_matches(self, loc: tuple[float, float], expected: tuple[float, float]) -> bool:
        return abs(loc[0] - expected[0]) <= 1.0 and abs(loc[1] - expected[1]) <= 1.0

    def foreign_input(self) -> str | None:
        return None

    def left_button_down(self) -> bool:
        if self._button_uncertain:
            raise RuntimeError("button_state_unreadable: portal release failed; physical button state unknown")
        return self._left_down

    def close(self) -> None:
        if self._closed:
            return
        try:
            if self._left_down:
                with contextlib.suppress(Exception):
                    self._send_button(False)
                self._left_down = False
        finally:
            self._closed = True
            if self._eis is not None:
                with contextlib.suppress(Exception):
                    self._eis.close()
                self._eis = None
            with contextlib.suppress(Exception):
                self._portal.close_session(self._session_handle)

    def __del__(self) -> None:
        with contextlib.suppress(Exception):
            self.close()
