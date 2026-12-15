"""Host side of the two-VM development qualification. Use only with Boot.swift --worker."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import re
import stat
import sys
import tempfile
import time
from pathlib import Path

from jevdual.artifacts import read_regular
from jevdual.workers.evidence import EvidenceError, copy_bundle, verify_bundle
from jevdual.workers.host import Dispatcher, Ledger
from jevdual.workers.spec import SpecError, job_digest

from scripts.linux.arm_vm.receipts import PREFIX, _file, _pairs
from scripts.linux.arm_vm.worker_barrier import marked, marker
from scripts.linux.arm_vm.worker_display import (
    LAYOUTS,
    TRACE,
    job,
    validate_trace,
    verify_recording,
    verify_worker,
)
from scripts.linux.arm_vm.worker_media import decode
from scripts.linux.portable_desktop import Blocked, require

LIMIT = 32 * 1024**2


def private(path):
    info = path.lstat()
    require(
        path.resolve() == path
        and stat.S_ISDIR(info.st_mode)
        and info.st_uid == os.getuid()
        and info.st_mode & 0o077 == 0,
        "unsafe_directory",
    )


def shutdown(directory, revision, boot):
    require(
        _file(directory / "boot.log", 512).splitlines() == [b"guest_started", b"guest_stopped"], "shutdown"
    )
    data = _file(directory / "serial.log", 1024**2)
    rows = [
        json.loads(line.split(PREFIX, 1)[1], object_pairs_hook=_pairs)
        for line in data.splitlines()
        if PREFIX in line
    ]
    require(len(rows) == 1, "console")
    report = rows[0]
    require(
        report["schema"] == "footwork.vm-worker/1"
        and report["isolated"] is True
        and report["commit"] == revision
        and report["uid"] == 1000
        and report["boot_digest"] == hashlib.sha256((boot + "\n").encode("ascii")).hexdigest()
        and report["status"] == "released"
        and report["returncode"] == 0,
        "guest_failed",
    )
    worker = report["worker"]
    require(
        all(worker[key] is True for key in ("passed", "recorded", "completed", "custody_released"))
        and worker["stage"] == "released"
        and worker["step_codes"] == [0, 0, 0]
        and type(worker["browser_moves"]) is int
        and 2 <= worker["browser_moves"] <= 4096,
        "guest_evidence",
    )
    return worker


def check_tamper(directory, binding):
    with tempfile.TemporaryDirectory(dir=directory.parent) as tmp:
        copy = Path(tmp) / "copy"
        copy_bundle(directory, copy, max_file_bytes=LIMIT)
        verify_bundle(copy, **binding)
        with (copy / "recording.mp4").open("r+b") as stream:
            value = stream.read(1)
            stream.seek(0)
            stream.write(bytes([value[0] ^ 1]))
        try:
            verify_bundle(copy, **binding)
        except EvidenceError as exc:
            require(exc.code == "digest_mismatch", "tamper_wrong_error")
        else:
            raise Blocked("tamper_accepted")
    verify_bundle(directory, **binding)


def check_result(spec, collected, view, revision):
    key = spec["job_id"]
    boot = view.identity["boot"]
    worker = shutdown(view.exchange.parent, revision, boot)
    require(
        collected["status"] == "completed"
        and not collected["notes"]
        and collected["guest_id"] == view.guest_id
        and collected["job_id"] == key,
        "collection_failed",
    )
    binding = {
        "job_id": key,
        "job_digest": job_digest(spec),
        "guest_id": spec["guest"],
        "boot": boot,
        "max_file_bytes": LIMIT,
    }
    path = Path(collected["path"])
    checked = verify_bundle(path, **binding)
    result = checked["result"]
    require(
        checked["bundle"]["binding"] == collected["binding"]
        and result["manifest_digest"] == view.identity["manifest_digest"]
        and result["clock"]["boots"] == [boot]
        and result["clock"]["sealed_boot"] == boot
        and all(e["boot"] == boot for e in result["events"]),
        "binding",
    )
    verify_worker(result, spec)
    trace = json.loads(read_regular(path / TRACE, limit=2 * 1024**2), object_pairs_hook=_pairs)
    count = validate_trace(
        trace, (720, 480), tuple(trace["final_location"]), tuple(trace["requested_target"])
    )
    require(count == worker["moves"], "post_count")
    verify_recording(result, trace)
    video = path / "recording.mp4"
    require(video.stat().st_size == result["recorder"]["output_bytes"], "size")
    check_tamper(path, binding)
    return {
        "decoded": decode(video, trace),
        "posted_moves": count,
        "browser_moves": worker["browser_moves"],
        "bundle_members": len(checked["bundle"]["files"]),
        "tamper_refused": True,
        "verified": True,
        "released": True,
    }


async def ready(predicate, seconds, code):
    end = time.monotonic() + seconds
    while not predicate():
        require(time.monotonic() < end, code)
        await asyncio.sleep(0.05)


async def run(root, revision, report):
    require(re.fullmatch("[0-9a-f]{40}", revision), "bad_revision")
    private(root)
    stem = revision[:8]
    pool_root = root / (stem + "-pool")
    pool_root.mkdir(mode=0o700)
    jobs = [job(layout, revision) for layout in LAYOUTS]
    pool = [
        {
            "guest_id": spec["guest"],
            "exchange": str(root / (stem + "-" + spec["guest"]) / "exchange"),
            "kind": "vm",
        }
        for spec in jobs
    ]
    shares = [Path(g["exchange"]) for g in pool]
    report["stage"] = "identity"
    await ready(lambda: all((d / "identity.json").exists() for d in shares), 60, "identity_timeout")
    for path in shares:
        private(path.parent)
        private(path)
        private(path / "inbox")
        require(not any((path / name).exists() for name in ("ready", "release")), "stale_barrier")
    dispatcher = Dispatcher(pool, Ledger(pool_root / "dispatch.sqlite"), pool_root / "results")
    views = dispatcher.views()
    require(len(views) == 2 and all(v.eligible for v in views.values()), "pool_identity")
    report["distinct_boots"] = True
    report["stage"] = "send"
    sent = await dispatcher.run(jobs, wait=False)
    require(
        len(sent["sent"]) == 2
        and len(sent["in_flight"]) == 2
        and not sent["pending"]
        and not sent["not_dispatched"]
        and not sent["collected"],
        "dispatch",
    )
    report["stage"] = "barrier"
    await ready(
        lambda: all(marked(views[s["guest"]].exchange, "ready", s["job_id"]) for s in jobs),
        20,
        "barrier_timeout",
    )
    for spec in jobs:
        marker(views[spec["guest"]].exchange, "release", spec["job_id"])
    report["barrier"] = True
    report["stage"] = "collection"
    collected = []

    def received():
        collected.extend(dispatcher.collect())
        return len(collected) == 2

    await ready(received, 60, "collection_timeout")
    for spec in jobs:
        try:
            dispatcher.send(spec, views[spec["guest"]])
        except SpecError as exc:
            require(exc.code == "already_dispatched", "duplicate_wrong_reason")
        else:
            raise Blocked("duplicate_dispatched")
    report["duplicates_refused"] = True
    report["stage"] = "shutdown"
    await ready(
        lambda: all(b"guest_stopped" in _file(d.parent / "boot.log", 512) for d in shares),
        60,
        "shutdown_timeout",
    )
    report["stage"] = "verification"
    both = {item["job_id"]: item for item in collected}
    for layout, spec in zip(LAYOUTS, jobs, strict=True):
        report[layout] = check_result(spec, both[spec["job_id"]], views[spec["guest"]], revision)
    report.update(stage="verified", passed=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--execute-pair", required=True, action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    report = {"schema": "footwork.vm-pair/1", "stage": "startup", "passed": False}
    try:
        asyncio.run(run(args.root, args.revision, report))
    except Exception as exc:  # noqa: BLE001 - no private filenames or recorder output
        report["reason"] = str(exc) if isinstance(exc, Blocked) else type(exc).__name__
    print(json.dumps(report, allow_nan=False, sort_keys=True))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
