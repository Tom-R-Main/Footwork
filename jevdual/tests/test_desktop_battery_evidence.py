"""Host-only fault controls for desktop battery receipts."""

import hashlib
import json
import os

import pytest
from jevdual.artifacts import ArtifactError

from scripts.linux.arm_vm import battery_evidence as evidence
from scripts.linux.portable_desktop import Blocked


def terminal():
    hidden = "12345678-1234-4234-9234-123456789abc"
    msg = {
        "schema": "footwork.vm-worker/1",
        "uid": 1000,
        "commit": "b" * 40,
        "isolated": True,
        "returncode": 0,
        "status": "released",
        "boot_digest": hashlib.sha256((hidden + "\n").encode()).hexdigest(),
        "worker": {
            "stage": "released",
            "layout": "harbor",
            "scenario": "drag_card",
            "recorder_exit": 255,
            "record_start": 35,
            "record_stop": 860,
            "passed": True,
            "released": True,
            "application": True,
        },
    }
    log = (
        b";bootid="
        + hidden.replace("-", "").encode()
        + b";\n"
        + evidence.PREFIX
        + json.dumps(msg).encode()
        + b"\n"
    )
    return b"guest_started\nguest_stopped\n", log


@pytest.mark.parametrize(
    "fault",
    [
        "missing_stop",
        "guest_error",
        "kernel",
        "oops",
        "repeated",
        "uid",
        "release",
        "boot",
        "app",
        "revision",
        "duplicate",
    ],
)
def test_even_a_released_app_requires_one_unambiguous_terminal_record(fault):
    launcher, log = terminal()

    def check():
        return evidence.console(launcher, log, "b" * 40, "harbor", "drag_card")

    assert check()[1]["passed"]
    if fault == "missing_stop":
        launcher = b"guest_started\n"
    if fault == "guest_error":
        launcher += b"guest_failed\n"
    if fault == "kernel":
        log += b"kernel BUG at mm/filemap.c:155!"
    if fault == "oops":
        log += b"Internal error: Oops: page fault"
    if fault == "repeated":
        log *= 2
    if fault == "uid":
        log = log.replace(b"1000", b"0", 1)
    if fault == "release":
        log = log.replace(b'"released": true', b'"released": false')
    if fault == "boot":
        log = log.replace(b"bootid=1", b"bootid=2")
    if fault == "app":
        log = log.replace(b"harbor", b"folio")
    if fault == "revision":
        log = log.replace(b"b" * 40, b"a" * 40)
    if fault == "duplicate":
        log = log.replace(b'"uid": 1000', b'"uid": 0,"uid": 1000')
    with pytest.raises((Blocked, ValueError)):
        check()


@pytest.mark.parametrize("fault", ["symlink", "directory", "hardlink", "permissions", "large", "empty"])
def test_host_private_regular_members_only(tmp_path, fault):
    original = tmp_path / "private"
    original.write_bytes(b"OK")
    original.chmod(0o600)
    path = tmp_path / "member"
    assert evidence.secure(original, 2) == b"OK"
    if fault == "symlink":
        path.symlink_to(original)
    if fault == "directory":
        path.mkdir()
    if fault == "hardlink":
        os.link(original, path)
    if fault == "permissions":
        path.write_bytes(b"x")
        path.chmod(0o644)
    if fault == "large":
        path.write_bytes(b"xxx")
        path.chmod(0o600)
    if fault == "empty":
        path.touch(mode=0o600)
    with pytest.raises((Blocked, ArtifactError)):
        evidence.secure(path, 2)


def test_reuse_of_any_boot_or_case_is_not_a_second_trial(monkeypatch, tmp_path):
    def project(path, revision, *, seal):
        return path.parent.name, {"app": "harbor", "scenario": path.name}

    monkeypatch.setattr(evidence, "project", project)
    first = tmp_path / "boot" / "note"
    second = tmp_path / "next" / "pan"
    assert evidence.collect([first, second], "revision")["verified"] == 2
    for other in (first, first.with_name("pan"), second.with_name("note")):
        with pytest.raises(Blocked, match="reused_attempt"):
            evidence.collect([first, other], "revision")


def test_monotone_events_are_not_authority_for_stale_or_malformed_records():
    assert evidence.ordered(1, 1, 2)
    assert not evidence.ordered(1, False, 2)
    assert not evidence.ordered(3, 2)
    with pytest.raises(Blocked):
        evidence.journal(b"{}")
    with pytest.raises(Blocked):
        evidence.journal(b'{"start_ns":NaN}\n')
    with pytest.raises(ValueError):
        evidence.journal(b'{"start_ns":1,"start_ns":2}\n')


def test_guest_digests_bind_only_known_paths():
    expected = evidence.battery.members("visible_filter")
    assert {"step-0.json", "take.mp4", "session.jsonl"} <= expected
    worker = {"files": {k: evidence.battery.member_digest(b"original") for k in expected}}
    for substitution in ("other", "take.mp4", "session.jsonl", "step-0.json"):
        members = {k: b"original" for k in expected}
        members[substitution] = b"changed"
        with pytest.raises(Blocked, match="exchange_digest"):
            evidence.verify_data(members, worker, "harbor", "visible_filter")


@pytest.mark.parametrize(
    "mutation", ["dropped", "wrong_target", "missing_release", "wrong_contact", "claim_held"]
)
def test_drag_needs_a_single_trace_and_independent_contact_proof(mutation, monkeypatch):
    worker = {
        "calls": [],
        "record_start": 10,
        "dispatch_start": 15,
        "dispatch_end": 95,
        "record_stop": 100,
        "drag_exit": 0,
    }
    spans = [(20, "down", 40), (37, "drag", 60), (79, "up", 80)]
    g = {
        "posted_samples": [
            {"t_ns": ts, "post_returned_ns": ts + 1, "event": ev, "x": x, "y": 20} for ts, ev, x in spans
        ],
        "start": [40, 20],
        "final_location": [80, 20],
        "requested_target": [80, 20],
        "claim_kept": False,
        "extra_release": False,
        "schema": "pointer_gesture/1",
        "clock": "CLOCK_MONOTONIC",
        "kind": "drag",
        "outcome": "dropped",
        "gesture_id": "id",
        "completeness": "complete",
        "recording_started_ns": 18,
        "final_measured_ns": 91,
        "posted": 1,
    }
    action = {
        "pressed_ns": 20,
        "released_ns": 79,
        "outcome": "dropped",
        "button_up": True,
        "pressed": True,
        "releases_posted": 1,
        "escape_sent": False,
        "claim_kept": None,
        "drags": 1,
        "gesture_id": "id",
        "start": [40, 20],
        "end": [80, 20],
    }
    app = {"before": {}, "events": [{"received_ns": 24}, {"received_ns": 82}]}
    monkeypatch.setattr(evidence.battery, "contact", lambda _: [40, 20, 80, 20])
    points = [
        [0, "pointerdown", 40, 20],
        [1, "pointermove", 60, 20],
        [2, "pointermove", 80, 20],
        [3, "pointerup", 80, 20],
    ]

    def check():
        return evidence.verify_drag({"drag.json": json.dumps(action).encode()}, worker, g, app, points)

    assert check() == ["app_drop"]
    if mutation == "dropped":
        g["posted_samples"].pop()
    if mutation == "wrong_target":
        g["requested_target"][1] += 20
    if mutation == "missing_release":
        action["releases_posted"] = 0
    if mutation == "wrong_contact":
        points[0][2] += 1
    if mutation == "claim_held":
        g["claim_kept"] = True
    with pytest.raises(Blocked):
        check()
