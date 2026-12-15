# Skipping optional pixels on session look

## LNS1 · prediction · 2026-12-15 09:44
Hypothesis: Suppressing only the optional screenshot path on each look observation should disable native image requests while preserving fresh session evidence. The filmed browser bridge appears to ignore the path already, so this should only avoid directory and filename work there.
Test: Exercise the session CLI with isolated offline peers. Compare the bridge requests, app and target fields, saved observation, pending receipt and generation across opt-in and default looks, including repeated waits and protected observations. Check the real native request builder and browser snapshot route with synthetic driver replies.
Predicts: Native requests omit pixels for every opted-out observation and resume normal capture on the next default look. Browser semantic reads still run with no added pixel request. A fresh observation replaces the prior baseline and protected values stay withheld.
Against: A capture still occurs on the opt-out, a previous observation is reused, the next default changes, an existing refusal or withholding rule disappears, or the filmed browser path actually requests an image by default.
Refs: python/jevdual/session.py cmd_look and observe, python/jevdual/native.py NativeBridge.observe, python/jevdual/browser_driver.py BrowserBridge.observe, evals/film_take/host.py

## LNSU1 · update · 2026-12-15 09:47
Resolves: LNS1 = held
Observed: The four new offline tests initially failed at option parsing. With the switch, the native SDK inputs explicitly disabled screenshots and supplied no file on single and repeated reads, retaining the full tree. Both surrounding default reads requested capture. The simulated holder received identical browser calls in both modes. The same semantic reply yielded identical JSON observation data and a new session generation. A replacement tab was refused, unknown delivery stayed unverifiable, and the secret checks and session and app claims remained active.
Inferred: The pinned macOS and Linux get_window_state implementations both skip capture only with an explicit false flag and no file. The browser get_browser_state route already defaults to no image for semantic snapshots. Its session saves only path preparation here.
Next: Retain the switch as a per-invocation choice. Attribute no filmed browser PNG or latency saving to this change.
Refs: 6d9d3f27, tests/test_look_no_screenshot.py, vendor/cua-driver/native-source.tar.gz (platform-macos and platform-linux src/tools/get_window_state.rs, cua-driver-core/src/browser/tools.rs), python/jevdual/effectors/cua.py

## LNSS1 · summary · 2026-12-15 09:47
Established: The optional --no-screenshot argument on session look applies to each --until sample. The argument parser supplies the schema for look and its desktop and browser aliases. Focused offline CLI, session, browser, wait and notebook checks passed together.
Uncertain: Source inspection and simulated driver requests establish the capture decision. No live device, real browser, desktop, network, recorder or timing experiment was used.
Decision: Hand off the CLI change alone. Keep default look, action and inspection behavior and the observation format unchanged.
Refs: LNSU1, python/jevdual/cli.py, python/jevdual/session.py, tests/test_look_no_screenshot.py
