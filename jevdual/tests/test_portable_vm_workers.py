"""Offline controls for the ARM worker qualification. No input or recorder is launched here."""

import hashlib
import json

import pytest

from scripts.linux.arm_vm import worker_barrier as barrier
from scripts.linux.arm_vm import worker_display as guest
from scripts.linux.arm_vm import worker_host as host
from scripts.linux.arm_vm import worker_media as media
from scripts.linux.portable_desktop import Blocked

REV = "a" * 40


def test_worker_job_identity_and_window(monkeypatch):
    monkeypatch.setenv("DISPLAY", ":99")
    rec, tools = guest.capture_spec(11, 17)
    args = rec["argv"]
    assert args[args.index("-window_id") + 1] == "17"
    assert args[args.index("-i") + 1] == ":99" and "-an" in args
    assert tools["barrier"]["argv"][-2:] == ["11", "17"]
    assert "custody" not in tools["barrier"]
    assert not guest.job("harbor")["record"]
    a, b = [guest.job(layout, REV) for layout in guest.LAYOUTS]
    assert a["job_id"] != b["job_id"] and a["guest"] != b["guest"] and a["record"] and b["record"]
    assert a["steps"] == [{"tool": "barrier"}, {"tool": "glide"}, {"wait_ms": 750}]
    with pytest.raises(Blocked):
        guest.capture_spec(11, 0)
    monkeypatch.setenv("DISPLAY", "elsewhere:42")
    with pytest.raises(Blocked):
        guest.capture_spec(11, 17)
    with pytest.raises(Blocked):
        guest.job("unknown", REV)


def test_atomic_marker_bound_to_one_job(tmp_path):
    assert not barrier.marked(tmp_path, "ready", "one")
    barrier.marker(tmp_path, "ready", "one")
    assert barrier.marked(tmp_path, "ready", "one")
    with pytest.raises(Blocked):
        barrier.marked(tmp_path, "ready", "two")
    with pytest.raises(FileExistsError):
        barrier.marker(tmp_path, "ready", "two")
    assert barrier.marked(tmp_path, "ready", "one")


def make_trace():
    return {
        "schema": "pointer_gesture/1",
        "kind": "glide",
        "outcome": "arrived",
        "clock": "CLOCK_MONOTONIC",
        "completeness": "complete",
        "geometry_complete": True,
        "posted_basis": "XTestFakeMotionEvent",
        "posted": 4,
        "start": [720, 480],
        "requested_target": [420, 480],
        "final_location": [420, 480],
        "posted_samples": [
            {"t_ns": 20 + i * 2, "post_returned_ns": 21 + i * 2, "event": "move", "x": x, "y": 480}
            for i, x in enumerate([720, 630, 520, 420])
        ],
    }


@pytest.mark.parametrize("fault", ["extra", "press", "clock", "early", "last", "wrong", "unmeasured"])
def test_trace_needs_only_ordered_movement_on_one_clock(fault):
    trace = make_trace()
    points = trace["posted_samples"]
    args = (trace, (720, 480), (420, 480), (420, 480))
    assert guest.validate_trace(*args) == 4
    assert media.probes(trace) == [(630, 480), (520, 480)]
    if fault == "extra":
        trace["posted"] = 5
    elif fault == "press":
        points[1]["event"] = "press"
    elif fault == "clock":
        trace["clock"] = "wall"
    elif fault == "early":
        points[1]["t_ns"] = 13
    elif fault == "last":
        points[-1]["x"] = 30
    elif fault == "wrong":
        trace["requested_target"][1] = 0
    else:
        trace["completeness"] = "unknown"
    with pytest.raises(Blocked):
        guest.validate_trace(*args)


@pytest.mark.parametrize("fault", ["wrong_app", "leak", "missing", "reboot", "omitted", "tool"])
def test_worker_requires_exact_custody_release_and_completion(fault):
    spec = guest.job("harbor", REV)
    resources = ["desktop", "app/chromium-browser"]
    result = {
        "isolation": {"basis": "vm", "level": "operator_declared"},
        "clock": {"domain": "guest_monotonic", "boot_changed": False},
        "status": "completed",
        "omitted": [],
        "steps": [{"exit_code": 0} for _ in range(3)],
        "events": [
            {
                "stage": "custody_acquired",
                "resources": [*resources, "worker/guest/worker-harbor", "worker/recorder"],
            },
            {"stage": "custody_lent", "resources": list(resources)},
            {"stage": "custody_returned", "left_held": 0},
            {"stage": "custody_released"},
        ],
    }
    guest.verify_worker(result, spec)
    if fault == "wrong_app":
        result["events"][1]["resources"][1] = "app/other"
    elif fault == "leak":
        result["events"][2]["left_held"] = 1
    elif fault == "missing":
        result["events"].pop()
    elif fault == "reboot":
        result["clock"]["boot_changed"] = True
    elif fault == "omitted":
        result["omitted"].append("recording.mp4")
    else:
        result["steps"][1]["exit_code"] = 7
    with pytest.raises(Blocked):
        guest.verify_worker(result, spec)


@pytest.mark.parametrize("fault", ["forced", "order", "empty", "late", "wrong_tool", "unsignaled"])
def test_recorder_must_span_barrier_glide_and_hold(fault):
    trace = make_trace()
    rec = {
        "output": "recording.mp4",
        "output_bytes": 44,
        "forced": False,
        "exit_code": 255,
        "started_mono_ns": 10,
        "stopped_mono_ns": 45,
    }
    steps = [
        {"tool": "barrier", "started_mono_ns": 12, "ended_mono_ns": 16},
        {"tool": "glide", "started_mono_ns": 18, "ended_mono_ns": 30},
        {"kind": "wait", "started_mono_ns": 31, "ended_mono_ns": 42},
    ]
    result = {"steps": steps, "recorder": rec}
    guest.verify_recording(result, trace)
    if fault == "forced":
        rec["forced"] = True
    elif fault == "order":
        steps[0]["ended_mono_ns"] = 19
    elif fault == "empty":
        rec["output_bytes"] = 0
    elif fault == "late":
        trace["posted_samples"][-1]["post_returned_ns"] = 32
    elif fault == "wrong_tool":
        steps[1]["tool"] = "other"
    else:
        rec["exit_code"] = -9
    with pytest.raises(Blocked):
        guest.verify_recording(result, trace)


@pytest.mark.parametrize("fault", ["dropped", "changed", "button", "wrong_endpoint"])
def test_browser_receipt_is_independent(monkeypatch, fault):
    at = (420, 480)
    samples = [[1, "pointermove", 630, 480], [2, "pointermove", *at]]
    page = {"after": {"filter": "none"}}
    pointer = {"dropped": 0, "samples": samples}
    now = {**page, "page_pointer": pointer}
    monkeypatch.setattr(guest, "window", lambda *args: (at, now))
    args = ({}, 1, 2, "url", at, "harbor", at, page)
    guest.verify_window(*args)
    if fault == "dropped":
        pointer["dropped"] = 1
    elif fault == "changed":
        now["after"] = {"filter": "open"}
    elif fault == "button":
        samples[0][1] = "pointerdown"
    else:
        samples[-1][2] = 0
    with pytest.raises(Blocked):
        guest.verify_window(*args)


def test_video_requires_transient_ordered_changes_in_both_patches():
    still, moving = bytes(12), bytes([255] * 12)
    tiles = [[still, still] for _ in range(24)]
    with pytest.raises(Blocked):
        media.check_passage(tiles)
    tiles[2][0], tiles[9][1] = moving, moving
    assert media.check_passage(tiles) == [2, 9]
    with pytest.raises(Blocked):
        media.check_passage(list(reversed(tiles)))
    tiles[-1][1] = moving
    with pytest.raises(Blocked):
        media.check_passage(tiles)


def test_host_requires_console_success_pinned_to_same_boot(tmp_path):
    guest_status = {
        "passed": True,
        "recorded": True,
        "completed": True,
        "custody_released": True,
        "stage": "released",
        "step_codes": [0, 0, 0],
        "browser_moves": 8,
    }
    payload = {
        "schema": "footwork.vm-worker/1",
        "isolated": True,
        "commit": REV,
        "uid": 1000,
        "boot_digest": hashlib.sha256(b"abc\n").hexdigest(),
        "status": "released",
        "returncode": 0,
        "worker": guest_status,
    }
    log = tmp_path / "boot.log"
    serial = tmp_path / "serial.log"
    log.write_bytes(b"guest_started\nguest_stopped\n")
    line = host.PREFIX + json.dumps(payload).encode() + b"\n"
    serial.write_bytes(line)
    assert host.shutdown(tmp_path, REV, "abc") == guest_status
    with pytest.raises(Blocked):
        host.shutdown(tmp_path, REV, "other")
    serial.write_bytes(line + line)
    with pytest.raises(Blocked):
        host.shutdown(tmp_path, REV, "abc")
    serial.write_bytes(line)
    log.write_bytes(b"guest_started\n")
    with pytest.raises(Blocked):
        host.shutdown(tmp_path, REV, "abc")


@pytest.mark.parametrize(
    "app,events,why",
    [
        ("harbor", [], "wrong_layout"),
        ("folio", [{"kind": "resize"}], "startup_geometry"),
        ("folio", [{"kind": "filter"}], "startup_mutation"),
    ],
)
def test_guest_rejects_a_changed_setup(monkeypatch, app, events, why):
    monkeypatch.setattr(guest, "active_window", lambda pid: 17)
    monkeypatch.setattr(guest, "command", lambda *args: 'WM_CLASS = "local", "Chromium-browser"')
    monkeypatch.setattr(guest, "screen_bounds", lambda xid: ((0, 0, 1440, 960), None))
    monkeypatch.setattr(guest, "fixture", lambda url: {"after": {"app": app}, "events": events})
    with pytest.raises(Blocked, match=why):
        guest.window(11, 17, "url", "folio")


def test_staging_page_does_not_change_app_or_submit_evidence():
    with guest.serving("visible_filter", app="folio") as server:
        attempt = server.current
        assets = attempt.assets.copy()
        setup = attempt.evidence()["setup_sha256"]
        with guest.entry_page(server) as url:
            assert url == server.info()["url"] + "entry"
            assert all(assets[key] == attempt.assets[key] for key in assets)
            script = attempt.assets["entry.js"][0]
            assert b"location.replace('./')" in script and b"fetch" not in script
            assert attempt.evidence()["setup_sha256"] == setup
            with pytest.raises(Blocked), guest.entry_page(server):
                pass
        assert attempt.assets == assets and not attempt.sequence and not attempt.events


def test_browser_gate_restarts_after_focus_and_size_changes():
    import shutil
    import subprocess

    node = shutil.which("node")
    if not node:
        pytest.skip("Node is optional")
    with guest.serving("visible_filter") as server, guest.entry_page(server):
        script = server.current.assets["entry.js"][0].decode()
    mock = """
const assert = require("node:assert/strict");
let scheduled, focused = false;
const events = {}, calls = [];
const document = {visibilityState:"visible", hasFocus(){return focused}};
const location = {replace(url){calls.push(url)}};
let innerWidth = 1440, innerHeight = 960, devicePixelRatio = 1;
function addEventListener(event, listener){ events[event] = listener; }
function requestAnimationFrame(fn){ scheduled = fn; }
"""
    probe = """
scheduled(0); scheduled(500); focused=true; scheduled(600); scheduled(999);
events.resize(); scheduled(1000); scheduled(1399);
innerWidth = 1000; scheduled(1400); scheduled(2500); innerWidth = 1440;
scheduled(2600); document.visibilityState = 'hidden'; scheduled(3001);
document.visibilityState = 'visible'; scheduled(3500); scheduled(3899);
assert.deepEqual(calls, []); scheduled(3900); assert.deepEqual(calls, ['./']);
"""
    subprocess.run([node, "-e", mock + script + probe], check=True, capture_output=True, timeout=5)
