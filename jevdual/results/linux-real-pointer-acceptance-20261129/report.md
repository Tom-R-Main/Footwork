# Linux Real-Pointer Acceptance Report · 2026-11-29 (`[FW-L7]`)

- **Branch / Commit:** `feat/linux-real-pointer` @ `19ca47e5`
- **Notebook Prediction:** `LPT7` -> resolved **held** (`LPTU7`) in [2026-11-29-linux-real-pointer.md](../../docs/notebook/2026-11-29-linux-real-pointer.md)
- **Host:** `omarchy` (`Linux 7.2.11-14-1-ARCH aarch64`, `Hyprland 0.56.2`, `wayland-1`)
- **Outputs:**
  - `HDMI-A-1`: `1920x1080 @ 1.0x` (`60.0 Hz`), logical `[0, 0, 1920, 1080]`
  - `DP-1`: `2560x1440 @ 1.25x` fractional HiDPI (`59.951 Hz`), logical `[1920, 0, 2048, 1152]`
- **Capture Helper:** installed `/usr/lib/demogeek/helpers/capture-helper` (`2,892,216` bytes, `2026-11-29 17:10`, `ScreenCast` v6 embedded cursor `cursor: true`, stored grant at `~/.local/state/demogeek/screencast-grant.json`, contents unread)
- **Structured metrics:** [acceptance.json](acceptance.json) (redacted; scratch MP4, raw `pointer-gestures.jsonl`, and temporary job dir removed after verification)

## Summary

All five `LPT7` acceptance gates passed on the live Hyprland desktop without disrupting running windows or leaving synthetic input state behind:

1. **Smooth real-pointer motion & fractional-HiDPI landing (`WlrVirtualPointerPoster`):**
   - `drag.default_poster()` selected `WlrVirtualPointerPoster` (`zwlr_virtual_pointer_manager_v1` v2 + `zwp_virtual_keyboard_manager_v1` v1).
   - Recorded `DP-1` (`1.25x`) sweeps `(3050, 220) -> (3770, 860)` and `(3770, 860) -> (3100, 320)` both returned `outcome == "arrived"`, `105` / `103` posted samples, `max_gap_s = 0.0190 s` / `0.0177 s` (`< 0.050 s`), and `0.0` logical px readback error (`dx = 0.0, dy = 0.0`).
   - Clean `HDMI-A-1` (`1.0x`) sweep `(340, 260) -> (1340, 760)` returned `outcome == "arrived"`, `109` posted samples, `max_gap_s = 0.0148 s`, `dx = 0.0, dy = 0.0`.
   - 5/5 single-move probes on `HDMI-A-1` (`1.0x`) and 5/5 single-move probes on `DP-1` (`1.25x`) landed with `max_dist = 0.0` logical px via `hyprctl -j cursorpos`.

2. **Embedded-cursor visibility in decoded MP4 (`123` frames, `1920x1080 @ 30 fps`):**
   - Static dwell intervals had `0.0` median changed pixels (`0/18` changed frames during initial dwell; median `0.0` during post-sweep dwells).
   - Active motion intervals showed localized cursor-sprite diffs (`~210–230` changed px/frame):
     - Sweep 1 (`31/32` frames): observed displacement `[+740.8, +658.8]` (`991.4 px`) vs planned `[+739.7, +657.6]` (`989.7 px`, **1.1 px X / 1.2 px Y** agreement).
     - Sweep 2 (`29/31` frames): observed displacement `[-688.0, -553.7]` (`883.1 px`) vs planned `[-688.3, -554.8]` (`884.1 px`, **0.3 px X / 1.1 px Y** agreement).

3. **`CLOCK_MONOTONIC` nanosecond alignment (`pointer-gestures.jsonl` vs `take.frames.json`):**
   - `take.frames.json` reported `timebase: 1/1` (`CLOCK_MONOTONIC` ns), `123` rows (`73` distinct timestamps) spanning `[441528745097160, 441532612412873]` (`3.8673 s`).
   - All `208` posted samples (`105 + 103`, `clock: "CLOCK_MONOTONIC"`, `timestamp_unit: "ns"`) fell strictly monotonically inside the frame span with `0` epoch offset: nearest-frame deltas median `8.954 ms` (max `15.896 ms`) on Sweep 1 and median `7.800 ms` (max `17.461 ms`) on Sweep 2.
   - All 4 `CLOCK_MONOTONIC` gesture marks were written as verified MP4 chapters (`0.825s`, `1.871s`, `2.487s`, `3.512s`).

4. **Capture health, `pw_registry` stop latency, and witness boundary:**
   - `CaptureRecord`: `is_finalized: true`, `is_complete: true`, `finalize_error: null`, `stop_reason: "requested"`, `cursor: true (effective)`, `encoder: "h264" (effective)`, `frame_counts: {written: 123, repeated: 50, superseded: 59, lost: 0}`, helper exit code `0`, empty stderr.
   - `pw_registry` cookie-correlated `producer_stopped` latency: **`44.798 ms`** (`< 1000 ms` budget; full `Stop` RPC roundtrip `146.347 ms`).
   - Standalone `capture-helper --job-dir` exercises the shared `WaylandStream::close_and_observe_stop` (`dg_pw_close_gate` -> `dg_pw_disconnect_receiver` -> `dg_portal_close_session` -> cookie-correlated `pw_registry` `global_remove`). Supervisor-witnessed `v3-source-witness-v1` runs when `demogeek-capture-supervisor` launches `capture-helper` with `--source-witness-fd`; this standalone take did not disturb the running `demogeek` desktop process.

5. **Live Linux guard negative controls (zero clicks):**
   - `linux_window_bounds()` read exact live bounds for `com.t3tools.T3Code` and `demogeek`.
   - `Filmed.admit` refused outside-window (`target_outside_window`) and keep-out (`target_in_keepout`) targets and admitted valid interior points.
   - `point_drag.app_at()` + `same_app()` matched active windows, flagged wrong-app mismatches (`point_covered`), and raised `LookupError` (`recipient_unreadable`) on empty desktop `(2100, 200)` and offscreen `(-50, -50)`.
   - Mid-flight cancellation of `WlrVirtualPointerPoster` stopped at `15 / 110` samples (`outcome: "aborted:cancelled"`), `poster.escape()` via `zwp_virtual_keyboard_v1` succeeded cleanly, and `left_button_down() == False`.
   - `HyprlandInputGuard` stayed quiet in-window and detected live cross-window focus changes (`aborted:pointer_contended:focus_changed:...`).
   - Cursor restored to `(1255.0, 162.0)` with `left_button_down() == False`.

## Scope & Qualification Boundaries

- Live Wayland real-pointer filming was qualified on **Hyprland 0.56.2** (`zwlr_virtual_pointer_manager_v1` + `zwp_virtual_keyboard_manager_v1`).
- **X11 `XTestPoster`** was qualified live under isolated `Xvfb` (`tests/test_linux_x11_pointer.py::test_xtest_poster_live_under_isolated_xvfb`) with real `XQueryPointer` `Button1Mask` and `XQueryKeymap` state verification.
- **GNOME/KDE Wayland `PortalRemoteDesktopPoster`** (`org.freedesktop.portal.RemoteDesktop` `ConnectToEIS` + `libei` primary, D-Bus `NotifyPointer*` fallback) was contract-verified via unit/mock suites (`tests/test_linux_portal_pointer.py`); live desktop verification on a GNOME Mutter or KDE KWin Wayland session remains future host-specific qualification because `xdg-desktop-portal-hyprland` does not advertise `RemoteDesktop`.
