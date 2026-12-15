"""The authenticated preflight call must preserve the holder's existing observation and ledger."""

import dataclasses
import json

import pytest
from jevdual import browser_holder

from tests import test_browser_cdp_cli as cli_cases
from tests import test_browser_holder as holder_cases

page, workspace, runtime = cli_cases.page, cli_cases.workspace, holder_cases.runtime


async def test_validate_without_look_reconcile_or_judgment(runtime, monkeypatch):
    holder, authority, connection, guards = runtime
    assert (await holder_cases.call(holder, "preflight", ref=None))["code"] == "browser_observation_required"
    assert (await holder_cases.call(holder, "look"))["ok"]
    snapshot = holder.snapshot
    saved = dict(holder.operations._refs)
    writes = authority._db.total_changes
    monkeypatch.setattr(authority, "reconcile", lambda *_: pytest.fail("authority reconciliation"))
    result = await holder_cases.call(holder, "preflight", ref="snap:1")
    assert result == {
        "ok": True,
        "session_id": "test-session",
        "observed": True,
        "button_eligible": True,
        "dispatched": False,
    }
    assert (await holder_cases.call(holder, "preflight", ref="unknown"))["code"] == "stale_ref"
    assert (await holder_cases.call(holder, "preflight", ref="snap:1", token="extra"))[
        "code"
    ] == "browser_request_invalid"
    assert (await holder_cases.call(holder, "preflight", ref="x" * 257))["code"] == "browser_request_invalid"
    assert [method for method, _ in connection.sent] == [
        "Target.getTargets",
        "Page.getFrameTree",
        "DOM.describeNode",
    ]
    assert not connection.activations and not guards and holder.snapshot is snapshot
    assert holder.operations._refs == saved
    assert authority._db.total_changes == writes and not authority.status()


async def test_unavailable_button_and_unresolved_prior_delivery(runtime):
    holder, authority, connection, guards = runtime
    await holder_cases.call(holder, "look")
    bound = holder.operations._refs
    bound["snap:1"] = dataclasses.replace(bound["snap:1"], button=None)
    assert (await holder_cases.call(holder, "preflight", ref="snap:1"))["button_eligible"] is False
    holder.operations._click_unknown = True
    assert (await holder_cases.call(holder, "preflight", ref="snap:1"))[
        "code"
    ] == "browser_operation_unresolved"
    assert not guards and not authority.status() and not connection.activations


@pytest.mark.browser
async def test_owned_loopback_preflight_can_recheck_the_same_ref_without_input(workspace, page):
    root, (url, records, arrived) = workspace, page
    cli_cases.start(root, url)
    session = root / "session"
    try:
        selected = cli_cases.refs(root)["Commit fixture"]
        before = {p.name: p.read_bytes() for p in session.glob("*.json")}
        for _ in range(2):
            reply = await browser_holder.request(session, "preflight", ref=selected)
            assert reply["observed"] and reply["button_eligible"] and reply["dispatched"] is False
            assert selected not in json.dumps(reply) and "Commit fixture" not in json.dumps(reply)
        plan = root / "shot.json"
        shot = {"steps": [{"op": "click", "ref": selected}], "film": False}
        plan.write_text(json.dumps(shot))
        report = cli_cases.cli("preflight", "--session", str(session), "--plan", str(plan), success=False)
        assert not report["ready"] and report["first_blocker"]["code"] == "completion_unavailable"
        (row,) = report["steps"]
        assert row["interact"] == "available" and row["film"] == "blocked"
        assert selected not in json.dumps(report)
        assert before == {p.name: p.read_bytes() for p in session.glob("*.json")}
        assert not records and not arrived.is_set()
    finally:
        cli_cases.cli("browser", "cdp", "stop", "--session", str(session))


async def test_socket_descriptor_cannot_select_another_root(workspace, monkeypatch):
    from jevdual import preflight

    directory = workspace / "session"
    directory.mkdir(mode=0o700)
    browser_holder._write_private(directory / browser_holder.CONFIG_FILE, {"version": 1})
    browser_holder._write_private(
        directory / browser_holder.HOLDER_FILE, {"socket": str(workspace / browser_holder.SOCKET_FILE)}
    )
    monkeypatch.setattr(
        browser_holder, "request", lambda *_a, **_kw: pytest.fail("contacted foreign endpoint")
    )
    plan = preflight.Plan((preflight.Step("click", ref="snap:1"),), False, None)
    report = await preflight.inspect_plan(directory, plan)
    assert report["first_blocker"]["code"] == "browser_holder_unavailable"


async def test_detached_session_is_not_recreated_for_a_read_only_check(runtime):
    holder, authority, connection, guards = runtime
    await holder_cases.call(holder, "look")
    holder.operations._record_detach({"sessionId": "session"})
    assert (await holder_cases.call(holder, "preflight", ref="snap:1"))["code"] == "stale_ref"
    assert not connection.sent and not guards and not authority.status()
    assert "snap:1" in holder.operations._refs and not holder.operations._sessions
