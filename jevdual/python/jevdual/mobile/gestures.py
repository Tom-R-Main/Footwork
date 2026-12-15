"""Pure admission, one-contact planning and independent accessibility readback."""

from __future__ import annotations

import hmac
import json
import math
import re
from dataclasses import dataclass, field

from .driver import SCRATCH_APP, Refusal, require

ACTIONS = ("tap", "text", "swipe", "scroll")
EXPECT = ("appears", "checked", "unchecked", "selected", "unselected", "value", "label", "moved", "focused")
DIRECTIONS = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}
_ID = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.:/-]{0,191}")
_SENSITIVE = re.compile(r"password|passcode|securetext|one.?time|credit.?card|\b(pin|otp|cvv)\b", re.IGNORECASE)
_SYSTEM_DESCRIPTIONS = ("com.android.systemui:id/clock", "com.android.systemui:id/mobile_combo")
_ROTATIONS = ("portrait", "portrait-upside-down", "landscape-left", "landscape-right")
# agent-device 0.22.0 `gesture pan` takes an integer durationMs from 16 to 10000. Footwork admits a
# narrower, human-paced subset for scroll only. 450 is the default and the legacy literal.
PAN_DURATION_MS = {"minimum": 100, "maximum": 5000, "default": 450}
# Cross-axis position of a scroll or swipe within the granted panel, as a fraction of its extent.
# Vertical motion takes left/center/right and horizontal motion takes top/center/bottom.
LANES = {"left": 0.25, "top": 0.25, "center": 0.5, "right": 0.75, "bottom": 0.75}
_VERTICAL_LANES = ("left", "center", "right")
_HORIZONTAL_LANES = ("top", "center", "bottom")


def grants(options: list[str]) -> dict[str, list[str]]:
    out = {}
    for item in options:
        verb, _, target = item.partition("=")
        require(verb in (*ACTIONS, "read") and _ID.fullmatch(target), "invalid_grant")
        out.setdefault(target, []).append(verb)
    require(out and len(out) <= 64, "invalid_grant")
    return out


def _number(value) -> bool:
    return type(value) in (int, float) and 0 <= value <= 65536 and math.isfinite(value)


def _same_geometry(platform: str, a: tuple, b: tuple) -> bool:
    # A tree can round-trip the same iOS point measure as 759 and 759.0000000000001.
    return a == b or (platform == "ios" and
                      all(abs(x - y) <= 1e-6 for x, y in zip(a, b, strict=True)))


def _backend(data: dict) -> dict:
    android = data.get("androidSnapshot")
    if isinstance(android, dict) and android.get("backend") == "android-helper":
        result = {"backend": "android-helper"}
        version = android.get("helperVersion")
        if isinstance(version, str) and re.fullmatch(r"[0-9]{1,4}(?:\.[0-9]{1,4}){2}", version):
            result["helper_version"] = version
        return result
    name = data.get("snapshotQuality", {}).get("backend")
    return {"backend": name if name in ("tree", "queries", "private-ax", "android-helper") else "unreported"}


def _surface(app: str, platform: str, data: dict, viewport: dict) -> tuple:
    """Do not project coordinates across surfaces. Screenshot scale never rescales driver input."""
    for key in ("x", "y"):
        offset = viewport.get(key, 0)
        require(_number(offset) and offset == 0, "unsupported_viewport_origin")
    android = data.get("androidSnapshot", {})
    require(isinstance(android, dict) and (not android or platform == "android"), "wrong_device")
    if android:
        require(android.get("foregroundWindowPackage", app) == app, "wrong_app")
        require(android.get("rootPresent", True) is True and
                all(android.get(key, False) is False for key in
                    ("helperTruncated", "systemSurfaceOnly", "occlusionScanUnavailable")),
                "incomplete_snapshot")
        # Android accessibility window types 1 and 2 are the application and input method.
        # An unavailable root for either leaves the contact surface uncertain.
        missing = android.get("missingRootWindowTypes", [])
        require(isinstance(missing, list) and all(type(v) is int and v not in (1, 2) for v in missing),
                "incomplete_snapshot")
    rotation = data.get("displayRotation")
    require("displayRotation" not in data or rotation in _ROTATIONS, "unmeasured_viewport")
    facts = []
    for record, key in ((data, "captureScale"), (android, "pixelDensity")):
        if key in record:
            require(_number(record[key]) and record[key] > 0, "unmeasured_viewport")
        facts.append(record.get(key))
    return rotation, *facts


def _keyboard_scene(nodes: list[dict], children: list[dict], keyboard: dict, full: dict) -> list[dict]:
    """A visible, tree-bound keyboard may add one window above the local scratch app."""
    band = keyboard.get("frame")
    require(keyboard.get("treeBound") is True and isinstance(band, dict)
            and band.get("x") == 0 and band.get("width") == full["width"]
            and _number(band.get("y")) and _number(band.get("height"))
            and band["y"] > 0 and band["height"] > 0 and band["y"] + band["height"] <= full["height"],
            "keyboard_uncertain")
    y = band["y"]
    lower = dict(full, y=y, height=full["height"] - y)
    require(len(children) == 3 and [n.get("type") for n in children] == ["Window", "Other", "Other"]
            and [n.get("rect") for n in children] == [full, lower, full]
            and all(n.get("parentIndex") == 0 for n in children), "keyboard_uncertain")
    start = nodes.index(children[2])
    chrome = nodes[1:start]
    require(len(chrome) >= 5 and chrome[0] is children[0] and chrome[-1] is children[1]
            and chrome[1].get("type") == "Other" and chrome[1].get("rect") == full
            and chrome[1].get("parentIndex") == chrome[0].get("index"), "keyboard_uncertain")
    keys = [n for n in chrome if n.get("type") == "Keyboard"]
    require(len(keys) == 1 and keys[0].get("keyboardOwned") is True, "keyboard_uncertain")
    for n in chrome[2:]:
        r = n.get("rect")
        require((n.get("keyboardOwned") is True or n.get("type") in ("Other", "Button"))
                and isinstance(r, dict) and _number(r.get("y")) and r["y"] >= y
                and _number(r.get("height")) and r["y"] + r["height"] <= full["height"] + 0.01,
                "keyboard_uncertain")
    app_nodes = nodes[start:]
    focused = [n for n in app_nodes if n.get("focused") is True and _editable(n)]
    require(len(focused) == 1 and focused[0].get("identifier") == "project_name"
            and focused[0].get("hittable") is True, "focus_uncertain")
    r = focused[0].get("rect")
    require(isinstance(r, dict) and _number(r.get("y")) and _number(r.get("height"))
            and r["y"] + r["height"] <= y, "keyboard_obscures_target")
    return [nodes[0], *app_nodes]


def _check_ios_scene(app: str, data: dict, nodes: list[dict], size: dict, direct_ios: bool) -> list[dict]:
    """The iOS tree backend sometimes cannot classify presentation on the scratch app."""
    quality = data["snapshotQuality"]
    observation = data.get("observation", {})
    visibility = data.get("visibility", {})
    require(app == SCRATCH_APP and quality.get("backend") == "tree" and quality.get("state") == "healthy"
            and isinstance(observation, dict) and observation.get("mode") == "observe-only"
            and observation.get("activationPerformed") is False
            and observation.get("appState") == "runningForeground"
            and observation.get("appStateSource") == "xcuiapplication-state", "scene_uncertain")
    require(isinstance(visibility, dict) and isinstance(visibility.get("reasons", []), list)
            and all(r in ("scroll-hidden-above", "scroll-hidden-below")
                    for r in visibility.get("reasons", [])), "scene_uncertain")
    full = {"x": 0, "y": 0, "width": size["width"], "height": size["height"]}
    roots = [n for n in nodes if n.get("type") == "Application" or n.get("depth") == 0]
    require(len(roots) == 1 and roots[0].get("type") == "Application"
            and roots[0].get("enabled") is True and roots[0].get("rect") == full
            and roots[0] is nodes[0], "scene_uncertain")
    for n in nodes:
        require(n.get("bundleId", app) == app and not re.search(
            r"alert|popover|sheet|dialog|dimmingview|dropshadowview",
            str(n.get("type", "")) + " " + str(n.get("role", "")), re.IGNORECASE), "scene_uncertain")
    children = [n for n in nodes if n.get("depth") == 1]
    keyboard = data.get("keyboard", {})
    if keyboard.get("kind") == "visible":
        require(direct_ios, "keyboard_uncertain")
        nodes = _keyboard_scene(nodes, children, keyboard, full)
        children = [n for n in nodes if n.get("depth") == 1]
    else:
        require(keyboard.get("kind") == "absent", "keyboard_uncertain")
    require(len(children) == 1 and children[0].get("type") == "Other"
            and children[0].get("hittable") is True and children[0].get("enabled") is True
            and children[0].get("rect") == full, "scene_uncertain")
    require(not any("window" in str(n.get("type", "")).lower() for n in nodes), "scene_uncertain")
    return nodes


@dataclass(frozen=True)
class Screen:
    app: str
    platform: str
    activity: str
    epoch: int
    size: tuple[float, float]
    nodes: list[dict] = field(repr=False)
    keyboard: dict = field(repr=False)
    unknown_presentation: bool
    direct_ios: bool
    backend: dict
    surface: tuple

    @classmethod
    def parse(cls, app: str, platform: str, activity: str, data: dict, *, direct_ios: bool) -> Screen:
        size, nodes, epoch = data.get("viewport"), data.get("nodes"), data.get("refsGeneration")
        require(isinstance(size, dict) and all(_number(size.get(k)) and size[k] for k in ("width", "height")),
                "unmeasured_viewport")
        require(isinstance(nodes, list) and nodes and all(isinstance(n, dict) for n in nodes),
                "incomplete_snapshot")
        require(type(epoch) is int and epoch > 0, "unbound_generation")
        require(platform != "ios" or "presentedSurface" in data, "scene_uncertain")
        quality, keyboard = data.get("snapshotQuality", {}), data.get("keyboard", {})
        require(isinstance(quality, dict) and isinstance(keyboard, dict) and
                quality.get("state", "healthy") == "healthy" and not data.get("truncated") and
                not data.get("fallbackScreenshotPath") and not data.get("targetActivation") and
                not data.get("postGestureOutcome") and data.get("presentedSurface", "absent") in ("absent", "unknown"),
                "incomplete_snapshot")
        unknown = data.get("presentedSurface") == "unknown"
        if unknown:
            require("snapshotQuality" in data, "scene_uncertain")
            nodes = _check_ios_scene(app, data, nodes, size, direct_ios)
        return cls(app, platform, activity, epoch, (size["width"], size["height"]), nodes, keyboard, unknown,
                   direct_ios, _backend(data), _surface(app, platform, data, size))

    def fingerprint(self, key: bytes) -> str:
        # Do not retain any tree, label, typed text, placeholder or raw screenshot.
        nodes = self.nodes
        if self.platform == "android":
            # Preserve every other field including bounds, visibility and resource IDs.
            nodes = [
                {k: v for k, v in n.items() if k not in ("label", "contentDescription")}
                if n.get("systemBar") == "status" and n.get("bundleId") == "com.android.systemui"
                and n.get("identifier") in _SYSTEM_DESCRIPTIONS else n for n in self.nodes
            ]
        body = json.dumps([self.activity, self.size, nodes, self.keyboard, self.unknown_presentation,
                           self.backend, self.surface], sort_keys=True, allow_nan=False).encode()
        return hmac.digest(key, body, "sha256").hex()

    def node(self, target: str) -> dict:
        matches = [n for n in self.nodes if n.get("identifier") == target]
        require(matches, "missing_target")
        require(len(matches) == 1, "ambiguous_target")
        n = matches[0]
        require(n.get("bundleId", self.app) == self.app and not n.get("systemBar")
                and not n.get("keyboardOwned"), "foreign_target")
        require(n.get("visibleToUser", True) is True and not n.get("coveredBy")
                and not n.get("interactionBlocked"), "covered_target")
        require(n.get("password", False) is False and not _SENSITIVE.search(_description(n)),
                "sensitive_target")
        r = n.get("rect")
        require(isinstance(r, dict) and all(_number(r.get(k)) for k in ("x", "y", "width", "height"))
                and r["width"] and r["height"] and r["x"] + r["width"] <= self.size[0]
                and r["y"] + r["height"] <= self.size[1], "unmeasured_target")
        if self.keyboard:
            self._above_keyboard(r)
        return n

    def _above_keyboard(self, rect: dict) -> None:
        kb, (width, height) = self.keyboard, self.size
        kind = kb.get("kind")
        if kind in ("absent", "visibility-only"):
            require(kb.get("visible", False if kind == "absent" else None) is False and
                    kb.get("frame") is None, "keyboard_uncertain")
            return
        band = kb.get("frame")
        require(kind in ("visible", "derived") and kb.get("visible", True) is True and
                isinstance(band, dict) and all(_number(band.get(k)) for k in ("x", "y", "width", "height"))
                and band["width"] > 0 and band["height"] > 0 and band["x"] + band["width"] <= width
                and band["y"] + band["height"] <= height, "keyboard_uncertain")
        if kind == "derived":
            require(kb.get("treeBound") is True and kb.get("derivation") == "docked-tree"
                    and band["x"] == 0 and band["width"] == width, "keyboard_uncertain")
        # Only contacts wholly above the measured band are qualified, even for a floating keyboard.
        require(rect["y"] + rect["height"] <= band["y"], "keyboard_obscures_target")

    def controls(self, allowed: dict) -> list[dict]:
        result = []
        for identifier, verbs in allowed.items():
            try:
                node = self.node(identifier)
            except Refusal as exc:
                result.append({"id": identifier, "unavailable": str(exc)})
                continue
            rect = {k: node["rect"][k] for k in ("x", "y", "width", "height")}
            result.append({"id": identifier, "grants": verbs, "rect": rect})
        return result

    def check_contact(self, target: dict, x: float, y: float) -> None:
        """Reject known overlays and interactive descendants at a planned contact point."""
        for other in self.nodes:
            if other is target or other.get("visibleToUser") is False:
                continue
            r = other.get("rect")
            if not isinstance(r, dict) or not all(_number(r.get(k)) for k in ("x", "y", "width", "height")):
                continue
            if not (r["x"] <= x < r["x"] + r["width"] and r["y"] <= y < r["y"] + r["height"]):
                continue
            require(other.get("bundleId", self.app) == self.app and not other.get("systemBar")
                    and not other.get("keyboardOwned"), "foreign_contact")
            if other.get("enabled") is False or other.get("userInteractionEnabled") is False:
                continue
            kind = " ".join(str(other.get(k, "")) for k in ("kind", "type", "role"))
            require(not (other.get("clickable") or other.get("longClickable") or _editable(other)
                         or re.search(r"button|checkbox|switch|slider|stepper|link|picker", kind,
                                      re.IGNORECASE)), "actionable_contact")


def _text_input(n: dict) -> bool:
    editable = n.get("editable")
    if isinstance(editable, bool):
        return editable
    kind = " ".join(v for k in ("type", "role", "kind") if isinstance(v := n.get(k), str) and v)
    return bool(re.search(r"edittext|text.?field|search.?field|text.?area|xcuielementtypetextview", kind,
                          re.IGNORECASE))


def _description(n: dict) -> str:
    fields = ("type", "role", "kind", "identifier", "label", "placeholder", "contentDescription")
    if not _text_input(n):
        fields += ("text",)
    return " ".join(v for k in fields if isinstance(v := n.get(k), str) and v)


def _editable(n: dict) -> bool:
    return n.get("editable") is True or ("editable" not in n and
        bool(re.search(r"edittext|textfield", str(n.get("type", "")), re.IGNORECASE)))


def _anchors(screen: Screen, container: dict) -> dict:
    """Visible text children in this subtree only. Content is used in memory and never returned as proof."""
    panel = container["rect"]
    depth = container.get("depth")
    require(type(depth) is int and depth >= 0, "movement_unmeasured")
    points, seen = {}, set()
    for n in screen.nodes[screen.nodes.index(container) + 1:]:
        if type(n.get("depth")) is not int or n["depth"] <= depth:
            break
        if (n.get("password") or _text_input(n) or n.get("keyboardOwned") or n.get("systemBar")
                or n.get("bundleId", screen.app) != screen.app or n.get("coveredBy") or n.get("interactionBlocked")
                or n.get("visibleToUser", True) is not True or _SENSITIVE.search(_description(n))):
            continue
        label = n.get("label") or n.get("text")
        if not isinstance(label, str) or not label.strip():
            continue
        key = (str(n.get("type")), str(n.get("identifier")), label)
        if key in seen:
            points.pop(key, None)
            continue
        seen.add(key)
        r = n.get("rect")
        if not isinstance(r, dict) or not all(_number(r.get(k)) for k in ("x", "y", "width", "height")):
            continue
        if all(r[w] > 0 and panel[p] <= r[p] and r[p] + r[w] <= panel[p] + panel[w]
               for p, w in (("x", "width"), ("y", "height"))):
            points[key] = (r["x"], r["y"], r["width"], r["height"])
    return points


@dataclass(frozen=True)
class Request:
    action: str
    target: str
    direction: str | None = None
    observer: str | None = None
    predicate: str | None = None
    text: str | None = field(default=None, repr=False)
    distance_percent: int | None = None
    pan_duration_ms: int | None = None
    lane: str | None = None

    def validate(self, allowed: dict) -> None:
        require(self.action in ACTIONS and self.action in allowed.get(self.target, ()), "action_not_granted")
        if self.action in ("swipe", "scroll"):
            require(self.direction in DIRECTIONS, "direction_required")
            require(self.distance_percent is None or 10 <= self.distance_percent <= 50, "invalid_distance")
            vertical = DIRECTIONS[self.direction][0] == 0
            require(self.lane is None or self.lane in (_VERTICAL_LANES if vertical else _HORIZONTAL_LANES),
                    "invalid_lane")
        else:
            require(self.direction is None, "invalid_direction")
            require(self.distance_percent is None, "invalid_distance")
            require(self.lane is None, "invalid_lane")
        # Only the pan command carries a duration. A fifth swipe argument is retired upstream.
        require(self.pan_duration_ms is None or (
            self.action == "scroll" and type(self.pan_duration_ms) is int
            and PAN_DURATION_MS["minimum"] <= self.pan_duration_ms <= PAN_DURATION_MS["maximum"]),
            "invalid_pan_duration")
        if self.action == "text":
            require(self.observer is None and self.predicate is None, "text_requires_field_readback")
        elif self.predicate == "moved":
            require(self.action in ("scroll", "swipe") and self.observer == self.target,
                    "movement_requires_panel")
        elif self.predicate == "focused":
            require(self.action == "tap" and self.observer == self.target, "focus_requires_field")
        else:
            require(self.predicate in EXPECT and (self.observer == self.target or
                    "read" in allowed.get(self.observer, ())), "readback_not_granted")
        if self.action == "text" or self.predicate in ("value", "label"):
            require(self.text and len(self.text.encode()) <= 4096 and self.text.isprintable(), "invalid_text")
        else:
            require(self.text is None, "invalid_text")

    def satisfied(self, screen: Screen) -> bool:
        condition = self.predicate or "value"
        try:
            node = screen.node(self.observer or self.target)
        except Refusal as exc:
            if str(exc) == "missing_target" and condition == "appears":
                return False
            raise
        if condition == "appears":
            return True
        if condition == "focused":
            require(_editable(node), "focus_requires_field")
        if condition in ("value", "label"):
            if self.action == "text":
                require(_editable(node), "field_changed")
            if screen.platform == "ios" and condition == "value" and _editable(node):
                # XCTest can expose the placeholder as an empty field's accessibility value.
                require(node.get("placeholder") != self.text, "readback_unavailable")
            value = "" if condition == "value" and node.get("hintShowing") is True else node.get(condition)
            require(isinstance(value, str), "readback_unavailable")
            return value == self.text
        key = condition.removeprefix("un")
        require(type(node.get(key)) is bool, "readback_unavailable")
        return node[key] == (key == condition)

    def finger(self) -> tuple[int, int]:
        x, y = DIRECTIONS[self.direction]
        return (-x, -y) if self.action == "scroll" else (x, y)

    def displacement(self, before: Screen, after: Screen) -> dict:
        src, dst = before.node(self.target), after.node(self.target)
        old, new = _anchors(before, src), _anchors(after, dst)
        x, y = self.finger()
        positions, shifts = set(), []
        for key in old.keys() & new.keys():
            a, b = old[key], new[key]
            if not _same_geometry(before.platform, a[2:], b[2:]):
                continue  # clipped or resized
            dx, dy = b[0] - a[0], b[1] - a[1]
            shift = dx * x + dy * y
            if max(abs(dx), abs(dy)) <= 1:
                continue
            require(shift > 1 and abs(dx * y - dy * x) <= 1, "movement_mismatch")
            positions.add(a[0] if x else a[1])
            shifts.append(shift)
        require(len(positions) >= 2 and max(shifts) - min(shifts) <= 1, "movement_unmeasured")
        movement = round(sum(shifts) / len(shifts), 3)
        return {"basis": "visible_content_displacement", "dx": x * movement, "dy": y * movement,
                "anchors": len(positions)}

    def readback(self, before: Screen, after: Screen, details: dict) -> bool:
        """False permits another observation only when the expected value is still unchanged."""
        # The direct scratch runner may first name its tree backend when focus opens
        # the verified keyboard scene. A previously reported backend cannot change.
        focus_tree = (
            before.direct_ios and before.platform == "ios" and before.app == SCRATCH_APP
            and self.action == "tap" and self.predicate == "focused" and self.target == "project_name"
            and before.backend == {"backend": "unreported"} and before.keyboard.get("kind") == "absent"
            and after.backend == {"backend": "tree"} and after.unknown_presentation
            and after.keyboard.get("kind") == "visible"
        )
        require(after.activity == before.activity and after.size == before.size
                and (after.backend == before.backend or focus_tree) and after.surface == before.surface,
                "readback_scope_changed")
        identifier = self.observer or self.target
        if self.predicate == "appears":
            if self.satisfied(after):
                return True
            identifier = self.target
        old, new = before.node(identifier), after.node(identifier)
        require(all(old.get(k) == new.get(k) for k in ("type", "role", "kind", "bundleId", "pid")),
                "readback_scope_changed")
        if self.predicate == "moved":
            fields = ("x", "y", "width", "height")
            require(_same_geometry(before.platform, tuple(old["rect"][k] for k in fields),
                                   tuple(new["rect"][k] for k in fields)), "panel_changed")
            if _anchors(before, old) == _anchors(after, new):
                return False
            details["measurement"] = self.displacement(before, after)
            return True
        if self.predicate != "appears" and self.satisfied(after):
            return True
        require(all(old.get(k) == new.get(k) for k in
                    ("rect", "value", "label", "checked", "selected", "focused", "hintShowing")),
                "readback_mismatch")
        return False

    def plan(self, screen: Screen) -> tuple[str, ...]:
        from jevdual.arbiter import ArbiterPolicy, destructive_match

        require(screen.keyboard, "keyboard_uncertain")
        n = screen.node(self.target)
        if screen.unknown_presentation:
            require(n.get("hittable") is True, "unconfirmed_hit")
        require(n.get("enabled") is True and n.get("userInteractionEnabled", True) is True and
                n.get("hittable", True) is True, "disabled_target")
        require(not destructive_match(_description(n), screen.app, ArbiterPolicy.from_toml()),
                "destructive_target")
        if self.predicate == "moved":
            require(len(_anchors(screen, n)) >= 2, "movement_unmeasured")
        elif self.predicate == "focused" and "focused" not in n:
            # The scratch runner may omit false. Qualify a new positive observation, never
            # infer an earlier negative just from omission or from a hardware keyboard.
            require(screen.direct_ios and self.target == "project_name" and n.get("editable") is True
                    and n.get("hittable") is True and screen.keyboard.get("kind") == "absent"
                    and screen.keyboard.get("treeBound") is True, "focus_uncertain")
        else:
            require(not self.satisfied(screen), "already_satisfied")
        if self.action in ("text", "tap"):
            r = n["rect"]
            screen.check_contact(n, r["x"] + r["width"] / 2, r["y"] + r["height"] / 2)
            ref = n.get("ref")
            require(isinstance(ref, str) and re.fullmatch(r"@?e\d+", ref) and
                    sum(str(other.get("ref")).removeprefix("@") == ref.removeprefix("@")
                        for other in screen.nodes) == 1, "ambiguous_ref")
            pin = f"@{ref.removeprefix('@')}-s{screen.epoch}"
            if self.action == "text":
                return "fill", pin, "--text-stdin"
            require(n.get("clickable") is True or n.get("hittable") is True, "not_tappable")
            return "press", pin

        # agent-device's global scroll command can select another pane. Keep the whole
        # contact inside the granted container via a one-finger, measured pan instead.
        require(screen.keyboard.get("kind") == "absent" or (screen.keyboard.get("kind") == "visibility-only"
                and screen.keyboard.get("visible") is False), "keyboard_uncertain")
        if self.action == "scroll":
            require(n.get("scrollable") is True or ("scrollable" not in n and
                    re.search(r"scrollview|table|collectionview", str(n.get("type", "")), re.IGNORECASE)),
                    "not_scrollable")
        dx, dy = self.finger()
        r = n["rect"]
        # An explicit lane only moves the cross-axis position. Nothing searches for a clear lane.
        across = LANES[self.lane or "center"]
        x = r["x"] + r["width"] * (across if dx == 0 else 0.5)
        y = r["y"] + r["height"] * (across if dy == 0 else 0.5)
        ax, ay = dx * r["width"] / 4, dy * r["height"] / 4
        # Keep the admitted start fixed at one quarter from the near edge. Shorter
        # contacts reduce commanded travel only, independent of application inertia.
        end = (self.distance_percent or 50) / 25 - 1
        x1, y1, x2, y2 = round(x - ax), round(y - ay), round(x + ax * end), round(y + ay * end)
        require(min(r["width"], r["height"]) >= 32 and
                all(0.05 * w < v < 0.95 * w for v, w in zip((x1, y1, x2, y2), screen.size * 2)),
                "unsafe_path")
        screen.check_contact(n, x1, y1)
        if self.action == "scroll":
            duration = self.pan_duration_ms or PAN_DURATION_MS["default"]
            return "gesture", "pan", str(x1), str(y1), str(x2 - x1), str(y2 - y1), str(duration)
        return "swipe", str(x1), str(y1), str(x2), str(y2)
