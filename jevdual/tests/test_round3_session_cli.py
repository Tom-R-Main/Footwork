"""Round 3 Track D regression tests: Session CLI, JSON error contract, refusal exit codes, and custody."""

from __future__ import annotations

import json
import os
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from jevdual import agent_cli, glide, point_drag
from jevdual import cli as fw_cli
from jevdual import session as fw_session
from jevdual.coordination import CoordinationError, Coordinator, app_resource
from jevdual.menu import Candidate, Menu
from jevdual.native import NativeMenu


def _make_nm(
    candidates: list[Candidate],
    *,
    snapshot_id: str = "snap-1",
    app_name: str = "DemoApp",
    pid: int = 100,
    window_id: int = 200,
    title: str = "Demo Window",
    page_text: str = "hello world",
    omitted: dict[str, Any] | None = None,
    elements_complete: bool = True,
    truncated: bool = False,
) -> NativeMenu:
    by_op: dict[str, tuple[Candidate, ...]] = {}
    for c in candidates:
        for op in c.operations:
            by_op[op] = (*by_op.get(op, ()), c)
    menu = Menu(
        url="app://DemoApp",
        title=title,
        page_text=page_text,
        candidates=tuple(candidates),
        by_operation=by_op,
        omitted=omitted or {},
    )
    return NativeMenu(
        menu,
        {},
        snapshot_id,
        pid,
        window_id,
        app_name,
        elements_complete,
        False,
        truncated,
    )


class _FakeDriver:
    async def shutdown(self) -> None:
        pass


def _init_session(
    tmp_path: Path,
    cands: list[Candidate],
    *,
    app: str = "DemoApp",
    pid: int = 100,
    window_id: int = 200,
    snapshot_id: str = "snap-1",
    posture: str = "background_only",
    mode: str = "native",
) -> Path:
    sess = tmp_path / "sess"
    sess.mkdir(parents=True, exist_ok=True)
    nm = _make_nm(cands, snapshot_id=snapshot_id, app_name=app, pid=pid, window_id=window_id)
    st = fw_session.SessionState(
        dir=str(sess),
        app=app,
        pid=pid,
        window_id=window_id,
        task="track d test",
        posture=posture,
        mode=mode,
    )
    st.remember(nm)
    st.save()
    return sess


# ── 1. Truthful refusal exit codes & structured --json error.code ────────────


@pytest.mark.parametrize(
    ("eff_kwargs", "expected_code"),
    [
        (
            {
                "effect": "refused",
                "dispatched": False,
                "error_code": "requires_foreground",
                "summary": "requires_foreground: action needs foreground posture",
            },
            "requires_foreground",
        ),
        (
            {
                "effect": "refused",
                "dispatched": False,
                "error_code": "background_unavailable",
                "summary": "Background delivery is not available for this control",
            },
            "background_unavailable",
        ),
        (
            # Even if a driver forgets dispatched=False on CUA #7664 "Not opened:", cmd_do must treat it as refused!
            {
                "effect": "refused",
                "dispatched": True,
                "error_code": None,
                "summary": 'Not opened: [14] AXPopUpButton "New page" is a web dropdown (<select>)',
            },
            "select_menu_would_raise_window",
        ),
        (
            {
                "effect": "refused",
                "dispatched": False,
                "error_code": "unsupported_operation",
                "summary": "unsupported_operation: scroll not available",
            },
            "unsupported_operation",
        ),
        (
            {
                "effect": "refused",
                "dispatched": False,
                "error_code": "stale_ref",
                "summary": "stale_ref: element identity drifted",
            },
            "stale_ref",
        ),
    ],
)
def test_json_do_pre_dispatch_driver_refusals_exit_4_with_structured_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    eff_kwargs: dict[str, Any],
    expected_code: str,
) -> None:
    cand = Candidate(id=14, role="combobox", label="New page", operations=("click",))
    sess = _init_session(tmp_path, [cand], snapshot_id="snap-14")
    nm = _make_nm([cand], snapshot_id="snap-14")

    class RefusingBridge:
        async def observe(self, *, screenshot_path: str | None = None) -> NativeMenu:
            return nm

        async def act(self, _nm: Any, _op: str, _cid: int, _text: str | None, **_kw: Any) -> Any:
            return SimpleNamespace(**eff_kwargs)

    async def fake_bind(_state: Any) -> tuple[Any, Any]:
        return _FakeDriver(), RefusingBridge()

    monkeypatch.setattr(fw_session, "bind", fake_bind)
    rc = fw_cli.main(["--json", "do", "click", "14", "--no-judge", "--settle", "0", "--session", str(sess)])
    assert rc == 4
    env = json.loads(capsys.readouterr().out)
    assert env["exit_code"] == 4
    assert env["command_completed"] is False
    assert env["error"] is not None
    assert env["error"]["code"] == expected_code
    assert env["error"]["message"]
    assert env["data"]["dispatched"] is False
    assert env["data"]["effect"] == "refused"


@pytest.mark.parametrize("code_name", ["stale_ref", "unsupported_operation"])
def test_stale_ref_and_unsupported_operation_exit_4_even_without_json(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    code_name: str,
) -> None:
    cand = Candidate(id=5, role="button", label="Go", operations=("click",))
    sess = _init_session(tmp_path, [cand], snapshot_id="snap-5")
    nm = _make_nm([cand], snapshot_id="snap-5")

    class RefusingBridge:
        async def observe(self, *, screenshot_path: str | None = None) -> NativeMenu:
            return nm

        async def act(self, _nm: Any, _op: str, _cid: int, _text: str | None, **_kw: Any) -> Any:
            return SimpleNamespace(
                effect="refused",
                dispatched=False,
                error_code=code_name,
                summary=f"{code_name}: refused before dispatch",
            )

    async def fake_bind(_state: Any) -> tuple[Any, Any]:
        return _FakeDriver(), RefusingBridge()

    monkeypatch.setattr(fw_session, "bind", fake_bind)
    rc = fw_cli.main(["do", "click", "5", "--no-judge", "--settle", "0", "--session", str(sess)])
    assert rc == 4
    captured = capsys.readouterr()
    assert code_name in captured.err


def test_do_navigate_on_native_returns_typed_v4_refusal_not_attribute_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    cand = Candidate(id=1, role="button", label="Reload", operations=("click",))
    sess = _init_session(tmp_path, [cand], app="Google Chrome", snapshot_id="snap-nav")

    class NativeOnlyBridge:
        # Deliberately no .navigate attribute, matching NativeBridge!
        async def observe(self, *, screenshot_path: str | None = None) -> NativeMenu:
            return _make_nm([cand], app_name="Google Chrome", snapshot_id="snap-nav")

    async def fake_bind(_state: Any) -> tuple[Any, Any]:
        return _FakeDriver(), NativeOnlyBridge()

    monkeypatch.setattr(fw_session, "bind", fake_bind)
    # 1) --json mode: exit=4, structured error.code == navigate_unsupported_on_native
    rc_json = fw_cli.main(
        ["--json", "do", "navigate", "https://www.notion.so", "--no-judge", "--session", str(sess)]
    )
    assert rc_json == 4
    env = json.loads(capsys.readouterr().out)
    assert env["exit_code"] == 4
    assert env["command_completed"] is False
    assert env["error"]["code"] == "navigate_unsupported_on_native"
    assert env["error"]["message"]
    assert env["error"].get("hint")
    assert env["data"]["dispatched"] is False

    # 2) Plain text mode: ALSO exit=4 (never AttributeError exit=7)
    rc_txt = fw_cli.main(["do", "navigate", "https://www.notion.so", "--no-judge", "--session", str(sess)])
    assert rc_txt == 4
    err = capsys.readouterr().err
    assert "navigate_unsupported_on_native" in err
    assert "AttributeError" not in err


@pytest.mark.parametrize(
    ("exit_code", "stderr", "stdout", "argv", "expected_code"),
    [
        (2, "TYPESAFE_API_KEY missing\n", "", ["done"], "missing_api_key"),
        (2, "not starting: 'Docker' is not running\n", "", ["start", "t", "--app", "Docker"], "app_not_running"),
        (
            2,
            "not starting: pid 61924 has no on-screen window\n",
            "",
            ["start", "t", "--pid", "61924"],
            "no_windows_for_pid",
        ),
        (3, "", "paused before dispatch: judgment_unavailable: missing key\n", ["do", "click", "1"], "judgment_unavailable"),
        (3, "", "paused before dispatch: keyword 'delete' on button 'Delete'\n", ["do", "click", "1"], "authorization_required"),
        (4, "'Label' matches 2 elements: [130] 'Label', [129] 'Label'\n", "", ["do", "click", "Label"], "target_ambiguous"),
        (4, "id 99 is not on the current observation; run `footwork look`\n", "", ["do", "click", "99"], "selector_not_found"),
        (5, "not completed: unresolved custody: pending input\n", "", ["done"], "unresolved_custody"),
        (6, "look: timed out after 1s; exact candidate label 'CPU' not observed\n", "", ["look", "--until", "CPU"], "observation_timeout"),
        (7, "stopped: CoordinationError: resources busy; inspect footwork control status\n", "", ["start", "t", "--app", "X"], "coordination_refused"),
        (7, "stopped: session_not_found: No initialized session\n", "", ["look"], "session_not_found"),
    ],
)
def test_all_nonzero_json_exits_populate_structured_error_and_redact_secrets(
    capsys: pytest.CaptureFixture[str],
    exit_code: int,
    stderr: str,
    stdout: str,
    argv: list[str],
    expected_code: str,
) -> None:
    def fake_legacy(_args: list[str]) -> int:
        if stdout:
            print(stdout, end="")
        if stderr:
            print(stderr, end="", file=sys.stderr)
        return exit_code

    rc = agent_cli.route(["--json", *argv], fake_legacy)
    assert rc == exit_code
    env = json.loads(capsys.readouterr().out)
    assert env["exit_code"] == exit_code
    assert env["command_completed"] is False
    assert env["error"] is not None
    assert env["error"]["code"] == expected_code
    assert env["error"]["message"]

    # Secret passed via --secret is redacted inside error.message too
    def leak_legacy(_args: list[str]) -> int:
        print("stopped: RuntimeError: failed with secret-xyz-999", file=sys.stderr)
        return 7

    rc_sec = agent_cli.route(["--json", "run", "--secret", "API=secret-xyz-999"], leak_legacy)
    assert rc_sec == 7
    raw = capsys.readouterr().out
    assert "secret-xyz-999" not in raw
    env_sec = json.loads(raw)
    assert env_sec["error"]["code"] == "RuntimeError"
    assert "[REDACTED]" in env_sec["error"]["message"]


# ── 2. Op-compatible label disambiguation, scroll <dir>, snapshot-id guard ───


def test_op_compatible_label_disambiguation_materialcraft_repro(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    textbox = Candidate(id=130, role="textbox", label="Label", operations=("click", "type", "append"))
    static = Candidate(id=129, role="statictext", label="Label", operations=("click",))
    nm = _make_nm([textbox, static], app_name="MaterialCraft", snapshot_id="snap-mc")

    # 1) Direct resolve_label with op="type" disambiguates to [130] textbox!
    rid, why = fw_session.resolve_label(nm, "Label", op="type")
    assert rid == 130 and why == ""

    # 2) With op="click" both are click-compatible -> still refuses as ambiguous!
    rid_click, why_click = fw_session.resolve_label(nm, "Label", op="click")
    assert rid_click is None and "matches 2 elements" in why_click

    # 3) End-to-end CLI `do type "Label" "fw_probe_mat"` dispatches to [130]!
    sess = _init_session(tmp_path, [textbox, static], app="MaterialCraft", snapshot_id="snap-mc")
    calls: list[tuple[str, int, str | None]] = []
    after_textbox = Candidate(
        id=130, role="textbox", label="Label", value="fw_probe_mat", operations=("click", "type", "append")
    )

    class McBridge:
        def __init__(self) -> None:
            self.n = 0

        async def observe(self, *, screenshot_path: str | None = None) -> NativeMenu:
            self.n += 1
            if self.n == 1:
                return nm
            return _make_nm([after_textbox, static], app_name="MaterialCraft", snapshot_id="snap-mc-2")

        async def act(self, _nm: Any, op: str, cid: int, text: str | None, **_kw: Any) -> Any:
            calls.append((op, cid, text))
            return SimpleNamespace(effect="confirmed", dispatched=True, error_code=None, summary="typed")

    async def fake_bind(_state: Any) -> tuple[Any, Any]:
        return _FakeDriver(), McBridge()

    monkeypatch.setattr(fw_session, "bind", fake_bind)
    rc = fw_cli.main(
        ["--json", "do", "type", "Label", "fw_probe_mat", "--no-judge", "--settle", "0", "--session", str(sess)]
    )
    assert rc == 0
    assert calls == [("type", 130, "fw_probe_mat")]
    env = json.loads(capsys.readouterr().out)
    assert env["exit_code"] == 0 and env["error"] is None


def test_do_scroll_direction_never_matches_download_label(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # 1) parse_do recognizes directions without turning them into labels
    assert fw_session.parse_do(["scroll", "down"]) == ("scroll", None, "down", (), ())
    assert fw_session.parse_do(["scroll", "UP"]) == ("scroll", None, "up", (), ())
    assert fw_session.parse_do(["scroll", "left", "39"]) == ("scroll", 39, "left", (), ())
    assert fw_session.parse_do(["scroll", "39", "right"]) == ("scroll", 39, "right", (), ())
    assert fw_session.parse_do(["scroll", "39"]) == ("scroll", 39, None, (), ())

    # 2) With a "Download CSV" button AND a scrollable list, `do scroll down` scrolls [39], never "Download CSV"
    dl_btn = Candidate(id=10, role="button", label="Download CSV", operations=("click",))
    scroll_list = Candidate(id=39, role="scrollable", label="Results", operations=("scroll",))
    sess = _init_session(tmp_path, [dl_btn, scroll_list], snapshot_id="snap-scr")
    calls: list[tuple[str, int, str | None]] = []

    class ScrollBridge:
        async def observe(self, *, screenshot_path: str | None = None) -> NativeMenu:
            return _make_nm([dl_btn, scroll_list], snapshot_id="snap-scr")

        async def act(self, _nm: Any, op: str, cid: int, text: str | None, **_kw: Any) -> Any:
            calls.append((op, cid, text))
            return SimpleNamespace(effect="confirmed", dispatched=True, error_code=None, summary="scrolled")

    async def fake_bind(_state: Any) -> tuple[Any, Any]:
        return _FakeDriver(), ScrollBridge()

    monkeypatch.setattr(fw_session, "bind", fake_bind)
    rc = fw_cli.main(["do", "scroll", "down", "--no-judge", "--settle", "0", "--session", str(sess)])
    assert rc == 0
    assert calls == [("scroll", 39, "down")]
    capsys.readouterr()

    # 3) With ONLY "Download CSV" and zero scrollable containers, `do scroll down` refuses cleanly (never hits id 10!)
    sess2 = _init_session(tmp_path / "no_scroll", [dl_btn], snapshot_id="snap-noscr")
    calls.clear()

    class NoScrollBridge:
        async def observe(self, *, screenshot_path: str | None = None) -> NativeMenu:
            return _make_nm([dl_btn], snapshot_id="snap-noscr")

        async def act(self, _nm: Any, op: str, cid: int, text: str | None, **_kw: Any) -> Any:
            calls.append((op, cid, text))
            return SimpleNamespace(effect="confirmed", dispatched=True, error_code=None, summary="unexpected")

    async def fake_bind2(_state: Any) -> tuple[Any, Any]:
        return _FakeDriver(), NoScrollBridge()

    monkeypatch.setattr(fw_session, "bind", fake_bind2)
    rc2 = fw_cli.main(["--json", "do", "scroll", "down", "--no-judge", "--settle", "0", "--session", str(sess2)])
    assert rc2 == 4
    assert calls == []
    env2 = json.loads(capsys.readouterr().out)
    assert env2["error"]["code"] == "selector_not_found"
    assert "Download" not in env2["diagnostics"]


def test_look_emits_snapshot_id_and_do_snapshot_id_guard_refuses_stale_ref(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    btn = Candidate(id=1, role="button", label="Refresh", operations=("click",))
    sess = _init_session(tmp_path, [btn], snapshot_id="snap-initial")
    dispatched_calls: list[int] = []
    bind_calls = 0

    class SnapBridge:
        async def observe(self, *, screenshot_path: str | None = None) -> NativeMenu:
            return _make_nm([btn], snapshot_id="snap-live-1")

        async def act(self, _nm: Any, _op: str, cid: int, _text: str | None, **_kw: Any) -> Any:
            dispatched_calls.append(cid)
            return SimpleNamespace(effect="confirmed", dispatched=True, error_code=None, summary="ok")

    async def fake_bind(_state: Any) -> tuple[Any, Any]:
        nonlocal bind_calls
        bind_calls += 1
        return _FakeDriver(), SnapBridge()

    monkeypatch.setattr(fw_session, "bind", fake_bind)

    # 1) look --json emits snapshot_id
    rc_look = fw_cli.main(["--json", "look", "--session", str(sess)])
    assert rc_look == 0
    look_env = json.loads(capsys.readouterr().out)
    assert look_env["data"]["snapshot_id"] == "snap-live-1"
    assert fw_session.SessionState.load(sess).last_snapshot == "snap-live-1"

    # 2) Mismatched --snapshot-id refuses BEFORE bind() and dispatch with exit=4 stale_ref
    bind_before = bind_calls
    rc_stale = fw_cli.main(
        [
            "--json",
            "do",
            "click",
            "1",
            "--snapshot-id",
            "snap-old-0",
            "--no-judge",
            "--settle",
            "0",
            "--session",
            str(sess),
        ]
    )
    assert rc_stale == 4
    assert bind_calls == bind_before
    assert dispatched_calls == []
    stale_env = json.loads(capsys.readouterr().out)
    assert stale_env["error"]["code"] == "stale_ref"
    assert stale_env["data"]["dispatched"] is False
    assert stale_env["data"]["expected_snapshot_id"] == "snap-old-0"
    assert stale_env["data"]["current_snapshot_id"] == "snap-live-1"

    # 3) Matching --snapshot-id proceeds cleanly
    rc_ok = fw_cli.main(
        [
            "--json",
            "do",
            "click",
            "1",
            "--snapshot-id",
            "snap-live-1",
            "--no-judge",
            "--settle",
            "0",
            "--session",
            str(sess),
        ]
    )
    assert rc_ok == 0
    assert dispatched_calls == [1]
    capsys.readouterr()

    # 4) schema do documents --snapshot-id
    rc_sch = fw_cli.main(["schema", "do"])
    assert rc_sch == 0
    sch = json.loads(capsys.readouterr().out)
    assert any(opt["name"] == "snapshot_id" and "--snapshot-id" in opt["flags"] for opt in sch["arguments"])


# ── 3. cmd_menu --menu-bar, --pid inference, done --no-judge, read JSON, 0-win ─


def test_cmd_menu_menu_bar_independent_of_window_body_truncation(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from jevdual import ax, effectors, native

    class FakeBridge:
        def __init__(self, *_a: Any, **_k: Any) -> None:
            pass

        async def observe(self, *, include_menu_bar: bool = False) -> NativeMenu:
            assert include_menu_bar is True
            # Reproduce Activity Monitor: 0 window-body candidates due to AXOutline cap truncation
            return _make_nm(
                [],
                app_name="Activity Monitor",
                pid=47347,
                window_id=40853,
                title="Activity Monitor (All Processes)",
                omitted={"elements_incomplete": True, "truncated": True},
                elements_complete=False,
                truncated=True,
            )

    async def fake_find_window(_drv: Any, app_name: str, **_kw: Any) -> tuple[int, int, str]:
        assert app_name == "Activity Monitor"
        return 47347, 40853, "Activity Monitor (All Processes)"

    monkeypatch.setattr(effectors, "desktop_effector", lambda: _FakeDriver())
    monkeypatch.setattr(native, "find_window", fake_find_window)
    monkeypatch.setattr(native, "NativeBridge", FakeBridge)
    monkeypatch.setattr(
        ax,
        "menu_paths",
        lambda pid: ["View > All Processes", "View > My Processes", "Window > CPU History"] if pid == 47347 else [],
    )

    rc = fw_cli.main(["--json", "menu", "--app", "Activity Monitor", "--menu-bar"])
    assert rc == 0
    env = json.loads(capsys.readouterr().out)
    assert env["error"] is None
    assert env["data"]["menu_bar"] == ["View > All Processes", "View > My Processes", "Window > CPU History"]
    assert "menu bar (3 items):" in env["output"]
    assert "View > All Processes" in env["output"]


def test_start_pid_without_app_infers_app_name_and_explicit_mismatch_still_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from jevdual import effectors, native

    nm = _make_nm(
        [Candidate(id=1, role="tab", label="CPU", operations=("click",))],
        app_name="Activity Monitor",
        pid=47347,
        window_id=40853,
        title="Activity Monitor",
        snapshot_id="snap-am",
    )

    class PidBridge:
        async def observe(self, *, screenshot_path: str | None = None) -> NativeMenu:
            return nm

    async def fake_find_for_pid(_drv: Any, pid: int, **_kw: Any) -> tuple[int, str]:
        assert pid == 47347
        return 40853, "Activity Monitor"

    monkeypatch.setattr(effectors, "require_available", lambda _kind: None)
    monkeypatch.setattr(effectors, "desktop_effector", lambda: _FakeDriver())
    monkeypatch.setattr(native, "require_accessibility", lambda: None)
    monkeypatch.setattr(native, "find_window_for_pid", fake_find_for_pid)
    monkeypatch.setattr(fw_session, "_native_bridge", lambda *_a, **_k: PidBridge())

    # 1) Plain `start --pid 47347 --window-id 40853` omitting --app infers "Activity Monitor"
    sess1 = tmp_path / "am1"
    rc1 = fw_cli.main(["start", "Inspect CPU", "--pid", "47347", "--window-id", "40853", "--session", str(sess1)])
    assert rc1 == 0, capsys.readouterr()
    out1 = capsys.readouterr().out
    assert "bound Activity Monitor window 40853" in out1
    assert fw_session.SessionState.load(sess1).app == "Activity Monitor"

    # 2) `desktop start --pid 47347 --window-id 40853` omitting --app ALSO works
    sess2 = tmp_path / "am2"
    rc2 = fw_cli.main(
        ["desktop", "start", "Inspect CPU", "--pid", "47347", "--window-id", "40853", "--session", str(sess2)]
    )
    assert rc2 == 0
    assert fw_session.SessionState.load(sess2).app == "Activity Monitor"
    capsys.readouterr()

    # 3) Explicit wrong `--app "Google Chrome"` with `--pid 47347` STILL fails!
    sess3 = tmp_path / "am3"
    rc3 = fw_cli.main(
        [
            "--json",
            "start",
            "Inspect CPU",
            "--app",
            "Google Chrome",
            "--pid",
            "47347",
            "--window-id",
            "40853",
            "--session",
            str(sess3),
        ]
    )
    assert rc3 == 2
    env3 = json.loads(capsys.readouterr().out)
    assert "does not match the requested app and PID" in env3["diagnostics"]
    assert not (sess3 / "session.json").exists()


def test_done_no_judge_closes_offline_without_claiming_verification(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    import jevdual.keys

    monkeypatch.setattr(jevdual.keys, "load_keys", lambda *a, **k: {})
    cand = Candidate(id=1, role="button", label="OK", operations=("click",))
    sess = _init_session(tmp_path, [cand])

    # 1) Default `done` WITHOUT --no-judge still requires TYPESAFE_API_KEY
    rc_default = fw_cli.main(["--json", "done", "Finished", "--session", str(sess)])
    assert rc_default == 2
    env_def = json.loads(capsys.readouterr().out)
    assert env_def["error"]["code"] == "missing_api_key"
    assert fw_session.SessionState.load(sess).status == "open"

    # 2) `done --no-judge` STILL refuses unresolved pending input (custody invariant preserved!)
    st_pending = fw_session.SessionState.load(sess)
    st_pending.pending = {"line": "click(OK)", "dispatched": True, "driver_effect": "unverifiable"}
    st_pending.save()
    rc_pending = fw_cli.main(["--json", "done", "Finished", "--no-judge", "--session", str(sess)])
    assert rc_pending == 5
    env_pend = json.loads(capsys.readouterr().out)
    assert env_pend["error"]["code"] == "unresolved_custody"
    assert fw_session.SessionState.load(sess).status == "open"

    # Clear pending action, now `done --no-judge` closes cleanly offline
    st_clean = fw_session.SessionState.load(sess)
    st_clean.pending = None
    st_clean.save()
    rc_ok = fw_cli.main(["--json", "done", "Finished offline", "--no-judge", "--session", str(sess)])
    assert rc_ok == 0
    env_ok = json.loads(capsys.readouterr().out)
    assert env_ok["error"] is None
    assert env_ok["effect_verification"] == "not_asserted"
    assert env_ok["data"]["status"] == "done"
    assert env_ok["data"]["judge_skipped"] is True
    assert env_ok["data"]["effect_verification"] == "not_asserted"
    assert env_ok["data"]["answer"] == "Finished offline"
    assert fw_session.SessionState.load(sess).status == "done"
    records = [json.loads(line) for line in (sess / "session.jsonl").read_text().splitlines()]
    done_rec = next(r for r in records if r["kind"] == "done")
    assert done_rec["judge_skipped"] is True
    assert done_rec["effect_verification"] == "not_asserted"
    assert done_rec["band"] == "not_judged"

    # 3) schema done documents --no-judge
    rc_sch = fw_cli.main(["schema", "done"])
    assert rc_sch == 0
    sch = json.loads(capsys.readouterr().out)
    assert any(opt["name"] == "no_judge" and "--no-judge" in opt["flags"] for opt in sch["arguments"])


def test_cmd_read_json_populates_structured_data_alongside_output(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    field = Candidate(id=7, role="textbox", label="Total", value="$42.00", operations=("type",))
    sess = _init_session(tmp_path, [field])
    nm = _make_nm([field], snapshot_id="snap-read")

    class ReadBridge:
        async def observe(self, *, screenshot_path: str | None = None) -> NativeMenu:
            return nm

    async def fake_bind(_state: Any) -> tuple[Any, Any]:
        return _FakeDriver(), ReadBridge()

    monkeypatch.setattr(fw_session, "bind", fake_bind)
    rc = fw_cli.main(["--json", "read", "7", "--as", "price", "--session", str(sess)])
    assert rc == 0
    env = json.loads(capsys.readouterr().out)
    assert env["error"] is None
    assert "carried" in env["output"]
    assert env["data"] is not None
    assert env["data"]["alias"] == "price"
    assert env["data"]["value"] == "$42.00"
    assert env["data"]["element_id"] == 7


def test_start_zero_window_helper_includes_sibling_windowed_app_hint(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from jevdual import effectors, native

    class DockerFakeDriver:
        async def list_apps(self, _inp: Any) -> Any:
            return SimpleNamespace(
                apps=[
                    SimpleNamespace(name="Docker", pid=61924, running=True),
                    SimpleNamespace(name="Docker Desktop", pid=61958, running=True),
                    SimpleNamespace(name="Finder", pid=500, running=True),
                ]
            )

        async def list_windows(self, _inp: Any) -> Any:
            return SimpleNamespace(
                windows=[
                    SimpleNamespace(pid=61958, window_id=2879, title="Docker Desktop"),
                    SimpleNamespace(pid=500, window_id=10, title="Finder"),
                ]
            )

        async def shutdown(self) -> None:
            pass

    async def fake_find_window(_drv: Any, app_name: str, **_kw: Any) -> tuple[int, int, str]:
        raise LookupError(f"{app_name!r} (pid 61924) has no on-screen window")

    import psutil

    def _fake_proc(pid: int) -> Any:
        exe = (
            "/Applications/Docker.app/Contents/MacOS/Docker"
            if pid == 61924
            else "/Applications/Docker.app/Contents/MacOS/Docker Desktop.app/Contents/MacOS/Docker Desktop"
            if pid == 61958
            else "/System/Library/CoreServices/Finder.app/Contents/MacOS/Finder"
        )
        return SimpleNamespace(exe=lambda: exe)

    monkeypatch.setattr(psutil, "Process", _fake_proc)
    monkeypatch.setattr(effectors, "require_available", lambda _kind: None)
    monkeypatch.setattr(effectors, "desktop_effector", lambda: DockerFakeDriver())
    monkeypatch.setattr(native, "require_accessibility", lambda: None)
    monkeypatch.setattr(native, "find_window", fake_find_window)

    sess = tmp_path / "docker"
    rc = fw_cli.main(["--json", "start", "Inspect containers", "--app", "Docker", "--session", str(sess)])
    assert rc == 2
    env = json.loads(capsys.readouterr().out)
    assert env["error"]["code"] == "no_on_screen_window"
    assert "Docker Desktop" in env["diagnostics"]
    assert "61958" in env["diagnostics"]
    assert "Docker Desktop" in env["error"]["message"]


# ── 4. Stale-reservation liveness & --session reuse in glide / drag-points ───


async def test_coordination_records_owner_pid_migrates_legacy_db_and_reports_liveness(
    tmp_path: Path,
) -> None:
    # 1) Create a legacy 5-column SQLite registry (without owner_pid) and verify clean migration
    legacy_path = tmp_path / "legacy.sqlite"
    conn = sqlite3.connect(legacy_path)
    conn.execute(
        "CREATE TABLE reservations (token TEXT PRIMARY KEY, owner TEXT NOT NULL, "
        "desktop TEXT NOT NULL, resources TEXT NOT NULL, state TEXT NOT NULL)"
    )
    conn.execute(
        "INSERT INTO reservations VALUES (?,?,?,?,?)",
        ("legacy-tok", "/tmp/old-shoot", "console", json.dumps(["desktop"]), "active"),
    )
    conn.commit()
    conn.close()

    store = Coordinator(legacy_path)
    legacy_row = next(r for r in store.status()["reservations"] if r["token"] == "legacy-tok")
    assert legacy_row["owner_pid"] is None
    assert legacy_row["owner_alive"] is None
    assert legacy_row["creator_alive"] is None

    # 2) Default reserve() stores owner_pid=None (owner_alive=None) so short-lived CLI sessions
    #    are never falsely called dead; explicit durable owner_pid reports live liveness.
    fresh_store = Coordinator(tmp_path / "fresh.sqlite")
    async with fresh_store.claim("owner-session", ["desktop", "app/demo"]) as claim_sess:
        sess_token = fresh_store.reserve(claim_sess, claim_sess.resources)
    sess_row = next(r for r in fresh_store.status()["reservations"] if r["token"] == sess_token)
    assert sess_row["owner_pid"] is None
    assert sess_row["owner_alive"] is None
    with pytest.raises(CoordinationError) as sess_exc:
        async with fresh_store.claim("other", ["desktop"], timeout=0.0):
            pytest.fail("active session reservation must block")
    assert "no longer running" not in str(sess_exc.value)
    fresh_store.revoke(sess_token)

    async with fresh_store.claim("owner-live", ["desktop", "app/demo"]) as claim:
        token = fresh_store.reserve(claim, claim.resources, owner_pid=os.getpid())
    row = next(r for r in fresh_store.status()["reservations"] if r["token"] == token)
    assert row["owner_pid"] == os.getpid()
    assert row["owner_alive"] is True
    assert row["creator_alive"] is True

    # 3) Explicit durable holder PID that died -> owner_alive == False, STILL fail-closed (never auto-revoked!),
    #    and refusal message gives actionable control status + control yield <token> hint!
    with fresh_store.db() as db:
        db.execute("UPDATE reservations SET owner_pid=? WHERE token=?", (999_999_999, token))
    stale_row = next(r for r in fresh_store.status()["reservations"] if r["token"] == token)
    assert stale_row["owner_alive"] is False
    assert stale_row["state"] == "active"

    with pytest.raises(CoordinationError) as exc_info:
        async with fresh_store.claim("other", ["desktop"], timeout=0.0):
            pytest.fail("stale reservation must stay fail-closed and never auto-revoke")
    msg = str(exc_info.value)
    assert "busy" in msg
    assert "footwork control status" in msg
    assert f"footwork control yield {token}" in msg
    assert "no longer running" in msg
    # Confirm reservation is still active until explicit yield
    assert next(r for r in fresh_store.status()["reservations"] if r["token"] == token)["state"] == "active"


async def test_glide_and_drag_points_session_reuse_reservation_without_leaking_claims(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from jevdual import drag as d

    registry = Coordinator(tmp_path / "coord.sqlite")
    monkeypatch.setattr("jevdual.coordination.Coordinator", lambda path=None: Coordinator(path or registry.path))

    sess = tmp_path / "mc-filmed"
    sess.mkdir()
    owner = str(sess.resolve())
    resources = ["desktop", app_resource("MaterialCraft")]
    async with registry.claim(owner, resources) as initial:
        token = registry.reserve(initial, resources)
    fw_session.SessionState(
        dir=owner,
        app="MaterialCraft",
        pid=64766,
        window_id=74419,
        task="film",
        posture="exclusive_desktop",
        coordination_token=token,
    ).save()

    class FakePoster:
        def __init__(self) -> None:
            self.pos = (200.0, 200.0)
            self.down_state = False

        def left_button_down(self) -> bool:
            return self.down_state

        def location(self) -> tuple[float, float]:
            return self.pos

        def foreign_input(self) -> None:
            return None

        def move(self, x: float, y: float) -> None:
            self.pos = (x, y)

        def down(self, x: float, y: float) -> None:
            self.pos = (x, y)
            self.down_state = True

        def drag(self, x: float, y: float) -> None:
            self.pos = (x, y)

        def up(self, x: float, y: float) -> None:
            self.pos = (x, y)
            self.down_state = False

        def escape(self) -> None:
            pass

    class FastClock:
        def __init__(self) -> None:
            self.t = 0.0

        def now(self) -> float:
            return self.t

        def sleep_until(self, target: float) -> None:
            self.t = max(self.t, target)

    monkeypatch.setattr(point_drag, "display_bounds", lambda: [(0.0, 0.0, 1512.0, 982.0)])
    monkeypatch.setattr(point_drag, "app_at", lambda _pt: "MaterialCraft")
    monkeypatch.setattr(d, "default_poster", lambda: FakePoster())
    monkeypatch.setattr(d, "MonotonicClock", lambda: FastClock())

    # 1) Without --session, glide and drag-points self-block with desktop_busy
    rc_gl_busy = await glide.cmd_glide(
        glide.arguments("300", "300", "--mode", "exclusive_desktop", "--app", "MaterialCraft", "--dwell", "0")
    )
    assert rc_gl_busy == point_drag.EXIT_REFUSED
    assert json.loads(capsys.readouterr().out)["code"] == "desktop_busy"

    rc_dp_busy = await point_drag.cmd_drag_points(
        point_drag.arguments("200", "200", "320", "320", "--mode", "exclusive_desktop", "--app", "MaterialCraft")
    )
    assert rc_dp_busy == point_drag.EXIT_REFUSED
    assert json.loads(capsys.readouterr().out)["code"] == "desktop_busy"

    # 2) With --session, glide reuses the session's reservation (and infers --app when omitted!)
    rc_gl_ok = await glide.cmd_glide(
        glide.arguments("300", "300", "--mode", "exclusive_desktop", "--session", str(sess), "--dwell", "0")
    )
    assert rc_gl_ok == 0
    gl_report = json.loads(capsys.readouterr().out)
    assert gl_report["outcome"] == "arrived"
    assert gl_report["session"] == owner
    assert gl_report["reservation"] == token
    assert registry.status()["requests"] == []

    # 3) With --session, drag-points ALSO reuses the session's reservation cleanly
    rc_dp_ok = await point_drag.cmd_drag_points(
        point_drag.arguments(
            "200", "200", "320", "320", "--mode", "exclusive_desktop", "--session", str(sess), "--app", "MaterialCraft"
        )
    )
    assert rc_dp_ok == 0
    dp_report = json.loads(capsys.readouterr().out)
    assert dp_report["outcome"] == "dropped"
    assert dp_report["session"] == owner
    assert dp_report["reservation"] == token
    assert registry.status()["requests"] == []

    # 4) After yielding the reservation, control status has zero active reservations and --session fails closed
    registry.revoke(token)
    assert [r for r in registry.status()["reservations"] if r["state"] == "active"] == []
    assert registry.status()["requests"] == []

    rc_revoked = await glide.cmd_glide(
        glide.arguments("300", "300", "--mode", "exclusive_desktop", "--session", str(sess), "--dwell", "0")
    )
    assert rc_revoked == point_drag.EXIT_REFUSED
    revoked_report = json.loads(capsys.readouterr().out)
    assert revoked_report["code"] == "reservation_unavailable"
    assert revoked_report["claimed"] == []


# ---------------------------------------------------------------------------
# 6. Round 3 remediation regressions (#1, #9, #11, #12, #13)
# ---------------------------------------------------------------------------


def _run_json_cli(capsys: pytest.CaptureFixture[str], argv: list[str]) -> tuple[int, dict[str, Any]]:
    rc = fw_cli.main(["--json", *argv])
    raw = capsys.readouterr().out
    return rc, json.loads(raw)


def test_r3_remediation_browser_snapshot_id_rebind_and_absent_id_refused_before_dispatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """#1: Browser numeric ID whose backend_node_id shifts (11 -> 22) or is absent from selected
    snapshot refuses BEFORE dispatch with exit=4, stale_ref, dispatched=False."""
    from jevdual import browser_driver as bd

    sess = tmp_path / "browser-rebind"
    sess.mkdir()
    nm1 = bd.menu_from_semantic({
        "status": "ok",
        "page": {"url": "https://app.invalid", "title": "App"},
        "snapshot": {"id": "snap-1", "complete": True},
        "refs": [{"ref": "snap-1:1", "role": "button", "name": "Open", "backend_node_id": 11, "actions": ["click"]}],
    })
    nm2_rebound = bd.menu_from_semantic({
        "status": "ok",
        "page": {"url": "https://app.invalid", "title": "App"},
        "snapshot": {"id": "snap-2", "complete": True},
        "refs": [
            {"ref": "snap-2:1", "role": "button", "name": "Open", "backend_node_id": 22, "actions": ["click"]},
            {"ref": "snap-2:2", "role": "button", "name": "Extra", "backend_node_id": 33, "actions": ["click"]},
        ],
    })
    st = fw_session.SessionState(
        dir=str(sess),
        app="Google Chrome (footwork)",
        pid=42,
        window_id=7,
        task="test browser rebinding",
        mode="browser",
        posture="background_only",
        browser_target={"target": "t1"},
    )
    st.remember(nm1)
    st.save()

    dispatched_calls: list[Any] = []

    class FakeBrowserBridge:
        async def observe(self, **_kw):
            return nm2_rebound

        async def act(self, *a, **kw):
            dispatched_calls.append((a, kw))
            raise AssertionError("rebound/absent browser numeric ID must never dispatch")

    async def fake_bind(_state):
        return _FakeDriver(), FakeBrowserBridge()

    monkeypatch.setattr(fw_session, "bind", fake_bind)

    # (a) Same numeric ID 1, same label 'Open', DIFFERENT backend_node_id (11 -> 22) -> stale_ref, exit=4
    rc1, env1 = _run_json_cli(
        capsys, ["do", "--no-judge", "--snapshot-id", "snap-1", "click", "1", "--session", str(sess)]
    )
    assert rc1 == 4
    assert env1["error"]["code"] == "stale_ref"
    assert env1["data"]["dispatched"] is False
    assert dispatched_calls == []

    # (b) Numeric ID 2 absent from selected snapshot snap-1 -> stale_ref, exit=4
    st.remember(nm1)
    st.save()
    rc2, env2 = _run_json_cli(
        capsys, ["do", "--no-judge", "--snapshot-id", "snap-1", "click", "2", "--session", str(sess)]
    )
    assert rc2 == 4
    assert env2["error"]["code"] == "stale_ref"
    assert env2["data"]["dispatched"] is False
    assert dispatched_calls == []


@pytest.mark.asyncio
async def test_r3_remediation_pointer_session_refuses_borrowing_reservation_for_other_app(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """#9: glide / drag-points with --session cannot borrow a reservation belonging to another app."""
    from jevdual import drag as d

    registry = Coordinator()
    monkeypatch.setattr(point_drag, "display_bounds", lambda: [(0.0, 0.0, 1512.0, 982.0)])
    monkeypatch.setattr(point_drag, "app_at", lambda _pt: "TextEdit")
    monkeypatch.setattr(d, "default_poster", lambda: (_ for _ in ()).throw(AssertionError("must refuse before poster")))

    sess = tmp_path / "app-a-session"
    sess.mkdir()
    owner = str(sess.resolve())
    async with registry.claim(owner, [app_resource("MaterialCraft"), "desktop"]) as initial:
        token = registry.reserve(initial, [app_resource("MaterialCraft"), "desktop"])
    st = fw_session.SessionState(
        dir=owner, app="MaterialCraft", pid=77, window_id=101, task="session A",
        mode="native", posture="exclusive_desktop", coordination_token=token,
    )
    st.save()

    # 1) Mismatched --app B against session for app A -> session_app_mismatch (0 pointer motion)
    rc_gl = await glide.cmd_glide(
        glide.arguments("300", "300", "--mode", "exclusive_desktop", "--session", str(sess), "--app", "TextEdit", "--dwell", "0")
    )
    assert rc_gl == point_drag.EXIT_REFUSED
    rep_gl = json.loads(capsys.readouterr().out)
    assert rep_gl["code"] == "session_app_mismatch" and rep_gl["claimed"] == []

    rc_dp = await point_drag.cmd_drag_points(
        point_drag.arguments("200", "200", "320", "320", "--mode", "exclusive_desktop", "--session", str(sess), "--app", "TextEdit")
    )
    assert rc_dp == point_drag.EXIT_REFUSED
    rep_dp = json.loads(capsys.readouterr().out)
    assert rep_dp["code"] == "session_app_mismatch" and rep_dp["claimed"] == []
    registry.revoke(token)

    # 2) Desktop-only reservation (missing app scope) -> reservation_scope_mismatch
    sess2 = tmp_path / "desktop-only-session"
    sess2.mkdir()
    owner2 = str(sess2.resolve())
    async with registry.claim(owner2, ["desktop"]) as initial2:
        token2 = registry.reserve(initial2, ["desktop"])
    st2 = fw_session.SessionState(
        dir=owner2, app="TextEdit", pid=88, window_id=202, task="desktop only",
        mode="native", posture="exclusive_desktop", coordination_token=token2,
    )
    st2.save()
    rc_scope = await glide.cmd_glide(
        glide.arguments("300", "300", "--mode", "exclusive_desktop", "--session", str(sess2), "--app", "TextEdit", "--dwell", "0")
    )
    assert rc_scope == point_drag.EXIT_REFUSED
    rep_scope = json.loads(capsys.readouterr().out)
    assert rep_scope["code"] == "reservation_scope_mismatch" and rep_scope["claimed"] == []
    registry.revoke(token2)

    # 3) R3P5 #5: Window-scoped reservation (app/textedit/window/88/202) does NOT cover whole-app --app TextEdit!
    sess3 = tmp_path / "window-scoped-session"
    sess3.mkdir()
    owner3 = str(sess3.resolve())
    win_res = [app_resource("TextEdit", window="88/202"), "desktop"]
    async with registry.claim(owner3, win_res) as initial3:
        token3 = registry.reserve(initial3, win_res)
    st3 = fw_session.SessionState(
        dir=owner3, app="TextEdit", pid=88, window_id=202, task="window only",
        mode="native", posture="exclusive_desktop", coordination_token=token3,
    )
    st3.save()
    rc_win = await glide.cmd_glide(
        glide.arguments("300", "300", "--mode", "exclusive_desktop", "--session", str(sess3), "--app", "TextEdit", "--dwell", "0")
    )
    assert rc_win == point_drag.EXIT_REFUSED
    rep_win = json.loads(capsys.readouterr().out)
    assert rep_win["code"] == "reservation_scope_mismatch" and rep_win["claimed"] == []
    registry.revoke(token3)


def test_r3_remediation_secret_scrubbing_in_done_no_judge_and_json_escaped_newlines(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """#11: done --no-judge scrubs secrets before persisting/outputting, and JSON-escaped newline
    secrets in --secret are redacted before truncation and JSON serialization."""
    secret_val = "s3cr3t_line1\ns3cr3t_line2"
    monkeypatch.setenv("FOOTWORK_SECRET_TOK", secret_val)

    # (a) done --no-judge scrubs session secret from journal AND JSON data
    sess = _init_session(tmp_path / "secret-done", [Candidate(id=1, label="OK", role="button", operations=("click",))])
    st = fw_session.SessionState.load(sess)
    st.secret_names = ["TOK"]
    st.save()

    rc, env = _run_json_cli(capsys, ["done", "--no-judge", f"answer={secret_val}", "--session", str(sess)])
    assert rc == 0
    raw_env = json.dumps(env)
    assert "s3cr3t_line1" not in raw_env and "s3cr3t_line2" not in raw_env
    assert "{secret}" in env["data"]["answer"]
    journal_text = (sess / "session.jsonl").read_text()
    assert "s3cr3t_line1" not in journal_text and "s3cr3t_line2" not in journal_text

    # (b) --secret containing \n and non-ASCII is scrubbed under BOTH ensure_ascii=False and True,
    #     and redacted BEFORE [:300] truncation
    unicode_secret = "tök_α\n🚀_end"

    def fake_legacy(argv: list[str]) -> int:
        print(
            json.dumps(
                {
                    "reason": "x" * 290 + secret_val,
                    "nested": [secret_val, unicode_secret, json.dumps(unicode_secret, ensure_ascii=True)[1:-1]],
                },
                ensure_ascii=False,
            )
        )
        return 4

    rc2 = agent_cli.route(
        ["--json", "run", "--secret", f"TOK={secret_val}", "--secret", f"UNI={unicode_secret}"],
        fake_legacy,
    )
    assert rc2 == 4
    raw_out = capsys.readouterr().out
    assert "s3cr3t_line1" not in raw_out and "s3cr3t_line2" not in raw_out
    assert "tök_α" not in raw_out and "🚀_end" not in raw_out and "\\u03b1" not in raw_out
    parsed = json.loads(raw_out)
    assert "[REDACTED]" in parsed["data"]["nested"][0]
    assert "[REDACTED]" in parsed["data"]["nested"][1]
    assert "[REDACTED]" in parsed["data"]["nested"][2]
    assert "[REDACTED]" in parsed["error"]["message"]

    # (c) Devin #1: centralized representation-aware scrubbing in _safe_operation_value,
    #     _scrub_or_withhold, and done --no-judge for escaped \n, \u00e9, and dict keys!
    pw_nl = "line1\nline2"
    pw_uni = "café_secret"
    monkeypatch.setenv("FOOTWORK_SECRET_PW", pw_nl)
    monkeypatch.setenv("FOOTWORK_SECRET_UNI", pw_uni)
    sess_rep = _init_session(
        tmp_path / "secret-repr", [Candidate(id=1, label="OK", role="button", operations=("click",))]
    )
    st_rep = fw_session.SessionState.load(sess_rep)
    st_rep.secret_names = ["PW", "UNI"]
    st_rep.save()

    escaped_nl = "token line1\\nline2 end"
    escaped_uni = "tok caf\\u00e9_secret end"
    assert fw_session._scrub_or_withhold(st_rep, escaped_nl) == "token {secret} end"
    assert fw_session._scrub_or_withhold(st_rep, escaped_uni) == "tok {secret} end"

    payload = {
        "k_line1\\nline2": escaped_nl,
        "k_caf\\u00e9_secret": [escaped_uni, (pw_nl,)],
    }
    safe_payload = fw_session._safe_operation_value(st_rep, payload)
    serialized = json.dumps(safe_payload)
    assert "line1" not in serialized and "line2" not in serialized
    assert "caf" not in serialized and "u00e9" not in serialized
    assert "k_{secret}" in safe_payload

    rc_esc, env_esc = _run_json_cli(
        capsys, ["done", "--no-judge", f"{escaped_nl} / {escaped_uni}", "--session", str(sess_rep)]
    )
    assert rc_esc == 0
    assert "line1" not in env_esc["data"]["answer"] and "u00e9" not in env_esc["data"]["answer"]
    rep_journal = (sess_rep / "session.jsonl").read_text()
    assert "line1" not in rep_journal and "u00e9" not in rep_journal

    # Missing or <3-char secret MUST still withhold whole value in _scrub_or_withhold
    monkeypatch.setenv("FOOTWORK_SECRET_TINY", "ab")
    st_rep.secret_names = ["PW", "TINY"]
    assert fw_session._scrub_or_withhold(st_rep, "hello world") == "{secret_withheld}"

    # (d) Devin #57: tuple dict keys are recursively scrubbed
    tuple_key_payload = {("prefix", "line1\\nline2"): "ok"}
    scrubbed_tk = fw_session.scrub_secret_value(tuple_key_payload, [pw_nl])
    assert ("prefix", "{secret}") in scrubbed_tk

    # (e) Devin #57: short <3-char explicit --secret ('A=x\n') JSON-escaped form is redacted in output & error.message
    def fake_short_secret_legacy(_argv: list[str]) -> int:
        print("failure text " + json.dumps("x\n", ensure_ascii=False) + " trailing")
        return 4

    rc_short_cli = agent_cli.route(["--json", "run", "--secret", "A=x\n"], fake_short_secret_legacy)
    assert rc_short_cli == 4
    short_env = json.loads(capsys.readouterr().out)
    assert "x\\n" not in short_env["output"]
    assert "x\\n" not in short_env["error"]["message"]
    assert "[REDACTED]" in short_env["output"]
    assert "[REDACTED]" in short_env["error"]["message"]


def test_r3_remediation_short_session_secrets_blocked_in_non_durable_sessions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Devin #57 #1: <3-char session secrets are rejected at admission even in non-durable sessions,
    bind() fails closed when a tracked secret becomes missing/short, and finish_observation() never
    persists raw short secrets into session.json."""
    import asyncio

    from jevdual.native import NativeBridgeError

    monkeypatch.setenv("FOOTWORK_SECRET_API", "xy")
    cands = [Candidate(id=1, label="Token", role="textbox", operations=("type",))]
    sess = _init_session(tmp_path / "nondurable-short", cands)

    # 1) Non-durable `do type 1 {API}` rejects <3-char secret at admission before bind()
    async def fail_if_bound(_state):
        raise AssertionError("bind must not be called when short secret is rejected at admission")

    monkeypatch.setattr(fw_session, "bind", fail_if_bound)
    rc_adm, env_adm = _run_json_cli(capsys, ["do", "--no-judge", "type", "1", "{API}", "--session", str(sess)])
    assert rc_adm == 2
    assert env_adm["error"]["code"] == "short_secret_unsupported"

    # 2) Real bind() fails closed on non-durable session when tracked secret becomes missing or <3 chars
    st = fw_session.SessionState.load(sess)
    assert st.authority == ""  # non-durable
    st.secret_names = ["API"]
    st.save()
    monkeypatch.undo()  # restore real fw_session.bind, then re-set short secret
    monkeypatch.setenv("FOOTWORK_SECRET_API", "xy")
    with pytest.raises(NativeBridgeError) as exc_short:
        asyncio.run(fw_session.bind(st))
    assert exc_short.value.reason == "secret_unavailable"

    monkeypatch.delenv("FOOTWORK_SECRET_API", raising=False)
    with pytest.raises(NativeBridgeError) as exc_missing:
        asyncio.run(fw_session.bind(st))
    assert exc_missing.value.reason == "secret_unavailable"

    # 3) Defense in depth: finish_observation() never persists raw short secret into session.json
    monkeypatch.setenv("FOOTWORK_SECRET_API", "xy")
    raw_nm = _make_nm(
        [Candidate(id=1, label="Field xy", role="textbox", operations=("type",), value="xy")],
        title="Doc xy",
        page_text="Secret body xy",
    )
    withheld_nm, _ = fw_session.finish_observation(st, raw_nm)
    assert withheld_nm.menu.page_text == "{secret_withheld}"
    persisted = (sess / "session.json").read_text()
    assert "Field xy" not in persisted and "Doc xy" not in persisted and "Secret body xy" not in persisted

    # 4) Empty {NAME} secret value ("") is ALSO rejected at admission before bind()
    monkeypatch.setenv("FOOTWORK_SECRET_API", "")
    sess_empty = _init_session(tmp_path / "nondurable-empty", cands)
    monkeypatch.setattr(fw_session, "bind", fail_if_bound)
    rc_empty, env_empty = _run_json_cli(
        capsys, ["do", "--no-judge", "type", "1", "{API}", "--session", str(sess_empty)]
    )
    assert rc_empty == 2
    assert env_empty["error"]["code"] == "short_secret_unsupported"


def test_r3_remediation_full_text_options_and_chrome_scope_scrubbed_and_withheld(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Devin #60: Menu.full_text, Candidate.options, and chrome_scope are scrubbed in scrub(),
    withheld in _withhold_observation(), and never leak into Verifier.build_state()."""
    from dataclasses import replace

    from jevdual.verify import Verifier

    secret = "FixtureSecret9876"
    monkeypatch.setenv("FOOTWORK_SECRET_FIX", secret)
    cand = Candidate(
        id=1,
        label="Role",
        role="combobox",
        operations=("click",),
        options=(f"opt-{secret}", "safe-opt"),
    )
    base_nm = _make_nm([cand], title=f"Title {secret}", page_text=f"preview {secret}")
    full_menu = replace(base_nm.menu, full_text=f"full body contains {secret} verbatim")
    rich_nm = replace(
        base_nm,
        menu=full_menu,
        chrome_scope={"address_bars": [{"value": f"http://127.0.0.1/?tok={secret}"}]},
    )

    st = fw_session.SessionState(
        dir=str(tmp_path), app="DemoApp", pid=10, window_id=20, task="verify", secret_names=["FIX"]
    )
    scrubbed = fw_session.scrub(st, rich_nm)
    assert secret not in (scrubbed.menu.full_text or "")
    assert "{secret}" in (scrubbed.menu.full_text or "")
    assert scrubbed.menu.candidates[0].options == ("opt-{secret}", "safe-opt")
    assert secret not in json.dumps(scrubbed.chrome_scope)

    state_str = json.dumps(Verifier.build_state("verify", (), scrubbed.menu, "answer text"))
    assert secret not in state_str

    withheld = fw_session._withhold_observation(rich_nm)
    assert withheld.menu.full_text == "{secret_withheld}"
    assert withheld.menu.candidates[0].options == ("{secret_withheld}", "{secret_withheld}")
    assert withheld.chrome_scope is None
    withheld_state_str = json.dumps(Verifier.build_state("verify", (), withheld.menu, "answer text"))
    assert secret not in withheld_state_str


def test_r3_remediation_not_opened_exits_4_and_never_prints_dispatched_in_plain_cli(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """#12: Not opened: / select_menu_would_raise_window exits 4 in plain CLI mode and prints 'not dispatched'."""
    from jevdual.native import NativeEffect

    cands = [Candidate(id=14, label="New page", role="button", operations=("click",))]
    sess = _init_session(tmp_path / "plain-not-opened", cands, snapshot_id="snap-notion")
    nm = _make_nm(cands, snapshot_id="snap-notion")

    class RefusingBridge:
        async def observe(self, **_kw):
            return nm

        async def act(self, *_a, **_kw):
            return NativeEffect(
                operation="click",
                target=14,
                label="New page",
                effect="refused",
                route="background",
                dispatched=False,
                error_code="select_menu_would_raise_window",
                summary="Not opened: [14] AXPopUpButton 'New page' is a web dropdown (<select>)",
            )

    async def fake_bind(_state):
        return _FakeDriver(), RefusingBridge()

    monkeypatch.setattr(fw_session, "bind", fake_bind)
    rc = fw_cli.main(["do", "--no-judge", "click", "14", "--session", str(sess)])
    out = capsys.readouterr()
    assert rc == 4
    assert "not dispatched click(New page)" in out.out
    assert "\ndispatched click(New page)" not in ("\n" + out.out)


def test_r3_remediation_creator_alive_and_menu_sibling_app_hint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """#13: coordination.status() exposes creator_alive alongside owner_alive; menu --app surfaces
    0-window sibling windowed app hint."""
    import asyncio

    from jevdual import effectors, native

    store = Coordinator(tmp_path / "coord-polish.sqlite")

    async def _check_creator_alive() -> None:
        async with store.claim("owner-a", ["desktop"]) as claim:
            tok_default = store.reserve(claim, ["desktop"])
        row_default = next(r for r in store.status()["reservations"] if r["token"] == tok_default)
        assert row_default["creator_alive"] is None and row_default["owner_alive"] is None
        store.revoke(tok_default)
        async with store.claim("owner-b", ["desktop"]) as claim2:
            tok_explicit = store.reserve(claim2, ["desktop"], owner_pid=os.getpid())
        row_explicit = next(r for r in store.status()["reservations"] if r["token"] == tok_explicit)
        assert row_explicit["creator_alive"] is True and row_explicit["owner_alive"] is True
        store.revoke(tok_explicit)

    asyncio.run(_check_creator_alive())

    import psutil

    monkeypatch.setattr(
        psutil,
        "Process",
        lambda pid: SimpleNamespace(
            exe=lambda: (
                "/Applications/Docker.app/Contents/MacOS/Docker"
                if pid == 1001
                else "/Applications/Docker.app/Contents/MacOS/Docker Desktop.app/Contents/MacOS/Docker Desktop"
            )
        ),
    )

    class FakeDockerDriver:
        async def list_apps(self, _inp):
            return SimpleNamespace(
                apps=[
                    SimpleNamespace(name="Docker", pid=1001, running=True),
                    SimpleNamespace(name="Docker Desktop", pid=1002, running=True),
                ]
            )

        async def list_windows(self, inp):
            pid = inp.pid if hasattr(inp, "pid") else inp["pid"]
            if pid in (None, 1002):
                return SimpleNamespace(windows=[SimpleNamespace(pid=1002, window_id=55, title="Docker Desktop")])
            return SimpleNamespace(windows=[])

        async def shutdown(self):
            return None

    async def fake_find_window(_driver, app_name, title_contains=""):
        raise LookupError(f"{app_name!r} (pid 1001) has no on-screen window")

    monkeypatch.setattr(effectors, "desktop_effector", lambda: FakeDockerDriver())
    monkeypatch.setattr(native, "find_window", fake_find_window)

    rc, env = _run_json_cli(capsys, ["menu", "--app", "Docker"])
    assert rc == 2
    assert env["error"]["code"] == "no_on_screen_window"
    assert "Docker Desktop" in env["error"]["message"]
