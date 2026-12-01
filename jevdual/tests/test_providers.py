"""Tests for DemoGeek-parity dual-track System 2 providers (coding agents + direct BYOK APIs)."""

from __future__ import annotations

import json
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


def test_coding_agent_launch_specs_isolate_dirs_and_disable_tools(tmp_path: Path):
    schema = {"type": "object", "properties": {"ok": {"type": "boolean"}}}

    cc = providers.build_coding_agent_launch(
        "claude-code", "hello", session_dir=tmp_path / "cc", model="haiku", schema=schema, binary="/bin/claude"
    )
    assert cc.argv[:5] == ("/bin/claude", "-p", "--output-format", "json", "--tools")
    assert "" in cc.argv and "--strict-mcp-config" in cc.argv and "--json-schema" in cc.argv
    assert cc.stdin_text == "hello"

    cx = providers.build_coding_agent_launch(
        "codex", "hello", session_dir=tmp_path / "cx", model="gpt-5", schema=schema, binary="/bin/codex"
    )
    assert "--sandbox" in cx.argv and "read-only" in cx.argv and "--output-schema" in cx.argv
    cfg_text = (Path(cx.env["CODEX_HOME"]) / "config.toml").read_text(encoding="utf-8")
    assert 'sandbox_mode = "read-only"' in cfg_text and 'approval_policy = "never"' in cfg_text

    ag = providers.build_coding_agent_launch(
        "antigravity", "hello", session_dir=tmp_path / "ag", binary="/bin/agy"
    )
    assert "--sandbox" in ag.argv and "--disable-telemetry" in ag.argv
    ag_cfg = json.loads((tmp_path / "ag" / "agy_home" / "config" / "config.json").read_text(encoding="utf-8"))
    assert ag_cfg["autoExecutionPolicy"] == "off" and ag_cfg["remoteControlEnabled"] is False

    oc = providers.build_coding_agent_launch(
        "opencode", "hello", session_dir=tmp_path / "oc", binary="/bin/opencode"
    )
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
