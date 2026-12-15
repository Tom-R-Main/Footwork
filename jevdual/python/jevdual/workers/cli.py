"""`footwork worker`: prepare jobs, run a guest agent, dispatch to and collect from guests.

Wire into the main CLI with ``workers.add_parser(sub)``; it registers ``worker`` with
``fn=cmd_worker``. Refusals raise ``SpecError`` (with ``.code``) for the CLI's stop handler.
"""

from __future__ import annotations

import json
import secrets
import subprocess
import sys
from pathlib import Path
from typing import Any

from .spec import JOB_SCHEMA, SpecError, job_digest, load_manifest, parse_job


def add_parser(sub: Any) -> None:
    worker = sub.add_parser(
        "worker", help="isolated recording workers on operator-provisioned guests (prepare, guest, dispatch)")
    wsub = worker.add_subparsers(dest="worker_cmd", required=True)

    prep = wsub.add_parser("prepare", help="validate a job spec and write it as a prepared job file")
    prep.add_argument("spec", help="job spec JSON (steps, optional app/record/guest/label/max_seconds)")
    prep.add_argument("--out", default="runs/worker-jobs", help="directory for the prepared job file")

    guest = wsub.add_parser("guest", help="run inside a guest: check, serve, status, recover")
    gsub = guest.add_subparsers(dest="guest_cmd", required=True)
    for name, text in (("check", "validate the guest manifest and its tool executables; run nothing"),
                       ("serve", "process jobs from the exchange inbox one at a time"),
                       ("status", "print this guest's job journals and custody"),
                       ("recover", "release an interrupted job's orphaned custody after explicit checks")):
        p = gsub.add_parser(name, help=text)
        p.add_argument("--manifest", required=True, help="guest manifest written by the operator")
        p.add_argument("--registry", help="stand-in only: a separate coordination registry file")
        if name == "serve":
            p.add_argument("--once", action="store_true", help="process the inbox once and exit")
            p.add_argument("--poll", type=float, default=0.5, help="inbox poll interval in seconds")
        if name == "recover":
            p.add_argument("--job", required=True, help="the interrupted job id")
            p.add_argument("--input-cleaned", action="store_true",
                           help="confirm held buttons and modifiers on the guest desktop were checked and released")
            p.add_argument("--recorder-stopped", action="store_true",
                           help="confirm no recorder from this job is still running in the guest")

    for name, text in (("pool", "check which guests in a pool may take work, and why not"),
                       ("dispatch", "send prepared jobs once each and optionally wait for their bundles"),
                       ("collect", "collect and verify sealed bundles for sent jobs"),
                       ("status", "print the dispatch ledger"),
                       ("stop", "ask a guest to stop a sent job at its next safe point")):
        p = wsub.add_parser(name, help=text)
        p.add_argument("--pool", required=True, help="pool file naming each guest's exchange directory")
        p.add_argument("--ledger", help="dispatch ledger (default ~/.local/state/footwork/worker/ledger.sqlite)")
        p.add_argument("--results", default="runs/worker-results", help="where verified bundles are copied")
        p.add_argument("--allow-stand-in", action="store_true",
                       help="admit stand-in guests; their results always state that no isolation is established")
        if name == "dispatch":
            p.add_argument("jobs", nargs="+", help="prepared job files")
        if name in {"dispatch", "collect"}:
            p.add_argument("--wait", action="store_true", help="keep collecting until every job is sealed")
            p.add_argument("--timeout", type=float, default=3600, help="seconds to wait with --wait")
        if name == "stop":
            p.add_argument("job_id")
    worker.set_defaults(fn=cmd_worker)


def _print(obj: Any) -> None:
    print(json.dumps(obj, indent=2, sort_keys=True, default=str))


def prepare(spec_path: Path, out: Path) -> dict:
    try:
        spec = json.loads(Path(spec_path).read_text())
    except (OSError, ValueError) as exc:
        raise SpecError("spec_unreadable", str(exc)) from exc
    if not isinstance(spec, dict):
        raise SpecError("invalid_shape", "job spec must be an object")
    job = {"schema": JOB_SCHEMA, "job_id": spec.get("job_id") or f"job-{secrets.token_hex(8)}", **{
        k: v for k, v in spec.items() if k not in {"schema", "job_id"}}}
    parse_job(job)
    out.mkdir(parents=True, exist_ok=True)
    target = out / f"{job['job_id']}.json"
    try:
        with open(target, "x", encoding="utf-8") as fh:
            json.dump(job, fh, indent=2, sort_keys=True)
            fh.write("\n")
    except FileExistsError as exc:
        raise SpecError("job_exists", f"{target} already exists; job ids are never reused") from exc
    return {"job_id": job["job_id"], "job_digest": job_digest(job), "path": str(target)}


async def _guest(args) -> int:
    from ..coordination import Coordinator
    from .guest import GuestAgent

    manifest = load_manifest(Path(args.manifest))
    if args.guest_cmd == "check":
        _print({"guest_id": manifest.guest_id, "isolation": manifest.isolation, "tools": sorted(manifest.tools),
                "apps": list(manifest.apps), "recorder": manifest.recorder is not None,
                "limits": manifest.limits, "manifest_digest": manifest.digest})
        return 0
    registry = Coordinator(Path(args.registry)) if args.registry else None
    agent = GuestAgent(manifest, registry=registry)
    if args.guest_cmd == "status":
        _print(agent.status())
        return 0
    opened = agent.open()
    try:
        if args.guest_cmd == "recover":
            _print(agent.recover_custody(args.job, input_cleaned=args.input_cleaned,
                                         recorder_stopped=args.recorder_stopped))
            return 0
        print(json.dumps({"event": "ready", "guest_id": manifest.guest_id,
                          "recovered": opened["recovered"]}, sort_keys=True), flush=True)
        results = await (agent.run_once() if args.once else agent.serve(poll_s=args.poll))
        for result in results:
            print(json.dumps({"event": "sealed", **result}, sort_keys=True), flush=True)
        return 0
    finally:
        agent.close()


async def cmd_worker(args) -> int:
    from .host import Dispatcher, Ledger, assess_pool, default_ledger, load_job, load_pool

    if args.worker_cmd == "prepare":
        _print(prepare(Path(args.spec), Path(args.out)))
        return 0
    if args.worker_cmd == "guest":
        return await _guest(args)
    pool = load_pool(Path(args.pool))
    if args.worker_cmd == "pool":
        from ..platform_identity import boot_identity

        try:
            host_boot = boot_identity()
        except (OSError, ValueError, subprocess.SubprocessError):
            host_boot = None
        views = assess_pool(pool, host_boot=host_boot, allow_stand_in=args.allow_stand_in)
        _print([{"guest_id": v.guest_id, "kind": v.kind, "eligible": v.eligible, "refusals": v.refusals,
                 "isolation": v.statement(), "boot": (v.identity or {}).get("boot"),
                 "desktop": (v.identity or {}).get("desktop")} for v in views])
        return 0 if all(v.eligible for v in views) else 2
    ledger = Ledger(Path(args.ledger) if args.ledger else default_ledger())
    dispatcher = Dispatcher(pool, ledger, Path(args.results), allow_stand_in=args.allow_stand_in)
    if args.worker_cmd == "status":
        _print({"jobs": ledger.rows()})
        return 0
    if args.worker_cmd == "stop":
        _print(dispatcher.stop(args.job_id))
        return 0
    if args.worker_cmd == "collect":
        report = await dispatcher.run([], wait=args.wait, timeout_s=args.timeout)
        _print(report)
        return 0
    jobs = [load_job(Path(p)) for p in args.jobs]
    report = await dispatcher.run(jobs, wait=args.wait, timeout_s=args.timeout)
    _print(report)
    return 0 if not report["not_dispatched"] else 2


def main(argv: list[str] | None = None) -> int:
    """Standalone entry (`python -m jevdual.workers ...`) for guests without the full CLI wiring."""
    import argparse
    import asyncio

    parser = argparse.ArgumentParser(prog="footwork")
    sub = parser.add_subparsers(dest="cmd", required=True)
    add_parser(sub)
    args = parser.parse_args(argv)
    try:
        return asyncio.run(args.fn(args))
    except SpecError as exc:
        print(f"stopped: {exc.code}: {exc.detail}", file=sys.stderr)
        return 7
