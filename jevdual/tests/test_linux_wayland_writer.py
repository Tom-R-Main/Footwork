"""Offline adversarial tests for native Wayland Hyprland LibreOffice Writer vertical (WLB2)."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any, Self

import pytest
from jevdual import linux_ax, linux_guards, linux_wayland_writer, linux_wayland_writer_cli, linux_x11
from jevdual.linux_wayland_writer import (
    HyprlandSnapshot,
    WaylandWriterRefusal,
    WriterProcessIdentity,
    WriterScratchAuthorization,
    bind_writer,
    guarded_scratch_edit,
    read_writer,
)


class _FakeWriterBus(linux_ax._Bus):
    """In-process AT-SPI bus double modelling LibreOffice Writer multi-paragraph tree."""

    def __init__(
        self,
        *,
        pid: int = 1001,
        toolkit: str = "gtk3",
        frame_title: str = "footwork-scratch.odt - LibreOffice Writer",
        paragraphs: list[str] | None = None,
        extra_app_children: dict[str, dict[str, Any]] | None = None,
    ) -> None:
        self.identity = "atspi-bus-wayland-1"
        self.pid = pid
        self.toolkit = toolkit
        self.writes: list[tuple[str, tuple[Any, ...]]] = []
        self.fail_write = False
        self.return_false_on_write = False
        self.corrupt_readback_after_write = False
        self.report_bad_char_count = False
        self.writable = True
        self.paragraphs = list(paragraphs if paragraphs is not None else ["Hello scratch", "Second line"])
        self.nodes: dict[str, dict[str, Any]] = {
            "/registry": {"role": "desktop", "children": ["/app"]},
            "/app": {"role": "application", "name": "soffice.bin", "children": ["/frame"]},
            "/frame": {
                "role": "frame",
                "name": frame_title,
                "parent": "/app",
                "frame": (0, 0, 1200, 800),  # Wayland surface-relative coordinates!
                "children": ["/panel"],
            },
            "/panel": {
                "role": "panel",
                "name": "",
                "parent": "/frame",
                "frame": (0, 40, 1200, 760),
                "children": ["/doc"],
            },
            "/doc": {
                "role": "document text",
                "name": "Document view",
                "parent": "/panel",
                "frame": (10, 50, 1180, 740),
                "children": [f"/p{i}" for i in range(len(self.paragraphs))],
            },
        }
        for i in range(len(self.paragraphs)):
            self.nodes[f"/p{i}"] = {
                "role": "paragraph",
                "name": "",
                "parent": "/doc",
                "frame": (20, 60 + i * 24, 1140, 22),
                "children": [],
            }
        if extra_app_children:
            for path, node in extra_app_children.items():
                self.nodes[path] = node
                self.nodes["/app"]["children"].append(path)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def call(
        self,
        ref: tuple[str, str],
        interface: str,
        method: str,
        signature: str = "",
        body: tuple[Any, ...] = (),
    ) -> tuple[Any, ...]:
        if ref == linux_ax._DBUS:
            if method == "GetNameOwner":
                return (":1.0" if body[0] == "org.a11y.atspi.Registry" else body[0],)
            if method == "GetConnectionUnixProcessID":
                return (self.pid if body[0] == ":1.55" else 9999,)
        path = "/registry" if ref[1] == linux_ax._ROOT[1] else ref[1]
        if path not in self.nodes:
            raise linux_ax.AXError("accessibility_reply_unavailable", f"node {path} missing")
        node = self.nodes[path]
        if method == "Get":
            if body == (linux_ax._ACCESSIBLE, "ChildCount"):
                return (("i", len(node.get("children", ()))),)
            if body == (linux_ax._ACCESSIBLE, "Parent"):
                return (("(so)", (":1.55", node["parent"])),)
            if body == (linux_ax._ACCESSIBLE, "Name"):
                return (("s", node.get("name", "")),)
            if body == (linux_ax._APPLICATION, "ToolkitName"):
                return (("s", self.toolkit),)
            if body == (linux_ax._TEXT, "CharacterCount"):
                idx = int(path.removeprefix("/p"))
                cnt = len(self.paragraphs[idx])
                if self.report_bad_char_count:
                    cnt += 1
                return (("i", cnt),)
        if method == "GetChildren":
            return ([(":1.55", c) for c in node.get("children", ())],)
        if method == "GetRoleName":
            return (node["role"],)
        if method == "GetExtents":
            return (node["frame"],)
        if method == "GetState":
            bits = ((1 << 7) | (1 << 8) | (1 << 24) | (1 << 11) | (1 << 12)) if self.writable else ((1 << 8) | (1 << 24))
            return ([node.get("state", bits), 0],)
        if method == "GetInterfaces":
            ifaces = [linux_ax._ACCESSIBLE, linux_ax._COMPONENT, linux_ax._TEXT]
            if self.writable:
                ifaces.append(linux_ax._EDITABLE)
            return (ifaces,)
        if method == "GetText":
            idx = int(path.removeprefix("/p"))
            return (self.paragraphs[idx],)
        if method == "InsertText":
            self.writes.append((method, body))
            offset, text, length = body
            if not text.isascii():
                if self.toolkit.startswith("qt"):
                    assert length == len(text.encode("utf-16-le")) // 2
                else:
                    assert length == len(text.encode("utf-8"))
            idx = int(path.removeprefix("/p"))
            if self.corrupt_readback_after_write:
                self.paragraphs[idx] = self.paragraphs[idx][:offset] + "CORRUPT"
            else:
                self.paragraphs[idx] = self.paragraphs[idx][:offset] + text + self.paragraphs[idx][offset:]
            if self.fail_write:
                raise linux_ax.AXError("accessibility_reply_unavailable", "lost reply after write")
            return (False,) if self.return_false_on_write else (True,)
        if method == "SetTextContents":
            self.writes.append((method, body))
            idx = int(path.removeprefix("/p"))
            self.paragraphs[idx] = "CORRUPT" if self.corrupt_readback_after_write else body[0]
            if self.fail_write:
                raise linux_ax.AXError("accessibility_reply_unavailable", "lost reply after write")
            return (False,) if self.return_false_on_write else (True,)
        raise AssertionError((ref, interface, method, signature, body))


def _writer_client(
    *,
    address: str = "0x55a8f1234000",
    title: str = "footwork-scratch.odt - LibreOffice Writer",
    pid: int = 1001,
    workspace_id: int = 2,
    xwayland: bool | None = False,
    app_class: str = "libreoffice-writer",
) -> linux_guards.HyprClient:
    return linux_guards.HyprClient(
        address=address,
        mapped=True,
        hidden=False,
        x=1920.0,
        y=0.0,
        width=1200.0,
        height=800.0,
        monitor=1,
        workspace_id=workspace_id,
        floating=False,
        fullscreen=False,
        focus_history_id=0,
        app_class=app_class,
        pid=pid,
        stable_id="18000011",
        xwayland=xwayland,
        initial_class="soffice.bin",
        title=title,
    )


def _proc_identity(pid: int = 1001, start: str = "0x1.abc", exe: str = "/usr/lib/libreoffice/program/soffice.bin") -> WriterProcessIdentity:
    return WriterProcessIdentity(pid=pid, start=start, executable=exe, name="soffice.bin", uid=os.getuid())


def _snapshot(
    clients: list[linux_guards.HyprClient],
    *,
    active_address: str | None = "0x55a8f1234000",
    active_workspaces: dict[int, int] | None = None,
    overlays: list[linux_guards.HyprLayerSurface] | None = None,
    locked: bool | None = False,
    instance: str = "hypr-inst-1",
    compositor_pid: int | None = 700,
) -> HyprlandSnapshot:
    return HyprlandSnapshot(
        instance=instance,
        compositor_pid=compositor_pid,
        clients=tuple(clients),
        active_workspaces=active_workspaces if active_workspaces is not None else {0: 1, 1: 2},
        active_address=active_address,
        overlay_layers=tuple(overlays or ()),
        locked=locked,
    )


def test_writer_bind_read_and_guarded_scratch_edit_without_xid(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # X11 must never be touched by the native Wayland vertical
    monkeypatch.setattr(linux_x11, "query", lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("X11 forbidden")))

    scratch_dir = tmp_path.resolve()
    scratch_file = scratch_dir / "footwork-scratch.odt"
    scratch_file.write_text("placeholder", encoding="utf-8")

    writer = _writer_client()
    # Shared soffice.bin PID also hosting Calc window -> Writer binds cleanly without confusion!
    calc = _writer_client(
        address="0x55a8f1234999",
        title="Budget.ods - LibreOffice Calc",
        app_class="libreoffice-calc",
    )
    snap = _snapshot([writer, calc])
    bus = _FakeWriterBus(
        paragraphs=["Hello scratch", "Second line"],
        extra_app_children={
            "/calc_frame": {
                "role": "frame",
                "name": "Budget.ods - LibreOffice Calc",
                "parent": "/app",
                "frame": (0, 0, 1200, 800),
                "children": [],
            }
        },
    )

    binding = bind_writer(
        hypr_snapshot_fn=lambda: snap,
        process_identity_fn=lambda pid: _proc_identity(pid),
        bus_factory=lambda: bus,
        desktop_dirs=[],
    )
    # Tagged non-XID handle invariants
    assert binding.handle.backend == "hyprland_wayland"
    assert binding.handle.xwayland is False
    assert binding.handle.address == "0x55a8f1234000"
    assert not hasattr(binding.handle, "window_id")
    assert not hasattr(binding.handle, "xid")
    assert "xid" not in binding.handle.to_dict()
    assert "window_id" not in binding.handle.to_dict()

    # Exact multi-paragraph readback
    rb = read_writer(
        binding,
        hypr_snapshot_fn=lambda: snap,
        process_identity_fn=lambda pid: _proc_identity(pid),
        bus_factory=lambda: bus,
        desktop_dirs=[],
    )
    assert rb.complete is True
    assert rb.full_text == "Hello scratch\nSecond line"
    assert len(rb.paragraphs) == 2

    # Guarded authorized scratch append (non-ASCII UTF-8 length checked for gtk3)
    auth = WriterScratchAuthorization(
        authorized=True,
        scratch_document_name="footwork-scratch.odt",
        expect_text="Hello scratch",
        paragraph_index=0,
        allowed_scratch_dir=scratch_dir,
        document_path=scratch_file,
    )
    res = guarded_scratch_edit(
        binding,
        " — café",
        auth,
        operation="append",
        hypr_snapshot_fn=lambda: snap,
        process_identity_fn=lambda pid: _proc_identity(pid),
        bus_factory=lambda: bus,
        desktop_dirs=[],
    )
    assert res.outcome == "confirmed"
    assert res.dispatched is True
    assert res.delivery_status == "sent"
    assert res.readback_matches is True
    assert res.before_text == "Hello scratch"
    assert res.after_text == "Hello scratch — café"
    assert len(bus.writes) == 1

    # Guarded authorized replace on second paragraph
    auth_replace = WriterScratchAuthorization(
        authorized=True,
        scratch_document_name="footwork-scratch.odt",
        expect_text="Second line",
        paragraph_index=1,
    )
    res2 = guarded_scratch_edit(
        binding,
        "Replaced line",
        auth_replace,
        operation="replace",
        hypr_snapshot_fn=lambda: snap,
        process_identity_fn=lambda pid: _proc_identity(pid),
        bus_factory=lambda: bus,
        desktop_dirs=[],
    )
    assert res2.outcome == "confirmed"
    assert res2.after_text == "Replaced line"
    assert len(bus.writes) == 2


def test_writer_explicit_ambiguity_workspace_focus_overlay_and_provenance_refusals() -> None:
    w1 = _writer_client(address="0x55a80001", title="DocA.odt - LibreOffice Writer")
    w2 = _writer_client(address="0x55a80002", title="DocB.odt - LibreOffice Writer")
    bus = _FakeWriterBus(frame_title="DocA.odt - LibreOffice Writer")

    # 1) Ambiguity: two Writer windows without selector -> window_ambiguous
    with pytest.raises(WaylandWriterRefusal) as exc_amb:
        bind_writer(
            hypr_snapshot_fn=lambda: _snapshot([w1, w2], active_address="0x55a80001"),
            process_identity_fn=lambda pid: _proc_identity(pid),
            bus_factory=lambda: bus,
            desktop_dirs=[],
        )
    assert exc_amb.value.code == "window_ambiguous"

    # 2) Inactive workspace -> window_not_on_active_workspace
    w_inactive = _writer_client(address="0x55a80001", workspace_id=9, title="DocA.odt - LibreOffice Writer")
    with pytest.raises(WaylandWriterRefusal) as exc_ws:
        bind_writer(
            hypr_snapshot_fn=lambda: _snapshot([w_inactive], active_address="0x55a80001"),
            process_identity_fn=lambda pid: _proc_identity(pid),
            bus_factory=lambda: bus,
            desktop_dirs=[],
        )
    assert exc_ws.value.code == "window_not_on_active_workspace"

    # 3) Unfocused window when require_focus=True -> window_not_focused
    with pytest.raises(WaylandWriterRefusal) as exc_focus:
        bind_writer(
            require_focus=True,
            hypr_snapshot_fn=lambda: _snapshot([w1], active_address="0x99999999"),
            process_identity_fn=lambda pid: _proc_identity(pid),
            bus_factory=lambda: bus,
            desktop_dirs=[],
        )
    assert exc_focus.value.code == "window_not_focused"

    # 4) Blocking overlay over focused window -> overlay_blocking
    overlay = linux_guards.HyprLayerSurface(namespace="rofi", level=3, x=2000, y=100, width=400, height=300)
    with pytest.raises(WaylandWriterRefusal) as exc_ov:
        bind_writer(
            require_focus=True,
            hypr_snapshot_fn=lambda: _snapshot([w1], active_address="0x55a80001", overlays=[overlay]),
            process_identity_fn=lambda pid: _proc_identity(pid),
            bus_factory=lambda: bus,
            desktop_dirs=[],
        )
    assert exc_ov.value.code == "overlay_blocking"

    # 5) Locked session -> desktop_locked
    with pytest.raises(WaylandWriterRefusal) as exc_lock:
        bind_writer(
            hypr_snapshot_fn=lambda: _snapshot([w1], active_address="0x55a80001", locked=True),
            process_identity_fn=lambda pid: _proc_identity(pid),
            bus_factory=lambda: bus,
            desktop_dirs=[],
        )
    assert exc_lock.value.code == "desktop_locked"

    # 6) XWayland window refused on native Wayland route -> not_native_wayland
    w_xway = _writer_client(address="0x55a80001", xwayland=True, title="DocA.odt - LibreOffice Writer")
    with pytest.raises(WaylandWriterRefusal) as exc_xway:
        bind_writer(
            hypr_snapshot_fn=lambda: _snapshot([w_xway], active_address="0x55a80001"),
            process_identity_fn=lambda pid: _proc_identity(pid),
            bus_factory=lambda: bus,
            desktop_dirs=[],
        )
    assert exc_xway.value.code == "not_native_wayland"

    # 7) Unknown xwayland provenance -> wayland_provenance_unknown
    w_unk = _writer_client(address="0x55a80001", xwayland=None, title="DocA.odt - LibreOffice Writer")
    with pytest.raises(WaylandWriterRefusal) as exc_unk:
        bind_writer(
            hypr_snapshot_fn=lambda: _snapshot([w_unk], active_address="0x55a80001"),
            process_identity_fn=lambda pid: _proc_identity(pid),
            bus_factory=lambda: bus,
            desktop_dirs=[],
        )
    assert exc_unk.value.code == "wayland_provenance_unknown"

    # 8) LibreOffice Document Recovery modal dialog -> recovery_or_modal_dialog_present
    bus_modal = _FakeWriterBus(
        frame_title="DocA.odt - LibreOffice Writer",
        extra_app_children={
            "/recovery": {
                "role": "dialog",
                "name": "LibreOffice Document Recovery",
                "parent": "/app",
                "frame": (100, 100, 500, 400),
                "children": [],
            }
        },
    )
    with pytest.raises(WaylandWriterRefusal) as exc_modal:
        bind_writer(
            hypr_snapshot_fn=lambda: _snapshot([w1], active_address="0x55a80001"),
            process_identity_fn=lambda pid: _proc_identity(pid),
            bus_factory=lambda: bus_modal,
            desktop_dirs=[],
        )
    assert exc_modal.value.code == "recovery_or_modal_dialog_present"


def test_writer_scratch_edit_refusals_and_lost_reply_no_retry(tmp_path: Path) -> None:
    writer = _writer_client()
    snap = _snapshot([writer])
    bus = _FakeWriterBus(paragraphs=["Hello scratch"])
    binding = bind_writer(
        hypr_snapshot_fn=lambda: snap,
        process_identity_fn=lambda pid: _proc_identity(pid),
        bus_factory=lambda: bus,
        desktop_dirs=[],
    )

    # 1) Unauthorized edit -> refused, 0 writes
    res_unauth = guarded_scratch_edit(
        binding,
        "!",
        WriterScratchAuthorization(
            authorized=False, scratch_document_name="footwork-scratch.odt", expect_text="Hello scratch"
        ),
        hypr_snapshot_fn=lambda: snap,
        process_identity_fn=lambda pid: _proc_identity(pid),
        bus_factory=lambda: bus,
        desktop_dirs=[],
    )
    assert res_unauth.outcome == "refused" and res_unauth.code == "edit_unauthorized" and not res_unauth.dispatched

    # 2) Non-scratch document mismatch -> refused, 0 writes
    res_nonscratch = guarded_scratch_edit(
        binding,
        "!",
        WriterScratchAuthorization(
            authorized=True, scratch_document_name="other-doc.odt", expect_text="Hello scratch"
        ),
        hypr_snapshot_fn=lambda: snap,
        process_identity_fn=lambda pid: _proc_identity(pid),
        bus_factory=lambda: bus,
        desktop_dirs=[],
    )
    assert res_nonscratch.outcome == "refused" and res_nonscratch.code == "not_scratch_document"

    # 3) File outside allowed scratch dir -> refused, 0 writes
    outside_dir = tmp_path / "user-docs"
    outside_dir.mkdir()
    scratch_dir = tmp_path / "scratch"
    scratch_dir.mkdir()
    outside_file = outside_dir / "footwork-scratch.odt"
    outside_file.write_text("user doc", encoding="utf-8")
    res_outside = guarded_scratch_edit(
        binding,
        "!",
        WriterScratchAuthorization(
            authorized=True,
            scratch_document_name="footwork-scratch.odt",
            expect_text="Hello scratch",
            allowed_scratch_dir=scratch_dir.resolve(),
            document_path=outside_file.resolve(),
        ),
        hypr_snapshot_fn=lambda: snap,
        process_identity_fn=lambda pid: _proc_identity(pid),
        bus_factory=lambda: bus,
        desktop_dirs=[],
    )
    assert res_outside.outcome == "refused" and res_outside.code == "not_scratch_document"

    # 4) Focus lost right before edit -> refused window_not_focused, 0 writes
    res_unfocused = guarded_scratch_edit(
        binding,
        "!",
        WriterScratchAuthorization(
            authorized=True, scratch_document_name="footwork-scratch.odt", expect_text="Hello scratch"
        ),
        hypr_snapshot_fn=lambda: _snapshot([writer], active_address="0x99999999"),
        process_identity_fn=lambda pid: _proc_identity(pid),
        bus_factory=lambda: bus,
        desktop_dirs=[],
    )
    assert res_unfocused.outcome == "refused" and res_unfocused.code == "window_not_focused"

    # 5) Precondition mismatch -> refused precondition_changed, 0 writes
    res_precond = guarded_scratch_edit(
        binding,
        "!",
        WriterScratchAuthorization(
            authorized=True, scratch_document_name="footwork-scratch.odt", expect_text="stale text"
        ),
        hypr_snapshot_fn=lambda: snap,
        process_identity_fn=lambda pid: _proc_identity(pid),
        bus_factory=lambda: bus,
        desktop_dirs=[],
    )
    assert res_precond.outcome == "refused" and res_precond.code == "precondition_changed"

    # 6) Astral Unicode in existing paragraph refuses append offset -> astral_offset_unqualified, 0 writes
    bus.paragraphs[0] = "Hello 🙂"
    res_astral = guarded_scratch_edit(
        binding,
        "!",
        WriterScratchAuthorization(
            authorized=True, scratch_document_name="footwork-scratch.odt", expect_text="Hello 🙂"
        ),
        hypr_snapshot_fn=lambda: snap,
        process_identity_fn=lambda pid: _proc_identity(pid),
        bus_factory=lambda: bus,
        desktop_dirs=[],
    )
    assert res_astral.outcome == "refused" and res_astral.code == "astral_offset_unqualified"
    assert not bus.writes

    # 7) CharacterCount vs codepoint mismatch refuses readback -> text_count_mismatch
    bus.paragraphs[0] = "Hello scratch"
    bus.report_bad_char_count = True
    with pytest.raises(WaylandWriterRefusal) as exc_cnt:
        read_writer(
            binding,
            hypr_snapshot_fn=lambda: snap,
            process_identity_fn=lambda pid: _proc_identity(pid),
            bus_factory=lambda: bus,
            desktop_dirs=[],
        )
    assert exc_cnt.value.code == "text_count_mismatch"
    bus.report_bad_char_count = False

    # 8) Lost write reply -> outcome=unknown, dispatched=True, EXACTLY ONE write (never retried or fell back!)
    bus.fail_write = True
    res_lost = guarded_scratch_edit(
        binding,
        " tail",
        WriterScratchAuthorization(
            authorized=True, scratch_document_name="footwork-scratch.odt", expect_text="Hello scratch"
        ),
        hypr_snapshot_fn=lambda: snap,
        process_identity_fn=lambda pid: _proc_identity(pid),
        bus_factory=lambda: bus,
        desktop_dirs=[],
    )
    assert res_lost.outcome == "unknown"
    assert res_lost.dispatched is True
    assert res_lost.delivery_status == "unknown"
    assert len(bus.writes) == 1


@pytest.mark.asyncio
async def test_writer_cli_subcommand_hook_bind_read_and_edit(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    writer = _writer_client()
    snap = _snapshot([writer])
    bus = _FakeWriterBus(paragraphs=["CLI body"])
    monkeypatch.setattr(linux_wayland_writer, "_default_hyprland_snapshot", lambda **_: snap)
    monkeypatch.setattr(linux_wayland_writer, "_default_process_identity", lambda pid: _proc_identity(pid))
    monkeypatch.setattr(linux_ax, "_Bus", lambda: bus)

    root = argparse.ArgumentParser(prog="footwork")
    sub = root.add_subparsers(dest="cmd", required=True)
    linux_wayland_writer_cli.add_parser(sub)

    args_read = root.parse_args(["wayland-writer", "read", "--document-name", "footwork-scratch.odt"])
    rc_read = await args_read.fn(args_read)
    assert rc_read == 0
    payload_read = json.loads(capsys.readouterr().out)
    assert payload_read["outcome"] == "ok"
    assert payload_read["readback"]["full_text"] == "CLI body"

    args_edit = root.parse_args(
        [
            "wayland-writer",
            "append",
            "--document-name",
            "footwork-scratch.odt",
            "--text",
            " + ok",
            "--expect-text",
            "CLI body",
            "--authorize-scratch-edit",
        ]
    )
    rc_edit = await args_edit.fn(args_edit)
    assert rc_edit == 0
    payload_edit = json.loads(capsys.readouterr().out)
    assert payload_edit["result"]["outcome"] == "confirmed"
    assert payload_edit["result"]["after_text"] == "CLI body + ok"


def test_writer_identity_drift_and_partial_readback_mismatch() -> None:
    writer = _writer_client()
    snap = _snapshot([writer])
    bus = _FakeWriterBus(paragraphs=["Alpha"])
    binding = bind_writer(
        hypr_snapshot_fn=lambda: snap,
        process_identity_fn=lambda pid: _proc_identity(pid, start="0x1.orig"),
        bus_factory=lambda: bus,
        desktop_dirs=[],
    )

    # 1) Process incarnation drift refuses read and write
    with pytest.raises(WaylandWriterRefusal) as exc_proc:
        read_writer(
            binding,
            hypr_snapshot_fn=lambda: snap,
            process_identity_fn=lambda pid: _proc_identity(pid, start="0x1.restarted"),
            bus_factory=lambda: bus,
            desktop_dirs=[],
        )
    assert exc_proc.value.code == "process_identity_lost"

    # 2) AT-SPI bus identity drift refuses read
    bus.identity = "atspi-bus-replacement"
    with pytest.raises(WaylandWriterRefusal) as exc_bus:
        read_writer(
            binding,
            hypr_snapshot_fn=lambda: snap,
            process_identity_fn=lambda pid: _proc_identity(pid, start="0x1.orig"),
            bus_factory=lambda: bus,
            desktop_dirs=[],
        )
    assert exc_bus.value.code == "atspi_identity_lost"
    bus.identity = "atspi-bus-wayland-1"

    # 3) Corrupted post-write readback reports outcome="partial", code="content_mismatch"
    bus.corrupt_readback_after_write = True
    res_partial = guarded_scratch_edit(
        binding,
        " Beta",
        WriterScratchAuthorization(
            authorized=True, scratch_document_name="footwork-scratch.odt", expect_text="Alpha"
        ),
        hypr_snapshot_fn=lambda: snap,
        process_identity_fn=lambda pid: _proc_identity(pid, start="0x1.orig"),
        bus_factory=lambda: bus,
        desktop_dirs=[],
    )
    assert res_partial.outcome == "partial"
    assert res_partial.code == "content_mismatch"
    assert res_partial.dispatched is True
    assert res_partial.readback_matches is False
    assert len(bus.writes) == 1


def test_atspi_252_state_bits_no_false_focus_when_only_focusable() -> None:
    assert linux_wayland_writer._STATE_ACTIVE == (1 << 1)
    assert linux_wayland_writer._STATE_FOCUSABLE == (1 << 11)
    assert linux_wayland_writer._STATE_FOCUSED == (1 << 12)

    writer = _writer_client()
    snap = _snapshot([writer])
    bus = _FakeWriterBus(paragraphs=["Focusable only", "Actually focused"])
    writable_base = (1 << 7) | (1 << 8) | (1 << 24)
    # Paragraph 0 has FOCUSABLE (11) without FOCUSED (12); paragraph 1 has both FOCUSABLE (11) and FOCUSED (12).
    bus.nodes["/p0"]["state"] = writable_base | (1 << 11)
    bus.nodes["/p1"]["state"] = writable_base | (1 << 11) | (1 << 12)

    binding = bind_writer(
        hypr_snapshot_fn=lambda: snap,
        process_identity_fn=_proc_identity,
        bus_factory=lambda: bus,
        desktop_dirs=[],
    )
    readback = read_writer(
        binding,
        hypr_snapshot_fn=lambda: snap,
        process_identity_fn=_proc_identity,
        bus_factory=lambda: bus,
        desktop_dirs=[],
    )
    assert readback.paragraphs[0].focused is False
    assert readback.paragraphs[1].focused is True


def test_writer_em_dash_title_allowed_without_weakening_identity_or_ancestry() -> None:
    em_title = "Scratch.odt \u2014 LibreOffice Writer"
    writer = _writer_client(title=em_title)
    snap = _snapshot([writer])
    bus = _FakeWriterBus(frame_title=em_title, paragraphs=["Initial"])

    binding = bind_writer(
        document_name="Scratch.odt",
        hypr_snapshot_fn=lambda: snap,
        process_identity_fn=_proc_identity,
        bus_factory=lambda: bus,
        desktop_dirs=[],
    )
    assert binding.handle.title == em_title

    res = guarded_scratch_edit(
        binding,
        " appended",
        WriterScratchAuthorization(
            authorized=True,
            scratch_document_name="Scratch.odt",
            expect_text="Initial",
        ),
        hypr_snapshot_fn=lambda: snap,
        process_identity_fn=_proc_identity,
        bus_factory=lambda: bus,
        desktop_dirs=[],
    )
    assert res.outcome == "confirmed"
    assert res.after_text == "Initial appended"

    # Modified marker '*' with em dash U+2014 is also accepted
    mod_em_title = "*Scratch.odt \u2014 LibreOffice Writer"
    mod_writer = _writer_client(title=mod_em_title)
    mod_snap = _snapshot([mod_writer])
    mod_bus = _FakeWriterBus(frame_title=mod_em_title, paragraphs=["Modified"])
    mod_binding = bind_writer(
        document_name="Scratch.odt",
        hypr_snapshot_fn=lambda: mod_snap,
        process_identity_fn=_proc_identity,
        bus_factory=lambda: mod_bus,
        desktop_dirs=[],
    )
    assert mod_binding.handle.title == mod_em_title

    # En dash (U+2013) or arbitrary separator must NOT match
    for bad_title in ("Scratch.odt \u2013 LibreOffice Writer", "Scratch.odt : LibreOffice Writer"):
        bad_writer = _writer_client(title=bad_title)
        bad_snap = _snapshot([bad_writer])
        bad_bus = _FakeWriterBus(frame_title=bad_title, paragraphs=["Nope"])
        with pytest.raises(WaylandWriterRefusal) as exc_bad:
            bind_writer(
                document_name="Scratch.odt",
                hypr_snapshot_fn=lambda s=bad_snap: s,
                process_identity_fn=_proc_identity,
                bus_factory=lambda b=bad_bus: b,
                desktop_dirs=[],
            )
        assert exc_bad.value.code == "no_writer_window"

    # Strict AT-SPI parent ancestry is NOT relaxed for asymmetric parent edges
    bus.nodes["/doc"]["parent"] = "/other_frame"
    bus.nodes["/other_frame"] = {
        "role": "frame",
        "name": "Other.odt \u2014 LibreOffice Writer",
        "children": [],
        "parent": "/app",
        "frame": (2000, 120, 1200, 800),
    }
    with pytest.raises(WaylandWriterRefusal) as exc_ancestry:
        read_writer(
            binding,
            hypr_snapshot_fn=lambda: snap,
            process_identity_fn=_proc_identity,
            bus_factory=lambda: bus,
            desktop_dirs=[],
        )
    assert exc_ancestry.value.code == "atspi_identity_lost"


def native_gtk_window(*, large: bool = False):
    """The native GTK Writer hierarchy and states from the 24084dc2 VM probe."""
    title = "Scratch.odt — LibreOffice Writer"
    client = _writer_client(title=title)
    bus = _FakeWriterBus(toolkit="gtk", frame_title=title, paragraphs=["Footwork scratch 481"])
    container_state = (1 << 8) | (1 << 24) | (1 << 25) | (1 << 30)
    content_state = (1 << 7) | (1 << 8) | (1 << 25) | (1 << 30)
    bus.nodes["/frame"]["state"] = container_state | (1 << 1)
    bus.nodes["/panel"]["state"] = container_state
    previous = "/panel"
    for name in ("inner", "root pane", "outer", "editor"):
        path = "/" + name.replace(" ", "_")
        bus.nodes[path] = {"role": "root pane" if name == "root pane" else "panel",
                           "parent": previous, "children": ["/doc"], "state": container_state,
                           "frame": (0, 0, 1200, 800), "name": title if name == "root pane" else ""}
        bus.nodes[previous]["children"] = [path]
        previous = path
    bus.nodes["/doc"].update(parent=previous, state=content_state)
    bus.nodes["/p0"]["state"] = content_state | (1 << 11) | (1 << 12)
    if large:
        for i in range(9):
            slot = f"/slot{i}"
            bus.nodes["/frame"]["children"].append(slot)
            bus.nodes[slot] = {"role": "panel", "children": [], "parent": "/frame", "state": 16843008}
        for i in range(2):
            menu = f"/menu{i}"
            bus.nodes["/root_pane"]["children"].append(menu)
            bus.nodes[menu] = {"role": "menu", "children": [], "parent": "/root_pane", "state": 1 << 8}
            for n in range(1045):
                name = f"{menu}/item{n}"
                bus.nodes[name] = {"role": "menu item", "children": [], "parent": menu, "state": 1 << 8}
                bus.nodes[menu]["children"].append(name)
    return client, bus



@pytest.mark.parametrize(
    "fault",
    [
        "focus", "active", "hidden", "disabled", "no_editable", "popover", "modal", "child", "sibling",
        "parent", "toolkit", "duplicate", "title", "handle", "workspace", "size", "recycled", "unreadable",
    ],
)
def test_native_gtk_evidence_changed_immediately_before_write_refuses_without_dispatch(fault):
    from dataclasses import replace

    client, bus = native_gtk_window()
    original = _snapshot([client])
    options = {"process_identity_fn": _proc_identity, "bus_factory": lambda: bus, "desktop_dirs": []}
    binding = bind_writer(hypr_snapshot_fn=lambda: original, **options)
    calls = 0

    def scene():
        nonlocal calls
        calls += 1
        if calls == 1:
            return original
        if fault == "focus":
            bus.nodes["/p0"]["state"] &= ~(1 << 12)
        elif fault == "active":
            bus.nodes["/frame"]["state"] &= ~(1 << 1)
        elif fault == "hidden":
            bus.nodes["/inner"]["state"] &= ~(1 << 25)
        elif fault == "disabled":
            bus.nodes["/doc"]["state"] &= ~(1 << 8)
        elif fault == "no_editable":
            bus.writable = False
        elif fault == "popover":
            bus.nodes["/frame"]["children"].append("/popover")
            bus.nodes["/popover"] = {"parent":"/frame", "role":"panel", "state":16843008 | (1 << 30)}
        elif fault == "modal":
            bus.nodes["/inner"]["state"] |= 1 << 16
        elif fault in ("sibling","child"):
            parent = "/doc" if fault == "sibling" else "/p0"
            bus.nodes[parent]["children"].append("/other")
            bus.nodes["/other"] = {"role":"table", "parent": parent}
        elif fault == "parent":
            bus.nodes["/p0"]["parent"] = "/frame"
        elif fault == "toolkit":
            bus.toolkit = "qt6"
        elif fault == "duplicate":
            bus.nodes["/doc"]["children"].append("/p0")
        elif fault == "title":
            bus.nodes["/frame"]["name"] = "Another.odt — LibreOffice Writer"
        elif fault == "handle":
            return _snapshot([replace(client, stable_id="other")])
        elif fault == "workspace":
            return _snapshot([replace(client, workspace_id=3)],active_workspaces={1:3})
        elif fault == "size":
            return _snapshot([replace(client, width=1100)])
        elif fault == "recycled":
            bus.nodes["/p1"] = bus.nodes.pop("/p0")
            bus.nodes["/doc"]["children"] = ["/p1"]
            bus.paragraphs.append(bus.paragraphs[0])
        elif fault == "unreadable":
            bus.nodes["/app"]["children"].append("/unknown")
        return original

    result = guarded_scratch_edit(
        binding, " checked", WriterScratchAuthorization(True, "Scratch.odt", bus.paragraphs[0]),
        hypr_snapshot_fn=scene, **options
    )
    assert result.outcome == "refused" and not result.dispatched and not bus.writes
    assert calls >= 2


def test_oversized_writer_frame_never_becomes_a_partial_scan():
    client, bus = native_gtk_window(large=True)
    bus.nodes["/frame"]["children"].extend(f"/node{i}" for i in range(2000))
    for i in range(2000):
        bus.nodes[f"/node{i}"] = {"role": "menu item", "children": [], "parent": "/frame", "state": 1 << 8}
    with pytest.raises(WaylandWriterRefusal, match="atspi_tree_incomplete"):
        bind_writer(hypr_snapshot_fn=lambda: _snapshot([client]), process_identity_fn=_proc_identity,
                    bus_factory=lambda: bus, desktop_dirs=[])
    assert not bus.writes


def inactive_popovers(bus):
    for i in range(9):
        slot, toggle, filler = f"/slot{i}", f"/toggle{i}", f"/filler{i}"
        bus.nodes[slot].update(parent=toggle, frame=(-(2**31), -(2**31), 1, 1), index=-1,
                               children=[filler])
        bus.nodes[toggle] = {"role": "toggle button", "children": [], "state": 1090521344}
        bus.nodes[filler] = {"role": "filler", "state": 1627390208, "children": [], "parent": slot}

    call = bus.call

    def extended(ref, interface, method, *args):
        if method == "GetIndexInParent":
            return (bus.nodes[ref[1]]["index"],)
        return call(ref, interface, method, *args)

    bus.call = extended



@pytest.mark.parametrize("fault", [
    "coordinate", "name", "index", "show", "extra", "filled", "foreign", "missing",
    "presented", "focus", "duplicate", "popup", "recycle", "detached", "substituted",
])
def test_open_or_changed_native_gtk_popover_blocks_dispatch(fault):
    client, bus = native_gtk_window(large=True)
    inactive_popovers(bus)
    options = {"process_identity_fn": _proc_identity, "bus_factory": lambda: bus,
               "hypr_snapshot_fn": lambda: _snapshot([client]), "desktop_dirs": []}
    binding = bind_writer(**options)
    slot = bus.nodes["/slot0"]
    filler = bus.nodes["/filler0"]
    toggle = bus.nodes["/toggle0"]
    if fault == "coordinate":
        slot["frame"] = (0, 0, 1, 1)
    elif fault == "name":
        slot["name"] = "Recovery"
    elif fault == "index":
        slot["index"] = 0
    elif fault == "show":
        slot["state"] |= 1 << 25
    elif fault == "extra":
        slot["children"].append("/filler1")
    elif fault == "filled":
        filler["children"] = ["/p0"]
    elif fault == "foreign":
        filler["parent"] = "/slot1"
    elif fault == "missing":
        slot["children"] = []
    elif fault == "presented":
        filler["state"] |= 1 << 25
    elif fault == "focus":
        toggle["state"] |= 1 << 12
    elif fault == "duplicate":
        slot["parent"] = "/toggle1"
    elif fault == "popup":
        toggle["children"] = ["/slot0"]
    elif fault == "recycle":
        slot["parent"] = "/replacement"
        bus.nodes["/replacement"] = toggle.copy()
    elif fault == "detached":
        bus.nodes["/frame"]["children"].remove("/slot0")
    elif fault == "substituted":
        filler["role"] = "entry"
    edit = guarded_scratch_edit(binding, " checked",
                                WriterScratchAuthorization(True, "Scratch.odt", bus.paragraphs[0]), **options)
    assert not edit.dispatched and not bus.writes and edit.outcome == "refused"


@pytest.mark.asyncio
@pytest.mark.parametrize("when", ["before", "after", "cancel", "contended"])
async def test_writer_ownership_survives_dispatch_until_readback(when, monkeypatch, capsys):
    import asyncio
    import threading

    from jevdual import coordination

    client, bus = native_gtk_window()
    monkeypatch.setattr(linux_wayland_writer, "_default_hyprland_snapshot", lambda: _snapshot([client]))
    monkeypatch.setattr(linux_wayland_writer, "_default_process_identity", _proc_identity)
    monkeypatch.setattr(linux_ax, "_Bus", lambda: bus)
    args = linux_wayland_writer_cli.build_parser().parse_args([
        "append", "--document-name", "Scratch.odt", "--authorize-scratch-edit", "--text", " checked",
        "--expect-text", "Footwork scratch 481",
    ])
    registry = coordination.Coordinator()
    resource = coordination.app_resource("LibreOffice Writer")
    if when == "contended":
        async with registry.claim("other-editor", [resource]):
            assert await args.fn(args) == 4
            assert not bus.writes
            read = linux_wayland_writer_cli.build_parser().parse_args(["read", "--document-name", "Scratch.odt"])
            assert await read.fn(read) == 0
        return
    entered, release = threading.Event(), threading.Event()
    original = bus.call

    def intercept(ref, interface, method, *extra):
        reply = original(ref, interface, method, *extra)
        claim = coordination._CURRENT.get()
        if not entered.is_set() and (
            (when == "before" and method == "GetText") or (when == "after" and method == "InsertText")
        ):
            entered.set()
            registry.revoke(claim.token)
        if when == "cancel" and method == "InsertText":
            entered.set()
            assert release.wait(timeout=5)
        return reply

    monkeypatch.setattr(bus, "call", intercept)
    task = asyncio.create_task(args.fn(args))
    if when == "cancel":
        try:
            assert await asyncio.to_thread(entered.wait, 4)
            task.cancel()
            await asyncio.sleep(0)
            assert not task.done()
            with pytest.raises(coordination.CoordinationError):
                async with registry.claim("must-wait", ["desktop"], timeout=0):
                    pytest.fail("desktop released while Writer call in flight")
        finally:
            release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert len(bus.writes) == 1
    else:
        code = await task
        result = json.loads(capsys.readouterr().out)
        if when == "before":
            assert code == 4 and result["dispatched"] is False and not bus.writes
        else:
            assert code == 5 and result["result"]["code"] == "post_write_custody_lost"
            assert result["result"]["outcome"] == "unknown" and len(bus.writes) == 1
    async with registry.claim("next", ["desktop", resource], timeout=0):
        pass
