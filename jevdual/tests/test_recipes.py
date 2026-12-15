"""Data-only app recipes (FWRP1): strict schema, fresh-ID planning, drift refusal, exact verifiers and
advisory proposals. Synthetic sessions only: no live desktop, browser, account or network."""

from __future__ import annotations

import argparse
import asyncio
import copy
import hashlib
import io
import json
import os
import uuid
from pathlib import Path

import pytest
from jevdual.recipes import RecipeError, add_parser, validate_recipe
from jevdual.recipes.builtin import BLOCK_EDITOR_REPLACE, BUILTIN, MAP_PAN_SCROLL, MAP_ZOOM_IN
from jevdual.recipes.observation import load_observation
from jevdual.recipes.plan import (
    builtin_recipes,
    check_plan,
    load_plan,
    make_plan,
    resolve_recipe,
    verify_plan,
)
from jevdual.recipes.proposals import suggest_regions
from jevdual.recipes.schema import load_recipe_json
from jevdual.recipes.verify import Viewport, parse_viewport, verify_structured_text, verify_viewport
from jevdual.session import SessionState

# ---------------------------------------------------------------- fixtures


def _cand(id, label, role, ops, **extra):
    return {"id": id, "label": label, "role": role, "operations": list(ops), "value": None, **extra}


def _session(tmp_path: Path, *, mode="browser", url="https://maps.example.test/#map=12/51.5000/-0.1200",
             candidates=(), secret=False, app="Google Chrome") -> Path:
    d = (tmp_path / f"s-{uuid.uuid4().hex[:6]}").resolve()
    d.mkdir()
    state = SessionState(dir=str(d), app=app, pid=4242, window_id=77, task="synthetic", mode=mode,
                         browser_tab="tab-1" if mode == "browser" else "", session_id="sid-1")
    state.last_url = url
    state.last_title = "Synthetic"
    state.last_candidates = [dict(c) for c in candidates]
    state.last_snapshot = "snap-" + uuid.uuid4().hex[:8]
    state.visual_generation = uuid.uuid4().hex
    state.secret_names = ["PASSWORD"] if secret else []
    state.save()
    return d


def _observe(d: Path, **changes) -> None:
    """What a later `look` does to the saved state: a new generation and new candidates/URL."""
    state = SessionState.load(d)
    for key, value in changes.items():
        setattr(state, key, value)
    state.visual_generation = uuid.uuid4().hex
    state.last_snapshot = "snap-" + uuid.uuid4().hex[:8]
    state.save()


EDITOR = [_cand(3, "Title", "textbox", ["type", "click"], section="Header"),
          _cand(9, "Body", "textbox", ["type", "append", "click"], section="Document"),
          _cand(12, "Publish", "button", ["click"])]
MAP = [_cand(5, "Zoom in", "button", ["click"]), _cand(6, "Zoom out", "button", ["click"]),
       _cand(8, "Interactive map", "region", ["scroll"])]


def _recipe(**over):
    data = copy.deepcopy(MAP_ZOOM_IN)
    data.update(over)
    return data


# ---------------------------------------------------------------- schema


def test_first_party_recipes_validate_and_hash_stably():
    recipes = builtin_recipes()
    assert set(recipes) == {d["id"] for d in BUILTIN}
    for data in BUILTIN:
        assert validate_recipe(copy.deepcopy(data)).sha256 == recipes[data["id"]].sha256
        assert data["provenance"]["qualification"] == "candidate"


@pytest.mark.parametrize("mutate, code", [
    (lambda d: d.update(extra=1), "unknown_field"),
    (lambda d: d["targets"]["zoom_in"].update(x=10), "forbidden_field"),
    (lambda d: d["targets"]["zoom_in"].update(element_id=5), "forbidden_field"),
    (lambda d: d["stages"][0].update(route="trusted"), "forbidden_field"),
    (lambda d: d.update(authorize="Publish"), "forbidden_field"),
    (lambda d: d["match"].update(posture="foreground"), "forbidden_field"),
    (lambda d: d["stages"][0].update(target=5), "raw_id_in_recipe"),
    (lambda d: d["stages"][0].update(target="5"), "raw_id_in_recipe"),
    (lambda d: d["targets"]["zoom_in"].update(label={"match": "equals", "text": "#12"}), "raw_id_in_recipe"),
    (lambda d: d["stages"][0].update(op="hotkey"), "unsupported_operation"),
    (lambda d: d["stages"][0].update(op="navigate"), "unsupported_operation"),
    (lambda d: d["stages"].__setitem__(0, {"op": "key", "keys": ["cmd", "s"]}), "unsupported_key"),
    (lambda d: d["stages"][0].update(target="missing"), "undeclared_target"),
    (lambda d: d["provenance"].update(qualification="qualified"), "qualification_unsupported"),
    (lambda d: d.update(schema=2), "unsupported_schema"),
    (lambda d: d["targets"]["zoom_in"]["label"].update(match="regex"), "invalid_match"),
    (lambda d: d["postcondition"]["expect"].update(zoom="any", center="any"), "invalid_expectation"),
    (lambda d: d["match"].update(origins=["file:///etc"]), "invalid_origin"),
])
def test_validator_refuses_authority_ids_and_unsupported_shapes(mutate, code):
    data = _recipe()
    mutate(data)
    with pytest.raises(RecipeError) as err:
        validate_recipe(data)
    assert err.value.code == code


def test_typed_text_must_come_from_a_declared_input():
    data = copy.deepcopy(BLOCK_EDITOR_REPLACE)
    data["stages"][0]["text"] = "hello"
    with pytest.raises(RecipeError) as err:
        validate_recipe(data)
    assert err.value.code == "literal_text_refused"


def test_json_loader_refuses_duplicates_nan_and_oversize():
    raw = json.dumps(MAP_ZOOM_IN)
    assert load_recipe_json(raw).id == "footwork.map.zoom-in"
    for bad, code in [(raw[:-1] + ', "id": "x.y"}', "duplicate_field"),
                      (b"{" + b" " * 70_000 + b"}", "recipe_too_large")]:
        with pytest.raises(RecipeError) as err:
            load_recipe_json(bad)
        assert err.value.code == code
    nan = json.dumps(MAP_PAN_SCROLL).replace("0.0001", "NaN")
    with pytest.raises(RecipeError) as err:
        load_recipe_json(nan)
    assert err.value.code == "invalid_json"


# ---------------------------------------------------------------- selection and planning


def _plan(recipe_id, d, **kw):
    recipe, source = resolve_recipe(recipe_id, None)
    return recipe, make_plan(recipe, source, d, **kw)


def test_block_editor_plan_uses_fresh_id_and_only_existing_commands(tmp_path):
    d = _session(tmp_path, candidates=EDITOR)
    text = "- first line\n\n\nthird paragraph  \n"
    _, plan = _plan("footwork.block-editor.replace-text", d, inputs={"text": text},
                         sections={"editor": "Document"})
    do, look, verify = plan["commands"]
    assert do == ["footwork", "do", "--session", str(d), "--snapshot-id", plan["generation"]["snapshot"],
                  "--", "type", "9", text]
    assert look == ["footwork", "look", "--session", str(d)]
    assert verify[:3] == ["footwork", "recipe", "verify"]
    assert plan["targets"]["editor"]["id"] == 9
    assert Path(plan["path"]).stat().st_mode & 0o777 == 0o600
    assert (d / "recipes").stat().st_mode & 0o777 == 0o700
    # the plan's argv parses under the product parser to the same words `do` executes
    from jevdual.cli import build_parser

    args = build_parser().parse_args(do[1:])
    assert args.words == ["type", "9", text]


def test_ambiguous_missing_and_inoperable_targets_are_told_apart(tmp_path):
    d = _session(tmp_path, candidates=EDITOR)
    with pytest.raises(RecipeError) as err:
        _plan("footwork.block-editor.replace-text", d, inputs={"text": "x"})
    assert err.value.code == "target_ambiguous"
    d2 = _session(tmp_path, candidates=[c for c in EDITOR if c["role"] != "textbox"])
    with pytest.raises(RecipeError) as err:
        _plan("footwork.block-editor.replace-text", d2, inputs={"text": "x"})
    assert err.value.code == "target_missing"
    d3 = _session(tmp_path, candidates=[_cand(9, "Body", "textbox", ["click"])])
    with pytest.raises(RecipeError) as err:
        _plan("footwork.block-editor.replace-text", d3, inputs={"text": "x"})
    assert err.value.code == "target_operation_unavailable"


@pytest.mark.parametrize("text, code", [("{PASSWORD}", "input_placeholder_refused"),
                                        ("@carried", "input_placeholder_refused"),
                                        ("x" * 20_001, "input_too_long")])
def test_inputs_cannot_route_secrets_or_carried_values(tmp_path, text, code):
    d = _session(tmp_path, candidates=EDITOR)
    with pytest.raises(RecipeError) as err:
        _plan("footwork.block-editor.replace-text", d, inputs={"text": text}, sections={"editor": "Document"})
    assert err.value.code == code


def test_plan_refuses_without_observation_pending_receipt_or_wrong_mode(tmp_path):
    d = _session(tmp_path, candidates=())
    with pytest.raises(RecipeError) as err:
        _plan("footwork.map.zoom-in", d)
    assert err.value.code == "observation_required"
    d = _session(tmp_path, candidates=MAP)
    _observe(d, pending={"line": "click 5"})
    with pytest.raises(RecipeError) as err:
        _plan("footwork.map.zoom-in", d)
    assert err.value.code == "action_pending_receipt"
    d = _session(tmp_path, candidates=MAP, mode="native")
    with pytest.raises(RecipeError) as err:
        _plan("footwork.map.zoom-in", d)
    assert err.value.code == "recipe_mode_mismatch"


# ---------------------------------------------------------------- drift


def test_plan_check_refuses_generation_scope_and_recipe_drift(tmp_path, monkeypatch):
    d = _session(tmp_path, candidates=MAP)
    recipe, plan = _plan("footwork.map.zoom-in", d)
    stored = load_plan(Path(plan["path"]), d)
    assert check_plan(recipe, stored, d)["status"] == "current"

    _observe(d)  # any later observation retires the IDs
    with pytest.raises(RecipeError) as err:
        check_plan(recipe, stored, d)
    assert err.value.code == "generation_changed"

    recipe, plan = _plan("footwork.map.zoom-in", d)
    stored = load_plan(Path(plan["path"]), d)
    state = SessionState.load(d)
    state.window_id = 78  # rebound window, same generation
    state.save()
    with pytest.raises(RecipeError) as err:
        check_plan(recipe, stored, d)
    assert err.value.code == "scope_changed"

    d = _session(tmp_path, candidates=MAP)
    recipe, plan = _plan("footwork.map.zoom-in", d)
    stored = load_plan(Path(plan["path"]), d)
    _observe(d, last_url="https://other.example.test/#map=12/51.5000/-0.1200")
    with pytest.raises(RecipeError) as err:
        verify_plan(recipe, stored, d)
    assert err.value.code == "scope_changed"  # origin drift

    d = _session(tmp_path, candidates=MAP)
    recipe, plan = _plan("footwork.map.zoom-in", d)
    stored = load_plan(Path(plan["path"]), d)
    changed = validate_recipe({**copy.deepcopy(MAP_ZOOM_IN), "version": "1.0.1"})
    with pytest.raises(RecipeError) as err:
        check_plan(changed, stored, d)
    assert err.value.code == "recipe_version_changed"


def test_file_recipe_edit_is_detected_by_hash(tmp_path):
    d = _session(tmp_path, candidates=MAP)
    path = tmp_path / "zoom.json"
    path.write_text(json.dumps(MAP_ZOOM_IN))
    recipe, source = resolve_recipe(None, str(path))
    plan = make_plan(recipe, source, d)
    assert plan["commands"][-1][-2:] == ["--file", str(path.resolve())]
    edited = copy.deepcopy(MAP_ZOOM_IN)
    edited["title"] = "Edited after planning"
    path.write_text(json.dumps(edited))
    code, out = _run(["recipe", "check", "--plan", plan["path"], "--session", str(d)])
    assert (code, out["code"]) == (4, "recipe_version_changed")


def test_plan_outside_session_is_refused(tmp_path):
    d = _session(tmp_path, candidates=MAP)
    _, plan = _plan("footwork.map.zoom-in", d)
    elsewhere = tmp_path / "copy.json"
    elsewhere.write_text(Path(plan["path"]).read_text())
    with pytest.raises(RecipeError) as err:
        load_plan(elsewhere, d)
    assert err.value.code == "plan_outside_session"


# ---------------------------------------------------------------- block editor readback


def test_block_editor_verify_end_to_end_exact_and_blank_line_loss(tmp_path):
    text = "Verse one\n\nVerse two\n\n\nOutro\n"
    # The native route can supply verbatim values. Browser semantic observations cannot.
    d = _session(tmp_path, mode="native", candidates=EDITOR)
    recipe, plan = _plan("footwork.block-editor.replace-text", d, inputs={"text": text},
                         sections={"editor": "Document"})
    stored = load_plan(Path(plan["path"]), d)
    with pytest.raises(RecipeError) as err:
        verify_plan(recipe, stored, d)
    assert err.value.code == "no_fresh_observation"

    # IDs may be renumbered by the next observation; the verifier re-resolves by selector
    after = [_cand(14, "Body", "textbox", ["type"], section="Document", value=text.replace("\n", "\r\n")),
             _cand(2, "Title", "textbox", ["type"], section="Header", value="kept")]
    _observe(d, last_candidates=after)
    result = verify_plan(recipe, stored, d)
    assert result["status"] == "confirmed" and result["expected_blank_lines"] == 4
    assert text not in json.dumps(result)

    lossy = "Verse one\nVerse two\nOutro\n"
    _observe(d, last_candidates=[{**after[0], "value": lossy}, after[1]])
    result = verify_plan(recipe, stored, d)
    assert (result["status"], result["category"]) == ("mismatch", "blank_lines_lost")
    assert result["observed_blank_lines"] == 1 and result["expected_blank_lines"] == 4


@pytest.mark.parametrize("value, extra, mode, status, key", [
    ("a\n\nb", {}, "native", "confirmed", None),
    ("a\n\nb\n", {}, "native", "mismatch", "outer_whitespace_changed"),
    ("a\nb", {}, "native", "mismatch", "blank_lines_lost"),
    ("a \n\nb", {}, "native", "mismatch", "line_whitespace_changed"),
    ("a\n\nc", {}, "native", "mismatch", "content_differs"),
    ("a\n\nb", {"value_truncated": True}, "native", "unreadable", "value_truncated"),
    (None, {}, "native", "unreadable", "value_not_observed"),
])
def test_structured_text_categories(value, extra, mode, status, key):
    result = verify_structured_text("a\n\nb", {"value": value, **extra}, mode=mode)
    assert result["status"] == status
    if key:
        assert key in (result.get("category"), result.get("reason"))


def test_browser_route_clip_is_unreadable_not_a_mismatch():
    expected = "x" * 150 + "\n\n" + "y" * 150
    result = verify_structured_text(expected, {"value": expected[:200]}, mode="browser")
    assert (result["status"], result["reason"]) == ("unreadable", "value_clipped_by_route")


# ---------------------------------------------------------------- map viewport


@pytest.mark.parametrize("text, fmt, want", [
    ("https://m.test/#map=12/51.5/-0.12", "hash_zoom_lat_lon", (51.5, -0.12, 12.0)),
    ("https://m.test/maps/@37.77,-122.41,14z/data", "at_lat_lon_zoom", (37.77, -122.41, 14.0)),
    ("Center 48.85, 2.35 · zoom 9", "text_lat_lon_zoom", (48.85, 2.35, 9.0)),
    ("https://m.test/#map=12/951.5/-0.12", "hash_zoom_lat_lon", None),
    ("1.0, 2.0 and 3.0, 4.0 zoom 3", "text_lat_lon_zoom", None),
    ("no coordinates", "hash_zoom_lat_lon", None),
])
def test_viewport_parsing(text, fmt, want):
    v = parse_viewport(text, fmt)
    assert (None if v is None else (v.lat, v.lon, v.zoom)) == want


def test_map_zoom_verified_from_url_independent_of_pointer(tmp_path):
    d = _session(tmp_path, candidates=MAP)
    recipe, plan = _plan("footwork.map.zoom-in", d)
    assert plan["commands"][0][-2:] == ["click", "5"]
    assert plan["baseline"] == {"lat": 51.5, "lon": -0.12, "zoom": 12.0}
    stored = load_plan(Path(plan["path"]), d)

    # pointer-only change: the filmed pointer moved, the viewport did not
    _observe(d, filmed={"pointer": {"x": 300, "y": 200}, "moved": True})
    result = verify_plan(recipe, stored, d)
    assert (result["status"], result["category"]) == ("mismatch", "no_viewport_change_at_bound")
    assert result["pointer_considered"] is False

    # the viewport changed with no pointer record at all
    _observe(d, filmed={}, last_url="https://maps.example.test/#map=13/51.5000/-0.1200")
    assert verify_plan(recipe, stored, d)["status"] == "confirmed"


def test_map_pan_requires_center_shift_and_unchanged_zoom(tmp_path):
    d = _session(tmp_path, candidates=MAP)
    recipe, plan = _plan("footwork.map.pan-scroll", d)
    assert plan["commands"][0][-3:] == ["scroll", "right", "8"]
    stored = load_plan(Path(plan["path"]), d)
    _observe(d, last_url="https://maps.example.test/#map=13/51.5000/-0.1200")
    result = verify_plan(recipe, stored, d)
    assert result["status"] == "mismatch" and "zoom_unchanged_not_observed" in result["failures"]
    _observe(d, last_url="https://maps.example.test/#map=12/51.5000/-0.0500")
    assert verify_plan(recipe, stored, d)["status"] == "confirmed"


def test_map_readout_recipe_on_native_and_unreadable_baseline(tmp_path):
    readout = _cand(20, "Center 40.0000, -3.7000 · zoom 6", "AXStaticText", [])
    zoom = _cand(21, "Zoom in", "AXButton", ["click"])
    d = _session(tmp_path, mode="native", url="", candidates=[readout, zoom], app="Maps Fixture")
    recipe, plan = _plan("footwork.map.zoom-in-readout", d)
    stored = load_plan(Path(plan["path"]), d)
    _observe(d, last_candidates=[{**readout, "id": 30, "label": "Center 40.0000, -3.7000 · zoom 7"}, zoom])
    assert verify_plan(recipe, stored, d)["status"] == "confirmed"

    d = _session(tmp_path, url="https://maps.example.test/", candidates=MAP)
    with pytest.raises(RecipeError) as err:
        _plan("footwork.map.zoom-in", d)
    assert err.value.code == "viewport_unreadable"


def test_viewport_antimeridian_wrap():
    a, b = Viewport(0, 179.99, 3), Viewport(0, -179.99, 3)
    result = verify_viewport(a, b, {"zoom": "unchanged", "center": "moved", "min_center_shift": 0.001})
    assert result["status"] == "confirmed" and result["center_shift"] == pytest.approx(0.02)


def test_secret_session_withholds_values(tmp_path):
    d = _session(tmp_path, candidates=MAP, secret=True)
    recipe, plan = _plan("footwork.map.zoom-in", d)
    stored = load_plan(Path(plan["path"]), d)
    _observe(d, last_url="https://maps.example.test/#map=13/51.5000/-0.1200")
    result = verify_plan(recipe, stored, d)
    assert result["status"] == "confirmed" and "before" not in result and "after" not in result
    code, out = _run(["recipe", "select", "--session", str(d), "--role", "button"])
    assert code == 0 and all("has_value" not in c for c in out["candidates"])


# ---------------------------------------------------------------- CLI


def _parser():
    ap = argparse.ArgumentParser(prog="footwork")
    add_parser(ap.add_subparsers(dest="cmd", required=True))
    return ap


def _run(argv, capsys=None):
    import contextlib

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        args = _parser().parse_args(argv)
        code = asyncio.run(args.fn(args))
    return code, json.loads(buf.getvalue())


def test_cli_list_show_validate_select(tmp_path):
    code, out = _run(["recipe", "list"])
    assert code == 0 and {r["id"] for r in out["recipes"]} == {d["id"] for d in BUILTIN}
    code, out = _run(["recipe", "show", "footwork.map.zoom-in"])
    assert code == 0 and out["recipe"]["id"] == "footwork.map.zoom-in"
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(_recipe(authorize="x")))
    code, out = _run(["recipe", "validate", str(bad)])
    assert (code, out["code"]) == (4, "forbidden_field")
    d = _session(tmp_path, candidates=EDITOR)
    code, out = _run(["recipe", "select", "--session", str(d), "--role", "textbox", "--section", "doc",
                      "--match", "prefix", "--operation", "type"])
    assert code == 0 and out["unique"] and out["candidates"][0]["id"] == 9
    assert "value" not in out["candidates"][0]


def test_cli_plan_with_input_file_then_verify(tmp_path):
    # The native route can supply verbatim values. Browser semantic observations cannot.
    d = _session(tmp_path, mode="native", candidates=EDITOR)
    (d / "lyrics.txt").write_text("one\n\ntwo")
    code, out = _run(["recipe", "plan", "footwork.block-editor.replace-text", "--session", str(d),
                      "--input", "text=lyrics.txt", "--section", "editor=Document"])
    assert code == 0 and "inputs" not in out
    assert out["commands"][0][-1] == "one\n\ntwo"
    code, out2 = _run(["recipe", "verify", "--plan", out["path"], "--session", str(d)])
    assert (code, out2["code"]) == (4, "no_fresh_observation")
    _observe(d, last_candidates=[{**EDITOR[1], "value": "one\ntwo"}])
    code, out2 = _run(["recipe", "verify", "--plan", out["path"], "--session", str(d)])
    assert (code, out2["status"]) == (1, "mismatch")
    outside = tmp_path / "outside.txt"
    outside.write_text("x")
    code, out3 = _run(["recipe", "plan", "footwork.block-editor.replace-text", "--session", str(d),
                       "--input", f"text={outside}"])
    assert (code, out3["code"]) == (4, "image_outside_session")


def test_recipes_package_does_not_import_dispatch_paths():
    """The recipe package plans; it never imports a driver, bridge or the `do` implementation."""
    root = Path(__file__).resolve().parents[1] / "python" / "jevdual" / "recipes"
    source = "\n".join(p.read_text() for p in root.glob("*.py"))
    for forbidden in ("browser_driver", "effectors", "native import", "from ..session", "bridge",
                      "subprocess", "urllib.request", "socket"):
        assert forbidden not in source, forbidden


# ---------------------------------------------------------------- advisory proposals


def _png(draw) -> bytes:
    from PIL import Image, ImageDraw

    im = Image.new("RGB", (400, 240), "white")
    draw(ImageDraw.Draw(im))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def _scene(d):
    d.rectangle([20, 30, 260, 44], fill="black")  # a text-line-like run
    d.rectangle([300, 150, 330, 180], outline="black", width=3)  # an icon-like square
    d.ellipse([340, 150, 370, 180], fill="black")


def test_regions_are_local_advisory_and_classified():
    result = suggest_regions(_png(_scene))
    kinds = {r["kind"] for r in result["regions"]}
    assert kinds == {"text_region", "icon_region"}
    text = next(r for r in result["regions"] if r["kind"] == "text_region")
    assert abs(text["box"][0] - 20) <= 3 and abs(text["box"][1] - 30) <= 3


def test_propose_cli_binds_path_hash_and_refuses_unsafe_inputs(tmp_path):
    d = _session(tmp_path, candidates=MAP)
    png = _png(_scene)
    (d / "shot.png").write_bytes(png)
    sha = hashlib.sha256(png).hexdigest()
    code, out = _run(["recipe", "propose", "--session", str(d), "--image", "shot.png", "--sha256", sha])
    assert code == 0 and out["advisory"] is True and out["dispatchable"] is False
    assert out["provenance"]["models"] == [] and out["provenance"]["network"] is False
    assert out["provenance"]["image_sha256"] == sha and Path(out["path"]).is_file()

    code, out = _run(["recipe", "propose", "--session", str(d), "--image", "shot.png", "--sha256", "0" * 64])
    assert (code, out["code"]) == (4, "image_hash_changed")
    outside = tmp_path / "outside.png"
    outside.write_bytes(png)
    code, out = _run(["recipe", "propose", "--session", str(d), "--image", str(outside), "--sha256", sha])
    assert (code, out["code"]) == (4, "image_outside_session")
    code, out = _run(["recipe", "propose", "--session", str(d), "--image", "../outside.png", "--sha256", sha])
    assert (code, out["code"]) == (4, "image_outside_session")
    os.symlink(outside, d / "link.png")
    code, out = _run(["recipe", "propose", "--session", str(d), "--image", "link.png", "--sha256", sha])
    assert (code, out["code"]) == (4, "image_path_unsafe")
    (d / "fake.png").write_bytes(b"not a png")
    code, out = _run(["recipe", "propose", "--session", str(d), "--image", "fake.png",
                      "--sha256", hashlib.sha256(b"not a png").hexdigest()])
    assert (code, out["code"]) == (4, "invalid_png")

    s = _session(tmp_path, candidates=MAP, secret=True)
    (s / "shot.png").write_bytes(png)
    code, out = _run(["recipe", "propose", "--session", str(s), "--image", "shot.png", "--sha256", sha])
    assert (code, out["code"]) == (4, "secret_session")


def test_observation_reader_matches_session_state_fields(tmp_path):
    d = _session(tmp_path, candidates=MAP)
    obs = load_observation(d)
    state = SessionState.load(d)
    assert obs.generation == {"generation": state.visual_generation, "snapshot": state.last_snapshot}
    assert obs.scope["window_id"] == state.window_id and obs.scope["browser_tab"] == state.browser_tab


def test_planned_do_rejects_a_different_snapshot_at_the_actual_command_boundary(tmp_path):
    from jevdual.cli import build_parser

    directory = _session(tmp_path, candidates=MAP)
    _, plan = _plan("footwork.map.zoom-in", directory)
    args = build_parser().parse_args(plan["commands"][0][1:])
    assert args.snapshot_id == plan["generation"]["snapshot"]
    assert not args.no_judge and not args.authorize and not args.route


def test_persistent_page_survives_handle_rotation_but_never_a_new_pin(tmp_path):
    directory = _session(tmp_path, candidates=MAP)
    pin = {"target": "real-page", "pid": 4242, "incarnation": 1.0, "port": 2222, "profile": "/temporary"}
    _observe(directory, browser_target=pin)
    recipe, plan = _plan("footwork.map.zoom-in", directory)
    assert "real-page" not in json.dumps(plan)
    _observe(directory, browser_tab="transient-2", last_url="https://maps.example.test/#map=13/51.5/-0.12")
    assert verify_plan(recipe, plan, directory)["status"] == "confirmed"
    for key, changed in (("target", "new-page"), ("incarnation", 2.0), ("port", 2223), ("profile", "/other")):
        _observe(directory, browser_target={**pin, key: changed})
        with pytest.raises(RecipeError, match="scope_changed"):
            verify_plan(recipe, plan, directory)
    legacy = _session(tmp_path, candidates=MAP)
    recipe, plan = _plan("footwork.map.zoom-in", legacy)
    _observe(legacy, browser_tab="other")
    with pytest.raises(RecipeError, match="scope_changed"):
        verify_plan(recipe, plan, legacy)


@pytest.mark.parametrize("expected", ["first second", "first\n\nsecond"])
def test_saved_normalized_browser_value_cannot_settle_exact_text(tmp_path, expected):
    directory = _session(tmp_path, candidates=[EDITOR[1]])
    recipe, plan = _plan("footwork.block-editor.replace-text", directory, inputs={"text": expected})
    _observe(directory, last_candidates=[{**EDITOR[1], "value": "first second"}])
    result = verify_plan(recipe, plan, directory)
    assert result["status"] == "unreadable" and result["reason"] == "value_normalized_by_route"
    assert "first" not in json.dumps(result)


@pytest.mark.parametrize("fragment", ["map=4/2/3&map=5/2/3", "map=invalid&map=5/2/3", "map=4/2/3#map=5/2/3"])
def test_map_requires_a_unique_readout(tmp_path, fragment):
    directory = _session(tmp_path, candidates=MAP, url="https://maps.example.test/#" + fragment)
    with pytest.raises(RecipeError, match="viewport_unreadable"):
        _plan("footwork.map.zoom-in", directory)


def test_bundled_zoom_does_not_plan_a_different_command_with_the_same_prefix(tmp_path):
    directory = _session(tmp_path, candidates=[{**MAP[0], "label": "Zoom into the selection"}])
    with pytest.raises(RecipeError, match="target_missing"):
        _plan("footwork.map.zoom-in", directory)
