"""Shot preflight exercises real admissions with synthetic applications and no desktop input."""

import json
import os
from types import SimpleNamespace

import pytest
from jevdual import browser_driver, browser_target, cli, coordination, grants, native, session
from jevdual import preflight as pf
from jevdual.filmed import Filmed
from jevdual.menu import Candidate, Menu
from jevdual.posture import ExecutionPolicy, LinuxActivity

from tests import test_filmed_page_pointer as page

PRIVATE = "NEVER_ECHO_private_marker"


def _shot(tmp_path, *steps, **options):
    path = tmp_path / "shot.json"
    path.write_text(json.dumps({"schema": "shot/1", "steps": steps, **options}))
    return path


def _state(tmp_path, **fields):
    folder = tmp_path / "session"
    folder.mkdir(exist_ok=True)
    defaults = {"dir": str(folder), "app": "Calculator", "pid": 77, "window_id": 40335, "task": PRIVATE}
    state = session.SessionState(**(defaults | fields))
    state.save()
    return state


def _files(folder):
    return {path.relative_to(folder): path.read_bytes() for path in folder.rglob("*") if path.is_file()}


def _run(capsys, state, path, *, code=4, structured=True):
    before = _files(state.path)
    args = ["preflight", "--session", str(state.path), "--plan", str(path)]
    result = cli.main(["--json", *args] if structured else args)
    out, err = capsys.readouterr()
    assert PRIVATE not in out + err and str(state.path) not in out + err
    assert result == code, (out, err)
    envelope = json.loads(out)
    report = envelope["data"] if structured else envelope
    assert not report["authorized"] and not report["dispatched"] and _files(state.path) == before
    if code:
        assert report["first_blocker"]["remediation"]
    return report


def _native(monkeypatch, tmp_path, **kwargs):
    state = _state(tmp_path, **kwargs)
    candidates = (
        Candidate(1, "Open", "button", ("click",)),
        Candidate(2, "Delete", "button", ("click",)),
        Candidate(3, "Area", "textbox", ("type", "append"), value="", input_type="textarea"),
        Candidate(4, "Shared", "button", ("click",)),
        Candidate(5, "Shared", "button", ("click",)),
        Candidate(6, PRIVATE, "password", ("type",)),
        Candidate(7, "Search", "textbox", ("type",), placeholder="Search"),
        Candidate(8, "Flag", "checkbox", ("click",), checked=False),
        Candidate(9, "Invisible", "button", ("click",)),
    )
    nm = native.NativeMenu(
        Menu("app://Calculator", PRIVATE, PRIVATE, candidates, {}),
        {c.id: f"t{c.id}" for c in candidates},
        "live-1",
        state.pid,
        state.window_id,
        "Calculator",
        True,
        False,
        False,
        frames={1: (20, 30, 40, 30)},
        ambiguous_targets=frozenset({9}),
        text_scope_signature="scope",
    )
    calls = []
    driver = SimpleNamespace()

    async def shutdown():
        calls.append("closed")

    driver.shutdown = shutdown
    bridge = native.NativeBridge(driver, state.pid, state.window_id, policy=ExecutionPolicy(state.posture))
    if state.filmed:
        bridge.filmed = Filmed.from_record(state.filmed)

    async def observe(**kwargs):
        assert kwargs == {"screenshot_path": None, "read_only": True}
        calls.append("observed")
        bridge.last = nm
        return nm

    bridge.observe = observe

    async def bind(new_state, *, read_only):
        assert read_only and new_state.path == state.path
        return driver, bridge

    monkeypatch.setattr(session, "bind", bind)
    monkeypatch.setattr(bridge, "act", lambda *_a, **_k: pytest.fail("dispatch"))
    return state, bridge, nm, calls


@pytest.mark.parametrize(
    "raw",
    [
        b"[]",
        b"{",
        b'{"steps":[]}',
        b'{"steps":[{"op":"look","op":"click"}]}',
        b'{"steps":[{"op":"click","action":"click","target":"Open"}]}',
        b'{"steps":[{"op":"click","target":true}]}',
        b'{"steps":[{"op":"type","target":"Name","text":"NEVER_ECHO_private_marker"}]}',
        b'{"steps":[{"op":"read","target":1}]}',
        b'{"steps":[{"op":"scroll","direction":"left 80"}]}',
        b'{"steps":[{"op":"click","target":"{TOKEN}"}]}',
        b'{"steps":[{"op":"click","target":"x","script":"NEVER_ECHO_private_marker"}]}',
        b'{"steps":[{"op":"navigate","url":"https://NEVER_ECHO_private_marker"}]}',
        b'{"steps":[{"op":"look"}],"film":1}',
        json.dumps({"steps": [{"op": "look"}] * 33}).encode(),
        json.dumps({"steps": [{"op": "click", "target": "z" * 257}]}).encode(),
        b" " * 32769,
    ],
)
def test_malformed_plan_rejected_before_bind(tmp_path, monkeypatch, capsys, raw):
    path = tmp_path / PRIVATE
    path.write_bytes(raw)
    monkeypatch.setattr(session, "bind", lambda *_a, **_k: pytest.fail("bound"))
    assert _run(capsys, _state(tmp_path), path, code=2)["first_blocker"]["code"] == "invalid_plan"


def test_special_files_refused_without_following_or_blocking(tmp_path, capsys):
    state = _state(tmp_path)
    link = tmp_path / "link"
    link.symlink_to(_shot(tmp_path, {"op": "look"}))
    _run(capsys, state, link, code=2)
    fifo = tmp_path / "pipe"
    os.mkfifo(fifo)
    _run(capsys, state, fifo, code=2)


def test_first_blocker_and_future_screen_never_reuse_a_current_target(tmp_path, monkeypatch, capsys):
    state, _, _, calls = _native(monkeypatch, tmp_path)
    path = _shot(
        tmp_path,
        {"op": "look"},
        {"action": "click", "target": "Open"},
        {"op": "type", "target": "Area"},
        film=False,
    )
    result = _run(capsys, state, path)
    before, now, later = result["steps"]
    assert before["level"] == "observed" and now["level"] == "verifiable"
    assert now["permission"] == "background_only" and now["interact"] == "available"
    assert result["first_blocker"]["step"] == 3 and result["first_blocker"]["code"] == "future_screen"
    assert all(later[axis] == "unknown" for axis in pf.AXES)
    assert calls == ["observed", "closed"]


@pytest.mark.parametrize(
    ("target", "expected"),
    [
        ("missing", "selector_not_found"),
        ("Shared", "target_ambiguous"),
        ("Invisible", "target_ambiguous"),
        ("Delete", "authorization_required"),
        ("Open", "filming_disabled"),
        (PRIVATE, "sensitive_target"),
    ],
)
def test_visible_blockers_have_safe_codes(tmp_path, monkeypatch, capsys, target, expected):
    state, *_ = _native(monkeypatch, tmp_path)
    path = _shot(tmp_path, {"op": "click", "target": target})
    result = _run(capsys, state, path, structured=False)
    assert result["first_blocker"]["code"] == expected


def test_exact_grant_is_inspected_without_spending_or_reauthorizing(tmp_path, monkeypatch, capsys):
    state, _, nm, _ = _native(monkeypatch, tmp_path)
    target = nm.menu.candidate(2)
    proposal = session._proposal(state, nm, "click", target, None, (), ())
    grants.record(state.path, grants.issue(proposal))
    monkeypatch.setattr(grants, "consume", lambda *_: pytest.fail("grant consumed"))
    result = _run(capsys, state, _shot(tmp_path, {"op": "click", "target": "Delete"}, film=False), code=0)
    assert result["ready"] and result["recheck_at_dispatch"]
    assert grants.load(state.path)[0].uses_left == 1


def test_numeric_native_snapshot_rechecked_against_live_control(tmp_path, monkeypatch, capsys):
    state, _, nm, _ = _native(monkeypatch, tmp_path)
    state.remember(nm)
    state.save()
    step = {"op": "click", "target": 1}
    path = _shot(tmp_path, step, film=False, snapshot_id=state.last_snapshot)
    assert _run(capsys, state, path, code=0)["ready"]
    state.last_candidates[0]["label"] = PRIVATE
    state.save()
    assert _run(capsys, state, path)["first_blocker"]["code"] == "stale_ref"
    path = _shot(tmp_path, step, film=False, snapshot_id="wrong")
    assert _run(capsys, state, path)["first_blocker"]["code"] == "stale_ref"


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        ({"mode": "unknown"}, "unsupported_route"),
        ({"mode": "browser", "browser_target": {"private_grant": PRIVATE}}, "private_preflight_unavailable"),
        ({"authority": "/nonexistent/authority"}, "authority_unassessed"),
        ({"pending": {"label": PRIVATE}}, "session_pending"),
        ({"status": "done"}, "session_unavailable"),
        ({"mode": "browser"}, "target_changed"),
    ],
)
def test_no_access_to_unqualified_or_private_bindings(tmp_path, monkeypatch, capsys, fields, expected):
    monkeypatch.setattr(session, "bind", lambda *_a, **_k: pytest.fail("bound"))
    state = _state(tmp_path, **fields)
    path = _shot(tmp_path, {"op": "click", "target": "Open"})
    report = _run(capsys, state, path)
    assert report["first_blocker"]["code"] == expected


def test_unavailable_scene_and_permission_details_are_not_logged(tmp_path, monkeypatch, capsys):
    state, bridge, _, _ = _native(monkeypatch, tmp_path)

    async def failed(**_):
        raise native.NativeBridgeError("accessibility_not_granted", PRIVATE)

    bridge.observe = failed
    report = _run(capsys, state, _shot(tmp_path, {"op": "click", "target": "Open"}))
    assert report["first_blocker"]["code"] == "permission_unavailable"

    async def private(**_):
        raise RuntimeError(PRIVATE)

    bridge.observe = private
    report = _run(capsys, state, _shot(tmp_path, {"op": "look"}))
    assert report["first_blocker"]["code"] == "inspection_unavailable"


def test_native_wayland_detected_without_xid_or_portal_fallback(tmp_path, monkeypatch, capsys):
    state = _state(tmp_path)
    monkeypatch.setattr(pf, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-1")
    monkeypatch.setattr(native, "_has_native_wayland_hyprland_window", lambda pid: pid == state.pid)
    monkeypatch.setattr(session, "bind", lambda *_a, **_k: pytest.fail("bound as X11"))
    result = _run(capsys, state, _shot(tmp_path, {"op": "click", "target": "Open"}))
    assert result["route"] == "wayland" and result["first_blocker"]["code"] == "window_native_wayland"


def _browser(tmp_path, monkeypatch, *, film=None, reserve=True, locates=None):
    import asyncio

    from jevdual import browser_session_holder, filmed
    from jevdual.effectors import browser_operations

    state = _state(
        tmp_path,
        mode="browser",
        app="Google Chrome",
        browser_holder={"pid": 567},
        browser_target={"target": "pinned", "port": 4422},
        posture="exclusive_desktop" if film else "background_only",
        filmed=film.to_record() if film else {},
    )

    async def reserve_synthetic():
        registry = coordination.Coordinator()
        assert registry.path.parent == tmp_path
        async with registry.claim(
            str(state.path.resolve()), ["desktop", coordination.app_resource(state.app)]
        ) as claim:
            state.coordination_token = registry.reserve(claim, claim.resources)
        state.save()

    if film and reserve:
        asyncio.run(reserve_synthetic())
    calls = []
    wire = page.Wire(calls, locates=locates)
    operations = browser_operations(wire, session="fake")

    async def resolve(pid, *, url=None, expected=None):
        assert expected == state.browser_target and pid == state.pid
        assert url in (None, page.URL)
        return expected, page.URL

    def held(check, *, read_only):
        assert read_only and check.browser_holder == state.browser_holder
        return operations

    monkeypatch.setattr(browser_target, "resolve", resolve)
    monkeypatch.setattr(session, "_held_operations", held)
    monkeypatch.setattr(browser_session_holder, "devtools_clients", lambda _: [{"pid": 567}])
    monkeypatch.setattr(filmed, "browser_scene_change", lambda *a, **kw: None)
    monkeypatch.setattr(pf, "_read_pointer", lambda: (480, 405))
    monkeypatch.setattr(Filmed, "approach", lambda *a, **kw: pytest.fail("posted pointer input"))
    return state, operations, calls


def test_owned_browser_can_preflight_a_filmed_control_without_approach(tmp_path, capsys, monkeypatch):
    pytest.importorskip("cua_driver")
    state, _, calls = _browser(tmp_path, monkeypatch, film=Filmed(page.WINDOW, page.CONTENT))
    plan = _shot(tmp_path, {"op": "click", "target": "Go"})
    report = _run(capsys, state, plan, code=0)
    row = report["steps"][0]
    assert row["level"] == "filmable" and row["permission"] == "exclusive_desktop"
    assert all(row[axis] == "available" for axis in pf.AXES)
    assert calls == [("locate", "snap-1:1")]


def test_browser_profiled_scroll_uses_actual_unsent_probe(tmp_path, capsys, monkeypatch):
    from jevdual.effectors.base import BrowserReply

    film = Filmed(page.WINDOW, page.CONTENT)
    film.configure_profile("natural")
    state, operations, calls = _browser(tmp_path, monkeypatch, film=film)

    async def probe(**request):
        assert request["expected"] is None and request["direction"] == "down"
        calls.append(("probe", request["point"]))
        return BrowserReply(
            "ok", "", False, {"binding": {"geometry": [300, 450, 0, 0, 300, 400]}}, dispatched=False
        )

    monkeypatch.setattr(operations, "filmed_wheel", probe, raising=False)
    path = _shot(tmp_path, {"op": "scroll", "target": "Go", "direction": "down"})
    report = _run(capsys, state, path, code=0)
    assert report["steps"][0]["film"] == "available"
    assert calls == [("locate", "snap-1:1"), ("probe", list(page.GO_CENTRE)), ("locate", "snap-1:1")]


@pytest.mark.parametrize(
    ("step", "defect", "code"),
    [
        ({"op": "click", "target": "Go"}, "clipped", "target_unlocated"),
        ({"op": "click", "target": "Go"}, "interruption", "pointer_moved_idle"),
        ({"op": "click", "target": "Go"}, "protected", "path_unavailable"),
        ({"op": "click", "target": "Go"}, "revoked", "reservation_unavailable"),
        ({"op": "click", "target": "Go"}, "ended", "take_ended"),
        ({"op": "click", "target": "Go"}, "competing", "browser_second_client"),
        ({"op": "click", "target": "Go"}, "covered", "scene_changed"),
        ({"op": "type", "target": "Name"}, "unfocused", "target_unfocused"),
        ({"op": "type", "target": "City"}, "occupied", "replace_unfilmed"),
        ({"op": "append", "target": "City"}, "occupied", "append_unavailable"),
        ({"op": "scroll", "target": "Go"}, "legacy", "filmed_scroll_unsupported"),
        ({"op": "drag", "target": "Go", "destination": "Name"}, "unsupported", "unsupported_route"),
    ],
)
def test_browser_guards_never_fall_back_to_ordinary_actions(
    tmp_path, capsys, monkeypatch, step, defect, code
):
    from jevdual import browser_session_holder, filmed

    film = Filmed(page.WINDOW, page.CONTENT)
    if defect == "ended":
        film.take_ended = PRIVATE
    if defect == "protected":
        film.keep_out = (490, 440, 50, 20)
    if defect == "interruption":
        film.last_pointer = (520, 500)
    state, _, calls = _browser(
        tmp_path,
        monkeypatch,
        film=film,
        reserve=defect != "revoked",
        locates=[page.at(clipped=defect == "clipped")],
    )
    if defect == "competing":
        monkeypatch.setattr(
            browser_session_holder, "devtools_clients", lambda _: [{"pid": 567}, {"pid": 888}]
        )
    if defect == "covered":
        monkeypatch.setattr(filmed, "browser_scene_change", lambda *a, **kw: PRIVATE)
    result = _run(capsys, state, _shot(tmp_path, step, film=False))
    assert result["first_blocker"]["code"] == code
    assert all(name == "locate" for name, *_ in calls)


def test_ordinary_browser_uses_foreground_policy_and_numeric_identity(tmp_path, capsys, monkeypatch):
    state, _, calls = _browser(tmp_path, monkeypatch)
    path = _shot(tmp_path, {"op": "type", "target": "City"}, film=False)
    report = _run(capsys, state, path)
    assert report["first_blocker"]["code"] == "requires_foreground"
    prior = browser_driver.menu_from_semantic(page.SNAPSHOT)
    state.remember(prior)
    state.save()
    plan = _shot(tmp_path, {"op": "click", "target": 1}, snapshot_id=state.last_snapshot, film=False)
    assert _run(capsys, state, plan, code=0)["ready"]
    state.last_browser_fingerprints["1"]["backend_node_id"] = 987
    state.save()
    assert _run(capsys, state, plan)["first_blocker"]["code"] == "stale_ref"
    assert calls == []


def test_platform_specific_foreground_permission(tmp_path, capsys, monkeypatch):
    state, _, _ = _browser(tmp_path, monkeypatch)
    state.posture = "foreground_permitted"
    state.save()
    monkeypatch.setattr(ExecutionPolicy, "_activity", lambda self: LinuxActivity())
    plan = _shot(tmp_path, {"op": "type", "target": "City"}, film=False)
    report = _run(capsys, state, plan)
    assert report["first_blocker"]["code"] == "platform_posture_unavailable"


def test_legacy_unheld_browser_cannot_start_a_fallback_driver(tmp_path, capsys, monkeypatch):
    state = _state(tmp_path, mode="browser", browser_target={"target": "pinned"})

    async def resolve(*args, **kwargs):
        return state.browser_target, page.URL

    monkeypatch.setattr(browser_target, "resolve", resolve)
    monkeypatch.setattr(browser_driver, "configured_driver", lambda *_: pytest.fail("driver started"))
    report = _run(capsys, state, _shot(tmp_path, {"op": "click", "target": "Go"}))
    assert report["first_blocker"]["code"] == "browser_holder_unavailable"


def test_real_native_observation_without_waking_electron_tracing_or_capturing(tmp_path, capsys, monkeypatch):
    pytest.importorskip("cua_driver")
    from jevdual import effectors, row_trace

    from tests.fixtures.native_world import World

    world = World()
    world.base.update(pid=77)
    state = _state(tmp_path)

    def forbidden(*_args, **_kwargs):
        pytest.fail("mutation during preflight")

    def missing(*_args, **_kwargs):
        raise LookupError("no synthetic AX reference")

    ax = SimpleNamespace(AXError=LookupError, resolve=missing, show_web_content=forbidden)
    monkeypatch.setattr(native.NativeBridge, "ax", property(lambda _: ax))
    monkeypatch.setattr(native.NativeBridge, "_is_electron_app", lambda *_: True)
    monkeypatch.setattr(native, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(row_trace, "configuration", forbidden)
    monkeypatch.setattr(effectors, "desktop_effector", lambda: world)
    original = world.get_window_state

    async def read(inp):
        assert inp.include_screenshot is False and inp.screenshot_out_file is None
        return await original(inp)

    monkeypatch.setattr(world, "get_window_state", read)
    report = _run(capsys, state, _shot(tmp_path, {"op": "click", "target": "Multiply"}, film=False), code=0)
    assert report["steps"][0]["interact"] == "available"
    assert not world.tool_calls and not world.presses and world.n == 1


def test_verified_proof_is_separate_from_interactive_route(tmp_path, capsys, monkeypatch):
    state, _, _, _ = _native(monkeypatch, tmp_path)
    plan = _shot(tmp_path, {"op": "click", "target": "Flag", "verify": "checked"}, film=False)
    assert _run(capsys, state, plan, code=0)["steps"][0]["verify"] == "available"
    plan = _shot(tmp_path, {"op": "click", "target": "Open", "verify": "completion"}, film=False)
    report = _run(capsys, state, plan)
    assert report["first_blocker"]["axis"] == "verify"
    assert report["steps"][0]["interact"] == "available"
    assert report["steps"][0]["verify"] == "unknown"


def test_control_and_app_identity_must_still_be_available(tmp_path, capsys, monkeypatch):
    state, _, nm, _ = _native(monkeypatch, tmp_path)
    shot = _shot(tmp_path, {"op": "click", "target": "Open"}, film=False)
    nm.control_states[1] = {"enabled": False}
    assert _run(capsys, state, shot)["first_blocker"]["code"] == "target_disabled"
    state.app = "Elsewhere"
    state.save()
    assert _run(capsys, state, shot)["first_blocker"]["code"] == "target_changed"


@pytest.mark.parametrize("op", ["click", "type", "append"])
def test_focused_empty_type_ref_permits_film_route_only(tmp_path, capsys, monkeypatch, op):
    pytest.importorskip("cua_driver")
    state, _, calls = _browser(
        tmp_path, monkeypatch, film=Filmed(page.WINDOW, page.CONTENT), locates=[page.focused()]
    )
    report = _run(capsys, state, _shot(tmp_path, {"op": op, "target": "Name"}), code=0)
    row = report["steps"][0]
    assert row["judgment_at_dispatch"] is (op == "click")
    assert calls == [("locate", "snap-1:2")]


def test_unexpected_values_refuse_without_reporting_private_text(tmp_path, capsys, monkeypatch):
    state, _, _, _ = _native(monkeypatch, tmp_path)
    shot = _shot(tmp_path, {"op": "click", "target": "Open", "verify": "field"}, film=False)
    assert _run(capsys, state, shot)["first_blocker"]["code"] == "verification_unavailable"
    shot = _shot(tmp_path, {"op": "type", "target": "Area", "verify": "checked"}, film=False)
    assert _run(capsys, state, shot)["first_blocker"]["code"] == "verification_unavailable"
