"""Disposable Openbox desktop qualification. Run only through portable_desktop.sh."""

from __future__ import annotations

import hashlib
import itertools
import json
import os
import platform
import re
import signal
import subprocess
import sys
import time
import zipfile
from contextlib import contextmanager
from importlib.metadata import version
from pathlib import Path
from types import SimpleNamespace

from jevdual import linux_ax, linux_filmed, linux_wayland_writer, session
from jevdual.ax import AXError, Frame
from jevdual.filmed import Filmed

INITIAL = "Footwork scratch 481"
APPEND = " checked"
CHECKS = (
    "window",
    "geometry",
    "setup",
    "wrong_pid",
    "initial",
    "precondition",
    "append",
    "fresh_readback",
    "moved_scene",
    "stale_element",
)
WRITER_ONLY = ("no_browser_area", "no_wayland_binding")


class Blocked(Exception):
    """A controlled stop with a fixed code. Never export an application or D-Bus error message."""


def require(condition, code):
    if not condition:
        raise Blocked(code)


def code_for(exc):
    if isinstance(exc, Blocked):
        return str(exc)
    if isinstance(exc, AXError):
        return exc.reason
    if isinstance(exc, (linux_filmed.LinuxFilmedRefusal, linux_wayland_writer.WaylandWriterRefusal)):
        return exc.code
    return type(exc).__name__


def ax_sites(exc):
    """Restrict refusal diagnostics to static source locations, never frame values or text."""
    locations = []
    current = exc.__traceback__
    while current:
        code = current.tb_frame.f_code
        if code.co_filename == linux_ax.__file__:
            locations.append({"function": code.co_name, "line": current.tb_lineno})
        current = current.tb_next
    return locations


def command(*args, timeout=5):
    return subprocess.run(args, capture_output=True, text=True, check=True, timeout=timeout).stdout


@contextmanager
def owned_process(*args):
    proc = subprocess.Popen(
        args, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )
    try:
        yield proc
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGTERM)
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait(timeout=3)


def until(probe):
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        result = probe()
        if result:
            return result
        time.sleep(0.15)
    raise Blocked("readiness_timeout")


def app_command(writer):
    if not writer:
        path = Path.cwd() / "Scratch.txt"
        path.write_text(INITIAL)
        return path, ("mousepad", "--disable-server", str(path))
    path = Path.cwd() / "Scratch.odt"
    mime = "application/vnd.oasis.opendocument.text"
    with zipfile.ZipFile(path, "x") as archive:
        archive.writestr("mimetype", mime, compress_type=zipfile.ZIP_STORED)
        archive.writestr(
            "META-INF/manifest.xml",
            '<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" '
            'manifest:version="1.3">'
            f'<manifest:file-entry manifest:media-type="{mime}" manifest:full-path="/"/>'
            '<manifest:file-entry manifest:media-type="text/xml" manifest:full-path="content.xml"/>'
            "</manifest:manifest>",
        )
        archive.writestr(
            "content.xml",
            '<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
            'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" office:version="1.3">'
            f"<office:body><office:text><text:p>{INITIAL}</text:p></office:text></office:body>"
            "</office:document-content>",
        )
    profile = Path.cwd() / "writer"
    (profile / "user").mkdir(parents=True)
    (profile / "user/registrymodifications.xcu").write_text(
        '<oor:items xmlns:oor="http://openoffice.org/2001/registry">'
        '<item oor:path="/org.openoffice.Office.Common/Misc">'
        '<prop oor:name="ShowTipOfTheDay" oor:op="fuse"><value>false</value></prop></item></oor:items>'
    )
    return path, (
        "libreoffice",
        f"-env:UserInstallation={profile.as_uri()}",
        "--writer",
        "--norestore",
        "--nologo",
        "--nofirststartwizard",
        str(path),
    )


def top_window(name, exe, group):
    matches = [line.split(None, 4) for line in command("wmctrl", "-lp").splitlines() if name in line]
    require(len(matches) <= 1, "ambiguous_window")
    if not matches:
        return None
    xid, _, pid, _, _ = matches[0]
    pid = int(pid)
    try:
        require(Path(f"/proc/{pid}/exe").resolve(strict=True).name == exe, "wrong_owner")
        require(os.getpgid(pid) == group, "unexpected_process_group")
    except OSError:
        raise Blocked("owner_unavailable") from None
    return pid, int(xid, 16)


def x11_frames(info, prop, *, require_title_bar=True):
    """Independent client coordinates from xwininfo and Openbox's measured frame extents."""
    fields = ("Absolute upper-left X", "Absolute upper-left Y", "Width", "Height")
    values = [re.search(rf"^\s*{field}:\s*(-?\d+)\s*$", info, re.MULTILINE) for field in fields]
    extents = re.fullmatch(r"_NET_FRAME_EXTENTS\(CARDINAL\) = (\d+), (\d+), (\d+), (\d+)", prop.strip())
    require(all(values) and extents, "x11_evidence_incomplete")
    x, y, w, h = (int(m.group(1)) for m in values)
    left, right, top, bottom = map(int, extents.groups())
    require(min(w, h) > 0 and (top > 0 or not require_title_bar), "x11_evidence_invalid")
    return (x, y, w, h), (x - left, y - top, w + left + right, h + top + bottom)


def frames(xid):
    return x11_frames(
        command("xwininfo", "-id", str(xid)), command("xprop", "-id", str(xid), "_NET_FRAME_EXTENTS")
    )


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def read_text(node, text_interface):
    # Accessible.get_text() obtains an interface. Only Text.get_text accepts a range.
    count = node.get_character_count()
    require(0 <= count <= 65536, "observer_text_bound")
    value = text_interface.get_text(node, 0, count)
    require(len(value) == count == node.get_character_count(), "observer_incomplete")
    return {"sha256": digest(value), "characters": count}


def observe_native(pid, role):
    """Read the only visible target through libatspi in a fresh process, independent of Jeepney."""
    import gi

    gi.require_version("Atspi", "2.0")
    from gi.repository import Atspi

    def children(node):
        return [node.get_child_at_index(i) for i in range(node.get_child_count())]

    def owner():
        apps = [app for app in children(Atspi.get_desktop(0)) if app.get_process_id() == pid]
        require(len(apps) <= 1, "atspi_owner_ambiguous")
        return apps

    stack = until(owner)
    targets = []
    visited = 0
    stale_nodes = 0
    while stack:
        node = stack.pop()
        visited += 1
        require(visited <= 4096, "observer_bound")
        state = node.get_state_set()
        stale = state.contains(Atspi.StateType.DEFUNCT) or state.contains(Atspi.StateType.STALE)
        stale_nodes += int(stale)
        if node.get_role_name() == role:
            frame = node.get_extents(Atspi.CoordType.SCREEN)
            if min(frame.width, frame.height) > 0 and frame.x >= 0 and frame.y >= 0:
                targets.append(
                    {
                        **read_text(node, Atspi.Text),
                        "defunct_or_stale": stale,
                        "focusable": state.contains(Atspi.StateType.FOCUSABLE),
                        "focused": state.contains(Atspi.StateType.FOCUSED),
                        "sensitive": state.contains(Atspi.StateType.SENSITIVE),
                        "editable": state.contains(Atspi.StateType.EDITABLE),
                        "frame": [frame.x, frame.y, frame.width, frame.height],
                    }
                )
        stack.extend(children(node))
    require(len(targets) == 1, "observer_missing" if not targets else "observer_ambiguous")
    return {**targets[0], "visited": visited, "defunct_or_stale_nodes": stale_nodes}


def observe(pid, role):
    result = json.loads(command(sys.executable, __file__, "--observe", str(pid), role, timeout=35))
    if "error" in result:
        raise Blocked(result["error"])
    return result


def title_format(title, filename):
    for name, dash in (("hyphen", "-"), ("en_dash", "–"), ("em_dash", "—")):
        if title == f"{filename} {dash} LibreOffice Writer":
            return name
    return "other"


def describe_chain(bus, pid, chain):
    allowed = {
        "application",
        "frame",
        "root pane",
        "panel",
        "layered pane",
        "scroll pane",
        "filler",
        "document text",
        "document frame",
        "paragraph",
        "viewport",
        "split pane",
    }

    def role(ref):
        actual = linux_ax._role(bus, ref)
        return actual if actual in allowed else "other"

    def lists_once(parent, child):
        return [bus.unique(c, pid) for c in bus.children(parent)].count(child) == 1

    edges = []
    for parent, child in itertools.pairwise(chain):
        actual = bus.unique(bus.prop(child, linux_ax._ACCESSIBLE, "Parent"), pid)
        edges.append(
            {
                "listed_parent": role(parent),
                "child": role(child),
                "parent_property": role(actual),
                "matches": actual == parent,
                "parent_property_chain_index": chain.index(actual) if actual in chain else None,
                "listed_once": lists_once(parent, child),
                "property_parent_lists_once": lists_once(actual, child),
            }
        )
    return edges


def inspect_links(bus, pid, chain, title):
    """Assign local integer indices to the two paths. No D-Bus names or titles leave this scope."""
    import gi

    gi.require_version("Atspi", "2.0")
    from gi.repository import Atspi

    toolkit = linux_ax._toolkit_name(bus, chain[0]) or ""
    known = {"gtk", "gtk3", "gtk4", "gail", "gtk+", "vcl", "qt5", "qt6", "libreoffice"}
    known.update(name.upper() for name in tuple(known))
    result = {
        "toolkit": toolkit if toolkit in known else "other",
        "forward_length": len(chain),
        "nodes": [],
    }
    primary_title = bus.prop(chain[1], linux_ax._ACCESSIBLE, "Name")
    refs = list(chain)
    for i, ref in enumerate(refs):
        require(len(refs) <= len(chain) + 8, "diagnostic_reverse_bound")
        role = linux_ax._role(bus, ref)
        name = bus.prop(ref, linux_ax._ACCESSIBLE, "Name")
        flags = linux_ax._state(bus, ref)
        row = {
            "index": i,
            "role": role
            if role in {"application", "frame", "panel", "root pane", "document text", "paragraph"}
            else "other",
            "same_owner": ref[0] == chain[0][0],
            "empty_name": not name,
            "name_matches_x11": name == title,
            "name_matches_primary_frame": name == primary_title,
            "states": [
                flag
                for flag in (
                    "ACTIVE",
                    "FOCUSED",
                    "FOCUSABLE",
                    "VISIBLE",
                    "SHOWING",
                    "MODAL",
                    "EDITABLE",
                    "ENABLED",
                    "SENSITIVE",
                )
                if flags & (1 << int(getattr(Atspi.StateType, flag)))
            ],
        }
        if role == "paragraph":
            interfaces = bus.call(ref, linux_ax._ACCESSIBLE, "GetInterfaces")[0]
            row["text_interface"] = linux_ax._TEXT in interfaces
            row["editable_interface"] = linux_ax._EDITABLE in interfaces
        result["nodes"].append(row)
        if not i:
            continue
        try:
            rect = linux_ax._frame(bus, ref)
            row["frame"] = [rect.x, rect.y, rect.w, rect.h]
        except AXError as exc:
            row["frame_error"] = exc.reason
        try:
            row["index_in_parent"] = bus.call(ref, linux_ax._ACCESSIBLE, "GetIndexInParent")[0]
            raw = bus.prop(ref, linux_ax._ACCESSIBLE, "Parent")
            row["stable_parent"] = all(bus.prop(ref, linux_ax._ACCESSIBLE, "Parent") == raw for _ in range(2))
            if not raw[0] or raw[1].endswith("/null"):
                row["null_parent"] = True
                row["empty_bus_name"] = raw[0] == ""
                row["canonical_null_path"] = raw[1] == "/org/a11y/atspi/null"
                row["null_parent_owner_matches"] = bool(raw[0] and bus.unique(raw, pid)[0] == chain[0][0])
                continue
            parent = bus.unique(raw, pid)
            if parent[0] != chain[0][0]:
                row["foreign_parent"] = True
                continue
            if parent not in refs:
                refs.append(parent)
            row["reported_parent"] = refs.index(parent)
            siblings = [bus.unique(child, pid) for child in bus.children(parent)]
            row["reported_parent_positions"] = [j for j, child in enumerate(siblings) if child == ref]
        except AXError as exc:
            row["parent_error"] = exc.reason
    for row, ref in zip(result["nodes"], refs, strict=True):
        children = [bus.unique(child, pid) for child in bus.children(ref)]
        row["child_count"] = len(children)
        row["linked_children"] = [refs.index(child) for child in children if child in refs]
    return result


def panel_identity(bus, pid, chain, targets):
    app, window, ref = chain
    siblings = [bus.unique(item, pid) for item in bus.children(window)]
    slot = {
        "same_owner": ref[0] == app[0],
        "listed_positions": [i for i, item in enumerate(siblings) if item == ref],
    }
    try:
        rect = linux_ax._frame(bus, ref)
        slot["frame"] = [rect.x, rect.y, rect.w, rect.h]
    except AXError as exc:
        slot["frame_error"] = exc.reason
    try:
        slot["index_in_parent"] = bus.call(ref, linux_ax._ACCESSIBLE, "GetIndexInParent")[0]
        slot["empty_name"] = bus.prop(ref, linux_ax._ACCESSIBLE, "Name") == ""
        raw = bus.prop(ref, linux_ax._ACCESSIBLE, "Parent")
        slot["stable_parent"] = bus.prop(ref, linux_ax._ACCESSIBLE, "Parent") == raw
        slot["empty_bus_name"] = raw[0] == ""
        slot["canonical_null_path"] = raw[1] == "/org/a11y/atspi/null"
        if raw[0]:
            parent = bus.unique(raw, pid)
            slot["parent_same_owner"] = parent[0] == app[0]
            slot["parent_matches_window"] = parent == window
            slot["parent_matches_app"] = parent == app
            if not slot["canonical_null_path"]:
                targets.setdefault(parent, len(targets))
                slot["control_index"] = targets[parent]
                role = linux_ax._role(bus, parent)
                slot["parent_role"] = (
                    role if role in {"frame", "application", "panel", "root pane"} else "other"
                )
                candidates = [bus.unique(c, pid) for c in bus.children(parent)]
                slot["parent_lists"] = candidates.count(ref)
    except AXError as exc:
        slot["parent_error"] = exc.reason
    return slot


def panel_controls(bus, pid, targets, paths, root):
    import gi

    gi.require_version("Atspi", "2.0")
    from gi.repository import Atspi

    def enum_name(enum, value):
        try:
            return enum(value).value_nick
        except ValueError:
            return "unknown"

    def role(ref):
        return enum_name(Atspi.Role, bus.call(ref, linux_ax._ACCESSIBLE, "GetRole")[0])

    aliases = {}

    def upward(ref):
        visited = set()
        result = []
        for _ in range(linux_ax._MAX_DEPTH):
            if ref in visited:
                return result + [{"cycle": True}]
            visited.add(ref)
            flags = linux_ax._state(bus, ref)
            row = {
                "node": aliases.setdefault(ref, len(aliases)),
                "role_matches_enum": linux_ax._role(bus, ref).replace(" ", "-") == role(ref),
                "role": role(ref),
                "states": [enum_name(Atspi.StateType, bit) for bit in range(64) if flags & (1 << bit)],
                "index": bus.call(ref, linux_ax._ACCESSIBLE, "GetIndexInParent")[0],
                "within_forward_tree": ref in paths,
                "child_count": len(bus.children(ref)),
                "empty_name": bus.prop(ref, linux_ax._ACCESSIBLE, "Name") == "",
            }
            result.append(row)
            if ref in paths:
                row["forward_roles"] = [role(r) for r in paths[ref]]
                row["forward_through_pane"] = root in paths[ref]
                return result
            raw = bus.prop(ref, linux_ax._ACCESSIBLE, "Parent")
            row["stable_parent"] = raw == bus.prop(ref, linux_ax._ACCESSIBLE, "Parent")
            if not raw[0]:
                row["no_owner"] = True
                return result
            parent = bus.unique(raw, pid)
            row["parent_same_owner"] = parent[0] == ref[0]
            if raw[1] == "/org/a11y/atspi/null":
                row["canonical_null"] = True
                return result
            if parent[0] != ref[0]:
                return result
            children = [bus.unique(c, pid) for c in bus.children(parent)]
            row["positions"] = [i for i, c in enumerate(children) if c == ref]
            ref = parent
        return result + [{"depth_bound": True}]

    reports = []
    for ref, key in targets.items():
        path = paths.get(ref, ())
        state = linux_ax._state(bus, ref)
        row = {
            "index": key,
            "role": role(ref),
            "ancestry": [role(r) for r in path],
            "within_root": root in path,
            "forward_path_same_owner": all(r[0] == ref[0] for r in path) if path else None,
            "states": [enum_name(Atspi.StateType, bit) for bit in range(64) if state & (1 << bit)],
            "empty_name": bus.prop(ref, linux_ax._ACCESSIBLE, "Name") == "",
            "children": len(bus.children(ref)),
            "indexes": [],
            "reverse_mismatches": [],
            "non_unique_edges": [],
        }
        reports.append(row)
        try:
            row["reverse_path"] = upward(ref)
        except AXError as exc:
            row["reverse_error"] = exc.reason
        try:
            relations = bus.call(ref, linux_ax._ACCESSIBLE, "GetRelationSet")[0]
            row["relations"] = [enum_name(Atspi.RelationType, r[0]) for r in relations]
        except AXError as exc:
            row["relation_error"] = exc.reason
        for i, (parent, child) in enumerate(itertools.pairwise(path)):
            actual = bus.unique(bus.prop(child, linux_ax._ACCESSIBLE, "Parent"), pid)
            if parent != actual:
                row["reverse_mismatches"].append(i)
            children = [bus.unique(r, pid) for r in bus.children(parent)]
            if children.count(child) != 1:
                row["non_unique_edges"].append(i)
            row["indexes"].append(children.index(child) if child in children else None)
    return reports


def inspect_ancestry(pid, title, frame):
    """Explain a refused read without selecting an alternative element or attempting an edit."""
    with linux_ax._Bus() as bus:
        apps = []
        for app in bus.children(bus.unique(linux_ax._ROOT)):
            ref = bus.unique(app)
            owner = bus.call(
                linux_ax._DBUS, "org.freedesktop.DBus", "GetConnectionUnixProcessID", "s", (ref[0],)
            )
            if owner == (pid,):
                apps.append(ref)
        require(len(apps) == 1, "diagnostic_owner")
        seen, stack, hits = set(), [(apps[0],)], []
        safe_roles = {
            "application",
            "frame",
            "panel",
            "root pane",
            "document text",
            "document frame",
            "paragraph",
            "toolbar",
            "tool bar",
            "menu bar",
            "menu",
            "menu item",
            "push button",
            "dialog",
            "alert",
            "file chooser",
            "scroll pane",
            "filler",
            "text",
            "split pane",
            "label",
            "list",
            "tree",
            "status bar",
            "separator",
        }
        flags = {
            "documents": {"document text": 0, "document frame": 0},
            "paragraphs": 0,
            "modal_count": 0,
            "modal_nodes": [],
        }
        roles, paths, targets = {}, {}, {}
        while stack:
            chain = stack.pop()
            ref = chain[-1]
            require(len(chain) <= 64 and ref not in seen and len(seen) < 2048, "diagnostic_bound")
            seen.add(ref)
            role = linux_ax._role(bus, ref)
            roles[ref] = role if role in safe_roles else "other"
            paths[ref] = chain
            state = linux_ax._state(bus, ref)
            if role in flags["documents"]:
                flags["documents"][role] += 1
            if role == "paragraph":
                flags["paragraphs"] += 1
                hits.append(chain)
            if state & (1 << 16) or role in {"dialog", "alert", "file chooser"}:
                flags["modal_count"] += 1
                if len(flags["modal_nodes"]) < 12:
                    flags["modal_nodes"].append(
                        {
                            "ancestry": [roles[ancestor] for ancestor in chain],
                            "modal": bool(state & (1 << 16)),
                            "active": bool(state & (1 << 1)),
                            "focused": bool(state & (1 << 12)),
                            "state_bits": [b for b in range(64) if state & (1 << b)],
                            "showing": bool(state & (1 << 25)),
                            "visible": bool(state & (1 << 30)),
                            "enabled": bool(state & (1 << 8)),
                            "children": len(bus.children(ref)),
                            **(
                                panel_identity(bus, pid, chain, targets)
                                if role == "panel" and len(chain) == 3
                                else {}
                            ),
                        }
                    )
            stack.extend((*chain, bus.unique(child, pid)) for child in bus.children(ref))
        if len(hits) != 1:
            return [], {"guard_summary": flags}
        chain = hits[0]
        flags["frame_equal"] = linux_ax._frame(bus, chain[-1]) == Frame(*frame)
        pane = next(ref for ref in chain if roles[ref] == "root pane")
        flags["reverse_frame_seen"] = bus.unique(bus.prop(pane, linux_ax._ACCESSIBLE, "Parent"), pid) in seen
        links = inspect_links(bus, pid, chain, title)
        try:
            flags["controls"] = panel_controls(bus, pid, targets, paths, pane)
        except AXError as exc:
            flags["control_error"] = exc.reason
        links["guard_summary"] = flags
        return describe_chain(bus, pid, chain), links


def expect_refusal(func, expected):
    try:
        func()
    except (AXError, linux_filmed.LinuxFilmedRefusal, linux_wayland_writer.WaylandWriterRefusal) as exc:
        if code_for(exc) == expected:
            return expected
        raise
    raise Blocked("unexpected_success")


def qualified(app, checks):
    required = CHECKS + (WRITER_ONLY if app == "writer" else ())
    return all(checks.get(name) is True for name in required)


def probe(app, group, filename, result):
    writer = app == "writer"
    role = "paragraph" if writer else "text"
    checks = result["checks"]
    evidence = result["evidence"]

    def check(name, action):
        try:
            value = action()
        except Exception as exc:  # noqa: BLE001 - record the precise blocked stage, suppress private detail
            checks[name] = False
            result["errors"][name] = code_for(exc)
            if isinstance(exc, AXError):
                evidence["ax_sites"] = ax_sites(exc)
            return None
        checks[name] = True
        return value

    target = check(
        "window", lambda: until(lambda: top_window(filename, "soffice.bin" if writer else "mousepad", group))
    )
    if not target:
        return
    pid, xid = target
    command("wmctrl", "-ir", str(xid), "-b", "remove,maximized_vert,maximized_horz")
    command("wmctrl", "-ir", str(xid), "-e", "0,80,60,1100,760")
    time.sleep(1)
    client, outer = frames(xid)
    evidence.update(x11_client=client, x11_decorated=outer)
    if writer:
        title = next(
            line.split(None, 4)[-1] for line in command("wmctrl", "-lp").splitlines() if filename in line
        )
        evidence["title_convention"] = title_format(title, filename)
        evidence["matches_legacy_title"] = title == filename + " - LibreOffice Writer"
        active = command("xprop", "-root", "_NET_ACTIVE_WINDOW").strip()
        reported = re.search(r"0x[0-9a-fA-F]+$", active)
        evidence["active_xid_matches"] = bool(reported and int(reported[0], 16) == xid)

    def geometry():
        geo = linux_filmed.resolve_linux_filmed_geometry(pid, xid)
        evidence.update(basis=geo.basis, content=geo.content, window=geo.window, displays=geo.display_bounds)
        require(geo.basis == "x11_isolated", "unexpected_backend")
        require(geo.display_bounds == ((0, 0, 1440, 960),), "unexpected_screen")
        require((geo.content, geo.window) == (client, outer), "geometry_mismatch")
        return geo

    def setup():
        state = SimpleNamespace(pid=pid, window_id=xid, posture="exclusive_desktop", mode="native")
        args = SimpleNamespace(keep_out="5,6,10,11", rest="50,45")
        require(session._filmed_setup(state, args) is None, "session_setup_refused")
        take = Filmed.from_record(state.filmed)
        require((take.content, take.window) == (client, outer), "session_geometry_mismatch")
        x, y = client[:2]
        require(take.keep_out == (x + 5, y + 6, 10, 11) and take.rest == (x + 50, y + 45), "origin_mismatch")
        require(linux_filmed.linux_filmed_scene_change(pid, xid, take) is None, "scene_unstable")
        return take

    geo = check("geometry", geometry)
    take = check("setup", setup)
    check(
        "wrong_pid",
        lambda: expect_refusal(
            lambda: linux_filmed.resolve_linux_filmed_geometry(os.getpid(), xid), "linux_window_identity_lost"
        ),
    )
    if writer:
        check(
            "no_browser_area",
            lambda: expect_refusal(
                lambda: linux_filmed.resolve_linux_filmed_geometry(pid, xid, mode="browser"),
                "linux_web_area_unavailable",
            ),
        )
        check(
            "no_wayland_binding",
            lambda: expect_refusal(linux_wayland_writer.bind_writer, "compositor_unavailable"),
        )

    def initial():
        read = observe(pid, role)
        evidence["initial"] = read
        require(read["sha256"] == digest(INITIAL), "unexpected_initial_text")
        element = linux_ax.resolve(pid, xid, role, Frame(*read["frame"]))
        require(linux_ax.value(element) == INITIAL, "initial_disagreement")
        evidence["capabilities"] = linux_ax.text_capabilities(element)
        return element

    element = check("initial", initial)
    if writer and result["errors"].get("initial") in {"lost_identity", "writer_identity_unqualified"}:
        try:
            evidence["read_only_chain"], evidence["links"] = inspect_ancestry(
                pid, title, evidence["initial"]["frame"]
            )
        except (AXError, Blocked) as exc:
            evidence["diagnostic_error"] = code_for(exc)

    def precondition():
        expect_refusal(
            lambda: linux_ax.insert_at_end(element, APPEND, expect="wrong"), "precondition_changed"
        )
        read = observe(pid, role)
        evidence["after_refusal"] = read
        require(read["sha256"] == digest(INITIAL), "changed_after_refusal")

    def append():
        require(linux_ax.value(element) == INITIAL, "changed_before_append")
        evidence["authorized_attempts"] = 1
        before, after = linux_ax.insert_at_end(element, APPEND, expect=INITIAL)
        require((before, after) == (INITIAL, INITIAL + APPEND), "unexpected_reply")

    def readback():
        read = observe(pid, role)
        evidence["after_attempt"] = read
        require(read["sha256"] == digest(INITIAL + APPEND), "readback_mismatch")
        require(linux_ax.value(element) == INITIAL + APPEND, "retained_readback_mismatch")

    if element and all(checks.values()):
        check("precondition", precondition)
        if checks["precondition"]:
            check("append", append)
            check("fresh_readback", readback)

    def moved_scene():
        command("wmctrl", "-ir", str(xid), "-e", "0,180,115,-1,-1")
        changed = until(lambda: frames(xid)[0] != client)
        require(changed and geo and take, "missing_baseline")
        evidence["moved_client"] = frames(xid)[0]
        code = linux_filmed.linux_filmed_scene_change(
            pid, xid, take, expected_process_start=geo.process_start
        )
        require(code and code.startswith("linux_scene_changed:"), "undetected_scene_change")

    check("moved_scene", moved_scene)
    if element:
        check("stale_element", lambda: expect_refusal(lambda: linux_ax.value(element), "lost_identity"))


def run(app, commit):
    packages = ("openbox", "xvfb", "libreoffice-writer", "libreoffice-gtk3", "mousepad", "at-spi2-core")
    result = {
        "app": app,
        "commit": commit,
        "host": [platform.freedesktop_os_release()["PRETTY_NAME"], platform.release(), platform.machine()],
        "packages": {pkg: command("dpkg-query", "-W", "-f=${Version}", pkg) for pkg in packages},
        "python": platform.python_version(),
        "libraries": {pkg: version(pkg) for pkg in ("jeepney", "psutil")},
        "checks": {},
        "evidence": {"authorized_attempts": 0},
        "errors": {},
    }
    try:
        with owned_process("openbox"):
            until(
                lambda: (
                    "Openbox" in command("wmctrl", "-m")
                    if "_NET_SUPPORTING_WM_CHECK(WINDOW)"
                    in command("xprop", "-root", "_NET_SUPPORTING_WM_CHECK")
                    else False
                )
            )
            with linux_ax._Bus():
                pass
            path, cmd = app_command(app == "writer")
            with owned_process(*cmd) as proc:
                probe(app, proc.pid, path.name, result)
    except Exception as exc:  # noqa: BLE001 - do not emit private startup or process diagnostics
        result["errors"]["runtime"] = code_for(exc)
    result["qualified"] = qualified(app, result["checks"]) and not result["errors"]
    Path("receipt.json").write_text(json.dumps(result, indent=2) + "\n")


def failure_receipt(app, commit, status, log):
    sites = re.findall(
        r'File "/opt/footwork/(?:python/jevdual|scripts/linux)/'
        r'(linux_x11|linux_filmed|linux_ax|portable_desktop)\.py", line (\d+) in (\w+)',
        log,
    )
    return {
        "app": app,
        "commit": commit,
        "qualified": False,
        "checks": {},
        "errors": {"runtime": "desktop_exited"},
        "exit_status": int(status),
        "native_abort": "Fatal Python error: Aborted" in log,
        "invalid_free": "free(): invalid pointer" in log,
        "fault_sites": [
            {"module": module, "line": int(line), "function": fn} for module, line, fn in sites[:12]
        ],
    }


if __name__ == "__main__":
    require(
        Path("/.dockerenv").is_file()
        and os.getuid() != 0
        and Path.cwd() == Path.home()
        and Path.cwd().parent == Path("/tmp")
        and Path.cwd().name.startswith("footwork-x11.")
        and len(Path("/proc/net/route").read_text().splitlines()) == 1,
        "isolated_container_required",
    )
    if sys.argv[1] == "--failure":
        require(
            sys.argv[2] in {"writer", "mousepad"} and re.fullmatch("[0-9a-f]{40}", sys.argv[3]),
            "invalid_invocation",
        )
        with Path("startup.log").open(errors="replace") as log:
            print(json.dumps(failure_receipt(*sys.argv[2:], log.read(65536)), indent=2))
    elif sys.argv[1] == "--observe":
        try:
            print(json.dumps(observe_native(int(sys.argv[2]), sys.argv[3])))
        except Exception as error:  # noqa: BLE001 - export a bounded code to the parent
            print(json.dumps({"error": code_for(error)}))
    else:
        require(
            sys.argv[1] in {"writer", "mousepad"} and re.fullmatch("[0-9a-f]{40}", sys.argv[2]),
            "invalid_invocation",
        )
        run(*sys.argv[1:])
