"""Execute the registered headless fixture cases and retain only bounded observations.

Run from jevdual with JEVDUAL_BROWSER_TESTS=1 uv run --no-sync python -m evals.recipe_chromium NEW_DIR.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from pathlib import Path

import pytest
from jevdual.receipts import EFFECT_WORDS

SUITE = "tests/test_recipes_browser.py"
INPUTS = (
    SUITE, "tests/conftest.py", "tests/test_surface_inspect_browser.py", "tests/test_typed_input_browser.py",
    "tests/fixtures/typed_input.py", "python/jevdual", "evals/recipe_chromium.py", "vendor/cua-driver/native-source.tar.gz",
)
WORKFLOWS = ("zoom", "reflow", "pan", "readout", "editor")
CONTROLS = ("inspect", "inert", "stale", "mislabel", "duplicate", "two_hashes")
DIAGNOSTICS = ("textarea", "blocks", "collapsed")
CASES = WORKFLOWS + CONTROLS + DIAGNOSTICS
ENUMS = {
    "case": CASES,
    "outcome": ("confirmed", "mismatch", "unreadable", "refused", "scope_missing", "stale_ref",
                "target_missing", "target_ambiguous", "viewport_unreadable"),
    "diagnostic": ("confirmed", "mismatch"),
    "comparison": ("exact", "blank_lines_lost"),
    "reason": ("value_normalized_by_route", "browser_mutation_unqualified"),
    "receipt": EFFECT_WORDS,
}
FLAGS = {"dispatched", "changed", "fresh", "session_unchanged", "private_omitted", "exact"}
COUNTS = {"events", "exit", "observed_blanks", "expected_blanks", "wrong_target_events"}


def bounded(row):
    """Reject any new string field or unbounded value before creating a public receipt."""
    if not isinstance(row, dict) or not {"case", "outcome", "events"} <= row.keys():
        raise ValueError("missing recipe observation")
    for key, value in row.items():
        if key in ENUMS and value in ENUMS[key]:
            continue
        if key in FLAGS and type(value) is bool:
            continue
        if key in COUNTS and type(value) is int and 0 <= value <= 256:
            continue
        raise ValueError("unexpected recipe observation")
    return dict(row)


class Observations:
    def __init__(self):
        self.rows = {}
        self.versions = set()

    def pytest_runtest_logreport(self, report):
        if report.when != "call" or not report.passed:
            return
        properties = dict(report.user_properties)
        row = bounded(properties["recipe"])
        version = properties["chrome_major"]
        if row["case"] in self.rows or type(version) is not int or not 1 <= version <= 999:
            raise ValueError("duplicate case or unsupported browser version")
        self.rows[row["case"]] = row
        self.versions.add(version)

    def report(self, source):
        if set(self.rows) != set(CASES) or len(self.versions) != 1:
            raise ValueError("missing fixture observations or inconsistent browser version")
        complete = [
            case for case in WORKFLOWS if self.rows[case]["outcome"] == "confirmed"
            and self.rows[case].get("dispatched") is True and self.rows[case].get("changed") is True
            and self.rows[case].get("receipt") in EFFECT_WORDS and self.rows[case]["receipt"] != "refused"
            and self.rows[case]["events"] == 1 and self.rows[case].get("wrong_target_events") == 0
        ]
        return {
            "schema": "footwork.recipe_chromium/v1", "source": source, "chrome_major": next(iter(self.versions)),
            "headless": True, "loopback_only": True, "external_judge": False, "override_grants": False,
            "complete": complete, "attempted": len(WORKFLOWS),
            "direct_cdp": [self.rows[case] for case in WORKFLOWS],
            "controls": [self.rows[case] for case in CONTROLS],
            "simulated_cua_diagnostics": [self.rows[case] for case in DIAGNOSTICS],
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    directory = parser.parse_args().directory
    if os.environ.get("FOOTWORK_LIVE") == "1" or os.environ.get("JEVDUAL_BROWSER_TESTS") != "1":
        parser.error("requires JEVDUAL_BROWSER_TESTS=1 without FOOTWORK_LIVE")
    if directory.exists() or directory.is_symlink():
        parser.error("choose a new results directory")
    source = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    check = ["git", "diff", "--quiet", source, "--", *INPUTS]
    subprocess.run(check, check=True)
    observations = Observations()
    result = pytest.main(["-q", "-m", "browser", "--tb=short", SUITE], plugins=[observations])
    if result:
        return result
    subprocess.run(check, check=True)
    report = observations.report(source)
    directory.mkdir(mode=0o700, parents=True)
    with (directory / "summary.json").open("x") as stream:
        json.dump(report, stream, indent=2)
        stream.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
