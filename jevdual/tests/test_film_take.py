"""Full operator sequence with an in-memory page, simulated helper pipes and no live devices."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import io
import json
import os
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import psutil
import pytest
from jevdual import (
    browser_driver as driver,
)
from jevdual import (
    browser_session_holder as holders,
)
from jevdual import (
    browser_target,
    cli,
    coordination,
    effectors,
    filmed_scroll,
    performance,
    platform_identity,
    pointer_trace,
    preflight,
    session,
    take_export,
)
from jevdual.filmed import Filmed

from evals.film_battery.catalog import ORDERS, describe
from evals.film_battery.server import Attempt
from evals.film_recorder import protocol, scope
from evals.film_take import Refused, host, workflow
from evals.film_take import __main__ as main
from tests.test_film_recorder import CONTENT, TARGET, WINDOW, Pipe
from tests.test_take_export import SENTINEL, display

PORT = 49281


def read(path):
    return json.loads(path.read_bytes())


def approach(film):
    # Browser input approaches with the desktop pointer. The page operation is separate.
    target = (150.0, 185.0)
    trace = pointer_trace.GestureTrace(film, "approach", SENTINEL, (130.0, 180.0), target)
    trace.started(0.0, SimpleNamespace(now=lambda: 0.0))
    trace.post("move", *target, lambda: None)
    if film.capture_fps is not None:
        capture = performance.CaptureDwell.from_record(vars(film))
        start = pointer_trace.uptime_raw_ns()
        time.sleep(capture.planned_s)
        end = pointer_trace.uptime_raw_ns()
        trace.record["dwell"] = {**capture.metadata(), "planned_s": capture.planned_s, "start_ns": start,
                                 "end_ns": end, "actual_s": (end - start) / 1e9}
    trace.finish(SimpleNamespace(location=lambda: target), "arrived")


class Page:
    """A recycled button and a separate effect stream. No HTTP server is created."""

    server_port = 50000

    def __init__(self, root, scenario, app):
        self.lock = threading.Lock()
        self.current = Attempt(root, describe(scenario), app, None)
        self.panel = 0
        self.selected = "All"
        self.clipped = False
        self.send("ready")
        self.send("sample")

    def info(self):
        return {"url": f"http://127.0.0.1:{self.server_port}/{self.current.token}/"}

    def send(self, kind, value=None):
        sequence = self.current.sequence + 1
        rows = [[ref, status] for ref, _, status, _ in ORDERS if self.selected in ("All", status)]
        targets = {"Open": {"visible": True}, "Filters": {"visible": True}}
        targets["Closed" if self.panel else "All orders"] = {"visible": not self.clipped}
        selected = self.selected != "All"
        screen = {
            "app": self.current.app, "view": "orders", "active": True, "viewport": [1200, 800, 2],
            "page": 0, "targets": targets, "visible": True,
            "result": f"{len(rows)} {self.selected.lower()} orders" if selected else "12 orders",
            "data": {
                "filter": self.selected, "rows": rows, "panel": self.panel,
                "selection": {"name": self.selected, "visible": True} if selected else None,
                "headerY": 10, "closedY": 542 - self.panel, "fold": 300,
            },
        }
        self.current.accept({
            "seq": sequence, "ms": sequence, "screen": screen, "kind": kind, "value": value,
        })


class World:
    """Retain the real CLI parse, claims, preflight, receipts, take, recorder and export."""

    def __init__(self, tmp_path):
        self.root = tmp_path / "take"
        self.tmp_path = tmp_path
        self.scratch = tmp_path / "short"
        self.helper = tmp_path / "capture-helper"
        self.script = tmp_path / "tools" / "takeover.sh"
        self.script.parent.mkdir()
        for file in (self.script, self.helper):
            file.write_bytes(b"simulated")
            file.chmod(0o700)
        self.fault = None
        self.events = []
        self.inputs = []
        self.replies = []
        self.live = None
        self.pid = None
        self.snapshots = 0
        self.pipe = Pipe(self.root / "capture")
        self.pipe.changed = self.protocol
        self.pipe.records = self.frames

    def args(self, scenario="visible_filter", app="harbor", profile="natural"):
        return [
            "--app", app, "--scenario", scenario, "--profile", profile,
            "--helper", str(self.helper), "--takeover", str(self.script),
            "--output", str(self.root), "--execute-live",
        ]

    def notice(self, script, mode):
        self.events.append("notice-" + mode)
        assert script == self.script
        if self.fault == "declined" and mode == "start":
            raise Refused("takeover_declined")
        if self.fault == "return" and mode == "done":
            raise Refused("return_unconfirmed")

    @contextlib.contextmanager
    def serving(self, scenario, *, app):
        self.page = Page(self.tmp_path, scenario, app)
        try:
            yield self.page
        finally:
            self.events.append("retired")

    def private(self, **kwargs):
        self.scratch.mkdir(mode=0o700)
        return self.scratch

    @property
    def current_command(self):
        # All three transports log the command before dispatch. The recorder can append
        # a status event on another thread during dispatch, including during readback.
        return next((event for event in reversed(self.events) if not event.startswith("helper-")), None)

    def invoke(self, env, command, args):
        self.events.append(" ".join((command, *args[:1])) if command in {"do", "take"} else command)
        assert env["FOOTWORK_CHROME_PORT"] == str(PORT)
        assert env["FOOTWORK_CHROME_PROFILE"] == str(self.scratch / "profile")
        assert env["FOOTWORK_BROWSER_HOLDER"] == "1" and env["TMPDIR"] == str(self.scratch)
        assert not {"TYPESAFE_API_KEY", "FOOTWORK_SECRET_SENTINEL", "FOOTWORK_SESSION"} & env.keys()
        assert args[-2:] == ["--session", str(self.root / "session")]
        if command in ("do", "done"):
            assert "--no-judge" in args
        if command == "do":
            assert "--snapshot-id" in args
            self.inputs.append(args)
        data = io.StringIO(json.dumps({"command": command, "args": args}))
        output = io.StringIO()
        with patch.object(sys, "stdin", data), contextlib.redirect_stdout(output):
            code = cli.main(["invoke"])
        reply = json.loads(output.getvalue())
        self.replies.append(reply)
        if self.fault == "lost-start" and command == "start":
            raise RuntimeError(SENTINEL)
        if self.fault == "lost-begin" and command == "take" and args[0] == "begin":
            raise RuntimeError(SENTINEL)
        if self.fault == "lost-holder" and command == "do":
            (Path(self.live["runtime"]) / "holder.json").unlink()
            self.live = None
        if self.fault == "other-take" and command == "do":
            state = session.SessionState.load(self.root / "session")
            state.take["id"] = "another-take"
            state.save()
        if self.fault == "profile" and command == "look":
            profile = self.scratch / "profile"
            profile.rename(self.scratch / "retired-profile")
            profile.mkdir()
            (profile / "foreign").touch()
        if self.fault == "uncertain" and command == "do":
            reply["data"]["receipt"]["dispatched"] = None
        if self.fault == "other-receipt" and command == "do":
            reply["data"]["receipt"]["action_id"] = "9d8dcfda-c1e7-48f0-958c-872d0f416a49"
        if self.fault == "missing-readback" and command == "look" and self.page.selected != "All":
            reply["data"]["page_text"]["shown"] = ""
        if self.fault == "late-effect" and command == "look" and self.page.selected != "All":
            self.page.send("filter", self.page.selected)
            self.page.send("sample")
        if self.fault == "stale" and command == "look" and self.page.panel:
            reply["data"]["snapshot_id"] = read(self.root / "shot-1.json")["snapshot_id"]
        if self.fault == "replaced" and command == "look":
            self.live["pid"] += 1
        if self.fault == "close" and command == "done":
            reply["data"]["judge_skipped"] = False
        if self.fault == "leak" and command == "look":
            raise RuntimeError(self.page.info()["url"] + SENTINEL)
        if self.fault == "export" and command == "done":
            (self.root / "session" / "pointer-gestures.jsonl").write_text("invalid\n")
        return code, reply

    async def spawn(self, **kwargs):
        assert kwargs == {"url": "about:blank", "page_accessibility": True}
        self.pid = 71
        self.events.append("launched")
        runtime = self.scratch / f"fw-bh-{os.getuid()}" / "holder"
        runtime.mkdir(parents=True)
        (runtime / "holder.json").touch()
        self.pin = {
            "pid": self.pid, "incarnation": 12.5, "port": PORT,
            "profile": str(self.scratch / "profile"), "target": TARGET,
        }
        self.live = {
            "runtime": str(runtime), "boot": "simulated", "pid": 82, "start": 11.5,
            "chrome_pid": self.pid, "chrome_incarnation": "12.5", "window_id": 42, "port": PORT,
            "launch_identity": {"pid": self.pid, "incarnation": 12.5, "new_process": True},
        }
        return dict(self.live)

    async def retire(self, runtime, *, expected):
        if self.live:
            assert self.live["pid"] == expected["pid"] == 82
            assert runtime == Path(self.live["runtime"])
            self.events.append("retire")
            (runtime / "holder.json").unlink()
            self.live = None

    def terminate(self):
        self.events.append("terminate")
        if self.fault in {"slow-shutdown", "changed-after-term"}:
            return
        self.pid = None

    def kill(self):
        self.events.append("kill")
        self.pid = None

    def process(self, pid):
        if self.pid is None:
            raise psutil.NoSuchProcess(pid)
        assert self.pid == pid == 71

        def wait(*, timeout):
            if self.pid:
                raise psutil.TimeoutExpired(timeout)

        return SimpleNamespace(create_time=lambda: 14.5 if self.fault == "reused" else 12.5,
                               status=lambda: "running", terminate=self.terminate, kill=self.kill, wait=wait)

    async def resolve(self, pid, *, url=None, expected=None):
        assert pid == self.pid
        assert url in (None, self.page.info()["url"])
        assert expected in (None, self.pin)
        return self.pin.copy(), self.page.info()["url"]

    def film(self, state, args):
        if self.fault == "start":
            return SENTINEL
        settings = Filmed(WINDOW, CONTENT)
        settings.configure_profile(args.performance_profile, capture_fps=getattr(args, "capture_fps", None))
        state.filmed = settings.to_record()

    def observation(self):
        self.snapshots += 1
        self.page.send("sample")
        refs = [(2, "Open"), (9, "Filters")]
        refs.extend([(3, "Other"), (15, "Closed")] if self.page.panel else [(3, "All orders")])
        if self.fault == "duplicate-open":
            refs.append((77, "Open"))
        if self.fault == "duplicate" and not self.page.panel:
            refs.append((77, "All orders"))
        if self.page.panel and (self.fault == "duplicate-wait" or (
            self.fault == "duplicate-revealed" and self.events.count("look") == 2
        )):
            refs.append((77, "Closed"))
        return driver.menu_from_semantic({
            "page": {"url": self.page.info()["url"], "title": SENTINEL},
            "snapshot": {"id": f"snap-{self.snapshots}", "complete": self.fault != "incomplete"},
            "refs": [
                {"ref": f"snap-{self.snapshots}:{n}", "role": "button", "name": label,
                 "actions": ["click"], "backend_node_id": n + 100,
                 "states": {"pressed": str(self.page.selected == label).lower()}}
                for n, label in refs
            ],
            "content_refs": [{"role": "statictext", "name": self.page.current.after["result"]}],
        })

    def protocol(self, cmd, reply):
        self.events.append("helper-" + cmd)
        if self.fault == "no-frame" and cmd == "status":
            reply["result"]["frames_written"] = 0
        if self.fault == "interrupted" and cmd == "status" and self.inputs:
            reply["result"]["state"] = "interrupted"

    def frames(self, capture, frames):
        take = read(self.root / "session" / "session.json")["take"]
        frames["timebase"] = {"num": 1, "den": 1}
        frames["rows"][-1]["display_host_ticks"] = take["end_ns"] + 100
        frames["rows"][1]["display_host_ticks"] = frames["rows"][0]["display_host_ticks"]
        capture["capture_stop_host_ticks"] = take["end_ns"] + 200

    def get(self, port, path):
        if port == PORT:
            assert path == "/json/list"
            return [{"id": TARGET, "type": "page", "url": self.page.info()["url"]}]
        assert port == self.page.server_port and path == f"/{self.page.current.token}/evidence"
        return self.page.current.evidence()


@pytest.fixture
def world(tmp_path, monkeypatch):
    return rehearsal_world(tmp_path, monkeypatch)


def rehearsal_world(tmp_path, monkeypatch):
    if os.environ.get("FOOTWORK_LIVE") == "1":
        pytest.skip("this offline suite requires the isolated coordination registry")
    tmp_path = tmp_path.resolve()
    w = World(tmp_path)
    monkeypatch.setattr(main, "notice", w.notice)
    monkeypatch.setattr(main, "_interrupts", lambda: contextlib.nullcontext(lambda: None))
    monkeypatch.setattr(main, "serving", w.serving)
    monkeypatch.setattr(host, "_port", lambda: PORT)
    monkeypatch.setattr(host, "tempfile", SimpleNamespace(mkdtemp=w.private))
    monkeypatch.setattr(host, "psutil", SimpleNamespace(
        Process=w.process, NoSuchProcess=psutil.NoSuchProcess, TimeoutExpired=psutil.TimeoutExpired,
        STATUS_ZOMBIE=psutil.STATUS_ZOMBIE,
    ))
    monkeypatch.setattr(host, "_invoke", w.invoke)
    monkeypatch.setattr(driver, "chrome_pid", lambda: w.pid)
    monkeypatch.setattr(driver, "_incarnation", lambda pid: (
        14.5 if w.fault == "changed-after-term" and "terminate" in w.events else 12.5
    ))
    monkeypatch.setattr(driver, "PORT", PORT)
    monkeypatch.setattr(driver, "PROFILE_DIR", w.scratch / "profile")
    monkeypatch.setattr(effectors, "require_available", lambda _: None)
    monkeypatch.setattr(holders, "enabled", lambda: True)
    monkeypatch.setattr(holders, "spawn_owned", w.spawn)
    monkeypatch.setattr(holders, "retire_settled", w.retire)
    monkeypatch.setattr(holders, "holder_live", lambda _: w.live)
    monkeypatch.setattr(holders, "exclusive_page", lambda runtime, record, target, url: (
        record == w.live and str(runtime) == w.live["runtime"] and target == TARGET and url == w.page.info()["url"]
    ))
    monkeypatch.setattr(holders, "devtools_clients", lambda _: [{"pid": 82}])
    monkeypatch.setattr(browser_target, "resolve", w.resolve)
    monkeypatch.setattr(session, "_filmed_setup", w.film)

    async def no_alternative(*args, **kwargs):
        from jevdual.effectors.base import BrowserReply

        return BrowserReply("ok", "", False, {"choice": None}, dispatched=False)

    monkeypatch.setattr(holders.RemoteBrowserOperations, "inspect_caption", no_alternative)
    monkeypatch.setattr(platform_identity, "boot_identity", lambda: "simulated")
    monkeypatch.setattr(scope, "_scene", lambda *_: (1, 2))
    monkeypatch.setattr(scope, "_get", w.get)
    monkeypatch.setattr(protocol, "subprocess",
                        SimpleNamespace(Popen=w.pipe.launch, PIPE=-1, DEVNULL=-3, TimeoutExpired=TimeoutError))
    for module in (main, scope, preflight):
        monkeypatch.setattr(module, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.delenv("FOOTWORK_CUSTODY_GRANT", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.setenv("TYPESAFE_API_KEY", SENTINEL)
    monkeypatch.setenv("FOOTWORK_SECRET_SENTINEL", SENTINEL)
    monkeypatch.setattr(preflight, "_read_pointer", lambda: (500, 400))
    monkeypatch.setattr(Filmed, "admit", lambda *args, **kwargs: None)
    display(monkeypatch)

    async def no_op(*_args, **_kwargs):
        pass

    async def attach(bridge, **kwargs):
        bridge.tab_id = "fixture"
        bridge.target_id = "bound"

    async def navigate(bridge, url):
        assert url == w.page.info()["url"]
        return driver.BrowserEffect("navigate", 0, "navigate", "confirmed")

    async def observe(bridge, **kwargs):
        bridge.last = w.observation()
        return bridge.last

    async def locate(*_args, **_kwargs):
        if w.fault == "preflight":
            return None, "blocked", {}
        return (60, 70, 100, 45), "", {}

    async def probe(*args):
        return driver.BrowserEffect("scroll", 3, "All orders", "ready", dispatched=False)

    async def act(bridge, view, op, cid, text, **kwargs):
        candidate, _, refused = bridge._validate_target(view, op, cid, **kwargs)
        assert refused is None
        label = candidate.label
        effect = driver.BrowserEffect(op, cid, label, "confirmed")
        if w.fault != f"missing-{op}-approach":
            approach(bridge.filmed)
        if op == "scroll":
            assert (label, text) == ("All orders", "down 400")
            w.page.panel = 400
            w.page.clipped = w.fault == "clipped"
            w.page.send("panel", 400)
            now = pointer_trace.uptime_raw_ns()
            effect.wheel_timeline = {
                "outcome": "complete", "moved_px": 380 if w.fault == "wrong-distance" else 400,
                "clock": pointer_trace.CLOCK,
                "events": [] if w.fault == "no-wheel" else [{"t_ns": now, "measured_ns": now}],
            }
        else:
            assert op == "click" and label == ("Closed" if w.page.panel else "Open")
            w.page.selected = label
            w.page.send("filter", label)
            if w.fault == "double":
                w.page.send("filter", label)
        w.page.send("sample")
        return effect

    sleep = asyncio.sleep

    async def fast_sleep(_seconds):
        await sleep(0.001)

    monkeypatch.setattr(asyncio, "sleep", fast_sleep)
    monkeypatch.setattr(filmed_scroll, "preflight_scroll", probe)
    for method, function in {
        "attach": attach, "navigate": navigate, "observe": observe, "act": act, "_scene": no_op,
        "_locate": locate,
    }.items():
        monkeypatch.setattr(driver.BrowserBridge, method, function)

    # Keep negative fixtures bounded without changing the observer's independent freshness clock.
    ticks = iter(range(0, 1000, 6))
    monkeypatch.setattr(workflow, "time", SimpleNamespace(monotonic_ns=time.monotonic_ns,
                                                          monotonic=lambda: next(ticks), sleep=lambda _: None))
    return w


@pytest.mark.parametrize("app", ["harbor", "folio"])
@pytest.mark.parametrize(("scenario", "profile"), [
    (scenario, profile)
    for scenario in ("visible_filter", "panel_filter")
    for profile in performance.PROFILE_NAMES if profile != "legacy" or scenario == "visible_filter"
])
def test_rehearsal_real_cli_and_sidecars(world, capsys, app, scenario, profile):
    w = world
    code = main.main(w.args(scenario, app, profile))
    result = capsys.readouterr()
    report = json.loads(result.out)
    assert code == 0, (report, w.events, w.replies[-1:] if w.replies else [])
    assert not result.err and SENTINEL not in result.out and "127.0.0.1" not in result.out
    assert report == read(w.root / "report.json")
    assert report["profile"] == read(w.root / "session" / "session.json")["filmed"]["profile"] == profile
    assert report["fixture_verified"] and report["recording_finalized"] and report["exported"]
    assert report["returned"] and all(report["cleanup"].values())
    assert w.live is None and w.pid is None and not w.scratch.exists()
    assert not any(r["state"] == "active" for r in coordination.Coordinator().status()["reservations"])
    expected = ["notice-start", "start", "launched", "look", "preflight", "helper-prepare",
                "helper-start", "take begin"]
    if scenario == "panel_filter":
        expected.extend(["do scroll", "look", "preflight"])
        assert w.inputs[0][1:4] == ["3", "down", "400"]
        assert read(w.root / "panel.json")["after"]["targets"]["Closed"]["visible"]
    expected.extend(["do click", "look", "take end", "helper-stop", "helper-readback", "done",
                     "retire", "terminate", "retired", "notice-done"])
    assert [event for event in w.events if event != "helper-status"] == expected
    assert w.events.index("helper-status") < w.events.index("take begin")
    for index, args in enumerate(w.inputs, start=1):
        shot = read(w.root / f"shot-{index}.json")
        assert read(w.root / f"preflight-{index}.json")["ready"]
        assert shot["steps"][0]["target"] == int(args[1])
        assert shot["snapshot_id"] == args[args.index("--snapshot-id") + 1]
        offset = w.events.index("do " + args[0])
        assert w.events[offset - 1] == w.events[offset + 1] == "helper-status"
    assert w.inputs[-1][1] == ("15" if scenario == "panel_filter" else "2")
    assert (w.root / "capture" / "take.frames.json").read_bytes() == w.pipe.frame_bytes
    binding = read(w.root / "export" / "take-binding.json")
    assert binding["frames_sha256"] == hashlib.sha256(w.pipe.frame_bytes).hexdigest()
    moves = [json.loads(line) for line in (w.root / "export" / "pointer-gestures.jsonl").read_bytes().splitlines()]
    assert [g["kind"] for g in moves] == ["approach"] * len(w.inputs)
    assert [g["action_id"] for g in moves] == [
        response["data"]["receipt"]["action_id"] for response in w.replies if response["data"].get("receipt")
    ]
    assert set(os.listdir(w.root / "export")) == set(take_export.FILES)
    for path in (w.root / "export").iterdir():
        assert SENTINEL not in path.read_text() and w.page.current.token not in path.read_text()
    assert read(w.root / "after.json")["verified"]
    assert read(w.root / "before.json")["setup_sha256"] == hashlib.sha256((w.root / "setup.json").read_bytes()).hexdigest()
    assert all(path.stat().st_mode & 0o077 == 0 for path in [w.root, *w.root.rglob("*")])


@pytest.mark.parametrize(
    ("fault", "error", "sent"),
    [
        ("declined", "takeover_declined", []),
        ("start", "start_refused", []),
        ("lost-start", "operation_failed", []),
        ("preflight", "preflight_refused", []),
        ("incomplete", "observation_incomplete", []),
        ("duplicate", "target_unavailable", []),
        ("no-frame", "recording_interrupted", []),
        ("leak", "operation_failed", []),
        ("clipped", "panel_unconfirmed", ["scroll"]),
        ("stale", "target_unavailable", ["scroll"]),
        ("duplicate-revealed", "target_unavailable", ["scroll"]),
        ("duplicate-wait", "do_refused", ["scroll"]),
        ("interrupted", "recording_interrupted", ["scroll"]),
        ("uncertain", "effect_unconfirmed", ["scroll"]),
        ("double", "after_unconfirmed", ["scroll", "click"]),
        ("close", "close_unconfirmed", ["scroll", "click"]),
        ("return", "return_unconfirmed", ["scroll", "click"]),
        ("export", "operation_failed", ["scroll", "click"]),
    ],
)
def test_failure_stops_input_and_preserves_the_attempt(world, capsys, fault, error, sent):
    w = world
    w.fault = fault
    assert main.main(w.args("panel_filter")) == 1
    console = capsys.readouterr()
    report = read(w.root / "report.json")
    assert report["error"] == error, (report, w.events)
    assert not report["exported"] and not (w.root / "export").exists()
    assert SENTINEL not in console.out and "127.0.0.1" not in console.out and not console.err
    assert [row[0] for row in w.inputs] == sent
    assert w.pid is None and w.live is None and not w.scratch.exists()
    if fault == "declined":
        assert w.events == ["notice-start"]
        return
    assert w.events.count("launched") == 1 and w.events[-1] == "notice-done"
    assert w.events.count("terminate") == w.events.count("retire") == 1
    assert all(report["cleanup"].values())
    assert not any(r["state"] == "active" for r in coordination.Coordinator().status()["reservations"])
    if fault in ("start", "lost-start", "preflight", "incomplete", "duplicate", "leak"):
        assert not w.pipe.opened
    elif fault == "no-frame":
        assert "take begin" not in w.events and w.pipe.closed
    else:
        assert w.events.count("take end") == 1 and w.pipe.closed
        assert (w.root / "session" / "take-events.jsonl").is_file()
        if fault in ("double", "clipped", "stale", "duplicate-wait", "duplicate-revealed", "uncertain", "interrupted"):
            assert read(w.root / "failure.json")["events"]
            assert not (w.root / "capture").exists()
        else:
            assert report["recording_finalized"] and (w.root / "capture" / "take.mp4").exists()


@pytest.mark.parametrize("scenario", ["visible_filter", "panel_filter"])
def test_duplicate_open_blocks_only_the_selected_target(world, scenario):
    world.fault = "duplicate-open"
    panel = scenario == "panel_filter"
    assert main.main(world.args(scenario)) == (0 if panel else 1)
    assert [args[0] for args in world.inputs] == (["scroll", "click"] if panel else [])
    assert (world.root / "export").is_dir() == panel


@pytest.mark.parametrize("fault", ["reused", "replaced", "profile"])
def test_never_signal_or_remove_a_replacement(world, capsys, fault):
    w = world
    w.fault = fault
    assert main.main(w.args()) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["error"] == "cleanup_incomplete" and not report["exported"]
    assert not report["cleanup"]["scratch"] and w.scratch.is_dir()
    assert report["cleanup"]["reservation"] and w.events[-1] == "notice-done"
    if fault == "replaced":
        assert "retire" not in w.events and w.live["pid"] == 83 and not w.inputs
    else:
        assert "terminate" not in w.events
    if fault == "profile":
        assert (w.scratch / "profile" / "foreign").is_file() and not w.inputs


def test_opt_in_is_exact_and_only_fresh_output_is_allowed(world, capsys):
    w = world
    for args in (
        w.args()[:-1], [*w.args()[:-1], "--execute"], w.args("panel_filter", profile="legacy"),
        w.args("drag_card"), w.args(app="other"), [*w.args(), "--url", SENTINEL],
    ):
        with pytest.raises(SystemExit) as exc:
            main.main(args)
        assert exc.value.code == 2
    assert not w.root.exists() and not w.events
    w.root.mkdir()
    prior = w.root / "prior"
    prior.write_text("kept")
    assert main.main(w.args()) == 1 and list(w.root.iterdir()) == [prior] and not w.events
    assert SENTINEL not in capsys.readouterr().err


@pytest.mark.parametrize("problem", ["script", "helper", "platform", "symlink"])
def test_refuse_untrusted_inputs_before_notice(world, monkeypatch, problem):
    if problem == "script":
        world.script.chmod(0o770)
    elif problem == "helper":
        world.helper.chmod(0o600)
    elif problem == "platform":
        monkeypatch.setattr(main, "sys", SimpleNamespace(platform="linux"))
    else:
        world.script.unlink()
        world.script.symlink_to(world.helper)
    assert main.main(world.args()) == 1 and not world.events


def test_preexisting_reservation_is_not_this_new_run(world, monkeypatch):
    registry = coordination.Coordinator()
    assert registry.path.parent.resolve() == world.tmp_path

    async def previous():
        owner = str(world.root / "session")
        async with registry.claim(owner, ["desktop", coordination.app_resource("Chrome")]) as claim:
            return registry.reserve(claim, claim.resources)

    token = asyncio.run(previous())
    calls = []

    def blocked(env, command, args):
        calls.append(command)
        return 7, {"exit_code": 7, "command_completed": False, "error": {"code": "coordination_refused"}}

    monkeypatch.setattr(host, "_invoke", blocked)
    assert main.main(world.args()) == 1
    assert registry.reservation_record(token)["state"] == "active"
    assert calls == []
    assert world.events[-1] == "notice-done"


def test_absent_profile_lookup_alone_does_not_prove_exit(world, monkeypatch):
    monkeypatch.setattr(driver, "chrome_pid", lambda: None if "done" in world.events else world.pid)
    assert main.main(world.args()) == 1
    assert not read(world.root / "report.json")["cleanup"]["browser"]
    assert world.pid == 71 and "terminate" not in world.events
    assert (world.scratch / "profile").is_dir()
    assert not (world.root / "export").exists()


@pytest.mark.parametrize("fault", ["slow-shutdown", "changed-after-term", "already-gone"])
def test_shutdown_verifies_original_incarnation(world, monkeypatch, fault):
    world.fault = fault
    if fault == "already-gone":
        def lookup():
            if "done" in world.events:
                world.pid = None
            return world.pid

        monkeypatch.setattr(driver, "chrome_pid", lookup)
    replaced = fault == "changed-after-term"
    assert main.main(world.args()) == int(replaced)
    assert ("terminate" in world.events) == (fault != "already-gone")
    assert ("kill" in world.events) == (fault == "slow-shutdown")
    assert world.scratch.exists() == replaced
    assert (world.root / "export").is_dir() != replaced
    assert world.events[-1] == "notice-done"


@pytest.mark.parametrize("fault", ["lost-begin", "lost-holder", "other-take", "cancel"])
def test_interruption_closes_only_the_pinned_take(world, monkeypatch, capsys, fault):
    world.fault = fault
    if fault == "cancel":
        def cancelled():
            if world.inputs:
                raise Refused("interrupted")

        monkeypatch.setattr(main, "_interrupts", lambda: contextlib.nullcontext(cancelled))
    assert main.main(world.args("panel_filter")) == 1
    console = capsys.readouterr()
    assert SENTINEL not in console.out + console.err
    assert world.events[-1] == "notice-done" and world.events.count("start") == 1
    assert not (world.root / "export").exists() and not (world.root / "capture").exists()
    assert world.pipe.closed and "done" not in world.events
    assert [args[0] for args in world.inputs] == ([] if fault == "lost-begin" else ["scroll"])
    assert world.events.count("take end") == int(fault != "other-take")
    ledger = world.root / "session" / "take-events.jsonl"
    assert (json.loads(ledger.read_bytes().splitlines()[-1])["what"] == "take_end") == (fault != "other-take")
    assert world.live is None and world.pid is None and not world.scratch.exists()


@pytest.mark.parametrize("fault", [
    "other-receipt", "missing-scroll-approach", "no-wheel", "wrong-distance",
    "missing-click-approach", "missing-readback", "late-effect",
])
def test_partial_action_evidence_cannot_qualify(world, fault):
    world.fault = fault
    assert main.main(world.args("panel_filter", "folio", "presenter")) == 1
    early = fault in {"other-receipt", "missing-scroll-approach", "no-wheel", "wrong-distance"}
    assert [args[0] for args in world.inputs] == (["scroll"] if early else ["scroll", "click"])
    assert not (world.root / "export").exists()
    assert world.events.count("take end") == 1
    assert world.events[-1] == "notice-done" and not world.scratch.exists()


@pytest.mark.parametrize("fault", [None, "preflight", "declined"])
def test_first_target_probe_never_opens_a_recorder_or_dispatches(world, monkeypatch, capsys, fault):
    w = world
    w.fault = fault
    notices = []

    def notice(script, mode, **kwargs):
        notices.append((mode, kwargs))
        w.notice(script, mode)

    monkeypatch.setattr(main, "notice", notice)
    args = w.args()
    i = args.index("--helper")
    args[i:i + 2] = ["--preflight-only"]
    w.helper.unlink()
    assert main.main(args) == int(bool(fault))
    report = json.loads(capsys.readouterr().out)
    assert notices[0] == ("start", {"probe": True, "mark": False})
    if fault == "declined":
        assert w.events == ["notice-start"]
    else:
        assert report["returned"] and all(report["cleanup"].values()) and notices[-1] == ("done", {})
        assert w.events.count("preflight") == 1
        if fault is None:
            assert report["preflight_only"] and report["stage"] == "checked"
            assert "done" in w.events
    assert not w.inputs and "take begin" not in w.events and not report["exported"]
    assert not report["recording_finalized"] and not report["fixture_verified"]
    assert not any((w.root / name).exists() for name in ("export", "capture"))


def test_probe_is_mutually_exclusive_with_recording_and_journey(world):
    with pytest.raises(SystemExit):
        main.parse(world.args() + ["--preflight-only"])
    args = world.args("panel_filter")
    i = args.index("--helper")
    args[i:i + 2] = ["--preflight-only", "--journey"]
    with pytest.raises(SystemExit):
        main.parse(args)
