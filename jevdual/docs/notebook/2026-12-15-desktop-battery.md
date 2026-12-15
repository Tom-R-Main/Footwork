# Actual CLI and isolated single-window development battery

## FWDB1 · prediction · 2026-12-15 05:09
Hypothesis: The Arch worker's signed Chromium build and ARM64 CUA wheel support an ordinary pinned browser session, preflight, real pointer motion and one observed click on the fully visible Orders control.
Test: Prepare the operator harness without changing the app or the production guards. Test receipt and capture controls offline, then run visible_filter on Harbor on a fresh offline VM and independently check the state and private silent video. No external judge or alternate controller.
Predicts: One held browser session, one dispatched click, a complete movement and a verified independent app result. The recorder and browser exit, custody is released, and the host can decode a changed picture.
Against: A dependency failure, stale or incorrect target, failed or extra dispatch, missing interaction evidence, wrong capture, nonempty reservation or contradictory verification.
Refs: docs/experiments/film-desktop-battery-v1.md, scripts/linux/arm_vm/worker_display.py, scripts/linux/portable_input.py

## FWDBU1 · update · 2026-12-15 05:12
Resolves: FWDB1 = failed
Observed: At 7055d214 fifteen offline controls passed. The VM stopped before browser startup with DBusErrorResponse at the accessibility stage. No input was attempted.
Inferred: The Ubuntu test helper requests ScreenReaderEnabled. This build of AT-SPI only exposes IsEnabled, as seen in the working native Writer VM.
Next: Use the same VM-specific registry startup as Writer, keeping the exact IsEnabled, registry-owner and page checks.
Refs: 7055d214, scripts/linux/arm_vm/writer.py, scripts/linux/portable_browser.py

## FWDB2 · prediction · 2026-12-15 05:12
Hypothesis: The guest-native setup can initialize the Arch accessibility registry and allow a normal held session.
Test: Repeat the same registered scenario on a new guest and committed revision. Require the original independent receipt, application result, recording and cleanup checks. Retain all unsuccessful attempts.
Predicts: Registry and Chromium start successfully and a single click is verified with the original checks.
Against: Any missing evidence, additional dispatch, error, changed app or failure of the independent checks.
Refs: FWDBU1, docs/experiments/film-desktop-battery-v1.md

## FWDBU2 · update · 2026-12-15 05:13
Resolves: FWDB2 = failed
Observed: At bfdeae80 the actual held session dispatched a single click with one confirmed receipt. The app oracle returned true with 32 browser moves. All 169 frames of the single H.264 track decoded. The supervisor returned JSONDecodeError and could not attest clean completion.
Inferred: The worker supervisor assumes stdout contains exactly one JSON object. A desktop activation peer can share the same output stream. The precise extra bytes were not retained.
Next: Use an exclusive result file in the new private VM home for this helper only. Suppress auxiliary stdout and reject missing, linked or wrong files.
Refs: bfdeae80, scripts/linux/arm_vm/worker.py, scripts/linux/arm_vm/battery.py

## FWDB3 · prediction · 2026-12-15 05:13
Hypothesis: A separate bounded result can preserve the outer supervisor decision without accepting incidental process output.
Test: Repeat the same registered scenario on a new guest and committed revision. Require the original independent receipt, application result, recording and cleanup checks. Retain all unsuccessful attempts.
Predicts: The same app, command and recording checks pass, with shutdown and final release also verified.
Against: Any missing evidence, additional dispatch, error, changed app or failure of the independent checks.
Refs: FWDBU2, docs/experiments/film-desktop-battery-v1.md
