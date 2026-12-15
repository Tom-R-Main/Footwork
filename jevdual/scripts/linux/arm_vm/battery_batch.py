"""Reopen the twenty private desktop attempts. Never seal, edit, retry or upgrade a refusal."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from scripts.linux.arm_vm import battery
from scripts.linux.arm_vm import battery_evidence as proof
from scripts.linux.portable_desktop import Blocked, require


def discover(root, revision):
    require(re.fullmatch("[0-9a-f]{40}", revision), "revision")
    proof.private(root)
    summary = root / f"summary-{revision[:8]}"
    proof.private(summary)
    labels = {}
    for scenario in battery.ROUTES:
        for app in ("harbor", "folio"):
            name = app + "-" + scenario.replace("_", "-")
            labels[name] = (app, scenario)
    require(
        {p.name for p in summary.glob("*.json")} == {k + ".json" for k in labels}
        and {p.name for p in root.glob(f"{revision[:8]}-desk-*")}
        == {f"{revision[:8]}-desk-{k}" for k in labels},
        "case_set",
    )
    return summary, labels


def readback(path, revision, app, scenario):
    # Independent of the recorder or a clean exit. This can only describe app state.
    proof.private(path)
    raw = proof.secure(path / "serial.log", 1024**2)
    digest, worker = proof.terminal_record(raw, revision, app, scenario)
    share = path / "exchange"
    proof.private(share)
    states = []
    for name in ("before.json", "after.json"):
        raw = proof.secure(share / name, battery.member_limit(name))
        require(battery.member_digest(raw) == worker["files"][name], "state_digest")
        states.append(proof.load(raw))
    proof.application(*states, app, scenario)
    return digest, worker


def reconcile(path, revision, app, scenario, original):
    """A failed host check stays failed even when a valid independent app record exists."""
    identity, worker = readback(path, revision, app, scenario)
    try:
        fresh = proof.collect([path], revision)
    except Blocked as exc:
        # Publish only fixed diagnostic names. Unexpected failures invalidate the batch audit.
        require(str(exc) in {"guest_shutdown", "video_format", "video_decode"}, "unrecognized_refusal")
        refusal = {"verified": False, "reason": str(exc)}
        require(proof.server._json(original) == proof.server._json(refusal), "refusal_mismatch")
        require(
            not (path / proof.SEAL).exists() and not (path / proof.SEAL).is_symlink(), "unexpected_manifest"
        )
        share = path / "exchange"
        names = battery.members(scenario)
        require(names == set(worker["files"]) == {f.name for f in share.iterdir()}, "member_set")
        for name in names:
            contents = proof.secure(share / name, battery.member_limit(name))
            require(battery.member_digest(contents) == worker["files"][name], "exchange_digest")
        case = {
            "app": app,
            "scenario": scenario,
            "verified": False,
            "reason": str(exc),
            "media_sha256": worker["files"]["take.mp4"]["sha256"],
        }
    else:
        require(proof.server._json(fresh) == proof.server._json(original), "original_mismatch")
        case = fresh["cases"][0]
    return identity, dict(case, application_checked=True)


def audit(root, revision):
    summary, labels = discover(root, revision)
    cases, boots, movies = [], set(), set()
    for label, (app, scenario) in labels.items():
        original = proof.load(proof.secure(summary / (label + ".json"), 65536))
        identity, case = reconcile(root / f"{revision[:8]}-desk-{label}", revision, app, scenario, original)
        require(identity not in boots and case["media_sha256"] not in movies, "reused_attempt")
        cases.append(case)
        boots.add(identity)
        movies.add(case["media_sha256"])
    verified = sum(row["verified"] is True for row in cases)
    return {
        "schema": "footwork.desktop-battery/1",
        "commit": revision,
        "distinct_boots": len(boots),
        "application_checked": len(cases),
        "verified": verified,
        "complete": verified == len(cases),
        "cases": cases,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", required=True)
    parser.add_argument("root", type=Path)
    args = parser.parse_args(argv)
    try:
        report = audit(args.root, args.revision)
    except Exception:  # noqa: BLE001 - do not expose guest data, paths or parser diagnostics
        print(json.dumps({"complete": False, "reason": "invalid_batch"}))
        return 2
    print(json.dumps(report, sort_keys=True, allow_nan=False))
    return 0 if report["complete"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
