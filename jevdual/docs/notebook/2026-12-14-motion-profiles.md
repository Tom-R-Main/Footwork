# Phase 1 motion: target-aware approaches and session performance profiles

## FWMP1 · prediction · 2026-12-14 21:53
Question: Does handing the pinned CUA planner the real target rectangle on an opt-in filmed approach change the path without giving up the exact hit point, and does the legacy route stay byte-identical?
Hypothesis: `plan_cursor_move` with `target=CursorMotionRect(frame)` returns a different (Fitts-shaped) schedule whose last sample is still the requested centre; `plan_path` already appends the exact end when the planner does not land on it. Passing `target=None` and `reduced_motion=False`, as today, reproduces the current samples exactly.
Alternatives: the pinned planner ignores `target` (same samples), or it magnetizes the endpoint inside the rect so the final sample is not the hit-tested centre.
Test: tests/test_motion_profiles.py against the real pinned planner (`cua_driver` from the venv): plan one approach with and without the target rect; compare against a legacy `Filmed()` approach planned through the unmodified call path; check the last sample, the admission against the window, and the recorded provenance.
Predicts: legacy approach samples are equal to a plan made with no target; a target-aware profile yields a different sample sequence whose last sample is exactly the centre and whose provenance records the rect, timing, arc and `target_known`.
Against: the target-aware final sample differs from the centre, the legacy samples change, or the planner output is identical with and without a target (the feature would be inert).
Refs: jevdual/python/jevdual/drag.py plan_path; jevdual/python/jevdual/filmed.py Filmed.admit, Filmed._move.

## FWMP2 · prediction · 2026-12-14 21:53
Question: Can several protected regions, a cursor footprint and segment-level checks refuse paths that sample-only admission lets through, without refusing any path the legacy keep-out admits?
Hypothesis: sample-only admission misses a protected rectangle narrower than one planner step or one the cursor image (not the hotspot) overlaps. Testing each segment against each region grown by the footprint (Minkowski sum, Liang–Barsky clip) catches both cases. The legacy single keep-out keeps its sample-only check when no protected regions, footprint or profile are set.
Test: unit tests on the segment/rect predicate (corner graze, tangent, inside, disjoint), then Filmed.admit with two protected regions on a real planned path: one thin region a step jumps over, one the footprint reaches. Legacy Filmed with the same keep-out only.
Predicts: the strict check refuses with `path_crosses_protected` naming the region; sample-only admission accepts the same plan; legacy keep-out decisions are unchanged on a set of start/end pairs.
Against: a crossing segment is admitted, a path disjoint from every grown region is refused, or a legacy admission changes.
Refs: jevdual/python/jevdual/filmed.py Filmed.admit.

## FWMP3 · prediction · 2026-12-14 21:53
Question: Can a voluntary park after an action stay out of the way of its result without disturbing hover-dependent UI?
Hypothesis: choosing among rest candidates the nearest one whose footprint is clear of the result rectangle and protected regions, and whose admitted path does not cross the result, gives a move that never covers the result; a declared hover dependency must short-circuit before any pointer read or post.
Test: offline Filmed with a fake poster/clock and the real planner: a result rectangle beside the pointer, three rest candidates (one covered by the footprint, one whose path crosses the result, one clear); then the same call with `hover_dependent=True`; then a profile with voluntary parking off.
Predicts: the clear candidate is chosen and the decision records the rejected candidates with reasons; with hover dependency or a disabled profile there are zero posts and the decision says why; no candidate admitted gives a typed no-move decision, not an exception.
Against: a post happens under hover dependency, a chosen rest point's footprint or path intersects the result, or the decision is not JSON-safe.
Refs: jevdual/python/jevdual/filmed.py.

## FWMP4 · prediction · 2026-12-14 21:53
Question: Do new per-gesture fields (gesture_id, planning provenance, target rect, actual dwell) extend pointer_gesture/1 without changing what existing consumers read?
Hypothesis: the additions are additive keys beside `motion_telemetry`; the telemetry dict, the schema string and the posted/planned sample lists are untouched, so the existing pointer record, round-2 cinema and filmed session tests pass unchanged.
Test: new tests read `gesture_id` (UUID4, unique per gesture, same in the session record and the JSONL row), `planning`, and `dwell` with measured `actual_s` from the fake clock; then run tests/test_pointer_records.py, test_round2_crosshost_cinema.py, test_filmed_*.py, test_drag*.py and the glide/point-drag tests.
Predicts: every existing test passes; the motion_telemetry key set is identical with and without a profile; actual dwell equals the fake clock's advance during the dwell.
Against: any existing test needs changing, the telemetry key set differs, or two gestures share an id.
Refs: jevdual/python/jevdual/pointer_trace.py GestureTrace; tests/test_pointer_records.py; tests/test_round2_crosshost_cinema.py.

## FWMPU1 · update · 2026-12-14 22:11
Resolves: FWMP1 = held
Observed: on 115091d5, tests/test_motion_profiles.py against the installed pinned cua_driver: a legacy take's admitted samples equal `plan_path` with no target (also when a target is passed); for efficient, natural, presenter and precise the target-aware samples differ from the untargeted plan, the last sample is exactly the centre, and provenance records the rect with `planner_target_known: true`. A frame not holding the centre is refused (`target_rect_mismatch`). Surprise: on the reduced-motion path the planner takes the target (`target_known: true`) but returns identical samples (test_the_pinned_planner_ignores_the_bounds_on_its_reduced_motion_path).
Inferred: the bounds shape full-motion approaches only; the exact-hit guarantee comes from `plan_path` appending the end, not from the planner.
Next: none for this package; reduced-motion target handling is a planner question, not Footwork's.

## FWMPU2 · update · 2026-12-14 22:11
Resolves: FWMP2 = held
Observed: on 115091d5, a 0.01 pt wall between the two samples of the widest step is admitted by the legacy keep-out and refused as `path_crosses_protected` (region 1) when protected; a region 6 pt under a straight path is admitted without a footprint and refused with a 12x18 footprint; legacy keep-out decisions match a copy of the pre-change admission over 20 start/end pairs; the segment predicate passes 8 edge cases both directions.
Next: FWMP3.

## FWMPU3 · update · 2026-12-14 22:11
Resolves: FWMP3 = held
Observed: on 115091d5, a presenter take chose the clear candidate after refusing one with `covers_result` and one with `covers_protected`; its posted moves never re-entered the grown result after leaving it. On a thin result band the nearest candidate was refused `path_reenters_result` and the next taken. `hover_dependent=True` and a legacy (disabled) take made zero posts and zero pointer reads; `result_clear`, `no_rest_candidates`, `no_admissible_rest`, `no_result_rect` posted nothing; a moved pointer still ended the take. All decisions serialized with json.dumps.
Inferred: re-entry is checked only on the arc admission picks first; a mirrored arc that would not re-enter is not tried (recorded as a limitation in docs/motion-profiles.md).
Next: FWMP4.

## FWMPU4 · update · 2026-12-14 22:11
Resolves: FWMP4 = held
Observed: on 115091d5, two approaches got distinct UUID4 ids matching their JSONL rows; `planning` and `dwell` appear in both; with a fake clock oversleeping 4 ms, `dwell.actual_s` = 0.184 against 0.18 planned; motion_telemetry and gates_v1 key sets are identical with and without a profile; glide legs carry ids matching the record file. Existing tests: 917 focused pointer, filmed, drag, glide and cinema tests passed unchanged. Full offline suite: 5382 passed, 394 skipped, 1 failed (test_scaffold.py::test_backend_matches_env, the git-ignored native `_core.abi3.so` absent from this worktree; it passes after copying it in).
Next: summary.

## FWMPS1 · summary · 2026-12-14 22:11
Established: profiles (legacy default) with configure_profile and a resolver API; target bounds reach the pinned planner on opt-in profiles with the exact hit point kept; multiple protected regions with footprint and segment checks; result-aware voluntary parking that never moves under a hover dependency; gesture_id, planning provenance and measured dwell in pointer_gesture/1 records, all additive.
Uncertain: no live pointer run; the timing values of each profile are recorded starting points, not measured for viewers; the reduced-motion path ignores target bounds in the pinned planner.
Decision: hand off to the session owner for wiring (start flag, profile command, when to call voluntary_park, timeline correlation by gesture_id). No push or PR.
Refs: 115091d5; docs/motion-profiles.md; tests/test_motion_profiles.py.
