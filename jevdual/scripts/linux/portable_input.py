"""Isolated Linux CLI and persistent holder checks. See portable-linux-input-v1.md."""

import json
import math
import os
import platform
import re
import subprocess
import sys
import time
from functools import partial
from importlib.metadata import version
from pathlib import Path

from jevdual import browser_driver, browser_session_holder, coordination, linux_filmed
from jevdual.filmed import Filmed
from jevdual.performance_receipt import exact_bursts
from jevdual.take_events import NAME

from evals.film_battery.server import serving
from scripts.linux.portable_browser import (
    active_window,
    chrome_process,
    failure_code,
    fixture,
    independent_pointer,
    isolated,
    near,
    scene_guard,
    stage,
    start_accessibility,
)
from scripts.linux.portable_desktop import Blocked, command, digest, owned_process, require, until
from scripts.linux.portable_supervisor import FILTER_MODES, FLOW_MODES, RATED_MODES, capture_profile

JOURNEYS = {"journey_harbor": "harbor", "journey_folio": "folio"}
SCENARIOS = ("panel_filter", "multi_field", "panel_row", "caption_check", *JOURNEYS)
FIELD = "Atlas"
ROOT = Path("session")
COMMON = ("accessibility", "start", "holder", "geometry", "initial", "result", "done", "released", "cleanup")
SPECIAL = {"panel_filter": ("wheel", "settled", "selection"), "multi_field": ("focus", "typing")}


SPECIAL["panel_row"] = SPECIAL["panel_filter"]
SPECIAL["caption_check"] = ("caption",)
SPECIAL.update({name: ("journey",) for name in JOURNEYS})


def qualifies(scenario, checks):
    return all(checks.get(k) is True for k in COMMON + SPECIAL[scenario]) and all(
        v is True for v in checks.values()
    )


def journal(filename):
    path = ROOT / filename
    if not path.is_file():
        return []
    require(path.stat().st_size < 4_000_000, "journal_too_large")
    return [json.loads(line) for line in path.read_text().splitlines()]


def _one_shot(words, rec):
    use_stdin = words[0] == "start" and "--url" in words
    command = ["invoke"] if use_stdin else ["--json", *words]
    payload = json.dumps({"command": "start", "args": list(words[1:])}) if use_stdin else None
    proc = subprocess.run(
        [sys.executable, "-m", "jevdual.cli", *command],
        stdin=None if use_stdin else subprocess.DEVNULL, input=payload,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    rec["exit"] = proc.returncode
    try:
        envelope = json.loads(proc.stdout)
    except ValueError as exc:
        diagnostics = proc.stderr[-4096:]
        for name in ("ModuleNotFoundError", "ImportError", "RuntimeError", "TypeError", "ValueError"):
            if name in diagnostics:
                rec["exception"] = name
        raise Blocked("invalid_cli_reply") from exc
    return proc.returncode, envelope


def cli(result, *words, warm=None):
    """Never replay uncertain actions. Only keep bounded status codes, not the CLI envelope."""
    if words[0] in {"do", "done"}:
        words = (*words, "--no-judge")
    rec = {"step": words[1] if words[0] == "do" else words[0]}
    result["calls"].append(rec)
    if warm is None:
        code, envelope = _one_shot(words, rec)
    else:
        # Keep the guest's original one-shot transport, timeouts and arguments even on failure.
        require(words[0] in {"start", "take", "done"}, "bad_boundary")
        code, envelope = warm.invoke(words[0], words[1:], lambda *_: _one_shot(words, rec))
    require(envelope.get("exit_code") == code, "status_mismatch")
    if words[0] == "preflight":
        from jevdual.preflight import HINTS

        outcome = envelope.get("data") or {}
        blocker = (outcome.get("first_blocker") or {}).get("code")
        rec["ready"] = outcome.get("ready") is True and outcome.get("dispatched") is False
        if blocker in HINTS:
            rec["reason"] = blocker
    if code:
        error = (envelope.get("error") or {}).get("code", "")
        if isinstance(error, str) and re.fullmatch("[a-z][a-z0-9_]{1,80}", error):
            rec["code"] = error
        # Static categories only. Messages may contain session values, URLs and environment paths.
        raw = json.dumps(envelope)
        rec["markers"] = [
            name
            for name in (
                "ModuleNotFoundError",
                "ImportError",
                "TypeError",
                "ValueError",
                "RuntimeError",
                "FileNotFoundError",
                "browser holder did not become ready",
                "identity changed",
                "accessibility_unavailable",
                "no on-screen window",
                "browser_window_native_wayland",
                "browser_second_client",
                "browser_client_check_unavailable",
                "holder_request_invalid",
                "ownership_revoked",
                "linux_scene_unavailable",
                "linux_web_area_unavailable",
                "wheel_recipient_unsafe",
                "wheel_motion_unobserved",
                "typing_unverified",
                "scroll_unverified",
                "target_unfocused",
                "coordination_refused",
                "target_not_found",
                "target_ambiguous",
                "target_changed",
                "permission denied",
                "missing dependency",
                "no module named",
                "requires the matching",
            )
            if name.casefold() in raw.casefold()
        ]
    return code


def do(result, *words):
    prior = len(journal("session.jsonl"))
    status = cli(result, "do", *words)
    rows = journal("session.jsonl")[prior:]
    actions = [r for r in rows if r["kind"] == "do"]
    receipts = [r for r in rows if r["kind"] == "receipt"]
    rec = result["calls"][-1]
    rec.update(action_count=len(actions), receipt_count=len(receipts))
    if actions:
        rec.update(dispatched=actions[-1].get("dispatched"), driver_effect=actions[-1]["driver_effect"])
        if wheel := actions[-1].get("wheel_timeline"):
            rec["wheel_outcome"] = wheel.get("outcome")
            rec["wheel_events"] = len(wheel.get("events") or [])
        if typing := actions[-1].get("typing"):
            rec["typing_outcome"] = typing.get("outcome")
            rec["typing_verified"] = typing.get("verified")
    if receipts:
        rec["receipt"] = receipts[-1]["effect"]
    require(status == 0, "cli_action_failed")
    require(
        len(actions) == len(receipts) == 1
        and actions[0]["op"] == words[0]
        and actions[0].get("dispatched") is True
        and not actions[0].get("error")
        and receipts[0].get("dispatched") is True,
        "action_unverified",
    )
    if words[0] in ("type", "scroll"):
        require(rec["receipt"] == "confirmed" and rec["driver_effect"] == "confirmed", "incomplete_receipt")
    return actions[0]


def wheel_evidence(wheel):
    require(
        wheel["schema"] == "footwork.wheel/1"
        and wheel["clock"] == "CLOCK_MONOTONIC"
        and wheel["timestamp_unit"] == "ns"
        and wheel["capture_verified"] is False
        and wheel["profile"] == "precise"
        and wheel["direction"] == "down"
        and wheel["outcome"] == "complete"
        and wheel["requested_px"] == wheel["moved_px"] == 400
        and wheel["viewport"] is False,
        "incomplete_wheel",
    )
    events = wheel["events"]
    require(isinstance(events, list) and 1 <= len(events) <= 16, "missing_wheel_events")
    last = previous = 0
    deltas = []
    for event in events:
        delta = event["delta_px"]
        require(
            type(delta) is int
            and delta > 0
            and event["before_px"] == previous
            and event["after_px"] == previous + delta,
            "offset_mismatch",
        )
        require(0 <= last < event["t_ns"] <= event["ack_ns"] <= event["measured_ns"], "wheel_clock")
        last = event["measured_ns"]
        previous += delta
        deltas.append(delta)
    require(previous == 400, "wheel_incomplete")
    return {
        "deltas_px": deltas,
        "final_px": previous,
        "span_ns": last - events[0]["t_ns"],
        "capture_verified": False,
    }


def exact_text(report):
    previous = ""
    final = report["after"]["data"]
    require(not report["verified"] and not final["city"] and final["rows"] == [], "unrelated_effect")
    for item in report["events"]:
        require(item["kind"] == "input" and item["value"]["field"] == "Name", "unexpected_action")
        text = item["value"]["text"]
        require(
            len(text) > len(previous) and text.startswith(previous) and FIELD.startswith(text), "bad_prefix"
        )
        previous = text
    require(previous == final["name"] == FIELD, "wrong_field_value")
    return {
        "sha256": digest(previous),
        "characters": len(previous),
        "input_events": len(report["events"]),
        "sibling_unchanged": True,
        "saved_rows": 0,
        "form_verified": False,
    }


def anchor_center(film, screen, label="Filters"):
    anchor = screen["targets"][label]
    require(anchor["visible"], "hidden_anchor")
    return film.viewport(anchor["x"] + anchor["width"] / 2, anchor["y"] + anchor["height"] / 2)


def panel(result, url, film, initial):
    evidence = result["evidence"]
    anchor = "All orders" if result["scenario"] == "panel_row" else "Filters"
    center = anchor_center(film, initial, anchor)
    header = anchor_center(film, initial)
    with stage(result, "wheel"):
        action = do(result, "scroll", anchor, "down", "400")
        wheel = action["wheel_timeline"]
        evidence["wheel"] = wheel_evidence(wheel)
    with stage(result, "settled"):
        first = fixture(url, action=True)
        time.sleep(0.4)
        second = fixture(url, action=True)
        after = second["after"]
        require(
            second["last_received_ns"] > first["last_received_ns"] and after == first["after"],
            "unstable_panel",
        )
        require(
            all(e["kind"] == "panel" for e in second["events"])
            and second["events"][-1]["value"] == 400
            and after["data"]["panel"] == 400
            and after["data"]["headerY"] == initial["data"]["headerY"]
            and after["page"] == initial["page"]
            and after["targets"]["Closed"]["visible"] is True,
            "wrong_recipient",
        )
        here = independent_pointer()
        require(
            near(here, center)
            and near(here, film.viewport(*wheel["point_css"]))
            and anchor_center(film, after) == header,
            "anchor_drift",
        )
        x, y, w, h = wheel["scroller_css"]
        require(
            x <= wheel["point_css"][0] < x + w and y <= wheel["point_css"][1] < y + h,
            "pointer_outside_scroller",
        )
        actual = [p for p in second["page_pointer"]["samples"] if p[1] == "wheel"]
        require(
            actual
            and second["page_pointer"]["dropped"] == 0
            and all(
                near(film.viewport(*p[2:4]), here) and p[4] == 0 and math.isfinite(p[5]) and p[5] > 0
                for p in actual
            ),
            "wheel_pointer_unverified",
        )
        evidence.update(
            page_wheels=len(actual),
            page_offset_unchanged=True,
            anchor_held=True,
            closed_wholly_visible=True,
            settled=True,
        )
    with stage(result, "selection"):
        if result["scenario"] == "panel_row":
            plan = Path("selection.json")
            plan.write_text(json.dumps({"schema": "shot/1", "steps": [{"op": "click", "target": "Closed"}]}))
            require(cli(result, "preflight", "--plan", str(plan)) == 0
                    and result["calls"][-1]["ready"], "selection_preflight")
        do(result, "click", "Closed")
    with stage(result, "result"):
        final = fixture(url, action=True)
        selected = sum(e["kind"] == "filter" for e in final["events"])
        evidence.update(
            filters=selected, verified=final["verified"], rows=len(final["after"]["data"]["rows"])
        )
        require(final["verified"] and selected == 1 and evidence["rows"] == 8, "unverified_filter")


def field(result, url):
    evidence = result["evidence"]
    with stage(result, "focus"):
        do(result, "click", "Name")
        require(not fixture(url)["events"], "focus_changed_content")
    with stage(result, "typing"):
        action = do(result, "type", "Name", FIELD)
        require(exact_bursts(action), "typing_evidence_incomplete")
        typing = action["typing"]
        evidence["typing"] = {k: typing[k] for k in ("acknowledged", "verified", "planned", "exact")}
    with stage(result, "result"):
        evidence["text"] = exact_text(fixture(url, action=True))


def active_holder(record):
    identity = browser_session_holder.holder_live(Path(record["runtime"]))
    return identity and all(record[k] == identity[k] for k in ("pid", "boot", "start"))


def _motion_check(index, trace, event):
    """Project one measured approach into a bounded diagnostic, never a new arrival."""
    def width(value):
        return value if type(value) is int and 0 <= value <= 60_000_000_000 else None

    def point(value):
        return (isinstance(value, list) and len(value) == 2
                and all(type(n) in (int, float) and math.isfinite(n) for n in value))

    posts = trace.get("posted_samples") or []
    mapping = width(trace.get("clock_mapping_uncertainty_ns"))
    target, final = trace.get("requested_target"), trace.get("final_location")
    row = {"step": index, "posts": len(posts), "mapping_ns": mapping, "last_post_ns": None}

    def verdict(reason):
        return {**row, "status": reason}

    if (trace.get("kind") != "approach" or trace.get("completeness") != "complete" or trace.get("post_errors")
            or trace.get("outcome") != "arrived"):
        outcome = trace.get("outcome")
        if outcome == "aborted:playback_stall":
            row["stop"] = "playback_stall"
        elif outcome == "aborted:cancelled":
            row["stop"] = "cancelled"
        elif isinstance(outcome, str) and outcome.startswith("aborted:pointer_contended:"):
            row["stop"] = "pointer_contended"
        elif outcome == "exception:dwell":
            row["stop"] = "dwell_interrupted"
        else:
            row["stop"] = "unclassified"
        return verdict("incomplete")
    if trace.get("geometry_complete") is not True:
        return verdict("geometry")
    if mapping is None or mapping > 2_000_000:
        return verdict("clock")
    if not point(target) or not point(final) or math.dist(target, final) > 1.5:
        return verdict("landing")
    if not posts:
        start = trace.get("start")
        if (event["what"] == "gesture_unassessed" and index in (6, 8) and point(start)
                and math.dist(start, target) < 1 and math.dist(start, final) <= 0.01
                and not trace.get("planned_samples") and not trace.get("posted")):
            return verdict("stationary")
        return verdict("missing_motion")
    last = posts[-1]
    location = [last.get("x"), last.get("y")]
    if (last.get("event") != "move" or not point(location) or math.dist(target, location) > 1.5
            or len(posts) != trace.get("posted")):
        return verdict("last_post")
    start, end = last.get("t_ns"), last.get("post_returned_ns")
    bracket = width(end - start) if type(start) is type(end) is int else None
    row["last_post_ns"] = bracket
    if bracket is None or bracket > 2_000_000:
        return verdict("post_bracket")
    if (event["what"] != "pointer_arrived" or event.get("host_ns") != start
            or event.get("uncertainty_ns") != max(mapping, bracket)):
        return verdict("unconfirmed")
    return verdict("arrived")


def motion_evidence(trace, ledger):
    events = [r for r in ledger if r.get("what") in ("gesture_unassessed", "pointer_arrived")]
    if len(trace) != len(events) or len(trace) > 9:
        return [{"status": "join"}]
    seen = {"gesture_id": set(), "action_id": set()}
    rows = []
    for index, (gesture, event) in enumerate(zip(trace, events, strict=True), start=1):
        for key, ids in seen.items():
            value = gesture.get(key)
            if not isinstance(value, str) or not value or value in ids or value != event.get(key):
                return [{"status": "join"}]
            ids.add(value)
        if not gesture.get("take") or gesture.get("take") != event.get("take"):
            return [{"status": "join"}]
        rows.append(_motion_check(index, gesture, event))
    return rows


def summarize_session(result, url):
    evidence = result["evidence"]
    report = fixture(url)
    evidence.update(
        final_events=len(report["events"]),
        verified=report["verified"],
        final_page_unchanged=report["before"]["page"] == report["after"]["page"],
        unchanged=report["before"] == report["after"] and not report["events"],
    )
    trace = journal("pointer-gestures.jsonl")
    evidence["approaches"] = len(trace)
    evidence["posted_moves"] = sum(len(r.get("posted_samples") or []) for r in trace)
    evidence["all_approaches_complete"] = bool(trace) and all(
        r["completeness"] == "complete" and r["outcome"] == "arrived" and r["kind"] == "approach"
        for r in trace
    )
    timeline = journal(NAME)
    if result.get("scenario") in JOURNEYS or result.get("record_mode") in FILTER_MODES:
        evidence["motion"] = motion_evidence(trace, timeline)
    events = [r["what"] for r in timeline]
    evidence["ledger"] = {
        k: events.count(k)
        for k in (
            "take_start",
            "action_start",
            "pointer_arrived",
            "gesture_unassessed",
            "scrolling",
            "scrolled",
            "typing",
            "typed",
            "action_end",
            "take_end",
        )
    }


def startup_kinds(sample):
    return [e["kind"] if e.get("kind") in {"resize", "visibility"} else "other"
            for e in sample["events"]]


def check_caption(result, url, sample):
    """An inspection of an untouched held page, separate from any measured input arm."""
    with stage(result, "initial"):
        kinds = startup_kinds(sample)
        result["evidence"]["startup"] = kinds
        require("other" not in kinds and sample["after"]["targets"]["Open"]["visible"], "initial_shift")
        point = independent_pointer()
        actions = journal("session.jsonl")
    with stage(result, "caption"):
        plan = Path("caption.json")
        plan.write_text(json.dumps({"schema": "shot/1", "steps": [{"op": "click", "target": "Open"}]}))
        code = cli(result, "preflight", "--plan", str(plan))
    with stage(result, "result"):
        after = fixture(url)
        require(after["last_received_ns"] > sample["last_received_ns"] and sample["after"] == after["after"]
                and sample["events"] == after["events"] and point == independent_pointer()
                and not journal("pointer-gestures.jsonl") and actions == journal("session.jsonl"),
                "probe_changed_state")
        require(code == 0 and result["calls"][-1]["ready"], "preflight_refused")


def measure(result, chrome, url, *, server=None):
    from scripts.linux.portable_supervisor import WARM_MODES

    if result.get("record_mode") in WARM_MODES:
        from scripts.linux import portable_capture

        with portable_capture.commands(result) as warm:
            seal = _measure(result, chrome, url, server, warm=warm)
        # The worker must exit cleanly and the independent close and release must succeed.
        portable_capture.export(result, ROOT, seal)
        return
    return _measure(result, chrome, url, server)


def _measure(result, chrome, url, server, *, warm=None):
    scenario = result["scenario"]
    standalone = result.get("record_mode") in FILTER_MODES
    profile = capture_profile(result.get("record_mode")) if standalone or scenario in JOURNEYS else "precise"
    evidence = result["evidence"]
    recording = result.get("record_mode")
    seal = None
    boundary = partial(cli, warm=warm) if warm else cli
    with stage(result, "start"):
        require(
            boundary(
                result,
                "start",
                "Check the disposable local fixture",
                "--browser",
                *(("--url", url) if standalone or scenario in JOURNEYS else ()),
                "--mode",
                "exclusive_desktop",
                "--pointer-motion",
                "filmed",
                "--performance-profile",
                profile,
                *(("--capture-fps", "30") if recording in RATED_MODES else ()),
                *(() if recording else ("--timeline",)),
            )
            == 0,
            "start_failed",
        )
        state = json.loads((ROOT / "session.json").read_text())
    record = state["browser_holder"]
    token = state["coordination_token"]
    coordinator = coordination.Coordinator()
    try:
        with stage(result, "holder"):
            xid = active_window(chrome.pid)
            require(
                state["pid"] == chrome.pid
                and state["window_id"] == xid
                and chrome.alive()
                and state["browser_target"]["pid"] == chrome.pid
                and state["last_url"] == url,
                "session_identity",
            )
            claim = coordinator.reservation_record(token)
            require(
                claim and claim["state"] == "active" and "desktop" in claim["resources"],
                "missing_reservation",
            )
            require(active_holder(record), "holder_unavailable")
        with stage(result, "geometry"):
            film = Filmed.from_record(state["filmed"])
            require(film.profile == profile and (not state["take"] if recording else
                    state["take"]["clock"] == "CLOCK_MONOTONIC"), "profile")
            live = linux_filmed.resolve_linux_filmed_geometry(chrome.pid, xid, mode="browser")
            sample = fixture(url)
            width, height, scale = sample["after"]["viewport"]
            require(
                live.basis == "x11_isolated"
                and live.web_basis == "atspi_document_web"
                and scale == 1
                and live.content == film.content
                and live.window == film.window
                and live.content[2:] == (width, height),
                "scene_mismatch",
            )
            scene_guard(chrome.pid, xid, film, url, None)
            evidence.update(viewport=[width, height, scale], content=film.content, window=film.window)
        if recording:
            from scripts.linux import portable_capture

            app = FILTER_MODES[recording] if standalone else JOURNEYS[scenario]
            seal = portable_capture.rehearse(result, state, server, app, warm=warm)
            return seal
        if scenario in JOURNEYS:
            from scripts.linux.portable_journey import rehearse

            return rehearse(result, state, server, JOURNEYS[scenario])
        if scenario == "caption_check":
            measurement = os.environ.get("FOOTWORK_X11_MEASURE_SCENE")
            if measurement in {"1", "2"}:
                from scripts.linux import portable_scene_timing

                with stage(result, "scene_timing"):
                    at = independent_pointer()
                    before = journal("session.jsonl")
                    measure = (portable_scene_timing.compare_owners if measurement == "2"
                               else portable_scene_timing.measure)
                    timing = measure(chrome.pid, xid, film, url)
                    require(at == independent_pointer() and not journal("pointer-gestures.jsonl")
                            and before == journal("session.jsonl") and active_holder(record), "probe_changed_state")
                    evidence["scene_timing"] = timing
            return check_caption(result, url, sample)
        with stage(result, "initial"):
            evidence["startup"] = startup_kinds(sample)
            initial = sample["after"]
            require(initial == sample["before"] and not sample["events"], "initial_shift")
            if scenario == "multi_field":
                require(
                    initial["data"] == {"name": "", "city": "", "rows": []}
                    and initial["targets"]["Name"]["visible"],
                    "nonblank_field",
                )
            else:
                require(
                    "Closed" not in initial["targets"]
                    and initial["data"]["panel"] == 0
                    and initial["data"]["filter"] == "All"
                    and initial["targets"]["Filters"]["visible"],
                    "panel_changed",
                )
        if scenario == "multi_field":
            field(result, url)
        else:
            panel(result, url, film, initial)
        require(active_holder(record), "holder_lost")
    finally:
        try:
            with stage(result, "done"):
                require(boundary(result, "done") == 0, "done_failed")
                require(not active_holder(record), "holder_still_active")
                summarize_session(result, url)
                if standalone and result["checks"].get("result"):
                    portable_capture.verify_filter_ledger(evidence)
                if scenario in JOURNEYS and result["checks"].get("result"):
                    ledger = evidence["ledger"]
                    require(evidence["verified"] and ledger["take_start"] == ledger["take_end"] == 1
                            and ledger["action_start"] == ledger["action_end"] == 9
                            and ledger["typed"] == ledger["typing"] == 2
                            and ledger["scrolled"] == ledger["scrolling"] == 1
                            and ledger["pointer_arrived"] + ledger["gesture_unassessed"] == 9
                            and len(evidence["motion"]) == 9
                            and all(r["status"] in {"arrived", "stationary"} for r in evidence["motion"]),
                            "incomplete_ledger")
                if seal and recording != "capture_probe" and warm is None:
                    portable_capture.export(result, ROOT, seal)
        finally:
            with stage(result, "released"):
                # Only the token read from this new private session.
                require(cli(result, "control", "yield", token) == 0, "yield_failed")
                claim = coordinator.reservation_record(token)
                require(not claim or claim["state"] == "revoked", "reservation_remaining")


def run(scenario, commit):
    isolated()
    recording = None
    if scenario.startswith("capture_"):
        from scripts.linux.portable_capture import MODES

        require(scenario in MODES, "unknown_capture")
        recording = scenario
        scenario = "panel_filter" if recording in FILTER_MODES else "journey_" + MODES[recording]
    require(scenario in SCENARIOS and re.fullmatch("[0-9a-f]{40}", commit), "invalid_arguments")
    env = {"FOOTWORK_SESSION": str(ROOT.resolve()), "FOOTWORK_BROWSER_HOLDER": "1",
           "TMPDIR": str(Path.home() / "runtime")}
    if recording in FLOW_MODES:
        env["FOOTWORK_ATSPI_TRANSPORT"] = "pipelined"
    previous = {name: os.environ.get(name) for name in env}
    try:
        os.environ.update(env)
        return _run_scratch(scenario, commit, recording)
    finally:
        for name, value in previous.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def _run_scratch(scenario, commit, recording):
    result = {
        "scenario": scenario,
        "commit": commit,
        "host": [platform.freedesktop_os_release()["PRETTY_NAME"], platform.release(), platform.machine()],
        "driver": version("cua-driver"),
        "chromium": re.search(
            r"\d+\.\d+\.\d+\.\d+", command(browser_driver.chrome_executable(), "--version")
        )[0],
        "checks": {},
        "errors": {},
        "calls": [],
        "evidence": {},
    }
    if recording:
        result["record_mode"] = recording
    try:
        with owned_process("openbox"):
            until(
                lambda: (
                    "_NET_SUPPORTING_WM_CHECK(WINDOW)"
                    in command("xprop", "-root", "_NET_SUPPORTING_WM_CHECK")
                    and "Openbox" in command("wmctrl", "-m")
                )
            )
            with stage(result, "accessibility"):
                start_accessibility(result["evidence"])
            fixture_name = {"multi_field": "multi_field", "caption_check": "visible_filter"}
            app = FILTER_MODES.get(recording, JOURNEYS.get(scenario, "harbor"))
            with serving(fixture_name.get(scenario, "panel_filter"), app=app,
                         journey=scenario in JOURNEYS) as server:
                url = server.info()["url"]
                try:
                    with chrome_process(url, defer_navigation=recording is not None or scenario in JOURNEYS) as chrome:
                        measure(result, chrome, url, server=server)
                finally:
                    with stage(result, "cleanup"):
                        require(browser_driver.chrome_pid() is None, "browser_remaining")
    except Exception as exc:  # noqa: BLE001 - never export CLI logs, URLs, session data or input values
        result["checks"]["runtime"] = False
        result["errors"]["runtime"] = failure_code(exc)
        tb = exc.__traceback__
        lines = []
        while tb:
            if tb.tb_frame.f_code.co_filename == __file__:
                lines.append(tb.tb_lineno)
            tb = tb.tb_next
        result["evidence"]["sites"] = lines
    result["arm_passed"] = qualifies(scenario, result["checks"])
    if recording in FILTER_MODES:
        need = COMMON + ("filter", "operator", "export")
        result["arm_passed"] = (scenario == "panel_filter" and all(result["checks"].get(k) is True for k in need)
                                and all(value is True for value in result["checks"].values()))
    elif recording == "capture_probe":
        result["arm_passed"] = all(result["checks"].get(k) is True for k in
                                   ("operator", "done", "released", "cleanup")) and all(result["checks"].values())
    elif recording:
        result["arm_passed"] &= all(result["checks"].get(k) is True for k in ("operator", "export"))
    if recording:
        # Xvfb, D-Bus and the browser's detached descendants still belong to the supervisor.
        result["pending_process_check"] = result["arm_passed"]
        result["arm_passed"] = False
    # A consumer has yet to verify a recorded operation.
    result["qualified"] = result["arm_passed"] and not recording and scenario not in {"panel_row", "caption_check"}
    Path("receipt.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    run(*sys.argv[1:])
