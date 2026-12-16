"""Q8 once-only mutation locks: deterministic classification, fail-closed locks, preflight, and grants."""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from jevdual import cli, grants, native, session
from jevdual import preflight as pf
from jevdual.arbiter import ArbiterPolicy
from jevdual.authorize import (
    MUTATION_CLASSES,
    action_for,
    classify_mutation,
    is_fresh_once_only_grant,
    once_only_key,
)
from jevdual.completion import once_only_dispatch
from jevdual.effects import Effect
from jevdual.menu import Candidate, Menu
from jevdual.posture import ExecutionPolicy
from jevdual.receipts import Receipt, receipt_from_effect, receipt_from_native, receipt_text


def _menu(
    candidates: tuple[Candidate, ...],
    *,
    url: str = "https://app.test/items/42",
    title: str = "Item 42",
    page_text: str = "Item 42 details",
    snapshot_id: str = "obs-1",
    app: str = "Browser",
    focused_id: int | None = None,
) -> native.NativeMenu:
    return native.NativeMenu(
        Menu(url, title, page_text, candidates, {}),
        {c.id: f"{snapshot_id}:{c.id}" for c in candidates},
        snapshot_id,
        77,
        40335,
        app,
        True,
        False,
        False,
        frames={c.id: (20, 30 + c.id * 40, 120, 30) for c in candidates},
        control_states={
            c.id: {"enabled": True, **({"focused": True} if focused_id == c.id else {})} for c in candidates
        },
        ambiguous_targets=frozenset(),
        text_scope_signature="scope-1",
    )


class _IdleActivity:
    """Host-OS-independent synthetic activity stub (no Quartz or Linux foreground restriction)."""

    foreground_tracking_available = True
    lock_detection_available = True

    def idle_seconds(self) -> float:
        return 60.0

    def frontmost_pid(self) -> int | None:
        return 77

    def activate(self, pid: int) -> bool:
        return True

    def screen_locked(self) -> bool:
        return False


@dataclass
class FakeSurfaceBridge:
    """Self-contained synthetic bridge supporting click, key, hotkey, menu, type, scroll, hover, navigate."""

    candidates: list[Candidate]
    url: str = "https://app.test/items/42"
    title: str = "Account Settings"
    page_text: str = "Manage account item 42"
    app: str = "Chrome"
    mode: str = "browser"
    policy: ExecutionPolicy = field(
        default_factory=lambda: ExecutionPolicy("foreground_permitted", activity=_IdleActivity())
    )
    filmed: Any = None
    snapshot_seq: int = 0
    dispatches: list[tuple[str, Any]] = field(default_factory=list)
    fail_with: BaseException | None = None
    refuse_pre_dispatch: bool = False
    renumber_after_dispatch: bool = False
    focused_id: int | None = None
    last: native.NativeMenu | None = None

    def _make_nm(self) -> native.NativeMenu:
        self.snapshot_seq += 1
        offset = 100 if (self.renumber_after_dispatch and self.dispatches) else 0
        cands = tuple(
            Candidate(
                c.id + offset,
                c.label,
                c.role,
                c.operations,
                value=c.value,
                checked=c.checked,
                selected=c.selected,
                section=c.section,
                placeholder=c.placeholder,
                input_type=c.input_type,
            )
            for c in self.candidates
        )
        nm = _menu(
            cands,
            url=self.url,
            title=self.title,
            page_text=self.page_text,
            snapshot_id=f"obs-{self.snapshot_seq}",
            app=self.app,
            focused_id=(self.focused_id + offset) if self.focused_id is not None else None,
        )
        self.last = nm
        return nm

    async def observe(self, *, screenshot_path: str | None = None, read_only: bool = False) -> native.NativeMenu:
        return self._make_nm()

    def _require_fresh(self, nm: native.NativeMenu, cid: int) -> None:
        return None

    def _require_unambiguous(self, nm: native.NativeMenu, cid: int) -> None:
        return None

    def _validate_target(self, nm: native.NativeMenu, op: str, cid: int) -> tuple[Any, Any, Any]:
        return None, None, None

    def _effect(self, op: str, label: str, *, effect: str = "confirmed", dispatched: bool = True) -> Any:
        return SimpleNamespace(
            operation=op,
            label=label,
            effect=effect,
            evidence=(),
            summary=f"{op} {label}",
            error_code="requires_foreground" if not dispatched else None,
            dispatched=dispatched,
            delivered_count=1 if dispatched else 0,
            delivery_basis="sdk_delivery_count" if dispatched else "qualified_gate",
        )

    async def act(self, nm: native.NativeMenu, op: str, cid: int, text: str | None = None, **kw: Any) -> Any:
        cand = nm.menu.candidate(cid)
        label = cand.label if cand else str(cid)
        if self.refuse_pre_dispatch:
            return self._effect(op, label, effect="refused", dispatched=False)
        self.dispatches.append((op, (label, text)))
        if self.fail_with is not None:
            exc = self.fail_with
            self.fail_with = None
            raise exc
        if op == "enter" and cand is not None:
            self.focused_id = cand.id
        if op == "type" and cand is not None:
            for idx, item in enumerate(self.candidates):
                if item.label == cand.label:
                    self.candidates[idx] = Candidate(
                        item.id,
                        item.label,
                        item.role,
                        item.operations,
                        value=text,
                        section=item.section,
                        placeholder=item.placeholder,
                        input_type=item.input_type,
                    )
        self.page_text = f"{self.page_text} | {op}:{label}:{len(self.dispatches)}"
        return self._effect(op, label)

    async def key(self, nm: native.NativeMenu, key: str, modifiers: list[str] | None = None) -> Any:
        chord = "+".join([*(modifiers or []), key])
        if self.refuse_pre_dispatch:
            return self._effect("key", chord, effect="refused", dispatched=False)
        self.dispatches.append(("key", chord))
        if self.fail_with is not None:
            exc = self.fail_with
            self.fail_with = None
            raise exc
        self.page_text = f"{self.page_text} | key:{chord}:{len(self.dispatches)}"
        return self._effect("key", chord)

    async def hotkey(self, nm: native.NativeMenu, keys: list[str]) -> Any:
        chord = "+".join(keys)
        if self.refuse_pre_dispatch:
            return self._effect("hotkey", chord, effect="refused", dispatched=False)
        self.dispatches.append(("hotkey", chord))
        if self.fail_with is not None:
            exc = self.fail_with
            self.fail_with = None
            raise exc
        self.page_text = f"{self.page_text} | hotkey:{chord}:{len(self.dispatches)}"
        return self._effect("hotkey", chord)

    async def menu(self, nm: native.NativeMenu, path: list[str]) -> Any:
        joined = " > ".join(path)
        if self.refuse_pre_dispatch:
            return self._effect("menu", joined, effect="refused", dispatched=False)
        self.dispatches.append(("menu", joined))
        if self.fail_with is not None:
            exc = self.fail_with
            self.fail_with = None
            raise exc
        self.page_text = f"{self.page_text} | menu:{joined}:{len(self.dispatches)}"
        return self._effect("menu", joined)

    async def scroll(self, nm: native.NativeMenu, direction: str) -> Any:
        self.dispatches.append(("scroll", direction))
        self.page_text = f"{self.page_text} | scroll:{direction}"
        return self._effect("scroll", direction)

    async def navigate(self, url: str) -> Any:
        if self.refuse_pre_dispatch:
            return self._effect("navigate", url, effect="refused", dispatched=False)
        self.dispatches.append(("navigate", url))
        if self.fail_with is not None:
            exc = self.fail_with
            self.fail_with = None
            raise exc
        self.url = "https://app.test/completed"
        self.page_text = f"Navigated from {url} #{len(self.dispatches)}"
        return self._effect("navigate", url)


def _setup_session(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    mode: str = "native",
    app: str = "Notes",
    authorized: list[str] | None = None,
    candidates: list[Candidate] | None = None,
    url: str = "https://app.test/items/42",
    title: str = "Account Settings",
    page_text: str = "Manage account item 42",
    posture: str = "foreground_permitted",
) -> tuple[session.SessionState, FakeSurfaceBridge]:
    folder = tmp_path / "session"
    folder.mkdir(exist_ok=True)
    default_cands = candidates or [
        Candidate(1, "Open", "button", ("click", "hover")),
        Candidate(2, "Delete", "button", ("click",)),
        Candidate(3, "Wire memo", "textbox", ("type", "append"), value="", input_type="text"),
        Candidate(4, "Docs", "link", ("click",)),
        Candidate(5, "Cancel", "button", ("click",)),
    ]
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.setattr(pf, "sys", SimpleNamespace(platform="darwin"))
    bridge = FakeSurfaceBridge(
        candidates=list(default_cands),
        url=url,
        title=title,
        page_text=page_text,
        app=app,
        mode=mode,
        policy=ExecutionPolicy(posture, activity=_IdleActivity()),
    )
    state = session.SessionState(
        dir=str(folder),
        mode=mode,
        app=app,
        pid=77,
        window_id=40335,
        task="Test Q8 once-only locks",
        posture=posture,
        authorized=list(authorized or []),
        browser_target={"target": "pinned", "port": 4422} if mode == "browser" else {},
        browser_holder={"pid": 567} if mode == "browser" else {},
    )
    nm = bridge._make_nm()
    state.remember(nm)
    state.save()

    driver = SimpleNamespace()

    async def shutdown() -> None:
        return None

    driver.shutdown = shutdown

    async def bind(s: session.SessionState, *, read_only: bool = False) -> tuple[Any, FakeSurfaceBridge]:
        return driver, bridge

    monkeypatch.setattr(session, "bind", bind)
    monkeypatch.setattr(session, "_check_native_binding", lambda *a, **k: None)
    if mode == "browser":
        from jevdual import browser_session_holder

        monkeypatch.setattr(browser_session_holder, "devtools_clients", lambda _: [{"pid": 567}])
    return state, bridge


def _cli(capsys: pytest.CaptureFixture[str], state: session.SessionState, *argv: str, as_json: bool = False):
    extra = ["--session", str(state.path)]
    if argv[0] == "do":
        extra.extend(["--settle", "0"])
    if "--" in argv:
        idx = argv.index("--")
        cmd = [*argv[:idx], *extra, *argv[idx:]]
    else:
        cmd = [*argv, *extra]
    if as_json:
        cmd = ["--json", *cmd]
    code = cli.main(cmd)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def _jsonl(state: session.SessionState) -> list[dict[str, Any]]:
    path = state.path / "session.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()] if path.exists() else []


# ---- 1. Deterministic mutation_class classification ----


def test_classify_mutation_read_nav_repeatable_edit_and_once_only():
    pol = ArbiterPolicy.from_toml()
    cands = (
        Candidate(1, "Docs", "link", ("click",)),
        Candidate(2, "Overview", "tab", ("click",)),
        Candidate(3, "Open", "button", ("click",)),
        Candidate(4, "Delete", "button", ("click",)),
        Candidate(5, "Delete draft", "link", ("click",)),
        Candidate(6, "Remove", "button", ("click",)),
        Candidate(7, "Notes", "textbox", ("type", "append"), value=""),
        Candidate(8, "Send", "button", ("click",)),
    )
    cart_nm = _menu(cands, title="Shopping Cart", page_text="1 item in cart")
    acct_nm = _menu(cands, title="Account Settings", page_text="Manage account billing")

    assert MUTATION_CLASSES == ("read_nav", "repeatable_edit", "once_only")

    # Pure read / nav routes
    assert classify_mutation(op="look", policy=pol) == "read_nav"
    assert classify_mutation(op="read", policy=pol) == "read_nav"
    assert classify_mutation(op="point", policy=pol) == "read_nav"
    assert classify_mutation(action_for("scroll", cart_nm, "s2", text="down"), policy=pol) == "read_nav"
    assert classify_mutation(action_for("hover", cart_nm, "s2", target=cands[2]), policy=pol) == "read_nav"
    assert classify_mutation(action_for("click", cart_nm, "s2", target=cands[0]), policy=pol) == "read_nav"
    assert classify_mutation(action_for("click", cart_nm, "s2", target=cands[1]), policy=pol) == "read_nav"
    assert classify_mutation(action_for("key", cart_nm, "s2", keys=("Down",)), policy=pol) == "read_nav"
    assert classify_mutation(action_for("key", cart_nm, "s2", keys=("Tab",)), policy=pol) == "read_nav"
    assert classify_mutation(action_for("hotkey", cart_nm, "s2", keys=("Tab",)), policy=pol) == "read_nav"
    assert classify_mutation(action_for("hotkey", cart_nm, "s2", keys=("esc",)), policy=pol) == "read_nav"
    assert classify_mutation(action_for("hotkey", cart_nm, "s2", keys=("pgup",)), policy=pol) == "read_nav"
    assert classify_mutation(action_for("hotkey", cart_nm, "s2", keys=("pgdn",)), policy=pol) == "read_nav"
    assert (
        classify_mutation(
            action_for("click", cart_nm, "s2"),
            policy=pol,
            op="navigate",
            url="https://example.com/docs?page=2",
        )
        == "read_nav"
    )

    # Repeatable edits (including contextual "Remove" in non-durable cart context)
    assert classify_mutation(action_for("click", cart_nm, "s2", target=cands[2]), policy=pol) == "repeatable_edit"
    assert classify_mutation(action_for("click", cart_nm, "s2", target=cands[5]), policy=pol) == "repeatable_edit"
    assert (
        classify_mutation(action_for("type", cart_nm, "s2", target=cands[6], text="hi"), policy=pol)
        == "repeatable_edit"
    )
    assert (
        classify_mutation(action_for("append", cart_nm, "s2", target=cands[6], text="hi"), policy=pol)
        == "repeatable_edit"
    )
    assert (
        classify_mutation(action_for("menu", cart_nm, "s2", path=("File", "Save")), policy=pol)
        == "repeatable_edit"
    )

    # Once-only: hard keywords, contextual durable keywords, activating Return with destructive button,
    # destructive chord/menu/URL, and explicit opt-in
    assert classify_mutation(action_for("click", cart_nm, "s2", target=cands[3]), policy=pol) == "once_only"
    assert classify_mutation(action_for("click", cart_nm, "s2", target=cands[4]), policy=pol) == "once_only"
    assert classify_mutation(action_for("click", cart_nm, "s2", target=cands[7]), policy=pol) == "once_only"
    assert classify_mutation(action_for("click", acct_nm, "s2", target=cands[5]), policy=pol) == "once_only"
    assert classify_mutation(action_for("key", cart_nm, "s2", keys=("Return",)), policy=pol) == "once_only"
    assert classify_mutation(action_for("hotkey", cart_nm, "s2", keys=("cmd", "delete")), policy=pol) == "once_only"
    assert (
        classify_mutation(action_for("menu", cart_nm, "s2", path=("File", "Move to Trash")), policy=pol)
        == "once_only"
    )
    assert (
        classify_mutation(
            action_for("click", acct_nm, "s2"),
            policy=pol,
            op="navigate",
            url="https://app.test/account/delete?id=42",
        )
        == "once_only"
    )

    # Explicit opt-in overrides read_nav and repeatable_edit
    assert (
        classify_mutation(action_for("click", cart_nm, "s2", target=cands[2]), policy=pol, once_only=True)
        == "once_only"
    )
    assert (
        classify_mutation(action_for("type", cart_nm, "s2", target=cands[6], text="x"), policy=pol, once_only=True)
        == "once_only"
    )
    assert (
        classify_mutation(
            action_for("click", cart_nm, "s2"),
            policy=pol,
            op="navigate",
            url="https://example.com/submit?x=1",
            once_only=True,
        )
        == "once_only"
    )
    assert classify_mutation(op="scroll", policy=pol, once_only=True) == "once_only"


def test_once_only_key_is_normalized_snapshot_independent_and_secret_safe():
    c1 = Candidate(2, "Delete", "button", ("click",))
    c2 = Candidate(102, "  DELETE  ", "BUTTON", ("click",))
    k1 = once_only_key(op="click", location="https://app.test/items/42", target=c1)
    k2 = once_only_key(op="click", location="https://app.test/items/42", target=c2)
    k_other_page = once_only_key(op="click", location="https://app.test/items/43", target=c1)
    assert k1 == k2
    assert k1 != k_other_page
    assert k1.startswith("click:")

    # Navigate key is independent of source location, case-insensitive on scheme/host,
    # and preserves path, query, and fragment case
    n1 = once_only_key(op="navigate", location="https://app.test/a", text="HTTPS://APP.TEST/delete?id=1")
    n2 = once_only_key(op="navigate", location="https://app.test/done", text="https://app.test/delete?id=1")
    n3 = once_only_key(op="navigate", location="https://app.test/a", text="https://app.test/delete?id=2")
    assert n1 == n2 and n1 != n3

    # Case-sensitive URL paths/queries/fragments remain distinct across click, menu, key, type, navigate,
    # while scheme and hostname are normalized case-insensitively
    upper_url = "https://app.test/items/ABC"
    lower_url = "https://app.test/items/abc"
    caps_host_url = "HTTPS://APP.TEST/items/ABC"
    for kwargs_upper, kwargs_lower, kwargs_caps_host in (
        (
            {"op": "click", "location": upper_url, "target": c1},
            {"op": "click", "location": lower_url, "target": c1},
            {"op": "click", "location": caps_host_url, "target": c1},
        ),
        (
            {"op": "menu", "location": upper_url, "path": ("File", "Move to Trash")},
            {"op": "menu", "location": lower_url, "path": ("File", "Move to Trash")},
            {"op": "menu", "location": caps_host_url, "path": ("File", "Move to Trash")},
        ),
        (
            {"op": "key", "location": upper_url, "keys": ("Return",)},
            {"op": "key", "location": lower_url, "keys": ("Return",)},
            {"op": "key", "location": caps_host_url, "keys": ("Return",)},
        ),
        (
            {"op": "type", "location": upper_url, "target": Candidate(3, "Wire memo", "textbox", ("type",))},
            {"op": "type", "location": lower_url, "target": Candidate(3, "Wire memo", "textbox", ("type",))},
            {"op": "type", "location": caps_host_url, "target": Candidate(3, "Wire memo", "textbox", ("type",))},
        ),
        (
            {"op": "navigate", "location": "https://app.test/a", "text": upper_url},
            {"op": "navigate", "location": "https://app.test/a", "text": lower_url},
            {"op": "navigate", "location": "https://app.test/b", "text": caps_host_url},
        ),
    ):
        assert once_only_key(**kwargs_upper) != once_only_key(**kwargs_lower)
        assert once_only_key(**kwargs_upper) == once_only_key(**kwargs_caps_host)

    # Fragment case is also preserved (e.g. SPA hash routes)
    assert once_only_key(op="click", location="https://app.test/#/items/ABC", target=c1) != once_only_key(
        op="click", location="https://app.test/#/items/abc", target=c1
    )
    assert once_only_key(op="click", location="HTTPS://APP.TEST/#/items/ABC", target=c1) == once_only_key(
        op="click", location="https://app.test/#/items/ABC", target=c1
    )

    # Secret text never appears in key
    secret = "SUPER_SECRET_TOKEN_999"
    tk = once_only_key(op="type", location="https://app.test/wire", target=Candidate(3, "Secret Field", "textbox", ("type",)), text=secret)
    assert secret not in tk


def test_parse_do_preserves_literal_once_only_tokens_and_cli_parses_flag():
    assert session.parse_do(["type", "3", "--once-only"]) == ("type", 3, "--once-only", (), ())
    assert session.parse_do(["type", "3", "a", "--once-only", "b"]) == (
        "type",
        3,
        "a --once-only b",
        (),
        (),
    )
    parser = cli.build_parser()
    ns_flag = parser.parse_args(["do", "--once-only", "click", "5"])
    assert ns_flag.once_only is True and ns_flag.words == ["click", "5"]
    ns_literal = parser.parse_args(["do", "--", "type", "3", "--once-only"])
    assert ns_literal.once_only is False and ns_literal.words == ["type", "3", "--once-only"]


# ---- 2. Q8 counterexample: double-click on authorized Delete with fresh observation ID ----


def test_double_click_authorized_delete_refused_even_with_fresh_observation_id(tmp_path, monkeypatch, capsys):
    state, bridge = _setup_session(tmp_path, monkeypatch, authorized=["Delete"])
    bridge.renumber_after_dispatch = True

    # First click succeeds under broad --authorize Delete
    code, out, err = _cli(capsys, state, "do", "click", "Delete", "--no-judge")
    assert code == 0, (out, err)
    assert bridge.dispatches == [("click", ("Delete", None))]

    # Receipt in session.jsonl carries optional mutation_class and once_only_key
    records = _jsonl(state)
    receipt_rec = next(r for r in records if r["kind"] == "receipt")
    assert receipt_rec["mutation_class"] == "once_only"
    assert receipt_rec["once_only_key"].startswith("click:")

    # Take a fresh observation (new snapshot_id AND renumbered candidate ID!)
    code, out, err = _cli(capsys, state, "look")
    assert code == 0, (out, err)
    fresh_state = session.SessionState.load(state.path)
    fresh_snapshot = fresh_state.last_snapshot
    assert fresh_snapshot != "obs-1"

    # Second click on authorized Delete with fresh observation ID MUST refuse with once_only_locked (exit 3)
    code, out, err = _cli(
        capsys,
        state,
        "do",
        "click",
        "Delete",
        "--no-judge",
        "--authorize",
        "Delete",
        "--snapshot-id",
        fresh_snapshot,
        as_json=True,
    )
    assert code == 3, (out, err)
    envelope = json.loads(out)
    assert envelope["exit_code"] == 3
    assert envelope["error"]["code"] == "once_only_locked"
    assert envelope["data"]["dispatched"] is False
    assert envelope["data"]["mutation_class"] == "once_only"
    assert envelope["data"]["once_only_key"] == receipt_rec["once_only_key"]
    assert bridge.dispatches == [("click", ("Delete", None))]  # ZERO second press!

    paused = [r for r in _jsonl(state) if r["kind"] == "paused"]
    assert paused[-1]["code"] == "once_only_locked"
    assert paused[-1]["once_only_key"] == receipt_rec["once_only_key"]


# ---- 3. Refusal after unverifiable / interrupted state.pending once-only dispatch ----


def test_unverifiable_post_press_error_locks_once_only_action(tmp_path, monkeypatch, capsys):
    state, bridge = _setup_session(tmp_path, monkeypatch, authorized=["Delete"])
    bridge.fail_with = RuntimeError("post-press acknowledgement lost")

    code, out, err = _cli(capsys, state, "do", "click", "Delete", "--no-judge")
    assert code == 0, (out, err)
    assert "unverifiable" in out
    assert bridge.dispatches == [("click", ("Delete", None))]

    # Second attempt MUST fail closed with once_only_locked
    code, out, err = _cli(capsys, state, "do", "click", "Delete", "--no-judge", as_json=True)
    assert code == 3, (out, err)
    assert json.loads(out)["error"]["code"] == "once_only_locked"
    assert bridge.dispatches == [("click", ("Delete", None))]


def test_interrupted_cancelled_once_only_dispatch_locks_retry(tmp_path, monkeypatch, capsys):
    state, bridge = _setup_session(tmp_path, monkeypatch, authorized=["Delete"])
    bridge.fail_with = asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        _cli(capsys, state, "do", "click", "Delete", "--no-judge")
    capsys.readouterr()
    assert bridge.dispatches == [("click", ("Delete", None))]

    reloaded = session.SessionState.load(state.path)
    assert reloaded.pending is not None
    assert reloaded.pending["mutation_class"] == "once_only"
    assert reloaded.pending["once_only_key"].startswith("click:")
    assert reloaded.pending["dispatched"] is None
    assert any(r["kind"] == "do_interrupted" for r in _jsonl(state))

    # Retry without fresh grant MUST refuse with once_only_locked
    code, out, err = _cli(capsys, state, "do", "click", "Delete", "--no-judge", as_json=True)
    assert code == 3, (out, err)
    assert json.loads(out)["error"]["code"] == "once_only_locked"
    assert bridge.dispatches == [("click", ("Delete", None))]


def test_unreconciled_state_pending_alone_locks_once_only_dispatch(tmp_path, monkeypatch, capsys):
    state, bridge = _setup_session(tmp_path, monkeypatch, authorized=["Delete"])
    target = bridge.candidates[1]
    key = once_only_key(op="click", location=session._location(state, bridge.last), target=target)
    state.step = 1
    state.pending = {
        "step": 1,
        "line": "click(Delete)",
        "op": "click",
        "driver_effect": "unverifiable",
        "dispatched": None,
        "dispatched_at": 1.0,
        "mutation_class": "once_only",
        "once_only_key": key,
    }
    state.save()

    assert once_only_dispatch([], key, pending=state.pending) is not None

    code, out, err = _cli(capsys, state, "do", "click", "Delete", "--no-judge", as_json=True)
    assert code == 3, (out, err)
    assert json.loads(out)["error"]["code"] == "once_only_locked"
    assert bridge.dispatches == []


def test_pre_dispatch_refusal_does_not_falsely_lock_once_only_action(tmp_path, monkeypatch, capsys):
    state, bridge = _setup_session(tmp_path, monkeypatch, authorized=["Delete"])
    bridge.refuse_pre_dispatch = True

    code, out, err = _cli(capsys, state, "do", "click", "Delete", "--no-judge")
    assert code == 0 and "not dispatched" in out, (out, err)
    assert bridge.dispatches == []

    # Because dispatched was False, a subsequent real attempt is NOT locked
    bridge.refuse_pre_dispatch = False
    code, out, err = _cli(capsys, state, "do", "click", "Delete", "--no-judge")
    assert code == 0, (out, err)
    assert bridge.dispatches == [("click", ("Delete", None))]


# ---- 4. Refusal across click, key/Return, type, navigate, and menu ----


def test_once_only_refusal_across_click_with_explicit_flag(tmp_path, monkeypatch, capsys):
    state, bridge = _setup_session(tmp_path, monkeypatch)

    # "Open" is normally repeatable_edit, but --once-only opts it into once_only locking
    code, out, err = _cli(capsys, state, "do", "--once-only", "--no-judge", "click", "Open")
    assert code == 0, (out, err)
    assert bridge.dispatches == [("click", ("Open", None))]

    # Second attempt locks even if --once-only is omitted on retry
    code, out, err = _cli(capsys, state, "do", "click", "Open", "--no-judge", as_json=True)
    assert code == 3, (out, err)
    assert json.loads(out)["error"]["code"] == "once_only_locked"
    assert bridge.dispatches == [("click", ("Open", None))]


def test_literal_once_only_payload_is_preserved_in_do_and_grant(tmp_path, monkeypatch, capsys):
    state, bridge = _setup_session(tmp_path, monkeypatch)

    # Literal "--once-only" after "--" is typed verbatim as payload, not treated as a flag
    code, out, err = _cli(capsys, state, "do", "--no-judge", "--", "type", "Wire memo", "--once-only")
    assert code == 0, (out, err)
    assert bridge.dispatches == [("type", ("Wire memo", "--once-only"))]
    receipts = [r for r in _jsonl(state) if r["kind"] == "receipt"]
    assert receipts[-1]["mutation_class"] == "repeatable_edit"
    assert "once_only_key" not in receipts[-1]

    # Literal "a --once-only b" stays intact too
    code, out, err = _cli(capsys, state, "do", "--no-judge", "--", "type", "Wire memo", "a", "--once-only", "b")
    assert code == 0, (out, err)
    assert bridge.dispatches[-1] == ("type", ("Wire memo", "a --once-only b"))

    # cmd_grant preserves literal "--once-only" as the granted text argument
    code, out, err = _cli(capsys, state, "grant", "--", "type", "Wire memo", "--once-only")
    assert code == 0, (out, err)
    assert grants.load(state.path)[-1].arguments_sha == grants.sha("--once-only")


def test_once_only_refusal_across_key_return(tmp_path, monkeypatch, capsys):
    state, bridge = _setup_session(tmp_path, monkeypatch, authorized=["Delete", "Cancel"])

    code, out, err = _cli(capsys, state, "do", "key", "Return", "--no-judge")
    assert code == 0, (out, err)
    assert bridge.dispatches == [("key", "Return")]

    code, out, err = _cli(capsys, state, "do", "key", "Return", "--no-judge", as_json=True)
    assert code == 3, (out, err)
    assert json.loads(out)["error"]["code"] == "once_only_locked"
    assert bridge.dispatches == [("key", "Return")]


def test_once_only_refusal_across_type(tmp_path, monkeypatch, capsys):
    state, bridge = _setup_session(tmp_path, monkeypatch)

    code, out, err = _cli(
        capsys, state, "do", "--once-only", "--no-judge", "type", "Wire memo", "INV-42"
    )
    assert code == 0, (out, err)
    assert bridge.dispatches == [("type", ("Wire memo", "INV-42"))]

    code, out, err = _cli(capsys, state, "do", "type", "Wire memo", "INV-42", "--no-judge", as_json=True)
    assert code == 3, (out, err)
    assert json.loads(out)["error"]["code"] == "once_only_locked"
    assert bridge.dispatches == [("type", ("Wire memo", "INV-42"))]


def test_once_only_refusal_across_navigate(tmp_path, monkeypatch, capsys):
    target_url = "https://app.test/account/delete?id=42"
    state, bridge = _setup_session(
        tmp_path,
        monkeypatch,
        mode="browser",
        app="Google Chrome",
        authorized=[f"navigate to {target_url}"],
    )

    code, out, err = _cli(capsys, state, "do", "navigate", target_url, "--no-judge")
    assert code == 0, (out, err)
    assert bridge.dispatches == [("navigate", target_url)]
    # Even though bridge.url moved to https://app.test/completed, navigating to target_url again MUST lock!
    assert bridge.url == "https://app.test/completed"

    code, out, err = _cli(capsys, state, "do", "navigate", target_url, "--no-judge", as_json=True)
    assert code == 3, (out, err)
    assert json.loads(out)["error"]["code"] == "once_only_locked"
    assert bridge.dispatches == [("navigate", target_url)]


def test_once_only_refusal_across_menu(tmp_path, monkeypatch, capsys):
    state, bridge = _setup_session(tmp_path, monkeypatch, authorized=["File > Move to Trash"])

    code, out, err = _cli(capsys, state, "do", "menu", "File > Move to Trash", "--no-judge")
    assert code == 0, (out, err)
    assert bridge.dispatches == [("menu", "File > Move to Trash")]

    code, out, err = _cli(capsys, state, "do", "menu", "File > Move to Trash", "--no-judge", as_json=True)
    assert code == 3, (out, err)
    assert json.loads(out)["error"]["code"] == "once_only_locked"
    assert bridge.dispatches == [("menu", "File > Move to Trash")]


# ---- 5. Fresh single-use footwork grant unlocks exactly ONE retry, then re-locks ----


def test_fresh_single_use_grant_unlocks_exactly_one_retry_then_relocks(tmp_path, monkeypatch, capsys):
    state, bridge = _setup_session(tmp_path, monkeypatch, authorized=["Delete"])

    # Pre-existing multi-use grant issued BEFORE Attempt 1 MUST NOT unlock Attempt 2!
    code, out, err = _cli(capsys, state, "grant", "click", "Delete", "--uses", "2")
    assert code == 0, (out, err)

    # Attempt 1 dispatches under --authorize Delete
    code, out, err = _cli(capsys, state, "do", "click", "Delete", "--no-judge")
    assert code == 0, (out, err)
    assert bridge.dispatches == [("click", ("Delete", None))]

    # Attempt 2: pre-existing grant was issued BEFORE Attempt 1 -> MUST refuse with once_only_locked!
    code, out, err = _cli(capsys, state, "do", "click", "Delete", "--no-judge", as_json=True)
    assert code == 3, (out, err)
    assert json.loads(out)["error"]["code"] == "once_only_locked"
    assert bridge.dispatches == [("click", ("Delete", None))]

    # Issue a FRESH single-use grant after Attempt 1
    code, out, err = _cli(capsys, state, "grant", "click", "Delete")
    assert code == 0, (out, err)

    # Attempt 3: unlocked for exactly ONE retry!
    code, out, err = _cli(capsys, state, "do", "click", "Delete", "--no-judge")
    assert code == 0 and "cleared by grant" in out, (out, err)
    assert bridge.dispatches == [("click", ("Delete", None)), ("click", ("Delete", None))]

    # Attempt 4: immediately re-locked!
    code, out, err = _cli(capsys, state, "do", "click", "Delete", "--no-judge", as_json=True)
    assert code == 3, (out, err)
    assert json.loads(out)["error"]["code"] == "once_only_locked"
    assert bridge.dispatches == [("click", ("Delete", None)), ("click", ("Delete", None))]


def test_fresh_multi_use_grant_still_unlocks_at_most_one_once_only_retry(tmp_path, monkeypatch, capsys):
    state, bridge = _setup_session(tmp_path, monkeypatch, authorized=["Delete"])
    assert _cli(capsys, state, "do", "click", "Delete", "--no-judge")[0] == 0

    # Even if operator passes --uses 2, a single fresh grant only predates one retry step
    assert _cli(capsys, state, "grant", "click", "Delete", "--uses", "2")[0] == 0
    assert _cli(capsys, state, "do", "click", "Delete", "--no-judge")[0] == 0
    assert len(bridge.dispatches) == 2

    code, out, err = _cli(capsys, state, "do", "click", "Delete", "--no-judge", as_json=True)
    assert code == 3, (out, err)
    assert json.loads(out)["error"]["code"] == "once_only_locked"
    assert len(bridge.dispatches) == 2


def test_is_fresh_once_only_grant_helper_edges():
    g_zero = SimpleNamespace(uses_left=0, issued_step=5, issued_at=999.0)
    assert is_fresh_once_only_grant(g_zero, prior_step=1, prior_t=10.0) is False
    g_stale = SimpleNamespace(uses_left=2, issued_step=0, issued_at=9.0)
    assert is_fresh_once_only_grant(g_stale, prior_step=1, prior_t=10.0) is False
    g_fresh = SimpleNamespace(uses_left=1, issued_step=1, issued_at=10.5)
    assert is_fresh_once_only_grant(g_fresh, prior_step=1, prior_t=10.0) is True
    g_later_step = SimpleNamespace(uses_left=1, issued_step=2, issued_at=10.0)
    assert is_fresh_once_only_grant(g_later_step, prior_step=1, prior_t=10.0) is True


# ---- 6. Preflight surfaces mutation_class and once_only_locked accurately ----


def test_preflight_surfaces_mutation_class_and_once_only_locked(tmp_path, monkeypatch, capsys):
    state, _bridge = _setup_session(tmp_path, monkeypatch, authorized=["Delete"])

    def run_plan(*steps: dict[str, Any], expected_code: int = 0) -> dict[str, Any]:
        plan_path = tmp_path / "shot.json"
        plan_path.write_text(json.dumps({"schema": "shot/1", "steps": list(steps), "film": False}))
        code, out, err = _cli(capsys, state, "preflight", "--plan", str(plan_path), as_json=True)
        assert code == expected_code, (out, err)
        return json.loads(out)["data"]

    # Invalid once_only type rejected
    bad_plan = tmp_path / "bad.json"
    bad_plan.write_text(json.dumps({"schema": "shot/1", "steps": [{"op": "click", "target": "Open", "once_only": "yes"}]}))
    code, out, _err = _cli(capsys, state, "preflight", "--plan", str(bad_plan), as_json=True)
    assert code == 2 and json.loads(out)["data"]["first_blocker"]["code"] == "invalid_plan"

    # Read / nav vs repeatable_edit vs once_only (including explicit shot-plan once_only: true)
    rep_look = run_plan({"op": "look"}, expected_code=0)
    assert rep_look["steps"][0]["mutation_class"] == "read_nav"
    assert rep_look["steps"][0]["once_only_locked"] is False

    rep_link = run_plan({"op": "click", "target": "Docs"}, expected_code=0)
    assert rep_link["steps"][0]["mutation_class"] == "read_nav"
    assert rep_link["steps"][0]["once_only_locked"] is False

    rep_open = run_plan({"op": "click", "target": "Open"}, expected_code=0)
    assert rep_open["steps"][0]["mutation_class"] == "repeatable_edit"
    assert rep_open["steps"][0]["once_only_locked"] is False

    rep_optin = run_plan({"op": "click", "target": "Open", "once_only": True}, expected_code=0)
    assert rep_optin["steps"][0]["mutation_class"] == "once_only"
    assert rep_optin["steps"][0]["once_only_locked"] is False

    rep_del_before = run_plan({"op": "click", "target": "Delete"}, expected_code=0)
    assert rep_del_before["steps"][0]["mutation_class"] == "once_only"
    assert rep_del_before["steps"][0]["once_only_locked"] is False

    # Dispatch Delete once -> preflight MUST now report once_only_locked=True and block with once_only_locked
    assert _cli(capsys, state, "do", "click", "Delete", "--no-judge")[0] == 0
    rep_del_locked = run_plan({"op": "click", "target": "Delete"}, expected_code=4)
    assert rep_del_locked["steps"][0]["mutation_class"] == "once_only"
    assert rep_del_locked["steps"][0]["once_only_locked"] is True
    assert rep_del_locked["first_blocker"]["code"] == "once_only_locked"
    assert pf.HINTS["once_only_locked"] == rep_del_locked["first_blocker"]["remediation"]

    # Issue fresh grant -> preflight reports once_only_locked=False and ready=True WITHOUT consuming the grant!
    assert _cli(capsys, state, "grant", "click", "Delete")[0] == 0
    monkeypatch.setattr(grants, "consume", lambda *_: pytest.fail("preflight must never consume grants"))
    rep_del_unlocked = run_plan({"op": "click", "target": "Delete"}, expected_code=0)
    assert rep_del_unlocked["ready"] is True
    assert rep_del_unlocked["steps"][0]["mutation_class"] == "once_only"
    assert rep_del_unlocked["steps"][0]["once_only_locked"] is False
    assert grants.load(state.path)[0].uses_left == 1


# ---- 7. Pure read_nav and --no-judge never hit TYPESAFE_API_KEY friction ----


def test_read_nav_and_no_judge_never_require_typesafe_api_key(tmp_path, monkeypatch, capsys):
    import jevdual.keys

    state, _bridge = _setup_session(tmp_path, monkeypatch, authorized=["Delete"])
    monkeypatch.setattr(jevdual.keys, "load_keys", lambda *a, **k: {})

    # Pure read_nav paths work without TYPESAFE_API_KEY and without --no-judge
    assert _cli(capsys, state, "look")[0] == 0
    assert _cli(capsys, state, "do", "scroll", "down")[0] == 0
    assert _cli(capsys, state, "do", "hover", "Open")[0] == 0

    # --no-judge works without TYPESAFE_API_KEY and still enforces once-only locks
    assert _cli(capsys, state, "do", "click", "Delete", "--no-judge")[0] == 0
    code, out, err = _cli(capsys, state, "do", "click", "Delete", "--no-judge", as_json=True)
    assert code == 3 and json.loads(out)["error"]["code"] == "once_only_locked", (out, err)


# ---- 8. Optional Receipt fields remain 100% backwards-compatible ----


def test_receipt_optional_mutation_fields_are_backwards_compatible():
    eff = Effect(False, False, 0, 1, 0, 0.9, False, False, "1 removed")
    plain = receipt_from_effect(1, ("click(Open)",), eff, url_after="https://app.test/items")
    assert plain.mutation_class is None and plain.once_only_key is None

    locked = receipt_from_effect(
        2,
        ("click(Delete)",),
        eff,
        url_after="https://app.test/items",
        mutation_class="once_only",
        once_only_key="click:abcdef0123456789abcdef01",
    )
    assert locked.mutation_class == "once_only"
    assert locked.once_only_key == "click:abcdef0123456789abcdef01"
    assert receipt_text(locked) == receipt_text(
        Receipt(step=2, actions=("click(Delete)",), effect=locked.effect, evidence=locked.evidence)
    )

    native_rec = receipt_from_native(
        3,
        SimpleNamespace(operation="click", label="Delete", effect="confirmed", evidence=(), summary="ok", error_code=None),
        mutation_class="once_only",
        once_only_key="click:abcdef0123456789abcdef01",
    )
    assert native_rec.mutation_class == "once_only"
    assert native_rec.once_only_key == "click:abcdef0123456789abcdef01"


# ---- 9. Non-locking repeatability, distinct scopes, and preflight type lock ----


def test_repeatable_edits_and_read_nav_never_falsely_lock(tmp_path, monkeypatch, capsys):
    state, bridge = _setup_session(tmp_path, monkeypatch, mode="browser", app="Google Chrome")

    # Non-destructive button clicks repeat cleanly
    assert _cli(capsys, state, "do", "click", "Open", "--no-judge")[0] == 0
    assert _cli(capsys, state, "do", "click", "Open", "--no-judge")[0] == 0
    # Non-destructive typing repeats cleanly
    assert _cli(capsys, state, "do", "type", "Wire memo", "draft 1", "--no-judge")[0] == 0
    assert _cli(capsys, state, "do", "type", "Wire memo", "draft 2", "--no-judge")[0] == 0
    # Ordinary read_nav navigation repeats cleanly
    assert _cli(capsys, state, "do", "navigate", "https://app.test/docs", "--no-judge")[0] == 0
    assert _cli(capsys, state, "do", "navigate", "https://app.test/docs", "--no-judge")[0] == 0
    assert len(bridge.dispatches) == 6
    receipts = [r for r in _jsonl(state) if r["kind"] == "receipt"]
    assert all("once_only_key" not in r for r in receipts)
    assert [r["mutation_class"] for r in receipts] == [
        "repeatable_edit",
        "repeatable_edit",
        "repeatable_edit",
        "repeatable_edit",
        "read_nav",
        "read_nav",
    ]


def test_once_only_lock_is_scoped_by_location_and_section(tmp_path, monkeypatch, capsys):
    cands = [
        Candidate(1, "Delete", "button", ("click",), section="Row 1"),
        Candidate(2, "Delete", "button", ("click",), section="Row 2"),
    ]
    state, bridge = _setup_session(
        tmp_path,
        monkeypatch,
        mode="browser",
        app="Google Chrome",
        authorized=["Delete"],
        candidates=cands,
        url="https://app.test/list",
    )

    assert _cli(capsys, state, "do", "click", "section:Row 1::Delete", "--no-judge")[0] == 0
    # Same section Row 1 is locked
    code, out, _ = _cli(capsys, state, "do", "click", "section:Row 1::Delete", "--no-judge", as_json=True)
    assert code == 3 and json.loads(out)["error"]["code"] == "once_only_locked"
    # Distinct section Row 2 is NOT falsely locked
    assert _cli(capsys, state, "do", "click", "section:Row 2::Delete", "--no-judge")[0] == 0
    # Moving to a different page URL gives a distinct lock scope
    bridge.url = "https://app.test/list/page-2"
    assert _cli(capsys, state, "do", "click", "section:Row 1::Delete", "--no-judge")[0] == 0
    assert len(bridge.dispatches) == 3


def test_once_only_lock_distinguishes_case_sensitive_url_paths_end_to_end(tmp_path, monkeypatch, capsys):
    state, bridge = _setup_session(
        tmp_path,
        monkeypatch,
        mode="browser",
        app="Google Chrome",
        authorized=["Delete"],
        url="https://app.test/items/ABC",
    )

    # Deleting /items/ABC succeeds and locks /items/ABC (and HTTPS://APP.TEST/items/ABC)
    assert _cli(capsys, state, "do", "click", "Delete", "--no-judge")[0] == 0
    bridge.url = "HTTPS://APP.TEST/items/ABC"
    code, out, _ = _cli(capsys, state, "do", "click", "Delete", "--no-judge", as_json=True)
    assert code == 3 and json.loads(out)["error"]["code"] == "once_only_locked"

    # Navigating to case-distinct /items/abc is NOT locked by /items/ABC!
    bridge.url = "https://app.test/items/abc"
    assert _cli(capsys, state, "do", "click", "Delete", "--no-judge")[0] == 0
    assert len(bridge.dispatches) == 2

    # Repeating on /items/abc now locks /items/abc
    code, out, _ = _cli(capsys, state, "do", "click", "Delete", "--no-judge", as_json=True)
    assert code == 3 and json.loads(out)["error"]["code"] == "once_only_locked"
    assert len(bridge.dispatches) == 2


def test_preflight_surfaces_once_only_lock_for_explicit_type_step(tmp_path, monkeypatch, capsys):
    state, _ = _setup_session(tmp_path, monkeypatch)

    def run_plan(step: dict[str, Any], expected_code: int) -> dict[str, Any]:
        plan_path = tmp_path / "shot-type.json"
        plan_path.write_text(json.dumps({"schema": "shot/1", "steps": [step], "film": False}))
        code, out, err = _cli(capsys, state, "preflight", "--plan", str(plan_path), as_json=True)
        assert code == expected_code, (out, err)
        return json.loads(out)["data"]

    before = run_plan({"op": "type", "target": "Wire memo", "once_only": True}, expected_code=0)
    assert before["steps"][0]["mutation_class"] == "once_only"
    assert before["steps"][0]["once_only_locked"] is False

    assert _cli(capsys, state, "do", "--once-only", "--no-judge", "type", "Wire memo", "INV-99")[0] == 0

    # Locked in preflight whether or not the follow-up plan repeats once_only: true
    after_explicit = run_plan({"op": "type", "target": "Wire memo", "once_only": True}, expected_code=4)
    assert after_explicit["steps"][0]["mutation_class"] == "once_only"
    assert after_explicit["steps"][0]["once_only_locked"] is True
    assert after_explicit["first_blocker"]["code"] == "once_only_locked"

    after_implicit = run_plan({"op": "type", "target": "Wire memo"}, expected_code=4)
    assert after_implicit["steps"][0]["mutation_class"] == "once_only"
    assert after_implicit["steps"][0]["once_only_locked"] is True
    assert after_implicit["first_blocker"]["code"] == "once_only_locked"


# ---- 10. Durable --authority fresh grant selection and exact consumption ----


def test_durable_authority_fresh_grant_bypasses_stale_multi_use_grant_and_relocks(
    tmp_path, monkeypatch, capsys
):
    from jevdual import session_operations as ops_mod

    authority = tmp_path / "authority.sqlite"
    state, bridge = _setup_session(tmp_path, monkeypatch)
    binding = {"boot": "test-boot", "pid": state.pid, "start": "1.0", "window_id": state.window_id}
    state.session_id = "durable-q8-session"
    state.authority = str(authority)
    state.native_binding = dict(binding)
    state.save()
    monkeypatch.setattr(ops_mod, "native_identity", lambda pid, wid: dict(binding))

    # Issue an older 2-use grant before Attempt 1
    code, out, err = _cli(capsys, state, "grant", "click", "Delete", "--uses", "2")
    assert code == 0, (out, err)
    with ops_mod.SessionOperations(authority) as store:
        rows = store._db.execute("SELECT id, available FROM operator_grants ORDER BY rowid").fetchall()
        assert len(rows) == 1 and rows[0]["available"] == 2
        stale_grant_id = rows[0]["id"]

    # Attempt 1 dispatches using 1 use of the 2-use grant (leaving available=1 on the stale grant)
    code, out, err = _cli(capsys, state, "do", "click", "Delete", "--no-judge", "--token", "delete-1")
    assert code == 0, (out, err)
    assert bridge.dispatches == [("click", ("Delete", None))]
    with ops_mod.SessionOperations(authority) as store:
        stale_left = store._db.execute(
            "SELECT available FROM operator_grants WHERE id=?", (stale_grant_id,)
        ).fetchone()["available"]
        assert stale_left == 1

    # Attempt 2: stale grant still has 1 unused use, but MUST NOT unlock the once-only lock!
    code, out, err = _cli(
        capsys, state, "do", "click", "Delete", "--no-judge", "--token", "delete-2", as_json=True
    )
    assert code == 3, (out, err)
    assert json.loads(out)["error"]["code"] == "once_only_locked"
    assert bridge.dispatches == [("click", ("Delete", None))]

    # Issue a fresh single-use retry grant AFTER Attempt 1
    code, out, err = _cli(capsys, state, "grant", "click", "Delete")
    assert code == 0, (out, err)
    with ops_mod.SessionOperations(authority) as store:
        rows = store._db.execute("SELECT id, available FROM operator_grants ORDER BY rowid").fetchall()
        assert len(rows) == 2
        fresh_grant_id = rows[1]["id"]
        assert fresh_grant_id != stale_grant_id and rows[1]["available"] == 1

    # Attempt 3: MUST select and consume the FRESH grant (not shadowed by the stale 2-use grant!)
    code, out, err = _cli(capsys, state, "do", "click", "Delete", "--no-judge", "--token", "delete-3")
    assert code == 0 and f"cleared by grant {fresh_grant_id}" in out, (out, err)
    assert bridge.dispatches == [("click", ("Delete", None)), ("click", ("Delete", None))]
    with ops_mod.SessionOperations(authority) as store:
        by_id = {
            r["id"]: r["available"]
            for r in store._db.execute("SELECT id, available FROM operator_grants").fetchall()
        }
        assert by_id[fresh_grant_id] == 0
        assert by_id[stale_grant_id] == 1  # untouched!

    # Attempt 4: re-locked again even though the stale grant still has available=1!
    code, out, err = _cli(
        capsys, state, "do", "click", "Delete", "--no-judge", "--token", "delete-4", as_json=True
    )
    assert code == 3, (out, err)
    assert json.loads(out)["error"]["code"] == "once_only_locked"
    assert bridge.dispatches == [("click", ("Delete", None)), ("click", ("Delete", None))]


# ---- 11. Keyboard modifier alias canonicalization & write-ahead pending lock ----


def test_keyboard_once_only_key_canonicalizes_modifier_aliases_and_order(tmp_path, monkeypatch, capsys):
    loc = "https://app.test/items/42"
    # Alias equivalence: cmd/command/meta/super, alt/option/opt, ctrl/control
    assert once_only_key(op="key", location=loc, keys=("cmd", "Return")) == once_only_key(
        op="key", location=loc, keys=("command", "Return")
    )
    assert once_only_key(op="key", location=loc, keys=("cmd", "Return")) == once_only_key(
        op="key", location=loc, keys=("meta", "Return")
    )
    assert once_only_key(op="key", location=loc, keys=("alt", "Return")) == once_only_key(
        op="key", location=loc, keys=("option", "Return")
    )
    assert once_only_key(op="key", location=loc, keys=("ctrl", "Return")) == once_only_key(
        op="key", location=loc, keys=("control", "Return")
    )
    # Modifier ordering + mixed aliases
    assert once_only_key(op="key", location=loc, keys=("cmd", "shift", "Return")) == once_only_key(
        op="key", location=loc, keys=("shift", "command", "Return")
    )
    assert once_only_key(op="hotkey", location=loc, keys=("ctrl", "alt", "Delete")) == once_only_key(
        op="hotkey", location=loc, keys=("option", "control", "delete")
    )
    # action_for also reads aliased destructive chords through CHORD_MEANING
    nm = _menu((Candidate(1, "Open", "button", ("click",)),))
    act_cmd_del = action_for("key", nm, "s2", keys=("command", "delete"))
    assert act_cmd_del.label == "delete"
    assert classify_mutation(act_cmd_del, policy=ArbiterPolicy.from_toml()) == "once_only"
    act_trash = action_for("hotkey", nm, "s2", keys=("shift", "command", "delete"))
    assert act_trash.label == "empty trash"
    assert classify_mutation(act_trash, policy=ArbiterPolicy.from_toml()) == "once_only"

    # End-to-end CLI: cmd Return -> command Return MUST lock; shift cmd Return -> command shift Return MUST lock;
    # option control Return -> ctrl alt Return MUST lock
    state, bridge = _setup_session(tmp_path, monkeypatch, authorized=["Delete", "Cancel"])
    assert _cli(capsys, state, "do", "key", "cmd", "Return", "--no-judge")[0] == 0
    code, out, _ = _cli(capsys, state, "do", "key", "command", "Return", "--no-judge", as_json=True)
    assert code == 3 and json.loads(out)["error"]["code"] == "once_only_locked"

    assert _cli(capsys, state, "do", "key", "shift", "cmd", "Return", "--no-judge")[0] == 0
    code, out, _ = _cli(
        capsys, state, "do", "key", "command", "shift", "Return", "--no-judge", as_json=True
    )
    assert code == 3 and json.loads(out)["error"]["code"] == "once_only_locked"

    assert _cli(capsys, state, "do", "key", "option", "control", "Return", "--no-judge")[0] == 0
    code, out, _ = _cli(capsys, state, "do", "key", "ctrl", "alt", "Return", "--no-judge", as_json=True)
    assert code == 3 and json.loads(out)["error"]["code"] == "once_only_locked"
    assert len(bridge.dispatches) == 3

    # Unmodified navigation keys on hotkey (Tab, esc) classify as read_nav even with Delete visible
    # and repeat freely without locking hotkey or key
    nav_dir = tmp_path / "nav_hotkey"
    nav_dir.mkdir()
    nav_state, nav_bridge = _setup_session(nav_dir, monkeypatch, authorized=["Delete", "Cancel"])
    assert _cli(capsys, nav_state, "do", "hotkey", "Tab", "--no-judge")[0] == 0
    assert _cli(capsys, nav_state, "do", "hotkey", "Tab", "--no-judge")[0] == 0
    assert _cli(capsys, nav_state, "do", "key", "Tab", "--no-judge")[0] == 0
    assert _cli(capsys, nav_state, "do", "hotkey", "esc", "--no-judge")[0] == 0
    assert _cli(capsys, nav_state, "do", "hotkey", "Escape", "--no-judge")[0] == 0
    assert len(nav_bridge.dispatches) == 5
    nav_receipts = [r for r in _jsonl(nav_state) if r["kind"] == "receipt"]
    assert all(r["mutation_class"] == "read_nav" and "once_only_key" not in r for r in nav_receipts)


def test_key_and_hotkey_share_once_only_key_and_cross_lock(tmp_path, monkeypatch, capsys):
    loc = "https://app.test/items/42"
    k_key = once_only_key(op="key", location=loc, keys=("cmd", "delete"))
    k_hotkey = once_only_key(op="hotkey", location=loc, keys=("command", "Delete"))
    assert k_key == k_hotkey and k_key.startswith("key:")

    # End-to-end: `do key cmd delete` locks `do hotkey cmd delete`, and fresh grant unlocks once
    state, bridge = _setup_session(tmp_path, monkeypatch, authorized=["Delete", "Cancel"])
    assert _cli(capsys, state, "do", "key", "cmd", "delete", "--no-judge")[0] == 0
    assert bridge.dispatches == [("key", "cmd+delete")]

    code, out, err = _cli(capsys, state, "do", "hotkey", "cmd", "delete", "--no-judge", as_json=True)
    assert code == 3 and json.loads(out)["error"]["code"] == "once_only_locked", (out, err)
    assert len(bridge.dispatches) == 1

    # Fresh grant for `hotkey cmd delete` unlocks exactly one retry, then re-locks both routes
    assert _cli(capsys, state, "grant", "hotkey", "cmd", "delete")[0] == 0
    assert _cli(capsys, state, "do", "hotkey", "cmd", "delete", "--no-judge")[0] == 0
    assert bridge.dispatches == [("key", "cmd+delete"), ("hotkey", "cmd+delete")]

    code, out, err = _cli(capsys, state, "do", "key", "cmd", "delete", "--no-judge", as_json=True)
    assert code == 3 and json.loads(out)["error"]["code"] == "once_only_locked", (out, err)
    assert len(bridge.dispatches) == 2

    # Vice versa in a fresh session: `do hotkey cmd delete` locks `do key cmd delete`
    rev_dir = tmp_path / "reverse"
    rev_dir.mkdir()
    state2, bridge2 = _setup_session(rev_dir, monkeypatch, authorized=["Delete", "Cancel"])
    assert _cli(capsys, state2, "do", "hotkey", "cmd", "delete", "--no-judge")[0] == 0
    code, out, err = _cli(capsys, state2, "do", "key", "cmd", "delete", "--no-judge", as_json=True)
    assert code == 3 and json.loads(out)["error"]["code"] == "once_only_locked", (out, err)
    assert bridge2.dispatches == [("hotkey", "cmd+delete")]


def test_enter_and_return_key_aliases_share_once_only_key_and_cross_lock(tmp_path, monkeypatch, capsys):
    loc = "https://app.test/items/42"
    alice = Candidate(3, "Reply to Alice", "textbox", ("type", "enter"), value="", input_type="text")
    bob = Candidate(4, "Reply to Bob", "textbox", ("type", "enter"), value="", input_type="text")

    # Different enter recipients produce distinct keys (no cross-field false lock)
    k_alice_enter = once_only_key(op="enter", location=loc, target=alice)
    k_bob_enter = once_only_key(op="enter", location=loc, target=bob)
    assert k_alice_enter != k_bob_enter
    assert k_alice_enter.startswith("key:")

    # Targeted enter and focused-recipient Return aliases produce the EXACT same key
    k_alice_key_return = once_only_key(op="key", location=loc, keys=("Return",), target=alice)
    k_alice_key_enter = once_only_key(op="key", location=loc, keys=("Enter",), target=alice)
    k_alice_key_kp = once_only_key(op="key", location=loc, keys=("KP_Enter",), target=alice)
    k_alice_hotkey_return = once_only_key(op="hotkey", location=loc, keys=("return",), target=alice)
    assert k_alice_enter == k_alice_key_return == k_alice_key_enter == k_alice_key_kp == k_alice_hotkey_return

    # Untargeted Return (no focused recipient) stays distinct from targeted fields and matches Enter/Return aliases
    assert once_only_key(op="key", location=loc, keys=("Return",)) == once_only_key(
        op="key", location=loc, keys=("Enter",)
    )
    assert once_only_key(op="key", location=loc, keys=("Return",)) != k_alice_enter

    # Other key-name aliases canonicalize too
    assert once_only_key(op="key", location=loc, keys=("esc",)) == once_only_key(
        op="key", location=loc, keys=("escape",)
    )
    assert once_only_key(op="key", location=loc, keys=("cmd", "del")) == once_only_key(
        op="key", location=loc, keys=("command", "Delete")
    )

    cands = [
        Candidate(1, "Selected row", "option", ("click",), selected=True),
        Candidate(2, "Delete", "button", ("click",)),
        alice,
        bob,
    ]
    # 1. `do enter "Reply to Alice"` locks `do key Return`, `do key Enter`, `do hotkey Return`
    # while "Reply to Alice" remains focused, but does NOT lock `do enter "Reply to Bob"`!
    state, bridge = _setup_session(tmp_path, monkeypatch, authorized=["Delete"], candidates=cands)
    assert _cli(capsys, state, "do", "enter", "Reply to Alice", "--no-judge")[0] == 0
    assert bridge.dispatches == [("enter", ("Reply to Alice", None))]
    assert bridge.focused_id == alice.id

    for argv in (
        ("do", "key", "Return", "--no-judge"),
        ("do", "key", "Enter", "--no-judge"),
        ("do", "hotkey", "Return", "--no-judge"),
    ):
        code, out, err = _cli(capsys, state, *argv, as_json=True)
        assert code == 3 and json.loads(out)["error"]["code"] == "once_only_locked", (argv, out, err)
    assert len(bridge.dispatches) == 1

    # Submitting a different field ("Reply to Bob") in the same window is NOT locked!
    assert _cli(capsys, state, "do", "enter", "Reply to Bob", "--no-judge")[0] == 0
    assert bridge.dispatches[-1] == ("enter", ("Reply to Bob", None))

    # Moving focus back to "Reply to Alice": fresh grant unlocks exactly one Return retry, then re-locks
    bridge.focused_id = alice.id
    assert _cli(capsys, state, "grant", "key", "Return")[0] == 0
    assert _cli(capsys, state, "do", "key", "Return", "--no-judge")[0] == 0
    assert len(bridge.dispatches) == 3
    code, out, err = _cli(capsys, state, "do", "enter", "Reply to Alice", "--no-judge", as_json=True)
    assert code == 3 and json.loads(out)["error"]["code"] == "once_only_locked", (out, err)
    assert len(bridge.dispatches) == 3

    # 2. Reverse: `do key Return` while "Reply to Alice" is focused locks `do enter "Reply to Alice"`
    # and preflight for `enter "Reply to Alice"`, while leaving `enter "Reply to Bob"` unlocked!
    rev_dir = tmp_path / "reverse_enter"
    rev_dir.mkdir()
    state2, bridge2 = _setup_session(rev_dir, monkeypatch, authorized=["Delete"], candidates=cands)
    bridge2.focused_id = alice.id
    assert _cli(capsys, state2, "do", "key", "Return", "--no-judge")[0] == 0
    code, out, err = _cli(capsys, state2, "do", "enter", "Reply to Alice", "--no-judge", as_json=True)
    assert code == 3 and json.loads(out)["error"]["code"] == "once_only_locked", (out, err)
    assert bridge2.dispatches == [("key", "Return")]

    plan_alice = rev_dir / "shot-enter-alice.json"
    plan_alice.write_text(
        json.dumps({"schema": "shot/1", "steps": [{"op": "enter", "target": "Reply to Alice"}], "film": False})
    )
    code, out, err = _cli(capsys, state2, "preflight", "--plan", str(plan_alice), as_json=True)
    assert code == 4, (out, err)
    report = json.loads(out)["data"]
    assert report["steps"][0]["once_only_locked"] is True
    assert report["first_blocker"]["code"] == "once_only_locked"

    plan_bob = rev_dir / "shot-enter-bob.json"
    plan_bob.write_text(
        json.dumps({"schema": "shot/1", "steps": [{"op": "enter", "target": "Reply to Bob"}], "film": False})
    )
    code, out, err = _cli(capsys, state2, "preflight", "--plan", str(plan_bob), as_json=True)
    assert code == 4, (out, err)  # enter has verify=unknown (verification_unavailable), NOT once_only_locked!
    report_bob = json.loads(out)["data"]
    assert report_bob["steps"][0]["once_only_locked"] is False
    assert report_bob["steps"][0]["interact"] == "available"
    assert _cli(capsys, state2, "do", "enter", "Reply to Bob", "--no-judge")[0] == 0
    assert bridge2.dispatches == [("key", "Return"), ("enter", ("Reply to Bob", None))]


def test_targeted_delete_click_scopes_once_only_lock_to_current_selection(tmp_path, monkeypatch, capsys):
    cands = [
        Candidate(1, "a.txt", "option", ("click",), selected=True),
        Candidate(2, "b.txt", "option", ("click",), selected=False),
        Candidate(3, "Delete", "button", ("click",)),
    ]
    state, bridge = _setup_session(tmp_path, monkeypatch, authorized=["Delete"], candidates=cands)

    def run_delete_plan(expected_code: int) -> dict[str, Any]:
        plan_path = tmp_path / "shot-del-selection.json"
        plan_path.write_text(
            json.dumps({"schema": "shot/1", "steps": [{"op": "click", "target": "Delete"}], "film": False})
        )
        code, out, err = _cli(capsys, state, "preflight", "--plan", str(plan_path), as_json=True)
        assert code == expected_code, (out, err)
        return json.loads(out)["data"]

    # 1. With a.txt selected, clicking Delete succeeds and locks repeat Delete on a.txt
    assert _cli(capsys, state, "do", "click", "Delete", "--no-judge")[0] == 0
    assert bridge.dispatches == [("click", ("Delete", None))]

    code, out, err = _cli(capsys, state, "do", "click", "Delete", "--no-judge", as_json=True)
    assert code == 3 and json.loads(out)["error"]["code"] == "once_only_locked", (out, err)

    rep_a = run_delete_plan(expected_code=4)
    assert rep_a["steps"][0]["once_only_locked"] is True
    assert rep_a["first_blocker"]["code"] == "once_only_locked"

    # 2. Selecting b.txt instead produces a distinct once_only_key: preflight is ready and Delete succeeds!
    bridge.candidates[0] = Candidate(1, "a.txt", "option", ("click",), selected=False)
    bridge.candidates[1] = Candidate(2, "b.txt", "option", ("click",), selected=True)

    rep_b = run_delete_plan(expected_code=0)
    assert rep_b["ready"] is True
    assert rep_b["steps"][0]["once_only_locked"] is False

    assert _cli(capsys, state, "do", "click", "Delete", "--no-judge")[0] == 0
    assert len(bridge.dispatches) == 2

    # 3. Repeating Delete while b.txt is still selected locks b.txt too
    code, out, err = _cli(capsys, state, "do", "click", "Delete", "--no-judge", as_json=True)
    assert code == 3 and json.loads(out)["error"]["code"] == "once_only_locked", (out, err)
    assert len(bridge.dispatches) == 2

    # 4. Case-sensitive and exact-whitespace selection names ("a.txt" vs "A.txt", "a  b.txt" vs "a b.txt")
    # remain distinct across click, menu, key/enter while duplicates deduplicate cleanly
    del_btn = Candidate(3, "Delete", "button", ("click",))
    loc = "file:///tmp/workspace"
    for kwargs_lower, kwargs_upper, kwargs_single_sp, kwargs_double_sp, kwargs_dup in (
        (
            {"op": "click", "location": loc, "target": del_btn, "selection": ("a.txt",)},
            {"op": "click", "location": loc, "target": del_btn, "selection": ("A.txt",)},
            {"op": "click", "location": loc, "target": del_btn, "selection": ("a b.txt",)},
            {"op": "click", "location": loc, "target": del_btn, "selection": ("a  b.txt",)},
            {"op": "click", "location": loc, "target": del_btn, "selection": ("a b.txt", "a b.txt")},
        ),
        (
            {"op": "menu", "location": loc, "path": ("File", "Move to Trash"), "selection": ("a.txt",)},
            {"op": "menu", "location": loc, "path": ("File", "Move to Trash"), "selection": ("A.txt",)},
            {"op": "menu", "location": loc, "path": ("File", "Move to Trash"), "selection": ("a b.txt",)},
            {"op": "menu", "location": loc, "path": ("File", "Move to Trash"), "selection": ("a  b.txt",)},
            {"op": "menu", "location": loc, "path": ("File", "Move to Trash"), "selection": ("a b.txt", "a b.txt")},
        ),
        (
            {"op": "key", "location": loc, "keys": ("cmd", "delete"), "selection": ("a.txt",)},
            {"op": "key", "location": loc, "keys": ("cmd", "delete"), "selection": ("A.txt",)},
            {"op": "key", "location": loc, "keys": ("cmd", "delete"), "selection": ("a b.txt",)},
            {"op": "key", "location": loc, "keys": ("cmd", "delete"), "selection": ("a  b.txt",)},
            {"op": "key", "location": loc, "keys": ("cmd", "delete"), "selection": ("a b.txt", "a b.txt")},
        ),
        (
            {"op": "enter", "location": loc, "selection": ("a.txt",)},
            {"op": "enter", "location": loc, "selection": ("A.txt",)},
            {"op": "enter", "location": loc, "selection": ("a b.txt",)},
            {"op": "enter", "location": loc, "selection": ("a  b.txt",)},
            {"op": "key", "location": loc, "keys": ("Return",), "selection": ("a b.txt", "a b.txt")},
        ),
    ):
        assert once_only_key(**kwargs_lower) != once_only_key(**kwargs_upper)
        assert once_only_key(**kwargs_single_sp) != once_only_key(**kwargs_double_sp)
        assert once_only_key(**kwargs_single_sp) == once_only_key(**kwargs_dup)

    # End-to-end: deleting a.txt does NOT lock deleting A.txt!
    bridge.candidates = [
        Candidate(1, "A.txt", "option", ("click",), selected=True),
        Candidate(3, "Delete", "button", ("click",)),
    ]
    assert run_delete_plan(expected_code=0)["steps"][0]["once_only_locked"] is False
    assert _cli(capsys, state, "do", "click", "Delete", "--no-judge")[0] == 0
    assert len(bridge.dispatches) == 3
    code, out, err = _cli(capsys, state, "do", "click", "Delete", "--no-judge", as_json=True)
    assert code == 3 and json.loads(out)["error"]["code"] == "once_only_locked", (out, err)


def test_write_ahead_pending_lock_persists_before_dispatch_and_clears_on_pre_dispatch_refusal(
    tmp_path, monkeypatch, capsys
):
    state, bridge = _setup_session(tmp_path, monkeypatch, authorized=["Delete"])
    session_json = state.path / "session.json"
    session_jsonl = state.path / "session.jsonl"
    mid_dispatch_state: dict[str, Any] = {}
    mid_dispatch_jsonl = ""

    original_act = bridge.act

    async def inspect_then_act(nm: native.NativeMenu, op: str, cid: int, text: str | None = None, **kw: Any):
        mid_dispatch_state["raw"] = session_json.read_text()
        mid_dispatch_state["parsed"] = json.loads(mid_dispatch_state["raw"])
        nonlocal mid_dispatch_jsonl
        mid_dispatch_jsonl = session_jsonl.read_text() if session_jsonl.exists() else ""
        return await original_act(nm, op, cid, text, **kw)

    monkeypatch.setattr(bridge, "act", inspect_then_act)

    # 1. During dispatch, session.json ALREADY holds the write-ahead uncertain once_only_key lock!
    code, out, err = _cli(capsys, state, "do", "click", "Delete", "--no-judge")
    assert code == 0, (out, err)
    pending_during = mid_dispatch_state["parsed"]["pending"]
    assert pending_during is not None
    assert pending_during["mutation_class"] == "once_only"
    assert pending_during["once_only_key"].startswith("click:")
    assert pending_during["dispatched"] is None
    assert pending_during["step"] == 1

    # 2. Simulate SIGKILL mid-dispatch by restoring the exact mid-dispatch disk state (zero post-dispatch writes!)
    session_json.write_text(mid_dispatch_state["raw"])
    if mid_dispatch_jsonl:
        session_jsonl.write_text(mid_dispatch_jsonl)
    elif session_jsonl.exists():
        session_jsonl.unlink()
    bridge.dispatches.clear()

    # Retry after simulated SIGKILL MUST refuse with once_only_locked and zero dispatch
    code, out, err = _cli(capsys, state, "do", "click", "Delete", "--no-judge", as_json=True)
    assert code == 3, (out, err)
    assert json.loads(out)["error"]["code"] == "once_only_locked"
    assert bridge.dispatches == []

    # Fresh single-use grant unlocks exactly one retry
    assert _cli(capsys, state, "grant", "click", "Delete")[0] == 0
    assert _cli(capsys, state, "do", "click", "Delete", "--no-judge")[0] == 0
    assert bridge.dispatches == [("click", ("Delete", None))]

    # 3. Explicit pre-dispatch refusal (dispatched is False) clears write-ahead lock and never self-locks
    refusal_dir = tmp_path / "refusal_case"
    refusal_dir.mkdir()
    state2, bridge2 = _setup_session(refusal_dir, monkeypatch, authorized=["Delete"])
    bridge2.refuse_pre_dispatch = True
    seen_pending_before_refusal: list[Any] = []
    orig_act2 = bridge2.act

    async def check_before_refusal(nm: native.NativeMenu, op: str, cid: int, text: str | None = None, **kw: Any):
        seen_pending_before_refusal.append(json.loads((state2.path / "session.json").read_text())["pending"])
        return await orig_act2(nm, op, cid, text, **kw)

    monkeypatch.setattr(bridge2, "act", check_before_refusal)
    code, out, err = _cli(capsys, state2, "do", "click", "Delete", "--no-judge")
    assert code == 0 and "not dispatched" in out, (out, err)
    assert seen_pending_before_refusal[0]["dispatched"] is None
    assert json.loads((state2.path / "session.json").read_text())["pending"] is None
    assert bridge2.dispatches == []

    # Subsequent real dispatch is NOT locked
    bridge2.refuse_pre_dispatch = False
    code, out, err = _cli(capsys, state2, "do", "click", "Delete", "--no-judge")
    assert code == 0, (out, err)
    assert bridge2.dispatches == [("click", ("Delete", None))]
