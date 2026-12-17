"""W6/R3 equality: native offline take-proof verifier vs the pure-Python twin.

Verifies exact structural, hash, clock, secret-block, and external-recorder
parity between ``jevdual._pure.take_proof.verify_take_proof_bytes`` and the
native flat-bytes PyO3 binding over ``footwork_contracts::verify_take_proof_bytes``.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
from pathlib import Path
from typing import Any

import pytest
from jevdual import _native, proof_reader
from jevdual.proof_reader import ExternalRecorderFiles, ProofVerificationError

from tests.equality.conftest import assert_equal, require_native

RECORDED_FIXTURE = Path(__file__).resolve().parents[1] / "contract" / "recorded-take-v1.json"
SECRET_SENTINEL = "hunter2_secret_value"


def _sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _snapshot_dir(export_dir: Path) -> dict[str, tuple[int, bytes | str]]:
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


def _load_recorded_bundle() -> dict[str, Any]:
    raw = json.loads(RECORDED_FIXTURE.read_text(encoding="utf-8"))
    return {
        "binding": raw["take-binding.json"].encode("utf-8"),
        "session": raw["session.jsonl"].encode("utf-8"),
        "gestures": raw["pointer-gestures.jsonl"].encode("utf-8"),
        "events": raw["take-events.jsonl"].encode("utf-8"),
        "media_filename": "take.mp4",
        "media": raw["take.mp4"].encode("utf-8"),
        "capture": raw["take.capture.json"].encode("utf-8"),
        "frames": raw["take.frames.json"].encode("utf-8"),
    }


def _rehash_bundle(bundle: dict[str, Any]) -> dict[str, Any]:
    doc = json.loads(bundle["binding"].decode("utf-8"))
    doc["media_sha256"] = _sha256_hex(bundle["media"])
    doc["capture_sha256"] = _sha256_hex(bundle["capture"])
    doc["frames_sha256"] = _sha256_hex(bundle["frames"])
    doc["session_sha256"] = _sha256_hex(bundle["session"])
    doc["gestures_sha256"] = _sha256_hex(bundle["gestures"])
    doc["events_sha256"] = _sha256_hex(bundle["events"])
    out = dict(bundle)
    out["binding"] = (json.dumps(doc, indent=1, allow_nan=False) + "\n").encode("utf-8")
    return out


def _write_bundle_to_disk(tmp_path: Path, bundle: dict[str, Any]) -> tuple[Path, ExternalRecorderFiles]:
    export_dir = tmp_path / "export"
    export_dir.mkdir(mode=0o700)
    os.chmod(export_dir, 0o700)
    mapping = {
        "take-binding.json": bundle["binding"],
        "session.jsonl": bundle["session"],
        "pointer-gestures.jsonl": bundle["gestures"],
        "take-events.jsonl": bundle["events"],
    }
    for name, payload in mapping.items():
        p = export_dir / name
        p.write_bytes(payload)
        os.chmod(p, 0o600)

    rec_dir = tmp_path / "rec"
    rec_dir.mkdir()
    media = rec_dir / bundle["media_filename"]
    capture = rec_dir / "take.capture.json"
    frames = rec_dir / "take.frames.json"
    media.write_bytes(bundle["media"])
    capture.write_bytes(bundle["capture"])
    frames.write_bytes(bundle["frames"])
    return export_dir, ExternalRecorderFiles(media=media, capture=capture, frames=frames)


def _uuid(tag: int, idx: int) -> str:
    return f"00000000-0000-4000-8000-{tag:04x}{idx:08x}"


def _build_synthetic_bundle(
    *,
    clock: str = "CLOCK_UPTIME_RAW",
    actions: int = 2,
    samples_per_gesture: int = 8,
    include_interrupted: bool = False,
    include_drag: bool = False,
    capture_dwell: bool = False,
) -> dict[str, Any]:
    take_id = _uuid(1, 1)
    start_ns = 1_000_000_000
    now_ns = start_ns
    profile = "efficient"

    event_rows: list[dict[str, Any]] = [
        {
            "schema": "footwork.take/1",
            "take": take_id,
            "what": "take_start",
            "clock": clock,
            "t_s": 0.0,
            "host_ns": start_ns,
            "uncertainty_ns": 0,
            "basis": "performance_start",
            "profile": profile,
        }
    ]
    gesture_rows: list[dict[str, Any]] = []
    session_rows: list[dict[str, Any]] = [{"t": 0.0, "step": 0, "kind": "start"}]

    for i in range(actions):
        aid = _uuid(2, i + 1)
        target = _uuid(3, i + 1)
        gid = _uuid(4, i + 1)
        is_drag = include_drag and i == actions - 1
        is_interrupted = include_interrupted and i == 0 and actions > 1

        now_ns += 10_000_000
        act_start = now_ns
        event_rows.append(
            {
                "schema": "footwork.take/1",
                "take": take_id,
                "what": "action_start",
                "clock": clock,
                "t_s": (act_start - start_ns) / 1e9,
                "host_ns": act_start,
                "uncertainty_ns": 0,
                "action_id": aid,
                "target": target,
                "command": "do",
            }
        )

        rec_start = act_start + 1_000_000
        posted: list[dict[str, Any]] = []
        last_sample_ns = rec_start
        if is_drag:
            drag_events = [("down", 200, 200), ("drag", 240, 210), ("drag", 280, 220), ("up", 300, 220)]
            for idx_e, (ev_name, x, y) in enumerate(drag_events, start=1):
                t_ns = rec_start + idx_e * 2_000_000
                last_sample_ns = t_ns
                posted.append(
                    {
                        "t_ns": t_ns,
                        "post_returned_ns": t_ns,
                        "x": x,
                        "y": y,
                        "event": ev_name,
                        "backing_scale": 2,
                    }
                )
        else:
            for s in range(samples_per_gesture):
                t_ns = rec_start + (s + 1) * 1_000_000
                last_sample_ns = t_ns
                posted.append(
                    {
                        "t_ns": t_ns,
                        "post_returned_ns": t_ns,
                        "x": 200 + s * 2,
                        "y": 180 + (s % 5),
                        "event": "move",
                        "backing_scale": 2,
                    }
                )

        arrived_ns = last_sample_ns + 1_000_000
        dwell_end_ns = arrived_ns + 5_000_000
        if is_drag:
            event_rows.append(
                {
                    "schema": "footwork.take/1",
                    "take": take_id,
                    "what": "release",
                    "clock": clock,
                    "t_s": (arrived_ns - start_ns) / 1e9,
                    "host_ns": arrived_ns,
                    "uncertainty_ns": 0,
                    "action_id": aid,
                    "target": target,
                    "gesture_id": gid,
                    "status": "clean",
                }
            )
            arrived_ns += 500_000
            dwell_end_ns = arrived_ns + 5_000_000

        assess_what = "gesture_unassessed" if is_interrupted else "pointer_arrived"
        g_kind = "drag" if is_drag else "approach"
        g_outcome = "dropped" if is_drag else ("aborted:stop" if is_interrupted else "arrived")
        g_completeness = "partial" if is_interrupted else "complete"

        event_rows.append(
            {
                "schema": "footwork.take/1",
                "take": take_id,
                "what": assess_what,
                "clock": clock,
                "t_s": (arrived_ns - start_ns) / 1e9,
                "host_ns": arrived_ns,
                "uncertainty_ns": 0,
                "action_id": aid,
                "target": target,
                "gesture_id": gid,
                "kind": g_kind,
                "completeness": g_completeness,
            }
        )

        act_end = dwell_end_ns + 2_000_000
        event_rows.append(
            {
                "schema": "footwork.take/1",
                "take": take_id,
                "what": "action_end",
                "clock": clock,
                "t_s": (act_end - start_ns) / 1e9,
                "host_ns": act_end,
                "uncertainty_ns": 0,
                "action_id": aid,
                "target": target,
                "status": "interrupted" if is_interrupted else "returned",
                "dispatched": True,
                "gesture_count": 1,
            }
        )

        gesture_row: dict[str, Any] = {
            "schema": "pointer_gesture/1",
            "gesture_id": gid,
            "take": take_id,
            "action_id": aid,
            "label": target,
            "clock": clock,
            "timestamp_unit": "ns",
            "kind": g_kind,
            "outcome": g_outcome,
            "completeness": g_completeness,
            "geometry_complete": True,
            "backing_scale": 2,
            "start": [200, 180],
            "requested_target": [300, 220],
            "final_location": [300, 220],
            "recording_started_ns": rec_start,
            "final_measured_ns": arrived_ns,
            "clock_mapping_uncertainty_ns": 0,
            "space": {"coordinates": "global_screen_points", "origin": "top_left", "unit": "pt"},
            "planned_samples": [],
            "posted_samples": posted,
            "displays": [{"id": 1, "bounds": [0, 0, 1512, 982], "backing_scale": 2}],
            "planning": {
                "profile": profile,
                "timing": "FITTS",
                "planner": "fixture",
                "seed": "filmed",
                "arc_admitted": 0.0,
                "arcs_tried": [0.0],
            },
        }
        if capture_dwell and g_kind == "approach" and g_outcome == "arrived":
            gesture_row["dwell"] = {
                "planned_s": 0.1,
                "actual_s": 0.104,
                "start_ns": arrived_ns,
                "end_ns": dwell_end_ns,
                "capture_fps": 30.0,
                "base_dwell_s": 0.08,
                "minimum_frames": 3,
            }
        gesture_rows.append(gesture_row)

        step = i + 1
        session_rows.append(
            {
                "t": float(i * 2 + 1),
                "step": step,
                "kind": "attempted_action" if is_interrupted else "do",
                "take": take_id,
                "action_id": aid,
                "dispatched": True,
            }
        )
        if not is_interrupted:
            session_rows.append(
                {
                    "t": float(i * 2 + 2),
                    "step": step,
                    "kind": "receipt",
                    "take": take_id,
                    "action_id": aid,
                    "effect": "confirmed",
                    "dispatched": True,
                }
            )
        now_ns = act_end

    end_ns = now_ns + 10_000_000
    event_rows.append(
        {
            "schema": "footwork.take/1",
            "take": take_id,
            "what": "take_end",
            "clock": clock,
            "t_s": (end_ns - start_ns) / 1e9,
            "host_ns": end_ns,
            "uncertainty_ns": 0,
            "basis": "performance_end",
            "pending": False,
            "interrupted": include_interrupted,
        }
    )
    session_rows.append({"t": float(actions * 2 + 1), "step": actions, "kind": "done", "take": take_id, "band": "not_judged"})

    def dump_jsonl(rows: list[dict[str, Any]]) -> bytes:
        return "".join(json.dumps(r, separators=(",", ":"), allow_nan=False) + "\n" for r in rows).encode("utf-8")

    session_bytes = dump_jsonl(session_rows)
    gestures_bytes = dump_jsonl(gesture_rows)
    events_bytes = dump_jsonl(event_rows)
    media_bytes = b"\x00\x00\x00\x18ftypmp42" + b"a" * 256
    ev = lambda v: {"value": v, "source": "effective"}
    capture_doc = {
        "version": 1,
        "target": {"bundle_id": "com.example.app", "window_id": 4201},
        "cursor": ev(True),
        "canvas": ev({"width": 960, "height": 540}),
        "scale": ev(2.0),
        "fps": ev({"num": 30, "den": 1}),
        "encoder": ev("h264"),
        "profile": ev("high"),
        "audio_source": ev("silent"),
        "refresh_hz": ev(60.0),
        "path": "job/take.mp4",
        "start_wall_unix_ns": 1,
        "stop_wall_unix_ns": 2,
        "stop_reason": "requested",
        "launch_mode": {"mode": "product"},
        "capture_stop_host_ticks": end_ns + 50_000_000,
    }
    frames_doc = {
        "version": 1,
        "timescale": 600,
        "timebase": {"num": 1, "den": 1},
        "clock_pairs": [{"host_ticks": start_ns - 50_000_000, "wall_unix_ns": 1}],
        "rows": [
            {"index": 0, "pts": 0, "display_host_ticks": start_ns - 10_000_000},
            {"index": 1, "pts": 20, "display_host_ticks": end_ns + 10_000_000},
        ],
    }
    capture_bytes = json.dumps(capture_doc, separators=(",", ":")).encode("utf-8")
    frames_bytes = json.dumps(frames_doc, separators=(",", ":")).encode("utf-8")
    binding_doc = {
        "schema": "footwork.binding/1",
        "take": take_id,
        "clock": clock,
        "window_id": 4201,
        "window": [100, 80, 960, 540],
        "content": [100, 100, 960, 520],
        "media_sha256": _sha256_hex(media_bytes),
        "capture_sha256": _sha256_hex(capture_bytes),
        "frames_sha256": _sha256_hex(frames_bytes),
        "session_sha256": _sha256_hex(session_bytes),
        "gestures_sha256": _sha256_hex(gestures_bytes),
        "events_sha256": _sha256_hex(events_bytes),
    }
    binding_bytes = (json.dumps(binding_doc, indent=1, allow_nan=False) + "\n").encode("utf-8")
    return {
        "binding": binding_bytes,
        "session": session_bytes,
        "gestures": gestures_bytes,
        "events": events_bytes,
        "media_filename": "take.mp4",
        "media": media_bytes,
        "capture": capture_bytes,
        "frames": frames_bytes,
    }


def _mutate_negative_fixture(fault: str) -> tuple[dict[str, Any], str, bool]:
    """Return ``(mutated_bundle, expected_kind, use_external)``."""
    b = _load_recorded_bundle()
    if fault == "one_byte_tamper_session":
        raw = bytearray(b["session"])
        raw[0] ^= 0x01
        b["session"] = bytes(raw)
        return b, "hash_mismatch", True
    if fault == "one_byte_tamper_gestures":
        raw = bytearray(b["gestures"])
        raw[0] ^= 0x01
        b["gestures"] = bytes(raw)
        return b, "hash_mismatch", True
    if fault == "one_byte_tamper_events":
        raw = bytearray(b["events"])
        raw[0] ^= 0x01
        b["events"] = bytes(raw)
        return b, "hash_mismatch", True
    if fault == "one_byte_tamper_media":
        raw = bytearray(b["media"])
        raw[-1] ^= 0x01
        b["media"] = bytes(raw)
        return b, "hash_mismatch", True
    if fault == "swapped_sidecar":
        b["capture"], b["frames"] = b["frames"], b["capture"]
        return b, "hash_mismatch", True
    if fault == "wrong_window":
        doc = json.loads(b["capture"].decode("utf-8"))
        doc["target"]["window_id"] = 999_999
        b["capture"] = json.dumps(doc).encode("utf-8")
        return _rehash_bundle(b), "invalid_capture_record", True
    if fault == "discontinuous_clock_ledger":
        rows = [json.loads(line) for line in b["events"].decode("utf-8").splitlines()]
        rows[2]["host_ns"] = rows[1]["host_ns"] - 1
        rows[2]["t_s"] = (rows[2]["host_ns"] - rows[0]["host_ns"]) / 1e9
        b["events"] = "".join(json.dumps(r, separators=(",", ":")) + "\n" for r in rows).encode("utf-8")
        return _rehash_bundle(b), "invalid_ledger", False
    if fault == "discontinuous_clock_frames":
        doc = json.loads(b["frames"].decode("utf-8"))
        doc["rows"][1]["display_host_ticks"] = doc["rows"][0]["display_host_ticks"] - 1
        b["frames"] = json.dumps(doc).encode("utf-8")
        return _rehash_bundle(b), "invalid_frames", True
    if fault == "discontinuous_clock_posted_samples":
        rows = [json.loads(line) for line in b["gestures"].decode("utf-8").splitlines()]
        rows[0]["posted_samples"][1]["t_ns"] = rows[0]["posted_samples"][0]["t_ns"] - 1
        rows[0]["posted_samples"][1]["post_returned_ns"] = rows[0]["posted_samples"][1]["t_ns"]
        b["gestures"] = "".join(json.dumps(r, separators=(",", ":")) + "\n" for r in rows).encode("utf-8")
        return _rehash_bundle(b), "invalid_gesture", False
    if fault == "discontinuous_clock_late_first_frame":
        doc = json.loads(b["frames"].decode("utf-8"))
        doc["rows"][0]["display_host_ticks"] = 70_000_000
        for idx, row in enumerate(doc["rows"][1:], start=1):
            row["display_host_ticks"] = 70_000_000 + idx * 1_000
        b["frames"] = json.dumps(doc).encode("utf-8")
        return _rehash_bundle(b), "invalid_frames", True
    if fault == "secret_block_raw":
        b["session"] = b["session"] + (
            f'{{"t":5,"step":2,"kind":"read","code":"<secret>{SECRET_SENTINEL}</secret>"}}\n'
        ).encode()
        return _rehash_bundle(b), "secret_block_detected", False
    if fault == "secret_block_json_escaped":
        b["session"] = b["session"] + (
            f'{{"t":5,"step":2,"kind":"read","code":"\\u003csecret\\u003e{SECRET_SENTINEL}\\u003c/secret\\u003e"}}\n'
        ).encode()
        return _rehash_bundle(b), "secret_block_detected", False
    if fault == "unsent_confirmed":
        rows = [json.loads(line) for line in b["session"].decode("utf-8").splitlines()]
        receipt = next(r for r in rows if r["kind"] == "receipt")
        receipt["dispatched"] = False
        receipt["effect"] = "confirmed"
        b["session"] = "".join(json.dumps(r, separators=(",", ":")) + "\n" for r in rows).encode("utf-8")
        return _rehash_bundle(b), "invalid_session", False
    if fault == "duplicate_binding_key":
        text = b["binding"].decode("utf-8").replace('"window_id": 776858,', '"window_id": 776858, "window_id": 776858,', 1)
        b["binding"] = text.encode("utf-8")
        return b, "invalid_json", False
    if fault == "truncated_jsonl":
        b["events"] = b["events"][:-1]
        return _rehash_bundle(b), "invalid_jsonl", False
    if fault == "drag_clean_release_contradiction":
        drag_bundle = _build_synthetic_bundle(actions=1, include_drag=True)
        rows = [json.loads(line) for line in drag_bundle["gestures"].decode("utf-8").splitlines()]
        rows[0]["claim_kept"] = True
        drag_bundle["gestures"] = "".join(json.dumps(r, separators=(",", ":")) + "\n" for r in rows).encode("utf-8")
        return _rehash_bundle(drag_bundle), "invalid_gesture", False
    raise AssertionError(f"unknown fault {fault!r}")


NEGATIVE_FAULTS = [
    "one_byte_tamper_session",
    "one_byte_tamper_gestures",
    "one_byte_tamper_events",
    "one_byte_tamper_media",
    "swapped_sidecar",
    "wrong_window",
    "discontinuous_clock_ledger",
    "discontinuous_clock_frames",
    "discontinuous_clock_posted_samples",
    "discontinuous_clock_late_first_frame",
    "secret_block_raw",
    "secret_block_json_escaped",
    "unsent_confirmed",
    "duplicate_binding_key",
    "truncated_jsonl",
    "drag_clean_release_contradiction",
]


def _call(fn, bundle: dict[str, Any], *, with_external: bool) -> dict[str, Any]:
    if with_external:
        return fn(
            bundle["binding"],
            bundle["session"],
            bundle["gestures"],
            bundle["events"],
            media_filename=bundle["media_filename"],
            media=bundle["media"],
            capture=bundle["capture"],
            frames=bundle["frames"],
        )
    return fn(bundle["binding"], bundle["session"], bundle["gestures"], bundle["events"])


# ---------------------------------------------------------------- pure-vs-pure determinism & reader tests


def test_pure_take_proof_is_deterministic_on_recorded_fixture():
    bundle = _load_recorded_bundle()
    pure = _native.pure("take_proof")
    for with_ext in (False, True):
        first = _call(pure, bundle, with_external=with_ext)
        second = _call(pure, bundle, with_external=with_ext)
        assert first == second
        assert first["structural_only"] is True
        assert first["clock"] == "CLOCK_UPTIME_RAW"
        assert first["window_id"] == 776858
        assert first["take_start_ns"] == 1_050_000_000
        assert first["take_end_ns"] == 2_200_000_000
        assert first["action_count"] == 1
        assert first["interrupted_action_count"] == 0
        assert first["gesture_count"] == 1
        assert first["unassessed_gesture_count"] == 0
        assert first["session_line_count"] == 4
        assert first["event_line_count"] == 6
        assert first["external_recorder_verified"] is with_ext


def test_proof_reader_directory_checks_and_backend_selection(tmp_path: Path):
    bundle = _load_recorded_bundle()
    export_dir, ext = _write_bundle_to_disk(tmp_path, bundle)
    before = _snapshot_dir(export_dir)

    res_pure = proof_reader.verify_take_proof(export_dir, external_recorder=ext, backend="pure")
    res_default = proof_reader.verify_take_proof(export_dir, external_recorder=ext)
    assert res_pure == res_default
    assert res_pure["structural_only"] is True
    assert res_pure["external_recorder_verified"] is True
    assert _snapshot_dir(export_dir) == before

    with pytest.raises(ValueError, match="unknown take_proof backend"):
        proof_reader.verify_take_proof(export_dir, backend="unknown")

    # Bad permissions refused unless require_private_permissions=False
    os.chmod(export_dir / "take-events.jsonl", 0o644)
    with pytest.raises(ProofVerificationError) as exc_perm:
        proof_reader.verify_take_proof(export_dir, external_recorder=ext, backend="pure")
    assert exc_perm.value.kind == "insecure_permissions"
    res_relaxed = proof_reader.verify_take_proof(
        export_dir,
        external_recorder=ext,
        require_private_permissions=False,
        backend="pure",
    )
    assert res_relaxed == res_pure
    os.chmod(export_dir / "take-events.jsonl", 0o600)

    # Extra file refused
    extra = export_dir / "unexpected.txt"
    extra.write_text("x", encoding="utf-8")
    with pytest.raises(ProofVerificationError) as exc_extra:
        proof_reader.verify_take_proof(export_dir, backend="pure")
    assert exc_extra.value.kind == "invalid_directory_layout"
    extra.unlink()

    # Symlink refused
    moved = tmp_path / "moved-events.jsonl"
    (export_dir / "take-events.jsonl").rename(moved)
    (export_dir / "take-events.jsonl").symlink_to(moved)
    with pytest.raises(ProofVerificationError) as exc_link:
        proof_reader.verify_take_proof(export_dir, backend="pure")
    assert exc_link.value.kind == "symlink"


@pytest.mark.parametrize("fault", NEGATIVE_FAULTS)
def test_pure_rejects_negative_fixtures_without_secret_leakage(fault: str):
    bundle, expected_kind, with_ext = _mutate_negative_fixture(fault)
    pure = _native.pure("take_proof")
    with pytest.raises(ProofVerificationError) as exc_info:
        _call(pure, bundle, with_external=with_ext)
    assert exc_info.value.kind == expected_kind
    assert SECRET_SENTINEL not in str(exc_info.value)


# ---------------------------------------------------------------- pure-vs-native equality tests


def test_dispatch_is_native():
    require_native("take_proof")
    assert _native.backend_report()["take_proof"] == "native"


@pytest.mark.parametrize("with_ext", [False, True])
def test_native_matches_pure_on_recorded_take_v1(with_ext: bool, tmp_path: Path):
    native = require_native("take_proof")
    pure = _native.pure("take_proof")
    bundle = _load_recorded_bundle()
    pure_out = _call(pure, bundle, with_external=with_ext)
    native_out = _call(native, bundle, with_external=with_ext)
    assert_equal("take_proof", f"recorded-take-v1(ext={with_ext})", pure_out, native_out)

    export_dir, ext = _write_bundle_to_disk(tmp_path, bundle)
    before = _snapshot_dir(export_dir)
    dir_pure = proof_reader.verify_take_proof(export_dir, external_recorder=ext if with_ext else None, backend="pure")
    dir_native = proof_reader.verify_take_proof(export_dir, external_recorder=ext if with_ext else None, backend="native")
    assert_equal("take_proof_dir", f"recorded-take-v1(ext={with_ext})", dir_pure, dir_native)
    assert _snapshot_dir(export_dir) == before


@pytest.mark.parametrize(
    ("name", "kwargs"),
    [
        ("uptime_single", {"clock": "CLOCK_UPTIME_RAW", "actions": 1, "samples_per_gesture": 4}),
        (
            "monotonic_interrupted_drag",
            {
                "clock": "CLOCK_MONOTONIC",
                "actions": 3,
                "samples_per_gesture": 12,
                "include_interrupted": True,
                "include_drag": True,
            },
        ),
        (
            "capture_dwell_multi",
            {
                "clock": "CLOCK_UPTIME_RAW",
                "actions": 4,
                "samples_per_gesture": 16,
                "capture_dwell": True,
            },
        ),
    ],
)
def test_native_matches_pure_on_synthetic_clean_takes(name: str, kwargs: dict[str, Any]):
    pure = _native.pure("take_proof")
    bundle = _build_synthetic_bundle(**kwargs)
    pure_a = _call(pure, bundle, with_external=True)
    pure_b = _call(pure, bundle, with_external=True)
    assert pure_a == pure_b

    native = require_native("take_proof")
    native_out = _call(native, bundle, with_external=True)
    assert_equal("take_proof", name, pure_a, native_out)


@pytest.mark.parametrize("fault", NEGATIVE_FAULTS)
def test_native_matches_pure_on_negative_fixtures(fault: str):
    native = require_native("take_proof")
    pure = _native.pure("take_proof")
    bundle, expected_kind, with_ext = _mutate_negative_fixture(fault)

    with pytest.raises(ProofVerificationError) as pure_exc:
        _call(pure, bundle, with_external=with_ext)
    with pytest.raises(ProofVerificationError) as native_exc:
        _call(native, bundle, with_external=with_ext)

    assert pure_exc.value.kind == expected_kind
    assert native_exc.value.kind == pure_exc.value.kind
    assert SECRET_SENTINEL not in str(pure_exc.value)
    assert SECRET_SENTINEL not in str(native_exc.value)


def test_partial_external_recorder_arguments_match():
    pure = _native.pure("take_proof")
    bundle = _load_recorded_bundle()
    with pytest.raises(ProofVerificationError) as pure_exc:
        pure(
            bundle["binding"],
            bundle["session"],
            bundle["gestures"],
            bundle["events"],
            media_filename="take.mp4",
            media=bundle["media"],
        )
    assert pure_exc.value.kind == "invalid_capture_record"

    native = require_native("take_proof")
    with pytest.raises(ProofVerificationError) as native_exc:
        native(
            bundle["binding"],
            bundle["session"],
            bundle["gestures"],
            bundle["events"],
            media_filename="take.mp4",
            media=bundle["media"],
        )
    assert native_exc.value.kind == pure_exc.value.kind


def test_native_matches_pure_on_real_take_export(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from jevdual import take_export

    from tests.test_take_export import closed_take, recorder

    state = closed_take(tmp_path, monkeypatch)
    args = recorder(tmp_path, state)
    take_export.export_take(state, args)
    export_dir = Path(args.output)
    ext = ExternalRecorderFiles(media=args.media, capture=args.capture, frames=args.frames)
    before = _snapshot_dir(export_dir)

    pure_out = proof_reader.verify_take_proof(export_dir, external_recorder=ext, backend="pure")
    assert pure_out["structural_only"] is True
    assert pure_out["action_count"] == 3
    assert pure_out["interrupted_action_count"] == 1
    assert pure_out["gesture_count"] == 1
    assert pure_out["external_recorder_verified"] is True
    assert _snapshot_dir(export_dir) == before

    require_native("take_proof")
    native_out = proof_reader.verify_take_proof(export_dir, external_recorder=ext, backend="native")
    assert_equal("take_proof_real_export", "closed_take", pure_out, native_out)
    assert _snapshot_dir(export_dir) == before
