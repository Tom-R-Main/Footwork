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
