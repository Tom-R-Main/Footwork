"""The operator session end to end: real ``footwork`` commands against a simulated Mac.

On 2026-09-25 three bugs were found by driving and none by the suite (docs/plans/legible-harness.md,
"Driving it myself"): ``s1 --act`` crashed on a Decision attribute, an installed-but-not-running app
surfaced as a window-discovery error, and a click went to whatever held the chosen id after the window
changed. Each is a scenario here, run through ``jevdual.cli.main`` with only the Driver, the TypeSafe
client, System 1's policy and the verifier's models replaced. A bug found by driving becomes a
scenario first (the typesafe-computer-use rule: fix the loop, not the scenario).
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import ClassVar

import pytest

cd = pytest.importorskip("cua_driver")

from jevdual import cli
from jevdual.policy import Decision

from tests.fixtures.native_world import World


def _mac_selectors(monkeypatch):
    """Select the simulated Mac routes without changing the interpreter's platform."""
    import sys

    from jevdual import native, posture
    from jevdual.capability import backend, recovery

    monkeypatch.setattr(native, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(posture, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(backend, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(recovery, "sys", SimpleNamespace(platform="darwin", executable=sys.executable))


@pytest.fixture
def text_capability(tmp_path, monkeypatch):
    """Public MCP calls over the actual service/backend/native append route."""
    from jevdual.capability.backend import ScopedBackend
    from jevdual.capability.journal import Journal
    from jevdual.capability.mcp_server import ToolFacade
    from jevdual.capability.service import CapabilityService

    from tests.fixtures.native_world import TextWorld

    _mac_selectors(monkeypatch)
    world = TextWorld(tmp_path / "invoice.txt")
    world.install(monkeypatch)
    backend = ScopedBackend(
        {
            "task": "text-repair-scenario",
            "source": {"pid": 1, "window_id": 2, "url": "http://127.0.0.1:8000/"},
            "destination": {
                "pid": world.pid,
                "window_id": world.window_id,
                "document": str(world.document),
            },
        }
    )
    journal = Journal(tmp_path / "operations.sqlite")
    yield world, ToolFacade(backend, CapabilityService(journal, backend))
    journal.close()


def _append_target(observation):
    return next(row for row in observation["elements"] if "append" in row["moves"])


async def test_capability_no_newline_explains_separator_then_appends_once(text_capability):
    world, tools = text_capability
    observation = await tools.call("bind", {"name": "destination"})
    row = _append_target(observation)
    assert row["value"] == "Invoice report"
    assert row["append_separator"] == "\n"
    result = await tools.call("act", {"target": row["target"], "text": "17.25 USD"})
    assert result["disposition"] == "applied"
    assert world.content == "Invoice report\n17.25 USD"
    assert [v for k, v in world.writes if k == "AXSelectedText"] == ["\n17.25 USD"]


@pytest.mark.parametrize(
    ("prefix", "separator"),
    [("Invoice report\n", ""), ("Invoice report\n\tkept  \n\n", ""), ("  \t", "\n")],
)
async def test_capability_keeps_prefix_and_literal_payload_whitespace(text_capability, prefix, separator):
    world, tools = text_capability
    world.content = prefix
    row = _append_target(await tools.call("bind", {"name": "destination"}))
    assert row["value"] == prefix and row["append_separator"] == separator
    payload = "\n  17.25 USD\t  \n"
    result = await tools.call("act", {"target": row["target"], "text": payload})
    assert result["disposition"] == "applied" and world.content == prefix + separator + payload
    assert [v for k, v in world.writes if k == "AXSelectedText"] == [separator + payload]


async def test_capability_proven_empty_is_applied_when_driver_label_changes(text_capability):
    world, tools = text_capability
    world.content = ""
    observation = await tools.call("bind", {"name": "destination"})
    row = _append_target(observation)
    assert row["label"] == "First Text View" and row["value"] == ""
    assert row["append_separator"] == ""
    result = await tools.call("act", {"target": row["target"], "text": "17.25 USD"})
    assert result["disposition"] == "applied" and world.content == "17.25 USD"
    fresh = await tools.call("observe", {"resource": observation["resource"]})
    assert _append_target(fresh)["label"] == "text area"
    status = await tools.call("status", {"operation": result["operation_id"]})
    assert status["disposition"] == "applied"
    assert len([v for k, v in world.writes if k == "AXSelectedText"]) == 1


@pytest.mark.parametrize("count", [None, 7])
async def test_capability_absent_unreadable_value_is_not_assumed_empty(text_capability, count):
    world, tools = text_capability
    world.content, world.readable, world.character_count = "", False, count
    observation = await tools.call("bind", {"name": "destination"})
    assert all("target" not in row and row["moves"] == [] for row in observation["elements"])
    assert world.writes == []


@pytest.mark.parametrize("guard", ["noninsertable", "secure", "ambiguous", "setter_error", "frameless"])
async def test_capability_unqualified_field_never_offers_append(text_capability, guard):
    world, tools = text_capability
    if guard == "noninsertable":
        world.insertable = False
    elif guard == "setter_error":
        world.setter_error = -25205
    elif guard == "frameless":
        world.frame = None
    else:
        setattr(world, guard, True)
    observation = await tools.call("bind", {"name": "destination"})
    assert all("target" not in row and row["moves"] == [] for row in observation["elements"])
    assert world.writes == []


@pytest.mark.parametrize("change", ["content", "document"])
async def test_capability_stale_field_or_document_refuses_before_input(text_capability, change):
    from jevdual.capability.contracts import CapabilityError

    world, tools = text_capability
    row = _append_target(await tools.call("bind", {"name": "destination"}))
    if change == "content":
        world.content += "\nExternal edit"
    else:
        world.document = world.document.with_name("different.txt")
    with pytest.raises(CapabilityError):
        await tools.call("act", {"target": row["target"], "text": "17.25 USD"})
    assert world.writes == []


async def test_capability_same_token_collects_receipt_after_target_expires(text_capability):
    world, tools = text_capability
    observed = await tools.call("bind", {"name": "destination"})
    row = _append_target(observed)
    arguments = {"target": row["target"], "text": "17.25 USD", "client_token": "one-append"}
    first = await tools.call("act", arguments)
    await tools.call("observe", {"resource": observed["resource"]})
    repeated = await tools.call("act", arguments)
    status = await tools.call("status", {"client_token": "one-append"})
    assert first["disposition"] == repeated["disposition"] == status["disposition"] == "applied"
    assert repeated["repeat"] and repeated["operation_id"] == first["operation_id"]
    assert world.content == "Invoice report\n17.25 USD"
    assert len([v for k, v in world.writes if k == "AXSelectedText"]) == 1


async def test_capability_lost_setter_permission_refuses_before_input(text_capability):
    from jevdual.capability.contracts import CapabilityError

    world, tools = text_capability
    row = _append_target(await tools.call("bind", {"name": "destination"}))
    world.insertable = False
    with pytest.raises(CapabilityError) as caught:
        await tools.call("act", {"target": row["target"], "text": "17.25 USD"})
    assert caught.value.code == "not_writable" and world.writes == []
    assert world.content == "Invoice report"


async def test_capability_restart_without_durable_execution_evidence_stays_unknown(
    text_capability, monkeypatch
):
    """Baseline: a completed append whose final journal write dies loses its local evidence."""
    from jevdual.capability.backend import ScopedBackend
    from jevdual.capability.contracts import CapabilityError
    from jevdual.capability.journal import Journal
    from jevdual.capability.mcp_server import ToolFacade
    from jevdual.capability.service import CapabilityService

    world, tools = text_capability
    observed = await tools.call("bind", {"name": "destination"})
    row = _append_target(observed)
    journal = tools.service.journal
    original_finish = journal.finish

    def fail_final_write(*args, **kwargs):
        raise RuntimeError("simulated process loss at final journal write")

    monkeypatch.setattr(journal, "finish", fail_final_write)
    with pytest.raises(RuntimeError, match="simulated process loss"):
        await tools.call("act", {"target": row["target"], "text": "17.25 USD", "client_token": "lost-reply"})
    monkeypatch.setattr(journal, "finish", original_finish)
    assert world.content == "Invoice report\n17.25 USD"
    assert len([v for k, v in world.writes if k == "AXSelectedText"]) == 1
    journal.close()
    # This fixture normally owns close; the simulated restart already released it.
    monkeypatch.setattr(journal, "close", lambda: None)
    restarted_backend = ScopedBackend(tools.backend.scope)
    restarted_journal = Journal(journal.path)
    restarted = ToolFacade(restarted_backend, CapabilityService(restarted_journal, restarted_backend))
    try:
        current = await restarted.call("bind", {"name": "destination"})
        assert _append_target(current)["value"] == world.content
        status = await restarted.call("status", {"client_token": "lost-reply", "reconcile": True})
        assert status["disposition"] == "unknown"
        assert "No retained resource identity" in status["note"]
        with pytest.raises(CapabilityError) as caught:
            await restarted.call("act", {"target": _append_target(current)["target"], "text": "17.25 USD"})
        assert caught.value.code == "busy"
        assert len([v for k, v in world.writes if k == "AXSelectedText"]) == 1
    finally:
        await restarted_backend.close()
        restarted_journal.close()


@pytest.fixture
def durable_text_capability(text_capability, monkeypatch):
    """Only launch and OS identity are simulated; the fixed worker runs unchanged."""
    import asyncio

    from jevdual.capability import execution_worker, recovery

    world, tools = text_capability
    tools.backend.durable = True
    identity = {
        "boot": "test-boot",
        "pid": world.pid,
        "start": "0x1.0p0",
        "document": str(world.document),
        "device": 1,
        "inode": 2,
    }
    monkeypatch.setattr(recovery, "native_identity", lambda scope: dict(identity))
    monkeypatch.setattr(execution_worker, "native_identity", lambda scope: dict(identity))
    launches = []

    class Process:
        def __init__(self, task):
            self.task = task

        def poll(self):
            return self.task.result() if self.task.done() else None

    def launch(op):
        launches.append(op.id)
        packet = tools.service.executor.directory(op.id) / "packet.json"
        return Process(asyncio.create_task(execution_worker.run(packet)))

    monkeypatch.setattr(tools.service.executor, "_launch", launch)
    return world, tools, identity, launches


async def _reopened_capability(tools, monkeypatch):
    from jevdual.capability.backend import ScopedBackend
    from jevdual.capability.journal import Journal
    from jevdual.capability.mcp_server import ToolFacade
    from jevdual.capability.service import CapabilityService

    journal = tools.service.journal
    journal.close()
    monkeypatch.setattr(journal, "close", lambda: None)
    fresh_journal = Journal(journal.path)
    backend = ScopedBackend(tools.backend.scope, durable=True)
    return ToolFacade(backend, CapabilityService(fresh_journal, backend))


@pytest.mark.parametrize("change", ["none", "content", "document", "process", "role", "frame", "ambiguous"])
async def test_capability_durable_receipt_recovers_historical_applied_after_restart(
    durable_text_capability, monkeypatch, change
):
    world, tools, identity, launches = durable_text_capability
    row = _append_target(await tools.call("bind", {"name": "destination"}))
    arguments = {"target": row["target"], "text": "17.25 USD", "client_token": "durable-lost-reply"}
    journal = tools.service.journal
    original_finish = journal.finish

    def final_commit_loss(*args, **kwargs):
        raise RuntimeError("simulated loss after durable worker receipt")

    monkeypatch.setattr(journal, "finish", final_commit_loss)
    with pytest.raises(RuntimeError, match="after durable worker receipt"):
        await tools.call("act", arguments)
    monkeypatch.setattr(journal, "finish", original_finish)
    assert world.content == "Invoice report\n17.25 USD" and len(launches) == 1
    if change == "content":
        world.content += "\nLater user edit"
    elif change == "document":
        world.document = world.document.with_name("replacement.txt")
    elif change == "process":
        identity["start"] = "0x2.0p0"
    elif change == "role":
        world.secure = True
    elif change == "frame":
        world.frame = (110, 20, 400, 300)
    elif change == "ambiguous":
        world.ambiguous = True
    restarted = await _reopened_capability(tools, monkeypatch)
    try:
        status = await restarted.call(
            "status", {"client_token": arguments["client_token"], "reconcile": True}
        )
        assert status["disposition"] == "applied" and status["resolved_by"] == "execution"
        assert status["evidence"]["readback"]["passed"] is True
        assert status["evidence"]["readback"]["historical"] is True
        retained = restarted.service.journal.get(status["operation_id"])
        assert retained.evidence["readback"]["passed"] is True
        expected_agreement = "yes" if change == "none" else "no" if change == "content" else "unverifiable"
        assert status["current"]["agreement"] == expected_agreement
        repeated = await restarted.call("act", arguments)
        assert repeated["repeat"] and repeated["operation_id"] == status["operation_id"]
        assert len(launches) == 1 and len([v for k, v in world.writes if k == "AXSelectedText"]) == 1
    finally:
        await restarted.backend.close()
        restarted.service.journal.close()


async def test_capability_started_no_receipt_rejects_matching_external_text(
    durable_text_capability, monkeypatch
):
    world, tools, _, launches = durable_text_capability
    row = _append_target(await tools.call("bind", {"name": "destination"}))

    class DeadProcess:
        def poll(self):
            return 1

    def launch_without_receipt(op):
        launches.append(op.id)
        return DeadProcess()

    monkeypatch.setattr(tools.service.executor, "_launch", launch_without_receipt)
    arguments = {"target": row["target"], "text": "17.25 USD", "client_token": "no-receipt"}
    first = await tools.call("act", arguments)
    assert first["disposition"] == "unknown" and world.writes == []
    world.content = "Invoice report\n17.25 USD"  # a different actor creates the exact expected value
    restarted = await _reopened_capability(tools, monkeypatch)
    try:
        status = await restarted.call("status", {"client_token": "no-receipt", "reconcile": True})
        assert status["disposition"] == "unknown" and status["current"]["agreement"] == "yes"
        assert (await restarted.call("act", arguments))["repeat"]
        current = await restarted.call("bind", {"name": "destination"})
        from jevdual.capability.contracts import CapabilityError

        with pytest.raises(CapabilityError) as caught:
            await restarted.call("act", {"target": _append_target(current)["target"], "text": "17.25 USD"})
        assert caught.value.code == "busy" and len(launches) == 1 and world.writes == []
    finally:
        await restarted.backend.close()
        restarted.service.journal.close()


@pytest.mark.parametrize("boundary", ["prepare", "start"])
async def test_capability_durable_storage_admission_failure_never_launches(
    durable_text_capability, monkeypatch, boundary
):
    world, tools, _, launches = durable_text_capability
    row = _append_target(await tools.call("bind", {"name": "destination"}))

    def fail_admission(*args, **kwargs):
        raise OSError("simulated durable storage failure")

    owner = tools.service.executor if boundary == "prepare" else tools.service.journal
    monkeypatch.setattr(owner, boundary, fail_admission)
    result = await tools.call("act", {"target": row["target"], "text": "17.25 USD"})
    assert result["disposition"] == "not_sent" and result["phase"] == "not_sent"
    assert launches == [] and world.writes == [] and world.content == "Invoice report"


async def test_capability_second_worker_claim_cannot_replay_packet(durable_text_capability):
    from jevdual.capability.execution_worker import run

    world, tools, _, launches = durable_text_capability
    row = _append_target(await tools.call("bind", {"name": "destination"}))
    result = await tools.call("act", {"target": row["target"], "text": "17.25 USD"})
    assert result["disposition"] == "applied"
    assert result["evidence"]["readback"]["passed"] is True
    assert tools.service.journal.get(result["operation_id"]).evidence["readback"]["passed"] is True
    packet_path = tools.service.executor.directory(result["operation_id"]) / "packet.json"
    assert await run(packet_path) == 2
    assert len(launches) == 1 and len([v for k, v in world.writes if k == "AXSelectedText"]) == 1


async def test_capability_worker_readback_refusal_after_input_remains_unknown(
    durable_text_capability, monkeypatch
):
    from jevdual.capability.backend import ScopedBackend
    from jevdual.capability.contracts import CapabilityError

    world, tools, _, launches = durable_text_capability
    original_readback = ScopedBackend.readback

    async def lose_readback(self, validated):
        await original_readback(self, validated)
        raise CapabilityError("lost_identity", "simulated post-input readback loss")

    monkeypatch.setattr(ScopedBackend, "readback", lose_readback)
    row = _append_target(await tools.call("bind", {"name": "destination"}))
    result = await tools.call("act", {"target": row["target"], "text": "17.25 USD"})
    assert result["disposition"] == "unknown" and result["phase"] == "ambiguous"
    assert world.content == "Invoice report\n17.25 USD"
    status = await tools.call("status", {"operation": result["operation_id"], "reconcile": True})
    assert status["disposition"] == "unknown" and status["current"]["agreement"] == "yes"
    assert len(launches) == 1 and len([v for k, v in world.writes if k == "AXSelectedText"]) == 1


async def test_capability_input_marker_storage_failure_proves_no_input(durable_text_capability, monkeypatch):
    from jevdual.capability.recovery import ExecutionStore

    world, tools, _, launches = durable_text_capability
    original_write = ExecutionStore.write_record

    def fail_input_marker(store, op_id, name, value):
        if name == "input_started":
            raise OSError("simulated input-marker persistence failure")
        return original_write(store, op_id, name, value)

    monkeypatch.setattr(ExecutionStore, "write_record", fail_input_marker)
    row = _append_target(await tools.call("bind", {"name": "destination"}))
    result = await tools.call("act", {"target": row["target"], "text": "17.25 USD"})
    assert result["disposition"] == "not_sent" and result["phase"] == "not_sent"
    assert world.content == "Invoice report" and world.writes == [] and len(launches) == 1


async def test_capability_cancelled_parent_does_not_cancel_effect_owner(durable_text_capability, monkeypatch):
    import asyncio

    from jevdual.capability.backend import ScopedBackend

    world, tools, _, launches = durable_text_capability
    original_dispatch = ScopedBackend.dispatch
    entered, release = asyncio.Event(), asyncio.Event()

    async def delayed_dispatch(self, validated):
        entered.set()
        await release.wait()
        return await original_dispatch(self, validated)

    monkeypatch.setattr(ScopedBackend, "dispatch", delayed_dispatch)
    row = _append_target(await tools.call("bind", {"name": "destination"}))
    arguments = {"target": row["target"], "text": "17.25 USD", "client_token": "delayed-owner"}
    pending = asyncio.create_task(tools.call("act", arguments))
    await asyncio.wait_for(entered.wait(), 3)
    pending.cancel()
    with pytest.raises(asyncio.CancelledError):
        await pending
    retained = tools.service.journal.by_token(tools.backend.task, "delayed-owner")
    assert tools.service.executor.custody(retained) == "active"
    before = await tools.call("status", {"client_token": "delayed-owner", "reconcile": True})
    assert before["disposition"] == "unknown" and before["current"]["agreement"] == "no"
    assert (await tools.call("act", arguments))["repeat"] and len(launches) == 1
    release.set()
    deadline = asyncio.get_running_loop().time() + 3
    while tools.service.executor.read_result(retained) is None:
        assert asyncio.get_running_loop().time() < deadline
        await asyncio.sleep(0.01)
    after = await tools.call("status", {"client_token": "delayed-owner", "reconcile": True})
    assert after["disposition"] == "applied" and after["current"]["agreement"] == "yes"
    assert len(launches) == 1 and len([v for k, v in world.writes if k == "AXSelectedText"]) == 1


@pytest.mark.parametrize("change", ["role", "frame", "ambiguous"])
async def test_capability_readback_identity_loss_stays_unknown_without_retry(text_capability, change):
    from jevdual.capability.contracts import CapabilityError

    world, tools = text_capability
    row = _append_target(await tools.call("bind", {"name": "destination"}))
    world.after_insert = change
    arguments = {"target": row["target"], "text": "17.25 USD", "client_token": "uncertain-append"}
    result = await tools.call("act", arguments)
    assert result["disposition"] == "unknown" and world.content == "Invoice report\n17.25 USD"
    status = await tools.call("status", {"operation": result["operation_id"], "reconcile": True})
    assert status["disposition"] == "unknown"
    repeated = await tools.call("act", arguments)
    assert repeated["repeat"] and repeated["operation_id"] == result["operation_id"]
    with pytest.raises(CapabilityError) as caught:
        await tools.call("act", {"target": row["target"], "text": "another append"})
    assert caught.value.code == "busy"
    assert len([v for k, v in world.writes if k == "AXSelectedText"]) == 1


class _Client:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return None


class _Verifier:
    """Accepts when the last word of every requirement is on the window; the models are not under test."""

    def __init__(self, client):
        pass

    #: every judgment asked for, and the probability a scenario wants back (secondary audit 2026-09-27)
    judged: ClassVar[list[list[str]]] = []
    p: ClassVar[float] = 0.05

    async def judge_destructive(self, task, targets, *, url, title):
        _Verifier.judged.append([t["label"] for t in targets])
        return [_Verifier.p for _ in targets]

    async def verify(self, task, requirements, menu, answer, *, answer_expected, trajectory, **_):
        unmet = {r: (0.05 if r.split()[-1] in menu.page_text else 0.95) for r in requirements}
        ok = all(p < 0.5 for p in unmet.values())
        return SimpleNamespace(
            band="accept" if ok else "reject",
            complete=0.95 if ok else 0.1,
            reason="all requirements on the window" if ok else "a requirement is not on the window",
            unmet=unmet,
            unmet_effective=unmet,
            unsupported_claims=[],
        )


class _Policy:
    """System 1 proposes the next label from a script, by the id it holds on the menu it was shown."""

    script: ClassVar[list[str]] = []

    def __init__(self, client):
        pass

    async def decide(self, menu, ctx):
        label = _Policy.script.pop(0)
        target = next(c.id for c in menu.candidates if c.label == label)
        return Decision(
            operation="click",
            operation_confidence=0.97,
            operation_probabilities={"click": 0.97},
            target=target,
            target_confidence=0.96,
            target_probabilities={target: 0.96},
            alternates=(),
            nouls={},
            model="fake",
            request_tokens=None,
            latency_ms=1.0,
        )


@pytest.fixture
def world(monkeypatch):
    _mac_selectors(monkeypatch)
    w = World()
    import jevdual.keys
    import jevdual.policy
    import jevdual.verify
    import typesafe_sdk

    monkeypatch.setattr(cd.CuaDriver, "create", staticmethod(w.create))
    monkeypatch.setattr(typesafe_sdk, "AsyncTypeSafeClient", _Client)
    monkeypatch.setattr(jevdual.keys, "load_keys", lambda *a, **k: {"TYPESAFE_API_KEY": "test"})
    monkeypatch.setattr(jevdual.verify, "Verifier", _Verifier)
    monkeypatch.setattr(jevdual.policy, "JevPolicy", _Policy)
    return w


@pytest.fixture
def fw(tmp_path, capsys):
    """Run one footwork command in the test session; returns (exit code, stdout, stderr)."""
    session = str(tmp_path / "session")

    def run(*argv: str):
        extra = ["--settle", "0"] if argv[0] in ("do", "s1") else []
        code = cli.main([*argv, "--session", session, *extra])
        out = capsys.readouterr()
        return code, out.out, out.err

    run.session = tmp_path / "session"  # type: ignore[attr-defined]
    return run


def test_numeric_controls_keep_read_only_snapshot_values(world, fw):
    world.base["elements"].extend([
        {"element_index": 801, "role": "AXSlider", "label": "Track volume",
         "value": "0.75", "value_description": "-2.5 dB", "min": 0.0, "max": 1.0,
         "actions": ["AXIncrement", "AXDecrement"], "enabled": True},
        {"element_index": 802, "role": "AXIncrementor", "label": "Tempo", "value": "105",
         "value_description": "105 BPM", "actions": ["AXIncrement", "AXDecrement"], "enabled": True},
    ])
    code, out, err = fw("start", "Read faders without changing them", "--app", "Calculator")
    assert code == 0, (out, err)
    assert "'Track volume' = '0.75'" in out
    assert "'Tempo' = '105'" in out
    code, out, err = fw("look")
    assert code == 0 and "'Track volume' = '0.75'" in out, (out, err)
    saved = json.loads((fw.session / "session.json").read_text())
    controls = {c["label"]: c for c in saved["last_candidates"]}
    assert controls["Track volume"]["numeric"] == {
        "source": "cua.window_state", "value": 0.75, "min": 0.0, "max": 1.0,
        "value_description": "-2.5 dB", "value_description_truncated": False, "range_valid": True,
    }
    assert controls["Tempo"]["numeric"]["value"] == 105
    assert "min" not in controls["Tempo"]["numeric"]
    assert all(controls[name]["operations"] == ["click"] for name in ("Track volume", "Tempo"))
    assert world.presses == [] and world.tool_calls == []


def test_linux_browser_start_recovers_window_in_exact_owned_profile(world, fw, monkeypatch):
    from jevdual import browser_driver as browser
    from jevdual import browser_target

    monkeypatch.setattr(browser_target, "_catalog", lambda pid: (
        {"pid": pid, "incarnation": 1.0}, [{"type": "page", "id": "page-1", "url": ""}]))

    opened, running = [], [False]
    monkeypatch.setattr(browser, 'sys', SimpleNamespace(platform='linux'))
    monkeypatch.setattr(browser, 'launch_chrome', lambda *_: 42)
    monkeypatch.setattr(browser, '_begin_chrome', lambda *_, **__: (42, None))
    monkeypatch.setattr(browser, 'chrome_pid', lambda: 42)
    monkeypatch.setattr(browser, 'chrome_executable', lambda: '/qualified/chromium')
    monkeypatch.setattr(browser, '_incarnation', lambda pid: 1.0, raising=False)
    monkeypatch.setattr(browser, '_recovery_flags', lambda pid, incarnation: [])

    class Driver:
        async def list_windows(self, _):
            window = SimpleNamespace(pid=42, window_id=7, bounds=SimpleNamespace(width=100, height=100))
            return SimpleNamespace(windows=[window] if running[0] else [])

        async def shutdown(self):
            pass

    def spawn(args, **_):
        opened.append(args)
        running[0] = True
        return SimpleNamespace(pid=99, poll=lambda: 0, wait=lambda **_: 0)

    async def attach(self):
        self.target_id, self.tab_id = 'target', 'tab'
        return {}

    async def observe(self, **_):
        return browser.menu_from_semantic({'snapshot': {'id': 'fixture', 'complete': True},
                                           'content_refs': [{'role': 'paragraph', 'name': 'Recovered page'}]})

    monkeypatch.setattr(browser, 'configured_driver', lambda pid: Driver())
    monkeypatch.setattr(browser.subprocess, 'run', spawn)
    monkeypatch.setattr(browser.subprocess, 'Popen', spawn)
    monkeypatch.setattr(browser.BrowserBridge, 'attach', attach)
    monkeypatch.setattr(browser.BrowserBridge, 'observe', observe)
    code, out, err = fw('start', 'Recover the owned browser', '--browser')
    assert code == 0, err
    assert 'Recovered page' in out
    assert opened and opened[0][0] == '/qualified/chromium'
    assert '--new-window' in opened[0]
    assert f'--user-data-dir={browser.PROFILE_DIR}' in opened[0]


def _state(fw) -> dict:
    return json.loads((fw.session / "session.json").read_text())


def _id(out: str, label: str) -> int:
    for line in out.splitlines():
        s = line.strip()
        if s.startswith("[") and f"'{label}'" in s:
            return int(s[1 : s.index("]")])
    raise AssertionError(f"{label!r} not in the observation")


@pytest.mark.parametrize("observed_pid,observed_name,expected", [
    (77, "Org.xfce.mousepad", 0),
    (78, "Org.xfce.mousepad", 2),
    (77, "UnrelatedApplication", 2),
])
def test_linux_start_matches_observed_alias_only_to_requested_process(
    world, fw, monkeypatch, observed_pid, observed_name, expected
):
    from jevdual import native

    monkeypatch.setattr(native, "sys", SimpleNamespace(platform="linux"))
    world.base.update(app_name=observed_name, pid=observed_pid, elements=[], tree_markdown="")

    async def apps(inp):
        return SimpleNamespace(apps=[SimpleNamespace(
            name="Mousepad", bundle_id="org.xfce.mousepad", pid=77, running=True
        )])

    monkeypatch.setattr(world, "list_apps", apps)
    code, out, err = fw("start", "Inspect the owned editor", "--app", "Mousepad", "--pid", "77")
    assert code == expected, (out, err)
    if expected == 0:
        assert "Mousepad:" in out
        assert _state(fw)["app"] == "Mousepad"
    else:
        assert "does not match the requested app and PID" in err


def test_a_calculator_job_from_start_to_a_verified_done(world, fw):
    code, out, _ = fw(
        "start", "Compute 48 times 13", "--app", "Calculator", "--require", "The display shows 624"
    )
    assert code == 0 and "bound Calculator" in out
    for label in ("All Clear", "4", "8", "Multiply", "1", "3", "Equals"):
        # a number is an id, so digits are chosen by the id the last observation printed for them
        target = str(_id(out, label)) if label.isdigit() else label
        code, out, err = fw("do", "click", target, "--no-judge")
        assert code == 0, err
    assert world.display() == "624"
    code, out, _ = fw("done", "624")
    assert code == 0 and "accepted" in out
    st = _state(fw)
    assert st["status"] == "done"
    # every press after the first changed the window, so each earlier action has a confirmed receipt
    receipts = [m for m in st["memory"] if "->" in m and "click(" in m]
    assert len(receipts) == 7 and all(m.endswith("-> confirmed") for m in receipts[1:])


def test_s1_act_dispatches_the_proposal(world, fw):
    # 2026-09-25: `s1 --act` read decision.text, which Decision does not have, and crashed
    fw("start", "Compute 7", "--app", "Calculator")
    _Policy.script = ["7"]
    code, out, err = fw("s1", "--act")
    assert code == 0, err
    assert "System 1 proposes: click" in out and world.presses == ["7"]


def test_an_installed_app_that_is_not_running_is_named_not_a_window_error(world, fw):
    world.apps = [("Calculator", 0, False)]
    code, _, err = fw("start", "Compute 7", "--app", "Calculator")
    assert code == 2 and "installed but not running" in err


def test_a_changed_window_refuses_the_chosen_id_and_nothing_is_pressed(world, fw):
    # 2026-09-25: an overlay opened between look and do; the click went to what now held id 37
    _, out, _ = fw("start", "Compute 7", "--app", "Calculator")
    seven = _id(out, "7")
    world.relabels[seven] = "sin"  # the person switched the calculator's mode
    code, out, err = fw("do", "click", str(seven), "--no-judge")
    assert code == 4 and "it was '7'" in err and "Nothing dispatched" in err
    assert world.presses == []


def test_delete_pauses_until_authorized_and_a_press_that_changes_nothing_says_so(world, fw):
    fw("start", "Clear the last digit", "--app", "Calculator")
    code, out, _ = fw("do", "click", "Delete", "--no-judge")
    assert code == 3 and "paused before dispatch" in out and world.presses == []
    code, out, _ = fw("do", "click", "Delete", "--no-judge", "--authorize", "Delete")
    assert code == 0 and world.presses == ["Delete"]
    # the display was 0 and is still 0: the Driver confirmed delivery, the window did not change.
    # `do` reobserves and prints the receipt itself; a later `look` has no pending action left
    assert "suspected no-op" in out and "reported the press as delivered" in out
    assert _state(fw)["memory"][-1].endswith("click(Delete) -> suspected_noop")
    assert "receipt:" not in fw("look")[1]


def test_background_only_sends_no_hotkey(world, fw):
    fw("start", "Save", "--app", "Calculator")
    # a chord may press any button on screen, and Calculator's backspace is labelled "Delete"
    code, out, _ = fw("do", "hotkey", "cmd", "s")
    assert code == 3 and "on button 'Delete' reachable by" in out
    code, out, _ = fw("do", "hotkey", "cmd", "s", "--authorize", "Delete")
    assert code == 0 and "not sent" in out and "requires_foreground" in out
    assert world.tool_calls == [] and world.presses == []


@pytest.mark.parametrize("captured", [False, True])
def test_linux_refused_save_records_no_dispatch(world, fw, monkeypatch, captured):
    from jevdual import native

    monkeypatch.setattr(native, "sys", SimpleNamespace(platform="linux"))
    attempts = []

    async def refused(name, args_json):
        attempts.append((name, json.loads(args_json)))
        if captured:
            from pathlib import Path

            path = Path(__file__).parents[1] / "results/linux-vm-save-receipt-20261030/045fc5d-refused-profile-sdk.json"
            record = json.loads(path.read_text())
            return cd.ToolResult(
                text=record["text"], images=[], structured_json=record["structured_json"],
                is_error=record["is_error"], error_code=record["error_code"], action=None,
                verification=None, degraded=record["degraded"], raw_json=record["raw_json"],
            )
        return SimpleNamespace(
            action=None, is_error=True, error_code="foreground_unavailable",
            text="window did not become active; no input was sent",
            structured_json=json.dumps({
                "code": "foreground_unavailable", "effect": "none",
                "detail": "window did not become active; no input was sent",
                "suggestion": "Confirm the exact window before retrying",
            }),
        )

    monkeypatch.setattr(world, "call_tool", refused)
    assert fw("start", "Save", "--app", "Calculator", "--mode", "exclusive_desktop")[0] == 0
    code, out, err = fw("do", "hotkey", "ctrl", "s", "--no-judge", "--authorize", "Delete")
    assert code == 0, err
    assert len(attempts) == 1 and attempts[0][0] == "hotkey"
    assert world.tool_calls == world.presses == []
    assert "not sent" in out and "foreground_unavailable" in out
    assert _state(fw)["memory"][-1].endswith("hotkey(ctrl+s) -> refused")


def test_an_opaque_driver_error_does_not_claim_no_delivery(world, fw):
    fw("start", "Compute 8", "--app", "Calculator")
    _, out, _ = fw("look")
    world.refuse.add("8")
    code, out, _ = fw("do", "click", str(_id(out, "8")), "--no-judge")
    assert code == 0 and "driver says unverifiable" in out and world.presses == []
    assert "receipt: Receipt for click(8): unverifiable" in out
    assert _state(fw)["memory"] == ["step 1: click(8) -> unverifiable"]


# ---- package G: a carried value, its provenance and the exact saved-file oracle ----


def _compute_624(fw) -> None:
    code, out, _ = fw("start", "Compute 48 times 13", "--app", "Calculator")
    for label in ("All Clear", "4", "8", "Multiply", "1", "3", "Equals"):
        target = str(_id(out, label)) if label.isdigit() else label
        code, out, err = fw("do", "click", target, "--no-judge")
        assert code == 0, err


def test_a_read_value_carries_where_it_came_from_and_the_file_oracle_is_exact(world, fw, tmp_path):
    _compute_624(fw)
    code, out, err = fw("read", "--match", r"(?m)^\s*‎?(\d[\d,]*)\s*$", "--as", "result")
    assert code == 0, err
    assert "@result = '624'" in out and "native Calculator" in out and "step 7" in out
    saved = tmp_path / "note.txt"
    saved.write_text("Result\n624\n")
    code, out, _ = fw("check-file", str(saved), "@result")
    assert code == 0 and out.startswith("confirmed: line 2 of") and "@result = '624'" in out
    # a line that only contains the value is not the value: the oracle is exact
    saved.write_text("Result: 624\n")
    code, out, _ = fw("check-file", str(saved), "@result")
    assert code == 6 and "contains the text but is not equal to it" in out
    st = _state(fw)
    assert any("check-file" in m and m.endswith("-> failed") for m in st["memory"])


def test_an_unknown_carry_and_a_missing_match_dispatch_nothing(world, fw, tmp_path):
    _compute_624(fw)
    presses = len(world.presses)
    code, _, err = fw("read", "--match", "no such text", "--as", "x")
    assert code == 4 and "does not occur" in err
    code, _, err = fw("do", "append", "Equals", "@missing")
    assert code == 4 and "@missing was not read in session" in err
    assert len(world.presses) == presses
    code, _, err = fw("check-file", str(tmp_path / "absent.txt"), "@missing")
    assert code == 4


# ---- secondary audit (2026-09-27): real-command gaps ----


def test_a_key_and_a_return_go_to_the_judge_through_the_real_command(world, fw):
    """authorize.py judged key and Enter since package B, but the CLI built the judge only for click,
    menu, hotkey and navigate, so a Return reached no judgment through `footwork do`."""
    _Verifier.judged.clear()
    _Verifier.p = 0.95
    try:
        # "Delete" granted, so the keyword rule stands aside and the judgment itself is what pauses
        fw("start", "Compute", "--app", "Calculator", "--authorize", "Delete")
        code, out, err = fw("do", "key", "Return")
        assert _Verifier.judged, f"the judge was never asked: {code} {out[:300]} {err[:300]}"
        assert code == 3 and "paused before dispatch" in out and "judgment p=0.95" in out
        assert world.presses == []
    finally:
        _Verifier.p = 0.05


@pytest.mark.parametrize(
    "words",
    [
        ("click", "All Clear"),
        ("key", "Tab"),
        ("hotkey", "cmd", "s"),
        ("menu", "File > Save"),
        ("enter", "All Clear"),
        ("navigate", "http://127.0.0.1/fixture"),
    ],
)
def test_missing_required_judge_pauses_operator_routes(world, fw, monkeypatch, words):
    import jevdual.keys
    from jevdual.native import NativeBridge

    dispatch_calls = []

    def spy(method):
        original = getattr(NativeBridge, method, None)

        async def recorded(*args, **kwargs):
            dispatch_calls.append(method)
            if original is None:
                raise RuntimeError(f"unexpected {method} dispatch on native fixture")
            return await original(*args, **kwargs)

        return recorded

    for method in ("act", "key", "hotkey", "menu", "navigate"):
        monkeypatch.setattr(NativeBridge, method, spy(method), raising=False)

    fw("start", "Compute", "--app", "Calculator")
    monkeypatch.setattr(jevdual.keys, "load_keys", lambda *a, **k: {})
    code, out, err = fw("do", *words)
    assert code == 3 and "judgment_unavailable" in out, (code, out, err)
    assert dispatch_calls == []
    assert world.presses == []
    assert _state(fw).get("pending") is None


def test_explicit_no_judge_preserves_keyword_only_mode(world, fw, monkeypatch):
    import jevdual.keys

    fw("start", "Compute", "--app", "Calculator")
    monkeypatch.setattr(jevdual.keys, "load_keys", lambda *a, **k: {})
    code, out, err = fw("do", "click", "All Clear", "--no-judge")
    assert code == 0, (out, err)
    assert world.presses == ["All Clear"]
    code, out, _ = fw("do", "click", "Delete", "--no-judge")
    assert code == 3 and "paused before dispatch" in out
    assert world.presses == ["All Clear"]


def test_missing_judge_is_not_cleared_by_an_exact_grant(world, fw, monkeypatch):
    import jevdual.keys

    fw("start", "Compute", "--app", "Calculator")
    fw("grant", "click", "All Clear")
    monkeypatch.setattr(jevdual.keys, "load_keys", lambda *a, **k: {})
    code, out, err = fw("do", "click", "All Clear")
    assert code == 3 and "judgment_unavailable" in out, (code, out, err)
    assert world.presses == []


def test_observations_remain_available_without_judgment_credentials(world, fw, monkeypatch):
    import jevdual.keys

    fw("start", "Compute", "--app", "Calculator")
    monkeypatch.setattr(jevdual.keys, "load_keys", lambda *a, **k: {})
    code, out, err = fw("look")
    assert code == 0 and "All Clear" in out, (out, err)
    assert world.presses == []


def test_post_press_driver_error_is_not_reported_as_refusal(world, fw, monkeypatch):
    original = world.click

    async def press_then_fail(inp):
        await original(inp)
        raise RuntimeError("post-press acknowledgement lost")

    fw("start", "Compute", "--app", "Calculator")
    monkeypatch.setattr(world, "click", press_then_fail)
    code, out, err = fw("do", "click", "All Clear", "--no-judge")
    assert code == 0, err
    assert world.presses == ["All Clear"]
    records = [json.loads(line) for line in (fw.session / "session.jsonl").read_text().splitlines()]
    action = next(r for r in records if r["kind"] == "do")
    assert action["driver_effect"] == "unverifiable", action
    assert "not applied" not in out
    assert "unverifiable" in out


def test_post_press_outer_runtime_error_remains_uncertain(world, fw, monkeypatch):
    from jevdual.native import NativeBridge

    original = NativeBridge.act

    async def press_then_fail(self, *args, **kwargs):
        await original(self, *args, **kwargs)
        raise RuntimeError("bridge reply lost after input")

    fw("start", "Compute", "--app", "Calculator")
    monkeypatch.setattr(NativeBridge, "act", press_then_fail)
    code, out, err = fw("do", "click", "All Clear", "--no-judge")
    assert code == 0, err
    assert world.presses == ["All Clear"]
    assert "not dispatched" not in out and "not applied" not in out
    assert "unverifiable" in out


def test_cancelled_granted_press_characterizes_missing_durable_intent(world, fw, monkeypatch):
    """OD2 diagnosis; durable admission must replace this characterization with safety assertions."""
    import asyncio

    from jevdual.native import NativeBridge

    original = NativeBridge.act

    async def press_then_cancel(self, *args, **kwargs):
        await original(self, *args, **kwargs)
        raise asyncio.CancelledError()

    fw("start", "Compute", "--app", "Calculator")
    fw("grant", "click", "Delete")
    monkeypatch.setattr(NativeBridge, "act", press_then_cancel)
    with pytest.raises(asyncio.CancelledError):
        fw("do", "click", "Delete", "--no-judge")
    assert world.presses == ["Delete"]
    records = [json.loads(line) for line in (fw.session / "session.jsonl").read_text().splitlines()]
    assert any(r["kind"] == "grant_used" for r in records)
    assert not any(r["kind"] == "do" for r in records)
    assert json.loads((fw.session / "grants.json").read_text())[0]["uses_left"] == 0
    monkeypatch.setattr(NativeBridge, "act", original)
    fw("grant", "click", "Delete")
    code, _, err = fw("do", "click", "Delete", "--no-judge")
    assert code == 0, err
    assert world.presses == ["Delete", "Delete"]


def _durable_start(fw, monkeypatch, tmp_path, app="Calculator"):
    import jevdual.session_operations as operations

    monkeypatch.setattr(
        operations,
        "native_identity",
        lambda pid, window_id: {"boot": "test-boot", "pid": pid, "start": "1.0", "window_id": window_id},
    )
    authority = tmp_path / "authority.sqlite"
    code, out, err = fw("start", "Compute", "--app", app, "--authority", str(authority))
    assert code == 0, (out, err)
    return authority


def test_durable_cancelled_granted_press_blocks_retry_without_extra_input(world, fw, monkeypatch, tmp_path):
    import asyncio

    from jevdual.native import NativeBridge

    authority = _durable_start(fw, monkeypatch, tmp_path)
    fw("grant", "click", "Delete")
    original = NativeBridge.act

    async def cancel_after_press(self, *args, **kwargs):
        await original(self, *args, **kwargs)
        raise asyncio.CancelledError()

    monkeypatch.setattr(NativeBridge, "act", cancel_after_press)
    with pytest.raises(asyncio.CancelledError):
        fw("do", "click", "Delete", "--no-judge", "--token", "delete-once")
    assert world.presses == ["Delete"]
    monkeypatch.setattr(NativeBridge, "act", original)
    code, out, err = fw("do", "click", "Delete", "--no-judge", "--token", "delete-once")
    assert code == 0 and "unknown" in out, (out, err)
    code, out, err = fw("do", "click", "Delete", "--no-judge", "--token", "another-delete")
    assert code != 0 and "busy" in (out + err).lower(), (out, err)
    assert world.presses == ["Delete"]
    from jevdual.session_operations import SessionOperations

    with SessionOperations(authority) as ops:
        assert len(ops.status()) == 1
        assert ops.status()[0].state == "unknown"


def test_durable_replay_needs_no_current_app_and_changed_request_conflicts(world, fw, monkeypatch, tmp_path):
    from jevdual import session

    _durable_start(fw, monkeypatch, tmp_path)
    assert fw("do", "click", "All Clear", "--no-judge", "--token", "clear-once")[0] == 0

    def unavailable(*args, **kwargs):
        raise AssertionError("replay must not bind the app")

    monkeypatch.setattr(session, "bind", unavailable)
    code, out, err = fw("do", "click", "All Clear", "--no-judge", "--token", "clear-once")
    assert code == 0 and "operation" in out, (out, err)
    assert world.presses == ["All Clear"]
    code, out, err = fw("do", "click", "Delete", "--no-judge", "--token", "clear-once")
    assert code != 0 and "token_conflict" in (out + err), (out, err)


def test_durable_lost_projection_replays_finished_operation(world, fw, monkeypatch, tmp_path):
    from jevdual.session import SessionState

    _durable_start(fw, monkeypatch, tmp_path)
    original = SessionState.log
    failed = False

    def lose_do(self, record):
        nonlocal failed
        if record.get("kind") == "do" and not failed:
            failed = True
            raise OSError("projection write lost after journal finish")
        return original(self, record)

    monkeypatch.setattr(SessionState, "log", lose_do)
    assert fw("do", "click", "All Clear", "--no-judge", "--token", "lost-response")[0] != 0
    code, out, err = fw("do", "click", "All Clear", "--no-judge", "--token", "lost-response")
    assert code == 0, (out, err)
    assert world.presses == ["All Clear"]
    records = [json.loads(line) for line in (fw.session / "session.jsonl").read_text().splitlines()]
    assert len([r for r in records if r["kind"] == "do"]) == 1


def test_durable_partial_projection_is_quarantined_before_replay_click_and_done(
    world, fw, monkeypatch, tmp_path
):
    from jevdual.session import SessionState
    from jevdual.session_operations import SessionOperations

    authority = _durable_start(fw, monkeypatch, tmp_path)
    original = SessionState.log
    fragment = b'{"kind":"do","operation_id":'
    failed = False

    def partial_do(self, record):
        nonlocal failed
        if record.get("kind") == "do" and not failed:
            failed = True
            with (self.path / "session.jsonl").open("ab") as stream:
                stream.write(fragment)
            raise OSError("projection interrupted after partial bytes")
        return original(self, record)

    monkeypatch.setattr(SessionState, "log", partial_do)
    assert fw("do", "click", "All Clear", "--no-judge", "--token", "partial-response")[0] != 0
    with SessionOperations(authority) as operations:
        (operation,) = operations.status()
        assert operation.state == "final"
    damaged = (fw.session / "session.jsonl").read_bytes()
    assert fragment in damaged
    code, out, err = fw("do", "click", "All Clear", "--no-judge", "--token", "partial-response")
    assert code == 0 and '"replay": true' in out, (out, err)
    code, out, err = fw("do", "click", "label:7", "--no-judge", "--token", "after-partial")
    assert code == 0, (out, err)
    code, out, err = fw("done", "7")
    assert code == 0 and "accepted" in out, (out, err)
    assert world.presses == ["All Clear", "7"]
    records = [json.loads(line) for line in (fw.session / "session.jsonl").read_text().splitlines()]
    repairs = [record for record in records if record.get("kind") == "projection_repair"]
    assert len(repairs) == 1
    assert (fw.session / repairs[0]["quarantine"]).read_bytes() == damaged
    assert sum(record.get("operation_id") == operation.id for record in records) == 1


def _legacy_unknown(authority):
    from jevdual.capability.journal import Journal

    with_journal = Journal(authority)
    try:
        operation, _ = with_journal.begin(
            task="legacy-task",
            resource="legacy-resource",
            observation="legacy-observation",
            target="legacy-target",
            move="append",
            args={"text": "unacknowledged"},
            client_token="legacy-token",
        )
        return operation.id
    finally:
        with_journal.close()


@pytest.mark.parametrize("later_count", [0, 101])
def test_durable_status_reports_legacy_unknown_without_operator_proof(
    world, fw, monkeypatch, tmp_path, later_count
):
    from jevdual.capability.journal import Journal

    authority = _durable_start(fw, monkeypatch, tmp_path)
    operation_id = _legacy_unknown(authority)
    journal = Journal(authority)
    try:
        for index in range(later_count):
            recent, _ = journal.begin(
                task="legacy-other",
                resource=f"resource-{index}",
                observation="legacy-observation",
                target="legacy-target",
                move="append",
                args={},
                client_token=f"recent-{index}",
            )
            journal.finish(recent.id, disposition="not_sent", phase="not_sent", evidence={})
    finally:
        journal.close()
    code, out, err = fw("status", "--reconcile")
    assert code == 0, (out, err)
    (blocker,) = json.loads(out)["domain_unresolved"]
    assert blocker["operation_id"] == operation_id and blocker["state"] == "unknown"
    assert blocker["disposition"] == "unknown" and blocker["reservation"] is None
    assert blocker["projection"] is None and blocker["protocol"] == "legacy"
    code, out, err = fw("do", "click", "All Clear", "--no-judge")
    assert code != 0 and "busy" in (out + err).lower()
    assert world.presses == []


@pytest.mark.parametrize(
    "scope",
    [
        "own",
        "domain",
        "legacy_domain",
        "context",
        "legacy_context",
        "legacy_own",
        "authority_pending",
        "authority_context_pending",
    ],
)
def test_done_refuses_unresolved_custody_before_keys_app_or_accepting_verifier(
    world, fw, monkeypatch, tmp_path, scope
):
    import jevdual.keys
    from jevdual import session
    from jevdual.session_operations import SessionOperations

    authority = _durable_start(fw, monkeypatch, tmp_path)
    context = tmp_path / "context"
    extra = []
    if scope in ("legacy_context", "legacy_own", "authority_pending", "authority_context_pending"):
        state = session.SessionState.load(fw.session)
        if scope in ("legacy_context", "authority_context_pending"):
            context.mkdir()
            state.dir = str(context)
            extra = ["--context-from", str(context)]
        if scope.startswith("legacy"):
            state.authority = ""
        state.pending = {"op": "click", "driver_effect": "unverifiable", "dispatched": None}
        state.save()  # Deliberately no do/receipt projection for the pending unknown.
    elif scope == "context":
        context.mkdir()
        state = session.SessionState.load(fw.session)
        state.dir, state.authority = str(context), str(tmp_path / "context.sqlite")
        state.save()
        _legacy_unknown(tmp_path / "context.sqlite")
        extra = ["--context-from", str(context)]
    elif scope == "legacy_domain":
        _legacy_unknown(authority)
    else:
        state = session.SessionState.load(fw.session)
        with SessionOperations(authority) as operations:
            operation = operations.admit(
                session_id=state.session_id if scope == "own" else "another-session",
                token="unfinished",
                request={"words": ["click", "Delete"]},
                resource="native:fixture",
                observation="old",
                target="1",
                move="click",
                authorization_basis="existing_policy",
                projection={"step": 1, "op": "click"},
            )
            operations.start(operation.id)

    calls = []
    monkeypatch.setattr(
        jevdual.keys, "load_keys", lambda: calls.append("keys") or {"TYPESAFE_API_KEY": "test"}
    )
    original_bind = session.bind

    async def counted_bind(state):
        calls.append("app")
        return await original_bind(state)

    monkeypatch.setattr(session, "bind", counted_bind)
    original_verify = _Verifier.verify

    async def accepting_verify(self, *args, **kwargs):
        calls.append("verifier")
        return await original_verify(self, *args, **kwargs)

    monkeypatch.setattr(_Verifier, "verify", accepting_verify)
    code, out, err = fw("done", "looks complete", *extra)
    assert code == 5 and "unresolved" in out + err, (out, err)
    assert calls == []
    assert _state(fw)["status"] == "open" and world.presses == []


@pytest.mark.parametrize("same_domain", [False, True])
def test_done_retains_context_ownership_through_verifier_without_relocking_shared_domain(
    world, fw, monkeypatch, tmp_path, same_domain
):
    from jevdual.capability.journal import JournalLocked
    from jevdual.session import SessionState
    from jevdual.session_operations import SessionOperations

    authority = _durable_start(fw, monkeypatch, tmp_path)
    context = tmp_path / "context"
    context.mkdir()
    state = SessionState.load(fw.session)
    context_authority = authority if same_domain else tmp_path / "context.sqlite"
    state.dir, state.authority = str(context), str(context_authority)
    state.save()
    if not same_domain:
        SessionOperations(context_authority).close()
    seen = []
    original_verify = _Verifier.verify

    async def accept_with_owned_context(self, *args, **kwargs):
        with pytest.raises(JournalLocked):
            SessionOperations(context_authority)
        seen.append("context held")
        return await original_verify(self, *args, **kwargs)

    monkeypatch.setattr(_Verifier, "verify", accept_with_owned_context)
    code, out, err = fw("done", "complete", "--context-from", str(context))
    assert code == 0 and "accepted" in out, (out, err)
    assert seen == ["context held"]
    SessionOperations(context_authority).close()  # The bounded command releases both domains.


def test_done_repairs_settled_durable_context_projection_without_repeating_effect(
    world, fw, monkeypatch, tmp_path
):
    from jevdual.session_operations import SessionOperations

    authority = _durable_start(fw, monkeypatch, tmp_path)
    context = tmp_path / "settled-context"
    assert (
        cli.main(
            [
                "start",
                "Compute",
                "--app",
                "Calculator",
                "--session",
                str(context),
                "--authority",
                str(authority),
            ]
        )
        == 0
    )
    assert (
        cli.main(
            [
                "do",
                "click",
                "All Clear",
                "--no-judge",
                "--session",
                str(context),
                "--token",
                "context-once",
                "--settle",
                "0",
            ]
        )
        == 0
    )
    with SessionOperations(authority) as operations:
        (operation,) = operations.status()
        assert operation.state == "final"
    log = context / "session.jsonl"
    with log.open("ab") as stream:
        stream.write(b'{"kind":"interrupted-context"')
    damaged = log.read_bytes()
    code, out, err = fw("done", "complete", "--context-from", str(context))
    assert code == 0 and "accepted" in out, (out, err)
    assert world.presses == ["All Clear"]
    records = [json.loads(line) for line in log.read_bytes().splitlines()]
    repair = next(record for record in records if record.get("kind") == "projection_repair")
    assert (context / repair["quarantine"]).read_bytes() == damaged
    assert (
        sum(record.get("kind") == "do" and record.get("operation_id") == operation.id for record in records)
        == 1
    )
    assert any(record.get("kind") == "receipt" for record in records)


def test_done_refuses_corrupt_legacy_context_before_keys_app_or_provider(world, fw, monkeypatch, tmp_path):
    import jevdual.keys
    from jevdual import session

    _durable_start(fw, monkeypatch, tmp_path)
    context = tmp_path / "legacy-context"
    context.mkdir()
    state = session.SessionState.load(fw.session)
    state.dir, state.authority = str(context), ""
    state.save()
    log = context / "session.jsonl"
    original = b'{"kind":"receipt","effect":"confirmed"}\n{"interrupted":'
    log.write_bytes(original)
    calls = []
    monkeypatch.setattr(jevdual.keys, "load_keys", lambda: calls.append("keys") or {})

    async def forbidden_bind(state):
        calls.append("app")
        raise AssertionError("corrupt legacy evidence must refuse before app binding")

    monkeypatch.setattr(session, "bind", forbidden_bind)
    code, out, err = fw("done", "complete", "--context-from", str(context))
    assert code == 5 and "context_evidence_unreadable" in out + err, (out, err)
    assert calls == [] and _state(fw)["status"] == "open"
    assert log.read_bytes() == original and not list(context.glob("session.interrupted-*"))


def test_durable_process_change_refuses_new_input_but_status_stays_available(
    world, fw, monkeypatch, tmp_path
):
    import jevdual.session_operations as operations

    _durable_start(fw, monkeypatch, tmp_path)
    monkeypatch.setattr(
        operations,
        "native_identity",
        lambda pid, window_id: {"boot": "test-boot", "pid": pid, "start": "2.0", "window_id": window_id},
    )
    code, out, err = fw("do", "click", "All Clear", "--no-judge", "--token", "new-process")
    assert code != 0, (out, err)
    assert world.presses == []
    assert fw("status")[0] == 0


def test_durable_start_preserves_existing_history(world, fw, monkeypatch, tmp_path):
    authority = _durable_start(fw, monkeypatch, tmp_path)
    assert fw("do", "click", "All Clear", "--no-judge", "--token", "retained")[0] == 0
    before = (fw.session / "session.jsonl").read_text()
    code, _, _ = fw("start", "Replacement", "--app", "Calculator", "--authority", str(authority))
    assert code != 0
    assert (fw.session / "session.jsonl").read_text().startswith(before)


def test_durable_domain_blocks_another_session_before_missing_secret_resolution(
    world, fw, monkeypatch, tmp_path, capsys
):
    from jevdual.native import NativeBridge

    authority = _durable_start(fw, monkeypatch, tmp_path)

    async def uncertain(self, *args, **kwargs):
        raise RuntimeError("delivery cannot be determined")

    monkeypatch.setattr(NativeBridge, "act", uncertain)
    assert fw("do", "click", "All Clear", "--no-judge", "--token", "uncertain")[0] == 0
    other = tmp_path / "another-session"
    assert (
        cli.main(
            [
                "start",
                "Another",
                "--app",
                "Calculator",
                "--session",
                str(other),
                "--authority",
                str(authority),
            ]
        )
        == 0
    )
    capsys.readouterr()
    monkeypatch.delenv("FOOTWORK_SECRET_MISSING", raising=False)
    code = cli.main(
        [
            "do",
            "type",
            "anything",
            "{MISSING}",
            "--session",
            str(other),
            "--token",
            "blocked",
            "--settle",
            "0",
        ]
    )
    output = capsys.readouterr()
    assert code != 0 and "busy" in (output.out + output.err).lower()
    assert "export FOOTWORK_SECRET" not in output.err
    assert world.presses == []


def test_durable_lock_contention_does_not_write_another_owners_log(world, fw, monkeypatch, tmp_path):
    from jevdual.session_operations import SessionOperations

    authority = _durable_start(fw, monkeypatch, tmp_path)
    before = (fw.session / "session.jsonl").read_bytes()
    with SessionOperations(authority):
        code, _, _ = fw("look")
        assert code != 0
        assert (fw.session / "session.jsonl").read_bytes() == before


def test_durable_secret_request_replays_without_secret_and_never_persists_value(
    world, fw, monkeypatch, tmp_path
):
    import asyncio

    world.base["elements"].append(
        {
            "element_index": 999999,
            "role": "AXTextField",
            "label": "Fixture input",
            "value": "",
            "parent_index": 0,
        }
    )
    authority = _durable_start(fw, monkeypatch, tmp_path)
    value = "fixture-private-value"
    monkeypatch.setenv("FOOTWORK_SECRET_DEMO", value)
    attempts = []

    async def set_then_cancel(name, args_json):
        assert name == "set_value"
        attempts.append(json.loads(args_json)["value"])
        raise asyncio.CancelledError()

    monkeypatch.setattr(world, "call_tool", set_then_cancel)
    words = ("do", "type", "Fixture input", "{DEMO}", "--no-judge", "--token", "secret-input")
    try:
        result = fw(*words)
    except asyncio.CancelledError:
        pass
    else:
        pytest.fail(f"driver boundary was not reached: {result!r}")
    assert attempts == [value]
    monkeypatch.delenv("FOOTWORK_SECRET_DEMO")
    code, out, err = fw(*words)
    assert code == 0 and "unknown" in out, (out, err)
    assert len(attempts) == 1
    assert value not in out + err
    assert value.encode() not in authority.read_bytes()
    for name in ("session.json", "session.jsonl"):
        assert value not in (fw.session / name).read_text()
    code, out, err = fw("look")
    assert code != 0 and "secret_unavailable" in out + err
    assert fw("status")[0] == 0


def test_durable_short_secret_refuses_before_binding(world, fw, monkeypatch, tmp_path):
    from jevdual import session

    _durable_start(fw, monkeypatch, tmp_path)
    monkeypatch.setenv("FOOTWORK_SECRET_SHORT", "xy")

    def unexpected_bind(*args, **kwargs):
        raise AssertionError("short secret must be refused before binding")

    monkeypatch.setattr(session, "bind", unexpected_bind)
    code, out, err = fw("do", "type", "Anything", "{SHORT}", "--token", "short")
    assert code != 0 and "short_secret_unsupported" in out + err
    assert "xy" not in out + err
    assert world.presses == []


def test_retained_execution_reconciles_lost_finish_without_new_input(world, fw, monkeypatch, tmp_path):
    from jevdual import session
    from jevdual.session_operations import SessionOperations

    authority = _durable_start(fw, monkeypatch, tmp_path)
    fw("grant", "click", "Delete")
    original = SessionOperations.finish_from_execution

    def lost_finish(self, operation_id):
        raise OSError("lost journal finalization after retained runtime receipt")

    monkeypatch.setattr(SessionOperations, "finish_from_execution", lost_finish)
    code, out, err = fw("do", "click", "Delete", "--no-judge", "--token", "retained-return")
    assert code != 0, (out, err)
    assert world.presses == ["Delete"]
    monkeypatch.setattr(SessionOperations, "finish_from_execution", original)

    def no_live_app(*args, **kwargs):
        raise AssertionError("qualified reconciliation must not bind or dispatch")

    monkeypatch.setattr(session, "bind", no_live_app)
    code, out, err = fw("status", "--reconcile")
    assert code == 0 and "applied" in out, (out, err)
    assert fw("status", "--reconcile")[0] == 0
    assert fw("do", "click", "Delete", "--no-judge", "--token", "retained-return")[0] == 0
    assert world.presses == ["Delete"]
    with SessionOperations(authority) as operations:
        op = operations.status()[0]
        assert op.state == "final" and op.disposition == "applied"
        assert operations.receipt(op)["reservation"] == "spent"
        kinds = [event["kind"] for event in operations.events(op.id)]
        assert "recovered_unknown" in kinds and kinds.count("execution_reconciled") == 1


def test_reconciliation_without_retained_return_keeps_cancelled_input_unknown(
    world, fw, monkeypatch, tmp_path
):
    import asyncio

    from jevdual import session
    from jevdual.native import NativeBridge

    _durable_start(fw, monkeypatch, tmp_path)
    original = NativeBridge.act

    async def cancelled(self, *args, **kwargs):
        await original(self, *args, **kwargs)
        raise asyncio.CancelledError()

    monkeypatch.setattr(NativeBridge, "act", cancelled)
    with pytest.raises(asyncio.CancelledError):
        fw("do", "click", "All Clear", "--no-judge", "--token", "no-return")

    def no_live_app(*args, **kwargs):
        raise AssertionError("current state must not be used as execution proof")

    monkeypatch.setattr(session, "bind", no_live_app)
    code, out, err = fw("status", "--reconcile")
    assert code == 0 and "unknown" in out, (out, err)
    code, out, err = fw("do", "click", "All Clear", "--no-judge", "--token", "new-input")
    assert code != 0 and "busy" in out + err
    assert world.presses == ["All Clear"]


def test_retained_sent_unknown_does_not_become_success_on_reconciliation(world, fw, monkeypatch, tmp_path):
    from jevdual.session_operations import SessionOperations

    authority = _durable_start(fw, monkeypatch, tmp_path)
    fw("grant", "click", "Delete")
    original = world.click

    async def delivered_unknown(inp):
        await original(inp)
        return SimpleNamespace(
            effect="unverifiable",
            delivery=SimpleNamespace(mode="background", delivered_count=1),
            evidence=[],
            summary="input delivered; app effect unconfirmed",
        )

    monkeypatch.setattr(world, "click", delivered_unknown)
    code, out, err = fw("do", "click", "Delete", "--no-judge", "--token", "sent-unknown")
    assert code == 0, (out, err)
    code, out, err = fw("status", "--reconcile")
    assert code == 0 and "unknown" in out, (out, err)
    assert world.presses == ["Delete"]
    with SessionOperations(authority) as operations:
        op = operations.status()[0]
        assert op.state == "unknown" and op.phase == "sent"
        assert operations.receipt(op)["reservation"] == "spent"


def test_real_cli_live_append_retains_full_typed_value(world, fw, monkeypatch, tmp_path):
    from jevdual.completion import session_effects

    from tests.fixtures.native_world import TextWorld

    text_world = TextWorld(tmp_path / "note.txt", content="Prefix\n")
    text_world.install(monkeypatch)

    async def apps(inp):
        return SimpleNamespace(apps=[SimpleNamespace(name="TextEdit", pid=77, running=True)])

    async def windows(inp):
        return SimpleNamespace(
            windows=[
                SimpleNamespace(
                    window_id=40335, title="note.txt", bounds=SimpleNamespace(width=400, height=300)
                )
            ]
        )

    monkeypatch.setattr(text_world, "list_apps", apps, raising=False)
    monkeypatch.setattr(text_world, "list_windows", windows, raising=False)
    _durable_start(fw, monkeypatch, tmp_path, app="TextEdit")
    payload = "long-value-" + "x" * 240
    code, out, err = fw("do", "append", "1", payload, "--no-judge", "--token", "long-append")
    assert code == 0, (out, err)
    assert text_world.content == "Prefix\n" + payload
    assert len([item for item in text_world.writes if item[0] == "AXSelectedText"]) == 1
    facts = session_effects(fw.session)
    exact = [fact for fact in facts if fact.effect == "field_holds" and fact.usable]
    assert len(exact) == 1, [(fact.effect, fact.limits) for fact in facts]
    assert exact[0].values == (text_world.content,)


def test_a_raised_dispatch_error_ends_in_a_named_refusal_not_a_crash(world, fw, monkeypatch):
    """cmd_do caught a bridge exception, then read ``eff.readback`` with ``eff`` unassigned."""
    from jevdual.native import NativeBridge, NativeBridgeError

    async def boom(self, *a, **k):
        raise NativeBridgeError("element_missing", "the element went away")

    fw("start", "Compute", "--app", "Calculator")
    monkeypatch.setattr(NativeBridge, "act", boom)
    code, out, err = fw("do", "click", "All Clear", "--no-judge")
    assert code == 0, err
    assert "not dispatched" in out and "element_missing" in out
    assert "refused (not applied: element_missing" in out  # the receipt, printed with the fresh observation


def test_the_workflow_oracle_through_the_real_commands(world, fw, tmp_path):
    _compute_624(fw)
    code, _, err = fw("read", "--match", r"(?m)^\s*‎?(\d[\d,]*)\s*$", "--as", "result")
    assert code == 0, err
    doc = tmp_path / "doc.txt"
    doc.write_text("Result:\n")
    code, out, _ = fw("snapshot-file", str(doc))
    assert code == 0 and "8 characters" in out
    doc.write_text("Result:\n624\n624\n")
    code, out, _ = fw("check-file", str(doc), "@result", "--appended")
    assert code == 6 and "inserted 2 times" in out
    doc.write_text("Result:\n624")
    code, out, _ = fw("check-file", str(doc), "@result", "--appended")
    assert code == 0 and out.startswith("confirmed: line 2")


def test_a_new_session_does_not_inherit_an_old_sessions_carries(world, fw):
    _compute_624(fw)
    code, _, _ = fw("read", "--match", r"(?m)^\s*‎?(\d[\d,]*)\s*$", "--as", "result")
    assert code == 0
    fw("start", "Another job", "--app", "Calculator")
    code, _, err = fw("do", "append", "Equals", "@result")
    assert code == 4 and "@result was not read in session" in err


def test_a_driver_error_at_start_stops_with_its_reason_not_a_traceback(world, fw, monkeypatch):
    """G7 pilot: TextEdit's accessibility walk timed out in `footwork start`, which printed a DriverError
    traceback and left no session behind."""

    async def timeout(inp):
        raise RuntimeError("AX tree walk for pid=77 timed out after 20 s")

    monkeypatch.setattr(world, "get_window_state", timeout)
    code, _, err = fw("start", "Compute", "--app", "Calculator")
    assert code == 7 and "stopped: RuntimeError: AX tree walk for pid=77 timed out" in err
    assert "Traceback" not in err


def test_native_start_and_look_use_a_cua_capture_session(world, fw, monkeypatch):
    """CUA publishes screenshots only inside a named driver session."""
    original = world.get_window_state
    original_click = world.click
    sessions = []

    async def capture(inp):
        if inp.include_screenshot and inp.screenshot_out_file and not inp.session:
            raise RuntimeError(
                "tool='get_window_state', message='capture binding failed: capture binding is invalid. "
                "Not dispatching click.', error_code='capture_binding_failed'"
            )
        sessions.append(inp.session)
        return await original(inp)

    async def click(inp):
        assert inp.session == sessions[-1]
        return await original_click(inp)

    monkeypatch.setattr(world, "get_window_state", capture)
    monkeypatch.setattr(world, "click", click)
    code, out, err = fw("start", "Observe Calculator", "--app", "Calculator")
    assert code == 0, err
    assert "elements:" in out and (fw.session / "session.json").exists()
    code, out, err = fw("look")
    assert code == 0, err
    assert "elements:" in out
    code, _, err = fw("do", "click", str(_id(out, "7")), "--no-judge")
    assert code == 0, err
    assert world.presses == ["7"]


def test_look_until_observes_delayed_exact_control_without_input(world, fw, monkeypatch):
    assert fw("start", "Observe delayed form", "--app", "Calculator")[0] == 0
    original = world.get_window_state
    calls = []
    captures = []

    async def delayed(inp):
        snap = await original(inp)
        calls.append(snap["snapshot_id"])
        captures.append(inp.screenshot_out_file)
        if len(calls) >= 2:
            snap["elements"] = [
                {**row, "label": "Song description"} if row.get("label") == "7" else row
                for row in snap["elements"]
            ]
        return snap

    monkeypatch.setattr(world, "get_window_state", delayed)
    code, out, err = fw("look", "--until", "Song description", "--timeout", "1")
    assert code == 0, err
    assert len(calls) == 2 and len(set(calls)) == 2
    assert len(set(captures)) == 2
    assert "observed exact candidate label 'Song description' (1 match)" in out
    assert "not action authorization or task completion" in out
    assert world.presses == [] and world.tool_calls == []


def test_look_until_timeout_preserves_partial_menu_and_ignores_title_text(world, fw, monkeypatch):
    world.toggles = {910: ["Song description helper", "0"]}
    assert fw("start", "Observe delayed form", "--app", "Calculator")[0] == 0
    original = world.get_window_state

    async def only_text(inp):
        snap = await original(inp)
        snap["window_title"] = "Song description"
        snap["tree_markdown"] += '\nAXStaticText = "Song description"'
        snap["elements_complete"] = False
        return snap

    monkeypatch.setattr(world, "get_window_state", only_text)
    code, out, err = fw("look", "--until", "Song description", "--timeout", "0.1")
    assert code == 6
    assert "exact candidate label 'Song description' not observed" in err
    assert "elements:" in out and "this observation is incomplete" in out
    assert world.presses == [] and world.tool_calls == []


def test_look_until_duplicate_appearance_does_not_authorize_click(world, fw):
    world.toggles = {910: ["Ready", "0"], 911: ["Ready", "0"]}
    assert fw("start", "Observe duplicate controls", "--app", "Calculator")[0] == 0
    code, out, err = fw("look", "--until", "Ready", "--timeout", "1")
    assert code == 0, err
    assert "(2 matches)" in out
    code, out, err = fw("do", "click", "Ready", "--no-judge")
    assert code == 4 and "matches 2 elements" in out + err
    assert world.presses == []


@pytest.mark.parametrize(
    "options",
    [
        ["--until", ""], ["--until", "x" * 81], ["--until", " x"],
        ["--until", "Ready\n"], ["--timeout", "1"],
        *[["--until", "Ready", "--timeout", value] for value in ("0", "-1", "61", "nan", "inf")],
    ],
)
def test_look_until_invalid_bounds_do_not_bind(world, fw, monkeypatch, options):
    def forbidden(**kwargs):
        pytest.fail("invalid wait options must not create a driver")

    monkeypatch.setattr(cd.CuaDriver, "create", forbidden)
    code, _, err = fw("look", *options)
    assert code == 2 and "look:" in err
    assert world.n == 0


def test_look_until_deadline_cancels_slow_observation_and_shuts_down(world, fw, monkeypatch):
    import asyncio
    import time

    assert fw("start", "Observe delayed form", "--app", "Calculator")[0] == 0
    events = []

    async def slow(inp):
        try:
            await asyncio.sleep(2)
        finally:
            events.append("observation cancelled")

    async def shutdown():
        events.append("shutdown")

    monkeypatch.setattr(world, "get_window_state", slow)
    monkeypatch.setattr(world, "shutdown", shutdown)
    started = time.monotonic()
    code, out, err = fw("look", "--until", "Ready", "--timeout", "0.1")
    assert code == 6 and time.monotonic() - started < 1
    assert "no observation completed before the deadline" in err
    assert "elements:" not in out
    assert events == ["observation cancelled", "shutdown"]
    assert world.presses == [] and world.tool_calls == []


def test_look_until_driver_timeout_keeps_its_actual_failure(world, fw, monkeypatch):
    assert fw("start", "Observe delayed form", "--app", "Calculator")[0] == 0

    async def broken(inp):
        raise TimeoutError("driver AX RPC expired")

    monkeypatch.setattr(world, "get_window_state", broken)
    code, _, err = fw("look", "--until", "Ready", "--timeout", "1")
    assert code == 7 and "driver AX RPC expired" in err
    assert "not observed" not in err


def test_look_until_refuses_browser_before_driver_binding(world, fw, monkeypatch):
    assert fw("start", "Observe form", "--app", "Calculator")[0] == 0
    path = fw.session / "session.json"
    raw = json.loads(path.read_text())
    raw["mode"] = "browser"
    path.write_text(json.dumps(raw))

    def forbidden(**kwargs):
        pytest.fail("unsupported browser wait must not create a driver")

    monkeypatch.setattr(cd.CuaDriver, "create", forbidden)
    code, _, err = fw("look", "--until", "Ready")
    assert code == 2 and "native sessions only" in err


def _add_native_enter_field(world):
    world.base["elements"].append({
        "element_index": 910, "element_token": "initial:910", "role": "AXTextField",
        "label": "Address and search bar", "value": "chrome://newtab", "enabled": True,
        "actions": [], "frame": {"x": 10, "y": 20, "w": 300, "h": 20},
    })


@pytest.mark.parametrize("tail", ["https://suno.com/create", "", "{UNRESOLVED_SECRET}"])
def test_native_enter_rejects_any_text_before_driver_binding(world, fw, monkeypatch, tail):
    _add_native_enter_field(world)
    assert fw("start", "Navigate own draft", "--app", "Calculator")[0] == 0
    previous = (fw.session / "session.jsonl").read_bytes()
    bindings = []
    original_create = world.create

    def counted_create(**kwargs):
        bindings.append(True)
        return original_create(**kwargs)

    monkeypatch.setattr(cd.CuaDriver, "create", counted_create)
    code, out, err = fw(
        "do", "enter", "Address and search bar", tail, "--no-judge",
        "--authorize", "enter:confirm the default button",
    )
    assert code == 2
    assert "native enter sends Return only and does not accept text" in err
    assert "do type TARGET TEXT" in err and "reobserve and verify the field" in err
    assert "do enter TARGET" in err
    assert bindings == [] and world.tool_calls == [] and world.presses == []
    assert "text=" not in out and "dispatched" not in out
    assert (fw.session / "session.jsonl").read_bytes() == previous


def test_native_enter_without_text_still_sends_one_return(world, fw):
    _add_native_enter_field(world)
    assert fw("start", "Navigate own draft", "--app", "Calculator")[0] == 0
    code, out, err = fw(
        "do", "enter", "Address and search bar", "--no-judge",
        "--authorize", "enter:confirm the default button",
    )
    assert code == 0, err
    assert "dispatched enter(Address and search bar)" in out
    assert len(world.tool_calls) == 1
    name, arguments = world.tool_calls[0]
    assert name == "press_key" and arguments["key"] == "return"
    assert "text" not in arguments


#: A persistent page identity (origin/main browser_target); mutating commands refuse browser sessions without one.
_BROWSER_PIN = {"pid": 77, "incarnation": 1.0, "target": "page-1"}


def test_native_enter_arity_guard_does_not_change_browser_route(world, fw, monkeypatch):
    from jevdual import session

    assert fw("start", "Browser operation scope", "--app", "Calculator")[0] == 0
    path = fw.session / "session.json"
    raw = json.loads(path.read_text())
    raw["mode"] = "browser"
    raw["browser_target"] = _BROWSER_PIN  # a current browser session, not a legacy one
    path.write_text(json.dumps(raw))

    async def browser_bind(state):
        raise RuntimeError("browser route reached unchanged")

    monkeypatch.setattr(session, "bind", browser_bind)
    code, _, err = fw("do", "enter", "Field", "retained text")
    assert code == 7 and "browser route reached unchanged" in err
    assert "native enter sends Return only" not in err


def _native_styles_field(world, monkeypatch, *, actual_after=None, initial=""):
    row = {
        "element_index": 910, "element_token": "initial:910", "role": "AXTextArea",
        "label": "Styles", "value": initial, "enabled": True, "actions": [],
        "frame": {"x": 10, "y": 20, "w": 300, "h": 100},
    }
    world.base["elements"].append(row)
    original = world.call_tool

    async def write(name, args_json):
        arguments = json.loads(args_json)
        if name == "set_value":
            row["value"] = arguments["value"] if actual_after is None else actual_after
        return await original(name, args_json)

    monkeypatch.setattr(world, "call_tool", write)
    return row


def _native_song_links(world, monkeypatch, urls=("https://example.test/song/a", "https://example.test/song/b")):
    from jevdual import ax

    rows, resources, clicked = [], {}, []
    for position, url in enumerate(urls):
        y = 20 + position * 30
        row = {"element_index": 920 + position, "element_token": f"initial:{920 + position}",
               "role": "AXLink", "label": "Generated song", "enabled": True,
               "actions": ["AXPress"], "in_web_content": True,
               "frame": {"x": 10, "y": y, "w": 300, "h": 20}}
        rows.append(row)
        resources[y] = url
        world.base["elements"].append(row)

    def resolve(pid, window_id, role, frame):
        assert (pid, window_id, role) == (77, 40335, "AXLink")
        hits = [row for row in rows if row["frame"]["y"] == frame.y]
        assert len(hits) == 1
        return hits[0]

    monkeypatch.setattr(ax, "resolve", resolve)
    monkeypatch.setattr(ax, "link_url", lambda element, **kwargs: resources[element["frame"]["y"]], raising=False)
    monkeypatch.setattr(ax, "semantic_section", lambda element: None)
    original = world.click

    async def click(inp):
        index = int(inp.position.element_token.split(":")[-1])
        row, = [row for row in rows if row["element_index"] == index]
        clicked.append(resources[row["frame"]["y"]])
        return await original(inp)

    monkeypatch.setattr(world, "click", click)
    return rows, resources, clicked


@pytest.mark.parametrize("selected", [920, 921])
def test_native_same_title_links_use_complete_qualified_resource_identity(world, fw, monkeypatch, selected):
    _, _, clicked = _native_song_links(world, monkeypatch)
    assert fw("start", "Open owned generated song", "--app", "Calculator")[0] == 0
    saved = [row for row in _state(fw)["last_candidates"] if row["label"] == "Generated song"]
    assert [row["id"] for row in saved] == [920, 921]
    assert all(row["href_qualified"] is True for row in saved)
    code, out, err = fw("do", "click", str(selected), "--no-judge")
    assert code == 0 and clicked == [f"https://example.test/song/{'a' if selected == 920 else 'b'}"], (out, err)


@pytest.mark.parametrize("variant", ["unreadable_peer", "same_url", "hidden_unreadable_peer"])
def test_native_link_resource_ambiguity_survives_pruning(world, fw, monkeypatch, variant):
    urls = {"unreadable_peer": ("https://example.test/song/a", None),
            "same_url": ("https://example.test/song/a",) * 2,
            "hidden_unreadable_peer": ("https://example.test/song/a", "https://example.test/song/b", None)}[variant]
    _, _, clicked = _native_song_links(world, monkeypatch, urls)
    assert fw("start", "Open owned generated song", "--app", "Calculator")[0] == 0
    code, out, err = fw("do", "click", "920", "--no-judge")
    assert code == 4 and "target_ambiguous" in out + err, (out, err)
    assert clicked == []


@pytest.mark.parametrize("change", ["url", "qualification_lost", "reordered_ids"])
def test_native_link_resource_changes_since_numeric_selection_refuse(world, fw, monkeypatch, change):
    rows, resources, clicked = _native_song_links(world, monkeypatch)
    assert fw("start", "Open owned generated song", "--app", "Calculator")[0] == 0
    if change == "reordered_ids":
        rows[0]["element_index"], rows[1]["element_index"] = 921, 920
    else:
        resources[20] = "https://example.test/song/replaced" if change == "url" else None
    code, out, err = fw("do", "click", "920", "--no-judge")
    assert code == 4 and ("target_changed" in out + err or "target_ambiguous" in out + err), (out, err)
    assert clicked == []


@pytest.mark.parametrize("change", ["url", "unreadable_peer", "same_url", "reordered_ids"])
def test_native_link_resource_changes_during_final_revalidation_send_nothing(world, fw, monkeypatch, change):
    from jevdual.native import NativeBridge

    rows, resources, clicked = _native_song_links(world, monkeypatch)
    assert fw("start", "Open owned generated song", "--app", "Calculator")[0] == 0
    observes = [0]
    observe = NativeBridge.observe

    async def change_after_preflight(bridge, **kwargs):
        result = await observe(bridge, **kwargs)
        observes[0] += 1
        if observes[0] == 1:
            if change == "reordered_ids":
                rows[0]["element_index"], rows[1]["element_index"] = 921, 920
            elif change == "unreadable_peer":
                resources[50] = None
            elif change == "same_url":
                resources[50] = resources[20]
            else:
                resources[20] = "https://example.test/song/replaced"
        return result

    monkeypatch.setattr(NativeBridge, "observe", change_after_preflight)
    code, out, err = fw("do", "click", "920", "--no-judge")
    assert clicked == [] and any(word in out + err for word in ("refused", "target_changed", "target_ambiguous")), (code, out, err)


def test_native_link_resource_read_budget_keeps_unread_peers_ambiguous(world, fw, monkeypatch):
    urls = tuple(f"https://example.test/song/{index}" for index in range(65))
    _, _, clicked = _native_song_links(world, monkeypatch, urls)
    assert fw("start", "Open owned generated song", "--app", "Calculator")[0] == 0
    code, out, err = fw("do", "click", "920", "--no-judge")
    assert code == 4 and "target_ambiguous" in out + err, (out, err)
    assert clicked == []


def test_native_same_title_links_still_require_unique_label_or_numeric_selection(world, fw, monkeypatch):
    _, _, clicked = _native_song_links(world, monkeypatch)
    assert fw("start", "Open owned generated song", "--app", "Calculator")[0] == 0
    code, out, err = fw("do", "click", "Generated song", "--no-judge")
    assert code == 4 and "matches 2 elements" in out + err, (out, err)
    assert clicked == []


def _native_identified_controls(world, monkeypatch, identities=None):
    from jevdual import ax

    identities = identities if identities is not None else [
        {"dom_id": "hero-options", "document_url": "https://example.test/song/a", "web_area": "document"},
        {"dom_id": "footer-options", "document_url": "https://example.test/song/a", "web_area": "document"},
    ]
    rows, backing, clicked = [], {}, []
    for position, identity in enumerate(identities):
        y = 400 + 30 * position
        row = {"element_index": 940 + position, "element_token": f"initial:{940 + position}",
               "role": "AXPopUpButton", "label": "More options for Song", "enabled": True,
               "actions": ["AXPress"], "in_web_content": True,
               "frame": {"x": 450, "y": y, "w": 40, "h": 20}}
        rows.append(row); backing[y] = identity; world.base["elements"].append(row)

    def resolve(pid, window_id, role, frame):
        assert (pid, window_id, role) == (77, 40335, "AXPopUpButton")
        row, = [row for row in rows if row["frame"]["y"] == frame.y]
        return row

    monkeypatch.setattr(ax, "resolve", resolve)
    monkeypatch.setattr(ax, "semantic_section", lambda element: None)
    monkeypatch.setattr(ax, "control_identity", lambda element, **kwargs: backing[element["frame"]["y"]], raising=False)
    monkeypatch.setattr(ax, "frame_of", lambda element: ax.Frame(*(element["frame"][key] for key in ("x", "y", "w", "h"))))
    monkeypatch.setattr(ax, "same_element", lambda left, right: left == right, raising=False)
    click = world.click

    async def act(inp):
        index = int(inp.position.element_token.split(":")[-1])
        row, = [row for row in rows if row["element_index"] == index]
        clicked.append(backing[row["frame"]["y"]])
        return await click(inp)

    monkeypatch.setattr(world, "click", act)
    return rows, backing, clicked


@pytest.mark.parametrize("selected", [940, 941])
def test_native_scoped_dom_controls_remain_distinct_and_persist(world, fw, monkeypatch, selected):
    _, _, clicked = _native_identified_controls(world, monkeypatch)
    assert fw("start", "Open owned song menu", "--app", "Calculator")[0] == 0
    saved = [row for row in _state(fw)["last_candidates"] if row["label"] == "More options for Song"]
    assert [row["id"] for row in saved] == [940, 941]
    assert all(row["native_control_qualified"] is True for row in saved)
    assert saved[0]["native_dom_id"] == "hero-options"
    assert saved[0]["native_document_url"] == "https://example.test/song/a"
    code, out, err = fw("do", "click", str(selected), "--no-judge")
    assert code == 0 and len(clicked) == 1, (out, err)
    assert clicked[0]["dom_id"] == ("hero-options" if selected == 940 else "footer-options")


@pytest.mark.parametrize("failure", ["unreadable", "duplicate_id", "different_document", "different_webarea", "hidden_unreadable"])
def test_native_scoped_dom_controls_require_all_observed_peers(world, fw, monkeypatch, failure):
    first = {"dom_id": "hero", "document_url": "https://example.test/song/a", "web_area": "document"}
    second = {**first, "dom_id": "footer"}
    identities = [first, second]
    if failure == "unreadable": identities[1] = None
    if failure == "duplicate_id": second["dom_id"] = first["dom_id"]
    if failure == "different_document": second["document_url"] = "https://example.test/song/b"
    if failure == "different_webarea": second["web_area"] = "nested_document"
    if failure == "hidden_unreadable": identities.append(None)
    _, _, clicked = _native_identified_controls(world, monkeypatch, identities)
    assert fw("start", "Open owned song menu", "--app", "Calculator")[0] == 0
    code, out, err = fw("do", "click", "940", "--no-judge")
    assert code == 4 and "target_ambiguous" in out + err, (out, err)
    assert clicked == []


@pytest.mark.parametrize("during", [False, True])
@pytest.mark.parametrize("change", ["dom_id", "document_url", "reorder", "unreadable_peer", "duplicate_id"])
def test_native_scoped_dom_controls_refuse_identity_drift(world, fw, monkeypatch, during, change):
    from jevdual.native import NativeBridge

    rows, backing, clicked = _native_identified_controls(world, monkeypatch)
    assert fw("start", "Open owned song menu", "--app", "Calculator")[0] == 0

    def mutate():
        if change == "reorder": rows[0]["element_index"], rows[1]["element_index"] = 941, 940
        elif change == "unreadable_peer": backing[430] = None
        elif change == "duplicate_id": backing[430]["dom_id"] = backing[400]["dom_id"]
        elif change == "document_url":
            for identity in backing.values(): identity["document_url"] = "https://example.test/song/changed"
        else: backing[400]["dom_id"] = "replacement"

    if during:
        original = NativeBridge.observe
        reads = [0]

        async def after_preflight(bridge, **kwargs):
            result = await original(bridge, **kwargs)
            reads[0] += 1
            if reads[0] == 1: mutate()
            return result

        monkeypatch.setattr(NativeBridge, "observe", after_preflight)
    else: mutate()
    code, out, err = fw("do", "click", "940", "--no-judge")
    assert clicked == [] and any(marker in out + err for marker in ("target_changed", "target_ambiguous")), (code, out, err)


def test_native_scoped_dom_control_grants_bind_document_and_identifier(world, fw, monkeypatch):
    from dataclasses import replace

    from jevdual import grants
    from jevdual.session import SessionState, _element_ref

    _native_identified_controls(world, monkeypatch)
    assert fw("start", "Open owned song menu", "--app", "Calculator")[0] == 0
    menu = SessionState.load(fw.session).last_menu()
    first, second = (menu.candidate(index) for index in (940, 941))
    assert first is not None and second is not None
    reference = json.loads(_element_ref(SimpleNamespace(), first))
    assert reference["native_dom_id"] == "hero-options"
    assert reference["native_document_url"] == "https://example.test/song/a"
    assert _element_ref(SimpleNamespace(), first) != _element_ref(SimpleNamespace(), second)
    proposal = grants.Proposal("click", "app://fixture", first.role, first.label, None, None,
                               element_ref=_element_ref(SimpleNamespace(), first))
    grant = grants.issue(proposal)
    assert grants.why_not(grant, proposal) is None
    assert grants.why_not(grant, replace(proposal, element_ref=_element_ref(SimpleNamespace(), second)))
    assert grants.why_not(grants.issue(replace(proposal, element_ref="1 of 2")), proposal)
    changed = replace(first, native_document_url="https://example.test/song/replaced")
    assert grants.why_not(grant, replace(proposal, element_ref=_element_ref(SimpleNamespace(), changed)))


def test_native_scoped_dom_control_read_budget_retains_hidden_peer_ambiguity(world, fw, monkeypatch):
    identities = [{"dom_id": f"control-{index}", "document_url": "https://example.test/song/a", "web_area": "document"}
                  for index in range(65)]
    _, _, clicked = _native_identified_controls(world, monkeypatch, identities)
    assert fw("start", "Open owned song menu", "--app", "Calculator")[0] == 0
    code, out, err = fw("do", "click", "940", "--no-judge")
    assert code == 4 and "target_ambiguous" in out + err, (out, err)
    assert clicked == []


@pytest.mark.parametrize("false_equality", [False, True])
def test_native_type_bounded_preview_is_not_full_readback(world, fw, monkeypatch, false_equality):
    intended = "a" * 479 + "…" if false_equality else "a" * 600
    actual = "a" * 479 + "different unseen suffix" if false_equality else intended
    row = _native_styles_field(world, monkeypatch, actual_after=actual)
    assert fw("start", "Fill own song styles", "--app", "Calculator")[0] == 0
    code, out, err = fw("do", "type", "Styles", intended, "--no-judge")
    assert code == 0, err
    assert row["value"] == actual
    assert (row["value"] != intended) is false_equality
    receipt = _state(fw)["memory"][-1]
    assert "unverifiable" in receipt
    assert "value preview is truncated" in out
    assert "not the text typed" not in out
    saved = next(c for c in _state(fw)["last_candidates"] if c["label"] == "Styles")
    assert saved["value_truncated"] is True
    assert len(saved["value"]) == 480


def test_native_literal_ellipsis_is_not_projection_truncation(world, fw, monkeypatch):
    payload = "a" * 479 + "…"
    row = _native_styles_field(world, monkeypatch)
    assert fw("start", "Fill own song styles", "--app", "Calculator")[0] == 0
    code, _, err = fw("do", "type", "Styles", payload, "--no-judge")
    assert code == 0 and row["value"] == payload, err
    assert "confirmed" in _state(fw)["memory"][-1]
    saved = next(c for c in _state(fw)["last_candidates"] if c["label"] == "Styles")
    assert saved["value_truncated"] is False


@pytest.mark.parametrize(("actual", "effect"), [("Verse\nWords\nChorus\nWords", "unverifiable"),
                                               ("Verse\nWordx\nChorus\nWords", "partial")])
def test_native_multiline_lf_serialization_needs_independent_readback(world, fw, monkeypatch, actual, effect):
    intended = "Verse\n\nWords\n\nChorus\n\nWords"
    row = _native_styles_field(world, monkeypatch, actual_after=actual)
    assert fw("start", "Fill own lyrics", "--app", "Calculator")[0] == 0
    code, out, err = fw("do", "type", "Styles", intended, "--no-judge")
    assert code == 0 and row["value"] == actual, (out, err)
    records = [json.loads(line) for line in (fw.session / "session.jsonl").read_text().splitlines()]
    receipt = next(record for record in records if record["kind"] == "receipt")
    assert receipt["effect"] == effect
    if effect == "unverifiable":
        assert "independent readback" in receipt["evidence"] and "do not retype" in receipt["evidence"]
    assert len([args for name, args in world.tool_calls if name == "set_value"]) == 1


def test_native_menu_no_visible_change_cannot_disprove_clipboard_effect(world, fw, monkeypatch):
    from jevdual import ax

    _foreground_styles_fixture(world, monkeypatch)
    clipboard_generation = [10]
    monkeypatch.setattr(ax, "menu_paths", lambda pid: ["Edit > Copy"])

    def copy(pid, path):
        assert pid == 77 and path == ["Edit", "Copy"]
        clipboard_generation[0] += 1

    monkeypatch.setattr(ax, "press_menu", copy)
    assert fw("start", "Copy own lyrics", "--app", "Calculator", "--mode", "foreground_permitted")[0] == 0
    code, out, err = fw("do", "menu", "Edit > Copy", "--no-judge")
    assert code == 0 and clipboard_generation[0] == 11, (out, err)
    records = [json.loads(line) for line in (fw.session / "session.jsonl").read_text().splitlines()]
    receipt = next(record for record in records if record["kind"] == "receipt")
    assert receipt["effect"] == "unverifiable"
    assert "clipboard" in receipt["evidence"] and "no visible change" in receipt["evidence"]


@pytest.mark.parametrize("variant", ["modal", "parent", "wrong_pid", "unrelated", "not_key", "overbound"])
def test_public_save_modal_session_keeps_exact_window_hotkey_binding(world, fw, monkeypatch, variant):
    from jevdual import posture

    from tests.test_ax_semantics import _install_modal_ax_tree
    from tests.test_posture import Activity

    app, parent, sheet, mutations = _install_modal_ax_tree(monkeypatch)
    world.base["elements"] = [{"element_index": 0, "role": "AXSheet", "label": "save", "enabled": True}]
    world.base["app_name"] = "Calculator"
    world.base["pid"] = 77
    target_window = 40335 if variant == "parent" else 60066
    world.base["window_id"] = target_window
    world.window_id = target_window
    if variant == "wrong_pid": sheet["_pid"] = 88
    if variant == "unrelated":
        other = {"AXRole": "AXWindow", "_pid": 77, "_wid": 999}
        sheet["AXParent"] = other; sheet["AXWindow"] = other
    if variant == "not_key": app["AXFocusedWindow"] = parent
    if variant == "overbound":
        node = sheet
        for _ in range(40): node = {"AXRole": "AXGroup", "_pid": 77, "AXChildren": [node]}
        parent["AXChildren"] = [node]
        app["AXFocusedWindow"] = parent
    monkeypatch.setattr(posture, "MacActivity", lambda: Activity(idle=60, fronts=(77,)))

    async def windows(inp):
        return SimpleNamespace(windows=[SimpleNamespace(window_id=target_window, title="Save",
                                                       bounds=SimpleNamespace(width=880, height=448))])

    monkeypatch.setattr(world, "list_windows", windows)

    async def call(name, encoded):
        args = json.loads(encoded)
        world.tool_calls.append((name, args))
        if name == "bring_to_front":
            assert args["window_id"] == target_window
            refused = variant == "parent"
            return SimpleNamespace(is_error=refused, action=None,
                error_code="bring_to_front_exact_window_unverified" if refused else "bring_to_front_exact_window_verified",
                structured_json=json.dumps({"code": "bring_to_front_exact_window_unverified" if refused else "bring_to_front_exact_window_verified",
                    "status": "partial" if refused else "activated", "request_accepted": True,
                    "pid": 77, "window_id": target_window, "exact_window_effect": {"verified": not refused},
                    "observed": {"frontmost_pid": 77, "focused_window_id": 60066}}), text="exact foreground intent")
        assert name == "hotkey" and args["window_id"] == 60066
        return SimpleNamespace(is_error=False, action=None, error_code=None, structured_json=None, text="folder chord posted")

    monkeypatch.setattr(world, "call_tool", call)
    code, out, err = fw("start", "Navigate own Save sheet to project exports", "--app", "Calculator", "--pid", "77",
                        "--window", "Save", "--mode", "foreground_permitted")
    assert code == 0 and _state(fw)["window_id"] == target_window, (out, err)
    code, out, err = fw("do", "hotkey", "cmd", "shift", "g", "--no-judge", "--authorize", "hotkey")
    assert code == 0, (out, err)
    keys = [args for name, args in world.tool_calls if name == "hotkey"]
    assert len(keys) == (1 if variant == "modal" else 0), (out, err)
    assert mutations == []  # the SDK already proved the requested modal key; no AXMain/AXRaise needed


@pytest.mark.parametrize("variant", ["untitled", "stale", "wrong_pid", "duplicate", "observation_drift"])
def test_start_exact_window_id_binds_only_observed_owned_window(world, fw, monkeypatch, variant):
    calls = []
    world.base.update(pid=88 if variant == "observation_drift" else 77, window_id=60066,
                      window_title=None, app_name="Calculator")
    world.base["elements"] = [{"element_index": 0, "role": "AXSheet", "label": "GoToWindow"}]

    async def windows(inp):
        calls.append(inp.pid)
        if inp.pid != 77:
            return SimpleNamespace(windows=[])
        rows = [SimpleNamespace(window_id=40335, title="Main document", bounds=SimpleNamespace(width=1200, height=900)),
                SimpleNamespace(window_id=60066, title=None, bounds=SimpleNamespace(width=460, height=343))]
        if variant == "duplicate": rows.append(rows[1])
        return SimpleNamespace(windows=rows)

    monkeypatch.setattr(world, "list_windows", windows)
    code, out, err = fw("start", "Navigate own untitled folder panel", "--app", "Calculator",
                        "--pid", "88" if variant == "wrong_pid" else "77", "--window-id",
                        "60067" if variant == "stale" else "60066")
    assert calls == [88 if variant == "wrong_pid" else 77]
    if variant == "untitled":
        assert code == 0 and _state(fw)["window_id"] == 60066, (out, err)
        assert _state(fw)["pid"] == 77
    else:
        assert code == 2 and "not starting" in err, (out, err)
        assert not (fw.session / "session.json").exists()
    assert world.tool_calls == [] and world.presses == []


@pytest.mark.parametrize("variant", ["missing_pid", "zero", "negative", "too_large", "noninteger", "title", "empty_title", "browser", "url"])
def test_start_invalid_exact_window_selector_refuses_before_binding_and_reset(world, fw, monkeypatch, variant):
    assert fw("start", "Keep existing observed session", "--app", "Calculator")[0] == 0
    before = {name: (fw.session / name).read_bytes() for name in ("session.json", "session.jsonl")}

    def forbidden(**kwargs):
        pytest.fail("invalid exact window selector must refuse before binding")

    monkeypatch.setattr(cd.CuaDriver, "create", forbidden)
    value = {"zero": "0", "negative": "-1", "too_large": "4294967296", "noninteger": "not-an-id"}.get(variant, "60066")
    args = ["start", "Replace session only after valid exact binding", "--app", "Calculator", "--window-id", value]
    if variant != "missing_pid": args.extend(["--pid", "77"])
    if variant in ("title", "empty_title"): args.extend(["--window", "" if variant == "empty_title" else "Save"])
    if variant == "browser": args.append("--browser")
    if variant == "url": args.extend(["--url", "https://example.test/"])
    assert fw(*args)[0] == 2
    assert all((fw.session / name).read_bytes() == old for name, old in before.items())


def test_lf_representation_receipt_keeps_selected_range_full_value_strict(world, fw, monkeypatch):
    _foreground_selection_fixture(world, monkeypatch, actual_after="A\nB\n")
    assert fw("start", "Edit own selected lyrics", "--app", "Calculator", "--mode", "foreground_permitted")[0] == 0
    code, out, err = fw("do", "type", "Styles", "A\n\nB", "--web-text-delivery", "foreground",
                        "--web-text-range", "0:0", "--authorize", "replace")
    assert code == 0, (out, err)
    records = [json.loads(line) for line in (fw.session / "session.jsonl").read_text().splitlines()]
    receipt = next(record for record in records if record["kind"] == "receipt")
    assert receipt["effect"] == "partial" and "internal LF" not in receipt["evidence"]


@pytest.mark.parametrize("legacy", [False, True])
def test_native_append_receipt_does_not_compare_a_truncated_persisted_baseline(
    world, fw, monkeypatch, legacy
):
    from jevdual.session import SessionState

    row = _native_styles_field(world, monkeypatch, initial="a" * 600)
    assert fw("start", "Append own song note", "--app", "Calculator")[0] == 0
    state = SessionState.load(fw.session)
    state.pending = {
        "line": "append(Styles)", "op": "append", "mode": "native", "target_id": 910,
        "target_label": "Styles", "intended": "new ending", "dispatched": True,
        "driver_effect": "unverifiable", "secret": False,
    }
    if legacy:
        for saved in state.last_candidates:
            saved.pop("value_truncated", None)
    state.save()
    # The action's eventual fresh state is short: only the old baseline is bounded.
    row["value"] = "new ending"
    code, out, err = fw("look")
    assert code == 0, err
    assert "unverifiable" in _state(fw)["memory"][-1]
    assert "earlier value preview is truncated" in out
    assert world.tool_calls == []


def _foreground_styles_fixture(
    world, monkeypatch, *, idle=60, initial="", selection_change=False, focus_change=False, outcome=None
):
    from jevdual import ax, native, posture

    from tests.test_posture import Activity

    row = _native_styles_field(world, monkeypatch, initial=initial)
    row["in_web_content"] = True
    selection = [(0, 0)]
    monkeypatch.setattr(native, "_foreground_web_text_version", lambda: native.BACKGROUND_WEB_TEXT_CUA_VERSION,
                        raising=False)
    monkeypatch.setattr(posture, "MacActivity", lambda: Activity(idle=idle, fronts=(77,)))
    monkeypatch.setattr(ax, "raise_window", lambda *a: None)
    monkeypatch.setattr(ax, "focused_window_id", lambda pid: 40335)
    monkeypatch.setattr(ax, "resolve", lambda *a: "styles")
    monkeypatch.setattr(ax, "value", lambda el: row["value"])
    # the web text reader reads both; a real AX read fails off macOS, which drops the exact value
    monkeypatch.setattr(ax, "placeholder", lambda el: None)
    monkeypatch.setattr(ax, "selected_range", lambda el: selection[0], raising=False)

    async def call(name, encoded):
        args = json.loads(encoded)
        world.tool_calls.append((name, args))
        if name == "bring_to_front" and focus_change:
            row["label"] = "Replaced field"
        if name == "press_key":
            assert args["delivery_mode"] == "foreground" and args["modifiers"] == ["cmd"]
            selection[0] = (0, len(row["value"].encode("utf-16-le")) // 2)
            if selection_change:
                row["label"] = "Replaced field"
        if name == "type_text":
            assert args["delivery_mode"] == "foreground"
            assert args["window_id"] == 40335 and args["element_token"].endswith(":910")
            if isinstance(outcome, Exception):
                raise outcome
            if outcome is not None:
                return outcome
            row["value"] = args["text"]
        return SimpleNamespace(
            action=cd.ActionResult(
                effect=cd.ActionEffect.UNVERIFIABLE, route=cd.ActionRoute.SYNTHETIC_EVENTS,
                delivery=cd.ActionDelivery(mode=cd.ActionDeliveryMode.FOREGROUND, delivered_count=None),
                evidence=[], escalation=None, summary="foreground event post attempted", error=None,
                hint=None, next_call=None, fast_path=None,
            ), text="", is_error=False, error_code=None,
            structured_json=json.dumps({"path": "key_events_fg", "effect": "unverifiable"}),
        )

    monkeypatch.setattr(world, "call_tool", call)
    return row


def _foreground_popup_fixture(world, monkeypatch, *, idle=60, outcome=None, changed=False):
    row = _foreground_styles_fixture(world, monkeypatch, idle=idle, focus_change=changed)
    row.update(role="AXPopUpButton", label="More actions")
    attempts = []

    async def click(inp):
        attempts.append(inp)
        if inp.delivery_mode.name == "BACKGROUND":
            raise RuntimeError("Not opened: select_menu_would_raise_window; nothing was sent")
        if isinstance(outcome, Exception):
            raise outcome
        if outcome is not None:
            return outcome
        world.presses.append("More actions")
        return cd.ActionResult(
            effect=cd.ActionEffect.UNVERIFIABLE, route=cd.ActionRoute.ACCESSIBILITY,
            delivery=cd.ActionDelivery(mode=cd.ActionDeliveryMode.FOREGROUND, delivered_count=1),
            evidence=[], escalation=None, summary="menu press acknowledged", error=None,
            hint=None, next_call=None, fast_path=None,
        )

    monkeypatch.setattr(world, "click", click)
    return row, attempts


def test_explicit_foreground_native_click_uses_fresh_token_and_sdk_delivery(world, fw, monkeypatch):
    _, attempts = _foreground_popup_fixture(world, monkeypatch)
    assert fw("start", "Open owned song menu", "--app", "Calculator", "--mode", "foreground_permitted")[0] == 0
    code, out, err = fw("do", "click", "More actions", "--click-delivery", "foreground", "--authorize", "More actions")
    assert code == 0 and world.presses == ["More actions"], (out, err)
    click, = attempts
    assert click.delivery_mode.name == "FOREGROUND"
    assert click.position.element_token == f"s{world.n - 1:08x}:910"
    assert click.target.pid == 77 and click.target.window_id == 40335
    records = [json.loads(line) for line in (fw.session / "session.jsonl").read_text().splitlines()]
    receipt = next(record for record in records if record["kind"] == "receipt")
    assert receipt["action"]["click_delivery"] == "foreground"
    assert receipt["action"]["native_delivery"]["driver_delivery"] == "foreground"


def test_native_dropdown_background_refusal_has_no_automatic_foreground_retry(world, fw, monkeypatch):
    _, attempts = _foreground_popup_fixture(world, monkeypatch)
    assert fw("start", "Open owned song menu", "--app", "Calculator", "--mode", "foreground_permitted")[0] == 0
    code, out, err = fw("do", "click", "More actions", "--authorize", "More actions")
    assert code == 0 and "unverifiable" in out + err, (out, err)
    assert len(attempts) == 1 and attempts[0].delivery_mode.name == "BACKGROUND"
    assert not world.presses and world.tool_calls == []


@pytest.mark.parametrize("failure", ["human_active", "target_changed", "window_changed", "uncertain"])
def test_explicit_foreground_native_click_refuses_drift_and_never_retries(world, fw, monkeypatch, failure):
    from jevdual import ax

    _, attempts = _foreground_popup_fixture(world, monkeypatch, idle=0 if failure == "human_active" else 60,
                                           changed=failure == "target_changed",
                                           outcome=RuntimeError("click reply lost") if failure == "uncertain" else None)
    if failure == "window_changed":
        monkeypatch.setattr(ax, "focused_window_id", lambda pid: 999)
        monkeypatch.setattr(ax, "title_bar_point", lambda *args: None)
    assert fw("start", "Open owned song menu", "--app", "Calculator", "--mode", "foreground_permitted")[0] == 0
    code, out, err = fw("do", "click", "More actions", "--click-delivery", "foreground", "--authorize", "More actions")
    assert code == 0, (out, err)
    assert len(attempts) == (1 if failure == "uncertain" else 0)
    assert ("unverifiable" in out + err if failure == "uncertain"
            else any(word in out + err for word in ("refused", "not sent")))


@pytest.mark.parametrize("variant", ["background_only", "browser", "type", "no_judge", "web_text", "route", "file_selector", "nonmac"])
def test_explicit_foreground_native_click_unsupported_refuses_before_binding(world, fw, monkeypatch, variant):
    _foreground_popup_fixture(world, monkeypatch)
    assert fw("start", "Open owned song menu", "--app", "Calculator", "--mode",
              "background_only" if variant == "background_only" else "foreground_permitted")[0] == 0
    if variant == "browser":
        path = fw.session / "session.json"
        state = json.loads(path.read_text()); state["mode"] = "browser"; state["browser_target"] = _BROWSER_PIN
        path.write_text(json.dumps(state))
    if variant == "nonmac":
        from jevdual import native
        monkeypatch.setattr(native, "sys", SimpleNamespace(platform="linux"))

    def forbidden(**kwargs):
        pytest.fail("unsupported foreground click must refuse before binding")

    monkeypatch.setattr(cd.CuaDriver, "create", forbidden)
    args = ["do", "type" if variant == "type" else "click",
            "file:/owned/song" if variant == "file_selector" else "More actions"]
    if variant == "type":
        args.append("signal")
    args.extend(["--click-delivery", "foreground"])
    if variant == "no_judge":
        args.append("--no-judge")
    if variant == "web_text":
        args.extend(["--web-text-delivery", "foreground"])
    if variant == "route":
        args.extend(["--route", "dom"])
    code, _, err = fw(*args)
    assert code == 2 and "foreground click" in err


def test_explicit_foreground_native_click_does_not_retry_sdk_refusal(world, fw, monkeypatch):
    refusal = cd.ActionResult(
        effect=cd.ActionEffect.REFUSED, route=cd.ActionRoute.ACCESSIBILITY,
        delivery=cd.ActionDelivery(mode=cd.ActionDeliveryMode.FOREGROUND, delivered_count=0),
        evidence=[], escalation=None, summary="fresh target refused", error=None,
        hint=None, next_call=None, fast_path=None,
    )
    _, attempts = _foreground_popup_fixture(world, monkeypatch, outcome=refusal)
    assert fw("start", "Open owned song menu", "--app", "Calculator", "--mode", "foreground_permitted")[0] == 0
    code, out, err = fw("do", "click", "More actions", "--click-delivery", "foreground", "--authorize", "More actions")
    assert code == 0 and len(attempts) == 1 and world.presses == [], (out, err)
    records = [json.loads(line) for line in (fw.session / "session.jsonl").read_text().splitlines()]
    receipt = next(record for record in records if record["kind"] == "receipt")
    assert receipt["dispatched"] is False


def test_explicit_foreground_native_click_retains_hidden_peer_ambiguity_after_activation(world, fw, monkeypatch):
    row, attempts = _foreground_popup_fixture(world, monkeypatch)
    original = world.call_tool

    async def add_peer(name, encoded):
        result = await original(name, encoded)
        if name == "bring_to_front":
            world.base["elements"].append({**row, "element_index": 911, "element_token": "initial:911"})
        return result

    monkeypatch.setattr(world, "call_tool", add_peer)
    assert fw("start", "Open owned song menu", "--app", "Calculator", "--mode", "foreground_permitted")[0] == 0
    code, out, err = fw("do", "click", "More actions", "--click-delivery", "foreground", "--authorize", "More actions")
    assert code == 0 and "target_ambiguous" in out + err, (out, err)
    assert not attempts


@pytest.mark.parametrize("initial", ["", "prior text"])
def test_explicit_foreground_web_type_preserves_target_and_readback(world, fw, monkeypatch, initial):
    row = _foreground_styles_fixture(world, monkeypatch, initial=initial)
    assert fw("start", "Edit owned styles", "--app", "Calculator", "--mode", "foreground_permitted")[0] == 0
    code, out, err = fw("do", "type", "Styles", "signal", "--web-text-delivery", "foreground", "--authorize", "replace")
    assert code == 0 and row["value"] == "signal", (out, err)
    assert len([v for k, v in world.tool_calls if k == "type_text"]) == 1
    assert "confirmed" in _state(fw)["memory"][-1]
    assert all(v.get("delivery_mode") == "foreground" for k, v in world.tool_calls if k in ("type_text", "press_key"))
    records = [json.loads(line) for line in (fw.session / "session.jsonl").read_text().splitlines()]
    receipt = next(record for record in records if record["kind"] == "receipt")
    assert receipt["action"]["web_text_delivery"] == "foreground"
    assert receipt["action"]["native_delivery"]["driver_delivery"] == "foreground"


@pytest.mark.parametrize("idle", [0, 2.9])
def test_explicit_foreground_web_type_yields_to_human_input(world, fw, monkeypatch, idle):
    _foreground_styles_fixture(world, monkeypatch, idle=idle)
    assert fw("start", "Edit owned styles", "--app", "Calculator", "--mode", "foreground_permitted")[0] == 0
    _, out, err = fw("do", "type", "Styles", "signal", "--web-text-delivery", "foreground")
    assert "human_active" in out + err
    assert world.tool_calls == []


@pytest.mark.parametrize("failure", ["focus_changed", "selection_changed", "uncertain"])
def test_explicit_foreground_web_type_never_retries_after_selection_or_delivery(
    world, fw, monkeypatch, failure
):
    _foreground_styles_fixture(world, monkeypatch, initial="prior text",
                               selection_change=failure == "selection_changed",
                               focus_change=failure == "focus_changed",
                               outcome=RuntimeError("post reply lost") if failure == "uncertain" else None)
    assert fw("start", "Edit owned styles", "--app", "Calculator", "--mode", "foreground_permitted")[0] == 0
    code, out, err = fw("do", "type", "Styles", "signal", "--web-text-delivery", "foreground", "--authorize", "replace")
    types = [v for k, v in world.tool_calls if k == "type_text"]
    assert len(types) == (1 if failure == "uncertain" else 0), (code, out, err)
    assert ("refused" if failure == "focus_changed" else "unverifiable") in out + err


def test_explicit_foreground_web_type_requires_independent_complete_selection(world, fw, monkeypatch):
    from jevdual import ax

    _foreground_styles_fixture(world, monkeypatch, initial="prior text")
    monkeypatch.setattr(ax, "selected_range", lambda el: (1, 1))
    assert fw("start", "Edit owned styles", "--app", "Calculator", "--mode", "foreground_permitted")[0] == 0
    code, out, err = fw("do", "type", "Styles", "signal", "--web-text-delivery", "foreground", "--authorize", "replace")
    assert code == 0 and "selection_unqualified" in out + err
    assert not [value for name, value in world.tool_calls if name == "type_text"]


def _foreground_selection_fixture(world, monkeypatch, *, initial="\n", selection=(0, 0),
                                  selected_text="", actual_after=None, outcome=None):
    from jevdual import ax

    row = _foreground_styles_fixture(world, monkeypatch, initial=initial, outcome=outcome)
    monkeypatch.setattr(ax, "selected_range", lambda element: selection)
    monkeypatch.setattr(ax, "selected_text", lambda element: selected_text, raising=False)
    monkeypatch.setattr(ax, "focus_text_field_ack", lambda element: None, raising=False)
    monkeypatch.setattr(ax, "focused_element_matches", lambda pid, window_id, element: True, raising=False)
    original_call = world.call_tool

    async def call(name, encoded):
        if name == "press_key":
            pytest.fail("explicit range edits must not change the selection")
        before = row["value"]
        result = await original_call(name, encoded)
        if name == "type_text" and outcome is None:
            args = json.loads(encoded)
            raw = before.encode("utf-16-le")
            start, length = selection
            expected = (raw[:start * 2].decode("utf-16-le") + args["text"]
                        + raw[(start + length) * 2:].decode("utf-16-le"))
            row["value"] = expected if actual_after is None else actual_after
        return result

    monkeypatch.setattr(world, "call_tool", call)
    return row


@pytest.mark.parametrize("failure", [None, "setter_refused", "focus_unproven", "wrong_window",
                                     "value_changed", "identity_changed", "selection_changed", "focus_stolen"])
def test_foreground_range_prepares_focus_and_independently_requalifies(world, fw, monkeypatch, failure):
    from jevdual import ax

    row = _foreground_selection_fixture(world, monkeypatch)
    focused = [False]
    writes, checks = [], []

    def focus(element):
        writes.append(element)
        if failure == "setter_refused":
            raise ax.AXError("focus_refused", "AXFocused setter refused")
        focused[0] = True
        if failure == "value_changed":
            row["value"] += " "
        if failure == "identity_changed":
            row["label"] = "Different field"

    def matches(pid, window_id, element):
        checks.append((pid, window_id, element))
        if failure in ("focus_unproven", "wrong_window"):
            return False
        return focused[0] and not (failure == "focus_stolen" and len(checks) > 1)

    def selected_text(element):
        if not focused[0]:
            raise ax.AXError("selection_unreadable", "unfocused field exposes no selected text")
        return ""

    monkeypatch.setattr(ax, "focus_text_field_ack", focus, raising=False)
    monkeypatch.setattr(ax, "focused_element_matches", matches, raising=False)
    monkeypatch.setattr(ax, "selected_text", selected_text)
    monkeypatch.setattr(ax, "selected_range", lambda element: (1, 0) if focused[0] and failure == "selection_changed" else (0, 0))
    assert fw("start", "Edit owned styles selection", "--app", "Calculator", "--mode", "foreground_permitted")[0] == 0
    code, out, err = fw("do", "type", "Styles", "signal", "--web-text-delivery", "foreground",
                        "--web-text-range", "0:0", "--authorize", "replace")
    assert code == 0 and writes == ["styles"], (out, err)
    types = [args for name, args in world.tool_calls if name == "type_text"]
    assert len(types) == (0 if failure else 1)
    assert not [args for name, args in world.tool_calls if name == "press_key"]
    records = [json.loads(line) for line in (fw.session / "session.jsonl").read_text().splitlines()]
    receipt = next(record for record in records if record["kind"] == "receipt")
    proof = receipt["action"]["native_readback"]
    assert proof["focus_preparation"]["attempted"] is True
    if failure:
        assert receipt["dispatched"] is True  # preparation attempt is not proven no input
        assert receipt["effect"] == "unverifiable"
        assert proof["text_dispatch"]["delivered_chars"] == 0
        assert proof["text_dispatch"]["dispatched"] is False
    else:
        assert row["value"] == "signal\n" and proof["focus_preparation"]["confirmed"] is True


@pytest.mark.parametrize(("initial", "selection", "selected_text", "expected"), [
    ("\n", (0, 0), "", "signal\n"),
    ("ab😀cd\n", (2, 2), "😀", "absignalcd\n"),
    ("a" * 600 + "\n", (600, 0), "", "a" * 600 + "signal\n"),
])
def test_foreground_web_range_preserves_exact_prefix_suffix(
    world, fw, monkeypatch, initial, selection, selected_text, expected
):
    row = _foreground_selection_fixture(world, monkeypatch, initial=initial, selection=selection,
                                        selected_text=selected_text)
    assert fw("start", "Edit owned styles selection", "--app", "Calculator", "--mode", "foreground_permitted")[0] == 0
    code, out, err = fw("do", "type", "Styles", "signal", "--web-text-delivery", "foreground",
                        "--web-text-range", f"{selection[0]}:{selection[1]}", "--authorize", "replace")
    assert code == 0 and row["value"] == expected, (out, err)
    types = [args for name, args in world.tool_calls if name == "type_text"]
    assert len(types) == 1 and types[0]["delay_ms"] > 0
    assert "confirmed" in _state(fw)["memory"][-1]
    records = [json.loads(line) for line in (fw.session / "session.jsonl").read_text().splitlines()]
    receipt = next(record for record in records if record["kind"] == "receipt")
    assert receipt["action"]["web_text_range"] == list(selection)
    assert receipt["action"]["field_readback"]["expected_value"] == expected


@pytest.mark.parametrize("failure", ["wrong_range", "wrong_text", "unreadable_text", "read_error", "split_surrogate",
                                     "outside_value", "changed_value", "changed_identity"])
def test_foreground_web_range_requires_independent_exact_selection(world, fw, monkeypatch, failure):
    from jevdual import ax

    initial = "ab😀cd\n" if failure == "split_surrogate" else "prior\n"
    selection = (3, 0) if failure == "split_surrogate" else (0, 0)
    row = _foreground_selection_fixture(world, monkeypatch, initial=initial, selection=selection)
    if failure == "wrong_range":
        monkeypatch.setattr(ax, "selected_range", lambda element: (1, 0))
    if failure in ("wrong_text", "unreadable_text"):
        monkeypatch.setattr(ax, "selected_text", lambda element: "unselected" if failure == "wrong_text" else None)
    if failure == "read_error":
        def unreadable(element):
            raise ax.AXError("selection_unreadable", "selection unavailable")
        monkeypatch.setattr(ax, "selected_text", unreadable)
    if failure in ("changed_identity", "changed_value"):
        original = world.call_tool

        async def change(name, encoded):
            result = await original(name, encoded)
            if name == "bring_to_front":
                if failure == "changed_identity":
                    row["label"] = "Different field"
                else:
                    monkeypatch.setattr(ax, "value", lambda element: "different exact value")
            return result

        monkeypatch.setattr(world, "call_tool", change)
    assert fw("start", "Edit owned styles selection", "--app", "Calculator", "--mode", "foreground_permitted")[0] == 0
    requested = "90:0" if failure == "outside_value" else f"{selection[0]}:{selection[1]}"
    code, out, err = fw("do", "type", "Styles", "signal", "--web-text-delivery", "foreground",
                        "--web-text-range", requested, "--authorize", "replace")
    prepared = failure in ("wrong_range", "wrong_text", "unreadable_text", "read_error")
    assert code == 0 and ("unverifiable" if prepared else "refused") in out + err, (out, err)
    if prepared:
        records = [json.loads(line) for line in (fw.session / "session.jsonl").read_text().splitlines()]
        receipt = next(record for record in records if record["kind"] == "receipt")
        assert receipt["action"]["native_readback"]["text_dispatch"]["delivered_chars"] == 0
    assert not [args for name, args in world.tool_calls if name in ("press_key", "type_text")]


@pytest.mark.parametrize("actual", ["signal", "signal\n\n", "other\n"])
def test_foreground_web_range_receipt_compares_exact_full_value(world, fw, monkeypatch, actual):
    _foreground_selection_fixture(world, monkeypatch, actual_after=actual)
    assert fw("start", "Edit owned styles selection", "--app", "Calculator", "--mode", "foreground_permitted")[0] == 0
    code, out, err = fw("do", "type", "Styles", "signal", "--web-text-delivery", "foreground",
                        "--web-text-range", "0:0", "--authorize", "replace")
    assert code == 0, (out, err)
    assert "confirmed" not in _state(fw)["memory"][-1]
    assert len([args for name, args in world.tool_calls if name == "type_text"]) == 1


def test_foreground_web_range_never_retries_uncertain_input(world, fw, monkeypatch):
    _foreground_selection_fixture(world, monkeypatch, outcome=RuntimeError("reply lost"))
    assert fw("start", "Edit owned styles selection", "--app", "Calculator", "--mode", "foreground_permitted")[0] == 0
    code, out, err = fw("do", "type", "Styles", "signal", "--web-text-delivery", "foreground",
                        "--web-text-range", "0:0", "--authorize", "replace")
    assert code == 0 and "unverifiable" in out + err, (out, err)
    assert len([args for name, args in world.tool_calls if name == "type_text"]) == 1
    records = [json.loads(line) for line in (fw.session / "session.jsonl").read_text().splitlines()]
    receipt = next(record for record in records if record["kind"] == "receipt")
    assert receipt["action"]["native_readback"]["focus_preparation"]["confirmed"] is True
    assert "text_dispatch" not in receipt["action"]["native_readback"]  # never invent zero after uncertain text


def test_foreground_web_range_durable_provenance_and_replay(world, fw, monkeypatch, tmp_path):
    from jevdual.session import SessionState

    _foreground_selection_fixture(world, monkeypatch)
    _durable_start(fw, monkeypatch, tmp_path)
    state = SessionState.load(fw.session)
    state.posture = "foreground_permitted"
    state.save()
    words = ["do", "type", "Styles", "signal", "--web-text-delivery", "foreground",
             "--web-text-range", "0:0", "--authorize", "replace", "--token", "selection-once"]
    code, out, err = fw(*words)
    assert code == 0, (out, err)
    records = [json.loads(line) for line in (fw.session / "session.jsonl").read_text().splitlines()]
    receipt = next(record for record in records if record["kind"] == "receipt")
    fact, = receipt["structured_evidence"]["facts"]
    assert fact["parameters"]["source"] == "native.foreground_web_selection_readback"
    assert fact["values"] == ["signal\n"] and fact["limits"] == []
    assert fw(*words)[0] == 0
    different = words.copy()
    different[different.index("0:0")] = "1:0"
    code, out, err = fw(*different)
    assert code != 0 and "conflict" in out + err, (out, err)
    assert len([args for name, args in world.tool_calls if name == "type_text"]) == 1


def test_foreground_web_range_secret_readback_is_redacted(world, fw, monkeypatch):
    _foreground_selection_fixture(world, monkeypatch)
    secret = "synthetic-private-selection-value"
    monkeypatch.setenv("FOOTWORK_SECRET_SELECTION", secret)
    assert fw("start", "Edit owned styles selection", "--app", "Calculator", "--mode", "foreground_permitted")[0] == 0
    code, out, err = fw("do", "type", "Styles", "{SELECTION}", "--web-text-delivery", "foreground",
                        "--web-text-range", "0:0", "--authorize", "replace")
    assert code == 0 and secret not in out + err, (out, err)
    for name in ("session.json", "session.jsonl"):
        assert secret not in (fw.session / name).read_text()
    assert "confirmed" not in _state(fw)["memory"][-1]


@pytest.mark.parametrize("failure", ["unreadable", "changed_identity", "stale_confirmation", "sdk_fallback"])
def test_foreground_web_range_requires_post_input_and_receipt_time_readback(world, fw, monkeypatch, failure):
    from jevdual import ax

    row = _foreground_selection_fixture(world, monkeypatch)
    original_call = world.call_tool

    async def call(name, encoded):
        result = await original_call(name, encoded)
        if name == "type_text":
            if failure == "unreadable":
                def unavailable(element):
                    raise ax.AXError("no_value", "field readback unavailable")
                monkeypatch.setattr(ax, "value", unavailable)
            elif failure == "changed_identity":
                row["label"] = "Different field"
            else:
                reads = [0]

                def delayed_change(element):
                    reads[0] += 1
                    # Immediate postcondition: supplement + independent direct read.
                    # Receipt-time observation then sees an external later edit.
                    if reads[0] <= 2:
                        return row["value"]
                    if failure == "sdk_fallback":
                        raise ax.AXError("no_value", "only SDK projection remains readable")
                    return "later edit\n"

                monkeypatch.setattr(ax, "value", delayed_change)
        return result

    monkeypatch.setattr(world, "call_tool", call)
    assert fw("start", "Edit owned styles selection", "--app", "Calculator", "--mode", "foreground_permitted")[0] == 0
    code, out, err = fw("do", "type", "Styles", "signal", "--web-text-delivery", "foreground",
                        "--web-text-range", "0:0", "--authorize", "replace")
    assert code == 0 and "unverifiable" in _state(fw)["memory"][-1], (out, err)
    assert len([args for name, args in world.tool_calls if name == "type_text"]) == 1


def test_foreground_web_range_does_not_relax_whole_field_lf_guard(world, fw, monkeypatch):
    _foreground_selection_fixture(world, monkeypatch)
    # The whole-field path still tries Select All, then rejects the LF not being selected.
    original = world.call_tool

    async def call(name, encoded):
        if name == "press_key":
            world.tool_calls.append((name, json.loads(encoded)))
            return SimpleNamespace(text="selection attempted", is_error=False, error_code=None,
                                   action=None, structured_json=None)
        return await original(name, encoded)

    monkeypatch.setattr(world, "call_tool", call)
    assert fw("start", "Edit owned styles selection", "--app", "Calculator", "--mode", "foreground_permitted")[0] == 0
    code, out, err = fw("do", "type", "Styles", "signal", "--web-text-delivery", "foreground", "--authorize", "replace")
    assert code == 0 and "selection_unqualified" in out + err, (out, err)
    assert not [args for name, args in world.tool_calls if name == "type_text"]


@pytest.mark.parametrize("range_text", ["-1:0", "0:-1", "0", "0:1:2", "65537:0", "65536:1", "a:0", ""])
def test_foreground_web_range_invalid_bounds_refuse_before_binding(world, fw, monkeypatch, range_text):
    _foreground_selection_fixture(world, monkeypatch)
    assert fw("start", "Edit owned styles selection", "--app", "Calculator", "--mode", "foreground_permitted")[0] == 0

    def forbidden(**kwargs):
        pytest.fail("invalid selected range must refuse before binding")

    monkeypatch.setattr(cd.CuaDriver, "create", forbidden)
    code, _, _ = fw("do", "type", "Styles", "signal", "--web-text-delivery", "foreground",
                    "--web-text-range", range_text)
    assert code == 2


@pytest.mark.parametrize("variant", ["missing_foreground", "background_only", "append", "browser", "no_judge"])
def test_foreground_web_range_unsupported_refuses_before_binding(world, fw, monkeypatch, variant):
    _foreground_selection_fixture(world, monkeypatch)
    assert fw("start", "Edit owned styles selection", "--app", "Calculator", "--mode",
              "background_only" if variant == "background_only" else "foreground_permitted")[0] == 0
    if variant == "browser":
        path = fw.session / "session.json"
        state = json.loads(path.read_text()); state["mode"] = "browser"; state["browser_target"] = _BROWSER_PIN
        path.write_text(json.dumps(state))

    def forbidden(**kwargs):
        pytest.fail("unsupported selected range must refuse before binding")

    monkeypatch.setattr(cd.CuaDriver, "create", forbidden)
    args = ["do", "append" if variant == "append" else "type", "Styles", "signal", "--web-text-range", "0:0"]
    if variant != "missing_foreground":
        args.extend(["--web-text-delivery", "foreground"])
    if variant == "no_judge":
        args.append("--no-judge")
    assert fw(*args)[0] == 2


@pytest.mark.parametrize("variant", [
    "background_only", "append", "click", "browser", "old_runtime", "no_judge", "file_selector", "browser_route",
])
def test_explicit_foreground_web_type_rejects_unsupported_before_binding(world, fw, monkeypatch, variant):
    from jevdual import native

    _foreground_styles_fixture(world, monkeypatch)
    posture = "background_only" if variant == "background_only" else "foreground_permitted"
    assert fw("start", "Edit owned styles", "--app", "Calculator", "--mode", posture)[0] == 0
    if variant == "browser":
        path = fw.session / "session.json"
        raw = json.loads(path.read_text()); raw["mode"] = "browser"; raw["browser_target"] = _BROWSER_PIN
        path.write_text(json.dumps(raw))
    if variant == "old_runtime":
        monkeypatch.setattr(native, "_foreground_web_text_version", lambda: "0.46.0+footwork.5486b624.cleanup2")

    def forbidden(**kwargs):
        pytest.fail("unsupported foreground option must refuse before driver binding")

    monkeypatch.setattr(cd.CuaDriver, "create", forbidden)
    operation = variant if variant in ("append", "click") else "type"
    target = "file:/owned/name.txt" if variant == "file_selector" else "Styles"
    args = ["do", operation, target, "signal", "--web-text-delivery", "foreground"]
    if variant == "no_judge":
        args.append("--no-judge")
    if variant == "browser_route":
        args.extend(["--route", "dom"])
    code, _, err = fw(*args)
    assert code == 2 and "foreground web text" in err


@pytest.mark.parametrize("initial", ["", "prior text"])
def test_explicit_foreground_focus_refusal_retains_no_text_evidence(world, fw, monkeypatch, initial):
    refused = SimpleNamespace(
        action=cd.ActionResult(
            effect=cd.ActionEffect.REFUSED, route=cd.ActionRoute.SYNTHETIC_EVENTS, delivery=None,
            evidence=[], escalation=None, summary="no text dispatched", error=None,
            hint=None, next_call=None, fast_path=None,
        ), text="no text dispatched", is_error=True, error_code="target_focus_unconfirmed",
        structured_json=json.dumps({
            "code": "target_focus_unconfirmed", "effect": "refused", "dispatched": False, "delivered_chars": 0,
        }),
    )
    _foreground_styles_fixture(world, monkeypatch, initial=initial, outcome=refused)
    assert fw("start", "Edit owned styles", "--app", "Calculator", "--mode", "foreground_permitted")[0] == 0
    code, out, err = fw("do", "type", "Styles", "signal", "--web-text-delivery", "foreground", "--authorize", "replace")
    assert code == 0, (out, err)
    assert len([v for k, v in world.tool_calls if k == "type_text"]) == 1
    records = [json.loads(line) for line in (fw.session / "session.jsonl").read_text().splitlines()]
    receipt = next(record for record in records if record["kind"] == "receipt")
    proof = receipt["action"]["native_readback"]["text_dispatch"]
    assert proof["dispatched"] is False and proof["delivered_chars"] == 0
    assert receipt["dispatched"] is bool(initial)  # replacement selection is earlier input


def test_explicit_foreground_web_type_refuses_unreadable_nonempty_field(world, fw, monkeypatch):
    from jevdual import ax

    row = _foreground_styles_fixture(world, monkeypatch, initial="unreadable existing text")
    row["value"] = None

    def unreadable(element):
        raise ax.AXError("no_value", "the nonempty field does not expose its value")

    monkeypatch.setattr(ax, "value", unreadable)
    assert fw("start", "Edit owned styles", "--app", "Calculator", "--mode", "foreground_permitted")[0] == 0
    code, out, err = fw("do", "type", "Styles", "signal", "--web-text-delivery", "foreground")
    assert code == 0 and "field_value_unreadable" in out + err
    assert not [value for name, value in world.tool_calls if name in ("type_text", "press_key")]


def test_explicit_foreground_web_type_partial_reply_uses_no_batched_tail_retry(world, fw, monkeypatch):
    # The pinned SDK's incomplete-ancestry case can enter its native-tail branch
    # only when delay_ms==0; explicit positive pacing must disable that branch.
    partial = SimpleNamespace(
        action=cd.ActionResult(
            effect=cd.ActionEffect.PARTIAL, route=cd.ActionRoute.SYNTHETIC_EVENTS,
            delivery=cd.ActionDelivery(mode=cd.ActionDeliveryMode.FOREGROUND, delivered_count=1),
            evidence=[], escalation=None, summary="one character observed, ancestry incomplete", error=None,
            hint=None, next_call=None, fast_path=None,
        ), text="type_text incomplete", is_error=True, error_code="type_text_incomplete",
        structured_json=json.dumps({"code": "type_text_incomplete", "effect": "partial", "delivered_chars": 1}),
    )
    _foreground_styles_fixture(world, monkeypatch, outcome=partial)
    assert fw("start", "Edit owned styles", "--app", "Calculator", "--mode", "foreground_permitted")[0] == 0
    code, out, err = fw("do", "type", "Styles", "signal", "--web-text-delivery", "foreground")
    types = [value for name, value in world.tool_calls if name == "type_text"]
    assert code == 0 and "unverifiable" in out + err
    assert len(types) == 1 and types[0].get("delay_ms", 0) > 0


@pytest.mark.parametrize("representation", ["tuple", "cfrange"])
def test_foreground_web_replacement_decodes_real_range_representations(world, fw, monkeypatch, representation):
    import sys

    from jevdual import ax

    decode = ax.selected_range
    prior = "prior text"
    _foreground_styles_fixture(world, monkeypatch, initial=prior)
    monkeypatch.setattr(ax, "selected_range", decode)
    value = (0, len(prior)) if representation == "tuple" else SimpleNamespace(location=0, length=len(prior))
    monkeypatch.setattr(ax, "_attr", lambda element, attribute: "encoded-range" if attribute == "AXSelectedTextRange" else None)
    monkeypatch.setitem(sys.modules, "ApplicationServices", SimpleNamespace(
        AXValueGetValue=lambda raw, kind, out: (True, value), kAXValueCFRangeType=4,
    ))
    assert fw("start", "Edit owned styles", "--app", "Calculator", "--mode", "foreground_permitted")[0] == 0
    code, out, err = fw("do", "type", "Styles", "signal", "--web-text-delivery", "foreground", "--authorize", "replace")
    assert code == 0 and "confirmed" in _state(fw)["memory"][-1], (out, err)
    assert len([value for name, value in world.tool_calls if name == "press_key"]) == 1
    assert len([value for name, value in world.tool_calls if name == "type_text"]) == 1


@pytest.mark.parametrize("value", [
    (0,), (0, 10, 2), (-1, 10), (0, -1), (False, 10), (0, 10.0), ("0", 10),
    SimpleNamespace(location=0), SimpleNamespace(location=0, length=-1), None,
])
def test_foreground_web_replacement_rejects_malformed_range_before_text(world, fw, monkeypatch, value):
    import sys

    from jevdual import ax

    decode = ax.selected_range
    _foreground_styles_fixture(world, monkeypatch, initial="prior text")
    monkeypatch.setattr(ax, "selected_range", decode)
    monkeypatch.setattr(ax, "_attr", lambda element, attribute: "encoded-range" if attribute == "AXSelectedTextRange" else None)
    monkeypatch.setitem(sys.modules, "ApplicationServices", SimpleNamespace(
        AXValueGetValue=lambda raw, kind, out: (True, value), kAXValueCFRangeType=4,
    ))
    assert fw("start", "Edit owned styles", "--app", "Calculator", "--mode", "foreground_permitted")[0] == 0
    code, out, err = fw("do", "type", "Styles", "signal", "--web-text-delivery", "foreground", "--authorize", "replace")
    assert code == 0 and "selection_unreadable" in out + err
    assert len([value for name, value in world.tool_calls if name == "press_key"]) == 1
    assert not [value for name, value in world.tool_calls if name == "type_text"]
    assert "unverifiable" in out + err  # selection was attempted; no retroactive no-input claim


@pytest.mark.parametrize("command", ["start", "look"])
@pytest.mark.parametrize("permission", ["not_granted", "unavailable"])
def test_denied_accessibility_is_an_explicit_observation_failure(world, fw, monkeypatch, command, permission):
    from jevdual import native

    if command == "look":
        assert fw("start", "Observe Calculator", "--app", "Calculator")[0] == 0
    monkeypatch.setattr(native, "accessibility_status", lambda: permission)
    before = world.n
    args = ("start", "Observe Calculator", "--app", "Calculator") if command == "start" else ("look",)
    code, out, err = fw(*args)
    reason = "accessibility_not_granted" if permission == "not_granted" else "accessibility_unavailable"
    assert code == 7 and reason in err
    assert "Privacy & Security" in err and "0 elements" not in out
    assert world.n == before and world.presses == []


def test_denied_native_start_preserves_existing_session(world, fw, monkeypatch):
    assert fw("start", "Observe Calculator", "--app", "Calculator")[0] == 0
    saved = (fw.session / "session.json").read_bytes()
    monkeypatch.setattr("jevdual.native.accessibility_status", lambda: "not_granted")
    code, _, err = fw("start", "Another task", "--app", "Calculator")
    assert code == 7 and "accessibility_not_granted" in err
    assert (fw.session / "session.json").read_bytes() == saved


def test_look_after_failed_start_reports_missing_initialized_session(world, fw, monkeypatch):
    async def capture_failure(inp):
        raise RuntimeError("capture_binding_failed")

    monkeypatch.setattr(world, "get_window_state", capture_failure)
    assert fw("start", "Observe Calculator", "--app", "Calculator")[0] == 7
    code, _, err = fw("look")
    assert code == 7 and "session_not_found" in err
    assert "start must complete successfully" in err
    assert "FileNotFoundError" not in err and "Traceback" not in err


# ---- package H: grants bound to a resource and an effect ----


def test_a_grant_clears_one_exact_click_once(world, fw):
    fw("start", "Clear the entry", "--app", "Calculator")
    code, out, _ = fw("do", "click", "Delete", "--no-judge")
    assert code == 3 and "footwork grant click Delete" in out  # the pause names the exact grant
    code, out, _ = fw("grant", "click", "Delete")
    assert code == 0 and "granted" in out and "click on button 'Delete'" in out
    code, out, _ = fw("do", "click", "Delete", "--no-judge")
    assert code == 0 and "cleared by grant" in out and world.presses == ["Delete"]
    # an unexpected retry: the one use is spent
    code, out, _ = fw("do", "click", "Delete", "--no-judge")
    assert code == 3 and "no uses left" in out and world.presses == ["Delete"]


def test_a_grant_does_not_follow_its_label_to_another_element(world, fw):
    fw("start", "Clear the entry", "--app", "Calculator")
    fw("grant", "click", "Delete")
    # the person relabels another button "Delete all": a different element, the grant must not apply
    code, _, _ = fw("look")
    world.relabels[_id_of_label(world, "All Clear")] = "Delete all"
    code, out, _ = fw("do", "click", "Delete all", "--no-judge")
    assert code == 3 and "and this is button 'Delete all'" in out


def _id_of_label(world, label):
    return next(e["element_index"] for e in world.base["elements"] if e.get("label") == label)


@pytest.mark.parametrize("change", ["trailing_space", "trailing_newline", "frame", "unwritable"])
@pytest.mark.parametrize("durable", [False, True])
async def test_capability_exact_preconditions_survive_native_dispatch(change, durable, request, monkeypatch):
    """An external edit after validation must refuse before either AX setter."""
    from jevdual.capability.backend import ScopedBackend

    fixture = request.getfixturevalue("durable_text_capability" if durable else "text_capability")
    world, tools = fixture[:2]
    row = _append_target(await tools.call("bind", {"name": "destination"}))
    original = ScopedBackend.dispatch

    async def changed_between_validation_and_input(backend, validated):
        if change == "trailing_space":
            world.content += " "
        elif change == "trailing_newline":
            world.content += "\n"
        elif change == "frame":
            world.frame = (110, 20, 400, 300)
        else:
            world.insertable = False
        return await original(backend, validated)

    monkeypatch.setattr(ScopedBackend, "dispatch", changed_between_validation_and_input)
    result = await tools.call("act", {"target": row["target"], "text": "17.25 USD"})
    assert result["phase"] == "not_sent"
    assert result["disposition"] in {"not_sent", "refused"}
    assert world.writes == []
    assert "17.25 USD" not in world.content


@pytest.mark.parametrize(
    "durable,change", [(False, "document"), (True, "document"), (True, "process"), (True, "inode")]
)
async def test_capability_resource_replacement_during_live_observation_sends_nothing(
    durable, change, request, monkeypatch
):
    from jevdual.native import NativeBridge

    fixture = request.getfixturevalue("durable_text_capability" if durable else "text_capability")
    world, tools = fixture[:2]
    identity = fixture[2] if durable else None
    row = _append_target(await tools.call("bind", {"name": "destination"}))
    original = NativeBridge._live

    async def replace_while_observing(bridge, snapshot, cid, operation):
        if change == "document":
            world.document = world.document.with_name("replacement.txt")
        elif change == "process":
            identity["start"] = "0x2.0p0"
        else:
            identity["inode"] += 1
        return await original(bridge, snapshot, cid, operation)

    monkeypatch.setattr(NativeBridge, "_live", replace_while_observing)
    result = await tools.call("act", {"target": row["target"], "text": "17.25 USD"})
    assert result["phase"] == "not_sent"
    assert world.writes == [] and world.content == "Invoice report"


def test_the_second_of_two_same_label_switches_is_observed_and_its_change_is_named(world, fw):
    from jevdual.effects import diff
    from jevdual.session import SessionState

    # 2026-10-28 (notebook CTL3): native pruning kept only the first of two "Enabled" switches, so
    # the second could not be chosen and a change to it was invisible to the effect diff
    world.toggles = {200: ["Enabled", "1"], 201: ["Enabled", "0"]}
    _, out, _ = fw("start", "Turn on the second switch", "--app", "Calculator")
    rows = [ln.strip() for ln in out.splitlines() if ln.strip().startswith("[") and "'Enabled'" in ln]
    assert [int(r[1 : r.index("]")]) for r in rows] == [200, 201]
    assert "checked=True" in rows[0] and "checked=False" in rows[1]
    before = SessionState.load(fw.session).last_menu()
    # Both remain evidence, but native actions now refuse their unresolved backing identity.
    # An external change must still be visible to the observation diff.
    world.toggles[201][1] = "1"
    code, out, err = fw("look")
    assert code == 0, err
    assert world.toggles[201][1] == "1" and world.toggles[200][1] == "1"
    after = SessionState.load(fw.session).last_menu()
    assert "'Enabled' checked False -> True" in diff(before, after).summary
    assert world.presses == []


def test_a_reload_with_unchanged_switches_is_not_progress(world, fw):
    # the saved baseline must carry every state the fresh observation reports, or an untouched
    # control reads as changed after the session is reloaded by the next command
    world.toggles = {200: ["Enabled", "1"], 201: ["Mixed", "2"]}
    fw("start", "Look twice", "--app", "Calculator")
    st = _state(fw)
    saved = {c["label"]: c for c in st["last_candidates"] if c["label"] in ("Enabled", "Mixed")}
    assert saved["Enabled"]["checked"] is True and saved["Mixed"]["checked"] == "mixed"
    _, out, _ = fw("look")
    assert "the window changed since" not in out


def test_a_shifted_window_refuses_the_wrong_one_of_two_same_label_switches(world, fw):
    # review of 65bb991: with both "Enabled" switches offered, an id that still says "Enabled" can name
    # the other one after a switch is inserted above them; the label check alone dispatched it
    world.toggles = {200: ["Enabled", "0"], 201: ["Enabled", "0"]}
    fw("start", "Turn on the second switch", "--app", "Calculator")
    world.toggles = {200: ["Wi-Fi", "1"], 201: ["Enabled", "0"], 202: ["Enabled", "0"]}
    code, _, err = fw("do", "click", "201", "--no-judge")
    assert code == 4 and "1 of 2 now; it was 2 of 2" in err and "Nothing dispatched" in err
    assert world.presses == [] and [v for _, v in world.toggles.values()] == ["1", "0", "0"]


@pytest.mark.parametrize("change", ["reorder", "replace", "unchanged"])
def test_indistinguishable_native_switches_never_authorize_a_backing_setting_by_position(world, fw, change):
    from tests.fixtures.native_world import ToggleControl

    first, selected = ToggleControl("setting-A"), ToggleControl("setting-B")
    world.backed_toggles = {200: first, 201: selected}
    code, out, err = fw("start", "Enable setting B", "--app", "Calculator")
    assert code == 0, err
    assert {200, 201} <= {row["id"] for row in _state(fw)["last_candidates"]}
    if change == "reorder":
        world.backed_toggles = {200: selected, 201: first}
    elif change == "replace":
        world.backed_toggles[201] = ToggleControl("replacement-C")

    code, out, err = fw("do", "click", "201", "--no-judge")
    # The effect oracle names the backing setting, independent of its label, index and token.
    # No field in the public snapshot distinguishes these controls, even without a reorder.
    assert world.toggle_writes == [], (change, code, out, err, world.toggle_writes)
    assert first.value == selected.value == "0"
    assert code == 4 and "target_ambiguous" in err, (out, err)
    records = [json.loads(line) for line in (fw.session / "session.jsonl").read_text().splitlines()]
    assert not [record for record in records if record["kind"] == "do"]


def test_a_distinct_native_switch_still_changes_the_selected_backing_setting(world, fw):
    from tests.fixtures.native_world import ToggleControl

    first = ToggleControl("setting-A", label="Enable A")
    selected = ToggleControl("setting-B", label="Enable B")
    world.backed_toggles = {200: first, 201: selected}
    fw("start", "Enable B", "--app", "Calculator")
    code, out, err = fw("do", "click", "201", "--no-judge")
    assert code == 0, (out, err)
    assert world.toggle_writes == ["setting-B"]
    assert first.value == "0" and selected.value == "1"


def test_pruning_duplicate_native_switches_does_not_make_the_retained_one_unique(world, fw):
    from tests.fixtures.native_world import ToggleControl

    world.backed_toggles = {200 + i: ToggleControl(f"setting-{i}") for i in range(5)}
    fw("start", "Enable the first setting", "--app", "Calculator")
    offered = {row["id"] for row in _state(fw)["last_candidates"]}
    assert 200 in offered and not offered.intersection({201, 202, 203, 204})
    code, out, err = fw("do", "click", "200", "--no-judge")
    assert world.toggle_writes == [], (code, out, err, world.toggle_writes)
    assert code == 4 and "target_ambiguous" in err, (out, err)
    records = [json.loads(line) for line in (fw.session / "session.jsonl").read_text().splitlines()]
    assert not [record for record in records if record["kind"] == "do"]


def test_a_native_switch_becoming_ambiguous_during_revalidation_sends_nothing(world, fw, monkeypatch):
    from tests.fixtures.native_world import ToggleControl

    selected = ToggleControl("setting-B")
    world.backed_toggles = {201: selected}
    fw("start", "Enable setting B", "--app", "Calculator")
    next_observation = world.n + 1
    observe = world.get_window_state

    async def add_sibling_after_the_command_observes(inp):
        snapshot = await observe(inp)
        if world.n == next_observation:
            world.backed_toggles[200] = ToggleControl("new-setting-A")
        return snapshot

    monkeypatch.setattr(world, "get_window_state", add_sibling_after_the_command_observes)
    code, out, err = fw("do", "click", "201", "--no-judge")
    assert world.toggle_writes == [] and selected.value == "0", (code, out, err)
    assert "target_ambiguous" in out + err


def test_a_native_switch_peer_disappearing_does_not_rebind_the_selected_setting(world, fw):
    from tests.fixtures.native_world import ToggleControl

    first, selected = ToggleControl("setting-A"), ToggleControl("setting-B")
    world.backed_toggles = {200: first, 201: selected}
    fw("start", "Enable setting B", "--app", "Calculator")
    world.backed_toggles = {201: first}
    code, out, err = fw("do", "click", "201", "--no-judge")
    assert code == 4 and "Nothing dispatched" in err, (out, err)
    assert world.toggle_writes == [] and first.value == selected.value == "0"


def test_a_previously_pruned_native_lookalike_cannot_replace_the_selected_backing_button(world, fw):
    from tests.fixtures.native_world import ToggleControl

    selected = ToggleControl("setting-A", label="Enable", role="AXButton")
    lookalike = ToggleControl("setting-B", label="Enable", role="AXButton")
    world.backed_toggles = {200: selected, 201: lookalike}
    fw("start", "Enable setting A", "--app", "Calculator")
    offered = {row["id"] for row in _state(fw)["last_candidates"]}
    assert 200 in offered and 201 not in offered
    # The next command sees a singleton with the same public fields and index. Only the previous
    # observation knew that a pruned lookalike existed, so that uncertainty must survive save/load.
    world.backed_toggles = {200: lookalike}
    code, out, err = fw("do", "click", "200", "--no-judge")
    assert world.toggle_writes == [], (code, out, err, world.toggle_writes)
    assert selected.value == lookalike.value == "0"
    assert "target_ambiguous" in out + err


def test_a_legacy_native_baseline_requires_fresh_selection_before_numeric_input(world, fw):
    from tests.fixtures.native_world import ToggleControl

    selected = ToggleControl("setting-B", label="Enable B")
    world.backed_toggles = {201: selected}
    fw("start", "Enable B", "--app", "Calculator")
    old_state = _state(fw)
    old_state.pop("last_native_ambiguous", None)
    (fw.session / "session.json").write_text(json.dumps(old_state))
    code, out, err = fw("do", "click", "201", "--no-judge")
    assert code == 4 and "target_ambiguous" in err, (out, err)
    assert world.toggle_writes == [] and selected.value == "0"
    assert fw("look")[0] == 0
    code, out, err = fw("do", "click", "201", "--no-judge")
    assert code == 0 and world.toggle_writes == ["setting-B"], (out, err)


def _native_form_element(index, role, label=None, parent=0, **kwargs):
    return {
        "element_index": index, "role": role, "label": label,
        "parent_index": parent, "enabled": True, "actions": ["AXPress"],
        "frame": {"x": float(index), "y": 400.0, "w": 100.0, "h": 20.0},
        **kwargs,
    }


def _install_domain_rows(world, monkeypatch):
    rows = [
        _native_form_element(300, "AXRow", "example.test"),
        _native_form_element(301, "AXLink", "MANAGE", parent=300),
        _native_form_element(302, "AXRow", "other.test"),
        _native_form_element(303, "AXLink", "MANAGE", parent=302),
    ]
    world.base["elements"] += rows
    backing = {301: "domain-A", 303: "domain-B"}
    writes = []
    click = world.click

    async def click_domain(inp):
        index = int(inp.position.element_token.split(":")[1])
        writes.append(backing[index])
        return await click(inp)

    monkeypatch.setattr(world, "click", click_domain)

    def reorder():
        rows[0]["label"], rows[2]["label"] = rows[2]["label"], rows[0]["label"]
        backing[301], backing[303] = backing[303], backing[301]

    return rows, writes, reorder


def test_native_form_repeated_row_links_keep_distinct_domain_sections(world, fw, monkeypatch):
    _, writes, _ = _install_domain_rows(world, monkeypatch)
    code, out, err = fw("start", "Manage example.test", "--app", "Calculator")
    assert code == 0, (out, err)
    rows = {c["id"]: c for c in _state(fw)["last_candidates"]}
    assert rows[301]["section"] == "example.test"
    assert rows[303]["section"] == "other.test"
    code, out, err = fw("do", "click", "301", "--no-judge")
    assert code == 0 and writes == ["domain-A"], (out, err)


@pytest.mark.parametrize("when", ["before_command", "final_live"])
def test_native_form_reordered_rows_never_dispatch_to_another_domain(world, fw, monkeypatch, when):
    _, writes, reorder = _install_domain_rows(world, monkeypatch)
    assert fw("start", "Manage example.test", "--app", "Calculator")[0] == 0
    if when == "before_command":
        reorder()
    else:
        first = world.n + 1
        observe = world.get_window_state

        async def reorder_after_command_snapshot(inp):
            snapshot = await observe(inp)
            if world.n == first:
                reorder()
            return snapshot

        monkeypatch.setattr(world, "get_window_state", reorder_after_command_snapshot)
    code, out, err = fw("do", "click", "301", "--no-judge")
    if when == "before_command":
        assert code == 4 and writes == [], (out, err, writes)
    else:
        assert code == 0 and writes == ["domain-A"], (out, err, writes)


@pytest.mark.parametrize("unreadable_peer", [False, True])
def test_native_form_collapsed_groups_require_context_for_every_peer(world, fw, monkeypatch, unreadable_peer):
    from jevdual import native

    rows, writes, _ = _install_domain_rows(world, monkeypatch)
    # The pinned Driver drops AXGroup containers. Only the actual AX parent chain can supply
    # these explicitly named group scopes; no domain identity is invented from adjacent text.
    world.base["elements"] = [row for row in world.base["elements"] if row not in (rows[0], rows[2])]
    for row in (rows[1], rows[3]):
        row.update(parent_index=0, in_web_content=True)

    def section(element):
        if element == 303 and unreadable_peer:
            raise RuntimeError("unreadable AX parent")
        return {301: "example.test", 303: "other.test"}[element]

    ax = SimpleNamespace(
        Frame=lambda x, y, w, h: (x, y, w, h),
        resolve=lambda pid, wid, role, frame: int(frame[0]), semantic_section=section,
    )
    monkeypatch.setattr(native.NativeBridge, "ax", property(lambda _: ax))
    assert fw("start", "Manage example.test", "--app", "Calculator")[0] == 0
    code, out, err = fw("do", "click", "301", "--no-judge")
    if unreadable_peer:
        assert code == 4 and "target_ambiguous" in err and writes == [], (out, err)
    else:
        assert code == 0 and writes == ["domain-A"], (out, err)


def test_native_form_active_popup_survives_surrounding_link_budget(world, fw):
    world.base["elements"] += [
        _native_form_element(300 + i, "AXLink", f"Footer {i}") for i in range(180)
    ] + [
        _native_form_element(600, "AXComboBox", "Nameservers"),
        _native_form_element(601, "AXList", "DNS options", parent=600),
        _native_form_element(602, "AXStaticText", "Basic DNS", parent=601, selected=True),
        _native_form_element(603, "AXStaticText", "Custom DNS", parent=601),
    ]
    code, out, err = fw("start", "Select Custom DNS", "--app", "Calculator")
    assert code == 0, (out, err)
    assert 603 in {c["id"] for c in _state(fw)["last_candidates"]}
    code, out, err = fw("do", "click", "Custom DNS", "--no-judge")
    assert code == 0 and world.presses == ["Custom DNS"], (out, err)


def _install_nameserver_fields(world, monkeypatch):
    from jevdual import native

    fields = [
        _native_form_element(300 + i, "AXTextField", value=f"Nameserver {i + 1}", in_web_content=True)
        for i in range(4)
    ]
    # This independent AX view distinguishes placeholders from actual entered text. The SDK rows
    # deliberately retain its real fallback behavior: an empty field's value is its placeholder.
    actual = {row["element_index"]: "" for row in fields}
    placeholders = {row["element_index"]: row["value"] for row in fields}
    ax = SimpleNamespace(
        Frame=lambda x, y, w, h: (x, y, w, h),
        resolve=lambda pid, wid, role, frame: int(frame[0]),
        value=lambda element: actual[element],
        placeholder=lambda element: placeholders[element],
    )
    monkeypatch.setattr(native.NativeBridge, "ax", property(lambda _: ax))
    call_tool = world.call_tool

    async def write_field(name, args_json):
        args = json.loads(args_json)
        if name == "type_text":
            idx = int(args["element_token"].split(":")[1])
            actual[idx] = args["text"]
            next(row for row in fields if row["element_index"] == idx)["value"] = args["text"]
        return await call_tool(name, args_json)

    monkeypatch.setattr(world, "call_tool", write_field)
    world.base["elements"] += fields
    return fields, actual, placeholders


def test_native_form_empty_placeholders_qualify_fields_before_pruning(world, fw, monkeypatch):
    _, actual, _ = _install_nameserver_fields(world, monkeypatch)
    code, out, err = fw("start", "Set the second nameserver", "--app", "Calculator")
    assert code == 0, (out, err)
    rows = {c["id"]: c for c in _state(fw)["last_candidates"]}
    for i in range(4):
        row = rows[300 + i]
        assert row["label"] == row["placeholder"] == f"Nameserver {i + 1}"
        assert row.get("value") is None
    assert not set(range(300, 304)) & set(_state(fw)["last_native_ambiguous"])
    code, out, err = fw("do", "type", "301", "ns2.example.test", "--no-judge")
    assert code == 0, (out, err)
    assert actual == {300: "", 301: "ns2.example.test", 302: "", 303: ""}
    row = next(c for c in _state(fw)["last_candidates"] if c["id"] == 301)
    assert row["label"] == row["placeholder"] == "Nameserver 2"
    assert row["value"] == "ns2.example.test"


@pytest.mark.parametrize("when", ["before_command", "final_live"])
@pytest.mark.parametrize("change", ["delete_and_renumber", "add"])
def test_native_form_changed_field_roster_cannot_retarget_a_pending_input(world, fw, monkeypatch, when, change):
    fields, actual, placeholders = _install_nameserver_fields(world, monkeypatch)
    assert fw("start", "Set the second nameserver", "--app", "Calculator")[0] == 0

    def mutate():
        if change == "add":
            field = _native_form_element(304, "AXTextField", value="Nameserver 5", in_web_content=True)
            fields.append(field)
            world.base["elements"].append(field)
            actual[304], placeholders[304] = "", "Nameserver 5"
        else:
            # Delete the selected backing field. Its old index and placeholder now name the old
            # third field; checking only the selected label/role/section would wrongly dispatch.
            world.base["elements"].remove(fields[1])
            for i in (2, 3):
                fields[i]["element_index"] -= 1
                fields[i]["value"] = placeholders[300 + i] = f"Nameserver {i}"

    if when == "before_command":
        mutate()
    else:
        from jevdual import native

        first = world.n + 1
        observe = native.NativeBridge.observe

        async def mutate_after_command_snapshot(bridge, **kwargs):
            snapshot = await observe(bridge, **kwargs)
            if world.n == first:
                mutate()
            return snapshot

        monkeypatch.setattr(native.NativeBridge, "observe", mutate_after_command_snapshot)
    code, out, err = fw("do", "type", "301", "ns2.example.test", "--no-judge")
    assert "target_changed" in out + err, (code, out, err)
    assert not any(actual.values())


def test_native_form_placeholder_change_during_final_live_check_refuses(world, fw, monkeypatch):
    from jevdual import native

    fields, actual, placeholders = _install_nameserver_fields(world, monkeypatch)
    fields[1]["label"] = "Destination"
    assert fw("start", "Set the destination", "--app", "Calculator")[0] == 0
    first = world.n + 1
    observe = native.NativeBridge.observe

    async def mutate_after_command_snapshot(bridge, **kwargs):
        snapshot = await observe(bridge, **kwargs)
        if world.n == first:
            placeholders[301] = "Replacement destination"
        return snapshot

    monkeypatch.setattr(native.NativeBridge, "observe", mutate_after_command_snapshot)
    code, out, err = fw("do", "type", "301", "ns2.example.test", "--no-judge")
    assert "target_changed" in out + err, (code, out, err)
    assert not any(actual.values())


def test_native_form_select_all_rechecks_the_field_before_inserting(world, fw, monkeypatch):
    from tests.test_posture import _ok

    fields, actual, placeholders = _install_nameserver_fields(world, monkeypatch)
    actual[301] = fields[1]["value"] = "old.example.test"
    call_tool = world.call_tool

    async def replace_after_selection(name, args_json):
        if name == "press_key":
            placeholders[301] = "Replacement field"
            await call_tool(name, args_json)
            return _ok()
        return await call_tool(name, args_json)

    monkeypatch.setattr(world, "call_tool", replace_after_selection)
    assert fw("start", "Replace second nameserver", "--app", "Calculator")[0] == 0
    code, out, err = fw("do", "type", "301", "ns2.example.test", "--no-judge")
    assert [name for name, _ in world.tool_calls] == ["press_key"], (code, out, err, world.tool_calls)
    assert actual[301] == "old.example.test"


def test_native_form_partial_placeholder_reads_do_not_prove_unique_identity(world, fw, monkeypatch):
    from jevdual import native

    fields, actual, placeholders = _install_nameserver_fields(world, monkeypatch)
    placeholders[300] = placeholders[301] = "Nameserver 1"
    fields[0]["value"] = fields[1]["value"] = "Nameserver 1"
    ax = native.NativeBridge.ax.fget(None)
    value = ax.value

    def unreadable_peer(element):
        if element == 301:
            raise RuntimeError("unreadable field")
        return value(element)

    ax.value = unreadable_peer
    assert fw("start", "Set first nameserver", "--app", "Calculator")[0] == 0
    code, out, err = fw("do", "type", "300", "ns1.example.test", "--no-judge")
    assert not any(actual.values()), (code, out, err, actual)
    assert "target_ambiguous" in out + err


def test_native_form_truncated_duplicate_labels_require_context_for_every_peer(world, fw, monkeypatch):
    from jevdual import native

    rows, writes, _ = _install_domain_rows(world, monkeypatch)
    world.base["elements"] = [row for row in world.base["elements"] if row not in (rows[0], rows[2])]
    for row in (rows[1], rows[3]):
        row.update(parent_index=0, in_web_content=True, label="M" * 85 + "-same")
    world.base["elements"].append(
        _native_form_element(305, "AXLink", "M" * 85 + "-other", in_web_content=True)
    )

    def section(element):
        if element == 305:
            raise RuntimeError("unreadable AX parent")
        return {301: "example.test", 303: "other.test"}[element]

    ax = SimpleNamespace(
        Frame=lambda x, y, w, h: (x, y, w, h),
        resolve=lambda pid, wid, role, frame: int(frame[0]), semantic_section=section,
    )
    monkeypatch.setattr(native.NativeBridge, "ax", property(lambda _: ax))
    assert fw("start", "Manage example.test", "--app", "Calculator")[0] == 0
    code, out, err = fw("do", "click", "301", "--no-judge")
    assert code == 4 and "target_ambiguous" in err and writes == [], (out, err)


def _native_opaque_controls(world, monkeypatch, role='AXPopUpButton'):
    from jevdual import ax

    rows, backing, clicked = _native_identified_controls(world, monkeypatch)
    for row in rows:
        row['label'] = None
        row['role'] = role
    monkeypatch.setattr(ax, 'resolve', lambda pid, window, role, frame: next(row for row in rows if row['frame']['y'] == frame.y))
    monkeypatch.setattr(ax, 'window_element', lambda pid, window: 'bound-window')
    monkeypatch.setattr(ax, 'control_backing', lambda element, **kwargs: (
        {**backing[element['frame']['y']], 'unnamed': not element.get('label')}
        if backing[element['frame']['y']] is not None else None), raising=False)
    return rows, backing, clicked


@pytest.mark.parametrize('role', ['AXButton', 'AXPopUpButton'])
def test_native_opaque_controls_public_numeric_projection_and_action(world, fw, monkeypatch, role):
    _, _, clicked = _native_opaque_controls(world, monkeypatch, role)
    code, out, err = fw('start', 'Inspect unnamed owned editor controls', '--app', 'Calculator')
    assert code == 0, (out, err)
    saved = {row['id']: row for row in _state(fw)['last_candidates']}
    assert saved[940]['label'] == 'hero-options'
    assert saved[940]['native_control_opaque'] is True
    assert 'opaque identifier; accessible name empty' in out
    code, out, err = fw('do', 'click', '941', '--no-judge')
    assert code == 0 and len(clicked) == 1, (out, err)
    assert clicked[0]['dom_id'] == 'footer-options'


def test_native_deep_control_ancestry_public_projection_still_requires_every_peer(world, fw, monkeypatch):
    import sys

    from jevdual import ax

    actual_backing = ax.control_backing
    rows, _, clicked = _native_opaque_controls(world, monkeypatch)
    window = {'AXRole': 'AXWindow', '_pid': 77}
    page = {'AXRole': 'AXWebArea', 'AXURL': 'https://example.test/editor/a',
            'AXParent': window, '_pid': 77}
    controls = []
    for row, count, identifier in zip(rows, (33, 34), ('hero-options', 'footer-options'), strict=True):
        parent = page
        for _ in range(count - 3):
            parent = {'AXRole': 'AXGroup', 'AXParent': parent, '_pid': 77}
        controls.append({'AXRole': 'AXPopUpButton', 'AXTitle': '', 'AXDescription': '',
                         'AXDOMIdentifier': identifier, 'AXParent': parent, '_pid': 77, 'frame': row['frame']})
    monkeypatch.setattr(ax, 'control_backing', actual_backing)
    monkeypatch.setattr(ax, '_attr', lambda node, name: node.get(name))
    monkeypatch.setattr(ax, 'same_element', lambda left, right: left is right)
    monkeypatch.setattr(ax, 'window_element', lambda pid, wid: window)
    monkeypatch.setattr(ax, 'resolve', lambda pid, wid, role, frame: next(
        control for control in controls if control['frame']['y'] == frame.y))
    monkeypatch.setitem(sys.modules, 'ApplicationServices', SimpleNamespace(
        AXUIElementGetPid=lambda node, out: (0, node['_pid'])))
    code, out, err = fw('start', 'Inspect deeply nested owned controls', '--app', 'Calculator')
    assert code == 0, (out, err)
    saved = {row['id']: row for row in _state(fw)['last_candidates']}
    assert saved[940]['native_dom_id'] == 'hero-options', (out, err)
    assert saved[941]['native_dom_id'] == 'footer-options'
    assert saved[940]['native_control_qualified'] and saved[941]['native_control_qualified']
    controls[1]['AXParent'] = None
    assert fw('look')[0] == 0
    saved = {row['id']: row for row in _state(fw)['last_candidates']}
    assert not any(row['native_control_qualified'] for key, row in saved.items() if key in (940, 941))
    assert all(row['label'] not in ('hero-options', 'footer-options') for row in saved.values())
    assert clicked == [] and world.tool_calls == []


@pytest.mark.parametrize('during', [False, True])
@pytest.mark.parametrize('change', ['dom_id', 'document_url', 'reorder', 'unreadable_peer', 'duplicate_id', 'named'])
def test_native_opaque_controls_refuse_drift(world, fw, monkeypatch, during, change):
    from jevdual.native import NativeBridge

    rows, backing, clicked = _native_opaque_controls(world, monkeypatch)
    assert fw('start', 'Inspect own editor', '--app', 'Calculator')[0] == 0

    def mutate():
        if change == 'reorder': rows[0]['element_index'], rows[1]['element_index'] = 941, 940
        elif change == 'unreadable_peer': backing[430] = None
        elif change == 'duplicate_id': backing[430]['dom_id'] = backing[400]['dom_id']
        elif change == 'document_url': backing[400]['document_url'] = 'https://example.test/other'
        elif change == 'named': rows[0]['label'] = backing[400]['dom_id']
        else: backing[400]['dom_id'] = 'replacement'

    if during:
        original, reads = NativeBridge.observe, [0]

        async def after_preflight(bridge, **kwargs):
            result = await original(bridge, **kwargs)
            reads[0] += 1
            if reads[0] == 1: mutate()
            return result

        monkeypatch.setattr(NativeBridge, 'observe', after_preflight)
    else: mutate()
    code, out, err = fw('do', 'click', '940', '--no-judge')
    assert clicked == [] and any(marker in out + err for marker in ('target_changed', 'target_ambiguous', 'target_missing', 'Nothing dispatched')), (code, out, err)


@pytest.mark.parametrize('failure', ['duplicate', 'named_duplicate', 'disabled_duplicate', 'unreadable', 'missing_frame', 'bound'])
def test_native_opaque_controls_census_refuses_unknown_or_duplicate_backing(world, fw, monkeypatch, failure):
    rows, backing, clicked = _native_opaque_controls(world, monkeypatch)
    if failure in ('duplicate', 'named_duplicate', 'disabled_duplicate'):
        backing[430]['dom_id'] = backing[400]['dom_id']
        if failure == 'named_duplicate': rows[1]['label'] = 'Named peer'
        if failure == 'disabled_duplicate': rows[1]['enabled'] = False
    elif failure == 'unreadable': backing[430] = None
    elif failure == 'missing_frame': rows[1]['frame'] = None
    else:
        for i in range(63):
            world.base['elements'].append({**rows[0], 'element_index': 1000 + i})
    assert fw('start', 'Inspect own editor', '--app', 'Calculator')[0] == 0
    saved = _state(fw)['last_candidates']
    assert not any(row.get('native_control_opaque') for row in saved)
    assert clicked == []


def test_native_opaque_controls_readable_absent_id_peer_and_grant_provenance(world, fw, monkeypatch):
    from dataclasses import replace

    from jevdual.session import SessionState, _element_ref, _target_identity

    _, backing, _ = _native_opaque_controls(world, monkeypatch)
    backing[430]['dom_id'] = ''
    assert fw('start', 'Inspect own editor', '--app', 'Calculator')[0] == 0
    candidate = SessionState.load(fw.session).last_menu().candidate(940)
    assert candidate.native_control_opaque is True
    assert _target_identity(candidate)['native_control_opaque'] is True
    assert _element_ref(None, candidate) != _element_ref(None, replace(candidate, native_control_opaque=None))


def test_public_window_inventory_lists_then_binds_untitled_exact_id(world, fw, monkeypatch, capsys):
    calls = []

    async def windows(inp):
        calls.append(inp.pid)
        assert inp.pid == 77
        return SimpleNamespace(windows=[
            SimpleNamespace(pid=77, window_id=40335, title='Main document'),
            SimpleNamespace(pid=77, window_id=60066, title=None),
            SimpleNamespace(pid=77, window_id=60067, title='')])

    monkeypatch.setattr(world, 'list_windows', windows)
    observations_before = world.n
    assert cli.main(['windows', '--pid', '77']) == 0
    assert world.n == observations_before
    inventory = json.loads(capsys.readouterr().out)
    assert inventory['read_only'] is True and inventory['pid'] == 77
    assert inventory['association_verified'] is False
    panel, = [row for row in inventory['windows'] if row['title'] is None]
    assert panel['window_id'] == 60066
    assert world.tool_calls == [] and world.presses == []
    world.base.update(pid=77, window_id=60066, window_title=None)
    code, out, err = fw('start', 'Navigate own untitled panel', '--app', 'Calculator', '--pid', '77', '--window-id', str(panel['window_id']))
    assert code == 0 and _state(fw)['window_id'] == 60066, (out, err)
    assert calls == [77, 77]


@pytest.mark.parametrize('failure', ['wrong_pid', 'unknown_pid', 'duplicate', 'bad_id', 'bad_title', 'missing_title',
                                     'empty', 'bound', 'timeout', 'driver', 'cleanup'])
def test_public_window_inventory_refuses_without_foreign_titles_or_session_mutation(world, fw, monkeypatch, capsys, failure):
    assert fw('start', 'Keep existing observation', '--app', 'Calculator')[0] == 0
    before = {name: (fw.session / name).read_bytes() for name in ('session.json', 'session.jsonl')}
    calls, cleanups = [], []

    async def windows(inp):
        calls.append(inp.pid)
        assert inp.pid == 77
        if failure == 'timeout': raise TimeoutError('unrelated private title')
        if failure == 'driver': raise RuntimeError('unrelated private title')
        row = SimpleNamespace(pid=77, window_id=60066, title='unrelated private title')
        if failure == 'wrong_pid': row.pid = 88
        if failure == 'unknown_pid': row.pid = None
        if failure == 'bad_id': row.window_id = 0
        if failure == 'bad_title': row.title = object()
        if failure == 'missing_title': del row.title
        rows = [] if failure == 'empty' else [row]
        if failure == 'duplicate': rows.append(row)
        if failure == 'bound': rows *= 257
        return SimpleNamespace(windows=rows)

    async def shutdown():
        cleanups.append(True)
        if failure == 'cleanup': raise RuntimeError('unrelated private title')

    monkeypatch.setattr(world, 'list_windows', windows)
    monkeypatch.setattr(world, 'shutdown', shutdown)
    assert cli.main(['windows', '--pid', '77']) == 4
    captured = capsys.readouterr()
    result = json.loads(captured.out)
    assert result['windows'] == [] and result['error']
    assert 'unrelated private title' not in captured.out + captured.err
    assert calls == [77] and cleanups == [True]
    assert all((fw.session / name).read_bytes() == old for name, old in before.items())
    assert world.tool_calls == [] and world.presses == []


@pytest.mark.parametrize('pid', [None, '0', '-1', '4294967296', 'invalid'])
def test_public_window_inventory_invalid_pid_does_not_create_driver(world, monkeypatch, capsys, pid):
    monkeypatch.setattr(cd.CuaDriver, 'create', lambda **kwargs: pytest.fail('invalid PID created driver'))
    args = ['windows'] + (['--pid', pid] if pid is not None else [])
    assert cli.main(args) == 2
    assert 'PID' in capsys.readouterr().err or pid is None


def test_public_window_inventory_deadline_cancels_read_and_shuts_down(world, monkeypatch, capsys):
    import asyncio

    deadlines, cancelled, cleanups = [], [], []
    timeout = asyncio.timeout

    def short_timeout(seconds):
        deadlines.append(seconds)
        return timeout(0.001 if seconds == 5 else seconds)

    async def windows(inp):
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancelled.append(True)
            raise

    async def shutdown():
        cleanups.append(True)

    monkeypatch.setattr(cli.asyncio, 'timeout', short_timeout)
    monkeypatch.setattr(world, 'list_windows', windows)
    monkeypatch.setattr(world, 'shutdown', shutdown)
    assert cli.main(['windows', '--pid', '77']) == 4
    result = json.loads(capsys.readouterr().out)
    assert result['error'] == 'window_inventory_timeout' and result['windows'] == []
    assert deadlines == [5, 2] and cancelled == [True] and cleanups == [True]


def test_opaque_census_reads_unframed_named_peer_without_action_authority(world, fw, monkeypatch):
    from jevdual import ax

    _, backing, clicked = _native_opaque_controls(world, monkeypatch)
    peer = {'element_index': 942, 'element_token': 'initial:942', 'role': 'AXButton', 'label': 'Hide Tips',
            'enabled': True, 'actions': ['AXPress'], 'in_web_content': True, 'frame': None}
    world.base['elements'].append(peer)
    backing[500] = {'dom_id': '', 'document_url': 'https://example.test/song/a', 'web_area': 'document'}
    resolved = {**peer, 'frame': {'x': 450, 'y': 500, 'w': 40, 'h': 20}}
    monkeypatch.setattr(ax, 'unique_named_control', lambda *args, **kwargs: resolved, raising=False)
    monkeypatch.setattr(ax, 'exact_control_name', lambda element, **kwargs: element.get('label') == kwargs['label'])
    assert fw('start', 'Inspect own editor', '--app', 'Calculator')[0] == 0
    saved = {row['id']: row for row in _state(fw)['last_candidates']}
    assert saved[940]['native_control_opaque'] is True
    assert 942 not in saved  # census proof supplies no action token or candidate
    code, out, err = fw('do', 'click', '941', '--no-judge')
    assert code == 0 and len(clicked) == 1, (out, err)


@pytest.mark.parametrize('failure', ['missing', 'duplicate', 'unreadable', 'bound', 'name_drift', 'document_drift', 'duplicate_id'])
def test_opaque_unframed_named_peer_still_blocks_unknown_or_changed_census(world, fw, monkeypatch, failure):
    from jevdual import ax

    _, backing, clicked = _native_opaque_controls(world, monkeypatch)
    peer = {'element_index': 942, 'element_token': 'initial:942', 'role': 'AXButton', 'label': 'Hide Tips',
            'enabled': True, 'actions': ['AXPress'], 'in_web_content': True, 'frame': None}
    world.base['elements'].append(peer)
    resolved = {**peer, 'frame': {'x': 450, 'y': 500, 'w': 40, 'h': 20}}
    backing[500] = {'dom_id': '', 'document_url': 'https://example.test/song/a', 'web_area': 'document'}
    if failure == 'document_drift': backing[500]['document_url'] = 'https://example.test/song/changed'
    if failure == 'duplicate_id': backing[500]['dom_id'] = backing[400]['dom_id']

    def lookup(*args, **kwargs):
        if failure in ('missing', 'duplicate', 'unreadable', 'bound'):
            raise ax.AXError('census_unreadable', 'no complete unique census proof')
        return resolved

    monkeypatch.setattr(ax, 'unique_named_control', lookup)
    monkeypatch.setattr(ax, 'exact_control_name', lambda element, **kwargs: failure != 'name_drift')
    assert fw('start', 'Inspect own editor', '--app', 'Calculator')[0] == 0
    assert not any(row.get('native_control_opaque') for row in _state(fw)['last_candidates'])
    assert clicked == []


@pytest.mark.parametrize('failure', ['stale_id', 'binding_mismatch', 'observation', 'shutdown'])
def test_failed_replacement_start_preserves_all_existing_session_files(world, fw, monkeypatch, failure):
    assert fw('start', 'Retain previous task', '--app', 'Calculator')[0] == 0
    names = ('session.json', 'session.jsonl', 'carries.json', 'destinations.json', 'grants.json')
    for name in names[2:]: (fw.session / name).write_text('{"previous":true}')
    before = {name: (fw.session / name).read_bytes() for name in names}
    original = world.get_window_state

    async def observe(inp):
        assert all((fw.session / name).read_bytes() == value for name, value in before.items())
        if failure == 'observation': raise RuntimeError('new observation unavailable')
        result = await original(inp)
        if failure == 'binding_mismatch': result['pid'] = 88
        return result

    async def shutdown():
        if failure == 'shutdown': raise RuntimeError('new driver cleanup failed')

    monkeypatch.setattr(world, 'get_window_state', observe)
    monkeypatch.setattr(world, 'shutdown', shutdown)
    code, out, err = fw('start', 'Replacement task', '--app', 'Calculator', '--pid', '77',
                        '--window-id', '99999' if failure == 'stale_id' else '40335')
    assert code != 0, (out, err)
    assert all((fw.session / name).exists() and (fw.session / name).read_bytes() == value for name, value in before.items())
    assert world.tool_calls == [] and world.presses == []


def test_successful_replacement_start_publishes_new_binding_without_old_authority(world, fw, monkeypatch):
    world.base.update(pid=77, window_id=40335, app_name='Calculator')
    assert fw('start', 'Old task', '--app', 'Calculator')[0] == 0
    names = ('session.json', 'session.jsonl', 'carries.json', 'destinations.json', 'grants.json')
    for name in names[2:]: (fw.session / name).write_text('{"previous":true}')
    before = {name: (fw.session / name).read_bytes() for name in names}
    original = world.get_window_state

    async def observe(inp):
        assert all((fw.session / name).read_bytes() == value for name, value in before.items())
        return await original(inp)

    monkeypatch.setattr(world, 'get_window_state', observe)
    code, out, err = fw('start', 'New task', '--app', 'Calculator', '--pid', '77', '--window-id', '40335')
    assert code == 0, (out, err)
    state = _state(fw)
    assert state['dir'] == str(fw.session) and state['task'] == 'New task'
    assert state['pid'] == 77 and state['window_id'] == 40335
    assert all(not (fw.session / name).exists() for name in names[2:])
    assert 'Old task' not in (fw.session / 'session.jsonl').read_text()
    assert '.footwork-start-' not in out + (fw.session / 'session.json').read_text()
    assert not list(fw.session.parent.glob('.footwork-start-*'))


def test_replacement_publication_failure_rolls_back_old_session_without_error_log_mutation(world, fw, monkeypatch):
    from jevdual import session

    assert fw('start', 'Old task', '--app', 'Calculator')[0] == 0
    names = ('session.json', 'session.jsonl', 'carries.json', 'destinations.json', 'grants.json')
    for name in names[2:]: (fw.session / name).write_text('{"previous":true}')
    before = {name: (fw.session / name).read_bytes() for name in names}
    replace = session.os.replace

    def fail_publish(source, destination):
        if str(source).endswith('session.jsonl') and 'previous' not in str(source) and Path(destination) == fw.session / 'session.jsonl':
            raise OSError('publication unavailable')
        return replace(source, destination)

    from pathlib import Path

    monkeypatch.setattr(session.os, 'replace', fail_publish)
    assert fw('start', 'New task', '--app', 'Calculator')[0] == 7
    assert all((fw.session / name).read_bytes() == value for name, value in before.items())


def test_browser_replacement_start_retains_real_directory_tab_and_screenshots(world, fw, monkeypatch):
    from pathlib import Path

    from jevdual import browser_driver, browser_target, session
    from jevdual.native import NativeBridge

    # The owned Chrome's page catalogue (origin/main browser_target), as main's browser start tests supply it.
    monkeypatch.setattr(browser_target, '_catalog', lambda pid: (
        {'pid': pid, 'incarnation': 1.0}, [{'type': 'page', 'id': 'page-1', 'url': 'app://Calculator'}]))
    assert fw('start', 'Old native task', '--app', 'Calculator')[0] == 0
    old_image = fw.session / 'screenshots' / 'obs-000-1234.png'
    old_image.write_bytes(b'previous screenshot')
    monkeypatch.setattr(session.time, 'time', lambda: 1234)
    original = world.get_window_state

    async def capture(inp):
        assert _state(fw)['task'] == 'Old native task'
        if inp.screenshot_out_file:  # main's page-identity read observes once without a screenshot
            Path(inp.screenshot_out_file).write_bytes(b'new screenshot')
        return await original(inp)

    async def browser(url, policy, page_accessibility=False):
        bridge = NativeBridge(world, 77, 40335)
        bridge.tab_id = 'owned-browser-tab'
        return world, bridge

    monkeypatch.setattr(world, 'get_window_state', capture)
    monkeypatch.setattr(browser_driver, 'bind_footwork_chrome', browser)
    code, out, err = fw('start', 'New browser task', '--browser')
    assert code == 0, (out, err)
    state = _state(fw)
    assert state['mode'] == 'browser' and state['browser_tab'] == 'owned-browser-tab'
    assert state['dir'] == str(fw.session)
    assert old_image.read_bytes() == b'previous screenshot'
    assert any(image.read_bytes() == b'new screenshot' for image in old_image.parent.iterdir())
    assert '.footwork-start-' not in out + (fw.session / 'session.json').read_text() + (fw.session / 'session.jsonl').read_text()


@pytest.mark.parametrize('durable', [False, True])
@pytest.mark.parametrize('failure', ['closed_window', 'generic_read_failure', 'not_sent'])
def test_post_action_observation_failure_retains_pending_exact_binding_without_retry(world, fw, monkeypatch, tmp_path, failure, durable):
    from jevdual.native import NativeBridge, NativeBridgeError

    authority = _durable_start(fw, monkeypatch, tmp_path) if durable else None
    if not durable:
        assert fw('start', 'Act once then reconcile the bound window', '--app', 'Calculator')[0] == 0
    before = _state(fw)
    failed, decision = [False], []
    original_read, original_act = world.get_window_state, NativeBridge.act

    async def read(inp):
        if failed[0]:
            if failure == 'closed_window': raise NativeBridgeError('window_missing', 'the exact modal is gone')
            raise RuntimeError('private driver observation detail')
        return await original_read(inp)

    async def act(bridge, nm, op, target, text=None, **kwargs):
        decision.append(_state(fw))
        if failure == 'not_sent':
            result = bridge._not_sent(op, target, 'All Clear', 'test_refusal', 'input withheld', 'background')
        else:
            result = await original_act(bridge, nm, op, target, text, **kwargs)
        failed[0] = True
        return result

    monkeypatch.setattr(world, 'get_window_state', read)
    monkeypatch.setattr(NativeBridge, 'act', act)
    args = ('do', 'click', 'All Clear', '--no-judge', *(['--token', 'once-before-unavailable'] if durable else []))
    code, out, err = fw(*args)
    assert code == 6 and 'post-action observation unavailable' in out, (out, err)
    assert 'pending action retained' in out and 'Do not retry' in out
    assert 'footwork windows --pid 77' in out and 'fresh session' in out
    assert 'private driver observation detail' not in out + err
    state = _state(fw)
    assert state['pid'] == before['pid'] and state['window_id'] == before['window_id']
    assert state['last_snapshot'] == decision[0]['last_snapshot']
    assert state['pending']['dispatched'] is (failure != 'not_sent')
    assert state['pending']['driver_effect'] == ('not sent' if failure == 'not_sent' else 'confirmed')
    assert world.presses == ([] if failure == 'not_sent' else ['All Clear'])
    records = [json.loads(line) for line in (fw.session / 'session.jsonl').read_text().splitlines()]
    assert not any(record['kind'] == 'receipt' for record in records)
    assert records[-1]['kind'] == 'post_action_observation_unavailable'
    retained = next(record for record in records if record['kind'] == 'do')
    assert all(retained[key] == value for key, value in state['pending'].items())
    if durable:
        from jevdual.session_operations import SessionOperations

        with SessionOperations(authority) as operations:
            operation, = operations.status()
            authoritative = operations.receipt(operation)
            assert authoritative['projection']['dispatched'] == state['pending']['dispatched']
        assert fw(*args)[0] == 0  # replay uses retained execution, without any driver read or input
        assert world.presses == ([] if failure == 'not_sent' else ['All Clear'])
        with SessionOperations(authority) as operations:
            operation, = operations.status()
            assert operations.receipt(operation) == authoritative


@pytest.mark.parametrize('private_fields', [False, True])
def test_public_foreground_intent_refusal_keeps_sanitized_diagnostic_without_input(world, fw, monkeypatch, private_fields):
    _, attempts = _foreground_popup_fixture(world, monkeypatch)
    original = world.call_tool
    private = 'PRIVATE_TOOL_DETAIL_DO_NOT_RETAIN'

    async def call(name, encoded):
        if name != 'bring_to_front': return await original(name, encoded)
        args = json.loads(encoded)
        world.tool_calls.append((name, args))
        record = {'code': private if private_fields else 'bring_to_front_exact_window_unverified',
                  'status': private if private_fields else 'partial', 'request_accepted': True,
                  'pid': 77, 'window_id': 40335,
                  'exact_window_effect': {'verified': False, 'focused': False, 'secret': private},
                  'observed': {'frontmost_pid': 88, 'focused_window_id': 999, 'title': private},
                  'private': private}
        return SimpleNamespace(action=SimpleNamespace(effect='refused', summary=private,
                               error=SimpleNamespace(code=private, message=private)),
                               is_error=True, error_code=record['code'], text=private,
                               structured_json=json.dumps(record))

    monkeypatch.setattr(world, 'call_tool', call)
    assert fw('start', 'Open owned menu', '--app', 'Calculator', '--mode', 'foreground_permitted')[0] == 0
    code, out, err = fw('do', 'click', 'More actions', '--click-delivery', 'foreground', '--authorize', 'More actions')
    assert code == 0 and not attempts and world.presses == [], (out, err)
    assert [name for name, _ in world.tool_calls] == ['bring_to_front']
    log = (fw.session / 'session.jsonl').read_text()
    records = [json.loads(line) for line in log.splitlines()]
    action = next(record for record in records if record['kind'] == 'do')
    proof = action['native_readback']['foreground_intent']
    assert proof['code'] == ('unrecognized' if private_fields else 'bring_to_front_exact_window_unverified')
    assert proof['status'] == ('unrecognized' if private_fields else 'partial')
    assert proof['request_accepted'] is True and proof['action_effect'] == 'refused'
    assert proof['observed']['frontmost_pid_matches_requested'] is False
    assert proof['observed']['focused_window_id_matches_requested'] is False
    assert proof['exact_window_effect']['verified'] is False
    assert private not in log + out + err
    assert action['dispatched'] is False


def test_changed_bound_window_is_unavailable_before_any_input(world, fw):
    code, out, error = fw("start", "Keep the original window", "--app", "Calculator")
    assert code == 0, error
    target = _id(out, "7")
    world.window_id += 1
    code, _, error = fw("do", "click", str(target), "--no-judge")
    assert code == 7 and "target_changed" in error
    assert world.presses == []


async def test_capability_respects_another_operator_app_reservation(text_capability, monkeypatch):
    from jevdual.coordination import CoordinationError, Coordinator, app_resource

    world, tools = text_capability
    observation = await tools.call("bind", {"name": "destination"})
    target = _append_target(observation)["target"]
    original = Coordinator.claim
    monkeypatch.setattr(Coordinator, "claim", lambda self, *args, **kwargs:
                        original(self, *args, **{**kwargs, "timeout": 0}))
    store = Coordinator()
    async with store.claim("film", [app_resource("TextEdit")]) as claim:
        reservation = store.reserve(claim, claim.resources)
    try:
        with pytest.raises(CoordinationError, match="busy"):
            await tools.call("act", {"target": target, "text": "must wait"})
        assert world.writes == []
    finally:
        store.revoke(reservation)


def test_reserved_native_session_can_observe_while_competing_subject_waits(world, fw, monkeypatch):
    """The public next-command boundary must not wait on its own reservation's waiter."""
    import asyncio
    import threading
    import time

    from jevdual.coordination import CoordinationError, Coordinator, app_resource

    assert fw('start', 'Keep owned calculation available', '--app', 'Calculator')[0] == 0
    code, out, error = fw('control', 'reserve')
    assert code == 0, error
    reservation = json.loads(out)['token']
    store = Coordinator()
    original = Coordinator.claim
    monkeypatch.setattr(Coordinator, 'claim', lambda self, *args, **kwargs:
                        original(self, *args, **{**kwargs, 'timeout': .2}))
    entered = []

    def compete():
        async def run():
            try:
                async with original(store, 'competing observer', [app_resource('Calculator')], timeout=3):
                    entered.append(True)
            except CoordinationError:
                pass
        asyncio.run(run())

    thread = threading.Thread(target=compete)
    thread.start()
    waiter = None
    try:
        for _ in range(100):
            waiter = next((r for r in store.status()['requests']
                           if r['owner'] == 'competing observer' and r['state'] == 'waiting'), None)
            if waiter:
                break
            time.sleep(.01)
        assert waiter is not None, 'competing waiter must be established before the owner command'
        code, _, error = fw('look')
        assert code == 0, error
        assert not entered, 'the competitor must remain excluded while the take owns its subject'
        assert any(r['token'] == waiter['token'] and r['state'] == 'waiting'
                   for r in store.status()['requests'])
    finally:
        if waiter:
            store.revoke(waiter['token'])
        thread.join(4)
        store.revoke(reservation)
    assert not thread.is_alive()


@pytest.mark.usefixtures("mac_filmed_contract")
def test_filmed_point_retains_failed_gap_without_delivering_a_late_event(world, fw, monkeypatch):
    """A recorded stall must identify its failed interval, not only earlier successful gaps."""
    from jevdual import ax, drag

    from tests.test_filmed_session import CONTENT, WINDOW, Clock, Poster

    class StalledClock(Clock):
        def sleep_until(self, t):
            self.t = max(self.t, t) + .2

    Poster.events, Poster.pointer = [], (600., 400.)
    monkeypatch.setattr(drag, 'QuartzPoster', Poster)
    monkeypatch.setattr(drag, 'MonotonicClock', StalledClock)
    monkeypatch.setattr(ax, 'window_element', lambda pid, wid: object())
    monkeypatch.setattr(ax, 'frame_of', lambda element: ax.Frame(*WINDOW))
    monkeypatch.setattr(ax, 'web_area_frame', lambda element: ax.Frame(*CONTENT))
    monkeypatch.setattr(ax, 'labelled', lambda element, label:
                        [('AXButton', 'Owned target', ax.Frame(440, 400, 30, 30))])
    assert fw('start', 'Film only owned target', '--app', 'Calculator', '--mode', 'exclusive_desktop',
              '--pointer-motion', 'filmed')[0] == 0
    code, _, error = fw('point', 'Owned target')
    assert code == 4 and 'playback_stall' in error
    record = _state(fw)['filmed']['gestures'][-1]
    assert record['stall_gap_ms'] >= 200
    assert record['max_gap_ms'] == 0 and record['posted'] == 0
    assert Poster.events == [] and world.presses == []


@pytest.mark.usefixtures("mac_filmed_contract")
def test_filmed_point_waits_for_delayed_native_delivery_before_claiming_arrival(world, fw, monkeypatch):
    """Public point must not classify our queued move as foreign or save an undelivered endpoint."""
    from jevdual import ax, drag

    from tests.test_filmed_session import CONTENT, WINDOW
    from tests.test_pointer_delivery import Clock, DelayedPoster

    clock = Clock()
    poster = DelayedPoster(clock)
    poster.pointer = (600., 400.)
    monkeypatch.setattr(drag, 'QuartzPoster', lambda: poster)
    monkeypatch.setattr(drag, 'MonotonicClock', lambda: clock)
    monkeypatch.setattr(ax, 'window_element', lambda pid, wid: object())
    monkeypatch.setattr(ax, 'frame_of', lambda element: ax.Frame(*WINDOW))
    monkeypatch.setattr(ax, 'web_area_frame', lambda element: ax.Frame(*CONTENT))
    monkeypatch.setattr(ax, 'labelled', lambda element, label:
                        [('AXButton', 'Owned target', ax.Frame(440, 400, 30, 30))])
    assert fw('start', 'Film only owned target', '--app', 'Calculator', '--mode', 'exclusive_desktop',
              '--pointer-motion', 'filmed')[0] == 0
    code, _, error = fw('point', 'Owned target')
    assert code == 0, error
    record = _state(fw)['filmed']
    assert record['take_ended'] is None
    assert record['last_pointer'] == [455., 415.]
    assert poster.location() == (455., 415.) and poster.max_pending == 1
    assert record['gestures'][-1]['outcome'] == 'arrived'
    assert world.presses == []


def _fullscreen_world(world, monkeypatch):
    """Unlabelled title-bar controls; real AX qualification, synthetic OS boundary."""
    import sys

    from jevdual import ax

    world.base['pid'] = 77
    win = {'AXRole': 'AXWindow', '_pid': 77, '_hash': 100,
           'AXFullScreen': False, 'AXChildren': []}
    nodes = []
    for idx, subrole in ((980, 'AXCloseButton'), (981, 'AXFullScreenButton'), (982, 'AXMinimizeButton')):
        frame = ax.Frame(20 + (idx - 980) * 23, 30, 16, 16)
        node = {'AXRole': 'AXButton', 'AXSubrole': subrole, 'AXEnabled': True,
                'AXParent': win, 'AXWindow': win, '_pid': 77, '_hash': idx,
                '_actions': ['AXPress'], '_frame': frame}
        nodes.append(node)
        world.base['elements'].append({'element_index': idx, 'role': 'AXButton', 'label': None,
            'enabled': True, 'parent_index': 0, 'actions': ['AXPress'],
            'frame': dict(zip(('x', 'y', 'w', 'h'), (frame.x, frame.y, frame.w, frame.h)))})
    win['AXChildren'] = nodes
    win['AXFullScreenButton'] = nodes[1]
    monkeypatch.setattr(ax, 'window_element', lambda pid, wid: win if (pid, wid) == (77, 40335) else None)
    monkeypatch.setattr(ax, '_attr', lambda el, key: el.get(key) if isinstance(el, dict) else None)
    monkeypatch.setattr(ax, 'frame_of', lambda el: el.get('_frame'))
    monkeypatch.setattr(ax, 'same_element', lambda left, right: left is right)
    monkeypatch.setitem(sys.modules, 'ApplicationServices', SimpleNamespace(
        AXUIElementGetPid=lambda el, _: (0, el['_pid']),
        AXUIElementCopyAttributeValue=lambda el, key, _: (
            el.get('_errors', {}).get(key, 0 if key in el else -25212), el.get(key)),
        AXUIElementCopyActionNames=lambda el, _: (0, el['_actions']),
    ))
    monkeypatch.setitem(sys.modules, 'CoreFoundation', SimpleNamespace(CFHash=lambda el: el['_hash']))
    return win, nodes


def test_native_fullscreen_public_cli_offers_only_qualified_window_control(world, fw, monkeypatch):
    _fullscreen_world(world, monkeypatch)
    code, out, err = fw('start', 'Prepare window fullscreen', '--app', 'Calculator')
    assert code == 0, (out, err)
    code, out, err = fw('look')
    assert code == 0, (out, err)
    saved = {row['id']: row for row in _state(fw)['last_candidates']}
    assert 980 not in saved and 982 not in saved
    assert saved[-2]['label'] == 'Enter Full Screen'


def _fullscreen_actions(world, monkeypatch, *, transition=True):
    from jevdual import ax, posture

    from tests.test_posture import Activity
    win, nodes = _fullscreen_world(world, monkeypatch)
    win['_frame'] = ax.Frame(0, 0, 1200, 905)
    monkeypatch.setattr(posture, 'MacActivity', lambda: Activity(idle=60, fronts=(77,)))
    monkeypatch.setattr(ax, 'raise_window', lambda *a: None)
    monkeypatch.setattr(ax, 'focused_window_id', lambda pid: 40335)
    attempts = []

    def press(element, action):
        assert element is nodes[1] and action == 'AXPress'
        attempts.append((element, action))
        if transition:
            win['AXFullScreen'] = not win['AXFullScreen']
            win['_frame'] = ax.Frame(0, 0, 1512, 982)
        return 0

    import sys
    monkeypatch.setattr(sys.modules['ApplicationServices'], 'AXUIElementPerformAction', press, raising=False)

    async def sdk_click(inp):
        raise AssertionError('fullscreen must never dispatch an SDK token')
    monkeypatch.setattr(world, 'click', sdk_click)
    return win, nodes, attempts


def test_native_fullscreen_public_cli_persists_identity_and_reads_effect(world, fw, monkeypatch):
    win, _, attempts = _fullscreen_actions(world, monkeypatch)
    assert fw('start', 'Prepare fullscreen', '--app', 'Calculator', '--mode', 'exclusive_desktop')[0] == 0
    from jevdual.session import SessionState
    before = SessionState.load(fw.session).last_menu().candidate(-2).native_window_control
    assert before == {'pid': 77, 'window_id': 40335, 'window_hash': 100, 'button_hash': 981,
                      'subrole': 'AXFullScreenButton', 'fullscreen': False}
    code, out, err = fw('do', 'click', '-2')
    assert code == 0 and len(attempts) == 1 and win['AXFullScreen'], (out, err)
    records = [json.loads(line) for line in (fw.session / 'session.jsonl').read_text().splitlines()]
    receipt = next(row for row in records if row['kind'] == 'receipt')
    assert receipt['action']['native_readback']['transition_observed'] is True
    assert receipt['action']['native_readback']['after']['bounds']['w'] == 1512
    assert 'Exit Full Screen' in out


@pytest.mark.parametrize('mutation', ['pid', 'window', 'duplicate', 'missing', 'disabled', 'replaced', 'state',
                                      'no_press', 'wrong_parent', 'window_replaced', 'sdk_pid', 'sdk_window'])
def test_native_fullscreen_public_cli_refuses_changed_control_without_input(world, fw, monkeypatch, mutation):
    win, nodes, attempts = _fullscreen_actions(world, monkeypatch)
    assert fw('start', 'Prepare fullscreen', '--app', 'Calculator', '--mode', 'exclusive_desktop')[0] == 0
    if mutation == 'pid': nodes[1]['_pid'] = 88
    elif mutation == 'window': win['_pid'] = 88
    elif mutation == 'duplicate': nodes.append(dict(nodes[1]))
    elif mutation == 'missing': win['AXFullScreenButton'] = None
    elif mutation == 'disabled': nodes[1]['AXEnabled'] = False
    elif mutation == 'replaced': nodes[1]['_hash'] = 999
    elif mutation == 'state': win['AXFullScreen'] = True
    elif mutation == 'no_press': nodes[1]['_actions'] = []
    elif mutation == 'wrong_parent': nodes[1]['AXParent'] = {}
    elif mutation == 'window_replaced': win['_hash'] = 200
    elif mutation == 'sdk_pid': world.base['pid'] = 88
    elif mutation == 'sdk_window': world.base['window_id'] = 999
    code, out, err = fw('do', 'click', '-2')
    assert not attempts and not world.tool_calls, (mutation, code, out, err)
    assert code != 0 or 'not dispatched' in out + err or 'refused' in out + err


def test_native_fullscreen_ack_without_transition_stays_unverified(world, fw, monkeypatch):
    _, _, attempts = _fullscreen_actions(world, monkeypatch, transition=False)
    assert fw('start', 'Prepare fullscreen', '--app', 'Calculator', '--mode', 'exclusive_desktop')[0] == 0
    code, out, err = fw('do', 'click', '-2')
    assert code == 0 and len(attempts) == 1, (out, err)
    records = [json.loads(line) for line in (fw.session / 'session.jsonl').read_text().splitlines()]
    receipt = next(row for row in records if row['kind'] == 'receipt')
    assert receipt['action']['native_readback']['transition_observed'] is False
    assert receipt['action']['driver_effect'] == 'unverifiable'
    assert receipt['effect'] != 'confirmed'


@pytest.mark.parametrize('mutation', ['replace_same_hash', 'state', 'missing', 'lost_key'])
def test_native_fullscreen_requalifies_after_foreground_before_ax_press(world, fw, monkeypatch, mutation):
    from jevdual import ax
    win, nodes, attempts = _fullscreen_actions(world, monkeypatch)
    assert fw('start', 'Prepare fullscreen', '--app', 'Calculator', '--mode', 'exclusive_desktop')[0] == 0

    def raise_window(*args):
        if mutation == 'replace_same_hash':
            nodes[1] = dict(nodes[1])
            win['AXFullScreenButton'] = nodes[1]
        elif mutation == 'state': win['AXFullScreen'] = True
        elif mutation == 'missing': win['AXFullScreenButton'] = None
        elif mutation == 'lost_key': monkeypatch.setattr(ax, 'focused_window_id', lambda pid: 999)
    monkeypatch.setattr(ax, 'raise_window', raise_window)
    code, out, err = fw('do', 'click', '-2')
    assert not attempts, (code, out, err)
    assert 'target_changed' in out + err or 'not_key' in out + err
    assert [name for name, _ in world.tool_calls] == ['bring_to_front']


def test_native_fullscreen_label_does_not_rebind_replacement_since_look(world, fw, monkeypatch):
    _, nodes, attempts = _fullscreen_actions(world, monkeypatch)
    assert fw('start', 'Prepare fullscreen', '--app', 'Calculator', '--mode', 'exclusive_desktop')[0] == 0
    nodes[1]['_hash'] = 999
    code, out, err = fw('do', 'click', 'Enter Full Screen')
    assert code == 4 and not attempts and not world.tool_calls, (out, err)


def test_native_fullscreen_requires_foreground_posture_without_fallback(world, fw, monkeypatch):
    _, _, attempts = _fullscreen_actions(world, monkeypatch)
    assert fw('start', 'Observe fullscreen', '--app', 'Calculator')[0] == 0
    code, out, err = fw('do', 'click', '-2')
    assert not attempts and not world.tool_calls and 'requires_foreground' in out + err, (code, out, err)


def test_native_fullscreen_missing_state_never_becomes_actionable(world, fw, monkeypatch):
    win, _, attempts = _fullscreen_actions(world, monkeypatch)
    assert fw('start', 'Prepare fullscreen', '--app', 'Calculator', '--mode', 'exclusive_desktop')[0] == 0
    win['AXFullScreen'] = None
    code, out, err = fw('do', 'click', '-2')
    assert not attempts and not world.tool_calls, (code, out, err)


def test_native_fullscreen_unreadable_post_effect_never_confirms_or_retries(world, fw, monkeypatch):
    from jevdual import ax
    _, _, attempts = _fullscreen_actions(world, monkeypatch)
    assert fw('start', 'Prepare fullscreen', '--app', 'Calculator', '--mode', 'exclusive_desktop')[0] == 0
    def unreadable(*args):
        raise ax.AXError('window_missing', 'window changed during transition')
    monkeypatch.setattr(ax, 'fullscreen_readback', unreadable)
    code, out, err = fw('do', 'click', '-2')
    records = [json.loads(line) for line in (fw.session / 'session.jsonl').read_text().splitlines()]
    receipt = next(row for row in records if row['kind'] == 'receipt')
    assert code == 0 and len(attempts) == 1, (out, err)
    assert receipt['action']['driver_effect'] == 'unverifiable'
    assert receipt['effect'] != 'confirmed'


def test_native_fullscreen_snapshot_geometry_swap_never_clicks_cached_close(world, fw, monkeypatch):
    _, nodes, _ = _fullscreen_actions(world, monkeypatch)
    frames = [nodes[0]['_frame'], nodes[1]['_frame']]
    original = world.get_window_state
    cached_dispatch = []

    async def snapshot(inp):
        nodes[0]['_frame'], nodes[1]['_frame'] = frames
        result = await original(inp)
        nodes[0]['_frame'], nodes[1]['_frame'] = frames[::-1]
        return result

    async def click(inp):
        cached_dispatch.append(inp.position.element_token)
        raise RuntimeError('synthetic cached Close token must not dispatch')

    monkeypatch.setattr(world, 'get_window_state', snapshot)
    monkeypatch.setattr(world, 'click', click)
    assert fw('start', 'Prepare fullscreen', '--app', 'Calculator', '--mode', 'exclusive_desktop')[0] == 0
    offered = [c for c in _state(fw)['last_candidates'] if c.get('native_window_control')]
    if offered:
        fw('do', 'click', str(offered[0]['id']))
    assert not cached_dispatch


def test_native_fullscreen_unreadable_peer_census_never_dispatches(world, fw, monkeypatch):
    from jevdual import ax
    win, nodes, attempts = _fullscreen_actions(world, monkeypatch)
    original = ax._attr
    peer = {**nodes[1], '_hash': 999, '_frame': ax.Frame(200, 30, 16, 16), '_errors': {'AXSubrole': -25204}}
    nodes.append(peer)
    monkeypatch.setattr(ax, '_attr', lambda el, key: None if el is peer and key == 'AXSubrole' else original(el, key))
    assert fw('start', 'Prepare fullscreen', '--app', 'Calculator', '--mode', 'exclusive_desktop')[0] == 0
    offered = [c for c in _state(fw)['last_candidates'] if c.get('native_window_control')]
    if offered:
        fw('do', 'click', str(offered[0]['id']))
    assert not offered and not attempts and not win['AXFullScreen']


def test_native_fullscreen_ordinary_success_receipt_confirms_state_only(world, fw, monkeypatch):
    _fullscreen_actions(world, monkeypatch)
    assert fw('start', 'Prepare fullscreen', '--app', 'Calculator', '--mode', 'exclusive_desktop')[0] == 0
    offered = next(c for c in _state(fw)['last_candidates'] if c.get('native_window_control'))
    assert fw('do', 'click', str(offered['id']))[0] == 0
    receipt = next(json.loads(line) for line in (fw.session / 'session.jsonl').read_text().splitlines()
                   if json.loads(line)['kind'] == 'receipt')
    assert receipt['action']['native_readback']['transition_observed'] is True
    assert receipt['effect'] == 'confirmed'


def test_native_fullscreen_cached_close_id_is_not_an_action_target(world, fw, monkeypatch):
    _, nodes, attempts = _fullscreen_actions(world, monkeypatch)
    original = world.get_window_state
    frames = [nodes[0]['_frame'], nodes[1]['_frame']]
    async def snapshot(inp):
        nodes[0]['_frame'], nodes[1]['_frame'] = frames
        result = await original(inp)
        nodes[0]['_frame'], nodes[1]['_frame'] = frames[::-1]
        return result
    monkeypatch.setattr(world, 'get_window_state', snapshot)
    assert fw('start', 'Prepare fullscreen', '--app', 'Calculator', '--mode', 'exclusive_desktop')[0] == 0
    assert all(c['id'] not in (980, 981, 982) for c in _state(fw)['last_candidates'])
    code, out, err = fw('do', 'click', '980')
    assert code == 4 and not attempts and not world.tool_calls, (out, err)


@pytest.mark.parametrize('error, admitted', [(-25204, False), (-25205, True), (-25212, True)])
def test_native_fullscreen_census_preserves_unsupported_vs_error(world, fw, monkeypatch, error, admitted):
    from jevdual import ax
    _, nodes, attempts = _fullscreen_actions(world, monkeypatch)
    nodes.append({'AXRole': 'AXButton', '_errors': {'AXSubrole': error},
                  '_frame': ax.Frame(200, 30, 16, 16)})
    assert fw('start', 'Prepare fullscreen', '--app', 'Calculator', '--mode', 'exclusive_desktop')[0] == 0
    offered = [c for c in _state(fw)['last_candidates'] if c.get('native_window_control')]
    assert bool(offered) is admitted
    if admitted:
        assert fw('do', 'click', '-2')[0] == 0
    assert len(attempts) == int(admitted)


def test_native_fullscreen_final_state_recheck_refuses_late_observed_drift(world, fw, monkeypatch):
    from jevdual import ax
    win, _, attempts = _fullscreen_actions(world, monkeypatch)
    assert fw('start', 'Prepare fullscreen', '--app', 'Calculator', '--mode', 'exclusive_desktop')[0] == 0
    original = ax.press_fullscreen
    def press(*args, check_ready, **kwargs):
        def ready():
            check_ready()
            win['AXFullScreen'] = True
        return original(*args, check_ready=ready, **kwargs)
    monkeypatch.setattr(ax, 'press_fullscreen', press)
    code, out, err = fw('do', 'click', '-2')
    assert not attempts and 'fullscreen_changed' in out + err, (code, out, err)


def test_native_fullscreen_app_side_race_keeps_observed_outcome_unverified(world, fw, monkeypatch):
    import sys
    win, _, attempts = _fullscreen_actions(world, monkeypatch)
    original = sys.modules['ApplicationServices'].AXUIElementPerformAction
    def race(element, action):
        win['AXFullScreen'] = True  # external app changes after final read, before handling press
        return original(element, action)
    monkeypatch.setattr(sys.modules['ApplicationServices'], 'AXUIElementPerformAction', race)
    assert fw('start', 'Prepare fullscreen', '--app', 'Calculator', '--mode', 'exclusive_desktop')[0] == 0
    code, out, err = fw('do', 'click', '-2')
    receipt = next(json.loads(line) for line in (fw.session / 'session.jsonl').read_text().splitlines()
                   if json.loads(line)['kind'] == 'receipt')
    assert code == 0 and len(attempts) == 1 and not win['AXFullScreen'], (out, err)
    assert receipt['effect'] == 'unverifiable'
    assert receipt['action']['native_readback']['transition_observed'] is False


@pytest.mark.parametrize('transition', [True, False])
def test_native_fullscreen_durable_success_receipt_and_replay(world, fw, monkeypatch, tmp_path, transition):
    from jevdual.session import SessionState
    _, _, attempts = _fullscreen_actions(world, monkeypatch, transition=transition)
    _durable_start(fw, monkeypatch, tmp_path)
    state = SessionState.load(fw.session)
    state.posture = 'exclusive_desktop'
    state.save()
    words = ['do', 'click', '-2', '--token', 'fullscreen-once']
    code, out, err = fw(*words)
    assert code == 0, (out, err)
    receipt = next(json.loads(line) for line in (fw.session / 'session.jsonl').read_text().splitlines()
                   if json.loads(line)['kind'] == 'receipt')
    assert receipt['effect'] == ('confirmed' if transition else 'unverifiable')
    assert receipt['action']['execution_receipt']['producer']['delivery_basis'] == 'ax_fullscreen_state_readback'
    assert fw(*words)[0] == 0
    assert len(attempts) == 1


def test_native_fullscreen_same_hash_between_commands_requalifies_semantics(world, fw, monkeypatch):
    win, nodes, attempts = _fullscreen_actions(world, monkeypatch)
    assert fw('start', 'Prepare fullscreen', '--app', 'Calculator', '--mode', 'exclusive_desktop')[0] == 0
    nodes[1] = dict(nodes[1])  # same logical action, but not proven cross-process object continuity
    win['AXFullScreenButton'] = nodes[1]
    code, out, err = fw('do', 'click', '-2')
    assert code == 0 and len(attempts) == 1, (out, err)


@pytest.mark.parametrize('words', [('click', 'Full'), ('click', 'Enter'), ('click', 'screen'), ('click', '-2', 'extra'),
                                  ('drag', '-2', 'All Clear'), ('drag', 'All Clear', '-2')])
def test_native_fullscreen_only_exact_operator_click(world, fw, monkeypatch, words):
    _, _, attempts = _fullscreen_actions(world, monkeypatch)
    assert fw('start', 'Prepare fullscreen', '--app', 'Calculator', '--mode', 'exclusive_desktop')[0] == 0
    code, out, err = fw('do', *words)
    assert code != 0 and not attempts and not world.tool_calls, (out, err)


@pytest.mark.asyncio
async def test_native_fullscreen_agent_bridge_cannot_offer_or_dispatch(world, monkeypatch):
    from jevdual.native import NativeBridge, NativeBridgeError
    _, _, attempts = _fullscreen_actions(world, monkeypatch)
    agent_bridge = NativeBridge(world, 77, 40335)
    menu = await agent_bridge.observe()
    assert menu.menu.candidate(-2) is None
    operator_bridge = NativeBridge(world, 77, 40335, window_controls=True)
    menu = await operator_bridge.observe()
    assert menu.menu.candidate(-2) is not None and menu.token(-2) is None
    with pytest.raises(NativeBridgeError, match='explicit operator'):
        await operator_bridge.act(menu, 'click', -2)
    assert not attempts and not world.tool_calls


def test_native_fullscreen_system1_never_sees_window_action(world, fw, monkeypatch):
    _fullscreen_actions(world, monkeypatch)
    assert fw('start', 'Prepare fullscreen', '--app', 'Calculator')[0] == 0
    original = _Policy.decide
    async def decide(self, menu, context):
        assert not any(c.native_window_control for c in menu.candidates)
        return await original(self, menu, context)
    monkeypatch.setattr(_Policy, 'decide', decide)
    monkeypatch.setattr(_Policy, 'script', ['All Clear'])
    code, out, err = fw('s1')
    assert code == 0, (out, err)


def test_native_fullscreen_durable_unacknowledged_press_retains_unknown(world, fw, monkeypatch, tmp_path):
    import sys

    from jevdual.session import SessionState
    _, _, attempts = _fullscreen_actions(world, monkeypatch)
    original = sys.modules['ApplicationServices'].AXUIElementPerformAction
    def refused_reply(element, action):
        original(element, action)  # app changed, but the response cannot acknowledge delivery
        return -25204
    monkeypatch.setattr(sys.modules['ApplicationServices'], 'AXUIElementPerformAction', refused_reply)
    _durable_start(fw, monkeypatch, tmp_path)
    state = SessionState.load(fw.session)
    state.posture = 'exclusive_desktop'
    state.save()
    code, out, err = fw('do', 'click', '-2', '--token', 'unknown-fullscreen')
    assert code == 0 and len(attempts) == 1, (out, err)
    receipt = next(json.loads(line) for line in (fw.session / 'session.jsonl').read_text().splitlines()
                   if json.loads(line)['kind'] == 'receipt')
    assert receipt['effect'] == 'unverifiable'
    assert receipt['action']['native_readback']['press_acknowledged'] is False
    assert receipt['action']['native_readback']['transition_observed'] is True
    assert receipt['action']['execution_receipt']['producer']['delivery_basis'] == 'unknown'


@pytest.mark.parametrize('selector', ['-2', 'Enter Full Screen', 'button:Enter Full Screen'])
@pytest.mark.parametrize('fresh_look', [False, True])
def test_native_fullscreen_selector_cannot_downgrade_to_sdk_control(world, fw, monkeypatch, selector, fresh_look):
    win, _, attempts = _fullscreen_actions(world, monkeypatch)
    assert fw('start', 'Prepare fullscreen', '--app', 'Calculator', '--mode', 'exclusive_desktop')[0] == 0
    assert any(c.get('native_window_control') for c in _state(fw)['last_candidates'])
    win['AXFullScreenButton'] = None
    world.base['elements'].append({
        'element_index': 983, 'role': 'AXButton', 'label': 'Enter Full Screen', 'enabled': True,
        'parent_index': 0, 'actions': ['AXPress'], 'frame': {'x': 200, 'y': 100, 'w': 100, 'h': 20},
    })
    sdk = []
    async def capture(inp):
        sdk.append(inp.position.element_token)
        raise RuntimeError('synthetic SDK dispatch captured; no real input')
    monkeypatch.setattr(world, 'click', capture)
    if fresh_look:
        assert fw('look')[0] == 0
        assert not any(c.get('native_window_control') for c in _state(fw)['last_candidates'])
    code, out, err = fw('do', 'click', selector)
    if fresh_look and selector != '-2':
        assert len(sdk) == 1 and sdk[0].endswith(':983'), (code, out, err, sdk)
    else:
        assert code == 4 and not sdk and not world.tool_calls, (code, out, err, sdk)
    assert not attempts


@pytest.mark.parametrize('durable', [False, True])
@pytest.mark.parametrize('failure', ['census', 'preemption', 'ready_preemption', 'unexpected'])
def test_native_fullscreen_prepress_failures_are_truthful_refusals(world, fw, monkeypatch, tmp_path, durable, failure):
    import sys

    from jevdual import ax, native
    from jevdual.coordination import CoordinationError
    from jevdual.session import SessionState

    _, _, attempts = _fullscreen_actions(world, monkeypatch)
    if durable:
        _durable_start(fw, monkeypatch, tmp_path)
        state = SessionState.load(fw.session)
        state.posture = 'exclusive_desktop'
        state.save()
    else:
        assert fw('start', 'Prepare fullscreen', '--app', 'Calculator', '--mode', 'exclusive_desktop')[0] == 0
    if failure in {'census', 'unexpected'}:
        original = ax.fullscreen_control
        def control(pid, window_id):
            if sys._getframe(1).f_code.co_name == 'call':
                if failure == 'census':
                    raise ax.AXError('fullscreen_unqualified', 'title-bar peer is unreadable')
                raise RuntimeError('unexpected pre-press qualification error')
            return original(pid, window_id)
        monkeypatch.setattr(ax, 'fullscreen_control', control)
    else:
        def checkpoint():
            if sys._getframe(1).f_code.co_name in {'press_fullscreen', 'check_ready'}:
                raise CoordinationError('desktop claim preempted before AXPress')
        monkeypatch.setattr(ax if failure == 'preemption' else native, 'checkpoint', checkpoint)
    words = ['do', 'click', '-2'] + (['--token', 'prepress-refusal'] if durable else [])
    code, out, err = fw(*words)
    rows = [json.loads(line) for line in (fw.session / 'session.jsonl').read_text().splitlines()]
    receipt = next((row for row in rows if row['kind'] == 'receipt'), None)
    assert not attempts and not any(row['kind'] == 'stopped' for row in rows), (code, out, err)
    assert code == 0 and receipt is not None, (code, out, err)
    assert receipt['effect'] == 'refused' and receipt['action']['dispatched'] is False
    if durable:
        execution = receipt['action']['execution_receipt']
        assert execution['phase'] == 'not_sent' and execution['dispatched'] is False
        assert execution['producer']['delivery_basis'] == 'qualified_gate'
        assert execution['producer']['delivered_count'] == 0
        assert fw(*words)[0] == 0 and not attempts  # replay cannot dispatch a refused operation


@pytest.mark.parametrize('field', ['pid', 'window_id'])
def test_native_fullscreen_ordinary_receipt_binds_independent_session(world, fw, monkeypatch, field):
    from jevdual import session

    _, _, attempts = _fullscreen_actions(world, monkeypatch)
    assert fw('start', 'Prepare fullscreen', '--app', 'Calculator', '--mode', 'exclusive_desktop')[0] == 0
    original = session.receipt_for
    def receipt_for(state, nm, **kwargs):
        pending = state.pending or {}
        proof = pending.get('native_readback')
        if proof and pending.get('target_identity', {}).get('native_window_control'):
            pending['target_identity']['native_window_control'][field] = 999
            proof['before'][field] = 999
            proof['after'][field] = 999
        return original(state, nm, **kwargs)
    monkeypatch.setattr(session, 'receipt_for', receipt_for)
    code, out, err = fw('do', 'click', '-2')
    rows = [json.loads(line) for line in (fw.session / 'session.jsonl').read_text().splitlines()]
    receipt = next(row for row in rows if row['kind'] == 'receipt')
    assert code == 0 and len(attempts) == 1, (out, err)
    assert receipt['effect'] == 'unverifiable'


@pytest.mark.parametrize("fault", ["none", "second_app", "foreign_window", "sheet", "unhealthy",
                                    "no_hit_evidence", "covered", "unhittable"])
def test_mobile_ios_observe_only_single_scene(tmp_path, monkeypatch, capsys, fault):
    """The local simulator's healthy tree can report unknown presentation on the scratch screen."""
    from jevdual.mobile import driver

    from tests.test_mobile import FakeDevice, node, tap

    monkeypatch.setenv("HOME", str(tmp_path))
    fake = FakeDevice("ios", tmp_path)
    monkeypatch.setattr(driver, "_invoke", fake.invoke)
    monkeypatch.setattr(driver, "boot_identity", lambda: "test-boot")
    view = {"x": 0, "y": 0, "width": 400, "height": 800}
    scene = [
        {"type": "Application", "kind": "application", "enabled": True, "depth": 0, "index": 0,
         "rect": view, "ref": "e10"},
        {"type": "Other", "enabled": True, "hittable": True, "depth": 1, "index": 1,
         "parentIndex": 0, "rect": view, "ref": "e11"},
        {"type": "Other", "enabled": True, "hittable": True, "depth": 2, "index": 2,
         "parentIndex": 1, "rect": view, "ref": "e12"},
    ]
    fake.tree.update(presentedSurface="unknown", snapshotQuality={"state": "healthy", "backend": "tree"},
                     visibility={"partial": True, "reasons": ["scroll-hidden-above", "scroll-hidden-below"]},
                     nodes=scene + fake.tree["nodes"])
    fake.button.pop("bundleId")
    if fault == "second_app":
        fake.tree["nodes"].append(dict(scene[0], index=20, ref="e20"))
    if fault == "foreign_window":
        fake.tree["nodes"].append(node("other", "e20", type="Window", bundleId="com.other.app"))
    if fault == "sheet":
        fake.tree["nodes"].append(node("sheet", "e21", type="Sheet"))
    if fault == "unhealthy":
        fake.tree["snapshotQuality"]["state"] = "sparse"
    if fault == "no_hit_evidence":
        fake.button.pop("hittable")
        fake.button["clickable"] = True
    if fault == "covered":
        fake.button["interactionBlocked"] = "covered"
    if fault == "unhittable":
        fake.button["hittable"] = False

    def mobile_cli(*args):
        code = cli.main(["--json", "mobile", *args, "--session", "demo"])
        return code, json.loads(capsys.readouterr().out)["data"]

    assert mobile_cli(*fake.start)[0] == 0
    code, result = mobile_cli("look")
    if fault in ("second_app", "foreign_window", "sheet", "unhealthy"):
        assert code == 4 and not fake.sent
        return
    assert code == 0, result
    code, result = mobile_cli(*tap(result["generation"]))
    if fault == "none":
        assert code == 0 and result["receipt"]["verified"] and len(fake.sent) == 1, result
    else:
        assert code == 4 and not fake.sent, result


def _mobile_case(capsys, *args):
    code = cli.main(["--json", "mobile", *args, "--session", "demo"])
    return code, json.loads(capsys.readouterr().out)["data"]


@pytest.mark.parametrize("extra", ["none", "app", "geometry", "package", "role", "resource", "value"])
def test_mobile_android_status_caption_drift(tmp_path, monkeypatch, capsys, extra):
    from jevdual.mobile import driver

    from tests.test_mobile import FakeDevice, node, tap

    monkeypatch.setenv("HOME", str(tmp_path))
    fake = FakeDevice("android", tmp_path)
    monkeypatch.setattr(driver, "_invoke", fake.invoke)
    monkeypatch.setattr(driver, "boot_identity", lambda: "test-boot")
    system = [node(f"com.android.systemui:id/{name}", f"e{index}", systemBar="status",
                   type="TextView", bundleId="com.android.systemui", label="first",
                   contentDescription="before", rect={"x": 24, "y": 8, "width": 40, "height": 18})
              for index, name in enumerate(("clock", "mobile_combo"), 11)]
    fake.tree["nodes"].extend(system)
    if extra == "package":
        system[0]["bundleId"] = "org.footwork.Scratch"
    if extra == "role":
        system[0]["systemBar"] = "navigation"
    if extra == "resource":
        system[0]["identifier"] = "com.android.systemui:id/not_the_clock"
    assert _mobile_case(capsys, *fake.start)[0] == 0
    gen = _mobile_case(capsys, "look")[1]["generation"]
    for h in system:
        h.update(label="second", contentDescription="after")
    if extra == "app":
        fake.button["label"] = "A different filter"
    if extra == "geometry":
        system[0]["rect"]["y"] += 1
    if extra == "value":
        system[0]["value"] = "different evidence"
    code, result = _mobile_case(capsys, *tap(gen))
    if extra == "none":
        assert code == 0 and result["receipt"]["verified"] and len(fake.sent) == 1, result
    else:
        assert code == 4 and result["receipt"]["reason"] == "stale_screen" and not fake.sent, result


def _mobile_keyboard_scene(fake):
    full = {"x": 0, "y": 0, "width": 400, "height": 800}
    base = {"x": 0, "y": 490, "width": 400, "height": 310}
    keys = {"x": 0, "y": 534, "width": 400, "height": 220}

    def view(index, kind, depth, parent, rect, **kwargs):
        return {"type": kind, "depth": depth, "index": index, "parentIndex": parent,
                "enabled": True, "hittable": True, "rect": rect, "ref": f"e{index+20}", **kwargs}

    chrome = [
        view(0, "Application", 0, None, full), view(1, "Window", 1, 0, full),
        view(2, "Other", 2, 1, full), view(3, "Other", 3, 2, base),
        view(4, "Other", 4, 3, keys), view(5, "Keyboard", 5, 4, keys, keyboardOwned=True),
        view(6, "Button", 5, 4, {"x": 0, "y": 746, "width": 50, "height": 54}),
        view(7, "Other", 1, 0, base), view(8, "Other", 1, 0, full), view(9, "Other", 2, 8, full),
    ]
    fake.field.update(focused=True, hittable=True, depth=3, index=11, parentIndex=9)
    fake.tree.update(nodes=chrome + fake.tree["nodes"], presentedSurface="unknown",
                     keyboard={"kind": "visible", "treeBound": True, "frame": dict(base, height=264)},
                     snapshotQuality={"backend": "tree", "state": "healthy"})
    return chrome


@pytest.mark.parametrize("fault", ["none", "overlay", "unowned", "covered", "keyboard_target",
                                    "extra_window", "not_focused", "wrong_binding", "unmeasured"])
def test_mobile_ios_direct_keyboard_scene(tmp_path, monkeypatch, capsys, fault):
    from jevdual.mobile import driver

    from tests.test_mobile import FakeDevice, fill, make_local_ios

    fake, args = make_local_ios(tmp_path, monkeypatch)
    if fault == "wrong_binding":
        monkeypatch.setenv("HOME", str(tmp_path / "other"))
        fake = FakeDevice("ios", tmp_path / "other")
        monkeypatch.setattr(driver, "_invoke", fake.invoke)
        args = fake.start
    chrome = _mobile_keyboard_scene(fake)
    if fault == "unowned":
        chrome[5].pop("keyboardOwned")
    if fault == "covered":
        fake.field["rect"]["y"] = 480
    if fault == "keyboard_target":
        fake.field["parentIndex"] = 3
        fake.tree["nodes"].remove(fake.field)
        fake.tree["nodes"].insert(5, fake.field)
    if fault == "extra_window":
        fake.tree["nodes"].append(dict(chrome[1], index=22, ref="e66"))
    if fault == "not_focused":
        fake.field["focused"] = False
    if fault == "overlay":
        chrome[6]["rect"]["y"] = 240
    if fault == "unmeasured":
        fake.tree["keyboard"].pop("treeBound")
    assert _mobile_case(capsys, *args)[0] == 0
    code, result = _mobile_case(capsys, "look")
    if fault == "none":
        assert code == 0, result
    if code == 0:
        import io
        import sys

        monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(b"After")))
        code, result = _mobile_case(capsys, *fill(result["generation"]))
    if fault == "none":
        assert code == 0 and result["receipt"]["verified"] and len(fake.sent) == 1, result
    else:
        assert code == 4 and not fake.sent, result


@pytest.mark.parametrize("fault", ["none", "unbound_absence", "missing_post_focus", "runner_refused"])
def test_mobile_ios_focus_with_missing_false(tmp_path, monkeypatch, capsys, fault):
    """iOS omits focused before the first tap and publishes a positive flag once editing starts."""
    import io
    import sys

    from jevdual.mobile import driver

    from tests.test_mobile import fill, make_local_ios

    fake, args = make_local_ios(tmp_path, monkeypatch)
    fake.tree["keyboard"] = {"kind": "absent", "treeBound": fault != "unbound_absence"}
    fake.field.update(hittable=True, kind="text-field")
    invoke = driver._invoke

    async def focus(command, words, stdin):
        result = await invoke(command, words, stdin)
        if words[0] == "press":
            _mobile_keyboard_scene(fake)
            if fault == "missing_post_focus":
                fake.field.pop("focused")
        if words[0] == "fill" and fault == "runner_refused":
            raise driver.Refusal("text_input_not_focused")
        return result

    monkeypatch.setattr(driver, "_invoke", focus)
    assert _mobile_case(capsys, *args, "--allow", "tap=project_name")[0] == 0
    gen = _mobile_case(capsys, "look")[1]["generation"]
    code, result = _mobile_case(capsys, "do", "tap", "project_name", "--generation", gen,
                                "--operation-id", "focus", "--expect-id", "project_name",
                                "--expect-state", "focused")
    if fault == "unbound_absence":
        assert code == 4 and not fake.sent
        return
    if fault == "missing_post_focus":
        assert code == 5 and len(fake.sent) == 1
        return
    assert code == 0 and result["receipt"]["verified"], result
    gen = _mobile_case(capsys, "look")[1]["generation"]
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(b"After")))
    code, result = _mobile_case(capsys, *fill(gen))
    if fault == "runner_refused":
        assert code == 5 and result["receipt"]["reason"] == "text_input_not_focused"
        assert _mobile_case(capsys, "status")[1]["review_required"]
    else:
        assert code == 0 and result["receipt"]["verified"]
    assert len(fake.sent) == 2


@pytest.mark.parametrize("case", ["settled", "default", "still_ambiguous"])
def test_mobile_ios_keyboard_dismissal_first_read(tmp_path, monkeypatch, capsys, case):
    """An ambiguous window during save must never be re-read as evidence after a refusal."""
    import time

    from jevdual.mobile import driver

    from tests.test_mobile import make_local_ios

    fake, args = make_local_ios(tmp_path, monkeypatch)
    chrome = _mobile_keyboard_scene(fake)
    fake.button.update(identifier="save_name", label="Save name")
    invoke = driver._invoke
    submitted, reads = [], []

    async def dismiss(command, words, stdin):
        if submitted and words[0] == "snapshot":
            elapsed = time.monotonic() - submitted[0]
            reads.append(elapsed)
            fake.tree["keyboard"] = {"kind": "absent", "treeBound": True}
            if elapsed >= 0.45 and case != "still_ambiguous":
                fake.tree["nodes"] = [chrome[0], *fake.tree["nodes"][8:]]
        result = await invoke(command, words, stdin)
        if words[0] == "press":
            submitted.append(time.monotonic())
            fake.tree["nodes"][-1].update(identifier="name_saved", type="StaticText")
        return result

    monkeypatch.setattr(driver, "_invoke", dismiss)
    assert _mobile_case(capsys, *args, "--allow", "tap=save_name", "--allow", "read=name_saved")[0] == 0
    gen = _mobile_case(capsys, "look")[1]["generation"]
    wait = [] if case == "default" else ["--wait-ms", "2500"]
    code, result = _mobile_case(capsys, "do", "tap", "save_name", "--generation", gen,
                                "--operation-id", "save", "--expect-id", "name_saved",
                                "--expect-state", "appears", *wait)
    assert len(submitted) == len(reads) == 1
    if case == "settled":
        assert code == 0 and result["receipt"]["verified"] and reads[0] >= 0.45, result
    else:
        assert code == 5 and result["receipt"]["reason"] == "scene_uncertain", result


@pytest.mark.parametrize("case", ["ulp", "changed_panel", "one_anchor", "android"])
def test_mobile_ios_scroll_bounds_roundoff(tmp_path, monkeypatch, capsys, case):
    from jevdual.mobile import driver

    from tests.test_mobile import FakeDevice

    monkeypatch.setenv("HOME", str(tmp_path))
    fake = FakeDevice("android" if case == "android" else "ios", tmp_path)
    fake.tree["viewport"] = {"width": 393, "height": 852}
    fake.panel.update(depth=3, rect={"height": 759, "width": 393, "x": 0, "y": 59})
    visible = [{"type": "StaticText", "depth": 4, "label": f"Parcel {i}", "ref": f"e{i+10}",
                "rect": {"x": 40, "y": y, "width": 132, "height": 48}} for i, y in enumerate((350, 450))]
    fake.tree["nodes"][3:3] = visible

    async def moved(command, words, stdin):
        result = await fake.invoke(command, words, stdin)
        if words[0] == "gesture":
            fake.panel["rect"]["height"] = 759.0001 if case == "changed_panel" else 759.0000000000001
            for child in visible:
                child["rect"]["y"] -= 120
                child["rect"]["height"] = 48.00000000000001
            if case == "one_anchor":
                visible[0]["label"] = "Different parcel"
        return result

    monkeypatch.setattr(driver, "_invoke", moved)
    monkeypatch.setattr(driver, "boot_identity", lambda: "test-boot")
    assert _mobile_case(capsys, *fake.start)[0] == 0
    gen = _mobile_case(capsys, "look")[1]["generation"]
    code, result = _mobile_case(capsys, "do", "scroll", "scroll_panel", "--generation", gen,
                                "--direction", "down", "--operation-id", "pan", "--expect-id", "scroll_panel",
                                "--expect-state", "moved")
    assert len(fake.sent) == 1
    if case == "ulp":
        assert code == 0 and result["receipt"]["details"]["measurement"]["dy"] == -120, result
    else:
        assert code == 5 and result["receipt"]["outcome"] == "unknown", result


@pytest.mark.parametrize("case", ["inertia", "truncated", "short_budget", "panel_changed"])
def test_mobile_swipe_waits_before_first_inertial_read(tmp_path, monkeypatch, capsys, case):
    import time

    from jevdual.mobile import driver

    from tests.test_mobile import FakeDevice

    monkeypatch.setenv("HOME", str(tmp_path))
    fake = FakeDevice("ios", tmp_path)
    fake.panel["depth"] = 3
    visible = [{"type": "StaticText", "depth": 4, "label": f"Parcel {i}", "ref": f"e{i+10}",
                "rect": {"x": 50, "y": y, "width": 132, "height": 48}} for i, y in enumerate((420, 560))]
    fake.tree["nodes"][3:3] = visible
    motion_start = None

    async def swiping(command, words, stdin):
        nonlocal motion_start
        if words[0] == "snapshot" and motion_start is not None:
            fake.tree["truncated"] = case == "truncated" or time.monotonic() - motion_start < 0.55
        result = await fake.invoke(command, words, stdin)
        if words[0] == "swipe":
            motion_start = time.monotonic()
            for child in visible:
                child["rect"]["y"] -= 90
            if case == "panel_changed":
                fake.panel["rect"]["y"] += 1
        return result

    monkeypatch.setattr(driver, "_invoke", swiping)
    monkeypatch.setattr(driver, "boot_identity", lambda: "test-boot")
    assert _mobile_case(capsys, *fake.start)[0] == 0
    gen = _mobile_case(capsys, "look")[1]["generation"]
    code, result = _mobile_case(capsys, "do", "swipe", "scroll_panel", "--generation", gen,
                                "--direction", "up", "--operation-id", "swipeonce", "--expect-id", "scroll_panel",
                                "--expect-state", "moved", "--wait-ms", "200" if case == "short_budget" else "2500")
    assert len(fake.sent) == 1
    receipt = result["receipt"]
    if case == "inertia":
        assert code == 0 and receipt["details"]["measurement"]["dy"] == -90, receipt
    else:
        assert code == 5 and receipt["outcome"] == "unknown", result
        assert receipt["reason"] == ("panel_changed" if case == "panel_changed" else "incomplete_snapshot")


def test_linux_writer_gtk_embedded_frame_qualifies_exact_focused_paragraph(world, fw, monkeypatch):
    """The driver offers only a preview. The real Linux adapter has to verify its independent value."""
    from jevdual import native

    from tests.test_linux_ax_writer import PARAGRAPH, TITLE, install_writer

    bus = install_writer(monkeypatch)
    monkeypatch.setattr(native, "sys", SimpleNamespace(platform="linux"))
    world.apps = [("LibreOffice Writer", 77, True)]
    world.base.update(app_name="LibreOffice Writer", window_title=TITLE, pid=77, tree_markdown="",
                      elements=[{"element_index": 1, "role": "paragraph", "label": "Draft",
                                 "value": "preview", "actions": [], "enabled": True,
                                 "frame": dict(zip(("x", "y", "w", "h"), PARAGRAPH, strict=True))}])
    code, out, err = fw("start", "Inspect a draft", "--app", "LibreOffice Writer", "--pid", "77")
    assert code == 0 and bus.text in out, (out, err)
    assert not bus.writes and not world.tool_calls
    for entry in _state(fw)["last_candidates"]:
        assert not {"type", "enter", "append"}.intersection(entry["operations"])


@pytest.mark.parametrize(("name", "app_class", "expected"), [
    (b"soffice", b"libreoffice-writer", "libreoffice-writer"),
    (b"mousepad", None, "mousepad"),
    (b"fallback", b"", "fallback"),
    (None, b"x\xff", "x\ufffd"),
    (None, None, ""),
])
def test_linux_x11_scene_frees_the_original_class_hint_buffers(monkeypatch, name, app_class, expected):
    """Openbox startup must release exactly the addresses Xlib allocated, including empty strings."""
    import ctypes
    from unittest.mock import Mock

    from jevdual import linux_ax, linux_filmed, linux_x11

    lib = Mock()
    monkeypatch.setenv("DISPLAY", ":99")
    monkeypatch.setattr(linux_x11.ctypes, "CDLL", lambda name: lib)
    monkeypatch.setattr(linux_x11, "_read_x11_prop", lambda *args: (77,))
    lib.XOpenDisplay.return_value = 1
    lib.XDefaultRootWindow.return_value = 2

    def attributes(_, win, out):
        out._obj.map_state = 2
        return 1

    buffers = [ctypes.create_string_buffer(s) if s is not None else None for s in (name, app_class)]
    addresses = [ctypes.addressof(buf) if buf is not None else None for buf in buffers]

    def get_class(_, win, out):
        fields = ctypes.cast(out, ctypes.POINTER(ctypes.c_void_p))
        fields[0], fields[1] = addresses
        return 1

    released = []
    lib.XGetWindowAttributes.side_effect = attributes
    lib.XGetClassHint.side_effect = get_class
    lib.XFree.side_effect = lambda ptr: released.append(ctypes.cast(ptr, ctypes.c_void_p).value)
    _, _, scene = linux_filmed._read_x11_window(
        77, 77, x11_window_fn=lambda *_: linux_ax.WindowGeometry(linux_ax.Frame(80, 60, 1100, 760)),
        x11_displays_fn=list, x11_scene_fn=linux_x11.query_scene_state,
    )
    assert scene["app_class"] == expected
    assert released == [address for address in addresses if address]


@pytest.mark.parametrize("hidden_toolbar", [False, True])
def test_linux_writer_hidden_gtk_panels_leave_a_read_only_paragraph(world, fw, monkeypatch, hidden_toolbar):
    """The Writer frame publishes inactive modal panel leaves even on an ordinary empty workspace."""
    from jevdual import native

    from tests.test_linux_ax_writer import (
        PARAGRAPH,
        TITLE,
        add_hidden_panels,
        add_hidden_toolbar,
        install_writer,
    )

    bus = install_writer(monkeypatch)
    (add_hidden_toolbar if hidden_toolbar else add_hidden_panels)(bus)
    monkeypatch.setattr(native, "sys", SimpleNamespace(platform="linux"))
    world.apps = [("LibreOffice Writer", 77, True)]
    world.base.update(app_name="LibreOffice Writer", window_title=TITLE, pid=77, tree_markdown="",
                      elements=[{"element_index": 1, "role": "paragraph", "label": "Draft",
                                 "value": "preview", "actions": [], "enabled": True,
                                 "frame": dict(zip(("x", "y", "w", "h"), PARAGRAPH, strict=True))}])
    code, out, err = fw("start", "Inspect a draft", "--app", "LibreOffice Writer", "--pid", "77")
    assert code == 0 and bus.text in out, (out, err)
    assert not bus.writes and not world.tool_calls
    bus.nodes["/placeholder4"]["state"] |= 1 << 25
    code, out, err = fw("look")
    assert code == 0 and bus.text not in out, (out, err)
    assert not bus.writes and not world.tool_calls


@pytest.mark.parametrize("delivery", ["queued", "diverted", "never", "lost", "foreign"])
def test_filmed_rehearsal_waits_for_exact_off_camera_mark(tmp_path, monkeypatch, capsys, delivery):
    from jevdual import drag, filmed, preflight

    from evals.film_recorder import mark
    from evals.film_take import __main__ as rehearsal
    from tests.test_film_take import SENTINEL, rehearsal_world
    from tests.test_pointer_delivery import Clock, DelayedPoster

    w = rehearsal_world(tmp_path, monkeypatch)
    clock = Clock()
    poster = DelayedPoster(clock, delay=1.0 if delivery == "never" else 0.03)
    poster.pointer = (500.0, 400.0)
    if delivery == "diverted":
        poster.external = (480.0, 390.0)
    if delivery == "lost":
        read = poster.location

        def location():
            if poster.moves():
                raise OSError(SENTINEL)
            return read()

        poster.location = location
    if delivery == "foreign":
        poster.foreign = lambda: "key_down" if poster.moves() else None

    def scene(*_args, **kw):
        if kw.get("delivered"):
            w.page.send("sample")

    monkeypatch.setattr(drag, "MonotonicClock", lambda: clock)
    monkeypatch.setattr(drag, "default_poster", lambda: poster)
    monkeypatch.setattr(filmed, "browser_scene_change", scene)
    monkeypatch.setattr(mark, "_free_pointer", lambda: True)
    monkeypatch.setattr(preflight, "_read_pointer", poster.location)
    code = rehearsal.main([*w.args(profile="legacy"), "--starting-mark"])
    output = capsys.readouterr()
    assert SENTINEL not in output.out + output.err
    result = json.loads(output.out)
    assert poster.moves() == 1
    assert all(result["cleanup"].values())
    if delivery == "queued":
        assert code == 0, (result, w.events)
        assert list(poster.location()) == result["starting_mark_pt"]
        assert len(w.inputs) == 1
    else:
        assert code != 0 and result["stage"] == "starting_mark"
        assert result["error"] == {
            "diverted": "setup_displaced", "never": "setup_timeout",
            "lost": "setup_unreadable", "foreign": "setup_contended",
        }[delivery]
        assert "helper-start" not in w.events and not w.inputs
        state = json.loads((w.root / "session" / "session.json").read_text())
        assert state["filmed"]["take_ended"] == "starting_mark_unconfirmed"



@pytest.mark.parametrize(("instance", "window_class", "expected"), [
    (b"mousepad", b"Mousepad", "Mousepad"),
    (b"shared", b"shared", "shared"),
    (b"google-chrome", None, "Google Chrome"),
    (b"fallback", b"", "fallback"),
    (None, b"Chromium\xff", "Chromium\ufffd"),
    (b"", b"", None),
    (None, None, None),
])
def test_linux_app_at_releases_class_and_tree_allocations(monkeypatch, instance, window_class, expected):
    """Follow the glide recipient route through an Openbox frame without calling a native free."""
    import ctypes
    from unittest.mock import Mock

    from jevdual import linux_pointer, point_drag

    monkeypatch.setattr(point_drag, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(linux_pointer, "hyprland_socket_path", lambda: None)
    monkeypatch.setenv("DISPLAY", ":99")
    lib = Mock()
    monkeypatch.setattr(ctypes, "CDLL", lambda name: lib)
    lib.XOpenDisplay.return_value = 100
    lib.XDefaultRootWindow.return_value = 1
    # Root has two children. Only the second, topmost frame should be visited.
    arrays = {1: (ctypes.c_ulong * 2)(8, 2), 2: (ctypes.c_ulong * 1)(3)}
    strings = [ctypes.create_string_buffer(v) if v is not None else None for v in (instance, window_class)]
    if instance == b"shared":
        strings[1] = strings[0]  # an aliased hint must not cause a double free
    addresses = [ctypes.addressof(s) if s is not None else None for s in strings]

    def children(_, win, root, parent, data, count):
        if win not in arrays:
            return 0
        ctypes.cast(data, ctypes.POINTER(ctypes.c_void_p))[0] = ctypes.addressof(arrays[win])
        count._obj.value = len(arrays[win])
        return 1

    def attributes(_, win, out):
        attrs = out._obj
        attrs.x, attrs.y = (80, 60) if win == 2 else (5, 5) if win == 3 else (0, 0)
        attrs.width, attrs.height, attrs.map_state = 85, 65, 2
        return 1

    def hint(_, win, out):
        if win != 3:
            return 0
        fields = ctypes.cast(out, ctypes.POINTER(ctypes.c_void_p))
        fields[0], fields[1] = addresses
        return 1

    released = []
    lib.XQueryTree.side_effect = children
    lib.XGetWindowAttributes.side_effect = attributes
    lib.XGetClassHint.side_effect = hint
    lib.XFree.side_effect = lambda ptr: released.append(ctypes.cast(ptr, ctypes.c_void_p).value)
    if expected:
        assert point_drag.app_at((100, 90)) == expected
    else:
        with pytest.raises(LookupError, match="WM_CLASS"):
            point_drag.app_at((100, 90))
    assert released == list(dict.fromkeys(p for p in addresses if p)) + [ctypes.addressof(arrays[w]) for w in (2, 1)]
    lib.XCloseDisplay.assert_called_once_with(100)


@pytest.mark.parametrize("phase", ["prepare", "start"])
def test_filmed_rehearsal_keeps_primary_recorder_refusal_when_close_also_fails(
    tmp_path, monkeypatch, capsys, phase,
):
    from evals.film_take import __main__ as rehearsal
    from tests.test_film_take import SENTINEL, rehearsal_world

    w = rehearsal_world(tmp_path, monkeypatch)

    def refuse(cmd, reply):
        if cmd == phase:
            reply.update(status="error", code="invalid_request", message=SENTINEL)

    w.pipe.changed = refuse
    monkeypatch.setattr(w.pipe, "wait", lambda **_: 2)
    assert rehearsal.main(w.args()) == 1
    console = capsys.readouterr()
    assert SENTINEL not in console.out + console.err
    report = json.loads(console.out)
    assert report["error"] == "helper_invalid_request"
    assert report["recorder"] == {"command": phase, "close": "helper_exit_failed", "exit": 2}
    assert not w.inputs and "take begin" not in w.events
    assert not (w.root / "capture").exists() and all(report["cleanup"].values())



@pytest.mark.parametrize("profile,choice", [("legacy", 0), ("natural", 0), ("presenter", None)])
def test_filmed_preflight_keeps_a_measured_button_caption_clear(tmp_path, monkeypatch, capsys, profile, choice):
    from jevdual import browser_session_holder, filmed
    from jevdual.effectors.base import BrowserReply

    from evals.film_take import __main__ as rehearsal
    from tests.test_film_take import rehearsal_world

    w = rehearsal_world(tmp_path, monkeypatch)
    probes, plans = [], []

    async def inspect(self, **kw):
        probes.append(kw["rect"])
        return BrowserReply("ok", "", False, {"choice": choice}, dispatched=False)

    def admit(self, start, end, **kw):
        plans.append((end, kw["target"]))

    monkeypatch.setattr(browser_session_holder.RemoteBrowserOperations, "inspect_caption", inspect, raising=False)
    monkeypatch.setattr(filmed.Filmed, "admit", admit)
    code = rehearsal.main(w.args(profile=profile))
    result = json.loads(capsys.readouterr().out)
    assert code == 0, result
    assert len(plans) == 1
    (x, y), (left, top, width, height) = plans[0]
    if profile == "legacy" or choice is None:
        assert (x, y) == (left + width / 2, top + height / 2)
    else:
        # The reference hand extends four points above the hot spot. The caption is 18pt tall.
        assert y - 4 > top + height / 2 + 9 and left + 5 < x < left + width - 5
    assert probes == ([] if profile == "legacy" else [[60, 70, 100, 45]])



@pytest.mark.parametrize("drift", [False, True])
def test_cdp_look_preserves_map_fragment_and_refuses_mid_snapshot_drift(tmp_path, fw, monkeypatch, drift):
    """The catalogue includes the fragment. Page.getFrameTree sends it separately."""
    from jevdual import browser_target, session

    from tests.test_cdp_click_contract import Connection, operations

    page = "https://example.invalid/maps"
    fragment = "#map=5/40/-3"
    url = page + fragment

    class MapConnection(Connection):
        frame_reads = 0

        async def send(self, method, params=None, **kwargs):
            reply = await super().send(method, params, **kwargs)
            if method == "Target.getTargets":
                reply["targetInfos"][0]["url"] = url
            elif method == "Page.createIsolatedWorld":
                reply["executionContextId"] = 99
            elif method == "Page.getFrameTree":
                self.frame_reads += 1
                current = "#map=6/40/-3" if drift and self.frame_reads > 1 else fragment
                reply["frameTree"]["frame"].update(url=page, urlFragment=current)
            return reply

    connection = MapConnection()
    ops = operations(connection)
    identity = {"pid": 42, "incarnation": 7.0, "port": 5000, "profile": "/temporary"}
    monkeypatch.setattr(browser_target, "_catalog", lambda pid: (identity, [{"id": "tab", "url": url}]))
    monkeypatch.setattr(session, "_held_operations", lambda state: ops)
    path = (tmp_path / "session").resolve()
    path.mkdir()
    state = session.SessionState(str(path), "Google Chrome (footwork)", 42, 7, "map", mode="browser",
                                 browser_target={**identity, "target": "tab"}, last_url=url)
    state.save()
    code, _, err = fw("look")
    observed = session.SessionState.load(path)
    assert connection.frame_reads == 2
    if drift:
        assert code != 0 and "snapshot refused" in err and "#map=" not in err
        assert not observed.last_snapshot and not ops._refs
    else:
        assert code == 0 and observed.last_snapshot and observed.last_url == url


@pytest.mark.parametrize("adapter", ["cdp", "cua"])
async def test_browser_holder_preserves_frozen_typed_refusals(tmp_path, adapter):
    """An unsupported editor route is a refusal even when adapter details are immutable."""
    import asyncio

    from jevdual import browser_session_holder as holder
    from jevdual.effectors.cdp.operations import _refused
    from jevdual.effectors.cua import browser_reply

    from tests.test_browser_session_holder import FakeOperations, _held

    expected = _refused("browser_mutation_unqualified", "not qualified",
                        detail_extra={"retryable": False, "checks": [{"passed": False}]})
    if adapter == "cua":
        expected = browser_reply(SimpleNamespace(structured_json=json.dumps(dict(expected.payload)),
                                                text=expected.text, is_error=False))

    class Operations(FakeOperations):
        async def type_text(self, **kwargs):
            return expected

    task, _ = await _held(tmp_path, Operations())
    try:
        actual = await holder.RemoteBrowserOperations(tmp_path).type_text(
            target_id="target-1", tab_id="tab-1", ref="snap-1:1", text="a", replace=True,
        )
        assert actual.refusal == expected.refusal and actual.dispatched is expected.dispatched
        assert actual.refusal.delivery == "not_sent" and actual.refusal.retryable is False
        assert holder.reply_from_wire(json.loads(json.dumps(holder.reply_to_wire(expected)))) == expected
    finally:
        await holder.stop_async(tmp_path)
        await asyncio.wait_for(task, 5)

@pytest.mark.parametrize("fault,reason", [
    ("refused", "caption_geometry"), ("moved", "caption_geometry"),
    ("endpoint", "caption_endpoint"), ("document", "caption_document"), ("holder", "caption_binding"),
    ("arbitrary", "caption_unavailable"),
])
def test_filmed_caption_preflight_preserves_bounded_failure(tmp_path, monkeypatch, capsys, fault, reason):
    """A read-only holder refusal must not imply the original center was unavailable."""
    from jevdual import browser_session_holder, caption
    from jevdual.effectors.base import BrowserRefusal, BrowserReply

    from evals.film_take import __main__ as rehearsal
    from tests.test_film_take import SENTINEL, rehearsal_world
    from tests.test_filmed_page_pointer import at

    w = rehearsal_world(tmp_path, monkeypatch)

    async def locate(**kwargs):
        if fault == "refused":
            return BrowserReply("refused", SENTINEL, True)
        return BrowserReply("ok", "", False, {"locate": at((61 if fault == "moved" else 60, 70, 100, 45))})

    def endpoint(port):
        if fault == "endpoint":
            raise RuntimeError(SENTINEL)
        return SENTINEL

    async def connect(*args, **kwargs):
        async def close():
            pass
        return SimpleNamespace(close=close)

    async def document(*args):
        return -2

    async def inspect(self, **kwargs):
        if fault in ("holder", "arbitrary"):
            code = "caption_binding" if fault == "holder" else SENTINEL
            return BrowserReply("refused", SENTINEL, True, refusal=BrowserRefusal(code, SENTINEL),
                                dispatched=False)
        return await caption.inspect_caption(SimpleNamespace(locate=locate), **kwargs)

    monkeypatch.setattr(caption, "_browser_url", endpoint)
    monkeypatch.setattr(caption, "CdpConnection", SimpleNamespace(open=connect))
    monkeypatch.setattr(caption, "_read", document)
    monkeypatch.setattr(browser_session_holder.RemoteBrowserOperations, "inspect_caption", inspect)
    assert rehearsal.main(w.args()) == 1
    console = capsys.readouterr()
    report = json.loads(console.out)
    assert report["stage"] == "preflight" and all(report["cleanup"].values())
    assert not w.inputs and not (w.root / "capture").exists()
    plan = (w.root / "preflight-1.json").read_text()
    assert SENTINEL not in plan + console.out + console.err
    assert json.loads(plan)["first_blocker"]["code"] == reason

@pytest.mark.parametrize("focus", ["chrome", "already", "ambiguous", "unwritable", "lost", "stale", "denied"])
def test_filmed_starting_mark_checks_the_document_before_recording(tmp_path, monkeypatch, capsys, focus):
    """A foreground Chrome window can still give its keyboard to the address bar."""
    import sys

    from jevdual import ax, browser_session_holder, drag, filmed, preflight
    from jevdual.effectors.base import BrowserReply

    from evals.film_recorder import mark
    from evals.film_take import __main__ as rehearsal
    from tests.test_film_take import rehearsal_world
    from tests.test_pointer_delivery import Clock, DelayedPoster

    w = rehearsal_world(tmp_path, monkeypatch)
    clock = Clock()
    poster = DelayedPoster(clock, delay=0.0)
    poster.pointer = (500.0, 400.0)
    window, area, other = object(), object(), object()
    writes = []
    keyboard = area if focus == "already" else other

    def attr(el, name):
        if name == "AXChildren":
            return ([area, object()] if focus == "ambiguous" else [area]) if el is window else []
        if name == "AXRole":
            return "AXWindow" if el is window else "AXWebArea"
        if name == "AXURL":
            return w.page.info()["url"] + ("other" if focus == "stale" else "")
        if name == "AXFocusedUIElement":
            return keyboard
        if name == "AXFocused":
            return el is keyboard

    def request(el, name, value):
        nonlocal keyboard
        assert el is area and name == "AXFocused" and value is True and not poster.moves()
        assert (w.root / "session" / "starting-mark.jsonl").read_text().strip()
        writes.append(el)
        if focus == "denied":
            return 5
        if focus != "lost":
            keyboard = el
        return 0

    async def inspect(self, **kw):
        from jevdual.caption import refused

        if keyboard is not area:
            return refused("caption_focus")
        return BrowserReply("ok", "", False, {"choice": 0}, dispatched=False)

    def scene(*args, **kwargs):
        w.page.send("sample")

    monkeypatch.setitem(sys.modules, "ApplicationServices", SimpleNamespace(
        AXUIElementIsAttributeSettable=lambda *args: (0, focus != "unwritable"),
        AXUIElementSetAttributeValue=request,
    ))
    monkeypatch.setattr(ax, "window_element", lambda *_: window)
    monkeypatch.setattr(ax, "_app_element", lambda *_: window)
    monkeypatch.setattr(ax, "_attr", attr)
    monkeypatch.setattr(ax, "same_element", lambda a, b: a is b)
    monkeypatch.setattr(ax, "is_main", lambda *_: True)
    monkeypatch.setattr(ax, "focused_window_id", lambda pid: 42)
    monkeypatch.setattr(ax, "focused_element_matches", lambda pid, wid, el: keyboard is el)
    monkeypatch.setattr(drag, "MonotonicClock", lambda: clock)
    monkeypatch.setattr(drag, "default_poster", lambda: poster)
    monkeypatch.setattr(filmed, "browser_scene_change", scene)
    monkeypatch.setattr(mark, "_free_pointer", lambda: True)
    monkeypatch.setattr(preflight, "_read_pointer", poster.location)
    monkeypatch.setattr(browser_session_holder.RemoteBrowserOperations, "inspect_caption", inspect)
    code = rehearsal.main([*w.args(profile="natural"), "--starting-mark"])
    report = json.loads(capsys.readouterr().out)
    assert all(report["cleanup"].values())
    if focus in ("chrome", "already"):
        assert code == 0, report
        assert len(w.inputs) == poster.moves() == 1
        assert writes == ([] if focus == "already" else [area])
    else:
        assert report["stage"] == "starting_mark" and code == 1
        assert not w.inputs and not poster.moves() and "helper-start" not in w.events
        assert writes == ([area] if focus in ("lost", "denied") else [])


@pytest.mark.parametrize("delivered", [4, 3, None])
def test_held_editor_proof_requires_delivery_before_resolving_a_partial_preview(tmp_path, delivered):
    """The semantic preview loses blank lines. The producer's receipt must remain partial."""
    from jevdual import recipe_observer as proof
    from jevdual import session
    from jevdual.browser_driver import menu_from_semantic
    from jevdual.effectors.base import BrowserReply

    value = "A\n\nB"
    scope = "http://127.0.0.1/editor"
    state = session.SessionState(str(tmp_path), "Google Chrome (footwork)", 42, 7, "editor",
                                 mode="browser", browser_tab="tab", step=1, last_url=scope)

    def observe(name, current):
        return menu_from_semantic({"snapshot": {"id": name}, "page": {"url": scope},
                                   "refs": [{"ref": name + ":1", "role": "textbox", "name": "Draft",
                                             "actions": ["type"], "backend_node_id": 9, "value": current}]})

    state.remember(observe("before", ""))
    state.pending = {
        "op": "type", "mode": "browser", "target_id": 1, "target_label": "Draft", "intended": value,
        "target_identity": session._target_identity(state.last_menu().candidate(1)), "line": "type",
        "app": state.app, "secret": False, "error": None, "dispatched": True, "driver_effect": "unverifiable",
    }
    state.log({"kind": "do", **state.pending})
    _, receipt = session.finish_observation(state, observe("later", "A B"))
    assert receipt["effect"] == "partial"
    before_log = (tmp_path / "session.jsonl").read_bytes()

    witness = proof.Watch("plan", str(tmp_path), "scope", scope, 0, float("inf"), "loader", 9, "editor",
                          1, "Draft", proof.digest(value.encode()), True, 0, 9, snapshots=1,
                          binding=("target", "tab", "before:1"))
    reply = BrowserReply(None, "", False, {"delivery": {"mode": "background", "delivered_count": delivered}},
                         effect="unverifiable")
    args = {"target_id": "target", "tab_id": "tab", "ref": "before:1", "text": value, "replace": False}
    accepted = witness.track("type_text", args, reply, {"owner": str(tmp_path)})
    if delivered == len(value):
        assert accepted is witness
        witness.snapshots, witness.binding = 3, ("target", "tab", "later:1")
        assert witness.receipt(state, value) == "partial"
    else:
        assert accepted is None
    assert (tmp_path / "session.jsonl").read_bytes() == before_log


@pytest.mark.parametrize("fault", ["watch", "foreign", "extra_page"])
def test_filmed_observer_does_not_collide_with_a_guarded_send(tmp_path, monkeypatch, capsys, fault):
    """Interleave the socket scan with the observer's page check just before input."""
    import os

    from jevdual import browser_driver, session
    from jevdual import browser_session_holder as holder

    from evals.film_recorder import scope
    from evals.film_take import __main__ as rehearsal
    from tests.test_film_take import PORT, TARGET, rehearsal_world

    w = rehearsal_world(tmp_path, monkeypatch)
    original = browser_driver.BrowserBridge.act
    sent, refused, outside = [], [], []
    acting = False

    def scan(watched_pid):
        clients = [{"pid": os.getpid(), "command": "holder", "connections": 1},
                   {"pid": watched_pid, "command": "observer", "connections": 1}]
        if fault == "foreign":
            clients.append({"pid": os.getpid() + 2, "command": "other", "connections": 1})
        refusal = holder.second_client_refusal(clients)
        if refusal:
            refused.append(refusal.refusal.code)

    def observer(port, path):
        if port == PORT:
            outside.append(path)
            if acting:
                scan(os.getpid() + 1)
        return w.get(port, path)

    def exclusive(runtime, record, target, url):
        assert str(runtime) == record["runtime"] and record["pid"] == 82
        assert target == TARGET and url == w.page.info()["url"]
        if acting:
            scan(os.getpid())
        return fault != "extra_page"

    async def act(self, *args, **kwargs):
        nonlocal acting
        acting = True
        scope._browser(session.SessionState.load(w.root / "session"), w.page.info()["url"])
        acting = False
        if refused:
            return browser_driver.BrowserEffect("click", 2, "Open", "refused", dispatched=False,
                                                error_code=refused[-1])
        sent.append(True)
        return await original(self, *args, **kwargs)

    monkeypatch.setattr(scope, "_get", observer)
    monkeypatch.setattr(holder, "exclusive_page", exclusive, raising=False)
    monkeypatch.setattr(browser_driver.BrowserBridge, "act", act)
    code = rehearsal.main(w.args())
    report = json.loads(capsys.readouterr().out)
    assert all(report["cleanup"].values())
    assert code == int(fault != "watch"), (report, refused)
    assert not outside and bool(sent) == (fault == "watch")
    assert report["exported"] == (fault == "watch")
    assert refused == (["browser_second_client"] if fault == "foreign" else [])


def test_held_editor_rejects_receipt_rewritten_after_fresh_look(tmp_path):
    """A trusted send cannot turn an edited journal into a producer confirmation."""
    import json

    from jevdual import recipe_observer as proof
    from jevdual import session
    from jevdual.browser_driver import menu_from_semantic
    from jevdual.effectors.base import BrowserReply

    url, text = "http://127.0.0.1/editor", "A\n\nB"
    state = session.SessionState(str(tmp_path), "Google Chrome (footwork)", 42, 7, "editor",
                                 mode="browser", browser_tab="tab", step=1, last_url=url)

    def snapshot(name, value):
        return {"snapshot": {"id": name}, "page": {"url": url}, "refs": [
            {"ref": name + ":1", "role": "textbox", "name": "Draft", "actions": ["type"],
             "backend_node_id": 9, "value": value},
        ]}

    state.remember(menu_from_semantic(snapshot("before", "")))
    state.pending = {
        "op": "type", "mode": "browser", "target_id": 1, "target_label": "Draft", "intended": text,
        "target_identity": session._target_identity(state.last_menu().candidate(1)), "line": "type",
        "app": state.app, "secret": False, "error": None, "dispatched": True, "driver_effect": "unverifiable",
    }
    state.log({"kind": "do", **state.pending})
    _, receipt = session.finish_observation(state, menu_from_semantic(snapshot("post", "A B")))
    assert receipt["effect"] == "partial"
    witness = proof.Watch("plan", str(tmp_path), "scope", url, 0, float("inf"), "loader", 9, "editor",
                          1, "Draft", proof.digest(text.encode()), True, 0, 9, sent=True, snapshots=2)
    final = snapshot("fresh", "A B")
    reply = BrowserReply("ok", "", False, final)
    assert witness.track("snapshot", {"target_id": "target", "tab_id": "tab"}, reply, None) is witness
    state.remember(menu_from_semantic(final))
    assert witness.receipt(state, text) == "partial"
    log = tmp_path / "session.jsonl"
    rows = [json.loads(row) for row in log.read_text().splitlines()]
    rows[-1]["effect"] = "confirmed"
    log.write_text("".join(json.dumps(row) + "\n" for row in rows))
    with pytest.raises(proof.RecipeError, match="proof_record_invalid"):
        witness.receipt(state, text)


def test_ordinary_recipe_guest_cleanup_without_filmed_reservation(world, fw, monkeypatch):
    """A stopped non-filmed browser has only command claims. No empty token may be yielded."""
    from jevdual import browser_driver, browser_target
    from jevdual.native import NativeBridge

    from scripts.linux import recipe_holder as guest
    from scripts.linux.portable_desktop import Blocked

    async def browser(url, policy, page_accessibility=False):
        bridge = NativeBridge(world, 77, 40335)
        bridge.tab_id = "owned-browser-tab"
        return world, bridge

    monkeypatch.setattr(browser_target, "_catalog", lambda pid: (
        {"pid": pid, "incarnation": 1.0}, [{"type": "page", "id": "page-1", "url": "app://Calculator"}]))
    monkeypatch.setattr(browser_driver, "bind_footwork_chrome", browser)
    monkeypatch.setattr(guest, "ROOT", fw.session)
    monkeypatch.setattr(guest, "active_holder", lambda record: False)
    requested = []

    def invoke(result, *words):
        requested.append(words[0])
        if words[0] == "control":
            return cli.main(list(words))
        return fw(*words, *(["--no-judge"] if words[0] == "done" else []))[0]

    monkeypatch.setattr(guest, "cli", invoke)
    run = {"checks": {}, "errors": {}, "evidence": {}}
    with pytest.raises(Blocked, match="holder_identity"):
        guest.measure(run, None, "app://Calculator")
    assert _state(fw)["coordination_token"] == ""
    assert requested == ["start", "done"]
    assert run["checks"]["done"] and run["checks"]["released"]


@pytest.mark.parametrize("fault", ["none", "node", "loader", "missing"])
def test_filmed_journey_rebinds_renumbered_controls_only_on_independent_identity(tmp_path, monkeypatch, fault):
    from jevdual import browser_driver
    from jevdual.effectors.base import BrowserReply

    from evals.film_take import Refused
    from tests.test_film_journey import rehearsal_visit

    original = browser_driver.BrowserBridge.observe
    w = rehearsal_visit(tmp_path, monkeypatch)

    async def observe(bridge, **kwargs):
        menu = w.observation()
        if w.page.view != "projects":
            bridge.last = menu
            return menu
        refs = []
        for n, element in enumerate(menu.menu.candidates):
            focused = element.label == w.page.focus
            ref = 1 if focused else {"Name": 7, "City": 27}.get(element.label, n + 30)
            refs.append({
                "ref": f"{menu.snapshot_id}:{ref}", "role": element.role,
                "name": element.label, "value": element.value, "actions": list(element.operations),
                "states": {"focused": focused},
            })

        async def snapshot(**args):
            return BrowserReply("ok", "", False, {
                "page": {"url": menu.menu.url, "title": menu.menu.title},
                "snapshot": {"id": menu.snapshot_id, "complete": True}, "refs": refs,
                "content_refs": [{"role": "statictext", "name": w.page.current.after["result"]}],
            })

        async def inspect_fields(*, fields, **args):
            assert {item["label"] for item in fields} == {"Name", "City"}
            changed = w.page.focus == "Name"
            if changed and fault == "missing":
                return BrowserReply("refused", "", True, dispatched=False)
            ids = {"Name": 803 if changed and fault == "node" else 801, "City": 802}
            return BrowserReply("ok", "", False, {
                "nodes": [ids[item["label"]] for item in fields],
                "document": ("b" if changed and fault == "loader" else "a") * 64,
            }, dispatched=False)

        prior = bridge.operations
        bridge.operations = SimpleNamespace(snapshot=snapshot, inspect_fields=inspect_fields)
        try:
            return await original(bridge, **kwargs)
        finally:
            bridge.operations = prior

    monkeypatch.setattr(browser_driver.BrowserBridge, "observe", observe)
    if fault != "none":
        with pytest.raises(Refused, match="field_changed"):
            w.run(fault="no-backend")
        assert len(w.inputs) == 5 and w.sent[-1] == ("click", "Name")
        assert not any(op == "type" for op, _ in w.sent)
        assert not (w.root / "export").exists()
        return
    w.run(fault="no-backend")
    assert w.report["form_backend_identity"] == "matched"
    assert w.sent[4:8] == [("click", "Name"), ("type", "Name"), ("click", "City"), ("type", "City")]
    assert w.report["fixture_verified"] and (w.root / "export").is_dir()


def test_filmed_guest_journey_starts_on_a_blank_surface_then_visits_the_fixture_once(tmp_path, monkeypatch):
    from contextlib import nullcontext
    from urllib.parse import unquote

    from scripts.linux import portable_browser as launch
    from scripts.linux import portable_input as guest

    url = "http://127.0.0.1:8765/" + "a" * 32 + "/"
    visits = []
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(launch.browser, "PROFILE_DIR", tmp_path / "chrome")
    monkeypatch.setattr(launch.browser, "chrome_pid", lambda: 314)
    monkeypatch.setattr(launch.browser, "_incarnation", lambda _: 1.0)
    monkeypatch.setattr(launch.browser, "_chrome_env", dict)
    monkeypatch.setattr(launch.browser, "_stop_launch", lambda _: None)
    monkeypatch.setattr(launch.browser, "chrome_executable", lambda: "/simulated/Chrome")
    monkeypatch.setattr(launch, "active_window", lambda pid: 42)
    monkeypatch.setattr(guest, "isolated", lambda: None)
    monkeypatch.setattr(guest.platform, "freedesktop_os_release", lambda: {"PRETTY_NAME": "fixture"})
    monkeypatch.setattr(guest, "command", lambda *args: "Chrome 123.4.5.6 Openbox _NET_SUPPORTING_WM_CHECK(WINDOW)")
    monkeypatch.setattr(guest, "owned_process", lambda *args: nullcontext())
    monkeypatch.setattr(guest, "start_accessibility", lambda _: None)
    monkeypatch.setattr(guest, "version", lambda _: "simulated")
    monkeypatch.setattr(guest, "serving", lambda *args, **kw: nullcontext(SimpleNamespace(info=lambda: {"url": url})))
    monkeypatch.setattr(launch, "OwnedChrome", lambda *args: SimpleNamespace(alive=lambda: True, pid=314))
    endpoint = f"ws://127.0.0.1:{launch.browser.PORT}/devtools/browser/session"
    mock = SimpleNamespace(read=lambda _: json.dumps({"webSocketDebuggerUrl": endpoint}))
    monkeypatch.setattr(launch, "build_opener", lambda *_: SimpleNamespace(open=lambda *a, **kw: nullcontext(mock)))

    def spawn(args, **kw):
        visits.append(("launch", args[-1]))
        return SimpleNamespace(pid=314, poll=lambda: None)

    def observe(*args):
        visits.append(("fixture_resize_during_launch", url))

    def start(result, *words):
        visits.append((words[0], words[words.index("--url") + 1] if "--url" in words else None))
        return 2

    monkeypatch.setattr(launch, "subprocess", SimpleNamespace(Popen=spawn, DEVNULL=-1))
    monkeypatch.setattr(launch, "fixture", observe)
    monkeypatch.setattr(guest, "cli", start)
    import os

    keys = ("FOOTWORK_SESSION", "FOOTWORK_BROWSER_HOLDER", "TMPDIR")
    monkeypatch.delenv(keys[0], raising=False)
    monkeypatch.setenv(keys[1], "")
    monkeypatch.setenv(keys[2], str(tmp_path))
    original = {k: os.getenv(k) for k in keys}
    guest.run("journey_folio", "a" * 40)
    assert {k: os.getenv(k) for k in keys} == original
    assert len(visits) == 2 and visits[0][0] == "launch" and visits[1] == ("start", url)
    initial = visits[0][1]
    assert initial != "about:blank", "Chromium can keep focus in the omnibox on this special page"
    assert unquote(initial) == "data:text/html,<title>Footwork</title>"

    def cannot_start(package):
        assert os.environ["FOOTWORK_SESSION"] == str(guest.ROOT.resolve())
        assert os.environ["FOOTWORK_BROWSER_HOLDER"] == "1"
        assert os.environ["TMPDIR"] == str(tmp_path / "runtime")
        raise RuntimeError("fixture startup error")

    monkeypatch.setattr(guest, "version", cannot_start)
    with pytest.raises(RuntimeError, match="fixture startup error"):
        guest.run("journey_folio", "a" * 40)
    assert {k: os.getenv(k) for k in keys} == original


def test_filmed_linux_rehearsal_requires_document_focus_even_with_an_active_window(tmp_path, monkeypatch):
    from evals.film_take import Refused
    from scripts.linux import portable_journey as guest
    from scripts.linux.portable_desktop import Blocked

    events = []
    url = "http://127.0.0.1:8765/" + "f" * 32 + "/"

    def focus(browser, evidence):
        events.append("document")

    def prepare(*args):
        events.append("preflight")
        if events != ["document", "preflight"]:
            raise Refused("caption_focus")
        raise Refused("target_unavailable")

    monkeypatch.setattr(guest, "prepare_document", focus, raising=False)
    monkeypatch.setattr(guest.journey, "_registered", lambda *args: None)
    monkeypatch.setattr(guest.journey, "Evidence", lambda *args: SimpleNamespace(
        url=url, settled=lambda *args, **kw: {}))
    monkeypatch.setattr(guest.workflow, "_prepare", prepare)
    state = {"last_url": url, "take": {"id": "test"}}
    report = {"checks": {}, "evidence": {}, "errors": {}}
    with pytest.raises(Blocked, match="target_unavailable"):
        guest.rehearse(report, state, None, "folio")
    assert events == ["document", "preflight"] and not report["checks"]["initial"]
    assert report["evidence"]["journey"]["steps"] == 0


def test_filmed_type_preflight_admits_the_already_focused_point(tmp_path, monkeypatch):
    from jevdual import browser_driver, preflight
    from jevdual.filmed import Filmed

    from tests.test_film_journey import rehearsal_visit

    admit = Filmed.admit
    w = rehearsal_visit(tmp_path, monkeypatch)
    locate = browser_driver.BrowserBridge._locate
    at = (358.8359375, 464.5859375)
    checks = []

    async def located(bridge, ref):
        rect, why, info = await locate(bridge, ref)
        if info.get("focused"):
            return (7.0, 288.5390625, 503.671875, 52.09375), why, info
        return rect, why, info

    def pointer():
        if w.page.focus in ("Name", "City"):
            checks.append(w.page.focus)
            return at
        return (500, 400)

    monkeypatch.setattr(browser_driver.BrowserBridge, "_locate", located)
    monkeypatch.setattr(preflight, "_read_pointer", pointer)
    monkeypatch.setattr(Filmed, "admit", admit)
    w.run(fault="stationary")
    assert "Name" in checks and "City" in checks
    assert w.report["fixture_verified"] and w.sent[5:8:2] == [("type", "Name"), ("type", "City")]
    assert [step["arrival"] for step in w.report["journey_steps"]][5:8:2] == ["gesture_unassessed"] * 2


@pytest.mark.parametrize("fault", ["none", "page", "client", "owner", "private", "binding", "incarnation", "window"])
def test_linux_journey_checks_the_guest_launched_document_under_its_claim(tmp_path, monkeypatch, fault):
    from contextlib import nullcontext

    from jevdual.filmed import Filmed

    from scripts.linux import portable_journey as guest
    from scripts.linux.portable_desktop import Blocked

    url = "http://127.0.0.1:8765/" + "a" * 32 + "/"
    holder = guest.browser_session_holder
    pin = {"pid": 111, "target": "a" * 32, "port": 9777, "incarnation": 1.5}
    record = {"pid": 201, "runtime": str(tmp_path), "boot": "start", "start": 1}
    live = dict(record, chrome_pid=111, chrome_incarnation="1.5", window_id=351, port=9777,
                target_id="cua-connection-handle", launch_identity={"new_process": False, "pid": 111, "incarnation": 1.5})
    if fault == "owner":
        live["pid"] += 1
    if fault == "private":
        live["private_pin"] = {"key": "test"}
    if fault == "binding":
        live["chrome_pid"] += 1
    if fault == "incarnation":
        live["chrome_incarnation"] = "1.6"
    if fault == "window":
        live["window_id"] += 1
    box = (20, 80, 600, 400)
    state = SimpleNamespace(pid=111, window_id=351, dir=str(tmp_path), last_url=url, status="open",
                            pending=None, secret_names=[], browser_target=pin, browser_holder=record,
                            coordination_token="claim", filmed=Filmed((20, 20, 600, 460), box).to_record())
    browser = SimpleNamespace(_state=lambda: state, session=tmp_path, check=lambda: None, result={"evidence": {}})
    evidence = SimpleNamespace(url=url, settled=lambda *_: None)
    events = []

    def catalog(identity, digest):
        assert identity == live and digest == holder._page_digest(pin["target"], url)
        events.append("catalog")
        return fault != "page"

    def prepare(ref, validate, journal):
        validate()
        events.append("focus")
        validate()

    monkeypatch.setattr(guest, "isolated", lambda: None)
    monkeypatch.setattr(guest.coordination, "Coordinator", lambda: SimpleNamespace(claim=lambda *a, **k: nullcontext()))
    monkeypatch.setattr(guest.coordination, "activated", lambda _: nullcontext())
    monkeypatch.setattr(guest, "independent_pointer", lambda: (100, 100))
    monkeypatch.setattr(guest, "scene_guard", lambda *a: None)
    monkeypatch.setattr(guest.linux_filmed, "_read_window_once", lambda *a: SimpleNamespace(basis="x11_isolated"))
    monkeypatch.setattr(guest.linux_filmed, "_web_area_identity", lambda *a, **k: ((":1.5", "/app"), box))
    monkeypatch.setattr(holder, "holder_live", lambda _: live)
    monkeypatch.setattr(holder, "exclusive_page", lambda *a: live["launch_identity"]["new_process"])
    monkeypatch.setattr(holder, "_exclusive_catalog", catalog)
    monkeypatch.setattr(holder, "devtools_clients", lambda port: [{"pid": 202 if fault == "client" else 201}])
    monkeypatch.setattr(guest, "_prepare_once", prepare)
    with (nullcontext() if fault == "none" else pytest.raises(Blocked)):
        guest.prepare_document(browser, evidence)
    if fault == "none":
        assert events == ["catalog", "catalog", "focus", "catalog"]
    else:
        assert "focus" not in events


def test_linux_rehearsal_cannot_credit_a_typing_motion_for_an_unmeasured_save():
    from scripts.linux.portable_desktop import Blocked
    from scripts.linux.portable_journey import ORDER, complete, summarize

    steps = [
        {"stage": stage, "arrival": "gesture_unassessed" if stage in {"City", "save"} else "pointer_arrived",
         "focus_observed": stage.startswith("focus_"), "application_effect": "confirmed"}
        for stage in ORDER
    ]
    report = summarize({"journey_steps": steps, "form_backend_identity": "matched", "stage": "save"})
    assert report["arrived"] == 7
    with pytest.raises(Blocked, match="journey_incomplete"):
        complete(report)

@pytest.mark.parametrize(("when", "fault", "reason"), [
    ("preflight", "moved", "setup_displaced"),
    ("helper-start", "moved", "setup_displaced"),
    ("preflight", "button", "setup_contended"),
    ("helper-start", "unreadable", "setup_unreadable"),
    ("preflight", "changed", "setup_not_fresh"),
])
def test_rehearsal_preserves_original_mark_across_recorder_start(
    tmp_path, monkeypatch, capsys, when, fault, reason
):
    from jevdual import drag, filmed, preflight

    from evals.film_recorder import mark
    from evals.film_take import __main__ as rehearsal
    from evals.film_take import host
    from tests.test_film_take import SENTINEL, rehearsal_world
    from tests.test_pointer_delivery import Clock, DelayedPoster

    w = rehearsal_world(tmp_path, monkeypatch)
    clock = Clock()
    poster = DelayedPoster(clock, delay=0.03)
    poster.pointer = (500.0, 400.0)
    location = poster.location

    def position():
        if when in w.events and fault == "unreadable":
            raise OSError(SENTINEL)
        if when in w.events and fault == "moved":
            return 481., 391.
        return location()

    def invoke(env, command, args):
        reply = w.invoke(env, command, args)
        if command == when and fault == "changed":
            path = w.root / "session" / "session.json"
            state = json.loads(path.read_bytes())
            state["filmed"]["last_pointer"] = [481., 391.]
            path.write_text(json.dumps(state))
        return reply

    def scene(*_args, **kw):
        if kw.get("delivered"):
            w.page.send("sample")

    monkeypatch.setattr(host, "_invoke", invoke)
    monkeypatch.setattr(drag, "MonotonicClock", lambda: clock)
    monkeypatch.setattr(drag, "default_poster", lambda: poster)
    monkeypatch.setattr(filmed, "browser_scene_change", scene)
    monkeypatch.setattr(mark, "_free_pointer", lambda: not (fault == "button" and when in w.events))
    monkeypatch.setattr(preflight, "_read_pointer", location)
    monkeypatch.setattr(poster, "location", position)
    code = rehearsal.main([*w.args(profile="legacy"), "--starting-mark"])
    output = capsys.readouterr()
    assert SENTINEL not in output.out + output.err
    report = json.loads(output.out)
    assert code != 0 and report.get("error") == reason, (report, w.events)
    assert ("helper-start" in w.events) == (when == "helper-start")
    assert "take begin" not in w.events and not w.inputs
    assert poster.moves() == 1 and all(report["cleanup"].values())
    assert not (w.root / "capture" / "geometry.json").exists()
    assert not (w.root / "export").exists()


def test_kde_missing_pipewire_response2_preserves_restore_token_and_reports_backend_error(
    tmp_path, monkeypatch, capsys
):
    """Observed KDE 5.27 missing PipeWire response=2 fault (FWLP5 / kde-f2a3007f.json).

    Drives real ``footwork linux-dev-qualify --surface portal --execute-live --allow-portal-session``
    and real ``PortalRemoteDesktopPoster(token_path=...)`` against a fake Jeepney session bus
    modeling xdg-desktop-portal 1.18.4 frontend v2 XML over xdg-desktop-portal-kde 5.27.11 v1
    backend returning ``Response(2, {})`` on ``RemoteDesktop.Start``.
    """
    import itertools
    import sys
    import types
    from collections import deque
    from enum import Enum

    from jevdual import linux_dev_qualify, linux_portal_pointer

    class _MessageType(Enum):
        method_call = 1
        method_return = 2
        error = 3
        signal = 4

    class _Header:
        def __init__(self, mtype, fields):
            self.message_type = mtype
            self.fields = dict(fields)

    class _Message:
        def __init__(self, mtype, fields, body=()):
            self.header = _Header(mtype, fields)
            self.body = body

    class _DBusAddress:
        def __init__(self, object_path, *, bus_name=None, interface=None):
            self.object_path = object_path
            self.bus_name = bus_name
            self.interface = interface

    class _MatchRule:
        def __init__(self, *, type=None, interface=None, member=None, path=None):
            self.type = type
            self.interface = interface
            self.member = member
            self.path = path

    def _new_method_call(addr, method, signature="", body=()):
        return _Message(
            _MessageType.method_call,
            {1: addr.object_path, 2: addr.interface, 3: method, 6: addr.bus_name, 8: signature},
            body,
        )

    class _MessageBus:
        def AddMatch(self, rule):
            return _Message(
                _MessageType.method_call,
                {1: "/org/freedesktop/DBus", 2: "org.freedesktop.DBus", 3: "AddMatch", 6: "org.freedesktop.DBus"},
                (rule,),
            )

        def RemoveMatch(self, rule):
            return _Message(
                _MessageType.method_call,
                {1: "/org/freedesktop/DBus", 2: "org.freedesktop.DBus", 3: "RemoveMatch", 6: "org.freedesktop.DBus"},
                (rule,),
            )

        def ListNames(self):
            return _Message(
                _MessageType.method_call,
                {1: "/org/freedesktop/DBus", 2: "org.freedesktop.DBus", 3: "ListNames", 6: "org.freedesktop.DBus"},
                (),
            )

    frontend_xml = (
        "<node>"
        '<interface name="org.freedesktop.portal.RemoteDesktop">'
        '<method name="CreateSession"/><method name="SelectDevices"/><method name="Start"/>'
        '<method name="ConnectToEIS"/><method name="NotifyPointerMotionAbsolute"/>'
        '<property name="AvailableDeviceTypes" type="u" access="read"/>'
        '<property name="version" type="u" access="read"/>'
        "</interface>"
        '<interface name="org.freedesktop.portal.ScreenCast">'
        '<method name="SelectSources"/>'
        "</interface>"
        "</node>"
    )
    kde_backend_xml = (
        "<node>"
        '<interface name="org.freedesktop.impl.portal.RemoteDesktop">'
        '<method name="CreateSession"/><method name="SelectDevices"/><method name="Start"/>'
        '<method name="NotifyPointerMotionAbsolute"/>'
        '<property name="AvailableDeviceTypes" type="u" access="read"/>'
        '<property name="version" type="u" access="read"/>'
        "</interface>"
        "</node>"
    )

    events = []

    class _FakeKdeBusConnection:
        def __init__(self, bus="SESSION", enable_fds=False):
            self.bus = bus
            self.enable_fds = enable_fds
            self.unique_name = ":1.77"
            self.outgoing_serial = itertools.count(1)
            self._inbox = deque()
            self._closed = False
            self._session_counter = 0

        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            self.close()

        def close(self):
            self._closed = True

        def _dispatch(self, msg, serial):
            dest = msg.header.fields.get(6)
            iface = msg.header.fields.get(2)
            member = msg.header.fields.get(3)
            path = msg.header.fields.get(1)
            events.append((dest, iface, member, path))
            sender = self.unique_name.lstrip(":").replace(".", "_")

            if dest == "org.freedesktop.DBus":
                if member == "ListNames":
                    self._inbox.append(
                        _Message(
                            _MessageType.method_return,
                            {5: serial},
                            (["org.freedesktop.portal.Desktop", "org.freedesktop.impl.portal.desktop.kde", "org.kde.KWin"],),
                        )
                    )
                    return
                self._inbox.append(_Message(_MessageType.method_return, {5: serial}, ()))
                return

            if iface == "org.freedesktop.DBus.Introspectable" and member == "Introspect":
                xml = kde_backend_xml if dest == "org.freedesktop.impl.portal.desktop.kde" else frontend_xml
                self._inbox.append(_Message(_MessageType.method_return, {5: serial}, (xml,)))
                return

            if iface == "org.freedesktop.DBus.Properties" and member == "GetAll":
                target_iface = msg.body[0] if msg.body else ""
                if dest == "org.freedesktop.impl.portal.desktop.kde" and target_iface == "org.freedesktop.impl.portal.RemoteDesktop":
                    props = {"version": ("u", 1), "AvailableDeviceTypes": ("u", 7)}
                else:
                    props = {"version": ("u", 2), "AvailableDeviceTypes": ("u", 7)}
                self._inbox.append(_Message(_MessageType.method_return, {5: serial}, (props,)))
                return

            if iface == "org.freedesktop.portal.Session" and member == "Close":
                self._inbox.append(_Message(_MessageType.method_return, {5: serial}, ()))
                return

            if iface == "org.freedesktop.portal.Request" and member == "Close":
                self._inbox.append(_Message(_MessageType.method_return, {5: serial}, ()))
                return

            if member == "CreateSession":
                opts = msg.body[0]
                tok = opts["handle_token"][1]
                req_path = f"/org/freedesktop/portal/desktop/request/{sender}/{tok}"
                self._session_counter += 1
                sess_path = f"/org/freedesktop/portal/desktop/session/{sender}/fws_kde_{self._session_counter}"
                self._inbox.append(_Message(_MessageType.method_return, {5: serial}, (req_path,)))
                self._inbox.append(
                    _Message(
                        _MessageType.signal,
                        {1: req_path, 2: "org.freedesktop.portal.Request", 3: "Response"},
                        (0, {"session_handle": ("s", sess_path)}),
                    )
                )
                return

            if member in ("SelectDevices", "SelectSources"):
                opts = msg.body[1]
                tok = opts["handle_token"][1]
                req_path = f"/org/freedesktop/portal/desktop/request/{sender}/{tok}"
                self._inbox.append(_Message(_MessageType.method_return, {5: serial}, (req_path,)))
                self._inbox.append(
                    _Message(
                        _MessageType.signal,
                        {1: req_path, 2: "org.freedesktop.portal.Request", 3: "Response"},
                        (0, {}),
                    )
                )
                return

            if member == "Start":
                opts = msg.body[2]
                tok = opts["handle_token"][1]
                req_path = f"/org/freedesktop/portal/desktop/request/{sender}/{tok}"
                self._inbox.append(_Message(_MessageType.method_return, {5: serial}, (req_path,)))
                # Real KDE 5.27 without PipeWire returns response=2 (OTHER / backend error).
                self._inbox.append(
                    _Message(
                        _MessageType.signal,
                        {1: req_path, 2: "org.freedesktop.portal.Request", 3: "Response"},
                        (2, {}),
                    )
                )
                return

            self._inbox.append(
                _Message(
                    _MessageType.error,
                    {4: "org.freedesktop.DBus.Error.UnknownMethod", 5: serial},
                    (f"unexpected {iface}.{member}",),
                )
            )

        def send(self, msg, serial=None):
            if serial is None:
                serial = next(self.outgoing_serial)
            self._dispatch(msg, serial)

        def receive(self, timeout=None):
            if not self._inbox:
                raise TimeoutError("no queued D-Bus messages")
            return self._inbox.popleft()

        def send_and_get_reply(self, msg, timeout=None):
            serial = next(self.outgoing_serial)
            self._dispatch(msg, serial)
            while self._inbox:
                reply = self._inbox.popleft()
                if reply.header.fields.get(5) == serial:
                    return reply
            raise TimeoutError("no matching reply")

    jeepney_pkg = types.ModuleType("jeepney")
    jeepney_pkg.DBusAddress = _DBusAddress
    jeepney_pkg.MatchRule = _MatchRule
    jeepney_pkg.MessageType = _MessageType
    jeepney_pkg.new_method_call = _new_method_call
    jeepney_bus = types.ModuleType("jeepney.bus_messages")
    jeepney_bus.message_bus = _MessageBus()
    jeepney_io = types.ModuleType("jeepney.io")
    jeepney_blocking = types.ModuleType("jeepney.io.blocking")
    jeepney_blocking.open_dbus_connection = lambda bus="SESSION", enable_fds=False: _FakeKdeBusConnection(
        bus=bus, enable_fds=enable_fds
    )
    monkeypatch.setitem(sys.modules, "jeepney", jeepney_pkg)
    monkeypatch.setitem(sys.modules, "jeepney.bus_messages", jeepney_bus)
    monkeypatch.setitem(sys.modules, "jeepney.io", jeepney_io)
    monkeypatch.setitem(sys.modules, "jeepney.io.blocking", jeepney_blocking)

    runtime_dir = tmp_path / "run"
    runtime_dir.mkdir(mode=0o700)
    (runtime_dir / "wayland-0").write_text("", encoding="utf-8")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(runtime_dir))
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/tmp/fake-kde-portal-bus")
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "KDE")
    monkeypatch.setattr(linux_dev_qualify.sys, "platform", "linux")

    # 1) Real Footwork CLI command: `footwork linux-dev-qualify --surface portal --execute-live --allow-portal-session --json`
    rc = cli.main(
        ["linux-dev-qualify", "--surface", "portal", "--execute-live", "--allow-portal-session", "--json"]
    )
    out = capsys.readouterr().out
    report = json.loads(out)
    assert rc == linux_dev_qualify.EXIT_FAILED
    assert report["host"]["portal_remote_desktop_available"] is True
    portal_surface = report["surfaces"][0]
    assert portal_surface["status"] == "failed"
    assert portal_surface["evidence"]["code"] == "portal_backend_error"
    assert report["host"]["portal_backend_eis_supported"] is False

    # 2) Real production PortalRemoteDesktopPoster with a pre-existing valid 0600 restore token:
    # KDE missing-PipeWire response=2 must preserve the token, close the session, and never retry or post input.
    events.clear()
    tok_path = tmp_path / "kde-restore-token.json"
    original_secret = "VALID_KDE_RESTORE_TOKEN_PRESERVE_ME"
    linux_portal_pointer.save_restore_token(tok_path, linux_portal_pointer.RedactedToken(original_secret))

    with pytest.raises(linux_portal_pointer.PortalRemoteDesktopUnavailable) as exc_info:
        linux_portal_pointer.PortalRemoteDesktopPoster(token_path=tok_path)

    assert not isinstance(exc_info.value, linux_portal_pointer.PortalGrantRevoked)
    assert exc_info.value.code == "portal_backend_error"
    kept = linux_portal_pointer.load_restore_token(tok_path)
    assert kept is not None and kept.reveal() == original_secret
    assert sum(1 for _d, _i, m, _p in events if m == "Start") == 1
    assert sum(1 for _d, i, m, _p in events if i == "org.freedesktop.portal.Session" and m == "Close") == 1
    assert not any(m.startswith("Notify") for _d, _i, m, _p in events)


def test_operator_preserves_xvfb_testing_chrome_class_and_requires_the_exact_owner(monkeypatch):
    from types import SimpleNamespace

    from evals.film_recorder import RecordingRefused, operator
    from scripts.linux import portable_capture as adapter

    film = SimpleNamespace(content=(40, 100, 1100, 760))
    hit = {"window_id": 414, "pid": 988, "override_redirect": False, "app_class": "Chromium-browser"}
    monkeypatch.setattr(adapter, "active_window", lambda _: 414)
    monkeypatch.setattr(adapter.linux_x11, "window_at", lambda _: hit)
    value = adapter._client_window(988, 414, film)
    scene = operator._X11Scene(988, 414, (40, 40, 1100, 820), film.content, 1, (1100, 760, 1), value)
    frames = {"timebase": {"num": 1, "den": 1}, "rows": [{"display_host_ticks": 20}],
              "clock_pairs": [{"host_ticks": 10, "wall_unix_ns": 31}, {"host_ticks": 30, "wall_unix_ns": 51}]}
    assert operator._native_target(scene, frames) == {
        "window_id": 414, "bundle_id": "Chromium-browser"
    }
    for key, wrong in (("window_id", 415), ("pid", 989), ("app_class", "Chromium-browser-twin"),
                       ("override_redirect", True)):
        with monkeypatch.context() as wrong_scene:
            wrong_scene.setitem(hit, key, wrong)
            with pytest.raises(RecordingRefused, match="x11_owner"):
                adapter._client_window(988, 414, film)


@pytest.mark.parametrize("ticks", [[], [5], [12, 41], [5, 27], [41, 5], [5, 31]])
def test_operator_clock_samples_must_enclose_the_original_linux_frames(ticks):
    from evals.film_recorder import RecordingRefused, operator

    scene = operator._X11Scene(988, 414, (40, 40, 1100, 820), (40, 100, 1100, 760), 1,
                               (1100, 760, 1), "Chromium-browser")
    frames = {"version": 1, "timescale": 30, "timebase": {"num": 1, "den": 1},
              "rows": [{"index": i, "pts": i, "display_host_ticks": t} for i, t in enumerate([10, 20, 30])],
              "clock_pairs": [{"host_ticks": t, "wall_unix_ns": t + 1000} for t in ticks]}
    if ticks == [5, 31]:
        assert operator._native_target(scene, frames)["bundle_id"] == "Chromium-browser"
    else:
        with pytest.raises(RecordingRefused, match="x11_clock_evidence"):
            operator._native_target(scene, frames)


def test_guest_recorder_success_waits_for_capacity_and_process_cleanup(tmp_path, monkeypatch):
    from contextlib import nullcontext
    from types import SimpleNamespace

    from scripts.linux import portable_input as guest

    monkeypatch.chdir(tmp_path)
    for name in ("FOOTWORK_SESSION", "FOOTWORK_BROWSER_HOLDER", "TMPDIR"):
        monkeypatch.setenv(name, "")
    monkeypatch.setattr(guest, "isolated", lambda: None)
    monkeypatch.setattr(guest.platform, "freedesktop_os_release", lambda: {"PRETTY_NAME": "synthetic"})
    monkeypatch.setattr(guest, "version", lambda _: "1")
    monkeypatch.setattr(guest.browser_driver, "chrome_executable", lambda: "chrome")
    monkeypatch.setattr(guest.browser_driver, "chrome_pid", lambda: None)
    monkeypatch.setattr(guest, "command", lambda *_: "1.0.0.1")
    monkeypatch.setattr(guest, "owned_process", lambda _: nullcontext())
    monkeypatch.setattr(guest, "until", lambda _: None)
    monkeypatch.setattr(guest, "start_accessibility", lambda _: None)
    monkeypatch.setattr(guest, "chrome_process", lambda *a, **kw: nullcontext())
    monkeypatch.setattr(guest, "serving", lambda *a, **kw: nullcontext(
        SimpleNamespace(info=lambda: {"url": "http://127.0.0.1/"})
    ))

    def measured(result, *args, **kwargs):
        result["checks"].update(operator=True, done=True, released=True)

    monkeypatch.setattr(guest, "measure", measured)
    guest.run("capture_probe", "1" * 40)
    pending = json.loads((tmp_path / "receipt.json").read_text())
    assert pending["checks"]["cleanup"] is True
    assert pending["arm_passed"] is False

    from scripts.linux.portable_supervisor import assess

    assert assess(pending, before=1, after=1, drained=True)["arm_passed"] is True
    for after, drained in ((2, True), (1, False), (0, True)):
        blocked = assess(pending, before=1, after=after, drained=drained)
        assert blocked["arm_passed"] is False
        assert blocked["qualified"] is False
    assert pending["arm_passed"] is False


def test_target_catalog_does_not_appear_as_another_recording_controller(monkeypatch, tmp_path):
    import json
    import threading
    from concurrent.futures import ThreadPoolExecutor
    from pathlib import Path

    from jevdual import browser_driver, browser_session_holder, browser_target

    from scripts.linux import portable_capture as capture

    class CompletedCensus(Exception):
        pass

    (tmp_path / "runtime").mkdir(mode=0o700)
    runtime = tmp_path / "runtime"
    st = runtime.stat()
    executable = tmp_path / "browser"
    executable.touch()
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("TMPDIR", str(runtime))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(runtime))
    monkeypatch.setenv("FOOTWORK_X11_CATALOG_GUARD", f"{st.st_dev}:{st.st_ino}")
    monkeypatch.setenv("FOOTWORK_CHROME_EXECUTABLE", str(executable))
    profile = str(tmp_path / "chrome")
    holder = {"pid": 111, "start": 22, "boot": "boot", "runtime": str(runtime)}
    pin = {"pid": 222, "port": 3128, "profile": profile, "incarnation": 33, "target": "T"}
    url = "http://127.0.0.1:3129/" + "a" * 32 + "/"
    owner = {"browser_holder": holder, "browser_target": pin, "pid": 222, "window_id": 17, "last_url": url,
                 "coordination_token": "local"}
    state = SimpleNamespace(**owner, mode="browser", status="open", dir=str(tmp_path / "session"),
                            posture="exclusive_desktop", filmed={"profile": "natural"}, pending={}, secret_names=[])
    live = dict(holder, chrome_pid=222, window_id=17, chrome_incarnation="33")
    browser = SimpleNamespace(owner=owner, channel=threading.Lock(), session=Path(state.dir))
    monkeypatch.setattr(capture, "_display", lambda: ())
    observer = capture._Window(browser, "harbor")
    assert observer.profile == "natural"
    monkeypatch.setattr(capture, "load_session", lambda _: state)
    monkeypatch.setattr(capture, "psutil", SimpleNamespace(Process=lambda _: SimpleNamespace(exe=lambda: executable)))
    monkeypatch.setattr(capture.scope, "_reservation", lambda _: None)
    monkeypatch.setattr(browser_session_holder, "holder_live", lambda _: live)
    monkeypatch.setattr(browser_driver, "chrome_pid", lambda: pin["pid"])
    monkeypatch.setattr(browser_driver, "_incarnation", lambda _: pin["incarnation"])
    monkeypatch.setattr(browser_driver, "PROFILE_DIR", tmp_path / "chrome")
    monkeypatch.setattr(browser_driver, "PORT", pin["port"])
    reading, ready, observed = threading.Event(), threading.Event(), threading.Event()
    history = []

    def clients(_):
        observed.set()
        history.append("scan")
        return [holder, {"pid": 333}] if reading.is_set() else [holder]

    class Catalog:
        def open(self, url, timeout):
            assert url == "http://127.0.0.1:3128/json/list"
            return self

        def __enter__(self):
            return self

        def read(self, _):
            reading.set()
            assert ready.wait(2)
            observed.wait(0.05)
            return json.dumps([{"type": "page", "id": "T", "url": url}]).encode()

        def __exit__(self, *_):
            history.append("closed")
            reading.clear()

    def complete(*_args):
        raise CompletedCensus

    monkeypatch.setattr(browser_target, "build_opener", lambda *_: Catalog())
    monkeypatch.setattr(browser_session_holder, "devtools_clients", clients)
    monkeypatch.setattr(capture.scope, "_get", complete)
    with observer.browser.channel, ThreadPoolExecutor(max_workers=1) as pool:
        request = pool.submit(browser_target._resolve, 222, url, pin)
        assert reading.wait(2)
        ready.set()
        with pytest.raises(CompletedCensus):
            observer._snapshot(False)
        assert request.result(timeout=2) == (pin, url)
    assert history == ["closed", "scan"]


@pytest.mark.parametrize("fault", [
    "none", "typed", "already", "hover", "silent", "missing-document", "bad-ack",
    "refocused", "moved", "unmeasured", "private", "incomplete", "silent-status",
    "dialog", "page-absent", "page-blurred-before", "page-unknown-after", "not-plain",
])
def test_filmed_focus_only_click_proves_same_field_transition(tmp_path, monkeypatch, fault):
    """A menu diff cannot see focus. Exercise the real filmed click and the command's receipt."""
    import json

    from jevdual import browser_driver
    from jevdual.effectors.base import BrowserReply
    from jevdual.filmed import Filmed

    from tests.test_film_journey import rehearsal_visit
    from tests.test_film_take import approach

    cls = browser_driver.BrowserBridge
    click = cls.act
    w = rehearsal_visit(tmp_path, monkeypatch)
    observe = cls.observe
    fake_act = cls.act
    base_locate = cls._locate
    in_click = False

    async def read(bridge, **kwargs):
        menu = await observe(bridge, **kwargs)
        if fault != "missing-document":
            for cid, fp in menu.fingerprints.items():
                fp["backend_document"] = "a" * 64
                if fault != "not-plain":
                    fp["isolated_plain_field"] = True
                if fault == "refocused" and fp["label"] == w.page.focus:
                    menu.control_states[cid]["focused"] = False
        return menu

    async def locate(bridge, ref, point=None):
        box, reason, block = await base_locate(bridge, ref)
        if not in_click and block["focused"] and fault in ("moved", "unmeasured"):
            # A background helper status can arrive between invocation and readback.
            w.protocol("status", {"result": {}})
        if fault != "page-absent" and (fault != "page-unknown-after" or in_click):
            block["page_focused"] = not (fault == "page-blurred-before" and in_click)
        if in_click:
            if fault == "already" or fault == "hover" and point is not None:
                block["focused"] = True
            if fault == "silent":
                block.pop("focused")
        elif block["focused"] and w.page.view == "projects" and w.current_command == "do click":
            if fault == "moved":
                box = (80, *box[1:])
            if fault == "unmeasured":
                block.pop("focused")
        return box, reason, block

    async def move(film, *args, **kwargs):
        approach(film)

    async def position(film):
        return film.viewport(110.0, 92.5)

    async def noop(*args, **kwargs):
        return None

    async def act(bridge, nm, op, cid, text, **kwargs):
        nonlocal in_click
        candidate = nm.menu.candidate(cid)
        if op != "click" or candidate.role != "textbox":
            return await fake_act(bridge, nm, op, cid, text, **kwargs)

        async def delivered(*, ref, filmed_point, **args):
            assert ref == nm.refs[cid] and filmed_point == (110.0, 92.5)
            w.sent.append(("click", candidate.label))
            w.page.focus = candidate.label
            w.page.send("sample")
            w.page.send("sample")
            if fault in ("typed", "incomplete", "silent-status", "dialog"):
                from tests.test_filmed_outcome_reporting import COMPLETED, DIALOG, UNFOCUSED

                ack = COMPLETED.format(ext=ref, tab_id=bridge.tab_id)
                if fault == "incomplete":
                    ack += UNFOCUSED
                if fault == "dialog":
                    ack = DIALOG.format("alert", "1", ext=ref, tab_id=bridge.tab_id)
                if fault == "silent-status":
                    return BrowserReply(None, ack, False)
                return BrowserReply(None, ack, False, {"effect": "unverifiable", "summary": ack},
                                    effect="unverifiable")
            ack = "unrecognized click" if fault == "bad-ack" else f"clicked {ref}"
            return BrowserReply("ok", ack, False, dispatched=None)

        original, pin = bridge.operations, bridge.target_pin
        bridge.operations = SimpleNamespace(click=delivered)
        if fault == "private":
            bridge.target_pin = {**(pin or {}), "private_grant": "withheld"}
        in_click = True
        try:
            result = await click(bridge, nm, op, cid, text, **kwargs)
            if fault in ("silent-status", "incomplete", "dialog", "not-plain", "page-blurred-before"):
                assert result.unfocused_field is None
            return result
        finally:
            in_click = False
            bridge.operations, bridge.target_pin = original, pin

    monkeypatch.setattr(cls, "observe", read)
    monkeypatch.setattr(cls, "act", act)
    monkeypatch.setattr(cls, "_locate", locate)
    monkeypatch.setattr(cls, "_validate_pin", noop)
    monkeypatch.setattr(Filmed, "approach", move)
    monkeypatch.setattr(Filmed, "pointer", position)
    monkeypatch.setattr(Filmed, "held", noop)
    if fault in ("incomplete", "dialog"):
        from evals.film_take import Refused

        stop = "do_refused" if fault == "dialog" else "action_trace_mismatch"
        with pytest.raises(Refused, match=stop):
            w.run()
        assert w.sent[-1] == ("click", "Name") and len(w.sent) == 5
        assert not (w.root / "export").exists()
        events = [json.loads(line) for line in (w.root / "session" / "take-events.jsonl").read_bytes().splitlines()]
        final = [e for e in events if e.get("action_id") == next(
            x["action_id"] for x in reversed(events) if x["what"] == "action_start"
        )]
        assert any(e["what"] in ("pressed", "click_returned") for e in final) is (fault == "incomplete")
        return
    w.run()
    assert len(w.sent) == 9 and w.sent[4:8] == [
        ("click", "Name"), ("type", "Name"), ("click", "City"), ("type", "City"),
    ]
    rows = [json.loads(line) for line in (w.root / "export" / "session.jsonl").read_bytes().splitlines()]
    receipts = [row for row in rows if row["kind"] == "receipt"]
    verified = fault in ("none", "typed")
    for idx in (4, 6):
        assert receipts[idx]["effect"] == ("confirmed" if verified else "suspected_noop")
        assert (receipts[idx].get("code") == "field_focus_changed") is verified


@pytest.mark.parametrize("during", ["discovery", "read", "shutdown"])
def test_film_recorder_census_in_a_transient_field_reader(tmp_path, monkeypatch, during):
    """The holder is alone, but one connection can vanish between the socket and owner reads."""
    import asyncio
    import threading
    from concurrent.futures import ThreadPoolExecutor
    from types import SimpleNamespace

    from jevdual import browser_driver, browser_session_holder, browser_target
    from jevdual.effectors import typed_input

    from scripts.linux.portable_capture import _only_controller

    runtime = tmp_path / "runtime"
    runtime.mkdir(mode=0o700)
    pin = runtime.stat()
    for k in ("XDG_RUNTIME_DIR", "TMPDIR"):
        monkeypatch.setenv(k, str(runtime))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("FOOTWORK_X11_CATALOG_GUARD", f"{pin.st_dev}:{pin.st_ino}")
    ready = threading.Event()
    scanning = threading.Event()
    started = threading.Event()
    history = []

    def pause(phase):
        if phase != during:
            return
        history.append("entered")
        ready.set()
        assert started.wait(2)
        scanning.wait(0.1)
        history.append("left")

    def clients(port):
        assert port == 1234
        history.append("scan")
        scanning.set()
        if during != "read" and "left" not in history:
            return None
        return [{"pid": 117}]

    class Discovery:
        status = 200

        def request(self, verb, path):
            assert (verb, path) == ("GET", "/json/version")

        def getresponse(self):
            return self

        def read(self, limit):
            pause("discovery")
            return b'{"webSocketDebuggerUrl":"ws://127.0.0.1:1234/devtools/browser/abc"}'

        def close(self):
            history.append("http_closed")

    class Reader:
        @classmethod
        async def open(cls, url, timeout):
            return cls()

        async def close(self):
            pause("shutdown")
            history.append("reader_closed")

    async def locate(**kwargs):
        payload = {"locate": {"focused": True, "page_focused": True}}
        return SimpleNamespace(status="ok", refused=False, payload=payload)

    async def resolve(*args, **kwargs):
        pass

    async def read(*args):
        pause("read")
        return "checked"

    monkeypatch.setattr(typed_input, "HTTPConnection", lambda *a, **k: Discovery())
    monkeypatch.setattr(typed_input, "CdpConnection", Reader)
    monkeypatch.setattr(typed_input, "_read", read)
    monkeypatch.setattr(browser_target, "resolve", resolve)
    monkeypatch.setattr(browser_driver, "located_rect", lambda *_: ((2, 3, 50, 30), None))
    monkeypatch.setattr(browser_session_holder, "devtools_clients", clients)
    with ThreadPoolExecutor(max_workers=1) as pool:
        task = pool.submit(asyncio.run, typed_input.inspect_typing(
            SimpleNamespace(locate=locate), target_id="test", tab_id="only", ref="1",
            pin={"pid": 99, "port": 1234}, url="http://127.0.0.1/", filmed_point=[25, 15],
            expected="", units=1, multiline=False, preserve=False,
        ))
        assert ready.wait(2)
        started.set()
        _only_controller(1234, 117)
        assert task.result(timeout=2) == "checked"
    assert history.count("http_closed") == history.count("reader_closed") == history.count("scan") == 1
    if during == "read":
        assert history.index("entered") < history.index("scan") < history.index("left")
    else:
        assert history.index("http_closed" if during == "discovery" else "reader_closed") < history.index("scan")


def test_film_census_does_not_treat_an_unattributed_socket_as_holder_only(tmp_path):
    from jevdual import browser_session_holder as holder

    net = tmp_path / "net"
    net.mkdir()
    (net / "tcp").write_text("header\n" + "".join(
        f"{n}: 0100007F:C001 0100007F:04D2 01 00000000:00000000 00:00000000 00000000 1000 0 {n} 1\n"
        for n in (10, 11)
    ))
    directory = tmp_path / "117" / "fd"
    directory.mkdir(parents=True)
    (directory / "8").symlink_to("socket:[10]")
    # No EACCES is necessary. A connection can simply close before the FD listing.
    assert holder._linux_proc_devtools_clients(1234, proc_root=tmp_path) is None


@pytest.mark.parametrize("large", [True, False])
def test_native_gtk_writer_on_hyprland_requires_exact_full_tree_and_one_scratch_append(
    world, monkeypatch, tmp_path, capsys, large
):
    from jevdual import linux_ax, linux_wayland_writer

    from tests.test_linux_wayland_writer import _proc_identity, _snapshot, native_gtk_window

    client, bus = native_gtk_window(large=large)

    class FixtureBus(linux_ax._Bus):
        def __new__(cls):
            return bus

    monkeypatch.setattr(linux_ax, "_Bus", FixtureBus)
    monkeypatch.setattr(linux_wayland_writer, "_default_hyprland_snapshot", lambda: _snapshot([client]))
    monkeypatch.setattr(linux_wayland_writer, "_default_process_identity", _proc_identity)
    doc = tmp_path / "Scratch.odt"
    doc.write_text("fixture")
    code = cli.main([
        "wayland-writer", "append", "--address", client.address, "--document-name", doc.name,
        "--authorize-scratch-edit", "--scratch-dir", str(tmp_path), "--document-path", str(doc),
        "--text", " checked", "--expect-text", "Footwork scratch 481",
    ])
    result = capsys.readouterr()
    assert code == 0, (result.out, result.err)
    assert json.loads(result.out)["result"]["outcome"] == "confirmed"
    assert bus.paragraphs == ["Footwork scratch 481 checked"]
    assert bus.writes == [("InsertText", (20, " checked", 8))]
    assert not world.tool_calls


def test_native_gtk_writer_with_pinned_offscreen_fillers(world, monkeypatch, tmp_path, capsys):
    from jevdual import linux_ax, linux_wayland_writer

    from tests.test_linux_wayland_writer import (
        _proc_identity,
        _snapshot,
        inactive_popovers,
        native_gtk_window,
    )

    client, bus = native_gtk_window(large=True)
    inactive_popovers(bus)

    class FixtureBus(linux_ax._Bus):
        def __new__(cls):
            return bus

    monkeypatch.setattr(linux_ax, "_Bus", FixtureBus)
    monkeypatch.setattr(linux_wayland_writer, "_default_hyprland_snapshot", lambda: _snapshot([client]))
    monkeypatch.setattr(linux_wayland_writer, "_default_process_identity", _proc_identity)
    doc = tmp_path / "Scratch.odt"
    doc.write_text("fixture")
    code = cli.main([
        "wayland-writer", "append", "--address", client.address, "--document-name", doc.name,
        "--authorize-scratch-edit", "--scratch-dir", str(tmp_path), "--document-path", str(doc),
        "--text", " checked", "--expect-text", "Footwork scratch 481",
    ])
    result = capsys.readouterr()
    assert code == 0, (result.out, result.err)
    assert json.loads(result.out)["result"]["outcome"] == "confirmed"
    assert bus.paragraphs == ["Footwork scratch 481 checked"]
    assert bus.writes == [("InsertText", (20, " checked", 8))]
    assert not world.tool_calls


@pytest.mark.parametrize("standalone", [False, True])
def test_wayland_writer_requires_custody_before_edit(world, monkeypatch, capsys, standalone):
    import asyncio

    from jevdual import coordination, linux_ax, linux_wayland_writer, linux_wayland_writer_cli

    from tests.test_linux_wayland_writer import _proc_identity, _snapshot, native_gtk_window

    client, bus = native_gtk_window()

    class FixtureBus(linux_ax._Bus):
        def __new__(cls):
            return bus

    monkeypatch.setattr(linux_ax, "_Bus", FixtureBus)
    monkeypatch.setattr(linux_wayland_writer, "_default_hyprland_snapshot", lambda: _snapshot([client]))
    monkeypatch.setattr(linux_wayland_writer, "_default_process_identity", _proc_identity)
    args = [
        "append", "--address", client.address, "--document-name", "Scratch.odt", "--text", " checked",
        "--expect-text", "Footwork scratch 481", "--authorize-scratch-edit",
    ]
    claim = coordination.Coordinator().claim("other-client", ["desktop"])
    asyncio.run(claim.__aenter__())
    try:
        code = linux_wayland_writer_cli.main(args) if standalone else cli.main(["wayland-writer", *args])
        assert bus.writes == [] and not world.tool_calls and bus.paragraphs == ["Footwork scratch 481"]
        result = json.loads(capsys.readouterr().out)
        assert code == 4 and result["code"] == "writer_custody_unavailable"
        assert result["outcome"] == "refused" and result["dispatched"] is False
    finally:
        claim.close()


@pytest.mark.parametrize(("mode", "expected"), [
    ("stop-error", "recorder_stop_failed"),
    ("dies", "recorder_exited"),
    ("unresponsive", "recorder_forced"),
    ("omitted", "recorder_unsealed"),
    ("wait-deadline", "job_deadline"),
    ("ok", None),
])
def test_worker_final_step_requires_completed_wait_and_sealed_capture(tmp_path, capsys, mode, expected):
    """Exercise a real local worker process and recorder under a disposable registry."""
    from tests.test_workers import TOOL, _script, job, manifest_dict

    recorder = _script(tmp_path / "local-recorder", """#!{py}
import signal, sys, time
out, mode = sys.argv[1:]
if mode == "ok":
    time.sleep(0.6)
def stop(*_):
    if mode != "unresponsive":
        sys.exit(3 if mode == "stop-error" else 0)
signal.signal(signal.SIGINT, stop)
with open(out, "x") as stream:
    stream.write("test recording frame\\n")
time.sleep(0.5 if mode == "dies" else 12)
""")
    shared = tmp_path / "g-check" / "exchange"
    registry = tmp_path / "disposable.sqlite"
    first_frame = _script(tmp_path / "fixture-tool", TOOL)
    spec = manifest_dict({"root": tmp_path, "tool": first_frame, "recorder": recorder,
                          "log": tmp_path / "actions.log"}, "g-check")
    spec["recorder"].update(argv=[str(recorder), "{output}", mode], settle_ms=200, stop_timeout_s=1)
    if mode == "omitted":
        spec["limits"]["max_file_bytes"] = 4
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(spec))
    key = "fixture-recording"
    steps = [] if mode == "wait-deadline" else [{"tool": "first-frame"}]
    steps.append({"wait_ms": {"dies": 800, "wait-deadline": 2000}.get(mode, 80)})
    action = job(key, steps, record=mode != "wait-deadline", max_seconds=1 if mode == "wait-deadline" else 7)
    (shared / "inbox").mkdir(parents=True)
    (shared / "inbox" / (key + ".json")).write_text(json.dumps(action))
    args = ["worker", "guest", "serve", "--once", "--manifest", str(path), "--registry", str(registry)]
    assert cli.main(args) == 0
    rows = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [row["event"] for row in rows] == ["ready", "sealed"]
    result = json.loads((shared / "outbox" / key / "result.json").read_bytes())
    job_dir = tmp_path / "g-check" / "state" / "jobs" / key
    journal = [json.loads(line) for line in (job_dir / "journal.jsonl").read_bytes().splitlines()]
    assert journal[-1]["stage"] == "sealed"
    status = "failed" if expected else "completed"
    assert rows[-1]["status"] == journal[-1]["status"] == result["status"] == status
    assert result["reason"] == rows[-1]["reason"] == expected
    assert any(event["stage"] == "custody_released" for event in journal)
    if mode == "omitted":
        assert "recording.txt" not in result["files"] and result["omitted"]
        assert (job_dir / "artifacts" / "recording.txt").read_text() == "test recording frame\n"
    if mode == "wait-deadline":
        assert result["steps"][0]["outcome"] == "timeout"
    assert cli.main(args) == 0
    assert [json.loads(line)["event"] for line in capsys.readouterr().out.splitlines()] == ["ready"]


@pytest.mark.parametrize("change", ["none", "whitespace", "node", "stale", "unavailable", "other_value"])
def test_verified_multiline_edit_rechecks_the_projected_field(fw, monkeypatch, change):
    """Harbor note used to stop before Save because a semantic preview flattened its line break."""
    import asyncio

    from jevdual import browser_target, session
    from jevdual.coordination import Coordinator, app_resource
    from jevdual.effectors.base import BrowserReply
    from jevdual.effectors.typed_input import refused

    from tests.fixtures.typed_input import PIN, URL, ack, located, make_bridge

    intended = "Packing list\nBlue folder"

    class Projected:
        def __init__(self):
            self.text = ""
            self.input_values = []
            self.checks = 0

        async def snapshot(self, **kw):
            sid = "fresh" if self.text and change != "stale" else "snap"
            preview = " ".join(self.text.split())
            if self.text and change == "other_value":
                preview += "!"
            if self.text and change == "whitespace":
                self.text = preview
            return BrowserReply("ok", "", False, {
                "snapshot": {"id": sid, "complete": True}, "page": {"url": URL},
                "refs": [{"ref": sid + ":1", "role": "textbox", "name": "Note", "frame": "main",
                          "value": preview, "actions": ["type"]}],
            }, dispatched=False)

        async def locate(self, *, point=None, **kw):
            return located(point)

        async def inspect_typing(self, *, ref, expected, **kw):
            fresh = ref == "fresh:1"
            self.checks += int(fresh)
            if expected != self.text or (fresh and change == "unavailable"):
                return refused("typing_prefix_changed")
            identity = {"frame": "f", "loader": "l", "node": 4 if fresh and change == "node" else 3,
                        "block": 5, "previous": 3, "caret": "0", "kind": "contenteditable"}
            return BrowserReply("ok", "", False, {"identity": identity}, dispatched=False)

        async def type_text(self, *, text, **kw):
            self.text += text
            self.input_values.append(self.text + ("\n" if text == "\n" else ""))
            return ack(text)

        async def shutdown(self):
            pass

    monkeypatch.setattr(browser_target, "_catalog", lambda pid: (
        {k: v for k, v in PIN.items() if k != "target"}, [{"id": PIN["target"], "url": URL}]))
    ops = Projected()
    bridge = make_bridge(ops, profile="efficient")
    store = Coordinator()
    fw.session.mkdir()
    state = session.SessionState(str(fw.session), "Chrome", bridge.pid, 7, "Draft a note", mode="browser",
                                 posture="exclusive_desktop", filmed=bridge.filmed.to_record(), browser_target=PIN)

    async def reserve():
        async with store.claim(str(fw.session.resolve()), [app_resource("Chrome", window="42/7"), "desktop"]) as claim:
            return store.reserve(claim, claim.resources)

    async def bind(s):
        return ops, bridge

    state.remember(bridge.last)
    state.coordination_token = asyncio.run(reserve())
    state.save()
    monkeypatch.setattr(session, "bind", bind)
    try:
        code, out, err = fw("do", "type", "Note", intended, "--no-judge")
        assert ops.text == (intended.replace("\n", " ") if change == "whitespace" else intended), (out, err)
        rows = [json.loads(line) for line in (fw.session / "session.jsonl").read_text().splitlines()]
        receipt, = [row for row in rows if row["kind"] == "receipt"]
        assert receipt["action"]["typing"]["exact"] is True
        assert all(intended.startswith(prefix) for prefix in ops.input_values)
        assert code == (0 if change == "none" else 5), (out, err)
        assert receipt["effect"] == ("confirmed" if not code else "unverifiable")
        if change in ("none", "whitespace", "node", "unavailable"):
            assert ops.checks == 1
    finally:
        store.revoke(state.coordination_token)


def _embedded_note(world, monkeypatch, initial, *, pin, stop=None, contradiction=None):
    """The inner web editor can decline focus while the outer composer keeps it."""
    from jevdual import ax, native

    note = _native_styles_field(world, monkeypatch, initial=initial)
    note.update(label="Editor note", in_web_content=True, parent_index=915)
    composer = {**note, "element_index": 911, "element_token": "initial:911",
                "label": "Main composer", "value": "", "parent_index": 914,
                "frame": {**note["frame"], "y": 234}}
    world.base["elements"].extend([
        {"role": "AXWebArea", "element_index": 914, "parent_index": 0, "label": "Outer"},
        {"role": "AXWebArea", "element_index": 915, "parent_index": 914, "label": "Embedded"},
        composer,
    ])
    monkeypatch.setattr(native, "_foreground_web_text_version", lambda: pin)
    monkeypatch.setattr(ax, "resolve", lambda pid, wid, role, frame: note if frame.y == 20 else composer)
    monkeypatch.setattr(ax, "value", lambda el: el["value"])
    monkeypatch.setattr(ax, "placeholder", lambda el: None)
    original = world.call_tool

    async def insert(name, encoded):
        if name not in {"press_key", "type_text"}:
            return await original(name, encoded)
        args = json.loads(encoded)
        world.tool_calls.append((name, args))
        assert args["delivery_mode"] == "background" and args["element_token"].endswith(":910")
        if name == stop:
            count = "delivered_keys" if name == "press_key" else "delivered_chars"
            info = {"code": "target_focus_unconfirmed", "dispatched": False, "effect": "refused",
                    "delivery_mode": "background", count: 0}
            info.update(contradiction or {})
            return SimpleNamespace(
                action=None, text="focus refusal", is_error=True,
                error_code="target_focus_unconfirmed", structured_json=json.dumps(info),
            )
        if name == "type_text":
            # Model the pinned legacy SDK posting to the wrong first responder.
            (note if pin.endswith(".focus2") else composer)["value"] = args["text"]
        return SimpleNamespace(action=SimpleNamespace(effect=cd.ActionEffect.CONFIRMED, delivery=None),
                               is_error=False, text="", error_code=None)

    monkeypatch.setattr(world, "call_tool", insert)
    return note, composer


def _do_embedded_note(fw):
    assert fw("start", "Edit note", "--app", "Calculator", "--mode", "background_only")[0] == 0
    code, out, err = fw("do", "type", "Editor note", "status update", "--authorize", "replace")
    assert code == 0, (out, err)
    records = [json.loads(line) for line in (fw.session / "session.jsonl").read_text().splitlines()]
    return next(record for record in records if record["kind"] == "receipt")


@pytest.mark.parametrize("initial", ["", "original"])
@pytest.mark.parametrize("pin_suffix", ["", ".focus20", ".unknown"])
def test_embedded_note_rejects_unqualified_background_before_any_key(world, fw, monkeypatch, initial, pin_suffix):
    from jevdual import native

    pin = native.FOREGROUND_EDGE_CUA_VERSION + pin_suffix
    note, composer = _embedded_note(world, monkeypatch, initial, pin=pin)
    receipt = _do_embedded_note(fw)
    assert composer["value"] == "" and note["value"] == initial
    assert not world.tool_calls
    assert receipt["dispatched"] is False
    assert "background_web_text_runtime_unqualified" in json.dumps(receipt)


@pytest.mark.parametrize("initial,stop", [("", "type_text"), ("old", "press_key"), ("old", "type_text")])
def test_embedded_note_stops_on_exact_focus_refusal(world, fw, monkeypatch, initial, stop):
    from jevdual import native

    note, composer = _embedded_note(world, monkeypatch, initial, pin=native.FOREGROUND_EDGE_CUA_VERSION + ".focus2",
                                    stop=stop)
    receipt = _do_embedded_note(fw)
    assert note["value"] == initial and composer["value"] == ""
    assert [name for name, _ in world.tool_calls] == ((["press_key"] if initial else []) +
                                                     (["type_text"] if stop == "type_text" else []))
    assert receipt["dispatched"] is (bool(initial) and stop == "type_text")
    field = "text_dispatch" if stop == "type_text" else "selection_dispatch"
    refusal = receipt["action"]["native_readback"][field]
    assert refusal["code"] == "target_focus_unconfirmed" and refusal["dispatched"] is False


@pytest.mark.parametrize("conflict", [
    {"delivered_chars": False}, {"delivered_chars": 1}, {"dispatched": True},
    {"delivery_mode": "foreground"}, {"effect": "confirmed"}, {"delivered_keys": 1},
])
def test_embedded_note_contradiction_does_not_certify_zero_dispatch(world, fw, monkeypatch, conflict):
    from jevdual import native

    _embedded_note(world, monkeypatch, "", pin=native.FOREGROUND_EDGE_CUA_VERSION + ".focus2",
                   stop="type_text", contradiction=conflict)
    receipt = _do_embedded_note(fw)
    assert receipt["dispatched"] is not False
    assert [name for name, _ in world.tool_calls] == ["type_text"]


@pytest.mark.parametrize("initial", ["", "old"])
def test_embedded_note_verified_path_is_single_write(world, fw, monkeypatch, initial):
    from jevdual import native

    note, composer = _embedded_note(world, monkeypatch, initial, pin=native.FOREGROUND_EDGE_CUA_VERSION + ".focus2")
    receipt = _do_embedded_note(fw)
    assert note["value"] == "status update" and composer["value"] == ""
    assert [name for name, _ in world.tool_calls] == (["press_key"] if initial else []) + ["type_text"]
    assert receipt["dispatched"] is True


# --- explicit foreground click-to-focus for a nested web text field (notebook WFC1) ---


def _web_field_click_fixture(world, monkeypatch, *, role="AXTextArea", hit="note", focus_after="note",
                             outcome=None, screen=(1512, 982, 2.0), window=(0, 0, 1200, 800), on_front=None,
                             idle=60, recycled=False, field=(100, 200, 300, 40), pointer_fault=None):
    """A web text field in a native window whose AX focus moves only on a real pointer click."""
    from jevdual import ax

    row = _foreground_styles_fixture(world, monkeypatch, initial="draft", idle=idle)
    row.update(role=role, label="Editor note", frame=dict(zip("xywh", field, strict=True)))
    focus = ["composer"]
    attempts = []
    frames = {"note": ax.Frame(*field), "window": ax.Frame(*window)}
    monkeypatch.setattr(ax, "resolve", lambda pid, wid, r, frame: "recycled" if recycled and attempts else "note")
    monkeypatch.setattr(ax, "window_element", lambda pid, wid: "window")
    monkeypatch.setattr(ax, "frame_of", lambda el: frames.get(el))
    monkeypatch.setattr(ax, "element_at", lambda x, y: hit if frames["note"].x <= x <= frames["note"].x
                        + frames["note"].w and frames["note"].y <= y <= frames["note"].y + frames["note"].h
                        else "composer", raising=False)
    monkeypatch.setattr(ax, "same_element", lambda a, b: a is not None and a == b)
    monkeypatch.setattr(ax, "focused_element_matches", lambda pid, wid, el: wid == 40335 and focus[0] == el)
    styles_call = world.call_tool

    async def call(name, encoded):
        if name == "get_screen_size":
            world.tool_calls.append((name, json.loads(encoded)))
            width, height, scale = screen
            return SimpleNamespace(is_error=False, action=None, error_code=None, text="",
                                   structured_json=json.dumps({"width": width, "height": height, "scale_factor": scale}))
        result = await styles_call(name, encoded)
        if name == "bring_to_front" and on_front is not None:
            on_front(row, frames)
        return result

    monkeypatch.setattr(world, "call_tool", call)

    from jevdual import drag

    class Pointer:
        point = (0, 0)
        down_now = False

        def move(self, x, y):
            self.point = (0, 0) if pointer_fault == "misplaced" else (x, y)
            if pointer_fault == "covered":
                monkeypatch.setattr(ax, "element_at", lambda *_: "overlay")
            if pointer_fault == "shifted":
                frames["note"] = ax.Frame(20, 50, 100, 30)
            if pointer_fault == "key":
                monkeypatch.setattr(ax, "focused_window_id", lambda pid: 900)

        def down(self, x, y):
            assert not self.down_now
            self.down_now = True
            attempts.append((x, y))
            if isinstance(outcome, Exception):
                raise outcome

        def up(self, x, y):
            assert self.down_now and (x, y) == attempts[-1]
            self.down_now = False
            focus[0] = focus_after
            if pointer_fault == "after":
                self.point = (1, 2)

        def location(self):
            return self.point

        def left_button_down(self):
            return self.down_now or pointer_fault == "held"

        def foreign_input(self):
            return "key_down" if pointer_fault == "foreign" else None

    pointer = Pointer()
    monkeypatch.setattr(drag, "QuartzPoster", lambda: pointer)

    async def click(inp):
        ratio = 1.875
        attempts.append((window[0] + inp.position.x * ratio / screen[2],
                         window[1] + inp.position.y * ratio / screen[2]))
        if isinstance(outcome, Exception):
            raise outcome
        if outcome is not None:
            return outcome
        if hasattr(inp.position, "x"):
            focus[0] = focus_after
        return cd.ActionResult(
            effect=cd.ActionEffect.UNVERIFIABLE, route=cd.ActionRoute.GLOBAL_INPUT,
            delivery=cd.ActionDelivery(mode=cd.ActionDeliveryMode.FOREGROUND, delivered_count=1),
            evidence=[], escalation=None, summary="Posted click (cgevent_fg)", error=None,
            hint=None, next_call=None, fast_path=None,
        )

    monkeypatch.setattr(world, "click", click)
    return row, attempts, focus


def _receipt(fw):
    records = [json.loads(line) for line in (fw.session / "session.jsonl").read_text().splitlines()]
    return [record for record in records if record["kind"] == "receipt"][-1]


@pytest.mark.parametrize("scale", [1.0, 2.0])
def test_embedded_note_click_is_exact_despite_scaled_sdk_thumbnail(world, fw, monkeypatch, scale):
    row, attempts, focus = _web_field_click_fixture(
        world, monkeypatch, screen=(1512, 982, scale), window=(87, 34, 1280, 820), field=(612, 621, 383, 41))
    code, out, err = _web_field_click_run(fw)
    assert code == 0, (out, err)
    assert attempts == [(803.5, 641.5)]
    assert focus == ["note"] and row["value"] == "draft" and _no_text_input(world)
    assert _receipt(fw)["effect"] == "confirmed"


def test_explicit_foreground_click_focuses_nested_web_text_field_with_one_pointer_click(world, fw, monkeypatch):
    row, attempts, focus = _web_field_click_fixture(world, monkeypatch)
    assert fw("start", "Focus own editor note", "--app", "Calculator", "--mode", "foreground_permitted")[0] == 0
    code, out, err = fw("do", "click", "Editor note", "--click-delivery", "foreground", "--authorize", "Editor note")
    assert code == 0, (out, err)
    assert attempts == [(250, 220)]
    assert focus == ["note"] and row["value"] == "draft"
    assert not [name for name, _ in world.tool_calls if name in ("type_text", "press_key", "set_value")]
    receipt = _receipt(fw)
    assert receipt["dispatched"] is True and receipt["effect"] == "confirmed", receipt
    assert receipt["action"]["click_delivery"] == "foreground"


def _web_field_click_run(fw):
    assert fw("start", "Focus own editor note", "--app", "Calculator", "--mode", "foreground_permitted")[0] == 0
    return fw("do", "click", "Editor note", "--click-delivery", "foreground", "--authorize", "Editor note")


def _no_text_input(world):
    return not [name for name, _ in world.tool_calls if name in ("type_text", "press_key", "set_value")]


_WEB_FIELD_CLICK_REFUSALS = {
    "secure": "foreground_click_unsupported", "search": "foreground_click_unsupported",
    "not_web": "foreground_click_unsupported", "covered": "target_covered",
    "off_main_display": "web_field_focus_geometry_unqualified", "mixed_scale": "scale_unknown",
    "changed_before_input": "web_field_changed", "human_active": "human_active", "ambiguous": "target_ambiguous",
    "disabled": "Editor note",
}


@pytest.mark.parametrize("variant", sorted(_WEB_FIELD_CLICK_REFUSALS))
def test_explicit_foreground_web_field_click_refuses_before_any_click(world, fw, monkeypatch, variant):
    def change(row, frames):
        row["role"] = "AXTextField"

    row, attempts, focus = _web_field_click_fixture(
        world, monkeypatch, role={"secure": "AXSecureTextField", "search": "AXSearchField"}.get(variant, "AXTextArea"),
        hit="composer" if variant == "covered" else "note",
        window=(1400, 0, 1200, 800) if variant == "off_main_display" else (0, 0, 1200, 800),
        screen=(1512, 982, 1.5) if variant == "mixed_scale" else (1512, 982, 2.0),
        on_front=change if variant == "changed_before_input" else None,
        idle=0 if variant == "human_active" else 60)
    if variant == "not_web":
        row["in_web_content"] = False
    if variant == "disabled":
        row["enabled"] = False
    if variant == "ambiguous":
        world.base["elements"].append({**row, "element_index": 911, "element_token": "initial:911",
                                       "frame": {"x": 100, "y": 300, "w": 300, "h": 40}})
    code, out, err = _web_field_click_run(fw)
    assert attempts == [] and focus == ["composer"], (code, out, err)
    assert _no_text_input(world)
    assert _WEB_FIELD_CLICK_REFUSALS[variant] in out + err
    receipts = [json.loads(line) for line in (fw.session / "session.jsonl").read_text().splitlines()
                if json.loads(line)["kind"] == "receipt"]
    assert all(receipt.get("dispatched") is not True for receipt in receipts), receipts


def test_explicit_foreground_web_field_click_guides_secure_field_to_no_bypass(world, fw, monkeypatch):
    _web_field_click_fixture(world, monkeypatch, role="AXSecureTextField")
    _, out, err = _web_field_click_run(fw)
    assert "non-secret web AXTextArea" in out + err and "secure fields are never pointer-focused" in out + err
    assert "--web-text-delivery" not in out + err


@pytest.mark.parametrize("variant", ["focus_elsewhere", "recycled", "lost_reply"])
def test_explicit_foreground_web_field_click_after_input_is_unverifiable_and_never_retried(
    world, fw, monkeypatch, variant
):
    row, attempts, _ = _web_field_click_fixture(
        world, monkeypatch, focus_after="composer" if variant == "focus_elsewhere" else "note",
        recycled=variant == "recycled",
        outcome=RuntimeError("click reply lost") if variant == "lost_reply" else None)
    code, out, err = _web_field_click_run(fw)
    assert code == 0 and len(attempts) == 1, (out, err)
    assert attempts == [(250, 220)]
    assert _no_text_input(world) and row["value"] == "draft"
    receipt = _receipt(fw)
    assert receipt["dispatched"] is True and receipt["effect"] == "unverifiable", receipt


@pytest.mark.parametrize("fault", ["misplaced", "covered", "shifted", "key", "after", "held", "foreign"])
def test_web_field_click_revalidates_before_press_and_after_release(world, fw, monkeypatch, fault):
    row, attempts, focus = _web_field_click_fixture(world, monkeypatch, pointer_fault=fault)
    focus[0] = "note"
    _web_field_click_run(fw)
    assert attempts == ([(250, 220)] if fault == "after" else [])
    assert _no_text_input(world) and row["value"] == "draft"
    receipt = _receipt(fw)
    assert receipt["effect"] != "confirmed", receipt
    assert receipt["dispatched"] is (fault not in ("held", "foreign")), receipt


@pytest.mark.parametrize("variant", ["ordinary", "background_only", "type_with_click_delivery"])
def test_web_field_click_without_explicit_foreground_click_stays_refused(world, fw, monkeypatch, variant):
    _, attempts, focus = _web_field_click_fixture(world, monkeypatch)
    assert fw("start", "Focus own editor note", "--app", "Calculator", "--mode",
              "background_only" if variant == "background_only" else "foreground_permitted")[0] == 0
    args = ["do", "type", "Editor note", "x"] if variant == "type_with_click_delivery" else ["do", "click", "Editor note"]
    if variant != "ordinary":
        args.extend(["--click-delivery", "foreground"])
    code, out, err = fw(*args, "--authorize", "Editor note")
    assert attempts == [] and focus == ["composer"], (code, out, err)
    assert _no_text_input(world)


@pytest.mark.parametrize("case", ["yielded", "reveal", "suppressed", "no_link_chmod", "proposal", "pre_proposal"])
@pytest.mark.usefixtures("mac_filmed_contract")
def test_closed_recording_export_is_offline_and_keeps_action_links(world, fw, tmp_path, monkeypatch, case):
    import os

    from jevdual import ax, drag, session
    from jevdual.coordination import Coordinator

    from tests.test_filmed_session import CONTENT, WINDOW, Clock, Poster, _start
    from tests.test_take_export import display, recorder, rows

    display(monkeypatch)
    Poster.events, Poster.pointer = [], (600.0, 400.0)
    monkeypatch.setattr(drag, "QuartzPoster", Poster)
    monkeypatch.setattr(drag, "MonotonicClock", Clock)
    monkeypatch.setattr(ax, "window_element", lambda pid, wid: object())
    monkeypatch.setattr(ax, "frame_of", lambda el: ax.Frame(*WINDOW))
    monkeypatch.setattr(ax, "web_area_frame", lambda el: ax.Frame(*CONTENT))
    timeline = [] if case == "pre_proposal" else ["--timeline"]
    out = _start(fw, *timeline, "--performance-profile", "presenter", "--rest-candidate", "40,40")
    if case == "pre_proposal":
        _Policy.script = ["8"]
        assert fw("s1")[0] == 0
        assert fw("take", "begin")[0] == 0
    assert fw("do", "click", str(_id(out, "7")), "--no-judge")[0] == 0
    if case in ("reveal", "suppressed"):
        extra = ["--hover-dependent"] if case == "suppressed" else []
        assert fw("park", "--reveal", "20,210,60,50", *extra)[0] == 0
    if case == "proposal":
        _Policy.script = ["8"]
        code, _, err = fw("s1")
        assert code == 0, err
    assert fw("take", "end")[0] == 0
    state = session.SessionState.load(fw.session)
    args = recorder(tmp_path, state)
    if case == "yielded":
        assert state.coordination_token
        Coordinator().revoke(state.coordination_token)
    if case == "no_link_chmod":
        original = os.chmod

        def unsupported(*a, **kw):
            if kw.get("follow_symlinks") is False:
                raise NotImplementedError("no AT_SYMLINK_NOFOLLOW")
            return original(*a, **kw)

        monkeypatch.setattr(os, "chmod", unsupported)
    before = list(Poster.events)
    status, _, stderr = fw("take", "export", "--media", args.media, "--capture", args.capture,
                            "--frames", args.frames, "--output", args.output)
    assert status == 0, stderr
    assert Poster.events == before
    records = rows(tmp_path / "export" / "session.jsonl")
    actions = {e["action_id"] for e in rows(tmp_path / "export" / "take-events.jsonl") if e["what"] == "action_start"}
    if case in ("reveal", "suppressed"):
        park, = [r for r in records if r["kind"] == "park"]
        assert park["action_id"] in actions
    if case in ("proposal", "pre_proposal"):
        assert all(r.get("action_id") in actions for r in records if r["kind"] == "s1")
    if case == "yielded":
        assert fw("do", "click", "8", "--no-judge")[0] != 0
        assert Poster.events == before


@pytest.mark.parametrize("fault", ["up_failed", "still_down", "unreadable", "down_unknown", "clear"])
def test_web_field_release_custody(world, fw, monkeypatch, fault):
    from jevdual import drag, posture
    from jevdual.coordination import Coordinator

    from tests.test_posture import Activity

    _, attempts, _ = _web_field_click_fixture(
        world, monkeypatch, outcome=OSError("press unknown") if fault == "down_unknown" else None)
    activity = Activity(fronts=(77,))
    monkeypatch.setattr(posture, "MacActivity", lambda: activity)
    before = posture.ExecutionPolicy.before_foreground

    def previous(policy):
        return {**before(policy), "front_before": 88}

    monkeypatch.setattr(posture.ExecutionPolicy, "before_foreground", previous)
    pointer = drag.QuartzPoster()
    released = []
    up = pointer.up

    def release(x, y):
        released.append((x, y))
        if fault == "up_failed":
            raise OSError("post failed")
        up(x, y)

    def state():
        if released and fault == "unreadable":
            raise OSError("state unavailable")
        return bool(released) and fault in ("still_down", "down_unknown")

    monkeypatch.setattr(pointer, "up", release)
    monkeypatch.setattr(pointer, "left_button_down", state)
    code, out, err = _web_field_click_run(fw)
    assert released == attempts == [(250, 220)] and _no_text_input(world)
    held = [r for r in Coordinator().status()["requests"] if "desktop" in r["resources"]]
    if fault == "clear":
        assert code == 0 and not held and activity.activated == [77, 88], (out, err)
        return
    assert activity.activated == [77], (out, err)
    assert len(held) == 1 and held[0]["state"] == "orphaned"
    assert f"footwork control recover {held[0]['token']} --input-cleaned" in out
    assert _receipt(fw)["effect"] == "unverifiable"


@pytest.mark.parametrize("key", ["move_attempted", "pointer_confirmed"])
def test_web_field_proof_requires_placement(key):
    from jevdual.receipts import Receipt
    from jevdual.session import _outside_receipt

    proof = {"producer": "footwork.ax.web_field_focus", "click_attempted": True, "click_acknowledged": True,
             "focus_confirmed": True, "identity_retained": True, "value_retained": True,
             "move_attempted": True, "pointer_confirmed": True}
    pending = {"op": "click", "dispatched": True, "driver_effect": "confirmed", "native_readback": proof,
               "native_delivery": {"delivery_basis": "ax_focused_element_readback"}}
    receipt = Receipt(1, ("click",), "unverifiable", "review")
    assert _outside_receipt(receipt, pending).effect == "confirmed"
    proof.pop(key)
    assert _outside_receipt(receipt, pending).effect == "unverifiable"


def test_legacy_foreground_replacement_never_selects_outer_composer(world, fw, monkeypatch):
    from jevdual import native

    row = _foreground_styles_fixture(world, monkeypatch, initial="untouched")
    monkeypatch.setattr(native, "_foreground_web_text_version", lambda: native.FOREGROUND_EDGE_CUA_VERSION)
    assert fw("start", "Edit owned styles", "--app", "Calculator", "--mode", "foreground_permitted")[0] == 0
    code, out, err = fw("do", "type", "Styles", "signal", "--web-text-delivery", "foreground", "--authorize", "replace")
    assert _no_text_input(world), (out, err)
    assert code != 0 and row["value"] == "untouched"
    assert _receipt(fw)["dispatched"] is False


def test_web_field_click_refuses_trailing_input(world, fw, monkeypatch):
    _, attempts, _ = _web_field_click_fixture(world, monkeypatch)
    assert fw("start", "Focus own editor note", "--app", "Calculator", "--mode", "foreground_permitted")[0] == 0
    code, _, _ = fw("do", "click", "Editor note", "extra", "--click-delivery", "foreground",
                    "--authorize", "Editor note")
    assert code == 2 and attempts == [] and _no_text_input(world)


@pytest.mark.parametrize(("control", "damaged", "reason"), [
    ("bundle.json", b'{"private":"BODY"', "invalid_json"),
    ("bundle.json", b'\xffBODY', "invalid_json"),
    ("result.json", b'{"private":"BODY"', "invalid_json"),
    ("result.json", b'["BODY"]', "schema_mismatch"),
    ("result.json", b'{"status":["BODY"]}', "schema_mismatch"),
    pytest.param("result.json", b"[" * 2000 + b"]" * 2000, ("invalid_json", "schema_mismatch"), id="deep-array"),
    ("result.json", b"BODY", "digest_mismatch"),
])
def test_worker_collect_quarantines_only_the_bad_job(tmp_path, capsys, control, damaged, reason):
    import asyncio
    import hashlib

    from jevdual.workers.evidence import bundle_binding
    from jevdual.workers.host import Dispatcher, Ledger, load_pool

    from tests.test_workers import RECORDER, TOOL, _script, agent_for, job, launches, pool_file

    fx = {"root": tmp_path, "tool": _script(tmp_path / "tool", TOOL),
          "recorder": _script(tmp_path / "recorder", RECORDER), "log": tmp_path / "launches.log"}
    guests = ["g-bad", "g-good"]
    pool = pool_file(fx, [(g, "stand_in") for g in guests])
    ledger_file, results = tmp_path / "ledger.sqlite", tmp_path / "results"
    ledger = Ledger(ledger_file)
    dispatcher = Dispatcher(load_pool(pool), ledger, results, allow_stand_in=True, host_boot="host")
    agents = [agent_for(fx, g) for g in guests]

    async def publish():
        for agent in agents:
            agent.open()
        try:
            jobs = [job(f"job-{g}-01", [{"tool": "note", "params": {"text": "ok"}}], guest=g) for g in guests]
            assert len((await dispatcher.run(jobs, wait=False))["sent"]) == 2
            for agent in agents:
                await agent.run_once()
        finally:
            for agent in agents:
                agent.close()

    asyncio.run(publish())
    bad = agents[0].outbox / "job-g-bad-01"
    (bad / control).write_bytes(damaged)
    if control == "result.json" and reason != "digest_mismatch":
        manifest = bad / "bundle.json"
        bundle = json.loads(manifest.read_bytes())
        bundle["result_sha256"] = hashlib.sha256(damaged).hexdigest()
        bundle["binding"] = bundle_binding(**{k: v for k, v in bundle.items() if k not in {"binding", "schema"}})
        manifest.write_text(json.dumps(bundle))
    before = launches(fx)
    args = ["worker", "collect", "--pool", str(pool), "--results", str(results), "--ledger", str(ledger_file),
            "--allow-stand-in"]
    assert cli.main(args) == 0
    output = capsys.readouterr()
    assert "BODY" not in output.out + output.err
    collected = {r["guest_id"]: r for r in json.loads(output.out)["collected"]}
    assert collected["g-bad"]["status"] == "verify_failed"
    assert collected["g-bad"]["reason"] in ((reason,) if isinstance(reason, str) else reason)
    assert collected["g-good"]["status"] == "completed"
    assert (results / "g-bad" / "job-g-bad-01.rejected" / control).read_bytes() == damaged
    assert (results / "g-good" / "job-g-good-01" / "note.txt").is_file()
    assert all(row["state"] == "collected" for row in ledger.rows())
    assert "BODY" not in json.dumps(ledger.rows())
    assert cli.main(args) == 0
    assert json.loads(capsys.readouterr().out)["collected"] == [] and launches(fx) == before


# ---- footwork.action/1 projection (FAR1) -----------------------------------------------------
# The router's opt-in projection is compared with independent sources: the simulated driver's
# presses, the logged receipt and the saved pending state. Console text is never the oracle.

_ACTION_CASES = {
    case["name"]: case
    for case in json.loads(
        (Path(__file__).parent / "fixtures" / "action_result_v1.json").read_text()
    )["cases"]
}
_ACTION_STABLE = ("schema", "op", "phase", "dispatched", "effect", "code", "delivery")
_ACTION_KEYS = {
    "schema", "op", "phase", "dispatched", "effect", "code", "delivery", "session_ref", "operation_id",
    "action_id", "take_id", "snapshot_id", "readback_snapshot_id",
}


@pytest.fixture
def jfw(fw, capsys):
    """One real ``footwork --json [--action-result] ...`` command; returns the decoded envelope."""

    def run(*argv: str, opt_in: bool = True) -> dict:
        extra = ["--settle", "0"] if argv[0] == "do" else []
        prefix = ["--json", "--action-result"] if opt_in else ["--json"]
        code = cli.main([*prefix, *argv, "--session", str(fw.session), *extra])
        envelope = json.loads(capsys.readouterr().out)
        assert envelope["exit_code"] == code and envelope["schema_version"] == "1"
        return envelope

    return run


def _records(fw) -> list[dict]:
    return [json.loads(line) for line in (fw.session / "session.jsonl").read_text().splitlines()]


def _assert_case(envelope: dict, name: str, posts: int | None = None) -> dict:
    """Compare stable fields with a shared hand-authored case; identities are checked against sources."""
    case = _ACTION_CASES[name]
    assert envelope["exit_code"] == case["exit_code"], envelope
    if case["posts"] is not None:
        assert posts == case["posts"]
    data = envelope["data"]
    if case["data"] is None:
        assert data is None or "action" not in data, envelope
        return {}
    assert isinstance(data, dict) and isinstance(data.get("action"), dict), envelope
    action = data["action"]
    expected = case["data"]["action"]
    for key in _ACTION_STABLE:
        if key in expected:
            assert action.get(key, "<absent>") == expected[key], (key, action)
        elif key == "effect":  # code is optional; an effect must never appear where the case has none
            assert key not in action, (key, action)
    assert set(action) <= _ACTION_KEYS, action
    assert all(isinstance(v, str) and v for k, v in action.items() if k not in ("dispatched",)), action
    for key, value in case["data"].items():
        if key == "action":
            continue
        if isinstance(value, dict):
            assert {k: data[key].get(k) for k in value} == value, (key, data)
        elif key != "operation_id":
            assert data.get(key) == value, (key, data)
    return action


def test_action_result_legacy_ordinary_click_drops_the_logged_receipt(world, fw, jfw):
    _, out, _ = fw("start", "Compute 7", "--app", "Calculator")
    envelope = jfw("do", "click", str(_id(out, "7")), "--no-judge", opt_in=False)
    _assert_case(envelope, "legacy", posts=len(world.presses))
    receipt = [r for r in _records(fw) if r["kind"] == "receipt"][-1]
    assert receipt["effect"] == "confirmed" and receipt["action"]["dispatched"] is True
    assert envelope["data"] is None and envelope["error"] is None and envelope["output"]


def test_action_result_ordinary_click_projects_the_logged_receipt(world, fw, jfw):
    _, out, _ = fw("start", "Compute 7", "--app", "Calculator")
    envelope = jfw("do", "click", str(_id(out, "7")), "--no-judge")
    action = _assert_case(envelope, "ordinary", posts=len(world.presses))
    receipt = [r for r in _records(fw) if r["kind"] == "receipt"][-1]
    assert action["effect"] == receipt["effect"] and action["dispatched"] is receipt["action"]["dispatched"]
    state = _state(fw)
    assert action["readback_snapshot_id"] == state["last_snapshot"]
    assert action["snapshot_id"] and action["snapshot_id"] != action["readback_snapshot_id"]
    assert ("session_ref" in action) is bool(state.get("session_id"))
    assert not state["pending"] and world.presses == ["7"]
    assert envelope["error"] is None and envelope["output"]  # legacy console text is preserved, not parsed
    assert set(envelope["data"]) == {"action"}


def test_action_result_noop_click_keeps_suspected_noop(world, fw, jfw):
    fw("start", "Clear the last digit", "--app", "Calculator")
    envelope = jfw("do", "click", "Delete", "--no-judge", "--authorize", "Delete")
    action = _assert_case(envelope, "noop", posts=len(world.presses))
    receipt = [r for r in _records(fw) if r["kind"] == "receipt"][-1]
    assert action["effect"] == receipt["effect"] == "suspected_noop"
    assert action["delivery"] == "delivered"


def test_action_result_waited_click_keeps_wait_and_receipt(world, fw, jfw, monkeypatch):
    assert fw("start", "Check calculator", "--app", "Calculator")[0] == 0
    original = world.get_window_state

    async def delayed(inp):
        snap = await original(inp)
        if world.presses:
            for element in snap["elements"]:
                if element.get("label") == "8":
                    element["label"] = "Filtered"
        return snap

    monkeypatch.setattr(world, "get_window_state", delayed)
    envelope = jfw("do", "click", "label:7", "--no-judge", "--until", "Filtered", "--condition", "unique",
                   "--timeout", "1")
    action = _assert_case(envelope, "waited", posts=len(world.presses))
    data = envelope["data"]
    assert action["effect"] == data["receipt"]["effect"]
    assert action["readback_snapshot_id"] == data["snapshot_id"] == _state(fw)["last_snapshot"]
    assert [r for r in _records(fw) if r["kind"] == "receipt"][-1]["effect"] == action["effect"]


def test_action_result_stale_snapshot_refuses_with_no_post(world, fw, jfw):
    _, out, _ = fw("start", "Compute 7", "--app", "Calculator")
    envelope = jfw("do", "click", str(_id(out, "7")), "--no-judge", "--snapshot-id", "not-the-current-one")
    action = _assert_case(envelope, "stale", posts=len(world.presses))
    assert envelope["error"]["code"] == "stale_ref"
    attempted = [r for r in _records(fw) if r["kind"] == "attempted_action"][-1]
    assert attempted["code"] == action["code"] and attempted["dispatched"] is False
    assert "snapshot_id" not in action  # the caller-supplied id is not a decision observation


def test_action_result_changed_target_refuses_before_input(world, fw, jfw):
    _, out, _ = fw("start", "Compute 7", "--app", "Calculator")
    seven = _id(out, "7")
    world.relabels[seven] = "sin"
    envelope = jfw("do", "click", str(seven), "--no-judge")
    action = envelope["data"]["action"]
    assert envelope["exit_code"] == 4 and world.presses == []
    assert action["phase"] == "refused" and action["dispatched"] is False and action["effect"] == "refused"
    assert action["code"] == envelope["error"]["code"]


def test_action_result_unsatisfied_wait_retains_pending_without_effect(world, fw, jfw):
    assert fw("start", "Check calculator", "--app", "Calculator")[0] == 0
    envelope = jfw("do", "click", "label:7", "--no-judge", "--until", "Missing", "--timeout", "0.1")
    action = envelope["data"]["action"]
    assert envelope["exit_code"] == 6 and world.presses == ["7"]
    assert action["phase"] == "pending" and action["dispatched"] is True and "effect" not in action
    assert envelope["data"]["effect"] == "unverifiable" and "wait" in envelope["data"]
    assert _state(fw)["pending"]["dispatched"] is True


def test_action_result_lost_readback_retains_pending(world, fw, jfw, monkeypatch):
    from jevdual.native import NativeBridge

    assert fw("start", "Act once then lose readback", "--app", "Calculator")[0] == 0
    failed, original_read, original_act = [False], world.get_window_state, NativeBridge.act

    async def read(inp):
        if failed[0]:
            raise RuntimeError("private driver observation detail")
        return await original_read(inp)

    async def act(bridge, *args, **kwargs):
        result = await original_act(bridge, *args, **kwargs)
        failed[0] = True
        return result

    monkeypatch.setattr(world, "get_window_state", read)
    monkeypatch.setattr(NativeBridge, "act", act)
    envelope = jfw("do", "click", "All Clear", "--no-judge")
    action = _assert_case(envelope, "lost", posts=len(world.presses))
    assert action["code"] == "post_action_observation_unavailable"
    pending = _state(fw)["pending"]
    assert action["dispatched"] is pending["dispatched"] is True
    assert not any(r["kind"] == "receipt" for r in _records(fw))
    assert "private driver observation detail" not in json.dumps(envelope)


def test_action_result_interrupted_once_only_status_and_lock(world, fw, jfw, monkeypatch):
    import asyncio

    from jevdual.native import NativeBridge

    fw("start", "Compute", "--app", "Calculator")
    original = NativeBridge.act

    async def press_then_cancel(self, *args, **kwargs):
        await original(self, *args, **kwargs)
        raise asyncio.CancelledError()

    monkeypatch.setattr(NativeBridge, "act", press_then_cancel)
    with pytest.raises(asyncio.CancelledError):
        jfw("do", "click", "All Clear", "--no-judge", "--once-only")
    assert world.presses == ["All Clear"]
    pending = _state(fw)["pending"]
    assert pending["dispatched"] is None and pending["mutation_class"] == "once_only"
    envelope = jfw("status")
    action = _assert_case(envelope, "interrupted")
    assert envelope["data"]["pending"]["dispatched"] is None
    legacy = jfw("status", opt_in=False)
    assert "action" not in legacy["data"] and legacy["data"]["pending"] == envelope["data"]["pending"]
    monkeypatch.setattr(NativeBridge, "act", original)
    envelope = jfw("do", "click", "All Clear", "--no-judge", "--once-only")
    action = envelope["data"]["action"]
    assert envelope["exit_code"] == 3 and world.presses == ["All Clear"]
    assert action["phase"] == "refused" and action["dispatched"] is False and action["code"] == "once_only_locked"
    assert envelope["error"]["code"] == "once_only_locked"


def test_action_result_pending_status_omits_private_identity(world, fw, jfw, monkeypatch):
    from jevdual import session

    fw("start", "Inspect status", "--app", "Calculator")
    state = session.SessionState.load(fw.session)
    state.secret_names = ["PRIVATE"]
    state.pending = {"op": "click", "dispatched": None, "observation": "private-sentinel"}
    state.save()
    for value in ("private-sentinel", ""):
        monkeypatch.setenv("FOOTWORK_SECRET_PRIVATE", value)
        result = jfw("status")
        assert "private-sentinel" not in json.dumps(result)
        assert "snapshot_id" not in result["data"]["action"]
        assert result["data"]["action"]["dispatched"] is None


def test_action_result_status_without_pending_click_has_no_projection(world, fw, jfw):
    _, out, _ = fw("start", "Compute 7", "--app", "Calculator")
    fw("do", "click", str(_id(out, "7")), "--no-judge")
    envelope = jfw("status")
    assert envelope["exit_code"] == 0 and envelope["data"]["pending"] is None
    assert "action" not in envelope["data"]


def test_action_result_durable_replay_sends_no_extra_input(world, fw, jfw, monkeypatch, tmp_path):
    from jevdual import session
    from jevdual.session_operations import SessionOperations

    authority = _durable_start(fw, monkeypatch, tmp_path)
    first = jfw("do", "click", "All Clear", "--no-judge", "--token", "clear-once")
    assert first["exit_code"] == 0 and first["data"]["action"]["phase"] == "resolved"
    assert world.presses == ["All Clear"]

    def unavailable(*args, **kwargs):
        raise AssertionError("replay must not bind the app")

    monkeypatch.setattr(session, "bind", unavailable)
    envelope = jfw("do", "click", "All Clear", "--no-judge", "--token", "clear-once")
    action = _assert_case(envelope, "replay", posts=len(world.presses) - 1)
    with SessionOperations(authority) as operations:
        op, = operations.status()
    assert action["operation_id"] == op.id == envelope["data"]["operation_id"]
    assert first["data"]["action"]["operation_id"] == op.id
    assert action["session_ref"] == _state(fw)["session_id"]
    assert world.presses == ["All Clear"]


def test_action_result_projection_carries_no_untrusted_text(world, fw, jfw):
    fw("start", "Compute 7", "--app", "Calculator")
    envelope = jfw("do", "click", "All Clear", "--no-judge")
    action = envelope["data"]["action"]
    text = json.dumps(action)
    assert "All Clear" not in text and str(fw.session) not in text and "Calculator" not in text
    assert set(action) <= _ACTION_KEYS


@pytest.mark.parametrize(
    "argv",
    [
        ("do", "move", "file:item.txt", "Archive"),
        ("do", "--authorize", "click", "move", "file:item.txt", "Archive"),
        ("look",),
        ("desktop", "do", "click", "5"),
        ("do", "click", "5", "--help"),
    ],
)
def test_action_result_unsupported_command_refuses_before_dispatch(world, fw, jfw, argv):
    fw("start", "Compute", "--app", "Calculator")
    before = (fw.session / "session.jsonl").read_text()
    envelope = jfw(*argv)
    assert envelope["exit_code"] == 2 and envelope["error"]["code"] == "action_result_unsupported"
    assert envelope["data"] is None and world.presses == []
    assert (fw.session / "session.jsonl").read_text() == before
