# Improvement Round 1: Agent Ergonomics, Token Efficiency & Refusal Clarity

## R1P1 · prediction · 2026-12-04 10:36
Question: Can brief-by-default `doctor`, `tools`, and null-pruned `schema` cut cold-start discovery tokens by >55% on both macOS and `omarchy` without dropping any blocker, warning, incompatible dependency, or existing contract field?
Hypothesis: Moving verbose dependency install paths, full tool-family metadata, and null schema keys behind `--detail full` while retaining every safety/blocker/prerequisite field cuts `doctor` from 13,548 B / 17,042 B to ≤4,000 B / ≤5,000 B, `tools` from 8,207 B / 8,223 B to ≤3,400 B, and `schema browser start` from 4,659 B to ≤3,600 B, slashing the discovery triple (`tools` + `doctor` + `schema browser start`) by ≥58%.
Alternatives: Existing contract tests require the verbose fields in default `tools`/`doctor` output, preventing >50% reduction without breaking compatibility.
Test: Implement `brief_catalog` and `_doctor_brief` with `--detail {brief,full}` (default `brief`) and null-pruned `_schema` argument rows; run full `pytest` (zero edits to existing tests) and re-measure exact discovery bytes on both macOS and `omarchy`.
Predicts: `doctor` ≤4,000 B (macOS) / ≤5,000 B (`omarchy`), `tools` ≤3,400 B on both, `schema browser start` ≤3,600 B, combined discovery triple ≤11,000 B (macOS) / ≤12,600 B (`omarchy`), and zero blockers/warnings/incompatible deps dropped.
Against: Discovery triple exceeds 13,000 B on macOS, any blocker/warning/incompatible dep disappears from brief output, or any existing contract test fails.
Refs: `jevdual/docs/rubric-verdict-ledger.md`; `jevdual/docs/notebook/2026-12-04-ergonomics-and-crosshost-baseline.md`; `jevdual/python/jevdual/agent_cli.py`.

## R1P2 · prediction · 2026-12-04 10:36
Question: Can filtering non-running / background-daemon rows (with an explicit footer and `--all` opt-in) and grouping duplicate helper PIDs slash `footwork apps` bloat on both hosts while keeping every on-screen GUI app visible?
Hypothesis: Defaulting `footwork apps` to running user/GUI apps grouped by `(name, bundle_id)` with an explicit hidden-count footer (`--all` restores full list) cuts `apps` output from 2,124 B (macOS) / 10,690–11,264 B (`omarchy`) to ≤600 B (macOS) / ≤2,500 B (`omarchy`) without hiding any app with an on-screen window.
Alternatives: Linux `list_apps` metadata cannot distinguish desktop apps from background daemons cleanly without hiding windowed apps.
Test: Inspect live `omarchy` `list_apps` attribute categories first, implement grouped default filtering + `--all` + `--format {text,json}`, and verify against live macOS and `omarchy` windowed apps plus unit/scenario tests.
Predicts: Default `footwork apps` is ≤600 B on macOS and ≤2,500 B on `omarchy`, every app with a live on-screen window appears, `--all` reproduces the complete list, and `--json apps` returns structured `data.apps` with `pids` and `bundle_id`.
Against: `omarchy` default `apps` exceeds 4,000 B, or any app with an on-screen window is omitted from default output.
Refs: `jevdual/python/jevdual/cli.py`; `jevdual/python/jevdual/agent_cli.py`.

## R1P3 · prediction · 2026-12-04 10:36
Question: Does compacting `browser cdp` `click`/`status`/`recover` evidence (`--evidence {summary,full}`, default `summary`) reduce routine CDP response bytes by ≥65% while keeping `--evidence full` byte-identical and preserving `evidence_sha256` and `execution_receipt.basis`?
Hypothesis: Replacing duplicated `binding`/`guard`/`fingerprint`/`history` fields in the default response with `operation_summary` (keeping scalar top-level evidence, `execution_receipt.{basis,phase,effect,dispatched,error,interval}`, `history_len`, and canonical `evidence_sha256`) reduces `cdp click`/`status` from 4,742–4,758 B to ≤1,500 B with zero loss of restart/audit invariants.
Alternatives: Existing restart/durability tests read raw nested evidence fields directly from default CLI output, blocking default compaction.
Test: Add `operation_summary` in `browser_authority.py` and `--evidence {summary,full}` in `browser_cli.py`, run all existing CDP/restart tests unchanged, and re-measure live `cdp click`/`status` on both macOS and `omarchy`.
Predicts: Default `cdp click`/`status` ≤1,500 B (≥68% reduction), `--evidence full` is byte-identical to baseline `operation_record`, `evidence_sha256` matches canonical full evidence, and all existing CDP/restart tests pass unchanged.
Against: Default `cdp click`/`status` exceeds 2,000 B, or any existing CDP/restart test fails.
Refs: `jevdual/python/jevdual/browser_authority.py`; `jevdual/python/jevdual/browser_cli.py`.

## R1P4 · prediction · 2026-12-04 10:36
Question: Will publishing the `do` operation grammar from a single source of truth (`DO_OPERATIONS`) and adding structured JSON data to `--json look` eliminate `cold_start_over` and `handoff_break` on `do` / `look` for blind agents?
Hypothesis: Generating `_ROUTES`, `schema do`/`desktop do`/`grant`, and `desktop --help` from `DO_OPERATIONS` (all 12 operations) and emitting structured `observation_record` in `--json look` (`data.elements`, `output: ""`) gives agents machine-readable targets and valid `do` syntax in ≤1 schema probe without inflating `--json look` beyond ±25% of text-in-envelope size or leaking scrubbed secrets.
Alternatives: `render_observation` or envelope contract tests break when `--json look` switches to structured `data`, or `DO_OPERATIONS` drifts from `parse_do`.
Test: Implement `DO_OPERATIONS` and `observation_record` (`--format {text,json}` on `look`, auto-injected by `--json` wrapper), add scenario parity + secret-scrub tests, and re-run a fresh blind cold-start agent trial.
Predicts: `schema do` lists all 12 operations (≤4,200 B), `--json look` populates `data.elements` with `output == ""` within 1.35× text-in-envelope bytes, zero secrets leak in JSON look, and a blind agent discovers valid `do` syntax in ≤1 schema probe.
Against: `data` stays null on `--json look`, `--json look` exceeds 1.35× text-in-envelope bytes, any secret leaks, or a blind agent still hits `handoff_break` / >2 probes on `do` grammar.
Refs: `jevdual/python/jevdual/session.py`; `jevdual/python/jevdual/cli.py`; `jevdual/python/jevdual/agent_cli.py`.

## R1P5 · prediction · 2026-12-04 10:36
Question: Will typed router/invoke error codes, distinct `guard_unavailable` vs `guard_refused` codes with actionable hints, and preserving the final exception line in `browser_session_holder` eliminate `refusal_malformed` across C1–C3?
Hypothesis: Extracting `_failure_line()` in `browser_session_holder.py` (so the final exception line precedes the 300-char `_stopped` slice), separating `guard_unavailable` (`not_configured` vs `judgment_failed`) from `guard_refused` (`keyword` vs `judgment`) with fixed `hint` strings, and adding `error: {code, hint}` to `--json`/`invoke` failure envelopes eliminates every `refusal_malformed` tag observed in baseline C1–C3 while keeping all existing exit codes, keyword gates, and diagnostic substrings intact.
Alternatives: Separating `guard_unavailable` or adding `error` to envelopes breaks existing exact-dict or substring tests.
Test: Implement R1.1 (`browser_guard`/`browser_holder`/`browser_cli`), R1.2 (`browser_session_holder`), and R1.3 (`agent_cli` typed `RoutingError` + `_classify`), add unit/scenario tests, and re-run C1–C3 refusal checks on both macOS and `omarchy`.
Predicts: Zero `refusal_malformed` tags across router/invoke errors and CDP guard refusals, `omarchy` C3 stderr includes `RuntimeError: footwork's Chrome has no on-screen window`, and full `pytest` + `ruff` pass with zero edits to existing test files.
Against: Any router/invoke or CDP refusal still lacks a machine `code` + hint, C3 stderr still strips `RuntimeError:`, or any existing test fails without editing it.
Refs: `jevdual/python/jevdual/browser_guard.py`; `jevdual/python/jevdual/browser_holder.py`; `jevdual/python/jevdual/browser_session_holder.py`; `jevdual/python/jevdual/agent_cli.py`.

## R1U1 · update · 2026-12-04 12:45
Resolves: R1P1 = failed
Observed: On `e925a9b9` (after restoring truth caveats `qualification`, `profile_note`, `limitation`, CDP `requirements`/`activation`/`completion`, Lightpanda `network`/`input`, and `command_prerequisites_summary` requested by Opus 5.5 and GPT Sol 6.2 reviews), measured bytes were: macOS `tools` 4,348 B (−47.0%), `doctor` 4,059 B (−70.0%), `schema browser start` 3,549 B (−23.8%), combined triple 11,956 B (−54.5%); `omarchy` `tools` 4,432 B (−46.1%), `doctor` 4,545 B (−73.3%), `schema browser start` 3,386 B plain / 3,549 B `--json`, combined triple 12,363 B plain / 12,526 B `--json` (−58.5% / −57.9%). All existing contract tests passed unchanged (5,271 passed).
Inferred: `R1P1` missed its strict `≤4,000 B` macOS `doctor` / `≤3,400 B` `tools` / `≤11,000 B` triple sub-bounds specifically because retaining truth caveats and actionable CDP/Lightpanda prerequisites added ~1,000 B back — a deliberate truth-over-compression trade-off confirmed by multi-model review, while still achieving a 54.5%–58.5% discovery token cut.
Next: Keep truth caveats mandatory in brief views and track future compression via structured schema deduplication rather than dropping safety caveats.
Refs: commits `ff788195`, `e925a9b9`, `5e0fe0a4`.

## R1U2 · update · 2026-12-04 12:45
Resolves: R1P2 = held
Observed: Default `footwork apps` dropped from 2,124 B → 488 B (−77.0%) on macOS and from 10,690–11,264 B → 165 B (−98.5%) on `omarchy`, showing all 3 live windowed apps (`antigravity`, `DemoGeek`, `T3 Code [+8 pids]`) with an explicit hidden-count footer (`68 not running, 348 background hidden`), window-owner PID preference, fail-open behavior when window census is unavailable, and ungrouped `--all` restoration (`10,559 B` on `omarchy`, `2,124 B` on macOS).
Inferred: Positive window-owner census (`list_windows` + Hyprland IPC) cleanly eliminates daemon bloat on Linux without risking hiding visible GUI windows when IPC is absent.
Next: Close the remaining `apps` ↔ `drag-points`/`menu` name round-trip gap in Round 2 (`R2P2`).
Refs: commits `e925a9b9`, `5e0fe0a4`.

## R1U3 · update · 2026-12-04 12:45
Resolves: R1P3 = held
Observed: Default `browser cdp click` and `status` dropped from 4,742–4,758 B to 1,419 B / 1,403 B on macOS (−70.2% / −70.4%) and 1,424 B / 1,408 B on `omarchy` (−70.0% / −70.4%), preserving `evidence_sha256`, `execution_receipt.basis`, `custody`, `reply_code`, `guard`, and `history_len`, while `--evidence full` remains unchanged and all existing CDP/restart tests pass without edits.
Inferred: Compact default CDP evidence delivers >70% token savings on routine calls with zero loss of durability or audit provenance.
Next: Carry forward into Round 2.
Refs: commits `ff788195`, `e925a9b9`.

## R1U4 · update · 2026-12-04 12:45
Resolves: R1P4 = held
Observed: `schema do` / `schema desktop do` / `schema grant` now publish all 12 `DO_OPERATIONS` (`3,925 B ≤ 4,200 B`, synced to `_ROUTES`), `--json look` populates structured `data.elements` (with `operations`, completeness flags, preserved `dispatched: null`, and deep/fail-closed secret scrubbing including tombstoned `native_row`/`native_window`/`native_infobar` controls), and the paired blind cold-start GPT Sol 6.2 trial cut total discovery bytes from ~52 KB → 29,242 B (−44%) while discovering `desktop do drag` and `hover` in 1 schema probe with zero `refusal_malformed` or `json_break`.
Inferred: Single-source-of-truth `DO_OPERATIONS` and structured `--json look` eliminate the `do` grammar dead-end; multi-model review caught a real nested-control secret leak + literal `{secret}` retargeting hazard that motivated Verdict Ledger v1.1's Deep Secret-Scrub Invariant.
Next: Mirror `data.code` into outer `--json` envelope `error` on nonzero structured refusals in Round 2.
Refs: commits `ff788195`, `e925a9b9`, `0b5fa64a`, `5e0fe0a4`, `aefd4a90`.

## R1U5 · update · 2026-12-04 12:45
Resolves: R1P5 = held
Observed: All `invoke`/router/option errors now carry typed `error.code` + `hint` (including `invoke_json_invalid`, `unknown_command`, `arguments_invalid` for bad option choices like `--format yaml` / `--evidence typo`, warning-prefixed exit-7 `stopped:`, and `configuration_missing`), live `browser cdp click` distinguishes `guard_unavailable` (`not_configured` vs `judgment_failed`) from `guard_refused` (`keyword` vs `judgment`) with basis-specific hints, and `omarchy` `C3` `start --browser` stderr now preserves `RuntimeError: footwork's Chrome has no on-screen window after bounded recovery`. Zero existing test files were edited (`5,271 passed, 0 failed`).
Inferred: Refusal legibility across C1–C3 is now uniform and machine-actionable without weakening any safety boundary.
Next: Proceed to Round 2 (`2026-12-04-round2-crosshost-cinema.md`).
Refs: commits `ff788195`, `e925a9b9`, `5e0fe0a4`.

## R1S1 · summary · 2026-12-04 12:45
Established: Round 1 delivered cross-host agent ergonomics gains verified live on both macOS and `omarchy` (`-54.5%` to `-58.5%` discovery triple, `-77%` to `-98.5%` default `apps`, `-70%` CDP `click`/`status`, `-44%` blind cold-start discovery bytes, zero `refusal_malformed`/`json_break`, full `C3` holder root-cause preservation, and deep/tombstoned secret scrubbing). Multi-model reviews (Opus 5.5 High, Devin SWE 2.1 Max, GPT Sol 6.2 High) caught real nested-control secrecy, census fail-open, CDP custody, and option-misclassification defects; `R1P1` failed its aggressive byte ceiling specifically because restoring review-mandated truth caveats added ~1 KB. Upgraded rubric to Verdict Ledger v1.1 (`jevdual/docs/rubric-verdict-ledger.md`).
Uncertain: `omarchy` `C3` (`start --browser`) and `C4` (`windows`/`menu`/`start --app`) still face Wayland window-binding limitations, and Cinema choreography controls / inline smoothness telemetry await Round 2.
Decision: Close Round 1 after final review sign-off and execute Round 2 (`R2P1`–`R2P6`) on Linux Wayland parity and smooth demo pointer craft.
Refs: commits `c1e4862d`, `ff788195`, `e925a9b9`, `0b5fa64a`, `5e0fe0a4`, `aefd4a90`; `jevdual/docs/rubric-verdict-ledger.md`.
