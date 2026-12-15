"""Isolated recording workers on operator-provisioned guests (see docs/recording-workers.md).

``add_parser(sub)`` registers the ``worker`` command with ``fn=cmd_worker`` (an async function).
"""

from .cli import add_parser, cmd_worker

__all__ = ["add_parser", "cmd_worker"]
