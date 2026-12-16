"""Offline pixel controls for the fixed synthetic journey layouts."""

import io
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from evals.film_take import visible_fields as vf


def _frame(y, *, focus=64, prefix=0, last=0):
    frame = bytearray(b"\xff" * vf._FRAME)

    def paint(x, dy, count, rgb):
        start = (y + dy) * vf._ROW + (x - 64) * 3
        frame[start : start + count * 3] = bytes(rgb) * count

    paint(65, 2, focus, (120, 155, 201))
    for dy in range(24, 51):
        paint(70, dy, 2, (0, 0, 0))  # blinking empty caret outside the text region
    for dy in range(prefix):
        paint(74, 24 + dy, 1, (139, 139, 139))
    for dy in range(last):
        paint(115, 50 - dy, 1, (139, 139, 139))
    return bytes(frame)


def _decoder(monkeypatch, data, status=0):
    process = SimpleNamespace(stdout=io.BytesIO(data), returncode=status)
    monkeypatch.setattr(vf.subprocess, "Popen", lambda *args, **kwargs: nullcontext(process))


@pytest.mark.parametrize(("app", "y"), [("harbor", 1), ("folio", 0)])
def test_visible_bursts_and_transient_cues(monkeypatch, tmp_path, app, y):
    off = _frame(y, focus=63)
    empty = _frame(y, prefix=7)
    partial = _frame(y, prefix=8, last=7)
    done = _frame(y, prefix=8, last=8)
    # Discard two-frame flashes of focus, first ink and final ink.
    name = empty * 2 + off + empty * 3 + done * 2 + empty + partial * 3 + done * 2 + partial + done * 3
    city = _frame(y + 116) * 3 + _frame(y + 116, prefix=8, last=8) * 3
    _decoder(monkeypatch, name + city)
    assert vf.analyze(tmp_path / "anonymous.mp4", app) == {
        "name": {
            "focus_frame": 3,
            "text_frame": 9,
            "complete_frame": 15,
            "empty_frames": 6,
            "intermediate_frames": 6,
        },
        "city": {
            "focus_frame": 18,
            "text_frame": 21,
            "complete_frame": 21,
            "empty_frames": 3,
            "intermediate_frames": 0,
        },
    }


def test_refuse_missing_or_interrupted_completion(monkeypatch, tmp_path):
    prefix = _frame(0, prefix=8) * 5
    for tail in (b"", _frame(0, focus=0) + _frame(0, prefix=8, last=8) * 3):
        _decoder(monkeypatch, prefix + tail)
        with pytest.raises(ValueError, match="missing persistent"):
            vf.analyze(tmp_path / "movie.mp4", "folio")


def test_refuse_reversed_fields(monkeypatch, tmp_path):
    _decoder(monkeypatch, _frame(116, last=8) * 3 + _frame(0, last=8) * 3)
    with pytest.raises(ValueError, match="out-of-order"):
        vf.analyze(tmp_path / "movie.mp4", "folio")


def test_refuse_decode_errors(monkeypatch, tmp_path):
    movie = tmp_path / "movie.mp4"
    with pytest.raises(ValueError, match="unknown"):
        vf.analyze(movie, "unknown")
    _decoder(monkeypatch, b"\x00")
    with pytest.raises(ValueError, match="truncated"):
        vf.analyze(movie, "harbor")
    _decoder(monkeypatch, b"", status=1)
    with pytest.raises(ValueError, match="decode failed"):
        vf.analyze(movie, "harbor")
