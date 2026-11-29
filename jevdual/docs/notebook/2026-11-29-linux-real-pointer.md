# Linux real-pointer delivery (Hyprland Wayland, Portal, X11)

## LP0 · exploratory · 2026-11-29 16:09
Question: What Wayland input globals, Hyprland logical monitor/client geometry, portal services, `/dev/uinput` permissions, clock domains, and capture binaries exist on the `omarchy` (`linux/arm64`) target host?
Test: Read-only probe on `omarchy` (`Linux 7.2.11-14-1-ARCH aarch64`, `Hyprland 0.56.2`): Wayland wire-protocol `wl_display.get_registry` + `sync` against `$XDG_RUNTIME_DIR/$WAYLAND_DISPLAY`, `hyprctl -j monitors`/`clients`/`cursorpos`, `systemctl --user` + D-Bus introspection of `org.freedesktop.portal.Desktop`, `ls -l` / `getfacl /dev/uinput`, `CLOCK_MONOTONIC` vs `CLOCK_MONOTONIC_RAW` samples, and DemoGeek `capture-helper` path check.
Refs: Siftable Footwork DAG `[FW-L0]` (`9598688c-6a13-43fa-991d-aabb3993fc35`).

## LPU0 · update · 2026-11-29 16:12
Observed: On `omarchy` (`WAYLAND_DISPLAY=wayland-1`, `Hyprland 0.56.2`): (1) 72 Wayland globals advertised including `zwlr_virtual_pointer_manager_v1` v2 (name 30), `zwp_virtual_keyboard_manager_v1` v1 (name 29), `wl_seat` v9 (name 1), `wl_output` v4 (names 71, 72), `zxdg_output_manager_v1` v3 (name 9); C libraries `libwayland-client` 1.26.0, `libei`/`liboeffis` 1.6.0, `libXtst` 1.2.6 installed; venv has `jeepney` 0.9.0. (2) `hyprctl -j monitors` reports `HDMI-A-1` (`id=0`, `x=0,y=0`, `1920x1080`, `scale=1.0`, `transform=0` -> logical `1920x1080`) and `DP-1` (`id=1`, `x=1920,y=0`, `2560x1440`, `scale=1.25`, `transform=0` -> logical `2048x1152`), giving combined logical desktop `x in [0, 3968)`, `y in [0, 1152)`. `hyprctl -j cursorpos` returns integer `{x, y}`; `hyprctl -j clients` exposes `at`, `size`, `monitor`, `class`, `pid`, `stableId`, `mapped`, `hidden`. (3) `/dev/uinput` is `crw------- root:root` (no ACLs, inaccessible to non-root user `tom`). `xdg-desktop-portal-hyprland` exposes `Screenshot`, `ScreenCast`, `GlobalShortcuts`, `InputCapture`; `org.freedesktop.portal.RemoteDesktop` is absent on D-Bus. (4) `CLOCK_MONOTONIC` trails `CLOCK_MONOTONIC_RAW` by `-5,450,239,557` ns (~5.45 s), drifting ~0.21 ms over 29 s under NTP slew. (5) Prebuilt DemoGeek `capture-helper` is installed at `/usr/lib/demogeek/helpers/capture-helper`.
Inferred: `zwlr_virtual_pointer_manager_v1` v2 (+ `zwp_virtual_keyboard_manager_v1` v1 for Escape) is viable as the primary `omarchy` Wayland backend without root `/dev/uinput` or `RemoteDesktop` portal, and switching Linux `pointer_trace.CLOCK` from `CLOCK_MONOTONIC_RAW` to `CLOCK_MONOTONIC` is required to avoid a >5 s offset against DemoGeek `frames.json` / `spa_meta_header.pts`.
Next: Pre-register predictions and implement `[FW-L1]` (platform pointer seam + `CLOCK_MONOTONIC` ns) and `[FW-L2]` (Linux logical HiDPI geometry), followed by `[FW-L3]` (`zwlr_virtual_pointer_manager_v1` + `hyprctl` fallback), `[FW-L5]` (`XTest`), `[FW-L6]` (Linux guards), `[FW-L4]` (portal EIS/D-Bus), and `[FW-L7]` (live Hyprland `ScreenCast` v6 acceptance take on `omarchy`).
Refs: Siftable `[FW-L0]` (`9598688c-6a13-43fa-991d-aabb3993fc35`); `jevdual/python/jevdual/pointer_trace.py`; `jevdual/python/jevdual/drag.py`; `jevdual/python/jevdual/filmed.py`.

## LPT1 · prediction · 2026-11-29 16:50
Question: Can we decouple `filmed.py`, `point_drag.py`, `native.py`, `drag.py`, and `pointer_trace.py` from hardcoded macOS `QuartzPoster`/`AppKit` calls and switch Linux `pointer_trace.CLOCK` to `CLOCK_MONOTONIC` without breaking any existing macOS tests or `QuartzPoster` monkeypatch seams?
Hypothesis: Routing production callers through `drag.default_poster()` (honoring an overridden `drag.QuartzPoster` class attribute before platform dispatch), adding optional `poster.location_matches(loc, expected)` and `poster.posted_basis` hooks, dispatching `display_geometry()` and `app_at()` by platform, and selecting `CLOCK_MONOTONIC` on non-macOS hosts gives a clean Linux seam with zero macOS regressions.
Test: Run all existing pointer/drag/filmed/session tests (`tests/test_drag.py`, `tests/test_drag_points.py`, `tests/test_drag_session.py`, `tests/test_filmed_session.py`, `tests/test_filmed_page_pointer.py`, `tests/test_pointer_records.py`, `tests/test_pointer_delivery.py`) plus new cross-platform seam and `CLOCK_MONOTONIC` unit tests on both macOS and `omarchy`.
Predicts: On macOS `CLOCK == "CLOCK_UPTIME_RAW"` and all existing pointer/filmed/drag tests pass unchanged; on Linux `CLOCK == "CLOCK_MONOTONIC"` (within 5 ms of `time.clock_gettime_ns(time.CLOCK_MONOTONIC)`) and `default_poster()` routes to the Linux poster factory while still honoring test monkeypatches on `drag.QuartzPoster`.
Against: Any existing macOS pointer/filmed/drag test regresses, `CLOCK` remains `CLOCK_MONOTONIC_RAW` on Linux, or `QuartzPoster` monkeypatches stop intercepting `default_poster()`.
Refs: Siftable `[FW-L1]` (`b2e00fc3-5e86-4761-9f92-4d2eea1f8326`); `jevdual/python/jevdual/drag.py`; `jevdual/python/jevdual/pointer_trace.py`.

## LPT2 · prediction · 2026-11-29 16:50
Question: Does computing Linux logical monitor rects (`width/scale x height/scale` with transform swap and monitor `x, y` offsets) and mapping logical points into combined bounding-box `(x, y, extent_w, extent_h)` match `omarchy` Hyprland's real multi-monitor layout (`HDMI-A-1` 1.0x + `DP-1` 1.25x) and `pointer_gesture/1` scale lookup?
Hypothesis: Parsing Hyprland IPC `j/monitors` (with X11 root/RandR fallback) into logical `DisplayGeometry` entries using `transform % 2 == 1` axis swap and division by `scale`, then translating global logical `(x, y)` relative to `(min_x, min_y)` over `(max_x - min_x, max_y - min_y)` for `zwlr_virtual_pointer_v1.motion_absolute`, yields exact logical bounds `[0, 0, 1920, 1080]` (`scale=1.0`) and `[1920, 0, 2048, 1152]` (`scale=1.25`) and exact per-point `backing_scale` and extent coordinates across mixed fractional scales, transforms, and negative monitor offsets.
Test: Unit tests covering `omarchy`'s exact `j/monitors` payload (`HDMI-A-1` + `DP-1`), rotated (`transform=1,3`) displays, negative offsets, disabled monitors, X11 fallback, and live `hyprctl -j monitors` readback on `omarchy`.
Predicts: `linux_display_geometry()` on `omarchy` returns exact logical bounds matching `hyprland.rs` (`[0,0,1920,1080]` at `1.0` and `[1920,0,2048,1152]` at `1.25`), `scale_at((2500, 500)) == 1.25`, `scale_at((500, 500)) == 1.0`, and round-trip logical->virtual-pointer extent mapping has <= 0.5 logical px quantization error.
Against: Logical bounds disagree with `hyprctl -j clients` `at`/`size` ranges on `DP-1`, rotated monitors fail to swap width/height, or negative-offset layouts produce out-of-range uint32 coordinates for `motion_absolute`.
Refs: Siftable `[FW-L2]` (`e73645bd-a972-42d7-b925-0b95a22396ec`); `demogeek/capture/crates/capture-helper/src/linux/hyprland.rs`.

## LPTU1 · update · 2026-11-29 16:55
Resolves: LPT1 = held
Observed: On macOS (`fc14b957`), `ruff` passed, `pointer_trace.CLOCK == "CLOCK_UPTIME_RAW"`, and all 384 pointer/drag/filmed tests passed unchanged (including all `QuartzPoster` monkeypatches). On `omarchy` (`f8057bc4`), `ruff` passed, `pointer_trace.CLOCK == "CLOCK_MONOTONIC"` (bracketed within `time.clock_gettime_ns(time.CLOCK_MONOTONIC)`), and 372 pointer/drag/filmed/seam tests passed with 0 failures.
Inferred: `drag.default_poster()` + `CLOCK_MONOTONIC` on Linux provides a clean cross-platform seam with zero macOS regressions.
Next: Close `[FW-L1]` and proceed to `[FW-L3]`.
Refs: commits `fc14b957`, `f8057bc4`; `jevdual/tests/test_linux_pointer_seam.py`.

## LPTU2 · update · 2026-11-29 16:55
Resolves: LPT2 = held
Observed: On `omarchy` (`f8057bc4`), live `pointer_trace.display_geometry()` returned `HDMI-A-1` `[0,0,1920,1080]` (`backing_scale=1.0`) and `DP-1` `[1920,0,2048,1152]` (`backing_scale=1.25`), `desktop_extent` returned `3968x1152`, and `logical_to_virtual_pointer` round-tripped `(500,500)` and `(2500,500)` with 0.0 logical px error. All 14 deterministic unit tests (including rotated transforms, disabled monitors, negative offsets, and out-of-bounds refusals) passed on both macOS and `omarchy`.
Inferred: The logical HiDPI display model and bounding-box virtual-pointer mapping match Hyprland's compositor space cleanly.
Next: Close `[FW-L2]` and implement `[FW-L3]`.
Refs: commit `f8057bc4`; `jevdual/python/jevdual/linux_pointer.py`; `jevdual/tests/test_linux_hidpi_geometry.py`.

## LPT3 · prediction · 2026-11-29 16:55
Question: Can a pure-Python Wayland wire-protocol client binding `zwlr_virtual_pointer_manager_v1` (with `zwp_virtual_keyboard_manager_v1` for Escape and guarded `hyprctl dispatch movecursor` fallback only when the protocol global is absent) drive the real Hyprland hardware cursor on `omarchy` across both `HDMI-A-1` (1.0x) and `DP-1` (1.25x) in compositor logical coordinates and pass `play_move` acknowledgement?
Hypothesis: Binding `wl_seat` + `zwlr_virtual_pointer_manager_v1.create_virtual_pointer`, posting `motion_absolute(time_ms, vx, vy, x_extent, y_extent)` + `frame()` with a `wl_display.sync` roundtrip, reading back logical cursor position via Hyprland IPC `j/cursorpos`, and matching within 1 logical px quantization via `location_matches` moves the real cursor accurately on both 1.0x and 1.25x displays without root `/dev/uinput` or extra pip dependencies.
Test: Unit tests with an in-process mock Wayland `AF_UNIX` server + mock Hyprland IPC socket (verifying exact wire opcodes for `motion_absolute`, `button`, `frame`, `destroy`, `Escape`, and protocol-absent `hyprctl` fallback with explicit `posted_basis`), followed by a live `omarchy` verification moving the real cursor on `HDMI-A-1` and `DP-1` and restoring its original position.
Predicts: Mock Wayland wire-protocol and fallback unit tests pass on macOS and `omarchy`; on live `omarchy`, `WlrVirtualPointerPoster` moves the real cursor to target logical coordinates on both `HDMI-A-1` (1.0x) and `DP-1` (1.25x) within <= 1 logical px readback error via `hyprctl -j cursorpos`, completes `drag.play_move` with `outcome == "arrived"`, and tears down cleanly.
Against: Hyprland rejects the wire-protocol message (`wl_display.error`), `motion_absolute` lands off-target by the `1.25x` monitor scale factor on `DP-1`, `play_move` aborts with `playback_stall`, or fallback silently engages when `zwlr_virtual_pointer_manager_v1` is present.
Refs: Siftable `[FW-L3]` (`4186bad9-ae11-4979-a49f-0ccdc5283aa2`); `jevdual/python/jevdual/linux_pointer.py`.

## LPTU3 · update · 2026-11-29 17:00
Resolves: LPT3 = held
Observed: On live `omarchy` (`Hyprland 0.56.2`, `wayland-1`, commit `740c57bd`), `drag.default_poster()` selected `WlrVirtualPointerPoster` (`posted_basis`: `zwlr_virtual_pointer_v1 motion_absolute/button/frame; not compositor delivery`). Motion-only readbacks via `hyprctl -j cursorpos` landed with `dx=0.0, dy=0.0` on both `HDMI-A-1` (`1.0x`, `(640,360)`) and `DP-1` (`1.25x` fractional HiDPI, `(2500,500)`). A real 83-sample CUA-planned `drag.play_move` across `DP-1` (`(2400,450)` -> `(2700,620)`) completed with `outcome='arrived'`, `posted_drags=83`, `max_gap_s=10.90 ms`, `max_post_s=6.12 ms`, `max_ack_s=0.41 ms`, `final_location=[2700.0,620.0]` (`dx=0, dy=0`), `clock='CLOCK_MONOTONIC'`, `backing_scale=1.25`, `geometry_complete=True`, and clean cursor restore + teardown. Note: mock `AF_UNIX` tests initially hit Linux's 108-byte `sun_path` limit under long harness `TMPDIR`; fixed to use short `/tmp` temp dirs.
Inferred: Direct pure-Python `zwlr_virtual_pointer_manager_v1` wire protocol moves Hyprland's real hardware cursor with exact logical HiDPI accuracy and ~10.9 ms max gap without root `/dev/uinput` or extra pip dependencies.
Next: Submit `[FW-L3]` for review, then advance to `[FW-L5]` (X11 XTest), `[FW-L6]` (Linux safety guards), `[FW-L4]` (GNOME/KDE portal EIS/D-Bus), and `[FW-L7]` (live Hyprland `ScreenCast` v6 embedded-cursor acceptance take on `omarchy`).
Refs: commit `740c57bd`; `jevdual/python/jevdual/linux_wayland_pointer.py`; `jevdual/tests/test_linux_wayland_pointer.py`.

## LPT6 · prediction · 2026-11-29 17:05
Question: Can Linux window-bounds, `app_at(point)` recipient hit-testing (Hyprland IPC `j/clients`/`j/layers`/`j/monitors` + X11 stacking fallback), foreign-input/focus-change detection, and uncertain button-release fail-closed guards match Footwork's macOS safety refusals (`point_covered`, `recipient_unreadable`, `pointer_contended`, `EXIT_HELD`) without breaking live Hyprland or X11 motion?
Hypothesis: Selecting the topmost mapped, non-hidden client on each monitor's active workspace (ordered by fullscreen, floating, and lowest `focusHistoryID`, while flagging blocking `overlay` layer surfaces first) identifies the true recipient at logical `(x, y)` on Hyprland; monitoring `j/activewindow` + `j/layers` catches focus steals and prompts mid-gesture; and surfacing Wayland post errors on `up()` triggers `EXIT_HELD` claim retention in `point_drag.py`.
Test: Deterministic unit and negative-control tests covering `point_covered` (foreign window, floating modal, overlay layer prompt), inactive-workspace exclusion, `recipient_unreadable` (empty desktop), focus-change foreign-input abort, uncertain button release (`EXIT_HELD`), plus read-only live `linux_app_at()` check on `omarchy`.
Predicts: All unit/negative-control tests pass on macOS and `omarchy`; on live `omarchy`, read-only `linux_app_at()` resolves active mapped clients on `HDMI-A-1` and `DP-1` without moving the cursor or disrupting Hyprland windows.
Against: An inactive-workspace window masks an active window, an overlay prompt is ignored, or an errored release silently reports `left_button_down() == False`.
Refs: Siftable `[FW-L6]` (`0c9a3a17-47bc-467f-ae4c-2c065dc1e3c0`); `jevdual/python/jevdual/point_drag.py`.

## LPT5 · prediction · 2026-11-29 17:05
Question: Does a ctypes `libX11`/`libXtst` `XTestPoster` (`XTestFakeMotionEvent`, `XTestFakeButtonEvent`, `XTestFakeKeyEvent` Escape, `XQueryPointer` real location & `Button1Mask` state) satisfy `drag.Poster` and execute smooth moves, drags, and abort/Escape releases cleanly inside an isolated `Xvfb` + `openbox` session on `omarchy`?
Hypothesis: Verifying `XTestQueryExtension` at init, posting `XTestFakeMotionEvent`/`ButtonEvent` with `XSync`, reading live cursor position and `Button1Mask` (`0x100`) from `XQueryPointer`, and checking foreign button/key masks gives a self-contained X11 fallback backend with real OS button-up confirmation.
Test: Unit/mock tests on macOS and `omarchy`, plus live isolated `Xvfb` + `openbox` integration test on `omarchy` exercising `move()`, `play_move()`, `play_drag()` (verifying `Button1Mask` down mid-drag and up post-release), and cancelled-drag `Escape` + release.
Predicts: Mock tests pass on macOS and `omarchy`; isolated `Xvfb` + `openbox` live test on `omarchy` completes `play_move` (`arrived`), `play_drag` (`dropped`, `left_button_down() == False` after release), and aborted drag (`aborted:cancelled`, `escape_sent=True`, `left_button_down() == False`) with zero contact with Hyprland.
Against: `XTestQueryExtension` fails under `Xvfb`, `XQueryPointer` fails to reflect posted position or `Button1Mask`, or an aborted drag leaves the left button pressed.
Refs: Siftable `[FW-L5]` (`401b4a99-aa04-4ee7-aeb2-47fccdca232c`); `jevdual/python/jevdual/drag.py`.

## LPT4 · prediction · 2026-11-29 17:05
Question: Can `PortalRemoteDesktopPoster` support GNOME/KDE Wayland `org.freedesktop.portal.RemoteDesktop` via `ConnectToEIS` + `libei` as primary transport with clean fallback to D-Bus `NotifyPointerMotionAbsolute` / `NotifyPointerButton` / `NotifyKeyboardKeycode` and non-secret restore-token custody?
Hypothesis: Separating the D-Bus `RemoteDesktop` session client (using installed `jeepney` with a redacting token wrapper) from the `libei` ctypes sender backend allows `ConnectToEIS` + `libei` when supported, deterministic fallback to D-Bus `NotifyPointer*` with explicit `posted_basis` when EIS is unavailable, and full offline contract testing via fake D-Bus/EIS doubles.
Test: Contract test suite (`tests/test_linux_portal_pointer.py`) covering primary `ConnectToEIS`+`libei` path, EIS-unavailable D-Bus `NotifyPointer*` fallback, abort/Escape + button-always-released cleanup, restore-token redaction across logs/errors/traces, and `create_linux_poster()` backend selection order.
Predicts: All contract tests pass on macOS and `omarchy` with zero token leakage and explicit `posted_basis` distinction between EIS and D-Bus fallback; `create_linux_poster()` keeps `zwlr_virtual_pointer_manager_v1` primary on Hyprland and selects portal only when wlroots is absent and `RemoteDesktop` is present.
Against: Restore tokens appear in any repr/error/trace string, EIS failure crashes instead of falling back to D-Bus `NotifyPointer*`, or portal probing breaks Hyprland/X11 poster selection.
Refs: Siftable `[FW-L4]` (`dae7f271-db8f-417c-a38a-6c2336aabda8`); `demogeek/design/LINUX-CAPTURE.md`.

## LPTU6 · update · 2026-11-29 17:11
Resolves: LPT6 = held
Observed: On macOS and `omarchy` (`bf3079fd`), all 5 unit/negative-control tests in `tests/test_linux_guards.py` passed (active-workspace exclusion, z-order precedence, blocking `overlay` layer surface -> `point_covered`, empty desktop -> `LookupError`, `HyprlandInputGuard` focus-change & overlay-appearance detection, and `WlrVirtualPointerPoster` fail-closed `button_state_unreadable` on errored `up()`). Live read-only probe on `omarchy` resolved `point_drag.app_at((3413.5, 583.5))` on `DP-1` (`monitor=1`, `workspace=11`) to `'demogeek'` and `HyprlandInputGuard().foreign_input()` returned `None` with zero cursor/window disruption.
Inferred: Linux recipient hit-testing, window-bounds verification, mid-gesture focus/overlay guards, and fail-closed button-release state cover Footwork's macOS safety invariants cleanly on Hyprland and X11.
Next: Submit `[FW-L6]` for review.
Refs: commit `1617885f`; `jevdual/python/jevdual/linux_guards.py`; `jevdual/tests/test_linux_guards.py`.

## LPTU5 · update · 2026-11-29 17:11
Resolves: LPT5 = held
Observed: On `omarchy` (`bf3079fd`), both tests in `tests/test_linux_x11_pointer.py` passed (including `test_xtest_poster_live_under_isolated_xvfb` against a real isolated `Xvfb` display: `move`, `play_move` `arrived`, `play_drag` `dropped` with real `XQueryPointer` `Button1Mask` down/up verification, and aborted drag `aborted:cancelled` with `escape_sent=True` and `left_button_down() == False`). Unit mock test also passed on macOS.
Inferred: `XTestPoster` provides a verified, self-contained X11 real-pointer fallback with real OS button-state readback and foreign-input detection.
Next: Submit `[FW-L5]` for review.
Refs: commit `a5460c8e`; `jevdual/python/jevdual/linux_x11_pointer.py`; `jevdual/tests/test_linux_x11_pointer.py`.

## LPTU4 · update · 2026-11-29 17:11
Resolves: LPT4 = held
Observed: On macOS and `omarchy` (`bf3079fd`), all 3 contract tests in `tests/test_linux_portal_pointer.py` passed (primary `ConnectToEIS` + `libei` path, explicit D-Bus `NotifyPointer*` fallback on `PortalEisUnavailable`, 0600 atomic restore-token custody with zero token leakage across `repr`/`str`/`GestureTrace`, fail-closed uncertain button release, and GNOME/KDE Wayland selection in `create_linux_poster()`). Live probe on `omarchy` confirmed `portal_remote_desktop_available() == False` without raising.
Inferred: GNOME/KDE Wayland `RemoteDesktop` portal backend (EIS primary + D-Bus fallback) is contract-verified and cleanly isolated from Hyprland's wlroots primary path.
Next: Submit `[FW-L4]` for review; await acceptance of `[FW-L3]`, `[FW-L5]`, `[FW-L6]` to unlock `[FW-L7]` live Hyprland `ScreenCast` v6 acceptance take on `omarchy`.
Refs: commit `bf3079fd`; `jevdual/python/jevdual/linux_portal_pointer.py`; `jevdual/tests/test_linux_portal_pointer.py`.
