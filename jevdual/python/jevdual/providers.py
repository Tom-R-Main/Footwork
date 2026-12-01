"""Dual-track System 2 provider registry at parity with DemoGeek.

Track 1 — User coding-agent subscriptions (zero third-party credential scraping):
  - ``claude-code``  (``claude -p --output-format json --no-session-persistence --disable-slash-commands --permission-mode dontAsk --tools "" --strict-mcp-config --setting-sources user``)
  - ``codex``        (``codex exec --ignore-user-config --ephemeral --skip-git-repo-check --sandbox read-only -c approval_policy=never -c web_search=disabled --json -o <file> -`` using real ``CODEX_HOME`` so refresh-token rotation never logs the user out)
  - ``antigravity``  (``agy --input-format stream-json --output-format stream-json --disable-slash-commands --sandbox --print-timeout <N>s``)
  - ``opencode``     (``opencode run --format json --archived`` with isolated ``0700`` ``XDG_CONFIG_HOME`` and NDJSON event parsing)

Track 2 — Direct BYOK APIs (pinned HTTPS origins, or loopback-only for ``custom``):
  - ``anthropic``    (default ``claude-haiku-5-5``; also ``haiku``, ``sonnet``, ``claude-haiku-5-5``, ``claude-sonnet-5-5``, ``anthropic:<model>``)
  - ``openai``       (``openai`` or ``openai:<model>``)
  - ``openrouter``   (``openrouter`` or ``openrouter:<model>``, pinned ``https://openrouter.ai/api/v1``)
  - ``gemini``       (``gemini`` or ``gemini:<model>``)
  - ``custom:<url>|<model>`` (pinned ``https://`` or literal loopback ``http://127.0.0.1|localhost|[::1]``)
  - ``meta``         (legacy Meta Model API / Muse Spark 1.3 Contributor)
  - ``browser-use``  (browser-use hosted default)
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypeVar
from urllib.parse import urlsplit

from jevdual.keys import DEFAULT_ANTHROPIC_MODEL, META_BASE_URL, MUSE_CONTRIBUTOR, load_keys

T = TypeVar("T")

ANTHROPIC_BASE_URL = "https://api.anthropic.com"
OPENAI_BASE_URL = "https://api.openai.com/v1"
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_OPENAI_MODEL = "gpt-4.1-mini"
DEFAULT_OPENROUTER_MODEL = "anthropic/claude-haiku-5-5"
DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"

CODING_AGENT_PROVIDERS: tuple[str, ...] = ("claude-code", "codex", "antigravity", "opencode")
API_PROVIDERS: tuple[str, ...] = ("anthropic", "openai", "openrouter", "gemini", "custom", "meta", "browser-use")

_SECRET_ENV_RE = re.compile(r"(KEY|PASSWORD|SECRET|TOKEN)", re.IGNORECASE)
_ENV_ALLOWLIST = frozenset({"PATH", "HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "TERM", "TMPDIR", "SHELL"})

#: Fallback per-MTok pricing (input, output, cache_read) when browser-use lacks a model entry.
FALLBACK_PRICING_USD_PER_MTOK: dict[str, tuple[float, float, float]] = {
    "claude-haiku-5-5": (0.10, 0.50, 0.01),
    "claude-sonnet-5-5": (2.00, 10.00, 0.10),
    "muse-spark-1.3": (0.10, 0.20, 0.10),
    "muse-spark-1.3-contributor": (0.10, 0.20, 0.10),
}


def stripped_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """Minimal child environment matching DemoGeek host-custody rules: strip all secret/token vars
    and nested ``CLAUDECODE`` / ``CLAUDE_CODE_*`` markers."""
    env: dict[str, str] = {}
    for k, v in os.environ.items():
        if k == "CLAUDECODE" or k.startswith("CLAUDE_CODE_"):
            continue
        if _SECRET_ENV_RE.search(k):
            continue
        if k in _ENV_ALLOWLIST:
            env[k] = v
    if extra:
        env.update(extra)
    return env


def validate_custom_base_url(url: str) -> str:
    """Allow only HTTPS or literal loopback HTTP origins with no userinfo, query, or fragment
    (matches DemoGeek BYOK origin policy)."""
    cleaned = url.strip()
    parsed = urlsplit(cleaned)
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("custom base URL must not contain credentials (userinfo)")
    if parsed.query or parsed.fragment:
        raise ValueError("custom base URL must not contain a query string or fragment")
    if parsed.scheme == "https" and parsed.hostname:
        return cleaned
    if parsed.scheme == "http" and parsed.hostname in {"127.0.0.1", "localhost", "::1"}:
        return cleaned
    raise ValueError(
        f"custom base URL must use https:// or loopback http:// (127.0.0.1, localhost, [::1]), got {url!r}"
    )


def sanitize_llm_spec(spec: str | None) -> str | None:
    """Return a safe, credential-free representation of ``--llm`` for logs and run summaries."""
    if spec is None:
        return None
    raw = spec.strip()
    if raw.lower().startswith("custom:"):
        body = raw.split(":", 1)[1].strip()
        if "|" in body:
            url_part, model_part = (p.strip() for p in body.split("|", 1))
            parsed = urlsplit(url_part)
            host = parsed.hostname or ""
            port = f":{parsed.port}" if parsed.port else ""
            safe_url = f"{parsed.scheme}://{host}{port}{parsed.path}" if parsed.scheme and host else "<custom>"
            return f"custom:{safe_url}|{model_part}"
        return "custom:<redacted>"
    return raw


def _pinned_http_client() -> Any:
    """Async httpx client pinned against cross-origin redirects and ambient proxy env vars."""
    import httpx

    return httpx.AsyncClient(follow_redirects=False, trust_env=False)


def cost_basis(spec: str | None) -> str:
    """Return ``'subscription'`` for Track 1 coding agents, ``'api'`` for Track 2, or ``'none'``."""
    if not spec or spec.strip().lower() == "none":
        return "none"
    low = spec.strip().lower()
    alias = "antigravity" if (low == "agy" or low.startswith("agy:")) else low
    for agent in CODING_AGENT_PROVIDERS:
        if alias == agent or alias.startswith(agent + ":"):
            return "subscription"
    return "api"


def estimate_llm_cost(model: str | None, usage: Any) -> float:
    """Return browser-use's calculated cost, falling back to verified per-MTok rates when missing."""
    if usage is None:
        return 0.0
    cost = float(getattr(usage, "total_cost", 0.0) or 0.0)
    if cost > 0.0 or not model:
        return cost
    low = model.lower()
    for prefix, (in_rate, out_rate, cache_rate) in FALLBACK_PRICING_USD_PER_MTOK.items():
        if prefix in low:
            prompt_toks = int(getattr(usage, "total_prompt_tokens", 0) or 0)
            cached_toks = int(getattr(usage, "total_prompt_cached_tokens", 0) or 0)
            uncached_toks = max(0, prompt_toks - cached_toks)
            comp_toks = int(getattr(usage, "total_completion_tokens", 0) or 0)
            return uncached_toks / 1e6 * in_rate + cached_toks / 1e6 * cache_rate + comp_toks / 1e6 * out_rate
    return 0.0


def probe_coding_agents() -> dict[str, dict[str, Any]]:
    """Report installed coding-agent CLI paths without reading any third-party credential files."""
    bins = {"claude-code": "claude", "codex": "codex", "antigravity": "agy", "opencode": "opencode"}
    return {name: {"binary": binary, "path": shutil.which(binary)} for name, binary in bins.items()}


def _kill_sync_process_group(proc: subprocess.Popen[str]) -> None:
    """Kill an entire synchronous subprocess session/group on timeout and reap the leader."""
    if os.name == "nt":
        try:
            proc.kill()
        except OSError:
            pass
    else:
        for sig in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(proc.pid, sig)
            except (ProcessLookupError, PermissionError, OSError):
                break
            if sig == signal.SIGTERM:
                deadline = time.monotonic() + 0.5
                while time.monotonic() < deadline:
                    try:
                        os.killpg(proc.pid, 0)
                    except ProcessLookupError:
                        break
                    time.sleep(0.05)
    try:
        proc.wait(timeout=2.0)
    except (OSError, subprocess.TimeoutExpired):
        pass


def _run_probe_cmd(argv: list[str], *, timeout_s: float = 10.0) -> tuple[int | None, str]:
    """Run a bounded read-only CLI probe with stripped env and process-group timeout custody."""
    env = stripped_env({"CODEX_HOME": os.environ["CODEX_HOME"]} if "CODEX_HOME" in os.environ else None)
    try:
        proc = subprocess.Popen(
            argv,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
            start_new_session=(os.name != "nt"),
        )
    except OSError as exc:
        return None, f"{type(exc).__name__}: {exc}"[:160]
    try:
        stdout, stderr = proc.communicate(timeout=timeout_s)
    except subprocess.TimeoutExpired as exc:
        _kill_sync_process_group(proc)
        return None, f"TimeoutExpired: {exc}"[:160]
    except BaseException:
        _kill_sync_process_group(proc)
        raise
    out = (stdout or stderr or "").strip()
    return proc.returncode, out.splitlines()[0][:160] if out else ""


def probe_providers_detailed(*, timeout_s: float = 10.0) -> dict[str, Any]:
    """Cost-free readiness probe for Track 1 coding agents and Track 2 BYOK API keys."""
    agents: dict[str, dict[str, Any]] = {}
    bins = {"claude-code": "claude", "codex": "codex", "antigravity": "agy", "opencode": "opencode"}
    for name, binary in bins.items():
        path = shutil.which(binary)
        entry: dict[str, Any] = {
            "binary": binary,
            "installed": path is not None,
            "path": path,
            "version": None,
            "auth": "unknown",
            "cost_basis": "subscription",
        }
        if path is not None:
            rc, ver = _run_probe_cmd([path, "--version"], timeout_s=timeout_s)
            entry["version"] = ver if rc == 0 else None
            if name == "claude-code":
                rc_c, out_c = _run_probe_cmd([path, "auth", "status", "--json"], timeout_s=timeout_s)
                if rc_c == 0 and out_c:
                    try:
                        data = json.loads(out_c)
                    except json.JSONDecodeError:
                        data = None
                    if isinstance(data, dict):
                        logged_in = bool(data.get("loggedIn"))
                        entry["auth"] = "authenticated" if logged_in else "unauthenticated"
                        if data.get("authMethod"):
                            entry["auth_method"] = str(data["authMethod"])
                    else:
                        entry["auth"] = "probe_failed"
                else:
                    entry["auth"] = "probe_failed"
            elif name == "codex":
                rc_a, line_a = _run_probe_cmd([path, "login", "status"], timeout_s=timeout_s)
                low_a = line_a.lower()
                if rc_a == 0 and ("logged in" in low_a or "api key configured" in low_a):
                    entry["auth"] = "authenticated"
                elif rc_a is not None:
                    entry["auth"] = "unauthenticated"
                else:
                    entry["auth"] = "probe_failed"
            else:
                entry["auth"] = "cli_installed"
        agents[name] = entry

    key_presence = {k: bool(v) for k, v in load_keys().items()}
    if not key_presence.get("GEMINI_API_KEY") and os.environ.get("GOOGLE_API_KEY"):
        key_presence["GEMINI_API_KEY"] = True
    key_presence["CUSTOM_API_KEY"] = bool(os.environ.get("CUSTOM_API_KEY"))
    return {
        "coding_agents": agents,
        "api_keys_present": key_presence,
    }


def _split_system_messages(messages: list[Any]) -> tuple[str | None, list[Any]]:
    """Separate leading/system messages from conversational turns so adapters like ``claude-code``
    can pass them via ``--system-prompt`` instead of embedding ``[system]`` inside user stdin."""
    sys_parts: list[str] = []
    rest: list[Any] = []
    for m in messages:
        role = (
            str(m.get("role", "user")).lower()
            if isinstance(m, dict)
            else str(getattr(m, "role", type(m).__name__.replace("Message", "").lower())).lower()
        )
        if role == "system":
            content = m.get("content", "") if isinstance(m, dict) else getattr(m, "content", "")
            text = content if isinstance(content, str) else _flatten_messages([m])
            if text:
                sys_parts.append(text)
        else:
            rest.append(m)
    return ("\n\n".join(sys_parts) if sys_parts else None), rest


def _flatten_messages(messages: list[Any]) -> str:
    """Serialize dict or browser-use message objects into a clean text transcript for stdin."""
    parts: list[str] = []
    for m in messages:
        if isinstance(m, dict):
            role = str(m.get("role", "user"))
            content = m.get("content", "")
        else:
            role = getattr(m, "role", type(m).__name__.replace("Message", "").lower())
            content = getattr(m, "content", "")
        if isinstance(content, list):
            chunks = []
            for item in content:
                if isinstance(item, str):
                    chunks.append(item)
                elif isinstance(item, dict):
                    if item.get("type") == "text":
                        chunks.append(str(item.get("text", "")))
                    elif item.get("type") == "image_url":
                        chunks.append("[screenshot omitted in text-CLI adapter]")
                elif hasattr(item, "text"):
                    chunks.append(str(item.text))
                else:
                    chunks.append("[attachment]")
            text = "\n".join(c for c in chunks if c)
        else:
            text = str(content or "")
        parts.append(f"[{role}]\n{text}")
    return "\n\n".join(parts)


def _extract_json_object(raw: str) -> str:
    """Extract a JSON object from raw or fenced CLI output."""
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.DOTALL).strip()
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        return text[start : end + 1]
    return text


def _parse_opencode_ndjson(stdout: str) -> tuple[str, int, int]:
    """Parse ``opencode run --format json`` NDJSON event streams without mangling across events."""
    chunks: list[str] = []
    prompt_tokens = 0
    completion_tokens = 0
    parsed_any = False
    for line in stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(ev, dict):
            continue
        parsed_any = True
        part = ev.get("part")
        if isinstance(part, dict):
            if isinstance(part.get("text"), str) and part.get("type") in (None, "text", "output_text"):
                chunks.append(part["text"])
            tokens = part.get("tokens")
            if isinstance(tokens, dict):
                prompt_tokens += int(tokens.get("input") or 0)
                completion_tokens += int(tokens.get("output") or 0)
        elif ev.get("type") in ("text", "message", "assistant") and isinstance(ev.get("text"), str):
            chunks.append(ev["text"])
        elif isinstance(ev.get("result"), str):
            chunks.append(ev["result"])
    if parsed_any and chunks:
        return "".join(chunks), prompt_tokens, completion_tokens
    return stdout, prompt_tokens, completion_tokens


def _parse_codex_jsonl_usage(stdout: str) -> tuple[int, int, int]:
    """Extract token usage from ``codex exec --json`` NDJSON events if present."""
    prompt_tokens = 0
    cached_tokens = 0
    completion_tokens = 0
    for line in stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(ev, dict) and isinstance(ev.get("usage"), dict):
            u = ev["usage"]
            prompt_tokens += int(u.get("input_tokens") or 0)
            cached_tokens += int(u.get("cached_input_tokens") or 0)
            completion_tokens += int(u.get("output_tokens") or 0)
    return prompt_tokens, cached_tokens, completion_tokens


_JSON_SCHEMA_KEY_ALIASES: dict[str, str] = {
    "min_items": "minItems",
    "max_items": "maxItems",
    "unique_items": "uniqueItems",
    "min_length": "minLength",
    "max_length": "maxLength",
}


_SCHEMA_MAP_KEYS = frozenset({"properties", "$defs", "definitions", "patternProperties", "dependentSchemas"})


def _normalize_json_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Normalize Pydantic snake_case JSON Schema extras (e.g. browser-use's ``min_items``) into
    standard Draft-07/2020-12 keywords at schema-node level only (never renaming user property
    or definition names)."""

    def walk_schema(node: Any) -> Any:
        if isinstance(node, list):
            return [walk_schema(item) for item in node]
        if not isinstance(node, dict):
            return node
        out: dict[str, Any] = {}
        for k, v in node.items():
            if k in _SCHEMA_MAP_KEYS and isinstance(v, dict):
                out[k] = {field_name: walk_schema(sub) for field_name, sub in v.items()}
            elif k in ("enum", "const", "default", "examples"):
                out[k] = v
            else:
                target = _JSON_SCHEMA_KEY_ALIASES.get(k, k)
                out[target] = walk_schema(v)
        return out

    return walk_schema(schema)


def _strict_openai_schema(schema: dict[str, Any]) -> dict[str, Any] | None:
    """Normalize a JSON Schema for OpenAI/Codex strict ``--output-schema`` mode.

    Returns ``None`` if the schema contains an open dictionary (``additionalProperties: true`` or
    untyped object without ``properties``), in which case Codex falls back to prompt instructions
    plus local Pydantic validation.
    """
    import copy

    out = copy.deepcopy(schema)

    def walk(node: Any) -> bool:
        if isinstance(node, list):
            return all(walk(item) for item in node)
        if not isinstance(node, dict):
            return True
        if node.get("type") == "object":
            props = node.get("properties")
            if not isinstance(props, dict) or node.get("additionalProperties") is True:
                return False
            node["additionalProperties"] = False
            node["required"] = list(props.keys())
        for key in ("properties", "$defs", "definitions"):
            sub = node.get(key)
            if isinstance(sub, dict):
                for val in sub.values():
                    if not walk(val):
                        return False
        for key in ("items", "additionalProperties"):
            sub = node.get(key)
            if isinstance(sub, dict) and not walk(sub):
                return False
        for key in ("anyOf", "oneOf", "allOf"):
            sub = node.get(key)
            if isinstance(sub, list) and not walk(sub):
                return False
        return True

    return out if walk(out) else None


def _parse_agy_json(stdout: str) -> tuple[str, int, int, int]:
    """Parse ``agy`` JSON or ``stream-json`` NDJSON output; returns ``(text, in_tok, cache_read, out_tok)``."""
    text = stdout
    prompt_tokens = 0
    cached_tokens = 0
    completion_tokens = 0

    def _extract_result(obj: dict[str, Any]) -> bool:
        nonlocal text, prompt_tokens, cached_tokens, completion_tokens
        if obj.get("structured_output") is not None:
            text = json.dumps(obj["structured_output"])
        else:
            found = False
            for key in ("result", "response", "text", "content"):
                val = obj.get(key)
                if isinstance(val, str):
                    text = val
                    found = True
                    break
            if not found:
                return False
        u = obj.get("usage")
        if isinstance(u, dict):
            prompt_tokens = int(u.get("input_tokens") or u.get("prompt_tokens") or 0)
            cached_tokens = int(u.get("cache_read_tokens") or u.get("cache_read_input_tokens") or 0)
            completion_tokens = int(u.get("output_tokens") or u.get("completion_tokens") or 0)
        return True

    try:
        envelope = json.loads(stdout)
        if isinstance(envelope, dict) and _extract_result(envelope):
            return text, prompt_tokens, cached_tokens, completion_tokens
    except json.JSONDecodeError:
        pass

    for line in reversed(stdout.splitlines()):
        line = line.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if (
            isinstance(ev, dict)
            and ev.get("event") == "result"
            and isinstance(ev.get("result"), dict)
            and _extract_result(ev["result"])
        ):
            return text, prompt_tokens, cached_tokens, completion_tokens
    return text, prompt_tokens, cached_tokens, completion_tokens


@dataclass(frozen=True)
class LaunchSpec:
    argv: tuple[str, ...]
    stdin_text: str
    env: dict[str, str]
    cwd: Path
    output_file: Path | None = None


def build_coding_agent_launch(
    adapter: str,
    prompt: str,
    *,
    session_dir: Path,
    model: str | None = None,
    schema: dict[str, Any] | None = None,
    system_prompt: str | None = None,
    binary: str | None = None,
    timeout_s: float = 60.0,
) -> LaunchSpec:
    """Construct an isolated subprocess LaunchSpec matching DemoGeek's coding-agent custody rules."""
    session_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(session_dir, 0o700)
    work_dir = session_dir / "cwd"
    work_dir.mkdir(exist_ok=True, mode=0o700)

    if adapter == "claude-code":
        exe = binary or shutil.which("claude") or "claude"
        argv = [
            exe,
            "-p",
            "--output-format",
            "json",
            "--no-session-persistence",
            "--disable-slash-commands",
            "--permission-mode",
            "dontAsk",
            "--tools",
            "",
            "--strict-mcp-config",
            "--setting-sources",
            "user",
        ]
        if model:
            argv += ["--model", model]
        if system_prompt:
            argv += ["--system-prompt", system_prompt]
        if schema is not None:
            argv += ["--json-schema", json.dumps(_normalize_json_schema(schema), separators=(",", ":"))]
        return LaunchSpec(tuple(argv), prompt, stripped_env(), work_dir)

    if adapter == "codex":
        exe = binary or shutil.which("codex") or "codex"
        # Use the real CODEX_HOME with --ignore-user-config --ephemeral so OAuth refresh-token
        # rotation persists safely instead of being discarded with a temporary symlinked directory.
        out_file = session_dir / "last_message.txt"
        argv = [
            exe,
            "exec",
            "--ignore-user-config",
            "--ephemeral",
            "--skip-git-repo-check",
            "--sandbox",
            "read-only",
            "-c",
            "approval_policy=never",
            "-c",
            "web_search=disabled",
            "--color",
            "never",
            "--json",
            "-o",
            str(out_file),
        ]
        if model:
            argv += ["-m", model]
        if schema is not None:
            strict_schema = _strict_openai_schema(_normalize_json_schema(schema))
            if strict_schema is not None:
                schema_file = session_dir / "output_schema.json"
                schema_file.write_text(json.dumps(strict_schema), encoding="utf-8")
                os.chmod(schema_file, 0o600)
                argv += ["--output-schema", str(schema_file)]
        argv.append("-")
        extra = {"CODEX_HOME": os.environ["CODEX_HOME"]} if "CODEX_HOME" in os.environ else None
        return LaunchSpec(tuple(argv), prompt, stripped_env(extra), work_dir, output_file=out_file)

    if adapter == "antigravity":
        exe = binary or shutil.which("agy") or "agy"
        argv = [
            exe,
            "--input-format",
            "stream-json",
            "--output-format",
            "stream-json",
            "--disable-slash-commands",
            "--sandbox",
            "--print-timeout",
            f"{max(5, int(timeout_s))}s",
        ]
        if model:
            argv += ["--model", model]
        if schema is not None:
            schema_file = session_dir / "output_schema.json"
            schema_file.write_text(json.dumps(_normalize_json_schema(schema)), encoding="utf-8")
            os.chmod(schema_file, 0o600)
            argv += ["--json-schema", str(schema_file)]
        stdin_line = json.dumps({"event": "user", "message": {"role": "user", "content": prompt}}) + "\n"
        return LaunchSpec(tuple(argv), stdin_line, stripped_env(), work_dir)

    if adapter == "opencode":
        exe = binary or shutil.which("opencode") or "opencode"
        xdg_cfg = session_dir / "xdg_config"
        xdg_cfg.mkdir(exist_ok=True, mode=0o700)
        os.chmod(xdg_cfg, 0o700)
        oc_cfg = session_dir / "opencode.json"
        oc_cfg.write_text(
            json.dumps(
                {
                    "tools": {
                        "bash": False,
                        "edit": False,
                        "write": False,
                        "read": False,
                        "glob": False,
                        "grep": False,
                        "webfetch": False,
                    },
                    "mcp": {},
                }
            ),
            encoding="utf-8",
        )
        os.chmod(oc_cfg, 0o600)
        argv = [exe, "run", "--format", "json", "--archived"]
        if model:
            argv += ["-m", model]
        env = stripped_env({"XDG_CONFIG_HOME": str(xdg_cfg), "OPENCODE_CONFIG": str(oc_cfg)})
        if "XDG_DATA_HOME" in os.environ:
            env["XDG_DATA_HOME"] = os.environ["XDG_DATA_HOME"]
        return LaunchSpec(tuple(argv), prompt, env, work_dir)

    raise ValueError(f"unsupported coding-agent adapter: {adapter!r}")


async def _terminate_process_group(proc: asyncio.subprocess.Process, grace_s: float = 1.5) -> None:
    """Confirmed Stop: terminate the entire owned process group regardless of leader exit state.

    Shielded from repeat cancellation and verifies the process group is actually gone (not merely
    that the leader exited) before returning.
    """
    pgid = proc.pid

    async def _reap_group() -> None:
        if os.name == "nt":
            if proc.returncode is None:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
                try:
                    await asyncio.wait_for(proc.wait(), timeout=3.0)
                except (TimeoutError, ProcessLookupError):
                    pass
            return

        def _group_alive() -> bool:
            try:
                os.killpg(pgid, 0)
                return True
            except ProcessLookupError:
                return False
            except PermissionError:
                return False

        # Always signal the group even if proc.returncode is already set (exited leader + live child).
        try:
            os.killpg(pgid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError, OSError):
            pass

        if proc.returncode is None:
            try:
                await asyncio.wait_for(proc.wait(), timeout=min(grace_s, 0.5))
            except (TimeoutError, ProcessLookupError):
                pass

        deadline = time.monotonic() + grace_s
        while _group_alive() and time.monotonic() < deadline:
            await asyncio.sleep(0.05)

        if _group_alive():
            try:
                os.killpg(pgid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError, OSError):
                pass
            kill_deadline = time.monotonic() + 3.0
            while _group_alive() and time.monotonic() < kill_deadline:
                await asyncio.sleep(0.05)

        if proc.returncode is None:
            try:
                await asyncio.wait_for(proc.wait(), timeout=3.0)
            except (TimeoutError, ProcessLookupError):
                pass

    try:
        await asyncio.shield(_reap_group())
    except asyncio.CancelledError:
        # Ensure SIGKILL is sent synchronously if outer cancellation interrupts the shielded reap.
        if os.name != "nt":
            try:
                os.killpg(pgid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError, OSError):
                pass
        raise


class CodingAgentChatModel:
    """``browser-use``-compatible ``BaseChatModel`` backed by a user coding-agent CLI subscription."""

    def __init__(
        self,
        adapter: str,
        *,
        model: str | None = None,
        timeout_s: float = 60.0,
        binary: str | None = None,
    ):
        if adapter not in CODING_AGENT_PROVIDERS:
            raise ValueError(f"unknown coding-agent adapter {adapter!r}; expected one of {CODING_AGENT_PROVIDERS}")
        self.adapter = adapter
        self.model = model or adapter
        self._explicit_model = model
        self.timeout_s = timeout_s
        self._binary = binary

    @property
    def provider(self) -> str:
        return self.adapter

    @property
    def name(self) -> str:
        return f"{self.adapter}:{self.model}" if self._explicit_model else self.adapter

    @property
    def model_name(self) -> str:
        return self.model

    async def invoke_raw(
        self,
        messages: list[Any],
        *,
        schema: dict[str, Any] | None = None,
    ) -> tuple[str, int, int, int, int]:
        """Run one isolated CLI turn; returns ``(text, prompt_tokens, cached_tokens, cache_create_tokens, completion_tokens)``."""
        system_prompt: str | None = None
        if self.adapter == "claude-code":
            system_prompt, user_messages = _split_system_messages(messages)
            prompt = _flatten_messages(user_messages or messages)
        else:
            prompt = _flatten_messages(messages)
        if schema is not None and self.adapter != "claude-code":
            prompt += "\n\nRespond with ONLY a single valid JSON object matching this schema:\n" + json.dumps(schema)

        with tempfile.TemporaryDirectory(prefix="fw-agent-") as tmp:
            spec = build_coding_agent_launch(
                self.adapter,
                prompt,
                session_dir=Path(tmp),
                model=self._explicit_model,
                schema=schema,
                system_prompt=system_prompt,
                binary=self._binary,
                timeout_s=self.timeout_s,
            )
            proc = await asyncio.create_subprocess_exec(
                *spec.argv,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=str(spec.cwd),
                env=spec.env,
                start_new_session=(os.name != "nt"),
            )
            try:
                stdout_b, stderr_b = await asyncio.wait_for(
                    proc.communicate(spec.stdin_text.encode("utf-8")),
                    timeout=self.timeout_s,
                )
            except TimeoutError as exc:
                await _terminate_process_group(proc)
                raise RuntimeError(f"{self.adapter} CLI timed out after {self.timeout_s}s") from exc
            except BaseException:
                await _terminate_process_group(proc)
                raise
            finally:
                # Reap any lingering descendant processes even after normal leader exit.
                await _terminate_process_group(proc, grace_s=0.3)

            stdout = stdout_b.decode("utf-8", errors="replace").strip()
            stderr = stderr_b.decode("utf-8", errors="replace").strip()
            if proc.returncode != 0:
                raise RuntimeError(f"{self.adapter} CLI exited {proc.returncode}: {(stderr or stdout)[:300]}")

            file_text = ""
            if spec.output_file is not None and spec.output_file.is_file():
                file_text = spec.output_file.read_text(encoding="utf-8", errors="replace").strip()

        text = file_text or stdout
        total_prompt_tokens = 0
        cached_tokens = 0
        cache_create_tokens = 0
        completion_tokens = 0

        if self.adapter == "claude-code":
            try:
                envelope = json.loads(stdout)
                if isinstance(envelope, dict):
                    if envelope.get("structured_output") is not None:
                        text = json.dumps(envelope["structured_output"])
                    elif "result" in envelope:
                        text = str(envelope["result"])
                    u = envelope.get("usage") or {}
                    uncached = int(u.get("input_tokens") or 0)
                    cached_tokens = int(u.get("cache_read_input_tokens") or 0)
                    cache_create_tokens = int(u.get("cache_creation_input_tokens") or 0)
                    # Anthropic reports uncached/cache_read/cache_create separately; sum for total.
                    total_prompt_tokens = uncached + cached_tokens + cache_create_tokens
                    completion_tokens = int(u.get("output_tokens") or 0)
            except json.JSONDecodeError:
                pass
        elif self.adapter == "codex":
            # Codex/OpenAI reports input_tokens inclusive of cached_input_tokens (do not double-count).
            total_prompt_tokens, cached_tokens, completion_tokens = _parse_codex_jsonl_usage(stdout)
        elif self.adapter == "antigravity":
            text, total_prompt_tokens, cached_tokens, completion_tokens = _parse_agy_json(stdout)
        elif self.adapter == "opencode":
            text, total_prompt_tokens, completion_tokens = _parse_opencode_ndjson(stdout)

        return text, total_prompt_tokens, cached_tokens, cache_create_tokens, completion_tokens

    async def ainvoke(
        self,
        messages: list[Any],
        output_format: type[T] | None = None,
        **_: Any,
    ) -> Any:
        from browser_use.llm.views import ChatInvokeCompletion, ChatInvokeUsage

        schema = (
            output_format.model_json_schema()
            if (output_format is not None and hasattr(output_format, "model_json_schema"))
            else None
        )
        text, total_prompt_tokens, cached_tokens, cache_create_tokens, completion_tokens = await self.invoke_raw(
            messages, schema=schema
        )
        completion: Any = text
        if output_format is not None and hasattr(output_format, "model_validate_json"):
            completion = output_format.model_validate_json(_extract_json_object(text))
        usage = ChatInvokeUsage(
            prompt_tokens=total_prompt_tokens,
            prompt_cached_tokens=cached_tokens,
            prompt_cache_creation_tokens=cache_create_tokens,
            prompt_image_tokens=0,
            completion_tokens=completion_tokens,
            total_tokens=total_prompt_tokens + completion_tokens,
        )
        return ChatInvokeCompletion(completion=completion, usage=usage)


def resolve_llm(spec: str | None) -> Any:
    """Resolve a DemoGeek-parity provider string into a ``browser-use`` chat model.

    Examples:
      - ``anthropic`` / ``haiku`` / ``sonnet`` / ``claude-haiku-5-5`` / ``anthropic:<model>``
      - ``openai`` / ``openai:gpt-4.1-mini``
      - ``openrouter`` / ``openrouter:anthropic/claude-haiku-5-5``
      - ``gemini`` / ``gemini:gemini-2.5-flash``
      - ``custom:http://127.0.0.1:11434/v1|qwen2.5``
      - ``claude-code`` / ``claude-code:haiku``
      - ``codex`` / ``codex:gpt-5``
      - ``antigravity`` / ``agy`` / ``opencode``
      - ``meta`` / ``muse`` / ``browser-use``
    """
    if not spec or spec == "none":
        return None
    raw = spec.strip()
    low = raw.lower()

    # Track 1: coding-agent subscriptions
    alias = "antigravity" if (low == "agy" or low.startswith("agy:")) else low
    for agent in CODING_AGENT_PROVIDERS:
        if alias == agent or alias.startswith(agent + ":"):
            model = raw.split(":", 1)[1].strip() if ":" in raw else None
            return CodingAgentChatModel(agent, model=model or None)

    # Track 2: direct BYOK APIs (all origins pinned; redirects and ambient proxy env disabled)
    if low in ("anthropic", "haiku", "claude-haiku-5-5", "sonnet", "claude-sonnet-5-5") or low.startswith(
        "anthropic:"
    ):
        from browser_use.llm.anthropic.chat import ChatAnthropic

        key = os.environ.get("ANTHROPIC_API_KEY")
        if not key:
            raise SystemExit("ANTHROPIC_API_KEY is not set; materialize it into ~/.config/jevdual/ANTHROPIC_API_KEY")
        if ":" in raw:
            model = raw.split(":", 1)[1].strip() or DEFAULT_ANTHROPIC_MODEL
        elif low in ("sonnet", "claude-sonnet-5-5"):
            model = "claude-sonnet-5-5"
        else:
            model = DEFAULT_ANTHROPIC_MODEL
        return ChatAnthropic(
            model=model, api_key=key, base_url=ANTHROPIC_BASE_URL, http_client=_pinned_http_client()
        )

    if low == "openrouter" or low.startswith("openrouter:"):
        from browser_use.llm.openai.chat import ChatOpenAI

        key = os.environ.get("OPENROUTER_API_KEY")
        if not key:
            raise SystemExit("OPENROUTER_API_KEY is not set; materialize it into ~/.config/jevdual/OPENROUTER_API_KEY")
        model = raw.split(":", 1)[1].strip() if ":" in raw else DEFAULT_OPENROUTER_MODEL
        return ChatOpenAI(
            model=model or DEFAULT_OPENROUTER_MODEL,
            base_url=OPENROUTER_BASE_URL,
            api_key=key,
            temperature=0.0,
            http_client=_pinned_http_client(),
        )

    if low == "openai" or low.startswith("openai:"):
        from browser_use.llm.openai.chat import ChatOpenAI

        key = os.environ.get("OPENAI_API_KEY")
        if not key:
            raise SystemExit("OPENAI_API_KEY is not set; materialize it into ~/.config/jevdual/OPENAI_API_KEY")
        model = raw.split(":", 1)[1].strip() if ":" in raw else DEFAULT_OPENAI_MODEL
        return ChatOpenAI(
            model=model or DEFAULT_OPENAI_MODEL,
            base_url=OPENAI_BASE_URL,
            api_key=key,
            temperature=0.0,
            http_client=_pinned_http_client(),
        )

    if low == "gemini" or low.startswith("gemini:"):
        from browser_use.llm.google.chat import ChatGoogle

        key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
        if not key:
            raise SystemExit("GEMINI_API_KEY is not set; materialize it into ~/.config/jevdual/GEMINI_API_KEY")
        model = raw.split(":", 1)[1].strip() if ":" in raw else DEFAULT_GEMINI_MODEL
        return ChatGoogle(model=model or DEFAULT_GEMINI_MODEL, api_key=key, temperature=0.0)

    if low.startswith("custom:"):
        from browser_use.llm.openai.chat import ChatOpenAI

        body = raw.split(":", 1)[1].strip()
        if "|" not in body:
            raise SystemExit("custom provider format is custom:<base_url>|<model>")
        base_url, model = (p.strip() for p in body.split("|", 1))
        base_url = validate_custom_base_url(base_url)
        # Never fall back to OPENAI_API_KEY on an arbitrary custom endpoint.
        key = os.environ.get("CUSTOM_API_KEY") or "local-no-key"
        return ChatOpenAI(
            model=model,
            base_url=base_url,
            api_key=key,
            temperature=0.0,
            http_client=_pinned_http_client(),
        )

    if low in ("meta", "muse", MUSE_CONTRIBUTOR, "muse-spark-1.3"):
        from browser_use.llm.openai.chat import ChatOpenAI

        key = os.environ.get("MODEL_API_KEY")
        if not key:
            raise SystemExit(
                "MODEL_API_KEY is not set; materialize META_MODEL_API_KEY into ~/.config/jevdual first"
            )
        model = MUSE_CONTRIBUTOR if low in ("meta", "muse", MUSE_CONTRIBUTOR) else "muse-spark-1.3"
        return ChatOpenAI(
            model=model,
            base_url=META_BASE_URL,
            api_key=key,
            temperature=0.0,
            http_client=_pinned_http_client(),
        )

    if low == "browser-use":
        from browser_use import ChatBrowserUse  # type: ignore[attr-defined]

        return ChatBrowserUse()

    raise SystemExit(
        f"unknown --llm {spec!r}; supported: {', '.join((*CODING_AGENT_PROVIDERS, *API_PROVIDERS))}"
    )


def chat_fn(spec: str | None) -> Any:
    """Resolve a DemoGeek-parity ``--llm`` spec into a ``NativeS2`` ``ChatFn`` (``list[dict] -> ChatReply``).

    When ``spec`` is ``None`` or a Meta alias, delegates to ``desktop_s2.meta_chat_from_env()`` so
    existing ``footwork run`` callers and ``MODEL_API_KEY`` error behavior stay unchanged.
    """
    from jevdual.desktop_s2 import ChatReply, meta_chat_from_env

    if spec is None:
        return meta_chat_from_env()
    low = spec.strip().lower()
    if low == "none":
        return None
    if low in ("meta", "muse", MUSE_CONTRIBUTOR, "muse-spark-1.3"):
        model = MUSE_CONTRIBUTOR if low in ("meta", "muse", MUSE_CONTRIBUTOR) else "muse-spark-1.3"
        return meta_chat_from_env(model)

    # Track 1 coding agents work with zero browser-use dependency via invoke_raw
    alias = "antigravity" if (low == "agy" or low.startswith("agy:")) else low
    for agent in CODING_AGENT_PROVIDERS:
        if alias == agent or alias.startswith(agent + ":"):
            explicit_model = spec.split(":", 1)[1].strip() if ":" in spec else None
            cli_model = CodingAgentChatModel(agent, model=explicit_model or None)

            async def _call_cli(
                messages: list[dict[str, str]], *, _model: CodingAgentChatModel = cli_model
            ) -> ChatReply:
                text, total_p_tok, _c_read, _c_create, out_tok = await _model.invoke_raw(messages)
                return ChatReply(
                    content=text,
                    input_tokens=total_p_tok,
                    output_tokens=out_tok,
                    model=_model.name,
                )

            return _call_cli

    # Track 2 BYOK APIs via resolve_llm + browser-use message objects
    llm = resolve_llm(spec)
    if llm is None:
        return None

    async def _call_api(messages: list[dict[str, str]]) -> ChatReply:
        from browser_use.llm.messages import AssistantMessage, SystemMessage, UserMessage

        converted = []
        for m in messages:
            role = str(m.get("role", "user")).lower()
            content = str(m.get("content", ""))
            if role == "system":
                converted.append(SystemMessage(content=content))
            elif role == "assistant":
                converted.append(AssistantMessage(content=content))
            else:
                converted.append(UserMessage(content=content))
        res = await llm.ainvoke(converted)
        usage = getattr(res, "usage", None)
        return ChatReply(
            content=str(getattr(res, "completion", "") or ""),
            input_tokens=int(getattr(usage, "prompt_tokens", 0) or 0),
            output_tokens=int(getattr(usage, "completion_tokens", 0) or 0),
            model=getattr(llm, "model", None) or getattr(llm, "name", None),
        )

    return _call_api
