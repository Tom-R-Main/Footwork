"""Opt-in scroll pan duration and explicit inert lanes, offline on simulated iOS and Android replies."""

from __future__ import annotations

import pytest
from jevdual.mobile import capabilities, driver, export

from tests.test_mobile import APP, call, device, node, observed  # noqa: F401
from tests.test_mobile_export import _details, _load, _mapping, add, invoke  # noqa: F401

# FakeDevice panel: x 40, y 300, 320 × 400 in a 400 × 800 viewport. Center (200, 500).
DEFAULT = {("scroll", "down"): ("gesture", "pan", "200", "600", "0", "-200", "450"),
           ("swipe", "down"): ("swipe", "200", "400", "200", "600"),
           ("swipe", "right"): ("swipe", "120", "500", "280", "500")}


def motion(gen, action="scroll", direction="down", *extra, op="paced"):
    return ["do", action, "scroll_panel", "--direction", direction, "--expect-id", "filter_applied",
            "--expect-state", "appears", "--generation", gen, "--operation-id", op, *extra]


def blocker(x, y, **kwargs):
    fields = {"type": "Button", "bundleId": APP} | kwargs
    return node("blocker", "e77", **(fields | {"rect": {"x": x - 10, "y": y - 10, "width": 20, "height": 20}}))


def test_capabilities_describe_requested_bounds(call):  # noqa: F811
    report = call("capabilities")
    assert report["pan_duration_ms"] == {"minimum": 100, "maximum": 5000, "default": 450,
                                         "actions": ["scroll"], "basis": "requested_not_measured"}
    assert report["lanes"]["selection"] == "explicit_only" and report["lanes"]["default"] == "center"
    assert report["distance_percent"] == {"minimum": 10, "maximum": 50, "default": 50}


@pytest.mark.parametrize("duration", [None, 450, 100, 1200, 5000])
def test_scroll_duration_is_a_declared_driver_argument(call, device, observed, duration):  # noqa: F811
    extra = [] if duration is None else ["--pan-duration-ms", str(duration)]
    receipt = call(*motion(observed, "scroll", "down", *extra))["receipt"]
    assert receipt["verified"]
    assert device.sent == [(DEFAULT["scroll", "down"][:-1] + (str(duration or 450),), b"")]
    if duration is None:
        assert "pan_duration_ms" not in receipt["details"] and "lane" not in receipt["details"]
    else:
        assert receipt["details"]["pan_duration_ms"] == duration


@pytest.mark.parametrize("action,direction,duration", [
    ("scroll", "down", 99), ("scroll", "down", 5001), ("scroll", "down", 16), ("scroll", "down", 10000),
    ("scroll", "down", 0), ("scroll", "down", -450), ("swipe", "down", 450), ("swipe", "right", 1200),
])
def test_unsupported_durations_never_dispatch(call, device, observed, action, direction, duration):  # noqa: F811
    receipt = call(*motion(observed, action, direction, "--pan-duration-ms", str(duration)), rc=4)["receipt"]
    assert receipt["reason"] == "invalid_pan_duration" and not device.sent


def test_duration_and_lane_are_not_tap_options(call, device, observed):  # noqa: F811
    def tap(gen):
        return ["do", "tap", "apply_filter", "--expect-id", "filter_applied", "--expect-state", "appears",
                "--generation", gen]

    assert call(*tap(observed), "--operation-id", "t1", "--pan-duration-ms", "900",
                rc=4)["receipt"]["reason"] == "invalid_pan_duration"
    assert call(*tap(call("look")["generation"]), "--operation-id", "t2", "--lane", "left",
                rc=4)["receipt"]["reason"] == "invalid_lane"
    assert not device.sent


@pytest.mark.parametrize("value", ["1.5", "fast", "", "1e3"])
def test_non_integer_duration_is_rejected_by_the_parser(call, device, observed, value):  # noqa: F811
    with pytest.raises(SystemExit):
        call(*motion(observed, "scroll", "down", "--pan-duration-ms", value))
    assert not device.sent


@pytest.mark.parametrize("action,direction", [("scroll", "down"), ("swipe", "down"), ("swipe", "right")])
def test_button_at_default_start_refuses_without_a_lane(call, device, action, direction):  # noqa: F811
    plan = DEFAULT[action, direction]
    x, y = (int(plan[2]), int(plan[3])) if action == "scroll" else (int(plan[1]), int(plan[2]))
    device.tree["nodes"].append(blocker(x, y))
    call(*device.start)
    receipt = call(*motion(call("look")["generation"], action, direction), rc=4)["receipt"]
    assert receipt["reason"] == "actionable_contact" and not device.sent


@pytest.mark.parametrize("action,direction,lane,expected", [
    ("scroll", "down", "left", ("gesture", "pan", "120", "600", "0", "-200", "450")),
    ("scroll", "down", "right", ("gesture", "pan", "280", "600", "0", "-200", "450")),
    ("scroll", "down", "center", None),
    ("swipe", "down", "left", ("swipe", "120", "400", "120", "600")),
    ("swipe", "down", "right", ("swipe", "280", "400", "280", "600")),
    ("swipe", "right", "top", ("swipe", "120", "400", "280", "400")),
    ("swipe", "right", "bottom", ("swipe", "120", "600", "280", "600")),
    ("scroll", "right", "top", ("gesture", "pan", "280", "400", "-160", "0", "450")),
])
def test_explicit_lane_moves_only_the_cross_axis(call, device, action, direction, lane, expected):  # noqa: F811
    # The button sits on the default center start only. Footwork never moves there by itself.
    if (action, direction) in DEFAULT:
        plan = DEFAULT[action, direction]
        x, y = (int(plan[2]), int(plan[3])) if action == "scroll" else (int(plan[1]), int(plan[2]))
        device.tree["nodes"].append(blocker(x, y))
    call(*device.start)
    gen = call("look")["generation"]
    if expected is None:
        assert call(*motion(gen, action, direction, "--lane", lane), rc=4)["receipt"]["reason"] == "actionable_contact"
        assert not device.sent
        return
    receipt = call(*motion(gen, action, direction, "--lane", lane))["receipt"]
    assert receipt["verified"] and receipt["details"]["lane"] == lane
    assert device.sent == [(expected, b"")]


@pytest.mark.parametrize("kind,reason", [
    ("button", "actionable_contact"), ("clickable", "actionable_contact"), ("editable", "actionable_contact"),
    ("foreign", "foreign_contact"), ("ancestor", "actionable_contact"), ("system", "foreign_contact"),
])
@pytest.mark.parametrize("action", ["scroll", "swipe"])
def test_obstructed_lane_keeps_existing_refusals(call, device, kind, reason, action):  # noqa: F811
    x, y = 120, 600 if action == "scroll" else 400
    nodes = device.tree["nodes"]
    if kind == "ancestor":
        # A clickable container around the whole panel still receives the contact.
        nodes.insert(0, node("card", "e70", type="Other", clickable=True,
                             rect={"x": 20, "y": 280, "width": 360, "height": 440}))
    else:
        extra = {"button": {}, "clickable": {"type": "Other", "clickable": True},
                 "editable": {"type": "Other", "editable": True},
                 "foreign": {"type": "Other", "bundleId": "another.app"},
                 "system": {"type": "Other", "systemBar": "status"}}[kind]
        nodes.append(blocker(x, y, **extra))
    call(*device.start)
    receipt = call(*motion(call("look")["generation"], action, "down", "--lane", "left",
                           "--pan-duration-ms" if action == "scroll" else "--distance-percent",
                           "1500" if action == "scroll" else "50"), rc=4)["receipt"]
    assert receipt["reason"] == reason and not device.sent


@pytest.mark.parametrize("action,direction,lane", [
    ("scroll", "down", "top"), ("scroll", "up", "bottom"), ("swipe", "right", "left"),
    ("swipe", "left", "right"), ("scroll", "left", "left"),
])
def test_lane_must_cross_the_motion_axis(call, device, observed, action, direction, lane):  # noqa: F811
    receipt = call(*motion(observed, action, direction, "--lane", lane), rc=4)["receipt"]
    assert receipt["reason"] == "invalid_lane" and not device.sent


def test_unknown_lane_is_rejected_by_the_parser(call, device, observed):  # noqa: F811
    with pytest.raises(SystemExit):
        call(*motion(observed, "scroll", "down", "--lane", "120"))
    assert not device.sent


@pytest.mark.parametrize("lane,ok", [("center", True), ("left", False), ("right", True)])
def test_lane_outside_safe_interior_refuses(call, device, lane, ok):  # noqa: F811
    # A panel at the left edge: center x 30, left lane x 15 is under the 5% margin of 400.
    device.panel["rect"] = {"x": 0, "y": 300, "width": 60, "height": 400}
    call(*device.start)
    gen = call("look")["generation"]
    result = call(*motion(gen, "scroll", "down", "--lane", lane), rc=0 if ok else 4)["receipt"]
    if ok:
        assert result["verified"] and len(device.sent) == 1
    else:
        assert result["reason"] == "unsafe_path" and not device.sent


def test_lane_and_duration_survive_export_with_requested_basis(tmp_path, invoke, monkeypatch, device):  # noqa: F811
    monkeypatch.setattr(driver, "boot_identity", lambda: "test-boot")

    def do(*args, **kwargs):
        return invoke(*args, session="demo", **kwargs)

    do(*device.start)
    receipt = do(*motion(do("look")["generation"], "scroll", "down", "--lane", "right",
                         "--pan-duration-ms", "1800", "--distance-percent", "25"))["receipt"]
    assert receipt["verified"] and device.sent == [(("gesture", "pan", "280", "600", "0", "-100", "1800"), b"")]
    dest = tmp_path / "paced"
    assert do("export", "--output", dest)["events"] == 1
    event = _load(dest)["events"][0]
    assert event["intent"] == {"basis": "requested_driver_endpoints", "direction": "down",
                               "start": [0.7, 0.75], "end": [0.7, 0.625], "requested_duration_ms": 1800}
    timeline = _load(dest)
    assert timeline["device_contacts"] == "unmeasured"


def test_legacy_default_export_is_unchanged(tmp_path, invoke, add):  # noqa: F811
    add(op="legacy")
    add(op="declared-default", details=_details() | {"pan_duration_ms": 450})
    dest = tmp_path / "legacy"
    assert invoke("export", "--output", dest, *_mapping())["cues"] == 2
    legacy, declared = _load(dest)["events"]
    assert legacy["intent"] == {"basis": "requested_driver_endpoints", "direction": "down",
                                "start": [0.5, 0.75], "end": [0.5, 0.5]}
    assert declared["intent"] == legacy["intent"] | {"requested_duration_ms": 450}
    assert legacy["cue"] == declared["cue"] == {"start_ms": 122, "end_ms": 458}
    assert "duration" not in (dest / export.CUES).read_text().lower()


def _plan(duration):
    return ["gesture", "pan", "200", "600", "0", "-200", duration]


def test_declared_duration_yields_a_cue(tmp_path, invoke, add):  # noqa: F811
    add(details=_details() | {"plan": _plan("1200"), "pan_duration_ms": 1200, "lane": "center"})
    dest = tmp_path / "declared"
    assert invoke("export", "--output", dest, *_mapping())["cues"] == 1
    event = _load(dest)["events"][0]
    assert event["intent"]["requested_duration_ms"] == 1200
    assert event["cue"] == {"start_ms": 122, "end_ms": 458}
    assert set(event["intent"]) == {"basis", "direction", "start", "end", "requested_duration_ms"}


@pytest.mark.parametrize("change", [
    {"plan": _plan("1200")},                                   # undeclared non-default
    {"plan": _plan("450"), "pan_duration_ms": 1200},           # declaration disagrees with plan
    {"plan": _plan("1200"), "pan_duration_ms": 1300},
    {"plan": _plan("1200"), "pan_duration_ms": "1200"},
    {"plan": _plan("1"), "pan_duration_ms": True},
    {"plan": _plan("1200"), "pan_duration_ms": 1200.0},
    {"plan": _plan("99"), "pan_duration_ms": 99},
    {"plan": _plan("5001"), "pan_duration_ms": 5001},
    {"plan": _plan("10000"), "pan_duration_ms": 10000},
    {"plan": _plan("450"), "pan_duration_ms": None},
    {"plan": _plan("01200"), "pan_duration_ms": 1200},
    {"plan": _plan(" 1200"), "pan_duration_ms": 1200},
    {"plan": _plan(1200), "pan_duration_ms": 1200},
])
def test_changed_duration_metadata_withholds_intent(tmp_path, invoke, add, change):  # noqa: F811
    add(details=_details() | change)
    dest = tmp_path / "changed"
    assert invoke("export", "--output", dest, *_mapping())["cues"] == 0
    event = _load(dest)["events"][0]
    assert event["intent"] is None and event["cue"] == {"withheld": "no_numeric_plan"}
    assert not (dest / export.CUES).exists()


@pytest.mark.parametrize("details", [
    None, "{not json", '{"pan_duration_ms": 1200, "pan_duration_ms": 1300}', "[]",
])
def test_malformed_or_swipe_declarations_withhold_intent(tmp_path, invoke, add, details):  # noqa: F811
    if details is None:
        add(action="swipe", details={**_details(), "plan": ["swipe", "200", "600", "200", "400"],
                                      "direction": "up", "pan_duration_ms": 450})
    else:
        add(details=details)
    dest = tmp_path / "malformed"
    assert invoke("export", "--output", dest, *_mapping())["cues"] == 0
    assert _load(dest)["events"][0]["intent"] is None


def test_capabilities_unchanged_for_existing_fields(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    report = capabilities()
    assert report["actions"]["scroll"] == "content_direction_pan"
    assert "automatic_retry" in report["unsupported"]
