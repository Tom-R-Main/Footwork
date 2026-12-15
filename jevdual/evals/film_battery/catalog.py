"""Public fixture inventory. Control names are observation hints, never element IDs."""

from __future__ import annotations

from dataclasses import asdict, dataclass

APPS = ("harbor", "folio")
# The order and contents are fixed across app, method and repetition.
ORDERS = (
    ("LH-1042", "Cedar Press", "Open", 280),
    ("LH-1041", "Field Notes", "Closed", 420),
    ("LH-1040", "Oak Studio", "Closed", 165),
    ("LH-1039", "Salt & Pine", "Open", 740),
    ("LH-1038", "Paper Mill", "Closed", 380),
    ("LH-1037", "Meridian", "Closed", 215),
    ("LH-1036", "East Wharf", "Open", 460),
    ("LH-1035", "Forest Club", "Closed", 525),
    ("LH-1034", "Alpine Goods", "Closed", 640),
    ("LH-1033", "Lake House", "Open", 130),
    ("LH-1032", "Sunday Books", "Closed", 845),
    ("LH-1031", "Elm Works", "Closed", 310),
)


@dataclass(frozen=True)
class Scenario:
    view: str
    targets: tuple[str, ...]
    result: str
    scope: str = "local-ui"


SCENARIOS = {
    "visible_filter": Scenario("orders", ("Open",), "4 open orders"),
    "panel_filter": Scenario("orders", ("Filters", "Closed"), "8 closed orders"),
    "multi_field": Scenario("projects", ("Name", "City", "Save"), "Atlas · Lima"),
    "multiline_document": Scenario("notes", ("Note", "Save"), "Packing list\nBlue folder"),
    "drag_card": Scenario("board", ("Atlas", "Doing"), "Atlas in Doing"),
    "nested_menu": Scenario("preview", ("View", "Theme", "Dark"), "Dark preview"),
    "map_exploration": Scenario("map", ("Pan east", "Zoom in", "Pier"), "Pier"),
    "export_file": Scenario(
        "reports", ("Export", "CSV", "Save orders.csv"), "orders.csv saved", "scratch-directory"
    ),
    "switch_apps": Scenario(
        "invoice", ("Invoice reference", "Switch apps", "Reference note"), "LIME-24", "same-tab-switch"
    ),
    "recover_recording": Scenario(
        "studio", ("Start", "Dismiss", "Retry", "Stop"), "1 recording saved", "synthetic-video"
    ),
}

# An engineering exercise across the same screens, outside the study's ten task IDs.
JOURNEY = Scenario(
    "overview",
    ("Orders", "Filters", "Closed", "Projects", "Name", "City", "Save"),
    "Atlas · Lima",
    "engineering-only",
)

# Directions for an operator, never a grant to dispatch. Reacquire every target on the live page.
_ACTIONS = {
    "Filters": {"op": "scroll", "dy": 400, "until_visible": "Closed"},
    "Name": {"op": "type", "text": "Atlas"},
    "City": {"op": "type", "text": "Lima"},
    "Note": {"op": "type", "text": "Packing list\nBlue folder"},
    "Atlas": {"op": "drag", "to": "Doing"},
    "Theme": {"op": "hover_or_click"},
    "Invoice reference": {"op": "read"},
    "Reference note": {"op": "type", "from": "Invoice reference"},
}


def describe(scenario: str, *, journey: bool = False) -> dict:
    if journey and scenario != "panel_filter":
        raise ValueError("the combined route starts with panel_filter")
    spec = JOURNEY if journey else SCENARIOS[scenario]
    actions = [
        {"target": name, **_ACTIONS.get(name, {"op": "click"})} for name in spec.targets if name != "Doing"
    ]
    return {"id": scenario, "journey": journey, "actions": actions, **asdict(spec)}
