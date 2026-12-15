"""Declared capture rate on synthetic platforms, gesture clocks and private take bytes."""
from __future__ import annotations

import asyncio
import json
import sys
from types import SimpleNamespace

import pytest
from jevdual import (
    ax,
    browser_driver,
    browser_target,
    cli,
    coordination,
    drag,
    effectors,
    linux_filmed,
    linux_guards,
    native,
    performance,
    pointer_trace,
    session,
    take_events,
    take_export,
    target_wait,
)
from jevdual.filmed import Filmed, FilmedRefusal
from jevdual.menu import Menu

WINDOW = (0, 0, 800, 600)
CONTENT = (0, 20, 800, 580)
FILMED = ["--mode", "exclusive_desktop", "--pointer-motion", "filmed"]
EFFICIENT = [*FILMED, "--performance-profile", "efficient"]


@pytest.mark.parametrize("route", [[], ["browser"], ["desktop"]])
def test_start_schema_declares_the_rate_and_keeps_all_profiles(route, capsys):
    assert cli.main(["--json", "schema", *route, "start"]) == 0
    data = json.loads(capsys.readouterr().out)["data"]
    option, = (arg for arg in data["arguments"] if arg["name"] == "capture_fps")
    assert option["flags"] == ["--capture-fps"] and not option["required"]
    assert "--pointer-motion filmed" in option["help"] and "--performance-profile" in option["help"]
    assert data["capture_fps"] == {
        "type": "number", "minimum": 12, "maximum": 240, "minimum_frames": 3,
        "requires": {"mode": "exclusive_desktop", "pointer_motion": "filmed",
                     "performance_profile": list(performance.PROFILE_NAMES[1:])},
    }
    assert data["performance_profiles"] == performance.describe()


@pytest.mark.parametrize("platform", ["darwin", "linux"])
@pytest.mark.parametrize("route", [["desktop"], ["browser"]])
def test_real_start_routes_and_persists_a_fractional_rate(tmp_path, monkeypatch, capsys, platform, route):
    monkeypatch.setattr(session, "sys", SimpleNamespace(platform=platform, stderr=sys.stderr))
    monkeypatch.setattr(linux_guards, "linux_desktop_aliases", lambda name: ())
    monkeypatch.setattr(effectors, "require_available", lambda *_: None)
    monkeypatch.setattr(native, "require_accessibility", lambda: None)
    monkeypatch.setattr(ax, "window_element", lambda *_: object())
    monkeypatch.setattr(ax, "frame_of", lambda _: ax.Frame(*WINDOW))
    monkeypatch.setattr(ax, "web_area_frame", lambda _: ax.Frame(*CONTENT))
    monkeypatch.setattr(session, "_web_area_when_shown", lambda *_: (ax.Frame(*CONTENT), "", None))
    monkeypatch.setattr(linux_filmed, "resolve_linux_filmed_geometry", lambda *a, **kw:
                        linux_filmed.LinuxFilmedGeometry(WINDOW, CONTENT, "x11_isolated", "fixture"))

    async def observe(**kwargs):
        return native.NativeMenu(Menu("", "", "", (), {}), {}, "snap", 73, 98, "Scratch", True, False, False)

    async def shutdown():
        pass

    async def find_window(*a, **kw):
        return 73, 98, "Fixture"

    bridge = SimpleNamespace(pid=73, window_id=98, tab_id="tab", observe=observe)
    driver = SimpleNamespace(shutdown=shutdown)

    async def bind(url, *, policy, page_accessibility):
        assert page_accessibility and url is None
        return driver, bridge

    async def resolve(pid, **kwargs):
        return {"pid": pid}, {}

    monkeypatch.setattr(effectors, "desktop_effector", lambda: driver)
    monkeypatch.setattr(native, "find_window", find_window)
    monkeypatch.setattr(session, "_native_bridge", lambda *a, **kw: bridge)
    monkeypatch.setattr(browser_driver, "bind_footwork_chrome", bind)
    monkeypatch.setattr(browser_target, "resolve", resolve)
    app = ["--app", "Scratch"] if route == ["desktop"] else []
    code = cli.main(["--json", *route, "start", "Film", *app, "--session", str(tmp_path),
                     *EFFICIENT, "--capture-fps", "29.97", "--rest", "40,50"])
    result = json.loads(capsys.readouterr().out)
    assert code == 0, result
    state = session.SessionState.load(tmp_path)
    assert state.filmed == result["data"]["filmed"]
    assert state.coordination_token and state.posture == "exclusive_desktop"
    restored = Filmed.from_record(state.filmed)
    assert (restored.linux_scene is not None) == (platform == "linux")
    assert restored.rest == (40, 70)
    assert restored.capture_fps == 29.97 and restored.dwell_s == 3 / 29.97
    assert restored.performance() == performance.resolve("efficient")
    reservation, = coordination.Coordinator().status()["reservations"]
    assert reservation["token"] == state.coordination_token and "desktop" in reservation["resources"]


@pytest.mark.parametrize("extra", [
    *[[*EFFICIENT, "--capture-fps", rate] for rate in ("nan", "inf", "-inf", "0", "-1", "11.999",
                                                        "240.001", "1e300", "nope")],
    ["--capture-fps", "30"],
    ["--pointer-motion", "off", "--performance-profile", "efficient", "--capture-fps", "30"],
    [*FILMED, "--capture-fps", "30"],
    [*FILMED, "--performance-profile", "legacy", "--capture-fps", "30"],
    [*FILMED, "--performance-profile", "made-up", "--capture-fps", "30"],
    ["--pointer-motion", "filmed", "--performance-profile", "efficient", "--capture-fps", "30"],
])
@pytest.mark.parametrize("route", [["--app", "Scratch"], ["--browser"]])
def test_invalid_start_refuses_before_claim_or_replacement(extra, route, tmp_path, monkeypatch, capsys):
    def unexpected(*a, **kw):
        pytest.fail("invalid rate or combination reached acquisition")

    monkeypatch.setattr(coordination.Coordinator, "claim", unexpected)
    monkeypatch.setattr(session, "_start_new", unexpected)
    monkeypatch.setattr(session, "_retire_holder", unexpected)
    prior = tmp_path / "session.json"
    prior.write_text('{"task":"original"}')
    assert cli.main(["--json", "start", "New", "--session", str(tmp_path), *route, *extra]) == 2
    result = json.loads(capsys.readouterr().out)
    assert result["error"] and not result["command_completed"]
    assert prior.read_text() == '{"task":"original"}'


@pytest.mark.parametrize("rate,profile", [(float("nan"), "efficient"), (29.97, "legacy"), (30, None)])
async def test_direct_browser_start_refuses_before_binding(rate, profile, tmp_path, monkeypatch):
    monkeypatch.setattr(browser_driver, "bind_footwork_chrome", lambda *a, **kw: pytest.fail("bound Chrome"))
    args = SimpleNamespace(mode="exclusive_desktop", url=None, pointer_motion="filmed",
                           capture_fps=rate, performance_profile=profile)
    assert await session._start_browser(args, tmp_path) == 2


def test_existing_positional_fields_including_the_linux_scene_keep_their_slots():
    fields = Filmed(WINDOW, CONTENT, linux_scene={"basis": "fixture"}).to_record()
    assert Filmed(*fields.values()).to_record() == fields


@pytest.fixture
def desk(monkeypatch):
    """Run the real approach, ledger and trace against a poster and both simulated clocks."""
    from jevdual import platform_identity

    pytest.importorskip("cua_driver")  # the offline trajectory planner

    class Desk:
        at = (100.0, 100.0)
        t = 1.0

        def __init__(self):
            self.sleeps = []

        def move(self, x, y):
            self.at = (x, y)

        def location(self):
            return self.at

        def foreign_input(self):
            return None

        def now(self):
            return self.t

        def sleep_until(self, deadline):
            self.sleeps.append(deadline - self.t)
            self.t = max(self.t, deadline + 0.004)

        def ns(self):
            return round(self.t * 1e9)

    device = Desk()
    monkeypatch.setattr(drag, "default_poster", lambda: device)
    monkeypatch.setattr(drag, "MonotonicClock", lambda: device)
    monkeypatch.setattr(pointer_trace, "display_geometry", lambda: [
        {"id": 1, "bounds": list(WINDOW), "backing_scale": 1.0}
    ])
    monkeypatch.setattr(platform_identity, "boot_identity", lambda: "fixture")
    for module in (pointer_trace, take_events):
        monkeypatch.setattr(module, "uptime_raw_ns", device.ns)
    return device


@pytest.mark.parametrize("name,rate,base,expected", [
    ("efficient", 12, 0.06, 0.25), ("efficient", 29.97, 0.06, 3 / 29.97),
    ("efficient", 30.0, 0.06, 0.1), ("efficient", 50.0, 0.06, 0.06),
    ("efficient", 240, 0.06, 0.06), ("natural", 30, 0.18, 0.18),
    ("presenter", 12, 0.45, 0.45), ("precise", 12, 0.25, 0.25),
    ("reduced-motion", 15, 0.12, 0.2),
])
async def test_real_approach_respects_the_profile_floor_and_measures_elapsed_time(
    name, rate, base, expected, desk, tmp_path,
):
    path = tmp_path / "trace"
    film = Filmed(WINDOW, CONTENT, trace_path=str(path))
    profile = film.configure_profile(name, capture_fps=rate)
    restored = Filmed.from_record(json.loads(json.dumps(film.to_record())))
    assert restored.performance() is profile and profile.dwell_s == base
    assert restored.dwell_s == expected
    assert (restored.arcs, restored.timing, restored.type_delay_ms) == (
        profile.arcs, profile.timing, profile.type_delay_ms,
    )
    rec = await restored.approach((280, 180, 40, 40), "test")
    assert desk.sleeps[-1] == pytest.approx(expected)
    assert rec["posted"] > 0 and rec["dwell"] == {
        "planned_s": expected, "actual_s": pytest.approx(expected + 0.004),
        "capture_fps": rate, "base_dwell_s": base, "minimum_frames": 3,
    }
    assert json.loads(path.read_text())["dwell"] == rec["dwell"]


async def test_parking_and_interrupted_approaches_do_not_acquire_a_capture_dwell(desk, tmp_path):
    path = tmp_path / "trace"
    film = Filmed(WINDOW, CONTENT, trace_path=str(path))
    film.configure_profile("efficient", capture_fps=12)
    park = await film.park((200, 200))
    assert park["dwell"] == {"planned_s": 0.06, "actual_s": pytest.approx(0.064)}
    desk.foreign_input = lambda: "test"
    with pytest.raises(FilmedRefusal, match="pointer_contended"):
        await film.approach((380, 180, 40, 40), "test")
    assert film.take_ended and "dwell" not in film.gestures[-1]
    assert "dwell" not in json.loads(path.read_text().splitlines()[-1])


@pytest.mark.parametrize("name", [None, "legacy", "efficient", "natural"])
async def test_omission_keeps_the_original_record_and_clears_a_previous_declaration(name, desk):
    film = Filmed(WINDOW, CONTENT)
    film.configure_profile("efficient", capture_fps=12)
    film.configure_profile(name)
    ordinary = Filmed(WINDOW, CONTENT)
    ordinary.configure_profile(name)
    assert film.to_record() == ordinary.to_record()
    assert "capture_fps" not in film.to_record()
    rec = await film.approach((280, 180, 40, 40), "test")
    assert rec["dwell"] == {"planned_s": performance.resolve(name).dwell_s,
                            "actual_s": pytest.approx(performance.resolve(name).dwell_s + 0.004)}


@pytest.mark.parametrize("hold,expected", [(None, 0.2), (0, None), (67, 0.067), (500, 0.5)])
async def test_result_holds_and_other_pacing_are_independent(hold, expected, monkeypatch):
    waits = []

    async def sleep(seconds):
        waits.append(seconds)

    monkeypatch.setattr(asyncio, "sleep", sleep)
    film = Filmed(WINDOW, CONTENT)
    original = film.configure_profile("efficient")
    film.configure_profile("efficient", capture_fps=12)
    assert film.performance() is original and film.dwell_s == 0.25
    await target_wait.Outcome("result", observed_ns=1).hold(SimpleNamespace(hold_ms=hold), film)
    assert waits == ([] if expected is None else [expected])


@pytest.mark.parametrize("rate", [True, False, "30", [], {}, float("nan"), float("inf"), 10**400,
                                  -1, 0, 11.999, 240.001])
def test_invalid_configuration_and_reload_refuse_without_mutation(rate, tmp_path):
    film = Filmed(WINDOW, CONTENT)
    film.configure_profile("natural", capture_fps=30)
    original = film.to_record()
    with pytest.raises(ValueError, match="capture-fps"):
        film.configure_profile("efficient", capture_fps=rate)
    assert film.to_record() == original
    edited = {**original, "capture_fps": rate}
    with pytest.raises(ValueError, match="capture-fps"):
        Filmed.from_record(edited)
    session.SessionState(str(tmp_path), "Scratch", 1, 2, "Film", filmed=edited).save()
    with pytest.raises(ValueError, match="capture-fps"):
        session.SessionState.load(tmp_path)


@pytest.mark.parametrize("change", [
    {"profile": "legacy"}, {"profile": None}, {"profile": "unknown"}, {"profile": "natural"},
    {"dwell_s": 0.06}, {"dwell_s": "0.1"}, {"capture_fps": 60}, {"capture_fps": None},
])
def test_reload_rejects_inconsistent_rate_profile_and_effective_dwell(change):
    film = Filmed(WINDOW, CONTENT)
    film.configure_profile("efficient", capture_fps=30)
    with pytest.raises(ValueError, match="capture-fps"):
        Filmed.from_record({**film.to_record(), **change})


@pytest.mark.parametrize("change", [
    {"profile": "natural"}, {"timing": "STEADY"}, {"arcs": [0.0]},
    {"arcs": [0.1, 0.05, False]}, {"type_delay_ms": 65}, {"type_delay_ms": 25.0},
])
def test_profile_edits_cannot_hide_behind_a_shared_dwell_minimum(change):
    film = Filmed(WINDOW, CONTENT)
    film.configure_profile("efficient", capture_fps=12)
    assert film.dwell_s == 0.25
    with pytest.raises(ValueError, match="capture-fps"):
        Filmed.from_record({**film.to_record(), **change})


@pytest.mark.parametrize("name", [None, "", "legacy", " LEGACY "])
def test_programmatic_legacy_rate_is_invalid(name):
    film = Filmed(WINDOW, CONTENT)
    with pytest.raises(ValueError, match="performance-profile"):
        film.configure_profile(name, capture_fps=30)
    assert film.to_record() == Filmed(WINDOW, CONTENT).to_record()


@pytest.fixture
def recorded(tmp_path, desk):
    from tests.test_take_export import recorder, rows

    root = tmp_path / "work"
    root.mkdir()
    trace = root / "pointer-gestures.jsonl"
    film = Filmed(WINDOW, CONTENT, trace_path=str(trace))
    film.configure_profile("efficient", capture_fps=30.0)
    state = session.SessionState(str(root), "Scratch", 1, 2, "Film", filmed=film.to_record())
    state.log({"kind": "start", "task": "PRIVATE_LABEL"})
    take_events.begin(state)
    with take_events.action(root, vars(state), "point"):
        moved = asyncio.run(film.approach((280, 180, 40, 40), "PRIVATE_LABEL"))
    slept = desk.sleeps.copy()
    with take_events.action(root, vars(state), "point"):
        still = asyncio.run(film.approach((280.5, 180, 40, 40), "PRIVATE_LABEL"))
    assert desk.sleeps == slept and still["samples"] == 0 and "dwell" not in still
    state.filmed = film.to_record()
    take_events.end(state)
    events = rows(root / take_events.NAME)
    assert [(r["what"], r["gesture_id"]) for r in events if "gesture_id" in r] == [
        ("pointer_arrived", moved["gesture_id"]), ("gesture_unassessed", still["gesture_id"]),
    ]
    return state, recorder(tmp_path, state), trace, rows(trace)


def test_private_export_keeps_only_declared_numeric_metadata_and_no_stationary_dwell(recorded, tmp_path):
    from tests.test_take_export import rows, sha

    state, args, trace, gestures = recorded
    gestures[0]["dwell"]["comment"] = "PRIVATE_LABEL"
    trace.write_text("".join(json.dumps(r) + "\n" for r in gestures))
    result = take_export.export_take(state, args)
    out = tmp_path / "export"
    path = out / "pointer-gestures.jsonl"
    first, still = rows(path)
    assert first["dwell"] == state.filmed["gestures"][0]["dwell"]
    assert first["dwell"]["actual_s"] == pytest.approx(0.104)
    assert first["dwell"]["planned_s"] == 0.1
    assert first["dwell"]["minimum_frames"] == 3 and type(first["dwell"]["minimum_frames"]) is int
    assert first["dwell"]["base_dwell_s"] == 0.06 and first["dwell"]["capture_fps"] == 30.0
    assert "dwell" not in still and still["posted_samples"] == []
    assert result["binding"]["gestures_sha256"] == sha(path)
    for name in take_export.FILES:
        assert "PRIVATE_LABEL" not in (out / name).read_text()
        assert (out / name).stat().st_mode & 0o777 == 0o600
        if name != path.name:
            assert "capture_fps" not in (out / name).read_text()


@pytest.mark.parametrize("edit", [
    lambda d: d.update(capture_fps="30"),
    lambda d: d.update(capture_fps=60),
    lambda d: d.update(capture_fps=False),
    lambda d: d.update(capture_fps=10**400),
    lambda d: d.update(base_dwell_s=0.1),
    lambda d: d.update(base_dwell_s="PRIVATE_LABEL"),
    lambda d: d.update(minimum_frames=3.0),
    lambda d: d.update(minimum_frames="3"),
    lambda d: d.update(minimum_frames=True),
    lambda d: d.update(minimum_frames=4),
    lambda d: d.update(planned_s=0.06),
    lambda d: d.update(actual_s=True),
    lambda d: d.update(actual_s=10**400),
    lambda d: d.update(actual_s=-1.0),
    lambda d: d.update(actual_s=None),
    lambda d: d.pop("minimum_frames"),
    lambda d: d.pop("capture_fps"),
    lambda d: d.pop("base_dwell_s"),
    lambda d: d.pop("planned_s"),
    lambda d: d.pop("actual_s"),
    lambda d: d.clear(),
])
def test_edited_dwell_cannot_be_exported(recorded, tmp_path, edit):
    state, args, trace, gestures = recorded
    edit(gestures[0]["dwell"])
    trace.write_text("".join(json.dumps(r) + "\n" for r in gestures))
    with pytest.raises(take_export.ExportRefused, match="dwell") as caught:
        take_export.export_take(state, args)
    assert "PRIVATE_LABEL" not in str(caught.value) and not (tmp_path / "export").exists()


@pytest.mark.parametrize("edit", [
    lambda film, rows: film.pop("capture_fps"),
    lambda film, rows: film.update(capture_fps="30"),
    lambda film, rows: film.update(capture_fps=60, dwell_s=0.06),
    lambda film, rows: rows[0].pop("dwell"),
    lambda film, rows: rows[0]["planning"].update(profile="natural"),
    lambda film, rows: rows[1].update(dwell=rows[0]["dwell"]),
])
def test_export_reconciles_the_session_motion_and_declaration(recorded, tmp_path, edit):
    state, args, trace, gestures = recorded
    edit(state.filmed, gestures)
    trace.write_text("".join(json.dumps(r) + "\n" for r in gestures))
    with pytest.raises(take_export.ExportRefused):
        take_export.export_take(state, args)
    assert not (tmp_path / "export").exists()
