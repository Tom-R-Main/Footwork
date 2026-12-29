"""Installed agent command router; execution success never implies a verified effect."""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import re
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

LEGACY = (
    "mobile",
    "wayland-writer",
    "linux-dev-qualify",
    "private-browser",
    "recipe",
    "worker",
    "inspect-surface",
    "preflight",
    "take",
    "control",
    "park",
    "point",
    "keep-out",
    "run",
    "menu",
    "apps",
    "windows",
    "start",
    "look",
    "inspect-target",
    "visual-check",
    "do",
    "s1",
    "done",
    "read",
    "check-file",
    "check-artifact",
    "grant",
    "snapshot-file",
    "status",
    "stop",
    "drag-points",
    "glide",
    "llm",
)
DESKTOP_COMMANDS = tuple(item for item in LEGACY if item != "mobile")
SESSION = {
    "take",
    "preflight",
    "look",
    "inspect-target",
    "visual-check",
    "do",
    "s1",
    "done",
    "read",
    "grant",
    "snapshot-file",
    "check-file",
    "status",
    "stop",
}


class RoutingError(ValueError):
    def __init__(self, message: str, *, code: str = "routing_refused", hint: str | None = None) -> None:
        self.code = code
        self.hint = hint
        super().__init__(message)


def _detail_parser(prog: str) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog=prog, add_help=False)
    parser.add_argument(
        "--detail",
        choices=("brief", "full"),
        default="brief",
        help="output detail level: brief (default, compact) or full",
    )
    return parser


def _arguments(parser: argparse.ArgumentParser) -> list[dict[str, Any]]:
    options: list[dict[str, Any]] = []
    for a in parser._actions:
        if isinstance(a, argparse._SubParsersAction):
            continue
        if isinstance(a, argparse._HelpAction) or a.option_strings in (["-h", "--help"], ["-h"], ["--help"]):
            continue
        row: dict[str, Any] = {
            "name": a.dest,
            "flags": a.option_strings,
            "required": a.required,
        }
        if a.nargs is not None:
            row["nargs"] = a.nargs
        if a.choices is not None:
            row["choices"] = list(a.choices)
        if a.help is not None:
            row["help"] = a.help
        if isinstance(a.default, (str, int, float, bool)):
            row["default"] = a.default
        options.append(row)
    return options


def catalog() -> dict:
    from .browser_cli import discovery
    from .install_profile import installation
    from .lightpanda_cli import discovery as lightpanda_discovery
    from .tool_catalog import catalog as auxiliary

    desktop_route = {
        "darwin": "native macOS accessibility",
        "linux": "native Linux X11/AT-SPI; live target binding required",
    }.get(sys.platform, "native desktop unsupported on this platform")
    capability_scope = {
        "darwin": "one configured browser-to-TextEdit job",
        "linux": "one configured browser-to-Mousepad job on X11/AT-SPI; Wayland and shared foreground unqualified",
    }.get(sys.platform, "native capability unsupported on this platform")
    return {
        "schema_version": "1",
        "entrypoint": "footwork",
        "installation": installation(),
        "global_options": {
            "--json": "Prefix before the command; preserves exit status and does not certify effects"
        },
        "commands": list(LEGACY),
        "agent_commands": ["tools", "catalog", "schema", "doctor", "invoke", "capability", "mcp", "tool"],
        "surfaces": {
            "browser": {
                "commands": ["start", *sorted(SESSION), "cdp", "lightpanda"],
                "route": "legacy Chrome/CUA; owned Chromium CDP; read-only Lightpanda DOM",
                "cdp": discovery(),
                "lightpanda": lightpanda_discovery(),
            },
            "desktop": {"commands": list(DESKTOP_COMMANDS), "route": desktop_route},
            "mobile": {
                "commands": ["capabilities", "start", "look", "do", "status", "cancel", "export"],
                "route": "App-scoped Android Emulator and iOS Simulator scratch sessions",
            },
        },
        "capability": {
            "commands": ["doctor", "config", "server", "report"],
            "scope": capability_scope,
        },
        "tools": auxiliary(),
        "effect_semantics": "Read action receipts and resource-bound readback; exit 0 alone is not completion proof",
    }


def brief_catalog(full: dict) -> dict:
    """Compact default view of ``catalog()`` preserving route capabilities, caveats, and prerequisites."""
    inst = full.get("installation") or {}
    cdp = full["surfaces"]["browser"]["cdp"]
    lp = full["surfaces"]["browser"]["lightpanda"]
    brief_tools = []
    for fam in full.get("tools", []):
        entry: dict[str, Any] = {
            "name": fam["name"],
            "status": fam["status"],
            "commands": fam.get("commands", []),
        }
        if fam.get("missing"):
            entry["missing"] = fam["missing"]
        cmd_prereqs = fam.get("command_prerequisites") or {}
        if isinstance(cmd_prereqs, dict) and cmd_prereqs:
            # Group shared per-command prerequisites compactly (e.g. matching source checkout)
            grouped: dict[tuple[str, ...], list[str]] = {}
            for cmd_name, reqs in cmd_prereqs.items():
                key = tuple(reqs) if isinstance(reqs, list) else (str(reqs),)
                grouped.setdefault(key, []).append(cmd_name)
            entry["command_prerequisites_summary"] = [
                {"requires": list(req_key), "commands": sorted(cmd_names)}
                for req_key, cmd_names in grouped.items()
            ]
        brief_tools.append(entry)
    return {
        "schema_version": full["schema_version"],
        "entrypoint": full["entrypoint"],
        "detail": "brief",
        "full_detail": "footwork tools --detail full",
        "installation": {k: inst[k] for k in ("profile", "observed_extras") if k in inst},
        "global_options": full["global_options"],
        "commands": full["commands"],
        "agent_commands": full["agent_commands"],
        "surfaces": {
            "browser": {
                "commands": full["surfaces"]["browser"]["commands"],
                "route": full["surfaces"]["browser"]["route"],
                "cdp": {
                    k: cdp[k]
                    for k in (
                        "profile",
                        "entrypoint",
                        "commands",
                        "requirements",
                        "desktop_required",
                        "cua_required",
                        "typing",
                        "activation",
                        "completion",
                    )
                    if k in cdp
                },
                "lightpanda": {
                    k: lp[k]
                    for k in (
                        "profile",
                        "entrypoint",
                        "commands",
                        "desktop_required",
                        "cua_required",
                        "model_required",
                        "typing",
                        "input",
                        "network",
                    )
                    if k in lp
                },
            },
            "desktop": full["surfaces"]["desktop"],
            "mobile": full["surfaces"]["mobile"],
        },
        "capability": full["capability"],
        "tools": brief_tools,
        "effect_semantics": full["effect_semantics"],
    }


def _doctor_brief(full: dict) -> dict:
    """Compact default view of ``doctor``; preserves blockers, warnings, caveats, scope/journal, and incompatible deps."""
    deps_brief = {}
    for name, meta in (full.get("dependencies") or {}).items():
        if isinstance(meta, dict):
            row: dict[str, Any] = {"version": meta.get("version"), "compatible": meta.get("compatible")}
            if not meta.get("compatible") and "requirement" in meta:
                row["requirement"] = meta["requirement"]
            deps_brief[name] = row
        else:
            deps_brief[name] = meta
    rt = full.get("runtime") or {}
    inst = full.get("installation") or {}
    hp = full.get("host_prerequisites") or {}
    families_brief = []
    for fam in full.get("tool_families") or []:
        entry: dict[str, Any] = {"name": fam["name"], "status": fam["status"]}
        if fam.get("missing"):
            entry["missing"] = fam["missing"]
        families_brief.append(entry)
    profiles = full.get("browser_profiles") or {}
    cdp = profiles.get("cdp") or {}
    lp = profiles.get("lightpanda") or {}
    cdp_presence = {
        k: v for k, v in (cdp.get("prerequisite_presence") or {}).items() if isinstance(v, bool)
    }
    lp_presence = {
        k: v for k, v in (lp.get("prerequisite_presence") or {}).items() if isinstance(v, bool)
    }
    out: dict[str, Any] = {
        "platform": full.get("platform"),
        "supported": full.get("supported"),
        "detail": "brief",
        "full_detail": "footwork doctor --detail full",
        "prerequisite_status": full.get("prerequisite_status"),
        "dependency_status": full.get("dependency_status"),
        "blockers": full.get("blockers", []),
        "warnings": full.get("warnings", []),
        "runtime": {k: rt[k] for k in ("python_version", "python_compatible", "architecture") if k in rt},
        "installation": {k: inst[k] for k in ("profile", "observed_extras") if k in inst},
        "dependencies": deps_brief,
        "acceleration": full.get("acceleration"),
        "host_prerequisites": {
            k: hp[k]
            for k in (
                "platform",
                "architecture",
                "executables_present",
                "session_indicators_present",
                "prerequisite_candidates",
                "runtime_qualification",
            )
            if k in hp
        },
        "tool_families": families_brief,
        "browser_profiles": {
            "cdp": {
                **{
                    k: cdp[k]
                    for k in (
                        "profile",
                        "commands",
                        "typing",
                        "activation",
                        "completion",
                        "desktop_required",
                        "cua_required",
                        "runtime_qualification",
                    )
                    if k in cdp
                },
                "prerequisite_presence": cdp_presence,
            },
            "lightpanda": {
                **{
                    k: lp[k]
                    for k in (
                        "profile",
                        "commands",
                        "typing",
                        "desktop_required",
                        "cua_required",
                        "model_required",
                        "runtime_qualification",
                    )
                    if k in lp
                },
                "prerequisite_presence": lp_presence,
            },
            "legacy": profiles.get("legacy"),
        },
        "effect_verification": full.get("effect_verification", "not_asserted"),
    }
    for key in ("permissions", "qualification", "profile_note", "limitation", "error", "message", "x11_display"):
        if key in full and full[key] is not None:
            out[key] = full[key]
    for key in ("scope", "journal"):
        if key in full and full[key] not in (None, "not_checked"):
            out[key] = full[key]
    return out


def _emit(value: dict) -> None:
    print(json.dumps(value, ensure_ascii=False))


def _identity() -> dict:
    from . import __version__
    from ._build_info import SOURCE_COMMIT

    return {"version": __version__, "source_commit": SOURCE_COMMIT}


def _help() -> None:
    print(
        "usage: footwork [--json] COMMAND ...\n\n"
        "Agent discovery: version, tools [--detail brief|full] (or catalog), schema [COMMAND ...], doctor [--detail brief|full]\n"
        "JSON input: invoke --input FILE (or - for stdin), request {command,args}\n"
        "Browser: browser start TASK --url URL --session DIR; browser look/do/read/done/status ...\n"
        "Owned headless browser: browser cdp {start,look,click,status,recover,stop,guide}; typing disabled\n"
        "Read-only Lightpanda: browser lightpanda {read,guide,artifact}; no input mutation\n"
        "Desktop: desktop start TASK --app APP --session DIR; desktop look/do/read/done/status ...\n"
        "Use mobile capabilities for Android Emulator and iOS Simulator scratch sessions.\n"
        "Scoped MCP: capability {config,server,report,doctor}; mcp --scope FILE --journal FILE\n"
        "Auxiliary tools: tool FAMILY COMMAND ... (or FAMILY COMMAND ...)\n"
        "Use footwork tools to discover families and prerequisites; schema COMMAND for arguments.\n"
        "Prefix --json for structured output (look and apps return structured data); command completion is not effect verification.\n\n"
        "Legacy commands: " + ", ".join(LEGACY)
    )


def _surface_help(surface: str) -> str:
    from .session import DO_OPERATIONS

    commands = list(DESKTOP_COMMANDS) if surface == "desktop" else ["start", *sorted(SESSION), "cdp", "lightpanda"]
    ops = (
        DO_OPERATIONS
        if surface == "desktop"
        else {k: v for k, v in DO_OPERATIONS.items() if k not in ("move", "menu")}
    )
    ops_lines = [f"  {spec['words']}" for spec in ops.values()]
    return (
        f"usage: footwork {surface} COMMAND ...\n"
        f"Commands: {', '.join(commands)}\n"
        f"do operations (`footwork {surface} do OPERATION ...`, see `footwork schema {surface} do`):\n"
        + "\n".join(ops_lines)
        + f"\nUse footwork schema {surface} COMMAND for arguments."
    )


def _is_take_verify(args: list[str]) -> bool:
    """Return True when ``args`` targets offline ``take verify`` (which requires no session)."""
    if not args or args[0] != "take":
        return False
    value_flags = {"--session", "--text", "--media", "--frames", "--capture", "--output", "--export-dir", "--backend"}
    idx = 1
    while idx < len(args):
        tok = args[idx]
        if tok == "--":
            return idx + 1 < len(args) and args[idx + 1] == "verify"
        if tok in value_flags:
            idx += 2
            continue
        if tok.startswith("-"):
            idx += 1
            continue
        return tok == "verify"
    return False


def _surface_args(surface: str, args: list[str]) -> list[str]:
    if not args or args == ["--help"] or args == ["-h"]:
        print(_surface_help(surface))
        return []
    command = args[0]
    permitted = set(DESKTOP_COMMANDS) if surface == "desktop" else SESSION | {"start"}
    if command not in permitted:
        raise RoutingError(
            f"{command!r} is not supported by the {surface} route",
            code="surface_command_unsupported",
            hint=f"footwork schema {surface}",
        )
    if command == "start":
        if surface == "browser":
            if "--app" in args or any(a.startswith("--app=") for a in args):
                raise RoutingError(
                    "browser start uses its dedicated Chrome; --app is a desktop option",
                    code="browser_app_option",
                    hint="footwork schema browser start",
                )
            return [args[0], "--browser", *args[1:]]
        if "--browser" in args:
            raise RoutingError(
                "desktop start cannot select the browser route",
                code="surface_command_unsupported",
                hint="footwork schema browser start",
            )
        if (
            "--app" not in args
            and not any(a.startswith("--app=") for a in args)
            and "--pid" not in args
            and not any(a.startswith("--pid=") for a in args)
            and not any(a in ("--help", "-h") for a in args)
        ):
            raise RoutingError(
                "desktop start requires --app (or --pid) to select the intended app",
                code="desktop_app_required",
                hint="footwork apps",
            )
    if command in SESSION and not _is_take_verify(args) and not any(a in ("--help", "-h") for a in args):
        from .session import SessionState, session_dir

        session = None
        for index, token in enumerate(args):
            if token == "--session" and index + 1 < len(args):
                session = args[index + 1]
            elif token.startswith("--session="):
                session = token.split("=", 1)[1]
        path = session_dir(session)
        if (path / "session.json").exists():
            mode = SessionState.load(path).mode
            if mode != ("browser" if surface == "browser" else "native"):
                raise RoutingError(
                    f"The selected session belongs to a different surface than {surface}",
                    code="surface_session_mismatch",
                    hint="start a fresh session directory for this surface",
                )
    return args


def _invoke_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="footwork invoke", description="Run one bounded JSON request through the normal command router"
    )
    parser.add_argument(
        "--input", default="-", help="JSON file or - for stdin; object with command:string and args:string[]"
    )
    return parser


def _invocation(args: list[str]) -> list[str]:
    parsed = _invoke_parser().parse_args(args)
    if parsed.input == "-":
        raw = getattr(sys.stdin, "buffer", sys.stdin).read(65537)
        raw = raw.encode("utf-8") if isinstance(raw, str) else raw
    else:
        with Path(parsed.input).open("rb") as stream:
            raw = stream.read(65537)
    if len(raw) > 65536:
        raise RoutingError(
            "Invocation exceeds 65536 bytes",
            code="invoke_input_too_large",
            hint="send a JSON object under 65536 bytes",
        )
    try:
        request = json.loads(raw)
    except (ValueError, RecursionError):
        raise RoutingError(
            "Invocation must be a JSON object with command and args",
            code="invoke_json_invalid",
            hint='provide JSON {"command": "tools", "args": []}',
        ) from None
    if not isinstance(request, dict) or set(request) != {"command", "args"}:
        raise RoutingError(
            "Invocation requires a non-recursive command and at most 256 string arguments",
            code="invoke_shape_invalid",
            hint='provide JSON {"command": "<name>", "args": ["..."]}',
        )
    cmd = request["command"]
    cmd_args = request["args"]
    if not isinstance(cmd, str) or not cmd or cmd.startswith("-"):
        raise RoutingError(
            "Invocation requires a non-recursive command and at most 256 string arguments",
            code="invoke_command_invalid",
            hint="set command to a command name from `footwork tools`",
        )
    if cmd == "invoke":
        raise RoutingError(
            "Invocation requires a non-recursive command and at most 256 string arguments",
            code="invoke_recursive",
            hint="invoke a target command directly instead of nesting invoke",
        )
    if (
        not isinstance(cmd_args, list)
        or len(cmd_args) > 256
        or not all(isinstance(arg, str) and "\0" not in arg for arg in cmd_args)
    ):
        raise RoutingError(
            "Invocation requires a non-recursive command and at most 256 string arguments",
            code="invoke_shape_invalid",
            hint="set args to a list of at most 256 strings without NUL bytes",
        )
    return [cmd, *cmd_args]


ACTION_RESULT_FLAG = "--action-result"
ACTION_OPS = (
    "click",
    "type",
    "append",
    "enter",
    "scroll",
    "hover",
    "drag",
    "key",
    "hotkey",
    "menu",
    "navigate",
)
_ACTION_OP_SET = frozenset(ACTION_OPS)
ACTION_RESULT = {
    "schema": "footwork.action/1",
    "prefix": ["--json", ACTION_RESULT_FLAG],
    "ops": list(ACTION_OPS),
    "commands": [*[f"do {op}" for op in ACTION_OPS], "status"],
}
STOP_CAPABILITY = {
    "schema": "footwork.stop/1",
    "command": "stop",
    "cooperative_pre_dispatch": True,
    "cancellable_gestures": ["move", "drag"],
}
_ACTION_PHASES = ("resolved", "refused", "pending", "replayed")
_ACTION_EFFECTS = {
    "resolved": ("confirmed", "partial", "unverifiable", "suspected_noop"),
    "refused": ("refused",),
}
_ACTION_STRINGS = (
    "code", "delivery", "session_ref", "operation_id", "action_id", "take_id", "snapshot_id", "readback_snapshot_id",
)


def _action_result_command(args: list[str]) -> None:
    """Admit ``--action-result`` only for a bare qualified ``do <op>`` or ``status``, judged by the parsed command."""
    from .cli import build_parser

    refused = RoutingError(
        "--action-result supports only qualified `do <op>` commands and `status`",
        code="action_result_unsupported",
        hint="footwork --json schema do",
    )
    if not args or args[0] not in ("do", "status") or any(a in ("-h", "--help") for a in args):
        raise refused
    forwarded, _ = _extract_cli_extensions(args)
    parsed = build_parser().parse_args(forwarded)
    if parsed.cmd != args[0]:
        raise refused
    if parsed.cmd == "do":
        words = list(getattr(parsed, "words", None) or [])
        if not words or words[0] not in _ACTION_OP_SET:
            raise refused


def _action_projection(raw: Any) -> dict[str, Any] | None:
    """Re-check the owner's projection; anything outside the allowlist is dropped, never repaired."""
    if not isinstance(raw, dict) or raw.get("schema") != ACTION_RESULT["schema"]:
        return None
    op = raw.get("op")
    if not isinstance(op, str) or op not in _ACTION_OP_SET:
        return None
    phase, dispatched = raw.get("phase"), raw.get("dispatched")
    if phase not in _ACTION_PHASES or not (dispatched is True or dispatched is False or dispatched is None):
        return None
    if phase == "refused" and dispatched is not False:
        return None
    out: dict[str, Any] = {"schema": raw["schema"], "op": op, "phase": phase, "dispatched": dispatched}
    effect = raw.get("effect")
    if phase == "resolved" and (dispatched is False or (effect == "confirmed" and dispatched is not True)):
        return None
    if phase in _ACTION_EFFECTS:
        if effect not in _ACTION_EFFECTS[phase]:
            return None
        out["effect"] = effect
    elif effect is not None:
        return None
    for key in _ACTION_STRINGS:
        value = raw.get(key)
        if not isinstance(value, str) or not value.strip():
            continue
        if key == "delivery":
            if value == "delivered" and dispatched is False:
                return None
            if value != "delivered" or dispatched is not True:
                continue
        out[key] = value
    if phase == "replayed" and "operation_id" not in out:
        return None
    return out


def _schema(args: list[str]) -> dict:
    if not args:
        return {
            "action_result": ACTION_RESULT,
            "stop": STOP_CAPABILITY,
            "catalog": brief_catalog(catalog()),
            "envelope": {
                "schema_version": "1",
                "exit_code": "integer",
                "command_completed": "exit_code == 0",
                "effect_verification": "not_asserted",
                "output": "captured non-JSON stdout; empty when decoded into data",
                "diagnostics": "captured stderr",
                "data": "decoded JSON output when available",
                "error": "null on success or {code, message, hint?} on any non-zero exit",
            },
        }
    cdp_schema = len(args) >= 2 and args[:2] == ["browser", "cdp"]
    lightpanda_schema = len(args) >= 2 and args[:2] == ["browser", "lightpanda"]
    if cdp_schema or lightpanda_schema:
        args = args[1:]
    if args[0] in ("browser", "desktop"):
        if len(args) == 1:
            return catalog()["surfaces"][args[0]]
        args = args[1:]
    if args[0] in ("catalog", "tools"):
        return {
            "command": args,
            "arguments": _arguments(_detail_parser(f"footwork {args[0]}")),
            "output": "capability catalog",
        }
    if args == ["tool"]:
        return {"command": args, "families": catalog()["tools"]}
    if args == ["schema"]:
        return {"command": args, "arguments": [{"name": "command", "nargs": "*", "required": False}]}
    from .tool_catalog import catalog as auxiliary

    family_args = args[1:] if args and args[0] == "tool" else args
    family = next((f for f in auxiliary() if f["name"] == family_args[0]), None) if family_args else None
    if family:
        if len(family_args) > 1:
            from .tool_catalog import command_schema

            result = command_schema(family_args[0], family_args[1])
            return {"command": family_args, "invocation": ["footwork", *family_args], **result}
        return family
    is_doctor = False
    if cdp_schema:
        from .browser_cli import build_parser

        selected = args[1:]
    elif lightpanda_schema:
        from .lightpanda_cli import build_parser

        selected = args[1:]
    elif args and args[0] in ("doctor", "capability", "mcp"):
        from .capability.cli import build_parser

        is_doctor = args[0] == "doctor" and len(args) == 1
        selected = (
            args[1:] if args[0] == "capability" else ["server" if args[0] == "mcp" else "doctor", *args[1:]]
        )
    else:
        from .cli import build_parser

        selected = args
    parser = _invoke_parser() if selected and selected[0] == "invoke" else build_parser()
    if selected and selected[0] == "invoke":
        selected = selected[1:]
    for token in selected:
        actions = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)]
        if not actions or token not in actions[0].choices:
            raise RoutingError(
                "Unknown command; use footwork tools",
                code="unknown_command",
                hint="footwork tools",
            )
        parser = actions[0].choices[token]
    options = _arguments(parser)
    if is_doctor:
        options = [*_arguments(_detail_parser("footwork doctor")), *options]
    children = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)]
    result: dict[str, Any] = {
        "command": ["browser", *args] if cdp_schema or lightpanda_schema else args,
        "arguments": options,
        "subcommands": sorted(children[0].choices) if children else [],
    }
    if not cdp_schema and not lightpanda_schema and selected == ["start"]:
        from . import performance

        result["performance_profiles"] = performance.describe()
        result["capture_fps"] = {
            "type": "number", "minimum": performance.MIN_CAPTURE_FPS, "maximum": performance.MAX_CAPTURE_FPS,
            "minimum_frames": performance.MINIMUM_DWELL_FRAMES,
            "requires": {"mode": "exclusive_desktop", "pointer_motion": "filmed",
                         "performance_profile": list(performance.PROFILE_NAMES[1:])},
        }
    if not cdp_schema and not lightpanda_schema and selected in (["do"], ["grant"]):
        from .session import DO_OPERATIONS

        result["grammar"] = "OPERATION [ARGS...]"
        if selected[-1] == "grant":
            grant_ops = {}
            for op_name, spec in DO_OPERATIONS.items():
                entry = dict(spec)
                if op_name in ("type", "append"):
                    entry["notes"] = "supports @NAME --from DIR; {NAME} secret placeholders are not accepted in grant"
                grant_ops[op_name] = entry
            result["operations"] = grant_ops
        else:
            result["operations"] = DO_OPERATIONS
            result["action_result"] = ACTION_RESULT
            result["stop"] = STOP_CAPABILITY
    return result


def _parse_tools_detail(rest: list[str]) -> str:
    if not rest:
        return "brief"
    if len(rest) == 1 and rest[0].startswith("--detail="):
        detail = rest[0].split("=", 1)[1]
    elif len(rest) == 2 and rest[0] == "--detail":
        detail = rest[1]
    else:
        raise RoutingError(
            "tools accepts only --detail brief|full; use schema FAMILY for details",
            code="tools_detail_invalid",
            hint="footwork tools --detail full",
        )
    if detail not in ("brief", "full"):
        raise RoutingError(
            "tools --detail must be brief or full",
            code="tools_detail_invalid",
            hint="footwork tools --detail full",
        )
    return detail


def _doctor(args: list[str], result_hook: dict[str, Any] | None = None) -> int:
    from ._native import acceleration_status
    from .capability.cli import main as capability
    from .host_probe import probe
    from .tool_catalog import catalog as auxiliary

    # Strip only --detail / --detail=... so all other flags (e.g. --strict, --help) forward unchanged.
    detail = "brief"
    forwarded: list[str] = []
    idx = 0
    while idx < len(args):
        tok = args[idx]
        if tok == "--detail":
            if idx + 1 >= len(args) or args[idx + 1] not in ("brief", "full"):
                raise RoutingError(
                    "doctor --detail must be brief or full",
                    code="doctor_detail_invalid",
                    hint="footwork doctor --detail full",
                )
            detail = args[idx + 1]
            idx += 2
            continue
        if tok.startswith("--detail="):
            val = tok.split("=", 1)[1]
            if val not in ("brief", "full"):
                raise RoutingError(
                    "doctor --detail must be brief or full",
                    code="doctor_detail_invalid",
                    hint="footwork doctor --detail full",
                )
            detail = val
            idx += 1
            continue
        forwarded.append(tok)
        idx += 1

    captured = io.StringIO()
    try:
        with contextlib.redirect_stdout(captured):
            code = capability(["doctor", *forwarded])
    except SystemExit:
        text = captured.getvalue()
        if any(flag in forwarded for flag in ("-h", "--help")):
            text = text.rstrip("\n") + "\n  --detail {brief,full}  output detail level: brief (default) or full\n"
        print(text, end="")
        raise
    try:
        result = json.loads(captured.getvalue())
    except ValueError:
        print(captured.getvalue(), end="")
    else:
        result["acceleration"] = acceleration_status()
        result["host_prerequisites"] = probe()
        result["tool_families"] = auxiliary()
        import importlib.util
        import os

        from .browser_cli import discovery
        from .browser_driver import chrome_executable

        cdp = discovery()
        try:
            chrome_executable()
            chrome_present = True
        except RuntimeError:
            chrome_present = False
        cdp["prerequisite_presence"] = {
            "chrome": chrome_present,
            "psutil": importlib.util.find_spec("psutil") is not None,
            "websockets": importlib.util.find_spec("websockets") is not None,
            "jev_environment_configured": bool(os.environ.get("TYPESAFE_API_KEY")),
            "judgment_adapter": "explicit per-session configuration; not checked by offline doctor",
        }
        cdp["runtime_qualification"] = "not_checked"
        result["browser_profiles"] = {"cdp": cdp, "legacy": {
            "profile": "full-desktop", "requires": ["CUA", "X11/AT-SPI on Linux"],
        }}
        from .lightpanda_cli import prerequisites as lightpanda_prerequisites

        result["browser_profiles"]["lightpanda"] = lightpanda_prerequisites()
        result["profile_note"] = "Native desktop blockers do not apply to the explicit headless browser profiles; runtime qualification is checked separately."
        result["effect_verification"] = "not_asserted"
        if sys.platform.startswith("linux"):
            from .cli import _augment_doctor_x11_payload

            result.setdefault("blockers", [])
            result.setdefault("warnings", [])
            blocked_strict = _augment_doctor_x11_payload(result, strict="--strict" in forwarded)
            if blocked_strict and code == 0:
                code = 1
                if result_hook is not None:
                    x11 = result.get("x11_display") if isinstance(result.get("x11_display"), dict) else {}
                    err: dict[str, Any] = {
                        "code": "x11_display_unreachable",
                        "message": str(x11.get("hint") or "X11 display socket is unreachable"),
                    }
                    if isinstance(x11.get("hint"), str) and x11["hint"]:
                        err["hint"] = x11["hint"]
                    result_hook["error"] = err
        data = _doctor_brief(result) if detail == "brief" else result
        _emit({**data, **_identity()})
    return code


def _maybe_inject_json_format(routed: list[str], json_mode: bool) -> list[str]:
    """For --json look/apps/park/point, request structured JSON unless caller specified --format or --help."""
    if not json_mode or not routed or routed[0] not in ("look", "apps", "park", "point"):
        return routed
    rest = routed[1:]
    if any(a in ("-h", "--help", "--format") or a.startswith("--format=") for a in rest):
        return routed
    return [routed[0], "--format", "json", *rest]


def _extract_cli_extensions(routed: list[str]) -> tuple[list[str], dict[str, Any]]:
    """Extract Track D router-supported flags without modifying cli.py's parser.

    Only inspects tokens before ``--`` so literal payloads are never altered.
    """
    ext: dict[str, Any] = {"snapshot_id": None, "done_no_judge": False, "app_explicit": True}
    if not routed:
        return routed, ext
    cmd = routed[0]
    rest = routed[1:]
    if any(tok in ("-h", "--help") for tok in rest):
        return routed, ext
    if cmd == "start":
        has_app = False
        for tok in rest:
            if tok == "--":
                break
            if tok == "--app" or tok.startswith("--app="):
                has_app = True
                break
        ext["app_explicit"] = has_app
        return routed, ext
    if cmd == "do":
        cleaned: list[str] = [cmd]
        idx = 0
        while idx < len(rest):
            tok = rest[idx]
            if tok == "--":
                cleaned.extend(rest[idx:])
                break
            if tok == "--snapshot-id":
                if idx + 1 >= len(rest):
                    raise RoutingError(
                        "--snapshot-id requires a snapshot identifier",
                        code="arguments_invalid",
                        hint="footwork --json schema do",
                    )
                ext["snapshot_id"] = rest[idx + 1]
                idx += 2
                continue
            if tok.startswith("--snapshot-id="):
                val = tok.split("=", 1)[1]
                if not val:
                    raise RoutingError(
                        "--snapshot-id requires a non-empty snapshot identifier",
                        code="arguments_invalid",
                        hint="footwork --json schema do",
                    )
                ext["snapshot_id"] = val
                idx += 1
                continue
            cleaned.append(tok)
            idx += 1
        return cleaned, ext
    if cmd == "done":
        cleaned = [cmd]
        idx = 0
        while idx < len(rest):
            tok = rest[idx]
            if tok == "--":
                cleaned.extend(rest[idx:])
                break
            if tok == "--no-judge":
                ext["done_no_judge"] = True
                idx += 1
                continue
            cleaned.append(tok)
            idx += 1
        return cleaned, ext
    return routed, ext


def _call_legacy(
    routed: list[str],
    legacy: Callable[[list[str]], int],
    json_mode: bool,
    result_hook: dict[str, Any] | None,
) -> int:
    from . import session as _session

    forwarded = _maybe_inject_json_format(routed, json_mode)
    forwarded, ext = _extract_cli_extensions(forwarded)
    t_json = _session._CLI_JSON_MODE.set(json_mode)
    t_snap = _session._CLI_SNAPSHOT_ID.set(ext["snapshot_id"])
    t_done = _session._CLI_DONE_NO_JUDGE.set(ext["done_no_judge"])
    t_app = _session._CLI_APP_EXPLICIT.set(ext["app_explicit"])
    t_hook = _session._CLI_RESULT_HOOK.set(result_hook)
    try:
        return legacy(forwarded)
    finally:
        _session._CLI_RESULT_HOOK.reset(t_hook)
        _session._CLI_APP_EXPLICIT.reset(t_app)
        _session._CLI_DONE_NO_JUDGE.reset(t_done)
        _session._CLI_SNAPSHOT_ID.reset(t_snap)
        _session._CLI_JSON_MODE.reset(t_json)


def _dispatch(
    args: list[str],
    legacy: Callable[[list[str]], int],
    json_mode: bool,
    result_hook: dict[str, Any] | None = None,
) -> int:
    if not args or args in (["--help"], ["-h"]):
        _help()
        return 0
    command, rest = args[0], args[1:]
    if args in (["--version"], ["version"]):
        info = _identity()
        if json_mode:
            _emit(info)
        else:
            print(f"footwork {info['version']}" + (f" ({info['source_commit'][:12]})" if info["source_commit"] else ""))
        return 0
    if command in ("tools", "catalog"):
        detail = _parse_tools_detail(rest)
        full = catalog()
        _emit(brief_catalog(full) if detail == "brief" else full)
        return 0
    if command == "schema":
        result = _schema(rest)
        _emit(result)
        return 2 if result.get("error") else 0
    if command in ("doctor", "capability", "mcp"):
        from .capability.cli import main as capability

        if command == "doctor":
            return _doctor(rest, result_hook=result_hook)
        routed = ["server", *rest] if command == "mcp" else rest
        if json_mode and routed and routed[0] == "server":
            raise RoutingError(
                "MCP server owns stdout; run without --json to preserve its protocol",
                code="mcp_stdout_owned",
                hint="run `footwork mcp ...` without --json",
            )
        return capability(routed)
    if command == "browser" and rest and rest[0] == "lightpanda":
        from .lightpanda_cli import main as lightpanda

        return lightpanda(rest[1:])
    if command == "browser" and rest and rest[0] == "cdp":
        from .browser_cli import main as cdp

        return cdp(rest[1:])
    if command in ("browser", "desktop"):
        routed = _surface_args(command, rest)
        return _call_legacy(routed, legacy, json_mode, result_hook) if routed else 0
    from .tool_catalog import catalog as auxiliary
    from .tool_catalog import run_tool

    if command == "tool":
        if not rest:
            raise RoutingError(
                "tool requires a family; use footwork tools",
                code="tool_family_required",
                hint="footwork tools",
            )
        return run_tool(rest[0], rest[1:])
    if command in {f["name"] for f in auxiliary()}:
        return run_tool(command, rest)
    return _call_legacy(args, legacy, json_mode, result_hook)


_SECRET_PLACEHOLDER_RE = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")


def _redact_arguments(text: str, args: list[str]) -> str:
    import os

    from .session import scrub_secret_text

    explicit: list[str] = []
    env_secrets: list[str] = []
    for index, arg in enumerate(args):
        value = (
            args[index + 1]
            if arg == "--secret" and index + 1 < len(args)
            else arg.removeprefix("--secret=")
            if arg.startswith("--secret=")
            else None
        )
        if value:
            explicit.append(value)
            secret = value.split("=", 1)[1] if "=" in value else value
            if secret:
                explicit.append(secret)
        for match in _SECRET_PLACEHOLDER_RE.finditer(arg):
            env_val = os.environ.get(f"FOOTWORK_SECRET_{match.group(1)}")
            if env_val and len(env_val) >= 3:
                env_secrets.append(env_val)
    if explicit:
        text = scrub_secret_text(text, explicit, replacement="[REDACTED]", min_len=1)
    if env_secrets:
        text = scrub_secret_text(text, env_secrets, replacement="{secret}", min_len=3)
    return text


def _redact_value(val: Any, args: list[str]) -> Any:
    """Recursively redact secret strings inside decoded JSON structures before serialization."""
    if isinstance(val, str):
        return _redact_arguments(val, args)
    if isinstance(val, list):
        return [_redact_value(item, args) for item in val]
    if isinstance(val, tuple):
        return [_redact_value(item, args) for item in val]
    if isinstance(val, dict):
        return {
            (_redact_arguments(k, args) if isinstance(k, str) else k): _redact_value(v, args)
            for k, v in val.items()
        }
    return val


def _known_cmd_hint(args: list[str]) -> str:
    """Build a safe schema hint from known static command tokens only (never echoes arbitrary argv)."""
    if not args:
        return "footwork tools"
    if args[0] in ("browser", "desktop"):
        if len(args) >= 2 and args[1] in ("cdp", "lightpanda") and args[0] == "browser":
            if len(args) >= 3 and args[2] in ("start", "look", "click", "status", "recover", "stop", "guide", "read", "artifact"):
                return f"footwork --json schema browser {args[1]} {args[2]}"
            return f"footwork --json schema browser {args[1]}"
        if len(args) >= 2 and args[1] in LEGACY:
            return f"footwork --json schema {args[0]} {args[1]}"
        return f"footwork --json schema {args[0]}"
    if args[0] in LEGACY or args[0] in ("tools", "catalog", "schema", "doctor", "invoke", "capability", "mcp"):
        return f"footwork --json schema {args[0]}"
    return "footwork tools"


_UNKNOWN_SUBCMD_RE = re.compile(r": error: argument (?:cmd|command|llm_cmd|\{[^}]*\}): invalid choice:", re.DOTALL)
_STOPPED_LINE_RE = re.compile(r"^stopped:\s+([A-Za-z0-9_-]+):\s*(.*)$")
_NOT_STARTING_CODE_RE = re.compile(r"^not starting:\s+([a-z][a-z0-9_]+):\s*(.*)$")
_PREFIXED_CODE_RE = re.compile(
    r"^(?:not starting|not inspected|not inspecting|not admitted|not applied|not glided|not dragged|point refused|park refused|not completed):\s+"
    r"([a-z][a-z0-9_:-]{1,63}):\s*(.*)$"
)
_LEADING_CODE_RE = re.compile(r"^([a-z][a-z0-9]*_[a-z0-9_]{1,60}):\s+(.+)$")
_STRUCTURED_CODE_RE = re.compile(r"^[a-z][a-z0-9_:-]{1,63}$")
_CONFIG_MISSING_RE = re.compile(r"(?:is not set|names no secret)")
_API_KEY_MISSING_RE = re.compile(r"(?:TYPESAFE_API_KEY|MODEL_API_KEY)\s+missing")
_DEFAULT_EXIT_CODES: dict[int, str] = {
    1: "command_failed",
    2: "arguments_invalid",
    3: "authorization_required",
    4: "action_refused",
    5: "verification_refused",
    6: "check_failed",
    7: "command_stopped",
    8: "desktop_custody_retained",
}


def _last_message(
    stderr: str, stdout: str, caught: BaseException | None, data: Any, args: list[str] = ()  # type: ignore[assignment]
) -> str:
    if isinstance(data, dict):
        for key in ("reason", "message"):
            val = data.get(key)
            if isinstance(val, str) and val.strip():
                return _redact_arguments(val.strip(), list(args))[:300]
    for stream in (stderr, stdout):
        lines = [line.strip() for line in stream.splitlines() if line.strip()]
        if lines:
            return _redact_arguments(lines[-1], list(args))[:300]
    if caught is not None:
        text = _redact_arguments(str(caught).strip(), list(args))
        if text:
            return text[:300]
    return ""


def _window_native_wayland_hint(detail: str, args: list[str]) -> str:
    if "--ozone-platform=x11" in detail:
        return "relaunch with --ozone-platform=x11 (and NO_AT_BRIDGE=0 for AT-SPI)"
    from jevdual.linux_guards import native_wayland_relaunch_hint

    app_name = ""
    for i, tok in enumerate(args):
        if tok == "--app" and i + 1 < len(args):
            app_name = args[i + 1]
            break
        if tok.startswith("--app="):
            app_name = tok.split("=", 1)[1]
            break
    if not app_name:
        quoted = re.match(r"^'([^']+)'", detail.strip())
        if quoted:
            app_name = quoted.group(1)
    return native_wayland_relaunch_hint(app_name)


def _classify_error(
    code: int,
    stderr: str,
    caught: BaseException | None,
    args: list[str],
    *,
    stdout: str = "",
    data: Any = None,
) -> dict[str, str] | None:
    if code == 0:
        return None
    message = _last_message(stderr, stdout, caught, data, args) or f"command exited with status {code}"

    def make(err_code: str, msg: str | None = None, hint: str | None = None) -> dict[str, str]:
        safe_msg = _redact_arguments(msg or message, args)[:300]
        out: dict[str, str] = {"code": _redact_arguments(err_code, args), "message": safe_msg}
        if hint:
            out["hint"] = _redact_arguments(hint, args)
        return out

    if isinstance(caught, RoutingError):
        return make(caught.code, str(caught), caught.hint)
    if isinstance(caught, SystemExit):
        if caught.code is not None and not isinstance(caught.code, int):
            msg = str(caught.code)
            if _CONFIG_MISSING_RE.search(msg):
                return make(
                    "configuration_missing",
                    msg,
                    "export the required environment variable or check `footwork doctor`",
                )
            cmd = args[1] if len(args) >= 2 and args[0] in ("browser", "desktop") else (args[0] if args else "")
            hint = "footwork --json schema do" if cmd in ("do", "grant") else _known_cmd_hint(args)
            return make("arguments_invalid", msg, hint)
        if code == 2 and ": error:" in stderr:
            if _UNKNOWN_SUBCMD_RE.search(stderr):
                return make("unknown_command", message, "footwork tools")
            return make("arguments_invalid", message, _known_cmd_hint(args))
    if isinstance(caught, (OSError, ValueError, ImportError)):
        return make("routing_refused", str(caught), _known_cmd_hint(args))

    if isinstance(data, dict):
        code_val = data.get("code") if isinstance(data.get("code"), str) else data.get("error")
        if isinstance(code_val, str) and _STRUCTURED_CODE_RE.fullmatch(code_val):
            hint_val = (
                data.get("hint")
                if isinstance(data.get("hint"), str) and data.get("hint")
                else _known_cmd_hint(args)
            )
            return make(code_val, message, hint_val)

    combined = "\n".join(part for part in (stderr, stdout) if part)
    combined_low = combined.casefold()

    if code == 7:
        for line in reversed(stderr.splitlines()):
            match = _STOPPED_LINE_RE.match(line.strip())
            if match:
                reason = match.group(1)
                detail = match.group(2).strip() or message
                if reason == "CoordinationError":
                    reason = "coordination_refused"
                elif reason == "LookupError":
                    detail_low = detail.casefold()
                    if "not running" in detail_low:
                        reason = "app_not_running"
                    elif "no on-screen window" in detail_low:
                        reason = "no_windows_for_pid" if "--pid" in args else "no_on_screen_window"
                if reason == "session_not_found":
                    hint = "start a session first with `footwork start TASK ... --session DIR`"
                elif reason == "coordination_refused":
                    hint = "inspect `footwork control status` and yield stale tokens with `footwork control yield <token>`"
                elif reason == "window_native_wayland":
                    hint = _window_native_wayland_hint(detail, args)
                elif reason == "browser_window_native_wayland":
                    hint = (
                        "stop any running Footwork Chrome, ensure an X11/XWayland socket is reachable, "
                        "and re-run with FOOTWORK_CHROME_OZONE=x11"
                    )
                else:
                    hint = _known_cmd_hint(args)
                return make(reason, detail, hint)

    if _API_KEY_MISSING_RE.search(combined):
        return make("missing_api_key", message, "export TYPESAFE_API_KEY (or pass --no-judge where supported)")

    if code == 2:
        for line in reversed(stderr.splitlines()):
            stripped = line.strip()
            match = _NOT_STARTING_CODE_RE.match(stripped)
            if match:
                reason = match.group(1)
                detail = match.group(2).strip() or stripped
                if reason == "window_native_wayland":
                    return make(reason, detail, _window_native_wayland_hint(detail, args))
                if reason == "browser_window_native_wayland":
                    return make(
                        reason,
                        detail,
                        "stop any running Footwork Chrome, ensure an X11/XWayland socket is reachable, "
                        "and re-run with FOOTWORK_CHROME_OZONE=x11",
                    )
                return make(reason, detail, _known_cmd_hint(args))
            pref = _PREFIXED_CODE_RE.match(stripped)
            if pref:
                reason = pref.group(1)
                detail = pref.group(2).strip() or stripped
                if reason == "window_native_wayland":
                    return make(reason, detail, _window_native_wayland_hint(detail, args))
                return make(reason, detail, _known_cmd_hint(args))
        if "not running" in combined_low:
            return make("app_not_running", message, "launch the target app or inspect `footwork apps`")
        if "has no on-screen window" in combined_low:
            err_code = "no_windows_for_pid" if "--pid" in args else "no_on_screen_window"
            return make(err_code, message, "inspect `footwork apps` or `footwork windows --pid <PID>`")

    if code == 3:
        if "judgment_unavailable" in combined_low:
            return make(
                "judgment_unavailable",
                message,
                "export TYPESAFE_API_KEY or pass --no-judge for keyword/replacement-only checks",
            )
        return make("authorization_required", message, "issue an exact grant with `footwork grant ...` or pass `--authorize`")

    for line in reversed(stderr.splitlines()):
        stripped = line.strip()
        pref = _PREFIXED_CODE_RE.match(stripped)
        if pref:
            reason = pref.group(1)
            detail = pref.group(2).strip() or stripped
            hint = _window_native_wayland_hint(detail, args) if reason == "window_native_wayland" else _known_cmd_hint(args)
            return make(reason, detail, hint)
        lead = _LEADING_CODE_RE.match(stripped)
        if lead and lead.group(1) not in ("usage", "error", "warning", "note", "footwork"):
            reason = lead.group(1)
            detail = lead.group(2).strip() or stripped
            hint = _window_native_wayland_hint(detail, args) if reason == "window_native_wayland" else _known_cmd_hint(args)
            return make(reason, detail, hint)

    if "stale_ref" in combined_low:
        return make("stale_ref", message, "run `footwork look` to obtain the current snapshot_id")
    if "excluded_target_policy_invalid" in combined_low:
        return make(
            "excluded_target_policy_invalid",
            message,
            "fix FOOTWORK_EXCLUDE_* environment variables or --exclude-* flags",
        )
    if "excluded_target" in combined_low:
        return make("excluded_target", message, "choose a non-excluded target application or window")
    if "navigate_unsupported_on_native" in combined_low:
        return make("navigate_unsupported_on_native", message, "use `footwork start --browser --url <URL>` for browser navigation")
    if "target_ambiguous" in combined_low or ("matches " in combined_low and " elements:" in combined_low):
        return make("target_ambiguous", message, "pass a numeric element id or disambiguated role:label selector")
    if "target_changed" in combined_low or "when you looked" in combined_low:
        return make("target_changed", message, "run `footwork look` and choose from the fresh observation")
    if "requires_foreground" in combined_low:
        return make("requires_foreground", message, "start with `--mode foreground_permitted` or `--mode exclusive_desktop`")
    if "background_unavailable" in combined_low or "background delivery is not available" in combined_low:
        return make("background_unavailable", message, "use foreground delivery under `--mode foreground_permitted`")
    if "select_menu_would_raise_window" in combined_low or "not opened:" in combined_low:
        return make("select_menu_would_raise_window", message, "use `--click-delivery foreground` under `--mode foreground_permitted`")
    if "unsupported_operation" in combined_low:
        return make("unsupported_operation", message, _known_cmd_hint(args))
    if "no_windows_for_pid" in combined_low:
        return make("no_windows_for_pid", message, "inspect `footwork apps` for a windowed process")
    if "coordination_refused" in combined_low:
        return make(
            "coordination_refused",
            message,
            "inspect `footwork control status` and release stale tokens with `footwork control yield <token>`",
        )
    if code == 4 and ("is not on the current observation" in combined_low or "no element labelled" in combined_low):
        return make("selector_not_found", message, "run `footwork look` to inspect current elements")
    if code == 5 and "unresolved custody" in combined_low:
        return make("unresolved_custody", message, "inspect `footwork status` before closing the session")
    if code == 6 and "timed out" in combined_low:
        return make("observation_timeout", message, "increase `--timeout` or run `footwork look` to inspect current UI")
    if code == 6 and "post-action observation unavailable" in combined_low:
        return make("post_action_observation_unavailable", message, "inspect `footwork status` before retrying")

    default_code = _DEFAULT_EXIT_CODES.get(code, f"command_failed_{code}")
    return make(default_code, message, _known_cmd_hint(args))


def route(argv: list[str] | None, legacy: Callable[[list[str]], int]) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    json_mode = bool(args and args[0] == "--json")
    action_result = False
    if json_mode:
        args = args[1:]
        # Opt-in only in exactly this position; later tokens belong to the command and its payload.
        if args and args[0] == ACTION_RESULT_FLAG:
            action_result, args = True, args[1:]
    json_mode = json_mode or bool(args and args[0] == "invoke")
    output, diagnostics = io.StringIO(), io.StringIO()
    caught: BaseException | None = None
    result_hook: dict[str, Any] | None = {} if json_mode else None
    if action_result and result_hook is not None:
        result_hook["action_result"] = True
    with contextlib.ExitStack() as stack:
        if json_mode:
            stack.enter_context(contextlib.redirect_stdout(output))
            stack.enter_context(contextlib.redirect_stderr(diagnostics))
        try:
            if action_result:
                _action_result_command(args)
            if args and args[0] == "invoke":
                args = _invocation(args[1:])
            code = _dispatch(args, legacy, json_mode, result_hook)
            code = int(code or 0)
        except SystemExit as exc:
            caught = exc
            code = exc.code if isinstance(exc.code, int) else 0 if exc.code is None else 1
            if exc.code is not None and not isinstance(exc.code, int):
                print(_redact_arguments(str(exc.code), args), file=sys.stderr)
        except (RoutingError, OSError, ValueError, ImportError) as exc:
            caught = exc
            print(f"footwork: {exc}", file=sys.stderr)
            code = 2
    if json_mode:
        raw_stdout, raw_stderr = output.getvalue(), diagnostics.getvalue()
        try:
            data = json.loads(raw_stdout)
        except (ValueError, RecursionError):
            data = None
            stdout = _redact_arguments(raw_stdout, args)
        else:
            data = _redact_value(data, args)
            stdout = ""
        stderr = _redact_arguments(raw_stderr, args)
        if data is None and result_hook and "data" in result_hook:
            data = _redact_value(result_hook["data"], args)
            if result_hook.get("clear_output"):
                stdout = ""
        error_obj: dict[str, str] | None = None
        if code != 0 and result_hook and isinstance(result_hook.get("error"), dict):
            raw_err = result_hook["error"]
            err_code = _redact_arguments(
                str(raw_err.get("code") or _DEFAULT_EXIT_CODES.get(code, "command_failed")),
                args,
            )
            err_msg_raw = str(
                raw_err.get("message")
                or _last_message(stderr, stdout, caught, data)
                or f"command exited with status {code}"
            )
            err_msg = _redact_arguments(err_msg_raw, args)[:300]
            error_obj = {"code": err_code, "message": err_msg}
            if raw_err.get("hint"):
                error_obj["hint"] = _redact_arguments(str(raw_err["hint"]), args)
        if error_obj is None:
            error_obj = _classify_error(code, stderr, caught, args, stdout=stdout, data=data)
        if error_obj is not None:
            error_obj = {k: _redact_arguments(str(v), args) for k, v in error_obj.items()}
        if action_result and result_hook and (data is None or isinstance(data, dict)):
            # Added after legacy capture and classification, so neither depends on the projection.
            projection = _action_projection(result_hook.get("action"))
            if projection is not None and (data is None or "action" not in data):
                data = {**(data or {}), "action": _redact_value(projection, args)}
        _emit(
            {
                "schema_version": "1",
                "exit_code": code,
                "command_completed": code == 0,
                "effect_verification": "not_asserted",
                "output": stdout,
                "diagnostics": stderr,
                "data": data,
                "error": error_obj,
            }
        )
    return code
