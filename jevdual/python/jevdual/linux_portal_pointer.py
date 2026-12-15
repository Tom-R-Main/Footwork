"""GNOME / KDE Wayland RemoteDesktop portal real-pointer poster (FW-L4, WLB3).

Primary transport: ``org.freedesktop.portal.RemoteDesktop`` ``ConnectToEIS`` + ``libei``
(``libei.so.1``) sender for logical-coordinate absolute motion, button, and Escape events,
with region-aware routing (rejecting negative layout origins, gaps, and overlaps).

Fallback transport: when ``ConnectToEIS`` or ``libei`` is unavailable, explicitly falls back to
D-Bus ``NotifyPointerMotionAbsolute`` / ``NotifyPointerButton`` / ``NotifyKeyboardKeycode``
routed through a verified multi-monitor ``PortalOutputMap`` and discloses the fallback in
``posted_basis``. Same-size monitors without ``position`` or ``mapping_id`` fail closed unless
disambiguated by an explicitly authorized cursor probe. Revoked grants invalidate stale restore
tokens and block further input; cancellations close pending requests and sessions cleanly.
"""

from __future__ import annotations

import contextlib
import ctypes
import json
import math
import os
import re
import select
import stat
import tempfile
import threading
import time
import uuid
import xml.etree.ElementTree as ET
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from jevdual.coordination import CoordinationError, checkpoint
from jevdual.coordination import cancelled as ownership_cancelled
from jevdual.linux_pointer import (
    DesktopExtent,
    LinuxPointerUnavailable,
    LogicalDisplay,
    logical_to_virtual_pointer,
)

BTN_LEFT = 0x110
KEY_ESC = 1
_DEVICE_KEYBOARD = 1
_DEVICE_POINTER = 2

_PORTAL_BUS = "org.freedesktop.portal.Desktop"
_PORTAL_PATH = "/org/freedesktop/portal/desktop"
_RD_IFACE = "org.freedesktop.portal.RemoteDesktop"
_SC_IFACE = "org.freedesktop.portal.ScreenCast"
_REQ_IFACE = "org.freedesktop.portal.Request"
_SESSION_IFACE = "org.freedesktop.portal.Session"
_INTROSPECT_IFACE = "org.freedesktop.DBus.Introspectable"
_PROPS_IFACE = "org.freedesktop.DBus.Properties"
_IMPL_RD_IFACE = "org.freedesktop.impl.portal.RemoteDesktop"

_IMPL_BUS_RE = re.compile(r"^org\.freedesktop\.impl\.portal\.desktop\.[A-Za-z0-9_-]+$")
_SENDER_TOKEN_RE = re.compile(r"^[A-Za-z0-9_]+$")
_REQUEST_HANDLE_RE = re.compile(r"^/org/freedesktop/portal/desktop/request/[A-Za-z0-9_]+/[A-Za-z0-9_]+$")
_SESSION_HANDLE_RE = re.compile(r"^/org/freedesktop/portal/desktop/session/[A-Za-z0-9_]+/[A-Za-z0-9_]+$")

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

    def __init__(self, message: str, *, code: str = "portal_unavailable") -> None:
        self.code = code
        super().__init__(message)


class PortalEisUnavailable(LinuxPointerUnavailable):
    """Raised when ``ConnectToEIS`` or ``libei`` cannot be initialized (triggers D-Bus fallback)."""


class PortalGrantRevoked(PortalRemoteDesktopUnavailable):
    """Raised when a portal grant/restore token is denied, missing pointer access, or closed."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "portal_grant_revoked",
        dbus_error: str | None = None,
    ) -> None:
        self.dbus_error = dbus_error
        if dbus_error:
            self.name = dbus_error
        super().__init__(message, code=code)


class PortalBackendError(PortalRemoteDesktopUnavailable):
    """Raised on non-revoking portal backend/compositor failures (e.g. response=2 or protocol error)."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "portal_backend_error",
        response_code: int | None = None,
        dbus_error: str | None = None,
    ) -> None:
        self.response_code = response_code
        self.dbus_error = dbus_error
        if dbus_error:
            self.name = dbus_error
        super().__init__(message, code=code)


class PortalRequestCancelled(PortalRemoteDesktopUnavailable):
    """Raised when a portal request, calibration probe, or consent dialog is cancelled."""

    def __init__(self, message: str, *, code: str = "portal_cancelled") -> None:
        super().__init__(message, code=code)


class PortalOutputMappingError(PortalRemoteDesktopUnavailable):
    """Raised when portal outputs/regions cannot map a logical coordinate safely."""

    def __init__(self, message: str, *, code: str = "portal_output_mapping_failed") -> None:
        super().__init__(message, code=code)


class PortalOutputMappingAmbiguous(PortalOutputMappingError):
    """Raised when multiple portal outputs cannot be mapped unambiguously (e.g. same-size monitors)."""

    def __init__(self, message: str, *, code: str = "portal_output_ambiguous") -> None:
        super().__init__(message, code=code)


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
    if not stat.S_ISREG(st.st_mode) or (st.st_mode & 0o077) != 0 or st.st_uid != os.geteuid():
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


def invalidate_restore_token(path: Path) -> bool:
    """Safely delete an owned private (0600, regular, non-symlink) restore token file."""
    try:
        st = os.lstat(path)
    except OSError:
        return False
    if not stat.S_ISREG(st.st_mode) or (st.st_mode & 0o077) != 0 or st.st_uid != os.geteuid():
        return False
    try:
        os.unlink(path)
        return True
    except OSError:
        return False


@dataclass(frozen=True)
class PortalStream:
    """One stream entry returned by ``RemoteDesktop.Start`` (``a(ua{sv})``)."""

    node_id: int
    position: tuple[float, float] | None = None
    size: tuple[float, float] | None = None
    mapping_id: str | None = None
    source_type: int | None = None


@dataclass(frozen=True)
class EisRegion:
    """One ``ei_device`` absolute-pointer region in compositor logical space."""

    offset_x: float
    offset_y: float
    width: float
    height: float
    physical_scale: float = 1.0
    mapping_id: str | None = None

    def contains(self, x: float, y: float) -> bool:
        return (
            self.offset_x <= x < self.offset_x + self.width
            and self.offset_y <= y < self.offset_y + self.height
        )


@dataclass(frozen=True)
class PortalOutputMapping:
    """Resolved correspondence between one logical desktop output and one portal stream."""

    node_id: int
    logical_x: float
    logical_y: float
    logical_width: float
    logical_height: float
    stream_width: float
    stream_height: float
    scale_x: float
    scale_y: float
    output_name: str = ""
    mapping_id: str | None = None
    basis: str = ""

    def contains(self, x: float, y: float) -> bool:
        return (
            self.logical_x <= x < self.logical_x + self.logical_width
            and self.logical_y <= y < self.logical_y + self.logical_height
        )

    def to_stream_local(self, x: float, y: float) -> tuple[float, float]:
        return (
            (x - self.logical_x) * self.scale_x,
            (y - self.logical_y) * self.scale_y,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "node_id": self.node_id,
            "logical_bounds": [self.logical_x, self.logical_y, self.logical_width, self.logical_height],
            "stream_size": [self.stream_width, self.stream_height],
            "scale": [self.scale_x, self.scale_y],
            "output_name": self.output_name,
            "mapping_id": self.mapping_id,
            "basis": self.basis,
        }


@dataclass(frozen=True)
class PortalOutputMap:
    """Collection of non-overlapping resolved portal output mappings."""

    outputs: tuple[PortalOutputMapping, ...]

    def resolve_point(self, x: float, y: float) -> tuple[PortalOutputMapping, float, float]:
        if not (math.isfinite(x) and math.isfinite(y)):
            raise PortalOutputMappingError(f"portal point must be finite, got ({x!r}, {y!r})")
        hits = [out for out in self.outputs if out.contains(x, y)]
        if not hits:
            raise PortalOutputMappingError(
                f"logical point ({x:g}, {y:g}) lies outside all mapped portal outputs",
                code="portal_point_outside_outputs",
            )
        if len(hits) > 1:
            raise PortalOutputMappingAmbiguous(
                f"logical point ({x:g}, {y:g}) matches {len(hits)} overlapping portal outputs",
                code="portal_output_overlap",
            )
        out = hits[0]
        lx, ly = out.to_stream_local(x, y)
        return out, lx, ly

    def extent(self) -> DesktopExtent:
        if not self.outputs:
            raise PortalOutputMappingError("cannot compute extent of empty PortalOutputMap")
        min_x = min(o.logical_x for o in self.outputs)
        min_y = min(o.logical_y for o in self.outputs)
        max_x = max(o.logical_x + o.logical_width for o in self.outputs)
        max_y = max(o.logical_y + o.logical_height for o in self.outputs)
        return DesktopExtent(min_x=min_x, min_y=min_y, width=max_x - min_x, height=max_y - min_y)

    def to_list(self) -> list[dict[str, Any]]:
        return [o.to_dict() for o in self.outputs]


def _unwrap_variant(val: Any) -> Any:
    if isinstance(val, tuple) and len(val) == 2 and isinstance(val[0], str):
        return val[1]
    return val


def parse_portal_streams(raw_streams: Any) -> tuple[PortalStream, ...]:
    """Parse ``RemoteDesktop.Start`` / ``ScreenCast.Start`` ``streams`` into ``PortalStream`` tuples."""
    if not raw_streams:
        return ()
    out: list[PortalStream] = []
    for entry in raw_streams:
        if isinstance(entry, PortalStream):
            out.append(entry)
            continue
        if not isinstance(entry, (list, tuple)) or len(entry) < 1:
            continue
        node_id = int(entry[0])
        props_raw = entry[1] if len(entry) > 1 and isinstance(entry[1], dict) else {}
        props = {str(k): _unwrap_variant(v) for k, v in props_raw.items()}

        pos: tuple[float, float] | None = None
        raw_pos = props.get("position")
        if (
            isinstance(raw_pos, (list, tuple))
            and len(raw_pos) == 2
            and all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in raw_pos)
        ):
            pos = (float(raw_pos[0]), float(raw_pos[1]))

        size: tuple[float, float] | None = None
        raw_size = props.get("size")
        if (
            isinstance(raw_size, (list, tuple))
            and len(raw_size) == 2
            and all(
                isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v > 0
                for v in raw_size
            )
        ):
            size = (float(raw_size[0]), float(raw_size[1]))

        raw_mid = props.get("mapping_id")
        mapping_id = str(raw_mid).strip() if isinstance(raw_mid, str) and raw_mid.strip() else None

        raw_st = props.get("source_type")
        source_type = int(raw_st) if isinstance(raw_st, int) and not isinstance(raw_st, bool) else None

        out.append(
            PortalStream(
                node_id=node_id,
                position=pos,
                size=size,
                mapping_id=mapping_id,
                source_type=source_type,
            )
        )
    return tuple(out)


def route_eis_point(regions: Sequence[EisRegion], x: float, y: float) -> EisRegion | None:
    """Validate logical ``(x, y)`` against announced ``ei_device`` regions.

    Returns ``None`` when no regions were announced (caller falls back to unregioned EIS).
    When regions exist, rejects negative coordinates (EIS region offsets are unsigned),
    points outside every region, and overlapping regions.
    """
    if not regions:
        return None
    if not (math.isfinite(x) and math.isfinite(y)):
        raise PortalOutputMappingError(f"EIS point must be finite, got ({x!r}, {y!r})")
    if x < 0.0 or y < 0.0:
        raise PortalOutputMappingError(
            f"EIS point ({x:g}, {y:g}) is left of or above layout origin (0, 0), which libei cannot address",
            code="portal_negative_layout_origin",
        )
    hits = [r for r in regions if r.contains(x, y)]
    if not hits:
        raise PortalOutputMappingError(
            f"EIS point ({x:g}, {y:g}) lies outside every announced pointer region",
            code="portal_point_outside_regions",
        )
    if len(hits) > 1:
        raise PortalOutputMappingAmbiguous(
            f"EIS point ({x:g}, {y:g}) matches {len(hits)} overlapping pointer regions",
            code="portal_region_ambiguous",
        )
    return hits[0]


def _outputs_overlap(a: PortalOutputMapping, b: PortalOutputMapping) -> bool:
    return min(a.logical_x + a.logical_width, b.logical_x + b.logical_width) > max(a.logical_x, b.logical_x) and min(
        a.logical_y + a.logical_height, b.logical_y + b.logical_height
    ) > max(a.logical_y, b.logical_y)


def _stream_matches_display_size(stream: PortalStream, display: LogicalDisplay) -> bool:
    if stream.size is None:
        return False
    sw, sh = stream.size
    logical_match = abs(sw - display.logical_width) <= 1.5 and abs(sh - display.logical_height) <= 1.5
    physical_match = abs(sw - display.physical_width) <= 1.5 and abs(sh - display.physical_height) <= 1.5
    return logical_match or physical_match


def _check_cancel(cancel_event: threading.Event | None, stage: str) -> None:
    checkpoint()
    if cancel_event is not None and cancel_event.is_set():
        raise PortalRequestCancelled(f"portal operation cancelled during {stage}")


def resolve_portal_outputs(
    streams: Sequence[PortalStream],
    *,
    displays: Sequence[LogicalDisplay] = (),
    eis_regions: Sequence[EisRegion] = (),
    allow_probe_disambiguation: bool = False,
    probe_move_fn: Callable[[int, float, float], None] | None = None,
    cursor_pos_fn: Callable[[], tuple[float, float]] | None = None,
    cancel_event: threading.Event | None = None,
) -> PortalOutputMap:
    """Resolve GNOME/KDE portal streams into a non-overlapping logical ``PortalOutputMap``.

    Resolution order:
    1. Exact unique ``mapping_id`` matching an announced EIS region or logical display name.
    2. Explicit portal ``position`` (GNOME Mutter / compliant portal), scaled against a
       matching logical display when available.
    3. Unique-size match against ``displays`` when portal omits ``position`` (KDE KWin).
    4. For indistinguishable same-size monitors with omitted ``position`` and no ``mapping_id``:
       fails closed with ``PortalOutputMappingAmbiguous`` unless ``allow_probe_disambiguation``
       is explicitly enabled with ``probe_move_fn`` and ``cursor_pos_fn`` AND the probe
       positively verifies live cursor movement to each display.
    """
    _check_cancel(cancel_event, "output_mapping")
    if not streams:
        raise PortalOutputMappingError("portal returned no screen streams", code="portal_no_streams")

    seen_nodes: set[int] = set()
    for st in streams:
        if st.node_id in seen_nodes:
            raise PortalOutputMappingAmbiguous(
                f"portal reported duplicate stream node_id {st.node_id}",
                code="portal_duplicate_stream",
            )
        seen_nodes.add(st.node_id)

    free_displays = list(displays)
    free_regions = [r for r in eis_regions if r.mapping_id]
    mapped: dict[int, PortalOutputMapping] = {}
    pending: list[PortalStream] = []

    # Reject duplicate mapping_ids across streams or regions upfront.
    stream_mids = [st.mapping_id for st in streams if st.mapping_id]
    if len(stream_mids) != len(set(stream_mids)):
        raise PortalOutputMappingAmbiguous(
            "portal streams share duplicate mapping_id values",
            code="portal_output_ambiguous",
        )
    region_mids = [r.mapping_id for r in free_regions if r.mapping_id]
    if len(region_mids) != len(set(region_mids)):
        raise PortalOutputMappingAmbiguous(
            "EIS regions share duplicate mapping_id values",
            code="portal_output_ambiguous",
        )

    # Pass 1: unique mapping_id against EIS regions or display names (works even for same-size monitors!).
    for st in streams:
        if st.mapping_id:
            reg_hit = next((r for r in free_regions if r.mapping_id == st.mapping_id), None)
            if reg_hit is not None:
                sw, sh = st.size if st.size is not None else (reg_hit.width, reg_hit.height)
                if reg_hit.width <= 0 or reg_hit.height <= 0 or sw <= 0 or sh <= 0:
                    raise PortalOutputMappingError(f"invalid EIS region or stream size for node {st.node_id}")
                mapped[st.node_id] = PortalOutputMapping(
                    node_id=st.node_id,
                    logical_x=reg_hit.offset_x,
                    logical_y=reg_hit.offset_y,
                    logical_width=reg_hit.width,
                    logical_height=reg_hit.height,
                    stream_width=sw,
                    stream_height=sh,
                    scale_x=sw / reg_hit.width,
                    scale_y=sh / reg_hit.height,
                    output_name=st.mapping_id,
                    mapping_id=st.mapping_id,
                    basis="mapping_id_eis_region",
                )
                free_regions.remove(reg_hit)
                for d in list(free_displays):
                    if (
                        abs(d.x - reg_hit.offset_x) <= 1.5
                        and abs(d.y - reg_hit.offset_y) <= 1.5
                        and abs(d.logical_width - reg_hit.width) <= 1.5
                        and abs(d.logical_height - reg_hit.height) <= 1.5
                    ):
                        free_displays.remove(d)
                        break
                continue
            disp_hits = [d for d in free_displays if d.name == st.mapping_id]
            if len(disp_hits) == 1:
                d = disp_hits[0]
                sw, sh = st.size if st.size is not None else (d.logical_width, d.logical_height)
                mapped[st.node_id] = PortalOutputMapping(
                    node_id=st.node_id,
                    logical_x=d.x,
                    logical_y=d.y,
                    logical_width=d.logical_width,
                    logical_height=d.logical_height,
                    stream_width=sw,
                    stream_height=sh,
                    scale_x=sw / d.logical_width,
                    scale_y=sh / d.logical_height,
                    output_name=d.name,
                    mapping_id=st.mapping_id,
                    basis="mapping_id_display",
                )
                free_displays.remove(d)
                continue
        pending.append(st)

    # Pass 2: explicit portal position (GNOME Mutter / portals publishing logical positions).
    still_pending: list[PortalStream] = []
    for st in pending:
        if st.position is not None:
            if st.size is None:
                raise PortalOutputMappingError(
                    f"portal stream {st.node_id} provided position without positive size",
                    code="portal_stream_size_missing",
                )
            px, py = st.position
            sw, sh = st.size
            disp_match = [
                d
                for d in free_displays
                if abs(d.x - px) <= 1.5 and abs(d.y - py) <= 1.5 and _stream_matches_display_size(st, d)
            ]
            if len(disp_match) == 1:
                d = disp_match[0]
                mapped[st.node_id] = PortalOutputMapping(
                    node_id=st.node_id,
                    logical_x=d.x,
                    logical_y=d.y,
                    logical_width=d.logical_width,
                    logical_height=d.logical_height,
                    stream_width=sw,
                    stream_height=sh,
                    scale_x=sw / d.logical_width,
                    scale_y=sh / d.logical_height,
                    output_name=d.name,
                    mapping_id=st.mapping_id,
                    basis="portal_position_display",
                )
                free_displays.remove(d)
            else:
                mapped[st.node_id] = PortalOutputMapping(
                    node_id=st.node_id,
                    logical_x=px,
                    logical_y=py,
                    logical_width=sw,
                    logical_height=sh,
                    stream_width=sw,
                    stream_height=sh,
                    scale_x=1.0,
                    scale_y=1.0,
                    output_name=st.mapping_id or f"stream-{st.node_id}",
                    mapping_id=st.mapping_id,
                    basis="portal_position",
                )
        else:
            still_pending.append(st)

    # Pass 3: position-omitted streams (e.g. KDE KWin) matched by unique display size.
    if still_pending:
        for st in still_pending:
            if st.size is None:
                raise PortalOutputMappingError(
                    f"position-omitted portal stream {st.node_id} has no size metadata",
                    code="portal_stream_size_missing",
                )
        if not free_displays:
            if len(streams) == 1 and len(still_pending) == 1:
                st = still_pending[0]
                assert st.size is not None
                mapped[st.node_id] = PortalOutputMapping(
                    node_id=st.node_id,
                    logical_x=0.0,
                    logical_y=0.0,
                    logical_width=st.size[0],
                    logical_height=st.size[1],
                    stream_width=st.size[0],
                    stream_height=st.size[1],
                    scale_x=1.0,
                    scale_y=1.0,
                    output_name=st.mapping_id or f"stream-{st.node_id}",
                    mapping_id=st.mapping_id,
                    basis="single_stream_default",
                )
                still_pending = []
            else:
                raise PortalOutputMappingAmbiguous(
                    f"cannot map {len(still_pending)} position-omitted portal streams without display layout",
                    code="portal_output_ambiguous",
                )

    ambiguous_streams: list[PortalStream] = []
    if still_pending:
        for st in still_pending:
            disp_hits = [d for d in free_displays if _stream_matches_display_size(st, d)]
            competing_streams = [
                other
                for other in still_pending
                if other.node_id != st.node_id and any(_stream_matches_display_size(other, d) for d in disp_hits)
            ]
            if len(disp_hits) == 1 and not competing_streams:
                d = disp_hits[0]
                assert st.size is not None
                mapped[st.node_id] = PortalOutputMapping(
                    node_id=st.node_id,
                    logical_x=d.x,
                    logical_y=d.y,
                    logical_width=d.logical_width,
                    logical_height=d.logical_height,
                    stream_width=st.size[0],
                    stream_height=st.size[1],
                    scale_x=st.size[0] / d.logical_width,
                    scale_y=st.size[1] / d.logical_height,
                    output_name=d.name,
                    mapping_id=st.mapping_id,
                    basis="unique_size",
                )
                free_displays.remove(d)
            else:
                ambiguous_streams.append(st)

    # Pass 4: Same-size / unpositioned monitors — fail closed unless explicitly authorized probe verifies each!
    if ambiguous_streams:
        if not allow_probe_disambiguation or probe_move_fn is None or cursor_pos_fn is None:
            raise PortalOutputMappingAmbiguous(
                f"{len(ambiguous_streams)} position-omitted portal streams "
                f"(nodes {[s.node_id for s in ambiguous_streams]}) cannot be distinguished across "
                "same-size/ambiguous monitors without mapping_id or authorized cursor probe",
                code="portal_output_ambiguous",
            )
        _disambiguate_by_probe(
            ambiguous_streams,
            free_displays,
            mapped,
            probe_move_fn=probe_move_fn,
            cursor_pos_fn=cursor_pos_fn,
            cancel_event=cancel_event,
        )

    ordered = tuple(mapped[st.node_id] for st in streams)
    for i, a in enumerate(ordered):
        for b in ordered[i + 1 :]:
            if _outputs_overlap(a, b):
                raise PortalOutputMappingAmbiguous(
                    f"resolved portal outputs {a.node_id} ({a.output_name}) and "
                    f"{b.node_id} ({b.output_name}) overlap in logical desktop space",
                    code="portal_output_overlap",
                )
    return PortalOutputMap(outputs=ordered)


def _disambiguate_by_probe(
    ambiguous_streams: Sequence[PortalStream],
    free_displays: list[LogicalDisplay],
    mapped: dict[int, PortalOutputMapping],
    *,
    probe_move_fn: Callable[[int, float, float], None],
    cursor_pos_fn: Callable[[], tuple[float, float]],
    cancel_event: threading.Event | None,
) -> None:
    """Explicitly authorized cursor probe to distinguish same-size position-omitted streams.

    Proves live responsiveness on each stream (protecting against locked/unresponsive cursors)
    and restores the initial cursor position in ``finally`` when not cancelled.
    """
    _check_cancel(cancel_event, "probe_start")
    try:
        initial_pos = cursor_pos_fn()
    except Exception as exc:
        raise PortalOutputMappingAmbiguous(
            f"cannot read initial cursor position for same-size monitor probe: {exc}",
            code="portal_output_ambiguous",
        ) from exc

    cancelled_mid_probe = False
    try:
        for st in ambiguous_streams:
            _check_cancel(cancel_event, "probe_step")
            assert st.size is not None
            sw, sh = st.size
            # Choose two distinct interior points so even if cursor started at the center we prove motion.
            p1 = (sw * 0.5, sh * 0.5)
            p2 = (sw * 0.25, sh * 0.25)

            probe_move_fn(st.node_id, p1[0], p1[1])
            _check_cancel(cancel_event, "probe_readback")
            cx1, cy1 = cursor_pos_fn()
            hit1 = next(
                (d for d in free_displays if d.contains(cx1, cy1) and _stream_matches_display_size(st, d)),
                None,
            )
            if hit1 is None:
                raise PortalOutputMappingAmbiguous(
                    f"cursor probe for stream {st.node_id} landed at ({cx1:g}, {cy1:g}), "
                    "not inside any remaining matching display",
                    code="portal_output_ambiguous",
                )
            exp1_x = hit1.x + hit1.logical_width * 0.5
            exp1_y = hit1.y + hit1.logical_height * 0.5
            tol_x = max(4.0, hit1.logical_width * 0.05)
            tol_y = max(4.0, hit1.logical_height * 0.05)
            if abs(cx1 - exp1_x) > tol_x or abs(cy1 - exp1_y) > tol_y:
                raise PortalOutputMappingAmbiguous(
                    f"cursor probe for stream {st.node_id} did not land near display {hit1.name!r} center "
                    f"(got ({cx1:g},{cy1:g}), expected ~({exp1_x:g},{exp1_y:g}))",
                    code="portal_output_ambiguous",
                )

            # Second probe point verifies the cursor actually moved (catches locked/frozen pointer).
            _check_cancel(cancel_event, "probe_verify_motion")
            probe_move_fn(st.node_id, p2[0], p2[1])
            cx2, cy2 = cursor_pos_fn()
            exp2_x = hit1.x + hit1.logical_width * 0.25
            exp2_y = hit1.y + hit1.logical_height * 0.25
            if abs(cx2 - exp2_x) > tol_x or abs(cy2 - exp2_y) > tol_y or math.hypot(cx2 - cx1, cy2 - cy1) < 2.0:
                raise PortalOutputMappingAmbiguous(
                    f"cursor probe for stream {st.node_id} failed live movement verification "
                    "(cursor may be locked or motion ignored)",
                    code="portal_output_ambiguous",
                )

            mapped[st.node_id] = PortalOutputMapping(
                node_id=st.node_id,
                logical_x=hit1.x,
                logical_y=hit1.y,
                logical_width=hit1.logical_width,
                logical_height=hit1.logical_height,
                stream_width=sw,
                stream_height=sh,
                scale_x=sw / hit1.logical_width,
                scale_y=sh / hit1.logical_height,
                output_name=hit1.name,
                mapping_id=st.mapping_id,
                basis="cursor_probe_verified",
            )
            free_displays.remove(hit1)
    except (PortalRequestCancelled, CoordinationError):
        cancelled_mid_probe = True
        raise
    finally:
        if not cancelled_mid_probe:
            with contextlib.suppress(Exception):
                for out in mapped.values():
                    if out.contains(initial_pos[0], initial_pos[1]):
                        lx, ly = out.to_stream_local(initial_pos[0], initial_pos[1])
                        probe_move_fn(out.node_id, lx, ly)
                        break


@dataclass(frozen=True)
class PortalSessionInfo:
    """Metadata returned by ``RemoteDesktop.Start``."""

    session_handle: str
    devices: int
    stream_node_id: int = 0
    restore_token: RedactedToken | None = None
    streams: tuple[PortalStream, ...] = ()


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


def _parse_portal_introspection_xml(xml_text: str, *, rd_iface: str = _RD_IFACE) -> dict[str, Any]:
    """Strictly parse D-Bus introspection XML for ``rd_iface`` without substring matching."""
    out: dict[str, Any] = {
        "valid_xml": False,
        "remote_desktop_present": False,
        "methods": (),
        "properties": (),
    }
    if not xml_text or not isinstance(xml_text, str):
        return out
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return out
    out["valid_xml"] = True
    methods: list[str] = []
    props: list[str] = []
    present = False
    for iface in root.findall("interface"):
        if iface.attrib.get("name") == rd_iface:
            present = True
            for child in iface:
                cname = child.attrib.get("name")
                if not cname:
                    continue
                if child.tag == "method":
                    methods.append(cname)
                elif child.tag == "property":
                    props.append(cname)
    out["remote_desktop_present"] = present
    out["methods"] = tuple(sorted(set(methods)))
    out["properties"] = tuple(sorted(set(props)))
    return out


def _as_nonneg_int(value: Any) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return int(value)
    return None


def _is_dbus_error_msg(msg: Any, message_type_enum: Any) -> bool:
    header = getattr(msg, "header", None)
    return getattr(header, "message_type", None) == getattr(message_type_enum, "error", object())


def probe_portal_remote_desktop(
    *,
    env: Mapping[str, str] | None = None,
    timeout_s: float = 2.0,
) -> dict[str, Any]:
    """Read-only probe of ``org.freedesktop.portal.RemoteDesktop`` pointer & backend EIS capabilities.

    - Respects an explicit ``env`` mapping instead of leaking ambient ``os.environ``.
    - Parses introspection XML strictly (no substring match) and requires
      ``AvailableDeviceTypes`` to include the pointer bit (``2``) for ``available=True``.
    - Inspects active ``org.freedesktop.impl.portal.desktop.*`` backends exposing
      ``org.freedesktop.impl.portal.RemoteDesktop`` so frontend XML ``ConnectToEIS``
      advertisements never overclaim backend EIS support (e.g. KDE 5.27 v1 backend).
    """
    source = os.environ if env is None else env
    dbus_addr = str(source.get("DBUS_SESSION_BUS_ADDRESS") or "").strip()
    result: dict[str, Any] = {
        "available": False,
        "dbus_session_configured": bool(dbus_addr),
        "remote_desktop_present": False,
        "frontend_version": None,
        "available_device_types_mask": None,
        "pointer_supported": False,
        "keyboard_supported": False,
        "frontend_connect_to_eis_advertised": False,
        "frontend_notify_pointer_absolute_advertised": False,
        "backend_impls": {},
        "backend_eis_supported": None,
        "backend_eis_status": "unavailable",
    }
    if not dbus_addr:
        return result
    try:
        from jeepney import DBusAddress, MessageType, new_method_call
        from jeepney.bus_messages import message_bus
        from jeepney.io.blocking import open_dbus_connection
    except ImportError:
        return result

    bus_target = "SESSION" if env is None else dbus_addr
    try:
        with open_dbus_connection(bus=bus_target) as conn:
            intro_addr = DBusAddress(_PORTAL_PATH, bus_name=_PORTAL_BUS, interface=_INTROSPECT_IFACE)
            intro_reply = conn.send_and_get_reply(new_method_call(intro_addr, "Introspect"), timeout=timeout_s)
            if _is_dbus_error_msg(intro_reply, MessageType):
                return result
            xml_text = str(intro_reply.body[0]) if intro_reply.body else ""
            parsed_fe = _parse_portal_introspection_xml(xml_text, rd_iface=_RD_IFACE)
            result["remote_desktop_present"] = bool(parsed_fe["remote_desktop_present"])
            if not result["remote_desktop_present"]:
                return result

            fe_methods = set(parsed_fe["methods"])
            result["frontend_connect_to_eis_advertised"] = "ConnectToEIS" in fe_methods
            result["frontend_notify_pointer_absolute_advertised"] = "NotifyPointerMotionAbsolute" in fe_methods

            props_addr = DBusAddress(_PORTAL_PATH, bus_name=_PORTAL_BUS, interface=_PROPS_IFACE)
            props_reply = conn.send_and_get_reply(
                new_method_call(props_addr, "GetAll", "s", (_RD_IFACE,)),
                timeout=timeout_s,
            )
            if _is_dbus_error_msg(props_reply, MessageType):
                return result
            raw_props = props_reply.body[0] if props_reply.body and isinstance(props_reply.body[0], dict) else {}
            props = {str(k): _unwrap_variant(v) for k, v in raw_props.items()}
            dev_mask = _as_nonneg_int(props.get("AvailableDeviceTypes"))
            fe_version = _as_nonneg_int(props.get("version"))
            result["available_device_types_mask"] = dev_mask
            result["frontend_version"] = fe_version
            result["pointer_supported"] = dev_mask is not None and (dev_mask & _DEVICE_POINTER) != 0
            result["keyboard_supported"] = dev_mask is not None and (dev_mask & _DEVICE_KEYBOARD) != 0
            result["available"] = bool(result["remote_desktop_present"] and result["pointer_supported"])
            if not result["available"]:
                return result

            # Inspect active desktop backend implementations directly to avoid overclaiming EIS
            # from xdg-desktop-portal frontend XML alone.
            backend_impls: dict[str, dict[str, Any]] = {}
            try:
                names_reply = conn.send_and_get_reply(message_bus.ListNames(), timeout=timeout_s)
                if not _is_dbus_error_msg(names_reply, MessageType) and names_reply.body:
                    candidate_names = sorted(
                        name
                        for name in names_reply.body[0]
                        if isinstance(name, str) and _IMPL_BUS_RE.match(name)
                    )
                else:
                    candidate_names = []
            except Exception:  # noqa: BLE001
                candidate_names = []

            for impl_bus in candidate_names:
                parsed_impl: dict[str, Any] | None = None
                with contextlib.suppress(Exception):
                    impl_intro_addr = DBusAddress(_PORTAL_PATH, bus_name=impl_bus, interface=_INTROSPECT_IFACE)
                    impl_intro = conn.send_and_get_reply(
                        new_method_call(impl_intro_addr, "Introspect"),
                        timeout=timeout_s,
                    )
                    if not _is_dbus_error_msg(impl_intro, MessageType):
                        impl_xml = str(impl_intro.body[0]) if impl_intro.body else ""
                        parsed_impl = _parse_portal_introspection_xml(impl_xml, rd_iface=_IMPL_RD_IFACE)
                if not parsed_impl or not parsed_impl["remote_desktop_present"]:
                    continue

                impl_methods = set(parsed_impl["methods"])
                impl_connect_eis = "ConnectToEIS" in impl_methods
                impl_version: int | None = None
                impl_mask: int | None = None
                with contextlib.suppress(Exception):
                    impl_props_addr = DBusAddress(_PORTAL_PATH, bus_name=impl_bus, interface=_PROPS_IFACE)
                    impl_props_reply = conn.send_and_get_reply(
                        new_method_call(impl_props_addr, "GetAll", "s", (_IMPL_RD_IFACE,)),
                        timeout=timeout_s,
                    )
                    if not _is_dbus_error_msg(impl_props_reply, MessageType) and impl_props_reply.body:
                        raw_impl_props = (
                            impl_props_reply.body[0] if isinstance(impl_props_reply.body[0], dict) else {}
                        )
                        impl_props = {str(k): _unwrap_variant(v) for k, v in raw_impl_props.items()}
                        impl_version = _as_nonneg_int(impl_props.get("version"))
                        impl_mask = _as_nonneg_int(impl_props.get("AvailableDeviceTypes"))

                if not impl_connect_eis or (impl_version is not None and impl_version < 2):
                    impl_eis_supported: bool | None = False
                elif impl_version is not None and impl_version >= 2:
                    impl_eis_supported = True
                else:
                    impl_eis_supported = None

                backend_impls[impl_bus] = {
                    "remote_desktop_present": True,
                    "version": impl_version,
                    "available_device_types_mask": impl_mask,
                    "pointer_supported": (
                        (impl_mask & _DEVICE_POINTER) != 0 if impl_mask is not None else None
                    ),
                    "connect_to_eis_method_present": impl_connect_eis,
                    "eis_supported": impl_eis_supported,
                }

            result["backend_impls"] = backend_impls
            if not result["frontend_connect_to_eis_advertised"] or (
                fe_version is not None and fe_version < 2
            ):
                result["backend_eis_supported"] = False
                result["backend_eis_status"] = "unsupported_frontend"
            elif not backend_impls:
                # Never overclaim backend EIS from frontend XML alone.
                result["backend_eis_supported"] = None
                result["backend_eis_status"] = "unverified_backend"
            else:
                verdicts = [entry["eis_supported"] for entry in backend_impls.values()]
                if all(v is True for v in verdicts):
                    result["backend_eis_supported"] = True
                    result["backend_eis_status"] = "supported"
                elif all(v is False for v in verdicts):
                    result["backend_eis_supported"] = False
                    result["backend_eis_status"] = "unsupported_backend"
                elif len(backend_impls) > 1:
                    result["backend_eis_supported"] = None
                    result["backend_eis_status"] = "ambiguous_backends"
                else:
                    result["backend_eis_supported"] = None
                    result["backend_eis_status"] = "unverified_backend"
            return result
    except Exception:  # noqa: BLE001 - unavailability probe must never crash caller
        return result


def portal_remote_desktop_available(*, env: Mapping[str, str] | None = None) -> bool:
    """Return True iff ``org.freedesktop.portal.RemoteDesktop`` is present and supports pointer devices."""
    return bool(probe_portal_remote_desktop(env=env)["available"])


def _is_valid_request_path(path: Any, expected_prefix: str) -> bool:
    return (
        isinstance(path, str)
        and bool(_REQUEST_HANDLE_RE.match(path))
        and path.startswith(expected_prefix)
    )


def _parse_response_body(body: Any) -> tuple[int, dict[str, Any]]:
    if not isinstance(body, (list, tuple)) or len(body) < 2:
        raise PortalBackendError(
            "portal Response signal had malformed body",
            code="portal_invalid_response",
        )
    raw_code, raw_results = body[0], body[1]
    if not isinstance(raw_code, int) or isinstance(raw_code, bool):
        raise PortalBackendError(
            f"portal Response signal had non-integer response code {raw_code!r}",
            code="portal_invalid_response",
        )
    if not isinstance(raw_results, dict):
        raise PortalBackendError(
            "portal Response signal had non-mapping results payload",
            code="portal_invalid_response",
        )
    return raw_code, {str(k): _unwrap_variant(v) for k, v in raw_results.items()}


class JeepneyRemoteDesktopClient:
    """Real session-bus ``org.freedesktop.portal.RemoteDesktop`` client backed by ``jeepney``."""

    def __init__(
        self,
        *,
        timeout_s: float = 5.0,
        cancel_event: threading.Event | None = None,
        select_screencast_sources: bool = True,
        env: Mapping[str, str] | None = None,
        close_timeout_s: float = 0.5,
    ) -> None:
        try:
            from jeepney.io.blocking import open_dbus_connection
        except ImportError as exc:
            raise PortalRemoteDesktopUnavailable("jeepney is required for RemoteDesktop portal") from exc
        self._timeout_s = float(timeout_s)
        self._close_timeout_s = max(0.05, min(1.0, float(close_timeout_s)))
        self._cancel_event = cancel_event
        self._select_screencast_sources = select_screencast_sources
        self._session_closed: set[str] = set()
        self._used_restore_token = False
        if env is not None:
            dbus_addr = str(env.get("DBUS_SESSION_BUS_ADDRESS") or "").strip()
            if not dbus_addr:
                raise PortalRemoteDesktopUnavailable(
                    "DBUS_SESSION_BUS_ADDRESS is unset in provided environment",
                    code="portal_dbus_unconfigured",
                )
            bus_target = dbus_addr
        else:
            bus_target = "SESSION"
        try:
            self._conn = open_dbus_connection(bus=bus_target, enable_fds=True)
        except Exception as exc:
            raise PortalRemoteDesktopUnavailable(f"could not connect to session D-Bus: {exc}") from exc

    def _next_serial(self) -> int:
        return int(next(self._conn.outgoing_serial))

    def _record_signal(
        self,
        msg: Any,
        *,
        buffered_responses: dict[str, Any] | None = None,
        expected_prefix: str | None = None,
    ) -> str | None:
        from jeepney import MessageType

        if msg.header.message_type != MessageType.signal:
            return None
        iface = msg.header.fields.get(2)
        member = msg.header.fields.get(3)
        path = str(msg.header.fields.get(1) or "")
        if iface == _SESSION_IFACE and member == "Closed":
            if path:
                self._session_closed.add(path)
                return path
            return None
        if (
            buffered_responses is not None
            and iface == _REQ_IFACE
            and member == "Response"
            and path
            and (expected_prefix is None or path.startswith(expected_prefix))
        ):
            buffered_responses.setdefault(path, msg.body)
        return None

    def _send_and_await_reply(
        self,
        msg: Any,
        *,
        timeout_s: float,
        buffered_responses: dict[str, Any] | None = None,
        expected_prefix: str | None = None,
    ) -> Any:
        from jeepney import MessageType

        serial = self._next_serial()
        self._conn.send(msg, serial=serial)
        deadline = time.monotonic() + max(0.05, float(timeout_s))
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("timed out waiting for D-Bus reply")
            slice_s = min(0.05, max(0.005, remaining))
            try:
                incoming = self._conn.receive(timeout=slice_s)
            except TimeoutError:
                continue
            mtype = incoming.header.message_type
            if mtype == MessageType.signal:
                self._record_signal(
                    incoming,
                    buffered_responses=buffered_responses,
                    expected_prefix=expected_prefix,
                )
                continue
            if incoming.header.fields.get(5) == serial and mtype in (
                MessageType.method_return,
                MessageType.error,
            ):
                return incoming

    def _close_request(self, req_path: str, *, timeout_s: float | None = None) -> None:
        from jeepney import DBusAddress, new_method_call

        if not _REQUEST_HANDLE_RE.match(req_path):
            return
        budget = min(self._close_timeout_s, float(timeout_s) if timeout_s is not None else self._close_timeout_s)
        with contextlib.suppress(Exception):
            addr = DBusAddress(req_path, bus_name=_PORTAL_BUS, interface=_REQ_IFACE)
            self._send_and_await_reply(new_method_call(addr, "Close"), timeout_s=budget)

    def _cancel_inflight_request(
        self,
        *,
        serial: int,
        method_replied: bool,
        actual_req_path: str | None,
        expected_req_path: str,
        expected_prefix: str,
    ) -> None:
        """Bounded, race-safe cleanup of a cancelled or timed-out portal request."""
        from jeepney import MessageType

        if method_replied:
            if actual_req_path is not None and _is_valid_request_path(actual_req_path, expected_prefix):
                self._close_request(actual_req_path)
            return

        # Method reply has not arrived yet: wait briefly (strictly bounded) for the actual
        # request handle or error reply so we close the true object path without hanging.
        grace_deadline = time.monotonic() + min(0.2, self._close_timeout_s * 0.5)
        resolved_path: str | None = None
        while time.monotonic() < grace_deadline:
            remaining = grace_deadline - time.monotonic()
            if remaining <= 0:
                break
            try:
                incoming = self._conn.receive(timeout=min(0.05, max(0.005, remaining)))
            except TimeoutError:
                continue
            except Exception:  # noqa: BLE001
                break
            mtype = incoming.header.message_type
            if mtype == MessageType.signal:
                self._record_signal(incoming)
                continue
            if incoming.header.fields.get(5) == serial:
                if mtype == MessageType.error:
                    return
                if mtype == MessageType.method_return:
                    raw_path = incoming.body[0] if incoming.body else None
                    if _is_valid_request_path(raw_path, expected_prefix):
                        resolved_path = raw_path
                    else:
                        return
                    break

        target_path = resolved_path or expected_req_path
        self._close_request(target_path, timeout_s=min(0.25, self._close_timeout_s))

    def _handle_portal_response(
        self,
        method: str,
        interface: str,
        body: Any,
        *,
        used_restore_token: bool,
    ) -> dict[str, Any]:
        code, results = _parse_response_body(body)
        if code == 0:
            return results
        if code == 1:
            if used_restore_token:
                raise PortalGrantRevoked(
                    f"{interface}.{method} denied or stored grant revoked (response=1)"
                )
            raise PortalRequestCancelled(
                f"{interface}.{method} cancelled by user (response=1)",
                code="portal_user_cancelled",
            )
        if code == 2:
            raise PortalBackendError(
                f"{interface}.{method} failed in portal backend (response=2)",
                code="portal_backend_error",
                response_code=2,
            )
        raise PortalBackendError(
            f"{interface}.{method} ended with unexpected portal response (response={code})",
            code="portal_backend_error",
            response_code=code,
        )

    def _call_request(
        self,
        method: str,
        signature: str,
        body: tuple[Any, ...],
        token: str,
        *,
        interface: str = _RD_IFACE,
        session_handle: str | None = None,
        used_restore_token: bool = False,
    ) -> dict[str, Any]:
        from jeepney import DBusAddress, MatchRule, MessageType, new_method_call
        from jeepney.bus_messages import message_bus

        _check_cancel(self._cancel_event, f"portal.{method}")
        if session_handle is not None and self.is_session_closed(session_handle):
            raise PortalGrantRevoked(
                f"portal session {session_handle} closed before {method}",
                code="portal_session_closed",
            )
        raw_sender = str(getattr(self._conn, "unique_name", "") or "")
        sender = raw_sender.lstrip(":").replace(".", "_")
        if not sender or not _SENDER_TOKEN_RE.match(sender):
            raise PortalBackendError(
                "D-Bus connection reported invalid unique sender name",
                code="portal_invalid_sender",
            )
        expected_prefix = f"/org/freedesktop/portal/desktop/request/{sender}/"
        expected_req_path = f"{expected_prefix}{token}"
        expected_rule = MatchRule(type="signal", interface=_REQ_IFACE, member="Response", path=expected_req_path)

        active_rules: list[Any] = []
        buffered_responses: dict[str, Any] = {}
        try:
            add_reply = self._send_and_await_reply(
                message_bus.AddMatch(expected_rule),
                timeout_s=min(2.0, max(0.2, self._timeout_s)),
                buffered_responses=buffered_responses,
                expected_prefix=expected_prefix,
            )
            if add_reply.header.message_type == MessageType.error:
                err_name = str(add_reply.header.fields.get(4) or "")
                raise PortalBackendError(
                    f"D-Bus AddMatch failed before {interface}.{method} ({err_name or 'dbus_error'})",
                    code="portal_dbus_error",
                    dbus_error=err_name or None,
                )
            active_rules.append(expected_rule)
        except TimeoutError as exc:
            raise PortalRemoteDesktopUnavailable(
                f"D-Bus AddMatch timed out before {interface}.{method}",
                code="portal_timeout",
            ) from exc

        try:
            _check_cancel(self._cancel_event, f"portal.{method}")
            if session_handle is not None and session_handle in self._session_closed:
                raise PortalGrantRevoked(
                    f"portal session {session_handle} closed before {method}",
                    code="portal_session_closed",
                )
            addr = DBusAddress(_PORTAL_PATH, bus_name=_PORTAL_BUS, interface=interface)
            call_msg = new_method_call(addr, method, signature, body)
            serial = self._next_serial()
            self._conn.send(call_msg, serial=serial)

            method_replied = False
            actual_req_path: str | None = None
            deadline = time.monotonic() + self._timeout_s
            while True:
                try:
                    _check_cancel(self._cancel_event, f"portal.{method}")
                except (PortalRequestCancelled, CoordinationError):
                    self._cancel_inflight_request(
                        serial=serial,
                        method_replied=method_replied,
                        actual_req_path=actual_req_path,
                        expected_req_path=expected_req_path,
                        expected_prefix=expected_prefix,
                    )
                    raise

                if session_handle is not None and session_handle in self._session_closed:
                    self._cancel_inflight_request(
                        serial=serial,
                        method_replied=method_replied,
                        actual_req_path=actual_req_path,
                        expected_req_path=expected_req_path,
                        expected_prefix=expected_prefix,
                    )
                    raise PortalGrantRevoked(
                        f"portal session closed during {method} (org.freedesktop.portal.Session.Closed)",
                        code="portal_session_closed",
                    )

                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                slice_s = min(0.1, max(0.005, remaining))
                try:
                    msg = self._conn.receive(timeout=slice_s)
                except TimeoutError:
                    continue

                mtype = msg.header.message_type
                if mtype == MessageType.signal:
                    iface = msg.header.fields.get(2)
                    member = msg.header.fields.get(3)
                    sig_path = str(msg.header.fields.get(1) or "")
                    if iface == _SESSION_IFACE and member == "Closed":
                        if sig_path:
                            self._session_closed.add(sig_path)
                            if session_handle is not None and sig_path == session_handle:
                                self._cancel_inflight_request(
                                    serial=serial,
                                    method_replied=method_replied,
                                    actual_req_path=actual_req_path,
                                    expected_req_path=expected_req_path,
                                    expected_prefix=expected_prefix,
                                )
                                raise PortalGrantRevoked(
                                    f"portal session closed during {method} (org.freedesktop.portal.Session.Closed)",
                                    code="portal_session_closed",
                                )
                        continue

                    if iface == _REQ_IFACE and member == "Response":
                        if not method_replied:
                            if sig_path.startswith(expected_prefix):
                                buffered_responses.setdefault(sig_path, msg.body)
                            continue
                        if actual_req_path is not None and sig_path == actual_req_path:
                            _check_cancel(self._cancel_event, f"portal.{method}")
                            if session_handle is not None and session_handle in self._session_closed:
                                raise PortalGrantRevoked(
                                    f"portal session closed during {method} (org.freedesktop.portal.Session.Closed)",
                                    code="portal_session_closed",
                                )
                            return self._handle_portal_response(
                                method,
                                interface,
                                msg.body,
                                used_restore_token=used_restore_token,
                            )
                        continue
                    continue

                reply_serial = msg.header.fields.get(5)
                if reply_serial != serial or method_replied:
                    continue

                if mtype == MessageType.error:
                    err_name = str(msg.header.fields.get(4) or "")
                    if session_handle is not None and any(
                        tok in err_name for tok in ("AccessDenied", "NotAllowed", "UnknownObject")
                    ):
                        self._session_closed.add(session_handle)
                        raise PortalGrantRevoked(
                            f"{interface}.{method} rejected ({err_name})",
                            code="portal_session_closed" if "UnknownObject" in err_name else "portal_grant_revoked",
                            dbus_error=err_name,
                        )
                    raise PortalBackendError(
                        f"{interface}.{method} failed ({err_name or 'dbus_error'})",
                        code="portal_dbus_error",
                        dbus_error=err_name or None,
                    )

                if mtype == MessageType.method_return:
                    method_replied = True
                    raw_path = msg.body[0] if msg.body else None
                    if not _is_valid_request_path(raw_path, expected_prefix):
                        raise PortalBackendError(
                            f"{interface}.{method} returned invalid portal request path",
                            code="portal_invalid_request_path",
                        )
                    actual_req_path = raw_path
                    if actual_req_path != expected_req_path:
                        actual_rule = MatchRule(
                            type="signal",
                            interface=_REQ_IFACE,
                            member="Response",
                            path=actual_req_path,
                        )
                        try:
                            add_actual_reply = self._send_and_await_reply(
                                message_bus.AddMatch(actual_rule),
                                timeout_s=min(1.0, max(0.05, deadline - time.monotonic())),
                                buffered_responses=buffered_responses,
                                expected_prefix=expected_prefix,
                            )
                        except TimeoutError as exc:
                            self._close_request(actual_req_path)
                            raise PortalRemoteDesktopUnavailable(
                                f"D-Bus AddMatch timed out for returned path during {interface}.{method}",
                                code="portal_timeout",
                            ) from exc
                        if add_actual_reply.header.message_type == MessageType.error:
                            err_name = str(add_actual_reply.header.fields.get(4) or "")
                            self._close_request(actual_req_path)
                            raise PortalBackendError(
                                f"D-Bus AddMatch failed for returned path during {interface}.{method}",
                                code="portal_dbus_error",
                                dbus_error=err_name or None,
                            )
                        active_rules.append(actual_rule)

                    if actual_req_path in buffered_responses:
                        try:
                            _check_cancel(self._cancel_event, f"portal.{method}")
                        except (PortalRequestCancelled, CoordinationError):
                            self._close_request(actual_req_path)
                            raise
                        if session_handle is not None and session_handle in self._session_closed:
                            self._close_request(actual_req_path)
                            raise PortalGrantRevoked(
                                f"portal session closed during {method} (org.freedesktop.portal.Session.Closed)",
                                code="portal_session_closed",
                            )
                        return self._handle_portal_response(
                            method,
                            interface,
                            buffered_responses[actual_req_path],
                            used_restore_token=used_restore_token,
                        )

            self._cancel_inflight_request(
                serial=serial,
                method_replied=method_replied,
                actual_req_path=actual_req_path,
                expected_req_path=expected_req_path,
                expected_prefix=expected_prefix,
            )
            raise PortalRemoteDesktopUnavailable(
                f"{interface}.{method} timed out waiting for portal Response",
                code="portal_timeout",
            )
        finally:
            remove_deadline = time.monotonic() + min(0.25, self._close_timeout_s)
            for rule in active_rules:
                remaining_cleanup = remove_deadline - time.monotonic()
                if remaining_cleanup <= 0:
                    break
                with contextlib.suppress(Exception):
                    self._send_and_await_reply(
                        message_bus.RemoveMatch(rule),
                        timeout_s=max(0.05, remaining_cleanup),
                    )

    def _watch_session_closed(self, session_handle: str) -> None:
        from jeepney import MatchRule
        from jeepney.bus_messages import message_bus

        with contextlib.suppress(Exception):
            rule = MatchRule(type="signal", interface=_SESSION_IFACE, member="Closed", path=session_handle)
            self._send_and_await_reply(message_bus.AddMatch(rule), timeout_s=min(1.0, self._timeout_s))

    def is_session_closed(self, session_handle: str) -> bool:
        """Poll non-blockingly for ``org.freedesktop.portal.Session.Closed`` signals."""
        if session_handle in self._session_closed:
            return True
        with contextlib.suppress(Exception):
            while True:
                msg = self._conn.receive(timeout=0.0)
                self._record_signal(msg)
        return session_handle in self._session_closed

    def create_session(self) -> str:
        self._used_restore_token = False
        tok = f"fw_{uuid.uuid4().hex[:12]}"
        sess_tok = f"fws_{uuid.uuid4().hex[:12]}"
        opts = {"handle_token": ("s", tok), "session_handle_token": ("s", sess_tok)}
        res = self._call_request("CreateSession", "a{sv}", (opts,), tok, used_restore_token=False)
        handle = res.get("session_handle")
        if not isinstance(handle, str) or not _SESSION_HANDLE_RE.match(handle):
            raise PortalBackendError(
                "RemoteDesktop.CreateSession returned missing or invalid session_handle",
                code="portal_invalid_session_handle",
            )
        self._watch_session_closed(handle)
        return handle

    def select_devices(
        self, session_handle: str, *, restore_token: RedactedToken | None = None, persist_mode: int = 2
    ) -> None:
        tok = f"fw_{uuid.uuid4().hex[:12]}"
        opts: dict[str, tuple[str, Any]] = {
            "handle_token": ("s", tok),
            "types": ("u", _DEVICE_KEYBOARD | _DEVICE_POINTER),
            "persist_mode": ("u", persist_mode),
        }
        self._used_restore_token = restore_token is not None
        if restore_token is not None:
            opts["restore_token"] = ("s", restore_token.reveal())
        self._call_request(
            "SelectDevices",
            "oa{sv}",
            (session_handle, opts),
            tok,
            session_handle=session_handle,
            used_restore_token=(restore_token is not None),
        )
        if self._select_screencast_sources:
            sc_tok = f"fw_{uuid.uuid4().hex[:12]}"
            sc_opts: dict[str, tuple[str, Any]] = {
                "handle_token": ("s", sc_tok),
                "types": ("u", 1),  # MONITOR
                "multiple": ("b", True),
            }
            try:
                self._call_request(
                    "SelectSources",
                    "oa{sv}",
                    (session_handle, sc_opts),
                    sc_tok,
                    interface=_SC_IFACE,
                    session_handle=session_handle,
                    used_restore_token=False,
                )
            except (PortalRequestCancelled, PortalGrantRevoked, CoordinationError):
                raise
            except Exception as exc:
                err_name = str(getattr(exc, "dbus_error", None) or getattr(exc, "name", "") or exc)
                if "UnknownInterface" not in err_name and "UnknownMethod" not in err_name:
                    raise

    def start(self, session_handle: str, *, parent_window: str = "") -> PortalSessionInfo:
        tok = f"fw_{uuid.uuid4().hex[:12]}"
        opts = {"handle_token": ("s", tok)}
        res = self._call_request(
            "Start",
            "osa{sv}",
            (session_handle, parent_window, opts),
            tok,
            session_handle=session_handle,
            used_restore_token=self._used_restore_token,
        )
        raw_tok = res.get("restore_token")
        tok_obj = RedactedToken(raw_tok) if isinstance(raw_tok, str) and raw_tok else None
        parsed_streams = parse_portal_streams(res.get("streams") or [])
        stream_node = parsed_streams[0].node_id if parsed_streams else 0
        return PortalSessionInfo(
            session_handle=session_handle,
            devices=int(res.get("devices", 0)),
            stream_node_id=stream_node,
            restore_token=tok_obj,
            streams=parsed_streams,
        )

    def _check_dbus_session_error(self, session_handle: str, exc: Exception, stage: str) -> None:
        err_name = str(getattr(exc, "dbus_error", None) or getattr(exc, "name", "") or exc)
        if any(tok in err_name for tok in ("AccessDenied", "NotAllowed", "UnknownObject")):
            self._session_closed.add(session_handle)
            raise PortalGrantRevoked(
                f"portal session rejected {stage} ({err_name})",
                code="portal_session_closed",
                dbus_error=err_name if "." in err_name else None,
            ) from exc

    def _check_reply_error(self, session_handle: str, reply: Any, stage: str) -> None:
        from jeepney import MessageType

        if reply.header.message_type != MessageType.error:
            return
        err_name = str(reply.header.fields.get(4) or "")
        if any(tok in err_name for tok in ("AccessDenied", "NotAllowed", "UnknownObject")):
            self._session_closed.add(session_handle)
            raise PortalGrantRevoked(
                f"portal session rejected {stage} ({err_name})",
                code="portal_session_closed",
                dbus_error=err_name,
            )
        raise PortalBackendError(
            f"RemoteDesktop.{stage} failed ({err_name or 'dbus_error'})",
            code="portal_dbus_error",
            dbus_error=err_name or None,
        )

    def connect_to_eis(self, session_handle: str) -> int:
        from jeepney import DBusAddress, new_method_call

        _check_cancel(self._cancel_event, "connect_to_eis")
        if self.is_session_closed(session_handle):
            raise PortalGrantRevoked(
                "portal session closed before ConnectToEIS",
                code="portal_session_closed",
            )
        addr = DBusAddress(_PORTAL_PATH, bus_name=_PORTAL_BUS, interface=_RD_IFACE)
        try:
            reply = self._send_and_await_reply(
                new_method_call(addr, "ConnectToEIS", "oa{sv}", (session_handle, {})),
                timeout_s=self._timeout_s,
            )
            self._check_reply_error(session_handle, reply, "ConnectToEIS")
            if not reply.body:
                raise PortalEisUnavailable("RemoteDesktop.ConnectToEIS returned no file descriptor")
            fd_obj = reply.body[0]
            return fd_obj.to_raw_fd() if hasattr(fd_obj, "to_raw_fd") else int(fd_obj)
        except (PortalRequestCancelled, PortalGrantRevoked, PortalEisUnavailable, CoordinationError):
            raise
        except TimeoutError as exc:
            raise PortalRemoteDesktopUnavailable(
                "RemoteDesktop.ConnectToEIS timed out",
                code="portal_timeout",
            ) from exc
        except PortalBackendError as exc:
            raise PortalEisUnavailable(
                f"RemoteDesktop.ConnectToEIS unavailable ({exc.dbus_error or exc.code})"
            ) from exc
        except Exception as exc:
            self._check_dbus_session_error(session_handle, exc, "ConnectToEIS")
            raise PortalEisUnavailable(f"RemoteDesktop.ConnectToEIS unavailable: {type(exc).__name__}") from exc

    def notify_pointer_motion_absolute(
        self, session_handle: str, stream_node_id: int, x: float, y: float
    ) -> None:
        from jeepney import DBusAddress, new_method_call

        if self.is_session_closed(session_handle):
            raise PortalGrantRevoked("portal session closed before motion", code="portal_session_closed")
        addr = DBusAddress(_PORTAL_PATH, bus_name=_PORTAL_BUS, interface=_RD_IFACE)
        try:
            reply = self._send_and_await_reply(
                new_method_call(
                    addr, "NotifyPointerMotionAbsolute", "oa{sv}udd", (session_handle, {}, stream_node_id, x, y)
                ),
                timeout_s=2.0,
            )
            self._check_reply_error(session_handle, reply, "NotifyPointerMotionAbsolute")
        except (PortalGrantRevoked, PortalBackendError):
            raise
        except Exception as exc:
            self._check_dbus_session_error(session_handle, exc, "NotifyPointerMotionAbsolute")
            raise

    def notify_pointer_button(self, session_handle: str, button: int, state: int) -> None:
        from jeepney import DBusAddress, new_method_call

        if self.is_session_closed(session_handle):
            raise PortalGrantRevoked("portal session closed before button", code="portal_session_closed")
        addr = DBusAddress(_PORTAL_PATH, bus_name=_PORTAL_BUS, interface=_RD_IFACE)
        try:
            reply = self._send_and_await_reply(
                new_method_call(addr, "NotifyPointerButton", "oa{sv}iu", (session_handle, {}, button, state)),
                timeout_s=2.0,
            )
            self._check_reply_error(session_handle, reply, "NotifyPointerButton")
        except (PortalGrantRevoked, PortalBackendError):
            raise
        except Exception as exc:
            self._check_dbus_session_error(session_handle, exc, "NotifyPointerButton")
            raise

    def notify_keyboard_keycode(self, session_handle: str, keycode: int, state: int) -> None:
        from jeepney import DBusAddress, new_method_call

        if self.is_session_closed(session_handle):
            raise PortalGrantRevoked("portal session closed before key", code="portal_session_closed")
        addr = DBusAddress(_PORTAL_PATH, bus_name=_PORTAL_BUS, interface=_RD_IFACE)
        try:
            reply = self._send_and_await_reply(
                new_method_call(addr, "NotifyKeyboardKeycode", "oa{sv}iu", (session_handle, {}, keycode, state)),
                timeout_s=2.0,
            )
            self._check_reply_error(session_handle, reply, "NotifyKeyboardKeycode")
        except (PortalGrantRevoked, PortalBackendError):
            raise
        except Exception as exc:
            self._check_dbus_session_error(session_handle, exc, "NotifyKeyboardKeycode")
            raise

    def close(self) -> None:
        with contextlib.suppress(Exception):
            self._conn.close()

    def close_session(self, session_handle: str) -> None:
        from jeepney import DBusAddress, new_method_call

        self._session_closed.add(session_handle)
        with contextlib.suppress(Exception):
            addr = DBusAddress(session_handle, bus_name=_PORTAL_BUS, interface=_SESSION_IFACE)
            self._send_and_await_reply(
                new_method_call(addr, "Close"),
                timeout_s=min(1.0, self._close_timeout_s),
            )
        self.close()


class LibeiSenderTransport:
    """``libei.so.1`` sender transport over an EIS socket FD obtained from ``ConnectToEIS``."""

    def __init__(
        self,
        eis_fd: int,
        *,
        timeout_s: float = 3.0,
        cancel_event: threading.Event | None = None,
    ) -> None:
        self._cancel_event = cancel_event
        try:
            _check_cancel(self._cancel_event, "eis_init")
        except BaseException:
            with contextlib.suppress(OSError):
                os.close(eis_fd)
            raise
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

        # Optional libei region inspection symbols (libei >= 1.0)
        self._has_region_api = all(
            hasattr(lib, sym)
            for sym in (
                "ei_device_get_region",
                "ei_region_get_x",
                "ei_region_get_y",
                "ei_region_get_width",
                "ei_region_get_height",
                "ei_region_get_physical_scale",
            )
        )
        if self._has_region_api:
            lib.ei_device_get_region.argtypes, lib.ei_device_get_region.restype = [ptr, ctypes.c_size_t], ptr
            lib.ei_region_get_x.argtypes, lib.ei_region_get_x.restype = [ptr], c_uint
            lib.ei_region_get_y.argtypes, lib.ei_region_get_y.restype = [ptr], c_uint
            lib.ei_region_get_width.argtypes, lib.ei_region_get_width.restype = [ptr], c_uint
            lib.ei_region_get_height.argtypes, lib.ei_region_get_height.restype = [ptr], c_uint
            lib.ei_region_get_physical_scale.argtypes, lib.ei_region_get_physical_scale.restype = [ptr], c_double
            if hasattr(lib, "ei_region_get_mapping_id"):
                lib.ei_region_get_mapping_id.argtypes = [ptr]
                lib.ei_region_get_mapping_id.restype = ctypes.c_char_p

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
        self._pointer_resumed = False
        self._keyboard_resumed = False
        self._regions: tuple[EisRegion, ...] = ()
        self._seq = 1
        self._negotiate(timeout_s)

    def _read_device_regions(self, dev: ctypes.c_void_p) -> tuple[EisRegion, ...]:
        if not self._has_region_api:
            return ()
        lib = self._lib
        out: list[EisRegion] = []
        idx = 0
        while idx < 64:
            reg = lib.ei_device_get_region(dev, idx)
            if not reg:
                break
            w = float(lib.ei_region_get_width(reg))
            h = float(lib.ei_region_get_height(reg))
            if w > 0 and h > 0:
                mid: str | None = None
                if hasattr(lib, "ei_region_get_mapping_id"):
                    raw_mid = lib.ei_region_get_mapping_id(reg)
                    if raw_mid:
                        mid = raw_mid.decode("utf-8", errors="replace").strip() or None
                scale = float(lib.ei_region_get_physical_scale(reg))
                out.append(
                    EisRegion(
                        offset_x=float(lib.ei_region_get_x(reg)),
                        offset_y=float(lib.ei_region_get_y(reg)),
                        width=w,
                        height=h,
                        physical_scale=scale if math.isfinite(scale) and scale > 0 else 1.0,
                        mapping_id=mid,
                    )
                )
            idx += 1
        return tuple(out)

    def regions(self) -> tuple[EisRegion, ...]:
        return self._regions

    def _negotiate(self, timeout_s: float) -> None:
        lib = self._lib
        fd = int(lib.ei_get_fd(self._ei))
        deadline = time.monotonic() + timeout_s
        try:
            while time.monotonic() < deadline and not (self._pointer_dev is not None and self._pointer_resumed):
                _check_cancel(self._cancel_event, "eis_handshake")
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
                            if dev and lib.ei_device_has_capability(dev, _EI_DEVICE_CAP_POINTER_ABSOLUTE):
                                if self._pointer_dev is None:
                                    self._pointer_dev = lib.ei_device_ref(dev)
                                    self._regions = self._read_device_regions(self._pointer_dev)
                                elif not self._regions:
                                    self._regions = self._read_device_regions(self._pointer_dev)
                                if ev_type == _EI_EVENT_DEVICE_RESUMED and not self._pointer_resumed:
                                    lib.ei_device_start_emulating(self._pointer_dev, self._seq)
                                    self._seq += 1
                                    self._pointer_resumed = True
                            if dev and lib.ei_device_has_capability(dev, _EI_DEVICE_CAP_KEYBOARD):
                                if self._keyboard_dev is None:
                                    self._keyboard_dev = lib.ei_device_ref(dev)
                                if ev_type == _EI_EVENT_DEVICE_RESUMED and not self._keyboard_resumed:
                                    lib.ei_device_start_emulating(self._keyboard_dev, self._seq)
                                    self._seq += 1
                                    self._keyboard_resumed = True
                    finally:
                        lib.ei_event_unref(ev)
        except BaseException:
            self.close()
            raise
        if self._pointer_dev is None or not self._pointer_resumed:
            self.close()
            raise PortalEisUnavailable("EIS server did not resume an absolute pointer device before timeout")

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
        displays: Sequence[LogicalDisplay] | None = None,
        token_path: Path | None = None,
        stream_node_id: int | None = None,
        cancel_event: threading.Event | None = None,
        allow_probe_disambiguation: bool = False,
        cursor_pos_fn: Callable[[], tuple[float, float]] | None = None,
        edge_barrier_workaround: bool = False,
        revoke_token_on_denial: bool = True,
        select_screencast_sources: bool = True,
        env: Mapping[str, str] | None = None,
    ) -> None:
        self._cancel_event = cancel_event
        _check_cancel(self._cancel_event, "init")
        self._portal: PortalRemoteDesktopClient = (
            portal
            if portal is not None
            else JeepneyRemoteDesktopClient(
                cancel_event=cancel_event,
                select_screencast_sources=select_screencast_sources,
                env=env,
            )
        )
        self._extent = extent
        self._displays: tuple[LogicalDisplay, ...] = tuple(displays or ())
        self._token_path = token_path
        self._revoke_token_on_denial = revoke_token_on_denial
        self._edge_barrier_workaround = edge_barrier_workaround
        self._pointer_trace: Any = None
        self._left_down = False
        self._button_uncertain = False
        self._closed = False
        self._revoked = False
        self._last_posted: tuple[float, float] = (0.0, 0.0)
        self._last_stream_node: int | None = None
        self._eis: EisSenderTransport | None = None
        self.eis_regions: tuple[EisRegion, ...] = ()
        self.output_map: PortalOutputMap | None = None

        stored = load_restore_token(token_path) if token_path is not None else None
        self._used_stored_token = False
        self._session_handle = ""
        try:
            self._session_handle = self._portal.create_session()
            _check_cancel(self._cancel_event, "select_devices")
            self._used_stored_token = stored is not None
            self._portal.select_devices(self._session_handle, restore_token=stored)
            _check_cancel(self._cancel_event, "start")
            self._session_info = self._portal.start(self._session_handle)
            if (self._session_info.devices & _DEVICE_POINTER) == 0:
                if self._used_stored_token and self._token_path is not None and self._revoke_token_on_denial:
                    invalidate_restore_token(self._token_path)
                raise PortalGrantRevoked(
                    f"portal RemoteDesktop session granted devices={self._session_info.devices} "
                    "(pointer access denied or revoked)",
                    code="portal_pointer_not_granted",
                )
            if token_path is not None and self._session_info.restore_token is not None:
                save_restore_token(token_path, self._session_info.restore_token)

            self._stream_node_id = (
                stream_node_id if stream_node_id is not None else self._session_info.stream_node_id
            )

            try:
                _check_cancel(self._cancel_event, "connect_to_eis")
                eis_fd = self._portal.connect_to_eis(self._session_handle)
                if eis_factory is LibeiSenderTransport:
                    self._eis = eis_factory(eis_fd, cancel_event=self._cancel_event)
                else:
                    self._eis = eis_factory(eis_fd)
                regions_fn = getattr(self._eis, "regions", None)
                if callable(regions_fn):
                    self.eis_regions = tuple(regions_fn() or ())
                self.transport_mode = "eis"
                self.posted_basis = "xdg-desktop-portal RemoteDesktop ConnectToEIS/libei; not compositor delivery"
            except (PortalEisUnavailable, OSError):
                self._eis = None
                self.transport_mode = "dbus_fallback"
                self.posted_basis = (
                    "xdg-desktop-portal RemoteDesktop D-Bus NotifyPointer fallback (EIS unavailable); "
                    "not compositor delivery"
                )

            if self._session_info.streams:
                self.output_map = resolve_portal_outputs(
                    self._session_info.streams,
                    displays=self._displays,
                    eis_regions=self.eis_regions,
                    allow_probe_disambiguation=allow_probe_disambiguation,
                    probe_move_fn=lambda node, lx, ly: self._portal.notify_pointer_motion_absolute(
                        self._session_handle, node, lx, ly
                    ),
                    cursor_pos_fn=cursor_pos_fn,
                    cancel_event=self._cancel_event,
                )
                if self._extent is None:
                    self._extent = self.output_map.extent()
            elif self._eis is None and self._stream_node_id <= 0:
                raise PortalOutputMappingError(
                    "portal D-Bus NotifyPointer fallback has no mapped streams or positive stream_node_id",
                    code="portal_no_streams",
                )
        except PortalGrantRevoked:
            if self._used_stored_token and self._token_path is not None and self._revoke_token_on_denial:
                invalidate_restore_token(self._token_path)
            self._cleanup_after_init_error()
            raise
        except BaseException:
            self._cleanup_after_init_error()
            raise

    def _cleanup_after_init_error(self) -> None:
        self._closed = True
        if self._eis is not None:
            with contextlib.suppress(Exception):
                self._eis.close()
            self._eis = None
        if self._session_handle:
            with contextlib.suppress(Exception):
                self._portal.close_session(self._session_handle)
        else:
            close_fn = getattr(self._portal, "close", None)
            if callable(close_fn):
                with contextlib.suppress(Exception):
                    close_fn()

    def record_posts(self, trace: Any) -> None:
        self._pointer_trace = trace

    def _check_session_active(self, *, release_context: bool = False) -> None:
        if self._revoked:
            if release_context and self._left_down:
                self._button_uncertain = True
            raise PortalGrantRevoked("portal grant has been revoked; session closed")
        if self._closed:
            if release_context and self._left_down:
                self._button_uncertain = True
            raise LinuxPointerUnavailable("PortalRemoteDesktopPoster is closed")
        if not release_context and self._button_uncertain:
            raise PortalRemoteDesktopUnavailable(
                "portal button state is uncertain; refusing further input",
                code="portal_button_uncertain",
            )
        check_closed = getattr(self._portal, "is_session_closed", None)
        if callable(check_closed) and check_closed(self._session_handle):
            self._revoked = True
            if self._token_path is not None and self._revoke_token_on_denial:
                invalidate_restore_token(self._token_path)
            if release_context and self._left_down:
                self._button_uncertain = True
            self.close()
            raise PortalGrantRevoked(
                "portal session was closed/revoked mid-session (org.freedesktop.portal.Session.Closed)",
                code="portal_session_closed",
            )

    def _validate(self, x: float, y: float, *, release_context: bool = False) -> None:
        self._check_session_active(release_context=release_context)
        if self._extent is not None:
            logical_to_virtual_pointer(x, y, self._extent)
        if self._eis is not None:
            if self.eis_regions:
                route_eis_point(self.eis_regions, x, y)
            elif self.output_map is not None:
                self.output_map.resolve_point(x, y)
        elif self.output_map is not None:
            self.output_map.resolve_point(x, y)
        elif self._stream_node_id <= 0:
            raise PortalOutputMappingError(
                "portal D-Bus NotifyPointer fallback has no mapped stream",
                code="portal_no_streams",
            )

    def _run_traced(self, event_name: str, x: float, y: float, fn: Any) -> None:
        if self._pointer_trace is None:
            fn()
        else:
            self._pointer_trace.post(event_name, x, y, fn)

    def _send_motion(self, x: float, y: float) -> None:
        if self._eis is not None:
            if self.eis_regions:
                route_eis_point(self.eis_regions, x, y)
            self._eis.motion_absolute(x, y)
            return
        if self.output_map is not None:
            out, lx, ly = self.output_map.resolve_point(x, y)
            if (
                self._edge_barrier_workaround
                and len(self.output_map.outputs) > 1
                and self._last_stream_node is not None
                and self._last_stream_node != out.node_id
                and not self._left_down
            ):
                self._portal.notify_pointer_motion_absolute(
                    self._session_handle,
                    out.node_id,
                    out.stream_width / 2.0,
                    out.stream_height / 2.0,
                )
            self._portal.notify_pointer_motion_absolute(self._session_handle, out.node_id, lx, ly)
            self._last_stream_node = out.node_id
            return
        self._portal.notify_pointer_motion_absolute(self._session_handle, self._stream_node_id, x, y)

    def _send_button(self, pressed: bool) -> None:
        if self._eis is not None:
            self._eis.button(BTN_LEFT, pressed)
        else:
            self._portal.notify_pointer_button(self._session_handle, BTN_LEFT, 1 if pressed else 0)

    def move(self, x: float, y: float) -> None:
        _check_cancel(self._cancel_event, "move")
        self._validate(x, y)
        self._run_traced("move", x, y, lambda: self._send_motion(x, y))
        self._last_posted = (x, y)

    def down(self, x: float, y: float) -> None:
        _check_cancel(self._cancel_event, "down")
        self._validate(x, y)

        def send() -> None:
            self._send_motion(x, y)
            try:
                self._send_button(True)
            except Exception:
                self._button_uncertain = True
                raise

        self._run_traced("down", x, y, send)
        self._last_posted = (x, y)
        self._left_down = True

    def drag(self, x: float, y: float) -> None:
        _check_cancel(self._cancel_event, "drag")
        self._validate(x, y)
        self._run_traced("drag", x, y, lambda: self._send_motion(x, y))
        self._last_posted = (x, y)

    def up(self, x: float, y: float) -> None:
        self._validate(x, y, release_context=True)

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
        if self._closed or self._revoked or self._button_uncertain:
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
        if self._revoked:
            return "portal_grant_revoked"
        check_closed = getattr(self._portal, "is_session_closed", None)
        if callable(check_closed) and check_closed(self._session_handle):
            self._revoked = True
            if self._token_path is not None and self._revoke_token_on_denial:
                invalidate_restore_token(self._token_path)
            return "portal_session_closed"
        if ownership_cancelled() or (self._cancel_event is not None and self._cancel_event.is_set()):
            return "cancelled"
        return None

    def left_button_down(self) -> bool:
        if self._button_uncertain:
            raise RuntimeError("button_state_unreadable: portal button state unknown after failed press/release")
        return self._left_down

    def close(self) -> None:
        if self._closed:
            return
        try:
            if self._left_down and not self._revoked and not self._button_uncertain:
                with contextlib.suppress(Exception):
                    self._send_button(False)
                self._left_down = False
        finally:
            self._closed = True
            if self._eis is not None:
                with contextlib.suppress(Exception):
                    self._eis.close()
                self._eis = None
            if self._session_handle:
                with contextlib.suppress(Exception):
                    self._portal.close_session(self._session_handle)

    def __del__(self) -> None:
        with contextlib.suppress(Exception):
            self.close()
