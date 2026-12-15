"""One live, structural observation of an open Footwork session.

The tree is deliberately a different type from a Menu. Its paths describe places
in this observation. They cannot be passed to an effector or used as receipts.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import fcntl
import json
import os
import re
import secrets
import sqlite3
import stat
from collections import Counter
from pathlib import Path
from typing import Any
from urllib.parse import quote

from . import coordination, session
from .point_drag import app_claim_resources

MAX_NODES = 256
MAX_DEPTH = 24
MAX_DIMENSION = 1_000_000
MAX_ROW = 2_147_483_647
MAX_WIRE = 64 * 1024
MAX_OUTPUT = 128 * 1024
MAX_SESSION = 8 * 1024 * 1024
ROLES = frozenset(
    {
        "frame",
        "shadow",
        "group",
        "region",
        "navigation",
        "main",
        "toolbar",
        "tablist",
        "tab",
        "tabpanel",
        "list",
        "listitem",
        "tree",
        "treeitem",
        "table",
        "grid",
        "treegrid",
        "rowgroup",
        "row",
        "cell",
        "gridcell",
        "columnheader",
        "rowheader",
        "menu",
        "menubar",
        "menuitem",
        "menuitemcheckbox",
        "menuitemradio",
        "listbox",
        "option",
        "dialog",
        "alertdialog",
        "sheet",
        "popover",
        "button",
        "link",
        "checkbox",
        "radio",
        "switch",
        "slider",
        "combobox",
        "textbox",
        "searchbox",
        "spinbutton",
        "scrollbar",
    }
)
TRANSIENT = {"menu", "dialog", "alertdialog", "sheet", "popover", "listbox"}
BUDGETS = {"node_limit", "time_limit", "depth_limit", "visit_limit", "result_limit", "accessibility_limit"}
GAPS = BUDGETS | {
    "opaque_frame",
    "unsupported_geometry",
    "private_subtree",
    "unlocated",
    "embedded_web",
    "incomplete_accessibility",
    "unresolved_parent",
    "unsupported_slot",
}
_ERRORS = {
    "session_unavailable": "Use an open, initialized session in its original directory.",
    "session_changed": "The session changed during observation. Inspect the current session again.",
    "secret_withheld": "Inspection is withheld for sessions that have handled secrets.",
    "ownership_revoked": "Session or resource ownership is unavailable.",
    "authority_unavailable": "The existing native authority could not be locked and verified read-only.",
    "scope_unsupported": "This session has an unsupported scope or observation route.",
    "scope_missing": "That path was not observed. Inspect the current hierarchy from its root.",
    "invalid_observation": "The observer returned an invalid or oversized structural projection.",
    "browser_holder_unavailable": "Start a browser session with a current Footwork holder.",
    "browser_pin_changed": "The original browser process, window, page or document could not be verified.",
    "browser_second_client": "Exclusive holder access to the browser could not be verified.",
    "browser_unavailable": "The holder could not finish a bounded read of its page.",
    "native_scope_changed": "The bound application, process, window or native scope could not be verified.",
    "native_unavailable": "A fresh, unlocked accessibility observation is unavailable.",
    "renderer_unavailable": "The cooperating renderer did not prove a fresh, matching observation.",
    "renderer_required": "Supply both --electron-socket and --renderer-id on a native session.",
    "timeout": "Observation exceeded its deadline. No observation was retained.",
    "observation_unavailable": "The bounded observation could not be completed.",
}


class Refused(Exception):
    """Only fixed codes cross the CLI or holder boundary. Driver errors can contain private text."""

    def __init__(self, code: str = "invalid_observation"):
        self.code = code if code in _ERRORS else "observation_unavailable"
        super().__init__(_ERRORS[self.code])


def require(condition: Any, code: str = "invalid_observation") -> None:
    if not condition:
        raise Refused(code)


def positive(value: Any, maximum: int = MAX_ROW) -> bool:
    return type(value) is int and 0 < value <= maximum


def validate(tree: Any, *, native: bool = False) -> dict:
    """Validate the whole wire object, including nodes outside the requested subtree."""
    require(isinstance(tree, dict) and set(tree) == {"nodes", "gaps"})
    nodes, gaps = tree["nodes"], tree["gaps"]
    require(isinstance(nodes, list) and len(nodes) <= MAX_NODES)
    require(isinstance(gaps, list) and len(gaps) <= len(GAPS))
    require(all(isinstance(g, str) and g in GAPS for g in gaps))
    depths = []
    for i, node in enumerate(nodes):
        require(isinstance(node, dict) and {"parent", "role", "bounds"} <= node.keys())
        require(
            node.keys()
            <= {"parent", "role", "bounds", "row_index", "expanded", "selected", "disabled", "access"}
        )
        parent, role, rect = node["parent"], node["role"], node["bounds"]
        require(type(parent) is int and -1 <= parent < i)
        require(isinstance(role, str) and role in ROLES)
        require(role not in {"frame", "shadow"} if native else role != "sheet")
        if role == "frame":
            require(node.get("access") in ("same_origin", "opaque", "unsupported_geometry"))
        else:
            require("access" not in node)
        if parent >= 0 and nodes[parent]["role"] == "frame":
            require(nodes[parent]["access"] == "same_origin")
        require(isinstance(rect, list) and len(rect) == 4)
        require(all(type(n) is int and 0 <= n <= MAX_DIMENSION for n in rect) and rect[2] and rect[3])
        if "row_index" in node:
            require(role == "row" and positive(node["row_index"]))
        for key in ("expanded", "selected", "disabled"):
            require(key not in node or type(node[key]) is bool)
        depths.append(1 if parent == -1 else depths[parent] + 1)
        require(depths[-1] <= MAX_DEPTH)
    return tree


def project(source: str, tree: dict, args: argparse.Namespace) -> dict:
    """Apply filters after numbering. A narrowed read must never renumber siblings."""
    validate(tree, native=source == "native")
    root = "window" if source == "native" else "document"
    scope = args.within or root
    counts: Counter = Counter()
    paths, rows, targets = [], [], []
    gaps = set(tree["gaps"])
    for node in tree["nodes"]:
        parent, role = node["parent"], node["role"]
        prefix = paths[parent] if parent >= 0 else root
        counts[parent, role] += 1
        index = node.get("row_index")
        suffix = f"@{index}" if index is not None else ""
        path = f"{prefix}/{role}[{counts[parent, role]}{suffix}]"
        paths.append(path)
        rows.append(index if role == "row" else rows[parent] if parent >= 0 else None)
        if path != scope and not path.startswith(scope + "/"):
            continue
        if (args.role and role != args.role) or (args.row_index is not None and rows[-1] != args.row_index):
            continue
        if len(targets) == args.limit:
            gaps.add("result_limit")
            continue
        target = {"path": path, **{k: v for k, v in node.items() if k != "parent"}}
        if role in TRANSIENT:
            target["transient"] = True
        targets.append(target)
    require(scope == root or scope in paths, "scope_missing")
    result = {
        "schema": "footwork.surface",
        "version": 1,
        "status": "observed",
        "source": source,
        "live": True,
        "read_only": True,
        "dispatched": False,
        "observation": secrets.token_hex(12),
        "within": scope,
        "coordinates": "window_relative" if source == "native" else "viewport_css_px",
        "coverage": "visible_structure_only",
        "truncated": bool(gaps & BUDGETS),
        "gaps": sorted(gaps),
        "targets": targets,
    }
    require(len(json.dumps(result)) <= MAX_OUTPUT)
    return result


def load_session(directory: Path) -> session.SessionState:
    try:
        meta = (directory / "session.json").lstat()
        require(
            stat.S_ISREG(meta.st_mode) and meta.st_uid == os.getuid() and meta.st_size <= MAX_SESSION,
            "session_unavailable",
        )
        state = session.SessionState.load(directory)
        require(
            state.path.resolve() == directory
            and state.status == "open"
            and state.app.strip()
            and positive(state.pid)
            and positive(state.window_id, 2**32 - 1),
            "session_unavailable",
        )
        require(state.secret_names == [], "secret_withheld")
        require(
            state.mode in {"native", "browser"} and not state.finder_scope and not state.ticket_scope,
            "scope_unsupported",
        )
        if state.mode == "browser":
            require(
                not state.authority
                and not state.native_scope
                and not state.native_binding
                and coordination.app_resource(state.app) == coordination.app_resource("Google Chrome"),
                "scope_unsupported",
            )
        return state
    except Refused:
        raise
    except Exception as exc:
        raise Refused("session_unavailable") from exc


@contextlib.contextmanager
def _authority(state: session.SessionState):
    """Share the Journal's exclusion lock without opening a recovering/writing SessionOperations."""
    if not state.authority:
        require(
            not state.native_binding and not state.native_scope and not state.session_id,
            "authority_unavailable",
        )
        yield
        return
    from .session_operations import PROTOCOL

    db = Path(state.authority)
    require(
        db.is_absolute() and db.resolve() == db and state.session_id and state.native_binding,
        "authority_unavailable",
    )
    with contextlib.ExitStack() as stack:
        try:
            fd = os.open(str(db) + ".lock", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            lock = stack.enter_context(os.fdopen(fd, "rb"))
            for item in (os.fstat(fd), db.lstat()):
                require(
                    stat.S_ISREG(item.st_mode) and item.st_uid == os.getuid() and not item.st_mode & 0o077,
                    "authority_unavailable",
                )
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with contextlib.closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=1)) as conn:
                versions = conn.execute("SELECT version FROM operator_metadata LIMIT 2").fetchall()
                require(versions == [(PROTOCOL,)], "authority_unavailable")
        except (OSError, sqlite3.Error) as exc:
            raise Refused("authority_unavailable") from exc
        yield


def window_resource(state: session.SessionState) -> str:
    return coordination.app_resource("Google Chrome", window=f"{state.pid}/{state.window_id}")


async def _observe(args: argparse.Namespace) -> dict:
    # The usual session command path recovers durable writes and repairs the log on entry.
    # Use the same coordinator and lock order without making inspection a recovery command.
    from .surface_inspect_browser import browser_tree
    from .surface_inspect_native import native_tree

    directory = session.session_dir(args.session).resolve()
    owner = str(directory)
    registry = coordination.Coordinator()
    async with registry.claim(owner, ["session/" + quote(owner, safe="")], timeout=5) as session_claim:
        state = load_session(directory)
        electron = args.electron_socket is not None or args.renderer_id is not None
        if electron:
            require(state.mode == "native" and args.electron_socket and args.renderer_id, "renderer_required")
        browser = state.mode == "browser"
        resources = (
            [window_resource(state)]
            if browser
            else [r for r in app_claim_resources(state.app) if r != "desktop"]
        )
        require(resources and (not state.filmed or state.coordination_token), "ownership_revoked")
        async with registry.claim(owner, resources, reservation=state.coordination_token, timeout=5) as claim:
            with coordination.activated(claim), _authority(state):

                def check() -> None:
                    session_claim.check()
                    claim.check()
                    require(load_session(directory) == state, "session_changed")

                check()
                if browser:
                    tree = await browser_tree(state)
                else:
                    tree = await native_tree(state, args, check)
                check()
                return project("electron" if electron else state.mode, tree, args)


async def cmd_inspect_surface(args: argparse.Namespace) -> int:
    """Emit one JSON object. No driver exception, raw tree or target token is serialized."""
    try:
        async with asyncio.timeout(25):
            result = await _observe(args)
    except Refused as exc:
        code = exc.code
    except coordination.CoordinationError:
        code = "ownership_revoked"
    except TimeoutError:
        code = "timeout"
    except Exception:  # noqa: BLE001 - driver, page and session exceptions can carry private text
        code = "observation_unavailable"
    else:
        print(json.dumps(result, separators=(",", ":"), allow_nan=False))
        return 0
    session._record_cli_error(code, _ERRORS[code])
    print(
        json.dumps(
            {
                "schema": "footwork.surface",
                "version": 1,
                "status": "refused",
                "read_only": True,
                "dispatched": False,
                "code": code,
                "message": _ERRORS[code],
            }
        )
    )
    return 4


def _number(raw: str, maximum: int = MAX_ROW) -> int:
    if not re.fullmatch(r"[1-9][0-9]{0,9}", raw) or int(raw) > maximum:
        raise argparse.ArgumentTypeError(f"use an integer from 1 to {maximum}")
    return int(raw)


def _path(raw: str) -> str:
    if len(raw) > 640 or not re.fullmatch(
        r"(document|window)(/[a-z]{1,20}\[[1-9][0-9]{0,2}(@[1-9][0-9]{0,9})?\]){0,24}", raw
    ):
        raise argparse.ArgumentTypeError("use a structural path from inspect-surface")
    return raw


def add_parser(sub: Any) -> None:
    parser = sub.add_parser(
        "inspect-surface",
        help="observe visible structure in an existing session, without input",
        description="Read one fresh hierarchy as JSON. Paths are structural queries, never action IDs. "
        "No page text, field values, screenshots or labels are returned.",
        allow_abbrev=False,
    )
    parser.add_argument(
        "--session", help="existing session directory (default $FOOTWORK_SESSION or runs/session)"
    )
    parser.add_argument(
        "--within", type=_path, metavar="PATH", help="include only this current path and descendants"
    )
    parser.add_argument("--role", choices=sorted(ROLES), help="return only this structural role")
    parser.add_argument(
        "--row-index", type=_number, metavar="N", help="only rows declaring this ARIA index and children"
    )
    parser.add_argument(
        "--limit",
        type=lambda raw: _number(raw, MAX_NODES),
        default=80,
        metavar="N",
        help=f"maximum results from 1 to {MAX_NODES} (default 80)",
    )
    parser.add_argument(
        "--electron-socket",
        type=Path,
        metavar="PATH",
        help="opt in to an application-provided, private observation socket",
    )
    parser.add_argument(
        "--renderer-id",
        type=_number,
        metavar="ID",
        help="exact webContents ID supplied by the cooperating Electron app",
    )
    parser.set_defaults(fn=cmd_inspect_surface)
