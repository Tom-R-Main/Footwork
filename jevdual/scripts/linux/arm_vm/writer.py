"""Exercise the real native Wayland Writer path on a single, owned, disposable document."""

from __future__ import annotations

import contextlib
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

from jevdual import linux_filmed, linux_pointer
from jevdual import linux_wayland_writer as writer

from scripts.linux import portable_desktop as fixture
from scripts.linux.portable_desktop import APPEND, INITIAL, Blocked, digest, require


def start_accessibility(report):
    """The VM has an AT-SPI service with IsEnabled and no ScreenReaderEnabled property."""
    from jeepney import DBusAddress, new_method_call
    from jeepney.io.blocking import open_dbus_connection
    from jeepney.wrappers import unwrap_msg
    from jevdual import linux_ax

    dest = DBusAddress("/org/a11y/bus", bus_name="org.a11y.Bus", interface="org.freedesktop.DBus.Properties")
    fields = ("org.a11y.Status", "IsEnabled")
    with open_dbus_connection(bus="SESSION", auth_timeout=3) as conn:
        write = new_method_call(dest, "Set", "ssv", (*fields, ("b", True)))
        unwrap_msg(conn.send_and_get_reply(write, timeout=3))
        read = new_method_call(dest, "Get", "ss", fields)
        require(unwrap_msg(conn.send_and_get_reply(read, timeout=3)) == (("b", True),), "a11y_disabled")
        report["IsEnabled"] = True
    with linux_ax._Bus() as bus:
        result = bus.call(
            linux_ax._DBUS, "org.freedesktop.DBus", "StartServiceByName", "su", (linux_ax._ROOT[0], 0)
        )
        require(result[0] in (1, 2) and bus.unique(linux_ax._ROOT), "registry_unavailable")
        report["registry_active"] = True


def _clients():
    return json.loads(linux_pointer.hyprland_ipc_query("j/clients"))


def _inside_group(group):
    try:
        os.killpg(group, 0)
    except ProcessLookupError:
        return False
    return True


@contextlib.contextmanager
def _scratch(report):
    require(not _clients(), "preexisting_client")
    with tempfile.TemporaryDirectory(prefix="fw-odt-") as name, contextlib.chdir(name):
        path, command = fixture.app_command(True)
        proc = subprocess.Popen(
            command,
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            yield path, proc.pid
        finally:
            for sig in (signal.SIGTERM, signal.SIGKILL):
                if _inside_group(proc.pid):
                    with contextlib.suppress(ProcessLookupError):
                        os.killpg(proc.pid, sig)
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    if proc.poll() is not None and not _inside_group(proc.pid) and not _clients():
                        report["released"] = True
                        report["forced_writer"] = sig == signal.SIGKILL
                        break
                    time.sleep(0.1)
                if report.get("released"):
                    break
            require(report.get("released"), "release_failed")


def _window(path, group, report):
    def locate():
        clients = _clients()
        report["clients"] = len(clients)
        if len(clients) != 1:
            return None
        client = clients[0]
        if not client.get("mapped") or client.get("hidden"):
            return None
        report["native"] = client.get("xwayland") is False
        report["owned"] = os.getpgid(client["pid"]) == group
        require(report["owned"] and report["native"], "client_identity")
        if client.get("title") not in writer._writer_exact_titles(path.name):
            report["exact_title"] = False
            return None
        report["exact_title"] = True
        active = json.loads(linux_pointer.hyprland_ipc_query("j/activewindow"))
        return (
            client
            if active.get("address") == client["address"] and active.get("pid") == client["pid"]
            else None
        )

    return fixture.until(locate)


_OBSERVER = """
import json, sys
from scripts.linux import portable_desktop as fixture
try:
    print(json.dumps(fixture.observe_native(int(sys.argv[1]), "paragraph")))
except Exception as exc:
    print(json.dumps({"error": fixture.code_for(exc)}))
"""


def _observe(pid):
    result = json.loads(fixture.command(sys.executable, "-B", "-c", _OBSERVER, str(pid), timeout=35))
    if "error" in result:
        raise Blocked(result["error"])
    require(not result["defunct_or_stale"], "observer_stale")
    return {
        key: result[key] for key in ("sha256", "characters", "editable", "focused", "sensitive", "visited")
    }


def _edit(binding, path, expected):
    auth = writer.WriterScratchAuthorization(
        True, path.name, expected, allowed_scratch_dir=path.parent, document_path=path
    )
    return writer.guarded_scratch_edit(binding, APPEND, auth, operation="append")


def _outcome(result):
    return {
        "outcome": result.outcome,
        "dispatched": result.dispatched,
        "delivery": result.delivery_status,
        "code": result.code,
        "readback_matches": result.readback_matches,
    }


def _focus(binding, ref):
    from jevdual import linux_ax as ax

    with ax._Bus() as bus:
        writer._validate_bus_binding(bus, binding)
        pid = binding.process.pid
        paragraphs = writer._read_paragraphs(bus, binding.document, pid)
        require(
            len(paragraphs) == 1 and paragraphs[0].ref == ref and paragraphs[0].text == INITIAL,
            "focus_target",
        )
        require(ax._state(bus, ref) & (1 << 11), "not_focusable")
        if paragraphs[0].focused:
            return False
        current = json.loads(linux_pointer.hyprland_ipc_query("j/activewindow"))
        require(
            current.get("pid") == pid
            and current.get("address") == binding.handle.address
            and current.get("title") == binding.handle.title,
            "focus_window",
        )
        require(bus.call(ref, ax._COMPONENT, "GrabFocus") == (True,), "focus_refused")
        return True


def _admit(report, binding, content):
    paragraph = content.paragraphs[0]
    report["focus_requested"] = False
    if not paragraph.focused:
        report["stage"] = "setup_focus"
        report["focus_requested"] = None
        report["focus_requested"] = _focus(binding, paragraph.ref)
        deadline = time.monotonic() + 3
        report["focus_reads"] = 0
        while True:
            remaining = deadline - time.monotonic()
            require(remaining > 0, "focus_timeout")
            content = writer.read_writer(binding, require_focus=True, deadline_s=remaining)
            report["focus_reads"] += 1
            require(
                content.complete
                and len(content.paragraphs) == 1
                and content.full_text == INITIAL
                and content.paragraphs[0].ref == paragraph.ref,
                "focus_changed",
            )
            if content.paragraphs[0].focused and time.monotonic() <= deadline:
                break
            time.sleep(0.1)
        fresh = _observe(binding.process.pid)
        require(fresh["focused"] and fresh["sha256"] == digest(INITIAL), "focus_unconfirmed")
    report["editable"] = content.paragraphs[0].editable
    require(content.paragraphs[0].focused and report["editable"], "focus_unavailable")


def _append_cli(report, path, address):
    from jevdual.coordination import Coordinator

    report["cli_status"] = "started"
    job = subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "jevdual.cli",
            "wayland-writer",
            "append",
            "--address",
            address,
            "--authorize-scratch-edit",
            "--document-name",
            path.name,
            "--document-path",
            str(path),
            "--scratch-dir",
            str(path.parent),
            "--expect-text",
            INITIAL,
            "--text",
            APPEND,
        ],
        capture_output=True,
        check=False,
        stdin=subprocess.DEVNULL,
        timeout=40,
    )
    report["cli_status"] = job.returncode
    status = Coordinator().status()
    require(not status["requests"] and not status["reservations"], "custody_remaining")
    report["custody_released"] = True
    data = json.loads(job.stdout)
    require(data.get("action") == "append", "unexpected_cli_action")
    result = data.get("result")
    require(isinstance(result, dict), "cli_not_bound")
    require(result["handle"]["address"] == address, "cli_identity")
    require(
        job.returncode == 0
        and result["outcome"] == "confirmed"
        and result["dispatched"] is True
        and result["readback_matches"] is True
        and result["before_text"] == INITIAL
        and result["expected_text"] == INITIAL + APPEND
        and result["code"] is None,
        "cli_not_confirmed",
    )
    return SimpleNamespace(**result)


def exercise(report, path, client, *, cli=False):
    pid = client["pid"]
    address = client["address"]
    report["stage"] = "initial"
    initial = report["initial"] = _observe(pid)
    require(initial["sha256"] == digest(INITIAL), "initial_mismatch")
    report["stage"] = "geometry"
    scene = linux_filmed.resolve_linux_filmed_geometry(pid, 0, mode="native", window_address=address)
    report["scene"] = {
        "native_address": scene.window_address == address,
        "process_start": bool(scene.process_start),
        "content_is_window": scene.content == scene.window,
        "display_count": len(scene.display_bounds),
    }
    require(all(report["scene"].values()), "scene_mismatch")
    report["stage"] = "bind"
    binding = writer.bind_writer(address=address, document_name=path.name, require_focus=True)
    report["bound"] = (
        binding.handle.address == address
        and binding.process.pid == pid
        and bool(binding.process.start)
        and not binding.handle.xwayland
        and binding.handle.backend == "hyprland_wayland"
        and binding.handle.bounds == scene.window
    )
    require(report["bound"], "wrong_binding")
    report["stage"] = "read"
    content = writer.read_writer(binding, require_focus=True)
    require(
        content.complete and len(content.paragraphs) == 1 and content.full_text == INITIAL,
        "document_mismatch",
    )
    _admit(report, binding, content)
    report["stage"] = "stale"
    stale = _edit(binding, path, "stale")
    report["stale"] = _outcome(stale)
    report["unchanged"] = _observe(pid)["sha256"] == digest(INITIAL)
    require(
        stale.outcome == "refused"
        and not stale.dispatched
        and stale.delivery_status == "not_sent"
        and stale.code == "precondition_changed"
        and report["unchanged"],
        "stale_control",
    )
    report["stage"] = "append"
    edit = _append_cli(report, path, address) if cli else _edit(binding, path, INITIAL)
    report["append"] = _outcome(edit)
    report["stage"] = "after"
    final = report["final"] = _observe(pid)
    require(
        edit.outcome == "confirmed"
        and edit.dispatched
        and edit.delivery_status == "sent"
        and edit.readback_matches
        and edit.after_text == INITIAL + APPEND,
        "unconfirmed",
    )
    require(final["sha256"] == digest(INITIAL + APPEND), "independent_mismatch")
    report["stage"] = "complete"


def inspect_tree(report, client):
    """Read-only diagnosis, independent of the bounded production document search."""
    from jevdual import linux_ax as ax

    pid = client["pid"]
    report["initial"] = _observe(pid)
    require(report["initial"]["sha256"] == digest(INITIAL), "initial_mismatch")
    with ax._Bus() as bus:
        bus.deadline = time.monotonic() + 45
        root = ax._application(bus, pid)
        stack = [(root,)]
        seen, hits, modal = set(), [], []
        targets, paths = {}, {}
        count = {"paragraph": 0, "document text": 0, "document frame": 0}
        while stack:
            chain = stack.pop()
            node = chain[-1]
            require(node not in seen and len(seen) < 4096 and len(chain) <= 64, "diagnostic_bound")
            seen.add(node)
            paths[node] = chain
            role = ax._role(bus, node)
            state = ax._state(bus, node)
            if role in count:
                count[role] += 1
            if state & (1 << 16) or role in {"dialog", "alert", "file chooser"}:
                require(len(modal) < 24, "modal_bound")
                children = [bus.unique(child, pid) for child in bus.children(node)]
                item = {
                    "panel": role == "panel",
                    "depth": len(chain),
                    "state": state,
                    "children": len(children),
                    "child_states": [ax._state(bus, child) for child in children[:12]],
                }
                if role == "panel" and len(chain) == 3:
                    item.update(fixture.panel_identity(bus, pid, chain, targets))
                modal.append(item)
            if role == "paragraph":
                hits.append(chain)
            stack.extend((*chain, bus.unique(child, pid)) for child in bus.children(node))
        report.update(visited=len(seen), roles=count, modal=modal)
        require(len(hits) == 1, "diagnostic_ambiguous")
        report["edges"] = fixture.describe_chain(bus, pid, hits[0])
        links = fixture.inspect_links(bus, pid, hits[0], client["title"])
        for node in links["nodes"]:
            node["title_matches"] = node.pop("name_matches_x11")
        report["links"] = links
        report["controls"] = fixture.panel_controls(bus, pid, targets, paths, hits[0][4])
        for entry in modal:
            entry["descendants"] = 0
            entry["foreign"] = entry["active"] = entry["broken"] = 0
            entry["depths"] = {}
        roles = {
            "panel",
            "menu",
            "menu item",
            "filler",
            "label",
            "separator",
            "check menu item",
            "push button",
            "toggle button",
            "radio menu item",
            "window",
            "scroll pane",
            "list",
            "list item",
        }
        for ref, chain in paths.items():
            if len(chain) < 4 or chain[2] == hits[0][2]:
                continue
            offset = bus.children(chain[1]).index(chain[2])
            entry = next(e for e in modal if e.get("listed_positions") == [offset])
            actual = ax._role(bus, ref)
            entry["descendants"] += 1
            entry["foreign"] += int(ref[0] != root[0])
            entry["active"] += int(bool(ax._state(bus, ref) & ((1 << 1) | (1 << 12) | (1 << 16) | (1 << 25))))
            entry["broken"] += int(bus.unique(bus.prop(ref, ax._ACCESSIBLE, "Parent"), pid) != chain[-2])
            level = entry["depths"].setdefault(str(len(chain) - 3), {})
            key = actual if actual in roles else "other"
            level[key] = level.get(key, 0) + 1


def _switch(destination):
    require(destination in (1, 2), "unknown_workspace")
    expression = f"hl.dispatch(hl.dsp.focus({{ workspace = {destination} }}))"
    fixture.command("hyprctl", "eval", expression)
    fixture.until(
        lambda: json.loads(linux_pointer.hyprland_ipc_query("j/activeworkspace")).get("id") == destination
    )


def fractional_workspace(report, client, path):
    """Prove the current scene, refuse the stale one, then independently rebind."""
    from jevdual.filmed import Filmed

    report["stage"] = "fractional"
    pid, address = client["pid"], client["address"]
    scene = linux_filmed.resolve_linux_filmed_geometry(pid, 0, window_address=address)
    report["logical_1280x800"] = scene.display_bounds == ((0, 0, 1280, 800),)
    require(report["logical_1280x800"] and scene.workspace_id == 1, "unexpected_geometry")
    filmed = Filmed(window=scene.window, content=scene.content, linux_scene=scene.to_dict())
    require(linux_filmed.linux_filmed_scene_change(pid, 0, filmed) is None, "initial_scene")
    binding = writer.bind_writer(address=address, document_name=path.name, require_focus=True)
    require(binding.process.pid == pid and binding.handle.bounds == scene.window, "wrong_binding")
    before = writer.read_writer(binding, require_focus=True)
    require(
        before.complete and len(before.paragraphs) == 1 and before.full_text == INITIAL, "initial_mismatch"
    )
    report["stage"] = "switch"
    _switch(2)
    reason = linux_filmed.linux_filmed_scene_change(pid, 0, filmed)
    require(bool(reason) and reason.startswith("linux_window_inactive_workspace:"), "inactive_scene")
    report["scene_blocked"] = True
    inactive = _edit(binding, path, INITIAL)
    report["inactive"] = _outcome(inactive)
    require(
        inactive.outcome == "refused"
        and inactive.dispatched is False
        and inactive.delivery_status == "not_sent"
        and inactive.code == "window_not_on_active_workspace",
        "inactive_control",
    )
    report["stage"] = "return"
    _switch(1)
    fixture.until(lambda: not linux_filmed.linux_filmed_scene_change(pid, 0, filmed))
    report["restored"] = _observe(pid)["sha256"] == digest(INITIAL)
    require(report["restored"], "changed_on_inactive_workspace")


def run(report, runtime, *, inspect_only=False, fractional=False):
    report["stage"] = "accessibility"
    try:
        require(not os.environ.get("DISPLAY") and (runtime / "bus").is_socket(), "session_bus")
        os.environ.update(
            DBUS_SESSION_BUS_ADDRESS="unix:path=" + str(runtime / "bus"),
            SAL_USE_VCLPLUGIN="gtk3",
            SAL_FORCE_ACCESSIBILITY="1",
        )
        start_accessibility(report)
        report["stage"] = "launch"
        with _scratch(report) as (path, group):
            client = _window(path, group, report)
            if inspect_only:
                report["stage"] = "inspect"
                inspect_tree(report, client)
                report["stage"] = "inspected"
            else:
                if fractional:
                    fractional_workspace(report, client, path)
                exercise(report, path, client, cli=fractional)
        require(not report["forced_writer"], "forced_writer")
        return True
    except Exception as exc:  # noqa: BLE001 - private diagnostic, export fixed codes only
        reason = fixture.code_for(exc)
        report["reason"] = reason if re.fullmatch(r"[a-zA-Z_]{1,60}", reason) else "unexpected"
        sites = []
        current = exc.__traceback__
        while current:
            file = Path(current.tb_frame.f_code.co_filename).stem
            if file in {"writer", "linux_wayland_writer", "linux_ax", "linux_filmed", "portable_browser"}:
                sites.append([file, current.tb_lineno])
            current = current.tb_next
        report["sites"] = sites[-6:]
        return False
