"""Round 2 tests: cross-host Linux Wayland parity, truthful claims, mirrored arcs, telemetry & glide."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from jevdual import (
    agent_cli,
    browser_driver,
    linux_guards,
    point_drag,
    pointer_trace,
)
from jevdual import (
    cli as fw_cli,
)
from jevdual import (
    drag as fw_drag,
)
from jevdual import (
    filmed as fw_filmed,
)
from jevdual import (
    glide as fw_glide,
)
from jevdual import (
    native as fw_native,
)
from jevdual import (
    session as fw_session,
)
from jevdual.coordination import Coordinator, app_resource


class _FakeClock:
    def __init__(self, start: float = 100.0) -> None:
        self._now = start

    def now(self) -> float:
        return self._now

    def sleep_until(self, t: float) -> None:
        self._now = max(self._now, t)


class _FakePoster:
    def __init__(self, start: tuple[float, float] = (100.0, 200.0), *, down: bool = False) -> None:
        self.pointer = start
        self.button_down = down
        self.events: list[tuple[str, float, float]] = []
        self.foreign: str | None = None

    def move(self, x: float, y: float) -> None:
        self.pointer = (x, y)
        self.events.append(("move", x, y))

    def down(self, x: float, y: float) -> None:
        self.pointer = (x, y)
        self.button_down = True
        self.events.append(("down", x, y))

    def drag(self, x: float, y: float) -> None:
        self.pointer = (x, y)
        self.events.append(("drag", x, y))

    def up(self, x: float, y: float) -> None:
        self.pointer = (x, y)
        self.button_down = False
        self.events.append(("up", x, y))

    def escape(self) -> None:
        self.events.append(("escape", 0.0, 0.0))

    def location(self) -> tuple[float, float]:
        return self.pointer

    def left_button_down(self) -> bool:
        return self.button_down

    def foreign_input(self) -> str | None:
        return self.foreign


@pytest.fixture
def isolated_desk(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> _FakePoster:
    """Isolated display, poster, clock, coordination DB, and neutralized Hyprland env."""
    monkeypatch.setenv("FOOTWORK_COORDINATION_DB", str(tmp_path / "coord.sqlite"))
    monkeypatch.delenv("HYPRLAND_INSTANCE_SIGNATURE", raising=False)
    desk = _FakePoster((100.0, 200.0))
    clock = _FakeClock()
    monkeypatch.setattr(point_drag, "display_bounds", lambda: [(0.0, 0.0, 1920.0, 1080.0)])
    monkeypatch.setattr(point_drag, "app_at", lambda _pt: "Canvas App")
    monkeypatch.setattr(fw_drag, "default_poster", lambda: desk)
    monkeypatch.setattr(fw_drag, "MonotonicClock", lambda: clock)
    monkeypatch.setattr(
        pointer_trace,
        "display_geometry",
        lambda: [{"id": 1, "bounds": [0.0, 0.0, 1920.0, 1080.0], "backing_scale": 1.0}],
    )
    return desk


# ---------------------------------------------------------------------------
# R2.1 — Truthful claimed on pre-claim refusals
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_r2_1_three_refusal_claimed_truth_matrix(
    isolated_desk: _FakePoster,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    registry = Coordinator()
    owner = str(tmp_path / "caller")
    args = point_drag.arguments(
        "120", "220", "320", "260", "--mode", "exclusive_desktop", "--app", "Canvas App", "--owner", owner
    )

    # 1) no_stop_signals: claimed == [], requested populated, registry empty
    loop = asyncio.get_running_loop()

    def refuse_sig(*_a: Any, **_kw: Any) -> None:
        raise RuntimeError("not main thread")

    with monkeypatch.context() as m:
        m.setattr(loop, "add_signal_handler", refuse_sig)
        rc_sig = await point_drag.cmd_drag_points(args)
        said_sig = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
        assert rc_sig == point_drag.EXIT_REFUSED
        assert said_sig["code"] == "no_stop_signals"
        assert said_sig["claimed"] == []
        assert said_sig["requested"] == ["app/canvas%20app", "desktop"]
        assert registry.status()["requests"] == []

    # 2) app_busy: claimed == [], requested populated, caller absent from registry
    async with registry.claim(str(tmp_path / "other_app"), [app_resource("Canvas App")]):
        rc_app = await point_drag.cmd_drag_points(args)
        said_app = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
        assert rc_app == point_drag.EXIT_REFUSED
        assert said_app["code"] == "app_busy"
        assert said_app["claimed"] == []
        assert said_app["requested"] == ["app/canvas%20app", "desktop"]
        active_owners = [r["owner"] for r in registry.status()["requests"] if r["state"] != "waiting"]
        assert owner not in active_owners

    # 3) desktop_busy: claimed == [], requested populated, caller absent from registry
    async with registry.claim(str(tmp_path / "other_desk"), ["desktop"]):
        rc_desk = await point_drag.cmd_drag_points(args)
        said_desk = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
        assert rc_desk == point_drag.EXIT_REFUSED
        assert said_desk["code"] == "desktop_busy"
        assert said_desk["claimed"] == []
        assert said_desk["requested"] == ["app/canvas%20app", "desktop"]
        active_owners = [r["owner"] for r in registry.status()["requests"] if r["state"] != "waiting"]
        assert owner not in active_owners

    assert isolated_desk.events == []


# ---------------------------------------------------------------------------
# R2.2 — Linux .desktop alias resolution, full-alias claims & find_window
# ---------------------------------------------------------------------------


def test_r2_2_linux_desktop_aliases_and_same_app(tmp_path: Path) -> None:
    user_dir = tmp_path / "user_apps"
    sys_dir = tmp_path / "sys_apps"
    user_dir.mkdir()
    sys_dir.mkdir()

    (sys_dir / "org.xfce.mousepad.desktop").write_text(
        "[Desktop Entry]\nType=Application\nName=Mousepad\nStartupWMClass=mousepad\n",
        encoding="utf-8",
    )
    (sys_dir / "google-chrome.desktop").write_text(
        "[Desktop Entry]\nType=Application\nName=Google Chrome\nStartupWMClass=google-chrome\n",
        encoding="utf-8",
    )
    # Ambiguous pair: two distinct desktop IDs with identical Name=DupApp -> fail closed
    (sys_dir / "org.one.dup.desktop").write_text(
        "[Desktop Entry]\nType=Application\nName=DupApp\n",
        encoding="utf-8",
    )
    (sys_dir / "org.two.dup.desktop").write_text(
        "[Desktop Entry]\nType=Application\nName=DupApp\n",
        encoding="utf-8",
    )
    # Hidden override in higher-precedence dir masks system entry
    (sys_dir / "org.hidden.tool.desktop").write_text(
        "[Desktop Entry]\nType=Application\nName=HiddenTool\n",
        encoding="utf-8",
    )
    (user_dir / "org.hidden.tool.desktop").write_text(
        "[Desktop Entry]\nType=Application\nName=HiddenTool\nHidden=true\n",
        encoding="utf-8",
    )
    # Subdirectory entry encodes '/' -> '-'
    (sys_dir / "kde").mkdir()
    (sys_dir / "kde" / "kate.desktop").write_text(
        "[Desktop Entry]\nType=Application\nName=Kate\n",
        encoding="utf-8",
    )

    dirs = [user_dir, sys_dir]
    aliases = lambda name: linux_guards.linux_desktop_aliases(name, dirs=dirs)

    assert aliases("Mousepad") == frozenset({"org.xfce.mousepad", "mousepad"})
    assert aliases("mousepad") == frozenset({"org.xfce.mousepad", "mousepad"})
    assert aliases("Kate") == frozenset({"kde-kate"})
    assert aliases("DupApp") == frozenset()  # fail closed on multi-stem ambiguity
    assert aliases("HiddenTool") == frozenset()  # masked by user Hidden=true

    assert point_drag.same_app("org.xfce.mousepad", "Mousepad", aliases=aliases) is True
    assert point_drag.same_app("org.xfce.mousepad", "mousepad", aliases=aliases) is True
    assert point_drag.same_app("com.evil.mousepad", "Mousepad", aliases=aliases) is False
    assert point_drag.same_app("chromium", "Google Chrome", aliases=aliases) is False
    assert point_drag.same_app("org.chromium.Chromium", "Google Chrome", aliases=aliases) is False
    assert point_drag.same_app("org.one.dup", "DupApp", aliases=aliases) is False

    claimed = point_drag.app_claim_resources("Mousepad", aliases=aliases)
    assert sorted(claimed) == ["app/mousepad", "app/org.xfce.mousepad", "desktop"]


@pytest.mark.asyncio
async def test_r2_2_find_window_casefold_multi_pid_and_wayland(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("jevdual.effectors.cua.list_apps_input", lambda: None)
    monkeypatch.setattr("jevdual.effectors.cua.list_windows_input", lambda **kw: kw)

    class FakeDriver:
        def __init__(self, apps: list[Any], windows_by_pid: dict[int, list[Any]]) -> None:
            self._apps = apps
            self._windows = windows_by_pid

        async def list_apps(self, _inp: Any) -> Any:
            return SimpleNamespace(apps=self._apps)

        async def list_windows(self, inp: dict[str, Any]) -> Any:
            return SimpleNamespace(windows=self._windows.get(inp["pid"], []))

    # Casefold + multi-PID (helper pid 100 has no windows, pid 105 owns the window)
    drv = FakeDriver(
        [
            SimpleNamespace(name="Mousepad", pid=100, running=True),
            SimpleNamespace(name="Mousepad", pid=105, running=True),
        ],
        {
            100: [],
            105: [SimpleNamespace(window_id=77, title="Untitled", bounds=SimpleNamespace(width=800, height=600))],
        },
    )
    pid, wid, title = await fw_native.find_window(drv, "mousepad")
    assert (pid, wid, title) == (105, 77, "Untitled")

    # Ambiguous casefold match raises LookupError
    drv_amb = FakeDriver(
        [
            SimpleNamespace(name="Notes", pid=10, running=True),
            SimpleNamespace(name="NOTES", pid=11, running=True),
        ],
        {},
    )
    with pytest.raises(LookupError, match="ambiguous"):
        await fw_native.find_window(drv_amb, "notes")

    # Native Wayland window raises typed NativeWaylandWindow(LookupError)
    drv_wl = FakeDriver([SimpleNamespace(name="Mousepad", pid=420, running=True)], {420: []})
    monkeypatch.setattr(fw_native, "_has_native_wayland_hyprland_window", lambda p: p == 420)
    with pytest.raises(fw_native.NativeWaylandWindow) as exc:
        await fw_native.find_window(drv_wl, "mousepad")
    assert exc.value.code == "window_native_wayland"
    assert isinstance(exc.value, LookupError)


# ---------------------------------------------------------------------------
# R2.3 — Mirrored arcs in drag.py & filmed.py
# ---------------------------------------------------------------------------


def test_r2_3_mirrored_arcs_and_one_sided_keepout() -> None:
    assert fw_drag.mirrored_arcs((0.18, 0.1, 0.05, 0.0)) == (0.18, 0.1, 0.05, -0.18, -0.1, -0.05, 0.0)
    assert fw_drag.mirrored_arcs((0.1,)) == (0.1, -0.1)
    assert fw_drag.mirrored_arcs((0.0,)) == (0.0,)

    filmed = fw_filmed.Filmed(
        window=(0.0, 0.0, 1400.0, 1000.0),
        content=(0.0, 0.0, 1400.0, 1000.0),
        keep_out=(300.0, 400.0, 400.0, 103.0),
    )
    plan = filmed.admit((100.0, 500.0), (900.0, 500.0))
    # All samples stay out of keep_out and bow to the negative-arc side (y > 505)
    assert all(not fw_filmed._inside((s.x, s.y), filmed.keep_out) for s in plan.samples)
    assert max(s.y for s in plan.samples) > 520.0
    # No new persisted fields added to Filmed
    rec = filmed.to_record()
    restored = fw_filmed.Filmed.from_record(rec)
    assert restored.arcs == (0.18, 0.1, 0.05, 0.0)


# ---------------------------------------------------------------------------
# R2.4 — Inline motion_telemetry, JSONL parity, park/point JSON & error mirror
# ---------------------------------------------------------------------------


def test_r2_4_motion_telemetry_gates_seam_and_jsonl_parity() -> None:
    displays = [
        {"id": 1, "bounds": [0.0, 0.0, 1920.0, 1080.0], "backing_scale": 1.0},
        {"id": 2, "bounds": [1920.0, 0.0, 2048.0, 1152.0], "backing_scale": 1.25},
    ]
    # Smooth 100 Hz sweep crossing HDMI-A-1 -> DP-1 at x=1920
    t0 = 1_000_000_000
    posts_tuples = []
    posts_jsonl = []
    planned = []
    for i in range(40):
        t_ns = t0 + i * 10_000_000  # 10 ms gaps
        x = 1720.0 + i * 10.0  # 1720 -> 2110, crosses 1920 at i=20
        y = 500.0
        posts_tuples.append((t_ns, t_ns + 200_000, x, y, "move"))
        posts_jsonl.append({"t_ns": t_ns, "post_returned_ns": t_ns + 200_000, "x": x, "y": y, "event": "move"})
        planned.append(fw_drag.Sample(t=i * 0.01, x=x, y=y))
    lateness = [0.001 + (i % 3) * 0.0005 for i in range(len(posts_tuples))]

    t_inline = pointer_trace.motion_telemetry(
        posts_tuples,
        lateness_s=lateness,
        target=(2110.0, 500.0),
        final=(2110.0, 500.0),
        displays=displays,
        planned=planned,
        outcome_ok=True,
    )
    t_offline = pointer_trace.motion_telemetry(
        posts_jsonl,
        lateness_s=lateness,
        target=(2110.0, 500.0),
        final=(2110.0, 500.0),
        displays=displays,
        planned=planned,
        outcome_ok=True,
    )
    assert t_inline == t_offline
    assert len(json.dumps(t_inline, separators=(",", ":"))) <= 600
    assert t_inline["capture_verified"] is False
    assert t_inline["basis"] == "poster_call_entry"
    assert t_inline["seam_crossed"] is True
    assert t_inline["seam_jump_pt"] == 0.0
    assert t_inline["seam_vel_ratio_50ms"] == 1.0
    assert t_inline["seam_vel_ratio_planned"] == 1.0
    assert t_inline["gates_v1"] == {"G1": True, "G2": True, "G3": True, "G4": True, "G6": True}
    assert t_inline["gates_v1_passed"] is True

    # Introduce a 12 pt coordinate-space jump across seam -> G6 fails
    bad_posts = list(posts_tuples)
    for i in range(20, len(bad_posts)):
        b, e, x, y, ev = bad_posts[i]
        bad_posts[i] = (b, e, x + 12.0, y, ev)
    t_bad = pointer_trace.motion_telemetry(
        bad_posts, lateness_s=lateness, target=(2122.0, 500.0), final=(2122.0, 500.0), displays=displays, planned=planned, outcome_ok=True
    )
    assert t_bad["seam_crossed"] is True
    assert t_bad["seam_jump_pt"] == 12.0
    assert t_bad["gates_v1"]["G6"] is False
    assert t_bad["gates_v1_passed"] is False


@pytest.mark.asyncio
async def test_r2_4_telemetry_failure_never_changes_exit_code(
    isolated_desk: _FakePoster,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def boom(*_a: Any, **_kw: Any) -> dict[str, Any]:
        raise RuntimeError("telemetry exploded")

    monkeypatch.setattr(pointer_trace, "motion_telemetry", boom)
    args = point_drag.arguments("120", "220", "320", "260", "--mode", "exclusive_desktop", "--app", "Canvas App")
    rc = await point_drag.cmd_drag_points(args)
    said = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert rc == 0
    assert said["outcome"] == "dropped"
    assert said["motion_telemetry"] == {"error": "RuntimeError"}


def test_r2_4_park_and_point_json_and_envelope_error_mirror(
    isolated_desk: _FakePoster,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    # 1) Outer --json envelope mirrors data.code into error on nonzero structured refusals
    rc_ref = agent_cli.route(["--json", "drag-points", "100", "200", "300", "240"], fw_cli._legacy_main)
    env_ref = json.loads(capsys.readouterr().out)
    assert rc_ref == point_drag.EXIT_REFUSED
    assert env_ref["data"]["code"] == "requires_desktop"
    assert env_ref["error"]["code"] == "requires_desktop"

    # 2) --json park & --json point emit structured JSON with motion_telemetry
    sess_dir = tmp_path / "filmed_sess"
    sess_dir.mkdir()
    filmed = fw_filmed.Filmed(
        window=(0.0, 0.0, 1200.0, 900.0),
        content=(0.0, 0.0, 1200.0, 900.0),
        rest=(100.0, 200.0),
        dwell_s=0.0,
    )
    st = fw_session.SessionState(
        dir=str(sess_dir), app="Canvas App", pid=10, window_id=20, task="t", filmed=filmed.to_record()
    )
    st.save()

    rc_park = agent_cli.route(["--json", "park", "400", "350", "--session", str(sess_dir)], fw_cli._legacy_main)
    env_park = json.loads(capsys.readouterr().out)
    assert rc_park == 0
    assert env_park["output"] == ""
    assert env_park["data"]["outcome"] == "arrived"
    assert env_park["data"]["to"] == [400.0, 350.0]
    assert env_park["data"]["motion_telemetry"]["capture_verified"] is False
    assert env_park["data"]["motion_telemetry"]["basis"] == "poster_call_entry"

    # Default text output unchanged
    rc_park_txt = fw_cli.main(["park", "--session", str(sess_dir)])
    txt_out = capsys.readouterr().out.strip()
    assert rc_park_txt == 0
    assert txt_out.startswith("parked at 100.0,200.0 (")

    # --json point
    from jevdual import ax

    monkeypatch.setattr(ax, "window_element", lambda _pid, _wid: object())
    monkeypatch.setattr(
        ax,
        "labelled",
        lambda _win, _label: [("button", "Submit", SimpleNamespace(x=500.0, y=400.0, w=80.0, h=30.0))],
    )
    rc_pt = agent_cli.route(["--json", "point", "Submit", "--session", str(sess_dir)], fw_cli._legacy_main)
    env_pt = json.loads(capsys.readouterr().out)
    assert rc_pt == 0
    assert env_pt["data"]["kind"] == "point"
    assert env_pt["data"]["label"] == "Submit"
    assert "motion_telemetry" in env_pt["data"]


# ---------------------------------------------------------------------------
# R2.5 — Choreography flags on drag-points & footwork glide
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_r2_5_drag_points_choreography_bounds_and_warnings(
    isolated_desk: _FakePoster, capsys: pytest.CaptureFixture[str]
) -> None:
    # Out-of-range --arc, --timing, --press-hold, --settle all exit 4 with 0 posts
    for bad_flag in (
        ["--arc", "5.0"],
        ["--arc", "-0.6"],
        ["--timing", "TURBO"],
        ["--press-hold", "0.01"],
        ["--press-hold", "2.0"],
        ["--settle", "0.01"],
        ["--settle", "3.0"],
    ):
        args = point_drag.arguments(
            "120", "220", "320", "260", "--mode", "exclusive_desktop", "--app", "Canvas App", *bad_flag
        )
        rc = await point_drag.cmd_drag_points(args)
        said = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
        assert rc == point_drag.EXIT_REFUSED, (bad_flag, said)
        assert said["code"] == "choreography_out_of_range", (bad_flag, said)
    assert isolated_desk.events == []

    # Explicit --arc near top display edge leaves display -> path_off_display with mirrored hint
    args_edge = point_drag.arguments(
        "100", "5", "900", "5", "--mode", "exclusive_desktop", "--app", "Canvas App", "--arc", "0.25"
    )
    rc_edge = await point_drag.cmd_drag_points(args_edge)
    said_edge = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert rc_edge == point_drag.EXIT_REFUSED
    assert said_edge["code"] == "path_off_display"
    assert "-0.25" in said_edge.get("hint", "")
    assert isolated_desk.events == []

    # --arc auto mirrors to stay on display and succeeds
    args_auto = point_drag.arguments(
        "100", "5", "900", "5", "--mode", "exclusive_desktop", "--app", "Canvas App", "--arc", "auto"
    )
    rc_auto = await point_drag.cmd_drag_points(args_auto)
    said_auto = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert rc_auto == 0
    assert said_auto["settings"]["arc"] < 0
    assert "motion_telemetry" in said_auto

    # --timing FIXED on short drag emits planned_gap_exceeds_G2 warning
    args_fixed = point_drag.arguments(
        "500", "500", "510", "500", "--mode", "exclusive_desktop", "--app", "Canvas App", "--timing", "FIXED"
    )
    rc_fixed = await point_drag.cmd_drag_points(args_fixed)
    said_fixed = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert rc_fixed == 0
    assert "planned_gap_exceeds_G2" in said_fixed.get("plan_warnings", [])
    assert said_fixed["settings"]["timing"] == "FIXED"


@pytest.mark.asyncio
async def test_r2_5_glide_multi_waypoint_and_negative_controls(
    isolated_desk: _FakePoster,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    # Catalog / help registration
    assert "glide" in agent_cli.LEGACY
    assert fw_cli.main(["--help"]) == 0 and "glide" in capsys.readouterr().out
    assert fw_cli.main(["--json", "tools"]) == 0
    assert "glide" in json.loads(capsys.readouterr().out)["data"]["commands"]

    # Negative controls (all exit 4, zero posts)
    # 1) requires_desktop
    rc = await fw_glide.cmd_glide(fw_glide.arguments("200", "200", "--app", "Canvas App"))
    said = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert rc == point_drag.EXIT_REFUSED and said["code"] == "requires_desktop"

    # 2) odd coords / >16 waypoints / out-of-range dwell
    for bad in (
        ["200", "--mode", "exclusive_desktop", "--app", "Canvas App"],
        [*(str(100 + i * 20) for i in range(34)), "--mode", "exclusive_desktop", "--app", "Canvas App"],
        ["200", "200", "--mode", "exclusive_desktop", "--app", "Canvas App", "--dwell", "9.0"],
    ):
        rc = await fw_glide.cmd_glide(fw_glide.arguments(*bad))
        said = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
        assert rc == point_drag.EXIT_REFUSED and said["code"] == "choreography_out_of_range"

    # 3) hot corner (<= 8 pt from display corner 0,0)
    rc = await fw_glide.cmd_glide(fw_glide.arguments("3", "3", "--mode", "exclusive_desktop", "--app", "Canvas App"))
    said = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert rc == point_drag.EXIT_REFUSED and said["code"] == "path_hot_corner"

    # 4) button_down at start -> refused with 0 posts
    isolated_desk.button_down = True
    rc = await fw_glide.cmd_glide(fw_glide.arguments("300", "300", "--mode", "exclusive_desktop", "--app", "Canvas App"))
    said = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert rc == point_drag.EXIT_REFUSED and said["code"] == "button_down"
    isolated_desk.button_down = False

    # 5) point_covered -> refused with 0 posts
    monkeypatch.setattr(point_drag, "app_at", lambda pt: "Other App" if pt == (400.0, 400.0) else "Canvas App")
    rc = await fw_glide.cmd_glide(
        fw_glide.arguments("250", "250", "400", "400", "--mode", "exclusive_desktop", "--app", "Canvas App")
    )
    said = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert rc == point_drag.EXIT_REFUSED and said["code"] == "point_covered"
    monkeypatch.setattr(point_drag, "app_at", lambda _pt: "Canvas App")
    assert isolated_desk.events == []

    # 6) Happy 3-waypoint glide with --record: 0 button events, per-leg & aggregate telemetry
    rec_file = tmp_path / "glide.jsonl"
    rc = await fw_glide.cmd_glide(
        fw_glide.arguments(
            "300", "300", "700", "400", "500", "600",
            "--mode", "exclusive_desktop",
            "--app", "Canvas App",
            "--timing", "DELIBERATE",
            "--dwell", "0.05",
            "--record", str(rec_file),
        )
    )
    said = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert rc == 0, said
    assert said["outcome"] == "arrived"
    assert len(said["legs"]) == 3
    assert said["claimed"] == ["app/canvas%20app", "desktop"]
    assert said["motion_telemetry"]["legs"] == 3
    assert said["motion_telemetry"]["capture_verified"] is False
    # Zero down/drag/up/escape events ever posted by glide!
    assert {ev[0] for ev in isolated_desk.events} == {"move"}
    assert len(rec_file.read_text().splitlines()) == 3


# ---------------------------------------------------------------------------
# R2.6 — Hyprland cmd_windows fallback & Chrome Wayland fast-fail / ozone_x11
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_r2_6_cmd_windows_hyprland_fallback_and_privacy(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    class EmptyDriver:
        async def list_windows(self, _inp: Any) -> Any:
            return SimpleNamespace(windows=[])

        async def shutdown(self) -> None:
            pass

    monkeypatch.setattr("jevdual.effectors.desktop_effector", lambda: EmptyDriver())
    monkeypatch.setattr("jevdual.effectors.cua.list_windows_input", lambda **kw: kw)
    monkeypatch.setattr(sys, "platform", "linux")

    # IPC payload contains BOTH target pid 555 and foreign pid 999 (secret title)
    ipc_clients = json.dumps(
        [
            {
                "address": "0x55a1",
                "stableId": "0x1234",
                "pid": 555,
                "mapped": True,
                "hidden": False,
                "xwayland": False,
                "title": "Mousepad Notes",
                "at": [100, 120],
                "size": [800, 600],
            },
            {
                "address": "0x55a2",
                "stableId": "0x5678",
                "pid": 999,
                "mapped": True,
                "hidden": False,
                "xwayland": False,
                "title": "TOP_SECRET_FOREIGN_WINDOW",
                "at": [0, 0],
                "size": [500, 500],
            },
        ]
    )
    monkeypatch.setattr("jevdual.linux_pointer.hyprland_socket_path", lambda: Path("/tmp/fake-hypr.sock"))
    monkeypatch.setattr("jevdual.linux_pointer.hyprland_ipc_query", lambda *_a, **_kw: ipc_clients)

    rc = await fw_cli.cmd_windows(SimpleNamespace(pid=555))
    raw = capsys.readouterr().out
    assert "TOP_SECRET_FOREIGN_WINDOW" not in raw
    payload = json.loads(raw)
    assert rc == 0
    assert payload["source"] == "hyprland.ipc"
    assert payload["association_verified"] is False
    assert len(payload["windows"]) == 1
    win = payload["windows"][0]
    assert win["pid"] == 555
    assert win["xwayland"] is False
    assert win["bindable"] is False
    assert win["bounds"] == [100.0, 120.0, 800.0, 600.0]

    # When IPC fails, fall back cleanly to no_windows_for_pid with no titles
    def fail_ipc(*_a: Any, **_kw: Any) -> str:
        raise OSError("socket gone")

    monkeypatch.setattr("jevdual.linux_pointer.hyprland_ipc_query", fail_ipc)
    rc_fail = await fw_cli.cmd_windows(SimpleNamespace(pid=555))
    payload_fail = json.loads(capsys.readouterr().out)
    assert rc_fail == 4
    assert payload_fail["error"] == "no_windows_for_pid"
    assert payload_fail["windows"] == []


@pytest.mark.asyncio
async def test_r2_6_chrome_ozone_x11_and_fast_wayland_refusal(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(browser_driver, "chrome_executable", lambda: "/usr/bin/google-chrome")
    # Default _chrome_args has NO --ozone-platform=x11
    default_args = browser_driver._chrome_args("https://example.com")
    assert "--ozone-platform=x11" not in default_args
    # Opt-in ozone_x11 adds --ozone-platform=x11
    x11_args = browser_driver._chrome_args("https://example.com", ozone_x11=True)
    assert "--ozone-platform=x11" in x11_args

    # Fast refusal in bind_footwork_chrome when Hyprland reports mapped native Wayland Chrome
    class FakeDriver:
        def __init__(self) -> None:
            self.shutdown_called = False

        async def list_windows(self, _inp: Any) -> Any:
            return SimpleNamespace(windows=[])

        async def shutdown(self) -> None:
            self.shutdown_called = True

    drv = FakeDriver()
    monkeypatch.setattr("jevdual.effectors.require_available", lambda _k: None)
    monkeypatch.setattr("jevdual.effectors.cua.list_windows_input", lambda **kw: kw)
    monkeypatch.setattr(browser_driver, "_begin_chrome", lambda *_a, **_kw: (777, None))
    monkeypatch.setattr(browser_driver, "_incarnation", lambda _pid: 1234.5)
    monkeypatch.setattr(browser_driver, "chrome_pid", lambda: 777)
    monkeypatch.setattr(browser_driver, "configured_driver", lambda _pid: drv)
    monkeypatch.setattr(browser_driver, "_hyprland_native_wayland_chrome", lambda p: p == 777)

    with pytest.raises(browser_driver.NativeWaylandBrowserWindow) as exc:
        await browser_driver.bind_footwork_chrome("https://example.com")
    assert exc.value.code == "browser_window_native_wayland"
    assert "FOOTWORK_CHROME_OZONE=x11" in str(exc.value)
    assert drv.shutdown_called is True
