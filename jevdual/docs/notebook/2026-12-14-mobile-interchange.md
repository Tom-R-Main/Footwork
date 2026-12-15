# Private mobile receipt interchange for postproduction

## FWMX1 · prediction · 2026-12-14 22:32
Hypothesis: A versioned projection of an existing mobile journal can preserve client-call uncertainty and explicit gesture intent without copying app content, identifiers, custody state or inferred touch contacts.
Test: Export scripted Android and iOS session receipts twice, including interrupted, refused, cancelled, missing, old and malformed records. Exercise the existing public mobile commands with a scripted driver and export the resulting receipts. Check byte stability, allowlisted fields, geometry, negative markers, client clock ordering, source journal integrity and private output permissions.
Predicts: Equivalent inputs produce byte-identical output. Only explicitly planned points in a valid viewport are normalized. No live call or custody transition occurs and malformed or missing evidence stays visibly incomplete.
Against: A raw identifier, text, location, untrusted description or synthetic touch escapes into output, a read changes custody, or a missing/unknown operation appears confirmed.
Refs: python/jevdual/mobile/; tests/test_mobile_export.py; Glidex Sources/GlidexCore/GestureRecording.swift

## FWMX2 · prediction · 2026-12-14 22:32
Hypothesis: Separate timestamped intent cues can be admitted only when host-clock calibration, complete command geometry and successful readback support them, without reading or replacing raw video.
Test: Vary origin, uncertainty, duration, viewport, outcome and the presence of numeric plans. Exercise existing output paths, symlinks and a partial-write failure. Compare cue time bounds with the enclosing client interval and supplied calibration error.
Predicts: Only confirmed numeric gestures with complete calibrated intervals get caption cues explicitly labeled as intent. Inadequate calibration and missing or conflicting evidence withhold cues. Original media and existing output stay unchanged.
Against: An uncalibrated cue or out-of-range interval is emitted, intent is represented as measured touch, a raw video path is opened or an existing file is overwritten.
Refs: agent-device docs/adr/0024-screen-recording-provable-signal.md; tests/test_mobile_export.py

## FWMXU1 · update · 2026-12-14 22:37
Resolves: FWMX1 = held
Observed: test_export_real_mobile_receipts_without_driver_access used the actual mobile CLI with scripted agent-device replies, then removed the launcher. Repeated exports had identical bytes, unchanged authority bytes and modification time, and no further driver calls. Selection and evidence tests preserved missing, pending, unknown, refused and cancelled states without private content.
Inferred: The versioned projection is usable after the driver closes. Command endpoints can convey requested motion. A ref-only request cannot safely produce a coordinate.
Next: Keep delivery and review authority exclusively in the source journal.

## FWMXU2 · update · 2026-12-14 22:37
Resolves: FWMX2 = held
Observed: test_calibrated_cues_round_outward_and_leave_media_untouched enclosed the supplied timing bracket and error bound. Negative controls withheld unsupported cues. Partial-write and destination-replacement tests kept pre-existing files intact. Mobile, CLI and notebook checks passed together after 5e286087.
Inferred: A separate intent caption track is possible without access to raw media. Test inputs establish the interval calculation but do not certify any recorder's clock mapping.
Next: Only admit cues with a mapping from the actual capture.

## FWMXS1 · summary · 2026-12-14 22:37
Established: 5e286087 adds a private read-only timeline and optional calibrated WebVTT to mobile export. The prior mobile action commands and journal schema remain unchanged.
Uncertain: This package did not use a live device, a capture clock or a DemoGeek importer. The resulting sidecars contain requested intent and host call intervals, with no measurement of physical contacts or rendered frame timing.
Decision: Hand off the sidecar contract for consumer integration. Keep missing geometry, calibration or observation explicit and never synthesize touch samples.
Refs: 5e286087; tests/test_mobile_export.py; docs/mobile-interchange.md
