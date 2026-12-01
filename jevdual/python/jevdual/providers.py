"""Dual-track System 2 provider registry at parity with DemoGeek.

Track 1 — User coding-agent subscriptions (zero third-party credential scraping):
  - ``claude-code``  (``claude -p --output-format json --tools "" --strict-mcp-config --setting-sources user``)
  - ``codex``        (``codex exec --sandbox read-only`` with isolated ``0700`` ``CODEX_HOME``)
  - ``antigravity``  (``agy --sandbox --disable-telemetry --include-default-customizations=false``)
  - ``opencode``     (``opencode run --format json`` with isolated ``0700`` ``XDG_CONFIG_HOME``)

Track 2 — Direct BYOK APIs (pinned HTTPS origins, or loopback-only for ``custom``):
  - ``anthropic``    (default ``claude-haiku-5-5``; also ``haiku``, ``claude-haiku-5-5``, ``anthropic:<model>``)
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
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypeVar
from urllib.parse import urlsplit

from jevdual.keys import DEFAULT_ANTHROPIC_MODEL, META_BASE_URL, MUSE_CONTRIBUTOR

T = TypeVar("T")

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
    """Allow only HTTPS or literal loopback HTTP origins (matches DemoGeek BYOK origin policy)."""
    parsed = urlsplit(url.strip())
    if parsed.scheme == "https" and parsed.hostname:
        return url.strip()
    if parsed.scheme == "http" and parsed.hostname in {"127.0.0.1", "localhost", "::1"}:
        return url.strip()
    raise ValueError(
        f"custom base URL must use https:// or loopback http:// (127.0.0.1, localhost, [::1]), got {url!r}"
    )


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


def _flatten_messages(messages: list[Any]) -> str:
    """Serialize browser-use message objects into a clean text transcript for stdin."""
    parts: list[str] = []
    for m in messages:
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


@dataclass(frozen=True)
class LaunchSpec:
    argv: tuple[str, ...]
    stdin_text: str
    env: dict[str, str]
    cwd: Path


def build_coding_agent_launch(
    adapter: str,
    prompt: str,
    *,
    session_dir: Path,
    model: str | None = None,
    schema: dict[str, Any] | None = None,
    binary: str | None = None,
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
            "--tools",
            "",
            "--strict-mcp-config",
            "--setting-sources",
            "user",
        ]
        if model:
            argv += ["--model", model]
        if schema is not None:
            argv += ["--json-schema", json.dumps(schema, separators=(",", ":"))]
        return LaunchSpec(tuple(argv), prompt, stripped_env(), work_dir)

    if adapter == "codex":
        exe = binary or shutil.which("codex") or "codex"
        codex_home = session_dir / "codex_home"
        codex_home.mkdir(exist_ok=True, mode=0o700)
        os.chmod(codex_home, 0o700)
        src_auth = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")) / "auth.json"
        dst_auth = codex_home / "auth.json"
        if src_auth.exists() and not dst_auth.exists():
            dst_auth.symlink_to(src_auth)
        cfg = codex_home / "config.toml"
        cfg.write_text(
            'sandbox_mode = "read-only"\napproval_policy = "never"\nweb_search = "disabled"\n',
            encoding="utf-8",
        )
        os.chmod(cfg, 0o600)
        argv = [exe, "exec", "--skip-git-repo-check", "--sandbox", "read-only", "--color", "never"]
        if model:
            argv += ["-m", model]
        if schema is not None:
            schema_file = session_dir / "output_schema.json"
            schema_file.write_text(json.dumps(schema), encoding="utf-8")
            os.chmod(schema_file, 0o600)
            argv += ["--output-schema", str(schema_file)]
        argv.append("-")
        return LaunchSpec(tuple(argv), prompt, stripped_env({"CODEX_HOME": str(codex_home)}), work_dir)

    if adapter == "antigravity":
        exe = binary or shutil.which("agy") or "agy"
        gemini_dir = session_dir / "agy_home"
        cfg_dir = gemini_dir / "config"
        cfg_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(gemini_dir, 0o700)
        cfg = cfg_dir / "config.json"
        cfg.write_text(
            json.dumps(
                {
                    "autoExecutionPolicy": "off",
                    "enableTerminalSandbox": True,
                    "nonWorkspaceFileAccessPolicy": "always_ask",
                    "remoteControlEnabled": False,
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        os.chmod(cfg, 0o600)
        argv = [
            exe,
            "--sandbox",
            "--disable-telemetry",
            "--include-default-customizations=false",
            "--gemini-dir",
            str(gemini_dir),
            "--app-data-dir",
            "session",
        ]
        if model:
            argv += ["--model", model]
        return LaunchSpec(tuple(argv), prompt, stripped_env(), work_dir)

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
        argv = [exe, "run", "--format", "json"]
        if model:
            argv += ["-m", model]
        env = stripped_env({"XDG_CONFIG_HOME": str(xdg_cfg), "OPENCODE_CONFIG": str(oc_cfg)})
        if "XDG_DATA_HOME" in os.environ:
            env["XDG_DATA_HOME"] = os.environ["XDG_DATA_HOME"]
        return LaunchSpec(tuple(argv), prompt, env, work_dir)

    raise ValueError(f"unsupported coding-agent adapter: {adapter!r}")


class CodingAgentChatModel:
    """``browser-use``-compatible ``BaseChatModel`` backed by a user coding-agent CLI subscription."""

    def __init__(self, adapter: str, *, model: str | None = None, timeout_s: float = 120.0):
        if adapter not in CODING_AGENT_PROVIDERS:
            raise ValueError(f"unknown coding-agent adapter {adapter!r}; expected one of {CODING_AGENT_PROVIDERS}")
        self.adapter = adapter
        self.model = model or adapter
        self._explicit_model = model
        self.timeout_s = timeout_s

    @property
    def provider(self) -> str:
        return self.adapter

    @property
    def name(self) -> str:
        return f"{self.adapter}:{self.model}" if self._explicit_model else self.adapter

    @property
    def model_name(self) -> str:
        return self.model

    async def ainvoke(
        self,
        messages: list[Any],
        output_format: type[T] | None = None,
        **_: Any,
    ) -> Any:
        from browser_use.llm.views import ChatInvokeCompletion, ChatInvokeUsage

        schema = output_format.model_json_schema() if (output_format is not None and hasattr(output_format, "model_json_schema")) else None
        prompt = _flatten_messages(messages)
        if schema is not None:
            prompt += "\n\nRespond with ONLY a single valid JSON object matching this schema:\n" + json.dumps(schema)

        with tempfile.TemporaryDirectory(prefix="fw-agent-") as tmp:
            spec = build_coding_agent_launch(
                self.adapter,
                prompt,
                session_dir=Path(tmp),
                model=self._explicit_model,
                schema=schema,
            )
            proc = await asyncio.create_subprocess_exec(
                *spec.argv,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=str(spec.cwd),
                env=spec.env,
                start_new_session=True,
            )
            try:
                stdout_b, stderr_b = await asyncio.wait_for(
                    proc.communicate(spec.stdin_text.encode("utf-8")),
                    timeout=self.timeout_s,
                )
            except TimeoutError as exc:
                proc.kill()
                await proc.wait()
                raise RuntimeError(f"{self.adapter} CLI timed out after {self.timeout_s}s") from exc

        stdout = stdout_b.decode("utf-8", errors="replace").strip()
        stderr = stderr_b.decode("utf-8", errors="replace").strip()
        if proc.returncode != 0:
            raise RuntimeError(f"{self.adapter} CLI exited {proc.returncode}: {(stderr or stdout)[:300]}")

        text = stdout
        prompt_tokens = 0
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
                    prompt_tokens = int(u.get("input_tokens") or 0)
                    completion_tokens = int(u.get("output_tokens") or 0)
            except json.JSONDecodeError:
                pass

        completion: Any = text
        if output_format is not None and hasattr(output_format, "model_validate_json"):
            completion = output_format.model_validate_json(_extract_json_object(text))
        usage = ChatInvokeUsage(
            prompt_tokens=prompt_tokens,
            prompt_cached_tokens=0,
            prompt_cache_creation_tokens=0,
            prompt_image_tokens=0,
            completion_tokens=completion_tokens,
            total_tokens=prompt_tokens + completion_tokens,
        )
        return ChatInvokeCompletion(completion=completion, usage=usage)


def resolve_llm(spec: str | None) -> Any:
    """Resolve a DemoGeek-parity provider string into a ``browser-use`` chat model.

    Examples:
      - ``anthropic`` / ``haiku`` / ``claude-haiku-5-5`` / ``anthropic:claude-haiku-5-5``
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

    # Track 2: direct BYOK APIs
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
        return ChatAnthropic(model=model, api_key=key, temperature=0.0)

    if low == "openrouter" or low.startswith("openrouter:"):
        from browser_use.llm.openai.chat import ChatOpenAI

        key = os.environ.get("OPENROUTER_API_KEY")
        if not key:
            raise SystemExit("OPENROUTER_API_KEY is not set; materialize it into ~/.config/jevdual/OPENROUTER_API_KEY")
        model = raw.split(":", 1)[1].strip() if ":" in raw else DEFAULT_OPENROUTER_MODEL
        return ChatOpenAI(model=model or DEFAULT_OPENROUTER_MODEL, base_url=OPENROUTER_BASE_URL, api_key=key, temperature=0.0)

    if low == "openai" or low.startswith("openai:"):
        from browser_use.llm.openai.chat import ChatOpenAI

        key = os.environ.get("OPENAI_API_KEY")
        if not key:
            raise SystemExit("OPENAI_API_KEY is not set; materialize it into ~/.config/jevdual/OPENAI_API_KEY")
        model = raw.split(":", 1)[1].strip() if ":" in raw else DEFAULT_OPENAI_MODEL
        return ChatOpenAI(model=model or DEFAULT_OPENAI_MODEL, api_key=key, temperature=0.0)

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
        key = os.environ.get("CUSTOM_API_KEY") or os.environ.get("OPENAI_API_KEY") or "local-no-key"
        return ChatOpenAI(model=model, base_url=base_url, api_key=key, temperature=0.0)

    if low in ("meta", "muse", MUSE_CONTRIBUTOR, "muse-spark-1.3"):
        from browser_use.llm.openai.chat import ChatOpenAI

        key = os.environ.get("MODEL_API_KEY")
        if not key:
            raise SystemExit(
                "MODEL_API_KEY is not set; materialize META_MODEL_API_KEY into ~/.config/jevdual first"
            )
        model = MUSE_CONTRIBUTOR if low in ("meta", "muse", MUSE_CONTRIBUTOR) else "muse-spark-1.3"
        return ChatOpenAI(model=model, base_url=META_BASE_URL, api_key=key, temperature=0.0)

    if low == "browser-use":
        from browser_use import ChatBrowserUse  # type: ignore[attr-defined]

        return ChatBrowserUse()

    raise SystemExit(
        f"unknown --llm {spec!r}; supported: {', '.join((*CODING_AGENT_PROVIDERS, *API_PROVIDERS))}"
    )
