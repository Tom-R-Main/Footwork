"""Full synthetic worker routes. Browser, battery, recorder and host are all in-memory peers."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
from unittest.mock import patch

import pytest
from jevdual import performance, take_events

from evals.film_take import __main__ as main
from evals.film_take import _warm_worker as worker
from evals.film_take import warm_commands as warm
from tests.test_film_journey import Visit, rehearsal_visit
from tests.test_film_take import SENTINEL, read, rehearsal_world


@pytest.fixture
def rehearsal(tmp_path, monkeypatch):
    def create(*, journey=True, app="harbor", profile="natural", scenario="panel_filter", fault=None):
        world = (rehearsal_visit if journey else rehearsal_world)(tmp_path, monkeypatch)
        world.fault = fault
        world.requests = []
        world.workers = []
        world.one_shots = []
        world.args_for_take = [*world.args(scenario, app, profile), "--warm-commands"]
        if journey:
            world.args_for_take.append("--journey")

            @contextlib.contextmanager
            def serving(scenario, *, app, journey):
                assert scenario == "panel_filter" and journey
                world.page = Visit(world.tmp_path, app, world)
                world.observation = world.page.observation
                yield world.page

            monkeypatch.setattr(main, "serving", serving)

        class LocalPipe:
            """Only the byte transport is replaced. Run the actual worker admission and CLI."""
            def __init__(self, env):
                world.workers.append(self)
                self.env = env
                self.handle = worker.Worker()
                self.process = self
                self.finished = False

            def exchange(self, request):
                assert not self.finished
                world.requests.append(request)
                with patch.dict(os.environ, self.env, clear=True):
                    return self.handle(request)

            def close(self):
                self.finished = True

            def poll(self):
                return 0 if self.finished else None

        from evals.film_take import host

        original, cold = worker.invoke, host._invoke

        def invoke(name, args):
            assert args[-2:] == ["--session", str(world.root / "session")]
            assert not {"FOOTWORK_SESSION", "TYPESAFE_API_KEY", "FOOTWORK_SECRET_SENTINEL"} & os.environ.keys()
            world.events.append(name if name != "do" else "do " + args[0])
            if name == "do":
                world.inputs.append(args)
            code, reply = original(name, args)
            world.replies.append(reply)
            return code, reply

        def one_shot(env, name, args):
            world.one_shots.append("take " + args[0] if name == "take" else name)
            return cold(env, name, args)

        monkeypatch.setattr(host, "_invoke", one_shot)
        monkeypatch.setattr(worker, "invoke", invoke)
        monkeypatch.setattr(warm, "CommandPipe", LocalPipe)
        world.pipe = LocalPipe
        return world

    return create


@pytest.mark.parametrize("app", ["harbor", "folio"])
@pytest.mark.parametrize("profile", [name for name in performance.PROFILE_NAMES if name != "legacy"])
@pytest.mark.parametrize("fault", [None, "already-focused"])
def test_warm_journey(rehearsal, app, profile, fault, capsys):
    w = rehearsal(app=app, profile=profile, fault=fault)
    assert main.main(w.args_for_take) == 0
    out = capsys.readouterr()
    report = json.loads(out.out)
    expected = 9 if not fault else 7
    assert report["fixture_verified"] and report["recording_finalized"] and report["exported"]
    assert len(w.inputs) == len(w.sent) == len(report["journey_steps"]) == expected
    assert [a[2] for a in w.inputs if a[0] == "type"] == ["Atlas", "Lima"]
    assert w.inputs[-1][2:4] == ["--hold-ms", "500"]
    assert w.inputs[1][2:4] == ["down", "400"]
    assert w.one_shots == ["start", "take begin", "take end", "done"]
    assert len(w.workers) == 1 and w.workers[0].finished
    assert all(report["cleanup"].values()) and w.live is w.pid is None
    assert len({r["binding"] for r in w.requests}) == 1
    assert all(set(r) == {"session", "binding", "route", "take", "digest"} for r in w.requests)
    assert len({r["take"] for r in w.requests}) == 2
    assert not out.err and SENTINEL not in out.out and "127.0.0.1" not in out.out
    assert (w.root / "export" / "take-binding.json").exists()
    assert read(w.root / "after.json")["verified"]
    stamps = w.root / warm.STAMPS
    assert not stamps.stat().st_mode & 0o077
    assert report["warm_commands"] == {"started": True, "reaped": True,
                                      "stamps_sha256": hashlib.sha256(stamps.read_bytes()).hexdigest()}
    assert warm.verify_stamps(w.root) == report["warm_commands"]["stamps_sha256"]
    assert not any(token in stamps.read_text() for token in (SENTINEL, "127.0.0.1", "Atlas", "Lima"))
    rows = read(stamps)["commands"]
    assert sum(r["command"] == "preflight" and r["exit_code"] == 4 for r in rows) == expected - 7
    assert len(rows) == len(w.requests) + 4
    ledger = (w.root / "session" / take_events.NAME).read_text().splitlines()
    actions = [json.loads(line) for line in ledger if json.loads(line)["what"] == "action_start"]
    assert [row["action_id"] for row in rows if row["command"] == "do"] == [a["action_id"] for a in actions]


@pytest.mark.parametrize("scenario", ["visible_filter", "panel_filter"])
def test_warm_single_filter(rehearsal, scenario):
    w = rehearsal(journey=False, scenario=scenario)
    assert main.main(w.args_for_take) == 0
    assert len(w.inputs) == (2 if scenario == "panel_filter" else 1)
    assert w.one_shots == ["start", "take begin", "take end", "done"]
    assert warm.verify_stamps(w.root) == read(w.root / "report.json")["warm_commands"]["stamps_sha256"]


def _failed(w, sent, *, opened=True):
    assert main.main(w.args_for_take) == 1
    report = read(w.root / "report.json")
    assert "error" in report and report["returned"] and not report["exported"]
    assert report["warm_commands"] == {"started": True, "reaped": True}
    assert all(report["cleanup"].values()) and w.live is w.pid is None and not w.scratch.exists()
    assert len(w.inputs) == len(w.sent) == sent and len(w.workers) == 1 and w.workers[0].finished
    assert w.one_shots == (["start", "take begin", "take end"] if opened else ["start"])
    assert (w.root / "failure.json").exists() and not (w.root / "export").exists()
    assert not (w.root / warm.STAMPS).exists()
    if opened:
        rows = (w.root / "session" / take_events.NAME).read_text().splitlines()
        assert json.loads(rows[0])["what"] == "take_start" and json.loads(rows[-1])["what"] == "take_end"
        assert len({json.loads(row)["take"] for row in rows}) == 1
    return report


@pytest.mark.parametrize(("fault", "sent"), [
    ("lost-begin", 0), ("missing-click-approach", 1), ("missing-scroll-approach", 2), ("no-wheel", 2),
    ("sticky", 2), ("wrong-distance", 2), ("double", 3), ("prefilled", 4), ("duplicate-field", 4),
    ("covered", 4), ("focus-drift", 5), ("inexact", 6), ("second-edit", 6), ("missing-type-approach", 6),
    ("double-save", 9), ("wrong-save", 9), ("interrupted", 1), ("replaced-field", 5), ("lost-id", 5),
])
def test_independent_evidence_still_required(rehearsal, fault, sent):
    _failed(rehearsal(fault=fault), sent)


@pytest.mark.parametrize("fault", [
    "lost", "bad-shape", "wrong-exit", "false-zero", "wrong-type", "missing-error", "unexpected-field",
    "false-completion", "clock", "clock-reversed", "fake-receipt", "unconfirmed",
])
def test_no_fallback_after_input_or_malformed_reply(rehearsal, monkeypatch, capsys, fault):
    w = rehearsal()
    exchange = w.pipe.exchange

    def damage(pipe, request):
        answer = exchange(pipe, request)
        if len(w.sent) == 1:
            reply = answer["reply"]
            if fault == "lost":
                raise BrokenPipeError(SENTINEL)
            if fault == "bad-shape":
                return [SENTINEL]
            if fault == "wrong-exit":
                answer["code"] = 1
            if fault == "false-zero":
                reply["exit_code"] = False
            if fault == "wrong-type":
                reply["data"] = []
            if fault == "missing-error":
                del reply["error"]
            if fault == "unexpected-field":
                reply["unrelated"] = SENTINEL
            if fault == "false-completion":
                reply["command_completed"] = False
            if fault == "clock":
                answer["started_ns"] = 1
            if fault == "clock-reversed":
                answer["ended_ns"] = answer["started_ns"] - 1
            if fault == "fake-receipt":
                reply["data"]["receipt"]["action_id"] = "unrelated"
            if fault == "unconfirmed":
                reply["data"]["receipt"]["dispatched"] = None
        return answer

    monkeypatch.setattr(w.pipe, "exchange", damage)
    _failed(w, 1)
    assert SENTINEL not in capsys.readouterr().out


@pytest.mark.parametrize("fault", ["missing", "false-code", "wrong-issue", "no-recheck", "wrong-reasons"])
def test_lost_or_inconsistent_probe_cannot_trigger_focus(rehearsal, monkeypatch, fault):
    w = rehearsal()
    exchange = w.pipe.exchange

    def damage(pipe, request):
        answer = exchange(pipe, request)
        if answer["code"] == 4:
            reply = answer["reply"]
            if fault == "missing":
                raise EOFError
            if fault == "false-code":
                answer["code"] = reply["exit_code"] = 2
            if fault == "wrong-issue":
                reply["error"]["code"] = "ownership_revoked"
            if fault == "no-recheck":
                reply["data"]["recheck_at_dispatch"] = False
            if fault == "wrong-reasons":
                reply["data"]["steps"][0]["reasons"]["film"] = "scene_changed"
        return answer

    monkeypatch.setattr(w.pipe, "exchange", damage)
    _failed(w, 4)
    assert not any(op == "type" for op, _ in w.sent)


@pytest.mark.parametrize(("fault", "sent"), [
    ("look-option", 0), ("other-plan", 0), ("duplicate-session", 0), ("new-command", 0),
    ("new-op", 0), ("stale", 0), ("target", 0), ("judge", 0), ("timeout", 0), ("condition", 0),
    ("scroll", 1), ("text", 5), ("ready", 5), ("hold", 8), ("preflight-changed", 0),
])
def test_registered_commands_are_exact(rehearsal, monkeypatch, fault, sent):
    from evals.film_take import host

    w = rehearsal()
    original = host.Browser.command

    def substitute(browser, name, *args):
        args = list(args)
        if name == "look" and fault == "look-option":
            args += ["--until", "Orders"]
        if name == "preflight" and fault == "other-plan":
            args[1] = str(w.root / "other.json")
        if name == "do":
            if fault == "duplicate-session":
                args += ["--session", str(browser.session)]
            if fault == "new-command":
                name = "park"
            if fault == "new-op":
                args[0] = "hover"
            if fault == "stale":
                args[args.index("--snapshot-id") + 1] = "--help"
            if fault == "target":
                args[1] = "2"
            if fault == "judge":
                args.remove("--no-judge")
            if fault == "timeout":
                args[-1] = "6"
            if fault == "condition":
                args[args.index("--condition") + 1] = "appeared"
            if fault == "scroll" and args[0] == "scroll":
                args[3] = "401"
            if fault == "text" and args[0] == "type":
                args[2] = "{SECRET}"
            if fault == "ready" and args[0] == "type":
                del args[3:5]
            if fault == "hold" and "--hold-ms" in args:
                args[args.index("--hold-ms") + 1] = "0"
            if fault == "preflight-changed":
                (w.root / "shot-1.json").write_text('{"steps":[]}')
        return original(browser, name, *args)

    monkeypatch.setattr(host.Browser, "command", substitute)
    _failed(w, sent, opened=fault not in {"look-option", "other-plan"})


@pytest.mark.parametrize("fault", ["session", "route", "binding", "take", "private", "secret", "profile",
                                  "token", "pending", "status", "modified-plan", "link-plan", "extra-grant"])
def test_each_request_reloads_pins_and_plan(rehearsal, monkeypatch, fault):
    from jevdual.session import SessionState

    w = rehearsal()
    exchange = w.pipe.exchange

    def damage(pipe, request):
        if len(w.requests) != 1:
            return exchange(pipe, request)
        if fault in ("session", "route", "binding", "take"):
            request[fault] = "other"
        if fault == "extra-grant":
            request["grant"] = SENTINEL
        if fault == "modified-plan":
            (w.root / "shot-1.json").write_text('{"schema":"shot/1","film":false,"steps":[]}')
        if fault == "link-plan":
            (w.root / "shot-1.json").rename(w.root / "other.json")
            (w.root / "shot-1.json").symlink_to("other.json")
        path = w.root / "session"
        state = SessionState.load(path)
        if fault == "private":
            state.browser_target["private_grant"] = SENTINEL
        if fault == "secret":
            state.secret_names = ["SECRET"]
        if fault == "profile":
            state.filmed["profile"] = "legacy"
        if fault == "token":
            state.coordination_token = "other"
        if fault == "pending":
            state.pending = {"dispatched": None}
        if fault == "status":
            state.status = "done"
        state.save()
        return exchange(pipe, request)

    monkeypatch.setattr(w.pipe, "exchange", damage)
    _failed(w, 0, opened=False)
    assert "preflight" not in w.events


def test_defer_interrupt_while_active_then_only_attempt_end(rehearsal, monkeypatch):
    from evals.film_take import Refused

    w = rehearsal()

    def check():
        if w.sent:
            raise Refused("interrupted")

    monkeypatch.setattr(main, "_interrupts", lambda: contextlib.nullcontext(check))
    assert _failed(w, 1)["error"] == "interrupted"


def test_holder_loss_inside_cli_bind_cannot_open_a_new_driver(rehearsal, monkeypatch):
    from jevdual import browser_target, effectors

    w = rehearsal()
    resolve = browser_target.resolve
    fallback = []
    reject = worker._no_driver

    def deny(*args, **kwargs):
        fallback.append(True)
        return reject(*args, **kwargs)

    # Install the same child-only guard in this synthetic interpreter.
    monkeypatch.setattr(effectors, "browser_effector", lambda *a, **k: pytest.fail("direct browser driver"))
    monkeypatch.setattr(effectors, "desktop_effector", lambda *a, **k: pytest.fail("direct native driver"))
    monkeypatch.setattr(worker, "_no_driver", deny)
    monkeypatch.setattr(worker, "serve", lambda _: None)
    worker.main()

    async def vanish(*args, **kwargs):
        result = await resolve(*args, **kwargs)
        if w.events[-1] == "do click":
            (w.scratch / f"fw-bh-{os.getuid()}" / "holder" / "holder.json").unlink()
            w.live = None
        return result

    monkeypatch.setattr(browser_target, "resolve", vanish)
    assert main.main(w.args_for_take) == 1
    assert not w.sent and len(w.inputs) == 1 and fallback == [True]
    assert w.one_shots == ["start", "take begin", "take end"]
    assert read(w.root / "session" / "session.json")["take"]["end_ns"]
    assert not (w.root / "export").exists()


@pytest.mark.parametrize("option", ["legacy", "probe", "abbreviated"])
def test_warm_flag_requires_full_named_profile_take(rehearsal, capsys, option):
    w = rehearsal(journey=False, scenario="visible_filter")
    args = w.args_for_take
    if option == "legacy":
        args[args.index("--profile") + 1] = "legacy"
    if option == "probe":
        del args[args.index("--helper"):args.index("--helper") + 2]
        args.append("--preflight-only")
    if option == "abbreviated":
        args[-1] = "--warm-command"
    with pytest.raises(SystemExit):
        main.main(args)
    assert not w.events and not w.requests and not w.workers and not w.root.exists()
    assert "invalid arguments" in capsys.readouterr().err


def test_opt_out_never_launches_worker_or_writes_stamps(rehearsal):
    w = rehearsal(journey=False, scenario="visible_filter")
    assert main.main(w.args()) == 0
    assert not w.workers and not (w.root / warm.STAMPS).exists()
    assert "warm_commands" not in read(w.root / "report.json")
    assert w.one_shots == ["start", "look", "preflight", "take begin", "do", "look", "take end", "done"]


def test_independent_stamp_checks_even_with_recomputed_file_digest(rehearsal):
    import copy

    from evals.film_take import Refused

    w = rehearsal()
    assert main.main(w.args_for_take) == 0
    stamp_path, report_path = w.root / warm.STAMPS, w.root / "report.json"
    original, report = read(stamp_path), read(report_path)
    report["warm_commands"]["stamps_sha256"] = "0" * 64
    report_path.write_text(json.dumps(report))
    with pytest.raises(Refused, match="warm_stamps_invalid"):
        warm.verify_stamps(w.root)
    for damage in ("ledger", "clock", "extra", "ordering", "overlap", "outside", "foreign", "missing",
                   "wrong-code", "wrong-route", "extra-action", "extra-field", "early-end"):
        stamps = copy.deepcopy(original)
        commands = stamps["commands"]
        first = next(c for c in commands if c["command"] == "do")
        if damage == "ledger":
            stamps["ledger_sha256"] = "0" * 64
        if damage == "clock":
            stamps["clock"] = "wall-clock"
        if damage == "extra":
            commands.append(commands[-1])
        if damage == "ordering":
            commands[1], commands[2] = commands[2], commands[1]
        if damage == "overlap":
            commands[1]["request_ns"] = commands[0]["return_ns"] - 1
        if damage == "outside":
            first["ended_ns"] = first["started_ns"]
        if damage == "foreign":
            first["action_id"] = SENTINEL
        if damage == "missing":
            commands.remove(first)
        if damage == "wrong-code":
            next(c for c in commands if c["exit_code"] == 4)["exit_code"] = 0
        if damage == "wrong-route":
            stamps["route"] = "visible_filter"
        if damage == "extra-action":
            commands.insert(2, first)
        if damage == "extra-field":
            first["extra"] = SENTINEL
        if damage == "early-end":
            commands[-2]["return_ns"] = commands[-2]["request_ns"]
        stamp_path.write_text(json.dumps(stamps))
        report["warm_commands"]["stamps_sha256"] = hashlib.sha256(stamp_path.read_bytes()).hexdigest()
        report_path.write_text(json.dumps(report))
        with pytest.raises(Refused, match="warm_stamps_invalid"):
            warm.verify_stamps(w.root)

    stamp_path.write_text(json.dumps(original))
    report["warm_commands"]["stamps_sha256"] = hashlib.sha256(stamp_path.read_bytes()).hexdigest()
    report_path.write_text(json.dumps(report))
    assert warm.verify_stamps(w.root)
    probe = w.root / "preflight-5-focus-check.json"
    wrong = read(probe)
    wrong["first_blocker"]["code"] = "holder_lost"
    probe.write_text(json.dumps(wrong))
    with pytest.raises(Refused, match="warm_stamps_invalid"):
        warm.verify_stamps(w.root)


def test_failed_worker_shutdown_blocks_export_and_preserves_other_cleanup(rehearsal, monkeypatch):
    from evals.film_take import Refused

    w = rehearsal()

    def close(pipe):
        pipe.finished = True
        raise Refused("warm_shutdown_failed")

    monkeypatch.setattr(w.pipe, "close", close)
    assert main.main(w.args_for_take) == 1
    report = read(w.root / "report.json")
    assert report["error"] == "warm_shutdown_failed" and all(report["cleanup"].values())
    assert report["warm_commands"]["reaped"] and report["returned"] and not report["exported"]
    assert w.one_shots == ["start", "take begin", "take end", "done"]
    assert not (w.root / "export").exists() and w.pid is w.live is None


@pytest.mark.parametrize("fault", ["declined", "start", "lost-start"])
def test_only_a_confirmed_start_can_launch_a_worker(rehearsal, fault):
    w = rehearsal(fault=fault)
    assert main.main(w.args_for_take) == 1
    report = read(w.root / "report.json")
    assert not report["exported"] and not w.requests and not w.workers
    if fault != "declined":
        assert all(report["cleanup"].values()) and report["returned"] and w.pid is w.live is None
        assert report["warm_commands"] == {"started": False, "reaped": False}


def test_launch_refusal_never_downgrades_to_a_cold_action(rehearsal, monkeypatch, capsys):
    w = rehearsal()
    monkeypatch.setattr(warm, "CommandPipe", lambda _: (_ for _ in ()).throw(OSError(SENTINEL)))
    assert main.main(w.args_for_take) == 1
    assert w.one_shots == ["start"] and not w.inputs and w.pid is w.live is None
    assert SENTINEL not in capsys.readouterr().out


def test_exclusive_reservation_is_rechecked_after_a_success(rehearsal, monkeypatch):
    from jevdual import coordination, session

    w = rehearsal()
    exchange = w.pipe.exchange

    def revoke(pipe, request):
        result = exchange(pipe, request)
        if w.sent:
            token = session.SessionState.load(w.root / "session").coordination_token
            coordination.Coordinator().revoke(token)
        return result

    monkeypatch.setattr(w.pipe, "exchange", revoke)
    assert main.main(w.args_for_take) == 1
    assert len(w.sent) == 1 and not (w.root / "export").exists() and w.pid is w.live is None
    assert w.one_shots == ["start", "take begin", "take end"]
    assert not coordination.Coordinator().status()["requests"]


@pytest.mark.parametrize("fault", [None, "lost", "between"])
def test_host_and_real_worker_share_only_registered_evidence(rehearsal, monkeypatch, fault):
    """Exercise actual pipes, CLI and SQLite claims. Relay only the simulated page observer packets."""
    from evals.film_take import _command_pipe as transport

    w = rehearsal()
    home = w.tmp_path / "simulated-worker"
    home.mkdir(mode=0o700)
    if fault == "lost":
        (home / "lose-reply").touch()
    launch = transport.subprocess.Popen
    evidence = []

    def spawn(args, **kwargs):
        assert args[4] == "evals.film_take._warm_worker"
        args[4] = "tests._film_warm_peer"
        kwargs["cwd"] = home
        kwargs["env"]["HOME"] = str(home)
        return launch(args, **kwargs)

    class Child(transport.CommandPipe):
        def __init__(self, env):
            super().__init__(env)
            w.workers.append(self)

        def exchange(self, request):
            try:
                result = super().exchange(request)
            finally:
                path = home / f"command-{len(evidence) + 1}.json"
                if path.exists():
                    sample = read(path)
                    evidence.append(sample)
                    for packet in sample["packets"]:
                        w.page.current.accept(packet)
            if fault == "between" and evidence[-1]["inputs"]:
                self.process.kill()
                self.process.wait(timeout=5)
            return result

    monkeypatch.setattr(transport.subprocess, "Popen", spawn)
    monkeypatch.setattr(warm, "CommandPipe", Child)
    code = main.main(w.args_for_take)
    assert len(w.workers) == 1 and w.workers[0].process.poll() is not None
    assert len({e["claim_sha256"] for e in evidence}) == len(evidence)
    report = read(w.root / "report.json")
    assert report["warm_commands"]["reaped"] and report["returned"] and all(report["cleanup"].values())
    assert read(w.root / "session" / "session.json")["take"]["end_ns"]
    if fault:
        assert code == 1 and [e["inputs"] for e in evidence] == [0, 0, 1]
        assert not (w.root / "export").exists() and not report["exported"]
        assert w.one_shots == ["start", "take begin", "take end"]
    else:
        assert code == 0 and evidence[-1]["inputs"] == 9 and report["fixture_verified"] and report["exported"]
        assert len(evidence) == len(read(w.root / warm.STAMPS)["commands"]) - 4
        assert warm.verify_stamps(w.root)
        assert w.one_shots == ["start", "take begin", "take end", "done"]


@pytest.mark.parametrize("fault", ["stamp", "preflight", "preflight-bytes", "missing", "link"])
def test_late_evidence_change_before_export_blocks_host_success(rehearsal, monkeypatch, fault):
    from evals.film_take import Refused

    w = rehearsal(journey=False, scenario="visible_filter")
    original = main.notice

    def notice(script, mode):
        original(script, mode)
        if mode != "done":
            return
        assert w.workers[0].finished and w.pid is w.live is None
        stamp = w.root / warm.STAMPS
        if fault == "stamp":
            contents = read(stamp)
            # Even a plausible interval with intact joins must match the first saved bytes.
            contents["commands"][0]["request_ns"] -= 1
            stamp.write_text(json.dumps(contents))
        if fault == "missing":
            stamp.unlink()
        if fault == "link":
            original_stamp = stamp.rename(w.root / "other.json")
            stamp.symlink_to(original_stamp)
        if fault in ("preflight", "preflight-bytes"):
            preflight = w.root / "preflight-1.json"
            result = read(preflight)
            if fault == "preflight":
                result["ready"] = False
            preflight.write_text(json.dumps(result))

    monkeypatch.setattr(main, "notice", notice)
    result = main.main(w.args_for_take)
    with pytest.raises(Refused, match="warm_stamps_invalid"):
        warm.verify_stamps(w.root)
    assert result == 1 and not (w.root / "export").exists()
    assert (w.root / "capture" / "take.mp4").exists() and len(w.inputs) == 1
    assert w.one_shots == ["start", "take begin", "take end", "done"]
    report = read(w.root / "report.json")
    assert report["returned"] and report["recording_finalized"] and not report["exported"]


@pytest.mark.parametrize("fail_at", [None, "preflight", 1, 2])
def test_existing_mark_checks_and_operator_files_are_preserved(rehearsal, monkeypatch, fail_at):
    from jevdual.session import SessionState

    from evals.film_recorder import RecordingRefused, mark
    from tests.test_film_operator_take import original_files, tool

    w = rehearsal(app="folio", fault="no-backend")
    w.args_for_take.extend(["--starting-mark", *tool(w)])
    checks = []
    placed = (800.0, 600.0) if fail_at == "preflight" else (500.0, 400.0)

    def start(session, url, cancelled):
        assert url == w.page.info()["url"] and w.workers and not w.requests
        state = SessionState.load(session)
        state.filmed["last_pointer"] = placed
        state.save()
        w.page.send("sample")
        return placed

    def verify(session, point):
        assert point == placed and "preflight" in w.events and "take begin" not in w.events
        checks.append((w.root / "capture").exists())
        if len(checks) == fail_at:
            raise RecordingRefused("setup_displaced")

    monkeypatch.setattr(mark, "starting_mark", start)
    monkeypatch.setattr(mark, "verify_mark", verify)
    if fail_at == "preflight":
        assert _failed(w, 0, opened=False)["error"] == "preflight_refused"
        assert read(w.root / "preflight-1.json")["first_blocker"]["code"] == "pointer_moved_idle"
        assert not checks
        return
    if fail_at:
        assert _failed(w, 0, opened=False)["error"] == "setup_displaced"
    else:
        assert main.main(w.args_for_take) == 0
        assert warm.verify_stamps(w.root)
        assert read(w.root / "report.json")["form_backend_identity"] == "unestablished"
        original_files(w)
    assert checks == ([False] if fail_at == 1 else [False, True])
