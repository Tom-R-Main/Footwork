"""Conservative field verification for guarded, profiled insertions."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from .performance import PROFILE_NAMES


def exact_bursts(pending: dict) -> bool:
    """The insertion producer checks the full field and caret after the final settle."""
    record = pending.get("typing")
    if not isinstance(record, dict) or pending.get("secret") or pending.get("error"):
        return False
    mode = pending.get("mode")
    count = record.get("planned")
    events = record.get("events")
    if not (
        mode in ("browser", "native")
        and record.get("producer") == f"footwork.{mode}.typed_input"
        and type(record.get("version")) is int and record["version"] == 1
        and record.get("operation") in ("type", "append")
        and record["operation"] == pending.get("op")
        and type(record.get("target_id")) is int and record["target_id"] == pending.get("target_id")
        and record.get("profile") in PROFILE_NAMES and record["profile"] != "legacy"
        and record["profile"] == pending.get("typing_profile")
        and pending.get("dispatched") is True and pending.get("driver_effect") == "confirmed"
        and record.get("outcome") == "exact" and record.get("exact") is True and not record.get("reason")
        and type(count) is int and count > 0
        and all(type(record.get(k)) is int and record[k] == count for k in ("acknowledged", "verified"))
        and isinstance(events, list) and len(events) == count
    ):
        return False
    end = 0
    for i, event in enumerate(events):
        if not isinstance(event, dict) or event.get("index") != i or event.get("status") != "verified":
            return False
        start, finish = event.get("start_ns"), event.get("end_ns")
        if type(start) is not int or type(finish) is not int or not end <= start <= finish:
            return False
        end = finish
    return True


def guarded_receipt(r: Any, pending: dict, nm: Any, prev: Any) -> Any:
    """Never promote a preview to an exact readback, including when the text was trimmed."""
    from .session import _bound_field, _bounded_native_value

    def uncertain(message):
        return replace(r, effect="unverifiable", evidence=message)

    if pending.get("dispatched") is False:
        return replace(r, effect="refused", evidence="Text input was withheld before dispatch.")
    if not exact_bursts(pending):
        return uncertain("The complete field edit was not verified. Inspect before entering more text.")
    if not pending.get("target_label") and not pending.get("target_identity"):
        return uncertain("Field identity is unavailable.")
    field = _bound_field(nm.menu, pending)
    if (field is None or field.id in getattr(nm, "ambiguous_targets", ())
            or field.input_type == "password" or field.role == "password"):
        return uncertain("Could not reidentify the verified field on the fresh observation.")
    native = pending["mode"] == "native"
    if native and field.placeholder and (
        not pending.get("target_text_scope_signature")
        or pending["target_text_scope_signature"] != getattr(nm, "text_scope_signature", None)
    ):
        return uncertain("The scope containing the field changed.")
    intended = pending.get("intended")
    if not isinstance(intended, str):
        return uncertain("No public intended value is available for comparison.")
    current = getattr(nm, "values", {}).get(field.id, field.value)
    clipped = (_bounded_native_value(field) if native else
               field.value_truncated or (isinstance(current, str) and len(current) >= 200))
    expected = intended
    if pending["op"] == "append":
        was = _bound_field(prev, pending)
        if not was or (was.value is None and was.has_value):
            return uncertain("No bound prior field was available for append.")
        before = was.value or ""
        prior_clipped = _bounded_native_value(was) if native else (was.value_truncated or len(before) >= 200)
        if prior_clipped:
            expected = None
        else:
            lf = "\n" if native and before and not before.endswith("\n") else ""
            expected = before + lf + intended
    if current is None and field.has_value is False and expected:
        return uncertain("The verified field subsequently appeared empty.")
    if (isinstance(current, str) and expected is not None and current != expected
            and (not clipped or not expected.startswith(current.removesuffix("…")))):
        if (not native and not clipped and getattr(nm, "checked_projection", None) == (field.id, expected)
                and current == field.value == " ".join(expected.split())):
            return replace(r, effect="confirmed", evidence=(
                "The semantic preview collapsed whitespace. A fresh isolated read of the same field "
                "verified the exact text and caret."
            ))
        return uncertain("The fresh field conflicts with the exact insertion readback.")
    return replace(r, effect="confirmed", evidence="The full field and caret were verified at the end of typing.")
