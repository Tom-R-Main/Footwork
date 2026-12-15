"""Deterministic, lossless phrase planning for explicitly profiled filmed takes."""

from __future__ import annotations

from dataclasses import dataclass, field

from wcwidth import iter_graphemes


@dataclass(frozen=True)
class Burst:
    """One exact insertion, with the minimum pause *before* it. Text stays out of repr and receipts."""

    text: str = field(repr=False)
    pause_ms: int
    boundary: str


@dataclass(frozen=True)
class _Cadence:
    sizes: tuple[int, ...]
    within_ms: int
    word_ms: int
    phrase_ms: int
    line_ms: int


_CADENCES = {
    "efficient": _Cadence((6, 5, 7), 30, 65, 130, 175),
    "natural": _Cadence((3, 2, 4, 3), 65, 115, 235, 310),
    "presenter": _Cadence((3, 4, 2), 85, 160, 360, 475),
    "precise": _Cadence((1, 2, 1), 90, 145, 250, 330),
    "reduced-motion": _Cadence((12,), 20, 40, 90, 120),
}
PROFILES = frozenset(_CADENCES)
_PHRASE = frozenset(".,;:!?…—。！？、，；：؟،")
_LINE = frozenset(("\n", "\r", "\r\n"))


def plan_typing(text: str, profile: str) -> tuple[Burst, ...]:
    """Split only between Unicode extended graphemes, without rewriting any characters.

    Attach ordinary separating spaces to the *next* word. Chrome otherwise inserts a nonbreaking
    space at the temporary end of a rich editor. Newlines get their own insertion so that the
    editing block may change at precisely that boundary. Never synthesize a correction or a key.
    """
    if profile not in _CADENCES:
        raise ValueError("typing requires a named filmed profile")
    cadence = _CADENCES[profile]
    clusters = list(iter_graphemes(text))
    bursts: list[Burst] = []
    start = 0
    while start < len(clusters):
        previous = clusters[start - 1] if start else ""
        current = clusters[start]
        if not start:
            boundary, pause = "start", 0
        elif previous in _LINE:
            boundary, pause = "line", cadence.line_ms
        elif previous in _PHRASE or current in _LINE:
            boundary, pause = "phrase", cadence.phrase_ms
        elif current.isspace():
            boundary, pause = "word", cadence.word_ms
        else:
            boundary, pause = "within", cadence.within_ms
        end = start + 1
        if current not in _LINE:
            size = cadence.sizes[len(bursts) % len(cadence.sizes)]
            # Include one non-space grapheme even for a one-grapheme cadence.
            if current.isspace():
                size = max(size, 2)
            while end < len(clusters) and end - start < size:
                nxt = clusters[end]
                if nxt in _LINE or clusters[end - 1] in _PHRASE:
                    break
                if nxt.isspace() and not clusters[end - 1].isspace():
                    break
                end += 1
        bursts.append(Burst("".join(clusters[start:end]), pause, boundary))
        start = end
    return tuple(bursts)
