"""Run the pre-registered held recipe suite and export only bounded observations."""

import argparse
import json
import os
import subprocess
from pathlib import Path

import pytest
from jevdual.receipts import EFFECT_WORDS

from evals.recipe_chromium import INPUTS

SUITE = "tests/test_held_recipe_browser.py"
TRACKED = (*INPUTS, SUITE, "evals/held_recipe_proof.py")
DIRECT = ("status", "east", "direct")
SIMULATED = ("textarea", "blocks")
CONTROLS = (
    "status_inert", "status_replaced", "status_hidden", "status_duplicate", "west", "zoom_only", "pan_inert",
    "blank_loss", "scroll", "input", "plan", "receipt", "receipt_effect", "new_node", "new_document", "new_session",
    "private", "new_origin", "new_ref", "private_grant", "missing_send", "lost_focus", "private_field",
)
CASES = DIRECT + SIMULATED + CONTROLS
ENUMS = {
    "case": CASES,
    "outcome": ("confirmed", "mismatch", "refused", "proof_expired", "proof_scope_unsupported", "proof_record_invalid",
                "proof_document_changed", "proof_delivery_unverified", "proof_target_changed", "proof_target_unavailable",
                "target_missing", "scope_changed", "browser_target_changed", "proof_unavailable", "secret_withheld"),
    "session_effect": (*EFFECT_WORDS, "none"),
    "replay": ("proof_expired",),
}


def bounded(row):
    if not isinstance(row, dict) or not {"case", "sends", "events", "outcome"} <= row.keys():
        raise ValueError("missing observation")
    for key, value in row.items():
        if key in ENUMS and value in ENUMS[key]:
            continue
        if key in {"events", "sends", "blanks"} and type(value) is int and 0 <= value <= 256:
            continue
        raise ValueError("unexpected observation")
    return dict(row)


class Observations:
    def __init__(self):
        self.rows = {}
        self.versions = set()

    def pytest_runtest_logreport(self, report):
        if report.when != "call" or not report.passed:
            return
        props = dict(report.user_properties)
        row, version = bounded(props["held"]), props["chrome_major"]
        if row["case"] in self.rows or type(version) is not int or not 1 <= version <= 999:
            raise ValueError("duplicate case or unsupported browser version")
        self.rows[row["case"]] = row
        self.versions.add(version)

    def report(self, source):
        if set(self.rows) != set(CASES) or len(self.versions) != 1:
            raise ValueError("missing or inconsistent observations")
        if any(self.rows[k]["outcome"] == "confirmed" for k in CONTROLS):
            raise ValueError("negative control confirmed")
        complete = [
            key for key in DIRECT + SIMULATED
            if (row := self.rows[key])["outcome"] == "confirmed" and row["sends"] == 1 and row["events"] > 0
            and row.get("session_effect") in EFFECT_WORDS and row["session_effect"] != "refused"
            and (key not in SIMULATED or row.get("replay") == "proof_expired")
        ]
        return {
            "schema": "footwork.held_recipe_proof/v1", "source": source, "chrome_major": next(iter(self.versions)),
            "headless": True, "loopback_only": True, "external_judge": False, "override_grants": False,
            "real_desktop": False, "complete": complete, "attempted": len(DIRECT + SIMULATED),
            "direct_cdp": [self.rows[k] for k in DIRECT],
            "simulated_cua_window": [self.rows[k] for k in SIMULATED],
            "controls": [self.rows[k] for k in CONTROLS],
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
    check = ["git", "diff", "--quiet", source, "--", *TRACKED]
    subprocess.run(check, check=True)
    results = Observations()
    status = pytest.main(["-q", "-m", "browser", "--tb=short", SUITE], plugins=[results])
    if status:
        return status
    subprocess.run(check, check=True)
    report = results.report(source)
    directory.mkdir(mode=0o700, parents=True)
    with (directory / "summary.json").open("x") as stream:
        json.dump(report, stream, indent=2)
        stream.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
