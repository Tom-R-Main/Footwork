"""Recipe registry, stage planning, drift checks and postcondition verification.

A plan turns one recipe stage into ``footwork do`` argv for IDs resolved from the session's current
observation. It is bound to the session scope, the observation generation and the recipe's content
hash, and is written privately under ``SESSION/recipes/``. The plan executes nothing: the caller runs
the argv through the ordinary command, with its ordinary guards, grants and receipts.
"""

from __future__ import annotations

import json
import os
import re
import time
import uuid
from pathlib import Path
from typing import Any

from .builtin import BUILTIN
from .errors import RecipeError, require
from .observation import Observation, load_observation, origin_of, select_unique
from .schema import Recipe, load_recipe_json, validate_recipe
from .verify import parse_viewport, verify_structured_text, verify_viewport

PLAN_SCHEMA = 1
_PLACEHOLDER = re.compile(r"\{[A-Za-z_][A-Za-z0-9_]*\}")


def builtin_recipes() -> dict[str, Recipe]:
    out: dict[str, Recipe] = {}
    for data in BUILTIN:
        recipe = validate_recipe(data)
        require(recipe.id not in out, "duplicate_recipe", recipe.id)
        out[recipe.id] = recipe
    return out


def resolve_recipe(name: str | None, file: str | None) -> tuple[Recipe, str]:
    """``(recipe, source)``. A file recipe is read and validated afresh every time, so a changed file
    is detected by its hash rather than trusted by name."""
    if file:
        path = Path(file).resolve()
        require(path.is_file() and not Path(file).is_symlink(), "recipe_file_unavailable")
        recipe = load_recipe_json(path.read_bytes())
        require(name in (None, recipe.id), "recipe_id_mismatch")
        return recipe, f"file:{path}"
    require(bool(name), "recipe_required")
    recipes = builtin_recipes()
    require(name in recipes, "recipe_unknown", str(name))
    return recipes[name], "builtin"


def private_dir(directory: Path) -> Path:
    path = directory / "recipes"
    require(not path.is_symlink(), "recipe_path_unsafe")
    path.mkdir(mode=0o700, exist_ok=True)
    info = path.stat()
    require(path.is_dir() and info.st_uid == os.getuid() and not info.st_mode & 0o077, "recipe_path_unsafe")
    return path


def write_private(path: Path, payload: dict[str, Any]) -> None:
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w") as fh:
            json.dump(payload, fh, indent=1, ensure_ascii=False)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def check_match(recipe: Recipe, obs: Observation) -> None:
    match = recipe.data["match"]
    require(obs.mode in match["modes"], "recipe_mode_mismatch", obs.mode)
    if "apps" in match:
        require(obs.app.casefold() in {a.casefold() for a in match["apps"]}, "recipe_app_mismatch")
    if "origins" in match:
        require(origin_of(obs.url) in match["origins"], "recipe_origin_mismatch")


def _input_text(recipe: Recipe, inputs: dict[str, str]) -> dict[str, str]:
    declared = recipe.inputs
    unknown = sorted(set(inputs) - set(declared))
    require(not unknown, "undeclared_input", ",".join(unknown))
    missing = sorted(set(declared) - set(inputs))
    require(not missing, "input_required", ",".join(missing))
    for name, value in inputs.items():
        spec = declared[name]
        require(isinstance(value, str), "invalid_input", name)
        require(len(value) <= spec["max_chars"], "input_too_long", name)
        require(spec["multiline"] or ("\n" not in value and "\r" not in value), "input_multiline", name)
        require("\x00" not in value, "invalid_input", name)
        # `do` treats {NAME} as a secret reference and a leading @NAME as a carried value; a recipe
        # never routes either, so such text is refused rather than reinterpreted.
        require(not _PLACEHOLDER.search(value) and not value.lstrip().startswith("@"),
                "input_placeholder_refused", name)
    return inputs


def _narrow(selector: dict[str, Any], section: str | None) -> dict[str, Any]:
    """A caller may narrow a target to a section; a recipe's own section is never replaced."""
    if not section:
        return selector
    if "section" in selector:
        require(selector["section"]["text"].casefold() == section.casefold(), "section_conflict")
        return selector
    return {**selector, "section": {"match": "equals", "text": section}}


def _argv(obs: Observation, stage: dict[str, Any], resolved: dict[str, int], inputs: dict[str, str]) -> list[str]:
    head = ["footwork", "do", "--session", str(obs.directory), "--snapshot-id", obs.generation["snapshot"]]
    op = stage["op"]
    if op == "key":
        return [*head, "key", stage["keys"][0]]
    if op == "scroll":
        words = ["scroll", stage["direction"]]
        if stage.get("target"):
            words.append(str(resolved[stage["target"]]))
        return [*head, *words]
    words = [op, str(resolved[stage["target"]])]
    if op in ("type", "append"):
        text = inputs[stage["text"][1:]]
        # a leading "-" would be read as an option by `do`'s parser; "--" ends option parsing
        return [*head, "--", *words, text] if text.startswith("-") else [*head, *words, text]
    return [*head, *words]


def _readout(recipe: Recipe, obs: Observation, sections: dict[str, str]):
    post = recipe.postcondition
    readout = post["readout"]
    if readout["source"] == "url":
        return parse_viewport(obs.url, post["format"])
    target = readout["target"]
    try:
        c = select_unique(obs, target, _narrow(recipe.targets[target], sections.get(target)))
    except RecipeError:
        return None
    return parse_viewport(c.get(readout.get("part", "value")), post["format"])


def make_plan(recipe: Recipe, source: str, directory: Path, *, inputs: dict[str, str] | None = None,
              sections: dict[str, str] | None = None, after: Path | None = None,
              held_proof: bool = False) -> dict[str, Any]:
    """Plan the next stage from the session's current observation and write it privately."""
    obs = load_observation(directory)
    obs.require_open()
    obs.require_observed()
    check_match(recipe, obs)
    if held_proof:
        require(source == "builtin" and recipe.id in ("footwork.block-editor.replace-text",
                "footwork.map.zoom-in-readout") and obs.mode == "browser" and not sections and after is None
                and not obs.secret and not (obs.raw.get("browser_target") or {}).get("private_grant"),
                "proof_scope_unsupported")
    sections = dict(sections or {})
    unknown = sorted(set(sections) - set(recipe.targets))
    require(not unknown, "undeclared_target", ",".join(unknown))
    stage_index = 0
    baseline = None
    run_id = uuid.uuid4().hex
    if after is not None:
        previous = load_plan(after, obs.directory)
        require(previous["recipe"]["sha256"] == recipe.sha256, "recipe_version_changed")
        require(previous["scope_sha256"] == obs.scope_sha256, "scope_changed")
        require(previous["generation"] != obs.generation, "no_fresh_observation",
                "observe after the previous stage before planning the next")
        stage_index = previous["stage"] + 1
        require(stage_index < len(recipe.stages), "no_remaining_stage")
        baseline = previous.get("baseline")
        run_id = previous["run_id"]
        inputs = inputs or {}
        require(not inputs or inputs == previous.get("inputs", {}), "input_changed")
        inputs = previous.get("inputs", {})
        sections = {**previous.get("sections", {}), **sections}
    values = _input_text(recipe, dict(inputs or {}))
    stage = recipe.stages[stage_index]
    resolved: dict[str, int] = {}
    shown: dict[str, Any] = {}
    if stage.get("target"):
        name = stage["target"]
        selector = {**recipe.targets[name]}
        selector.setdefault("operation", stage["op"])
        chosen = select_unique(obs, name, _narrow(selector, sections.get(name)))
        resolved[name] = chosen["id"]
        shown[name] = {"id": chosen["id"], "role": chosen.get("role"), "label": chosen.get("label"),
                       "section": chosen.get("section")}
    post = recipe.postcondition
    if stage_index == 0 and post["kind"] == "viewport_change" and not held_proof:
        before = _readout(recipe, obs, sections)
        require(before is not None, "viewport_unreadable", "the baseline must be readable before acting")
        baseline = before.as_dict()
    if post["kind"] == "structured_text_exact":
        # the verifier needs the same unique target after the action; refuse a plan it cannot verify
        target = post["target"]
        select_unique(obs, target, _narrow(recipe.targets[target], sections.get(target)))
    plans = private_dir(obs.directory)
    path = plans / f"plan-{run_id}-{stage_index}.json"
    commands = [_argv(obs, stage, resolved, values),
                ["footwork", "look", "--session", str(obs.directory)]]
    last = stage_index == len(recipe.stages) - 1
    follow = (["footwork", "recipe", "verify", "--plan", str(path), "--session", str(obs.directory)] if last else
              ["footwork", "recipe", "plan", recipe.id, "--after", str(path), "--session", str(obs.directory)])
    if source.startswith("file:"):
        follow += ["--file", source[5:]]
    if held_proof:
        follow.append("--held-proof")
    commands.append(follow)
    record = {
        "plan_schema": PLAN_SCHEMA,
        **({"held_proof": True} if held_proof else {}),
        "run_id": run_id,
        "created_at": time.time(),
        "recipe": {"id": recipe.id, "version": recipe.version, "sha256": recipe.sha256, "source": source,
                   "qualification": recipe.data["provenance"]["qualification"]},
        "stage": stage_index,
        "stages": len(recipe.stages),
        "scope": obs.scope,
        "scope_sha256": obs.scope_sha256,
        "generation": obs.generation,
        "targets": shown,
        "sections": sections,
        "inputs": values,
        "baseline": baseline,
        "commands": commands,
        "authority": "none: run each command through footwork; grants, guards and receipts apply as usual",
    }
    write_private(path, record)
    return {**record, "path": str(path)}


def load_plan(path: Path, directory: Path) -> dict[str, Any]:
    path = Path(path)
    plans = (directory / "recipes").resolve()
    require(not path.is_symlink() and path.resolve().parent == plans, "plan_outside_session")
    try:
        record = json.loads(path.read_text())
    except (FileNotFoundError, ValueError, UnicodeError):
        raise RecipeError("plan_unreadable") from None
    require(isinstance(record, dict) and record.get("plan_schema") == PLAN_SCHEMA, "plan_unreadable")
    return record


def check_plan(recipe: Recipe, plan: dict[str, Any], directory: Path) -> dict[str, Any]:
    """Is the plan's argv still safe to run? Refuses on any recipe, scope or generation drift."""
    obs = load_observation(directory)
    require(plan["recipe"]["sha256"] == recipe.sha256, "recipe_version_changed")
    require(plan["scope_sha256"] == obs.scope_sha256, "scope_changed")
    require(plan["generation"] == obs.generation, "generation_changed",
            "IDs belong to an earlier observation; plan again")
    obs.require_open()
    if plan.get("held_proof"):
        require(recipe.id in {"footwork.block-editor.replace-text", "footwork.map.zoom-in-readout"}
                and plan["recipe"]["source"] == "builtin" and plan["stage"] == 0 and not plan["sections"]
                and re.fullmatch("[0-9a-f]{32}", plan["run_id"]), "proof_record_invalid")
        stage = recipe.stages[0]
        name = stage["target"]
        target = select_unique(obs, name, recipe.targets[name])
        path = obs.directory / "recipes" / f"plan-{plan['run_id']}-0.json"
        expected = [
            _argv(obs, stage, {name: target["id"]}, _input_text(recipe, plan["inputs"])),
            ["footwork", "look", "--session", str(obs.directory)],
            ["footwork", "recipe", "verify", "--plan", str(path), "--session", str(obs.directory), "--held-proof"],
        ]
        require(plan["commands"] == expected, "proof_record_invalid")
    return {"status": "current", "stage": plan["stage"], "commands": plan["commands"]}


def verify_plan(recipe: Recipe, plan: dict[str, Any], directory: Path) -> dict[str, Any]:
    """Evaluate the postcondition on the observation made after the final stage."""
    obs = load_observation(directory)
    require(plan["recipe"]["sha256"] == recipe.sha256, "recipe_version_changed")
    require(plan["scope_sha256"] == obs.scope_sha256, "scope_changed")
    require(not plan.get("held_proof"), "held_proof_required")
    require(plan["stage"] == len(recipe.stages) - 1, "stages_remaining")
    obs.require_open()
    obs.require_observed()
    require(plan["generation"] != obs.generation, "no_fresh_observation",
            "run the planned command and `footwork look` before verifying")
    post = recipe.postcondition
    sections = plan.get("sections", {})
    if post["kind"] == "structured_text_exact":
        target = post["target"]
        try:
            c = select_unique(obs, target, _narrow(recipe.targets[target], sections.get(target)))
        except RecipeError as exc:
            c = None
            missing = exc.code
        # Both current browser semantic readers collapse whitespace before saving values.
        # A match could hide lost blank lines, and a mismatch could be an intact field.
        result = verify_structured_text(plan["inputs"][post["input"]], c, mode=obs.mode,
                                        normalized=obs.mode == "browser")
        if c is None:
            result["reason"] = missing
    else:
        from .verify import Viewport

        before = Viewport(**plan["baseline"]) if plan.get("baseline") else None
        result = verify_viewport(before, _readout(recipe, obs, sections), post["expect"])
    if obs.secret:
        result = {k: v for k, v in result.items() if k not in ("before", "after")}
        result["values_withheld"] = "secret_session"
    return {**result, "recipe": plan["recipe"], "run_id": plan["run_id"],
            "observation": obs.generation, "business_effect": "not established by this check"}
