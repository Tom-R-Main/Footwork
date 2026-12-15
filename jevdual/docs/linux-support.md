# Footwork on Linux · X11 and Wayland preview

Bring an agent to an owned Chrome window or an explicit Mousepad document. Observe the target,
append approved text, and check the saved bytes through the same CLI and MCP interfaces used on macOS.
Start with the [quickstart](quickstart.md) for installation and a model-free first result.

Linux desktop support is a **preview**. A native shutdown defect was reproduced with a backtrace and repaired in the pinned Footwork CUA patch. The final Debian13 x86-64 artifact completed **30 fresh lifecycle attempts and ten full installed journeys**, including ten delayed-helper recoveries, with normal process exits and completed cleanup. Receipt, process exit and saved bytes remain separate checks. See the [reliability report](../results/linux-native-reliability-20261030/report.md) for exact wheels, all attempted runs and retained failures. Some older overwritten target-timeout causes remain unclassified; the finite batch qualifies its recorded configuration. The [earlier combined-build report](../results/linux-consolidation-vm-20261030/report.md) remains historical evidence.

| Route | Current scope |
| --- | --- |
| Browser | Footwork-owned Chrome/Chromium profile, strict process identity and window recovery |
| Native desktop | X11/AT-SPI for explicit Mousepad documents and [Writer](linux-x11-writer.md). [Native Hyprland Writer evidence](../results/portable-linux-vm-v1-20261215/report.md) covers a guarded edit on a scratch document. |
| Filmed real-pointer | Hyprland/wlroots Wayland (`zwlr_virtual_pointer_manager_v1`) live-qualified with DemoGeek `ScreenCast` v6; X11 `XTest` live-qualified under isolated `Xvfb`; GNOME/KDE [portal checks](portable-linux-portal.md) cover negotiation before consent. |
| Agent integration | Scoped MCP append, duplicate prevention and retained restart results |
| Optional tools | Synthetic OCR checks and simulator initialization; physical devices need qualification |
| Other Linux desktops | GNOME/KDE live Wayland filming and shared foreground desktop coexistence remain unqualified |

The portable product wheel uses Python for its optional Rust acceleration. Desktop control still needs the pinned native CUA wheel for the consumer's architecture and compatible Linux libraries. Consumer installation uses binary packages; it does not compile CUA or the optional Rust core. A source build belongs on the builder.

## Install and start

Build a bundle using the [quickstart](quickstart.md#install-a-bundle), or use a compatible bundle
provided by your builder. Choose your architecture and Linux distribution:

```sh
python3 /path/to/bundle/install.py --venv "$HOME/.local/share/footwork/venv"
export PATH="$HOME/.local/share/footwork/venv/bin:$PATH"
footwork tools
footwork doctor
footwork apps
```

The installer can use uv, an existing pip, or Python's bundled ensurepip. Python must already be installed. The bundle contains the product and CUA wheels; other binary dependencies are downloaded unless they are available offline. `--core-only` omits the simulator extra. An incompatible OS/architecture wheel is rejected before creating the environment.

Run native commands inside the desktop user's X11 and D-Bus session, with AT-SPI enabled. The runtime needs the X11/AT-SPI libraries and a desktop application exposing accessible controls. A display variable alone does not prove access. Linux `doctor` therefore reports runtime access as `not_checked`; a successful scoped observation establishes the actual connection.

For an already open Mousepad document:

```sh
footwork desktop start 'Append the approved note' --app Mousepad \
  --session "$HOME/footwork-session" --mode background_only
footwork desktop look --session "$HOME/footwork-session"
footwork desktop do append 'text area' 'The approved note' \
  --session "$HOME/footwork-session"
```

Use the label or ID returned by the current observation. The default posture keeps input in the background. Linux foreground input requires an explicitly dedicated `exclusive_desktop` session. Shared `foreground_permitted` input refuses because Linux idle, lock and focus-restoration guarantees have not been qualified. Explicit `cmd` means Super on Linux; save shortcuts use Control-S.

For Chrome installed outside the standard paths, set `FOOTWORK_CHROME_EXECUTABLE` to its actual binary. Footwork binds the owned profile, process incarnation and executable. It does not accept a process merely because its command line resembles Chrome. Rosetta-emulated Linux binaries report the emulator as their executable and fail this check; use native execution for that qualification.

If the qualified Linux browser remains running after its last window closes, the public startup route opens one through that executable and exact profile. Window discovery and attachment share a monotonic deadline and recheck the process incarnation. Failed or cancelled binding shuts down its driver and any newly launched helper; it does not terminate a reused browser. Recovery copies only an explicitly present `--no-sandbox` setting from that same qualified root, because Chromium also checks sandbox prerequisites in secondary helpers. Normal launches omit it, and arbitrary arguments are never copied. Qualification fixtures explicitly select this mode only in their isolated containers.

## Exact text and document scope

Linux text operations use a bounded AT-SPI adapter with process incarnation, X11 window geometry, accessibility-bus identity, unique owner/object path and ancestry checks. Complete values up to 65,536 codepoints are read independently of CUA's 4,096-character preview. Read-only text does not gain write operations from its role or token. Append checks the exact prior value and inserts once at its measured end; a lost acknowledgement is never retried automatically.

The MCP destination is an explicitly named, existing, owned Mousepad document. Its binding requires the qualified `/usr/bin/mousepad` process and the full absolute path in the window title. Basename-only titles, other applications and changed identities refuse. A leading modified marker is supported. A title match is document binding, not persistence proof. Historical operation completion and current agreement remain separate after restart.

Linux save dispatch retains its delivery receipt but does not infer a saved-file path for arbitrary apps. Use `check-file` or `check-artifact` with the explicitly selected path to establish persistence. The acceptance harness invokes save through the scoped native bridge and then runs the public artifact checker. It does not bypass the public command's model guard or claim that a model-backed save journey was tested.

## Filmed real-pointer delivery

Linux filmed pointer gestures (`drag.default_poster()`, `GestureTrace`, and Linux safety guards in `jevdual/python/jevdual/linux_pointer.py`, `linux_wayland_pointer.py`, `linux_x11_pointer.py`, `linux_portal_pointer.py`, and `linux_guards.py`) use real OS cursor input in compositor logical coordinates and stamp `pointer-gestures.jsonl` in `CLOCK_MONOTONIC` nanoseconds (`timebase = 1/1`), aligning directly with DemoGeek Linux `capture-helper` `frames.json` display host ticks without epoch translation:

- **Hyprland / wlroots Wayland (`WlrVirtualPointerPoster`, primary):** pure-Python Wayland `AF_UNIX` wire-protocol client driving `zwlr_virtual_pointer_manager_v1` for absolute/button motion and `zwp_virtual_keyboard_manager_v1` (`KEY_ESC`) for drag cancellation. A guarded motion-only `HyprctlFallbackPoster` (`hyprctl dispatch movecursor`) is selected only when the virtual-pointer global is absent and refuses clicks/drags.
- **GNOME / KDE Wayland (`PortalRemoteDesktopPoster`):** `org.freedesktop.portal.RemoteDesktop` probed strictly from parsed XML and `AvailableDeviceTypes` pointer capability (`& 2`) with separate `org.freedesktop.impl.portal.RemoteDesktop` backend EIS inspection (never overclaiming backend EIS from frontend XML alone), combined `ScreenCast.SelectSources` monitor stream selection, a single D-Bus signal/reply receive loop handling early `Request.Response` signals, validating the returned request object path, and bounding race-safe cancellation cleanup, `ConnectToEIS` + `libei` (`EI_EVENT_DEVICE_RESUMED` handshake) as primary transport (region-aware routing rejecting negative origins, gaps, and overlaps), explicit D-Bus `NotifyPointer*` multi-monitor fallback routed via `PortalOutputMap` (failing closed with `portal_no_streams` when no stream is mapped, or `portal_output_ambiguous` on same-size monitors without `position`, unique `mapping_id`, or an explicitly authorized 2-point cursor probe), `0600` atomic restore-token custody preserving valid tokens across non-revoking backend errors (`PortalBackendError`, e.g. `response=2`), timeouts, and cancellations while invalidating only on true denial/revocation (`PortalGrantRevoked`), fail-closed refusal of further input/retries on uncertain outcomes, and coordination + request/drag cancellation (`PortalRequestCancelled` / `CoordinationError`).
- **Linux filmed window geometry and scene checks (`linux_filmed.py`, `filmed.py`, `browser_driver.py`):** `session._filmed_setup` dispatches Linux sessions to fresh Hyprland IPC / isolated X11 window bounds and AT-SPI 2.52 (`SHOWING=25 | VISIBLE=30`) browser web-area verification without macOS APIs, persisting `linux_scene` metadata on `Filmed` (omitted on non-Linux). `filmed.browser_scene_change` routes Linux browser takes to `linux_filmed.linux_filmed_scene_change` (enforcing workspace/monitor/display-layout stability, focus/overlay guards, AT-SPI `DocURL` agreement when exposed, and owner-verified topmost window hit proof before and after delivery, rejecting same-app second windows and X11 override-redirect popups), while `BrowserBridge._scene` and `_locate` preserve `CoordinationError` cancellation.
  X11 requires a fresh, nonempty display layout. Unreadable or invalid bounds on any candidate top-level frame or visible web area block admission. Hidden web areas need no bounds. An unsupported or blank `DocURL` leaves page identity to the browser checks. Before delivery, a failed probe returns `linux_url_unavailable` and disagreement outside the fragment returns `linux_url_mismatch`. Neither diagnostic includes a URL.
  For isolated X11 browser scenes, each walk verifies the process behind each unique D-Bus name and rechecks it and the bus identity at the end. Every node is read live and aliases are resolved on every occurrence. The map expires with that walk. See the [paired scene probe](../results/film-viewport-owner-v1-20261215/report.md).
- **Native Wayland Hyprland LibreOffice Writer vertical (`linux_wayland_writer.py`, `linux_wayland_writer_cli.py`):** binds compositor identity (attested peer + full Hyprland address as a tagged non-XID `HyprlandWindowHandle`, `xwayland=False`), verified `soffice.bin` process incarnation, and strict AT-SPI 2.52 (`ACTIVE=1`, `FOCUSABLE=11`, `FOCUSED=12`) document/paragraph ancestry for exact multi-paragraph readback and explicitly authorized single-write scratch edits, accepting both ASCII hyphen (` - LibreOffice Writer`) and U+2014 em dash (` — LibreOffice Writer`) exact title suffixes with ambiguity, workspace, focus, overlay, modal, and astral-offset refusals. The [native guest results](../results/portable-linux-vm-v1-20261215/report.md) cover one focused GTK paragraph in an isolated Arch ARM guest at unit and fractional scale. The CLI claims the desktop and LibreOffice Writer for edits, including final readback. The app and compositor guards still apply. The [guest guide](../scripts/linux/arm_vm/README.md) explains why a positive focus reply is insufficient. Existing X11/CUA `native.find_window` (`NativeWaylandWindow`) routes remain unchanged.
- **Opt-in Linux development qualification (`linux_dev_qualify.py`):** `python -m jevdual.linux_dev_qualify --json` runs a safe read-only host/surface prerequisite probe honoring any explicit `env` mapping (reporting explicit `missing_host` verdicts on macOS or Linux hosts lacking required compositor/display/portal sockets or pointer capability, and distinguishing frontend XML advertisements from verified backend EIS support without faking passes or posting input); `--execute-live` opts into bounded scratch-host verification (`hyprland`, `x11`, `wayland-writer`, and `--allow-portal-session` for `portal`).
- **X11 (`XTestPoster`):** `libX11` / `libXtst` pointer motion, button press/release, `Escape`, real `XQueryPointer` (`Button1Mask`) button-state readback, and `XQueryKeymap` foreign-input checks.
- **Logical HiDPI & safety guards:** Multi-monitor logical geometry matches DemoGeek's compositor coordinate space (for example `DP-1` `2560x1440 @ 1.25x` -> `2048x1152` alongside `HDMI-A-1` `1920x1080 @ 1.0x`). `linux_window_bounds`, `app_at(point)` (active-workspace, z-order, and blocking overlay-layer checks), `HyprlandInputGuard` focus/overlay contention checks, and fail-closed `button_state_unreadable` on uncertain Wayland/portal release enforce Footwork's filmed-pointer safety invariants.

Qualification evidence is recorded in the [Linux real-pointer acceptance report](../results/linux-real-pointer-acceptance-20261129/report.md) (`acceptance.json`):

- **Hyprland 0.56.2 (`omarchy`, live `ScreenCast` v6 embedded-cursor take):** `WlrVirtualPointerPoster` achieved `0.0` logical px landing error across `DP-1` (`1.25x`) and `HDMI-A-1` (`1.0x`), visible localized cursor-sprite motion in decoded `1920x1080 @ 30 fps` MP4 frames (`0.3–1.2 px` displacement agreement vs planned canvas path; `0.0` median changed px during dwells), `100%` `CLOCK_MONOTONIC` ns overlap across `208` posted samples vs `take.frames.json` (`0` epoch offset, `4` verified MP4 chapters), `44.798 ms` `pw_registry` cookie-correlated `producer_stopped` latency (`< 1000 ms`, `0` lost frames), and passing live negative controls (`target_outside_window`, `target_in_keepout`, `point_covered`, `recipient_unreadable`, mid-flight cancel + `Escape`, and live focus-change contention).
- **X11 (`XTestPoster`):** verified live under isolated `Xvfb` (`tests/test_linux_x11_pointer.py::test_xtest_poster_live_under_isolated_xvfb`) with real `Button1Mask` down/up verification and clean cancellation.
- **GNOME / KDE Wayland (`PortalRemoteDesktopPoster`):** pre-grant discovery and cancellation verified on real headless GNOME/Mutter `46.2` (`results/portable-linux-portal-v1-20261215/report.md`, `docs/portable-linux-portal.md`), with offline contract, negative-control, and simulated KDE missing-PipeWire `response=2` scenario tests (`tests/test_linux_portal_pointer.py`, `tests/test_linux_portal_qualify.py`, `tests/test_session_scenarios.py`); interactive KDE Plasma consent-dialog cancellation and live post-grant desktop filming on GNOME Mutter and KDE KWin Wayland remain unqualified.

## Optional tools

Linux camera capture uses FFmpeg V4L2 and requires an explicit `/dev/videoN` character device. Inventory is metadata, not proof of a physical camera or permission. The VM had no video device: missing-device refusal and conformance tests passed, while physical acquisition remains unqualified.

Linux inbox OCR uses installed Tesseract with English language data. Explicit horizontal mirror correction uses FFmpeg and retains the original image bytes. Engine/configuration, TSV evidence and source hashes accompany the review candidate. Confidence scores are engine-specific; reconstructed spacing is not exact source text. The existing digest-bound review and acceptance steps remain required. Direct and mirrored synthetic-image cases were exercised through the installed CLI.

The installed simulator's initialization/status path and Node-based discovery were also checked. Real robots, cameras and caller-supplied browser capture adapters require their own runtime evidence.

## Reproduce the isolated qualification

`scripts/linux/Dockerfile` defaults to the cached ExecuFunction Ubuntu 24.04 amd64 workspace image. It installs the pinned Rust 1.97.1 and uv 0.12.5 builders, native libraries, Xvfb, D-Bus, Openbox, Mousepad and optional OCR/inspection tools. Building downloads dependencies. It does not allocate a cloud VM.

```sh
docker build --pull=false --platform linux/amd64 \
  -t footwork-linux-builder:20261030 \
  -f jevdual/scripts/linux/Dockerfile jevdual/scripts/linux
```

The amd64 wheel was built and installed in that ExecuFunction-derived image. Full desktop identity qualification used native arm64 execution in the same local Linux VM, extending the cached Ubuntu 26.04 desktop image with `BASE_IMAGE` and `BUILD_USER=ubuntu`. That arm64 wheel is not a claim of compatibility with older glibc distributions.

Run containers with `--init` to reap exited browser processes, explicit CPU/memory/PID/swap limits, no host desktop sockets, no credentials and no privileged mode. The desktop user must have a passwd entry so D-Bus can authenticate it. Start the owned supervisor with the installed interpreter:

```sh
FOOTWORK_DESKTOP_PYTHON=/path/to/installed/bin/python \
  scripts/linux/desktop-session.sh /fresh/session-state
# For user-owned extracted desktop packages, add:
# --rootless-prefix /path/to/sysroot
```

The supervisor reserves an unused display through Xvfb's native `-displayfd` protocol and owns its Xvfb, D-Bus, Openbox and Mousepad processes. An explicit `--display` retains occupied-display refusal. It creates private config/cache/data/state/runtime directories; ambient profiles are never cleared or reused. `session.json` records transitions and resource diagnostics. The `started` marker appears only after bounded X handshake, WM selection plus EWMH self-reference and an acknowledged disposable client mapping, accessibility-bus and exact fixture document/text checks. A recovery dialog refuses readiness. The chosen display is in `display`, not assumed to be `:99`.

Wait for `started`, then run `scripts/linux/qualify.py` with the installed Python, state directory, fresh output directory and actual installed Chrome ELF binary. Signal the supervisor with TERM/INT to stop it. A component exit, changed WM/accessibility identity or incomplete process census invalidates the marker before bounded cleanup; recorded escalation requests (`forced_pids`), live `survivors`, pre-reap/final `zombies` and direct-child wait outcomes remain distinct. A pending direct wait sets cleanup uncertainty. Probes retain unique attempt logs, content-free phase timings and parent-owned numeric exits/signals; readiness requires the complete probe lifecycle and normal exit.

Cleanup separates custody, signal identity and wait ownership. Groups/ancestry discover observed owned members; individual pidfds deliver signals after owner/start checks across acquisition. A leader fd is never treated as tree-wide cleanup. Unsupported, denied and exhausted fd paths have explicit outcomes and no numeric fallback; unsupported startup refuses before launching components. Direct child identities are read independently of the bounded census. Truncated or inaccessible inventories retain known identities and set cleanup uncertainty, even when the observed survivor list is empty. The runner owns its direct child waits without installing a global reaper. A container init remains required for adopted orphans; escaping before observation is outside that descendant snapshot guarantee.

During browser recovery an invocation-owned forwarding helper must finish and be reaped before unique-root discovery resumes. The exact executable/profile/port/UID predicate continues to refuse an unrelated second root; no matching PID is arbitrarily excluded.

The fixture Chrome command explicitly disables the sandbox only inside this isolated test environment. The ordinary product launcher keeps its default sandbox behavior. See the [Debian runtime tranche evidence](../results/linux-runtime-tranche-20261030/report.md) for the source/wheel identities, 512-PID/two-core/3-GiB/zero-swap run and retained failures.

The [consolidated VM acceptance](../results/linux-consolidation-vm-20261030/report.md) exposed the failures repaired or investigated by the current tranche. Native cleanup2 joins session-end background work before SDK shutdown returns, prunes finished cleanup history during normal operation and preserves pending joins across cancellation. The supervisor's supported qualification policy remains startup30/probe3/cleanup-grace2 seconds; WM service acknowledgement uses one second per attempt within that startup bound. The recorded ten-second diagnostic from the older run did not resolve its batch timeouts. Historical unexplained logs are retained and are not retroactively relabelled by the new finite result.

For optional tools, run `scripts/linux/qualify_optional.py` with the installed Python, a fresh `--output` directory and an installed TrueType `--font`. It creates synthetic direct/mirrored images, checks the exact fixture candidate before accepting it, and tests camera inventory and missing-device refusal. It never opens a video device.

For a lightweight prerequisite inventory, `python3 -I -S jevdual/python/jevdual/host_probe.py` needs only Python. It reads selected host/cgroup facts without opening a desktop or network connection. PID limits/current/events, memory/swap counters and selected PID1 facts are diagnostic snapshots; inaccessible, hidden or delegated limits and actual orphan-reaping behavior remain unknown. Finite observed limits are not capacity reservations.

GNOME/KDE live Wayland filming, shared-desktop foreground coexistence, physical devices, the actual Meta sandbox and provider-backed planning were not exercised. The reports identify tested artifacts; they do not establish compatibility with every Linux distribution or a published binary release.
