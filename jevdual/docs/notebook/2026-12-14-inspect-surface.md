# Read-only inspection of scoped browser and native surfaces

## FWSP1 · prediction · 2026-12-14 21:56
Question: Can one bounded observation distinguish nested and recycled targets without granting new input or revealing private content?
Hypothesis: Reading a pinned browser document in an isolated world and projecting scoped native accessibility evidence into a structural hierarchy can distinguish visible rows, containers and transient subtrees. An explicit cooperating renderer can supply the same bounded evidence without discovering a debugger.
Test: Exercise the live observation path on disposable local headless Chromium with nested same-origin and foreign frames, open and closed roots, repeated controls, clipped and recycled rows, menus, sheets and private markers. Use synthetic sessions and renderer and native transports to check binding, stale observations, truncation, malformed replies and refusal before or after authority changes. Check that no input or private content leaves the observer.
Predicts: The result identifies scope and ancestry for each visible target, changes with row reuse and transient dismissal, and withholds inaccessible or unproven content. Lost ownership, a replaced pin or window, an uncooperative renderer and bound violations fail closed or are explicitly incomplete, with no implicit retry or mutation.
Against: A stale or out-of-scope projection is returned as current, two distinct visible paths collapse, inaccessible or sensitive material appears in a receipt, or the observer needs arbitrary script input, new debug access or input dispatch.
Refs: python/jevdual/browser_session_holder.py, python/jevdual/browser_target.py, python/jevdual/session.py, docs/desktop-coordination.md
