# Mobile driver recovery disclosures

## FWMR1 · prediction · 2026-12-15 00:03
Hypothesis: The Android driver can disclose app recovery on a successful command or its following read. The current adapter ignores that warning and can confirm an effect on a replacement app instance. A read carrying the same warning can leave a generation usable for another action.
Test: Inject pinned agent-device 0.22.0 readiness warnings into scripted JSON success and error envelopes, including composed warnings and nested error details. Run the actual mobile command parser, journal, transport decoder and observer with only simulated subprocesses. Exercise start, look, fresh preflight reads, action reply and delayed readback. Compare an otherwise exact visible change, a clean negative admission and conflicting evidence. No live drivers, network or devices.
Predicts: At least one disclosed recovery initially escapes a guard. A disclosure before the requested mutation must refuse the operation and retire the affected live grant. A disclosure after possible input must leave an unknown, review-required operation, without another input or readback poll. A failed start grants no session.
Against: Existing checks already fence all cases, stale custody remains usable afterward, any command replays, or ordinary explicit no-send outcomes become uncertain without contradictory evidence.
Refs: 594c2a53, python/jevdual/mobile/driver.py, python/jevdual/mobile/__init__.py, python/jevdual/mobile/journal.py, agent-device 2978c592c987 packages/daemon/src/execution/android-system-dialog.ts, contracts/fixtures/dispatch-disclosure.json

## FWMR2 · prediction · 2026-12-15 00:03
Hypothesis: Exact recovery disclosures can be classified from bounded driver metadata without consulting accessibility field content or persisting warning messages.
Test: Add private sentinels to nested and composed warnings, unrelated warnings, ordinary labels and error messages. Check CLI, database bytes, status and offline export. Retain the existing dispatch and failed-session tests as controls.
Predicts: Only an authoritative recovery disclosure blocks the route. Unrelated warnings and an identical phrase in a user-controlled label do not change an ordinary operation. The resulting diagnostic uses a fixed code. Warning text never appears in the source journal, output or interchange.
Against: A missing or opaque disclosure is reported as a known recovery, a false positive blocks ordinary input, or any untrusted warning crosses the operator boundary.
Refs: tests/test_mobile.py, tests/test_mobile_export.py, docs/mobile-reference-patterns.md
