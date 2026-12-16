"""Display-frame measurements for the fixed 1920×1080, 30 fps synthetic journeys.

Use only on trusted originals with geometry, rate and field values already checked
by the recording and fixture oracles. Ink detects appearance, not text identity.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import NamedTuple

# Origins from results/film-early-journey-v1-20261215/report.md. City is 116 px below Name.
_ORIGINS = {"harbor": (280, 545), "folio": (1000, 496)}
# Crop both fields together, keeping the YUV420 origin even before RGB conversion.
_LEFT, _WIDTH, _HEIGHT = 64, 96, 168
_ROW = 3 * _WIDTH
_FRAME = _ROW * _HEIGHT


class _Cues(NamedTuple):
    focus: bool
    text: bool
    complete: bool


def _cues(frame: bytes, y: int) -> _Cues:
    """Use inclusive coordinates relative to the field origin."""
    start = (y + 2) * _ROW + (65 - _LEFT) * 3
    border = frame[start : start + 80 * 3]
    if sum(b - r > 80 for r, b in zip(border[::3], border[2::3])) < 64:
        return _Cues(False, False, False)

    # x=74..133 excludes the empty caret. x=110..115 intersects the last
    # glyph of Atlas and Lima, clear of the Atl, Lim and full-value carets.
    start = (y + 24) * _ROW + (74 - _LEFT) * 3
    ink = last = 0
    for left in range(start, start + 27 * _ROW, _ROW):
        red = frame[left : left + 60 * 3 : 3]
        ink += sum(r < 140 for r in red)
        last += sum(r < 140 for r in red[36:42])
    return _Cues(True, ink >= 8, last >= 8)


def _measure(samples: list[_Cues]) -> dict[str, int]:
    """Take the first of three consecutive frames for each cue within one focus."""
    focus = text = None
    for i, (a, b, c) in enumerate(zip(samples, samples[1:], samples[2:])):
        if not (a.focus and b.focus and c.focus):
            if focus is not None:
                break
            continue
        if focus is None:
            focus = i
        if text is None and a.text and b.text and c.text:
            text = i
        if text is not None and a.complete and b.complete and c.complete:
            return {
                "focus_frame": focus,
                "text_frame": text,
                "complete_frame": i,
                "empty_frames": text - focus,
                "intermediate_frames": i - text,
            }
    raise ValueError("missing persistent field cues within one focus")


def analyze(movie: Path, app: str) -> dict[str, dict[str, int]]:
    """Return zero-based displayed frame indices and durations, without retiming."""
    if app not in _ORIGINS:
        raise ValueError("unknown journey layout")
    x, y = _ORIGINS[app]
    offset = y % 2
    crop = f"crop={_WIDTH}:{_HEIGHT}:{x + _LEFT}:{y - offset},format=rgb24"
    command = [
        "ffmpeg", "-nostdin", "-v", "error", "-xerror", "-protocol_whitelist", "file",
        "-i", str(movie.resolve()), "-map", "0:v:0", "-vf", crop,
        "-fps_mode", "passthrough", "-f", "rawvideo", "pipe:1",
    ]
    name, city = [], []
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as decoder:
        assert decoder.stdout is not None
        while frame := decoder.stdout.read(_FRAME):
            if len(frame) != _FRAME:
                raise ValueError("truncated journey frame")
            name.append(_cues(frame, offset))
            city.append(_cues(frame, offset + 116))
    if decoder.returncode:
        raise ValueError("journey decode failed")
    fields = {"name": _measure(name), "city": _measure(city)}
    if fields["city"]["focus_frame"] <= fields["name"]["complete_frame"]:
        raise ValueError("out-of-order field transitions")
    return fields
