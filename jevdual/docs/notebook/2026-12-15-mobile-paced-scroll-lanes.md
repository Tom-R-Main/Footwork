# Paced mobile scroll and inert contact lanes

## MPSL1 · prediction · 2026-12-15 03:36
Question: Can a demo request a slower scroll pan without weakening the export's check of the recorded plan?
Hypothesis: The pinned agent-device 0.22.0 `gesture pan` accepts an integer durationMs from 16 to 10000 (`dist/src/gesture-plan.js`, function `M`). A pan duration option for scroll only, inside that range with a default of 450, can be declared in the receipt. The exporter can then accept a non-450 final argument only when it equals that declared value. A legacy record with 450 and no declaration remains valid. The exported intent can name the value as requested, never as measured.
Alternatives: The export check is coupled to the literal 450 in another place, such as cue eligibility or a consistency check, so a declared non-default plan is withheld or a mismatched plan is still accepted.
Test: Offline tests in a new focused test module using the existing FakeDevice on both platforms. Dispatch default, explicit and out-of-range durations; the duration option on swipe and tap. Export synthetic receipts with legacy 450, a declared matching value, a plan and declaration that disagree, an undeclared non-450 plan, a declaration on a swipe, boolean, float, string and out-of-range declarations, and a malformed details string.
Predicts: The default plan and receipt are unchanged, and the default export is byte-identical to a legacy record. An explicit in-range value appears as the last pan argument and in the receipt. Out-of-range values, a duration on swipe or tap, and a non-integer CLI value refuse before dispatch. Every mismatched, undeclared or malformed record exports null intent and no cue. A matching declaration exports `requested_duration_ms` with the requested basis and a cue under the same timing rule.
Against: The default plan, receipt or export changes, an out-of-range value reaches the driver, any mismatched or undeclared non-450 plan exports intent, or exported duration is described as observed.
Refs: python/jevdual/mobile/gestures.py Request.plan, python/jevdual/mobile/export.py _intent, ~/.t3/tools/agent-device/0.22.0 dist/src/gesture-plan.js and cli-help.js

## MPSL2 · prediction · 2026-12-15 03:36
Question: Can an explicit inert lane move a scroll or swipe start off a button inside the granted panel without weakening contact refusals?
Hypothesis: A semantic lane on the axis across the motion (left, center or right for a vertical direction; top, center or bottom for a horizontal one) at one quarter, one half or three quarters of the granted panel keeps the start and end inside the panel and inside the existing safe interior. The unchanged `check_contact` still refuses any other recipient at the new start, including a clickable ancestor or a foreign node.
Test: Same FakeDevice tests on Android and iOS. Put a Button at the default center start, then request each lane. Also put an actionable node, a clickable non-button and a foreign node at the lane start, request a lane whose axis does not match the direction, a lane on tap, and a lane on a panel too narrow for the safe interior.
Predicts: Without a lane the button refuses as before. A lane clear of the button dispatches exactly one pan or swipe with the cross-axis coordinate at the panel quarter and the main-axis coordinates unchanged. The lane is recorded in the receipt. An obstructed lane refuses with the same reason codes as today. A mismatched lane or a lane on tap refuses before dispatch. No second contact, search or rerouting occurs.
Against: A lane bypasses the contact or bounds checks, an obstructed lane dispatches, Footwork chooses another lane by itself, or a default plan changes.
Refs: python/jevdual/mobile/gestures.py Screen.check_contact, tests/test_mobile.py test_start_point_excludes_other_recipients

## MPSLU1 · update · 2026-12-15 03:40
Resolves: MPSL1 = held
Observed: In tests/test_mobile_paced_lanes.py on simulated Android and iOS, a default scroll still sent the 450 pan with no declaration in the receipt. Explicit 100, 450, 1200 and 5000 reached the driver as the last pan argument and were declared. 0, 16, 99, 5001, 10000 and negative values, a duration on swipe or tap, and non-integer CLI values refused before dispatch. A legacy synthetic record exported the same intent and cue as before. Undeclared, mismatched, string, boolean, float, padded, out-of-range, duplicate-key, non-object and swipe declarations exported null intent and no cue. A declared matching value exported `requested_duration_ms` with the unchanged cue. The only failure during the run was a test reusing a single-use generation.
Inferred: The literal 450 was coupled to the plan and to export `_intent` only. Cue eligibility and the consistency check needed no change. The admitted range is a subset of what the pinned driver documents, so no new driver path is reached. Tests were written after the code, so no run shows the export check failing before the change.
Next: MPSL2 evidence from the same run.
Refs: 1a308b2f, tests/test_mobile_paced_lanes.py test_changed_duration_metadata_withholds_intent, test_legacy_default_export_is_unchanged

## MPSLU2 · update · 2026-12-15 03:40
Resolves: MPSL2 = held
Observed: A Button at the default start refused a scroll and both swipe directions with actionable_contact. Left, right, top and bottom lanes dispatched exactly one pan or swipe at the panel quarter with main-axis coordinates unchanged, and recorded the lane. An explicit center lane still refused. A Button, clickable or editable node, a clickable ancestor around the panel, a foreign node and a system bar node at the lane start refused with the existing codes. A lane on the wrong axis or on tap refused with invalid_lane. A left lane outside the 5% margin of a panel at the screen edge refused with unsafe_path while center and right dispatched. The existing mobile, export, notebook and mobile scenario tests and ruff passed.
Inferred: Moving only the cross-axis start leaves every admission check in the same order. The lane choice remains with the operator.
Next: Live pacing and lane use need an approved device run; this package ran none.
Refs: 1a308b2f, tests/test_mobile_paced_lanes.py test_obstructed_lane_keeps_existing_refusals, test_explicit_lane_moves_only_the_cross_axis, test_lane_outside_safe_interior_refuses

## MPSLS1 · summary · 2026-12-15 03:40
Established: `mobile do scroll` accepts an opt-in `--pan-duration-ms` from 100 to 5000 with 450 as the default, a subset of the pinned agent-device 0.22.0 `gesture pan` range of 16 to 10000. Scroll and swipe accept an explicit `--lane` across the motion axis. Default plans, receipts and exports are unchanged. Export accepts a non-450 pan only against a matching recorded declaration and labels the value as requested.
Uncertain: No device, simulator, driver or recording was run. Whether the requested duration produces the intended visual pace, and how app inertia or the driver's sampling affects it, is unmeasured. Both predictions held as written. They were conformance-shaped and predicted safely, with no observed failure before the change.
Decision: Keep the narrower range and explicit lanes. Widening the range or adding a duration to swipe needs a new pinned-driver review. Any automatic lane choice stays out of scope.
Refs: a8c78fee, 1a308b2f, docs/mobile-interchange.md, tests/test_mobile_paced_lanes.py
