"""Simulated Xlib replies for the isolated Writer read-only evidence request."""

import ctypes
import hashlib
import json
from unittest.mock import Mock

import pytest
from jevdual import linux_x11 as x11


@pytest.fixture
def display(monkeypatch):
    monkeypatch.setenv("DISPLAY", ":99")
    lib = Mock()
    monkeypatch.setattr(x11.ctypes, "CDLL", lambda name: lib)
    lib.XOpenDisplay.return_value = 1

    def geometry(_, xid, root, x, y, w, h, border, depth):
        root._obj.value, w._obj.value, h._obj.value = 2, 700, 500
        return 1

    lib.XGetGeometry.side_effect = geometry
    lib.XTranslateCoordinates.return_value = 1
    lib.title = "Example.odt — LibreOffice Writer".encode()
    lib.active = 123
    lib.truncated = False
    lib.XInternAtom.side_effect = lambda _, name, only_existing: 99 if name == b"UTF8_STRING" else name
    # Keep the buffers alive until XFree, just as real XGetWindowProperty does.
    buffers = []

    def read(_, xid, name, offset, size, delete, atom, actual, kind, n, remaining, data):
        actual._obj.value = atom
        if name == b"_NET_WM_NAME":
            assert atom == 99 and xid == 123
            buf = ctypes.create_string_buffer(lib.title)
            kind._obj.value, n._obj.value = 8, len(lib.title)
            remaining._obj.value = int(lib.truncated)
        else:
            if name == b"_NET_ACTIVE_WINDOW":
                assert atom == 33 and xid == 2
                values = (lib.active,)
            else:
                assert atom == 6 and xid == 123
                values = {b"_NET_WM_PID": (42,), b"_NET_FRAME_EXTENTS": (1, 1, 20, 5)}[name]
            buf = (ctypes.c_ulong * len(values))(*values)
            kind._obj.value, n._obj.value = 32, len(values)
        buffers.append(buf)
        data._obj.value = ctypes.addressof(buf)
        return 0

    lib.XGetWindowProperty.side_effect = read
    return lib


def test_default_query_retains_existing_schema_and_reads_no_title(display):
    assert x11.query(42, 123) == {"schema_version": 1, "client": [0, 0, 700, 500],
                                  "frame_extents": (1, 1, 20, 5)}
    assert display.XGetWindowProperty.call_count == display.XFree.call_count == 2


def test_active_writer_title_stays_in_helper(display, monkeypatch, capsys):
    monkeypatch.setattr(x11.sys, "argv", ["linux_x11.py", "42", "123", "--writer"])
    assert x11.main() == 0
    report = json.loads(capsys.readouterr().out)
    assert report["writer_title_digest"] == hashlib.sha256(display.title).hexdigest()
    assert "Example" not in json.dumps(report)
    assert display.XGetWindowProperty.call_count == display.XFree.call_count == 4


@pytest.mark.parametrize("failure", ["inactive", "truncated", "empty", "nul", "binary"])
def test_writer_helper_refuses_unproven_title_or_activity(display, failure):
    if failure == "inactive":
        display.active = 888
    elif failure == "truncated":
        display.truncated = True
    else:
        display.title = {"empty": b"", "nul": b"private\0title", "binary": b"private\xff"}[failure]
    with pytest.raises(x11.ProbeError) as error:
        x11.query(42, 123, writer=True)
    assert error.value.reason == "lost_identity" and "private" not in str(error.value)
    assert display.XGetWindowProperty.call_count == display.XFree.call_count
    display.XCloseDisplay.assert_called_once()
