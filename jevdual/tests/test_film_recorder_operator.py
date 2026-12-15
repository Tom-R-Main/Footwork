"""Offline only. A synthetic capture-mcp process stands in for DemoGeek's recorder.

No desktop, browser, helper, microphone, network or live MCP is started. The Guard runs with the
existing film_recorder world doubles.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import threading
import time

import pytest

from evals.film_recorder import RecordingRefused, scope
from evals.film_recorder.operator import MARKER, MONITORING, operator_records_ok, record_operator
from tests.test_film_recorder import world  # noqa: F401 - fixture

_POPEN = subprocess.Popen

PEER = r'''
import json, os, sys, time
from pathlib import Path

here = Path(__file__).resolve().parent
config = json.loads((here / "peer.json").read_text())
log = open(here / "peer.log", "a")
args = sys.argv[1:]
root = Path(args[args.index("--job-dir") + 1])
log.write(json.dumps({"argv": args, "env": sorted(os.environ), "cwd": os.getcwd()}) + "\n")
log.flush()
MON = {"kind": "monitoring_unavailable", "code": "helper_protocol_gap"}
take = None
status_calls = 0


def send(ident, result=None, error=None):
    message = {"jsonrpc": "2.0", "id": ident}
    if error:
        message["error"] = error
    else:
        message["result"] = result
    line = config.get("raw", {}).get(str(ident))
    data = line.encode() if line else json.dumps(message).encode() + b"\n"
    sys.stdout.buffer.write(data)
    sys.stdout.buffer.flush()


def tool(payload, error=False):
    return {"content": [{"type": "text", "text": json.dumps(payload)}], "structuredContent": payload,
            "isError": error}


def finalize(cause):
    op, mp4 = take["op"], take["path"]
    meta = os.stat(mp4)
    plan = {"canvas": {"width": 1920, "height": 1080}, "cursor": True, "fps": {"num": 30, "den": 1},
            "scale": 0.6, "refresh_hz": 60.0}
    observed = {**plan, "audio_source": "silent", "encoder": "h264", "profile": "high"}
    capture = {
        "version": 1, "target": {"bundle_id": "com.google.Chrome", "window_id": take["window"]},
        "stop_reason": "requested", "capture_stop_host_ticks": 40, "path": mp4,
        "launch_mode": {"mode": "development", "parent_app_path": "local"},
        "start_wall_unix_ns": 1, "stop_wall_unix_ns": 2, "prepared": plan,
        "frame_counts": {"written": 3, "repeated": 1, "lost": 0, "superseded": 0},
        **{k: {"value": v, "source": "effective"} for k, v in observed.items()},
        "start_host_ticks": 10, "stop_host_ticks": 35, "requested_path": op + ".mp4",
        "media_identity": {"dev": meta.st_dev, "ino": meta.st_ino, "recorded_at": "start"}, "marks": [],
    }
    capture.update(config.get("capture", {}))
    frames = {"version": 1, "timescale": 30, "timebase": {"num": 125, "den": 3},
              "clock_pairs": [{"host_ticks": 10, "wall_unix_ns": 1}],
              "rows": [{"index": i, "pts": i, "display_host_ticks": t} for i, t in enumerate((9, 20, 20))]}
    (root / (op + ".frames.json")).write_text(json.dumps(frames))
    (root / (op + ".capture.json")).write_text(json.dumps(capture))
    record = {"version": 1, "operationId": op, "outputPath": mp4, "chapters": [], "marks": [], "events": [],
              "warnings": [MON], "durationSeconds": 0.5, "stopped": True, "state": "stopped",
              "stopOutcome": "confirmed", "incomplete": [], "stopCause": cause, "helperConfirmed": True,
              "helperStopReason": "requested", "finalizedBy": "server", "startHostTicks": 10,
              "clockEvidence": "helper_start_host_ticks", "finalizeError": None, "helperPid": 4242,
              "startTimings": {}, "sourceReceipts": []}
    record.update(config.get("take", {}))
    journal = root / (op + ".take.json")
    journal.write_text(json.dumps(record))
    os.chmod(journal, 0o600)
    for name in config.get("extra", []):
        (root / name).write_text("x")
    take["done"] = True
    return record


for raw in sys.stdin.buffer:
    request = json.loads(raw)
    log.write(json.dumps({"request": request}) + "\n")
    log.flush()
    ident, method = request.get("id"), request.get("method")
    if ident is None:
        continue
    params = request.get("params", {})
    name = params.get("name") if method == "tools/call" else method
    if name in config.get("hang", []):
        continue
    if method == "initialize":
        send(ident, config.get("hello", {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}},
                                          "serverInfo": {"name": "demogeek-capture", "version": "0"}}))
    elif method == "tools/list":
        send(ident, {"tools": [{"name": n} for n in config.get("tools", [
            "obs-capture-window", "obs-take-start", "obs-take-status", "obs-take-mark", "obs-take-stop"])]})
    elif name == "obs-capture-window":
        args = params["arguments"]
        window = int(args["window"]) + config.get("window_shift", 0)
        payload = {"selected": {"itemValue": window}} if args["apply"] is False else {"inputSettings": {"window": window}}
        send(ident, tool(payload))
    elif name == "obs-take-start":
        if "refuse_start" in config:
            send(ident, tool({"code": config["refuse_start"], "message": "secret /Users/private title"}, True))
            continue
        op = "take-%d-%d-1" % (os.getpid(), time.monotonic_ns())
        mp4 = str(root / (op + ".mp4"))
        with open(mp4, "wb") as video:
            video.write(b"\x00\x00\x00\x18ftypisom" + b"\x00" * config.get("pad", 0))
        take = {"op": op, "path": mp4, "window": 42, "done": False}
        snapshot = root / (op + ".take.json")
        snapshot.write_text(json.dumps({"operationId": op, "stopped": False, "state": "recording"}))
        os.chmod(snapshot, 0o600)
        send(ident, tool({"operationId": op}))
    elif name == "obs-take-status":
        status_calls += 1
        payload = {"state": "recording", "take": {"running": True, "durationSeconds": 0.1 * status_calls,
                                                   "warnings": [MON], "stills": [], "blanks": []}}
        lost = config.get("lose_after")
        if lost is not None and status_calls > lost:
            payload = {"code": "not_prepared", "message": "No take is running."}
            send(ident, tool(payload, True))
            continue
        send(ident, tool(payload))
    elif name == "obs-take-stop":
        record = finalize("requested")
        result = {"operationId": take["op"], "stopConfirmed": True, "take": {"durationSeconds": 0.5,
                  "warnings": [MON]}, "stopped": True, "state": "stopped", "outputPath": take["path"],
                  "warnings": [MON], "stopCause": record["stopCause"], "stopOutcome": "confirmed",
                  "sourceReceipts": []}
        result.update(config.get("stop", {}))
        send(ident, tool(result))
    else:
        send(ident, error={"code": -32601, "message": "Method not found."})

log.write(json.dumps({"eof": True}) + "\n")
log.flush()
if take and not take["done"]:
    finalize("client_eof")
if config.get("ignore_eof"):
    time.sleep(60)
sys.exit(config.get("exit", 0))
'''


@pytest.fixture
def peer(world, tmp_path, monkeypatch):  # noqa: F811 - pytest fixture injection
    monkeypatch.setattr(subprocess, "Popen", _POPEN)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(mode=0o700)
    mcp = bin_dir / "capture-mcp"
    mcp.write_text(f"#!{sys.executable} -I\n{PEER}")
    mcp.chmod(0o700)
    helper = bin_dir / "capture-helper"
    helper.write_text("#!/bin/sh\nexit 97\n")
    helper.chmod(0o700)
    world.mcp, world.helper, world.bin = mcp, helper, bin_dir
    world.options = {**world.options, "helper": helper, "mcp": mcp}
    world.configure = lambda **config: (bin_dir / "peer.json").write_text(json.dumps(config))
    world.configure()

    def log():
        path = bin_dir / "peer.log"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    world.log = log
    return world


def _snapshot(root):
    return {p.name: p.read_bytes() for p in root.iterdir()} if root.exists() else {}


def _tools(log):
    return [e["request"]["params"].get("name") for e in log if "request" in e
            and e["request"].get("method") == "tools/call"]


def test_clean_take_yields_original_operator_records(peer):
    with record_operator(**peer.options) as recording:
        for _ in range(3):
            recording.check()
            time.sleep(0.2)
    root = peer.output
    op = recording.operation_id
    names = {f"{op}.mp4", f"{op}.capture.json", f"{op}.frames.json", f"{op}.take.json", MARKER}
    assert {p.name for p in root.iterdir()} == names
    assert recording.files == {"video": root / f"{op}.mp4", "capture": root / f"{op}.capture.json",
                               "frames": root / f"{op}.frames.json", "take": root / f"{op}.take.json"}
    marker = json.loads(recording.marker.read_text())
    for role, path in recording.files.items():
        assert marker["files"][role]["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    digests = {e["name"]: e["sha256"] for e in marker["recorder"]}
    assert digests == {
        "capture-mcp": hashlib.sha256(peer.mcp.read_bytes()).hexdigest(),
        "capture-helper": hashlib.sha256(peer.helper.read_bytes()).hexdigest(),
    }
    assert marker["screen_to_canvas"] == {"scale": 1.2, "offset_px": [120.0, -60.0]}
    capture = json.loads(recording.files["capture"].read_text())
    frames = json.loads(recording.files["frames"].read_text())
    take = json.loads(recording.files["take"].read_text())
    target = {"bundle_id": "com.google.Chrome", "window_id": 42}
    assert operator_records_ok(target, op, capture, frames, take)
    assert oct(root.stat().st_mode & 0o777) == "0o700"
    log = peer.log()
    launch = log[0]
    assert launch["argv"] == ["--job-dir", str(root), "--helper", str(peer.helper.resolve()),
                              "--launch-mode", "development"]
    assert set(launch["env"]) <= {"HOME", "TMPDIR", "LANG", "USER", "__CF_USER_TEXT_ENCODING", "LC_CTYPE"}
    called = _tools(log)
    assert called[:3] == ["obs-capture-window", "obs-capture-window", "obs-take-start"]
    assert called[-1] == "obs-take-stop" and "obs-take-mark" not in called
    windows = [e["request"]["params"]["arguments"] for e in log if "request" in e
               and e["request"].get("params", {}).get("name") == "obs-capture-window"]
    assert [w["window"] for w in windows] == ["42", "42"] and [w["apply"] for w in windows] == [False, True]
    assert log[-1] == {"eof": True}


def test_registration_twin_matches_demogeek_rules():
    op = "take-1-2-3"
    capture = {"finalize_error": None, "capture_stop_host_ticks": 5, "stop_reason": "requested",
               "target": {"bundle_id": "b", "window_id": 1}, "frame_counts": {"written": 2},
               "path": f"/x/{op}.mp4", **{k: {"source": "media"} for k in ("scale", "encoder", "profile",
                                                                          "audio_source")}}
    frames = {"timescale": 30, "timebase": {"den": 1}, "rows": [{"pts": 0}, {"pts": 1}]}
    take = {"operationId": op, "outputPath": capture["path"], "state": "stopped", "stopped": True,
            "stopOutcome": "confirmed", "stopCause": "requested", "helperConfirmed": True,
            "helperStopReason": "requested", "finalizeError": None, "incomplete": []}
    assert operator_records_ok(capture["target"], op, capture, frames, take)
    for change in ({"stopCause": "client_eof"}, {"incomplete": ["helper_exit"]}, {"stopOutcome": "helper_exited"},
                   {"helperConfirmed": False}, {"outputPath": "/x/other.mp4"}):
        assert not operator_records_ok(capture["target"], op, capture, frames, {**take, **change})
    assert not operator_records_ok(capture["target"], op, {**capture, "path": "/x/a.mp4"}, frames, take)
    assert not operator_records_ok(capture["target"], op, capture, {**frames, "rows": [{"pts": 1}, {"pts": 1}]}, take)


@pytest.mark.parametrize(
    ("config", "code"),
    [
        ({"window_shift": 1}, "window_mismatch"),
        ({"refuse_start": "already_recording"}, "mcp_already_recording"),
        ({"refuse_start": "unheard_of"}, "mcp_refused"),
        ({"hello": {"protocolVersion": "2024-11-05", "serverInfo": {"name": "demogeek-capture"}}},
         "mcp_incompatible"),
        ({"tools": ["obs-capture-window", "obs-take-start"]}, "mcp_incompatible"),
    ],
)
def test_refused_before_capture(peer, config, code):
    peer.configure(**config)
    with pytest.raises(RecordingRefused, match=f"^{code}$"), record_operator(**peer.options):
        pytest.fail("entered")
    assert MARKER not in _snapshot(peer.output)
    assert "obs-take-stop" not in _tools(peer.log())
    assert peer.log()[-1] == {"eof": True}


@pytest.mark.parametrize(
    ("config", "code"),
    [
        ({"take": {"stopCause": "max_duration"}}, "stop_unconfirmed"),
        ({"take": {"incomplete": ["helper_exit"]}}, "take_record_mismatch"),
        ({"take": {"helperConfirmed": False}}, "take_record_mismatch"),
        ({"take": {"marks": [{"name": "x"}]}}, "take_record_mismatch"),
        ({"capture": {"target": {"bundle_id": "com.apple.Terminal", "window_id": 42}}}, "capture_mismatch"),
        ({"capture": {"audio_source": {"value": "microphone", "source": "effective"}}},
         "unexpected_capture_settings"),
        ({"capture": {"scale": {"value": 0.6, "source": "requested"}}}, "capture_unobserved"),
        ({"stop": {"stopOutcome": "helper_exited"}}, "stop_unconfirmed"),
        ({"stop": {"stopCause": "client_eof"}}, "stop_unconfirmed"),
        ({"extra": ["take-1-1-1.mp4"]}, "unexpected_files"),
        ({"pad": 32 * 1024 * 1024}, "over_import_bound"),
        ({"exit": 2}, "mcp_exit_failed"),
    ],
)
def test_unclean_take_keeps_original_bytes_without_marker(peer, config, code):
    peer.configure(**config)
    with pytest.raises(RecordingRefused, match=f"^{code}$"), record_operator(**peer.options) as recording:
        recording.check()
    files = _snapshot(peer.output)
    assert MARKER not in files
    assert any(name.endswith(".mp4") for name in files) and any(name.endswith(".take.json") for name in files)


def test_interrupted_action_closes_input_and_journal_says_client_eof(peer):
    with pytest.raises(KeyboardInterrupt), record_operator(**peer.options) as recording:
        recording.check()
        raise KeyboardInterrupt
    files = _snapshot(peer.output)
    assert MARKER not in files
    journal = json.loads(next(v for k, v in files.items() if k.endswith(".take.json")))
    assert journal["stopCause"] == "client_eof"
    capture = json.loads(next(v for k, v in files.items() if k.endswith(".capture.json")))
    frames = json.loads(next(v for k, v in files.items() if k.endswith(".frames.json")))
    # DemoGeek would refuse this take too.
    assert not operator_records_ok(capture["target"], journal["operationId"], capture, frames, journal)
    assert "obs-take-stop" not in _tools(peer.log())


@pytest.mark.parametrize("during", [False, True])
def test_scope_loss_stops_capture(peer, during):
    def lose():
        peer.focus = 99

    if not during:
        lose()
        with pytest.raises(RecordingRefused, match="^scene_changed$"), record_operator(**peer.options):
            pytest.fail("entered")
        assert not peer.bin.joinpath("peer.log").exists()
        return
    with pytest.raises(RecordingRefused, match="^scene_changed$"), record_operator(**peer.options) as recording:
        recording.check()
        lose()
        time.sleep(1)
        recording.check()
    assert MARKER not in _snapshot(peer.output)


def test_idle_watch_revokes_on_changed_generation(peer):
    with pytest.raises(RecordingRefused, match="^fixture_mismatch$"), record_operator(**peer.options):
        peer.evidence = {**peer.evidence, "setup_sha256": "0" * 64}
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and peer.log()[-1] != {"eof": True}:
            time.sleep(0.05)
        assert peer.log()[-1] == {"eof": True}


def test_recorder_ending_the_take_is_refused(peer):
    peer.configure(lose_after=1)
    with pytest.raises(RecordingRefused, match="^mcp_not_prepared$"), record_operator(**peer.options) as recording:
        time.sleep(1)
        recording.check()


def test_stalled_status_revokes_within_observer_bound(peer):
    peer.configure(hang=["obs-take-status"])
    began = time.monotonic()
    with pytest.raises(RecordingRefused, match="^mcp_timeout$"), record_operator(**peer.options):
        pytest.fail("entered")
    assert time.monotonic() - began < 5


def test_peer_that_ignores_eof_is_killed(peer):
    peer.configure(ignore_eof=True, refuse_start="internal")
    began = time.monotonic()
    with pytest.raises(RecordingRefused, match="^mcp_internal$") as caught, record_operator(**peer.options):
        pytest.fail("entered")
    assert caught.value.recorder["close"] == "mcp_did_not_exit"
    assert 6 < time.monotonic() - began < 15


@pytest.mark.parametrize("raw", ['{"jsonrpc":"2.0","id":9,"result":{}}\n', "not json\n", "x" * (1 << 21)])
def test_malformed_or_out_of_sequence_reply(peer, raw):
    peer.configure(raw={"1": raw})
    with pytest.raises(RecordingRefused, match="^mcp_(out_of_sequence|malformed|oversize)$"), record_operator(**peer.options):
        pytest.fail("entered")


def test_refusal_never_echoes_recorder_text(peer):
    peer.configure(refuse_start="permission_denied")
    with pytest.raises(RecordingRefused) as caught, record_operator(**peer.options):
        pytest.fail("entered")
    assert str(caught.value) == "mcp_permission_denied"
    assert "private" not in json.dumps(caught.value.recorder)


@pytest.mark.parametrize("which", ["mcp", "helper"])
@pytest.mark.parametrize("problem", ["name", "mode", "symlink"])
def test_untrusted_binary_never_launches(peer, tmp_path, which, problem):
    path = peer.options[which]
    if problem == "mode":
        path.chmod(0o722)
    elif problem == "name":
        renamed = path.with_name(path.name + "-dev")
        path.rename(renamed)
        peer.options[which] = renamed
    else:
        real = tmp_path / "elsewhere"
        real.mkdir(mode=0o700)
        target = real / path.name
        path.rename(target)
        path.symlink_to(target)
    with pytest.raises(RecordingRefused, match="^untrusted_recorder$"), record_operator(**peer.options):
        pytest.fail("entered")
    assert not peer.output.exists()
    assert not peer.bin.joinpath("peer.log").exists()


def test_replaced_helper_during_take_is_refused(peer):
    with pytest.raises(RecordingRefused, match="^recorder_replaced$"), record_operator(**peer.options) as recording:
        recording.check()
        peer.helper.write_text("#!/bin/sh\nexit 98\n")
    assert MARKER not in _snapshot(peer.output)


@pytest.mark.parametrize("symlink", [False, True])
def test_existing_output_is_never_used(peer, symlink):
    if symlink:
        peer.output.symlink_to(peer.bin)
    else:
        peer.output.mkdir()
    with pytest.raises(RecordingRefused, match="^output_exists$"), record_operator(**peer.options):
        pytest.fail("entered")
    assert not peer.bin.joinpath("peer.log").exists()


def test_watch_is_the_existing_guard(peer, monkeypatch):
    seen = []
    original = scope.Guard.check

    def counted(self, **kwargs):
        seen.append(kwargs)
        return original(self, **kwargs)

    monkeypatch.setattr(scope.Guard, "check", counted)
    with record_operator(**peer.options) as recording:
        recording.check()
        time.sleep(0.7)
    # Opening checks before selection, before start and in the watch; a final check after stop.
    assert seen[:3] == [{"opening": True}] * 3 and seen[-1] == {}
    assert len(seen) >= 6
    assert threading.active_count() < 50
    assert json.loads(recording.marker.read_text())["files"]["take"]["name"].endswith(".take.json")
    assert MONITORING == {"kind": "monitoring_unavailable", "code": "helper_protocol_gap"}
    assert os.stat(recording.marker).st_mode & 0o777 == 0o600
