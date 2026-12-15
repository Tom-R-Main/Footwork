# Reading one GTK Writer paragraph on X11

Footwork can check a single, focused paragraph in a LibreOffice Writer scratch
document using the X11 and AT-SPI adapter. The GTK layout described below is
**read-only**. A complete read does not establish the file path, saving, or
permission to edit the document. This route is separate from native Wayland
and the [Mousepad document workflow](linux-support.md#exact-text-and-document-scope).

## When a read qualifies

The caller supplies the original process, XID, paragraph role and exact screen
rectangle. Footwork verifies a single AT-SPI application in that process, the
process incarnation, the GTK toolkit and the `soffice.bin` executable. It checks
the active XID and exact client and decoration bounds. The isolated X11 query
compares a digest of the complete UTF-8 window name with the AT-SPI frame names.
No title suffix, filename guess or window ordinal identifies the target.

The bounded window scan must find one text document and one paragraph. The
paragraph must be focused, focusable, enabled, showing, visible and contained
in the document. The document must be inside the client. Two complete text
reads must agree. Footwork verifies the retained objects, state, frame bounds,
child lists and document name around those reads.

### GTK and Writer each report a parent

GTK lists a root pane beneath a panel. The pane reports a distinct internal
Writer frame as its parent. Both must belong to the same original bus owner
and list the exact same pane as their only child. The internal frame must be
active and have the canonical null parent, index -1, the decorated window's
origin and width, and the client's height. Every other step from application
to paragraph must agree in both directions. A different parent after binding
invalidates the read.

### Inactive panels

A dialog, alert, file chooser or active modal blocks this route. GTK can also
publish inactive, empty panel slots directly under its frame. Each slot must
be a unique, same-owner, enabled leaf with no activity, focus or visibility.
The frame may be its direct parent. For GTK toolbar popovers, Footwork also
requires all of the following.

- The unnamed panel has the offscreen sentinel rectangle, index -1 and only
  the enabled, sensitive and modal flags.
- Each slot points to a distinct inactive toggle button. Every intermediate
  parent in its hidden toolbar must reciprocally list the child exactly once
  at the reported index, within the existing traversal and time limits.
- Every path closes through the same hidden scroll pane. Its parent must be
  the original root pane. It reports the index immediately after the root's
  listed children and is absent from that list.

The adapter retains these references and states across the read. It never
infers membership from the number of slots. A panel opening, receiving focus,
changing ownership or gaining a child prevents completion.

## Refusal and recovery

If focus or layout changes, inspect the intended window again. A stale handle
cannot retarget a different paragraph. The split-parent path never advertises
write capabilities. Replacement and append refuse with `not_writable` even
if a toolkit advertises EditableText. A mismatched append precondition still
refuses with `precondition_changed`. There is no keyboard or clipboard fallback.

The checks use separate accessibility calls. A transient change between calls
can escape observation. The route covers the inspected GTK layout only.

## Evidence

The [isolated Writer receipt](../results/portable-linux-v1-20261214/x11-writer-5074681c.json)
covers Ubuntu 24.04.5, LibreOffice 24.2.7 with GTK3, AT-SPI 2.52 and Openbox on
Xvfb. The exact paragraph read succeeded, the stale precondition was rejected
and the retained element was rejected after window movement. The requested
append was refused. The independent observer recorded the same text digest
before and after both refusals. The registered workflow expects edited text,
so its final comparison reports `readback_mismatch` and the full Writer
workflow remains unqualified. The [Mousepad control](../results/portable-linux-v1-20261214/x11-mousepad-5074681c.json)
completed the append and independent readback on the same source revision.

The real probe exercised the Linux adapter on disposable documents. The CLI
scenario used a simulated driver. The probe does not qualify other desktop
layouts, private documents, a full installed Writer session or a recording.
