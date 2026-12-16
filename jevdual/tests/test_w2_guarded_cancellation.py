"""W2 guarded action, cooperative stop, and cancellation/recovery fault scenarios.

Every scenario drives the real ``footwork`` CLI against the simulated Mac and real Coordinator
SQLite registry, asserting backend post counts, final held state, ``state.pending``, session logs,
and decoded ``data.action`` independently of human prose.
"""

# ruff: noqa: F811  (scenario fixtures are imported by name)
from __future__ import annotations

import asyncio
import json
import os
import stat
import time
import uuid
from types import SimpleNamespace
from typing import Any, ClassVar

import pytest

pytest.importorskip("cua_driver")

from jevdual import cli, drag, grants, session
from jevdual.coordination import CoordinationError, Coordinator
from jevdual.native import NativeBridge

from tests.test_session_scenarios import _durable_start, _id, _state, fw, jfw, world  # noqa: F401

WINDOW = (420.0, 300.0, 300.0, 480.0)
CONTENT = (420.0, 330.0, 300.0, 450.0)


def _records(fw_runner) -> list[dict[str, Any]]:
    path = fw_runner.session / "session.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _assert_refused_action(
    envelope: dict[str, Any],
    *,
    code: str,
    exit_code: int | None = None,
) -> dict[str, Any]:
    assert envelope["schema_version"] == "1"
    assert envelope["effect_verification"] == "not_asserted"
    assert envelope["command_completed"] is False
    if exit_code is not None:
        assert envelope["exit_code"] == exit_code, envelope
    data = envelope["data"]
    assert isinstance(data, dict) and isinstance(data.get("action"), dict), envelope
    action = data["action"]
    assert action["schema"] == "footwork.action/1"
    assert action["op"] == "click"
    assert action["phase"] == "refused"
    assert action["dispatched"] is False
    assert action["effect"] == "refused"
    assert action.get("code") == code, action
    return action


class SimClock:
    def __init__(self) -> None:
        self.t = 0.0

    def now(self) -> float:
        return self.t

    def sleep_until(self, t: float) -> None:
        self.t = max(self.t, t)


class TrackedPoster:
    """Deterministic fake pointer poster tracking presses, drags, releases, escapes, and held state."""

    events: ClassVar[list[tuple[str, float, float]]] = []
    pointer: ClassVar[tuple[float, float]] = (600.0, 400.0)
    held: ClassVar[bool] = False
    down_count: ClassVar[int] = 0
    up_count: ClassVar[int] = 0
    up_attempts: ClassVar[int] = 0
    escape_count: ClassVar[int] = 0
    fail_up: ClassVar[bool] = False
    on_drag: ClassVar[Any] = None

    def move(self, x: float, y: float) -> None:
        TrackedPoster.events.append(("move", x, y))
        TrackedPoster.pointer = (x, y)

    def down(self, x: float, y: float) -> None:
        TrackedPoster.events.append(("down", x, y))
        TrackedPoster.down_count += 1
        TrackedPoster.held = True

    def drag(self, x: float, y: float) -> None:
        TrackedPoster.events.append(("drag", x, y))
        TrackedPoster.pointer = (x, y)
        if TrackedPoster.on_drag is not None:
            TrackedPoster.on_drag(x, y)

    def up(self, x: float, y: float) -> None:
        TrackedPoster.up_attempts += 1
        if TrackedPoster.fail_up:
            raise OSError("synthetic HID release post failure")
        TrackedPoster.events.append(("up", x, y))
        TrackedPoster.up_count += 1
        TrackedPoster.held = False

    def escape(self) -> None:
        TrackedPoster.events.append(("escape", 0.0, 0.0))
        TrackedPoster.escape_count += 1

    def location(self) -> tuple[float, float]:
        return TrackedPoster.pointer

    def foreign_input(self) -> str | None:
        return None


@pytest.fixture
def tracked_poster(monkeypatch):
    TrackedPoster.events = []
    TrackedPoster.pointer = (600.0, 400.0)
    TrackedPoster.held = False
    TrackedPoster.down_count = 0
    TrackedPoster.up_count = 0
    TrackedPoster.up_attempts = 0
    TrackedPoster.escape_count = 0
    TrackedPoster.fail_up = False
    TrackedPoster.on_drag = None
    monkeypatch.setattr(drag, "QuartzPoster", TrackedPoster)
    monkeypatch.setattr(drag, "MonotonicClock", SimClock)
    return TrackedPoster


@pytest.fixture
def filmed_env(monkeypatch, world, tracked_poster, mac_filmed_contract):
    from jevdual import ax, pointer_trace

    scale_box = [1.0]
    monkeypatch.setattr(ax, "window_element", lambda pid, wid: object())
    monkeypatch.setattr(ax, "frame_of", lambda el: ax.Frame(*WINDOW))
    monkeypatch.setattr(ax, "web_area_frame", lambda el: ax.Frame(*CONTENT))
    monkeypatch.setattr(
        pointer_trace,
        "display_geometry",
        lambda: [{"id": 1, "bounds": [0.0, 0.0, 1512.0, 982.0], "backing_scale": scale_box[0]}],
    )
    return SimpleNamespace(poster=tracked_poster, scale=scale_box)


def _start_filmed(fw_runner, *extra: str) -> str:
    code, out, err = fw_runner(
        "start",
        "W2 filmed scenario",
        "--app",
        "Calculator",
        "--mode",
        "exclusive_desktop",
        "--pointer-motion",
        "filmed",
        "--rest",
        "20,40",
        *extra,
    )
    assert code == 0, (out, err)
    return out


# ---- Scenario (1): window / tab / display scale / protected region / binding drift ----


def test_w2_1_window_drift_refuses_with_typed_action_and_zero_posts(world, fw, jfw):
    _, out, _ = fw("start", "Window drift", "--app", "Calculator")
    seven = _id(out, "7")
    world.window_id = 99999  # bound window vanished before action
    envelope = jfw("do", "click", str(seven), "--no-judge")
    _assert_refused_action(envelope, code="target_changed", exit_code=7)
    assert world.presses == []
    assert _state(fw)["pending"] is None
    legacy = jfw("do", "click", str(seven), "--no-judge", opt_in=False)
    assert legacy["exit_code"] == 7 and legacy["data"] is None and world.presses == []


def test_w2_1_tab_drift_refuses_with_resource_changed_and_zero_posts(world, fw, jfw, monkeypatch):
    from jevdual import browser_target

    fw("start", "Tab drift", "--app", "Calculator")
    state = session.SessionState.load(fw.session)
    state.mode = "browser"
    state.browser_target = {"pid": 77, "incarnation": 1.0, "target": "page-original"}
    state.save()

    async def drifted(pid, *, url=None, expected=None):
        raise CoordinationError("the original browser page is no longer open; nothing dispatched")

    monkeypatch.setattr(browser_target, "resolve", drifted)
    envelope = jfw("do", "click", "7", "--no-judge")
    _assert_refused_action(envelope, code="resource_changed", exit_code=7)
    assert world.presses == []
    assert _state(fw)["pending"] is None


@pytest.mark.parametrize(("initial_scale", "drifted_scale"), [(1.0, 2.0), (1.25, 1.5)])
def test_w2_1_display_scale_drift_refuses_before_dispatch(
    world, fw, jfw, filmed_env, initial_scale, drifted_scale
):
    filmed_env.scale[0] = initial_scale
    out = _start_filmed(fw)
    seven = _id(out, "7")
    filmed_env.scale[0] = drifted_scale

    envelope = jfw("do", "click", str(seven), "--no-judge")
    _assert_refused_action(envelope, code="display_scale_changed", exit_code=4)
    assert envelope["error"]["code"] == "display_scale_changed"
    assert world.presses == []
    assert filmed_env.poster.events == []
    assert _state(fw)["pending"] is None
    attempted = [r for r in _records(fw) if r["kind"] == "attempted_action"][-1]
    assert attempted["code"] == "display_scale_changed" and attempted["dispatched"] is False


def test_w2_1_protected_region_outside_window_and_scene_drift_refuse_zero_posts(
    world, fw, jfw, filmed_env, tmp_path, capsys
):
    # Protected region (keep-out covering button 7)
    out = _start_filmed(fw, "--keep-out", "0,200,300,100")
    seven = _id(out, "7")
    envelope = jfw("do", "click", str(seven), "--no-judge")
    _assert_refused_action(envelope, code="protected_region", exit_code=4)
    assert world.presses == [] and filmed_env.poster.events == []

    # Release first filmed reservation and start a fresh filmed session with target outside window
    Coordinator().revoke(_state(fw)["coordination_token"])
    for el in world.base["elements"]:
        if el.get("element_index") == seven:
            el["frame"] = {"x": 50.0, "y": 50.0, "w": 40.0, "h": 40.0}
    outside_dir = tmp_path / "outside-window"
    code = cli.main(
        [
            "start",
            "Outside window",
            "--app",
            "Calculator",
            "--mode",
            "exclusive_desktop",
            "--pointer-motion",
            "filmed",
            "--rest",
            "20,40",
            "--session",
            str(outside_dir),
        ]
    )
    capsys.readouterr()
    assert code == 0
    code = cli.main(
        [
            "--json",
            "--action-result",
            "do",
            "click",
            str(seven),
            "--no-judge",
            "--settle",
            "0",
            "--session",
            str(outside_dir),
        ]
    )
    envelope = json.loads(capsys.readouterr().out)
    assert envelope["exit_code"] == code
    _assert_refused_action(envelope, code="outside_window", exit_code=4)
    assert world.presses == [] and filmed_env.poster.events == []


def test_w2_1_scene_changed_and_take_ended_refusals(world, fw, jfw, filmed_env, monkeypatch):
    out = _start_filmed(fw)
    seven = _id(out, "7")

    async def scene_drifted(self, nm, op, cid, *args, **kwargs):
        return self._not_sent(op, cid, "7", "scene_changed", "scene window moved", "desktop")

    monkeypatch.setattr(NativeBridge, "act", scene_drifted)
    envelope = jfw("do", "click", str(seven), "--no-judge")
    _assert_refused_action(envelope, code="scene_changed", exit_code=4)
    assert world.presses == []

    async def ended(self, nm, op, cid, *args, **kwargs):
        return self._not_sent(op, cid, "7", "take_ended", "take already ended", "desktop")

    monkeypatch.setattr(NativeBridge, "act", ended)
    envelope = jfw("do", "click", str(seven), "--no-judge")
    _assert_refused_action(envelope, code="take_ended", exit_code=4)
    assert world.presses == []


def test_w2_1_binding_drift_refuses_with_resource_changed(world, fw, jfw, monkeypatch, tmp_path):
    import jevdual.session_operations as ops_mod

    _durable_start(fw, monkeypatch, tmp_path)
    monkeypatch.setattr(
        ops_mod,
        "native_identity",
        lambda pid, wid: {"boot": "test-boot", "pid": pid, "start": "999.0", "window_id": wid},
    )
    envelope = jfw("do", "click", "All Clear", "--no-judge", "--token", "bind-drift")
    _assert_refused_action(envelope, code="resource_changed", exit_code=7)
    assert world.presses == []


def test_w2_1_screen_locked_and_requires_desktop_action_projections(world, fw, jfw, monkeypatch):
    from jevdual import posture

    fw("start", "Locked screen", "--app", "Calculator")
    monkeypatch.setattr(posture, "screen_locked", lambda: True)
    envelope = jfw("do", "click", "All Clear", "--no-judge")
    _assert_refused_action(envelope, code="screen_locked", exit_code=7)
    assert world.presses == []
    monkeypatch.setattr(posture, "screen_locked", lambda: False)

    # requires_desktop refusal from driver
    async def needs_desktop(self, nm, op, cid, *args, **kwargs):
        return self._not_sent(op, cid, "All Clear", "requires_desktop", "needs desktop delivery", "desktop")

    monkeypatch.setattr(NativeBridge, "act", needs_desktop)
    envelope = jfw("do", "click", "All Clear", "--no-judge")
    _assert_refused_action(envelope, code="requires_desktop", exit_code=4)
    assert world.presses == []


# ---- Scenario (2): human pointer movement / human_active during review wait ----


def test_w2_2_human_active_during_review_wait_refuses_without_post(world, fw, jfw, monkeypatch):
    from jevdual import posture, verify

    from tests.test_posture import Activity

    idle_box = [10.0]

    class DynamicActivity(Activity):
        def idle_seconds(self) -> float:
            return idle_box[0]

    monkeypatch.setattr(posture, "MacActivity", lambda: DynamicActivity(idle=10.0, fronts=(77,)))

    orig_judge = verify.Verifier.judge_destructive

    async def slow_review_with_human_input(self, *args, **kwargs):
        await asyncio.sleep(0.02)
        idle_box[0] = 0.1  # person moved mouse / typed during review wait
        return await orig_judge(self, *args, **kwargs)

    monkeypatch.setattr(verify.Verifier, "judge_destructive", slow_review_with_human_input)

    _, out, _ = fw("start", "Foreground review wait", "--app", "Calculator", "--mode", "foreground_permitted")
    seven = _id(out, "7")
    envelope = jfw("do", "click", str(seven), "--click-delivery", "foreground")
    _assert_refused_action(envelope, code="human_active", exit_code=4)
    assert envelope["error"]["code"] == "human_active"
    assert world.presses == []
    assert world.tool_calls == []


def test_w2_2_human_pointer_movement_during_wait_ends_take_and_elapsed_time_not_consent(
    world, fw, jfw, filmed_env, monkeypatch
):
    from jevdual import verify

    out = _start_filmed(fw)
    seven, equals = _id(out, "7"), _id(out, "Equals")
    # First filmed click succeeds and records last_pointer at SEVEN
    first = jfw("do", "click", str(seven), "--no-judge")
    assert first["exit_code"] == 0 and world.presses == ["7"]

    # During review wait for next click, human nudges the pointer
    orig_judge = verify.Verifier.judge_destructive

    async def review_wait_human_moves_pointer(self, *args, **kwargs):
        await asyncio.sleep(0.02)
        TrackedPoster.pointer = (700.0, 320.0)
        return await orig_judge(self, *args, **kwargs)

    monkeypatch.setattr(verify.Verifier, "judge_destructive", review_wait_human_moves_pointer)
    before_events = len(TrackedPoster.events)

    second = jfw("do", "click", str(equals))
    _assert_refused_action(second, code="human_active", exit_code=4)
    assert world.presses == ["7"]
    assert len(TrackedPoster.events) == before_events

    # Elapsed time does NOT clear take_ended latch or grant consent
    time.sleep(0.05)
    third = jfw("do", "click", str(equals), "--no-judge")
    _assert_refused_action(third, code="take_ended", exit_code=4)
    assert world.presses == ["7"]


# ---- Scenario (3): expired grant / judgment_unavailable / stale reply for another request ----


def test_w2_3_expired_grant_and_custody_grant_expiry_refuse_zero_posts(world, fw, jfw, monkeypatch, tmp_path):
    fw("start", "Expired grants", "--app", "Calculator")
    assert fw("grant", "click", "Delete")[0] == 0
    # Exhaust grant uses before dispatch (simulating expired/spent grant)
    loaded = grants.load(fw.session)
    assert len(loaded) == 1
    loaded[0].uses_left = 0
    grants.save(fw.session, loaded)

    envelope = jfw("do", "click", "Delete", "--no-judge")
    _assert_refused_action(envelope, code="grant_expired", exit_code=3)
    assert envelope["error"]["code"] == "grant_expired"
    assert world.presses == []

    # Expired Coordinator custody grant (FOOTWORK_CUSTODY_GRANT)
    reg = Coordinator()

    async def make_expired_grant() -> tuple[Any, str]:
        claim = await reg.claim("parent-worker", ["desktop", "app/calculator"]).__aenter__()
        gtok = reg.issue_grant(claim, ["desktop", "app/calculator"], ttl_s=0.05, label="expired")
        reg.bind_grant(gtok, os.getpgid(0))
        await asyncio.sleep(0.08)
        return claim, gtok

    claim, gtok = asyncio.run(make_expired_grant())
    try:
        monkeypatch.setenv("FOOTWORK_CUSTODY_GRANT", gtok)
        envelope = jfw("do", "click", "All Clear", "--no-judge")
        _assert_refused_action(envelope, code="grant_expired", exit_code=7)
        assert world.presses == []
    finally:
        claim.close()


def test_w2_3_judgment_unavailable_missing_key_and_runtime_failure(world, fw, jfw, monkeypatch):
    import jevdual.keys
    from jevdual import verify

    fw("start", "Judge unavailable", "--app", "Calculator")

    # 1) Missing key
    monkeypatch.setattr(jevdual.keys, "load_keys", lambda *a, **k: {})
    env_missing = jfw("do", "click", "All Clear")
    _assert_refused_action(env_missing, code="judgment_unavailable", exit_code=3)
    assert env_missing["error"]["code"] == "judgment_unavailable"
    assert world.presses == []

    # 2) Key present, runtime judge failure
    monkeypatch.setattr(jevdual.keys, "load_keys", lambda *a, **k: {"TYPESAFE_API_KEY": "test"})

    async def broken_judge(self, *args, **kwargs):
        raise RuntimeError("judge service unreachable")

    monkeypatch.setattr(verify.Verifier, "judge_destructive", broken_judge)
    env_failed = jfw("do", "click", "All Clear")
    _assert_refused_action(env_failed, code="judgment_unavailable", exit_code=3)
    assert env_failed["error"]["code"] == "judgment_unavailable"
    assert world.presses == []


def test_w2_3_stale_grant_and_stale_reply_for_another_request_never_unblock(
    world, fw, jfw, monkeypatch, tmp_path, capsys
):
    import jevdual.session_operations as operations

    fw("start", "Stale grant", "--app", "Calculator")
    assert fw("grant", "click", "Delete")[0] == 0
    # Relabel another button as "Delete all"; grant for "Delete" must NOT unblock it
    all_clear_id = next(e["element_index"] for e in world.base["elements"] if e.get("label") == "All Clear")
    world.relabels[all_clear_id] = "Delete all"

    env_mismatch = jfw("do", "click", "Delete all", "--no-judge")
    _assert_refused_action(env_mismatch, code="grant_mismatch", exit_code=3)
    assert env_mismatch["error"]["code"] == "grant_mismatch"
    assert world.presses == []

    # Stale reply / status for another durable operation cannot clear pending or unblock
    world.relabels.clear()
    durable_dir = tmp_path / "durable-session"
    authority = tmp_path / "authority.sqlite"
    monkeypatch.setattr(
        operations,
        "native_identity",
        lambda pid, window_id: {"boot": "test-boot", "pid": pid, "start": "1.0", "window_id": window_id},
    )

    def run_durable_json(*argv: str, opt_in: bool = True) -> dict[str, Any]:
        extra = ["--settle", "0"] if argv[0] == "do" else []
        prefix = ["--json", "--action-result"] if opt_in else ["--json"]
        code = cli.main([*prefix, *argv, "--session", str(durable_dir), *extra])
        env = json.loads(capsys.readouterr().out)
        assert env["exit_code"] == code and env["schema_version"] == "1"
        return env

    start_code = cli.main(
        [
            "start",
            "Compute",
            "--app",
            "Calculator",
            "--authority",
            str(authority),
            "--session",
            str(durable_dir),
        ]
    )
    capsys.readouterr()
    assert start_code == 0

    first = run_durable_json("do", "click", "All Clear", "--no-judge", "--token", "req-first")
    assert first["exit_code"] == 0
    first_op_id = first["data"]["action"]["operation_id"]

    # Second request left pending via unsatisfied wait
    second = run_durable_json(
        "do", "click", "label:7", "--no-judge", "--token", "req-second", "--until", "Missing", "--timeout", "0.1"
    )
    assert second["exit_code"] == 6 and second["data"]["action"]["phase"] == "pending"
    second_op_id = second["data"]["action"]["operation_id"]
    assert second_op_id != first_op_id

    # Querying status for the FIRST operation must NOT project second's pending or clear it
    prior_status = run_durable_json("status", "--operation", first_op_id)
    assert prior_status["exit_code"] == 0
    assert "action" not in prior_status["data"]
    assert json.loads((durable_dir / "session.json").read_text())["pending"]["operation_id"] == second_op_id

    # Stop targeted at a DIFFERENT operation must NOT consume or stop an unrelated click
    stop_other = run_durable_json("stop", "--operation", "op_unrelated_other", opt_in=False)
    assert stop_other["exit_code"] == 0 and stop_other["data"]["operation_id"] == "op_unrelated_other"
    assert (durable_dir / "stop-request.json").exists()


# ---- Scenario (4): pre-dispatch cooperative stop + ordinary mid-dispatch interrupt pending retention ----


def test_w2_4_cooperative_stop_contract_and_pre_dispatch_zero_input(world, fw, jfw, monkeypatch):
    from jevdual import verify

    _, out, _ = fw("start", "Pre-dispatch stop", "--app", "Calculator")
    seven = _id(out, "7")

    # 1) Stop with no active command writes private 0o600 latch and returns footwork.stop/1
    ack = jfw("stop", opt_in=False)
    assert ack["exit_code"] == 0 and ack["command_completed"] is True
    assert ack["output"] == "" and ack["error"] is None
    stop_data = ack["data"]
    assert stop_data["schema"] == "footwork.stop/1"
    assert stop_data["acknowledged"] is True
    uuid.UUID(stop_data["stop_id"])
    assert stop_data["session_ref"] is None
    assert stop_data["operation_id"] is None
    assert stop_data["revoked_tokens"] == []
    assert stop_data["settlement"] == "no_active_command"

    latch_path = fw.session / "stop-request.json"
    assert latch_path.is_file()
    assert stat.S_IMODE(latch_path.stat().st_mode) == 0o600
    latch = json.loads(latch_path.read_text())
    assert latch["schema"] == "footwork.stop/1"
    assert latch["stop_id"] == stop_data["stop_id"]
    assert isinstance(latch["requested_ns"], int) and latch["requested_ns"] > 0
    assert latch["operation_id"] is None

    # 2) Pre-dispatch stop check in cmd_do consumes latch, sends 0 input, exits 7
    env = jfw("do", "click", str(seven), "--no-judge")
    _assert_refused_action(env, code="stop_requested", exit_code=7)
    assert env["error"]["code"] == "stop_requested"
    assert world.presses == []
    assert not latch_path.exists()
    assert _state(fw)["pending"] is None
    attempted = [r for r in _records(fw) if r["kind"] == "attempted_action"][-1]
    assert attempted["dispatched"] is False
    assert attempted["code"] == "stop_requested"
    assert attempted["stop_id"] == stop_data["stop_id"]

    # 3) Stop arriving DURING judge review wait still refuses pre-dispatch with 0 input
    orig_judge = verify.Verifier.judge_destructive

    async def stop_during_review(self, *args, **kwargs):
        res = await orig_judge(self, *args, **kwargs)
        # Signal stop while session claim is active -> must not block and must report pending!
        sub_hook: dict[str, Any] = {}
        tok = session._CLI_RESULT_HOOK.set(sub_hook)
        try:
            sub_code = await session.cmd_stop(SimpleNamespace(session=str(fw.session), operation=None))
        finally:
            session._CLI_RESULT_HOOK.reset(tok)
        assert sub_code == 0
        assert sub_hook["data"]["settlement"] == "pending"
        return res

    monkeypatch.setattr(verify.Verifier, "judge_destructive", stop_during_review)
    env_mid_review = jfw("do", "click", str(seven))
    _assert_refused_action(env_mid_review, code="stop_requested", exit_code=7)
    assert world.presses == []
    assert not latch_path.exists()


def test_w2_4_stop_revokes_live_filmed_coordination_token(world, fw, jfw, filmed_env):
    _start_filmed(fw)
    token = _state(fw)["coordination_token"]
    assert token

    ack = jfw("stop", opt_in=False)
    assert ack["exit_code"] == 0
    assert ack["data"]["revoked_tokens"] == [token]
    assert ack["data"]["settlement"] == "pending"
    rec = Coordinator().reservation_record(token)
    assert rec is not None and rec["state"] == "revoked"


def test_w2_4_ordinary_non_once_only_mid_dispatch_interrupt_retains_pending(world, fw, jfw, monkeypatch):
    _, out, _ = fw("start", "Ordinary interrupt", "--app", "Calculator")
    seven = _id(out, "7")
    original = NativeBridge.act

    async def press_then_cancel(self, *args, **kwargs):
        await original(self, *args, **kwargs)
        raise asyncio.CancelledError()

    monkeypatch.setattr(NativeBridge, "act", press_then_cancel)
    with pytest.raises(asyncio.CancelledError):
        jfw("do", "click", str(seven), "--no-judge")

    assert world.presses == ["7"]
    pending = _state(fw)["pending"]
    assert pending is not None
    assert pending["op"] == "click"
    assert pending["dispatched"] is None
    assert pending["mutation_class"] == "repeatable_edit"
    interrupted = [r for r in _records(fw) if r["kind"] == "do_interrupted"]
    assert len(interrupted) == 1 and interrupted[0]["dispatched"] is None

    status_env = jfw("status")
    assert status_env["exit_code"] == 0
    assert status_env["data"]["pending"]["dispatched"] is None
    assert status_env["data"]["action"]["phase"] == "pending"
    assert status_env["data"]["action"]["dispatched"] is None
    assert "effect" not in status_env["data"]["action"]

    # Legacy envelope without --action-result omits data.action
    legacy_status = jfw("status", opt_in=False)
    assert "action" not in legacy_status["data"]
    assert legacy_status["data"]["pending"] == status_env["data"]["pending"]


# ---- Scenario (5): mid-drag stop with clean release AND failed release ----


def test_w2_5_mid_move_stop_aborts_between_segments(tmp_path):
    stop_path = tmp_path / "stop-request.json"
    posts: list[tuple[float, float]] = []

    class MovePoster:
        loc = (0.0, 0.0)

        def move(self, x: float, y: float) -> None:
            posts.append((x, y))
            self.loc = (x, y)
            if len(posts) == 2:
                stop_path.write_text(
                    json.dumps(
                        {"schema": "footwork.stop/1", "stop_id": str(uuid.uuid4()), "requested_ns": 1, "operation_id": None}
                    )
                )

        def location(self) -> tuple[float, float]:
            return self.loc

        def foreign_input(self) -> str | None:
            return None

    samples = tuple(drag.Sample(i * 0.01, float(i * 5), 0.0) for i in range(8))
    plan = drag.DragPlan((0.0, 0.0), (35.0, 0.0), samples, "move-stop", 5.0)
    with drag.stop_latch_context(tmp_path):
        result = drag.play_move(plan, MovePoster(), SimClock())
    assert result.outcome == "aborted:stop_requested"
    assert posts == [(5.0, 0.0), (10.0, 0.0)]


def test_w2_5_mid_drag_stop_clean_release_not_confirmed(world, fw, jfw, tracked_poster):
    _, out, _ = fw("start", "Drag stop clean", "--app", "Calculator", "--mode", "exclusive_desktop")
    seven, nine = _id(out, "7"), _id(out, "9")

    stop_acks: list[dict[str, Any]] = []
    drag_posts = 0

    def trigger_stop_on_second_drag(x: float, y: float) -> None:
        nonlocal drag_posts
        drag_posts += 1
        if drag_posts == 2:
            sub_hook: dict[str, Any] = {}
            tok = session._CLI_RESULT_HOOK.set(sub_hook)
            try:
                sub_code = asyncio.run(
                    session.cmd_stop(SimpleNamespace(session=str(fw.session), operation=None))
                )
            finally:
                session._CLI_RESULT_HOOK.reset(tok)
            stop_acks.append({"exit_code": sub_code, "data": sub_hook.get("data")})

    TrackedPoster.on_drag = trigger_stop_on_second_drag
    env = jfw("do", "drag", str(seven), str(nine), "--no-judge", opt_in=False)

    assert len(stop_acks) == 1
    assert stop_acks[0]["exit_code"] == 0
    assert stop_acks[0]["data"]["settlement"] == "pending"
    stop_id = stop_acks[0]["data"]["stop_id"]

    # Bounded clean release of ONLY owned left button (no double release, held == False)
    assert TrackedPoster.down_count == 1
    assert TrackedPoster.up_count == 1
    assert TrackedPoster.up_attempts == 1
    assert TrackedPoster.escape_count == 1
    assert TrackedPoster.held is False
    assert drag_posts == 2  # stopped right after 2nd drag sample

    # NEVER claims effect: confirmed; returns phase=pending, dispatched=True, code=stop_interrupted, exit 7
    assert env["exit_code"] == 7 and env["command_completed"] is False
    assert env["error"]["code"] == "stop_interrupted"
    assert env["data"]["phase"] == "pending"
    assert env["data"]["dispatched"] is True
    assert env["data"]["partial"] is True
    assert env["data"]["code"] == "stop_interrupted"
    assert env["data"]["release_status"] == "released"
    assert env["data"]["release_uncertain"] is False
    assert env["data"].get("effect") != "confirmed"

    pending = _state(fw)["pending"]
    assert pending is not None
    assert pending["dispatched"] is True
    assert pending["partial"] is True
    assert pending["code"] == "stop_interrupted"
    assert pending["release_status"] == "released"
    assert pending["release_uncertain"] is False
    assert pending["stop_id"] == stop_id
    assert not (fw.session / "stop-request.json").exists()

    interrupted = [r for r in _records(fw) if r["kind"] == "do_interrupted"]
    assert len(interrupted) == 1 and interrupted[0]["code"] == "stop_interrupted"
    assert Coordinator().status()["requests"] == []


def test_w2_5_mid_drag_stop_failed_release_latches_uncertain_and_blocks_mutations(
    world, fw, jfw, tracked_poster
):
    _, out, _ = fw("start", "Drag stop failed release", "--app", "Calculator", "--mode", "exclusive_desktop")
    seven, nine = _id(out, "7"), _id(out, "9")

    TrackedPoster.fail_up = True
    drag_posts = 0

    def trigger_stop_on_second_drag(x: float, y: float) -> None:
        nonlocal drag_posts
        drag_posts += 1
        if drag_posts == 2:
            sub_hook: dict[str, Any] = {}
            tok = session._CLI_RESULT_HOOK.set(sub_hook)
            try:
                sub_code = asyncio.run(
                    session.cmd_stop(SimpleNamespace(session=str(fw.session), operation=None))
                )
            finally:
                session._CLI_RESULT_HOOK.reset(tok)
            assert sub_code == 0 and sub_hook["data"]["settlement"] == "pending"

    TrackedPoster.on_drag = trigger_stop_on_second_drag
    env = jfw("do", "drag", str(seven), str(nine), "--no-judge", opt_in=False)

    assert env["exit_code"] == 7 and env["command_completed"] is False
    assert TrackedPoster.down_count == 1
    assert TrackedPoster.up_attempts == 2  # bounded release retry (max 2)
    assert TrackedPoster.up_count == 0
    assert TrackedPoster.held is True
    assert env["data"]["phase"] == "pending"
    assert env["data"]["dispatched"] is True
    assert env["data"]["partial"] is True
    assert env["data"]["code"] == "stop_interrupted"
    assert env["data"]["release_status"] == "uncertain"
    assert env["data"]["release_uncertain"] is True

    pending = _state(fw)["pending"]
    assert pending is not None
    assert pending["dispatched"] is True
    assert pending["partial"] is True
    assert pending["code"] == "stop_interrupted"
    assert pending["release_status"] == "uncertain"
    assert pending["release_uncertain"] is True
    orphaned_token = pending.get("orphaned_token")
    assert isinstance(orphaned_token, str) and orphaned_token

    # Desktop claim was abandoned -> orphaned in Coordinator, blocking other clients
    held_rows = [r for r in Coordinator().status()["requests"] if "desktop" in r["resources"]]
    assert len(held_rows) == 1 and held_rows[0]["state"] == "orphaned"
    assert held_rows[0]["token"] == orphaned_token
    with pytest.raises(CoordinationError, match="busy"):
        asyncio.run(Coordinator().claim("other-client", ["desktop"], timeout=0).__aenter__())

    # Subsequent mutations on this session refuse immediately with release_uncertain (0 backend posts)
    refused = jfw("do", "click", str(seven), "--no-judge")
    _assert_refused_action(refused, code="release_uncertain", exit_code=4)
    assert refused["error"]["code"] == "release_uncertain"
    assert world.presses == []

    # Even after control recover + fresh look, release_uncertain stays latched until explicit reconcile
    assert cli.main(["control", "recover", orphaned_token, "--input-cleaned"]) == 0
    assert Coordinator().status()["requests"] == []
    assert fw("look")[0] == 0
    assert _state(fw)["pending"]["release_uncertain"] is True
    still_refused = jfw("do", "click", str(seven), "--no-judge")
    _assert_refused_action(still_refused, code="release_uncertain", exit_code=4)
    assert world.presses == []

    # Explicit reconciliation clears release_uncertain once desktop orphan is recovered
    rec = jfw("status", "--reconcile")
    assert rec["exit_code"] == 0 and _state(fw)["pending"] is None
    after_recovery = jfw("do", "click", str(seven), "--no-judge")
    assert after_recovery["exit_code"] == 0 and world.presses == ["7"]


def test_w2_5_status_action_result_preserves_pending_stop_and_release_codes(world, fw, jfw):
    fw("start", "Status pending codes", "--app", "Calculator")
    for code in ("stop_interrupted", "release_uncertain"):
        state = session.SessionState.load(fw.session)
        state.pending = {
            "line": "click(7)",
            "op": "click",
            "dispatched": True,
            "code": code,
            "release_uncertain": code == "release_uncertain",
        }
        state.save()
        env = jfw("status")
        assert env["exit_code"] == 0
        action = env["data"]["action"]
        assert action["phase"] == "pending"
        assert action["dispatched"] is True
        assert action["code"] == code
        assert "effect" not in action


# ---- Scenario (6): lost readback retaining pending & once-only lock ----


def test_w2_6_lost_readback_retains_pending_and_once_only_lock_survives_fresh_look(
    world, fw, jfw, monkeypatch
):
    fw("start", "Lost readback once-only", "--app", "Calculator")
    fail_readback = [False]
    orig_read = world.get_window_state
    orig_act = NativeBridge.act

    async def flaky_read(inp):
        if fail_readback[0]:
            raise RuntimeError("window readback connection lost")
        return await orig_read(inp)

    async def act_then_lose_readback(self, *args, **kwargs):
        res = await orig_act(self, *args, **kwargs)
        fail_readback[0] = True
        return res

    monkeypatch.setattr(world, "get_window_state", flaky_read)
    monkeypatch.setattr(NativeBridge, "act", act_then_lose_readback)

    env = jfw("do", "click", "Delete", "--no-judge", "--authorize", "Delete")
    assert env["exit_code"] == 6
    assert world.presses == ["Delete"]
    action = env["data"]["action"]
    assert action["phase"] == "pending"
    assert action["dispatched"] is True
    assert action["code"] == "post_action_observation_unavailable"
    assert "effect" not in action
    pending = _state(fw)["pending"]
    assert pending is not None and pending["dispatched"] is True
    assert pending["mutation_class"] == "once_only" and pending.get("once_only_key")

    # status --action-result retains pending + code
    st = jfw("status")
    assert st["exit_code"] == 0
    assert st["data"]["action"]["phase"] == "pending"
    assert st["data"]["action"]["dispatched"] is True
    assert st["data"]["action"]["code"] == "post_action_observation_unavailable"

    # Restore readback and run fresh look: 0 new presses, receipt reconciled, but once-only lock holds!
    fail_readback[0] = False
    monkeypatch.setattr(NativeBridge, "act", orig_act)
    look_env = jfw("look", opt_in=False)
    assert look_env["exit_code"] == 0
    assert world.presses == ["Delete"]

    # Retry after fresh look MUST still refuse with once_only_locked (fresh look alone != auto-retry)
    retry = jfw("do", "click", "Delete", "--no-judge", "--authorize", "Delete")
    _assert_refused_action(retry, code="once_only_locked", exit_code=3)
    assert retry["error"]["code"] == "once_only_locked"
    assert world.presses == ["Delete"]

    # Explicit fresh grant permits controlled retry
    assert fw("grant", "click", "Delete")[0] == 0
    retried = jfw("do", "click", "Delete", "--no-judge")
    assert retried["exit_code"] == 0 and world.presses == ["Delete", "Delete"]


# ---- Scenario (7): multi-client Coordinator desktop contention + TokenConflict / Busy ----


def test_w2_7_multi_client_coordinator_desktop_contention_refusal_projection(
    world, fw, jfw, monkeypatch
):
    from jevdual.coordination import Claim

    _, out, _ = fw("start", "Desktop contention", "--app", "Calculator", "--mode", "exclusive_desktop")
    seven = _id(out, "7")

    # Client 1 holds an active desktop reservation in the real Coordinator SQLite registry
    reg = Coordinator()

    async def reserve_desktop() -> str:
        async with reg.claim("client-1", ["desktop"]) as claim:
            return reg.reserve(claim, ["desktop"])

    res_token = asyncio.run(reserve_desktop())
    orig_claim_init = Claim.__init__

    def fast_timeout_init(self, registry, owner, resources, reservation, timeout, grant=None):
        orig_claim_init(self, registry, owner, resources, reservation, min(timeout, 0.05), grant)

    monkeypatch.setattr(Claim, "__init__", fast_timeout_init)
    try:
        # Opt-in --action-result projects structured coordination_refused refusal
        env = jfw("do", "click", str(seven), "--no-judge")
        _assert_refused_action(env, code="coordination_refused", exit_code=7)
        assert env["error"]["code"] == "coordination_refused"
        assert world.presses == []

        # Legacy --json without --action-result preserves legacy envelope (data: null)
        legacy = jfw("do", "click", str(seven), "--no-judge", opt_in=False)
        assert legacy["exit_code"] == 7 and legacy["data"] is None
        assert legacy["error"]["code"] == "coordination_refused"
        assert world.presses == []
    finally:
        reg.revoke(res_token)

    # Once Client 1 yields, Client 2 succeeds
    after = jfw("do", "click", str(seven), "--no-judge")
    assert after["exit_code"] == 0 and world.presses == ["7"]


def test_w2_7_token_conflict_and_busy_refusal_projections(world, fw, jfw, monkeypatch, tmp_path):
    _durable_start(fw, monkeypatch, tmp_path)

    first = jfw("do", "click", "All Clear", "--no-judge", "--token", "tok-1")
    assert first["exit_code"] == 0 and world.presses == ["All Clear"]
    first_op_id = first["data"]["action"]["operation_id"]

    # 1) TokenConflict: reuse tok-1 with a different request -> structured refusal under --action-result
    conflict = jfw("do", "click", "Delete", "--no-judge", "--token", "tok-1")
    action_conflict = _assert_refused_action(conflict, code="token_conflict", exit_code=7)
    assert action_conflict["operation_id"] == first_op_id
    assert action_conflict["session_ref"] == _state(fw)["session_id"]
    assert conflict["error"]["code"] == "token_conflict"
    assert world.presses == ["All Clear"]

    legacy_conflict = jfw("do", "click", "Delete", "--no-judge", "--token", "tok-1", opt_in=False)
    assert legacy_conflict["exit_code"] == 7 and legacy_conflict["data"] is None
    assert legacy_conflict["error"]["code"] == "token_conflict"
    assert world.presses == ["All Clear"]

    # 2) Busy: interrupt a second durable operation mid-dispatch -> unknown op blocks new mutations
    orig_act = NativeBridge.act

    async def press_then_cancel(self, *args, **kwargs):
        await orig_act(self, *args, **kwargs)
        raise asyncio.CancelledError()

    monkeypatch.setattr(NativeBridge, "act", press_then_cancel)
    with pytest.raises(asyncio.CancelledError):
        jfw("do", "click", "label:7", "--no-judge", "--token", "tok-2")
    assert world.presses == ["All Clear", "7"]
    monkeypatch.setattr(NativeBridge, "act", orig_act)

    busy = jfw("do", "click", "label:8", "--no-judge", "--token", "tok-3")
    action_busy = _assert_refused_action(busy, code="session_busy", exit_code=7)
    assert action_busy["session_ref"] == _state(fw)["session_id"]
    assert isinstance(action_busy.get("operation_id"), str) and action_busy["operation_id"].startswith("op_")
    assert world.presses == ["All Clear", "7"]

    legacy_busy = jfw("do", "click", "label:8", "--no-judge", "--token", "tok-3", opt_in=False)
    assert legacy_busy["exit_code"] == 7 and legacy_busy["data"] is None
    assert world.presses == ["All Clear", "7"]
