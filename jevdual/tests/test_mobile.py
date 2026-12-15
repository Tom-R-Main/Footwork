"""Exercise real mobile parsing, planning and custody against offline agent-device JSON replies."""

from __future__ import annotations

import argparse
import asyncio
import copy
import io
import json
import sys
from contextlib import closing
from pathlib import Path

import pytest
from jevdual import mobile
from jevdual.mobile import driver
from jevdual.mobile.journal import Journal

APP = "org.footwork.Scratch"
TEXT = "  Test résumé 一 "
PRIVATE = "Unrelated text that must stay private"


def node(identifier, ref, **kwargs):
    return {"identifier": identifier, "type": "Button", "ref": ref, "enabled": True,
            "bundleId": APP, "rect": {"x": 50, "y": 120, "width": 300, "height": 48}, **kwargs}


class FakeDevice:
    """Only the transport is substituted. No host commands, devices or simulators are used."""

    def __init__(self, platform, root):
        ios = platform == "ios"
        device = "3D7D36B8-F742-4444-B717-A25038BA4F21" if ios else "emulator-5554"
        address = "t3-scratch"
        base = root / ".t3/userdata/device"
        launcher = base / "targets" / address / "agent-device"
        launcher.parent.mkdir(parents=True)
        launcher.write_text("offline fixture")
        launcher.chmod(0o700)
        self.launcher = launcher
        self.args = ["--platform", platform, "--udid" if ios else "--serial", device,
                     "--config", str(base / "hosts/scratch.json"), "--session", address]
        self.companion = launcher.with_name("agent-device-launcher.mjs")
        self.companion.write_text(f"const bound = {json.dumps(self.args)};\n")
        self.opened = {"device": {"hostId": "local", "platform": platform, "id": device,
                                  "physical": False, "booted": True},
                       "agentDevice": {"command": str(launcher), "session": address, "targetArgs": self.args}}
        self.file = root / "open.json"
        self.file.write_text(json.dumps(self.opened))
        self.device = device
        self.entry = {"name": address, "address": address, "platform": platform, "target": "mobile",
                      "kind": "simulator" if ios else "emulator", "id": device, "createdAt": 1234567}
        self.app = ({"platform": "ios", "device_udid": device, "appBundleId": APP, "source": "runner",
                     "state": "runningForeground", "surface": "app"} if ios else
                    {"platform": "android", "package": APP, "activity": ".MainActivity"})
        self.button = node("apply_filter", "e1", label="Apply filter", checked=False,
                           **({"hittable": True} if ios else {"clickable": True}))
        self.field = node("project_name", "e2", type="TextField" if ios else "android.widget.EditText",
                          value="Before", editable=True, rect={"x": 50, "y": 200, "width": 300, "height": 48})
        self.panel = node("scroll_panel", "e3", type="ScrollView", scrollable=True,
                          rect={"x": 40, "y": 300, "width": 320, "height": 400})
        self.tree = {"appBundleId": APP, "refsGeneration": 123455, "truncated": False,
                     "viewport": {"width": 400, "height": 800}, "keyboard": {"kind": "absent"},
                     "nodes": [self.button, self.field, self.panel, node("secret", "e4", type="StaticText", label=PRIVATE)]}
        if ios:
            self.tree["observation"] = {"mode": "observe-only", "activationPerformed": False,
                                        "appState": "runningForeground", "appStateSource": "xcuiapplication-state"}
            self.tree["presentedSurface"] = "absent"
        self.sent, self.calls = [], []
        self.fault = None

    @property
    def start(self):
        return ["start", "--binding", str(self.file), "--host-id", "local", "--device-id", self.device,
                "--app-id", APP, "--allow-scratch", "--allow", "tap=apply_filter", "--allow", "text=project_name",
                "--allow", "read=filter_applied", "--allow", "scroll=scroll_panel", "--allow", "swipe=scroll_panel"]

    async def invoke(self, command, args, stdin):
        assert command == str(self.launcher)
        self.calls.append(args)
        if args == ("session", "list"):
            return {"sessions": [self.entry]}
        if args == ("appstate",):
            return self.app
        if args[0] == "snapshot":
            assert args == (("snapshot", "--observe-only") if self.entry["platform"] == "ios" else ("snapshot",))
            self.tree["refsGeneration"] += 1
            if self.fault == "pre_cancel":
                with closing(Journal("demo")) as j:
                    j.cancel()
            return copy.deepcopy(self.tree)
        if args == ("keyboard", "status"):
            return {"action": "status", "platform": self.entry["platform"], "visible": False}
        assert args[0] in {"fill", "press", "gesture", "swipe"}
        self.sent.append((args, stdin))
        with closing(Journal("demo")) as j:
            assert j.receipt()["outcome"] == "pending"
            with pytest.raises(driver.Refusal, match="device_busy"), j.claim(j.session()["device"]):
                pass
        if self.fault == "lost":
            raise TimeoutError(PRIVATE)
        if self.fault == "crash":
            raise asyncio.CancelledError()
        if self.fault == "background":
            self.app.update(package="another.package", state="runningBackground")
        if self.fault == "cancel_in_flight":
            with closing(Journal("demo")) as j:
                j.cancel()
        if self.fault == "unchanged":
            return {}
        if args[0] == "fill":
            self.field["value"] = stdin.decode().strip() if self.fault == "trim" else stdin.decode()
        else:
            self.button["checked"] = True
            self.tree["nodes"].append(node("filter_applied", "e5", label="Filtered"))
        return {"message": PRIVATE}


@pytest.fixture(params=["android", "ios"])
def device(request, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    fake = FakeDevice(request.param, tmp_path)
    monkeypatch.setattr(driver, "_invoke", fake.invoke)
    monkeypatch.setattr(driver, "boot_identity", lambda: "kernel-1")
    return fake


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


@pytest.fixture
def observed(call, device):
    assert call(*device.start)["platform"] == device.entry["platform"]
    return call("look")["generation"]


def tap(gen, token="single"):
    return ["do", "tap", "apply_filter", "--expect-id", "filter_applied", "--expect-state", "appears",
            "--generation", gen, "--operation-id", token]


def fill(gen):
    return ["do", "text", "project_name", "--text-stdin", "--generation", gen, "--operation-id", "write1"]


def test_contract_is_offline(call, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    report = call("capabilities")
    assert set(report["platforms"]) == {"android", "ios"}
    assert report["qualification"] == "unverified"
    assert "filmed_cursor" in report["unsupported"]
    assert not list(tmp_path.iterdir())


def test_pinned_press_exact_fill_and_offline_receipts(call, device, observed):
    receipt = call(*tap(observed))["receipt"]
    assert receipt["outcome"] == "confirmed" and receipt["verified"]
    assert device.sent == [(("press", "@e1-s123457"), b"")]
    assert call(*tap(observed), rc=4)["reason"] == "operation_exists"
    assert call(*tap(observed, "another"), rc=4)["receipt"]["reason"] == "stale_generation"
    text_receipt = call(*fill(call("look")["generation"]), body=(TEXT + "\n").encode())["receipt"]
    assert text_receipt["verified"] and device.field["value"] == TEXT
    assert device.sent[1] == (("fill", "@e2-s123460", "--text-stdin"), TEXT.encode())
    assert len(device.sent) == 2
    device.launcher.unlink()
    assert call("status", "--operation-id", "single")["receipt"] == receipt
    for path in (Path.home() / ".local/state/footwork/mobile").iterdir():
        assert all(value.encode() not in path.read_bytes() for value in (TEXT, PRIVATE, "Filtered", "Before"))


@pytest.mark.parametrize("action,direction,expected", [
    ("scroll", "down", ("gesture", "pan", "200", "600", "0", "-200", "450")),
    ("swipe", "right", ("swipe", "120", "500", "280", "500")),
])
def test_bounded_contacts(call, device, action, direction, expected):
    device.tree.pop("keyboard")
    call(*device.start)
    gen = call("look")["generation"]
    result = call("do", action, "scroll_panel", "--generation", gen, "--operation-id", action,
                  "--direction", direction, "--expect-id", "filter_applied", "--expect-state", "appears")
    assert result["receipt"]["verified"] and device.sent == [(expected, b"")]


@pytest.mark.parametrize("what,reason", [
    ("host", "wrong_device"), ("physical", "virtual_device_required"), ("serial", "wrong_device"),
    ("launcher", "unbound_launcher"), ("session", "session_uncertain"), ("kind", "wrong_device"),
    ("app", "wrong_app"), ("name", "invalid_grant"),
])
def test_reject_bad_binding(call, device, what, reason):
    cmd = device.start
    if what == "host":
        device.opened["device"]["hostId"] = "other"
    if what == "physical":
        device.opened["device"]["physical"] = True
    if what == "serial":
        device.args[3] = "some-other-device"
    if what == "launcher":
        device.companion.write_text("const bound = [];")
    if what == "session":
        device.entry["address"] = "another-session"
    if what == "kind":
        device.entry["kind"] = "device"
    if what == "app":
        device.app.update(package="foreign", appBundleId="foreign")
    if what == "name":
        cmd += ["--allow", "click=other"]
    device.file.write_text(json.dumps(device.opened))
    assert call(*cmd, rc=4)["reason"] == reason
    assert not device.sent


@pytest.mark.parametrize("what,reason", [
    ("rotation", "stale_screen"), ("extra_read", "stale_screen"), ("target", "stale_screen"),
    ("activity", "wrong_app"), ("created", "session_changed"), ("epoch", "unbound_generation"),
    ("partial", "incomplete_snapshot"), ("launcher", "launcher_changed"), ("boot", "host_restarted"),
    ("generation", "stale_generation"), ("expired", "stale_generation"), ("pre_cancel", "session_cancelled"),
])
def test_refuse_drift_before_dispatch(call, device, observed, what, reason, monkeypatch):
    if what == "rotation":
        device.tree["viewport"] = {"width": 800, "height": 400}
    if what == "extra_read":
        device.tree["refsGeneration"] += 1
    if what == "target":
        device.button["rect"]["x"] += 1
    if what == "activity":
        device.app.update(package="foreign", appBundleId="foreign")
    if what == "created":
        device.entry["createdAt"] += 1
    if what == "epoch":
        device.tree["refsGeneration"] = -1
    if what == "partial":
        device.tree["truncated"] = True
    if what == "launcher":
        device.companion.write_text("const bound = [];")
    if what == "boot":
        monkeypatch.setattr(driver, "boot_identity", lambda: "kernel-2")
    if what == "generation":
        observed = "forged"
    if what == "expired":
        with closing(Journal("demo")) as j:
            j.db.execute("UPDATE sessions SET observed=observed-61")
    if what == "pre_cancel":
        device.fault = what
    receipt = call(*tap(observed), rc=4)["receipt"]
    assert receipt["reason"] == reason and not receipt["potentially_sent"]
    assert not device.sent


@pytest.mark.parametrize("what,reason", [
    ("ambiguous", "ambiguous_target"), ("sensitive", "sensitive_target"), ("covered", "covered_target"),
    ("other_bundle", "foreign_target"), ("missing_ref", "ambiguous_ref"), ("delete", "destructive_target"),
    ("bad_area", "unmeasured_target"), ("satisfied", "already_satisfied"), ("disabled", "disabled_target"),
])
def test_controls_refuse_even_in_current_generation(call, device, what, reason):
    if what == "ambiguous":
        device.tree["nodes"].append(node("apply_filter", "e9"))
    if what == "sensitive":
        device.button["password"] = True
    if what == "covered":
        device.button["interactionBlocked"] = "covered"
    if what == "other_bundle":
        device.button["bundleId"] = "com.other.app"
    if what == "missing_ref":
        del device.button["ref"]
    if what == "delete":
        device.button["label"] = "Delete"
    if what == "bad_area":
        device.button["rect"]["width"] = -1
    if what == "satisfied":
        device.tree["nodes"].append(node("filter_applied", "e9"))
    if what == "disabled":
        device.button["enabled"] = False
    call(*device.start)
    assert call(*tap(call("look")["generation"]), rc=4)["receipt"]["reason"] == reason
    assert not device.sent


@pytest.mark.parametrize("fault", ["lost", "unchanged", "background", "trim", "crash"])
def test_uncertainty_survives_restart_and_blocks_new_session(call, device, observed, fault):
    device.fault = fault
    if fault == "crash":
        with pytest.raises(asyncio.CancelledError):
            call(*tap(observed))
    else:
        result = (call(*fill(observed), rc=5, body=TEXT.encode()) if fault == "trim"
                  else call(*tap(observed), rc=5))
        assert result["receipt"]["outcome"] == "unknown"
    status = call("status")
    receipt = status["receipt"]
    assert receipt["potentially_sent"] and not receipt["verified"] and status["review_required"]
    assert call("look", rc=4)["reason"] == "review_required"
    assert call(*tap(observed, "next"), rc=4)["receipt"]["reason"] == "review_required"
    assert call("cancel")["cancelled"]
    assert call(*device.start, session="other", rc=4)["reason"] == "review_required"
    assert call("cancel", "--reviewed-operation", "next", rc=4)["reason"] == "review_mismatch"
    final = call("cancel", "--reviewed-operation", receipt["id"])
    assert final["receipt"]["outcome"] == "unknown" and final["receipt"]["reviewed_ns"]
    assert not final["review_required"] and final["cancelled"]
    assert call("look", rc=4)["reason"] == "session_cancelled"
    device.app.update(package=APP, state="runningForeground")
    call(*device.start, session="other")
    assert call(*tap(observed, receipt["id"]), session="other", rc=4)["reason"] == "operation_exists"
    assert len(device.sent) == 1


def test_cancel_after_admission_preserves_readback_and_blocks_next_action(call, device, observed):
    device.fault = "cancel_in_flight"
    assert call(*tap(observed))["receipt"]["verified"]
    assert call(*tap(observed, "second"), rc=4)["receipt"]["reason"] == "session_cancelled"
    assert len(device.sent) == 1


def test_session_ownership_and_grants(call, device, observed):
    assert call(*device.start, session="other", rc=4)["reason"] == "device_reserved"
    cmd = tap(observed)
    cmd[2] = "project_name"
    assert call(*cmd, rc=4)["receipt"]["reason"] == "action_not_granted"
    assert not device.sent


def test_keyboard_occlusion(call, device):
    device.tree["keyboard"] = {"kind": "visible", "frame": {"x": 0, "y": 380, "width": 400, "height": 420}}
    call(*device.start)
    gen = call("look")["generation"]
    result = call("do", "scroll", "scroll_panel", "--generation", gen, "--operation-id", "blocked",
                  "--direction", "down", "--expect-id", "filter_applied", "--expect-state", "appears", rc=4)
    assert result["receipt"]["reason"] == "keyboard_obscures_target"
    assert not device.sent


def test_cli_routes_to_mobile_without_desktop_authority(tmp_path, capsys, monkeypatch):
    from jevdual.cli import main

    monkeypatch.setenv("HOME", str(tmp_path))
    assert main(["--json", "mobile", "capabilities"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["data"]["agent_device_version"] == "0.22.0"
    assert payload["data"]["scope"] == "explicit_scratch_app_and_controls"
    assert main(["--json", "mobile", "look", "--session", "missing"]) == 4
    payload = json.loads(capsys.readouterr().out)
    assert payload["error"]["code"] == "mobile_session_not_found"
    assert payload["data"]["outcome"] == "refused"


def make_local_ios(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(driver, "boot_identity", lambda: "kernel-1")
    monkeypatch.setattr(driver.sys, "platform", "darwin")
    fake = FakeDevice("ios", tmp_path)
    session = "footwork-ios-qa"
    fake.entry.update(name=session, address=session)
    cmd = driver._direct_command()
    package = cmd.parents[1] / "agent-device"
    entry = package / "bin/agent-device.mjs"
    entry.parent.mkdir(parents=True)
    entry.write_text("offline local iOS fixture")
    entry.chmod(0o700)
    (package / "package.json").write_text(json.dumps({"name": "agent-device", "version": "0.22.0"}))
    cmd.parent.mkdir(parents=True)
    cmd.symlink_to(entry)
    fake.launcher = cmd

    async def invoke(command, args, stdin):
        assert args[-10:-3] == ("--platform", "ios", "--udid", fake.device, "--session", session, "--config")
        assert Path(args[-3]).read_bytes() == b"{}"
        assert args[-2:] == ("--daemon-transport", "socket")
        return await fake.invoke(command, args[:-10], stdin)

    monkeypatch.setattr(driver, "_invoke", invoke)
    return fake, ["start", "--direct-ios", "--driver-session", session, *fake.start[3:]]


@pytest.fixture
def local_ios(tmp_path, monkeypatch):
    return make_local_ios(tmp_path, monkeypatch)


def test_direct_ios_uses_fixed_session_and_rechecks_launcher(call, local_ios):
    fake, args = local_ios
    call(*args)
    assert call(*tap(call("look")["generation"]))["receipt"]["verified"]
    assert fake.sent == [(("press", "@e1-s123457"), b"")]
    fake.launcher.resolve().write_text("changed")
    assert call("look", rc=4)["reason"] == "launcher_changed"
    assert len(fake.sent) == 1


@pytest.mark.parametrize("field,value,reason", [
    ("--host-id", "remote", "direct_ios_scratch_only"),
    ("--app-id", "org.footwork.Other", "direct_ios_scratch_only"),
    ("--driver-session", "default", "dedicated_session_required"),
    ("--device-id", "not-a-simulator", "invalid_simulator_id"),
    ("--device-id", "00000000-0000-0000-0000-000000000000", "invalid_simulator_id"),
])
def test_direct_ios_rejects_out_of_scope_binding(call, local_ios, field, value, reason):
    fake, cmd = local_ios
    cmd[cmd.index(field) + 1] = value
    assert call(*cmd, rc=4)["reason"] == reason
    assert not fake.calls


def test_direct_ios_rejects_physical_or_wrong_binary(call, local_ios):
    fake, cmd = local_ios
    fake.entry["kind"] = "device"
    assert call(*cmd, rc=4)["reason"] == "wrong_device"
    package = fake.launcher.parents[1] / "agent-device"
    (package / "package.json").write_text(json.dumps({"name": "agent-device", "version": "0.21.41"}))
    assert call(*cmd, rc=4)["reason"] == "driver_version_mismatch"
    fake.launcher.unlink()
    fake.launcher.symlink_to(fake.companion)
    assert call(*cmd, rc=4)["reason"] == "untrusted_launcher"
    assert not fake.sent


@pytest.mark.parametrize("fault,reason", [
    ("duplicate", "duplicate_json_keys"), ("error", "driver_refused"), ("bad", "malformed_json"),
    ("focus", "text_input_not_focused"),
    ("oversized", "driver_reply_too_large"), ("timeout", "driver_timeout"),
])
async def test_transport_fails_closed(tmp_path, monkeypatch, fault, reason):
    # This small double speaks JSON over pipes. Its only actions are stdin, stdout and exit.
    monkeypatch.setenv("HOME", str(tmp_path))
    fake = FakeDevice("android", tmp_path)
    script = {
        "duplicate": 'print(\'{"success":true,"success":false,"data":{}}\')',
        "error": f'print(\'{{"success":false,"error":{{"message":"{PRIVATE}"}}}}\')',
        "focus": 'print(\'{"success":false,"error":{"code":"TEXT_INPUT_NOT_FOCUSED"}}\'); raise SystemExit(1)',
        "bad": 'print("not JSON")',
        "oversized": 'print("z" * 100000)',
        "timeout": "import time; time.sleep(10)",
    }[fault]
    fake.launcher.write_text(f"#!{sys.executable}\n{script}\n")
    monkeypatch.setattr(driver, "MAX_RESPONSE_BYTES", 8192)
    monkeypatch.setattr(driver, "DRIVER_TIMEOUT", 0.2 if fault == "timeout" else 4)
    monkeypatch.setattr(driver, "boot_identity", lambda: "kernel-1")
    binding = driver.Binding.from_open(fake.file, "local", fake.device, APP)
    with pytest.raises(driver.Refusal, match=reason) as err:
        await driver.AgentDevice(binding).call("snapshot")
    assert PRIVATE not in str(err.value)


async def test_transport_stdin_flags_and_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    fake = FakeDevice("ios", tmp_path)
    fake.launcher.write_text(f"""#!{sys.executable}
import json, os, sys
assert sys.argv[1:] == ["fill", "@e3-s200001", "--text-stdin", "--json", "--no-record"]
assert not any(key.startswith("AGENT_DEVICE_") for key in os.environ)
assert sys.stdin.buffer.read().decode() == {TEXT!r}
print({PRIVATE!r}, file=sys.stderr)
print(json.dumps({{"success": True, "data": {{"ok": True}}}}))
""")
    monkeypatch.setenv("AGENT_DEVICE_DAEMON_BASE_URL", "https://unused.invalid")
    monkeypatch.setattr(driver, "boot_identity", lambda: "kernel-1")
    binding = driver.Binding.from_open(fake.file, "local", fake.device, APP)
    assert await driver.AgentDevice(binding).call("fill", "@e3-s200001", "--text-stdin",
                                                  stdin=TEXT.encode()) == {"ok": True}


@pytest.mark.parametrize("action,direction,dx,dy,fault", [
    ("scroll", "down", 0, -40, None),
    ("scroll", "up", 0, 40, None),
    ("swipe", "left", -40, 0, None),
    ("swipe", "right", 40, 0, None),
    ("scroll", "down", 0, 20, "reversed"),
    ("scroll", "down", -30, 0, "orthogonal"),
    ("scroll", "down", 0, 0, "still"),
    ("scroll", "down", 0, -30, "panel"),
    ("scroll", "down", 0, -30, "replaced"),
    ("scroll", "down", 0, -30, "duplicate"),
    ("scroll", "down", 0, -30, "disagree"),
])
def test_displacement_readback(call, device, monkeypatch, action, direction, dx, dy, fault):
    device.panel["depth"] = 3
    children = [{"type": "StaticText", "depth": 4, "ref": f"e{10+i}",
                 "label": PRIVATE if fault == "duplicate" else PRIVATE + str(i),
                 "rect": {"x": 110 + 50 * i, "y": 370 + 60 * i, "width": 36, "height": 30}}
                for i in range(3)]
    device.tree["nodes"][3:3] = children

    async def invoke(command, args, stdin):
        reply = await device.invoke(command, args, stdin)
        if args[0] in ("swipe", "gesture"):
            for item in children:
                item["rect"]["x"] += dx
                item["rect"]["y"] += dy
                if fault == "replaced":
                    item["label"] += " different"
            if fault == "panel":
                device.panel["rect"]["y"] += dy
            if fault == "disagree":
                children[0]["rect"]["y"] += 5
        return reply

    monkeypatch.setattr(driver, "_invoke", invoke)
    call(*device.start)
    gen = call("look")["generation"]
    result = call("do", action, "scroll_panel", "--generation", gen, "--operation-id", action,
                  "--direction", direction, "--expect-id", "scroll_panel", "--expect-state", "moved",
                  rc=0 if fault is None else 4 if fault == "duplicate" else 5)["receipt"]
    assert len(device.sent) == (0 if fault == "duplicate" else 1)
    assert result["verified"] == (fault is None)
    if not fault:
        assert result["details"]["measurement"] == {
            "basis": "visible_content_displacement", "dx": dx, "dy": dy, "anchors": 3}
        assert call("status")["receipt"] == result


@pytest.mark.parametrize("fault,expected", [
    ("default", "readback_mismatch"), ("delayed", "changed_as_expected"), ("timeout", "readback_timeout"),
    ("authority_changed", "wrong_app"), ("panel_changed", "readback_scope_changed"),
    ("unexpected_value", "readback_mismatch"), ("label_fallback", "target_unconfirmed"),
    ("not_hittable", "target_unconfirmed"), ("opaque", "driver_refused"),
    ("not_sent", "ref_not_found"), ("disclosed_unknown", "driver_refused"),
])
def test_observe_only_after_one_dispatch(call, device, monkeypatch, fault, expected):
    if device.entry["platform"] == "ios":
        device.tree["snapshotQuality"] = {"state": "healthy", "backend": "tree"}
    else:
        device.tree["androidSnapshot"] = {"backend": "android-helper", "helperVersion": "0.22.0"}
    reads = []
    device.fault = "unchanged"

    async def observe(command, args, stdin):
        if device.sent and args[0] == "snapshot":
            reads.append(args)
            if len(reads) == 2 and fault == "delayed":
                device.field["value"] = TEXT
            if fault == "unexpected_value":
                device.field["value"] = "A different value"
            if fault == "panel_changed":
                device.tree["viewport"] = {"width": 800, "height": 400}
        reply = await device.invoke(command, args, stdin)
        if args[0] == "fill":
            if fault == "authority_changed":
                device.app.update(package="foreign", state="runningBackground")
            if fault == "label_fallback":
                return {"resolution": {"source": "ref", "kind": "label-fallback", "phase": "pre-action"}}
            if fault == "not_hittable":
                return {"targetHittable": False}
            if fault in ("opaque", "not_sent", "disclosed_unknown"):
                disclosure = {"reason": "ref_not_found"}
                if fault != "opaque":
                    disclosure["dispatched"] = "no" if fault == "not_sent" else "unknown"
                raise driver._driver_error({"code": "COMMAND_FAILED", "details": disclosure}, "fill")
        return reply

    monkeypatch.setattr(driver, "_invoke", observe)
    call(*device.start)
    gen = call("look")["generation"]
    extra = [] if fault == "default" else ["--wait-ms", "75" if fault == "timeout" else "1000"]
    receipt = call(*fill(gen), *extra, body=TEXT.encode(),
                   rc=0 if fault == "delayed" else 4 if fault == "not_sent" else 5)["receipt"]
    if device.entry["platform"] == "ios" and fault == "authority_changed":
        expected = "foreground_uncertain"
    assert receipt["reason"] == expected
    assert len(device.sent) == 1
    assert receipt["potentially_sent"] == (fault != "not_sent")
    assert call("status")["review_required"] == (fault not in ("not_sent", "delayed"))
    details = receipt["details"]
    assert details["snapshot"] == ({"backend": "tree"} if device.entry["platform"] == "ios" else
                                    {"backend": "android-helper", "helper_version": "0.22.0"})
    timing = details["host_monotonic_ns"]
    assert 0 < timing["call_start"] <= timing["call_end"]
    assert details["observations"] == len(reads)
    if reads:
        assert timing["observed"] >= timing["call_end"]
    if fault == "delayed":
        assert len(reads) == 2 and receipt["verified"]
    elif fault in ("panel_changed", "unexpected_value", "default"):
        assert len(reads) == 1
    elif fault != "timeout":
        assert not reads


@pytest.mark.parametrize("action,block", [("tap", "button"), ("tap", "foreign"),
                                          ("scroll", "foreign"), ("scroll", "button")])
def test_start_point_excludes_other_recipients(call, device, action, block):
    contact_y = 600 if action == "scroll" else 144
    device.tree["nodes"].append(node("other", "e123", type="Button" if block == "button" else "Other",
                                      bundleId=APP if block == "button" else "another.app",
                                      rect={"x": 180, "y": contact_y - 15, "width": 40, "height": 30}))
    call(*device.start)
    cmd = tap(call("look")["generation"])
    if action == "scroll":
        cmd[1:3] = ["scroll", "scroll_panel", "--direction", "down"]
    receipt = call(*cmd, rc=4)["receipt"]
    assert receipt["reason"] == ("foreign_contact" if block == "foreign" else "actionable_contact")
    assert not device.sent


def test_untrusted_backend_metadata_is_not_retained(call, device):
    if device.entry["platform"] == "ios":
        device.tree["snapshotQuality"] = {"state": "healthy", "backend": PRIVATE}
    else:
        device.tree["androidSnapshot"] = {"backend": "android-helper", "helperVersion": PRIVATE}
    call(*device.start)
    result = call(*tap(call("look")["generation"]))["receipt"]
    assert result["details"]["snapshot"] == ({"backend": "unreported"} if device.entry["platform"] == "ios"
                                               else {"backend": "android-helper"})
    assert PRIVATE.encode() not in (Path.home() / ".local/state/footwork/mobile/authority.sqlite").read_bytes()


@pytest.mark.parametrize("percent", [10, 15, 50, 9, 51])
@pytest.mark.parametrize("action", ["swipe", "scroll"])
def test_short_contacts_preserve_start(call, device, observed, percent, action):
    valid = 10 <= percent <= 50
    result = call("do", action, "scroll_panel", "--direction", "down", "--distance-percent", str(percent),
                  "--expect-id", "filter_applied", "--expect-state", "appears", "--generation", observed,
                  "--operation-id", "distance", rc=0 if valid else 4)["receipt"]
    if not valid:
        assert result["reason"] == "invalid_distance" and not device.sent
        return
    assert result["details"]["distance_percent"] == percent
    if action == "scroll":
        assert device.sent == [(("gesture", "pan", "200", "600", "0", str(-4 * percent), "450"), b"")]
    else:
        assert device.sent == [(("swipe", "200", "400", "200", str(400 + 4 * percent)), b"")]


def test_distance_is_not_a_tap_option(call, device, observed):
    assert call(*tap(observed), "--distance-percent", "15", rc=4)["receipt"]["reason"] == "invalid_distance"
    assert not device.sent


def test_t3_launcher_outside_managed_root(call, device, tmp_path):
    rogue = FakeDevice(device.entry["platform"], tmp_path / "untrusted")
    assert call(*rogue.start, rc=4)["reason"] == "unbound_launcher"
    assert not device.calls


def test_managed_host_config_is_not_opened(call, device):
    assert not Path(device.args[5]).exists()
    assert call(*device.start)["platform"] == device.entry["platform"]
    assert not Path(device.args[5]).exists()


def _change_snapshot(device, monkeypatch, phase, apply):
    if phase == "before":
        apply(device.tree)
        return

    async def change_on_readback(command, args, stdin):
        if args[0] == "snapshot" and device.sent:
            apply(device.tree)
        return await device.invoke(command, args, stdin)

    monkeypatch.setattr(driver, "_invoke", change_on_readback)


def _check_scope_drift(call, device, gen, phase):
    sent = phase == "after"
    result = call(*tap(gen), rc=5 if sent else 4)["receipt"]
    assert result["outcome"] == ("unknown" if sent else "refused")
    assert result["potentially_sent"] == sent and len(device.sent) == int(sent)
    assert call("status")["review_required"] == sent


@pytest.mark.parametrize("phase", ["before", "after"])
@pytest.mark.parametrize("field,value", [
    ("foregroundWindowPackage", PRIVATE), ("systemSurfaceOnly", True), ("rootPresent", False),
    ("helperTruncated", True), ("occlusionScanUnavailable", True), ("missingRootWindowTypes", [2]),
    ("helperVersion", "0.22.1"), ("pixelDensity", 3.25), ("pixelDensity", float("nan")),
])
def test_android_helper_conflicting_evidence(call, tmp_path, monkeypatch, phase, field, value):
    monkeypatch.setenv("HOME", str(tmp_path))
    device = FakeDevice("android", tmp_path)
    monkeypatch.setattr(driver, "_invoke", device.invoke)
    monkeypatch.setattr(driver, "boot_identity", lambda: "kernel-1")
    device.tree["androidSnapshot"] = {"backend": "android-helper", "helperVersion": "0.22.0",
                                       "foregroundWindowPackage": APP, "pixelDensity": 3.0}
    call(*device.start)
    gen = call("look")["generation"]
    _change_snapshot(device, monkeypatch, phase, lambda tree: tree["androidSnapshot"].update({field: value}))
    _check_scope_drift(call, device, gen, phase)
    assert PRIVATE.encode() not in (tmp_path / ".local/state/footwork/mobile/authority.sqlite").read_bytes()


@pytest.mark.parametrize("phase", ["before", "after"])
@pytest.mark.parametrize("change", [
    lambda tree: tree["viewport"].update(x=50),
    lambda tree: tree["viewport"].update(y=-5),
    lambda tree: tree.update(displayRotation="portrait-upside-down"),
    lambda tree: tree.update(captureScale=2.0),
    lambda tree: tree.update(captureScale=False),
])
def test_same_size_mobile_viewport_drift(call, device, monkeypatch, phase, change):
    device.tree["viewport"].update(x=0, y=0)
    device.tree.update(displayRotation="portrait", captureScale=1)
    call(*device.start)
    gen = call("look")["generation"]
    _change_snapshot(device, monkeypatch, phase, change)
    _check_scope_drift(call, device, gen, phase)


def test_stable_geometry_adds_only_bounded_readback_size(call, device):
    device.tree.update(displayRotation="portrait", captureScale=2.5)
    device.tree["viewport"].update(x=0, y=0)
    if device.entry["platform"] == "android":
        device.tree["androidSnapshot"] = {"backend": "android-helper", "helperVersion": "0.22.0",
                                           "foregroundWindowPackage": APP, "pixelDensity": 3.0}
    call(*device.start)
    details = call(*tap(call("look")["generation"]))["receipt"]["details"]
    assert details["readback_viewport"] == details["viewport"] == [400, 800]
    assert "displayRotation" not in details and "captureScale" not in details


@pytest.mark.parametrize("backend", ["unreported", "queries"])
def test_backend_transition_is_not_accepted_for_ordinary_taps(call, device, monkeypatch, backend):
    if backend != "unreported":
        device.tree["snapshotQuality"] = {"state": "healthy", "backend": backend}
    call(*device.start)
    gen = call("look")["generation"]
    _change_snapshot(device, monkeypatch, "after", lambda tree: tree.update(
        snapshotQuality={"state": "healthy", "backend": "tree"}))
    _check_scope_drift(call, device, gen, "after")


ANR_WARNING = f"Recovered Android app ANR before gesture: closed and relaunched {PRIVATE}."


@pytest.fixture
def android_recovery(tmp_path, monkeypatch):
    """Exercise the real JSON and command paths. Only the launched process is simulated."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(driver, "boot_identity", lambda: "kernel-1")
    fake = FakeDevice("android", tmp_path)
    fake.disclose = lambda args, data: {"success": True, "data": data}

    async def start(command, *argv, **kwargs):
        assert argv[-2:] == ("--json", "--no-record")

        class Process:
            def __init__(self):
                self.stdin = self.stdout = self

            def write(self, data):
                self.data = data

            async def drain(self):
                pass

            def close(self):
                pass

            async def readexactly(self, requested):
                args = argv[:-2]
                data = await fake.invoke(command, args, self.data)
                reply = fake.disclose(args, data)
                self.code = 0 if reply["success"] else 1
                raise asyncio.IncompleteReadError(json.dumps(reply).encode(), requested)

            async def wait(self):
                return self.code

        return Process()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", start)
    return fake


def _warning(data):
    return {"success": True, "data": {**data, "warnings": [PRIVATE, ANR_WARNING]}}


def _assert_no_driver_text(tmp_path):
    for path in (tmp_path / ".local/state/footwork/mobile").glob("authority.sqlite*"):
        raw = path.read_bytes()
        assert all(phrase.encode() not in raw for phrase in (PRIVATE, TEXT, "Recovered Android app ANR"))


@pytest.mark.parametrize("where", ["session", "appstate"])
def test_recovery_creates_no_initial_grant(call, android_recovery, where):
    fake = android_recovery
    fake.disclose = lambda args, data: _warning(data) if args[0] == where else {"success": True, "data": data}
    assert call(*fake.start, rc=4)["reason"] == "driver_recovery_disclosed"
    assert call("status", rc=4)["reason"] == "session_not_found"
    assert not fake.sent and fake.calls[-1][0] == where


@pytest.mark.parametrize("where", ["look", "session", "appstate", "snapshot", "keyboard"])
def test_recovery_on_observation_retires_the_grant(call, android_recovery, where, tmp_path):
    fake = android_recovery
    if where == "keyboard":
        del fake.tree["keyboard"]
    call(*fake.start)
    generation = call("look")["generation"]
    trigger = "snapshot" if where == "look" else where
    fake.disclose = lambda args, data: _warning(data) if args[0] == trigger else {"success": True, "data": data}
    if where == "look":
        assert call("look", rc=4)["reason"] == "driver_recovery_disclosed"
    else:
        cmd = tap(generation)
        if where == "keyboard":
            cmd[1:3] = ["scroll", "scroll_panel", "--direction", "down"]
        receipt = call(*cmd, rc=4)["receipt"]
        assert receipt["reason"] == "driver_recovery_disclosed"
        assert receipt["outcome"] == "refused" and not receipt["potentially_sent"]
    calls = len(fake.calls)
    assert fake.calls[-1][0] == trigger and call("status")["cancelled"]
    assert call("look", rc=4)["reason"] == "session_cancelled"
    assert call(*tap(generation, "later"), rc=4)["receipt"]["reason"] == "session_cancelled"
    assert not fake.sent and len(fake.calls) == calls
    _assert_no_driver_text(tmp_path)


@pytest.mark.parametrize("fault", [
    "gesture", "swipe", "fill", "press", "composed", "envelope", "error-warning",
    "contradiction", "mixed-envelope", "after-message", "failed-recovery", "first-read", "second-read",
])
def test_recovery_after_possible_delivery_is_not_confirmation(call, android_recovery, fault, tmp_path):
    fake = android_recovery
    call(*fake.start)
    generation = call("look")["generation"]
    reads = []
    if fault == "second-read":
        fake.fault = "unchanged"

    def disclose(args, data):
        ok = {"success": True, "data": data}
        if not fake.sent:
            return ok
        if fault in ("first-read", "second-read"):
            if args[0] == "snapshot":
                reads.append(args)
                if len(reads) == (1 if fault == "first-read" else 2):
                    return _warning(data)
            return ok
        if fault == "envelope":
            return {**ok, "warning": ANR_WARNING}
        if fault == "mixed-envelope":
            return {**_warning(data), "success": False, "error": {"code": "INVALID_ARGS", "details": {
                "reason": "ref_not_found", "dispatched": "no",
            }}}
        if fault in ("error-warning", "contradiction", "after-message", "failed-recovery"):
            err = {"code": "COMMAND_FAILED", "details": {"warning": ANR_WARNING}}
            if fault == "contradiction":
                err["details"].update(reason="ref_not_found", dispatched="no")
            if fault == "after-message":
                err.update(message=f"Android app ANR appeared after press; {PRIVATE} was closed and relaunched.",
                           details={"dispatched": "unknown"})
            if fault == "failed-recovery":
                err.update(message=f"Android app ANR blocked press: {PRIVATE}. Automatic recovery failed.",
                           details={})
            return {"success": False, "error": err}
        prefix = "Another warning. " if fault == "composed" else ""
        return {"success": True, "data": {**data, "warning": prefix + ANR_WARNING}}

    fake.disclose = disclose
    cmd = fill(generation) if fault == "fill" else tap(generation)
    if fault in ("gesture", "swipe"):
        cmd[1:3] = ["scroll" if fault == "gesture" else "swipe", "scroll_panel", "--direction", "down"]
    receipt = call(*cmd, "--wait-ms", "1000", body=TEXT.encode() if fault == "fill" else None, rc=5)["receipt"]
    expected = "driver_recovery_failed" if fault == "failed-recovery" else "driver_recovery_disclosed"
    assert receipt["reason"] == expected
    assert receipt["potentially_sent"] and receipt["outcome"] == "unknown" and not receipt["verified"]
    assert len(reads) == {"first-read": 1, "second-read": 2}.get(fault, 0)
    assert len(fake.sent) == 1 and fake.calls[-1][0] == ("snapshot" if reads else fake.sent[0][0][0])
    attempts = len(fake.calls)
    assert call("status")["review_operation_id"] == receipt["id"]
    assert call("look", rc=4)["reason"] == "review_required"
    assert call(*tap(generation, "later"), rc=4)["receipt"]["reason"] == "review_required"
    call("cancel")
    assert call(*fake.start, session="replacement", rc=4)["reason"] == "review_required"
    out = tmp_path / "review"
    call("export", "--output", str(out))
    raw = (out / "mobile-timeline.json").read_bytes()
    assert PRIVATE.encode() not in raw and TEXT.encode() not in raw
    assert json.loads(raw)["events"][0]["outcome"] == "unknown"
    assert len(fake.calls) == attempts
    _assert_no_driver_text(tmp_path)


@pytest.mark.parametrize("nosend", [False, True])
def test_ordinary_metadata_and_labels_are_not_recovery(call, android_recovery, nosend, tmp_path):
    fake = android_recovery
    fake.tree["nodes"][-1]["label"] = ANR_WARNING

    def disclose(args, data):
        if nosend and args[0] == "press":
            return {"success": False, "error": {"code": "INVALID_ARGS", "message": PRIVATE,
                    "details": {"reason": "ref_not_found", "dispatched": "no", "warning": PRIVATE}}}
        return {"success": True, "data": {**data, "warning": PRIVATE, "warnings": ["Unrelated."],
                                          "message": ANR_WARNING, "notes": {"warning": ANR_WARNING}}}

    fake.disclose = disclose
    call(*fake.start)
    receipt = call(*tap(call("look")["generation"]), rc=4 if nosend else 0)["receipt"]
    assert receipt["outcome"] == ("refused" if nosend else "confirmed")
    if nosend:
        assert receipt["reason"] == "ref_not_found" and not receipt["potentially_sent"]
    assert not call("status")["review_required"]
    _assert_no_driver_text(tmp_path)


@pytest.mark.parametrize("phase", ["before", "after"])
def test_ios_accessibility_placeholder_cannot_confirm_a_value(call, device, monkeypatch, phase):
    if device.entry["platform"] != "ios":
        device.field.update(placeholder=TEXT, hintShowing=False)
        call(*device.start)
        receipt = call(*fill(call("look")["generation"]), body=TEXT.encode())["receipt"]
        assert receipt["verified"] and len(device.sent) == 1
        return

    if phase == "before":
        device.field["placeholder"] = TEXT

    async def ambiguous(command, args, stdin):
        reply = await device.invoke(command, args, stdin)
        if args[0] == "fill":
            device.field.update(placeholder=TEXT, value=TEXT)
        return reply

    monkeypatch.setattr(driver, "_invoke", ambiguous)
    call(*device.start)
    cmd = fill(call("look")["generation"])
    receipt = call(*cmd, rc=4 if phase == "before" else 5, body=TEXT.encode())["receipt"]
    assert receipt["reason"] == "readback_unavailable" and not receipt["verified"]
    assert len(device.sent) == int(phase == "after")
    assert call(*cmd, rc=4, body=TEXT.encode())["reason"] == "operation_exists"
    assert len(device.sent) == int(phase == "after")


@pytest.mark.parametrize("operation", ["tap", "text"])
@pytest.mark.parametrize(("keyboard", "reason"), [
    ({"kind": "visibility-only", "visible": True}, "keyboard_uncertain"),
    ({"kind": "derived", "derivation": "docked-tree", "treeBound": True,
      "frame": {"x": 0, "y": 100, "width": 400, "height": 700}}, "keyboard_obscures_target"),
    ({"kind": "tree-rejected", "derivation": "docked-tree", "visible": True}, "keyboard_uncertain"),
    ({"kind": "unmeasurable", "reason": "window-region-not-rectangular"}, "keyboard_uncertain"),
    ({"kind": "visible", "frame": {"x": 0, "y": 550}}, "keyboard_uncertain"),
    ({"kind": "absent", "visible": True}, "keyboard_uncertain"),
    ({"kind": "unsupported_future_keyboard"}, "keyboard_uncertain"),
])
def test_keyboard_geometry_is_required_for_contact(call, device, operation, keyboard, reason):
    device.tree.update(keyboard=keyboard)
    call(*device.start)
    gen = call("look")["generation"]
    cmd = tap(gen) if operation == "tap" else fill(gen)
    receipt = call(*cmd, rc=4, body=TEXT.encode() if operation == "text" else None)["receipt"]
    assert receipt["reason"] == reason
    assert not receipt["potentially_sent"] and not device.sent


@pytest.mark.parametrize("disclosure", [
    {"resolution": {"kind": "not-observed", "source": "direct-ios"}},
    {"resolution": {"kind": "disambiguated", "source": "selector"}},
    {"resolution": {"kind": "exact", "source": "selector", "phase": "pre-action"}},
    {"resolution": {"kind": "exact", "source": "ref", "phase": "post-action"}},
    {"resolution": {}},
    {"warning": "XCTest reported the tap as failed, but a same-scope post-action accessibility capture changed"},
    {"warnings": ["XCTest reported the tap as failed, but a same-scope post-action accessibility capture changed"]},
])
def test_ambiguous_driver_tap_never_promotes_matching_ui(call, device, observed, monkeypatch, disclosure):
    async def unconfirmed(command, args, stdin):
        data = await device.invoke(command, args, stdin)
        return data | disclosure if args[0] == "press" else data

    monkeypatch.setattr(driver, "_invoke", unconfirmed)
    receipt = call(*tap(observed), rc=5)["receipt"]
    assert receipt["outcome"] == "unknown" and receipt["potentially_sent"] and not receipt["verified"]
    assert receipt["reason"] in ("driver_unconfirmed", "target_unconfirmed")
    assert len(device.sent) == 1
    assert call(*tap(observed), rc=4)["reason"] == "operation_exists"
    assert len(device.sent) == 1


@pytest.mark.parametrize("kind", ["absent", "hidden", "derived", "missing"])
def test_clear_keyboard_and_exact_driver_reference_still_work(call, device, monkeypatch, kind):
    if kind == "hidden":
        device.tree["keyboard"] = {"kind": "visibility-only", "visible": False}
    if kind == "derived":
        device.tree["keyboard"] = {"kind": "derived", "derivation": "docked-tree", "treeBound": True,
                                   "frame": {"x": 0, "y": 600, "width": 400, "height": 200}}
    if kind == "missing":
        device.tree.pop("keyboard")

    async def confirmed(command, args, stdin):
        data = await device.invoke(command, args, stdin)
        if args[0] == "press":
            data.update(resolution={"source": "ref", "kind": "exact", "phase": "pre-action"})
        return data

    monkeypatch.setattr(driver, "_invoke", confirmed)
    call(*device.start)
    assert call(*tap(call("look")["generation"]))["receipt"]["verified"]
    assert len(device.sent) == 1
    assert device.calls.count(("keyboard", "status")) == int(kind == "missing")


@pytest.mark.parametrize("shape", ["warning", "warnings", "error", "details", "nested", "ordinary"])
def test_corroborated_tap_driver_envelope(call, android_recovery, tmp_path, shape):
    fake = android_recovery
    warning = f"{PRIVATE} XCTest reported the tap as failed, but a same-scope post-action accessibility capture changed"

    def disclose(args, data):
        ok = {"success": True, "data": data}
        if args[0] != "press":
            return ok
        if shape in ("error", "details"):
            details = {"dispatched": "no", "reason": "ref_not_found"}
            error = {"code": "INVALID_ARGS", "details": details}
            (error if shape == "error" else details)["warning"] = warning
            return {"success": False, "error": error}
        if shape == "ordinary":
            data["message"] = warning
        elif shape == "nested":
            data["warning"] = warning
        else:
            ok[shape] = warning if shape == "warning" else [PRIVATE, warning]
        return ok

    fake.disclose = disclose
    call(*fake.start)
    ok = shape == "ordinary"
    result = call(*tap(call("look")["generation"]), rc=0 if ok else 5)["receipt"]
    assert result["verified"] is ok and result["potentially_sent"] and len(fake.sent) == 1
    if not ok:
        assert result["reason"] == "driver_unconfirmed" and result["outcome"] == "unknown"
        assert call("look", rc=4)["reason"] == "review_required"
        out = tmp_path / "out"
        call("export", "--output", str(out))
        assert PRIVATE.encode() not in (out / "mobile-timeline.json").read_bytes()
    _assert_no_driver_text(tmp_path)


@pytest.mark.parametrize("status", [{"visible": True}, {"action": "hide"}, {"platform": "unknown"}, {"visible": 0}])
def test_unverified_keyboard_status_cannot_authorize_input(call, device, monkeypatch, status):
    device.tree.pop("keyboard")

    async def changed(command, args, stdin):
        data = await device.invoke(command, args, stdin)
        return data | status if args == ("keyboard", "status") else data

    monkeypatch.setattr(driver, "_invoke", changed)
    call(*device.start)
    receipt = call(*tap(call("look")["generation"]), rc=4)["receipt"]
    assert receipt["reason"] == "keyboard_uncertain" and not device.sent

