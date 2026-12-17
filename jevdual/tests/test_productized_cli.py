"""Tests for Productization Wave 1A: multi-op --action-result, `take verify`, and public `footwork.*` API."""

# ruff: noqa: F811
from __future__ import annotations

import asyncio
import copy
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from jevdual import _native, cli, session, take_export
from jevdual.agent_cli import ACTION_OPS, ACTION_RESULT, route
from jevdual.coordination import Coordinator
from jevdual.native import NativeBridge, NativeEffect

from tests.test_session_scenarios import _durable_start, _id, _state, fw, jfw, world  # noqa: F401
from tests.test_take_export import closed_take, recorder

_ACTION_KEYS = {
    "schema",
    "op",
    "phase",
    "dispatched",
    "effect",
    "code",
    "delivery",
    "session_ref",
    "operation_id",
    "action_id",
    "take_id",
    "snapshot_id",
    "readback_snapshot_id",
}


def _export_sample_take(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Build a valid four-file exported take proof directory plus matching external recorder files."""
    state = closed_take(tmp_path, monkeypatch)
    rec = recorder(tmp_path, state)
    result = take_export.export_take(state, rec)
    return state, rec, Path(result["output"]), result


def _run_cli(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, dict[str, Any]]:
    code = cli.main(list(argv))
    captured = capsys.readouterr()
    envelope = json.loads(captured.out)
    assert envelope["exit_code"] == code
    assert envelope["schema_version"] == "1"
    assert envelope["command_completed"] == (code == 0)
    assert envelope["effect_verification"] == "not_asserted"
    return code, envelope


def _install_multi_op_world(world, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Extend the simulated native world with a textbox, scrollable pane, and all 10 native ops."""
    state_log: dict[str, Any] = {
        "field_value": "",
        "scroll_offset": 0,
        "hover_count": 0,
        "drag_log": [],
        "keys": [],
        "hotkeys": [],
        "menus": [],
        "navigations": [],
    }
    original_get_window_state = world.get_window_state
    original_act = NativeBridge.act

    async def get_window_state_with_controls(inp: Any) -> dict[str, Any]:
        snap = copy.deepcopy(await original_get_window_state(inp))
        sid = snap["snapshot_id"]
        snap["elements"].extend(
            [
                {
                    "element_index": 201,
                    "element_token": f"{sid}:201",
                    "role": "AXTextField",
                    "label": "Notes",
                    "value": state_log["field_value"],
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
                    "value": f"offset:{state_log['scroll_offset']}",
                    "parent_index": 0,
                    "enabled": True,
                    "actions": ["AXScrollDownByPage"],
                    "frame": {"x": 20.0, "y": 60.0, "w": 180.0, "h": 120.0},
                },
                {
                    "element_index": 203,
                    "element_token": f"{sid}:203",
                    "role": "AXButton",
                    "label": "Card A",
                    "value": f"hover:{state_log['hover_count']};drag:{len(state_log['drag_log'])}",
                    "parent_index": 0,
                    "enabled": True,
                    "actions": ["AXPress"],
                    "frame": {"x": 20.0, "y": 200.0, "w": 80.0, "h": 24.0},
                },
                {
                    "element_index": 204,
                    "element_token": f"{sid}:204",
                    "role": "AXButton",
                    "label": "Drop Zone",
                    "value": f"drops:{len(state_log['drag_log'])}",
                    "parent_index": 0,
                    "enabled": True,
                    "actions": ["AXPress"],
                    "frame": {"x": 120.0, "y": 200.0, "w": 80.0, "h": 24.0},
                },
            ]
        )
        snap["tree_markdown"] += (
            f'\n[201] AXTextField (Notes) = "{state_log["field_value"]}"'
            f'\n[202] AXScrollArea (DocumentPane) = "offset:{state_log["scroll_offset"]}"'
            f'\n[203] AXButton (Card A) = "hover:{state_log["hover_count"]}"'
            f'\n[204] AXButton (Drop Zone) = "drops:{len(state_log["drag_log"])}"'
            f'\nkeys={len(state_log["keys"])} hotkeys={len(state_log["hotkeys"])} menus={len(state_log["menus"])}'
        )
        return snap

    async def fake_act(self, nm, operation: str, target_id: int, text: str | None = None, **kwargs: Any) -> NativeEffect:
        if operation == "click":
            return await original_act(self, nm, operation, target_id, text, **kwargs)
        cand = nm.menu.candidate(target_id)
        label = cand.label if cand is not None else str(target_id)
        if operation == "type":
            state_log["field_value"] = text or ""
            return NativeEffect(
                operation="type",
                target=target_id,
                label=label,
                effect="confirmed",
                delivery="background",
                dispatched=True,
                delivered_count=1,
                delivery_basis="sdk_delivery_count",
            )
        if operation == "append":
            state_log["field_value"] = f"{state_log['field_value']}{text or ''}"
            return NativeEffect(
                operation="append",
                target=target_id,
                label=label,
                effect="confirmed",
                delivery="background",
                dispatched=True,
                delivered_count=1,
                delivery_basis="sdk_delivery_count",
            )
        if operation == "enter":
            state_log["field_value"] = f"{state_log['field_value']}<enter>"
            return NativeEffect(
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
            state_log["scroll_offset"] += 120
            return NativeEffect(
                operation="scroll",
                target=target_id,
                label=label,
                effect="confirmed",
                delivery="background",
                dispatched=True,
                delivered_count=1,
                delivery_basis="sdk_delivery_count",
            )
        if operation == "hover":
            state_log["hover_count"] += 1
            return NativeEffect(
                operation="hover",
                target=target_id,
                label=label,
                effect="confirmed",
                delivery="foreground",
                dispatched=True,
                delivered_count=1,
                delivery_basis="sdk_delivery_count",
            )
        return await original_act(self, nm, operation, target_id, text, **kwargs)

    async def fake_drag(self, nm, source: int, destination: int) -> NativeEffect:
        src = nm.menu.candidate(source)
        dst = nm.menu.candidate(destination)
        state_log["drag_log"].append((source, destination))
        return NativeEffect(
            operation="drag",
            target=source,
            label=f"{src.label if src else source} -> {dst.label if dst else destination}",
            effect="confirmed",
            delivery="desktop",
            dispatched=True,
            delivered_count=1,
            delivery_basis="sdk_delivery_count",
        )

    async def fake_key(self, nm, key_name: str, modifiers: list[str] | None = None) -> NativeEffect:
        state_log["keys"].append((tuple(modifiers or ()), key_name))
        return NativeEffect(
            operation="key",
            target=-1,
            label="+".join([*(modifiers or ()), key_name]),
            effect="confirmed",
            delivery="foreground",
            dispatched=True,
            delivered_count=1,
            delivery_basis="sdk_delivery_count",
        )

    async def fake_hotkey(self, nm, keys: list[str]) -> NativeEffect:
        state_log["hotkeys"].append(tuple(keys))
        return NativeEffect(
            operation="hotkey",
            target=-1,
            label="+".join(keys),
            effect="confirmed",
            delivery="foreground",
            dispatched=True,
            delivered_count=1,
            delivery_basis="sdk_delivery_count",
        )

    async def fake_menu(self, nm, path: list[str]) -> NativeEffect:
        state_log["menus"].append(tuple(path))
        return NativeEffect(
            operation="menu",
            target=-1,
            label=" > ".join(path),
            effect="confirmed",
            delivery="background",
            dispatched=True,
            delivered_count=1,
            delivery_basis="sdk_delivery_count",
        )

    monkeypatch.setattr(world, "get_window_state", get_window_state_with_controls)
    monkeypatch.setattr(NativeBridge, "act", fake_act)
    monkeypatch.setattr(NativeBridge, "drag", fake_drag)
    monkeypatch.setattr(NativeBridge, "key", fake_key)
    monkeypatch.setattr(NativeBridge, "hotkey", fake_hotkey)
    monkeypatch.setattr(NativeBridge, "menu", fake_menu)
    return state_log


# ---- 1. Multi-op --action-result (footwork.action/1) ------------------------------------------


def test_schema_advertises_all_eleven_action_result_ops(capsys):
    expected_ops = [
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
    assert list(ACTION_OPS) == expected_ops
    assert ACTION_RESULT == {
        "schema": "footwork.action/1",
        "prefix": ["--json", "--action-result"],
        "ops": expected_ops,
        "commands": [*[f"do {op}" for op in expected_ops], "status"],
    }
    for argv in (("--json", "schema"), ("--json", "schema", "do")):
        code, env = _run_cli(capsys, *argv)
        assert code == 0
        assert env["data"]["action_result"] == ACTION_RESULT


def test_multi_op_action_result_end_to_end_and_no_text_or_secret_leak(world, fw, jfw, monkeypatch):
    log = _install_multi_op_world(world, monkeypatch)
    code, out, err = fw("start", "Exercise all ops", "--app", "Calculator", "--mode", "foreground_permitted")
    assert code == 0, err

    # 1) click
    env_click = jfw("do", "click", str(_id(out, "7")), "--no-judge")
    assert env_click["exit_code"] == 0
    act_click = env_click["data"]["action"]
    assert act_click["schema"] == "footwork.action/1"
    assert act_click["op"] == "click"
    assert act_click["phase"] == "resolved"
    assert act_click["dispatched"] is True
    assert act_click["effect"] == "confirmed"
    assert act_click["delivery"] == "delivered"
    assert set(act_click) <= _ACTION_KEYS

    # 2) type (plain text must NEVER appear in data.action)
    plain_payload = "PLAIN_UNTRUSTED_TYPED_PAYLOAD"
    env_type = jfw("do", "type", "Notes", plain_payload, "--no-judge")
    assert env_type["exit_code"] == 0
    act_type = env_type["data"]["action"]
    assert act_type["op"] == "type"
    assert act_type["phase"] == "resolved"
    assert act_type["dispatched"] is True
    assert act_type["effect"] == "confirmed"
    assert set(act_type) <= _ACTION_KEYS
    assert plain_payload not in json.dumps(act_type)
    assert log["field_value"] == plain_payload

    # 3) type with {SECRET} placeholder: ZERO secret leak anywhere in envelope or session log
    secret_val = "s3cr3t-v4lue-never-leak-99"
    monkeypatch.setenv("FOOTWORK_SECRET_DEMO_API_TOKEN", secret_val)
    env_secret = jfw("do", "type", "Notes", "{DEMO_API_TOKEN}", "--no-judge", "--authorize", "replace")
    assert env_secret["exit_code"] == 0
    assert log["field_value"] == secret_val
    act_secret = env_secret["data"]["action"]
    assert act_secret["op"] == "type"
    assert act_secret["phase"] == "resolved"
    assert act_secret["dispatched"] is True
    assert set(act_secret) <= _ACTION_KEYS
    raw_envelope = json.dumps(env_secret)
    assert secret_val not in raw_envelope
    assert "DEMO_API_TOKEN" not in json.dumps(act_secret)
    assert secret_val not in (fw.session / "session.jsonl").read_text()

    # 4) append (plain + secret)
    append_secret = "appended-secret-sentinel-77"
    monkeypatch.setenv("FOOTWORK_SECRET_APPEND_KEY", append_secret)
    env_append = jfw("do", "append", "Notes", "{APPEND_KEY}", "--no-judge")
    assert env_append["exit_code"] == 0
    act_append = env_append["data"]["action"]
    assert act_append["op"] == "append"
    assert act_append["phase"] == "resolved"
    assert act_append["dispatched"] is True
    assert append_secret not in json.dumps(env_append)
    assert secret_val not in json.dumps(env_append)
    assert "APPEND_KEY" not in json.dumps(act_append)

    # 5) enter: pauses when unauthorized (op="enter", phase="refused"), resolves when granted
    env_enter_refused = jfw("do", "enter", "Notes", "--no-judge")
    assert env_enter_refused["exit_code"] == 3
    assert env_enter_refused["data"]["action"]["op"] == "enter"
    assert env_enter_refused["data"]["action"]["phase"] == "refused"
    assert env_enter_refused["data"]["action"]["dispatched"] is False
    assert env_enter_refused["data"]["action"]["code"] == "authorization_required"

    assert fw("grant", "enter", "Notes")[0] == 0
    env_enter = jfw("do", "enter", "Notes", "--no-judge")
    assert env_enter["exit_code"] == 0
    assert env_enter["data"]["action"]["op"] == "enter"
    assert env_enter["data"]["action"]["phase"] == "resolved"
    assert env_enter["data"]["action"]["dispatched"] is True

    # 6) scroll
    env_scroll = jfw("do", "scroll", "DocumentPane", "--no-judge")
    assert env_scroll["exit_code"] == 0
    assert env_scroll["data"]["action"]["op"] == "scroll"
    assert env_scroll["data"]["action"]["phase"] == "resolved"
    assert env_scroll["data"]["action"]["dispatched"] is True
    assert log["scroll_offset"] == 120

    # 7) hover
    env_hover = jfw("do", "hover", "Card A", "--no-judge")
    assert env_hover["exit_code"] == 0
    assert env_hover["data"]["action"]["op"] == "hover"
    assert env_hover["data"]["action"]["phase"] == "resolved"
    assert env_hover["data"]["action"]["dispatched"] is True
    assert log["hover_count"] == 1

    # 8) drag
    env_drag = jfw("do", "drag", "Card A", "Drop Zone", "--no-judge")
    assert env_drag["exit_code"] == 0
    assert env_drag["data"]["action"]["op"] == "drag"
    assert env_drag["data"]["action"]["phase"] == "resolved"
    assert env_drag["data"]["action"]["dispatched"] is True
    assert len(log["drag_log"]) == 1

    # 9) key
    env_key = jfw("do", "key", "Down", "--no-judge", "--authorize", "Delete")
    assert env_key["exit_code"] == 0
    assert env_key["data"]["action"]["op"] == "key"
    assert env_key["data"]["action"]["phase"] == "resolved"
    assert env_key["data"]["action"]["dispatched"] is True
    assert log["keys"] == [((), "Down")]

    # 10) hotkey
    env_hotkey = jfw("do", "hotkey", "cmd", "l", "--no-judge", "--authorize", "Delete")
    assert env_hotkey["exit_code"] == 0
    assert env_hotkey["data"]["action"]["op"] == "hotkey"
    assert env_hotkey["data"]["action"]["phase"] == "resolved"
    assert env_hotkey["data"]["action"]["dispatched"] is True
    assert log["hotkeys"] == [("cmd", "l")]

    # 11) menu
    env_menu = jfw("do", "menu", "Edit > Copy", "--no-judge")
    assert env_menu["exit_code"] == 0
    assert env_menu["data"]["action"]["op"] == "menu"
    assert env_menu["data"]["action"]["phase"] == "resolved"
    assert env_menu["data"]["action"]["dispatched"] is True
    assert log["menus"] == [("Edit", "Copy")]

    # 12) navigate on native: refused cleanly with op="navigate" and NO URL in data.action
    secret_url = "https://private.example.invalid/token/xyz"
    env_nav_refused = jfw("do", "navigate", secret_url, "--no-judge")
    assert env_nav_refused["exit_code"] == 4
    act_nav_ref = env_nav_refused["data"]["action"]
    assert act_nav_ref["op"] == "navigate"
    assert act_nav_ref["phase"] == "refused"
    assert act_nav_ref["dispatched"] is False
    assert act_nav_ref["effect"] == "refused"
    assert act_nav_ref["code"] == "navigate_unsupported_on_native"
    assert secret_url not in json.dumps(act_nav_ref)

    # 13) navigate on a navigate-capable bridge: resolved with op="navigate" and NO URL in data.action
    async def fake_navigate(self, url: str) -> NativeEffect:
        log["navigations"].append(url)
        log["field_value"] = "navigated"
        return NativeEffect(
            operation="navigate",
            target=-1,
            label=url,
            effect="confirmed",
            delivery="background",
            dispatched=True,
            delivered_count=1,
            delivery_basis="sdk_delivery_count",
        )

    monkeypatch.setattr(NativeBridge, "navigate", fake_navigate, raising=False)
    env_nav_ok = jfw("do", "navigate", secret_url, "--no-judge")
    assert env_nav_ok["exit_code"] == 0
    act_nav_ok = env_nav_ok["data"]["action"]
    assert act_nav_ok["op"] == "navigate"
    assert act_nav_ok["phase"] == "resolved"
    assert act_nav_ok["dispatched"] is True
    assert act_nav_ok["effect"] == "confirmed"
    assert secret_url not in json.dumps(act_nav_ok)
    assert log["navigations"] == [secret_url]


def test_non_click_refusals_interrupts_replay_and_pending_status(world, fw, jfw, monkeypatch, tmp_path):
    log = _install_multi_op_world(world, monkeypatch)
    assert fw("start", "Refusal paths", "--app", "Calculator", "--mode", "foreground_permitted")[0] == 0

    # Stale snapshot refusal on do type
    stale = jfw("do", "type", "Notes", "should-not-type", "--no-judge", "--snapshot-id", "stale-snap")
    assert stale["exit_code"] == 4
    assert stale["data"]["action"]["op"] == "type"
    assert stale["data"]["action"]["phase"] == "refused"
    assert stale["data"]["action"]["dispatched"] is False
    assert stale["data"]["action"]["code"] == "stale_ref"
    assert "should-not-type" not in json.dumps(stale["data"]["action"])
    assert log["field_value"] == ""

    # judgment_unavailable on do hotkey without --no-judge and without API key
    monkeypatch.setattr("jevdual.keys.load_keys", dict)
    no_judge = jfw("do", "hotkey", "cmd", "s")
    assert no_judge["exit_code"] == 3
    assert no_judge["data"]["action"]["op"] == "hotkey"
    assert no_judge["data"]["action"]["phase"] == "refused"
    assert no_judge["data"]["action"]["dispatched"] is False
    assert no_judge["data"]["action"]["code"] == "judgment_unavailable"

    # Pre-dispatch cooperative stop on do drag
    stop_code, _, _ = fw("stop")
    assert stop_code == 0
    stopped_drag = jfw("do", "drag", "Card A", "Drop Zone", "--no-judge")
    assert stopped_drag["exit_code"] == 7
    assert stopped_drag["data"]["action"]["op"] == "drag"
    assert stopped_drag["data"]["action"]["phase"] == "refused"
    assert stopped_drag["data"]["action"]["dispatched"] is False
    assert stopped_drag["data"]["action"]["code"] == "stop_requested"
    assert log["drag_log"] == []

    # Mid-drag stop_interrupted projects op="drag", phase="pending", code="stop_interrupted"
    async def interrupted_drag(self, nm, source: int, destination: int) -> NativeEffect:
        return NativeEffect(
            operation="drag",
            target=source,
            label="Card A -> Drop Zone",
            effect="unverifiable",
            error_code="drag_aborted:stop_requested",
            summary="drag aborted:stop_requested after partial travel",
            dispatched=True,
        )

    monkeypatch.setattr(NativeBridge, "drag", interrupted_drag)
    mid_drag = jfw("do", "drag", "Card A", "Drop Zone", "--no-judge")
    assert mid_drag["exit_code"] == 7
    assert mid_drag["data"]["action"]["op"] == "drag"
    assert mid_drag["data"]["action"]["phase"] == "pending"
    assert mid_drag["data"]["action"]["dispatched"] is True
    assert mid_drag["data"]["action"]["code"] == "stop_interrupted"
    assert "effect" not in mid_drag["data"]["action"]

    # status --action-result projects pending non-click op with preserved code
    status_drag = jfw("status")
    assert status_drag["exit_code"] == 0
    assert status_drag["data"]["action"]["op"] == "drag"
    assert status_drag["data"]["action"]["phase"] == "pending"
    assert status_drag["data"]["action"]["dispatched"] is True
    assert status_drag["data"]["action"]["code"] == "stop_interrupted"
    assert "effect" not in status_drag["data"]["action"]

    # status --action-result for pending type, scroll, and unsupported move
    for pending_op in ("type", "scroll", "hotkey"):
        st = session.SessionState.load(fw.session)
        st.pending = {
            "line": f"{pending_op}(target)",
            "op": pending_op,
            "dispatched": None,
            "code": "post_action_observation_unavailable",
        }
        st.save()
        status_env = jfw("status")
        assert status_env["exit_code"] == 0
        assert status_env["data"]["action"]["op"] == pending_op
        assert status_env["data"]["action"]["phase"] == "pending"
        assert status_env["data"]["action"]["dispatched"] is None
        assert status_env["data"]["action"]["code"] == "post_action_observation_unavailable"

    # Unsupported pending op ("move") must NOT emit data.action
    st = session.SessionState.load(fw.session)
    st.pending = {"line": "move(file:a.txt)", "op": "move", "dispatched": True}
    st.save()
    status_move = jfw("status")
    assert status_move["exit_code"] == 0
    assert "action" not in status_move["data"]


def test_durable_non_click_replay_and_token_conflict(world, fw, jfw, monkeypatch, tmp_path):
    _install_multi_op_world(world, monkeypatch)
    _durable_start(fw, monkeypatch, tmp_path)
    first_key = jfw("do", "key", "Down", "--no-judge", "--authorize", "Delete", "--token", "tok-key-1")
    assert first_key["exit_code"] == 0
    assert first_key["data"]["action"]["op"] == "key"
    assert first_key["data"]["action"]["phase"] == "resolved"
    op_id = first_key["data"]["action"]["operation_id"]

    replayed_key = jfw("do", "key", "Down", "--no-judge", "--authorize", "Delete", "--token", "tok-key-1")
    assert replayed_key["exit_code"] == 0
    assert replayed_key["data"]["action"]["op"] == "key"
    assert replayed_key["data"]["action"]["phase"] == "replayed"
    assert replayed_key["data"]["action"]["operation_id"] == op_id

    conflict_key = jfw("do", "key", "Up", "--no-judge", "--authorize", "Delete", "--token", "tok-key-1")
    assert conflict_key["exit_code"] == 7
    assert conflict_key["data"]["action"]["op"] == "key"
    assert conflict_key["data"]["action"]["phase"] == "refused"
    assert conflict_key["data"]["action"]["dispatched"] is False
    assert conflict_key["data"]["action"]["code"] == "token_conflict"
    assert conflict_key["data"]["action"]["operation_id"] == op_id


@pytest.mark.parametrize(
    "argv",
    [
        ["do", "move", "file:item.txt", "Archive"],
        ["look"],
        ["invoke"],
        ["take", "verify", "/tmp/nonexistent"],
        ["desktop", "do", "type", "5", "hello"],
        ["do", "type", "5", "hello", "-h"],
    ],
)
def test_action_result_refuses_unsupported_commands(argv, capsys):
    seen: list[list[str]] = []
    code = route(["--json", "--action-result", *argv], lambda a: seen.append(a) or 0)
    assert code == 2
    assert seen == []
    env = json.loads(capsys.readouterr().out)
    assert env["error"]["code"] == "action_result_unsupported"
    assert env["data"] is None


# ---- 2. `footwork [--json] take verify <EXPORT_DIR>` ------------------------------------------


def test_take_verify_valid_without_and_with_external_recorder_no_session(tmp_path, monkeypatch, capsys):
    state, rec, export_dir, exported = _export_sample_take(tmp_path, monkeypatch)
    monkeypatch.delenv("FOOTWORK_SESSION", raising=False)
    monkeypatch.chdir(tmp_path)  # no runs/session exists here

    # 1) Offline verify WITHOUT external recorder (--backend pure)
    code, env = _run_cli(capsys, "--json", "take", "verify", str(export_dir), "--backend", "pure")
    assert code == 0
    assert env["error"] is None
    verdict = env["data"]
    assert verdict["schema"] == "footwork.proof_verdict/1"
    assert verdict["valid"] is True
    assert verdict["structural_only"] is True
    assert verdict["backend"] == "pure"
    assert verdict["take_id"] == state.take["id"]
    assert verdict["clock"] == state.take["clock"]
    assert verdict["window_id"] == state.window_id
    assert verdict["take_start_ns"] == state.take["start_ns"]
    assert verdict["take_end_ns"] == state.take["end_ns"]
    assert verdict["action_count"] == 3
    assert verdict["interrupted_action_count"] == 1
    assert verdict["gesture_count"] == 1
    assert verdict["unassessed_gesture_count"] == 0
    assert verdict["session_line_count"] == 6
    assert verdict["event_line_count"] >= 2
    assert verdict["external_recorder_verified"] is False
    assert verdict["hashes"] == {
        k: exported["binding"][k]
        for k in (
            "media_sha256",
            "capture_sha256",
            "frames_sha256",
            "session_sha256",
            "gestures_sha256",
            "events_sha256",
        )
    }

    # 2) Offline verify WITH external recorder (--media, --capture, --frames) and --backend auto
    code_ext, env_ext = _run_cli(
        capsys,
        "--json",
        "take",
        "verify",
        str(export_dir),
        "--media",
        rec.media,
        "--capture",
        rec.capture,
        "--frames",
        rec.frames,
        "--backend",
        "auto",
    )
    assert code_ext == 0
    assert env_ext["data"]["valid"] is True
    assert env_ext["data"]["structural_only"] is True
    assert env_ext["data"]["external_recorder_verified"] is True
    assert env_ext["data"]["backend"] in ("native", "pure")
    assert env_ext["data"]["hashes"] == verdict["hashes"]

    # 3) Plain (non---json) stdout still emits valid JSON verdict and exits 0
    rc_plain = cli.main(["take", "verify", str(export_dir), "--backend", "pure"])
    assert rc_plain == 0
    plain_verdict = json.loads(capsys.readouterr().out)
    assert plain_verdict == verdict

    # 4) --export-dir and --output fallbacks work without --session
    code_alias, env_alias = _run_cli(
        capsys, "--json", "take", "verify", "--export-dir", str(export_dir), "--backend", "pure"
    )
    assert code_alias == 0 and env_alias["data"] == verdict
    code_out, env_out = _run_cli(
        capsys, "--json", "take", "verify", "--output", str(export_dir), "--backend", "pure"
    )
    assert code_out == 0 and env_out["data"] == verdict


def test_take_verify_ignores_surface_sessions_and_active_coordinator_claims(tmp_path, monkeypatch, capsys):
    _, _, export_dir, _ = _export_sample_take(tmp_path, monkeypatch)
    # Create a browser session in $FOOTWORK_SESSION, then invoke `desktop take verify` — must NOT mismatch.
    browser_sess = tmp_path / "browser-session"
    browser_sess.mkdir()
    session.SessionState(str(browser_sess), "Google Chrome", 1, 2, "task", mode="browser").save()
    monkeypatch.setenv("FOOTWORK_SESSION", str(browser_sess))

    # Hold an active desktop reservation in Coordinator while verifying.
    reg = Coordinator()

    async def reserve() -> str:
        async with reg.claim("other-owner", ["desktop"]) as claim:
            return reg.reserve(claim, ["desktop"])

    token = asyncio.run(reserve())
    try:
        code, env = _run_cli(
            capsys, "--json", "desktop", "take", "verify", str(export_dir), "--backend", "pure"
        )
        assert code == 0
        assert env["data"]["valid"] is True
    finally:
        reg.revoke(token)


def test_take_verify_backend_native_available_and_unavailable(tmp_path, monkeypatch, capsys):
    _, _, export_dir, _ = _export_sample_take(tmp_path, monkeypatch)
    # 1) When native backend is unavailable, --backend native exits 2 cleanly with backend_unavailable
    monkeypatch.setattr(_native, "native", lambda name: None)
    code_unavail, env_unavail = _run_cli(
        capsys, "--json", "take", "verify", str(export_dir), "--backend", "native"
    )
    assert code_unavail == 2
    assert env_unavail["error"]["code"] == "backend_unavailable"

    # 2) When native backend is available, both --backend native and --backend auto report backend="native"
    pure_fn = _native.pure("take_proof")
    native_calls: list[int] = []

    def stub_native_verify(*args, **kwargs):
        native_calls.append(1)
        return pure_fn(*args, **kwargs)

    monkeypatch.setattr(_native, "native", lambda name: stub_native_verify if name == "take_proof" else None)
    monkeypatch.setattr(_native, "native_or_pure", lambda name: stub_native_verify if name == "take_proof" else pure_fn)
    for backend_flag in ("native", "auto"):
        code_nat, env_nat = _run_cli(
            capsys, "--json", "take", "verify", str(export_dir), "--backend", backend_flag
        )
        assert code_nat == 0
        assert env_nat["data"]["valid"] is True
        assert env_nat["data"]["backend"] == "native"
    assert len(native_calls) == 2


def test_take_verify_detects_one_byte_tamper_permissions_and_bad_args(tmp_path, monkeypatch, capsys):
    _, rec, export_dir, _ = _export_sample_take(tmp_path, monkeypatch)

    # 1) Non-private permissions rejected by default (exit 4), allowed with --allow-non-private (exit 0)
    events_path = export_dir / "take-events.jsonl"
    events_path.chmod(0o644)
    try:
        code_perm, env_perm = _run_cli(
            capsys, "--json", "take", "verify", str(export_dir), "--backend", "pure"
        )
        assert code_perm == 4
        assert env_perm["error"]["code"] == "take_proof_invalid"
        assert env_perm["data"] == {
            "schema": "footwork.proof_verdict/1",
            "valid": False,
            "structural_only": True,
            "error_kind": "insecure_permissions",
        }

        code_allow, env_allow = _run_cli(
            capsys,
            "--json",
            "take",
            "verify",
            str(export_dir),
            "--backend",
            "pure",
            "--allow-non-private",
        )
        assert code_allow == 0
        assert env_allow["data"]["valid"] is True
    finally:
        events_path.chmod(0o600)

    # 2) Flip 1 byte in take-events.jsonl -> exit 4, valid: False, hash_mismatch, zero raw file leak
    original = events_path.read_bytes()
    tampered = bytearray(original)
    tampered[0] ^= 0x01
    events_path.write_bytes(bytes(tampered))
    try:
        code_tamper, env_tamper = _run_cli(
            capsys, "--json", "take", "verify", str(export_dir), "--backend", "pure"
        )
        assert code_tamper == 4
        assert env_tamper["error"]["code"] == "take_proof_invalid"
        assert env_tamper["data"] == {
            "schema": "footwork.proof_verdict/1",
            "valid": False,
            "structural_only": True,
            "error_kind": "hash_mismatch",
        }
        assert "take_start" not in env_tamper["diagnostics"]
        assert "footwork.take/1" not in env_tamper["diagnostics"]
    finally:
        events_path.write_bytes(original)

    # 3) Flip 1 byte in external media -> exit 4 hash_mismatch
    media_path = Path(rec.media)
    orig_media = media_path.read_bytes()
    bad_media = bytearray(orig_media)
    bad_media[-1] ^= 0xFF
    media_path.write_bytes(bytes(bad_media))
    try:
        code_m, env_m = _run_cli(
            capsys,
            "--json",
            "take",
            "verify",
            str(export_dir),
            "--media",
            rec.media,
            "--capture",
            rec.capture,
            "--frames",
            rec.frames,
            "--backend",
            "pure",
        )
        assert code_m == 4
        assert env_m["data"]["valid"] is False
        assert env_m["data"]["error_kind"] == "hash_mismatch"
    finally:
        media_path.write_bytes(orig_media)

    # 4) Nonexistent path -> exit 4 io
    code_missing_path, env_missing_path = _run_cli(
        capsys, "--json", "take", "verify", str(tmp_path / "does-not-exist"), "--backend", "pure"
    )
    assert code_missing_path == 4
    assert env_missing_path["data"]["valid"] is False
    assert env_missing_path["data"]["error_kind"] == "io"

    # 5) Bad CLI args -> exit 2 arguments_invalid
    for bad_argv in (
        ("--json", "take", "verify"),
        ("--json", "take", "verify", str(export_dir), "--export-dir", str(tmp_path / "other")),
        ("--json", "take", "verify", str(export_dir), "--media", rec.media),
        ("--json", "take", "verify", str(export_dir), "--media", rec.media, "--capture", rec.capture),
        ("--json", "take", "begin", "--session", str(tmp_path / "s"), "--allow-non-private"),
        ("--json", "take", "end", "--session", str(tmp_path / "s"), "--backend", "pure"),
    ):
        code_bad, env_bad = _run_cli(capsys, *bad_argv)
        assert code_bad == 2, bad_argv
        assert env_bad["error"]["code"] == "arguments_invalid", bad_argv

    # 6) schema take advertises verify, --backend, and --allow-non-private
    code_schema, env_schema = _run_cli(capsys, "--json", "schema", "take")
    assert code_schema == 0
    args_by_name = {row["name"]: row for row in env_schema["data"]["arguments"]}
    assert "verify" in args_by_name["boundary"]["choices"]
    assert args_by_name["backend"]["choices"] == ["auto", "native", "pure"]
    assert "allow_non_private" in args_by_name


# ---- 3. Public `footwork.*` Python API --------------------------------------------------------


def test_public_footwork_submodules_and_exports(tmp_path, monkeypatch):
    import footwork
    import footwork.motion as fw_motion
    import footwork.proof as fw_proof
    import footwork.recorder as fw_recorder
    from jevdual import motion_study, proof_reader, recorder_observer

    for mod_name in ("proof", "recorder", "motion"):
        assert mod_name in footwork.__all__
    assert footwork.proof is fw_proof
    assert footwork.recorder is fw_recorder
    assert footwork.motion is fw_motion

    for name in (
        "verify_take_proof",
        "verify_take_proof_bytes",
        "ProofVerificationError",
        "PROOF_FILES",
        "MAX_MEDIA_BYTES",
        "MAX_SIDECAR_BYTES",
    ):
        assert hasattr(fw_proof, name)
        assert getattr(fw_proof, name) is getattr(proof_reader, name)

    for name in (
        "RecorderObserver",
        "RecorderStage",
        "RecorderEvent",
        "StageTransitionError",
        "CaptureHealth",
        "CaptureHealthSnapshot",
        "CombinedTakeVerdict",
        "PreviewQueue",
        "RequiredEvidenceQueue",
        "StopLatch",
        "classify_capture_health",
    ):
        assert hasattr(fw_recorder, name)
        assert getattr(fw_recorder, name) is getattr(recorder_observer, name)

    for name in (
        "ObservationTransform",
        "TransformInvalidated",
        "OriginUnavailable",
        "PRESET_RATES_PT_S",
        "adjusted_distance_logarithmic",
        "duration_linear",
        "duration_logarithmic",
        "duration_zero",
        "ease_linear",
        "ease_smoothstep",
        "ease_spring",
        "validate_curve_profile",
        "plan_trajectory",
        "run_offline_motion_study",
    ):
        assert hasattr(fw_motion, name)
        assert getattr(fw_motion, name) is getattr(motion_study, name)

    # Functional smoke checks through the public namespaces
    _, _, export_dir, _ = _export_sample_take(tmp_path, monkeypatch)
    verified = fw_proof.verify_take_proof(export_dir, backend="pure")
    assert verified["structural_only"] is True
    assert verified["action_count"] == 3

    observer = fw_recorder.RecorderObserver(capture_id="cap-public-1")
    assert observer.stage is fw_recorder.RecorderStage.REQUESTED
    assert isinstance(observer.preview_queue, fw_recorder.PreviewQueue)
    assert isinstance(observer.required_evidence_queue, fw_recorder.RequiredEvidenceQueue)
    assert isinstance(observer.stop_latch, fw_recorder.StopLatch)

    assert fw_motion.duration_zero(100.0) == 0.0
    assert fw_motion.ease_smoothstep(0.0) == 0.0
    assert fw_motion.ease_smoothstep(1.0) == 1.0
    xform = fw_motion.ObservationTransform(
        window_bounds=(0.0, 0.0, 800.0, 600.0),
        content_origin=(0.0, 0.0),
        display_id=1,
        backing_scale=2.0,
    )
    plan = fw_motion.plan_trajectory(
        (0.0, 0.0),
        (120.0, 40.0),
        transform=xform,
        timing="logarithmic",
        easing="smoothstep",
        rate_pt_s=fw_motion.PRESET_RATES_PT_S["standard"],
    )
    assert plan.samples and plan.samples[-1].x == pytest.approx(120.0)


def test_public_footwork_lazy_submodule_import_in_fresh_interpreter():
    root = Path(__file__).resolve().parents[1]
    env = os.environ.copy()
    env["PYTHONPATH"] = str(root / "python")
    env["JEVDUAL_PURE_PY"] = "1"
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys, footwork; "
                "assert 'footwork.proof' not in sys.modules; "
                "assert 'footwork.recorder' not in sys.modules; "
                "assert 'footwork.motion' not in sys.modules; "
                "assert callable(footwork.proof.verify_take_proof); "
                "assert footwork.recorder.RecorderStage.REQUESTED.value == 'requested'; "
                "assert callable(footwork.motion.plan_trajectory)"
            ),
        ],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
