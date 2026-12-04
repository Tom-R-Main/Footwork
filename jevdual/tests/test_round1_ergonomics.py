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

# ── R1.1 Separate guard codes and basis-specific hints ────────────────────────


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


def test_holder_error_includes_basis_specific_hints() -> None:
    unavail = browser_holder._error("guard_unavailable", "unavailable", basis="not_configured")
    assert unavail["ok"] is False
    assert unavail["dispatched"] is False
    assert unavail["guard_basis"] == "not_configured"
    assert "--guard-command" in unavail["hint"]

    failed = browser_holder._error("guard_unavailable", "failed", basis="judgment_failed")
    assert failed["guard_basis"] == "judgment_failed"
    assert "adapter logs" in failed["hint"]
    assert "--guard-command" not in failed["hint"]

    refused = browser_holder._error("guard_refused", "refused", basis="keyword")
    assert refused["guard_basis"] == "keyword"
    assert "destructive" in refused["hint"]


# ── R1.2 Preserve final exception line in browser_session_holder ──────────────


def test_failure_line_handles_carets_multiline_trailing_prose_and_exception_group() -> None:
    tb = (
        "Traceback (most recent call last):\n"
        '  File "/repo/jevdual/python/jevdual/browser_session_holder.py", line 449, in run\n'
        "    driver, bridge = await bind_footwork_chrome(url=url)\n"
        "                     ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^\n"
        "RuntimeError: footwork's Chrome has no on-screen window after bounded recovery\n"
    )
    assert browser_session_holder._failure_line(tb) == (
        "RuntimeError: footwork's Chrome has no on-screen window after bounded recovery"
    )
    assert browser_session_holder._failure_line("   \n\n") == "(no holder output)"

    # Trailing log prose and multiline exception message keep the exception header
    multiline_and_prose = (
        "Traceback (most recent call last):\n"
        "  File 'x.py', line 1, in <module>\n"
        "RuntimeError: holder handshake failed\n"
        "second detail line\n"
        "cleanup note\n"
        '{"t": 123.4, "exit": 1}\n'
    )
    assert browser_session_holder._failure_line(multiline_and_prose) == "RuntimeError: holder handshake failed"

    # ExceptionGroup / TaskGroup box-drawing traceback
    exc_group = (
        "  + Exception Group Traceback (most recent call last):\n"
        "  |   File 'x.py', line 10, in run\n"
        "  | ExceptionGroup: unhandled errors in a TaskGroup (1 sub-exception)\n"
        "  +-+---------------- 1 ----------------\n"
        "    | ValueError: bad tab state\n"
        "    +------------------------------------\n"
    )
    assert browser_session_holder._failure_line(exc_group) == "ValueError: bad tab state"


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


# ── R1.3 Typed router/invoke errors + option misclassification guards ───────────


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


def test_bad_option_choices_classify_as_arguments_invalid_not_unknown_command(
    capsys: pytest.CaptureFixture[str],
) -> None:
    rc1 = agent_cli.route(["--json", "desktop", "look", "--format", "yaml"], fw_cli._legacy_main)
    assert rc1 == 2
    env1 = json.loads(capsys.readouterr().out)
    assert env1["error"]["code"] == "arguments_invalid"
    assert env1["error"]["hint"] == "footwork --json schema desktop look"

    rc2 = agent_cli.route(["--json", "browser", "cdp", "status", "--evidence", "typo"], fw_cli._legacy_main)
    assert rc2 == 2
    env2 = json.loads(capsys.readouterr().out)
    assert env2["error"]["code"] == "arguments_invalid"
    assert env2["error"]["hint"] == "footwork --json schema browser cdp status"

    rc3 = agent_cli.route(["--json", "doctor", "--detail", "typo"], fw_cli._legacy_main)
    assert rc3 == 2
    env3 = json.loads(capsys.readouterr().out)
    assert env3["error"]["code"] == "doctor_detail_invalid"


def test_exit7_stopped_classified_even_with_leading_warning_and_config_missing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def fake_legacy(_argv: list[str]) -> int:
        print("warning: noisy prelude", file=sys.stderr)
        print("stopped: session_not_found: missing", file=sys.stderr)
        return 7

    rc = agent_cli.route(["--json", "look", "--session", str(tmp_path / "none")], fake_legacy)
    assert rc == 7
    env = json.loads(capsys.readouterr().out)
    assert env["error"]["code"] == "session_not_found"

    def fake_missing_secret(_argv: list[str]) -> int:
        raise SystemExit("{API_KEY} names no secret: export FOOTWORK_SECRET_API_KEY")

    rc2 = agent_cli.route(["--json", "do", "type", "1", "{API_KEY}"], fake_missing_secret)
    assert rc2 == 1
    env2 = json.loads(capsys.readouterr().out)
    assert env2["error"]["code"] == "configuration_missing"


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

    sess = tmp_path / "sess"
    sess.mkdir()
    fw_session.SessionState(dir=str(sess), app="Calculator", pid=1, window_id=1, task="t").save()
    rc2 = agent_cli.route(["--json", "do", "type", "3", "--session", str(sess)], fw_cli._legacy_main)
    assert rc2 == 1
    env2 = json.loads(capsys.readouterr().out)
    assert env2["error"]["code"] == "arguments_invalid"
    assert env2["error"]["hint"] == "footwork --json schema do"


# ── R1.4 Published DO_OPERATIONS grammar ──────────────────────────────────────


def test_do_operations_single_source_of_truth_and_grant_notes() -> None:
    assert tuple(fw_session.DO_OPERATIONS) == fw_session._ROUTES
    assert len(fw_session.DO_OPERATIONS) == 12
    for name, spec in fw_session.DO_OPERATIONS.items():
        parsed = fw_session.parse_do(list(spec["example"]))
        assert parsed[0] == name

    for path in (["do"], ["desktop", "do"]):
        sch = agent_cli._schema(path)
        assert set(sch["operations"]) == set(fw_session.DO_OPERATIONS)
        assert "grammar" in sch

    grant_sch = agent_cli._schema(["grant"])
    assert "not accepted in grant" in grant_sch["operations"]["type"]["notes"]
    assert "not accepted in grant" in grant_sch["operations"]["append"]["notes"]

    desktop_help = agent_cli._surface_help("desktop")
    for op_name in fw_session.DO_OPERATIONS:
        assert op_name in desktop_help
    browser_help = agent_cli._surface_help("browser")
    assert "move file:" not in browser_help
    assert 'menu "A > B"' not in browser_help


# ── R1.5 Structured look JSON: completeness, dispatched=None, real secret scrub


def test_observation_record_completeness_dispatched_none_and_operations() -> None:
    from jevdual.menu import Candidate, Menu
    from jevdual.native import NativeMenu

    cand = Candidate(id=4, role="textbox", label="API Key", operations=("type", "click"), value="abc", section="Auth")
    menu = Menu(
        url="http://127.0.0.1/app",
        title="Novel App",
        page_text="short preview",
        candidates=(cand,),
        by_operation={},
        omitted={"cap": 10, "truncated": 1},
    )
    nm = NativeMenu(menu, {}, "snap-1", 100, 1, "Google Chrome", True, False, False)
    rec = fw_session.observation_record(
        nm,
        text_chars=500,
        receipt={"effect": "unverifiable", "evidence": "lost ack", "text": "unknown", "dispatched": None},
    )
    assert rec["incomplete"] is True
    assert rec["page_text"]["truncated"] is True
    assert rec["receipt"]["dispatched"] is None
    assert rec["elements"][0]["operations"] == ["click", "type"]


def test_cmd_look_json_real_secret_scrub_menu_bar_until_and_unscrubbable_fail_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from jevdual import ax
    from jevdual.menu import Candidate, Menu
    from jevdual.native import NativeMenu

    secret_val = "SuperSecretToken99"
    monkeypatch.setenv("FOOTWORK_SECRET_API", secret_val)

    sess_dir = tmp_path / "sess"
    sess_dir.mkdir()
    st = fw_session.SessionState(dir=str(sess_dir), app="DemoApp", pid=10, window_id=20, task="t", secret_names=["API"])
    st.save()

    class FakeDriver:
        async def shutdown(self) -> None:
            pass

    class FakeBridge:
        async def observe(self, *, screenshot_path=None):
            cand = Candidate(id=1, role="textbox", label=f"Field {secret_val}", operations=("type",), value=secret_val)
            menu = Menu(
                url=f"http://127.0.0.1/?k={secret_val}",
                title=f"Doc {secret_val}",
                page_text=f"Body contains {secret_val}",
                candidates=(cand,),
                by_operation={"type": (cand,)},
            )
            return NativeMenu(menu, {}, "snap-s1", 10, 20, "DemoApp", True, False, False)

    async def fake_bind(_state):
        return FakeDriver(), FakeBridge()

    monkeypatch.setattr(fw_session, "bind", fake_bind)
    monkeypatch.setattr(ax, "menu_paths", lambda _pid: [f"File > Recent > {secret_val}"])

    # 1) Scrubbable secret: redacted in elements, title, page_text, menu_bar, AND --until / timeout stderr
    rc = agent_cli.route(
        ["--json", "look", "--session", str(sess_dir), "--menu-bar", "--until", f"Btn {secret_val}", "--timeout", "0.1"],
        fw_cli._legacy_main,
    )
    assert rc == 6
    raw_out = capsys.readouterr().out
    assert secret_val not in raw_out
    env = json.loads(raw_out)
    assert env["output"] == ""
    assert env["data"]["until"]["claim"] == "appearance_only"
    assert env["data"]["until"]["label"] == "Btn {secret}"
    assert secret_val not in env["diagnostics"]

    # Normal --json look with --menu-bar (no timeout)
    rc2 = agent_cli.route(["--json", "look", "--session", str(sess_dir), "--menu-bar"], fw_cli._legacy_main)
    assert rc2 == 0
    raw2 = capsys.readouterr().out
    assert secret_val not in raw2
    env2 = json.loads(raw2)
    assert env2["data"]["menu_bar"] == ["File > Recent > {secret}"]
    assert env2["data"]["elements"][0]["value"] == "{secret}"

    # 2) Unscrubbable short secret (PIN=42) or missing env in second process -> fail closed with secrets_withheld
    monkeypatch.delenv("FOOTWORK_SECRET_API", raising=False)
    rc3 = agent_cli.route(["--json", "look", "--session", str(sess_dir), "--menu-bar"], fw_cli._legacy_main)
    assert rc3 == 0
    raw3 = capsys.readouterr().out
    assert secret_val not in raw3
    env3 = json.loads(raw3)
    assert env3["data"]["secrets_withheld"] is True
    assert env3["data"]["elements"][0]["value"] == "{secret_withheld}"
    assert env3["data"]["page_text"]["shown"] == "{secret_withheld}"
    assert env3["data"]["menu_bar"] == ["{secret_withheld}"]

    # 2-char PIN secret ("42") also withholds rather than leaking plaintext (including nested row/window/infobar controls)
    monkeypatch.setenv("FOOTWORK_SECRET_PIN", "42")
    st_pin = fw_session.SessionState(dir=str(sess_dir), app="DemoApp", pid=10, window_id=20, task="t", secret_names=["PIN"])
    st_pin.save()
    nm_pin = NativeMenu(
        Menu(
            "http://x",
            "PIN 42",
            "entered 42",
            (
                Candidate(
                    id=1,
                    role="button",
                    label="RowAction",
                    operations=("click",),
                    value="42",
                    native_row_control={"key_column": "PIN", "key_value": "42", "row_values": ["42"]},
                ),
                Candidate(
                    id=2,
                    role="button",
                    label="WinAction",
                    operations=("click",),
                    native_window_control={"title": "PIN 42"},
                ),
                Candidate(
                    id=3,
                    role="button",
                    label="BarAction",
                    operations=("click",),
                    native_infobar_control={"message": "code 42"},
                ),
            ),
            {},
        ),
        {},
        "s",
        10,
        20,
        "DemoApp",
        True,
        False,
        False,
    )
    rec_pin = fw_session.observation_record(nm_pin, receipt=None, state=st_pin)
    assert rec_pin["secrets_withheld"] is True
    assert "42" not in json.dumps(rec_pin)
    assert rec_pin["elements"][0]["native_row"] == "{secret_withheld}"
    assert rec_pin["elements"][1]["native_window"] == "{secret_withheld}"
    assert rec_pin["elements"][2]["native_infobar"] == "{secret_withheld}"

    # Scrubbable secret inside native_row_control, native_window_control, AND native_infobar_control
    # is redacted AND tombstoned so it cannot collide with or retarget a literal "{secret}" row.
    from jevdual.menu import qualified_control_identity
    from jevdual.native import NativeBridge, NativeBridgeError

    monkeypatch.setenv("FOOTWORK_SECRET_API", secret_val)
    real_row_pred = {
        "version": 2,
        "pid": 10,
        "window_id": 20,
        "document_url": f"http://127.0.0.1/?t={secret_val}",
        "table_headers": ["Token"],
        "row_values": [secret_val],
        "key_column": "Token",
        "key_value": secret_val,
        "role": "AXButton",
        "name": "Edit",
        "action": "AXPress",
    }
    literal_row_pred = {
        **real_row_pred,
        "document_url": "http://127.0.0.1/?t={secret}",
        "row_values": ["{secret}"],
        "key_value": "{secret}",
    }
    nm_controls = NativeMenu(
        Menu(
            "http://x",
            "Table",
            "Row",
            (
                Candidate(
                    id=1,
                    role="button",
                    label="Edit",
                    operations=("click",),
                    section=f"Token={secret_val}",
                    native_row_control=real_row_pred,
                ),
                Candidate(
                    id=2,
                    role="button",
                    label="FullScreen",
                    operations=("click",),
                    native_window_control={"title": f"Win {secret_val}", "pid": 10, "window_id": 20},
                ),
                Candidate(
                    id=3,
                    role="button",
                    label="CloseBar",
                    operations=("click",),
                    native_infobar_control={"message": f"Info {secret_val}"},
                ),
            ),
            {},
        ),
        {},
        "s",
        10,
        20,
        "DemoApp",
        True,
        False,
        False,
    )
    scrubbed_controls = fw_session.scrub(st, nm_controls)
    rec_controls = fw_session.observation_record(scrubbed_controls, receipt=None, state=st)
    assert secret_val not in json.dumps(rec_controls)
    assert rec_controls["elements"][0]["native_row"]["key_value"] == "{secret}"
    assert rec_controls["elements"][0]["native_row"]["secret_redacted"] is True
    assert rec_controls["elements"][1]["native_window"]["title"] == "Win {secret}"
    assert rec_controls["elements"][1]["native_window"]["secret_redacted"] is True
    assert rec_controls["elements"][2]["native_infobar"]["message"] == "Info {secret}"
    assert rec_controls["elements"][2]["native_infobar"]["secret_redacted"] is True

    # Redacted row loses qualification and refuses _rematch against a literal "{secret}" row
    assert qualified_control_identity(scrubbed_controls.menu.candidate(1)) is None
    fresh_literal = NativeMenu(
        Menu(
            "http://x",
            "Table",
            "Row",
            (
                Candidate(
                    id=1,
                    role="button",
                    label="Edit",
                    operations=("click",),
                    section="Token={secret}",
                    native_row_control=literal_row_pred,
                ),
            ),
            {},
        ),
        {},
        "s2",
        10,
        20,
        "DemoApp",
        True,
        False,
        False,
    )
    bridge = NativeBridge(driver=None, pid=10, window_id=20)
    with pytest.raises(NativeBridgeError) as rematch_exc:
        bridge._rematch(scrubbed_controls, fresh_literal, 1, "click")
    assert rematch_exc.value.reason == "target_secret_redacted"

    # Sentinel-equal secret value ("{secret}") still tombstones controls & blocks _rematch
    monkeypatch.setenv("FOOTWORK_SECRET_API", "{secret}")
    st_sentinel = fw_session.SessionState(dir=str(sess_dir), app="DemoApp", pid=10, window_id=20, task="t", secret_names=["API"])
    nm_sentinel = NativeMenu(
        Menu(
            "http://x",
            "Table",
            "Row",
            (
                Candidate(
                    id=1,
                    role="button",
                    label="Edit",
                    operations=("click",),
                    section="Token={secret}",
                    native_row_control=literal_row_pred,
                ),
            ),
            {},
        ),
        {},
        "s3",
        10,
        20,
        "DemoApp",
        True,
        False,
        False,
    )
    scrubbed_sentinel = fw_session.scrub(st_sentinel, nm_sentinel)
    assert scrubbed_sentinel.menu.candidate(1).native_row_control["secret_redacted"] is True
    assert qualified_control_identity(scrubbed_sentinel.menu.candidate(1)) is None
    with pytest.raises(NativeBridgeError) as sentinel_exc:
        bridge._rematch(scrubbed_sentinel, fresh_literal, 1, "click")
    assert sentinel_exc.value.reason == "target_secret_redacted"


def test_apps_window_owner_pid_preference_fail_open_and_ungrouped_all(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    class FakeDriver:
        async def list_apps(self, _inp):
            return SimpleNamespace(
                apps=[
                    SimpleNamespace(name="Chromium", pid=100, running=True, kind="desktop", bundle_id="chromium.desktop"),
                    SimpleNamespace(name="Chromium", pid=105, running=True, kind="desktop", bundle_id="chromium.desktop"),
                    SimpleNamespace(name="CustomAppImage", pid=200, running=True, kind=None, bundle_id=None),
                    SimpleNamespace(name="Firefox", pid=0, running=False, kind="desktop", bundle_id="firefox.desktop"),
                    SimpleNamespace(name="systemd", pid=1, running=True, kind=None, bundle_id=None),
                ]
            )

        async def shutdown(self):
            pass

    monkeypatch.setattr("jevdual.effectors.desktop_effector", lambda: FakeDriver())
    monkeypatch.setattr("jevdual.effectors.cua.list_apps_input", lambda: None)
    monkeypatch.setattr(sys, "platform", "linux")

    # 1) When Hyprland census is available: window-owner PID 105 wins over lower helper PID 100;
    #    windowed CustomAppImage (pid 200) is kept; non-windowed systemd (pid 1) is hidden.
    monkeypatch.setattr(fw_cli, "_hyprland_window_pids", lambda: ({105, 200}, True))
    rc_json = agent_cli.route(["--json", "apps"], fw_cli._legacy_main)
    assert rc_json == 0
    env = json.loads(capsys.readouterr().out)
    assert env["output"] == ""
    assert env["data"]["window_census"] == "available"
    by_name = {a["name"]: a for a in env["data"]["apps"]}
    assert by_name["Chromium"]["pid"] == 105
    assert by_name["Chromium"]["pids"] == [100, 105]
    assert "CustomAppImage" in by_name
    assert "systemd" not in by_name
    assert env["data"]["hidden"] == {"not_running": 1, "background": 1}

    # 2) When window census is unavailable (e.g. X11/IPC failure): fail open — do NOT hide CustomAppImage!
    monkeypatch.setattr(fw_cli, "_hyprland_window_pids", lambda: (set(), False))
    rc_open = agent_cli.route(["--json", "apps"], fw_cli._legacy_main)
    assert rc_open == 0
    env_open = json.loads(capsys.readouterr().out)
    assert env_open["data"]["window_census"] == "unavailable"
    names_open = {a["name"] for a in env_open["data"]["apps"]}
    assert "CustomAppImage" in names_open
    assert env_open["data"]["hidden"]["background"] == 0

    # 3) Text --all prints every original PID ungrouped
    rc_all = fw_cli._legacy_main(["apps", "--all"])
    assert rc_all == 0
    out_all = capsys.readouterr().out
    assert "    100  Chromium" in out_all
    assert "    105  Chromium" in out_all
    assert "Firefox" in out_all


# ── R1.6 Compact CDP operation_summary ────────────────────────────────────────


def test_operation_summary_preserves_custody_reply_code_guard_and_sha256() -> None:
    full_evidence = {
        "protocol": "footwork.browser.cdp",
        "phase": "not_sent",
        "guard": {"producer": "footwork.browser.guard", "version": 1, "decision": "allow", "digest": "a" * 64},
        "execution_receipt": {
            "basis": "qualified_gate",
            "custody": "returned",
            "phase": "not_sent",
            "effect": "refused",
            "dispatched": False,
            "error": None,
            "interval": {"start": 1.0, "end": 1.1},
            "reply": {"status": "refused", "dispatched": False, "route": "dom_event_native_button", "code": "button_disabled"},
            "binding": {"fingerprint": "x" * 1200},
            "projection": {"binding": {"fingerprint": "x" * 1200}},
        },
        "binding": {"fingerprint": "x" * 1200},
    }
    record = {
        "id": "op_1",
        "state": "failed",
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
    rcpt = summary["evidence"]["execution_receipt"]
    assert rcpt["basis"] == "qualified_gate"
    assert rcpt["custody"] == "returned"
    assert rcpt["reply_code"] == "button_disabled"
    assert summary["evidence"]["guard"] == {"decision": "allow", "digest": "a" * 64}
    assert len(json.dumps(summary)) <= 0.4 * len(json.dumps(record))

    # --evidence full leaves record untouched
    unchanged = browser_cli._apply_evidence_detail({"ok": True, "operation": record}, "full")
    assert unchanged["operation"] == record


# ── R1.7 Brief tools & doctor preserve caveats, scope/journal, and prereqs ────


def test_brief_doctor_preserves_scope_journal_caveats_and_blockers(
    capsys: pytest.CaptureFixture[str],
) -> None:
    synthetic = {
        "platform": "linux",
        "supported": False,
        "prerequisite_status": "blocked",
        "dependency_status": "missing",
        "blockers": ["accessibility_missing"],
        "warnings": ["Wayland unqualified"],
        "qualification": "Prerequisites only.",
        "profile_note": "Native desktop blockers do not apply to headless CDP.",
        "limitation": "Linux X11 preview only.",
        "scope": {"valid": True, "target": "demo"},
        "journal": {"status": "not_created"},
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
        },
        "tool_families": [{"name": "ocr", "status": "unavailable", "missing": ["vision"]}],
        "browser_profiles": {
            "cdp": {"profile": "owned-headless-cdp", "commands": ["start"], "typing": "disabled", "activation": "button only", "completion": "unverified", "desktop_required": False, "cua_required": False, "runtime_qualification": "not_checked", "prerequisite_presence": {"chrome": True}},
            "lightpanda": {"profile": "lightpanda-readonly", "commands": ["read", "guide", "artifact"], "typing": "disabled", "desktop_required": False, "cua_required": False, "model_required": False, "runtime_qualification": "not_checked", "prerequisite_presence": {"engine_found": False}},
            "legacy": {"profile": "full-desktop"},
        },
        "effect_verification": "not_asserted",
    }
    brief = agent_cli._doctor_brief(synthetic)
    assert brief["blockers"] == ["accessibility_missing"]
    assert brief["warnings"] == ["Wayland unqualified"]
    assert brief["qualification"] == "Prerequisites only."
    assert brief["profile_note"] == "Native desktop blockers do not apply to headless CDP."
    assert brief["scope"] == {"valid": True, "target": "demo"}
    assert brief["journal"] == {"status": "not_created"}
    assert brief["browser_profiles"]["cdp"]["completion"] == "unverified"
    assert brief["dependencies"]["cua-driver"]["compatible"] is False

    # Public route test: --json doctor --journal <missing> keeps data.journal in brief mode
    rc = agent_cli.route(["--json", "doctor", "--journal", "/dev/null/no-journal"], fw_cli._legacy_main)
    assert rc == 0
    env = json.loads(capsys.readouterr().out)
    assert env["data"]["journal"] == "not_created"


def test_brief_catalog_preserves_truth_caveats_and_prerequisites(capsys: pytest.CaptureFixture[str]) -> None:
    rc_t = agent_cli.route(["tools"], fw_cli._legacy_main)
    assert rc_t == 0
    tools_out = capsys.readouterr().out
    tools_data = json.loads(tools_out)
    cdp = tools_data["surfaces"]["browser"]["cdp"]
    lp = tools_data["surfaces"]["browser"]["lightpanda"]
    assert "requirements" in cdp and any("judgment" in r for r in cdp["requirements"])
    assert "activation" in cdp and "completion" in cdp
    assert "network" in lp and "input" in lp
    assert len(tools_out.encode("utf-8")) < 5200

    rc_d = agent_cli.route(["doctor"], fw_cli._legacy_main)
    assert rc_d == 0
    doc_out = capsys.readouterr().out
    doc_data = json.loads(doc_out)
    assert "qualification" in doc_data and "profile_note" in doc_data
    assert len(doc_out.encode("utf-8")) < 5500
