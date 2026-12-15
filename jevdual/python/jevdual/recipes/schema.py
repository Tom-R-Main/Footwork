"""Strict validation of data-only app recipes (schema 1).

A recipe is JSON data: an app/origin match, provenance, declared inputs, target selectors by role,
label and section, stages of already-supported ``footwork do`` operations and one postcondition.
Every object has a closed key set. A recipe cannot carry an element ID, a coordinate, a route, a
driver, a grant, a posture or literal text to type; typed text comes only from a declared input
supplied at plan time. Validation grants nothing: a valid recipe is a plan template, not authority.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass
from typing import Any

from .errors import RecipeError, require

SCHEMA_VERSION = 1

#: ``footwork do`` operations a recipe may plan. Excluded on purpose: ``hotkey`` (foreground chord),
#: ``menu`` (menu-bar path), ``navigate`` (changes scope), ``drag``/``move`` (durable or two-target),
#: ``hover`` (pointer-only, no app effect to verify).
OPERATIONS = ("click", "type", "append", "enter", "scroll", "key")
TARGETED = {"click", "type", "append", "enter"}
TEXT_OPERATIONS = {"type", "append"}
SCROLL_DIRECTIONS = ("up", "down", "left", "right")
#: plain, unmodified navigation keys only; no modifier chords
KEYS = ("Up", "Down", "Left", "Right", "PageUp", "PageDown", "Home", "End", "Escape", "Tab", "Return")
MODES = ("native", "browser")
MATCH_KINDS = ("equals", "prefix", "contains")
QUALIFICATION = ("candidate", "qualified", "failed")
POSTCONDITIONS = ("structured_text_exact", "viewport_change")
VIEWPORT_FORMATS = ("at_lat_lon_zoom", "hash_zoom_lat_lon", "text_lat_lon_zoom")
VIEWPORT_SOURCES = ("url", "target")
EXPECT_ZOOM = ("increase", "decrease", "unchanged", "any")
EXPECT_CENTER = ("moved", "unchanged", "any", "east")
MAX_STAGES = 4
MAX_TARGETS = 8
MAX_INPUT_CHARS = 20_000
MAX_RECIPE_BYTES = 64_000

#: fields that would carry authority, a route or a raw target into a recipe; named so the refusal
#: says why rather than only that the key is unknown
FORBIDDEN_FIELDS = frozenset({
    "authorize", "authorized", "grant", "grants", "posture", "route", "driver", "provider",
    "click_delivery", "web_text_delivery", "web_text_range", "no_judge", "settle", "token",
    "authority", "x", "y", "coordinates", "coordinate", "point", "points", "rect", "bounds",
    "element_id", "target_id", "ids", "pid", "window_id", "tab", "browser_tab", "secret",
    "secrets", "disclose", "foreground",
})

_SLUG = re.compile(r"^[a-z0-9]+(?:[.-][a-z0-9]+)+$")
_NAME = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
_SEMVER = re.compile(r"^\d{1,4}\.\d{1,4}\.\d{1,4}$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ORIGIN = re.compile(r"^https?://[a-z0-9.-]+(?::\d{1,5})?$")
_DIGITS = re.compile(r"^\s*#?\d+\s*$")
_PLACEHOLDER = re.compile(r"\{[A-Za-z_][A-Za-z0-9_]*\}")


def _closed(obj: Any, where: str, required: set[str], optional: set[str] = frozenset()) -> dict:
    require(isinstance(obj, dict), "invalid_type", f"{where} must be an object")
    for key in obj:
        require(isinstance(key, str), "invalid_type", f"{where} key")
        if key in FORBIDDEN_FIELDS and key not in required | optional:
            raise RecipeError("forbidden_field", f"{where}.{key}")
        require(key in required | optional, "unknown_field", f"{where}.{key}")
    missing = sorted(required - set(obj))
    require(not missing, "missing_field", f"{where}.{','.join(missing)}")
    return obj


def _text(value: Any, where: str, *, limit: int = 200, allow_empty: bool = False) -> str:
    require(isinstance(value, str), "invalid_type", f"{where} must be a string")
    require(allow_empty or bool(value.strip()), "empty_text", where)
    require(len(value) <= limit, "text_too_long", where)
    require("\x00" not in value, "invalid_text", where)
    return value


def _texts(value: Any, where: str, *, limit: int = 8, allow_empty_list: bool = False) -> tuple[str, ...]:
    require(isinstance(value, list), "invalid_type", f"{where} must be a list")
    require(allow_empty_list or bool(value), "empty_list", where)
    require(len(value) <= limit, "list_too_long", where)
    out = tuple(_text(v, f"{where}[{i}]") for i, v in enumerate(value))
    require(len(set(out)) == len(out), "duplicate_entry", where)
    return out


def _no_raw_id(text: str, where: str) -> None:
    require(not _DIGITS.match(text), "raw_id_in_recipe", where)


def _match(obj: Any, where: str) -> dict:
    _closed(obj, where, {"match", "text"})
    require(obj["match"] in MATCH_KINDS, "invalid_match", where)
    text = _text(obj["text"], f"{where}.text")
    _no_raw_id(text, f"{where}.text")
    require(not _PLACEHOLDER.search(text) and not text.startswith("@"), "placeholder_in_recipe", where)
    return {"match": obj["match"], "text": text}


@dataclass(frozen=True)
class Recipe:
    """A validated recipe. ``data`` is the exact validated mapping; ``sha256`` binds its content."""

    data: dict[str, Any]
    sha256: str

    @property
    def id(self) -> str:
        return self.data["id"]

    @property
    def version(self) -> str:
        return self.data["version"]

    @property
    def stages(self) -> list[dict[str, Any]]:
        return self.data["stages"]

    @property
    def targets(self) -> dict[str, dict[str, Any]]:
        return self.data["targets"]

    @property
    def inputs(self) -> dict[str, dict[str, Any]]:
        return self.data.get("inputs", {})

    @property
    def postcondition(self) -> dict[str, Any]:
        return self.data["postcondition"]


def canonical_sha256(data: dict[str, Any]) -> str:
    raw = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def validate_recipe(data: Any) -> Recipe:
    """Validate one recipe mapping; raises :class:`RecipeError` with a typed code."""
    _closed(data, "recipe",
            {"schema", "id", "version", "title", "provenance", "match", "targets", "stages", "postcondition"},
            {"inputs", "limitations"})
    require(type(data["schema"]) is int and data["schema"] == SCHEMA_VERSION, "unsupported_schema")
    require(isinstance(data["id"], str) and bool(_SLUG.match(data["id"])) and len(data["id"]) <= 80,
            "invalid_recipe_id")
    require(isinstance(data["version"], str) and bool(_SEMVER.match(data["version"])), "invalid_version")
    _text(data["title"], "title", limit=120)

    prov = _closed(data["provenance"], "provenance", {"author", "basis", "qualification"},
                   {"qualified_on", "evidence"})
    _text(prov["author"], "provenance.author", limit=80)
    _text(prov["basis"], "provenance.basis", limit=400)
    require(prov["qualification"] in QUALIFICATION, "invalid_qualification")
    if prov["qualification"] == "qualified":
        require(isinstance(prov.get("qualified_on"), str) and bool(_DATE.match(prov["qualified_on"]))
                and bool(prov.get("evidence")), "qualification_unsupported",
                "a qualified recipe names its date and evidence")
    if "qualified_on" in prov and prov["qualified_on"] is not None:
        require(isinstance(prov["qualified_on"], str) and bool(_DATE.match(prov["qualified_on"])),
                "invalid_date", "provenance.qualified_on")
    if "evidence" in prov:
        _texts(prov["evidence"], "provenance.evidence", limit=10, allow_empty_list=True)

    match = _closed(data["match"], "match", {"modes", "surface"}, {"apps", "origins"})
    modes = _texts(match["modes"], "match.modes", limit=2)
    require(all(m in MODES for m in modes), "invalid_mode")
    _text(match["surface"], "match.surface", limit=200)
    if "apps" in match:
        _texts(match["apps"], "match.apps")
    if "origins" in match:
        origins = _texts(match["origins"], "match.origins")
        require(all(_ORIGIN.match(o) for o in origins), "invalid_origin")
        require("browser" in modes, "invalid_origin", "origins apply to browser mode")

    inputs = data.get("inputs", {})
    require(isinstance(inputs, dict) and len(inputs) <= 4, "invalid_type", "inputs")
    for name, spec in inputs.items():
        require(isinstance(name, str) and bool(_NAME.match(name)), "invalid_name", f"inputs.{name}")
        _closed(spec, f"inputs.{name}", {"kind", "max_chars", "multiline"})
        require(spec["kind"] == "text", "invalid_input_kind", name)
        require(type(spec["max_chars"]) is int and 0 < spec["max_chars"] <= MAX_INPUT_CHARS,
                "invalid_limit", f"inputs.{name}.max_chars")
        require(type(spec["multiline"]) is bool, "invalid_type", f"inputs.{name}.multiline")

    targets = data["targets"]
    require(isinstance(targets, dict) and 0 < len(targets) <= MAX_TARGETS, "invalid_targets")
    for name, spec in targets.items():
        require(isinstance(name, str) and bool(_NAME.match(name)), "invalid_name", f"targets.{name}")
        where = f"targets.{name}"
        _closed(spec, where, {"role"}, {"label", "section", "operation"})
        for role in _texts(spec["role"], f"{where}.role"):
            _no_raw_id(role, f"{where}.role")
        if "label" in spec:
            _match(spec["label"], f"{where}.label")
        if "section" in spec:
            _match(spec["section"], f"{where}.section")
        if "operation" in spec:
            require(spec["operation"] in OPERATIONS, "unsupported_operation", f"{where}.operation")

    stages = data["stages"]
    require(isinstance(stages, list) and 0 < len(stages) <= MAX_STAGES, "invalid_stages")
    used_targets: set[str] = set()
    used_inputs: set[str] = set()
    for i, stage in enumerate(stages):
        where = f"stages[{i}]"
        _closed(stage, where, {"op"}, {"target", "text", "direction", "keys"})
        op = stage["op"]
        require(op in OPERATIONS, "unsupported_operation", f"{where}.op")
        target = stage.get("target")
        if op in TARGETED:
            require(target is not None, "missing_field", f"{where}.target")
        if op == "key":
            require(target is None, "unknown_field", f"{where}.target")
        if target is not None:
            require(isinstance(target, str), "raw_id_in_recipe" if type(target) is int else "invalid_type",
                    f"{where}.target")
            _no_raw_id(target, f"{where}.target")
            require(target in targets, "undeclared_target", f"{where}.target")
            used_targets.add(target)
        if op in TEXT_OPERATIONS:
            text = stage.get("text")
            require(isinstance(text, str) and text.startswith("$") and text[1:] in inputs,
                    "literal_text_refused", f"{where}.text must name a declared input as $name")
            used_inputs.add(text[1:])
        else:
            require("text" not in stage, "unknown_field", f"{where}.text")
        if op == "scroll":
            require(stage.get("direction") in SCROLL_DIRECTIONS, "invalid_direction", where)
        else:
            require("direction" not in stage, "unknown_field", f"{where}.direction")
        if op == "key":
            keys = stage.get("keys")
            require(isinstance(keys, list) and len(keys) == 1 and keys[0] in KEYS, "unsupported_key", where)
        else:
            require("keys" not in stage, "unknown_field", f"{where}.keys")

    post = data["postcondition"]
    require(isinstance(post, dict) and post.get("kind") in POSTCONDITIONS, "unsupported_postcondition")
    if post["kind"] == "structured_text_exact":
        _closed(post, "postcondition", {"kind", "target", "input"})
        require(post["target"] in targets, "undeclared_target", "postcondition.target")
        require(post["input"] in inputs, "undeclared_input", "postcondition.input")
        require(post["input"] in used_inputs, "unused_input", "postcondition.input")
    else:
        _closed(post, "postcondition", {"kind", "readout", "format", "expect"})
        readout = _closed(post["readout"], "postcondition.readout", {"source"}, {"target", "part"})
        require(readout["source"] in VIEWPORT_SOURCES, "invalid_readout")
        if readout["source"] == "target":
            require(readout.get("target") in targets, "undeclared_target", "postcondition.readout.target")
            require(readout.get("part", "value") in ("value", "label"), "invalid_readout")
        else:
            require("target" not in readout and "part" not in readout, "invalid_readout")
            require("browser" in modes, "invalid_readout", "url readout needs browser mode")
        require(post["format"] in VIEWPORT_FORMATS, "invalid_format")
        expect = _closed(post["expect"], "postcondition.expect", {"zoom", "center"}, {"min_center_shift"})
        require(expect["zoom"] in EXPECT_ZOOM and expect["center"] in EXPECT_CENTER, "invalid_expectation")
        require(not (expect["zoom"] == "any" and expect["center"] == "any"), "invalid_expectation",
                "a viewport postcondition must expect some change or stability")
        shift = expect.get("min_center_shift", 0.0)
        require(type(shift) in (int, float) and math.isfinite(shift) and 0 <= shift <= 10,
                "invalid_limit", "postcondition.expect.min_center_shift")

    unused = sorted(set(inputs) - used_inputs)
    require(not unused, "unused_input", ",".join(unused))
    if "limitations" in data:
        _texts(data["limitations"], "limitations", limit=12, allow_empty_list=True)
        for i, item in enumerate(data["limitations"]):
            _text(item, f"limitations[{i}]", limit=400)
    try:
        sha = canonical_sha256(data)
    except (TypeError, ValueError):
        raise RecipeError("invalid_type", "recipe must be plain JSON") from None
    return Recipe(data=data, sha256=sha)


def load_recipe_json(raw: bytes | str) -> Recipe:
    """Parse JSON text strictly (no duplicate keys, no NaN) and validate it."""
    if isinstance(raw, bytes):
        require(len(raw) <= MAX_RECIPE_BYTES, "recipe_too_large")
        try:
            raw = raw.decode("utf-8")
        except UnicodeDecodeError:
            raise RecipeError("invalid_json") from None
    require(len(raw.encode()) <= MAX_RECIPE_BYTES, "recipe_too_large")

    def unique(pairs):
        out: dict[str, Any] = {}
        for key, value in pairs:
            require(key not in out, "duplicate_field", key)
            out[key] = value
        return out

    def no_constant(name: str):
        raise RecipeError("invalid_json", f"non-finite number {name}")

    try:
        data = json.loads(raw, object_pairs_hook=unique, parse_constant=no_constant)
    except RecipeError:
        raise
    except ValueError:
        raise RecipeError("invalid_json") from None
    return validate_recipe(data)
