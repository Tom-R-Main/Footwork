"""Verify real take_export.py bundles with the standalone Rust offline proof reader."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from jevdual import pointer_trace, session, take_events, take_export
from jevdual.filmed import Filmed
from jevdual.performance import CaptureDwell
from jevdual.pointer_trace import GestureTrace

from tests.test_take_export import CONTENT, WINDOW, closed_take, display, recorder

pytestmark = pytest.mark.skipif(
    os.getenv("FOOTWORK_RUST_CONTRACTS") != "1",
    reason="opt in to building the Rust proof verifier example with Cargo",
)

WORKSPACE_DIR = Path(__file__).resolve().parents[2]
RECORDED_FIXTURE = Path(__file__).with_name("recorded-take-v1.json")


def _sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _snapshot_export_dir(export_dir: Path) -> dict[str, tuple[int, bytes | str]]:
    snap: dict[str, tuple[int, bytes | str]] = {}
    for name in sorted(os.listdir(export_dir)):
        path = export_dir / name
        st = os.lstat(path)
        if stat.S_ISLNK(st.st_mode):
            snap[name] = (st.st_mode, os.readlink(path))
        elif stat.S_ISREG(st.st_mode):
            snap[name] = (st.st_mode, path.read_bytes())
        else:
            snap[name] = (st.st_mode, "<non-regular>")
    return snap


def _run_verifier(
    export_dir: Path,
    *,
    media: Path | str | None = None,
    capture: Path | str | None = None,
    frames: Path | str | None = None,
    allow_non_private: bool = False,
) -> subprocess.CompletedProcess[str]:
    cmd = [
        "cargo",
        "run",
        "--quiet",
        "--locked",
        "-p",
        "footwork-contracts",
        "--example",
        "verify_take_proof",
        "--",
        str(export_dir),
    ]
    if media is not None:
        cmd.extend(["--media", str(media)])
    if capture is not None:
        cmd.extend(["--capture", str(capture)])
    if frames is not None:
        cmd.extend(["--frames", str(frames)])
    if allow_non_private:
        cmd.append("--allow-non-private")
    return subprocess.run(
        cmd,
        cwd=WORKSPACE_DIR,
        text=True,
        capture_output=True,
        timeout=120,
        check=False,
    )


def _rehash_binding(export_dir: Path, args: SimpleNamespace) -> None:
    binding_path = export_dir / "take-binding.json"
    binding = json.loads(binding_path.read_text())
    binding["media_sha256"] = _sha256_hex(Path(args.media).read_bytes())
    binding["capture_sha256"] = _sha256_hex(Path(args.capture).read_bytes())
    binding["frames_sha256"] = _sha256_hex(Path(args.frames).read_bytes())
    binding["session_sha256"] = _sha256_hex((export_dir / "session.jsonl").read_bytes())
    binding["gestures_sha256"] = _sha256_hex((export_dir / "pointer-gestures.jsonl").read_bytes())
    binding["events_sha256"] = _sha256_hex((export_dir / "take-events.jsonl").read_bytes())
    binding_path.write_text(json.dumps(binding, indent=1, allow_nan=False) + "\n")
    os.chmod(binding_path, 0o600)


class _StaticPoster:
    def __init__(self, at: tuple[float, float]) -> None:
        self._at = at

    def location(self) -> tuple[float, float]:
        return self._at


class _ZeroClock:
    def now(self) -> float:
        return 0.0


def _export_with_clock(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, clock: str) -> tuple[Path, SimpleNamespace]:
    if not hasattr(pointer_trace.time, clock):
        monkeypatch.setattr(
            pointer_trace,
            "time",
            SimpleNamespace(CLOCK_UPTIME_RAW=time.CLOCK_MONOTONIC, clock_gettime_ns=time.clock_gettime_ns),
        )
    monkeypatch.setattr(pointer_trace, "CLOCK", clock)
    monkeypatch.setattr(take_events, "CLOCK", clock)
    state = closed_take(tmp_path, monkeypatch)
    args = recorder(tmp_path, state)
    take_export.export_take(state, args)
    return Path(args.output), args


def _export_capture_dwell_take(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, SimpleNamespace]:
    display(monkeypatch)
    d = tmp_path / "dwell_session"
    d.mkdir()
    film = Filmed(WINDOW, CONTENT, trace_path=str(d / "pointer-gestures.jsonl"))
    film.configure_profile("efficient", capture_fps=30.0)
    capture = CaptureDwell.from_record(film.to_record())
    assert capture is not None

    state = session.SessionState(str(d), "Scratch", 1, 2, "capture-dwell", filmed=film.to_record())
    state.log({"kind": "start", "task": "PRIVATE_SENTINEL", "app": "Scratch"})
    take_events.begin(state)
    state.save()

    with take_events.action(d, vars(state), "point"):
        target = (150.0, 92.0)
        trace = GestureTrace(film, "approach", "PRIVATE_SENTINEL", (120.0, 80.0), target)
        trace.record["target_rect"] = [target[0] - 10, target[1] - 5, 20, 10]
        trace.started(0.0, _ZeroClock())
        trace.post("move", target[0], target[1], lambda: None)
        dwell_start = pointer_trace.uptime_raw_ns()
        dwell_end = pointer_trace.uptime_raw_ns()
        trace.record["dwell"] = {
            "planned_s": capture.planned_s,
            "actual_s": 0.104,
            "start_ns": dwell_start,
            "end_ns": dwell_end,
            **capture.metadata(),
        }
        trace.record["planning"] = {
            "profile": "efficient",
            "timing": "FITTS",
            "planner": "fixture",
            "seed": "filmed",
            "target_rect": trace.record["target_rect"],
            "effective_width_pt": 20,
            "arc_admitted": 0.0,
            "arcs_tried": [0.0],
            "keep_outs": [[10, 20, 30, 40]],
        }
        trace.finish(_StaticPoster(target), "arrived")
        state.step = 1
        state.log({"kind": "point", "dispatched": True})

    # Stationary approach with zero moves and no dwell must also pass under CaptureDwell.
    with take_events.action(d, vars(state), "point"):
        target = (150.0, 92.0)
        still = GestureTrace(film, "approach", "PRIVATE_SENTINEL", target, target)
        still.started(0.0, _ZeroClock())
        still.record["planning"] = {"profile": "efficient", "timing": "FITTS", "planner": "fixture"}
        still.finish(_StaticPoster(target), "arrived")
        state.step = 2
        state.log({"kind": "point"})

    state.log({"kind": "done", "band": "not_judged"})
    take_events.end(state)

    args = recorder(tmp_path, state)
    take_export.export_take(state, args)
    return Path(args.output), args


@pytest.mark.parametrize("clock", ["CLOCK_UPTIME_RAW", "CLOCK_MONOTONIC"])
def test_rust_verifies_real_take_export_for_both_clocks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, clock: str):
    export_dir, args = _export_with_clock(tmp_path, monkeypatch, clock)
    before = _snapshot_export_dir(export_dir)

    without_ext = _run_verifier(export_dir)
    assert without_ext.returncode == 0, without_ext.stderr
    summary = json.loads(without_ext.stdout)
    assert summary["status"] == "verified"
    assert summary["structural_only"] is True
    assert summary["clock"] == clock
    assert summary["window_id"] == 2
    assert summary["action_count"] == 3
    assert summary["interrupted_action_count"] == 1
    assert summary["gesture_count"] == 1
    assert summary["external_recorder_verified"] is False
    assert _snapshot_export_dir(export_dir) == before

    with_ext = _run_verifier(export_dir, media=args.media, capture=args.capture, frames=args.frames)
    assert with_ext.returncode == 0, with_ext.stderr
    ext_summary = json.loads(with_ext.stdout)
    assert ext_summary["status"] == "verified"
    assert ext_summary["structural_only"] is True
    assert ext_summary["external_recorder_verified"] is True
    assert _snapshot_export_dir(export_dir) == before


def test_rust_verifies_real_capture_dwell_export(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    export_dir, args = _export_capture_dwell_take(tmp_path, monkeypatch)
    before = _snapshot_export_dir(export_dir)

    proc = _run_verifier(export_dir, media=args.media, capture=args.capture, frames=args.frames)
    assert proc.returncode == 0, proc.stderr
    summary = json.loads(proc.stdout)
    assert summary["status"] == "verified"
    assert summary["structural_only"] is True
    assert summary["action_count"] == 2
    assert summary["gesture_count"] == 2
    assert summary["unassessed_gesture_count"] == 1
    assert summary["external_recorder_verified"] is True
    assert _snapshot_export_dir(export_dir) == before


def test_rust_verifies_recorded_take_v1_contract_fixture(tmp_path: Path):
    fixture = json.loads(RECORDED_FIXTURE.read_text())
    export_dir = tmp_path / "export"
    export_dir.mkdir(mode=0o700)
    os.chmod(export_dir, 0o700)
    for name in take_export.FILES:
        path = export_dir / name
        path.write_text(fixture[name])
        os.chmod(path, 0o600)

    rec_dir = tmp_path / "rec"
    rec_dir.mkdir()
    media = rec_dir / "take.mp4"
    capture = rec_dir / "take.capture.json"
    frames = rec_dir / "take.frames.json"
    media.write_text(fixture["take.mp4"])
    capture.write_text(fixture["take.capture.json"])
    frames.write_text(fixture["take.frames.json"])

    before = _snapshot_export_dir(export_dir)
    proc = _run_verifier(export_dir, media=media, capture=capture, frames=frames)
    assert proc.returncode == 0, proc.stderr
    summary = json.loads(proc.stdout)
    assert summary == {
        "status": "verified",
        "structural_only": True,
        "clock": "CLOCK_UPTIME_RAW",
        "window_id": 776858,
        "take_start_ns": 1_050_000_000,
        "take_end_ns": 2_200_000_000,
        "action_count": 1,
        "interrupted_action_count": 0,
        "gesture_count": 1,
        "unassessed_gesture_count": 0,
        "session_line_count": 4,
        "event_line_count": 6,
        "external_recorder_verified": True,
    }
    assert _snapshot_export_dir(export_dir) == before


@pytest.mark.parametrize(
    ("fault", "expected_error"),
    [
        ("tamper_session", "hash_mismatch"),
        ("tamper_gestures", "hash_mismatch"),
        ("tamper_events", "hash_mismatch"),
        ("tamper_media", "hash_mismatch"),
        ("swapped_sidecars", "hash_mismatch"),
        ("wrong_window", "invalid_capture_record"),
        ("backwards_frames", "invalid_frames"),
        ("early_stop", "invalid_frames"),
        ("late_first_frame", "invalid_frames"),
        ("truncated_jsonl", "invalid_jsonl"),
        ("extra_file", "invalid_directory_layout"),
        ("symlink_events", "symlink"),
        ("bad_mode", "insecure_permissions"),
        ("secret_block", "secret_block_detected"),
        ("unsent_confirmed", "invalid_session"),
        ("duplicate_binding_key", "invalid_json"),
    ],
)
def test_rust_rejects_tampered_real_exports_without_mutating_dir(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fault: str,
    expected_error: str,
):
    export_dir, args = _export_with_clock(tmp_path, monkeypatch, "CLOCK_UPTIME_RAW")
    media = Path(args.media)
    capture = Path(args.capture)
    frames = Path(args.frames)

    if fault == "tamper_session":
        raw = bytearray((export_dir / "session.jsonl").read_bytes())
        raw[0] ^= 0x01
        (export_dir / "session.jsonl").write_bytes(bytes(raw))
    elif fault == "tamper_gestures":
        raw = bytearray((export_dir / "pointer-gestures.jsonl").read_bytes())
        raw[0] ^= 0x01
        (export_dir / "pointer-gestures.jsonl").write_bytes(bytes(raw))
    elif fault == "tamper_events":
        raw = bytearray((export_dir / "take-events.jsonl").read_bytes())
        raw[0] ^= 0x01
        (export_dir / "take-events.jsonl").write_bytes(bytes(raw))
    elif fault == "tamper_media":
        raw = bytearray(media.read_bytes())
        raw[-1] ^= 0x01
        media.write_bytes(bytes(raw))
    elif fault == "swapped_sidecars":
        cap_bytes = capture.read_bytes()
        capture.write_bytes(frames.read_bytes())
        frames.write_bytes(cap_bytes)
    elif fault == "wrong_window":
        doc = json.loads(capture.read_text())
        doc["target"]["window_id"] = 999
        capture.write_text(json.dumps(doc))
        _rehash_binding(export_dir, args)
    elif fault == "backwards_frames":
        doc = json.loads(frames.read_text())
        doc["rows"][1]["display_host_ticks"] = doc["rows"][0]["display_host_ticks"] - 1
        frames.write_text(json.dumps(doc))
        _rehash_binding(export_dir, args)
    elif fault == "early_stop":
        doc = json.loads(capture.read_text())
        doc["capture_stop_host_ticks"] = doc["capture_stop_host_ticks"] - 5_000
        capture.write_text(json.dumps(doc))
        _rehash_binding(export_dir, args)
    elif fault == "late_first_frame":
        ev_rows = [json.loads(line) for line in (export_dir / "take-events.jsonl").read_text().splitlines()]
        doc = json.loads(frames.read_text())
        doc["rows"][0]["display_host_ticks"] = ev_rows[0]["host_ns"] + 1
        doc["rows"][1]["display_host_ticks"] = ev_rows[0]["host_ns"] + 2
        frames.write_text(json.dumps(doc))
        _rehash_binding(export_dir, args)
    elif fault == "truncated_jsonl":
        raw = (export_dir / "take-events.jsonl").read_bytes()
        (export_dir / "take-events.jsonl").write_bytes(raw[:-1])
        _rehash_binding(export_dir, args)
    elif fault == "extra_file":
        (export_dir / "extra.txt").write_text("unexpected")
    elif fault == "symlink_events":
        moved = tmp_path / "moved-events.jsonl"
        (export_dir / "take-events.jsonl").rename(moved)
        (export_dir / "take-events.jsonl").symlink_to(moved)
    elif fault == "bad_mode":
        os.chmod(export_dir / "take-events.jsonl", 0o644)
    elif fault == "secret_block":
        path = export_dir / "session.jsonl"
        path.write_text(path.read_text() + '{"t":999999999999,"step":99,"kind":"read","code":"<secret>hunter2</secret>"}\n')
        _rehash_binding(export_dir, args)
    elif fault == "unsent_confirmed":
        path = export_dir / "session.jsonl"
        sess_rows = [json.loads(line) for line in path.read_text().splitlines()]
        receipt = next(r for r in sess_rows if r["kind"] == "receipt")
        receipt["dispatched"] = False
        receipt["effect"] = "confirmed"
        path.write_text("".join(json.dumps(r, separators=(",", ":")) + "\n" for r in sess_rows))
        _rehash_binding(export_dir, args)
    elif fault == "duplicate_binding_key":
        path = export_dir / "take-binding.json"
        text = path.read_text().replace('"window_id": 2,', '"window_id": 2, "window_id": 2,', 1)
        path.write_text(text)

    before = _snapshot_export_dir(export_dir)
    proc = _run_verifier(export_dir, media=media, capture=capture, frames=frames)
    assert proc.returncode != 0
    assert proc.stderr.strip() == f"error: {expected_error}"
    assert "hunter2" not in proc.stderr and "hunter2" not in proc.stdout
    assert _snapshot_export_dir(export_dir) == before

    if fault == "bad_mode":
        allowed = _run_verifier(export_dir, media=media, capture=capture, frames=frames, allow_non_private=True)
        assert allowed.returncode == 0, allowed.stderr
        assert json.loads(allowed.stdout)["status"] == "verified"
        assert _snapshot_export_dir(export_dir) == before
