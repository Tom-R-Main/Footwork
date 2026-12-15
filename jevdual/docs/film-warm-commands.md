# Reusing the CLI in one filmed rehearsal

Add `--warm-commands` to an authorized [single-window filter take](../evals/film_take/README.md)
or [engineering journey](../evals/film_take/JOURNEY.md). It works with the
existing helper and operator recording routes on Harbor and Folio. Use
`natural` or another non-legacy motion profile. The geometry probe, legacy
reference and series have no warm mode. Omitting the option keeps the
ordinary one-process-per-command behavior and output.

The same isolated Mac, cancellable notices, private output, trusted helpers
and fresh browser requirements apply. This switch gives no additional
permission to use a desktop. A failed attempt still ends without replay.

## What lives between commands

After the ordinary start has confirmed the disposable Chrome, the host
starts one child with the scratch environment, closed console and two
inherited anonymous pipes. The original holder remains the only browser
controller. The child cannot create a replacement browser or native
driver. It inherits no provider key, grant, browser override or caller
session. It does need the same home for the ordinary coordination registry.

The host still checks the directories, session, take and live holder. The
child reloads the session and verifies the original launch, holder,
profile, reservation token and directories. It reconstructs each allowed
command from the fixed sequence, the latest observation and the private
single-step plan. The host sends a digest of its intended arguments.
A mismatch stops the attempt. Neither the pipe nor the operator accepts
a free-form command, target, URL or text payload.

For every look, preflight and do, the child calls the JSON CLI with one
finite request. Each invocation builds the parser, obtains its own claims,
runs its own event loop and releases its guards. The worker retains its
imports, pins and position in the sequence. The host still decides whether
to advance using the separate application observer, recorder checks, CLI
receipts, ledger and readbacks. Both focus paths and the final reading
hold use the existing journey rules.

A request has a single 90-second deadline for writing and receiving the
reply. On timeout the host interrupts the child, allows up to 20 seconds
to unwind and kills and reaps it if necessary. There is no retry, second
worker or cold fallback for an action. A host stop is still deferred through
an in-flight guarded command. Start, take begin, take end and done remain
one-shot commands. The original matched ledger end can still be attempted
after the worker fails. An interrupted command may already have sent input.
Keep the failed attempt for inspection.

## Private evidence

The report's `warm_commands` entry records whether the child started and
was reaped. After normal command closure, `command-stamps.json` contains
ordered request and return times on the take clock. Warm commands also
have nested CLI intervals. The file joins each do to its opaque action ID,
each preflight to its original reply bytes and the sequence to the closed
ledger digest. It contains no command arguments or page text. Keep the
whole directory private.

After cleanup and the return notice, the host checks the saved bytes
against its in-memory digest and verifies the joins before export. To repeat
the check offline from `jevdual/`, with `TAKE` set to the original private
attempt directory, run

```sh
uv run --no-sync python - "$TAKE" <<'PY'
import sys
from pathlib import Path
from evals.film_take.warm_commands import verify_stamps

print(verify_stamps(Path(sys.argv[1]).resolve(strict=True)))
PY
```

Success prints the digest recorded in `report.json`. This checks internal
consistency. The report and files have no independent signature. Check the
host exit status, application verdict, cleanup, original media and exporter
bindings separately. Command intervals include real guards and observations.
They cannot establish a physical press, an available edit or time saved in
a live recording.

## Offline checks

Run the focused synthetic and child-process tests with

```sh
FOOTWORK_LIVE=0 uv run --no-sync pytest -q tests/test_film_warm_commands.py tests/test_film_command_pipe.py
```

The [registered dev comparison](experiments/film-warm-commands-dev-v1.md)
uses a separate test-only peer for a missing-session refusal. It measures
startup and routing without admitting any live operation.
The [offline receipt](../results/film-warm-commands-dev-v1-85b9d212/summary.json)
records the four paired batches and cleanup counters.
