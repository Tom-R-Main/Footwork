"""Opt-in capture of one local Chromium journey in the detached Xvfb guest only."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import psutil
from jevdual import browser_session_holder, linux_x11, take_events, take_export
from jevdual.filmed import Filmed
from jevdual.session import SessionState
from jevdual.surface_inspect import load_session

from evals.film_battery.server import setup_bytes
from evals.film_recorder import operator, scope
from evals.film_recorder.scope import RecordingRefused, require
from evals.film_take import Refused, journey, workflow
from scripts.linux import portable_journey as local
from scripts.linux.portable_browser import active_window, isolated, scene_guard, stage
from scripts.linux.portable_desktop import Blocked
from scripts.linux.portable_supervisor import (
    DWELL_MODES,
    FILTER_MODES,
    FLOW_MODES,
    MODES,
    ONCE_MODES,
    PACED_MODES,
    PERSISTENT_MODES,
    RATED_MODES,
    WARM_MODES,
    capture_profile,
)

BIN = Path("/opt/record")


def _display():
    isolated()
    env = operator._environment(True)
    display, auth = env["DISPLAY"], env["XAUTHORITY"]
    require(sys.platform == "linux" and not os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
            and not Path("/dev/dri").exists(), "display_scope")
    found = []
    for p in psutil.process_iter(["name", "uids", "cmdline", "create_time"]):
        if p.info["name"] == "Xvfb" and p.info["uids"].real == os.getuid():
            argv = p.info["cmdline"]
            if (argv and argv[1:2] == [display] and "-auth" in argv
                    and argv[argv.index("-auth") + 1] == auth and "-nolisten" in argv
                    and argv[argv.index("-nolisten") + 1] == "tcp" and "-ac" not in argv):
                found.append((p.pid, p.info["create_time"]))
    require(len(found) == 1, "xvfb_required")
    return display, auth, found[0]


def warm_scratch(state, mode):
    """Recheck the isolated attachment in the parent and on each child request."""
    home = Path.home()
    scratch = home / "runtime"
    require(mode in WARM_MODES and state.filmed["profile"] == capture_profile(mode)
            and _rate_matches(state.filmed, mode)
            and (mode not in FLOW_MODES or os.environ.get("FOOTWORK_ATSPI_TRANSPORT") == "pipelined")
            and state.path == home / "session" and os.environ.get("FOOTWORK_SESSION") == str(state.path)
            and state.browser_target["profile"] == str(home / "chrome") == os.environ.get("FOOTWORK_CHROME_PROFILE")
            and os.environ.get("TMPDIR") == os.environ.get("XDG_RUNTIME_DIR") == str(scratch)
            and os.environ.get("FOOTWORK_BROWSER_HOLDER") == "1"
            and os.environ.get("FOOTWORK_CHROME_OZONE") == os.environ.get("XDG_SESSION_TYPE") == "x11"
            and not os.environ.get("FOOTWORK_CUSTODY_GRANT"), "warm_scope")
    return scratch, _display()


@contextlib.contextmanager
def geometry_reader(mode):
    """Each process owns its reader. Only the interpreter and library are reused."""
    if mode not in FLOW_MODES:
        yield None
        return
    from jevdual.linux_x11_helper import x11_window_context

    if mode in PERSISTENT_MODES:
        from jevdual.linux_scene_session import linux_scene_session

        with x11_window_context(), linux_scene_session(enabled=True, x11_helper=False) as scene_session:
            yield scene_session
        return
    with x11_window_context():
        yield None


@contextlib.contextmanager
def commands(result):
    """The CLI boundaries outlive a failed pipe. Only a clean exit can publish stamps."""
    from evals.film_take.warm_commands import WarmCommands

    mode = result["record_mode"]
    require(mode in WARM_MODES, "unknown_capture")
    browser = _Browser(None, result)
    browser.env = {**os.environ, "FOOTWORK_X11_WARM_CAPTURE": mode}
    options = SimpleNamespace(journey=True, profile=capture_profile(mode))
    warm = WarmCommands(browser, options, result["evidence"])
    with stage(result, "warm_commands"):
        try:
            with geometry_reader(mode), warm:
                yield warm
        finally:
            if warm.pipe is not None:
                warm.status["exit"] = warm.pipe.process.poll()
        require(type(warm.status.get("exit")) is int and warm.status["exit"] == 0, "warm_shutdown_failed")


def _client_window(pid, xid, film):
    require(active_window(pid) == xid, "not_active")
    x, y, w, h = film.content
    hit = linux_x11.window_at((x + w / 2, y + h / 2))
    require(hit and hit.get("window_id") == xid and hit.get("pid") == pid
            and hit.get("override_redirect") is False
            and hit.get("app_class") in operator._X11_CLASSES, "x11_owner")
    return hit["app_class"]


def _only_controller(port, pid):
    from jevdual.browser_target import catalog_guard
    from jevdual.coordination import CoordinationError

    try:
        with catalog_guard(required=True):
            clients = browser_session_holder.devtools_clients(port)
    except (CoordinationError, OSError) as exc:
        raise RecordingRefused("catalog_guard_unavailable") from exc
    require(clients is not None, "client_scan_unavailable")
    require(clients, "client_scan_empty")
    require(all(c["pid"] == pid for c in clients), "other_client")


def _rate_matches(film, mode):
    if mode in RATED_MODES:
        return film.get("capture_fps") == 30 and film.get("dwell_s") == 0.1
    return "capture_fps" not in film


class _Window:
    """Watch the XID, AT-SPI document, holder and exact fixture during recorder activity."""

    def __init__(self, browser, app, *, standalone=False):
        self.browser = browser
        self.standalone = standalone
        self.mode = getattr(browser, "result", {}).get("record_mode")
        self.profile = "efficient" if standalone else capture_profile(self.mode)
        self.app = app
        self.display = _display()
        self.url = browser.owner["last_url"]
        match = re.fullmatch(r"http://127\.0\.0\.1:([1-9][0-9]{0,4})/([0-9a-f]{32})/", self.url)
        require(app in ("harbor", "folio") and match and int(match[1]) <= 65535, "wrong_page")
        self.port, self.token = int(match[1]), match[2]
        self.assets = scope._revision()
        self.pin, self.seen = None, 0
        self.scene_session = None
        if self.mode in PERSISTENT_MODES:
            from jevdual.linux_scene_session import active_scene_session

            self.scene_session = active_scene_session()

    def check(self, *, opening=False):
        try:
            return self._snapshot(opening)
        except RecordingRefused:
            raise
        except Exception:  # noqa: BLE001 - do not forward desktop, path or D-Bus details
            raise RecordingRefused("x11_check_unavailable") from None

    def _snapshot(self, opening):
        timing = getattr(getattr(self, "browser", None), "timing", None)
        if timing:
            timing.mark("before_guard")
        require(_display() == self.display, "xvfb_changed")
        if timing:
            timing.mark("display")
        browser = self.browser
        state = load_session(browser.session)
        require(state.dir == str(browser.session) and state.mode == "browser" and state.status == "open"
                and state.posture == "exclusive_desktop" and state.filmed["profile"] == self.profile
                and _rate_matches(state.filmed, self.mode)
                and not (state.pending or {}).get("secret") and not state.secret_names
                and not state.filmed.get("take_ended") and not state.browser_target.get("private_grant")
                and all(getattr(state, k) == browser.owner[k] for k in (
                    "pid", "window_id", "last_url", "browser_target", "browser_holder", "coordination_token")),
                "recording_scope")
        require(os.path.samefile(psutil.Process(state.pid).exe(), os.environ["FOOTWORK_CHROME_EXECUTABLE"])
                and Path(state.browser_target["profile"]) == Path.home() / "chrome", "unowned_browser")
        scope._reservation(state)
        record, pin = state.browser_holder, state.browser_target
        live = browser_session_holder.holder_live(Path(record["runtime"]))
        require(live and all(live[k] == record[k] for k in ("pid", "boot", "start"))
                and live["chrome_pid"] == state.pid == pin["pid"] and live["window_id"] == state.window_id
                and live["chrome_incarnation"] == repr(pin["incarnation"]) and not live.get("private_pin"),
                "holder_not_live")
        if timing:
            timing.mark("binding")
        # The attached holder already enforces the recipient during each command.
        # An observer CDP request must never look like a second controller to that holder.
        if browser.channel.acquire(blocking=False):
            try:
                local._guest_page(state, self.url)
            finally:
                browser.channel.release()
        else:
            _only_controller(pin["port"], record["pid"])
        if timing:
            timing.mark("catalog")
        data = scope._get(self.port, f"/{self.token}/evidence")
        setup, viewport, seen = scope._fixture(data, self.token, self.assets, opening)
        require(data["setup"]["app"] == self.app and data["setup"]["journey"] is (not self.standalone)
                and data["setup"]["scenario"] == "panel_filter" and seen >= self.seen,
                "wrong_fixture")
        film = Filmed.from_record(state.filmed)
        if timing:
            timing.mark("fixture")
        scene_ctx = (
            self.scene_session.bind()
            if self.scene_session is not None and self.scene_session.usable()
            else contextlib.nullcontext()
        )
        with scene_ctx:
            scene_guard(state.pid, state.window_id, film, self.url, None)
        if timing:
            timing.mark("scene")
        name = _client_window(state.pid, state.window_id, film)
        window, content = tuple(film.window), tuple(film.content)
        require(viewport == (*content[2:], 1) and scope._contains(window, content), "bad_geometry")
        scene = operator._X11Scene(state.pid, state.window_id, window, content, 1, viewport, name)
        require(self.pin is None or self.pin == (scene, setup), "target_changed")
        self.pin, self.seen = (scene, setup), seen
        if timing:
            timing.mark("window")
        return scene


class _Browser(local.Guest):
    preflight_only = False

    def __init__(self, state, result):
        require(state is None or not state["take"], "take_already_started")
        super().__init__(state, result, before_take=True)
        mode = result.get("record_mode")
        self.profile = capture_profile(mode)
        self.channel = threading.Lock()
        self.recorder = None
        self.timing = None
        if mode in PACED_MODES or mode in ONCE_MODES or os.environ.get("FOOTWORK_X11_MEASURE_CHECKS") == "1":
            from scripts.linux.portable_check_timing import Checks

            require(result.get("record_mode") in WARM_MODES, "measurement_scope")
            self.timing = Checks()

    def check_recorder(self):
        if self.timing is None:
            self.recorder.check()
        else:
            self.timing.check(self.recorder.check)

    def bind(self, state, warm, root):
        require(self.owner is None and not state["take"] and warm.browser is self, "warm_binding_invalid")
        self.owner, self.warm = state, warm
        self.directories = {p: p.lstat() for p in (self.root, self.session, self.root / "chrome", root)}
        warm.bind(self._state())

    def _intact(self):
        return all(os.path.samestat(meta, p.lstat()) for p, meta in self.directories.items())

    def command(self, name, *args):
        require(self.take_id or name in ("look", "preflight"), "outside_take")
        if self.take_id:
            require(self.recorder is not None, "recording_missing")
        if self.recorder is not None:
            self.check_recorder()
        with self.channel:
            return super().command(name, *args)

    def boundary(self, verb, *, offline=False):
        from scripts.linux.portable_input import cli

        require(not offline or (self.warm is not None and verb == "end"), "bad_boundary")
        if not offline:
            self.recorder.check()
        with self.channel:
            require(verb in ("begin", "end") and (self.take_id is None) is (verb == "begin"), "bad_boundary")
            if self.warm:
                self._state()
            require(cli(self.result, "take", verb, warm=self.warm) == 0, "boundary_failed")
            take = load_session(self.session).take
            require(take.get("clock") == "CLOCK_MONOTONIC" and take.get("id")
                    and bool(take.get("end_ns")) is (verb == "end"), "boundary_unconfirmed")
            if verb == "begin":
                self.take_id = take["id"]
            else:
                require(take["id"] == self.take_id, "different_take")
        if not offline:
            self.recorder.check()

    @contextlib.contextmanager
    def ledger(self):
        if self.warm is None:
            self.boundary("begin")
            yield
            self.boundary("end")
            return
        path = self.session / take_events.NAME
        require(not os.path.lexists(path), "take_already_started")
        earliest = take_events.uptime_raw_ns()
        try:
            self.boundary("begin")
            yield
            self.recorder.check()
        finally:
            # An interrupted begin may already have committed. Never retry a boundary or
            # depend on a functioning recorder, command pipe or holder to close this ledger.
            if self.take_id is None and path.is_file():
                take = load_session(self.session).take
                require(take.get("id") and earliest <= take["start_ns"] <= take_events.uptime_raw_ns(),
                        "boundary_unconfirmed")
                self.take_id = take["id"]
            if self.take_id:
                self.boundary("end", offline=True)
        self.recorder.check()


def destination(result):
    mode, revision = result["record_mode"], result["commit"]
    require(mode in MODES and re.fullmatch("[0-9a-f]{40}", revision), "unknown_case")
    return Path("/tmp") / f"fw-operator-{mode}-{revision}"


def verify_filter_ledger(evidence):
    ledger = evidence["ledger"]
    require(evidence["verified"] is True and evidence["final_page_unchanged"] is True
            and evidence["all_approaches_complete"] is True and evidence["approaches"] == 2
            and ledger["take_start"] == ledger["take_end"] == 1
            and ledger["action_start"] == ledger["action_end"] == ledger["pointer_arrived"] == 2
            and ledger["scrolled"] == ledger["scrolling"] == 1
            and ledger["typing"] == ledger["typed"] == ledger["gesture_unassessed"] == 0
            and [r["status"] for r in evidence["motion"]] == ["arrived", "arrived"], "incomplete_ledger")


def _filter_result(result, observer, sent, held):
    with stage(result, "result"):
        final = observer.settled("after", since=sent, newer_than=held["last_received_ns"])
        require(final["events"] == held["events"] and final["after"] == held["after"], "result_changed")
        events = final["events"]
        require(final["verified"] is True and final["checks"] and all(v is True for v in final["checks"].values())
                and final["after"]["data"]["panel"] == workflow.WHEEL_PX
                and final["after"]["data"]["filter"] == "Closed"
                and len(events) >= 2 and events[-1]["kind"] == "filter"
                and all(e["kind"] == "panel" for e in events[:-1]), "filter_unconfirmed")
        result["evidence"]["filter"] = {
            "profile": "efficient", "displacement_px": workflow.WHEEL_PX, "selection_count": 1,
            "panel_events": len(events) - 1, "post_capture_readback": True,
            **({"capture_fps": 30} if result["record_mode"] in DWELL_MODES else {}),
        }


def _record(browser, observer, first, report, guard, root, probe):
    with operator._record_guarded(guard=guard, output=root / "capture", helper=BIN / "capture-helper",
                                  mcp=BIN / "capture-mcp") as recording:
        browser.recorder = recording
        recording.check()
        standalone = not probe and browser.result["record_mode"] in FILTER_MODES
        observer.settled("before")
        if probe:
            for _ in range(6):
                time.sleep(0.25)
                recording.check()
            observer.settled("before")
            require(not browser._state().take, "probe_has_take")
        else:
            def check():
                browser.check()
                browser.check_recorder()

            with browser.ledger():
                if standalone:
                    with stage(browser.result, "filter"):
                        sent, held = workflow.filter_actions(browser, observer, report, check, first)
                else:
                    _journey(browser, observer, report, check, first)
    require(recording.seal is not None, "capture_not_sealed")
    if not probe:
        browser.result["evidence"]["observer"] = recording.observer_health()
    if standalone:
        _filter_result(browser.result, observer, sent, held)
    return recording.seal


def _journey(browser, observer, report, check, first):
    with stage(browser.result, "journey"):
        if browser.result["record_mode"] in ONCE_MODES:
            require(isinstance(browser, _Browser) and browser.take_id and browser.recorder is not None
                    and browser.warm is not None, "recording_missing")
            journey._run(browser, observer, report, check, first, before_command=browser.check)
        else:
            journey._run(browser, observer, report, check, first)
        local.complete(local.summarize(report))
    with stage(browser.result, "result"):
        final = observer.settled("same")
        require(final["verified"] is True and all(final["checks"].values()), "save_unconfirmed")
        require(sum(e["kind"] == "save-project" for e in final["events"]) == 1, "duplicate_save")


def rehearse(result, state, server, app, *, warm=None):
    mode, report = result["record_mode"], {}
    probe = mode == "capture_probe"
    require(app == MODES[mode], "layout_mismatch")
    standalone = mode in FILTER_MODES
    options = SimpleNamespace(journey=not standalone, app=app, scenario="panel_filter",
                              profile=capture_profile(mode))
    require((mode in WARM_MODES) == (warm is not None), "warm_mode_mismatch")
    browser = warm.browser if warm else _Browser(state, result)
    with stage(result, "initial"):
        isolated()
        root = destination(result)
        if warm:
            root.mkdir(mode=0o700)
            browser.bind(state, warm, root)
        if standalone:
            require(result["scenario"] == "panel_filter" and state["filmed"]["profile"] == "efficient"
                    and _rate_matches(state["filmed"], mode),
                    "filter_scope")
            observer = workflow.Evidence(server, options)
        else:
            journey._registered(options, server)
            observer = journey.Evidence(server, options)
        require(observer.url == state["last_url"], "url_mismatch")
        before = observer.settled("before")
        if warm:
            with (browser.root / "setup.json").open("xb") as stream:
                stream.write(setup_bytes(before["setup"]))
        if standalone:
            local.prepare_document(browser, observer, standalone=True)
            first = workflow._prepare(browser, 1, "scroll", workflow.ANCHOR)
            guard = _Window(browser, app, standalone=True)
        else:
            if not probe:
                local.prepare_document(browser, observer)
            first = workflow._prepare(browser, 1, "click", "Orders")
            guard = _Window(browser, app)
        if not warm:
            root.mkdir(mode=0o700)
    try:
        with stage(result, "operator"):
            seal = _record(browser, observer, first, report, guard, root, probe)
            if browser.timing:
                result["evidence"]["guard_stamps_sha256"] = browser.timing.publish(root)
                result["evidence"]["guard_schedule"] = "command" if mode in ONCE_MODES else "outer_and_command"
            marker = json.loads(seal.marker)
            _, hashes = seal.files(root / "capture")
            result["evidence"]["recording"] = {
                "sha256": hashes, "take_sha256": marker["files"]["take"]["sha256"],
                "recorder": marker["recorder"], "clock": marker["clock"], "frames": marker["frames"],
                "canvas": marker["canvas"], "fps": marker["fps"], "probe": probe,
            }
            return seal
    except (RecordingRefused, Refused) as exc:
        if getattr(exc, "recorder", None):
            result["evidence"]["recorder_step"] = exc.recorder.get("command")
            result["evidence"]["diagnostics"] = exc.recorder.get("issues", [])
        code = str(exc)
        raise Blocked(code if re.fullmatch("[a-z][a-z0-9_]{1,63}", code) else "capture_refused") from None
    finally:
        if not standalone:
            result["evidence"]["journey"] = local.summarize(report)


def export(result, session, seal):
    root = destination(result)
    with stage(result, "export"):
        paths, hashes = seal.files(root / "capture")
        state = SessionState.load(session)
        require(state.take.get("clock") == "CLOCK_MONOTONIC" and state.take.get("end_ns"), "take_not_closed")
        args = SimpleNamespace(media=paths["video"], capture=paths["capture"], frames=paths["frames"],
                               output=root / "export")
        if result["record_mode"] in WARM_MODES:
            from evals.film_take.warm_commands import STAMPS, verify_stamps

            # Verify against the original session and every preflight before the guest home
            # disappears. Retain only the verified timing file beside the private export.
            home = session.resolve().parent
            checksum = verify_stamps(home, report=result["evidence"])
            raw = take_export._read(home / STAMPS, take_export.MAX_SIDECAR, private=True)
            require(hashlib.sha256(raw).hexdigest() == checksum, "warm_stamps_invalid")
            with (root / STAMPS).open("xb") as stream:
                stream.write(raw)
            require(take_export._read(root / STAMPS, take_export.MAX_SIDECAR, private=True) == raw,
                    "warm_stamps_invalid")
        out = take_export.export_take(state, args, capture_hashes=hashes)
        result["evidence"]["proof"] = {key: v for key, v in out["binding"].items() if key.endswith("_sha256")}
