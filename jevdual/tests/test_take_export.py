"""A closed take exports as four private, text-free files bound by hash to the recorder's bytes."""
# ruff: noqa: F811
from __future__ import annotations

import argparse
import hashlib
import json
import os
import time
import uuid
from types import SimpleNamespace

import pytest
from jevdual import pointer_trace, session, take_events, take_export
from jevdual.filmed import Filmed
from jevdual.pointer_trace import GestureTrace

from tests.test_filmed_session import _start, filmed  # noqa: F401
from tests.test_session_scenarios import _id, fw, world  # noqa: F401

SENTINEL = "PRIVATE_SENTINEL"
WINDOW, CONTENT = (100, 30, 400, 300), (110, 60, 380, 260)


def rows(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def display(monkeypatch):
    monkeypatch.setattr(pointer_trace, "display_geometry", lambda: [
        {"id": 1, "bounds": [0, 0, 2400, 2000], "backing_scale": 2}
    ])


class _Poster:
    def __init__(self, at):
        self.at = at

    def location(self):
        return self.at


class _Clock:
    def now(self):
        return 0.0


def _gesture(state, film, target):
    """The real GestureTrace path: posts, final measurement, private append and ledger assessment."""
    trace = GestureTrace(film, "click", f"{SENTINEL} label", (20, 40), target)
    trace.record["target_rect"] = [target[0] - 10, target[1] - 5, 20, 10]
    trace.started(0.0, _Clock())
    for event in ("move", "down", "up"):
        trace.post(event, *target, lambda: None)
    trace.record["dwell"] = {"planned_s": 0.0, "actual_s": 0.0,
                             "start_ns": pointer_trace.uptime_raw_ns(), "end_ns": pointer_trace.uptime_raw_ns()}
    trace.record["planning"] = {"keep_outs": [[1, 2, 3, 4]], "arc_admitted": 0.1, "effective_width_pt": 20,
                                "target_rect": trace.record["target_rect"], "note": f"{SENTINEL} free text"}
    trace.finish(_Poster(target), "arrived")


def closed_take(tmp_path, monkeypatch):
    """A simulated take driven through take_events: one clean click, one interrupted action, done."""
    display(monkeypatch)
    d = tmp_path / "s"
    d.mkdir()
    film = Filmed(WINDOW, CONTENT, trace_path=str(d / "pointer-gestures.jsonl"))
    s = session.SessionState(str(d), "Scratch", 1, 2, "demo", filmed=film.to_record())
    s.log({"kind": "start", "task": SENTINEL, "app": "Scratch"})  # before the take: not an action
    take_events.begin(s)
    s.save()
    with take_events.action(d, vars(s), "do") as a:
        _gesture(s, film, (150.0, 92.0))
        s.step = 1
        s.log({"kind": "do", "dispatched": True, "line": f"click {SENTINEL}", "driver_effect": "pressed",
               "target_label": SENTINEL, "url": "https://example.invalid/" + SENTINEL})
        s.log({"kind": "wait", "condition": "appeared", "text": SENTINEL})
        s.log({"kind": "receipt", "action": {"dispatched": True, "line": SENTINEL}, "effect": "confirmed",
               "dispatched": True, "evidence": SENTINEL, "text": SENTINEL})
        a.effect = "confirmed"
    with pytest.raises(KeyboardInterrupt), take_events.action(d, vars(s), "do"):
        s.step = 2
        s.log({"kind": "do_interrupted", "dispatched": None, "line": SENTINEL})
        raise KeyboardInterrupt
    with take_events.action(d, vars(s), "point"):  # a refused point is still an action
        s.step = 3
        s.log({"kind": "point", "refused": "outside_window", "reason": SENTINEL})
    s.log({"kind": "done", "answer": SENTINEL, "band": "not_judged", "judge_skipped": True})
    take_events.end(s)
    return s


def recorder(tmp_path, state, *, media=b"\x00\x00\x00\x18ftypmp42" + b"x" * 64, **changes):
    take = state.take
    ev = lambda v: {"value": v, "source": "effective"}
    capture = {
        "version": 1, "target": {"bundle_id": "com.example.scratch", "window_id": state.window_id},
        "cursor": ev(True), "canvas": ev({"width": 800, "height": 600}), "scale": ev(2.0),
        "fps": ev({"num": 30, "den": 1}), "encoder": ev("h264"), "profile": ev("high"),
        "audio_source": ev("silent"), "refresh_hz": ev(60.0), "path": "job/take.mp4",
        "start_wall_unix_ns": 1, "stop_wall_unix_ns": 2, "stop_reason": "requested",
        "launch_mode": {"mode": "product"}, "capture_stop_host_ticks": take["end_ns"] + 1_000,
    }
    frames = {"version": 1, "timescale": 600, "timebase": {"num": 1, "den": 1},
              "clock_pairs": [{"host_ticks": take["start_ns"] - 5_000, "wall_unix_ns": 1}],
              "rows": [{"index": i, "pts": 20 * i, "display_host_ticks": t} for i, t in enumerate(
                  (take["start_ns"] - 2_000, take["start_ns"] + 10, take["end_ns"] - 10))]}
    for key, value in changes.items():
        (capture if key in capture or key == "finalize_error" else frames)[key] = value
    r = tmp_path / "rec"
    r.mkdir(exist_ok=True)
    (r / "take.mp4").write_bytes(media)
    (r / "capture.json").write_text(json.dumps(capture))
    (r / "frames.json").write_text(json.dumps(frames))
    return SimpleNamespace(media=str(r / "take.mp4"), capture=str(r / "capture.json"),
                           frames=str(r / "frames.json"), output=str(tmp_path / "export"))


# -- DemoGeek proof_bundle.rs rules, mirrored for an offline check of the exported bytes

KINDS = take_export._SESSION_KINDS
DISPATCH = {"receipt", "do", "attempted_action", "post_action_observation_unavailable"}


def demogeek_session(data: bytes):
    last_t = last_step = None
    for line in data.decode().split("\n")[:-1]:
        r = json.loads(line)
        assert isinstance(r["t"], (int, float)) and r["t"] >= 0 and r["kind"] in KINDS
        assert r.get("step") is not None or r["kind"] in ("stopped", "projection_repair")
        assert ("effect" in r) == (r["kind"] == "receipt")
        assert "dispatched" not in r or r["kind"] in DISPATCH
        assert "coverage" not in r or r["kind"] in ("observation", "attempted_action")
        assert "band" not in r or r["kind"] == "done"
        assert last_t is None or r["t"] >= last_t
        assert last_step is None or r.get("step") is None or r["step"] >= last_step
        last_t, last_step = r["t"], r.get("step", last_step)


def demogeek_gestures(data: bytes):
    for line in data.decode().split("\n")[:-1]:
        g = json.loads(line)
        assert g["schema"] == "pointer_gesture/1" and g["timestamp_unit"] == "ns" and g["kind"].strip()
        assert g["clock"] in ("CLOCK_UPTIME_RAW", "CLOCK_MONOTONIC")
        assert g["completeness"] in take_export._COMPLETENESS and isinstance(g["geometry_complete"], bool)
        assert not g["geometry_complete"] or g["backing_scale"] > 0
        posts = g.get("posted_samples") or []
        assert [p["t_ns"] for p in posts] == sorted(p["t_ns"] for p in posts)


# -- the clean take


@pytest.mark.parametrize("clock", ["CLOCK_UPTIME_RAW", "CLOCK_MONOTONIC"])
def test_closed_take_exports_four_private_text_free_files(tmp_path, monkeypatch, clock):
    # Exercise both wire labels on hosts that expose only a monotonic clock.
    if not hasattr(pointer_trace.time, clock):
        monkeypatch.setattr(pointer_trace, "time", SimpleNamespace(
            CLOCK_UPTIME_RAW=time.CLOCK_MONOTONIC, clock_gettime_ns=time.clock_gettime_ns))
    monkeypatch.setattr(pointer_trace, "CLOCK", clock)
    monkeypatch.setattr(take_events, "CLOCK", clock)
    state = closed_take(tmp_path, monkeypatch)
    args = recorder(tmp_path, state)
    inputs = {p: sha(tmp_path / "s" / p) for p in ("session.jsonl", "pointer-gestures.jsonl", take_events.NAME)}
    result = take_export.export_take(state, args)
    out = tmp_path / "export"
    assert result["output"] == str(out)
    assert sorted(os.listdir(out)) == sorted(take_export.FILES)
    assert out.stat().st_mode & 0o777 == 0o700
    assert all((out / f).stat().st_mode & 0o777 == 0o600 for f in take_export.FILES)
    for f in take_export.FILES:
        text = (out / f).read_text()
        assert SENTINEL not in text and "https" not in text and "Scratch" not in text
    binding = json.loads((out / "take-binding.json").read_text())
    assert binding == result["binding"]
    assert list(binding) == ["schema", "take", "clock", "window_id", "window", "content", "media_sha256",
                             "capture_sha256", "frames_sha256", "session_sha256", "gestures_sha256",
                             "events_sha256"]
    assert binding["schema"] == "footwork.binding/1" and binding["take"] == state.take["id"]
    assert binding["clock"] == clock and binding["window_id"] == 2
    assert binding["window"] == list(WINDOW) and binding["content"] == list(CONTENT)
    assert binding["media_sha256"] == sha(tmp_path / "rec" / "take.mp4")
    assert binding["capture_sha256"] == sha(tmp_path / "rec" / "capture.json")
    assert binding["frames_sha256"] == sha(tmp_path / "rec" / "frames.json")
    assert binding["session_sha256"] == sha(out / "session.jsonl")
    assert binding["gestures_sha256"] == sha(out / "pointer-gestures.jsonl")
    assert binding["events_sha256"] == sha(out / "take-events.jsonl")
    assert inputs == {p: sha(tmp_path / "s" / p) for p in inputs}

    # the ledger is the original, field for field
    assert rows(out / "take-events.jsonl") == rows(tmp_path / "s" / take_events.NAME)
    ledger = rows(out / "take-events.jsonl")
    ends = [r for r in ledger if r["what"] == "action_end"]
    assert [r["status"] for r in ends] == ["returned", "interrupted", "returned"]

    log = rows(out / "session.jsonl")
    demogeek_session((out / "session.jsonl").read_bytes())
    assert [r["kind"] for r in log] == ["start", "do", "receipt", "attempted_action", "point", "done"]
    assert "take" not in log[0] and all(r["take"] == state.take["id"] for r in log[1:])
    actions = [r["action_id"] for r in ledger if r["what"] == "action_start"]
    assert [r.get("action_id") for r in log[1:4]] == [actions[0], actions[0], actions[1]]
    assert log[1] == {"t": log[1]["t"], "step": 1, "kind": "do", "take": state.take["id"],
                      "action_id": actions[0], "dispatched": True, "driver_effect": "pressed"}
    assert log[2]["effect"] == "confirmed" and log[2]["dispatched"] is True and "action" not in log[2]
    assert log[3]["dispatched"] is None  # the interrupted action's unknown dispatch survives as unknown
    assert log[4]["refused"] == "outside_window" and log[5]["band"] == "not_judged"

    gestures = rows(out / "pointer-gestures.jsonl")
    demogeek_gestures((out / "pointer-gestures.jsonl").read_bytes())
    (g,) = gestures
    arrived = next(r for r in ledger if r["what"] == "pointer_arrived")
    assert g["gesture_id"] == arrived["gesture_id"] and g["label"] == arrived["target"]
    assert str(uuid.UUID(g["label"])) == g["label"] and g["action_id"] == actions[0]
    assert "posted_basis" not in g and "note" not in g["planning"]
    assert g["planning"]["keep_outs"] == [[1, 2, 3, 4]] and g["planning"]["effective_width_pt"] == 20
    assert g["dwell"]["end_ns"] >= g["dwell"]["start_ns"] and g["target_rect"] == [140.0, 87.0, 20, 10]


def test_cli_take_exports_through_the_real_commands(fw, world, filmed, tmp_path, monkeypatch):
    display(monkeypatch)
    out = _start(fw, "--timeline", "--performance-profile", "presenter")
    for label in ("7", "8"):
        assert fw("do", "click", str(_id(out, label)), "--no-judge")[0] == 0
    assert fw("take", "end")[0] == 0
    state = session.SessionState.load(fw.session)
    args = recorder(tmp_path, state)
    status, stdout, stderr = fw("take", "export", "--media", args.media, "--capture", args.capture,
                                "--frames", args.frames, "--output", args.output)
    assert status == 0, stderr
    result = json.loads(stdout)
    exported = tmp_path / "export"
    for f in take_export.FILES:
        assert "Calculator" not in (exported / f).read_text()
    demogeek_session((exported / "session.jsonl").read_bytes())
    demogeek_gestures((exported / "pointer-gestures.jsonl").read_bytes())
    assert len(rows(exported / "pointer-gestures.jsonl")) == 2
    receipts = [r for r in rows(exported / "session.jsonl") if r["kind"] == "receipt"]
    assert len(receipts) == 2 and all(r["action_id"] for r in receipts)
    assert result["binding"]["window_id"] == state.window_id


def test_flags_are_optional_on_the_parent_parser(tmp_path, monkeypatch):
    p = argparse.ArgumentParser()
    take_export.add_arguments(p)
    assert vars(p.parse_args([])) == {"media": None, "frames": None, "capture": None, "output": None}
    state = closed_take(tmp_path, monkeypatch)
    with pytest.raises(take_export.ExportRefused, match="together"):
        take_export.export_take(state, p.parse_args(["--media", "x"]))


# -- each fault, one at a time, refuses and writes nothing


def _edit_jsonl(path, fn):
    path.write_text("".join(json.dumps(r) + "\n" for r in fn(rows(path))))


def _ledger_what(rs):
    rs[2]["what"] = "teleported"
    return rs


def _receipt(**fields):
    def fn(rs):
        r = next(r for r in rs if r["kind"] == "receipt")
        r.update(fields)
        r["action"].update(fields.pop("nested", {}))
        return rs
    return fn


FAULTS = {
    "open_take": lambda s, d, a: s.take.pop("end_ns"),
    "secret_names": lambda s, d, a: s.secret_names.append("PASSWORD"),
    "earlier_gesture": lambda s, d, a: _edit_jsonl(d / "pointer-gestures.jsonl",
                                                   lambda rs: [{**rs[0], "gesture_id": str(uuid.uuid4()),
                                                                "take": None}] + rs),
    "unassessed_gesture": lambda s, d, a: _edit_jsonl(d / "pointer-gestures.jsonl", lambda rs: []),
    "label": lambda s, d, a: _edit_jsonl(d / "pointer-gestures.jsonl",
                                         lambda rs: [{**rs[0], "label": SENTINEL}]),
    "out_of_take_action": lambda s, d, a: _edit_jsonl(d / "session.jsonl",
                                                      lambda rs: rs + [{"t": 1e12, "step": 9, "kind": "do"}]),
    "foreign_action": lambda s, d, a: _edit_jsonl(d / "session.jsonl", lambda rs: rs + [
        {"t": 1e12, "step": 9, "kind": "point", "take": s.take["id"], "action_id": str(uuid.uuid4())}]),
    "unknown_kind": lambda s, d, a: _edit_jsonl(d / "session.jsonl", lambda rs: rs + [
        {"t": 1e12, "step": 9, "kind": "teleport", "take": s.take["id"]}]),
    "unknown_event": lambda s, d, a: _edit_jsonl(d / take_events.NAME, _ledger_what),
    "ledger_free_text": lambda s, d, a: _edit_jsonl(d / take_events.NAME, lambda rs: [
        *rs[:1], {**rs[1], "command": "click https://example.invalid"}, *rs[2:]]),
    "ledger_mode": lambda s, d, a: (d / take_events.NAME).chmod(0o644),
    "ledger_symlink": lambda s, d, a: (os.rename(d / take_events.NAME, d / "elsewhere"),
                                       (d / take_events.NAME).symlink_to(d / "elsewhere")),
    "secret_block": lambda s, d, a: _edit_jsonl(d / "session.jsonl", lambda rs: rs + [
        {"t": 1e12, "step": 9, "kind": "read", "take": s.take["id"], "text": "<secret>hunter2</secret>"}]),
    "unsent_confirmed": lambda s, d, a: _edit_jsonl(d / "session.jsonl",
                                                    _receipt(dispatched=False, nested={"dispatched": False})),
    "nested_disagrees": lambda s, d, a: _edit_jsonl(d / "session.jsonl", _receipt(nested={"dispatched": None})),
    "media_symlink": lambda s, d, a: (os.rename(a.media, a.media + ".real"), os.symlink(a.media + ".real", a.media)),
    "media_empty": lambda s, d, a: open(a.media, "wb").close(),
    "media_oversized": lambda s, d, a: os.truncate(a.media, take_export.MAX_MEDIA + 1),
    "sidecar_oversized": lambda s, d, a: os.truncate(a.frames, take_export.MAX_SIDECAR + 1),
    "output_exists": lambda s, d, a: os.mkdir(a.output),
}
RECORDER = {
    "unfinalized": {"finalize_error": {"code": "internal", "message": "x"}},
    "unobserved_scale": {"scale": {"value": 2.0, "source": "requested"}},
    "target_lost": {"stop_reason": "target_lost"},
    "other_window": {"target": {"bundle_id": "com.example.scratch", "window_id": 3}},
    "other_media": {"path": "job/other.mp4"},
    "late_first_frame": "late",
    "early_stop": "early",
    "frames_backwards": "backwards",
}


@pytest.mark.parametrize("fault", [*FAULTS, *RECORDER])
def test_each_fault_refuses_without_output(tmp_path, monkeypatch, fault):
    state = closed_take(tmp_path, monkeypatch)
    take = state.take
    change = RECORDER.get(fault, {})
    if change == "late":
        change = {"rows": [{"index": 0, "pts": 0, "display_host_ticks": take["start_ns"] + 1}]}
    elif change == "early":
        change = {"capture_stop_host_ticks": take["end_ns"] - 1,
                  "rows": [{"index": 0, "pts": 0, "display_host_ticks": take["start_ns"] - 1}]}
    elif change == "backwards":
        change = {"rows": [{"index": 0, "pts": 0, "display_host_ticks": take["start_ns"]},
                           {"index": 1, "pts": 20, "display_host_ticks": take["start_ns"] - 9}]}
    args = recorder(tmp_path, state, **change)
    d = tmp_path / "s"
    if fault in FAULTS:
        FAULTS[fault](state, d, args)
    before = {p: p.read_bytes() for p in d.iterdir() if p.is_file() and not p.is_symlink()}
    existed = os.path.exists(args.output)
    with pytest.raises(take_export.ExportRefused):
        take_export.export_take(state, args)
    assert os.path.exists(args.output) == existed
    if existed:
        assert os.listdir(args.output) == []
    assert before == {p: p.read_bytes() for p in before}


def test_partial_write_leaves_nothing(tmp_path, monkeypatch):
    state = closed_take(tmp_path, monkeypatch)
    args = recorder(tmp_path, state)
    real = os.fsync
    calls = []

    def fail(fd):
        calls.append(fd)
        if len(calls) == 3:
            raise OSError("disk full")
        return real(fd)

    monkeypatch.setattr(os, "fsync", fail)
    with pytest.raises(OSError):
        take_export.export_take(state, args)
    assert not os.path.exists(args.output)


@pytest.mark.parametrize("event", ["pressed", "click_returned"])
def test_newer_producer_events_are_kept(tmp_path, monkeypatch, event):
    state = closed_take(tmp_path, monkeypatch)
    ledger = tmp_path / "s" / take_events.NAME

    def add(rs):
        i = next(i for i, r in enumerate(rs) if r["what"] == "pointer_arrived")
        r = rs[i]
        extra = {k: r[k] for k in ("schema", "take", "clock", "t_s", "host_ns", "action_id", "target")}
        extra.update(what=event, uncertainty_ns=1_500, basis="browser_press_ack" if event == "pressed" else "sdk_call")
        return rs[:i] + [extra] + rs[i:]

    _edit_jsonl(ledger, add)
    take_export.export_take(state, recorder(tmp_path, state))
    kept = [r for r in rows(tmp_path / "export" / "take-events.jsonl")
            if r["what"] == event and r["basis"] in ("browser_press_ack", "sdk_call")]
    assert len(kept) == 1 and kept[0]["uncertainty_ns"] == 1_500

def test_empty_timeline_refuses_export_without_touching_session(fw, world, filmed, tmp_path):
    _start(fw, "--timeline")
    assert fw("take", "end")[0] == 0
    state = session.SessionState.load(fw.session)
    args = recorder(tmp_path, state)
    before = (fw.session / "session.jsonl").read_bytes()
    status, _, stderr = fw("take", "export", "--media", args.media, "--capture", args.capture,
                           "--frames", args.frames, "--output", args.output)
    assert status == 4 and "no pointer records" in stderr
    assert (fw.session / "session.jsonl").read_bytes() == before
    assert not (tmp_path / "export").exists()


def test_export_does_not_follow_a_swapped_directory_or_clean_up_other_files(tmp_path, monkeypatch):
    state = closed_take(tmp_path, monkeypatch)
    args = recorder(tmp_path, state)
    target, original, foreign = (tmp_path / name for name in ("export", "moved", "other"))
    foreign.mkdir()
    first = take_export.FILES[0]
    (foreign / first).write_bytes(b"independent")
    sync = os.fsync

    def swap(fd):
        sync(fd)
        if not original.exists():
            target.rename(original)
            target.symlink_to(foreign, target_is_directory=True)

    monkeypatch.setattr(os, "fsync", swap)
    with pytest.raises(take_export.ExportRefused, match="directory changed"):
        take_export.export_take(state, args)
    assert not list(original.iterdir())
    assert target.is_symlink() and list(foreign.iterdir()) == [foreign / first]
    assert (foreign / first).read_bytes() == b"independent"


def test_zero_progress_is_a_failed_write_and_leaves_no_bundle(tmp_path, monkeypatch):
    state = closed_take(tmp_path, monkeypatch)
    args = recorder(tmp_path, state)
    monkeypatch.setattr(os, "write", lambda *_: 0)
    with pytest.raises(OSError, match="no progress"):
        take_export.export_take(state, args)
    assert not os.path.exists(args.output)


@pytest.mark.parametrize("kind", ["voluntary_park", "s1"])
def test_action_links_stay_mandatory_for_reveals_and_s1_execution(kind):
    scope = {"id": str(uuid.uuid4())}
    with pytest.raises(take_export.ExportRefused, match="outside the take"):
        take_export._session([{"kind": kind, "t": 1, "step": 1}], scope, {})
    row = {"kind": kind, "t": 1, "step": 1, "take": scope["id"], "action_id": "unknown", "proposal_only": True}
    with pytest.raises(take_export.ExportRefused, match="outside the take"):
        take_export._session([row], scope, {})


@pytest.mark.parametrize("link", [True, False])
def test_export_destination_disappears_before_open(tmp_path, monkeypatch, link):
    state = closed_take(tmp_path, monkeypatch)
    args = recorder(tmp_path, state)
    target = tmp_path / "export"
    other = tmp_path / "other"
    other.mkdir()
    mkdir = os.mkdir
    removed = []

    def remove(name, mode, *, dir_fd):
        mkdir(name, mode, dir_fd=dir_fd)
        target.rmdir()
        removed.append(name)
        if link:
            target.symlink_to(other, target_is_directory=True)

    monkeypatch.setattr(os, "mkdir", remove)
    with pytest.raises(take_export.ExportRefused, match="directory changed"):
        take_export.export_take(state, args)
    assert removed == ["export"] and not list(other.iterdir())
    assert target.is_symlink() == link
