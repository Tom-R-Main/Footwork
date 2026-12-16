"""Evidence for the requested effect, built from a session's own records (M1).

A receipt's ``confirmed`` means the harness saw a change; it does not say the requested effect happened
(a title or a dialog changing confirms too). Some receipts do carry evidence for a specific effect, and
this module lifts exactly those into typed records the done decision can use:

* ``saved``: a save readback read the bound document's file equal to the window's text (current state
  at that time);
* ``field_holds``: a typed or appended field read back holding its value (current state at that time);
* ``read``: a value the harness carried out of an observation, with its source (answer provenance).

Query navigation establishes neither a submission nor its values. The current receipt producer has
no qualified submission acknowledgement, so this module emits no ``submitted`` events. The floor can
check such events when a qualified producer exists; labels and result URLs cannot supply that proof.

Each record keeps its limits. A duplicated submission, a save followed by another edit, a readback of a
document other than the bound one: such a record is shown to the verifier with the limit and never counts
as support for a claimed value.
"""

from __future__ import annotations

import ast
import json
import re
import warnings
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

KINDS = ("current_state", "event", "answer", "persistence")
_NAVIGATED = re.compile(r"navigated to (\S+?)[;)]?(?:\s|$)")
_STRING = r"'(?:[^'\\\r\n]|\\.)*'|\"(?:[^\"\\\r\n]|\\.)*\""
_HOLDS = re.compile(rf"(?P<label>{_STRING}) now holds (?P<value>{_STRING})")
_READ_ONLY = ("observe", "read", "look", "status", "inspect")
_NOT_SENT = ("not sent", "not dispatched", "refused")
_MAX_RECEIPT_LITERAL = 16_384


def _literal(text: str) -> str | None:
    """Decode only a bounded, quoted string produced by repr; never execute receipt text."""
    if len(text) > _MAX_RECEIPT_LITERAL or re.fullmatch(_STRING, text) is None:
        return None
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", SyntaxWarning)
            value = ast.literal_eval(text)
    except (SyntaxError, SyntaxWarning, ValueError):
        return None
    return value if isinstance(value, str) and repr(value) == text else None


def _same_surface(record: dict[str, Any], earlier: dict[str, Any]) -> bool:
    action, before = record.get("action") or {}, earlier.get("action") or {}
    return not any(
        action.get(scope) and before.get(scope) and action[scope] != before[scope]
        for scope in ("app", "mode")
    )


def _possible_edit(record: dict[str, Any], earlier: dict[str, Any]) -> bool:
    """Whether later input may supersede current-state evidence on the same source.

    Experimental receipt metadata has app/mode scope but no qualified stable field incarnation.
    Presentation labels and snapshot IDs can both remap, so they cannot prove distinct fields.
    Any input route can mutate that source; a route name is not proof that a value stayed unchanged.
    Preserve only read-only operations, explicit non-delivery or a known different source; unknown
    input/scope overlaps. A later qualified readback supplies its own new current-state effect.
    """
    action = record.get("action") or {}
    # New producers record dispatch explicitly. An uncertain/attempted input can
    # supersede prior state even when legacy prose or the diff says "refused".
    if "dispatched" in action or "dispatched" in record:
        dispatched = action.get("dispatched") if "dispatched" in action else record["dispatched"]
        return (
            action.get("op") not in _READ_ONLY and dispatched is not False and _same_surface(record, earlier)
        )
    if (
        action.get("op") in _READ_ONLY
        or record.get("effect") not in ("confirmed", "partial", "unverifiable", "suspected_noop")
        or action.get("driver_effect") in _NOT_SENT
        or action.get("dispatched") is False
        or record.get("dispatched") is False
    ):
        return False
    return _same_surface(record, earlier)


@dataclass(frozen=True)
class Effect:
    effect: str  # saved | submitted | field_holds | read
    resource: str
    kind: str  # current_state | event | answer
    step: int
    t: float
    detail: str
    values: tuple[str, ...] = ()
    limits: tuple[str, ...] = field(default_factory=tuple)

    @property
    def usable(self) -> bool:
        return not self.limits

    def line(self) -> str:
        lim = f" [LIMITED: {'; '.join(self.limits)}]" if self.limits else ""
        return f"step {self.step} {self.effect} ({self.kind}) {self.resource}: {self.detail}{lim}"


def _records(session: Path) -> list[dict[str, Any]]:
    p = session / "session.jsonl"
    return [json.loads(ln) for ln in p.read_text().splitlines() if ln.strip()] if p.exists() else []


def _structured_effects(record: dict[str, Any], later: list[dict[str, Any]]) -> list[Effect]:
    """Validate the producer's scoped facts; malformed typed data never falls back to prose."""
    from jevdual.operator_evidence import EvidenceError, validate_binding, validate_fact
    from jevdual.session_operations import native_resource

    try:
        payload, action = record["structured_evidence"], record.get("action") or {}
        if not isinstance(payload, dict) or set(payload) != {
            "schema_version",
            "producer",
            "session_id",
            "operation_id",
            "resource",
            "binding",
            "observation",
            "interval",
            "evidence_refs",
            "facts",
        }:
            return []
        if payload["schema_version"] != "1" or payload["producer"] != {
            "name": "footwork.session",
            "version": 1,
        }:
            return []
        if type(payload["producer"]["version"]) is not int:
            return []
        if not all(
            isinstance(payload[k], str) and payload[k]
            for k in ("session_id", "operation_id", "resource", "observation")
        ):
            return []
        if payload["operation_id"] != action.get("operation_id") or payload["binding"] != action.get(
            "binding"
        ):
            return []
        validate_binding(payload["binding"])
        if payload["resource"] != native_resource(payload["binding"]):
            return []
        if payload["observation"] != action.get("observation") or payload["interval"] != action.get(
            "execution_interval"
        ):
            return []
        reference = f"execution:{payload['operation_id']}"
        if payload["evidence_refs"] != [reference] or not isinstance(payload["facts"], list):
            return []
        result = []
        for raw in payload["facts"]:
            fact = validate_fact(raw)
            if any(fact[k] != payload[k] for k in ("binding", "resource", "observation", "interval")):
                return []
            if fact["evidence_refs"] != [reference]:
                return []
            limits = list(fact["limits"])
            edited = next((item for item in later if _possible_edit(item, record)), None)
            if edited is not None:
                limits.append(f"a later input may have changed this state (step {edited.get('step')})")
            parameters = fact["parameters"]
            if fact["kind"] == "current_state" and fact["predicate"] == "field_equals":
                if (
                    parameters.get("source") != "native.ax_insert_ack"
                    or type(parameters.get("target_id")) is not int
                    or parameters["target_id"] != action.get("target_id")
                    or type(parameters.get("source_target_id")) is not int
                    or not isinstance(parameters.get("source_observation"), str)
                    or not parameters["source_observation"]
                    or not isinstance(parameters.get("label"), str)
                    or not parameters["label"]
                    or parameters.get("matches") is not True
                    or len(fact["values"]) != 1
                    or action.get("secret")
                ):
                    return []
                value = fact["values"][0]
                result.append(
                    Effect(
                        "field_holds",
                        parameters["label"],
                        "current_state",
                        int(record.get("step") or 0),
                        fact["interval"]["end"],
                        f"holds {value!r} at the captured interval",
                        (value,),
                        tuple(limits),
                    )
                )
            elif fact["kind"] == "persistence" and fact["predicate"] == "disk_equals_window":
                path = parameters.get("path")
                if not isinstance(path, str) or not Path(path).is_absolute() or fact["values"]:
                    return []
                limits.append("disk/window agreement does not establish task completion")
                result.append(
                    Effect(
                        "disk_equals_window",
                        path,
                        "persistence",
                        int(record.get("step") or 0),
                        fact["interval"]["end"],
                        "disk matched the observed window at capture",
                        (),
                        tuple(limits),
                    )
                )
            # Projection previews and task predicates have no qualified completion producer here.
        return result
    except (EvidenceError, TypeError, ValueError, KeyError, AttributeError):
        return []


def effects(
    records: list[dict[str, Any]], *, document: str = "", carries: dict[str, Any] | None = None
) -> list[Effect]:
    """The effect evidence in one session's records. ``document`` is the bound window's document name
    (a readback of any other file is limited); ``carries`` is the session's carries.json.
    Current-state freshness follows receipt order, with conservative source scope because labels
    and snapshot IDs do not establish stable field/document incarnation identity.
    """
    out: list[Effect] = []
    receipts = [r for r in records if r.get("kind") == "receipt"]
    for index, r in enumerate(receipts):
        a = r.get("action") or {}
        op, step, t = a.get("op"), int(r.get("step") or 0), float(r.get("t") or 0.0)
        if "structured_evidence" in r:
            out.extend(_structured_effects(r, receipts[index + 1 :]))
            continue
        if r.get("effect") != "confirmed":
            continue
        rb = a.get("save_readback")
        if rb and rb.get("ok"):
            path = str(rb.get("path") or "")
            limits = []
            if document and Path(path).name != document:
                limits.append(f"the readback names {Path(path).name}, not the bound document {document}")
            later = next((x for x in receipts[index + 1 :] if _possible_edit(x, r)), None)
            if later is not None:
                limits.append(f"possible edit after this save (step {later.get('step')})")
            out.append(
                Effect(
                    "saved", path, "current_state", step, t, str(rb.get("detail") or ""), (), tuple(limits)
                )
            )
            continue
        ev = str(r.get("evidence") or "")
        h = _HOLDS.fullmatch(ev) if len(ev) <= _MAX_RECEIPT_LITERAL else None
        if op in ("type", "append") and h:
            label, value = _literal(h.group("label")), _literal(h.group("value"))
            if not label or value is None:
                continue
            # M2: once the page navigated away, the field it held is gone; its readback says nothing now
            moved = [
                x
                for x in receipts[index + 1 :]
                if _NAVIGATED.match(str(x.get("evidence") or "")) and _same_surface(x, r)
            ]
            limits = [f"the page navigated away at step {moved[0].get('step')}"] if moved else []
            edited = next((x for x in receipts[index + 1 :] if _possible_edit(x, r)), None)
            if edited is not None:
                limits.append(f"a later input may have changed the field (step {edited.get('step')})")
            out.append(
                Effect(
                    "field_holds",
                    label,
                    "current_state",
                    step,
                    t,
                    f"holds {value!r}",
                    (value,),
                    tuple(limits),
                )
            )
    for name, c in (carries or {}).items():
        v = str(c.get("text") or "")
        if v:
            where = c.get("location") or c.get("url") or "an observation"
            out.append(
                Effect(
                    "read",
                    f"@{name} from {where}",
                    "answer",
                    int(c.get("step") or 0),
                    float(c.get("taken_at") or 0.0),
                    f"carried {v!r} ({c.get('occurrence') or 'its match'})",
                    (v,),
                )
            )
    return out


def session_effects(session: Path, *, document: str = "") -> list[Effect]:
    cp = session / "carries.json"
    carries = json.loads(cp.read_text()) if cp.exists() else {}
    return effects(_records(session), document=document, carries=carries)


def evidence_values(items: list[Effect]) -> tuple[str, ...]:
    """Values the usable evidence establishes, for the claim check (limited records establish none)."""
    seen: list[str] = []
    for e in items:
        if e.usable:
            seen += [v for v in e.values if v and v not in seen]
    return tuple(seen)


#: M2: the effect a task names, and the evidence that effect needs
_NAMED = (
    ("saved", re.compile(r"\bsav(?:e|es|ed|ing)\b", re.IGNORECASE)),
    (
        "submitted",
        re.compile(r"\b(?:submit|send|delete|cancel|request|order|book|reserve)\w*", re.IGNORECASE),
    ),
)


def required_effects(task: str) -> tuple[str, ...]:
    return tuple(kind for kind, rx in _NAMED if rx.search(task))


def floor(task: str, items: list[Effect] | tuple[Effect, ...], *, answer_bearing: bool) -> str | None:
    """Why a done cannot be accepted on this run's evidence, or None (M2). A duplicated event always
    blocks; a done that is not answer-bearing needs usable evidence for the effect the task names (or,
    naming none, any usable current-state or event record). The page saying "recorded" is not enough."""
    dup = [e for e in items if e.kind == "event" and any("submissions to" in lim for lim in e.limits)]
    if dup:
        return f"the effect happened more than once ({dup[0].limits[-1]})"
    if answer_bearing:
        return None
    usable = [e for e in items if e.usable and e.kind in ("current_state", "event")]
    need = required_effects(task)
    missing = [k for k in need if not any(e.effect == k for e in usable)]
    if missing:
        return "no evidence in this run for: " + ", ".join(missing)
    if not need and not usable:
        return "no evidence in this run for the requested effect (only what the page says)"
    return None


def repeat_of(records: list[dict[str, Any]], op: str, *, url: str = "", label: str = "") -> str | None:
    """Conservative repeat risk from observed query navigation, without submission evidence.

    A repeated query URL can repeat a GET form's effect. This guard preserves that pause but does not
    establish whether an earlier submission happened. Absolute URLs keep origin identity; legacy
    relative receipt URLs have unknown origin and conservatively match the same path and query.
    """
    for record in records:
        action = record.get("action") or {}
        if (
            record.get("kind") != "receipt"
            or record.get("effect") != "confirmed"
            or action.get("op") != "click"
            or action.get("driver_effect") in _NOT_SENT
            or action.get("dispatched") is False
            or record.get("dispatched") is False
        ):
            continue
        navigation = _NAVIGATED.match(str(record.get("evidence") or ""))
        if not navigation:
            continue
        prior = urlsplit(navigation.group(1))
        if not prior.query:
            continue
        step = record.get("step")
        if op == "navigate" and url:
            u = urlsplit(url)
            if prior.netloc and (u.scheme.casefold(), u.netloc.casefold()) != (
                prior.scheme.casefold(),
                prior.netloc.casefold(),
            ):
                continue
            if u.path == prior.path and u.query == prior.query:
                return (
                    f"repeating the query navigation recorded at step {step}; "
                    f"loading {u.path}?{u.query} may submit again or repeat an effect"
                )
        if op == "click" and label and action.get("target_label") == label:
            return (
                f"{label!r} caused query navigation at step {step}; "
                "pressing it again may submit again or repeat an effect"
            )
    return None


@dataclass(frozen=True)
class OnceOnlyDispatch:
    """Most recent dispatched (or uncertain/interrupted) record for a once-only lock key."""

    step: int
    t: float
    effect: str
    kind: str
    key: str
    op: str = ""
    line: str = ""


def _record_dispatched(record: dict[str, Any], action: dict[str, Any] | None = None) -> bool:
    """Fail-closed dispatch check: False only on explicit non-dispatch."""
    if action is not None and "dispatched" in action:
        return action.get("dispatched") is not False
    if "dispatched" in record:
        return record.get("dispatched") is not False
    driver_effect = (action or record).get("driver_effect")
    return driver_effect not in _NOT_SENT


def once_only_dispatch(
    records: list[dict[str, Any]],
    key: str,
    *,
    pending: dict[str, Any] | None = None,
    pending_step: int = 0,
) -> OnceOnlyDispatch | None:
    """Return the latest dispatched (or uncertain/interrupted) once-only attempt matching ``key``.

    Checks ``receipt``, ``do``, and ``do_interrupted`` records in ``session.jsonl`` as well as any
    unreconciled ``state.pending`` entry. Explicit pre-dispatch refusals (``dispatched is False``)
    never lock the key.
    """
    if not key:
        return None
    latest: OnceOnlyDispatch | None = None
    for record in records:
        kind = record.get("kind")
        if kind == "receipt":
            action = record.get("action") or {}
            if not _record_dispatched(record, action):
                continue
            rec_key = record.get("once_only_key") or action.get("once_only_key")
            if rec_key != key:
                continue
            step = int(record.get("step") or action.get("step") or 0)
            t = float(action.get("dispatched_at") or record.get("t") or 0.0)
            latest = OnceOnlyDispatch(
                step=step,
                t=t,
                effect=str(record.get("effect") or action.get("driver_effect") or "unverifiable"),
                kind="receipt",
                key=key,
                op=str(action.get("op") or ""),
                line=str(action.get("line") or ""),
            )
        elif kind in ("do", "do_interrupted"):
            if not _record_dispatched(record):
                continue
            if record.get("once_only_key") != key:
                continue
            step = int(record.get("step") or 0)
            t = float(record.get("dispatched_at") or record.get("t") or 0.0)
            latest = OnceOnlyDispatch(
                step=step,
                t=t,
                effect=str(record.get("driver_effect") or "unverifiable"),
                kind=str(kind),
                key=key,
                op=str(record.get("op") or ""),
                line=str(record.get("line") or ""),
            )
    if isinstance(pending, dict) and pending.get("once_only_key") == key and _record_dispatched(pending):
        p_step = int(pending.get("step") or pending_step or 0)
        p_t = float(pending.get("dispatched_at") or pending.get("t") or 0.0)
        if latest is None or p_step >= latest.step:
            latest = OnceOnlyDispatch(
                step=p_step or (latest.step if latest else 0),
                t=p_t or (latest.t if latest else 0.0),
                effect=str(pending.get("driver_effect") or "pending"),
                kind="pending",
                key=key,
                op=str(pending.get("op") or ""),
                line=str(pending.get("line") or ""),
            )
    return latest
