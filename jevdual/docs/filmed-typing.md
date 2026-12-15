# Filmed phrase typing

The owned browser bridge paces a single authorized `type` or `append` action when its filmed take
has profile `efficient`, `natural`, `presenter`, `precise` or `reduced-motion`. Other profiles,
unfilmed sessions and older filmed records use the existing single-call behavior. The session owns
profile selection, the exclusive desktop reservation, and the authorization decision. This module
adds no CLI command or native keyboard route.

## Field identity across focus changes

A browser may rank its focused field first in a new menu. A number from an earlier
menu is never used to target the next edit. On named filmed profiles, an owned
reserved browser can add the DOM node ID and a document fingerprint to each field in
a small form. This optional read supports up to six visible, distinctly labelled text,
search or textarea controls. It compares the current ref's geometry and the hit at
its centre with the control and its label in the isolated main frame. It returns no
text values. Legacy profiles and private grants skip the extra read.

When these identifiers are present, the next snapshot and the focused insertion
checks must agree with both. Losing either identifier stops that edit. The film
journey requires a new plan for each command. It can accept a changed numeric index
between commands only when the original document and field identity still match.

## Who can receive input

A focused, fully visible main-frame field must be under the verified pointer in the original
window and tab. The active command must hold the filmed reservation. The holder checks for other
DevTools clients and rechecks the command claim before each send. The CUA driver remains the sole
writer. Each burst uses the same authorized ref, `insert_text`, `replace=False` and the verified
filmed point. No selection, refocusing, synthetic mistakes, clipboard operation or replay is used.

* Text, search, telephone and URL inputs require an exact value and selection at the end.
  A textarea also supports line feeds. Impossible lengths and multiline input to a single-line
  control are refused.
* A contenteditable host can contain inline text, direct paragraph or division blocks, and
  supported inline formatting. Each block boundary contributes one LF. A solitary BR in an
  otherwise empty block is a placeholder. Other BRs contribute LFs. The reader compares every
  character, including blank lines, combining marks and terminal whitespace. Rich hosts that
  would convert required ordinary spaces to nonbreaking spaces are refused before input.
* `type` requires an empty field. `append` can extend a nonempty field only when its entire observed
  prefix matches the live field exactly and the collapsed caret is at the end. A truncated
  observation cannot authorize this. No prefix is reconstructed or sent.
* Password fields, masked controls, payment and one-time-code autocomplete controls cannot
  qualify for pacing. Unsupported structures and fields stop the operation. Input is bounded
  to 8,192 UTF-16 units including the prefix and 1,024 bursts. CR, NUL and empty input are refused.

## Delivery and evidence

`plan_typing(text, profile)` returns immutable bursts of extended Unicode graphemes. Pauses are
minimums before a burst. Field checks, driver work and scheduling add elapsed time. Inter-word
spaces travel with the following word. The base plan gives each LF its own insertion.
In a qualified rich editing host, a single interior LF between non-whitespace bursts
travels with the next burst. This lets Chromium open a populated block without exposing
a temporary extra blank line to input listeners. Both pauses are preserved before
the combined burst. The new block must immediately follow the previously verified one.
Leading, indented, consecutive and terminal line breaks stay separate.

The reader resolves the pinned process incarnation, profile, port, unique page and exact URL.
It verifies the browser PID over loopback, then compares a fixed predicate in the main frame's
isolated world. The predicate returns identities and guard outcomes to the holder. It never
forwards a field value. The bridge checks document generation, focused editing host, terminal
block, caret position and the complete prefix after each acknowledged insertion and again after
each pause. An LF may create a new terminal block. An initial LF on a bare empty host can create
both empty blocks. An independent final check follows a brief settling interval.

The driver checks the ref, document, focus and point at delivery. The extra caret, block and
prefix checks bracket the driver call. A transient change entirely inside that call can escape
those checks. Exact means the observed field at the final read. It says nothing about later
changes, application persistence, submission or an editor requiring `beforeinput`. The existing
filmed insert fires a trusted `input` event in the local Chromium controls.

## Session integration

Pass `secret=secret_used` in the browser action keyword arguments for both `type` and `append`
after resolving the original command, including a carried value or a string with embedded
placeholders. Mark other known private values the same way. A profiled private action makes
one plain call with no pacing plan, prefix inspection, retained argument or driver diagnostic.
A DOM-only sensitive indication discovered during preflight refuses before any text is sent.
Never fall back to another route after an attempted insertion.

For private input, keep `intended` empty in retained state. Withhold all field, page, error,
carry, screenshot and observation text that can contain a partial value before rendering or
saving it. Replacing only the complete secret misses truncated values, short fragments and
transformed text. Use fixed status messages and allowlisted non-text metadata. Preserve this
withholding on later observations until it is safe to resume normal logging.

After an ordinary action, read `getattr(eff, "typing", None)`. The record identifies the
producer, version, operation, target ID, profile and field kind. It contains counts and
per-burst status, boundary, requested pause and monotonic nanosecond offsets from action start.
The record omits input text, field values, labels, URLs, driver diagnostics and DOM identifiers.

| Outcome | Interpretation |
| --- | --- |
| `exact` | All bursts acknowledged and independently verified, with a matching settled full field. |
| `not_sent` | Text was withheld. A pointer approach may already have moved. |
| `partial` | A verified prefix was sent before the sequence stopped. |
| `unknown` | An insertion may have landed without sufficient evidence to confirm the full result. |

Store this record alongside the pending browser action and consult it before the ordinary
trimmed preview comparison in the field receipt. Bind it to the same target and operation.
Only `exact` with a confirmed effect and matching counts supports the immediate exact field
claim. A missing or conflicting later observation cannot strengthen it. Never promote
`partial` or `unknown` using a preview, generic page diff or driver acknowledgement.

The pinned browser menu collapses whitespace in field previews. For a short public field
(under 200 characters) where this changes the text, the first fresh snapshot can trigger
one additional isolated read of the same focused field. It must verify every character,
the caret, the DOM node, the editing blocks and the document at the original pointer
position. The normalized preview alone cannot verify an insertion. The new evidence is
used only for the current receipt. It does not replace the menu used by later commands.

Cancellation propagates. `bridge.interrupted_typing` holds the text-free progress record when
available. A possibly dispatched cancellation ends the in-memory take. Save that latch and
progress before re-raising at the session boundary. Process death requires separate session
custody. No burst is retried automatically.

## Local verification

The offline suites are `tests/test_typed_input.py` and `tests/test_filmed_typing.py`. With
`JEVDUAL_BROWSER_TESTS=1`, `tests/test_typed_input_browser.py` launches a disposable headless
Chrome, exercises the actual holder socket and isolated reader, and runs the pinned driver's
filmed insert function against local markup. It simulates the desktop, CUA binding and client
inventory. It enables document focus emulation only inside the headless fixture when required.
