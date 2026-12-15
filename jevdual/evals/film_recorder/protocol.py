"""One DemoGeek capture-proto v1 process per take, using only the native window backend."""

from __future__ import annotations

import json
import math
import os
import select
import stat
import subprocess
import threading
import time
from pathlib import Path

from .scope import RecordingRefused, require

CANVAS = {"width": 1920, "height": 1080}
FPS = {"num": 30, "den": 1}
MEDIA = "take.mp4"
FILES = (MEDIA, "take.frames.json", "take.capture.json", "geometry.json")
_HELPER_ERRORS = {
    "permission_denied",
    "target_not_found",
    "target_lost",
    "already_recording",
    "target_minimised",
    "flat_frame",
    "no_frames",
    "capture_start_unconfirmed",
    "capture_interrupted",
    "capture_stop_unconfirmed",
    "invalid_request",
    "internal",
    "path_exists",
    "path_outside_job",
}


def _object(pairs):
    obj = dict(pairs)
    require(len(pairs) == len(obj), "duplicate_fields")
    return obj


def _decode(raw):
    return json.loads(raw, object_pairs_hook=_object)


def _positive(v):
    return type(v) is int and 0 < v < 2**64


def _finite(v):
    return type(v) in (int, float) and math.isfinite(v) and v > 0


def _prepare(scene):
    return {
        "target": {"bundle_id": "com.google.Chrome", "window_id": scene.window_id},
        "canvas": CANVAS,
        "fps": FPS,
        "cursor": True,
    }


def _fit(scene):
    return min(CANVAS["width"] / scene.window[2], CANVAS["height"] / scene.window[3])


def _classify(source):
    """Retain only fixed issue categories. Never persist a native message or backtrace."""
    issues = set()
    cues = (
        (b"panicked at", "rust_panic"), (b"invalid message send", "objc_signature"),
        (b"unrecognized selector", "objc_selector"), (b"uncaught exception", "native_exception"),
        (b"permission denied", "permission"), (b"watchdog", "watchdog"), (b"already recording", "busy"),
        (b"stream.rs:", "stream"), (b"backend.rs:", "backend"), (b"writer.rs:", "writer"),
        (b"timed out", "timeout"), (b"overflow", "overflow"), (b"assertion", "assertion"),
    )
    with source:
        while line := source.readline(4096):
            lower = line.lower()
            issues.update(label for cue, label in cues if cue in lower)
    return sorted(issues)


class Native:
    def __init__(self, helper, output):
        helper = Path(helper)
        meta = helper.lstat()
        require(
            helper.name == "capture-helper"
            and stat.S_ISREG(meta.st_mode)
            and meta.st_uid in (os.getuid(), 0)
            and not meta.st_mode & 0o022
            and os.access(helper, os.X_OK),
            "untrusted_helper",
        )
        self.path = str(output / MEDIA)
        self.seq = 0
        self.command = "launch"
        self.exit_code = None
        # The helper never gets the fixture URL, session, arbitrary source flags or user environment.
        self.child = subprocess.Popen(
            [str(helper.resolve()), "--job-dir", str(output), "--launch-mode", "development"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0,
            env={k: os.environ[k] for k in ("HOME", "TMPDIR", "LANG", "USER") if k in os.environ},
            close_fds=True,
        )

        self.diagnostics = []
        self._reader = None
        if getattr(self.child, "stderr", None) is not None:
            self._reader = threading.Thread(target=self._read_diagnostics, daemon=True)
            self._reader.start()

    def _read_diagnostics(self):
        try:
            self.diagnostics = _classify(self.child.stderr)
        except (OSError, ValueError):
            self.diagnostics = ["unavailable"]

    def _call(self, cmd, kind, **fields):
        self.command = cmd
        self.seq += 1
        payload = json.dumps({"id": self.seq, "cmd": cmd, **fields}).encode() + b"\n"
        require(self.child.stdin.write(payload) == len(payload), "helper_write_failed")
        deadline = time.monotonic() + (10 if cmd == "stop" else 3)
        line = bytearray()
        while not line.endswith(b"\n"):
            remaining = deadline - time.monotonic()
            require(
                remaining > 0 and select.select([self.child.stdout], [], [], remaining)[0], "helper_timeout"
            )
            chunk = os.read(self.child.stdout.fileno(), 65536)
            require(chunk and len(line) + len(chunk) <= 262144, "helper_incomplete")
            line.extend(chunk)
        reply = _decode(line)
        require(_positive(reply["id"]) and reply["id"] == self.seq, "helper_out_of_sequence")
        if reply["status"] == "error" and reply.get("code") in _HELPER_ERRORS:
            raise RecordingRefused("helper_" + reply["code"])
        require(reply["status"] == "ok" and reply["result"]["kind"] == kind, "helper_refused")
        return reply["result"]

    def prepare(self, scene):
        plan = self._call("prepare", "prepared", **_prepare(scene))["effective"]
        require(
            plan["cursor"] is True
            and plan["canvas"] == CANVAS
            and plan["fps"] == FPS
            and _finite(plan["refresh_hz"])
            and _finite(plan["scale"])
            and math.isclose(plan["scale"] * scene.backing_scale, _fit(scene), abs_tol=1e-6),
            "unexpected_capture_plan",
        )
        self.plan = plan

    def start(self):
        ack = self._call("start", "started", path=MEDIA)
        require(ack["path"] == self.path and _positive(ack["host_ticks"]), "unexpected_start")
        self.start_ticks = ack["host_ticks"]

    def check(self):
        status = self._call("status", "status")
        require(
            status["state"] == "recording"
            and status["path"] == self.path
            and _positive(status["frames_written"]),
            "recording_interrupted",
        )

    def finish(self):
        ack = self._call("stop", "stopped")
        require(ack["path"] == self.path and ack["reason"] == "requested", "stop_unconfirmed")
        return self._call("readback", "readback")

    def abort(self):
        # EOF invokes the helper's parent-gone stop even when the start acknowledgement was lost.
        self.child.stdin.close()

    def close(self):
        try:
            self.abort()
            try:
                self.exit_code = self.child.wait(timeout=7)
                require(self.exit_code == 0, "helper_exit_failed")
            except subprocess.TimeoutExpired:
                self.child.kill()
                self.exit_code = self.child.wait()
                raise RecordingRefused("helper_did_not_exit") from None
        finally:
            self.child.stdout.close()
            if self._reader is not None:
                self._reader.join(timeout=0.25)


def _regular(path):
    meta = path.lstat()
    require(
        stat.S_ISREG(meta.st_mode) and meta.st_nlink == 1 and meta.st_uid == os.getuid() and meta.st_size > 0,
        "invalid_capture_file",
    )
    return meta


def _record(path):
    require(_regular(path).st_size <= 16 * 1024 * 1024, "record_too_large")
    return _decode(path.read_bytes())


def _frames(data, counts, stopped):
    rows, pairs, ratio = data["rows"], data["clock_pairs"], data["timebase"]
    require(
        type(data["version"]) is int
        and data["version"] == 1
        and data["timescale"] == FPS["num"]
        and _positive(ratio["num"])
        and _positive(ratio["den"])
        and isinstance(pairs, list)
        and pairs
        and all(_positive(p["host_ticks"]) and _positive(p["wall_unix_ns"]) for p in pairs)
        and isinstance(rows, list)
        and rows
        and _positive(counts["written"])
        and len(rows) == counts["written"],
        "invalid_frame_record",
    )
    last, repeats = 0, 0
    for index, row in enumerate(rows):
        ticks = row["display_host_ticks"]
        require(
            type(row["index"]) is int
            and type(row["pts"]) is int
            and row["index"] == row["pts"] == index
            and _positive(ticks)
            and last <= ticks <= stopped,
            "invalid_frame_clock",
        )
        repeats += ticks == last
        last = ticks
    require(type(counts["repeated"]) is int and counts["repeated"] == repeats, "frame_count_mismatch")


def verify(output, scene, native, readback):
    """Retain the original sidecars. Validate the shell's extra lifecycle and file-identity fields."""
    path = output / MEDIA
    media = _regular(path)
    with path.open("rb") as stream:
        require(stream.read(12)[4:8] == b"ftyp", "invalid_media")
    capture = _record(output / "take.capture.json")
    identity = capture["media_identity"]
    stop = capture["capture_stop_host_ticks"]
    require(
        capture["version"] == 1
        and capture["target"] == _prepare(scene)["target"]
        and capture["path"] == str(path)
        and capture["requested_path"] == MEDIA
        and identity["dev"] == media.st_dev
        and identity["ino"] == media.st_ino
        and capture["stop_reason"] == "requested"
        and "finalize_error" not in capture
        and _positive(stop)
        and _positive(capture["stop_host_ticks"])
        and native.start_ticks == capture["start_host_ticks"] <= capture["stop_host_ticks"] <= stop
        and capture["prepared"] == native.plan
        and capture["launch_mode"]["mode"] == "development",
        "capture_mismatch",
    )
    extras = {"media_identity", "requested_path", "start_host_ticks", "stop_host_ticks", "marks"}
    typed = {k: v for k, v in capture.items() if k not in extras}
    require(readback == {"kind": "readback", **typed}, "readback_mismatch")

    def observed(key):
        field = capture[key]
        require(field["source"] in ("effective", "media"), "capture_unobserved")
        return field["value"]

    scale = observed("scale")
    require(
        observed("cursor") is True
        and observed("canvas") == CANVAS
        and observed("fps") == FPS
        and observed("audio_source") == "silent"
        and _finite(observed("refresh_hz"))
        and all(isinstance(observed(k), str) and observed(k) for k in ("encoder", "profile"))
        and _finite(scale)
        and math.isclose(scale, native.plan["scale"], rel_tol=0.005),
        "unexpected_capture_settings",
    )
    frames = _record(output / "take.frames.json")
    _frames(frames, capture["frame_counts"], stop)
    x, y, w, h = scene.window
    a, b, _, _ = scene.content
    fit = _fit(scene)
    ox, oy = (CANVAS["width"] - w * fit) / 2, (CANVAS["height"] - h * fit) / 2
    return {
        "schema": "footwork.scratch-recording/1",
        "canvas": CANVAS,
        "fps": FPS,
        "window_pt": scene.window,
        "content_pt": scene.content,
        "backing_scale": scene.backing_scale,
        "window_scale": fit,
        "capture_scale": scale,
        "window_origin_px": [ox, oy],
        "screen_to_canvas": {"scale": fit, "offset_px": [ox - x * fit, oy - y * fit]},
        "page_geometry": {
            "window_width": w,
            "window_height": h,
            "page_x": a - x,
            "page_y": b - y,
            "page_scale": 1.0,
        },
        "clock": "mach_absolute_time",
        "timebase": frames["timebase"],
        "frames": len(frames["rows"]),
        "cursor_decode": "unassessed",
        "fixture_effect": "unassessed",
    }
