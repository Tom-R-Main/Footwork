"""Byte contract shared with DemoGeek. No window, recorder or external service is used."""
from __future__ import annotations

import itertools
import json
import uuid
from pathlib import Path
from types import SimpleNamespace

from jevdual import pointer_trace, session, take_events, take_export
from jevdual.filmed import Filmed

FIXTURE = Path(__file__).with_name("recorded-take-v1.json")


def rendered(tmp_path, monkeypatch):
    now = 1_050_000_000
    ids = itertools.count(1)
    monkeypatch.setattr(uuid, "uuid4", lambda: uuid.UUID(int=next(ids), version=4))
    for module in (pointer_trace, take_events):
        monkeypatch.setattr(module, "CLOCK", "CLOCK_UPTIME_RAW")
        monkeypatch.setattr(module, "uptime_raw_ns", lambda: now)
    monkeypatch.setattr(pointer_trace, "display_geometry", lambda: [
        {"id": 1, "bounds": [0, 0, 1512, 982], "backing_scale": 2}
    ])
    monkeypatch.setattr(pointer_trace, "_coordinate_space", lambda: {
        "coordinates": "global_screen_points", "origin": "top_left", "unit": "pt",
    })
    root = tmp_path.resolve()
    working = root / "session"
    working.mkdir()
    film = Filmed((100, 80, 960, 540), (100, 100, 960, 520),
                  trace_path=str(working / "pointer-gestures.jsonl"))
    film.configure_profile("efficient")
    s = session.SessionState(str(working), "Scratch", 1, 776858, "scrub", filmed=film.to_record())
    s.log({"kind": "start", "t": 1, "task": "RAW_SENTINEL"})
    take_events.begin(s)
    now += 100_000_000
    with take_events.action(working, vars(s), "do") as action:
        now = 1_200_000_000
        trace = pointer_trace.GestureTrace(film, "approach", "RAW_SENTINEL", (200, 200), (328, 200))
        rect = [318, 190, 20, 20]
        trace.record["target_rect"] = rect
        trace.record["planning"] = {
            "planner": "fixture", "timing": "FITTS", "seed": "filmed", "target_rect": rect, "effective_width_pt": 20,
            "arc_admitted": 0.0, "arcs_tried": [0.0], "keep_outs": [[155, 268, 50, 25]],
        }
        trace.started(0.0, SimpleNamespace(now=lambda: 0.0))
        for i in range(1, 65):
            now = 1_200_000_000 + round(i * 1e9 / 120)
            trace.post("move", 200 + 2 * i, 200, lambda: None)
        now += 100_000
        trace.measure_final(SimpleNamespace(location=lambda: (328, 200)))
        trace.record["dwell"] = {"planned_s": 0.18, "actual_s": 0.18,
                                 "start_ns": now, "end_ns": now + 180_000_000}
        now += 180_000_000
        trace.finish(None, "arrived")
        now += 1_000_000
        action.add("pressed", now, basis="browser_press_ack", uncertainty_ns=500_000)
        s.step = 1
        s.log({"kind": "do", "dispatched": True, "t": 2, "target_label": "RAW_SENTINEL"})
        s.log({"kind": "receipt", "dispatched": True, "effect": "confirmed", "t": 3})
        action.dispatched = True
        action.effect = "confirmed"
        action.code = 0
        now = 2_025_000_000
    now = 2_200_000_000
    take_events.end(s)
    s.log({"kind": "done", "t": 4, "band": "not_judged", "judge_skipped": True})

    def effective(v):
        return {"value": v, "source": "effective"}

    capture = {
        "version": 1, "target": {"bundle_id": "com.example.app", "window_id": s.window_id},
        "cursor": effective(True), "canvas": effective({"width": 1920, "height": 1080}), "scale": effective(1),
        "fps": effective({"num": 30, "den": 1}), "encoder": effective("h264"), "profile": effective("High"),
        "audio_source": effective("silent"), "refresh_hz": effective(60),
        "path": "take.mp4", "start_wall_unix_ns": 1, "stop_wall_unix_ns": 2_000_000_001,
        "stop_reason": "requested", "launch_mode": {"mode": "product"},
        "capture_stop_host_ticks": 72_000_000,
        "frame_counts": {"written": 60, "repeated": 0, "superseded": 0, "lost": 0},
    }
    frames = {"version": 1, "timescale": 30, "timebase": {"num": 125, "den": 3},
              "clock_pairs": [{"host_ticks": 24_000_000, "wall_unix_ns": 1}],
              "rows": [{"index": i, "pts": i, "display_host_ticks": 24_000_000 + 800_000 * i} for i in range(60)]}
    source = {"take.mp4": "fixture only, no media", "take.capture.json": json.dumps(capture),
              "take.frames.json": json.dumps(frames)}
    for name, data in source.items():
        (root / name).write_text(data)
    out = root / "export"
    take_export.export_take(s, SimpleNamespace(media=root / "take.mp4", frames=root / "take.frames.json",
                                              capture=root / "take.capture.json", output=out))
    return {**source, **{name: (out / name).read_text() for name in take_export.FILES}}


def test_recorded_take_bytes_are_the_editor_contract(tmp_path, monkeypatch):
    emitted = rendered(tmp_path, monkeypatch)
    assert "RAW_SENTINEL" not in json.dumps(emitted)
    assert json.loads(emitted["pointer-gestures.jsonl"])["planning"]["timing"] == "FITTS"
    assert emitted == json.loads(FIXTURE.read_bytes())

