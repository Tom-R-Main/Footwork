"""Opt-in multi-word sentence preview helper comparing pflow, pmixed, and pkeystroke."""

from __future__ import annotations

import contextlib
import statistics
from collections.abc import Iterator
from itertools import pairwise
from typing import Any

from jevdual import action_timing, typed_input
from jevdual.browser_driver import fast_pacing
from jevdual.performance_receipt import exact_bursts

PREVIEW_SENTENCE = "Ship the release notes today."
PREVIEW_ARMS = ("pflow", "pmixed", "pkeystroke")


@contextlib.contextmanager
def preview_scope(arm: str) -> Iterator[None]:
    """Enter the exact opt-in fast-pacing and typing-cadence scope for a preview arm."""
    if arm not in PREVIEW_ARMS:
        raise ValueError(f"unknown preview arm: {arm!r}")
    with contextlib.ExitStack() as stack:
        stack.enter_context(fast_pacing())
        if arm == "pmixed":
            stack.enter_context(typed_input.typing_cadence("natural"))
        elif arm == "pkeystroke":
            stack.enter_context(typed_input.typing_cadence("keystroke"))
        yield


def plan_sentence_preview(sentence: str = PREVIEW_SENTENCE) -> dict[str, dict[str, Any]]:
    """Summarize deterministic burst plans for pflow, pmixed, and pkeystroke on one sentence."""
    profiles = {"pflow": "efficient", "pmixed": "natural", "pkeystroke": "keystroke"}
    out: dict[str, dict[str, Any]] = {}
    for arm, prof in profiles.items():
        plan = typed_input.plan_typing(sentence, prof)
        pauses = [b.pause_ms for b in plan[1:]]
        word_pauses = [b.pause_ms for b in plan[1:] if b.boundary == "word"]
        within_pauses = [b.pause_ms for b in plan[1:] if b.boundary == "within"]
        out[arm] = {
            "bursts": len(plan),
            "total_target_pause_ms": sum(pauses),
            "mean_pause_ms": round(statistics.fmean(pauses), 2) if pauses else 0.0,
            "within_pause_range_ms": (min(within_pauses), max(within_pauses)) if within_pauses else None,
            "word_pause_range_ms": (min(word_pauses), max(word_pauses)) if word_pauses else None,
            "boundaries": [b.boundary for b in plan],
        }
    return out


async def measure_sentence_typing(
    bridge: Any,
    nm: Any,
    candidate_id: int,
    text: str = PREVIEW_SENTENCE,
    *,
    arm: str = "pkeystroke",
) -> dict[str, Any]:
    """Execute one guarded ``do type`` call under ``preview_scope(arm)`` and collect timings."""
    with preview_scope(arm), action_timing.collect() as spans:
        effect = await bridge.act(nm, "type", candidate_id, text)
    sends = [row for row in spans if row[0] == "typing.send"]
    pauses = [row for row in spans if row[0] == "typing.pause"]
    send_seps_ms = [round((b[1] - a[1]) / 1e6, 3) for a, b in pairwise(sends)]
    pending = {
        "mode": "browser",
        "op": "type",
        "target_id": candidate_id,
        "typing": effect.typing,
        "typing_profile": bridge.filmed.profile,
        "dispatched": effect.dispatched,
        "driver_effect": effect.effect,
    }
    return {
        "arm": arm,
        "effect": effect,
        "exact_bursts": exact_bursts(pending),
        "bursts": len(sends),
        "pause_spans": len(pauses),
        "send_separations_ms": send_seps_ms,
        "median_send_sep_ms": round(statistics.median(send_seps_ms), 3) if send_seps_ms else 0.0,
        "spans": spans,
    }
