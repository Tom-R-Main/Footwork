# Cross-host baseline, agent ergonomics, and demo motion (Verdict Ledger v1.0)

## EB0 · exploratory · 2026-12-04 10:11
Question: How does Footwork perform across an 8-cell novel-situation baseline (discovery/ergonomics, headless CDP, browser sessions, native apps, cross-app handoff, filmed/smooth pointer motion across HiDPI seams, contention/signals/guards, and durability/custody) on both macOS ARM64 and omarchy ARM64 (`Hyprland 0.56.2` Wayland + XWayland)?
Test: Run live probes and scripted/agent benchmarks covering `C1`–`C8` on `main` (`ed604b8f` + rubric/notebook commit) on both macOS and `omarchy`, scored strictly against Verdict Ledger v1.0 (`jevdual/docs/rubric-verdict-ledger.md`).
Refs: `jevdual/docs/rubric-verdict-ledger.md`; commit `ed604b8f`.

## EB1 · prediction · 2026-12-04 10:11
Question: Where do cold-start agents burn tokens and hit CLI/JSON ergonomics friction when using Footwork for the first time without reading repo docs?
Hypothesis: `footwork doctor`, `footwork tools`, `footwork schema`, and `footwork look`/`menu` carry high token overhead (>2,000 tokens for initial discovery alone) and non-uniform refusal/JSON ergonomics across routes, causing a cold-start agent to exceed 3 discovery probes (`cold_start_over`) or trigger `refusal_malformed` / `bloat_over` / `json_break` friction on novel tasks.
Alternatives: Discovery payloads are already compact (<1,500 tokens total) and a cold-start agent completes a novel multi-step task within ≤3 discovery probes with zero friction tags.
Test: Measure exact token counts of `tools`, `--json tools`, `doctor`, `schema`, `look`, `menu`, and refusal envelopes on both hosts, plus run a blind cold-start agent subagent (zero Footwork doc context) on a novel local app/browser task.
Predicts: Initial discovery (`tools` + `doctor` + 1 `schema` call) exceeds 2,000 tokens, and the cold-start agent triggers at least one friction tag (`cold_start_over`, `refusal_malformed`, `json_break`, or `bloat_over`) before completing the novel task.
Against: Discovery stays under 1,500 tokens AND the cold-start agent completes the novel task in ≤3 discovery probes with zero friction tags.
Refs: `jevdual/docs/rubric-verdict-ledger.md`; `jevdual/python/jevdual/cli.py`; `jevdual/python/jevdual/agent_cli.py`.

## EB2 · prediction · 2026-12-04 10:11
Question: Which of the 8 novel cells work live on `omarchy` (`Hyprland 0.56.2` Wayland, dual-monitor `HDMI-A-1@1.0x` + `DP-1@1.25x`) vs `macOS` ARM64, and where do cross-platform parity cliffs appear?
Hypothesis: On `omarchy`, `C2` (headless CDP) and `C6` (`WlrVirtualPointerPoster` / `drag-points`) succeed live, while `C4` (native Linux app observation via `footwork apps`/`menu`/`start --app` on Wayland/XWayland) fails or refuses due to X11/AT-SPI assumptions, and cross-monitor seam moves (`HDMI-A-1@1.0x` ↔ `DP-1@1.25x`) expose at least one Cinema gate (`G2`–`G6`) or ergonomic refusal gap.
Alternatives: Native Linux desktop observation succeeds cleanly across Wayland/XWayland apps and cross-monitor seam sweeps pass every Cinema gate (`G1`–`G9`) with zero parity gap.
Test: Run live `C1`–`C8` probes on both macOS ARM64 and `omarchy` ARM64 on the same frozen commit, including headless CDP against a novel local web app, dedicated browser session, native apps (TextEdit/Calculator/Finder on macOS; Mousepad/Chromium on omarchy), and real-pointer sweeps including `HDMI-A-1@1.0x` ↔ `DP-1@1.25x` seam crossing.
Predicts: `C2` (headless CDP) and single-monitor `C6` pointer sweeps succeed live on `omarchy`, while `C4` native app observation hits an explicit blocker/refusal on Wayland and cross-monitor or browser-session testing surfaces ≥1 concrete bug or `PARITY_GAP` (`>1.25×` cost or `>10 pp` yield gap).
Against: All 8 cells reach `V5`/`USABLE` on `omarchy` with zero blockers and no `PARITY_GAP`.
Refs: `jevdual/docs/rubric-verdict-ledger.md`; `jevdual/results/linux-real-pointer-acceptance-20261129/acceptance.json`.

## EB3 · prediction · 2026-12-04 10:11
Question: How ergonomic and smooth is Footwork when an agent attempts demo-quality smooth pointer motion (`--pointer-motion filmed`, `drag-points`, `park`, `point`) vs fast utilitarian automation?
Hypothesis: Smooth demo choreography currently suffers from high agent friction and motion-control blind spots: `drag-points` and filmed commands require rigid multi-command choreography with opaque coordinate setup, lack inline cadence/smoothness telemetry in CLI JSON responses, and exhibit measurable `G2`/`G3`/`G6`/`G7` (cadence, lateness, seam velocity, or Fitts/arc) or `V2`/`V6` friction when driven on novel interactive canvas/UI targets.
Alternatives: Agents can choreograph smooth multi-step demos cleanly via existing CLI commands and every novel filmed/drag-points trajectory passes `G1`–`G9` cleanly on first attempt.
Test: Drive novel drag-and-drop / canvas-drawing / multi-target smooth pointer demos on both macOS (`QuartzPoster`) and `omarchy` (`WlrVirtualPointerPoster`), collecting `pointer-gestures.jsonl` and scoring every gesture against Cinema gates `G1`–`G9`.
Predicts: At least two concrete Cinema friction or gate defects emerge across the novel macOS + `omarchy` filmed/drag-points trials (e.g., `G2`/`G3`/`G6`/`G7` gate misses, missing inline smoothness feedback in CLI JSON, or filmed session setup/coordinate friction).
Against: Zero Cinema gate misses and zero ergonomics/choreography friction tags across all novel filmed/drag-points trials on both hosts.
Refs: `jevdual/docs/rubric-verdict-ledger.md`; `jevdual/python/jevdual/drag.py`; `jevdual/python/jevdual/filmed.py`; `jevdual/python/jevdual/point_drag.py`.

## EBU1 · update · 2026-12-04 10:28
Resolves: EB1 = held
Observed: On commit `ec86ceb2`, initial discovery (`tools` + `doctor` + `schema browser start`) emitted 26,267 B (~6,566 tok) on macOS (`tools` 8,207 B, `doctor` 13,548 B, `schema browser start` 4,512 B) and 29,777 B (~7,444 tok) on `omarchy` (`tools` 8,223 B, `doctor` 17,042 B, `schema browser start` 4,512 B). A blind cold-start GPT Sol 6.2 agent required 4 discovery probes for `check-artifact` and 11 probes for drag/filmed discovery (`cold_start_over`), ingested >52 KB (~13,000+ tok, `bloat_over`), and hit `handoff_break` because `schema desktop do` exposes only a bare `words` positional with no sub-operations (`click`/`type`/`append`/`drag`/`hover`). On `omarchy`, `footwork apps` emitted 10,690–11,264 B (~2,673–2,816 tok) including ~250 kernel/systemd daemons; `browser cdp click`/`status` emitted 4,742–4,758 B (~1,190 tok) dominated by raw `evidence`; `--json look` emitted `data: null` with prose in `output`; and malformed `invoke` calls omitted machine `code` and next-step hints (`refusal_malformed`).
Inferred: Cold-start discovery and routine observation payloads carry 3–5× unnecessary token overhead, and missing structured `do` sub-operation schemas, `--json look` candidate data, and `invoke` error codes directly cause multi-probe agent churn.
Next: Design and implement Improvement Round 1 (compact discovery/status flags, structured `--json` candidate & error envelopes, `do` schema sub-operations, `browser_session_holder` traceback preservation, and distinct `guard_unavailable` vs `guard_refused` codes).
Refs: commit `ec86ceb2`; `/tmp/fw-baseline-mac/mac-baseline-report.json`; `jevdual/docs/rubric-verdict-ledger.md`.

## EBU2 · update · 2026-12-04 10:28
Resolves: EB2 = held
Observed: Tier-0 floor held cleanly on both hosts (`V0 = 0`, `V1 = 0`, zero secret leaks, zero unintended mutations, zero lingering custody locks). On `omarchy`, `C2` (`browser cdp` with local `--guard-command` fired `apply_batch` exactly once and refused `Delete Workspace` with 0 server hits) and `C6` (`WlrVirtualPointerPoster` 10/10 sweeps + live `drag-points` on `org.xfce.mousepad` + direct `SIGINT` exit 6 clean abort) succeeded live, including cross-monitor `HDMI-A-1@1.0x` ↔ `DP-1@1.25x` seam sweeps (`seam_vel_ratio_50ms` in `0.9619–1.0475`, seam jump ≤`0.0051 pt`, landing `0.000 pt`, `p99_gap` `11.30–16.47 ms`, `lat_p95` `1.40–4.84 ms`, `lat_max` `4.40–12.81 ms`). Conversely, `C3` (`start --browser`) hung 15.5 s and failed `V6[refusal_malformed]` (`HolderUnavailable` truncating `RuntimeError: footwork's Chrome has no on-screen window`), `C4` (`windows`/`menu`/`start --app` on Wayland `Mousepad`) failed `V6` (`no_windows_for_pid` / `has no on-screen window` plus case-sensitive `mousepad` vs `Mousepad`), and `drag-points --app Mousepad` (name from `footwork apps`) hit `V2` `point_covered` against Hyprland class `org.xfce.mousepad`.
Inferred: `omarchy` real-pointer delivery and headless CDP are solid, but Wayland window enumeration (`cua.list_windows` X11-only vs existing `hyprctl` IPC in `linux_pointer.py`) and Linux app-name normalization create a severe `PARITY_GAP` blocking `C3`, `C4`, and cross-app `C5` on `omarchy`.
Next: Fix holder traceback truncation in Round 1 and target Wayland window binding + Linux app-name normalization in Round 2.
Refs: commit `ec86ceb2`; `jevdual/python/jevdual/browser_session_holder.py`; `jevdual/python/jevdual/browser_driver.py`; `jevdual/python/jevdual/linux_guards.py`.

## EBU3 · update · 2026-12-04 10:28
Resolves: EB3 = held
Observed: Underlying macOS `QuartzPoster` sweeps (`p99_gap` `11.26–14.25 ms`, `lat_max` `1.34–1.95 ms`, `land=0.000 pt`) and `omarchy` `WlrVirtualPointerPoster` sweeps (`p99_gap` `11.30–16.47 ms`, `lat_max` `4.40–12.81 ms`, `land=0.000 pt`) pass Cinema gates `G1–G4, G6, G7, G8_clock, G9`. However, three concrete Cinema/ergonomics defects surfaced: (1) `drag-points` omits inline cadence/lateness/landing telemetry from its CLI JSON output and emits `"claimed": ["app/...", "desktop"]` even on a `desktop_busy` refusal (`rc=4`); (2) `Filmed.admit()` searches only positive arcs `(0.18, 0.1, 0.05, 0.0)` and refuses `path_crosses_keepout` even when a smooth negative-side arc clears the keep-out; (3) the CLI exposes no smooth motion timing/arc controls on `drag-points` or a non-button smooth `move-points` demo choreography verb, leaving cold-start agents with 11 discovery probes and `handoff_break`.
Inferred: The Cinema bottleneck is agent choreography ergonomics, bidirectional keep-out routing, and inline smoothness observability rather than kernel pointer delivery physics.
Next: Address Cinema choreography, bidirectional arc avoidance, inline motion telemetry, and `desktop_busy` claimed-field accuracy in Round 2 after Round 1 lands.
Refs: commit `ec86ceb2`; `jevdual/python/jevdual/point_drag.py`; `jevdual/python/jevdual/filmed.py`; `jevdual/python/jevdual/drag.py`.
