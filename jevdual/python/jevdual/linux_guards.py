"""Linux safety guards for filmed/real-pointer delivery (FW-L6).

Provides Linux equivalents of macOS recipient hit-testing (``app_at``), window-bounds lookup,
and mid-gesture foreign-input / focus-change / overlay-prompt detection for Hyprland Wayland
and X11 sessions.
"""

from __future__ import annotations

import ctypes
import functools
import json
import os
import re
import socket
import stat
import sys
import threading
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jevdual.linux_pointer import (
    LinuxPointerUnavailable,
    hyprland_ipc_query,
    hyprland_socket_path,
)

_X_LOCK = threading.Lock()
_IS_VIEWABLE = 2


@dataclass(frozen=True)
class HyprClient:
    """One mapped Hyprland window client in compositor logical coordinates."""

    address: str
    mapped: bool
    hidden: bool
    x: float
    y: float
    width: float
    height: float
    monitor: int
    workspace_id: int | None
    floating: bool
    fullscreen: bool
    focus_history_id: int
    app_class: str
    pid: int
    stable_id: str
    xwayland: bool | None = None
    initial_class: str = ""
    title: str = ""

    @property
    def bounds(self) -> tuple[float, float, float, float]:
        return (self.x, self.y, self.width, self.height)

    def contains(self, x: float, y: float) -> bool:
        return self.x <= x < self.x + self.width and self.y <= y < self.y + self.height

    def numeric_window_id(self) -> int:
        return hypr_numeric_window_id(self.stable_id, self.address)


@dataclass(frozen=True)
class HyprLayerSurface:
    """One Hyprland layer-shell surface in compositor logical coordinates."""

    namespace: str
    level: int  # 0=background, 1=bottom, 2=top, 3=overlay
    x: float
    y: float
    width: float
    height: float

    def contains(self, x: float, y: float) -> bool:
        return self.x <= x < self.x + self.width and self.y <= y < self.y + self.height


def hypr_numeric_window_id(stable_id: str, address: str) -> int:
    """Match DemoGeek's ``hyprland.rs`` numeric window ID fold."""
    if stable_id:
        try:
            v = int(stable_id.removeprefix("0x"), 16)
            if 0 < v < 2**32:
                return v
        except ValueError:
            pass
    if address:
        try:
            v = int(address.removeprefix("0x"), 16)
            folded = ((v ^ (v >> 32)) & 0xFFFFFFFF) or 1
            return folded
        except ValueError:
            pass
    return 1


def normalize_linux_app_name(raw_class: str) -> str:
    """Normalize Linux app class names for ``point_drag.same_app`` without conflating distinct browsers."""
    cleaned = raw_class.strip()
    lowered = cleaned.casefold()
    if lowered in ("google-chrome", "google-chrome-stable", "chrome"):
        return "Google Chrome"
    return cleaned


_UNSET_DISPLAY: Any = object()
_LOCAL_X11_DISPLAY_RE = re.compile(r"^(?:unix)?:(\d+)(?:\.\d+)?$")


def _probe_unix_socket(address: str | bytes, timeout_s: float) -> tuple[bool, str | None]:
    """Attempt a short-timeout ``AF_UNIX`` connect and close immediately without writing bytes."""
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        sock.settimeout(timeout_s)
        sock.connect(address)
        return True, None
    except OSError as exc:
        return False, exc.strerror or type(exc).__name__
    finally:
        sock.close()


def x11_display_socket_status(
    display: str | None = _UNSET_DISPLAY,
    *,
    socket_dir: Path | None = None,
    timeout_s: float = 0.2,
    probe_abstract: bool | None = None,
) -> dict[str, Any]:
    """Check whether the local X11 Unix socket for ``display`` exists and accepts connections.

    On Arch/omarchy, ``systemd-tmpfiles`` can unlink ``/tmp/.X11-unix/X0`` while ``Xwayland :0``
    continues listening only on Linux abstract socket ``@/tmp/.X11-unix/X0``. Because CUA/Rust X11
    clients require the filesystem Unix socket, ``reachable`` is ``True`` only when the filesystem
    socket accepts connections; when only the abstract socket responds, ``abstract_only`` is
    ``True`` and ``status`` is ``"x11_display_unreachable"`` with actionable recovery guidance.
    """
    raw = os.environ.get("DISPLAY") if display is _UNSET_DISPLAY else display
    cleaned = raw.strip() if isinstance(raw, str) else ""
    if not cleaned:
        return {
            "configured": False,
            "local": False,
            "display": None,
            "display_num": None,
            "socket_path": None,
            "filesystem_socket_exists": False,
            "filesystem_socket_reachable": False,
            "abstract_socket_reachable": False,
            "abstract_only": False,
            "reachable": False,
            "status": "x11_display_not_configured",
            "code": "x11_display_not_configured",
            "error": None,
            "hint": "DISPLAY is unset; start X11/XWayland or Xvfb and set DISPLAY=:N.",
        }
    match = _LOCAL_X11_DISPLAY_RE.fullmatch(cleaned)
    if not match:
        return {
            "configured": True,
            "local": False,
            "display": cleaned,
            "display_num": None,
            "socket_path": None,
            "filesystem_socket_exists": False,
            "filesystem_socket_reachable": False,
            "abstract_socket_reachable": False,
            "abstract_only": False,
            "reachable": False,
            "status": "x11_display_unreachable",
            "code": "x11_display_unreachable",
            "error": "non_local_display",
            "hint": (
                f"x11_display_unreachable: DISPLAY={cleaned!r} is not a local Unix X11 socket (:N); "
                "set DISPLAY=:N for a reachable local X11/XWayland or Xvfb display."
            ),
        }
    num = int(match.group(1))
    base_dir = socket_dir if socket_dir is not None else Path("/tmp/.X11-unix")
    sock_path = base_dir / f"X{num}"
    try:
        st = os.lstat(sock_path)
        fs_exists = stat.S_ISSOCK(st.st_mode)
    except OSError:
        fs_exists = False
    fs_ok, fs_err = _probe_unix_socket(str(sock_path), timeout_s)
    do_abstract = (
        probe_abstract
        if probe_abstract is not None
        else (sys.platform == "linux" and socket_dir is None)
    )
    abstract_ok = False
    if do_abstract:
        abstract_ok, _ = _probe_unix_socket(f"\x00/tmp/.X11-unix/X{num}".encode("ascii"), timeout_s)
    if fs_ok:
        return {
            "configured": True,
            "local": True,
            "display": cleaned,
            "display_num": num,
            "socket_path": str(sock_path),
            "filesystem_socket_exists": True,
            "filesystem_socket_reachable": True,
            "abstract_socket_reachable": abstract_ok,
            "abstract_only": False,
            "reachable": True,
            "status": "x11_display_reachable",
            "code": "x11_display_reachable",
            "error": None,
            "hint": None,
        }
    abstract_only = abstract_ok and not fs_ok
    if abstract_only:
        hint = (
            f"x11_display_unreachable: DISPLAY={cleaned} is set, but {sock_path} is missing/unreachable "
            f"while abstract socket @/tmp/.X11-unix/X{num} is listening "
            "(often after systemd-tmpfiles cleanup on Arch/omarchy); "
            "restart Xwayland or use a dedicated Xvfb display."
        )
    else:
        hint = (
            f"x11_display_unreachable: DISPLAY={cleaned} is set, but {sock_path} is missing or not "
            "accepting connections; restart Xwayland, fix DISPLAY, or use a dedicated Xvfb display."
        )
    return {
        "configured": True,
        "local": True,
        "display": cleaned,
        "display_num": num,
        "socket_path": str(sock_path),
        "filesystem_socket_exists": fs_exists,
        "filesystem_socket_reachable": False,
        "abstract_socket_reachable": abstract_ok,
        "abstract_only": abstract_only,
        "reachable": False,
        "status": "x11_display_unreachable",
        "code": "x11_display_unreachable",
        "error": fs_err,
        "hint": hint,
    }


_CHROMIUM_ELECTRON_EXACT = frozenset({
    "chrome",
    "google-chrome",
    "google-chrome-stable",
    "google chrome",
    "chromium",
    "chromium-browser",
    "electron",
    "brave",
    "brave-browser",
    "microsoft-edge",
    "msedge",
    "vivaldi",
    "vivaldi-stable",
    "opera",
    "code",
    "code-oss",
    "visual studio code",
    "cursor",
    "slack",
    "discord",
    "obsidian",
    "spotify",
    "signal",
    "element",
})


def is_chromium_or_electron_app(
    app_name: str = "",
    *,
    app_class: str = "",
    dirs: Sequence[Path] | None = None,
) -> bool:
    """Return True when ``app_name`` or ``app_class`` identifies a Chromium/Electron/Chrome-PWA app."""
    tokens: set[str] = set()
    for raw in (app_name, app_class):
        cleaned = raw.strip()
        if not cleaned:
            continue
        tokens.add(cleaned.casefold())
        for alias in linux_desktop_aliases(cleaned, dirs=dirs):
            tokens.add(alias.strip().casefold())
    for tok in tokens:
        if tok in _CHROMIUM_ELECTRON_EXACT:
            return True
        if tok.startswith(("chrome-", "chromium-", "google-chrome", "brave-", "msedge-", "electron")):
            return True
    return False


def native_wayland_relaunch_hint(
    app_name: str = "",
    *,
    app_class: str = "",
    x11_status: dict[str, Any] | None = None,
    dirs: Sequence[Path] | None = None,
) -> str:
    """Return an accurate Linux XWayland relaunch hint for native Wayland refusals."""
    if is_chromium_or_electron_app(app_name, app_class=app_class, dirs=dirs):
        hint = "relaunch with --ozone-platform=x11 (and NO_AT_BRIDGE=0 for AT-SPI)"
    else:
        hint = "relaunch with GDK_BACKEND=x11 / QT_QPA_PLATFORM=xcb (and NO_AT_BRIDGE=0 for AT-SPI)"
    if x11_status and x11_status.get("status") == "x11_display_unreachable":
        hint += "; x11_display_unreachable (verify /tmp/.X11-unix/XN or use Xvfb)"
    return hint


@dataclass(frozen=True)
class DesktopEntryInfo:
    """Resolved collision-safe metadata for one XDG ``.desktop`` application entry."""

    stem: str
    name: str
    wm_class: str
    aliases: frozenset[str]


_DESKTOP_MAX_FILES = 4096
_DESKTOP_MAX_BYTES = 65536


def _default_desktop_dirs() -> tuple[str, ...]:
    xdg_home = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    xdg_dirs = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    out: list[str] = []
    for base in [xdg_home, *(d for d in xdg_dirs.split(":") if d)]:
        app_dir = str(Path(base) / "applications")
        if app_dir not in out:
            out.append(app_dir)
    return tuple(out)


def _parse_desktop_entry(path: Path) -> tuple[str, str] | None:
    """Return ``(Name, StartupWMClass)`` from ``[Desktop Entry]`` for non-hidden ``Type=Application``.

    Opens with ``O_NONBLOCK`` and requires ``S_ISREG`` via ``fstat`` so FIFOs and device files
    never block or exhaust memory.
    """
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(path, flags)
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > _DESKTOP_MAX_BYTES:
            return None
        chunks: list[bytes] = []
        total = 0
        while total <= _DESKTOP_MAX_BYTES:
            chunk = os.read(fd, min(8192, _DESKTOP_MAX_BYTES + 1 - total))
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
        if total > _DESKTOP_MAX_BYTES:
            return None
        raw = b"".join(chunks)
    except OSError:
        return None
    finally:
        os.close(fd)
    text = raw.decode("utf-8", errors="replace")
    in_entry = False
    entry_type = ""
    hidden = False
    name = ""
    wm_class = ""
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("[") and stripped.endswith("]"):
            if in_entry:
                break
            in_entry = stripped == "[Desktop Entry]"
            continue
        if not in_entry or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        key = key.strip()
        value = value.strip()
        if key == "Type":
            entry_type = value
        elif key == "Hidden":
            hidden = value.casefold() == "true"
        elif key == "Name":
            name = value
        elif key == "StartupWMClass":
            wm_class = value
    if entry_type != "Application" or hidden or not name:
        return None
    return name, wm_class


@functools.lru_cache(maxsize=16)
def _scan_desktop_catalog(
    dir_strs: tuple[str, ...],
) -> tuple[dict[str, frozenset[str]], dict[str, DesktopEntryInfo]]:
    """Build symmetric, fail-closed alias groups and entry metadata from XDG ``.desktop`` files.

    Higher-precedence XDG directories shadow the same desktop-id stem. Any token (``Name``,
    desktop-id stem, or ``StartupWMClass``) claimed by more than one distinct desktop-id stem is
    stripped globally so colliding display names or ``StartupWMClass`` values fail closed.
    """
    stems_seen: dict[str, tuple[str, str, str] | None] = {}  # stem_cf -> (stem, name, wm_class) or None (shadowed)
    visited = 0
    for d_str in dir_strs:
        root = Path(d_str)
        if not root.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            dirnames.sort()
            filenames.sort()
            for fname in filenames:
                if not fname.endswith(".desktop"):
                    continue
                if visited >= _DESKTOP_MAX_FILES:
                    break
                visited += 1
                path = Path(dirpath) / fname
                try:
                    rel = path.relative_to(root)
                except ValueError:
                    continue
                stem = rel.as_posix().removesuffix(".desktop").replace("/", "-")
                if not stem:
                    continue
                stem_cf = stem.casefold()
                if stem_cf in stems_seen:
                    continue  # higher-precedence XDG directory already defined or masked this desktop ID
                parsed = _parse_desktop_entry(path)
                if parsed is None:
                    stems_seen[stem_cf] = None
                    continue
                name, wm_class = parsed
                stems_seen[stem_cf] = (stem, name.strip(), wm_class.strip())
            if visited >= _DESKTOP_MAX_FILES:
                break
        if visited >= _DESKTOP_MAX_FILES:
            break

    # Count distinct desktop-id stems owning each casefolded token across Name, stem, and StartupWMClass.
    token_owners: dict[str, set[str]] = {}
    stem_tokens: dict[str, list[str]] = {}
    for stem_cf, entry in stems_seen.items():
        if entry is None:
            continue
        stem, name, wm_class = entry
        tokens = [t for t in (name, stem, wm_class) if t]
        stem_tokens[stem_cf] = tokens
        for tok in tokens:
            token_owners.setdefault(tok.casefold(), set()).add(stem_cf)

    # Strip any token owned by >1 distinct stem (catches duplicate Name=, colliding StartupWMClass, or cross-collisions).
    colliding = {tok_cf for tok_cf, owners in token_owners.items() if len(owners) > 1}
    index: dict[str, frozenset[str]] = {}
    info_index: dict[str, DesktopEntryInfo] = {}
    for stem_cf, tokens in stem_tokens.items():
        # If the entry's own Name= collided across multiple stems, fail closed for the whole entry.
        entry = stems_seen[stem_cf]
        assert entry is not None
        stem, name, wm_class = entry
        if name.casefold() in colliding:
            continue
        safe_tokens = [t for t in tokens if t.casefold() not in colliding]
        group = frozenset(safe_tokens)
        info = DesktopEntryInfo(
            stem=stem,
            name=name,
            wm_class=wm_class if wm_class.casefold() not in colliding else "",
            aliases=group,
        )
        for tok in safe_tokens:
            info_index[tok.casefold()] = info
        if len(group) < 2:
            continue
        for tok in safe_tokens:
            index[tok.casefold()] = group
    return index, info_index


def _scan_desktop_index(dir_strs: tuple[str, ...]) -> dict[str, frozenset[str]]:
    return _scan_desktop_catalog(dir_strs)[0]


_scan_desktop_index.cache_clear = _scan_desktop_catalog.cache_clear  # type: ignore[attr-defined]
_scan_desktop_index.cache_info = _scan_desktop_catalog.cache_info  # type: ignore[attr-defined]


def _read_proc_comm(pid: int) -> str | None:
    """Read ``/proc/<pid>/comm`` on Linux without blocking."""
    if sys.platform != "linux" or pid <= 0:
        return None
    try:
        raw = Path(f"/proc/{pid}/comm").read_bytes()[:256]
    except OSError:
        return None
    text = raw.decode("utf-8", errors="replace").strip()
    return text or None


def hyprland_clients(*, socket_path: Path | None = None) -> list[HyprClient]:
    """Query live Hyprland IPC ``j/clients``; return an empty list when unavailable."""
    sock = socket_path if socket_path is not None else hyprland_socket_path()
    if sock is None:
        return []
    try:
        return parse_hyprland_clients(hyprland_ipc_query("j/clients", socket_path=sock))
    except (OSError, ValueError, TypeError, LinuxPointerUnavailable):
        return []


def linux_desktop_info(named: str, *, dirs: Sequence[Path] | None = None) -> DesktopEntryInfo | None:
    """Resolve collision-safe XDG ``.desktop`` entry metadata for ``named``, or ``None``."""
    key = named.strip().casefold()
    if not key:
        return None
    dir_strs = _default_desktop_dirs() if dirs is None else tuple(str(Path(d)) for d in dirs)
    info_index = _scan_desktop_catalog(dir_strs)[1]
    hit = info_index.get(key)
    if hit is not None:
        return hit
    norm = normalize_linux_app_name(named).casefold()
    return info_index.get(norm) if norm != key else None


def resolve_hyprland_app_identity(
    app_class: str,
    *,
    initial_class: str = "",
    fallback_name: str = "",
    fallback_bundle_id: str = "",
    dirs: Sequence[Path] | None = None,
) -> dict[str, Any]:
    """Map Hyprland ``(class, initialClass)`` to canonical friendly ``.desktop`` identity + aliases."""
    cls = app_class.strip()
    init_cls = initial_class.strip()
    info = linux_desktop_info(cls, dirs=dirs) if cls else None
    if info is None and not cls and init_cls:
        info = linux_desktop_info(init_cls, dirs=dirs)
    if info is not None:
        alias_pool = {a.strip() for a in (*info.aliases, cls, init_cls, fallback_name) if a and a.strip()}
        alias_pool.discard(info.name)
        return {
            "name": info.name,
            "bundle_id": info.stem,
            "window_class": cls or init_cls or None,
            "initial_class": init_cls or None,
            "aliases": sorted(alias_pool, key=str.casefold),
        }
    if cls:
        norm = normalize_linux_app_name(cls)
        use_name = norm if (not fallback_name or not fallback_bundle_id) else fallback_name
        use_bundle = fallback_bundle_id or cls
        alias_pool = {a.strip() for a in (cls, init_cls, fallback_name) if a and a.strip()}
        alias_pool.discard(use_name)
        return {
            "name": use_name,
            "bundle_id": use_bundle,
            "window_class": cls,
            "initial_class": init_cls or None,
            "aliases": sorted(alias_pool, key=str.casefold),
        }
    return {
        "name": fallback_name,
        "bundle_id": fallback_bundle_id or None,
        "window_class": None,
        "initial_class": init_cls or None,
        "aliases": [],
    }


def merge_hyprland_client_aliases(
    base_index: Mapping[str, frozenset[str]],
    clients: Sequence[HyprClient],
    *,
    proc_comm: Callable[[int], str | None] | None = None,
) -> dict[str, frozenset[str]]:
    """Merge live Hyprland ``(class, initialClass, /proc/<pid>/comm)`` into ``base_index`` fail-closed.

    Any runtime token claimed by more than one distinct app identity, or already claimed by a
    different ``.desktop`` entry in ``base_index``, is stripped globally so spoofed or shared
    binaries (e.g. ``soffice.bin`` with both Writer and Calc open, or ``chrome`` with both Chrome
    and a Google Photos PWA) never cause false cross-app matches.
    """
    merged: dict[str, frozenset[str]] = dict(base_index)
    if not clients:
        return merged
    read_comm = _read_proc_comm if proc_comm is None else proc_comm

    ident_base: dict[str, frozenset[str]] = {}
    ident_runtime: dict[str, set[str]] = {}
    runtime_owners: dict[str, set[str]] = {}

    for client in clients:
        if not client.mapped or client.hidden:
            continue
        cls = client.app_class.strip()
        init_cls = client.initial_class.strip()
        if not cls and not init_cls:
            continue
        base_group: frozenset[str] = frozenset()
        primary_probes = (cls, normalize_linux_app_name(cls)) if cls else (init_cls, normalize_linux_app_name(init_cls))
        for probe in primary_probes:
            if probe and probe.casefold() in base_index:
                base_group = base_index[probe.casefold()]
                break
        if base_group:
            ident = "|".join(sorted(t.casefold() for t in base_group))
        else:
            ident = normalize_linux_app_name(cls or init_cls).casefold()
        ident_base.setdefault(ident, base_group)
        bucket = ident_runtime.setdefault(ident, set())
        candidates: list[str] = []
        for raw in (cls, init_cls, read_comm(client.pid)):
            if not raw:
                continue
            tok = raw.strip()
            if not tok:
                continue
            candidates.append(tok)
            norm_tok = normalize_linux_app_name(tok)
            if norm_tok.casefold() != tok.casefold():
                candidates.append(norm_tok)
        for tok in candidates:
            tok_cf = tok.casefold()
            # Never let a runtime token hijack a different .desktop entry.
            if tok_cf in base_index and base_index[tok_cf] != base_group:
                runtime_owners.setdefault(tok_cf, set()).update({ident, "__desktop_conflict__"})
                continue
            norm_cf = normalize_linux_app_name(tok).casefold()
            if norm_cf in base_index and base_index[norm_cf] != base_group:
                runtime_owners.setdefault(tok_cf, set()).update({ident, "__desktop_conflict__"})
                continue
            bucket.add(tok)
            runtime_owners.setdefault(tok_cf, set()).add(ident)

    colliding_runtime = {tok_cf for tok_cf, owners in runtime_owners.items() if len(owners) > 1}
    for ident, runtime_tokens in ident_runtime.items():
        base_group = ident_base.get(ident, frozenset())
        safe_runtime = {t for t in runtime_tokens if t.casefold() not in colliding_runtime}
        combined = frozenset(base_group | safe_runtime)
        if len(combined) < 2:
            continue
        for tok in combined:
            merged[tok.casefold()] = combined
    return merged


def linux_desktop_aliases(
    named: str,
    *,
    dirs: Sequence[Path] | None = None,
    clients: Sequence[HyprClient] | None = None,
    proc_comm: Callable[[int], str | None] | None = None,
) -> frozenset[str]:
    """Resolve symmetric XDG ``.desktop`` aliases (``Name``, desktop-id stem, ``StartupWMClass``) for ``named``.

    When ``dirs is None`` on Linux with live Hyprland IPC (or when ``clients`` is explicitly
    supplied), also merges unambiguous runtime ``(class, initialClass, /proc/<pid>/comm)`` aliases
    symmetrically while failing closed on any collision.
    """
    key = named.strip().casefold()
    if not key:
        return frozenset()
    dir_strs = _default_desktop_dirs() if dirs is None else tuple(str(Path(d)) for d in dirs)
    index: Mapping[str, frozenset[str]] = _scan_desktop_index(dir_strs)
    live_clients: Sequence[HyprClient] | None = clients
    if live_clients is None and dirs is None and sys.platform == "linux":
        live_clients = hyprland_clients()
    if live_clients:
        index = merge_hyprland_client_aliases(index, live_clients, proc_comm=proc_comm)
    found = index.get(key)
    if found:
        return found
    norm = normalize_linux_app_name(named).casefold()
    if norm != key:
        return index.get(norm, frozenset())
    return frozenset()


def parse_hyprland_clients(payload: Any) -> list[HyprClient]:
    """Parse ``hyprctl -j clients`` into ``HyprClient`` records."""
    data = json.loads(payload) if isinstance(payload, (str, bytes, bytearray)) else payload
    if not isinstance(data, list):
        raise TypeError("Hyprland clients payload must be a JSON array")
    clients: list[HyprClient] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        at = item.get("at")
        size = item.get("size")
        pid = item.get("pid")
        if (
            not isinstance(at, list)
            or len(at) < 2
            or not isinstance(size, list)
            or len(size) < 2
            or isinstance(pid, bool)
            or not isinstance(pid, int)
            or pid <= 0
        ):
            continue
        w, h = float(size[0]), float(size[1])
        if w <= 0 or h <= 0:
            continue
        ws = item.get("workspace")
        ws_id = ws.get("id") if isinstance(ws, dict) and isinstance(ws.get("id"), int) else None
        raw_fullscreen = item.get("fullscreen", 0)
        fullscreen = bool(raw_fullscreen) if isinstance(raw_fullscreen, (bool, int)) else False
        focus_id = item.get("focusHistoryID", 999999)
        focus_rank = int(focus_id) if isinstance(focus_id, int) and not isinstance(focus_id, bool) else 999999
        monitor = item.get("monitor", 0)
        mon_id = int(monitor) if isinstance(monitor, int) and not isinstance(monitor, bool) else 0
        app_class = str(item.get("class") or item.get("initialClass") or "").strip()
        initial_class = str(item.get("initialClass") or "").strip()
        raw_xwayland = item.get("xwayland")
        xwayland = raw_xwayland if isinstance(raw_xwayland, bool) else None
        clients.append(
            HyprClient(
                address=str(item.get("address") or ""),
                mapped=bool(item.get("mapped", False)),
                hidden=bool(item.get("hidden", True)),
                x=float(at[0]),
                y=float(at[1]),
                width=w,
                height=h,
                monitor=mon_id,
                workspace_id=ws_id,
                floating=bool(item.get("floating", False)),
                fullscreen=fullscreen,
                focus_history_id=focus_rank,
                app_class=app_class,
                pid=pid,
                stable_id=str(item.get("stableId") or ""),
                xwayland=xwayland,
                initial_class=initial_class,
                title=str(item.get("title") or ""),
            )
        )
    return clients


def active_workspace_ids_by_monitor(monitors_payload: Any) -> dict[int, int]:
    """Map monitor ID -> activeWorkspace ID from ``j/monitors``."""
    data = json.loads(monitors_payload) if isinstance(monitors_payload, (str, bytes, bytearray)) else monitors_payload
    if not isinstance(data, list):
        return {}
    out: dict[int, int] = {}
    for item in data:
        if not isinstance(item, dict) or item.get("disabled", False):
            continue
        mid = item.get("id")
        aw = item.get("activeWorkspace")
        if isinstance(mid, int) and not isinstance(mid, bool) and isinstance(aw, dict):
            wid = aw.get("id")
            if isinstance(wid, int) and not isinstance(wid, bool):
                out[mid] = wid
    return out


DEFAULT_IGNORED_OVERLAY_NAMESPACES: frozenset[str] = frozenset()

# Security/modal/launcher/bar/portal/picker/notification overlays that must NEVER be ignored even if listed in env.
_PROTECTED_OVERLAY_TOKENS: tuple[str, ...] = (
    "wofi",
    "rofi",
    "walker",
    "fuzzel",
    "tofi",
    "bemenu",
    "anyrun",
    "swaylock",
    "hyprlock",
    "gtklock",
    "logout",
    "wlogout",
    "waybar",
    "polkit",
    "lock",
    "notification-center",
    "swaync",
    "xdg-desktop-portal",
    "hyprpicker",
    "slurp",
)


def _is_protected_overlay_namespace(namespace: str) -> bool:
    ns = namespace.strip().casefold()
    if not ns:
        return True
    return any(tok in ns for tok in _PROTECTED_OVERLAY_TOKENS)


def ignored_overlay_namespaces(*, env: Mapping[str, str] | None = None) -> frozenset[str]:
    """Return casefolded click-through overlay namespaces exempt from ``point_covered`` refusals.

    Defaults to an empty set (opt-in only via comma-separated ``FOOTWORK_IGNORE_OVERLAY_NAMESPACES``,
    with ``""`` or ``"none"`` disabling all exemptions). Modal/lockscreen/launcher/bar/portal/picker
    and notification-center namespaces are always hard-protected.
    """
    source = os.environ if env is None else env
    raw = source.get("FOOTWORK_IGNORE_OVERLAY_NAMESPACES")
    if raw is None:
        candidates: Collection[str] = DEFAULT_IGNORED_OVERLAY_NAMESPACES
    else:
        cleaned = raw.strip()
        if not cleaned or cleaned.casefold() == "none":
            return frozenset()
        candidates = [part.strip() for part in cleaned.split(",") if part.strip()]
    return frozenset(
        ns.casefold() for ns in candidates if ns.strip() and not _is_protected_overlay_namespace(ns)
    )


def parse_hyprland_overlay_layers(
    layers_payload: Any,
    *,
    ignore_namespaces: Collection[str] | None = None,
) -> list[HyprLayerSurface]:
    """Parse ``hyprctl -j layers`` and return blocking ``overlay`` (level 3) layer surfaces."""
    data = json.loads(layers_payload) if isinstance(layers_payload, (str, bytes, bytearray)) else layers_payload
    if not isinstance(data, dict):
        return []
    ignored = (
        ignored_overlay_namespaces()
        if ignore_namespaces is None
        else frozenset(
            ns.strip().casefold()
            for ns in ignore_namespaces
            if ns.strip() and not _is_protected_overlay_namespace(ns)
        )
    )
    overlays: list[HyprLayerSurface] = []
    for mon_info in data.values():
        if not isinstance(mon_info, dict):
            continue
        levels = mon_info.get("levels")
        if not isinstance(levels, dict):
            continue
        for level_key, surfaces in levels.items():
            try:
                level = int(level_key)
            except (TypeError, ValueError):
                continue
            if level < 3 or not isinstance(surfaces, list):
                continue
            for surf in surfaces:
                if not isinstance(surf, dict):
                    continue
                w = float(surf.get("w", 0))
                h = float(surf.get("h", 0))
                if w <= 0 or h <= 0:
                    continue
                namespace = str(surf.get("namespace") or "overlay")
                if namespace.strip().casefold() in ignored:
                    continue
                overlays.append(
                    HyprLayerSurface(
                        namespace=namespace,
                        level=level,
                        x=float(surf.get("x", 0)),
                        y=float(surf.get("y", 0)),
                        width=w,
                        height=h,
                    )
                )
    return overlays


def resolve_hyprland_hit_at(
    point: tuple[float, float],
    clients: Sequence[HyprClient],
    *,
    active_workspaces: dict[int, int] | None = None,
    overlay_layers: Sequence[HyprLayerSurface] | None = None,
) -> tuple[str, HyprClient | HyprLayerSurface]:
    """Resolve the topmost blocking overlay or active-workspace ``HyprClient`` covering logical ``point``.

    Returns ``("overlay", HyprLayerSurface)`` or ``("client", HyprClient)``, or raises ``LookupError``
    when no active mapped window covers ``point``.
    """
    x, y = point
    if overlay_layers:
        ignored = ignored_overlay_namespaces()
        for layer in overlay_layers:
            if layer.namespace.strip().casefold() in ignored:
                continue
            if layer.contains(x, y):
                return ("overlay", layer)
    candidates: list[HyprClient] = []
    for client in clients:
        if not client.mapped or client.hidden:
            continue
        if (
            active_workspaces
            and client.workspace_id is not None
            and (
                client.monitor not in active_workspaces
                or client.workspace_id != active_workspaces[client.monitor]
            )
        ):
            continue
        if client.contains(x, y):
            candidates.append(client)
    if not candidates:
        raise LookupError(f"no active Hyprland window covers logical point {x:g},{y:g}")
    candidates.sort(key=lambda c: (not c.fullscreen, not c.floating, c.focus_history_id))
    return ("client", candidates[0])


def resolve_hyprland_app_at(
    point: tuple[float, float],
    clients: list[HyprClient],
    *,
    active_workspaces: dict[int, int] | None = None,
    overlay_layers: list[HyprLayerSurface] | None = None,
) -> str:
    """Resolve the topmost application or blocking overlay covering logical ``point``."""
    kind, target = resolve_hyprland_hit_at(
        point, clients, active_workspaces=active_workspaces, overlay_layers=overlay_layers
    )
    if kind == "overlay":
        assert isinstance(target, HyprLayerSurface)
        return f"overlay:{target.namespace}"
    assert isinstance(target, HyprClient)
    if not target.app_class:
        raise LookupError(
            f"topmost Hyprland window {target.address} at {point[0]:g},{point[1]:g} has no application class"
        )
    return normalize_linux_app_name(target.app_class)


def hyprland_app_at(point: tuple[float, float], *, socket_path: Path | None = None) -> str:
    """Query live Hyprland IPC and return the topmost recipient app/overlay at logical ``point``."""
    sock = socket_path if socket_path is not None else hyprland_socket_path()
    if sock is None:
        raise LookupError("Hyprland IPC socket unavailable for hit test")
    try:
        clients = parse_hyprland_clients(hyprland_ipc_query("j/clients", socket_path=sock))
        active_ws = active_workspace_ids_by_monitor(hyprland_ipc_query("j/monitors", socket_path=sock))
    except (OSError, ValueError, TypeError, LinuxPointerUnavailable) as exc:
        raise LookupError(f"Hyprland hit-test query failed: {exc}") from exc
    overlays: list[HyprLayerSurface] = []
    try:
        overlays = parse_hyprland_overlay_layers(hyprland_ipc_query("j/layers", socket_path=sock))
    except (OSError, ValueError, TypeError, LinuxPointerUnavailable):
        overlays = []
    return resolve_hyprland_app_at(point, clients, active_workspaces=active_ws, overlay_layers=overlays)


def hyprland_window_bounds(
    pid: int, window_id: int, *, socket_path: Path | None = None
) -> tuple[float, float, float, float]:
    """Return logical ``(x, y, w, h)`` for a unique visible Hyprland client matching ``pid`` and ``window_id``."""
    sock = socket_path if socket_path is not None else hyprland_socket_path()
    if sock is None:
        raise LookupError("Hyprland IPC socket unavailable for window bounds")
    clients = parse_hyprland_clients(hyprland_ipc_query("j/clients", socket_path=sock))
    active_ws: dict[int, int] = {}
    try:
        active_ws = active_workspace_ids_by_monitor(hyprland_ipc_query("j/monitors", socket_path=sock))
    except (OSError, ValueError, TypeError, LinuxPointerUnavailable):
        active_ws = {}
    matches = [
        client
        for client in clients
        if client.mapped and not client.hidden and client.pid == pid and client.numeric_window_id() == window_id
    ]
    if len(matches) > 1:
        raise LookupError(f"multiple Hyprland windows match window_id={window_id} for pid {pid}")
    if not matches:
        raise LookupError(f"Hyprland window {window_id} for pid {pid} not found or not mapped")
    chosen = matches[0]
    if (
        active_ws
        and chosen.workspace_id is not None
        and (chosen.monitor not in active_ws or active_ws[chosen.monitor] != chosen.workspace_id)
    ):
        raise LookupError(
            f"Hyprland window {window_id} for pid {pid} is on inactive workspace {chosen.workspace_id}"
        )
    return chosen.bounds


class HyprlandInputGuard:
    """Mid-gesture focus, workspace, monitor-layout, and overlay-prompt detector backed by Hyprland IPC."""

    def __init__(self, *, socket_path: Path | None = None) -> None:
        self._socket_path = socket_path if socket_path is not None else hyprland_socket_path()
        self._initial_active_address: str | None = None
        self._initial_overlays: set[str] = set()
        self._initial_active_workspaces: dict[int, int] = {}
        self._initial_monitor_layout: tuple[tuple[Any, ...], ...] = ()
        if self._socket_path is not None:
            self._initial_active_address = self._read_active_address()
            self._initial_overlays = self._read_overlay_namespaces()
            self._initial_active_workspaces, self._initial_monitor_layout = self._read_monitors_state()

    def _read_active_address(self) -> str | None:
        if self._socket_path is None:
            return None
        try:
            raw = hyprland_ipc_query("j/activewindow", socket_path=self._socket_path)
            data = json.loads(raw)
        except (OSError, ValueError, LinuxPointerUnavailable):
            return None
        if not isinstance(data, dict):
            return None
        addr = data.get("address")
        return str(addr) if addr else ""

    def _read_monitors_state(self) -> tuple[dict[int, int], tuple[tuple[Any, ...], ...]]:
        if self._socket_path is None:
            return {}, ()
        try:
            raw = hyprland_ipc_query("j/monitors", socket_path=self._socket_path)
            active_ws = active_workspace_ids_by_monitor(raw)
            from jevdual.linux_pointer import parse_hyprland_monitors

            displays = parse_hyprland_monitors(raw)
        except (OSError, ValueError, TypeError, LinuxPointerUnavailable):
            return {}, ()
        layout = tuple(
            sorted(
                (
                    d.id,
                    d.name,
                    round(d.x, 3),
                    round(d.y, 3),
                    round(d.logical_width, 3),
                    round(d.logical_height, 3),
                    round(d.backing_scale, 4),
                    d.transform,
                )
                for d in displays
            )
        )
        return active_ws, layout

    def _read_overlay_namespaces(self) -> set[str]:
        if self._socket_path is None:
            return set()
        try:
            layers = parse_hyprland_overlay_layers(hyprland_ipc_query("j/layers", socket_path=self._socket_path))
        except (OSError, ValueError, TypeError, LinuxPointerUnavailable):
            return set()
        return {layer.namespace for layer in layers}

    def foreign_input(self) -> str | None:
        """Return a contention cause if a new overlay appeared, focus/workspace/layout changed."""
        if self._socket_path is None:
            return None
        current_overlays = self._read_overlay_namespaces()
        new_overlays = current_overlays - self._initial_overlays
        if new_overlays:
            return f"overlay_appeared:{min(new_overlays)}"
        if self._initial_active_workspaces or self._initial_monitor_layout:
            current_ws, current_layout = self._read_monitors_state()
            if self._initial_monitor_layout and current_layout != self._initial_monitor_layout:
                return "monitor_layout_changed"
            if self._initial_active_workspaces and current_ws != self._initial_active_workspaces:
                return "workspace_changed"
        if self._initial_active_address:
            current_active = self._read_active_address()
            if current_active == "":
                return "focus_lost"
            if current_active is not None and current_active != self._initial_active_address:
                return f"focus_changed:{current_active}"
        return None


# ---- X11 Recipient Hit-Test Fallback ------------------------------------------------------------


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
    _fields_ = [("res_name", ctypes.c_char_p), ("res_class", ctypes.c_char_p)]


def x11_window_at(point: tuple[float, float]) -> dict[str, Any]:
    """Return the topmost viewable X11 window owner/class covering ``point``, or raise ``LookupError``."""
    from jevdual import linux_x11

    try:
        return linux_x11.window_at(point)
    except linux_x11.ProbeError as exc:
        raise LookupError(str(exc)) from exc


def x11_app_at(point: tuple[float, float]) -> str:
    """Return the topmost viewable X11 window's WM_CLASS covering ``point``."""
    display_name = os.environ.get("DISPLAY", "")
    if not re.fullmatch(r"(?:unix)?:\d+(?:\.\d+)?", display_name):
        raise LookupError("no local X11 DISPLAY available for hit test")
    try:
        x11 = ctypes.CDLL("libX11.so.6")
    except OSError as exc:
        raise LookupError("libX11.so.6 is unavailable") from exc

    ptr, ulong, uint, integer = ctypes.c_void_p, ctypes.c_ulong, ctypes.c_uint, ctypes.c_int
    x11.XOpenDisplay.argtypes, x11.XOpenDisplay.restype = [ctypes.c_char_p], ptr
    x11.XCloseDisplay.argtypes = [ptr]
    x11.XDefaultRootWindow.argtypes, x11.XDefaultRootWindow.restype = [ptr], ulong
    x11.XQueryTree.argtypes = [
        ptr, ulong, ctypes.POINTER(ulong), ctypes.POINTER(ulong),
        ctypes.POINTER(ctypes.POINTER(ulong)), ctypes.POINTER(uint),
    ]
    x11.XQueryTree.restype = integer
    x11.XGetWindowAttributes.argtypes = [ptr, ulong, ctypes.POINTER(_XWindowAttributes)]
    x11.XGetWindowAttributes.restype = integer
    x11.XGetClassHint.argtypes = [ptr, ulong, ctypes.POINTER(_XClassHint)]
    x11.XGetClassHint.restype = integer
    x11.XFree.argtypes = [ptr]

    px, py = point
    with _X_LOCK:
        dpy = x11.XOpenDisplay(None)
        if not dpy:
            raise LookupError("could not open X11 display for hit test")
        try:
            root = x11.XDefaultRootWindow(dpy)
            found = _x11_topmost_class(x11, dpy, root, px, py)
            if found:
                return normalize_linux_app_name(found)
            raise LookupError(f"no viewable X11 window with WM_CLASS covers {px:g},{py:g}")
        finally:
            x11.XCloseDisplay(dpy)


def _x11_read_class(x11: Any, dpy: Any, win: int) -> str | None:
    hint = _XClassHint()
    if x11.XGetClassHint(dpy, win, ctypes.byref(hint)):
        try:
            raw = hint.res_class or hint.res_name
            if raw:
                return raw.decode("utf-8", errors="replace").strip() or None
        finally:
            if hint.res_name:
                x11.XFree(ctypes.cast(hint.res_name, ctypes.c_void_p))
            if hint.res_class:
                x11.XFree(ctypes.cast(hint.res_class, ctypes.c_void_p))
    return None


def _x11_topmost_class(x11: Any, dpy: Any, parent: int, px: float, py: float, depth: int = 0) -> str | None:
    if depth > 4:
        return None
    root_ret, parent_ret = ctypes.c_ulong(), ctypes.c_ulong()
    children = ctypes.POINTER(ctypes.c_ulong)()
    nchildren = ctypes.c_uint(0)
    if not x11.XQueryTree(
        dpy, parent, ctypes.byref(root_ret), ctypes.byref(parent_ret),
        ctypes.byref(children), ctypes.byref(nchildren),
    ):
        return None
    try:
        # Stacking order is bottom-to-top; walk reversed for topmost hit first.
        for idx in range(nchildren.value - 1, -1, -1):
            child = int(children[idx])
            attrs = _XWindowAttributes()
            if not x11.XGetWindowAttributes(dpy, child, ctypes.byref(attrs)):
                continue
            if attrs.map_state != _IS_VIEWABLE or attrs.width <= 0 or attrs.height <= 0:
                continue
            if not (attrs.x <= px < attrs.x + attrs.width and attrs.y <= py < attrs.y + attrs.height):
                continue
            cls = _x11_read_class(x11, dpy, child)
            if cls:
                return cls
            # Reparenting WMs (like Openbox) wrap client windows inside a frame window.
            nested = _x11_topmost_class(x11, dpy, child, px - attrs.x, py - attrs.y, depth + 1)
            if nested:
                return nested
        return None
    finally:
        if children:
            x11.XFree(children)
