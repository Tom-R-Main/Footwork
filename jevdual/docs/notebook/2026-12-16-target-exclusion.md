# Target Exclusion & DemoGeek Self-Window Protection (D11)

## TEX1 · prediction · 2026-12-16 15:44
Question: Can a Footwork session or direct CLI entrypoint bind to or observe an excluded target (by bundle ID `com.demogeek.desktop`, PID, Linux WM_CLASS, app name, or DemoGeek host process ancestry) before any input/AX/window call?
Hypothesis: Enforcing a monotonic (union-only) `ExclusionPolicy` composed from CLI flags, `FOOTWORK_EXCLUDE_*` env vars, persisted `SessionState.excluded_targets`, and process-ancestry host detection at `cmd_start`, `bind`, `NativeBridge`, `cmd_run`, `cmd_menu`, and `cmd_preflight` refuses every excluded target pre-dispatch with exit code `4`, structured error code `excluded_target`, and zero driver/AX dispatches, while leaving non-excluded targets and browser-mode Footwork Chrome unaffected.
Alternatives: Checking only `--app` at `start` would miss `--pid`-only binds, display-name aliases, reused `session.json` directories created outside DemoGeek, and post-start env clearing.
Test: Unit and scenario tests in `tests/test_target_exclusion.py` covering `start` (by `--app`, `--pid`, `bundle_id`, Linux `WM_CLASS`, and host ancestry), `do`/`look` on an existing session targeting an excluded app, `do` after clearing `FOOTWORK_EXCLUDE_*` env vars on a session started with exclusions, direct `NativeBridge` calls, and malformed `FOOTWORK_EXCLUDE_PIDS` fail-closed rejection.
Predicts: Every excluded bind, observe, or dispatch exits `4` with JSON error code `excluded_target` and `dispatched: False` (zero driver action calls); malformed exclusion env vars fail closed before dispatch; non-excluded apps and browser-mode Chrome continue to pass existing suites.
Against: Any excluded target reaches `get_window_state`, `act`, `key`, `hotkey`, `menu`, `drag`, or `new_window`; or an exclusion returns exit `0` or `7` instead of `4`; or non-excluded apps/Chrome are falsely refused.

## TEX2 · prediction · 2026-12-16 15:44
Question: Can standalone real-pointer commands (`drag-points`, `glide`) post pointer events onto an excluded window either by naming it in `--app` or by targeting screen coordinates currently covered by an excluded window?
Hypothesis: Checking the active `ExclusionPolicy` against both the requested `--app`/session identity and the live hit-test `TargetIdentity` (PID, macOS bundle ID, Linux WM_CLASS/app name) before claiming desktop or posting any move prevents pointer delivery onto an excluded window even when `--app` names a different application.
Alternatives: Relying solely on `same_app(found, app)` allows `--app DemoGeek` to proceed when DemoGeek covers the point, and misses bundle-ID/PID exclusions when display names differ.
Test: Unit tests in `tests/test_target_exclusion.py` for `point_drag.cmd_drag_points` and `glide.cmd_glide` with both `--app DemoGeek` and `--app Safari` where the hit test resolves a window with `bundle_id="com.demogeek.desktop"` or an excluded Linux `WM_CLASS`/`pid`.
Predicts: Both commands refuse before posting any motion (`moves_posted == 0`, `approach_moves == 0`, `pressed is False`) with exit code `4` and JSON `code == "excluded_target"`.
Against: Any pointer move or press is posted, or the refusal returns `point_covered`, exit `0`, or exit `5` instead of `excluded_target` with exit `4`.

## TEX3 · prediction · 2026-12-16 15:44
Question: When Footwork is spawned directly by DemoGeek (`FootworkRunner`, which clears env in `app/src/footwork/process.rs`) or by an in-app sub-CLI descending from DemoGeek, does process-ancestry detection automatically enforce DemoGeek self-window exclusion?
Hypothesis: Walking the parent process chain (`ppid` upward) and recognizing `com.demogeek.desktop` (via macOS `NSRunningApplication` or outer `.app/Contents/Info.plist`) or DemoGeek executable basenames (`demogeek`, `demogeek-shell`, `demogeek-desktop`) activates self-window exclusion for `com.demogeek.desktop`, the matched ancestor PID, and Linux `WM_CLASS` tokens without requiring env vars and without false-positiving on unrelated shell launches.
Alternatives: Relying only on `FOOTWORK_EXCLUDE_*` env vars leaves DemoGeek `main` @ `487a30d6` and env-scrubbing sub-CLIs unprotected until DemoGeek adds env injection.
Test: Hermetic ancestry tests in `tests/test_target_exclusion.py` injecting macOS `.app` bundle ancestor, Linux `demogeek-shell` ancestor, multi-hop sub-CLI grandchild (`DemoGeek -> codex -> footwork`), and unrelated shell ancestor (`Terminal -> zsh -> footwork`).
Predicts: All three DemoGeek ancestry shapes activate `excluded_target` protection for DemoGeek's bundle ID, ancestor PID, and Linux `WM_CLASS`; the unrelated shell ancestor produces an empty host exclusion policy.
Against: Grandchild processes fail to detect DemoGeek, or unrelated host shells falsely exclude targets.

## TEXU1 · update · 2026-12-16 15:54
Resolves: TEX1 = held
Observed: Commit `dc63f86d` adds `jevdual/target_exclusion.py` (re-exported via `footwork.guard`) and wires monotonic exclusion checks into `session.py`, `native.py`, `cli.py`, `preflight.py`, and `agent_cli.py`. `tests/test_target_exclusion.py` (31 tests) passed, plus 1,127/1,127 tests across `test_session_scenarios.py`, `test_session.py`, `test_drag_points.py`, `test_drag.py`, `test_preflight.py`, `test_agent_cli.py`, `test_cli.py`, `test_native.py`, `test_linux_native.py`, `test_footwork_package_identity.py`, `test_q8_once_only_locks.py`, `test_driver_boundary_decoupling.py`, `test_notebook.py`, and `tests/contract/`, plus 78 passed / 30 skipped across `test_filmed_session.py`, `test_linux_session.py`, `test_linux_pointer_seam.py`, and `test_visual_native.py`. `ruff check python evals tests scripts` passed with 0 errors. During testing, an initial regression in `test_session.py` caught a monkeypatched `_native_bridge` positional-only lambda; moving `exclusion_policy` attachment onto `_filmed()` preserved backwards compatibility while keeping `NativeBridge` protected. Auditing `SessionState.load` also surfaced `cmd_point` and `cmd_park` bypassing `bind()` on macOS, so both now call `_require_session_target_allowed()` before AX or pointer motion.
Inferred: Monotonic union of session-persisted, env, CLI, and host-ancestry exclusions enforces pre-dispatch `excluded_target` (exit 4) across bind, observe, session actions, direct `NativeBridge`, `menu`, `run`, `preflight`, `point`, and `park` without affecting non-excluded targets or existing tests.
Changes: `jevdual/python/jevdual/target_exclusion.py`, `jevdual/python/footwork/guard.py`, `jevdual/python/jevdual/native.py`, `jevdual/python/jevdual/session.py`, `jevdual/python/jevdual/cli.py`, `jevdual/python/jevdual/preflight.py`, `jevdual/python/jevdual/agent_cli.py`, `jevdual/tests/test_target_exclusion.py`.
Next: Record TEX2 and TEX3 resolutions.
Refs: commit 24ebde86, commit dc63f86d, tests/test_target_exclusion.py

## TEXU2 · update · 2026-12-16 15:54
Resolves: TEX2 = held
Observed: `test_drag_points_refuses_excluded_app_and_excluded_hit_target` and `test_glide_refuses_excluded_app_and_excluded_waypoint_hit` in `tests/test_target_exclusion.py` passed (exit 4, JSON `code == "excluded_target"`, `pressed is False`, `approach_moves == 0`, `moves_posted == 0`) for both explicit `--app DemoGeek` and `--app Safari` when screen hit-testing resolves `bundle_id="com.demogeek.desktop"` or Linux `wm_class="demogeek-shell"`. All existing tests in `test_drag_points.py` and `test_drag.py` stayed green.
Inferred: Checking `ExclusionPolicy` against both the requested app/session identity and `point_drag.app_identity_at(point)` blocks pointer delivery onto excluded windows even when `--app` names another app.
Changes: `jevdual/python/jevdual/point_drag.py`, `jevdual/python/jevdual/glide.py`, `jevdual/tests/test_target_exclusion.py`.
Next: Record TEX3 resolution.
Refs: commit 24ebde86, commit dc63f86d, tests/test_target_exclusion.py

## TEXU3 · update · 2026-12-16 15:54
Resolves: TEX3 = held
Observed: `test_detect_host_exclusions_macos_bundle_direct_and_grandchild`, `test_detect_host_exclusions_linux_demogeek_shell`, `test_detect_host_exclusions_unrelated_shell_is_empty`, `test_detect_host_exclusions_generic_exclude_host_env`, and `test_start_auto_refuses_when_launched_from_demogeek_without_env` passed in `tests/test_target_exclusion.py`.
Inferred: Walking the parent process chain (`ppid` upward) activates DemoGeek self-window exclusion for `com.demogeek.desktop`, ancestor PIDs, and Linux `WM_CLASS` tokens even when env vars are cleared (matching DemoGeek `main` @ `487a30d6`), while leaving unrelated host shells unaffected.
Next: Open PR on `Tom-R-Main/Footwork`, watch CI/Codex review, and report the contract to DemoGeek coordination thread.
Refs: commit 24ebde86, commit dc63f86d, tests/test_target_exclusion.py

## TEXS1 · summary · 2026-12-16 15:54
Established: Footwork enforces a monotonic, fail-closed `ExclusionPolicy` returning exit code `4`, `error.code == "excluded_target"`, and `dispatched: False` before any driver, AX, or real-pointer dispatch. Exclusions compose strictly by union from `FOOTWORK_EXCLUDE_{BUNDLE_IDS,PIDS,WM_CLASSES,APPS,HOST}`, repeatable `--exclude-{bundle-id,pid,wm-class,app}` CLI flags, persisted `SessionState.excluded_targets`, and automatic process-ancestry detection for DemoGeek Studio (`com.demogeek.desktop`, `demogeek-shell`, `demogeek`, `demogeek-desktop`).
Uncertain: Live macOS/Linux Desktop runs inside a packaged DemoGeek.app bundle (with real `NSRunningApplication` / X11 `WM_CLASS` / Hyprland IPC) have not yet been executed in this offline worktree; hermetic unit and scenario doubles cover all code paths. Also, no prediction failed here because the requirement was a well-specified D11 safety guard; the two real implementation catches (`_native_bridge` test-double signature and macOS `cmd_point`/`cmd_park` bypassing `bind()`) were found and closed during full regression audit.
Decision: Ship via PR on `Tom-R-Main/Footwork` (`feat/exclude-self-window`) and notify DemoGeek's coordination thread of the exact env vars, flags, and `excluded_target` refusal contract (compatible with DemoGeek `main` @ `487a30d6`).
Refs: commit 24ebde86, commit dc63f86d, tests/test_target_exclusion.py
