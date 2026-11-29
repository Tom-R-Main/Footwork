"""Unit and isolated-Xvfb integration tests for Linux X11 XTestPoster (FW-L5)."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time

import pytest
from jevdual import drag, linux_pointer
from jevdual.linux_x11_pointer import BUTTON1_MASK, BUTTON3_MASK, XTestPoster


class _FakeXTestBackend:
    def __init__(self) -> None:
        self.pos = [100.0, 100.0]
        self.mask = 0
        self.keymap = bytes(32)
        self.events: list[tuple] = []
        self.closed = False

    def motion(self, x: int, y: int) -> None:
        self.pos = [float(x), float(y)]
        self.events.append(("motion", x, y))

    def button(self, button: int, pressed: bool) -> None:
        if button == 1:
            if pressed:
                self.mask |= BUTTON1_MASK
            else:
                self.mask &= ~BUTTON1_MASK
        self.events.append(("button", button, pressed))

    def escape(self) -> None:
        self.events.append(("escape",))

    def query_pointer(self) -> tuple[float, float, int]:
        return (self.pos[0], self.pos[1], self.mask)

    def query_keymap(self) -> bytes:
        return self.keymap

    def close(self) -> None:
        self.closed = True


class _FakeClock:
    def __init__(self) -> None:
        self.t = 0.0

    def now(self) -> float:
        return self.t

    def sleep_until(self, target: float) -> None:
        self.t = max(self.t, target)


def test_xtest_poster_move_drag_abort_and_foreign_input() -> None:
    backend = _FakeXTestBackend()
    extent = linux_pointer.DesktopExtent(0.0, 0.0, 1280.0, 900.0)
    poster = XTestPoster(backend=backend, extent=extent)

    assert "XTestFakeMotionEvent" in poster.posted_basis
    assert poster.left_button_down() is False
    assert poster.foreign_input() is None

    # Smooth move
    move_plan = drag.DragPlan(
        start=(100.0, 100.0),
        end=(200.4, 250.6),
        samples=(drag.Sample(0.0, 100.0, 100.0), drag.Sample(0.01, 150.2, 175.3), drag.Sample(0.02, 200.4, 250.6)),
        seed="xtest-move",
        max_step_pt=100.0,
    )
    res_move = drag.play_move(move_plan, poster, _FakeClock(), drag.DragSettings())
    assert res_move.outcome == "arrived" and poster.location() == (200.0, 251.0)

    # Full drag: left button down during drag, up after release
    drag_plan = drag.DragPlan(
        start=(200.0, 251.0),
        end=(400.0, 350.0),
        samples=(drag.Sample(0.0, 200.0, 251.0), drag.Sample(0.01, 300.0, 300.0), drag.Sample(0.02, 400.0, 350.0)),
        seed="xtest-drag",
        max_step_pt=150.0,
    )
    res_drag = drag.play_drag(drag_plan, poster, _FakeClock(), drag.DragSettings())
    assert res_drag.outcome == "dropped" and poster.left_button_down() is False
    assert ("button", 1, True) in backend.events and ("button", 1, False) in backend.events

    # Foreign right button and foreign key detection
    backend.mask |= BUTTON3_MASK
    assert poster.foreign_input() == "right_down"
    backend.mask = 0
    backend.keymap = b"\x01" + bytes(31)
    assert poster.foreign_input() == "key_down"
    backend.keymap = bytes(32)

    # Out-of-bounds refusal
    with pytest.raises(ValueError, match="outside desktop extent"):
        poster.move(5000.0, 100.0)

    poster.close()
    assert backend.closed is True


@pytest.mark.skipif(sys.platform != "linux" or not shutil.which("Xvfb"), reason="requires Linux + Xvfb")
def test_xtest_poster_live_under_isolated_xvfb(monkeypatch: pytest.MonkeyPatch) -> None:
    r_fd, w_fd = os.pipe()
    proc = subprocess.Popen(
        ["Xvfb", "-displayfd", str(w_fd), "-screen", "0", "1280x900x24", "-nolisten", "tcp"],
        pass_fds=(w_fd,),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    os.close(w_fd)
    try:
        disp_num = b""
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline and b"\n" not in disp_num:
            chunk = os.read(r_fd, 64)
            if not chunk:
                break
            disp_num += chunk
        os.close(r_fd)
        display = f":{disp_num.decode().strip()}"
        monkeypatch.setenv("DISPLAY", display)
        monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
        monkeypatch.delenv("HYPRLAND_INSTANCE_SIGNATURE", raising=False)

        poster = linux_pointer.create_linux_poster()
        assert isinstance(poster, XTestPoster)
        try:
            poster.move(100.0, 120.0)
            assert poster.location() == (100.0, 120.0)

            plan = drag.DragPlan(
                start=(100.0, 120.0),
                end=(320.0, 260.0),
                samples=(
                    drag.Sample(0.0, 100.0, 120.0),
                    drag.Sample(0.015, 210.0, 190.0),
                    drag.Sample(0.030, 320.0, 260.0),
                ),
                seed="xvfb-live",
                max_step_pt=140.0,
            )
            clock = drag.MonotonicClock()
            res_move = drag.play_move(plan, poster, clock, drag.DragSettings())
            assert res_move.outcome == "arrived" and poster.location() == (320.0, 260.0)

            drag_plan = drag.DragPlan(
                start=(320.0, 260.0),
                end=(520.0, 420.0),
                samples=(
                    drag.Sample(0.0, 320.0, 260.0),
                    drag.Sample(0.015, 420.0, 340.0),
                    drag.Sample(0.030, 520.0, 420.0),
                ),
                seed="xvfb-drag",
                max_step_pt=140.0,
            )
            res_drag = drag.play_drag(drag_plan, poster, clock, drag.DragSettings())
            assert res_drag.outcome == "dropped"
            assert poster.left_button_down() is False
            assert poster.location() == (520.0, 420.0)

            # Aborted drag triggers Escape + releases button
            abort_calls = 0

            def cancel_mid_drag() -> bool:
                nonlocal abort_calls
                abort_calls += 1
                return abort_calls >= 3

            poster.move(100.0, 120.0)
            res_abort = drag.play_drag(plan, poster, clock, drag.DragSettings(), cancelled=cancel_mid_drag)
            assert res_abort.outcome == "aborted:cancelled"
            assert res_abort.escape_sent is True
            assert poster.left_button_down() is False
        finally:
            poster.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=3)
