"""Footwork: execution guard, custody, and verifiable receipts for computer-use agents.

Public 3-layer namespaces:
- ``footwork.guard``: authorization boundaries, browser guard, grants, secret redaction, and optional Jev extra gate.
- ``footwork.receipts``: verifiable action receipts, visible effect diffs, and input delivery records.
- ``footwork.drivers``: pluggable browser/desktop effector protocols, direct CDP driver, and install profile diagnostics.
- ``footwork.cli``: stepwise CLI and capability MCP entrypoints (``python -m footwork``).

``jevdual`` remains available as the backwards-compatible implementation namespace.
"""

from __future__ import annotations

import importlib
from typing import Any

from jevdual import __version__
from jevdual._native import BACKEND

__all__ = ["BACKEND", "__version__", "cli", "drivers", "guard", "receipts"]

_SUBMODULES = frozenset({"cli", "drivers", "guard", "receipts"})


def __getattr__(name: str) -> Any:
    if name in _SUBMODULES:
        module = importlib.import_module(f"{__name__}.{name}")
        globals()[name] = module
        return module
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
