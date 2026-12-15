# Filmed typing in a native scratch field

Use an editable macOS text field in an app you control. The field must be focused
in the frontmost main window, with a collapsed caret at the exact end of its text.
Start with an empty field for `type`. A plain text area can also accept `append`.
Use a disposable draft for rehearsals.

For example, focus a blank TextEdit document and start a profiled take.

```sh
footwork start "Show a draft" --app TextEdit --mode exclusive_desktop \
  --pointer-motion filmed --performance-profile presenter
footwork look
```

Choose the current field ID from the observation. In this example it is 12.

```sh
footwork --json do type 12 "A short message, ready for review."
```

Native append starts a new line unless the field is empty or already ends with
a line feed. Footwork plans that separator along with the supplied text.
Consecutive blank lines and terminal whitespace are significant. An existing
value must match the exact AX read. A trimmed or truncated menu value can
therefore prevent an append.

## Scope and delivery

The opt-in profiles use the [same phrase planner](filmed-typing.md) as browser
typing. Pauses are minimums, with additional time for state checks. The default
`legacy` route keeps its existing behavior.

- Only ordinary native `AXTextField` and `AXTextArea` controls with a readable
  full value, readable empty selection and confirmed insertion support qualify.
  Line feeds require a text area. Input is bounded to 8,192 UTF-16 units including
  prior text and the separator, and at most 1,024 bursts.
- Footwork checks the active desktop reservation, process start time, frontmost
  app, window, document, field identity, bounds, hit test, pointer and focus.
  The full text and UTF-16 caret are checked around each insertion and after a
  brief final settling interval. Any supplied append resource check remains in
  force.
- Each burst makes one `AXSelectedText` write on the retained field. The route
  never focuses another field, sets a selection, pastes, simulates Return or
  retries after an uncertain result. An editor that rewrites the text or moves
  the caret interrupts the sequence.
- Explicit secrets and detected secure or masked fields are refused before
  planning. The field checks cannot recognize every custom credential UI.
  Keep credentials out of demo sessions. Native web views, unqualified editors,
  Linux controls and explicit foreground web delivery cannot use this route.

## Evidence and limits

Pass `secret=True` on the native bridge call for any known private value.
A profiled native typing record uses producer `footwork.native.typed_input`,
version 1, and the original target ID. Events share the browser record's
`index`, `boundary`, `pause_ms`, `start_ns`, `end_ns` and `status`. Times are
monotonic nanosecond offsets from the action start. The record contains no
entered text, field value or AX diagnostic. An ordinary session can still store
public command text and visible observations.

Only `exact` indicates that every insertion was acknowledged and independently
verified, followed by a matching settled field and caret. `not_sent` means no
text was sent, even if the pointer moved. `partial` identifies an interrupted
verified prefix. `unknown` records a possible send or unverified result. Inspect
the current field before continuing. Cancellation retains the text-free record
in `bridge.interrupted_typing` and ends the take if input could have landed.

The reads and AX setter are separate calls. An intervening change can escape
detection. An exact field read proves neither saving nor application submission.
The offline fixture exercises the native bridge and AX call contract with a
simulated field and pointer. It does not qualify any live app or recording.

From `jevdual/` run the following for focused offline checks.

```sh
uv run --no-sync pytest -q tests/test_native_typing.py
```
