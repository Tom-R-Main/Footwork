# Scratch window recorder adapter

## FWRC1 · prediction · 2026-12-14 22:43
Hypothesis: A single-tab, owned Chrome session and a fresh battery grant can identify a single macOS recording source without opening a second controller or recording other windows. A watchdog can reject observed ownership drift during a take.
Test: Offline doubles for the window inspector, browser catalog, session, fixture observations and recorder protocol. Change one binding at a time before start and during the take. Include private grants, secret names, a second tab, lost freshness, replaced windows and cancellation.
Predicts: Both scratch layouts admit the original window. An unqualified source never starts. Observed scope loss or cancellation stops capture and leaves no accepted output.
Against: A substitute window, page or process reaches capture, a private session proceeds, a changed grant remains accepted, or a withdrawn attempt publishes artifacts.
Refs: evals/film_battery/server.py, python/jevdual/browser_target.py, python/jevdual/session.py

## FWRC2 · prediction · 2026-12-14 22:43
Hypothesis: The native window-only recorder protocol can provide unmodified video with its host display clock and enough geometry to map pointer points, without rewriting frame rows or enabling any audio input.
Test: Simulate ordered and invalid helper replies, missing media, malformed or incomplete records, drift in effective settings, missing clock evidence and interrupted finalization. Check retention boundaries, lifecycle and geometry against the helper and verifier contracts offline.
Predicts: Only a matching, cleanly stopped recording with observed cursor, silent source, bounded geometry and coherent display ticks yields a private take directory. Repeated display ticks stay distinct from invented timestamps.
Against: Interrupted, mismatched, stale or malformed evidence is accepted, or the adapter has to synthesize presentation times to supply the contract.
Refs: DemoGeek capture-proto, capture-helper macOS window backend, verify-media

## FWRC3 · prediction · 2026-12-14 22:50
Hypothesis: A CUA connection-local tab handle can legitimately rotate between two operator commands while the CDP page, process, holder and window stay the same. Including that handle in the lifetime pin will falsely reject valid takes.
Test: Update only the local tab handle in a simulated open session, then substitute a page with the identical URL under a different persistent target ID.
Predicts: The first case fails before the correction and succeeds afterwards. The page replacement is always refused.
Against: The local handle can already refresh without invalidating the recording, or a foreign page survives the correction.
Refs: python/jevdual/session.py rebind logic, python/jevdual/browser_driver.py BrowserBridge.attach

## FWRCU1 · update · 2026-12-14 22:52
Resolves: FWRC1 = held
Observed: Simulated Harbor and Folio takes passed for both filter tasks and the combined journey. Scope negatives stopped before start or closed the helper's input and removed partial products. An idle caller's changed fixture generation also closed input without waiting for an action.
Inferred: The sampled custody checks can reject observed drift without dispatching input or attaching to a second controller. They cannot observe short-lived content between checks.
Next: Keep the operator's test environment isolated and fixture-only.
Refs: 4e7bc22c, 32d6615a, tests/test_film_recorder.py

## FWRCU2 · update · 2026-12-14 22:52
Resolves: FWRC2 = held
Observed: The synthetic stdio peer exercised native-shaped status, stop and readback. Identical display ticks were retained with distinct PTS. Requested-only settings, changed scale or window, invalid rows, missing stop, untrusted path and interrupted take produced no accepted bundle.
Inferred: The adapter can keep the helper's original frame records and compute the verifier's centered window mapping with no time interpolation. No desktop capture or media decode was performed here.
Next: Verify raw video, the actual cursor track, display ticks and readback on the operator's authorized Mac take.
Refs: 32d6615a, evals/film_recorder/protocol.py, tests/test_film_recorder.py

## FWRCU3 · update · 2026-12-14 22:52
Resolves: FWRC3 = held
Observed: The regression aborted on the refreshed handle before the page replacement. After removing the handle from the lifetime comparison, it reached the substituted page and rejected that new persistent ID even with an unchanged URL.
Next: Keep the persistent page and process pin across CUA reconnects.
Refs: f433cc3b, 32d6615a, tests/test_film_recorder.py::test_local_handle_refresh_is_not_page_replacement

## FWRCS1 · summary · 2026-12-14 22:52
Established: The operator context manager uses a single trusted native helper, enforces sampled scope, and accepts an original MP4 and frame and capture sidecars only after a matching readback and confirmed stream stop. The offline adapter and notebook tests and Ruff passed.
Uncertain: The offline doubles establish no live recording, video decode, cursor presence or viewer outcome. A standard Chrome window can show the temporary grant in the address bar. The operator must retain these files privately, retire the URL and exclude private workspaces.
Decision: Hand off the authorized live take to the operator. Preserve all independent action, effect and cinema checks.
Refs: 32d6615a, evals/film_recorder/README.md, docs/notebook/2026-12-14-portable-workflows.md
