# Skipping optional pixels on session look

## LNS1 · prediction · 2026-12-15 09:44
Hypothesis: Suppressing only the optional screenshot path on each look observation should disable native image requests while preserving fresh session evidence. The filmed browser bridge appears to ignore the path already, so this should only avoid directory and filename work there.
Test: Exercise the session CLI with isolated offline peers. Compare the bridge requests, app and target fields, saved observation, pending receipt and generation across opt-in and default looks, including repeated waits and protected observations. Check the real native request builder and browser snapshot route with synthetic driver replies.
Predicts: Native requests omit pixels for every opted-out observation and resume normal capture on the next default look. Browser semantic reads still run with no added pixel request. A fresh observation replaces the prior baseline and protected values stay withheld.
Against: A capture still occurs on the opt-out, a previous observation is reused, the next default changes, an existing refusal or withholding rule disappears, or the filmed browser path actually requests an image by default.
Refs: python/jevdual/session.py cmd_look and observe, python/jevdual/native.py NativeBridge.observe, python/jevdual/browser_driver.py BrowserBridge.observe, evals/film_take/host.py
