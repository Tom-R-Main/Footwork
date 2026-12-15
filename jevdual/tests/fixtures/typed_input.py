"""A filmed bridge with simulated desktop geometry and a real isolated coordination reservation."""

from __future__ import annotations

from contextlib import asynccontextmanager

from jevdual import coordination
from jevdual.browser_driver import BrowserBridge, menu_from_semantic
from jevdual.effectors.base import BrowserReply
from jevdual.filmed import Filmed, FilmedRefusal
from jevdual.posture import ExecutionPolicy

URL = "https://example.invalid/edit"
PIN = {"pid": 42, "incarnation": 1.0, "profile": "/owned", "port": 9333, "target": "page-1"}
POINT = (110.0, 70.0)


class SimulatedTake(Filmed):
    profile = "natural"
    left = False
    covered = False

    async def approach(self, frame, label):
        self.check()
        self.gestures.append({"posted": 1})
        self.last_pointer = POINT

    async def pointer(self):
        return POINT

    async def held(self, at=None):
        self.check()
        assert at == POINT
        if self.left:
            self.end_take("pointer_moved_idle")
            raise FilmedRefusal("pointer_moved_idle", "The pointer moved.")


@asynccontextmanager
async def owned_take():
    registry = coordination.Coordinator()
    resources = ["desktop", "app:chrome"]
    async with registry.claim("fixture", resources) as initial:
        reservation = registry.reserve(initial, resources)
    try:
        async with registry.claim("fixture", resources, reservation=reservation) as claim:
            with coordination.activated(claim):
                yield claim
    finally:
        registry.revoke(reservation)


def make_bridge(ops, *, pin=PIN, url=URL, profile="natural", value="", role="textbox", backend=None):
    bridge = BrowserBridge(None, pin["pid"], 7, operations=ops, policy=ExecutionPolicy("exclusive_desktop"))
    bridge.target_pin = dict(pin)
    bridge.target_id = "cuatarget"
    bridge.tab_id = "tab"
    bridge.filmed = SimulatedTake((0, 0, 800, 600), (0, 0, 800, 600))
    bridge.filmed.profile = profile
    bridge.scene = lambda filmed, *a, **kw: "Covered" if filmed.covered else None
    bridge.last = menu_from_semantic({
        "snapshot": {"id": "snap", "complete": True},
        "page": {"url": url},
        "refs": [{"ref": "snap:1", "role": role, "name": "Note", "value": value, "frame": "main",
                  "actions": ["type"], "backend_node_id": backend}],
    })
    return bridge


def located(point, *, focused=True):
    block = {
        "available": True, "world": "isolated", "filmed_delivery": True, "focused": focused,
        "page_focused": True, "clipped": False, "visibility_state": "visible",
        "rect": {"x": 10, "y": 10, "width": 200, "height": 120},
        "viewport": {"width": 800, "height": 600, "scale": 1, "zoom": 1},
        "box_center": {"x": 110, "y": 70}, "cursor": "text", "hit": "target",
    }
    if point is not None:
        block["point"] = {"x": point[0], "y": point[1], "hit": "target", "cursor": "text"}
    return BrowserReply("ok", "", False, {"locate": block})


def ack(text):
    return BrowserReply(None, "typed", False, {"delivery": {"delivered_count": len(text), "mode": "background"}},
                        effect="unverifiable")
