# Read-only shot preflight

## FWPF1 · prediction · 2026-12-14 22:10
Question: Can a bounded shot report distinguish real session and target blockers without invoking dispatch or persisting a new observation?
Hypothesis: Reading the pinned binding through existing observation and admission guards, with separate observation, interaction, verification and filming judgments, will expose missing permission and stale targets without granting authority. Screens after an action require new evidence.
Test: Instrument simulated native, Wayland, owned browser and headless routes, malformed and ambiguous steps, changed targets, missing grants, unavailable filming and a disposable local Chromium document. Compare bytes and app event counters, fail on dispatch, screenshot, authority or receipt writes, and check output for a private marker.
Predicts: A currently observed safe target has a qualified route. An unbound, ambiguous or unavailable target blocks or stays unknown, and later screens cannot inherit verified readiness. No app event, new authority, checkpoint, desktop claim or sensitive label appears.
Against: An unsupported route is called available, the first blocker lacks a safe next step, the preflight alters state or inputs, or output contains a raw target, path, exception or private field value.
Refs: FWPW1 in docs/notebook/2026-12-14-portable-workflows.md, python/jevdual/session.py, python/jevdual/filmed_scroll.py
