"""Opt-in isolated Linux GNOME/Mutter and KDE/KWin Wayland portal diagnostic.

Exercises real Wayland compositor startup (software-rendered, no GPU/DRM),
real ``xdg-desktop-portal`` discovery and version/capability reporting,
production ``linux_portal_pointer`` / ``linux_dev_qualify`` agreement, and
pre-grant request lifecycle + self-cancellation (``Request.Close`` +
``Session.Close``) before any human consent grant.

Safety invariants:
- Never automates or bypasses consent dialogs.
- Never posts pointer motion, button clicks, or keyboard events.
- Never starts screen recording.
- Never outputs restore tokens, secrets, raw D-Bus sender IDs, or private paths.
"""

from __future__ import annotations

import argparse
import contextlib
import ctypes
import importlib.metadata
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
import xml.etree.ElementTree as ET
from collections.abc import Mapping, Sequence
from contextlib import ExitStack
from pathlib import Path
from typing import Any

from jevdual import linux_dev_qualify, linux_portal_pointer, linux_wayland_pointer

PORTAL_BUS = "org.freedesktop.portal.Desktop"
PORTAL_PATH = "/org/freedesktop/portal/desktop"
RD_IFACE = "org.freedesktop.portal.RemoteDesktop"
SC_IFACE = "org.freedesktop.portal.ScreenCast"
IMPL_RD_IFACE = "org.freedesktop.impl.portal.RemoteDesktop"
IMPL_SC_IFACE = "org.freedesktop.impl.portal.ScreenCast"
REQ_IFACE = "org.freedesktop.portal.Request"
SESSION_IFACE = "org.freedesktop.portal.Session"
PROPS_IFACE = "org.freedesktop.DBus.Properties"
INTROSPECT_IFACE = "org.freedesktop.DBus.Introspectable"

ALLOWLISTED_BUS_NAMES: tuple[str, ...] = (
    "org.freedesktop.portal.Desktop",
    "org.freedesktop.impl.portal.desktop.gnome",
    "org.freedesktop.impl.portal.desktop.kde",
    "org.freedesktop.impl.portal.desktop.gtk",
    "org.freedesktop.impl.portal.desktop.wlr",
    "org.gnome.Mutter.RemoteDesktop",
    "org.gnome.Mutter.ScreenCast",
    "org.gnome.Mutter.DisplayConfig",
    "org.gnome.Shell",
    "org.gnome.Shell.Introspect",
    "org.kde.KWin",
    "org.kde.KWin.ScreenShot2",
    "org.kde.kwin.VirtualKeyboard",
    "org.kde.kglobalaccel",
    "org.kde.plasmashell",
)

ALLOWLISTED_LOG_MARKERS: tuple[str, ...] = (
    "llvmpipe",
    "softpipe",
    "swrast",
    "pixman",
    "surfaceless renderer",
    "added virtual monitor",
    "failed to start x wayland",
    "no drm",
    "drm device",
    "failed to open drm",
    "failed to initialize egl",
    "failed to create egl",
    "egl_bad",
    "failed to open a seat",
    "no seat",
    "logind",
    "systemd",
    "pipewire",
    "failed to connect to pipewire",
    "gnome-shell",
    "org.gnome.shell",
    "org.gnome.mutter.remotedesktop",
    "org.gnome.mutter.screencast",
    "failed to create remote desktop session",
    "could not connect to wayland",
    "could not open display",
    "no screens found",
    "failed to create wayland",
    "failed to bind",
    "remote desktop",
    "screencast",
    "eis",
    "libei",
    "portal",
    "virtual-monitor",
    "headless",
    "kwin_wayland",
    "kwin_core",
    "kwin_wayland_drm",
    "kwin_wayland_virtual",
    "xdg-desktop-portal-gnome",
    "xdg-desktop-portal-kde",
    "org.freedesktop.impl.portal.remotedesktop",
    "no backend",
    "not implemented",
    "permission denied",
    "cannot open display",
    "qt.qpa.plugin",
    "qt.qpa.wayland",
    "could not load the qt platform plugin",
    "fatal",
    "segmentation fault",
    "aborted",
    "assert",
    "timeout",
)

LIBEI_REQUIRED_SYMBOLS: tuple[str, ...] = (
    "ei_new_sender",
    "ei_unref",
    "ei_setup_backend_fd",
    "ei_get_fd",
    "ei_dispatch",
    "ei_get_event",
    "ei_seat_bind_capabilities",
    "ei_device_pointer_motion_absolute",
)

LIBEI_REGION_SYMBOLS: tuple[str, ...] = (
    "ei_device_get_region",
    "ei_region_get_x",
    "ei_region_get_y",
    "ei_region_get_width",
    "ei_region_get_height",
    "ei_region_get_physical_scale",
    "ei_region_get_mapping_id",
)

_DBUS_ERROR_RE = re.compile(r"^[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)+$")
_SESSION_HANDLE_RE = re.compile(r"^/org/freedesktop/portal/desktop/session/[A-Za-z0-9_]+/[A-Za-z0-9_]+$")
_REQUEST_HANDLE_RE = re.compile(r"^/org/freedesktop/portal/desktop/request/[A-Za-z0-9_]+/[A-Za-z0-9_]+$")

_FORBIDDEN_RECEIPT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("unix_dbus_addr", re.compile(r"unix:(?:path|abstract)=")),
    ("dbus_unique_name", re.compile(r":1\.\d+")),
    ("portal_session_path", re.compile(r"/org/freedesktop/portal/desktop/session/")),
    ("portal_request_path", re.compile(r"/org/freedesktop/portal/desktop/request/")),
    ("tmp_home_path", re.compile(r"/tmp/footwork-portal\.")),
    ("user_home_path", re.compile(r"/home/[A-Za-z0-9._-]+/")),
)


def decode_bitmask(mask: int | None, table: Sequence[tuple[int, str]]) -> list[str]:
    if not isinstance(mask, int) or isinstance(mask, bool) or mask < 0:
        return []
    return [label for bit, label in table if (mask & bit) != 0]


def decode_device_types(mask: int | None) -> list[str]:
    return decode_bitmask(mask, ((1, "keyboard"), (2, "pointer"), (4, "touchscreen")))


def decode_source_types(mask: int | None) -> list[str]:
    return decode_bitmask(mask, ((1, "monitor"), (2, "window"), (4, "virtual")))


def decode_cursor_modes(mask: int | None) -> list[str]:
    return decode_bitmask(mask, ((1, "hidden"), (2, "embedded"), (4, "metadata")))


def parse_introspection_xml(
    xml_text: str,
    *,
    rd_iface: str = RD_IFACE,
    sc_iface: str = SC_IFACE,
) -> dict[str, Any]:
    """Parse D-Bus introspection XML strictly for RemoteDesktop and ScreenCast interfaces."""
    empty = {
        "valid_xml": False,
        "remote_desktop_present": False,
        "remote_desktop_methods": [],
        "remote_desktop_properties": [],
        "screencast_present": False,
        "screencast_methods": [],
        "screencast_properties": [],
    }
    if not xml_text or not xml_text.strip():
        return empty
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return empty
    interfaces: dict[str, ET.Element] = {}
    for elem in root.findall("interface"):
        name = elem.attrib.get("name", "")
        if name in (rd_iface, sc_iface):
            interfaces[name] = elem

    def _members(iface: ET.Element | None, tag: str) -> list[str]:
        if iface is None:
            return []
        names = [child.attrib.get("name", "") for child in iface.findall(tag)]
        return sorted(n for n in names if n)

    rd = interfaces.get(rd_iface)
    sc = interfaces.get(sc_iface)
    return {
        "valid_xml": True,
        "remote_desktop_present": rd is not None,
        "remote_desktop_methods": _members(rd, "method"),
        "remote_desktop_properties": _members(rd, "property"),
        "screencast_present": sc is not None,
        "screencast_methods": _members(sc, "method"),
        "screencast_properties": _members(sc, "property"),
    }


def sanitize_dbus_error(exc: BaseException) -> dict[str, Any]:
    """Return a bounded, secret-free error summary from an exception."""
    dbus_name: str | None = None
    for candidate in (
        getattr(exc, "dbus_error", None),
        getattr(exc, "name", None),
        getattr(exc.__cause__, "dbus_error", None) if exc.__cause__ is not None else None,
        getattr(exc.__cause__, "name", None) if exc.__cause__ is not None else None,
    ):
        if isinstance(candidate, str) and _DBUS_ERROR_RE.match(candidate):
            dbus_name = candidate
            break
    code = getattr(exc, "code", None)
    safe_code = code if isinstance(code, str) and re.match(r"^[a-z0-9_]+$", code) else None
    summary: dict[str, Any] = {
        "type": type(exc).__name__,
        "code": safe_code,
        "dbus_error": dbus_name,
    }
    raw_rc = getattr(exc, "response_code", None)
    if isinstance(raw_rc, int) and not isinstance(raw_rc, bool):
        summary["response_code"] = raw_rc
    return summary


def extract_log_markers(text: str) -> list[str]:
    lowered = text.lower()
    return [marker for marker in ALLOWLISTED_LOG_MARKERS if marker in lowered]


def assert_receipt_sanitized(receipt: Mapping[str, Any]) -> None:
    """Fail closed if any forbidden path, token, or unique bus identifier appears in a receipt."""
    serialized = json.dumps(receipt, sort_keys=True)
    for label, pattern in _FORBIDDEN_RECEIPT_PATTERNS:
        if pattern.search(serialized):
            raise ValueError(f"unsanitized receipt matched forbidden pattern {label}")


def probe_libei_symbols() -> dict[str, Any]:
    if sys.platform != "linux":
        return {"loaded": False, "required_symbols_present": False, "region_symbols_present": False}
    try:
        lib = ctypes.CDLL("libei.so.1")
    except OSError:
        return {"loaded": False, "required_symbols_present": False, "region_symbols_present": False}
    req = [sym for sym in LIBEI_REQUIRED_SYMBOLS if hasattr(lib, sym)]
    reg = [sym for sym in LIBEI_REGION_SYMBOLS if hasattr(lib, sym)]
    return {
        "loaded": True,
        "required_symbols_present": len(req) == len(LIBEI_REQUIRED_SYMBOLS),
        "region_symbols_present": len(reg) == len(LIBEI_REGION_SYMBOLS),
        "missing_required_symbols": [sym for sym in LIBEI_REQUIRED_SYMBOLS if sym not in req],
        "missing_region_symbols": [sym for sym in LIBEI_REGION_SYMBOLS if sym not in reg],
    }


def probe_wayland_registry(env: Mapping[str, str] | None = None) -> dict[str, Any]:
    sock = linux_wayland_pointer.wayland_socket_path(dict(env) if env is not None else None)
    if sock is None:
        return {"socket_present": False, "connected": False}
    client = None
    try:
        client = linux_wayland_pointer.WaylandWireClient(sock, timeout_s=3.0)
        globs = client.globals
        return {
            "socket_present": True,
            "connected": True,
            "global_count": len(globs),
            "wl_compositor_version": globs["wl_compositor"][1] if "wl_compositor" in globs else None,
            "wl_output_present": "wl_output" in globs,
            "wl_seat_present": "wl_seat" in globs,
            "zwlr_virtual_pointer_manager_v1_present": "zwlr_virtual_pointer_manager_v1" in globs,
            "zwp_virtual_keyboard_manager_v1_present": "zwp_virtual_keyboard_manager_v1" in globs,
            "org_kde_kwin_fake_input_present": "org_kde_kwin_fake_input" in globs,
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "socket_present": True,
            "connected": False,
            "error": sanitize_dbus_error(exc),
        }
    finally:
        if client is not None:
            client.close()


def _unwrap_variant(val: Any) -> Any:
    if isinstance(val, tuple) and len(val) == 2 and isinstance(val[0], str):
        return val[1]
    return val


def probe_portal_dbus() -> dict[str, Any]:
    """Independently inspect session D-Bus portal names, introspection XML, and properties."""
    if not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
        return {"dbus_connected": False, "reason": "dbus_session_bus_address_unset"}
    try:
        from jeepney import DBusAddress, new_method_call
        from jeepney.bus_messages import message_bus
        from jeepney.io.blocking import open_dbus_connection
    except ImportError as exc:
        return {"dbus_connected": False, "error": sanitize_dbus_error(exc)}

    out: dict[str, Any] = {
        "dbus_connected": False,
        "well_known_names": [],
        "introspection": parse_introspection_xml(""),
        "remote_desktop": {},
        "screencast": {},
    }
    try:
        with open_dbus_connection(bus="SESSION") as conn:
            out["dbus_connected"] = True
            names_reply = conn.send_and_get_reply(message_bus.ListNames(), timeout=2.0)
            all_names = set(names_reply.body[0] if names_reply.body else ())
            out["well_known_names"] = [name for name in ALLOWLISTED_BUS_NAMES if name in all_names]

            intro_addr = DBusAddress(PORTAL_PATH, bus_name=PORTAL_BUS, interface=INTROSPECT_IFACE)
            try:
                intro_reply = conn.send_and_get_reply(new_method_call(intro_addr, "Introspect"), timeout=3.0)
                xml_text = str(intro_reply.body[0]) if intro_reply.body else ""
                out["introspection"] = parse_introspection_xml(xml_text)
            except Exception as exc:  # noqa: BLE001
                out["introspection_error"] = sanitize_dbus_error(exc)

            props_addr = DBusAddress(PORTAL_PATH, bus_name=PORTAL_BUS, interface=PROPS_IFACE)
            if out["introspection"]["remote_desktop_present"]:
                try:
                    rd_reply = conn.send_and_get_reply(
                        new_method_call(props_addr, "GetAll", "s", (RD_IFACE,)), timeout=3.0
                    )
                    raw_props = rd_reply.body[0] if rd_reply.body else {}
                    props = {str(k): _unwrap_variant(v) for k, v in raw_props.items()}
                    dev_mask = props.get("AvailableDeviceTypes")
                    version = props.get("version")
                    out["remote_desktop"] = {
                        "version": int(version) if isinstance(version, int) and not isinstance(version, bool) else None,
                        "available_device_types_mask": (
                            int(dev_mask) if isinstance(dev_mask, int) and not isinstance(dev_mask, bool) else None
                        ),
                        "available_device_types": decode_device_types(dev_mask),
                        "pointer_supported": isinstance(dev_mask, int) and (dev_mask & 2) != 0,
                        "keyboard_supported": isinstance(dev_mask, int) and (dev_mask & 1) != 0,
                        "connect_to_eis_method_present": (
                            "ConnectToEIS" in out["introspection"]["remote_desktop_methods"]
                        ),
                        "notify_pointer_absolute_method_present": (
                            "NotifyPointerMotionAbsolute" in out["introspection"]["remote_desktop_methods"]
                        ),
                    }
                except Exception as exc:  # noqa: BLE001
                    out["remote_desktop"] = {"error": sanitize_dbus_error(exc)}

            if out["introspection"]["screencast_present"]:
                try:
                    sc_reply = conn.send_and_get_reply(
                        new_method_call(props_addr, "GetAll", "s", (SC_IFACE,)), timeout=3.0
                    )
                    raw_props = sc_reply.body[0] if sc_reply.body else {}
                    props = {str(k): _unwrap_variant(v) for k, v in raw_props.items()}
                    src_mask = props.get("AvailableSourceTypes")
                    cur_mask = props.get("AvailableCursorModes")
                    version = props.get("version")
                    out["screencast"] = {
                        "version": int(version) if isinstance(version, int) and not isinstance(version, bool) else None,
                        "available_source_types_mask": (
                            int(src_mask) if isinstance(src_mask, int) and not isinstance(src_mask, bool) else None
                        ),
                        "available_source_types": decode_source_types(src_mask),
                        "available_cursor_modes_mask": (
                            int(cur_mask) if isinstance(cur_mask, int) and not isinstance(cur_mask, bool) else None
                        ),
                        "available_cursor_modes": decode_cursor_modes(cur_mask),
                    }
                except Exception as exc:  # noqa: BLE001
                    out["screencast"] = {"error": sanitize_dbus_error(exc)}

            # Inspect active desktop portal backend implementation interfaces directly (e.g. GNOME/KDE)
            # to distinguish frontend XML advertisements from actual backend implementation support.
            backend_impls: dict[str, Any] = {}
            for impl_bus in (
                "org.freedesktop.impl.portal.desktop.gnome",
                "org.freedesktop.impl.portal.desktop.kde",
            ):
                if impl_bus not in all_names:
                    continue
                impl_entry: dict[str, Any] = {}
                try:
                    impl_intro = DBusAddress(PORTAL_PATH, bus_name=impl_bus, interface=INTROSPECT_IFACE)
                    impl_reply = conn.send_and_get_reply(new_method_call(impl_intro, "Introspect"), timeout=2.0)
                    parsed_impl = parse_introspection_xml(
                        str(impl_reply.body[0]) if impl_reply.body else "",
                        rd_iface=IMPL_RD_IFACE,
                        sc_iface=IMPL_SC_IFACE,
                    )
                    impl_entry["introspection"] = parsed_impl
                    impl_entry["connect_to_eis_method_present"] = (
                        "ConnectToEIS" in parsed_impl["remote_desktop_methods"]
                    )
                except Exception as exc:  # noqa: BLE001
                    impl_entry["introspection_error"] = sanitize_dbus_error(exc)
                try:
                    impl_props = DBusAddress(PORTAL_PATH, bus_name=impl_bus, interface=PROPS_IFACE)
                    rd_p = conn.send_and_get_reply(
                        new_method_call(impl_props, "GetAll", "s", (IMPL_RD_IFACE,)), timeout=2.0
                    )
                    props = {str(k): _unwrap_variant(v) for k, v in (rd_p.body[0] if rd_p.body else {}).items()}
                    ver = props.get("version")
                    mask = props.get("AvailableDeviceTypes")
                    impl_entry["remote_desktop_version"] = (
                        int(ver) if isinstance(ver, int) and not isinstance(ver, bool) else None
                    )
                    impl_entry["available_device_types_mask"] = (
                        int(mask) if isinstance(mask, int) and not isinstance(mask, bool) else None
                    )
                except Exception as exc:  # noqa: BLE001
                    impl_entry["props_error"] = sanitize_dbus_error(exc)
                backend_impls[impl_bus] = impl_entry
            if backend_impls:
                out["backend_impls"] = backend_impls
    except Exception as exc:  # noqa: BLE001
        out["error"] = sanitize_dbus_error(exc)
    return out


def _independent_portal_call(
    conn: Any,
    method: str,
    signature: str,
    body: tuple[Any, ...],
    token: str,
    *,
    interface: str = RD_IFACE,
    timeout_s: float = 5.0,
    cancel_after_s: float | None = None,
) -> dict[str, Any]:
    """Independent D-Bus request call that buffers early signals arriving before method_return.

    Unlike ``conn.send_and_get_reply``, this reads every incoming message in a single loop
    so a fast ``Request.Response`` signal emitted before the method reply is never dropped.
    """
    from jeepney import DBusAddress, MatchRule, MessageType, new_method_call
    from jeepney.bus_messages import message_bus

    sender = conn.unique_name.lstrip(":").replace(".", "_")
    expected_req_path = f"/org/freedesktop/portal/desktop/request/{sender}/{token}"
    rule = MatchRule(type="signal", interface=REQ_IFACE, member="Response", path=expected_req_path)
    conn.send_and_get_reply(message_bus.AddMatch(rule), timeout=2.0)

    t0 = time.monotonic()
    actual_req_path = expected_req_path
    method_replied = False
    early_response_before_reply = False
    response_code: int | None = None
    response_results: dict[str, Any] | None = None
    method_error: dict[str, Any] | None = None
    request_close_attempted = False
    request_close_replied_ok = False
    request_close_error: dict[str, Any] | None = None
    cancel_sent_at: float | None = None

    try:
        addr = DBusAddress(PORTAL_PATH, bus_name=PORTAL_BUS, interface=interface)
        call_msg = new_method_call(addr, method, signature, body)
        serial = next(conn.outgoing_serial)
        conn.send(call_msg, serial=serial)
        deadline = t0 + timeout_s
        cancel_at = (t0 + cancel_after_s) if cancel_after_s is not None else None
        close_serial: int | None = None

        while time.monotonic() < deadline:
            now = time.monotonic()
            if (
                cancel_at is not None
                and not request_close_attempted
                and method_replied
                and now >= cancel_at
            ):
                request_close_attempted = True
                cancel_sent_at = time.monotonic()
                close_addr = DBusAddress(actual_req_path, bus_name=PORTAL_BUS, interface=REQ_IFACE)
                close_serial = next(conn.outgoing_serial)
                conn.send(new_method_call(close_addr, "Close"), serial=close_serial)

            next_wait = deadline - now
            if cancel_at is not None and not request_close_attempted and method_replied:
                next_wait = min(next_wait, max(0.01, cancel_at - now))
            slice_s = min(0.1, max(0.01, next_wait))
            try:
                msg = conn.receive(timeout=slice_s)
            except TimeoutError:
                continue

            mtype = msg.header.message_type
            reply_serial = msg.header.fields.get(5)
            if reply_serial == serial and mtype == MessageType.method_return:
                method_replied = True
                if msg.body and isinstance(msg.body[0], str):
                    actual_req_path = msg.body[0]
                if response_code is not None:
                    break
                continue
            if reply_serial == serial and mtype == MessageType.error:
                method_replied = True
                err_name = str(msg.header.fields.get(4) or "")
                method_error = {
                    "dbus_error": err_name if _DBUS_ERROR_RE.match(err_name) else None,
                }
                break
            if close_serial is not None and reply_serial == close_serial:
                if mtype == MessageType.method_return:
                    request_close_replied_ok = True
                    break
                if mtype == MessageType.error:
                    err_name = str(msg.header.fields.get(4) or "")
                    request_close_error = {
                        "dbus_error": err_name if _DBUS_ERROR_RE.match(err_name) else None,
                    }
                    break
            if (
                mtype == MessageType.signal
                and msg.header.fields.get(2) == REQ_IFACE
                and msg.header.fields.get(3) == "Response"
                and msg.header.fields.get(1) in (expected_req_path, actual_req_path)
            ):
                if not method_replied:
                    early_response_before_reply = True
                response_code = int(msg.body[0])
                raw_res = msg.body[1] if len(msg.body) > 1 and isinstance(msg.body[1], dict) else {}
                response_results = {str(k): _unwrap_variant(v) for k, v in raw_res.items()}
                if method_replied:
                    break
    finally:
        with contextlib.suppress(Exception):
            conn.send_and_get_reply(message_bus.RemoveMatch(rule), timeout=1.0)

    elapsed_ms = round((time.monotonic() - t0) * 1000.0, 2)
    return {
        "method": method,
        "interface": interface,
        "elapsed_ms": elapsed_ms,
        "method_replied": method_replied,
        "request_path_matched_expected": actual_req_path == expected_req_path,
        "request_path_valid_shape": bool(_REQUEST_HANDLE_RE.match(actual_req_path)),
        "early_response_before_reply": early_response_before_reply,
        "method_error": method_error,
        "response_code": response_code,
        "result_keys": sorted(response_results.keys()) if response_results is not None else [],
        "restore_token_present": bool(response_results and "restore_token" in response_results),
        "request_close_attempted": request_close_attempted,
        "request_close_replied_ok": request_close_replied_ok,
        "request_close_error": request_close_error,
        "cancel_dispatch_ms": (
            round((cancel_sent_at - t0) * 1000.0, 2) if cancel_sent_at is not None else None
        ),
        "_raw_results": response_results or {},
    }


def exercise_independent_pregrant_lifecycle(
    *,
    cancel_delay_s: float = 0.35,
    timeout_s: float = 4.0,
    select_screencast: bool = True,
    persist_mode: int = 2,
    stop_before_start: bool = False,
) -> dict[str, Any]:
    """Exercise CreateSession -> SelectDevices -> Start+Request.Close -> Session.Close directly."""
    from jeepney import DBusAddress, new_method_call
    from jeepney.io.blocking import open_dbus_connection

    out: dict[str, Any] = {
        "select_screencast": select_screencast,
        "persist_mode": persist_mode,
        "create_session": None,
        "select_devices": None,
        "select_sources": None,
        "start_and_cancel": None,
        "session_close_ok": False,
        "post_close_refused": False,
    }
    session_handle: str | None = None
    with open_dbus_connection(bus="SESSION", enable_fds=True) as conn:
        try:
            tok = f"fwi_{uuid.uuid4().hex[:10]}"
            stok = f"fwis_{uuid.uuid4().hex[:10]}"
            cs = _independent_portal_call(
                conn,
                "CreateSession",
                "a{sv}",
                ({"handle_token": ("s", tok), "session_handle_token": ("s", stok)},),
                tok,
                timeout_s=timeout_s,
            )
            raw_cs = cs.pop("_raw_results")
            handle = raw_cs.get("session_handle")
            cs["session_handle_valid_shape"] = bool(
                isinstance(handle, str) and _SESSION_HANDLE_RE.match(handle)
            )
            out["create_session"] = cs
            if cs["response_code"] != 0 or not isinstance(handle, str) or not handle:
                return out
            session_handle = handle

            sd_tok = f"fwi_{uuid.uuid4().hex[:10]}"
            sd_opts: dict[str, tuple[str, Any]] = {
                "handle_token": ("s", sd_tok),
                "types": ("u", 3),
                "persist_mode": ("u", persist_mode),
            }
            sd = _independent_portal_call(
                conn,
                "SelectDevices",
                "oa{sv}",
                (session_handle, sd_opts),
                sd_tok,
                timeout_s=timeout_s,
            )
            sd.pop("_raw_results")
            out["select_devices"] = sd
            if sd["response_code"] != 0:
                return out

            if select_screencast:
                sc_tok = f"fwi_{uuid.uuid4().hex[:10]}"
                sc_opts: dict[str, tuple[str, Any]] = {
                    "handle_token": ("s", sc_tok),
                    "types": ("u", 1),
                    "multiple": ("b", True),
                }
                ss = _independent_portal_call(
                    conn,
                    "SelectSources",
                    "oa{sv}",
                    (session_handle, sc_opts),
                    sc_tok,
                    interface=SC_IFACE,
                    timeout_s=timeout_s,
                )
                ss.pop("_raw_results")
                out["select_sources"] = ss

            if stop_before_start:
                out["start_and_cancel"] = {"stopped_before_start": True}
            else:
                st_tok = f"fwi_{uuid.uuid4().hex[:10]}"
                st = _independent_portal_call(
                    conn,
                    "Start",
                    "osa{sv}",
                    (session_handle, "", {"handle_token": ("s", st_tok)}),
                    st_tok,
                    timeout_s=timeout_s,
                    cancel_after_s=cancel_delay_s,
                )
                st.pop("_raw_results")
                out["start_and_cancel"] = st
        finally:
            if session_handle is not None:
                sess_addr = DBusAddress(session_handle, bus_name=PORTAL_BUS, interface=SESSION_IFACE)
                try:
                    conn.send_and_get_reply(new_method_call(sess_addr, "Close"), timeout=2.0)
                    out["session_close_ok"] = True
                except Exception as exc:  # noqa: BLE001
                    out["session_close_error"] = sanitize_dbus_error(exc)
                # Verify closed session refuses a subsequent RemoteDesktop.SelectDevices call.
                try:
                    rd_addr = DBusAddress(PORTAL_PATH, bus_name=PORTAL_BUS, interface=RD_IFACE)
                    post_tok = f"fwpost_{uuid.uuid4().hex[:8]}"
                    conn.send_and_get_reply(
                        new_method_call(
                            rd_addr,
                            "SelectDevices",
                            "oa{sv}",
                            (session_handle, {"handle_token": ("s", post_tok), "types": ("u", 2)}),
                        ),
                        timeout=1.5,
                    )
                    out["post_close_refused"] = False
                except Exception as exc:  # noqa: BLE001
                    out["post_close_refused"] = True
                    out["post_close_error"] = sanitize_dbus_error(exc)
    return out


def exercise_production_pregrant_lifecycle(
    *,
    cancel_delay_s: float = 0.35,
    timeout_s: float = 4.0,
    select_screencast_sources: bool = True,
    stop_before_start: bool = False,
) -> dict[str, Any]:
    """Exercise Footwork's unmodified ``JeepneyRemoteDesktopClient`` through pre-grant cancellation."""
    out: dict[str, Any] = {
        "select_screencast_sources": select_screencast_sources,
        "stop_before_start": stop_before_start,
        "empty_env_refused_code": None,
        "explicit_env_connect_ok": None,
        "pre_cancelled_create_refused": False,
        "create_session_ok": False,
        "session_handle_valid_shape": False,
        "is_session_closed_while_open": None,
        "select_devices_ok": False,
        "start_cancelled_by_client": False,
        "start_exception_is_backend_error": False,
        "start_exception_is_grant_revoked": False,
        "start_outcome": "not_run",
        "start_elapsed_ms": None,
        "restore_token_received": False,
        "session_closed": False,
        "is_session_closed_after_close": None,
        "errors": {},
    }

    # Explicit env negative control: empty env must refuse even when ambient DBUS_SESSION_BUS_ADDRESS is set.
    try:
        empty_client = linux_portal_pointer.JeepneyRemoteDesktopClient(
            timeout_s=timeout_s,
            select_screencast_sources=select_screencast_sources,
            env={},
        )
        with contextlib.suppress(Exception):
            empty_client.close()
        out["errors"]["empty_env"] = {"type": "UnexpectedSuccess", "code": None, "dbus_error": None}
    except linux_portal_pointer.PortalRemoteDesktopUnavailable as exc:
        out["empty_env_refused_code"] = exc.code
    except TypeError:
        # Backwards compatibility with test doubles lacking an env parameter.
        out["empty_env_refused_code"] = "unsupported_in_double"
    except Exception as exc:  # noqa: BLE001
        out["errors"]["empty_env"] = sanitize_dbus_error(exc)

    # Explicit env positive control + pre-cancelled CreateSession refusal.
    pre_cancel = threading.Event()
    pre_cancel.set()
    pre_client = None
    explicit_bus = os.environ.get("DBUS_SESSION_BUS_ADDRESS")
    try:
        try:
            pre_client = linux_portal_pointer.JeepneyRemoteDesktopClient(
                timeout_s=timeout_s,
                cancel_event=pre_cancel,
                select_screencast_sources=select_screencast_sources,
                env={"DBUS_SESSION_BUS_ADDRESS": explicit_bus} if explicit_bus else None,
            )
            if explicit_bus:
                out["explicit_env_connect_ok"] = True
        except TypeError:
            pre_client = linux_portal_pointer.JeepneyRemoteDesktopClient(
                timeout_s=timeout_s,
                cancel_event=pre_cancel,
                select_screencast_sources=select_screencast_sources,
            )
        try:
            pre_client.create_session()
            out["errors"]["pre_cancel"] = {"type": "UnexpectedSuccess", "code": None, "dbus_error": None}
        except linux_portal_pointer.PortalRequestCancelled as exc:
            out["pre_cancelled_create_refused"] = exc.code == "portal_cancelled"
    except Exception as exc:  # noqa: BLE001
        if explicit_bus and out["explicit_env_connect_ok"] is None:
            out["explicit_env_connect_ok"] = False
        out["errors"]["pre_cancel"] = sanitize_dbus_error(exc)
    finally:
        if pre_client is not None:
            with contextlib.suppress(Exception):
                close_fn = getattr(pre_client, "close", None)
                if callable(close_fn):
                    close_fn()
                else:
                    pre_client._conn.close()

    cancel_ev = threading.Event()
    client = None
    session_handle: str | None = None
    timer: threading.Timer | None = None
    try:
        client = linux_portal_pointer.JeepneyRemoteDesktopClient(
            timeout_s=timeout_s,
            cancel_event=cancel_ev,
            select_screencast_sources=select_screencast_sources,
        )
        t_cs = time.monotonic()
        try:
            session_handle = client.create_session()
            out["create_session_ok"] = True
            out["create_session_ms"] = round((time.monotonic() - t_cs) * 1000.0, 2)
            out["session_handle_valid_shape"] = bool(_SESSION_HANDLE_RE.match(session_handle))
            is_closed_fn = getattr(client, "is_session_closed", None)
            if callable(is_closed_fn):
                out["is_session_closed_while_open"] = bool(is_closed_fn(session_handle))
        except Exception as exc:  # noqa: BLE001
            out["create_session_ms"] = round((time.monotonic() - t_cs) * 1000.0, 2)
            out["errors"]["create_session"] = sanitize_dbus_error(exc)
            return out

        t_sd = time.monotonic()
        try:
            client.select_devices(session_handle)
            out["select_devices_ok"] = True
            out["select_devices_ms"] = round((time.monotonic() - t_sd) * 1000.0, 2)
        except Exception as exc:  # noqa: BLE001
            out["select_devices_ms"] = round((time.monotonic() - t_sd) * 1000.0, 2)
            out["errors"]["select_devices"] = sanitize_dbus_error(exc)
            return out

        if stop_before_start:
            out["start_outcome"] = "stopped_before_start"
            return out

        timer = threading.Timer(cancel_delay_s, cancel_ev.set)
        timer.daemon = True
        t_st = time.monotonic()
        timer.start()
        try:
            info = client.start(session_handle)
            out["start_elapsed_ms"] = round((time.monotonic() - t_st) * 1000.0, 2)
            out["start_outcome"] = "unexpected_grant"
            out["restore_token_received"] = info.restore_token is not None
        except linux_portal_pointer.PortalRequestCancelled as exc:
            out["start_elapsed_ms"] = round((time.monotonic() - t_st) * 1000.0, 2)
            if exc.code == "portal_cancelled" and cancel_ev.is_set():
                out["start_cancelled_by_client"] = True
                out["start_outcome"] = "cancelled_by_client"
            else:
                out["start_outcome"] = exc.code or "portal_cancelled_other"
                out["errors"]["start"] = sanitize_dbus_error(exc)
        except Exception as exc:  # noqa: BLE001
            out["start_elapsed_ms"] = round((time.monotonic() - t_st) * 1000.0, 2)
            out["start_outcome"] = getattr(exc, "code", None) or type(exc).__name__
            out["start_exception_is_backend_error"] = isinstance(exc, linux_portal_pointer.PortalBackendError)
            out["start_exception_is_grant_revoked"] = isinstance(exc, linux_portal_pointer.PortalGrantRevoked)
            out["errors"]["start"] = sanitize_dbus_error(exc)
    except Exception as exc:  # noqa: BLE001
        out["errors"]["client_init"] = sanitize_dbus_error(exc)
    finally:
        if timer is not None:
            timer.cancel()
        if client is not None:
            if session_handle is not None:
                with contextlib.suppress(Exception):
                    client.close_session(session_handle)
                    out["session_closed"] = True
                is_closed_fn = getattr(client, "is_session_closed", None)
                if callable(is_closed_fn):
                    with contextlib.suppress(Exception):
                        out["is_session_closed_after_close"] = bool(is_closed_fn(session_handle))
            else:
                with contextlib.suppress(Exception):
                    close_fn = getattr(client, "close", None)
                    if callable(close_fn):
                        close_fn()
                    else:
                        client._conn.close()
    return out


def classify_verdict(
    *,
    compositor_started: bool,
    dbus_probe: Mapping[str, Any],
    dev_qualify_surface: Mapping[str, Any] | None,
    prod_default: Mapping[str, Any] | None,
    indep_default: Mapping[str, Any] | None,
) -> str:
    """Classify the portal stack verdict without promoting missing prerequisites to a pass."""
    if not compositor_started:
        return "blocked_prerequisite"
    intro = dbus_probe.get("introspection") or {}
    rd = dbus_probe.get("remote_desktop") or {}
    if not intro.get("remote_desktop_present") or not rd.get("pointer_supported"):
        return "blocked_prerequisite"
    qual_ready = bool(dev_qualify_surface and dev_qualify_surface.get("status") == "ready")
    if not qual_ready:
        return "production_integration_gap"
    if prod_default is None:
        return "discovered_readonly"
    prod_ok = bool(
        prod_default.get("pre_cancelled_create_refused")
        and prod_default.get("create_session_ok")
        and prod_default.get("select_devices_ok")
        and prod_default.get("start_cancelled_by_client")
        and prod_default.get("session_closed")
        and not prod_default.get("restore_token_received")
    )
    if prod_ok:
        return "passed_pregrant"
    indep_cs_ok = bool(indep_default and (indep_default.get("create_session") or {}).get("response_code") == 0)
    indep_sd_ok = bool(indep_default and (indep_default.get("select_devices") or {}).get("response_code") == 0)
    indep_cancel_ok = bool(
        indep_default and (indep_default.get("start_and_cancel") or {}).get("request_close_replied_ok")
    )
    if indep_cs_ok and (
        not prod_default.get("create_session_ok")
        or (indep_sd_ok and not prod_default.get("select_devices_ok"))
        or (indep_cancel_ok and not prod_default.get("start_cancelled_by_client"))
    ):
        return "production_integration_gap"
    return "blocked_prerequisite"


def _capability_free_executable(binary: str, work: Path) -> tuple[str, bool]:
    """Return a byte-identical user copy without file capabilities if ``security.capability`` is set."""
    src = Path(binary)
    listxattr = getattr(os, "listxattr", None)
    if not callable(listxattr):
        return binary, False
    try:
        xattrs = listxattr(src)
    except OSError:
        return binary, False
    if "security.capability" not in xattrs:
        return binary, False
    bin_dir = work / "bin"
    bin_dir.mkdir(mode=0o700, exist_ok=True)
    dest = bin_dir / src.name
    data = src.read_bytes()
    dest.write_bytes(data)
    dest.chmod(0o700)
    if dest.read_bytes() != data or "security.capability" in listxattr(dest):
        raise ValueError(f"ordinary copy of {src.name} failed byte-equality or capability-free verification")
    return str(dest), True


def _find_libexec(*candidates: str) -> str | None:
    search_dirs = [
        Path("/usr/libexec"),
        Path("/usr/lib/xdg-desktop-portal"),
        Path("/usr/lib/aarch64-linux-gnu/libexec"),
        Path("/usr/lib/x86_64-linux-gnu/libexec"),
        Path("/usr/lib/arm64-linux-gnu/libexec"),
        Path("/usr/bin"),
    ]
    for name in candidates:
        found = shutil.which(name)
        if found:
            return found
        for base in search_dirs:
            path = base / name
            if path.is_file() and os.access(path, os.X_OK):
                return str(path)
    return None


def _dpkg_versions(packages: Sequence[str]) -> list[str]:
    out: list[str] = []
    for pkg in packages:
        proc = subprocess.run(
            ["dpkg-query", "-W", "-f=${Package} ${Version}\n", pkg],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            out.append(proc.stdout.strip())
    return out


def _python_runtime_versions() -> dict[str, str | None]:
    versions: dict[str, str | None] = {"python": platform.python_version()}
    for pkg in ("jeepney", "psutil", "wcwidth", "orjson"):
        try:
            versions[pkg] = importlib.metadata.version(pkg)
        except importlib.metadata.PackageNotFoundError:
            versions[pkg] = None
    return versions


def _probe_active_session(
    *,
    test_request_cancel: bool,
    cancel_delay_s: float,
    timeout_s: float,
    probe_no_screencast: bool = False,
    stop_before_start: bool = False,
) -> dict[str, Any]:
    wayland = probe_wayland_registry()
    dbus_probe = probe_portal_dbus()
    libei = probe_libei_symbols()
    prod_probe_default = linux_portal_pointer.probe_portal_remote_desktop()
    explicit_bus = os.environ.get("DBUS_SESSION_BUS_ADDRESS")
    prod_probe_explicit = (
        linux_portal_pointer.probe_portal_remote_desktop(env={"DBUS_SESSION_BUS_ADDRESS": explicit_bus})
        if explicit_bus
        else None
    )
    prod_probe_empty = linux_portal_pointer.probe_portal_remote_desktop(env={})
    prod_available = linux_portal_pointer.portal_remote_desktop_available()
    dev_qual = linux_dev_qualify.run_linux_dev_qualification(surfaces=("portal",), execute_live=False)
    empty_env_host = linux_dev_qualify.probe_linux_host(env={})
    portal_surface = dev_qual["surfaces"][0] if dev_qual.get("surfaces") else {}
    dev_host = dev_qual.get("host") or {}

    result: dict[str, Any] = {
        "wayland": wayland,
        "dbus_portal": dbus_probe,
        "libei": libei,
        "production_portal_available": prod_available,
        "production_portal_probe": {
            "default": prod_probe_default,
            "explicit_env_matches_default": (
                prod_probe_explicit == prod_probe_default if prod_probe_explicit is not None else None
            ),
            "empty_env_available": bool(prod_probe_empty.get("available")),
            "empty_env_dbus_configured": bool(prod_probe_empty.get("dbus_session_configured")),
        },
        "linux_dev_qualify_portal": {
            "overall": dev_qual.get("overall"),
            "host_status": dev_host.get("host_status"),
            "portal_remote_desktop_available": dev_host.get("portal_remote_desktop_available"),
            "portal_pointer_supported": dev_host.get("portal_pointer_supported"),
            "portal_backend_eis_supported": dev_host.get("portal_backend_eis_supported"),
            "portal_backend_eis_status": dev_host.get("portal_backend_eis_status"),
            "libei_available": dev_host.get("libei_available"),
            "status": portal_surface.get("status"),
            "missing": portal_surface.get("missing", []),
            "evidence": portal_surface.get("evidence", {}),
            "empty_env_host_portal_available": bool(empty_env_host.get("portal_remote_desktop_available")),
        },
        "pregrant_production_default": None,
        "pregrant_production_no_screencast": None,
        "pregrant_independent_default": None,
        "pregrant_independent_no_screencast": None,
    }

    if test_request_cancel and dbus_probe.get("introspection", {}).get("remote_desktop_present"):
        prod_def = exercise_production_pregrant_lifecycle(
            cancel_delay_s=cancel_delay_s,
            timeout_s=timeout_s,
            select_screencast_sources=True,
            stop_before_start=stop_before_start,
        )
        result["pregrant_production_default"] = prod_def

        indep_def = exercise_independent_pregrant_lifecycle(
            cancel_delay_s=cancel_delay_s,
            timeout_s=timeout_s,
            select_screencast=True,
            persist_mode=2,
            stop_before_start=stop_before_start,
        )
        result["pregrant_independent_default"] = indep_def

        if probe_no_screencast and not stop_before_start and not prod_def.get("start_cancelled_by_client"):
            result["pregrant_production_no_screencast"] = exercise_production_pregrant_lifecycle(
                cancel_delay_s=cancel_delay_s,
                timeout_s=timeout_s,
                select_screencast_sources=False,
            )
            result["pregrant_independent_no_screencast"] = exercise_independent_pregrant_lifecycle(
                cancel_delay_s=cancel_delay_s,
                timeout_s=timeout_s,
                select_screencast=False,
                persist_mode=0,
            )

    return result


def run_container_stack(
    stack: str,
    revision: str,
    *,
    cancel_delay_s: float = 0.35,
    timeout_s: float = 4.0,
    start_pipewire: bool = False,
    stop_before_start: bool = False,
) -> dict[str, Any]:
    """Run one real software-rendered compositor + xdg-desktop-portal stack inside an offline container."""
    if stack not in ("gnome", "kde"):
        raise ValueError(f"unsupported stack {stack!r}")
    runtime_str = os.environ.get("XDG_RUNTIME_DIR", "")
    runtime = Path(runtime_str) if runtime_str else None
    if (
        not Path("/.dockerenv").is_file()
        or os.getuid() == 0
        or runtime is None
        or not runtime.is_dir()
        or runtime.stat().st_uid != os.getuid()
        or (runtime.stat().st_mode & 0o077) != 0
        or any(os.environ.get(key) for key in ("DISPLAY", "WAYLAND_DISPLAY"))
        or not os.environ.get("DBUS_SESSION_BUS_ADDRESS")
        or len(Path("/proc/net/route").read_text(encoding="utf-8").splitlines()) != 1
        or Path("/dev/dri").exists()
    ):
        raise ValueError(
            "requires a dedicated non-root, offline Docker guest with private XDG_RUNTIME_DIR, "
            "fresh DBUS_SESSION_BUS_ADDRESS, and no inherited display or /dev/dri"
        )

    desktop_name = "GNOME" if stack == "gnome" else "KDE"
    backend_id = "gnome" if stack == "gnome" else "kde"
    work = runtime / f"portal-{stack}"
    work.mkdir(mode=0o700, exist_ok=True)
    config_home = work / "config"
    portal_conf_dir = config_home / "xdg-desktop-portal"
    portal_conf_dir.mkdir(parents=True, mode=0o700, exist_ok=True)
    (portal_conf_dir / "portals.conf").write_text(
        f"[preferred]\n"
        f"default={backend_id}\n"
        f"org.freedesktop.impl.portal.RemoteDesktop={backend_id}\n"
        f"org.freedesktop.impl.portal.ScreenCast={backend_id}\n",
        encoding="utf-8",
    )

    pkg_list = (
        ["mutter", "xdg-desktop-portal", "xdg-desktop-portal-gnome", "libei1", "dbus-daemon"]
        if stack == "gnome"
        else ["kwin-wayland", "xdg-desktop-portal", "xdg-desktop-portal-kde", "libei1", "dbus-daemon"]
    )
    if start_pipewire:
        pkg_list = [*pkg_list, "pipewire", "wireplumber"]
    effective_stop_before_start = bool(stop_before_start or (stack == "kde" and start_pipewire))
    receipt: dict[str, Any] = {
        "schema_version": 1,
        "scope": "portable_linux_portal_pregrant",
        "stack": stack,
        "revision": revision,
        "os": platform.freedesktop_os_release().get("PRETTY_NAME", ""),
        "architecture": platform.machine(),
        "kernel": platform.release(),
        "packages": _dpkg_versions(pkg_list),
        "runtime_versions": _python_runtime_versions(),
        "stop_before_start": effective_stop_before_start,
        "isolation": {
            "docker_guest": True,
            "non_root": True,
            "offline_routes_only": True,
            "drm_device_present": False,
        },
        "safety_invariants": {
            "consent_automated": False,
            "pointer_events_posted": 0,
            "keyboard_events_posted": 0,
            "recording_started": False,
            "restore_tokens_exported": 0,
        },
        "compositor": {"started": False},
        "portal_daemons": {},
        "verdict": "blocked_prerequisite",
    }

    base_env = {
        **os.environ,
        "XDG_CONFIG_HOME": str(config_home),
        "XDG_SESSION_TYPE": "wayland",
        "XDG_CURRENT_DESKTOP": desktop_name,
        "LIBGL_ALWAYS_SOFTWARE": "1",
        "GALLIUM_DRIVER": "llvmpipe",
        "NO_AT_BRIDGE": "1",
    }
    if stack == "kde":
        base_env["KWIN_COMPOSE"] = "Q"

    with ExitStack() as exit_stack:
        logs: dict[str, Path] = {}

        def start_proc(label: str, cmd: Sequence[str], *, extra_env: Mapping[str, str] | None = None) -> subprocess.Popen[bytes]:
            log_path = work / f"{label}.log"
            logs[label] = log_path
            stream = exit_stack.enter_context(log_path.open("wb"))
            proc = subprocess.Popen(
                list(cmd),
                stdout=stream,
                stderr=stream,
                env={**base_env, **(extra_env or {})},
            )

            def stop() -> None:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=3)

            exit_stack.callback(stop)
            return proc

        pipewire_proc = None
        if start_pipewire:
            pw_bin = _find_libexec("pipewire")
            if pw_bin:
                pipewire_proc = start_proc("pipewire", [pw_bin])
                pw_deadline = time.monotonic() + 5.0
                while time.monotonic() < pw_deadline and pipewire_proc.poll() is None:
                    if (runtime / "pipewire-0").is_socket():
                        break
                    time.sleep(0.1)

        existing_sockets = set(runtime.glob("wayland-*"))
        copied_without_caps = False
        if stack == "gnome":
            comp_bin = _find_libexec("mutter")
            if not comp_bin:
                receipt["compositor"] = {"started": False, "blocker": "mutter_binary_missing"}
                assert_receipt_sanitized(receipt)
                return receipt
            comp_bin, copied_without_caps = _capability_free_executable(comp_bin, work)
            comp_cmd = [
                comp_bin,
                "--headless",
                "--no-x11",
                "--sm-disable",
                "--virtual-monitor",
                "1440x960",
            ]
        else:
            comp_bin = _find_libexec("kwin_wayland")
            if not comp_bin:
                receipt["compositor"] = {"started": False, "blocker": "kwin_wayland_binary_missing"}
                assert_receipt_sanitized(receipt)
                return receipt
            comp_bin, copied_without_caps = _capability_free_executable(comp_bin, work)
            comp_cmd = [
                comp_bin,
                "--virtual",
                "--width",
                "1440",
                "--height",
                "960",
                "--no-lockscreen",
                "--no-global-shortcuts",
            ]

        compositor = start_proc("compositor", comp_cmd)
        deadline = time.monotonic() + 15.0
        found_sockets: list[Path] = []
        while time.monotonic() < deadline and compositor.poll() is None:
            found_sockets = sorted(
                p
                for p in runtime.glob("wayland-*")
                if p not in existing_sockets and not p.name.endswith(".lock") and p.is_socket()
            )
            if found_sockets:
                break
            time.sleep(0.1)

        if not found_sockets or compositor.poll() is not None:
            comp_log = logs["compositor"].read_text(errors="replace")
            receipt["compositor"] = {
                "started": False,
                "copied_without_capabilities": copied_without_caps,
                "exit_code": compositor.poll(),
                "blocker": "compositor_exited" if compositor.poll() is not None else "no_wayland_socket",
                "log_markers": extract_log_markers(comp_log),
            }
            assert_receipt_sanitized(receipt)
            return receipt

        wl_name = found_sockets[0].name
        os.environ["WAYLAND_DISPLAY"] = wl_name
        os.environ["XDG_CURRENT_DESKTOP"] = desktop_name
        os.environ["XDG_SESSION_TYPE"] = "wayland"
        os.environ["XDG_CONFIG_HOME"] = str(config_home)
        base_env["WAYLAND_DISPLAY"] = wl_name

        # Propagate WAYLAND_DISPLAY to the private D-Bus session activation environment if available.
        update_env_bin = shutil.which("dbus-update-activation-environment")
        if update_env_bin:
            subprocess.run(
                [
                    update_env_bin,
                    "WAYLAND_DISPLAY",
                    "XDG_CURRENT_DESKTOP",
                    "XDG_SESSION_TYPE",
                    "XDG_CONFIG_HOME",
                    "LIBGL_ALWAYS_SOFTWARE",
                ],
                env=base_env,
                capture_output=True,
                timeout=3,
                check=False,
            )

        receipt["compositor"] = {
            "started": True,
            "copied_without_capabilities": copied_without_caps,
            "wayland_socket_created": True,
            "running_after_socket": compositor.poll() is None,
        }

        # Give Mutter/KWin a brief moment to register D-Bus services before starting portal backend.
        time.sleep(0.5)

        backend_bin = _find_libexec(f"xdg-desktop-portal-{backend_id}")
        portal_bin = _find_libexec("xdg-desktop-portal")
        if not backend_bin or not portal_bin:
            receipt["portal_daemons"] = {
                "backend_binary_found": bool(backend_bin),
                "portal_binary_found": bool(portal_bin),
                "blocker": "portal_binary_missing",
            }
            assert_receipt_sanitized(receipt)
            return receipt

        backend_extra = {"QT_QPA_PLATFORM": "wayland"} if stack == "kde" else None
        backend_proc = start_proc("portal_backend", [backend_bin, "--replace"], extra_env=backend_extra)
        time.sleep(0.8)
        portal_proc = start_proc("portal_frontend", [portal_bin, "--replace"])

        # Wait up to 8s for org.freedesktop.portal.Desktop to appear on the session bus.
        portal_ready_deadline = time.monotonic() + 8.0
        while time.monotonic() < portal_ready_deadline:
            if portal_proc.poll() is not None:
                break
            if linux_portal_pointer.portal_remote_desktop_available():
                break
            time.sleep(0.2)

        probe_res = _probe_active_session(
            test_request_cancel=True,
            cancel_delay_s=cancel_delay_s,
            timeout_s=timeout_s,
            stop_before_start=effective_stop_before_start,
        )
        receipt.update(probe_res)
        receipt["portal_daemons"] = {
            "pipewire_requested": start_pipewire,
            "pipewire_running": pipewire_proc.poll() is None if pipewire_proc is not None else False,
            "pipewire_socket_present": (runtime / "pipewire-0").is_socket(),
            "backend_running": backend_proc.poll() is None,
            "backend_exit_code": backend_proc.poll(),
            "frontend_running": portal_proc.poll() is None,
            "frontend_exit_code": portal_proc.poll(),
            "compositor_still_running": compositor.poll() is None,
            "compositor_log_markers": extract_log_markers(logs["compositor"].read_text(errors="replace")),
            "backend_log_markers": extract_log_markers(logs["portal_backend"].read_text(errors="replace")),
            "frontend_log_markers": extract_log_markers(logs["portal_frontend"].read_text(errors="replace")),
        }

        receipt["verdict"] = classify_verdict(
            compositor_started=True,
            dbus_probe=receipt["dbus_portal"],
            dev_qualify_surface=receipt["linux_dev_qualify_portal"],
            prod_default=receipt["pregrant_production_default"],
            indep_default=receipt["pregrant_independent_default"],
        )

    assert_receipt_sanitized(receipt)
    return receipt


def run_existing_session_diagnostic(
    *,
    test_request_cancel: bool = False,
    cancel_delay_s: float = 0.35,
    timeout_s: float = 4.0,
) -> dict[str, Any]:
    """Opt-in developer diagnostic against an existing isolated Linux Wayland session.

    Safe by default (read-only discovery/capability check); pass ``test_request_cancel=True``
    to opt into pre-grant CreateSession/SelectDevices/Start + immediate self-cancellation.
    """
    receipt: dict[str, Any] = {
        "schema_version": 1,
        "scope": "portable_linux_portal_existing_session",
        "platform": sys.platform,
        "mode": "pregrant_cancel" if test_request_cancel else "readonly_discovery",
        "safety_invariants": {
            "consent_automated": False,
            "pointer_events_posted": 0,
            "keyboard_events_posted": 0,
            "recording_started": False,
            "restore_tokens_exported": 0,
        },
    }
    if sys.platform != "linux":
        receipt["verdict"] = "unassessed"
        receipt["missing_prerequisites"] = ["linux_wayland_session"]
        assert_receipt_sanitized(receipt)
        return receipt

    probe_res = _probe_active_session(
        test_request_cancel=test_request_cancel,
        cancel_delay_s=cancel_delay_s,
        timeout_s=timeout_s,
    )
    receipt.update(probe_res)
    receipt["verdict"] = classify_verdict(
        compositor_started=bool(probe_res["wayland"].get("connected")),
        dbus_probe=probe_res["dbus_portal"],
        dev_qualify_surface=probe_res["linux_dev_qualify_portal"],
        prod_default=probe_res["pregrant_production_default"],
        indep_default=probe_res["pregrant_independent_default"],
    )
    assert_receipt_sanitized(receipt)
    return receipt


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="portable_portal.py",
        description=(
            "Opt-in Linux GNOME/Mutter and KDE/KWin Wayland portal discovery, "
            "version/capability reporting, and pre-grant request cancellation diagnostic."
        ),
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--stack",
        choices=("gnome", "kde"),
        help="launch an isolated software-rendered compositor + portal stack inside an offline container",
    )
    mode.add_argument(
        "--probe-existing",
        action="store_true",
        help="probe an existing isolated Linux Wayland session (read-only by default)",
    )
    parser.add_argument("--revision", default="unknown", help="source commit revision for container receipts")
    parser.add_argument(
        "--test-request-cancel",
        action="store_true",
        help="with --probe-existing, opt in to CreateSession/SelectDevices/Start + self-cancellation before grant",
    )
    parser.add_argument(
        "--start-pipewire",
        action="store_true",
        help="with --stack, start a private non-root pipewire daemon inside XDG_RUNTIME_DIR",
    )
    parser.add_argument(
        "--stop-before-start",
        action="store_true",
        help="stop after SelectDevices/SelectSources without calling RemoteDesktop.Start (always enforced for kde+pipewire)",
    )
    parser.add_argument("--cancel-delay-ms", type=int, default=350, help="delay before Request.Close (default: 350)")
    parser.add_argument("--timeout-s", type=float, default=4.0, help="per-request D-Bus timeout seconds (default: 4.0)")
    parser.add_argument("--output", type=Path, help="optional path to write redacted JSON receipt")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(list(argv) if argv is not None else None)
    cancel_delay_s = max(0.05, args.cancel_delay_ms / 1000.0)
    if args.stack:
        receipt = run_container_stack(
            args.stack,
            args.revision,
            cancel_delay_s=cancel_delay_s,
            timeout_s=args.timeout_s,
            start_pipewire=bool(args.start_pipewire),
            stop_before_start=bool(args.stop_before_start),
        )
    else:
        receipt = run_existing_session_diagnostic(
            test_request_cancel=bool(args.test_request_cancel),
            cancel_delay_s=cancel_delay_s,
            timeout_s=args.timeout_s,
        )
    payload = json.dumps(receipt, indent=2, sort_keys=True) + "\n"
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(payload, encoding="utf-8")
    print(payload, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
