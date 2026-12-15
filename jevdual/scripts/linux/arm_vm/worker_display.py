"""Inside the worker VM only. One loopback fixture in a new, single-window X server."""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from jevdual.workers.evidence import verify_bundle
from jevdual.workers.guest import GuestAgent
from jevdual.workers.spec import GUEST_SCHEMA, JOB_SCHEMA, job_digest, parse_job, parse_manifest

from evals.film_battery.server import serving
from scripts.linux.arm_vm.probe import check_network
from scripts.linux.arm_vm.worker import EXCHANGE, ROOT
from scripts.linux.portable_browser import active_window, fixture, near, rect, screen_bounds
from scripts.linux.portable_desktop import Blocked, command, owned_process, require, until

APP = "Chromium-browser"
TRACE = "glide.jsonl"
LAYOUTS = ("harbor", "folio")


def pointer():
    from jevdual.linux_x11_pointer import _CtypesXTestBackend

    with contextlib.closing(_CtypesXTestBackend()) as display:
        x, y, buttons = display.query_pointer()
        require(buttons == 0, "pointer_busy")
        return x, y


def job(layout, revision=None):
    require(layout in LAYOUTS, "unknown_layout")
    if revision is not None:
        require(re.fullmatch("[0-9a-f]{40}", revision), "bad_revision")
    record = revision is not None
    steps = [{"tool": "glide"}]
    if record:
        steps = [{"tool": "barrier"}, *steps, {"wait_ms": 750}]
    return parse_job(
        {
            "schema": JOB_SCHEMA,
            "job_id": f"record-{revision[:8]}-{layout}" if record else "display-" + layout,
            "guest": "worker-" + layout,
            "app": APP,
            "record": record,
            "steps": steps,
            "max_seconds": 65 if record else 35,
        }
    )


def capture_spec(pid, xid):
    require(type(pid) is int and type(xid) is int and min(pid, xid) > 0, "window_required")
    display = os.environ["DISPLAY"]
    require(re.fullmatch(r":[0-9]+(?:\.0)?", display), "local_display_required")
    recorder = {
        "argv": [
            "/usr/bin/ffmpeg",
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "x11grab",
            "-framerate",
            "24",
            "-window_id",
            str(xid),
            "-video_size",
            "1440x960",
            "-draw_mouse",
            "1",
            "-i",
            display,
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-threads",
            "1",
            "-pix_fmt",
            "yuv420p",
            "{output}",
        ],
        "output": "recording.mp4",
        "stop_signal": "SIGINT",
        "stop_exit_codes": [0, 255],
        "settle_ms": 1200,
        "stop_timeout_s": 10,
    }
    tools = {
        "barrier": {
            "argv": [sys.executable, "-B", "-m", "scripts.linux.arm_vm.worker_barrier", str(pid), str(xid)],
            "timeout_s": 30,
        }
    }
    return recorder, tools


def manifest(layout, target, *, revision=None, pid=None, xid=None):
    spec = job(layout, revision)
    recorder, tools = capture_spec(pid, xid) if spec["record"] else (None, {})
    home = Path.home()
    require(str(home) == "/home/qualifier" and (home / ".profile-in-use").is_file(), "wrong_home")
    return parse_manifest(
        {
            "schema": GUEST_SCHEMA,
            "guest_id": spec["guest"],
            "isolation": "vm",
            "exchange": str(EXCHANGE),
            "state": str(home / "queue"),
            "apps": [APP],
            "env": {
                key: os.environ[key]
                for key in (
                    "DISPLAY",
                    "XAUTHORITY",
                    "PATH",
                    "HOME",
                    "LANG",
                    "PYTHONPATH",
                    "JEVDUAL_PURE_PY",
                    "XDG_RUNTIME_DIR",
                    "XDG_SESSION_TYPE",
                    "PYTHONDONTWRITEBYTECODE",
                )
            },
            "recorder": recorder,
            "tools": {
                **tools,
                "glide": {
                    "argv": [
                        sys.executable,
                        "-m",
                        "jevdual.cli",
                        "glide",
                        *map(str, target),
                        "--mode",
                        "exclusive_desktop",
                        "--app",
                        APP,
                        "--record",
                        "{artifact_dir}/" + TRACE,
                    ],
                    "timeout_s": 20,
                    "custody": "inherit",
                },
            },
        }
    )


def validate_trace(line, before, here, target):
    posts = line["posted_samples"]
    require(
        line["schema"] == "pointer_gesture/1"
        and line["kind"] == "glide"
        and line["outcome"] == "arrived"
        and line["clock"] == "CLOCK_MONOTONIC"
        and line["completeness"] == "complete"
        and line["geometry_complete"] is True
        and line["posted_basis"].startswith("XTest")
        and not line.get("post_errors"),
        "trace",
    )
    require(
        line["posted"] == len(posts) >= 2
        and all(p["event"] == "move" for p in posts)
        and all(p["t_ns"] <= p["post_returned_ns"] for p in posts)
        and all(a["post_returned_ns"] <= b["t_ns"] for a, b in itertools.pairwise(posts)),
        "invalid_posts",
    )
    require(
        tuple(line["start"]) == before
        and near(here, target)
        and near(line["final_location"], here)
        and near((posts[-1]["x"], posts[-1]["y"]), here)
        and tuple(line["requested_target"]) == target,
        "wrong_endpoint",
    )
    return len(posts)


def window(pid, xid, url, layout):
    require(active_window(pid) == xid and len(command("wmctrl", "-lp").splitlines()) == 1, "wrong_window")
    require(command("xprop", "-id", str(xid), "WM_CLASS").strip().endswith(f', "{APP}"'), "wrong_class")
    client, _ = screen_bounds(xid)
    page = fixture(url)
    screen = page["after"]
    require(screen["app"] == layout, "wrong_layout")
    if page["events"]:
        kinds = {entry.get("kind") for entry in page["events"]}
        raise Blocked("startup_geometry" if kinds <= {"resize", "visibility"} else "startup_mutation")
    x, y, w, h = client
    require((x, y, w, h) == (0, 0, 1440, 960) and screen["viewport"] == [w, h, 1], "not_full_client")
    a, b, c, d = rect(screen)
    return (round(a + c / 2), round(b + d / 2)), page


def verify_window(state, pid, xid, url, here, layout, target, page):
    endpoint, after = window(pid, xid, url, layout)
    require(endpoint == target and page["after"] == after["after"], "changed_app")
    pointer_log = after["page_pointer"]
    samples = pointer_log["samples"]
    require(
        pointer_log["dropped"] == 0
        and len(samples) >= 2
        and all(p[1] == "pointermove" for p in samples)
        and near(samples[-1][2:4], here),
        "pointer_not_observed",
    )
    state["browser_moves"] = len(samples)


def verify_worker(result, spec):
    require(
        result["isolation"]["basis"] == "vm"
        and result["isolation"]["level"] == "operator_declared"
        and result["clock"]["domain"] == "guest_monotonic"
        and not result["clock"]["boot_changed"],
        "wrong_isolation",
    )
    custody = [e for e in result["events"] if e["stage"].startswith("custody_")]
    require(
        [e["stage"] for e in custody]
        == ["custody_acquired", "custody_lent", "custody_returned", "custody_released"]
        and custody[2]["left_held"] == 0,
        "handoff",
    )
    from jevdual.point_drag import app_claim_resources

    resources = set(app_claim_resources(APP))
    require({"desktop", "app/chromium-browser"} <= resources, "missing_resources")
    require(
        set(custody[1]["resources"]) == resources
        and set(custody[0]["resources"]) == resources | {"worker/guest/" + spec["guest"], "worker/recorder"},
        "wrong_claim",
    )
    require(
        result["status"] == "completed"
        and not result["omitted"]
        and len(result["steps"]) == len(spec["steps"])
        and all(item.get("exit_code") == 0 for item in result["steps"]),
        "step_failed",
    )


async def dispatch(report, agent, spec, before, target):
    key = spec["job_id"]
    incoming = agent.inbox / (key + ".json")
    if spec["record"]:
        from jevdual.artifacts import read_regular

        deadline = time.monotonic() + 45
        while not incoming.exists():
            require(time.monotonic() < deadline, "dispatch_timeout")
            await asyncio.sleep(0.05)
        require(
            json.loads(read_regular(incoming, limit=2048)) == spec
            and list(agent.inbox.glob("*.json")) == [incoming],
            "unexpected_job",
        )
    else:
        with incoming.open("x") as stream:
            json.dump(spec, stream)
    report["stage"] = "run"
    completed = await agent.run_once()
    require(len(completed) == 1, "job_count")
    directory = agent.outbox / key
    report["stage"] = "verify"
    bundle = verify_bundle(
        directory, job_id=key, job_digest=job_digest(spec), guest_id=spec["guest"], boot=agent.boot
    )
    result = bundle["result"]
    report["completed"] = result["status"] == "completed"
    report["step_codes"] = [e.get("exit_code") for e in result["steps"]]
    verify_worker(result, spec)
    require(await agent.run_once() == [], "work_repeated")
    registry = agent.registry.status()
    require(not registry["requests"] and not registry["reservations"], "left_held")
    report["custody_released"] = True
    here = pointer()
    lines = (directory / TRACE).read_text().splitlines()
    require(len(lines) == 1, "trace_count")
    trace = json.loads(lines[0])
    report["moves"] = validate_trace(trace, before, here, target)
    if spec["record"]:
        verify_recording(result, trace)
        report["recorded"] = True
    return here


def verify_recording(result, trace):
    recorder = result["recorder"]
    gate, motion, hold = result["steps"]
    require(
        recorder.get("forced") is False
        and recorder["exit_code"] in (0, 255)
        and recorder.get("output") == "recording.mp4"
        and 0 < recorder["output_bytes"] <= 32 * 1024**2
        and gate["tool"] == "barrier"
        and motion["tool"] == "glide"
        and hold["kind"] == "wait",
        "recording",
    )
    require(
        recorder["started_mono_ns"]
        <= gate["started_mono_ns"]
        < gate["ended_mono_ns"]
        <= motion["started_mono_ns"]
        <= trace["posted_samples"][0]["t_ns"]
        < trace["posted_samples"][-1]["post_returned_ns"]
        <= motion["ended_mono_ns"]
        <= hold["started_mono_ns"]
        < hold["ended_mono_ns"]
        <= recorder["stopped_mono_ns"],
        "recording_bounds",
    )


@contextlib.contextmanager
def entry_page(server):
    """Give the window manager time to finish before the app has an observer."""
    pages = {
        "entry": (
            b'<!doctype html><title>Preparing</title><script src="entry.js" defer></script>',
            "text/html",
        ),
        "entry.js": (
            b"""
let since;
function clear() { since = undefined; }
for (const event of ['resize', 'blur', 'visibilitychange']) addEventListener(event, clear);
function check(t) {
  if (document.visibilityState === 'visible' && document.hasFocus() &&
      innerWidth === 1440 && innerHeight === 960 && devicePixelRatio === 1) {
    since ??= t;
    if (t - since >= 400) return location.replace('./');
  } else clear();
  requestAnimationFrame(check);
}
requestAnimationFrame(check);
""",
            "text/javascript",
        ),
    }
    with server.lock:
        attempt = server.current
        require(not attempt.assets.keys() & pages.keys() and not attempt.sequence, "used_fixture")
        attempt.assets.update(pages)
    try:
        yield server.info()["url"] + "entry"
    finally:
        with server.lock:
            for key in pages:
                del attempt.assets[key]


def operate(report, layout, revision=None):
    report["stage"] = "prerequisites"
    require(not list(EXCHANGE.iterdir()), "nonempty")
    require(
        "window_id" in command("ffmpeg", "-hide_banner", "-h", "demuxer=x11grab"),
        "window_capture_unavailable",
    )
    with owned_process("openbox"):
        report["stage"] = "manager"
        until(
            lambda: (
                "_NET_SUPPORTING_WM_CHECK(WINDOW)" in command("xprop", "-root", "_NET_SUPPORTING_WM_CHECK")
                and "Openbox" in command("wmctrl", "-m")
            )
        )
        require(not command("wmctrl", "-lp").strip(), "preexisting_client")
        with serving("visible_filter", app=layout) as server, entry_page(server) as start_url:
            url = server.info()["url"]
            require(re.fullmatch(r"http://127\.0\.0\.1:[0-9]+/[0-9a-f]{32}/", url), "wrong_url")
            profile = Path.home() / "scratch-chrome"
            profile.mkdir(mode=0o700)
            (Path.home() / ".profile-in-use").touch(exist_ok=False)
            report["stage"] = "launch"
            process = owned_process(
                "/usr/lib/chromium/chromium",
                "--user-data-dir=" + str(profile),
                "--kiosk",
                "--ozone-platform=x11",
                "--disable-background-networking",
                "--disable-sync",
                "--disable-component-update",
                "--no-default-browser-check",
                "--no-first-run",
                "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
                "--force-device-scale-factor=1",
                "--disable-extensions",
                "--disable-dev-shm-usage",
                start_url,
            )
            with contextlib.ExitStack() as stack:
                # The HTTP handler takes this same lock. Keep the page blank until
                # Openbox has put the owned client into its fullscreen position.
                with server.lock:
                    chrome = stack.enter_context(process)

                    def active():
                        require(chrome.poll() is None, "chrome_exited")
                        client = active_window(chrome.pid)
                        if client and screen_bounds(client)[0] == (0, 0, 1440, 960):
                            return client
                        return None

                    xid = until(active)
                report["stage"] = "page"
                target, page = window(chrome.pid, xid, url, layout)
                before = pointer()
                require(not near(before, target), "no_motion")
                report["stage"] = "agent"
                agent = GuestAgent(manifest(layout, target, revision=revision, pid=chrome.pid, xid=xid))
                agent.open()
                try:
                    here = asyncio.run(dispatch(report, agent, job(layout, revision), before, target))
                    report["stage"] = "readback"
                    time.sleep(0.45)
                    verify_window(report, chrome.pid, xid, url, here, layout, target, page)
                finally:
                    agent.close()
            until(lambda: not command("wmctrl", "-lp").strip())
    report["stage"] = "released"
    report["passed"] = True


def main():
    os.umask(0o077)
    report = {"passed": False, "stage": "start"}
    try:
        require(
            os.environ.get("XDG_SESSION_TYPE") == "x11"
            and not os.environ.get("WAYLAND_DISPLAY")
            and os.getuid() == 1000
            and sys.argv[1] in LAYOUTS,
            "wrong_desktop",
        )
        check_network(report)
        mode = (ROOT / "mode").read_text().strip()
        require(
            mode in ("rehearse", "worker-" + sys.argv[1])
            and any(
                row.split()[:3] == ["fw_exchange", str(EXCHANGE), "virtiofs"]
                for row in Path("/proc/mounts").read_text().splitlines()
            ),
            "wrong_guest",
        )
        revision = None if mode == "rehearse" else (ROOT / "revision").read_text().strip()
        operate(report, sys.argv[1], revision)
    except subprocess.CalledProcessError as exc:
        report["reason"] = (
            exc.cmd[0] if exc.cmd[0] in ("ffmpeg", "wmctrl", "xprop", "xwininfo") else "subprocess"
        )
    except Exception as exc:  # noqa: BLE001 - guest reports carry only bounded codes
        code = str(exc) if isinstance(exc, Blocked) else getattr(exc, "code", None) or type(exc).__name__
        report["reason"] = (
            code if isinstance(code, str) and re.fullmatch("[A-Za-z_]{1,60}", code) else "unavailable"
        )
    print(json.dumps(report), flush=True)


if __name__ == "__main__":
    main()
