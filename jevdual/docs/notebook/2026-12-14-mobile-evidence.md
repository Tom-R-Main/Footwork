# Mobile helper evidence, geometry and exported intent

## FWME1 · prediction · 2026-12-14 23:12
Hypothesis: The current mobile guard reads the top-level app, size and helper version but can overlook an explicitly foreign foreground window, unreliable helper tree, a nonzero viewport origin or a same-size orientation or scale change.
Test: Exercise the real mobile command path with isolated scripted agent-device snapshots. Keep the granted control and app stable while varying one helper or geometry fact before dispatch and on readback. Compare old replies without optional fields and verify no raw descriptions or helper identifiers escape.
Predicts: At least one contradictory helper or transform reaches a send or confirmation before the patch. Afterwards conflicting evidence withholds input before dispatch and leaves the single attempted delivery unknown afterwards. Ordinary zero-origin, unscaled requests remain compatible.
Against: All of these conflicts already stop, or preserving a compatible request requires admitting a conflicting window.
Refs: python/jevdual/mobile/gestures.py, python/jevdual/mobile/__init__.py, agent-device packages/platform-android/src/snapshot.ts and packages/kernel/src/snapshot-types.ts, Glidex Sources/GlidexCore/SimulatorAutomationTarget.swift

## FWME2 · prediction · 2026-12-14 23:12
Hypothesis: A confirmed row carrying contradictory readback geometry, helper version or dispatch evidence can still produce a timed cue because cue admission checks only the command viewport, host interval and outcome.
Test: Supply a confirmed synthetic journal row with each contradictory input independently and verify both command intent and cue eligibility. Compare a consistent current row and a legacy row with no additive metadata.
Predicts: A conflict currently admits a cue. With additional checks the exporter retains the original outcome and requested intent, withholds the conflicting cue, emits no provenance strings and continues to accept consistent legacy evidence.
Against: The prior exporter already withholds every conflicting cue or the fix changes earlier valid cue intervals, alters custody or leaks app or helper identity.
Refs: python/jevdual/mobile/export.py, tests/test_mobile_export.py, docs/mobile-interchange.md
