"""Read-only custody checks for the two local film battery layouts on macOS."""

from __future__ import annotations

import hashlib
import http.client
import json
import math
import os
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from evals.film_battery import server
from evals.film_battery.catalog import APPS, ORDERS, describe


class RecordingRefused(RuntimeError):
    """A fixed diagnostic without a URL, paths, browser text or helper stderr."""


def require(ok, reason):
    if not ok:
        raise RecordingRefused(reason)


def _get(port, path):
    """Only loopback GET. No proxies, redirects, WebSocket attachment or browser control."""
    client = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
    try:
        client.request("GET", path)
        response = client.getresponse()
        require(response.status == 200, "observer_unavailable")
        raw = response.read(4_194_305)
        require(len(raw) <= 4_194_304, "observer_oversize")
        return json.loads(raw)
    finally:
        client.close()


def _revision():
    # Same byte order and canonical inventory encoding as server.Attempt.
    assets = (Path(server.__file__).parent / name for name, _ in server.ASSETS.values())
    return hashlib.sha256(server._json(ORDERS) + b"".join(path.read_bytes() for path in assets)).hexdigest()


def _fixture(report, token, revision, opening):
    checks, setup = report["checks"], report["setup"]
    seen = report["last_received_ns"]
    require(
        all(checks.get(k) is True for k in ("valid_stream", "fresh", "viewport_requested"))
        and type(seen) is int
        and 0 <= time.monotonic_ns() - seen <= server.FRESH_NS,
        "fixture_stale",
    )
    scenario, app, journey = setup["scenario"], setup["app"], setup["journey"]
    require(
        report["attempt"] == hashlib.sha256(token.encode()).hexdigest()
        and setup["schema"] == "film-battery/1"
        and setup["ui_sha256"] == revision
        and setup["before"] == report["before"]
        and report["setup_sha256"] == hashlib.sha256(server.setup_bytes(setup)).hexdigest()
        and scenario in ("visible_filter", "panel_filter")
        and app in APPS
        and type(journey) is bool
        and (not journey or scenario == "panel_filter"),
        "fixture_mismatch",
    )
    spec = describe(scenario, journey=journey)
    before, after, events = report["before"], report["after"], report["events"]
    require(
        report["scope"] == spec["scope"]
        and before["view"] == spec["view"]
        and after["view"] in ({"overview", "orders", "projects"} if journey else {"orders"})
        and all(s["app"] == app and s["active"] is True for s in (before, after))
        and before["viewport"] == after["viewport"]
        and isinstance(events, list)
        and not any(e["kind"] in ("visibility", "resize") for e in events),
        "fixture_scene_changed",
    )
    if opening:
        require(not events and checks["settled"] is True, "fixture_not_initial")
    return report["setup_sha256"], tuple(before["viewport"]), seen


def _reservation(state):
    from jevdual import coordination
    from jevdual.coordination import app_resource, desktop_id

    ctor = coordination.Coordinator
    if (
        ctor is coordination._ORIG_COORDINATOR_CLS
        and getattr(ctor, "__init__", None) is coordination._ORIG_COORDINATOR_INIT
    ):
        grant = coordination.read_reservation(state.coordination_token)
    else:
        registry = ctor()
        readonly = getattr(registry, "reservation_record_readonly", None)
        if callable(readonly):
            grant = readonly(state.coordination_token)
        else:
            grant = registry.reservation_record(state.coordination_token)
    require(
        grant
        and grant["state"] == "active"
        and grant["owner"] == state.dir
        and grant["desktop"] == desktop_id()
        and grant["owner_alive"] is not False
        and {"desktop", app_resource("Google Chrome")} <= set(grant["resources"]),
        "reservation_lost",
    )


def _browser(state, url):
    from jevdual import browser_driver as driver
    from jevdual import browser_session_holder as holder

    pin = state.browser_target
    launch = state.browser_launch
    profile = os.environ.get("FOOTWORK_CHROME_PROFILE")
    require(
        profile
        and Path(profile).is_absolute()
        and Path(profile).resolve() == driver.PROFILE_DIR.resolve()
        and driver.PROFILE_DIR.resolve() != (Path.home() / ".config/jevdual/chrome-profile").resolve()
        and launch.get("new_process") is True
        and pin["profile"] == str(driver.PROFILE_DIR.resolve())
        and pin["port"] == driver.PORT
        and pin["pid"] == launch["pid"] == state.pid
        and pin["incarnation"] == launch["incarnation"]
        and re.fullmatch("[A-Fa-f0-9]{32}", pin["target"]),
        "scratch_launch_required",
    )
    if state.browser_holder:
        runtime = holder.recorded_runtime(state.browser_holder, state.path)
        live = holder.holder_live(runtime)
        require(
            live
            and not live.get("private_pin")
            and all(live.get(k) == state.browser_holder[k] for k in ("boot", "pid", "start", "runtime"))
            and live["chrome_pid"] == state.pid
            and live["window_id"] == state.window_id
            and live["chrome_incarnation"] == repr(pin["incarnation"])
            and live["port"] == pin["port"],
            "holder_lost",
        )

    def still_same():
        return driver.chrome_pid() == state.pid and driver._incarnation(state.pid) == pin["incarnation"]

    require(still_same(), "browser_replaced")
    if state.browser_holder:
        # A watchdog GET on the parent process is indistinguishable from another
        # DevTools client at a send. Keep the sole connection owner intact.
        require(holder.exclusive_page(runtime, live, pin["target"], url), "tab_not_exclusive")
        require(still_same(), "browser_replaced")
        return
    rows = _get(driver.PORT, "/json/list")
    require(isinstance(rows, list) and still_same(), "browser_replaced")
    pages = [row for row in rows if row["type"] == "page"]
    require(
        len(pages) == 1 and pages[0]["id"] == pin["target"] and pages[0]["url"] == url, "tab_not_exclusive"
    )


def _contains(outer, inner):
    x, y, w, h = outer
    a, b, c, d = inner
    return x <= a and y <= b and a + c <= x + w and b + d <= y + h


def _scene(state, url, window, content):
    import Quartz
    from jevdual import ax, posture
    from jevdual.pointer_trace import display_geometry

    require(not posture.screen_locked() and posture.frontmost_pid() == state.pid, "foreground_lost")
    win = ax.window_element(state.pid, state.window_id)
    area = ax.web_area(win)
    frame = ax.frame_of(win)
    require(
        ax.is_main(win) is True
        and ax.focused_window_id(state.pid) == state.window_id
        and frame
        and (frame.x, frame.y, frame.w, frame.h) == window
        and area
        and area[1] == url
        and area[0]
        and (area[0].x, area[0].y, area[0].w, area[0].h) == content,
        "scene_changed",
    )
    # Fetch only the selected window's metadata. No image or window title is requested.
    info = Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionIncludingWindow, state.window_id)
    require(
        info
        and len(info) == 1
        and info[0].get(Quartz.kCGWindowNumber) == state.window_id
        and info[0].get(Quartz.kCGWindowOwnerPID) == state.pid
        and info[0].get(Quartz.kCGWindowIsOnscreen)
        and info[0].get(Quartz.kCGWindowLayer) == 0
        and tuple(info[0][Quartz.kCGWindowBounds][k] for k in ("X", "Y", "Width", "Height")) == window,
        "window_lost",
    )
    screens = [d for d in display_geometry() if _contains(d["bounds"], window)]
    require(len(screens) == 1, "display_ambiguous")
    return screens[0]["id"], screens[0]["backing_scale"]


@dataclass(frozen=True)
class Scene:
    pid: int
    window_id: int
    window: tuple
    content: tuple
    backing_scale: float
    viewport: tuple


class Guard:
    """Pin a session, its sole tab and fresh fixture generation for this take."""

    def __init__(self, session, url):
        require(sys.platform == "darwin", "macos_required")
        grant = re.fullmatch(r"http://127\.0\.0\.1:([1-9][0-9]{0,4})/([0-9a-f]{32})/", url)
        require(grant and int(grant[1]) <= 65535, "invalid_scratch_grant")
        self.port, self.token = int(grant[1]), grant[2]
        self.session = Path(session).resolve()
        self.url = url
        self.revision = _revision()
        self.pin = None
        self.seen = 0

    def check(self, *, opening=False):
        return self._check(opening=opening, preparing=False)

    def check_preparing(self):
        """Recheck a pinned off-camera setup. This path cannot open or check a recorder."""
        require(self.pin is not None, "scope_denied")
        self._check(opening=True, preparing=True)

    def _check(self, *, opening, preparing):
        from jevdual.surface_inspect import load_session

        try:
            state = load_session(self.session)
            if preparing:
                require(state.filmed and state.filmed.get("take_ended") == "starting_mark_unconfirmed"
                        and not state.take and not state.pending and state.status == "open"
                        and not state.filmed.get("gestures") and not state.filmed.get("last_pointer"),
                        "setup_not_fresh")
            require(
                state.mode == "browser"
                and state.posture == "exclusive_desktop"
                and state.coordination_token
                and state.secret_names == []
                and not (state.pending or {}).get("secret")
                and state.browser_tab
                and state.last_url == self.url
                and state.filmed
                and (preparing or not state.filmed.get("take_ended"))
                and set(state.browser_target) == {"pid", "incarnation", "profile", "port", "target"},
                "scope_denied",
            )
            _reservation(state)
            _browser(state, self.url)
            setup, viewport, seen = _fixture(
                _get(self.port, f"/{self.token}/evidence"),
                self.token,
                self.revision,
                opening,
            )
            window, content = tuple(state.filmed["window"]), tuple(state.filmed["content"])
            display, backing = _scene(state, self.url, window, content)
            require(
                len(viewport) == 3
                and all(type(v) in (float, int) and math.isfinite(v) for v in window + content + viewport)
                and all(v > 0 for v in viewport)
                and _contains(window, content)
                and viewport[:2] == content[2:]
                and viewport[2] == backing,
                "geometry_mismatch",
            )
            scene = Scene(state.pid, state.window_id, window, content, backing, viewport)
            # CUA renews local handles on attach. The CDP page target survives reconnects.
            pin = (
                scene,
                state.browser_target,
                state.browser_holder,
                state.coordination_token,
                display,
                setup,
            )
            require(self.pin is None or self.pin == pin, "binding_changed")
            require(seen >= self.seen, "fixture_rewound")
            self.pin, self.seen = pin, seen
            return scene
        except RecordingRefused:
            raise
        except Exception:  # noqa: BLE001 - redact every observer diagnostic at this boundary
            raise RecordingRefused("scope_unavailable") from None
