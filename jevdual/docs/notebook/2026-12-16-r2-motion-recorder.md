## R2W4 · prediction · 2026-12-16 15:57
Question: Can timing functions, easing curves, and observation-bound geometry be evaluated independently offline without conflating the 600-point linear/logarithmic crossing or relaxing Footwork's existing motion profiles?
Hypothesis: Separating ObservationTransform validation, independent timing formulas (linear, logarithmic 600*log1p(d/100)/ln(7)/r, and zero), and independent easing curves (smoothstep u^2*(3-2u) and normalized critically damped spring k=7) into an offline motion study will show exact agreement between linear and logarithmic timing at 600 points, shorter logarithmic duration at 1200 points, clear midpoint separation between smoothstep (0.5) and spring (>0.8), zero protected-region crossings under filmed admission, and strict invalidation on display/scale/crop changes without adopting unverified live profiles.
Alternatives: Existing motion profiles already distinguish logarithmic timing and spring easing independently, or fractional scale / display transitions do not invalidate spatial proposals.
Test: Build an offline motion study and test suite exercising zero/100/600/1200-point distances, 5200/2600 and boundary/invalid rates, smoothstep vs spring curve-swap rejection, stationary target, protected-region detour, drag+release, fractional scales (1.25x/1.5x), mid-move display changes, interrupted holds, and simulated frame drops while keeping configured, scheduled, observed, and decoded timestamps separate.
Predicts: Linear and logarithmic durations match at 600 pt and diverge predictably at 100 pt and 1200 pt; the curve validator rejects swapped smoothstep/spring curves; transform changes invalidate spatial plans with zero fallback origin; protected detours record zero crossings; frame drops remain explicit without inferring cadence from config.
Against: The 600 pt identity fails, a swapped easing curve passes validation, a missing cursor falls back to (0,0), a transform change is ignored, or configured FPS is reported as observed cadence.
Refs: 250eb9ae, python/jevdual/performance.py, python/jevdual/filmed.py, python/jevdual/pointer.py, python/jevdual/pointer_trace.py

## R2W5B · prediction · 2026-12-16 15:57
Question: Can live recorder observation stages enforce component-evidenced transitions, generation isolation, preview coalescing, and required-evidence overflow signaling without coupling input settlement to video?
Hypothesis: A standalone recorder observation state machine with six explicit stages (requested, capturing, first_usable_frame, encoding, finalized, failed), (capture_id, display_generation) event tagging, separate coalescing preview and bounded required-evidence queues, and an independent health classifier can cleanly separate working capture, frozen preview, missing keyframe, dropped completion, and finalized-unusable files while keeping stop and application settlement completely independent of preview congestion or media failure.
Alternatives: Polling status alone or sharing one queue between preview frames and required evidence is sufficient to distinguish capture stalls from preview stalls without losing required evidence.
Test: Exercise the recorder observer against synthetic producers covering normal capture, retired-generation late callbacks, mid-take geometry/generation change, slow preview consumer under burst load, required-evidence queue overflow, frozen preview vs stalled capture, missing keyframe, dropped encode completion, and finalized 0-usable-frame output alongside independent application receipts and stop latches.
Predicts: Late retired-generation callbacks are discarded; preview bursts coalesce without blocking stop or dropping required evidence; required-evidence overflow immediately marks the take incomplete; all five capture health states are classified distinctly; media failure never erases a confirmed app receipt and smooth video never repairs an unproven app effect.
Against: Any late generation mutates active state, preview pressure blocks stop or loses required evidence, a 0-frame finalized file reports healthy finalized, or video failure alters the application receipt verdict.
Refs: 250eb9ae, python/jevdual/take_events.py, python/jevdual/take_export.py, docs/plans/footwork-session-core-r1.md

## R2WU1 · update · 2026-12-16 17:00
Resolves: R2W4 = held
Observed: motion_study.py (224280d6) confirmed exact timing identities (d=0 -> 0.0, d=100 -> 213.7243 pt, d=600 -> 600.0 pt linear==log crossing, d=1200 -> 790.8739 pt < 1200), exact easing separation (smoothstep(0.5)=0.5 vs spring(0.5)=0.8705 with swapped curves rejected), zero fallback origin on missing cursor, TransformInvalidated on display/scale/window/crop drift, zero protected-region crossings on mirrored-arc detours, and strict configured vs scheduled vs observed vs decoded cadence separation. All 127 new W4 tests (290 with filmed/capture_fps) plus the R2 E2E gate (9e3cf3f0) passed with existing performance.PROFILES untouched and adoption_decision=keep_offline.
Next: Keep candidate timing and easing curves offline unless an independently decoded live comparison meets a preregistered quality objective.
Refs: 224280d6, 9e3cf3f0, python/jevdual/motion_study.py, tests/test_w4_motion_study.py

## R2WU2 · update · 2026-12-16 17:00
Resolves: R2W5B = held
Observed: recorder_observer.py (1bcd7c98) enforces all six component-evidenced RecorderStage transitions, discards late retired-generation callbacks, coalesces preview bursts without blocking StopLatch or dropping required evidence, latches evidence_incomplete on overflow, classifies all five CaptureHealth states distinctly, and keeps CombinedTakeVerdict application and video outcomes independent. Independent review caught four real defects before landing (sticky preview_backlog after drain, unchanged-counter ENCODING masking CAPTURE_STALLED, silent reopening of closed encoders, and overly permissive recording_qualified stages); all four were fixed with regression tests (26 passed) and exercised in the integrated R2 E2E gate (9e3cf3f0).
Next: Keep live capture observation decoupled from input dispatch and settlement.
Refs: 1bcd7c98, 9e3cf3f0, python/jevdual/recorder_observer.py, tests/test_w5b_recorder_observer.py

## R2WS1 · summary · 2026-12-16 17:00
Established: R2 offline motion study and live recorder observation stages are implemented and verified both in unit suites and in the integrated R2 recorded-take E2E gate alongside W2 cancellation, W3 Rust client, and W5a proof verification. Both predictions held, and review caught four state-machine edge cases in W5b before merge.
Uncertain: Real compositor/encoder frame drops and live macOS/Linux video decode quality are not measured by simulated offline fixtures.
Decision: Keep candidate motion curves offline (legacy/existing profiles unchanged) and mark only the simulated backend qualified until live desktop recording trials run.
Refs: 224280d6, 1bcd7c98, 9e3cf3f0, tests/contract/test_r1_r2_e2e.py
