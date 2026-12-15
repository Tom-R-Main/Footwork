"""Export one closed filmed take as a private, text-free DemoGeek proof directory.

The export reads the session's own take files and the recorder's original finalized bytes
(``CaptureRecord`` and ``FramesFile`` JSON from DemoGeek's ``capture-proto``, and the media they
describe). It writes a new 0700 directory holding exactly four 0600 files:

``session.jsonl``
    ``FootworkSessionLine`` rows projected to ``t, step, kind, effect, dispatched, band, coverage``
    with ``take`` and ``action_id``, plus a few enum-valued codes. Text, URLs, labels, page
    content, diagnostics and device names are not exported.
``pointer-gestures.jsonl``
    The take's ``pointer_gesture/1`` rows, restricted to numeric, boolean, enum and opaque-id
    fields. ``label`` is the ledger's opaque target UUID.
``take-events.jsonl``
    The ``footwork.take/1`` ledger (``jevdual.take_events``), validated and with field names and
    timing unchanged.
``take-binding.json``
    ``footwork.binding/1``: the take, its clock, the capture window and the hashes joining all of
    the above. The media, capture and frames hashes cover the supplied bytes; the session, gestures
    and events hashes cover the exported bytes.

Every check refuses rather than repairs. Neither the video nor the recorder files are copied.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import math
import os
import re
import stat
import uuid
from itertools import pairwise
from pathlib import Path
from typing import Any

from . import take_events
from .performance import CaptureDwell

SCHEMA = "footwork.binding/1"
MAX_MEDIA = 32 * 1024 * 1024
MAX_SIDECAR = 2 * 1024 * 1024  # DemoGeek native_source::MAX_RECORD, per proof file
MAX_LINES = 20_000  # DemoGeek proof_bundle::MAX_PROOF_LINES
MAX_COORDINATE = 1.0e7
CLOCKS = ("CLOCK_UPTIME_RAW", "CLOCK_MONOTONIC")
FILES = ("session.jsonl", "pointer-gestures.jsonl", "take-events.jsonl", "take-binding.json")

_TOKEN = re.compile(r"[a-z][a-z0-9_-]{0,63}")
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")


class ExportRefused(ValueError):
    """The take cannot be exported as it stands; nothing was written."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _refuse(reason: str):
    raise ExportRefused(reason)


# ---------------------------------------------------------------- CLI surface


def add_arguments(parser) -> None:
    """Optional flags for the parent command; ``export_take`` requires all four together."""
    parser.add_argument("--media", metavar="FILE", default=None,
                        help="the recorder's original finalized video (not copied)")
    parser.add_argument("--frames", metavar="FILE", default=None,
                        help="the recorder's original Frames JSON (not copied)")
    parser.add_argument("--capture", metavar="FILE", default=None,
                        help="the recorder's original CaptureRecord JSON (not copied)")
    parser.add_argument("--output", metavar="DIR", default=None,
                        help="a new private directory for the four exported files")


# ---------------------------------------------------------------- small checks


def _finite(v: Any) -> bool:
    try:
        return type(v) in (int, float) and math.isfinite(v)
    except OverflowError:  # JSON integers can exceed the range of a float.
        return False


def _coord(v: Any) -> bool:
    return _finite(v) and abs(v) <= MAX_COORDINATE


def _int(v: Any) -> bool:
    return type(v) is int


def _uuid(v: Any) -> bool:
    if not isinstance(v, str):
        return False
    try:
        return str(uuid.UUID(v)) == v
    except ValueError:
        return False


def _token(v: Any) -> bool:
    return isinstance(v, str) and _TOKEN.fullmatch(v) is not None


def _point(v: Any) -> bool:
    return isinstance(v, list) and len(v) == 2 and all(map(_coord, v))


def _rect(v: Any) -> bool:
    return isinstance(v, list) and len(v) == 4 and all(map(_coord, v)) and v[2] > 0 and v[3] > 0


def _secret_block(text: str) -> bool:
    """DemoGeek ``holds_secret_block``: a ``<secret ...>`` tag closed by ``</secret>`` with content."""
    low = text.lower()
    at = 0
    while (open_ := low.find("<secret", at)) >= 0:
        after = open_ + len("<secret")
        if after >= len(low):
            return False
        if low[after] == ">":
            inner = after + 1
        elif low[after].isspace() and (end := low.find(">", after)) >= 0:
            inner = end + 1
        else:
            at = after
            continue
        close = re.compile(r"</secret\s*>").search(low, inner)
        if close is None:
            return False
        if close.start() > inner:
            return True
        at = close.end()
    return False


def _strings(value: Any):
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v)
    elif isinstance(value, dict):
        for k, v in value.items():
            yield k
            yield from _strings(v)


def _refuse_secrets(what: str, raw: bytes, values: list[Any]) -> None:
    text = raw.decode("utf-8", "replace")
    if _secret_block(text) or any(_secret_block(s) for v in values for s in _strings(v)):
        _refuse(f"{what} holds an unredacted secret block.")


# ---------------------------------------------------------------- bounded reads


def _no_links(path: Path) -> Path:
    path = Path(os.path.abspath(path))
    probe = Path(path.anchor)
    for part in path.parts[1:]:
        probe = probe / part
        if probe.is_symlink():
            _refuse(f"{path.name}: a path component is a symbolic link.")
    return path


def _read(path: Path, limit: int, *, private: bool = False, allow_empty: bool = False) -> bytes:
    path = _no_links(path)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as exc:
        _refuse(f"{path.name} cannot be opened: {type(exc).__name__}.")
    with os.fdopen(fd, "rb") as f:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            _refuse(f"{path.name} is not a single regular file.")
        if private and (info.st_uid != os.getuid() or info.st_mode & 0o077):
            _refuse(f"{path.name} is not private to this user.")
        if info.st_size > limit or (info.st_size == 0 and not allow_empty):
            _refuse(f"{path.name} is empty or exceeds its bound.")
        data = f.read(limit + 1)
    if len(data) > limit or (not data and not allow_empty):
        _refuse(f"{path.name} is empty or exceeds its bound.")
    return data


def _jsonl(raw: bytes, what: str) -> list[dict]:
    if not raw:
        return []
    if not raw.endswith(b"\n"):
        _refuse(f"{what} ends in an incomplete row.")
    try:
        lines = raw.decode("utf-8").split("\n")[:-1]
    except UnicodeDecodeError:
        _refuse(f"{what} is not UTF-8.")
    if len(lines) > MAX_LINES:
        _refuse(f"{what} has too many rows.")
    rows = []
    for line in lines:
        try:
            row = json.loads(line, parse_constant=lambda c: _refuse(f"{what} holds {c}."))
        except ValueError:
            _refuse(f"{what} has a malformed row.")
        if not isinstance(row, dict):
            _refuse(f"{what} has a row that is not an object.")
        rows.append(row)
    return rows


def _json(raw: bytes, what: str) -> dict:
    try:
        doc = json.loads(raw.decode("utf-8"), parse_constant=lambda c: _refuse(f"{what} holds {c}."))
    except (UnicodeDecodeError, ValueError):
        _refuse(f"{what} is not JSON.")
    if not isinstance(doc, dict):
        _refuse(f"{what} is not a JSON object.")
    return doc


def _dump(row: Any) -> bytes:
    return json.dumps(row, separators=(",", ":"), allow_nan=False, ensure_ascii=True).encode()


def _lines(rows: list[dict]) -> bytes:
    return b"".join(_dump(r) + b"\n" for r in rows)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ---------------------------------------------------------------- take ledger

EVENTS = frozenset({
    "take_start", "take_end", "action_start", "action_end", "typing", "typed", "pressed",
    "click_returned", "release", "pointer_arrived", "gesture_unassessed", "scrolling", "scrolled",
    "appeared", "observed", "held",
})
LEDGER_KEYS = (
    "schema", "take", "what", "clock", "t_s", "host_ns", "uncertainty_ns", "action_id", "target",
    "basis", "profile", "command", "status", "dispatched", "application_effect", "gesture_count",
    "exit_code", "gesture_id", "kind", "completeness", "x", "y", "viewport", "rect", "wheel_events",
    "outcome", "moved_px", "bursts", "condition", "hold_start_ns", "pending", "interrupted",
)
_LEDGER_IDS = ("take", "action_id", "target", "gesture_id")


def _safe(v: Any) -> bool:
    """A value with no free text: null, bool, finite number, enum token, or containers of them."""
    if v is None or type(v) is bool or _finite(v) or _token(v):
        return True
    if isinstance(v, list):
        return all(map(_safe, v))
    if isinstance(v, dict):
        return all(_token(k) and _safe(x) for k, x in v.items())
    return False


def _ledger(rows: list[dict], take: dict) -> tuple[list[dict], dict[str, dict]]:
    """Validate the whole closed ledger; returns the exported rows and each action's facts."""
    if len(rows) < 2 or rows[0].get("what") != "take_start" or rows[-1].get("what") != "take_end":
        _refuse("The take ledger is not closed by take_start and take_end rows.")
    start = take["start_ns"]
    if rows[0].get("host_ns") != start or rows[-1].get("host_ns") != take.get("end_ns"):
        _refuse("The take ledger anchors differ from the session's take.")
    out: list[dict] = []
    actions: dict[str, dict] = {}
    current: dict | None = None
    last = start
    for i, row in enumerate(rows):
        what = row.get("what")
        if (row.get("schema") != take_events.SCHEMA or row.get("take") != take["id"]
                or row.get("clock") != take["clock"] or what not in EVENTS
                or not _int(row.get("host_ns")) or row["host_ns"] < last
                or row.get("t_s") != (row["host_ns"] - start) / 1e9
                or not _int(row.get("uncertainty_ns")) or row["uncertainty_ns"] < 0):
            _refuse(f"Take ledger row {i + 1} is inconsistent with the take.")
        last = row["host_ns"]
        kept = {k: row[k] for k in LEDGER_KEYS if k in row}
        for k, v in kept.items():
            if k in _LEDGER_IDS:
                if not _uuid(v):
                    _refuse(f"Take ledger row {i + 1} has a non-opaque {k}.")
            elif k not in ("schema", "clock") and not _safe(v):
                _refuse(f"Take ledger row {i + 1} carries free text in {k}.")
        if what in ("take_start", "take_end"):
            if (i not in (0, len(rows) - 1)) or current or "action_id" in row:
                _refuse("The take ledger has a misplaced take boundary.")
        elif what == "action_start":
            aid = row.get("action_id")
            if current or not _uuid(aid) or aid in actions or not _uuid(row.get("target")):
                _refuse("The take ledger action order is invalid.")
            current = actions[aid] = {"target": row["target"], "start_ns": row["host_ns"],
                                      "gestures": {}, "end": None}
        else:
            if not current or row.get("action_id") not in actions or actions[row["action_id"]] is not current \
                    or row.get("target") != current["target"]:
                _refuse("A take ledger event lies outside its action.")
            if (gid := row.get("gesture_id")) and what in ("pointer_arrived", "gesture_unassessed"):
                if gid in current["gestures"]:
                    _refuse("A gesture is assessed twice in the take ledger.")
                current["gestures"][gid] = what
            if what == "action_end":
                if row.get("status") not in ("returned", "interrupted") or not _int(row.get("gesture_count")):
                    _refuse("A take ledger action ends without a status.")
                if row["gesture_count"] != len(current["gestures"]):
                    _refuse("A take ledger action counts different gestures than it assessed.")
                current["end"] = row
                current["end_ns"] = row["host_ns"]
                current = None
        out.append(kept)
    for row in out:
        if (gid := row.get("gesture_id")) and gid not in actions[row["action_id"]]["gestures"]:
            _refuse("A take ledger gesture event has no assessment.")
    return out, actions


# ---------------------------------------------------------------- pointer gestures

_OUTCOMES = frozenset({"arrived", "exception", "not_pressed", "dropped", "returned", "sdk_returned",
                       "button_may_be_down"})
_COMPLETENESS = frozenset({"complete", "partial", "incomplete", "unavailable_sdk_samples",
                           "post_error_outcome_unknown"})
_POST_EVENTS = frozenset({"move", "drag", "down", "up"})
_NS_FIELDS = ("recording_started_ns", "t0_ns", "playback_started_ns", "final_measured_ns")


def _outcome(v: Any) -> bool:
    if v in _OUTCOMES:
        return True
    if not isinstance(v, str) or ":" not in v:
        return False
    prefix, cause = v.split(":", 1)
    return prefix in ("refused", "aborted", "error", "exception") and (_token(cause) or _IDENT.fullmatch(cause))


def _scale(v: Any) -> bool:
    return v is None or (_finite(v) and v > 0)


def _plain(v: Any) -> Any:
    """Keep numbers, bools, nulls and enum tokens; drop free text from planning provenance."""
    if v is None or type(v) is bool or _finite(v) or _token(v):
        return v
    if isinstance(v, list):
        return [x for x in map(_plain, v) if x is not _DROP]
    if isinstance(v, dict):
        return {k: x for k, x in ((k, _plain(x)) for k, x in v.items()) if _token(k) and x is not _DROP}
    return _DROP


_DROP = object()


def _planning(plan: dict) -> dict:
    from .drag import TIMING_CHOICES
    from .performance import PROFILE_NAMES

    out = {}
    for key in ("arc", "arc_admitted", "effective_width_pt", "planned_duration_s",
                "planner_arrival_t", "planner_duration", "protected_regions"):
        if key in plan and (plan[key] is None or _finite(plan[key])):
            out[key] = plan[key]
    for key in ("reduced_motion", "planner_target_known"):
        if type(plan.get(key)) is bool:
            out[key] = plan[key]
    for key in ("target_rect", "cursor_footprint", "arcs_tried"):
        value = plan.get(key)
        if key in plan and (value is None or isinstance(value, list) and all(_finite(x) for x in value)):
            out[key] = value
    if "keep_outs" in plan:
        if not isinstance(plan["keep_outs"], list) or not all(_rect(box) for box in plan["keep_outs"]):
            _refuse("The planned keep-outs are invalid.")
        out["keep_outs"] = plan["keep_outs"]
    if isinstance(plan.get("arcs_rejected"), list):
        out["arcs_rejected"] = [{"arc": item["arc"]} for item in plan["arcs_rejected"]
                                if isinstance(item, dict) and _finite(item.get("arc"))]
    for key, allowed in (("timing", TIMING_CHOICES), ("profile", PROFILE_NAMES),
                         ("planner", ("cua_driver.plan_cursor_move", "fixture"))):
        if plan.get(key) in allowed:
            out[key] = plan[key]
    version = plan.get("planner_version")
    if isinstance(version, str) and re.fullmatch(r"[0-9]+(?:[.][0-9]+)+(?:[+]footwork[.][a-z0-9.]+)?", version):
        out["planner_version"] = version
    seed = plan.get("seed")
    number = r"-?\d+(?:\.\d+)?(?:e[+-]?\d+)?"
    pair = rf"{number},{number}"
    if isinstance(seed, str) and re.fullmatch(
        rf"filmed|(?:glide\|\d+|drag-points)\|{pair}\|{pair}(?:\|approach)?", seed
    ):
        out["seed"] = seed
    return out


def _gesture(r: dict, take: dict, actions: dict[str, dict], seen: set[str], *,
             capture: CaptureDwell | None = None) -> dict:
    gid, aid = r.get("gesture_id"), r.get("action_id")
    if r.get("take") != take["id"] or aid not in actions:
        _refuse("A pointer gesture was recorded outside the take's actions.")
    act = actions[aid]
    if not _uuid(gid) or gid in seen or gid not in act["gestures"]:
        _refuse("A pointer gesture is not joined exactly once to the take ledger.")
    seen.add(gid)
    if r.get("label") != act["target"]:
        _refuse("A pointer gesture label is not its action's opaque target.")
    if (r.get("schema") != "pointer_gesture/1" or r.get("clock") != take["clock"]
            or r.get("timestamp_unit") != "ns" or not _token(r.get("kind"))
            or not _outcome(r.get("outcome")) or r.get("completeness") not in _COMPLETENESS
            or type(r.get("geometry_complete")) is not bool or not _scale(r.get("backing_scale"))
            or (r["geometry_complete"] and r.get("backing_scale") is None)):
        _refuse("A pointer gesture record is malformed.")
    out: dict[str, Any] = {k: r[k] for k in (
        "schema", "gesture_id", "take", "action_id", "label", "clock", "timestamp_unit", "kind",
        "outcome", "completeness", "geometry_complete", "backing_scale")}
    lo, hi = act["start_ns"], act["end_ns"]

    def within(ns: Any) -> bool:
        return _int(ns) and lo <= ns <= hi

    for k in ("start", "requested_target", "final_location", "window_origin", "content_origin"):
        if k in r:
            if r[k] is not None and not _point(r[k]):
                _refuse(f"A pointer gesture {k} is not a point.")
            out[k] = r[k]
    for k in _NS_FIELDS:
        if k in r:
            if r[k] is not None and not _int(r[k]):
                _refuse(f"A pointer gesture {k} is not an integer.")
            out[k] = r[k]
    for k in ("recording_started_ns", "final_measured_ns"):
        if r.get(k) is not None and not within(r[k]):
            _refuse("A pointer gesture time falls outside its action.")
    if "clock_mapping_uncertainty_ns" in r:
        v = r["clock_mapping_uncertainty_ns"]
        if v is not None and not (_int(v) and v >= 0):
            _refuse("A pointer gesture clock uncertainty is invalid.")
        out["clock_mapping_uncertainty_ns"] = v
    if "space" in r:
        s = r["space"]
        if isinstance(s, str) and _token(s):
            out["space"] = s
        elif isinstance(s, dict) and _token(s.get("coordinates")) and all(
                s.get(k) is None or _token(s[k]) for k in ("origin", "unit")):
            out["space"] = {k: s[k] for k in ("coordinates", "origin", "unit") if k in s}
        else:
            _refuse("A pointer gesture coordinate space is malformed.")
    if "planned_samples" in r:
        ps = r["planned_samples"]
        if not isinstance(ps, list) or not all(
                isinstance(p, dict) and _int(p.get("t_ns")) and _coord(p.get("x")) and _coord(p.get("y")) for p in ps):
            _refuse("A pointer gesture has malformed planned samples.")
        if any(a["t_ns"] > b["t_ns"] for a, b in pairwise(ps)):
            _refuse("A pointer gesture's planned samples go back in time.")
        out["planned_samples"] = [{"t_ns": p["t_ns"], "x": p["x"], "y": p["y"]} for p in ps]
    if "posted_samples" in r:
        ps = r["posted_samples"]
        if ps is None:
            if r["completeness"] != "unavailable_sdk_samples":
                _refuse("A pointer gesture withholds samples without saying so.")
        elif not isinstance(ps, list) or not all(
                isinstance(p, dict) and within(p.get("t_ns")) and _coord(p.get("x")) and _coord(p.get("y"))
                and p.get("event") in _POST_EVENTS and _scale(p.get("backing_scale"))
                and (p.get("post_returned_ns") is None or (within(p["post_returned_ns"])
                                                           and p["post_returned_ns"] >= p["t_ns"]))
                for p in ps) or any(a["t_ns"] > b["t_ns"] for a, b in pairwise(ps)):
            _refuse("A pointer gesture has malformed posted samples.")
        out["posted_samples"] = None if ps is None else [
            {k: p[k] for k in ("t_ns", "post_returned_ns", "x", "y", "event", "backing_scale") if k in p}
            for p in ps]
    if "displays" in r:
        ds = r["displays"]
        if not isinstance(ds, list) or not all(
                isinstance(d, dict) and (d.get("id") is None or _int(d["id"]))
                and (d.get("bounds") is None or _rect(d["bounds"])) and _scale(d.get("backing_scale"))
                for d in ds):
            _refuse("A pointer gesture display geometry is malformed.")
        out["displays"] = [{k: d[k] for k in ("id", "bounds", "backing_scale") if k in d} for d in ds]
    if "post_errors" in r:
        es = r["post_errors"]
        if not isinstance(es, list) or not all(
                isinstance(e, dict) and _int(e.get("t_ns")) and e.get("event") in _POST_EVENTS
                and isinstance(e.get("error"), str) and _IDENT.fullmatch(e["error"]) for e in es):
            _refuse("A pointer gesture post error is malformed.")
        out["post_errors"] = [{k: e[k] for k in ("t_ns", "x", "y", "event", "error") if k in e} for e in es]
    for k in ("metadata_error", "final_measurement_error"):
        if k in r:
            if not (isinstance(r[k], str) and _IDENT.fullmatch(r[k])):
                _refuse(f"A pointer gesture {k} is not an exception name.")
            out[k] = r[k]
    for k in ("claim_kept", "extra_release"):
        if k in r:
            if r[k] is not None and type(r[k]) is not bool:
                _refuse(f"A pointer gesture {k} is not a boolean.")
            out[k] = r[k]
    if "target_rect" in r:
        if r["target_rect"] is not None and not _rect(r["target_rect"]):
            _refuse("A pointer gesture target_rect is malformed.")
        out["target_rect"] = r["target_rect"]
    for k in ("posted", "max_gap_s"):
        if k in r:
            if r[k] is not None and not _finite(r[k]):
                _refuse(f"A pointer gesture {k} is not a number.")
            out[k] = r[k]
    if "lateness_s" in r:
        v = r["lateness_s"]
        if v is not None and not (isinstance(v, list) and all(_finite(x) and abs(x) <= 1.0e6 for x in v)):
            _refuse("A pointer gesture lateness is malformed.")
        out["lateness_s"] = v
    if "causes" in r:
        out["causes"] = _plain(r["causes"]) if isinstance(r["causes"], (list, dict)) else None
    if capture and r["kind"] == "approach":
        moved = any(p["event"] == "move" for p in out.get("posted_samples") or ())
        dwelt = moved and r["outcome"] in ("arrived", "exception:dwell")
        if dwelt != ("dwell" in r):
            _refuse("A pointer gesture dwell disagrees with the recorded approach.")
    else:
        capture = None
    if "dwell" in r:
        d = r["dwell"]
        if not isinstance(d, dict) or not all(d.get(k) is None or _finite(d[k]) for k in ("planned_s", "actual_s")):
            _refuse("A pointer gesture dwell is malformed.")
        kept = {k: d[k] for k in ("planned_s", "actual_s") if k in d}
        if capture:
            # These fields describe the operator's plan only. Preserve the independently
            # measured time even when the sleep was interrupted or ran long.
            expected = capture.metadata()
            if (not _int(d.get("minimum_frames"))
                    or any(not _finite(d.get(k)) or d[k] != v for k, v in expected.items())
                    or d.get("planned_s") != capture.planned_s or d.get("actual_s") is None
                    or d["actual_s"] < 0 or "start_ns" not in d):
                _refuse("A pointer gesture dwell disagrees with the declared capture settings.")
            kept.update({k: d[k] for k in expected})
        elif any(k in d for k in ("capture_fps", "base_dwell_s", "minimum_frames")):
            _refuse("A pointer gesture has undeclared capture dwell fields.")
        if "start_ns" in d or "end_ns" in d:
            if not (within(d.get("start_ns")) and within(d.get("end_ns")) and d["start_ns"] <= d["end_ns"]):
                _refuse("A pointer gesture dwell interval is outside its action.")
            kept.update(start_ns=d["start_ns"], end_ns=d["end_ns"])
        out["dwell"] = kept
    if "planning" in r:
        if not isinstance(r["planning"], dict):
            _refuse("A pointer gesture planning record is malformed.")
        if capture and r["planning"].get("profile") != capture.profile.name:
            _refuse("A pointer gesture profile disagrees with its capture dwell.")
        out["planning"] = _planning(r["planning"])
    return out


# ---------------------------------------------------------------- session log

_SESSION_KINDS = frozenset({
    "receipt", "observation", "stopped", "grant", "done", "attempted_action", "browser_holder_unavailable",
    "post_action_observation_unavailable", "visual inspection refused", "screenshot withheld",
    "visual check unavailable", "paused", "start", "do", "read", "point", "park", "place", "approach",
    "keep_out", "grant_used", "execution_resolution", "check_file", "projection_repair",
    "qualified_native_control", "qualified_target", "visual inspection", "visual check", "s1",
})
#: Footwork kinds DemoGeek does not parse: lowered to its own kind, or neutral readbacks the ledger keeps.
_LOWERED = {"do_interrupted": "attempted_action", "voluntary_park": "park"}
_NEUTRAL = frozenset({"wait", "result_wait", "wait_ready", "reading_hold"})
_ACTION_KINDS = frozenset({"do", "do_interrupted", "receipt", "point", "park", "place", "approach",
                           "attempted_action", "grant_used", "execution_resolution", "s1"})
_DISPATCH_KINDS = frozenset({"receipt", "do", "attempted_action", "post_action_observation_unavailable"})
_EFFECTS = frozenset({"confirmed", "partial", "unverifiable", "suspected_noop", "refused"})
#: Enum-valued codes kept as identity and status: a denial's code, the driver's own effect word.
_CODES = ("refused", "code", "driver_effect", "status")


def _dispatched(v: Any) -> bool:
    return v is None or type(v) is bool or v in ("unknown", "ambiguous")


def _session(rows: list[dict], take: dict, actions: dict[str, dict]) -> list[dict]:
    out = []
    last_t = last_step = None
    for i, row in enumerate(rows):
        kind = row.get("kind")
        where = f"session.jsonl row {i + 1}"
        if "take" in row and row["take"] != take["id"]:
            _refuse(f"{where} belongs to another take.")
        if (kind == "s1" and row.get("proposal_only") is True
                and row.keys().isdisjoint({"action_id", "dispatched", "effect", "action"})):
            continue
        if (_LOWERED.get(kind, kind) in _ACTION_KINDS or "action_id" in row) and (
                row.get("take") != take["id"] or row.get("action_id") not in actions):
            _refuse(f"{where} is an action outside the take's ledger.")
        if kind in _NEUTRAL:
            continue
        kind = _LOWERED.get(kind, kind)
        if kind not in _SESSION_KINDS:
            _refuse(f"{where} has a kind DemoGeek cannot read.")
        t, step = row.get("t"), row.get("step")
        if not _finite(t) or t < 0 or (step is not None and not (_int(step) and step >= 0)):
            _refuse(f"{where} has an invalid time or step.")
        if step is None and kind not in ("stopped", "projection_repair"):
            _refuse(f"{where} is missing its step.")
        if (last_t is not None and t < last_t) or (step is not None and last_step is not None and step < last_step):
            _refuse("session.jsonl goes back in time or step.")
        last_t, last_step = t, step if step is not None else last_step
        p: dict[str, Any] = {"t": t, "step": step, "kind": kind} if step is not None else {"t": t, "kind": kind}
        for k in ("take", "action_id"):
            if k in row:
                p[k] = row[k]
        if kind == "receipt":
            if row.get("effect") not in _EFFECTS:
                _refuse(f"{where} has no DemoGeek effect.")
            p["effect"] = row["effect"]
        if "dispatched" in row and kind in _DISPATCH_KINDS:
            if not _dispatched(row["dispatched"]):
                _refuse(f"{where} has an invalid dispatched value.")
            p["dispatched"] = row["dispatched"]
        nested = row.get("action")
        if kind == "receipt" and isinstance(nested, dict) and "dispatched" in nested and (
                "dispatched" not in row or _dump(nested["dispatched"]) != _dump(row["dispatched"])):
            _refuse(f"{where} disagrees with its action on dispatch.")
        if kind == "receipt" and p.get("dispatched") is False and p["effect"] in ("confirmed", "partial"):
            _refuse(f"{where} claims an effect it never sent.")
        if kind == "done" and "band" in row:
            if row["band"] is not None and not _token(row["band"]):
                _refuse(f"{where} has a free-text band.")
            p["band"] = row["band"]
        if kind in ("observation", "attempted_action") and isinstance(row.get("coverage"), dict):
            omitted = row["coverage"].get("omitted")
            inc = omitted.get("elements_incomplete", False) if isinstance(omitted, dict) else False
            if not (type(inc) is bool or (_int(inc) and inc >= 0)):
                _refuse(f"{where} has invalid coverage.")
            p["coverage"] = {"omitted": {"elements_incomplete": inc}}
        for k in _CODES:
            if k in row and _token(row[k]):
                p[k] = row[k]
        out.append(p)
    return out


# ---------------------------------------------------------------- recorder evidence


def _evidenced(v: Any, observed: bool = False) -> bool:
    src = ("effective", "media") if observed else ("requested", "effective", "media", "lifecycle")
    return isinstance(v, dict) and "value" in v and v.get("source") in src


def _capture(doc: dict, state, media: Path) -> dict:
    target = doc.get("target")
    if not (_int(doc.get("version")) and isinstance(target, dict) and isinstance(target.get("bundle_id"), str)
            and _int(target.get("window_id")) and target["window_id"] > 0
            and all(_evidenced(doc.get(k)) for k in ("cursor", "canvas", "fps", "refresh_hz"))
            and isinstance(doc.get("path"), str) and _int(doc.get("start_wall_unix_ns"))
            and _int(doc.get("stop_wall_unix_ns")) and isinstance(doc.get("launch_mode"), dict)):
        _refuse("The capture record is not a DemoGeek CaptureRecord.")
    if doc.get("finalize_error") is not None or not all(
            _evidenced(doc.get(k), observed=True) for k in ("scale", "encoder", "profile", "audio_source")):
        _refuse("The capture record is not finalized.")
    if doc.get("stop_reason") != "requested":
        _refuse("The capture stopped for a reason other than a request.")
    if target["window_id"] != state.window_id:
        _refuse("The capture filmed a different window than the session.")
    if Path(doc["path"]).name != media.name:
        _refuse("The capture record describes different media.")
    stop = doc.get("capture_stop_host_ticks")
    if stop is not None and not (_int(stop) and stop >= 0):
        _refuse("The capture stop tick is invalid.")
    return target


def _frames(doc: dict, take: dict, stop_ticks: int | None) -> None:
    tb, pairs, rows = doc.get("timebase"), doc.get("clock_pairs"), doc.get("rows")
    if not (_int(doc.get("version")) and _int(doc.get("timescale")) and doc["timescale"] > 0
            and isinstance(tb, dict) and _int(tb.get("num")) and _int(tb.get("den")) and tb["num"] > 0 and tb["den"] > 0
            and isinstance(pairs, list) and pairs and all(
                isinstance(p, dict) and _int(p.get("host_ticks")) and _int(p.get("wall_unix_ns")) for p in pairs)
            and isinstance(rows, list) and rows and all(
                isinstance(r, dict) and _int(r.get("index")) and _int(r.get("pts"))
                and _int(r.get("display_host_ticks")) and r["display_host_ticks"] >= 0 for r in rows)):
        _refuse("The frames file is not a DemoGeek FramesFile.")
    if any(a["index"] >= b["index"] or a["display_host_ticks"] > b["display_host_ticks"]
           for a, b in pairwise(rows)):
        _refuse("The frames file goes back in time.")
    num, den = tb["num"], tb["den"]
    first = -(-rows[0]["display_host_ticks"] * num // den)  # ceiling: the earliest a take may begin
    last_ticks = stop_ticks if stop_ticks is not None else rows[-1]["display_host_ticks"]
    if stop_ticks is not None and stop_ticks < rows[-1]["display_host_ticks"]:
        _refuse("The capture stopped before its last frame.")
    last = last_ticks * num // den
    if not first <= take["start_ns"] <= take["end_ns"] <= last:
        _refuse("The take is not inside the recorded frames on the host clock.")


# ---------------------------------------------------------------- output


def _write_dir(out: Path, files: dict[str, bytes]) -> None:
    parent = _no_links(out.parent)
    if not parent.is_dir() or out.name in ("", ".", ".."):
        _refuse("The output needs a fresh name inside an existing directory.")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    parent_fd = os.open(parent, flags)
    try:
        try:
            os.mkdir(out.name, 0o700, dir_fd=parent_fd)
        except FileExistsError:
            _refuse("The output directory already exists.")
        target = os.open(out.name, flags, dir_fd=parent_fd)
        written = {}
        try:
            info = os.fstat(target)
            if info.st_uid != os.getuid() or info.st_mode & 0o077:
                _refuse("The output directory must be private.")
            os.fchmod(target, 0o700)
            for name, data in files.items():
                fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=target)
                try:
                    written[name] = os.fstat(fd)
                    os.fchmod(fd, 0o600)
                    view = memoryview(data)
                    while view:
                        count = os.write(fd, view)
                        if not count:
                            raise OSError("no progress writing export")
                        view = view[count:]
                    os.fsync(fd)
                finally:
                    os.close(fd)
            if not os.path.samestat(info, os.stat(parent / out.name, follow_symlinks=False)):
                _refuse("The output directory changed while exporting.")
            for name, original in written.items():
                current = os.stat(name, dir_fd=target, follow_symlinks=False)
                if not os.path.samestat(original, current) or current.st_nlink != 1:
                    _refuse("An output file changed while exporting.")
        except BaseException:
            for name, original in written.items():
                with contextlib.suppress(OSError):
                    if os.path.samestat(original, os.stat(name, dir_fd=target, follow_symlinks=False)):
                        os.unlink(name, dir_fd=target)
            with contextlib.suppress(OSError):
                if os.path.samestat(os.fstat(target), os.stat(out.name, dir_fd=parent_fd, follow_symlinks=False)):
                    os.rmdir(out.name, dir_fd=parent_fd)
            raise
        finally:
            os.close(target)
    finally:
        os.close(parent_fd)


def export_take(state, args, *, capture_hashes: dict[str, str] | None = None) -> dict:
    """Write the four-file DemoGeek export of ``state``'s closed take; refuse with ``ExportRefused``."""
    paths = {k: getattr(args, k, None) for k in ("media", "frames", "capture", "output")}
    if not all(paths.values()):
        _refuse("Export needs --media, --frames, --capture and --output together.")
    take = state.take or {}
    if not _uuid(take.get("id")) or take.get("clock") not in CLOCKS or not _int(take.get("start_ns")):
        _refuse("The session has no take.")
    if not _int(take.get("end_ns")):
        _refuse("The take is still open; end it before exporting.")
    if state.secret_names:
        _refuse("The session typed secrets; its take is not exported.")
    film = state.filmed or {}
    try:
        capture = CaptureDwell.from_record(film)
    except ValueError:
        _refuse("The session's capture dwell settings are invalid.")
    window, content = list(film.get("window") or ()), list(film.get("content") or ())
    if not (_rect(window) and _rect(content)):
        _refuse("The session has no filmed window geometry.")
    if not (_int(state.window_id) and state.window_id > 0):
        _refuse("The session has no window id.")

    media = _no_links(Path(paths["media"]))
    media_bytes = _read(media, MAX_MEDIA)
    capture_bytes = _read(Path(paths["capture"]), MAX_SIDECAR)
    frames_bytes = _read(Path(paths["frames"]), MAX_SIDECAR)
    capture_doc, frames_doc = _json(capture_bytes, "capture record"), _json(frames_bytes, "frames file")
    target = _capture(capture_doc, state, media)
    _frames(frames_doc, take, capture_doc.get("capture_stop_host_ticks"))

    root = _no_links(state.path)
    ledger_raw = _read(root / take_events.NAME, MAX_SIDECAR, private=True)
    session_raw = _read(root / "session.jsonl", MAX_SIDECAR)
    gpath = root / "pointer-gestures.jsonl"
    gestures_raw = _read(gpath, MAX_SIDECAR, private=True) if os.path.lexists(gpath) else b""
    ledger_rows = _jsonl(ledger_raw, take_events.NAME)
    session_rows = _jsonl(session_raw, "session.jsonl")
    gesture_rows = _jsonl(gestures_raw, "pointer-gestures.jsonl")
    for what, raw, rows in (("session.jsonl", session_raw, session_rows),
                            ("pointer-gestures.jsonl", gestures_raw, gesture_rows),
                            (take_events.NAME, ledger_raw, ledger_rows)):
        _refuse_secrets(what, raw, rows)

    events, actions = _ledger(ledger_rows, take)
    if capture and events[0].get("profile") != capture.profile.name:
        _refuse("The ledger profile disagrees with the declared capture dwell.")
    if not gesture_rows:
        _refuse("This take has no pointer records. Its timeline alone cannot establish recorded pointer motion.")
    seen: set[str] = set()
    gestures = [_gesture(r, take, actions, seen, capture=capture) for r in gesture_rows]
    if seen != {g for a in actions.values() for g in a["gestures"]}:
        _refuse("A gesture assessed in the take ledger has no pointer record.")
    session_out = _session(session_rows, take, actions)

    files = {"session.jsonl": _lines(session_out), "pointer-gestures.jsonl": _lines(gestures),
             "take-events.jsonl": _lines(events)}
    binding = {
        "schema": SCHEMA, "take": take["id"], "clock": take["clock"], "window_id": target["window_id"],
        "window": window, "content": content,
        "media_sha256": _sha(media_bytes), "capture_sha256": _sha(capture_bytes),
        "frames_sha256": _sha(frames_bytes),
        "session_sha256": _sha(files["session.jsonl"]),
        "gestures_sha256": _sha(files["pointer-gestures.jsonl"]),
        "events_sha256": _sha(files["take-events.jsonl"]),
    }
    if capture_hashes is not None and capture_hashes != {
        "video": binding["media_sha256"], "frames": binding["frames_sha256"], "capture": binding["capture_sha256"],
    }:
        _refuse("The recording bytes changed after capture.")
    files["take-binding.json"] = json.dumps(binding, indent=1, allow_nan=False).encode() + b"\n"
    for name, data in files.items():
        if len(data) > MAX_SIDECAR:
            _refuse(f"The exported {name} exceeds {MAX_SIDECAR} bytes.")
        _refuse_secrets(name, data, [])
    out = Path(os.path.abspath(paths["output"]))
    try:
        _write_dir(out, files)
    except (FileNotFoundError, NotADirectoryError):
        _refuse("The output directory changed while exporting.")
    return {"output": str(out), "files": list(FILES), "binding": binding}
