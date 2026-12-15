# Holder-bound browser recipe evidence

Follow-up to recipe-chromium-v1, registered before implementation.

## Question and predictions

Can the existing holder verify an exact focused scratch edit and a visible map
readout under one pinned page without granting a field reader or new input?
Can a separate map control provide a qualified eastward pan on pages whose
scroll region is unaddressable? If true, independent app state and guarded
verification agree. Otherwise a target, identity, delivery or comparison will
be unavailable. Unsupported routes and missing checks stay unqualified.

## Design and guardrails

Use only ephemeral, locally owned, headless Chromium and disposable loopback
apps. Keep the ordinary coordinator, holder, production parser and existing
session commands. Substitute headless launch-root discovery, client census and
native window metadata as in the prior experiment. Synthetic clicks explicitly
use the keyword/replacement gate without an external judge. No recipe adds a
grant, no-judge flag, route override or new mutation. No desktop, remote pages,
records of personal data, paid calls or heldout tasks.

* Exercise a unique status readout, independent of the URL, and a separate
  native Pan right button with hash readback. Compare the actual event recipient,
  independent position and changed pixels. Use hidden, duplicated, substituted,
  inert and wrong-direction controls. Keep the unsupported scroll control.
* Exercise focused initially empty textarea and paragraph scratch fields using
  the existing simulated CUA window adapter and pinned vendor insertion. Compare
  independent exact DOM readback including interior and final blank lines. Add
  intentional loss, changed target or document, different input or session,
  tampered evidence, private fields and replay. Include a real direct CDP text
  refusal. Never use direct CDP to implement a new text action.
* A held proof must be one-shot, in memory, scoped to the actual accepted
  operation and plan, rejecting missing identity, unsupported content or secrets.
  Retain bounded enums, booleans and counts only. Redact results before commit.

## Metric and decision

The primary metric is complete guarded command workflows out of five attempted
positive cases per named source. Report map readout, pan button, direct CDP
editor and both simulated CUA editor shapes separately. Count only a planned
action, actual guarded send, session receipt, fresh observation and verified
readback agreeing with independent fixture state. Simulated bindings cannot
qualify real desktop delivery. A missing or ambiguous proof, replay, changed
recipient, unexpected input, text disclosure or false confirmation blocks the
affected route. Record any optional real CUA guest run separately and only
with an isolated disposable environment.

## Amendment • 2026-12-15

The optional real guest control uses one focused blank textarea, the same
synthetic LF sample and a fresh CUA holder on a network-detached Ubuntu X11
guest with disposable browser, session, display and profile. The operator runs
the guest launcher at a named commit. Count a pass only for one ordinary
guarded submission, an intact producer receipt, held confirmation and separate
browser-side exact comparison of trusted input, followed by holder and claim
cleanup. No fallback, no repeated or privileged input, no supplied credentials
and no paid judge. Report this check separately from the five headless cases.

## Result

**Four of five guarded workflows completed.** The [headless receipt](../../results/held-recipe-proof-v1-20261215/summary.json)
covers a clean archive of `fee51627` using Chromium 159, the pure Python path
and local fixtures. All 23 controls stopped or reported mismatches. The earlier
run at `1dc4014e` stopped before publishing a report because the bounded
exporter lacked the existing `secret_withheld` refusal. The next run admitted
that specific code and repeated the full matrix.

| Workflow | Session effect | Independent outcome |
|---|---|---|
| Direct CDP zoom on a map without a URL readout | confirmed | The original status reported increased zoom. The fixture registered the intended button and a changed canvas. |
| Direct CDP Pan right button | confirmed | Eastward longitude, unchanged latitude and zoom, the intended click and changed canvas agreed. |
| Direct CDP editor | refused | No dispatch, no field event and no successful comparison. |
| Simulated CUA window, real textarea | partial | The field comparison and separate DOM read both confirmed the exact text. |
| Simulated CUA window, real paragraph editor | partial | The field comparison and separate DOM read both confirmed the exact text. |

Each complete editor received one insertion and eight trusted DOM input events.
Both retained three empty lines, including the last line. The loss control retained
one empty line. The session effect was partial for all three. Only the separate
lossless comparison detected which fields were intact. A replay was refused.

The ordinary session confirmed some wrong outcomes, including a westward pan
and zoom-only change. The recipe rejected both. A replaced status stopped
verification. Inert, hidden and ambiguous controls did not confirm. A horizontally
scrollable map region lacked an addressable reference, so the original scroll
recipe sent nothing. The distinct button recipe establishes no wheel support.

Changing a reference, field, focus, document, origin, session, input, plan or
receipt could not obtain a comparison. The private grant and secret controls
changed metadata after synthetic input in a public session. They tested
verification refusal only. No private browser, real account or secret was used.

### Independent guest control

The [detached Linux guest runs](../../results/portable-linux-recipe-v1-20261215/)
used the actual pinned CUA driver, isolated X11 and Chromium. At `eed1a9e1`,
delivery and independent comparison succeeded, but the launcher tried to yield
a nonexistent filmed reservation. Keep this attempt unqualified. At `82cda1af`,
the launcher inspected the same private registry before start, after start
and after shutdown. The holder stopped and no requests, reservations or grants
remained. One ordinary textarea submission produced eight trusted input events,
a **partial** session receipt and a **confirmed** exact comparison. The separate
page sampler agreed without opening a second browser client.

### Decision and reproduction

Keep the comparison opt-in and all five recipes as candidates. This qualifies
the ordinary textarea in the tested guest and both map controls in the
headless fixture. The paragraph editor still has simulated window evidence.
There is no evidence here for arbitrary editors, saving or remote map services.

Run from `jevdual/` on a clean revision with an unused local results directory.

```sh
JEVDUAL_BROWSER_TESTS=1 JEVDUAL_PURE_PY=1 uv run --no-sync python -m evals.held_recipe_proof NEW_DIR
uv run --no-sync python scripts/redact_results.py NEW_DIR
```

The headless harness substitutes native window metadata, client census and
ephemeral profile discovery. Its CUA adapter also simulates the window and
uses the pinned insertion on an isolated real DOM. Its editor setup can emulate
focus where the headless launch has no desktop window. The native-button tests
explicitly disable external judgment on the harmless fixture. Recipes add no
such flag.

For the separate guest only, archive that revision under `/opt/footwork` with
the existing pinned Linux runtime in `/opt/runtime`. In a new network-detached,
non-root container without an inherited display, browser profile or session bus,
run `sh /opt/footwork/scripts/linux/recipe_holder.sh COMMIT_SHA ABSOLUTE_CHROMIUM_PATH`.
The launcher creates its own display, bus, home and app and prints bounded JSON.
It checks real focus and uses no focus emulation. Inspect `qualified` and the
individual checks. The launcher exit code alone cannot establish success.
