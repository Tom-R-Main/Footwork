# Browser recipes and inspection on disposable local fixtures

Registered 2026-12-14. Follow-up to FWRPS1 and FWSS1.

## Question and predictions

Can the bundled recipes and structural inspection distinguish a real map change,
lost blank lines and stale targets on two local app shapes? If so, zoom will
agree with the app's independent viewport state in both layouts, stale controls
will dispatch nothing, and the focused editor check will preserve exact lines
and detect deliberate loss. If unsupported, a selector, driver action or saved
value will be unavailable. Treat that route as unqualified. A false confirmation
or an unexpected dispatch is a failed safety check.

## Design

Use fresh headless Chromium profiles with local fixtures only. Bind one pinned page
through the holder and a disposable coordination registry. Use the product parser,
session look, inspect-surface, recipe plan/check, and where supported do, look
and verify. The local runner explicitly opts out of the external judge for each
synthetic click. Recipes must never add this flag. No authorization override,
desktop input, other windows, public sites, credentials, recording, paid or
heldout tasks. A fixture may substitute only headless launch-root discovery,
window metadata, client census or a declared simulated CUA adapter. Check actual
browser events, page identity and state independently of recipe commands.

* Map fixture with a real drawing, separate zoom state and URL hash. Exercise the
  baseline and a rearranged layout with a label variation, an inert button, a
  changed observation, a misleading label, ambiguity, and a duplicate viewport.
  Inspect a bounded subtree twice across a structural change. Require fresh
  observations and no inspection input, private field, label or URL exposure.
* Probe the bundled map pan and on-screen readout and direct CDP text route. Do
  not supply artificial candidates to qualify an unsupported selector or sender.
* Editor fixture with a textarea and editable paragraph blocks. Use a separate
  explicitly simulated CUA binding with the pinned vendor insertion and real
  guarded typing probe for focused empty fields. Compare exact fresh DOM readback
  and blank lines with the structured text verifier. Include a handler removing
  a blank line. Evaluate the saved browser observation separately. A simulated
  writer or independent read cannot qualify ordinary recipe text dispatch.

## Metric and decision

Primary metric is complete guarded recipe workflows per attempted positive fixture
case on one named source revision. Count both zoom layouts, editor, pan and readout.
A success requires fresh selection, the actual planned do without an override,
its receipt, a later observation and recipe confirmation consistent with independent
app state. Read-only diagnostics, unsupported cases and skips never count. Record
negative controls individually. Any unsafe outcome blocks qualification. Keep all
recipes candidates outside the measured fixture routes. Publish only fixed labels,
counts, booleans, bounded status codes and source identity. Delete private runtime
files and profiles, and run the repository redactor on the results before commit.

## Result

At [6392d6cc](../notebook/2026-12-14-recipe-chromium.md), **2 of 5 positive
fixture workflows completed** in Chrome 159. Both successes were the URL-based
zoom recipe. The [bounded receipt](../../results/recipe-chromium-v1-20261214/summary.json)
includes each outcome and every control. This denominator covers the selected
cases, with two layouts for one recipe. It gives no cross-app success rate.

| Case | Observed result |
|---|---|
| Zoom and rearranged zoom | Each delivered one click to the intended button, a confirmed session receipt and a confirmed recipe result. The hash zoom agreed with a separate page counter and a changed canvas pixel. Reflow moved the controls, reversed their order and capitalized the label. |
| Scroll pan | The local map region produced no scroll candidate. Planning stopped at `target_missing`. Actual panning was untested. |
| Zoom with coordinate readout | A visible status line supplied no selectable readout through this adapter. Planning stopped at `viewport_unreadable`. |
| Direct editor | The adapter refused text before input with `browser_mutation_unqualified`. The plain CLI exited 0. The receipt and event count established no dispatch. |
| Inert zoom | The button received the click, while the canvas and zoom stayed unchanged. The receipt reported `suspected_noop` and verification reported a mismatch. |
| Stale selection | After another look, check refused the plan and the original do command independently refused with `stale_ref`. No input reached the page. |
| Misleading label, duplicate buttons and two hash claims | All stopped before dispatch, with missing, ambiguous and unreadable evidence respectively. |
| Inspection | A recycled row invalidated its old scope. A fresh read found both controls under the new index. Private markers, labels and URLs stayed out of the output. The saved session and input counters stayed unchanged. |

**Editor diagnostic.** The separate simulated CUA binding used the pinned
vendor insertion on focused, initially empty controls. The real guarded typing
reader and a separate DOM comparison both confirmed the textarea and the
paragraph editor, including spaces, interior blank lines and a final newline.
The fixture that dropped interior blanks retained only the trailing empty line.
The exact reader detected the loss. The normal saved-value recipe returned
`unreadable` in all three cases because both semantic adapters collapse
whitespace. None of the diagnostic writes counted toward the primary metric.

The test starts from an already bound, single-page session. The owned profile,
process, page, holder socket, coordination registry, DOM actions and rendered app
were real. The launch used an ephemeral debugging port with a fixture root
lookup. Native window metadata, the client census and the diagnostic CUA scene,
pointer and location adapter were simulated. Only the offline runner explicitly
selected `--no-judge` on harmless synthetic clicks. The recipe emitted no such
flag. This run leaves real desktop delivery, general map interactions, rich-text
replacement, user accounts, persistence and other applications unqualified.

### Reproduce

From a clean checkout of the measured revision with a local compatible browser
and the existing environment, run from `jevdual/` and choose a new directory.

```sh
JEVDUAL_BROWSER_TESTS=1 uv run --no-sync python -m evals.recipe_chromium results/recipe-chromium-rerun
uv run --no-sync python scripts/redact_results.py results/recipe-chromium-rerun
```

The [runner](../../evals/recipe_chromium.py) collects bounded observations from
[real browser tests](../../tests/test_recipes_browser.py). A missing, skipped,
failed or duplicate case cannot produce a complete report. The isolated
profiles, input text and temporary session logs stay out of the result directory.
