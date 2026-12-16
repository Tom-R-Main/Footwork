"""Agent entry-point contracts: routing preserves payloads, authority and result semantics."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from jevdual.agent_cli import route


def test_envelope_does_not_promote_exit_zero_to_effect_success(capsys):
    def legacy(args):
        assert args == ["do", "click", "12"]
        print('{"effect":"refused"}')
        return 0

    assert route(["--json", "do", "click", "12"], legacy) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["command_completed"] is True
    assert result["effect_verification"] == "not_asserted"
    assert result["data"] == {"effect": "refused"}
    assert result["output"] == ""
    assert "success" not in result


@pytest.mark.parametrize("payload", [None, [1, 2], "text", False, 0])
def test_json_envelope_keeps_structured_output_only_once(payload, capsys):
    def legacy(args):
        print(json.dumps(payload))
        print("diagnostic kept", file=sys.stderr)
        return 7

    assert route(["--json", "status"], legacy) == 7
    result = json.loads(capsys.readouterr().out)
    assert result["data"] == payload
    assert result["output"] == ""
    assert result["diagnostics"] == "diagnostic kept\n"
    assert result["command_completed"] is False


def test_json_envelope_keeps_non_json_stdout(capsys):
    def legacy(args):
        print("bound window\n{\"observation\":\"partial\"}")
        return 0

    assert route(["--json", "status"], legacy) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["data"] is None
    assert result["output"] == 'bound window\n{"observation":"partial"}\n'


def test_json_prefix_does_not_consume_literal_action_payload(capsys):
    seen = []
    assert route(["--json", "do", "type", "5", "--", "--json"], lambda args: seen.append(args)) == 0
    assert seen == [["do", "type", "5", "--", "--json"]]
    json.loads(capsys.readouterr().out)


def test_parser_failure_preserves_exit_code_and_json(capsys):
    def legacy(args):
        print("usage: invalid input", file=sys.stderr)
        raise SystemExit(2)

    assert route(["--json", "unknown"], legacy) == 2
    result = json.loads(capsys.readouterr().out)
    assert result["exit_code"] == 2 and result["command_completed"] is False
    assert "usage" in result["diagnostics"]


def test_secret_diagnostics_are_redacted_without_copying_argv(capsys):
    def legacy(args):
        print("token: fixture-private-value", file=sys.stderr)
        return 7

    assert route(["--json", "run", "--secret", "TOKEN=fixture-private-value"], legacy) == 7
    text = capsys.readouterr().out
    assert "fixture-private-value" not in text
    assert "[REDACTED]" in text
    assert "argv" not in json.loads(text)


def test_browser_start_routes_to_existing_gate():
    seen = []
    assert (
        route(
            ["browser", "start", "Read title", "--url", "https://example.test"],
            lambda args: seen.append(args),
        )
        == 0
    )
    assert seen == [["start", "--browser", "Read title", "--url", "https://example.test"]]


def test_desktop_start_requires_explicit_app(capsys):
    called = []
    assert route(["--json", "desktop", "start", "Write text"], lambda args: called.append(args)) == 2
    assert not called
    assert "--app" in json.loads(capsys.readouterr().out)["diagnostics"]
    assert (
        route(["desktop", "start", "Write text", "--app", "TextEdit"], lambda args: called.append(args)) == 0
    )
    assert called == [["start", "Write text", "--app", "TextEdit"]]


def test_surface_alias_refuses_session_from_other_surface(tmp_path, capsys):
    from jevdual.session import SessionState

    SessionState(str(tmp_path), "TextEdit", 1, 2, "task", mode="native").save()
    called = []
    assert (
        route(
            ["--json", "browser", "do", "click", "1", "--session", str(tmp_path)],
            lambda args: called.append(args),
        )
        == 2
    )
    assert not called
    assert "different surface" in json.loads(capsys.readouterr().out)["diagnostics"]


def test_json_cannot_corrupt_mcp_stdout(capsys):
    assert route(["--json", "capability", "server", "--scope", "x", "--journal", "y"], lambda args: 0) == 2
    assert "MCP server owns stdout" in json.loads(capsys.readouterr().out)["diagnostics"]


def test_schema_reports_actual_required_arguments(capsys):
    assert route(["schema", "capability", "config"], lambda args: 99) == 0
    fields = {r["name"]: r for r in json.loads(capsys.readouterr().out)["arguments"]}
    assert fields["source_pid"]["required"]
    assert fields["document"]["required"]
    assert route(["schema", "browser", "start"], lambda args: 99) == 0
    assert any(
        r["name"] == "task" and r["required"] for r in json.loads(capsys.readouterr().out)["arguments"]
    )
    assert route(["schema", "desktop", "do"], lambda args: 99) == 0
    fields = {r["name"]: r for r in json.loads(capsys.readouterr().out)["arguments"]}
    assert fields["web_text_range"]["required"] is False
    assert "UTF-16" in fields["web_text_range"]["help"]
    assert fields["click_delivery"]["required"] is False
    assert fields["click_delivery"]["choices"] == ["foreground"]
    assert route(["schema", "desktop", "start"], lambda args: 99) == 0
    fields = {r["name"]: r for r in json.loads(capsys.readouterr().out)["arguments"]}
    assert fields["window_id"]["required"] is False
    assert "untitled" in fields["window_id"]["help"]


def test_doctor_includes_optional_families_and_preserves_strict_code(monkeypatch, capsys):
    from jevdual import _native

    monkeypatch.setattr(_native, "core", None)

    def doctor(args):
        assert args == ["doctor", "--strict"]
        print('{"prerequisite_status":"blocked"}')
        return 1

    monkeypatch.setattr("jevdual.capability.cli.main", doctor)
    assert route(["--json", "doctor", "--strict"], lambda args: 99) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["data"]["prerequisite_status"] == "blocked"
    assert result["data"]["tool_families"]
    assert result["data"]["acceleration"]["available"] is False
    assert result["data"]["acceleration"]["component"] == "jevdual._core"
    assert "CUA" in result["data"]["acceleration"]["scope"]
    assert result["data"]["host_prerequisites"]["runtime_qualification"] == "unverified"
    assert result["output"] == ""


@pytest.mark.parametrize(
    "args", [["--help"], ["tools"], ["--json", "schema"], ["schema", "capability", "config"]]
)
def test_public_executable_discovery_from_unrelated_cwd(tmp_path, args):
    root = Path(__file__).resolve().parents[1]
    proc = subprocess.run(
        [sys.executable, "-m", "jevdual.cli", *args],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert str(root) not in proc.stdout or args == ["tools"]
    if args != ["--help"]:
        json.loads(proc.stdout)


def test_json_request_uses_same_router_and_preserves_payload(monkeypatch, capsys):
    import io

    monkeypatch.setattr(
        sys,
        "stdin",
        io.StringIO(
            json.dumps(
                {"command": "browser", "args": ["start", "Read title", "--url", "https://example.test"]}
            )
        ),
    )
    seen = []
    assert route(["invoke", "--input", "-"], lambda args: seen.append(args)) == 0
    assert seen == [["start", "--browser", "Read title", "--url", "https://example.test"]]
    assert json.loads(capsys.readouterr().out)["effect_verification"] == "not_asserted"


@pytest.mark.parametrize(
    "payload",
    [
        {"command": "invoke", "args": []},
        {"command": "tools", "args": "not a list"},
        {"command": "tools", "args": [1]},
        {"command": "tools", "args": [], "env": {}},
        {"command": "tools", "args": ["x"] * 257},
        {"command": "--help", "args": []},
    ],
)
def test_json_request_rejects_bad_shapes_before_execution(payload, monkeypatch, capsys):
    import io

    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    seen = []
    assert route(["invoke"], lambda args: seen.append(args)) == 2
    assert not seen
    assert json.loads(capsys.readouterr().out)["exit_code"] == 2


def test_json_request_bounds_input_and_refuses_mcp_wrapping(monkeypatch, capsys):
    import io

    monkeypatch.setattr(sys, "stdin", io.StringIO(" " * 65537))
    assert route(["invoke"], lambda args: 99) == 2
    assert "exceeds" in json.loads(capsys.readouterr().out)["diagnostics"]
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"command": "mcp", "args": []})))
    assert route(["invoke"], lambda args: 99) == 2
    assert "MCP server owns stdout" in json.loads(capsys.readouterr().out)["diagnostics"]


def test_auxiliary_schema_failure_remains_nonzero(monkeypatch, capsys):
    monkeypatch.setattr(
        "jevdual.tool_catalog.command_schema",
        lambda family, command: {"error": "optional_dependencies_missing"},
    )
    assert route(["--json", "schema", "workcell", "body"], lambda args: 99) == 2
    envelope = json.loads(capsys.readouterr().out)
    assert envelope["data"]["error"] == "optional_dependencies_missing"
    assert envelope["command_completed"] is False


def test_doctor_help_retains_captured_usage(capsys):
    assert route(["--json", "doctor", "--help"], lambda args: 99) == 0
    result = json.loads(capsys.readouterr().out)
    assert "--strict" in result["output"]
    assert result["exit_code"] == 0


@pytest.mark.parametrize("structured", [False, True])
def test_string_exit_retains_actual_parser_diagnostic(structured, capsys):
    from jevdual.session import parse_do

    words = ["do", "type", "3"]
    assert route((["--json"] if structured else []) + words, lambda args: parse_do(args[1:])) == 1
    captured = capsys.readouterr()
    message = json.loads(captured.out)["diagnostics"] if structured else captured.err
    assert "type needs text" in message


@pytest.mark.parametrize("structured", [False, True])
def test_string_exit_redacts_even_malformed_secret(structured, capsys):
    def legacy(args):
        raise SystemExit("--secret needs NAME=VALUE: opaque-test-credential")

    assert (
        route((["--json"] if structured else []) + ["run", "--secret", "opaque-test-credential"], legacy) == 1
    )
    captured = capsys.readouterr()
    assert "opaque-test-credential" not in captured.out + captured.err
    assert "[REDACTED]" in captured.out + captured.err


@pytest.mark.parametrize("structured", [False, True])
def test_actual_secret_parser_redacts_escaped_malformed_values(structured, capsys):
    from jevdual.cli import _secrets

    value = "opaque\ncredential"
    assert (
        route(
            (["--json"] if structured else []) + ["run", "--secret", value],
            lambda args: _secrets([value], "TextEdit"),
        )
        == 1
    )
    captured = capsys.readouterr()
    text = json.loads(captured.out)["diagnostics"] if structured else captured.err
    assert value not in text and repr(value)[1:-1] not in text
    assert "[REDACTED]" in text


def test_windows_discovery_schema_and_desktop_route_are_read_only(capsys):
    assert route(['schema', 'desktop', 'windows'], lambda args: 99) == 0
    schema = json.loads(capsys.readouterr().out)
    assert '--pid' in json.dumps(schema)
    seen = []
    assert route(['desktop', 'windows', '--pid', '77'], lambda args: seen.append(args) or 0) == 0
    assert seen == [['windows', '--pid', '77']]
    assert route(['browser', 'windows', '--pid', '77'], lambda args: pytest.fail('browser inventory routed')) == 2
    capsys.readouterr()


# ---- footwork.action/1 opt-in (FAR1) ---------------------------------------------------------

_ACTION = {"schema": "footwork.action/1", "op": "click", "phase": "resolved", "dispatched": True,
           "effect": "confirmed"}


def _owner(action, stdout="observation text", code=0, data=None):
    """A stand-in command owner that records a projection the way session handlers do."""
    from jevdual import session

    seen = []

    def legacy(args):
        seen.append(args)
        hook = session._CLI_RESULT_HOOK.get()
        if hook is not None and hook.get("action_result") is True:
            hook["action"] = action
        if data is not None:
            print(json.dumps(data))
        else:
            print(stdout)
        return code

    return legacy, seen


def test_action_result_flag_is_consumed_only_directly_after_json(capsys):
    legacy, seen = _owner(dict(_ACTION))
    assert route(["--json", "--action-result", "do", "click", "5"], legacy) == 0
    assert seen == [["do", "click", "5"]]
    result = json.loads(capsys.readouterr().out)
    assert result["data"] == {"action": _ACTION} and result["output"] == "observation text\n"
    assert result["effect_verification"] == "not_asserted" and result["error"] is None

    legacy, seen = _owner(dict(_ACTION))
    route(["--json", "do", "type", "5", "--", "--action-result"], legacy)
    assert seen == [["do", "type", "5", "--", "--action-result"]]
    assert json.loads(capsys.readouterr().out)["data"] is None

    legacy, seen = _owner(dict(_ACTION))
    route(["--action-result", "--json", "do", "click", "5"], legacy)
    assert seen == [["--action-result", "--json", "do", "click", "5"]]
    capsys.readouterr()


def test_action_result_absent_without_opt_in(capsys):
    legacy, _ = _owner(dict(_ACTION))
    assert route(["--json", "do", "click", "5"], legacy) == 0
    assert json.loads(capsys.readouterr().out)["data"] is None


@pytest.mark.parametrize(
    "argv",
    [
        ["do", "move", "file:item.txt", "Archive"],
        ["do", "--authorize", "click", "move", "file:item.txt", "Archive"],
        ["do", "unknown", "5"],
        ["look"],
        ["desktop", "do", "click", "5"],
        ["invoke"],
        ["do", "click", "5", "-h"],
        [],
    ],
)
def test_action_result_rejects_unsupported_command_before_dispatch(argv, capsys):
    legacy, seen = _owner(dict(_ACTION))
    assert route(["--json", "--action-result", *argv], legacy) == 2
    result = json.loads(capsys.readouterr().out)
    assert seen == [] and result["data"] is None
    assert result["error"]["code"] == "action_result_unsupported"


def test_action_result_accepts_click_with_option_values_named_like_operations(capsys):
    legacy, seen = _owner(dict(_ACTION))
    assert route(["--json", "--action-result", "do", "click", "5", "--authorize", "type",
                  "--snapshot-id", "key"], legacy) == 0
    assert seen == [["do", "click", "5", "--authorize", "type"]]
    assert json.loads(capsys.readouterr().out)["data"]["action"]["phase"] == "resolved"


def test_action_result_merges_after_legacy_classification(capsys):
    refused = {"schema": "footwork.action/1", "op": "click", "phase": "refused", "dispatched": False,
               "effect": "refused", "code": "stale_ref"}
    legacy_data = {"effect": "refused", "dispatched": False, "code": "stale_ref"}
    legacy, _ = _owner(refused, data=legacy_data, code=4)
    assert route(["--json", "--action-result", "do", "click", "5"], legacy) == 4
    result = json.loads(capsys.readouterr().out)
    assert result["error"]["code"] == "stale_ref"
    assert result["data"] == {**legacy_data, "action": refused}


@pytest.mark.parametrize("payload", [[1, 2], "text", 0, {"action": "legacy"}])
def test_action_result_never_replaces_non_object_or_existing_data(payload, capsys):
    legacy, _ = _owner(dict(_ACTION), data=payload)
    route(["--json", "--action-result", "status"], legacy)
    assert json.loads(capsys.readouterr().out)["data"] == payload


@pytest.mark.parametrize(
    "action",
    [
        {**_ACTION, "phase": "refused", "dispatched": None, "effect": "refused"},
        {**_ACTION, "phase": "refused", "effect": "refused"},
        {**_ACTION, "effect": "driver_confirmed"},
        {**_ACTION, "phase": "pending", "effect": "confirmed"},
        {**_ACTION, "dispatched": False},
        {**_ACTION, "dispatched": None},
        {**_ACTION, "phase": "replayed", "effect": None},
        {**_ACTION, "phase": "refused", "effect": "refused", "dispatched": False, "delivery": "delivered"},
        {**_ACTION, "dispatched": "yes"},
        {**_ACTION, "schema": "footwork.action/2"},
        {**_ACTION, "op": "move"},
        {**_ACTION, "op": "unknown"},
        "confirmed",
    ],
)
def test_action_result_drops_contradictory_projection(action, capsys):
    legacy, _ = _owner(action)
    route(["--json", "--action-result", "do", "click", "5"], legacy)
    assert json.loads(capsys.readouterr().out)["data"] is None


def test_action_result_keeps_only_allowlisted_identity_strings(capsys):
    action = {**_ACTION, "operation_id": "op-7", "session_ref": "", "action_id": 4, "text": "typed secret",
              "path": "/private/session", "label": "Delete", "evidence": {"x": 1}, "token": "t"}
    legacy, _ = _owner(action)
    route(["--json", "--action-result", "do", "click", "5"], legacy)
    projected = json.loads(capsys.readouterr().out)["data"]["action"]
    assert projected == {**_ACTION, "operation_id": "op-7"}


def test_action_result_is_advertised_by_schema(capsys):
    from jevdual.agent_cli import ACTION_OPS

    advertised = {
        "schema": "footwork.action/1",
        "prefix": ["--json", "--action-result"],
        "ops": list(ACTION_OPS),
        "commands": [*[f"do {op}" for op in ACTION_OPS], "status"],
    }
    for argv in (["--json", "schema"], ["--json", "schema", "do"]):
        assert route(argv, lambda args: 0) == 0
        assert json.loads(capsys.readouterr().out)["data"]["action_result"] == advertised
    route(["--json", "schema", "look"], lambda args: 0)
    assert "action_result" not in json.loads(capsys.readouterr().out)["data"]


def test_cooperative_stop_capability_is_advertised_and_routed(capsys):
    expected_stop = {
        "schema": "footwork.stop/1",
        "command": "stop",
        "cooperative_pre_dispatch": True,
        "cancellable_gestures": ["move", "drag"],
    }
    for argv in (["--json", "schema"], ["--json", "schema", "do"]):
        assert route(argv, lambda args: 0) == 0
        data = json.loads(capsys.readouterr().out)["data"]
        assert data["stop"] == expected_stop
    assert route(["--json", "schema", "look"], lambda args: 0) == 0
    assert "stop" not in json.loads(capsys.readouterr().out)["data"]

    assert route(["--json", "schema", "stop"], lambda args: 99) == 0
    stop_schema = json.loads(capsys.readouterr().out)["data"]
    assert stop_schema["command"] == ["stop"]
    arg_names = {row["name"] for row in stop_schema["arguments"]}
    assert {"session", "operation"} <= arg_names

    assert route(["--json", "tools"], lambda args: 99) == 0
    tools = json.loads(capsys.readouterr().out)["data"]
    assert "stop" in tools["commands"]
    assert "stop" in tools["surfaces"]["desktop"]["commands"]
    assert "stop" in tools["surfaces"]["browser"]["commands"]

    seen = []
    assert route(["desktop", "stop", "--session", "/nonexistent/session"], lambda args: seen.append(args) or 0) == 0
    assert seen == [["stop", "--session", "/nonexistent/session"]]

    seen.clear()
    assert route(["--json", "--action-result", "stop", "--session", "/nonexistent/session"], lambda args: seen.append(args) or 0) == 2
    result = json.loads(capsys.readouterr().out)
    assert seen == [] and result["data"] is None
    assert result["error"]["code"] == "action_result_unsupported"
