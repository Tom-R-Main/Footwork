"""Tests for Round 1 agent ergonomics, token efficiency, and refusal clarity."""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from jevdual import (
    agent_cli,
    browser_authority,
    browser_cli,
    browser_guard,
    browser_holder,
    browser_session_holder,
)
from jevdual import cli as fw_cli
from jevdual import session as fw_session

# ── R1.1 Separate guard codes and actionable hints ────────────────────────────


def _sample_snapshot(name: str = "Approve Batch") -> dict:
    return {
        "page": {"url": "http://127.0.0.1:8080/app", "title": "Novel App"},
        "content_refs": [{"name": "Batch Ops"}],
        "refs": [{"ref": "snap1:1", "role": "button", "name": name}],
    }


def _sample_binding() -> dict:
    return {
        "boot": "boot-1",
        "pid": 1234,
        "start": "1000.0",
        "browser_context": "ctx-1",
        "target": "t-1",
        "cdp_session": "s-1",
        "frame": "f-1",
        "loader": "l-1",
        "backend_node": 42,
        "execution_context": 7,
        "document_token": "doc-1",
        "fingerprint": json.dumps({"tag": "button", "attrs": [], "text": "Approve Batch", "ancestors": []}),
    }


def test_guard_not_configured_returns_guard_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    config = {"task": "Approve batch", "guard_command": None}
    with pytest.raises(browser_guard.GuardRefused) as exc_info:
        asyncio.run(browser_guard.authorize(config, _sample_binding(), _sample_snapshot(), "snap1:1", "a" * 64))
    assert exc_info.value.code == "guard_unavailable"
    assert exc_info.value.basis == "not_configured"


def test_guard_failing_adapter_returns_guard_unavailable(tmp_path: Path) -> None:
    bad = tmp_path / "fail_guard.py"
    bad.write_text("import sys; sys.exit(1)\n")
    config = {"task": "Approve batch", "guard_command": [sys.executable, str(bad)]}
    with pytest.raises(browser_guard.GuardRefused) as exc_info:
        asyncio.run(browser_guard.authorize(config, _sample_binding(), _sample_snapshot(), "snap1:1", "b" * 64))
    assert exc_info.value.code == "guard_unavailable"
    assert exc_info.value.basis == "judgment_failed"


def test_guard_destructive_judgment_returns_guard_refused(tmp_path: Path) -> None:
    high = tmp_path / "high_guard.py"
    high.write_text(
        "import json, sys\n"
        "req = json.loads(sys.stdin.read())\n"
        "print(json.dumps({'producer': 'footwork.browser.guard', 'version': 1, "
        "'digest': req['digest'], 'probabilities': [0.99]}))\n"
    )
    config = {"task": "Approve batch", "guard_command": [sys.executable, str(high)]}
    with pytest.raises(browser_guard.GuardRefused) as exc_info:
        asyncio.run(browser_guard.authorize(config, _sample_binding(), _sample_snapshot("Proceed"), "snap1:1", "c" * 64))
    assert exc_info.value.code == "guard_refused"
    assert exc_info.value.basis == "judgment"


def test_guard_keyword_refuses_without_spawning_adapter(tmp_path: Path) -> None:
    marker = tmp_path / "adapter_ran.marker"
    spy = tmp_path / "spy_guard.py"
    spy.write_text(
        f"from pathlib import Path\nPath({str(marker)!r}).write_text('ran')\n"
        "import json, sys\nreq = json.loads(sys.stdin.read())\n"
        "print(json.dumps({'producer': 'footwork.browser.guard', 'version': 1, "
        "'digest': req['digest'], 'probabilities': [0.01]}))\n"
    )
    config = {"task": "Inspect page", "guard_command": [sys.executable, str(spy)]}
    with pytest.raises(browser_guard.GuardRefused) as exc_info:
        asyncio.run(
            browser_guard.authorize(config, _sample_binding(), _sample_snapshot("Delete account"), "snap1:1", "d" * 64)
        )
    assert exc_info.value.code == "guard_refused"
    assert exc_info.value.basis == "keyword"
    assert not marker.exists()


def test_holder_error_includes_hint_and_guard_basis() -> None:
    unavail = browser_holder._error("guard_unavailable", "unavailable", basis="not_configured")
    assert unavail["ok"] is False
    assert unavail["dispatched"] is False
    assert unavail["guard_basis"] == "not_configured"
    assert "--guard-command" in unavail["hint"]

    refused = browser_holder._error("guard_refused", "refused", basis="keyword")
    assert refused["guard_basis"] == "keyword"
    assert "destructive" in refused["hint"]


# ── R1.2 Preserve final exception line in browser_session_holder ──────────────


def test_failure_line_extracts_final_exception_past_carets() -> None:
    tb = (
        "Traceback (most recent call last):\n"
        '  File "/repo/jevdual/python/jevdual/browser_session_holder.py", line 449, in run\n'
        "    driver, bridge = await bind_footwork_chrome(url=url)\n"
        "                     ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^\n"
        '  File "/repo/jevdual/python/jevdual/browser_driver.py", line 1072, in bind_footwork_chrome\n'
        '    raise RuntimeError("footwork\'s Chrome has no on-screen window after bounded recovery")\n'
        "RuntimeError: footwork's Chrome has no on-screen window after bounded recovery\n"
    )
    line = browser_session_holder._failure_line(tb)
    assert line == "RuntimeError: footwork's Chrome has no on-screen window after bounded recovery"
    assert browser_session_holder._failure_line("   \n\n") == "(no holder output)"


def test_holder_spawn_error_survives_cli_stopped_300_char_cut(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(browser_session_holder, "new_runtime", lambda: tmp_path)
    monkeypatch.setattr(browser_session_holder, "READY_TIMEOUT_S", 5.0)
    real_popen = __import__("subprocess").Popen

    def fake_popen(_cmd, **kwargs):
        script = (
            "def inner():\n"
            "    raise RuntimeError(\"footwork's Chrome has no on-screen window after bounded recovery\")\n"
            "def outer():\n"
            "    inner()\n"
            "outer()\n"
        )
        return real_popen([sys.executable, "-c", script], **kwargs)

    monkeypatch.setattr("subprocess.Popen", fake_popen)
    with pytest.raises(browser_session_holder.HolderUnavailable) as exc_info:
        browser_session_holder.spawn(url="http://127.0.0.1:8080/")
    collapsed = " ".join(str(exc_info.value).split())[:300]
    assert "RuntimeError: footwork's Chrome has no on-screen window" in collapsed


# ── R1.3 Typed router/invoke errors + secret redaction ────────────────────────


@pytest.mark.parametrize(
    ("raw_input", "expected_code"),
    [
        ("{bad json", "invoke_json_invalid"),
        (json.dumps({"command": "invoke", "args": []}), "invoke_recursive"),
        (json.dumps({"command": "", "args": []}), "invoke_command_invalid"),
        (json.dumps({"command": "--flag", "args": []}), "invoke_command_invalid"),
        (json.dumps({"command": "doctor", "args": {}}), "invoke_shape_invalid"),
        (json.dumps({"command": "doctor", "args": [17]}), "invoke_shape_invalid"),
        (json.dumps({"command": "doctor", "extra": 1, "args": []}), "invoke_shape_invalid"),
    ],
)
def test_invoke_error_codes_and_hints(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], raw_input: str, expected_code: str
) -> None:
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=io.BytesIO(raw_input.encode("utf-8"))))
    rc = agent_cli.route(["invoke", "--input", "-"], fw_cli._legacy_main)
    assert rc == 2
    env = json.loads(capsys.readouterr().out)
    assert env["exit_code"] == 2
    assert env["data"] is None
    assert env["error"]["code"] == expected_code
    assert env["error"].get("hint")


def test_invoke_unknown_command_and_parse_do_error_codes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    payload = json.dumps({"command": "totally_unknown_cmd", "args": []}).encode("utf-8")
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=io.BytesIO(payload)))
    rc = agent_cli.route(["invoke", "--input", "-"], fw_cli._legacy_main)
    assert rc == 2
    env = json.loads(capsys.readouterr().out)
    assert env["error"]["code"] == "unknown_command"
    assert env["error"]["hint"] == "footwork tools"

    # Missing session produces typed error.code == session_not_found
    rc_missing = agent_cli.route(["--json", "do", "type", "3", "--session", str(tmp_path / "missing")], fw_cli._legacy_main)
    assert rc_missing == 7
    env_missing = json.loads(capsys.readouterr().out)
    assert env_missing["error"]["code"] == "session_not_found"

    # Initialized session hitting parse_do SystemExit("type needs text") produces arguments_invalid + schema do hint
    sess = tmp_path / "sess"
    sess.mkdir()
    fw_session.SessionState(dir=str(sess), app="Calculator", pid=1, window_id=1, task="t").save()
    rc2 = agent_cli.route(["--json", "do", "type", "3", "--session", str(sess)], fw_cli._legacy_main)
    assert rc2 == 1
    env2 = json.loads(capsys.readouterr().out)
    assert env2["error"]["code"] == "arguments_invalid"
    assert env2["error"]["hint"] == "footwork --json schema do"


# ── R1.4 Published DO_OPERATIONS grammar ──────────────────────────────────────


def test_do_operations_single_source_of_truth_and_schema() -> None:
    assert tuple(fw_session.DO_OPERATIONS) == fw_session._ROUTES
    assert len(fw_session.DO_OPERATIONS) == 12
    for name, spec in fw_session.DO_OPERATIONS.items():
        parsed = fw_session.parse_do(list(spec["example"]))
        assert parsed[0] == name

    for path in (["do"], ["desktop", "do"], ["grant"]):
        sch = agent_cli._schema(path)
        assert set(sch["operations"]) == set(fw_session.DO_OPERATIONS)
        assert "grammar" in sch

    desktop_help = agent_cli._surface_help("desktop")
    for op_name in fw_session.DO_OPERATIONS:
        assert op_name in desktop_help


# ── R1.5 Structured look JSON + apps default filtering/grouping ───────────────


def test_observation_record_parity_and_secret_scrub() -> None:
    from jevdual.menu import Candidate, Menu
    from jevdual.native import NativeMenu

    cand = Candidate(
        id=4,
        role="textbox",
        label="API Key",
        operations=("type",),
        value="{secret}",
        section="Auth",
        selected=True,
    )
    menu = Menu(
        url="http://127.0.0.1/app",
        title="Novel App",
        page_text="Batch Ops {secret}",
        candidates=(cand,),
        by_operation={},
        omitted={"elements_incomplete": 1},
    )
    nm = NativeMenu(menu, {}, "snap-1", 100, 1, "Google Chrome", True, False, False)
    rec = fw_session.observation_record(nm, text_chars=100, receipt={"effect": "confirmed", "evidence": "ok", "text": "confirmed"})
    assert rec["schema"] == "footwork.observation"
    assert rec["incomplete"] is True
    assert "url" not in rec
    assert rec["elements"] == [
        {"id": 4, "role": "textbox", "label": "API Key", "value": "{secret}", "selected": True, "section": "Auth"}
    ]
    assert rec["receipt"]["effect"] == "confirmed"
    assert "secret-plaintext" not in json.dumps(rec)


def test_apps_default_filtering_grouping_and_json(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    class FakeDriver:
        async def list_apps(self, _inp):
            return SimpleNamespace(
                apps=[
                    SimpleNamespace(name="Chromium", pid=100, running=True, kind="desktop", bundle_id="chromium.desktop"),
                    SimpleNamespace(name="Chromium", pid=101, running=True, kind="desktop", bundle_id="chromium.desktop"),
                    SimpleNamespace(name="Firefox", pid=0, running=False, kind="desktop", bundle_id="firefox.desktop"),
                    SimpleNamespace(name="systemd", pid=1, running=True, kind=None, bundle_id=None),
                ]
            )

        async def shutdown(self):
            pass

    monkeypatch.setattr("jevdual.effectors.desktop_effector", lambda: FakeDriver())
    monkeypatch.setattr("jevdual.effectors.cua.list_apps_input", lambda: None)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(fw_cli, "_hyprland_window_pids", lambda: set())

    # Default text mode hides non-running & background daemons with explicit footer and groups duplicate PIDs
    rc = fw_cli._legacy_main(["apps"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "Chromium  [+1 pids]" in out
    assert "Firefox" not in out
    assert "systemd" not in out
    assert "1 not running, 1 background hidden" in out

    # --all restores everything
    rc_all = fw_cli._legacy_main(["apps", "--all"])
    assert rc_all == 0
    out_all = capsys.readouterr().out
    assert "Firefox" in out_all
    assert "systemd" in out_all

    # --json apps auto-injects --format json and emits structured data
    rc_json = agent_cli.route(["--json", "apps"], fw_cli._legacy_main)
    assert rc_json == 0
    env = json.loads(capsys.readouterr().out)
    assert env["output"] == ""
    assert env["data"]["schema"] == "footwork.apps"
    assert env["data"]["apps"] == [
        {"name": "Chromium", "pid": 100, "pids": [100, 101], "running": True, "bundle_id": "chromium.desktop", "kind": "desktop"}
    ]
    assert env["data"]["hidden"] == {"not_running": 1, "background": 1}


# ── R1.6 Compact CDP operation_summary ────────────────────────────────────────


def test_operation_summary_preserves_sha256_and_receipt_basis() -> None:
    full_evidence = {
        "protocol": "footwork.browser.cdp",
        "phase": "sent",
        "execution_receipt": {
            "basis": "activation_ack",
            "phase": "sent",
            "effect": "unverifiable",
            "dispatched": True,
            "error": None,
            "interval": {"start": 1.0, "end": 1.1},
            "binding": {"fingerprint": "x" * 1200},
            "projection": {"binding": {"fingerprint": "x" * 1200}},
        },
        "binding": {"fingerprint": "x" * 1200},
    }
    record = {
        "id": "op_1",
        "state": "unknown",
        "client_token": "tok-1",
        "history": [{"event": "admitted"}, {"event": "started"}, {"event": "retained"}],
        "evidence": full_evidence,
        "completion": "unverified",
        "retryable": False,
    }
    summary = browser_authority.operation_summary(record)
    expected_sha = hashlib.sha256(browser_authority.canonical(full_evidence).encode()).hexdigest()
    assert summary["detail"] == "summary"
    assert summary["evidence_sha256"] == expected_sha
    assert summary["history_len"] == 3
    assert "history" not in summary
    assert summary["evidence"]["execution_receipt"]["basis"] == "activation_ack"
    assert len(json.dumps(summary)) <= 0.4 * len(json.dumps(record))

    # --evidence full leaves record untouched
    unchanged = browser_cli._apply_evidence_detail({"ok": True, "operation": record}, "full")
    assert unchanged["operation"] == record


# ── R1.7 Brief tools & doctor preserve blockers/warnings/incompatible deps ────


def test_brief_doctor_never_drops_blockers_warnings_or_incompatible_deps() -> None:
    synthetic = {
        "platform": "linux",
        "supported": False,
        "prerequisite_status": "blocked",
        "dependency_status": "missing",
        "blockers": ["accessibility_missing", "x11_missing"],
        "warnings": ["Wayland unqualified"],
        "runtime": {"python_version": "3.12.1", "python_compatible": True, "architecture": "aarch64", "interpreter": "/abs/path"},
        "installation": {"profile": "full", "observed_extras": ["desktop"], "basis": "verbose"},
        "dependencies": {
            "psutil": {"version": "7.2.2", "compatible": True, "location": "/abs/site-packages"},
            "cua-driver": {"version": "0.1.0", "requirement": "==0.46.0", "compatible": False, "location": "/abs/site-packages"},
        },
        "acceleration": {"component": "jevdual._core", "available": True, "scope": "optional"},
        "host_prerequisites": {
            "platform": "linux",
            "architecture": "aarch64",
            "executables_present": {"chrome": True},
            "session_indicators_present": {"WAYLAND_DISPLAY": True},
            "prerequisite_candidates": {},
            "runtime_qualification": "not_checked",
            "verbose_extra": "x" * 2000,
        },
        "tool_families": [{"name": "ocr", "status": "unavailable", "missing": ["vision"], "description": "long text"}],
        "browser_profiles": {
            "cdp": {"profile": "owned-headless-cdp", "commands": ["start"], "typing": "disabled", "desktop_required": False, "cua_required": False, "runtime_qualification": "not_checked", "prerequisite_presence": {"chrome": True, "note": "verbose"}},
            "lightpanda": {"profile": "lightpanda-readonly", "commands": ["read", "guide", "artifact"], "typing": "disabled", "desktop_required": False, "cua_required": False, "model_required": False, "runtime_qualification": "not_checked", "prerequisite_presence": {"engine_found": False}},
            "legacy": {"profile": "full-desktop"},
        },
        "effect_verification": "not_asserted",
    }
    brief = agent_cli._doctor_brief(synthetic)
    assert brief["blockers"] == ["accessibility_missing", "x11_missing"]
    assert brief["warnings"] == ["Wayland unqualified"]
    assert brief["dependencies"]["cua-driver"]["compatible"] is False
    assert brief["dependencies"]["cua-driver"]["requirement"] == "==0.46.0"
    assert "location" not in brief["dependencies"]["psutil"]
    assert brief["tool_families"] == [{"name": "ocr", "status": "unavailable", "missing": ["vision"]}]
    assert brief["detail"] == "brief"


def test_brief_catalog_and_doctor_byte_ceilings(capsys: pytest.CaptureFixture[str]) -> None:
    rc_t = agent_cli.route(["tools"], fw_cli._legacy_main)
    assert rc_t == 0
    tools_out = capsys.readouterr().out
    assert len(tools_out.encode("utf-8")) < 4500

    rc_d = agent_cli.route(["doctor"], fw_cli._legacy_main)
    assert rc_d == 0
    doc_out = capsys.readouterr().out
    assert len(doc_out.encode("utf-8")) < 5500
