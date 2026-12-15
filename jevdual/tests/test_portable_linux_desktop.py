"""Qualification harness unit tests. All desktop calls remain in the disposable container."""

from pathlib import Path
from unittest.mock import Mock

import pytest
from jevdual.ax import AXError

from scripts.linux import portable_desktop as probe

INFO = """
  Absolute upper-left X:  80
  Absolute upper-left Y:  92
  Relative upper-left X:  1
  Relative upper-left Y:  20
  Width: 1100
  Height: 760
"""


def test_client_and_decorations_are_independent():
    assert probe.x11_frames(INFO, "_NET_FRAME_EXTENTS(CARDINAL) = 1, 2, 20, 5\n") == (
        (80, 92, 1100, 760),
        (79, 72, 1103, 785),
    )


@pytest.mark.parametrize(
    ("info", "extents"),
    [
        ("", "1, 2, 20, 5"),
        (INFO, "1, 2"),
        (INFO, "0, 0, 0, 0"),
        (INFO.replace("Height: 760", "Height: 0"), "1, 2, 20, 5"),
    ],
)
def test_absent_evidence_cannot_supply_a_baseline(info, extents):
    with pytest.raises(probe.Blocked):
        probe.x11_frames(info, "_NET_FRAME_EXTENTS(CARDINAL) = " + extents)


@pytest.mark.parametrize("app", ["writer", "mousepad"])
def test_requires_every_guard_and_exact_readback(app):
    required = probe.CHECKS + (probe.WRITER_ONLY if app == "writer" else ())
    checks = dict.fromkeys(required, True)
    assert probe.qualified(app, checks)
    for key in required:
        assert not probe.qualified(app, {name: True for name in required if name != key})
        assert not probe.qualified(app, {**checks, key: False})


def test_refusal_requires_specific_code_and_discards_exception_text():
    def bad():
        raise AXError("not_writable", "private text")

    with pytest.raises(AXError) as caught:
        probe.expect_refusal(bad, "precondition_changed")
    assert probe.code_for(caught.value) == "not_writable"
    assert probe.expect_refusal(bad, "not_writable") == "not_writable"
    with pytest.raises(probe.Blocked, match="unexpected_success"):
        probe.expect_refusal(lambda: True, "not_writable")


@pytest.mark.parametrize(
    ("owner", "group", "refusal"),
    [
        ("other-editor", 1, "wrong_owner"),
        ("mousepad", 1, None),
        ("mousepad", 2, "unexpected_process_group"),
        (PermissionError("private path"), 1, "owner_unavailable"),
        (FileNotFoundError("private path"), 1, "owner_unavailable"),
        ("mousepad", ProcessLookupError("private process"), "owner_unavailable"),
        ("mousepad", PermissionError("private process"), "owner_unavailable"),
    ],
)
def test_owner_check_is_independent_of_filename(monkeypatch, owner, group, refusal):
    monkeypatch.setattr(probe, "command", lambda *_: "0x100000 0 1234 host Scratch.txt")
    paths, processes = Mock(), Mock()
    paths.return_value.resolve.side_effect = [owner if isinstance(owner, OSError) else Path("/usr/bin") / owner]
    processes.getpgid.side_effect = [group]
    monkeypatch.setattr(probe, "Path", paths)
    monkeypatch.setattr(probe, "os", processes)

    if refusal:
        with pytest.raises(probe.Blocked) as caught:
            probe.top_window("Scratch.txt", "mousepad", 1)
        assert str(caught.value) == refusal
    else:
        assert probe.top_window("Scratch.txt", "mousepad", 1) == (1234, 0x100000)
    paths.assert_called_once_with("/proc/1234/exe")
    paths.return_value.resolve.assert_called_once_with(strict=True)
    if owner == "mousepad":
        processes.getpgid.assert_called_once_with(1234)
    else:
        processes.getpgid.assert_not_called()


def test_independent_reader_uses_text_interface_not_accessible_getter():
    class Accessible:
        def get_character_count(self):
            return 4

        def get_text(self):
            raise AssertionError("the interface getter cannot read a range")

    class Text:
        @staticmethod
        def get_text(node, start, end):
            assert isinstance(node, Accessible) and (start, end) == (0, 4)
            return "demo"

    assert probe.read_text(Accessible(), Text) == {"sha256": probe.digest("demo"), "characters": 4}


def test_writer_fixture_is_an_odt_with_one_paragraph(tmp_path, monkeypatch):
    import xml.etree.ElementTree as ET
    import zipfile

    monkeypatch.chdir(tmp_path)
    doc, args = probe.app_command(True)
    assert args[-1] == str(doc) and doc.suffix == ".odt"
    with zipfile.ZipFile(doc) as archive:
        assert archive.namelist()[0] == "mimetype"
        assert archive.getinfo("mimetype").compress_type == zipfile.ZIP_STORED
        assert archive.read("mimetype") == b"application/vnd.oasis.opendocument.text"
        assert "META-INF/manifest.xml" in archive.namelist()
        xml = ET.fromstring(archive.read("content.xml"))
        assert [p.text for p in xml.findall(".//{*}p")] == [probe.INITIAL]


def test_refusal_diagnostic_keeps_static_source_site_only():
    class Stale:
        @staticmethod
        def call(*_):
            return ([1 << 27, 0],)

    with pytest.raises(AXError) as exc:
        probe.linux_ax._state(Stale(), ("private", "/private"))
    sites = probe.ax_sites(exc.value)
    assert len(sites) == 1
    assert sites[0] == {"function": "_state", "line": sites[0]["line"]}
    assert isinstance(sites[0]["line"], int) and sites[0]["line"] > 0


def test_diagnostic_projection_reports_asymmetry_without_private_references():
    class Tree:
        def unique(self, ref, _pid):
            return ref

        def prop(self, _ref, _iface, name):
            assert name == "Parent"
            return "secret-owner"

        def call(self, ref, _iface, method):
            assert method == "GetRoleName"
            return ({"secret-owner": "application", "other": "private text", "child": "paragraph"}[ref],)

        def children(self, ref):
            return {"secret-owner": ["other"], "other": ["child"], "child": []}[ref]

    result = probe.describe_chain(Tree(), 12, ("secret-owner", "other", "child"))
    assert [edge["matches"] for edge in result] == [True, False]
    assert result[1]["parent_property_chain_index"] == 0
    assert result[1]["listed_once"] and not result[1]["property_parent_lists_once"]
    assert "secret-owner" not in str(result) and "private text" not in str(result)
    assert probe.title_format("Scratch.odt — LibreOffice Writer", "Scratch.odt") == "em_dash"
    assert probe.title_format("User document", "Scratch.odt") == "other"


def test_native_crash_is_an_unqualified_missing_result_with_only_allowed_source_sites():
    log = (
        "free(): invalid pointer\nFatal Python error: Aborted\n"
        '  File "/opt/footwork/python/jevdual/linux_x11.py", line 209 in _read_x11_class\n'
        '  File "/private/other.py", line 3 in confidential_function\n'
        "  Private title and private contents"
    )
    result = probe.failure_receipt("writer", "a" * 40, 134, log)
    assert not result["qualified"] and not result["checks"]
    assert result["invalid_free"] and result["native_abort"]
    assert "private" not in str(result)
    assert result["fault_sites"] == [{"module": "linux_x11", "line": 209, "function": "_read_x11_class"}]
