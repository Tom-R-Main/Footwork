"""Offline tests for the bounded opt-in isolated X11 window geometry helper (LXGC1)."""

from __future__ import annotations

import contextvars
import ctypes
import hashlib
import json
import os
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from jevdual import coordination, linux_ax, linux_filmed, linux_guards, linux_pointer, linux_x11
from jevdual import linux_x11_helper as x11_helper
from jevdual.ax import AXError, Frame
from jevdual.filmed import Filmed

_LINUX_X11_PATH = Path(linux_x11.__file__).resolve()


def _write_standin_script(tmp_path: Path, name: str, body: str) -> Path:
    path = tmp_path / name
    path.write_text(body, encoding="utf-8")
    return path


def _make_script_launcher(script: Path, *, extra_args: tuple[str, ...] = (), capture_env: list[dict[str, str]] | None = None):
    def launch(env: dict[str, str], reader_fd: int, writer_fd: int) -> subprocess.Popen[bytes]:
        if capture_env is not None:
            capture_env.append(dict(env))
        return subprocess.Popen(
            [sys.executable, "-I", str(script), *extra_args, str(reader_fd), str(writer_fd)],
            env=dict(env),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            pass_fds=(reader_fd, writer_fd),
            close_fds=True,
            start_new_session=True,
        )

    return launch


def _build_dynamic_standin(tmp_path: Path, state_file: Path) -> Path:
    """Isolated python -I stand-in that reuses real linux_x11._serve with live file-backed state."""
    return _write_standin_script(
        tmp_path,
        "standin_x11.py",
        f"""
import hashlib
import importlib.util
import json
import os
import sys
import time
from pathlib import Path

spec = importlib.util.spec_from_file_location("_linux_x11_standalone", {str(_LINUX_X11_PATH)!r})
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

state_path = Path({str(state_file)!r})
call_index = 0

def query_fn(pid: int, window_id: int, *, writer: bool = False) -> dict:
    global call_index
    call_index += 1
    cfg = json.loads(state_path.read_text(encoding="utf-8"))
    if cfg.get("record_env_path"):
        Path(cfg["record_env_path"]).write_text(
            json.dumps(sorted(os.environ.keys())), encoding="utf-8"
        )
    sleep_s = float(cfg.get("sleep_s", 0.0))
    if sleep_s > 0:
        time.sleep(sleep_s)
    if cfg.get("error"):
        raise mod.ProbeError(cfg["error"], cfg.get("error_detail", "untrusted detail"))
    if cfg.get("expected_pid") is not None and pid != cfg["expected_pid"]:
        raise mod.ProbeError("lost_identity", "pid mismatch")
    if cfg.get("expected_window_id") is not None and window_id != cfg["expected_window_id"]:
        raise mod.ProbeError("window_missing", "window mismatch")
    dx = int(cfg.get("dx_per_call", 0)) * (call_index - 1)
    x, y, w, h = cfg["client"]
    id_x = (pid % 10) if cfg.get("id_offset") else 0
    id_y = (window_id % 10) if cfg.get("id_offset") else 0
    report = {{
        "schema_version": 1,
        "client": [x + dx + id_x, y + id_y, w, h],
        "frame_extents": cfg.get("frame_extents"),
    }}
    if writer:
        if not cfg.get("writer_active", True):
            raise mod.ProbeError("lost_identity", "Writer is not the active X11 window")
        title = cfg.get("writer_title", "Draft.odt").encode("utf-8")
        report["writer_title_digest"] = hashlib.sha256(title).hexdigest()
    return report

rfd, wfd = int(sys.argv[1]), int(sys.argv[2])
raise SystemExit(mod._serve(rfd, wfd, query_fn=query_fn))
""",
    )


def _write_state(path: Path, **fields) -> None:
    payload = {
        "client": [100, 80, 1200, 900],
        "frame_extents": [2, 2, 30, 2],
        "dx_per_call": 0,
        "writer_active": True,
        "writer_title": "Draft.odt — LibreOffice Writer",
        **fields,
    }
    path.write_text(json.dumps(payload), encoding="utf-8")


def _active_claim(revoked: list[bool]):
    class _FakeClaim:
        def check(self) -> None:
            if revoked[0]:
                raise coordination.CoordinationError("claim revoked")

    return _FakeClaim()


def test_default_not_opted_in_preserves_oneshot_behavior(monkeypatch):
    calls = []
    monkeypatch.setenv("DISPLAY", ":99")
    monkeypatch.setenv("HOME", "/example-home")
    monkeypatch.setenv("XAUTHORITY", "/example-auth")

    def fake_run(args, **kwargs):
        calls.append((args, kwargs))
        return SimpleNamespace(
            returncode=0,
            stdout=json.dumps({"schema_version": 1, "client": [10, 20, 300, 200], "frame_extents": None}),
        )

    monkeypatch.setattr(linux_ax.subprocess, "run", fake_run)
    assert x11_helper.active_helper() is None

    geo1 = linux_ax._x11_window(42, 123)
    with linux_ax.x11_window_context(enabled=False) as ctx:
        assert ctx is None
        assert x11_helper.active_helper() is None
        geo2 = linux_ax._x11_window(42, 123)

    assert geo1 == geo2 == linux_ax.WindowGeometry(Frame(10, 20, 300, 200))
    assert len(calls) == 2
    for args, kwargs in calls:
        assert args[:2] == [sys.executable, "-I"]
        assert Path(args[2]).name == "linux_x11.py"
        assert kwargs["timeout"] == 3


def test_opt_in_reuses_one_isolated_child_with_fresh_geometry_and_no_caller_xlib(tmp_path, monkeypatch):
    state_file = tmp_path / "state.json"
    env_file = tmp_path / "child_env.json"
    _write_state(state_file, client=[100, 80, 640, 480], dx_per_call=7, record_env_path=str(env_file))
    script = _build_dynamic_standin(tmp_path, state_file)

    monkeypatch.setenv("DISPLAY", ":99")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XAUTHORITY", str(tmp_path / "xauth"))
    monkeypatch.setenv("LD_PRELOAD", "/must-not-pass.so")
    monkeypatch.setenv("SECRET_TOKEN", "do-not-leak")
    monkeypatch.setenv("FOOTWORK_PRIVATE", "1")
    monkeypatch.setattr(
        linux_ax.subprocess,
        "run",
        lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("one-shot subprocess.run must not be called")),
    )
    monkeypatch.setattr(
        ctypes,
        "CDLL",
        lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("caller must never load libX11")),
    )

    launcher = _make_script_launcher(script)
    with x11_helper.X11WindowHelper(_launcher=launcher) as helper:
        assert helper.spawn_count == 0
        seen = [linux_ax._x11_window(40, 120) for _ in range(12)]
        assert helper.spawn_count == 1
        assert helper.request_count == 12
        assert helper.fallback_count == 0
        assert helper.alive is True

        # Every read observed fresh changing geometry (no stale geometry cache).
        assert [g.client.x for g in seen] == [100 + 7 * i for i in range(12)]
        assert all(g.decorated == Frame(g.client.x - 2, g.client.y - 30, 644, 512) for g in seen)

        # Writer mode on the same helper returns exact digest, then typed refusal keeps helper healthy.
        writer_geo = linux_ax._x11_window(40, 120, writer=True)
        expected_digest = hashlib.sha256("Draft.odt — LibreOffice Writer".encode()).hexdigest()
        assert writer_geo.writer_title_digest == expected_digest

        _write_state(state_file, writer_active=False)
        with pytest.raises(AXError) as refused:
            linux_ax._x11_window(40, 120, writer=True)
        assert refused.value.reason == "lost_identity"
        assert helper.alive is True
        assert helper.broken is False

        # Subsequent live read still works on the same single child.
        _write_state(state_file, client=[500, 300, 800, 600], frame_extents=None)
        after = linux_ax._x11_window(40, 120)
        assert after == linux_ax.WindowGeometry(Frame(500, 300, 800, 600))
        assert helper.spawn_count == 1

    # Context exit cleanly closes and reaps the child.
    assert x11_helper.active_helper() is None
    assert helper.closed is True
    assert helper.alive is False
    # Verify child only received the allowlisted X11 environment variables.
    child_env_keys = set(json.loads(env_file.read_text(encoding="utf-8")))
    assert child_env_keys <= {"DISPLAY", "HOME", "XAUTHORITY", "__CF_USER_TEXT_ENCODING", "LC_CTYPE"}
    assert "LD_PRELOAD" not in child_env_keys
    assert "SECRET_TOKEN" not in child_env_keys
    assert "FOOTWORK_PRIVATE" not in child_env_keys


def test_unmodified_linux_filmed_uses_opt_in_helper_and_detects_live_changes(tmp_path, monkeypatch):
    state_file = tmp_path / "state.json"
    _write_state(state_file, client=[100, 80, 1200, 900], frame_extents=[2, 2, 30, 2])
    script = _build_dynamic_standin(tmp_path, state_file)

    monkeypatch.setenv("DISPLAY", ":99")
    monkeypatch.setattr(linux_pointer, "hyprland_socket_path", lambda: None)
    monkeypatch.setattr(linux_ax, "_process_start", lambda pid: f"start-{pid}")
    monkeypatch.setattr(linux_guards, "x11_display_socket_status", lambda: {"reachable": True})
    monkeypatch.setattr(
        linux_x11,
        "query_scene_state",
        lambda pid, wid: {"viewable": True, "is_active": True, "on_active_desktop": True, "window_desktop": 0, "app_class": "chromium"},
    )
    display = linux_pointer.LogicalDisplay(0, "screen", 0.0, 0.0, 1920.0, 1080.0, 1.0, 1920, 1080)
    monkeypatch.setattr(linux_pointer, "x11_display_geometry", lambda: [display])
    monkeypatch.setattr(
        linux_ax.subprocess,
        "run",
        lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("one-shot subprocess.run must not run")),
    )

    launcher = _make_script_launcher(script)
    with x11_helper.X11WindowHelper(_launcher=launcher) as helper:
        geo = linux_filmed.resolve_linux_filmed_geometry(
            500,
            0x200000,
            mode="native",
            stability_poll_s=0.0,
            sleep_fn=lambda _s: None,
        )
        assert geo.window == (98.0, 50.0, 1204.0, 932.0)
        assert geo.content == (100.0, 80.0, 1200.0, 900.0)
        assert helper.spawn_count == 1
        assert helper.request_count == 2

        filmed = Filmed(
            window=geo.window,
            content=geo.content,
            linux_scene={"basis": geo.basis, "process_start": geo.process_start, "x11_desktop": 0},
        )
        assert linux_filmed.linux_filmed_scene_change(500, 0x200000, filmed) is None
        assert helper.spawn_count == 1
        assert helper.request_count == 3

        # Live window move is immediately detected (no stale geometry).
        _write_state(state_file, client=[140, 80, 1200, 900], frame_extents=[2, 2, 30, 2])
        moved = linux_filmed.linux_filmed_scene_change(500, 0x200000, filmed)
        assert moved is not None and moved.startswith("linux_scene_changed:")

        # PID ownership loss is preserved as typed refusal.
        _write_state(state_file, expected_pid=999)
        lost = linux_filmed.linux_filmed_scene_change(500, 0x200000, filmed)
        assert lost is not None and lost.startswith("linux_window_identity_lost:")

        # Missing window is preserved as typed refusal.
        _write_state(state_file, error="window_missing")
        missing = linux_filmed.linux_filmed_scene_change(500, 0x200000, filmed)
        assert missing is not None and missing.startswith("linux_window_missing:")
        assert helper.spawn_count == 1
        assert helper.request_count == 6


def test_warm_worker_fresh_contextvars_and_coordination_cancellation(tmp_path, monkeypatch):
    state_file = tmp_path / "state.json"
    _write_state(state_file, client=[10, 20, 400, 300], frame_extents=None)
    script = _build_dynamic_standin(tmp_path, state_file)
    monkeypatch.setenv("DISPLAY", ":99")

    launcher = _make_script_launcher(script)
    with x11_helper.X11WindowHelper(_launcher=launcher) as helper:
        # Matches _warm_worker.py: each command runs inside a brand-new contextvars.Context().
        for _ in range(4):
            geo = contextvars.Context().run(linux_ax._x11_window, 40, 120)
            assert geo.client == Frame(10, 20, 400, 300)
        assert helper.spawn_count == 1
        assert helper.request_count == 4

        # Revoked coordination claim inside fresh Context() refuses BEFORE sending anything.
        def run_revoked():
            revoked = [True]
            token = coordination._CURRENT.set(_active_claim(revoked))
            try:
                linux_ax._x11_window(40, 120)
            finally:
                coordination._CURRENT.reset(token)

        with pytest.raises(coordination.CoordinationError):
            contextvars.Context().run(run_revoked)
        assert helper.request_count == 4
        assert helper.alive is True


def test_midflight_coordination_cancellation_aborts_stalled_helper_promptly(tmp_path, monkeypatch):
    state_file = tmp_path / "state.json"
    _write_state(state_file, client=[10, 20, 400, 300], frame_extents=None, sleep_s=5.0)
    script = _build_dynamic_standin(tmp_path, state_file)
    monkeypatch.setenv("DISPLAY", ":99")

    revoked = [False]
    timer = threading.Timer(0.12, lambda: revoked.__setitem__(0, True))
    token = coordination._CURRENT.set(_active_claim(revoked))
    launcher = _make_script_launcher(script)
    try:
        with x11_helper.X11WindowHelper(timeout_s=3.0, _launcher=launcher) as helper:
            started = time.monotonic()
            timer.start()
            with pytest.raises(coordination.CoordinationError):
                linux_ax._x11_window(40, 120)
            elapsed = time.monotonic() - started
            assert elapsed < 1.0
            assert helper.broken is True
            assert helper.alive is False
    finally:
        timer.cancel()
        coordination._CURRENT.reset(token)


def test_concurrent_threads_serialize_cleanly_over_one_helper(tmp_path, monkeypatch):
    state_file = tmp_path / "state.json"
    _write_state(state_file, client=[100, 200, 500, 400], frame_extents=None, id_offset=True)
    script = _build_dynamic_standin(tmp_path, state_file)
    monkeypatch.setenv("DISPLAY", ":99")

    launcher = _make_script_launcher(script)
    with x11_helper.X11WindowHelper(_launcher=launcher) as helper:
        def worker(worker_id: int) -> list[int]:
            pid = 40 + worker_id
            wid = 120 + worker_id
            xs = []
            for _ in range(8):
                geo = linux_ax._x11_window(pid, wid)
                assert geo.client.x == 100 + (pid % 10)
                assert geo.client.y == 200 + (wid % 10)
                xs.append(geo.client.x)
            return xs

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(worker, range(4)))

        assert all(len(row) == 8 for row in results)
        assert helper.spawn_count == 1
        assert helper.request_count == 32
        assert helper.fallback_count == 0


def test_environment_drift_retires_helper_and_uses_live_oneshot(tmp_path, monkeypatch):
    state_file = tmp_path / "state.json"
    _write_state(state_file, client=[10, 20, 300, 200], frame_extents=None)
    script = _build_dynamic_standin(tmp_path, state_file)
    monkeypatch.setenv("DISPLAY", ":99")
    monkeypatch.setenv("XAUTHORITY", "/auth-1")

    oneshot_envs = []

    def fake_run(args, **kwargs):
        oneshot_envs.append(dict(kwargs["env"]))
        return SimpleNamespace(
            returncode=0,
            stdout=json.dumps({"schema_version": 1, "client": [99, 88, 777, 666], "frame_extents": None}),
        )

    monkeypatch.setattr(linux_ax.subprocess, "run", fake_run)
    launcher = _make_script_launcher(script)

    with x11_helper.X11WindowHelper(_launcher=launcher) as helper:
        first = linux_ax._x11_window(40, 120)
        assert first.client == Frame(10, 20, 300, 200)
        assert helper.spawn_count == 1

        # Unrelated env var change does not retire the helper.
        monkeypatch.setenv("UNRELATED_VAR", "ok")
        second = linux_ax._x11_window(40, 120)
        assert second.client == Frame(10, 20, 300, 200)
        assert helper.fallback_count == 0

        # X11 auth/display drift immediately retires the helper and falls back to live one-shot.
        monkeypatch.setenv("DISPLAY", ":100")
        drifted = linux_ax._x11_window(40, 120)
        assert drifted.client == Frame(99, 88, 777, 666)
        assert helper.retired is True
        assert helper.alive is False
        assert helper.spawn_count == 1
        assert helper.fallback_count == 1
        assert oneshot_envs[-1]["DISPLAY"] == ":100"

        # Direct query_raw fails closed on drifted/retired helper.
        with pytest.raises(AXError) as direct:
            helper.query_raw(40, 120)
        assert direct.value.reason == "x11_unavailable"


def test_timeout_kills_helper_raises_typed_error_and_never_respawns(tmp_path, monkeypatch):
    state_file = tmp_path / "state.json"
    _write_state(state_file, client=[10, 20, 300, 200], frame_extents=None, sleep_s=5.0)
    script = _build_dynamic_standin(tmp_path, state_file)
    monkeypatch.setenv("DISPLAY", ":99")

    oneshot_calls = []

    def fake_run(args, **kwargs):
        oneshot_calls.append(args)
        return SimpleNamespace(
            returncode=0,
            stdout=json.dumps({"schema_version": 1, "client": [1, 2, 3, 4], "frame_extents": None}),
        )

    monkeypatch.setattr(linux_ax.subprocess, "run", fake_run)
    launcher = _make_script_launcher(script)

    with x11_helper.X11WindowHelper(timeout_s=0.2, _launcher=launcher) as helper:
        with pytest.raises(AXError) as timed_out:
            linux_ax._x11_window(40, 120)
        assert timed_out.value.reason == "x11_timeout"
        assert helper.broken is True
        assert helper.alive is False
        assert helper.spawn_count == 1
        assert oneshot_calls == []  # Never retried the timed-out query!

        # Subsequent call falls back to one-shot rather than respawning a broken helper.
        fallback = linux_ax._x11_window(40, 120)
        assert fallback.client == Frame(1, 2, 3, 4)
        assert helper.spawn_count == 1
        assert helper.fallback_count == 1


@pytest.mark.parametrize(
    ("fault", "expected_reason"),
    [
        ("wrong_seq", "geometry_unavailable"),
        ("wrong_nonce", "geometry_unavailable"),
        ("oversize", "geometry_unavailable"),
        ("duplicate_key", "geometry_unavailable"),
        ("trailing_frame", "geometry_unavailable"),
        ("unsolicited", "geometry_unavailable"),
        ("crash_eof", "x11_unavailable"),
        ("bad_report_fields", "geometry_unavailable"),
        ("bad_extents", "geometry_unavailable"),
        ("unknown_error_code", "geometry_unavailable"),
        ("bad_writer_digest", "geometry_unavailable"),
    ],
)
def test_adversarial_helper_faults_fail_closed_and_retire_child(tmp_path, monkeypatch, fault, expected_reason):
    script = _write_standin_script(
        tmp_path,
        f"fault_{fault}.py",
        """
import json
import os
import sys
import time

fault = sys.argv[1]
rfd, wfd = int(sys.argv[2]), int(sys.argv[3])
req_stream = os.fdopen(rfd, "rb")
resp_stream = os.fdopen(wfd, "wb")

def send(obj):
    data = json.dumps(obj, separators=(",", ":"), sort_keys=True).encode("ascii") + b"\\n"
    resp_stream.write(data)
    resp_stream.flush()

if fault == "unsolicited":
    resp_stream.write(b"noise\\n")
    resp_stream.flush()
    time.sleep(2.0)
    raise SystemExit(0)

raw = req_stream.readline(4096)
req = json.loads(raw.decode("ascii"))
seq, nonce = req["seq"], req["nonce"]
good_report = {"schema_version": 1, "client": [10, 20, 300, 200], "frame_extents": None}

if fault == "wrong_seq":
    send({"schema_version": 1, "seq": seq + 1, "nonce": nonce, "ok": True, "report": good_report})
elif fault == "wrong_nonce":
    send({"schema_version": 1, "seq": seq, "nonce": "0" * 32, "ok": True, "report": good_report})
elif fault == "oversize":
    resp_stream.write(b"{" + b"a" * 5000 + b"}\\n")
    resp_stream.flush()
elif fault == "duplicate_key":
    line = f'{{"nonce":"{nonce}","ok":true,"ok":true,"report":{{"client":[1,2,3,4],"frame_extents":null,"schema_version":1}},"schema_version":1,"seq":{seq}}}\\n'
    resp_stream.write(line.encode("ascii"))
    resp_stream.flush()
elif fault == "trailing_frame":
    one = json.dumps({"schema_version": 1, "seq": seq, "nonce": nonce, "ok": True, "report": good_report}, separators=(",", ":"), sort_keys=True).encode("ascii") + b"\\n"
    resp_stream.write(one + one)
    resp_stream.flush()
elif fault == "crash_eof":
    os._exit(2)
elif fault == "bad_report_fields":
    send({"schema_version": 1, "seq": seq, "nonce": nonce, "ok": True, "report": {"schema_version": 1, "client": [10, 20, 300, 200]}})
elif fault == "bad_extents":
    send({"schema_version": 1, "seq": seq, "nonce": nonce, "ok": True, "report": {"schema_version": 1, "client": [10, 20, 300, 200], "frame_extents": [1, 1, 70000, 5]}})
elif fault == "unknown_error_code":
    send({"schema_version": 1, "seq": seq, "nonce": nonce, "ok": False, "report": {"schema_version": 1, "error": {"code": "invented", "message": "secret-detail"}}})
elif fault == "bad_writer_digest":
    send({"schema_version": 1, "seq": seq, "nonce": nonce, "ok": True, "report": {"schema_version": 1, "client": [10, 20, 300, 200], "frame_extents": None, "writer_title_digest": "NOT-HEX"}})

time.sleep(2.0)
""",
    )
    monkeypatch.setenv("DISPLAY", ":99")
    monkeypatch.setattr(
        linux_ax.subprocess,
        "run",
        lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("failed helper query must not silently retry")),
    )
    launcher = _make_script_launcher(script, extra_args=(fault,))
    with x11_helper.X11WindowHelper(timeout_s=1.0, _launcher=launcher) as helper:
        with pytest.raises(AXError) as err:
            linux_ax._x11_window(42, 123, writer=(fault == "bad_writer_digest"))
        assert err.value.reason == expected_reason
        assert "secret-detail" not in str(err.value)
        assert helper.broken is True
        assert helper.alive is False


def test_max_requests_retires_helper_cleanly_and_falls_back(tmp_path, monkeypatch):
    state_file = tmp_path / "state.json"
    _write_state(state_file, client=[10, 20, 300, 200], frame_extents=None)
    script = _build_dynamic_standin(tmp_path, state_file)
    monkeypatch.setenv("DISPLAY", ":99")

    oneshot_count = [0]

    def fake_run(args, **kwargs):
        oneshot_count[0] += 1
        return SimpleNamespace(
            returncode=0,
            stdout=json.dumps({"schema_version": 1, "client": [5, 6, 70, 80], "frame_extents": None}),
        )

    monkeypatch.setattr(linux_ax.subprocess, "run", fake_run)
    launcher = _make_script_launcher(script)

    with x11_helper.X11WindowHelper(max_requests=2, _launcher=launcher) as helper:
        assert linux_ax._x11_window(40, 120).client == Frame(10, 20, 300, 200)
        assert helper.alive is True
        assert helper.retired is False

        assert linux_ax._x11_window(40, 120).client == Frame(10, 20, 300, 200)
        assert helper.retired is True
        assert helper.alive is False
        assert helper.request_count == 2

        assert linux_ax._x11_window(40, 120).client == Frame(5, 6, 70, 80)
        assert helper.spawn_count == 1
        assert helper.fallback_count == 1
        assert oneshot_count[0] == 1


def test_nested_contexts_close_idempotency_and_validation_guards(tmp_path, monkeypatch):
    state_file = tmp_path / "state.json"
    _write_state(state_file, client=[10, 20, 300, 200], frame_extents=None)
    script = _build_dynamic_standin(tmp_path, state_file)
    monkeypatch.setenv("DISPLAY", ":99")

    # Invalid constructor arguments fail closed.
    for kwargs in (
        {"timeout_s": 0},
        {"timeout_s": -1.0},
        {"timeout_s": True},
        {"timeout_s": float("nan")},
        {"timeout_s": 999.0},
        {"max_requests": 0},
        {"max_requests": True},
        {"eager": 1},
    ):
        with pytest.raises(ValueError):
            x11_helper.X11WindowHelper(**kwargs)

    with pytest.raises(ValueError), x11_helper.x11_window_context(enabled=1):  # type: ignore[arg-type]
        pass

    launcher = _make_script_launcher(script)
    outer = x11_helper.X11WindowHelper(eager=True, _launcher=launcher)
    inner = x11_helper.X11WindowHelper(_launcher=launcher)
    with outer:
        assert outer.spawn_count == 1 and outer.alive is True
        assert x11_helper.active_helper() is outer
        with pytest.raises(RuntimeError), outer:
            pass
        with inner:
            assert x11_helper.active_helper() is inner
            assert linux_ax._x11_window(40, 120).client == Frame(10, 20, 300, 200)
            assert inner.spawn_count == 1
        assert inner.closed is True and inner.alive is False
        assert x11_helper.active_helper() is outer
        # Invalid PID/window rejected before touching helper.
        for bad_pid, bad_wid in ((0, 120), (-1, 120), (True, 120), (40, 0), (40, 2**32), (40, False)):
            with pytest.raises(AXError) as bad:
                linux_ax._x11_window(bad_pid, bad_wid)
            assert bad.value.reason == "window_missing"
        assert outer.request_count == 0
    assert outer.closed is True and outer.alive is False
    outer.close()  # idempotent
    assert x11_helper.active_helper() is None
    with pytest.raises(RuntimeError), outer:
        pass
    with pytest.raises(AXError) as closed_err:
        outer.query_raw(40, 120)
    assert closed_err.value.reason == "x11_unavailable"


def test_real_linux_x11_serve_standalone_and_invalid_display(tmp_path, monkeypatch):
    # Invalid or missing DISPLAY refuses without spawning a helper.
    monkeypatch.delenv("DISPLAY", raising=False)
    with x11_helper.x11_window_context() as helper:
        assert helper is not None
        with pytest.raises(AXError) as err:
            linux_ax._x11_window(42, 123)
        assert err.value.reason == "x11_unavailable"
        assert helper.spawn_count == 0

    # Eager startup with bad DISPLAY leaves no dangling active context.
    with pytest.raises(AXError) as eager_err, x11_helper.x11_window_context(eager=True):
        pass
    assert eager_err.value.reason == "x11_unavailable"
    assert x11_helper.active_helper() is None

    # Copy linux_x11.py standalone and run real python -I -S --serve over anonymous pipes.
    standalone = tmp_path / "linux_x11.py"
    standalone.write_bytes(_LINUX_X11_PATH.read_bytes())

    def standalone_launcher(env: dict[str, str], reader_fd: int, writer_fd: int) -> subprocess.Popen[bytes]:
        return subprocess.Popen(
            [sys.executable, "-I", "-S", str(standalone), "--serve", str(reader_fd), str(writer_fd)],
            env=dict(env),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            pass_fds=(reader_fd, writer_fd),
            close_fds=True,
            start_new_session=True,
        )

    monkeypatch.setenv("DISPLAY", ":99")
    with x11_helper.X11WindowHelper(_launcher=standalone_launcher) as helper:
        # On a host without a live :99 X server / libX11, real --serve stays healthy across typed refusals.
        for _ in range(3):
            with pytest.raises(AXError) as err:
                linux_ax._x11_window(42, 123)
            assert err.value.reason == "x11_unavailable"
        assert helper.spawn_count == 1
        assert helper.request_count == 3
        assert helper.alive is True
        assert helper.broken is False
    assert helper.alive is False


def test_real_linux_x11_serve_rejects_bad_fds_and_bad_frames(tmp_path):
    # Bad fd arguments fail closed with nonzero exit and empty stdout/stderr.
    for argv in (
        ["--serve", "notint", "4"],
        ["--serve", "0", "1"],
        ["--serve", "3", "3"],
    ):
        res = subprocess.run(
            [sys.executable, "-I", "-S", str(_LINUX_X11_PATH), *argv],
            env={},
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        assert res.returncode == 1
        assert res.stdout == "" and res.stderr == ""

    # Non-FIFO file descriptors are refused.
    reg1 = (tmp_path / "r1").open("w+b")
    reg2 = (tmp_path / "r2").open("w+b")
    try:
        res = subprocess.run(
            [sys.executable, "-I", "-S", str(_LINUX_X11_PATH), "--serve", str(reg1.fileno()), str(reg2.fileno())],
            env={},
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            pass_fds=(reg1.fileno(), reg2.fileno()),
            timeout=3,
            check=False,
        )
        assert res.returncode == 1
    finally:
        reg1.close()
        reg2.close()

    # Real --serve rejects malformed request frames (bad seq / bad nonce / truncated) with exit 1.
    for bad_payload in (
        b"not json\n",
        b'{"nonce":"' + b"a" * 32 + b'","pid":42,"schema_version":1,"seq":2,"window_id":123,"writer":false}\n',
        b'{"nonce":"short","pid":42,"schema_version":1,"seq":1,"window_id":123,"writer":false}\n',
        b'{"nonce":"' + b"a" * 32 + b'","pid":42,"schema_version":1,"seq":1,"window_id":123,"writer":false}',
    ):
        c_read, p_write = os.pipe()
        p_read, c_write = os.pipe()
        try:
            proc = subprocess.Popen(
                [sys.executable, "-I", "-S", str(_LINUX_X11_PATH), "--serve", str(c_read), str(c_write)],
                env={"DISPLAY": ":99"},
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                pass_fds=(c_read, c_write),
                close_fds=True,
            )
            os.close(c_read)
            os.close(c_write)
            c_read = c_write = -1
            os.write(p_write, bad_payload)
            os.close(p_write)
            p_write = -1
            assert proc.wait(timeout=3) == 1
        finally:
            for fd in (c_read, p_write, p_read, c_write):
                if fd >= 0:
                    os.close(fd)


def test_linux_x11_serve_loads_libx11_once_and_queries_fresh_display_per_request(monkeypatch):
    monkeypatch.setenv("DISPLAY", ":99")
    lib = Mock()
    cdll_calls = []

    def fake_cdll(name: str):
        cdll_calls.append(name)
        return lib

    monkeypatch.setattr(linux_x11.ctypes, "CDLL", fake_cdll)
    lib.XOpenDisplay.return_value = 1
    state = {"x": 10, "pid": 42, "title": b"Doc.odt", "active": 123}

    def geometry(_, xid, root, x, y, w, h, border, depth):
        root._obj.value, w._obj.value, h._obj.value = 2, 700, 500
        return 1

    def translate(_, xid, root, src_x, src_y, dst_x, dst_y, child):
        dst_x._obj.value, dst_y._obj.value = state["x"], 25
        return 1

    lib.XGetGeometry.side_effect = geometry
    lib.XTranslateCoordinates.side_effect = translate
    lib.XInternAtom.side_effect = lambda _, name, only_existing: 99 if name == b"UTF8_STRING" else name
    buffers = []

    def read_prop(_, xid, name, offset, size, delete, atom, actual, kind, n, remaining, data):
        actual._obj.value = atom
        if name == b"_NET_WM_NAME":
            buf = ctypes.create_string_buffer(state["title"])
            kind._obj.value, n._obj.value = 8, len(state["title"])
            remaining._obj.value = 0
        else:
            if name == b"_NET_ACTIVE_WINDOW":
                values = (state["active"],)
            else:
                values = {b"_NET_WM_PID": (state["pid"],), b"_NET_FRAME_EXTENTS": (1, 1, 20, 5)}[name]
            buf = (ctypes.c_ulong * len(values))(*values)
            kind._obj.value, n._obj.value = 32, len(values)
        buffers.append(buf)
        data._obj.value = ctypes.addressof(buf)
        return 0

    lib.XGetWindowProperty.side_effect = read_prop

    c_read, p_write = os.pipe()
    p_read, c_write = os.pipe()
    result_code: list[int] = []
    server = threading.Thread(target=lambda: result_code.append(linux_x11._serve(c_read, c_write)), daemon=True)
    server.start()

    try:
        with os.fdopen(p_write, "wb") as send, os.fdopen(p_read, "rb") as recv:
            for seq, (new_x, writer, new_pid) in enumerate(
                [(10, False, 42), (55, False, 42), (90, True, 42), (90, False, 999)],
                start=1,
            ):
                state["x"] = new_x
                state["pid"] = new_pid
                nonce = f"{seq:032x}"
                send.write(
                    linux_x11._encode_frame({
                        "schema_version": 1,
                        "seq": seq,
                        "nonce": nonce,
                        "pid": 42,
                        "window_id": 123,
                        "writer": writer,
                    })
                )
                send.flush()
                reply = json.loads(recv.readline(4096).decode("ascii"))
                assert reply["seq"] == seq and reply["nonce"] == nonce
                if new_pid == 42:
                    assert reply["ok"] is True
                    assert reply["report"]["client"] == [new_x, 25, 700, 500]
                    if writer:
                        assert reply["report"]["writer_title_digest"] == hashlib.sha256(b"Doc.odt").hexdigest()
                else:
                    assert reply["ok"] is False
                    assert reply["report"]["error"]["code"] == "lost_identity"
    finally:
        server.join(timeout=3)

    assert result_code == [0]
    assert cdll_calls == ["libX11.so.6"]  # Loaded ONCE across all 4 queries.
    assert lib.XOpenDisplay.call_count == 4  # Fresh Display connection on every query.
    assert lib.XCloseDisplay.call_count == 4
    assert lib.XSetErrorHandler.call_count == 8  # Installed and restored on every query.
    assert lib.XGetWindowProperty.call_count == lib.XFree.call_count


def test_public_x11_window_context_entrypoint_and_concurrent_abort_close(tmp_path, monkeypatch):
    state_file = tmp_path / "state.json"
    _write_state(state_file, client=[12, 34, 600, 400], frame_extents=None)
    script = _build_dynamic_standin(tmp_path, state_file)
    monkeypatch.setenv("DISPLAY", ":99")
    monkeypatch.setattr(x11_helper, "_default_launch", _make_script_launcher(script))

    # Public entrypoint via linux_ax.x11_window_context works end-to-end.
    with linux_ax.x11_window_context() as helper:
        assert isinstance(helper, x11_helper.X11WindowHelper)
        assert linux_ax._x11_window(42, 123).client == Frame(12, 34, 600, 400)
        assert linux_ax._x11_window(42, 123).client == Frame(12, 34, 600, 400)
        assert helper.spawn_count == 1
        assert helper.request_count == 2
    assert helper.closed is True and helper.alive is False

    # Concurrent close(abort=True) unblocks a stalled query without deadlock and reaps child.
    _write_state(state_file, client=[12, 34, 600, 400], frame_extents=None, sleep_s=5.0)
    with linux_ax.x11_window_context(timeout_s=3.0) as helper:
        assert helper is not None
        closer = threading.Timer(0.12, lambda: helper.close(abort=True))
        started = time.monotonic()
        closer.start()
        try:
            with pytest.raises(AXError) as err:
                linux_ax._x11_window(42, 123)
            assert err.value.reason == "x11_unavailable"
            assert time.monotonic() - started < 1.0
        finally:
            closer.cancel()
        assert helper.closed is True and helper.alive is False
