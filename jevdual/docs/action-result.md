# Read structured action, stop, and proof results

Check `footwork --json schema do` before requesting a projection. Look for `data.action_result.schema`
equal to `footwork.action/1` and verify that the specific command appears in `data.action_result.commands`
(older CLIs may omit `data.action_result` or advertise only `do click` and `status`). If support is
absent, inspect the session without submitting an action. The command owner still checks the target,
permissions and previous attempts at execution time.

`footwork.action/1` supports 11 `do` operations — `click`, `type`, `append`, `enter`, `scroll`,
`hover`, `drag`, `key`, `hotkey`, `menu`, and `navigate` — plus `status`. `do move`, `look`, `invoke`,
`-h`/`--help`, and surface-prefixed commands (`browser do ...`, `desktop do ...`) refuse
`--action-result` with exit `2` (`action_result_unsupported`).

For an action you already intend to perform, use the target and snapshot from the same observation:

```sh
footwork --json look --session "$session"
footwork --json --action-result do click "$target" --snapshot-id "$snapshot" --session "$session"
footwork --json --action-result do type "$field" "$value" --snapshot-id "$snapshot" --session "$session"
footwork --json --action-result status --session "$session"
```

Read `data.action` even on a nonzero exit. The outer `command_completed` reports only whether the
command exited with zero. `effect_verification` stays `not_asserted`. Neither field tells you whether
an application saved a change. Typed text, `{SECRET}` placeholders, URLs, and arbitrary free text
never appear in `data.action`; only allowlisted identifiers (`code`, `delivery`, `session_ref`,
`operation_id`, `action_id`, `take_id`, `snapshot_id`, `readback_snapshot_id`) are projected. Still
keep the original reply private, because other envelope fields can contain session data.

| `phase` | What the caller knows |
| --- | --- |
| `refused` | The owner established that it did not dispatch this action. Check the refusal code before making a new decision. |
| `resolved` | Read `effect` from the observation receipt. `confirmed` describes an observed change, not completion of the whole task. `partial`, `suspected_noop` and `unverifiable` are not permission to retry. |
| `pending` | The owner has no settled effect to report. Inspect the bound session and reconcile before more input. |
| `replayed` | A durable request matched an existing operation. `dispatched` describes that operation, not another dispatch. Use status for lookup, not a fresh submission. |

Only `dispatched: false` rules out dispatch. Treat a null or missing value, an invalid reply or a
missing projection as possible input after submission. A delivery report and an observed effect are
different evidence. A control can receive input and leave the window unchanged. Keep missing
identifiers absent. In particular, a session path is not an operation ID or a session reference.

A positive SDK acknowledgement count on a live click gives `delivery: "delivered"`. A route name
or dispatch flag alone does not. `status` projects any retained pending action among the 11 qualified
operations. With `--operation`, it must match that ID. A status reply with no `action` does not
establish what an earlier action did.

## Cooperative stop (`footwork.stop/1`)

Check `data.stop.schema == "footwork.stop/1"` in `footwork --json schema` or `schema do`
(`cooperative_pre_dispatch: true`, `cancellable_gestures: ["move", "drag"]`). Request a stop with:

```sh
footwork --json stop --session "$session" [--operation "$operation_id"]
```

`stop` atomically writes a private `0o600` stop latch inside the session directory (refusing symlinks)
and revokes active coordination tokens for that session without waiting for session, app, or desktop
claims. Acknowledgment is distinct from settlement: `acknowledged: true` records that the latch was
written and tokens were revoked, not that an in-flight command has stopped or released OS input. When
`settlement` is `"pending"` (rather than `"no_active_command"`), inspect `status` and `control status`
before assuming input has settled.

## Offline take-proof verification (`footwork.proof_verdict/1`)

Verify an exported four-file take directory offline without `--session` and without acquiring any
session, app, or desktop claim:

```sh
footwork --json take verify "$export_dir" \
  [--media "$capture/take.mp4" --capture "$capture/take.capture.json" --frames "$capture/take.frames.json"] \
  [--backend auto|native|pure] [--allow-non-private]
```

Supply either all three external recorder paths or none (partial flags or a missing directory exit `2`).
`--backend auto` (default) uses the native Rust bridge (`jevdual._core.verify_take_proof_flat`,
wrapping `footwork_contracts::verify_take_proof_bytes`) unless `JEVDUAL_PURE_PY=1` is set; `--backend pure`
forces the pure-Python twin (`jevdual._pure.take_proof`), and `--backend native` requires the compiled
extension. In the [W6 profiling study](../results/w6-rust-boundary-v1-20261216/report.md), the native
bridge ran `2.90x` faster at p95 on `medium_take` (`4.348 ms` vs `12.587 ms`) and `3.25x` faster at p95
on `high_density_take` (`15.045 ms` vs `48.885 ms`) with 100% verdict agreement on all clean and tampered
fixtures.

Every verdict reports `"structural_only": true`: passing (exit `0`, `valid: true`) checks file layout,
schemas, clocks, window geometry, secret-block absence, and SHA-256 digests, not decoded video pixels or
application success. Rejected proofs exit `4` with `error.code == "take_proof_invalid"`, `valid: false`,
and a safe `error_kind` (zero raw file contents or secrets).

## Where the evidence comes from

The [router](../python/jevdual/agent_cli.py) wraps the command result in envelope version `1`.
The table describes the underlying commands. Only the 11 qualified `do` operations and `status` accept
the `--json --action-result` prefix.

| Command | Structured data | Backend | Required state or permission | Delivery evidence | Effect evidence |
| --- | --- | --- | --- | --- | --- |
| `schema`, `schema do` | Envelope description, `action_result` and `stop` capabilities, or argument grammar | Local parser | No driver | None | None |
| `look` | Observation, possibly a receipt for an earlier action | Bound driver | Observable target | No new input | Readback can settle pending work. Timeout does not prove absence. |
| `preflight` | `shot_preflight/1`, readiness and blockers | Route checks | Inspectable session and valid plan | No input or grant | Checks availability, not an outcome |
| `do <op>` (11 ops) | Without the prefix, ordinary output can have null `data`. A wait can add `wait` and `receipt`. | Session driver | Fresh target, posture, policy and any required grant | Driver or retained attempt | Receipt after readback, absent if lost |
| `status` | Pending state or durable operation records | Session or journal | Existing session | Historical only | No fresh app readback |
| `stop` | `footwork.stop/1` ack, `stop_id`, `revoked_tokens`, `settlement` | Local latch + coordinator | Existing session (no desktop claim) | No input | Acknowledgment only; inspect `status` for settlement |
| `take begin`, `take end` | Take ID, boundary, clock and ledger | Local ledger | Fresh filmed session to begin, open take to end | No input | Records timing, not video quality |
| `take export` | Output, files and binding | Offline exporter | Closed take and matching recorder files | No input | Structural checks only |
| `take verify` | `footwork.proof_verdict/1`, `structural_only: true`, counts and hashes | Offline verifier (native Rust or pure Python) | Exported proof directory (no `--session`) | No input | Structural checks only; does not decode video |

See [shot preflight](shot-preflight.md), [session commands](../python/jevdual/session.py),
[take boundaries](../python/jevdual/take_events.py), and [offline proof reader](../python/footwork/proof.py).
The [shared cases](../tests/fixtures/action_result_v1.json) are synthetic envelope fragments. `posts`
counts new simulated presses during that command, not the original operation on replay. A null count
means the fixture makes no claim about the number of presses.

## Read the envelope and binaries in Rust

Pass the original JSON bytes to `footwork_contracts::decode_action` (supporting all 11 `ActionOp`
variants). Rebuilding the reply from a map can hide duplicate keys. `Ok(Some(action))` gives a validated
action result. `Ok(None)` means this reply has no projection. A decoding error leaves the action
unresolved. Neither absence nor a decoding error establishes that no input was sent.

To inspect an existing reply from `jevdual/`, run:

```sh
cargo run --locked -q -p footwork-contracts --example inspect_action < "$reply"
```

The [example](../crates/footwork-contracts/examples/inspect_action.rs) prints a summary without
copying labels, identifiers or diagnostic text. `may_have_dispatched` refers to the original
operation, including on replay. A pending wait can retain the older `data.effect: "unverifiable"`
marker without an observation receipt. The action itself has no effect field in that case.

For production Rust workflows and standalone binaries — [`footwork-verify`](../crates/footwork-contracts/src/bin/footwork-verify.rs)
(zero-Python offline proof verifier) and [`footwork-ctl`](../crates/footwork-client/src/bin/footwork-ctl.rs)
(typed CLI runner over `footwork-client`) — see the [Rust client guide](rust-client.md).

To exercise the router and the Rust reader together, use the development environment with the
desktop extra and Cargo. This check uses the simulated Calculator and sends no desktop input.

```sh
FOOTWORK_LIVE=0 JEVDUAL_PURE_PY=1 FOOTWORK_RUST_CONTRACTS=1 uv run --no-sync pytest -q tests/contract/test_action_result.py
```
