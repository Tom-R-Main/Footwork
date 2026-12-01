"""Tests for DemoGeek-parity dual-track System 2 providers (coding agents + direct BYOK APIs)."""

from __future__ import annotations

import asyncio
import json
import os
import stat
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from jevdual import providers


def test_stripped_env_removes_secrets_and_claudecode_markers(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-secret")
    monkeypatch.setenv("TYPESAFE_API_KEY", "ts-secret")
    monkeypatch.setenv("MY_CUSTOM_TOKEN", "tok-secret")
    monkeypatch.setenv("DB_PASSWORD", "pw-secret")
    monkeypatch.setenv("CLAUDECODE", "1")
    monkeypatch.setenv("CLAUDE_CODE_SSE_PORT", "1234")
    env = providers.stripped_env({"CODEX_HOME": "/tmp/codex-isolated"})
    assert "ANTHROPIC_API_KEY" not in env
    assert "TYPESAFE_API_KEY" not in env
    assert "MY_CUSTOM_TOKEN" not in env
    assert "DB_PASSWORD" not in env
    assert "CLAUDECODE" not in env
    assert "CLAUDE_CODE_SSE_PORT" not in env
    assert env["CODEX_HOME"] == "/tmp/codex-isolated"


def test_coding_agent_launch_specs_isolate_dirs_and_disable_tools(tmp_path: Path, monkeypatch):
    schema = {"type": "object", "properties": {"ok": {"type": "boolean"}}}
    monkeypatch.delenv("CODEX_HOME", raising=False)

    cc = providers.build_coding_agent_launch(
        "claude-code", "hello", session_dir=tmp_path / "cc", model="haiku", schema=schema, binary="/bin/claude"
    )
    assert cc.argv[:4] == ("/bin/claude", "-p", "--output-format", "json")
    assert "--no-session-persistence" in cc.argv and "--disable-slash-commands" in cc.argv
    assert "--permission-mode" in cc.argv and "dontAsk" in cc.argv
    assert "--tools" in cc.argv and "" in cc.argv and "--strict-mcp-config" in cc.argv and "--json-schema" in cc.argv
    assert "--bare" not in cc.argv
    assert cc.stdin_text == "hello"

    cx = providers.build_coding_agent_launch(
        "codex", "hello", session_dir=tmp_path / "cx", model="gpt-5", schema=schema, binary="/bin/codex"
    )
    assert "--ignore-user-config" in cx.argv and "--ephemeral" in cx.argv
    assert "--sandbox" in cx.argv and "read-only" in cx.argv and "--output-schema" in cx.argv
    assert "-o" in cx.argv and cx.output_file is not None
    # Never creates a temporary symlinked CODEX_HOME that would lose rotated refresh tokens
    assert "CODEX_HOME" not in cx.env
    assert not (tmp_path / "cx" / "codex_home").exists()

    ag = providers.build_coding_agent_launch(
        "antigravity", "hello", session_dir=tmp_path / "ag", schema=schema, binary="/bin/agy", timeout_s=45
    )
    assert ag.argv[:5] == ("/bin/agy", "--input-format", "stream-json", "--output-format", "stream-json")
    assert "--disable-slash-commands" in ag.argv and "--sandbox" in ag.argv
    assert "--print-timeout" in ag.argv and "45s" in ag.argv and "--json-schema" in ag.argv
    assert json.loads(ag.stdin_text) == {"event": "user", "message": {"role": "user", "content": "hello"}}

    oc = providers.build_coding_agent_launch(
        "opencode", "hello", session_dir=tmp_path / "oc", binary="/bin/opencode"
    )
    assert "--archived" in oc.argv and "--format" in oc.argv and "json" in oc.argv
    oc_cfg = json.loads(Path(oc.env["OPENCODE_CONFIG"]).read_text(encoding="utf-8"))
    assert oc_cfg["tools"]["bash"] is False and oc_cfg["mcp"] == {}


def test_resolve_llm_supports_anthropic_haiku_openrouter_custom_and_coding_agents(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-openai-test")

    haiku = providers.resolve_llm("anthropic")
    assert haiku.model == "claude-haiku-5-5"
    assert providers.resolve_llm("claude-haiku-5-5").model == "claude-haiku-5-5"
    assert providers.resolve_llm("sonnet").model == "claude-sonnet-5-5"
    assert providers.resolve_llm("claude-sonnet-5-5").model == "claude-sonnet-5-5"
    assert providers.cost_basis("claude-haiku-5-5") == "api"
    assert providers.cost_basis("claude-code") == "subscription"
    assert providers.cost_basis("agy") == "subscription"
    assert providers.cost_basis("none") == "none"

    or_llm = providers.resolve_llm("openrouter:anthropic/claude-haiku-5-5")
    assert or_llm.base_url == providers.OPENROUTER_BASE_URL and or_llm.model == "anthropic/claude-haiku-5-5"

    local = providers.resolve_llm("custom:http://127.0.0.1:11434/v1|qwen2.5")
    assert local.base_url == "http://127.0.0.1:11434/v1" and local.model == "qwen2.5"

    with pytest.raises(ValueError, match="https:// or loopback"):
        providers.resolve_llm("custom:http://example.com/v1|qwen")

    for spec, expected in (
        ("claude-code", "claude-code"),
        ("codex:gpt-5", "codex"),
        ("antigravity", "antigravity"),
        ("agy", "antigravity"),
        ("opencode", "opencode"),
    ):
        m = providers.resolve_llm(spec)
        assert isinstance(m, providers.CodingAgentChatModel) and m.provider == expected


def test_estimate_llm_cost_handles_claude_haiku_5_5_fallback():
    usage = SimpleNamespace(
        total_cost=0.0,
        total_prompt_tokens=1_000_000,
        total_prompt_cached_tokens=500_000,
        total_completion_tokens=200_000,
    )
    # 500k uncached * $0.10 + 500k cached * $0.01 + 200k out * $0.50 = 0.05 + 0.005 + 0.10 = 0.155
    assert providers.estimate_llm_cost("claude-haiku-5-5", usage) == pytest.approx(0.155)


def _write_exec_script(path: Path, body: str) -> Path:
    path.write_text(f"#!{sys.executable}\n{body}\n", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


def test_coding_agent_confirmed_stop_kills_process_group_on_timeout_and_cancel(tmp_path: Path):
    pid_file = tmp_path / "pids.json"
    stub = _write_exec_script(
        tmp_path / "sleepy_stub",
        f"""
import json, os, subprocess, sys, time
from pathlib import Path
grand = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
Path({str(pid_file)!r}).write_text(json.dumps({{"pgid": os.getpgrp(), "grand": grand.pid}}))
time.sleep(60)
""",
    )

    # 1. Timeout kills entire process group including grandchild
    model = providers.CodingAgentChatModel("claude-code", timeout_s=0.4, binary=str(stub))
    with pytest.raises(RuntimeError, match="timed out"):
        asyncio.run(model.invoke_raw([{"role": "user", "content": "hi"}]))
    pids = json.loads(pid_file.read_text(encoding="utf-8"))
    with pytest.raises(ProcessLookupError):
        os.killpg(pids["pgid"], 0)

    # 2. External asyncio cancellation (e.g. browser-use llm_timeout) also kills process group
    pid_file.unlink()

    async def cancel_mid_flight():
        m2 = providers.CodingAgentChatModel("claude-code", timeout_s=30.0, binary=str(stub))
        task = asyncio.create_task(m2.invoke_raw([{"role": "user", "content": "hi"}]))
        for _ in range(40):
            if pid_file.is_file():
                break
            await asyncio.sleep(0.05)
        assert pid_file.is_file()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(cancel_mid_flight())
    pids2 = json.loads(pid_file.read_text(encoding="utf-8"))
    with pytest.raises(ProcessLookupError):
        os.killpg(pids2["pgid"], 0)


def test_coding_agent_stub_env_stdin_cwd_and_envelope_parsing(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-leak-check")
    monkeypatch.setenv("CLAUDE_CODE_TEST", "1")
    capture = tmp_path / "capture.json"
    stub = _write_exec_script(
        tmp_path / "claude_stub",
        f"""
import json, os, sys
from pathlib import Path
prompt = sys.stdin.read()
Path({str(capture)!r}).write_text(json.dumps({{"argv": sys.argv, "cwd": os.getcwd(), "env": dict(os.environ), "stdin": prompt}}))
print(json.dumps({{"result": '{{"ok": true}}', "usage": {{"input_tokens": 11, "cache_read_input_tokens": 22, "output_tokens": 7}}}}))
""",
    )
    m = providers.CodingAgentChatModel("claude-code", timeout_s=10.0, binary=str(stub))
    text, p_tok, c_read, c_create, out_tok = asyncio.run(
        m.invoke_raw([{"role": "system", "content": "sys"}, {"role": "user", "content": "secret-prompt"}])
    )
    assert json.loads(text) == {"ok": True}
    assert (p_tok, c_read, c_create, out_tok) == (11, 22, 0, 7)
    seen = json.loads(capture.read_text(encoding="utf-8"))
    assert "secret-prompt" in seen["stdin"]
    assert all("secret-prompt" not in a for a in seen["argv"])
    assert "ANTHROPIC_API_KEY" not in seen["env"] and "CLAUDE_CODE_TEST" not in seen["env"]
    assert seen["cwd"].endswith("/cwd")


def test_opencode_ndjson_parsing_does_not_mangle_event_streams():
    ndjson = "\n".join(
        [
            json.dumps({"type": "step_start", "sessionID": "s1"}),
            json.dumps({"type": "text", "part": {"type": "text", "text": '{"note":"ok",', "tokens": {"input": 10, "output": 3}}}),
            json.dumps({"type": "text", "part": {"type": "text", "text": '"action":{"name":"wait"}}', "tokens": {"input": 0, "output": 4}}}),
            json.dumps({"type": "step_finish", "reason": "stop"}),
        ]
    )
    text, in_tok, out_tok = providers._parse_opencode_ndjson(ndjson)
    assert json.loads(text) == {"note": "ok", "action": {"name": "wait"}}
    assert (in_tok, out_tok) == (10, 7)


def test_cli_accepts_llm_flag_and_llm_probe_route(capsys):
    from jevdual.agent_cli import LEGACY
    from jevdual.cli import build_parser, main

    assert "llm" in LEGACY
    args = build_parser().parse_args(["run", "Check title", "--app", "Calculator", "--llm", "claude-code"])
    assert args.llm == "claude-code" and args.cmd == "run"
    args_default = build_parser().parse_args(["run", "Check title", "--app", "Calculator"])
    assert args_default.llm is None

    rc = main(["llm", "probe"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert set(payload) == {"coding_agents", "api_keys_present"}
    assert set(payload["coding_agents"]) == set(providers.CODING_AGENT_PROVIDERS)


def test_normalize_json_schema_rewrites_browser_use_min_items():
    raw = {"type": "object", "properties": {"action": {"type": "array", "min_items": 1, "max_items": 3}}}
    norm = providers._normalize_json_schema(raw)
    assert norm["properties"]["action"] == {"type": "array", "minItems": 1, "maxItems": 3}


def test_split_system_messages_extracts_system_prompt_for_claude_code(tmp_path: Path):
    sys_p, rest = providers._split_system_messages(
        [{"role": "system", "content": "Be concise."}, {"role": "user", "content": "Go."}]
    )
    assert sys_p == "Be concise." and len(rest) == 1 and rest[0]["role"] == "user"
    spec = providers.build_coding_agent_launch(
        "claude-code", "Go.", session_dir=tmp_path / "cc", system_prompt=sys_p, binary="/bin/claude"
    )
    assert "--system-prompt" in spec.argv and "Be concise." in spec.argv
