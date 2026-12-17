# Footwork session core · architecture revision 1

**Proposed 2026-12-16 against `cbea9276`.** This is a design for an open-source computer-use core. The release labels below describe an adoption order. They do not change the CLI, proof formats or package versions.

**Give a Rust host a reliable answer to “what happened to this action?” first.** A host should be able to observe a target, propose one action, interrupt it and inspect its evidence without parsing console text. Keep the existing Footwork command path responsible for the desktop. Introduce a small Rust contract library and a local client. Move computation into shared Rust only when the complete path benefits or a native embedding requirement warrants it.

## Baseline and design pressures

| What is true today | Consequence for the design |
|---|---|
| [The JSON router](../../python/jevdual/agent_cli.py#L502) defines completion by exit status and explicitly leaves verification open. [The action handler](../../python/jevdual/session.py#L4768) can retain pending work after lost readback, supply a nested receipt for a wait, or print an observation and return. | Establish a uniform structured action result before using the CLI as a typed client backend. Preserve absent information. |
| [Session commands](../../python/jevdual/session.py#L482) claim the session before loading it and use different resources for preflight, status, export and execution. [Coordination](../desktop-coordination.md) spans processes. | One authoritative writer per claimed operation. Neither a Rust handle nor a preview connection grants desktop access. |
| [The receipt](../../python/jevdual/receipts.py) distinguishes effect from [delivery](../../python/jevdual/delivery.py). [Duplicate protection](../../python/jevdual/completion.py#L419) uses prior dispatch evidence. | A client request ID cannot replace a grant, a snapshot, a journal operation or a once-only key. Preserve uncertain operations across restart. |
| [Warm commands](../film-warm-commands.md) already amortize startup within a fixed sequence. [Motion profiles](../motion-profiles.md) already handle capture-aware dwell and reduced motion. | Measure against the warm path where applicable. Reuse the planner and existing constraints. A new client must not widen the worker's command vocabulary. |
| [Take export](../../python/jevdual/take_export.py) joins closed evidence to the recorder's original bytes. [Rust acceleration](../rust-boundary.md) is optional and has Python twins. | Preserve both the offline file boundary and the portable installation. Keep the public Rust contract independent of PyO3. |

The design assumes a local host on macOS or Linux, small observations and commands interleaved with high-frequency samples and much larger media buffers. A foreground pointer is shared across a desktop. Independent permitted work may overlap on other resources. A session can outlive a command process. The distribution of take lengths, burst rates, device scales and concurrent observers needs measurement. Existing export ceilings are validation limits, not throughput targets.

## Ownership and data flow

```text
Host application                          CLI / Python / MCP callers
  ├─ settings, lifecycle, shortcuts                   │
  ├─ Rust client ── versioned local requests ─────────┤
  └─ recorder / preview                              ▼
          │                              Footwork command owner
          │                              session claim + target binding
          │                              policy + grants + mutation checks
          │                              backend + readback + settlement
          │                                         │
          │                   result ◀──────────────┤
          │                                         ▼
          └─ finalized media and sidecars ──▶ closed take + private export
                                                    │
                                       independent offline assessment
```

**The host** owns user intent, installation, activation and optional shortcuts. A shortcut can request presentation or stop. A host setting cannot issue a grant. A host update waits for active work to settle or records an interrupted attempt. Switching owner or target invalidates the client handle.

**The command owner** continues through [run_command](../../python/jevdual/session.py#L482) and the existing guarded handlers. Retain app, window, desktop and reservation scope, per-backend target checks, human-idle checks and driver cleanup. [SessionOperations](../../python/jevdual/session_operations.py#L94) owns durable execution where configured. Other sessions retain their existing pending state and ledger semantics. Do not create a second writer, independent lock directory or replay log in the SDK.

**The recorder** owns capture buffers, encoding, finalization and timestamps. The client observes metadata and references, with no frame bytes crossing the ordinary command path. An optional preview may coalesce frames. Required evidence must either be retained or mark the take incomplete. The host can show capture availability without claiming a usable recording.

### Proposed modules

| Boundary | Responsibilities | Excluded responsibilities |
|---|---|---|
| `footwork-contracts` in the [Cargo workspace](../../Cargo.toml) | Plain Rust value types, strict result decoding, compatibility fixtures and offline binding inspection. No Python linkage. | Dispatch, policy decisions, creating proof on behalf of an executor |
| `footwork-client` | Local session handle, capability discovery, bounded requests, cancellation intent and reconciliation. Initially an adapter to the installed CLI. | Direct input, loading session internals, string scraping, transparent retry |
| Existing [Python package](../../python/footwork/__init__.py) | Public guard, receipts, drivers and CLI. Keep compatibility imports. Project machine results from the same records used by the command owner. | Mirroring rules in client-specific wrappers |
| Proposed `footwork-motion` if justified | Pure planning over flat geometry, time offsets and profile values. Shared by a Rust host and the existing [native adapter](../../python/jevdual/_native.py) where appropriate. | OS posting, wall-clock sleeps, grants or take ownership |
| Platform adapters and optional recorder | Observe topology and permissions, handle platform lifetimes, report capabilities and failures. | Treating an available library, a posted event or a queued frame as success |

The proposed Rust API is a source-level contract sketch. The first client requires the installed command owner for live actions. Contracts and offline file inspection run without Python. A future native implementation must qualify behind the same boundary before it can own any live action.

```rust,ignore
let capabilities = client.capabilities()?;
let mut session = client.attach(binding)?;
let view = session.observe()?;
let request = Request::click(request_id, view.snapshot_id(), target);
let plan = session.preflight(&request)?;
let outcome = session.submit(request)?;  // checks again using current state
```

Provide `status`, `request_stop`, `begin_take`, `end_take` and `export_closed_take` as distinct operations, gated by backend support. A stopped client may still request status. An unsupported stop operation must be reported before a host promises interruption. Dropping a handle cannot certify that input stopped or that a reservation was yielded.

## Result contract and identity

Keep the existing JSON envelope version "1" and its completion, verification, error and output semantics. Propose an opt-in `footwork.action/1` projection under `data`, advertised by schema discovery. Preserve existing fields for older readers. If additive compatibility fails, negotiate a separate envelope before adoption. Never parse human output to synthesize missing fields.

| Proposed field | Source and invariant |
|---|---|
| `request_id`, `session_ref` | Caller correlation and opaque session binding. Same ID with changed content is a conflict. Neither value grants permission. |
| `snapshot_id`, `target_ref`, `geometry_revision` | Observation and bound target used for this proposal. Geometry applies only to spatial actions. A new snapshot never clears a once-only lock. |
| `operation_id`, `take_id`, `action_id` | Set only when their respective producers assign them. Preserve the ledger's identity. An attempt outside a take has no fabricated take ID. |
| `phase`, `dispatched` | Distinguish refusal before input, pending, resolved and interrupted work. Dispatch is true, false or unknown. Never coerce missing to false. |
| `delivery`, `effect`, `code` | Preserve the backend evidence and existing effect terms. An absent result can have no effect value. A typed refusal requires evidence of non-dispatch. |
| `readback_snapshot_id`, `evidence_ref` | Fresh after-state or an explicit absence. Only opaque, scoped references leave the authority. Never expose session text or private file contents in progress events. |

The SDK should return structured refusals as valid operation outcomes even when the CLI exit is nonzero. Reserve transport errors for failures of the exchange itself. Include whether submission may have begun. If a reply is missing or cannot be validated after submission, surface reconciliation required. A caller can request [status](../../python/jevdual/session.py#L5235) and inspect independent evidence. Where no durable record can disambiguate the operation, uncertainty persists.

**Reuse the durable request mechanism.** On a qualified durable route, map the caller's stable operation reference to the existing [`--token` path](../../python/jevdual/session.py#L3640). [The journal](../../python/jevdual/session_operations.py#L150) checks the request digest under the session identity. A prior result can be projected again without touching the application. Expose this as a replayed receipt with its original operation identity. A changed request under the same token conflicts. Ordinary sessions reject that option. Advertise their request IDs as correlation only. After response loss, never submit a mutation as a lookup because the original may have failed before admission.

| Example | Dispatch | Effect and caller behavior |
|---|---|---|
| Target changed after preflight | No | Refused. Observe again and make a new decision. |
| Input posted, page probe sees nothing | Yes | Preserve delivery and the actual readback. A suspected no-op is not permission to repeat. |
| Input posted, observation unavailable | Yes if established | Retain pending work. No confirmed effect. Reconcile before further mutation. |
| Child disappears after request write | Unknown to client | Block automatic resubmission even if the process exited unsuccessfully. |
| App change confirmed, video incomplete | Yes | Keep the app receipt. Reject recording qualification independently. |

### Ordering, cancellation and recovery

1. Discover the intersection of supported version, backend, target, permissions and available evidence. A capability is a possibility and can disappear before use.
2. Bind observation, target and relevant transform. Preflight is read-only. Revalidate inside the actual command claim after any wait, grant or human intervention.
3. Apply existing policy, grant, mutation-class and duplicate checks. Keep pending and durable intent handling at the existing owner. A client-side timeout cannot release a lock.
4. Allow one in-flight mutation per handle. Reject concurrent submissions instead of queuing stale gestures. Other processes still contend through the coordinator. Stop latches independently of preview and progress traffic.
5. Before input, a confirmed cancellation produces zero dispatch. After possible input, finish bounded cleanup, record what was released, attempt readback and preserve uncertainty. Release only inputs owned by this operation. Never retry via another driver.
6. On restart, consult the original session and journal. A new process, snapshot or capability list cannot settle prior work. A changed target requires a new binding. A failed export can be investigated offline without replaying a take.

## Adoption and reversal

| Revision | Deliverable and owner | Release gate and fallback |
|---|---|---|
| R0 · current contract | Keep CLI, Python interfaces, installed backends and proof readers as baseline. Inventory positive and negative results by command. | Unknown combinations stay unavailable. Preserve existing consumers. |
| R1 · typed local use | Result projection and Rust contracts first. Read-only client next. Enable guarded submission only for qualified command families. | Same inputs yield the same refusals, dispatch count, pending state, effects and proof. Disable the client on mismatch before dispatch. |
| R2 · recorded interactions | Add geometry-bound observations, explicit cancellation and recorder status where needed. Evaluate trajectory planning independently. | Compare protected-region crossings, human interference, hold cleanup and decoded frames. Keep existing profiles and recorder on failure. |
| R3 · measured optimization | Isolate a hot pure kernel or amortize startup using a constrained local worker. Change one variable per experiment. | Require fixture equality and a preregistered end-to-end benefit on the target workload. Keep the older path selectable between sessions. |
| R4 · optional extensions | Host-managed shortcuts, typed annotations and optional preview. A remote adapter requires its own proposal and a demonstrated consumer. | Remove each independently. Local observation, status and closed export must survive without these features. |

**Why this split.** A Python-only client is the lowest maintenance option if a host only needs files. The Rust contract library earns its cost when an embedded caller needs typed outcomes, streaming validation or reuse of pure computation. A complete native rewrite would need to reproduce driver, journal and custody behavior before there is evidence those layers dominate latency. A general daemon adds lifetime and recovery risk. Prefer the existing constrained warm worker if startup dominates and its scope fits. Prefer the current implementation if time is in application settling, capture or readback.

**Compatibility floor.** Preserve the private four-file export, `footwork.take/1`, `pointer_gesture/1` and `footwork.binding/1`. Keep media and original sidecars outside the export. Hash exact bytes, retain clock and window binding and keep output text-free. Extra telemetry belongs in separate private diagnostics. Incompatible changes require a new schema, fixtures and readers for both before a writer changes. A structural pass cannot establish video quality or application success.

**Qualification.** Begin with [session scenarios](../../tests/test_session_scenarios.py), [once-only locks](../../tests/test_q8_once_only_locks.py), [coordination](../../tests/test_coordination.py), [warm worker faults](../../tests/test_film_warm_commands.py) and [export faults](../../tests/test_take_export.py). Add independent fixtures for the proposed client. Run pure and native modes for ports, including extension-absent installation. A Rust port retains its Python twin and [equality suite](../../tests/equality/). Compare cold and warm action-to-readback latency, CPU, peak memory and startup separately. No speedup or runtime compatibility is established by this proposal.

**First change.** Inventory actual `look`, `preflight`, `do` and `status` JSON branches and add a reviewed result fixture matrix. Include ordinary success with no wait, a waited action, stale refusal, an interrupted once-only action and lost readback. Only then add the opt-in projection. Follow the [notebook](../notebook/README.md) and [contribution rules](../../../CONTRIBUTING.md) before testing new hypotheses.

### R1 change sequence

| Change | Reviewable scope | Evidence required to merge |
|---|---|---|
| 1 | Synthetic results and command inventory in the existing CLI and scenario suites | Compare the router's response with independent driver counts and the ledger. A deliberately incorrect success must be detectable. |
| 2 | Opt-in projection in the existing router and session handlers | Preserve every legacy return path, cover redaction, refusals, pending state and [durable replay without binding](../../tests/test_session_scenarios.py#L1063). |
| 3 | Plain Rust decoder and offline proof reader, tested against fixtures independently of Python | Reject wrong identity, malformed records, tampered files and a swapped capture. Preserve missing values. Build the portable Python distribution without the extension. |
| 4 | Read-only session client and explicit capability negotiation | Against an older installation, report missing support without submitting input. On a supported installation, compare the bound target and snapshot with the CLI. |
| 5 | One reversible, guarded click and cooperative stop where available | Inject loss at the write, dispatch, readback and reply boundaries. Require no duplicate input, including [recovery after lost settlement](../../tests/test_session_scenarios.py#L1547). |
| 6 | End-to-end take fixture with an independent application observer and media reader | Complete one take, then independently disable dispatch and corrupt recording evidence. The three reports must distinguish application outcome from recording quality. |
