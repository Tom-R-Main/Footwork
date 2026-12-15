"""``footwork recipe``: list, validate, select, plan, check, verify and propose.

Wire with ``add_parser(sub)`` from the product parser; the handler is ``cmd_recipe``. Every
subcommand prints one JSON object. Exit codes: 0 done (or ``confirmed``), 1 verified ``mismatch``,
3 ``unreadable``, 4 refused with a typed ``code``. No subcommand sends input. Only the explicit
``--held-proof`` path requests an in-memory comparison from the running browser holder.
"""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from pathlib import Path
from typing import Any

from .errors import RecipeError, require

EXIT_OK, EXIT_MISMATCH, EXIT_UNREADABLE, EXIT_REFUSED = 0, 1, 3, 4


def _pairs(values: list[str] | None, flag: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for item in values or ():
        name, sep, value = item.partition("=")
        require(bool(sep) and bool(name), "invalid_argument", f"{flag} takes NAME=VALUE")
        require(name not in out, "duplicate_argument", f"{flag} {name}")
        out[name] = value
    return out


def add_parser(sub: Any) -> argparse.ArgumentParser:
    p = sub.add_parser("recipe", help="data-only app recipes: plan existing `do` commands from fresh IDs; "
                                      "never dispatch")
    rs = p.add_subparsers(dest="recipe_cmd", required=True)

    ls = rs.add_parser("list", help="list first-party recipes")
    ls.set_defaults(fn=cmd_recipe)

    show = rs.add_parser("show", help="print one validated recipe")
    show.add_argument("recipe", nargs="?")
    show.add_argument("--file", help="a recipe JSON file instead of a first-party recipe")
    show.set_defaults(fn=cmd_recipe)

    val = rs.add_parser("validate", help="validate a recipe JSON file strictly")
    val.add_argument("path")
    val.set_defaults(fn=cmd_recipe)

    sel = rs.add_parser("select", help="read-only: candidates of the last observation by role, label, section")
    sel.add_argument("--session", help="session directory (default $FOOTWORK_SESSION or runs/session)")
    sel.add_argument("--role", action="append", help="accepted role; repeat for several")
    sel.add_argument("--label", help="label text to match")
    sel.add_argument("--section", help="section (group) text to match")
    sel.add_argument("--match", choices=("equals", "prefix", "contains"), default="equals",
                     help="how --label and --section match (default equals, case-insensitive)")
    sel.add_argument("--operation", help="only candidates offering this operation")
    sel.set_defaults(fn=cmd_recipe)

    pl = rs.add_parser("plan", help="plan the next stage as `footwork do` argv bound to this observation")
    pl.add_argument("recipe", nargs="?")
    pl.add_argument("--session")
    pl.add_argument("--file", help="a recipe JSON file instead of a first-party recipe")
    pl.add_argument("--input", action="append", metavar="NAME=PATH",
                    help="declared input read from a UTF-8 file inside the session")
    pl.add_argument("--input-text", action="append", metavar="NAME=TEXT", help="declared input given inline")
    pl.add_argument("--section", action="append", metavar="TARGET=SECTION",
                    help="narrow a target to one section of the observation")
    pl.add_argument("--after", help="the previous stage's plan, for a multi-stage recipe")
    pl.add_argument("--held-proof", action="store_true",
                    help="opt in to one scoped editor or map status check on an ordinary held browser")
    pl.set_defaults(fn=cmd_recipe)

    ck = rs.add_parser("check", help="refuse unless the plan's recipe, scope and observation are unchanged")
    ck.add_argument("--plan", required=True)
    ck.add_argument("--session")
    ck.add_argument("--file")
    ck.set_defaults(fn=cmd_recipe)

    vf = rs.add_parser("verify", help="evaluate the postcondition on the observation after the final stage")
    vf.add_argument("--plan", required=True)
    vf.add_argument("--session")
    vf.add_argument("--file")
    vf.add_argument("--held-proof", action="store_true",
                    help="consume the scoped result of a matching held plan")
    vf.set_defaults(fn=cmd_recipe)

    pr = rs.add_parser("propose", help="advisory text/icon regions in one allowed session PNG; never targets")
    pr.add_argument("--session")
    pr.add_argument("--image", required=True, help="PNG path inside the session")
    pr.add_argument("--sha256", required=True, help="the exact PNG's SHA-256; the allowance is path + hash")
    pr.set_defaults(fn=cmd_recipe)
    return p


def _read_input_file(directory: Path, value: str) -> str:
    from .proposals import scoped_image

    path = scoped_image(directory, value)  # same scoping rule: inside the session, no symlinks
    require(path.stat().st_size <= 200_000, "input_too_long")
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raise RecipeError("invalid_input", "input files are UTF-8 text") from None


def run(args: argparse.Namespace) -> tuple[int, dict[str, Any]]:
    from . import plan as P
    from .observation import candidates_matching, describe, load_observation, session_dir
    from .proposals import propose

    cmd = args.recipe_cmd
    if cmd == "list":
        items = [{"id": r.id, "version": r.version, "title": r.data["title"],
                  "qualification": r.data["provenance"]["qualification"], "modes": r.data["match"]["modes"],
                  "sha256": r.sha256} for r in P.builtin_recipes().values()]
        return EXIT_OK, {"recipes": items}
    if cmd == "show":
        recipe, source = P.resolve_recipe(args.recipe, args.file)
        return EXIT_OK, {"source": source, "sha256": recipe.sha256, "recipe": recipe.data}
    if cmd == "validate":
        recipe, source = P.resolve_recipe(None, args.path)
        return EXIT_OK, {"valid": True, "id": recipe.id, "version": recipe.version, "sha256": recipe.sha256,
                         "source": source, "grants": "none"}
    directory = session_dir(getattr(args, "session", None))
    if cmd == "select":
        obs = load_observation(directory)
        obs.require_observed()
        selector: dict[str, Any] = {}
        if args.role:
            selector["role"] = args.role
        if args.label:
            selector["label"] = {"match": args.match, "text": args.label}
        if args.section:
            selector["section"] = {"match": args.match, "text": args.section}
        if args.operation:
            selector["operation"] = args.operation
        require(bool(selector), "selector_required", "give --role, --label, --section or --operation")
        found = candidates_matching(obs, selector)
        return EXIT_OK, {"observation": obs.generation, "scope_sha256": obs.scope_sha256,
                         "candidates": [describe(c, secret=obs.secret) for c in found],
                         "unique": len(found) == 1,
                         "note": "IDs are valid only for this observation generation"}
    if cmd == "plan":
        recipe, source = P.resolve_recipe(args.recipe, args.file)
        inputs = _pairs(args.input_text, "--input-text")
        for name, value in _pairs(args.input, "--input").items():
            require(name not in inputs, "duplicate_argument", name)
            inputs[name] = _read_input_file(directory, value)
        after = Path(args.after) if args.after else None
        record = P.make_plan(recipe, source, directory, inputs=inputs,
                             sections=_pairs(args.section, "--section"), after=after,
                             held_proof=args.held_proof)
        record.pop("inputs", None)  # the caller has them; stdout does not echo typed text twice
        return EXIT_OK, record
    if cmd in ("check", "verify"):
        plan = P.load_plan(Path(args.plan), directory)
        source = plan["recipe"]["source"]
        file = args.file or (source[5:] if source.startswith("file:") else None)
        recipe, _ = P.resolve_recipe(plan["recipe"]["id"], file)
        if cmd == "check":
            return EXIT_OK, P.check_plan(recipe, plan, directory)
        result = P.verify_plan(recipe, plan, directory)
        code = {"confirmed": EXIT_OK, "mismatch": EXIT_MISMATCH}.get(result["status"], EXIT_UNREADABLE)
        return code, result
    if cmd == "propose":
        obs = load_observation(directory)
        record = propose(obs, args.image, args.sha256)
        path = P.private_dir(obs.directory) / f"proposal-{uuid.uuid4().hex}.json"
        P.write_private(path, record)
        return EXIT_OK, {**record, "path": str(path)}
    raise RecipeError("unknown_subcommand", str(cmd))


async def cmd_recipe(args: argparse.Namespace) -> int:
    try:
        if getattr(args, "held_proof", False):
            from ..recipe_observer import run_held
            code, payload = await run_held(args)
        else:
            code, payload = run(args)
    except RecipeError as exc:
        print(json.dumps({"refused": True, "code": exc.code, "detail": exc.detail}), file=sys.stdout)
        return EXIT_REFUSED
    print(json.dumps(payload, indent=1, ensure_ascii=False, default=str))
    return code
