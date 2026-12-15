"""Verify a sealed local battery attempt on its host. Public output excludes page data and paths."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import stat
import subprocess
import tempfile
import uuid
from pathlib import Path

from jevdual.artifacts import read_regular
from jevdual.performance_receipt import exact_bursts

from evals.film_battery import server
from evals.film_battery.catalog import APPS, describe
from evals.film_battery.oracle import check_effect
from scripts.linux.arm_vm import battery
from scripts.linux.arm_vm.receipts import PREFIX, _pairs
from scripts.linux.arm_vm.worker_host import private
from scripts.linux.portable_desktop import Blocked, require

SEAL = "battery-manifest.json"
ERRORS = (
    b"kernel bug",
    b"kernel panic",
    b"oops:",
    b"warning:",
    b"timed out",
    b"kill process",
    b"i/o error",
    b"unable to handle kernel",
    b"call trace:",
    b"systemd-coredump",
)
METADATA = {"t", "step", "take", "kind"}


def load(data):
    def reject(_):
        raise Blocked("nonfinite")

    return json.loads(data, object_pairs_hook=_pairs, parse_constant=reject)


def journal(data):
    require(data.endswith(b"\n"), "truncated_record")
    return [load(row) for row in data.splitlines()]


def secure(path, limit):
    info = path.lstat()
    require(
        stat.S_ISREG(info.st_mode)
        and info.st_uid == os.getuid()
        and not info.st_mode & 0o077
        and info.st_nlink == 1
        and info.st_size > 0,
        "unsafe_file",
    )
    return read_regular(path, limit=limit)


def integer(n):
    return type(n) is int and n > 0


def ordered(*times):
    return all(integer(n) for n in times) and tuple(sorted(times)) == times


def number(n):
    return type(n) in (int, float) and math.isfinite(n)


def digest(s):
    return isinstance(s, str) and re.fullmatch(r"[a-f0-9]{64}", s) is not None


def console(launcher, log, revision, layout, scenario):
    require(
        launcher.splitlines() == [b"guest_started", b"guest_stopped"]
        and log.count(PREFIX) == 1
        and not any(msg in log.lower() for msg in ERRORS),
        "guest_shutdown",
    )
    return terminal_record(log, revision, layout, scenario)


def terminal_record(log, revision, layout, scenario):
    """Validate the completed app record alone. Only console() can also vouch for shutdown."""
    require(log.count(PREFIX) == 1, "terminal_record")
    header = load(log.split(PREFIX, 1)[1].splitlines()[0])
    boot_ids = set(re.findall(rb";bootid=([0-9a-f]{32});", log))
    require(len(boot_ids) == 1, "boot_identity")
    boot = str(uuid.UUID(hex=boot_ids.pop().decode("ascii")))
    require(
        header["schema"] == "footwork.vm-worker/1"
        and header["isolated"] is True
        and header["uid"] == 1000
        and header["returncode"] == 0
        and header["status"] == "released"
        and header["commit"] == revision
        and header["boot_digest"] == hashlib.sha256((boot + "\n").encode()).hexdigest(),
        "guest_identity",
    )
    worker = header["worker"]
    require(
        worker["stage"] == "released"
        and worker["layout"] == layout
        and worker["scenario"] == scenario
        and worker["recorder_exit"] in (0, 255)
        and ordered(worker["record_start"], worker["record_stop"])
        and all(worker[key] is True for key in ("application", "passed", "released")),
        "guest_refused",
    )
    return header["boot_digest"], worker


def movie(data, elapsed_ns):
    # Decode the same immutable bytes used for the digest. The output counts
    # frames and distinct images; it cannot establish a host-to-video clock.
    with tempfile.TemporaryDirectory() as d:
        name = Path(d) / "window.mp4"
        name.write_bytes(data)

        def run(args):
            return subprocess.run(
                args, stdin=subprocess.DEVNULL, capture_output=True, timeout=60, check=True
            ).stdout

        flags = ["-v", "error", "-protocol_whitelist", "file", "-f", "mov"]
        streams = load(
            run(
                [
                    "ffprobe",
                    *flags,
                    "-show_entries",
                    "stream=codec_type,codec_name,width,height,avg_frame_rate,nb_frames",
                    "-of",
                    "json",
                    str(name),
                ]
            )
        )["streams"]
        require(len(streams) == 1, "track_count")
        stream = streams[0]
        frames = int(stream["nb_frames"])
        require(
            stream["codec_type"] == "video"
            and stream["codec_name"] == "h264"
            and (stream["width"], stream["height"]) == (1440, 960)
            and stream["avg_frame_rate"] == "24/1"
            and 24 <= frames <= 24 * 210
            and abs(frames / 24 - elapsed_ns / 1e9) < 2,
            "video_format",
        )
        output = run(
            [
                "ffmpeg",
                "-nostdin",
                "-xerror",
                *flags,
                "-i",
                str(name),
                "-map",
                "0:v:0",
                "-vf",
                "scale=180:120",
                "-fps_mode",
                "passthrough",
                "-frames:v",
                str(frames + 1),
                "-f",
                "framehash",
                "-",
            ]
        )
        images = [s.rsplit(b",", 1)[-1].strip() for s in output.splitlines() if not s.startswith(b"#")]
        require(len(images) == frames and len(set(images)) > 1, "video_decode")
        return frames


def application(before, after, layout, scenario):
    battery.check_start(before, layout, scenario)
    battery.check_end(before, after)
    setup = before["setup"]
    spec = describe(scenario)
    revision = hashlib.sha256(
        server._json(server.ORDERS)
        + b"".join((Path(server.__file__).parent / name).read_bytes() for name, _ in server.ASSETS.values())
    ).hexdigest()
    require(
        digest(before["attempt"])
        and setup == after["setup"]
        and setup["schema"] == "film-battery/1"
        and setup["journey"] is False
        and setup["ui_sha256"] == revision
        and setup["before"] == before["before"] == after["before"]
        and hashlib.sha256(server.setup_bytes(setup)).hexdigest() == after["setup_sha256"]
        and ordered(before["last_received_ns"], after["last_received_ns"]),
        "setup",
    )
    for row in (before, after):
        require(
            row["native"] == row["capture"] == "unassessed"
            and row["scope"] == spec["scope"]
            and all(
                row["checks"].get(k) is True
                for k in ("fresh", "valid_stream", "settled", "viewport_requested")
            ),
            "stream",
        )
    original = check_effect(
        scenario=scenario,
        journey=False,
        app=layout,
        before=before["before"],
        after=after["after"],
        events=after["events"],
        artifacts=after["artifacts"],
    )
    require(
        original
        and all(value is True and after["checks"].get(name) is True for name, value in original.items()),
        "recomputed_oracle",
    )
    seq = ns = 0
    for event in after["events"]:
        require(
            integer(event["seq"])
            and event["seq"] > seq
            and integer(event["received_ns"])
            and ns <= event["received_ns"] <= after["last_received_ns"],
            "app_order",
        )
        seq, ns = event["seq"], event["received_ns"]
    samples = after["page_pointer"]["samples"]
    previous = 0
    require(1 <= len(samples) <= server.MAX_POINTS, "page_sample_count")
    for ms, kind, x, y, dx, dy in samples:
        require(
            all(number(n) for n in (ms, x, y, dx, dy))
            and ms >= previous
            and 0 <= x < 1440
            and 0 <= y < 960
            and kind in ("pointermove", "pointerdown", "pointerup", "wheel"),
            "page_sample",
        )
        previous = ms
    return samples


def trace(gesture, low, high, *, drag=False):
    posts = gesture["posted_samples"]
    require(
        gesture["schema"] == "pointer_gesture/1"
        and gesture["clock"] == "CLOCK_MONOTONIC"
        and gesture["kind"] == ("drag" if drag else "approach")
        and gesture["outcome"] == ("dropped" if drag else "arrived")
        and gesture["completeness"] == "complete"
        and ordered(low, gesture["recording_started_ns"], gesture["final_measured_ns"], high)
        and math.dist(gesture["requested_target"], gesture["final_location"]) <= 1,
        "trace",
    )
    if not posts:
        require(
            not drag and gesture["start"] == gesture["final_location"] and not gesture.get("posted"),
            "missing_posts",
        )
        return
    require(len(posts) <= 8192 and gesture["posted"] == len(posts) - (2 if drag else 0), "post_count")
    kinds = [p["event"] for p in posts]
    expected = ["down", *(["drag"] * (len(posts) - 2)), "up"] if drag else ["move"] * len(posts)
    require(
        expected == kinds and math.dist([posts[-1]["x"], posts[-1]["y"]], gesture["final_location"]) <= 1,
        "post_order",
    )
    prior = gesture["recording_started_ns"]
    for sample in posts:
        require(
            ordered(prior, sample["t_ns"], sample["post_returned_ns"], gesture["final_measured_ns"])
            and number(sample["x"])
            and number(sample["y"])
            and 0 <= sample["x"] < 1440
            and 0 <= sample["y"] < 960,
            "post_time",
        )
        prior = sample["post_returned_ns"]


def moved(samples, gesture):
    moves = [s[2:4] for s in samples if s[1] == "pointermove"]
    end = gesture["final_location"]
    require(moves and moves[-1] == end, "page_endpoint")
    # Short final approaches may have just one distinct point on the integer X11 grid.
    if math.dist(gesture["start"], end) >= 20:
        require(any(p != end for p in moves), "movement_not_observed")


def verify_drag(data, work, g, app, samples):
    action = load(data["drag.json"])
    coords = battery.contact(app["before"])
    require(
        not work["calls"]
        and work["drag_exit"] == 0
        and ordered(
            work["record_start"],
            work["dispatch_start"],
            action["pressed_ns"],
            action["released_ns"],
            work["dispatch_end"],
            work["record_stop"],
        ),
        "drag_span",
    )
    trace(g, work["dispatch_start"], work["dispatch_end"], drag=True)
    posts = g["posted_samples"]
    require(
        action["outcome"] == "dropped"
        and action["button_up"] is True
        and action["pressed"] is True
        and action["releases_posted"] == 1
        and action["escape_sent"] is False
        and not action["claim_kept"]
        and g["claim_kept"] is False
        and g["extra_release"] is False
        and not g.get("causes")
        and action["gesture_id"] == g["gesture_id"]
        and action["drags"] == len(posts) - 2 > 0
        and action["start"] == g["start"] == coords[:2]
        and action["end"] == g["final_location"] == coords[2:]
        and action["pressed_ns"] == posts[0]["t_ns"]
        and action["released_ns"] == posts[-1]["t_ns"],
        "drag_outcome",
    )
    require(
        [s[1:4] for s in samples if s[1] != "pointermove"]
        == [["pointerdown", *coords[:2]], ["pointerup", *coords[2:]]],
        "page_contacts",
    )
    require(
        len(app["events"]) == 2
        and all(ordered(action["pressed_ns"], e["received_ns"], work["dispatch_end"]) for e in app["events"]),
        "drag_events",
    )
    moved(samples, g)
    return ["app_drop"]


def step_events(op, step, action, received, points):
    expected_label = step[1]
    if op == "type":
        require(
            action["intended"] == step[2]
            and exact_bursts(action)
            and received
            and all(z["kind"] == "input" and z["value"]["field"] == expected_label for z in received)
            and received[-1]["value"]["text"] == step[2],
            "typing_proof",
        )
    elif op == "scroll":
        wheel = action["wheel_timeline"]
        dxs = [z[5] for z in points if z[1] == "wheel"]
        require(
            0 < len(dxs) == len(wheel["events"])
            and wheel["outcome"] == "complete"
            and wheel["direction"] == "down"
            and wheel["requested_px"] == wheel["moved_px"] == sum(dxs) == 400
            and dxs == [e["delta_px"] for e in wheel["events"]]
            and received
            and all(z["kind"] == "panel" for z in received),
            "wheel_proof",
        )
    else:
        require(
            len(received) == (0 if "--until" in step else 2 if expected_label in ("Dismiss", "Stop") else 1),
            "application_events",
        )
    require(all(z[1] == "pointermove" or op == "scroll" and z[1] == "wheel" for z in points), "other_contact")


def verify_step(read, step, action, receipt, gesture, span, prior, seen):
    op, label = step[:2]
    earlier, later = read["before"], read["after"]
    sid = read["snapshot_sha256"]
    require(digest(sid) and sid not in seen, "reused_observation")
    seen.add(sid)
    require(
        action["target_label"] == label
        and action["op"] == op
        and integer(action["target_id"])
        and action["target_id"] == read["target_id"]
        and action["action_id"] == read["action_id"] == receipt["action_id"]
        and not action["error"]
        and action["secret"] is False
        and action["mode"] == "browser"
        and action["dispatched"] is receipt["dispatched"] is True
        and receipt["action"] == {k: v for k, v in action.items() if k not in METADATA},
        "action_receipt",
    )
    result = battery.step_proof(earlier, later, step, receipt["effect"])
    require(result == read["basis"], "action_basis")
    for row in (earlier, later):
        require(
            row["setup"] == prior["setup"]
            and row["setup_sha256"] == prior["setup_sha256"]
            and row["attempt"] == prior["attempt"]
            and row["after"]["active"] is True
            and row["after"]["viewport"] == [1440, 960, 1]
            and all(
                row["checks"][k] is True for k in ("valid_stream", "fresh", "settled", "viewport_requested")
            )
            and not row["page_pointer"]["dropped"],
            "step_identity",
        )
    points = later["page_pointer"]["samples"]
    pre = earlier["page_pointer"]["samples"]
    require(
        earlier["events"] == prior["events"]
        and pre[: len(prior["page_pointer"]["samples"])] == prior["page_pointer"]["samples"]
        and points[: len(pre)] == pre
        and ordered(
            prior["last_received_ns"],
            earlier["last_received_ns"],
            read["dispatch_start"],
            span[0]["host_ns"],
            span[-1]["host_ns"],
            read["dispatch_end"],
        )
        and ordered(read["dispatch_start"], later["last_received_ns"]),
        "step_history",
    )
    new = later["events"][len(earlier["events"]) :]
    require(
        all(ordered(span[0]["host_ns"], e["received_ns"], later["last_received_ns"]) for e in new),
        "event_time",
    )
    step_events(op, step, action, new, points[len(pre) :])
    trace(gesture, span[0]["host_ns"], span[-1]["host_ns"])
    if gesture["posted_samples"]:
        moved(points[len(pre) :], gesture)
    else:
        require(op == "type" and span[1]["what"] == "gesture_unassessed", "stationary_approach")
    return result


def verify_commands(data, worker, gestures, before, after, route):
    calls = worker["calls"]
    require(
        worker["yielded"] is worker["done"] is True
        and all(c["exit"] == 0 for c in calls)
        and [c["step"] for c in calls]
        == ["start", *(v for op, *_ in route for v in ("preflight", op)), "done", "control"],
        "unexpected_commands",
    )
    session = journal(data["session.jsonl"])
    events = journal(data["take-events.jsonl"])
    require(
        session[0]["kind"] == "start"
        and session[-1]["kind"] == "done"
        and events[0]["what"] == "take_start"
        and events[-1]["what"] == "take_end"
        and events[0]["profile"] == "efficient",
        "open_take",
    )
    take = events[0]["take"]
    require(
        take
        and all(row["take"] == take for row in session + events + gestures)
        and all(row["schema"] == "footwork.take/1" and row["clock"] == "CLOCK_MONOTONIC" for row in events)
        and ordered(*(row["host_ns"] for row in events)),
        "take_clock",
    )
    require(
        ordered(
            events[0]["host_ns"],
            worker["record_start"],
            events[1]["host_ns"],
            events[-2]["host_ns"],
            worker["record_stop"],
            events[-1]["host_ns"],
        ),
        "capture_span",
    )
    prior = before
    action_ids = set()
    snapshots = set()
    basis = []
    previous_end = worker["record_start"]
    j = k = 1
    for i, (step, g) in enumerate(zip(route, gestures, strict=True)):
        op = step[0]
        focus = op == "click" and "--until" in step
        waited = focus or op == "scroll"
        expected = (
            ["do", "result_wait", "receipt", "reading_hold"]
            if waited
            else ["wait_ready", "do", "receipt"]
            if op == "type"
            else ["do", "receipt"]
        )
        group = session[j : j + len(expected)]
        j += len(group)
        require([r["kind"] for r in group] == expected, "session_order")
        action = group[expected.index("do")]
        receipt = group[expected.index("receipt")]
        aid = action["action_id"]
        require(
            aid
            and aid not in action_ids
            and all(row["action_id"] == aid for row in group)
            and action["step"] == receipt["step"] == i + 1,
            "action_id",
        )
        action_ids.add(aid)
        require(
            all(
                z["satisfied"] is True and z["condition"] == ("visible" if op == "scroll" else "focused")
                for z in group
                if z["kind"] not in ("do", "receipt")
            ),
            "wait_missing",
        )
        plan, call = calls[2 * i + 1 : 2 * i + 3]
        require(
            plan["ready"] is True
            and call["action_count"] == call["receipt_count"] == 1
            and call["receipt"] == receipt["effect"]
            and call["driver_effect"] == action["driver_effect"]
            and call["dispatched"] is True,
            "command_result",
        )
        leg = "pointer_arrived" if g["posted_samples"] else "gesture_unassessed"
        middle = {
            "scroll": ["scrolling", "scrolled"],
            "click": ["click_returned"],
            "type": ["typing", "typed"],
        }[op]
        what = ["action_start", leg, *middle, *(["observed", "held"] if waited else []), "action_end"]
        span = events[k : k + len(what)]
        k += len(what)
        actual = [row["what"] for row in span]
        if op == "click" and actual[2:3] == ["pressed"]:
            what[2] = "pressed"
        require(
            actual == what
            and span[0]["command"] == "do"
            and span[-1]["dispatched"] is True
            and span[1]["gesture_id"] == g["gesture_id"]
            and g["action_id"] == aid
            and all(row["action_id"] == aid and row["target"] == g["label"] for row in span),
            "event_join",
        )
        read = load(data[f"step-{i}.json"])
        require(
            ordered(previous_end, read["dispatch_start"], read["dispatch_end"], worker["record_stop"]),
            "dispatch_overlap",
        )
        previous_end = read["dispatch_end"]
        basis.append(verify_step(read, step, action, receipt, g, span, prior, snapshots))
        prior = read["after"]
    require(
        j == len(session) - 1
        and k == len(events) - 1
        and prior["events"] == after["events"]
        and prior["page_pointer"] == after["page_pointer"]
        and ordered(prior["last_received_ns"], after["last_received_ns"], worker["record_stop"]),
        "terminal_observation",
    )
    if "playback-start.json" in data:
        first = load(data["playback-start.json"])
        require(
            first["events"] == after["events"]
            and first["artifacts"] == after["artifacts"]
            and first["attempt"] == after["attempt"]
            and first["after"]["active"] is True
            and ordered(prior["last_received_ns"], first["last_received_ns"], after["last_received_ns"]),
            "clip_changed",
        )
    return basis


def verify_data(data, worker, layout, scenario):
    require(
        set(data) == battery.members(scenario)
        and worker["files"] == {k: battery.member_digest(v) for k, v in data.items()},
        "exchange_digest",
    )
    before = load(data["before.json"])
    after = load(data["after.json"])
    samples = application(before, after, layout, scenario)
    route = battery.ROUTES[scenario]
    gestures = journal(data["pointer-gestures.jsonl"])
    require(
        len(gestures) == len({g["gesture_id"] for g in gestures}) == len(route)
        and all(g["gesture_id"] for g in gestures),
        "gesture_count",
    )
    if scenario == "drag_card":
        basis = verify_drag(data, worker, gestures[0], after, samples)
    else:
        basis = verify_commands(data, worker, gestures, before, after, route)
    frames = movie(data["take.mp4"], worker["record_stop"] - worker["record_start"])
    return {
        "scenario": scenario,
        "app": layout,
        "verified": True,
        "actions": len(route),
        "basis": basis,
        "suspected_noop": basis.count("app_note") + basis.count("app_pan"),
        "moving_gestures": sum(bool(row["posted_samples"]) for row in gestures),
        "stationary": sum(not row["posted_samples"] for row in gestures),
        "page_moves": sum(point[1] == "pointermove" for point in samples),
        "frames": frames,
        "media_sha256": worker["files"]["take.mp4"]["sha256"],
        "setup_sha256": after["setup_sha256"],
        "native": "unassessed",
        "cinema": "unassessed",
    }


def project(directory, revision, *, seal=False):
    private(directory)
    name = re.fullmatch(r"([a-f0-9]{8})-desk-(harbor|folio)-([a-z-]+)", directory.name)
    require(name and re.fullmatch("[a-f0-9]{40}", revision) and revision.startswith(name[1]), "boot_name")
    layout, scenario = name[2], name[3].replace("-", "_")
    require(layout in APPS and scenario in battery.ROUTES, "unknown_scenario")
    share = directory / "exchange"
    private(share)
    launcher = secure(directory / "boot.log", 512)
    log = secure(directory / "serial.log", 1024**2)
    identity, worker = console(launcher, log, revision, layout, scenario)
    members = battery.members(scenario)
    require({p.name for p in share.iterdir()} == members, "member_set")
    data = {k: secure(share / k, battery.member_limit(k)) for k in members}
    result = verify_data(data, worker, layout, scenario)
    manifest = {
        "schema": "footwork.battery-host/1",
        "commit": revision,
        "boot_digest": identity,
        "boot": battery.member_digest(launcher),
        "console": battery.member_digest(log),
        "files": worker["files"],
        "projection": result,
    }
    target = directory / SEAL
    raw = server._json(manifest) + b"\n"
    if seal:
        with os.fdopen(
            os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), "wb"
        ) as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
    require(secure(target, 65536) == raw, "manifest_mismatch")
    return identity, dict(result, manifest_sha256=hashlib.sha256(raw).hexdigest())


def collect(paths, revision, seal=False):
    require(paths and (not seal or len(paths) == 1), "single_seal")
    boots = set()
    cases = set()
    rows = []
    for path in paths:
        identity, row = project(path, revision, seal=seal)
        key = (row["app"], row["scenario"])
        require(identity not in boots and key not in cases, "reused_attempt")
        boots.add(identity)
        cases.add(key)
        rows.append(row)
    return {
        "schema": "footwork.battery-report/1",
        "commit": revision,
        "verified": len(rows),
        "complete": len(cases) == len(battery.ROUTES) * len(APPS),
        "distinct_boots": len(boots),
        "cases": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seal", action="store_true", help="Write the initial private host manifest once.")
    parser.add_argument("--revision", required=True)
    parser.add_argument("attempt", nargs="+", type=Path)
    args = parser.parse_args()
    try:
        result = collect(args.attempt, args.revision, args.seal)
    except Exception as exc:  # noqa: BLE001 - never emit a guest diagnostic or private path
        reason = str(exc) if isinstance(exc, Blocked) else "invalid_evidence"
        if not re.fullmatch("[a-z_]{1,48}", reason):
            reason = "invalid_evidence"
        print(json.dumps({"verified": False, "reason": reason}))
        return 1
    print(json.dumps(result, sort_keys=True, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
