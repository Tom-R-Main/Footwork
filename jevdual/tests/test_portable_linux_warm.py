"""The guest route with simulated launch, holder, X11, recorder and application peers."""

import contextlib
import io
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from jevdual import cli, coordination, pointer_trace, take_events

from evals.film_battery.server import Attempt
from evals.film_recorder import RecordingRefused
from evals.film_take import Refused, save
from evals.film_take import _command_pipe as transport
from evals.film_take import _warm_worker as worker
from evals.film_take import warm_commands as warm
from scripts.linux import portable_capture as capture
from scripts.linux import portable_input as guest
from scripts.linux import portable_supervisor as supervisor
from tests.test_film_journey import Visit, rehearsal_visit
from tests.test_film_recorder import CONTENT, WINDOW
from tests.test_film_take import SENTINEL, read
from tests.test_take_export import recorder, rows, sha

SHA = "a" * 40


def _linux(monkeypatch):
    monkeypatch.setattr(capture, "_display", lambda: (":44", "simulated", (33, 1)))
    original = worker.binding

    def linux_binding(*args, **kwargs):
        with patch.object(worker, "sys", SimpleNamespace(platform="linux")):
            return original(*args, **kwargs)

    monkeypatch.setattr(worker, "binding", linux_binding)
    monkeypatch.setattr(warm, "binding", linux_binding)
    for module in (pointer_trace, take_events, warm):
        monkeypatch.setattr(module, "CLOCK", "CLOCK_MONOTONIC")

    accept = Attempt.accept
    finish = pointer_trace.GestureTrace.finish

    def guest_scale(self, packet):
        packet["screen"]["viewport"][-1] = 1
        return accept(self, packet)

    def counted(self, *args, **kw):
        self.record["posted"] = len(self.posts)
        return finish(self, *args, **kw)

    monkeypatch.setattr(Attempt, "accept", guest_scale)
    monkeypatch.setattr(pointer_trace.GestureTrace, "finish", counted)


@pytest.fixture
def run(tmp_path, monkeypatch):
    world = rehearsal_visit(tmp_path, monkeypatch)
    home = world.root
    home.mkdir(mode=0o700)
    world.scratch = home / "runtime"
    world.scratch.mkdir(mode=0o700)
    profile = home / "chrome"
    profile.mkdir(mode=0o700)
    world.output = tmp_path.resolve() / "operator"
    world.workers, world.boundaries, world.short = [], [], []
    monkeypatch.chdir(home)
    monkeypatch.setattr(guest.browser_driver, "PROFILE_DIR", profile)
    _linux(monkeypatch)

    async def attach(**kwargs):
        await world.spawn(**kwargs)
        world.live["launch_identity"]["new_process"] = False
        world.live["target_id"] = "simulated-handle"
        world.pin["profile"] = str(profile)
        return dict(world.live)

    monkeypatch.setattr(guest.browser_session_holder, "spawn_owned", attach)
    monkeypatch.setattr(guest.browser_session_holder, "_exclusive_catalog", lambda *_: True)
    monkeypatch.setattr(guest, "isolated", lambda: None)
    monkeypatch.setattr(guest.platform, "freedesktop_os_release", lambda: {"PRETTY_NAME": "synthetic"})
    monkeypatch.setattr(guest, "version", lambda _: "synthetic")
    monkeypatch.setattr(guest.browser_driver, "chrome_executable", lambda: "chrome")
    monkeypatch.setattr(guest, "command", lambda *_: "1.0.0.1")
    monkeypatch.setattr(guest, "owned_process", lambda _: contextlib.nullcontext())
    monkeypatch.setattr(guest, "until", lambda _: None)
    monkeypatch.setattr(guest, "start_accessibility", lambda _: None)
    monkeypatch.setattr(guest, "active_window", lambda _: 42)
    monkeypatch.setattr(guest, "scene_guard", lambda *_: None)
    monkeypatch.setattr(guest, "fixture", lambda _: world.page.current.evidence())
    monkeypatch.setattr(guest.linux_filmed, "resolve_linux_filmed_geometry", lambda *a, **kw: SimpleNamespace(
        basis="x11_isolated", web_basis="atspi_document_web", content=CONTENT, window=WINDOW,
    ))
    monkeypatch.setattr(capture, "isolated", lambda: None)
    monkeypatch.setattr(capture, "psutil", SimpleNamespace(Process=lambda _: SimpleNamespace(exe=lambda: __file__)))
    monkeypatch.setattr(capture, "_client_window", lambda *_: "Chromium")
    monkeypatch.setattr(capture, "scene_guard", lambda *_: None)
    monkeypatch.setattr(capture, "destination", lambda _: world.output)
    monkeypatch.setattr(capture.local, "prepare_document", lambda browser, _: browser.check())

    @contextlib.contextmanager
    def chrome(url, *, defer_navigation):
        assert defer_navigation and url == world.page.info()["url"]
        try:
            yield SimpleNamespace(pid=71, alive=lambda: True)
        finally:
            world.pid = None

    def serving(scenario, *, app, journey):
        assert scenario == "panel_filter" and journey
        world.page = Visit(world.tmp_path, app, world)
        world.observation = world.page.observation
        return contextlib.nullcontext(world.page)

    @contextlib.contextmanager
    def recording(*, guard, output, **kwargs):
        guard.check(opening=True)
        output.mkdir()

        def check():
            guard.check()
            if world.fault == "cancel" and world.sent:
                raise RecordingRefused("recording_interrupted")

        peer = SimpleNamespace(check=check, seal=None,
                               observer_health=lambda: {"completed": 3, "elapsed_ns": 6, "max_gap_ns": 3})
        yield peer
        state = capture.SessionState.load(home / "session")
        example = recorder(output, state)
        files = {"video": Path(example.media), "capture": Path(example.capture), "frames": Path(example.frames)}
        hashes = {k: sha(v) for k, v in files.items()}
        marker = {"files": {"take": {"sha256": "f" * 64}}, "recorder": "simulated",
                  "clock": "CLOCK_MONOTONIC", "frames": 3, "canvas": [], "fps": 30}
        peer.seal = SimpleNamespace(marker=json.dumps(marker), files=lambda _: (files, hashes))

    monkeypatch.setattr(guest, "chrome_process", chrome)
    monkeypatch.setattr(guest, "serving", serving)
    monkeypatch.setattr(capture.operator, "_record_guarded", recording)

    def one_shot(argv, *, input, **kw):
        assert argv[:3] == [sys.executable, "-m", "jevdual.cli"]
        words = ["start"] if input else argv[4:]
        name = " ".join(words[:2]) if words[0] in ("take", "control") else words[0]
        world.boundaries.append(name)
        out = io.StringIO()
        with patch.object(sys, "stdin", io.StringIO(input or "")), contextlib.redirect_stdout(out):
            code = cli.main(argv[3:])
        if (world.fault, name) in (("lost-begin", "take begin"), ("lost-end", "take end")):
            raise EOFError(SENTINEL)
        return SimpleNamespace(returncode=code, stdout=out.getvalue(), stderr="")

    monkeypatch.setattr(guest, "subprocess", SimpleNamespace(run=one_shot, DEVNULL=-1))
    def cold(env, name, args):
        assert not world.workers
        world.events.append(name)
        world.short.append((name, args))
        return worker.invoke(name, args)

    monkeypatch.setattr(capture.local.host, "_invoke", cold)
    launch = transport.subprocess.Popen

    def spawn(args, **kwargs):
        assert args[:5] == [sys.executable, "-s", "-P", "-m", "evals.film_take._warm_worker"]
        assert kwargs["env"]["JEVDUAL_PURE_PY"] == "1" and "VIRTUAL_ENV" not in kwargs["env"]
        args[4] = "tests.test_portable_linux_warm"
        return launch(args, **kwargs)

    class Child(transport.CommandPipe):
        def __init__(self, env):
            if world.fault == "launch":
                raise OSError(SENTINEL)
            save(home / "simulation.json", {"fault": world.fault})
            super().__init__(env)
            world.workers.append(self)

        def exchange(self, request):
            try:
                answer = super().exchange(request)
            finally:
                path = home / f"simulated-{self.seq}.json"
                if path.exists():
                    observed = read(path)
                    world.sent = [tuple(item) for item in observed["sent"]]
                    world.short.append(observed["command"])
                    for packet in observed["packets"]:
                        world.page.current.accept(packet)
            if world.sent:
                if world.fault == "clock":
                    answer["started_ns"] = 0
                if world.fault == "revoked":
                    coordination.Coordinator().revoke(capture.load_session(home / "session").coordination_token)
            return answer

        def close(self, **kwargs):
            super().close(**kwargs)
            if world.fault == "preflight":
                (home / "preflight-1.json").write_text("{}")

    monkeypatch.setattr(transport.subprocess, "Popen", spawn)
    monkeypatch.setattr(warm, "CommandPipe", Child)

    def execute(mode="capture_warm_harbor", fault=None, *, measure=False):
        world.fault = fault
        env = {
            "HOME": str(home), "XDG_RUNTIME_DIR": str(world.scratch), "XDG_SESSION_TYPE": "x11",
            "FOOTWORK_CHROME_PROFILE": str(profile), "FOOTWORK_CHROME_OZONE": "x11",
            "FOOTWORK_CHROME_EXECUTABLE": __file__, "JEVDUAL_PURE_PY": "1",
        }
        if measure:
            env["FOOTWORK_X11_MEASURE_CHECKS"] = "1"
        old = os.umask(0o077)
        try:
            with patch.dict(os.environ, env, clear=True):
                guest.run(mode, SHA)
        finally:
            os.umask(old)
        pending = read(home / "receipt.json")
        assert not pending["arm_passed"] and not pending["qualified"]
        assert pending["record_mode"] == mode and pending["scenario"] == "journey_" + supervisor.MODES[mode]
        raw = json.dumps(pending)
        for text in (SENTINEL, str(home), "127.0.0.1", world.page.current.token, "Atlas", "Lima"):
            assert text not in raw
        world.pending = pending
        world.result = supervisor.assess(pending, before=0, after=0, drained=True)
        return world

    return execute


@pytest.mark.parametrize("app", ["harbor", "folio"])
@pytest.mark.parametrize("reuse", [False, True])
def test_registered_guest_capture(run, app, reuse):
    mode = ("capture_warm_" if reuse else "capture_") + app
    w = run(mode)
    assert w.result["arm_passed"], (w.result["errors"], w.boundaries, w.result["calls"][-2:])
    assert w.result["qualified"] is False
    assert w.result["evidence"]["journey"]["capture"] == "unassessed"
    assert w.boundaries == ["start", "take begin", "take end", "done", "control yield"]
    assert len(w.workers) == int(reuse) and w.live is w.pid is None
    inputs = [args for name, args in w.short if name == "do"]
    assert len(w.sent) == len(inputs) == 9 and w.sent[-1] == ("click", "Save")
    assert inputs[-1][2:4] == ["--hold-ms", "500"]
    assert len({args[args.index("--snapshot-id") + 1] for args in inputs}) == 9
    path = w.output / warm.STAMPS
    assert (w.output / "export" / "take-binding.json").is_file()
    if reuse:
        status = w.result["evidence"]["warm_commands"]
        assert status == {"started": True, "reaped": True, "exit": 0, "stamps_sha256": sha(path)}
        assert warm.verify_stamps(w.root, report=w.result["evidence"]) == sha(path)
        assert not path.stat().st_mode & 0o077 and path.read_bytes() == (w.root / warm.STAMPS).read_bytes()
        commands = read(path)["commands"]
        assert len(commands) == len(w.short) + 4
        assert sum(row["exit_code"] == 4 for row in commands) == 2
        assert [row["action_id"] for row in commands if row["command"] == "do"] == [
            r["action_id"] for r in rows(w.output / "export" / take_events.NAME) if r["what"] == "action_start"
        ]
    else:
        assert not path.exists() and "warm_commands" not in w.result["evidence"]


@pytest.mark.parametrize(("fault", "count"), [
    ("launch", 0), ("lost-begin", 0), ("lost", 1), ("clock", 1), ("holder", 1), ("cancel", 1),
    ("revoked", 1), ("display", 1), ("double-save", 9), ("exit", 9), ("preflight", 9), ("lost-end", 9),
])
def test_uncertainty_stops_input_but_not_independent_teardown(run, fault, count):
    w = run(fault=fault)
    assert len(w.sent) == count
    assert not w.result["arm_passed"] and not (w.output / "export").exists()
    if fault == "launch":
        assert w.boundaries == ["start", "done", "control yield"]
    else:
        assert w.workers[0].process.poll() is not None
        assert w.boundaries == ["start", "take begin", "take end", "done", "control yield"]
        take = read(w.root / "session" / "session.json")["take"]
        if fault == "revoked":
            assert not take.get("end_ns")
            assert [c["code"] for c in w.result["calls"][-3:-1]] == ["coordination_refused"] * 2
        else:
            assert take["end_ns"] and w.result["checks"]["done"] and w.live is None
    assert w.result["checks"]["released"]
    assert not coordination.Coordinator().status()["requests"]
    if fault == "exit":
        assert w.result["evidence"]["warm_commands"]["exit"] == 7
        assert not w.result["checks"]["worker_exit"]
    if fault == "preflight":
        assert w.result["checks"]["worker_exit"] and not w.result["checks"]["command_stamps"]


@pytest.mark.parametrize("mode", ["capture_warm_harbor", "capture_warm_folio"])
def test_warm_output_and_supervisor_require_worker_and_stamp_evidence(mode):
    assert capture.destination({"record_mode": mode, "commit": SHA}) == Path(f"/tmp/fw-operator-{mode}-{SHA}")
    for name, commit in ((mode, SHA[:8]), ("capture_warm_probe", SHA), ("capture_warm", SHA)):
        with pytest.raises(RecordingRefused, match="unknown_case"):
            capture.destination({"record_mode": name, "commit": commit})

    status = {"started": True, "reaped": True, "exit": 0, "stamps_sha256": "a" * 64}
    pending = {
        "record_mode": mode, "checks": {"warm_commands": True, "export": True},
        "pending_process_check": True, "errors": {}, "evidence": {"warm_commands": status},
    }

    def passed():
        return supervisor.assess(pending, before=0, after=0, drained=True)["arm_passed"]

    assert passed()
    for key, bad in (("exit", False), ("exit", 7), ("started", False), ("reaped", False),
                     ("stamps_sha256", None), ("stamps_sha256", "a" * 63)):
        pending["evidence"]["warm_commands"] = {**status, key: bad}
        assert not passed()
    pending["evidence"].clear()
    assert not passed()


def test_mac_and_default_worker_cannot_adopt_guest_attachment(monkeypatch):
    state = SimpleNamespace(browser_target={"profile": "/scratch/profile"}, browser_holder={"runtime": "holder"},
                            browser_launch={"new_process": False}, last_url="")
    for platform, mode in (("darwin", "capture_warm_harbor"), ("darwin", None), ("linux", None)):
        monkeypatch.setattr(worker, "sys", SimpleNamespace(platform=platform))
        with pytest.raises(Refused, match="warm_binding_invalid"):
            worker.binding(state, x11_mode=mode)
    state.browser_launch["new_process"] = True
    with pytest.raises(Refused, match="warm_binding_invalid"):
        worker.binding(state, x11_mode="capture_warm_folio")


def test_attachment_requires_exact_guest_paths_and_isolation(tmp_path, monkeypatch):
    home = tmp_path.resolve()
    state = SimpleNamespace(filmed={"profile": "natural"}, path=home / "session",
                            browser_target={"profile": str(home / "chrome")})
    env = {
        "HOME": str(home), "FOOTWORK_CHROME_PROFILE": str(home / "chrome"), "FOOTWORK_BROWSER_HOLDER": "1",
        "TMPDIR": str(home / "runtime"), "XDG_RUNTIME_DIR": str(home / "runtime"),
        "XDG_SESSION_TYPE": "x11", "FOOTWORK_CHROME_OZONE": "x11", "FOOTWORK_SESSION": str(state.path),
    }
    mode = "capture_warm_folio"
    with patch.dict(os.environ, env, clear=True):
        monkeypatch.setattr(capture, "_display", lambda: "isolated")
        assert capture.warm_scratch(state, mode) == (home / "runtime", "isolated")
        for key in (*env, "FOOTWORK_CUSTODY_GRANT"):
            with patch.dict(os.environ, {key: "wrong"}), pytest.raises(RecordingRefused, match="warm_scope"):
                capture.warm_scratch(state, mode)
        with pytest.raises(RecordingRefused, match="warm_scope"):
            capture.warm_scratch(state, "capture_folio")


def _peer():
    """Run the real worker with only the test's held peer. No live calls can leave this process."""
    from jevdual import native, posture

    from tests._film_warm_peer import _offline, _temporary_registry

    sys.addaudithook(_offline)
    home = Path.cwd()
    assert home == Path.home() and home.name == "take" and len(sys.argv) == 3
    state = capture.load_session(home / "session")
    assert state.browser_holder["boot"] == "simulated" and state.pid == 71
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(posture, "screen_locked", lambda: False)
        mp.setattr(native, "accessibility_status", lambda: "granted")
        mp.setattr(coordination.Coordinator, "__init__", _temporary_registry(home))
        world = rehearsal_visit(home, mp)
        mp.delenv("FOOTWORK_SECRET_SENTINEL")
        mp.delenv("TYPESAFE_API_KEY")
        _linux(mp)
        mp.setattr(guest.browser_driver, "PROFILE_DIR", home / "chrome")
        world.fault = read(home / "simulation.json")["fault"]
        world.pid, world.pin = state.pid, state.browser_target
        world.live = dict(state.browser_holder, chrome_pid=state.pid, window_id=state.window_id,
                          port=world.pin["port"], chrome_incarnation=repr(world.pin["incarnation"]),
                          launch_identity=state.browser_launch)
        app = supervisor.WARM_MODES[os.environ["FOOTWORK_X11_WARM_CAPTURE"]]
        world.page = Visit(home, app, world)
        world.page.info = lambda: {"url": state.last_url}
        world.observation = world.page.observation
        world.observation()  # Match the parent's initial observation.
        packets, commands = [], []
        accept, invoke, serve = world.page.current.accept, worker.invoke, worker.serve

        def observe(packet):
            packets.append(packet)
            return accept(packet)

        def command(name, args):
            world.events.append(name)
            commands.append((name, args))
            return invoke(name, args)

        def monitor(handle):
            def exchange(request):
                if world.sent and world.fault == "holder":
                    world.live["window_id"] += 1
                if world.sent and world.fault == "display":
                    mp.setattr(capture, "_display", lambda: (":44", "simulated", (34, 1)))
                packets.clear()
                answer = handle(request)
                assert not coordination.Coordinator().status()["requests"]
                save(home / f"simulated-{handle.count}.json", {
                    "packets": packets, "command": commands[-1], "sent": world.sent,
                })
                if world.sent and world.fault == "lost":
                    raise EOFError(SENTINEL)
                return answer

            serve(exchange)
            if world.fault == "exit":
                raise SystemExit(7)

        mp.setattr(world.page.current, "accept", observe)
        mp.setattr(worker, "invoke", command)
        mp.setattr(worker, "serve", monitor)
        worker.main()


if __name__ == "__main__":
    _peer()


@pytest.mark.parametrize("app", ["harbor", "folio"])
@pytest.mark.parametrize("variant", ["warm", "once", "paced", "flow"])
def test_each_guard_is_in_its_command_window(run, app, variant):
    from scripts.linux import portable_check_timing as timing
    from scripts.linux import portable_proof as proof

    once = variant in ("once", "flow")
    w = run(f"capture_{variant}_{app}", measure=True)
    assert w.result["arm_passed"], w.result["errors"]
    assert w.live is w.pid is None and len(w.sent) == 9
    events = rows(w.output / "export" / take_events.NAME)
    status = proof._command_stamps(w.output, w.result, events, gaps=True)["guard_checks"]
    assert status["host_intervals"] == 29
    assert status["schedule"] == ("command" if once else "outer_and_command")
    assert status["checks"] == (45 if once else 63)
    data = w.result["evidence"]
    true_schedule = data["guard_schedule"]
    data["guard_schedule"] = "outer_and_command" if once else "command"
    with pytest.raises(Refused):
        proof._command_stamps(w.output, w.result, events)
    data["guard_schedule"] = true_schedule
    # A missing post-action check cannot be hidden by retaining one per interval
    # and updating the digest of the shortened sidecar.
    path = w.output / timing.NAME
    report = read(path)
    del report["timestamps"][2]
    path.write_text(json.dumps(report))
    data["guard_stamps_sha256"] = sha(path)
    with pytest.raises(Refused):
        proof._command_stamps(w.output, w.result, events)


@pytest.mark.parametrize("fault", ["before", "cancel", "lost", "revoked"])
@pytest.mark.parametrize("mode", ["capture_once_harbor", "capture_flow_harbor"])
def test_command_guard_fences_dispatch_and_ends_without_a_replay(run, monkeypatch, fault, mode):
    if fault == "before":
        def refuse(self):
            raise RecordingRefused("other_client")
        monkeypatch.setattr(capture._Browser, "check_recorder", refuse)
    w = run(mode, fault=fault, measure=True)
    assert len(w.sent) == (0 if fault == "before" else 1)
    assert not w.result["arm_passed"] and not (w.output / "guard-stamps.json").exists()
    assert not (w.output / "export").exists()
    assert all(worker.process.poll() is not None for worker in w.workers)


def test_no_direct_command_without_a_recorder():
    browser = capture._Browser(None, {"record_mode": "capture_once_harbor"})
    browser.take_id = "active"
    for name in ("look", "preflight", "do"):
        with pytest.raises(RecordingRefused, match="recording_missing"):
            browser.command(name)


@pytest.mark.parametrize("app", ["harbor", "folio"])
@pytest.mark.parametrize("mode", ["paced", "flow"])
def test_rated_journey_retains_its_registered_schedule(run, app, mode):
    w = run(f"capture_{mode}_{app}", fault="stationary")
    assert w.result["arm_passed"], (w.result["errors"], w.boundaries, w.result["calls"][-2:])
    evidence = w.result["evidence"]
    assert evidence["guard_schedule"] == ("command" if mode == "flow" else "outer_and_command")
    assert evidence["observer"]["completed"] > 0
    assert w.sent[-1] == ("click", "Save") and len(w.sent) == 9
    assert len(read(w.output / warm.STAMPS)["commands"]) == 37
    profile = read(w.root / "session" / "session.json")["filmed"]
    assert profile["profile"] == "efficient" and profile["capture_fps"] == 30 and profile["dwell_s"] == 0.1
