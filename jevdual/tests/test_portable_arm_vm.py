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
