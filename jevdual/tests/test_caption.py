"""The extra geometry read cannot grant a click or weaken target checks."""
import os

import pytest
from jevdual import caption
from jevdual.effectors.base import BrowserReply
from jevdual.filmed import Filmed, FilmedRefusal
from jevdual.menu import Candidate

from tests.fixtures.typed_input import make_bridge, owned_take
from tests.test_filmed_page_pointer import at, under
from tests.test_typed_input_browser import page as real_page  # noqa: F401

RECT = (10., 10., 200., 120.)
BUTTON = Candidate(1, "Open", "button", ("click",))


class Operations:
    def __init__(self, choices, cover=0):
        self.choices = iter(choices)
        self.cover = cover
        self.reads = []

    async def inspect_caption(self, **kwargs):
        return BrowserReply("ok", "", False, {"choice": next(self.choices)}, dispatched=False)

    async def locate(self, *, point=None, **kwargs):
        self.reads.append(point)
        block = at(RECT)
        if point:
            block["point"] = under(point, hit="other" if len(self.reads) == self.cover else "target")
        return BrowserReply("ok", "", False, {"locate": block}, dispatched=False)


@pytest.mark.parametrize("fault", ["clear", "covered_before", "covered_after", "layout", "untrusted"])
async def test_real_approach_checks_point_again_and_keeps_actual_planner_bounds(fault, monkeypatch):
    choices = [4, 0] if fault == "untrusted" else [0, int(fault == "layout")]
    ops = Operations(choices, {"covered_before": 2, "covered_after": 3}.get(fault))
    bridge = make_bridge(ops)
    bridge.filmed = Filmed((0, 0, 800, 600), (0, 0, 800, 600), profile="natural")
    bridge.scene = lambda *args, **kw: None
    sent = []

    def move(self, end, kind, label, target):
        sent.append((end, target))
        self.gestures.append({"posted": 1})
        self.last_pointer = end

    monkeypatch.setattr(Filmed, "_move", move)
    monkeypatch.setattr(Filmed, "_where", lambda film: film.last_pointer)
    result, moved, point = await bridge._filmed_approach("click", 1, BUTTON, "snap:1", bridge.last.menu.url)
    dest = caption.points(RECT)[0]
    if fault == "clear":
        assert result is None and point == dest and moved
        assert ops.reads == [None, dest, dest, dest]
    else:
        assert result.dispatched is False and point is None
        assert moved == (fault in {"covered_after", "layout"})
    assert sent == ([(dest, RECT)] if moved else [])


@pytest.mark.parametrize("fault", ["private", "unprofiled", "small", "type", "field", "custom_cursor"])
async def test_unsupported_controls_skip_the_extra_read(fault):
    bridge = make_bridge(Operations([]), profile="legacy" if fault == "unprofiled" else "natural")
    if fault == "private":
        bridge.target_pin["private_grant"] = "private"
    if fault == "custom_cursor":
        bridge.filmed.cursor_footprint = (0, 0, 20, 20)
    assert await caption.aim(bridge, "type" if fault == "type" else "click",
                             bridge.last.menu.candidates[0] if fault == "field" else BUTTON,
                             "snap:1", bridge.last.menu.url,
                             (1, 1, 20, 10) if fault == "small" else RECT) is None


async def test_untrusted_placement_must_be_inside_a_real_profiled_target():
    film = Filmed((0, 0, 800, 600), (0, 0, 800, 600), profile="natural")
    with pytest.raises(FilmedRefusal):
        await film.approach(RECT, "Open", at=(499, 410))


@pytest.mark.browser
@pytest.mark.skipif(os.getenv("JEVDUAL_BROWSER_TESTS") != "1", reason="isolated Chromium only")
@pytest.mark.parametrize("case", ["nested", "covered", "moved", "opaque", "hostile", "simple"])
async def test_measured_caption_over_the_holder_returns_only_choice(real_page, case):  # noqa: F811
    page = real_page
    await page.setup('<input id="field">', "")
    caption_text = {"opaque": "<svg></svg>", "nested": "<span>Open <b>orders</b></span>"}.get(case, "Open")
    await page.evaluate(f"""
        document.body.innerHTML = '<button style="position:fixed;left:10px;top:10px;'
            + 'width:200px;height:120px;padding:0;cursor:pointer">{caption_text}</button>';
        window.pressed = 0;
        document.addEventListener('click', () => ++window.pressed);
    """)
    if case == "moved":
        await page.evaluate("document.querySelector('button').style.left = '35px'")
    if case == "covered":
        for x, y in caption.points(RECT):
            await page.evaluate(f"""document.body.insertAdjacentHTML('beforeend',
                '<div style="position:fixed;left:{x-2}px;top:{y-2}px;width:5px;height:5px"></div>')""")
    if case == "hostile":
        await page.evaluate("document.elementFromPoint = () => null; document.createRange = () => null")
    bridge = page.bridge
    async with owned_take():
        result = await bridge.operations.inspect_caption(target_id=bridge.target_id, tab_id=bridge.tab_id,
                                                        ref="snap:1", pin=bridge.target_pin, url="about:blank",
                                                        rect=list(RECT))
    assert result.dispatched is False and await page.evaluate("window.pressed") == 0
    if case == "moved":
        assert result.refused
    else:
        assert not result.refused
        assert result.payload == {"choice": None if case in ("covered", "opaque") else 0}


@pytest.mark.parametrize("last,expected", [("#orders", 0), ("#other", -2), ("", -2)])
async def test_caption_keeps_fragment_and_checks_it_after_measurement(last, expected):
    class Connection:
        fragments = iter(("#orders", last))

        async def send(self, method, params=None, **kwargs):
            if method == "Page.getFrameTree":
                return {"frameTree": {"frame": {"url": "about:blank", "id": "f", "loaderId": "l",
                                                "urlFragment": next(self.fragments)}}}
            return {
                "SystemInfo.getProcessInfo": {"processInfo": [{"id": 123, "type": "browser"}]},
                "Target.attachToTarget": {"sessionId": "s"},
                "Page.createIsolatedWorld": {"executionContextId": 2},
                "Runtime.callFunctionOn": {"result": {"value": 0}},
            }[method]

    assert await caption._read(Connection(), {"pid": 123, "target": "tab"}, "about:blank#orders", RECT) == expected



@pytest.mark.parametrize("value,reason", [
    (-3, "caption_focus"), (-4, "caption_scale"), (-5, "caption_bounds"), (-6, "caption_process"),
    (-7, "caption_script"), (-8, "caption_probe"), (None, "caption_probe"), (True, "caption_probe"),
])
async def test_isolated_reader_exposes_only_classified_failures(monkeypatch, value, reason):
    from types import SimpleNamespace

    from jevdual import browser_target

    async def idle(*args, **kwargs):
        pass

    async def opened(*args, **kwargs):
        return SimpleNamespace(close=idle)

    async def measure(*args):
        return value

    monkeypatch.setattr(browser_target, "resolve", idle)
    monkeypatch.setattr(caption, "CdpConnection", SimpleNamespace(open=opened))
    monkeypatch.setattr(caption, "_browser_url", lambda port: "fixture")
    monkeypatch.setattr(caption, "_read", measure)
    reply = await caption.inspect_caption(Operations([]), target_id="b", tab_id="tab", ref="snap:1",
                                           pin={"pid": 1, "port": 1234}, url="about:blank", rect=list(RECT))
    assert reply.refused and reply.refusal.code == reason and reply.dispatched is False and not reply.payload
