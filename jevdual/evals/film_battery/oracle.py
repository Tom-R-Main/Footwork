"""Read-only effect checks. This module never dispatches input or trusts a driver receipt."""

from __future__ import annotations

from hashlib import sha256

from .catalog import APPS, ORDERS, describe

NOTE = "Packing list\nBlue folder"
PROJECT = {"name": "Atlas", "city": "Lima"}
INVOICE = "LIME-24"
CARD = {"card": "Atlas", "to": "Doing"}


def _rows(status="All"):
    return [[ref, state] for ref, _, state, _ in ORDERS if status in ("All", state)]


def _csv_file():
    # Check the wire format independently of the app's CSV writer.
    lines = ["Order,Customer,Status,USD", *(",".join(map(str, row)) for row in ORDERS)]
    data = ("\r\n".join(lines) + "\r\n").encode()
    return {"orders.csv": {"size": len(data), "sha256": sha256(data).hexdigest()}}


def _steps(events):
    """Treat successive increasing prefixes as one edit, never a replacement or a second entry."""
    steps = []
    for event in events:
        kind, value = event["kind"], event["value"]
        if kind == "input":
            kind, value = value["field"], value["text"]
            if steps and steps[-1][0] == kind:
                previous = steps[-1][1]
                if not value.startswith(previous) or value == previous:
                    raise ValueError("non-monotonic edit")
                steps.pop()
            if not value:
                raise ValueError("empty edit")
        if kind == "panel" and steps and steps[-1][0] == "panel":
            steps.pop()  # wheel packets in one panel visit
        steps.append((kind, value))
    return steps


def _orders(initial, final, events, panel):
    data, shown = initial["data"], final["data"]
    status = "Closed" if panel else "Open"
    checks = {
        "all_orders": data["filter"] == "All"
        and data["rows"] == _rows()
        and data["panel"] == 0
        and data["selection"] is None,
        "open_visible": initial["targets"]["Open"]["visible"] is True,
        "filtered_rows": shown["filter"] == status and shown["rows"] == _rows(status),
        "exposed_at_selection": shown["selection"]["name"] == status
        and shown["selection"]["visible"] is True,
        "panel_offset": shown["panel"] > 0 if panel else shown["panel"] == 0,
        "sticky_header": data["headerY"] == shown["headerY"],
    }
    if panel:
        packets = [e for e in events if e["kind"] == "panel"]
        checks.update(
            below_fold=data["closedY"] >= data["fold"] and "Closed" not in initial["targets"],
            revealed=bool(packets)
            and packets[-1]["value"] == shown["panel"]
            and final["targets"]["Closed"]["visible"] is True,
        )
    return checks


def _judge(scenario, journey, app, before, after, events, artifacts):
    spec = describe(scenario, journey=journey)
    first, last = before["data"], after["data"]
    checks = {
        "setup": before["view"] == spec["view"] and before["app"] == app and before["active"] is True,
        "destination": after["view"] == spec["view"] and after["app"] == app,
        "viewport": before["viewport"] == after["viewport"],
        "page_fixed": before["page"] == after["page"] == 0 and all(e["page"] == 0 for e in events),
        "result_visible": after["active"] is True and after["visible"] is True,
        "named_result": after["result"] == spec["result"],
    }
    records, exports, library = [], {}, {}
    steps = _steps(events)
    if scenario in ("visible_filter", "panel_filter"):
        panel = scenario == "panel_filter"
        expected = [("filter", "Open")]
        if panel:
            expected = [
                ("panel", next((e["value"] for e in reversed(events) if e["kind"] == "panel"), 0)),
                ("filter", "Closed"),
            ]
        if journey:
            expected = [("navigate", "orders"), *expected, ("navigate", "projects")]
            checks["destination"] = after["view"] == "projects" and after["app"] == app
            initial = next(e["screen"] for e in events if e["kind"] == "navigate" and e["value"] == "orders")
            final = next(e["screen"] for e in events if e["kind"] == "filter")
            checks.update(_orders(initial, final, events, panel))
        else:
            checks.update(_orders(before, after, events, panel))
    if scenario == "multi_field" or journey:
        if journey:
            first = next(
                e["screen"]["data"] for e in events if e["kind"] == "navigate" and e["value"] == "projects"
            )
        else:
            expected = []
        expected.extend([("Name", "Atlas"), ("City", "Lima"), ("save-project", PROJECT)])
        records = [{"kind": "save-project", **PROJECT}]
        checks["blank_form"] = first == {"name": "", "city": "", "rows": []}
        checks["project"] = last["rows"] == [PROJECT]
    elif scenario == "multiline_document":
        expected = [("Note", NOTE), ("save-note", NOTE)]
        records = [{"kind": "save-note", "text": NOTE}]
        checks["blank_note"] = first == {"text": "", "recent": []}
        checks["lines"] = last == {"text": NOTE, "recent": [NOTE]}
    elif scenario == "drag_card":
        expected = [("drag", "Atlas"), ("move", CARD)]
        records = [{"kind": "move", **CARD}]
        checks["initial_card"] = first == {"To do": ["Atlas"], "Doing": [], "Done": []}
        checks["moved_card"] = last == {"To do": [], "Doing": ["Atlas"], "Done": []}
    elif scenario == "nested_menu":
        expected = [("menu", "View"), ("menu", "Theme"), ("theme", "Dark")]
        checks["light"] = first == {"theme": "Light", "menus": [], "dark": False}
        checks["dark_preview"] = last == {"theme": "Dark", "menus": [], "dark": True}
    elif scenario == "map_exploration":
        expected = [("pan", last["center"]), ("zoom", 2), ("select", "Pier")]
        checks["overview"] = first == {"center": [0, 0], "level": 1, "selected": ""}
        checks["east"] = last["center"][0] > 0
        checks["pier"] = last["selected"] == "Pier" and last["level"] == 2
    elif scenario == "export_file":
        expected = [("menu", "Export"), ("format", "CSV"), ("export", "orders.csv")]
        exports = _csv_file()
        checks["saved"] = first == {"file": "", "menu": ""} and last == {"file": "orders.csv", "menu": ""}
    elif scenario == "switch_apps":
        other = next(a for a in APPS if a != app)
        expected = [("switch", other), ("Reference note", INVOICE)]
        checks["destination"] = after["app"] == other and after["view"] == "inbox"
        checks["untouched_source"] = (
            first == {"reference": INVOICE, "note": ""} and last["reference"] == INVOICE
        )
        checks["note"] = last["note"] == INVOICE
    elif scenario == "recover_recording":
        expected = [
            ("failed-start", None),
            ("dismiss", None),
            ("source-ready", None),
            ("retry", None),
            ("stop", None),
            ("finalize", "take-1.webm"),
        ]
        checks["empty_library"] = first == {"stage": "idle", "active": False, "count": 0, "played": False}
        checks["failed_cleanly"] = (
            bool(events) and events[0]["kind"] == "failed-start" and events[0]["files"] == 0
        )
        checks["playable"] = last == {"stage": "saved", "active": False, "count": 1, "played": True}
        clip = artifacts["library"]["take-1.webm"]
        checks["clip_bytes"] = clip["size"] > 0 and events[-1]["clip_sha256"] == clip["sha256"]
        library = {"take-1.webm": clip}
    checks["ordered_once"] = steps == expected
    checks["reopened"] = artifacts == {"records": records, "exports": exports, "library": library}
    return checks


def check_effect(*, scenario, journey, app, before, after, events, artifacts) -> dict[str, bool]:
    """Missing or malformed observations never imply success, including mid-workflow."""
    try:
        return _judge(scenario, journey, app, before, after, events, artifacts)
    except (IndexError, KeyError, TypeError, ValueError, AttributeError, StopIteration):
        return {"complete_observations": False}
