"""Wheel input for a filmed, owned Chrome tab.

The command moves the real pointer. Its holder owns the page connection and
the input. Before the approach, probe the scroll recipient without input. After
the approach, require the same page generation, scroll node, offsets and bounds.
A wheel acknowledgement is only an input acknowledgement. Measure the movement.
"""

from __future__ import annotations

import asyncio
import itertools
import math
import sys
from collections.abc import Callable
from typing import Any

from . import browser_target, performance
from .coordination import CoordinationError
from .effectors.base import BrowserRefusal, BrowserReply
from .effectors.cdp.transport import CdpClosed, CdpConnection
from .effectors.typed_input import _browser_url as _endpoint
from .effectors.typed_input import close_reader
from .filmed import Filmed, FilmedRefusal, browser_scene_change
from .pointer_trace import CLOCK, uptime_raw_ns

# Relative wheel deltas and the shortest interval between their starts. Landing
# and ownership checks can extend an interval. No catch-up after a slow frame.
_PROFILES = {
    name: (p.scroll.weights, p.scroll.interval_s)
    for name, p in performance.PROFILES.items() if p.scroll is not None
}
MAX_PX = 1200


def _steps(profile: str, amount: int) -> list[int]:
    weights, _ = _PROFILES[profile]
    ends = [round(amount * sum(weights[:i]) / sum(weights)) for i in range(len(weights) + 1)]
    return [b - a for a, b in itertools.pairwise(ends) if b > a]


def _valid_scene_rect(rect: Any) -> bool:
    return (isinstance(rect, list) and len(rect) == 4
            and all(type(v) in (int, float) and math.isfinite(v) for v in rect)
            and rect[2] > 0 and rect[3] > 0)


def _contains_anchor(binding: dict, rect: tuple[float, float, float, float]) -> bool:
    # A container's centre can land on a different, smaller scroller inside it.
    # A wheel for that outer container must not be redirected to the inner one.
    geometry = binding.get("geometry")
    if not isinstance(geometry, list) or not _valid_scene_rect(geometry[2:6]):
        return False
    x, y, width, height = rect
    left, top, w, h = geometry[2:6]
    return (x >= left - .5 and y >= top - .5
            and x + width <= left + w + .5 and y + height <= top + h + .5)


# This runs in a CDP isolated world in the main frame, with no caller-supplied
# JavaScript. Keep an actual reference to the scroller throughout the burst.
# The pointer stays still while rows pass underneath it. Never bubble from a
# nested panel at its limit to a different panel or to the page.
_BIND = r"""function(x, y, horizontal, viewport, url) {
  const root = document.scrollingElement;
  const parent = e => e.assignedSlot || e.parentElement || e.getRootNode().host;
  function hitTest() {
    let hit = document.elementFromPoint(x, y);
    for (let i = 0; hit && hit.shadowRoot && i < 16; ++i) {
      const inner = hit.shadowRoot.elementFromPoint(x, y);
      if (!inner || inner === hit) return null;
      hit = inner;
    }
    return hit;
  }
  function recipient(hit) {
    if (!root || root !== document.scrollingElement || !document.hasFocus() ||
        document.visibilityState !== 'visible' || document.URL !== url ||
        visualViewport.scale !== 1) return null;
    for (let i = 0, e = hit; e && i < 80; ++i, e = parent(e)) {
      if (e.matches('input,textarea,select,option,iframe,frame,object,embed,canvas,video,' +
                    '[role="spinbutton"],[role="slider"],[role="textbox"],[role="combobox"]') ||
          e.isContentEditable) return null;
      const css = getComputedStyle(e);
      if (css.cursor === 'none' || css.cursor.includes('url(') || css.transform !== 'none' ||
          css.opacity === '0' || css.visibility !== 'visible') return null;
      const canScroll = horizontal ?
        e.scrollWidth > e.clientWidth && ['auto','scroll'].includes(css.overflowX) :
        e.scrollHeight > e.clientHeight && ['auto','scroll'].includes(css.overflowY);
      if (e === root || canScroll) return viewport && e !== root ? null : e;
      if (css.position === 'fixed' || css.position === 'sticky') return null;
    }
    return null;
  }
  const anchor = hitTest(), scroller = recipient(anchor);
  if (!scroller) return null;
  return {scroller, anchor, read(first) {
    const hit = hitTest();
    if (!scroller.isConnected || !anchor.isConnected ||
        (first && hit !== anchor) || recipient(hit) !== scroller) return null;
    const s = scroller, r = s.getBoundingClientRect();
    const bounds = s === root ? [0, 0, innerWidth, innerHeight] : [r.x, r.y, r.width, r.height];
    const pos = horizontal ? s.scrollLeft : s.scrollTop;
    const limit = horizontal ? s.scrollWidth - s.clientWidth : s.scrollHeight - s.clientHeight;
    if (pos < 0 || pos > limit || (horizontal && getComputedStyle(s).direction === 'rtl')) return null;
    const geometry = [innerWidth, innerHeight, ...bounds, s.clientWidth, s.clientHeight,
                      horizontal ? s.scrollTop : s.scrollLeft, limit];
    if (s !== root) geometry.push(scrollX, scrollY);
    return {pos, limit, geometry, viewport: s === root};
  }};
}"""


class _Stop(Exception):
    """A known reason to stop. Dispatch evidence comes from the event ledger."""


async def _bind(conn: CdpConnection, pin: dict, url: str, point: list, horizontal: bool, viewport: bool):
    info = await conn.send("SystemInfo.getProcessInfo", timeout=2)
    if [p["id"] for p in info["processInfo"] if p["type"] == "browser"] != [pin["pid"]]:
        raise _Stop("target_changed")
    attached = await conn.send("Target.attachToTarget", {"targetId": pin["target"], "flatten": True}, timeout=2)

    async def send(method, params=None):
        return await conn.send(method, params, session_id=attached["sessionId"], timeout=2)

    frame = (await send("Page.getFrameTree"))["frameTree"]["frame"]
    if not frame.get("loaderId"):
        raise _Stop("target_changed")
    world = await send("Page.createIsolatedWorld", {"frameId": frame["id"], "worldName": "footwork-wheel"})
    result = await send("Runtime.callFunctionOn", {
        "executionContextId": world["executionContextId"], "functionDeclaration": _BIND,
        "arguments": [{"value": v} for v in (*point, horizontal, viewport, url)],
    })
    obj = result["result"].get("objectId")
    if not obj or result.get("exceptionDetails"):
        raise _Stop("wheel_recipient_unsafe")

    async def call(method, by_value):
        out = await send("Runtime.callFunctionOn", {
            "objectId": obj, "functionDeclaration": "function(){return this." + method + "}",
            "returnByValue": by_value,
        })
        if out.get("exceptionDetails"):
            raise _Stop("target_changed")
        return out["result"]

    async def node_id(field):
        node = await call(field, False)
        backend = (await send("DOM.describeNode", {"objectId": node["objectId"]}))["node"]["backendNodeId"]
        if type(backend) is not int or backend <= 0:
            raise _Stop("wheel_recipient_unsafe")
        return backend

    backend, anchor = await node_id("scroller"), await node_id("anchor")

    async def measure(*, first=False):
        view = (await send("Page.getLayoutMetrics"))["cssVisualViewport"]
        if view.get("zoom") != 1 or view.get("scale") != 1:
            raise _Stop("wheel_scale_changed")
        measurement = (await call("read(true)" if first else "read(false)", True)).get("value")
        if not measurement:
            raise _Stop("wheel_recipient_unsafe")
        return {**measurement, "loader": frame["loaderId"], "backend": backend, "anchor": anchor}

    return send, measure


def _check_scene(identity: dict, scene: Filmed, url: str, point: list, *,
                 delivered: bool = False, hold: bool = True) -> None:
    at = scene.viewport(*point)
    if browser_scene_change(identity["chrome_pid"], identity["window_id"], scene, url, at,
                            delivered=delivered):
        raise _Stop("scene_changed")
    if hold:
        scene._hold(at)


def _refusal(code: str, timeline: dict) -> BrowserReply:
    events = timeline["events"]
    if events:
        acknowledged = any(e.get("ack_ns") is not None for e in events)
        timeline.update(outcome="partial" if acknowledged else "unknown", reason=code)
        delivery = True if acknowledged else None
        message = "wheel input interrupted; inspect the current panel before continuing"
    else:
        timeline.update(outcome="refused", reason=code)
        delivery = False
        message = "wheel recipient or scene unavailable; no wheel input sent"
    return BrowserReply("refused", message, True, {"wheel_timeline": timeline},
                        BrowserRefusal(code, message, {"delivery": "unknown" if events else "not_sent",
                                                      "retryable": False}), dispatched=delivery, route="cdp")


async def wheel_request(identity: dict, args: dict, check_owner: Callable[[], bool], *,
                        client_check: Callable[[], str | None] | None = None) -> BrowserReply:
    """Holder-only. The first request probes, the second dispatches under the same binding."""
    pin, url, point = args["pin"], args["url"], args["point"]
    direction, amount, profile = args["direction"], args["amount"], args["profile"]
    expected, viewport = args["expected"], args["viewport"]
    timeline = {"schema": "footwork.wheel/1", "clock": CLOCK, "timestamp_unit": "ns",
                "capture_verified": False, "events": []}
    events = timeline["events"]
    conn = None
    try:
        if (not isinstance(pin, dict) or not isinstance(url, str) or not url
                or direction not in ("up", "down", "left", "right")
                or type(amount) is not int or not 1 <= amount <= MAX_PX or profile not in _PROFILES
                or type(viewport) is not bool or not isinstance(point, list) or len(point) != 2
                or any(type(v) not in (float, int) or not math.isfinite(v) for v in point)
                or not _valid_scene_rect(args["window"]) or not _valid_scene_rect(args["content"])
                or not all(0 <= v < bound for v, bound in zip(point, args["content"][2:], strict=True))
                or pin.get("pid") != identity["chrome_pid"] or pin.get("port") != identity["port"]
                or repr(pin.get("incarnation")) != identity["chrome_incarnation"]):
            raise _Stop("wheel_request_invalid")
        timeline.update(profile=profile, direction=direction, requested_px=amount, point_css=point)
        linux = sys.platform == "linux"
        if linux:
            from .linux_delivery import valid_scene

            if not valid_scene(args.get("linux_scene"), browser=True):
                raise _Stop("linux_scene_unavailable")
        elif "linux_scene" in args:
            raise _Stop("wheel_request_invalid")
        scene = Filmed(window=tuple(args["window"]), content=tuple(args["content"]),
                       linux_scene=args.get("linux_scene"))
        if linux:
            if not check_owner():
                raise _Stop("ownership_revoked")
            # The probe precedes the pointer approach. Check the planned point's owner
            # without claiming the pointer has already arrived.
            await asyncio.to_thread(_check_scene, identity, scene, url, point, hold=False)
        try:
            await browser_target.resolve(identity["chrome_pid"], url=url, expected=pin)
        except CoordinationError as exc:
            raise _Stop("target_changed") from exc
        conn = await CdpConnection.open(await asyncio.to_thread(_endpoint, pin["port"]), timeout=2)
        horizontal = direction in ("left", "right")
        sign = -1 if direction in ("up", "left") else 1
        send, measure = await _bind(conn, pin, url, point, horizontal, viewport)
        before = await measure(first=True)
        if any(abs(a - b) > 1 for a, b in zip(scene.content[2:], before["geometry"][:2], strict=True)):
            raise _Stop("wheel_scale_changed")
        remaining = before["limit"] - before["pos"] if sign > 0 else before["pos"]
        if remaining < 1:
            raise _Stop("wheel_boundary")
        if expected is None:
            return BrowserReply("ok", "wheel recipient measured", False, {"binding": before}, dispatched=False)
        if before != expected:
            raise _Stop("wheel_recipient_changed")
        timeline.update(viewport=before["viewport"], scroller_css=before["geometry"][2:6])
        planned = min(amount, int(remaining))
        deadline = asyncio.get_running_loop().time() + 10
        for pixels in _steps(profile, planned):
            if asyncio.get_running_loop().time() > deadline:
                raise _Stop("wheel_timeout")
            if client_check is not None and (code := await asyncio.to_thread(client_check)):
                raise _Stop(code)
            await asyncio.to_thread(_check_scene, identity, scene, url, point)
            if "private_grant" in pin:
                try:
                    await browser_target.resolve(identity["chrome_pid"], url=url, expected=pin)
                except CoordinationError as exc:
                    raise _Stop("private_browser_revoked") from exc
            if await measure(first=not events) != before:
                raise _Stop("wheel_recipient_changed")
            if not check_owner():
                raise _Stop("ownership_revoked")
            if asyncio.get_running_loop().time() > deadline:
                raise _Stop("wheel_timeout")
            delta = sign * pixels
            event = {"t_ns": uptime_raw_ns(), "delta_px": delta, "before_px": before["pos"]}
            events.append(event)
            try:
                await send("Input.dispatchMouseEvent", {"type": "mouseWheel", "x": point[0], "y": point[1],
                                                        "deltaX": delta if horizontal else 0,
                                                        "deltaY": 0 if horizontal else delta})
            except CdpClosed:
                # The transport was closed before admitting this command.
                events.pop()
                raise
            event["ack_ns"] = uptime_raw_ns()
            if linux:
                await asyncio.to_thread(_check_scene, identity, scene, url, point, delivered=True)
                if not check_owner():
                    raise _Stop("ownership_revoked")
            # Chrome can acknowledge before the compositor applies the wheel.
            # Wait for this exact increment. Never "correct" an unobserved send.
            for _ in range(24):
                after = await measure()
                if after != {**before, "pos": after["pos"]}:
                    raise _Stop("wheel_recipient_changed")
                moved = after["pos"] - before["pos"]
                if moved == delta:
                    break
                if moved:
                    raise _Stop("wheel_unexpected_motion")
                await asyncio.sleep(.012)
            else:
                raise _Stop("wheel_motion_unobserved")
            event.update(after_px=after["pos"], measured_ns=uptime_raw_ns())
            before = after
            await asyncio.sleep(max(0, _PROFILES[profile][1] - (uptime_raw_ns() - event["t_ns"]) / 1e9))
        if await measure() != before:
            raise _Stop("wheel_recipient_changed")
        await asyncio.to_thread(_check_scene, identity, scene, url, point)
        if linux and not check_owner():
            raise _Stop("ownership_revoked")
        timeline.update(outcome="complete" if planned == amount else "boundary", moved_px=sign * planned)
        summary = f"observed the bound scroll container move {planned} CSS px {direction}"
        return BrowserReply("ok", summary, False, {"wheel_timeline": timeline}, dispatched=True,
                            effect="confirmed", route="cdp", evidence=(summary,))
    except _Stop as exc:
        return _refusal(str(exc), timeline)
    except FilmedRefusal as exc:
        return _refusal(exc.code, timeline)
    except Exception:  # noqa: BLE001 - never retry ambiguous transport failures.
        return _refusal("browser_delivery_unknown" if events else "wheel_unavailable", timeline)
    finally:
        if conn is not None:
            await close_reader(conn)


async def preflight_scroll(bridge: Any, nm: Any, target: int | None = -1, text: str | None = None):
    """Read the proposed recipient. A ready observation cannot authorize a later send."""
    if target is None:
        target = -1
    candidate, ref, refused = bridge._validate_target(nm, "scroll", target)
    if refused is not None:
        return refused
    label = candidate.label if candidate is not None else "viewport"
    return await filmed_scroll(bridge, nm.menu.url, target, ref, label, bridge._parse_scroll(text),
                               probe_only=True)


async def filmed_scroll(bridge: Any, url: str, target: int, ref: str | None, label: str,
                        parsed: tuple[str, int] | None, *, probe_only: bool = False):
    """Place the pointer on a visible anchor, then wheel only its measured container."""
    from .browser_driver import BrowserEffect

    film = bridge.filmed
    if getattr(film, "profile", "legacy") == "legacy":
        return BrowserEffect("scroll", target, label, "refused", dispatched=False,
                             error_code="filmed_scroll_unsupported", summary="select a filmed performance profile")
    initial = len(film.gestures)

    def refuse(code, reason):
        effect = BrowserEffect("scroll", target, label, "refused", dispatched=False,
                               error_code=code, summary=reason)
        moved = bridge._posted(initial)
        if moved:
            bridge.last = bridge._last_typed = None
        return bridge._after_approach(effect, moved)

    if not parsed or not 1 <= parsed[1] <= MAX_PX or film.profile not in _PROFILES:
        return refuse("wheel_request_invalid", "use a supported profile and 1–1200 CSS pixels")
    wheel = getattr(bridge.operations, "filmed_wheel", None)
    if not callable(wheel) or not bridge.target_pin or bridge.policy.mode != "exclusive_desktop":
        return refuse("wheel_unavailable", "start a fresh filmed session with the browser holder")
    if denial := bridge.policy.permits("desktop", why="filmed wheel"):
        return refuse(denial.code, denial.reason)
    try:
        film.check()
        try:
            await bridge._validate_pin(url)
        except (OSError, ValueError, CoordinationError):
            return refuse("target_changed", "could not confirm the original Chrome process and page")
        await bridge._scene(url)
        if ref is None:
            # Viewport input must reach the document at this point. A panel,
            # floating overlay or editable here is a refusal, never a guess.
            x, y = (v / 2 for v in film.content[2:])
        else:
            rect, why, _ = await bridge._locate(ref)
            if rect is None:
                return refuse("target_unlocated", why)
            x, y = rect[0] + rect[2] / 2, rect[1] + rect[3] / 2
        request = {"pin": bridge.target_pin, "url": url, "window": list(film.window),
                   "content": list(film.content), "direction": parsed[0], "amount": parsed[1],
                   "profile": film.profile, "viewport": ref is None}
        if sys.platform == "linux":
            request["linux_scene"] = film.linux_scene
        probe = await wheel(**request, point=[x, y], expected=None)
        expected = probe.payload.get("binding")
        if probe.refused or not isinstance(expected, dict):
            code = probe.refusal.code if probe.refusal else "wheel_unavailable"
            effect = refuse(code, probe.text or "could not verify the scroll recipient")
            effect.wheel_timeline = probe.payload.get("wheel_timeline")
            return effect
        if ref is not None and not _contains_anchor(expected, rect):
            return refuse("wheel_recipient_unsafe", "the scroll recipient does not contain the whole target")
        screen = film.viewport(x, y)
        await bridge._scene(url, screen)
        if probe_only:
            return BrowserEffect("scroll", target, label, "ready", dispatched=False,
                                 summary="the visible scroll recipient has room in the requested direction")
        # An anchored scroll has an admitted control. A viewport point has no measured bounds.
        frame = ((*film.viewport(*rect[:2]), *rect[2:]) if ref is not None
                 else (screen[0] - .5, screen[1] - .5, 1, 1))
        await film.approach(frame, label)
        here = await film.pointer()
        point = (here[0] - film.content[0], here[1] - film.content[1])
        if math.dist(point, (x, y)) > 1:
            return refuse("target_moved", "the pointer missed the measured wheel point")
        if ref is not None:
            current, why, _ = await bridge._locate(ref, point)
            if current != rect:
                return refuse("target_moved", why or "the wheel anchor moved")
        await bridge._scene(url, here)
        await film.held(here)
    except FilmedRefusal as exc:
        return refuse(exc.code, exc.reason)
    bridge.last = bridge._last_typed = None
    reply = await wheel(**request, point=list(point), expected=expected)
    timeline = reply.payload.get("wheel_timeline")
    if reply.refused:
        code = reply.refusal.code if reply.refusal else "wheel_unavailable"
        if code == "pointer_moved_idle" or (sys.platform == "linux" and (
                reply.dispatched is not False or code in {"ownership_revoked", "scene_changed", "linux_scene_unavailable"})):
            film.end_take(code)
        if reply.dispatched is False:
            effect = refuse(code, reply.text)
            effect.wheel_timeline = timeline
            return effect
        if not timeline:
            # The holder may have delivered the burst before the reply was lost.
            timeline = {"schema": "footwork.wheel/1", "clock": CLOCK, "timestamp_unit": "ns",
                        "profile": film.profile, "direction": parsed[0], "requested_px": parsed[1],
                        "point_css": list(point), "events": None, "outcome": "unknown", "capture_verified": False}
        return BrowserEffect("scroll", target, label, "unverifiable", summary=reply.text, error_code=code,
                             dispatched=reply.dispatched, delivery="unknown", retryable=False,
                             wheel_timeline=timeline)
    effect = bridge._effect(reply, "scroll", target, label)
    effect.wheel_timeline = timeline
    return await bridge._after_delivery(effect, here, url)
