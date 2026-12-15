"""Offline checks of the X11 browser study's bounded evidence and decision rule."""

import copy

import pytest

from scripts.linux import portable_browser as probe


@pytest.mark.parametrize("arm", probe.ARMS)
def test_all_evidence_required_and_controls_never_promoted(arm):
    full = dict.fromkeys(probe.CHECKS[arm], True)
    assert probe.assessed(arm, full) == {
        "qualified": arm in ("cua-filmed", "cdp-filmed"),
        "arm_passed": True,
    }
    for key in full:
        missing = dict(full)
        del missing[key]
        assert not probe.assessed(arm, missing)["arm_passed"]
        assert not probe.assessed(arm, {**full, key: False})["arm_passed"]
    assert not probe.assessed(arm, {**full, "runtime": False})["qualified"]


def test_clipping_and_uncertain_scale_refuse():
    node = {"visible": True, "x": 12, "y": 30, "width": 60, "height": 40}
    screen = {"active": True, "viewport": [640, 480, 1], "targets": {"Open": node}}
    assert probe.rect(screen) == (12, 30, 60, 40)
    for change in [{"x": -1}, {"y": 460}, {"height": 0}, {"visible": False}, {"x": float("nan")}]:
        with pytest.raises(probe.Blocked):
            probe.rect({**screen, "targets": {"Open": node | change}})
    with pytest.raises(probe.Blocked):
        probe.rect({**screen, "viewport": [640, 480, 2]})


def test_trace_requires_actual_pointer_endpoint_and_complete_xtest_post_chain():
    frame = (10, 10, 60, 40)
    line = {
        "schema": "pointer_gesture/1",
        "kind": "approach",
        "clock": "CLOCK_MONOTONIC",
        "outcome": "arrived",
        "completeness": "complete",
        "geometry_complete": True,
        "backing_scale": 1,
        "posted_basis": "XTestFakeMotionEvent",
        "posted": 2,
        "posted_samples": [
            {"t_ns": 1, "post_returned_ns": 2, "x": 28, "y": 18, "event": "move"},
            {"t_ns": 3, "post_returned_ns": 4, "x": 40, "y": 30, "event": "move"},
        ],
        "target_rect": list(frame),
        "requested_target": [40, 30],
        "final_location": [40, 30],
        "planned_samples": [{}, {}],
    }
    report = probe.trace_summary(line, frame, (40, 30))
    assert report["posted"] == 2 and report["post_span_ns"] == 3
    for change in [
        {"completeness": "partial"},
        {"posted": 1},
        {"requested_target": [42, 30]},
        {"final_location": [40, 32]},
        {"post_errors": [{}]},
        {"outcome": "cancelled"},
        {"posted_basis": "synthetic"},
        {"geometry_complete": False},
    ]:
        with pytest.raises(probe.Blocked):
            probe.trace_summary(line | change, frame, (40, 30))
    with pytest.raises(probe.Blocked):
        probe.trace_summary(line, frame, (40, 32))
    changed = copy.deepcopy(line)
    changed["posted_samples"][0]["event"] = "down"
    with pytest.raises(probe.Blocked):
        probe.trace_summary(changed, frame, (40, 30))


def test_browser_allows_explicit_zero_extents_only():
    window = "Absolute upper-left X: 0\nAbsolute upper-left Y: 5\nWidth: 1000\nHeight: 800"
    extents = "_NET_FRAME_EXTENTS(CARDINAL) = 0, 0, 0, 0"
    assert probe.x11_frames(window, extents, require_title_bar=False) == ((0, 5, 1000, 800),) * 2
    with pytest.raises(probe.Blocked):
        probe.x11_frames(window, "", require_title_bar=False)
    with pytest.raises(probe.Blocked):
        probe.x11_frames(window, extents)


def test_arbitrary_browser_diagnostic_does_not_export_a_url_or_page_text():
    assert probe.failure_code(RuntimeError("http://127.0.0.1:987/private")) == "RuntimeError"
    assert (
        probe.failure_code(RuntimeError("bind refused: browser_unavailable: private text"))
        == "browser_unavailable"
    )


def test_disconnected_linuxkit_allows_dormant_tunnels_but_no_active_or_unknown_links(tmp_path):
    def add(name, flags):
        folder = tmp_path / name
        folder.mkdir(exist_ok=True)
        (folder / "flags").write_text(flags)

    assert not probe.loopback_only(tmp_path)
    add("lo", "0x9")
    add("gre0", "0x80")
    (tmp_path / "bonding_masters").touch()
    assert probe.loopback_only(tmp_path)
    add("gre0", "0x81")
    assert not probe.loopback_only(tmp_path)
    add("gre0", "0x80")
    add("eth0", "0x0")
    assert not probe.loopback_only(tmp_path)


def test_ax_failure_chain_omits_object_and_page_text():
    try:
        try:
            raise probe.linux_ax.AXError("lost_identity", "private path")
        except probe.linux_ax.AXError as exc:
            raise probe.linux_filmed.LinuxFilmedRefusal("linux_web_area_unavailable", "private URL") from exc
    except probe.linux_filmed.LinuxFilmedRefusal as error:
        result = probe.ax_chain(error)
    assert [row["error"] for row in result] == ["linux_web_area_unavailable", "lost_identity"]
    assert "private" not in str(result)


def test_pre_action_screen_projection_never_exports_order_or_result_text():
    initial = {
        "viewport": [1200, 900, 1],
        "data": {"rows": ["private"], "filter": "private"},
        "result": "private",
    }
    screen = probe.screen_delta(
        {"before": initial, "after": initial | {"viewport": [1200, 802, 1]}, "events": []}
    )
    assert screen["changed"] == ["viewport"] and screen["events"] == 0
    assert not screen["filter_changed"] and not screen["rows_changed"]
    assert "private" not in str(screen)
