"""Offline checks for incomplete observations during Linux filmed admission."""

from dataclasses import replace
from unittest.mock import Mock

import pytest
from jevdual import linux_ax, linux_filmed, linux_guards, linux_pointer, linux_x11
from jevdual.filmed import Filmed

from tests.test_linux_scene_integration import _browser_nodes, _FakeAtspiBrowserBus

PID, XID = 500, 0x200001
WINDOW = (100, 80, 1200, 900)
CONTENT = (100, 168, 1200, 812)
DISPLAY = linux_pointer.LogicalDisplay(0, "screen", 0, 0, 1920, 1080, 1, 1920, 1080)
URL = "https://session.test/page?query=first#one"


@pytest.fixture
def x11(monkeypatch):
    """Exercise the default reader with all host services replaced at their boundaries."""
    monkeypatch.setenv("DISPLAY", ":99")
    monkeypatch.setattr(linux_pointer, "hyprland_socket_path", lambda: None)
    monkeypatch.setattr(linux_ax, "_process_start", lambda pid: "start")
    monkeypatch.setattr(linux_guards, "x11_display_socket_status", lambda: {"reachable": True})
    monkeypatch.setattr(
        linux_ax, "_x11_window", lambda *args: linux_ax.WindowGeometry(linux_ax.Frame(*WINDOW))
    )
    monkeypatch.setattr(linux_x11, "query_scene_state", lambda *args: {"viewable": True, "is_active": True})
    displays = Mock(return_value=[DISPLAY])
    monkeypatch.setattr(linux_pointer, "x11_display_geometry", displays)
    return displays


@pytest.fixture
def browser(x11):
    return _FakeAtspiBrowserBus(pid=PID, nodes=_browser_nodes(doc_url=URL))


def _scene(bus, *, delivered=False):
    return linux_filmed.linux_filmed_scene_change(
        PID,
        XID,
        Filmed(WINDOW, CONTENT),
        mode="browser",
        url=URL,
        delivered=delivered,
        bus_factory=lambda: bus,
    )


@pytest.mark.parametrize(("parent", "role"), [("/app", "frame"), ("/win", "web area")])
@pytest.mark.parametrize("fault", ["failed", "nonfinite", "empty"])
def test_bad_extent_cannot_make_a_sibling_appear_unique(browser, monkeypatch, parent, role, fault):
    browser.nodes[parent]["children"].append("/other")
    browser.nodes["/other"] = {"role": role, "frame": (0, 0, 0, 0)}
    read = linux_ax._frame

    def extent(bus, ref):
        if ref[1] == "/other":
            if fault == "failed":
                raise linux_ax.AXError("accessibility_timeout", "extent timed out")
            if fault == "nonfinite":
                return linux_ax.Frame(float("nan"), 0, 100, 200)
        return read(bus, ref)

    monkeypatch.setattr(linux_ax, "_frame", extent)
    with pytest.raises(linux_filmed.LinuxFilmedRefusal) as refused:
        linux_filmed.resolve_linux_filmed_geometry(
            PID,
            XID,
            mode="browser",
            bus_factory=lambda: browser,
            stability_poll_s=0,
        )
    assert refused.value.code == "linux_web_area_unavailable"
    for delivered in (False, True):
        # Both traversal orders must consider every possible match.
        browser.nodes[parent]["children"].reverse()
        reason = _scene(browser, delivered=delivered)
        assert reason and reason.startswith("linux_web_area_unavailable:")


@pytest.mark.parametrize("hidden_state", [0, 1 << 25, 1 << 30])
def test_hidden_web_sibling_needs_no_extent(browser, hidden_state):
    browser.nodes["/app"]["children"].append("/other_window")
    browser.nodes["/other_window"] = {"role": "frame", "frame": (0, 0, 300, 200)}
    browser.nodes["/win"]["children"].append("/hidden")
    browser.nodes["/hidden"] = {"role": "document web", "state": hidden_state}
    assert _scene(browser) is None


@pytest.mark.parametrize("parent", ["/app", "/win"])
@pytest.mark.parametrize("bad_ref", [(":1.9", "invalid-path"), (":1.8", "/other")])
def test_foreign_or_invalid_sibling_fails_before_extent_probe(browser, monkeypatch, parent, bad_ref):
    children = browser.children

    def with_invalid_sibling(ref):
        return children(ref) + ([bad_ref] if ref[1] == parent else [])

    monkeypatch.setattr(browser, "children", with_invalid_sibling)
    reason = _scene(browser)
    assert reason and reason.startswith("linux_web_area_unavailable:") and "lost_identity" in reason


@pytest.mark.parametrize("value", [None, "  ", URL.replace("#one", "#two")])
def test_doc_url_is_optional_and_fragment_insensitive(browser, value):
    browser.nodes = _browser_nodes(doc_url=value)
    assert _scene(browser) is None


@pytest.mark.parametrize(
    "observed", ["https://observed.test/other?query=second#two", URL.replace("first", "second")]
)
def test_doc_url_disagreement_does_not_disclose_either_page(browser, observed):
    browser.nodes["/web"]["doc_url"] = observed
    reason = _scene(browser)
    assert reason and reason.startswith("linux_url_mismatch:")
    assert all(part not in reason for part in ("session.test", "observed.test", "first", "second"))
    assert _scene(browser, delivered=True) is None


@pytest.mark.parametrize(
    ("fault", "dbus_name", "optional"),
    [
        ("unsupported", None, True),
        ("accessibility_reply_unavailable", "UnknownMethod", True),
        ("accessibility_reply_unavailable", "UnknownInterface", True),
        ("accessibility_reply_unavailable", "UnknownProperty", True),
        ("accessibility_reply_unavailable", "NotSupported", True),
        ("accessibility_reply_unavailable", "NoReply", False),
        ("accessibility_timeout", None, False),
        ("lost_identity", None, False),
    ],
)
def test_doc_url_distinguishes_unsupported_from_a_failed_probe(
    browser, monkeypatch, fault, dbus_name, optional
):
    call = browser.call

    def fail_document_call(ref, interface, method, *args):
        if method == "GetAttributeValue":
            if dbus_name:
                cause = Exception(URL)
                cause.name = f"org.freedesktop.DBus.Error.{dbus_name}"
                raise linux_ax.AXError(fault, URL) from cause
            raise linux_ax.AXError(fault, URL)
        return call(ref, interface, method, *args)

    monkeypatch.setattr(browser, "call", fail_document_call)
    reason = _scene(browser)
    if optional:
        assert reason is None
    else:
        assert reason and reason.startswith("linux_url_unavailable:") and "session.test" not in reason


@pytest.mark.parametrize("reply", [(123,), (URL, "extra")])
def test_malformed_doc_url_reply_is_not_a_page_match(reply):
    bus = Mock()
    bus.call.return_value = reply
    with pytest.raises(linux_filmed.LinuxFilmedRefusal) as refused:
        linux_filmed._read_web_area_doc_url(bus, (":1.9", "/web"))
    assert refused.value.code == "linux_url_unavailable"
    assert URL not in str(refused.value)


@pytest.mark.parametrize(
    "result",
    [
        linux_pointer.LinuxPointerUnavailable("unavailable"),
        OSError("failed"),
        [],
        None,
        [None],
        [replace(DISPLAY, logical_width=float("inf"))],
        [replace(DISPLAY, backing_scale=0)],
    ],
)
def test_default_x11_reader_requires_display_geometry_at_setup_and_recheck(x11, result):
    if isinstance(result, Exception):
        x11.side_effect = result
    else:
        x11.return_value = result
    with pytest.raises(linux_filmed.LinuxFilmedRefusal) as refused:
        linux_filmed.resolve_linux_filmed_geometry(PID, XID, stability_poll_s=0)
    assert refused.value.code == "linux_geometry_unavailable"
    reason = linux_filmed.linux_filmed_scene_change(PID, XID, Filmed(WINDOW, WINDOW))
    assert reason and reason.startswith("linux_geometry_unavailable:")


def test_default_x11_reader_refuses_missing_scene_state(x11, monkeypatch):
    monkeypatch.setattr(linux_x11, "query_scene_state", lambda *args: None)
    with pytest.raises(linux_filmed.LinuxFilmedRefusal) as refused:
        linux_filmed.resolve_linux_filmed_geometry(PID, XID, stability_poll_s=0)
    assert refused.value.code == "linux_geometry_unavailable"


def test_display_geometry_is_read_afresh_on_the_second_setup_sample(x11):
    x11.side_effect = [[DISPLAY], []]
    with pytest.raises(linux_filmed.LinuxFilmedRefusal) as refused:
        linux_filmed.resolve_linux_filmed_geometry(PID, XID, stability_poll_s=0)
    assert refused.value.code == "linux_geometry_unavailable"


def test_injected_window_reader_can_run_without_a_scene_or_display(x11, monkeypatch):
    monkeypatch.delenv("DISPLAY")
    monkeypatch.setattr(linux_x11, "query_scene_state", Mock(side_effect=AssertionError))
    geometry = linux_filmed.resolve_linux_filmed_geometry(
        PID,
        XID,
        x11_window_fn=linux_ax._x11_window,
        stability_poll_s=0,
    )
    assert geometry.window == WINDOW and geometry.display_layout == ()
    x11.assert_not_called()
