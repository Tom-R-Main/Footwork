"""Only bounded, complete case evidence may leave the disposable recipe fixtures."""

from types import SimpleNamespace

import pytest

from evals.recipe_chromium import Observations, bounded


@pytest.mark.parametrize("extra", [
    {"text": "PRIVATE"}, {"outcome": "PRIVATE"}, {"receipt": "PRIVATE"}, {"events": True},
    {"events": -1}, {"case": "other"}, {"exact": 1}, {"version": "PRIVATE"},
])
def test_recipe_receipt_rejects_other_fields_and_content(extra):
    with pytest.raises(ValueError, match="unexpected"):
        bounded({"case": "inspect", "events": 0, "outcome": "scope_missing", **extra})


def test_recipe_receipt_cannot_count_skips_or_duplicate_cases():
    results = Observations()
    props = [("recipe", {"case": "inspect", "events": 0, "outcome": "scope_missing"}), ("chrome_major", 150)]
    results.pytest_runtest_logreport(SimpleNamespace(when="setup", passed=True, user_properties=props))
    results.pytest_runtest_logreport(SimpleNamespace(when="call", passed=False, user_properties=props))
    assert not results.rows
    event = SimpleNamespace(when="call", passed=True, user_properties=props)
    results.pytest_runtest_logreport(event)
    with pytest.raises(ValueError, match="duplicate"):
        results.pytest_runtest_logreport(event)
    with pytest.raises(ValueError, match="missing"):
        results.report("fixture")
