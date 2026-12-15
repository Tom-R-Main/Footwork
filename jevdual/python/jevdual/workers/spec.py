"""Schemas and fail-closed validation for recording-worker manifests, pools and jobs.

Nothing here executes. A guest manifest is written by the operator inside the guest and is the
only source of executables: a job names a declared tool and supplies values that must match the
tool's declared patterns. Shells and shell-like launchers are refused as tool executables, no
value may carry a network reference, and secret-shaped keys or values refuse the whole document.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

GUEST_SCHEMA = "footwork.worker.guest/1"
POOL_SCHEMA = "footwork.worker.pool/1"
JOB_SCHEMA = "footwork.worker.job/1"
RESULT_SCHEMA = "footwork.worker.result/1"
BUNDLE_SCHEMA = "footwork.worker.bundle/1"
IDENTITY_SCHEMA = "footwork.worker.identity/1"

ISOLATION_KINDS = ("vm", "stand_in")
STAND_IN_NOTE = ("a local process, directory or container stand-in does not establish independent "
                 "desktop or VM isolation")
VM_NOTE = ("isolation is declared by the operator who provisioned the guest; Footwork checks only "
           "that guests report distinct boot identities and does not verify the hypervisor boundary")

# Hard ceilings; a manifest may lower them, never raise them.
CEILING = {
    "max_steps": 64,
    "max_job_seconds": 3600,
    "max_step_seconds": 600,
    "max_wait_ms": 60_000,
    "max_files": 256,
    "max_file_bytes": 8 * 1024**3,
    "max_artifact_bytes": 16 * 1024**3,
    "custody_wait_s": 30,
}
DEFAULT_LIMITS = {
    "max_steps": 32,
    "max_job_seconds": 900,
    "max_step_seconds": 120,
    "max_wait_ms": 30_000,
    "max_files": 64,
    "max_file_bytes": 4 * 1024**3,
    "max_artifact_bytes": 8 * 1024**3,
    "custody_wait_s": 2,
}

_ID = re.compile(r"[a-z0-9][a-z0-9-]{2,63}\Z")
_JOB_ID = re.compile(r"[a-z0-9][a-z0-9-]{7,63}\Z")
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z")
_TOOL = re.compile(r"[a-z][a-z0-9-]{0,47}\Z")
_PARAM = re.compile(r"[a-z][a-z0-9_]{0,31}\Z")
_ENV_KEY = re.compile(r"[A-Z_][A-Z0-9_]{0,63}\Z")
_PLACEHOLDER = re.compile(r"\{([a-z][a-z0-9_]*)\}")
BUILTIN_PLACEHOLDERS = frozenset({"artifact_dir", "job_id", "output", "app"})

# Executables that interpret arbitrary text or reach other machines are never tools.
REFUSED_EXECUTABLES = frozenset({
    "sh", "bash", "zsh", "dash", "ksh", "mksh", "fish", "csh", "tcsh", "pwsh", "powershell",
    "cmd", "cmd.exe", "env", "xargs", "osascript", "sudo", "su", "doas", "ssh", "scp", "sftp",
    "rsync", "curl", "wget", "nc", "ncat", "socat", "telnet", "ftp",
})
_SECRET_KEY = re.compile(
    r"(?i)(passw|passphrase|secret|token|cookie|credential|api[-_]?key|private[-_]?key|bearer|authorization)")
_SECRET_VALUE = re.compile(r"(-----BEGIN [A-Z ]*PRIVATE KEY|(?i:\bbearer\s+[a-z0-9._~+/-]{8,}))")


class SpecError(ValueError):
    """A manifest, pool or job cannot be admitted; ``code`` names the refusal."""

    def __init__(self, code: str, detail: str):
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


def canonical(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def digest(obj: Any) -> str:
    return hashlib.sha256(canonical(obj)).hexdigest()


def safe_name(name: Any) -> bool:
    """A single path component that cannot escape, hide or be confused with control files."""
    return isinstance(name, str) and bool(_NAME.fullmatch(name)) and name not in {".", ".."}


def _walk(obj: Any, path: str = "$"):
    if isinstance(obj, dict):
        for key, value in obj.items():
            yield f"{path}.{key}", key, None
            yield from _walk(value, f"{path}.{key}")
    elif isinstance(obj, list):
        for index, value in enumerate(obj):
            yield from _walk(value, f"{path}[{index}]")
    elif isinstance(obj, str):
        yield path, None, obj


def refuse_secrets_and_network(obj: Any, *, allow_network: bool = False) -> None:
    for path, key, value in _walk(obj):
        if key is not None and _SECRET_KEY.search(key):
            raise SpecError("secret_field", f"{path} looks like a secret; workers carry no secrets")
        if value is None:
            continue
        if "\x00" in value:
            raise SpecError("invalid_value", f"{path} contains NUL")
        if _SECRET_VALUE.search(value) or re.search(r"://[^/\s:@]+:[^/\s@]*@", value):
            raise SpecError("secret_value", f"{path} looks like a credential; workers carry no secrets")
        if not allow_network and "://" in value:
            raise SpecError("network_reference", f"{path} names a network location; jobs are local only")


def _exact_keys(obj: Any, allowed: set[str], required: set[str], where: str) -> dict:
    if not isinstance(obj, dict):
        raise SpecError("invalid_shape", f"{where} must be an object")
    extra = set(obj) - allowed
    if extra:
        raise SpecError("unknown_field", f"{where} has unknown field(s) {sorted(extra)}")
    missing = required - set(obj)
    if missing:
        raise SpecError("missing_field", f"{where} lacks {sorted(missing)}")
    return obj


def _int(value: Any, lo: int, hi: int, where: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not lo <= value <= hi:
        raise SpecError("out_of_bounds", f"{where} must be an integer in [{lo}, {hi}]")
    return value


@dataclass(frozen=True)
class Tool:
    name: str
    argv: tuple[str, ...]
    params: dict[str, str]  # param name -> regex (fullmatch) or "@apps"
    timeout_s: int
    # "inherit": the operator authorizes this tool, a Footwork CLI stage, to acquire the job's
    # desktop and app custody under the worker's claim through a process-group-bound, step-long grant.
    custody: str = "none"


@dataclass(frozen=True)
class Recorder:
    argv: tuple[str, ...]
    output: str
    stop_signal: str
    settle_ms: int
    stop_timeout_s: int
    stop_exit_codes: tuple[int, ...] = (0,)


@dataclass(frozen=True)
class GuestManifest:
    guest_id: str
    isolation: str
    exchange: Path
    state: Path
    apps: tuple[str, ...]
    env: dict[str, str]
    limits: dict[str, int]
    tools: dict[str, Tool]
    recorder: Recorder | None
    digest: str
    raw: dict = field(repr=False)


def check_executable(path_text: str, where: str) -> None:
    path = Path(path_text)
    if not path.is_absolute():
        raise SpecError("executable_not_absolute", f"{where} must be an absolute path")
    if path.name.casefold() in REFUSED_EXECUTABLES:
        raise SpecError("executable_refused", f"{where} names {path.name!r}; shells, launchers and "
                        "network clients are never worker tools")
    try:
        info = path.stat()
    except OSError as exc:
        raise SpecError("executable_missing", f"{where} does not exist") from exc
    if not stat.S_ISREG(info.st_mode) or not os.access(path, os.X_OK):
        raise SpecError("executable_invalid", f"{where} is not an executable regular file")
    if info.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
        raise SpecError("executable_writable", f"{where} is group- or world-writable")
    if path.resolve().name.casefold() in REFUSED_EXECUTABLES:
        raise SpecError("executable_refused", f"{where} resolves to a refused executable")


def _argv(value: Any, where: str, names: set[str]) -> tuple[str, ...]:
    if not isinstance(value, list) or not value or not all(isinstance(a, str) and a for a in value):
        raise SpecError("invalid_argv", f"{where} must be a non-empty list of strings")
    if len(value) > 64:
        raise SpecError("invalid_argv", f"{where} has more than 64 arguments")
    if _PLACEHOLDER.search(value[0]):
        raise SpecError("invalid_argv", f"{where}[0] cannot be templated")
    check_executable(value[0], f"{where}[0]")
    for arg in value[1:]:
        for name in _PLACEHOLDER.findall(arg):
            if name not in names:
                raise SpecError("unknown_placeholder", f"{where} uses undeclared {{{name}}}")
    return tuple(value)


def load_manifest(path: Path, *, check_paths: bool = True) -> GuestManifest:
    try:
        raw = json.loads(Path(path).read_text())
    except (OSError, ValueError) as exc:
        raise SpecError("manifest_unreadable", str(exc)) from exc
    return parse_manifest(raw, check_paths=check_paths)


def parse_manifest(raw: Any, *, check_paths: bool = True) -> GuestManifest:
    _exact_keys(raw, {"schema", "guest_id", "isolation", "exchange", "state", "apps", "env", "limits",
                      "tools", "recorder", "notes"},
                {"schema", "guest_id", "isolation", "exchange", "state", "tools"}, "manifest")
    if raw["schema"] != GUEST_SCHEMA:
        raise SpecError("schema_mismatch", f"manifest schema must be {GUEST_SCHEMA}")
    refuse_secrets_and_network(raw)
    if not isinstance(raw["guest_id"], str) or not _ID.fullmatch(raw["guest_id"]):
        raise SpecError("invalid_guest_id", "guest_id must match [a-z0-9][a-z0-9-]{2,63}")
    if raw["isolation"] not in ISOLATION_KINDS:
        raise SpecError("invalid_isolation", f"isolation must be one of {ISOLATION_KINDS}")
    exchange, state = Path(raw["exchange"]), Path(raw["state"])
    if not exchange.is_absolute() or not state.is_absolute():
        raise SpecError("invalid_path", "exchange and state must be absolute paths")
    for a, b in ((exchange, state), (state, exchange)):
        if a == b or a in b.parents:
            raise SpecError("invalid_path", "exchange and state must not contain each other")
    apps = raw.get("apps", [])
    if not isinstance(apps, list) or not all(isinstance(a, str) and a.strip() and len(a) <= 128 for a in apps):
        raise SpecError("invalid_apps", "apps must be a list of application names")
    env = raw.get("env", {})
    if not isinstance(env, dict) or not all(
            isinstance(k, str) and _ENV_KEY.fullmatch(k) and isinstance(v, str) for k, v in env.items()):
        raise SpecError("invalid_env", "env must map UPPER_CASE names to literal strings")
    if "FOOTWORK_CUSTODY_GRANT" in env:
        raise SpecError("reserved_env", "env cannot set FOOTWORK_CUSTODY_GRANT; the agent issues it per step")
    limits = dict(DEFAULT_LIMITS)
    raw_limits = raw.get("limits", {})
    if not isinstance(raw_limits, dict):
        raise SpecError("invalid_shape", "limits must be an object")
    for key, value in raw_limits.items():
        if key not in CEILING:
            raise SpecError("unknown_field", f"limits.{key} is not a known limit")
        limits[key] = _int(value, 0 if key == "custody_wait_s" else 1, CEILING[key], f"limits.{key}")
    tools: dict[str, Tool] = {}
    if not isinstance(raw["tools"], dict):
        raise SpecError("invalid_shape", "tools must be an object")
    for name, spec in raw["tools"].items():
        where = f"tools.{name}"
        if not _TOOL.fullmatch(name):
            raise SpecError("invalid_tool_name", f"{where}: tool names match [a-z][a-z0-9-]*")
        _exact_keys(spec, {"argv", "params", "timeout_s", "custody", "notes"}, {"argv"}, where)
        custody = spec.get("custody", "none")
        if custody not in {"none", "inherit"}:
            raise SpecError("invalid_custody", f"{where}.custody must be 'none' or 'inherit'")
        params = spec.get("params", {})
        if not isinstance(params, dict):
            raise SpecError("invalid_shape", f"{where}.params must be an object")
        for pname, pattern in params.items():
            if not _PARAM.fullmatch(pname) or pname in BUILTIN_PLACEHOLDERS - {"app"}:
                raise SpecError("invalid_param", f"{where}.params.{pname} is not a usable name")
            if pattern != "@apps":
                if not isinstance(pattern, str):
                    raise SpecError("invalid_param", f"{where}.params.{pname} must be a regex or '@apps'")
                try:
                    re.compile(pattern)
                except re.error as exc:
                    raise SpecError("invalid_param", f"{where}.params.{pname}: {exc}") from exc
        names = set(params) | (BUILTIN_PLACEHOLDERS - {"output"})
        argv = _argv(spec["argv"], f"{where}.argv", names) if check_paths else tuple(spec["argv"])
        timeout = _int(spec.get("timeout_s", limits["max_step_seconds"]), 1, limits["max_step_seconds"],
                       f"{where}.timeout_s")
        tools[name] = Tool(name, argv, dict(params), timeout, custody)
    recorder = None
    if raw.get("recorder") is not None:
        rec = _exact_keys(raw["recorder"], {"argv", "output", "stop_signal", "settle_ms", "stop_timeout_s",
                                            "stop_exit_codes", "notes"}, {"argv", "output"}, "recorder")
        if not safe_name(rec["output"]):
            raise SpecError("invalid_name", "recorder.output must be a plain file name")
        if rec.get("stop_signal", "SIGINT") not in {"SIGINT", "SIGTERM"}:
            raise SpecError("invalid_signal", "recorder.stop_signal must be SIGINT or SIGTERM")
        codes = rec.get("stop_exit_codes", [0])
        if (not isinstance(codes, list) or not 1 <= len(codes) <= 8
                or any(type(n) is not int or not 0 <= n <= 255 for n in codes)
                or len(set(codes)) != len(codes)):
            raise SpecError("invalid_stop_codes", "recorder.stop_exit_codes requires 1 to 8 distinct exit codes")
        names = BUILTIN_PLACEHOLDERS
        argv = _argv(rec["argv"], "recorder.argv", set(names)) if check_paths else tuple(rec["argv"])
        recorder = Recorder(argv, rec["output"], rec.get("stop_signal", "SIGINT"),
                            _int(rec.get("settle_ms", 500), 0, 10_000, "recorder.settle_ms"),
                            _int(rec.get("stop_timeout_s", 10), 1, 120, "recorder.stop_timeout_s"), tuple(codes))
    return GuestManifest(raw["guest_id"], raw["isolation"], exchange, state, tuple(apps), dict(env), limits,
                         tools, recorder, digest(raw), raw)


def parse_job(raw: Any, manifest: GuestManifest | None = None) -> dict:
    """Validate a prepared job; with a manifest, also against that guest's allowlists and limits."""
    _exact_keys(raw, {"schema", "job_id", "guest", "label", "app", "record", "steps", "max_seconds"},
                {"schema", "job_id", "steps"}, "job")
    if raw["schema"] != JOB_SCHEMA:
        raise SpecError("schema_mismatch", f"job schema must be {JOB_SCHEMA}")
    refuse_secrets_and_network(raw)
    if not isinstance(raw["job_id"], str) or not _JOB_ID.fullmatch(raw["job_id"]):
        raise SpecError("invalid_job_id", "job_id must match [a-z0-9][a-z0-9-]{7,63}")
    if raw.get("guest") is not None and (not isinstance(raw["guest"], str) or not _ID.fullmatch(raw["guest"])):
        raise SpecError("invalid_guest_id", "job.guest must be a guest id")
    if "label" in raw and (not isinstance(raw["label"], str) or len(raw["label"]) > 200):
        raise SpecError("invalid_value", "label must be a string of at most 200 characters")
    app = raw.get("app")
    if app is not None and (not isinstance(app, str) or not app.strip() or len(app) > 128):
        raise SpecError("invalid_value", "app must be an application name")
    if not isinstance(raw.get("record", False), bool):
        raise SpecError("invalid_value", "record must be a boolean")
    limits = manifest.limits if manifest else CEILING
    steps = raw["steps"]
    if not isinstance(steps, list) or not steps:
        raise SpecError("invalid_steps", "steps must be a non-empty list")
    if len(steps) > limits["max_steps"]:
        raise SpecError("too_many_steps", f"at most {limits['max_steps']} steps")
    _int(raw.get("max_seconds", limits["max_job_seconds"]), 1, limits["max_job_seconds"], "max_seconds")
    for index, step in enumerate(steps):
        where = f"steps[{index}]"
        if isinstance(step, dict) and "wait_ms" in step:
            _exact_keys(step, {"wait_ms"}, {"wait_ms"}, where)
            _int(step["wait_ms"], 0, limits["max_wait_ms"], f"{where}.wait_ms")
            continue
        _exact_keys(step, {"tool", "params"}, {"tool"}, where)
        if not isinstance(step["tool"], str) or not _TOOL.fullmatch(step["tool"]):
            raise SpecError("invalid_tool_name", f"{where}.tool")
        params = step.get("params", {})
        if not isinstance(params, dict) or not all(
                isinstance(k, str) and isinstance(v, str) and len(v) <= 512 for k, v in params.items()):
            raise SpecError("invalid_params", f"{where}.params must map names to strings of at most 512 characters")
        if manifest is not None:
            tool = manifest.tools.get(step["tool"])
            if tool is None:
                raise SpecError("tool_not_allowlisted", f"{where}: {step['tool']!r} is not declared by this guest")
            if set(params) != set(tool.params):
                raise SpecError("params_mismatch", f"{where}: params must be exactly {sorted(tool.params)}")
            for name, value in params.items():
                pattern = tool.params[name]
                if "\n" in value or "\r" in value:
                    raise SpecError("param_rejected", f"{where}.params.{name} contains a line break")
                if pattern == "@apps":
                    if value not in manifest.apps:
                        raise SpecError("app_not_allowlisted", f"{where}.params.{name}")
                elif not re.fullmatch(pattern, value):
                    raise SpecError("param_rejected", f"{where}.params.{name} does not match its declared pattern")
    if manifest is not None:
        if raw.get("guest") not in (None, manifest.guest_id):
            raise SpecError("wrong_guest", "job is addressed to another guest")
        if app is not None and app not in manifest.apps:
            raise SpecError("app_not_allowlisted", f"{app!r} is not in this guest's apps")
        if raw.get("record") and manifest.recorder is None:
            raise SpecError("no_recorder", "job asks for a recording; this guest declares no recorder")
    return raw


def job_digest(job: dict) -> str:
    return digest(job)


def parse_pool(raw: Any) -> dict:
    _exact_keys(raw, {"schema", "guests", "notes"}, {"schema", "guests"}, "pool")
    if raw["schema"] != POOL_SCHEMA:
        raise SpecError("schema_mismatch", f"pool schema must be {POOL_SCHEMA}")
    refuse_secrets_and_network(raw)
    guests = raw["guests"]
    if not isinstance(guests, list) or not guests:
        raise SpecError("invalid_pool", "guests must be a non-empty list")
    seen_ids, seen_paths = set(), set()
    for index, guest in enumerate(guests):
        where = f"guests[{index}]"
        _exact_keys(guest, {"guest_id", "kind", "exchange", "notes"}, {"guest_id", "kind", "exchange"}, where)
        if not isinstance(guest["guest_id"], str) or not _ID.fullmatch(guest["guest_id"]):
            raise SpecError("invalid_guest_id", f"{where}.guest_id")
        if guest["kind"] not in ISOLATION_KINDS:
            raise SpecError("invalid_isolation", f"{where}.kind must be one of {ISOLATION_KINDS}")
        path = Path(guest["exchange"])
        if not path.is_absolute():
            raise SpecError("invalid_path", f"{where}.exchange must be absolute")
        if guest["guest_id"] in seen_ids:
            raise SpecError("duplicate_guest", f"{where}: guest_id repeated")
        resolved = str(path.resolve())
        if resolved in seen_paths:
            raise SpecError("shared_exchange", f"{where}: two guests cannot share an exchange directory")
        seen_ids.add(guest["guest_id"])
        seen_paths.add(resolved)
    return raw
