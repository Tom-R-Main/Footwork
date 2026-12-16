"""Layer 2 — Pluggable browser and desktop drivers (direct CDP + optional desktop/agent adapters)."""

from __future__ import annotations

from jevdual.effectors import (
    BrowserBinding,
    BrowserEffector,
    BrowserOperations,
    BrowserRefusal,
    BrowserReply,
    DesktopEffector,
    EffectorUnavailable,
    browser_effector,
    browser_operations,
    desktop_effector,
    require_available,
)
from jevdual.effectors.cdp import operations as cdp
from jevdual.install_profile import installation

__all__ = [
    "BrowserBinding",
    "BrowserEffector",
    "BrowserOperations",
    "BrowserRefusal",
    "BrowserReply",
    "DesktopEffector",
    "EffectorUnavailable",
    "browser_effector",
    "browser_operations",
    "cdp",
    "desktop_effector",
    "installation",
    "require_available",
]
