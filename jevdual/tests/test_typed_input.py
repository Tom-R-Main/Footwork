"""Exact planning and interruption contracts for profiled browser typing. No desktop input."""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st
from jevdual.typed_input import PROFILES, plan_typing


@pytest.mark.parametrize("profile", sorted(PROFILES))
def test_unicode_clusters_are_indivisible_even_at_word_and_phrase_boundaries(profile):
    clusters = ["👩🏾‍💻", "👨‍👩‍👧‍👦", "e\u0301", "🇨🇦", "1️⃣", "क्ष", "\r\n", "한", "🌦️", "क़"]
    sample = clusters * 5
    text = "".join(sample)
    plan = plan_typing(text, profile)
    assert "".join(b.text for b in plan).encode() == text.encode()
    allowed = {sum(map(len, sample[:i])) for i in range(1, len(sample) + 1)}
    offset = 0
    for b in plan:
        offset += len(b.text)
        assert offset in allowed
        if "\r" in b.text:
            assert b.text == "\r\n"


@pytest.mark.parametrize("profile", sorted(PROFILES))
def test_cadence_distinguishes_words_phrases_and_lines(profile):
    text = "Extraordinarily simple! Next\nline"
    plan = plan_typing(text, profile)
    gaps = {b.boundary: b.pause_ms for b in plan}
    assert 0 == gaps["start"] < gaps["within"] < gaps["word"] < gaps["phrase"] < gaps["line"]
    assert all(not b.text.endswith(" ") for b in plan)
    assert any(b.text.startswith(" s") and b.boundary == "word" for b in plan)
    assert any(b.text.startswith(" N") and b.boundary == "phrase" for b in plan)
    assert all(b.text == "\n" for b in plan if "\n" in b.text)
    assert "Extra" not in repr(plan)


@given(st.text(), st.sampled_from(sorted(PROFILES)))
def test_plans_are_lossless_and_repeatable(text, profile):
    plan = plan_typing(text, profile)
    assert plan == plan_typing(text, profile)
    assert "".join(b.text for b in plan) == text
    assert all(b.text and 0 <= b.pause_ms <= 500 for b in plan)
    assert all(b.pause_ms > 0 for b in plan[1:])


def test_profiles_are_explicit_and_have_distinct_cadences():
    assert PROFILES == {"efficient", "natural", "presenter", "precise", "reduced-motion"}
    assert plan_typing("", "natural") == ()
    for profile in ("legacy", "invalid", ""):
        with pytest.raises(ValueError):
            plan_typing("private", profile)
    plans = {p: plan_typing("Demonstrate some deliberate pacing.", p) for p in PROFILES}
    assert len(set(plans.values())) == len(plans)
    assert len(plans["precise"]) > len(plans["natural"]) > len(plans["reduced-motion"])


@pytest.mark.parametrize("profile", sorted(PROFILES))
@pytest.mark.parametrize("source,join", [
    ("A\nB", True), ("A\n👩🏾‍💻!\nHello", True), ("a\n", False), ("\nb", False),
    ("a\n\nb", False), ("a\n b", False), ("\n", False), ("\n\n", False),
])
def test_plain_line_opening_preserves_cadence_and_exact_text(profile, source, join):
    from jevdual.typed_input import _editor_bursts

    plan = plan_typing(source, profile)
    rich = _editor_bursts(plan)
    assert "".join(b.text for b in rich) == source
    assert sum(b.pause_ms for b in rich) == sum(b.pause_ms for b in plan)
    assert all(b.text.count("\n") <= 1 for b in rich)
    assert any(b.text.startswith("\n") and b.text != "\n" for b in rich) is join
    assert (len(rich) < len(plan)) is join


@pytest.mark.parametrize("break_text,first,prior,accepted", [
    ("\nA", False, 6, True), ("\nA", False, 9, False), ("\nA", True, 6, False),
    ("\n\n", False, 6, False), ("\n A", False, 6, False), ("B\nA", False, 6, False),
])
def test_populated_line_preserves_the_original_block_chain(break_text, first, prior, accepted):
    from jevdual.typed_input import _compare, _Stopped

    before = {"frame": "f", "loader": "l", "node": 1, "block": 6, "previous": 5, "kind": "contenteditable"}
    after = dict(before, block=8, previous=prior)
    if accepted:
        _compare(before, after, inserted=break_text, first=first)
    else:
        with pytest.raises(_Stopped):
            _compare(before, after, inserted=break_text, first=first)
