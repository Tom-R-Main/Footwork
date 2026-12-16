"""Pure-Python twin for offline recording-proof verification.

Enforces the exact structural, schema, SHA-256, secret-block, monotonic-clock,
and external-recorder rules of ``footwork_contracts::proof::verify_take_proof_bytes``
and ``jevdual.take_export`` without invoking Rust.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

BINDING_SCHEMA_V1 = "footwork.binding/1"
TAKE_SCHEMA_V1 = "footwork.take/1"
GESTURE_SCHEMA_V1 = "pointer_gesture/1"

PROOF_FILES: tuple[str, str, str, str] = (
    "session.jsonl",
    "pointer-gestures.jsonl",
    "take-events.jsonl",
    "take-binding.json",
)

MAX_MEDIA_BYTES = 32 * 1024 * 1024
MAX_SIDECAR_BYTES = 2 * 1024 * 1024
MAX_JSONL_LINES = 20_000
MAX_COORDINATE = 1.0e7

_I64_MIN = -(1 << 63)
_I64_MAX = (1 << 63) - 1
_U64_MAX = (1 << 64) - 1

_CLOCKS = frozenset({"CLOCK_UPTIME_RAW", "CLOCK_MONOTONIC"})

_BINDING_KEYS = frozenset({
    "schema",
    "take",
    "clock",
    "window_id",
    "window",
    "content",
    "media_sha256",
    "capture_sha256",
    "frames_sha256",
    "session_sha256",
    "gestures_sha256",
    "events_sha256",
})

_LEDGER_EVENTS = frozenset({
    "take_start",
    "take_end",
    "action_start",
    "action_end",
    "typing",
    "typed",
    "pressed",
    "click_returned",
    "release",
    "pointer_arrived",
    "gesture_unassessed",
    "scrolling",
    "scrolled",
    "appeared",
    "observed",
    "held",
})

_LEDGER_KEYS = frozenset({
    "schema",
    "take",
    "what",
    "clock",
    "t_s",
    "host_ns",
    "uncertainty_ns",
    "action_id",
    "target",
    "basis",
    "profile",
    "command",
    "status",
    "dispatched",
    "application_effect",
    "gesture_count",
    "exit_code",
    "gesture_id",
    "kind",
    "completeness",
    "x",
    "y",
    "viewport",
    "rect",
    "wheel_events",
    "outcome",
    "moved_px",
    "bursts",
    "condition",
    "hold_start_ns",
    "pending",
    "interrupted",
})

_LEDGER_ID_KEYS = frozenset({"take", "action_id", "target", "gesture_id"})

_GESTURE_OUTCOMES = frozenset({
    "arrived",
    "exception",
    "not_pressed",
    "dropped",
    "returned",
    "sdk_returned",
    "button_may_be_down",
})

_GESTURE_OUTCOME_PREFIXES = frozenset({"refused", "aborted", "error", "exception"})

_GESTURE_COMPLETENESS = frozenset({
    "complete",
    "partial",
    "incomplete",
    "unavailable_sdk_samples",
    "post_error_outcome_unknown",
})

_POST_EVENTS = frozenset({"move", "drag", "down", "up"})

_GESTURE_ALLOWED_KEYS = frozenset({
    "schema",
    "gesture_id",
    "take",
    "action_id",
    "label",
    "clock",
    "timestamp_unit",
    "kind",
    "outcome",
    "completeness",
    "geometry_complete",
    "backing_scale",
    "start",
    "requested_target",
    "final_location",
    "window_origin",
    "content_origin",
    "recording_started_ns",
    "t0_ns",
    "playback_started_ns",
    "final_measured_ns",
    "clock_mapping_uncertainty_ns",
    "space",
    "planned_samples",
    "posted_samples",
    "displays",
    "post_errors",
    "metadata_error",
    "final_measurement_error",
    "claim_kept",
    "extra_release",
    "target_rect",
    "posted",
    "max_gap_s",
    "lateness_s",
    "causes",
    "dwell",
    "planning",
})

_TIMING_CHOICES = frozenset({"CALM", "DELIBERATE", "FITTS", "FIXED", "NATIVE", "RELAXED", "STEADY"})
_PROFILE_NAMES = frozenset({"legacy", "efficient", "natural", "presenter", "precise", "reduced-motion"})
_PLANNERS = frozenset({"cua_driver.plan_cursor_move", "fixture"})

_SESSION_KINDS = frozenset({
    "receipt",
    "observation",
    "stopped",
    "grant",
    "done",
    "attempted_action",
    "browser_holder_unavailable",
    "post_action_observation_unavailable",
    "visual inspection refused",
    "screenshot withheld",
    "visual check unavailable",
    "paused",
    "start",
    "do",
    "read",
    "point",
    "park",
    "place",
    "approach",
    "keep_out",
    "grant_used",
    "execution_resolution",
    "check_file",
    "projection_repair",
    "qualified_native_control",
    "qualified_target",
    "visual inspection",
    "visual check",
    "s1",
})

_SESSION_ACTION_KINDS = frozenset({
    "do",
    "receipt",
    "point",
    "park",
    "place",
    "approach",
    "attempted_action",
    "grant_used",
    "execution_resolution",
    "s1",
})

_SESSION_DISPATCH_KINDS = frozenset({
    "receipt",
    "do",
    "attempted_action",
    "post_action_observation_unavailable",
})

_SESSION_EFFECTS = frozenset({"confirmed", "partial", "unverifiable", "suspected_noop", "refused"})
_SESSION_CODE_KEYS = ("refused", "code", "driver_effect", "status")
_SESSION_ALLOWED_KEYS = frozenset({
    "t",
    "step",
    "kind",
    "take",
    "action_id",
    "effect",
    "dispatched",
    "band",
    "coverage",
    "refused",
    "code",
    "driver_effect",
    "status",
})

_EVIDENCE_SOURCES_ANY = frozenset({"requested", "effective", "media", "lifecycle"})
_EVIDENCE_SOURCES_OBSERVED = frozenset({"effective", "media"})

_MIN_CAPTURE_FPS = 12.0
_MAX_CAPTURE_FPS = 240.0
_MINIMUM_DWELL_FRAMES = 3

_UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.ASCII)
_SHA256_RE = re.compile(r"[0-9a-f]{64}", re.ASCII)
_TOKEN_RE = re.compile(r"[a-z][a-z0-9_-]{0,63}", re.ASCII)
_IDENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}", re.ASCII)
_PLANNER_VERSION_RE = re.compile(r"[0-9]+(?:\.[0-9]+)+(?:\+footwork\.[a-z0-9.]+)?", re.ASCII)
_SEED_NUMBER = r"-?[0-9]+(?:\.[0-9]+)?(?:e[+-]?[0-9]+)?"
_SEED_PAIR = rf"{_SEED_NUMBER},{_SEED_NUMBER}"
_SEED_RE = re.compile(
    rf"filmed|(?:glide\|[0-9]+|drag-points)\|{_SEED_PAIR}\|{_SEED_PAIR}(?:\|approach)?",
    re.ASCII,
)
_SECRET_CLOSE_RE = re.compile(r"</secret\s*>")

_POINT_KEYS = ("start", "requested_target", "final_location", "window_origin", "content_origin")
_NS_KEYS = ("recording_started_ns", "t0_ns", "playback_started_ns", "final_measured_ns")
_SPACE_KEYS = frozenset({"coordinates", "origin", "unit"})
_PLANNED_SAMPLE_KEYS = frozenset({"t_ns", "x", "y"})
_POSTED_SAMPLE_KEYS = frozenset({"t_ns", "post_returned_ns", "x", "y", "event", "backing_scale"})
_DISPLAY_KEYS = frozenset({"id", "bounds", "backing_scale"})
_POST_ERROR_KEYS = frozenset({"t_ns", "x", "y", "event", "error"})
_DWELL_KEYS = frozenset({
    "planned_s",
    "actual_s",
    "start_ns",
    "end_ns",
    "capture_fps",
    "base_dwell_s",
    "minimum_frames",
})
_PLANNING_NUM_KEYS = frozenset({
    "arc",
    "arc_admitted",
    "effective_width_pt",
    "planned_duration_s",
    "planner_arrival_t",
    "planner_duration",
    "protected_regions",
})
_PLANNING_BOOL_KEYS = frozenset({"reduced_motion", "planner_target_known"})
_PLANNING_NUM_LIST_KEYS = frozenset({"target_rect", "cursor_footprint", "arcs_tried"})


class ProofVerificationError(ValueError):
    """Typed offline recording-proof failure. Never echoes untrusted file contents or secrets."""

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message


class _StrictJsonError(ValueError):
    pass


def _fail(kind: str, message: str) -> None:
    raise ProofVerificationError(kind, message)


def _sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _check_byte_bounds(data: bytes, file_label: str, limit: int, *, allow_empty: bool) -> None:
    if len(data) > limit or (not data and not allow_empty):
        _fail("file_size_out_of_bounds", f"{file_label} is empty or exceeds its size limit")


# ---------------------------------------------------------------- secret scanning & strict JSON


def _has_secret_block(text: str) -> bool:
    low = text.lower()
    at = 0
    while (open_pos := low.find("<secret", at)) >= 0:
        after = open_pos + 7
        if after >= len(low):
            return False
        ch = low[after]
        if ch == ">":
            inner = after + 1
        elif ch.isspace():
            end_pos = low.find(">", after)
            if end_pos < 0:
                at = after
                continue
            inner = end_pos + 1
        else:
            at = after
            continue
        close = _SECRET_CLOSE_RE.search(low, inner)
        if close is None:
            return False
        if close.start() > inner:
            return True
        at = close.end()
    return False


def _value_contains_secret_block(value: Any) -> bool:
    if isinstance(value, str):
        return _has_secret_block(value)
    if isinstance(value, list):
        return any(_value_contains_secret_block(item) for item in value)
    if isinstance(value, dict):
        for k, v in value.items():
            if _has_secret_block(k) or _value_contains_secret_block(v):
                return True
    return False


def _reject_constant(_constant: str) -> Any:
    raise _StrictJsonError("non-finite JSON constant")


def _strict_parse_float(raw: str) -> float:
    val = float(raw)
    if not math.isfinite(val):
        raise _StrictJsonError("non-finite float")
    return val


def _no_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in pairs:
        if k in out:
            raise _StrictJsonError("duplicate JSON object key")
        out[k] = v
    return out


def _parse_json_object(raw: bytes, file_label: str, *, check_secrets: bool) -> dict[str, Any]:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        _fail("invalid_utf8", f"{file_label} is not valid UTF-8")
    if check_secrets and _has_secret_block(text):
        _fail("secret_block_detected", f"{file_label} holds an unredacted secret block")
    try:
        doc = json.loads(
            text,
            parse_constant=_reject_constant,
            parse_float=_strict_parse_float,
            object_pairs_hook=_no_duplicate_keys,
        )
    except ValueError:
        _fail("invalid_json", f"invalid JSON in {file_label}: malformed JSON or duplicate object key")
    if check_secrets and _value_contains_secret_block(doc):
        _fail("secret_block_detected", f"{file_label} holds an unredacted secret block")
    if not isinstance(doc, dict):
        _fail("invalid_json", f"invalid JSON in {file_label}: root value must be a JSON object")
    return doc


def _parse_jsonl_objects(raw: bytes, file_label: str) -> list[dict[str, Any]]:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        _fail("invalid_utf8", f"{file_label} is not valid UTF-8")
    if _has_secret_block(text):
        _fail("secret_block_detected", f"{file_label} holds an unredacted secret block")
    if not text:
        return []
    if not text.endswith("\n"):
        _fail("invalid_jsonl", f"invalid JSONL in {file_label}: non-empty JSONL must end with a trailing newline")
    lines = text[:-1].split("\n")
    if len(lines) > MAX_JSONL_LINES:
        _fail("invalid_jsonl", f"invalid JSONL in {file_label}: exceeds maximum JSONL line count")
    rows: list[dict[str, Any]] = []
    for line in lines:
        try:
            val = json.loads(
                line,
                parse_constant=_reject_constant,
                parse_float=_strict_parse_float,
                object_pairs_hook=_no_duplicate_keys,
            )
        except ValueError:
            _fail(
                "invalid_json",
                f"invalid JSON in {file_label}: malformed JSONL row or duplicate object key",
            )
        if _value_contains_secret_block(val):
            _fail("secret_block_detected", f"{file_label} holds an unredacted secret block")
        if not isinstance(val, dict):
            _fail("invalid_json", f"invalid JSON in {file_label}: JSONL row must be a JSON object")
        rows.append(val)
    return rows


# ---------------------------------------------------------------- primitive validators


def _strict_i64(v: Any) -> int | None:
    if type(v) is int and _I64_MIN <= v <= _I64_MAX:
        return v
    return None


def _strict_u64(v: Any) -> int | None:
    if type(v) is int and 0 <= v <= _U64_MAX:
        return v
    return None


def _finite_f64(v: Any) -> float | None:
    if type(v) not in (int, float):
        return None
    try:
        num = float(v)
    except OverflowError:
        return None
    return num if math.isfinite(num) else None


def _parse_coord(v: Any) -> float | None:
    num = _finite_f64(v)
    if num is not None and abs(num) <= MAX_COORDINATE:
        return num
    return None


def _is_canonical_uuid(v: Any) -> bool:
    return isinstance(v, str) and len(v) == 36 and _UUID_RE.fullmatch(v) is not None


def _is_sha256_hex(v: Any) -> bool:
    return isinstance(v, str) and len(v) == 64 and _SHA256_RE.fullmatch(v) is not None


def _is_token(v: Any) -> bool:
    return isinstance(v, str) and _TOKEN_RE.fullmatch(v) is not None


def _is_ident(v: Any) -> bool:
    return isinstance(v, str) and _IDENT_RE.fullmatch(v) is not None


def _is_point(v: Any) -> bool:
    return isinstance(v, list) and len(v) == 2 and _parse_coord(v[0]) is not None and _parse_coord(v[1]) is not None


def _parse_rect(v: Any) -> list[float] | None:
    if not isinstance(v, list) or len(v) != 4:
        return None
    x = _parse_coord(v[0])
    y = _parse_coord(v[1])
    w = _parse_coord(v[2])
    h = _parse_coord(v[3])
    if x is None or y is None or w is None or h is None or w <= 0.0 or h <= 0.0:
        return None
    return [x, y, w, h]


def _is_positive_scale(v: Any) -> bool:
    if v is None:
        return True
    num = _finite_f64(v)
    return num is not None and num > 0.0


def _is_safe_value(v: Any) -> bool:
    if v is None or type(v) is bool:
        return True
    if _finite_f64(v) is not None:
        return True
    if isinstance(v, str):
        return _is_token(v)
    if isinstance(v, list):
        return all(_is_safe_value(item) for item in v)
    if isinstance(v, dict):
        return all(_is_token(k) and _is_safe_value(x) for k, x in v.items())
    return False


def _is_valid_outcome(v: Any) -> bool:
    if not isinstance(v, str):
        return False
    if v in _GESTURE_OUTCOMES:
        return True
    if ":" not in v:
        return False
    prefix, cause = v.split(":", 1)
    return prefix in _GESTURE_OUTCOME_PREFIXES and (_is_token(cause) or _is_ident(cause))


def _is_valid_planner_version(v: Any) -> bool:
    return isinstance(v, str) and _PLANNER_VERSION_RE.fullmatch(v) is not None


def _is_valid_seed(v: Any) -> bool:
    return isinstance(v, str) and _SEED_RE.fullmatch(v) is not None


def _path_basename(path_str: str) -> str | None:
    name = Path(path_str).name
    if not name or name in (".", ".."):
        return None
    return name


# ---------------------------------------------------------------- take-binding.json


@dataclass
class _ParsedBinding:
    take: str
    clock: str
    window_id: int
    window: list[float]
    content: list[float]
    hashes: dict[str, str]


def _require_binding_hash(doc: dict[str, Any], key: str) -> str:
    val = doc.get(key)
    if not isinstance(val, str):
        _fail("invalid_binding", "invalid take-binding.json: missing or non-string SHA-256 field")
    if not _is_sha256_hex(val):
        _fail("invalid_binding", "invalid take-binding.json: SHA-256 field must be 64 lowercase hex characters")
    return val


def _validate_binding(doc: dict[str, Any]) -> _ParsedBinding:
    if len(doc) != len(_BINDING_KEYS) or not _BINDING_KEYS.issubset(doc.keys()):
        _fail("invalid_binding", "invalid take-binding.json: binding must contain the exact 12 required keys")
    schema = doc.get("schema")
    if not isinstance(schema, str):
        _fail("invalid_binding", "invalid take-binding.json: schema must be a string")
    if schema != BINDING_SCHEMA_V1:
        _fail("invalid_binding", "invalid take-binding.json: unsupported binding schema")
    take = doc.get("take")
    if not _is_canonical_uuid(take):
        _fail("invalid_binding", "invalid take-binding.json: take must be a canonical lowercase UUID")
    clock = doc.get("clock")
    if not isinstance(clock, str) or clock not in _CLOCKS:
        _fail("invalid_binding", "invalid take-binding.json: unsupported host clock")
    window_id = _strict_u64(doc.get("window_id"))
    if window_id is None or window_id == 0:
        _fail("invalid_binding", "invalid take-binding.json: window_id must be a positive integer")
    window = _parse_rect(doc.get("window"))
    if window is None:
        _fail("invalid_binding", "invalid take-binding.json: window must be a finite positive rectangle")
    content = _parse_rect(doc.get("content"))
    if content is None:
        _fail("invalid_binding", "invalid take-binding.json: content must be a finite positive rectangle")
    hashes = {
        "media_sha256": _require_binding_hash(doc, "media_sha256"),
        "capture_sha256": _require_binding_hash(doc, "capture_sha256"),
        "frames_sha256": _require_binding_hash(doc, "frames_sha256"),
        "session_sha256": _require_binding_hash(doc, "session_sha256"),
        "gestures_sha256": _require_binding_hash(doc, "gestures_sha256"),
        "events_sha256": _require_binding_hash(doc, "events_sha256"),
    }
    assert isinstance(take, str)
    assert isinstance(clock, str)
    assert window_id is not None and window is not None and content is not None
    return _ParsedBinding(
        take=take,
        clock=clock,
        window_id=window_id,
        window=window,
        content=content,
        hashes=hashes,
    )


# ---------------------------------------------------------------- take-events.jsonl


@dataclass
class _ActionFacts:
    action_id: str
    target: str
    start_ns: int
    end_ns: int
    gestures: dict[str, str] = field(default_factory=dict)
    releases: dict[str, str] = field(default_factory=dict)
    gesture_kinds: dict[str, str] = field(default_factory=dict)
    gesture_completeness: dict[str, str] = field(default_factory=dict)


@dataclass
class _ValidatedLedger:
    take_start_ns: int
    take_end_ns: int
    take_start_profile: str | None
    actions: dict[str, _ActionFacts]
    interrupted_action_count: int
    total_assessed_gestures: int


def _validate_ledger(rows: list[dict[str, Any]], binding: _ParsedBinding) -> _ValidatedLedger:
    if len(rows) < 2:
        _fail("invalid_ledger", "invalid take-events.jsonl: ledger must contain at least take_start and take_end rows")
    if rows[0].get("what") != "take_start" or rows[-1].get("what") != "take_end":
        _fail("invalid_ledger", "invalid take-events.jsonl: ledger must begin with take_start and end with take_end")

    start_ns = _strict_i64(rows[0].get("host_ns"))
    if start_ns is None:
        _fail("invalid_ledger", "invalid take-events.jsonl: take_start missing integer host_ns")
    end_ns = _strict_i64(rows[-1].get("host_ns"))
    if end_ns is None:
        _fail("invalid_ledger", "invalid take-events.jsonl: take_end missing integer host_ns")
    assert start_ns is not None and end_ns is not None

    actions: dict[str, _ActionFacts] = {}
    current: _ActionFacts | None = None
    referenced_gestures: list[tuple[str, str]] = []
    last_ns = start_ns
    interrupted_action_count = 0
    total_assessed_gestures = 0
    raw_profile = rows[0].get("profile")
    take_start_profile = raw_profile if isinstance(raw_profile, str) else None
    last_idx = len(rows) - 1

    for i, row in enumerate(rows):
        for key in row:
            if key not in _LEDGER_KEYS:
                _fail("invalid_ledger", "invalid take-events.jsonl: ledger row contains an unallowlisted key")

        schema = row.get("schema")
        take = row.get("take")
        clock = row.get("clock")
        what = row.get("what")
        host_ns = _strict_i64(row.get("host_ns"))
        t_s = _finite_f64(row.get("t_s"))
        uncertainty_ns = _strict_i64(row.get("uncertainty_ns"))

        if not isinstance(what, str) or host_ns is None or t_s is None or uncertainty_ns is None:
            _fail("invalid_ledger", "invalid take-events.jsonl: ledger row missing required core fields")
        assert isinstance(what, str) and host_ns is not None and t_s is not None and uncertainty_ns is not None

        expected_t_s = (host_ns - start_ns) / 1e9
        if (
            schema != TAKE_SCHEMA_V1
            or take != binding.take
            or clock != binding.clock
            or what not in _LEDGER_EVENTS
            or host_ns < last_ns
            or t_s != expected_t_s
            or uncertainty_ns < 0
        ):
            _fail(
                "invalid_ledger",
                "invalid take-events.jsonl: ledger row is inconsistent with take metadata or monotonic timing",
            )
        last_ns = host_ns

        for k, v in row.items():
            if k in _LEDGER_ID_KEYS:
                if not _is_canonical_uuid(v):
                    _fail(
                        "invalid_ledger",
                        "invalid take-events.jsonl: ledger identifier field must be a canonical lowercase UUID",
                    )
            elif k not in ("schema", "clock") and not _is_safe_value(v):
                _fail("invalid_ledger", "invalid take-events.jsonl: ledger row carries disallowed free text")

        if what in ("take_start", "take_end"):
            valid_pos = (i == 0 and what == "take_start") or (i == last_idx and what == "take_end")
            if not valid_pos or current is not None or "action_id" in row or "gesture_id" in row:
                _fail(
                    "invalid_ledger",
                    "invalid take-events.jsonl: misplaced take boundary row or boundary carrying action_id/gesture_id",
                )
        elif what == "action_start":
            aid = row.get("action_id")
            if not isinstance(aid, str):
                _fail("invalid_ledger", "invalid take-events.jsonl: action_start missing action_id")
            target = row.get("target")
            if not isinstance(target, str):
                _fail("invalid_ledger", "invalid take-events.jsonl: action_start missing target")
            assert isinstance(aid, str) and isinstance(target, str)
            if current is not None or aid in actions or "gesture_id" in row:
                _fail(
                    "invalid_ledger",
                    "invalid take-events.jsonl: invalid nested, duplicate, or gesture-bearing action_start",
                )
            current = _ActionFacts(action_id=aid, target=target, start_ns=host_ns, end_ns=host_ns)
        else:
            if current is None:
                _fail("invalid_ledger", "invalid take-events.jsonl: ledger action event lies outside an open action")
            assert current is not None
            if row.get("action_id") != current.action_id or row.get("target") != current.target:
                _fail(
                    "invalid_ledger",
                    "invalid take-events.jsonl: ledger event action_id or target disagrees with open action",
                )

            gid = row.get("gesture_id")
            if isinstance(gid, str):
                referenced_gestures.append((current.action_id, gid))
                kind = row.get("kind")
                if isinstance(kind, str):
                    prev_kind = current.gesture_kinds.get(gid)
                    if prev_kind is not None:
                        if prev_kind != kind:
                            _fail("invalid_ledger", "invalid take-events.jsonl: conflicting gesture kind in ledger")
                    else:
                        current.gesture_kinds[gid] = kind
                comp = row.get("completeness")
                if isinstance(comp, str):
                    prev_comp = current.gesture_completeness.get(gid)
                    if prev_comp is not None:
                        if prev_comp != comp:
                            _fail(
                                "invalid_ledger",
                                "invalid take-events.jsonl: conflicting gesture completeness in ledger",
                            )
                    else:
                        current.gesture_completeness[gid] = comp

                if what in ("pointer_arrived", "gesture_unassessed"):
                    if gid in current.gestures:
                        _fail("invalid_ledger", "invalid take-events.jsonl: gesture assessed more than once in ledger")
                    current.gestures[gid] = what
                    total_assessed_gestures += 1
                elif what == "release":
                    rel_status = row.get("status")
                    if rel_status not in ("clean", "uncertain"):
                        _fail(
                            "invalid_ledger",
                            "invalid take-events.jsonl: release event requires status clean or uncertain",
                        )
                    if gid in current.releases:
                        _fail(
                            "invalid_ledger",
                            "invalid take-events.jsonl: duplicate release event for the same gesture",
                        )
                    current.releases[gid] = rel_status
            elif what in ("pointer_arrived", "gesture_unassessed", "release"):
                _fail(
                    "invalid_ledger",
                    "invalid take-events.jsonl: gesture assessment or release event missing gesture_id",
                )

            if what == "action_end":
                status = row.get("status")
                gesture_count = _strict_u64(row.get("gesture_count"))
                if not isinstance(status, str) or gesture_count is None:
                    _fail(
                        "invalid_ledger",
                        "invalid take-events.jsonl: action_end missing valid status or integer gesture_count",
                    )
                if status not in ("returned", "interrupted"):
                    _fail(
                        "invalid_ledger",
                        "invalid take-events.jsonl: action_end status must be returned or interrupted",
                    )
                if gesture_count != len(current.gestures):
                    _fail(
                        "invalid_ledger",
                        "invalid take-events.jsonl: action_end gesture_count disagrees with assessed gestures",
                    )
                if status == "interrupted":
                    interrupted_action_count += 1
                current.end_ns = host_ns
                actions[current.action_id] = current
                current = None

    if current is not None:
        _fail("invalid_ledger", "invalid take-events.jsonl: ledger contains an unclosed action")

    for aid, gid in referenced_gestures:
        act = actions.get(aid)
        if act is None or gid not in act.gestures:
            _fail("invalid_ledger", "invalid take-events.jsonl: ledger gesture event has no assessment")

    return _ValidatedLedger(
        take_start_ns=start_ns,
        take_end_ns=end_ns,
        take_start_profile=take_start_profile,
        actions=actions,
        interrupted_action_count=interrupted_action_count,
        total_assessed_gestures=total_assessed_gestures,
    )


# ---------------------------------------------------------------- pointer-gestures.jsonl


@dataclass
class _PostedSamplesInfo:
    has_move: bool = False
    down_count: int = 0
    up_count: int = 0
    last_event_is_up: bool = False


def _parse_optional_nullable_bool(row: dict[str, Any], key: str) -> bool | None:
    if key not in row or row[key] is None:
        return None
    val = row[key]
    if type(val) is bool:
        return val
    _fail("invalid_gesture", "invalid pointer-gestures.jsonl: gesture boolean flag must be bool or null")
    return None  # unreachable


def _validate_space(v: Any) -> None:
    if isinstance(v, str):
        if _is_token(v):
            return
        _fail("invalid_gesture", "invalid pointer-gestures.jsonl: gesture space token is invalid")
    if not isinstance(v, dict):
        _fail("invalid_gesture", "invalid pointer-gestures.jsonl: gesture space must be a token string or object")
    for key in v:
        if key not in _SPACE_KEYS:
            _fail("invalid_gesture", "invalid pointer-gestures.jsonl: gesture space contains an unexpected key")
    if not _is_token(v.get("coordinates")):
        _fail("invalid_gesture", "invalid pointer-gestures.jsonl: gesture space coordinates must be a token string")
    for k in ("origin", "unit"):
        if k in v and v[k] is not None and not _is_token(v[k]):
            _fail("invalid_gesture", "invalid pointer-gestures.jsonl: gesture space origin or unit must be null or token")


def _validate_planned_samples(v: Any) -> None:
    if not isinstance(v, list):
        _fail("invalid_gesture", "invalid pointer-gestures.jsonl: planned_samples must be an array")
    prev_t: int | None = None
    for item in v:
        if not isinstance(item, dict):
            _fail("invalid_gesture", "invalid pointer-gestures.jsonl: planned_samples item must be an object")
        if len(item) != 3 or not _PLANNED_SAMPLE_KEYS.issubset(item.keys()):
            _fail("invalid_gesture", "invalid pointer-gestures.jsonl: planned_samples item must contain exact keys t_ns, x, y")
        t_ns = _strict_i64(item.get("t_ns"))
        if t_ns is None:
            _fail("invalid_gesture", "invalid pointer-gestures.jsonl: planned_samples t_ns must be an integer")
        if _parse_coord(item.get("x")) is None or _parse_coord(item.get("y")) is None:
            _fail("invalid_gesture", "invalid pointer-gestures.jsonl: planned_samples coordinates are invalid")
        assert t_ns is not None
        if prev_t is not None and t_ns < prev_t:
            _fail("invalid_gesture", "invalid pointer-gestures.jsonl: planned_samples t_ns is not monotonic")
        prev_t = t_ns


def _validate_posted_samples(v: Any, completeness: str, lo: int, hi: int) -> _PostedSamplesInfo:
    if v is None:
        if completeness != "unavailable_sdk_samples":
            _fail(
                "invalid_gesture",
                "invalid pointer-gestures.jsonl: posted_samples may be null only for unavailable_sdk_samples",
            )
        return _PostedSamplesInfo()
    if not isinstance(v, list):
        _fail("invalid_gesture", "invalid pointer-gestures.jsonl: posted_samples must be an array or null")
    prev_t: int | None = None
    info = _PostedSamplesInfo()
    for item in v:
        if not isinstance(item, dict):
            _fail("invalid_gesture", "invalid pointer-gestures.jsonl: posted_samples item must be an object")
        for key in item:
            if key not in _POSTED_SAMPLE_KEYS:
                _fail("invalid_gesture", "invalid pointer-gestures.jsonl: posted_samples item contains an unexpected key")
        t_ns = _strict_i64(item.get("t_ns"))
        if t_ns is None:
            _fail("invalid_gesture", "invalid pointer-gestures.jsonl: posted_samples t_ns must be an integer")
        assert t_ns is not None
        if t_ns < lo or t_ns > hi:
            _fail("invalid_gesture", "invalid pointer-gestures.jsonl: posted_samples t_ns falls outside its action interval")
        if prev_t is not None and t_ns < prev_t:
            _fail("invalid_gesture", "invalid pointer-gestures.jsonl: posted_samples t_ns is not monotonic")
        prev_t = t_ns
        if _parse_coord(item.get("x")) is None or _parse_coord(item.get("y")) is None:
            _fail("invalid_gesture", "invalid pointer-gestures.jsonl: posted_samples coordinates are invalid")
        event = item.get("event")
        if not isinstance(event, str):
            _fail("invalid_gesture", "invalid pointer-gestures.jsonl: posted_samples missing event string")
        if event not in _POST_EVENTS:
            _fail("invalid_gesture", "invalid pointer-gestures.jsonl: posted_samples has an invalid event kind")
        if "backing_scale" in item and not _is_positive_scale(item["backing_scale"]):
            _fail("invalid_gesture", "invalid pointer-gestures.jsonl: posted_samples backing_scale is invalid")
        if "post_returned_ns" in item and item["post_returned_ns"] is not None:
            ret_ns = _strict_i64(item["post_returned_ns"])
            if ret_ns is None:
                _fail("invalid_gesture", "invalid pointer-gestures.jsonl: posted_samples post_returned_ns must be an integer")
            assert ret_ns is not None
            if ret_ns < lo or ret_ns > hi or ret_ns < t_ns:
                _fail(
                    "invalid_gesture",
                    "invalid pointer-gestures.jsonl: posted_samples post_returned_ns outside action or before t_ns",
                )
        if event == "move":
            info.has_move = True
        elif event == "down":
            info.down_count += 1
        elif event == "up":
            info.up_count += 1
        info.last_event_is_up = event == "up"
    return info


def _validate_displays(v: Any) -> None:
    if not isinstance(v, list):
        _fail("invalid_gesture", "invalid pointer-gestures.jsonl: displays must be an array")
    for item in v:
        if not isinstance(item, dict):
            _fail("invalid_gesture", "invalid pointer-gestures.jsonl: display entry must be an object")
        for key in item:
            if key not in _DISPLAY_KEYS:
                _fail("invalid_gesture", "invalid pointer-gestures.jsonl: display entry contains an unexpected key")
        if "id" in item and item["id"] is not None and _strict_i64(item["id"]) is None:
            _fail("invalid_gesture", "invalid pointer-gestures.jsonl: display id must be null or integer")
        if "bounds" in item and item["bounds"] is not None and _parse_rect(item["bounds"]) is None:
            _fail("invalid_gesture", "invalid pointer-gestures.jsonl: display bounds must be null or valid rect")
        if "backing_scale" in item and not _is_positive_scale(item["backing_scale"]):
            _fail("invalid_gesture", "invalid pointer-gestures.jsonl: display backing_scale is invalid")


def _validate_post_errors(v: Any) -> bool:
    if not isinstance(v, list):
        _fail("invalid_gesture", "invalid pointer-gestures.jsonl: post_errors must be an array")
    for item in v:
        if not isinstance(item, dict):
            _fail("invalid_gesture", "invalid pointer-gestures.jsonl: post_errors item must be an object")
        for key in item:
            if key not in _POST_ERROR_KEYS:
                _fail("invalid_gesture", "invalid pointer-gestures.jsonl: post_errors item contains an unexpected key")
        if _strict_i64(item.get("t_ns")) is None:
            _fail("invalid_gesture", "invalid pointer-gestures.jsonl: post_errors t_ns must be an integer")
        if not isinstance(item.get("event"), str) or item["event"] not in _POST_EVENTS:
            _fail("invalid_gesture", "invalid pointer-gestures.jsonl: post_errors event is invalid")
        if not _is_ident(item.get("error")):
            _fail("invalid_gesture", "invalid pointer-gestures.jsonl: post_errors error must be an identifier")
        for ck in ("x", "y"):
            if ck in item and item[ck] is not None and _parse_coord(item[ck]) is None:
                _fail("invalid_gesture", "invalid pointer-gestures.jsonl: post_errors coordinate is invalid")
    return len(v) > 0


def _validate_dwell(
    v: Any,
    lo: int,
    hi: int,
    is_moving_dwell_approach: bool,
    take_start_profile: str | None,
) -> tuple[float, float] | None:
    if not isinstance(v, dict):
        _fail("invalid_gesture", "invalid pointer-gestures.jsonl: dwell must be an object")
    for key in v:
        if key not in _DWELL_KEYS:
            _fail("invalid_gesture", "invalid pointer-gestures.jsonl: dwell contains an unexpected key")

    planned_s: float | None = None
    if v.get("planned_s") is not None:
        num = _finite_f64(v["planned_s"])
        if num is None:
            _fail("invalid_gesture", "invalid pointer-gestures.jsonl: dwell planned_s must be a finite number")
        assert num is not None
        if num < 0.0:
            _fail("invalid_gesture", "invalid pointer-gestures.jsonl: dwell planned_s must be non-negative")
        planned_s = num

    actual_s: float | None = None
    if v.get("actual_s") is not None:
        num = _finite_f64(v["actual_s"])
        if num is None:
            _fail("invalid_gesture", "invalid pointer-gestures.jsonl: dwell actual_s must be a finite number")
        assert num is not None
        if num < 0.0:
            _fail("invalid_gesture", "invalid pointer-gestures.jsonl: dwell actual_s must be non-negative")
        actual_s = num

    has_start = "start_ns" in v
    has_end = "end_ns" in v
    if has_start or has_end:
        start_ns = _strict_i64(v.get("start_ns"))
        end_ns = _strict_i64(v.get("end_ns"))
        if start_ns is None or end_ns is None:
            _fail(
                "invalid_gesture",
                "invalid pointer-gestures.jsonl: dwell start_ns and end_ns must both be integers when present",
            )
        assert start_ns is not None and end_ns is not None
        if start_ns < lo or start_ns > hi or end_ns < lo or end_ns > hi or start_ns > end_ns:
            _fail(
                "invalid_gesture",
                "invalid pointer-gestures.jsonl: dwell interval falls outside its action or goes backwards",
            )

    if any(k in v for k in ("capture_fps", "base_dwell_s", "minimum_frames")):
        if not is_moving_dwell_approach:
            _fail(
                "invalid_gesture",
                "invalid pointer-gestures.jsonl: capture dwell fields are only valid on moving arrived approaches",
            )
        if take_start_profile == "legacy":
            _fail("invalid_gesture", "invalid pointer-gestures.jsonl: capture dwell cannot pair with the legacy profile")
        min_frames = _strict_i64(v.get("minimum_frames"))
        capture_fps = _finite_f64(v.get("capture_fps"))
        base_dwell_s = _finite_f64(v.get("base_dwell_s"))
        if (
            min_frames is None
            or capture_fps is None
            or base_dwell_s is None
            or planned_s is None
            or actual_s is None
        ):
            _fail("invalid_gesture", "invalid pointer-gestures.jsonl: capture dwell is missing required numeric fields")
        assert min_frames is not None and capture_fps is not None and base_dwell_s is not None and planned_s is not None
        if not has_start or not has_end:
            _fail("invalid_gesture", "invalid pointer-gestures.jsonl: capture dwell requires start_ns and end_ns")
        if (
            min_frames != _MINIMUM_DWELL_FRAMES
            or not (_MIN_CAPTURE_FPS <= capture_fps <= _MAX_CAPTURE_FPS)
            or base_dwell_s < 0.0
        ):
            _fail("invalid_gesture", "invalid pointer-gestures.jsonl: capture dwell settings are out of allowed range")
        expected_planned = max(base_dwell_s, float(_MINIMUM_DWELL_FRAMES) / capture_fps)
        if planned_s != expected_planned:
            _fail(
                "invalid_gesture",
                "invalid pointer-gestures.jsonl: capture dwell planned_s disagrees with base_dwell_s and capture_fps",
            )
        return (capture_fps, base_dwell_s)
    return None


def _validate_planning(v: Any, take_start_profile: str | None) -> None:
    if not isinstance(v, dict):
        _fail("invalid_gesture", "invalid pointer-gestures.jsonl: planning must be an object")
    for key, val in v.items():
        if key in _PLANNING_NUM_KEYS:
            if val is not None and _finite_f64(val) is None:
                _fail("invalid_gesture", "invalid pointer-gestures.jsonl: planning numeric field is invalid")
        elif key in _PLANNING_BOOL_KEYS:
            if type(val) is not bool:
                _fail("invalid_gesture", "invalid pointer-gestures.jsonl: planning boolean field must be a boolean")
        elif key in _PLANNING_NUM_LIST_KEYS:
            if val is not None:
                if not isinstance(val, list):
                    _fail("invalid_gesture", "invalid pointer-gestures.jsonl: planning numeric list field must be an array")
                if not all(_finite_f64(x) is not None for x in val):
                    _fail(
                        "invalid_gesture",
                        "invalid pointer-gestures.jsonl: planning numeric list contains a non-finite element",
                    )
        elif key == "keep_outs":
            if not isinstance(val, list):
                _fail("invalid_gesture", "invalid pointer-gestures.jsonl: planning keep_outs must be an array of rectangles")
            if not all(_parse_rect(box) is not None for box in val):
                _fail("invalid_gesture", "invalid pointer-gestures.jsonl: planning keep_outs contains an invalid rectangle")
        elif key == "arcs_rejected":
            if not isinstance(val, list):
                _fail("invalid_gesture", "invalid pointer-gestures.jsonl: planning arcs_rejected must be an array")
            for item in val:
                if not isinstance(item, dict):
                    _fail("invalid_gesture", "invalid pointer-gestures.jsonl: planning arcs_rejected item must be an object")
                if len(item) != 1 or _finite_f64(item.get("arc")) is None:
                    _fail(
                        "invalid_gesture",
                        "invalid pointer-gestures.jsonl: planning arcs_rejected item must have finite arc field",
                    )
        elif key == "timing":
            if not isinstance(val, str) or val not in _TIMING_CHOICES:
                _fail("invalid_gesture", "invalid pointer-gestures.jsonl: planning timing is not an allowed timing enum")
        elif key == "profile":
            if not isinstance(val, str):
                _fail("invalid_gesture", "invalid pointer-gestures.jsonl: planning profile must be a string")
            if val not in _PROFILE_NAMES:
                _fail("invalid_gesture", "invalid pointer-gestures.jsonl: planning profile is not an allowed profile name")
            if take_start_profile is not None and val != take_start_profile:
                _fail("invalid_gesture", "invalid pointer-gestures.jsonl: planning profile disagrees with take_start profile")
        elif key == "planner":
            if not isinstance(val, str) or val not in _PLANNERS:
                _fail(
                    "invalid_gesture",
                    "invalid pointer-gestures.jsonl: planning planner is not an allowed planner identifier",
                )
        elif key == "planner_version":
            if not _is_valid_planner_version(val):
                _fail("invalid_gesture", "invalid pointer-gestures.jsonl: planning planner_version format is invalid")
        elif key == "seed":
            if not _is_valid_seed(val):
                _fail("invalid_gesture", "invalid pointer-gestures.jsonl: planning seed format is invalid")
        else:
            _fail("invalid_gesture", "invalid pointer-gestures.jsonl: planning contains an unallowlisted key")


def _validate_gestures(
    rows: list[dict[str, Any]],
    binding: _ParsedBinding,
    ledger: _ValidatedLedger,
) -> tuple[int, int]:
    if not rows:
        _fail("invalid_gesture", "invalid pointer-gestures.jsonl: pointer-gestures.jsonl must contain at least one gesture")

    seen: set[str] = set()
    unassessed_gesture_count = 0
    capture_dwell_decl: tuple[float, float] | None = None
    moving_approaches_without_capture_dwell = False

    for row in rows:
        for key in row:
            if key not in _GESTURE_ALLOWED_KEYS:
                _fail("invalid_gesture", "invalid pointer-gestures.jsonl: pointer gesture contains an unallowlisted key")

        take = row.get("take")
        aid = row.get("action_id")
        if not isinstance(take, str) or not isinstance(aid, str):
            _fail("invalid_gesture", "invalid pointer-gestures.jsonl: gesture missing take or action_id")
        if take != binding.take:
            _fail("invalid_gesture", "invalid pointer-gestures.jsonl: gesture take disagrees with take-binding.json")
        act = ledger.actions.get(aid)
        if act is None:
            _fail("invalid_gesture", "invalid pointer-gestures.jsonl: gesture action_id not present in ledger")
        assert act is not None

        gid = row.get("gesture_id")
        if not _is_canonical_uuid(gid):
            _fail("invalid_gesture", "invalid pointer-gestures.jsonl: gesture_id must be a canonical lowercase UUID")
        assert isinstance(gid, str)
        if gid in seen:
            _fail("invalid_gesture", "invalid pointer-gestures.jsonl: duplicate gesture_id in pointer-gestures.jsonl")
        assessment = act.gestures.get(gid)
        if assessment is None:
            _fail("invalid_gesture", "invalid pointer-gestures.jsonl: gesture_id is not assessed in its ledger action")
        seen.add(gid)
        if assessment == "gesture_unassessed":
            unassessed_gesture_count += 1

        if row.get("label") != act.target:
            _fail("invalid_gesture", "invalid pointer-gestures.jsonl: gesture label disagrees with action target UUID")

        schema = row.get("schema")
        clock = row.get("clock")
        timestamp_unit = row.get("timestamp_unit")
        kind = row.get("kind")
        outcome = row.get("outcome")
        completeness = row.get("completeness")
        geometry_complete = row.get("geometry_complete")
        has_scale = "backing_scale" in row
        scale = row.get("backing_scale")

        if (
            not isinstance(kind, str)
            or not isinstance(outcome, str)
            or not isinstance(completeness, str)
            or type(geometry_complete) is not bool
            or not has_scale
        ):
            _fail("invalid_gesture", "invalid pointer-gestures.jsonl: gesture missing required core fields")
        assert isinstance(kind, str) and isinstance(outcome, str) and isinstance(completeness, str)
        assert type(geometry_complete) is bool

        if (
            schema != GESTURE_SCHEMA_V1
            or clock != binding.clock
            or timestamp_unit != "ns"
            or not _is_token(kind)
            or not _is_valid_outcome(outcome)
            or completeness not in _GESTURE_COMPLETENESS
            or not _is_positive_scale(scale)
            or (geometry_complete and scale is None)
        ):
            _fail("invalid_gesture", "invalid pointer-gestures.jsonl: gesture core fields are malformed")

        ledger_kind = act.gesture_kinds.get(gid)
        if ledger_kind is not None and ledger_kind != kind:
            _fail("invalid_gesture", "invalid pointer-gestures.jsonl: gesture kind disagrees with ledger assessment")
        ledger_comp = act.gesture_completeness.get(gid)
        if ledger_comp is not None and ledger_comp != completeness:
            _fail(
                "invalid_gesture",
                "invalid pointer-gestures.jsonl: gesture completeness disagrees with ledger assessment",
            )

        lo, hi = act.start_ns, act.end_ns

        for k in _POINT_KEYS:
            if k in row and row[k] is not None and not _is_point(row[k]):
                _fail("invalid_gesture", "invalid pointer-gestures.jsonl: gesture point field is malformed")

        for k in _NS_KEYS:
            if k in row and row[k] is not None:
                ns = _strict_i64(row[k])
                if ns is None:
                    _fail("invalid_gesture", "invalid pointer-gestures.jsonl: gesture timestamp field must be an integer")
                assert ns is not None
                if k in ("recording_started_ns", "final_measured_ns") and not (lo <= ns <= hi):
                    _fail(
                        "invalid_gesture",
                        "invalid pointer-gestures.jsonl: gesture timestamp falls outside its action interval",
                    )

        if "clock_mapping_uncertainty_ns" in row and row["clock_mapping_uncertainty_ns"] is not None:
            unc = _strict_i64(row["clock_mapping_uncertainty_ns"])
            if unc is None or unc < 0:
                _fail(
                    "invalid_gesture",
                    "invalid pointer-gestures.jsonl: clock_mapping_uncertainty_ns must be a non-negative integer",
                )

        if "space" in row:
            _validate_space(row["space"])
        if "planned_samples" in row:
            _validate_planned_samples(row["planned_samples"])

        posted_info = (
            _validate_posted_samples(row["posted_samples"], completeness, lo, hi)
            if "posted_samples" in row
            else _PostedSamplesInfo()
        )

        if "displays" in row:
            _validate_displays(row["displays"])
        has_post_errors = _validate_post_errors(row["post_errors"]) if "post_errors" in row else False

        for k in ("metadata_error", "final_measurement_error"):
            if k in row and not _is_ident(row[k]):
                _fail("invalid_gesture", "invalid pointer-gestures.jsonl: gesture error field must be an exception identifier")

        claim_kept = _parse_optional_nullable_bool(row, "claim_kept")
        extra_release = _parse_optional_nullable_bool(row, "extra_release")

        if "target_rect" in row and row["target_rect"] is not None and _parse_rect(row["target_rect"]) is None:
            _fail("invalid_gesture", "invalid pointer-gestures.jsonl: gesture target_rect is malformed")

        for k in ("posted", "max_gap_s"):
            if k in row and row[k] is not None and _finite_f64(row[k]) is None:
                _fail("invalid_gesture", "invalid pointer-gestures.jsonl: gesture numeric summary field is malformed")

        if "lateness_s" in row and row["lateness_s"] is not None:
            lat = row["lateness_s"]
            if not isinstance(lat, list):
                _fail("invalid_gesture", "invalid pointer-gestures.jsonl: gesture lateness_s must be an array of finite numbers")
            for x in lat:
                fx = _finite_f64(x)
                if fx is None or abs(fx) > 1.0e6:
                    _fail("invalid_gesture", "invalid pointer-gestures.jsonl: gesture lateness_s contains an invalid value")

        if "causes" in row and row["causes"] is not None:
            causes = row["causes"]
            if not (isinstance(causes, (list, dict)) and _is_safe_value(causes)):
                _fail(
                    "invalid_gesture",
                    "invalid pointer-gestures.jsonl: gesture causes must be null or a free-text-free container",
                )

        if kind == "drag":
            release_status = act.releases.get(gid)
            if release_status is None:
                _fail("invalid_gesture", "invalid pointer-gestures.jsonl: drag gesture is missing a release event in ledger")
            clean_drag = (
                outcome == "dropped"
                and completeness == "complete"
                and not has_post_errors
                and claim_kept is not True
                and extra_release is not True
                and posted_info.down_count == 1
                and posted_info.up_count == 1
                and posted_info.last_event_is_up
            )
            if release_status == "clean" and not clean_drag:
                _fail(
                    "invalid_gesture",
                    "invalid pointer-gestures.jsonl: clean drag release in ledger contradicts gesture evidence",
                )
            if assessment == "pointer_arrived" and (release_status != "clean" or not clean_drag):
                _fail("invalid_gesture", "invalid pointer-gestures.jsonl: drag pointer_arrived requires clean release evidence")

        is_moving_dwell_approach = (
            kind == "approach" and posted_info.has_move and outcome in ("arrived", "exception:dwell")
        )
        if "dwell" in row:
            decl = _validate_dwell(row["dwell"], lo, hi, is_moving_dwell_approach, ledger.take_start_profile)
            if decl is not None:
                if capture_dwell_decl is not None:
                    if capture_dwell_decl != decl:
                        _fail(
                            "invalid_gesture",
                            "invalid pointer-gestures.jsonl: capture dwell settings differ across gestures in one take",
                        )
                else:
                    capture_dwell_decl = decl
            elif is_moving_dwell_approach:
                moving_approaches_without_capture_dwell = True
        elif is_moving_dwell_approach:
            moving_approaches_without_capture_dwell = True

        if "planning" in row:
            _validate_planning(row["planning"], ledger.take_start_profile)

    if capture_dwell_decl is not None and moving_approaches_without_capture_dwell:
        _fail(
            "invalid_gesture",
            "invalid pointer-gestures.jsonl: moving approach gesture is missing declared capture dwell metadata",
        )
    if len(seen) != ledger.total_assessed_gestures:
        _fail(
            "invalid_gesture",
            "invalid pointer-gestures.jsonl: assessed ledger gesture is missing from pointer-gestures.jsonl",
        )
    return len(seen), unassessed_gesture_count


# ---------------------------------------------------------------- session.jsonl


def _is_valid_dispatched(v: Any) -> bool:
    return v is None or type(v) is bool or (isinstance(v, str) and v in ("unknown", "ambiguous"))


def _validate_session_coverage(v: Any) -> None:
    if not isinstance(v, dict):
        _fail("invalid_session", "invalid session.jsonl: coverage must be an object")
    if len(v) != 1 or "omitted" not in v:
        _fail("invalid_session", "invalid session.jsonl: coverage must contain only omitted")
    omitted = v["omitted"]
    if not isinstance(omitted, dict):
        _fail("invalid_session", "invalid session.jsonl: coverage.omitted must be an object")
    if len(omitted) != 1 or "elements_incomplete" not in omitted:
        _fail("invalid_session", "invalid session.jsonl: coverage.omitted must contain only elements_incomplete")
    inc = omitted["elements_incomplete"]
    inc_i64 = _strict_i64(inc)
    if type(inc) is not bool and (inc_i64 is None or inc_i64 < 0):
        _fail(
            "invalid_session",
            "invalid session.jsonl: coverage elements_incomplete must be bool or non-negative integer",
        )


def _validate_session(rows: list[dict[str, Any]], binding: _ParsedBinding, ledger: _ValidatedLedger) -> None:
    last_t: float | None = None
    last_step: int | None = None

    for row in rows:
        for key in row:
            if key not in _SESSION_ALLOWED_KEYS:
                _fail("invalid_session", "invalid session.jsonl: session row contains an unallowlisted key")

        kind = row.get("kind")
        if not isinstance(kind, str):
            _fail("invalid_session", "invalid session.jsonl: session row missing string kind")
        if kind not in _SESSION_KINDS:
            _fail("invalid_session", "invalid session.jsonl: session row has an unsupported kind")

        if "take" in row and row["take"] != binding.take:
            _fail("invalid_session", "invalid session.jsonl: session row belongs to another take")

        if kind in _SESSION_ACTION_KINDS or "action_id" in row:
            aid = row.get("action_id")
            if row.get("take") != binding.take or not isinstance(aid, str) or aid not in ledger.actions:
                _fail("invalid_session", "invalid session.jsonl: session action row is not joined to the take ledger")

        t = _finite_f64(row.get("t"))
        if t is None:
            _fail("invalid_session", "invalid session.jsonl: session row missing finite t")
        assert t is not None
        if t < 0.0:
            _fail("invalid_session", "invalid session.jsonl: session row t must be non-negative")
        if last_t is not None and t < last_t:
            _fail("invalid_session", "invalid session.jsonl: session row t goes backwards")
        last_t = t

        step_raw = row.get("step")
        if step_raw is None:
            if kind not in ("stopped", "projection_repair"):
                _fail("invalid_session", "invalid session.jsonl: session row missing required step")
        else:
            step = _strict_i64(step_raw)
            if step is None:
                _fail("invalid_session", "invalid session.jsonl: session row step must be a non-negative integer")
            assert step is not None
            if step < 0:
                _fail("invalid_session", "invalid session.jsonl: session row step must be non-negative")
            if last_step is not None and step < last_step:
                _fail("invalid_session", "invalid session.jsonl: session row step goes backwards")
            last_step = step

        has_effect = "effect" in row
        if kind == "receipt":
            eff = row.get("effect")
            if not isinstance(eff, str):
                _fail("invalid_session", "invalid session.jsonl: receipt row missing string effect")
            if eff not in _SESSION_EFFECTS:
                _fail("invalid_session", "invalid session.jsonl: receipt row has unsupported effect value")
        elif has_effect:
            _fail("invalid_session", "invalid session.jsonl: effect is only allowed on receipt rows")

        if "dispatched" in row:
            if kind not in _SESSION_DISPATCH_KINDS:
                _fail("invalid_session", "invalid session.jsonl: dispatched is not allowed on this session kind")
            disp = row["dispatched"]
            if not _is_valid_dispatched(disp):
                _fail("invalid_session", "invalid session.jsonl: session row has invalid dispatched value")
            if kind == "receipt" and disp is False and row.get("effect") in ("confirmed", "partial"):
                _fail(
                    "invalid_session",
                    "invalid session.jsonl: receipt claims confirmed or partial effect while dispatched is false",
                )

        if "band" in row:
            if kind != "done":
                _fail("invalid_session", "invalid session.jsonl: band is only allowed on done rows")
            if row["band"] is not None and not _is_token(row["band"]):
                _fail("invalid_session", "invalid session.jsonl: done band must be null or token")

        if "coverage" in row:
            if kind not in ("observation", "attempted_action"):
                _fail(
                    "invalid_session",
                    "invalid session.jsonl: coverage is only allowed on observation or attempted_action rows",
                )
            _validate_session_coverage(row["coverage"])

        for k in _SESSION_CODE_KEYS:
            if k in row and not _is_token(row[k]):
                _fail("invalid_session", "invalid session.jsonl: session code field must be a token string")


# ---------------------------------------------------------------- external recorder artifacts


def _is_evidenced(v: Any, *, observed: bool) -> bool:
    if not isinstance(v, dict) or "value" not in v:
        return False
    src = v.get("source")
    if not isinstance(src, str):
        return False
    return src in (_EVIDENCE_SOURCES_OBSERVED if observed else _EVIDENCE_SOURCES_ANY)


def _validate_capture_record(doc: dict[str, Any], binding: _ParsedBinding, media_filename: str) -> int | None:
    if _strict_i64(doc.get("version")) is None:
        _fail("invalid_capture_record", "invalid capture record: capture record missing integer version")
    target = doc.get("target")
    if not isinstance(target, dict):
        _fail("invalid_capture_record", "invalid capture record: capture record missing target object")
    assert isinstance(target, dict)
    if not isinstance(target.get("bundle_id"), str):
        _fail("invalid_capture_record", "invalid capture record: capture target missing bundle_id string")
    target_window_id = _strict_u64(target.get("window_id"))
    if target_window_id is None or target_window_id == 0:
        _fail("invalid_capture_record", "invalid capture record: capture target window_id must be a positive integer")

    for field_name in ("cursor", "canvas", "fps", "refresh_hz"):
        if not _is_evidenced(doc.get(field_name), observed=False):
            _fail("invalid_capture_record", "invalid capture record: capture record missing evidenced metadata field")

    path_str = doc.get("path")
    if not isinstance(path_str, str):
        _fail("invalid_capture_record", "invalid capture record: capture record missing string path")
    assert isinstance(path_str, str)

    if (
        _strict_i64(doc.get("start_wall_unix_ns")) is None
        or _strict_i64(doc.get("stop_wall_unix_ns")) is None
        or not isinstance(doc.get("launch_mode"), dict)
    ):
        _fail(
            "invalid_capture_record",
            "invalid capture record: capture record missing wall timestamps or launch_mode object",
        )

    if doc.get("finalize_error") is not None:
        _fail("invalid_capture_record", "invalid capture record: capture record has non-null finalize_error")

    for field_name in ("scale", "encoder", "profile", "audio_source"):
        if not _is_evidenced(doc.get(field_name), observed=True):
            _fail("invalid_capture_record", "invalid capture record: capture record missing observed finalized field")

    if doc.get("stop_reason") != "requested":
        _fail("invalid_capture_record", "invalid capture record: capture stop_reason must be requested")

    if target_window_id != binding.window_id:
        _fail(
            "invalid_capture_record",
            "invalid capture record: capture target window_id disagrees with take-binding.json",
        )

    doc_basename = _path_basename(path_str)
    if not media_filename or doc_basename != media_filename:
        _fail(
            "invalid_capture_record",
            "invalid capture record: capture record path basename disagrees with media filename",
        )

    stop_raw = doc.get("capture_stop_host_ticks")
    if stop_raw is None:
        return None
    stop_ticks = _strict_u64(stop_raw)
    if stop_ticks is None:
        _fail("invalid_capture_record", "invalid capture record: capture_stop_host_ticks must be a non-negative integer")
    return stop_ticks


def _validate_frames_file(
    doc: dict[str, Any],
    take_start_ns: int,
    take_end_ns: int,
    stop_host_ticks: int | None,
) -> None:
    if _strict_i64(doc.get("version")) is None:
        _fail("invalid_frames", "invalid frames file: frames file missing integer version")
    timescale = _strict_i64(doc.get("timescale"))
    if timescale is None:
        _fail("invalid_frames", "invalid frames file: frames file missing integer timescale")
    assert timescale is not None
    if timescale <= 0:
        _fail("invalid_frames", "invalid frames file: frames timescale must be positive")

    tb = doc.get("timebase")
    if not isinstance(tb, dict):
        _fail("invalid_frames", "invalid frames file: frames file missing timebase object")
    assert isinstance(tb, dict)
    num = _strict_u64(tb.get("num"))
    if num is None:
        _fail("invalid_frames", "invalid frames file: frames timebase.num must be a positive integer")
    den = _strict_u64(tb.get("den"))
    if den is None:
        _fail("invalid_frames", "invalid frames file: frames timebase.den must be a positive integer")
    assert num is not None and den is not None
    if num == 0 or den == 0:
        _fail("invalid_frames", "invalid frames file: frames timebase num and den must be positive")

    pairs = doc.get("clock_pairs")
    if not isinstance(pairs, list):
        _fail("invalid_frames", "invalid frames file: frames file missing clock_pairs array")
    if not pairs:
        _fail("invalid_frames", "invalid frames file: frames clock_pairs must not be empty")
    for pair in pairs:
        if not isinstance(pair, dict):
            _fail("invalid_frames", "invalid frames file: clock_pairs entry must be an object")
        if _strict_i64(pair.get("host_ticks")) is None or _strict_i64(pair.get("wall_unix_ns")) is None:
            _fail("invalid_frames", "invalid frames file: clock_pairs entry missing integer host_ticks or wall_unix_ns")

    rows = doc.get("rows")
    if not isinstance(rows, list):
        _fail("invalid_frames", "invalid frames file: frames file missing rows array")
    if not rows:
        _fail("invalid_frames", "invalid frames file: frames rows must not be empty")

    prev_index: int | None = None
    prev_ticks: int | None = None
    first_ticks: int | None = None
    last_row_ticks = 0

    for row in rows:
        if not isinstance(row, dict):
            _fail("invalid_frames", "invalid frames file: frame row must be an object")
        idx = _strict_i64(row.get("index"))
        if idx is None:
            _fail("invalid_frames", "invalid frames file: frame row missing integer index")
        if _strict_i64(row.get("pts")) is None:
            _fail("invalid_frames", "invalid frames file: frame row missing integer pts")
        ticks = _strict_u64(row.get("display_host_ticks"))
        if ticks is None:
            _fail("invalid_frames", "invalid frames file: frame row display_host_ticks must be a non-negative integer")
        assert idx is not None and ticks is not None
        if prev_index is not None and idx <= prev_index:
            _fail("invalid_frames", "invalid frames file: frame row indices must be strictly increasing")
        if prev_ticks is not None and ticks < prev_ticks:
            _fail("invalid_frames", "invalid frames file: frame display_host_ticks goes backwards")
        if first_ticks is None:
            first_ticks = ticks
        prev_index = idx
        prev_ticks = ticks
        last_row_ticks = ticks

    assert first_ticks is not None
    if stop_host_ticks is not None:
        if stop_host_ticks < last_row_ticks:
            _fail("invalid_frames", "invalid frames file: capture_stop_host_ticks precedes last recorded frame")
        last_ticks = stop_host_ticks
    else:
        last_ticks = last_row_ticks

    first_prod = first_ticks * num
    last_prod = last_ticks * num
    if first_prod >= (1 << 128) or last_prod >= (1 << 128):
        _fail("invalid_frames", "invalid frames file: host clock conversion overflow")
    first_ns = (first_prod + den - 1) // den
    last_ns = last_prod // den

    if take_start_ns < 0 or take_end_ns < 0 or not (first_ns <= take_start_ns <= take_end_ns <= last_ns):
        _fail("invalid_frames", "invalid frames file: take timestamps fall outside recorded frames on host clock")


def _validate_external_recorder(
    media_filename: str,
    media: bytes,
    capture: bytes,
    frames: bytes,
    binding: _ParsedBinding,
    take_start_ns: int,
    take_end_ns: int,
) -> None:
    _check_byte_bounds(media, "media", MAX_MEDIA_BYTES, allow_empty=False)
    _check_byte_bounds(capture, "capture.json", MAX_SIDECAR_BYTES, allow_empty=False)
    _check_byte_bounds(frames, "frames.json", MAX_SIDECAR_BYTES, allow_empty=False)

    if _sha256_hex(media) != binding.hashes["media_sha256"]:
        _fail("hash_mismatch", "SHA-256 digest mismatch for media")
    if _sha256_hex(capture) != binding.hashes["capture_sha256"]:
        _fail("hash_mismatch", "SHA-256 digest mismatch for capture.json")
    if _sha256_hex(frames) != binding.hashes["frames_sha256"]:
        _fail("hash_mismatch", "SHA-256 digest mismatch for frames.json")

    capture_doc = _parse_json_object(capture, "capture.json", check_secrets=False)
    frames_doc = _parse_json_object(frames, "frames.json", check_secrets=False)

    stop_host_ticks = _validate_capture_record(capture_doc, binding, media_filename)
    _validate_frames_file(frames_doc, take_start_ns, take_end_ns, stop_host_ticks)


# ---------------------------------------------------------------- public twin entrypoint


def verify_take_proof_bytes(
    binding: bytes,
    session: bytes,
    gestures: bytes,
    events: bytes,
    *,
    media_filename: str | None = None,
    media: bytes | None = None,
    capture: bytes | None = None,
    frames: bytes | None = None,
) -> dict[str, Any]:
    """Verify the raw bytes of a four-file exported take proof and optional external recorder bytes."""
    ext_parts = (media_filename, media, capture, frames)
    has_any_ext = any(part is not None for part in ext_parts)
    has_all_ext = all(part is not None for part in ext_parts)
    if has_any_ext and not has_all_ext:
        _fail(
            "invalid_capture_record",
            "invalid capture record: external recorder requires media_filename, media, capture, and frames together",
        )

    _check_byte_bounds(binding, "take-binding.json", MAX_SIDECAR_BYTES, allow_empty=False)
    _check_byte_bounds(session, "session.jsonl", MAX_SIDECAR_BYTES, allow_empty=True)
    _check_byte_bounds(gestures, "pointer-gestures.jsonl", MAX_SIDECAR_BYTES, allow_empty=False)
    _check_byte_bounds(events, "take-events.jsonl", MAX_SIDECAR_BYTES, allow_empty=False)

    binding_doc = _parse_json_object(binding, "take-binding.json", check_secrets=True)
    parsed_binding = _validate_binding(binding_doc)

    if _sha256_hex(session) != parsed_binding.hashes["session_sha256"]:
        _fail("hash_mismatch", "SHA-256 digest mismatch for session.jsonl")
    if _sha256_hex(gestures) != parsed_binding.hashes["gestures_sha256"]:
        _fail("hash_mismatch", "SHA-256 digest mismatch for pointer-gestures.jsonl")
    if _sha256_hex(events) != parsed_binding.hashes["events_sha256"]:
        _fail("hash_mismatch", "SHA-256 digest mismatch for take-events.jsonl")

    event_rows = _parse_jsonl_objects(events, "take-events.jsonl")
    gesture_rows = _parse_jsonl_objects(gestures, "pointer-gestures.jsonl")
    session_rows = _parse_jsonl_objects(session, "session.jsonl")

    ledger = _validate_ledger(event_rows, parsed_binding)
    gesture_count, unassessed_gesture_count = _validate_gestures(gesture_rows, parsed_binding, ledger)
    _validate_session(session_rows, parsed_binding, ledger)

    external_recorder_verified = False
    if has_all_ext:
        assert (
            media_filename is not None
            and media is not None
            and capture is not None
            and frames is not None
        )
        _validate_external_recorder(
            media_filename,
            media,
            capture,
            frames,
            parsed_binding,
            ledger.take_start_ns,
            ledger.take_end_ns,
        )
        external_recorder_verified = True

    return {
        "structural_only": True,
        "take_id": parsed_binding.take,
        "clock": parsed_binding.clock,
        "window_id": parsed_binding.window_id,
        "window": list(parsed_binding.window),
        "content": list(parsed_binding.content),
        "take_start_ns": ledger.take_start_ns,
        "take_end_ns": ledger.take_end_ns,
        "action_count": len(ledger.actions),
        "interrupted_action_count": ledger.interrupted_action_count,
        "gesture_count": gesture_count,
        "unassessed_gesture_count": unassessed_gesture_count,
        "session_line_count": len(session_rows),
        "event_line_count": len(event_rows),
        "hashes": dict(parsed_binding.hashes),
        "external_recorder_verified": external_recorder_verified,
    }
