"""Layer 1 — Verifiable action receipts, visible effect diffs, and delivery records."""

from __future__ import annotations

from jevdual.delivery import DELIVERY_WORDS, Delivery, delivery_between
from jevdual.effects import Effect, diff
from jevdual.receipts import (
    DELIVERY_TEXT,
    EFFECT_WORDS,
    Receipt,
    action_lines,
    receipt_from_effect,
    receipt_from_native,
    receipt_text,
)

__all__ = [
    "DELIVERY_TEXT",
    "DELIVERY_WORDS",
    "EFFECT_WORDS",
    "Delivery",
    "Effect",
    "Receipt",
    "action_lines",
    "delivery_between",
    "diff",
    "receipt_from_effect",
    "receipt_from_native",
    "receipt_text",
]
