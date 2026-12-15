"""Regression tests for DemoGeek integration contract fixes (DGP1) and optimizations (DGP2)."""

from __future__ import annotations

import argparse
import asyncio
import io
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from jevdual import (
    agent_cli,
    browser_driver,
    coordination,
    coordination_cli,
    drag,
    effectors,
    glide,
    linux_guards,
    native,
    point_drag,
    pointer_trace,
)
from jevdual import browser_session_holder as bsh
from jevdual import cli as fw_cli
from jevdual import filmed as fw_filmed
from jevdual import session as fw_session
from jevdual.native import Candidate, Menu, NativeEffect, NativeMenu


def _make_nm(
    candidates: list[Candidate] | None = None,
    *,
    app_name: str = "Activity Monitor",
    pid: int = 47347,
    window_id: int = 40853,
    title: str = "Activity Monitor",
    url: str = "native://Activity Monitor",
    snapshot_id: str = "snap-1",
    page_text: str = "CPU Memory",
) -> NativeMenu:
    cands = tuple(candidates or [Candidate(id=1, role="button", label="OK", operations=("click",))])
    menu = Menu(
        url=url,
        title=title,
        page_text=page_text,
        candidates=cands,
        by_operation={"click": cands},
        omitted={},
    )
    return NativeMenu(
        menu=menu,
        tokens={},
        pid=pid,
        window_id=window_id,
        app_name=app_name,
        snapshot_id=snapshot_id,
        truncated=False,
        degraded=False,
        elements_complete=True,
    )


class _FakeDriver:
    async def shutdown(self) -> None:
        return None


# ---------------------------------------------------------------------------
# DGP1: Contract fixes
# ---------------------------------------------------------------------------


def test_stopped_jsonl_includes_step_from_session_json_and_defaults_zero(tmp_path: Path) -> None:
    sess = tmp_path / "sess"
    sess.mkdir()
    (sess / "session.json").write_text(json.dumps({"step": 7}))
    args = argparse.Namespace(session=str(sess), _session_owned=True, _durable_command=False)
    rc = fw_cli._stopped(args, RuntimeError("boom"))
    assert rc == fw_cli.EXIT_STOPPED
    lines = [json.loads(line) for line in (sess / "session.jsonl").read_text().splitlines()]
    assert len(lines) == 1
    assert lines[0]["kind"] == "stopped"
    assert lines[0]["step"] == 7

    # Missing/corrupt session.json defaults to step == 0
    sess2 = tmp_path / "sess2"
    sess2.mkdir()
    (sess2 / "session.json").write_text("{broken")
    args2 = argparse.Namespace(session=str(sess2), _session_owned=True, _durable_command=False)
    assert fw_cli._stopped(args2, RuntimeError("boom2")) == fw_cli.EXIT_STOPPED
    line2 = json.loads((sess2 / "session.jsonl").read_text().strip())
    assert line2["kind"] == "stopped"
    assert line2["step"] == 0


def test_projection_repair_includes_state_step(tmp_path: Path) -> None:
    state = fw_session.SessionState(dir=str(tmp_path), app="Notes", pid=10, window_id=20, task="t", step=5)
    state.save()
    (tmp_path / "session.jsonl").write_text('{"kind":"start","step":0}\n{truncated-json')
    fw_session._repair_projection_log(state)
    lines = [json.loads(line) for line in (tmp_path / "session.jsonl").read_text().splitlines()]
    repairs = [r for r in lines if r.get("kind") == "projection_repair"]
    assert len(repairs) == 1
    assert repairs[0]["step"] == 5


def test_linux_doctor_strict_and_invoke_doctor_surface_x11_display_and_command_completed(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    dead_status = {
        "configured": True,
        "local": True,
        "display": ":0",
        "display_num": 0,
        "socket_path": "/tmp/.X11-unix/X0",
        "filesystem_socket_exists": False,
        "filesystem_socket_reachable": False,
        "abstract_socket_reachable": True,
        "abstract_only": True,
        "reachable": False,
        "status": "x11_display_unreachable",
        "code": "x11_display_unreachable",
        "error": "No such file or directory",
        "hint": "x11_display_unreachable: DISPLAY=:0 socket missing",
    }
    monkeypatch.setattr(linux_guards, "x11_display_socket_status", lambda *_a, **_kw: dict(dead_status))

    def fake_capability(args: list[str]) -> int:
        assert args[0] == "doctor"
        print(json.dumps({"platform": "linux", "prerequisite_status": "met", "blockers": [], "warnings": []}))
        return 0

    monkeypatch.setattr("jevdual.capability.cli.main", fake_capability)

    # 1) `--json doctor --strict` must report exit_code=1 AND command_completed=False
    rc_strict = fw_cli.main(["--json", "doctor", "--strict"])
    assert rc_strict == 1
    env_strict = json.loads(capsys.readouterr().out)
    assert env_strict["exit_code"] == 1
    assert env_strict["command_completed"] is False
    assert env_strict["error"]["code"] == "x11_display_unreachable"
    assert env_strict["data"]["x11_display"]["status"] == "x11_display_unreachable"
    assert env_strict["data"]["prerequisite_status"] == "blocked"

    # 2) `footwork invoke` with doctor --strict MUST also augment x11_display & fail closed
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"command": "doctor", "args": ["--strict"]})))
    rc_inv = fw_cli.main(["invoke", "--input", "-"])
    assert rc_inv == 1
    env_inv = json.loads(capsys.readouterr().out)
    assert env_inv["exit_code"] == 1
    assert env_inv["command_completed"] is False
    assert env_inv["error"]["code"] == "x11_display_unreachable"
    assert env_inv["data"]["x11_display"]["status"] == "x11_display_unreachable"

    # 3) Non-strict `footwork invoke` doctor includes x11_display with command_completed=True
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"command": "doctor", "args": []})))
    rc_inv_ok = fw_cli.main(["invoke", "--input", "-"])
    assert rc_inv_ok == 0
    env_inv_ok = json.loads(capsys.readouterr().out)
    assert env_inv_ok["command_completed"] is True
    assert env_inv_ok["data"]["x11_display"]["status"] == "x11_display_unreachable"


@pytest.mark.asyncio
async def test_clock_mapping_uncertainty_recorded_on_place_zero_motion_and_title_bar_click(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    trace_file = tmp_path / "pointer-gestures.jsonl"
    monkeypatch.setattr(
        pointer_trace,
        "display_geometry",
        lambda: [{"id": 1, "bounds": [0.0, 0.0, 1920.0, 1080.0], "backing_scale": 2.0}],
    )

    class FakePoster:
        def __init__(self) -> None:
            self.pos = (100.0, 100.0)

        def location(self) -> tuple[float, float]:
            return self.pos

        def move(self, x: float, y: float) -> None:
            self.pos = (x, y)

    poster = FakePoster()
    monkeypatch.setattr(drag, "default_poster", lambda: poster)
    monkeypatch.setattr(drag, "QuartzPoster", lambda: poster)

    filmed = fw_filmed.Filmed(
        window=(0.0, 0.0, 800.0, 600.0),
        content=(0.0, 40.0, 800.0, 560.0),
        rest=(200.0, 200.0),
        trace_path=str(trace_file),
    )

    # 1) place()
    filmed.place()
    # 2) zero-motion _move (< 1 pt)
    filmed._move((200.2, 200.2), "approach", "Already There")
    # 3) NativeBridge._front_and_key() title_bar_click fallback
    calls = {"focused": 0}

    class FakeActivity:
        def frontmost_pid(self) -> int:
            return 42

    class FakeAX:
        def focused_window_id(self, _pid: int) -> int:
            calls["focused"] += 1
            return 99 if calls["focused"] > 30 else 1

        def title_bar_point(self, _pid: int, _wid: int) -> tuple[float, float]:
            return (150.0, 20.0)

        def click_at(self, x: float, y: float, *, trace: Any = None) -> None:
            if trace is not None:
                trace.post("down", x, y, lambda: None)
                trace.post("up", x, y, lambda: None)

    bridge = native.NativeBridge(_FakeDriver(), 42, 99, policy=SimpleNamespace(_activity=lambda: FakeActivity()))  # type: ignore[arg-type]
    bridge._ax = FakeAX()
    bridge.filmed = filmed

    async def fake_front() -> None:
        return None

    async def fast_sleep(_delay: float) -> None:
        return None

    monkeypatch.setattr(bridge, "_front", fake_front)
    monkeypatch.setattr(asyncio, "sleep", fast_sleep)
    await bridge._front_and_key()

    records = [json.loads(line) for line in trace_file.read_text().splitlines()]
    assert [r["kind"] for r in records] == ["place", "approach", "title_bar_click"]
    for rec in records:
        assert rec["clock_mapping_uncertainty_ns"] == 0


@pytest.mark.asyncio
async def test_glide_and_drag_points_session_inherit_geometry_default_record_and_drag_flags(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    registry = coordination.Coordinator(tmp_path / "coord.sqlite")
    monkeypatch.setattr(coordination, "Coordinator", lambda *a, **k: registry)
    monkeypatch.setattr(
        pointer_trace,
        "display_geometry",
        lambda: [{"id": 1, "bounds": [0.0, 0.0, 1920.0, 1080.0], "backing_scale": 2.0}],
    )
    monkeypatch.setattr(point_drag, "app_at", lambda _pt: "DemoApp")
    monkeypatch.setattr(glide, "default_poster", None, raising=False)

    class FakePoster:
        def __init__(self, *, sticky: bool = False, extra_needed: bool = False) -> None:
            self.pos = (200.0, 200.0)
            self.sticky = sticky
            self.extra_needed = extra_needed
            self.downs = 0
            self.ups = 0

        def location(self) -> tuple[float, float]:
            return self.pos

        def move(self, x: float, y: float) -> None:
            self.pos = (x, y)

        def down(self, x: float, y: float) -> None:
            self.pos = (x, y)
            self.downs += 1

        def drag(self, x: float, y: float) -> None:
            self.pos = (x, y)

        def up(self, x: float, y: float) -> None:
            self.pos = (x, y)
            self.ups += 1

        def escape(self) -> None:
            return None

        def foreign_input(self) -> str | None:
            return None

        def left_button_down(self) -> bool:
            if self.downs == 0:
                return False
            if self.sticky:
                return True
            if self.extra_needed:
                return self.ups < 2
            return False

    class FastClock:
        def __init__(self) -> None:
            self.t = 0.0

        def now(self) -> float:
            return self.t

        def sleep_until(self, target: float) -> None:
            self.t = max(self.t, target)

    monkeypatch.setattr(drag, "MonotonicClock", FastClock)

    # Create filmed session with active reservation
    sess = tmp_path / "filmed-sess"
    sess.mkdir()
    owner = str(sess.resolve())
    resources = point_drag.app_claim_resources("DemoApp")
    async with registry.claim(owner, resources) as claim:
        token = registry.reserve(claim, resources)
    state = fw_session.SessionState(
        dir=owner,
        app="DemoApp",
        pid=500,
        window_id=600,
        task="film",
        posture="exclusive_desktop",
        coordination_token=token,
        filmed={
            "window": [120.0, 80.0, 900.0, 700.0],
            "content": [120.0, 124.0, 900.0, 656.0],
        },
    )
    state.save()

    # 1) glide --session DIR (no --record): inherits geometry & writes <session>/pointer-gestures.jsonl
    monkeypatch.setattr(drag, "default_poster", lambda: FakePoster())
    g_args = glide.arguments("200", "200", "320", "260", "--mode", "exclusive_desktop", "--session", str(sess), "--dwell", "0")
    assert await glide.cmd_glide(g_args) == 0
    capsys.readouterr()

    # 2) drag-points --session DIR (no --record): inherits geometry, writes default file, claim_kept=False, extra_release=False
    monkeypatch.setattr(drag, "default_poster", lambda: FakePoster())
    d_args = point_drag.arguments("200", "200", "360", "280", "--mode", "exclusive_desktop", "--session", str(sess))
    assert await point_drag.cmd_drag_points(d_args) == 0
    capsys.readouterr()

    records = [json.loads(line) for line in (sess / "pointer-gestures.jsonl").read_text().splitlines()]
    assert len(records) == 2
    glide_rec, drag_rec = records
    assert glide_rec["kind"] == "glide"
    assert glide_rec["window_origin"] == [120.0, 80.0]
    assert glide_rec["content_origin"] == [120.0, 124.0]
    assert drag_rec["kind"] == "drag"
    assert drag_rec["window_origin"] == [120.0, 80.0]
    assert drag_rec["content_origin"] == [120.0, 124.0]
    assert drag_rec["outcome"] == "dropped"
    assert drag_rec["claim_kept"] is False
    assert drag_rec["extra_release"] is False

    # 3) drag-points with extra_release needed -> extra_release=True, claim_kept=False
    extra_rec_path = tmp_path / "extra.jsonl"
    monkeypatch.setattr(drag, "default_poster", lambda: FakePoster(extra_needed=True))
    monkeypatch.setattr(point_drag, "BUTTON_UP_WAIT_S", 0.005)
    d_extra = point_drag.arguments(
        "200", "200", "360", "280", "--mode", "exclusive_desktop", "--session", str(sess), "--record", str(extra_rec_path)
    )
    assert await point_drag.cmd_drag_points(d_extra) == point_drag.EXIT_ABORTED
    capsys.readouterr()
    extra_line = json.loads(extra_rec_path.read_text().strip())
    assert extra_line["extra_release"] is True
    assert extra_line["claim_kept"] is False

    # 4) Windowless drag-points (no --session) preserves [None, None] origins
    registry.revoke(token)
    wl_path = tmp_path / "windowless.jsonl"
    monkeypatch.setattr(drag, "default_poster", lambda: FakePoster())
    d_wl = point_drag.arguments(
        "200", "200", "360", "280", "--mode", "exclusive_desktop", "--app", "DemoApp", "--record", str(wl_path)
    )
    assert await point_drag.cmd_drag_points(d_wl) == 0
    capsys.readouterr()
    wl_line = json.loads(wl_path.read_text().strip())
    assert wl_line["window_origin"] == [None, None]
    assert wl_line["content_origin"] == [None, None]
    assert wl_line["claim_kept"] is False
    assert wl_line["extra_release"] is False


@pytest.mark.usefixtures("mac_filmed_contract")
def test_start_pid_without_app_infers_before_filmed_reservation_and_single_observe(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from jevdual import ax

    registry = coordination.Coordinator(tmp_path / "coord.sqlite")
    monkeypatch.setattr(coordination, "Coordinator", lambda *a, **k: registry)

    observe_calls = 0
    nm = _make_nm(app_name="Activity Monitor", pid=47347, window_id=40853, title="Activity Monitor")

    class PidBridge:
        async def observe(self, *, screenshot_path: str | None = None) -> NativeMenu:
            nonlocal observe_calls
            observe_calls += 1
            return nm

    async def fake_find_for_pid(_drv: Any, pid: int, **_kw: Any) -> tuple[int, str]:
        assert pid == 47347
        return 40853, "Activity Monitor"

    monkeypatch.setattr(effectors, "require_available", lambda _kind: None)
    monkeypatch.setattr(effectors, "desktop_effector", lambda: _FakeDriver())
    monkeypatch.setattr(native, "require_accessibility", lambda: None)
    monkeypatch.setattr(native, "find_window_for_pid", fake_find_for_pid)
    monkeypatch.setattr(fw_session, "_native_bridge", lambda *_a, **_k: PidBridge())
    monkeypatch.setattr(ax, "window_element", lambda _pid, _wid: object())
    monkeypatch.setattr(ax, "frame_of", lambda _win: SimpleNamespace(x=10.0, y=20.0, w=800.0, h=600.0))
    monkeypatch.setattr(ax, "web_area_frame", lambda _win: None)

    sess = tmp_path / "pid-filmed"
    rc = fw_cli.main(
        [
            "--json",
            "start",
            "Film Activity Monitor",
            "--pid",
            "47347",
            "--window-id",
            "40853",
            "--mode",
            "exclusive_desktop",
            "--pointer-motion",
            "filmed",
            "--session",
            str(sess),
        ]
    )
    assert rc == 0, capsys.readouterr()
    env = json.loads(capsys.readouterr().out)
    assert env["error"] is None
    assert env["output"] == ""
    assert env["data"]["app"] == "Activity Monitor"
    assert env["data"]["coordination_token"]

    # DGP2: single observe() call (no double observe)
    assert observe_calls == 1

    # DGP1: reservation covers inferred app ("Activity Monitor") + desktop, passing validate_session_reservation
    st = fw_session.SessionState.load(sess)
    assert st.app == "Activity Monitor"
    assert st.coordination_token
    rec = registry.reservation_record(st.coordination_token)
    assert rec is not None
    assert "desktop" in rec["resources"]
    assert coordination.app_resource("Activity Monitor") in rec["resources"]
    assert all("pid%3A" not in r for r in rec["resources"])
    scope_err = point_drag.validate_session_reservation(
        registry,
        reservation=st.coordination_token,
        owner=str(sess.resolve()),
        app="Activity Monitor",
        session_app="Activity Monitor",
    )
    assert scope_err is None


@pytest.mark.asyncio
async def test_linux_wayland_desktop_id_and_control_reserve_aliases(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(coordination, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-1")
    monkeypatch.setenv("DISPLAY", ":0")
    assert coordination.desktop_id() == "wayland:wayland-1"
    monkeypatch.delenv("DISPLAY", raising=False)
    assert coordination.desktop_id() == "wayland:wayland-1"
    monkeypatch.setenv("WAYLAND_DISPLAY", "/run/user/1000/wayland-1")
    assert coordination.desktop_id() == "wayland:wayland-1"

    # Unset WAYLAND_DISPLAY falls back to X11 DISPLAY
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.setenv("DISPLAY", ":2.0")
    assert coordination.desktop_id() == "x11::2"

    # control reserve claims app_claim_resources(state.app), including Linux .desktop aliases
    registry = coordination.Coordinator(tmp_path / "coord.sqlite")
    monkeypatch.setattr(coordination, "Coordinator", lambda *a, **k: registry)
    monkeypatch.setattr(point_drag, "_default_app_aliases", lambda app: frozenset({"org.libreoffice.Writer"}) if app == "LibreOffice Writer" else frozenset())

    sess = tmp_path / "lo-sess"
    sess.mkdir()
    fw_session.SessionState(dir=str(sess), app="LibreOffice Writer", pid=11, window_id=22, task="edit").save()

    args = argparse.Namespace(action="reserve", session=str(sess), token=None, input_cleaned=False)
    assert await coordination_cli.command(args) == 0
    out = json.loads(capsys.readouterr().out)
    assert "desktop" in out["resources"]
    assert coordination.app_resource("LibreOffice Writer") in out["resources"]
    assert coordination.app_resource("org.libreoffice.Writer") in out["resources"]


# ---------------------------------------------------------------------------
# DGP2: Performance, payload optimization, and secret-scrubbing guarantees
# ---------------------------------------------------------------------------


def test_schema_no_args_uses_brief_catalog_and_do_done_retain_flags(
    capsys: pytest.CaptureFixture[str],
) -> None:
    rc = agent_cli.route(["schema"], fw_cli._legacy_main)
    assert rc == 0
    brief_out = capsys.readouterr().out
    parsed = json.loads(brief_out)
    full_catalog_bytes = len(json.dumps(agent_cli.catalog()).encode("utf-8"))
    brief_catalog_bytes = len(json.dumps(parsed["catalog"]).encode("utf-8"))
    assert parsed["catalog"]["detail"] == "brief"
    assert brief_catalog_bytes < full_catalog_bytes

    # Dead fallback removal didn't drop --snapshot-id or --no-judge from schema do / schema done
    assert agent_cli.route(["schema", "do"], fw_cli._legacy_main) == 0
    do_args = {opt["name"] for opt in json.loads(capsys.readouterr().out)["arguments"]}
    assert "snapshot_id" in do_args

    assert agent_cli.route(["schema", "done"], fw_cli._legacy_main) == 0
    done_args = {opt["name"] for opt in json.loads(capsys.readouterr().out)["arguments"]}
    assert "no_judge" in done_args


def test_start_browser_reuses_initial_observation_and_emits_structured_data(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from jevdual import browser_target

    registry = coordination.Coordinator(tmp_path / "coord.sqlite")
    monkeypatch.setattr(coordination, "Coordinator", lambda *a, **k: registry)
    monkeypatch.setattr(bsh, "enabled", lambda: False)

    observe_calls = 0
    nm = _make_nm(
        app_name="Google Chrome (footwork)",
        pid=9001,
        window_id=9002,
        title="Demo Page",
        url="https://example.test/demo",
        snapshot_id="snap-br",
    )

    class BrowserBridgeStub:
        def __init__(self) -> None:
            self.pid = 9001
            self.window_id = 9002
            self.tab_id = "tab-1"
            self.target_pin: Any = None
            self.launch_identity = {"pid": 9001, "incarnation": "inc-1", "new_process": False}

        async def observe(self, *, screenshot_path: str | None = None) -> NativeMenu:
            nonlocal observe_calls
            observe_calls += 1
            return nm

    async def fake_bind(_url: Any, **_kw: Any) -> tuple[Any, Any]:
        return _FakeDriver(), BrowserBridgeStub()

    async def fake_resolve(_pid: int, *, url: str | None = None, **_kw: Any) -> tuple[dict[str, Any], str]:
        return {"page_id": "page-1", "url": url}, url or ""

    monkeypatch.setattr(browser_driver, "bind_footwork_chrome", fake_bind)
    monkeypatch.setattr(browser_target, "resolve", fake_resolve)

    sess = tmp_path / "br-sess"
    rc = fw_cli.main(["--json", "start", "Browse demo", "--browser", "--session", str(sess)])
    assert rc == 0, capsys.readouterr()
    env = json.loads(capsys.readouterr().out)
    assert observe_calls == 1
    assert env["error"] is None
    assert env["output"] == ""
    assert env["data"]["mode"] == "browser"
    assert env["data"]["snapshot_id"] == "snap-br"
    assert env["data"]["browser_tab"] == "tab-1"
    assert env["data"]["browser_target"]["page_id"] == "page-1"


@pytest.mark.asyncio
async def test_cmd_do_skips_settle_sleep_on_pre_dispatch_refusal(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cand = Candidate(id=1, role="button", label="Submit", operations=("click",))
    nm = _make_nm([cand], snapshot_id="snap-do")
    sess = tmp_path / "do-sess"
    sess.mkdir()
    st = fw_session.SessionState(dir=str(sess), app="Demo", pid=10, window_id=20, task="t")
    st.remember(nm)
    st.save()

    slept: list[float] = []

    async def record_sleep(delay: float) -> None:
        slept.append(delay)

    class RefusingBridge:
        async def observe(self, *, screenshot_path: str | None = None) -> NativeMenu:
            return nm

        async def act(self, _nm: NativeMenu, _op: str, _cid: int, _text: str | None = None, **_kw: Any) -> NativeEffect:
            return NativeEffect(
                operation="click",
                target=1,
                label="Submit",
                effect="refused",
                summary="Not opened: AXPopUpButton is a web dropdown",
                error_code="select_menu_would_raise_window",
                dispatched=False,
            )

    class DispatchingBridge(RefusingBridge):
        async def act(self, _nm: NativeMenu, _op: str, _cid: int, _text: str | None = None, **_kw: Any) -> NativeEffect:
            return NativeEffect(
                operation="click",
                target=1,
                label="Submit",
                effect="confirmed",
                summary="clicked",
                dispatched=True,
            )

    monkeypatch.setattr(asyncio, "sleep", record_sleep)

    async def bind_refuse(_s: Any) -> tuple[Any, Any]:
        return _FakeDriver(), RefusingBridge()

    monkeypatch.setattr(fw_session, "bind", bind_refuse)
    args = argparse.Namespace(
        session=str(sess),
        words=["click", "1"],
        authorize="",
        settle=1.25,
        no_judge=True,
        from_session=None,
        web_text_delivery=None,
        web_text_range=None,
        click_delivery=None,
        route=None,
        snapshot_id=None,
        text=0,
    )
    rc_ref = await fw_session.cmd_do(args)
    assert rc_ref == 4
    assert 1.25 not in slept

    # Dispatched action DOES sleep args.settle
    slept.clear()

    async def bind_ok(_s: Any) -> tuple[Any, Any]:
        return _FakeDriver(), DispatchingBridge()

    monkeypatch.setattr(fw_session, "bind", bind_ok)
    rc_ok = await fw_session.cmd_do(args)
    assert rc_ok == 0
    assert 1.25 in slept


def test_structured_data_on_status_keep_out_done_no_judge_dedups_output_and_scrubs_secrets(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    registry = coordination.Coordinator(tmp_path / "coord.sqlite")
    monkeypatch.setattr(coordination, "Coordinator", lambda *a, **k: registry)

    secret_val = "s3cr3t-token-9876"
    monkeypatch.setenv("FOOTWORK_SECRET_API", secret_val)

    sess = tmp_path / "sec-sess"
    sess.mkdir()
    state = fw_session.SessionState(
        dir=str(sess),
        app="DemoApp",
        pid=101,
        window_id=202,
        task=f"Login using {secret_val}",
        requirements=(f"verify {secret_val}",),
        memory=[f"step 1: typed {secret_val}"],
        secret_names=["API"],
        filmed={
            "window": [0.0, 0.0, 800.0, 600.0],
            "content": [0.0, 40.0, 800.0, 560.0],
            "keep_out": None,
            "rest": [10.0, 50.0],
        },
    )
    state.save()

    # 1) `--json status` populates scrubbed structured data & empty output
    rc_st = fw_cli.main(["--json", "status", "--session", str(sess)])
    assert rc_st == 0
    env_st = json.loads(capsys.readouterr().out)
    assert env_st["output"] == ""
    assert env_st["data"]["app"] == "DemoApp"
    assert secret_val not in json.dumps(env_st["data"])
    assert "{secret}" in env_st["data"]["task"]

    # 2) Missing secret (<3 chars / unset) withholds free-text fields in `--json status`
    monkeypatch.delenv("FOOTWORK_SECRET_API")
    rc_wh = fw_cli.main(["--json", "status", "--session", str(sess)])
    assert rc_wh == 0
    env_wh = json.loads(capsys.readouterr().out)
    assert env_wh["output"] == ""
    assert secret_val not in json.dumps(env_wh["data"])
    assert env_wh["data"]["task"] == "{secret_withheld}"
    assert env_wh["data"]["memory"] == ["{secret_withheld}"]

    # 3) `--json keep-out` populates structured data & empty output
    monkeypatch.setenv("FOOTWORK_SECRET_API", secret_val)
    rc_ko = fw_cli.main(["--json", "keep-out", "100,100,200,150", "--session", str(sess)])
    assert rc_ko == 0
    env_ko = json.loads(capsys.readouterr().out)
    assert env_ko["output"] == ""
    assert env_ko["data"]["keep_out"] == [100.0, 140.0, 200.0, 150.0]

    # 4) `--json done --no-judge` deduplicates stdout & scrubs secret
    rc_dn = fw_cli.main(["--json", "done", f"done with {secret_val}", "--no-judge", "--session", str(sess)])
    assert rc_dn == 0
    env_dn = json.loads(capsys.readouterr().out)
    assert env_dn["output"] == ""
    assert env_dn["data"]["judge_skipped"] is True
    assert secret_val not in json.dumps(env_dn["data"])

    # 5) _start_cli_data scrubs both active secrets and withholds when unscrubbable
    nm_sec = _make_nm(title=f"Page {secret_val}", url=f"https://example.test/?tok={secret_val}")
    scrubbed_start = fw_session._start_cli_data(state, nm_sec)
    assert secret_val not in json.dumps(scrubbed_start)
    assert "{secret}" in scrubbed_start["title"]
    assert "{secret}" in scrubbed_start["url"]
    monkeypatch.delenv("FOOTWORK_SECRET_API")
    withheld_start = fw_session._start_cli_data(state, nm_sec)
    assert secret_val not in json.dumps(withheld_start)
    assert withheld_start["title"] == "{secret_withheld}"
    assert withheld_start["url"] == "{secret_withheld}"


def test_devtools_clients_linux_proc_scanner_macos_lsof_uid_and_spawn_poll_ramp(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 1) Synthetic Linux /proc tree: identifies self + foreign without spawning lsof
    proc = tmp_path / "proc"
    (proc / "net").mkdir(parents=True)
    port = 9222
    port_hex = f"{port:04X}"
    # Row 0: client self -> 127.0.0.1:9222 (state 01, inode 11111)
    # Row 1: client foreign -> 127.0.0.1:9222 (state 01, inode 22222)
    # Row 2: browser listening/server end 127.0.0.1:9222 -> 127.0.0.1:50000 (must be ignored!)
    # Row 3: CLOSED socket -> 127.0.0.1:9222 (state 06, must be ignored!)
    (proc / "net" / "tcp").write_text(
        "\n".join(
            [
                "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode",
                f"   0: 0100007F:C350 0100007F:{port_hex} 01 00000000:00000000 00:00000000 00000000  1000 0 11111 1",
                f"   1: 0100007F:C351 0100007F:{port_hex} 01 00000000:00000000 00:00000000 00000000  1000 0 22222 1",
                f"   2: 0100007F:{port_hex} 0100007F:C350 01 00000000:00000000 00:00000000 00000000  1000 0 33333 1",
                f"   3: 0100007F:C352 0100007F:{port_hex} 06 00000000:00000000 00:00000000 00000000  1000 0 44444 1",
            ]
        )
        + "\n"
    )
    self_pid = os.getpid()
    foreign_pid = self_pid + 999
    for pid, comm, inode in ((self_pid, "python", "11111"), (foreign_pid, "node", "22222")):
        fd_dir = proc / str(pid) / "fd"
        fd_dir.mkdir(parents=True)
        (proc / str(pid) / "comm").write_text(f"{comm}\n")
        os.symlink(f"socket:[{inode}]", fd_dir / "3")

    real_proc_scanner = bsh._linux_proc_devtools_clients
    found = real_proc_scanner(port, proc_root=proc)
    assert found is not None
    by_pid = {c["pid"]: c for c in found}
    assert by_pid[self_pid] == {"pid": self_pid, "command": "python", "connections": 1}
    assert by_pid[foreign_pid] == {"pid": foreign_pid, "command": "node", "connections": 1}
    assert len(by_pid) == 2

    # On Linux, devtools_clients uses _linux_proc_devtools_clients without calling subprocess.run
    import subprocess

    monkeypatch.setattr(bsh, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(bsh, "_linux_proc_devtools_clients", lambda p: real_proc_scanner(p, proc_root=proc))
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("lsof should not run when /proc succeeds"))
    assert bsh.devtools_clients(port) == found

    # 2) PermissionError on an unmatched inode fails closed (returns None so caller falls back)
    os.unlink(proc / str(foreign_pid) / "fd" / "3")
    real_iterdir = Path.iterdir

    def gated_iterdir(path_self: Path) -> Any:
        if path_self == proc / str(foreign_pid) / "fd":
            raise PermissionError("other uid")
        return real_iterdir(path_self)

    monkeypatch.setattr(Path, "iterdir", gated_iterdir)
    assert real_proc_scanner(port, proc_root=proc) is None
    monkeypatch.setattr(Path, "iterdir", real_iterdir)

    # 3) On macOS, lsof receives -a -u <uid>
    seen_cmds: list[list[str]] = []

    def fake_run(cmd: list[str], **_kw: Any) -> Any:
        seen_cmds.append(cmd)
        return SimpleNamespace(returncode=0, stdout=f"p{self_pid}\ncpython\nn127.0.0.1:50000->127.0.0.1:{port}\n")

    monkeypatch.setattr(bsh, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(subprocess, "run", fake_run)
    mac_clients = bsh.devtools_clients(port)
    assert mac_clients == [{"pid": self_pid, "command": "python", "connections": 1}]
    assert seen_cmds and "-a" in seen_cmds[0] and "-u" in seen_cmds[0] and str(os.getuid()) in seen_cmds[0]

    # 4) spawn() readiness poll ramps from 0.02s toward 0.1s
    sleeps: list[float] = []
    polls = {"n": 0}
    rt = tmp_path / "rt"
    rt.mkdir()
    monkeypatch.setattr(bsh, "new_runtime", lambda: rt)

    class FakePopen:
        pid = 54321

        def poll(self) -> int | None:
            return None

    def fake_live(_runtime: Path) -> dict[str, Any] | None:
        polls["n"] += 1
        return {"pid": 54321, "runtime": str(rt)} if polls["n"] >= 5 else None

    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: FakePopen())
    monkeypatch.setattr(bsh, "holder_live", fake_live)
    monkeypatch.setattr(bsh.time, "sleep", lambda s: sleeps.append(s))
    monkeypatch.setattr(bsh, "sys", sys)

    ident = bsh.spawn(url=None)
    assert ident["pid"] == 54321
    assert sleeps[0] == pytest.approx(0.02)
    assert sleeps[-1] <= 0.1
    assert sleeps[1] > sleeps[0]
