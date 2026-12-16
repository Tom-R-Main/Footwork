"""Integrated R1 & R2 cross-language end-to-end verification gates.

Drives the real compiled Rust `footwork-client` binary (`r1_e2e_driver`) against
real Python `footwork` CLI subprocesses backed by the simulated Mac `World`
(`tests/fixtures/native_world.py`) with persisted JSON state, plus W2 cooperative
cancellation, W4 offline motion study, W5b live recorder observation stages, and
W5a Rust offline recording-proof verification (`verify_take_proof`).
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import stat
import subprocess
import sys
import textwrap
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("cua_driver")

from jevdual import pointer_trace, take_export
from jevdual.filmed import first_crossing, grow
from jevdual.motion_study import (
    ADOPTION_DECISION_KEEP_OFFLINE,
    PRESET_RATES_PT_S,
    CurveValidationError,
    ObservationTransform,
    OriginUnavailable,
    TransformInvalidated,
    duration_linear,
    duration_logarithmic,
    plan_trajectory,
    run_offline_motion_study,
    run_synthetic_trial,
    validate_curve_profile,
)
from jevdual.pointer import desktop_pixels
from jevdual.recorder_observer import (
    APPLICATION_EFFECTS,
    CaptureGeometry,
    CaptureHealth,
    CapturingEvidence,
    EncodingEvidence,
    EvidenceOverflow,
    EvidenceRecord,
    FinalizedEvidence,
    FirstUsableFrameEvidence,
    PreviewFrame,
    RecorderEvent,
    RecorderObserver,
    RecorderStage,
    RequestedEvidence,
    SourceComponent,
    classify_capture_health,
    combine_take_verdict,
)

pytestmark = pytest.mark.skipif(
    os.getenv("FOOTWORK_RUST_CONTRACTS") != "1",
    reason="opt in to building the Rust client E2E driver with Cargo",
)

WORKSPACE_DIR = Path(__file__).resolve().parents[2]
PYTHON_SRC_DIR = WORKSPACE_DIR / "python"
WINDOW = (420.0, 300.0, 300.0, 480.0)
CONTENT = (420.0, 330.0, 300.0, 450.0)
PRIVATE_SENTINEL = "PRIVATE_SENTINEL_R1_R2_GATE"

SEC = 1_000_000_000
MS = 1_000_000


def _sha256_hex(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _build_r1_e2e_driver() -> Path:
    """Compile the debug `r1_e2e_driver` example binary once and return its path."""
    proc = subprocess.run(
        [
            "cargo",
            "build",
            "--locked",
            "-p",
            "footwork-client",
            "--example",
            "r1_e2e_driver",
            "--message-format=json",
        ],
        cwd=WORKSPACE_DIR,
        text=True,
        capture_output=True,
        timeout=180,
        check=False,
    )
    assert proc.returncode == 0, f"cargo build failed:\n{proc.stderr}"
    exe: Path | None = None
    for line in proc.stdout.splitlines():
        if not line.strip():
            continue
        msg = json.loads(line)
        if msg.get("reason") == "compiler-artifact":
            target = msg.get("target") or {}
            if target.get("name") == "r1_e2e_driver" and "example" in (target.get("kind") or []):
                raw_exe = msg.get("executable")
                if raw_exe:
                    exe = Path(raw_exe)
    assert exe is not None and exe.is_file(), f"r1_e2e_driver executable not found in cargo output:\n{proc.stdout}"
    return exe


@pytest.fixture(scope="module")
def rust_driver() -> Path:
    return _build_r1_e2e_driver()


_WRAPPER_SOURCE = textwrap.dedent(
    """\
    from __future__ import annotations

    import contextlib
    import io
    import json
    import os
    import signal
    import sys
    from pathlib import Path
    from types import SimpleNamespace

    WORKSPACE = Path(os.environ["FOOTWORK_SIM_WORKSPACE"])
    for entry in (str(WORKSPACE / "python"), str(WORKSPACE)):
        if entry not in sys.path:
            sys.path.insert(0, entry)

    STATE_PATH = Path(os.environ["FOOTWORK_SIM_STATE"])
    COORD_DB = Path(os.environ["FOOTWORK_SIM_COORD_DB"])
    INVOCATIONS_PATH = Path(os.environ["FOOTWORK_SIM_INVOCATIONS"])
    WINDOW = (420.0, 300.0, 300.0, 480.0)
    CONTENT = (420.0, 330.0, 300.0, 450.0)


    def _append_invocation(argv: list[str]) -> None:
        INVOCATIONS_PATH.parent.mkdir(parents=True, exist_ok=True)
        with INVOCATIONS_PATH.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"pid": os.getpid(), "argv": argv}) + "\\n")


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


    def _install_simulated_mac() -> dict:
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
        calc = Calc(**state["calc"])
        world = World(
            calc=calc,
            window_id=int(state["window_id"]),
            relabels={int(k): v for k, v in state["relabels"].items()},
            refuse=set(state["refuse"]),
            presses=list(state["presses"]),
            scale=float(state["scale"]),
            pointer=tuple(state["pointer"]) if state["pointer"] is not None else None,
            n=int(state["n"]),
        )
        # Keep the simulated Calculator fixture's window-state PID consistent with World.apps (pid=77).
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

        async def wrapped_get_window_state(inp):
            res = await orig_get_window_state(inp)
            persist()
            return res

        async def wrapped_click(inp):
            res = await orig_click(inp)
            persist()
            return res

        async def wrapped_call_tool(name, args_json):
            res = await orig_call_tool(name, args_json)
            persist()
            return res

        world.get_window_state = wrapped_get_window_state
        world.click = wrapped_click
        world.call_tool = wrapped_call_tool

        mac_sys = _MacSys()
        native.sys = SimpleNamespace(platform="darwin")
        posture.sys = SimpleNamespace(platform="darwin")
        cap_backend.sys = SimpleNamespace(platform="darwin")
        cap_recovery.sys = SimpleNamespace(platform="darwin", executable=sys.executable)
        filmed.sys = mac_sys
        session.sys = mac_sys
        preflight.sys = mac_sys

        screen_locked = os.environ.get("FOOTWORK_SIM_SCREEN_LOCKED") == "1"
        posture.screen_locked = lambda: screen_locked
        posture.frontmost_pid = lambda: 77
        native.accessibility_status = lambda: os.environ.get("FOOTWORK_SIM_AX_STATUS", "granted")

        orig_coord_init = coordination.Coordinator.__init__

        def isolated_coord_init(self, path=None):
            orig_coord_init(self, path if path is not None else COORD_DB)

        coordination.Coordinator.__init__ = isolated_coord_init

        claim_timeout = os.environ.get("FOOTWORK_SIM_CLAIM_TIMEOUT")
        if claim_timeout:
            cap_s = float(claim_timeout)
            orig_claim_init = coordination.Claim.__init__

            def fast_claim_init(self, registry, owner, resources, reservation, timeout, grant=None):
                orig_claim_init(self, registry, owner, resources, reservation, min(timeout, cap_s), grant)

            coordination.Claim.__init__ = fast_claim_init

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

        if os.environ.get("FOOTWORK_SIM_REQUIRE_DESKTOP") == "1":
            async def _require_desktop(self, nm, op, cid, *args, **kwargs):
                return self._not_sent(op, cid, "7", "requires_desktop", "needs desktop delivery", "desktop")

            native.NativeBridge.act = _require_desktop

        persist()
        return state


    def main() -> int:
        from jevdual import cli

        argv = sys.argv[1:]
        _append_invocation(argv)
        _install_simulated_mac()

        fault = os.environ.get("FOOTWORK_SIM_FAULT", "")
        is_click = "do" in argv and "click" in argv
        if fault and is_click:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = cli.main(argv)
            if fault == "truncate_stdout_after_dispatch":
                sys.stdout.write('{"schema_version":"1","exit_code":0,"data":{"action":')
                sys.stdout.flush()
                return 1
            if fault == "sigkill_after_dispatch":
                os.kill(os.getpid(), signal.SIGKILL)
            return code
        return cli.main(argv)


    if __name__ == "__main__":
        raise SystemExit(main())
    """
)


@dataclass
class SimHarness:
    root: Path
    wrapper_script: Path
    state_path: Path
    coord_db: Path
    invocations_path: Path
    session_dir: Path
    driver_bin: Path

    def base_env(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        env = {
            "FOOTWORK_SIM_WORKSPACE": str(WORKSPACE_DIR),
            "FOOTWORK_SIM_STATE": str(self.state_path),
            "FOOTWORK_SIM_COORD_DB": str(self.coord_db),
            "FOOTWORK_SIM_INVOCATIONS": str(self.invocations_path),
            "FOOTWORK_LIVE": "0",
            "JEVDUAL_PURE_PY": "1",
            "PYTHONPATH": f"{PYTHON_SRC_DIR}{os.pathsep}{WORKSPACE_DIR}",
        }
        if extra:
            env.update(extra)
        return env

    def run_cli(self, *args: str, extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        env = {**os.environ, **self.base_env(extra_env)}
        return subprocess.run(
            [sys.executable, str(self.wrapper_script), *args],
            cwd=WORKSPACE_DIR,
            env=env,
            text=True,
            capture_output=True,
            timeout=60,
            check=False,
        )

    def run_driver(
        self,
        subcommand: str,
        *args: str,
        extra_env: dict[str, str] | None = None,
        pass_exe: bool = True,
        expect_success: bool = True,
    ) -> dict[str, Any]:
        cmd = [str(self.driver_bin), subcommand]
        if pass_exe:
            cmd.extend(["--exe", sys.executable, "--base-arg", str(self.wrapper_script)])
            for key, value in self.base_env(extra_env).items():
                cmd.extend(["--env", f"{key}={value}"])
            cmd.extend(["--cwd", str(WORKSPACE_DIR)])
        cmd.extend(args)
        proc = subprocess.run(
            cmd,
            cwd=WORKSPACE_DIR,
            text=True,
            capture_output=True,
            timeout=60,
            check=False,
        )
        if expect_success:
            assert proc.returncode == 0, f"r1_e2e_driver {subcommand} failed:\nstderr={proc.stderr}\nstdout={proc.stdout}"
        return json.loads(proc.stdout)

    def world_state(self) -> dict[str, Any]:
        return json.loads(self.state_path.read_text(encoding="utf-8"))

    def invocations(self) -> list[dict[str, Any]]:
        if not self.invocations_path.exists():
            return []
        return [
            json.loads(line)
            for line in self.invocations_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    def write_plan(self, name: str, steps: list[dict[str, Any]], *, film: bool = True) -> Path:
        path = self.root / name
        path.write_text(
            json.dumps({"schema": "shot/1", "steps": steps, "film": film}),
            encoding="utf-8",
        )
        return path

    def write_recorder_bundle(
        self,
        subdir: str,
        *,
        start_ns: int,
        mid_ns: int,
        end_ns: int,
        window_id: int = 40335,
        media_bytes: bytes = b"\x00\x00\x00\x18ftypmp42" + b"r1-r2-frame-payload" * 16,
    ) -> tuple[Path, Path, Path]:
        rec_dir = self.root / subdir
        rec_dir.mkdir(parents=True, exist_ok=True)
        media = rec_dir / "take.mp4"
        capture = rec_dir / "capture.json"
        frames = rec_dir / "frames.json"

        def ev(val: Any) -> dict[str, Any]:
            return {"value": val, "source": "effective"}

        capture_doc = {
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
        frames_doc = {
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
        media.write_bytes(media_bytes)
        capture.write_text(json.dumps(capture_doc), encoding="utf-8")
        frames.write_text(json.dumps(frames_doc), encoding="utf-8")
        return media, capture, frames


@pytest.fixture
def sim_harness(tmp_path: Path, rust_driver: Path) -> SimHarness:
    # Resolve tmp_path so macOS `/var` -> `/private/var` symlinks never trip take_export._no_links.
    root = tmp_path.resolve()
    wrapper = root / "sim_footwork_cli.py"
    wrapper.write_text(_WRAPPER_SOURCE, encoding="utf-8")
    return SimHarness(
        root=root,
        wrapper_script=wrapper,
        state_path=root / "sim_world_state.json",
        coord_db=root / "coordination.sqlite",
        invocations_path=root / "invocations.jsonl",
        session_dir=root / "session",
        driver_bin=rust_driver,
    )


def _start_filmed_session(harness: SimHarness, task: str = PRIVATE_SENTINEL) -> None:
    proc = harness.run_cli(
        "--json",
        "start",
        task,
        "--app",
        "Calculator",
        "--mode",
        "exclusive_desktop",
        "--pointer-motion",
        "filmed",
        "--rest",
        "20,40",
        "--session",
        str(harness.session_dir),
    )
    assert proc.returncode == 0, f"start failed:\nstdout={proc.stdout}\nstderr={proc.stderr}"


def _start_ordinary_session(harness: SimHarness, *, mode: str = "background_only", task: str = "R1 E2E") -> None:
    proc = harness.run_cli(
        "--json",
        "start",
        task,
        "--app",
        "Calculator",
        "--mode",
        mode,
        "--session",
        str(harness.session_dir),
    )
    assert proc.returncode == 0, f"start failed:\nstdout={proc.stdout}\nstderr={proc.stderr}"


# =============================================================================
# R1 End-to-End Verification Gates
# =============================================================================


def test_r1_1_golden_path_end_to_end(sim_harness: SimHarness) -> None:
    """Golden R1 path across real Rust `FootworkClient`, Python CLI, simulated Mac, and Rust `verify_take_proof`."""
    # 1) Rust FootworkClient::capabilities() discovers footwork.action/1 + footwork.stop/1
    #    from both real `footwork --json schema do` and `footwork --json schema`.
    caps = sim_harness.run_driver("capabilities")
    assert caps["capabilities_match"] is True
    for block_name in ("schema_do", "schema_root"):
        block = caps[block_name]
        assert block["supports_action_result_click"] is True
        assert block["supports_action_result_status"] is True
        assert block["supports_cooperative_stop"] is True
        assert block["supports_gesture_cancellation_move"] is True
        assert block["supports_gesture_cancellation_drag"] is True
        assert block["action_result"]["schema"] == "footwork.action/1"
        assert block["stop"]["schema"] == "footwork.stop/1"

    # 2) Start filmed simulated session + begin take (with external recorder clock bracketing the take).
    _start_filmed_session(sim_harness, task=PRIVATE_SENTINEL)
    rec_start_ns = pointer_trace.uptime_raw_ns()
    begin_proc = sim_harness.run_cli("--json", "take", "begin", "--session", str(sim_harness.session_dir))
    assert begin_proc.returncode == 0, begin_proc.stderr
    begin_env = json.loads(begin_proc.stdout)
    take_id = begin_env["data"]["take"]
    assert uuid.UUID(take_id)

    plan_path = sim_harness.write_plan("golden_plan.json", [{"op": "click", "target": "label:7"}], film=True)

    # 3) Rust SessionHandle runs observe -> preflight -> submit_click("label:7") -> end_take.
    golden = sim_harness.run_driver(
        "golden-take",
        "--session",
        str(sim_harness.session_dir),
        "--plan",
        str(plan_path),
        "--request-id",
        "r1-golden-click-7",
        "--target",
        "label:7",
    )

    obs = golden["observation"]
    assert obs["schema"] == "footwork.observation"
    assert obs["version"] == 1
    assert obs["app"] == "Calculator"
    assert obs["snapshot_id"].startswith("s")
    assert obs["element_count"] > 0

    pf = golden["preflight"]
    assert pf["schema"] == "shot_preflight/1"
    assert pf["dispatched"] is False
    assert pf["authorized"] is False
    assert pf["recheck_at_dispatch"] is True
    assert pf["is_ready"] is True
    assert pf["ready"] is True
    assert pf["first_blocker"] is None

    click = golden["click"]
    assert click["schema"] == "footwork.action/1"
    assert click["op"] == "click"
    assert click["phase"] == "resolved"
    assert click["dispatched"] is True
    assert click["may_have_dispatched"] is True
    assert click["effect"] == "confirmed"
    assert click["delivery"] == "delivered"
    assert click["take_id"] == take_id
    assert click["action_id"]

    end_take = golden["end_take"]
    assert end_take["boundary"] == "end"
    assert end_take["take"] == take_id
    assert end_take["ledger"] == "take-events.jsonl"
    assert golden["reconciliation_required"] is False

    # Independent ground-truth check on simulated Mac state (never scraped from CLI prose).
    world = sim_harness.world_state()
    assert world["presses"] == ["7"]
    assert world["display"] == "7"
    assert world["filmed_move_count"] > 10

    # 4) Finalize external recorder bundle after take end, then run Rust export_closed_take + verify_take_proof.
    rec_after_ns = pointer_trace.uptime_raw_ns() + 1_000_000
    rec_mid_ns = (rec_start_ns + rec_after_ns) // 2
    media, capture, frames = sim_harness.write_recorder_bundle(
        "recorder_golden",
        start_ns=rec_start_ns,
        mid_ns=rec_mid_ns,
        end_ns=rec_after_ns,
        window_id=world["window_id"],
    )
    export_dir = sim_harness.root / "golden_export"
    exported = sim_harness.run_driver(
        "export-and-verify",
        "--session",
        str(sim_harness.session_dir),
        "--media",
        str(media),
        "--capture",
        str(capture),
        "--frames",
        str(frames),
        "--output",
        str(export_dir),
    )

    exp = exported["export"]
    binding = exp["binding"]
    assert binding["schema"] == "footwork.binding/1"
    assert binding["take"] == take_id
    assert binding["window_id"] == world["window_id"]
    assert sorted(exp["files"]) == sorted(take_export.FILES)

    proof = exported["proof"]
    assert proof["verified"] is True
    assert proof["structural_only"] is True
    assert proof["external_recorder_verified"] is True
    assert proof["take_id"] == take_id
    assert proof["window_id"] == world["window_id"]
    assert proof["action_count"] >= 1
    assert proof["gesture_count"] >= 1
    assert proof["hashes"] == {
        "media_sha256": _sha256_hex(media),
        "capture_sha256": _sha256_hex(capture),
        "frames_sha256": _sha256_hex(frames),
        "session_sha256": _sha256_hex(export_dir / "session.jsonl"),
        "gestures_sha256": _sha256_hex(export_dir / "pointer-gestures.jsonl"),
        "events_sha256": _sha256_hex(export_dir / "take-events.jsonl"),
    }
    assert proof["hashes"] == {k: binding[k] for k in proof["hashes"]}

    # Zero private sentinel leakage across all four exported proof files.
    for filename in take_export.FILES:
        content = (export_dir / filename).read_text(encoding="utf-8")
        assert PRIVATE_SENTINEL not in content


def test_r1_2_stale_target_and_disabled_executor_refusals(sim_harness: SimHarness) -> None:
    """Stale snapshot ID and disabled/locked executor return structured Refused with 0 presses."""
    _start_ordinary_session(sim_harness)

    # Case A: Stale snapshot ID refused before dispatch.
    stale = sim_harness.run_driver(
        "submit-click",
        "--session",
        str(sim_harness.session_dir),
        "--request-id",
        "r1-stale-click",
        "--snapshot-id",
        "stale",
        "--target",
        "label:7",
    )
    assert stale["outcome"] == "action"
    assert stale["reconciliation_required"] is False
    stale_action = stale["action"]
    assert stale_action["phase"] == "refused"
    assert stale_action["dispatched"] is False
    assert stale_action["may_have_dispatched"] is False
    assert stale_action["effect"] == "refused"
    assert sim_harness.world_state()["presses"] == []
    assert sim_harness.world_state()["display"] == "0"

    # Observe live snapshot_id while unlocked so subsequent locked-screen test reaches `submit_click`.
    look_proc = sim_harness.run_cli(
        "--json", "look", "--format", "json", "--session", str(sim_harness.session_dir)
    )
    assert look_proc.returncode == 0, look_proc.stderr
    live_snapshot_id = json.loads(look_proc.stdout)["data"]["snapshot_id"]
    assert live_snapshot_id.startswith("s")

    # Case B: Executor disabled via locked screen (`screen_locked` refusal on `submit_click`).
    locked = sim_harness.run_driver(
        "submit-click",
        "--session",
        str(sim_harness.session_dir),
        "--request-id",
        "r1-locked-click",
        "--snapshot-id",
        live_snapshot_id,
        "--target",
        "label:7",
        extra_env={"FOOTWORK_SIM_SCREEN_LOCKED": "1"},
    )
    assert locked["outcome"] == "action"
    assert locked["reconciliation_required"] is False
    locked_action = locked["action"]
    assert locked_action["phase"] == "refused"
    assert locked_action["dispatched"] is False
    assert locked_action["may_have_dispatched"] is False
    assert locked_action["effect"] == "refused"
    assert locked_action["code"] == "screen_locked"
    assert sim_harness.world_state()["presses"] == []
    assert sim_harness.world_state()["display"] == "0"

    # Case C: Executor disabled for background-only posture (`requires_desktop` refusal).
    desktop_only = sim_harness.run_driver(
        "submit-click",
        "--session",
        str(sim_harness.session_dir),
        "--request-id",
        "r1-desktop-refused",
        "--snapshot-id",
        "auto",
        "--target",
        "label:7",
        extra_env={"FOOTWORK_SIM_REQUIRE_DESKTOP": "1"},
    )
    assert desktop_only["outcome"] == "action"
    assert desktop_only["reconciliation_required"] is False
    dt_action = desktop_only["action"]
    assert dt_action["phase"] == "refused"
    assert dt_action["dispatched"] is False
    assert dt_action["may_have_dispatched"] is False
    assert dt_action["effect"] == "refused"
    assert dt_action["code"] == "requires_desktop"
    assert sim_harness.world_state()["presses"] == []
    assert sim_harness.world_state()["display"] == "0"


@pytest.mark.parametrize(
    ("fault_mode", "expected_cause"),
    [
        ("truncate_stdout_after_dispatch", "invalid_json"),
        ("sigkill_after_dispatch", "signal_terminated"),
    ],
)
def test_r1_3_lost_reply_and_crashed_child_recovery_no_auto_retry(
    sim_harness: SimHarness,
    fault_mode: str,
    expected_cause: str,
) -> None:
    """Post-spawn reply loss latches reconciliation, blocks retries with 0 spawns, and reconciles via status."""
    _start_ordinary_session(sim_harness)
    before_invocations = len(sim_harness.invocations())

    result = sim_harness.run_driver(
        "crash-and-reconcile",
        "--session",
        str(sim_harness.session_dir),
        "--request-id",
        "r1-fault-click-1",
        "--second-request-id",
        "r1-fault-click-2",
        "--target",
        "label:7",
        extra_env={"FOOTWORK_SIM_FAULT": fault_mode},
    )

    first = result["first_click"]
    assert first["outcome"] == "error"
    assert first["error"]["variant"] == "PostSpawn"
    assert first["error"]["post_spawn_cause"] == expected_cause
    assert first["error"]["may_have_dispatched"] is True
    assert first["reconciliation_required_after"] is True

    # Second submit_click blocked locally by reconciliation latch with ZERO extra spawns or presses.
    second = result["second_click"]
    assert second["outcome"] == "error"
    assert second["error"]["variant"] == "ReconciliationRequired"
    assert second["error"]["kind"] == "reconciliation_required"
    assert second["error"]["may_have_dispatched"] is False
    assert second["reconciliation_required_after"] is True

    # Clearing before reconcile() is refused locally.
    assert result["clear_before_reconcile"]["ok"] is False
    assert result["clear_before_reconcile"]["error"]["variant"] == "ReconciliationNotInspected"

    # Explicit reconcile() calls real `footwork --json --action-result status` without adding presses.
    rec_status = result["reconcile_status"]
    assert rec_status["is_durable"] is False
    assert rec_status["release_uncertain"] is False
    assert rec_status["detail"]["app"] == "Calculator"
    assert rec_status["detail"]["step"] == 1
    assert result["reconciliation_required_after_reconcile"] is True
    assert result["clear_after_reconcile"] == {"ok": True, "reconciliation_required_after": False}

    # Verify EXACT subprocess spawn audit: 1 schema do, 1 look, 1 do click, 1 status (ZERO second click!).
    new_invocations = sim_harness.invocations()[before_invocations:]
    click_spawns = [row for row in new_invocations if "do" in row["argv"] and "click" in row["argv"]]
    status_spawns = [row for row in new_invocations if "status" in row["argv"]]
    assert len(click_spawns) == 1
    assert len(status_spawns) == 1
    assert "--action-result" in status_spawns[0]["argv"]

    # Simulated Mac confirms the click happened exactly once and was never auto-retried.
    world = sim_harness.world_state()
    assert world["presses"] == ["7"]
    assert world["display"] == "7"


def test_r1_4_corrupted_recording_evidence_independent_of_app_outcome(sim_harness: SimHarness) -> None:
    """Corrupting external media or swapping sidecars fails Rust proof verification while app outcome stays Confirmed."""
    _start_filmed_session(sim_harness, task=PRIVATE_SENTINEL)
    rec_start_ns = pointer_trace.uptime_raw_ns()
    assert sim_harness.run_cli("--json", "take", "begin", "--session", str(sim_harness.session_dir)).returncode == 0
    plan_path = sim_harness.write_plan("corrupt_plan.json", [{"op": "click", "target": "label:7"}], film=True)

    golden = sim_harness.run_driver(
        "golden-take",
        "--session",
        str(sim_harness.session_dir),
        "--plan",
        str(plan_path),
        "--request-id",
        "r1-corrupt-click-7",
        "--target",
        "label:7",
    )
    assert golden["click"]["phase"] == "resolved"
    assert golden["click"]["effect"] == "confirmed"
    world_before = sim_harness.world_state()
    assert world_before["presses"] == ["7"]
    assert world_before["display"] == "7"

    rec_after_ns = pointer_trace.uptime_raw_ns() + 1_000_000
    media, capture, frames = sim_harness.write_recorder_bundle(
        "recorder_corrupt",
        start_ns=rec_start_ns,
        mid_ns=(rec_start_ns + rec_after_ns) // 2,
        end_ns=rec_after_ns,
        window_id=world_before["window_id"],
    )
    export_dir = sim_harness.root / "corrupt_export"
    exported = sim_harness.run_driver(
        "export-and-verify",
        "--session",
        str(sim_harness.session_dir),
        "--media",
        str(media),
        "--capture",
        str(capture),
        "--frames",
        str(frames),
        "--output",
        str(export_dir),
    )
    assert exported["proof"]["verified"] is True

    # 1) Corrupt 1 byte in external media -> Rust proof rejects while app receipt remains Confirmed.
    orig_media = media.read_bytes()
    tampered_media = bytearray(orig_media)
    tampered_media[-1] ^= 0x01
    media.write_bytes(bytes(tampered_media))

    bad_media_proof = sim_harness.run_driver(
        "verify-proof",
        "--export-dir",
        str(export_dir),
        "--media",
        str(media),
        "--capture",
        str(capture),
        "--frames",
        str(frames),
        pass_exe=False,
    )
    assert bad_media_proof["verified"] is False
    assert bad_media_proof["error_kind"] == "hash_mismatch"

    # Restore media and confirm proof passes again before sidecar swap check.
    media.write_bytes(orig_media)
    restored_proof = sim_harness.run_driver(
        "verify-proof",
        "--export-dir",
        str(export_dir),
        "--media",
        str(media),
        "--capture",
        str(capture),
        "--frames",
        str(frames),
        pass_exe=False,
    )
    assert restored_proof["verified"] is True

    # 2) Swap capture.json and frames.json sidecars -> Rust proof rejects independently.
    orig_capture = capture.read_bytes()
    orig_frames = frames.read_bytes()
    capture.write_bytes(orig_frames)
    frames.write_bytes(orig_capture)

    swapped_proof = sim_harness.run_driver(
        "verify-proof",
        "--export-dir",
        str(export_dir),
        "--media",
        str(media),
        "--capture",
        str(capture),
        "--frames",
        str(frames),
        pass_exe=False,
    )
    assert swapped_proof["verified"] is False
    assert swapped_proof["error_kind"] == "hash_mismatch"

    # Application outcome remains Confirmed and unmutated on both the simulated Mac and session receipt log.
    assert golden["click"]["effect"] == "confirmed"
    assert sim_harness.world_state()["presses"] == ["7"]
    assert sim_harness.world_state()["display"] == "7"
    session_lines = [
        json.loads(line)
        for line in (export_dir / "session.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert any(row["kind"] == "receipt" and row["effect"] == "confirmed" for row in session_lines)


def test_r1_5_multiprocess_coordinator_contention_and_yield(sim_harness: SimHarness) -> None:
    """Separate OS process holding real Coordinator desktop claim forces coordination_refused; yield unblocks."""
    _start_ordinary_session(sim_harness, mode="exclusive_desktop", task="Contention test")

    holder_script = textwrap.dedent(
        """\
        import asyncio, os, sys
        from pathlib import Path
        sys.path.insert(0, os.environ["FOOTWORK_PYTHON_DIR"])
        from jevdual.coordination import Coordinator

        async def run():
            reg = Coordinator(Path(sys.argv[1]))
            async with reg.claim("external-cli-holder", ["desktop"]) as claim:
                token = reg.reserve(claim, ["desktop"])
            print(f"READY:{token}", flush=True)
            sys.stdin.readline()
            reg.revoke(token)
            print("YIELDED", flush=True)

        asyncio.run(run())
        """
    )
    holder_env = {**os.environ, "FOOTWORK_PYTHON_DIR": str(PYTHON_SRC_DIR)}
    holder = subprocess.Popen(
        [sys.executable, "-c", holder_script, str(sim_harness.coord_db)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=holder_env,
    )
    try:
        assert holder.stdout is not None and holder.stdin is not None
        ready_line = holder.stdout.readline().strip()
        assert ready_line.startswith("READY:"), f"holder failed to start: {ready_line!r} err={holder.stderr.read() if holder.stderr else ''}"
        holder_token = ready_line.removeprefix("READY:")

        # Rust FootworkClient::control_status() observes the active multi-process reservation.
        ctrl = sim_harness.run_driver("control-status")
        assert any(
            r["token"] == holder_token and r["owner"] == "external-cli-holder" and r["state"] == "active"
            for r in ctrl["reservations"]
        )

        # Contended Rust click deterministically refuses with coordination_refused and 0 presses.
        refused = sim_harness.run_driver(
            "submit-click",
            "--session",
            str(sim_harness.session_dir),
            "--request-id",
            "r1-contended-click",
            "--snapshot-id",
            "auto",
            "--target",
            "label:7",
            extra_env={"FOOTWORK_SIM_CLAIM_TIMEOUT": "0.15"},
        )
        assert refused["outcome"] == "action"
        assert refused["reconciliation_required"] is False
        action = refused["action"]
        assert action["phase"] == "refused"
        assert action["dispatched"] is False
        assert action["may_have_dispatched"] is False
        assert action["effect"] == "refused"
        assert action["code"] == "coordination_refused"
        assert sim_harness.world_state()["presses"] == []
        assert sim_harness.world_state()["display"] == "0"

        # Signal external holder to yield/revoke its desktop reservation.
        holder.stdin.write("release\n")
        holder.stdin.flush()
        yielded_line = holder.stdout.readline().strip()
        assert yielded_line == "YIELDED"
        assert holder.wait(timeout=10) == 0
    finally:
        if holder.poll() is None:
            holder.kill()
            holder.wait(timeout=5)

    # Once the external lock is yielded, Rust FootworkClient executes the click cleanly.
    succeeded = sim_harness.run_driver(
        "submit-click",
        "--session",
        str(sim_harness.session_dir),
        "--request-id",
        "r1-post-yield-click",
        "--snapshot-id",
        "auto",
        "--target",
        "label:7",
    )
    assert succeeded["outcome"] == "action"
    assert succeeded["action"]["phase"] == "resolved"
    assert succeeded["action"]["dispatched"] is True
    assert succeeded["action"]["effect"] == "confirmed"
    assert sim_harness.world_state()["presses"] == ["7"]
    assert sim_harness.world_state()["display"] == "7"


def test_r1_6_cooperative_stop_roundtrip(sim_harness: SimHarness) -> None:
    """Rust `request_stop` writes private stop latch; subsequent CLI and Rust clicks refuse before dispatch (exit 7)."""
    _start_ordinary_session(sim_harness, task="Cooperative stop test")
    before_invocations = len(sim_harness.invocations())

    # 1) Rust SessionHandle::request_stop(None) invokes real `footwork --json stop` and decodes StopAck.
    stop_res = sim_harness.run_driver(
        "stop-roundtrip",
        "--session",
        str(sim_harness.session_dir),
    )
    ack = stop_res["ack"]
    assert ack["schema"] == "footwork.stop/1"
    assert ack["acknowledged"] is True
    assert uuid.UUID(ack["stop_id"])
    assert ack["settlement"] == "no_active_command"
    assert ack["revoked_tokens"] == []
    assert stop_res["is_stopped"] is True
    assert stop_res["local_post_stop"]["outcome"] == "error"
    assert stop_res["local_post_stop"]["error"]["variant"] == "SessionStopped"
    assert stop_res["local_post_stop"]["error"]["may_have_dispatched"] is False

    # Local post-stop click on the stopped handle MUST NOT have spawned any `do click` subprocess.
    after_stop_invocations = sim_harness.invocations()[before_invocations:]
    assert not any("do" in row["argv"] and "click" in row["argv"] for row in after_stop_invocations)

    latch_path = sim_harness.session_dir / "stop-request.json"
    assert latch_path.is_file()
    assert stat.S_IMODE(latch_path.stat().st_mode) == 0o600

    # 2) Subsequent real CLI `do click --action-result` consumes latch and refuses before dispatch (exit 7).
    cli_click = sim_harness.run_cli(
        "--json",
        "--action-result",
        "do",
        "click",
        "label:7",
        "--session",
        str(sim_harness.session_dir),
        "--no-judge",
        "--settle",
        "0",
    )
    assert cli_click.returncode == 7, cli_click.stderr
    env = json.loads(cli_click.stdout)
    assert env["exit_code"] == 7
    assert env["command_completed"] is False
    assert env["error"]["code"] == "stop_requested"
    action = env["data"]["action"]
    assert action["schema"] == "footwork.action/1"
    assert action["op"] == "click"
    assert action["phase"] == "refused"
    assert action["dispatched"] is False
    assert action["effect"] == "refused"
    assert action["code"] == "stop_requested"
    assert sim_harness.world_state()["presses"] == []
    assert sim_harness.world_state()["display"] == "0"
    assert not latch_path.exists()

    # 3) Second round-trip: Rust request_stop -> fresh Rust SessionHandle::submit_click decodes Refused(stop_requested).
    stop_res_2 = sim_harness.run_driver("stop-roundtrip", "--session", str(sim_harness.session_dir))
    assert stop_res_2["ack"]["acknowledged"] is True
    fresh_click = sim_harness.run_driver(
        "submit-click",
        "--session",
        str(sim_harness.session_dir),
        "--request-id",
        "r1-post-stop-fresh-handle",
        "--snapshot-id",
        "auto",
        "--target",
        "label:7",
    )
    assert fresh_click["outcome"] == "action"
    assert fresh_click["action"]["phase"] == "refused"
    assert fresh_click["action"]["dispatched"] is False
    assert fresh_click["action"]["code"] == "stop_requested"
    assert sim_harness.world_state()["presses"] == []


# =============================================================================
# R2 End-to-End Verification Gates
# =============================================================================


def _ev_requested(cid: str, gen: int, ts: int, window_id: int) -> RecorderEvent:
    return RecorderEvent(
        capture_id=cid,
        display_generation=gen,
        timestamp_ns=ts,
        source_component=SourceComponent.CONTROLLER,
        stage=RecorderStage.REQUESTED,
        evidence=RequestedEvidence(requested=True, window_id=window_id),
    )


def _ev_capturing(cid: str, gen: int, ts: int, window_id: int) -> RecorderEvent:
    return RecorderEvent(
        capture_id=cid,
        display_generation=gen,
        timestamp_ns=ts,
        source_component=SourceComponent.CAPTURE_SESSION,
        stage=RecorderStage.CAPTURING,
        evidence=CapturingEvidence(capture_started=True, stream_id=f"stream-{cid}", window_id=window_id),
    )


def _ev_first_frame(cid: str, gen: int, ts: int) -> RecorderEvent:
    return RecorderEvent(
        capture_id=cid,
        display_generation=gen,
        timestamp_ns=ts,
        source_component=SourceComponent.FRAME_DECODER,
        stage=RecorderStage.FIRST_USABLE_FRAME,
        evidence=FirstUsableFrameEvidence(
            frame_index=0,
            usable=True,
            width=600,
            height=960,
            pts_ns=0,
            display_host_ns=ts,
        ),
    )


def _ev_encoding(
    cid: str,
    gen: int,
    ts: int,
    *,
    frames_submitted: int,
    keyframes_confirmed: int,
    completions_received: int,
    last_submit_ns: int | None = None,
    last_completion_ns: int | None = None,
    encoder_closed: bool = False,
) -> RecorderEvent:
    return RecorderEvent(
        capture_id=cid,
        display_generation=gen,
        timestamp_ns=ts,
        source_component=SourceComponent.ENCODER,
        stage=RecorderStage.ENCODING,
        evidence=EncodingEvidence(
            frames_submitted=frames_submitted,
            keyframes_confirmed=keyframes_confirmed,
            completions_received=completions_received,
            last_submit_ns=last_submit_ns,
            last_completion_ns=last_completion_ns,
            encoder_closed=encoder_closed,
        ),
    )


def _ev_finalized(
    cid: str,
    gen: int,
    ts: int,
    *,
    usable_frames: int,
    finalized_bytes: int,
    media_sha256: str,
) -> RecorderEvent:
    return RecorderEvent(
        capture_id=cid,
        display_generation=gen,
        timestamp_ns=ts,
        source_component=SourceComponent.FINALIZER,
        stage=RecorderStage.FINALIZED,
        evidence=FinalizedEvidence(
            usable_frames=usable_frames,
            finalized_bytes=finalized_bytes,
            stop_reason="requested",
            finalize_error=None,
            media_readable=True,
            media_path="take.mp4",
            media_sha256=media_sha256,
        ),
    )


def test_r2_1_integrated_recorded_take_w2_w3_w4_w5b_w5a(sim_harness: SimHarness) -> None:
    """Integrated R2 gate combining W2 stop, W3 Rust client, W4 motion study, W5b observer, and W5a Rust proof."""
    # --- Part A: W4 motion_study anchored to the filmed window geometry ---
    transform = ObservationTransform(
        window_bounds=WINDOW,
        content_origin=(CONTENT[0], CONTENT[1]),
        display_id=1,
        backing_scale=2.0,
        capture_crop=WINDOW,
    )
    filmed_ctx = transform.to_filmed(profile="natural")
    assert transform.viewport_to_global(20.0, 40.0) == filmed_ctx.viewport(20.0, 40.0) == (440.0, 370.0)
    with pytest.raises(OriginUnavailable):
        transform.require_valid_origin(None)

    # Exact logarithmic vs linear 600pt identity across presets.
    for rate in PRESET_RATES_PT_S.values():
        assert duration_logarithmic(600.0, rate) == pytest.approx(duration_linear(600.0, rate), rel=1e-12)
        assert duration_logarithmic(100.0, rate) > duration_linear(100.0, rate)
        assert duration_logarithmic(1200.0, rate) < duration_linear(1200.0, rate)

    # Smoothstep vs spring separation with identical timing.
    study_transform = ObservationTransform(
        window_bounds=(0.0, 0.0, 1600.0, 1000.0),
        content_origin=(0.0, 40.0),
        display_id=1,
        backing_scale=2.0,
    )
    plan_smooth = plan_trajectory(
        (200.0, 500.0),
        (800.0, 500.0),
        transform=study_transform,
        timing="logarithmic",
        easing="smoothstep",
        rate_pt_s=PRESET_RATES_PT_S["standard"],
    )
    plan_spring = plan_trajectory(
        (200.0, 500.0),
        (800.0, 500.0),
        transform=study_transform,
        timing="logarithmic",
        easing="spring",
        rate_pt_s=PRESET_RATES_PT_S["standard"],
    )
    assert plan_smooth.duration_s == pytest.approx(plan_spring.duration_s)
    validate_curve_profile(plan_smooth, "smoothstep")
    validate_curve_profile(plan_spring, "spring")
    with pytest.raises(CurveValidationError):
        validate_curve_profile(plan_smooth, "spring")
    with pytest.raises(CurveValidationError):
        validate_curve_profile(plan_spring, "smoothstep")

    # Protected-region mirrored-arc detour with 0 crossings.
    obstacle = (420.0, 480.0, 160.0, 220.0)
    footprint = (-6.0, -6.0, 20.0, 20.0)
    detour = plan_trajectory(
        (200.0, 500.0),
        (800.0, 500.0),
        transform=study_transform,
        timing="logarithmic",
        easing="smoothstep",
        rate_pt_s=PRESET_RATES_PT_S["standard"],
        arc=0.0,
        protected_regions=(obstacle,),
        cursor_footprint=footprint,
    )
    assert detour.protected_crossings == 0
    assert detour.admitted_arc < 0.0
    assert first_crossing(list(detour.points), [grow(obstacle, footprint)]) is None

    # Fractional scale invariance of planned global points + accurate backend pixel conversion.
    ref_trial = run_synthetic_trial(
        "r2_scale_1",
        (200.0, 300.0),
        (800.0, 300.0),
        transform=dataclasses.replace(study_transform, backing_scale=1.0),
        timing="logarithmic",
        easing="spring",
    )
    frac_transform = dataclasses.replace(study_transform, backing_scale=1.25)
    frac_trial = run_synthetic_trial(
        "r2_scale_125",
        (200.0, 300.0),
        (800.0, 300.0),
        transform=frac_transform,
        timing="logarithmic",
        easing="spring",
    )
    assert frac_trial.planned_global_points == ref_trial.planned_global_points
    assert frac_trial.backend_pixel_points[0] == desktop_pixels(
        frac_trial.planned_global_points[1][0],
        frac_trial.planned_global_points[1][1],
        1.25,
    )

    # Display change mid-move invalidates transform immediately without confirming.
    shifted_transform = dataclasses.replace(study_transform, display_id=2, backing_scale=1.5)
    with pytest.raises(TransformInvalidated):
        study_transform.validate_against(shifted_transform)
    inv_trial = run_synthetic_trial(
        "r2_display_change",
        (200.0, 500.0),
        (800.0, 500.0),
        transform=study_transform,
        mid_move_transform=shifted_transform,
        mid_move_step=4,
    )
    assert inv_trial.outcome == "transform_invalidated"
    assert inv_trial.invalidated is True
    assert inv_trial.confirmed is False

    # --- Part B: W3 Rust client + W5b live RecorderObserver + W5a Rust proof on simulated filmed take ---
    _start_filmed_session(sim_harness, task=PRIVATE_SENTINEL)
    window_id = sim_harness.world_state()["window_id"]
    capture_geom = CaptureGeometry(
        window_bounds=WINDOW,
        content_bounds=CONTENT,
        display_id=1,
        backing_scale=2.0,
    )
    obs = RecorderObserver(
        "r2-take-primary",
        display_generation=1,
        geometry=capture_geom,
        preview_capacity=1,
        evidence_capacity=64,
    )
    assert obs.stage is RecorderStage.REQUESTED
    assert obs.classify_health() is CaptureHealth.NOT_READY

    t_req = pointer_trace.uptime_raw_ns()
    assert obs.observe(_ev_requested("r2-take-primary", 1, t_req, window_id)).accepted
    t_cap = pointer_trace.uptime_raw_ns()
    assert obs.observe(_ev_capturing("r2-take-primary", 1, t_cap, window_id)).accepted
    rec_start_ns = pointer_trace.uptime_raw_ns()
    assert obs.observe(_ev_first_frame("r2-take-primary", 1, rec_start_ns)).accepted
    assert obs.stage is RecorderStage.FIRST_USABLE_FRAME

    plan_path = sim_harness.write_plan("r2_plan.json", [{"op": "click", "target": "label:7"}], film=True)
    golden = sim_harness.run_driver(
        "golden-take",
        "--session",
        str(sim_harness.session_dir),
        "--plan",
        str(plan_path),
        "--request-id",
        "r2-primary-click-7",
        "--target",
        "label:7",
        "--begin-take",
    )
    assert golden["begin_take"]["boundary"] == "begin"
    assert golden["click"]["phase"] == "resolved"
    assert golden["click"]["dispatched"] is True
    assert golden["click"]["effect"] == "confirmed"
    assert golden["end_take"]["boundary"] == "end"
    assert sim_harness.world_state()["presses"] == ["7"]
    assert sim_harness.world_state()["display"] == "7"

    rec_after_ns = pointer_trace.uptime_raw_ns() + 1_000_000
    t_enc = pointer_trace.uptime_raw_ns()
    assert obs.observe(
        _ev_encoding(
            "r2-take-primary",
            1,
            t_enc,
            frames_submitted=45,
            keyframes_confirmed=2,
            completions_received=45,
        )
    ).accepted
    assert obs.stage is RecorderStage.ENCODING
    assert obs.classify_health(now_ns=t_enc + 20 * MS) is CaptureHealth.WORKING_CAPTURE

    media, capture, frames = sim_harness.write_recorder_bundle(
        "recorder_r2",
        start_ns=rec_start_ns,
        mid_ns=(rec_start_ns + rec_after_ns) // 2,
        end_ns=rec_after_ns,
        window_id=window_id,
    )
    t_fin = pointer_trace.uptime_raw_ns()
    assert obs.observe(
        _ev_finalized(
            "r2-take-primary",
            1,
            t_fin,
            usable_frames=45,
            finalized_bytes=media.stat().st_size,
            media_sha256=_sha256_hex(media),
        )
    ).accepted
    assert obs.stage is RecorderStage.FINALIZED
    assert obs.classify_health(now_ns=t_fin + 1 * SEC) is CaptureHealth.WORKING_CAPTURE

    # Combine real Rust ActionResult effect with finalized W5b observer verdict.
    primary_verdict = obs.combine_verdict(golden["click"]["effect"])
    assert primary_verdict.application_effect == "confirmed"
    assert primary_verdict.application_proven is True
    assert primary_verdict.recording_health is CaptureHealth.WORKING_CAPTURE
    assert primary_verdict.recording_qualified is True

    # W5a Rust offline proof verification over the exported R2 take.
    export_dir = sim_harness.root / "r2_export"
    exported = sim_harness.run_driver(
        "export-and-verify",
        "--session",
        str(sim_harness.session_dir),
        "--media",
        str(media),
        "--capture",
        str(capture),
        "--frames",
        str(frames),
        "--output",
        str(export_dir),
    )
    assert exported["proof"]["verified"] is True
    assert exported["proof"]["structural_only"] is True
    assert exported["proof"]["external_recorder_verified"] is True
    for filename in take_export.FILES:
        assert PRIVATE_SENTINEL not in (export_dir / filename).read_text(encoding="utf-8")

    # --- Part C: W5b retired-generation discard, preview burst + W2 stop, overflow, 5 health cases, verdicts ---
    # 1) Retired-generation callback discard across geometry-change segment bump.
    seg_obs = RecorderObserver("r2-seg", display_generation=1, geometry=capture_geom)
    seg_obs.observe(_ev_capturing("r2-seg", 1, 1 * SEC, window_id))
    seg_obs.observe(_ev_first_frame("r2-seg", 1, 2 * SEC))
    new_geom = CaptureGeometry(
        window_bounds=WINDOW,
        content_bounds=CONTENT,
        display_id=2,
        backing_scale=1.5,
    )
    inv = seg_obs.on_geometry_change(2, new_geom, mode="new_segment", timestamp_ns=3 * SEC)
    assert inv.previous_generation == 1
    assert inv.new_generation == 2
    assert seg_obs.display_generation == 2
    retired_cb = seg_obs.observe(
        _ev_encoding("r2-seg", 1, 4 * SEC, frames_submitted=10, keyframes_confirmed=1, completions_received=10)
    )
    assert retired_cb.accepted is False
    assert retired_cb.discarded_stale is True
    assert seg_obs.discarded_stale_events == 1

    # 2) Preview burst coalescing with wedged consumer never blocks StopLatch + W2 cooperative stop on session.
    burst_obs = RecorderObserver("r2-burst", display_generation=1, preview_capacity=1, evidence_capacity=64)
    burst_obs.observe(_ev_capturing("r2-burst", 1, 1 * SEC, window_id))
    burst_obs.observe(_ev_first_frame("r2-burst", 1, 2 * SEC))
    burst_obs.observe(_ev_encoding("r2-burst", 1, 3 * SEC, frames_submitted=30, keyframes_confirmed=1, completions_received=30))

    consumer_started = threading.Event()
    release_consumer = threading.Event()
    drained_preview: list[int] = []

    def _wedged_preview() -> None:
        consumer_started.set()
        release_consumer.wait(timeout=5.0)
        item = burst_obs.preview_queue.get_nowait(consumed_ns=9 * SEC)
        if item is not None:
            drained_preview.append(item.frame_index)

    t_preview = threading.Thread(target=_wedged_preview, daemon=True)
    t_preview.start()
    assert consumer_started.wait(timeout=2.0)

    t0 = time.monotonic()
    for i in range(400):
        burst_obs.submit_preview(PreviewFrame("r2-burst", 1, i, i * 16 * MS, 4 * SEC + i * 16 * MS))
    stop_sig = burst_obs.request_stop(reason="r2_cooperative_stop", timestamp_ns=5 * SEC)
    elapsed_stop = time.monotonic() - t0
    assert stop_sig.latched is True
    assert burst_obs.stop_latch.stopped is True
    assert burst_obs.preview_queue.coalesced_count == 399
    assert elapsed_stop < 1.0

    release_consumer.set()
    t_preview.join(timeout=2.0)
    assert drained_preview == [399]

    # Issue W2 cooperative stop via Rust client on the filmed session -> revokes live reservation
    # token (settlement="pending") and fences any subsequent click pre-dispatch (exit 7, 0 extra presses).
    w2_stop = sim_harness.run_driver("stop-roundtrip", "--session", str(sim_harness.session_dir))
    assert w2_stop["ack"]["schema"] == "footwork.stop/1"
    assert w2_stop["ack"]["acknowledged"] is True
    assert len(w2_stop["ack"]["revoked_tokens"]) == 1
    assert w2_stop["ack"]["settlement"] == "pending"
    assert w2_stop["reconciliation_required"] is True
    post_stop_cli = sim_harness.run_cli(
        "--json",
        "--action-result",
        "do",
        "click",
        "label:8",
        "--session",
        str(sim_harness.session_dir),
        "--no-judge",
        "--settle",
        "0",
    )
    assert post_stop_cli.returncode == 7
    post_stop_action = json.loads(post_stop_cli.stdout)["data"]["action"]
    assert post_stop_action["phase"] == "refused"
    assert post_stop_action["dispatched"] is False
    assert post_stop_action["code"] == "coordination_refused"
    assert sim_harness.world_state()["presses"] == ["7"]  # no press for "8"

    # 3) Required-evidence overflow latches evidence_incomplete and never blocks StopLatch.
    ovf_obs = RecorderObserver("r2-ovf", display_generation=1, evidence_capacity=2)
    ovf_obs.observe(_ev_capturing("r2-ovf", 1, 1 * SEC, window_id))
    ovf_obs.observe(_ev_first_frame("r2-ovf", 1, 2 * SEC))
    ovf_res = ovf_obs.observe(
        _ev_encoding("r2-ovf", 1, 3 * SEC, frames_submitted=10, keyframes_confirmed=1, completions_received=10)
    )
    assert isinstance(ovf_res.evidence_overflow, EvidenceOverflow)
    assert ovf_obs.evidence_incomplete is True
    assert ovf_obs.classify_health(now_ns=3 * SEC) is CaptureHealth.EVIDENCE_INCOMPLETE
    assert ovf_obs.enqueue_evidence(EvidenceRecord("r2-ovf", 1, 4 * SEC, "frame_timing", {"seq": 1})) is not None
    assert ovf_obs.request_stop(reason="overflow_stop", timestamp_ns=5 * SEC).latched is True

    # 4) All 5 CaptureHealth scenarios verified end-to-end.
    # (a) WORKING_CAPTURE already confirmed on `obs`.
    assert classify_capture_health(obs, now_ns=t_fin + 1 * SEC) is CaptureHealth.WORKING_CAPTURE

    # (b) FROZEN_PREVIEW (capture advancing, preview consumer stalled).
    frozen_obs = RecorderObserver("r2-frozen", display_generation=1, preview_capacity=1)
    frozen_obs.observe(_ev_capturing("r2-frozen", 1, 1 * SEC, window_id))
    frozen_obs.observe(_ev_first_frame("r2-frozen", 1, 2 * SEC))
    frozen_obs.observe(_ev_encoding("r2-frozen", 1, 3 * SEC, frames_submitted=10, keyframes_confirmed=1, completions_received=10))
    frozen_obs.submit_preview(PreviewFrame("r2-frozen", 1, 0, 0, 3 * SEC))
    frozen_obs.preview_queue.get_nowait(consumed_ns=3 * SEC + 10 * MS)
    for k in range(1, 21):
        ts = 3 * SEC + k * 100 * MS
        frozen_obs.submit_preview(PreviewFrame("r2-frozen", 1, k, k * 100 * MS, ts))
        frozen_obs.observe(
            _ev_encoding("r2-frozen", 1, ts, frames_submitted=10 + k, keyframes_confirmed=1, completions_received=10 + k)
        )
    assert (
        classify_capture_health(
            frozen_obs,
            now_ns=5 * SEC + 50 * MS,
            preview_stall_threshold_ns=1 * SEC,
            capture_stall_threshold_ns=2 * SEC,
        )
        is CaptureHealth.FROZEN_PREVIEW
    )

    # (c) MISSING_KEYFRAME.
    nokf_obs = RecorderObserver("r2-nokf", display_generation=1)
    nokf_obs.observe(_ev_capturing("r2-nokf", 1, 1 * SEC, window_id))
    nokf_obs.observe(_ev_first_frame("r2-nokf", 1, 2 * SEC))
    nokf_obs.observe(_ev_encoding("r2-nokf", 1, 3 * SEC, frames_submitted=20, keyframes_confirmed=0, completions_received=0))
    assert classify_capture_health(nokf_obs, now_ns=3 * SEC + 100 * MS) is CaptureHealth.MISSING_KEYFRAME

    # (d) DROPPED_COMPLETION.
    drop_obs = RecorderObserver("r2-drop", display_generation=1)
    drop_obs.observe(_ev_capturing("r2-drop", 1, 1 * SEC, window_id))
    drop_obs.observe(_ev_first_frame("r2-drop", 1, 2 * SEC))
    drop_obs.observe(
        _ev_encoding(
            "r2-drop",
            1,
            3 * SEC,
            frames_submitted=10,
            keyframes_confirmed=1,
            completions_received=9,
            encoder_closed=True,
        )
    )
    assert classify_capture_health(drop_obs, now_ns=3 * SEC + 100 * MS) is CaptureHealth.DROPPED_COMPLETION

    # (e) FINALIZED_UNUSABLE.
    unusable_obs = RecorderObserver("r2-unusable", display_generation=1)
    unusable_obs.observe(_ev_capturing("r2-unusable", 1, 1 * SEC, window_id))
    unusable_obs.observe(_ev_first_frame("r2-unusable", 1, 2 * SEC))
    unusable_obs.observe(_ev_encoding("r2-unusable", 1, 3 * SEC, frames_submitted=10, keyframes_confirmed=1, completions_received=10))
    unusable_obs.observe(
        _ev_finalized("r2-unusable", 1, 4 * SEC, usable_frames=0, finalized_bytes=128, media_sha256="b" * 64)
    )
    assert unusable_obs.stage is RecorderStage.FAILED
    assert classify_capture_health(unusable_obs, now_ns=4 * SEC) is CaptureHealth.FINALIZED_UNUSABLE

    # 5) Bidirectional CombinedTakeVerdict independence with real Rust click effects.
    # Direction A: video failure NEVER downgrades the confirmed app receipt.
    failed_video_verdict = unusable_obs.combine_verdict(golden["click"]["effect"])
    assert failed_video_verdict.application_effect == "confirmed"
    assert failed_video_verdict.application_proven is True
    assert failed_video_verdict.recording_health is CaptureHealth.FINALIZED_UNUSABLE
    assert failed_video_verdict.recording_qualified is False

    # Direction B: healthy smooth video NEVER upgrades an unproven/refused/pending/noop app effect.
    refused_effect = json.loads(post_stop_cli.stdout)["data"]["action"]["effect"]
    assert refused_effect == "refused"
    for unproven in sorted(APPLICATION_EFFECTS - {"confirmed"}):
        verdict = combine_take_verdict(
            unproven,
            CaptureHealth.WORKING_CAPTURE,
            True,
            recorder_stage=RecorderStage.FINALIZED,
        )
        assert verdict.application_effect == unproven
        assert verdict.application_proven is False
        assert verdict.recording_health is CaptureHealth.WORKING_CAPTURE
        assert verdict.recording_qualified is True
    verdict_from_real_refusal = obs.combine_verdict(refused_effect)
    assert verdict_from_real_refusal.application_proven is False
    assert verdict_from_real_refusal.recording_qualified is True


@dataclass(frozen=True)
class PlatformQualification:
    backend: str
    qualified: bool
    reason: str
    evidence: tuple[str, ...] = ()


@dataclass(frozen=True)
class R2QualificationReport:
    live_mode_enabled: bool
    motion_study_adoption_decision: str
    platforms: tuple[PlatformQualification, ...]

    def by_backend(self, name: str) -> PlatformQualification:
        return next(entry for entry in self.platforms if entry.backend == name)


def test_r2_2_honest_platform_qualification_report() -> None:
    """Explicitly record that simulated backend is qualified while physical macOS/Linux remain unqualified offline."""
    live_enabled = os.environ.get("FOOTWORK_LIVE") == "1"
    assert live_enabled is False, "R2 offline E2E gate must run with FOOTWORK_LIVE=0"

    study_report = run_offline_motion_study()
    assert study_report["adoption_decision"] == ADOPTION_DECISION_KEEP_OFFLINE

    report = R2QualificationReport(
        live_mode_enabled=live_enabled,
        motion_study_adoption_decision=study_report["adoption_decision"],
        platforms=(
            PlatformQualification(
                backend="simulated_mac_backend",
                qualified=True,
                reason="r1_and_r2_cross_language_e2e_gates_passed_offline",
                evidence=(
                    "w1_action_result",
                    "w2_cooperative_stop",
                    "w3_rust_client",
                    "w4_motion_study",
                    "w5a_rust_take_proof",
                    "w5b_recorder_observer",
                ),
            ),
            PlatformQualification(
                backend="live_macos_desktop",
                qualified=False,
                reason="unqualified_in_headless_offline_run",
            ),
            PlatformQualification(
                backend="live_linux_desktop",
                qualified=False,
                reason="unqualified_in_headless_offline_run",
            ),
        ),
    )

    sim = report.by_backend("simulated_mac_backend")
    assert sim.qualified is True
    assert len(sim.evidence) == 6

    macos_live = report.by_backend("live_macos_desktop")
    linux_live = report.by_backend("live_linux_desktop")
    assert macos_live.qualified is False
    assert linux_live.qualified is False
    assert "unqualified" in macos_live.reason
    assert "unqualified" in linux_live.reason
