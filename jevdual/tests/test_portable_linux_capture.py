"""Offline scope, custody and interruption checks for native X11 operator captures."""

import contextlib
from dataclasses import replace
from types import SimpleNamespace

import pytest

from evals.film_recorder import RecordingRefused, operator, scope
from scripts.linux import portable_capture as capture

SCENE = operator._X11Scene(41, 122, (10, 20, 1200, 800), (10, 95, 1200, 725), 1, (1200, 725, 1), "Chromium")
RATIO = {"num": 1, "den": 1}


@pytest.mark.parametrize("change", [
    {"pid": 42}, {"window_id": 124}, {"override_redirect": True}, {"app_class": ""},
    {"app_class": "TextEdit"}, {"app_class": "Chromium Beta"},
])
def test_same_app_wrong_owner_overlay_or_wrong_class(monkeypatch, change):
    hit = {"window_id": 122, "pid": 41, "app_class": "Chromium", "override_redirect": False}
    monkeypatch.setattr(capture, "active_window", lambda _: 122)
    monkeypatch.setattr(capture.linux_x11, "window_at", lambda _: hit)
    assert capture._client_window(41, 122, SCENE) == "Chromium"
    hit.update(change)
    with pytest.raises(RecordingRefused, match="x11_owner"):
        capture._client_window(41, 122, SCENE)


@pytest.mark.parametrize(("changed", "ratio"), [
    ({"window_class": "com.google.Chrome"}, RATIO), ({"window_id": 0}, RATIO),
    ({"backing_scale": 2}, RATIO), ({}, {"num": 125, "den": 3}),
    ({}, {"num": True, "den": 1}), ({}, None),
])
def test_native_clock_and_exact_application(changed, ratio):
    mac = scope.Scene(41, 122, SCENE.window, SCENE.content, 1, SCENE.viewport)
    assert operator._native_target(mac, {}) == {"window_id": 122, "bundle_id": "com.google.Chrome"}
    frames = {"timebase": RATIO, "rows": [{"display_host_ticks": 20}],
              "clock_pairs": [{"host_ticks": 10, "wall_unix_ns": 31}, {"host_ticks": 30, "wall_unix_ns": 51}]}
    assert operator._native_target(SCENE, frames) == {"window_id": 122, "bundle_id": "Chromium"}
    with pytest.raises(RecordingRefused, match="x11_capture_identity"):
        operator._native_target(replace(SCENE, **changed), {"timebase": ratio})


@pytest.mark.parametrize("display", ["host:0", "localhost:12", "", ":1", "unix:/tmp/socket"])
def test_only_a_new_local_xvfb_session(monkeypatch, display):
    monkeypatch.setenv("DISPLAY", display)
    monkeypatch.setenv("XAUTHORITY", "/tmp/private/MyAuthority")
    monkeypatch.setenv("FOOTWORK_SESSION", "sensitive")
    with pytest.raises(RecordingRefused, match="isolated_display_required"):
        operator._environment(True)
    assert not {"DISPLAY", "XAUTHORITY", "FOOTWORK_SESSION"} & operator._environment().keys()


def test_display_binding_change_revokes_before_reading_anything(monkeypatch):
    observer = object.__new__(capture._Window)
    observer.display = (":33", "auth", (40, 11))
    monkeypatch.setattr(capture, "_display", lambda: (":33", "auth", (40, 12)))
    with pytest.raises(RecordingRefused, match="xvfb_changed"):
        observer.check()


@pytest.mark.parametrize("mode", ["capture_probe", "capture_harbor", "capture_folio"])
def test_separate_fixed_private_output_names(mode):
    digest = "c" * 40
    item = {"record_mode": mode, "commit": digest}
    assert capture.destination(item).name == f"fw-operator-{mode}-{digest}"
    with pytest.raises(RecordingRefused):
        capture.destination(item | {"record_mode": "../outside"})
    with pytest.raises(RecordingRefused):
        capture.destination(item | {"commit": "../escape"})


def test_no_input_before_opening_or_on_old_timeline():
    state = {"take": {}}
    browser = capture._Browser(state, {})
    with pytest.raises(RecordingRefused, match="outside_take"):
        browser.command("do", "click", "1")
    with pytest.raises(RecordingRefused, match="take_already_started"):
        capture._Browser({"take": {"id": "old"}}, {})


@pytest.mark.parametrize("probe", [False, True])
def test_recorder_failure_cannot_reach_actions_or_publish(monkeypatch, tmp_path, probe):
    calls = []

    @contextlib.contextmanager
    def refused(**_kw):
        calls.append("record")
        raise RecordingRefused("window_mismatch")
        yield

    monkeypatch.setattr(operator, "_record_guarded", refused)
    browser = SimpleNamespace(boundary=calls.append)
    with pytest.raises(RecordingRefused, match="window_mismatch"):
        capture._record(browser, None, None, {}, None, tmp_path, probe)
    assert calls == ["record"] and not list(tmp_path.iterdir())


def test_setup_probe_has_no_take_or_command(monkeypatch, tmp_path):
    calls = []

    @contextlib.contextmanager
    def recording(**kw):
        calls.append("open")
        yield SimpleNamespace(seal="sealed", check=lambda: calls.append("check"))
        calls.append("closed")

    monkeypatch.setattr(operator, "_record_guarded", recording)
    monkeypatch.setattr(capture, "time", SimpleNamespace(sleep=lambda _: None))
    browser = SimpleNamespace(_state=lambda: SimpleNamespace(take={}))
    observer = SimpleNamespace(settled=calls.append)
    assert capture._record(browser, observer, None, {}, None, tmp_path, True) == "sealed"
    assert calls[0] == "open" and calls[-1] == "closed" and calls.count("before") == 2


def test_resource_refusals_keep_the_recorder_error_and_fail_closed():
    from scripts.linux.portable_supervisor import assess

    pending = {"checks": {"operator": False}, "errors": {"operator": "mcp_internal"},
               "evidence": {}, "pending_process_check": False}
    decision = assess(pending, before=3, after=4, drained=False)
    assert decision["errors"] == {
        "operator": "mcp_internal", "capacity": "guest_task_limit", "descendants": "guest_child_remaining"
    }
    assert decision["arm_passed"] is decision["qualified"] is False
    assert not assess(decision, before=4, after=4, drained=True)["arm_passed"]


def test_reaper_only_collects_exited_children_and_never_signals(monkeypatch):
    from scripts.linux import portable_supervisor as supervisor

    def wait(pid, flags):
        assert (pid, flags) == (-1, supervisor.os.WNOHANG)
        if exits:
            return exits.pop(0)
        raise ChildProcessError

    exits = [(0, 0), (67, 0), (72, 1)]
    monkeypatch.setattr(supervisor.os, "waitpid", wait)
    assert supervisor.drain()
    ticks = iter((2.0, 2.1, 6.1))
    exits.append((0, 0))
    monkeypatch.setattr(supervisor.time, "monotonic", lambda: next(ticks))
    assert not supervisor.drain()


@pytest.fixture
def catalog_runtime(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    runtime.mkdir(mode=0o700)
    meta = runtime.lstat()
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("TMPDIR", str(runtime))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(runtime))
    monkeypatch.setenv("FOOTWORK_X11_CATALOG_GUARD", f"{meta.st_dev}:{meta.st_ino}")
    return runtime


@pytest.mark.parametrize(("clients", "reason"), [
    (None, "client_scan_unavailable"), ([], "client_scan_empty"),
    ([{"pid": 7}, {"pid": 8}], "other_client"), ([{"pid": 8}], "other_client"),
])
def test_catalog_serialization_never_grants_a_second_controller(
    catalog_runtime, monkeypatch, clients, reason
):
    monkeypatch.setattr(capture.browser_session_holder, "devtools_clients", lambda port: clients)
    with pytest.raises(RecordingRefused, match=reason):
        capture._only_controller(18181, 7)


def test_guard_is_bounded_across_processes_and_rejects_changed_directory(catalog_runtime, monkeypatch):
    import subprocess
    import sys
    import time

    runtime = catalog_runtime
    scans = []

    def clients(port):
        scans.append(port)
        return [{"pid": 41}]

    monkeypatch.setattr(capture.browser_session_holder, "devtools_clients", clients)
    child = subprocess.Popen(
        [sys.executable, "-c",
         ("import fcntl, os, sys; fd=os.open(sys.argv[1],os.O_RDONLY); "
         "fcntl.flock(fd,fcntl.LOCK_EX); print('held',flush=True); sys.stdin.read()"), str(runtime)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
    )
    try:
        assert child.stdout.readline() == b"held\n"
        start = time.monotonic()
        with pytest.raises(RecordingRefused, match="catalog_guard_unavailable"):
            capture._only_controller(1234, 41)
        assert time.monotonic() - start < 2
        assert not scans
    finally:
        child.communicate(timeout=4)
    assert child.returncode == 0
    capture._only_controller(1234, 41)
    runtime.rename(runtime.with_name("old"))
    runtime.mkdir(mode=0o700)
    with pytest.raises(RecordingRefused, match="catalog_guard_unavailable"):
        capture._only_controller(1234, 41)
    assert scans == [1234]


def test_unavailable_proc_cannot_be_replaced_by_a_later_controller_list(catalog_runtime, monkeypatch):
    import subprocess

    holder = capture.browser_session_holder
    monkeypatch.setattr(holder, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(holder, "_linux_proc_devtools_clients", lambda _: None)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("unattributed client must stop this take"))
    with pytest.raises(RecordingRefused, match="client_scan_unavailable"):
        capture._only_controller(19090, 123)


@pytest.mark.parametrize("bad", ["", "header\nshort", "header\n0: remote 0100007F:04D2 01 a b c d e 0"])
def test_incomplete_tcp_information_stops_a_scan(tmp_path, bad):
    net = tmp_path / "net"
    net.mkdir()
    (net / "tcp").write_text(bad)
    assert capture.browser_session_holder._linux_proc_devtools_clients(1234, proc_root=tmp_path) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("fault", ["busy", "changed", "closed", "interrupted"])
async def test_census_coordination_always_releases_the_reader_once(catalog_runtime, fault):
    import asyncio
    from unittest.mock import AsyncMock

    from jevdual import browser_target
    from jevdual.coordination import CoordinationError
    from jevdual.effectors.typed_input import close_reader

    reader = SimpleNamespace(close=AsyncMock())
    if fault == "changed":
        catalog_runtime.rename(catalog_runtime.with_name("old"))
        catalog_runtime.mkdir(mode=0o700)
    if fault == "interrupted":
        reader.close.side_effect = asyncio.CancelledError()
    if fault == "closed":
        reader.close.side_effect = OSError("already closed")
    error = {"interrupted": asyncio.CancelledError, "closed": OSError}.get(fault, CoordinationError)
    with browser_target.catalog_guard() if fault == "busy" else contextlib.nullcontext(), pytest.raises(error):
        await close_reader(reader)
    reader.close.assert_awaited_once()
    if fault != "changed":
        with browser_target.catalog_guard(required=True):
            pass
