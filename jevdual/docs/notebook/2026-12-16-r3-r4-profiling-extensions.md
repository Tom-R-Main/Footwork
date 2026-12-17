## R3W6 · prediction · 2026-12-16 16:38
Question: Which boundary in the R1/R2 Footwork workflow has the largest measured end-to-end speedup from Rust acceleration without changing verdicts or weakening safeguards?
Hypothesis: Profiling cold vs warm command spans, offline four-file proof verification, and pure motion trajectory planning will show that (1) cold CLI latency is dominated by Python subprocess launch rather than pure motion planning, and (2) offline four-file proof verification in Rust achieves >= 2.0x complete-workflow p95 wall-time speedup over the pure-Python twin on medium and high-density takes while keeping peak RSS <= 1.25x and producing identical accept/reject verdicts across clean and negative fixtures.
Alternatives: Subprocess or FFI conversion overhead cancels out the Rust proof-reader speedup (ratio > 0.50), or pure motion planning dominates command wall time instead of launch/observation.
Test: Run scripts/w6_profile_study.py per docs/experiments/w6-rust-boundary-v1.md with 12 ABBA-paired repetitions across baseline_tiny, medium_take, and high_density_take plus cold-vs-warm spans and motion planning timings; if the winning boundary clears >= 2.0x, wire the pure-Python twin and native flat-bytes bridge with equality tests in both JEVDUAL_PURE_PY=1 and native modes.
Predicts: Cold CLI startup accounts for the majority of simulated single-action wall time; Rust offline proof verification beats pure Python by >= 2.0x on medium_take and high_density_take p95 with zero verdict mismatches and peak RSS <= 1.25x; promoting that single boundary passes the equality suite in both modes.
Against: Rust proof verification fails to reach 2.0x speedup on medium_take or high_density_take, exceeds 1.25x RSS, disagrees with pure Python on any positive or negative fixture, or pure motion planning accounts for more latency than startup.
Refs: 7a1dc67a, docs/experiments/w6-rust-boundary-v1.md, docs/rust-boundary.md, crates/footwork-contracts/src/proof.rs, python/jevdual/take_export.py

## R4W7W8 · prediction · 2026-12-16 16:38
Question: Can optional W7 presentation/annotation and W8 preview/chunked-sync contracts be added as feature-gated modules in footwork-contracts without adding desktop input authority or breaking local R1/W5a use when withdrawn?
Hypothesis: Implementing annotations (W7) and sync/preview (W8) behind additive Cargo features (annotations, sync) in footwork-contracts enforces canvas/display scoping, finite geometry, text-style vs color separation, ink-phase completeness, zero-input overlay invariants, preview-queue isolation, and revision-bound SHA-256 atomic chunk commits while compiling cleanly with --no-default-features so all local R1/W5a contracts survive complete removal.
Alternatives: Feature gating introduces hidden coupling with action.rs/proof.rs/status.rs, or optional modules leak action authority into preview/overlay paths.
Test: Run cargo test -p footwork-contracts --locked (features enabled) covering positive, negative, and withdrawal scenarios (helper loss, preview closure), and cargo test -p footwork-contracts --no-default-features --locked verifying all local R1/W5a tests pass with annotations and sync compiled out.
Predicts: All W7/W8 positive, negative, and withdrawal tests pass with features enabled (zero desktop input on overlay render; duplicate/interleaved/mismatched-revision/tampered sync rejected), and all local action/contract/proof tests pass unchanged with --no-default-features.
Against: Any local R1/W5a test fails under --no-default-features, an unknown text style enters a color field, a partial ink stroke or mismatched sync revision is accepted, or overlay/preview exposes a desktop dispatch path.
Refs: 7a1dc67a, crates/footwork-contracts/Cargo.toml, docs/plans/footwork-session-core-r1.md

## R3WU1 · update · 2026-12-16 17:00
Resolves: R3W6 = held
Observed: scripts/w6_profile_study.py (72e1aeb6, results/w6-rust-boundary-v1-20261216/summary.json, 12 ABBA reps after 2 warmup) measured: (1) cold CLI sequence p50 696.01 ms vs warm 64.63 ms (10.8x; 90.7% cold launch + lazy imports); (2) native flat-bytes take_proof in jevdual-core (wrapping footwork_contracts::verify_take_proof_bytes inside py.detach) beat the pure-Python twin by 2.90x p95 on medium_take (4.348 ms vs 12.587 ms, ratio 0.3454, RSS 1.031x) and 3.25x p95 on high_density_take (15.045 ms vs 48.885 ms, ratio 0.3078, RSS 1.022x) with 100% verdict equality across all 3 clean workloads and all 5 negative fixtures; (3) motion_study.plan_trajectory p95 was 0.523 ms at 100 samples and 2.388 ms at 1,000 samples. Equality tests passed 44/44 in native mode and skipped cleanly in pure/extension-absent modes.
Inferred: Offline take-proof verification cleared every preregistered promotion threshold (>= 2.0x p95, <= 1.25x RSS, 100% verdict parity, selectable pure twin), whereas motion planning stays pure Python.
Next: Rebuild the release native extension in the main environment and verify full equality and regression gates in both pure and native modes.
Refs: 8f0f7840, 72e1aeb6, docs/experiments/w6-rust-boundary-v1.md, results/w6-rust-boundary-v1-20261216/summary.json, tests/equality/test_take_proof.py

## R4WU1 · update · 2026-12-16 17:00
Resolves: R4W7W8 = held
Observed: Feature-gated annotations (W7) and sync/preview (W8) modules in footwork-contracts (233178e1) passed all cargo fmt, clippy -D warnings, and cargo test --locked gates across all four feature combinations: default (46 passed), --no-default-features (30 passed, proving full local R1/W3/W5a survival with W7/W8 removed), --features annotations (33 passed), and --features sync (32 passed). Zero new external dependencies and zero Python linkage were added.
Next: Keep W7 and W8 optional and withdrawable behind additive Cargo features.
Refs: 233178e1, crates/footwork-contracts/src/annotations.rs, crates/footwork-contracts/src/sync.rs, crates/footwork-contracts/tests/r4_optional.rs

## R3R4WS1 · summary · 2026-12-16 17:00
Established: W6 profiling produced an evidence-backed R3 promotion of a single native Rust boundary (take_proof in jevdual-core delegating to Python-free footwork-contracts) with a selectable pure-Python twin, while leaving motion planning in pure Python. W7 annotations and W8 preview/sync shipped behind additive Cargo features with positive, negative, and withdrawal verification.
Uncertain: Speedups on Linux x86_64 or multi-megabyte live captures outside the synthetic 1.8 MiB workload remain unmeasured.
Decision: Keep take_proof native acceleration opt-out via JEVDUAL_PURE_PY=1 or per-session backend selection, never switching mid-operation, and keep W7/W8 strictly optional.
Refs: 8f0f7840, 233178e1, 72e1aeb6, docs/experiments/w6-rust-boundary-v1.md, results/w6-rust-boundary-v1-20261216/report.md
