# Data-only app recipes

`jevdual.recipes` holds application knowledge above the interaction core, as described in
[app-extenders.md](app-extenders.md). A recipe is JSON data. It plans existing `footwork do`
operations against IDs taken from the current observation, ties that plan to the session, the
observation and the recipe content, and checks a declared postcondition against a later observation.
A recipe grants no authority and never sends input. The caller runs each planned action through
`footwork do`, with the usual grants, guards, judgment and receipts. By default, verification uses
saved observations. An explicit `--held-proof` requests a read-only comparison in the browser holder.

The five bundled recipes remain **candidates**. The [headless Chromium experiment](experiments/recipe-chromium-v1.md)
confirmed URL-based zoom on two layouts of one local map. The [holder follow-up](experiments/held-recipe-proof-v1.md)
tests visible map status, a dedicated pan button and exact text in disposable scratch editors.
The [Linux guest](../results/portable-linux-recipe-v1-20261215/) also exercised a real CUA holder
on an empty textarea. Start with a fresh observation on every new application.

## Wiring

The package exposes `add_parser(sub)`, which registers `recipe` with its own subcommands, and
`async cmd_recipe(args)`, which is the handler (`set_defaults(fn=cmd_recipe)`). It does not touch
`cli.py` or `session.py`. The product parser calls `add_parser(sub)` the same way it registers
`control`. Ordinary commands read `SESSION/session.json` and write plans only under `SESSION/recipes/`, a 0700 directory with 0600 files.

Every subcommand prints one JSON object. Exit codes:

| Code | Meaning |
|---|---|
| 0 | done, or the postcondition is `confirmed` |
| 1 | `mismatch`: the readback was read and is not what the recipe expected |
| 3 | `unreadable`: the observation cannot settle it, for example a truncated or clipped value or a missing readout |
| 4 | refused: `{"refused": true, "code": ..., "detail": ...}` |

## Commands

```sh
footwork recipe list
footwork recipe show footwork.map.zoom-in            # or: show --file my-recipe.json
footwork recipe validate my-recipe.json
footwork recipe select --session S --role textbox --section Document --operation type
footwork recipe plan footwork.block-editor.replace-text --session S \
    --input text=draft.txt --section editor=Document
footwork recipe check  --plan S/recipes/plan-<run>-0.json --session S
footwork recipe verify --plan S/recipes/plan-<run>-0.json --session S
footwork recipe propose --session S --image shot.png --sha256 <sha256 of shot.png>
```

A typical run:

1. `footwork look --session S` makes a fresh observation.
2. `footwork recipe plan RECIPE --session S ...` resolves each target in that observation and prints
   `commands`: the `footwork do` argv, then `footwork look`, then the verify (or next-stage plan)
   argv. Each argv is a list, so run it without shell re-quoting. Typed text is passed as one
   argument and a leading `-` is protected with `--`. The generated `--snapshot-id` tells `do` to
   refuse if another observation has replaced the saved snapshot.
3. Run `footwork recipe check --plan P --session S` immediately before `do`. A change in the
   stored session, generation or recipe hash retires the plan. The check reads saved state only.
4. Run the `do` argv and read its receipt. Stop on refusal or uncertain delivery. In the
   [direct editor trial](../results/recipe-chromium-v1-20261214/summary.json), the legacy command
   exited successfully even though the receipt said `dispatched=false`. After a delivered action,
   run the generated `footwork look`.
5. `footwork recipe verify --plan P --session S` evaluates the postcondition on the new observation.
   Ordinary verification resolves the selector again. Held verification requires the original
   element and the original candidate ID with a fresh reference.

A multi-stage recipe plans one stage at a time. Plan each later stage with
`plan RECIPE --after PREVIOUS_PLAN` on a fresh observation; it keeps the run, inputs and baseline.

`select` lists the candidates of the saved observation that match a role, label, section and
operation, with their IDs. It is read-only. Those IDs are valid only for that observation's
generation.

## One-shot comparison in an owned browser

Use an ordinary browser session with a live Footwork holder. Start with `footwork look`.
Choose one of these commands for the current surface. The draft input is a UTF-8 file inside
the session directory. Only use non-sensitive sample text. The plan and command arguments
include the requested input.

```sh
footwork recipe plan footwork.block-editor.replace-text --session S --held-proof --input text=draft.txt
footwork recipe plan footwork.map.zoom-in-readout --session S --held-proof
```

Follow the generated command arrays, including the final `recipe verify ... --held-proof`.
`recipe check` validates the saved commands against the recipe, input and observation. A successful
plan arms a single comparison for up to three minutes. Proceed only with its matching `do`, one
fresh `look` and one verification. A refusal, uncertain delivery or expired proof is a stop.
Inspect the current state before deciding whether any further action is appropriate. Repeating
an input can duplicate text or zoom twice.

* **Editor.** The element must be the only textbox on the top-level page, visible, focused,
  labelled with `aria-label` and initially empty. Supported shapes are a textarea and a
  `contenteditable` textbox containing simple pre-wrapped paragraph or div blocks.
  The input accepts up to 4,096 characters with LF line breaks. The check compares the full typed
  value including spaces, final line breaks and empty lines. It cannot verify formatting or saving.
  The normal `do` receipt can be `partial` because the browser preview folds whitespace. The
  comparison requires a complete delivery count and reports that original `session_effect`
  alongside its own `status` and `basis`. It never rewrites the receipt. Direct CDP text input
  remains unsupported.
* **Map status.** One visible, unobscured, plain-text `role=status` element must expose
  coordinates and zoom, for example `40, -3 zoom 5`. The holder compares the same element
  before and after the labelled zoom button action, even if the URL has no map coordinates.
  Changing the readout can verify zoom. It cannot establish map tile quality or persistence.
* **Scope.** The holder rechecks the session claim, process, pinned tab, full URL, document and
  element. It matches the actual reference, action and input digest, then binds the journal
  suffix at the final observation. The comparison returns no observed text or coordinates.
  It accepts only these built-in recipes. Private grants, secret-bearing sessions, recording,
  filmed actions, native sessions, custom files and section overrides are excluded.
  Stored plans alone cannot authorize a comparison. As with all local session files, keep the
  directory private and avoid concurrent changes.

## Invalidation

A plan records:

- **Scope** includes session directory and ID, app, pid, window ID, mode, native scope, posture,
  authority and browser origin. The scope hash covers the complete persistent browser pin,
  including process incarnation, profile, port and page. A connection-local CUA tab handle can
  rotate while that pin stays stable. For legacy observations without a pin, a changed handle
  still invalidates the plan. A recipe cannot enable actions on an unpinned browser session.
- **Generation**: the session's `visual_generation` and `last_snapshot`.
- **Recipe**: ID, version and canonical content SHA-256. A file recipe is re-read and re-validated on
  every `check` and `verify`, so an edited file is detected.

| Command | Refuses with |
|---|---|
| `check` | `recipe_version_changed`, `scope_changed`, `generation_changed` (any later observation retires the IDs), `session_closed`, `action_pending_receipt` |
| `verify` | `recipe_version_changed`, `scope_changed`, `stages_remaining`, `no_fresh_observation` (no observation since the plan) |
| `plan` | `observation_required`, `action_pending_receipt`, `recipe_mode_mismatch` / `_app_` / `_origin_`, `target_missing`, `target_ambiguous`, `target_operation_unavailable`, `viewport_unreadable` (no baseline, so it could not be verified) |

`verify` cannot prove that the planned `do` ran. It requires a newer observation than the plan's and
no pending receipt. A confirmed postcondition establishes the declared readback and nothing more
about the business effect (`business_effect: "not established by this check"`).

## Schema (version 1)

The top-level keys are `schema`, `id`, `version`, `title`, `provenance`, `match`, `targets`, `stages`,
`postcondition`, and optionally `inputs` and `limitations`. Every object has a closed key set. An
unknown key gives `unknown_field`. A key that would carry authority, a route or a raw target gives
`forbidden_field`: `authorize`, `grant`, `posture`, `route`, `driver`, `provider`, `token`, `x`, `y`,
`coordinates`, `bounds`, `element_id`, `pid`, `window_id`, `tab`, `secret` and similar.

- **Targets** are selectors: `role` (a list), and optionally `label` and `section`, each
  `{"match": "equals|prefix|contains", "text": ...}` (case-insensitive), and `operation`. A selector
  that is only a number, such as `"12"` or `"#12"`, is refused with `raw_id_in_recipe`, and so is a
  numeric stage target. Selection must find exactly one candidate.
- **Stages** use only `click`, `type`, `append`, `enter`, `scroll` (`direction` up/down/left/right,
  optional target) and `key` (one unmodified key from Up, Down, Left, Right, PageUp, PageDown, Home,
  End, Escape, Tab, Return). `hotkey`, `menu`, `navigate`, `drag`, `move` and `hover` are not
  available. A recipe has at most four stages, each with one action.
- **Text** for `type` and `append` must be `"$input"` naming a declared input
  (`{"kind": "text", "max_chars": N, "multiline": bool}`). A recipe cannot contain literal typed
  text, a `{SECRET}` reference or an `@carried` value. At plan time, input text that contains
  either form is refused (`input_placeholder_refused`), so a recipe never routes a secret.
- **Provenance**: author, basis and qualification (`candidate`, `qualified` or `failed`). A
  `qualified` recipe must name a date and evidence references.
- **Postconditions**:
  - `structured_text_exact` `{target, input}`: the value read back is split on LF and compared line
    by line with the typed input. Only CRLF and CR are changed to LF. Nothing is stripped. A mismatch
    gets a category: `blank_lines_lost`, `outer_whitespace_changed`, `line_whitespace_changed`,
    `truncated` or `content_differs`, plus `first_difference_line`. A truncated value
    (`value_truncated`) or a missing value is `unreadable`. Both current browser semantic
    adapters collapse whitespace. Saved browser values therefore return `unreadable` even when
    they appear to match. A separate lossless read can check the comparison in isolation.
  - `viewport_change` `{readout, format, expect}`: the readout is the page URL (browser) or a
    target's label or value. The formats are `hash_zoom_lat_lon` (`#map=Z/LAT/LON`),
    `at_lat_lon_zoom` (`@LAT,LON,Zz`) and `text_lat_lon_zoom` (`LAT, LON … zoom N`; with more than
    one pair it is unreadable). Multiple `map=` claims in one fragment also make the viewport
    unreadable. `expect` gives `zoom` (increase, decrease, unchanged or any),
    `center` (moved, east, unchanged or any) and `min_center_shift` in degrees, wrapping longitude at the
    antimeridian. The baseline is read at plan time. Pointer position and movement are never inputs
    (`pointer_considered: false`): a pointer that moved while the viewport stayed put is a `mismatch`
    with `no_viewport_change_at_bound`, and a viewport change confirms with no pointer record at all.

## First-party recipes

| ID | Modes | Plans | Verifies |
|---|---|---|---|
| `footwork.block-editor.replace-text` | browser, native | `type EDITOR TEXT` on the single `textbox`/`AXTextArea` offering `type` (narrow with `--section editor=...`) | exact text where available, including a held scratch check. Saved browser previews alone are unreadable |
| `footwork.map.zoom-in` | browser | `click` the unique button labelled "Zoom in" (case insensitive) | URL `#map=` zoom increased |
| `footwork.map.pan-right` | browser | `click` the unique "Pan right" button | longitude moved east across less than half a turn, latitude and zoom unchanged |
| `footwork.map.pan-scroll` | browser | `scroll right` on the region labelled "…map…" | center moved, zoom unchanged |
| `footwork.map.zoom-in-readout` | browser, native | `click` "Zoom in" | readout label or held status `LAT, LON … zoom N`, zoom increased |

Their `limitations` lists are part of the data (`recipe show`). A missing map scroll reference
stops the scroll recipe. The separate button recipe requires an explicit choice and a matching
button. It never redirects a wheel event to the page.

## Advisory visual proposals

`recipe propose` suggests text-like and icon-like regions in one PNG. The caller allows the PNG
explicitly, by a path inside the session (no symlinks, no `..`) and its exact SHA-256. The analysis
is local and light: Pillow edge detection on a copy scaled to at most 640 px on its longest side,
then 8-connected components, classified by size and aspect ratio. Near-duplicates (IoU > 0.7) are
dropped, and so are icon boxes inside text boxes. That overlap rule is an idea taken from
OmniParser's `remove_overlap`; no code is copied, and no model, download or network is involved.

The output is `advisory: true, dispatchable: false`. It gives boxes in image pixels and as ratios,
and records provenance: method and version, parameters, image hash and path, the session's
observation generation, and `models: []`. Nothing accepts these boxes as targets. To act on a
region, find the element with `look` and `recipe select`. Sessions that have handled a secret
refuse with `secret_session`. Whether the image shows the live window is only the caller's claim.

## Privacy

- No recipe output includes an observed field value. `select` reports only `has_value`, and leaves
  even that out in a secret session.
- `verify` reports line, blank-line and character counts and a category, never the text. In a
  secret session it also withholds the viewport `before` and `after`.
- Plans store the typed input in the private plan file, because `verify` needs it, and stdout does
  not echo it a second time. The session directory is the task's private evidence, as for every
  other session file.
- Recipes carry no IDs, coordinates, accounts or resource identifiers. IDs exist only in plans,
  bound to one observation generation.

## Limitations

- A selector can use only the saved candidates. Ambiguous labels refuse. A visible map region
  or status line may have no addressable candidate, even if structural inspection can see it.
- Ordinary `verify` assumes the observation after the plan followed the planned action. It cannot rule out
  another actor's change in between. Use `check` right before `do` to narrow the window.
- There is no global registry, loader or automatic learning. Recipes come either from this package
  or from an explicit `--file`.
- Proposals are heuristics on synthetic-style UI and are uncalibrated on real screenshots.
