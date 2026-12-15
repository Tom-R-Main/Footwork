"""Unit tests for the opt-in GNOME/KDE Wayland portal pre-grant qualification harness."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

import pytest
from jevdual import linux_portal_pointer

from scripts.linux import portable_portal as probe

SAMPLE_PORTAL_XML = """\
<!DOCTYPE node PUBLIC "-//freedesktop//DTD D-BUS Object Introspection 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/introspect.dtd">
<node>
  <interface name="org.freedesktop.portal.RemoteDesktop">
    <method name="CreateSession"/>
    <method name="SelectDevices"/>
    <method name="Start"/>
    <method name="ConnectToEIS"/>
    <method name="NotifyPointerMotionAbsolute"/>
    <property name="AvailableDeviceTypes" type="u" access="read"/>
    <property name="version" type="u" access="read"/>
  </interface>
  <interface name="org.freedesktop.portal.ScreenCast">
    <method name="CreateSession"/>
    <method name="SelectSources"/>
    <method name="Start"/>
    <property name="AvailableSourceTypes" type="u" access="read"/>
    <property name="AvailableCursorModes" type="u" access="read"/>
    <property name="version" type="u" access="read"/>
  </interface>
</node>
"""


def test_parse_introspection_xml_extracts_exact_interfaces_and_methods() -> None:
    parsed = probe.parse_introspection_xml(SAMPLE_PORTAL_XML)
    assert parsed["valid_xml"] is True
    assert parsed["remote_desktop_present"] is True
    assert "ConnectToEIS" in parsed["remote_desktop_methods"]
    assert "AvailableDeviceTypes" in parsed["remote_desktop_properties"]
    assert parsed["screencast_present"] is True
    assert "SelectSources" in parsed["screencast_methods"]

    # Substring mention in an unrelated interface comment/name must not match.
    unrelated = '<node><interface name="org.example.FakeRemoteDesktop"/></node>'
    parsed_unrelated = probe.parse_introspection_xml(unrelated)
    assert parsed_unrelated["valid_xml"] is True
    assert parsed_unrelated["remote_desktop_present"] is False
    assert parsed_unrelated["screencast_present"] is False

    assert probe.parse_introspection_xml("<broken")["valid_xml"] is False


def test_capability_bitmask_decoders() -> None:
    assert probe.decode_device_types(3) == ["keyboard", "pointer"]
    assert probe.decode_device_types(7) == ["keyboard", "pointer", "touchscreen"]
    assert probe.decode_device_types(0) == []
    assert probe.decode_device_types(None) == []
    assert probe.decode_source_types(5) == ["monitor", "virtual"]
    assert probe.decode_cursor_modes(6) == ["embedded", "metadata"]


def test_receipt_sanitization_rejects_bus_ids_and_paths() -> None:
    clean = {
        "stack": "gnome",
        "verdict": "passed_pregrant",
        "dbus_portal": {"well_known_names": ["org.freedesktop.portal.Desktop"]},
    }
    probe.assert_receipt_sanitized(clean)

    for bad in (
        {"x": ":1.42"},
        {"x": "unix:path=/tmp/dbus-abc"},
        {"x": "/org/freedesktop/portal/desktop/session/1_42/fws_123"},
        {"x": "/org/freedesktop/portal/desktop/request/1_42/fw_123"},
        {"x": "/tmp/footwork-portal.abcd1234/receipt.json"},
        {"x": "/home/ubuntu/.config/portals.conf"},
    ):
        with pytest.raises(ValueError, match="unsanitized receipt"):
            probe.assert_receipt_sanitized(bad)


def test_sanitize_dbus_error_strips_arbitrary_exception_text() -> None:
    class FakeDBusError(Exception):
        name = "org.freedesktop.portal.Error.NotAllowed"

    err = linux_portal_pointer.PortalGrantRevoked(
        "secret token leaked /home/ubuntu/private", code="portal_grant_revoked"
    )
    err.__cause__ = FakeDBusError("private detail")
    summary = probe.sanitize_dbus_error(err)
    assert summary == {
        "type": "PortalGrantRevoked",
        "code": "portal_grant_revoked",
        "dbus_error": "org.freedesktop.portal.Error.NotAllowed",
    }
    assert "secret" not in json.dumps(summary)
    assert "/home/" not in json.dumps(summary)


def test_classify_verdict_distinguishes_pass_gap_and_missing_prerequisite() -> None:
    rd_ok = {
        "introspection": {"remote_desktop_present": True},
        "remote_desktop": {"pointer_supported": True},
    }
    qual_ok = {"status": "ready"}
    prod_pass = {
        "pre_cancelled_create_refused": True,
        "create_session_ok": True,
        "select_devices_ok": True,
        "start_cancelled_by_client": True,
        "session_closed": True,
        "restore_token_received": False,
    }
    assert (
        probe.classify_verdict(
            compositor_started=True,
            dbus_probe=rd_ok,
            dev_qualify_surface=qual_ok,
            prod_default=prod_pass,
            indep_default=None,
        )
        == "passed_pregrant"
    )
    # Missing compositor never passes.
    assert (
        probe.classify_verdict(
            compositor_started=False,
            dbus_probe=rd_ok,
            dev_qualify_surface=qual_ok,
            prod_default=prod_pass,
            indep_default=None,
        )
        == "blocked_prerequisite"
    )
    # Missing pointer capability never passes.
    assert (
        probe.classify_verdict(
            compositor_started=True,
            dbus_probe={"introspection": {"remote_desktop_present": True}, "remote_desktop": {"pointer_supported": False}},
            dev_qualify_surface=qual_ok,
            prod_default=prod_pass,
            indep_default=None,
        )
        == "blocked_prerequisite"
    )
    # Independent D-Bus succeeds while production client fails -> production_integration_gap.
    prod_timeout = {**prod_pass, "create_session_ok": False, "select_devices_ok": False, "start_cancelled_by_client": False}
    indep_ok = {
        "create_session": {"response_code": 0},
        "select_devices": {"response_code": 0},
        "start_and_cancel": {"request_close_replied_ok": True},
    }
    assert (
        probe.classify_verdict(
            compositor_started=True,
            dbus_probe=rd_ok,
            dev_qualify_surface=qual_ok,
            prod_default=prod_timeout,
            indep_default=indep_ok,
        )
        == "production_integration_gap"
    )
    # Read-only discovery mode.
    assert (
        probe.classify_verdict(
            compositor_started=True,
            dbus_probe=rd_ok,
            dev_qualify_surface=qual_ok,
            prod_default=None,
            indep_default=None,
        )
        == "discovered_readonly"
    )


def test_existing_session_diagnostic_is_unassessed_on_macos(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(probe.sys, "platform", "darwin")
    out_file = tmp_path / "portal.json"
    rc = probe.main(["--probe-existing", "--output", str(out_file)])
    assert rc == 0
    receipt = json.loads(capsys.readouterr().out)
    assert receipt["verdict"] == "unassessed"
    assert receipt["mode"] == "readonly_discovery"
    assert receipt["safety_invariants"]["pointer_events_posted"] == 0
    assert json.loads(out_file.read_text(encoding="utf-8"))["verdict"] == "unassessed"


def test_exercise_production_pregrant_lifecycle_cancels_before_grant(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    closed_sessions: list[str] = []

    class _FakeClient:
        def __init__(
            self,
            *,
            timeout_s: float = 5.0,
            cancel_event: threading.Event | None = None,
            select_screencast_sources: bool = True,
        ) -> None:
            self._cancel = cancel_event
            self._conn = type("_Conn", (), {"close": lambda self: None})()

        def create_session(self) -> str:
            if self._cancel is not None and self._cancel.is_set():
                raise linux_portal_pointer.PortalRequestCancelled("cancelled", code="portal_cancelled")
            return "/org/freedesktop/portal/desktop/session/1_42/fws_abc"

        def select_devices(self, session_handle: str, **_kwargs: Any) -> None:
            assert session_handle.startswith("/org/freedesktop/portal/desktop/session/")

        def start(self, session_handle: str, **_kwargs: Any) -> Any:
            assert self._cancel is not None
            assert self._cancel.wait(timeout=2.0)
            raise linux_portal_pointer.PortalRequestCancelled("cancelled during start", code="portal_cancelled")

        def close_session(self, session_handle: str) -> None:
            closed_sessions.append(session_handle)

    monkeypatch.setattr(linux_portal_pointer, "JeepneyRemoteDesktopClient", _FakeClient)
    res = probe.exercise_production_pregrant_lifecycle(cancel_delay_s=0.05, timeout_s=2.0)
    assert res["pre_cancelled_create_refused"] is True
    assert res["create_session_ok"] is True
    assert res["session_handle_valid_shape"] is True
    assert res["select_devices_ok"] is True
    assert res["start_cancelled_by_client"] is True
    assert res["start_outcome"] == "cancelled_by_client"
    assert res["restore_token_received"] is False
    assert res["session_closed"] is True
    assert len(closed_sessions) == 1
    probe.assert_receipt_sanitized(res)


def test_capability_free_executable_copies_only_when_file_caps_present(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = tmp_path / "kwin_wayland"
    src.write_bytes(b"\x7fELF-mock-binary")
    work = tmp_path / "work"
    work.mkdir()

    def fake_listxattr(path: Path) -> list[str]:
        return ["security.capability"] if Path(path) == src else []

    monkeypatch.setattr(probe.os, "listxattr", fake_listxattr, raising=False)
    exec_path, copied = probe._capability_free_executable(str(src), work)
    assert copied is True
    assert Path(exec_path).read_bytes() == src.read_bytes()
    assert Path(exec_path).name == "kwin_wayland"
    assert Path(exec_path).parent == work / "bin"

    monkeypatch.setattr(probe.os, "listxattr", lambda _p: [], raising=False)
    same_path, copied2 = probe._capability_free_executable(str(src), work)
    assert copied2 is False
    assert same_path == str(src)


def test_parse_introspection_xml_supports_backend_impl_interfaces() -> None:
    impl_xml = """\
<node>
  <interface name="org.freedesktop.impl.portal.RemoteDesktop">
    <method name="CreateSession"/>
    <method name="SelectDevices"/>
    <method name="Start"/>
    <property name="AvailableDeviceTypes" type="u" access="read"/>
    <property name="version" type="u" access="read"/>
  </interface>
</node>
"""
    parsed = probe.parse_introspection_xml(
        impl_xml, rd_iface=probe.IMPL_RD_IFACE, sc_iface=probe.IMPL_SC_IFACE
    )
    assert parsed["remote_desktop_present"] is True
    assert "ConnectToEIS" not in parsed["remote_desktop_methods"]
    assert parsed["screencast_present"] is False


def test_sanitize_dbus_error_preserves_backend_response_code_without_leaking_text() -> None:
    err = linux_portal_pointer.PortalBackendError(
        "secret /home/ubuntu detail (response=2)",
        code="portal_backend_error",
        response_code=2,
        dbus_error="org.freedesktop.portal.Error.Failed",
    )
    summary = probe.sanitize_dbus_error(err)
    assert summary == {
        "type": "PortalBackendError",
        "code": "portal_backend_error",
        "dbus_error": "org.freedesktop.portal.Error.Failed",
        "response_code": 2,
    }
    assert "secret" not in json.dumps(summary)


def test_exercise_production_pregrant_stop_before_start_never_calls_start(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[str] = []

    class _FakeClient:
        def __init__(
            self,
            *,
            timeout_s: float = 5.0,
            cancel_event: threading.Event | None = None,
            select_screencast_sources: bool = True,
            env: dict[str, str] | None = None,
        ) -> None:
            if env is not None and not env.get("DBUS_SESSION_BUS_ADDRESS"):
                raise linux_portal_pointer.PortalRemoteDesktopUnavailable(
                    "unset", code="portal_dbus_unconfigured"
                )
            self._cancel = cancel_event
            self._closed = False

        def create_session(self) -> str:
            if self._cancel is not None and self._cancel.is_set():
                raise linux_portal_pointer.PortalRequestCancelled("cancelled", code="portal_cancelled")
            events.append("create_session")
            return "/org/freedesktop/portal/desktop/session/1_42/fws_stop"

        def is_session_closed(self, _handle: str) -> bool:
            return self._closed

        def select_devices(self, _session_handle: str, **_kwargs: Any) -> None:
            events.append("select_devices")

        def start(self, _session_handle: str, **_kwargs: Any) -> Any:
            raise AssertionError("Start must never be called when stop_before_start=True")

        def close_session(self, _session_handle: str) -> None:
            self._closed = True
            events.append("close_session")

        def close(self) -> None:
            self._closed = True

    monkeypatch.setattr(linux_portal_pointer, "JeepneyRemoteDesktopClient", _FakeClient)
    res = probe.exercise_production_pregrant_lifecycle(stop_before_start=True)
    assert res["stop_before_start"] is True
    assert res["empty_env_refused_code"] == "portal_dbus_unconfigured"
    assert res["pre_cancelled_create_refused"] is True
    assert res["create_session_ok"] is True
    assert res["is_session_closed_while_open"] is False
    assert res["select_devices_ok"] is True
    assert res["start_outcome"] == "stopped_before_start"
    assert res["session_closed"] is True
    assert res["is_session_closed_after_close"] is True
    assert events == ["create_session", "select_devices", "close_session"]
    probe.assert_receipt_sanitized(res)
