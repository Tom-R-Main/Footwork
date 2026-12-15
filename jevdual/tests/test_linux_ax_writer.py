"""The observed Ubuntu GTK3 Writer split ancestry, with a disposable in-memory bus."""

import hashlib
from dataclasses import replace

import pytest
from jevdual import linux_ax as ax

from tests.test_linux_ax import FakeBus

TITLE = "Draft.odt — LibreOffice Writer"
WINDOW = (80, 60, 1100, 760)
DECORATED = (79, 40, 1102, 785)
INTERNAL = (79, 40, 1102, 760)
NULL = "/org/a11y/atspi/null"
PARAGRAPH = (197, 259, 793, 19)
CHAIN = (
    ("/app", "application"), ("/window", "frame"), ("/outer", "panel"), ("/inner", "panel"),
    ("/root", "root pane"), ("/body", "panel"), ("/view", "panel"),
    ("/document", "document text"), ("/editor", "paragraph"),
)


class WriterBus(FakeBus):
    """Only one downward edge disagrees with Parent. Both parents list the very same root."""

    def __init__(self):
        super().__init__()
        self.text = "A draft paragraph"
        self.nodes = {"/registry": {"role": "desktop", "children": ["/app"]}}
        for index, (path, role) in enumerate(CHAIN):
            self.nodes[path] = {
                "role": role, "parent": CHAIN[index - 1][0] if index else "/registry",
                "children": [CHAIN[index + 1][0]] if index + 1 < len(CHAIN) else [],
                "frame": PARAGRAPH if path == "/editor" else WINDOW,
                "name": TITLE if path in ("/window", "/root") else "",
                "state": self.state | (1 << 25) | (1 << 30),
            }
        self.nodes["/window"]["frame"] = DECORATED
        self.nodes["/inner"]["frame"] = (80, 85, 1100, 735)
        self.nodes["/root"]["frame"] = (80, 60, 1100, 735)
        self.nodes["/document"].update(name="Draft.odt", frame=(80, 164, 1027, 607))
        self.nodes["/window"]["state"] |= 1 << 1
        for path in ("/document", "/editor"):
            self.nodes[path]["state"] &= ~(1 << 24)
        self.nodes["/editor"]["state"] |= (1 << 11) | (1 << 12)
        self.nodes["/root"]["parent"] = "/internal"
        self.nodes["/internal"] = dict(self.nodes["/window"], children=["/root"], parent=NULL, frame=INTERNAL)
        self.toolkit = "gtk"
        self.active = True
        self.title = TITLE
        self.executable = True

    def call(self, ref, interface, method, signature="", body=()):
        if ref == ax._DBUS and method == "GetConnectionUnixProcessID":
            return (77 if body[0] == ":1.1" else 99,)
        path = ref[1]
        if method == "Get" and body == (ax._APPLICATION, "ToolkitName"):
            return (("s", self.toolkit),)
        if method == "GetIndexInParent":
            return (-1,) if path == "/internal" else (0,)
        if method == "Get" and body == (ax._ACCESSIBLE, "Name"):
            return (("s", self.nodes[path]["name"]),)
        if method == "GetState":
            return ([self.nodes[path]["state"], 0],)
        return super().call(ref, interface, method, signature, body)


def install_writer(monkeypatch):
    bus = WriterBus()
    monkeypatch.setattr(ax, "_Bus", lambda: bus)
    monkeypatch.setattr(ax, "_process_start", lambda pid: "start-1")
    geometry = ax._window_geometry(ax.Frame(*WINDOW), (1, 1, 20, 5))
    monkeypatch.setattr(ax, "_writer_executable", lambda pid: bus.executable, raising=False)

    def query(pid, window, *, writer=False):
        if not writer:
            return geometry
        if not bus.active:
            raise ax.AXError("lost_identity", "inactive X11 window")
        return replace(geometry, writer_title_digest=hashlib.sha256(bus.title.encode()).hexdigest())

    monkeypatch.setattr(ax, "_x11_window", query)
    return bus


def resolve():
    return ax.resolve(77, 40335, "paragraph", ax.Frame(*PARAGRAPH))


def test_gtk_writer_paragraph_exact_precondition_and_no_writes(monkeypatch):
    bus = install_writer(monkeypatch)
    target = resolve()
    before = bus.text
    assert ax.value(target) == before
    with pytest.raises(ax.AXError) as error:
        ax.insert_at_end(target, " checked", expect="stale")
    assert error.value.reason == "precondition_changed" and not bus.writes
    assert ax.text_capabilities(target)["writable"] is False
    for extra_state in (0, 1 << 24):
        bus.nodes["/editor"]["state"] |= extra_state
        assert not ax.can_insert(target) and not ax.can_set_value(target)
        for write in (lambda: ax.insert_at_end(target, " checked", expect=before),
                      lambda: ax.set_value_ack(target, "replacement")):
            with pytest.raises(ax.AXError) as refused:
                write()
            assert refused.value.reason == "not_writable"
        assert not bus.writes and ax.value(target) == before


@pytest.mark.parametrize("change", [
    "process", "bus", "application", "toolkit", "executable", "x11", "active", "title", "document", "detached",
    "frame_state", "panel_state", "visibility", "focusable_only", "modal", "window", "sibling_dialog",
    "additional_pane", "extra_paragraph", "primary", "internal", "unlinked", "parent", "index", "foreign",
    "reverse_parent", "wrong_role", "root_name", "duplicate_root", "missing_root", "stale", "missing_interface",
])
def test_no_read_or_write_after_writer_identity_loss(monkeypatch, change):
    bus = install_writer(monkeypatch)
    target = resolve()
    nodes = bus.nodes
    if change == "process":
        monkeypatch.setattr(ax, "_process_start", lambda pid: "other-process")
    elif change == "bus":
        bus.identity = "new-bus"
    elif change == "application":
        nodes["/registry"]["children"].append("/second-app")
    elif change == "toolkit":
        bus.toolkit = "qt6"
    elif change == "executable":
        bus.executable = False
    elif change == "x11":
        bus.title = "Other.odt — LibreOffice Writer"
    elif change == "active":
        bus.active = False
    elif change == "title":
        nodes["/window"]["name"] = "Other.odt — LibreOffice Writer"
    elif change == "document":
        nodes["/document"]["name"] = "Other.odt"
    elif change == "detached":
        nodes["/internal"]["parent"] = "/app"
    elif change == "frame_state":
        nodes["/internal"]["state"] &= ~(1 << 1)
    elif change == "panel_state":
        nodes["/inner"]["state"] &= ~(1 << 24)
    elif change == "visibility":
        nodes["/editor"]["state"] &= ~(1 << 30)
        nodes["/editor"]["state"] |= 1 << 28  # TRANSIENT is not VISIBLE
    elif change == "focusable_only":
        nodes["/editor"]["state"] &= ~(1 << 12)
    elif change == "modal":
        nodes["/window"]["state"] |= 1 << 16
    elif change == "window":
        nodes["/second"] = dict(nodes["/window"], frame=(0, 0, 200, 100))
        nodes["/app"]["children"].append("/second")
    elif change == "sibling_dialog":
        nodes["/dialog"] = dict(nodes["/window"], role="dialog")
        nodes["/view"]["children"].append("/dialog")
    elif change == "additional_pane":
        nodes["/view"]["children"].append("/internal")
    elif change == "extra_paragraph":
        nodes["/document"]["children"].append("/later")
    elif change == "primary":
        nodes["/window"]["frame"] = WINDOW
    elif change == "internal":
        nodes["/internal"]["frame"] = DECORATED
    elif change == "unlinked":
        nodes["/inner"]["children"] = []
    elif change == "parent":
        nodes["/root"]["parent"] = "/inner"
    elif change == "index":
        real = bus.call
        monkeypatch.setattr(bus, "call", lambda ref, interface, method, *rest:
                            (1,) if method == "GetIndexInParent" else real(ref, interface, method, *rest))
    elif change == "foreign":
        real = bus.prop
        monkeypatch.setattr(bus, "prop", lambda ref, interface, name:
                            (":1.2", "/internal") if ref[1] == "/root" and name == "Parent"
                            else real(ref, interface, name))
    elif change == "reverse_parent":
        nodes["/replacement"] = dict(nodes["/internal"])
        nodes["/root"]["parent"] = "/replacement"
    elif change == "wrong_role":
        nodes["/inner"]["role"] = "application"
    elif change == "root_name":
        nodes["/root"]["name"] = ""
    elif change == "duplicate_root":
        nodes["/internal"]["children"].append("/root")
    elif change == "missing_root":
        nodes["/internal"]["children"] = []
    elif change == "stale":
        nodes["/internal"]["state"] |= 1 << 27
    elif change == "missing_interface":
        real = bus.call
        monkeypatch.setattr(bus, "call", lambda ref, interface, method, *rest:
                            ([],) if method == "GetInterfaces" else real(ref, interface, method, *rest))

    for action in (lambda: ax.value(target), lambda: ax.insert_at_end(target, "forbidden", expect=bus.text)):
        with pytest.raises(ax.AXError) as refused:
            action()
        assert bus.text not in str(refused.value) and TITLE not in str(refused.value)
    assert not bus.writes


@pytest.mark.parametrize("failure", ["ambiguous", "modal", "no_frame", "near_frame", "unlisted", "not_writer"])
def test_split_arrow_requires_exact_initial_scene(monkeypatch, failure):
    bus = install_writer(monkeypatch)
    frame = ax.Frame(*PARAGRAPH)
    if failure in ("ambiguous", "modal"):
        bus.nodes["/window"]["children"].append("/extra")
        bus.nodes["/extra"] = dict(bus.nodes["/editor"], role="document text" if failure == "ambiguous" else "alert")
    elif failure == "no_frame":
        frame = None
    elif failure == "near_frame":
        frame = replace(frame, x=frame.x + 1)
    elif failure == "unlisted":
        bus.nodes["/internal"]["children"] = []
    else:
        bus.executable = False
    with pytest.raises(ax.AXError) as error:
        ax.resolve(77, 40335, "paragraph", frame)
    assert error.value.reason == "writer_identity_unqualified" and not bus.writes


def test_two_matching_full_reads_required_even_if_count_is_unchanged(monkeypatch):
    bus = install_writer(monkeypatch)
    target = resolve()
    real = bus.call
    reads = []

    def changing(ref, interface, method, *rest):
        result = real(ref, interface, method, *rest)
        if method == "GetText":
            reads.append(result)
            bus.text = "!" * len(bus.text)
        return result

    monkeypatch.setattr(bus, "call", changing)
    with pytest.raises(ax.AXError) as error:
        ax.value(target)
    assert error.value.reason == "value_incomplete" and len(reads) == 2 and not bus.writes


def test_writer_cancelled_before_value_read(monkeypatch):
    bus = install_writer(monkeypatch)
    target = resolve()

    def cancelled():
        raise InterruptedError("cancelled")

    monkeypatch.setattr(ax, "checkpoint", cancelled)
    with pytest.raises(InterruptedError):
        ax.value(target)
    assert bus.closed == 2 and not bus.writes


def test_normal_symmetric_chain_is_never_rebound_to_an_internal_frame(monkeypatch):
    bus = install_writer(monkeypatch)
    bus.nodes["/root"]["parent"] = "/inner"
    target = resolve()
    assert target.writer_read is None
    bus.nodes["/root"]["parent"] = "/internal"
    with pytest.raises(ax.AXError) as error:
        ax.value(target)
    assert error.value.reason == "lost_identity" and not bus.writes


def add_hidden_panels(bus):
    # Ubuntu GTK3 exposes the nine inactive siblings even before a dialog opens.
    for i in range(9):
        path = f"/placeholder{i}"
        bus.nodes[path] = {"role": "panel", "parent": "/window", "children": [], "state": (1 << 16) | (1 << 8)}
        bus.nodes["/window"]["children"].append(path)


@pytest.mark.parametrize("bound", [False, True])
@pytest.mark.parametrize("change", ["active", "focused", "visible", "showing", "disabled", "child", "parent",
                                    "owner", "dialog", "alert", "file chooser", "nested", "nonpanel"])
def test_modal_sibling_must_be_a_proven_inactive_same_window_panel(monkeypatch, bound, change):
    bus = install_writer(monkeypatch)
    add_hidden_panels(bus)
    target = resolve() if bound else None
    path = "/placeholder1"
    panel = bus.nodes[path]
    flags = {"active": 1, "focused": 12, "showing": 25, "visible": 30}
    if change in flags:
        panel["state"] |= 1 << flags[change]
    elif change == "disabled":
        panel["state"] &= ~(1 << 8)
    elif change == "child":
        panel["children"] = ["/control"]
        bus.nodes["/control"] = dict(bus.nodes["/body"], role="button", children=[], parent=path)
    elif change == "parent":
        panel["parent"] = "/internal"
    elif change == "owner":
        real = bus.unique

        def different_owner(ref, pid=None):
            owner, obj = real(ref, pid)
            return (":1.3", obj) if obj == path else (owner, obj)

        monkeypatch.setattr(bus, "unique", different_owner)
    elif change == "nested":
        panel["parent"] = "/outer"
        bus.nodes["/window"]["children"].remove(path)
        bus.nodes["/outer"]["children"].append(path)
    else:
        panel["role"] = "label" if change == "nonpanel" else change
    with pytest.raises(ax.AXError):
        ax.value(target) if bound else resolve()
    assert not bus.writes


@pytest.mark.parametrize("change", ["show", "remove_modal_flag", "replace"])
def test_hidden_panel_changes_between_reads_cannot_yield_an_exact_result(monkeypatch, change):
    bus = install_writer(monkeypatch)
    add_hidden_panels(bus)
    target = resolve()
    assert not ax.can_insert(target)
    real = bus.call

    def changed(ref, interface, method, *rest):
        result = real(ref, interface, method, *rest)
        if method == "GetText":
            panel = bus.nodes["/placeholder8"]
            if change == "show":
                panel["state"] |= 1 << 25
            elif change == "remove_modal_flag":
                panel["state"] &= ~(1 << 16)
            else:
                bus.nodes["/other"] = dict(panel)
                bus.nodes["/window"]["children"][-1] = "/other"
        return result

    monkeypatch.setattr(bus, "call", changed)
    with pytest.raises(ax.AXError):
        ax.value(target)
    assert not bus.writes
