"""Standalone CLI subcommand module for native Wayland Hyprland LibreOffice Writer.

Integration hook for ``cli.py``::

    from jevdual import linux_wayland_writer_cli
    linux_wayland_writer_cli.add_parser(subparsers)

Exposes read-only ``bind`` / ``read`` and explicitly authorized scratch ``append`` /
``replace`` actions returning structured JSON with tagged non-XID Hyprland handles.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from jevdual import coordination
from jevdual.linux_wayland_writer import (
    WaylandWriterRefusal,
    WriterScratchAuthorization,
    bind_writer,
    guarded_scratch_edit,
    read_writer,
)


def _configure_subparser(parser: argparse.ArgumentParser) -> argparse.ArgumentParser:
    parser.add_argument(
        "action",
        choices=("bind", "read", "append", "replace"),
        help="bind/read a native Wayland Hyprland LibreOffice Writer document or run a guarded scratch edit",
    )
    parser.add_argument("--address", help="explicit full Hyprland compositor address (0x...); never an XID")
    parser.add_argument("--document-name", help="exact Writer document title stem (e.g. 'Untitled 1')")
    parser.add_argument("--title-contains", help="substring filter for Writer window title")
    parser.add_argument(
        "--require-focus",
        action="store_true",
        help="require the Writer window to be focused even for bind/read (always required for edits)",
    )
    parser.add_argument("--paragraph", type=int, default=0, help="0-based paragraph index for edits")
    parser.add_argument("--text", help="text payload for append/replace")
    parser.add_argument("--expect-text", help="exact expected pre-edit paragraph text")
    parser.add_argument(
        "--authorize-scratch-edit",
        action="store_true",
        help="explicitly authorize a single-write scratch document edit",
    )
    parser.add_argument("--scratch-dir", type=Path, help="canonical allowed scratch directory (optional)")
    parser.add_argument("--document-path", type=Path, help="canonical scratch file path inside --scratch-dir")
    parser.set_defaults(fn=command)
    return parser


def add_parser(sub: Any) -> argparse.ArgumentParser:
    """Attach ``wayland-writer`` subcommand to a parent ``argparse`` subparsers group."""
    parser = sub.add_parser(
        "wayland-writer",
        help="native Wayland Hyprland + AT-SPI LibreOffice Writer bind, read, and guarded scratch edit",
    )
    return _configure_subparser(parser)


def build_parser() -> argparse.ArgumentParser:
    """Build a standalone parser for direct invocation or testing."""
    parser = argparse.ArgumentParser(
        prog="footwork wayland-writer",
        description="Native Wayland Hyprland + AT-SPI LibreOffice Writer vertical.",
    )
    return _configure_subparser(parser)


async def command(args: Any) -> int:
    """Keep custody through binding, a single attempted edit and final readback."""
    if args.action not in {"append", "replace"}:
        return await _execute(args)
    resources = ["desktop", coordination.app_resource("LibreOffice Writer")]
    try:
        async with coordination.Coordinator().claim(
            f"wayland-writer:{os.getpid()}", resources, timeout=0.0,
        ) as claim:
            with coordination.activated(claim):
                return await _execute(args)
    except coordination.CoordinationError:
        # The effector classifies loss after dispatch separately as unknown.
        print(json.dumps({"action": args.action, "outcome": "refused", "dispatched": False,
                          "code": "writer_custody_unavailable"}, sort_keys=True))
        return 4


async def _execute(args: Any) -> int:
    action = args.action
    try:
        binding = await asyncio.to_thread(
            bind_writer,
            address=getattr(args, "address", None),
            title_contains=getattr(args, "title_contains", None),
            document_name=getattr(args, "document_name", None),
            require_active_workspace=True,
            require_focus=bool(getattr(args, "require_focus", False)) or action in ("append", "replace"),
        )
        if action == "bind":
            print(json.dumps({"outcome": "ok", "action": "bind", "binding": binding.to_dict()}, sort_keys=True))
            return 0
        if action == "read":
            readback = await asyncio.to_thread(
                read_writer,
                binding,
                require_active_workspace=True,
                require_focus=bool(getattr(args, "require_focus", False)),
            )
            print(json.dumps({"outcome": "ok", "action": "read", "readback": readback.to_dict()}, sort_keys=True))
            return 0
    except WaylandWriterRefusal as exc:
        print(
            json.dumps(
                {
                    "outcome": "refused",
                    "action": action,
                    "code": exc.code,
                    "reason": exc.reason,
                    "details": exc.details,
                },
                sort_keys=True,
            )
        )
        return 4

    text = getattr(args, "text", None)
    expect_text = getattr(args, "expect_text", None)
    doc_name = getattr(args, "document_name", None) or ""
    if text is None or expect_text is None:
        print(
            json.dumps(
                {
                    "outcome": "refused",
                    "action": action,
                    "code": "missing_edit_arguments",
                    "reason": "append/replace require --text, --expect-text, and --document-name",
                },
                sort_keys=True,
            )
        )
        return 2

    auth = WriterScratchAuthorization(
        authorized=bool(getattr(args, "authorize_scratch_edit", False)),
        scratch_document_name=doc_name,
        expect_text=expect_text,
        paragraph_index=int(getattr(args, "paragraph", 0)),
        allowed_scratch_dir=getattr(args, "scratch_dir", None),
        document_path=getattr(args, "document_path", None),
    )
    result = await coordination.owned_thread(
        guarded_scratch_edit,
        binding,
        text,
        auth,
        operation=action,
    )
    print(json.dumps({"action": action, "result": result.to_dict()}, sort_keys=True))
    if result.outcome == "confirmed":
        return 0
    if result.outcome == "refused":
        return 4
    return 5


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(list(argv) if argv is not None else None)
    return asyncio.run(command(args))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
