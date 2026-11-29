"""Linux real-pointer seam: display geometry, coordinate mapping, hit-testing, and posters."""

from __future__ import annotations

from typing import Any


class LinuxPointerUnavailable(RuntimeError):
    """Raised when no supported Linux real-pointer backend or geometry source is available."""


def linux_display_geometry() -> list[dict[str, Any]]:
    """Return active Linux displays in compositor logical coordinates."""
    raise LinuxPointerUnavailable("Linux display geometry backend not yet implemented (see FW-L2)")


def linux_app_at(point: tuple[float, float]) -> str:
    """Return the application covering logical ``point`` on Linux, or raise LookupError."""
    raise LookupError(f"Linux recipient hit test not yet implemented at {point[0]:g},{point[1]:g} (see FW-L6)")


def create_linux_poster() -> Any:
    """Create the appropriate Linux real-pointer poster for the active session."""
    raise LinuxPointerUnavailable("Linux real-pointer poster backend not yet implemented (see FW-L3/L4/L5)")
