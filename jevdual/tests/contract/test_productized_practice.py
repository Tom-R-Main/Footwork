"""Productization Wave 2A: Real live practice qualification & contract suite.

Exercises the real compiled release Rust binaries (`footwork-ctl`, `footwork-verify`),
the real installed `footwork` CLI with native `jevdual._core` acceleration, a real live
headless owned Chromium session via `footwork --json browser cdp`, and non-destructive
host sanity commands (`doctor`, `apps`, `schema`, `schema do`, `tools`).
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import uuid
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import psutil
import pytest

WORKSPACE_DIR = Path(__file__).resolve().parents[2]
PYTHON_SRC_DIR = WORKSPACE_DIR / "python"

EXPECTED_ACTION_OPS = [
    "click",
    "type",
    "append",
    "enter",
    "scroll",
    "hover",
    "drag",
    "key",
    "hotkey",
    "menu",
    "navigate",
]

PROOF_HASH_KEYS = (
    "media_sha256",
    "capture_sha256",
    "frames_sha256",
    "session_sha256",
    "gestures_sha256",
    "events_sha256",
)

PRACTICE_SECRET_NAME = "PRACTICE_LIVE_TOKEN"
PRACTICE_SECRET_VALUE = "fw-live-secret-sentinel-982341-never-leak"

_RUST_CONTRACTS_SKIP = pytest.mark.skipif(
    os.getenv("FOOTWORK_RUST_CONTRACTS") != "1",
    reason="opt in to running compiled Rust binary practice contracts with FOOTWORK_RUST_CONTRACTS=1",
)


# ---------------------------------------------------------------------------
# Portable binary discovery & clean subprocess environment helpers
# ---------------------------------------------------------------------------


def _git_common_repo_root() -> Path | None:
    """Resolve the shared main repository root when running from a git worktree."""
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "--git-common-dir"],
            cwd=WORKSPACE_DIR,
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=5,
        ).strip()
    except (OSError, subprocess.SubprocessError):
        return None
    if not out:
        return None
    common = Path(out)
    if not common.is_absolute():
        common = (WORKSPACE_DIR / common).resolve()
    else:
        common = common.resolve()
    # Common dir is `<repo>/.git`; its parent holds `jevdual/`.
    return common.parent if common.name == ".git" else common


def _candidate_jevdual_roots() -> list[Path]:
    """Candidate `jevdual/` checkout roots ordered from local workspace to shared checkout."""
    roots: list[Path] = [WORKSPACE_DIR]
    venv_parent = Path(sys.executable).parent.parent.parent
    if venv_parent not in roots:
        roots.append(venv_parent)
    uv_env = os.environ.get("UV_PROJECT_ENVIRONMENT")
    if uv_env:
        uv_parent = Path(uv_env).expanduser().resolve().parent
        if uv_parent not in roots:
            roots.append(uv_parent)
    common_root = _git_common_repo_root()
    if common_root is not None:
        shared_jevdual = common_root / "jevdual"
        if shared_jevdual.is_dir() and shared_jevdual not in roots:
            roots.append(shared_jevdual)
    return roots


def _find_footwork_cli() -> Path:
    """Locate the real installed `footwork` CLI executable."""
    configured = os.environ.get("FOOTWORK_BIN")
    if configured:
        candidate = Path(configured).expanduser()
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate

    candidates: list[Path] = [
        WORKSPACE_DIR / ".venv" / "bin" / "footwork",
        Path(sys.executable).parent / "footwork",
    ]
    for root in _candidate_jevdual_roots():
        candidates.append(root / ".venv" / "bin" / "footwork")

    for candidate in candidates:
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate

    which = shutil.which("footwork")
    if which:
        return Path(which)
    pytest.skip("installed `footwork` CLI binary not found")


def _find_rust_binary(bin_name: str, package: str, env_var: str) -> Path:
    """Locate a compiled release Rust binary (or build it when FOOTWORK_RUST_CONTRACTS=1)."""
    configured = os.environ.get(env_var)
    if configured:
        candidate = Path(configured).expanduser()
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate

    for root in _candidate_jevdual_roots():
        for profile in ("release", "debug"):
            candidate = root / "target" / profile / bin_name
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return candidate

    if os.environ.get("FOOTWORK_RUST_CONTRACTS") != "1":
        pytest.skip(f"compiled Rust binary `{bin_name}` not found")

    proc = subprocess.run(
        ["cargo", "build", "--locked", "--release", "-p", package, "--bin", bin_name],
        cwd=WORKSPACE_DIR,
        text=True,
        capture_output=True,
        timeout=300,
        check=False,
    )
    assert proc.returncode == 0, f"cargo build {bin_name} failed:\n{proc.stderr}"
    built = WORKSPACE_DIR / "target" / "release" / bin_name
    assert built.is_file(), f"expected built binary at {built}"
    return built


def _installed_cli_env(
    *,
    strip_session: bool = True,
    extra: dict[str, str] | None = None,
) -> dict[str, str]:
    """Environment for invoking the real installed `.venv/bin/footwork` binary cleanly.

    Strips `PYTHONPATH` so worktree source trees do not shadow the venv's compiled
    `jevdual._core` extension, strips `FOOTWORK_BROWSER_HOLDER` injected by offline
    `conftest.py` fixtures, and enables native acceleration (`JEVDUAL_PURE_PY=0`).
    """
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    env.pop("FOOTWORK_BROWSER_HOLDER", None)
    if strip_session:
        env.pop("FOOTWORK_SESSION", None)
    env["JEVDUAL_PURE_PY"] = "0"
    if extra:
        env.update(extra)
    return env


def _assert_v1_envelope(
    proc: subprocess.CompletedProcess[str],
    *,
    expected_exit: int = 0,
) -> dict[str, Any]:
    assert proc.returncode == expected_exit, (
        f"unexpected exit {proc.returncode} (expected {expected_exit})\n"
        f"stdout={proc.stdout}\nstderr={proc.stderr}"
    )
    envelope = json.loads(proc.stdout)
    assert envelope["schema_version"] == "1"
    assert envelope["exit_code"] == expected_exit
    assert envelope["command_completed"] is (expected_exit == 0)
    assert envelope["effect_verification"] == "not_asserted"
    return envelope


def _snapshot_dir(path: Path) -> dict[str, tuple[int, bytes | str]]:
    snap: dict[str, tuple[int, bytes | str]] = {}
    for name in sorted(os.listdir(path)):
        entry = path / name
        st = os.lstat(entry)
        if stat.S_ISLNK(st.st_mode):
            snap[name] = (st.st_mode, os.readlink(entry))
        elif stat.S_ISREG(st.st_mode):
            snap[name] = (st.st_mode, entry.read_bytes())
        else:
            snap[name] = (st.st_mode, "<non-regular>")
    return snap


def _sha256_hex(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _strip_backend(verdict: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in verdict.items() if k != "backend"}


def _process_alive(pid: int) -> bool:
    try:
        proc = psutil.Process(pid)
        return proc.is_running() and proc.status() != psutil.STATUS_ZOMBIE
    except psutil.Error:
        return False


def _processes_matching_path(marker: str) -> list[tuple[int, str]]:
    matches: list[tuple[int, str]] = []
    for proc in psutil.process_iter(["pid", "cmdline"]):
        try:
            cmdline = " ".join(proc.info.get("cmdline") or ())
            if marker in cmdline:
                matches.append((int(proc.info["pid"]), cmdline))
        except psutil.Error:
            continue
    return matches


# ---------------------------------------------------------------------------
# Persisted simulated-Mac wrapper for driving real `footwork-ctl` end-to-end
# ---------------------------------------------------------------------------

_SIM_WRAPPER_SOURCE = textwrap.dedent(
    """\
    from __future__ import annotations

    import copy
    import json
    import os
    import sys
    from pathlib import Path
    from types import SimpleNamespace

    WORKSPACE = Path(os.environ["FOOTWORK_SIM_WORKSPACE"])
    for entry in (str(WORKSPACE / "python"), str(WORKSPACE)):
        if entry not in sys.path:
            sys.path.insert(0, entry)

    STATE_PATH = Path(os.environ["FOOTWORK_SIM_STATE"])
    COORD_DB = Path(os.environ["FOOTWORK_SIM_COORD_DB"])
    WINDOW = (420.0, 300.0, 300.0, 480.0)
    CONTENT = (420.0, 330.0, 300.0, 450.0)


    def _load_state() -> dict:
        if STATE_PATH.exists():
            return json.loads(STATE_PATH.read_text(encoding="utf-8"))
        return {
            "calc": {"entry": "0", "acc": None, "op": None, "expr": "", "fresh": True},
            "n": 0,
            "presses": [],
            "pointer": None,
            "window_id": 40335,
            "scale": 2.0,
            "refuse": [],
            "relabels": {},
            "filmed_pointer": [600.0, 400.0],
            "filmed_move_count": 0,
            "field_value": "",
            "scroll_offset": 0,
            "keys": [],
        }


    def _save_state(data: dict) -> None:
        STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = STATE_PATH.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, sort_keys=True), encoding="utf-8")
        os.replace(tmp, STATE_PATH)


    class _MacSys:
        platform = "darwin"

        def __getattr__(self, name: str):
            return getattr(sys, name)


    class _StubClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return None


    class _StubVerifier:
        def __init__(self, _client):
            pass

        async def judge_destructive(self, _task, targets, *, url, title):
            return [0.05 for _ in targets]


    def _install_simulated_mac() -> None:
        import cua_driver as cd
        import jevdual.ax as ax
        import jevdual.capability.backend as cap_backend
        import jevdual.capability.recovery as cap_recovery
        import jevdual.coordination as coordination
        import jevdual.drag as drag
        import jevdual.filmed as filmed
        import jevdual.keys as keys
        import jevdual.native as native
        import jevdual.point_drag as point_drag
        import jevdual.pointer_trace as pointer_trace
        import jevdual.posture as posture
        import jevdual.preflight as preflight
        import jevdual.session as session
        import jevdual.verify as verify
        import typesafe_sdk

        from tests.fixtures.native_world import Calc, World

        state = _load_state()
        world = World(
            calc=Calc(**state["calc"]),
            window_id=int(state["window_id"]),
            relabels={int(k): v for k, v in state["relabels"].items()},
            refuse=set(state["refuse"]),
            presses=list(state["presses"]),
            scale=float(state["scale"]),
            pointer=tuple(state["pointer"]) if state["pointer"] is not None else None,
            n=int(state["n"]),
        )
        world.base["pid"] = 77

        def persist() -> None:
            state["calc"] = {
                "entry": world.calc.entry,
                "acc": world.calc.acc,
                "op": world.calc.op,
                "expr": world.calc.expr,
                "fresh": world.calc.fresh,
            }
            state["n"] = world.n
            state["presses"] = list(world.presses)
            state["display"] = world.display()
            state["pointer"] = list(world.pointer) if world.pointer is not None else None
            state["window_id"] = world.window_id
            state["scale"] = world.scale
            state["refuse"] = sorted(world.refuse)
            state["relabels"] = {str(k): v for k, v in world.relabels.items()}
            _save_state(state)

        orig_get_window_state = world.get_window_state
        orig_click = world.click
        orig_call_tool = world.call_tool
        orig_act = native.NativeBridge.act

        async def wrapped_get_window_state(inp):
            snap = copy.deepcopy(await orig_get_window_state(inp))
            sid = snap["snapshot_id"]
            snap["elements"].extend(
                [
                    {
                        "element_index": 201,
                        "element_token": f"{sid}:201",
                        "role": "AXTextField",
                        "label": "Notes",
                        "value": state["field_value"],
                        "parent_index": 0,
                        "enabled": True,
                        "actions": ["AXPress", "AXConfirm"],
                        "frame": {"x": 20.0, "y": 20.0, "w": 180.0, "h": 24.0},
                    },
                    {
                        "element_index": 202,
                        "element_token": f"{sid}:202",
                        "role": "AXScrollArea",
                        "label": "DocumentPane",
                        "value": f"offset:{state['scroll_offset']}",
                        "parent_index": 0,
                        "enabled": True,
                        "actions": ["AXScrollDownByPage"],
                        "frame": {"x": 20.0, "y": 60.0, "w": 180.0, "h": 120.0},
                    },
                ]
            )
            snap["tree_markdown"] += (
                f'\\n[201] AXTextField (Notes) = "{state["field_value"]}"'
                f'\\n[202] AXScrollArea (DocumentPane) = "offset:{state["scroll_offset"]}"'
                f'\\nkeys={len(state["keys"])}'
            )
            persist()
            return snap

        async def wrapped_click(inp):
            res = await orig_click(inp)
            persist()
            return res

        async def wrapped_call_tool(name, args_json):
            res = await orig_call_tool(name, args_json)
            persist()
            return res

        async def fake_act(self, nm, operation: str, target_id: int, text: str | None = None, **kwargs):
            if operation == "click":
                return await orig_act(self, nm, operation, target_id, text, **kwargs)
            cand = nm.menu.candidate(target_id)
            label = cand.label if cand is not None else str(target_id)
            if operation == "type":
                state["field_value"] = text or ""
                persist()
                return native.NativeEffect(
                    operation="type",
                    target=target_id,
                    label=label,
                    effect="confirmed",
                    delivery="background",
                    dispatched=True,
                    delivered_count=1,
                    delivery_basis="sdk_delivery_count",
                )
            if operation == "enter":
                state["field_value"] = f"{state['field_value']}<enter>"
                persist()
                return native.NativeEffect(
                    operation="enter",
                    target=target_id,
                    label=label,
                    effect="confirmed",
                    delivery="background",
                    dispatched=True,
                    delivered_count=1,
                    delivery_basis="sdk_delivery_count",
                )
            if operation == "scroll":
                state["scroll_offset"] = int(state.get("scroll_offset", 0)) + 120
                persist()
                return native.NativeEffect(
                    operation="scroll",
                    target=target_id,
                    label=label,
                    effect="confirmed",
                    delivery="background",
                    dispatched=True,
                    delivered_count=1,
                    delivery_basis="sdk_delivery_count",
                )
            return await orig_act(self, nm, operation, target_id, text, **kwargs)

        async def fake_key(self, nm, key_name: str, modifiers=None):
            state["keys"].append([list(modifiers or ()), key_name])
            persist()
            return native.NativeEffect(
                operation="key",
                target=-1,
                label="+".join([*(modifiers or ()), key_name]),
                effect="confirmed",
                delivery="foreground",
                dispatched=True,
                delivered_count=1,
                delivery_basis="sdk_delivery_count",
            )

        world.get_window_state = wrapped_get_window_state
        world.click = wrapped_click
        world.call_tool = wrapped_call_tool
        native.NativeBridge.act = fake_act
        native.NativeBridge.key = fake_key

        mac_sys = _MacSys()
        native.sys = SimpleNamespace(platform="darwin")
        posture.sys = SimpleNamespace(platform="darwin")
        cap_backend.sys = SimpleNamespace(platform="darwin")
        cap_recovery.sys = SimpleNamespace(platform="darwin", executable=sys.executable)
        filmed.sys = mac_sys
        session.sys = mac_sys
        preflight.sys = mac_sys
        posture.screen_locked = lambda: False
        posture.frontmost_pid = lambda: 77
        native.accessibility_status = lambda: "granted"

        orig_coord_init = coordination.Coordinator.__init__

        def isolated_coord_init(self, path=None):
            orig_coord_init(self, path if path is not None else COORD_DB)

        coordination.Coordinator.__init__ = isolated_coord_init

        class _SimPoster:
            def move(self, x: float, y: float) -> None:
                state["filmed_pointer"] = [float(x), float(y)]
                state["filmed_move_count"] = int(state.get("filmed_move_count", 0)) + 1
                persist()

            def down(self, x: float, y: float) -> None:
                state["filmed_pointer"] = [float(x), float(y)]
                persist()

            def drag(self, x: float, y: float) -> None:
                state["filmed_pointer"] = [float(x), float(y)]
                state["filmed_move_count"] = int(state.get("filmed_move_count", 0)) + 1
                persist()

            def up(self, _x: float, _y: float) -> None:
                persist()

            def escape(self) -> None:
                pass

            def location(self) -> tuple[float, float]:
                pt = state.get("filmed_pointer") or [600.0, 400.0]
                return (float(pt[0]), float(pt[1]))

            def foreign_input(self) -> str | None:
                return None

        class _SimClock:
            def __init__(self) -> None:
                self.t = 0.0

            def now(self) -> float:
                return self.t

            def sleep_until(self, t: float) -> None:
                self.t = max(self.t, float(t))

        drag.QuartzPoster = _SimPoster
        drag.MonotonicClock = _SimClock
        ax.window_element = lambda pid, wid: object()
        ax.frame_of = lambda _el: ax.Frame(*WINDOW)
        ax.web_area_frame = lambda _el: ax.Frame(*CONTENT)
        ax.focused_window_id = lambda pid: world.window_id if pid == 77 else None
        point_drag.app_at = lambda _point: "Calculator"
        preflight._read_pointer = lambda: _SimPoster().location()
        pointer_trace.display_geometry = lambda: [
            {"id": 1, "bounds": [0.0, 0.0, 1512.0, 982.0], "backing_scale": world.scale}
        ]

        cd.CuaDriver.create = staticmethod(world.create)
        typesafe_sdk.AsyncTypeSafeClient = _StubClient
        keys.load_keys = lambda *a, **k: {"TYPESAFE_API_KEY": "test"}
        verify.Verifier = _StubVerifier
        persist()


    def main() -> int:
        from jevdual import cli

        _install_simulated_mac()
        return cli.main(sys.argv[1:])


    if __name__ == "__main__":
        raise SystemExit(main())
    """
)


@dataclass
class CtlSimSession:
    root: Path
    wrapper: Path
    state_path: Path
    coord_db: Path
    session_dir: Path
    ctl_bin: Path

    def env(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        env = dict(os.environ)
        env.pop("FOOTWORK_SESSION", None)
        env.update(
            {
                "FOOTWORK_SIM_WORKSPACE": str(WORKSPACE_DIR),
                "FOOTWORK_SIM_STATE": str(self.state_path),
                "FOOTWORK_SIM_COORD_DB": str(self.coord_db),
                "FOOTWORK_LIVE": "0",
                "JEVDUAL_PURE_PY": "1",
                "PYTHONPATH": f"{PYTHON_SRC_DIR}{os.pathsep}{WORKSPACE_DIR}",
            }
        )
        if extra:
            env.update(extra)
        return env

    def run_ctl(
        self,
        *args: str,
        extra_env: dict[str, str] | None = None,
        with_session: bool = True,
    ) -> tuple[subprocess.CompletedProcess[str], dict[str, Any]]:
        cmd = [
            str(self.ctl_bin),
            "--footwork",
            sys.executable,
            "--prefix-arg",
            str(self.wrapper),
        ]
        if with_session:
            cmd.extend(["--session", str(self.session_dir)])
        cmd.extend(args)
        proc = subprocess.run(
            cmd,
            cwd=WORKSPACE_DIR,
            env=self.env(extra_env),
            text=True,
            capture_output=True,
            timeout=60,
            check=False,
        )
        return proc, json.loads(proc.stdout)

    def run_wrapper(
        self,
        *args: str,
        extra_env: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(self.wrapper), *args],
            cwd=WORKSPACE_DIR,
            env=self.env(extra_env),
            text=True,
            capture_output=True,
            timeout=60,
            check=False,
        )

    def world_state(self) -> dict[str, Any]:
        return json.loads(self.state_path.read_text(encoding="utf-8"))

    def write_plan(self, name: str, steps: list[dict[str, Any]], *, film: bool) -> Path:
        path = self.root / name
        path.write_text(json.dumps({"schema": "shot/1", "steps": steps, "film": film}), encoding="utf-8")
        return path

    def write_recorder_bundle(
        self,
        subdir: str,
        *,
        start_ns: int,
        mid_ns: int,
        end_ns: int,
        window_id: int = 40335,
    ) -> tuple[Path, Path, Path]:
        rec_dir = self.root / subdir
        rec_dir.mkdir(parents=True, exist_ok=True)
        media = rec_dir / "take.mp4"
        capture = rec_dir / "capture.json"
        frames = rec_dir / "frames.json"

        def ev(val: Any) -> dict[str, Any]:
            return {"value": val, "source": "effective"}

        media.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"wave2a-practice-frame-payload" * 16)
        capture.write_text(
            json.dumps(
                {
                    "version": 1,
                    "target": {"bundle_id": "com.apple.calculator", "window_id": window_id},
                    "cursor": ev(True),
                    "canvas": ev({"width": 600, "height": 960}),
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
                    "capture_stop_host_ticks": end_ns + 50_000,
                }
            ),
            encoding="utf-8",
        )
        frames.write_text(
            json.dumps(
                {
                    "version": 1,
                    "timescale": 600,
                    "timebase": {"num": 1, "den": 1},
                    "clock_pairs": [{"host_ticks": max(0, start_ns - 5_000), "wall_unix_ns": 1}],
                    "rows": [
                        {"index": 0, "pts": 0, "display_host_ticks": start_ns},
                        {"index": 1, "pts": 20, "display_host_ticks": mid_ns},
                        {"index": 2, "pts": 40, "display_host_ticks": end_ns},
                    ],
                }
            ),
            encoding="utf-8",
        )
        return media, capture, frames


def _make_sim_session(tmp_path: Path, ctl_bin: Path, name: str) -> CtlSimSession:
    # Resolve so macOS `/var` -> `/private/var` symlinks never trip take_export._no_links.
    root = (tmp_path.resolve()) / name
    root.mkdir(parents=True, exist_ok=True)
    wrapper = root / "sim_footwork_cli.py"
    wrapper.write_text(_SIM_WRAPPER_SOURCE, encoding="utf-8")
    return CtlSimSession(
        root=root,
        wrapper=wrapper,
        state_path=root / "sim_world_state.json",
        coord_db=root / "coordination.sqlite",
        session_dir=root / "session",
        ctl_bin=ctl_bin,
    )


@pytest.fixture(scope="module")
def footwork_cli() -> Path:
    return _find_footwork_cli()


@pytest.fixture(scope="module")
def footwork_ctl_bin() -> Path:
    return _find_rust_binary("footwork-ctl", "footwork-client", "FOOTWORK_CTL_BIN")


@pytest.fixture(scope="module")
def footwork_verify_bin() -> Path:
    return _find_rust_binary("footwork-verify", "footwork-contracts", "FOOTWORK_VERIFY_BIN")


# ---------------------------------------------------------------------------
# 1. Real compiled Rust binaries vs real installed `footwork` CLI
# ---------------------------------------------------------------------------


@_RUST_CONTRACTS_SKIP
def test_footwork_ctl_capabilities_and_control_status_against_real_cli(
    footwork_cli: Path,
    footwork_ctl_bin: Path,
) -> None:
    """Real `footwork-ctl` decodes all 11 `footwork.action/1` ops, `footwork.stop/1`, and live Coordinator."""
    env = _installed_cli_env()

    caps_proc = subprocess.run(
        [str(footwork_ctl_bin), "--footwork", str(footwork_cli), "capabilities"],
        env=env,
        text=True,
        capture_output=True,
        timeout=60,
        check=False,
    )
    assert caps_proc.returncode == 0, f"capabilities failed:\n{caps_proc.stdout}\n{caps_proc.stderr}"
    caps = json.loads(caps_proc.stdout)
    assert caps["supported_ops"] == EXPECTED_ACTION_OPS
    assert len(caps["supported_ops"]) == 11
    assert caps["supports_action_result_click"] is True
    assert caps["supports_action_result_status"] is True
    assert caps["supports_cooperative_stop"] is True
    assert caps["action_result"] == {
        "schema": "footwork.action/1",
        "prefix": ["--json", "--action-result"],
        "commands": [*[f"do {op}" for op in EXPECTED_ACTION_OPS], "status"],
    }
    assert caps["stop"] == {
        "schema": "footwork.stop/1",
        "command": "stop",
        "cooperative_pre_dispatch": True,
        "cancellable_gestures": ["move", "drag"],
    }

    ctrl_proc = subprocess.run(
        [str(footwork_ctl_bin), "--footwork", str(footwork_cli), "control-status"],
        env=env,
        text=True,
        capture_output=True,
        timeout=60,
        check=False,
    )
    assert ctrl_proc.returncode == 0, f"control-status failed:\n{ctrl_proc.stdout}\n{ctrl_proc.stderr}"
    ctrl = json.loads(ctrl_proc.stdout)
    assert isinstance(ctrl["requests"], list)
    assert isinstance(ctrl["reservations"], list)
    for req in ctrl["requests"]:
        assert {"seq", "token", "owner", "resources", "state"} <= set(req)
    for res in ctrl["reservations"]:
        assert {"token", "owner", "resources", "state"} <= set(res)


@_RUST_CONTRACTS_SKIP
def test_footwork_ctl_multi_op_simulated_mac_secret_redaction_and_stop(
    tmp_path: Path,
    footwork_ctl_bin: Path,
) -> None:
    """Real `footwork-ctl` drives multi-op simulated-Mac session with secret redaction, stop, and done."""
    pytest.importorskip("cua_driver")
    sim = _make_sim_session(tmp_path, footwork_ctl_bin, "multi_op")
    secret_env = {f"FOOTWORK_SECRET_{PRACTICE_SECRET_NAME}": PRACTICE_SECRET_VALUE}
    plan = sim.write_plan("multi_op_plan.json", [{"op": "click", "target": "label:7"}], film=False)

    # 1) start
    proc, started = sim.run_ctl(
        "start",
        "Wave 2A multi-op practice",
        "--app",
        "Calculator",
        "--mode",
        "foreground_permitted",
        extra_env=secret_env,
    )
    assert proc.returncode == 0, proc.stderr
    assert started["app"] == "Calculator"
    assert started["mode"] == "native"
    assert started["posture"] == "foreground_permitted"

    # 2) look
    proc, obs = sim.run_ctl("look", "--no-screenshot", extra_env=secret_env)
    assert proc.returncode == 0, proc.stderr
    assert obs["schema"] == "footwork.observation"
    assert obs["version"] == 1
    assert obs["app"] == "Calculator"
    snap = obs["snapshot_id"]
    labels = {el["label"] for el in obs["elements"]}
    assert {"7", "Notes", "DocumentPane"} <= labels

    # 3) preflight
    proc, pf = sim.run_ctl("preflight", "--plan", str(plan), extra_env=secret_env)
    assert proc.returncode == 0, proc.stderr
    assert pf["schema"] == "shot_preflight/1"
    assert pf["ready"] is True
    assert pf["dispatched"] is False
    assert pf["authorized"] is False
    assert pf["recheck_at_dispatch"] is True
    assert pf["first_blocker"] is None

    # 4) click
    proc, click_act = sim.run_ctl(
        "click",
        "label:7",
        "--snapshot-id",
        snap,
        "--request-id",
        "wave2a-click-7",
        "--no-judge",
        extra_env=secret_env,
    )
    assert proc.returncode == 0, proc.stderr
    assert click_act["schema"] == "footwork.action/1"
    assert click_act["op"] == "click"
    assert click_act["phase"] == "resolved"
    assert click_act["dispatched"] is True
    assert click_act["effect"] == "confirmed"
    assert click_act["delivery"] == "delivered"
    snap = click_act["readback_snapshot_id"]
    assert snap

    # 5) type with {SECRET} env var — ZERO secret leak in stdout/stderr/action/session.jsonl
    proc, type_act = sim.run_ctl(
        "type",
        "label:Notes",
        f"{{{PRACTICE_SECRET_NAME}}}",
        "--snapshot-id",
        snap,
        "--request-id",
        "wave2a-type-secret",
        "--no-judge",
        extra_env=secret_env,
    )
    assert proc.returncode == 0, proc.stderr
    assert type_act["schema"] == "footwork.action/1"
    assert type_act["op"] == "type"
    assert type_act["phase"] == "resolved"
    assert type_act["dispatched"] is True
    assert type_act["effect"] == "confirmed"
    assert PRACTICE_SECRET_VALUE not in proc.stdout
    assert PRACTICE_SECRET_VALUE not in proc.stderr
    assert PRACTICE_SECRET_NAME not in json.dumps(type_act)
    assert sim.world_state()["field_value"] == PRACTICE_SECRET_VALUE
    snap = type_act["readback_snapshot_id"]
    assert snap

    # 6) scroll
    proc, scroll_act = sim.run_ctl(
        "scroll",
        "label:DocumentPane",
        "--snapshot-id",
        snap,
        "--request-id",
        "wave2a-scroll-pane",
        "--no-judge",
        extra_env=secret_env,
    )
    assert proc.returncode == 0, proc.stderr
    assert scroll_act["op"] == "scroll"
    assert scroll_act["phase"] == "resolved"
    assert scroll_act["dispatched"] is True
    assert PRACTICE_SECRET_VALUE not in proc.stdout
    assert PRACTICE_SECRET_VALUE not in proc.stderr
    assert sim.world_state()["scroll_offset"] == 120
    snap = scroll_act["readback_snapshot_id"]
    assert snap

    # 7) enter: refused before exact grant, then resolved after grant + fresh look
    proc, enter_ref = sim.run_ctl(
        "enter",
        "label:Notes",
        "--snapshot-id",
        snap,
        "--request-id",
        "wave2a-enter-refused",
        "--no-judge",
        extra_env=secret_env,
    )
    assert proc.returncode == 4, proc.stdout
    assert enter_ref["op"] == "enter"
    assert enter_ref["phase"] == "refused"
    assert enter_ref["dispatched"] is False
    assert enter_ref["code"] == "authorization_required"

    grant_proc = sim.run_wrapper(
        "--json",
        "grant",
        "enter",
        "Notes",
        "--session",
        str(sim.session_dir),
        extra_env=secret_env,
    )
    assert grant_proc.returncode == 0, grant_proc.stdout + grant_proc.stderr
    proc, look_after_grant = sim.run_ctl("look", "--no-screenshot", extra_env=secret_env)
    assert proc.returncode == 0, proc.stderr
    snap = look_after_grant["snapshot_id"]

    proc, enter_act = sim.run_ctl(
        "enter",
        "label:Notes",
        "--snapshot-id",
        snap,
        "--request-id",
        "wave2a-enter-granted",
        "--no-judge",
        extra_env=secret_env,
    )
    assert proc.returncode == 0, proc.stderr
    assert enter_act["op"] == "enter"
    assert enter_act["phase"] == "resolved"
    assert enter_act["dispatched"] is True
    assert PRACTICE_SECRET_VALUE not in proc.stdout
    assert PRACTICE_SECRET_VALUE not in proc.stderr
    assert sim.world_state()["field_value"] == f"{PRACTICE_SECRET_VALUE}<enter>"
    snap = enter_act["readback_snapshot_id"]
    assert snap

    # 8) key
    proc, key_act = sim.run_ctl(
        "key",
        "Down",
        "--snapshot-id",
        snap,
        "--request-id",
        "wave2a-key-down",
        "--no-judge",
        "--authorize",
        "Delete",
        extra_env=secret_env,
    )
    assert proc.returncode == 0, proc.stderr
    assert key_act["op"] == "key"
    assert key_act["phase"] == "resolved"
    assert key_act["dispatched"] is True
    assert PRACTICE_SECRET_VALUE not in proc.stdout
    assert PRACTICE_SECRET_VALUE not in proc.stderr
    snap = key_act["readback_snapshot_id"]
    assert snap

    # 9) status
    proc, status = sim.run_ctl("status", extra_env=secret_env)
    assert proc.returncode == 0, proc.stderr
    assert status["is_durable"] is False
    assert status["has_pending_or_unresolved"] is False
    assert status["detail"]["kind"] == "ordinary"
    assert status["detail"]["app"] == "Calculator"

    # 10) stop + verify subsequent action is refused pre-dispatch with stop_requested
    proc, stop_ack = sim.run_ctl("stop", extra_env=secret_env)
    assert proc.returncode == 0, proc.stderr
    assert stop_ack["schema"] == "footwork.stop/1"
    assert stop_ack["acknowledged"] is True
    assert stop_ack["stop_id"]

    proc, stopped_click = sim.run_ctl(
        "click",
        "label:8",
        "--snapshot-id",
        snap,
        "--request-id",
        "wave2a-click-after-stop",
        "--no-judge",
        extra_env=secret_env,
    )
    assert proc.returncode == 4, proc.stdout
    assert stopped_click["op"] == "click"
    assert stopped_click["phase"] == "refused"
    assert stopped_click["dispatched"] is False
    assert stopped_click["code"] == "stop_requested"

    # 11) done
    proc, done_out = sim.run_ctl("done", "Multi-op practice complete", "--no-judge", extra_env=secret_env)
    assert proc.returncode == 0, proc.stderr
    assert done_out["closed"] is True
    assert done_out["status"] == "done"

    # Independent ground-truth & zero-secret-leak audit
    final_world = sim.world_state()
    assert final_world["presses"] == ["7"]
    assert final_world["display"] == "7"
    assert final_world["scroll_offset"] == 120
    assert final_world["keys"] == [[[], "Down"]]
    session_log = (sim.session_dir / "session.jsonl").read_text(encoding="utf-8")
    assert PRACTICE_SECRET_VALUE not in session_log


@_RUST_CONTRACTS_SKIP
def test_footwork_ctl_filmed_take_and_three_way_proof_verification_parity(
    tmp_path: Path,
    footwork_cli: Path,
    footwork_ctl_bin: Path,
    footwork_verify_bin: Path,
) -> None:
    """Filmed take via `footwork-ctl` verified across native CLI, pure CLI, and standalone `footwork-verify`."""
    pytest.importorskip("cua_driver")
    from jevdual import pointer_trace

    sim = _make_sim_session(tmp_path, footwork_ctl_bin, "filmed_take")
    plan = sim.write_plan("filmed_plan.json", [{"op": "click", "target": "label:7"}], film=True)

    # 1) Start filmed session -> look -> preflight -> take-begin -> click -> status -> take-end
    proc, started = sim.run_ctl(
        "start",
        "Wave 2A filmed take practice",
        "--app",
        "Calculator",
        "--mode",
        "exclusive_desktop",
        "--film",
    )
    assert proc.returncode == 0, proc.stderr
    assert started["posture"] == "exclusive_desktop"

    proc, obs = sim.run_ctl("look", "--no-screenshot")
    assert proc.returncode == 0, proc.stderr
    snap = obs["snapshot_id"]

    proc, pf = sim.run_ctl("preflight", "--plan", str(plan))
    assert proc.returncode == 0, proc.stderr
    assert pf["ready"] is True

    rec_start_ns = pointer_trace.uptime_raw_ns()
    proc, take_begin = sim.run_ctl("take-begin")
    assert proc.returncode == 0, proc.stderr
    assert take_begin["boundary"] == "begin"
    take_id = take_begin["take"]
    assert uuid.UUID(take_id)

    proc, click_act = sim.run_ctl(
        "click",
        "label:7",
        "--snapshot-id",
        snap,
        "--request-id",
        "wave2a-filmed-click-7",
        "--no-judge",
    )
    assert proc.returncode == 0, proc.stderr
    assert click_act["op"] == "click"
    assert click_act["phase"] == "resolved"
    assert click_act["dispatched"] is True
    assert click_act["effect"] == "confirmed"
    assert click_act["take_id"] == take_id
    assert click_act["action_id"]

    proc, status = sim.run_ctl("status")
    assert proc.returncode == 0, proc.stderr
    assert status["has_pending_or_unresolved"] is False

    proc, take_end = sim.run_ctl("take-end")
    assert proc.returncode == 0, proc.stderr
    assert take_end["boundary"] == "end"
    assert take_end["take"] == take_id

    rec_end_ns = pointer_trace.uptime_raw_ns() + 1_000_000
    rec_mid_ns = (rec_start_ns + rec_end_ns) // 2
    world = sim.world_state()
    assert world["presses"] == ["7"]
    assert world["filmed_move_count"] > 10

    # 2) take-export -> take-verify -> stop -> done
    media, capture, frames = sim.write_recorder_bundle(
        "recorder",
        start_ns=rec_start_ns,
        mid_ns=rec_mid_ns,
        end_ns=rec_end_ns,
        window_id=int(world["window_id"]),
    )
    export_dir = sim.root / "exported_take"
    proc, exported = sim.run_ctl(
        "take-export",
        "--media",
        str(media),
        "--capture",
        str(capture),
        "--frames",
        str(frames),
        "--output",
        str(export_dir),
    )
    assert proc.returncode == 0, proc.stderr
    assert exported["binding"]["take"] == take_id

    proc, ctl_verdict = sim.run_ctl(
        "take-verify",
        str(export_dir),
        "--media",
        str(media),
        "--capture",
        str(capture),
        "--frames",
        str(frames),
        with_session=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert ctl_verdict["valid"] is True
    assert ctl_verdict["structural_only"] is True
    assert ctl_verdict["backend"] == "rust_standalone"

    proc, done_out = sim.run_ctl("done", "Filmed take exported", "--no-judge")
    assert proc.returncode == 0, proc.stderr
    assert done_out["closed"] is True
    assert done_out["status"] == "done"

    # 3) Cross-check ALL THREE production proof verification surfaces (ZERO --session!)
    verify_cwd = sim.root / "neutral_cwd"
    verify_cwd.mkdir()
    clean_env = _installed_cli_env(strip_session=True)
    before_valid = _snapshot_dir(export_dir)

    ext_flags = [
        "--media",
        str(media),
        "--capture",
        str(capture),
        "--frames",
        str(frames),
    ]
    native_proc = subprocess.run(
        [str(footwork_cli), "--json", "take", "verify", str(export_dir), *ext_flags, "--backend", "native"],
        cwd=verify_cwd,
        env=clean_env,
        text=True,
        capture_output=True,
        timeout=60,
        check=False,
    )
    pure_proc = subprocess.run(
        [str(footwork_cli), "--json", "take", "verify", str(export_dir), *ext_flags, "--backend", "pure"],
        cwd=verify_cwd,
        env=clean_env,
        text=True,
        capture_output=True,
        timeout=60,
        check=False,
    )
    standalone_proc = subprocess.run(
        [str(footwork_verify_bin), str(export_dir), *ext_flags],
        cwd=verify_cwd,
        env=clean_env,
        text=True,
        capture_output=True,
        timeout=60,
        check=False,
    )

    native_verdict = _assert_v1_envelope(native_proc, expected_exit=0)["data"]
    pure_verdict = _assert_v1_envelope(pure_proc, expected_exit=0)["data"]
    assert standalone_proc.returncode == 0, standalone_proc.stderr
    standalone_verdict = json.loads(standalone_proc.stdout)

    assert native_verdict["backend"] == "native"
    assert pure_verdict["backend"] == "pure"
    assert standalone_verdict["backend"] == "rust_standalone"

    assert _strip_backend(native_verdict) == _strip_backend(pure_verdict)
    assert _strip_backend(native_verdict) == _strip_backend(standalone_verdict)
    assert _strip_backend(native_verdict) == _strip_backend(ctl_verdict)

    assert native_verdict["schema"] == "footwork.proof_verdict/1"
    assert native_verdict["valid"] is True
    assert native_verdict["structural_only"] is True
    assert native_verdict["external_recorder_verified"] is True
    assert native_verdict["take_id"] == take_id
    assert native_verdict["action_count"] == 1
    assert native_verdict["gesture_count"] == 1
    assert set(native_verdict["hashes"]) == set(PROOF_HASH_KEYS)
    assert native_verdict["hashes"]["media_sha256"] == _sha256_hex(media)
    assert native_verdict["hashes"]["capture_sha256"] == _sha256_hex(capture)
    assert native_verdict["hashes"]["frames_sha256"] == _sha256_hex(frames)
    assert native_verdict["hashes"]["session_sha256"] == _sha256_hex(export_dir / "session.jsonl")
    assert native_verdict["hashes"]["gestures_sha256"] == _sha256_hex(export_dir / "pointer-gestures.jsonl")
    assert native_verdict["hashes"]["events_sha256"] == _sha256_hex(export_dir / "take-events.jsonl")
    assert _snapshot_dir(export_dir) == before_valid

    # 4) Flip 1 byte in `take-events.jsonl` -> ALL THREE surfaces exit 4 (`hash_mismatch`), zero mutation
    events_path = export_dir / "take-events.jsonl"
    tampered = bytearray(events_path.read_bytes())
    tampered[0] ^= 0x01
    events_path.write_bytes(bytes(tampered))
    before_tampered = _snapshot_dir(export_dir)

    tamper_native = subprocess.run(
        [str(footwork_cli), "--json", "take", "verify", str(export_dir), *ext_flags, "--backend", "native"],
        cwd=verify_cwd,
        env=clean_env,
        text=True,
        capture_output=True,
        timeout=60,
        check=False,
    )
    tamper_pure = subprocess.run(
        [str(footwork_cli), "--json", "take", "verify", str(export_dir), *ext_flags, "--backend", "pure"],
        cwd=verify_cwd,
        env=clean_env,
        text=True,
        capture_output=True,
        timeout=60,
        check=False,
    )
    tamper_standalone = subprocess.run(
        [str(footwork_verify_bin), str(export_dir), *ext_flags],
        cwd=verify_cwd,
        env=clean_env,
        text=True,
        capture_output=True,
        timeout=60,
        check=False,
    )

    tn_env = _assert_v1_envelope(tamper_native, expected_exit=4)
    tp_env = _assert_v1_envelope(tamper_pure, expected_exit=4)
    assert tn_env["error"]["code"] == "take_proof_invalid"
    assert tp_env["error"]["code"] == "take_proof_invalid"
    assert tamper_standalone.returncode == 4, tamper_standalone.stderr
    assert tamper_standalone.stderr.strip() == "error: hash_mismatch"
    ts_verdict = json.loads(tamper_standalone.stdout)

    for verdict in (tn_env["data"], tp_env["data"], ts_verdict):
        assert verdict["schema"] == "footwork.proof_verdict/1"
        assert verdict["valid"] is False
        assert verdict["structural_only"] is True
        assert verdict["error_kind"] == "hash_mismatch"
    assert ts_verdict["backend"] == "rust_standalone"
    assert _snapshot_dir(export_dir) == before_tampered


# ---------------------------------------------------------------------------
# 2. Real live headless owned Chromium practice run (`footwork --json browser cdp`)
# ---------------------------------------------------------------------------

_COUNTER_PAGE_HTML = b"""<!doctype html>
<html>
<head><title>Practice Counter</title></head>
<body>
  <h1>Practice Counter</h1>
  <div id="count">Count: 0</div>
  <button
    type="button"
    id="inc"
    onclick="const n = Number(document.body.dataset.c || '0') + 1; document.body.dataset.c = String(n); document.getElementById('count').textContent = 'Count: ' + n;"
  >Increment</button>
</body>
</html>
"""


@pytest.mark.browser
@pytest.mark.skipif(
    os.getenv("JEVDUAL_BROWSER_TESTS") != "1",
    reason="set JEVDUAL_BROWSER_TESTS=1 to run live headless Chromium practice test",
)
def test_live_headless_chromium_browser_cdp_end_to_end(footwork_cli: Path) -> None:
    """Drive real live headless Chrome via installed `footwork --json browser cdp` with zero leaked processes."""
    from jevdual import browser_driver

    try:
        browser_driver.chrome_executable()
    except RuntimeError as exc:
        pytest.skip(f"Chrome executable unavailable: {exc}")

    class _CounterHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(_COUNTER_PAGE_HTML)

        def log_message(self, *_args: Any) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), _CounterHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/"
    env = _installed_cli_env(strip_session=True)

    # Short /tmp path keeps macOS AF_UNIX holder socket paths well under 104 bytes.
    with tempfile.TemporaryDirectory(prefix="fw-p-", dir="/tmp") as td:
        root = Path(td)
        guard_script = root / "guard.py"
        guard_script.write_text(
            "import json, sys\n"
            "req = json.load(sys.stdin)\n"
            "print(json.dumps({'producer': 'footwork.browser.guard', 'version': 1, "
            "'digest': req['digest'], 'probabilities': [0.01]}))\n",
            encoding="utf-8",
        )
        guard_cfg = root / "guard.json"
        guard_cfg.write_text(json.dumps([sys.executable, str(guard_script)]), encoding="utf-8")

        session_dir = str(root / "s")
        authority_db = str(root / "a.db")
        chrome_pid: int | None = None

        def run_cdp(*args: str, expected_exit: int = 0) -> dict[str, Any]:
            proc = subprocess.run(
                [str(footwork_cli), "--json", "browser", "cdp", *args],
                env=env,
                text=True,
                capture_output=True,
                timeout=60,
                check=False,
            )
            return _assert_v1_envelope(proc, expected_exit=expected_exit)["data"]

        try:
            # 1) start headless owned Chromium
            started = run_cdp(
                "start",
                "Increment counter once",
                "--session",
                session_dir,
                "--authority",
                authority_db,
                "--url",
                url,
                "--guard-command",
                str(guard_cfg),
            )
            assert started["ok"] is True
            assert started["session_id"].startswith("cdp_")
            assert started["profile"]["profile"] == "owned-headless-cdp"
            assert started["profile"]["desktop_required"] is False

            # 2) look before click: observe Increment button and Count: 0 from real Chromium DOM
            look_before = run_cdp("look", "--session", session_dir)
            assert look_before["ok"] is True
            snap_before = look_before["snapshot"]
            assert snap_before["status"] == "ok"
            assert snap_before["page"]["url"] == url
            assert snap_before["page"]["title"] == "Practice Counter"
            refs_before = {row["name"]: row["ref"] for row in snap_before["refs"]}
            assert "Increment" in refs_before
            texts_before = [row["name"] for row in snap_before.get("content_refs") or []]
            assert "Count: 0" in texts_before

            # 3) click Increment button
            clicked = run_cdp(
                "click",
                "--session",
                session_dir,
                "--ref",
                refs_before["Increment"],
                "--token",
                "wave2a-inc-1",
            )
            assert clicked["ok"] is True
            op = clicked["operation"]
            assert op["move"] == "click"
            assert op["args"]["route"] == "dom_event_native_button"
            resource_raw = op["resource"]
            assert resource_raw.startswith("browser:")
            resource = json.loads(resource_raw.removeprefix("browser:"))
            chrome_pid = int(resource["pid"])
            assert chrome_pid > 0

            # 4) look after click: independently observe Count: 1 on real Chromium DOM
            look_after = run_cdp("look", "--session", session_dir)
            assert look_after["ok"] is True
            texts_after = [row["name"] for row in look_after["snapshot"].get("content_refs") or []]
            assert "Count: 1" in texts_after
            assert "Count: 0" not in texts_after

            # 5) status
            status = run_cdp("status", "--session", session_dir)
            assert status["ok"] is True
            op_ids = [row["id"] for row in status["operations"]]
            assert op["id"] in op_ids

            # 6) stop
            stopped = run_cdp("stop", "--session", session_dir)
            assert stopped["ok"] is True
            assert stopped["cleanup"]["status"] == "bounded_owned_processes_stopped"
        finally:
            subprocess.run(
                [str(footwork_cli), "--json", "browser", "cdp", "stop", "--session", session_dir],
                env=env,
                text=True,
                capture_output=True,
                timeout=30,
                check=False,
            )
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

        # Verify zero leaked Chrome or holder processes remain
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            chrome_gone = chrome_pid is None or not _process_alive(chrome_pid)
            stray = _processes_matching_path(str(root))
            if chrome_gone and not stray:
                break
            time.sleep(0.1)

        if chrome_pid is not None:
            assert not _process_alive(chrome_pid), f"owned headless Chrome pid={chrome_pid} still running after stop"
        assert _processes_matching_path(str(root)) == [], (
            f"stray processes still referencing session root {root}: {_processes_matching_path(str(root))}"
        )


# ---------------------------------------------------------------------------
# 3. Real non-destructive host sanity checks
# ---------------------------------------------------------------------------


def test_real_installed_cli_host_sanity_doctor_apps_schema_tools(footwork_cli: Path) -> None:
    """Real installed `footwork` CLI non-destructive host checks: doctor, apps, schema, schema do, tools."""
    env = _installed_cli_env(strip_session=True)

    def run_fw(*args: str) -> dict[str, Any]:
        proc = subprocess.run(
            [str(footwork_cli), "--json", *args],
            env=env,
            text=True,
            capture_output=True,
            timeout=60,
            check=False,
        )
        return _assert_v1_envelope(proc, expected_exit=0)

    # 1) doctor --detail brief
    doctor_env = run_fw("doctor", "--detail", "brief")
    doctor = doctor_env["data"]
    assert doctor["detail"] == "brief"
    assert doctor["acceleration"]["component"] == "jevdual._core"
    assert doctor["acceleration"]["available"] is True
    assert doctor["acceleration"]["status"] == "available"
    assert doctor["browser_profiles"]["cdp"]["profile"] == "owned-headless-cdp"

    # 2) apps (non-destructive macOS host inventory)
    if sys.platform == "darwin":
        apps_env = run_fw("apps")
        apps = apps_env["data"]
        assert apps["schema"] == "footwork.apps"
        assert apps["version"] == 1
        assert isinstance(apps["apps"], list) and len(apps["apps"]) > 0

    # 3) schema & schema do
    schema_env = run_fw("schema")
    schema_do_env = run_fw("schema", "do")
    for payload in (schema_env["data"], schema_do_env["data"]):
        assert payload["action_result"]["schema"] == "footwork.action/1"
        assert payload["action_result"]["ops"] == EXPECTED_ACTION_OPS
        assert len(payload["action_result"]["ops"]) == 11
        assert payload["stop"]["schema"] == "footwork.stop/1"
        assert payload["stop"]["cooperative_pre_dispatch"] is True
    assert schema_env["data"]["action_result"] == schema_do_env["data"]["action_result"]
    assert schema_env["data"]["stop"] == schema_do_env["data"]["stop"]

    # 4) tools
    tools_env = run_fw("tools")
    tools = tools_env["data"]
    assert tools["schema_version"] == "1"
    assert tools["entrypoint"] == "footwork"
    assert "take" in tools["commands"]
    assert "do" in tools["commands"]
    assert tools["surfaces"]["browser"]["cdp"]["profile"] == "owned-headless-cdp"
    assert tools["surfaces"]["browser"]["cdp"]["desktop_required"] is False
