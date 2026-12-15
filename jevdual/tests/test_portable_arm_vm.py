"""The offline guest never equates a driver reply with independent application evidence."""

from types import SimpleNamespace

import pytest

from scripts.linux.arm_vm import writer as check


@pytest.fixture
def guest(monkeypatch, tmp_path):
    scene = SimpleNamespace(
        window_address="0xaa",
        window=(0, 0, 300, 300),
        content=(0, 0, 300, 300),
        display_bounds=[(0, 0, 600, 600)],
        process_start="20",
    )
    binding = SimpleNamespace(
        handle=SimpleNamespace(
            address="0xaa", xwayland=False, backend="hyprland_wayland", bounds=scene.window
        ),
        process=SimpleNamespace(pid=2, start="20"),
    )
    content = SimpleNamespace(
        complete=True,
        full_text=check.INITIAL,
        paragraphs=[SimpleNamespace(editable=True, focused=True, ref=(":1.2", "/p0"))],
    )
    state = SimpleNamespace(
        path=tmp_path / "Scratch.odt",
        expected=[],
        reads=[check.INITIAL] * 2 + [check.INITIAL + check.APPEND],
        stale=SimpleNamespace(
            outcome="refused",
            code="precondition_changed",
            dispatched=False,
            delivery_status="not_sent",
            readback_matches=False,
        ),
        edit=SimpleNamespace(
            outcome="confirmed",
            code=None,
            dispatched=True,
            delivery_status="sent",
            readback_matches=True,
            after_text=check.INITIAL + check.APPEND,
        ),
        binding=binding,
        content=content,
        scene=scene,
        report={},
    )

    def edit(actual, text, auth, *, operation):
        assert actual is binding and text == check.APPEND and operation == "append"
        assert auth.authorized and auth.document_path == state.path and auth.allowed_scratch_dir == tmp_path
        state.expected.append(auth.expect_text)
        assert len(state.expected) <= 2
        return state.stale if len(state.expected) == 1 else state.edit

    def observe(pid):
        assert pid == 2
        return {"sha256": check.digest(state.reads.pop(0))}

    monkeypatch.setattr(check, "_observe", observe)
    monkeypatch.setattr(check.linux_filmed, "resolve_linux_filmed_geometry", lambda *a, **k: scene)
    monkeypatch.setattr(check.writer, "bind_writer", lambda **k: binding)
    monkeypatch.setattr(check.writer, "read_writer", lambda *a, **k: content)
    monkeypatch.setattr(check.writer, "guarded_scratch_edit", edit)
    return state


def run(g):
    check.exercise(g.report, g.path, {"pid": 2, "address": "0xaa"})


def test_verified(guest):
    run(guest)
    assert guest.expected == ["stale", check.INITIAL]
    assert guest.report["stage"] == "complete" and not guest.reads


@pytest.mark.parametrize("failure", ["identity", "partial", "stale", "changed", "uncertain", "dishonest"])
def test_disagreement_or_unknown_stops(guest, failure):
    if failure == "identity":
        guest.binding.handle.xwayland = True
    elif failure == "partial":
        guest.content.complete = False
    elif failure == "stale":
        guest.stale.code = "not_writable"
    elif failure == "changed":
        guest.reads[1] = "changed"
    elif failure == "uncertain":
        guest.edit.outcome = "unknown"
    else:
        guest.reads[-1] = check.INITIAL
    with pytest.raises(check.Blocked):
        run(guest)
    assert guest.report["stage"] != "complete"
    count = {"identity": 0, "partial": 0, "stale": 1, "changed": 1}.get(failure, 2)
    assert len(guest.expected) == count


@pytest.mark.parametrize("case", ["accepted", "refused", "other", "unfocused", "changed", "uncertain"])
def test_setup_focus_is_single_and_observed(guest, monkeypatch, case):
    target = guest.content.paragraphs[0]
    target.focused = False
    calls = []

    def focus(binding, ref):
        assert binding is guest.binding and ref == target.ref
        calls.append(ref)
        if case == "refused":
            raise check.Blocked("focus_refused")
        guest.content.paragraphs = [
            SimpleNamespace(
                focused=case != "unfocused", editable=True, ref=ref if case != "other" else (":2", "/p1")
            )
        ]
        return True

    def observe(pid):
        assert pid == 2
        return {"focused": case != "uncertain", "sha256": check.digest(guest.reads.pop(0))}

    guest.reads.insert(1, "different" if case == "changed" else check.INITIAL)
    monkeypatch.setattr(check, "_observe", observe)
    monkeypatch.setattr(check, "_focus", focus)
    if case == "accepted":
        run(guest)
        assert guest.report["focus_requested"] and guest.report["stage"] == "complete"
    else:
        with pytest.raises(check.Blocked):
            run(guest)
        assert not guest.expected
    assert len(calls) == 1


@pytest.mark.parametrize("case", ["correct", "wrong_scale", "inactive_accepted", "sent", "restored_mismatch"])
def test_fractional_and_workspace_controls(guest, monkeypatch, case):
    scene = guest.scene
    scene.workspace_id = 1
    scene.display_bounds = ((0, 0, 1280, 800),) if case != "wrong_scale" else ((0, 0, 1600, 1000),)
    scene.to_dict = dict
    sequence = iter(
        [None, None if case == "inactive_accepted" else "linux_window_inactive_workspace: blocked", None]
    )
    monkeypatch.setattr(check.linux_filmed, "linux_filmed_scene_change", lambda *a: next(sequence))
    transitions = []
    monkeypatch.setattr(check, "_switch", transitions.append)
    guest.stale.code = "window_not_on_active_workspace"
    guest.stale.dispatched = case == "sent"
    if case == "restored_mismatch":
        guest.reads[0] = "other"

    def attempt():
        check.fractional_workspace(guest.report, {"pid": 2, "address": "0xaa"}, guest.path)

    if case == "correct":
        attempt()
        assert transitions == [2, 1] and guest.report["restored"]
    else:
        with pytest.raises(check.Blocked):
            attempt()
    assert len(guest.expected) == (0 if case in ("wrong_scale", "inactive_accepted") else 1)


def test_delayed_focus_is_observed_without_resending(guest, monkeypatch):
    target = guest.content.paragraphs[0]
    target.focused = False
    calls = []

    def read(*args, **kwargs):
        assert kwargs["require_focus"] and 0 < kwargs["deadline_s"] <= 3
        target.focused = guest.report["focus_reads"] > 0
        return guest.content

    monkeypatch.setattr(check.writer, "read_writer", read)
    monkeypatch.setattr(check, "_focus", lambda *args: calls.append(True) or True)
    monkeypatch.setattr(
        check, "_observe", lambda pid: {"focused": True, "sha256": check.digest(check.INITIAL)}
    )
    check._admit(guest.report, guest.binding, guest.content)
    assert calls == [True] and guest.report["focus_reads"] == 2


@pytest.mark.parametrize(
    "fault",
    [
        None,
        "kernel",
        "lost",
        "stale",
        "digest",
        "cli",
        "ownership",
        "release",
        "ambiguous",
        "reused",
        "wrong_commit",
        "boolean",
        "unreadable",
        "unknown",
        "inactive",
    ],
)
def test_guest_projection_keeps_only_verified_outcomes(fault, tmp_path):
    import json

    from scripts.linux.arm_vm import receipts

    directory = tmp_path / "abcde123-fractional"
    directory.mkdir()
    launcher = directory / "boot.log"
    launcher.write_text("guest_started\nguest_stopped\n" if fault != "lost" else "guest_started\n")

    def observed(text):
        return {"sha256": check.digest(text), "characters": len(text), "visited": 2110}

    def refusal(code):
        return {
            "code": code,
            "dispatched": False,
            "delivery": "not_sent",
            "outcome": "refused",
            "readback_matches": False,
        }

    w = {
        "initial": observed(check.INITIAL),
        "final": observed(check.INITIAL + check.APPEND),
        "registry_active": True,
        "IsEnabled": True,
        "native": True,
        "owned": True,
        "exact_title": True,
        "clients": 1,
        "scene": {
            "native_address": True,
            "process_start": True,
            "content_is_window": True,
            "display_count": 1,
        },
        "bound": True,
        "stale": refusal("precondition_changed"),
        "unchanged": True,
        "append": {
            "dispatched": True,
            "outcome": "confirmed",
            "delivery": "sent",
            "code": None,
            "readback_matches": True,
        },
        "inactive": refusal("window_not_on_active_workspace"),
        "scene_blocked": True,
        "restored": True,
        "logical_1280x800": True,
        "cli_status": 0,
        "custody_released": True,
        "released": True,
        "forced_writer": False,
        "stage": "complete",
        "editable": True,
        "focus_requested": False,
        "free_text": "NEVER_PUBLISH",
    }
    data = {
        "schema": "footwork.arm-display/1",
        "commit": "abcde123" + "4" * 32,
        "boot_digest": "f" * 64,
        "status": "native_writer_confirmed",
        "uid": 1000,
        "isolated": True,
        "seat": True,
        "cards": 1,
        "render_nodes": 1,
        "exit_code": 0,
        "writer": w,
        "monitor": {"width": 1600, "height": 1000, "scale": 1.25, "focused": True},
    }
    if fault == "wrong_commit":
        data["commit"] = "0" * 40
    if fault == "stale":
        w["stale"]["dispatched"] = True
    if fault == "digest":
        w["final"] = w["initial"]
    if fault == "cli":
        w["cli_status"] = False
    if fault == "ownership":
        w["custody_released"] = False
    if fault == "release":
        w["forced_writer"] = True
    if fault == "inactive":
        w["inactive"]["code"] = "other"
    if fault == "boolean":
        w["append"]["dispatched"] = 1
    if fault == "unreadable":
        w.pop("initial")
    if fault == "unknown":
        w["append"]["outcome"] = "unknown"
    line = receipts.PREFIX + json.dumps(data).encode() + b"\n"
    serial = directory / "serial.log"
    serial.write_bytes(line + (b"kernel BUG" if fault == "kernel" else line if fault == "ambiguous" else b""))
    if fault in ("ambiguous", "reused", "wrong_commit"):
        with pytest.raises(ValueError):
            receipts.collect([directory] * (2 if fault == "reused" else 1))
        return
    result = receipts.collect([directory])
    assert result["attempts"][0]["qualified"] is (fault is None)
    assert "NEVER_PUBLISH" not in json.dumps(result) and data["boot_digest"] not in json.dumps(result)


@pytest.mark.parametrize(
    ("names", "categories"),
    [
        ({"lo"}, None),
        (set(), {}),
        ({"lo", "dummy0", "dummy1", "bond0"}, {"dummy": 2, "bond": 1}),
        ({"lo", "gre0", "ip6tnl0", "teql0"}, {"gre": 1, "ip6tnl": 1, "teql": 1}),
        ({"lo", "private-adapter", "secret1", "dummyX"}, {"unknown": 3}),
    ],
)
def test_guest_requires_only_loopback_and_never_logs_unknown_names(names, categories):
    from scripts.linux.arm_vm import probe

    report = {}
    if categories is None:
        probe.check_interfaces(report, names)
        assert report == {}
    else:
        with pytest.raises(probe.Stop, match="network_device"):
            probe.check_interfaces(report, names)
        assert report == {"loopback": "lo" in names, "extra_devices": categories}


@pytest.mark.parametrize(
    "case",
    [
        "lo",
        "empty",
        "newline",
        "populated",
        "extra_file",
        "symlink",
        "interface",
        "indexed",
        "missing_index",
        "bad_index",
        "bad_loopback",
        "sysfs_missing",
        "file_denied",
        "index_denied",
    ],
)
def test_sysfs_attribute_cannot_hide_a_guest_adapter(tmp_path, monkeypatch, case):
    from scripts.linux.arm_vm import probe

    report = {}
    network = tmp_path / "net"
    network.mkdir()
    if case == "bad_loopback":
        (network / "lo").touch()
    else:
        (network / "lo").mkdir()
    file = network / "bonding_masters"
    if case == "interface":
        file.mkdir()
    elif case == "symlink":
        (tmp_path / "blank").touch()
        file.symlink_to(tmp_path / "blank")
    elif case == "extra_file":
        (network / "other").touch()
    elif case != "lo":
        file.write_bytes({"populated": b"bond0\n", "newline": b"\n"}.get(case, b""))

    def denied(*args, **kwargs):
        raise PermissionError("hidden private information")

    if case == "file_denied":
        monkeypatch.setattr(probe.os, "open", denied)
    indexes = {
        "indexed": [(1, "lo"), (2, "bonding_masters")],
        "bad_index": [(0, "lo")],
        "missing_index": [],
    }.get(case, [(1, "lo")])
    monkeypatch.setattr(probe.socket, "if_nameindex", denied if case == "index_denied" else lambda: indexes)
    if case in ("lo", "empty", "newline"):
        probe.check_network(report, network)
    else:
        with pytest.raises(probe.Stop, match="^network_device$"):
            probe.check_network(report, network / "absent" if case == "sysfs_missing" else network)
    assert "hidden" not in str(report)


def test_vm_app_rechecks_network_before_launch(tmp_path, monkeypatch):
    from scripts.linux.arm_vm import battery, probe

    (tmp_path / "lo").mkdir()
    monkeypatch.setattr(probe.socket, "if_nameindex", lambda: [(1, "lo")])
    probe.check_network({}, tmp_path)
    (tmp_path / "dummy0").mkdir()
    monkeypatch.setattr(battery, "check_network", lambda report: probe.check_network(report, tmp_path))
    monkeypatch.setattr(battery, "owned_process", lambda *_: pytest.fail("started an app"))
    report = {}
    with pytest.raises(probe.Stop, match="^network_device$"):
        battery.operate(report, "harbor", "panel_filter")
    assert report["extra_devices"] == {"dummy": 1}
