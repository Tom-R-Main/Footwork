"""Run from jevdual with uv run --no-sync python -m evals.film_study."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

from .diagnostics import diagnose
from .protocol import TASKS, Refusal, audit, seal, template
from .review import build, score


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="python -m evals.film_study", description="Prepare and score a blinded film comprehension study."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("scenarios", help="show the ten private tasks, oracles and answer choices")
    draft = commands.add_parser("template", help="emit an incomplete private manifest to fill in")
    freeze = commands.add_parser("seal", help="bind local evidence and write a new private manifest")
    freeze.add_argument("draft", type=Path)
    freeze.add_argument("output", type=Path)
    inspect = commands.add_parser("audit", help="verify local evidence and count first attempts")
    inspect.add_argument("manifest", type=Path)
    prepare = commands.add_parser("build", help="create a private key and anonymized viewer packs")
    prepare.add_argument("manifest", type=Path)
    prepare.add_argument("output", type=Path)
    for sub in (draft, prepare):
        sub.add_argument(
            "--pilot", action="store_true", help="three viewers, one repeat, no adoption decision"
        )
    analyze = commands.add_parser("score", help="score a complete set of offline response files")
    analyze.add_argument("study", type=Path)
    analyze.add_argument("responses", type=Path)
    analyze.add_argument("--expected-key", help="pin the key SHA-256 recorded at build time")
    motion = commands.add_parser("diagnose", help="compare scheduled and posted motion in a private JSONL")
    motion.add_argument("trace", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "scenarios":
            result = list(TASKS.values())
        elif args.command == "template":
            result = template(args.pilot)
        elif args.command == "seal":
            result = seal(args.draft, args.output)
        elif args.command == "audit":
            result, _ = audit(args.manifest)
        elif args.command == "build":
            result = build(args.manifest, args.output, pilot=args.pilot)
        elif args.command == "score":
            result = score(args.study, args.responses, args.expected_key)
        else:
            result = diagnose(args.trace)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))
    except Refusal as err:
        print(json.dumps({"refused": str(err)}), file=sys.stderr)
        return 2
    except (
        OSError,
        subprocess.SubprocessError,
        KeyError,
        TypeError,
        ValueError,
        ArithmeticError,
        RecursionError,
        RuntimeError,
    ):
        # Exceptions may include private paths, malformed answers, labels or unredacted FFmpeg logs.
        print('{"refused":"invalid data, unavailable media tools or inaccessible files"}', file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
