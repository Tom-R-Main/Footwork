# Improvement Round 2: Cross-Host Linux Wayland Parity & Smooth Demo Pointer Craft

## R2P1 · prediction · 2026-12-04 12:45
Question: Will delaying `report["claimed"]` assignment in `point_drag.py` until after `claim.__aenter__()` returns eliminate untruthful `claimed` fields on pre-claim refusals (`no_stop_signals`, `app_busy`, `desktop_busy`) without breaking post-claim receipts?
Hypothesis: Initializing `requested=sorted(resources)` and `claimed=[]` before acquisition and populating `claimed=sorted(resources)` only after `Coordinator.claim` succeeds ensures every pre-claim refusal matches `Coordinator().status()` (`claimed == []`), while post-claim outcomes remain truthful.
Alternatives: Other tests beyond `tests/test_drag_points.py:563,582` assert a pre-claim `claimed` list.
Test: Update `point_drag.py` and the two baked-in refusal assertions in `test_drag_points.py:563,582`, add a 3-refusal (`no_stop_signals`/`app_busy`/`desktop_busy`) registry-oracle matrix test, and run all drag-points tests.
Predicts: `no_stop_signals`, `app_busy`, and `desktop_busy` all return `claimed == []`, `requested` populated, and empty registry; exactly those two existing assertion lines change and all other drag tests pass unchanged.
Against: Any other existing test breaks, or `claimed` is non-empty when the coordination registry holds no active claim.
Refs: `jevdual/docs/rubric-verdict-ledger.md` (v1.1 `V0[field_untruthful]`); `jevdual/python/jevdual/point_drag.py`; `jevdual/tests/test_drag_points.py`.

## R2P2 · prediction · 2026-12-04 12:45
Question: Can fail-closed `.desktop` alias resolution (`linux_desktop_aliases`) plus full-alias-set coordination claims and case-insensitive `find_window` fix the Linux `apps` ↔ `drag-points`/`menu` name mismatch (`name_roundtrip_break`) without weakening cross-app isolation or custody?
Hypothesis: Resolving exact `.desktop` `[Desktop Entry]` `Name=` → `{desktop-id stem, StartupWMClass}` (failing closed to empty on ambiguous multi-stem names, never using substring/tail wildcards) and claiming every alias in `Coordinator` lets `drag-points --app Mousepad` match `org.xfce.mousepad` safely while still refusing `com.evil.mousepad` and `chromium` vs `Google Chrome`; adding case-insensitive fallback + multi-PID window probing + typed `NativeWaylandWindow` in `find_window` fixes `menu --app mousepad`.
Alternatives: `.desktop` aliasing either fails to match `org.xfce.mousepad` on `omarchy` or introduces false matches across distinct apps.
Test: Unit-test `linux_desktop_aliases`, `same_app`, alias claiming, and `find_window` on fixtures (including spoofed `com.evil.mousepad` and two-entry ambiguity), then run live on `omarchy` against disposable `mousepad`.
Predicts: `same_app("org.xfce.mousepad", "Mousepad")` and `("org.xfce.mousepad", "mousepad")` return `True` with the desktop fixture; `("chromium", "Google Chrome")`, `("com.evil.mousepad", "Mousepad")`, and duplicate-stem ambiguity return `False`; live on `omarchy`, `drag-points --app Mousepad` exits 0 claiming both `app/mousepad` and `app/org.xfce.mousepad`, and `menu --app mousepad` reaches `window_native_wayland` instead of `'mousepad' is not running`.
Against: Any match occurs without a valid unique `.desktop` entry, any existing `test_linux_guards.py` test regresses, or live `omarchy` `drag-points --app Mousepad` still refuses `point_covered`.
Refs: `jevdual/python/jevdual/linux_guards.py`; `jevdual/python/jevdual/point_drag.py`; `jevdual/python/jevdual/native.py`.

## R2P3 · prediction · 2026-12-04 12:45
Question: Does trying mirrored negative arcs `(0.18, 0.1, 0.05, -0.18, -0.1, -0.05, 0.0)` in `Filmed.admit()` turn keep-out-blocked single-sided approaches into smooth curved detours without altering any previously admitted positive-arc plan?
Hypothesis: Ordering positives before negatives and `0.0` last preserves 100% of existing `+arc` admissions while admitting `-arc` curves when a keep-out blocks only the positive side of the chord, without adding persisted `Filmed` fields.
Alternatives: Mirrored negative arcs change existing filmed test outcomes or enter keep-out zones.
Test: Add `mirrored_arcs()` in `drag.py`, wire into `Filmed.admit()`, add a keep-out fixture `(300, 400, 400, 103)` blocking `+arc` on `(100, 500) -> (900, 500)`, and run all filmed/pointer suites unchanged.
Predicts: All existing filmed/pointer tests pass unchanged with identical positive-arc choices, and the new one-sided keep-out fixture is admitted on `-0.18` with zero samples inside the keep-out.
Against: Any existing test breaks, any previously admitted plan changes arc, or any sample enters the keep-out rectangle.
Refs: `jevdual/python/jevdual/drag.py`; `jevdual/python/jevdual/filmed.py`.

## R2P4 · prediction · 2026-12-04 12:45
Question: Can a pure `motion_telemetry()` helper provide compact (`≤600 B`) inline Cinema smoothness metrics on `drag-points`, `glide`, `park --format json`, and `point --format json` that agree with offline `pointer-gestures.jsonl` recomputation?
Hypothesis: Computing `p99_gap_ms`, `max_gap_ms`, `lateness_p95_ms`, `lateness_max_ms`, `landing_err_pt`, `seam_crossed`, `seam_jump_pt`, `seam_vel_ratio_50ms`, `seam_vel_ratio_planned`, `gates_v1`, `capture_verified: false`, and `basis: "poster_call_entry"` from motion posts (wrapped in non-fatal error handling) keeps stdout overhead `≤600 B`, matches offline JSONL within `0.01 ms` / `0.001 pt`, and never alters command exit codes.
Alternatives: Inline telemetry diverges from JSONL recomputation, exceeds `600 B`, or changes exit codes on edge cases.
Test: Unit-test `motion_telemetry()` on synthetic single-display and multi-monitor seam posts, verify JSONL agreement on live macOS (`QuartzPoster`) and `omarchy` (`WlrVirtualPointerPoster`) sweeps, and test `--json park`/`--json point`.
Predicts: `motion_telemetry` is `≤600 B`, agrees with offline JSONL within `0.01 ms` / `0.001 pt`, never changes exit codes if computation errors, and live `omarchy` seam sweeps report `p99_gap_ms` ≤16.7 ms and `seam_vel_ratio_50ms` in `[0.85, 1.18]`.
Against: Any mismatch `>0.01 ms` or `>0.001 pt`, payload `>600 B`, or telemetry exception altering a command exit code.
Refs: `jevdual/python/jevdual/pointer_trace.py`; `jevdual/python/jevdual/point_drag.py`; `jevdual/python/jevdual/filmed.py`; `jevdual/python/jevdual/session.py`.

## R2P5 · prediction · 2026-12-04 12:45
Question: Do bounded choreography flags (`--timing`, `--arc`, `--press-hold`, `--settle`) on `drag-points` plus a non-button multi-waypoint `footwork glide` command let agents choreograph smooth multi-target demos safely without holding a mouse button?
Hypothesis: Exposing bounded choreography parameters (`choreography_out_of_range` exit 4, `path_off_display` check, `plan_warnings` when planned gap >33 ms) and a dedicated `footwork glide X Y [X Y ...]` command (up to 16 waypoints, refuses `button_down` at start, hit-tests every waypoint against `--app`, refuses `path_hot_corner`, never presses/releases buttons, emits per-leg + aggregate `motion_telemetry`) enables smooth multi-waypoint showcase demos on both macOS and `omarchy` with zero button events and `≤3` cold-start discovery probes.
Alternatives: `glide` posts button events, fails hit-test/corner guards, or produces >33 ms cadence gaps.
Test: Unit-test all bounds, negative controls (`button_down`, `point_covered`, `path_hot_corner`, `choreography_out_of_range`), and live-run a 3-leg (4-waypoint) `footwork glide` on both macOS and `omarchy` (including a `HDMI-A-1@1.0x` ↔ `DP-1@1.25x` seam glide!).
Predicts: Out-of-range flags exit 4 with 0 posts; live 3-leg `glide` exits 0 on both hosts with 0 down/up events, passing `G2`/`G3`/`G4` on every leg; and `--json` envelope mirrors `data.code` into `error` on nonzero structured refusals.
Against: Any post on refusal, any button event during `glide`, or any live leg missing `G2`/`G3`/`G4`.
Refs: `jevdual/python/jevdual/glide.py`; `jevdual/python/jevdual/point_drag.py`; `jevdual/python/jevdual/drag.py`; `jevdual/python/jevdual/agent_cli.py`.

## R2P6 · prediction · 2026-12-04 12:45
Question: Does adding a Hyprland IPC fallback to `cmd_windows` plus fast `browser_window_native_wayland` detection and opt-in `FOOTWORK_CHROME_OZONE=x11` in `browser_driver.py` fix `C4` window inventory and `C3` fast failure/XWayland binding on `omarchy`?
Hypothesis: Querying `hyprland_ipc_query("j/clients")` for `args.pid` only when CUA returns empty on Hyprland Wayland gives honest `source: "hyprland.ipc"` window rows (`xwayland`, `bounds`, `bindable`) without exposing other PIDs; checking for mapped `xwayland: false` clients in `bind_footwork_chrome` fails fast with `browser_window_native_wayland` (`≤3 s` vs `15.5 s`) while `FOOTWORK_CHROME_OZONE=x11` lets Footwork's Chrome bind on `omarchy` (`HDMI-A-1@1.0x`).
Alternatives: XWayland Chrome still fails inside CUA `prepare/bind` on `omarchy` (if `/tmp/.X11-unix/X0` socket or CUA X11 connect fails), in which case fast `browser_window_native_wayland` still holds while XWayland bind fails honestly.
Test: Unit-test `cmd_windows` Hyprland fallback (with monkeypatched IPC, verifying no foreign PID titles leak) and `bind_footwork_chrome` Wayland fast-fail + `_chrome_args(ozone_x11=...)`, then test live on `omarchy` against `mousepad` and `start --browser`.
Predicts: On `omarchy`, `windows --pid <mousepad>` exits 0 with `source: "hyprland.ipc"`, `xwayland: false`, `bindable: false`; default `start --browser` fails fast (`≤4 s`) with `browser_window_native_wayland` instead of spinning 15.5 s; and `FOOTWORK_CHROME_OZONE=x11` tests whether CUA XWayland Chrome binds cleanly.
Against: Foreign PID titles leak in `cmd_windows`, default `start --browser` still hangs >10 s without naming `browser_window_native_wayland`, or any existing `test_diag_chrome_web_area` / `test_public_window_inventory` test regresses.
Refs: `jevdual/python/jevdual/cli.py`; `jevdual/python/jevdual/browser_driver.py`; `jevdual/python/jevdual/linux_guards.py`.
