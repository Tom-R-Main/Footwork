"""In-memory pins cannot be substituted by plausible plan or delivery metadata."""

import pytest
from jevdual import recipe_observer as proof
from jevdual.effectors.base import BrowserReply
from jevdual.recipes.plan import builtin_recipes, check_plan, make_plan
from jevdual.recipes.verify import Viewport, verify_viewport

from tests.test_recipes import _cand, _session


@pytest.mark.parametrize("change", ["ref", "target_id", "tab_id", "owner", "text", "replace", "method", "reuse"])
def test_binding_requires_the_actual_one_shot_send(change):
    watch = proof.Watch("plan", "session", "scope", "url", 0, float("inf"), "loader", 9, "editor",
                        1, "Draft", proof.digest(b"AB"), True, 0, None, snapshots=1, binding=("id", "tab", "fresh:1"))
    args = {"target_id": "id", "tab_id": "tab", "ref": "fresh:1", "text": "AB", "replace": False}
    claim = {"owner": "session"}
    reply = BrowserReply("ok", "", False, {"delivery": {"mode": "background", "delivered_count": 2}},
                         effect="unverifiable")
    if change == "reuse":
        assert watch.track("type_text", args, reply, claim) is watch
    if change in args:
        args[change] = True if change == "replace" else "CD"
    if change == "owner":
        claim["owner"] = "unrelated"
    assert watch.track("click" if change == "method" else "type_text", args, reply, claim) is None


@pytest.mark.parametrize("step", [0, 1, 2])
def test_held_check_does_not_echo_altered_argv(tmp_path, step):
    root = _session(tmp_path, candidates=[_cand(3, "Draft", "textbox", ["type"])])
    recipe = builtin_recipes()[proof.EDITOR]
    plan = make_plan(recipe, "builtin", root, inputs={"text": "-example"}, held_proof=True)
    assert check_plan(recipe, plan, root)["commands"] == plan["commands"]
    plan["commands"][step].append("--authorize")
    with pytest.raises(proof.RecipeError, match="proof_record_invalid"):
        check_plan(recipe, plan, root)


@pytest.mark.parametrize(("lat", "lon", "ok"), [(0, -179, True), (1, -179, False), (0, 178, False),
                                                (0, -1, False), (0, 179, False)])
def test_eastward_pan_guards_wrap_and_latitude(lat, lon, ok):
    expect = {"zoom": "unchanged", "center": "east"}
    verdict = verify_viewport(Viewport(0, 179, 7), Viewport(lat, lon, 7), expect)
    assert verdict["status"] == ("confirmed" if ok else "mismatch")


@pytest.mark.parametrize("extra", [
    {"value": "private"}, {"events": 257}, {"sends": True}, {"blanks": -1},
    {"case": "private content"}, {"outcome": "page content"}, {"session_effect": "raw"},
])
def test_report_content_is_bounded(extra):
    from evals.held_recipe_proof import bounded

    with pytest.raises(ValueError, match="unexpected"):
        bounded({"case": "east", "sends": 1, "events": 1, "outcome": "confirmed", **extra})


def test_report_rejects_skips_and_duplicates():
    from types import SimpleNamespace

    from evals.held_recipe_proof import Observations

    results = Observations()
    props = [("held", {"case": "east", "sends": 1, "events": 1, "outcome": "confirmed"}), ("chrome_major", 150)]
    results.pytest_runtest_logreport(SimpleNamespace(when="setup", passed=True, user_properties=props))
    results.pytest_runtest_logreport(SimpleNamespace(when="call", passed=False, user_properties=props))
    assert not results.rows
    event = SimpleNamespace(when="call", passed=True, user_properties=props)
    results.pytest_runtest_logreport(event)
    with pytest.raises(ValueError, match="duplicate"):
        results.pytest_runtest_logreport(event)
    with pytest.raises(ValueError, match="missing"):
        results.report("fixture")
