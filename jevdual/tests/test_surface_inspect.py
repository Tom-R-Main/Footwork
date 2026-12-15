"""Read-only command, bounded projections, native SDK double and cooperative Unix peer."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import shutil
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from jevdual import coordination, effectors, posture, session, session_operations
from jevdual import surface_inspect as surface
from jevdual import surface_inspect_native as native

TITLE = "PRIVATE Title"
NODE = {"role": "button", "parent": -1, "bounds": [1, 2, 3, 4]}


def parse(*words):
    parser = argparse.ArgumentParser()
    surface.add_parser(parser.add_subparsers(dest="cmd", required=True))
    return parser.parse_args(["inspect-surface", *words])


async def inspect(state, capsys, *words, code=0):
    args = parse("--session", str(state.path), *words)
    result = await session.run_command(args)
    output = capsys.readouterr()
    assert "PRIVATE" not in output.out + output.err
    record = json.loads(output.out)
    assert result == code, record
    assert record["read_only"] is True and record["dispatched"] is False
    if code:
        assert record["status"] == "refused" and "targets" not in record
    return record


@pytest.mark.parametrize(
    "words",
    [
        ("--eval", "1"),
        ("--script", "a"),
        ("--selector", "#id"),
        ("--port", "1"),
        ("--url", "http://x"),
        ("--limit", "-1"),
        ("--limit", "257"),
        ("--row-index", "0"),
        ("--row-index", "2147483648"),
        ("--within", "//button"),
        ("--within", "document/../button"),
        ("--role", "custom"),
        ("--within", "document" + "/row[1]" * 25),
    ],
)
def test_parser_accepts_no_code_raw_selector_or_unbounded_argument(words):
    with pytest.raises(SystemExit):
        parse(*words)


@pytest.mark.parametrize(
    "node",
    [
        {"parent": 0},
        {"parent": -2},
        {"parent": False},
        {"role": "PRIVATE"},
        {"label": "PRIVATE"},
        {"role": "sheet"},
        {"role": "row", "row_index": True},
        {"row_index": 1},
        {"disabled": 1},
        {"expanded": "PRIVATE"},
        {"bounds": [0, 1, 2]},
        {"bounds": [0, 1, 0, 4]},
        {"bounds": [False, 1, 2, 3]},
        {"bounds": [0, 1, 3, 1_000_001]},
        {"bounds": [0, 1, float("nan"), 4]},
    ],
)
def test_validation_fails_even_for_an_unrequested_target(node):
    with pytest.raises(surface.Refused):
        surface.project("electron", {"nodes": [{**NODE, **node}], "gaps": []}, parse("--role", "grid"))


def test_structural_paths_are_local_to_their_parent_and_preserved_by_filters():
    nodes = [
        {**NODE, "role": "table"},
        {**NODE, "role": "row", "row_index": 91, "parent": 0},
        {**NODE, "parent": 1},
        {**NODE, "parent": 1},
        {**NODE, "role": "table"},
        {**NODE, "role": "row", "row_index": 91, "parent": 4},
        {**NODE, "parent": 5},
    ]
    tree = {"nodes": nodes, "gaps": []}
    args = parse("--within", "document/table[2]", "--row-index", "91", "--role", "button")
    record = surface.project("browser", tree, args)
    assert [n["path"] for n in record["targets"]] == ["document/table[2]/row[1@91]/button[1]"]
    limited = surface.project("browser", tree, parse("--limit", "1"))
    assert len(limited["targets"]) == 1 and limited["gaps"] == ["result_limit"]
    with pytest.raises(surface.Refused, match="path"):
        surface.project("browser", tree, parse("--within", "document/table[3]"))


def test_tree_limits_and_no_free_form_gaps():
    for tree in [
        {"nodes": [NODE] * 257, "gaps": []},
        {"nodes": [{**NODE, "parent": i - 1} for i in range(25)], "gaps": []},
        {"nodes": [], "gaps": ["PRIVATE"]},
        {"nodes": [], "gaps": [], "raw": "PRIVATE"},
        {
            "nodes": [{**NODE, "role": "frame", "access": "opaque"}, {**NODE, "parent": 0}],
            "gaps": ["opaque_frame"],
        },
        {"nodes": [{**NODE, "role": "frame", "access": "PRIVATE"}], "gaps": []},
    ]:
        with pytest.raises(surface.Refused):
            surface.validate(tree)


def _element(index, role, parent=None, **more):
    return {
        "element_index": index,
        "role": role,
        "parent_index": parent,
        "label": "PRIVATE",
        "value": "PRIVATE",
        "element_token": "PRIVATE",
        "value_description": "PRIVATE",
        "frame": {"x": 10, "y": 20, "w": 20, "h": 10},
        **more,
    }


class Accessibility:
    def __init__(self, state):
        self.calls = []
        self.window = SimpleNamespace(
            window_id=state.window_id,
            pid=state.pid,
            app_name=state.app,
            title=TITLE,
            is_on_screen=True,
            minimized=False,
            on_current_space=True,
        )
        self.snapshot = {
            "pid": state.pid,
            "window_id": state.window_id,
            "app_name": state.app,
            "window_title": TITLE,
            "snapshot_id": "PRIVATE",
            "tree_markdown": "PRIVATE",
            "elements_complete": True,
            "window_bounds": {"x": 5, "y": 10, "width": 600, "height": 400},
            "elements": [
                _element(0, "AXWindow"),
                _element(1, "AXSheet", 0),
                _element(2, "AXButton", 1, enabled=False),
                _element(3, "AXMenu", 1),
                _element(4, "AXMenuItem", 3, selected=True),
                _element(5, "AXTable", 0),
                _element(6, "AXRow", 5),
                _element(7, "AXCell", 6),
                _element(8, "AXButton", 7),
                _element(9, "AXSecureTextField", 0),
                _element(10, "AXButton", 9),
                _element(11, "AXWebArea", 0),
                _element(12, "AXButton", 11),
                _element(13, "AXButton", 0, in_web_content=True),
                _element(14, "AXButton", 0, frame={"x": 1, "y": 600, "w": 20, "h": 10}),
                _element(15, "AXButton", 99),
                _element(16, "AXButton", 0, frame=None),
                _element(17, "AXMenuBar"),
                _element(18, "AXMenuItem", 17),
                _element(19, "AXRow", 5, frame={"x": 10, "y": 100, "w": 10, "h": 10}),
                _element(20, "AXButton", 19),
            ],
        }
        self.after_read = lambda: None

    async def list_windows(self, request):
        self.calls.append("list")
        assert request.on_screen_only is True
        return SimpleNamespace(windows=[self.window])

    async def get_window_state(self, request):
        self.calls.append("observe")
        assert (request.pid, request.window_id) == (self.window.pid, self.window.window_id)
        assert request.include_accessibility_tree is True and request.include_screenshot is False
        assert not request.screenshot_out_file and not getattr(request, "row_trace_url", None)
        assert request.max_depth <= surface.MAX_DEPTH and request.max_elements == 1024 and request.timeout_ms
        self.after_read()
        return self.snapshot

    async def shutdown(self):
        self.calls.append("shutdown")


@pytest.fixture
def desktop(tmp_path, monkeypatch):
    state = session.SessionState(
        str(tmp_path.resolve()), "Scratch", os.getpid(), 42, "PRIVATE", last_title=TITLE
    )
    state.save()
    driver = Accessibility(state)
    monkeypatch.setattr(effectors, "desktop_effector", lambda: driver)
    return state, driver


async def test_native_scoped_private_no_writes_and_fresh_transients(desktop, capsys):
    state, driver = desktop
    meta = state.path / "session.json"
    before = meta.read_bytes()
    record = await inspect(state, capsys)
    assert record["source"] == "native" and record["coordinates"] == "window_relative"
    assert driver.calls == ["list", "observe", "list", "shutdown"]
    assert set(record["gaps"]) == {"private_subtree", "embedded_web", "unlocated", "unresolved_parent"}
    paths = {n["path"]: n for n in record["targets"]}
    assert paths["window/sheet[1]"]["transient"]
    assert paths["window/sheet[1]/menu[1]/menuitem[1]"]["selected"] is True
    assert paths["window/sheet[1]/button[1]"]["disabled"] is True
    assert paths["window/table[1]/row[1]/cell[1]/button[1]"]["bounds"] == [5, 10, 20, 10]
    assert len(paths) == 8
    driver.snapshot["elements"] = [_element(0, "AXWindow"), _element(1, "AXButton", 0)]
    driver.snapshot["truncated"] = True
    assert (await inspect(state, capsys, "--within", "window/sheet[1]", code=4))["code"] == "scope_missing"
    limited = await inspect(state, capsys)
    assert limited["truncated"] and limited["gaps"] == ["accessibility_limit"]
    assert meta.read_bytes() == before and not (state.path / "session.jsonl").exists()


@pytest.mark.parametrize(
    "reason",
    [
        "pid",
        "window_id",
        "app_name",
        "window_title",
        "missing",
        "unknown",
        "process",
        "locked",
        "secure",
        "snapshot",
        "revoked",
        "title_changed",
        "minimized",
        "unsafe_scope",
        "bad_dir",
    ],
)
async def test_native_refuses_lost_or_unsupported_binding(desktop, reason, monkeypatch, capsys):
    state, driver = desktop
    if reason in {"pid", "window_id", "app_name", "window_title"}:
        driver.snapshot[reason] = "PRIVATE"
    elif reason == "missing":
        driver.window.window_id = 1000
    elif reason == "unknown":
        driver.snapshot["elements"].append(_element(1, "AXRow"))
    elif reason == "process":
        values = iter([{"start": "first"}, {"start": "second"}])
        monkeypatch.setattr(session_operations, "native_identity", lambda *args: next(values))
    elif reason == "locked":
        monkeypatch.setattr(posture, "screen_locked", lambda: True)
    elif reason == "secure":
        state.secret_names = ["PRIVATE"]
        state.save()
    elif reason == "snapshot":
        driver.snapshot["snapshot_id"] = None
    elif reason == "revoked":

        def revoke():
            claim = coordination._CURRENT.get()
            claim.registry.revoke(claim.token)

        driver.after_read = revoke
    elif reason == "title_changed":
        driver.after_read = lambda: setattr(driver.window, "title", "PRIVATE changed")
    elif reason == "minimized":
        driver.window.minimized = True
    elif reason == "unsafe_scope":
        state.finder_scope = {"manifest": "PRIVATE"}
        state.save()
    else:
        d = state.path
        state.dir = "/tmp/PRIVATE"
        (d / "session.json").write_text(json.dumps(vars(state)))
        state.dir = str(d)
    refusal = await inspect(state, capsys, code=4)
    if reason == "revoked":
        assert refusal["code"] == "ownership_revoked"
    if reason in {"secure", "locked", "unsafe_scope", "bad_dir"}:
        assert not driver.calls
    else:
        assert driver.calls[-1] == "shutdown"


async def test_durable_lock_is_respected_without_recovery_or_projection(desktop, capsys):
    import sqlite3

    state, driver = desktop
    db = state.path / "authority.db"
    state.authority = str(db)
    state.session_id = "abc"
    state.native_binding = session_operations.native_identity(state.pid, state.window_id)
    state.save()
    with session_operations.SessionOperations(db):
        record = await inspect(state, capsys, code=4)
        assert record["code"] == "authority_unavailable" and not driver.calls
    with contextlib.closing(sqlite3.connect(db)) as conn:
        conn.execute("""INSERT INTO operations
            (id,task,resource,observation,move,request_digest,state,created,updated)
            VALUES ('test','abc','abc','obs','click','PRIVATE','dispatching',1,1)""")
        conn.commit()
        assert (await inspect(state, capsys))["status"] == "observed"
        assert conn.execute("SELECT state FROM operations").fetchone() == ("dispatching",)
    assert not (state.path / "session.jsonl").exists()
    state.native_binding["start"] = "stale"
    state.save()
    assert (await inspect(state, capsys, code=4))["code"] == "native_scope_changed"


async def test_native_url_guard_runs_before_and_after_accessibility(desktop, capsys, monkeypatch):
    from jevdual import chrome_scope

    state, driver = desktop
    state.app = driver.window.app_name = driver.snapshot["app_name"] = "Google Chrome"
    db = state.path / "authority.db"
    with session_operations.SessionOperations(db):
        pass
    state.authority = str(db)
    state.session_id = "test"
    state.native_binding = session_operations.native_identity(state.pid, state.window_id)
    url = "http://127.0.0.1:8888/fixture"
    state.native_scope = {"url": url, "title": "PRIVATE"}
    state.save()
    urls = iter([url, url + "outside"])

    def capture(pid, window_id):
        return SimpleNamespace(
            to_record=lambda: {
                "method": "chrome.ax-toolbar/v1",
                "pid": pid,
                "window_id": window_id,
                "complete": True,
                "errors": [],
                "address_bars": [{"value": next(urls)}],
            }
        )

    monkeypatch.setattr(chrome_scope, "capture", capture)
    record = await inspect(state, capsys, code=4)
    assert record["code"] == "native_scope_changed" and driver.calls == [
        "list",
        "observe",
        "list",
        "shutdown",
    ]


@pytest.mark.parametrize(
    "fault",
    [
        None,
        "nonce",
        "window",
        "id",
        "peer",
        "opt_in",
        "unsafe_path",
        "malformed",
        "oversized",
        "private",
        "unrelated_service",
        "wrong_window",
    ],
)
async def test_explicit_renderer_peer_and_single_use_challenge(desktop, capsys, fault, monkeypatch):
    state, driver = desktop
    requests = []

    async def answer(reader, writer):
        try:
            hello = {"schema": "footwork.renderer.ready/1", "window_id": 42, "renderer_id": 1}
            if fault == "unrelated_service":
                hello["schema"] = "PRIVATE"
            if fault == "wrong_window":
                hello["window_id"] = 77
            writer.write(json.dumps(hello).encode() + b"\n")
            await writer.drain()
            line = await reader.readline()
            if not line:
                return
            request = json.loads(line)
            requests.append(dict(request))
            response = {**request, "tree": {"nodes": [dict(NODE)], "gaps": []}}
            if fault == "nonce":
                response["nonce"] = "PRIVATE"
            elif fault == "window":
                response["window_id"] += 1
            elif fault == "id":
                response["renderer_id"] = True
            elif fault == "private":
                response["tree"]["nodes"][0]["label"] = "PRIVATE"
            raw = json.dumps(response).encode()
            if fault == "malformed":
                raw = b"{PRIVATE"
            if fault == "oversized":
                raw = b" " * (surface.MAX_WIRE + 20) + raw
            writer.write(raw + b"\n")
            await writer.drain()
        except ConnectionError:
            pass
        finally:
            writer.close()
            with contextlib.suppress(OSError):
                await writer.wait_closed()

    with tempfile.TemporaryDirectory(dir="/tmp") as directory:
        path = Path(directory) / "observer.sock"
        server = await asyncio.start_unix_server(answer, path=path)
        path.chmod(0o666 if fault == "unsafe_path" else 0o600)
        if fault == "peer":
            monkeypatch.setattr(native, "_peer_credentials", lambda writer: (state.pid + 1, os.getuid()))
        async with server:
            args = ["--electron-socket", str(path)]
            if fault != "opt_in":
                args += ["--renderer-id", "1"]
            record = await inspect(state, capsys, *args, code=4 if fault else 0)
            if fault is None:
                assert record["source"] == "electron" and record["targets"][0]["path"] == "document/button[1]"
                await inspect(state, capsys, *args)
                assert requests[0]["nonce"] != requests[1]["nonce"]
                assert set(requests[0]) == {"schema", "nonce", "window_id", "renderer_id"}
                assert requests[0]["schema"] == "footwork.renderer.observe/1"
            elif fault in {"opt_in", "unsafe_path", "peer", "unrelated_service", "wrong_window"}:
                assert not requests
            else:
                assert len(requests) == 1
    assert "observe" not in driver.calls  # no fallback to AX


_NODE = r"""
const {EventEmitter} = require('node:events');
const {serveSurface} = require(process.argv[1]);
const url = 'https://fixture.invalid/PRIVATE';
const contents = Object.assign(new EventEmitter(), {
    id: 11, mainFrame: {}, isDestroyed: () => false, isLoadingMainFrame: () => false, getURL: () => url,
    async executeJavaScriptInIsolatedWorld(world, scripts, gesture) {
        if (world !== 17423 || gesture || scripts.length !== 1 ||
            !scripts[0].code.startsWith('(' + '//' ) || !scripts[0].code.includes('inspectFootworkSurface'))
            throw Error('unexpected invocation');
        if (process.argv[3] === 'navigate') contents.emit('did-start-navigation');
        return {nodes: [{role:'dialog', parent:-1, bounds:[0,0,1,1]}], gaps:[]};
    }
});
const window = {webContents: contents, isDestroyed: () => false, isVisible: () => true};
const server = serveSurface({window, nativeWindowId: () => 42, expectedURL: url, socketPath: process.argv[2]});
server.on('listening', () => process.stdout.write('ready\n'));
process.stdin.once('data', () => { if (server.listening) server.close(); process.stdin.unref(); });
"""


@pytest.mark.parametrize("mode", ["observe", "navigate", "wrong_recipient"])
async def test_reference_electron_main_adapter_with_a_simulated_webcontents(desktop, capsys, mode):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node needed for the reference Electron main process fixture")
    state, driver = desktop
    with tempfile.TemporaryDirectory(dir="/tmp") as directory:
        path = Path(directory) / "observer.sock"
        adapter = Path(surface.__file__).with_name("surface_inspect_electron.cjs")
        process = await asyncio.create_subprocess_exec(
            node,
            "-e",
            _NODE,
            str(adapter),
            str(path),
            mode,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            assert await asyncio.wait_for(process.stdout.readline(), 5) == b"ready\n"
            state.pid = driver.window.pid = process.pid
            state.save()
            record = await inspect(
                state,
                capsys,
                "--electron-socket",
                str(path),
                "--renderer-id",
                "12" if mode == "wrong_recipient" else "11",
                code=0 if mode == "observe" else 4,
            )
            if mode == "observe":
                assert record["source"] == "electron" and record["targets"][0]["role"] == "dialog"
            else:
                assert record["code"] == "renderer_unavailable"
        finally:
            try:
                _, errors = await asyncio.wait_for(process.communicate(b"stop"), 3)
            except TimeoutError:
                process.kill()
                await process.wait()
                raise
            assert process.returncode == 0, errors


def test_agent_json_envelope_preserves_structured_result_and_refusal(desktop, capsys, monkeypatch):
    from jevdual import cli

    state, _ = desktop
    parser = cli.build_parser()
    sub = next(action for action in parser._actions if isinstance(action, argparse._SubParsersAction))
    # The integrating branch registers the parser in cli.py. Exercise that exact seam here too.
    if "inspect-surface" not in sub.choices:
        surface.add_parser(sub)
    monkeypatch.setattr(cli, "build_parser", lambda: parser)
    command = ["--json", "inspect-surface", "--session", str(state.path), "--role", "sheet"]
    assert cli.main(command) == 0
    response = json.loads(capsys.readouterr().out)
    assert response["data"]["targets"][0]["path"] == "window/sheet[1]"
    assert response["effect_verification"] == "not_asserted" and not response["output"]
    state.secret_names = ["PRIVATE"]
    state.save()
    assert cli.main(command) == 4
    response = json.loads(capsys.readouterr().out)
    assert response["error"]["code"] == "secret_withheld" and "PRIVATE" not in json.dumps(response)
