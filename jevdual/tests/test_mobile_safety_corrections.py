"""Focused offline tests for mobile tap-disclosure, Android text-label, and derived-keyboard safety fixes."""

from __future__ import annotations

import argparse
import asyncio
import io
import json
import sys
import time
from pathlib import Path

import pytest
from jevdual import mobile
from jevdual.mobile import driver

from tests.test_mobile import PRIVATE, TEXT, FakeDevice, fill, make_local_ios, tap


@pytest.fixture
def call(capsys, monkeypatch):
    parser = argparse.ArgumentParser()
    mobile.add_parser(parser.add_subparsers(dest="cmd"))

    def invoke(*argv, rc=0, body=None, session="demo"):
        name = ["--session", session] if argv[0] != "capabilities" else []
        args = parser.parse_args(["mobile", *argv, *name])
        if body is not None:
            monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(body)))
        code = asyncio.run(args.fn(args))
        capture = capsys.readouterr()
        assert code == rc, capture
        assert PRIVATE not in capture.out + capture.err and TEXT not in capture.out + capture.err
        assert capture.err == ""
        return json.loads(capture.out)

    return invoke


def _assert_redacted(tmp_path: Path, *extra_secrets: str) -> None:
    forbidden = (PRIVATE, TEXT, "XCTest", "treating the tap as landed", *extra_secrets)
    for path in (tmp_path / ".local/state/footwork/mobile").glob("authority.sqlite*"):
        raw = path.read_bytes()
        assert all(phrase.encode() not in raw for phrase in forbidden), path


@pytest.fixture
def transport_device(tmp_path, monkeypatch):
    """Drive the real subprocess JSON decoder, _driver_error, _check_tap_reply, and SQLite journal."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(driver, "boot_identity", lambda: "kernel-1")
    fake = FakeDevice("ios", tmp_path)
    fake.disclose = lambda args, data: (0, {"success": True, "data": data})

    async def start(command, *argv, **kwargs):
        assert argv[-2:] == ("--json", "--no-record")

        class Process:
            def __init__(self):
                self.stdin = self.stdout = self
                self.data = b""
                self.code = 0

            def write(self, data):
                self.data = data

            async def drain(self):
                pass

            def close(self):
                pass

            async def readexactly(self, requested):
                args = argv[:-2]
                data = await fake.invoke(command, args, self.data)
                code, reply = fake.disclose(args, data)
                self.code = code
                raise asyncio.IncompleteReadError(json.dumps(reply).encode(), requested)

            async def wait(self):
                return self.code

        return Process()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", start)
    return fake


# ---- (1) _check_tap_reply / NotDispatched envelope contradictions & redaction ----


@pytest.mark.parametrize("action", ["tap", "text"])
@pytest.mark.parametrize("where,message", [
    ("error", f"{PRIVATE} XCTest reported the tap as failed, but a same-scope post-action accessibility capture changed; treating the tap as landed."),
    ("error", f"{PRIVATE} XCTest reported the tap as failed"),
    ("error", f"{PRIVATE} XCTest reported the tap as succeeded"),
    ("error", f"{PRIVATE} XCTest tap succeeded on element"),
    ("error", f"{PRIVATE} treating the tap as landed"),
    ("error", f"{PRIVATE} The tap likely escaped the app."),
    ("error", f"Tapped @e1-s123457 {PRIVATE}"),
    ("error", f"Filled 6 chars {PRIVATE}"),
    ("details", f"{PRIVATE} XCTest reported the tap as failed"),
    ("details", f"{PRIVATE} treating the tap as landed"),
    ("top", f"{PRIVATE} XCTest reported the tap as failed"),
])
def test_not_dispatched_conflicting_error_message_remains_fenced(
    call, transport_device, tmp_path, action, where, message
):
    fake = transport_device

    def disclose(args, data):
        if args[0] not in ("press", "fill"):
            return 0, {"success": True, "data": data}
        details = {"dispatched": "no", "reason": "ref_not_found"}
        error = {"code": "INVALID_ARGS", "details": details}
        reply = {"success": False, "error": error}
        if where == "error":
            error["message"] = message
        elif where == "details":
            details["message"] = message
        else:
            reply["message"] = message
        return 1, reply

    fake.disclose = disclose
    call(*fake.start)
    gen = call("look")["generation"]
    cmd = tap(gen) if action == "tap" else fill(gen)
    receipt = call(*cmd, body=TEXT.encode() if action == "text" else None, rc=5)["receipt"]
    assert receipt["outcome"] == "unknown"
    assert receipt["reason"] == "driver_unconfirmed"
    assert receipt["potentially_sent"] is True and receipt["verified"] is False
    assert "dispatch_basis" not in receipt["details"]
    assert len(fake.sent) == 1
    status = call("status")
    assert status["review_required"] is True and status["review_operation_id"] == receipt["id"]
    assert call("look", rc=4)["reason"] == "review_required"
    assert call(*tap(gen, "second"), rc=4)["receipt"]["reason"] == "review_required"
    out = tmp_path / "export"
    call("export", "--output", str(out))
    exported = (out / "mobile-timeline.json").read_bytes()
    assert PRIVATE.encode() not in exported and TEXT.encode() not in exported and b"XCTest" not in exported
    assert json.loads(exported)["events"][0]["outcome"] == "unknown"
    _assert_redacted(tmp_path)


@pytest.mark.parametrize("shape", [
    "reply_warning",
    "reply_warnings",
    "data_warning",
    "error_warning",
    "details_warning",
    "ordinary_success_message",
])
def test_existing_warning_shapes_and_ordinary_success_message(call, transport_device, tmp_path, shape):
    fake = transport_device
    warning = f"{PRIVATE} XCTest reported the tap as failed, but a same-scope post-action accessibility capture changed"

    def disclose(args, data):
        if args[0] != "press":
            return 0, {"success": True, "data": data}
        if shape in ("error_warning", "details_warning"):
            details = {"dispatched": "no", "reason": "ref_not_found"}
            error = {"code": "INVALID_ARGS", "details": details}
            (error if shape == "error_warning" else details)["warning"] = warning
            return 1, {"success": False, "error": error}
        if shape == "ordinary_success_message":
            return 0, {"success": True, "data": {**data, "message": warning}}
        if shape == "data_warning":
            return 0, {"success": True, "data": {**data, "warning": warning}}
        if shape == "reply_warning":
            return 0, {"success": True, "warning": warning, "data": data}
        return 0, {"success": True, "warnings": [PRIVATE, warning], "data": data}

    fake.disclose = disclose
    call(*fake.start)
    ok = shape == "ordinary_success_message"
    receipt = call(*tap(call("look")["generation"]), rc=0 if ok else 5)["receipt"]
    assert receipt["verified"] is ok and receipt["potentially_sent"] is True
    assert len(fake.sent) == 1
    if not ok:
        assert receipt["outcome"] == "unknown" and receipt["reason"] == "driver_unconfirmed"
        assert call("status")["review_required"] is True
    _assert_redacted(tmp_path)


@pytest.mark.parametrize("reason,message", [
    ("ref_not_found", f"Ref @e1-s123457 not found ({PRIVATE})"),
    ("target_bounds_invalid", "Ref @e1-s123457 has no usable bounds"),
    ("tap_keyboard_occludes_target", "The visible keyboard covers this target, so the tap would land on a key instead of on it."),
    ("target_still_moving", "Ref @e1-s123457 had no confirmed resting position when the transition window ran out"),
])
def test_legitimate_explicit_not_dispatched_stays_refused(call, transport_device, tmp_path, reason, message):
    fake = transport_device

    def disclose(args, data):
        if args[0] != "press":
            return 0, {"success": True, "data": data}
        return 1, {
            "success": False,
            "error": {
                "code": "COMMAND_FAILED",
                "message": message,
                "details": {"dispatched": "no", "reason": reason},
            },
        }

    fake.disclose = disclose
    call(*fake.start)
    receipt = call(*tap(call("look")["generation"]), rc=4)["receipt"]
    assert receipt["outcome"] == "refused"
    assert receipt["reason"] == reason
    assert receipt["potentially_sent"] is False and receipt["verified"] is False
    assert receipt["details"]["dispatch_basis"] == "driver_dispatched_no"
    assert call("status")["review_required"] is False
    assert call("look")["generation"]
    _assert_redacted(tmp_path)


@pytest.mark.parametrize("kind", [
    "missing_dispatched",
    "dispatched_unknown",
    "dispatched_bool_false",
    "dispatched_steps_present",
    "error_not_dict",
    "details_not_dict",
    "error_message_not_str",
    "error_warning_not_str",
    "error_warnings_string",
    "error_warnings_bad_item",
    "details_warnings_string",
    "reply_warnings_string_on_success",
    "exit_zero_on_error",
    "data_present_with_error",
])
def test_malformed_or_missing_disclosure_stays_fenced(call, transport_device, tmp_path, kind):
    fake = transport_device

    def disclose(args, data):
        if args[0] != "press":
            return 0, {"success": True, "data": data}
        base_details = {"dispatched": "no", "reason": "ref_not_found"}
        base_error = {"code": "INVALID_ARGS", "message": PRIVATE, "details": base_details}
        if kind == "missing_dispatched":
            base_details.pop("dispatched")
            return 1, {"success": False, "error": base_error}
        if kind == "dispatched_unknown":
            base_details["dispatched"] = "unknown"
            return 1, {"success": False, "error": base_error}
        if kind == "dispatched_bool_false":
            base_details["dispatched"] = False
            return 1, {"success": False, "error": base_error}
        if kind == "dispatched_steps_present":
            base_details["dispatchedSteps"] = 1
            return 1, {"success": False, "error": base_error}
        if kind == "error_not_dict":
            return 1, {"success": False, "error": f"XCTest failed {PRIVATE}"}
        if kind == "details_not_dict":
            return 1, {"success": False, "error": {"code": "INVALID_ARGS", "details": ["no"]}}
        if kind == "error_message_not_str":
            base_error["message"] = {"text": f"XCTest failed {PRIVATE}"}
            return 1, {"success": False, "error": base_error}
        if kind == "error_warning_not_str":
            base_error["warning"] = [f"XCTest reported the tap as failed {PRIVATE}"]
            return 1, {"success": False, "error": base_error}
        if kind == "error_warnings_string":
            base_error["warnings"] = f"{PRIVATE} XCTest reported the tap as failed"
            return 1, {"success": False, "error": base_error}
        if kind == "error_warnings_bad_item":
            base_error["warnings"] = ["ok", {"warning": PRIVATE}]
            return 1, {"success": False, "error": base_error}
        if kind == "details_warnings_string":
            base_details["warnings"] = f"{PRIVATE} XCTest reported the tap as failed"
            return 1, {"success": False, "error": base_error}
        if kind == "reply_warnings_string_on_success":
            return 0, {"success": True, "warnings": f"{PRIVATE} XCTest reported the tap as failed", "data": data}
        if kind == "exit_zero_on_error":
            return 0, {"success": False, "error": base_error}
        return 1, {"success": False, "error": base_error, "data": {}}

    fake.disclose = disclose
    call(*fake.start)
    receipt = call(*tap(call("look")["generation"]), rc=5)["receipt"]
    assert receipt["outcome"] == "unknown"
    assert receipt["potentially_sent"] is True and receipt["verified"] is False
    assert "dispatch_basis" not in receipt["details"]
    assert call("status")["review_required"] is True
    assert call("look", rc=4)["reason"] == "review_required"
    _assert_redacted(tmp_path)


def test_driver_error_directly_refuses_contradictory_message_without_not_dispatched():
    err = {
        "code": "INVALID_ARGS",
        "message": f"{PRIVATE} XCTest reported the tap as failed",
        "details": {"dispatched": "no", "reason": "ref_not_found"},
    }
    exc = driver._driver_error(err, "press")
    assert isinstance(exc, driver.Refusal) and not isinstance(exc, driver.NotDispatched)
    assert str(exc) == "driver_unconfirmed"
    assert PRIVATE not in str(exc)


# ---- (2) gestures.py _description non-editable text vs editable user-value privacy ----


@pytest.mark.parametrize("editable_flag", [False, None])
@pytest.mark.parametrize("text_value,expected_reason", [
    ("Delete", "destructive_target"),
    ("Delete account", "destructive_target"),
    ("Enter OTP", "sensitive_target"),
    ("One-time passcode", "sensitive_target"),
    ("Credit card", "sensitive_target"),
    ("Password", "sensitive_target"),
])
def test_android_non_editable_text_only_triggers_filters(
    call, tmp_path, monkeypatch, editable_flag, text_value, expected_reason
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(driver, "boot_identity", lambda: "kernel-1")
    fake = FakeDevice("android", tmp_path)
    monkeypatch.setattr(driver, "_invoke", fake.invoke)
    fake.button.pop("label", None)
    fake.button.pop("contentDescription", None)
    fake.button.update(type="android.widget.Button", text=text_value)
    if editable_flag is not None:
        fake.button["editable"] = editable_flag

    call(*fake.start)
    looked = call("look")
    if expected_reason == "sensitive_target":
        control = next(c for c in looked["controls"] if c["id"] == "apply_filter")
        assert control == {"id": "apply_filter", "unavailable": "sensitive_target"}
    receipt = call(*tap(looked["generation"]), rc=4)["receipt"]
    assert receipt["reason"] == expected_reason
    assert receipt["outcome"] == "refused" and receipt["potentially_sent"] is False
    assert not fake.sent
    _assert_redacted(tmp_path, text_value)


def test_scroll_anchors_filter_sensitive_text_only_and_implicit_edittext(call, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(driver, "boot_identity", lambda: "kernel-1")
    fake = FakeDevice("android", tmp_path)
    monkeypatch.setattr(driver, "_invoke", fake.invoke)
    fake.panel["depth"] = 3
    secret_one = "One-time passcode 482910"
    secret_two = "CVV 777"
    typed_val = "User typed draft row"
    # Two non-editable TextViews whose sensitive marker appears only in `text`, plus one
    # implicit EditText (editable key omitted) carrying typed user text. None may be anchors.
    children = [
        {"type": "android.widget.TextView", "depth": 4, "ref": "e10", "text": secret_one,
         "rect": {"x": 110, "y": 370, "width": 160, "height": 30}},
        {"type": "android.widget.TextView", "depth": 4, "ref": "e11", "text": secret_two,
         "rect": {"x": 110, "y": 430, "width": 160, "height": 30}},
        {"type": "android.widget.EditText", "depth": 4, "ref": "e12", "text": typed_val,
         "rect": {"x": 110, "y": 490, "width": 160, "height": 30}},
    ]
    fake.tree["nodes"][3:3] = children
    call(*fake.start)
    gen = call("look")["generation"]
    receipt = call("do", "scroll", "scroll_panel", "--generation", gen, "--operation-id", "scroll1",
                   "--direction", "down", "--expect-id", "scroll_panel", "--expect-state", "moved", rc=4)["receipt"]
    assert receipt["reason"] == "movement_unmeasured"
    assert not fake.sent
    _assert_redacted(tmp_path, secret_one, secret_two, typed_val)


@pytest.mark.parametrize("platform", ["android", "ios"])
@pytest.mark.parametrize("editable_present", [True, False])
@pytest.mark.parametrize("typed_value", ["Delete old draft", "My password note", "Credit card memo"])
def test_editable_typed_text_is_not_treated_as_control_label(
    call, tmp_path, monkeypatch, platform, editable_present, typed_value
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(driver, "boot_identity", lambda: "kernel-1")
    fake = FakeDevice(platform, tmp_path)
    monkeypatch.setattr(driver, "_invoke", fake.invoke)
    fake.field.update(value=typed_value, text=typed_value)
    if not editable_present:
        fake.field.pop("editable", None)

    call(*fake.start)
    looked = call("look")
    control = next(c for c in looked["controls"] if c["id"] == "project_name")
    assert "unavailable" not in control
    receipt = call(*fill(looked["generation"]), body=TEXT.encode())["receipt"]
    assert receipt["verified"] is True and len(fake.sent) == 1
    assert fake.field["value"] == TEXT
    _assert_redacted(tmp_path, typed_value)


@pytest.mark.parametrize("field_name,field_value,expected_reason", [
    ("placeholder", "Password", "sensitive_target"),
    ("label", "One-time passcode", "sensitive_target"),
    ("contentDescription", "CVV", "sensitive_target"),
    ("password", True, "sensitive_target"),
    ("label", "Delete", "destructive_target"),
])
def test_editable_genuine_metadata_still_triggers_filters(
    call, tmp_path, monkeypatch, field_name, field_value, expected_reason
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(driver, "boot_identity", lambda: "kernel-1")
    fake = FakeDevice("android", tmp_path)
    monkeypatch.setattr(driver, "_invoke", fake.invoke)
    fake.field[field_name] = field_value

    call(*fake.start)
    gen = call("look")["generation"]
    receipt = call(*fill(gen), body=TEXT.encode(), rc=4)["receipt"]
    assert receipt["reason"] == expected_reason
    assert not fake.sent
    if isinstance(field_value, str):
        _assert_redacted(tmp_path, field_value)


# ---- (3) mobile/__init__.py visible-derived iOS keyboard dismissal settle ----


@pytest.mark.parametrize("case", ["settled", "default", "short_budget", "still_ambiguous"])
def test_ios_derived_keyboard_dismissal_settle(call, tmp_path, monkeypatch, case):
    """A qualified docked-tree derived iOS keyboard gets the same 500 ms dismissal settle."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(driver, "boot_identity", lambda: "kernel-1")
    fake = FakeDevice("ios", tmp_path)
    fake.tree["keyboard"] = {
        "kind": "derived",
        "derivation": "docked-tree",
        "treeBound": True,
        "frame": {"x": 0, "y": 540, "width": 400, "height": 260},
    }
    submitted, reads = [], []

    async def dismiss(command, args, stdin):
        if submitted and args[0] == "snapshot":
            elapsed = time.monotonic() - submitted[0]
            reads.append(elapsed)
            if elapsed >= 0.45 and case != "still_ambiguous":
                fake.tree["presentedSurface"] = "absent"
                fake.tree["keyboard"] = {"kind": "absent", "treeBound": True}
            else:
                # Transient dismissal state: unknown presentation without snapshotQuality -> scene_uncertain.
                fake.tree["presentedSurface"] = "unknown"
                fake.tree["keyboard"] = {"kind": "absent", "treeBound": True}
        reply = await fake.invoke(command, args, stdin)
        if args[0] == "press":
            submitted.append(time.monotonic())
        return reply

    monkeypatch.setattr(driver, "_invoke", dismiss)
    call(*fake.start)
    gen = call("look")["generation"]
    wait = [] if case == "default" else ["--wait-ms", "900" if case == "short_budget" else "2500"]
    receipt = call(*tap(gen), *wait, rc=0 if case == "settled" else 5)["receipt"]
    assert len(submitted) == len(reads) == 1
    if case == "settled":
        assert receipt["verified"] is True
        assert receipt["details"]["pre_read_settle_ms"] == 500
        assert reads[0] >= 0.45
    else:
        assert receipt["outcome"] == "unknown" and receipt["reason"] == "scene_uncertain"
        assert call("status")["review_required"] is True
        if case == "still_ambiguous":
            assert receipt["details"]["pre_read_settle_ms"] == 500
            assert reads[0] >= 0.45
        else:
            assert "pre_read_settle_ms" not in receipt["details"]


def test_android_derived_keyboard_does_not_use_ios_dismissal_settle(call, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(driver, "boot_identity", lambda: "kernel-1")
    fake = FakeDevice("android", tmp_path)
    monkeypatch.setattr(driver, "_invoke", fake.invoke)
    fake.tree["keyboard"] = {
        "kind": "derived",
        "derivation": "docked-tree",
        "treeBound": True,
        "frame": {"x": 0, "y": 540, "width": 400, "height": 260},
    }
    call(*fake.start)
    gen = call("look")["generation"]
    receipt = call(*tap(gen), "--wait-ms", "2500")["receipt"]
    assert receipt["verified"] is True
    assert "pre_read_settle_ms" not in receipt["details"]


@pytest.mark.parametrize("bad_keyboard", [
    {"kind": "derived", "derivation": "docked-tree", "treeBound": True,
     "frame": {"x": 0, "y": 540, "width": 400, "height": 260}},
])
def test_ios_unknown_presentation_still_refuses_derived_keyboard(call, tmp_path, monkeypatch, bad_keyboard):
    """Scene permissions for presentedSurface='unknown' must not broaden to derived keyboards."""
    fake, args = make_local_ios(tmp_path, monkeypatch)
    full = {"x": 0, "y": 0, "width": 400, "height": 800}
    fake.tree.update(
        presentedSurface="unknown",
        snapshotQuality={"backend": "tree", "state": "healthy"},
        keyboard=bad_keyboard,
        nodes=[
            {"type": "Application", "depth": 0, "enabled": True, "rect": full, "ref": "e20"},
            {"type": "Other", "depth": 1, "enabled": True, "hittable": True, "rect": full, "ref": "e21"},
            *fake.tree["nodes"],
        ],
    )
    call(*args)
    assert call("look", rc=4)["reason"] == "keyboard_uncertain"
    assert not fake.sent
