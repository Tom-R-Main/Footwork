"""Offline unit and integration tests for opt-in deadline-paced keystroke typing cadence."""

from __future__ import annotations

import asyncio
import contextvars
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from jevdual import browser_driver, browser_target, cli, private_browser, typed_input
from jevdual.browser_driver import fast_pacing
from jevdual.performance_receipt import exact_bursts

from evals.film_take import Refused, _warm_worker, keystroke_preview, phase_evidence
from scripts.linux import portable_proof, portable_supervisor
from tests.fixtures.typed_input import PIN, URL, make_bridge, owned_take
from tests.test_persistent_pacing_guards import Field, pending


@pytest.fixture
def field(monkeypatch: pytest.MonkeyPatch) -> Field:
    monkeypatch.setattr(
        browser_target,
        "_catalog",
        lambda pid: ({k: v for k, v in PIN.items() if k != "target"}, [{"id": PIN["target"], "url": URL}]),
    )
    ops = Field()
    ops.sleep = AsyncMock()
    monkeypatch.setattr(typed_input, "asyncio", SimpleNamespace(sleep=ops.sleep, CancelledError=asyncio.CancelledError))
    return ops


def test_plan_typing_keystroke_short_words_sentence_and_rhythm() -> None:
    atlas = typed_input.plan_typing("Atlas", "keystroke")
    assert [b.text for b in atlas] == ["A", "t", "l", "a", "s"]
    assert atlas[0].boundary == "start" and atlas[0].pause_ms == 0
    assert all(95 <= b.pause_ms <= 120 for b in atlas[1:])

    lima = typed_input.plan_typing("Lima", "keystroke")
    assert [b.text for b in lima] == ["L", "i", "m", "a"]

    sentence = keystroke_preview.PREVIEW_SENTENCE
    assert sentence == "Ship the release notes today."
    plan = typed_input.plan_typing(sentence, "keystroke")
    assert len(plan) == 29
    assert "".join(b.text for b in plan) == sentence

    within_pauses = [b.pause_ms for b in plan[1:] if b.boundary == "within"]
    word_pauses = [b.pause_ms for b in plan[1:] if b.boundary == "word"]
    assert len(word_pauses) == 4  # 4 separating spaces
    assert min(within_pauses) >= 95 and max(within_pauses) <= 120
    assert len(set(within_pauses)) > 1  # subtle organic variation, not a flat metronome
    assert min(word_pauses) >= 125 and max(word_pauses) <= 145
    # Word-space target averages ~+25 ms over normal letter cadence.
    mean_within = sum(within_pauses) / len(within_pauses)
    mean_word = sum(word_pauses) / len(word_pauses)
    assert 20.0 <= (mean_word - mean_within) <= 35.0

    # Phrase punctuation and newline beats.
    punct = typed_input.plan_typing("Hi. Go\nNow", "keystroke")
    by_text = [(b.text, b.boundary, b.pause_ms) for b in punct]
    assert by_text[3] == (" ", "phrase", typed_input.KEYSTROKE_PHRASE_MS)
    assert by_text[6] == ("\n", "phrase", typed_input.KEYSTROKE_PHRASE_MS)
    assert by_text[7] == ("N", "line", typed_input.KEYSTROKE_LINE_MS)

    # Rich contenteditable attaches separating space to the next grapheme inside _editor_bursts.
    rich = typed_input._editor_bursts(typed_input.plan_typing("a b", "keystroke"))
    assert [b.text for b in rich] == ["a", " b"]

    # Registered profiles and unknown cadence validation remain untouched.
    assert "keystroke" not in typed_input.PROFILES
    with pytest.raises(ValueError, match="unknown journey typing cadence"), typed_input.typing_cadence("robotic"):
        pass


@pytest.mark.parametrize("verify_ms,expect_sleep_ms", [
    (80.0, 25.0),   # 105 ms target - 80 ms verify => ~25 ms sleep
    (130.0, None),  # 130 ms verify >= 105 ms target => sleep skipped completely
])
async def test_deadline_subtraction_math_sleeps_only_remainder_or_skips(
    field: Field, monkeypatch: pytest.MonkeyPatch, verify_ms: float, expect_sleep_ms: float | None
) -> None:
    """Explicitly prove deadline subtraction: sleep max(0, target_ms - elapsed_ms) or skip."""
    # Pick a 2-character word with burst 1 target = 105 ms cleanly via KEYSTROKE_WITHIN_MS[0] or patch index 1.
    monkeypatch.setattr(typed_input, "KEYSTROKE_WITHIN_MS", (105, 105, 105, 105, 105, 105, 105))
    clock_ns = [1_000_000_000]
    monkeypatch.setattr(typed_input.time, "monotonic_ns", lambda: clock_ns[0])

    orig_type_text = field.type_text
    orig_inspect = field.inspect_typing

    async def timed_type_text(**kwargs):
        # First burst send + immediate pointer/confirm work takes 20 ms
        clock_ns[0] += 20_000_000
        return await orig_type_text(**kwargs)

    async def timed_inspect(**kwargs):
        # Inter-burst inspect takes the remainder of verify_ms (verify_ms - 20 ms)
        if kwargs.get("expected"):
            clock_ns[0] += int((verify_ms - 20.0) * 1_000_000)
        return await orig_inspect(**kwargs)

    field.type_text = timed_type_text
    field.inspect_typing = timed_inspect

    bridge = make_bridge(field, profile="efficient")
    async with owned_take():
        with fast_pacing(), typed_input.typing_cadence("keystroke"):
            effect = await bridge.act(bridge.last, "type", 1, "Ab")

    assert effect.effect == "confirmed"
    assert [a["text"] for a in field.sent] == ["A", "b"]
    assert exact_bursts(pending(effect))
    assert effect.typing["cadence"] == "keystroke"
    assert effect.typing["profile"] == "efficient"

    awaited_s = [call.args[0] for call in field.sleep.await_args_list]
    if expect_sleep_ms is None:
        # Inter-burst sleep skipped cleanly; only the final 50 ms settle sleep ran!
        assert awaited_s == [0.05]
    else:
        assert len(awaited_s) == 2
        assert awaited_s[0] == pytest.approx(expect_sleep_ms / 1000.0, abs=1e-6)
        assert awaited_s[1] == 0.05


@pytest.mark.parametrize("fault,code", [
    ("focus", "target_unfocused"),
    ("scene", "scene_changed"),
    ("prefix", "typing_prefix_changed"),
    ("caret", "typing_caret_changed"),
    ("ownership", "ownership_revoked"),
])
@pytest.mark.parametrize("stop_after_burst", [0, 2])
async def test_keystroke_faults_fail_closed_with_exact_partial_vs_unverifiable_contract(
    field: Field, fault: str, code: str, stop_after_burst: int
) -> None:
    """Burst-0 fault emits unverifiable/unknown (verified==0); mid-word fault emits partial (verified==k)."""
    bridge = make_bridge(field, profile="efficient")
    orig_send = field.type_text

    async def inject_after_burst(**kwargs):
        reply = await orig_send(**kwargs)
        if len(field.sent) == stop_after_burst + 1:
            if fault == "focus":
                field.focused = False
            elif fault == "scene":
                bridge.scene = lambda *_a, **_kw: "window_moved"
            elif fault == "prefix":
                field.value = "TAMPERED"
            elif fault == "caret":
                field.fault = {"caret": "0"}
            elif fault == "ownership":
                claim.registry.revoke(claim.reservation)
        return reply

    field.type_text = inject_after_burst
    async with owned_take() as claim:
        with fast_pacing(), typed_input.typing_cadence("keystroke"):
            effect = await bridge.act(bridge.last, "type", 1, "Atlas")

    expected_sent = list("Atlas")[: stop_after_burst + 1]
    assert [a["text"] for a in field.sent] == expected_sent
    assert effect.error_code == code
    assert effect.dispatched is True
    assert effect.delivery == "unknown"
    assert effect.retryable is False
    assert not exact_bursts(pending(effect))
    assert bridge._last_typed is None
    assert effect.typing["acknowledged"] == stop_after_burst + 1
    assert effect.typing["verified"] == stop_after_burst

    if stop_after_burst == 0:
        assert effect.effect == "unverifiable"
        assert effect.typing["outcome"] == "unknown"
    else:
        assert effect.effect == "partial"
        assert effect.typing["outcome"] == "partial"


@pytest.mark.parametrize("fault,code", [
    ("scene", "scene_changed"),
    ("focus", "target_unfocused"),
    ("prefix", "typing_prefix_changed"),
])
async def test_keystroke_sleep_wakeup_fault_refuses_before_next_char(
    field: Field, monkeypatch: pytest.MonkeyPatch, fault: str, code: str
) -> None:
    """If scene, focus, or prefix changes during the short deadline sleep, the next character is never sent."""
    monkeypatch.setattr(typed_input, "KEYSTROKE_WITHIN_MS", (120,) * 7)
    bridge = make_bridge(field, profile="efficient")

    def inject_during_sleep(_seconds: float) -> None:
        if len(field.sent) == 1:
            if fault == "scene":
                bridge.scene = lambda *_a, **_kw: "window_occluded"
            elif fault == "focus":
                field.focused = False
            elif fault == "prefix":
                field.value += "!"

    field.sleep.side_effect = inject_during_sleep
    async with owned_take():
        with fast_pacing(), typed_input.typing_cadence("keystroke"):
            effect = await bridge.act(bridge.last, "type", 1, "Atlas")

    assert [a["text"] for a in field.sent] == ["A"]
    assert effect.error_code == code
    # Burst 0 was verified before the sleep, so stopping before burst 1 is cleanly partial (verified==1).
    assert effect.typing["verified"] == 1 and effect.typing["acknowledged"] == 1
    assert effect.effect == effect.typing["outcome"] == "partial"


async def test_private_and_password_fields_stay_unpaced_under_keystroke(field: Field, monkeypatch: pytest.MonkeyPatch) -> None:
    # 1. secret=True and role="password" bypass type_filmed/plan_typing completely.
    for role, secret in (("textbox", True), ("password", False)):
        field.sent.clear()
        field.probes.clear()
        bridge = make_bridge(field, profile="efficient", role=role)
        monkeypatch.setattr(typed_input, "plan_typing", lambda *a: pytest.fail("private input must stay unpaced"))
        async with owned_take():
            with fast_pacing(), typed_input.typing_cadence("keystroke"):
                await bridge.act(bridge.last, "type", 1, "Secret123", secret=secret)
        assert not field.probes and [a["text"] for a in field.sent] == ["Secret123"]

    # 2. private_grant tab ignores scoped keystroke cadence and keeps efficient 1-burst typing.
    monkeypatch.undo()
    monkeypatch.setattr(
        browser_target,
        "_catalog",
        lambda pid: ({k: v for k, v in PIN.items() if k != "target"}, [{"id": PIN["target"], "url": URL}]),
    )
    monkeypatch.setattr(typed_input, "asyncio", SimpleNamespace(sleep=field.sleep, CancelledError=asyncio.CancelledError))
    field.sent.clear()
    field.value = ""
    bridge = make_bridge(field, profile="efficient")
    bridge.target_pin["private_grant"] = "grant-1"

    async def _private_resolve(_pid, *, url=None, expected=None):
        return dict(expected or bridge.target_pin), url or URL

    monkeypatch.setattr(private_browser, "resolve", _private_resolve)
    async with owned_take():
        with fast_pacing(), typed_input.typing_cadence("keystroke"):
            effect = await bridge.act(bridge.last, "type", 1, "Atlas")
    assert effect.effect == "confirmed"
    assert [a["text"] for a in field.sent] == ["Atlas"]
    assert "cadence" not in effect.typing


async def test_sentence_preview_helper_compares_pflow_pmixed_pkeystroke(field: Field) -> None:
    plans = keystroke_preview.plan_sentence_preview()
    assert 1 < plans["pflow"]["bursts"] < plans["pmixed"]["bursts"] < 29
    assert plans["pkeystroke"]["bursts"] == 29

    observed_bursts: dict[str, int] = {}
    for arm in keystroke_preview.PREVIEW_ARMS:
        field.sent.clear()
        field.probes.clear()
        field.value = ""
        bridge = make_bridge(field, profile="efficient")
        async with owned_take():
            res = await keystroke_preview.measure_sentence_typing(bridge, bridge.last, 1, arm=arm)
        assert res["effect"].effect == "confirmed"
        assert res["exact_bursts"] is True
        assert field.value == keystroke_preview.PREVIEW_SENTENCE
        observed_bursts[arm] = res["bursts"]

    assert observed_bursts["pflow"] == plans["pflow"]["bursts"]
    assert observed_bursts["pmixed"] == plans["pmixed"]["bursts"]
    assert observed_bursts["pkeystroke"] == 29


def test_pkeystroke_mode_wiring_proof_and_phase_evidence(monkeypatch: pytest.MonkeyPatch) -> None:
    for mode in ("capture_pkeystroke_harbor", "capture_pkeystroke_folio"):
        assert mode in portable_supervisor.PKEYSTROKE_MODES
        assert mode in portable_supervisor.PERSISTENT_MODES
        assert mode in portable_supervisor.FLOW_MODES
        assert mode in portable_supervisor.MODES
        assert portable_supervisor.capture_profile(mode) == "efficient"

    script = (Path(__file__).resolve().parents[1] / "scripts/linux/portable_browser.sh").read_text(encoding="utf-8")
    for mode in ("capture_pkeystroke_harbor", "capture_pkeystroke_folio"):
        assert script.count(mode) == 3

    # _warm_worker.invoke enters fast_pacing + typing_cadence("keystroke") and retires both cleanly.
    seen: list[tuple[bool, str | None, contextvars.Context]] = []

    def fake_main(_args: list[str]) -> int:
        scope = typed_input._CADENCE.get()
        seen.append((browser_driver.fast_pacing_enabled(), scope.name if scope else None, contextvars.copy_context()))
        print("{}")
        return 0

    monkeypatch.setattr(cli, "main", fake_main)
    code, reply = _warm_worker.invoke("do", [], fast=True, cadence="keystroke")
    assert code == 0 and reply == {}
    assert seen[0][0] is True and seen[0][1] == "keystroke"
    assert seen[0][2].run(browser_driver.fast_pacing_enabled) is False
    retired_scope = seen[0][2].run(typed_input._CADENCE.get)
    assert retired_scope is None or retired_scope.name is None

    # phase_evidence.summarize accepts 5 bursts for Atlas with 0..4 deadline pauses (rejects wrong burst count).
    shot = SimpleNamespace(op="type", expected="Atlas")

    def build_row(sends: int, pauses: int) -> dict[str, object]:
        t = 1000
        spans: list[list[object]] = [
            ["bind", t, t + 10], ["ready", t + 10, t + 20],
            ["targeting", t + 20, t + 40], ["targeting.authorize", t + 25, t + 35],
            ["dispatch", t + 40, t + 240],
        ]
        cur = t + 45
        for idx in range(sends):
            if idx and idx <= pauses:
                spans.append(["typing.pause", cur, cur + 5])
                cur += 5
            spans.append(["typing.send", cur, cur + 10])
            cur += 10
        spans.extend([
            ["log", t + 240, t + 250], ["result", t + 250, t + 280], ["wait.observe", t + 255, t + 270],
            ["log", t + 280, t + 290], ["confirmation", t + 290, t + 300], ["hold", t + 300, t + 310],
            ["log", t + 310, t + 320], ["release", t + 320, t + 350],
        ])
        return {"command": "do", "started_ns": t, "ended_ns": t + 350, "phases": spans}

    # Deadline skips all pauses (0 pauses) or sleeps some pauses (3 pauses) -> both valid for 5 sends!
    assert phase_evidence.summarize(build_row(5, 0), shot=shot, keystroke=True)["typing.send"] == 50
    assert phase_evidence.summarize(build_row(5, 4), shot=shot, keystroke=True)["typing.pause"] == 20
    # Wrong burst count (1 or 2 sends) fails closed!
    with pytest.raises(Refused, match="cadence_mismatch"):
        phase_evidence.summarize(build_row(2, 1), shot=shot, keystroke=True)

    # Confirm portable_proof imports PKEYSTROKE_MODES cleanly.
    assert "capture_pkeystroke_folio" in portable_proof.PKEYSTROKE_MODES
