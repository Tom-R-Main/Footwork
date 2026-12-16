# Persistent scene pacing, guest stability, and fast natural typing in recorded Linux journeys (v2)

Registered on 15 December 2026. Follow-up to [film-visible-pacing-v1.md](film-visible-pacing-v1.md) and its [40-run report](../../results/film-visible-pacing-v1-20261215/report.md) at `8a9f23df`, grounded in the [guest motion stability notebook](../notebook/2026-12-15-guest-motion-stability.md) and the [opt-in pacing notebook](../notebook/2026-12-15-persistent-typing-focus.md). This is a local Linux X11 development comparison on synthetic fixtures. It uses neither the fixture heldout nor real accounts, and grants no viewer-preference or cross-host qualification.

## Question and hypotheses

In `results/film-visible-pacing-v1-20261215/report.md`, 40 first attempts at `8a9f23df` produced 36 completed movies and only 23 motion-gate passes (`3 playback_stall`, `1 recording_interrupted`, `7 G2+G3`, and `6` quiet-host `G2`-only misses). No v1 candidate qualified, and `flow` remained the baseline (`2.286 s` mean visible first text per field: `0.824 s` finishing focus + `0.976 s` inter-action gap + `0.486 s` typing before ink; `9.257 s` across 8 gaps; `24.874 s` full take; `39.610 CPU-s` guest total). `mixed` displayed intermediate partial words in 16/16 fields, but at a `513 ms` mean inter-burst send-start interval (`65 ms` intended pause + `292 ms` across two scene checks + `116 ms` text/caret inspection + `40 ms` send/overhead in `results/film-visible-pacing-v1-20261215/typing.json`), lengthening matched takes by `14.9%`.

Post-mortem attribution on `results/film-visible-pacing-v1-20261215/runs.jsonl` identified three separate bottlenecks:

1. **Guest CPU and lock/X11 contention:** In quiet Run 25 (`21.808 s`, `31.53 CPU-s`), `python` (`14.36 CPU-s`) and `desktop` (`3.19 CPU-s`) consumed `17.55 CPU-s` (`55.7%` of total; 36-run median `54.2%`), driven by ~165 full X11+AT-SPI walks per take, per-observer `wmctrl`/`xprop` subprocess forks, per-sample SQLite `BEGIN IMMEDIATE` + DDL/`PRAGMA`/`_prune` churn, and 7 synchronous Xvfb round-trips per 120 Hz pointer sample. All 4 aborts occurred when starting host 1-minute load was `>= 20.27` and guest `wake_late_p95_ms >= 1.94 ms`, while all 6 quiet-host `G2`-only misses stemmed from single 9–12 ms SQLite/Xvfb spikes inside legs of `<= 100` samples.
2. **Redundant Footwork Python verification and implicit focus holds:** Proven field-focus clicks (`Focus Name`, `Focus City`) imposed an implicit `200 ms` reading hold each; stationary typing and preflight ran duplicate scene reads; and multi-burst plain-field typing ran full scene and field inspections on both sides of each inter-burst pause.
3. **Pinned `cua-driver` `observe_dom_click` floor (untouched under Option A):** Across all 36 completed runs, the three clicks whose target element does not mutate `DOM_CLICK_READBACK`'s 11 attributes (`Focus Name`, `Focus City`, `Save`) hit a `400 ms` Rust polling timeout (`398.17 ms` median / `399.31 ms` mean slow-minus-fast delta; `~1.2 s` per take, accounting for ~49% of `flow`'s `0.824 s` finishing-focus tail). Under **Option A**, the pinned `cua-driver` wheel remains untouched; this experiment evaluates only Footwork Python, persistent scene, and guest stabilization changes against that explicit floor.

This experiment tests three linked hypotheses in one counterbalanced 24-run series:

1. **H1 (Stability & CPU — guest stabilization + persistent scene session):** Combining motion-gate stabilization (coalesced `XTestFakeMotionEvent`+`XQueryPointer` round-trips, inode-checked read-only glide SQLite checks, forkless in-process EWMH `active_window`, and a pre-block quiet-host wait gate) with a persistent Linux scene session eliminates quiet-host `G2`/`G3` failures and cuts guest `python + desktop` CPU seconds by **≥ 40%** relative to v1 `flow` (and cuts `python + desktop` CPU materially in `pflow`/`pmixed` vs concurrent v2 `flow`).
   - *If true:* All 24/24 scheduled runs pass completion and every applicable motion gate (`G1–G4`, `G5`, `G7–G9`) with zero `playback_stall`s, and `pflow`/`pmixed` cut `python + desktop` CPU seconds by ≥ 40% vs v1 `flow`.
   - *If false:* Any quiet-host `G2`/`G3` miss or abort recurs under the pre-block quiet gate, or `python + desktop` CPU reduction stays below 40% due to unreduced Chromium/AT-SPI/observer overhead.
2. **H2 (Adoption — persistent scene + fast focus/approach/preflight, `pflow`):** Layering the persistent Linux scene session and opt-in `fast_pacing()` (`pflow`) onto the stabilized baseline cuts visible `focus_to_first_text` to **≤ 0.55×** of `flow` (respecting the untouched ~400 ms `cua-driver` `observe_dom_click` floor per Option A) and full take time (`take_ns`) to **≤ 0.75×** of `flow` on both `Harbor` and `Folio`.
   - *If true:* `pflow` clears 8/8 absolute gates and achieves pooled `focus_to_first_text` ≤ 0.55× `flow` and full take ≤ 0.75× `flow` on both layouts with ≥ 3/4 paired block wins per layout.
   - *If false:* The ~400 ms `cua-driver` `observe_dom_click` floor, Chromium paint/input latency, or persistent-scene refresh overhead leaves `pflow` above 0.55× on first ink or above 0.75× on full take on either layout.
3. **H3 (Adoption — decoupled natural phrase cadence with shared inter-burst guard, `pmixed`):** Adding contextvar-scoped `natural` typing cadence and the merged single-check plain-field inter-burst guard (`pmixed`) preserves `pflow`'s visible `focus_to_first_text` within **≤ 1.05×** while delivering visible intermediate words on **100%** of typed fields (`16/16` fields across 8 runs) with a median inter-burst send-start interval **≤ 150 ms** (down from v1 `mixed`'s `513 ms` mean).
   - *If true:* `pmixed` clears 8/8 absolute gates, stays within ≤ 1.05× of `pflow` on pooled `focus_to_first_text`, meets the `flow` primary and full-take thresholds on both layouts, displays intermediate partial text on 16/16 fields with exact 2-burst `natural` receipts, and achieves median inter-burst send-start interval ≤ 150 ms.
   - *If false:* Shared plain-field inter-burst guards still incur > 150 ms median send-to-send latency, delay first-character arrival > 5% past `pflow`, or fail any typing/motion gate.

## Conditions (3 arms)

All three arms run the identical nine-action journey (`orders`, `panel`, `filter`, `projects`, `focus_Name`, `Name` = `"Atlas"`, `focus_City`, `City` = `"Lima"`, `save`), two focus probes, seven moving approaches, two stationary typing steps, 30 fps 1920×1080 capture, stabilized guest motion/SQLite/EWMH runtime, and mandatory fresh dispatch custody/scene/recipient safety boundaries. Non-adopted v1 modes (`early`, `discard`, `verify`) are excluded.

| Code | Arm | Role | Definition |
| --- | --- | --- | --- |
| `FL` | `flow` | Baseline | Existing `capture_flow_{harbor,folio}` running on the stabilized guest (`XTestPoster` coalesced motion+query, inode-checked read-only glide SQLite checks, forkless in-process EWMH `active_window`): `efficient` profile, 30 fps, warm commands, 45 foreground guard checks, 11 preflights, fresh `look` after every action, full 200 ms focus holds, and default unshared typing guards. |
| `PF` | `pflow` | Adoption candidate | `flow` + persistent Linux scene session (`linux_scene_session.py`, preserving fresh X11/AT-SPI validity checks) + opt-in `fast_pacing()` (`Worker(fast=True)`): skips only the implicit 200 ms reading hold on proven `field_focus_changed` clicks (retaining measured hold intervals in the ledger and keeping explicit `--hold-ms` and all state-revealing holds unchanged), uses single-scene full-point preflight and stationary approach (guarding any motion transition before posting), and keeps `efficient` single-burst typing. |
| `PM` | `pmixed` | Adoption candidate | `pflow` + contextvar-scoped `typing_cadence("natural")` (`"Atl"+"as"`, `"Lim"+"a"`, `65 ms` within-word pause; `efficient` pointer motion, dwell, scroll, and non-focus reading pauses unchanged) + merged single-check plain-field inter-burst guard (verifies prior burst + full scene + UTF-16 caret + pointer + ownership fence after the pause before crediting `verified` or sending the next burst; retains final settled confirmation, keeps `acknowledged=1, verified=0` as `unverifiable`/`unknown`, and leaves rich editors and private inputs unmerged). |

## Environment, isolation, and pre-block quiet-host protocol

- **Single isolated guest, constant resources:** All 24 measured runs execute sequentially inside one disposable Ubuntu 24.04.5 ARM64 X11 guest environment configured identically for every run (4 fixed logical CPUs `2–5`, 4 GiB RAM, 1 GiB `/dev/shm`, no swap beyond memory limit, 512 pids limit, loopback-only network after setup, no host mounts, no host display, no elevated permissions, no external judge, no concurrent study builds or decoding).
- **Fresh per-run sandbox:** Each run gets a fresh private home, Xvfb display, Chromium instance, fixture server, coordination reservation, and unique output path, reaped cleanly before the next run starts, with cgroup `pids.events` capacity and descendant-drain verification.
- **Pinned binaries:** Pin the Ubuntu image, Chromium (`160.0.8195.19`), Linux ARM64 CUA wheel (`edge1`, untouched per Option A), `capture-helper`, `capture-mcp`, and DemoGeek registration/reopen harness for the entire 24-run series.
- **Non-cherry-picking pre-block quiet-host protocol:**
  - Strictly **before** starting each block/run (never after launching a run), gate the macOS host via:
    `python scripts/linux/portable_pressure.py --wait-quiet-only --wait-quiet-max-load1 12.0 --wait-quiet-load5-nonrising --wait-quiet-timeout-s 120`
    (exits `0` with JSON telemetry when host `load1 <= 12.0` and non-rising; exits `3` before `docker exec` on timeout).
  - Strictly **before** launching `portable_browser.sh` inside the guest, gate the guest via `scripts/linux/portable_pressure.py --wait-quiet --wait-quiet-max-load1 12.0 --wait-quiet-load5-nonrising --wait-quiet-max-wake-p95-ms 1.0 --wait-quiet-timeout-s 120` (exits `3` before `Popen` on timeout; embeds `quiet_host_gate` telemetry in the run's pressure JSON when it proceeds).
  - **Zero replacement of any started attempt:** If a pre-run quiet gate times out before `Popen`, log the timeout telemetry and wait until the host/guest settles before launching that scheduled run. Once `Popen` starts, that attempt is unconditionally final and retained in the 24-run denominator regardless of refusal, stall, interruption, or gate failure. Never rerun or drop a started attempt.
- **Setup runs unscored:** Setup probes, smoke runs, pixel-ROI verification, and offline/fault tamper controls run before freezing the Measurement Lock SHA and are strictly excluded from the 24 measured runs. Any code change after Run 01 starts a new preregistered version.

## Deterministic 24-run schedule

Three arms (`flow`, `pflow`, `pmixed`) × two layouts (`Harbor`, `Folio`) × four blocks (`[A, B, rev(A), rev(B)]`) = **24 sequential runs**, printed deterministically by `scripts/linux/v2_schedule.py`:

- **Compact formula:**
  - Block 1 (`A`, runs `01..06`): for $k = 0 \dots 5$, `arm = ("flow", "pflow", "pmixed")[k % 3]`, `layout = ("harbor", "folio")[k % 2]`.
  - Block 2 (`B`, runs `07..12`): for $k = 0 \dots 5$, `arm = ("flow", "pmixed", "pflow")[k % 3]`, `layout = ("folio", "harbor")[k % 2]`.
  - Block 3 (`rev(A)`, runs `13..18`): exact reverse of Block 1 (`run[13+k] = run[6-k]` for $k = 0 \dots 5$).
  - Block 4 (`rev(B)`, runs `19..24`): exact reverse of Block 2 (`run[19+k] = run[12-k]` for $k = 0 \dots 5$).
- **Exact balance properties (verified by `tests/test_v2_schedule.py`):**
  - Every one of the 6 `(arm, layout)` cells appears once per 6-run block and has **exact mean 1-based run index 12.5** (sum of its 4 run indices = `50`), cancelling linear drift to exact zero.
  - Every ordered pair of arms on each layout (and all 30 ordered pairs of cells) occurs in **exact 2:2 reversed order** across the 4 blocks.
  - Every 3-run wave (`01..03`, `04..06`, …, `22..24`) contains all 3 arms `{flow, pflow, pmixed}` once.
  - **Zero back-to-back same-arm repeats** anywhere across the 24-run sequence (including all inter-block boundaries).
  - Layout order sums are balanced within each 12-run half (`Half 1: Harbor = Folio = 39`; `Half 2: Harbor = Folio = 111`, local `1..12` sum `39` each; full series `150` each).

| Block 1 (`A`, 01–06) | Block 2 (`B`, 07–12) | Block 3 (`rev(A)`, 13–18) | Block 4 (`rev(B)`, 19–24) |
| --- | --- | --- | --- |
| 01: `flow / Harbor` (`flow_harbor`) | 07: `flow / Folio` (`flow_folio`) | 13: `pmixed / Folio` (`pmixed_folio`) | 19: `pflow / Harbor` (`pflow_harbor`) |
| 02: `pflow / Folio` (`pflow_folio`) | 08: `pmixed / Harbor` (`pmixed_harbor`) | 14: `pflow / Harbor` (`pflow_harbor`) | 20: `pmixed / Folio` (`pmixed_folio`) |
| 03: `pmixed / Harbor` (`pmixed_harbor`) | 09: `pflow / Folio` (`pflow_folio`) | 15: `flow / Folio` (`flow_folio`) | 21: `flow / Harbor` (`flow_harbor`) |
| 04: `flow / Folio` (`flow_folio`) | 10: `flow / Harbor` (`flow_harbor`) | 16: `pmixed / Harbor` (`pmixed_harbor`) | 22: `pflow / Folio` (`pflow_folio`) |
| 05: `pflow / Harbor` (`pflow_harbor`) | 11: `pmixed / Folio` (`pmixed_folio`) | 17: `pflow / Folio` (`pflow_folio`) | 23: `pmixed / Harbor` (`pmixed_harbor`) |
| 06: `pmixed / Folio` (`pmixed_folio`) | 12: `pflow / Harbor` (`pflow_harbor`) | 18: `flow / Harbor` (`flow_harbor`) | 24: `flow / Folio` (`flow_folio`) |

## Metrics

### Primary metric: visible focus-to-FIRST text

Decoded directly from each run's original unedited 1920×1080 RGB24 video at 30 fps (zero-based display indices), using the frozen pixel-cue detector from `46557628` (`evals/film_take/visible_fields.py`):

- Field anchors: Harbor `x=280`, `y=545` (`Name`) / `y=661` (`City`); Folio `x=1000`, `y=496` (`Name`) / `y=612` (`City`).
- **Focus cue (`f_focus`):** starting at each focus action, first of 3 consecutive frames with ≥ 64 blue pixels (`B - R > 80`) along `y+2`, `x+65..x+144`.
- **First-text cue (`f_first`):** first of 3 consecutive frames after `f_focus` with ≥ 8 dark pixels (`R < 140`) in `x+74..x+133`, `y+24..y+50` (away from the initial caret and parked pointer).
- **Per-run primary value:** `focus_to_first_text_s = ((f_first_Name - f_focus_Name) + (f_first_City - f_focus_City)) / 30.0`.
- **Arm-level pooled ratio:** sum of `focus_to_first_text_s` over all 8 runs of a candidate divided by sum over all 8 runs of `flow` (also report per-layout ratios, paired block ratios within each `(block, layout)`, per-field `Name`/`City` medians and IQRs, and adjacent-frame verification strips). Any unreadable cue invalidates that run for adoption and is reported explicitly.

### Secondary metrics and diagnostic decomposition

1. **Visible complete text and intermediate typing cadence (`H3`):**
   - **Complete-text cue (`f_complete`):** last-glyph stripe frozen in `46557628` — first of 3 consecutive frames after `f_first` with ≥ 8 dark pixels (`R < 140`) in `x+110..x+115`, `y+24..y+50` (excludes the full-field caret; completion may coincide with onset).
   - Report **focus-to-complete text** (`(f_complete - f_focus) / 30.0`), **first-to-complete text** (`(f_complete - f_first) / 30.0`), proportion of fields with visible intermediate partial words (`f_complete > f_first`), exact burst counts from `performance_receipt`, and **inter-burst send-start interval** (monotonic `typing.send` start-to-start interval across all 16 `pmixed` fields, decomposed into `typing.pause`, `dispatch.scene`, `typing.inspect`, `dispatch.pointer`, and `typing.send`).
2. **Journey & gap timing (ledger `CLOCK_MONOTONIC`):**
   - Full take elapsed time (`take_ns`), written frame count, summed 8 inter-action gaps (`inter_action_ns`), median/max gap, and per-action pause table (`preflight_ns`, `host_ns`, `guard_checks`, `look_ns`, `action_overhead_ns`, `return_ns`).
3. **Within-action breakdown (including Option A `cua-driver` floor attribution):**
   - `inside_actions_ns`, `reading_holds_ns`, `movement_posting_ns`, and exclusive child spans (`bind`, `observe`, `ready`, `target`, `dispatch.click`, `dispatch.approach`, `dispatch.scene`, `typing.*`, `confirmation`, `hold`, `log`, `release`), explicitly separating the untouched ~400 ms `cua-driver` `observe_dom_click` floor on `#5 Focus_Name`, `#7 Focus_City`, and `#9 Save` from Footwork Python work.
4. **Guest CPU, scheduling, and quiet-gate telemetry (`H1`):**
   - Per-run user/system CPU seconds by process group (`browser`, `recorder`, `python`, `desktop`, plus `python + desktop` combined vs v1 `flow` and concurrent v2 `flow`), cgroup `cpu.stat` (usage and throttled time), `cpu.pressure` (`some`/`full`), `wake_late_p95_ms`, `poster_p99_gap_ms`, host/guest `quiet_host_gate` wait/load telemetry, `memory.peak`, and run-index drift correlation.

## Absolute gates (non-negotiable for adoption)

Every run of an adopted arm (all 8/8 runs, and all 8/8 baseline `flow` runs) must pass on its first attempt:

- **Completion & custody (8/8 per arm):** 9 confirmed actions, 2 focus probes/transitions, 1 verified single save, closed take ledger, released custody, clean worker exit (`0`), drained descendants, unchanged cgroup `pids.events`.
- **Zero stalls or aborts:** **0 `playback_stall`s** and **0 `recording_interrupted` aborts** across all 24 scheduled runs.
- **Motion & capture gates (8/8 per arm):** 7/7 aligned moving arrivals, 2 stationary typing steps reported as `gesture_unassessed`, zero lost/repeated/superseded frames, and **all poster gates (`G1`, `G2`, `G3`, `G4`; `G6` N/A on single display) and capture gates (`G1`, `G5`, `G7`, `G8`, `G9`) passing on 8/8 runs**.
- **DemoGeek reopen & tamper integrity (8/8 per arm):** exact fixture readback (`8 closed orders`, `Atlas · Lima`), independent 8-member export registration and reopen in DemoGeek on 8/8 runs, and **9/9 tamper/edit rejections** (3 edited registration controls + 6 tamper controls: `worker`, `guard`, `ledger`, `source`, `members`, `schedule`).
- **Safety & freshness invariants (zero relaxations):** fresh recipient/focus/custody/window/URL verification at every dispatch, zero cross-command stale observation reuse, zero retries on ambiguous delivery, `acknowledged=1, verified=0` reported as `unverifiable`/`unknown` (never `partial` or `confirmed`), no private text persisted in receipts/timings, and `capture_verified: false` / local-only `proof_verdict: unverifiable` preserved.

## Decision criteria

### Adoption decisions (eligible arms: `pflow`, `pmixed`)

1. **Gate prerequisite:** Any failure on any absolute gate in an eligible arm's 8 runs (or in `flow`'s 8 baseline runs) disqualifies adoption immediately; retain all 24 runs for diagnosis.
2. **Adopt `pflow` over `flow` only if:**
   - Pooled primary ratio (`pflow / flow` on visible `focus_to_first_text`) is **≤ 0.55**.
   - Both `Harbor` and `Folio` individually achieve primary ratio **≤ 0.60** and win **≥ 3 of 4 paired blocks on each layout** (≥ 6/8 paired blocks overall).
   - Full take time (`take_ns`) is **≤ 0.75×** of `flow` on **both** `Harbor` and `Folio`.
3. **Adopt `pmixed` over `flow` only if:**
   - It clears all absolute gates (8/8) and meets the `flow` thresholds above: pooled `focus_to_first_text` **≤ 0.55×** `flow`, both layouts **≤ 0.60×** with ≥ 3/4 paired wins each, and full take time (`take_ns`) **≤ 0.75×** `flow` on both layouts.
   - It preserves `pflow`'s first-ink speed: pooled `pmixed / pflow` primary ratio is **≤ 1.05** (and ≤ 1.08 on each layout).
   - It proves fast decoupled natural typing: **100% (`16/16`)** of typed fields display visible intermediate partial words (`f_complete > f_first`) with exact 2-burst `natural` receipts (`"Atl"+"as"`, `"Lim"+"a"`), median inter-burst send-start interval is **≤ 150 ms** (vs v1's `513 ms` mean), and `movement_posting_ns` stays within **±5%** of `pflow` on both layouts.
4. **Selection precedence when both candidates pass:**
   - If both `pmixed` and `pflow` pass all absolute gates and adoption thresholds, **adopt `pmixed`** (preserves `pflow`'s first-ink responsiveness while delivering natural visible word progression).
   - If only `pflow` passes, **adopt `pflow`**.
   - If neither passes, **retain `flow`** as the development baseline.

### Diagnostic criteria (evaluated regardless of adoption)

- **Stability & CPU reduction (`H1`):** Compare `python + desktop` CPU seconds, `poster_p99_gap_ms`, `wake_late_p95_ms`, and `G2`/`G3` pass rate across v2 `flow`, `pflow`, `pmixed`, and v1 `flow` (`results/film-visible-pacing-v1-20261215/runs.jsonl`), checking whether the ≥ 40% `python + desktop` CPU reduction holds on both layouts.
- **Persistent scene & fast-pacing attribution (`pflow - flow`):** Decompose visible empty-field and full-take savings across persistent scene reads (`scene`/`atspi`/`x11`), implicit focus-hold removal (`2 × 200 ms`), single-scene preflight/stationary approach, and `look_ns`.
- **Decoupled typing overhead (`pmixed - pflow`):** Decompose the inter-burst send-start interval into `typing.pause` (`65 ms` floor), `dispatch.scene`, `typing.inspect`, `dispatch.pointer`, and `typing.send`, verifying zero bleed into first-ink latency or pointer posting.
- **Option A `cua-driver` floor quantification:** Report the exact measured `dispatch.click` duration on `#5 Focus_Name`, `#7 Focus_City`, and `#9 Save` vs `#1 Orders`, `#3 Closed`, and `#4 Projects` across all 24 runs to confirm the untouched ~400 ms `observe_dom_click` floor (`~1.2 s`/take) and bound any future Rust-side Option B opportunity separately from Footwork Python.
- **Quiet-gate effectiveness & order drift:** Report pre-run host and guest wait counts, durations, `load1`/`load5`, and `wake_late_p95_ms`, plus run-index `01..24` residual correlation.

## Measurement lock

*To be amended and committed before Run 01 of the 24 measured runs, after Workstream B (`linux_scene_session.py`) and v2 mode wiring (`capture_pflow_*`, `capture_pmixed_*`) land on `feat/persistent-pacing-v2` and all setup/tamper controls pass.* The amendment must record:

- Exact frozen Git SHA on `feat/persistent-pacing-v2` containing guest motion/CPU stabilization, `linux_scene_session.py`, opt-in `fast_pacing()` + scoped `typing_cadence("natural")`, `scripts/linux/v2_schedule.py`, and `--wait-quiet-only` / `--wait-quiet`.
- Confirmation of setup runs, pixel-ROI verification, and DemoGeek 8-member + 9/9 tamper/edit control SHAs (all setup runs excluded from the 24 measured runs).
- SHA-256 digests of the Ubuntu 24.04.5 ARM64 base image, Chromium `160.0.8195.19`, pinned ARM64 `edge1` CUA wheel (confirming Option A unchanged), `capture-helper`, `capture-mcp`, and DemoGeek operator reader revision.
- Confirmation of host-side and guest-side quiet-gate arguments (`--wait-quiet-max-load1 12.0 --wait-quiet-load5-nonrising`, guest `--wait-quiet-max-wake-p95-ms 1.0`, timeout `120 s`) and guest resource pinning (CPUs `2–5`, `4 GiB` RAM, `1 GiB` `/dev/shm`, no mounts, no network).

### Measurement lock amendment · 2026-12-15 19:29

Freeze code commit `cba9e01c5238c44f6ce204f4ba029b4c7c2bf693` on `feat/persistent-pacing-v2` (and this lock commit as the archived `REV` passed to `portable_pressure.py`, containing docs/notebook only on top of `cba9e01c`). All H1, H2, H3 thresholds and absolute 8/8 gates above remain strictly unchanged. Run the exact 24-run sequence printed by `scripts/linux/v2_schedule.py` sequentially inside isolated container `45c6f03b8252eb85fa472fd28442dd33d226c2f46f5ef3498c851254a68b3ebd` (fixed logical CPUs `2–5`, `4 GiB` RAM/swap, `1 GiB` `/dev/shm`, `512` pids, `no-new-privileges`, `0` mounts, `0` networks, `privileged=false`), with zero concurrent study builds or movie decoding during capture and zero replacement of any started attempt.

- Ubuntu 24.04.5 ARM64 base image sha256 `562111b88caa79c71391c0c4d3c2114a7d5c35915c20561fd893cb1e07929e6b`
- Chromium `160.0.8195.19` sha256 `efca349dce367922c6f7c5542ceac52f0af9325f1531988e4c26706a954d37b6`
- Pinned ARM64 `edge1` CUA wheel sha256 `5f4b6b5f86fa1c06c842e7e0b8ff27a305dd4f33524edfbc03ae682fe565a27c` (Option A unchanged)
- `capture-helper` sha256 `75d6de42e8c009a0db3b115661462ac9f826c14146326715d2d25f0b77267b83`
- `capture-mcp` sha256 `119a179d9d3a913decafd649c665d196a912fb8cf44dfca88b629401c3a5356f`
- DemoGeek verifier (`footwork-capture` + `demogeek_app` reopen test) built at `7b9a7d29eafa660847ea64dde51f7b42b863c3be` (with pinned host `ffmpeg` `ef4543b615c47e0866841f5bb811e999049fdf4961d8425ff787583e8021022f` and `ffprobe` `b2d043190a3333f329843faade8a2e055b073969f25574501da481d856be88b8`)

**Unscored Phase 5A setup probes & idle-guest gate calibration (all 3 excluded from the 24 scored runs):** Three Folio setup probes (`setup-01` `capture_flow_folio`, `setup-02` `capture_pflow_folio`, `setup-03` `capture_pmixed_folio` at `cba9e01c`) completed 9/9 actions + 1 save, reconciled via `portable_proof --gaps`, reopened in DemoGeek (8/8 members), and rejected 9/9 tamper/edit controls. On an idle ARM64 Docker Desktop LinuxKit guest (`loadavg = 0.09, 0.06, 0.03`), hypervisor timer coalescing causes `measure_wake_lateness_ms()` (`8 ms` sleep) to report `3.3–4.1 ms` (dropping to `0.38–0.41 ms` during active capture), so `--wait-quiet-max-wake-p95-ms 1.0` timed out before `Popen`. Accordingly, the pre-run quiet-host gate is calibrated before Run 01 to:
- Host-side (before `docker exec`): `portable_pressure.py --wait-quiet-only --wait-quiet-max-load1 12.0 --wait-quiet-load5-nonrising --wait-quiet-timeout-s 300`
- Guest-side (before `Popen`): `portable_pressure.py --wait-quiet --wait-quiet-max-load1 12.0 --wait-quiet-max-wake-p95-ms 8.0 --wait-quiet-timeout-s 120`

## Result

[Measurements and comparison](../../results/film-visible-pacing-v2-20261215/report.md) cover all 24 scheduled first attempts at lock commit `1f007e40` (code commit `cba9e01c`), scored deterministically by `evals/film_take/v2_analysis.py` ([summary](../../results/film-visible-pacing-v2-20261215/summary.json)). Twenty-three completed (all 23 reopened in DemoGeek with 8/8 bundle members and 9/9 tamper/edit rejections), 20 passed every assessed motion and capture gate, and **zero `playback_stall`s** occurred (vs 3/40 in v1). Under the preregistered gates, **no candidate qualified (`selected_arm = "flow"`, `adopted = false`)**: baseline `flow` passed 8/8 poster `G2`/`G3` gates (`p99` max `11.81 ms`) but missed capture `G8` on Run 15 (`flow_folio`) during a mid-run shared-host load spike (`9.26 -> 16.88`), and Run 16 (`pmixed_harbor`, `11.88 -> 15.19`) aborted with `recording_interrupted`.

- **`pflow`** passed **8/8** completion, motion (`G1–G4`, `G5, G7–G9`; `p99` `8.92–13.49 ms`), DemoGeek reopen, and tamper gates, cutting `python + desktop` CPU by **55.4%** (`0.446×` of concurrent `flow`, `0.510×` of v1 Run 25 `flow`), cutting pooled `focus_to_first_text` to **`0.511×`** of `flow` (`7/8` paired wins: `3/4` Harbor, `4/4` Folio) and pooled full take to **`0.677×`** (`25.501 -> 17.262 s`). It cleared every threshold on Folio (`first = 0.393×`, `take = 0.560×`) but missed Harbor per-layout thresholds (`first = 0.662× > 0.60×`, `take = 0.835× > 0.75×`) under mid-run host load on Runs 12 and 14.
- **`pmixed`** displayed visible intermediate partial words on **14/14** completed fields (`3–9` frames, exact `[2, 2]` bursts), cut inter-burst `send_separation_ms` by **63.1%** from v1's `513 ms` mean to **`162.87 ms` median / `189.36 ms` mean** (`127–135 ms` on quiet runs, `dispatch.scene` down **95.2%** from `292 -> 9.30 ms` median), and kept movement posting at `1.000×` of `pflow`, but suffered `recording_interrupted` (Run 16) and two `G2`/`G3` misses (Runs 3 and 11).
- The untouched Option A `cua-driver` `observe_dom_click` floor remained constant across all three arms (`dispatch.click` mean `1,394.6 / 1,414.7 / 1,471.3 ms` per take). Retain `flow` as baseline per the preregistered decision rule.
