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
