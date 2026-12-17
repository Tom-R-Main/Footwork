"""Send unmodified router replies from the simulated Mac to a standalone Rust consumer."""

from __future__ import annotations

import json
import os
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest
from jevdual.native import NativeBridge

from tests.test_session_scenarios import _durable_start, fw, world  # noqa: F401

pytestmark = pytest.mark.skipif(
    os.getenv("FOOTWORK_RUST_CONTRACTS") != "1", reason="opt in to building the Rust example with Cargo"
)


def _inspect(reply: str) -> dict:
    proc = subprocess.run(
        ["cargo", "run", "--quiet", "--locked", "-p", "footwork-contracts", "--example", "inspect_action"],
        cwd=Path(__file__).resolve().parents[2], input=reply, text=True, capture_output=True, timeout=120, check=False,
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


@pytest.mark.parametrize(("options", "exit_code", "phase", "sent", "effect"), [
    ((), 0, "resolved", True, "confirmed"),
    (("--snapshot-id", "stale"), 4, "refused", False, "refused"),
    (("--until", "Missing", "--timeout", "0.1"), 6, "pending", True, None),
])
def test_rust_reads_click_reply(fw, world, options, exit_code, phase, sent, effect):  # noqa: F811
    assert fw("start", "Compute 7", "--app", "Calculator")[0] == 0
    code, reply, _ = fw("--json", "--action-result", "do", "click", "label:7", "--no-judge",
                        "--settle", "0", *options)
    assert code == exit_code
    assert world.presses == (["7"] if sent else [])
    assert world.display() == ("7" if sent else "0")
    assert _inspect(reply) == {
        "status": "supported", "phase": phase, "dispatched": sent, "effect": effect,
        "may_have_dispatched": sent,
    }


def test_rust_does_not_infer_effect_from_legacy_reply(fw, world):  # noqa: F811
    assert fw("start", "Compute 7", "--app", "Calculator")[0] == 0
    code, reply, _ = fw("--json", "do", "click", "label:7", "--no-judge", "--settle", "0")
    assert code == 0 and world.presses == ["7"] and world.display() == "7"
    assert _inspect(reply) == {"status": "unsupported"}


@pytest.mark.parametrize("counted", [True, False])
def test_rust_reads_noop_with_independent_delivery(fw, world, monkeypatch, counted):  # noqa: F811
    assert fw("start", "Clear display", "--app", "Calculator")[0] == 0
    original = NativeBridge.act
    observed = []

    async def press(self, *args, **kwargs):
        result = await original(self, *args, **kwargs)
        observed.append((result.delivered_count, result.delivery_basis))
        return result if counted else replace(result, delivered_count=None, delivery_basis="unknown")

    monkeypatch.setattr(NativeBridge, "act", press)
    code, reply, _ = fw("--json", "--action-result", "do", "click", "Delete", "--no-judge",
                        "--authorize", "Delete", "--settle", "0")
    assert code == 0 and world.display() == "0" and world.presses == ["Delete"]
    assert observed == [(1, "sdk_delivery_count")]
    assert _inspect(reply)["effect"] == "suspected_noop"
    action = json.loads(reply)["data"]["action"]
    if counted:
        assert action.get("delivery") == "delivered"
    else:
        assert "delivery" not in action


def test_rust_reads_only_selected_pending_operation(fw, world, monkeypatch, tmp_path):  # noqa: F811
    _durable_start(fw, monkeypatch, tmp_path)
    prefix = ("--json", "--action-result")
    click = (*prefix, "do", "click", "label:7", "--no-judge", "--settle", "0")
    code, first, _ = fw(*click, "--token", "first")
    assert code == 0 and _inspect(first)["effect"] == "confirmed"
    first_id = json.loads(first)["data"]["action"]["operation_id"]
    code, second, _ = fw(*click, "--token", "second", "--until", "Missing", "--timeout", "0.1")
    assert code == 6 and _inspect(second)["phase"] == "pending"
    second_id = json.loads(second)["data"]["action"]["operation_id"]
    assert first_id != second_id
    code, pending, _ = fw(*prefix, "status", "--operation", second_id)
    assert code == 0 and _inspect(pending)["phase"] == "pending"
    assert json.loads(pending)["data"]["action"]["operation_id"] == second_id
    code, prior, _ = fw(*prefix, "status", "--operation", first_id)
    assert code == 0 and world.presses == ["7", "7"]
    assert json.loads(prior)["data"]["operations"][0]["operation_id"] == first_id
    assert _inspect(prior) == {"status": "unsupported"}
