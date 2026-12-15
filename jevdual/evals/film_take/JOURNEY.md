# Film the orders and project journey

This is an engineering rehearsal for the synthetic Harbor and Folio layouts. It uses the existing
`panel_filter` journey in [the battery catalog](../film_battery/catalog.py). A completed attempt
demonstrates that Footwork and the local observer agree on the ordered application effects.
Cinema quality, cursor visibility in decoded video and physical press times need separate evidence.

Use the [film take prerequisites](README.md) and the [single-window recorder](../film_recorder/README.md).
Run only on an authorized isolated Mac, using a trusted native helper, the host takeover script and
a fresh private output leaf outside the repository. From `jevdual/`, the Harbor invocation is

```sh
uv run --no-sync python -m evals.film_take \
  --scenario panel_filter --journey --app harbor --profile natural \
  --takeover "$DEMOGEEK/tools/takeover.sh" --helper "$HELPER" \
  --output "$TAKES/harbor-journey-01" --starting-mark --execute-live
```

To preserve the real operator journal, pass `--capture-mcp "$HELPERS/capture-mcp"`
and set `HELPER` to the same installation's `capture-helper`. For a local DemoGeek bundle
the directory is `/Applications/DemoGeek.app/Contents/Helpers`. Use the
[operator checks](../film_recorder/OPERATOR.md) before an operator import. Every member
keeps its operation basename. The original four recorder files, `operator.json` and the
four files in `export/` must stay together. A missing marker, changed file or rejected
operator session stops this route. The helper-only invocation above is for technical
assessment and produces no operator journal.

For Folio use `--app folio` and a new leaf such as `"$TAKES/folio-journey-01"`. Each invocation requests
one attempt. Leave the desktop to Footwork from the accepted start notice until the return notice.
There is no automatic retry. Inspect the retained failure evidence before deciding on a new attempt.
If a cleanup flag is false, check ownership before doing anything with the remaining resources.

## What the journey checks

1. Start on the untouched overview and open Orders. The order rows, empty selection, visible
   All orders control, sticky header position and initially unseen Closed control must agree.
2. Scroll down 400 CSS pixels in the registered Filters panel. The fully visible All orders row
   supplies the nonsticky wheel anchor. Wait for the observer's settled offset, verify the header
   stayed fixed and reacquire the recycled Closed button on a new snapshot.
3. Select Closed once. Require the eight matching order rows and the visible result in the
   application and a fresh CLI observation, followed by another matching application sample.
4. Open Projects. Confirm an empty form and no prior saves. A read-only typing preflight checks
   each field. A ready field skips the focus click. Only an isolated `target_unfocused` film blocker
   permits a separately preflighted click on that exact registered blank input. This blocker can
   also mean the driver had no focus reading. The click must yield a positive focused observation,
   a new passing type preflight and focused readiness at dispatch. The on-page state stays unchanged
   during focus. A focus-only `suspected_noop` receipt retains that classification.
5. Type Atlas in Name and Lima in City. Require verified insertion bursts, direct field readback,
   increasing input prefixes and the exact settled form. Recheck the browser's field identity across
   observations. The held browser can independently bind visible text controls to DOM nodes
   and the current document, even when focus reorders the menu. Keep those identities for the
   whole form. A lost or changed identity stops the take. When DOM node IDs are absent from
   the outset, require unchanged unique numeric and semantic references throughout and leave
   `form_backend_identity` unestablished.
   The driver independently validates the recipient during each edit.
6. Save once. Require the visible Atlas · Lima result, a recorded reading hold, a fresh CLI read,
   a matching subsequent application sample and exactly one matching reopened scratch record.
   Recheck the application after capture stops. The ordinary session closure and exporter still run.

## Reading a private attempt

The report lists the completed steps, each with the original application effect and separate
`dispatched` flag. For a click, `browser_ack` denotes a bounded browser acknowledgement,
`return_only` denotes a wider host interval and `unmeasured` denotes missing timing evidence.
The harness never creates a press event to fill a gap. An unassessed approach remains labelled
`gesture_unassessed`. Retain the private session, application samples and original capture together.
The report contains no typed values, page text, URLs, application credentials or session identifiers.
A rejected action can already have reached the page. The session journal and partial ledger are
the records to inspect if a step could not be joined to a completed observation.

Offline checks run with `uv run --no-sync pytest -q tests/test_film_journey.py`. They use the real
CLI, fixture observer, recorder protocol and exporter with simulated host and browser endpoints.
They do not establish that a particular desktop, layout size or capture helper is ready to record.

## Reconcile the registered local study

The frozen inventory and its
[report](../../results/film-journey-local-v1-20261215/report.md) include
all interrupted attempts. Recreate that specific projection from the private
parent containing the original run directories and the separate local
verifier and project reopen receipts. The output directory must be new.

```sh
python -m evals.film_take.journey_summary "$PRIVATE_PARENT" "$NEW_RESULT" \
  --revision "$(git rev-parse HEAD)"
```

The projection verifies the original recorder members and regenerates the
redacted proof in a temporary directory. It partitions the closed ledger
into lead, action, between-command and tail durations. Holds and pointer
posting are contained inside the action intervals. An interval between two
commands can contain visible application work. Inspect the recorded window
and narration before proposing a cut. Keep the independent project receipt
and decoder report from the same local verification run. They are evidence
from that run, without a cryptographic attestation of the verifier.
