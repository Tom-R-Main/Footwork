# Visible pacing, verification cost, and early observation in recorded Linux journeys

Registered on 15 December 2026. Follow-up to [film-early-journey-v1.md](film-early-journey-v1.md) and its [report](../../results/film-early-journey-v1-20261215/report.md) at `db46c399` ([notebook](../notebook/2026-12-15-early-journey.md)). This is a local Linux X11 development comparison on synthetic fixtures. It uses neither the fixture heldout nor real accounts, and grants no viewer-preference or cross-host qualification.

## Question and hypotheses

In `db46c399`, `early` shortened Harbor's gaps and empty-field pauses but lengthened Folio's, while `flow` spent ~81% of inter-action gap time in `preflight_ns` (45%) and `host_ns` guard checks (36%, dominated by `scene` and `catalog`) and ~9 s of `inside_actions_ns` outside reading holds and pointer posting. A single pair per layout could not separate early-read contention, verification overhead, layout effects, and host-load drift.

This experiment tests three linked hypotheses in one counterbalanced 40-run series:

1. **H1 (Diagnostic — early-read contention vs read reuse):** Overlapping a semantic `observe` inside the seven reading holds incurs CPU/scheduling contention (`discard - flow`) that offsets part or all of the post-hold `look` savings (`early - discard`).
   - *If true:* `discard` is slower than `flow` (or shows higher CPU/guard latency or G2/G3 degradation), while `early` is faster than `discard` on `look_ns` and visible focus-to-FIRST text.
   - *If false (early read is free and useful):* `discard` matches `flow` within noise and `early` beats both on both layouts.
   - *If false (overlap is harmless but read reuse is immaterial):* `early`, `discard`, and `flow` cluster within noise, or Folio remains slower than Harbor only due to layout-specific verification/paint cost.
2. **H2 (Adoption — verification cost):** Reducing redundant verification overhead in `verify` while keeping all safety, freshness, custody, and single-save invariants intact materially cuts visible focus-to-FIRST text, inter-action gaps, and total take time on both layouts.
   - *If true:* `verify` clears the primary and full-take adoption thresholds on both layouts with 8/8 clean runs and zero gate failures.
   - *If false:* In-action execution, Chromium paint/input latency, or recorder load dominates, so `verify` misses the primary threshold or fails a motion/correctness gate.
3. **H3 (Adoption — decoupled natural phrase cadence):** Combining `verify` with independent `natural` typing cadence (`mixed`) preserves `verify`'s faster visible focus-to-FIRST text and `efficient` pointer motion while visibly delivering multi-burst typing progression (`first-to-complete`).
   - *If true:* `mixed` stays within 5% of `verify` on focus-to-FIRST text, beats `flow` on both primary and full-take metrics, keeps `movement_posting_ns` within ±5% of `verify`, and extends `first-to-complete` text via exact multi-burst insertions.
   - *If false:* Decoupled typing cadence delays first-character arrival, bloats take time past the threshold, or breaks typing/motion gates.

## Conditions (5 arms)

All five arms run the same nine-action journey (`orders`, `panel`, `filter`, `projects`, `focus_Name`, `Name` = `"Atlas"`, `focus_City`, `City` = `"Lima"`, `save`), two focus probes, seven moving approaches, two stationary typing steps, seven unshortened reading holds (≥ 200 ms), 30 fps 1920×1080 capture, and mandatory fresh preflight/dispatch safety boundaries:

| Code | Arm | Role | Definition |
| --- | --- | --- | --- |
| `FL` | `flow` | Baseline | Existing `capture_flow_{harbor,folio}` (`efficient` profile, 30 fps, warm commands, persistent X11 reader, pipelined AT-SPI, 45 foreground guard checks, 11 preflights, fresh `look` after every action). |
| `EA` | `early` | Adoption candidate | Existing `capture_early_{harbor,folio}`: prepares one single-use semantic observation during each of the 7 reading holds (actions 1, 2, 4, 5, 6, 7, 8) and consumes it on the next `look`; fresh preflight and dispatch checks remain mandatory. |
| `DI` | `discard` | Diagnostic control only (not adoptable) | Executes the identical overlapping semantic observation inside the same 7 reading holds (same timing join and validation as `early`), then explicitly discards the prepared observation and runs a fresh post-hold `look` as in `flow`. |
| `VE` | `verify` | Adoption candidate | `flow` with reduced verification cost while preserving every safety invariant: fresh recipient/focus/custody verification at dispatch, window/document binding, single-save and 9-effect confirmation, independent 300 ms recorder observer, zero reused scene snapshots across commands, and unmodified ledger boundaries. Exact implementation frozen in the Measurement Lock. |
| `MX` | `mixed` | Adoption candidate | `verify` with `efficient` pointer motion, dwell, scroll, and reading pauses unchanged, paired with independent `natural` phrase typing cadence (`TypingPace((3, 2, 4, 3), within_ms=65, word_ms=115, phrase_ms=235, line_ms=310)` → `"Atl"+"as"`, `"Lim"+"a"`). |

## Environment, isolation, and run discipline

- **Single isolated guest, constant resources:** All 40 measured runs execute sequentially inside one disposable Ubuntu 24.04.5 ARM64 X11 guest environment configured identically for every run (4 CPUs, 4 GiB RAM, loopback-only network, no host mounts, no host display, no elevated permissions, no external judge, no concurrent builds or background jobs).
- **Fresh per-run sandbox:** Each run gets a fresh private home, Xvfb display, Chromium instance, fixture server, coordination reservation, and unique output path, reaped cleanly before the next run starts, with cgroup `pids.events` capacity and descendant-drain verification.
- **Pinned binaries:** Pin the Ubuntu image, Chromium (`160.0.8195.19`), Linux ARM64 CUA wheel, `capture-helper`, `capture-mcp`, and DemoGeek registration/reopen harness for the entire 40-run series.
- **Setup runs unscored:** Setup probes, smoke runs, pixel-ROI verification, and offline/fault tamper controls run before freezing the Measurement Lock SHA and are strictly excluded from the 40 measured runs.
- **No replacements:** Every scheduled run is a first attempt. Any interruption, refusal, timeout, or gate failure stays in the denominator; never rerun a failed cell to fill the table. Any code change after Run 1 starts a new preregistered version.

## Deterministic 40-run schedule

Two layouts (`H` = Harbor, `F` = Folio) × 5 conditions × 4 replicates = **40 sequential runs**, structured as four 10-run replicate blocks `[A, B, rev(A), rev(B)]`:

- **Compact formula:**
  - Block 1 (`A`, runs `01..10`): for $k = 0 \dots 9$, `cond = wave_A[k % 5]` with `wave_A = [flow, verify, early, mixed, discard]`, `layout = Harbor if k % 2 == 0 else Folio`.
  - Block 2 (`B`, runs `11..20`): for $k = 0 \dots 9$, `cond = wave_B[k % 5]` with `wave_B = [verify, flow, discard, mixed, early]`, `layout = Folio if k % 2 == 0 else Harbor`.
  - Block 3 (`rev(A)`, runs `21..30`): exact reverse of Block 1 (`run[21+k] = run[10-k]` for $k = 0 \dots 9$).
  - Block 4 (`rev(B)`, runs `31..40`): exact reverse of Block 2 (`run[31+k] = run[20-k]` for $k = 0 \dots 9$).
- **Exact balance properties:**
  - Every one of the 10 `(condition, layout)` cells appears once per 10-run block and has **exact mean run index 20.5** (sum of its 4 run indices = 82), cancelling linear drift to exact zero.
  - Every ordered pair of cells `(X, Y)` (including every pair of conditions on the same layout, and `Harbor` vs `Folio` within each condition) occurs in **exact 2:2 reversed order** across the 4 blocks.
  - Layout order sums are balanced within each half (`Half 1: H = F = 105`; `Half 2: H = F = 305`; block-start layouts `H, F, F, H`).
  - Every 5-run wave (`01..05`, `06..10`, …, `36..40`) contains all 5 conditions once.
  - Arms are separated across time: **minimum gap between any two runs of the same condition is 3 runs** (no back-to-back or gap-2 repeats anywhere), **minimum gap between replicates of the same `(condition, layout)` cell is 3 runs** (median 10.5), and **minimum cell gap across the midpoint (`20→21`) is 8 runs**.

| Block 1 (`A`, 01–10) | Block 2 (`B`, 11–20) | Block 3 (`rev(A)`, 21–30) | Block 4 (`rev(B)`, 31–40) |
| --- | --- | --- | --- |
| 01: `flow / Harbor` | 11: `verify / Folio` | 21: `discard / Folio` | 31: `early / Harbor` |
| 02: `verify / Folio` | 12: `flow / Harbor` | 22: `mixed / Harbor` | 32: `mixed / Folio` |
| 03: `early / Harbor` | 13: `discard / Folio` | 23: `early / Folio` | 33: `discard / Harbor` |
| 04: `mixed / Folio` | 14: `mixed / Harbor` | 24: `verify / Harbor` | 34: `flow / Folio` |
| 05: `discard / Harbor` | 15: `early / Folio` | 25: `flow / Folio` | 35: `verify / Harbor` |
| 06: `flow / Folio` | 16: `verify / Harbor` | 26: `discard / Harbor` | 36: `early / Folio` |
| 07: `verify / Harbor` | 17: `flow / Folio` | 27: `mixed / Folio` | 37: `mixed / Harbor` |
| 08: `early / Folio` | 18: `discard / Harbor` | 28: `early / Harbor` | 38: `discard / Folio` |
| 09: `mixed / Harbor` | 19: `mixed / Folio` | 29: `verify / Folio` | 39: `flow / Harbor` |
| 10: `discard / Folio` | 20: `early / Harbor` | 30: `flow / Harbor` | 40: `verify / Folio` |

## Metrics

### Primary metric: visible focus-to-FIRST text

Decoded directly from each run's original unedited 1920×1080 RGB24 video at 30 fps (zero-based display indices), using the frozen cue detector established in `db46c399`:

- Field anchors: Harbor `x=280`, `y=545` (`Name`) / `y=661` (`City`); Folio `x=1000`, `y=496` (`Name`) / `y=612` (`City`).
- **Focus cue (`f_focus`):** starting at each focus action, first of 3 consecutive frames with ≥ 64 blue pixels (`B - R > 80`) along `y+2`, `x+65..x+144`.
- **First-text cue (`f_first`):** first of 3 consecutive frames after `f_focus` with ≥ 8 dark pixels (`R < 140`) in `x+74..x+133`, `y+24..y+50` (away from the initial caret and parked pointer).
- **Per-run primary value:** `focus_to_first_text_s = ((f_first_Name - f_focus_Name) + (f_first_City - f_focus_City)) / 30.0`.
- **Arm-level pooled ratio:** sum of `focus_to_first_text_s` over all 8 runs of a candidate divided by sum over all 8 runs of `flow` (also report per-layout ratios, paired block ratios within each `(block, layout)`, per-field `Name`/`City` medians and IQRs, and adjacent-frame verification strips). Any unreadable cue invalidates that run for adoption and is reported explicitly.

### Secondary metrics and decomposition

1. **Visible complete text:**
   - **Complete-text cue (`f_complete`):** first of 3 consecutive frames after `f_first` where dark-pixel count (`R < 140`) in the full text box (`x+10..x+180`, `y+24..y+50`) reaches and remains within ±2 pixels of the settled pre-next-action plateau (cross-checked against the `typed` ledger row and fixture readback).
   - Report **focus-to-complete text** (`(f_complete - f_focus) / 30.0`) and **first-to-complete text** (`(f_complete - f_first) / 30.0`) per field and summed per run, plus exact burst counts from `performance_receipt`.
2. **Journey & gap timing (ledger `CLOCK_MONOTONIC`):**
   - Full take elapsed time (`take_ns`) and written frame count.
   - Summed 8 inter-action gaps (`inter_action_ns`), median gap, max gap, and per-action pause table.
   - Gap component totals: `preflight_ns`, `host_ns` (including `guard_checks.checks_ns` and per-phase `before_guard`, `binding`, `catalog`, `display`, `fixture`, `scene`, `status`, `window`), `look_ns`, `action_overhead_ns`, `preparation_ns`, `return_ns`, plus `early_reads_ns` and `overrun_ns`.
3. **Within-action breakdown:**
   - `inside_actions_ns`, `reading_holds_ns`, `movement_posting_ns`, and residual within-action time (`inside_actions_ns - reading_holds_ns - movement_posting_ns`), broken down per action (`focus_Name`, `Name`, `focus_City`, `City`, and non-typing actions) to separate pre-dispatch verification, dwell, input delivery, settlement, and post-action checks.
4. **Guest CPU and resource breakdown:**
   - Per-run user/system CPU time over the take window attributed by process group (`Chromium`, recorder `capture-helper`/`capture-mcp`, Python harness/warm-worker, `Xvfb`/AT-SPI/D-Bus), cgroup `cpu.stat` (usage and throttled time), `memory.peak`, guest load/runnable pressure, and run-index drift correlation.

## Absolute gates (non-negotiable for adoption)

Every run of an adopted arm (all 8/8 runs, and all 8/8 baseline `flow` runs) must pass on its first attempt:

- **Completion & custody:** 9 confirmed actions, 2 focus probes/transitions, 1 verified single save, closed take ledger, released custody, clean worker exit (`0`), drained descendants, unchanged cgroup `pids.events`.
- **Correctness & evidence integrity:** exact fixture readback (`8 closed orders`, `Atlas · Lima`), zero wrong targets or stale/reused observations (except scoped single-use `early` reads passing `verify_preparations`), `discard` verified to discard 7/7 prepared reads and execute 7/7 fresh post-hold looks, independent 8-member export registration and reopen in DemoGeek, and rejection of 3 edited registration controls + 6 tamper controls (`worker`, `guard`, `ledger`, `source`, `members`, `schedule`).
- **Motion & capture (absolute):** 7/7 aligned moving arrivals, 2 stationary typing steps reported as `gesture_unassessed`, zero lost/repeated/superseded frames, and **all poster gates (`G1`, `G2`, `G3`, `G4`; `G6` N/A on single display) and capture gates (`G1`, `G5`, `G7`, `G8`, `G9`) passing on 8/8 runs**.
- Preserve `capture_verified: false` and local-only `proof_verdict: unverifiable`.

## Decision criteria

### Adoption decisions (eligible arms: `early`, `verify`, `mixed`; `discard` is never adoptable)

1. **Gate prerequisite:** Any failure on any absolute gate in an arm's 8 runs (or in `flow`'s 8 baseline runs) disqualifies adoption immediately; retain all 40 runs for diagnosis.
2. **Adopt `early` or `verify` over `flow` only if:**
   - Pooled primary ratio (`candidate / flow` on visible focus-to-FIRST text) is **≤ 0.85**.
   - Both layouts individually achieve primary ratio **≤ 0.90**, with the candidate winning **≥ 3 of 4 paired blocks on each layout** (≥ 6/8 paired blocks overall).
   - No timing shift elsewhere: both layouts achieve **≤ 0.95** on full take time (`take_ns`) and **≤ 0.95** on summed 8 inter-action gaps (`inter_action_ns`).
3. **Adopt `mixed` only if:**
   - It clears all absolute gates (8/8) and meets all `flow` improvement thresholds above (pooled primary ratio **≤ 0.85**, both layouts **≤ 0.90** with ≥ 3/4 paired wins each, full take **≤ 0.95** on both layouts).
   - It preserves `verify`'s responsiveness: pooled `mixed / verify` primary ratio is **≤ 1.05** (and ≤ 1.08 on each layout).
   - It proves decoupled cadence: 100% of typed fields show `natural` multi-burst receipts (2 bursts for `Atlas`, 2 for `Lima`), median `first-to-complete` text is strictly longer than `verify` by ≥ 2 frames (66 ms) per field, and `movement_posting_ns` stays within ±5% of `verify` on both layouts.
4. **Selection precedence when multiple arms pass:**
   - If `mixed` and `verify` both pass, adopt `mixed` (preserves responsiveness while delivering natural typing cadence).
   - If `early` and `verify` both pass (and `mixed` does not), adopt `verify` unless `early` beats `verify` on pooled primary metric by ≥ 5% on both layouts (do not combine `verify + early` without a new preregistered run).
   - If no candidate passes, retain `flow` as baseline.

### Diagnostic criteria (evaluated regardless of adoption)

- **Overlap contention (`discard - flow`):** Quantify paired differences in focus-to-FIRST text, 8 gaps, `inside_actions_ns`, CPU time/throttling, and G2/G3 failure rate. A slowdown ≥ 5% (or increased G2/G3 failures / CPU throttling) establishes hold-overlap contention as a causal cost.
- **Pure read-reuse effect (`early - discard`):** Holding overlap work constant, measure whether consuming the prepared read reduces `look_ns` and focus-to-FIRST text on both layouts.
- **Verification cost attribution (`verify - flow`):** Attribute visible empty-field reduction across `preflight_ns`, `guard_checks` phases, and `inside_actions_ns`.
- **Layout vs order/load attribution:** Compare paired Harbor vs Folio effects across all 4 blocks and test residuals against run index `01..40` and guest CPU/load telemetry to distinguish true layout interaction from host-load drift.
- **Baseline stability check:** If `flow` fails completion or G2/G3 on any run, classify the guest/recorder jitter as a blocking infrastructure defect before further scheduling changes.

## Measurement lock

*To be amended and committed before Run 01 of the 40 measured runs.* Must record:

- Exact frozen Git SHA containing `flow`, `early`, `discard`, `verify`, `mixed`, the CPU/within-action instrumentation, and the deterministic pixel-cue decoder.
- Exact summary of the verification reductions in `verify` and confirmation of setup/fault-control pass SHAs (excluded from the 40 measured runs).
- SHA-256 digests of the Ubuntu image, Chromium, CUA wheel, `capture-helper`, `capture-mcp`, and DemoGeek reader revision.

## Result

[Measurements and comparison](../../results/film-visible-pacing-v1-20261215/report.md) cover all 40 scheduled attempts. Thirty-six completed and 23 passed the applicable motion gates. No candidate qualified. Early reduced matched first-ink waits 4.4% but increased elapsed take time 5.0%. Mixed showed partial text in every field and lengthened matched full takes 14.9% versus Flow. The observed CPU pressure correlation cannot identify a cause. Keep Flow as the development baseline.

### Measurement lock amendment · 2026-12-15 17:02
Freeze `8a9f23df7b832a2ffd84501e24c0d96861f6d482`. Run the order printed by `scripts/linux/visible_schedule.py` sequentially with `scripts/linux/portable_pressure.py`, which calls the isolated launcher with `--measure-phases`. Use four fixed guest logical CPUs (2–5), 4 GiB, 1 GiB shared memory, no swap allowance beyond the memory limit, 512 tasks and no host mounts or network. No study-related builds, other capture tasks or movie decoding during this series. The host is shared and not reserved.

- Ubuntu image sha256 `562111b88caa79c71391c0c4d3c2114a7d5c35915c20561fd893cb1e07929e6b`
- Chromium 160.0.8195.19 sha256 `efca349dce367922c6f7c5542ceac52f0af9325f1531988e4c26706a954d37b6`
- Pinned ARM64 edge1 CUA wheel sha256 `5f4b6b5f86fa1c06c842e7e0b8ff27a305dd4f33524edfbc03ae682fe565a27c`
- capture-helper sha256 `75d6de42e8c009a0db3b115661462ac9f826c14146326715d2d25f0b77267b83`
- capture-mcp sha256 `119a179d9d3a913decafd649c665d196a912fb8cf44dfca88b629401c3a5356f`
- DemoGeek operator reader and reopening test built locally at `7b9a7d29eafa660847ea64dde51f7b42b863c3be`.

Verification in VE and MX uses 355247bf to batch accessibility bus owner and PID resolution, frame extents and final identity rechecks within a single fresh observation. No reuse between checks. Offline fault controls at 355247bf and f20f17ce, setup at 53de83c7, additional controls fd46b782 and 8a9f23df. A setup timeout during the build was retained. Discard, Mixed, Early and Flow setup movies each reconciled nine actions and reopened in DemoGeek, including all edited-evidence controls. Mixed exercises the VE checks. All setup runs are excluded.

Before scored capture, replace the proposed completion plateau with the tested last-glyph stripe in 46557628. The full-field caret changes pixel counts, and the stripe excludes it. Require eight dark pixels (red below 140) at x+110..115, y+24..50 for three consecutive frames. Completion may coincide with onset. Setup inspection showed the intermediate and final strings. The primary cue is unchanged. Cross-check the guest's verified exact-burst counts against the exported typed events and timing spans. Do not retain the private text receipt.

Process-group CPU deltas are lower bounds from common identities across adjacent 200 ms samples. Report cumulative guest memory peak separately from the window maximum sampled current usage. Guest CPU pressure, event-loop sampling delay and throttling are proxies for contention. Interpret the diagnostic thresholds as flags for further investigation. Four pairs per layout cannot establish causality or viewer preference on their own. No threshold or qualification gate changes.
