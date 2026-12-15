"""Postcondition readers: exact structured text and viewport coordinates.

Both return one of three statuses: ``confirmed``, ``mismatch`` (read, and not as expected) or
``unreadable`` (the observation cannot say). Neither consults pointer position or movement.
Outputs carry counts and categories, never the observed or expected text.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

#: the browser route clips field values at this length (docs/repo-learning/app-adaptation/REPORT.md)
BROWSER_VALUE_CLIP = 200


def _lines(text: str) -> list[str]:
    return text.split("\n")


def _blank(lines: list[str]) -> int:
    return sum(1 for line in lines if line == "")


def verify_structured_text(expected: str, candidate: dict[str, Any] | None, *, mode: str,
                           normalized: bool = False) -> dict[str, Any]:
    """Compare a field's read-back value with the text a recipe typed, line for line.

    Only CRLF/CR are normalized to LF (recorded in the result). No stripping: a lost trailing
    newline, blank line or space is a mismatch with a named category.
    """
    norm = ["crlf_to_lf"]
    want = expected.replace("\r\n", "\n").replace("\r", "\n")
    base: dict[str, Any] = {"kind": "structured_text_exact", "normalization": norm,
                            "expected_lines": len(_lines(want)), "expected_blank_lines": _blank(_lines(want)),
                            "expected_chars": len(want)}
    if candidate is None:
        return {**base, "status": "unreadable", "reason": "target_missing"}
    value = candidate.get("value")
    if candidate.get("value_truncated") is True:
        return {**base, "status": "unreadable", "reason": "value_truncated"}
    if not isinstance(value, str):
        return {**base, "status": "unreadable", "reason": "value_not_observed"}
    have = value.replace("\r\n", "\n").replace("\r", "\n")
    if mode == "browser" and len(have) == BROWSER_VALUE_CLIP and len(want) > BROWSER_VALUE_CLIP \
            and want.startswith(have):
        return {**base, "status": "unreadable", "reason": "value_clipped_by_route"}
    if normalized:
        return {**base, "status": "unreadable", "reason": "value_normalized_by_route"}
    hl, wl = _lines(have), _lines(want)
    out = {**base, "observed_lines": len(hl), "observed_blank_lines": _blank(hl), "observed_chars": len(have)}
    if have == want:
        return {**out, "status": "confirmed"}
    first = next((i for i, (a, b) in enumerate(zip(hl, wl)) if a != b), min(len(hl), len(wl)))
    if [line for line in hl if line] == [line for line in wl if line] and _blank(hl) < _blank(wl):
        category = "blank_lines_lost"
    elif have == want.strip() or have == want.rstrip("\n") or have.strip() == want.strip():
        category = "outer_whitespace_changed"
    elif want.startswith(have):
        category = "truncated"
    elif [line.strip() for line in hl] == [line.strip() for line in wl]:
        category = "line_whitespace_changed"
    else:
        category = "content_differs"
    return {**out, "status": "mismatch", "category": category, "first_difference_line": first + 1}


@dataclass(frozen=True)
class Viewport:
    lat: float
    lon: float
    zoom: float | None

    def as_dict(self) -> dict[str, Any]:
        return {"lat": self.lat, "lon": self.lon, "zoom": self.zoom}


_NUM = r"(-?\d{1,3}(?:\.\d+)?)"
_AT = re.compile(r"@" + _NUM + r"," + _NUM + r",(\d{1,2}(?:\.\d+)?)z")
_HASH = re.compile(r"(?:^|[#&])map=(\d{1,2}(?:\.\d+)?)/" + _NUM + r"/" + _NUM + r"(?:$|&)")
_TEXT_LL = re.compile(_NUM + r"\s*°?\s*,\s*" + _NUM)
_TEXT_ZOOM = re.compile(r"zoom\s*[:=]?\s*(\d{1,2}(?:\.\d+)?)", re.IGNORECASE)


def _valid(lat: float, lon: float, zoom: float | None) -> Viewport | None:
    if not (math.isfinite(lat) and math.isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    if zoom is not None and not (math.isfinite(zoom) and 0 <= zoom <= 30):
        return None
    return Viewport(lat, lon, zoom)


def parse_viewport(text: str | None, fmt: str) -> Viewport | None:
    """Coordinates from a URL or readout text in one declared format; ``None`` when unreadable."""
    if not isinstance(text, str) or not text:
        return None
    if fmt == "at_lat_lon_zoom":
        m = _AT.search(urlsplit(text).path if "://" in text else text)
        return _valid(float(m[1]), float(m[2]), float(m[3])) if m else None
    if fmt == "hash_zoom_lat_lon":
        fragment = urlsplit(text).fragment if "://" in text else text.lstrip("#")
        # A second viewport, even a malformed one, makes the page claim ambiguous.
        if len(re.findall(r"(?:^|[#&])map=", fragment)) != 1:
            return None
        m = _HASH.search(fragment)
        return _valid(float(m[2]), float(m[3]), float(m[1])) if m else None
    if fmt == "text_lat_lon_zoom":
        pairs = _TEXT_LL.findall(text)
        zooms = _TEXT_ZOOM.findall(text)
        if len(pairs) != 1 or len(zooms) > 1:
            return None  # ambiguous readout is unreadable, not a guess
        return _valid(float(pairs[0][0]), float(pairs[0][1]), float(zooms[0]) if zooms else None)
    return None


def center_shift(a: Viewport, b: Viewport) -> float:
    """Largest coordinate difference in degrees, with longitude wrapped across the antimeridian."""
    dlon = abs(a.lon - b.lon) % 360
    return max(abs(a.lat - b.lat), min(dlon, 360 - dlon))


def verify_viewport(before: Viewport | None, after: Viewport | None, expect: dict[str, Any]) -> dict[str, Any]:
    """Compare two viewport readouts. Pointer movement is not an input, so it cannot confirm or
    refute a change."""
    base: dict[str, Any] = {"kind": "viewport_change", "expect": dict(expect),
                            "pointer_considered": False}
    if before is None:
        return {**base, "status": "unreadable", "reason": "baseline_unreadable"}
    if after is None:
        return {**base, "status": "unreadable", "reason": "readout_unreadable", "before": before.as_dict()}
    shift = center_shift(before, after)
    minimum = float(expect.get("min_center_shift", 0.0))
    moved = shift > max(minimum, 1e-9)
    out = {**base, "before": before.as_dict(), "after": after.as_dict(), "center_shift": shift}
    failures = []
    zoom_expect = expect["zoom"]
    if zoom_expect != "any":
        if before.zoom is None or after.zoom is None:
            return {**out, "status": "unreadable", "reason": "zoom_not_in_readout"}
        dz = after.zoom - before.zoom
        ok = {"increase": dz > 0, "decrease": dz < 0, "unchanged": dz == 0}[zoom_expect]
        if not ok:
            failures.append(f"zoom_{zoom_expect}_not_observed")
    center_expect = expect["center"]
    if center_expect == "moved" and not moved:
        failures.append("center_not_moved")
    if center_expect == "east":
        east = (after.lon - before.lon) % 360
        if not max(minimum, 1e-9) < east < 180 or abs(after.lat - before.lat) > 1e-9:
            failures.append("eastward_pan_not_observed")
    if center_expect == "unchanged" and shift > 1e-9:
        failures.append("center_moved")
    if failures:
        unchanged = shift <= 1e-9 and before.zoom == after.zoom
        return {**out, "status": "mismatch", "failures": failures,
                "category": "no_viewport_change_at_bound" if unchanged else "unexpected_viewport_change"}
    return {**out, "status": "confirmed"}
