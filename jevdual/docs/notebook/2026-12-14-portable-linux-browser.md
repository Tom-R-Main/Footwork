# Isolated X11 browser qualification

## FWLB1 · prediction · 2026-12-14 23:10
Hypothesis: A full Chromium binary with forced accessibility on a local, network-detached Xvfb desktop can supply an owned web area, scene geometry and a visible Open button via Footwork. The motion dependency may be absent from this minimal Linux environment.
Test: Install a Linux arm64 Chromium build and the pinned CDP dependencies inside the dedicated Ubuntu container. Bind a fresh profile to a single local visible_filter page and query independent X11 and browser dimensions, production AT-SPI geometry and the browser menu from a named source archive.
Predicts: Headful Chromium is available, the owner is unambiguous, the web-area dimensions agree with the viewport at scale one and the target is fully visible. The proof records any unavailable Linux planner separately.
Against: Package or startup failure, ambiguous owner, missing or unstable AT-SPI web area, mismatched scale or dimensions, clipped target or blocked page.
Refs: docs/experiments/portable-linux-browser-v1.md, tests/test_film_battery_browser.py, python/jevdual/linux_filmed.py

## FWLB2 · prediction · 2026-12-14 23:10
Hypothesis: Given native planner availability, a fully admitted visible_filter gesture will be recorded through XTest and followed by exactly one independently verified filter change.
Test: Run the original scene, bounds, focus and hit checks, use the production browser action once, then check the pointer record, destination and fixture report independently. Move the window only after the outcome and check retained-scene invalidation.
Predicts: The complete production approach ends over the Open button, the real pointer and posted endpoint agree, the single effect is verified, and the old scene is refused after movement.
Against: Refused or undelivered input, partial record, endpoint divergence, ambiguous or duplicate effect, or accepted stale scene. A missing prerequisite leaves motion unassessed.
Refs: docs/experiments/portable-linux-browser-v1.md, python/jevdual/pointer_trace.py, evals/film_battery/

## FWLB3 · prediction · 2026-12-14 23:12
Hypothesis: The direct CDP adapter supports ordinary clicks while lacking the extra filmed locate contract. A missing direct-adapter locate can be distinguished from a geometry failure.
Test: On separate fresh local profiles and otherwise matched windows, run the registered direct filmed attempt and an ordinary click control. Use only a guarded, production Filmed.approach for a separate no-click control once the pinned planner is available.
Predicts: The direct filmed attempt refuses target_unlocated before input. The ordinary control produces one verified filter action. The move-only control has a complete pointer path without a filter change.
Against: The direct adapter provides filmed delivery, the ordinary action does not verify, or the production pointer path is incomplete or changes application state. Missing earlier prerequisites leave dependent checks unassessed.
Refs: docs/experiments/portable-linux-browser-v1.md, python/jevdual/effectors/cdp/operations.py, python/jevdual/browser_driver.py

## FWLBU1 · update · 2026-12-14 23:16
Resolves: FWLB1 = inconclusive
Observed: The headful Chromium package and verified pinned ARM64 driver installed. Docker reported no networks, mounts or published ports. The wrapper rejected startup before Xvfb because LinuxKit publishes inactive tunnel interfaces and bonding_masters alongside loopback in sysfs. Loopback alone had IFF_UP, a configured IPv6 address and no non-local route.
Inferred: Requiring precisely one sysfs entry overconstrains isolation without measuring active adapters. The first command produced no receipt or input.
Next: Check the actual interface flags, retain the separate empty routing table and Docker network checks, and reject unknown devices or any up non-loopback interface.
Refs: 55160de6, scripts/linux/portable_browser.sh, results/cua-linux-arm64-build-20261214/verification.json

## FWLB4 · prediction · 2026-12-14 23:16
Revises: FWLB1
Hypothesis: Requiring a confirmed up loopback and every known tunnel down will admit a fully disconnected LinuxKit guest. The fresh accessible Chromium web area can then be checked against the fixture viewport.
Test: Add positive and negative sysfs interface checks, including a non-loopback interface with IFF_UP, then run the same direct archived arm with no Docker networks or host mounts.
Predicts: A detached guest opens Chromium headfully, reports one matching owner and web area, and reaches the visible target and scene guard.
Against: Any accepted active external interface, a blocked disconnected guest, ambiguous browser ownership, missing web area or mismatch at unit scale.
Refs: 55160de6, docs/experiments/portable-linux-browser-v1.md

## FWLBU2 · update · 2026-12-14 23:17
Resolves: FWLB4 = failed
Observed: The production native geometry matched the active Chromium client and decorations on a fresh headful profile, and a wrong PID was rejected. Browser geometry failed with linux_web_area_unavailable from an underlying AXError in _read_web_area_atspi. No movement or page action ran.
Inferred: The first issue is now inside accessibility inspection. The exported source site alone cannot distinguish an unimplemented method from stale identity or a deadline.
Next: Preserve the underlying fixed code and static source locations and inspect roles and frames independently only after a production refusal.
Refs: 949d9325, results/portable-linux-browser-v1-20261214/cdp-filmed-949d9325.json

## FWLB5 · prediction · 2026-12-14 23:17
Hypothesis: Chromium can publish a matching AT-SPI document even if querying the full tree through the strict adapter encounters an unsupported method or stale node.
Test: Attach a bounded, text-free observer of frame and web roles through GI on refusal only. Preserve the production AXError code and internal static source locations. Re-run the same named direct setup.
Predicts: A stable in-process document is independently observable with viewport-matching bounds and the failure site identifies one rejected accessibility method or node.
Against: Missing document, absent matching frame, no consistent owner, a timeout or a healthy production pass.
Refs: 949d9325, python/jevdual/linux_filmed.py, docs/experiments/portable-linux-browser-v1.md

## FWLBU3 · update · 2026-12-14 23:18
Resolves: FWLB5 = failed
Observed: The DBus error originates in GetNameOwner on the registry itself, before the first app traversal. The independent observer exited without a document projection. Chromium supplied a valid unit-scale fixture viewport.
Inferred: A bare Openbox session can open a private accessibility bus without an active registry or enabled screen reader. The renderer switch alone does not establish a functioning desktop accessibility service.
Next: Enable the private session's AT-SPI status properties, activate the registry and verify ownership before launching Chromium.
Refs: 11664592, results/portable-linux-browser-v1-20261214/cdp-filmed-11664592.json

## FWLB6 · prediction · 2026-12-14 23:18
Revises: FWLB5
Hypothesis: Explicit initialization of AT-SPI in the fresh non-user session can supply a real registry owner and Chromium document on the isolated X server.
Test: Through the container session bus, enable toolkit and screen-reader status, verify each property, start the accessibility registry through its registered service and verify the root owner before Chromium. Keep all original scene, geometry, action and motion requirements. Project any observer exception to a code only.
Predicts: GetNameOwner succeeds on the registry, the browser application is present and one visible document has the exact fixture viewport.
Against: No service owner, no Chromium AT-SPI client, mismatched geometry, refusal or ambiguity in the document tree.
Refs: 11664592, docs/experiments/portable-linux-browser-v1.md
