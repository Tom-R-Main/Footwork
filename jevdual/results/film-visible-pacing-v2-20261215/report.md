# Persistent scene pacing, guest stability, and fast natural typing (v2)

The [registered study](../../docs/experiments/film-visible-pacing-v2.md) scheduled 24 sequential first attempts (`scripts/linux/v2_schedule.py`) at lock commit `1f007e40` (code commit `cba9e01c`). Twenty-three completed and 20 passed every assessed motion and capture gate, with **zero `playback_stall`s** (vs 3/40 in v1) and **8/8 clean gate passes on `pflow`**. Under the strict preregistered gates, **no candidate qualified for adoption (`selected_arm = "flow"`, `adopted = false`)** because baseline `flow` missed capture gate `G8` on Run 15 during a mid-run host spike (`9.26 -> 16.88` load1), Run 16 (`pmixed_harbor`, `11.88 -> 15.19`) aborted with `recording_interrupted`, and `pflow` missed the Harbor per-layout thresholds (`first = 0.662× > 0.60×`, `take = 0.835× > 0.75×`) despite clearing every threshold on Folio (`first = 0.393×`, `take = 0.560×`, `4/4` wins) and on pooled `focus_to_first_text` (`0.511× <= 0.55×`). Keep `flow` as the preregistered baseline while recording the measured gains and the remaining shared-host and Option A floor limits below.

- **`pflow` (persistent scene + fast pacing, 8/8 complete, 8/8 all gates passed):** Cut pooled visible `focus_to_first_text` by **48.9%** (`0.511×` of `flow`, `5.108 -> 2.612 s` across both fields, winning 7/8 matched pairs: 3/4 Harbor, 4/4 Folio), cut pooled full take time by **32.3%** (`0.677×`, `25.501 -> 17.262 s`), cut summed 8 inter-action gaps by **44.2%** (`9.762 -> 5.444 s`), cut `python + desktop` CPU by **55.4%** (`0.446×` of concurrent `flow`, `20.07 -> 8.95 CPU-s`; `0.510×` of v1 Run 25's `17.55 CPU-s`), and passed **8/8** poster (`G1–G4`) and capture (`G1, G5, G7–G9`) gates (`poster_p99_gap_ms` `8.92–13.49 ms`). Scene verification spans fell **88.1%** in `guard_checks.scene` (`1,840.1 -> 218.7 ms`), **91.8%** in `preflight.scene` (`2,031.0 -> 167.2 ms`), and **83.7%** in `dispatch.scene` (`2,845.2 -> 465.2 ms`).
- **`pmixed` (`pflow` + scoped `natural` typing cadence, 7/8 complete, 5/8 all gates passed):** Cut matched visible `focus_to_first_text` to `0.575×` of `flow` (`7/7` matched wins), matched full take to `0.786×` of `flow`, and matched `python + desktop` CPU to `0.558×` (`11.49 CPU-s` across 7 completed runs) while keeping movement posting identical (`1.000×` of `pflow`). All **14/14** completed fields displayed visible intermediate partial words (`3–9` frames) with exact `[2, 2]` burst receipts. Inter-burst `send_separation_ms` dropped **63.1%** from v1's `513 ms` mean to **`162.87 ms` median / `189.36 ms` mean** (`127.25–135 ms` on quiet runs, stretched by host load spikes on Runs 3, 11, and 13).
- **`flow` (stabilized baseline, 8/8 complete, 7/8 all gates passed):** Workstream A's X11/SQLite/fork stabilization eliminated poster `G2`/`G3` misses on `flow` (**8/8** poster passes, `poster_p99_gap_ms` `8.91–11.81 ms`). Its sole gate miss was capture gate `G8` on Run 15 (`flow_folio`), where shared-host load jumped mid-run (`9.26 -> 16.88`), stretching Run 15 to `45.818 s`.

## What the typing and Option A floor looked like

All 14 completed `pmixed` fields displayed an intermediate partial word (`3–9` frames, 0.10–0.30 s) before completion; all 32 completed `flow` and `pflow` fields displayed each word in one burst (`0` intermediate frames).

In `typing.json`, the inter-burst send-start interval across the 14 completed `pmixed` fields averaged **189.36 ms** (median **162.87 ms**, range `127.25–335.64 ms`), down from **513 ms** in v1 (`results/film-visible-pacing-v1-20261215/typing.json`):

| Inter-burst component | v2 `pmixed` median (ms) | v2 `pmixed` mean (ms) | v1 `mixed` mean (ms) |
| --- | ---: | ---: | ---: |
| Intended `typing.pause` | `65.34` | `65.87` | `65` |
| `dispatch.scene` (shared guard) | `9.30` | `13.92` | `292` |
| `typing.inspect` | `48.50` | `64.98` | `116` |
| `typing.send` (first burst) | `23.85` | `38.79` | — |
| `dispatch.pointer` | `3.75` | `5.00` | — |
| Other / residual | `0.59` | `0.81` | `40` (send + other) |
| **Total `send_separation_ms`** | **`162.87`** | **`189.36`** | **`513`** |

The Option A `cua-driver` `observe_dom_click` floor remained untouched and visible across all three arms: exclusive `dispatch.click` averaged **`1,394.6 ms`** (`flow`), **`1,414.7 ms`** (`pflow`), and **`1,471.3 ms`** (`pmixed`) per take (`~400 ms` per slow click on `#5 Focus_Name`, `#7 Focus_City`, and `#9 Save`). On quiet Block 4 runs (host load `4.01–6.87`, Runs 19–24), `pflow`'s combined `focus_to_first_text` reached `2.167–2.200 s` (`1.08–1.10 s`/field), of which `~0.80 s` (`~37%`) is the untouched `cua-driver` polling floor.

## Evidence and limits

- All **23/23** completed journeys registered and reopened as 8-member bundles in DemoGeek (`7b9a7d29`), confirmed 9 actions, 2 focus transitions, and 1 single save, aligned 7/7 moving arrivals with zero lost/repeated/superseded frames, and rejected **9/9** controls (3 edited registrations + 6 tamper checks: `worker`, `guard`, `ledger`, `source`, `members`, `schedule`). `capture_verified` stayed `false` and `proof_verdict` stayed `unverifiable`.
- Every scheduled run started only after both host (`--wait-quiet-only --wait-quiet-max-load1 12.0 --wait-quiet-load5-nonrising`) and guest (`--wait-quiet --wait-quiet-max-load1 12.0 --wait-quiet-max-wake-p95-ms 8.0`) pre-run gates passed. Because the macOS host is shared and unreserved, mid-run host load spikes still occurred after launch (`run-03`: `11.41 -> 19.62`, `run-13`: `11.45 -> 16.17`, `run-15`: `9.26 -> 16.88`, `run-16`: `11.88 -> 15.19`), driving 3 of the 4 gate/abort misses (`run-03` `G2`, `run-15` `G8`, `run-16` `recording_interrupted`). Zero started runs were replaced.

[Per-run data](runs.csv) · [Verified measurements](runs.jsonl) · [Aggregate decisions and contrasts](summary.json) · [Inter-burst typing spans](typing.json)

## Arm summary (all 24 scheduled runs)

Timing columns are means over completed takes (`first` is combined `Name + City` visible `focus_to_first_text`, matching `film-visible-pacing-v2.md`).

| Arm | Finished | All gates passed | Poster G2/G3 passed | First text (s) | 8 gaps (s) | Full take (s) | Guard scene (ms) | Preflight scene (ms) | Dispatch scene (ms) | `py+desk` CPU-s | Total CPU-s | Median `p99` (ms) |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `flow` | `8/8` | `7/8` | `8/8` | `5.108` | `9.762` | `25.501` | `1840.1` | `2031.0` | `2845.2` | `20.07` | `38.72` | `9.61` |
| `pflow` | `8/8` | `8/8` | `8/8` | `2.612` | `5.444` | `17.262` | `218.7` | `167.2` | `465.2` | `8.95` | `19.90` | `9.59` |
| `pmixed` | `7/8` | `5/8` | `5/7` | `3.052` | `6.922` | `20.614` | `351.1` | `374.1` | `512.3` | `11.49` | `28.12` | `9.98` |

## Matched-pair diagnostic contrasts

Ratios divide the first arm by the second across matched `(block, layout)` pairs (`< 1.0` means faster / less CPU). Adoption checks are evaluated strictly by `evals/film_take/v2_analysis.py` in `summary.json`.

| Contrast | Pairs | Wins | Pooled first | Harbor first | Folio first | Pooled take | Harbor take | Folio take | Move ratio | `py+desk` CPU ratio |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `pflow / flow` | `8/8` | `7/8` (`3/4` H, `4/4` F) | `0.511` | `0.662` | `0.393` | `0.677` | `0.835` | `0.560` | `1.000` | `0.446` |
| `pmixed / flow` | `7/8` | `7/7` (`3/3` H, `4/4` F) | `0.575` | `0.586` | `0.568` | `0.786` | `0.946` | `0.695` | `1.000` | `0.558` |
| `pmixed / pflow` | `7/8` | `3/7` (`1/3` H, `2/4` F) | `1.216` | `0.977` | `1.444` | `1.255` | `1.274` | `1.241` | `1.000` | `1.292` |

## All 24 scheduled attempts

| Run | Block | Layout | Arm | Outcome / missed gates | `p99` (ms) | First text (s) | Intermediate (fr) | Gaps (s) | Take (s) | `py+desk` CPU-s | Host load1 (`start -> end`) |
| ---: | ---: | --- | --- | --- | ---: | ---: | --- | ---: | ---: | ---: | --- |
| 1 | 1 | harbor | `flow` | all gates passed | `9.53` | `6.433` | `0 + 0` | `8.911` | `24.071` | `19.87` | `11.73 -> 14.62` |
| 2 | 1 | folio | `pflow` | all gates passed | `13.49` | `2.533` | `0 + 0` | `5.182` | `18.133` | `10.31` | `11.89 -> 11.79` |
| 3 | 1 | harbor | `pmixed` | `G2` | `17.58` | `2.900` | `8 + 8` | `9.890` | `26.118` | `14.65` | `11.41 -> 19.62` |
| 4 | 1 | folio | `flow` | all gates passed | `9.65` | `3.733` | `0 + 0` | `7.171` | `21.466` | `17.15` | `11.37 -> 8.56` |
| 5 | 1 | harbor | `pflow` | all gates passed | `9.33` | `2.300` | `0 + 0` | `4.006` | `15.169` | `8.20` | `8.56 -> 7.59` |
| 6 | 1 | folio | `pmixed` | all gates passed | `8.94` | `2.267` | `4 + 4` | `4.131` | `16.119` | `8.59` | `7.59 -> 6.90` |
| 7 | 2 | folio | `flow` | all gates passed | `11.24` | `5.467` | `0 + 0` | `9.538` | `26.967` | `23.07` | `6.90 -> 10.03` |
| 8 | 2 | harbor | `pmixed` | all gates passed | `9.45` | `2.433` | `3 + 3` | `4.503` | `16.431` | `9.47` | `10.03 -> 8.86` |
| 9 | 2 | folio | `pflow` | all gates passed | `9.48` | `2.200` | `0 + 0` | `4.899` | `17.028` | `9.15` | `8.86 -> 7.65` |
| 10 | 2 | harbor | `flow` | all gates passed | `9.81` | `4.033` | `0 + 0` | `7.628` | `21.800` | `17.95` | `7.65 -> 7.06` |
| 11 | 2 | folio | `pmixed` | `G2,G3` | `35.10` | `4.400` | `9 + 9` | `7.104` | `22.439` | `12.66` | `7.06 -> 9.57` |
| 12 | 2 | harbor | `pflow` | all gates passed | `10.51` | `4.067` | `0 + 0` | `7.061` | `19.492` | `11.11` | `9.57 -> 11.39` |
| 13 | 3 | folio | `pmixed` | all gates passed | `11.13` | `4.200` | `6 + 7` | `11.136` | `27.065` | `15.38` | `11.45 -> 16.17` |
| 14 | 3 | harbor | `pflow` | all gates passed | `8.92` | `3.333` | `0 + 0` | `11.077` | `23.121` | `9.32` | `11.88 -> 9.72` |
| 15 | 3 | folio | `flow` | `G8` | `11.81` | `9.767` | `0 + 0` | `23.140` | `45.818` | `30.65` | `9.26 -> 16.88` |
| 16 | 3 | harbor | `pmixed` | `recording_interrupted` | — | — | — | — | — | — | `11.88 -> 15.19` |
| 17 | 3 | folio | `pflow` | all gates passed | `9.69` | `2.100` | `0 + 0` | `3.522` | `14.981` | `7.56` | `11.70 -> 8.94` |
| 18 | 3 | harbor | `flow` | all gates passed | `8.91` | `3.700` | `0 + 0` | `6.720` | `20.352` | `16.33` | `8.94 -> 6.87` |
| 19 | 4 | harbor | `pflow` | all gates passed | `9.33` | `2.200` | `0 + 0` | `3.820` | `14.662` | `7.62` | `6.87 -> 5.16` |
| 20 | 4 | folio | `pmixed` | all gates passed | `9.71` | `2.133` | `4 + 4` | `4.003` | `15.819` | `8.08` | `5.16 -> 5.00` |
| 21 | 4 | harbor | `flow` | all gates passed | `9.56` | `3.800` | `0 + 0` | `6.899` | `20.581` | `16.59` | `5.00 -> 4.59` |
| 22 | 4 | folio | `pflow` | all gates passed | `9.98` | `2.167` | `0 + 0` | `3.983` | `15.510` | `8.33` | `4.59 -> 4.01` |
| 23 | 4 | harbor | `pmixed` | all gates passed | `9.98` | `3.033` | `6 + 4` | `7.684` | `20.307` | `11.62` | `4.01 -> 6.02` |
| 24 | 4 | folio | `flow` | all gates passed | `9.38` | `3.933` | `0 + 0` | `8.088` | `22.957` | `18.99` | `6.02 -> 6.73` |
