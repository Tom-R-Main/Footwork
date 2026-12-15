"""Private, read-only receipt projection for postproduction. No driver or media file is opened."""

from __future__ import annotations

import json
import math
import os
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from .driver import Refusal, decode, require
from .gestures import ACTIONS, DIRECTIONS, PAN_DURATION_MS
from .journal import check_name

SCHEMA = "footwork.mobile.timeline/1"
TIMELINE = "mobile-timeline.json"
CUES = "mobile-intent.vtt"
_MAX_ROWS = 10_000
_MAX_NS = 2**63 - 1
_NS_PER_MS = 1_000_000
_OUTCOMES = ("confirmed", "unknown", "refused", "pending", "cancelled")


def add_options(parser) -> None:
    parser.add_argument("--output", type=Path, required=True, help="new private directory in an existing parent")
    parser.add_argument("--operation-id", action="append", help="repeat for a selection in supplied order")
    parser.add_argument("--clip-start-host-ns", type=int, help="host monotonic time at the first video frame")
    parser.add_argument("--clip-duration-ns", type=int, help="duration of the uncut clip")
    parser.add_argument("--clock-error-ns", type=int, help="known absolute error of the clip-to-host mapping")


def _read(session: str, selection: list[str] | None) -> tuple[bool, list]:
    """One consistent read transaction. Never create or migrate authority state on export."""
    check_name(session)
    if selection:
        require(len(selection) <= 256 and len(set(selection)) == len(selection), "invalid_export_selection")
        for op in selection:
            check_name(op)
    directory = Path.home() / ".local/state/footwork/mobile"
    db_path = directory / "authority.sqlite"
    require(db_path.is_file() and not db_path.is_symlink() and not directory.is_symlink(), "session_not_found")
    stat = directory.stat()
    require(stat.st_uid == os.getuid() and not stat.st_mode & 0o077, "private_state_required")
    with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True, timeout=3)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("BEGIN")
        session_row = db.execute("SELECT cancelled FROM sessions WHERE name=?", (session,)).fetchone()
        require(session_row and session_row[0] in (0, 1), "session_not_found")
        clause = " AND id IN (" + ",".join("?" for _ in selection) + ")" if selection else ""
        # Never load the session binding, credentials, grants, wall times, review times or device key.
        rows = db.execute(
            """SELECT id, action, outcome, reason,
                      CASE WHEN length(details)<=16384 THEN details ELSE NULL END
               FROM operations WHERE session=?""" + clause + " ORDER BY rowid LIMIT ?",
            (session, *(selection or []), _MAX_ROWS + 1),
        ).fetchall()
    require(len(rows) <= _MAX_ROWS, "export_too_large")
    if selection:
        by_id = {row[0]: row for row in rows}
        rows = [by_id.get(op) for op in selection]
    return bool(session_row[0]), rows


def _ns(value) -> bool:
    return type(value) is int and 0 <= value <= _MAX_NS


def _timing(details: dict) -> dict:
    timing = details.get("host_monotonic_ns")
    if timing is None:
        return {"status": "missing"}
    if not isinstance(timing, dict):
        return {"status": "invalid"}
    start, end, observed = (timing.get(k) for k in ("call_start", "call_end", "observed"))
    if not (_ns(start) and _ns(end) and start < end):
        return {"status": "invalid"}
    result = {"call_start_ns": start, "call_end_ns": end, "interval_width_ns": end - start}
    if observed is None:
        return dict(result, status="call_only")
    if not _ns(observed) or observed < end:
        return dict(result, status="invalid_observation")
    return dict(result, status="observed", readback_ns=observed)


def _intent(action: str, details: dict) -> dict | None:
    """Only explicit numeric command endpoints. A pinned press/fill has no contact geometry."""
    plan = details.get("plan")
    size = details.get("viewport")
    if (action not in ("scroll", "swipe") or not isinstance(plan, list)
            or not isinstance(size, list) or len(size) != 2
            or not all(type(n) in (int, float) and 0 < n <= 65536 and math.isfinite(n) for n in size)):
        return None
    if (details.get("platform"), details.get("unit")) not in (("android", "pixels"), ("ios", "points")):
        return None
    declared = details.get("pan_duration_ms")
    if action == "swipe" and len(plan) == 5 and plan[0] == "swipe" and "pan_duration_ms" not in details:
        args = plan[1:]
    elif action == "scroll" and len(plan) == 7 and plan[:2] == ["gesture", "pan"]:
        args = plan[2:6]
        # A legacy receipt has the literal 450 and no declaration. Any other value must equal a
        # declared request inside the admitted range, recorded beside the plan.
        if "pan_duration_ms" in details:
            if not (type(declared) is int
                    and PAN_DURATION_MS["minimum"] <= declared <= PAN_DURATION_MS["maximum"]
                    and plan[-1] == str(declared)):
                return None
        elif plan[-1] != str(PAN_DURATION_MS["default"]):
            return None
    else:
        return None
    direction = details.get("direction")
    if (not isinstance(direction, str) or direction not in DIRECTIONS
            or not all(isinstance(n, str) and re.fullmatch(r"-?[0-9]{1,5}", n) for n in args)):
        return None
    x, y, x2, y2 = map(int, args)
    dx, dy = DIRECTIONS[direction]
    if action == "scroll":
        x2, y2 = x + x2, y + y2
        dx, dy = -dx, -dy
    w, h = size
    if not (0 < x < w and 0 < y < h and 0 < x2 < w and 0 < y2 < h
            and (x2 - x) * dx + (y2 - y) * dy > 0 and (x2 - x) * dy == (y2 - y) * dx):
        return None
    intent = {"basis": "requested_driver_endpoints", "direction": direction,
              "start": [x / w, y / h], "end": [x2 / w, y2 / h]}
    if declared is not None:
        # The driver argument as requested. Contact timing on the device is never measured.
        intent["requested_duration_ms"] = declared
    return intent


def _event(index: int, row, mapping: dict | None) -> dict:
    """Positive selection only. No raw action metadata is spread into this format."""
    details = {}
    if row:
        _, action, outcome, reason, raw = row
        if isinstance(raw, str):
            try:
                details = decode(raw.encode("utf-8"))
            except (Refusal, UnicodeError):
                pass
        action = action if action in ACTIONS else "unknown"
        outcome = outcome if outcome in _OUTCOMES else "unknown"
    else:
        action, outcome, reason = "unknown", "missing", None
    event = {
        "action_id": f"action-{index:05d}",
        "action": action,
        "outcome": outcome,
        "cancelled": outcome == "cancelled" or reason in ("session_cancelled", "readback_cancelled"),
        "timing": _timing(details),
        "intent": _intent(action, details),
    }
    event["cue"] = _cue(event, mapping, details)
    return event


def _mapping(args) -> dict | None:
    origin, duration, error = args.clip_start_host_ns, args.clip_duration_ns, args.clock_error_ns
    if (origin, duration, error) == (None, None, None):
        return None
    require(_ns(origin) and _ns(duration) and _ns(error) and 0 < duration <= _MAX_NS - origin
            and error * 2 < duration, "invalid_clip_mapping")
    return {"clip_start_host_ns": origin, "duration_ns": duration, "clock_error_ns": error}


def _consistent(details: dict) -> bool:
    """Compare optional receipt facts privately. Older receipts lack these fields."""
    if "dispatch_basis" in details:
        # The journal only writes this field for a certified no-send.
        return False
    if "readback_viewport" in details and details["readback_viewport"] != details.get("viewport"):
        return False
    if "snapshot" in details or "readback_snapshot" in details:
        snapshot = details.get("snapshot")
        if (not isinstance(snapshot, dict) or snapshot != details.get("readback_snapshot")
                or snapshot.get("backend") not in ("tree", "queries", "private-ax", "android-helper", "unreported")):
            return False
        if snapshot["backend"] == "android-helper" and details.get("platform") != "android":
            return False
        if "helper_version" in snapshot:
            version = snapshot["helper_version"]
            if (snapshot["backend"] != "android-helper" or not isinstance(version, str)
                    or not re.fullmatch(r"[0-9]{1,4}(?:\.[0-9]{1,4}){2}", version)):
                return False
    count = details.get("observations", 1)
    if type(count) is not int or count < 1:
        return False
    if "epoch" in details or "readback_epoch" in details:
        first, last = details.get("epoch"), details.get("readback_epoch")
        if not (_ns(first) and _ns(last) and 0 < first and first + count <= last):
            return False
    return True


def _cue(event: dict, mapping: dict | None, details: dict) -> dict:
    if not mapping:
        return {"withheld": "no_clip_mapping"}
    if event["outcome"] != "confirmed" or event["cancelled"]:
        return {"withheld": "no_confirmed_outcome"}
    if event["intent"] is None:
        return {"withheld": "no_numeric_plan"}
    if not _consistent(details):
        return {"withheld": "inconsistent_receipt"}
    t = event["timing"]
    if t["status"] != "observed":
        return {"withheld": "incomplete_host_timing"}
    origin, error, duration = mapping["clip_start_host_ns"], mapping["clock_error_ns"], mapping["duration_ns"]
    # Round away from the interior. Never narrow the client interval or clip an unsupported edge.
    first = (t["call_start_ns"] - origin - error) // _NS_PER_MS
    last = (t["call_end_ns"] - origin + error + _NS_PER_MS - 1) // _NS_PER_MS
    if first < 0 or last * _NS_PER_MS > duration or t["readback_ns"] + error > origin + duration:
        return {"withheld": "outside_clip"}
    return {"start_ms": first, "end_ms": last}


def _stamp(ms: int) -> str:
    seconds, millis = divmod(ms, 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}.{millis:03d}"


def _vtt(events: list[dict]) -> bytes:
    lines = ["WEBVTT", "", "NOTE Planned gesture intent within host call intervals. Device contact unmeasured.", ""]
    for event in sorted(events, key=lambda e: (e["cue"]["start_ms"], e["action_id"])):
        cue = event["cue"]
        lines.extend([event["action_id"], f"{_stamp(cue['start_ms'])} --> {_stamp(cue['end_ms'])}",
                      f"Intent · {event['action']} {event['intent']['direction']}", ""])
    return ("\n".join(lines) + "\n").encode()


def _write_new(directory: Path, files: dict[str, bytes]) -> None:
    """A fresh 0700 directory, exclusive files, timeline last. Never replace existing output."""
    require(directory.name not in ("", ".", "..") and not directory.parent.is_symlink(),
            "invalid_export_destination")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    parent = os.open(directory.parent, flags)
    try:
        try:
            os.mkdir(directory.name, 0o700, dir_fd=parent)
        except FileExistsError as exc:
            raise Refusal("export_destination_exists") from exc
        target = os.open(directory.name, flags, dir_fd=parent)
        created = []
        try:
            owned = os.fstat(target)
            require(owned.st_uid == os.getuid() and not owned.st_mode & 0o077, "private_state_required")
            for name, content in files.items():
                fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=target)
                created.append(name)
                with os.fdopen(fd, "wb") as stream:
                    stream.write(content)
                    stream.flush()
                    os.fsync(fd)
            current = os.stat(directory.name, dir_fd=parent, follow_symlinks=False)
            require(os.path.samestat(owned, current), "export_destination_changed")
        except BaseException:
            for name in created:
                os.unlink(name, dir_fd=target)
            current = os.stat(directory.name, dir_fd=parent, follow_symlinks=False)
            if os.path.samestat(os.fstat(target), current):
                os.rmdir(directory.name, dir_fd=parent)
            raise
        finally:
            os.close(target)
    finally:
        os.close(parent)


def export_session(args) -> dict:
    mapping = _mapping(args)
    cancelled, rows = _read(args.session, args.operation_id)
    events = [_event(i, row, mapping) for i, row in enumerate(rows, 1)]
    cues = [event for event in events if "start_ms" in event["cue"]]
    timeline = {
        "schema": SCHEMA, "clock": "host_python_monotonic_ns", "interval_basis": "client_call",
        "device_contacts": "unmeasured", "coordinates": "viewport_normalized_top_left",
        "session_cancelled": cancelled, "clip_mapping": mapping, "events": events,
    }
    files = {CUES: _vtt(cues)} if cues else {}
    files[TIMELINE] = (json.dumps(timeline, sort_keys=True, allow_nan=False, indent=2) + "\n").encode()
    _write_new(args.output, files)
    return {"schema": SCHEMA, "events": len(events), "cues": len(cues), "files": sorted(files)}
