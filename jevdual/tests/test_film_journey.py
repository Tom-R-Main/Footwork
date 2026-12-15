"""No network, desktop or browser. Exercise the actual Footwork CLI on the simulated held target."""

from __future__ import annotations

import contextlib
import copy
import json
import os
import threading
from types import SimpleNamespace

import pytest
from jevdual import browser_driver as driver
from jevdual import performance, pointer_trace, take_events

from evals.film_battery import catalog, oracle
from evals.film_battery.server import Attempt
from evals.film_recorder import RecordingRefused
from evals.film_take import Refused, host, journey, workflow
from evals.film_take import __main__ as main
from tests.test_film_take import SENTINEL, Page, approach, read, rehearsal_world


class Visit(Page):
    """Emit the page's own event stream. The Save response precedes rendering the new row."""

    def __init__(self, root, app, w):
        self.lock = threading.Lock()
        self.current = Attempt(root, catalog.describe("panel_filter", journey=True), app, None)
        self.world = w
        self.view = "overview"
        self.panel = 0
        self.selected = "All"
        self.fields = {"Name": "", "City": ""}
        self.focus = None
        self.saved = False
        self.send("ready")
        self.send("sample")

    def send(self, kind, value=None):
        targets = ["Orders", "Projects"]
        result = "12 orders · 4 open · 8 closed"
        data = {"orders": 12}
        if self.view == "orders":
            targets += ["Open", "Filters", "Closed" if self.panel >= 300 else "All orders"]
            rows = oracle._rows(self.selected)
            selected = self.selected != "All"
            result = "8 closed orders" if selected else "12 orders"
            data = {
                "filter": self.selected, "rows": rows, "panel": self.panel,
                "selection": {"name": self.selected, "visible": True} if selected else None,
                "headerY": 20 if self.world.fault == "sticky" and self.panel else 10,
                "closedY": 542 - self.panel, "fold": 300,
            }
        if self.view == "projects":
            targets += ["Name", "City", "Save"]
            result = "Atlas · Lima" if self.saved else ""
            data = {"name": self.fields["Name"], "city": self.fields["City"],
                    "rows": [oracle.PROJECT] if self.saved else []}
        screen = {
            "app": self.current.app, "view": self.view, "active": True, "viewport": [1200, 800, 2],
            "page": 0, "targets": {label: {"visible": True} for label in targets},
            "visible": bool(result), "result": result, "data": data,
        }
        sequence = self.current.sequence + 1
        self.current.accept({
            "seq": sequence, "ms": sequence, "screen": copy.deepcopy(screen),
            "kind": kind, "value": copy.deepcopy(value),
        })

    def observation(self):
        w = self.world
        w.snapshots += 1
        self.send("sample")
        snapshot = f"snap-{w.snapshots}"
        labels = list(self.current.after["targets"])
        if w.fault == "duplicate-field" and self.view == "projects" and w.current_command == "look":
            labels.append("Name")
        refs = []
        for n, label in enumerate(labels, 1):
            field = label in self.fields
            refs.append({
                "ref": f"{snapshot}:{n}", "role": "textbox" if field else "button",
                "name": label, "actions": ["type" if field else "click"],
                "backend_node_id": n + 100, "value": self.fields.get(label),
                "states": {"focused": self.focus == label} if field else {
                    "pressed": str(self.selected == label).lower(),
                },
            })
        if w.fault in ("no-backend", "moved-ref") or (w.fault == "lost-id" and self.focus):
            for ref in refs:
                del ref["backend_node_id"]
                if w.fault == "moved-ref" and self.focus == "Name" and ref["name"] == "Name":
                    ref["ref"] = f"{snapshot}:73"
        if w.fault == "replaced-field" and self.focus == "Name":
            next(r for r in refs if r["name"] == "Name")["backend_node_id"] = 800
        if w.fault == "same-field" and self.view == "projects":
            for ref in refs:
                if ref["role"] == "textbox":
                    ref["backend_node_id"] = 800
        return driver.menu_from_semantic({
            "page": {"url": self.info()["url"], "title": SENTINEL},
            "snapshot": {"id": snapshot, "complete": True}, "refs": refs,
            "content_refs": [{"role": "statictext", "name": self.current.after["result"]}],
        })

    async def locate(self, bridge, ref):
        label = bridge.last.menu.candidate(int(ref.split(":")[-1])).label
        focused = self.focus == label
        if self.world.fault == "focus-drift" and self.world.current_command == "preflight":
            focused = False
        if self.world.fault == "covered" and label == "Name":
            return None, "covered", {}
        return (60, 70, 100, 45), "", {"focused": focused}

    async def act(self, bridge, view, op, cid, text, **kwargs):
        assert not kwargs.pop('secret', None)
        candidate, _, refused = bridge._validate_target(view, op, cid, **kwargs)
        assert refused is None
        label, fault = candidate.label, self.world.fault
        effect = driver.BrowserEffect(op, cid, label, "confirmed")
        self.world.sent.append((op, label))
        if fault == "stationary" and op == "type":
            # Filmed._move keeps a zero-post record when focus already left the pointer in place.
            at = (150.0, 185.0)
            trace = pointer_trace.GestureTrace(bridge.filmed, "approach", SENTINEL, at, at)
            trace.record["clock_mapping_uncertainty_ns"] = 0
            trace.finish(SimpleNamespace(location=lambda: at), "arrived")
        elif fault != f"missing-{op}-approach":
            approach(bridge.filmed)
        if op == "click" and fault in ("ack", "wide-ack", "false-ack"):
            wide = fault == "wide-ack"
            take_events.active().add(
                "click_returned" if wide else "pressed", pointer_trace.uptime_raw_ns(),
                basis="browser_press_ack", uncertainty_ns=1000 if fault == "ack" else 3_000_000,
            )
        if op == "scroll":
            assert (label, text) == ("All orders", "down 400")
            for self.panel in [100, 220, 400]:
                self.send("panel", self.panel)
            now = pointer_trace.uptime_raw_ns()
            effect.wheel_timeline = {
                "outcome": "complete", "moved_px": 380 if fault == "wrong-distance" else 400,
                "clock": pointer_trace.CLOCK,
                "events": [] if fault == "no-wheel" else [{"t_ns": now, "measured_ns": now}],
            }
        elif op == "type":
            assert self.focus == label and text == oracle.PROJECT[label.lower()]
            take_events.note_burst(0)
            effect.typing = {
                "producer": "footwork.browser.typed_input", "version": 1, "profile": bridge.filmed.profile,
                "operation": "type", "target_id": cid, "planned": 1, "acknowledged": 1, "verified": 1,
                "outcome": "exact", "exact": fault != "inexact",
                "events": [{"index": 0, "status": "verified", "start_ns": 1, "end_ns": 2}],
            }
            for piece in (text[:2], text):
                self.fields[label] = piece
                self.send("input", {"field": label, "text": piece})
            if fault == "second-edit":
                self.send("input", {"field": label, "text": text})
            if fault == "already-focused":
                self.focus = "City"
        elif label in ("Orders", "Projects"):
            self.view = label.lower()
            if fault == "already-focused":
                self.focus = "Name"
            if fault == "prefilled" and label == "Projects":
                self.fields["Name"] = "Earlier"
            self.send("navigate", self.view)
        elif label in self.fields:
            effect.effect = "unverifiable"
            self.focus = label
        elif label == "Closed":
            self.selected = label
            self.send("filter", label)
            if fault == "double":
                self.send("filter", label)
        else:
            assert label == "Save" and op == "click"
            self.send("save-project", oracle.PROJECT)
            if fault == "double-save":
                self.send("save-project", oracle.PROJECT)
            self.saved = True
            if fault == "wrong-save":
                (self.current.workspace.root / "0001.json").write_text("{}")
        self.send("sample")
        self.send("sample")
        return effect


@pytest.fixture
def visit(tmp_path, monkeypatch):
    return rehearsal_visit(tmp_path, monkeypatch)


def rehearsal_visit(tmp_path, monkeypatch):
    w = rehearsal_world(tmp_path, monkeypatch)
    w.sent = []
    w.report = {"cleanup": {}, "cinema": "unassessed"}
    monkeypatch.setattr(journey, "time", workflow.time)

    async def locate(bridge, ref):
        return await w.page.locate(bridge, ref)

    async def act(bridge, *args, **kwargs):
        return await w.page.act(bridge, *args, **kwargs)

    def invoke(env, command, args):
        if command == "start":
            assert args[0] == "Navigate synthetic orders, filter Closed and save one test project"
        code, reply = w.invoke(env, command, args)
        if command == "do" and len(w.sent) == 9 and w.fault == "missing-hold":
            reply["data"]["wait"]["hold_end_ns"] = reply["data"]["wait"]["hold_start_ns"]
        if command == "do" and len(w.sent) == 5 and w.fault == "unknown-dispatch":
            reply["data"]["receipt"]["dispatched"] = None
        if command == "do" and len(w.sent) == 5 and w.fault == "wrong-focus":
            reply["data"]["wait"]["condition"] = "visible"
        if command == "look" and w.page.saved and w.fault == "late-save":
            w.page.send("save-project", oracle.PROJECT)
            w.page.send("sample")
        if command == "take" and args[0] == "end" and w.fault == "replaced-gesture":
            path = w.root / "session" / "pointer-gestures.jsonl"
            records = [json.loads(line) for line in path.read_text().splitlines()]
            records[-1]["action_id"] = records[0]["action_id"]
            path.write_text("".join(json.dumps(r) + "\n" for r in records))
        return code, reply

    monkeypatch.setattr(host, "_invoke", invoke)
    monkeypatch.setattr(driver.BrowserBridge, "_locate", locate)
    monkeypatch.setattr(driver.BrowserBridge, "act", act)

    def run(app="harbor", *, fault=None, profile="natural", starting_mark=False):
        w.root.mkdir(mode=0o700)
        w.fault = fault
        w.page = Visit(w.tmp_path, app, w)
        w.observation = w.page.observation
        options = SimpleNamespace(scenario="panel_filter", app=app, journey=True, profile=profile, helper=w.helper)
        options.starting_mark = starting_mark
        if fault == "descriptor":
            w.page.current.descriptor["actions"][1]["dy"] = 440

        def check():
            if fault == "cancel" and len(w.sent) == 6:
                raise Refused("interrupted")

        previous = os.umask(0o077)
        try:
            with host.owned_browser(w.root, w.report["cleanup"]) as browser:
                browser.journey = True
                journey.perform(options, browser, w.page, w.report, check)
            workflow.export(w.root)
        finally:
            os.umask(previous)
        return w

    w.run = run
    return w


@pytest.mark.parametrize("app", ["harbor", "folio"])
@pytest.mark.parametrize("profile", [p for p in performance.PROFILE_NAMES if p != "legacy"])
def test_registered_journey(visit, app, profile):
    w = visit.run(app, profile=profile)
    assert w.report["fixture_verified"] and w.report["recording_finalized"] and all(w.report["cleanup"].values())
    assert w.report["form_backend_identity"] == "matched"
    assert w.report["scope"] == "engineering-only" and w.report["cinema"] == "unassessed"
    assert SENTINEL not in json.dumps(w.report) and "127.0.0.1" not in json.dumps(w.report)
    assert len(w.sent) == len(w.inputs) == len(w.report["journey_steps"]) == 9
    assert read(w.root / "after.json")["verified"]
    assert (w.root / "export").is_dir()
    assert w.sent == [
        ("click", "Orders"), ("scroll", "All orders"), ("click", "Closed"), ("click", "Projects"),
        ("click", "Name"), ("type", "Name"), ("click", "City"), ("type", "City"), ("click", "Save"),
    ]
    assert w.inputs[1][2:4] == ["down", "400"]
    assert [args[2] for args in w.inputs if args[0] == "type"] == ["Atlas", "Lima"]
    assert all("--ready" in args and "focused" in args for args in w.inputs if args[0] == "type")
    assert w.inputs[-1][w.inputs[-1].index("--hold-ms") + 1] == "500"
    assert len({args[args.index("--snapshot-id") + 1] for args in w.inputs}) == 9
    rows = [json.loads(line) for line in (w.root / "session" / take_events.NAME).read_text().splitlines()]
    ends = [row for row in rows if row["what"] == "action_end"]
    assert len(ends) == len({row["action_id"] for row in ends}) == 9
    assert rows[0]["what"] == "take_start" and rows[-1]["what"] == "take_end"
    assert [s["application_effect"] for s in w.report["journey_steps"]] == [r["application_effect"] for r in ends]
    assert [s["stage"] for s in w.report["journey_steps"] if s.get("focus_observed")] == [
        "focus_Name", "focus_City",
    ]
    assert all(s["dispatched"] is True for s in w.report["journey_steps"])
    for step in w.report["journey_steps"]:
        if step.get("focus_observed"):
            assert step["application_effect"] == "suspected_noop"
        if "click_timing" in step:
            assert step["click_timing"] == "unmeasured"
    assert not any(row["what"] == "pressed" for row in rows)
    assert read(w.root / "after.json")["artifacts"]["records"] == [{"kind": "save-project", **oracle.PROJECT}]


@pytest.mark.parametrize(("fault", "timing"), [("ack", "browser_ack"), ("wide-ack", "return_only")])
def test_separate_acknowledgement_from_contact(visit, fault, timing):
    w = visit.run(fault=fault)
    assert {s["click_timing"] for s in w.report["journey_steps"] if "click_timing" in s} == {timing}


def test_already_focused_preflight_does_not_click(visit):
    w = visit.run(fault="already-focused")
    assert w.sent[4:] == [("type", "Name"), ("type", "City"), ("click", "Save")]
    assert len(w.inputs) == len(w.report["journey_steps"]) == 7


@pytest.mark.parametrize(("fault", "sent"), [
    ("descriptor", 0), ("other-receipt", 1), ("uncertain", 1), ("false-ack", 1),
    ("missing-click-approach", 1), ("missing-scroll-approach", 2), ("no-wheel", 2),
    ("sticky", 2), ("wrong-distance", 2), ("stale", 2), ("double", 3),
    ("missing-readback", 3), ("late-effect", 3), ("prefilled", 4), ("duplicate-field", 4),
    ("covered", 4), ("focus-drift", 5), ("inexact", 6), ("second-edit", 6), ("missing-type-approach", 6),
    ("cancel", 6), ("double-save", 9), ("interrupted", 1), ("missing-hold", 9), ("late-save", 9),
    ("wrong-save", 9), ("replaced-field", 5), ("same-field", 4), ("unknown-dispatch", 5),
    ("wrong-focus", 5), ("replaced-gesture", 9), ("lost-id", 5), ("moved-ref", 5),
])
def test_no_replay_or_export_on_missing_evidence(visit, fault, sent):
    w = visit
    with pytest.raises((Refused, RecordingRefused)):
        w.run(fault=fault)
    assert len(w.inputs) == len(w.sent) == sent
    assert not (w.root / "export").exists() and not w.report.get("fixture_verified")
    assert w.pid is w.live is None and all(w.report["cleanup"].values())
    if not sent:
        assert "start" not in w.events
        return
    assert w.events.count("take begin") == w.events.count("take end") == 1
    assert (w.root / "failure.json").is_file()
    assert "done" not in w.events and SENTINEL not in json.dumps(w.report)


@pytest.mark.parametrize(("choice", "value"), [
    ("journey", False), ("app", "other"), ("scenario", "visible_filter"), ("profile", "legacy"),
])
def test_grant_and_registry_are_exact(visit, choice, value):
    w = visit
    server = Visit(w.tmp_path, "harbor", w)
    options = SimpleNamespace(journey=True, app="harbor", scenario="panel_filter", profile="natural")
    setattr(options, choice, value)
    with pytest.raises(Refused, match="journey_unregistered"):
        journey.perform(options, None, server, {}, lambda: None)
    assert not w.events


def test_catalog_change_prevents_start_even_if_fixture_matches(visit, monkeypatch):
    w = visit
    monkeypatch.setitem(catalog._ACTIONS, "Name", {"op": "type", "text": "Different"})
    server = Visit(w.tmp_path, "harbor", w)
    options = SimpleNamespace(journey=True, app="harbor", scenario="panel_filter", profile="natural")
    with pytest.raises(Refused, match="journey_unregistered"):
        journey.perform(options, None, server, {}, lambda: None)
    assert not w.events


@pytest.mark.parametrize("app", ["harbor", "folio"])
def test_no_backend_ids_does_not_invent_dom_identity(visit, app):
    w = visit.run(app, fault="no-backend")
    assert len(w.sent) == len(w.inputs) == 9
    assert w.report["form_backend_identity"] == "unestablished"
    assert w.report["fixture_verified"] and (w.root / "export").is_dir()


@pytest.mark.parametrize(("app", "fault"), [
    ("harbor", "no-backend"), ("folio", "no-backend"), ("harbor", "lost-id"), ("folio", "leak"),
])
def test_opt_in_wrapper(visit, app, fault, monkeypatch, capsys):
    w = visit
    w.fault = fault

    @contextlib.contextmanager
    def serving(scenario, *, app, journey):
        assert scenario == "panel_filter" and journey is True
        w.page = Visit(w.tmp_path, app, w)
        w.observation = w.page.observation
        try:
            yield w.page
        finally:
            w.events.append("retired")

    monkeypatch.setattr(main, "serving", serving)
    status = main.main([*w.args("panel_filter", app), "--journey"])
    printed = capsys.readouterr()
    report = read(w.root / "report.json")
    success = fault == "no-backend"
    assert report == json.loads(printed.out) and status == (0 if success else 1)
    assert not printed.err and SENTINEL not in printed.out and "127.0.0.1" not in printed.out
    assert w.events.count("notice-start") == w.events.count("notice-done") == w.events.count("start") == 1
    assert w.events[-2:] == ["retired", "notice-done"] and report["returned"] and all(report["cleanup"].values())
    assert report["exported"] is report["fixture_verified"] is success
    assert (w.root / "export").is_dir() is success and report["scope"] == "engineering-only"
    assert report["form_backend_identity"] == "unestablished"
    assert len(w.inputs) == {"no-backend": 9, "leak": 0, "lost-id": 5}[fault]


@pytest.mark.parametrize(("scenario", "profile"), [("visible_filter", "natural"), ("panel_filter", "legacy")])
def test_invalid_wrapper_never_notifies(visit, scenario, profile, capsys):
    w = visit
    with pytest.raises(SystemExit) as refusal:
        main.main([*w.args(scenario, profile=profile), "--journey"])
    assert refusal.value.code == 2 and not w.events and not w.root.exists()
    assert "invalid arguments" in capsys.readouterr().err


def test_stationary_typing_keeps_its_own_record_without_inventing_motion(visit):
    w = visit.run(fault="stationary")
    edits = [s for s in w.report["journey_steps"] if s["stage"] in ("Name", "City")]
    assert [s["arrival"] for s in edits] == ["gesture_unassessed", "gesture_unassessed"]
    assert w.report["fixture_verified"] and (w.root / "export").is_dir()


@pytest.mark.parametrize("fail_at", [None, 1, 2])
def test_journey_starting_mark_is_checked_on_both_sides_of_capture(visit, monkeypatch, fail_at):
    from evals.film_recorder import mark

    w = visit
    checks = []
    expected = (800.0, 600.0)

    def placed(*args):
        w.page.send("sample")
        return expected

    def verify(session, point):
        assert session == w.root / "session" and point == expected
        assert "take begin" not in w.events and "preflight" in w.events
        checks.append("helper-start" in w.events)
        if len(checks) == fail_at:
            raise RecordingRefused("setup_displaced")

    monkeypatch.setattr(mark, "starting_mark", placed)
    monkeypatch.setattr(mark, "verify_mark", verify)
    if fail_at:
        with pytest.raises(RecordingRefused, match="setup_displaced"):
            w.run("folio", starting_mark=True)
        assert not w.inputs and not (w.root / "export").exists()
        assert not (w.root / "capture" / "geometry.json").exists()
    else:
        w.run("folio", starting_mark=True)
        assert w.report["fixture_verified"]
    assert checks == ([False] if fail_at == 1 else [False, True])
    assert all(w.report["cleanup"].values())


@pytest.mark.parametrize("expected", [None, [1], [True, 2], [2, float("nan")], {"x": 1, "y": 2}])
def test_required_mark_missing_or_malformed(expected, tmp_path):
    from evals.film_recorder.mark import verify_mark

    with pytest.raises(RecordingRefused, match="setup_not_fresh"):
        verify_mark(tmp_path, expected)
