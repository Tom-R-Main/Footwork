# Rust client and contract crates

Footwork ships two Rust crates under [`jevdual/Cargo.toml`](../Cargo.toml) (edition 2024, MSRV 1.85):

- [`footwork-contracts`](../crates/footwork-contracts/src/lib.rs): plain Rust types, strict raw-byte JSON decoders, and an offline four-file recording-proof verifier. It carries zero Python or PyO3 linkage (`serde`, `serde_json`, and `sha2` only) and builds the standalone `footwork-verify` binary.
- [`footwork-client`](../crates/footwork-client/src/lib.rs): a `#![forbid(unsafe_code)]` local adapter over the installed `footwork` CLI, with zero external dependencies beyond `footwork-contracts`. It builds the standalone `footwork-ctl` binary and re-exports the core contract types and offline proof verifier so a Rust host can depend on one crate.

Offline contract decoding and take-proof verification run without Python. Live session observation, guarded actions, coordination, and take export require an installed `footwork` CLI.

## Architecture: one command owner

```text
Rust host / footwork-ctl
  └─ footwork-client (bounded child process, no shell, no std::fs)
       └─ footwork --json [--action-result] ...
            ├─ session claim + target binding
            ├─ coordination.sqlite + policy + grants + secrets
            ├─ driver dispatch + readback + settlement
            └─ authority.sqlite (when durable) + closed take export
                                                        │
                                          footwork-contracts / footwork-verify
                                            (offline structural proof check)
```

The installed `footwork` CLI remains the sole owner of desktop coordination, session state, policy checks, grants, secret resolution, input dispatch, and durable journaling. `footwork-client` enforces that boundary directly:

- **No session internals.** The library never reads `session.json` or `authority.sqlite`, never duplicates `~/.local/state/footwork/coordination.sqlite` locks, and uses no `std::fs` calls.
- **No text scraping or shell interpolation.** Commands run with explicit argument vectors and strict byte limits (`DEFAULT_TIMEOUT` 30 s, `DEFAULT_MAX_STDOUT_BYTES` 2 MiB, `DEFAULT_MAX_STDERR_BYTES` 256 KiB). Replies are decoded from raw stdout bytes without intermediate `serde_json::Value` maps so duplicate keys cannot slip through.
- **No silent retries or unsafe cleanup.** A spawned mutation is never retried automatically. Dropping a `SessionHandle` performs no I/O and never claims that OS input stopped or that a coordination reservation was yielded.
- **Redacted error surface.** `ClientError` `Display` and `Debug` omit raw stdout/stderr, untrusted CLI prose, typed text, secrets, and tokens, retaining only bounded error codes (`[a-z][a-z0-9_:-]{0,63}`).

See the [session core architecture revision](plans/footwork-session-core-r1.md) for the design rationale behind this split.

## Build, run, and embed

From `jevdual/`, build the two standalone release binaries with the checked-in lockfile:

```sh
cargo build --locked --release -p footwork-contracts --bin footwork-verify
cargo build --locked --release -p footwork-client --bin footwork-ctl
```

### Offline verifier: `footwork-verify`

[`footwork-verify`](../crates/footwork-contracts/src/bin/footwork-verify.rs) checks an exported four-file take directory (`take-binding.json`, `session.jsonl`, `pointer-gestures.jsonl`, `take-events.jsonl`) without Python or a live session:

```sh
footwork-verify "$EXPORT_DIR"
footwork-verify "$EXPORT_DIR" \
  --media "$CAPTURE/take.mp4" \
  --capture "$CAPTURE/take.capture.json" \
  --frames "$CAPTURE/take.frames.json"
```

Pass `--allow-non-private` only when inspecting test fixtures whose directory/file modes are wider than `0700`/`0600`; symlinks are still refused. Supply either all three external recorder paths or none.

Output is a `footwork.proof_verdict/1` JSON document on stdout that always carries `"structural_only": true`:

| Exit code | Meaning |
| --- | --- |
| `0` | Valid structural proof (`valid: true`, `backend: "rust_standalone"`, `take_id`, `clock`, `window_id`, line/action/gesture counts, `external_recorder_verified`, and SHA-256 `hashes`). |
| `4` | Proof rejected (`valid: false`, `error_kind` on stdout, `error: <kind>` on stderr; zero raw file contents or secrets). |
| `2` | Invalid CLI arguments (missing directory, unknown flag, or partial external recorder flags). |

The Python CLI exposes the same contract via `footwork [--json] take verify` using either the native `jevdual._core` bridge (`footwork_contracts::verify_take_proof_bytes` inside `py.detach`) or the pure-Python twin (`--backend pure` or `JEVDUAL_PURE_PY=1`). In the [W6 profiling study](../results/w6-rust-boundary-v1-20261216/report.md) (12 ABBA-paired repetitions on macOS arm64), the native bridge improved complete-workflow p95 latency by `2.90x` on `medium_take` (`4.348 ms` vs `12.587 ms`, peak RSS `1.031x`) and `3.25x` on `high_density_take` (`15.045 ms` vs `48.885 ms`, peak RSS `1.022x`), with 100% verdict agreement across pure Python, native PyO3, and standalone Rust on all clean and tampered fixtures.

### Typed CLI runner: `footwork-ctl`

[`footwork-ctl`](../crates/footwork-client/src/bin/footwork-ctl.rs) wraps `FootworkClient` and `verify_take_proof` for scripts or host supervisors that want strict envelope checking without linking Rust directly:

```sh
footwork-ctl --footwork /path/to/footwork capabilities
footwork-ctl --session "$SESSION" start "Submit the form" --browser --url https://example.com
footwork-ctl --session "$SESSION" look
footwork-ctl --session "$SESSION" click 12 --snapshot-id "$SNAP" --request-id req-1
footwork-ctl --session "$SESSION" status
footwork-ctl --session "$SESSION" stop
footwork-ctl --session "$SESSION" done --no-judge
footwork-ctl take-verify "$EXPORT_DIR"
```

Global options: `--footwork <EXE>` (defaults to `FOOTWORK_BIN`, then `footwork` on `PATH`), repeatable `--prefix-arg <ARG>`, `--session <DIR>`, `--durable`, and `--timeout-ms <MS>`. Subcommands cover `capabilities`, `start`, `look`, `preflight`, `click`, `type`, `scroll`, `enter`, `drag`, `key`, `hotkey`, `status`, `stop`, `done`, `control-status`, `take-begin`, `take-end`, `take-export`, and `take-verify`. Replies are compact JSON on stdout with exit codes `0` (ok), `4` (refused action or invalid proof), `2` (bad arguments), and `1` (transport or client error).

### Embedding in Rust

Add a path dependency on `footwork-client` for live CLI control plus offline proof checking, or on `footwork-contracts` alone for pure contract decoding and offline verification:

```toml
[dependencies]
footwork-client = { path = "jevdual/crates/footwork-client" }
# Or contracts + offline verifier only (no subprocess runner):
# footwork-contracts = { path = "jevdual/crates/footwork-contracts" }
```

Configure `ClientConfig::new("/path/to/footwork")` (or resolve from `FOOTWORK_BIN` / `PATH` via the client discovery helper) with optional `.with_base_args(...)`, `.with_timeout(...)`, and stdout/stderr byte caps before calling `FootworkClient::new(config)`.

## End-to-end Rust lifecycle

Every live session follows the same guarded sequence: negotiate capabilities, bind or start a session, observe, optionally preflight, submit one action at a time, stop or reconcile when needed, export and verify any recorded take, and close the session.

```rust,ignore
use std::path::Path;
use footwork_client::{
    ActionOp, ClientConfig, FootworkClient, Phase, PreflightOutcome,
    ProofVerifyOptions, SessionBinding, StatusQuery, SubmitOutcome,
    verify_take_proof,
};

let client = FootworkClient::new(ClientConfig::new("footwork"))?;

// 1. Negotiate capabilities before issuing guarded commands.
let caps = client.capabilities()?;
assert!(caps.supports_action_result_op(ActionOp::Click));

// 2. Start a fresh session or attach to an existing one.
let (_started, handle) = client.start_session(start_request)?;
// Or attach to an existing session directory:
// let handle = client.attach(SessionBinding::ordinary("/path/to/session"))?;

// 3. Observe fresh targets and capture a snapshot_id.
let view = handle.observe()?;

// 4. Optional read-only preflight before a filmed or constrained step.
if let PreflightOutcome::Blocked(report) = handle.preflight(Path::new("shot-plan.json"))? {
    return handle_block(report);
}

// 5. Optional take bracket for filmed sessions, then guarded action submission.
let _start = handle.begin_take()?;
let outcome = handle.submit_click(click_request)?; // also submit_type, submit_scroll, submit_drag, ...
match outcome {
    SubmitOutcome::Action(action) if action.phase() == Phase::Refused => {
        // action.dispatched() == Some(false); inspect action.code() and re-observe.
    }
    SubmitOutcome::Action(action) if action.phase() == Phase::Pending => {
        // Handle latched reconciliation_required; reconcile before further mutations.
        let _status = handle.reconcile(&StatusQuery::default())?;
    }
    SubmitOutcome::Action(action) => {
        // Phase::Resolved or Phase::Replayed; inspect action.effect() and action.dispatched().
    }
}

// 6. Close and export a filmed take, then verify the proof offline without Python.
let _end = handle.end_take()?;
let exported = handle.export_closed_take(&export_request)?;
let verified = verify_take_proof(&exported.output, &ProofVerifyOptions::default())?;

// 7. When interrupting active work instead: stop latches the handle (ack != settlement),
//    while status() and reconcile() stay open for inspection.
// let stop_ack = handle.request_stop(None)?;
// let status = handle.reconcile(&StatusQuery::default())?;

// 8. Close the session once custody checks are clear.
let _closed = handle.done(done_request)?;
```

Inspect [`crates/footwork-client/src/lib.rs`](../crates/footwork-client/src/lib.rs) and [`crates/footwork-contracts/src/lib.rs`](../crates/footwork-contracts/src/lib.rs) for exact request struct fields and decoders. Key lifecycle contracts:

| Step | Method(s) | Contract |
| --- | --- | --- |
| Capability discovery | `capabilities()`, `refresh_capabilities()` | Decodes `footwork --json schema do`. Older CLIs that omit `data.action_result` or `data.stop`, or advertise only `do click` and `status`, decode with absent capabilities so unsupported ops fail pre-spawn with `ClientError::UnsupportedCapability`. |
| Session binding | `start_session(...)`, `attach(SessionBinding)`, `attach_with_capabilities(...)` | `SessionBinding::ordinary(dir)` vs `SessionBinding::durable(dir)` controls durable token and reconcile eligibility; `with_expected_session_ref(...)` rejects replies from a mismatched session. |
| Observation | `observe()`, `observe_with(&ObserveOptions)` | Runs `footwork --json look --format json`; read-only and valid while a session is stopped or awaiting reconciliation. |
| Shot preflight | `preflight(plan_path)` | Read-only `shot_preflight/1` check returning `PreflightOutcome::Ready` or `PreflightOutcome::Blocked` (including exit `2` / `4` structured blocks). Never grants access; repeat after scroll, navigation, or layout change. |
| Guarded submission | `submit(...)`, `submit_click`, `submit_type`, `submit_append`, `submit_enter`, `submit_scroll`, `submit_hover`, `submit_drag`, `submit_key`, `submit_hotkey`, `submit_menu`, `submit_navigate` | Capability-gated per `ActionOp` (`footwork.action/1`). Enforces one in-flight mutation per handle (`MutationInFlight`) and per-handle `request_id` payload-conflict detection (`RequestIdConflict`). Returns `Ok(SubmitOutcome::Action(..))` for structured refusals and pending projections even on nonzero CLI exit codes. |
| Cooperative stop | `request_stop(Option<&str>)` | Capability-gated (`footwork.stop/1`). Writes the atomic `0o600` stop latch and revokes active coordination tokens, marks the handle stopped (`SessionStopped` for subsequent mutations), and leaves `status()` / `reconcile()` open. |
| Status & recovery | `status(&StatusQuery)`, `reconcile(&StatusQuery)`, `clear_reconciliation_after_inspection()`, `control_status()`, `control_recover(token, input_cleaned)` | Reads session/journal and coordination state without sending input. `control_recover` refuses pre-spawn unless `input_cleaned == true`. |
| Take ledger & proof | `SessionHandle::{begin_take, end_take, export_closed_take}`, `FootworkClient::verify_take_proof_via_cli(...)`, `verify_take_proof(...)` | Brackets and exports the private four-file proof (`0700` dir, `0600` files). Verification checks digests, schemas, monotonic clocks, window bounds, and secret-block absence; it reports `structural_only: true` and does not decode video frames. |
| Session close | `done(...)` | Runs custody checks before closing the session. Offline `--no-judge` closure records `band: "not_judged"` rather than verified completion. |

## Recovery semantics

### `may_have_dispatched`

Both `ActionResult::may_have_dispatched()` and `ClientError::may_have_dispatched()` err toward uncertainty:

- On `ActionResult`, `may_have_dispatched()` returns `false` **only** when `dispatched()` is `Some(false)`. Both `Some(true)` and `None` (unknown) return `true`.
- On `ClientError`, pre-spawn rejections (`InvalidConfig`, `InvalidRequest`, `UnsupportedCapability`, `SessionStopped`, `ReconciliationRequired`, `ReconciliationNotInspected`, `ReleaseUncertain`, `MutationInFlight`, `RequestIdConflict`, and `PreLaunch`) keep `may_have_dispatched() == false` and do not latch reconciliation.
- Any post-spawn mutation failure (`PostSpawn`: `Timeout`, `OutputLimitExceeded`, `WaitFailed`, `SignalTerminated`, `MissingActionResult`, `InvalidReply`, `ExitCodeMismatch`; or `SessionRefMismatch` during a mutation) reports `may_have_dispatched() == true` and latches `reconciliation_required`.

### `reconciliation_required` latch and stop settlement

`SessionHandle` latches `reconciliation_required = true` whenever a mutation fails post-spawn, whenever a reply resolves to `Phase::Pending`, or whenever `request_stop` returns `StopSettlement::Pending` (because stop acknowledgment means the latch was written and active tokens revoked, not that an in-flight command has finished releasing input).

While latched, `submit_*` and `begin_take` refuse locally with `ClientError::ReconciliationRequired`. Recovery is explicit:

1. Call `handle.reconcile(&query)` to inspect authoritative ordinary or durable status without dispatching input.
2. Check whether `status.has_pending_or_unresolved()` or `status.release_uncertain()` is still true, and check `control_status()` for orphaned coordination requests.
3. Call `handle.clear_reconciliation_after_inspection()` only after inspecting status. The call fails with `ReconciliationNotInspected` if `reconcile()` was not run since the latch was set, and fails with `ReleaseUncertain` if status reports uncertain pointer or key release (verify physical input state and run `control_recover(token, true)` before clearing external desktop claims).

### No automatic retry

Neither `footwork-client` nor `footwork-ctl` retries a spawned mutation after timeout, signal death, truncated stdout, `Phase::Pending`, `Effect::Partial`, `Effect::SuspectedNoop`, or `Effect::Unverifiable`. Re-observe the target, inspect status, and let the host decide whether a new request is safe.

### Durable `--token` replay vs ordinary sessions

| Mode | Session binding | `--token` / `--operation` / `--reconcile` | What happens after a lost reply |
| --- | --- | --- | --- |
| **Durable** (`--authority /abs/authority.sqlite`) | `SessionBinding::durable(dir)` | Permitted. Replaying the same `--token` with identical arguments returns `Phase::Replayed` with the original `operation_id` and `dispatched` state without touching the app; changing arguments under the same token conflicts. | Query `reconcile(&StatusQuery::for_operation(id).with_reconcile(true))`. Any unresolved operation blocks all new mutations across the authority domain until reconciled ([durable native operator guide](durable-native-operator.md)). |
| **Ordinary** (no `--authority`) | `SessionBinding::ordinary(dir)` | Rejected pre-spawn with `ClientError::InvalidRequest`. `request_id` provides handle-local conflict detection only, never server-side idempotency. | Inspect `reconcile(&StatusQuery::default())` and re-observe the app. Never re-submit a mutation to look up what happened. |

## Optional R4 features (`annotations` and `sync`)

`footwork-contracts` defines two additive Cargo features, both enabled by default (`default = ["annotations", "sync"]`) with zero new crate dependencies and zero input or execution authority:

- **`annotations` (`footwork.annotation/1`)**: presentation-only canvas and display-scoped annotations (`AnnotationCanvas`, `AnnotationOp`, `OverlayRenderer`, streaming `InkStroke` requiring `InkPhase::End` before commit, finite geometry bounded by `MAX_ANNOTATION_COORDINATE`, strict separation between `RgbaColor` and `TextStyle`) plus `HostShortcutRegistry` with explicit `ShortcutWithdrawalReceipt` when an optional shortcut helper disappears.
- **`sync` (`footwork.preview/1`, `footwork.sync/1`)**: read-only coalescing preview stream (`PreviewReader`, `MAX_PREVIEW_FRAME_BYTES` 4 MiB) isolated from ordered bounded FIFO control replies (`PreviewControlChannel`, explicit `ChannelClosureReceipt`) and revision-bound SHA-256 atomic chunked state transfer (`StateTransferStager`, up to 32 MiB and 10,000 chunks, no mutation replay across restart).

Both features can be withdrawn independently without affecting core contract decoding, `footwork.action/1`, `footwork.stop/1`, `footwork.proof_verdict/1`, `footwork-verify`, or `footwork-client`:

```sh
cargo test -p footwork-contracts --no-default-features --locked
cargo test -p footwork-contracts --no-default-features --features annotations --locked
cargo test -p footwork-contracts --no-default-features --features sync --locked
```

## Qualification boundaries

Test coverage and live qualification are distinct. Keep the three environments separate when deciding what a check proves:

- **Simulated and offline suites (`FOOTWORK_LIVE=0`):** Cargo workspace tests (`footwork-contracts`, `footwork-client`), cross-language R1/R2 E2E gates ([`tests/contract/test_r1_r2_e2e.py`](../tests/contract/test_r1_r2_e2e.py)) against the simulated Mac world, and pure-vs-native proof equality tests ([`tests/equality/test_take_proof.py`](../tests/equality/test_take_proof.py)). These verify wire parity, refusal paths, post-spawn reply loss, reconciliation latching, secret redaction, and offline structural proof agreement. They do not qualify live OS accessibility drivers, real window geometry, video encoding, or power-loss durability.
- **Live headless browser:** Owned Chrome/Chromium sessions (`footwork start --browser` and the light-profile [`footwork browser cdp`](owned-cdp.md) route) exercise real browser envelopes and DOM targets without desktop permissions, within each route's stated limits (for example, `browser cdp` currently restricts mutations to guarded button activation with typing disabled and requires reconciliation to establish effects).
- **Live desktop (macOS and Linux):** Native macOS apps require host Accessibility permission and app-specific observation/readback; durable `--authority` sessions remain native-only. Linux native control stays preview-scoped (dedicated X11 `Mousepad` and narrow Hyprland Writer workflows, with shared Linux foreground control unqualified; see [Linux qualification](linux-support.md)). In every environment, `structural_only: true` on a take proof checks digests, schemas, clocks, window bounds, and secret-block absence — never decoded video frames or task completion.

## Related documentation

- [Structured action, stop, and proof results](action-result.md)
- [Unified CLI and install profiles](unified-cli.md)
- [Coordinating operators on a shared desktop](desktop-coordination.md)
- [Durable native operator sessions](durable-native-operator.md)
- [Take export format](take-export.md)
- [Rust boundary rules](rust-boundary.md) and [W6 profiling study](experiments/w6-rust-boundary-v1.md)
