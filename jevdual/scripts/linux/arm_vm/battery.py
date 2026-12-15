"""One filmed CLI workflow on the disposable X11 VM. No host desktop route."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

from jevdual import browser_driver, coordination
from jevdual.artifacts import read_regular

from evals.film_battery.__main__ import _read
from evals.film_battery.catalog import SCENARIOS
from evals.film_battery.server import serving
from scripts.linux.arm_vm.worker import EXCHANGE, ROOT
from scripts.linux.arm_vm.worker_display import APP, LAYOUTS, capture_spec, entry_page, pointer
from scripts.linux.arm_vm.writer import start_accessibility
from scripts.linux.portable_browser import active_window, fixture, screen_bounds
from scripts.linux.portable_desktop import Blocked, command, owned_process, require, until
from scripts.linux.portable_input import _one_shot, active_holder, cli, do, journal


def clicks(*labels):
    return [("click", name) for name in labels]


def field(name, value):
    return [
        ("click", name, "--until", name, "--condition", "focused", "--timeout", "5"),
        ("type", name, value, "--ready", "focused"),
    ]


ROUTES = {
    "visible_filter": clicks("Open"),
    "panel_filter": [
        (
            "scroll",
            "All orders",
            "down",
            "400",
            "--until",
            "Closed",
            "--condition",
            "visible",
            "--timeout",
            "5",
        ),
        *clicks("Closed"),
    ],
    "multi_field": [*field("Name", "Atlas"), *field("City", "Lima"), *clicks("Save")],
    "multiline_document": [*field("Note", "Packing list\nBlue folder"), *clicks("Save")],
    "drag_card": [("drag", "Atlas", "Doing")],
    "nested_menu": clicks("View", "Theme", "Dark"),
    "map_exploration": clicks("Pan east", "Zoom in", "Pier"),
    "export_file": clicks("Export", "CSV", "Save orders.csv"),
    "switch_apps": [*clicks("Switch apps"), *field("Reference note", "LIME-24")],
    "recover_recording": clicks("Start", "Dismiss", "Retry", "Stop"),
}
SESSION = Path("session")
FILES = ("take-events.jsonl", "pointer-gestures.jsonl", "session.jsonl")


def members(scenario):
    names = {"before.json", "after.json", "pointer-gestures.jsonl", "take.mp4"}
    if scenario == "drag_card":
        return names | {"drag.json"}
    if scenario == "recover_recording":
        names.add("playback-start.json")
    return names | set(FILES) | {f"step-{i}.json" for i in range(len(ROUTES[scenario]))}


def member_digest(data):
    return {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}


def member_limit(name):
    return (32 if name == "take.mp4" else 4) * 1024**2


def scene(proc, xid):
    require(proc.poll() is None and browser_driver.chrome_pid() == proc.pid, "browser_changed")
    require(active_window(proc.pid) == xid and len(command("wmctrl", "-lp").splitlines()) == 1, "owner")
    require(command("xprop", "-id", str(xid), "WM_CLASS").strip().endswith(f', "{APP}"'), "wrong_class")
    require(screen_bounds(xid)[0] == (0, 0, 1440, 960), "wrong_geometry")


def save(name, item):
    with (EXCHANGE / name).open("xb") as stream:
        stream.write(json.dumps(item, sort_keys=True, allow_nan=False).encode() + b"\n")


@contextlib.contextmanager
def record(report, chrome, xid):
    scene(chrome, xid)
    args, _ = capture_spec(chrome.pid, xid)
    target = EXCHANGE / "take.mp4"
    require(not target.exists(), "existing_media")
    argv = [str(target) if field == "{output}" else field for field in args["argv"]]
    # Keep input and its observation runnable on the one-CPU battery guest.
    argv = ["/usr/bin/nice", "-n", "10", *argv]
    with subprocess.Popen(
        argv,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    ) as proc:
        report["record_start"] = time.monotonic_ns()
        try:
            time.sleep(1.2)
            require(proc.poll() is None, "recorder_early_exit")
            scene(chrome, xid)
            yield proc
            scene(chrome, xid)
        finally:
            stopped = proc.poll() is None
            if stopped:
                proc.send_signal(signal.SIGINT)
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=3)
                raise Blocked("recorder_forced") from None
            report["record_stop"] = time.monotonic_ns()
            report["recorder_exit"] = proc.returncode
        require(
            stopped
            and proc.returncode in args["stop_exit_codes"]
            and 0 < target.stat().st_size <= 32 * 1024**2,
            "recording_failed",
        )


def check_start(before, layout, scenario):
    require(
        before["setup"]["app"] == layout
        and before["setup"]["scenario"] == scenario
        and not before["events"]
        and before["before"] == before["after"]
        and before["after"]["active"]
        and before["after"]["viewport"] == [1440, 960, 1]
        and not before["page_pointer"]["dropped"]
        and all(sample[1] == "pointermove" for sample in before["page_pointer"]["samples"]),
        "changed_setup",
    )


def check_end(before, after):
    require(
        before["attempt"] == after["attempt"]
        and before["setup_sha256"] == after["setup_sha256"]
        and after["verified"] is True
        and after["checks"]
        and all(v is True for v in after["checks"].values())
        and after["after"]["visible"]
        and after["after"]["active"]
        and after["after"]["viewport"] == [1440, 960, 1],
        "application_result",
    )
    pointer_log = after["page_pointer"]
    require(
        not pointer_log["dropped"] and any(p[1] == "pointermove" for p in pointer_log["samples"]),
        "missing_movement",
    )


def await_playback(url, before, after):
    """A quiet page may still be decoding the saved canvas. Do not send Stop again."""
    deadline = time.monotonic() + 15
    recorded = after["artifacts"]["library"]["take-1.webm"]
    events = after["events"]
    while True:
        require(time.monotonic() < deadline, "playback_timeout")
        require(
            before["attempt"] == after["attempt"]
            and before["setup_sha256"] == after["setup_sha256"]
            and after["after"]["active"] is True
            and after["events"] == events
            and after["events"]
            and after["artifacts"]["library"] == {"take-1.webm": recorded}
            and after["events"][-1]["clip_sha256"] == recorded["sha256"]
            and after["events"][-1]["kind"] == "finalize"
            and after["events"][-1]["value"] == "take-1.webm"
            and after["checks"].get("ordered_once") is True
            and after["checks"].get("fresh") is True,
            "playback_changed",
        )
        if after["verified"] is True:
            require(
                after["after"]["visible"] is True and after["after"]["data"]["stage"] == "saved",
                "missing_result",
            )
            return after
        data = after["after"]["data"]
        require(
            data["stage"] in ("finalizing", "saved")
            and data["count"] == 1
            and data["active"] is False
            and (data["stage"] != "saved" or not after["checks"]["settled"]),
            "playback_incomplete",
        )
        time.sleep(0.12)
        require(time.monotonic() < deadline, "playback_timeout")
        after = _read(url, reset=False)


def ready(report, step, index):
    op, label, *_ = step
    status, envelope = _one_shot(("look",), {})
    view = envelope.get("data") or {}
    require(
        status == 0
        and view.get("schema") == "footwork.observation"
        and view["incomplete"] is False
        and not view.get("secrets_withheld"),
        "observation",
    )
    matches = [e for e in view["elements"] if e.get("label") == label]
    require(len(matches) == 1, "target_count")
    target = matches[0]["id"]
    snapshot = view["snapshot_id"]
    require(type(target) is int and isinstance(snapshot, str) and snapshot, "target")
    shot = {"op": op, "target": target}
    if op == "scroll":
        shot["direction"] = "down"
    if op == "type":
        shot["verify"] = "field"
    plan = Path(f"plan-{index}.json")
    with plan.open("x") as stream:
        json.dump({"schema": "shot/1", "film": True, "snapshot_id": snapshot, "steps": [shot]}, stream)
    code = cli(report, "preflight", "--plan", str(plan))
    require(code == 0 and report["calls"][-1]["ready"], "preflight")
    return str(target), snapshot


def step_proof(before, after, step, receipt):
    """Never continue a silent click on the strength of an acknowledgement alone."""
    history = before["events"]
    require(
        before["attempt"] == after["attempt"]
        and before["setup_sha256"] == after["setup_sha256"]
        and after["after"]["active"] is True
        and after["events"][: len(history)] == history
        and not after["page_pointer"]["dropped"],
        "changed_step",
    )
    if receipt == "confirmed":
        return "receipt"
    require(receipt == "suspected_noop" and step[0] == "click", "unconfirmed_step")
    delta = after["events"][len(history) :]
    require(len(delta) == 1, "ambiguous_action")
    event = delta[0]
    scenario = before["setup"]["scenario"]
    if scenario == "map_exploration" and step[1] == "Pan east":
        require(
            not history
            and before["after"]["data"] == {"center": [0, 0], "level": 1, "selected": ""}
            and after["after"]["data"] == {"center": [210, 0], "level": 1, "selected": ""}
            and event["kind"] == "pan"
            and event["value"] == [210, 0],
            "pan_unverified",
        )
        return "app_pan"
    if scenario == "multiline_document" and step[1] == "Save":
        intended = ROUTES[scenario][1][2]
        require(
            before["after"]["data"] == {"text": intended, "recent": []}
            and event["kind"] == "save-note"
            and event["value"] == intended
            and after["verified"] is True
            and after["after"]["data"] == {"text": intended, "recent": [intended]}
            and after["artifacts"]["records"] == [{"kind": "save-note", "text": intended}],
            "note_unverified",
        )
        return "app_note"
    raise Blocked("unconfirmed_step")


def perform(report, chrome, xid, url, holder, recorder, route):
    seen = set()
    initial = fixture(url)
    if route == ROUTES["switch_apps"]:
        require(initial["after"]["data"]["reference"] == "LIME-24", "wrong_reference")
    for index, step in enumerate(route):
        report["stage"] = f"preflight_{index}"
        target, snapshot = ready(report, step, index)
        require(snapshot not in seen, "snapshot_reused")
        seen.add(snapshot)
        current = fixture(url)
        require(current["attempt"] == initial["attempt"], "fixture_reset")
        if step[1] in ("Closed", "Retry", "Stop"):
            require(current["after"]["targets"][step[1]]["visible"], "target_not_exposed")
        scene(chrome, xid)
        require(active_holder(holder) and recorder.poll() is None, "owner_lost")
        report["stage"] = f"action_{index}"
        dispatch_start = time.monotonic_ns()
        action = do(report, step[0], target, *step[2:], "--snapshot-id", snapshot)
        dispatch_end = time.monotonic_ns()
        scene(chrome, xid)
        result = fixture(url, action=step[0] != "click" or len(step) == 2)
        require(str(action["target_id"]) == target and action["target_label"] == step[1], "step_recipient")
        proof = step_proof(current, result, step, report["calls"][-1]["receipt"])
        save(
            f"step-{index}.json",
            {
                "before": current,
                "after": result,
                "basis": proof,
                "action_id": action["action_id"],
                "target_id": action["target_id"],
                "snapshot_sha256": hashlib.sha256(snapshot.encode()).hexdigest(),
                "dispatch_start": dispatch_start,
                "dispatch_end": dispatch_end,
            },
        )


def contact(screen):
    points = []
    for label in SCENARIOS["drag_card"].targets:
        box = screen["targets"][label]
        require(
            box["visible"] is True
            and 0 <= box["x"] < box["x"] + box["width"] <= 1440
            and 0 <= box["y"] < box["y"] + box["height"] <= 960,
            "card_hidden",
        )
        points.extend((round(box["x"] + box["width"] / 2), round(box["y"] + box["height"] / 2)))
    require(points[2] > points[0], "wrong_lane")
    return points


def card(report, chrome, xid, url, before):
    # One guarded pointer command owns its own claim, approach and held drag.
    # There is no second browser controller and no concurrent session.
    report["stage"] = "card"
    coords = contact(before["after"])
    save("before.json", before)
    with record(report, chrome, xid) as recorder:
        current = fixture(url)
        require(
            current["attempt"] == before["attempt"]
            and current["after"] == before["after"]
            and not current["events"]
            and coords == contact(current["after"]),
            "card_changed",
        )
        scene(chrome, xid)
        pointer()
        require(recorder.poll() is None, "recorder_exited")
        report["dispatch_start"] = time.monotonic_ns()
        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "jevdual.cli",
                "drag-points",
                *map(str, coords),
                "--mode",
                "exclusive_desktop",
                "--app",
                APP,
                "--timing",
                "DELIBERATE",
                "--record",
                str(EXCHANGE / "pointer-gestures.jsonl"),
            ],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=35,
            check=False,
        )
        report["dispatch_end"] = time.monotonic_ns()
        report["drag_exit"] = proc.returncode
        require(proc.returncode == 0, "drag_refused")
        action = json.loads(proc.stdout)
        require(action["pressed"] is True and action["releases_posted"] == 1, "missing_release")
        save("drag.json", action)
        require(all(abs(a - b) <= 1 for a, b in zip(coords[-2:], pointer(), strict=True)), "pointer_end")
        time.sleep(0.8)
        after = fixture(url, action=True)
        save("after.json", after)
        check_end(before, after)
        events = [x[1] for x in after["page_pointer"]["samples"] if x[1] != "pointermove"]
        require(events == ["pointerdown", "pointerup"], "card_contacts")
    state = coordination.Coordinator().status()
    require(not state["requests"] and not state["reservations"], "remaining_custody")
    report.update(released=True, application=True)


def capture(report, chrome, xid, url, layout, scenario):
    report["stage"] = "start"
    code = cli(
        report,
        "start",
        "Check one disposable local fixture",
        "--browser",
        "--mode",
        "exclusive_desktop",
        "--pointer-motion",
        "filmed",
        "--performance-profile",
        "efficient",
        "--capture-fps",
        "24",
        "--timeline",
    )
    require(code == 0, "start_failed")
    state = json.loads(read_regular(SESSION / "session.json"))
    holder = state["browser_holder"]
    token = state["coordination_token"]
    coordinator = coordination.Coordinator()
    try:
        report["stage"] = "binding"
        require(
            state["pid"] == chrome.pid
            and state["window_id"] == xid
            and state["browser_target"]["pid"] == chrome.pid
            and state["last_url"] == url
            and active_holder(holder)
            and state["take"]["clock"] == "CLOCK_MONOTONIC",
            "wrong_binding",
        )
        claim = coordinator.reservation_record(token)
        require(claim and claim["state"] == "active" and "desktop" in claim["resources"], "missing_claim")
        before = fixture(url)
        check_start(before, layout, scenario)
        save("before.json", before)
        pointer()
        report["stage"] = "record"
        with record(report, chrome, xid) as recorder:
            perform(report, chrome, xid, url, holder, recorder, ROUTES[scenario])
            report["stage"] = "readback"
            time.sleep(0.8)
            after = fixture(url, action=True)
            if scenario == "recover_recording":
                save("playback-start.json", after)
                after = await_playback(url, before, after)
            save("after.json", after)
            check_end(before, after)
            require(active_holder(holder), "holder_changed")
            pointer()
        report["application"] = True
    finally:
        try:
            report["done"] = cli(report, "done") == 0 and not active_holder(holder)
        finally:
            report["yielded"] = cli(report, "control", "yield", token) == 0
            claim = coordinator.reservation_record(token)
            report["released"] = not claim or claim["state"] == "revoked"
            for name in FILES:
                if (SESSION / name).is_file():
                    data = read_regular(SESSION / name, limit=4 * 1024**2)
                    with (EXCHANGE / name).open("xb") as output:
                        output.write(data)
    require(report["released"] and report["yielded"] and report["done"], "release_failed")
    report["stage"] = "ledger"
    times = journal("take-events.jsonl")
    gestures = journal("pointer-gestures.jsonl")
    count = len(ROUTES[scenario])
    require(
        times[0]["what"] == "take_start"
        and times[-1]["what"] == "take_end"
        and sum(t["what"] == "action_start" for t in times) == count
        and sum(t["what"] == "action_end" for t in times) == count
        and len(gestures) == count,
        "action_count",
    )


def operate(report, layout, scenario):
    mode = f"desk-{layout}-{scenario.replace('_', '-')}"
    require(
        layout in LAYOUTS
        and scenario in ROUTES
        and Path.cwd() == Path.home() == Path("/home/qualifier")
        and os.getuid() == 1000
        and (ROOT / "mode").read_text().strip() == mode
        and os.environ["XDG_SESSION_TYPE"] == "x11"
        and not os.environ.get("WAYLAND_DISPLAY")
        and {entry.name for entry in Path("/sys/class/net").iterdir()} == {"lo"}
        and any(
            row.split()[:3] == ["fw_exchange", str(EXCHANGE), "virtiofs"]
            for row in Path("/proc/mounts").read_text().splitlines()
        )
        and not list(EXCHANGE.iterdir())
        and not SESSION.exists(),
        "wrong_guest",
    )
    report["stage"] = "accessibility"
    with owned_process("openbox"):
        until(
            lambda: (
                "_NET_SUPPORTING_WM_CHECK(WINDOW)" in command("xprop", "-root", "_NET_SUPPORTING_WM_CHECK")
                and "Openbox" in command("wmctrl", "-m")
            )
        )
        start_accessibility({})
        require(not command("wmctrl", "-lp").strip(), "prior_client")
        with serving(scenario, app=layout) as server, entry_page(server) as entry:
            url = server.info()["url"]
            report["stage"] = "launch"
            browser_driver.PROFILE_DIR.mkdir(mode=0o700)
            args = browser_driver._chrome_args(entry, page_accessibility=True, ozone_x11=True)
            args[1:1] = [
                "--kiosk",
                "--disable-dev-shm-usage",
                "--disable-sync",
                "--disable-extensions",
                "--disable-background-networking",
                "--disable-component-update",
                "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
                "--force-device-scale-factor=1",
            ]
            with owned_process(*args) as chrome:
                sample = fixture(url)
                xid = active_window(chrome.pid)
                scene(chrome, xid)
                check_start(sample, layout, scenario)
                if scenario == "drag_card":
                    card(report, chrome, xid, url, sample)
                else:
                    capture(report, chrome, xid, url, layout, scenario)
            until(lambda: not command("wmctrl", "-lp").strip())
    files = members(scenario)
    require({path.name for path in EXCHANGE.iterdir()} == files, "exchange_contents")
    report["files"] = {
        name: member_digest(read_regular(EXCHANGE / name, limit=member_limit(name))) for name in sorted(files)
    }
    report.update(stage="released", passed=True)


def main():
    os.umask(0o077)
    report = {"passed": False, "stage": "init", "calls": []}
    try:
        operate(report, *sys.argv[1:])
    except Exception as exc:  # noqa: BLE001 - allow only bounded diagnostics in the console projection
        reason = str(exc) if isinstance(exc, Blocked) else type(exc).__name__
        report["reason"] = reason if re.fullmatch("[a-zA-Z0-9_]{1,72}", reason) else "unavailable"
    report.update(layout=sys.argv[1], scenario=sys.argv[2])
    with (Path.home() / "battery-status.json").open("x") as stream:
        json.dump(report, stream, allow_nan=False, sort_keys=True)


if __name__ == "__main__":
    main()
