"""One engineering-only visit to the registered orders panel and project form."""

from __future__ import annotations

import contextlib
import json
import time
from itertools import pairwise

from evals.film_battery import catalog, oracle
from evals.film_battery.server import setup_bytes
from evals.film_recorder import scope

from . import Refused, require, save, workflow

PANEL = "panel_filter"
FILTER_RESULT = "8 closed orders"
SAVE_RESULT = "Atlas · Lima"
FIELDS = (("Name", "Atlas"), ("City", "Lima"))
EMPTY = {"name": "", "city": "", "rows": []}
REGISTERED = [
    {"target": "Orders", "op": "click"},
    {"target": "Filters", "op": "scroll", "dy": 400, "until_visible": "Closed"},
    {"target": "Closed", "op": "click"},
    {"target": "Projects", "op": "click"},
    *({"target": label, "op": "type", "text": value} for label, value in FIELDS),
    {"target": "Save", "op": "click"},
]


def _registered(options, server):
    from jevdual.performance import PROFILE_NAMES

    spec = catalog.describe(PANEL, journey=True)
    require(
        getattr(options, "journey", False) is True and options.scenario == PANEL
        and options.app in ("harbor", "folio") and options.profile in PROFILE_NAMES
        and options.profile != "legacy" and workflow.WHEEL_PX == 400 and workflow.ANCHOR == "All orders"
        and spec["scope"] == "engineering-only" and spec["actions"] == REGISTERED
        and spec["view"] == "overview" and spec["result"] == SAVE_RESULT
        and catalog.SCENARIOS[PANEL].result == FILTER_RESULT
        and server.current.descriptor == spec and server.current.app == options.app,
        "journey_unregistered",
    )


class Evidence(workflow.Evidence):
    """Keep the same loopback grant and require a matching, independent effect prefix."""

    def __init__(self, server, options):
        super().__init__(server, options)
        self.token = server.current.token
        self.revision = scope._revision()
        self.last = None

    def settled(self, phase, *, since=0, newer_than=0, moved=None):
        deadline = time.monotonic() + 5
        while True:
            report = self.snapshot()
            screen, seen = report["after"], report["last_received_ns"]
            if screen is not None:
                digest, _, _ = scope._fixture(report, self.token, self.revision, False)
                require(
                    report["attempt"] == self.attempt and report["scope"] == "engineering-only"
                    and report["setup"]["journey"] is True and report["setup"]["scenario"] == PANEL
                    and report["setup"]["app"] == self.app and self.digest in (None, digest)
                    and screen["page"] == 0 and all(e["page"] == 0 for e in report["events"]),
                    "fixture_changed",
                )
                self.digest = digest
                if (report["checks"]["settled"] is True and seen > max(since, newer_than)
                        and self._matches(phase, report, since, moved)):
                    self.last = report
                    return report
            if time.monotonic() >= deadline:
                raise Refused("journey_unsettled")
            time.sleep(0.05)

    def _matches(self, phase, report, since, moved):
        screen, events = report["after"], report["events"]
        view, data, targets = screen["view"], screen["data"], screen["targets"]

        def visible(name):
            return targets.get(name, {}).get("visible") is True

        if phase == "before":
            require(
                not events and screen == report["before"] and view == "overview" and visible("Orders")
                and data == {"orders": len(catalog.ORDERS)}, "fixture_not_initial",
            )
        else:
            previous = self.last["events"]
            require(events[:len(previous)] == previous, "event_history_changed")
            if phase == "same":
                require(
                    events == previous and screen == self.last["after"]
                    and report["artifacts"] == self.last["artifacts"], "unexpected_effect",
                )
                return True
            delta = events[len(previous):]
            if not delta:
                return False
            require(all(since < e["received_ns"] <= report["last_received_ns"] for e in delta),
                    "unexpected_effect")
            try:
                steps = oracle._steps(delta)
            except (ValueError, TypeError, KeyError):
                raise Refused("unexpected_effect") from None
            if phase == "orders":
                require(
                    steps == [("navigate", "orders")] and delta[0]["screen"] == screen
                    and view == "orders" and data["rows"] == oracle._rows()
                    and visible("Filters") and self._ready("before", report, since),
                    "orders_unconfirmed",
                )
            elif phase == "panel":
                offsets = [e["value"] for e in delta]
                require(
                    view == "orders" and steps == [("panel", moved)] and delta[-1]["closed_visible"] is True
                    and all(type(x) in (float, int) and x > 0 for x in offsets)
                    and all(a < b for a, b in pairwise(offsets))
                    and data["panel"] == moved == workflow.WHEEL_PX and data["filter"] == "All"
                    and data["rows"] == oracle._rows() and data["selection"] is None
                    and data["headerY"] == self.last["after"]["data"]["headerY"]
                    and visible("Closed") and not visible(workflow.ANCHOR), "panel_unconfirmed",
                )
            elif phase == "filter":
                require(
                    steps == [("filter", "Closed")] and view == "orders" and delta[0]["screen"] == screen
                    and screen["result"] == FILTER_RESULT and screen["visible"] is True
                    and visible("Projects") and all(oracle._orders(events[0]["screen"], screen, events, True).values()),
                    "filter_unconfirmed",
                )
            elif phase == "projects":
                require(
                    steps == [("navigate", "projects")] and view == "projects" and delta[0]["screen"] == screen
                    and data == EMPTY and all(visible(name) for name in ("Name", "City", "Save")),
                    "form_unconfirmed",
                )
            elif phase in ("Name", "City"):
                text = dict(FIELDS)[phase]
                require(
                    view == "projects" and all(e["kind"] == "input" for e in delta)
                    and steps == [(phase, text)] and data == {**self.last["after"]["data"], phase.lower(): text}
                    and visible(phase), "field_unconfirmed",
                )
            else:
                require(
                    phase == "save" and view == "projects" and steps == [("save-project", oracle.PROJECT)]
                    and data == {**oracle.PROJECT, "rows": [oracle.PROJECT]}
                    and report["verified"] is True and all(v is True for v in report["checks"].values())
                    and screen["result"] == SAVE_RESULT and screen["visible"] is True, "save_unconfirmed",
                )
                return True
        require(report["artifacts"] == {"records": [], "exports": {}, "library": {}}, "unexpected_artifact")
        return True


def _field_plan(browser, index, label, op, *, probe=False):
    """A focus probe may decline typing. Only the explicit, isolated film focus blocker is actionable."""
    from jevdual.take_export import MAX_SIDECAR
    from jevdual.take_export import _read as read_private

    view = workflow._look(browser)
    matches = [c for c in view["elements"] if c["label"] == label]
    require(len(matches) == 1, "field_ambiguous")
    field = matches[0]
    target, snapshot = field["id"], view["snapshot_id"]
    require(
        type(target) is int and target >= 0 and field["role"] == "textbox" and not field.get("value")
        and not field.get("value_truncated") and field.get("operations") == ["type"]
        and sum(e["id"] == target for e in view["elements"]) == 1, "field_unavailable",
    )
    name = f"{index}-focus-check" if probe else str(index)
    plan = browser.root / f"shot-{name}.json"
    step = {"op": op, "target": target}
    if op == "type":
        step["verify"] = "field"
    save(plan, {"schema": "shot/1", "film": True, "steps": [step], "snapshot_id": snapshot})
    try:
        result = browser.command("preflight", "--plan", str(plan))
    except Refused as exc:
        if not probe or str(exc) != "preflight_refused":
            raise
        result = json.loads(read_private(browser.root / f"preflight-{name}.json", MAX_SIDECAR, private=True))
        blocked = True
    else:
        blocked = False
    require(
        result.get("schema") == "shot_preflight/1" and result["route"] == "owned-browser"
        and result["authorized"] is False and result["dispatched"] is False
        and result["recheck_at_dispatch"] is True and len(result["steps"]) == 1, "preflight_unavailable",
    )
    row = result["steps"][0]
    require(row["action"] == op and row["permission"] == "exclusive_desktop"
            and row["observe"] == row["verify"] == "available", "preflight_blocked")
    if blocked:
        require(
            op == "type" and result["ready"] is False and result["first_blocker"]["code"] == "target_unfocused"
            and row["reasons"] == {"film": "target_unfocused", "interact": "target_unfocused"}
            and row["interact"] == row["film"] == "blocked", "preflight_blocked",
        )
        return None, snapshot
    require(
        result["ready"] is True and result["first_blocker"] is None and row["level"] == "filmable"
        and row["interact"] == row["film"] == "available", "preflight_blocked",
    )
    return str(target), snapshot


def _trace(browser):
    """Keep all three writers joined while the take is open. The exporter checks closure."""
    from jevdual import take_events, take_export

    def rows(name):
        raw = take_export._read(browser.session / name, take_export.MAX_SIDECAR, private=True)
        return take_export._jsonl(raw, name)

    try:
        session = [row for row in rows("session.jsonl") if row["kind"] in ("do", "receipt")]
        return rows(take_events.NAME), rows("pointer-gestures.jsonl"), session
    except take_export.ExportRefused:
        raise Refused("action_trace_unavailable") from None


def _timing(rows, op):
    # A browser response is a host bracket, never a measurement of a physical button press.
    acks = [r for r in rows if r["what"] in ("pressed", "click_returned")]
    if not acks:
        return "unmeasured"
    require(op == "click" and len(acks) == 1 and acks[0]["basis"] == "browser_press_ack",
            "click_ambiguous")
    width = acks[0]["uncertainty_ns"]
    require(type(width) is int and width >= 0
            and (acks[0]["what"] == "pressed") == (width <= 2_000_000), "click_ambiguous")
    return "browser_ack" if width <= 2_000_000 else "return_only"


class Trail:
    def __init__(self, browser, report):
        self.browser = browser
        self.steps = report["journey_steps"] = []
        self.ids = set()
        self.prior = ([], [], [])
        self.snapshots = set()
        self.fields = {}

    def bind_form(self, snapshot):
        # A focus prerequisite must not authorize typing into a replacement with the same label.
        state = self.browser._state()
        require(state.last_snapshot == snapshot, "stale_observation")
        for label, _ in FIELDS:
            matches = [fp for fp in state.last_browser_fingerprints.values() if fp["label"] == label]
            require(len(matches) == 1, "field_ambiguous")
            fp = matches[0]
            node = fp.get("backend_node_id")
            require(
                fp["role"] == "textbox" and fp["operations"] == ["type"] and fp["url"] == state.last_url
                and (node is None or (type(node) is int and node > 0)), "field_unavailable",
            )
            signature = (node, fp["id"] if node is None else None, fp.get("section"), fp.get("placeholder"),
                         fp.get("backend_document"))
            require(self.fields.setdefault(label, signature) == signature, "field_changed")
        require(len(set(self.fields.values())) == len(FIELDS), "field_ambiguous")

    def fresh(self, prepared):
        _, snapshot = prepared
        require(snapshot not in self.snapshots, "stale_observation")
        self.snapshots.add(snapshot)
        return prepared

    def verify(self, data, phase, op, label, target, condition):
        from jevdual.performance_receipt import exact_bursts

        receipt, wait = data.get("receipt") or {}, data.get("wait") or {}
        aid, effect = receipt.get("action_id"), receipt.get("effect")
        focus = condition == "focused"
        require(
            isinstance(aid, str) and aid and aid not in self.ids and receipt.get("dispatched") is True
            and (effect == "confirmed" or (focus and effect == "suspected_noop"))
            and wait.get("satisfied") is True and wait.get("matches") == 1
            and wait.get("condition") == condition and type(wait.get("observed_ns")) is int
            and (not focus or wait.get("rect")) and data.get("snapshot_id"), "effect_unconfirmed",
        )
        self.fresh((None, data["snapshot_id"]))
        if phase == "projects" or self.fields:
            self.bind_form(data["snapshot_id"])
        current = _trace(self.browser)
        ledger, gestures, log = [], [], []
        for old, new, part in zip(self.prior, current, (ledger, gestures, log), strict=True):
            require(new[:len(old)] == old, "trace_changed")
            part.extend(new[len(old):])
        if not self.ids:
            require(ledger and ledger[0]["what"] == "take_start"
                    and ledger[0]["take"] == self.browser.take_id, "take_unconfirmed")
            ledger.pop(0)
        require(
            len(ledger) >= 4 and len(gestures) == 1 and [r["kind"] for r in log] == ["do", "receipt"]
            and all(r["take"] == self.browser.take_id and r["action_id"] == aid
                    for r in ledger + gestures + log)
            and [r["what"] for r in ledger if r["what"] in ("action_start", "action_end")]
            == ["action_start", "action_end"] and ledger[0]["what"] == "action_start"
            and ledger[0]["command"] == "do" and ledger[-1]["what"] == "action_end",
            "action_trace_mismatch",
        )
        start, end, gesture, pending, record = ledger[0], ledger[-1], gestures[0], *log
        require(
            end["exit_code"] == 0 and end["status"] == "returned" and end["gesture_count"] == 1
            and end["dispatched"] is pending["dispatched"] is record["dispatched"] is True
            and end["application_effect"] == record["effect"] == effect
            and pending["op"] == op and pending["target_id"] == int(target) and pending["target_label"] == label
            and pending["mode"] == "browser" and not pending.get("error") and not pending.get("filmed_note")
            and not pending["secret"] and record["action"] == {
                k: v for k, v in pending.items() if k not in ("t", "step", "kind", "take")
            } and all(r["target"] == start["target"] for r in ledger),
            "action_trace_mismatch",
        )
        arrival = [r for r in ledger if r["what"] in ("pointer_arrived", "gesture_unassessed")]
        require(
            gesture["kind"] == "approach" and gesture["outcome"] == "arrived" and len(arrival) == 1
            and arrival[0]["gesture_id"] == gesture["gesture_id"]
            and all(g["gesture_id"] != gesture["gesture_id"] for g in self.prior[1]), "approach_unconfirmed",
        )
        matches = [r for r in ledger if r["what"] in ("observed", "appeared")]
        require(
            len(matches) == 1 and matches[0]["condition"] == condition
            and matches[0]["host_ns"] == wait["observed_ns"]
            and matches[0]["what"] == ("appeared" if condition == "result" else "observed"),
            "readback_unconfirmed",
        )
        wheel = [r for r in ledger if r["what"] in ("scrolling", "scrolled")]
        edits = [r for r in ledger if r["what"] in ("typing", "typed")]
        require((op == "scroll") == bool(wheel) and (op == "type") == bool(edits), "action_trace_mismatch")
        moved = None
        if wheel:
            require(
                [r["what"] for r in wheel] == ["scrolling", "scrolled"]
                and wheel[0]["wheel_events"] > 0 and wheel[0]["outcome"] == "complete"
                and wheel[1]["moved_px"] == workflow.WHEEL_PX, "wheel_unconfirmed",
            )
            moved = wheel[1]["moved_px"]
        if edits:
            require(
                exact_bursts(pending) and pending["intended"] == dict(FIELDS)[label]
                and [r["what"] for r in edits] == ["typing", "typed"]
                and edits[1]["basis"] == "settled_field" and edits[1]["bursts"] == pending["typing"]["planned"],
                "typing_unconfirmed",
            )
        if phase == "save":
            held = [r for r in ledger if r["what"] == "held"]
            require(
                len(held) == 1 and wait["observed_ns"] <= wait["hold_start_ns"] < wait["hold_end_ns"]
                and held[0]["hold_start_ns"] == wait["hold_start_ns"] and held[0]["host_ns"] == wait["hold_end_ns"],
                "hold_unconfirmed",
            )
        timing = _timing(ledger, op)
        step = {"stage": phase, "dispatched": True, "application_effect": effect,
                "arrival": arrival[0]["what"]}
        if op == "click":
            step["click_timing"] = timing
        transition = receipt.get("code") == "field_focus_changed"
        require((record.get("code") == "field_focus_changed") == transition
                and (focus or not transition), "focus_proof_mismatch")
        if focus:
            step["focus_observed"] = True
            if transition:
                require(effect == "confirmed" and timing in ("browser_ack", "return_only"), "focus_proof_mismatch")
                step["focus_transition"] = True
        self.steps.append(step)
        self.prior = current
        self.ids.add(aid)
        return moved


def _run(browser, evidence, report, check, first, *, before_command=None):
    # Only a guest that guards every in-take command itself can split the
    # preparatory custody check from the full post-dispatch inspection.
    precheck = check if before_command is None else before_command
    trail = Trail(browser, report)
    root = browser.root

    def prepare(op, label, *, probe=False):
        precheck()
        index = len(trail.steps) + 1
        if label in dict(FIELDS):
            prepared = _field_plan(browser, index, label, op, probe=probe)
            trail.bind_form(prepared[1])
            return trail.fresh(prepared)
        return trail.fresh(workflow._prepare(browser, index, op, label))

    def perform(phase, op, label, expected, condition, prepared=None):
        report["stage"] = phase
        target, snapshot = prepared or prepare(op, label)
        extras = []
        if op == "scroll":
            extras = ["down", str(workflow.WHEEL_PX)]
        elif op == "type":
            extras = [expected, "--ready", "focused"]
        if phase == "save":
            extras += ["--hold-ms", "500"]
        evidence.settled("same")
        precheck()
        sent = time.monotonic_ns()
        data = browser.command(
            "do", op, target, *extras, "--snapshot-id", snapshot, "--no-judge",
            "--until", expected, "--condition", condition, "--timeout", "5",
        )
        moved = trail.verify(data, phase, op, label, target, condition)
        check()
        observed = evidence.settled("same" if condition == "focused" else phase, since=sent, moved=moved)
        if condition == "result" and op == "click":
            view = workflow._look(browser)
            trail.fresh((None, view["snapshot_id"]))
            require(view["page_text"]["shown"].splitlines().count(expected) == 1, "result_missing")
            observed = evidence.settled("same", newer_than=observed["last_received_ns"])
        save(root / f"{phase}.json", observed)
        check()

    perform("orders", "click", "Orders", workflow.ANCHOR, "visible", trail.fresh(first))
    perform("panel", "scroll", workflow.ANCHOR, "Closed", "visible")
    perform("filter", "click", "Closed", FILTER_RESULT, "result")
    perform("projects", "click", "Projects", "Name", "visible")
    for label, value in FIELDS:
        report["stage"] = "focus_" + label
        prepared = prepare("type", label, probe=True)
        if prepared[0] is None:
            perform("focus_" + label, "click", label, label, "focused")
            prepared = prepare("type", label)
        perform(label, "type", label, value, "result", prepared)
    perform("save", "click", "Save", SAVE_RESULT, "result")
    require(_trace(browser) == trail.prior, "trace_changed")
    if all(signature[0] is not None for signature in trail.fields.values()):
        report["form_backend_identity"] = "matched"
    return trail.prior


def perform(options, browser, server, report, check_cancelled):
    """Run once inside the operator's existing exclusive, isolated reservation."""
    _registered(options, server)
    require(getattr(browser, "journey", False) is True, "journey_unregistered")
    report.update(stage="start", scope="engineering-only", form_backend_identity="unestablished")
    evidence = Evidence(server, options)
    root = browser.root
    check_cancelled()
    browser.start(evidence.url, options.profile)
    try:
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
        first = workflow._prepare(browser, 1, "click", "Orders")
        check_cancelled()
        report["stage"] = "record"
        with workflow.recorder(options, browser, evidence, report, check_cancelled) as check:
            report["stage"] = "begin"
            with browser.ledger():
                check()
                evidence.settled("same")
                previous = _run(browser, evidence, report, check, first)
            closed = _trace(browser)
            last = closed[0].pop()
            require(closed == previous and last["what"] == "take_end" and last["take"] == browser.take_id
                    and last["pending"] is False and last["interrupted"] is False, "trace_changed")
            report["stage"] = "capture_stop"
            check()
        report["recording_finalized"] = True
        final = evidence.settled("same")
        require(final["verified"] is True and all(final["checks"].values()), "save_unconfirmed")
        save(root / "after.json", final)
        report["fixture_verified"] = True
        report["stage"] = "done"
        check_cancelled()
        done = browser.command("done", "--no-judge")
        require(done.get("status") == "done" and done.get("judge_skipped") is True
                and done.get("effect_verification") == "not_asserted", "close_unconfirmed")
    except BaseException:
        with contextlib.suppress(Exception):
            save(root / "failure.json", evidence.snapshot())
        raise
