"""The Driver's browser mode for a Chrome that footwork owns (P6, 2026-09-25).

The accessibility route cannot type into a browser the person is using: the Driver refuses
background keyboard input to a process with several windows and the session window cannot become
key while the person works. The Driver's browser tools act over a DevTools endpoint instead:
``get_browser_state`` binds a native window to a CDP target and returns a semantic snapshot with
short-lived refs, ``browser_type`` and ``browser_click`` act on refs, ``browser_navigate`` opens a
URL. Nothing is foregrounded.

footwork launches its own Chrome (``launch_chrome``): the system Chrome binary, a profile directory
of its own under ``~/.config/jevdual`` that the person signs into once, and a loopback debugging
port. Attaching to it is an existing-profile attachment, which the Driver authorizes only through a
host callback: :class:`FootworkAuthorizationHost` allows exactly the process footwork launched (pid
and executable in the request's resource) and denies anything else. The Driver never sees the
person's own Chrome profile.
"""

from __future__ import annotations

import asyncio
import dataclasses
import logging
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar

from jevdual.action_timing import span
from jevdual.effectors.base import BrowserBinding, BrowserOperations, BrowserReply
from jevdual.effectors.cdp.launch import BACKGROUND_FLAGS, is_snap_browser
from jevdual.filmed import Filmed
from jevdual.menu import Candidate, Menu, _tri, control_state, peer_position

log = logging.getLogger("jevdual.browser")

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
PROFILE_DIR = Path(
    os.environ.get("FOOTWORK_CHROME_PROFILE", str(Path.home() / ".config/jevdual/chrome-profile"))
)
PORT = int(os.environ.get("FOOTWORK_CHROME_PORT", "9333"))
SESSION_LABEL = "footwork"
#: seconds a new launch gets to put its own window on screen before a recovery window is opened
RECOVERY_GRACE_S = 5.0
_CHROME_LAUNCHES: dict[int, subprocess.Popen] = {}
_TRUNCATION_MARKER = "\n... [truncated] ...\n"
_PAGE_TEXT_LIMIT = 6000


def _browser_candidates() -> list[str]:
    if sys.platform == "darwin":
        return [CHROME]
    if sys.platform == "linux":
        # Prefer real Chrome/Chromium binaries ahead of distro wrapper scripts (such as
        # /usr/bin/google-chrome-stable that source user ~/.config/chrome-flags.conf).
        return [
            "/opt/google/chrome/chrome",
            "/opt/google/chrome/google-chrome",
            "/opt/chromium/chrome",
            "/opt/chromium/chromium",
            "/usr/lib/chromium/chromium",
            "/usr/lib/chromium-browser/chromium-browser",
            *filter(
                None,
                (
                    shutil.which(name)
                    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser")
                ),
            ),
        ]
    return []


def chrome_executable() -> str:
    """Resolve an existing non-Snap browser; never download one or ignore a broken explicit override."""
    override = os.environ.get("FOOTWORK_CHROME_EXECUTABLE")
    candidates = [override] if override is not None else _browser_candidates()
    for candidate in candidates:
        path = Path(candidate).expanduser()
        if path.is_file() and os.access(path, os.X_OK):
            if sys.platform == "linux" and is_snap_browser(path):
                if override is not None:
                    raise RuntimeError(
                        "Snap Chromium wrapper is unsupported; set FOOTWORK_CHROME_EXECUTABLE to a non-Snap browser binary"
                    )
                continue
            return str(path.resolve())
    raise RuntimeError(
        "Chrome executable unavailable; set FOOTWORK_CHROME_EXECUTABLE to the installed browser binary"
    )


def durable_authority_refusal() -> dict[str, Any]:
    """Describe the missing custody contract without preparing or launching Chrome.

    Current tab handles are connection-local, URL rebinding is not persistent
    identity, and browser replies carry no qualified delivery receipt. A durable
    authority database must not turn those legacy mechanics into guarantees.
    """
    return {
        "code": "browser_authority_unqualified",
        "surface": "browser",
        "dispatched": False,
        "missing_capabilities": [
            "persistent_browser_context_and_tab_identity",
            "document_generation_bound_input",
            "qualified_browser_delivery_receipt",
        ],
        "message": "Durable browser admission is unavailable; no browser was launched or input sent.",
    }


#: semantic roles that take text
_TEXT_ROLES = {"textbox", "searchbox", "inputtime", "inputdate", "combobox", "spinbutton"}


def _page_key(url: str) -> str:
    """A page's identity for binding: the URL without its fragment or a trailing slash."""
    base = url.split("#", 1)[0]
    return base.removesuffix("/")


def chrome_pid() -> int | None:
    """Find the one owned browser root, never a regex match or a renderer process."""
    import psutil

    executable = chrome_executable()
    required = {f"--user-data-dir={PROFILE_DIR}", f"--remote-debugging-port={PORT}"}
    pids = []
    for process in psutil.process_iter(["pid", "cmdline", "exe", "uids"]):
        info = process.info
        args = info.get("cmdline") or []
        owner = info.get("uids")
        if (
            required.issubset(args)
            and not any(arg.startswith("--type=") for arg in args)
            and info.get("exe")
            and str(Path(info["exe"]).resolve()) == executable
            and owner is not None
            and owner.real == os.getuid()
        ):
            pids.append(info["pid"])
    if len(pids) > 1:
        raise RuntimeError("multiple browser processes match the owned profile; refusing ambiguous attachment")
    return pids[0] if pids else None


def _incarnation(pid: int) -> float:
    import psutil

    return psutil.Process(pid).create_time()


#: Chrome builds the accessibility tree of a page, and shows the page's web area in its window, only when
#: it has been launched to or a client it accepts has asked. A filmed take maps every page position
#: from that web area's origin, and four of five live starts on a Chrome launched without this switch
#: found none in eight seconds, the request refused each time (FP87). Only the launch a filmed start
#: makes carries it (``page_accessibility``); every other launch is as it was. It is not one of the
#: arguments a running browser is recognised by (``chrome_pid``).
ACCESSIBILITY_SWITCH = "--force-renderer-accessibility"


class NativeWaylandBrowserWindow(RuntimeError):
    """Raised when Footwork's Chrome mapped a native Wayland window that CUA X11 cannot bind."""

    code = "browser_window_native_wayland"
    hint = (
        "stop any running Footwork Chrome, ensure an X11/XWayland display socket is reachable, "
        "and re-run with FOOTWORK_CHROME_OZONE=x11"
    )


def _ozone_x11_enabled() -> bool:
    return sys.platform == "linux" and os.environ.get("FOOTWORK_CHROME_OZONE", "").strip().casefold() == "x11"


def _hyprland_native_wayland_chrome(pid: int) -> bool:
    """True when Hyprland IPC shows a mapped native Wayland client owned by ``pid`` (or its direct child)."""
    if sys.platform != "linux":
        return False
    from jevdual.linux_guards import parse_hyprland_clients
    from jevdual.linux_pointer import LinuxPointerUnavailable, hyprland_ipc_query, hyprland_socket_path

    sock = hyprland_socket_path()
    if sock is None:
        return False
    try:
        clients = parse_hyprland_clients(hyprland_ipc_query("j/clients", socket_path=sock))
    except (OSError, ValueError, TypeError, LinuxPointerUnavailable):
        return False
    for client in clients:
        if not client.mapped or client.hidden or client.xwayland is not False:
            continue
        if client.pid == pid:
            return True
        try:
            import psutil

            if psutil.Process(client.pid).ppid() == pid:
                return True
        except (OSError, psutil.Error):
            pass
    return False


def _platform_keychain_flags() -> list[str]:
    """Prevent macOS Keychain / Linux Safe Storage prompts from stalling owned Chrome (cua #7383)."""
    if sys.platform == "darwin":
        return ["--use-mock-keychain"]
    if sys.platform == "linux":
        return ["--password-store=basic"]
    return []


def _chrome_env(profile_dir: Path | None = None) -> dict[str, str]:
    """Isolate XDG_CONFIG_HOME so ~/.config/chrome-flags.conf cannot pollute owned Chrome."""
    env = os.environ.copy()
    base = profile_dir if profile_dir is not None else PROFILE_DIR
    env["XDG_CONFIG_HOME"] = str(base / ".xdg-config")
    return env


def _chrome_args(url: str | None = None, *, new_window: bool = False,
                 page_accessibility: bool = False, ozone_x11: bool = False) -> list[str]:
    """The launch's arguments. ``page_accessibility`` and ``ozone_x11`` add only their switch."""
    args = [chrome_executable(), f"--user-data-dir={PROFILE_DIR}", f"--remote-debugging-port={PORT}",
            "--remote-debugging-address=127.0.0.1", "--no-first-run", "--no-default-browser-check",
            "--window-size=1200,900", *_platform_keychain_flags(), *BACKGROUND_FLAGS]
    if ozone_x11:
        args.append("--ozone-platform=x11")
    if page_accessibility:
        args.append(ACCESSIBILITY_SWITCH)
    if new_window:
        args.append('--new-window')
    if url:
        args.append(url)
    return args


def _recovery_flags(pid: int, incarnation: float) -> list[str]:
    """Preserve only the existing root's explicitly chosen sandbox mode.

    Chromium checks sandbox prerequisites even in a secondary singleton helper.
    Normal launches never add this flag, and arbitrary root arguments are not
    copied into a new command. The pinned root must still own the exact profile.
    """
    import psutil

    process = psutil.Process(pid)
    with process.oneshot():
        if chrome_pid() != pid or process.create_time() != incarnation:
            raise RuntimeError('owned Chrome identity changed before recovery launch')
        args = process.cmdline()
    return ['--no-sandbox'] if '--no-sandbox' in args else []


def _begin_chrome(url: str | None, *, page_accessibility: bool = False) -> tuple[int, subprocess.Popen | None]:
    for pid, handle in list(_CHROME_LAUNCHES.items()):
        if handle.poll() is not None:
            del _CHROME_LAUNCHES[pid]
    pid = chrome_pid()
    if pid is not None:
        return pid, None
    from jevdual.coordination import checkpoint

    checkpoint()
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    process = subprocess.Popen(_chrome_args(url, page_accessibility=page_accessibility, ozone_x11=_ozone_x11_enabled()),
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               start_new_session=True, env=_chrome_env())
    _CHROME_LAUNCHES[process.pid] = process
    return process.pid, process


def _stop_launch(process: subprocess.Popen | None) -> None:
    """Only a handle created here grants cleanup authority; never a discovered root."""
    if process is None:
        return
    if process.poll() is None:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait(timeout=1)
    _CHROME_LAUNCHES.pop(process.pid, None)


def launch_chrome(url: str | None = None, *, settle_s: float = 4.0) -> int:
    """Synchronous compatibility entrypoint; asynchronous binding owns its cancellation."""
    pid, process = _begin_chrome(url)
    try:
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if process is not None and process.poll() is not None:
                raise RuntimeError('owned Chrome exited before readiness')
            if chrome_pid() == pid:
                time.sleep(max(0, settle_s))
                return pid
            time.sleep(.1)
        raise RuntimeError("footwork's Chrome did not start")
    except BaseException:
        _stop_launch(process)
        raise


def _host_class(pid: int) -> Any:
    from jevdual.effectors import require_available

    require_available("browser")
    from jevdual.effectors.cua import authorization_host

    return authorization_host(pid, executable=chrome_executable(), owned_pid=lambda: chrome_pid())


def configured_driver(pid: int) -> Any:
    """Compatibility entrypoint for the owned-browser CUA effector."""
    from jevdual.effectors import browser_effector

    return browser_effector(pid, host_factory=_host_class)


@dataclass
class WebMenu:
    """A semantic snapshot as System 1 and the verifier read it (duck-typed like NativeMenu)."""

    menu: Menu
    snapshot_id: str
    refs: dict[int, str]
    app_name: str = "Google Chrome (footwork)"
    page_url: str = ""
    page_title: str = ""
    truncated: bool = False
    degraded: bool = False
    elements_complete: bool = True
    frames: dict[int, tuple[float, float, float, float]] = field(default_factory=dict)
    #: current value per text control, read by the authorization boundary's replacement rule
    values: dict[int, str] = field(default_factory=dict)
    #: One-shot readback of a lossy preview. Never feeds the grant or the menu.
    checked_projection: tuple[int, str] | None = field(default=None, repr=False)
    #: Coverage of the normalized semantic projection, not original webpage bytes.
    text_original_length: int | None = None
    text_truncated: bool = False
    value_truncated: tuple[int, ...] = ()
    #: Per-candidate identity fingerprint captured at observation time to guard against stale numeric IDs.
    fingerprints: dict[int, dict[str, Any]] = field(default_factory=dict)
    control_states: dict[int, dict[str, bool]] = field(default_factory=dict)

    def token(self, id: int) -> str | None:
        return self.refs.get(id)


def _truncate_head_tail(text: str, limit: int = _PAGE_TEXT_LIMIT) -> str:
    """Keep 80% head and 20% tail with a clear marker so bottom dialog controls survive truncation."""
    if len(text) <= limit:
        return text
    marker = _TRUNCATION_MARKER
    if limit <= len(marker) + 2:
        return text[:limit]
    budget = limit - len(marker)
    head = int(budget * 0.8)
    tail = budget - head
    return f"{text[:head]}{marker}{text[-tail:]}"


def target_fingerprint(
    c: Candidate,
    *,
    ref: str | None = None,
    backend_node_id: int | None = None,
    url: str | None = None,
) -> dict[str, Any]:
    """Stable identity fingerprint for a candidate on a browser snapshot."""
    fp: dict[str, Any] = {
        "id": c.id,
        "role": c.role,
        "label": c.label,
        "operations": tuple(c.operations),
        "section": c.section,
        "placeholder": c.placeholder,
    }
    if ref is not None:
        fp["ref"] = ref
    if backend_node_id is not None:
        fp["backend_node_id"] = backend_node_id
    if url is not None:
        fp["url"] = url
    return fp


def check_target_identity(
    prior: WebMenu | Candidate | dict[str, Any], current: WebMenu, id: int
) -> tuple[bool, str]:
    """Verify that numeric ``id`` in ``current`` still names the same target as ``prior``.

    Refuses before dispatch when DOM mutations shifted numeric IDs to a different control (e.g.,
    ``Directions`` -> ``Search`` on Google Maps) or rebound the same label to a different DOM node.
    """
    now = current.menu.candidate(id)
    if now is None or id not in current.refs:
        return False, f"id {id} is no longer on snapshot {current.snapshot_id}"

    if isinstance(prior, WebMenu):
        was = prior.menu.candidate(id)
        if was is None:
            return False, f"id {id} was not present on prior snapshot {prior.snapshot_id}"
        was_fp = prior.fingerprints.get(id) or target_fingerprint(was, url=prior.menu.url)
        now_fp = current.fingerprints.get(id) or target_fingerprint(now, url=current.menu.url)
        if was_fp.get("url") and now_fp.get("url") and was_fp["url"] != now_fp["url"]:
            return False, f"document URL changed from {was_fp['url']!r} to {now_fp['url']!r}; nothing dispatched"
        for key in ("role", "label", "section", "placeholder"):
            if was_fp.get(key) != now_fp.get(key):
                return (
                    False,
                    f"id {id} changed from {was.label!r} ({was.role}) to {now.label!r} ({now.role}); nothing dispatched",
                )
        if tuple(was_fp.get("operations") or ()) != tuple(now_fp.get("operations") or ()):
            return (
                False,
                f"id {id} ({now.label!r}) changed operations since prior observation; nothing dispatched",
            )
        if was_fp.get("backend_document") and was_fp["backend_document"] != now_fp.get("backend_document"):
            return False, f"id {id} changed documents; nothing dispatched"
        if isinstance(was_fp.get("backend_node_id"), int) and (
            now_fp.get("backend_node_id") != was_fp["backend_node_id"]
        ):
            return (
                False,
                f"id {id} ({now.label!r}) now points to a different DOM node; nothing dispatched",
            )
        was_peer = peer_position(prior.menu.candidates, id)
        now_peer = peer_position(current.menu.candidates, id)
        if was_peer is not None and was_peer[1] > 1 and was_peer != now_peer:
            return (
                False,
                f"id {id} ({now.label!r}) shifted peer position from {was_peer} to {now_peer}; nothing dispatched",
            )
        return True, ""

    if isinstance(prior, Candidate):
        expected = target_fingerprint(prior)
    elif isinstance(prior, dict):
        expected = prior
    else:
        return False, "invalid expected target identity"

    now_fp = current.fingerprints.get(id) or target_fingerprint(now, url=current.menu.url)
    if expected.get("url") and now_fp.get("url") and expected["url"] != now_fp["url"]:
        return False, f"document URL changed from {expected['url']!r} to {now_fp['url']!r}; nothing dispatched"
    for key in ("role", "label", "section", "placeholder"):
        if key in expected and expected.get(key) != now_fp.get(key):
            return (
                False,
                (
                    f"id {id} changed from {expected.get('label')!r} ({expected.get('role')}) "
                    f"to {now.label!r} ({now.role}); nothing dispatched"
                ),
            )
    if "operations" in expected and tuple(expected.get("operations") or ()) != tuple(now_fp.get("operations") or ()):
        return False, f"id {id} ({now.label!r}) changed operations; nothing dispatched"
    if expected.get("backend_document") and expected["backend_document"] != now_fp.get("backend_document"):
        return False, f"id {id} changed documents; nothing dispatched"
    if isinstance(expected.get("backend_node_id"), int) and (
        now_fp.get("backend_node_id") != expected["backend_node_id"]
    ):
        return False, f"id {id} ({now.label!r}) now points to a different DOM node; nothing dispatched"
    return True, ""


def _is_password_candidate(c: Candidate) -> bool:
    return c.role == "password" or c.input_type == "password"


def rematch_typed_field(
    before: WebMenu,
    after: WebMenu,
    target_id: int,
    intended_text: str,
    *,
    operation: str = "type",
) -> Candidate | None:
    """Locate a typed field in ``after`` even when typing replaced a placeholder label.

    On SPAs like Google Maps, typing into ``combobox 'Search Google Maps'`` replaces the placeholder
    accessible name with the typed value or an empty generic role (``'combobox'``). Rematching by
    stable identity or unique role + new value avoids false ``V3x`` ``unverifiable`` verdicts while
    never guessing among ambiguous peers or matching password fields.
    """
    prior = before.menu.candidate(target_id)
    if prior is None or _is_password_candidate(prior):
        return None
    typeable = [c for c in after.menu.candidates if "type" in c.operations and not _is_password_candidate(c)]
    if not typeable:
        return None

    # 1. Exact identity match (role, label, section, placeholder).
    exact = [
        c for c in typeable
        if (c.role, c.label, c.section, c.placeholder)
        == (prior.role, prior.label, prior.section, prior.placeholder)
    ]
    if len(exact) == 1:
        return exact[0]
    if len(exact) > 1:
        return next((c for c in exact if c.id == target_id), None)

    # 2. Stable backend DOM node identity match on the same document (survives placeholder->value
    #    label shifts without ever matching or confirming against an unrelated field).
    prior_fp = before.fingerprints.get(target_id) or {}
    prior_backend = prior_fp.get("backend_node_id")
    if isinstance(prior_backend, int):
        same_doc = not (before.menu.url and after.menu.url and before.menu.url != after.menu.url)
        if same_doc:
            by_node = [
                c for c in typeable
                if (after.fingerprints.get(c.id) or {}).get("backend_node_id") == prior_backend
            ]
            if len(by_node) == 1:
                return by_node[0]

    # Value-only rematching without stable recipient identity is unsafe (an unrelated field
    # already holding the intended text would falsely confirm a lost write); stay unverifiable.
    return None


def verify_typed_field(
    before: WebMenu,
    after: WebMenu,
    target_id: int,
    intended_text: str,
    *,
    operation: str = "type",
) -> tuple[str, str, Candidate | None]:
    """Verify a browser ``type``/``append`` postcondition with placeholder-to-value rematching."""
    prior = before.menu.candidate(target_id)
    if prior is None:
        return "unverifiable", f"id {target_id} was not on the prior observation", None
    if _is_password_candidate(prior):
        return "unverifiable", f"{prior.label!r} is a password field; its content cannot be read back", None
    matched = rematch_typed_field(before, after, target_id, intended_text, operation=operation)
    if matched is None:
        return "unverifiable", f"{prior.label!r} is not on the fresh observation as one field", None
    if matched.id in after.value_truncated:
        return "unverifiable", f"{prior.label!r} value preview is truncated; full comparison unavailable", matched
    expected = intended_text if operation == "type" else (prior.value or "") + intended_text
    holds = matched.value or ""
    if holds.rstrip() == expected.rstrip():
        return "confirmed", f"{prior.label!r} now holds {holds[:80]!r}", matched
    if prior.value is not None and holds == prior.value:
        return "suspected_noop", f"{prior.label!r} still holds {holds[:80]!r}", matched
    return "partial", f"{prior.label!r} changed and holds {holds[:80]!r}", matched


#: how far (CSS px) the centre ``DOM.getBoxModel`` reports may sit from the centre page script reports
LOCATE_TOLERANCE_PX = 2.0
#: how far (CSS px) a filmed target's centre may move while the pointer travels to it
DRIFT_TOLERANCE_PX = 0.5
Rect = tuple[float, float, float, float]


def pointer_shown(cursor: Any) -> bool:
    """Whether the system pointer shows over an element whose computed ``cursor`` is this.

    A page can hide the pointer over an element (``none``) or replace it with an image that may be
    empty or transparent, and a pointer's position then shows nothing on film. Only a single keyword
    other than ``none`` counts; the driver reports ``none`` under a pointer lock. The driver's two
    filmed deliveries apply the same rule in the turn they act."""
    return isinstance(cursor, str) and re.fullmatch(r"[a-z-]+", cursor) is not None and cursor != "none"


_FILMED_LOCATE_CAPABILITY_HINT = (
    "filmed-locate capability required; upgrade the Footwork desktop driver extra"
)


def _hidden(cursor: Any, where: str) -> str:
    if cursor is None:
        return (
            f"the configured browser driver did not say what the pointer looks like {where} "
            f"({_FILMED_LOCATE_CAPABILITY_HINT})"
        )
    return (f"the page hides or replaces the pointer {where} (cursor: {str(cursor)[:40]}); "
            "a filmed take needs the system pointer showing")


def located_rect(locate: Any, point: tuple[float, float] | None = None) -> tuple[Rect | None, str]:
    """A target's rectangle in viewport CSS px from the driver's ``locate`` block, when a filmed pointer
    can be put on it: ``(rect, "")``, or ``(None, why)``.

    The driver must have read the page in an isolated world, where the page's own script cannot answer
    for it, and must say it checks a filmed pointer's position inside the delivery itself
    (``filmed_delivery``): an older driver accepts the position with a click or a type and ignores it,
    and the driver that answers this is the one that will deliver. The target must be in the tab's own
    frame, in a document the browser is showing; at 100% page zoom and pinch scale 1, the only case in
    which viewport CSS px are screen points from the content origin; wholly inside the viewport and
    inside every ancestor that clips or scrolls its overflow, so the film shows the whole of what is
    acted on (the filmed delivery scrolls nothing, so it does not depend on this); hit at its centre
    (itself or something inside it), with the pointer showing there (``pointer_shown``); and where
    ``DOM.getBoxModel`` also puts it. With ``point`` (where the pointer was sent), that point must lie
    inside the rectangle and hit the target too, with the pointer showing there."""
    if not isinstance(locate, dict):
        return None, (
            f"the configured browser driver reported no position ({_FILMED_LOCATE_CAPABILITY_HINT})"
        )
    if locate.get("available") is not True:
        return None, f"the driver could not locate it ({locate.get('reason') or 'no reason given'})"
    if locate.get("world") != "isolated":
        return None, (
            "the configured browser driver did not read the page out of reach of the page's own script "
            f"({_FILMED_LOCATE_CAPABILITY_HINT})"
        )
    if locate.get("filmed_delivery") is not True:
        return None, (
            "the configured browser driver does not say it checks the pointer's position when it delivers "
            f"({_FILMED_LOCATE_CAPABILITY_HINT})"
        )

    def numbers(value: Any, keys: tuple[str, ...]) -> tuple[float, ...] | None:
        if not isinstance(value, dict):
            return None
        out = []
        for key in keys:
            item = value.get(key)
            if isinstance(item, bool) or not isinstance(item, (int, float)) or not math.isfinite(item):
                return None
            out.append(float(item))
        return tuple(out)

    rect = numbers(locate.get("rect"), ("x", "y", "width", "height"))
    view = numbers(locate.get("viewport"), ("width", "height", "zoom", "scale"))
    box = numbers(locate.get("box_center"), ("x", "y"))
    if rect is None or rect[2] <= 0 or rect[3] <= 0:
        return None, "the driver reported no usable rectangle"
    if view is None:
        return None, "the driver did not report the viewport's size, zoom and scale"
    if abs(view[2] - 1.0) > 1e-3 or abs(view[3] - 1.0) > 1e-3:
        return None, f"the page is at zoom {view[2]:g} and pinch scale {view[3]:g}; a filmed pointer needs both at 1"
    shown = locate.get("visibility_state")
    if shown != "visible":
        if shown is None:
            return None, (
                "the configured browser driver did not say whether the page is showing "
                f"({_FILMED_LOCATE_CAPABILITY_HINT})"
            )
        return None, f"the page is not showing (its document is {str(shown)[:20]!r}); its tab is not the one on screen"
    x, y, w, h = rect
    if x < -0.5 or y < -0.5 or x + w > view[0] + 0.5 or y + h > view[1] + 0.5:
        return None, "it is not wholly in view; a filmed take acts only on a target the film shows whole"
    clipped = locate.get("clipped")
    if clipped is not False:
        if clipped is not True:
            return None, (
                "the configured browser driver did not say whether a container clips it "
                f"({_FILMED_LOCATE_CAPABILITY_HINT})"
            )
        return None, ("a scrolling or clipping container hides part of it; a filmed take acts only on a "
                      "target the film shows whole")
    hit = locate.get("hit")
    if hit not in ("target", "descendant"):
        return None, ("another element is at its centre" if hit == "other" else "nothing is at its centre")
    if not pointer_shown(locate.get("cursor")):
        return None, _hidden(locate.get("cursor"), "over it")
    centre = (x + w / 2, y + h / 2)
    if box is None or math.dist(box, centre) > LOCATE_TOLERANCE_PX:
        return None, "its position could not be confirmed without page script"
    if point is not None:
        at = numbers(locate.get("point"), ("x", "y"))
        if at is None or math.dist(at, point) > 0.01:
            return None, "the driver did not report what is where the pointer landed"
        if not (x <= point[0] <= x + w and y <= point[1] <= y + h):
            return None, f"the pointer landed at {point[0]:.1f},{point[1]:.1f}, outside it"
        under = locate["point"].get("hit")
        if under not in ("target", "descendant"):
            return None, ("another element is under the pointer" if under == "other"
                          else "nothing of the page is under the pointer")
        if not pointer_shown(locate["point"].get("cursor")):
            return None, _hidden(locate["point"].get("cursor"), "where it landed")
    return rect, ""  # type: ignore[return-value]


def unfocused(locate: Any) -> str | None:
    """Why a located target cannot be typed into in a filmed take, or None when it can: it must already
    be the active element of its root. The filmed insert focuses nothing (a field can move when it
    gains focus, after the pointer was verified on it) and inserts only into the active element, so a
    field without focus is refused here, before the pointer moves. A filmed click on it gives it
    focus."""
    if not isinstance(locate, dict) or not isinstance(locate.get("focused"), bool):
        return (
            "the configured browser driver did not say whether it has focus "
            f"({_FILMED_LOCATE_CAPABILITY_HINT})"
        )
    if not locate["focused"]:
        return "it does not have focus; click it first, then type"
    return None


def _ref_index(ref: str) -> int:
    return int(ref.split(":", 1)[1])


def menu_from_semantic(s: dict[str, Any]) -> WebMenu:
    page = s.get("page") or {}
    snap = s.get("snapshot") or {}
    cands: list[Candidate] = []
    refs: dict[int, str] = {}
    fingerprints: dict[int, dict[str, Any]] = {}
    control_states: dict[int, dict[str, bool]] = {}
    for x in s.get("refs") or []:
        ref = x.get("ref") or ""
        try:
            rid = _ref_index(ref)
        except (IndexError, ValueError):
            continue
        role = str(x.get("role") or "element")
        states = x.get("states") or {}
        control_states[rid] = {k: v for k in ("enabled", "focused") if isinstance(v := states.get(k), bool)}
        if isinstance(states.get("disabled"), bool):
            control_states[rid]["enabled"] = not states["disabled"] and states.get("enabled") is not False
        acts = set(x.get("actions") or ())
        if role in _TEXT_ROLES or "type" in acts and "click" not in acts:
            ops: tuple[str, ...] = ("type",)
        else:
            ops = ("click",)
        label = str(x.get("name") or "").strip() or role
        raw_placeholder = x.get("placeholder") or states.get("placeholder")
        placeholder = str(raw_placeholder).strip()[:120] if isinstance(raw_placeholder, str) and raw_placeholder.strip() else None
        raw_section = x.get("section")
        section = str(raw_section).strip()[:120] if isinstance(raw_section, str) and raw_section.strip() else None
        cand = Candidate(
            id=rid,
            label=label[:120],
            role=role,
            operations=ops,  # type: ignore[arg-type]
            value=(str(x["value"])[:200] if x.get("value") not in (None, "") else None),
            input_type=("textarea" if states.get("editable") == "richtext" else None),
            # the Driver keeps CDP's AX states: checked/pressed are "true", "false" or "mixed";
            # selected/expanded are booleans. Unreported states stay None (not observed).
            checked=control_state(states.get("checked")),
            selected=_tri(states.get("selected")),
            expanded=_tri(states.get("expanded")),
            pressed=control_state(states.get("pressed")),
            section=section,
            placeholder=placeholder,
            offscreen=x.get("visibility") not in (None, "in_viewport", "near_viewport"),
        )
        cands.append(cand)
        refs[rid] = ref
        backend_id = x.get("backend_node_id")
        fingerprints[rid] = target_fingerprint(
            cand,
            ref=ref,
            backend_node_id=backend_id if isinstance(backend_id, int) else None,
            url=page.get("url") or None,
        )
    lines: list[str] = []
    for c in s.get("content_refs") or []:
        name = c.get("name")
        if name and c.get("role") in ("statictext", "heading", "link", "listitem", "cell", "paragraph"):
            t = " ".join(str(name).split())
            if t and (not lines or lines[-1] != t):
                lines.append(t)
    for c in cands:
        if c.value and c.value not in lines:
            lines.append(c.value)
    by_op: dict[str, tuple[Candidate, ...]] = {}
    for c in cands:
        for op in c.operations:
            by_op[op] = by_op.get(op, ()) + (c,)
    omitted = {k: v for k, v in (snap.get("omitted") or {}).items() if v}
    if not snap.get("complete", True):
        omitted["elements_incomplete"] = 1
    projected_text = "\n".join(lines)
    clipped_values = tuple(
        _ref_index(x["ref"])
        for x in s.get("refs") or []
        if x.get("ref") in refs.values() and len(str(x.get("value") or "")) > 200
    )
    if len(projected_text) > _PAGE_TEXT_LIMIT:
        omitted["text_truncated"] = 1
    if clipped_values:
        omitted["value_previews_truncated"] = len(clipped_values)
    menu = Menu(
        url=str(page.get("url") or ""),
        title=str(page.get("title") or ""),
        page_text=_truncate_head_tail(projected_text, _PAGE_TEXT_LIMIT),
        candidates=tuple(cands),
        by_operation=by_op,  # type: ignore[arg-type]
        omitted=omitted,
    )
    return WebMenu(
        menu=menu,
        snapshot_id=str(snap.get("id") or ""),
        refs=refs,
        values={c.id: c.value for c in cands if c.value},
        page_url=menu.url,
        page_title=menu.title,
        elements_complete=bool(snap.get("complete", True)),
        text_original_length=len(projected_text),
        text_truncated=len(projected_text) > _PAGE_TEXT_LIMIT,
        value_truncated=clipped_values,
        fingerprints=fingerprints,
        control_states=control_states,
    )


@dataclass
class BrowserEffect:
    """Duck-typed like NativeEffect for the session's receipt plumbing."""

    operation: str
    target: int
    label: str
    effect: str
    route: str | None = "cdp"
    evidence: tuple[str, ...] = ()
    summary: str = ""
    error_code: str | None = None
    #: False when the posture refused the step before anything reached the browser
    dispatched: bool | None = True
    #: the effector's own delivery word on a refusal ("unknown" after an acknowledged input), and
    #: whether it says a retry is safe. Carried for the record; a refusal alone never means not sent.
    delivery: str | None = None
    retryable: bool | None = None
    #: the effector's advisory recovery text and suggested call; diagnostic data, never agent-callable
    hint: str | None = None
    next_call: dict[str, Any] | None = None
    #: the effector's escalation advice (target, reason); diagnostic data, never a next step
    escalation: dict[str, Any] | None = None
    #: Actual wheel sends and offset observations. Never a captured-frame assertion.
    wheel_timeline: dict[str, Any] | None = None
    #: Two matching unfocused reads bracketing a filmed approach, plus an exact click acknowledgement.
    #: Ephemeral input for verifying an explicit focus wait. Never sufficient on its own.
    unfocused_field: Rect | None = None


#: effector effect words carried through unchanged. Each reads the target's state around the action
#: and settles nothing about the application. A non-error reply that says "refused" is not taken as
#: proof that nothing was sent, and any other or missing word is no evidence of an effect.
_CARRIED_EFFECTS = frozenset({"confirmed", "partial", "suspected_noop"})


def _refusal_message(reply: BrowserReply) -> str:
    return (reply.refusal.message if reply.refusal is not None else "") or reply.text


def _with_text(reply: BrowserReply) -> dict[str, Any]:
    """The reply as the compatibility ``attach`` result: its fields plus ``_text`` and ``_is_error``."""
    out = dict(reply.payload)
    out.setdefault("_text", reply.text)
    out.setdefault("_is_error", reply.is_error)
    return out


@dataclass
class _PacingScope:
    active: bool = True


_FAST_PACING: ContextVar[_PacingScope | None] = ContextVar("filmed_fast_pacing", default=None)


@contextmanager
def fast_pacing() -> Iterator[None]:
    """Opt one filmed browser command into shorter focus and typing waits."""
    scope = _PacingScope()
    token = _FAST_PACING.set(scope)
    try:
        yield
    finally:
        scope.active = False  # Also retire copies inherited by callbacks.
        _FAST_PACING.reset(token)


def fast_pacing_enabled() -> bool:
    scope = _FAST_PACING.get()
    return scope is not None and scope.active


class _MotionRequired(Exception):
    pass


class PacedFilmed(Filmed):
    """Allow a zero-post attempt using the normal admission, trace and continuity checks."""

    _stationary_only: ClassVar[ContextVar[bool]] = ContextVar("stationary_only", default=False)

    def stationary(self, here, end, *, target=None):
        stationary = super().stationary(here, end, target=target)
        # Decide inside _move, at the actual pointer read. A preliminary pointer
        # sample could race motion within the take's continuity tolerance.
        if self._stationary_only.get() and not stationary:
            raise _MotionRequired
        return stationary

    async def try_stationary(self, frame, label) -> bool:
        token = self._stationary_only.set(True)
        try:
            await self.approach(frame, label)
            return True
        except _MotionRequired:
            return False
        finally:
            self._stationary_only.reset(token)


class BrowserBridge:
    """One bound tab of footwork's Chrome. ``attach`` once per Driver process (each command)."""

    def __init__(
        self,
        driver: Any,
        pid: int,
        window_id: int,
        *,
        session: str = SESSION_LABEL,
        policy: Any = None,
        operations: BrowserOperations | None = None,
    ):
        from jevdual.effectors import browser_operations
        from jevdual.posture import ExecutionPolicy

        #: the driver's lifecycle (shutdown) stays with whoever created it; the bridge only acts
        self.driver = driver
        self.operations = operations or browser_operations(driver, session=session)
        self.pid = pid
        self.window_id = window_id
        self.session = session
        #: the execution posture (jevdual.posture): a replace-typed field selects the tab for about
        #: 100 ms (footwork-9c's tab probe, 2026-09-25), which is a foreground step for the posture
        self.policy = policy or ExecutionPolicy("background_only")
        self.target_id: str | None = None
        self.tab_id: str | None = None
        self.binding: BrowserBinding | None = None
        self.target_pin: dict[str, Any] = {}
        self.last: WebMenu | None = None
        #: last dispatched type/append action on this bridge, used on the immediate next observe()
        #: to rematch fields whose placeholder accessible name shifted after typing (V3x fix)
        self._last_typed: tuple[WebMenu, int, str, str] | None = None
        self._projection_check: Callable[[WebMenu], Awaitable[None]] | None = None
        #: Aggregate, text-free progress if cancellation interrupted a profiled insertion.
        self.interrupted_typing: dict[str, Any] | None = None
        #: filmed pointer mode (``jevdual.filmed``, B7): the real pointer travels onto each page target
        #: before the page action; set by the session from its filmed record
        self.filmed: Any = None
        #: with ``filmed``: ``scene(filmed, url)`` says why the take's recorded scene no longer holds, or
        #: None (``jevdual.filmed.browser_scene_change`` bound to this window, set by the session). A
        #: filmed bridge without one refuses every page action.
        self.scene: Any = None

    async def attach(self, *, tab_id: str | None = None, expect_url: str | None = None) -> dict[str, Any]:
        """Bind the window's browser target. With ``expect_url`` (the page a session last observed) the
        bridge binds the one tab showing that page, and refuses when none or several do. The Driver's tab
        ids are handles for one connection, new on every command (the Q13 oracle stage, 2026-09-28), so a
        session cannot carry them across commands. ``tab_id`` binds a handle within one connection.
        Without either, it takes the active tab (a new session)."""
        prep = await self.operations.prepare(pid=self.pid, window_id=self.window_id)
        if prep.status == "refused":
            raise RuntimeError(f"browser_prepare refused: {_refusal_message(prep)[:200]}")
        reply = await self.operations.bind(pid=self.pid, window_id=self.window_id)
        if reply.status != "ok":
            raise RuntimeError(f"bind refused: {_refusal_message(reply)[:200]}")
        bound = _with_text(reply)
        self.target_id = bound["target_id"]
        tabs = bound.get("tabs") or []
        self.binding = BrowserBinding(target_id=self.target_id, tabs=tuple(tabs))
        if tab_id is not None:
            if not any(t.get("tab_id") == tab_id for t in tabs):
                raise RuntimeError(
                    f"the session's tab {tab_id} is no longer in this window; nothing dispatched. "
                    "Start a new session on the tab you want."
                )
            self.tab_id = tab_id
            return bound
        if expect_url:
            want = _page_key(expect_url)
            same = [t for t in tabs if _page_key(str(t.get("url") or "")) == want]
            if not same:
                raise RuntimeError(
                    f"the session's page {expect_url} is no longer open in this window; nothing dispatched. "
                    "Start a new session on the tab you want."
                )
            if len(same) > 1:
                raise RuntimeError(
                    f"{len(same)} tabs show the session's page {expect_url}; cannot tell which is the session's; "
                    "nothing dispatched. Close the others or start a new session."
                )
            self.tab_id = same[0]["tab_id"]
            return bound
        active = next((t for t in tabs if t.get("active")), tabs[0] if tabs else None)
        if active is None:
            raise RuntimeError("bound target has no tab")
        self.tab_id = active["tab_id"]
        return bound

    async def _validate_pin(self, url: str | None = None) -> None:
        if self.target_pin:
            from jevdual.browser_target import resolve

            await resolve(self.pid, url=url, expected=self.target_pin)

    @staticmethod
    def _apply_placeholder_rematch(fresh: WebMenu, typed: tuple[WebMenu, int, str, str]) -> WebMenu:
        """Preserve the pre-type placeholder label when typing shifts an input's AX name to its value
        or empty generic role, so receipt verification confirms instead of returning false V3x."""
        before_nm, typed_id, intended, op = typed
        prior = before_nm.menu.candidate(typed_id)
        if prior is None or _is_password_candidate(prior):
            return fresh
        # Already matches by exact identity: leave unchanged.
        exact = [
            c for c in fresh.menu.candidates
            if "type" in c.operations
            and (c.role, c.label, c.section, c.placeholder)
            == (prior.role, prior.label, prior.section, prior.placeholder)
        ]
        if exact:
            return fresh
        matched = rematch_typed_field(before_nm, fresh, typed_id, intended, operation=op)
        if matched is None or matched.label == prior.label:
            return fresh
        prior_backend = (before_nm.fingerprints.get(typed_id) or {}).get("backend_node_id")
        matched_backend = (fresh.fingerprints.get(matched.id) or {}).get("backend_node_id")
        if not isinstance(prior_backend, int) or matched_backend != prior_backend:
            return fresh
        updated_cand = dataclasses.replace(
            matched,
            label=prior.label,
            role=prior.role if matched.role in _TEXT_ROLES and prior.role in _TEXT_ROLES else matched.role,
            section=prior.section if matched.section is None else matched.section,
            placeholder=prior.placeholder if matched.placeholder is None else matched.placeholder,
        )
        new_cands = tuple(updated_cand if c.id == matched.id else c for c in fresh.menu.candidates)
        by_op: dict[str, tuple[Candidate, ...]] = {}
        for c in new_cands:
            for cand_op in c.operations:
                by_op[cand_op] = by_op.get(cand_op, ()) + (c,)
        new_menu = dataclasses.replace(fresh.menu, candidates=new_cands, by_operation=by_op)  # type: ignore[arg-type]
        new_fps = dict(fresh.fingerprints)
        existing_fp = new_fps.get(matched.id) or {}
        new_fps[matched.id] = target_fingerprint(
            updated_cand,
            ref=fresh.refs.get(matched.id),
            backend_node_id=existing_fp.get("backend_node_id"),
            url=fresh.menu.url or None,
        )
        return dataclasses.replace(fresh, menu=new_menu, fingerprints=new_fps)

    async def observe(self, *, screenshot_path: str | None = None, **_: Any) -> WebMenu:
        # Consume before I/O. A failed snapshot must not qualify a later observation.
        recheck, self._projection_check = self._projection_check, None
        if self.target_id is None:
            await self.attach()
        await self._validate_pin()
        reply = await self.operations.snapshot(target_id=self.target_id, tab_id=self.tab_id)
        if reply.status == "refused":
            raise RuntimeError(f"snapshot refused: {_refusal_message(reply)[:200]}")
        fresh = menu_from_semantic(dict(reply.payload))
        if self._last_typed is not None:
            if recheck is not None:
                await recheck(fresh)
            fresh = self._apply_placeholder_rematch(fresh, self._last_typed)
            self._last_typed = None
        if getattr(self.filmed, "profile", "legacy") != "legacy":
            from .effectors.field_identity import bind_fields

            await bind_fields(self, fresh)
        self.last = fresh
        await self._validate_pin(self.last.menu.url)
        return self.last

    def _fresh(self, nm: WebMenu, id: int) -> tuple[Candidate, str]:
        if self.last is None or nm.snapshot_id != self.last.snapshot_id:
            raise RuntimeError("stale snapshot; reobserve")
        c = nm.menu.candidate(id)
        ref = nm.refs.get(id)
        if c is None or ref is None:
            raise RuntimeError(f"id {id} is not on snapshot {nm.snapshot_id}")
        return c, ref

    def _validate_target(
        self,
        nm: WebMenu,
        operation: str,
        id: int,
        *,
        expected_target: WebMenu | Candidate | dict[str, Any] | None = None,
        expected_snapshot_id: str | None = None,
    ) -> tuple[Candidate | None, str | None, BrowserEffect | None]:
        """Verify snapshot freshness and target identity before dispatching any numeric ID (V1 guard)."""
        prior_cand = nm.menu.candidate(id)
        fallback_label = prior_cand.label if prior_cand is not None else str(id)
        if expected_snapshot_id is not None and nm.snapshot_id != expected_snapshot_id:
            return None, None, BrowserEffect(
                operation, id, fallback_label, "refused", route="cdp", dispatched=False,
                error_code="stale_ref",
                summary=(
                    f"stale snapshot: expected {expected_snapshot_id!r}, got {nm.snapshot_id!r}; "
                    "reobserve before acting"
                ),
            )
        if self.last is None or nm.snapshot_id != self.last.snapshot_id:
            current_snap = self.last.snapshot_id if self.last is not None else "none"
            return None, None, BrowserEffect(
                operation, id, fallback_label, "refused", route="cdp", dispatched=False,
                error_code="stale_ref",
                summary=f"stale snapshot {nm.snapshot_id!r} (current {current_snap!r}); reobserve before acting",
            )
        if operation == "scroll" and id == -1:
            return None, None, None
        c = nm.menu.candidate(id)
        ref = nm.refs.get(id)
        if c is None or ref is None:
            return None, None, BrowserEffect(
                operation, id, fallback_label, "refused", route="cdp", dispatched=False,
                error_code="stale_ref",
                summary=f"id {id} is not on snapshot {nm.snapshot_id}; reobserve before acting",
            )
        ok, why = check_target_identity(nm, self.last, id)
        if not ok or self.last.refs.get(id) != ref:
            return None, None, BrowserEffect(
                operation, id, c.label, "refused", route="cdp", dispatched=False,
                error_code="stale_ref",
                summary=why or f"id {id} ref changed since observation; nothing dispatched",
            )
        if expected_target is not None:
            ok_exp, why_exp = check_target_identity(expected_target, self.last, id)
            if not ok_exp:
                return None, None, BrowserEffect(
                    operation, id, c.label, "refused", route="cdp", dispatched=False,
                    error_code="stale_ref",
                    summary=why_exp,
                )
        return c, ref, None

    @staticmethod
    def _parse_scroll(text: str | None) -> tuple[str, int] | None:
        raw = (text or "").strip().lower()
        if not raw:
            return "down", 600
        parts = raw.split()
        if parts[0] in ("down", "up", "left", "right"):
            if len(parts) == 1:
                return parts[0], 600
            if len(parts) == 2:
                try:
                    return parts[0], max(1, abs(int(parts[1])))
                except ValueError:
                    return None
            return None
        if len(parts) == 1:
            try:
                val = int(parts[0])
            except ValueError:
                return None
            return ("up" if val < 0 else "down"), max(1, abs(val))
        return None

    async def _cdp_scroll(self, *, direction: str, amount: int) -> BrowserReply:
        """Scroll the pinned owned Chrome page over loopback CDP when the effector lacks ``scroll``."""
        from types import MappingProxyType

        from jevdual.effectors.base import BrowserRefusal

        pin = self.target_pin
        if not pin or pin.get("pid") != self.pid or not pin.get("port") or not pin.get("target"):
            msg = "scroll requires a CDP-capable effector or pinned owned Chrome endpoint; nothing was sent"
            return BrowserReply(
                "refused", msg, False, MappingProxyType({"status": "refused"}),
                BrowserRefusal("scroll_unavailable", msg, MappingProxyType({"delivery": "not_sent"})),
                dispatched=False, route="cdp",
            )
        return await cdp_viewport_scroll(
            chrome_pid_expected=self.pid,
            target_id=str(pin["target"]),
            direction=direction,
            amount=amount,
            port=int(pin["port"]),
            incarnation=pin.get("incarnation"),
        )

    def _effect(self, reply: BrowserReply, op: str, id: int, label: str) -> BrowserEffect:
        advice = {
            "hint": reply.hint,
            "next_call": dict(reply.next_call) if reply.next_call else None,
            "escalation": dict(reply.escalation) if reply.escalation else None,
        }
        if reply.refused:
            refusal = reply.refusal
            return BrowserEffect(
                op,
                id,
                label,
                "refused",
                summary=_refusal_message(reply)[:200],
                error_code=refusal.code if refusal is not None else None,
                delivery=refusal.delivery if refusal is not None else None,
                retryable=refusal.retryable if refusal is not None else None,
                # only an effector that refused before sending may say nothing was sent
                dispatched=reply.dispatched is not False,
                **advice,
            )
        effect = reply.effect if reply.effect in _CARRIED_EFFECTS else "unverifiable"
        return BrowserEffect(
            op, id, label, effect, evidence=reply.evidence, summary=reply.text[:200], **advice
        )

    #: form controls whose trusted (hardware-like) click did not toggle them in the background
    #: on 2026-09-25 (receipts said suspected no-op, the snapshot agreed): a synthetic DOM click
    #: is the honest route for these, and the receipt still proves the outcome
    DOM_EVENT_ROLES = frozenset({"radio", "checkbox", "switch"})

    async def act(
        self,
        nm: WebMenu,
        operation: str,
        id: int,
        text: str | None = None,
        *,
        route: str | None = None,
        expected_target: WebMenu | Candidate | dict[str, Any] | None = None,
        expected_snapshot_id: str | None = None,
        secret: bool = False,
    ) -> BrowserEffect:
        c, ref, refused_target = self._validate_target(
            nm,
            operation,
            id,
            expected_target=expected_target,
            expected_snapshot_id=expected_snapshot_id,
        )
        if refused_target is not None:
            return refused_target
        if operation == "scroll" and getattr(self.filmed, "profile", "legacy") != "legacy":
            from jevdual.filmed_scroll import filmed_scroll

            label = c.label if c is not None else "viewport"
            with span("dispatch.scroll"):
                return await filmed_scroll(self, nm.menu.url, id, ref, label, self._parse_scroll(text))
        private_type = False
        if operation in ("type", "append"):
            self.interrupted_typing = None
            profile = getattr(self.filmed, "profile", "legacy")
            if isinstance(profile, str) and profile != "legacy":
                from jevdual.typed_input import PROFILES, type_filmed

                if profile in PROFILES:
                    assert c is not None and ref is not None
                    private_type = secret is not False or _is_password_candidate(c)
                    if not private_type:
                        with span("dispatch.typing"):
                            return await type_filmed(self, nm, operation, c, ref, text or "", profile)
        with span("dispatch.pin"):
            await self._validate_pin(nm.menu.url)
        if operation == "scroll":
            parsed = self._parse_scroll(text)
            label = c.label if c is not None else "viewport"
            if self.filmed is not None:
                from jevdual.filmed import FilmedRefusal

                try:
                    self.filmed.check()
                except FilmedRefusal as refusal:
                    return BrowserEffect(
                        "scroll", id, label, "refused", route="desktop", dispatched=False,
                        error_code=refusal.code, summary=refusal.reason[:300],
                    )
                return BrowserEffect(
                    "scroll", id, label, "refused", route="desktop", dispatched=False,
                    error_code="filmed_scroll_unsupported",
                    summary="scroll is not qualified for filmed takes; nothing was sent",
                )
            if parsed is None:
                return BrowserEffect(
                    "scroll", id, label, "refused", route="cdp", dispatched=False,
                    error_code="invalid_scroll_direction",
                    summary=f"unsupported scroll argument {text!r} (expected up|down|left|right or px); nothing was sent",
                )
            direction, amount = parsed
            scroll_fn = getattr(self.operations, "scroll", None)
            if callable(scroll_fn):
                import inspect

                scroll_kwargs: dict[str, Any] = {
                    "target_id": self.target_id,
                    "tab_id": self.tab_id,
                    "ref": ref,
                    "direction": direction,
                    "amount": amount,
                }
                pin_target = (
                    str(self.target_pin.get("target") or "").strip()
                    if isinstance(self.target_pin, dict)
                    else ""
                )
                if pin_target and "page_target_id" in inspect.signature(scroll_fn).parameters:
                    scroll_kwargs["page_target_id"] = pin_target
                out = await scroll_fn(**scroll_kwargs)
            elif ref is not None:
                return BrowserEffect(
                    "scroll", id, label, "refused", route="cdp", dispatched=False,
                    error_code="unsupported_operation",
                    summary=(
                        "this browser adapter cannot scroll a specific element; "
                        "omit the element id to scroll the viewport (nothing was sent)"
                    ),
                )
            else:
                from jevdual import coordination

                coordination.checkpoint()
                out = await self._cdp_scroll(direction=direction, amount=amount)
            self._last_typed = None
            self.last = None
            return self._effect(out, "scroll", id, label)
        assert c is not None and ref is not None
        base = {"target_id": self.target_id, "tab_id": self.tab_id, "ref": ref}
        if operation == "click":
            # 2026-09-25: in this background posture the trusted route toggled no radio or checkbox,
            # activated no submit button and opened no suggestion link (six no-op receipts, zero
            # successes); the DOM route did all of them. DOM is the default; the receipt proves the
            # outcome either way, and --route trusted is there for controls that ignore synthetic clicks.
            input_route = route or "dom_event"
            focus_reads: list[Rect] = []
            with span("dispatch.approach"):
                refused, moved, at = await self._filmed_approach(
                    operation, id, c, ref, nm.menu.url, route=input_route, focus_reads=focus_reads,
                )
            if refused is not None:
                return refused
            from .take_events import active, uptime_raw_ns

            timeline = active()
            with span("dispatch.click"):
                started = uptime_raw_ns() if timeline is not None else 0
                out = await self.operations.click(**base, input_route=input_route, **self._filmed_point(at))
                returned = uptime_raw_ns() if timeline is not None else 0
            eff = self._after_approach(self._incomplete_click(self._effect(out, operation, id, c.label), out), moved)
            acknowledged = False
            if timeline is not None and at is not None and not out.refused and out.dispatched is not False:
                # A dialog on hover can return the same text prefix as a successful click.
                # Only the pinned partial-after-down response independently identifies a press.
                text_reply = out.text or ""
                accepted = (out.status == "ok" and out.effect in (None, "confirmed", "unverifiable")
                            or out.status is None and out.effect in ("confirmed", "unverifiable")
                            and out.payload.get("effect") == out.effect)
                acknowledged = accepted and "click_interrupted" not in eff.evidence and (
                    text_reply == f"clicked {ref}" or
                    text_reply.startswith(f"dispatched synthetic DOM click on {ref} in {self.tab_id};")
                )
                partial = (accepted and "click_stopped_after_press" in eff.evidence and
                           text_reply.startswith(f"sent part of a synthetic DOM click on {ref} in {self.tab_id}: "))
                if acknowledged or partial:
                    width = returned - started
                    timeline.add("pressed" if width <= 2_000_000 else "click_returned", returned,
                                 basis="browser_press_ack", uncertainty_ns=width)
            eff = await self._after_delivery(eff, at, nm.menu.url)
            if acknowledged and c.role == "textbox":
                from .filmed import PAGE_MARKS

                if (c.operations == ("type",) and not _is_password_candidate(c)
                        and not set(PAGE_MARKS).intersection(eff.evidence)
                        and not (self.target_pin or {}).get("private_grant")
                        and getattr(self.filmed, "profile", "legacy") != "legacy"
                        and (nm.fingerprints.get(id) or {}).get("isolated_plain_field") is True
                        and len(focus_reads) == 2 and focus_reads[0] == focus_reads[1]):
                    eff.unfocused_field = focus_reads[0]
            self._last_typed = None
            self.last = None
            return dataclasses.replace(eff, route=out.route or input_route)
        elif operation in ("type", "append"):
            # browser_type selects the bound tab for about 100 ms in every mode except
            # insert_text with replace=false (page visibility probe by footwork-9c, 2026-09-25): in
            # that window the person's keystrokes can land in the agent's tab. Inserting into an
            # empty field is the background form; replacing held text is a foreground step and asks
            # the posture. Keystroke mode is never used.
            holds = (c.value or "") if c.role != "password" else ""
            if operation == "append" and (holds or c.role == "password"):
                # Without replace, browser_type focuses the node and inserts at the caret focus
                # leaves, which was the start of the field (BH7/BH8), so this route cannot append
                # onto held text. Rebuilding the value from the observation is not safe either: the
                # observation trims it. Nothing is sent; the caller can type the whole value.
                self._last_typed = None
                self.last = None
                return BrowserEffect(
                    operation, id, c.label, "refused", route="cdp", dispatched=False,
                    error_code="append_unavailable",
                    summary=f"{c.label!r} "
                            + ("may hold text this observation cannot read" if c.role == "password"
                               else "holds text")
                            + "; this route inserts at the start of held text, so nothing was sent. "
                              "Type the whole intended value instead (a foreground step).",
                )
            needs_replace = operation == "type" and bool(holds)
            # a filmed take refuses a replacement outright (replace_unfilmed, in _filmed_approach), so
            # asking the posture for it would only advise a step that is then refused
            if needs_replace and self.filmed is None:
                refusal = self.policy.permits(
                    "foreground",
                    why=f"replacing the text {c.label!r} holds selects its tab for ~100 ms",
                )
                if refusal is not None:
                    self._last_typed = None
                    self.last = None
                    return BrowserEffect(
                        operation,
                        id,
                        c.label,
                        "refused",
                        route="cdp",
                        summary=refusal.reason[:200],
                        error_code=refusal.code,
                        dispatched=False,
                    )
            refused, moved, at = await self._filmed_approach(operation, id, c, ref, nm.menu.url,
                                                             replacing=needs_replace)
            if refused is not None:
                return refused
            if private_type:
                from jevdual.typed_input import private_insert

                out = await private_insert(self.operations, **base, text=text or "", replace=needs_replace,
                                           **self._filmed_point(at))
            else:
                out = await self.operations.type_text(**base, text=text or "", replace=needs_replace,
                                                      **self._filmed_point(at))
        else:
            self._last_typed = None
            self.last = None
            return BrowserEffect(
                operation,
                id,
                c.label,
                "refused",
                route="cdp",
                dispatched=False,
                error_code="unsupported_operation",
                summary=(
                    f"browser mode has no {operation!r} operation "
                    "(supported: click, type, append, scroll, navigate); nothing was sent"
                ),
            )
        self.last = None
        eff = self._after_approach(self._effect(out, operation, id, c.label), moved)
        eff = await self._after_delivery(eff, at, nm.menu.url)
        if operation in ("type", "append") and not private_type and eff.effect != "refused":
            self._last_typed = (nm, id, text or "", operation)
        else:
            self._last_typed = None
        return eff

    async def scroll(
        self, nm: WebMenu, direction: str = "down", *, amount: int = 600, id: int | None = None
    ) -> BrowserEffect:
        """Convenience wrapper to scroll a browser element or the viewport."""
        target_id = -1 if id is None else id
        return await self.act(nm, "scroll", target_id, f"{direction} {abs(amount)}")

    def _filmed_point(self, at: tuple[float, float] | None) -> dict[str, Any]:
        """The driver's ``filmed_point`` for a pointer verified at screen point ``at``: the same point in
        viewport CSS px. Nothing when the take is not filmed, so an unfilmed call is unchanged."""
        if at is None or self.filmed is None:
            return {}
        origin = self.filmed.viewport(0.0, 0.0)
        return {"filmed_point": (at[0] - origin[0], at[1] - origin[1])}

    #: Every reply the driver gives for a page click that is neither a completed click nor a refusal
    #: (cua-driver locate10, tools.rs ``DomClickNext``), by the start of its text: a sequence that
    #: stopped part way, one that did not report completing, and one a dialog interrupted or followed.
    _PARTIAL_CLICK = re.compile(
        r"^sent part of a synthetic DOM click .*?: (the ref's node left the filmed point|"
        r"the page hid or replaced the pointer over the ref's node|the ref's node left its document) "
        r"after (\w+), so the rest of the sequence was not sent", re.DOTALL)
    _INTERRUPTED_CLICK = re.compile(
        r"^ran a synthetic DOM click .*?, but its sequence did not report completing \((.*?)\);", re.DOTALL)
    _DIALOG_CLICK = re.compile(r"^dispatched synthetic DOM click .*?; its handler opened an? (\w+) dialog", re.DOTALL)
    #: its one refusal of a filmed click that does not begin with what was sent: the text is the
    #: unfilmed sequence's and is left as it is there
    _GONE_BEFORE_CLICK = "the ref's node left its document before the click's first event"
    #: what it adds to a completed filmed click whose press gave no focus
    _UNFOCUSED_CLICK = ". The press moved no focus: "
    _PRESS_EVENTS = ("pointerdown", "mousedown", "pointerup", "mouseup")

    def _incomplete_click(self, eff: BrowserEffect, out: BrowserReply) -> BrowserEffect:
        """A filmed click that did not complete, in one sentence that begins with what was sent, and
        marked so that the session says it (``filmed.PAGE_MARKS``).

        The driver sends every event of a filmed click only to an element under the pointer and stops
        where it cannot. Stopped before anything, or after hover events only, it refuses, in a text
        that begins with what was sent, and that is passed on as it is. The other outcomes are not
        refusals, and their texts are longer than a summary keeps and written for a caller that can
        act on the driver's advice, which this one cannot:

        - the sequence stopped after the press (the control left the pointer, the page hid the
          pointer, or the node left its document): the press went and no click event did;
        - the node left its document during the hover events: no press went;
        - the sequence did not report completing, or a dialog opened: what was sent is unknown.

        One completed click is marked too, without becoming an error: the driver gives focus only to
        an element of the control, so for a control inside a focusable container the press moves no
        focus where a pointer's would have focused the container. The click went; the person is told
        the focus did not, and what to click for it.

        Outside a filmed take nothing is changed."""
        if self.filmed is None:
            return eff
        if eff.effect == "refused":
            if eff.summary.startswith(self._GONE_BEFORE_CLICK):
                return dataclasses.replace(eff, summary=f"no event was sent: {eff.summary}"[:200])
            return eff
        text = out.text or ""
        observe = "so observe before acting again."
        if (partial := self._PARTIAL_CLICK.match(text)) is not None:
            why, last = partial[1], partial[2]
            if last in self._PRESS_EVENTS:
                mark = "click_stopped_after_press"
                summary = (f"the click stopped after {last} and no click event was sent: {why}. The press was "
                           f"sent; what it did is unverifiable, {observe}")
            else:
                mark = "click_stopped_before_press"
                summary = (f"no press or click was sent: {why} after {last}. Hover events were sent; what they "
                           f"did is unverifiable, {observe}")
        elif (interrupted := self._INTERRUPTED_CLICK.match(text)) is not None:
            mark = "click_interrupted"
            summary = (f"the click did not report completing ({interrupted[1]}): some of its events may have been "
                       f"sent and what they did is unverifiable, {observe}")
        elif (dialog := self._DIALOG_CLICK.match(text)) is not None:
            mark = "click_interrupted"
            summary = (f"a {dialog[1]} dialog opened during the click and is blocking the page: whether the whole "
                       f"click was sent is unknown, {observe}")
        elif self._UNFOCUSED_CLICK in text:
            mark = "focus_not_given"
            summary = ("the press moved no focus: the element a press would focus holds this control and is not "
                       "part of it. The click was sent; click that element to focus it.")
        else:
            return eff
        return dataclasses.replace(eff, summary=summary, evidence=(*eff.evidence, mark))

    async def _after_delivery(
        self, eff: BrowserEffect, at: tuple[float, float] | None, url: str | None
    ) -> BrowserEffect:
        """After a filmed page action that was not refused: were the pointer and the page still where
        they were verified?

        The page side is checked inside the delivery itself, against the viewport point Footwork gave
        it. What nothing in the page can see is the pointer leaving, the window moving under it, or
        something that is not the page lying over it, so all three are read again here, as they were
        immediately before the delivery: the pointer (one that is not at ``at`` ends the take, as
        ``Filmed.held`` does), the frames of the window and its page area, and what the system finds
        under the pointer. The address, the main window and the frontmost application are not read:
        the action's own effects may change them, and the next filmed action reads the whole scene
        before it does anything. A finding is added to the effect, which then says the action was
        delivered without that proof; it is not turned into a refusal, because the action went.

        The two readings bracket the delivery and do not span it: a native surface that covers the
        pointer only between them is seen by neither. No reader of state can exclude that; the film
        is the record of it."""
        if at is None or self.filmed is None or eff.effect == "refused":
            return eff
        from jevdual.filmed import FilmedRefusal

        found: list[tuple[str, str]] = []
        try:
            with span("dispatch.pointer"):
                await self.filmed.held(at)
        except FilmedRefusal as refusal:
            found.append(("pointer_left_during_delivery",
                          f"the pointer was not where it was verified ({refusal.code}); the take ended"))
        try:
            with span("dispatch.scene_after"):
                await self._scene(url, at, delivered=True)
        except FilmedRefusal as refusal:
            found.append(("scene_changed_during_delivery", refusal.reason))
        if not found:
            return eff
        findings = "; and ".join(why for _, why in found)
        if any(mark.startswith("click_") or mark == "focus_not_given" for mark in eff.evidence):
            # what the click itself has to say comes first; what was found afterwards follows it
            summary = f"{eff.summary} When it returned, {findings}."
        else:
            summary = f"the {eff.operation} was delivered, but when it returned {findings}. {eff.summary}"
        return dataclasses.replace(eff, summary=summary[:500],
                                   evidence=(*eff.evidence, *(mark for mark, _ in found)))

    @staticmethod
    def _after_approach(eff: BrowserEffect, moved: bool) -> BrowserEffect:
        """A page action refused after a filmed approach posted pointer events still says the pointer
        moved; its own account of what reached the page is kept as it is."""
        if not moved or eff.effect != "refused":
            return eff
        lead = f"the pointer moved; the {eff.operation} was then refused: "
        return dataclasses.replace(eff, summary=(lead + eff.summary)[:300],
                                   evidence=(*eff.evidence, "pointer_moved"))

    async def _locate(
        self, ref: str, point: tuple[float, float] | None = None
    ) -> tuple[Rect | None, str, Any]:
        """The target's rectangle or why there is none (``located_rect``), and the driver's locate block."""
        from jevdual.coordination import CoordinationError

        try:
            reply = await self.operations.locate(target_id=self.target_id, tab_id=self.tab_id, ref=ref, point=point)
        except CoordinationError:
            raise
        except Exception as exc:  # noqa: BLE001 - any failed read is a refusal: the caller withholds the action
            return None, f"the locate call failed ({type(exc).__name__}: {str(exc)[:100]})", None
        if reply.refused:
            return None, _refusal_message(reply)[:160], None
        block = reply.payload.get("locate")
        return (*located_rect(block, point), block)

    async def _scene(
        self, url: str | None, point: tuple[float, float] | None = None, *, delivered: bool = False
    ) -> None:
        """Refuse ``scene_changed`` unless the window on screen is still the take's recorded scene and,
        with ``point`` (screen points), the page of that window is what lies at that point.
        ``delivered`` is the reading for after a page action: the frames and the point only
        (``jevdual.filmed.browser_scene_change``)."""
        from jevdual.coordination import CoordinationError, checkpoint
        from jevdual.filmed import FilmedRefusal

        checkpoint()
        if self.scene is None:
            raise FilmedRefusal("scene_changed", "this session has no way to check the filmed window")
        try:
            why = await asyncio.to_thread(self.scene, self.filmed, url, point,
                                          **({"delivered": True} if delivered else {}))
        except CoordinationError:
            raise
        except Exception as exc:  # noqa: BLE001 - a scene that cannot be read is not a scene that holds
            why = f"the filmed window could not be read ({type(exc).__name__}: {str(exc)[:100]})"
        if why:
            raise FilmedRefusal("scene_changed", why)

    async def _filmed_approach(
        self, operation: str, id: int, c: Candidate, ref: str, url: str | None, *,
        route: str | None = None, replacing: bool = False, focus_reads: list[Rect] | None = None,
        paced_typing: bool = False,
    ) -> tuple[BrowserEffect | None, bool, tuple[float, float] | None]:
        """In a filmed take, put the real pointer on the target before the page action.

        The scene is checked (``_scene``), the driver reads where the element is now
        (``located_rect``), the pointer travels there, and the driver reads it again, asked about the
        point the pointer is at as the system reports it: the action goes ahead only if that point is
        on the element, the element has not moved, the scene still holds with the page under that
        point, and the pointer is still there. Returns the refusal, if any, whether the approach
        posted pointer events, and the screen point the pointer was verified at. Any refusal withholds
        the page action; when events had been posted, the refusal says so instead of claiming nothing
        happened.

        Paced typing can defer the first scene check until motion is required.
        A stationary approach still needs the full scene check at the hit-tested point.

        These checks decide whether to send. The proof that the pointer is on the target at delivery
        is the driver's: the caller passes the verified point with the action (``_filmed_point``), and
        the driver checks it against the element in the same turn of script as each event of the
        action, in a world the page's script cannot reach, scrolling and focusing nothing first, and
        stops when the element is no longer under that point or the page hides the pointer there.
        What the driver cannot see (the pointer itself, the window, a surface over the page) is read
        here immediately before the delivery and again immediately after it (``_after_delivery``).

        Three actions cannot be delivered that way and are refused before the pointer moves. A click by
        the trusted route is pressed at the content-box centre, not the point verified
        (``route_unfilmed``); a type that replaces held text selects it first (``replace_unfilmed``);
        both before anything is read. A filmed insert focuses nothing, so a field that is not already
        the active element is refused (``target_unfocused``, by ``unfocused``, read with the first
        locate and again after the approach): a filmed click on the field gives it focus.
        ``replacing`` is whether the type replaces held text."""
        if self.filmed is None:
            return None, False, None
        from jevdual.filmed import FilmedRefusal

        gestures = len(self.filmed.gestures)
        typing = operation in ("type", "append")
        try:
            self.filmed.check()
            if route == "trusted":
                raise FilmedRefusal(
                    "route_unfilmed",
                    f"{c.label!r}: a filmed click goes by the DOM route. The trusted route presses at the "
                    "centre of the content box, which is not the point the pointer is verified on; "
                    "leave out --route trusted")
            if replacing:
                raise FilmedRefusal(
                    "replace_unfilmed",
                    f"{c.label!r} holds text, and replacing it selects that text first, after the pointer "
                    "was verified; a filmed take types only into an empty field")
            deferred = typing and paced_typing and isinstance(self.filmed, PacedFilmed) and fast_pacing_enabled()
            if not deferred:
                with span("dispatch.scene"):
                    await self._scene(url)
            with span("dispatch.locate"):
                rect, why, block = await self._locate(ref)
            if deferred and (rect is None or unfocused(block)):
                # Preserve a scene refusal ahead of a concurrent locate/focus failure.
                with span("dispatch.scene"):
                    await self._scene(url)
            if rect is None:
                raise FilmedRefusal("target_unlocated", f"{c.label!r}: {why}")
            if typing and (gap := unfocused(block)):
                raise FilmedRefusal("target_unfocused", f"{c.label!r}: {gap}")
            if (focus_reads is not None and isinstance(block, dict) and block.get("focused") is False
                    and block.get("page_focused") is True):
                focus_reads.append(rect)
            centre = (rect[0] + rect[2] / 2, rect[1] + rect[3] / 2)
            x, y = self.filmed.viewport(rect[0], rect[1])
            from .caption import aim

            inset = await aim(self, operation, c, ref, url, rect)
            destination = {}
            if inset is not None:
                destination["at"] = self.filmed.viewport(*inset)
                with span("dispatch.scene"):
                    await self._scene(url, destination["at"])
            frame = (x, y, rect[2], rect[3])
            stationary = False
            if deferred and inset is None:
                with span("dispatch.motion"):
                    stationary = await self.filmed.try_stationary(frame, c.label)
                if not stationary:
                    with span("dispatch.scene"):
                        await self._scene(url)
            if not stationary:
                with span("dispatch.motion"):
                    await self.filmed.approach(frame, c.label, **destination)
            # Read the pointer itself, including the no-movement path.
            with span("dispatch.pointer"):
                here = await self.filmed.pointer()
            origin = self.filmed.viewport(0.0, 0.0)
            with span("dispatch.locate"):
                again, why, block = await self._locate(ref, (here[0] - origin[0], here[1] - origin[1]))
            if again is None:
                raise FilmedRefusal("target_moved", f"{c.label!r} could not be confirmed under the pointer: {why}")
            drift = math.dist((again[0] + again[2] / 2, again[1] + again[3] / 2), centre)
            if drift > DRIFT_TOLERANCE_PX:
                raise FilmedRefusal("target_moved", f"{c.label!r} moved {drift:.1f} px while the pointer travelled")
            if inset is not None and (again != rect or await aim(self, operation, c, ref, url, again) != inset):
                raise FilmedRefusal("target_moved", "button geometry changed during the approach")
            if typing and (gap := unfocused(block)):
                raise FilmedRefusal("target_unfocused", f"{c.label!r} lost focus while the pointer travelled: {gap}")
            if (focus_reads is not None and isinstance(block, dict) and block.get("focused") is False
                    and block.get("page_focused") is True):
                focus_reads.append(again)
            with span("dispatch.scene"):
                await self._scene(url, here)
            with span("dispatch.pointer"):
                await self.filmed.held(here)
        except FilmedRefusal as refusal:
            self.last = None
            moved = self._posted(gestures)
            lead = f"the pointer moved but the {operation} was not sent: " if moved else ""
            return BrowserEffect(operation, id, c.label, "refused", route="desktop", dispatched=False,
                                 error_code=refusal.code, summary=(lead + refusal.reason)[:300],
                                 evidence=("pointer_moved",) if moved else ()), moved, None
        return None, self._posted(gestures), here

    def _posted(self, since: int) -> bool:
        """Whether a gesture of this take after index ``since`` posted pointer events."""
        return any(g.get("posted") for g in self.filmed.gestures[since:])

    async def navigate(self, url: str) -> BrowserEffect:
        if self.target_id is None:
            await self.attach()
        if self.filmed is not None:
            from jevdual.filmed import FilmedRefusal

            try:
                self.filmed.check()  # an ended take takes no further page action either
            except FilmedRefusal as refusal:
                return BrowserEffect("navigate", -1, url, "refused", route="desktop", dispatched=False,
                                     error_code=refusal.code, summary=refusal.reason[:300])
        await self._validate_pin(self.last.menu.url if self.last else None)
        out = await self.operations.navigate(target_id=self.target_id, tab_id=self.tab_id, url=url)
        self._last_typed = None
        self.last = None
        return self._effect(out, "navigate", -1, url)

    async def key(self, nm: WebMenu, key: str, modifiers: list[str] | None = None) -> BrowserEffect:
        return BrowserEffect(
            "key", -1, key, "refused", dispatched=False, error_code="unsupported_operation",
            summary="browser mode has no key route; use a control",
        )

    async def hotkey(self, nm: WebMenu, keys: list[str]) -> BrowserEffect:
        return BrowserEffect(
            "hotkey", -1, "+".join(keys), "refused", dispatched=False, error_code="unsupported_operation",
            summary="browser mode has no key route",
        )

    async def menu(self, nm: WebMenu, path: list[str]) -> BrowserEffect:
        return BrowserEffect(
            "menu", -1, " > ".join(path), "refused", dispatched=False, error_code="unsupported_operation",
            summary="browser mode has no menu route",
        )


async def cdp_viewport_scroll(
    *,
    chrome_pid_expected: int,
    target_id: str,
    direction: str,
    amount: int,
    port: int | None = None,
    incarnation: float | str | None = None,
) -> BrowserReply:
    """Scroll a pinned owned Chrome viewport over loopback CDP with post-send uncertainty."""
    import json
    from types import MappingProxyType
    from urllib.parse import urlsplit
    from urllib.request import ProxyHandler, build_opener

    from jevdual.effectors.base import BrowserRefusal

    deltas = {
        "down": (0, abs(amount)),
        "up": (0, -abs(amount)),
        "right": (abs(amount), 0),
        "left": (-abs(amount), 0),
    }
    if direction not in deltas:
        msg = f"unsupported scroll direction {direction!r}; nothing was sent"
        return BrowserReply(
            "refused", msg, False, MappingProxyType({"status": "refused"}),
            BrowserRefusal("invalid_scroll_direction", msg, MappingProxyType({"delivery": "not_sent"})),
            dispatched=False, route="cdp",
        )
    incarnation_mismatch = False
    if incarnation is not None:
        try:
            cur_inc = _incarnation(chrome_pid_expected)
            if isinstance(incarnation, str):
                incarnation_mismatch = repr(cur_inc) != incarnation and str(cur_inc) != incarnation
            else:
                incarnation_mismatch = cur_inc != incarnation
        except Exception:  # noqa: BLE001
            incarnation_mismatch = True
    if chrome_pid() != chrome_pid_expected or incarnation_mismatch:
        msg = "owned browser identity changed before scroll; nothing was sent"
        return BrowserReply(
            "refused", msg, False, MappingProxyType({"status": "refused"}),
            BrowserRefusal("target_changed", msg, MappingProxyType({"delivery": "not_sent"})),
            dispatched=False, route="cdp",
        )
    cdp_port = PORT if port is None else int(port)
    dx, dy = deltas[direction]

    def _find_ws() -> str | None:
        opener = build_opener(ProxyHandler({}))
        with opener.open(f"http://127.0.0.1:{cdp_port}/json/list", timeout=2) as resp:
            rows = json.loads(resp.read(1_048_576))
        for row in rows if isinstance(rows, list) else []:
            if isinstance(row, dict) and row.get("id") == target_id:
                ws_url = row.get("webSocketDebuggerUrl")
                return str(ws_url) if isinstance(ws_url, str) else None
        return None

    try:
        ws_url = await asyncio.to_thread(_find_ws)
    except Exception as exc:  # noqa: BLE001
        msg = f"owned browser target catalogue unavailable for scroll ({type(exc).__name__}); nothing was sent"
        return BrowserReply(
            "refused", msg, False, MappingProxyType({"status": "refused"}),
            BrowserRefusal("scroll_unavailable", msg, MappingProxyType({"delivery": "not_sent"})),
            dispatched=False, route="cdp",
        )
    if not ws_url:
        msg = "pinned page WebSocket endpoint unavailable for scroll; nothing was sent"
        return BrowserReply(
            "refused", msg, False, MappingProxyType({"status": "refused"}),
            BrowserRefusal("scroll_unavailable", msg, MappingProxyType({"delivery": "not_sent"})),
            dispatched=False, route="cdp",
        )
    parsed = urlsplit(ws_url)
    if parsed.scheme != "ws" or parsed.hostname != "127.0.0.1":
        msg = "refusing non-loopback CDP scroll endpoint; nothing was sent"
        return BrowserReply(
            "refused", msg, False, MappingProxyType({"status": "refused"}),
            BrowserRefusal("scroll_unavailable", msg, MappingProxyType({"delivery": "not_sent"})),
            dispatched=False, route="cdp",
        )
    from websockets.asyncio.client import connect

    from jevdual.effectors.cdp.operations import _SCROLL_VIEWPORT_JS
    from jevdual.effectors.cdp.transport import CdpClosed, CdpConnection

    conn: Any = None
    sent = False
    try:
        ws = await connect(ws_url, open_timeout=3.0, proxy=None, compression=None, ping_interval=None)
        conn = CdpConnection(ws)
        frame = ((await conn.send("Page.getFrameTree", timeout=3.0)).get("frameTree") or {}).get("frame") or {}
        world = await conn.send(
            "Page.createIsolatedWorld",
            {"frameId": frame.get("id"), "worldName": "footwork-scroll"},
            timeout=3.0,
        )
        ctx = world.get("executionContextId")
        if type(ctx) is not int or ctx <= 0:
            msg = "isolated context unavailable for scroll; nothing was sent"
            return BrowserReply(
                "refused", msg, False, MappingProxyType({"status": "refused"}),
                BrowserRefusal("scroll_unavailable", msg, MappingProxyType({"delivery": "not_sent"})),
                dispatched=False, route="cdp",
            )
        sent = True
        res = await conn.send(
            "Runtime.callFunctionOn",
            {
                "executionContextId": ctx,
                "functionDeclaration": _SCROLL_VIEWPORT_JS,
                "arguments": [{"value": dx}, {"value": dy}],
                "returnByValue": True,
                "awaitPromise": False,
            },
            timeout=5.0,
        )
    except CdpClosed:
        msg = "browser connection closed before scroll was sent"
        return BrowserReply(
            "refused", msg, False, MappingProxyType({"status": "refused"}),
            BrowserRefusal("browser_connection_closed", msg, MappingProxyType({"delivery": "not_sent"})),
            dispatched=False, route="cdp",
        )
    except Exception as exc:  # noqa: BLE001 - connect/setup failures before send are not_sent; post-send is unknown
        if sent:
            msg = f"scroll may have reached Chrome ({type(exc).__name__}); outcome unknown"
            return BrowserReply(
                "refused", msg, False, MappingProxyType({"status": "refused"}),
                BrowserRefusal("browser_delivery_unknown", msg, MappingProxyType({"delivery": "unknown"})),
                dispatched=None, route="cdp",
            )
        msg = f"CDP scroll connection/setup failed before send ({type(exc).__name__}); nothing was sent"
        return BrowserReply(
            "refused", msg, False, MappingProxyType({"status": "refused"}),
            BrowserRefusal("scroll_unavailable", msg, MappingProxyType({"delivery": "not_sent"})),
            dispatched=False, route="cdp",
        )
    finally:
        if conn is not None:
            await conn.close()
    remote = res.get("result") if isinstance(res, dict) else None
    val = remote.get("value") if isinstance(remote, dict) else None
    if not isinstance(val, dict) or res.get("exceptionDetails"):
        msg = "scroll returned no readable result after send; outcome unknown"
        return BrowserReply(
            "refused", msg, False, MappingProxyType({"status": "refused"}),
            BrowserRefusal("browser_delivery_unknown", msg, MappingProxyType({"delivery": "unknown"})),
            dispatched=None, route="cdp",
        )
    moved = bool(val.get("moved"))
    summary = (
        f"scrolled viewport {direction} ({val.get('before_x')},{val.get('before_y')} -> "
        f"{val.get('after_x')},{val.get('after_y')})"
    )
    return BrowserReply(
        "ok",
        summary,
        False,
        MappingProxyType({"status": "ok", **val}),
        dispatched=True,
        route="cdp",
        effect="confirmed" if moved else "suspected_noop",
        evidence=(summary,),
    )


async def bind_footwork_chrome(
    url: str | None = None,
    *,
    policy: Any = None,
    wrap_operations: Any = None,
    page_accessibility: bool = False,
) -> tuple[Any, BrowserBridge]:
    """Launch or find footwork's Chrome, build the configured Driver, bind its largest window.

    ``wrap_operations`` receives the driver's browser operations before the first attach and returns
    the operations the bridge uses (the session holder keeps the first prepare this way).
    ``page_accessibility`` is for a filmed start: a browser this call launches is launched with page
    accessibility forced. It does nothing to a browser already running."""
    from jevdual.effectors import require_available
    from jevdual.target_exclusion import TargetIdentity, active_exclusion_policy, process_identity

    effective_exclusion = active_exclusion_policy()
    if not effective_exclusion.empty:
        effective_exclusion.require_allowed(TargetIdentity(app_name="Google Chrome"), context="start")
        running_pid = chrome_pid()
        if running_pid is not None:
            effective_exclusion.require_allowed(
                process_identity(
                    running_pid,
                    app_name="Google Chrome",
                    include_window_classes=bool(
                        effective_exclusion.wm_classes or effective_exclusion.bundle_ids
                    ),
                ),
                context="start",
            )

    require_available("browser")
    from jevdual.effectors.cua import list_windows_input

    pid, launch = _begin_chrome(url, page_accessibility=page_accessibility)
    driver = helper = None
    succeeded = False
    deadline = time.monotonic() + 15
    try:
        if not effective_exclusion.empty:
            effective_exclusion.require_allowed(
                process_identity(
                    pid,
                    app_name="Google Chrome",
                    include_window_classes=bool(
                        effective_exclusion.wm_classes or effective_exclusion.bundle_ids
                    ),
                ),
                context="start",
            )
        incarnation = _incarnation(pid)

        def identity() -> bool:
            return chrome_pid() == pid and _incarnation(pid) == incarnation

        while not identity():
            if launch is None or launch.poll() is not None:
                raise RuntimeError('owned Chrome exited or changed identity before readiness')
            if time.monotonic() >= deadline:
                raise RuntimeError('owned Chrome readiness timed out')
            await asyncio.sleep(.1)
        driver = configured_driver(pid)
        # A new launch's own window can take a few seconds to reach the screen. Recovering a window
        # before then opens a second one on the same page, which the unique-page pin then refuses
        # (BH4). An existing browser without a window is recovered at once.
        recover_after = time.monotonic() + (RECOVERY_GRACE_S if launch is not None else 0.0)
        while True:
            if launch is not None and launch.poll() is not None:
                raise RuntimeError(f"owned Chrome exited (rc={launch.returncode}) before window binding")
            if not identity():
                raise RuntimeError('owned Chrome identity changed during window binding')
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RuntimeError("footwork's Chrome has no on-screen window after bounded recovery")
            wins = await asyncio.wait_for(
                driver.list_windows(list_windows_input(pid=pid, on_screen_only=True)),
                timeout=min(remaining, 3.0),
            )
            if wins.windows:
                if any(w.pid != pid for w in wins.windows):
                    raise RuntimeError('window discovery returned an unrelated browser process')
                break
            if await asyncio.to_thread(_hyprland_native_wayland_chrome, pid):
                raise NativeWaylandBrowserWindow(
                    f"browser_window_native_wayland: footwork's Chrome opened a native Wayland window "
                    f"that X11 window binding cannot attach; {NativeWaylandBrowserWindow.hint}"
                )
            if helper is None and time.monotonic() < recover_after:
                await asyncio.sleep(.1)
                continue
            if helper is None:
                if sys.platform == 'linux':
                    args = _chrome_args(url or 'about:blank', new_window=True, ozone_x11=_ozone_x11_enabled())
                    args.extend(_recovery_flags(pid, incarnation))
                elif sys.platform == 'darwin':
                    args = ['open', '-na', 'Google Chrome', '--args', f'--user-data-dir={PROFILE_DIR}',
                            '--new-window', url or 'about:blank']
                else:
                    raise RuntimeError('browser window recovery is unavailable on this platform')
                helper = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,  # noqa: ASYNC220 - retain ownership before yielding
                                          start_new_session=True, env=_chrome_env())
            # An invocation-owned singleton helper temporarily satisfies the
            # same root predicate. Complete/reap it before rediscovering roots;
            # never exclude an arbitrary matching PID from that predicate.
            while helper.poll() is None:
                if time.monotonic() >= deadline:
                    raise RuntimeError('owned browser new-window helper timed out')
                await asyncio.sleep(.1)
            if helper.wait(timeout=0) != 0:
                raise RuntimeError('owned browser new-window helper exited unsuccessfully')
            await asyncio.sleep(.1)
        w = max(wins.windows, key=lambda w: w.bounds.width * w.bounds.height)
        operations = None
        if wrap_operations is not None:
            from jevdual.effectors import browser_operations

            operations = wrap_operations(browser_operations(driver, session=SESSION_LABEL))
        bridge = BrowserBridge(driver, pid, w.window_id, policy=policy, operations=operations)
        bridge.launch_identity = {'pid': pid, 'incarnation': incarnation, 'new_process': launch is not None}
        await asyncio.wait_for(bridge.attach(), timeout=max(.001, deadline - time.monotonic()))
        if not identity():
            raise RuntimeError('owned Chrome identity changed while attaching')
        succeeded = True
        return driver, bridge
    finally:
        _stop_launch(helper)
        if not succeeded:
            _stop_launch(launch)
            if driver is not None:
                await asyncio.wait_for(driver.shutdown(), timeout=2)
