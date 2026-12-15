# ruff: noqa: F811  (a fixture is imported by name)
"""Phase 1 motion: performance profiles, target-aware approaches, protected regions, voluntary parking
and per-gesture records (notebook 2026-12-14-motion-profiles, FWMP1-4).

Every plan here comes from the real pinned CUA planner; the poster and clock are fakes, so nothing
moves a real pointer."""
from __future__ import annotations

import asyncio
import json
import math
import uuid
from dataclasses import replace
from typing import ClassVar

import pytest

pytest.importorskip("cua_driver")

from jevdual import drag, performance, pointer_trace
from jevdual import filmed as filmed_module
from jevdual.filmed import (
    Filmed,
    FilmedRefusal,
    _inside,
    first_crossing,
    grow,
    segment_hits_rect,
)

from tests.test_round2_crosshost_cinema import isolated_desk  # noqa: F401

WINDOW = (0.0, 0.0, 1000.0, 800.0)
ARROW = (0.0, 0.0, 12.0, 18.0)


class Poster:
    events: ClassVar[list[tuple[str, float, float]]] = []
    pointer: ClassVar[tuple[float, float]] = (100.0, 100.0)
    reads: ClassVar[int] = 0

    def move(self, x, y):
        Poster.events.append(("move", x, y))
        Poster.pointer = (x, y)

    def location(self):
        Poster.reads += 1
        return Poster.pointer

    def foreign_input(self):
        return None


class Clock:
    #: extra seconds every sleep overshoots by, so a measured dwell differs from the planned one
    oversleep: ClassVar[float] = 0.0

    def __init__(self) -> None:
        self.t = 0.0

    def now(self):
        return self.t

    def sleep_until(self, t):
        self.t = max(self.t, t + Clock.oversleep)


@pytest.fixture
def desk(monkeypatch):
    Poster.events, Poster.pointer, Poster.reads, Clock.oversleep = [], (100.0, 100.0), 0, 0.0
    monkeypatch.setattr(drag, "QuartzPoster", Poster)
    monkeypatch.setattr(drag, "MonotonicClock", Clock)
    monkeypatch.setattr(pointer_trace, "display_geometry",
                        lambda: [{"id": 1, "bounds": [0, 0, 1000, 800], "backing_scale": 2.0}])
    return Poster


def _pts(plan):
    return [(s.x, s.y) for s in plan.samples]


# ---- profiles -------------------------------------------------------------------------------------


def test_profiles_resolve_and_legacy_is_the_filmed_default():
    assert performance.PROFILE_NAMES[0] == "legacy"
    assert set(performance.PROFILE_NAMES) == {"legacy", "efficient", "natural", "presenter", "precise",
                                              "reduced-motion"}
    legacy, plain = performance.resolve(None), Filmed(WINDOW, WINDOW)
    assert plain.profile == "legacy" and plain.performance() == legacy
    assert (legacy.timing, legacy.arcs, legacy.dwell_s, legacy.type_delay_ms) == (
        plain.timing, plain.arcs, plain.dwell_s, plain.type_delay_ms)
    assert not legacy.target_aware and not legacy.reduced_motion and not legacy.voluntary_park
    assert performance.resolve("Reduced_Motion").name == "reduced-motion"
    with pytest.raises(performance.UnknownProfile) as caught:
        performance.resolve("cinematic")
    assert caught.value.code == "profile_unknown"
    json.dumps(performance.describe())
    for name in performance.PROFILE_NAMES:
        assert performance.resolve(name).timing in drag.TIMING_CHOICES


def test_configure_profile_persists_and_an_old_record_loads_as_legacy():
    take = Filmed(WINDOW, WINDOW, rest=(10.0, 10.0))
    old = take.to_record()
    for key in ("profile", "protected", "cursor_footprint", "rest_candidates"):
        old.pop(key)
    assert Filmed.from_record(json.loads(json.dumps(old))).profile == "legacy"

    profile = take.configure_profile("presenter")
    take.protect((1, 2, 3, 4), (5, 6, 7, 8))
    take.cursor_footprint = ARROW
    take.rest_candidates = ((50.0, 60.0), (70.0, 80.0))
    back = Filmed.from_record(json.loads(json.dumps(take.to_record())))
    assert back.profile == "presenter" and back.performance() == profile
    assert (back.timing, back.dwell_s, back.type_delay_ms) == ("CALM", 0.45, 110)
    assert back.protected == ((1, 2, 3, 4), (5, 6, 7, 8))
    assert back.rest_candidates == ((50.0, 60.0), (70.0, 80.0)) and back.cursor_footprint == ARROW

    with pytest.raises(performance.UnknownProfile):
        back.configure_profile("nope")
    assert back.profile == "presenter"  # a refused name changes nothing
    back.configure_profile(None)
    assert Filmed.from_record(back.to_record()).to_record()["timing"] == Filmed(WINDOW, WINDOW).timing
    with pytest.raises(FilmedRefusal, match="region_invalid"):
        back.protect((0, 0, -1, 5))


# ---- FWMP1: target bounds reach the pinned planner ------------------------------------------------


def test_legacy_admission_is_the_untargeted_plan():
    take = Filmed(WINDOW, WINDOW)
    plan = take.admit((100.0, 100.0), (600.0, 400.0))
    bare = drag.plan_path((100.0, 100.0), (600.0, 400.0), drag.DragSettings(arc_size=0.18), seed="filmed",
                          timing="DELIBERATE")
    assert _pts(plan) == _pts(bare)
    # a target given to a legacy take does not reach the planner
    assert _pts(take.admit((100.0, 100.0), (600.0, 400.0), target=(560, 380, 80, 40))) == _pts(bare)
    assert plan.provenance["target_rect"] is None and plan.provenance["profile"] == "legacy"


@pytest.mark.parametrize("name", ["efficient", "natural", "presenter", "precise"])
def test_target_aware_profiles_plan_with_the_real_bounds_and_end_on_the_hit_point(name):
    take = Filmed(WINDOW, WINDOW)
    take.configure_profile(name)
    frame, end = (560.0, 380.0, 80.0, 40.0), (600.0, 400.0)
    aware = take.admit((100.0, 100.0), end, target=frame)
    profile = take.performance()
    blind = drag.plan_path((100.0, 100.0), end, drag.DragSettings(arc_size=aware.provenance["arc"]),
                           seed="filmed", timing=profile.timing, reduced_motion=profile.reduced_motion)
    assert _pts(aware) != _pts(blind)  # the planner used the bounds
    assert _pts(aware)[-1] == end  # and the hit-tested point is still where it ends
    prov = aware.provenance
    assert prov["target_rect"] == list(frame) and prov["planner_target_known"] is True
    assert prov["timing"] == profile.timing and prov["reduced_motion"] is profile.reduced_motion
    assert prov["planner"] == "cua_driver.plan_cursor_move" and prov["profile"] == name
    assert all(_inside(p, WINDOW, take.margin_pt) for p in _pts(aware)[1:])
    json.dumps(prov)


def test_the_pinned_planner_ignores_the_bounds_on_its_reduced_motion_path():
    """FWMP1 finding: with ``reduced_motion`` the planner takes the target (``target_known``) but plans
    the same path as without it; the bounds are still recorded, and the end is still the hit point."""
    take = Filmed(WINDOW, WINDOW)
    take.configure_profile("reduced-motion")
    frame, end = (560.0, 380.0, 80.0, 40.0), (600.0, 400.0)
    aware = take.admit((100.0, 100.0), end, target=frame)
    blind = drag.plan_path((100.0, 100.0), end, drag.DragSettings(arc_size=0.0), seed="filmed",
                           timing="DELIBERATE", reduced_motion=True)
    assert _pts(aware) == _pts(blind) and _pts(aware)[-1] == end
    assert aware.provenance["target_rect"] == list(frame)
    assert aware.provenance["planner_target_known"] is True


def test_a_target_that_does_not_hold_the_hit_point_is_refused():
    take = Filmed(WINDOW, WINDOW)
    take.configure_profile("natural")
    with pytest.raises(FilmedRefusal) as caught:
        take.admit((100.0, 100.0), (600.0, 400.0), target=(10, 10, 20, 20))
    assert caught.value.code == "target_rect_mismatch"


def test_reduced_motion_is_shorter_than_its_full_motion_twin():
    take = Filmed(WINDOW, WINDOW)
    take.configure_profile("reduced-motion")
    reduced = take.admit((100.0, 100.0), (600.0, 400.0))
    full = drag.plan_path((100.0, 100.0), (600.0, 400.0), drag.DragSettings(arc_size=0.0), seed="filmed",
                          timing="DELIBERATE")
    assert reduced.samples[-1].t < full.samples[-1].t


# ---- FWMP2: protected regions, footprint, segments ------------------------------------------------


@pytest.mark.parametrize(("a", "b", "rect", "hit"), [
    ((0, 0), (10, 10), (4, 4, 2, 2), True),        # through
    ((0, 5), (10, 5), (4, 0, 0.01, 10), True),     # jumps a thin wall between endpoints
    ((0, 0), (10, 0), (0, 1, 10, 1), False),       # parallel, outside
    ((0, 1), (10, 1), (0, 1, 10, 1), True),        # on the edge
    ((0, 0), (3, 3), (4, 4, 2, 2), False),         # stops short
    ((5, 5), (5, 5), (4, 4, 2, 2), True),          # a point inside
    ((0, 10), (10, 0), (6, 6, 4, 4), False),       # passes the corner
    ((0, 10), (10, 0), (5, 5, 4, 4), True),        # grazes the corner
])
def test_segment_rect_predicate(a, b, rect, hit):
    assert segment_hits_rect(a, b, rect) is hit
    assert segment_hits_rect(b, a, rect) is hit


def test_grow_is_the_minkowski_sum_of_the_cursor_box():
    region = (100.0, 100.0, 10.0, 10.0)
    grown = grow(region, ARROW)
    # the cursor image at hotspot p covers [p, p + (12, 18)]
    assert _inside((100.0 - 12.0, 100.0 - 18.0), grown) and _inside((110.0, 110.0), grown)
    assert not _inside((87.0, 100.0), grown) and not _inside((111.0, 100.0), grown)
    assert grow(region, None) == region


def _widest_step(plan):
    pts = _pts(plan)
    i = max(range(len(pts) - 1), key=lambda k: math.dist(pts[k], pts[k + 1]))
    return pts[i], pts[i + 1]


def test_a_thin_region_between_samples_is_refused_where_the_sample_check_admits_it():
    start, end = (100.0, 300.0), (800.0, 320.0)
    a, b = _widest_step(Filmed(WINDOW, WINDOW).admit(start, end))
    assert math.dist(a, b) > 2
    wall = ((a[0] + b[0]) / 2, 0.0, 0.01, 800.0)  # a vertical wall every left-to-right path crosses
    legacy = Filmed(WINDOW, WINDOW, keep_out=wall)
    assert legacy.admit(start, end)  # samples only: the step jumps it
    strict = Filmed(WINDOW, WINDOW)
    strict.protect((900.0, 700.0, 10.0, 10.0), wall)
    with pytest.raises(FilmedRefusal) as caught:
        strict.admit(start, end)
    assert caught.value.code == "path_crosses_protected" and "region 1" in caught.value.reason


def test_the_cursor_footprint_reaches_a_region_the_hotspot_misses():
    start, end = (100.0, 300.0), (600.0, 300.0)
    straight = Filmed(WINDOW, WINDOW, arcs=(0.0,))
    lowest = max(y for _, y in _pts(straight.admit(start, end)))
    beside = (330.0, lowest + 6.0, 40.0, 5.0)  # under the path: the hotspot misses, the arrow's tail does not
    straight.protect(beside)
    assert first_crossing(_pts(straight.admit(start, end)), [beside]) is None
    straight.cursor_footprint = ARROW
    with pytest.raises(FilmedRefusal) as caught:
        straight.admit(start, end)
    assert caught.value.code == "path_crosses_protected"
    # resting next to a region: the hotspot is outside, the image is not
    rest = Filmed(WINDOW, WINDOW, cursor_footprint=ARROW)
    rest.protect((605.0, 305.0, 20.0, 20.0))
    with pytest.raises(FilmedRefusal) as caught:
        rest.admit(start, end)
    assert caught.value.code == "footprint_covers_protected"
    inside = Filmed(WINDOW, WINDOW)
    inside.protect((590.0, 290.0, 20.0, 20.0))
    with pytest.raises(FilmedRefusal) as caught:
        inside.admit(start, end)
    assert caught.value.code == "target_in_protected"


def _old_admit(take, start, end):
    """The admission as it was before FWMP2 (keep-out sample check only)."""
    if take.keep_out is not None and _inside(end, take.keep_out):
        return "target_in_keepout"
    if not _inside(end, take.window, take.margin_pt):
        return "target_outside_window"
    why = ""
    for arc in drag.mirrored_arcs(take.arcs):
        plan = drag.plan_path(start, end, drag.DragSettings(arc_size=arc), seed="filmed", timing=take.timing)
        pts = _pts(plan)
        outside = [p for p in pts[1:] if not _inside(p, take.window, take.margin_pt)]
        crossing = [p for p in pts if take.keep_out is not None and _inside(p, take.keep_out)]
        if not outside and not crossing:
            return pts
        why = "keep-out" if not outside else "window"
    return "path_crosses_keepout" if why == "keep-out" else "path_outside_window"


def test_legacy_keep_out_admissions_are_unchanged():
    keep = (450.0, 250.0, 100.0, 100.0)
    pairs = [((x0, y0), (x1, y1)) for x0, y0 in ((50.0, 50.0), (900.0, 700.0), (500.0, 20.0), (20.0, 400.0))
             for x1, y1 in ((950.0, 750.0), (500.0, 300.0), (300.0, 300.0), (700.0, 300.0), (500.0, 780.0))]
    for start, end in pairs:
        take = Filmed(WINDOW, WINDOW, keep_out=keep)
        expected = _old_admit(take, start, end)
        try:
            got = _pts(take.admit(start, end))
        except FilmedRefusal as refusal:
            got = refusal.code
        assert got == expected, (start, end)


def test_off_legacy_the_keep_out_is_checked_by_segment_too():
    start, end = (100.0, 300.0), (800.0, 320.0)
    a, b = _widest_step(Filmed(WINDOW, WINDOW).admit(start, end))
    wall = ((a[0] + b[0]) / 2, 0.0, 0.01, 800.0)
    take = Filmed(WINDOW, WINDOW, keep_out=wall)
    take.configure_profile("natural")
    with pytest.raises(FilmedRefusal) as caught:
        take.admit(start, end)
    assert caught.value.code in ("path_crosses_protected", "path_crosses_keepout")


# ---- FWMP3: voluntary parking ---------------------------------------------------------------------


def _parking_take(here):
    take = Filmed(WINDOW, WINDOW, cursor_footprint=ARROW, last_pointer=here)
    take.configure_profile("presenter")
    Poster.pointer = here
    return take


def test_a_voluntary_park_chooses_the_nearest_clear_candidate(desk):
    here = (400.0, 300.0)
    take = _parking_take(here)
    result = (380.0, 290.0, 60.0, 30.0)
    take.protect((480.0, 380.0, 40.0, 40.0))
    covered, protected, clear = (415.0, 310.0), (495.0, 395.0), (300.0, 420.0)
    decision = asyncio.run(take.voluntary_park(result, candidates=[clear, protected, covered]))
    json.dumps(decision)
    assert decision["moved"] is True and decision["to"] == list(clear)
    assert {tuple(r["to"]): r["why"] for r in decision["rejected"]} == {
        covered: "covers_result", protected: "covers_protected"}
    assert Poster.events[-1] == ("move", *clear)
    grown = grow(result, ARROW)
    moves = [(x, y) for _, x, y in Poster.events]
    left = next(i for i, p in enumerate(moves) if not _inside(p, grown))
    assert first_crossing(moves[left:], [grown]) is None
    assert uuid.UUID(decision["gesture_id"]).version == 4
    assert take.gestures[-1]["label"] == "voluntary" and take.last_pointer == clear


def test_a_path_that_comes_back_over_the_result_is_refused(desk):
    here = (110.0, 300.0)
    take = _parking_take(here)
    band = (100.0, 295.0, 800.0, 10.0)
    decision = asyncio.run(take.voluntary_park(band, candidates=[(850.0, 310.0), (850.0, 250.0)]))
    assert decision["rejected"] == [{"to": [850.0, 310.0], "why": "path_reenters_result"}]
    assert decision["moved"] is True and decision["to"] == [850.0, 250.0]


def test_hover_dependency_and_disabled_profiles_never_move(desk):
    here = (400.0, 300.0)
    take = _parking_take(here)
    result = (380.0, 290.0, 60.0, 30.0)
    hover = asyncio.run(take.voluntary_park(result, hover_dependent=True, candidates=[(100.0, 600.0)]))
    assert hover["reason"] == "hover_dependency" and hover["moved"] is False
    assert Poster.events == [] and Poster.reads == 0  # not even read
    legacy = Filmed(WINDOW, WINDOW, last_pointer=here, rest=(100.0, 600.0))
    assert asyncio.run(legacy.voluntary_park(result))["reason"] == "profile_disabled"
    assert Poster.events == [] and Poster.reads == 0
    forced = asyncio.run(legacy.voluntary_park(result, force=True))
    assert forced["moved"] is True and Poster.events[-1] == ("move", 100.0, 600.0)


def test_parking_with_nothing_to_do_or_nowhere_to_go_moves_nothing(desk):
    here = (400.0, 300.0)
    take = _parking_take(here)
    assert asyncio.run(take.voluntary_park((700.0, 600.0, 20.0, 20.0), candidates=[(10.0, 10.0)]))["reason"] \
        == "result_clear"
    assert asyncio.run(take.voluntary_park((380.0, 290.0, 60.0, 30.0)))["reason"] == "no_rest_candidates"
    nowhere = asyncio.run(take.voluntary_park((380.0, 290.0, 60.0, 30.0), candidates=[(405.0, 305.0), (2.0, 2.0)]))
    assert nowhere["reason"] == "no_admissible_rest" and len(nowhere["rejected"]) == 2
    assert asyncio.run(take.voluntary_park(None))["reason"] == "no_result_rect"
    assert Poster.events == []


def test_a_pointer_moved_by_someone_else_still_ends_the_take_on_a_voluntary_park(desk):
    take = _parking_take((400.0, 300.0))
    Poster.pointer = (420.0, 310.0)
    with pytest.raises(FilmedRefusal, match="pointer_moved_idle"):
        asyncio.run(take.voluntary_park((380.0, 290.0, 60.0, 30.0), candidates=[(100.0, 600.0)]))
    assert take.take_ended == "pointer_moved_idle" and Poster.events == []


# ---- FWMP4: gesture records -----------------------------------------------------------------------


def _rows(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_each_gesture_has_its_own_id_planning_and_measured_dwell(desk, tmp_path):
    trace = tmp_path / "pointer-gestures.jsonl"
    take = Filmed(WINDOW, WINDOW, trace_path=str(trace), last_pointer=(100.0, 100.0))
    take.configure_profile("natural")
    Clock.oversleep = 0.004
    first = asyncio.run(take.approach((560.0, 380.0, 80.0, 40.0), "first"))
    second = asyncio.run(take.approach((100.0, 600.0, 40.0, 20.0), "second"))
    rows = _rows(trace)
    assert [r["gesture_id"] for r in rows] == [first["gesture_id"], second["gesture_id"]]
    assert len({first["gesture_id"], second["gesture_id"]}) == 2
    assert all(uuid.UUID(r["gesture_id"]).version == 4 for r in rows)
    assert rows[0]["schema"] == "pointer_gesture/1"
    assert rows[0]["planning"]["target_rect"] == [560.0, 380.0, 80.0, 40.0]
    assert first["target_rect"] == [560.0, 380.0, 80.0, 40.0]
    assert first["planning"]["profile"] == "natural"
    assert first["dwell"]["planned_s"] == 0.18
    # the fake clock's last sample sleep and the dwell sleep both overshoot; the dwell measures its own
    assert math.isclose(first["dwell"]["actual_s"], 0.18 + 0.004)
    assert rows[0]["dwell"] == first["dwell"]
    json.dumps(take.to_record())


def test_motion_telemetry_keys_are_the_same_with_and_without_a_profile(desk, tmp_path):
    keys = []
    for name in (None, "presenter"):
        Poster.pointer = (100.0, 100.0)
        take = Filmed(WINDOW, WINDOW, trace_path=str(tmp_path / f"{name}.jsonl"), last_pointer=(100.0, 100.0))
        if name:
            take.configure_profile(name)
        record = asyncio.run(take.approach((560.0, 380.0, 80.0, 40.0), "x"))
        keys.append(sorted(record["motion_telemetry"]))
        keys.append(sorted(record["motion_telemetry"]["gates_v1"]))
    assert keys[0] == keys[2] and keys[1] == keys[3]


def test_place_and_zero_moves_carry_a_gesture_id(desk, tmp_path):
    trace = tmp_path / "pointer-gestures.jsonl"
    take = Filmed(WINDOW, WINDOW, trace_path=str(trace), rest=(200.0, 200.0))
    placed = take.place()
    still = asyncio.run(take.park())
    rows = _rows(trace)
    assert [r["gesture_id"] for r in rows] == [placed["gesture_id"], still["gesture_id"]]
    assert still["samples"] == 0


def test_a_hand_built_plan_has_no_planning_and_still_plays(desk, tmp_path, monkeypatch):
    plan = drag.DragPlan((100.0, 100.0), (124.0, 100.0),
                         tuple(drag.Sample(i / 120, 100.0 + i, 100.0) for i in range(25)), "t", 1)
    monkeypatch.setattr(filmed_module.Filmed, "admit", lambda *args: plan)
    take = Filmed(WINDOW, WINDOW, trace_path=str(tmp_path / "t.jsonl"))
    record = asyncio.run(take.park((124.0, 100.0)))
    assert "planning" not in record and record["outcome"] == "arrived"
    assert "planning" not in _rows(tmp_path / "t.jsonl")[0]
    assert replace(plan).provenance is None



def test_glide_legs_carry_gesture_ids_planning_and_measured_dwell(isolated_desk, tmp_path, capsys):
    from jevdual import glide as fw_glide

    rec = tmp_path / "glide.jsonl"
    rc = asyncio.run(fw_glide.cmd_glide(fw_glide.arguments(
        "300", "300", "700", "400", "--mode", "exclusive_desktop", "--app", "Canvas App",
        "--dwell", "0.05", "--record", str(rec))))
    said = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert rc == 0, said
    ids = [leg["gesture_id"] for leg in said["legs"]]
    assert len(set(ids)) == 2 and [r["gesture_id"] for r in _rows(rec)] == ids
    assert all(leg["planning"]["planner"] == "cua_driver.plan_cursor_move" for leg in said["legs"])
    assert all(leg["dwell"]["planned_s"] == 0.05 and math.isclose(leg["dwell"]["actual_s"], 0.05) for leg in said["legs"])


@pytest.mark.parametrize("profile", performance.PROFILE_NAMES)
def test_start_schema_describes_the_actual_wheel_and_phrase_plans(profile):
    from jevdual import agent_cli, filmed_scroll, typed_input

    settings = agent_cli._schema(["start"])["performance_profiles"][profile]
    assert settings == performance.resolve(profile).to_record()
    assert settings == json.loads(json.dumps(settings))
    wheel = settings["scroll"]
    pace = settings["typing"]
    if profile == "legacy":
        assert wheel is None and pace is None
        assert profile not in filmed_scroll._PROFILES and profile not in typed_input.PROFILES
        return
    deltas = wheel["weights"]
    assert filmed_scroll._steps(profile, sum(deltas)) == deltas
    assert wheel["interval_s"] == filmed_scroll._PROFILES[profile][1]
    assert wheel["interval_s"] > 0 and "settle_s" not in wheel and "step_px" not in wheel
    cycle = pace["sizes"]
    sample = "A" * (2 * sum(cycle)) + " word. Next\nAnd"
    plan = typed_input.plan_typing(sample, profile)
    assert [len(b.text) for b in plan[:len(cycle)]] == cycle
    assert plan[0].pause_ms == 0
    for burst in plan[1:]:
        assert burst.pause_ms == pace[burst.boundary + "_ms"]
    assert {b.boundary for b in plan} >= {"start", "within", "word", "phrase", "line"}


@pytest.mark.parametrize("delta", [0.0, 0.125, 0.999])
def test_stationary_guard_records_the_actual_point_without_a_trajectory(desk, tmp_path, delta):
    trace = tmp_path / "gestures.jsonl"
    take = Filmed(WINDOW, WINDOW, trace_path=str(trace))
    take.configure_profile("natural")
    frame = (75.0 + delta, 90.0, 50.0, 20.0)
    record = asyncio.run(take.approach(frame, "field"))
    assert not desk.events and record["samples"] == 0
    assert take.last_pointer == desk.pointer
    row, = _rows(trace)
    assert row["target_rect"] == list(frame)
    assert row["final_location"] == list(desk.pointer)
    assert row["posted_samples"] == [] and "planning" not in row
    assert not take.stationary(desk.pointer, (101, 100), target=frame)


@pytest.mark.parametrize(("defect", "refusal"), [
    ("target", "target_rect_mismatch"), ("window", "target_outside_window"),
    ("keep", "target_in_keepout"), ("footprint", "footprint_covers_protected"),
    ("measured", "target_in_protected"), ("continuity", "pointer_moved_idle"),
])
def test_stationary_guard_uses_both_measured_and_requested_positions(desk, defect, refusal):
    take = Filmed(WINDOW, WINDOW)
    take.configure_profile("natural")
    frame = (90.5, 90.0, 20.0, 20.0)
    if defect == "target":
        frame = (100.25, 90.0, 0.5, 20.0)
    elif defect == "window":
        take.window = (96.25, 50.0, 600.0, 600.0)
    elif defect == "keep":
        take.keep_out = (100.4, 99.0, 0.2, 2.0)
    elif defect == "footprint":
        take.cursor_footprint = ARROW
        take.protect((112.25, 105.0, 1.0, 2.0))
    elif defect == "measured":
        take.protect((99.9, 99.0, 0.2, 2.0))
    else:
        take.last_pointer = (300, 300)
    with pytest.raises(FilmedRefusal, match=refusal):
        asyncio.run(take.approach(frame, "field"))
    assert not desk.events and not take.gestures


def test_a_stationary_rest_cannot_claim_to_have_cleared_the_result(desk):
    take = _parking_take((100.0, 100.0))
    decision = asyncio.run(take.voluntary_park((90.0, 90.0, 10.0, 20.0), candidates=[(100.5, 100.0)]))
    assert not decision["moved"] and not desk.events
    assert decision["rejected"][0]["why"] == "covers_result"
