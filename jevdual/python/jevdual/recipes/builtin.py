"""First-party recipes, kept as plain data and validated by the same schema as any other recipe.

They are candidates: exercised against synthetic observations in ``tests/test_recipes.py``, not
qualified on a live application. Nothing here names a real product, account or element ID.
"""

from __future__ import annotations

from typing import Any

_FIRST_PARTY = "footwork first-party"

BLOCK_EDITOR_REPLACE: dict[str, Any] = {
    "schema": 1,
    "id": "footwork.block-editor.replace-text",
    "version": "1.1.0",
    "title": "Replace a block editor's text and read it back exactly",
    "provenance": {
        "author": _FIRST_PARTY,
        "basis": "Suno lyrics work: an AX reader lost blank lines the app kept (notebook SUN28-SUN30); "
                 "readback must be exact and say when it cannot be.",
        "qualification": "candidate",
        "evidence": ["jevdual/tests/test_recipes.py"],
    },
    "match": {"modes": ["browser", "native"], "surface": "one editable multi-line text region (contenteditable or AX text area)"},
    "inputs": {"text": {"kind": "text", "max_chars": 20000, "multiline": True}},
    "targets": {
        "editor": {"role": ["textbox", "AXTextArea"], "operation": "type"},
    },
    "stages": [{"op": "type", "target": "editor", "text": "$text"}],
    "postcondition": {"kind": "structured_text_exact", "target": "editor", "input": "text"},
    "limitations": [
        "Selects the single editable text region of the observation; narrow with --section when there are several.",
        ("Exactness is limited by the observation: a truncated, clipped (browser route at 200 characters) or "
         "absent value is reported unreadable, never matched."),
        "Current browser observations collapse whitespace. Their saved values cannot establish exact text.",
        "CRLF and CR become LF. Trailing whitespace and blank lines count.",
        "Block structure means lines split on LF; rich formatting, block types and embeds are not read.",
    ],
}

MAP_ZOOM_IN: dict[str, Any] = {
    "schema": 1,
    "id": "footwork.map.zoom-in",
    "version": "1.1.0",
    "title": "Zoom a web map in with its own control and verify the viewport from the URL",
    "provenance": {
        "author": _FIRST_PARTY,
        "basis": "Viewport state is read from the page URL, never from pointer position or movement.",
        "qualification": "candidate",
        "evidence": ["jevdual/tests/test_recipes.py"],
    },
    "match": {"modes": ["browser"], "surface": "web map exposing #map=ZOOM/LAT/LON in its URL and a 'Zoom in' button"},
    "targets": {
        "zoom_in": {"role": ["button"], "label": {"match": "equals", "text": "Zoom in"}, "operation": "click"},
    },
    "stages": [{"op": "click", "target": "zoom_in"}],
    "postcondition": {
        "kind": "viewport_change",
        "readout": {"source": "url"},
        "format": "hash_zoom_lat_lon",
        "expect": {"zoom": "increase", "center": "any"},
    },
    "limitations": [
        "Maps that do not write the viewport to the URL hash are unreadable to this recipe.",
        "A late update after the next look reads as absent at the bound, not as refuted.",
    ],
}

MAP_PAN_SCROLL: dict[str, Any] = {
    "schema": 1,
    "id": "footwork.map.pan-scroll",
    "version": "1.0.0",
    "title": "Pan a web map by scrolling its map region and verify the center moved",
    "provenance": {
        "author": _FIRST_PARTY,
        "basis": "Viewport state is read from the page URL; pointer movement alone never confirms a pan.",
        "qualification": "candidate",
        "evidence": ["jevdual/tests/test_recipes.py"],
    },
    "match": {"modes": ["browser"], "surface": "web map region labelled as a map, viewport in #map=ZOOM/LAT/LON"},
    "targets": {
        "map": {"role": ["application", "region", "group", "figure"],
                "label": {"match": "contains", "text": "map"}, "operation": "scroll"},
    },
    "stages": [{"op": "scroll", "target": "map", "direction": "right"}],
    "postcondition": {
        "kind": "viewport_change",
        "readout": {"source": "url"},
        "format": "hash_zoom_lat_lon",
        "expect": {"zoom": "unchanged", "center": "moved", "min_center_shift": 0.0001},
    },
    "limitations": [
        "Some maps zoom rather than pan on scroll; the verifier then reports a zoom change as a mismatch.",
    ],
}

MAP_ZOOM_IN_READOUT: dict[str, Any] = {
    "schema": 1,
    "id": "footwork.map.zoom-in-readout",
    "version": "1.1.0",
    "title": "Zoom a map in and verify from an on-screen coordinate readout",
    "provenance": {
        "author": _FIRST_PARTY,
        "basis": "For maps (native or web) that show 'LAT, LON' and 'zoom N' in an observed text element.",
        "qualification": "candidate",
        "evidence": ["jevdual/tests/test_recipes.py"],
    },
    "match": {"modes": ["browser", "native"], "surface": "map with a 'Zoom in' button and a visible coordinate/zoom readout"},
    "targets": {
        "zoom_in": {"role": ["button", "AXButton"], "label": {"match": "equals", "text": "Zoom in"},
                    "operation": "click"},
        "readout": {"role": ["status", "text", "statictext", "AXStaticText"],
                    "label": {"match": "contains", "text": "zoom"}},
    },
    "stages": [{"op": "click", "target": "zoom_in"}],
    "postcondition": {
        "kind": "viewport_change",
        "readout": {"source": "target", "target": "readout", "part": "label"},
        "format": "text_lat_lon_zoom",
        "expect": {"zoom": "increase", "center": "any"},
    },
    "limitations": [
        "A readout rounded to few decimals may hide a small center change; zoom is the verified quantity.",
    ],
}

MAP_PAN_RIGHT: dict[str, Any] = {
    "schema": 1,
    "id": "footwork.map.pan-right",
    "version": "1.0.0",
    "title": "Pan east with an explicit map control and check the new longitude",
    "provenance": {
        "author": _FIRST_PARTY,
        "basis": "Use a dedicated directional button only when the application provides it.",
        "qualification": "candidate",
        "evidence": ["jevdual/tests/test_recipes.py"],
    },
    "match": {"modes": ["browser"], "surface": "map with Pan right button and a #map=ZOOM/LAT/LON URL"},
    "targets": {
        "east": {"role": ["button"], "label": {"match": "equals", "text": "Pan right"}, "operation": "click"},
    },
    "stages": [{"op": "click", "target": "east"}],
    "postcondition": {
        "kind": "viewport_change",
        "readout": {"source": "url"},
        "format": "hash_zoom_lat_lon",
        "expect": {"zoom": "unchanged", "center": "east", "min_center_shift": 0.0001},
    },
    "limitations": [
        "Requires unchanged latitude and zoom. An ambiguous half-turn or an unreported center cannot confirm.",
        "Only the named button is used. This recipe does not test scrolling.",
    ],
}

BUILTIN: tuple[dict[str, Any], ...] = (
    BLOCK_EDITOR_REPLACE, MAP_ZOOM_IN, MAP_PAN_SCROLL, MAP_ZOOM_IN_READOUT, MAP_PAN_RIGHT,
)
