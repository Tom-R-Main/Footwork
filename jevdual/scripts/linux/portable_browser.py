"""Real X11 browser qualification in a disposable container. See portable-linux-browser-v1.md."""

from __future__ import annotations

import asyncio
import ctypes
import itertools
import json
import math
import os
import platform
import re
import subprocess

_CALLED_PROCESS_ERROR = subprocess.CalledProcessError
_SUBPROCESS_ERROR = subprocess.SubprocessError
import sys
import time
from contextlib import asynccontextmanager, contextmanager
from functools import partial
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from types import SimpleNamespace
from urllib.request import ProxyHandler, build_opener

from jevdual import browser_driver as browser
from jevdual import browser_target, linux_ax, linux_filmed, linux_x11, session
from jevdual.effectors.cdp.launch import OwnedChrome
from jevdual.effectors.cdp.operations import CdpBrowserOperations
from jevdual.filmed import Filmed, FilmedRefusal, browser_scene_change
from jevdual.posture import ExecutionPolicy

from evals.film_battery.__main__ import _read
from evals.film_battery.server import serving
from scripts.linux.portable_desktop import (
    Blocked,
    code_for,
    command,
    expect_refusal,
    owned_process,
    require,
    until,
    x11_frames,
)

_DEFAULT_COMMAND = command
_X11_LIB = None
_MAX_CLIENT_LIST = 4096


class _ClientListMissing(Blocked):
    """_NET_CLIENT_LIST is not yet published on root (tolerated only at launch)."""

ARMS = ("cdp-filmed", "cdp-control", "motion", "cua-filmed")
COMMON = (
    "accessibility",
    "launch",
    "window",
    "wrong_pid",
    "geometry",
    "setup",
    "target",
    "scene",
    "moved_scene",
    "cleanup",
)
MOTION = ("trace", "endpoint", "page_motion")
ACTION = ("dispatch", "readback")
CHECKS = {
    "cdp-filmed": COMMON + MOTION + ACTION,
    "cua-filmed": COMMON + MOTION + ACTION,
    "motion": COMMON + MOTION + ("unchanged",),
    "cdp-control": COMMON + ACTION,
}


def assessed(arm, checks):
    passed = all(checks.get(k) is True for k in CHECKS[arm]) and all(v is True for v in checks.values())
    return {"qualified": passed and arm.endswith("-filmed"), "arm_passed": passed}


def rect(screen):
    node = screen["targets"]["Open"]
    box = tuple(node[k] for k in ("x", "y", "width", "height"))
    require(all(type(v) in (int, float) and math.isfinite(v) for v in box), "invalid_rect")
    x, y, w, h = box
    vw, vh, scale = screen["viewport"]
    require(screen["active"] and scale == 1 and node["visible"] is True, "hidden_or_scaled")
    require(0 <= x < x + w <= vw and 0 <= y < y + h <= vh, "target_clipped")
    return box


def near(a, b):
    return len(a) == len(b) == 2 and max(abs(x - y) for x, y in zip(a, b, strict=True)) <= 1


def trace_summary(line, frame, here):
    """The pointer trace attests to post calls only. Require independent X11 evidence too."""
    posts = line["posted_samples"]
    require(
        line["schema"] == "pointer_gesture/1"
        and line["kind"] == "approach"
        and line["clock"] == "CLOCK_MONOTONIC",
        "trace_kind",
    )
    require(
        line["outcome"] == "arrived"
        and line["completeness"] == "complete"
        and line["geometry_complete"] is True
        and line["backing_scale"] == 1
        and not line.get("post_errors")
        and line["posted_basis"].startswith("XTest"),
        "trace_incomplete",
    )
    require(posts and len(posts) >= 2 and line["posted"] == len(posts), "missing_posts")
    require(
        all(p["event"] == "move" and p["t_ns"] <= p["post_returned_ns"] for p in posts)
        and all(a["post_returned_ns"] <= b["t_ns"] for a, b in itertools.pairwise(posts)),
        "invalid_posts",
    )
    x, y, w, h = frame
    require(
        tuple(line["target_rect"]) == tuple(frame)
        and tuple(line["requested_target"]) == (x + w / 2, y + h / 2),
        "wrong_destination",
    )
    end = [posts[-1]["x"], posts[-1]["y"]]
    require(
        near(end, here) and near(here, line["final_location"]) and near(end, line["requested_target"]),
        "pointer_diverged",
    )
    require(x <= here[0] < x + w and y <= here[1] < y + h, "pointer_missed")
    return {
        "planned": len(line["planned_samples"]),
        "posted": len(posts),
        "measured_xy": here,
        "last_post_xy": end,
        "post_span_ns": posts[-1]["post_returned_ns"] - posts[0]["t_ns"],
        "complete": True,
        "backend": "XTest",
    }


def screen_bounds(xid):
    return x11_frames(
        command("xwininfo", "-id", str(xid)),
        command("xprop", "-id", str(xid), "_NET_FRAME_EXTENTS"),
        require_title_bar=False,
    )


def _load_x11_lib():
    global _X11_LIB
    if _X11_LIB is not None:
        return _X11_LIB
    try:
        lib = ctypes.CDLL("libX11.so.6")
    except OSError as exc:
        raise Blocked("wmctrl_unavailable") from exc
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
    lib.XFree.argtypes = [pointer]
    lib.XSync.argtypes = [pointer, integer]
    lib.XSetErrorHandler.argtypes, lib.XSetErrorHandler.restype = [pointer], pointer
    _X11_LIB = lib
    return lib


def _active_window_x11(pid, *, lib=None):
    """In-process EWMH equivalent of ``wmctrl -lp`` + ``xprop -root _NET_ACTIVE_WINDOW``."""
    if not linux_x11._DISPLAY_RE.fullmatch(os.environ.get("DISPLAY", "")):
        raise Blocked("wmctrl_unavailable")
    if type(pid) is not int or pid <= 0:
        raise Blocked("wmctrl_unavailable")
    xlib = lib if lib is not None else _load_x11_lib()
    ulong, integer, pointer = ctypes.c_ulong, ctypes.c_int, ctypes.c_void_p
    errors: list[bool] = []
    callback_type = ctypes.CFUNCTYPE(integer, pointer, pointer)
    callback = callback_type(lambda _display, _event: errors.append(True) or 0)
    with linux_x11._X_LOCK:
        display = xlib.XOpenDisplay(None)
        if not display:
            raise Blocked("wmctrl_unavailable")
        previous = xlib.XSetErrorHandler(ctypes.cast(callback, pointer))
        try:
            root = int(xlib.XDefaultRootWindow(display))
            client_atom = xlib.XInternAtom(display, b"_NET_CLIENT_LIST", 1)
            xlib.XSync(display, 0)
            if errors:
                raise Blocked("wmctrl_unavailable")
            if not client_atom:
                raise _ClientListMissing("wmctrl_unavailable")
            actual, kind, count, remaining, data = ulong(), integer(), ulong(), ulong(), pointer()
            status = xlib.XGetWindowProperty(
                display, root, client_atom, 0, _MAX_CLIENT_LIST, 0, linux_x11._XA_WINDOW,
                ctypes.byref(actual), ctypes.byref(kind), ctypes.byref(count),
                ctypes.byref(remaining), ctypes.byref(data),
            )
            try:
                xlib.XSync(display, 0)
                if status or errors:
                    raise Blocked("wmctrl_unavailable")
                if actual.value == 0 and count.value == 0:
                    raise _ClientListMissing("wmctrl_unavailable")
                if (
                    actual.value != linux_x11._XA_WINDOW
                    or kind.value != 32
                    or remaining.value
                    or (count.value > 0 and not data)
                ):
                    raise Blocked("wmctrl_unavailable")
                if count.value:
                    values = ctypes.cast(data, ctypes.POINTER(ulong))
                    windows = [int(values[i]) for i in range(count.value)]
                else:
                    windows = []
            finally:
                if data:
                    xlib.XFree(data)

            matches = []
            for win in windows:
                owner = linux_x11._read_x11_prop(xlib, display, win, b"_NET_WM_PID", linux_x11._XA_CARDINAL, 1)
                if owner == (pid,):
                    matches.append(win)
            require(len(matches) <= 1, "ambiguous_owner")
            if not matches:
                return None
            xid = matches[0]

            xlib.XSync(display, 0)
            errors.clear()
            active_atom = xlib.XInternAtom(display, b"_NET_ACTIVE_WINDOW", 1)
            xlib.XSync(display, 0)
            if errors or not active_atom:
                raise Blocked("xprop_unavailable")
            actual, kind, count, remaining, data = ulong(), integer(), ulong(), ulong(), pointer()
            status = xlib.XGetWindowProperty(
                display, root, active_atom, 0, 1, 0, linux_x11._XA_WINDOW,
                ctypes.byref(actual), ctypes.byref(kind), ctypes.byref(count),
                ctypes.byref(remaining), ctypes.byref(data),
            )
            try:
                xlib.XSync(display, 0)
                if status or errors:
                    raise Blocked("xprop_unavailable")
                if actual.value == 0 and count.value == 0:
                    return None
                if (
                    actual.value != linux_x11._XA_WINDOW
                    or kind.value != 32
                    or remaining.value
                    or count.value != 1
                    or not data
                ):
                    raise Blocked("xprop_unavailable")
                active_xid = int(ctypes.cast(data, ctypes.POINTER(ulong))[0])
                return xid if active_xid == xid else None
            finally:
                if data:
                    xlib.XFree(data)
        finally:
            xlib.XSync(display, 0)
            xlib.XSetErrorHandler(previous)
            xlib.XCloseDisplay(display)


def _launch_window(pid):
    try:
        return active_window(pid)
    except _ClientListMissing:
        # Openbox can advertise itself before the initial client list exists.
        return None
    except _CALLED_PROCESS_ERROR as exc:
        # Openbox can advertise itself before the initial client list exists.
        if exc.cmd == ("wmctrl", "-lp") and exc.returncode == 1:
            return None
        raise


def active_window(pid):
    if command is _DEFAULT_COMMAND:
        return _active_window_x11(pid)
    matches = [row.split()[0] for row in command("wmctrl", "-lp").splitlines() if row.split()[2] == str(pid)]
    require(len(matches) <= 1, "ambiguous_owner")
    if not matches:
        return None
    xid = int(matches[0], 16)
    active = re.search(r"0x[0-9a-fA-F]+$", command("xprop", "-root", "_NET_ACTIVE_WINDOW").strip())
    return xid if active and int(active[0], 16) == xid else None


def fixture(url, *, action=False):
    deadline = time.monotonic() + 8
    while True:
        report = _read(url, reset=False)
        c = report["checks"]
        if (
            report["before"]
            and c["valid_stream"]
            and c["fresh"]
            and c["settled"]
            and (not action or report["events"])
        ):
            return report
        if time.monotonic() > deadline:
            raise Blocked("fixture_timeout")
        time.sleep(0.06)


@contextmanager
def chrome_process(url, *, defer_navigation=False):
    """Use Footwork's ordinary owned profile and process checks plus isolated test flags."""
    require(re.fullmatch(r"http://127\.0\.0\.1:[0-9]+/[a-f0-9]{32}/", url), "non_fixture")
    profile = browser.PROFILE_DIR
    require(profile == Path.home() / "chrome" and not profile.exists(), "existing_profile")
    profile.mkdir(mode=0o700)
    # Chromium can leave the omnibox focused on about:blank. An inert document
    # lets the held session navigate once after the window has settled.
    launch = "data:text/html,%3Ctitle%3EFootwork%3C%2Ftitle%3E" if defer_navigation else url
    args = browser._chrome_args(launch, page_accessibility=True, ozone_x11=True)
    args[1:1] = [
        "--no-sandbox",
        "--disable-dev-shm-usage",
        "--disable-background-networking",
        "--disable-component-update",
        "--disable-sync",
        "--disable-extensions",
        "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
        "--force-device-scale-factor=1",
    ]
    proc = subprocess.Popen(
        args,
        env=browser._chrome_env(),
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
    )
    try:
        started = browser._incarnation(proc.pid)
        until(lambda: proc.poll() is not None or browser.chrome_pid() == proc.pid)
        require(proc.poll() is None, "chrome_exited")
        if defer_navigation:
            until(lambda: _launch_window(proc.pid))
        else:
            fixture(url)
        opener = build_opener(ProxyHandler({}))
        with opener.open(f"http://127.0.0.1:{browser.PORT}/json/version", timeout=3) as reply:
            info = json.loads(reply.read(16384))
        endpoint = info["webSocketDebuggerUrl"]
        require(endpoint.startswith(f"ws://127.0.0.1:{browser.PORT}/devtools/browser/"), "unowned_endpoint")
        owned = OwnedChrome(proc.pid, started, args[0], profile, False, endpoint, proc)
        require(owned.alive() and browser.chrome_pid() == proc.pid, "process_changed")
        yield owned
    finally:
        browser._stop_launch(proc)


@asynccontextmanager
async def connected(arm, chrome, xid, url):
    pin, current = await browser_target.resolve(chrome.pid, url=url)
    require(current == url and chrome.alive(), "unowned_page")
    driver = operations = None
    try:
        if arm == "cua-filmed":
            driver = browser.configured_driver(chrome.pid)
        else:
            operations = await CdpBrowserOperations.connect(chrome)
        bridge = browser.BrowserBridge(
            driver, chrome.pid, xid, operations=operations, policy=ExecutionPolicy("exclusive_desktop")
        )
        bridge.target_pin = pin
        await bridge.attach(expect_url=url)
        yield bridge
    finally:
        if operations:
            await operations.close()
        if driver:
            await driver.shutdown()


@contextmanager
def stage(result, name):
    try:
        yield
    except Exception as exc:
        result["checks"][name] = False
        result["errors"][name] = failure_code(exc)
        raise
    result["checks"][name] = True


def failure_code(exc):
    if (
        isinstance(exc, _CALLED_PROCESS_ERROR)
        and isinstance(exc.cmd, (list, tuple))
        and exc.cmd
        and exc.cmd[0] in ("wmctrl", "xprop")
    ):
        return exc.cmd[0] + "_unavailable"
    if isinstance(exc, FilmedRefusal):
        return exc.code
    if isinstance(exc, RuntimeError) and (
        match := re.match(
            r"(?:browser_prepare|bind|snapshot) refused: (?:refused \()?([a-z]+_[a-z_]+)", str(exc)
        )
    ):
        return match[1]
    return code_for(exc)


def scene_guard(pid, xid, take, url, here):
    reason = browser_scene_change(pid, xid, take, url, here)
    if reason:
        match = re.match(r"linux_[a-z_]+(?=:)", reason)
        raise Blocked(match[0] if match else "scene_refused")


def ax_chain(error):
    """Project only process-local reason enums and source sites. No object paths or arguments."""
    chain = []
    while error and len(chain) < 5:
        row = {"error": code_for(error), "sites": []}
        tb = error.__traceback__
        while tb:
            code = tb.tb_frame.f_code
            if Path(code.co_filename).name in ("linux_filmed.py", "linux_ax.py"):
                row["sites"].append([Path(code.co_filename).stem, code.co_name, tb.tb_lineno])
            tb = tb.tb_next
        chain.append(row)
        error = error.__cause__
    return chain


def inspect_browser(pid):
    import gi

    gi.require_version("Atspi", "2.0")
    from gi.repository import Atspi

    def children(parent):
        n = parent.get_child_count()
        require(0 <= n <= 4096, "browser_tree_bound")
        return [parent.get_child_at_index(i) for i in range(n)]

    apps = [app for app in children(Atspi.get_desktop(0)) if app.get_process_id() == pid]
    require(len(apps) == 1, "observer_owner_mismatch")
    stack = [(apps[0], 0)]
    summary = {"visited": 0, "defunct_or_stale": 0, "areas": []}
    while stack:
        node, depth = stack.pop()
        summary["visited"] += 1
        require(node and depth <= 64 and summary["visited"] <= 4096, "browser_observer_bound")
        flags = node.get_state_set()
        stale = flags.contains(Atspi.StateType.STALE) or flags.contains(Atspi.StateType.DEFUNCT)
        summary["defunct_or_stale"] += int(stale)
        role = node.get_role_name()
        if depth == 1 or role in ("document web", "web area", "document frame"):
            bounds = node.get_extents(Atspi.CoordType.SCREEN)
            require(len(summary["areas"]) < 12, "observer_areas_bound")
            summary["areas"].append(
                {
                    "role": int(node.get_role()),
                    "web": role in ("document web", "web area"),
                    "same_process": node.get_process_id() == pid,
                    "visible": flags.contains(Atspi.StateType.VISIBLE),
                    "showing": flags.contains(Atspi.StateType.SHOWING),
                    "depth": depth,
                    "bounds": [bounds.x, bounds.y, bounds.width, bounds.height],
                }
            )
            if depth > 1:
                continue
        if not stale:
            stack.extend((child, depth + 1) for child in children(node))
    print(json.dumps(summary))


def screen_delta(report):
    first, current = report["before"], report["after"]
    projected = (
        "active",
        "app",
        "view",
        "viewport",
        "page",
        "targets",
        "data",
        "result",
        "resultBounds",
        "visible",
    )
    viewport = first["viewport"]
    require(
        len(viewport) == 3 and all(type(v) in (int, float) and math.isfinite(v) for v in viewport),
        "viewport_invalid",
    )
    return {
        "initial_viewport": viewport,
        "changed": [k for k in projected if first.get(k) != current.get(k)],
        "events": len(report["events"]),
        "filter_changed": first["data"]["filter"] != current["data"]["filter"],
        "rows_changed": first["data"]["rows"] != current["data"]["rows"],
    }


def setup(result, pid, xid, url, client, outer):
    evidence = result["evidence"]
    with stage(result, "wrong_pid"):
        expect_refusal(
            lambda: linux_filmed.resolve_linux_filmed_geometry(os.getpid(), xid, mode="browser"),
            "linux_window_identity_lost",
        )
    with stage(result, "geometry"):
        native = linux_filmed.resolve_linux_filmed_geometry(pid, xid)
        require((native.content, native.window) == (client, outer), "client_mismatch")
        evidence["client_matches"] = True
        try:
            geo = linux_filmed.resolve_linux_filmed_geometry(pid, xid, mode="browser")
        except linux_filmed.LinuxFilmedRefusal as exc:
            evidence["causes"] = ax_chain(exc)
            evidence["viewport"] = fixture(url)["after"]["viewport"]
            try:
                evidence["observer"] = json.loads(
                    command(sys.executable, __file__, "--observer", str(pid), timeout=15)
                )
            except (OSError, _SUBPROCESS_ERROR, ValueError) as observer_error:
                evidence["observer_error"] = code_for(observer_error)
            raise
        evidence.update(
            basis=geo.basis,
            web_basis=geo.web_basis,
            content=geo.content,
            window=geo.window,
            displays=geo.display_bounds,
        )
        require(geo.basis == "x11_isolated" and geo.web_basis == "atspi_document_web", "wrong_geometry_basis")
        require(geo.display_bounds == ((0, 0, 1440, 960),) and geo.window == outer, "outer_mismatch")
        require(native.process_start == geo.process_start, "identity_changed")
        report = fixture(url)
        evidence["at_geometry"] = screen_delta(report)
        vw, vh, scale = report["after"]["viewport"]
        evidence["viewport"] = [vw, vh, scale]
        require(scale == 1 and geo.content[2:] == (vw, vh), "web_area_mismatch")
    with stage(result, "setup"):
        state = SimpleNamespace(pid=pid, window_id=xid, mode="browser", posture="exclusive_desktop")
        args = SimpleNamespace(performance_profile="precise")
        require(session._filmed_setup(state, args) is None, "session_refused")
        take = Filmed.from_record(state.filmed)
        require((take.content, take.window) == (geo.content, geo.window), "setup_mismatch")
        take.trace_path = str(Path.home() / "pointer-gestures.jsonl")
    return take


def independent_pointer():
    output = command("xdotool", "getmouselocation", "--shell")
    values = dict(re.findall(r"^(X|Y|SCREEN)=(-?\d+)$", output, re.MULTILINE))
    require(values.get("SCREEN") == "0", "pointer_screen")
    return int(values["X"]), int(values["Y"])


async def action(result, bridge, take, url):
    arm = result["arm"]
    evidence = result["evidence"]
    with stage(result, "target"):
        nm = await bridge.observe()
        controls = [c for c in nm.menu.candidates if c.label == "Open" and not c.offscreen]
        require(
            nm.menu.url == url and len(controls) == 1 and controls[0].role == "button", "ambiguous_target"
        )
        before = fixture(url)
        evidence["before_input"] = screen_delta(before)
        require(not before["events"] and before["before"] == before["after"], "changed_before")
        box = rect(before["after"])
        frame = (*take.viewport(*box[:2]), *box[2:])
        center = (frame[0] + frame[2] / 2, frame[1] + frame[3] / 2)
        evidence.update(target=frame, has_locate=callable(getattr(bridge.operations, "locate", None)))
    with stage(result, "scene"):
        scene_guard(bridge.pid, bridge.window_id, take, url, center)
        await bridge._validate_pin(url)
    if arm == "motion":
        with stage(result, "approach"):
            await take.approach(frame, "Open")
    else:
        if arm != "cdp-control":
            bridge.filmed = take
            bridge.scene = partial(browser_scene_change, bridge.pid, bridge.window_id)
        effect = await bridge.act(nm, "click", controls[0].id)
        evidence.update(dispatched=effect.dispatched is True, effect=effect.effect)
        if not effect.dispatched or effect.effect in ("refused", "unknown"):
            result["checks"]["dispatch"] = False
            code = effect.error_code or "unknown_dispatch"
            result["errors"]["dispatch"] = code if re.fullmatch("[a-z_]{2,80}", code) else "dispatch_blocked"
        else:
            result["checks"]["dispatch"] = True
    after = fixture(url, action=evidence.get("dispatched", False))
    evidence.update(
        event_count=len(after["events"]),
        verified=after["verified"],
        filtered_rows=after["checks"].get("filtered_rows", False),
        ordered_once=after["checks"].get("ordered_once", False),
        rows_after=len(after["after"]["data"]["rows"]),
        no_state_change=not after["events"] and after["after"] == before["after"],
    )
    if arm == "motion":
        with stage(result, "unchanged"):
            require(evidence["no_state_change"], "motion_changed_fixture")
    elif evidence["dispatched"]:
        with stage(result, "readback"):
            require(
                after["verified"] and evidence["ordered_once"] and evidence["event_count"] == 1,
                "unverified_effect",
            )
    elif not evidence["no_state_change"]:
        raise Blocked("refused_but_changed")
    if arm == "cdp-control":
        return
    path = Path(take.trace_path)
    evidence["gesture_count"] = len(take.gestures)
    if not path.exists() and not evidence.get("dispatched") and arm != "motion":
        evidence["trace_absent"] = True
        return
    with stage(result, "trace"):
        here = independent_pointer()
        lines = path.read_text().splitlines()
        require(len(lines) == 1 and len(take.gestures) == 1, "trace_count")
        line = json.loads(lines[0])
        require(line["gesture_id"] == take.gestures[0]["gesture_id"], "trace_identity")
        evidence["motion"] = trace_summary(line, frame, here)
    with stage(result, "endpoint"):
        await take.held(here)
        scene_guard(bridge.pid, bridge.window_id, take, url, here)
        await bridge._validate_pin(url)
    with stage(result, "page_motion"):
        # Trusted DOM pointermoves and the app's own five-point hit check are
        # independent of the XTest post boundary. Do not require one event per post.
        records = after["page_pointer"]
        samples = [p[2:4] for p in records["samples"] if p[1] == "pointermove"]
        evidence.update(page_moves=len(samples), page_dropped=records["dropped"])
        require(
            samples and records["dropped"] == 0 and near(take.viewport(*samples[-1]), here),
            "page_missed_pointer",
        )
        require(rect(after["after"]) == box, "moved_target")
        if arm == "motion":
            require(all(p[1] == "pointermove" for p in records["samples"]), "unexpected_page_input")


async def probe(result, chrome, url):
    pid = chrome.pid
    with stage(result, "window"):
        xid = until(lambda: active_window(pid))
        client, outer = screen_bounds(xid)
        result["evidence"].update(x11_client=client, x11_decorated=outer)
    take = setup(result, pid, xid, url, client, outer)
    try:
        async with connected(result["arm"], chrome, xid, url) as bridge:
            await action(result, bridge, take, url)
    finally:
        with stage(result, "moved_scene"):
            command("wmctrl", "-ir", str(xid), "-e", "0,180,20,-1,-1")
            until(lambda: screen_bounds(xid)[0] != client)
            result["evidence"]["moved_client"] = screen_bounds(xid)[0]
            why = browser_scene_change(pid, xid, take, url)
            require(why and why.startswith("linux_scene_changed:"), "stale_scene_accepted")


def loopback_only(directory):
    # LinuxKit also publishes inert tunnel interfaces. Allow only the exact
    # observed virtual types, and require every non-loopback interface down.
    inert = {"erspan0", "gre0", "gretap0", "ip6_vti0", "ip6gre0", "ip6tnl0", "ip_vti0", "sit0", "tunl0"}
    names = {p.name for p in directory.iterdir() if p.name != "bonding_masters"}
    if "lo" not in names or names - {"lo"} - inert:
        return False
    return all(bool(int((directory / name / "flags").read_text(), 0) & 1) == (name == "lo") for name in names)


def isolated():
    if (
        os.getuid() == 0
        or not Path("/.dockerenv").is_file()
        or not loopback_only(Path("/sys/class/net"))
        or Path.cwd() != Path.home()
        or not re.fullmatch(r"/tmp/footwork-browser\.[A-Za-z0-9]{8}", str(Path.home()))
        or not re.fullmatch(r":\d+", os.environ.get("DISPLAY", ""))
    ):
        raise Blocked("outside_test_container")


def start_accessibility(evidence):
    """Set up the new isolated session as a screen-reader desktop before the browser starts."""
    from jeepney import DBusAddress, new_method_call
    from jeepney.io.blocking import open_dbus_connection
    from jeepney.wrappers import unwrap_msg

    dest = DBusAddress("/org/a11y/bus", bus_name="org.a11y.Bus", interface="org.freedesktop.DBus.Properties")
    with open_dbus_connection(bus="SESSION", auth_timeout=3) as conn:
        for prop in ("IsEnabled", "ScreenReaderEnabled"):
            fields = ("org.a11y.Status", prop)
            write = new_method_call(dest, "Set", "ssv", (*fields, ("b", True)))
            unwrap_msg(conn.send_and_get_reply(write, timeout=3))
            read = new_method_call(dest, "Get", "ss", fields)
            value = unwrap_msg(conn.send_and_get_reply(read, timeout=3))
            require(value == (("b", True),), "accessibility_disabled")
            evidence[prop] = True
    with linux_ax._Bus() as bus:
        result = bus.call(
            linux_ax._DBUS, "org.freedesktop.DBus", "StartServiceByName", "su", (linux_ax._ROOT[0], 0)
        )
        require(result[0] in (1, 2) and bus.unique(linux_ax._ROOT), "registry_unavailable")
        evidence["registry_active"] = True


def run(arm, commit):
    require(arm in ARMS and re.fullmatch("[0-9a-f]{40}", commit), "invalid_invocation")
    result = {
        "arm": arm,
        "commit": commit,
        "host": [platform.freedesktop_os_release()["PRETTY_NAME"], platform.release(), platform.machine()],
        "packages": {
            p: command("dpkg-query", "-W", "-f=${Version}", p)
            for p in ("openbox", "xvfb", "at-spi2-core", "libxtst6")
        },
        "python": platform.python_version(),
        "libraries": {p: version(p) for p in ("jeepney", "psutil", "websockets", "playwright")},
        "checks": {},
        "errors": {},
        "evidence": {},
    }
    try:
        result["libraries"]["cua-driver"] = version("cua-driver")
    except PackageNotFoundError:
        result["libraries"]["cua-driver"] = None
    try:
        binary = browser.chrome_executable()
        result["chromium"] = re.search(r"\d+\.\d+\.\d+\.\d+", command(binary, "--version"))[0]
        with owned_process("openbox"):
            until(
                lambda: (
                    "_NET_SUPPORTING_WM_CHECK(WINDOW)"
                    in command("xprop", "-root", "_NET_SUPPORTING_WM_CHECK")
                    and "Openbox" in command("wmctrl", "-m")
                )
            )
            with stage(result, "accessibility"):
                start_accessibility(result["evidence"])
            with serving("visible_filter") as server:
                url = server.info()["url"]
                with chrome_process(url) as chrome:
                    result["checks"]["launch"] = True
                    asyncio.run(probe(result, chrome, url))
                with stage(result, "cleanup"):
                    require(not chrome.alive() and browser.chrome_pid() is None, "browser_remaining")
    except Exception as exc:  # noqa: BLE001 - retain bounded stage identifiers, never live payloads
        result["errors"]["runtime"] = failure_code(exc)
        result["checks"]["runtime"] = False
        tb = exc.__traceback__
        sites = []
        while tb:
            code = tb.tb_frame.f_code
            if Path(code.co_filename).name in ("portable_browser.py", "linux_filmed.py", "browser_driver.py"):
                sites.append([Path(code.co_filename).stem, code.co_name, tb.tb_lineno])
            tb = tb.tb_next
        result["evidence"]["sites"] = sites
    result.update(assessed(arm, result["checks"]))
    Path("receipt.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    isolated()
    if sys.argv[1] == "--observer":
        try:
            inspect_browser(int(sys.argv[2]))
        except Exception as exc:  # noqa: BLE001 - export only the fixed class or stage code
            print(json.dumps({"error": code_for(exc)}))
    else:
        run(*sys.argv[1:])
