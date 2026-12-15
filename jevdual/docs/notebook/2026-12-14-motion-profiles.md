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
