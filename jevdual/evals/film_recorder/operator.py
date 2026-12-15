"""Opt-in development operator take through DemoGeek's own capture-mcp and capture-helper.

The adapter keeps record_scratch's Guard and Recording watch. It never selects another window,
never sends marks and never writes, renames or deletes a file the recorder produced. Only a
clean exit adds the acceptance marker. A refused take keeps its original bytes in place, with
no marker.
"""

from __future__ import annotations

import contextlib
import hashlib
import itertools
import json
import math
import os
import re
import select
import stat
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from . import Recording, _sanitize
from .protocol import _HELPER_ERRORS, CANVAS, FPS, _classify, _decode, _finite, _fit, _frames, _positive
from .scope import Guard, RecordingRefused, Scene, require

__all__ = ["MARKER", "OperatorRecording", "operator_records_ok", "record_operator"]

PROTOCOL = "2025-06-18"
SERVER = "demogeek-capture"
TOOLS = frozenset({"obs-capture-window", "obs-take-start", "obs-take-status", "obs-take-mark", "obs-take-stop"})
OPERATION = re.compile(r"take-[1-9][0-9]{0,9}-[0-9]{1,20}-[1-9][0-9]{0,19}")
# DemoGeek native_source::MAX_VIDEO and MAX_RECORD. A larger take cannot be registered.
MAX_VIDEO = 32 * 1024 * 1024
MAX_RECORD = 2 * 1024 * 1024
MAX_BINARY = 512 * 1024 * 1024
MAX_LINE = 1 << 20
LIMIT_S = 600
MARKER = "operator.json"
MONITORING = {"kind": "monitoring_unavailable", "code": "helper_protocol_gap"}
SUFFIXES = {"video": ".mp4", "capture": ".capture.json", "frames": ".frames.json", "take": ".take.json"}
_TOOL_ERRORS = _HELPER_ERRORS | {"not_prepared"}
_ENV = ("HOME", "TMPDIR", "LANG", "USER")
_X11_CLASSES = frozenset({"Chromium", "Chromium-browser", "Google-chrome", "Google-chrome-for-testing"})


def operator_records_ok(target, operation_id, capture, frames, take):
    """Pure-Python twin of DemoGeek native_source::check_operator_records, plus is_complete."""

    def observed(name):
        field = capture.get(name)
        return isinstance(field, dict) and field.get("source") in ("effective", "media")

    counts = capture.get("frame_counts") or {}
    rows = frames.get("rows") or []
    timebase = frames.get("timebase") or {}
    return bool(
        isinstance(operation_id, str)
        and OPERATION.fullmatch(operation_id)
        and capture.get("finalize_error") is None
        and all(observed(k) for k in ("scale", "encoder", "profile", "audio_source"))
        and capture.get("capture_stop_host_ticks") is not None
        and capture.get("stop_reason") == "requested"
        and capture.get("target") == target
        and counts.get("written", 0) != 0
        and counts.get("written") == len(rows)
        and frames.get("timescale", 0) != 0
        and timebase.get("den", 0) != 0
        and all(b["pts"] > a["pts"] for a, b in itertools.pairwise(rows))
        and Path(capture.get("path", "")).name == f"{operation_id}.mp4"
        and take.get("operationId") == operation_id
        and take.get("outputPath") == capture.get("path")
        and take.get("state") == "stopped"
        and take.get("stopped") is True
        and take.get("stopOutcome") == "confirmed"
        and take.get("stopCause") in ("requested", "max_duration")
        and take.get("helperConfirmed") is True
        and take.get("helperStopReason") == "requested"
        and take.get("finalizeError") is None
        and take.get("incomplete") == []
    )


def _identity(meta):
    return (meta.st_dev, meta.st_ino, meta.st_size, meta.st_mtime_ns, meta.st_ctime_ns, meta.st_mode)


class _Binary:
    """A trusted, pinned recorder executable. Its digest is checked again after the take."""

    def __init__(self, path, name):
        path = Path(path)
        meta = path.lstat()
        parent = path.resolve().parent.stat()
        require(
            path.name == name
            and stat.S_ISREG(meta.st_mode)
            and meta.st_uid in (os.getuid(), 0)
            and not meta.st_mode & 0o022
            and parent.st_uid in (os.getuid(), 0)
            and not parent.st_mode & 0o022
            and 0 < meta.st_size <= MAX_BINARY
            and os.access(path, os.X_OK),
            "untrusted_recorder",
        )
        self.name = name
        self.path = str(path.resolve())
        self.identity, self.sha256 = self._digest()
        require(self.identity == _identity(meta), "untrusted_recorder")

    def _digest(self):
        fd = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
        try:
            before = os.fstat(fd)
            require(stat.S_ISREG(before.st_mode) and 0 < before.st_size <= MAX_BINARY, "untrusted_recorder")
            digest = hashlib.sha256()
            left = before.st_size
            while chunk := os.read(fd, min(1 << 20, left + 1)):
                left -= len(chunk)
                require(left >= 0, "untrusted_recorder")
                digest.update(chunk)
            require(left == 0, "untrusted_recorder")
            after = os.fstat(fd)
        finally:
            os.close(fd)
        require(_identity(before) == _identity(after), "untrusted_recorder")
        return _identity(after), digest.hexdigest()

    def recheck(self):
        require(
            _identity(Path(self.path).lstat()) == self.identity and self._digest() == (self.identity, self.sha256),
            "recorder_replaced",
        )


def _fresh(output):
    """A new private job directory. Nothing in it is ever removed by this adapter."""
    root = Path(output)
    require(root.name not in ("", ".", ".."), "output_required")
    root = root.parent.resolve(strict=True) / root.name
    require(not root.exists() and not root.is_symlink(), "output_exists")
    root.mkdir(mode=0o700)
    meta = root.lstat()
    require(stat.S_ISDIR(meta.st_mode) and meta.st_uid == os.getuid() and not meta.st_mode & 0o077, "output_unsafe")
    return root


@dataclass(frozen=True)
class _X11Scene(Scene):
    """Only constructed by the isolated Linux guest observer, never a CLI-selected backend."""

    window_class: str


def _environment(x11=False):
    env = {k: os.environ[k] for k in _ENV if k in os.environ}
    if x11:
        display = os.environ.get("DISPLAY", "")
        authority = Path(os.environ.get("XAUTHORITY", ""))
        require(sys.platform == "linux" and os.getuid() != 0 and Path("/.dockerenv").is_file()
                and re.fullmatch(r":\d+", display) and not os.environ.get("WAYLAND_DISPLAY")
                and re.fullmatch(r"/tmp/xvfb-run\.[a-zA-Z0-9]+/Xauthority", str(authority))
                and authority.resolve(strict=True) == authority, "isolated_display_required")
        meta = authority.lstat()
        require(stat.S_ISREG(meta.st_mode) and meta.st_uid == os.getuid() and not meta.st_mode & 0o077,
                "untrusted_xauthority")
        env.update(DISPLAY=display, XAUTHORITY=str(authority), XDG_SESSION_TYPE="x11", PATH="/usr/bin:/bin")
    return env


class Mcp:
    """One capture-mcp process, newline JSON-RPC over pipes, one outstanding request at a time."""

    def __init__(self, mcp, helper, root, *, x11=False):
        self.root = root
        self.seq = 0
        self.command = "launch"
        self.exit_code = None
        self.operation = None
        self.duration = 0.0
        self.diagnostics = []
        self._buffer = bytearray()
        self._io = threading.Lock()
        self._calls = threading.Lock()
        self._closed = False
        # No URL, session, source witness, fixture catalogue or test variable reaches the recorder.
        self.child = subprocess.Popen(
            [mcp.path, "--job-dir", str(root), "--helper", helper.path, "--launch-mode", "development"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0,
            cwd=str(root),
            env=_environment(x11),
            close_fds=True,
        )
        os.set_blocking(self.child.stdin.fileno(), False)
        self._reader = threading.Thread(target=self._read_diagnostics, daemon=True)
        self._reader.start()

    def _read_diagnostics(self):
        try:
            self.diagnostics = _classify(self.child.stderr)
        except (OSError, ValueError):
            self.diagnostics = ["unavailable"]

    def _send(self, message):
        data = json.dumps(message, allow_nan=False).encode() + b"\n"
        with self._io:
            require(not self._closed, "mcp_closed")
            try:
                written = os.write(self.child.stdin.fileno(), data)
            except OSError:
                raise RecordingRefused("mcp_write_failed") from None
        require(written == len(data), "mcp_write_failed")

    def _line(self, deadline):
        fd = self.child.stdout.fileno()
        while (end := self._buffer.find(b"\n")) < 0:
            remaining = deadline - time.monotonic()
            require(remaining > 0 and select.select([fd], [], [], remaining)[0], "mcp_timeout")
            chunk = os.read(fd, 65536)
            require(chunk, "mcp_closed")
            require(len(self._buffer) + len(chunk) <= MAX_LINE, "mcp_oversize")
            self._buffer.extend(chunk)
        line = bytes(self._buffer[:end])
        del self._buffer[: end + 1]
        return line

    def _request(self, method, params, timeout):
        with self._calls:
            self.seq += 1
            ident = self.seq
            self._send({"jsonrpc": "2.0", "id": ident, "method": method, "params": params})
            try:
                reply = _decode(self._line(time.monotonic() + timeout))
            except ValueError:
                raise RecordingRefused("mcp_malformed") from None
            require(
                isinstance(reply, dict) and reply.get("jsonrpc") == "2.0" and type(reply.get("id")) is int
                and reply["id"] == ident and ("result" in reply) != ("error" in reply),
                "mcp_out_of_sequence",
            )
            require("error" not in reply and isinstance(reply["result"], dict), "mcp_rpc_error")
            return reply["result"]

    def _tool(self, name, arguments, timeout):
        self.command = name
        result = self._request("tools/call", {"name": name, "arguments": arguments}, timeout)
        payload = result.get("structuredContent")
        require(isinstance(payload, dict) and type(result.get("isError")) is bool, "mcp_malformed")
        if result["isError"]:
            code = payload.get("code")
            raise RecordingRefused("mcp_" + code if code in _TOOL_ERRORS else "mcp_refused")
        return payload

    def open(self):
        self.command = "initialize"
        hello = self._request(
            "initialize",
            {"protocolVersion": PROTOCOL, "capabilities": {},
             "clientInfo": {"name": "footwork-operator", "version": "1"}},
            5,
        )
        server = hello.get("serverInfo")
        require(
            hello.get("protocolVersion") == PROTOCOL and isinstance(server, dict) and server.get("name") == SERVER,
            "mcp_incompatible",
        )
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        self.command = "tools/list"
        listed = self._request("tools/list", {}, 5).get("tools")
        require(
            isinstance(listed, list) and all(isinstance(t, dict) for t in listed)
            and {t.get("name") for t in listed} == TOOLS and len(listed) == len(TOOLS),
            "mcp_incompatible",
        )

    def select(self, scene):
        # A canonical decimal id string. capture-mcp refuses an id that also matches another title.
        ask = {"sceneName": "footwork-scratch", "inputName": "scratch-window", "window": str(scene.window_id)}
        preview = self._tool("obs-capture-window", {**ask, "apply": False}, 10)
        require(preview == {"selected": {"itemValue": scene.window_id}}, "window_mismatch")
        applied = self._tool("obs-capture-window", {**ask, "apply": True}, 15)
        require(applied == {"inputSettings": {"window": scene.window_id}}, "window_mismatch")

    def start(self):
        ack = self._tool("obs-take-start", {"maxDurationSeconds": LIMIT_S}, 20)
        operation = ack.get("operationId")
        require(set(ack) == {"operationId"} and isinstance(operation, str) and OPERATION.fullmatch(operation),
                "unexpected_start")
        self.operation = operation

    def check(self):
        status = self._tool("obs-take-status", {}, 2)
        take = status.get("take")
        require(isinstance(take, dict), "recording_interrupted")
        elapsed = take.get("durationSeconds")
        require(
            set(status) == {"state", "take"}
            and status["state"] == "recording"
            and take.get("running") is True
            and take.get("warnings") == [MONITORING]
            and take.get("stills") == []
            and take.get("blanks") == []
            and type(elapsed) in (int, float)
            and math.isfinite(elapsed)
            and self.duration <= elapsed <= LIMIT_S,
            "recording_interrupted",
        )
        self.duration = elapsed

    def finish(self):
        result = self._tool("obs-take-stop", {}, 15)
        take = result.get("take")
        require(
            result.get("operationId") == self.operation
            and result.get("stopConfirmed") is True
            and result.get("stopped") is True
            and result.get("state") == "stopped"
            and result.get("outputPath") == str(self.root / f"{self.operation}.mp4")
            and result.get("stopCause") == "requested"
            and result.get("stopOutcome") == "confirmed"
            and "finalizeError" not in result
            and result.get("warnings") == [MONITORING]
            and isinstance(take, dict)
            and take.get("warnings") == [MONITORING],
            "stop_unconfirmed",
        )
        return result

    def abort(self):
        # EOF is capture-mcp's client_eof shutdown: it stops the take and records that cause.
        with self._io:
            if not self._closed:
                self._closed = True
                with contextlib.suppress(OSError):
                    self.child.stdin.close()

    def close(self):
        try:
            self.abort()
            try:
                # capture-mcp's own ceiling is 5 s after the shutdown observation.
                self.exit_code = self.child.wait(timeout=7)
                require(self.exit_code == 0, "mcp_exit_failed")
            except subprocess.TimeoutExpired:
                self.child.kill()
                self.exit_code = self.child.wait()
                raise RecordingRefused("mcp_did_not_exit") from None
        finally:
            self.child.stdout.close()
            self._reader.join(timeout=0.25)


class OperatorRecording(Recording):
    """Recording plus the accepted take. The paths are set only on a clean exit."""

    operation_id = None
    output = None
    files = None
    marker = None
    seal = None


def _member(root, name, bound):
    path = root / name
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
    try:
        meta = os.fstat(fd)
        require(
            stat.S_ISREG(meta.st_mode) and meta.st_nlink == 1 and meta.st_uid == os.getuid() and meta.st_size > 0,
            "invalid_capture_file",
        )
        require(meta.st_size <= bound, "over_import_bound")
        chunks = []
        left = meta.st_size
        while chunk := os.read(fd, min(1 << 20, left + 1)):
            left -= len(chunk)
            require(left >= 0, "capture_file_changed")
            chunks.append(chunk)
        data = b"".join(chunks)
        require(len(data) == meta.st_size and _identity(os.fstat(fd)) == _identity(meta), "capture_file_changed")
    finally:
        os.close(fd)
    return meta, data


def _directory(root):
    meta = root.lstat()
    require(root.resolve(strict=True) == root and stat.S_ISDIR(meta.st_mode)
            and meta.st_uid == os.getuid() and not meta.st_mode & 0o077, "output_unsafe")
    return meta.st_dev, meta.st_ino


@dataclass(frozen=True)
class OperatorSeal:
    """In-process witness of the marker accepted at stop, independent of the job directory."""

    directory: tuple[int, int]
    marker: bytes

    def files(self, root):
        with _sanitize():
            require(_directory(root) == self.directory, "output_replaced")
            meta, marker = _member(root, MARKER, MAX_RECORD)
            require(not meta.st_mode & 0o077 and marker == self.marker, "marker_changed")
            accepted = _decode(marker)
            operation = accepted["operation_id"]
            require(accepted["schema"] == "footwork.operator-recording/1"
                    and OPERATION.fullmatch(operation), "marker_changed")
            names = {role: operation + suffix for role, suffix in SUFFIXES.items()}
            require(set(os.listdir(root)) == {*names.values(), MARKER}, "unexpected_files")
            for role, name in names.items():
                _, data = _member(root, name, MAX_VIDEO if role == "video" else MAX_RECORD)
                require(accepted["files"][role] == {
                    "name": name, "length": len(data), "sha256": hashlib.sha256(data).hexdigest(),
                }, "capture_file_changed")
            require(_directory(root) == self.directory, "output_replaced")
            return {role: root / name for role, name in names.items()}, {
                role: accepted["files"][role]["sha256"] for role in ("video", "capture", "frames")
            }


def _native_target(scene, frames):
    if not isinstance(scene, _X11Scene):
        return {"bundle_id": "com.google.Chrome", "window_id": scene.window_id}
    ratio = frames.get("timebase") or {}
    require(scene.window_class in _X11_CLASSES
            and type(scene.window_id) is int and scene.window_id > 0
            and ratio == {"num": 1, "den": 1} and all(type(v) is int for v in ratio.values())
            and scene.backing_scale == 1, "x11_capture_identity")
    pairs, rows = frames.get("clock_pairs"), frames.get("rows")
    require(isinstance(pairs, list) and len(pairs) >= 2 and isinstance(rows, list) and rows
            and all(isinstance(p, dict) and _positive(p.get("host_ticks"))
                    and _positive(p.get("wall_unix_ns")) for p in pairs)
            and all(a["host_ticks"] < b["host_ticks"] for a, b in itertools.pairwise(pairs))
            and all(isinstance(row, dict) and _positive(row.get("display_host_ticks"))
                    and pairs[0]["host_ticks"] <= row["display_host_ticks"] <= pairs[-1]["host_ticks"]
                    for row in rows), "x11_clock_evidence")
    return {"bundle_id": scene.window_class, "window_id": scene.window_id}


def verify_operator(root, scene, client, binaries):
    """Validate the original files in place. Returns the marker content."""
    op = client.operation
    names = {role: op + suffix for role, suffix in SUFFIXES.items()}
    require(set(os.listdir(root)) == set(names.values()), "unexpected_files")
    read = {role: _member(root, name, MAX_VIDEO if role == "video" else MAX_RECORD) for role, name in names.items()}
    media, video = read["video"]
    require(video[4:8] == b"ftyp", "invalid_media")
    try:
        capture, frames, take = (_decode(read[role][1]) for role in ("capture", "frames", "take"))
    except ValueError:
        raise RecordingRefused("invalid_capture_record") from None
    path = str(root / names["video"])
    x11 = isinstance(scene, _X11Scene)
    target = _native_target(scene, frames)
    plan = capture.get("prepared") or {}
    identity = capture["media_identity"]
    stop = capture["capture_stop_host_ticks"]
    require(
        capture["version"] == 1
        and capture["target"] == target
        and capture["path"] == path
        and capture["requested_path"] == names["video"]
        and identity["dev"] == media.st_dev
        and identity["ino"] == media.st_ino
        and capture["stop_reason"] == "requested"
        and capture.get("finalize_error") is None
        and _positive(stop)
        and _positive(capture["start_host_ticks"])
        and take["startHostTicks"] == capture["start_host_ticks"] <= capture["stop_host_ticks"] <= stop
        and capture["launch_mode"]["mode"] == "development"
        and plan.get("cursor") is True
        and plan.get("canvas") == CANVAS
        and plan.get("fps") == FPS
        and _finite(plan.get("refresh_hz"))
        and _finite(plan.get("scale"))
        and math.isclose(plan["scale"] * scene.backing_scale, _fit(scene), abs_tol=1e-6),
        "capture_mismatch",
    )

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
        and math.isclose(scale, plan["scale"], rel_tol=0.005),
        "unexpected_capture_settings",
    )
    _frames(frames, capture["frame_counts"], stop)
    helper_pid = take.get("helperPid")
    require(
        take.get("version") == 1
        and take.get("stopCause") == "requested"
        and take.get("finalizedBy") == "server"
        and take.get("clockEvidence") == "helper_start_host_ticks"
        and take.get("marks") == []
        and take.get("chapters") == []
        and take.get("events") == []
        and take.get("warnings") == [MONITORING]
        and take.get("sourceReceipts") == []
        and type(helper_pid) is int
        and helper_pid > 0
        and operator_records_ok(target, op, capture, frames, take),
        "take_record_mismatch",
    )
    for binary in binaries:
        binary.recheck()
    x, y, w, h = scene.window
    a, b, _, _ = scene.content
    fit = _fit(scene)
    ox, oy = (CANVAS["width"] - w * fit) / 2, (CANVAS["height"] - h * fit) / 2
    if x11:
        # The native YUV420p scaler aligns both dimensions and the padding to even pixels.
        def padding(extent, side):
            output = min(extent, max(2, int(side * fit + 0.5))) & ~1
            return ((extent - output) // 2) & ~1

        ox, oy = padding(CANVAS["width"], w), padding(CANVAS["height"], h)
    return {
        "schema": "footwork.operator-recording/1",
        "operation_id": op,
        "files": {
            role: {"name": names[role], "sha256": hashlib.sha256(data).hexdigest(), "length": len(data)}
            for role, (_, data) in read.items()
        },
        "recorder": [{"name": b.name, "sha256": b.sha256} for b in binaries],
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
        "clock": "CLOCK_MONOTONIC" if x11 else "mach_absolute_time",
        "timebase": frames["timebase"],
        "frames": len(frames["rows"]),
        "cursor_decode": "unassessed",
        "fixture_effect": "unassessed",
        "registration": "unassessed",
    }


@contextlib.contextmanager
def record_operator(*, session, url, output, helper, mcp):
    """Record one approved live scratch window through DemoGeek's capture-mcp.

    Same contract as record_scratch: the same environment as the filmed session, a new leaf,
    and action failures raised out of the block. `mcp` and `helper` are the locally built
    `capture-mcp` and `capture-helper` executables. There is no option that relaxes a check.
    """
    with _sanitize():
        guard = Guard(session, url)
    with _record_guarded(guard=guard, output=output, helper=helper, mcp=mcp) as recording:
        yield recording


@contextlib.contextmanager
def _record_guarded(*, guard, output, helper, mcp):
    with _sanitize():
        scene = guard.check(opening=True)
        binaries = (_Binary(mcp, "capture-mcp"), _Binary(helper, "capture-helper"))
        root = _fresh(output)
        directory = _directory(root)
        client = Mcp(binaries[0], binaries[1], root, x11=isinstance(scene, _X11Scene))
    try:
        with _sanitize():
            client.open()
            guard.check(opening=True)
            client.select(scene)
            guard.check(opening=True)
            client.start()
            recording = OperatorRecording(guard, client)
        with recording.monitor():
            yield recording
        with _sanitize():
            client.finish()
            guard.check()
    except BaseException as primary:
        shutdown = None
        try:
            with _sanitize():
                client.close()
        except RecordingRefused as secondary:
            shutdown = str(secondary)
        if isinstance(primary, RecordingRefused):
            primary.recorder = {"command": client.command, "exit": client.exit_code, "close": shutdown}
            if client.diagnostics:
                primary.recorder["issues"] = client.diagnostics
        raise
    else:
        with _sanitize():
            client.close()
    with _sanitize():
        require(_directory(root) == directory, "output_replaced")
        accepted = verify_operator(root, scene, client, binaries)
        require(_directory(root) == directory, "output_replaced")
        marker = (json.dumps(accepted, sort_keys=True, allow_nan=False) + "\n").encode()
        fd = os.open(root / MARKER, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "wb") as file:
            file.write(marker)
        recording.seal = OperatorSeal(directory, marker)
    recording.operation_id = client.operation
    recording.output = root
    recording.files = {role: root / entry["name"] for role, entry in accepted["files"].items()}
    recording.marker = root / MARKER
