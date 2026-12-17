"""Monotonic target-exclusion guard and host self-window protection (D11).

Prevents Footwork from binding to, observing, or dispatching pointer/keyboard/AX/input
actions against excluded applications or windows (such as DemoGeek Studio when Footwork is
launched by DemoGeek or by an in-app agent inheriting DemoGeek's OS grants).

Policy composition is strictly monotonic (union-only): session-persisted exclusions,
environment variables, CLI flags, and automatic host-ancestry detection can only add
exclusions, never subtract them. Malformed exclusion inputs fail closed.
"""

from __future__ import annotations

import argparse
import contextlib
import contextvars
import functools
import os
import plistlib
import sys
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REFUSAL_CODE = "excluded_target"
POLICY_INVALID_CODE = "excluded_target_policy_invalid"

ENV_BUNDLE_IDS = "FOOTWORK_EXCLUDE_BUNDLE_IDS"
ENV_PIDS = "FOOTWORK_EXCLUDE_PIDS"
ENV_WM_CLASSES = "FOOTWORK_EXCLUDE_WM_CLASSES"
ENV_APPS = "FOOTWORK_EXCLUDE_APPS"
ENV_EXCLUDE_HOST = "FOOTWORK_EXCLUDE_HOST"

DEMOGEEK_BUNDLE_ID = "com.demogeek.desktop"
DEMOGEEK_EXE_NAMES = frozenset({"demogeek", "demogeek-shell", "demogeek-desktop"})
DEMOGEEK_WM_CLASSES: tuple[str, ...] = (
    "com.demogeek.desktop",
    "demogeek",
    "demogeek-desktop",
    "demogeek-shell",
    "demogeek-studio",
)
DEMOGEEK_APP_NAMES: tuple[str, ...] = ("demogeek", "demogeek studio")

_MAX_ANCESTOR_DEPTH = 32
_MAX_PID = (1 << 31) - 1
_TRUTHY = frozenset({"1", "true", "yes"})
_FALSY = frozenset({"", "0", "false", "no"})
_ANCESTOR_CACHE: dict[tuple[int, int], tuple[dict[str, Any], ...]] = {}
_SCOPED_EXCLUSION_POLICY: contextvars.ContextVar[ExclusionPolicy | None] = contextvars.ContextVar(
    "footwork_scoped_exclusion_policy", default=None
)


@contextlib.contextmanager
def scoped_exclusion_policy(policy: ExclusionPolicy | None):
    """Temporarily merge ``policy`` into :func:`active_exclusion_policy` for the current async/sync task."""
    if policy is None or (policy.empty and not policy.host_detected):
        yield
        return
    prev = _SCOPED_EXCLUSION_POLICY.get()
    merged = policy if prev is None else prev.union(policy)
    token = _SCOPED_EXCLUSION_POLICY.set(merged)
    try:
        yield
    finally:
        _SCOPED_EXCLUSION_POLICY.reset(token)


class ExcludedTargetPolicyError(ValueError):
    """Raised when an exclusion policy (env var, CLI flag, or session record) is malformed."""

    code = POLICY_INVALID_CODE
    reason = POLICY_INVALID_CODE


class ExcludedTargetRefusal(RuntimeError):
    """Pre-dispatch refusal raised when a target matches an active exclusion rule."""

    code = REFUSAL_CODE
    reason = REFUSAL_CODE
    dispatched = False

    def __init__(
        self,
        message: str,
        *,
        matched_by: str,
        matched_value: str,
        target: TargetIdentity,
        host_detected: bool = False,
    ) -> None:
        self.matched_by = matched_by
        self.matched_value = matched_value
        self.target = target.to_record()
        self.host_detected = host_detected
        super().__init__(message)

    def to_data(self) -> dict[str, Any]:
        return {
            "effect": "refused",
            "dispatched": False,
            "code": REFUSAL_CODE,
            "reason": str(self),
            "matched_by": self.matched_by,
            "matched_value": self.matched_value,
            "host_detected": self.host_detected,
            "target": dict(self.target),
        }


def _validate_text_token(raw: Any, *, field: str) -> str:
    if not isinstance(raw, str):
        raise ExcludedTargetPolicyError(f"{field} entries must be strings")
    if "\0" in raw or any(ord(ch) < 32 for ch in raw):
        raise ExcludedTargetPolicyError(f"{field} contains control characters")
    cleaned = raw.strip()
    if not cleaned:
        raise ExcludedTargetPolicyError(f"{field} cannot contain empty entries")
    return cleaned.casefold()


def _validate_pid(raw: Any, *, field: str) -> int:
    if isinstance(raw, bool):
        raise ExcludedTargetPolicyError(f"{field} requires positive integer PIDs, not bool")
    if isinstance(raw, str):
        text = raw.strip()
        if not text or not text.isdigit():
            raise ExcludedTargetPolicyError(f"{field} contains invalid PID {raw!r}")
        value = int(text, 10)
    elif isinstance(raw, int):
        value = raw
    else:
        raise ExcludedTargetPolicyError(f"{field} contains invalid PID {raw!r}")
    if value <= 0 or value > _MAX_PID:
        raise ExcludedTargetPolicyError(f"{field} PID {value} is out of range")
    return value


def _parse_csv_tokens(raw: str | None, *, field: str) -> tuple[str, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, str):
        raise ExcludedTargetPolicyError(f"{field} must be a string")
    if "\0" in raw or any(ord(ch) < 32 for ch in raw):
        raise ExcludedTargetPolicyError(f"{field} contains control characters")
    if not raw.strip():
        return ()
    parts = [part.strip() for part in raw.split(",")]
    if any(not part for part in parts):
        raise ExcludedTargetPolicyError(f"{field} contains an empty comma-separated entry")
    return tuple(sorted({_validate_text_token(part, field=field) for part in parts}))


def _parse_csv_pids(raw: str | None, *, field: str) -> tuple[int, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, str):
        raise ExcludedTargetPolicyError(f"{field} must be a string")
    if "\0" in raw or any(ord(ch) < 32 for ch in raw):
        raise ExcludedTargetPolicyError(f"{field} contains control characters")
    if not raw.strip():
        return ()
    parts = [part.strip() for part in raw.split(",")]
    if any(not part for part in parts):
        raise ExcludedTargetPolicyError(f"{field} contains an empty comma-separated PID")
    return tuple(sorted({_validate_pid(part, field=field) for part in parts}))


def _normalize_iter_tokens(values: Iterable[Any] | None, *, field: str) -> tuple[str, ...]:
    if values is None:
        return ()
    if isinstance(values, (str, bytes)):
        raise ExcludedTargetPolicyError(f"{field} must be a list of strings")
    out: set[str] = set()
    for item in values:
        out.add(_validate_text_token(item, field=field))
    return tuple(sorted(out))


def _normalize_iter_pids(values: Iterable[Any] | None, *, field: str) -> tuple[int, ...]:
    if values is None:
        return ()
    if isinstance(values, (str, bytes)):
        raise ExcludedTargetPolicyError(f"{field} must be a list of positive integers")
    out: set[int] = set()
    for item in values:
        out.add(_validate_pid(item, field=field))
    return tuple(sorted(out))


def outer_app_bundle(exe_path: str | None) -> Path | None:
    """Return the outermost ``*.app`` directory containing ``exe_path``, or None."""
    if not exe_path:
        return None
    parts = Path(exe_path).parts
    for idx, part in enumerate(parts):
        if part.endswith(".app"):
            return Path(*parts[: idx + 1])
    return None


@functools.lru_cache(maxsize=128)
def _cached_plist_bundle_id(plist_path: str, mtime_ns: int) -> str:
    del mtime_ns
    try:
        with Path(plist_path).open("rb") as fh:
            data = plistlib.load(fh)
    except (OSError, ValueError, plistlib.InvalidFileException):
        return ""
    raw = data.get("CFBundleIdentifier") if isinstance(data, dict) else None
    return raw.strip() if isinstance(raw, str) else ""


def bundle_id_from_app_path(app_path: Path | None) -> str:
    """Read ``CFBundleIdentifier`` from ``<app_path>/Contents/Info.plist``, or empty string."""
    if app_path is None:
        return ""
    plist = app_path / "Contents" / "Info.plist"
    try:
        st = plist.stat()
    except OSError:
        return ""
    return _cached_plist_bundle_id(str(plist), st.st_mtime_ns)


@dataclass(frozen=True)
class TargetIdentity:
    """Normalized identity attributes for a candidate desktop application or window."""

    pid: int | None = None
    app_name: str = ""
    bundle_id: str = ""
    wm_classes: tuple[str, ...] = ()
    exe_name: str = ""
    extra_app_names: tuple[str, ...] = ()
    extra_bundle_ids: tuple[str, ...] = ()

    def all_app_names(self) -> tuple[str, ...]:
        seen: set[str] = set()
        out: list[str] = []
        for raw in (self.app_name, *self.extra_app_names):
            cleaned = raw.strip() if isinstance(raw, str) else ""
            if cleaned and cleaned.casefold() not in seen:
                seen.add(cleaned.casefold())
                out.append(cleaned)
        return tuple(out)

    def all_bundle_ids(self) -> tuple[str, ...]:
        seen: set[str] = set()
        out: list[str] = []
        for raw in (self.bundle_id, *self.extra_bundle_ids):
            cleaned = raw.strip() if isinstance(raw, str) else ""
            if cleaned and cleaned.casefold() not in seen:
                seen.add(cleaned.casefold())
                out.append(cleaned)
        return tuple(out)

    def to_record(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        if self.pid is not None:
            out["pid"] = self.pid
        if self.app_name:
            out["app_name"] = self.app_name
        if self.extra_app_names:
            out["extra_app_names"] = list(self.extra_app_names)
        if self.bundle_id:
            out["bundle_id"] = self.bundle_id
        if self.extra_bundle_ids:
            out["extra_bundle_ids"] = list(self.extra_bundle_ids)
        if self.wm_classes:
            out["wm_classes"] = list(self.wm_classes)
        if self.exe_name:
            out["exe_name"] = self.exe_name
        return out


@dataclass(frozen=True)
class ExclusionPolicy:
    """Immutable, monotonic set of excluded desktop target identities."""

    bundle_ids: tuple[str, ...] = ()
    pids: tuple[int, ...] = ()
    wm_classes: tuple[str, ...] = ()
    app_names: tuple[str, ...] = ()
    host_detected: bool = False

    @property
    def empty(self) -> bool:
        return not (self.bundle_ids or self.pids or self.wm_classes or self.app_names)

    def union(self, other: ExclusionPolicy | None) -> ExclusionPolicy:
        if other is None or (other.empty and not other.host_detected):
            return self
        if self.empty and not self.host_detected:
            return other
        return ExclusionPolicy(
            bundle_ids=tuple(sorted(set(self.bundle_ids) | set(other.bundle_ids))),
            pids=tuple(sorted(set(self.pids) | set(other.pids))),
            wm_classes=tuple(sorted(set(self.wm_classes) | set(other.wm_classes))),
            app_names=tuple(sorted(set(self.app_names) | set(other.app_names))),
            host_detected=self.host_detected or other.host_detected,
        )

    def __or__(self, other: ExclusionPolicy | None) -> ExclusionPolicy:
        return self.union(other)

    def to_record(self) -> dict[str, Any]:
        if self.empty and not self.host_detected:
            return {}
        return {
            "bundle_ids": list(self.bundle_ids),
            "pids": list(self.pids),
            "wm_classes": list(self.wm_classes),
            "app_names": list(self.app_names),
            "host_detected": bool(self.host_detected),
        }

    @classmethod
    def from_record(cls, raw: Any) -> ExclusionPolicy:
        if not raw:
            return cls()
        if not isinstance(raw, Mapping):
            raise ExcludedTargetPolicyError("excluded_targets in session state must be a JSON object")
        allowed_keys = {"bundle_ids", "pids", "wm_classes", "app_names", "host_detected"}
        unknown = set(raw) - allowed_keys
        if unknown:
            raise ExcludedTargetPolicyError(f"excluded_targets has unsupported fields: {sorted(unknown)}")
        host_detected = raw.get("host_detected", False)
        if not isinstance(host_detected, bool):
            raise ExcludedTargetPolicyError("excluded_targets.host_detected must be a boolean")
        return cls(
            bundle_ids=_normalize_iter_tokens(raw.get("bundle_ids"), field="excluded_targets.bundle_ids"),
            pids=_normalize_iter_pids(raw.get("pids"), field="excluded_targets.pids"),
            wm_classes=_normalize_iter_tokens(raw.get("wm_classes"), field="excluded_targets.wm_classes"),
            app_names=_normalize_iter_tokens(raw.get("app_names"), field="excluded_targets.app_names"),
            host_detected=host_detected,
        )

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> ExclusionPolicy:
        source = os.environ if env is None else env
        return cls(
            bundle_ids=_parse_csv_tokens(source.get(ENV_BUNDLE_IDS), field=ENV_BUNDLE_IDS),
            pids=_parse_csv_pids(source.get(ENV_PIDS), field=ENV_PIDS),
            wm_classes=_parse_csv_tokens(source.get(ENV_WM_CLASSES), field=ENV_WM_CLASSES),
            app_names=_parse_csv_tokens(source.get(ENV_APPS), field=ENV_APPS),
        )

    @classmethod
    def from_args(cls, args: Any) -> ExclusionPolicy:
        if args is None:
            return cls()
        bundle_ids: list[str] = []
        for item in getattr(args, "exclude_bundle_id", None) or ():
            bundle_ids.extend(_parse_csv_tokens(item, field="--exclude-bundle-id"))
        pids: list[int] = []
        for item in getattr(args, "exclude_pid", None) or ():
            if isinstance(item, str):
                pids.extend(_parse_csv_pids(item, field="--exclude-pid"))
            else:
                pids.append(_validate_pid(item, field="--exclude-pid"))
        wm_classes: list[str] = []
        for item in getattr(args, "exclude_wm_class", None) or ():
            wm_classes.extend(_parse_csv_tokens(item, field="--exclude-wm-class"))
        app_names: list[str] = []
        for item in getattr(args, "exclude_app", None) or ():
            app_names.extend(_parse_csv_tokens(item, field="--exclude-app"))
        return cls(
            bundle_ids=tuple(sorted(set(bundle_ids))),
            pids=tuple(sorted(set(pids))),
            wm_classes=tuple(sorted(set(wm_classes))),
            app_names=tuple(sorted(set(app_names))),
        )

    def match(self, target: TargetIdentity) -> tuple[str, str] | None:
        """Return ``(matched_by, matched_value)`` if ``target`` is excluded, else None."""
        if self.empty:
            return None
        if target.pid is not None and target.pid in self.pids:
            return ("pid", str(target.pid))
        for bid in target.all_bundle_ids():
            bundle_cf = bid.casefold()
            if bundle_cf in self.bundle_ids or bundle_cf in self.wm_classes:
                return ("bundle_id", bid)
        for wm in target.wm_classes:
            wm_cf = wm.strip().casefold()
            if wm_cf and (wm_cf in self.wm_classes or wm_cf in self.bundle_ids):
                return ("wm_class", wm.strip())
        exe_cf = target.exe_name.strip().casefold() if target.exe_name else ""
        if exe_cf and (exe_cf in self.wm_classes or exe_cf in self.app_names):
            return ("wm_class", target.exe_name.strip())
        for name in target.all_app_names():
            app_cf = name.casefold()
            if app_cf in self.app_names:
                return ("app_name", name)
            if app_cf in self.bundle_ids:
                return ("bundle_id", name)
            if app_cf in self.wm_classes:
                return ("wm_class", name)
            if sys.platform == "linux" and (self.app_names or self.wm_classes or self.bundle_ids):
                from jevdual.linux_guards import linux_desktop_aliases

                for alias in linux_desktop_aliases(name):
                    alias_cf = alias.strip().casefold()
                    if not alias_cf:
                        continue
                    if alias_cf in self.bundle_ids:
                        return ("bundle_id", alias.strip())
                    if alias_cf in self.wm_classes:
                        return ("wm_class", alias.strip())
                    if alias_cf in self.app_names:
                        return ("app_name", alias.strip())
        return None

    def require_allowed(self, target: TargetIdentity, *, context: str = "") -> None:
        """Raise :class:`ExcludedTargetRefusal` if ``target`` matches any exclusion rule."""
        hit = self.match(target)
        if hit is None:
            return
        matched_by, matched_value = hit
        label = target.app_name or target.bundle_id or (f"pid {target.pid}" if target.pid is not None else "target")
        prefix = f"{context}: " if context else ""
        origin = " (host self-window protection)" if self.host_detected else ""
        raise ExcludedTargetRefusal(
            f"{prefix}refusing target {label!r}: excluded by {matched_by}={matched_value!r}{origin}; nothing dispatched",
            matched_by=matched_by,
            matched_value=matched_value,
            target=target,
            host_detected=self.host_detected,
        )


def add_exclusion_arguments(parser: argparse.ArgumentParser) -> None:
    """Register repeatable target-exclusion CLI options on a subcommand parser."""
    parser.add_argument(
        "--exclude-bundle-id",
        action="append",
        default=[],
        metavar="ID",
        help="refuse binding or dispatching to this bundle ID (e.g. com.demogeek.desktop); repeatable",
    )
    parser.add_argument(
        "--exclude-pid",
        action="append",
        default=[],
        metavar="PID",
        help="refuse binding or dispatching to this exact positive process ID; repeatable",
    )
    parser.add_argument(
        "--exclude-wm-class",
        action="append",
        default=[],
        metavar="CLASS",
        help="refuse binding or dispatching to this Linux WM_CLASS / app_id; repeatable",
    )
    parser.add_argument(
        "--exclude-app",
        action="append",
        default=[],
        metavar="NAME",
        help="refuse binding or dispatching to this application display name; repeatable",
    )


def _macos_process_info(pid: int) -> dict[str, Any]:
    """Read macOS bundle ID, localized name, and executable path for ``pid``."""
    info: dict[str, Any] = {"pid": pid, "bundle_id": "", "app_name": "", "exe": ""}
    if sys.platform != "darwin" or pid <= 0:
        return info
    with contextlib.suppress(Exception):
        import AppKit

        running = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
        if running is not None:
            bid = running.bundleIdentifier()
            if isinstance(bid, str) and bid.strip():
                info["bundle_id"] = bid.strip()
            name = running.localizedName()
            if isinstance(name, str) and name.strip():
                info["app_name"] = name.strip()
    with contextlib.suppress(Exception):
        import psutil

        exe = psutil.Process(pid).exe()
        if isinstance(exe, str) and exe:
            info["exe"] = exe
            if not info["bundle_id"]:
                info["bundle_id"] = bundle_id_from_app_path(outer_app_bundle(exe))
    return info


def _linux_process_info(
    pid: int, *, window_id: int | None = None, include_window_classes: bool = False
) -> dict[str, Any]:
    """Read Linux exe, comm, and optional WM_CLASS / Hyprland class for ``pid``."""
    info: dict[str, Any] = {"pid": pid, "exe": "", "comm": "", "wm_classes": (), "bundle_id": "", "app_name": ""}
    if sys.platform != "linux" or pid <= 0:
        return info
    with contextlib.suppress(OSError):
        info["exe"] = os.readlink(f"/proc/{pid}/exe")
    with contextlib.suppress(OSError):
        info["comm"] = Path(f"/proc/{pid}/comm").read_text(encoding="utf-8", errors="replace").strip()
    if not info["exe"]:
        with contextlib.suppress(Exception):
            import psutil

            info["exe"] = psutil.Process(pid).exe()
    wm_classes: list[str] = []
    if include_window_classes:
        with contextlib.suppress(Exception):
            from jevdual.linux_guards import (
                parse_hyprland_clients,
                resolve_hyprland_app_identity,
            )
            from jevdual.linux_pointer import hyprland_ipc_query, hyprland_socket_path

            sock = hyprland_socket_path()
            if sock is not None:
                clients = parse_hyprland_clients(hyprland_ipc_query("j/clients", socket_path=sock))
                for client in clients:
                    if client.pid != pid:
                        continue
                    for tok in (client.app_class, client.initial_class):
                        if tok and tok.strip():
                            wm_classes.append(tok.strip())
                    ident = resolve_hyprland_app_identity(
                        client.app_class,
                        initial_class=client.initial_class,
                    )
                    if ident.get("bundle_id") and not info["bundle_id"]:
                        info["bundle_id"] = str(ident["bundle_id"])
                    if ident.get("name") and not info["app_name"]:
                        info["app_name"] = str(ident["name"])
                    for alias in ident.get("aliases") or ():
                        if isinstance(alias, str) and alias.strip():
                            wm_classes.append(alias.strip())
        if window_id is not None and window_id > 0 and os.environ.get("DISPLAY"):
            with contextlib.suppress(Exception):
                from jevdual import linux_x11

                scene = linux_x11.query_scene_state(pid, window_id)
                wm_val = (
                    (scene.get("app_class") or scene.get("wm_class"))
                    if isinstance(scene, dict)
                    else None
                )
                if isinstance(wm_val, str) and wm_val.strip():
                    wm_classes.append(wm_val.strip())
    if wm_classes:
        info["wm_classes"] = tuple(sorted(set(wm_classes), key=str.casefold))
    return info


def _walk_ancestors(start_pid: int) -> list[dict[str, Any]]:
    """Return ancestor process records starting at ``start_pid``'s parent up to PID 1."""
    ancestors: list[dict[str, Any]] = []
    seen: set[int] = {start_pid}
    try:
        import psutil

        current_pid = psutil.Process(start_pid).ppid()
    except Exception:  # noqa: BLE001 - fall back to os.getppid for current process
        current_pid = os.getppid() if start_pid == os.getpid() else 0

    for _ in range(_MAX_ANCESTOR_DEPTH):
        if current_pid <= 1 or current_pid in seen:
            break
        seen.add(current_pid)
        rec: dict[str, Any] = {
            "pid": current_pid,
            "ppid": 0,
            "exe": "",
            "comm": "",
            "bundle_id": "",
            "app_name": "",
        }
        next_pid = 0
        try:
            import psutil

            proc = psutil.Process(current_pid)
            next_pid = int(proc.ppid())
            rec["ppid"] = next_pid
            with contextlib.suppress(Exception):
                rec["exe"] = proc.exe() or ""
            with contextlib.suppress(Exception):
                rec["comm"] = proc.name() or ""
        except Exception:  # noqa: BLE001 - permission denied or exited ancestor
            if sys.platform == "linux":
                with contextlib.suppress(OSError, ValueError):
                    stat = Path(f"/proc/{current_pid}/stat").read_text(encoding="utf-8", errors="replace")
                    rparen = stat.rfind(")")
                    if rparen != -1:
                        fields = stat[rparen + 2 :].split()
                        if len(fields) >= 2:
                            next_pid = int(fields[1])
                            rec["ppid"] = next_pid
        if sys.platform == "darwin":
            mac = _macos_process_info(current_pid)
            rec["bundle_id"] = mac.get("bundle_id") or ""
            rec["app_name"] = mac.get("app_name") or ""
            if mac.get("exe") and not rec["exe"]:
                rec["exe"] = mac["exe"]
            if rec["exe"] and not rec["bundle_id"]:
                rec["bundle_id"] = bundle_id_from_app_path(outer_app_bundle(rec["exe"]))
        elif sys.platform == "linux":
            lin = _linux_process_info(current_pid, include_window_classes=False)
            if lin.get("exe") and not rec["exe"]:
                rec["exe"] = lin["exe"]
            if lin.get("comm") and not rec["comm"]:
                rec["comm"] = lin["comm"]
        ancestors.append(rec)
        current_pid = next_pid
    return ancestors


_DEFAULT_WALK_ANCESTORS = _walk_ancestors


def _is_demogeek_process(rec: Mapping[str, Any]) -> bool:
    bid = str(rec.get("bundle_id") or "").strip().casefold()
    if bid == DEMOGEEK_BUNDLE_ID:
        return True
    exe = str(rec.get("exe") or "").strip()
    if exe:
        base = Path(exe).name.casefold()
        if base in DEMOGEEK_EXE_NAMES:
            return True
        bundle_path = outer_app_bundle(exe)
        if bundle_path is not None:
            plist_bid = bundle_id_from_app_path(bundle_path).casefold()
            if plist_bid == DEMOGEEK_BUNDLE_ID:
                return True
    comm = str(rec.get("comm") or "").strip().casefold()
    return comm in DEMOGEEK_EXE_NAMES


def _parse_exclude_host_env(env: Mapping[str, str]) -> bool:
    raw = env.get(ENV_EXCLUDE_HOST)
    if raw is None:
        return False
    if not isinstance(raw, str):
        raise ExcludedTargetPolicyError(f"{ENV_EXCLUDE_HOST} must be a string")
    low = raw.strip().casefold()
    if low in _FALSY:
        return False
    if low in _TRUTHY:
        return True
    raise ExcludedTargetPolicyError(f"{ENV_EXCLUDE_HOST} must be 0/1/true/false, got {raw!r}")


def detect_host_exclusions(
    *,
    pid: int | None = None,
    env: Mapping[str, str] | None = None,
    ancestor_probe: Callable[[int], list[dict[str, Any]]] | None = None,
) -> ExclusionPolicy:
    """Detect self-window exclusion rules when launched from DemoGeek (or with ``FOOTWORK_EXCLUDE_HOST=1``)."""
    source_env = os.environ if env is None else env
    exclude_direct_host = _parse_exclude_host_env(source_env)

    if ancestor_probe is not None:
        ancestors = list(ancestor_probe(os.getpid() if pid is None else pid))
    elif pid is not None:
        ancestors = _walk_ancestors(pid)
    elif _walk_ancestors is not _DEFAULT_WALK_ANCESTORS:
        ancestors = list(_walk_ancestors(os.getpid()))
    else:
        cache_key = (os.getpid(), os.getppid())
        cached = _ANCESTOR_CACHE.get(cache_key)
        if cached is None:
            cached = tuple(_walk_ancestors(cache_key[0]))
            _ANCESTOR_CACHE[cache_key] = cached
        ancestors = list(cached)

    policy = ExclusionPolicy()
    demogeek_pids = [
        int(rec["pid"])
        for rec in ancestors
        if isinstance(rec.get("pid"), int) and rec["pid"] > 0 and _is_demogeek_process(rec)
    ]
    if demogeek_pids:
        policy = policy.union(
            ExclusionPolicy(
                bundle_ids=(DEMOGEEK_BUNDLE_ID,),
                pids=tuple(sorted(set(demogeek_pids))),
                wm_classes=DEMOGEEK_WM_CLASSES,
                app_names=DEMOGEEK_APP_NAMES,
                host_detected=True,
            )
        )
    if exclude_direct_host and ancestors:
        parent = ancestors[0]
        p_pid = parent.get("pid")
        p_pids = (int(p_pid),) if isinstance(p_pid, int) and p_pid > 0 else ()
        p_bid = str(parent.get("bundle_id") or "").strip().casefold()
        p_exe = Path(str(parent.get("exe") or "")).name.casefold() if parent.get("exe") else ""
        p_comm = str(parent.get("comm") or "").strip().casefold()
        p_app = str(parent.get("app_name") or "").strip().casefold()
        wm_set = {tok for tok in (p_exe, p_comm) if tok}
        policy = policy.union(
            ExclusionPolicy(
                bundle_ids=(p_bid,) if p_bid else (),
                pids=p_pids,
                wm_classes=tuple(sorted(wm_set)),
                app_names=(p_app,) if p_app else (),
                host_detected=True,
            )
        )
    return policy


def active_exclusion_policy(
    *,
    args: Any = None,
    session_record: Any = None,
    env: Mapping[str, str] | None = None,
    ancestor_probe: Callable[[int], list[dict[str, Any]]] | None = None,
) -> ExclusionPolicy:
    """Compute the monotonic union of scoped, session, environment, CLI, and host-detected exclusions."""
    scoped = _SCOPED_EXCLUSION_POLICY.get()
    return (
        (scoped if scoped is not None else ExclusionPolicy())
        | ExclusionPolicy.from_record(session_record)
        | ExclusionPolicy.from_env(env)
        | ExclusionPolicy.from_args(args)
        | detect_host_exclusions(env=env, ancestor_probe=ancestor_probe)
    )


def process_identity(
    pid: int | None,
    *,
    window_id: int | None = None,
    app_name: str = "",
    bundle_id: str = "",
    wm_classes: Iterable[str] = (),
    exe_name: str = "",
    apps: Iterable[Any] | None = None,
    include_window_classes: bool = False,
) -> TargetIdentity:
    """Resolve full :class:`TargetIdentity` for ``pid`` combined with driver/caller metadata."""
    resolved_name = (app_name or "").strip()
    resolved_bundle = (bundle_id or "").strip()
    resolved_exe = (exe_name or "").strip()
    resolved_wm = {tok.strip() for tok in wm_classes if isinstance(tok, str) and tok.strip()}
    extra_names: list[str] = []
    extra_bundles: list[str] = []

    def _add_name(candidate: str) -> None:
        nonlocal resolved_name
        cleaned = candidate.strip()
        if not cleaned:
            return
        if not resolved_name:
            resolved_name = cleaned
        elif cleaned.casefold() != resolved_name.casefold() and all(
            cleaned.casefold() != existing.casefold() for existing in extra_names
        ):
            extra_names.append(cleaned)

    def _add_bundle(candidate: str) -> None:
        nonlocal resolved_bundle
        cleaned = candidate.strip()
        if not cleaned:
            return
        if not resolved_bundle:
            resolved_bundle = cleaned
        elif cleaned.casefold() != resolved_bundle.casefold() and all(
            cleaned.casefold() != existing.casefold() for existing in extra_bundles
        ):
            extra_bundles.append(cleaned)

    if pid is not None and pid > 0 and apps is not None:
        for row in apps:
            if getattr(row, "pid", None) != pid:
                continue
            r_bundle = str(getattr(row, "bundle_id", None) or "").strip()
            if r_bundle:
                _add_bundle(r_bundle)
            r_name = str(getattr(row, "name", None) or "").strip()
            if r_name:
                _add_name(r_name)
            r_wm = getattr(row, "wm_class", None) or getattr(row, "window_class", None)
            if isinstance(r_wm, str) and r_wm.strip():
                resolved_wm.add(r_wm.strip())

    if pid is not None and pid > 0:
        if sys.platform == "darwin":
            mac = _macos_process_info(pid)
            if mac.get("bundle_id"):
                _add_bundle(str(mac["bundle_id"]))
            if mac.get("app_name"):
                _add_name(str(mac["app_name"]))
            if mac.get("exe") and not resolved_exe:
                resolved_exe = Path(str(mac["exe"])).name
        elif sys.platform == "linux":
            lin = _linux_process_info(
                pid, window_id=window_id, include_window_classes=include_window_classes
            )
            if lin.get("exe") and not resolved_exe:
                resolved_exe = Path(str(lin["exe"])).name
            if lin.get("comm"):
                resolved_wm.add(str(lin["comm"]))
            if lin.get("bundle_id"):
                _add_bundle(str(lin["bundle_id"]))
            if lin.get("app_name"):
                _add_name(str(lin["app_name"]))
            for tok in lin.get("wm_classes") or ():
                if isinstance(tok, str) and tok.strip():
                    resolved_wm.add(tok.strip())

    return TargetIdentity(
        pid=pid if (pid is not None and pid > 0) else None,
        app_name=resolved_name,
        bundle_id=resolved_bundle,
        wm_classes=tuple(sorted(resolved_wm, key=str.casefold)),
        exe_name=resolved_exe,
        extra_app_names=tuple(extra_names),
        extra_bundle_ids=tuple(extra_bundles),
    )


async def resolve_driver_target_identity(
    driver: Any,
    pid: int | None,
    *,
    window_id: int | None = None,
    app_name: str = "",
    bundle_id: str = "",
    wm_classes: Iterable[str] = (),
    policy: ExclusionPolicy | None = None,
) -> TargetIdentity:
    """Resolve target identity, querying ``driver.list_apps`` only when needed by a non-empty policy."""
    apps: list[Any] | None = None
    needs_apps = (
        driver is not None
        and pid is not None
        and pid > 0
        and not bundle_id
        and (policy is None or (not policy.empty and bool(policy.bundle_ids or policy.wm_classes or policy.app_names)))
    )
    if needs_apps:
        with contextlib.suppress(Exception):
            from jevdual.effectors.cua import list_apps_input

            res = await driver.list_apps(list_apps_input())
            apps = list(getattr(res, "apps", ()) or ())
    include_wm = bool(policy is None or (not policy.empty and (policy.wm_classes or policy.bundle_ids)))
    return process_identity(
        pid,
        window_id=window_id,
        app_name=app_name,
        bundle_id=bundle_id,
        wm_classes=wm_classes,
        apps=apps,
        include_window_classes=include_wm,
    )
