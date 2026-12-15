"""Simulate Linux native and browser delivery. Never open a display, browser or driver."""

from __future__ import annotations

import json
import os
from types import SimpleNamespace as NS
from urllib.parse import quote

import pytest
from jevdual import (
    browser_driver,
    coordination,
    drag,
    filmed,
    linux_delivery,
    linux_filmed,
    linux_guards,
    native,
)
from jevdual import browser_session_holder as holder
from jevdual import filmed_scroll as scroll
from jevdual.ax import AXError, Frame
from jevdual.menu import Candidate, Menu
from jevdual.posture import ExecutionPolicy, LinuxActivity
from jevdual.session import SessionState

WINDOW = (0, 0, 800, 600)
LAYOUT = (1, "display", 0, 0, 800, 600, 1.0, 0)
PID, WID = 31, 73
URL = "http://127.0.0.1:1234/demo"
PIN = {"pid": PID, "incarnation": 12.5, "port": 9333, "target": "A" * 32, "profile": "scratch"}


def scene(browser=False):
    return {
        "basis": "x11_isolated",
        "process_start": "start-31",
        "window_address": None,
        "app_class": "Scratch",
        "workspace_id": None,
        "monitor_id": None,
        "display_layout": [list(LAYOUT)],
        "x11_desktop": 1,
        "web_basis": "atspi_document_web" if browser else None,
    }


def menu(number=0, *, shifted=False):
    candidates = (
        Candidate(1, "Open", "button", ("click",)),
        Candidate(2, "Name", "textbox", ("type", "append", "enter")),
    )
    return native.NativeMenu(
        Menu("", "", "", candidates, {}),
        {1: f"Open-{number}", 2: f"Name-{number}"},
        f"s{number}",
        PID,
        WID,
        "Scratch",
        True,
        False,
        False,
        frames={1: (101 if shifted else 100, 100, 81, 31), 2: (200, 200, 80, 30)},
        ax_roles={1: "push button", 2: "text"},
        values={2: "old"},
    )


@pytest.fixture
def world(monkeypatch):
    for mod in (native, filmed, scroll, holder):
        monkeypatch.setattr(mod, "sys", NS(platform="linux"))
    w = NS(
        pointer=(0, 0),
        calls=[],
        position_checks=[],
        seen=[],
        hit=WID,
        active=True,
        shift=False,
        proc="start-31",
        after_send=lambda: None,
        after_move=lambda: None,
        before_write=lambda: None,
        value="old",
        revoked=False,
        observed=0,
    )
    resources = ["desktop", coordination.app_resource("Scratch")]
    grant = {"owner": "session", "desktop": "test", "state": "active", "resources": list(resources)}
    w.grant = grant

    def checkpoint():
        if w.revoked:
            raise coordination.CoordinationError("revoked")

    w.claim = NS(
        resources=resources,
        reservation="r",
        desktop="test",
        owner="session",
        check=checkpoint,
        registry=NS(reservation_record=lambda t: grant),
    )
    monkeypatch.setattr(drag, "default_poster", lambda: NS(location=lambda: w.pointer))

    def reading(pid, window, **kw):
        assert (pid, window) == (PID, WID)
        return linux_filmed._WindowReading(
            WINDOW,
            WINDOW,
            None,
            "x11_isolated",
            w.proc,
            (),
            display_layout=(LAYOUT,),
            x11_desktop=1,
            x11_is_active=w.active,
        )

    def owner(at):
        w.position_checks.append(at)
        return {"pid": PID, "window_id": w.hit}

    monkeypatch.setattr(linux_filmed, "_read_window_once", reading)
    monkeypatch.setattr(linux_guards, "x11_window_at", owner)
    monkeypatch.setattr(linux_filmed, "_read_web_area_atspi", lambda *a, **kw: WINDOW)
    real = linux_filmed.linux_filmed_scene_change

    def check(pid, wid, film, **kw):
        w.seen.append((kw["mode"], kw.get("delivered", False), film.linux_scene))
        return real(pid, wid, film, **kw)

    monkeypatch.setattr(linux_filmed, "linux_filmed_scene_change", check)

    class Fields:
        def resolve(self, *a):
            return object()

        def value(self, el):
            return w.value

        def can_set_value(self, el):
            w.before_write()
            return True

        def set_value_ack(self, el, text):
            w.calls.append(("type", text))
            w.value = text
            w.after_send()

        def insert_at_end(self, el, text, *, expect):
            assert expect == w.value
            w.calls.append(("append", text))
            w.value += text
            w.after_send()
            return expect, w.value

    fields = Fields()
    fields.AXError, fields.Frame = AXError, Frame
    bridge = native.NativeBridge(
        object(), PID, WID, ax=fields, policy=ExecutionPolicy("exclusive_desktop", activity=LinuxActivity())
    )
    bridge.filmed = film = filmed.Filmed(WINDOW, WINDOW, linux_scene=scene())
    bridge.last = menu()
    w.bridge, w.film = bridge, film

    async def observe():
        w.observed += 1
        bridge.last = menu(w.observed, shifted=w.shift)
        return bridge.last

    async def click(token):
        w.calls.append(("click", token))
        w.after_send()
        return native.NativeEffect(
            "click", 1, "Open", "confirmed", delivered_count=1, delivery_basis="sdk_ack"
        )

    async def approach(frame, label):
        x, y, width, height = frame
        film.last_pointer = (x + width / 2, y + height / 2)
        w.pointer = tuple(round(x) for x in film.last_pointer)
        film.gestures.append({"posted": 1})
        w.after_move()

    monkeypatch.setattr(bridge, "observe", observe)
    monkeypatch.setattr(bridge, "_click_token", click)
    monkeypatch.setattr(film, "approach", approach)
    return w


async def act(w, op="click", *, secret=False):
    with coordination.activated(w.claim):
        return await w.bridge.act(w.bridge.last, op, 1 if op == "click" else 2, "new", secret=secret)


@pytest.mark.parametrize(("op", "argument"), [("click", "Open-2"), ("type", "new"), ("append", "\nnew")])
async def test_native_once_with_real_scene_and_hit_guard(world, op, argument):
    result = await act(world, op)
    assert result.dispatched and result.effect == "confirmed", result
    assert world.calls == [(op, argument)] and world.observed == 2
    assert world.position_checks == (
        [(140.5, 115.5), (140, 116), (140, 116)] if op == "click" else [(240, 215)] * 3
    )
    assert [r[:2] for r in world.seen] == [("native", False), ("native", False), ("native", True)]
    assert world.bridge.last is None
    if op == "append":
        assert result.field_readback["decision_snapshot_id"] == "s0"


@pytest.mark.parametrize(
    "mutation",
    [
        lambda w: setattr(w, "hit", WID + 1),
        lambda w: setattr(w, "active", False),
        lambda w: setattr(w, "proc", "replaced"),
        lambda w: setattr(w, "shift", True),
        lambda w: setattr(w, "revoked", True),
        lambda w: w.grant.update(state="revoked"),
        lambda w: w.grant.update(resources=["desktop", "app/foreign"]),
        lambda w: setattr(w.film, "linux_scene", None),
        lambda w: w.film.linux_scene.update(display_layout=[]),
        lambda w: w.film.linux_scene.update(x11_desktop=3),
    ],
)
@pytest.mark.parametrize("at_arrival", [False, True])
async def test_pre_dispatch_change_blocks_native_send(world, mutation, at_arrival):
    if at_arrival:
        world.after_move = lambda: mutation(world)
    else:
        mutation(world)
    result = await act(world)
    assert not result.dispatched and result.effect == "refused" and result.delivered_count == 0, result
    assert world.calls == []
    assert bool(world.film.gestures) == at_arrival
    if at_arrival:
        assert "pointer_moved" in result.evidence and world.film.take_ended


@pytest.mark.parametrize(
    "mutation",
    [
        lambda w: setattr(w, "hit", WID + 1),
        lambda w: setattr(w, "proc", "replaced"),
        lambda w: setattr(w, "revoked", True),
        lambda w: setattr(w, "pointer", (200, 400)),
    ],
)
@pytest.mark.parametrize("op", ["click", "type", "append"])
async def test_loss_after_send_preserves_ack_and_ends_take(world, mutation, op):
    world.after_send = lambda: mutation(world)
    result = await act(world, op)
    assert result.dispatched and result.effect == "unverifiable", result
    assert len(world.calls) == 1 and result.delivered_count == 1 and result.field_readback is None
    assert world.film.take_ended and result.error_code


async def test_type_rechecks_owner_after_resolving_exact_writable_field(world):
    world.before_write = lambda: setattr(world, "hit", WID + 1)
    result = await act(world, "type")
    assert result.error_code == "scene_changed" and not result.dispatched and not world.calls


@pytest.mark.parametrize("typed", [True, False])
async def test_click_transport_only_trusts_a_typed_zero_send_refusal(world, monkeypatch, typed):
    async def fail(token):
        error = RuntimeError("driver diagnostics")
        if typed:
            error.error_code = "background_unavailable"
        raise error

    monkeypatch.setattr(world.bridge, "_click_token", fail)
    result = await act(world)
    assert result.dispatched == (not typed) and result.effect == ("refused" if typed else "unverifiable")
    assert "driver diagnostics" not in result.summary and world.film.take_ended


async def test_filmed_secret_or_unqualified_text_never_moves_or_writes(world):
    result = await act(world, "type", secret=True)
    assert result.error_code == "secret_withheld"
    world.film.profile = "natural"
    assert (await act(world, "type")).error_code == "typing_unsupported"
    assert not world.film.gestures and not world.calls


async def test_unsupported_actions_do_not_reach_macos_or_sdk(world):
    b = world.bridge
    with coordination.activated(world.claim):
        results = [
            await b.key(b.last, "tab"),
            await b.hotkey(b.last, ["ctrl", "s"]),
            await b.menu(b.last, ["File", "Save"]),
            await b.drag(b.last, 1, 2),
            await b.act(b.last, "enter", 2),
            await b.act(b.last, "click", 1, click_delivery="foreground"),
        ]
    assert all(not r.dispatched and r.error_code == "linux_filmed_unsupported" for r in results)
    assert not world.calls and not world.film.gestures


async def test_mac_and_unfilmed_contracts_unchanged(world, monkeypatch):
    monkeypatch.setattr(native, "sys", NS(platform="darwin"))
    result = await world.bridge.act(world.bridge.last, "click", 1)
    assert result.effect == "confirmed" and not world.seen
    monkeypatch.setattr(native, "sys", NS(platform="linux"))
    world.bridge.filmed = None
    world.bridge.last = menu()
    result = await world.bridge.act(world.bridge.last, "click", 1)
    assert result.effect == "confirmed" and not world.seen and world.calls == [("click", "Open-0")] * 2


def test_scene_requires_geometry_and_original_process():
    assert linux_delivery.valid_scene(scene())
    assert linux_delivery.valid_scene(scene(True), browser=True)
    assert not linux_delivery.valid_scene(scene(True))
    hypr = scene() | {"basis": "hyprland_ipc", "window_address": "0xffa", "monitor_id": 0, "workspace_id": 1}
    assert linux_delivery.valid_scene(hypr)
    for key in ("basis", "window_address", "monitor_id", "workspace_id", "process_start", "display_layout"):
        assert not linux_delivery.valid_scene({k: v for k, v in hypr.items() if k != key})


@pytest.fixture
async def wheel(world, monkeypatch, tmp_path):
    """Real coordination database + holder request handling. Stub only CDP, IPC and screen readings."""
    import functools

    db = coordination.Coordinator(tmp_path / "test.sqlite")
    monkeypatch.setattr(coordination, "Coordinator", lambda: db)
    owner = str(tmp_path)
    app = coordination.app_resource("Google Chrome", window=f"{PID}/{WID}")
    resources = ["desktop", app]
    async with db.claim(owner, resources) as claim:
        token = db.reserve(claim, resources)
    world.token, world.db = token, db
    world.film.profile = "efficient"
    world.film.linux_scene = scene(True)
    binding = {"boot": "boot", "pid": 4321, "start": "start", "runtime": str(tmp_path)}
    identity = {
        **binding,
        "chrome_pid": PID,
        "chrome_incarnation": repr(PIN["incarnation"]),
        "port": PIN["port"],
        "window_id": WID,
        "nonce": "test",
    }
    state = SessionState(
        dir=owner,
        app="Google Chrome (footwork)",
        pid=PID,
        window_id=WID,
        task="scroll",
        mode="browser",
        posture="exclusive_desktop",
        coordination_token=token,
        last_url=URL,
        browser_target=PIN,
        browser_holder=binding,
        filmed=world.film.to_record(),
    )
    state.save()
    world.state = state
    remote = holder.RemoteBrowserOperations(tmp_path)
    local = holder.Holder(
        driver=None, operations=NS(), identity=identity, idle_s=10, clients=lambda: [{"pid": os.getpid()}]
    )
    world.bridge = browser_driver.BrowserBridge(
        None,
        PID,
        WID,
        operations=remote,
        policy=ExecutionPolicy("exclusive_desktop", activity=LinuxActivity()),
    )
    world.bridge.filmed = world.film
    world.bridge.scene = functools.partial(filmed.browser_scene_change, PID, WID)
    world.bridge.target_pin = PIN
    world.requests = []
    world.tamper = lambda request: None
    world.pos = 0

    async def wire(runtime, method, args, *, claim):
        request = json.loads(json.dumps({"nonce": "test", "method": method, "args": args, "claim": claim}))
        world.tamper(request)
        world.requests.append(request)
        with coordination.activated(None):
            return await local.handle(request)

    async def resolve(pid, *, url, expected):
        assert pid == PID and url == URL and expected == PIN
        return expected, url

    async def close():
        pass

    async def connect(url, *, timeout):
        return NS(close=close)

    async def bind(conn, pin, url, point, horizontal, viewport):
        assert not horizontal and viewport and point == [400, 300]

        async def send(method, params):
            assert method == "Input.dispatchMouseEvent" and params["type"] == "mouseWheel"
            world.calls.append(params["deltaY"])
            world.pos += params["deltaY"]
            world.after_send()

        async def measure(*, first=False):
            return {"geometry": [800, 600, 0, 0, 800, 600], "pos": world.pos, "limit": 300, "viewport": True}

        return send, measure

    monkeypatch.setattr(holder, "call", wire)
    monkeypatch.setattr(scroll.browser_target, "resolve", resolve)
    monkeypatch.setattr(scroll, "_endpoint", lambda port: "fake")
    monkeypatch.setattr(scroll, "CdpConnection", NS(open=connect))
    monkeypatch.setattr(scroll, "_bind", bind)

    async def run():
        scope = "session/" + quote(owner, safe="")
        async with db.claim(owner, [scope]), db.claim(owner, resources, reservation=token) as active:
            with coordination.activated(active):
                return await scroll.filmed_scroll(world.bridge, URL, 1, None, "body", ("down", 7))

    world.run = run
    return world


async def test_persistent_scene_across_both_wheel_requests_and_all_deltas(wheel):
    result = await wheel.run()
    assert result.effect == "confirmed" and result.dispatched, result
    assert sum(wheel.calls) == 7 and len(wheel.requests) == 2
    assert all(req["args"]["linux_scene"] == scene(True) for req in wheel.requests)
    assert all(mode == "browser" and saved == scene(True) for mode, _, saved in wheel.seen)
    assert sum(delivered for _, delivered, _ in wheel.seen) == len(wheel.calls) + 1
    assert result.wheel_timeline["outcome"] == "complete"


@pytest.mark.parametrize(
    "tamper",
    [
        lambda a: a.pop("linux_scene"),
        lambda a: a.update(linux_scene=None),
        lambda a: a["linux_scene"].update(process_start="foreign"),
        lambda a: a["linux_scene"].update(web_basis=None),
        lambda a: a["linux_scene"].update(x11_desktop=2),
        lambda a: a["linux_scene"].update(display_layout=[]),
        lambda a: a.update(window=[0, 0, 802, 600]),
        lambda a: a.update(profile="natural"),
    ],
)
async def test_holder_rejects_substituted_scene_and_incomplete_pin(wheel, tamper):
    wheel.tamper = lambda r: tamper(r["args"])
    result = await wheel.run()
    assert result.effect == "refused" and not result.dispatched, result
    assert not wheel.calls and not wheel.film.gestures


@pytest.mark.parametrize("drift", ["scene", "reservation", "substitution"])
async def test_wheel_drift_preserves_single_acknowledged_delta(wheel, drift):
    def break_after_delivery():
        if drift == "reservation":
            wheel.db.revoke(wheel.token)
        elif drift == "substitution":
            wheel.state.filmed["linux_scene"]["x11_desktop"] = 2
            wheel.state.save()
        else:
            wheel.hit = WID + 1

    wheel.after_send = break_after_delivery
    result = await wheel.run()
    assert result.dispatched is True and result.effect == "unverifiable" and result.retryable is False, result
    assert len(wheel.calls) == len(result.wheel_timeline["events"]) == 1
    assert wheel.film.take_ended and result.wheel_timeline["outcome"] == "partial"


async def test_macos_keeps_old_wheel_request_shape_and_rejects_extra_linux_grant(wheel, monkeypatch):
    for mod in (scroll, holder):
        monkeypatch.setattr(mod, "sys", NS(platform="darwin"))
    wheel.film.linux_scene = None
    wheel.bridge.scene = lambda *args, **kw: None
    monkeypatch.setattr(scroll, "browser_scene_change", lambda *args, **kw: None)
    result = await wheel.run()
    assert result.effect == "confirmed" and sum(wheel.calls) == 7, result
    assert all(set(req["args"]) == holder.OPERATIONS["filmed_wheel"] for req in wheel.requests)
    wheel.tamper = lambda r: r["args"].update(linux_scene=scene(True))
    result = await wheel.run()
    assert (
        result.effect == "refused" and result.error_code == "holder_request_invalid" and sum(wheel.calls) == 7
    )


@pytest.fixture(params=["native", "browser"])
def point(world, request, tmp_path, monkeypatch, capsys):
    """Exercise the real point command through disk-backed sessions, without a display."""
    import contextlib
    import dataclasses
    import sys

    from jevdual import linux_ax, session

    w = world
    browser = request.param == "browser"
    app = "Google Chrome (footwork)" if browser else "Scratch"
    owner = str(tmp_path.resolve())
    resources = ["desktop", coordination.app_resource(app, window=f"{PID}/{WID}" if browser else "")]
    w.claim.owner, w.claim.resources = owner, resources
    w.grant.update(owner=owner, resources=["desktop", coordination.app_resource(app)])
    w.film.linux_scene = scene(browser)
    w.browser = browser
    w.state = SessionState(
        dir=owner,
        app=app,
        mode=request.param,
        pid=PID,
        window_id=WID,
        task="point",
        posture="exclusive_desktop",
        coordination_token="r",
        last_url=URL if browser else "",
        browser_target=dict(PIN) if browser else {},
        filmed=w.film.to_record(),
    )
    w.binds, w.shutdowns, w.moves, w.locates = 0, 0, [], []
    w.url, w.node, w.visible, w.duplicate = URL, 44, True, False
    w.field_role, w.visible_name = "push button", "Open"
    w.clipped, w.offscreen, w.complete = False, False, True
    w.failure = None
    w.switched = False
    if browser:
        w.bridge = browser_driver.BrowserBridge(None, PID, WID, operations=NS(), policy=w.bridge.policy)
        w.bridge.target_pin = PIN

    async def shutdown():
        w.shutdowns += 1

    async def bind(state, *, read_only=False):
        assert read_only
        w.binds += 1
        return NS(shutdown=shutdown), w.bridge

    async def observe(*, read_only):
        assert read_only
        w.observed += 1
        if w.failure:
            raise w.failure
        if browser:
            refs = [
                {"ref": f"p1:{idx}", "role": "button", "name": "Open", "backend_node_id": w.node}
                for idx in range(1, 3 if w.duplicate else 2)
            ]
            nm = browser_driver.menu_from_semantic(
                {
                    "page": {"url": w.url},
                    "snapshot": {"id": f"s{w.observed}"},
                    "refs": refs,
                }
            )
        else:
            nm = menu(w.observed, shifted=w.shift)
            nm.ax_roles[1] = w.field_role
            nm = dataclasses.replace(nm, window_id=WID + int(w.switched))
            if w.clipped:
                nm.frames[1] = (-10, 100, 81, 31)
            if w.duplicate:
                nm = dataclasses.replace(nm, ambiguous_targets=frozenset({1}))
        nm = dataclasses.replace(nm, elements_complete=w.complete)
        if w.offscreen:
            nm = dataclasses.replace(
                nm,
                menu=dataclasses.replace(
                    nm.menu,
                    candidates=tuple(dataclasses.replace(c, offscreen=True) for c in nm.menu.candidates),
                ),
            )
        w.bridge.last = nm
        return nm

    async def locate(ref, where):
        w.locates.append((ref, where))
        frame = (-10 if w.clipped else 100 + int(w.shift), 100, 81, 31)
        return frame if w.visible else None, "", None

    async def validate(url):
        if w.switched or url != w.url:
            raise RuntimeError("raw page pin diagnostics")

    def resolve(pid, wid, role, frame):
        assert (pid, wid) == (PID, WID)
        return NS(ref=("bus", str(w.node)), frame=frame, process_start="start-31")

    def bound(element):
        return contextlib.nullcontext(NS(prop=lambda ref, interface, property: w.visible_name))

    def flags(bus, ref):
        return linux_filmed._STATE_VISIBLE | (linux_filmed._STATE_SHOWING if w.visible else 0)

    async def approach(film, frame, label):
        w.moves.append((frame, label))
        x, y, width, height = frame
        film.last_pointer = (x + width / 2, y + height / 2)
        start, w.pointer = w.pointer, tuple(round(x) for x in film.last_pointer)
        record = {
            "kind": "approach",
            "label": label,
            "from": start,
            "to": film.last_pointer,
            "samples": 4,
            "posted": 4,
            "outcome": "arrived",
            "motion_telemetry": {"ok": True},
        }
        film.gestures.append(record)
        w.after_move()
        return record

    monkeypatch.setattr(linux_ax, "resolve", resolve)
    monkeypatch.setattr(linux_ax, "_bound", bound)
    monkeypatch.setattr(linux_ax, "_state", flags)
    monkeypatch.setattr(w.bridge, "observe", observe)
    monkeypatch.setattr(w.bridge, "_validate_pin", validate, raising=False)
    monkeypatch.setattr(w.bridge, "_locate", locate, raising=False)
    monkeypatch.setattr(filmed.Filmed, "approach", approach)
    monkeypatch.setattr(session, "bind", bind)
    monkeypatch.setattr(session, "sys", NS(platform="linux", stderr=sys.stderr))

    async def run(label="Open"):
        w.state.save()
        with coordination.activated(w.claim):
            rc = await session.cmd_point(NS(session=owner, label=label, format="json"))
        output = capsys.readouterr()
        w.log = json.loads((tmp_path / "session.jsonl").read_text().strip().splitlines()[-1])
        w.state = SessionState.load(tmp_path)
        assert w.binds == w.shutdowns and not w.calls
        assert "raw page pin diagnostics" not in output.err + output.out
        return rc, json.loads(output.out)

    w.run = run
    return w


async def test_linux_point_arrives_on_one_visible_control(point):
    rc, receipt = await point.run()
    assert rc == 0 and receipt["outcome"] == "arrived", receipt
    assert receipt["kind"] == point.log["kind"] == "point" and receipt["label"] == "Open"
    assert receipt["motion_telemetry"] == {"ok": True}
    assert point.moves == [((100, 100, 81, 31), "Open")] and point.observed == 2
    assert point.position_checks == [(140.5, 115.5), (140, 116)]
    assert point.locates == ([("p1:1", None), ("p1:1", (140, 116))] if point.browser else [])
    assert point.state.filmed["take_ended"] is None


@pytest.mark.parametrize("label", ["open", "Ope", " Open ", "", "missing"])
async def test_point_needs_an_exact_label(point, label):
    rc, receipt = await point.run(label)
    assert rc == 4 and not point.moves and receipt["outcome"] == "refused"


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("duplicate", True),
        ("visible", False),
        ("offscreen", True),
        ("complete", False),
        ("hit", WID + 1),
        ("active", False),
        ("clipped", True),
        ("switched", True),
        ("proc", "foreign"),
        ("revoked", True),
    ],
)
async def test_linux_point_stops_before_unverified_approach(point, key, value):
    setattr(point, key, value)
    rc, receipt = await point.run()
    assert rc == 4 and not point.moves and receipt["pointer_moved"] is False, receipt
    if key == "duplicate":
        assert receipt["code"] == "target_ambiguous"


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("node", 46),
        ("visible", False),
        ("shift", True),
        ("hit", WID + 1),
        ("proc", "foreign"),
        ("revoked", True),
        ("pointer", (600, 400)),
        ("switched", True),
        ("failure", AXError("lost_identity", "raw page pin diagnostics")),
    ],
)
async def test_linux_point_post_move_failure_never_reapproaches(point, key, value):
    point.after_move = lambda: setattr(point, key, value)
    rc, receipt = await point.run()
    assert rc == 5 and receipt["outcome"] == "unverifiable", receipt
    assert receipt["pointer_moved"] is True and len(point.moves) == 1
    assert point.state.filmed["take_ended"] and point.state.filmed["gestures"][-1]["posted"] == 4
    assert (await point.run())[1]["code"] == "take_ended" and len(point.moves) == 1


@pytest.mark.parametrize(
    "mutation",
    [
        lambda w: setattr(w.state, "secret_names", ["NAME"]),
        lambda w: setattr(w.state, "coordination_token", "foreign"),
        lambda w: setattr(w.state, "posture", "background_only"),
        lambda w: w.state.browser_target.update(private_grant="private"),
        lambda w: w.grant.update(resources=["desktop"]),
        lambda w: w.state.filmed.pop("linux_scene"),
        lambda w: setattr(w.state, "status", "done"),
    ],
)
async def test_linux_point_requires_original_nonprivate_grant_before_binding(point, mutation):
    mutation(point)
    rc, receipt = await point.run()
    assert rc == 4 and receipt["outcome"] == "refused" and not point.binds and not point.moves


async def test_linux_point_requires_native_name_or_same_browser_url(point):
    point.visible_name = "Other"
    point.url += "/changed"
    rc, receipt = await point.run()
    assert rc == 4 and not point.moves and receipt["code"] in {"target_changed", "browser_pin_changed"}
