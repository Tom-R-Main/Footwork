# Declared recording rate and filmed approach dwell

## FWRD1 · prediction · 2026-12-15 03:02
Question: Can a declared recording rate reserve three frame periods for a moving approach through the shared filmed path while retaining each profile's other settings and the original evidence rules?
Hypothesis: Both platform setups already configure the same filmed record. Applying a lower bound to the post-arrival pause there and validating its provenance on reload and private export should leave stationary gestures, action pacing and existing exports unchanged.
Test: Exercise real start option routing with synthetic Linux and macOS geometry, a fake clock and poster, JSON session reloads and private take projection. Try boundary, fractional, malformed and unsupported rates, edited configuration and edited dwell metadata. Compare undeclared output with the old field set and bytes.
Predicts: At 30 fps an efficient moving arrival requests 0.1 s and retains its 0.06 s profile baseline. Longer pauses stay intact. Stationary approaches have no dwell. Invalid starts fail before acquiring a browser or desktop. Only declared moving gestures export a complete numeric rate, baseline and integer frame count with their planned and measured pause.
Against: A changed legacy record or other pacing, a fabricated stationary sample, loss of the declared rate across commands, acceptance of contradictory metadata or acquisition before refusal would disprove this.
Refs: 88896ea3, FWPWU73, docs/experiments/film-filter-linux-efficient-v1.md, results/film-filter-linux-efficient-v1-20261215, python/jevdual/filmed.py, python/jevdual/take_export.py

## FWRDU1 · update · 2026-12-15 03:13
Observed: The new CLI tests found no capture-rate field at 88896ea3. After adding the producer, the existing exporter omitted all three requested fields and silently skipped an edited rate. The new checks rejected those edits, but a 401-digit integer substituted for measured seconds raised OverflowError instead of ExportRefused.
Inferred: The export must reconcile the whole declaration with the session. The numeric predicate also has to handle JSON integers that cannot be converted to a float.
Next: Keep the oversized-integer case, require a typed refusal before output and exercise the previous byte contract with the same exporter.
Refs: FWRD1, tests/test_capture_fps.py, tests/contract/test_recorded_take.py, python/jevdual/take_export.py

## FWRD2 · prediction · 2026-12-15 03:15
Hypothesis: A profile edit can survive a rate-and-dwell check where the same three-frame floor dominates both profiles. That would leave timing and typing from one profile alongside a baseline from another.
Test: Change an efficient session at 12 fps to natural without changing any other recorded field. Also change only timing, arc or typing settings. Reload with the rate-and-dwell check alone and then with the profile's derived settings checked.
Predicts: A changed name alone still admits 0.25 s in the first version. The complete check rejects each contradiction before exposing a usable film, while ordinary sessions and old exports stay unchanged.
Against: The rate check alone already rejects that name edit, or verifying derived fields rejects any round-trip from supported start options.
Refs: FWRD1, python/jevdual/performance.py, tests/test_capture_fps.py

## FWRDU2 · update · 2026-12-15 03:17
Resolves: FWRD2 = held
Observed: The dwell-only check accepted all six edited records, including the natural name with efficient timing at 12 fps. The check at 1dc0a7b1 rejected each edit. All four combinations of simulated Linux and macOS, native and browser starts reloaded the fractional rate and their original geometry.
Inferred: Matching the effective pause cannot identify a profile. Checking the stored timing, arc sequence and type delay also catches contradictions where the minimum dominates.
Next: Keep these checks scoped to declared sessions.
Refs: 631c7791, 1dc0a7b1, tests/test_capture_fps.py

## FWRDU3 · update · 2026-12-15 03:17
Resolves: FWRD1 = held
Observed: The simulated 30 fps efficient approach requested 100 ms and measured 104 ms on the oversleeping clock. Both were present with the 60 ms baseline and three-frame request in the private pointer export. The stationary gesture had no pause, posts or arrival. The old export matched the frozen bytes. The focused offline group passed 411 checks, including malformed input, refusal before claims, holds, wheel delivery and the oversized measurement case.
Inferred: Both setups can use the same optional pause and leave the profile and the evidence decisions independent of it.
Next: Test actual display timestamps under a separate live registration using the existing frame evaluator.
Refs: c5bab094, 1dc0a7b1, tests/test_capture_fps.py, tests/contract/test_recorded_take.py, tests/test_take_export.py, tests/test_motion_profiles.py

## FWRDS1 · summary · 2026-12-15 03:17
Established: A named filmed session can request at least three periods of a declared 12 through 240 fps rate after a moving approach. The original profile remains the source of all other pacing. Refused, stationary and parking cases preserve their prior behavior. Without a declaration the old record and private export format remain intact.
Uncertain: The rate is supplied by the operator. No live recording, distinct display count, drift or viewer response was measured in this package. The tests check consistency of the declaration and retained fields, with no independent authentication of the source.
Decision: Hand off 1dc0a7b1 for the guarded recording check. Keep defaults, thresholds and verification decisions unchanged.
Refs: FWRDU2, FWRDU3, docs/motion-profiles.md, results/film-filter-linux-efficient-v1-20261215
