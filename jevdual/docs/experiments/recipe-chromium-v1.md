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
