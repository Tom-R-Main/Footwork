"""A fresh app check does not repair a failed recording or supersede the original decision."""

from __future__ import annotations

import json

import pytest

from scripts.linux.arm_vm import battery
from scripts.linux.arm_vm import battery_batch as batch
from scripts.linux.arm_vm import battery_evidence as proof
from scripts.linux.portable_desktop import Blocked
from tests.test_desktop_battery_evidence import terminal

REV = "b" * 40


def put(path, data):
    path.write_bytes(data)
    path.chmod(0o600)


def rejected(tmp_path, monkeypatch, reason):
    path = tmp_path.resolve() / "bbbbbbbb-desk-harbor-drag-card"
    path.mkdir(mode=0o700)
    share = path / "exchange"
    share.mkdir(mode=0o700)
    boot, log = terminal()
    put(path / "boot.log", boot)
    head, payload = log.split(proof.PREFIX)
    msg = json.loads(payload)
    files = {}
    for name in battery.members("drag_card"):
        raw = b'{"private": "do not print"}'
        put(share / name, raw)
        files[name] = battery.member_digest(raw)
    msg["worker"]["files"] = files
    log = head + proof.PREFIX + json.dumps(msg).encode() + b"\n"
    if reason == "guest_shutdown":
        log += b"kernel BUG"
    put(path / "serial.log", log)
    calls = []

    def oracle(before, after, app, scenario):
        calls.append((app, scenario))
        assert before == after == {"private": "do not print"}

    def refuse(*args, **kwargs):
        raise Blocked(reason)

    monkeypatch.setattr(proof, "application", oracle)
    monkeypatch.setattr(proof, "verify_data", refuse)
    return path, calls


@pytest.mark.parametrize("reason", ["guest_shutdown", "video_format", "video_decode"])
def test_separate_application_diagnostic_cannot_qualify_a_failure(tmp_path, monkeypatch, reason):
    path, calls = rejected(tmp_path, monkeypatch, reason)
    orig = {"verified": False, "reason": reason}
    identity, result = batch.reconcile(path, REV, "harbor", "drag_card", orig)
    assert calls == [("harbor", "drag_card")] and proof.digest(identity)
    assert result["application_checked"] and result["verified"] is False
    assert result["reason"] == reason and "private" not in json.dumps(result)
    assert not (path / proof.SEAL).exists()


@pytest.mark.parametrize(
    "fault",
    [
        "changed_state",
        "changed_bytes",
        "claimed_success",
        "changed_reason",
        "extra",
        "manifest",
        "relabel",
        "new_success",
        "wrong_boot",
    ],
)
def test_refused_attempt_cannot_be_rewritten(tmp_path, monkeypatch, fault):
    path, _ = rejected(tmp_path, monkeypatch, "guest_shutdown")
    original = {"verified": False, "reason": "guest_shutdown"}
    if fault == "changed_state":
        put(path / "exchange/after.json", b'{"verified": true}')
    if fault == "changed_bytes":
        put(path / "exchange/drag.json", b"{}")
    if fault == "claimed_success":
        original["verified"] = 1
    if fault == "changed_reason":
        original["reason"] = "video_format"
    if fault == "extra":
        put(path / "exchange/extras", b"private")
    if fault == "manifest":
        put(path / proof.SEAL, b"{}")
    if fault == "new_success":
        monkeypatch.setattr(proof, "collect", lambda *unused: {"verified": 1})
    if fault == "wrong_boot":
        put(path / "serial.log", (path / "serial.log").read_bytes().replace(b"bootid=1", b"bootid=a"))
    with pytest.raises(Blocked):
        batch.reconcile(path, REV, "folio" if fault == "relabel" else "harbor", "drag_card", original)


@pytest.mark.parametrize(
    "fault",
    [
        "clean",
        "failed",
        "missing",
        "extra",
        "wrong_revision",
        "reused_boot",
        "reused_media",
        "wrong_file",
        "malformed",
    ],
)
def test_batch_is_a_fixed_set_and_redacts_invalid_records(monkeypatch, tmp_path, capsys, fault):
    root = tmp_path.resolve()
    summary = root / "summary-bbbbbbbb"
    summary.mkdir(mode=0o700)
    for scenario in battery.ROUTES:
        for layout in ("harbor", "folio"):
            name = layout + "-" + scenario.replace("_", "-")
            folder = root / ("bbbbbbbb-desk-" + name)
            folder.mkdir(mode=0o700)
            put(summary / (name + ".json"), b"{}")
    if fault == "missing":
        folder.rmdir()
    if fault == "extra":
        put(summary / "more.json", b"{}")
    if fault == "wrong_file":
        (summary / (name + ".json")).unlink()
    if fault == "malformed":
        put(summary / (name + ".json"), b'{"private": "private-label"')

    def check(path, revision, app, scenario, original):
        return "same" if fault == "reused_boot" else path.name, {
            "app": app,
            "scenario": scenario,
            "verified": not (fault == "failed" and path == folder),
            "media_sha256": "same" if fault == "reused_media" else path.name,
        }

    monkeypatch.setattr(batch, "reconcile", check)
    code = batch.main(["--revision", "a" * 40 if fault == "wrong_revision" else REV, str(root)])
    row = json.loads(capsys.readouterr().out)
    if fault in ("clean", "failed"):
        assert code == (0 if fault == "clean" else 1)
        assert row["distinct_boots"] == row["application_checked"] == 20
        assert row["verified"] == 20 - code
        assert row["complete"] is (fault == "clean")
    else:
        assert code == 2
        assert row == {"complete": False, "reason": "invalid_batch"}
