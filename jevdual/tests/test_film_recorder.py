"""Offline only. No app, network, desktop observer or recorder is started."""

from __future__ import annotations

import hashlib
import json
import os
import sys
import threading
import time
from types import SimpleNamespace

import pytest
from jevdual import ax, browser_driver, coordination, pointer_trace, posture
from jevdual.session import SessionState

from evals.film_battery.server import setup_bytes
from evals.film_recorder import RecordingRefused, record_scratch, scope
from evals.film_recorder.protocol import FILES

TOKEN = "f" * 32
URL = f"http://127.0.0.1:18483/{TOKEN}/"
TARGET = "A" * 32
WINDOW = (100, 50, 1200, 900)
CONTENT = (100, 150, 1200, 800)


def _evidence(app="harbor", scenario="visible_filter", journey=False):
    page = {
        "app": app,
        "active": True,
        "viewport": [1200, 800, 2],
        "view": "overview" if journey else "orders",
    }
    setup = {
        "schema": "film-battery/1",
        "scenario": scenario,
        "journey": journey,
        "app": app,
        "ui_sha256": scope._revision(),
        "before": page,
    }
    return {
        "setup": setup,
        "setup_sha256": hashlib.sha256(setup_bytes(setup)).hexdigest(),
        "attempt": hashlib.sha256(TOKEN.encode()).hexdigest(),
        "scope": "engineering-only" if journey else "local-ui",
        "last_received_ns": time.monotonic_ns(),
        "before": page,
        "after": dict(page),
        "events": [],
        "checks": dict.fromkeys(("valid_stream", "fresh", "viewport_requested", "settled"), True),
    }


class Pipe:
    """Real pipe framing and stdio handshake against a synthetic protocol peer."""

    def __init__(self, root):
        self.root = root
        self.path = root / "take.mp4"
        self.opened = self.closed = False
        self.requests = []
        self.changed = lambda cmd, reply: None
        self.records = lambda capture, frames: None
        self.eof = threading.Event()

    def launch(self, args, **kwargs):
        self.opened = True
        self.args, self.env = args, kwargs["env"]
        read, self.write_fd = os.pipe()
        self.stdout = os.fdopen(read, "rb", buffering=0)
        self.stdin = self
        return self

    def close(self):
        if not self.closed:
            self.closed = True
            os.close(self.write_fd)
            self.eof.set()

    def wait(self, timeout):
        assert self.closed
        return 0

    def write(self, data):
        request = json.loads(data)
        self.requests.append(request)
        cmd = request["cmd"]
        if cmd == "prepare":
            self.plan = {
                "canvas": {"width": 1920, "height": 1080},
                "cursor": True,
                "fps": {"num": 30, "den": 1},
                "scale": 0.6,
                "refresh_hz": 60.0,
            }
            result = {"kind": "prepared", "effective": self.plan.copy()}
        elif cmd == "start":
            self.path.write_bytes(b"\x00\x00\x00\x18ftypisom")
            result = {"kind": "started", "path": str(self.path), "host_ticks": 10}
        elif cmd == "status":
            result = {"kind": "status", "state": "recording", "path": str(self.path), "frames_written": 3}
        elif cmd == "stop":
            self._finalize()
            result = {"kind": "stopped", "path": str(self.path), "reason": "requested"}
        else:
            assert cmd == "readback"
            result = {"kind": "readback", **self.capture}
        packet = {"id": request["id"], "status": "ok", "result": result}
        self.changed(cmd, packet)
        os.write(self.write_fd, json.dumps(packet).encode() + b"\n")
        return len(data)

    def _finalize(self):
        observed = {**self.plan, "audio_source": "silent", "encoder": "h264", "profile": "high"}
        self.capture = {
            "version": 1,
            "target": {"bundle_id": "com.google.Chrome", "window_id": 42},
            "stop_reason": "requested",
            "capture_stop_host_ticks": 40,
            "path": str(self.path),
            "launch_mode": {"mode": "development", "parent_app_path": "local"},
            "start_wall_unix_ns": 1,
            "stop_wall_unix_ns": 2,
            "prepared": self.plan,
            "frame_counts": {"written": 3, "repeated": 1, "lost": 0, "superseded": 0},
            **{k: {"value": v, "source": "effective"} for k, v in observed.items()},
        }
        frames = {
            "version": 1,
            "timescale": 30,
            "timebase": {"num": 125, "den": 3},
            "clock_pairs": [{"host_ticks": 10, "wall_unix_ns": 1}],
            "rows": [{"index": i, "pts": i, "display_host_ticks": t} for i, t in enumerate((9, 20, 20))],
        }
        self.records(self.capture, frames)
        meta = self.path.stat()
        disk = {
            **self.capture,
            "start_host_ticks": 10,
            "stop_host_ticks": 35,
            "requested_path": "take.mp4",
            "media_identity": {"dev": meta.st_dev, "ino": meta.st_ino, "recorded_at": "start"},
            "marks": [],
        }
        self.frame_bytes = json.dumps(frames).encode()
        self.path.with_suffix(".frames.json").write_bytes(self.frame_bytes)
        self.path.with_suffix(".capture.json").write_text(json.dumps(disk))


@pytest.fixture
def world(monkeypatch, tmp_path):
    profile = tmp_path / "profile"
    helper = tmp_path / "capture-helper"
    helper.write_bytes(b"simulated")
    helper.chmod(0o700)
    directory = tmp_path / "session"
    directory.mkdir()
    scene = {"window": list(WINDOW), "content": list(CONTENT), "take_ended": None}
    pin = {"pid": 7, "incarnation": 10.5, "port": 12345, "profile": str(profile), "target": TARGET}
    state = SessionState(
        dir=str(directory),
        app="Google Chrome (footwork)",
        pid=7,
        window_id=42,
        task="demo",
        posture="exclusive_desktop",
        mode="browser",
        browser_tab="1",
        browser_target=pin,
        browser_launch={"pid": 7, "incarnation": 10.5, "new_process": True},
        last_url=URL,
        filmed=scene,
        coordination_token="grant",
    )
    state.save()
    grant = {
        "state": "active",
        "owner": str(directory),
        "desktop": coordination.desktop_id(),
        "owner_alive": None,
        "resources": ["desktop", coordination.app_resource("Chrome")],
    }
    output = tmp_path / "capture"
    peer = Pipe(output)
    info = {
        "number": 42,
        "pid": 7,
        "on": True,
        "layer": 0,
        "bounds": dict(zip(("X", "Y", "Width", "Height"), WINDOW, strict=True)),
    }
    w = SimpleNamespace(
        pages=[{"type": "page", "id": TARGET, "url": URL}],
        evidence=_evidence(),
        state=state,
        grant=grant,
        info=info,
        peer=peer,
        output=output,
        helper=helper,
        options={"session": directory, "url": URL, "output": output, "helper": helper},
        pid=7,
        incarnation=10.5,
        main=True,
        focus=42,
        url=URL,
    )
    monkeypatch.setattr(scope, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setenv("FOOTWORK_CHROME_PROFILE", str(profile))
    monkeypatch.setenv("FOOTWORK_SECRET_TEST_CANARY", "invisible")
    monkeypatch.setattr(browser_driver, "PORT", 12345)
    monkeypatch.setattr(browser_driver, "PROFILE_DIR", profile)
    monkeypatch.setattr(browser_driver, "chrome_pid", lambda: w.pid)
    monkeypatch.setattr(browser_driver, "_incarnation", lambda pid: w.incarnation)
    monkeypatch.setattr(
        coordination,
        "Coordinator",
        lambda: SimpleNamespace(reservation_record=lambda t: w.grant if t == "grant" else None),
    )
    monkeypatch.setattr(posture, "frontmost_pid", lambda: 7)
    monkeypatch.setattr(posture, "screen_locked", lambda: False)
    monkeypatch.setattr(ax, "window_element", lambda pid, wid: object())
    monkeypatch.setattr(ax, "is_main", lambda win: w.main)
    monkeypatch.setattr(ax, "focused_window_id", lambda pid: w.focus)
    monkeypatch.setattr(ax, "frame_of", lambda win: SimpleNamespace(x=100, y=50, w=1200, h=900))
    monkeypatch.setattr(ax, "web_area", lambda win: (SimpleNamespace(x=100, y=150, w=1200, h=800), w.url))
    monkeypatch.setattr(
        pointer_trace,
        "display_geometry",
        lambda: [{"bounds": [0, 0, 1728, 1117], "id": 1, "backing_scale": 2}],
    )
    monkeypatch.setitem(
        sys.modules,
        "Quartz",
        SimpleNamespace(
            kCGWindowListOptionIncludingWindow=8,
            kCGWindowNumber="number",
            kCGWindowOwnerPID="pid",
            kCGWindowIsOnscreen="on",
            kCGWindowLayer="layer",
            kCGWindowBounds="bounds",
            CGWindowListCopyWindowInfo=lambda flag, wid: [w.info] if flag == 8 and wid == 42 else [],
        ),
    )

    def get(port, path):
        if (port, path) == (12345, "/json/list"):
            return w.pages
        assert (port, path) == (18483, f"/{TOKEN}/evidence")
        return w.evidence

    monkeypatch.setattr(scope, "_get", get)
    monkeypatch.setattr("evals.film_recorder.protocol.subprocess.Popen", peer.launch)
    return w


@pytest.mark.parametrize("app", ["harbor", "folio"])
@pytest.mark.parametrize(
    ("scenario", "journey"), [("visible_filter", False), ("panel_filter", False), ("panel_filter", True)]
)
def test_owned_take(world, app, scenario, journey):
    world.evidence = _evidence(app, scenario, journey)
    with record_scratch(**world.options) as recording:
        world.evidence["events"].append({"kind": "navigate" if journey else "filter"})
        world.evidence["after"]["view"] = "orders"
        recording.check()
    peer, root = world.peer, world.output
    assert peer.closed and peer.args == [
        str(world.helper),
        "--job-dir",
        str(root),
        "--launch-mode",
        "development",
    ]
    assert "FOOTWORK_SECRET_TEST_CANARY" not in peer.env
    assert peer.requests[0] == {
        "cmd": "prepare",
        "id": 1,
        "target": {"bundle_id": "com.google.Chrome", "window_id": 42},
        "canvas": {"width": 1920, "height": 1080},
        "fps": {"num": 30, "den": 1},
        "cursor": True,
    }
    assert [r["cmd"] for r in peer.requests if r["cmd"] != "status"] == [
        "prepare",
        "start",
        "stop",
        "readback",
    ]
    assert TOKEN not in json.dumps(peer.requests)
    assert {f.name for f in root.iterdir()} == set(FILES)
    assert all(f.stat().st_mode & 0o777 == 0o600 for f in root.iterdir())
    assert root.stat().st_mode & 0o777 == 0o700
    assert (root / "take.frames.json").read_bytes() == peer.frame_bytes
    geometry = json.loads((root / "geometry.json").read_bytes())
    assert geometry["screen_to_canvas"] == {"scale": 1.2, "offset_px": [120, -60]}
    assert geometry["capture_scale"] == 0.6 and geometry["backing_scale"] == 2
    assert geometry["page_geometry"] == {
        "window_width": 1200,
        "window_height": 900,
        "page_x": 0,
        "page_y": 100,
        "page_scale": 1.0,
    }
    assert geometry["cursor_decode"] == "unassessed" and geometry["fixture_effect"] == "unassessed"
    assert TOKEN not in json.dumps(geometry)
    with pytest.raises(RecordingRefused, match="take_closed"):
        recording.check()


@pytest.mark.parametrize(
    "url",
    [
        "https://example.invalid/",
        URL + "?key=1",
        URL + "#fragment",
        URL + "evidence",
        URL.replace("127.0.0.1", "localhost"),
        URL.replace("18483", "65536"),
        URL.replace("127.0.0.1", "name@127.0.0.1"),
    ],
)
def test_only_exact_grant_no_observer(world, url, monkeypatch):
    monkeypatch.setattr(scope, "_get", lambda *a: pytest.fail("unexpected request"))
    world.options["url"] = url
    with pytest.raises(RecordingRefused, match="invalid_scratch_grant"), record_scratch(**world.options):
        pytest.fail()
    assert not world.peer.opened


@pytest.mark.parametrize(
    "change",
    [
        lambda w: w.state.secret_names.append("LOGIN"),
        lambda w: setattr(w.state, "pending", {"secret": True}),
        lambda w: w.state.browser_target.update(private_grant="private"),
        lambda w: w.state.browser_launch.update(new_process=False),
        lambda w: w.state.browser_target.update(pid=8),
        lambda w: w.state.browser_target.update(incarnation=12),
        lambda w: w.state.browser_target.update(profile="other"),
        lambda w: w.state.browser_target.update(port=9000),
        lambda w: setattr(w.state, "mode", "native"),
        lambda w: setattr(w.state, "posture", "background_only"),
        lambda w: setattr(w.state, "status", "closed"),
        lambda w: setattr(w.state, "last_url", URL + "?user"),
        lambda w: setattr(w.state, "browser_tab", ""),
        lambda w: w.state.filmed.update(take_ended="lost"),
        lambda w: w.grant.update(state="revoked"),
        lambda w: w.grant.update(resources=["desktop"]),
        lambda w: w.grant.update(owner="another"),
        lambda w: setattr(w, "pid", 10),
        lambda w: setattr(w, "incarnation", 27),
        lambda w: w.pages.append({"type": "page", "id": "other", "url": "chrome://newtab/"}),
        lambda w: w.pages[0].update(id="replacement"),
        lambda w: w.pages[0].update(url=URL + "inbox"),
        lambda w: setattr(w, "main", False),
        lambda w: setattr(w, "focus", 41),
        lambda w: setattr(w, "url", URL + "#changed"),
        lambda w: w.info.update(pid=8),
        lambda w: w.info.update(number=24),
        lambda w: w.info.update(on=False),
        lambda w: w.info["bounds"].update(X=102),
        lambda w: w.evidence.update(last_received_ns=1),
        lambda w: w.evidence.update(attempt="foreign"),
        lambda w: w.evidence["checks"].update(fresh=False),
        lambda w: w.evidence["checks"].update(valid_stream=False),
        lambda w: w.evidence["checks"].update(viewport_requested=False),
        lambda w: w.evidence["after"].update(active=False),
        lambda w: w.evidence["after"].update(viewport=[1200, 800, 1]),
        lambda w: w.evidence["events"].append({"kind": "visibility"}),
        lambda w: setattr(w, "evidence", _evidence("harbor", "multi_field")),
        lambda w: setattr(w, "evidence", _evidence("other")),
        lambda w: w.evidence["setup"].update(ui_sha256="other"),
    ],
)
@pytest.mark.parametrize("during", [False, True])
def test_scope_loss_rejected_before_or_during_take(world, change, during):
    def mutate():
        change(world)
        world.state.save()

    if not during:
        mutate()
    with pytest.raises(RecordingRefused) as err, record_scratch(**world.options) as rec:
        assert during
        mutate()
        rec.check()
    assert TOKEN not in str(err.value) and not world.output.exists()
    assert during == world.peer.opened == world.peer.closed
    assert sum(req["cmd"] == "start" for req in world.peer.requests) == int(during)


def test_watchdog_rejects_changed_generation_while_caller_is_inactive(world):
    with pytest.raises(RecordingRefused, match="binding_changed"), record_scratch(**world.options):
        world.evidence = _evidence("folio")
        assert world.peer.eof.wait(2)
    assert not world.output.exists()


def test_refuse_when_tab_changes_between_prepare_and_start(world):
    def change(cmd, packet):
        if cmd == "prepare":
            world.pages.clear()

    world.peer.changed = change
    with pytest.raises(RecordingRefused, match="tab_not_exclusive"), record_scratch(**world.options):
        pytest.fail()
    assert [r["cmd"] for r in world.peer.requests] == ["prepare"]
    assert world.peer.closed and not world.output.exists()


def test_on_interrupt_close_stdin_and_remove_private_partial(world):
    with pytest.raises(KeyboardInterrupt), record_scratch(**world.options):
        raise KeyboardInterrupt()
    assert world.peer.closed and not world.output.exists()


@pytest.mark.parametrize(
    ("which", "update"),
    [
        ("prepare", lambda result: result["effective"].update(cursor=False)),
        ("prepare", lambda result: result["effective"].update(scale=0.7)),
        ("start", lambda result: result.update(kind="not_recording")),
        ("start", lambda result: result.update(path="foreign.mp4")),
        ("start", lambda result: result.update(host_ticks=False)),
        ("status", lambda result: result.update(state="stopping")),
        ("stop", lambda result: result.update(reason="capture_interrupted")),
        ("readback", lambda result: result.update(path="different.mp4")),
    ],
)
def test_protocol_loss_does_not_publish_or_retry(world, which, update):
    def change(cmd, packet):
        if cmd == which:
            update(packet["result"])

    world.peer.changed = change
    with pytest.raises(RecordingRefused), record_scratch(**world.options):
        pass
    assert not world.output.exists() and world.peer.closed
    assert sum(r["cmd"] == "start" for r in world.peer.requests) <= 1


@pytest.mark.parametrize(
    "update",
    [
        lambda c, f: c.pop("capture_stop_host_ticks"),
        lambda c, f: c.update(finalize_error={"code": "path_outside_job"}),
        lambda c, f: c["cursor"].update(value=False),
        lambda c, f: c["profile"].update(source="requested"),
        lambda c, f: c["encoder"].update(value=""),
        lambda c, f: c["audio_source"].update(value="microphone"),
        lambda c, f: c["target"].update(window_id=43),
        lambda c, f: c["fps"].update(value={"num": 60, "den": 1}),
        lambda c, f: c["scale"].update(value=1.2),
        lambda c, f: c["frame_counts"].update(written=4),
        lambda c, f: c["frame_counts"].update(repeated=0),
        lambda c, f: f.update(clock_pairs=[]),
        lambda c, f: f.update(timescale=0),
        lambda c, f: f["timebase"].update(den=0),
        lambda c, f: f["rows"][2].update(display_host_ticks=19),
        lambda c, f: f["rows"][2].update(display_host_ticks=41),
        lambda c, f: f["rows"][1].update(pts=2),
        lambda c, f: f["rows"][0].update(index=True),
    ],
)
def test_invalid_record_invalidates_media(world, update):
    world.peer.records = update
    with pytest.raises(RecordingRefused), record_scratch(**world.options):
        pass
    assert not world.output.exists()


def test_helper_denial_never_echoes_sensitive_diagnostics(world):
    def change(cmd, packet):
        packet.update(status="error", code="permission_denied", message=URL)

    world.peer.changed = change
    with pytest.raises(RecordingRefused, match="^helper_permission_denied$"), record_scratch(**world.options):
        pytest.fail()
    assert not world.output.exists()


def test_out_of_sequence_reply(world):
    world.peer.changed = lambda cmd, packet: packet.update(id=0)
    with pytest.raises(RecordingRefused, match="helper_out_of_sequence"), record_scratch(**world.options):
        pytest.fail()
    assert not world.output.exists()


@pytest.mark.parametrize("symlink", [True, False])
def test_no_overwriting_existing_take(world, symlink):
    if symlink:
        world.output.symlink_to(world.helper)
    else:
        world.output.mkdir()
    with pytest.raises(RecordingRefused, match="output_exists"), record_scratch(**world.options):
        pytest.fail()
    assert world.output.exists() and not world.peer.opened


def test_reject_foreign_media_inode_and_protect_target(world, tmp_path):
    foreign = tmp_path / "other"
    foreign.write_bytes(b"foreign")

    def change(cmd, packet):
        if cmd == "readback":
            world.peer.path.unlink()
            world.peer.path.symlink_to(foreign)

    world.peer.changed = change
    with pytest.raises(RecordingRefused, match="invalid_capture_file"), record_scratch(**world.options):
        pass
    assert not world.output.exists()
    assert foreign.read_bytes() == b"foreign"


def test_local_handle_refresh_is_not_page_replacement(world):
    with pytest.raises(RecordingRefused, match="binding_changed"), record_scratch(**world.options) as rec:
        world.state.browser_tab = "fresh-cua-handle"
        world.state.save()
        rec.check()
        assert not world.peer.closed
        world.pages[0]["id"] = world.state.browser_target["target"] = "B" * 32
        world.state.save()
        rec.check()
    assert world.state.browser_target["target"] == "B" * 32
    assert not world.output.exists()


def test_native_diagnostics_are_fixed_categories_only():
    from io import BytesIO

    from evals.film_recorder import protocol

    marker = b"private-url-and-session-which-must-never-reach-a-report"
    source = BytesIO(marker * 1000 + b"\nthread panicked at stream.rs:12\nInvalid message send: " + marker)
    assert protocol._classify(source) == ["objc_signature", "rust_panic", "stream"]
    assert source.closed


def test_pending_mark_can_only_recheck_its_original_scene(world):
    guard = scope.Guard(world.options["session"], URL)
    with pytest.raises(scope.RecordingRefused):
        guard.check_preparing()
    guard.check(opening=True)
    with pytest.raises(scope.RecordingRefused):
        guard.check_preparing()
    world.state.filmed["take_ended"] = "starting_mark_unconfirmed"
    world.state.save()
    assert guard.check_preparing() is None
    with pytest.raises(scope.RecordingRefused):
        guard.check(opening=True)
    with pytest.raises(scope.RecordingRefused):
        with record_scratch(**world.options):
            pytest.fail("premature recorder")
    assert not world.peer.opened
    world.state.filmed["last_pointer"] = [1, 2]
    world.state.save()
    with pytest.raises(scope.RecordingRefused):
        guard.check_preparing()
