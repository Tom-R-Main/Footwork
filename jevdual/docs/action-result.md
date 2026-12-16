# Read the result of a click

Check `footwork --json schema do` for `data.action_result.schema` equal to `footwork.action/1`
before requesting the projection. If it is absent, inspect the session without submitting a click.
The command owner still checks the target, permissions and previous attempts at execution time.

For an action you already intend to perform, use the target and snapshot from the same observation:

```sh
footwork --json look --session "$session"
footwork --json --action-result do click "$target" --snapshot-id "$snapshot" --session "$session"
footwork --json --action-result status --session "$session"
```

Read `data.action` even on a nonzero exit. The outer `command_completed` reports only whether the
command exited with zero. `effect_verification` stays `not_asserted`. Neither field tells you whether
an application saved a change. Keep the original reply private. Other fields can contain session data.

| `phase` | What the caller knows |
| --- | --- |
| `refused` | The owner established that it did not dispatch this click. Check the refusal code before making a new decision. |
| `resolved` | Read `effect` from the observation receipt. `confirmed` describes an observed change, not completion of the whole task. `partial`, `suspected_noop` and `unverifiable` are not permission to retry. |
| `pending` | The owner has no settled effect to report. Inspect the bound session and reconcile before more input. |
| `replayed` | A durable request matched an existing operation. `dispatched` describes that operation, not another press. Use status for lookup, not a fresh submission. |

Only `dispatched: false` rules out dispatch. Treat a null or missing value, an invalid reply or a
missing projection as possible input after submission. A delivery report and an observed effect are
different evidence. A control can receive a press and leave the window unchanged. Keep missing
identifiers absent. In particular, a session path is not an operation ID or a session reference.

A positive SDK acknowledgement count on a live click gives `delivery: "delivered"`. A route name
or dispatch flag alone does not. `status` only projects a retained pending click. With `--operation`,
it must match that ID. A status reply with no `action` does not establish what an earlier click did.

## Where the evidence comes from

The [router](../python/jevdual/agent_cli.py) wraps the command result in envelope version `1`.
The table describes the underlying commands. Only `do click` and `status` accept the new prefix.

| Command | Structured data | Backend | Required state or permission | Delivery evidence | Effect evidence |
| --- | --- | --- | --- | --- | --- |
| `schema`, `schema do` | Envelope description or argument grammar | Local parser | No driver | None | None |
| `look` | Observation, possibly a receipt for an earlier action | Bound driver | Observable target | No new input | Readback can settle pending work. Timeout does not prove absence. |
| `preflight` | `shot_preflight/1`, readiness and blockers | Route checks | Inspectable session and valid plan | No input or grant | Checks availability, not an outcome |
| `do click` | Without the prefix, ordinary output can have null `data`. A wait can add `wait` and `receipt`. | Session driver | Fresh target, posture, policy and any required grant | Driver or retained attempt | Receipt after readback, absent if lost |
| `status` | Pending state or durable operation records | Session or journal | Existing session | Historical only | No fresh app readback |
| `take begin`, `take end` | Take ID, boundary, clock and ledger | Local ledger | Fresh filmed session to begin, open take to end | No click | Records timing, not video quality |
| `take export` | Output, files and binding | Offline exporter | Closed take and matching recorder files | No click | Structural checks only |

See [shot preflight](shot-preflight.md), [session commands](../python/jevdual/session.py) and
[take boundaries](../python/jevdual/take_events.py). The [shared cases](../tests/fixtures/action_result_v1.json)
are synthetic envelope fragments. `posts` counts new simulated presses during that command, not the
original operation on replay. A null count means the fixture makes no claim about the number of presses.

## Read the envelope in Rust

Pass the original JSON bytes to `footwork_contracts::decode_action`. Rebuilding the reply from a map
can hide duplicate keys. `Ok(Some(action))` gives a validated click result. `Ok(None)` means this
reply has no projection. A decoding error leaves the action unresolved. Neither absence nor a
decoding error establishes that no input was sent.

To inspect an existing reply from `jevdual/`, run:

```sh
cargo run --locked -q -p footwork-contracts --example inspect_action < "$reply"
```

The [example](../crates/footwork-contracts/examples/inspect_action.rs) prints a summary without
copying labels, identifiers or diagnostic text. `may_have_dispatched` refers to the original
operation, including on replay. A pending wait can retain the older `data.effect: "unverifiable"`
marker without an observation receipt. The action itself has no effect field in that case.

To exercise the router and the Rust reader together, use the development environment with the
desktop extra and Cargo. This check uses the simulated Calculator and sends no desktop input.

```sh
FOOTWORK_LIVE=0 JEVDUAL_PURE_PY=1 FOOTWORK_RUST_CONTRACTS=1 uv run --no-sync pytest -q tests/contract/test_action_result.py
```
