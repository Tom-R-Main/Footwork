"""Verify mathematical balance guarantees of the 24-run v2 pacing schedule."""

from __future__ import annotations

from itertools import permutations

from scripts.linux.v2_schedule import ARMS, LAYOUTS, schedule


def test_v2_schedule_structure_and_zero_linear_drift() -> None:
    series = schedule()
    expected_cells = {f"{arm}_{layout}" for arm in ARMS for layout in LAYOUTS}
    assert len(series) == 24
    assert set(series) == expected_cells

    blocks = [series[i : i + 6] for i in range(0, 24, 6)]
    assert len(blocks) == 4
    assert all(set(block) == expected_cells for block in blocks)
    assert blocks[2] == blocks[0][::-1]
    assert blocks[3] == blocks[1][::-1]

    # Exact mean 1-based run index 12.5 (sum = 50 across 4 blocks) for every (arm, layout) cell.
    for cell in expected_cells:
        positions = [idx for idx, value in enumerate(series, 1) if value == cell]
        assert len(positions) == 4
        assert sum(positions) == 50
        assert sum(positions) / len(positions) == 12.5


def test_v2_schedule_exact_reversed_pair_order() -> None:
    series = schedule()
    blocks = [series[i : i + 6] for i in range(0, 24, 6)]

    # Exact 2:2 reversed pair order across all ordered pairs of arms on each layout.
    for layout in LAYOUTS:
        layout_cells = [f"{arm}_{layout}" for arm in ARMS]
        for first, second in permutations(layout_cells, 2):
            precedes = sum(block.index(first) < block.index(second) for block in blocks)
            assert precedes == 2

    # Stronger check: exact 2:2 reversed pair order across all 30 ordered cell pairs.
    all_cells = sorted(set(series))
    for first, second in permutations(all_cells, 2):
        assert sum(block.index(first) < block.index(second) for block in blocks) == 2


def test_v2_schedule_waves_no_repeats_and_half_layout_balance() -> None:
    series = schedule()
    arms = [entry.split("_", 1)[0] for entry in series]
    layouts = [entry.split("_", 1)[1] for entry in series]

    # Every 3-run wave contains all 3 arms once.
    waves = [arms[i : i + 3] for i in range(0, 24, 3)]
    assert len(waves) == 8
    assert all(set(wave) == set(ARMS) for wave in waves)

    # Zero back-to-back same-arm repeats anywhere across the 24-run sequence.
    assert all(arms[i] != arms[i + 1] for i in range(len(arms) - 1))

    # Balanced layout order sums in each 12-run half (and overall).
    first_half = layouts[:12]
    second_half = layouts[12:]
    assert sum(i for i, lay in enumerate(first_half, 1) if lay == "harbor") == 39
    assert sum(i for i, lay in enumerate(first_half, 1) if lay == "folio") == 39
    assert sum(i for i, lay in enumerate(second_half, 13) if lay == "harbor") == 111
    assert sum(i for i, lay in enumerate(second_half, 13) if lay == "folio") == 111
    assert sum(i for i, lay in enumerate(second_half, 1) if lay == "harbor") == 39
    assert sum(i for i, lay in enumerate(second_half, 1) if lay == "folio") == 39
    assert sum(i for i, lay in enumerate(layouts, 1) if lay == "harbor") == 150
    assert sum(i for i, lay in enumerate(layouts, 1) if lay == "folio") == 150
