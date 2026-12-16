# Filmed action and preflight timing

## FAT1 · prediction · 2026-12-15 16:53
Hypothesis: A command-local collector can distinguish targeting, delivery, confirmation and hold costs from preflight without changing which checks run or exposing any action content.
Test: Exercise simulated commands and injected faults offline. Check labels, nesting, isolation, completion of interrupted spans and unchanged outcomes.
Predicts: Intervals have fixed names and ordered clock bounds, and disabled collection needs no extra clock reads. A refusal or exception closes open spans with the same outcome.
Against: A timing row leaks into another command, carries caller text, breaks nesting or changes a result or exception.
Refs: docs/notebook/2026-12-15-early-journey.md, python/jevdual/session.py, python/jevdual/preflight.py

## FATU1 · update · 2026-12-15 16:57
Observed: Four focused checks passed including cancellation, a failed clock, a simulated nine-action journey and a focus loss before typing. The latter stopped after five actions. An expanded run during concurrent worker changes reported 25 warm command failures including warm_stamps_invalid. A fresh process passed all 111 warm command tests.
Inferred: The timing tests support isolation and preserved refusals. The first warm failure may reflect a changing checkout or suite interaction.
Next: Repeat the combined suite in a fresh process before handoff.
Refs: fd0e7466, 51645694, tests/test_action_timing.py, tests/test_film_warm_commands.py

## FATU2 · update · 2026-12-15 16:58
Resolves: FAT1 = held
Observed: The combined repeat passed 278 checks and skipped seven. The 25 prior failures did not recur. Collection captured ordered intervals spanning each reading hold. Disabled, inherited after teardown and fresh contexts added no clock reads. Cancellation retained the original exception and a failed clock produced invalid bounds.
Inferred: The supported sequential paths isolate timing from command outcomes in simulation.
Next: Hand off to worker integration for independent validation of transported rows.
Refs: 51645694, tests/test_action_timing.py, tests/test_preflight.py, tests/test_portable_waits.py, tests/test_film_journey.py, tests/test_film_warm_commands.py, tests/test_film_stream_preparation.py

## FATS1 · summary · 2026-12-15 16:58
Established: The collector provides fixed-label inclusive intervals for command phases and read-only preflight. No collector clock runs in ordinary commands.
Uncertain: The first combined failure has no isolated cause. Real recording costs and visible pacing need the separate registered comparison.
Decision: Keep collection opt-in. Deduct nested work before adding phase durations and reject invalid bounds in the worker evidence.
Refs: 51645694, docs/notebook/2026-12-15-visible-pacing.md
