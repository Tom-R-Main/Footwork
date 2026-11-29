"""Unit & wire-protocol tests for Hyprland / wlroots Wayland pointer posters (FW-L3)."""

from __future__ import annotations

import json
import os
import socket
import struct
import tempfile
import threading
from pathlib import Path

import pytest
from jevdual import drag, linux_pointer
from jevdual.linux_wayland_pointer import (
    BTN_LEFT,
    KEY_ESC,
    HyprctlFallbackPoster,
    WlrVirtualPointerPoster,
    WlrVirtualPointerUnavailable,
    _wl_pack_msg,
    _wl_pack_string,
    _wl_unpack_string,
)

OMARCHY_MONITORS = [
    {"id": 0, "name": "HDMI-A-1", "x": 0, "y": 0, "width": 1920, "height": 1080, "scale": 1.0, "transform": 0},
    {"id": 1, "name": "DP-1", "x": 1920, "y": 0, "width": 2560, "height": 1440, "scale": 1.25, "transform": 0},
]


class _MockHyprlandServer:
    """In-process Unix socket mimicking Hyprland's ``j/monitors``, ``j/cursorpos``, and ``dispatch``."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.cursor = [500.0, 500.0]
        self.commands: list[str] = []
        self._stop = threading.Event()
        self._sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._sock.bind(str(path))
        self._sock.listen(16)
        self._sock.settimeout(0.1)
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self) -> None:
        while not self._stop.is_set():
            try:
                conn, _ = self._sock.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            with conn:
                cmd = conn.recv(4096).decode("utf-8")
                self.commands.append(cmd)
                if cmd == "j/monitors":
                    reply = json.dumps(OMARCHY_MONITORS)
                elif cmd == "j/cursorpos":
                    reply = json.dumps({"x": round(self.cursor[0]), "y": round(self.cursor[1])})
                elif cmd.startswith("dispatch movecursor "):
                    _, _, xs, ys = cmd.split()
                    self.cursor = [float(int(xs)), float(int(ys))]
                    reply = "ok"
                else:
                    reply = "ok"
                conn.sendall(reply.encode("utf-8"))

    def close(self) -> None:
        self._stop.set()
        self._sock.close()
        self._thread.join(timeout=2)


class _MockWaylandServer:
    """In-process AF_UNIX Wayland wire server recording virtual pointer & virtual keyboard requests."""

    def __init__(self, path: Path, hypr: _MockHyprlandServer, *, advertise_vp: bool = True) -> None:
        self.path = path
        self.hypr = hypr
        self.advertise_vp = advertise_vp
        self.events: list[tuple[str, tuple]] = []
        self.bound: dict[int, str] = {}
        self.vptr_ids: set[int] = set()
        self.vkbd_ids: set[int] = set()
        self._stop = threading.Event()
        self._sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._sock.bind(str(path))
        self._sock.listen(8)
        self._sock.settimeout(0.1)
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self) -> None:
        while not self._stop.is_set():
            try:
                conn, _ = self._sock.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            self._handle(conn)

    def _handle(self, conn: socket.socket) -> None:
        extent = linux_pointer.desktop_extent(linux_pointer.parse_hyprland_monitors(OMARCHY_MONITORS))
        registry_id: int | None = None
        buf = bytearray()
        with conn:
            conn.settimeout(0.5)
            while not self._stop.is_set():
                try:
                    data, ancdata, _flags, _addr = conn.recvmsg(65536, socket.CMSG_SPACE(16))
                except TimeoutError:
                    continue
                except OSError:
                    break
                for cmsg_level, cmsg_type, cmsg_data in ancdata:
                    if cmsg_level == socket.SOL_SOCKET and cmsg_type == socket.SCM_RIGHTS:
                        for i in range(0, len(cmsg_data), 4):
                            (fd,) = struct.unpack_from("=i", cmsg_data, i)
                            os.close(fd)
                if not data:
                    break
                buf.extend(data)
                while len(buf) >= 8:
                    obj_id, size_op = struct.unpack_from("=II", buf, 0)
                    size, opcode = size_op >> 16, size_op & 0xFFFF
                    if len(buf) < size:
                        break
                    payload = bytes(buf[8:size])
                    del buf[:size]
                    if obj_id == 1 and opcode == 1:  # get_registry
                        (registry_id,) = struct.unpack("=I", payload)
                        globals_list = [(1, "wl_seat", 9), (29, "zwp_virtual_keyboard_manager_v1", 1)]
                        if self.advertise_vp:
                            globals_list.append((30, "zwlr_virtual_pointer_manager_v1", 2))
                        for gname, giface, gver in globals_list:
                            gp = struct.pack("=I", gname) + _wl_pack_string(giface) + struct.pack("=I", gver)
                            conn.sendall(_wl_pack_msg(registry_id, 0, gp))
                    elif obj_id == 1 and opcode == 0:  # sync
                        (cb_id,) = struct.unpack("=I", payload)
                        conn.sendall(_wl_pack_msg(cb_id, 0, struct.pack("=I", 1)))
                    elif obj_id == registry_id and opcode == 0:  # bind
                        (gname,) = struct.unpack_from("=I", payload, 0)
                        giface, off = _wl_unpack_string(payload, 4)
                        gver, new_id = struct.unpack_from("=II", payload, off)
                        self.bound[new_id] = giface
                        self.events.append(("bind", (gname, giface, gver, new_id)))
                    elif self.bound.get(obj_id) == "zwlr_virtual_pointer_manager_v1" and opcode == 0:
                        seat_id, vptr_id = struct.unpack("=II", payload)
                        self.vptr_ids.add(vptr_id)
                        self.events.append(("create_virtual_pointer", (seat_id, vptr_id)))
                    elif self.bound.get(obj_id) == "zwp_virtual_keyboard_manager_v1" and opcode == 0:
                        seat_id, vkbd_id = struct.unpack("=II", payload)
                        self.vkbd_ids.add(vkbd_id)
                        self.events.append(("create_virtual_keyboard", (seat_id, vkbd_id)))
                    elif obj_id in self.vptr_ids:
                        if opcode == 1:  # motion_absolute
                            t_ms, vx, vy, ex, ey = struct.unpack("=IIIII", payload)
                            lx = extent.min_x + (vx / ex) * extent.width
                            ly = extent.min_y + (vy / ey) * extent.height
                            self.hypr.cursor = [lx, ly]
                            self.events.append(("motion_absolute", (t_ms, vx, vy, ex, ey)))
                        elif opcode == 2:  # button
                            t_ms, btn, state = struct.unpack("=III", payload)
                            self.events.append(("button", (t_ms, btn, state)))
                        elif opcode == 4:  # frame
                            self.events.append(("frame", ()))
                        elif opcode == 8:  # destroy
                            self.events.append(("destroy_pointer", (obj_id,)))
                    elif obj_id in self.vkbd_ids:
                        if opcode == 0:  # keymap
                            fmt, sz = struct.unpack("=II", payload)
                            self.events.append(("keymap", (fmt, sz)))
                        elif opcode == 1:  # key
                            t_ms, key, state = struct.unpack("=III", payload)
                            self.events.append(("key", (t_ms, key, state)))
                        elif opcode == 3:  # destroy
                            self.events.append(("destroy_keyboard", (obj_id,)))

    def close(self) -> None:
        self._stop.set()
        self._sock.close()
        self._thread.join(timeout=2)


def test_wlr_virtual_pointer_poster_drives_move_drag_escape_and_teardown() -> None:
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="fw-wl-") as td:
        base = Path(td)
        hypr = _MockHyprlandServer(base / "h.sock")
        wl = _MockWaylandServer(base / "w-1", hypr, advertise_vp=True)
        try:
            poster = WlrVirtualPointerPoster(wayland_socket=wl.path, hypr_socket=hypr.path)
            assert "zwlr_virtual_pointer_v1" in poster.posted_basis
            assert poster.location() == (500.0, 500.0)

            # Play a smooth move onto fractional-scale DP-1 (x=2500.4, y=600.6)
            plan = drag.DragPlan(
                start=(500.0, 500.0),
                end=(2500.4, 600.6),
                samples=(
                    drag.Sample(0.0, 500.0, 500.0),
                    drag.Sample(0.01, 1500.2, 550.3),
                    drag.Sample(0.02, 2500.4, 600.6),
                ),
                seed="wlr",
                max_step_pt=1200.0,
            )

            class FakeClock:
                def __init__(self) -> None:
                    self.t = 0.0

                def now(self) -> float:
                    return self.t

                def sleep_until(self, target: float) -> None:
                    self.t = max(self.t, target)

            res = drag.play_move(plan, poster, FakeClock(), drag.DragSettings())
            assert res.outcome == "arrived" and res.posted_drags == 2
            assert poster.location() == (2500.0, 601.0)

            # Button press -> drag -> Escape -> release
            poster.down(2500.0, 601.0)
            assert poster.left_button_down() is True
            poster.drag(2600.0, 620.0)
            poster.escape()
            poster.up(2600.0, 620.0)
            assert poster.left_button_down() is False
            poster.close()

            button_events = [args for kind, args in wl.events if kind == "button"]
            assert [(b, s) for _, b, s in button_events] == [(BTN_LEFT, 1), (BTN_LEFT, 0)]
            key_events = [args for kind, args in wl.events if kind == "key"]
            assert [(k, s) for _, k, s in key_events] == [(KEY_ESC, 1), (KEY_ESC, 0)]
            assert any(kind == "destroy_pointer" for kind, _ in wl.events)
            assert any(kind == "destroy_keyboard" for kind, _ in wl.events)
        finally:
            wl.close()
            hypr.close()


def test_wlr_absent_falls_back_explicitly_to_hyprctl_movecursor_motion_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="fw-wl-") as td:
        rt = Path(td)
        (rt / "hypr" / "sig1").mkdir(parents=True)
        hypr = _MockHyprlandServer(rt / "hypr" / "sig1" / ".socket.sock")
        wl = _MockWaylandServer(rt / "wayland-1", hypr, advertise_vp=False)
        try:
            # Direct WlrVirtualPointerPoster refuses cleanly when protocol is absent
            with pytest.raises(WlrVirtualPointerUnavailable, match="zwlr_virtual_pointer_manager_v1"):
                WlrVirtualPointerPoster(wayland_socket=wl.path, hypr_socket=hypr.path)

            # create_linux_poster selects guarded HyprctlFallbackPoster with explicit posted_basis
            monkeypatch.setenv("XDG_RUNTIME_DIR", str(rt))
            monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-1")
            monkeypatch.setenv("HYPRLAND_INSTANCE_SIGNATURE", "sig1")
            poster = linux_pointer.create_linux_poster()
            assert isinstance(poster, HyprctlFallbackPoster)
            assert (
                "fallback" in poster.posted_basis
                and "zwlr_virtual_pointer_manager_v1 unavailable" in poster.posted_basis
            )

            poster.move(2500.4, 600.6)
            assert poster.location() == (2500.0, 601.0)
            assert "dispatch movecursor 2500 601" in hypr.commands

            # Motion-only fallback explicitly refuses press/drag/release rather than faking clicks
            for op in (poster.down, poster.drag, poster.up):
                with pytest.raises(linux_pointer.LinuxPointerUnavailable, match="motion only"):
                    op(2500.0, 601.0)
        finally:
            wl.close()
            hypr.close()
