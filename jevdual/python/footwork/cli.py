"""Layer 3 — Thin CLI entrypoints for Footwork and its MCP capability server."""

from __future__ import annotations

from jevdual.cli import EXIT_STOPPED, RUN_ARMS, build_parser, main, run_arm


def capability_main(argv: list[str] | None = None) -> int:
    """Delegate to the Footwork MCP capability server CLI."""
    from jevdual.capability.cli import main as _capability_main

    return _capability_main(argv)


__all__ = ["EXIT_STOPPED", "RUN_ARMS", "build_parser", "capability_main", "main", "run_arm"]
