"""Native Wayland Hyprland + AT-SPI vertical for LibreOffice Writer (WLB2).

Binds a LibreOffice Writer document across three independent identity layers:
1. Hyprland compositor identity (attested Unix peer + instance signature + full
   canonical compositor window address + active workspace/focus/overlay checks,
   with ``xwayland is False`` and never representing synthetic handles as XIDs);
2. Process identity (verified ``soffice.bin`` incarnation and UID);
3. Accessible-document identity (AT-SPI bus ID, unique owner PID, full object
   ancestry from application -> frame -> document -> paragraphs).

Provides exact multi-paragraph readback and guarded, authorized single-write
scratch editing with explicit ambiguity, workspace, focus, overlay, modal, and
non-scratch refusals. Never retries or falls back after an uncertain write.
"""

from __future__ import annotations

import json
import os
import re
import socket
import stat
import struct
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from jevdual import linux_ax, linux_guards, linux_pointer
from jevdual.ax import AXError
from jevdual.coordination import CoordinationError, checkpoint

_HEX_ADDR_RE = re.compile(r"^0x[0-9a-fA-F]+$")
_WRITER_CLASSES = frozenset({"libreoffice-writer", "org.libreoffice.libreoffice.writer"})
_WRITER_TITLE_SUFFIXES = (" - LibreOffice Writer", " \u2014 LibreOffice Writer")
_WRITER_TITLE_SUFFIX = _WRITER_TITLE_SUFFIXES[0]
_WRITER_DOC_ROLES = frozenset({"document text", "document frame"})
_MODAL_ROLES = frozenset({"dialog", "alert", "file chooser"})
_RECOVERY_TOKENS = ("document recovery", "recovery", "recover")
_LOCK_OVERLAY_TOKENS = ("hyprlock", "swaylock", "gtklock", "lock")
_MAX_TEXT = linux_ax._MAX_TEXT
_MAX_PARAGRAPHS = 2048
# Native GTK Writer exposes thousands of menu items even with one line of text.
_MAX_FRAME_NODES = 4096
_DEFAULT_DEADLINE_S = 10.0

# AT-SPI 2.52 StateType bits (verified on Ubuntu 24.04 at-spi2-core 2.52; bit 0 is INVALID)
_STATE_ACTIVE = 1 << 1
_STATE_EDITABLE = 1 << 7
_STATE_ENABLED = 1 << 8
_STATE_FOCUSABLE = 1 << 11
_STATE_FOCUSED = 1 << 12
_STATE_SENSITIVE = 1 << 24
_WRITABLE_BITS = _STATE_EDITABLE | _STATE_ENABLED | _STATE_SENSITIVE


def _writer_exact_titles(document_name: str) -> frozenset[str]:
    """Exact LibreOffice Writer window titles for ``document_name`` (ASCII hyphen or U+2014 em dash)."""
    return frozenset(
        f"{prefix}{document_name}{suffix}"
        for prefix in ("", "*")
        for suffix in _WRITER_TITLE_SUFFIXES
    )


class WaylandWriterRefusal(ValueError):
    """Typed refusal raised when Wayland LibreOffice Writer prerequisites fail."""

    def __init__(self, code: str, reason: str, *, details: dict[str, Any] | None = None) -> None:
        self.code = code
        self.reason = reason
        self.details = dict(details or {})
        super().__init__(f"{code}: {reason}")


@dataclass(frozen=True)
class HyprlandWindowHandle:
    """Tagged native Wayland Hyprland window handle; never coerced to an X11 XID."""

    compositor_instance: str
    compositor_pid: int | None
    address: str
    stable_id: str
    monitor_id: int
    workspace_id: int
    bounds: tuple[float, float, float, float]
    title: str
    app_class: str
    backend: Literal["hyprland_wayland"] = "hyprland_wayland"
    xwayland: Literal[False] = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "backend": self.backend,
            "compositor_instance": self.compositor_instance,
            "compositor_pid": self.compositor_pid,
            "address": self.address,
            "stable_id": self.stable_id,
            "monitor_id": self.monitor_id,
            "workspace_id": self.workspace_id,
            "bounds": list(self.bounds),
            "title": self.title,
            "app_class": self.app_class,
            "xwayland": self.xwayland,
        }


@dataclass(frozen=True)
class WriterProcessIdentity:
    """Verified LibreOffice process incarnation owned by the current user."""

    pid: int
    start: str
    executable: str
    name: str
    uid: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "pid": self.pid,
            "start": self.start,
            "executable": self.executable,
            "name": self.name,
            "uid": self.uid,
        }


_Ref = tuple[str, str]


@dataclass(frozen=True)
class _HiddenPanel:
    slot: _Ref
    filler: _Ref | None = None
    toggle: _Ref | None = None


@dataclass(frozen=True)
class WriterDocumentIdentity:
    """Verified AT-SPI document ancestry bound to the compositor window and process."""

    bus_identity: str
    toolkit_name: str | None
    app_ref: tuple[str, str]
    frame_ref: tuple[str, str]
    frame_title: str
    document_ref: tuple[str, str]
    document_role: str
    document_chain: tuple[tuple[str, str], ...]
    hidden_panels: tuple[_HiddenPanel, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "bus_identity": self.bus_identity,
            "toolkit_name": self.toolkit_name,
            "app_ref": list(self.app_ref),
            "frame_ref": list(self.frame_ref),
            "frame_title": self.frame_title,
            "document_ref": list(self.document_ref),
            "document_role": self.document_role,
            "document_chain": [list(ref) for ref in self.document_chain],
        }


@dataclass(frozen=True)
class WriterBinding:
    """Three-way compositor + process + accessible-document binding for LibreOffice Writer."""

    handle: HyprlandWindowHandle
    process: WriterProcessIdentity
    document: WriterDocumentIdentity
    binding_basis: str = "hyprland_wayland_compositor_process_atspi_document"

    def to_dict(self) -> dict[str, Any]:
        return {
            "binding_basis": self.binding_basis,
            "handle": self.handle.to_dict(),
            "process": self.process.to_dict(),
            "document": self.document.to_dict(),
        }


@dataclass(frozen=True)
class WriterParagraph:
    """One exact AT-SPI paragraph inside a bound LibreOffice Writer document."""

    index: int
    ref: tuple[str, str]
    text: str
    char_count: int
    editable: bool
    focused: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "ref": list(self.ref),
            "text": self.text,
            "char_count": self.char_count,
            "editable": self.editable,
            "focused": self.focused,
        }


@dataclass(frozen=True)
class WriterDocumentReadback:
    """Exact multi-paragraph AT-SPI readback of a bound Writer document."""

    binding: WriterBinding
    paragraphs: tuple[WriterParagraph, ...]
    full_text: str
    total_chars: int
    complete: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "complete": self.complete,
            "paragraph_count": len(self.paragraphs),
            "total_chars": self.total_chars,
            "full_text": self.full_text,
            "paragraphs": [p.to_dict() for p in self.paragraphs],
            "binding": self.binding.to_dict(),
        }


@dataclass(frozen=True)
class WriterScratchAuthorization:
    """Explicit authorization and scratch-document scope required before any mutation."""

    authorized: bool
    scratch_document_name: str
    expect_text: str
    paragraph_index: int = 0
    allowed_scratch_dir: Path | None = None
    document_path: Path | None = None


@dataclass(frozen=True)
class WriterEditResult:
    """Structured single-write outcome with independent exact readback evidence."""

    operation: Literal["append", "replace"]
    outcome: Literal["confirmed", "partial", "refused", "unknown"]
    dispatched: bool
    delivery_status: Literal["not_sent", "sent", "unknown"]
    paragraph_index: int
    before_text: str | None
    after_text: str | None
    expected_text: str | None
    readback_matches: bool
    code: str | None
    detail: str
    handle: HyprlandWindowHandle

    def to_dict(self) -> dict[str, Any]:
        return {
            "operation": self.operation,
            "outcome": self.outcome,
            "dispatched": self.dispatched,
            "delivery_status": self.delivery_status,
            "paragraph_index": self.paragraph_index,
            "before_text": self.before_text,
            "after_text": self.after_text,
            "expected_text": self.expected_text,
            "readback_matches": self.readback_matches,
            "code": self.code,
            "detail": self.detail,
            "handle": self.handle.to_dict(),
        }


@dataclass(frozen=True)
class HyprlandSnapshot:
    """Fresh compositor snapshot across clients, monitors, active window, overlays, and lock state."""

    instance: str
    compositor_pid: int | None
    clients: tuple[linux_guards.HyprClient, ...]
    active_workspaces: dict[int, int]
    active_address: str | None
    overlay_layers: tuple[linux_guards.HyprLayerSurface, ...]
    locked: bool | None = None


def _canonical_address(raw: str) -> str:
    cleaned = raw.strip()
    if not _HEX_ADDR_RE.fullmatch(cleaned):
        raise WaylandWriterRefusal("invalid_compositor_address", f"invalid Hyprland address {raw!r}")
    return cleaned.lower()


def _peer_pid_uid(sock: socket.socket) -> tuple[int, int] | None:
    """Read Linux ``SO_PEERCRED`` ``(pid, uid)`` on an ``AF_UNIX`` socket, or ``None`` off-Linux."""
    so_peercred = getattr(socket, "SO_PEERCRED", None)
    if so_peercred is None or sys.platform != "linux":
        return None
    raw = sock.getsockopt(socket.SOL_SOCKET, so_peercred, struct.calcsize("3i"))
    pid, uid, _gid = struct.unpack("3i", raw)
    return int(pid), int(uid)


def _attest_hyprland_peer(hypr_socket: Path, *, env: dict[str, str] | None = None) -> int | None:
    """Verify Hyprland IPC peer UID matches current user and agrees with ``WAYLAND_DISPLAY`` peer."""
    if sys.platform != "linux":
        return None
    source = os.environ if env is None else env
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as ipc:
        ipc.settimeout(1.5)
        ipc.connect(str(hypr_socket))
        cred = _peer_pid_uid(ipc)
    if cred is None:
        return None
    ipc_pid, ipc_uid = cred
    if ipc_uid != os.getuid():
        raise WaylandWriterRefusal(
            "compositor_peer_mismatch",
            f"Hyprland IPC peer uid {ipc_uid} does not match current user {os.getuid()}",
        )
    wl_disp = source.get("WAYLAND_DISPLAY", "").strip()
    rt = source.get("XDG_RUNTIME_DIR", "").strip()
    if wl_disp and rt:
        wl_path = Path(wl_disp) if Path(wl_disp).is_absolute() else Path(rt) / wl_disp
        if wl_path.exists():
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as wl:
                wl.settimeout(1.5)
                wl.connect(str(wl_path))
                wl_cred = _peer_pid_uid(wl)
            if wl_cred is not None and wl_cred != (ipc_pid, ipc_uid):
                raise WaylandWriterRefusal(
                    "compositor_peer_mismatch",
                    f"Hyprland IPC peer {cred} disagrees with WAYLAND_DISPLAY peer {wl_cred}",
                )
    return ipc_pid


def _default_hyprland_snapshot(
    *,
    socket_path: Path | None = None,
    env: dict[str, str] | None = None,
) -> HyprlandSnapshot:
    source = os.environ if env is None else env
    sock = socket_path if socket_path is not None else linux_pointer.hyprland_socket_path(source)
    if sock is None:
        raise WaylandWriterRefusal("compositor_unavailable", "Hyprland IPC socket is unavailable")
    instance = source.get("HYPRLAND_INSTANCE_SIGNATURE", "").strip() or sock.parent.name
    if not instance or "/" in instance or instance in (".", ".."):
        raise WaylandWriterRefusal("compositor_unavailable", "invalid Hyprland instance signature")
    comp_pid = _attest_hyprland_peer(sock, env=source)
    try:
        clients = tuple(
            linux_guards.parse_hyprland_clients(linux_pointer.hyprland_ipc_query("j/clients", socket_path=sock))
        )
        monitors_raw = linux_pointer.hyprland_ipc_query("j/monitors", socket_path=sock)
        active_ws = linux_guards.active_workspace_ids_by_monitor(monitors_raw)
        active_raw = json.loads(linux_pointer.hyprland_ipc_query("j/activewindow", socket_path=sock))
        active_addr = (
            _canonical_address(str(active_raw["address"]))
            if isinstance(active_raw, dict) and isinstance(active_raw.get("address"), str) and active_raw["address"]
            else None
        )
        layers = tuple(
            linux_guards.parse_hyprland_overlay_layers(linux_pointer.hyprland_ipc_query("j/layers", socket_path=sock))
        )
    except (OSError, ValueError, TypeError, linux_pointer.LinuxPointerUnavailable) as exc:
        raise WaylandWriterRefusal("compositor_unavailable", f"Hyprland IPC query failed: {exc}") from exc
    locked: bool | None = None
    try:
        locked_raw = json.loads(linux_pointer.hyprland_ipc_query("j/locked", socket_path=sock))
        if isinstance(locked_raw, dict) and isinstance(locked_raw.get("locked"), bool):
            locked = locked_raw["locked"]
    except (OSError, ValueError, TypeError, linux_pointer.LinuxPointerUnavailable):
        locked = None
    return HyprlandSnapshot(
        instance=instance,
        compositor_pid=comp_pid,
        clients=clients,
        active_workspaces=active_ws,
        active_address=active_addr,
        overlay_layers=layers,
        locked=locked,
    )


def _default_process_identity(pid: int) -> WriterProcessIdentity:
    import psutil

    if type(pid) is not int or pid <= 0:
        raise WaylandWriterRefusal("process_identity_lost", f"invalid pid {pid!r}")
    try:
        proc = psutil.Process(pid)
        with proc.oneshot():
            ident = WriterProcessIdentity(
                pid=pid,
                start=proc.create_time().hex(),
                executable=proc.exe(),
                name=proc.name(),
                uid=proc.uids().effective,
            )
    except (psutil.Error, OSError) as exc:
        raise WaylandWriterRefusal(
            "process_identity_lost", f"LibreOffice process {pid} identity is unavailable"
        ) from exc
    return _qualify_writer_process(ident)


def _qualify_writer_process(ident: WriterProcessIdentity) -> WriterProcessIdentity:
    exe_base = Path(ident.executable).name.casefold() if ident.executable else ""
    name_cf = ident.name.strip().casefold()
    if ident.uid != os.getuid():
        raise WaylandWriterRefusal(
            "process_unqualified",
            f"LibreOffice process {ident.pid} is owned by uid {ident.uid}, not {os.getuid()}",
        )
    if exe_base != "soffice.bin" and name_cf != "soffice.bin":
        raise WaylandWriterRefusal(
            "process_unqualified",
            f"process {ident.pid} ({ident.name!r}, {ident.executable!r}) is not LibreOffice soffice.bin",
        )
    if not ident.start:
        raise WaylandWriterRefusal("process_identity_lost", f"process {ident.pid} missing start incarnation")
    return ident


def _is_writer_client(client: linux_guards.HyprClient, *, desktop_dirs: Sequence[Path] | None = None) -> bool:
    cls_cf = client.app_class.strip().casefold()
    if cls_cf in _WRITER_CLASSES:
        return True
    ident = linux_guards.resolve_hyprland_app_identity(
        client.app_class,
        initial_class=client.initial_class,
        dirs=desktop_dirs,
    )
    resolved_name = str(ident.get("name") or "").strip().casefold()
    resolved_bundle = str(ident.get("bundle_id") or "").strip().casefold()
    return resolved_name == "libreoffice writer" or resolved_bundle in _WRITER_CLASSES


def _overlay_blocking_window(
    bounds: tuple[float, float, float, float],
    overlays: Sequence[linux_guards.HyprLayerSurface],
) -> linux_guards.HyprLayerSurface | None:
    wx, wy, ww, wh = bounds
    for layer in overlays:
        if any(tok in layer.namespace.casefold() for tok in _LOCK_OVERLAY_TOKENS):
            return layer
        if min(wx + ww, layer.x + layer.width) > max(wx, layer.x) and min(
            wy + wh, layer.y + layer.height
        ) > max(wy, layer.y):
            return layer
    return None


def _check_compositor_guards(
    snapshot: HyprlandSnapshot,
    client: linux_guards.HyprClient,
    *,
    require_active_workspace: bool,
    require_focus: bool,
) -> None:
    if snapshot.locked is True:
        raise WaylandWriterRefusal("desktop_locked", "Hyprland session is locked")
    for layer in snapshot.overlay_layers:
        if any(tok in layer.namespace.casefold() for tok in _LOCK_OVERLAY_TOKENS):
            raise WaylandWriterRefusal(
                "desktop_locked", f"blocking lock overlay {layer.namespace!r} is active"
            )
    if client.xwayland is True:
        raise WaylandWriterRefusal(
            "not_native_wayland",
            f"LibreOffice Writer window {client.address} is XWayland; use legacy X11 route",
        )
    if client.xwayland is not False:
        raise WaylandWriterRefusal(
            "wayland_provenance_unknown",
            f"Hyprland did not prove xwayland=false for window {client.address}",
        )
    if not client.mapped or client.hidden:
        raise WaylandWriterRefusal("window_missing", f"Writer window {client.address} is not mapped/visible")
    if client.workspace_id is None:
        raise WaylandWriterRefusal(
            "window_not_on_active_workspace",
            f"Writer window {client.address} has no verifiable workspace id",
        )
    if require_active_workspace:
        active_on_mon = snapshot.active_workspaces.get(client.monitor)
        if active_on_mon is None or active_on_mon != client.workspace_id:
            raise WaylandWriterRefusal(
                "window_not_on_active_workspace",
                f"Writer window {client.address} is on workspace {client.workspace_id}, "
                f"but monitor {client.monitor} active workspace is {active_on_mon}",
            )
    if require_focus:
        addr = _canonical_address(client.address)
        if snapshot.active_address is None or snapshot.active_address != addr:
            raise WaylandWriterRefusal(
                "window_not_focused",
                f"Writer window {addr} is not focused (active window is {snapshot.active_address!r})",
            )
        blocking = _overlay_blocking_window(client.bounds, snapshot.overlay_layers)
        if blocking is not None:
            raise WaylandWriterRefusal(
                "overlay_blocking",
                f"blocking overlay layer {blocking.namespace!r} covers Writer window {addr}",
            )


def _select_writer_client(
    snapshot: HyprlandSnapshot,
    *,
    address: str | None = None,
    title_contains: str | None = None,
    document_name: str | None = None,
    desktop_dirs: Sequence[Path] | None = None,
) -> linux_guards.HyprClient:
    candidates = [
        c
        for c in snapshot.clients
        if c.mapped and not c.hidden and _is_writer_client(c, desktop_dirs=desktop_dirs)
    ]
    if address is not None:
        want = _canonical_address(address)
        candidates = [c for c in candidates if _canonical_address(c.address) == want]
    if document_name is not None:
        exact_titles = _writer_exact_titles(document_name)
        candidates = [c for c in candidates if c.title.strip() in exact_titles]
    if title_contains:
        needle = title_contains.casefold()
        candidates = [c for c in candidates if needle in c.title.casefold()]
    if not candidates:
        raise WaylandWriterRefusal(
            "no_writer_window",
            "no mapped native Wayland LibreOffice Writer window matches the requested selector",
        )
    if len(candidates) > 1:
        addrs = [c.address for c in candidates]
        raise WaylandWriterRefusal(
            "window_ambiguous",
            f"{len(candidates)} LibreOffice Writer windows match ({', '.join(addrs)}); "
            "disambiguate by explicit Hyprland address or document name",
            details={"addresses": addrs},
        )
    return candidates[0]


def _atspi_name(bus: Any, ref: tuple[str, str]) -> str:
    raw = bus.prop(ref, linux_ax._ACCESSIBLE, "Name")
    if not isinstance(raw, str) or len(raw) > 8192:
        raise WaylandWriterRefusal("atspi_invalid_reply", f"accessible Name unavailable for {ref}")
    return raw


def _atspi_interfaces(bus: Any, ref: tuple[str, str]) -> frozenset[str]:
    raw = bus.call(ref, linux_ax._ACCESSIBLE, "GetInterfaces")[0]
    if not isinstance(raw, (tuple, list)) or any(not isinstance(x, str) for x in raw):
        raise WaylandWriterRefusal("atspi_invalid_reply", f"accessible interfaces unavailable for {ref}")
    return frozenset(raw)


def _check_no_modal_or_recovery_dialogs(bus: Any, app_ref: tuple[str, str], pid: int) -> None:
    for child in bus.children(app_ref):
        ref = bus.unique(child, pid)
        role = linux_ax._role(bus, ref)
        name = _atspi_name(bus, ref)
        name_cf = name.casefold()
        if role in _MODAL_ROLES or any(tok in name_cf for tok in _RECOVERY_TOKENS):
            raise WaylandWriterRefusal(
                "recovery_or_modal_dialog_present",
                f"blocking LibreOffice dialog ({role}: {name[:80]!r}) is open on pid {pid}",
            )


def _frame_geometry_compatible(bus: Any, frame_ref: tuple[str, str], bounds: tuple[float, float, float, float]) -> bool:
    """Verify optional AT-SPI frame extents do not contradict Hyprland logical window size.

    On native Wayland, GTK3/Qt top-level screen coordinates are often surface-relative
    ``(0, 0, w, h)`` rather than global desktop coordinates, so we compare dimensions within
    decoration tolerance when extents are reported and positive.
    """
    try:
        frame = linux_ax._frame(bus, frame_ref)
    except AXError:
        return True
    _, _, bw, bh = bounds
    return abs(float(frame.w) - bw) <= 64.0 and abs(float(frame.h) - bh) <= 96.0


def _hidden_panels(bus: Any, pid: int, frame: _Ref, toolkit: str | None) -> tuple[_HiddenPanel, ...]:
    """Pin inactive GTK menu slots reported as modal under the frame.

    Newer Writer exports one empty filler under each closed menu and
    points the slot back at its unshown toggle. A real dialog, shown
    child, different owner or an opened toggle is never such a slot.
    """
    panels: list[_HiddenPanel] = []
    toggles: set[_Ref] = set()
    base = _STATE_ENABLED | _STATE_SENSITIVE
    visible = 1 << 30

    def require(condition: bool) -> None:
        if not condition:
            raise WaylandWriterRefusal("recovery_or_modal_dialog_present", "unverified panel in Writer frame")

    for child in bus.children(frame):
        slot = bus.unique(child, pid)
        role, state = linux_ax._role(bus, slot), linux_ax._state(bus, slot)
        require(role not in _MODAL_ROLES)
        if not state & linux_ax._MODAL:
            continue
        require(role == "panel" and slot[0] == frame[0] and state == base | linux_ax._MODAL)
        children = bus.children(slot)
        if not children:
            panels.append(_HiddenPanel(slot))
            continue
        require(toolkit == "gtk" and len(children) == 1 and len(toggles) < 32)
        require(linux_ax._frame(bus, slot) == linux_ax.Frame(-(2**31), -(2**31), 1, 1)
                and _atspi_name(bus, slot) == ""
                and bus.call(slot, linux_ax._ACCESSIBLE, "GetIndexInParent") == (-1,))
        filler = bus.unique(children[0], pid)
        toggle = bus.unique(bus.prop(slot, linux_ax._ACCESSIBLE, "Parent"), pid)
        require(filler[0] == toggle[0] == slot[0] and toggle not in toggles)
        require(linux_ax._role(bus, filler) == "filler" and not bus.children(filler)
                and linux_ax._state(bus, filler) == base | visible | (1 << 29)
                and bus.unique(bus.prop(filler, linux_ax._ACCESSIBLE, "Parent"), pid) == slot)
        require(linux_ax._role(bus, toggle).replace(" ", "-") == "toggle-button" and not bus.children(toggle)
                and linux_ax._state(bus, toggle) == base | visible | _STATE_FOCUSABLE)
        toggles.add(toggle)
        panels.append(_HiddenPanel(slot, filler, toggle))
    return tuple(panels)


def _locate_writer_document(
    bus: Any,
    pid: int,
    handle: HyprlandWindowHandle,
) -> WriterDocumentIdentity:
    registry = bus.unique(linux_ax._ROOT)
    apps: list[tuple[str, str]] = []
    for item in bus.children(registry):
        ref = bus.unique(item)
        actual = bus.call(
            linux_ax._DBUS, "org.freedesktop.DBus", "GetConnectionUnixProcessID", "s", (ref[0],)
        )[0]
        if actual == pid:
            apps.append(ref)
    if not apps:
        raise WaylandWriterRefusal(
            "atspi_app_missing", f"no AT-SPI application found for LibreOffice pid {pid}"
        )
    if len(apps) > 1:
        raise WaylandWriterRefusal(
            "atspi_app_ambiguous", f"{len(apps)} AT-SPI applications claim LibreOffice pid {pid}"
        )
    app_ref = apps[0]
    _check_no_modal_or_recovery_dialogs(bus, app_ref, pid)
    toolkit_name = linux_ax._toolkit_name(bus, app_ref)

    want_title = handle.title.strip()
    if not want_title:
        raise WaylandWriterRefusal(
            "window_title_missing",
            f"Hyprland Writer window {handle.address} has an empty title; cannot join AT-SPI frame",
        )
    matching_frames: list[tuple[tuple[str, str], str]] = []
    for item in bus.children(app_ref):
        ref = bus.unique(item, pid)
        linux_ax._state(bus, ref)
        if linux_ax._role(bus, ref) != "frame":
            continue
        title = _atspi_name(bus, ref).strip()
        if title == want_title and _frame_geometry_compatible(bus, ref, handle.bounds):
            matching_frames.append((ref, title))
    if not matching_frames:
        raise WaylandWriterRefusal(
            "atspi_window_missing",
            f"no AT-SPI frame matches LibreOffice Writer window {handle.address} titled {want_title!r}",
        )
    if len(matching_frames) > 1:
        raise WaylandWriterRefusal(
            "atspi_window_ambiguous",
            f"{len(matching_frames)} AT-SPI frames match title {want_title!r} on pid {pid}",
        )
    frame_ref, frame_title = matching_frames[0]
    panels = _hidden_panels(bus, pid, frame_ref, toolkit_name)
    slots = {panel.slot for panel in panels}

    # Walk bounded AT-SPI subtree inside the bound frame to locate the unique Writer document node.
    stack: list[tuple[tuple[str, str], tuple[tuple[str, str], ...]]] = [(frame_ref, (app_ref, frame_ref))]
    seen: set[tuple[str, str]] = set()
    docs: list[tuple[tuple[str, str], str, tuple[tuple[str, str], ...]]] = []
    while stack:
        ref, chain = stack.pop()
        if ref in seen or len(chain) > linux_ax._MAX_DEPTH or len(seen) >= _MAX_FRAME_NODES:
            raise WaylandWriterRefusal(
                "atspi_tree_incomplete", "LibreOffice AT-SPI tree is cyclic or exceeded traversal bounds"
            )
        seen.add(ref)
        if len(seen) % 64 == 0:
            checkpoint()
        state = linux_ax._state(bus, ref)
        role = linux_ax._role(bus, ref)
        if role in _MODAL_ROLES or (state & linux_ax._MODAL and (len(chain) != 3 or ref not in slots)):
            raise WaylandWriterRefusal("recovery_or_modal_dialog_present", "unexpected modal in Writer frame")
        if role in _WRITER_DOC_ROLES:
            docs.append((ref, role, chain))
            continue
        children = bus.children(ref)
        if len(seen) + len(stack) + len(children) > _MAX_FRAME_NODES:
            raise WaylandWriterRefusal("atspi_tree_incomplete", "Writer frame exceeds the node limit")
        for child in children:
            child_ref = bus.unique(child, pid)
            stack.append((child_ref, (*chain, child_ref)))
    if not docs:
        raise WaylandWriterRefusal(
            "document_missing",
            f"bound LibreOffice Writer frame {frame_title!r} exposes no accessible document container",
        )
    if len(docs) > 1:
        raise WaylandWriterRefusal(
            "document_ambiguous",
            f"bound LibreOffice Writer frame {frame_title!r} exposes {len(docs)} accessible document nodes",
        )
    doc_ref, doc_role, doc_chain = docs[0]
    _validate_ancestry_chain(bus, doc_chain, pid)
    return WriterDocumentIdentity(
        bus_identity=bus.identity,
        toolkit_name=toolkit_name,
        app_ref=app_ref,
        frame_ref=frame_ref,
        frame_title=frame_title,
        document_ref=doc_ref,
        document_role=doc_role,
        document_chain=doc_chain,
        hidden_panels=panels,
    )


def _validate_ancestry_chain(bus: Any, chain: Sequence[tuple[str, str]], pid: int) -> None:
    for idx, ref in enumerate(chain):
        if bus.unique(ref, pid) != ref:
            raise WaylandWriterRefusal("atspi_identity_lost", f"AT-SPI owner changed for {ref}")
        linux_ax._state(bus, ref)
        if idx > 0:
            parent = bus.unique(bus.prop(ref, linux_ax._ACCESSIBLE, "Parent"), pid)
            if parent != chain[idx - 1]:
                raise WaylandWriterRefusal("atspi_identity_lost", f"AT-SPI parent changed for {ref}")
            siblings = [bus.unique(c, pid) for c in bus.children(parent)]
            if siblings.count(ref) != 1:
                raise WaylandWriterRefusal(
                    "atspi_identity_lost", f"AT-SPI node {ref} is no longer a unique child of its parent"
                )


def _read_exact_node_text(bus: Any, ref: tuple[str, str]) -> tuple[str, int]:
    count = bus.prop(ref, linux_ax._TEXT, "CharacterCount")
    if type(count) is not int or not 0 <= count <= _MAX_TEXT:
        raise WaylandWriterRefusal(
            "value_incomplete", f"paragraph CharacterCount {count!r} is invalid or exceeds {_MAX_TEXT}"
        )
    text = bus.call(ref, linux_ax._TEXT, "GetText", "ii", (0, count))[0]
    after = bus.prop(ref, linux_ax._TEXT, "CharacterCount")
    if not isinstance(text, str) or after != count:
        raise WaylandWriterRefusal(
            "value_incomplete", "paragraph text changed or returned non-string during readback"
        )
    if len(text) != count:
        raise WaylandWriterRefusal(
            "text_count_mismatch",
            f"AT-SPI CharacterCount ({count}) disagrees with Python codepoint length ({len(text)}); "
            "refusing unqualified offset/count conversion",
        )
    return text, count


def _gtk_focused_paragraph(
    bus: Any, doc: WriterDocumentIdentity, pid: int, paragraph: tuple[str, str], state: int
) -> bool:
    """Qualify the native GTK tree where the two text nodes omit SENSITIVE.

    This case requires a visible, actively focused single paragraph and
    a matching editable document. The frame and panels must be sensitive.
    """
    visible = (1 << 25) | (1 << 30) | _STATE_ENABLED
    editable = visible | _STATE_EDITABLE
    focused = editable | _STATE_FOCUSABLE | _STATE_FOCUSED
    chain = (*doc.document_chain, paragraph)
    if (doc.toolkit_name != "gtk" or state & focused != focused or state & linux_ax._MODAL
            or len(chain) != len(linux_ax._WRITER_ROLES)
            or any(ref[0] != doc.app_ref[0] for ref in chain)
            or linux_ax._toolkit_name(bus, doc.app_ref) != "gtk"
            or tuple(linux_ax._role(bus, node) for node in chain) != linux_ax._WRITER_ROLES
            or bus.children(paragraph)):
        return False
    # Require the chain to still be unique and attached to the sole top-level
    # frame. Inactive GTK menu popovers are empty, off-screen panel slots.
    if (linux_ax._application(bus, pid) != doc.app_ref
            or [bus.unique(v, pid) for v in bus.children(doc.app_ref)] != [doc.frame_ref]):
        return False
    for node in chain[1:-1]:
        flags = linux_ax._state(bus, node)
        required = editable if node == doc.document_ref else visible | _STATE_SENSITIVE
        if node == doc.frame_ref:
            required |= _STATE_ACTIVE
        if flags & required != required or flags & linux_ax._MODAL:
            return False
        for child in bus.children(node):
            ref = bus.unique(child, pid)
            bits = linux_ax._state(bus, ref)
            role = linux_ax._role(bus, ref)
            if role in _MODAL_ROLES:
                return False
            if bits & linux_ax._MODAL and (
                node != doc.frame_ref or not any(panel.slot == ref for panel in doc.hidden_panels)
            ):
                return False
    return True


def _read_paragraphs(
    bus: Any,
    doc: WriterDocumentIdentity,
    pid: int,
) -> tuple[WriterParagraph, ...]:
    children = bus.children(doc.document_ref)
    if len(children) > _MAX_PARAGRAPHS:
        raise WaylandWriterRefusal(
            "document_too_large", f"Writer document has {len(children)} children (limit {_MAX_PARAGRAPHS})"
        )
    paragraphs: list[WriterParagraph] = []
    total_chars = 0
    for child in children:
        ref = bus.unique(child, pid)
        state = linux_ax._state(bus, ref)
        role = linux_ax._role(bus, ref)
        if role != "paragraph" or any(item.ref == ref for item in paragraphs):
            raise WaylandWriterRefusal("document_incomplete", "unknown or repeated Writer document child")
        parent = bus.unique(bus.prop(ref, linux_ax._ACCESSIBLE, "Parent"), pid)
        if parent != doc.document_ref:
            raise WaylandWriterRefusal("atspi_identity_lost", f"paragraph {ref} parent mismatch")
        ifaces = _atspi_interfaces(bus, ref)
        if linux_ax._TEXT not in ifaces:
            raise WaylandWriterRefusal("text_unavailable", f"paragraph {ref} does not implement AT-SPI Text")
        text, count = _read_exact_node_text(bus, ref)
        total_chars += count
        if total_chars > _MAX_TEXT:
            raise WaylandWriterRefusal(
                "value_incomplete", f"Writer document total text exceeds {_MAX_TEXT} characters"
            )
        editable = linux_ax._EDITABLE in ifaces and (
            (state & _WRITABLE_BITS) == _WRITABLE_BITS or
            (len(children) == 1 and _gtk_focused_paragraph(bus, doc, pid, ref, state))
        )
        focused = bool(state & _STATE_FOCUSED)
        paragraphs.append(
            WriterParagraph(
                index=len(paragraphs),
                ref=ref,
                text=text,
                char_count=count,
                editable=editable,
                focused=focused,
            )
        )
    if not paragraphs:
        raise WaylandWriterRefusal(
            "document_missing", "bound LibreOffice Writer document contains no readable paragraphs"
        )
    return tuple(paragraphs)


def _revalidate_compositor_and_process(
    binding: WriterBinding,
    *,
    require_active_workspace: bool,
    require_focus: bool,
    hypr_snapshot_fn: Callable[[], HyprlandSnapshot],
    process_identity_fn: Callable[[int], WriterProcessIdentity],
    desktop_dirs: Sequence[Path] | None = None,
) -> HyprlandSnapshot:
    snap = hypr_snapshot_fn()
    if snap.instance != binding.handle.compositor_instance:
        raise WaylandWriterRefusal(
            "compositor_identity_lost",
            f"Hyprland instance changed ({binding.handle.compositor_instance!r} -> {snap.instance!r})",
        )
    if (
        binding.handle.compositor_pid is not None
        and snap.compositor_pid is not None
        and snap.compositor_pid != binding.handle.compositor_pid
    ):
        raise WaylandWriterRefusal(
            "compositor_identity_lost",
            f"Hyprland compositor PID changed ({binding.handle.compositor_pid} -> {snap.compositor_pid})",
        )
    want_addr = binding.handle.address
    matches = [c for c in snap.clients if _canonical_address(c.address) == want_addr]
    if not matches:
        raise WaylandWriterRefusal("window_missing", f"bound Writer window {want_addr} disappeared")
    if len(matches) > 1:
        raise WaylandWriterRefusal("window_ambiguous", f"multiple clients report address {want_addr}")
    client = matches[0]
    if client.pid != binding.process.pid:
        raise WaylandWriterRefusal(
            "process_identity_lost",
            f"bound Writer window {want_addr} PID changed ({binding.process.pid} -> {client.pid})",
        )
    if not _is_writer_client(client, desktop_dirs=desktop_dirs):
        raise WaylandWriterRefusal(
            "window_identity_lost",
            f"bound window {want_addr} class changed to {client.app_class!r}",
        )
    _check_compositor_guards(
        snap,
        client,
        require_active_workspace=require_active_workspace,
        require_focus=require_focus,
    )
    if (client.stable_id != binding.handle.stable_id or client.monitor != binding.handle.monitor_id
            or client.workspace_id != binding.handle.workspace_id or client.bounds != binding.handle.bounds
            or client.title.strip() not in (binding.handle.title, "*" + binding.handle.title)):
        raise WaylandWriterRefusal("window_identity_lost", "Writer window identity or bounds changed")
    proc = _qualify_writer_process(process_identity_fn(binding.process.pid))
    if proc != binding.process:
        raise WaylandWriterRefusal(
            "process_identity_lost",
            f"LibreOffice process {binding.process.pid} incarnation changed",
        )
    return snap


def _validate_bus_binding(bus: Any, binding: WriterBinding) -> None:
    if bus.identity != binding.document.bus_identity:
        raise WaylandWriterRefusal("atspi_identity_lost", "AT-SPI bus identity changed")
    _check_no_modal_or_recovery_dialogs(bus, binding.document.app_ref, binding.process.pid)
    _validate_ancestry_chain(bus, binding.document.document_chain, binding.process.pid)
    doc = binding.document
    if _hidden_panels(bus, binding.process.pid, doc.frame_ref, doc.toolkit_name) != doc.hidden_panels:
        raise WaylandWriterRefusal("atspi_identity_lost", "Writer menu evidence changed")
    title = _atspi_name(bus, binding.document.frame_ref).strip()
    if title not in (binding.document.frame_title, "*" + binding.document.frame_title):
        raise WaylandWriterRefusal("atspi_identity_lost", "Writer frame title changed")
    role = linux_ax._role(bus, binding.document.document_ref)
    if role != binding.document.document_role:
        raise WaylandWriterRefusal(
            "atspi_identity_lost",
            f"bound document role changed ({binding.document.document_role!r} -> {role!r})",
        )


def _open_bounded_bus(bus_factory: Callable[[], Any], deadline: float) -> Any:
    bus = bus_factory()
    if hasattr(bus, "deadline"):
        bus.deadline = deadline
    return bus


def bind_writer(
    *,
    address: str | None = None,
    title_contains: str | None = None,
    document_name: str | None = None,
    require_active_workspace: bool = True,
    require_focus: bool = False,
    deadline_s: float = _DEFAULT_DEADLINE_S,
    hypr_snapshot_fn: Callable[[], HyprlandSnapshot] | None = None,
    process_identity_fn: Callable[[int], WriterProcessIdentity] | None = None,
    bus_factory: Callable[[], Any] | None = None,
    desktop_dirs: Sequence[Path] | None = None,
) -> WriterBinding:
    """Bind a single native Wayland Hyprland LibreOffice Writer document across all 3 identity layers."""
    deadline = time.monotonic() + deadline_s
    snap_fn = hypr_snapshot_fn if hypr_snapshot_fn is not None else _default_hyprland_snapshot
    proc_fn = process_identity_fn if process_identity_fn is not None else _default_process_identity
    b_factory = bus_factory if bus_factory is not None else linux_ax._Bus

    snap = snap_fn()
    client = _select_writer_client(
        snap,
        address=address,
        title_contains=title_contains,
        document_name=document_name,
        desktop_dirs=desktop_dirs,
    )
    _check_compositor_guards(
        snap,
        client,
        require_active_workspace=require_active_workspace,
        require_focus=require_focus,
    )
    proc = _qualify_writer_process(proc_fn(client.pid))
    assert client.workspace_id is not None
    handle = HyprlandWindowHandle(
        compositor_instance=snap.instance,
        compositor_pid=snap.compositor_pid,
        address=_canonical_address(client.address),
        stable_id=client.stable_id,
        monitor_id=client.monitor,
        workspace_id=client.workspace_id,
        bounds=client.bounds,
        title=client.title.strip(),
        app_class=client.app_class,
    )
    try:
        with _open_bounded_bus(b_factory, deadline) as bus:
            doc = _locate_writer_document(bus, proc.pid, handle)
    except WaylandWriterRefusal:
        raise
    except AXError as exc:
        raise WaylandWriterRefusal(exc.reason, str(exc)) from exc

    binding = WriterBinding(handle=handle, process=proc, document=doc)
    # Fresh post-bind recheck ensures neither compositor nor process drifted during AT-SPI walk.
    _revalidate_compositor_and_process(
        binding,
        require_active_workspace=require_active_workspace,
        require_focus=require_focus,
        hypr_snapshot_fn=snap_fn,
        process_identity_fn=proc_fn,
        desktop_dirs=desktop_dirs,
    )
    return binding


def read_writer(
    binding: WriterBinding,
    *,
    require_active_workspace: bool = True,
    require_focus: bool = False,
    deadline_s: float = _DEFAULT_DEADLINE_S,
    hypr_snapshot_fn: Callable[[], HyprlandSnapshot] | None = None,
    process_identity_fn: Callable[[int], WriterProcessIdentity] | None = None,
    bus_factory: Callable[[], Any] | None = None,
    desktop_dirs: Sequence[Path] | None = None,
) -> WriterDocumentReadback:
    """Perform exact multi-paragraph readback of a bound native Wayland Writer document."""
    deadline = time.monotonic() + deadline_s
    snap_fn = hypr_snapshot_fn if hypr_snapshot_fn is not None else _default_hyprland_snapshot
    proc_fn = process_identity_fn if process_identity_fn is not None else _default_process_identity
    b_factory = bus_factory if bus_factory is not None else linux_ax._Bus

    _revalidate_compositor_and_process(
        binding,
        require_active_workspace=require_active_workspace,
        require_focus=require_focus,
        hypr_snapshot_fn=snap_fn,
        process_identity_fn=proc_fn,
        desktop_dirs=desktop_dirs,
    )
    try:
        with _open_bounded_bus(b_factory, deadline) as bus:
            _validate_bus_binding(bus, binding)
            paragraphs = _read_paragraphs(bus, binding.document, binding.process.pid)
            _validate_bus_binding(bus, binding)
    except WaylandWriterRefusal:
        raise
    except AXError as exc:
        raise WaylandWriterRefusal(exc.reason, str(exc)) from exc

    _revalidate_compositor_and_process(
        binding,
        require_active_workspace=require_active_workspace,
        require_focus=require_focus,
        hypr_snapshot_fn=snap_fn,
        process_identity_fn=proc_fn,
        desktop_dirs=desktop_dirs,
    )
    full_text = "\n".join(p.text for p in paragraphs)
    total_chars = sum(p.char_count for p in paragraphs)
    return WriterDocumentReadback(
        binding=binding,
        paragraphs=paragraphs,
        full_text=full_text,
        total_chars=total_chars,
        complete=True,
    )


def _validate_scratch_authorization(
    auth: WriterScratchAuthorization,
    binding: WriterBinding,
    current_title: str,
) -> None:
    if auth.authorized is not True:
        raise WaylandWriterRefusal(
            "edit_unauthorized", "explicit scratch edit authorization is required before mutation"
        )
    name = auth.scratch_document_name.strip()
    if not name or len(name) > 256 or any(ord(c) < 32 or ord(c) == 127 for c in name):
        raise WaylandWriterRefusal(
            "not_scratch_document", "scratch_document_name must be a non-empty bounded name without controls"
        )
    allowed_titles = _writer_exact_titles(name)
    if current_title.strip() not in allowed_titles or binding.document.frame_title.strip() not in allowed_titles:
        raise WaylandWriterRefusal(
            "not_scratch_document",
            f"bound Writer window {current_title!r} does not match authorized scratch document {name!r}",
        )
    if auth.document_path is not None:
        if auth.allowed_scratch_dir is None:
            raise WaylandWriterRefusal(
                "not_scratch_document", "document_path requires allowed_scratch_dir containment check"
            )
        raw_path = str(auth.document_path)
        if not raw_path or len(raw_path) > 4096 or any(ord(c) < 32 or ord(c) == 127 for c in raw_path):
            raise WaylandWriterRefusal("not_scratch_document", "invalid scratch document path")
        doc_path = Path(raw_path)
        scratch_root = Path(auth.allowed_scratch_dir)
        try:
            if not scratch_root.is_absolute() or scratch_root.resolve(strict=True) != scratch_root:
                raise WaylandWriterRefusal(
                    "not_scratch_document", "allowed_scratch_dir must be an existing canonical absolute path"
                )
            if not doc_path.is_absolute() or str(doc_path) != raw_path or doc_path.resolve(strict=True) != doc_path:
                raise WaylandWriterRefusal(
                    "not_scratch_document", "document_path must be an existing canonical absolute file"
                )
            doc_path.relative_to(scratch_root)
        except (OSError, RuntimeError, ValueError) as exc:
            raise WaylandWriterRefusal(
                "not_scratch_document",
                f"document_path {raw_path!r} is outside authorized scratch dir {str(scratch_root)!r}",
            ) from exc
        if doc_path.name != name:
            raise WaylandWriterRefusal(
                "not_scratch_document",
                f"document_path basename {doc_path.name!r} disagrees with scratch_document_name {name!r}",
            )
        fd = None
        try:
            fd = os.open(doc_path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid():
                raise WaylandWriterRefusal(
                    "not_scratch_document", "scratch document must be an owned regular file"
                )
        except OSError as exc:
            raise WaylandWriterRefusal(
                "not_scratch_document", f"cannot verify scratch document without following symlinks: {exc}"
            ) from exc
        finally:
            if fd is not None:
                os.close(fd)


def guarded_scratch_edit(
    binding: WriterBinding,
    text: str,
    authorization: WriterScratchAuthorization,
    *,
    operation: Literal["append", "replace"] = "append",
    deadline_s: float = _DEFAULT_DEADLINE_S,
    hypr_snapshot_fn: Callable[[], HyprlandSnapshot] | None = None,
    process_identity_fn: Callable[[int], WriterProcessIdentity] | None = None,
    bus_factory: Callable[[], Any] | None = None,
    desktop_dirs: Sequence[Path] | None = None,
) -> WriterEditResult:
    """Execute one guarded, authorized scratch edit with exact pre- and post-write readback.

    Fails closed (``dispatched=False``, ``delivery_status="not_sent"``) on any ambiguity,
    workspace, focus, overlay, modal, authorization, non-scratch, precondition, encoding, or
    astral-offset failure. Never retries or falls back after an uncertain write.
    """
    checkpoint()
    deadline = time.monotonic() + deadline_s
    snap_fn = hypr_snapshot_fn if hypr_snapshot_fn is not None else _default_hyprland_snapshot
    proc_fn = process_identity_fn if process_identity_fn is not None else _default_process_identity
    b_factory = bus_factory if bus_factory is not None else linux_ax._Bus

    def _refused(code: str, detail: str, *, before: str | None = None) -> WriterEditResult:
        return WriterEditResult(
            operation=operation,
            outcome="refused",
            dispatched=False,
            delivery_status="not_sent",
            paragraph_index=authorization.paragraph_index,
            before_text=before,
            after_text=before,
            expected_text=None,
            readback_matches=False,
            code=code,
            detail=detail,
            handle=binding.handle,
        )

    if operation not in ("append", "replace"):
        return _refused("invalid_operation", f"unsupported Writer edit operation {operation!r}")
    if type(authorization.paragraph_index) is not int or authorization.paragraph_index < 0:
        return _refused("invalid_paragraph_index", f"invalid paragraph_index {authorization.paragraph_index!r}")
    try:
        linux_ax._input_text(text)
    except AXError as exc:
        return _refused(exc.reason, str(exc))

    try:
        snap = _revalidate_compositor_and_process(
            binding,
            require_active_workspace=True,
            require_focus=True,
            hypr_snapshot_fn=snap_fn,
            process_identity_fn=proc_fn,
            desktop_dirs=desktop_dirs,
        )
        # Reject if a second Writer window matching the authorized scratch name appeared.
        active_client = next(c for c in snap.clients if _canonical_address(c.address) == binding.handle.address)
        same_title_writers = [
            c
            for c in snap.clients
            if c.mapped
            and not c.hidden
            and _is_writer_client(c, desktop_dirs=desktop_dirs)
            and c.title.strip() == active_client.title.strip()
        ]
        if len(same_title_writers) != 1:
            return _refused(
                "window_ambiguous",
                f"{len(same_title_writers)} Writer windows share title {active_client.title!r}",
            )
        _validate_scratch_authorization(authorization, binding, active_client.title)
    except WaylandWriterRefusal as exc:
        return _refused(exc.code, exc.reason)

    dispatched = False
    before: str | None = None
    expected: str | None = None
    try:
        with _open_bounded_bus(b_factory, deadline) as bus:
            _validate_bus_binding(bus, binding)
            paragraphs = _read_paragraphs(bus, binding.document, binding.process.pid)
            if authorization.paragraph_index >= len(paragraphs):
                return _refused(
                    "paragraph_missing",
                    f"paragraph index {authorization.paragraph_index} out of range (count={len(paragraphs)})",
                )
            target = paragraphs[authorization.paragraph_index]
            before = target.text
            if before != authorization.expect_text:
                return _refused(
                    "precondition_changed",
                    "target paragraph text changed before scratch edit; nothing written",
                    before=before,
                )
            if not target.editable:
                return _refused(
                    "not_writable",
                    f"paragraph {authorization.paragraph_index} is not writable via AT-SPI EditableText",
                    before=before,
                )
            if operation == "append":
                if len(before) + len(text) > _MAX_TEXT:
                    return _refused(
                        "value_incomplete",
                        f"expected paragraph length exceeds {_MAX_TEXT} characters",
                        before=before,
                    )
                if any(ord(ch) > 0xFFFF for ch in before):
                    return _refused(
                        "astral_offset_unqualified",
                        "existing paragraph contains astral Unicode characters; refusing unverified UTF-16/codepoint offset",
                        before=before,
                    )
                try:
                    insert_len = (
                        len(text)
                        if text.isascii()
                        else linux_ax._insert_length(text, binding.document.toolkit_name)
                    )
                except AXError as exc:
                    return _refused(exc.reason, str(exc), before=before)
                expected = before + text
            else:
                expected = text

            # Final pre-write barrier across compositor + process + AT-SPI + precondition
            _revalidate_compositor_and_process(
                binding,
                require_active_workspace=True,
                require_focus=True,
                hypr_snapshot_fn=snap_fn,
                process_identity_fn=proc_fn,
                desktop_dirs=desktop_dirs,
            )
            _validate_bus_binding(bus, binding)
            fresh = _read_paragraphs(bus, binding.document, binding.process.pid)
            if tuple(p.ref for p in fresh) != tuple(p.ref for p in paragraphs):
                return _refused("atspi_identity_lost", "Writer paragraph identity changed", before=before)
            if not fresh[target.index].editable:
                return _refused("not_writable", "Writer edit evidence was lost", before=before)
            fresh_before = fresh[target.index].text
            if fresh_before != before:
                return _refused(
                    "precondition_changed",
                    "target paragraph changed immediately before single write; nothing written",
                    before=fresh_before,
                )

            checkpoint()
            dispatched = True
            if operation == "append":
                reply = bus.call(
                    target.ref,
                    linux_ax._EDITABLE,
                    "InsertText",
                    "isi",
                    (len(before), text, insert_len),
                )
            else:
                reply = bus.call(
                    target.ref,
                    linux_ax._EDITABLE,
                    "SetTextContents",
                    "s",
                    (text,),
                )
            if reply != (True,):
                return WriterEditResult(
                    operation=operation,
                    outcome="unknown",
                    dispatched=True,
                    delivery_status="unknown",
                    paragraph_index=authorization.paragraph_index,
                    before_text=before,
                    after_text=None,
                    expected_text=expected,
                    readback_matches=False,
                    code="write_not_acknowledged",
                    detail="single AT-SPI EditableText write was not acknowledged; no retry",
                    handle=binding.handle,
                )

            # Independent exact post-write readback (no silent strip/normalization)
            try:
                _validate_bus_binding(bus, binding)
                reread = _read_paragraphs(bus, binding.document, binding.process.pid)
                if tuple(p.ref for p in reread) != tuple(p.ref for p in paragraphs):
                    raise WaylandWriterRefusal("atspi_identity_lost", "Writer paragraph identity changed")
                after = reread[target.index].text
            except (AXError, WaylandWriterRefusal) as exc:
                return WriterEditResult(
                    operation=operation,
                    outcome="unknown",
                    dispatched=True,
                    delivery_status="sent",
                    paragraph_index=authorization.paragraph_index,
                    before_text=before,
                    after_text=None,
                    expected_text=expected,
                    readback_matches=False,
                    code="post_write_readback_unavailable",
                    detail=f"post-write readback failed after acknowledged write: {exc}",
                    handle=binding.handle,
                )
    except CoordinationError:
        if not dispatched:
            raise
        return WriterEditResult(
            operation=operation, outcome="unknown", dispatched=True, delivery_status="unknown",
            paragraph_index=authorization.paragraph_index, before_text=before, after_text=None,
            expected_text=expected, readback_matches=False, code="post_write_custody_lost",
            detail="Writer custody lost after dispatch. Do not repeat the edit.", handle=binding.handle,
        )
    except WaylandWriterRefusal as exc:
        if not dispatched:
            return _refused(exc.code, exc.reason, before=before)
        return WriterEditResult(
            operation=operation,
            outcome="unknown",
            dispatched=True,
            delivery_status="unknown",
            paragraph_index=authorization.paragraph_index,
            before_text=before,
            after_text=None,
            expected_text=expected,
            readback_matches=False,
            code=exc.code,
            detail=exc.reason,
            handle=binding.handle,
        )
    except AXError as exc:
        if not dispatched:
            return _refused(exc.reason, str(exc), before=before)
        return WriterEditResult(
            operation=operation,
            outcome="unknown",
            dispatched=True,
            delivery_status="unknown",
            paragraph_index=authorization.paragraph_index,
            before_text=before,
            after_text=None,
            expected_text=expected,
            readback_matches=False,
            code=exc.reason,
            detail=f"AT-SPI reply failed after write dispatch (no retry): {exc}",
            handle=binding.handle,
        )

    # Revalidate compositor & process after readback
    try:
        checkpoint()
        _revalidate_compositor_and_process(
            binding,
            require_active_workspace=True,
            require_focus=False,
            hypr_snapshot_fn=snap_fn,
            process_identity_fn=proc_fn,
            desktop_dirs=desktop_dirs,
        )
        checkpoint()
    except (WaylandWriterRefusal, CoordinationError) as exc:
        return WriterEditResult(
            operation=operation,
            outcome="unknown",
            dispatched=True,
            delivery_status="sent",
            paragraph_index=authorization.paragraph_index,
            before_text=before,
            after_text=after,
            expected_text=expected,
            readback_matches=(after == expected),
            code="post_write_custody_lost" if isinstance(exc, CoordinationError) else "post_write_identity_changed",
            detail=f"identity changed after write: {exc}",
            handle=binding.handle,
        )

    if after == expected:
        return WriterEditResult(
            operation=operation,
            outcome="confirmed",
            dispatched=True,
            delivery_status="sent",
            paragraph_index=authorization.paragraph_index,
            before_text=before,
            after_text=after,
            expected_text=expected,
            readback_matches=True,
            code=None,
            detail=f"exact post-write readback confirmed ({len(after)} characters)",
            handle=binding.handle,
        )
    return WriterEditResult(
        operation=operation,
        outcome="partial",
        dispatched=True,
        delivery_status="sent",
        paragraph_index=authorization.paragraph_index,
        before_text=before,
        after_text=after,
        expected_text=expected,
        readback_matches=False,
        code="content_mismatch",
        detail=f"post-write readback mismatch (expected {len(expected or '')} chars, read {len(after)})",
        handle=binding.handle,
    )
