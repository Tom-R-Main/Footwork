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
