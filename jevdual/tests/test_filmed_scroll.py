"""Profiled wheel delivery. Chrome tests use a disposable headless profile and no native input."""

from __future__ import annotations

import asyncio
import json
import os
from urllib.parse import urlsplit

import pytest
from jevdual import browser_driver, browser_target, coordination
from jevdual import browser_session_holder as bsh
from jevdual import filmed_scroll as wheel
from jevdual.effectors.cdp import launch
from jevdual.effectors.cdp.transport import CdpConnection

URL = "about:blank"
PANEL = (160, 120)
PAGE = """<!doctype html><style>
  body {margin:0;height:3000px}
  .panel {position:absolute;top:30px;left:30px;width:280px;height:300px;overflow:auto;}
  #peer {left:340px}
  .inner {height:1800px; background:#eef}
  input {position:absolute;left:20px;top:15px;width:90px;height:30px}
  button {position:absolute;left:90px;top:70px;width:80px;height:40px}
  </style>
  <section id="box" class="panel"><div class="inner">
    <input type="number" value="10"><button>Expand</button></div></section>
  <section id="peer" class="panel"><div class="inner"></div></section>
  <script>
    window.wheels = [];
    addEventListener('wheel', e => wheels.push([e.deltaX,e.deltaY]), {passive:true});
  </script>"""


def request(pin, size, *, point=PANEL, viewport=False, direction="down", amount=180, profile="natural"):
    return {"pin": pin, "url": URL, "point": list(point), "window": [0, 0, *size], "content": [0, 0, *size],
            "viewport": viewport, "direction": direction, "amount": amount, "profile": profile, "expected": None}


@pytest.fixture
async def headless(tmp_path, monkeypatch):
    if os.environ.get("JEVDUAL_BROWSER_TESTS") != "1":
        pytest.skip("set JEVDUAL_BROWSER_TESTS=1 to run disposable headless Chrome")
    try:
        executable = browser_driver.chrome_executable()
    except RuntimeError as exc:
        pytest.skip(str(exc))
    chrome = launch.launch(executable, tmp_path / "profile")
    try:
        port = urlsplit(chrome.browser_url).port
        monkeypatch.setattr(browser_driver, "PORT", port)
        monkeypatch.setattr(browser_driver, "PROFILE_DIR", chrome.profile_dir)
        # The disposable launcher uses port=0 instead of the CLI's fixed flag.
        # Keep actual PID, creation time, page pin and endpoint process checks.
        monkeypatch.setattr(browser_driver, "chrome_pid", lambda: chrome.pid if chrome.alive() else None)
        monkeypatch.setattr(wheel, "_check_scene", lambda *_: None)
        conn = await CdpConnection.open(chrome.browser_url)
        try:
            pin, _ = await browser_target.resolve(chrome.pid, url=URL)
            session = (await conn.send("Target.attachToTarget", {"targetId": pin["target"], "flatten": True}))["sessionId"]
            frame = (await conn.send("Page.getFrameTree", session_id=session))["frameTree"]["frame"]
            await conn.send("Page.setDocumentContent", {"frameId": frame["id"], "html": PAGE}, session_id=session)

            async def evaluate(expression):
                reply = await conn.send("Runtime.evaluate", {"expression": expression, "returnByValue": True},
                                        session_id=session)
                assert "exceptionDetails" not in reply, reply
                return reply["result"].get("value")

            # about:blank starts unfocused in headless Chrome. Supply only this
            # test host signal, leaving the actual CDP wheel and DOM intact.
            await conn.send("Emulation.setFocusEmulationEnabled", {"enabled": True}, session_id=session)
            size = await evaluate("[innerWidth,innerHeight]")
            identity = {"chrome_pid": chrome.pid, "chrome_incarnation": repr(pin["incarnation"]), "port": port,
                        "window_id": 1, "nonce": "test"}
            yield pin, size, identity, evaluate
        finally:
            await conn.close()
    finally:
        launch.stop(chrome)


async def prepare(identity, args):
    probe = await wheel.wheel_request(identity, args, lambda: True)
    assert not probe.refused, probe.refusal.code
    return {**args, "expected": probe.payload["binding"]}


@pytest.mark.browser
async def test_chromium_nested_wheel_and_page_scroll(headless):
    pin, size, identity, evaluate = headless
    args = await prepare(identity, request(pin, size))
    result = await wheel.wheel_request(identity, args, lambda: True)
    assert result.effect == "confirmed" and result.dispatched is True, result
    record = result.payload["wheel_timeline"]
    json.dumps(record, allow_nan=False)
    assert record["outcome"] == "complete" and record["capture_verified"] is False
    assert not record["viewport"] and record["clock"] == wheel.CLOCK
    assert await evaluate("[box.scrollTop,peer.scrollTop,scrollY]") == [180, 0, 0]
    assert await evaluate("wheels") == [[0, e["delta_px"]] for e in record["events"]]
    stamps = [e[k] for e in record["events"] for k in ("t_ns", "ack_ns", "measured_ns")]
    assert stamps == sorted(stamps)
    args = await prepare(identity, request(pin, size, point=(size[0] - 60, size[1] - 50),
                                           viewport=True, profile="efficient"))
    result = await wheel.wheel_request(identity, args, lambda: True)
    assert result.effect == "confirmed", result
    assert await evaluate("[box.scrollTop,peer.scrollTop,scrollY]") == [180, 0, 180]


@pytest.mark.browser
async def test_chromium_bad_point_stale_panel_and_blocked_wheel(headless):
    pin, size, identity, evaluate = headless
    for point, viewport in [((80, 60), False), (PANEL, True)]:
        result = await wheel.wheel_request(identity, request(pin, size, point=point, viewport=viewport), lambda: True)
        assert result.dispatched is False and result.refusal.code == "wheel_recipient_unsafe", result
    args = await prepare(identity, request(pin, size))
    await evaluate("box.replaceWith(box.cloneNode(true))")
    result = await wheel.wheel_request(identity, args, lambda: True)
    assert result.dispatched is False and result.refusal.code == "wheel_recipient_changed", result
    assert await evaluate("[wheels.length,box.querySelector('input').value,scrollY]") == [0, "10", 0]
    await evaluate("box.addEventListener('wheel', e => e.preventDefault(), {passive:false})")
    args = await prepare(identity, request(pin, size))
    result = await wheel.wheel_request(identity, args, lambda: True)
    assert result.dispatched is True and result.refusal.code == "wheel_motion_unobserved", result
    assert result.payload["wheel_timeline"]["outcome"] == "partial"
    assert await evaluate("[wheels.length,box.scrollTop,scrollY]") == [1, 0, 0]


@pytest.mark.browser
async def test_chromium_stops_on_moving_panel_and_revocation(headless):
    pin, size, identity, evaluate = headless
    args = await prepare(identity, request(pin, size))
    result = await wheel.wheel_request(identity, args, lambda: False)
    assert result.dispatched is False and result.refusal.code == "ownership_revoked", result
    await evaluate("box.addEventListener('scroll', () => box.style.top='38px', {once:true})")
    result = await wheel.wheel_request(identity, args, lambda: True)
    assert result.refusal.code == "wheel_recipient_changed" and result.dispatched is True, result
    assert await evaluate("[wheels.length,peer.scrollTop,scrollY]") == [1, 0, 0]


@pytest.mark.browser
async def test_chromium_stops_at_panel_edge_and_supports_both_axes(headless):
    pin, size, identity, evaluate = headless
    await evaluate("box.scrollTop=48")
    args = await prepare(identity, request(pin, size, direction="up", amount=96))
    result = await wheel.wheel_request(identity, args, lambda: True)
    record = result.payload["wheel_timeline"]
    assert record["outcome"] == "boundary" and record["moved_px"] == -48
    assert await evaluate("[box.scrollTop,peer.scrollTop,scrollY]") == [0, 0, 0]
    result = await wheel.wheel_request(identity, args, lambda: True)
    assert result.dispatched is False and result.refusal.code == "wheel_boundary"
    await evaluate("box.firstElementChild.style.width='1600px'; wheels.length=0")
    for direction, expected in [("right", 100), ("left", 0)]:
        args = await prepare(identity, request(pin, size, direction=direction, amount=100, profile="efficient"))
        result = await wheel.wheel_request(identity, args, lambda: True)
        assert result.effect == "confirmed", result
        assert await evaluate("[box.scrollLeft,peer.scrollLeft,scrollX]") == [expected, 0, 0]
    assert await evaluate("wheels.every(([x,y]) => x && !y)")


@pytest.mark.browser
async def test_chromium_pinned_process_page_and_competing_client(headless):
    pin, size, identity, evaluate = headless
    args = await prepare(identity, request(pin, size))
    for bad_pin in [dict(pin, pid=pin["pid"] + 1), dict(pin, target="absent"), dict(pin, profile="wrong")]:
        result = await wheel.wheel_request(identity, dict(args, pin=bad_pin), lambda: True)
        assert result.dispatched is False
        assert result.refusal.code in {"wheel_request_invalid", "target_changed"}
    assert await evaluate("wheels.length") == 0
    checks = iter([None, "browser_second_client"])
    result = await wheel.wheel_request(identity, args, lambda: True, client_check=lambda: next(checks))
    assert result.dispatched is True and result.refusal.code == "browser_second_client"
    assert result.payload["wheel_timeline"]["outcome"] == "partial"
    assert await evaluate("wheels.length") == 1


@pytest.mark.parametrize("profile", list(wheel._PROFILES))
@pytest.mark.parametrize("amount", [1, 7, 150, 600, wheel.MAX_PX])
def test_positive_bounded_wheel_profile(profile, amount):
    steps = wheel._steps(profile, amount)
    assert all(0 < step <= 360 for step in steps)
    assert sum(steps) == amount and len(steps) <= 8


def bound_bridge(monkeypatch, pin, size, transport):
    from jevdual.filmed import Filmed
    from jevdual.posture import ExecutionPolicy

    bridge = browser_driver.BrowserBridge(None, pin["pid"], 1, operations=transport,
                                          policy=ExecutionPolicy("exclusive_desktop", activity=object()))
    bridge.target_pin = pin
    bridge.scene = lambda *a, **kw: None
    bridge.filmed = film = Filmed(window=(0, 0, *size), content=(0, 0, *size))
    film.profile = "natural"

    async def approach(frame, label):
        x, y, width, height = frame
        film.last_pointer = (x + width / 2, y + height / 2)
        film.gestures.append({"posted": 1, "label": label})

    async def pointer():
        return film.last_pointer

    async def held(at):
        assert film.last_pointer == at

    async def locate(ref, point=None):
        assert ref == "p1:1"
        assert point in (None, PANEL)
        return (120, 100, 80, 40), "", None

    monkeypatch.setattr(film, "approach", approach)
    monkeypatch.setattr(film, "pointer", pointer)
    monkeypatch.setattr(film, "held", held)
    monkeypatch.setattr(bridge, "_locate", locate)
    bridge.last = browser_driver.menu_from_semantic({
        "snapshot": {"id": "p1"}, "page": {"url": URL},
        "refs": [{"ref": "p1:1", "name": "Expand", "role": "button", "actions": ["click"]}],
    })
    return bridge


@pytest.mark.browser
async def test_chromium_holder_and_bridge_round_trip(headless, monkeypatch, tmp_path):
    pin, size, identity, evaluate = headless
    runtime = tmp_path / "holder"
    task = asyncio.create_task(bsh.serve(
        runtime, driver=bsh.HeldDriver(), operations=bsh.PrepareOnce(None), binding=identity,
        chrome_alive=lambda: True, idle_s=45, install_signals=False, clients=lambda: [{"pid": os.getpid()}],
    ))
    try:
        for _ in range(100):
            if bsh.holder_live(runtime):
                break
            await asyncio.sleep(.02)
        assert bsh.holder_live(runtime)
        bridge = bound_bridge(monkeypatch, pin, size, bsh.RemoteBrowserOperations(runtime))
        db = coordination.Coordinator()
        async with db.claim("test", ["desktop"]) as claim:
            token = db.reserve(claim, ["desktop"])
        async with db.claim("test", ["desktop"], reservation=token) as claim:
            with coordination.activated(claim):
                ready = await wheel.preflight_scroll(bridge, bridge.last, target=1, text="down 130")
                assert ready.effect == "ready" and ready.dispatched is False
                assert not bridge.filmed.gestures and await evaluate("wheels.length") == 0
                result = await bridge.scroll(bridge.last, "down", id=1, amount=130)
        assert result.dispatched is True and result.effect == "confirmed", result
        assert result.wheel_timeline["moved_px"] == 130 and bridge.last is None
        status = (await bsh.call(runtime, "status"))["status"]
        assert status["served"]["filmed_wheel"] == 3
        assert await evaluate("[box.scrollTop,peer.scrollTop,scrollY]") == [130, 0, 0]
    finally:
        await bsh.stop_async(runtime)
        assert await asyncio.wait_for(task, 5) == "stopped"


@pytest.mark.browser
async def test_chromium_wheel_reply_lost_after_dispatch(headless, monkeypatch):
    pin, size, identity, evaluate = headless
    args = await prepare(identity, request(pin, size))
    original = CdpConnection.send

    async def lose_reply(self, method, *a, **kw):
        result = await original(self, method, *a, **kw)
        if method == "Input.dispatchMouseEvent":
            raise TimeoutError
        return result

    monkeypatch.setattr(CdpConnection, "send", lose_reply)
    result = await wheel.wheel_request(identity, args, lambda: True)
    assert result.dispatched is None and result.refusal.delivery == "unknown"
    record = result.payload["wheel_timeline"]
    assert record["outcome"] == "unknown" and len(record["events"]) == 1
    assert "ack_ns" not in record["events"][0]
    for _ in range(50):
        if await evaluate("wheels.length"):
            break
        await asyncio.sleep(.01)
    assert await evaluate("wheels.length") == 1


async def test_holder_refuses_missing_reservation_and_second_client():
    holder = bsh.Holder(driver=None, operations=bsh.PrepareOnce(None), identity={"nonce": "test"},
                        idle_s=45, clients=lambda: [{"pid": os.getpid()}])
    message = {"nonce": "test", "method": "filmed_wheel", "args": request({}, (100, 80))}
    reply = bsh.reply_from_wire((await holder.handle(message))["reply"])
    assert reply.dispatched is False and reply.refusal.code == "wheel_unavailable"
    holder.clients = lambda: [{"pid": os.getpid() + 1, "command": "foreign"}]
    reply = bsh.reply_from_wire((await holder.handle(message))["reply"])
    assert reply.dispatched is False and reply.refusal.code == "browser_second_client"


async def test_unchanged_legacy_refusal_and_missing_pin(monkeypatch, tmp_path):
    bridge = bound_bridge(monkeypatch, {"pid": 42}, (100, 80), bsh.RemoteBrowserOperations(tmp_path))
    bridge.target_pin = {}
    bridge.filmed.profile = "legacy"
    result = await bridge.scroll(bridge.last)
    assert result.dispatched is False and result.error_code == "filmed_scroll_unsupported"
    bridge.filmed.profile = "natural"
    result = await bridge.scroll(bridge.last)
    assert result.dispatched is False and result.error_code == "wheel_unavailable"
    assert not bridge.filmed.gestures


async def test_stale_page_or_ended_take_withholds_approach(monkeypatch, tmp_path):
    bridge = bound_bridge(monkeypatch, {"pid": 42}, (320, 210), bsh.RemoteBrowserOperations(tmp_path))

    async def stale(url):
        raise coordination.CoordinationError("page gone")

    monkeypatch.setattr(bridge, "_validate_pin", stale)
    result = await bridge.scroll(bridge.last, id=1)
    assert result.dispatched is False and result.error_code == "target_changed"
    bridge.filmed.end_take("pointer_moved_idle")
    result = await bridge.scroll(bridge.last, id=1)
    assert result.dispatched is False and result.error_code == "take_ended"
    assert not bridge.filmed.gestures


async def test_inner_panel_under_outer_target_refuses_before_approach(monkeypatch, tmp_path):
    remote = bsh.RemoteBrowserOperations(tmp_path)
    bridge = bound_bridge(monkeypatch, {"pid": 42}, (320, 210), remote)

    async def stable(url):
        pass

    async def probe(**kw):
        assert kw["expected"] is None
        return bsh.BrowserReply("ok", "", False, {"binding": {"geometry": [320, 210, 135, 110, 50, 20]}})

    monkeypatch.setattr(bridge, "_validate_pin", stable)
    monkeypatch.setattr(remote, "filmed_wheel", probe)
    result = await bridge.scroll(bridge.last, id=1)
    assert result.dispatched is False and result.error_code == "wheel_recipient_unsafe"
    assert not bridge.filmed.gestures


@pytest.mark.parametrize("drift", [True, False])
async def test_anchor_drift_or_holder_response_lost(monkeypatch, tmp_path, drift):
    remote = bsh.RemoteBrowserOperations(tmp_path)
    bridge = bound_bridge(monkeypatch, {"pid": 42}, (320, 210), remote)

    async def stable(url):
        pass

    async def locate(ref, point=None):
        return (121 if point and drift else 120, 100, 80, 40), "", None

    async def request_wheel(**kw):
        if kw["expected"] is None:
            return bsh.BrowserReply("ok", "", False, {"binding": {"geometry": [320, 210, 0, 0, 320, 210]}})
        assert not drift
        return bsh.unknown_reply("filmed_wheel", "lost")

    monkeypatch.setattr(bridge, "_validate_pin", stable)
    monkeypatch.setattr(bridge, "_locate", locate)
    monkeypatch.setattr(remote, "filmed_wheel", request_wheel)
    result = await bridge.scroll(bridge.last, "down", id=1)
    if drift:
        assert result.dispatched is False and result.error_code == "target_moved"
        assert "pointer_moved" in result.evidence
    else:
        assert result.effect == "unverifiable" and result.delivery == "unknown"
        assert result.dispatched is None and result.retryable is False
        assert result.wheel_timeline["events"] is None


@pytest.mark.parametrize("profile", ["efficient", "natural", "presenter", "precise", "reduced-motion", "legacy"])
@pytest.mark.parametrize("targeted", [True, False])
async def test_scroll_anchor_passes_real_screen_bounds_without_moving_the_hit(monkeypatch, tmp_path, profile, targeted):
    remote = bsh.RemoteBrowserOperations(tmp_path)
    bridge = bound_bridge(monkeypatch, {"pid": 42}, (320, 240), remote)
    film = bridge.filmed
    film.window = film.content = (-205.25, 60.5, 320, 240)
    film.profile = profile
    original = film.approach
    approaches, probes = [], []

    async def capture(frame, label):
        approaches.append(frame)
        await original(frame, label)

    async def stable(url):
        pass

    async def wheel(**kw):
        probes.append(kw["point"])
        assert kw["viewport"] is (not targeted)
        if kw["expected"] is None:
            return bsh.BrowserReply("ok", "", False, {"binding": {"geometry": [320, 240, 0, 0, 320, 240]}})
        return bsh.unknown_reply("filmed_wheel", "lost")

    monkeypatch.setattr(film, "approach", capture)
    monkeypatch.setattr(bridge, "_validate_pin", stable)
    monkeypatch.setattr(remote, "filmed_wheel", wheel)
    result = await bridge.scroll(bridge.last, "down", id=1 if targeted else None)
    if profile == "legacy":
        assert result.error_code == "filmed_scroll_unsupported" and result.dispatched is False
        assert not probes and not approaches
        return
    assert result.dispatched is None and result.retryable is False
    assert [tuple(point) for point in probes] == [PANEL, PANEL]
    assert film.last_pointer == (-45.25, 180.5)
    assert approaches == [(-85.25, 160.5, 80, 40) if targeted else (-45.75, 180, 1, 1)]
