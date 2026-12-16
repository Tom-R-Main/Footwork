# W6 Profiling Study and Rust Boundary Decision

- **Date:** 2026-12-16T21:56:45Z
- **Platform:** `darwin` (arm64), Python `3.12.16`
- **Seed:** `20261216` | **Warmup:** `2` | **Repetitions:** `12` (ABBA paired for Probe 2)
- **Decision:** `promote_native_take_proof` (`promote=True`)

## Probe 1: Cold CLI vs Warm In-Process Command Spans (`look -> do click -> status`)

Reference pure CLI cold startup (`python -m jevdual.cli --json schema`): p50 `66.62 ms`, p95 `71.37 ms`.

| Command | Cold wall p50 (ms) | Cold wall p95 (ms) | Cold startup+teardown p50 (ms) | Cold startup share | Warm wall p50 (ms) | Warm wall p95 (ms) | Cold / Warm (p50) | Cold peak RSS (MiB) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `look` | 256.68 | 261.86 | 99.85 | 38.9% | 16.47 | 36.54 | 15.6x | 77.8 |
| `do_click` | 288.49 | 305.74 | 99.49 | 34.5% | 37.27 | 74.33 | 7.7x | 78.2 |
| `status` | 150.85 | 157.03 | 92.84 | 61.6% | 10.89 | 21.33 | 13.8x | 61.5 |

Combined 3-command sequence (`look -> do click -> status`): cold p50 `696.01 ms` vs warm p50 `64.63 ms` (`10.8x` faster warm; total cold startup + lazy-import overhead `90.7%`, of which pre-dispatch launch+teardown is `42.0%`; warm process peak RSS `77.9 MiB`).

Exclusive in-command span breakdown (warm p50, nested children subtracted once per `phase_evidence`):

- `look`: `bind`=0.041 ms, `observe`=7.921 ms, `release`=0.003 ms, `unattributed`=8.561 ms
- `do_click`: `bind`=0.041 ms, `confirmation`=6.878 ms, `dispatch`=6.134 ms, `log`=0.708 ms, `observe`=7.621 ms, `release`=0.003 ms, `settle`=0.022 ms, `targeting`=1.382 ms, `targeting.authorize`=0.022 ms, `unattributed`=13.158 ms
- `status`: `unattributed`=10.889 ms

## Probe 2: Offline Recording-Proof Boundary (Pure Python vs Native Rust, ABBA 12 reps)

| Workload | Shape (actions / events / samples / 4-file KiB) | Pure p50 (ms) | Pure p95 (ms) | Native p50 (ms) | Native p95 (ms) | Ratio (`native_p95/pure_p95`) | Speedup (p95) | Standalone Rust CLI p95 (ms) | Pure RSS (MiB) | Native RSS (MiB) | RSS ratio |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `baseline_tiny` | 1 / 5 / 1 / 3.6 | 0.860 | 0.939 | 0.671 | 0.760 | 0.8098 | 1.23x | 4.18 | 51.3 | 51.7 | 1.008x |
| `medium_take` | 50 / 350 / 2500 / 407.1 | 10.959 | 12.587 | 3.891 | 4.348 | 0.3454 | 2.90x | 12.92 | 54.2 | 55.8 | 1.031x |
| `high_density_take` | 200 / 1400 / 12000 / 1825.5 | 45.499 | 48.885 | 14.601 | 15.045 | 0.3078 | 3.25x | 19.85 | 66.8 | 68.2 | 1.022x |

Verdict equality across all 3 clean workloads and all 5 pre-registered negative fixtures: **100% identical**.

| Negative Fixture | Expected Kind | Pure Kind | Native Kind | Standalone Rust CLI Kind | Equal |
|---|---|---|---|---|---|
| `one_byte_tamper` | `hash_mismatch` | `hash_mismatch` | `hash_mismatch` | `hash_mismatch` | `True` |
| `swapped_sidecar` | `hash_mismatch` | `hash_mismatch` | `hash_mismatch` | `hash_mismatch` | `True` |
| `wrong_window` | `invalid_capture_record` | `invalid_capture_record` | `invalid_capture_record` | `invalid_capture_record` | `True` |
| `discontinuous_clock` | `invalid_frames` | `invalid_frames` | `invalid_frames` | `invalid_frames` | `True` |
| `secret_block` | `secret_block_detected` | `secret_block_detected` | `secret_block_detected` | `secret_block_detected` | `True` |

## Probe 3: Pure Motion Planning (`motion_study.plan_trajectory` + `filmed.first_crossing`)

| Sample Batch | Actual Samples | `plan_trajectory` p50 (ms) | `plan_trajectory` p95 (ms) | `first_crossing` p50 (ms) | `first_crossing` p95 (ms) |
|---|---:|---:|---:|---:|---:|
| `samples_100` | 101 | 0.472 | 0.523 | 0.055 | 0.061 |
| `samples_1000` | 1001 | 2.293 | 2.388 | 0.552 | 0.586 |
| `samples_10000` | 10001 | 21.201 | 21.817 | 5.659 | 5.866 |

Typical single-move planning (100 samples: p95 `0.523 ms`; 1,000 samples: p95 `2.388 ms`) is negligible compared to cold CLI startup (`696.0 ms` for 3 commands) and high-density offline proof verification (`48.9 ms` pure). Even an extreme 10,000-sample batch takes `21.817 ms` p95 in pure Python. Motion planning stays pure Python.

## Pre-Registered Decision Rule Evaluation

- `medium_take` `native_p95 / pure_p95 <= 0.50`: `0.3454` (`2.90x`) -> **PASS**
- `high_density_take` `native_p95 / pure_p95 <= 0.50`: `0.3078` (`3.25x`) -> **PASS**
- `medium_take` peak RSS `<= 1.25x`: `1.031x` -> **PASS**
- `high_density_take` peak RSS `<= 1.25x`: `1.022x` -> **PASS**
- 100% verdict equality across clean + negative fixtures -> **PASS**
- Pure-Python twin intact and selectable between sessions (`backend='pure'|'native'|None`, `JEVDUAL_PURE_PY=1`) -> **PASS**

**Outcome:** `promote_native_take_proof` (`motion_study` stays pure Python).
