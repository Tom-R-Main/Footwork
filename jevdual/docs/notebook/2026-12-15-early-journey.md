# Early observation in the recorded journey

## FEJ1 · prediction · 2026-12-15 16:10
Hypothesis: A scoped handoff after result confirmation can move one semantic read per eligible action into the reading hold, preserving receipt order, ownership and freshness at preflight and dispatch.
Test: Offline scope, stale handoff, timing corruption and cleanup controls. Run an isolated setup probe and a full diagnostic.
Predicts: Seven single-use observations join to actual holds. Tampering refuses the sequence and the diagnostic can be independently reconciled.
Against: A stale read is admitted, a required check is missing, the worker does not release, or no valid diagnostic is possible.
Refs: docs/experiments/film-early-journey-v1.md

## FEJ2 · prediction · 2026-12-15 16:10
Hypothesis: Early preparation removes at least five percent of pooled time between actions and improves elapsed time on both uncut journeys.
Test: Freeze the revision after diagnostics. Run four isolated first attempts and check original media and proof in DemoGeek.
Predicts: The registered primary ratio and all guardrails pass.
Against: A slower layout, invalid proof, failed gate or missed timing threshold.
Refs: docs/experiments/film-early-journey-v1.md

## FEJU1 · update · 2026-12-15 16:12
Observed: Two capture setup attempts ended with CalledProcessError in chrome_process before start, with no take or CLI calls. Isolated Chrome launched after a separate Openbox warmup. Need the command identity before changing readiness.
Next: Classify startup failures using fixed labels for wmctrl and xprop only. Keep the original deadline and runtime checks.
Refs: 403b9d1e, scripts/linux/portable_browser.py

## FEJU2 · update · 2026-12-15 16:19
Resolves: FEJ1 = held
Observed: The startup diagnostic identified the unavailable wmctrl client list. Launch now waits within the same deadline. The recorder refused binaries copied with the host owner, then a reused output path refused. With root-owned binaries of the same digest and a new output name, the probe and the separate Harbor diagnostic passed. The diagnostic registered and reopened all members. A simulated peer initially lacked the negative focus and press evidence needed for confirmed focus, so the worker refused. With that peer evidence present the two simulated runs passed. Altered hold intervals, wrong action IDs, reused observations and lost custody were refused.
Inferred: The single-use observation fits inside these reading holds and leaves both fresh verification boundaries available. These setup measurements do not estimate savings.
Next: Measure the frozen implementation in the specified order.
Refs: 178316bb, fa2b4d45, 891c1310, 56629c8d, tests/test_portable_linux_warm.py

## FEJU3 · update · 2026-12-15 16:27
Resolves: FEJ2 = failed
Observed: Harbor Flow and Early summed to 14.709 and 14.752 seconds between actions. Early Folio stopped after six confirmed actions during a status check. The recorder reported a helper poll timeout and a monitoring gap. Its worker exited, custody was released and there was no export. Flow Folio finished. Keep the three complete takes and one interruption in the original denominator.
Inferred: The completion and Harbor criteria already fail. No paired pooled ratio exists. The status interruption does not identify its underlying cause.
Next: Register an independent comparison for the requested full-length viewing pair on each layout. Preserve the original result.
Refs: 56629c8d, docs/experiments/film-early-journey-v1.md

## FEJ3 · prediction · 2026-12-15 16:27
Hypothesis: The recorder interruption is intermittent and a second, independent four-arm set with unchanged code and guards can furnish two complete pairs for comparison.
Test: Use the revision containing this prediction and only documentation changes from the lock. Run Flow Harbor, Early Harbor, Early Folio, Flow Folio as fresh sessions. Replay and reopen all available exports in DemoGeek.
Predicts: Four completed nine-action takes with released custody, matching exports and original media that independently reopen. Score timing and motion separately under the same thresholds.
Against: Any interrupted take, changed command sequence, missing release or failed import or reopen.
Refs: docs/experiments/film-early-journey-v1.md

## FEJ4 · prediction · 2026-12-15 16:31
Hypothesis: The viewing set's shorter Harbor and longer Folio pauses before typing are visible in the movies as changes in how long each focused field is empty.
Test: Read original movie pixels from the four separate viewing takes. Count displayed frames from a persistent blue focus border to persistent dark text inside the left part of the field, excluding the caret. Inspect before and after frames. Compare at 30 fps for Name and City.
Predicts: Both Harbor waits fall and both Folio waits grow with Early.
Against: Any direction reverses or ties. An unreadable transition is inconclusive. This is an exploratory measurement chosen after inspecting the timing data.
Refs: 1c842aea, docs/experiments/film-early-journey-v1.md

## FEJU4 · update · 2026-12-15 16:32
Resolves: FEJ3 = held
Observed: The viewing set produced four complete exports. The three complete first attempts and four viewing attempts all registered, reopened and rejected edited evidence. Harbor improved on every viewing gap while Folio slowed on all eight. Thirteen of fourteen reads finished within the hold. Three viewing arms failed at least one posting check.
Inferred: Completion is possible. The inconsistent pacing does not support adoption. No isolated cause was established for the host and preflight variation.
Next: Check the visible transitions independently of command timing.
Refs: 1c842aea, results/film-early-journey-v1-20261215/report.md, results/film-early-journey-v1-20261215/summary.json

## FEJU5 · update · 2026-12-15 16:32
Resolves: FEJ4 = held
Observed: The focus ring and first text were readable in all eight sequences. Harbor's empty-field waits fell by eight and nine frames. Folio's rose by thirteen and fifty-three. Adjacent frames confirmed each transition. The private player passed both layout, alignment, playback, reset and narrow viewport checks in isolated Chromium.
Inferred: The whole visible pause can be materially longer than the interval between commands. The direction matched the measured gaps here.
Next: Preserve the separate results and close the comparison.
Refs: d11b1939, results/film-early-journey-v1-20261215/report.md

## FEJS1 · summary · 2026-12-15 16:32
Established: Seven prepared reads fit the harness without removing preflight or dispatch checks. The primary decision failed, and the viewing set had longer pooled waits. The recorder interruption remains in the original results.
Uncertain: Effects of load, ordering, app layout and perceived naturalness remain unresolved. These synthetic results do not qualify other environments.
Decision: Retain the opt-in harness and keep Flow as the baseline. Separate host and preflight costs in a counterbalanced comparison before further scheduling changes.
Refs: 56629c8d, 1c842aea, docs/experiments/film-early-journey-v1.md, results/film-early-journey-v1-20261215/report.md
