# Visible pacing in full filmed journeys

## FVP1 · prediction · 2026-12-15 16:54
Hypothesis: A separate discarded observation can isolate the cost of preparing a view from the savings of using it, without changing the required commands. Scoped timing can cover command internals without granting a new action path.
Test: Integrate and test a fresh look after every discarded observation and verify hold placement, one-use consumption, phase boundaries, cadence scope, worker failures and receipt reconciliation in simulation and an isolated guest.
Predicts: All five schedules preserve 37 commands and release custody. Early hands off seven views, Discard prepares seven and hands off zero. Invalid timing, missing reads, wrong cadence or source, stale pins and failed reads stop or invalidate the run.
Against: An out-of-scope handoff, reordered or duplicated action, missing verification or acceptance of corrupted evidence.
Refs: db46c399, evals/film_take/early.py, scripts/linux/portable_capture.py

## FVP2 · prediction · 2026-12-15 16:54
Hypothesis: Under controlled guest resources, faster fresh checks and smaller typing bursts shorten the visible wait on both layouts and preserve focus, input and recording evidence.
Test: Independently register and freeze a five-condition, two-layout series of four repetitions. Collect guest pressure and scheduling counters, action timings and decoded onset and completion frames. Keep all first attempts.
Predicts: The combined mode passes the registered viewer timing and safety gates, with visible intermediate typing in both fields on both layouts.
Against: An unmet advancement criterion or absent intermediate values. Unavailable evidence cannot establish improvement.
Refs: docs/experiments/film-visible-pacing-v1.md, results/film-early-journey-v1-20261215/report.md

## FVPU1 · update · 2026-12-15 17:02
Resolves: FVP1 = held
Observed: The first setup attempt saw a helper poll timeout during verifier compilation. The remaining four setups completed and reopened, including all three edited registration controls and six external evidence mutations per export. Mixed showed partial values before completion. Discard recorded seven discarded reads, fresh look binds and no consumption. Fault controls covered read exceptions, overrun, stale state and edited intervals.
Inferred: Handoff and discarded work are separable. A single helper timeout does not identify its cause.
Next: Freeze and record the 40-run series without study builds or decoding concurrent with capture.
Refs: 355247bf, 53de83c7, fd46b782, 8a9f23df, docs/experiments/film-visible-pacing-v1.md

## FVPU2 · update · 2026-12-15 17:31
Resolves: FVP2 = failed
Observed: Of 40 scheduled attempts at 8a9f23df, 36 registered and reopened. Twenty-three passed the assessed motion checks. Three stopped on pointer stalls and one on recorder monitoring. Four interrupted runs released custody. Two bursts and intermediate words were visible in all 16 Mixed fields, but the first letters and full takes both took longer than matched Flow. Early won three of seven pairs. Run 10's Name wait was 117 frames in the movie and about 2.69 s on the guest display clock.
Inferred: Moving reads earlier saved observation work without a reliable visible gain. The requested typing pause accounted for only about 65 ms of the mean 513 ms between sends. Retain separate playback and guest measurements.
Next: Keep the comparison modes opt-in. Profile the two scene checks and text inspection between bursts under controlled load before any further change.
Refs: 81c83aac, results/film-visible-pacing-v1-20261215/report.md, results/film-visible-pacing-v1-20261215/typing.json

## FVPS1 · summary · 2026-12-15 17:31
Established: Four balanced blocks, a discard control, independent typing cadence and command spans produced 36 uncut paired-review sources. Guest CPU pressure tracked slower first text. All complete movies passed registration, reopening and edit controls. The local player supports block selection and focus alignment. The integrated offline suite passed 446 tests with one skip.
Uncertain: The shared host remained variable even with zero measured guest throttling. Per-process CPU accounting is partial. Browser and recorder internals are not independently timed for every nested call. Two short words do not establish viewer preference.
Decision: No adoption or qualification change. Preserve the failed attempts and show all available movies with the motion verdicts.
Refs: 8a9f23df, results/film-visible-pacing-v1-20261215/summary.json, results/film-visible-pacing-v1-20261215/runs.jsonl
