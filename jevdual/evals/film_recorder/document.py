"""Off-camera keyboard preparation, scoped to the single registered scratch document."""
from __future__ import annotations

import asyncio
import json
import os
import time

from .scope import require


def _document(state, url):
    from jevdual import ax

    window = ax.window_element(state.pid, state.window_id)
    require(window is not None and ax.is_main(window) is True
            and ax.focused_window_id(state.pid) == state.window_id, "setup_window_changed")
    pending = [(window, 0)]
    pages = []
    # Bound the Chrome UI walk. Never enter page content, a field, or a second window.
    budget = 512
    while pending:
        node, level = pending.pop()
        role = ax._attr(node, "AXRole")
        require(role and (not level or role not in ("AXWindow", "AXSheet", "AXDialog")), "setup_surface_changed")
        if role == "AXWebArea":
            pages.append(node)
            continue
        children = ax._attr(node, "AXChildren") or ()
        budget -= len(children)
        require(budget >= 0 and (not children or level < 16), "setup_surface_unbounded")
        pending.extend((child, level + 1) for child in children)
    require(len(pages) == 1, "setup_page_ambiguous")
    area = pages[0]
    address = ax._attr(area, "AXURL")
    if not isinstance(address, str):
        absolute = getattr(address, "absoluteString", None)
        address = absolute() if callable(absolute) else None
    require(address and str(address) == url, "setup_page_changed")
    return area


async def focus_document(state, guard, receipt, check_cancelled):
    from ApplicationServices import AXUIElementIsAttributeSettable, AXUIElementSetAttributeValue
    from jevdual import ax
    from jevdual.coordination import checkpoint

    def note(event):
        receipt.write(json.dumps({"kind": event}) + "\n")
        receipt.flush()
        os.fsync(receipt.fileno())

    def validate():
        check_cancelled()
        checkpoint()
        guard.check_preparing()
        require(ax.same_element(area, _document(state, guard.url)), "setup_page_changed")

    area = _document(state, guard.url)
    if ax.focused_element_matches(state.pid, state.window_id, area):
        validate()
        note("document_already_focused")
        return
    error, writable = AXUIElementIsAttributeSettable(area, "AXFocused", None)
    require(not error and writable, "setup_focus_unavailable")
    note("document_focus_pending")
    validate()
    checkpoint()
    require(AXUIElementSetAttributeValue(area, "AXFocused", True) == 0, "setup_focus_refused")
    deadline = time.monotonic() + 0.5
    while not ax.focused_element_matches(state.pid, state.window_id, area):
        check_cancelled()
        checkpoint()
        require(time.monotonic() < deadline, "setup_focus_unconfirmed")
        await asyncio.sleep(0.02)
    validate()
    note("document_focused")
