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
