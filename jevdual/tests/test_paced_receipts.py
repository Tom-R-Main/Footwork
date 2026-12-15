"""End-to-end session evidence for opt-in typed fields and interrupted writes."""
# ruff: noqa: F811
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest
from jevdual import session
from jevdual.filmed import Filmed

from tests.test_portable_waits import view
from tests.test_session_scenarios import fw  # noqa: F401


def record(outcome="exact", **overrides):
    r = {"version": 1, "producer": "footwork.browser.typed_input", "profile": "natural", "target_id": 1,
         "operation": "type", "field": "input", "exact": outcome == "exact", "outcome": outcome,
         "acknowledged": 1, "planned": 1 if outcome == "exact" else 2, "verified": 1,
         "events": [{"index": 0, "start_ns": 30, "end_ns": 50, "boundary": "start",
                     "status": "verified", "pause_ms": 0}]}
    return {**r, **overrides}


def pending(typing):
    return {"op": "type", "line": "type Order", "mode": "browser", "target_label": "Order",
            "target_id": 1, "driver_effect": "confirmed", "dispatched": True, "intended": "New ",
            "typing": typing, "typing_profile": "natural"}


@pytest.mark.parametrize("change", [{"outcome": "partial"}, {"outcome": "unknown"}, {"producer": "other"},
                                    {"target_id": 2}, {"operation": "append"}, {"version": True}, {"events": []},
                                    {"verified": 0}, {"profile": "efficient"}, {"acknowledged": True},
                                    {"planned": 0}, {"reason": "mismatch"}])
def test_invalid_producer_or_partial_never_upgraded_by_matching_preview(tmp_path, change):
    s = session.SessionState(str(tmp_path), "Chrome", 1, 2, "Type a name")
    s.remember(view("Old"))
    s.pending = pending(record(**change))
    assert session.receipt_for(s, view("New "))["effect"] == "unverifiable"


@pytest.mark.parametrize("value", ["New", "Other", "New "])
def test_exact_never_uses_trimmed_equality(tmp_path, value):
    s = session.SessionState(str(tmp_path), "Chrome", 1, 2, "Type a name")
    s.remember(view("Old"))
    s.pending = pending(record())
    assert session.receipt_for(s, view(value))["effect"] == ("confirmed" if value == "New " else "unverifiable")


@pytest.fixture
def profiled(fw, monkeypatch):
    film = Filmed(window=(0, 0, 400, 300), content=(0, 0, 400, 300))
    film.configure_profile("natural")
    fw.session.mkdir()
    state = session.SessionState(str(fw.session), "Chrome", 123, 456, "Type a name", mode="browser",
                                 filmed=film.to_record(), browser_target={"target_id": "owned"})
    state.remember(view())
    state.save()

    class Browser:
        filmed = film
        _validate_target = staticmethod(lambda *_: True)
        outcome = "exact"
        sends = 0
        interrupted_typing = None

        async def observe(self, *, screenshot_path):
            return view("New " if self.sends else "Old")

        async def act(self, nm, op, cid, text, *, secret, **kwargs):
            assert not secret and cid == 1 and text == "New "
            self.sends += 1
            if self.outcome == "cancel":
                self.interrupted_typing = record("unknown")
                raise asyncio.CancelledError
            return SimpleNamespace(effect="confirmed", summary="typed", error_code=None, dispatched=True,
                                   typing=record(self.outcome) if self.outcome else None)

        async def shutdown(self):
            pass

    bridge = Browser()

    async def bind(state):
        return bridge, bridge

    monkeypatch.setattr(session, "bind", bind)
    return bridge


@pytest.mark.parametrize("outcome", ["exact", "partial", "unknown", None])
def test_public_command_binds_typed_receipt_before_preview(fw, profiled, outcome):
    profiled.outcome = outcome
    code, out, err = fw("do", "type", "Order", "New ", "--no-judge")
    assert code == (0 if outcome == "exact" else 5), (out, err)
    assert profiled.sends == 1
    log = [json.loads(line) for line in (fw.session / "session.jsonl").read_text().splitlines()]
    receipt = next(row for row in log if row["kind"] == "receipt")
    assert receipt["action"]["typing"] == (record(outcome) if outcome else None)
    assert receipt["effect"] == ("confirmed" if outcome == "exact" else "unverifiable")


def test_secret_never_enters_recorded_session(fw, monkeypatch, profiled):
    monkeypatch.setenv("FOOTWORK_SECRET_DEMO", "private-scratch-marker")
    code, out, err = fw("do", "type", "Order", "{DEMO}", "--no-judge")
    assert code == 4 and profiled.sends == 0
    assert "private-scratch-marker" not in out + err
    for path in fw.session.rglob("*"):
        if path.is_file():
            assert b"private-scratch-marker" not in path.read_bytes()


def test_cancellation_latches_take_and_preserves_progress(fw, profiled):
    profiled.outcome = "cancel"
    with pytest.raises(asyncio.CancelledError):
        fw("do", "type", "Order", "New ", "--no-judge")
    state = session.SessionState.load(fw.session)
    assert state.filmed["take_ended"] == "input_interrupted"
    assert state.pending["typing"] == record("unknown") and state.pending["dispatched"] is None
    assert profiled.sends == 1

