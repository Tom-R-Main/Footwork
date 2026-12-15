"""Session look still acquires fresh, bound evidence when optional PNG capture is off."""
# ruff: noqa: F811
from __future__ import annotations

import json
from pathlib import Path

import pytest
from jevdual import browser_target, session
from jevdual.coordination import Coordinator
from jevdual.effectors.cua import CuaBrowserOperations

from tests.test_browser_contract import URL, Wire
from tests.test_session_scenarios import fw, world  # noqa: F401


@pytest.fixture
def window_reads(fw, world, monkeypatch):
    fw.session.mkdir()
    session.SessionState(str(fw.session), "Calculator", 77, world.window_id, "Observe").save()
    original = world.get_window_state
    reads = []

    async def record(inp):
        reads.append(inp)
        resources = [r for claim in Coordinator().status()["requests"] for r in claim["resources"]]
        assert any(r.startswith("session/") for r in resources) and "app/calculator" in resources
        return await original(inp)

    monkeypatch.setattr(world, "get_window_state", record)
    return reads


def test_look_skips_pixels_once_but_reconciles_unknown_receipt(fw, world, window_reads):
    code, out, err = fw("look")
    assert code == 0 and "Calculator" in out, err
    state = session.SessionState.load(fw.session)
    state.pending = {"op": "click", "line": "click 7", "error": "lost acknowledgement", "dispatched": None}
    state.save()
    world.toggles[910] = ["New control", "0"]
    code, out, err = fw("--json", "look", "--no-screenshot")
    assert code == 0, (out, err)
    data = json.loads(out)["data"]
    saved = session.SessionState.load(fw.session)
    assert data["app"] == "Calculator" and any(c["label"] == "New control" for c in data["elements"])
    assert data["snapshot_id"] == saved.last_snapshot != state.last_snapshot
    assert saved.visual_generation != state.visual_generation
    assert saved.pending is None and data["receipt"]["effect"] == "unverifiable"
    assert data["receipt"]["dispatched"] is None
    assert fw("look")[0] == 0
    before, opted_out, after = window_reads
    assert all(r.include_accessibility_tree and r.full_output for r in window_reads)
    # CUA defaults to capture if the flag is absent, and a path alone also forces capture.
    assert opted_out.include_screenshot is False and opted_out.screenshot_out_file is None
    for read in (before, after):
        assert read.include_screenshot and Path(read.screenshot_out_file).parent == fw.session / "screenshots"
    assert not Coordinator().status()["requests"]


def test_look_until_omits_every_capture(fw, world, window_reads, monkeypatch):
    original = world.get_window_state

    async def delayed(inp):
        if window_reads:
            world.toggles[910] = ["Ready", "1"]
        return await original(inp)

    monkeypatch.setattr(world, "get_window_state", delayed)
    code, out, err = fw("look", "--until", "Ready", "--timeout", "1", "--no-screenshot")
    assert code == 0 and "observed exact candidate label 'Ready'" in out, err
    assert len(window_reads) == 2
    assert all(r.include_screenshot is False and r.screenshot_out_file is None for r in window_reads)
    assert not (fw.session / "screenshots").exists()


def test_secret_handling_still_withholds_and_refuses_missing_value(fw, world, window_reads, monkeypatch):
    state = session.SessionState.load(fw.session)
    state.secret_names = ["TEST_LOOK"]
    state.save()
    marker = "synthetic-look-marker"
    world.toggles[910] = [marker, "1"]
    monkeypatch.setenv("FOOTWORK_SECRET_TEST_LOOK", marker)
    code, out, err = fw("look", "--no-screenshot")
    assert code == 0 and "{secret}" in out
    log = (fw.session / "session.jsonl").read_text()
    assert "screenshot withheld" in log
    assert marker not in out + err + log + (fw.session / "session.json").read_text()
    monkeypatch.delenv("FOOTWORK_SECRET_TEST_LOOK")
    assert fw("look", "--no-screenshot")[0] != 0
    assert len(window_reads) == 1 and window_reads[0].include_screenshot is False


def test_browser_look_requests_only_bound_semantics_in_both_modes(fw, monkeypatch):
    wire = Wire()
    held = CuaBrowserOperations(wire, session="footwork")
    monkeypatch.setattr(session, "_held_operations", lambda state: held)
    page = {"id": "page", "url": URL}
    monkeypatch.setattr(browser_target, "_catalog", lambda pid: ({"pid": pid}, [page]))
    fw.session.mkdir()
    state = session.SessionState(str(fw.session), "Google Chrome (footwork)", 42, 7, "Observe",
                                 mode="browser", browser_target={"pid": 42, "target": "page"}, last_url=URL)
    state.save()
    code, out, err = fw("--json", "look", "--no-screenshot")
    assert code == 0, (out, err)
    assert not (fw.session / "screenshots").exists()
    data = json.loads(out)["data"]
    assert data["app"] == state.app and data["elements"][0]["label"] == "Continue"
    saved = session.SessionState.load(fw.session)
    assert saved.last_snapshot == data["snapshot_id"] == "snap-1"
    assert saved.browser_target == state.browser_target and saved.last_browser_fingerprints
    assert wire.calls[-1] == ("get_browser_state", {"session": "footwork", "target_id": "target-1",
                                                   "tab_id": "tab-1", "snapshot_format": "semantic_v2"})
    calls = list(wire.calls)
    wire.calls.clear()
    code, out, err = fw("--json", "look")
    assert code == 0 and json.loads(out)["data"] == data and wire.calls == calls, err
    assert session.SessionState.load(fw.session).visual_generation != saved.visual_generation
    page["id"] = "replacement"
    wire.calls.clear()
    assert fw("look", "--no-screenshot")[0] != 0 and not wire.calls
