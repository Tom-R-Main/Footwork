"""Offline integration tests for v2 persistent-pacing mode wiring (pflow / pmixed)."""

from __future__ import annotations

import asyncio
import contextvars
import hashlib
import json
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from jevdual import (
    browser_driver,
    cli,
    linux_scene_session,
    linux_x11_helper,
    typed_input,
)

from evals.film_take import Refused, _warm_worker, phase_evidence, warm_commands
from scripts.linux import portable_capture, portable_check_timing, portable_proof, portable_supervisor
from tests.test_linux_persistent_scene import check as scene_check
from tests.test_linux_persistent_scene import jeepney, world  # noqa: F401


@pytest.mark.parametrize("mode", [
    "capture_pflow_harbor",
    "capture_pflow_folio",
    "capture_pmixed_harbor",
    "capture_pmixed_folio",
])
def test_v2_modes_registered_and_baseline_flow_unchanged(mode: str) -> None:
    layout = "harbor" if mode.endswith("_harbor") else "folio"
    assert portable_supervisor.MODES[mode] == layout
    assert mode in portable_supervisor.FLOW_MODES
    assert mode in portable_supervisor.PERSISTENT_MODES
    assert mode in portable_supervisor.ONCE_MODES
    assert mode in portable_supervisor.PACED_MODES
    assert mode in portable_supervisor.WARM_MODES
    assert mode in portable_supervisor.RATED_MODES
    assert portable_supervisor.capture_profile(mode) == "efficient"
    assert (mode in portable_supervisor.PFLOW_MODES) is ("_pflow_" in mode)
    assert (mode in portable_supervisor.PMIXED_MODES) is ("_pmixed_" in mode)

    # Baseline flow modes stay outside PERSISTENT_MODES / PFLOW_MODES / PMIXED_MODES.
    for baseline in ("capture_flow_harbor", "capture_flow_folio"):
        assert baseline in portable_supervisor.FLOW_MODES
        assert baseline not in portable_supervisor.PERSISTENT_MODES
        assert baseline not in portable_supervisor.PFLOW_MODES
        assert baseline not in portable_supervisor.PMIXED_MODES


def test_portable_browser_sh_accepts_v2_modes() -> None:
    script = (Path(__file__).resolve().parents[1] / "scripts/linux/portable_browser.sh").read_text(encoding="utf-8")
    for mode in ("capture_pflow_harbor", "capture_pflow_folio", "capture_pmixed_harbor", "capture_pmixed_folio"):
        # Appears in runner case, --measure-phases case, and --measure-checks case.
        assert script.count(mode) == 3


@pytest.mark.parametrize("mixed", [False, True])
def test_warm_worker_invoke_binds_scene_session_across_commands_and_to_thread(
    world, monkeypatch: pytest.MonkeyPatch, mixed: bool  # noqa: F811
) -> None:
    """Worker(fast=True, ...) + linux_scene_session hits bus_opens == 1 and fast_hits > 0 via asyncio.to_thread."""
    observed: list[tuple[bool, str | None, contextvars.Context]] = []

    def fake_main(_args: list[str]) -> int:
        # Mirror BrowserBridge._scene() running scene checks via asyncio.to_thread inside cli.main.
        async def run_two_scene_checks() -> None:
            for delivered in (False, True):
                assert await asyncio.to_thread(scene_check, world, delivered=delivered) is None

        asyncio.run(run_two_scene_checks())
        cadence_scope = typed_input._CADENCE.get()
        observed.append((
            browser_driver.fast_pacing_enabled(),
            cadence_scope.name if cadence_scope is not None else None,
            contextvars.copy_context(),
        ))
        print("{}")
        return 0

    monkeypatch.setattr(cli, "main", fake_main)
    with linux_scene_session.linux_scene_session(enabled=True, x11_helper=False) as scene:
        assert scene is not None
        for _ in range(5):
            code, reply = _warm_worker.invoke(
                "do", [], fast=True, mixed=mixed, scene_session=scene,
            )
            assert code == 0 and reply == {}
        assert len(world.connections) == 1
        assert scene.stats.opens == 1
        assert scene.stats.full_walks == 1
        assert scene.stats.leaf_passes == 9

    assert len(observed) == 5
    assert all(fast_on is True for fast_on, _, _ in observed)
    assert all(cad == ("natural" if mixed else None) for _, cad, _ in observed)
    # Every copied context sees fast_pacing, typing_cadence, and scene_session retired after exit.
    for _, _, ctx in observed:
        assert ctx.run(browser_driver.fast_pacing_enabled) is False
        scope = ctx.run(typed_input._CADENCE.get)
        assert scope is None or scope.name is None
        assert ctx.run(linux_scene_session.active_scene_session) is None


def test_geometry_reader_opens_scene_session_for_persistent_modes_only(
    world, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    class _DummyX11:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

    monkeypatch.setattr(linux_x11_helper, "x11_window_context", lambda: _DummyX11())

    with portable_capture.geometry_reader("capture_flow_harbor") as baseline_scene:
        assert baseline_scene is None
        assert linux_scene_session.active_scene_session() is None

    with portable_capture.geometry_reader("capture_pflow_harbor") as pflow_scene:
        assert pflow_scene is not None
        assert linux_scene_session.active_scene_session() is pflow_scene
        # Foreground check + daemon observer thread check share one open session cleanly.
        assert scene_check(world, delivered=False) is None
        errors: list[BaseException] = []

        def daemon_check() -> None:
            try:
                with pflow_scene.bind():
                    assert scene_check(world, delivered=True) is None
                    assert scene_check(world, delivered=False) is None
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)

        t = threading.Thread(target=daemon_check, daemon=True)
        t.start()
        t.join()
        assert not errors
        assert pflow_scene.stats.opens == 1
        assert pflow_scene.stats.full_walks == 1
        assert pflow_scene.stats.leaf_passes == 2

    assert pflow_scene.usable() is False


def _synthetic_phases(name: str, shot: Any, start: int, end: int, *, mixed: bool) -> list[list[object]]:
    """Build valid exclusive command-local spans accepted by phase_evidence.summarize."""
    t = start
    if name == "look":
        return [["bind", t, t + 10], ["observe", t + 10, t + 20], ["release", t + 20, end]]
    if name == "preflight":
        labels = ["preflight.load", "preflight.guard", "preflight.bind",
                  "preflight.observe", "preflight.step", "preflight.release"]
        step = (end - start) // len(labels)
        return [[lab, start + i * step, start + (i + 1) * step if i + 1 < len(labels) else end]
                for i, lab in enumerate(labels)]
    is_type = bool(shot and shot.op == "type")
    spans: list[list[object]] = [
        ["bind", t, t + 10],
        ["ready" if is_type else "observe", t + 10, t + 20],
        ["targeting", t + 20, t + 40],
        ["targeting.authorize", t + 25, t + 35],
        ["dispatch", t + 40, t + 120],
    ]
    if is_type:
        if mixed:
            spans.extend([
                ["typing.send", t + 45, t + 60],
                ["typing.pause", t + 60, t + 80],
                ["typing.send", t + 80, t + 100],
            ])
        else:
            spans.append(["typing.send", t + 45, t + 80])
    spans.extend([
        ["log", t + 120, t + 130],
        ["result", t + 130, t + 160],
        ["wait.observe", t + 135, t + 150],
        ["log", t + 160, t + 170],
        ["confirmation", t + 170, t + 180],
        ["hold", t + 180, t + 190],
        ["log", t + 190, t + 200],
        ["release", t + 200, end],
    ])
    return spans


@pytest.mark.parametrize("mode", [
    "capture_pflow_harbor",
    "capture_pflow_folio",
    "capture_pmixed_harbor",
    "capture_pmixed_folio",
])
def test_portable_proof_validates_v2_guest_stamps_and_cadence(tmp_path: Path, mode: str) -> None:
    layout = "harbor" if mode.endswith("_harbor") else "folio"
    mixed = mode in portable_supervisor.PMIXED_MODES
    commit = "a" * 40
    sha_hex = "b" * 64

    # Build a full 37-command stamp file matching warm_commands.script("journey").
    commands: list[dict[str, object]] = []
    events: list[dict[str, object]] = []
    t = 1_000
    commands.append({"command": "start", "exit_code": 0, "request_ns": t, "return_ns": t + 50})
    t += 100
    plan = warm_commands.script("journey")
    expected = next(plan)
    action_idx = 0
    seen_do = False
    while expected:
        name, shot = expected
        if name == "do" and not seen_do:
            seen_do = True
            take_start = t + 20
            commands.append({"command": "take begin", "exit_code": 0, "request_ns": t, "return_ns": t + 50})
            events.append({"what": "take_start", "host_ns": take_start})
            t += 100
        ready = not (name == "preflight" and shot.probe)
        row: dict[str, object] = {
            "command": name,
            "exit_code": 0 if ready else 4,
            "request_ns": t,
            "started_ns": t + 10,
            "ended_ns": t + 260,
            "return_ns": t + 280,
            "phases": _synthetic_phases(name, shot, t + 10, t + 260, mixed=mixed),
            "phase_mode": mode,
        }
        if name == "preflight":
            row["preflight_sha256"] = sha_hex
        if name == "do":
            action_idx += 1
            aid = f"a{action_idx}"
            row["action_id"] = aid
            events.append({"what": "action_start", "action_id": aid, "host_ns": t + 20})
            if shot.op == "type":
                events.append({"what": "typed", "action_id": aid, "host_ns": t + 100, "bursts": 2 if mixed else 1})
            events.append({"what": "action_end", "action_id": aid, "host_ns": t + 240})
        commands.append(row)
        t += 400
        try:
            expected = plan.send(ready)
        except StopIteration:
            break
    take_end = t + 20
    commands.append({"command": "take end", "exit_code": 0, "request_ns": t, "return_ns": t + 50})
    events.append({"what": "take_end", "host_ns": take_end})
    t += 100
    commands.append({"command": "done", "exit_code": 0, "request_ns": t, "return_ns": t + 50})

    stamps_obj = {
        "schema": warm_commands.SCHEMA,
        "route": "journey",
        "clock": "CLOCK_MONOTONIC",
        "commands": commands,
        "ledger_sha256": sha_hex,
    }
    stamps_bytes = (json.dumps(stamps_obj, sort_keys=True) + "\n").encode("utf-8")
    stamps_path = tmp_path / warm_commands.STAMPS
    stamps_path.write_bytes(stamps_bytes)
    stamps_path.chmod(0o600)
    stamps_sha = hashlib.sha256(stamps_bytes).hexdigest()

    # Build exact private guard-stamps.json matching command schedule intervals.
    guard_rows: list[list[int]] = []
    for (lo, hi), count in portable_check_timing._expected(commands, "command").items():
        for k in range(count):
            base_t = lo + 1 + k * 10
            guard_rows.append([base_t + p for p in range(len(portable_check_timing.PHASES) + 1)])
            assert guard_rows[-1][-1] < hi
    guard_payload = {
        "schema": portable_check_timing.SCHEMA,
        "clock": "CLOCK_MONOTONIC",
        "phases": list(portable_check_timing.PHASES),
        "timestamps": guard_rows,
    }
    guard_bytes = (json.dumps(guard_payload, sort_keys=True) + "\n").encode("utf-8")
    guard_path = tmp_path / portable_check_timing.NAME
    guard_path.write_bytes(guard_bytes)
    guard_path.chmod(0o600)
    guard_sha = hashlib.sha256(guard_bytes).hexdigest()

    guest_receipt = {
        "record_mode": mode,
        "scenario": f"journey_{layout}",
        "commit": commit,
        "arm_passed": True,
        "qualified": False,
        "errors": {},
        "checks": {
            "accessibility": True, "start": True, "holder": True, "geometry": True, "initial": True,
            "journey": True, "result": True, "operator": True, "export": True, "done": True,
            "released": True, "cleanup": True, "capacity": True, "descendants": True,
            "warm_commands": True, "worker_exit": True, "command_stamps": True,
        },
        "evidence": {
            "denied_before": 0, "denied_after": 0, "verified": True,
            "guard_schedule": "command",
            "guard_stamps_sha256": guard_sha,
            "observer": {"completed": 10, "max_gap_ns": 350_000_000, "elapsed_ns": 5_000_000_000},
            "recording": {"fps": {"num": 30, "den": 1}},
            "warm_commands": {
                "started": True, "reaped": True, "exit": 0,
                "stamps_sha256": stamps_sha, "phase_mode": mode,
            },
            "journey": {
                "focus_transitions": 2, "matched_form": True, "mandatory_arrivals": True,
                "capture": "unassessed", "steps": 9, "phase": 9, "arrived": 7,
                "confirmed": 9, "focus_observed": 2,
            },
        },
    }

    guest_summary = portable_proof._guest(guest_receipt)
    assert guest_summary["app"] == layout
    assert guest_summary["profile"] == "efficient"
    assert guest_summary["capture_fps"] == 30
    assert guest_summary["commands"] == "warm"

    stamps_summary = portable_proof._command_stamps(tmp_path, guest_receipt, events, gaps=True)
    assert stamps_summary["commands"] == 37
    assert stamps_summary["dispatches"] == 9
    assert len(stamps_summary["exclusive_phases_ns"]) == 33

    # Cadence tamper fails closed: pmixed rejects 1-burst typing, pflow rejects 2-burst typing.
    type_shot = SimpleNamespace(op="type")
    wrong_row = {
        "command": "do",
        "started_ns": 1000,
        "ended_ns": 1250,
        "phases": _synthetic_phases("do", type_shot, 1000, 1250, mixed=not mixed),
    }
    with pytest.raises(Refused, match="cadence_mismatch"):
        phase_evidence.summarize(wrong_row, shot=type_shot, mixed=mixed)
