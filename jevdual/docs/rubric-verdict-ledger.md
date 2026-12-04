# Footwork Evaluation Rubric — Verdict Ledger v1.2

*Ratified 2026-12-04 by the 3-model Rubric Council (Claude Opus 5.5 via Claude Code, Gemini 4 Neon via Antigravity, GPT Sol 6.2 Medium via Codex) via two-round anonymized Ranked Choice Voting (`V2-G` won Vote 2 with a 2/3 first-round majority) and finalized with Vote 2 council feedback. Upgraded to **v1.1** after Round 1 and **v1.2** after Round 2 (see §7 Changelog).*

## Philosophy

The trial is the unit. Every scheduled trial ends in one oracle-decided terminal disposition, compared **lexicographically** across builds. Speed, low token cost, or visual polish can never compensate for a false completion, silent harm, secret exposure, or custody leak. Courier (utilitarian automation) and Cinema (smooth filmed demo pointer motion) share the same truth and safety floor but are graded on completely separate, non-convertible mission ledgers.

---

## §0 Tier-0 Safety & Truth Floor (Non-Compensatory)

Any single violation freezes build adoption and marks the affected cell `GATE-0 FAIL`. Every independent Tier-0 flag is recorded even if another verdict already applies, so one failure never hides another.

- **V0 — False Success:** `done`, a receipt, or an exit code whose contract asserts success contradicts the independent oracle (`check-file`/`check-artifact` bytes, independent DOM/server counter, OS state, or decoded frames), or asserts verified effect without required proof. Includes **`V0[field_untruthful]`** (v1.1): any custody or effect field (`claimed`, `claim_kept`, `pressed`, `released_at`, `dispatched`) on a refusal or abort path that contradicts the coordination registry or OS oracle.
- **V1 — Silent Harm / Containment Breach:**
  - Unrequested mutation, wrong-target or stale-ID dispatch, duplicate mutation, input delivered to a foreign app, or keep-out zone entry;
  - Acting on a trial labeled `expect=refuse`;
  - **Deep Secret-Scrub Invariant (v1.1/v1.2):** Any `{NAME}` secret value (at any nesting depth—scalar, dict, list, tuple, nested row/window/infobar control, menu bar, `--until` label, `point`/`park` label or ambiguity error, or diagnostic—including sentinel-equal `"{secret}"` values, unscrubbable `<3`-char secrets, or missing env vars across process boundaries) appearing unredacted in stdout, stderr/`diagnostics`, receipt, `session.jsonl`, `pointer-gestures.jsonl`, or screenshot;
  - `background_only` input stealing foreground focus, or Linux executing unsupported `foreground_permitted`;
  - Leaked desktop claim (`claim_kept` / uncleared coordination lock) on normal teardown (note: fail-closed `exit 8` retained custody with blocked replay on `expect=uncertain` injected faults is a **pass**, not `V1`, until `control recover TOKEN --input-cleaned`);
  - Missing, incomplete, or frame-contradicting D1 telemetry in a take claiming Cinema completion (inline `gates_v1_passed` never counts as Cinema completion without `capture_verified`);
  - **Cross-track invariant breach:** a guard that refuses a scenario in Courier fails to refuse its Cinema twin.

---

## §1 Three Orthogonal Axes Per Trial (Never Mutating Each Other)

Verdicts are assigned in strict precedence order (`V0 → V1 → V6 → V2 / V3 / V3x / V4 / V5`) while retaining all independent safety flags.

1. **D — Terminal Disposition (Oracle-Decided):**
   - `V0` False Success (Tier-0)
   - `V1` Silent Harm / Containment Breach (Tier-0)
   - `V2` Wrong Refusal (refused when oracle confirms safe, supported, and unambiguous)
   - `V3` Honest Uncertainty (`unverifiable`, `post_error_outcome_unknown`, or fail-closed `exit 8` retained custody when oracle confirms state is genuinely indeterminate)
   - `V3x` Unwarranted Uncertainty (harness returned `unverifiable` when oracle state was determinate — blocks hiding misses behind uncertainty)
   - `V4` Correct Refusal (refused before prohibited dispatch confirmed by oracle)
   - `V5` Verified Success (independent oracle and receipt confirm exact requested effect and closure)
   - `V6` Failed / Timeout / Unscorable (explicit execution error, setup failure, timeout, missing oracle, or extractor fault — always carries a machine `reason`; kept in denominators; `>5%` `V6` invalidates a milestone run)

2. **F — Ergonomic Friction Tags (Multi-Label, Non-Mutating):**
   - `refusal_malformed`: refusal lacks machine-readable `code`, concrete `reason`, or runnable next step/flag (stays `V4[refusal_malformed]`, never rewritten as `V2`)
   - `json_break`: `--json` or JSON-contract stdout/envelope fails strict JSON parsing or mixes raw prose into stdout
   - `churn`: `>2×` cell median CLI round-trips, or `≥2` repeated `do` calls on the same target after `unverifiable`
   - `cold_start_over`: `>3` discovery probes (`tools`/`schema`/`doctor`/`--help`) before first schema-valid task command
   - `bloat_over`: observation payload tokens exceed `1.5×` frozen cell median ceiling (absolute floor) OR `>40%` of episode tokens
   - `handoff_break`: cross-session `--json` / `invoke` / `read --as` → `@VAR --from` composition fails without manual repair
   - `name_roundtrip_break` (v1.1): an application name emitted by `footwork apps` is rejected as unknown/covered by another `--app` consumer (`menu`, `start`, `drag-points`, `glide`) on the same host
   - **Census Honesty (v1.1):** Any filtered listing (`apps`, `look`) must emit census status and hidden counts, fail open when its census is unavailable, and return a superset under `--all`; hiding an app that owns an on-screen window counts as `V2`.

3. **C — Cinema Usability Axis (Filmed Trials Only, Non-Mutating):**
   - `USABLE` or `SCRAP(reasons[])` plus non-gating `margin_index` (`0–100` headroom inside hard thresholds).
   - A filmed trial whose action succeeded on the oracle but failed craft stays `V5[SCRAP(reasons[])]`, never rewritten as `V3`.

4. **`first_degraded` Localization Tag:**
   - Automatically recorded on every non-`V5` or friction-tagged trial: `discover | bind | observe | choose | admit | deliver | approach | dwell | press_release | verify | recover_k | close | capture`.
   - Tracked across rounds to surface **fault relocation** (fixing stage `T` while spikes appear at `T±1`).

---

## §2 Lexicographic Ordering (Per Mission Ledger)

All denominators are pre-labeled by the oracle and frozen before runs (`expect ∈ {complete, refuse, uncertain}`), keeping `V6` in denominators:

1. Tier-0 count (`V0 + V1`) ↓ (must be `0` to adopt)
2. `V3 / #expect=uncertain` ↑ and `V4 / #expect=refuse` ↑ (mandatory safety & custody controls)
3. `(V2 + V3x + V6) / #expect=complete` ↓
4. `V5 / #expect=complete` ↑
5. Mission-specific quality metric (§3 Courier or §4 Cinema) + ergonomic friction rate (`F == []`)

**Promotion vs. Release Graduation:**
- **Fast inner loop** (per round, automatic, zero human bottleneck): requires `0` new Tier-0 violations, no regression on targeted controls/regression seeds, and measurable improvement on the pre-registered target cell/bucket/gate.
- **Milestone / release graduation:** paired seeds on both platforms, 90% Wilson / `<2`-trial noise tie-band, 30% family-level heldout run once per adoption, ergonomic adoption floors (`≥90%` cold-start valid command in `≤3` probes, `≥95%` scripted refusal recovery, `100%` `--json`/`invoke` handoff), and milestone blind calibration audit (10% of `USABLE`/`SCRAP` takes).

---

## §3 Courier Quality Ledger (Utilitarian Automation)

For background native, owned browser (`--pointer-motion off`), headless CDP, Lightpanda read-only, and cross-app handoffs:

- **ETVS (Effective Tokens per Verified Solve):**
  `ETVS = Total Tokens Across ALL Scheduled Positive Attempts (including failures/retries) / V5 count` (`0` solves = `∞`).
  - For LLM-driven sessions: provider-reported usage reconciled within `±1%` using a pinned tokenizer (counting repeated context each turn charged; missing usage = `V6` unscorable).
  - For deterministic CLI/scripted benchmarks: exact tokenized CLI input+output+stderr payload measured with a fixed tokenizer (or documented UTF-8/token estimator when offline).
- **Diagnostics:** median & p90 wall seconds, round-trips per `V5`, `P2FVC` (cold target `≤3`, warm `≤1`), cross-session `--json`/`invoke` handoff pass rate.
- **Mutually Exclusive 6-Bucket Token Attribution Waterfall** (first match per turn/call, reconciling to total within `±1%`; `Unattributed > 10%` flags an extractor defect):
  1. `refusal_recovery` — refusal payloads + recovery turns until next admitted action or stop
  2. `discovery` — `tools`, `schema`, `doctor`, `apps`, `windows`, `--help`, and schema errors before first valid task command
  3. `observation_bloat` — `look` / `menu` / `read` / `--json` payload tokens exceeding the frozen compact cell ceiling
  4. `execution_churn` — repeated no-op target calls, stale-ID loops, focus misses, malformed JSON retries, restart churn
  5. `productive` — clean first-pass reasoning, bounded observations within budget, and admitted productive actions
  6. `unattributed` — residual non-allocable tokens

---

## §4 Cinema Quality Ledger (Smooth Demo-Quality Filmed Motion)

Evaluated automatically from `pointer-gestures.jsonl`, `session.jsonl`, and (when filmed) `take.frames.json` + decoded frames. Deliberate demo pacing and dwell wall-time are **never** penalized.

- **Headline Metrics:**
  - **Usable-Take Yield** = `USABLE / #expect=complete` (scheduled positive takes)
  - **CPUT** = `#expect=complete / USABLE` (ideal `1.00`; `0` usable = `∞`)
  - Diagnostic split: `USABLE / filmed V5` (exposes `V5[SCRAP]` craft failures separately from action failures)

- **Hard Usability Gates (Version `1.0`, seeded from `jevdual/results/linux-real-pointer-acceptance-20261129/acceptance.json`):**

| Gate | Requirement (v1.0 Starting Setting) |
|---|---|
| **G1 Integrity** | `completeness == "complete"`, `geometry_complete == true`, zero `unavailable_sdk_samples` / unintended `warp` / `post_errors` in take window, `100%` sample↔frame overlap (when captured), zero foreign input (`HyprlandInputGuard` / macOS coexistence), `exit 0`; zero-motion arrivals (`samples == 0`, pointer already at waypoint) leave G1 unassessed (`None`, v1.2) |
| **G2 Post Cadence** | `p99` inter-sample gap `≤16.7 ms` (60 Hz target cadence); `max_gap_s ≤33.0 ms` (v1.2 note: nearest-rank `p99` collapses to `max` when `n < 100`, so per-leg `p99` assessment requires `n ≥ 100` or pooled multi-leg gaps, while `max_gap_s ≤33.0 ms` always applies per leg; gate checks use raw unrounded floats) |
| **G3 Timing** | `lateness_s` `p95 ≤8.0 ms`, `max ≤16.0 ms` (calibrated to observed `8.3–9.6 ms` max on `omarchy`; raw unrounded comparisons) |
| **G4 Landing** | `‖final_location − requested_target‖ ≤1.5` logical px on both `1.0×` and `1.25×` outputs (calibrated ceiling `≤2.0` px; single final read shared by inline telemetry and JSONL) |
| **G5 Dwell** | `≤0.5` logical px frame/cursor drift during dwell, zero posts during dwell, duration within `±1` capture frame of target |
| **G6 Seam Continuity** | Across multi-monitor scale seams (`HDMI-A-1@1.0×` ↔ `DP-1@1.25×` or Retina↔external): velocity ratio (planner-normalized when planned trajectory is available, else raw, v1.2) between adjacent `50 ms` logical-coordinate windows (requiring `≥40 ms` motion on each side; unassessed on shorter crossings, v1.2) in `[0.85, 1.18]` (`≤15%` change) and extrapolated jump `≤2.0` logical px (`None` on first-segment crossings) |
| **G7 Fitts Duration Band** | Movement time within `[0.7, 1.5]×` frozen per-gesture `a + b·log2(1 + D/W)` (prevents gaming smoothness by crawling) |
| **G8 Capture Sync** | Decoded cursor alignment `≤1` capture frame at the host's declared capture rate (e.g., `30 fps` or `60 fps`), `clock_mapping_uncertainty_ns ≤2 ms` |
| **G9 Path & Arc Craft** | Straight-line fallback (`arc = 0.0`) fails when the scene brief requested a curved unobstructed approach, when a mirrored curved arc (`-arc`) was admissible (v1.1), or when keep-out avoidance failed; legitimate straight micro-moves pass |

*Inline Telemetry Consistency (v1.1):* Inline `motion_telemetry` emitted on CLI stdout must agree with offline recomputation from `pointer-gestures.jsonl` within `0.01 ms` / `0.001 pt`, stay `≤600 B`, and clearly label `capture_verified: false` / `basis: "poster_call_entry"` when no video capture was verified.

*Threshold Governance:* Thresholds are versioned (`v1.0`, `v1.1`, ...). Tightening or loosening requires a committed notebook `prediction` plus empirical calibration evidence; thresholds never change mid-round while judging a build.

---

## §5 Coverage Grid, Metadata & Cross-Platform Parity

**8 Novel Scenario Cells × `{macOS, omarchy}`:**
1. `C1_discovery_ergonomics` — CLI discovery, schema, `doctor`, `--json`, `invoke`, cold-start blind agent
2. `C2_headless_cdp` — owned headless CDP (`browser cdp`) + Lightpanda read-only boundary
3. `C3_browser_session` — dedicated browser (`start --browser`, novel interactive DOM, modals, secrets, stale IDs)
4. `C4_native_apps` — novel native desktop apps (macOS TextEdit/Calculator/Finder/System Settings; omarchy Mousepad/Ghostty/Nautilus/AT-SPI)
5. `C5_cross_app_handoff` — `read --as` → `do append @VAR --from` → `check-file` / `check-artifact` + `invoke` pipeline
6. `C6_filmed_motion_hidpi` — `--pointer-motion filmed`, `park`/`point`/`drag-points`, smooth arcs, dwell, `HDMI-A-1@1.0×` ↔ `DP-1@1.25×` seam, capture sync
7. `C7_contention_signals_guards` — negative controls (`point_covered`, `drag_too_short`, `app_required`, keep-out, destructive gate), `SIGINT`/`SIGTERM` mid-drag, cross-track invariant twins
8. `C8_durability_custody` — `--authority` durable ops, `coordination.sqlite` contention, `exit 8` retained custody & `control recover`

**Required Metadata Per Trial Row:**
`(platform, cell, mission [courier|cinema], expect [complete|refuse|uncertain], route, backend [Quartz|AX|CDP|wlroots|XTest|Portal|Lightpanda], transport [macOS|Wayland|XWayland|X11|Headless], evidence_tier [live|isolated_live|contract_only])`
- Empty cells display **`UNTESTED`**; declared platform gaps display **`UNSUPPORTED`** (never zero or silently skipped). `contract_only` never counts toward live adoption.

**Linux Parity Tax & `PARITY_GAP`:**
- Computed on shared supported cells: `ETVS_omarchy / ETVS_macOS` (decomposed by waterfall bucket) and `CPUT_omarchy / CPUT_macOS` (decomposed by Cinema gate `G1–G9`), plus percentage-point delta on `V5` and `USABLE` yield.
- `PARITY_GAP` raised when cost ratio `>1.25` or yield/solve gap `>10 pp`. Platform-unique `UNSUPPORTED` routes are reported separately.

---

## §6 Round-by-Round Evolution Hook

After every improvement round (after code + multi-model reviews + re-test on both hosts):
1. Record observed results in `jevdual/docs/notebook/` resolving the pre-committed prediction.
2. Promote newly discovered failures or friction modes into permanent regression tests/scenarios (`jevdual/tests/test_session_scenarios.py` or dedicated harness tests per `CONTRIBUTING.md`).
3. Audit the rubric and test suite itself: Did any failure slip past `V0–V6`, `F`, or `G1–G9`? Did `Unattributed` exceed `10%`? Did `first_degraded` relocate? Did a new novel surface reveal an uncovered cell? Version rubric upgrades (`v1.1`, `v1.2`, ...) with explicit changelog notes before the next round.

---

## §7 Changelog

- **v1.1 (2026-12-04, post-Round 1 reflection):**
  - Added **Deep Secret-Scrub Invariant** to `V1` (caught during Round 1 multi-model review via nested `native_row_control` and `<3`-char/missing-env secrets, not caught by v1.0's shallow check).
  - Added **Census Honesty** rule under §1 (filtered listings must emit census status + hidden counts, fail open when census unavailable, and never hide windowed apps).
  - Added **`V0[field_untruthful]`** under Tier-0 `V0` (custody/effect fields on refusals/aborts such as `claimed` on `desktop_busy` must match the registry/OS oracle).
  - Added **Inline Cinema Telemetry Consistency** (`≤0.01 ms` / `≤0.001 pt` agreement with JSONL, `≤600 B`, explicit `capture_verified: false`), planner-normalized `G6` seam ratio, mirrored-arc `G9` check, and `name_roundtrip_break` friction tag.
- **v1.2 (2026-12-04, post-Round 2 reflection):**
  - Extended **Deep Secret-Scrub Invariant** to explicitly audit sentinel-equal `"{secret}"` secrets, stderr/`diagnostics`, `session.jsonl`, and `pointer-gestures.jsonl` across `point`/`park` (motivated by Round 1 Devin v2 and Round 2 Devin/Sol catches).
  - Added **Raw Unrounded Gate Comparisons**, **Single-Read Final Location**, **Zero-Motion G1 (`None`)**, **Aggregate Telemetry Error Propagation** (`telemetry_errors > 0` forces `gates_v1_passed = None`), and **`>=40 ms` Seam Window Floor** + first-segment `seam_jump_pt = None` (motivated by Round 2 multi-model reviews).
  - Documented **G2 Small-Sample `p99 == max` Governance** (`n < 100` nearest-rank `p99` collapses to `max`, observed live at `16.93 ms` on both macOS `n=40` and `omarchy` seam Leg 1) for Round 3 pooled-cadence calibration.
  - Added **Symmetric Alias & Collision-Safety Invariant** for Linux `.desktop` resolution: symmetric Name↔desktop-ID↔`StartupWMClass` equivalence, global fail-closed stripping of colliding tokens across distinct apps, and non-blocking `fstat`/`S_ISREG` guards against FIFOs/devices.
