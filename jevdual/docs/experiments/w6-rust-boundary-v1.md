# W6 profiling and Rust boundary decision

Registered 2026-12-16 against `7a1dc67a`. Offline study over the simulated Mac and synthetic four-file take exports; does not touch live desktop input, live capture, network judges, or heldout splits.

## Hypothesis and alternatives

**Hypothesis.** In Footwork's local architecture after R1/R2:
1. On the live/simulated command path, repeated Python process startup (`cold` CLI) dominates total wall time relative to in-process execution (`warm` invocation) and pure motion trajectory planning (`motion_study`).
2. On the offline recording-proof path (`take-binding.json`, `take-events.jsonl`, `pointer-gestures.jsonl`, `session.jsonl` plus external recorder sidecars), a pure-Python proof reader spends most of its time in per-line JSON decoding, schema checks, and SHA-256 hashing, whereas the standalone Rust proof verifier in `footwork-contracts` (or a flat-bytes PyO3 binding in `jevdual-core` wrapping the same Rust verifier) reduces complete-workflow wall time by at least `2.0x` on medium and high-density takes while producing identical structural verdicts and preserving the pure-Python twin.
3. For pure motion trajectory planning (`motion_study`), the per-call work at typical move lengths (50–1,000 samples) is small enough that either Rust accelerates high-density batches by `>= 2.0x` or Python/FFI conversion overhead erases the end-to-end gain.

**Alternatives.**
- Subprocess startup or FFI marshaling overhead erases the Rust advantage on offline proof reading.
- Pure motion trajectory planning dominates command latency rather than startup/observation/waiting.
- Native and pure-Python implementations diverge on an edge-case negative fixture (forbidden).

## Design

Script: `jevdual/scripts/w6_profile_study.py` (fixed seed, deterministic synthetic workloads, ABBA paired ordering across repetitions to counter host drift).

1. **Command-path span breakdown (cold vs warm):**
   - Measure the same supported sequence (`look` -> `do click` -> `status`) cold (fresh `footwork --json --action-result` subprocess per command) vs warm (in-process invocation with `action_timing.collect()`), recording launch/process wall time, nested command spans subtracted once (`phase_evidence` discipline), CPU time, and peak RSS (`ru_maxrss`).
2. **Offline recording-proof boundary (pure Python vs Rust):**
   - Workloads:
     - `baseline_tiny`: 1 action, 1 gesture, 5 events (case favorable to pure-Python baseline).
     - `medium_take`: 50 actions, 50 gestures, 350 events, 2,500 posted samples (~350 KiB total).
     - `high_density_take`: 200 actions, 200 gestures, 1,400 events, 12,000 posted samples (~1.7 MiB total, near `MAX_SIDECAR`).
   - Arms: pure-Python offline proof reader (`jevdual.proof_reader` pure mode, `JEVDUAL_PURE_PY=1`) vs Rust verifier (`footwork_contracts::verify_take_proof` / native flat-bytes bridge in release mode).
   - 12 paired ABBA repetitions per cell after 2 warmup runs. Verify 100% identical accept/reject verdicts across all clean workloads plus tampered negative fixtures (one-byte tamper, swapped sidecar, wrong window, discontinuous clock, secret block).
3. **Pure motion planning probe (`motion_study`):**
   - Profile pure-Python `plan_trajectory` + `filmed.first_crossing` at 100, 1,000, and 10,000 samples per batch to quantify absolute ms cost before considering any PyO3 motion kernel.

## Primary metric and decision rule

- **Primary metric (offline proof boundary):** paired complete-workflow wall-time p95 ratio (`native_p95 / pure_p95`) on `medium_take` and `high_density_take`.
- **Promotion threshold:** promote ONE Rust boundary only if:
  1. Complete-workflow wall-time p95 improves by at least `2.0x` (`ratio <= 0.50`) on both `medium_take` and `high_density_take`,
  2. Peak resident memory stays `<= 1.25x` the pure-Python baseline,
  3. Equality tests pass 100% in both `JEVDUAL_PURE_PY=1` and native modes over all positive and negative fixtures,
  4. The pure-Python twin remains intact and selectable between sessions (never switched mid-operation).
- **Stop / reverse rule:** if no candidate meets the `2.0x` end-to-end threshold or if any fixture verdict differs, record the measured result and do not promote a new native port.

## Guardrails

- Never weaken or remove any proof validation rule, secret check, permission check, or action guard to improve latency.
- Keep `crates/footwork-contracts` free of Python/PyO3 linkage; any Python-callable native acceleration lives in `crates/jevdual-core` (wrapping flat bytes) with a pure-Python twin registered in `python/jevdual/_native.py` per `docs/rust-boundary.md`.
- Redact run artifacts with `scripts/redact_results.py` before committing under `results/w6-rust-boundary-v1-20261216/`. Never commit `traces/` or `run.log`.

## Result

Run 2026-12-16 (`results/w6-rust-boundary-v1-20261216/summary.json`, `results/w6-rust-boundary-v1-20261216/report.md`, redacted via `scripts/redact_results.py`, macOS arm64, Python 3.12.16, fixed seed `20261216`, 2 warmup + 12 ABBA-paired repetitions).

**Decision: Promote ONE Rust boundary — offline recording-proof verification (`take_proof`: `jevdual._core.verify_take_proof_flat` wrapping `footwork_contracts::verify_take_proof_bytes` with flat `&[u8]` inputs inside `py.detach`, keeping `crates/footwork-contracts` Python-free and preserving `jevdual._pure.take_proof` selectable via `backend="pure"|"native"|None` and `JEVDUAL_PURE_PY=1`). Keep `motion_study` pure Python.**

### Measured evidence

1. **Command-path span breakdown (`look -> do click -> status`, cold vs warm):**
   - Pure CLI cold startup reference (`python -m jevdual.cli --json schema`): p50 `66.62 ms`, p95 `71.37 ms`.
   - Cold subprocess sequence p50 `696.01 ms` (`look` `256.68 ms`, `do_click` `288.49 ms`, `status` `150.85 ms`; cold peak RSS `61.5–78.2 MiB`) vs warm in-process sequence p50 `64.63 ms` (`look` `16.47 ms`, `do_click` `37.27 ms`, `status` `10.89 ms`; warm peak RSS `77.9 MiB`) — `10.8x` faster warm, confirming `90.7%` of cold CLI wall time is process launch and lazy Python import overhead (`42.0%` pre-dispatch launch+teardown).
   - Warm `do_click` exclusive spans (`phase_evidence` discipline, p50): `observe` `7.62 ms`, `confirmation` `6.88 ms`, `dispatch` `6.13 ms`, `targeting` `1.38 ms`, `log` `0.71 ms`, `bind` `0.04 ms`, `targeting.authorize` `0.02 ms`, `settle` `0.02 ms`, `release` `0.003 ms`, `unattributed` `13.16 ms`.
2. **Offline recording-proof boundary (`jevdual.proof_reader`, ABBA 12 reps + 2 warmup):**
   - `baseline_tiny` (1 action, 1 gesture, 5 events, 1 sample, 3.6 KiB): pure p50 `0.860 ms` / p95 `0.939 ms` vs native p50 `0.671 ms` / p95 `0.760 ms` (`ratio = 0.8098`, `1.23x` p95; standalone Rust CLI p95 `4.18 ms`; RSS `51.3` vs `51.7 MiB`, `1.008x`).
   - `medium_take` (50 actions, 50 gestures, 350 events, 2,500 samples, 407.1 KiB): pure p50 `10.959 ms` / p95 `12.587 ms` vs native p50 `3.891 ms` / p95 `4.348 ms` (**`ratio = 0.3454`**, **`2.90x`** p95 speedup; `2.82x` p50; standalone Rust CLI p95 `12.92 ms` / p50 `7.83 ms`; RSS `54.2` vs `55.8 MiB`, **`1.031x`**).
   - `high_density_take` (200 actions, 200 gestures, 1,400 events, 12,000 samples, 1,825.5 KiB): pure p50 `45.499 ms` / p95 `48.885 ms` vs native p50 `14.601 ms` / p95 `15.045 ms` (**`ratio = 0.3078`**, **`3.25x`** p95 speedup; `3.12x` p50; standalone Rust CLI p95 `19.85 ms` / p50 `19.37 ms`; RSS `66.8` vs `68.2 MiB`, **`1.022x`**).
   - Verdict equality: `100%` identical accept/reject verdicts across all 3 clean workloads and all 5 pre-registered negative fixtures (`one_byte_tamper`, `swapped_sidecar`, `wrong_window`, `discontinuous_clock`, `secret_block`) across pure Python, native PyO3, and standalone Rust CLI.
3. **Pure motion planning probe (`motion_study.plan_trajectory` + `filmed.first_crossing`):**
   - `100` samples (101 points, 5 arcs tried): `plan_trajectory` p50 `0.472 ms` / p95 `0.523 ms`; `first_crossing` p50 `0.055 ms` / p95 `0.061 ms`.
   - `1,000` samples (1,001 points): `plan_trajectory` p50 `2.293 ms` / p95 `2.388 ms`; `first_crossing` p50 `0.552 ms` / p95 `0.586 ms`.
   - `10,000` samples (10,001 points): `plan_trajectory` p50 `21.201 ms` / p95 `21.817 ms`; `first_crossing` p50 `5.659 ms` / p95 `5.866 ms`.
   - Typical single-move planning (`0.5–2.4 ms` p95) is negligible relative to cold CLI startup (`696.0 ms`) and high-density proof verification (`48.9 ms` pure); `motion_study` remains pure Python.

### Promotion criteria check

1. Complete-workflow wall-time p95 ratio `<= 0.50` (`>= 2.0x`) on both `medium_take` (`0.3454`, `2.90x`) and `high_density_take` (`0.3078`, `3.25x`): **PASS**.
2. Peak RSS `<= 1.25x` pure baseline (`1.031x` on `medium_take`, `1.022x` on `high_density_take`): **PASS**.
3. Equality suite (`tests/equality/test_take_proof.py` + `tests/equality/test_dispatch.py`) passes `100%` in both `JEVDUAL_PURE_PY=1` and native modes over `tests/contract/recorded-take-v1.json`, real `take_export.export_take` output, synthetic clean takes, and all negative fixtures: **PASS**.
4. Pure-Python twin (`jevdual._pure.take_proof`) intact and selectable between sessions via `jevdual.proof_reader.verify_take_proof(..., backend=...)` and `JEVDUAL_PURE_PY=1`: **PASS**.
