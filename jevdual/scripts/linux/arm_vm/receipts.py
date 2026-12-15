"""Project private guest console evidence to a small, allowlisted development report."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import stat
from pathlib import Path

from scripts.linux.portable_desktop import APPEND, INITIAL, digest

PREFIX = b"FOOTWORK_ARM "
REASONS = {
    "DBusErrorResponse",
    "atspi_tree_incomplete",
    "recovery_or_modal_dialog_present",
    "unconfirmed",
    "focus_unconfirmed",
    "focus_timeout",
    "focus_refused",
    "focus_changed",
    "focus_unavailable",
}
STAGES = {"accessibility", "bind", "inspected", "setup_focus", "after", "complete"}


def require(condition, code):
    if not condition:
        raise ValueError(code)


def _file(path, limit):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and 0 < info.st_size <= limit, "invalid_log")
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    require(len(data) == info.st_size, "changed_log")
    return data


def _pairs(pairs):
    result = {}
    for name, value in pairs:
        require(name not in result, "duplicate_field")
        result[name] = value
    return result


def _count(value):
    require(type(value) is int and 0 <= value <= 4096, "invalid_count")
    return value


def _no_send(result, code):
    return (
        result.get("code") == code
        and result.get("outcome") == "refused"
        and result.get("dispatched") is False
        and result.get("delivery") == "not_sent"
        and result.get("readback_matches") is False
    )


def _read_matches(observation, expected):
    return (
        observation.get("sha256") == digest(expected)
        and observation.get("characters") == len(expected)
        and _count(observation.get("visited")) > 0
    )


def project(directory: Path, boots: set[str]):
    match = re.fullmatch(r"([0-9a-f]{8})-(probe|inspect|writer|fractional)", directory.name)
    require(match and stat.S_ISDIR(directory.lstat().st_mode), "invalid_directory")
    short, mode = match.groups()
    log = _file(directory / "serial.log", 2**20)
    launcher = _file(directory / "boot.log", 4096)
    require(log.count(PREFIX) == 1, "ambiguous_report")
    raw = log.split(PREFIX, 1)[1].splitlines()[0]
    data = json.loads(raw, object_pairs_hook=_pairs)
    require(
        data["schema"] == "footwork.arm-display/1" and re.fullmatch(short + r"[a-f0-9]{32}", data["commit"]),
        "invalid_revision",
    )
    boot = data["boot_digest"]
    require(re.fullmatch("[a-f0-9]{64}", boot) and boot not in boots, "boot_reuse")
    boots.add(boot)
    alerts = ("kernel bug", "kernel panic", "oops", "warning:", "timed out", "kill process", "i/o error")
    clean = (
        launcher.splitlines() == [b"guest_started", b"guest_stopped"]
        and not any(word.encode() in log.lower() for word in alerts)
        and type(data.get("exit_code")) is int
        and data["exit_code"] == 0
        and not data.get("forced")
    )
    scale = 1.25 if mode == "fractional" else 1
    require(
        data["uid"] == 1000
        and data["isolated"] is True
        and data["seat"] is True
        and _count(data["cards"]) == 1
        and _count(data["render_nodes"]) == 1
        and data["monitor"]["focused"] is True
        and type(data["monitor"]["scale"]) in (int, float)
        and data["monitor"] == {"width": 1600, "height": 1000, "scale": scale, "focused": True},
        "guest_prerequisites",
    )
    w = data.get("writer", {})
    checks = {
        "clean_shutdown": clean,
        "native_owner": all(w.get(k) is True for k in ("exact_title", "owned", "native"))
        and w.get("clients") == 1,
        "initial_digest": _read_matches(w.get("initial", {}), INITIAL),
        "scene": w.get("scene")
        == {"native_address": True, "process_start": True, "content_is_window": True, "display_count": 1},
        "bound": w.get("bound") is True,
        "stale_refused": _no_send(w.get("stale", {}), "precondition_changed") and w.get("unchanged") is True,
        "confirmed_append": w.get("append", {}).get("dispatched") is True
        and w.get("append", {}).get("readback_matches") is True
        and w.get("append")
        == {
            "code": None,
            "delivery": "sent",
            "dispatched": True,
            "outcome": "confirmed",
            "readback_matches": True,
        },
        "final_digest": _read_matches(w.get("final", {}), INITIAL + APPEND),
        "released": w.get("released") is True and w.get("forced_writer") is False,
    }
    if mode == "fractional":
        checks["logical_bounds"] = w.get("logical_1280x800") is True
        checks["inactive_refused"] = (
            w.get("scene_blocked") is True
            and w.get("restored") is True
            and _no_send(w.get("inactive", {}), "window_not_on_active_workspace")
        )
        checks["cli_released"] = (
            type(w.get("cli_status")) is int and w["cli_status"] == 0 and w.get("custody_released") is True
        )
    complete = (
        mode in ("writer", "fractional")
        and data.get("status") == "native_writer_confirmed"
        and w.get("stage") == "complete"
        and w.get("editable") is True
        and "reason" not in w
        and type(w.get("focus_requested")) is bool
        and not data.get("reason")
        and w.get("registry_active") is True
        and w.get("IsEnabled") is True
        and all(checks.values())
    )
    receipt = {
        "commit": data["commit"],
        "mode": mode,
        "scale": scale,
        "report_sha256": hashlib.sha256(raw).hexdigest(),
        "stage": w.get("stage") if w.get("stage") in STAGES else "other",
        "reason": None if "reason" not in w else w["reason"] if w["reason"] in REASONS else "other",
        "checks_passed": [k for k, value in checks.items() if value],
        "setup_focus_requested": w.get("focus_requested") if type(w.get("focus_requested")) is bool else None,
        "qualified": complete,
    }
    if mode == "inspect":
        panels = w.get("modal", [])
        receipt["tree"] = {
            "visited": _count(w["visited"]),
            "documents": _count(w["roles"]["document text"]),
            "paragraphs": _count(w["roles"]["paragraph"]),
            "modal_roots": _count(len(panels)),
            "matching_edges": sum(e.get("matches") is True for e in w["edges"]),
            "closed_fillers": sum(
                node.get("depths") == {"1": {"filler": 1}}
                and node.get("children") == 1
                and node.get("frame") == [-(2**31), -(2**31), 1, 1]
                and node.get("broken") == node.get("active") == node.get("foreign") == 0
                for node in panels
            ),
        }
    return receipt


def collect(directories):
    boots = set()
    rows = [project(directory, boots) for directory in directories]
    require(rows, "no_attempts")
    return {
        "schema": "footwork.arm-guest-results/1",
        "attempts": rows,
        "distinct_boots": len(boots),
        "input_sha256": digest(INITIAL),
        "expected_sha256": digest(INITIAL + APPEND),
        "verified": [row["commit"] for row in rows if row["qualified"]],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directories", nargs="+", type=Path)
    print(json.dumps(collect(parser.parse_args().directories), indent=2, sort_keys=True))
