"""Private, opt-in, append-only action ledger on the pointer trace host clock.

Each command publishes its opening row before any input. Interior rows are
buffered until the producer finishes so that recording never pauses a path or
delays button release. A missing closing row blocks another send.
"""
from __future__ import annotations

import contextvars
import json
import math
import os
import stat
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from .pointer_trace import CLOCK, uptime_raw_ns

SCHEMA = "footwork.take/1"
NAME = "take-events.jsonl"
MAX_BYTES = 16 * 1024 * 1024
_current: contextvars.ContextVar[Action | None] = contextvars.ContextVar("footwork_take_action", default=None)


def active() -> Action | None:
    return _current.get()


def note_burst(index: int) -> None:
    if index == 0 and (a := active()) is not None:
        a.add("typing", uptime_raw_ns(), basis="insertion_call")


def _fail(reason: str):
    from .native import NativeBridgeError

    raise NativeBridgeError("take_evidence_incomplete", reason)


def _read(path: Path, take: dict) -> int:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as f:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_BYTES
                or info.st_uid != os.getuid() or info.st_mode & 0o077):
            _fail("The take ledger is not a bounded private file.")
        first = True
        open_action = None
        last = take["start_ns"]
        for raw in f:
            if not raw.endswith(b"\n"):
                _fail("The take has an incomplete row.")
            row = json.loads(raw)
            if (not isinstance(row, dict) or row.get("schema") != SCHEMA or row.get("take") != take["id"]
                    or row.get("clock") != CLOCK or type(row.get("host_ns")) is not int
                    or row["host_ns"] < last or row.get("what") == "take_end"):
                _fail("A timeline row is inconsistent with the current take.")
            what, aid = row.get("what"), row.get("action_id")
            if first:
                if what != "take_start" or row["host_ns"] != last:
                    _fail("The first row is missing its original clock anchor.")
                first = False
            elif what == "action_start" and aid and not open_action:
                open_action = aid
            elif not open_action or aid != open_action or what in {"take_start", "action_start"}:
                _fail("The timeline action order is invalid.")
            elif what == "action_end":
                open_action = None
            last = row["host_ns"]
        if first or open_action:
            _fail("An interrupted take must be inspected before continuing in a new session.")
        return last


def _append(path: Path, rows: list[dict], *, create=False) -> None:
    flags = os.O_WRONLY | os.O_APPEND | os.O_NOFOLLOW | os.O_NONBLOCK
    if create:
        flags |= os.O_CREAT | os.O_EXCL
    body = b"".join(json.dumps(row, separators=(",", ":"), allow_nan=False).encode() + b"\n" for row in rows)
    fd = os.open(path, flags, 0o600)
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size + len(body) > MAX_BYTES
                or info.st_uid != os.getuid() or info.st_mode & 0o077):
            _fail("The take ledger cannot accept another private event.")
        if os.write(fd, body) != len(body):
            _fail("The take ledger write was incomplete.")
        os.fsync(fd)
    finally:
        os.close(fd)


def _row(take: dict, what: str, ns: int, **fields) -> dict:
    if type(ns) is not int or ns < take["start_ns"]:
        _fail("An event predates this take.")
    return {"schema": SCHEMA, "take": take["id"], "what": what, "clock": CLOCK,
            "t_s": (ns - take["start_ns"]) / 1e9, "host_ns": ns,
            "uncertainty_ns": 0, **fields}


def begin(state) -> None:
    if (not state.filmed or state.status != "open" or state.secret_names or state.pending
            or state.filmed.get("take_ended") or state.filmed.get("gestures") or state.take
            or (state.path / "pointer-gestures.jsonl").exists()):
        _fail("Start a fresh filmed session with no earlier gestures or pending actions.")
    from .platform_identity import boot_identity

    start = uptime_raw_ns()
    state.take = {"id": str(uuid.uuid4()), "clock": CLOCK, "start_ns": start, "boot": boot_identity()}
    _append(state.path / NAME, [_row(state.take, "take_start", start,
                                     basis="performance_start", profile=state.filmed.get("profile", "legacy"))],
            create=True)


def _check(path: Path, take: dict) -> None:
    from .platform_identity import boot_identity

    if (take.get("end_ns") or take.get("clock") != CLOCK or take.get("boot") != boot_identity()
            or _read(path / NAME, take) > uptime_raw_ns()):
        _fail("Take is closed or the host clock changed.")


def end(state) -> None:
    take = state.take
    if not take:
        _fail("No action timeline is active.")
    _check(state.path, take)
    now = uptime_raw_ns()
    _append(state.path / NAME, [_row(take, "take_end", now, basis="performance_end",
                                     pending=bool(state.pending), interrupted=bool(state.filmed.get("take_ended")))])
    take["end_ns"] = now
    state.save()


def _finite(value: Any) -> bool:
    return type(value) in (float, int) and math.isfinite(value)


def _rect(value: Any) -> bool:
    return (isinstance(value, (list, tuple)) and len(value) == 4 and all(map(_finite, value))
            and min(value[2:]) > 0)


def geometry(film: dict, xy=None, rect=None) -> dict:
    """Director geometry is relative to the logged viewport. Preserve global units in pointer records."""
    box = film.get("content")
    if not _rect(box):
        return {}
    left, top, width, height = box
    out = {"viewport": [width, height]}
    if xy is not None and len(xy) == 2 and all(map(_finite, xy)):
        out.update(x=xy[0] - left, y=xy[1] - top)
    if _rect(rect):
        out["rect"] = {"x": rect[0] - left, "y": rect[1] - top, "w": rect[2], "h": rect[3]}
    return out


class Action:
    def __init__(self, path: Path, take: dict, film: dict, command: str):
        self.path = path
        self.take = take
        self.film = film
        self.command = command
        self.id = str(uuid.uuid4())
        self.target = str(uuid.uuid4())
        self.start_ns = uptime_raw_ns()
        self.events: list[dict] = []
        self.gestures: set[str] = set()
        self.dispatched: bool | None = None
        self.effect = "unassessed"
        self.failed = False
        self.code: int | None = None

    def row(self, what: str, ns: int, **fields) -> dict:
        return _row(self.take, what, ns, action_id=self.id, target=self.target, **fields)

    def add(self, what: str, ns: int, **fields) -> None:
        self.events.append(self.row(what, ns, **fields))

    def gesture(self, r: dict) -> None:
        gid, posts = r["gesture_id"], r.get("posted_samples") or []
        if gid in self.gestures:
            self.failed = True
            return
        self.gestures.add(gid)
        common = {"gesture_id": gid, "kind": r["kind"], "completeness": r["completeness"]}
        complete = r["completeness"] == "complete" and not r.get("post_errors")
        mapping = r.get("clock_mapping_uncertainty_ns")
        eligible = (complete and r.get("geometry_complete") and type(mapping) is int and 0 <= mapping <= 2_000_000)
        for post in posts:
            if post["event"] == "down":
                self.add("pressed", post["t_ns"], basis="poster_down", **common,
                         uncertainty_ns=post["post_returned_ns"] - post["t_ns"],
                         **geometry(self.film, [post["x"], post["y"]]))
        if posts:
            self.dispatched = True
        target, actual = r.get("requested_target"), r.get("final_location")
        drag = r["kind"] == "drag"
        clean = (r["outcome"] == "dropped" and not r.get("claim_kept") and not r.get("extra_release")
                 and sum(p["event"] == "up" for p in posts) == 1
                 and sum(p["event"] == "down" for p in posts) == 1 and posts[-1]["event"] == "up") if drag else False
        if drag:
            self.add("release", posts[-1]["post_returned_ns"] if posts else uptime_raw_ns(),
                     status="clean" if clean and complete else "uncertain", **common)
        last = next((p for p in reversed(posts) if p["event"] in ("move", "drag")), None)
        if (eligible and last and (clean if drag else r["outcome"] == "arrived")
                and r["kind"] not in ("place", "title_bar_click") and target and actual
                and math.dist(target, actual) <= 1.5 and math.dist(target, (last["x"], last["y"])) <= 1.5
                and (not drag or math.dist(target, (posts[-1]["x"], posts[-1]["y"])) <= 1.5)):
            uncertainty = max(mapping, last["post_returned_ns"] - last["t_ns"])
            if uncertainty <= 2_000_000:
                self.add("pointer_arrived", last["t_ns"], uncertainty_ns=uncertainty,
                         basis="last_post", **common,
                         **geometry(self.film, [last["x"], last["y"]], r.get("target_rect")
                                    or (r.get("planning") or {}).get("target_rect")))
                return
        self.add("gesture_unassessed", r.get("final_measured_ns") or uptime_raw_ns(), **common)

    def delivery(self, pending: dict) -> None:
        self.dispatched = pending.get("dispatched")
        wheel = pending.get("wheel_timeline") or {}
        if wheel.get("clock") == CLOCK and (events := wheel.get("events")):
            first, last = events[0], events[-1]
            self.add("scrolling", first["t_ns"], basis="wheel_call", wheel_events=len(events),
                     outcome=wheel.get("outcome"))
            if last.get("measured_ns") and wheel.get("outcome") in {"complete", "boundary"}:
                self.add("scrolled", last["measured_ns"], basis="observed_offset",
                         moved_px=wheel.get("moved_px"))
        typing = pending.get("typing") or {}
        events = typing.get("events") or []
        if events and any(e["what"] == "typing" for e in self.events):
            from .performance_receipt import exact_bursts

            if exact_bursts(pending):
                self.add("typed", uptime_raw_ns(), basis="settled_field", bursts=len(events))

    def wait(self, result) -> None:
        if result.satisfied:
            self.add("appeared" if result.condition in ("appeared", "result") else "observed",
                     result.observed_ns, condition=result.condition, basis="first_matching_observation")
            if result.hold_start_ns and result.hold_end_ns:
                self.add("held", result.hold_end_ns, hold_start_ns=result.hold_start_ns, basis="reading_hold")

    def finish(self, status: str) -> None:
        end_ns = uptime_raw_ns()
        if self.failed or any(not self.start_ns <= e["host_ns"] <= end_ns for e in self.events):
            _fail("Timeline incomplete after input. Inspect the application before continuing.")
        rows = sorted(self.events, key=lambda e: e["host_ns"])
        rows.append(self.row("action_end", end_ns, status=status, dispatched=self.dispatched,
                             application_effect=self.effect, gesture_count=len(self.gestures), exit_code=self.code))
        _append(self.path / NAME, rows)


@contextmanager
def action(path: Path, raw: dict, command: str):
    take = raw.get("take")
    if not take:
        yield None
        return
    _check(path, take)
    a = Action(path, take, raw["filmed"], command)
    _append(path / NAME, [a.row("action_start", a.start_ns, command=command)])
    token = _current.set(a)
    try:
        yield a
    except BaseException:
        a.finish("interrupted")
        raise
    else:
        a.finish("returned")
    finally:
        _current.reset(token)



def coordinate_action(trace_context, command: str):
    """Standalone coordinates enter the same ledger under their acquired desktop claim."""
    return action(getattr(trace_context, "take_path", None),
                  getattr(trace_context, "take_scope", {}), command)


PROOF_VERDICT_SCHEMA = "footwork.proof_verdict/1"


def _cmd_take_verify(args) -> int:
    import sys

    from . import _native
    from .proof_reader import ExternalRecorderFiles, ProofVerificationError, verify_take_proof
    from .session import _record_cli_data, _record_cli_error

    raw_dirs = [
        value
        for value in (
            getattr(args, "target", None),
            getattr(args, "export_dir", None),
            getattr(args, "output", None),
        )
        if value is not None
    ]
    if not raw_dirs:
        msg = "take verify requires an export directory path"
        _record_cli_error("arguments_invalid", msg, hint="footwork take verify <EXPORT_DIR>")
        print(f"take verify: {msg}", file=sys.stderr)
        return 2
    unique_dirs = list(dict.fromkeys(raw_dirs))
    if len(unique_dirs) > 1:
        msg = "take verify accepts only one export directory path"
        _record_cli_error("arguments_invalid", msg, hint="footwork take verify <EXPORT_DIR>")
        print(f"take verify: {msg}", file=sys.stderr)
        return 2
    export_dir = unique_dirs[0]
    if not isinstance(export_dir, str) or not export_dir.strip():
        msg = "take verify requires a non-empty export directory path"
        _record_cli_error("arguments_invalid", msg, hint="footwork take verify <EXPORT_DIR>")
        print(f"take verify: {msg}", file=sys.stderr)
        return 2

    media = getattr(args, "media", None)
    capture = getattr(args, "capture", None)
    frames = getattr(args, "frames", None)
    ext_values = (media, capture, frames)
    has_any_ext = any(v is not None for v in ext_values)
    has_all_ext = all(isinstance(v, str) and bool(v.strip()) for v in ext_values)
    if has_any_ext and not has_all_ext:
        msg = "take verify requires --media, --capture, and --frames together"
        _record_cli_error(
            "arguments_invalid",
            msg,
            hint="pass --media, --capture, and --frames together or omit all three",
        )
        print(f"take verify: {msg}", file=sys.stderr)
        return 2
    external = (
        ExternalRecorderFiles(media=media, capture=capture, frames=frames)
        if has_all_ext
        else None
    )

    requested_backend = getattr(args, "backend", "auto") or "auto"
    if requested_backend not in ("auto", "native", "pure"):
        msg = f"unsupported take verify backend: {requested_backend!r}"
        _record_cli_error("arguments_invalid", msg, hint="use --backend auto|native|pure")
        print(f"take verify: {msg}", file=sys.stderr)
        return 2
    backend_arg = None if requested_backend == "auto" else requested_backend
    require_private = not bool(getattr(args, "allow_non_private", False))

    try:
        verified = verify_take_proof(
            export_dir,
            external_recorder=external,
            require_private_permissions=require_private,
            backend=backend_arg,
        )
    except ProofVerificationError as exc:
        verdict = {
            "schema": PROOF_VERDICT_SCHEMA,
            "valid": False,
            "structural_only": True,
            "error_kind": exc.kind,
        }
        _record_cli_error("take_proof_invalid", f"take proof verification failed ({exc.kind})")
        _record_cli_data(verdict)
        print(f"take proof invalid: {exc.kind}", file=sys.stderr)
        return 4
    except RuntimeError:
        if requested_backend == "native":
            msg = "native take_proof backend is not available"
            _record_cli_error("backend_unavailable", msg, hint="use --backend auto or --backend pure")
            print(f"take verify: {msg}", file=sys.stderr)
            return 2
        raise

    used_backend = (
        ("native" if _native.native("take_proof") is not None else "pure")
        if requested_backend == "auto"
        else requested_backend
    )
    verdict = {
        "schema": PROOF_VERDICT_SCHEMA,
        "valid": True,
        "structural_only": True,
        "backend": used_backend,
        "take_id": verified["take_id"],
        "clock": verified["clock"],
        "window_id": verified["window_id"],
        "take_start_ns": verified["take_start_ns"],
        "take_end_ns": verified["take_end_ns"],
        "action_count": verified["action_count"],
        "interrupted_action_count": verified["interrupted_action_count"],
        "gesture_count": verified["gesture_count"],
        "unassessed_gesture_count": verified["unassessed_gesture_count"],
        "session_line_count": verified["session_line_count"],
        "event_line_count": verified["event_line_count"],
        "external_recorder_verified": bool(verified["external_recorder_verified"]),
        "hashes": dict(verified["hashes"]),
    }
    _record_cli_data(verdict)
    print(json.dumps(verdict))
    return 0


async def cmd_take(args) -> int:
    if args.boundary == "verify":
        return _cmd_take_verify(args)

    from .session import SessionState, _record_cli_data, _record_cli_error, session_dir

    if (
        getattr(args, "target", None) is not None
        or getattr(args, "export_dir", None) is not None
        or getattr(args, "allow_non_private", False)
        or getattr(args, "backend", "auto") != "auto"
    ):
        import sys

        msg = "verify options are accepted only by take verify"
        _record_cli_error("arguments_invalid", msg, hint="footwork --json schema take")
        print(f"take: {msg}", file=sys.stderr)
        return 2

    state = SessionState.load(session_dir(args.session))
    if args.boundary == "export":
        from .take_export import ExportRefused, export_take

        try:
            result = export_take(state, args)
        except ExportRefused as exc:
            import sys

            _record_cli_error("take_export_refused", exc.reason)
            print(f"take export refused: {exc.reason}", file=sys.stderr)
            return 4
        _record_cli_data(result)
        print(json.dumps(result))
        return 0
    if any(getattr(args, name, None) is not None for name in ("media", "capture", "frames", "output")):
        _fail("Recorder and output paths are accepted only by take export.")
    if args.boundary == "begin":
        begin(state)
        state.save()
    else:
        end(state)
    result = {"take": state.take["id"], "boundary": args.boundary, "clock": CLOCK, "ledger": NAME}
    _record_cli_data(result)
    print(json.dumps(result))
    return 0
