"""Checks for phase accounting on the synthetic command clock and schedule balance."""

from types import SimpleNamespace

import pytest

from evals.film_take import Refused
from evals.film_take.phase_evidence import summarize


def look():
    return {"command": "look", "started_ns": 1, "ended_ns": 100,
            "phases": [["bind", 5, 25], ["bind.resolve", 6, 11], ["bind.attach", 11, 14],
                       ["observe", 28, 75], ["release", 80, 99]]}


def test_nested_costs_counted_once():
    times = summarize(look())
    assert sum(times.values()) == 99 and times["bind"] == 12 and times["unattributed"] == 13


@pytest.mark.parametrize("i,bad", [
    (0, ["bind", -1, 25]), (2, ["bind.attach", 13, 29]), (1, ["bind.resolve", True, 10]),
    (4, ["release", 80, 105]), (4, ["bind", 80, 99]), (4, ["secret", 80, 99]),
    (2, ["typing.send", 11, 14]), (3, ["observe", 88, 82]),
])
def test_phase_edits_rejected(i, bad):
    row = look()
    row["phases"][i] = bad
    with pytest.raises(Refused):
        summarize(row)


def test_do_typing_requires_single_burst_without_pause():
    row = {
        "command": "do", "started_ns": 1, "ended_ns": 200,
        "phases": [
            ["bind", 2, 10], ["ready", 11, 20], ["targeting", 21, 30], ["targeting.authorize", 22, 28],
            ["dispatch", 31, 90], ["typing.send", 40, 60], ["log", 91, 95], ["result", 96, 130],
            ["wait.observe", 100, 120], ["log", 131, 135], ["confirmation", 136, 150],
            ["hold", 151, 170], ["log", 171, 175], ["release", 176, 195],
        ],
    }
    times = summarize(row, shot=SimpleNamespace(op="type"))
    assert sum(times.values()) == 199 and times["typing.send"] == 20 and times["dispatch"] == 39
    paused = dict(row, phases=[*row["phases"][:6], ["typing.pause", 61, 70], ["typing.send", 71, 80], *row["phases"][6:]])
    with pytest.raises(Refused, match="cadence_mismatch"):
        summarize(paused, shot=SimpleNamespace(op="type"))
    click_with_typing = dict(row, phases=[["bind", 2, 10], ["observe", 11, 20], *row["phases"][2:]])
    with pytest.raises(Refused, match="cadence_mismatch"):
        summarize(click_with_typing, shot=SimpleNamespace(op="click"))


def test_registered_series_balances_layout_order_and_linear_drift():
    from itertools import permutations

    from scripts.linux.visible_schedule import schedule

    series = schedule()
    cells = set(series)
    assert len(series) == 40 and len(cells) == 10
    blocks = [series[i:i+10] for i in range(0, 40, 10)]
    assert all(set(b) == cells for b in blocks)
    assert all(sum(i for i, v in enumerate(series, 1) if v == c) == 82 for c in cells)
    assert all(sum(b.index(x) < b.index(y) for b in blocks) == 2 for x, y in permutations(cells, 2))
