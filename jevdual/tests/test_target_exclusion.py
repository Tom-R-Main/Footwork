"""Tests for monotonic target exclusion and DemoGeek self-window protection (D11)."""

from __future__ import annotations

import json
import plistlib
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import footwork.guard as fw_guard
import pytest
from jevdual import cli, glide, native, point_drag, preflight, session, target_exclusion
from jevdual.target_exclusion import (
    DEMOGEEK_BUNDLE_ID,
    ENV_APPS,
    ENV_BUNDLE_IDS,
    ENV_EXCLUDE_HOST,
    ENV_PIDS,
    ENV_WM_CLASSES,
    REFUSAL_CODE,
    ExcludedTargetPolicyError,
    ExcludedTargetRefusal,
    ExclusionPolicy,
    TargetIdentity,
    active_exclusion_policy,
    detect_host_exclusions,
)

from tests.fixtures.native_world import World


class _MultiAppWorld(World):
    """World double supporting multiple apps with explicit bundle_id / wm_class metadata."""

    def __init__(self, entries: list[dict[str, Any]]) -> None:
        super().__init__()
        self._entries = entries
        self.apps = [(e["name"], e["pid"], e.get("running", True)) for e in entries]
        self.window_calls: list[int] = []
        self.state_calls: list[tuple[int, int]] = []
        self.action_calls: list[str] = []

    async def list_apps(self, inp: Any) -> Any:
        return SimpleNamespace(
            apps=[
                SimpleNamespace(
                    name=e["name"],
                    pid=(e["pid"] if e.get("running", True) else 0),
                    running=e.get("running", True),
                    bundle_id=e.get("bundle_id", ""),
                    wm_class=e.get("wm_class", ""),
                )
                for e in self._entries
            ]
        )

    async def list_windows(self, inp: Any) -> Any:
        self.window_calls.append(inp.pid)
        for e in self._entries:
            if e["pid"] == inp.pid and e.get("running", True):
                return SimpleNamespace(
                    windows=[
                        SimpleNamespace(
                            window_id=e["window_id"],
                            pid=e["pid"],
                            title=e.get("title", e["name"]),
                            bounds=SimpleNamespace(x=0, y=0, width=800, height=600),
                        )
                    ]
                )
        return SimpleNamespace(windows=[])

    async def get_window_state(self, inp: Any) -> Any:
        self.state_calls.append((inp.pid, inp.window_id))
        snap = await super().get_window_state(inp)
        for e in self._entries:
            if e["pid"] == inp.pid:
                snap["app_name"] = e["name"]
                snap["window_title"] = e.get("title", e["name"])
                snap["window_id"] = e["window_id"]
                snap["pid"] = e["pid"]
                break
        return snap

    async def click_element(self, inp: Any) -> Any:
        self.action_calls.append("click_element")
        return await super().click_element(inp)

    async def call_tool(self, name: str, arguments: str) -> Any:
        self.action_calls.append(name)
        return await super().call_tool(name, arguments)


def _patch_world(monkeypatch: pytest.MonkeyPatch, world: World) -> None:
    monkeypatch.setattr(native, "require_accessibility", lambda: None)
    monkeypatch.setattr(
        "jevdual.effectors.desktop_effector",
        lambda: world.create(embedded=True),
    )
    monkeypatch.setattr("jevdual.effectors.require_available", lambda _surface: None)
    monkeypatch.setattr(target_exclusion, "_macos_process_info", lambda pid: {"pid": pid, "bundle_id": "", "app_name": "", "exe": ""})
    monkeypatch.setattr(
        target_exclusion,
        "_linux_process_info",
        lambda pid, **kw: {"pid": pid, "exe": "", "comm": "", "wm_classes": (), "bundle_id": "", "app_name": ""},
    )


def _run_json(capsys: pytest.CaptureFixture[str], argv: list[str]) -> tuple[int, dict[str, Any]]:
    code = cli.main(["--json", *argv])
    out = capsys.readouterr().out
    return code, json.loads(out)


# ---- Unit tests: policy parsing, monotonicity, matching, and exports ----------------------------


def test_footwork_guard_exports_exclusion_surface() -> None:
    assert fw_guard.DEMOGEEK_BUNDLE_ID == "com.demogeek.desktop"
    assert fw_guard.EXCLUDED_TARGET_CODE == "excluded_target"
    assert fw_guard.ExclusionPolicy is ExclusionPolicy
    assert fw_guard.ExcludedTargetRefusal is ExcludedTargetRefusal
    assert fw_guard.ExcludedTargetPolicyError is ExcludedTargetPolicyError
    assert fw_guard.TargetIdentity is TargetIdentity
    assert fw_guard.active_exclusion_policy is active_exclusion_policy
    assert fw_guard.detect_host_exclusions is detect_host_exclusions


def test_policy_from_env_and_monotonic_union() -> None:
    env = {
        ENV_BUNDLE_IDS: " Com.DemoGeek.Desktop , org.example.Host ",
        ENV_PIDS: "4242, 777",
        ENV_WM_CLASSES: "DemoGeek-Shell, com.demogeek.desktop",
        ENV_APPS: "DemoGeek, DemoGeek Studio",
    }
    pol = ExclusionPolicy.from_env(env)
    assert pol.bundle_ids == ("com.demogeek.desktop", "org.example.host")
    assert pol.pids == (777, 4242)
    assert pol.wm_classes == ("com.demogeek.desktop", "demogeek-shell")
    assert pol.app_names == ("demogeek", "demogeek studio")

    extra = ExclusionPolicy(bundle_ids=("com.other.app",), pids=(9001,), host_detected=True)
    merged = pol | extra
    assert set(pol.bundle_ids).issubset(merged.bundle_ids)
    assert "com.other.app" in merged.bundle_ids
    assert merged.pids == (777, 4242, 9001)
    assert merged.host_detected is True

    roundtrip = ExclusionPolicy.from_record(merged.to_record())
    assert roundtrip == merged
    assert ExclusionPolicy().to_record() == {}


@pytest.mark.parametrize(
    "env",
    [
        {ENV_PIDS: "notanint"},
        {ENV_PIDS: "0"},
        {ENV_PIDS: "-5"},
        {ENV_PIDS: "123,"},
        {ENV_BUNDLE_IDS: "com.demogeek.desktop,"},
        {ENV_BUNDLE_IDS: "com.demogeek.desktop\x00evil"},
        {ENV_WM_CLASSES: "bad\nline"},
        {ENV_EXCLUDE_HOST: "maybe"},
    ],
)
def test_malformed_env_fails_closed(env: dict[str, str]) -> None:
    with pytest.raises(ExcludedTargetPolicyError):
        active_exclusion_policy(env=env, ancestor_probe=lambda _pid: [])


@pytest.mark.parametrize(
    "raw",
    [
        "not-a-dict",
        {"unknown_key": []},
        {"pids": ["abc"]},
        {"pids": [0]},
        {"pids": [True]},
        {"bundle_ids": "com.demogeek.desktop"},
        {"host_detected": "yes"},
    ],
)
def test_malformed_session_record_fails_closed(raw: Any) -> None:
    with pytest.raises(ExcludedTargetPolicyError):
        ExclusionPolicy.from_record(raw)


def test_exact_matching_avoids_false_positives() -> None:
    pol = ExclusionPolicy(
        bundle_ids=(DEMOGEEK_BUNDLE_ID,),
        pids=(99,),
        wm_classes=("demogeek-shell",),
        app_names=("demogeek",),
    )
    assert pol.match(TargetIdentity(pid=77, app_name="Calculator", bundle_id="com.apple.calculator")) is None
    assert pol.match(TargetIdentity(pid=88, app_name="DemoApp", bundle_id="com.example.demogeek.clone")) is None
    assert pol.match(TargetIdentity(pid=99, app_name="Anything")) == ("pid", "99")
    assert pol.match(TargetIdentity(pid=100, app_name="Studio", bundle_id="COM.DEMOGEEK.DESKTOP")) == (
        "bundle_id",
        "COM.DEMOGEEK.DESKTOP",
    )
    assert pol.match(TargetIdentity(pid=101, app_name="Window", wm_classes=("DemoGeek-Shell",))) == (
        "wm_class",
        "DemoGeek-Shell",
    )
    assert pol.match(TargetIdentity(pid=102, app_name="DemoGeek")) == ("app_name", "DemoGeek")


# ---- TEX3: Host process-ancestry detection ------------------------------------------------------


def test_detect_host_exclusions_macos_bundle_direct_and_grandchild(tmp_path: Path) -> None:
    app_dir = tmp_path / "DemoGeek.app"
    plist_path = app_dir / "Contents" / "Info.plist"
    plist_path.parent.mkdir(parents=True)
    with plist_path.open("wb") as fh:
        plistlib.dump({"CFBundleIdentifier": DEMOGEEK_BUNDLE_ID}, fh)
    helper_exe = str(app_dir / "Contents" / "MacOS" / "StudioHost")

    # Multi-hop grandchild: DemoGeek -> codex -> zsh -> footwork
    ancestors = [
        {"pid": 300, "ppid": 200, "exe": "/bin/zsh", "comm": "zsh", "bundle_id": "", "app_name": ""},
        {"pid": 200, "ppid": 100, "exe": "/usr/local/bin/codex", "comm": "codex", "bundle_id": "", "app_name": ""},
        {"pid": 100, "ppid": 1, "exe": helper_exe, "comm": "StudioHost", "bundle_id": "", "app_name": "DemoGeek"},
    ]
    pol = detect_host_exclusions(env={}, ancestor_probe=lambda _pid: ancestors)
    assert pol.host_detected is True
    assert DEMOGEEK_BUNDLE_ID in pol.bundle_ids
    assert 100 in pol.pids
    assert "demogeek-shell" in pol.wm_classes
    assert "demogeek" in pol.app_names


def test_detect_host_exclusions_linux_demogeek_shell() -> None:
    ancestors = [
        {"pid": 500, "ppid": 400, "exe": "/usr/bin/bash", "comm": "bash", "bundle_id": "", "app_name": ""},
        {"pid": 400, "ppid": 1, "exe": "/opt/demogeek/demogeek-shell", "comm": "demogeek-shell", "bundle_id": "", "app_name": ""},
    ]
    pol = detect_host_exclusions(env={}, ancestor_probe=lambda _pid: ancestors)
    assert pol.host_detected is True
    assert DEMOGEEK_BUNDLE_ID in pol.bundle_ids
    assert 400 in pol.pids
    assert "demogeek-shell" in pol.wm_classes


def test_detect_host_exclusions_unrelated_shell_is_empty() -> None:
    ancestors = [
        {"pid": 500, "ppid": 400, "exe": "/bin/zsh", "comm": "zsh", "bundle_id": "", "app_name": ""},
        {"pid": 400, "ppid": 1, "exe": "/System/Applications/Utilities/Terminal.app/Contents/MacOS/Terminal", "comm": "Terminal", "bundle_id": "com.apple.Terminal", "app_name": "Terminal"},
    ]
    pol = detect_host_exclusions(env={}, ancestor_probe=lambda _pid: ancestors)
    assert pol.empty is True
    assert pol.host_detected is False


def test_detect_host_exclusions_generic_exclude_host_env() -> None:
    ancestors = [
        {"pid": 812, "ppid": 1, "exe": "/Applications/CustomHost.app/Contents/MacOS/CustomHost", "comm": "CustomHost", "bundle_id": "com.example.host", "app_name": "CustomHost"},
    ]
    pol = detect_host_exclusions(env={ENV_EXCLUDE_HOST: "1"}, ancestor_probe=lambda _pid: ancestors)
    assert pol.host_detected is True
    assert 812 in pol.pids
    assert "com.example.host" in pol.bundle_ids
    assert "customhost" in pol.app_names


# ---- TEX1: Session lifecycle, bind, CLI, NativeBridge, preflight --------------------------------


def test_start_refuses_excluded_bundle_id_and_pid_only_and_alias(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    world = _MultiAppWorld(
        [
            {"name": "DemoGeek", "pid": 99, "window_id": 9001, "bundle_id": DEMOGEEK_BUNDLE_ID},
            {"name": "Studio Window", "pid": 199, "window_id": 9002, "bundle_id": DEMOGEEK_BUNDLE_ID},
            {"name": "Calculator", "pid": 77, "window_id": 40335, "bundle_id": "com.apple.calculator"},
        ]
    )
    _patch_world(monkeypatch, world)
    monkeypatch.setenv(ENV_BUNDLE_IDS, DEMOGEEK_BUNDLE_ID)
    monkeypatch.setattr(target_exclusion, "detect_host_exclusions", lambda **_kw: ExclusionPolicy())

    # 1. Start by --app DemoGeek
    s1 = tmp_path / "s1"
    code, env = _run_json(capsys, ["start", "click approve", "--app", "DemoGeek", "--session", str(s1)])
    assert code == 4
    assert env["error"]["code"] == REFUSAL_CODE
    assert env["data"]["dispatched"] is False
    assert world.state_calls == []
    assert not (s1 / "session.json").exists()

    # 2. Start by --pid 99 only (no --app)
    s2 = tmp_path / "s2"
    code, env = _run_json(capsys, ["start", "click approve", "--pid", "99", "--session", str(s2)])
    assert code == 4
    assert env["error"]["code"] == REFUSAL_CODE
    assert env["data"]["dispatched"] is False
    assert world.state_calls == []
    assert not (s2 / "session.json").exists()

    # 3. Start by aliased display name whose bundle_id is com.demogeek.desktop
    s3 = tmp_path / "s3"
    code, env = _run_json(capsys, ["start", "click approve", "--app", "Studio Window", "--session", str(s3)])
    assert code == 4
    assert env["error"]["code"] == REFUSAL_CODE
    assert world.state_calls == []
    assert not (s3 / "session.json").exists()

    # 4. Non-excluded Calculator starts cleanly and persists excluded_targets
    s_ok = tmp_path / "s_ok"
    code, env = _run_json(capsys, ["start", "compute 1+1", "--app", "Calculator", "--session", str(s_ok)])
    assert code == 0
    saved = json.loads((s_ok / "session.json").read_text())
    assert saved["excluded_targets"]["bundle_ids"] == [DEMOGEEK_BUNDLE_ID]

    # 5. Replacing s_ok with excluded DemoGeek refuses (exit 4) and preserves Calculator session
    code, env = _run_json(capsys, ["start", "hijack", "--app", "DemoGeek", "--session", str(s_ok)])
    assert code == 4
    assert env["error"]["code"] == REFUSAL_CODE
    preserved = json.loads((s_ok / "session.json").read_text())
    assert preserved["app"] == "Calculator"
    assert preserved["pid"] == 77


def test_start_auto_refuses_when_launched_from_demogeek_without_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    world = _MultiAppWorld(
        [
            {"name": "DemoGeek", "pid": 99, "window_id": 9001, "bundle_id": DEMOGEEK_BUNDLE_ID},
            {"name": "Calculator", "pid": 77, "window_id": 40335, "bundle_id": "com.apple.calculator"},
        ]
    )
    _patch_world(monkeypatch, world)
    for var in (ENV_BUNDLE_IDS, ENV_PIDS, ENV_WM_CLASSES, ENV_APPS, ENV_EXCLUDE_HOST):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(
        target_exclusion,
        "_walk_ancestors",
        lambda _pid: [
            {"pid": 99, "ppid": 1, "exe": "/Applications/DemoGeek.app/Contents/MacOS/demogeek-shell", "comm": "demogeek-shell", "bundle_id": DEMOGEEK_BUNDLE_ID, "app_name": "DemoGeek"}
        ],
    )
    monkeypatch.setattr(target_exclusion, "_ANCESTOR_CACHE", {})

    s_dg = tmp_path / "dg"
    code, env = _run_json(capsys, ["start", "click approve", "--app", "DemoGeek", "--session", str(s_dg)])
    assert code == 4
    assert env["error"]["code"] == REFUSAL_CODE
    assert env["data"]["host_detected"] is True
    assert world.state_calls == []

    # Non-excluded app still works under host self-protection
    s_calc = tmp_path / "calc"
    code, env = _run_json(capsys, ["start", "add", "--app", "Calculator", "--session", str(s_calc)])
    assert code == 0
    saved = json.loads((s_calc / "session.json").read_text())
    assert saved["excluded_targets"]["host_detected"] is True
    assert DEMOGEEK_BUNDLE_ID in saved["excluded_targets"]["bundle_ids"]
    # Patched _walk_ancestors must not populate the process-wide ancestor cache.
    assert target_exclusion._ANCESTOR_CACHE == {}


def test_do_and_look_refuse_preexisting_session_and_survive_env_unset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    world = _MultiAppWorld(
        [
            {"name": "DemoGeek", "pid": 99, "window_id": 9001, "bundle_id": DEMOGEEK_BUNDLE_ID},
            {"name": "Calculator", "pid": 77, "window_id": 40335, "bundle_id": "com.apple.calculator"},
        ]
    )
    _patch_world(monkeypatch, world)
    monkeypatch.setattr(target_exclusion, "detect_host_exclusions", lambda **_kw: ExclusionPolicy())
    for var in (ENV_BUNDLE_IDS, ENV_PIDS, ENV_WM_CLASSES, ENV_APPS, ENV_EXCLUDE_HOST):
        monkeypatch.delenv(var, raising=False)

    # Create a DemoGeek session outside DemoGeek (no exclusion active)
    s_pre = tmp_path / "preexisting"
    code, _ = _run_json(capsys, ["start", "inspect", "--app", "DemoGeek", "--session", str(s_pre)])
    assert code == 0
    world.state_calls.clear()
    world.action_calls.clear()

    # Now enable exclusion via env: both `look` and `do` must refuse pre-dispatch (exit 4)
    monkeypatch.setenv(ENV_BUNDLE_IDS, DEMOGEEK_BUNDLE_ID)
    code, env = _run_json(capsys, ["look", "--session", str(s_pre)])
    assert code == 4
    assert env["error"]["code"] == REFUSAL_CODE
    assert env["data"]["dispatched"] is False
    assert world.state_calls == []

    code, env = _run_json(capsys, ["do", "click", "1", "--no-judge", "--session", str(s_pre)])
    assert code == 4
    assert env["error"]["code"] == REFUSAL_CODE
    assert env["data"]["dispatched"] is False
    assert world.action_calls == []

    # Persisted session exclusion survives clearing env vars
    s_persisted = tmp_path / "persisted"
    monkeypatch.delenv(ENV_BUNDLE_IDS, raising=False)
    code, _ = _run_json(
        capsys,
        ["start", "calc", "--app", "Calculator", "--exclude-bundle-id", DEMOGEEK_BUNDLE_ID, "--session", str(s_persisted)],
    )
    assert code == 0
    # Simulate a session.json whose target is excluded by its own persisted excluded_targets
    raw = json.loads((s_persisted / "session.json").read_text())
    raw["excluded_targets"]["pids"] = [77]
    (s_persisted / "session.json").write_text(json.dumps(raw))
    world.action_calls.clear()
    code, env = _run_json(capsys, ["do", "click", "1", "--no-judge", "--session", str(s_persisted)])
    assert code == 4
    assert env["error"]["code"] == REFUSAL_CODE
    assert world.action_calls == []


def test_start_refuses_linux_wm_class_and_menu_and_malformed_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    world = _MultiAppWorld(
        [
            {"name": "StudioLinux", "pid": 555, "window_id": 1234, "wm_class": "demogeek-shell"},
        ]
    )
    _patch_world(monkeypatch, world)
    monkeypatch.setattr(target_exclusion, "detect_host_exclusions", lambda **_kw: ExclusionPolicy())
    monkeypatch.setenv(ENV_WM_CLASSES, "demogeek-shell")

    s_lin = tmp_path / "lin"
    code, env = _run_json(capsys, ["start", "click", "--app", "StudioLinux", "--session", str(s_lin)])
    assert code == 4
    assert env["error"]["code"] == REFUSAL_CODE
    assert world.state_calls == []

    code, env = _run_json(capsys, ["menu", "--app", "StudioLinux"])
    assert code == 4
    assert env["error"]["code"] == REFUSAL_CODE
    assert world.state_calls == []

    # Malformed env fails closed before any driver calls
    monkeypatch.setenv(ENV_PIDS, "not-a-pid")
    code, env = _run_json(capsys, ["start", "click", "--app", "StudioLinux", "--session", str(tmp_path / "bad")])
    assert code == 2
    assert env["error"]["code"] == "excluded_target_policy_invalid"
    assert world.state_calls == []


@pytest.mark.asyncio
async def test_native_bridge_direct_methods_refuse_excluded_target(monkeypatch: pytest.MonkeyPatch) -> None:
    world = _MultiAppWorld(
        [{"name": "DemoGeek", "pid": 99, "window_id": 9001, "bundle_id": DEMOGEEK_BUNDLE_ID}]
    )
    _patch_world(monkeypatch, world)
    monkeypatch.setattr(target_exclusion, "detect_host_exclusions", lambda **_kw: ExclusionPolicy())

    # Observe once without exclusion to obtain a valid NativeMenu, then enforce exclusion
    open_bridge = native.NativeBridge(world, 99, 9001, app_name="DemoGeek")
    nm = await open_bridge.observe()
    world.state_calls.clear()
    world.action_calls.clear()

    pol = ExclusionPolicy(bundle_ids=(DEMOGEEK_BUNDLE_ID,))
    guarded = native.NativeBridge(world, 99, 9001, exclusion_policy=pol, app_name="DemoGeek")
    guarded.last = nm

    with pytest.raises(ExcludedTargetRefusal) as exc_obs:
        await guarded.observe()
    assert exc_obs.value.dispatched is False

    with pytest.raises(ExcludedTargetRefusal):
        await guarded.act(nm, "click", nm.menu.candidates[0].id)

    with pytest.raises(ExcludedTargetRefusal):
        await guarded.key(nm, "Return")

    with pytest.raises(ExcludedTargetRefusal):
        await guarded.hotkey(nm, ["cmd", "s"])

    with pytest.raises(ExcludedTargetRefusal):
        await guarded.menu(nm, ["File", "Save"])

    with pytest.raises(ExcludedTargetRefusal):
        await guarded.drag(nm, nm.menu.candidates[0].id, nm.menu.candidates[1].id)

    with pytest.raises(ExcludedTargetRefusal):
        await guarded.verify([])

    assert world.state_calls == []
    assert world.action_calls == []


@pytest.mark.asyncio
async def test_preflight_reports_excluded_target_blocker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = _MultiAppWorld(
        [{"name": "DemoGeek", "pid": 99, "window_id": 9001, "bundle_id": DEMOGEEK_BUNDLE_ID}]
    )
    _patch_world(monkeypatch, world)
    monkeypatch.setattr(target_exclusion, "detect_host_exclusions", lambda **_kw: ExclusionPolicy())
    for var in (ENV_BUNDLE_IDS, ENV_PIDS, ENV_WM_CLASSES, ENV_APPS, ENV_EXCLUDE_HOST):
        monkeypatch.delenv(var, raising=False)

    sdir = tmp_path / "pf_session"
    args = cli.build_parser().parse_args(["start", "check", "--app", "DemoGeek", "--session", str(sdir)])
    assert await session.cmd_start(args) == 0

    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps({"schema": "shot/1", "steps": [{"op": "look"}]}))
    monkeypatch.setenv(ENV_BUNDLE_IDS, DEMOGEEK_BUNDLE_ID)

    plan = preflight.load_plan(plan_path)
    report = await preflight.inspect_plan(sdir, plan)
    assert report["ready"] is False
    assert report["dispatched"] is False
    assert report["first_blocker"]["code"] == REFUSAL_CODE


# ---- TEX2: Standalone real-pointer commands (drag-points and glide) -----------------------------


@pytest.mark.asyncio
async def test_drag_points_refuses_excluded_app_and_excluded_hit_target(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(point_drag, "display_bounds", lambda: [(0.0, 0.0, 1920.0, 1080.0)])
    monkeypatch.setattr(target_exclusion, "detect_host_exclusions", lambda **_kw: ExclusionPolicy())
    monkeypatch.setenv(ENV_BUNDLE_IDS, DEMOGEEK_BUNDLE_ID)
    monkeypatch.setenv(ENV_APPS, "DemoGeek")

    # 1. Explicit --app DemoGeek refused before hit test or claim
    args1 = point_drag.arguments("100", "100", "300", "300", "--mode", "exclusive_desktop", "--app", "DemoGeek")
    rc1 = await point_drag.cmd_drag_points(args1)
    rep1 = json.loads(capsys.readouterr().out)
    assert rc1 == 4
    assert rep1["code"] == REFUSAL_CODE
    assert rep1["pressed"] is False
    assert rep1["approach_moves"] == 0

    # 2. --app Safari, but screen hit-test at start finds DemoGeek bundle ID
    monkeypatch.delenv(ENV_APPS, raising=False)
    monkeypatch.setattr(
        point_drag,
        "app_identity_at",
        lambda _pt: TargetIdentity(pid=99, app_name="DemoGeek", bundle_id=DEMOGEEK_BUNDLE_ID),
    )
    args2 = point_drag.arguments("100", "100", "300", "300", "--mode", "exclusive_desktop", "--app", "Safari")
    rc2 = await point_drag.cmd_drag_points(args2)
    rep2 = json.loads(capsys.readouterr().out)
    assert rc2 == 4
    assert rep2["code"] == REFUSAL_CODE
    assert rep2["pressed"] is False
    assert rep2["approach_moves"] == 0

    # 3. Linux WM_CLASS exclusion on hit-test
    monkeypatch.delenv(ENV_BUNDLE_IDS, raising=False)
    monkeypatch.setenv(ENV_WM_CLASSES, "demogeek-shell")
    monkeypatch.setattr(
        point_drag,
        "app_identity_at",
        lambda _pt: TargetIdentity(pid=555, app_name="Studio", wm_classes=("demogeek-shell",)),
    )
    args3 = point_drag.arguments("100", "100", "300", "300", "--mode", "exclusive_desktop", "--app", "Safari")
    rc3 = await point_drag.cmd_drag_points(args3)
    rep3 = json.loads(capsys.readouterr().out)
    assert rc3 == 4
    assert rep3["code"] == REFUSAL_CODE


@pytest.mark.asyncio
async def test_glide_refuses_excluded_app_and_excluded_waypoint_hit(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(point_drag, "display_bounds", lambda: [(0.0, 0.0, 1920.0, 1080.0)])
    monkeypatch.setattr(
        target_exclusion,
        "detect_host_exclusions",
        lambda **_kw: ExclusionPolicy(
            bundle_ids=(DEMOGEEK_BUNDLE_ID,),
            pids=(99,),
            wm_classes=("demogeek-shell",),
            app_names=("demogeek",),
            host_detected=True,
        ),
    )

    # 1. --app DemoGeek refused immediately
    args1 = glide.arguments("100", "100", "400", "400", "--mode", "exclusive_desktop", "--app", "DemoGeek")
    rc1 = await glide.cmd_glide(args1)
    rep1 = json.loads(capsys.readouterr().out)
    assert rc1 == 4
    assert rep1["code"] == REFUSAL_CODE
    assert rep1["moves_posted"] == 0

    # 2. --app Safari, second waypoint hits DemoGeek bundle ID -> refused with excluded_target, 0 moves
    def _hit(pt: tuple[float, float]) -> TargetIdentity:
        if pt[0] >= 300:
            return TargetIdentity(pid=99, app_name="DemoGeek", bundle_id=DEMOGEEK_BUNDLE_ID)
        return TargetIdentity(pid=77, app_name="Safari", bundle_id="com.apple.Safari")

    monkeypatch.setattr(point_drag, "app_identity_at", _hit)
    args2 = glide.arguments("100", "100", "400", "400", "--mode", "exclusive_desktop", "--app", "Safari")
    rc2 = await glide.cmd_glide(args2)
    rep2 = json.loads(capsys.readouterr().out)
    assert rc2 == 4
    assert rep2["code"] == REFUSAL_CODE
    assert rep2["moves_posted"] == 0


@pytest.mark.asyncio
async def test_point_and_park_refuse_excluded_filmed_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    world = _MultiAppWorld(
        [{"name": "DemoGeek", "pid": 99, "window_id": 9001, "bundle_id": DEMOGEEK_BUNDLE_ID}]
    )
    _patch_world(monkeypatch, world)
    monkeypatch.setattr(target_exclusion, "detect_host_exclusions", lambda **_kw: ExclusionPolicy())
    monkeypatch.setenv(ENV_BUNDLE_IDS, DEMOGEEK_BUNDLE_ID)

    sdir = tmp_path / "filmed_dg"
    sdir.mkdir()
    state = session.SessionState(
        dir=str(sdir),
        app="DemoGeek",
        pid=99,
        window_id=9001,
        task="filmed",
        posture="exclusive_desktop",
        filmed={"window": [0.0, 0.0, 800.0, 600.0], "content": [0.0, 0.0, 800.0, 600.0], "rest": [50.0, 50.0]},
    )
    state.save()

    pt_args = cli.build_parser().parse_args(["point", "Approve", "--format", "json", "--session", str(sdir)])
    rc_pt = await session.cmd_point(pt_args)
    out_pt = json.loads(capsys.readouterr().out)
    assert rc_pt == 4
    assert out_pt["code"] == REFUSAL_CODE
    assert out_pt["dispatched"] is False

    pk_args = cli.build_parser().parse_args(["park", "--format", "json", "--session", str(sdir)])
    rc_pk = await session.cmd_park(pk_args)
    out_pk = json.loads(capsys.readouterr().out)
    assert rc_pk == 4
    assert out_pk["code"] == REFUSAL_CODE
    assert out_pk["dispatched"] is False


def test_linux_x11_app_class_key_and_topmost_hyprland_client_identity(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from jevdual import linux_guards, linux_pointer, linux_x11

    monkeypatch.setattr(target_exclusion.sys, "platform", "linux")
    monkeypatch.setattr(point_drag.sys, "platform", "linux")
    monkeypatch.setenv("DISPLAY", ":99")

    # 1. X11 query_scene_state returns `app_class`, not `wm_class`
    monkeypatch.setattr(linux_pointer, "hyprland_socket_path", lambda: None)
    monkeypatch.setattr(
        linux_x11,
        "query_scene_state",
        lambda pid, wid: {"schema_version": 1, "viewable": True, "app_class": "SpecialExcludedClass"},
    )
    monkeypatch.setattr(target_exclusion.os, "readlink", lambda _p: "/usr/bin/generic-host")
    ident = target_exclusion.process_identity(
        555, window_id=1234, app_name="Generic Host", include_window_classes=True
    )
    assert "SpecialExcludedClass" in ident.wm_classes
    pol = ExclusionPolicy(wm_classes=("specialexcludedclass",))
    assert pol.match(ident) == ("wm_class", "SpecialExcludedClass")

    # 2. X11 point_drag.app_identity_at reads `app_class` from x11_window_at()
    monkeypatch.setattr(
        linux_guards,
        "x11_window_at",
        lambda _pt: {"window_id": 1234, "pid": 555, "app_class": "SpecialExcludedClass", "override_redirect": False},
    )
    hit_x11 = point_drag.app_identity_at((150.0, 150.0))
    assert hit_x11.pid == 555
    assert "SpecialExcludedClass" in hit_x11.wm_classes
    assert pol.match(hit_x11) == ("wm_class", "SpecialExcludedClass")

    # 3. Overlapping Hyprland windows sharing the same app_class: topmost client's PID wins
    fake_sock = tmp_path / ".socket.sock"
    fake_sock.write_text("")
    monkeypatch.setattr(linux_pointer, "hyprland_socket_path", lambda: fake_sock)
    clients_payload = json.dumps(
        [
            {
                "address": "0x1",
                "mapped": True,
                "hidden": False,
                "at": [0, 0],
                "size": [800, 600],
                "workspace": {"id": 1},
                "monitor": 0,
                "floating": False,
                "fullscreen": 0,
                "focusHistoryID": 5,
                "pid": 101,
                "class": "SharedApp",
                "initialClass": "SharedApp",
            },
            {
                "address": "0x2",
                "mapped": True,
                "hidden": False,
                "at": [0, 0],
                "size": [800, 600],
                "workspace": {"id": 1},
                "monitor": 0,
                "floating": True,
                "fullscreen": 0,
                "focusHistoryID": 0,
                "pid": 202,
                "class": "SharedApp",
                "initialClass": "SharedApp",
            },
        ]
    )
    monitors_payload = json.dumps([{"id": 0, "activeWorkspace": {"id": 1}}])

    def _ipc(cmd: str, **_kw: Any) -> str:
        if cmd == "j/clients":
            return clients_payload
        if cmd == "j/monitors":
            return monitors_payload
        if cmd == "j/layers":
            return "{}"
        raise AssertionError(cmd)

    monkeypatch.setattr(linux_pointer, "hyprland_ipc_query", _ipc)
    hit_hypr = point_drag.app_identity_at((150.0, 150.0))
    assert hit_hypr.pid == 202
    pid_pol = ExclusionPolicy(pids=(202,))
    assert pid_pol.match(hit_hypr) == ("pid", "202")


def test_authoritative_app_name_overrides_spoofed_caller_hint_before_observe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    world = _MultiAppWorld(
        [{"name": "DemoGeek", "pid": 99, "window_id": 9001, "bundle_id": ""}]
    )
    _patch_world(monkeypatch, world)
    monkeypatch.setattr(target_exclusion, "detect_host_exclusions", lambda **_kw: ExclusionPolicy())
    monkeypatch.setattr(
        target_exclusion,
        "_macos_process_info",
        lambda pid: {"pid": pid, "bundle_id": "", "app_name": "DemoGeek" if pid == 99 else "", "exe": ""},
    )
    monkeypatch.setenv(ENV_APPS, "DemoGeek")

    # Caller passes a spoofed --app alongside the excluded process's PID: must refuse BEFORE get_window_state
    sdir = tmp_path / "spoofed"
    code, env = _run_json(
        capsys,
        ["start", "hijack", "--app", "Calculator", "--pid", "99", "--session", str(sdir)],
    )
    assert code == 4
    assert env["error"]["code"] == REFUSAL_CODE
    assert env["data"]["dispatched"] is False
    assert world.state_calls == []
    assert not (sdir / "session.json").exists()

    # Also verify macOS localizedName overrides a spoofed hint directly (even on Linux CI)
    monkeypatch.setattr(target_exclusion.sys, "platform", "darwin")
    ident = target_exclusion.process_identity(99, app_name="Calculator")
    assert "DemoGeek" in ident.all_app_names()
    assert ExclusionPolicy(app_names=("demogeek",)).match(ident) == ("app_name", "DemoGeek")


def test_durable_authority_session_preserves_exclusion_exit_codes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from jevdual import session_operations

    world = _MultiAppWorld(
        [{"name": "DemoGeek", "pid": 99, "window_id": 9001, "bundle_id": DEMOGEEK_BUNDLE_ID}]
    )
    _patch_world(monkeypatch, world)
    monkeypatch.setattr(target_exclusion, "detect_host_exclusions", lambda **_kw: ExclusionPolicy())
    monkeypatch.setattr(
        session_operations,
        "native_identity",
        lambda pid, wid: {"pid": pid, "window_id": wid, "boot": "test-boot", "start": 1},
    )
    for var in (ENV_BUNDLE_IDS, ENV_PIDS, ENV_WM_CLASSES, ENV_APPS, ENV_EXCLUDE_HOST):
        monkeypatch.delenv(var, raising=False)

    authority_db = tmp_path / "authority.sqlite"
    sdir = tmp_path / "durable_dg"
    code, _ = _run_json(
        capsys,
        [
            "start",
            "durable",
            "--app",
            "DemoGeek",
            "--authority",
            str(authority_db),
            "--session",
            str(sdir),
        ],
    )
    assert code == 0
    world.state_calls.clear()
    world.action_calls.clear()

    # Post-start exclusion on durable session must exit 4 (not 7!)
    monkeypatch.setenv(ENV_BUNDLE_IDS, DEMOGEEK_BUNDLE_ID)
    code, env = _run_json(capsys, ["look", "--session", str(sdir)])
    assert code == 4
    assert env["error"]["code"] == REFUSAL_CODE
    assert env["data"]["dispatched"] is False
    assert world.state_calls == []

    code, env = _run_json(capsys, ["do", "click", "1", "--no-judge", "--session", str(sdir)])
    assert code == 4
    assert env["error"]["code"] == REFUSAL_CODE
    assert env["data"]["dispatched"] is False
    assert world.action_calls == []

    # Malformed env policy on durable session must exit 2 (not 7!)
    monkeypatch.setenv(ENV_PIDS, "bad-pid")
    code, env = _run_json(capsys, ["look", "--session", str(sdir)])
    assert code == 2
    assert env["error"]["code"] == "excluded_target_policy_invalid"


def test_browser_start_refuses_excluded_chrome_before_launch_or_attach(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from jevdual import browser_driver, browser_session_holder

    launched: list[str] = []

    def _forbid_launch(*_args: Any, **_kwargs: Any) -> Any:
        launched.append("launch")
        raise AssertionError("Chrome launch/attach should not run for an excluded target")

    monkeypatch.setattr("jevdual.effectors.require_available", lambda _surface: None)
    monkeypatch.setattr(target_exclusion, "detect_host_exclusions", lambda **_kw: ExclusionPolicy())
    monkeypatch.setattr(browser_driver, "_begin_chrome", _forbid_launch)
    monkeypatch.setattr(browser_session_holder, "spawn_owned", _forbid_launch)
    monkeypatch.setattr(browser_driver, "chrome_pid", lambda: None)

    # 1. Excluded by app name before launch/holder
    monkeypatch.setenv(ENV_APPS, "Google Chrome")
    s1 = tmp_path / "b1"
    code1, env1 = _run_json(capsys, ["start", "browse", "--browser", "--session", str(s1)])
    assert code1 == 4
    assert env1["error"]["code"] == REFUSAL_CODE
    assert env1["data"]["dispatched"] is False
    assert launched == []

    # 2. Excluded by running Chrome PID before attach or window recovery
    monkeypatch.delenv(ENV_APPS, raising=False)
    monkeypatch.setenv(ENV_PIDS, "7777")
    monkeypatch.setattr(browser_driver, "chrome_pid", lambda: 7777)
    s2 = tmp_path / "b2"
    code2, env2 = _run_json(capsys, ["start", "browse", "--browser", "--session", str(s2)])
    assert code2 == 4
    assert env2["error"]["code"] == REFUSAL_CODE
    assert launched == []


@pytest.mark.asyncio
async def test_pointer_commands_return_exit_2_on_malformed_exclusion_policy(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(point_drag, "display_bounds", lambda: [(0.0, 0.0, 1920.0, 1080.0)])
    monkeypatch.setattr(target_exclusion, "detect_host_exclusions", lambda **_kw: ExclusionPolicy())
    monkeypatch.setenv(ENV_PIDS, "bad-pid")

    d_args = point_drag.arguments("100", "100", "300", "300", "--mode", "exclusive_desktop", "--app", "Safari")
    rc_d = await point_drag.cmd_drag_points(d_args)
    rep_d = json.loads(capsys.readouterr().out)
    assert rc_d == 2
    assert rep_d["code"] == "excluded_target_policy_invalid"

    g_args = glide.arguments("100", "100", "300", "300", "--mode", "exclusive_desktop", "--app", "Safari")
    rc_g = await glide.cmd_glide(g_args)
    rep_g = json.loads(capsys.readouterr().out)
    assert rc_g == 2
    assert rep_g["code"] == "excluded_target_policy_invalid"


@pytest.mark.asyncio
async def test_park_refuses_when_excluded_window_covers_destination_on_allowed_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from jevdual import drag

    world = _MultiAppWorld(
        [{"name": "Calculator", "pid": 77, "window_id": 40335, "bundle_id": "com.apple.calculator"}]
    )
    _patch_world(monkeypatch, world)
    monkeypatch.setattr(target_exclusion, "detect_host_exclusions", lambda **_kw: ExclusionPolicy())
    monkeypatch.setenv(ENV_BUNDLE_IDS, DEMOGEEK_BUNDLE_ID)

    moves: list[tuple[float, float]] = []

    class _FakePoster:
        def location(self) -> tuple[float, float]:
            return (100.0, 100.0)

        def move(self, x: float, y: float) -> None:
            moves.append((x, y))

    monkeypatch.setattr(drag, "default_poster", lambda: _FakePoster())
    monkeypatch.setattr(
        point_drag,
        "app_identity_at",
        lambda _pt: TargetIdentity(pid=99, app_name="DemoGeek", bundle_id=DEMOGEEK_BUNDLE_ID),
    )

    sdir = tmp_path / "allowed_filmed"
    sdir.mkdir()
    state = session.SessionState(
        dir=str(sdir),
        app="Calculator",
        pid=77,
        window_id=40335,
        task="filmed",
        posture="exclusive_desktop",
        filmed={
            "window": [0.0, 0.0, 800.0, 600.0],
            "content": [0.0, 0.0, 800.0, 600.0],
            "rest": [50.0, 50.0],
            "last_pointer": [100.0, 100.0],
        },
    )
    state.save()

    # 1. Ordinary `park` refuses when DemoGeek covers the rest position
    pk1 = cli.build_parser().parse_args(["park", "--format", "json", "--session", str(sdir)])
    rc1 = await session.cmd_park(pk1)
    out1 = json.loads(capsys.readouterr().out)
    assert rc1 == 4
    assert out1["code"] == REFUSAL_CODE
    assert out1["dispatched"] is False
    assert moves == []

    # 2. `park --place` refuses when DemoGeek covers the target coordinates
    pk2 = cli.build_parser().parse_args(["park", "200", "200", "--place", "--format", "json", "--session", str(sdir)])
    rc2 = await session.cmd_park(pk2)
    out2 = json.loads(capsys.readouterr().out)
    assert rc2 == 4
    assert out2["code"] == REFUSAL_CODE
    assert out2["dispatched"] is False
    assert moves == []

    # 3. `park --reveal` rejects rest candidates covered by DemoGeek and never moves
    pk3 = cli.build_parser().parse_args(
        ["park", "--reveal", "90,90,40,40", "--format", "json", "--session", str(sdir)]
    )
    rc3 = await session.cmd_park(pk3)
    out3 = json.loads(capsys.readouterr().out)
    assert rc3 == 4
    assert out3["moved"] is False
    assert out3["rejected"] == [{"to": [50.0, 50.0], "why": REFUSAL_CODE}]
    assert moves == []





