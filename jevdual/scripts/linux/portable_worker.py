"""Exercise a real Footwork glide as a local stand-in recording worker stage."""

import asyncio
import itertools
import json
import os
import platform
import re
import sys
import time
from importlib.metadata import version
from pathlib import Path

from jevdual import linux_guards
from jevdual.workers.evidence import verify_bundle
from jevdual.workers.guest import GuestAgent
from jevdual.workers.spec import GUEST_SCHEMA, JOB_SCHEMA, job_digest, parse_job, parse_manifest

from scripts.linux.portable_browser import (
    failure_code,
    independent_pointer,
    loopback_only,
    near,
    stage,
    start_accessibility,
)
from scripts.linux.portable_desktop import (
    INITIAL,
    app_command,
    command,
    digest,
    frames,
    observe,
    owned_process,
    require,
    top_window,
    until,
)

TARGET = (580, 465)
APP = "Mousepad"
GUEST = "linux-local"
TRACE = "glide.jsonl"


def manifest(home):
    # Literal CLI only. The job carries no executable arguments or user data.
    tool = {
        "argv": [
            sys.executable,
            "-m",
            "jevdual.cli",
            "glide",
            *map(str, TARGET),
            "--mode",
            "exclusive_desktop",
            "--app",
            APP,
            "--record",
            "{artifact_dir}/" + TRACE,
        ],
        "timeout_s": 15,
    }
    env = {
        k: os.environ[k]
        for k in (
            "DISPLAY",
            "XAUTHORITY",
            "HOME",
            "LANG",
            "PATH",
            "PYTHONPATH",
            "JEVDUAL_PURE_PY",
            "PYTHONDONTWRITEBYTECODE",
            "PYTHONFAULTHANDLER",
            "XDG_RUNTIME_DIR",
            "XDG_SESSION_TYPE",
        )
    }
    return parse_manifest(
        {
            "schema": GUEST_SCHEMA,
            "guest_id": GUEST,
            "isolation": "stand_in",
            "exchange": str(home / "exchange"),
            "state": str(home / "worker"),
            "apps": [APP],
            "env": env,
            "limits": {
                "max_job_seconds": 25,
                "max_step_seconds": 15,
                "max_steps": 1,
                "custody_wait_s": 0,
                "max_files": 4,
                "max_file_bytes": 1_000_000,
                "max_artifact_bytes": 2_000_000,
            },
            "tools": {"ordinary": tool, "granted": tool | {"custody": "inherit"}},
        }
    )


def document_unchanged(pid, xid, scratch):
    hit = linux_guards.x11_window_at(TARGET)
    require(
        (hit["pid"], hit["window_id"]) == (pid, xid) and not hit.get("override_redirect"),
        "unexpected_recipient",
    )
    require(
        scratch.read_text() == INITIAL and observe(pid, "text")["sha256"] == digest(INITIAL),
        "scratch_changed",
    )


def handoff(events, granted):
    custody = [e for e in events if e["stage"].startswith("custody_")]
    labels = [e["stage"] for e in custody]
    expected = ["custody_acquired", "custody_released"]
    if granted:
        expected[1:1] = ["custody_lent", "custody_returned"]
    require(labels == expected, "wrong_custody_sequence")
    require(all(a["mono_ns"] <= b["mono_ns"] for a, b in itertools.pairwise(custody)), "nonmonotonic_custody")
    worker = set(custody[0]["resources"])
    require(
        {"desktop", "worker/recorder", "worker/guest/" + GUEST, "app/mousepad"} <= worker,
        "missing_worker_custody",
    )
    if granted:
        resources = set(custody[1]["resources"])
        require(
            resources == {r for r in worker if not r.startswith("worker/")} and custody[2]["left_held"] == 0,
            "custody_scope",
        )
    return labels


def trace_evidence(line, here, before):
    posts = line["posted_samples"]
    require(
        line["schema"] == "pointer_gesture/1"
        and line["clock"] == "CLOCK_MONOTONIC"
        and line["outcome"] == "arrived"
        and line["kind"] == "glide"
        and line["completeness"] == "complete"
        and line["geometry_complete"] is True
        and line["posted_basis"].startswith("XTest")
        and not line.get("post_errors"),
        "trace_incomplete",
    )
    require(
        posts
        and line["posted"] == len(posts)
        and len(posts) >= 2
        and all(p["event"] == "move" for p in posts),
        "non_move_or_missing_posts",
    )
    require(
        near(here, TARGET)
        and tuple(before) == tuple(line["start"])
        and near(here, line["final_location"])
        and tuple(line["requested_target"]) == TARGET
        and near(here, (posts[-1]["x"], posts[-1]["y"])),
        "wrong_endpoint",
    )
    return {"moves": len(posts), "buttons": 0, "complete": True, "backend": "XTest", "endpoint": here}


def report_from_log(path, record):
    raw = path.read_text(errors="replace")
    record["aborted"] = "Fatal Python error: Aborted" in raw or "invalid pointer" in raw
    record["class_reader_fault_site"] = bool(re.search(r'linux_guards.py", line \d+ in _x11_read_class', raw))
    data = [json.loads(row) for row in raw.splitlines() if row.startswith('{"outcome":')]
    require(len(data) == 1, "cli_report_unavailable")
    item = data[0]
    record.update(outcome=item["outcome"], moves=item["moves_posted"])
    if item.get("code") in (
        "desktop_busy",
        "app_busy",
        "point_covered",
        "recipient_unreadable",
        "claim_refused",
        "path_hot_corner",
        "point_off_display",
    ):
        record["code"] = item["code"]
    return item


async def attempt(agent, record, granted):
    tool = "granted" if granted else "ordinary"
    key = "job-" + tool
    job = parse_job(
        {
            "schema": JOB_SCHEMA,
            "job_id": key,
            "guest": GUEST,
            "app": APP,
            "record": False,
            "steps": [{"tool": tool}],
            "max_seconds": 25,
        },
        agent.m,
    )
    before = independent_pointer()
    require(not near(before, TARGET), "already_at_endpoint")
    with (agent.inbox / f"{key}.json").open("x") as stream:
        json.dump(job, stream)
    jobs = await agent.run_once()
    require(len(jobs) == 1, "job_count")
    here = independent_pointer()
    directory = agent.outbox / key
    bundle = verify_bundle(directory, job_id=key, job_digest=job_digest(job), guest_id=GUEST, boot=agent.boot)
    result = bundle["result"]
    require(
        result["isolation"]["basis"] == "stand_in" and result["isolation"]["level"] == "none",
        "unexpected_isolation",
    )
    require(
        result["clock"]["domain"] == "guest_monotonic" and not result["clock"]["boot_changed"],
        "clock_changed",
    )
    require(len(result["steps"]) == 1, "step_count")
    step = result["steps"][0]
    record.update(
        status=result["status"],
        exit=step.get("exit_code"),
        bundle_verified=True,
        before=before,
        after=here,
        trace_present=(directory / TRACE).exists(),
    )
    state = agent.registry.status()
    record["registry_empty"] = not state["requests"] and not state["reservations"]
    require(record["registry_empty"], "left_held")
    record["custody"] = handoff(result["events"], granted)
    report = report_from_log(directory / "step-00.log", record)
    if not granted:
        require(
            result["status"] == "failed"
            and result["reason"] == "step_exited"
            and step["exit_code"] == 4
            and report.get("code") == "desktop_busy"
            and report["outcome"] == "refused"
            and not record["trace_present"]
            and record["moves"] == 0
            and before == here,
            "ungranted_not_refused",
        )
        return
    require(
        result["status"] == "completed"
        and step["exit_code"] == 0
        and step["custody"] == "inherited"
        and report["outcome"] == "arrived",
        "granted_failed",
    )
    lines = (directory / TRACE).read_text().splitlines()
    require(len(lines) == 1, "trace_count")
    record["trace"] = trace_evidence(json.loads(lines[0]), here, before)
    require(record["trace"]["moves"] == record["moves"], "post_count_mismatch")


def execute(result, proc, scratch):
    pid, xid = until(lambda: top_window(scratch.name, "mousepad", proc.pid))
    command("wmctrl", "-ir", str(xid), "-b", "remove,maximized_vert,maximized_horz")
    command("wmctrl", "-ir", str(xid), "-e", "0,80,60,1100,760")
    time.sleep(1)
    result["evidence"]["client"] = frames(xid)[0]
    document_unchanged(pid, xid, scratch)
    agent = GuestAgent(manifest(Path.home()))
    agent.open()
    try:
        for name in ("ordinary", "granted"):
            with stage(result, name):
                record = result["evidence"][name] = {}
                try:
                    asyncio.run(attempt(agent, record, name == "granted"))
                finally:
                    document_unchanged(pid, xid, scratch)
                    record["document_unchanged"] = True
    finally:
        agent.close()


def run(revision):
    require(
        os.getuid() != 0
        and Path("/.dockerenv").is_file()
        and Path.cwd() == Path.home()
        and re.fullmatch(r"/tmp/footwork-x11\.worker-[A-Za-z0-9]{8}", str(Path.home()))
        and re.fullmatch(r":\d+", os.environ.get("DISPLAY", ""))
        and loopback_only(Path("/sys/class/net"))
        and re.fullmatch("[0-9a-f]{40}", revision),
        "outside_worker",
    )
    result = {
        "commit": revision,
        "isolation": "stand_in",
        "vm": "unassessed",
        "recorder": False,
        "platform": [
            platform.freedesktop_os_release()["PRETTY_NAME"],
            platform.release(),
            platform.machine(),
        ],
        "driver": version("cua-driver"),
        "target": TARGET,
        "checks": {},
        "errors": {},
        "evidence": {},
    }
    try:
        with owned_process("openbox"):
            until(
                lambda: (
                    "_NET_SUPPORTING_WM_CHECK(WINDOW)"
                    in command("xprop", "-root", "_NET_SUPPORTING_WM_CHECK")
                    and "Openbox" in command("wmctrl", "-m")
                )
            )
            with stage(result, "accessibility"):
                start_accessibility(result["evidence"])
            scratch, argv = app_command(False)
            with owned_process(*argv) as proc:
                execute(result, proc, scratch)
    except Exception as exc:  # noqa: BLE001 - only fixed source sites, never raw jobs or logs
        result["errors"]["runtime"] = failure_code(exc)
        tb = exc.__traceback__
        lines = []
        while tb:
            if tb.tb_frame.f_code.co_filename == __file__:
                lines.append(tb.tb_lineno)
            tb = tb.tb_next
        result["evidence"]["sites"] = lines
    result["qualified"] = not result["errors"] and all(
        result["checks"].get(k) is True for k in ("accessibility", "ordinary", "granted")
    )
    Path("receipt.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    run(sys.argv[1])
