# Recording workers on operator-provisioned guests

`footwork worker` runs bounded recording jobs on guests that you have provisioned yourself,
usually desktop VMs. Each guest runs one job at a time under exclusive local custody of its
desktop, session and recorder. Separate guests run at the same time. Footwork does not create,
start or connect to VMs, and it holds no guest credentials.

The package is `python/jevdual/workers/`. The engineering notebook is
[`2026-12-14-recording-workers.md`](notebook/2026-12-14-recording-workers.md).

## How it fits together

```
host                                   guest (one per VM)
footwork worker dispatch  ──writes──▶  exchange/inbox/JOB.json
                                       footwork worker guest serve
                                         claims desktop + worker/recorder (guest registry)
                                         runs allowlisted tools, journals each stage
                          ◀──reads───  exchange/outbox/JOB/  (result.json, bundle.json, files)
footwork worker collect  (verifies every digest, copies to --results)
```

The only channel is each guest's **exchange directory**, a folder shared between the host and
that guest, for example a VM shared folder. The host sees it at the path named in the pool file.
The guest sees it at the path named in its manifest. Footwork opens no socket. Transport security
and access to the shared folder are part of the operator's provisioning.

## Provision a guest (operator, once per guest)

1. Create the VM with your own tools (Lume, UTM, QEMU, Parallels and so on). Give it its own
   kernel, desktop session and auto-login user. Footwork does not provision anything.
2. Install Footwork in the guest. The guest agent needs only the `jevdual` package and runs as
   `python -m jevdual.workers` if the full CLI is not wired in.
3. Share one folder per guest with the host. Do not share an exchange folder between guests. The
   pool refuses this.
4. Install the recorder and any step tools in the guest. Grant them the platform permissions they
   need, such as Screen Recording on macOS.
5. Write the guest manifest. Start from [`workers/guest-macos.example.json`](workers/guest-macos.example.json)
   or [`workers/guest-linux.example.json`](workers/guest-linux.example.json). Both are unqualified
   examples. Check that their recorder finalizes its file on the stop signal inside your guest.
6. Validate the manifest without running anything:

   ```sh
   footwork worker guest check --manifest ~/footwork-guest.json
   ```

7. Start the agent in the guest's logged-in desktop session, for example from a login item or a
   systemd user unit:

   ```sh
   footwork worker guest serve --manifest ~/footwork-guest.json
   ```

   The agent writes `exchange/identity.json` with the guest id, its declared isolation, the
   kernel boot identity, the desktop id, the tools, apps and limits. It refreshes this file while
   idle. SIGTERM or SIGINT stops the current job at its next safe point and then exits.

## The guest manifest

| Field | Meaning |
|---|---|
| `guest_id` | `[a-z0-9][a-z0-9-]{2,63}`. Must match the pool entry. |
| `isolation` | `vm` for a provisioned guest, `stand_in` for a local test double. |
| `exchange`, `state` | Absolute paths in the guest. `state` holds journals and working artifacts and stays in the guest. |
| `apps` | Allowlisted application names. A job's `app` and every `@apps` parameter must be in this list. |
| `env` | The complete environment of every tool, plus `FOOTWORK_WORKER_JOB_ID`, `FOOTWORK_WORKER_ARTIFACTS` and `FOOTWORK_WORKER_GUEST`. Nothing is inherited. `PATH` defaults to `/usr/bin:/bin`. |
| `limits` | Lowers the defaults, never above the ceilings in `spec.py`: steps, job and step seconds, wait length, file count and size, total bytes, `custody_wait_s`. |
| `tools` | Named argv templates. `argv[0]` is an absolute, executable, regular file that is not group- or world-writable. `{name}` placeholders use declared `params` (a regex the whole value must match, or `@apps`) or the built-ins `{artifact_dir}`, `{job_id}` and `{app}`. `"custody": "inherit"` authorizes a tool that is a Footwork command to act under the job's custody (see [Footwork stages](#footwork-stages-inside-a-job)); the default is `"none"`. |
| `recorder` | Optional argv template with `{output}`, an output file name, a stop signal (`SIGINT` or `SIGTERM`), a settle delay and a stop timeout. |

A manifest is refused if it:

- uses a shell, `env`, `xargs`, `osascript`, `sudo` or a network client as an executable;
- uses an undeclared placeholder;
- has a key that looks like a secret, a credential-shaped value, or any `://` value.

## Jobs

A job spec lists the steps and optional `app`, `record`, `guest`, `label` and `max_seconds`
fields ([`workers/job.example.json`](workers/job.example.json)). A step is either
`{"tool": NAME, "params": {...}}` with exactly the tool's declared parameters, or
`{"wait_ms": N}`. Prepare the spec on the host:

```sh
footwork worker prepare docs/workers/job.example.json --out runs/worker-jobs
```

`prepare` adds the schema and a fresh `job_id`. It validates the structure and writes a new file,
and refuses to overwrite one. A job cannot carry URLs, secret-shaped fields or values, unknown
fields, or more than 64 KiB. The guest checks the job again against its own allowlists before
it takes custody. A refused job starts no process.

## Dispatch, collect, stop

```sh
footwork worker pool --pool pool.json                     # which guests may take work, and why not
footwork worker dispatch --pool pool.json --results runs/worker-results --wait runs/worker-jobs/*.json
footwork worker collect  --pool pool.json --results runs/worker-results
footwork worker status   --pool pool.json                 # the dispatch ledger
footwork worker stop     --pool pool.json JOB_ID          # stop at the guest's next safe point
```

- **Assignment.** A job goes to its named `guest` or to the first eligible guest that offers its
  tools, app and recorder. Each guest has at most one job in flight. Jobs on different guests
  run at the same time.
- **Send once.** The ledger (`~/.local/state/footwork/worker/ledger.sqlite`, or `--ledger`)
  records `sending` before the job file appears. The file is published by a hard link, which
  never replaces an existing file. Then the ledger records `sent`.

  After a restart, a `sending` row becomes `sent` if the file reached the guest and `not_sent`
  if it never did. Only a `not_sent` job can be dispatched again, and only by an explicit
  `dispatch`. A sent job is never sent again, even if the guest crashed. Prepare a new job
  instead.
- **Collect.** Collection copies `outbox/JOB/` without following symlinks or entering
  subdirectories, then verifies the copy. A bundle that fails verification is moved to
  `JOB.rejected` and recorded as `verify_failed`. A bundle sealed under a different boot than
  the one at send time is noted as `guest_rebooted_since_send`.
- **Stop.** A stop request ends a wait step at once. It never interrupts a running tool step,
  because that could leave input half-delivered. The tool runs to its own bounded end, then the
  recorder is stopped and the job is sealed as `stopped` with its recording.

## Custody on the guest

Before any tool runs, the agent claims `desktop`, `worker/recorder`, `worker/guest/ID` and the
job's app resources through the guest's standard coordination registry
([desktop coordination](desktop-coordination.md)). It waits at most `custody_wait_s` seconds,
2 by default, then refuses with `custody_unavailable`. A guest is never queued behind someone
else's take.

Other Footwork commands in that guest see the same claims, so an operator's filmed take there
excludes the worker and the worker excludes the take. A separate `--registry` is accepted only
for `stand_in` guests. A second agent on the same `state` directory is refused.

`footwork control yield TOKEN` inside the guest revokes the claim. The job stops before its next
step and is sealed as `stopped` with the reason `custody_revoked`.

## Footwork stages inside a job

A step whose tool is itself a Footwork command (`glide`, `drag-points`, `do` and others) needs the
`desktop` the worker already holds. Without help it is refused at once as busy, because the
worker's claim is another owner. The operator can authorize such a tool in the guest manifest:

```json
"glide-to": {"argv": ["/opt/footwork/bin/footwork", "glide", "--app", "{app}", "..."],
             "custody": "inherit", "timeout_s": 60}
```

For each step of an authorized tool the agent issues a **grant** in the guest's registry:

- It covers the job's `desktop` and app resources, never `worker/recorder` or `worker/guest/ID`.
- It lasts no longer than the step's timeout, measured on the guest's monotonic clock.
- It is bound to the step's own process group and session. The agent starts every step as a new
  session, and no other process can join that group.
- It stays valid only while the worker's own claim is active and its holder is alive.

The step receives only an opaque reference in `FOOTWORK_CUSTODY_GRANT`. The manifest's `env`
cannot set this variable. Inside the step, the normal acquisition path (`Coordinator.claim`)
passes the worker's request only for covered resources and keeps the worker's place in the queue.
It refuses a process outside the bound group, resources outside the grant (another app, the
recorder), an expired, ended or unbound grant, and a grant whose parent was yielded or died. Each
refusal names its reason. A stage that already holds custody is fenced at its next checkpoint when
the grant expires or the worker's claim is revoked or dies. A stage cannot turn a grant into a
reservation, and a grant cannot be passed on.

When the step ends, the agent ends the grant and checks whether any request acquired under it is
still in the registry:

| After the step | Result |
|---|---|
| Nothing left | The step's record says `custody: inherited`. The journal shows `custody_lent` and `custody_returned`. |
| A request is still held, or its process died holding it (for example killed at its timeout) | The job fails with `stage_custody_left_held` and the step's effect is `uncertain`. The worker abandons its own claim instead of releasing it, so the whole family stays orphaned and every later job is refused until `worker guest recover`. |
| The worker died during the step | The stage is fenced at its next checkpoint. On restart the job is sealed `interrupted`, and `stage_process` reports whether the stage was still running. The stage is never signalled. |

`worker guest recover` releases the job's request together with every stage request borrowed
under it, and only if all of them are orphaned. It is refused while any of them is still live.
The grant reference never appears in the journal, `result.json` or the bundle, and
`footwork control status` reports only `inherited: true` for a borrowed request.

A stage computes its desktop id from its own environment. On Linux the manifest `env` must
therefore pass the same `DISPLAY` or `WAYLAND_DISPLAY` as the agent's session. Otherwise the
grant is refused as belonging to another desktop.

## Results, clocks and evidence

Each job keeps an append-only, fsynced journal of its stages. Every stage records the guest's
monotonic and wall-clock time, its kernel boot identity and the agent's pid. The stages are
`claimed`, `validated` or `refused`, `custody_acquired`, `recorder_started`, `recorder_ready`,
`step_started`, `step_finished`, `recorder_stopped`, `custody_released` or `custody_abandoned`,
and `sealed`.

The result's `clock` names the domain `guest_monotonic`, the boots seen and `boot_changed`.
Monotonic values compare only within one boot of one guest. Host and guest clocks are never
mixed.

`result.json` has one of these statuses:

| Status | Meaning |
|---|---|
| `completed` | Every step finished successfully. Any requested recorder responded to the stop signal with an expected exit and its nonempty file was sealed. |
| `failed` | A step failed or ran out of time, the job missed its deadline, or a requested recording failed to finish or was omitted. Timed-out tools have an `uncertain` effect. |
| `refused` | The job never took custody: it was invalid, not allowlisted, or the guest was busy. |
| `stopped` | A stop request or revoked custody ended the job at a safe point. |
| `interrupted` | If the worker task is cancelled, it stops the stage and recorder, returns the grant, and attempts to seal the job with reason `worker_cancelled`. If the agent dies, it seals the job on its next start. |

The guest recorder’s `stop_exit_codes` defaults to `[0]`. Supply an explicit list of up to
eight distinct integer exit codes from 0 to 255 only when the recorder's contract requires it.
The Linux FFmpeg example uses `[0, 255]` for a requested SIGINT. The worker records the signal
request, exit code and whether it matched. Early termination and forced shutdown always fail.
A completed job attests to command and file handling. Decode the file to verify playback and
check application state separately to verify the outcome.

`bundle.json` binds the job id and digest, the guest id, the boot identity, the SHA-256 of
`result.json` and the size and SHA-256 of every artifact. Artifacts are copied only if they are
regular files with plain names. Symlinks, subdirectories, unsafe names and oversize or changing
files are left out and listed in `omitted`. Verification refuses any unlisted, missing, changed,
escaping or symlinked file and any binding mismatch.

## Crashes and recovery

When the agent starts, it seals every job whose journal has no `sealed` stage as `interrupted`.
The record names the last stage and whether any process had started. Partial artifacts are kept.
The job is never run again. A claimed job with no journal is sealed with `executed: false`.

A recorder that this guest started and that is still running is identified by its pid and
kernel start time. It is sent its stop signal, and SIGKILL if needed. The result records
`possibly_running` and `stopped_on_recovery`.

On restart, `claim_evidence` describes the claimed file used to recover an interrupted job.
The recorded job digest takes precedence. When a crash precedes the first journal write,
the guest rebuilds the digest only from a valid regular job file matching this guest and job.
A swapped file cannot replace an existing digest or supply its label. Conflicting journal
digests leave the result unbound, so the host refuses the bundle.

A normal `stop` waits for the running tool. Task cancellation can interrupt a running stage
and terminate its process group. A descendant that starts a new session can survive.
During cancellation the recorder shutdown can block the event loop for its configured stop
timeout. If a stage was interrupted or left a claim behind, the worker abandons custody.
A dead worker can also leave an orphaned claim. Check the guest before recovering it.

```sh
footwork worker guest status  --manifest ~/footwork-guest.json
footwork worker guest recover --manifest ~/footwork-guest.json --job JOB_ID --input-cleaned --recorder-stopped
```

Recovery requires both confirmations and orphaned claims. `custody_owner_mismatch` means the
journal points to another owner. On success `parent_recovered` tells you whether the worker's
own claim was released. `stage_requests` counts only released stage claims.

## Trust model

| Footwork relies on | Footwork does not establish |
|---|---|
| The operator provisioned each `vm` guest as a separate machine with its own kernel and desktop. | That the hypervisor isolates anything. `vm` isolation is reported as `operator_declared`. |
| The guest manifest, written by the operator inside the guest, is the only source of executables. | That an allowlisted tool is itself safe. A tool can do anything its executable does. |
| The exchange folder is reachable only by the host operator and that guest. | Confidentiality or integrity in transit. Access control belongs to the shared folder. |
| A guest seals honest bundles. | Authentication of the guest. A digest binds bytes to the guest's own claim, and a compromised guest can seal a false bundle. There is no signing key, because workers carry no secrets. |

The pool refuses a `vm` guest whose boot identity equals the host's (`guest_is_host`) and any
`vm` guests that share a boot identity (`shared_boot_identity`). It also refuses guests whose
identity file disagrees with the pool (`identity_mismatch`, `isolation_kind_mismatch`) and `vm`
guests when the host's boot identity is unavailable. Distinct boot identities are necessary for
independence but do not prove it.

**Stand-ins.** A `stand_in` guest is a directory, process or container on the same machine,
used for offline tests and protocol rehearsal. It is refused unless `--allow-stand-in` is given.
Its results always carry `isolation: {"level": "none", "basis": "stand_in"}` with the note that
a local process, directory or container does not establish independent desktop or VM isolation.
Two stand-ins on one desktop that share the default registry also contend for the same
`desktop` claim, which is correct. The offline tests give each stand-in a separate registry only
to exercise the protocol.

## Limits

- The [two-VM check](../results/parallel-vm-workers-v1-20261215/report.md) verified a pair of
  single-window Chromium recordings on separate Linux ARM64 guests. It used FFmpeg with
  window-specific capture and silent output. Follow the [operator recipe](../scripts/linux/arm_vm/README.md#record-two-application-windows-concurrently)
  to reproduce it. Other hypervisors, the general-purpose example manifests and macOS
  recording guests remain unqualified.
- A command needing the desktop requires `"custody": "inherit"`. Real `glide` ran under the
  inherited grant in those guests and in an earlier [Mousepad check](../results/portable-linux-worker-v1-20261214/report.md).
  Arbitrary `do` and session commands have no matching live qualification. A session started
  inside a stage cannot keep a reservation beyond that stage.
- Jobs are local: no URLs, no secrets and no sign-in. Interactive sign-in belongs off camera,
  before the job.
- A stop never interrupts a running tool step, and a step timeout marks the step's effect
  `uncertain`. Neither is retried.
- One job in flight per guest. A guest that never returns a bundle keeps its job `sent` until an
  operator investigates. There is no lease expiry and no automatic reassignment.
- The agent polls the inbox. Transport latency is that of the shared folder.

### Sharing a host ledger

Reconciliation, collection, waits and stops apply to the selected pool. A guest
omitted from a pool keeps its pending jobs in the shared ledger. Use a pool
containing that guest to recover its evidence or request a stop. Job identifiers
remain unique across the ledger, so changing the selected pool cannot replay a
job. A stop outside the selected pool returns `unknown_guest`.
