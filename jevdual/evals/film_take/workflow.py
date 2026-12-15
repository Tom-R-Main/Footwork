"""Ordered shots for the two scenarios admitted by the single-window recorder."""

from __future__ import annotations

import contextlib
import copy
import hashlib
import re
import time
from pathlib import Path
from types import SimpleNamespace

from evals.film_battery.catalog import SCENARIOS
from evals.film_battery.server import FRESH_NS, setup_bytes
from evals.film_recorder import record_scratch

from . import Refused, require, save

# The Filters heading is sticky. Filmed wheel admission requires a fully visible, nonsticky
# anchor in its scroller. This row stays connected while the page recycles its six slots.
ANCHOR = "All orders"
WHEEL_PX = 400


class Evidence:
    """Read the in-process application observer, never a second browser controller."""

    def __init__(self, server, options):
        self.server = server
        self.app, self.scenario = options.app, options.scenario
        token = server.current.token
        self.attempt = hashlib.sha256(token.encode()).hexdigest()
        self.url = server.info()["url"]
        require(
            re.fullmatch("[a-f0-9]{32}", token) and 0 < server.server_port <= 65535
            and self.url == f"http://127.0.0.1:{server.server_port}/{token}/",
            "invalid_fixture",
        )
        self.digest = None

    def snapshot(self):
        with self.server.lock:
            # Lists in Attempt.evidence are live and may grow on the next packet.
            return copy.deepcopy(self.server.current.evidence())

    def settled(self, phase, *, since=0, newer_than=0):
        deadline = time.monotonic() + 5
        while True:
            report = self.snapshot()
            setup, checks = report["setup"], report["checks"]
            seen, after, events = report["last_received_ns"], report["after"], report["events"]
            require(
                report["attempt"] == self.attempt and report["scope"] == "local-ui"
                and setup["scenario"] == self.scenario and setup["app"] == self.app
                and setup["journey"] is False and setup["before"] == report["before"]
                and report["setup_sha256"] == hashlib.sha256(setup_bytes(setup)).hexdigest()
                and self.digest in (None, report["setup_sha256"]),
                "fixture_changed",
            )
            if after is not None:
                require(
                    all(checks.get(k) is True for k in ("valid_stream", "fresh", "viewport_requested"))
                    and 0 <= time.monotonic_ns() - seen <= FRESH_NS and after["app"] == self.app
                    and after["view"] == "orders" and after["active"] is True and after["page"] == 0,
                    "fixture_unavailable",
                )
                if phase == "before":
                    require(not events and after == report["before"], "fixture_not_initial")
                if phase == "panel":
                    require(all(e["kind"] == "panel" for e in events), "unexpected_effect")
                if checks["settled"] is True and seen > max(since, newer_than) and self._ready(phase, report, since):
                    self.digest = report["setup_sha256"]
                    return report
            if time.monotonic() >= deadline:
                raise Refused(f"{phase}_unconfirmed")
            time.sleep(0.05)

    def _ready(self, phase, report, since):
        screen, events = report["after"], report["events"]
        data, targets = screen["data"], screen["targets"]
        if phase == "before":
            return (
                data["filter"] == "All" and data["selection"] is None and data["panel"] == 0
                and data["closedY"] >= data["fold"] and "Closed" not in targets
                and targets["Open"]["visible"] is True and targets[ANCHOR]["visible"] is True
            )
        if not events or events[-1]["received_ns"] <= since:
            return False
        if phase == "panel":
            return (
                data["filter"] == "All" and data["selection"] is None
                and 0 < data["panel"] == events[-1]["value"]
                and data["headerY"] == report["before"]["data"]["headerY"]
                and targets.get("Closed", {}).get("visible") is True
            )
        return (
            report["verified"] is True and all(v is True for v in report["checks"].values())
            and screen["result"] == SCENARIOS[self.scenario].result and screen["visible"] is True
        )


def _look(browser):
    view = browser.command("look")
    require(
        view.get("schema") == "footwork.observation" and view.get("version") == 1
        and view.get("incomplete") is False and not view.get("secrets_withheld")
        and isinstance(view.get("snapshot_id"), str) and view["snapshot_id"],
        "observation_incomplete",
    )
    return view


def _prepare(browser, index, op, label, *, previous=None):
    view = _look(browser)
    snapshot = view["snapshot_id"]
    buttons = [item for item in view["elements"] if item["label"] == label and item["role"] == "button"]
    require(snapshot != previous and len(buttons) == 1, "target_unavailable")
    target = buttons[0]["id"]
    require(
        type(target) is int and target >= 0 and "click" in buttons[0].get("operations", ())
        and sum(item["id"] == target for item in view["elements"]) == 1,
        "target_ambiguous",
    )
    step = {"op": op, "target": target}
    if op == "scroll":
        step["direction"] = "down"
    plan = browser.root / f"shot-{index}.json"
    save(plan, {"schema": "shot/1", "film": True, "steps": [step], "snapshot_id": snapshot})
    report = browser.command("preflight", "--plan", str(plan))
    require(
        report.get("schema") == "shot_preflight/1" and report["route"] == "owned-browser"
        and report["ready"] is True and report["first_blocker"] is None
        and report["authorized"] is False and report["dispatched"] is False
        and report["recheck_at_dispatch"] is True and len(report["steps"]) == 1,
        "preflight_unavailable",
    )
    row = report["steps"][0]
    require(
        row["action"] == op and row["level"] == "filmable" and row["permission"] == "exclusive_desktop"
        and all(row[k] == "available" for k in ("observe", "interact", "verify", "film")),
        "preflight_blocked",
    )
    return str(target), snapshot


def _motion(browser, op, actions):
    """The general exporter permits partial takes. These shots require one approach per action."""
    from jevdual import take_events, take_export

    def rows(name):
        # Reuse the exporter's bounded, private, no-symlink readers while the ledger is open.
        raw = take_export._read(browser.session / name, take_export.MAX_SIDECAR, private=True)
        return take_export._jsonl(raw, name)

    try:
        ledger = rows(take_events.NAME)
        gestures = rows("pointer-gestures.jsonl")
    except take_export.ExportRefused:
        raise Refused("action_trace_unavailable") from None
    ends = [row for row in ledger if row["what"] == "action_end"]
    require(
        [row["action_id"] for row in ends] == actions == [g["action_id"] for g in gestures]
        and all(row["take"] == browser.take_id for row in ledger)
        and all(row["status"] == "returned" and row["exit_code"] == 0 and row["gesture_count"] == 1
                and row["dispatched"] is True and row["application_effect"] == "confirmed" for row in ends)
        and all(g["take"] == browser.take_id and g["kind"] == "approach" and g["outcome"] == "arrived"
                for g in gestures),
        "action_trace_mismatch",
    )
    if op == "scroll":
        wheel = [row for row in ledger if row["what"] in ("scrolling", "scrolled")]
        require(
            [row["what"] for row in wheel] == ["scrolling", "scrolled"]
            and all(row["action_id"] == actions[-1] for row in wheel)
            and wheel[0]["wheel_events"] > 0 and 0 < wheel[1]["moved_px"] <= WHEEL_PX,
            "wheel_unconfirmed",
        )
        return wheel[1]["moved_px"]
    return None


def _perform(browser, op, prepared, expected, actions):
    target, snapshot = prepared
    condition = "visible" if op == "scroll" else "result"
    extra = ["down", str(WHEEL_PX)] if op == "scroll" else []
    data = browser.command(
        "do", op, target, *extra, "--snapshot-id", snapshot, "--no-judge",
        "--until", expected, "--condition", condition, "--timeout", "5",
    )
    receipt, wait = data.get("receipt") or {}, data.get("wait") or {}
    require(
        receipt.get("dispatched") is True and receipt.get("effect") == "confirmed"
        and receipt.get("action_id") and data.get("snapshot_id")
        and wait.get("satisfied") is True and wait.get("matches") == 1
        and wait.get("condition") == condition,
        "effect_unconfirmed",
    )
    actions.append(receipt["action_id"])
    return _motion(browser, op, actions)


@contextlib.contextmanager
def recorder(options, browser, evidence, report, check_cancelled):
    """Choose once, before starting. A failed operator take has no alternate recorder."""
    args = {"session": browser.session, "url": evidence.url, "output": browser.root / "capture",
            "helper": options.helper}
    mcp = getattr(options, "capture_mcp", None)
    if mcp is None:
        manager = record_scratch(**args)
    else:
        from evals.film_recorder.operator import record_operator

        options.operator_seal = None
        manager = record_operator(mcp=mcp, **args)
    marked = getattr(options, "starting_mark", False)
    if marked:
        from evals.film_recorder.mark import verify_mark

        mark = report.get("starting_mark_pt")
        verify_mark(browser.session, mark)
    with manager as recording:
        def check():
            check_cancelled()
            recording.check()

        check()
        if marked:
            verify_mark(browser.session, mark)
        yield check
    if mcp is not None:
        require(recording.seal is not None, "operator_not_finalized")
        options.operator_seal = recording.seal


def filter_actions(browser, evidence, report, check, prepared):
    """Execute a standalone filter shot inside an already guarded recording and take."""
    root = browser.root
    panel = evidence.scenario == "panel_filter"
    result = SCENARIOS[evidence.scenario].result
    actions = []
    check()
    evidence.settled("before")
    if panel:
        report["stage"] = "scroll"
        check()
        sent = time.monotonic_ns()
        moved = _perform(browser, "scroll", prepared, "Closed", actions)
        check()
        revealed = evidence.settled("panel", since=sent)
        save(root / "panel.json", revealed)
        require(revealed["after"]["data"]["panel"] == moved, "panel_distance_mismatch")
        report["stage"] = "reacquire"
        check()
        prepared = _prepare(browser, 2, "click", "Closed", previous=prepared[1])
        check()
        require(evidence.settled("panel", since=sent)["events"] == revealed["events"],
                "panel_changed")
    report["stage"] = "click"
    check()
    sent = time.monotonic_ns()
    _perform(browser, "click", prepared, result, actions)
    check()
    report["stage"] = "readback"
    after = evidence.settled("after", since=sent)
    view = _look(browser)
    check()
    require(view["page_text"]["shown"].splitlines().count(result) == 1, "result_missing")
    # A new post-read sample guards against a fleeting match and late duplicate effects.
    held = evidence.settled("after", since=sent, newer_than=after["last_received_ns"])
    require(held["events"] == after["events"] and held["after"] == after["after"], "result_changed")
    check()
    return sent, held


def _record(options, browser, evidence, report, check_cancelled):
    root = browser.root
    panel = options.scenario == "panel_filter"
    report["stage"] = "setup"
    before = evidence.settled("before")
    save(root / "before.json", before)
    with (root / "setup.json").open("xb") as stream:
        stream.write(setup_bytes(before["setup"]))
    if getattr(options, "starting_mark", False):
        from evals.film_recorder.mark import starting_mark

        report["stage"] = "starting_mark"
        report["starting_mark_pt"] = starting_mark(browser.session, evidence.url, check_cancelled)
        evidence.settled("before", newer_than=before["last_received_ns"])
    report["stage"] = "preflight"
    op, label = ("scroll", ANCHOR) if panel else ("click", "Open")
    prepared = _prepare(browser, 1, op, label)
    check_cancelled()
    if getattr(options, "preflight_only", False):
        evidence.settled("before", newer_than=before["last_received_ns"])
        report["preflight_only"] = True
        return
    report["stage"] = "record"
    with recorder(options, browser, evidence, report, check_cancelled) as check:
        report["stage"] = "begin"
        with browser.ledger():
            sent, held = filter_actions(browser, evidence, report, check, prepared)
        report["stage"] = "capture_stop"
        check()
    report["recording_finalized"] = True
    final = evidence.settled("after", since=sent)
    require(final["events"] == held["events"] and final["after"] == held["after"], "result_changed")
    save(root / "after.json", final)
    report["fixture_verified"] = True


def perform(options, browser, server, report, check_cancelled):
    evidence = Evidence(server, options)
    report["stage"] = "start"
    check_cancelled()
    browser.start(evidence.url, options.profile)
    try:
        _record(options, browser, evidence, report, check_cancelled)
        report["stage"] = "done"
        done = browser.command("done", "--no-judge")
        require(
            done.get("status") == "done" and done.get("judge_skipped") is True
            and done.get("effect_verification") == "not_asserted",
            "close_unconfirmed",
        )
    except BaseException:
        # Keep the failed application sample and original session trail. The recorder owns its
        # own partial-file policy and must see the exception. No action is repeated.
        with contextlib.suppress(Exception):
            save(browser.root / "failure.json", evidence.snapshot())
        raise


def export(root: Path, *, operator_seal=None):
    from jevdual.session import SessionState
    from jevdual.take_export import export_take

    state = SessionState.load(root / "session")
    require(state.status == "done" and state.path == root / "session" and not state.pending, "session_open")
    gestures = state.path / "pointer-gestures.jsonl"
    require(gestures.is_file() and gestures.stat().st_size > 0, "gestures_missing")
    capture = root / "capture"
    if operator_seal is not None:
        files, expected = operator_seal.files(capture)
    else:
        files = {"video": capture / "take.mp4", "capture": capture / "take.capture.json",
                 "frames": capture / "take.frames.json"}
        expected = None
    export_take(state, SimpleNamespace(
        media=files["video"], capture=files["capture"], frames=files["frames"], output=root / "export",
    ), capture_hashes=expected)
