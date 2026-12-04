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
