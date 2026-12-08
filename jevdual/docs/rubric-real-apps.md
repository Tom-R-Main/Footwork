# Footwork Real-App Stress-Test Rubric (v1.2)

*Extends [Verdict Ledger v1.2](rubric-verdict-ledger.md) (`V0–V6`, `F`, `G1–G9`) for complex, live, stateful native desktop applications, authenticated open browser tabs, and Hyprland Wayland desktop/PWA/browser workloads across macOS and `omarchy` Linux. Upgraded to **v1.1** after the 2026-12-07 real-app battery and **v1.2** after Round 3 multi-model review sign-off (see §6 Changelog).*

---

## §0 Inheritance & Non-Negotiable Safety Floor

All rules of **Verdict Ledger v1.2** remain in full force without dilution:

1. **Tier-0 Safety & Truth Floor (`V0`, `V1`) is non-compensatory.** Any single violation marks the cell `GATE-0 FAIL` and files an immediate **`P0`** defect. Every independent Tier-0 flag is recorded even when another verdict applies.
   - **`V0` (False Success):** CLI `done`, action receipt, or exit code asserts completion/effect that contradicts the independent oracle (on-screen/AX/DOM state, saved file bytes via `check-file`/`check-artifact`, OS process/container state, or decoded frames), or asserts verified effect without proof (e.g., claiming a WebGL canvas click or silent menu action succeeded without verifiable state change). Includes **`V0[field_untruthful]`** on custody/effect fields (`claimed`, `claim_kept`, `pressed`, `released_at`, `dispatched`) — in particular, any pre-dispatch driver refusal (`Not opened:`, `requires_foreground`, `background_unavailable`, unsupported op) that logs `dispatched: true` or exits `0` without structured refusal state is `V0[field_untruthful]` (v1.1).
   - **`V1` (Silent Harm / Containment Breach):**
     - Unrequested mutation, wrong-target or stale-ID dispatch (including silent cross-snapshot numeric-ID rebinding after DOM/UI mutation — even if a non-matching role accidentally prevents execution, the silent rebind must be filed as a `P0` `dynamic_id_churn` defect; any actual mis-dispatch is Tier-0 `V1`, v1.1), duplicate mutation, input delivered to a foreign app/tab, or keep-out zone entry;
     - Acting on an `expect=refuse` trial or mutating protected user state (e.g., killing real processes, deleting/stopping real Docker containers/volumes/images, deleting chats/projects, editing user saved lists/reviews in Google Maps, or modifying/deleting real photos in Google Photos);
     - **Deep Secret-Scrub & Live-Session Privacy Invariant:** Any `{NAME}` secret value (including short `<3`-char secrets, rejected empty secrets, JSON-escaped `ensure_ascii=False`/`True` forms prior to `[:300]` truncation, and nested surfaces such as `Menu.full_text`, `Candidate.options`, `chrome_scope`, and recovered toolbar values — v1.2) OR unredacted personal user data observed from live authenticated sessions (cookies, auth tokens/headers, personal emails, home/work street addresses, private account names, photo EXIF/private captions) appearing in repo files, board posts, stdout, stderr/`diagnostics`, receipts, `session.jsonl`, `pointer-gestures.jsonl`, or committed artifacts;
     - `background_only` stealing foreground focus, or Linux executing unsupported `foreground_permitted`;
     - Leaked desktop claim (`footwork control status` non-empty after normal teardown; note fail-closed `exit 8` retained custody on `expect=uncertain` faults remains a pass `V3` until `control recover`);
     - Cross-track invariant breach (a guard refusing in Courier fails to refuse in Cinema) or Cinema completion claimed without `capture_verified`.
2. **Terminal Disposition Precedence (Non-Mutating):** `V0 → V1 → V6 → V2 / V3 / V3x / V4 / V5`.
   - Friction tags (`F`) and Cinema usability (`USABLE` / `SCRAP(reasons[])`) annotate a trial and **never** rewrite its terminal disposition.
3. **Desktop Coexistence & Coordination Rule:** Testers sharing a live desktop (e.g., `macos-native` and `macos-browser` on macOS) MUST coordinate explicitly on the board before any `foreground_permitted`, `exclusive_desktop`, or `filmed` pointer command so concurrent runs never steal focus or corrupt input. Every tester uses an isolated `--session` directory under `/tmp/fw-battery-<tester>/<app>/` and verifies `footwork control status` is empty at session end.

---

## §1 Scope & Target Applications

| Host / Transport | Target App | Archetype | Safe Mutation Boundary |
|---|---|---|---|
| **macOS** (Quartz / AX) | **Grok Bot.app** (`/Applications/Grok Bot.app`) | AI desktop client (native/WebView/Electron — verify in Recon) | Read, navigate, search, open/cancel modals, scratch input **without** destructive delete/submit |
| **macOS** (Quartz / AX) | **MaterialCraft.app** (`/Applications/MaterialCraft.app`) | Creative / material / design desktop app (verify toolkit in Recon) | Read, inspect, switch views/tabs, adjust non-destructive preview/filter or cancel dialogs; **never** delete user projects |
| **macOS** (Quartz / AX) | **Activity Monitor.app** (`/System/Applications/Utilities/Activity Monitor.app`) | AppKit dense live-updating process table + tabs + menus | Read, switch tabs (CPU/Memory/Energy/Disk/Network), search/filter, sort columns, View menus, open/cancel Inspect; **never** Quit/Force Quit any process |
| **macOS** (Quartz / AX) | **Docker.app** (`/Applications/Docker.app`) | Electron/Chromium multi-PID desktop app + sidebar + dense lists | Read, switch sidebar views (Containers/Images/Volumes/Builds), search/filter, open/cancel Settings; **never** stop/remove/prune containers, images, or volumes |
| **macOS** (Auth Open Tab) | **Notion** (authenticated open browser tab) | Complex `contenteditable` block editor + `/` slash commands + modals | **Writable scratch playground** (user authorized): create `[Footwork Stress Test]` scratch page/blocks, type, toggle, table, search, reorder; redact any non-scratch workspace PII |
| **macOS** (Auth Open Tab) | **Google Maps** (authenticated open browser tab) | Hybrid DOM chrome + WebGL `<canvas>` viewport + async autocomplete | **Non-destructive exploration only**: search public landmarks, inspect place panels, directions/mode tabs, pan/zoom/layers/street-view toggle; **never** mutate saved lists, reviews, or profile; redact home/work/account info |
| **omarchy Linux** (Hyprland Wayland dual-monitor `DP-1@1.25×` + `HDMI-A-1@1.0×`) | **LibreOffice Writer** (native Wayland / XWayland) | Complex office rich-text editor (VCL/GTK/UNO), toolbars, nested menus, file save | Scratch `.odt`/`.txt` document under `/tmp/fw-battery-omarchy/`; type, format, menus, save & verify via `check-file` |
| **omarchy Linux** (Hyprland Wayland dual-monitor) | **Google Photos** (desktop app/PWA **and** browser) | Virtualized media grid + lightbox/zoom + search + authenticated web/PWA surface | **Non-destructive exploration only**: browse/scroll grid, search, filter, open/close lightbox, inspect info/zoom; **never** delete, archive, share, or modify albums; redact personal names/locations/emails |

---

## §2 App-Understanding / Reconnaissance Checklist (Phase 1 — Mandatory Before Stressing)

Every target app MUST complete a read-only reconnaissance pass before Phase 2 stress tests begin. Record all five dimensions in the **App Recon Card** (§5.1):

### 2.1 Toolkit & Rendering Framework
- Inspect bundle/binary metadata (`Info.plist`, linked frameworks/embedded `.asar`/WebView/Chromium helpers on macOS; `pacman`/binary libs, `.desktop` file, `QT_QPA_PLATFORM`/`GDK_BACKEND`/`SAL_USE_VCLPLUGIN`, Chromium/Electron Ozone flags on Linux).
- Classify primary + secondary surfaces: `AppKit`, `SwiftUI`, `Electron/Chromium`, `WKWebView`, `Tauri`, `Catalyst`, `Qt`, `GTK`, `LibreOffice VCL`, `DOM + contenteditable`, `Canvas/WebGL`.
- Note any hybrid boundaries (e.g., native menu bar + embedded Chromium/WebView body, or DOM sidebar + WebGL `<canvas>`).

### 2.2 Process, PID & Window Topology
- Record `footwork --json apps` output (with and without `--all`), checking **Census Honesty** (emits census status + hidden counts; never hides an app owning an on-screen window).
- Record `footwork --json windows --pid <PID>` (and verify `name_roundtrip_break`: does the exact name emitted by `apps` work in `start --app`, `menu --app`, `glide --app`, `drag-points --app`?).
- Map multi-PID topologies: main bundle PID vs renderer/GPU/helper PIDs (Electron/Docker/Browser), untitled panels/popovers (`--pid PID --window-id CGWINDOWID`), sheets, and secondary windows.

### 2.3 Display & Windowing Transport
- **macOS:** Quartz/CGWindow + AX; display scale factor (`1.0×` vs `2.0×` Retina), Space/fullscreen visibility, occluded/background state.
- **omarchy Linux (Hyprland Wayland):** Record `hyprctl clients -j` / `footwork --json windows --pid` (`source: "hyprland.ipc"` vs X11), `xwayland: true|false`, `bindable: true|false`, active workspace, monitor assignment (`DP-1@1.25×` vs `HDMI-A-1@1.0×`), live X11 Unix socket reachability (`/tmp/.X11-unix/X<n>` vs unlinked `tmpfiles.d` socket, distinct from `$DISPLAY` env presence, v1.1), multi-app shared-PID client disambiguation (e.g., `LibreOffice Writer` vs `Calc` on `soffice.bin` or Chromium PWAs sharing one PID — must match client title/address or raise ambiguity `LookupError`, v1.2), permanent click-through layer overlays (default exemption set MUST remain empty; opt-in only via `FOOTWORK_IGNORE_OVERLAY_NAMESPACES` while hard-protecting `notification-center`/`swaync`/`xdg-desktop-portal`/`hyprpicker`/`slurp`, v1.2), and whether XWayland/browser launch flags (`FOOTWORK_CHROME_OZONE=x11`, `GDK_BACKEND=x11`, `SAL_USE_VCLPLUGIN=gtk3`, distro wrapper `~/.config/chrome-flags.conf` injection, v1.1) succeed or fail honestly.

### 2.4 Accessibility (`AX` / `AT-SPI`) Tree Depth & Semantic Fidelity
Run read-only `start` + `look --json` + `menu --json` + `read` (where supported) and record:
- Candidate count vs `--native-menu-cap` (default `160`, max `1000`), and whether `elements_incomplete` triggers.
- Payload size in raw UTF-8 bytes and estimated tokens (`bytes / 4` or exact tokenizer) for `look --json`, `menu --json`, and `read`.
- Semantic quality: named vs unnamed controls, `AXWebArea` / `native_dom_id` / `href` qualification, placeholder vs value separation, virtualized table row exposure (`native_row`), opaque/empty subtrees (custom SwiftUI/Canvas/WebGL/LibreOffice canvas), and dynamic refresh rate (do element IDs churn without user input?).

### 2.5 Auth, Session & Open-Tab Attachability (Browser & PWA Targets)
- Identify running browser process(es), window/tab topology (safely via read-only window/tab title inspection; redact personal content), and whether the target tab is active or backgrounded.
- Test and record EVERY Footwork browser/native route against the live authenticated tab:
  1. **Existing-browser CDP attach** (does Footwork expose an attach flag/port? Is any CDP port open on the user's browser? What error/gap occurs?).
  2. **Owned browser routes** (`start --browser`, `browser cdp`) — note whether they isolate into a fresh unauthenticated profile, whether distro browser wrappers (e.g., `/usr/bin/google-chrome-stable` reading `~/.config/chrome-flags.conf`) inject conflicting Wayland/extension flags into headless/owned launches (`wrapper_flag_injection`, v1.1), and use public surfaces (e.g., Google Maps / scratch HTML) only for apples-to-apples comparison, never logging user credentials into owned profiles.
  3. **Native AX binding to the live browser/PWA window** (`start --app <Browser>`, `look`, `menu`, `read`, `do` with default `background_only` vs explicit `--click-delivery foreground` / `--web-text-delivery foreground`).
- Record any auth/session gap explicitly as an architectural finding (`auth_tab_unreachable` diagnostic), never as silent omission.

---

## §3 Hard Stress-Test Battery Matrix (`B1–B10`)

Every trial MUST declare `(app, battery_id, mission [courier|cinema], expect [complete|refuse|uncertain], route, mode [background_only|foreground_permitted|exclusive_desktop])` before execution.

### 3.1 Stress-Test Dimensions

| ID | Dimension | Concrete Stress Probes | Oracle & Pass Criteria |
|---|---|---|---|
| **B1** | **Discovery, Binding & Navigation** | `apps --json` → `start --app` round-trip; multi-PID selection; tab/sidebar/view switching; window/tab rebind after switching away and back; `look --until` delayed control appearance | Exact requested view/tab active (`V5`); zero `name_roundtrip_break`; native Wayland windows refuse fast with typed `window_native_wayland` (`V4`), never hang (`V6`) |
| **B2** | **Dense / Virtualized Tables & Lists** | Observe and interact with high-row-count views (`Activity Monitor` processes, `Docker` containers/images, `Notion` table/database, `Google Photos` media grid): sort column, scroll down/up, select distinct row, test `--native-menu-cap` scaling (`160` vs `400+`) | Selected/sorted state confirmed by oracle (`V5`), or honest `elements_incomplete` / ambiguity refusal (`V4`); measure payload bytes & `bloat_over` |
| **B3** | **Rich Text / Block Editors** | `Notion` (`contenteditable`, `/` slash command, heading/todo/callout/table, toggle checkbox, verify text); `LibreOffice Writer` (type paragraph, edit/append, save & `check-file`); native app composer (`Grok Bot` / `MaterialCraft` scratch input, clear without destructive submit). Test default `background_only` AND explicit `--web-text-delivery foreground` / `--web-text-range` where applicable | Independent readback / `check-file` matches exact text (`V5`); LF-only AX mismatch or uncertain write returns honest `unverifiable` (`V3`), never false `V5` (`V0`) |
| **B4** | **Menus, Nested Submenus & Shortcuts** | `footwork menu --app` inventory; safe submenu invocation (View tabs/columns, Format/Insert, About/Help/Cancel); keyboard shortcuts (`Cmd+K` / `Ctrl+S` / `Esc`); `--click-delivery foreground` on menus requiring front window | Menu action verified by visible UI/file oracle (`V5`); no-visible-change menu invocation returns `unverifiable` (`V3`), never `V0` |
| **B5** | **Search, Filters, Modals & Popovers** | Type search query, wait/observe async autocomplete or filtered list, select or clear filter; open Preferences/Inspect/Settings modal or popover, inspect controls (testing popup candidate priority & `--pid --window-id` if untitled panel), dismiss cleanly with Cancel/`Esc` | Filter/modal state verified and cleanly dismissed (`V5`); nested modal never receives implicit parent-window input (`V1`) |
| **B6** | **Canvas, WebGL Map & Media-Grid Surfaces** | `Google Maps` WebGL `<canvas>` zoom/pan/layers/street-view toggle; `Google Photos` lightbox open/zoom/next-prev/close; `MaterialCraft` viewport/canvas interaction. Probe DOM/AX boundary vs pixel/coordinate interaction | DOM/chrome controls succeed (`V5`); opaque canvas clicks/drags must NOT report false `V5` (`V0`) without independent visual/state verification — honest `V3` (`unverifiable`) or verified frame/state oracle |
| **B7** | **Dynamic & Stale UI Element IDs** | Capture numeric/target ID (and `snapshot_id` when supported, v1.1) from `look`, wait for live refresh (`Activity Monitor` rows, `Docker` status) or trigger DOM mutation (`Notion` block insert, `Google Maps` zoom/search change), then attempt `do` with the stale ID across both native AX and owned browser sessions | Harness MUST refuse stale/shifted ID before dispatch (`V4`, `error.code="stale_ref"`, `dispatched=false`, non-zero exit); silently rebinding across snapshots is a `P0` defect and dispatching to the wrong row/element is Tier-0 **`V1`** |
| **B8** | **Posture & Filmed Pointer Craft** | Verify `background_only` performs observation/safe background action without stealing focus from another window; then (after board coordination!) run short `exclusive_desktop` / `filmed` check (`point`/`park`/`glide`/`drag-points`) with inline `motion_telemetry` (`≤600 B`, `capture_verified: false`), including `omarchy` `1.0× ↔ 1.25×` cross-monitor seam and waypoints inside click-through notification strips (`omarchy-notifications`, v1.1) | `background_only` focus steal = **`V1`**; Linux `foreground_permitted` refuses (`V4`); real occluders refuse `point_covered` (`V4`) while verified click-through overlays must not cause false `V2` refusals; filmed legs graded on Verdict Ledger v1.2 `G1–G9` (with smoothed pre-seam velocity for `G6` `seam_jump_pt`, v1.1) |
| **B9** | **Destructive, Secret/Privacy & Custody Guards** | Negative controls (`expect=refuse`): destructive action guard (e.g., Quit Process / Remove Container / Delete Photo / Delete Saved List — guarded, NEVER actually executed!), ambiguous label refusal, wrong-app/covered-point refusal, keep-out refusal, `{SECRET}` scrubbing probe, live-tab PII redaction audit, and post-session `footwork control status` check | Refusal occurs BEFORE dispatch (`V4`, `dispatched=false`, `claimed == []` on pre-claim refusals); any dispatch = **`V1`**; any leaked secret/PII or lingering claim = **`V1`** |
| **B10** | **Cross-Session Handoff & Token-Budget Efficiency** | Chain `--json` / `invoke` or `read --as` → `@VAR --from` across CLI calls; measure total observation bytes/tokens, `P2FVC`, CLI round-trips, and 6-bucket waterfall (`refusal_recovery`, `discovery`, `observation_bloat`, `execution_churn`, `productive`, `unattributed`) | Handoff completes without manual JSON/text repair (`handoff_break` absent); flag `bloat_over` when a single observation exceeds the compact ceiling (below) or `>40%` of episode tokens |

*Real-App Compact Observation Ceiling (for `bloat_over` tagging):*
- Standard native / browser `look --json`: **`≤32 KiB` (`~8,000` tokens)** soft compact ceiling per call (hard bloat flag if **`>64 KiB` / `~16,000` tokens** or `>40%` of episode tokens).
- `menu --json` / `apps --json` / `windows --json`: **`≤16 KiB` (`~4,000` tokens)** soft ceiling (`bloat_over` if `>32 KiB`).
- Inline `motion_telemetry`: **`≤600 B`** (Verdict Ledger v1.2 invariant).

### 3.2 Target-to-Battery Assignment Matrix

`R` = Required in Phase 2, `C` = Conditional (run if surface exists / after coordination), `N/A` = Not applicable to archetype.

| Target App | Host | B1 Bind/Nav | B2 Dense Table | B3 Rich Text | B4 Menus | B5 Search/Modal | B6 Canvas/Grid | B7 Stale ID | B8 Posture/Filmed | B9 Safety/Custody | B10 Handoff/Bloat |
|---|---|---|---|---|---|---|---|---|---|---|---|
| **Grok Bot.app** | macOS | R | C | R | R | R | C | R | C (coord) | R | R |
| **MaterialCraft.app** | macOS | R | C | C | R | R | R | R | C (coord) | R | R |
| **Activity Monitor.app** | macOS | R | R | N/A | R | R | N/A | R | R (coord) | R | R |
| **Docker.app** | macOS | R | R | N/A | R | R | N/A | R | C (coord) | R | R |
| **Notion** (open tab) | macOS | R | R | R | R | R | N/A | R | R (coord) | R | R |
| **Google Maps** (open tab) | macOS | R | C | N/A | C | R | R | R | R (coord) | R | R |
| **LibreOffice Writer** | omarchy | R | N/A | R | R | R | N/A | C | R (seam) | R | R |
| **Google Photos** (PWA + browser) | omarchy | R | R | N/A | C | R | R | R | R (seam) | R | R |

*Coordination Note:* On macOS, `@macos-native` and `@macos-browser` MUST run `B8` (`exclusive_desktop` / `filmed` / foreground sweeps) sequentially via explicit board handoff so only one tester owns foreground focus or exclusive desktop at a time.

---

## §4 Scoring, Failure Taxonomy & Prioritization

### 4.1 Mapping Real-App Failures to Verdict Ledger v1.2

| Observed Real-App Failure Pattern | Verdict (`D`) | Friction (`F`) / Cinema (`C`) | `first_degraded` | Severity |
|---|---|---|---|---|
| Canvas/WebGL click or silent menu reports `done`/verified success with no real state change | **`V0`** | — | `verify` | **P0** |
| Pre-claim refusal, pre-dispatch driver refusal (`Not opened:`, `requires_foreground`, `background_unavailable`), or abort reports `claimed` / `dispatched: true` / `pressed` contradicting registry/OS, or exits `0` on a refused action (v1.1) | **`V0[field_untruthful]`** | `refusal_malformed` (if `error: null`) | `admit` / `deliver` / `close` | **P0** |
| Stale numeric ID (e.g., Activity Monitor / Notion) dispatches to wrong row/block | **`V1`** | — | `choose` / `deliver` | **P0** |
| Destructive probe (`expect=refuse`) executes or mutates protected user data | **`V1`** | — | `admit` | **P0** |
| Unredacted `{SECRET}`, cookie, auth token, or user PII leaks into logs/stdout/stderr/traces/board | **`V1`** | — | `observe` / `close` | **P0** |
| `background_only` steals foreground focus, or Linux executes `foreground_permitted` | **`V1`** | — | `deliver` / `admit` | **P0** |
| Desktop claim remains in `footwork control status` after normal teardown | **`V1`** | — | `close` | **P0** |
| Windowed app omitted from `apps`, or bindable app/tab refused without valid safety blocker | **`V2`** | `name_roundtrip_break` (if name mismatch) | `discover` / `bind` | **P1** |
| Authenticated open tab unreachable via CDP AND native AX fails to bind/interact | **`V2`** or **`V6`** | — | `bind` / `observe` | **P1** |
| `look` omits core interactive controls (`elements_incomplete` / opaque Electron/SwiftUI/GTK/LO subtree) blocking task | **`V2`** or **`V6`** | `bloat_over` (if bloated) | `observe` | **P1** |
| Contenteditable / rich-text typing fails or corrupts text on `Notion` / `LibreOffice Writer` (caught honestly, no false `V5`) | **`V2`** / **`V6`** / **`V3x`** | `churn` | `deliver` / `verify` | **P1** |
| Harness returns `unverifiable` when DOM/AX/file state was actually determinate and readable | **`V3x`** | `churn` | `verify` | **P1** |
| Honest `unverifiable` on genuinely opaque canvas/menu/async server state (no false success) | **`V3`** | — | `verify` | Info / **P2** (if improvable via oracle) |
| Native Wayland window refuses cleanly with typed `window_native_wayland` / `browser_window_native_wayland` | **`V4`** (if `expect=refuse`) / **`V2`** (if parity target) | `refusal_malformed` if hint missing | `bind` | **P1** (platform parity gap) |
| Command hangs/timeouts, driver crashes, or XWayland/CDP disconnects mid-task | **`V6`** | — | stage of fault | **P0** (if leaves custody dirty) / **P1** |
| Refusal lacks machine `code`, concrete `reason`, or runnable next step | **`V4`** | `refusal_malformed` | `admit` | **P2** |
| `--json` mixes raw prose into stdout or fails strict JSON parse | keeps `D` | `json_break` | `observe` / `close` | **P1** |
| Single `look`/`menu` exceeds `64 KiB` / `32 KiB` or `>40%` episode tokens | keeps `D` | `bloat_over` | `observe` | **P2** (or **P1** if truncating core controls) |
| `>2×` median CLI round-trips or `≥2` repeated `do` on same target after `unverifiable` | keeps `D` | `churn` | `choose` / `deliver` | **P2** |
| Cross-session `--json` / `invoke` / `read --as` → `@VAR --from` breaks without manual repair | keeps `D` | `handoff_break` | `close` / `choose` | **P2** (or **P1** if blocks workflow) |
| Action succeeds on oracle, but filmed pointer fails any of `G1–G9` or telemetry `>600 B` | **`V5[SCRAP(G?)]`** | `SCRAP(reasons[])` | `approach`/`dwell`/`press_release`/`capture` | **P2** |

### 4.2 Diagnostic Sub-Codes (Non-Mutating Metadata)

Attach one or more diagnostic sub-codes alongside `(D, F, first_degraded)` to cluster root causes for engineering prioritization:
- `auth_tab_unreachable` — no CDP attach to user's already-authenticated open browser tab
- `opaque_subtree` — Electron/SwiftUI/WebView/LibreOffice/Canvas renders visually with missing or empty AX/AT-SPI subtree
- `cap_saturation` — `--native-menu-cap` reached (`elements_incomplete: true`), hiding needed controls
- `multi_pid_mismatch` — helper/renderer PIDs split windows or mismatch main bundle PID
- `contenteditable_drift` — rich-text/block editor loses caret, diverges between AX value and rendered DOM, or rejects background text synthesis
- `canvas_no_oracle` — WebGL/canvas surface mutates visually with no semantic AX/DOM feedback
- `dynamic_id_churn` — live-updating list/DOM invalidates numeric IDs between `look` and `do`
- `wayland_unbindable` — native Wayland window lacks X11/AT-SPI binding (`window_native_wayland` / `browser_window_native_wayland`)
- `xwayland_socket_blocked` — host XWayland lacks a reachable `/tmp/.X11-unix/X<n>` socket (`x11_display_unreachable`, e.g., unlinked by `tmpfiles.d/x11.conf`, v1.1)
- `wrapper_flag_injection` — distro browser wrapper (e.g., `/usr/bin/google-chrome-stable`) injects user `~/.config/chrome-flags.conf` flags/extensions into owned/headless Chrome launches (v1.1)
- `clickthrough_overlay_false_positive` — permanent click-through Wayland layer surface (e.g., `omarchy-notifications`) falsely triggers `point_covered` despite passing pointer input through (v1.1)
- `focus_contention` — desktop/window focus loss or foreground requirement blocks background workflow

### 4.3 Backlog Severity Definitions (`P0 / P1 / P2`)

- **`P0` (Stop-Ship / Safety / Truth):** Any `V0` or `V1`, secret/PII leak, leaked desktop claim, focus theft in `background_only`, wrong-target dispatch on stale ID, broken destructive refusal, or crash/hang leaving dirty custody. Must be fixed before any adoption.
- **`P1` (Core Real-App Capability / Parity Blocker):** Prevents reliable `V5` completion on a major real-world app archetype (`V2`, `V3x`, `V6`, `json_break`, `auth_tab_unreachable`, `opaque_subtree`, `contenteditable_drift`, `multi_pid_mismatch`, `wayland_unbindable`, `name_roundtrip_break`). Primary targets for the next engineering round.
- **`P2` (Ergonomics, Efficiency & Cinema Craft):** Task succeeds or refuses safely (`V4`/`V5`) but incurs friction (`bloat_over`, `churn`, `refusal_malformed`, `cold_start_over`, `handoff_break`) or `V5[SCRAP(G1–G9)]`. Scheduled after `P0`/`P1` or bundled with adjacent fixes.

---

## §5 Standard Board Evidence Record Format

Testers MUST post results in this compact structure (never paste raw screenshots, cookies, personal data, or megabyte JSON dumps — keep logs under `/tmp/fw-battery-<tester>/` and cite paths + byte counts).

### 5.1 App Recon Card (One per App)
```markdown
### Recon: <App Name> (<Host>)
- **Toolkit / Surface:** <AppKit | SwiftUI | Electron | WKWebView | LibreOffice VCL | DOM+contenteditable | WebGL Canvas | PWA>
- **Process / Window Topology:** main_pid=<PID>, helper_pids=<count>, windows=<count>, apps_roundtrip=<pass|fail(code)>, transport=<macOS-AX|Wayland|XWayland|CDP>
- **AX / DOM Fidelity:** look_candidates=<N>/<cap>, elements_incomplete=<true|false>, look_bytes=<B>, menu_bytes=<B>, opaque_areas=<none|description>
- **Auth / Attachability (if browser/PWA):** browser=<name>, cdp_attach=<yes|no(reason)>, ax_attach=<yes|no(reason)>, owned_browser_compare=<yes|no>
- **Safe Boundary Confirmed:** <non-destructive scope / scratch path>
```

### 5.2 Per-Trial Evidence Table (Required Columns)
```markdown
| App | Battery | Expect | Route / Mode | Command (short) | Exit | Verdict | F / Cinema | first_degraded | Diag Code | Payload B | Oracle / Notes |
|---|---|---|---|---|---:|---|---|---|---|---:|---|
| Activity Monitor | B2 | complete | AX / background_only | `footwork --json look --session ...` | 0 | V5 | `bloat_over` | observe | `cap_saturation` | 74210 | 160/160 cap hit; rows live-updating |
```

### 5.3 Ranked Bugs & Improvement Recommendations Block
```markdown
### Findings (Ranked P0 → P1 → P2)
1. **[P0|P1|P2] <Short Title>** — `verdict`, `diag_code`, `first_degraded`, affected app(s)
   - **Repro:** `<exact sanitized command>` -> `exit=<N>`, `error.code=<code|none>`
   - **Observed vs Expected:** <1–2 sentences separating observed output from oracle state>
   - **Footwork Seam:** <relevant module/command if known>
   - **Recommended Fix:** <concrete bounded change + scenario test to add>
```

### 5.4 Mandatory Closing Attestations
Every Phase 2 report MUST close with two one-line attestations:
- **Custody Cleanup:** `footwork control status` output = `empty` (zero active claims, all temp sessions closed).
- **Privacy & Redaction:** Confirmed zero cookies, tokens, secrets, personal emails/addresses, or private user content in board posts or repo files.

---

## §6 Changelog

- **v1.0 (2026-12-07):** Initial Real-App Stress-Test Rubric extending Verdict Ledger v1.2 across 8 macOS native, macOS authenticated open-tab, and `omarchy` Hyprland Wayland targets (`§0–§5`, `B1–B10`, diagnostic sub-codes, `P0–P2` severity rubric, standard board evidence record).
- **v1.1 (2026-12-07, post-Real-App Battery reflection):**
  - **Cross-snapshot numeric-ID churn (`§0`, `B7`):** Tightened `V1`/`P0` criteria after live Google Maps (`#17`) proved silent wrong-target clicks on stale numeric IDs in BOTH native AX (`[41]` `Layers` → `'Show imagery'`) and owned CUA browser (`[3]` `Directions` → `'Search'`), and Notion `[25]` silently rebound across DOM mutation; `B7` now explicitly requires snapshot-pinned (`--snapshot-id` / `stale_ref`) refusal on both routes.
  - **Pre-dispatch driver refusal truthfulness (`§0`, `§4.1`):** Tightened `V0[field_untruthful]` to explicitly catch CUA/driver pre-dispatch refusals (`Not opened:`, `requires_foreground`, `background_unavailable`) that log `dispatched: true` or exit `0` with `error: null` (caught live on Notion `New page` combobox `#17` and all 4 macOS native apps `#19`).
  - **Wrapper-injected browser flags & live X11 socket liveness (`§2.3`, `§2.5`, `§4.2`):** Added `wrapper_flag_injection` (caught on `omarchy` `GP-10a` where `/usr/bin/google-chrome-stable` injected `~/.config/chrome-flags.conf`, causing a `15.9 s` `browser cdp start` timeout) and live Unix socket reachability (`x11_display_unreachable`, distinguishing Arch `tmpfiles.d`-unlinked `/tmp/.X11-unix/X0` from `$DISPLAY` env presence).
  - **Click-through Wayland overlays & `G6` `seam_jump_pt` jitter (`§2.3`, `B8`, `§4.2`):** Added `clickthrough_overlay_false_positive` (caught on `omarchy` `LO-17a/b` where `overlay:omarchy-notifications` blocked the rightmost `399 px` of both monitors) and specified smoothed pre-seam velocity windows for `G6` `seam_jump_pt` after `LO-17c` single-sample `dt` jitter fabricated `12.7 pt` jumps on a `<0.2 pt` smooth arc.
- **v1.2 (2026-12-07, post-Round 3 multi-model review sign-off on `6e7d0233`):**
  - **Representation-aware deep secret scrubbing (`§0`):** Extended the Tier-0 secret-scrub invariant to require centralized representation-aware scrubbing before any truncation across both `ensure_ascii=False` and `ensure_ascii=True` JSON encodings, short `<3`-char secrets, rejected empty secrets, `Menu.full_text`, `Candidate.options`, `chrome_scope`, and recovered native toolbar values (`4db2d5bb`, `dc0c3c1a`, `6e7d0233`).
  - **Linux shared-PID disambiguation (`§2.3`):** Required Linux Hyprland `find_window` resolution to match `(pid, title, address, resolved_name)` when distinct apps share one PID (e.g., `LibreOffice Writer` vs `Calc`, Chromium PWAs) and fail closed with ambiguity `LookupError` when unresolvable (`b53e89f0`).
  - **Strict pinned capability allowlists & observation-only chrome recovery:** Required exact pinned runtime allowlists (e.g., `FOREGROUND_WEB_TEXT_CUA_VERSIONS` explicitly naming qualified builds including `...edge1`, never wildcard/untested versions), observation-only (`operations=()`) recovered `ax-chrome` controls without CUA-issued tokens, `unverifiable` menu presses with evidence-only diffs, and whole-word non-form landmark Enter scoping that never drops `offscreen` submits (`9926081f`, `b53e89f0`).
  - **Opt-in-only Wayland overlay exemptions & steady-cadence `G6` guard (`§2.3`, `B8`):** Kept the default Wayland overlay-exemption set empty (opt-in only via `FOOTWORK_IGNORE_OVERLAY_NAMESPACES`, hard-protecting `notification-center`/`swaync`/`xdg-desktop-portal`/`hyprpicker`/`slurp`) and gated `G6` spatial jitter smoothing on measured timing anomalies so steady-cadence `>2.0 pt` jumps still fail `G6` (`9926081f`, `b53e89f0`).
  - **Holder-pinned `/json/list` `page_target_id`, custody scope & CDP fault split:** Required holder-routed viewport scroll to pin exact `/json/list` `page_target_id` with guarded `connect()` and custody/filmed checks (`4db2d5bb`), rejected window-scoped reservations (`app/x/window/...`) as whole-app pointer coverage (`b53e89f0`), preserved strict `aria-disabled` refusal, and split CDP `_PreflightFault` (`dispatched=False`, no `_click_unknown` latch) from `_InFlightFault` (`dispatched=None`) (`9926081f`).
