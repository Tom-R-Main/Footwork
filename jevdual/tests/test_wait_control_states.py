"""Observation health signals for targeted waits are local metadata, never execution grants."""
from jevdual.browser_driver import menu_from_semantic
from jevdual.native import menu_from_snapshot


def test_web_explicit_states_only():
    def ref(i, states):
        return {"ref": f"ref:{i}", "role": "button", "name": str(i), "states": states}

    page = menu_from_semantic({"refs": [
        ref(1, {"disabled": False, "focused": False}),
        ref(2, {"disabled": True, "enabled": True}),
        ref(3, {"enabled": "true", "focused": 1}),
    ]})
    assert page.control_states == {1: {"enabled": True, "focused": False}, 2: {"enabled": False}, 3: {}}
    assert "enabled" not in page.menu.candidate(1).to_state()


def test_native_controls_drop_disabled_and_keep_unknown_distinct():
    elements = [{"element_index": i, "role": "AXButton", "actions": ["AXPress"],
                 "element_token": str(i), "label": str(i), "enabled": value}
                for i, value in enumerate((True, False, None), 1)]
    native = menu_from_snapshot({"elements": elements})
    assert native.control_states == {1: {"enabled": True}, 3: {}}
    assert not native.menu.candidate(2)
