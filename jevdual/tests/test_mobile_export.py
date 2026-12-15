"""Offline postproduction uses only persisted receipts and writes private, content-free sidecars."""

from __future__ import annotations

import io
import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import pytest
from jevdual.cli import main
from jevdual.mobile import driver, export
from jevdual.mobile.journal import Journal

from tests.test_mobile import APP, PRIVATE, TEXT, FakeDevice

SECRET = "private-marker-not-for-publication"
SESSION = "private-session-name"
ORIGIN = 12_345_678_901_234_567


def _details():
    return {"platform": "ios", "unit": "points", "viewport": [400, 800],
            "plan": ["gesture", "pan", "200", "600", "0", "-200", "450"], "direction": "down",
            "app_id": SECRET, "device_key": SECRET, "target": SECRET, "observer": SECRET,
            "label": SECRET, "typed": SECRET, "arbitrary": {"credentials": SECRET},
            "host_monotonic_ns": {"call_start": ORIGIN + 123_400_000, "call_end": ORIGIN + 456_910_001,
                                  "observed": ORIGIN + 640_000_000}}


@pytest.fixture
def invoke(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HOME", str(tmp_path))

    def run(*args, session=SESSION, rc=0):
        status = main(["--json", "mobile", *map(str, args), "--session", session])
        captured = capsys.readouterr()
        assert status == rc, captured
        result = json.loads(captured.out)
        if args[0] == "export":
            assert all(word not in captured.out + captured.err for word in
                       (SECRET, SESSION, PRIVATE, TEXT, APP, "project_name", str(tmp_path)))
        return result["data"]

    return run


@pytest.fixture
def add(invoke):
    with closing(Journal(SESSION)) as journal:
        journal.db.execute("INSERT INTO sessions(name,device,binding,created,grants,salt) VALUES(?,?,?,?,?,?)",
                           (SESSION, SECRET, SECRET, 12345, SECRET, b"private-salt"))

        def insert(op=SECRET, action="scroll", outcome="confirmed", reason=SECRET, details=None):
            data = _details() if details is None else details
            journal.db.execute("""INSERT INTO operations(device,id,session,action,outcome,reason,
                                    details,started_ns,finished_ns,reviewed_ns)
                                  VALUES(?,?,?,?,?,?,?,?,?,?)""",
                               (SECRET, op, SESSION, action, outcome, reason,
                                data if isinstance(data, str) else json.dumps(data), 21754, 21755, 21756))
        yield insert


def _mapping():
    return ["--clip-start-host-ns", ORIGIN, "--clip-duration-ns", 1_000_000_000, "--clock-error-ns", 500_000]


def _load(root):
    raw = (root / export.TIMELINE).read_bytes()
    assert all(word.encode() not in raw for word in
               (SECRET, SESSION, PRIVATE, TEXT, APP, "project_name", "apply_filter", "filter_applied",
                "authority.sqlite", "reviewed_ns", "emulator-5554", "private-salt", "t3-scratch", "@e"))
    return json.loads(raw)


@pytest.mark.parametrize("platform", ["android", "ios"])
def test_export_real_mobile_receipts_without_driver_access(tmp_path, invoke, monkeypatch, platform):
    fake = FakeDevice(platform, tmp_path)
    monkeypatch.setattr(driver, "_invoke", fake.invoke)
    monkeypatch.setattr(driver, "boot_identity", lambda: "test-boot")

    def do(*args, **kwargs):
        return invoke(*args, session="demo", **kwargs)

    do(*fake.start)
    gen = do("look")["generation"]
    swipe = do("do", "swipe", "scroll_panel", "--direction", "right", "--expect-state", "appears",
               "--expect-id", "filter_applied", "--operation-id", SECRET, "--generation", gen)["receipt"]
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(TEXT.encode())))
    do("do", "text", "project_name", "--text-stdin", "--generation", do("look")["generation"],
       "--operation-id", SECRET + "-text")
    do("cancel")
    do("do", "tap", "apply_filter", "--generation", "expired", "--operation-id", SECRET + "-cancelled", rc=4)
    fake.launcher.unlink()
    attempts = len(fake.calls)
    database = tmp_path / ".local/state/footwork/mobile/authority.sqlite"
    original = (database.read_bytes(), database.stat().st_mtime_ns)
    one, two = tmp_path / "first", tmp_path / "second"
    result = do("export", "--output", one)
    assert result["events"] == 3 and result["cues"] == 0
    assert do("export", "--output", two) == result
    assert len(fake.calls) == attempts and (database.read_bytes(), database.stat().st_mtime_ns) == original
    assert (one / export.TIMELINE).read_bytes() == (two / export.TIMELINE).read_bytes()
    timeline = _load(one)
    assert timeline["schema"] == export.SCHEMA and timeline["session_cancelled"]
    motion, text, cancelled = timeline["events"]
    assert motion["intent"] == {"basis": "requested_driver_endpoints", "direction": "right",
                                "start": [0.3, 0.625], "end": [0.7, 0.625]}
    assert motion["timing"]["call_start_ns"] == swipe["details"]["host_monotonic_ns"]["call_start"]
    assert motion["cue"]["withheld"] == "no_clip_mapping"
    assert text["intent"] is None and text["action"] == "text"
    assert cancelled["cancelled"] and cancelled["outcome"] == "refused"
    assert not (one / export.CUES).exists()


def test_calibrated_cues_round_outward_and_leave_media_untouched(tmp_path, invoke, add):
    add()
    media = tmp_path / "raw.mp4"
    media.write_bytes(b"the original must never be opened")
    old_mtime = media.stat().st_mtime_ns
    first, second = tmp_path / "output", tmp_path / "repeat"
    for dest in (first, second):
        summary = invoke("export", "--output", dest, *_mapping())
        assert summary["cues"] == 1
        assert dest.stat().st_mode & 0o777 == 0o700
        assert all(p.stat().st_mode & 0o777 == 0o600 for p in dest.iterdir())
        timeline = _load(dest)
        row = timeline["events"][0]
        assert row["intent"]["start"] == [0.5, 0.75] and row["intent"]["end"] == [0.5, 0.5]
        assert row["timing"]["interval_width_ns"] == 333_510_001
        assert row["cue"] == {"start_ms": 122, "end_ms": 458}
        subtitle = (dest / export.CUES).read_text()
        assert "00:00:00.122 --> 00:00:00.458" in subtitle
        assert "Intent · scroll down" in subtitle and "Device contact unmeasured" in subtitle
        assert SECRET not in subtitle and SESSION not in subtitle
    for file in (export.TIMELINE, export.CUES):
        assert (first / file).read_bytes() == (second / file).read_bytes()
    assert media.read_bytes() == b"the original must never be opened" and media.stat().st_mtime_ns == old_mtime


def test_explicit_selection_preserves_missing_and_unconfirmed_outcomes(tmp_path, invoke, add):
    for index, outcome in enumerate(["unknown", "pending", "refused", "cancelled", SECRET]):
        add(f"op{index}", outcome=outcome)
    add("unreadable", action=SECRET, outcome="unknown", details="{invalid")
    add("prior", action="tap", details={"plan": ["press", "@e98-s431234"]})
    selected = ["op1", "missing", "op0", "op2", "op3", "op4", "unreadable", "prior"]
    dest = tmp_path / "safe"
    args = [s for token in selected for s in ("--operation-id", token)]
    result = invoke("export", "--output", dest, *args, *_mapping())
    assert result["cues"] == 0 and not (dest / export.CUES).exists()
    rows = _load(dest)["events"]
    assert [e["action_id"] for e in rows] == [f"action-{i:05d}" for i in range(1, 9)]
    assert [e["outcome"] for e in rows] == ["pending", "missing", "unknown", "refused", "cancelled",
                                             "unknown", "unknown", "confirmed"]
    assert rows[4]["cancelled"] and rows[6]["action"] == "unknown"
    assert rows[-1]["timing"]["status"] == "missing" and rows[-1]["intent"] is None


@pytest.mark.parametrize("field,value", [
    ("viewport", [0, 80]), ("viewport", [True, 100]), ("viewport", [float("nan"), 400]),
    ("viewport", [10, 10]), ("unit", "pixels"), ("platform", SECRET), ("direction", "left"),
    ("plan", ["press", "@e1-s123"]), ("plan", ["gesture", "pan", SECRET, "300", "0", "-20", "450"]),
    ("plan", ["gesture", "pan", "120", "320", "1", "-20", "450"]),
    ("plan", ["gesture", "pan", "120", "320", "0", "-400", "450"]),
    ("plan", ["gesture", "pan", "120", "320", "0", "-30", "450", SECRET]),
    ("host_monotonic_ns", None), ("host_monotonic_ns", {"call_start": False, "call_end": 7}),
    ("host_monotonic_ns", {"call_start": 600, "call_end": 500, "observed": 700}),
    ("host_monotonic_ns", {"call_start": 400, "call_end": 500, "observed": 499}),
    ("host_monotonic_ns", {"call_start": ORIGIN + 1, "call_end": ORIGIN + 2}),
    ("host_monotonic_ns", {"call_start": ORIGIN, "call_end": ORIGIN + 1, "observed": ORIGIN + 2}),
    ("host_monotonic_ns", {"call_start": ORIGIN + 400_000_000, "call_end": ORIGIN + 500_000_000,
                           "observed": ORIGIN + 1_000_000_000}),
])
def test_unsupported_evidence_withholds_cues(invoke, tmp_path, add, field, value):
    data = _details()
    data[field] = value
    add(details=data)
    dest = tmp_path / "out"
    assert invoke("export", "--output", dest, *_mapping())["cues"] == 0
    row = _load(dest)["events"][0]
    assert "withheld" in row["cue"] and not (dest / export.CUES).exists()
    if field != "host_monotonic_ns":
        assert row["intent"] is None


def test_absent_journal_never_creates_mobile_state(invoke, tmp_path):
    output = tmp_path / "unavailable"
    assert invoke("export", "--output", output, rc=4)["reason"] == "session_not_found"
    assert not (Path.home() / ".local/state/footwork/mobile").exists() and not output.exists()


def test_existing_paths_invalid_calibration_and_symlinks(invoke, tmp_path, add):
    add()
    original = tmp_path / "movie.mp4"
    original.write_bytes(b"media")
    alias = tmp_path / "link"
    alias.symlink_to(original)
    for path in (original, alias, tmp_path):
        assert invoke("export", "--output", path, rc=4)["reason"] == "export_destination_exists"
    for options in (["--clip-start-host-ns", 0], [*_mapping()[:-1], -1], [*_mapping()[:-1], 600_000_000]):
        dest = tmp_path / "absent"
        assert invoke("export", "--output", dest, *options, rc=4)["reason"] == "invalid_clip_mapping"
        assert not dest.exists()
    assert original.read_bytes() == b"media" and alias.is_symlink()


def test_failed_sidecar_write_removes_partial_export(invoke, tmp_path, add, monkeypatch):
    add()
    dest = tmp_path / "failed"
    count = 0

    def fail_second(_fd):
        nonlocal count
        count += 1
        if count == 2:
            raise OSError(SECRET)

    monkeypatch.setattr(export.os, "fsync", fail_second)
    invoke("export", "--output", dest, *_mapping(), rc=4)
    assert count == 2 and not dest.exists()
    with closing(sqlite3.connect(tmp_path / ".local/state/footwork/mobile/authority.sqlite")) as db:
        assert db.execute("SELECT COUNT(*) FROM operations").fetchone()[0] == 1


def test_swapped_destination_cannot_redirect_sidecars(invoke, tmp_path, add, monkeypatch):
    add()
    dest, moved, foreign = tmp_path / "export", tmp_path / "moved", tmp_path / "other"
    foreign.mkdir()
    old = foreign / export.TIMELINE
    old.write_bytes(b"existing content")
    original_sync = export.os.fsync

    def rename_after_first_file(fd):
        original_sync(fd)
        if not moved.exists():
            dest.rename(moved)
            dest.symlink_to(foreign, target_is_directory=True)

    monkeypatch.setattr(export.os, "fsync", rename_after_first_file)
    assert invoke("export", "--output", dest, *_mapping(), rc=4)["reason"] == "export_destination_changed"
    assert old.read_bytes() == b"existing content"
    assert not list(moved.iterdir()) and list(foreign.iterdir()) == [old]


@pytest.mark.parametrize("conflict", [
    {"readback_viewport": [800, 400]},
    {"readback_viewport": [False, 800]},
    {"dispatch_basis": "driver_dispatched_no"},
    {"snapshot": {"backend": "tree"}, "readback_snapshot": {"backend": "queries"}},
    {"snapshot": {"backend": "android-helper", "helper_version": SECRET},
     "readback_snapshot": {"backend": "android-helper", "helper_version": "0.22.0"}},
    {"snapshot": {"backend": "android-helper"}, "readback_snapshot": {"backend": "android-helper"}},
    {"platform": "android", "unit": "pixels", "snapshot": {"backend": "android-helper", "helper_version": SECRET},
     "readback_snapshot": {"backend": "android-helper", "helper_version": SECRET}},
    {"epoch": 43, "readback_epoch": 42},
    {"observations": 0},
    {"epoch": 43, "readback_epoch": 44, "observations": 2},
])
def test_inconsistent_mobile_receipt_never_draws_a_cue(invoke, tmp_path, add, conflict):
    add(details=_details() | conflict)
    dest = tmp_path / "inconsistent"
    assert invoke("export", "--output", dest, *_mapping())["cues"] == 0
    event = _load(dest)["events"][0]
    assert event["outcome"] == "confirmed" and event["intent"]["direction"] == "down"
    assert event["cue"] == {"withheld": "inconsistent_receipt"} and not (dest / export.CUES).exists()


def test_consistent_provenance_keeps_the_original_cue(invoke, tmp_path, add):
    snapshot = {"backend": "tree"}
    add(details=_details() | {"readback_viewport": [400, 800], "snapshot": snapshot,
                              "readback_snapshot": snapshot, "epoch": 31, "readback_epoch": 32,
                              "observations": 1})
    dest = tmp_path / "aligned"
    assert invoke("export", "--output", dest, *_mapping())["cues"] == 1
    event = _load(dest)["events"][0]
    assert event["cue"] == {"start_ms": 122, "end_ms": 458}
