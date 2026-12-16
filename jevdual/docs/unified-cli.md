# Install once, use the Footwork CLI

Footwork ships one `footwork` executable for its browser, desktop and auxiliary tool families. Discovery does not start a driver or contact a model:

```sh
footwork tools                         # brief catalog by default (--detail full for complete metadata)
footwork schema                        # envelope and command schemas (`schema do` lists all 12 do operations)
footwork doctor                        # brief readiness by default (--detail full for paths & artifact pins)
footwork --json look --session DIR     # structured observation data (elements, receipt, page_text)
footwork --json mobile capabilities    # offline Android Emulator and iOS Simulator support
footwork --json apps                   # running desktop apps grouped by PID (--all includes non-running/background)
footwork --json glide X0 Y0 X1 Y1 --mode exclusive_desktop --app NAME  # smooth multi-waypoint pointer glide (no button)
```

On Linux Hyprland Wayland sessions, `windows --pid PID` falls back to read-only Hyprland IPC (`source: "hyprland.ipc"`, `xwayland`, `bindable`) when X11 window discovery returns empty, `find_window` / `menu` refuse native Wayland windows with typed `window_native_wayland` (`GDK_BACKEND=x11` / `QT_QPA_PLATFORM=xcb`), and `start --browser` fails fast with `browser_window_native_wayland` unless `FOOTWORK_CHROME_OZONE=x11` is opted in for Footwork's owned Chrome. On Linux, `doctor` (including `doctor --strict` and `invoke doctor`), `windows`, and `apps` also report live `x11_display` socket liveness (`x11_display_unreachable` blocks `doctor --strict` with `exit_code: 1` and `command_completed: false`); Wayland pointer hit-testing honors `FOOTWORK_IGNORE_OVERLAY_NAMESPACES` for known pass-through HUD/recorder overlays.

The catalog states each family's actual commands and prerequisites. Missing hardware, OS permissions, optional runtimes or an injected browser adapter remain explicit gaps; discovery does not grant access.

## Choose an installation profile

The base `jevdual` wheel is the light profile: judgment, exact file checks, owned CDP and read-only
Lightpanda support without CUA or browser-use. Chrome and the pinned Lightpanda executable remain
separate prerequisites for their respective routes.

| Selection | Additional dependencies |
| --- | --- |
| `jevdual` or light bundle | No native or agent dependencies |
| `jevdual[desktop]` | Pinned CUA, PyObjC on macOS, Jeepney on Linux |
| `jevdual[agent]` | Pinned browser-use |
| Full bundle | Desktop and agent extras, plus simulator tools unless `--core-only` is selected |

`footwork tools` and `doctor` report the profile observed from installed distributions; Python does
not retain the extras originally requested. This reports dependency presence, not qualified runtime
access. An unsupported native request in a light environment refuses with `effector_unavailable`
before creating a driver. Install the matching full bundle to use those commands.

## Build one bundle

From `jevdual/`, build a light bundle using existing Python:

```sh
python scripts/sync_tool_resources.py --check
python scripts/build_agent_bundle.py --profile light --output /absolute/owned/footwork-light-bundle
```

For native desktop, the legacy browser route and the browser-use agent, build a full bundle with uv
and the [CUA native build prerequisites](upstream/cua-driver-build.md):

```sh
python scripts/build_agent_bundle.py --profile full --output /absolute/owned/footwork-full-bundle
```

Both bundles contain the same portable Footwork wheel, `install.py`, and a SHA256 manifest. The full
bundle additionally carries the exact host-platform CUA wheel. To reuse a checked native wheel,
pass `--cua-wheel /absolute/path/cua_driver.whl` to the full builder; its source pin must match.
The light builder never builds or carries CUA. No registry publication is required.

Install the chosen bundle into a new environment:

```sh
python /absolute/owned/footwork-light-bundle/install.py --profile light \
  --venv /absolute/owned/footwork-env --python 3.12
/absolute/owned/footwork-env/bin/footwork tools
```

For a full bundle, use its path and `--profile full`. A mismatched profile refuses before creating
an environment. Use the absolute executable from the agent host or add its `bin` directory to PATH.
On Windows the executable is under `Scripts`. Existing environments are refused rather than
overwritten. The installer uses an existing Python and either uv or venv with pip/ensurepip.
It never downloads Python or compiles dependencies: missing compatible binary wheels stop
installation. The full bundle's CUA wheel must match the interpreter's OS and architecture before
an environment is created; Linux wheels also require compatible system libraries.

`--offline` disables network access to package indexes. Supply compatible wheels for every selected
transitive dependency in the bundle directory; locally cached uv artifacts may also be available.
`--core-only` omits simulator dependencies from full installs. Node, ffmpeg, cameras, platform
libraries and applicable OS grants remain separate prerequisites. Swift/Vision OCR is macOS-specific.
These profiles do not establish a RAM or startup improvement; small-host measurement is separate.

## Browser and computer operations

The legacy `footwork browser start/look/do` verbs and `footwork desktop` route to the existing session commands. `start`, `look`, `do`, `read`, `done`, and `status` retain the existing admission checks, fresh target identities, receipts and completion verification. Browser start uses Footwork's dedicated Chrome; desktop start selects a running native app. Use separate explicit `--session` directories for independent tasks. Initial same-Space Chrome attachment may require bringing that owned Chrome window to the foreground.

For delayed native controls after navigation, use `footwork look --until "Song description" --timeout 10 --session /absolute/session`.
This repeats fresh read-only observations until an exact offered candidate label appears, with a
0.1–60 second deadline (default 10). It sends no input and prints the final available observation.
Timeout exits 6; partial coverage does not establish absence. A matching title, address value or page
text does not satisfy the check. Duplicate labels can satisfy appearance but retain all existing action
ambiguity checks. Appearance proves neither task completion nor that an action is authorized.
The deadline bounds cooperative observation and polling; driver shutdown still runs to completion.
This option currently supports native sessions only; ordinary `look` is unchanged.

On macOS, typing into a web field through a native app session requires
the pinned `cua-driver` build ending in `.edge1.focus2` for background input.
Footwork checks the installed version before selecting existing text or
inserting anything. A web frame can acknowledge a focus request while the
outer editor still owns keyboard input. If exact focus cannot be confirmed,
inspect the intended field and its value before continuing. A refusal to type
can follow an earlier selection. The receipt keeps that earlier input.

`footwork do type "Observed web field" "Text" --web-text-delivery foreground`
explicitly uses the focus-guarded native web text route. It accepts the
current pin or an earlier explicitly qualified foreground build. Whole-field replacement
of existing text needs the pinned `focus2` build because earlier drivers could send Select All
to another field. Start a session with
`--mode foreground_permitted` or `exclusive_desktop`. Shared foreground mode still requires three
seconds without human input. Existing action and replacement authorization gates apply;
`--no-judge`, browser mode, append and other operations refuse this option. A non-web target also
refuses before field mutation.

This is an explicit operation, never a fallback after uncertain background input. For a replacement,
the route activates the exact window, reobserves the field, sends a token-bound foreground Select All,
then revalidates identity/value and independently reads the complete selection before typing.
The driver proves addressed field focus inside its foreground activation guard before text synthesis.
If selection or delivery becomes uncertain, the command stops without retrying. A retained SDK
zero-text refusal stays separate from earlier preparation input. Read the receipt and inspect the
rendered field: AX value agreement does not establish that the renderer or server accepted the edit.
The exact target must have a readable current value; missing readback is never assumed empty.
The strict route requests positive character pacing, disabling the SDK's batched partial-tail retry
even if web ancestry cannot be established during delivery.

To edit only an existing selection, add `--web-text-range START:LENGTH`, measured in UTF-16
code units. For example, `footwork do type "Lyrics editor" "signal" --web-text-delivery foreground
--web-text-range 0:0` inserts at an already observed caret at offset zero. The option does not set
a caret/selection offset or send Select All. It first makes one explicit AXFocused preparation write,
requires independent application-focused-element equality and the exact bound key window, then
reobserves/rematches the unchanged field and proves focus again. Focus acknowledgement alone is
insufficient. Independent fresh AX range and selected-text
reads must exactly match the requested slice of the unchanged raw field value. Surrogate splits,
out-of-value ranges, and values/results above 65536 UTF-16 units refuse before text synthesis.
The receipt compares the complete resulting value, including preserved prefix, suffix and trailing
whitespace. Unavailable or contradictory readback stays unverified. This is separate from whole-field
replacement; it does not normalize an AX terminal newline or establish rendered/server acceptance.
Focus preparation and text dispatch have separate evidence: if a preparation attempt precedes a
failure, the overall input remains uncertain while a code-boundary receipt can establish that
`type_text` was never called and zero text characters were dispatched. Focus is not retried; only
its independent readback is polled until a 0.2-second cooperative deadline before refusing text.

For an ordinary native multiline whole-field replacement, a complete untruncated readback that
differs only in its internal LF pattern is `unverifiable`. Every non-LF character must match exactly;
this classification neither normalizes the field nor confirms the edit. Obtain independent readback
before retyping, since AX serialization can differ from copied content. Non-LF mismatches, browser
and secret handling, trailing-whitespace legacy behavior and strict selected-range comparison keep
their existing rules. A native menu invocation with no visible change is also `unverifiable`:
clipboard, disk or another-window effects need their own readback before retrying.

Native macOS links may show a complete `href` read independently from their exact bound AXLink.
Same-title links with distinct qualified HTTP(S) resources remain offered as separate numeric IDs.
Choose the ID from a fresh observation; the shared title still does not resolve uniquely. URL changes
or lost qualification require another observation and choice. Every observed same-title semantic peer
must have a readable matching AX title/description and complete URL before resource identity can
distinguish the group. Missing peer evidence, duplicate URLs and the 64-link read limit retain
ambiguity even when menu pruning hides peers. URLs over 2048 characters, credentials, whitespace,
relative and unsupported URLs are not qualified. Buttons in song rows do not inherit link identity.

Named native AXButton and AXPopUpButton controls can also carry an exact `native_dom_id` scoped to
their closest direct AXWebArea's complete HTTP(S) `native_document_url`. A semantic peer group is
qualified only when every observed peer has a readable matching name/frame, a unique untruncated
DOM ID, the same document URL and independently equal WebArea ancestor. Missing or duplicate IDs,
mixed/unreadable document scopes and the 64-control read limit preserve ambiguity before pruning.
DOM IDs over 512 characters or containing whitespace/control characters do not qualify. A changed
ID, document or lost qualification requires a fresh choice; position and SDK index are not identity.
The complete scoped identity appears in observations and inspect-target manifests/previews, binds
grants, and is persisted across CLI calls. It does not infer a song-row resource or identify a Play
button that exposes no DOM ID. Other native controls retain their existing identity rules.

For a native macOS menu that needs its window in front, use
`footwork do click "More actions" --click-delivery foreground`. This explicit option requires
foreground posture, shared-desktop idle admission, and normal action gates; browser mode,
`--no-judge`, other operations and mixed delivery options refuse before driver binding.
The route activates the exact bound window, freshly reobserves and rematches the qualified target,
then sends one SDK foreground click addressed by its fresh element token. Errors and refusals stop
without retry or automatic fallback. The default remains background delivery. A click acknowledgement
does not establish that the menu opened; reobserve its actual controls before continuing.

The same option focuses a web text field inside a native window when AXFocused and AXPress are
acknowledged but leave another control focused (a nested frame keeps the outer composer focused):
`footwork do click "Editor note" --click-delivery foreground`. Only an unambiguous, visible, enabled
web `AXTextArea` or `AXTextField` qualifies. Secure, search, combo-box and non-web controls
cannot use this focus route. Controls that already offer click keep their ordinary click route.
Give the field name alone. Trailing text and background posture are refused. If a release is
uncertain, Footwork keeps the desktop claimed and skips app restoration. Check that the
button is up and input is clean before running the reported recovery command. After the usual gates and exact-window activation,
the route resolves the fresh exact field. It refuses before any input when its live frame differs, a
system hit test at its centre does not return that same element, the bound window is not wholly on the
main display, or that display's scale is not 1x or 2x. Footwork moves the pointer to the tested
centre in absolute screen points. It checks the position, front app, key window, frames and hit
again before one press and release. The route never accepts a caller-supplied point. The receipt is
`confirmed` only when the pointer remains on target and the freshly rematched AX element keeps
its value and has focus in the bound key window. A failure after the move can mean that the pointer
moved without a press. Check `click_attempted` and `focus_confirmed` in the receipt. Stop on any
unconfirmed outcome. Type afterwards as a separate step with `--web-text-delivery foreground`. The
pointer stays on the field.

To bind an observed untitled native panel, use `footwork start "Panel task" --app "Google Chrome"
--pid PID --window-id CGWINDOWID`. Both IDs must be positive; the window ID must fit unsigned32 bits.
The exact ID must appear once in that process's on-screen SDK window list, including untitled entries.
An absent or duplicate ID refuses without falling back to a titled or larger window. `--window-id`
requires `--pid` and cannot be combined with `--window`, `--browser` or `--url`. Invalid combinations
refuse before driver creation or session reset. Later observed PID/window checks, posture and target
guards remain in force. When `--pid` is passed without `--app`, `start` infers `state.app` from the
initial observation before creating any filmed reservation (reserving the inferred app and any Linux
`.desktop` aliases alongside `desktop`) so subsequent `glide --session` / `drag-points --session` calls
pass reservation scope checks. A panel opening a nested modal requires a new explicit observed binding;
the caller's parent window never implicitly routes input to its child.

Additional session CLI ergonomics and safety guards:

- `footwork do ... --snapshot-id ID` refuses with `stale_ref` (exit 4, zero dispatch) if the latest
  observation's `snapshot_id` no longer matches `ID`.
- `footwork do scroll DIRECTION [TARGET]` also works on `--browser` sessions via the pinned CDP
  `page_target_id`.
- `footwork menu --app NAME --menu-bar` inspects native menu-bar paths; `--json menu` and `--json read`
  populate structured `data` alongside their text summary.
- `footwork done [ANSWER] --no-judge --session DIR` closes an offline session without `TYPESAFE_API_KEY`
  after custody checks pass, recording `band: "not_judged"`, `judge_skipped: true`, and
  `effect_verification: "not_asserted"`. Consumers that require verified completion (such as DemoGeek
  proof bundles) treat `not_judged` as unverified rather than accepted.
- Every `session.jsonl` record, including `stopped` (exit 7) and `projection_repair`, carries an integer
  `step` field.

For a read-only DOM observation, use `footwork browser lightpanda read URL --executable /absolute/lightpanda`.
This separate profile owns one fresh external prebuilt engine and connection, withholds input/editable
values, and supplies no input authority or geometry. Run `footwork browser lightpanda artifact` and
`guide` for the installed pin and contract; see the [read-only Lightpanda guide](lightpanda-readonly.md).

For owned headless browsing, use the explicit `footwork browser cdp` route. It keeps guarded admission and unresolved operations across CLI and holder restart without CUA or a desktop session at runtime. Only the bounded native-button route is enabled; typing stays disabled and acknowledgement is not completion. Run `footwork browser cdp guide` for the installed contract, or read the [owned CDP guide](owned-cdp.md). The base light package supports this route without native or agent extras.

The original top-level verbs remain compatible. `footwork capability` exposes the existing scoped MCP configuration/server/report commands through the same executable. Its browser-to-TextEdit scope remains intentionally bounded; it does not grant generic input access to an MCP host.

### Native form targets

Native observations show an available ancestor label in brackets after a control. To distinguish
repeated actions, qualify the label with that exact section:

```sh
footwork desktop do click 'section:example.test::link:MANAGE' --session /absolute/path/session
```

The section must come from the observation. Footwork rechecks the role, label and section before
dispatch; a numeric ID whose meaning changed requires a fresh selection. A row without readable
context, or multiple controls with the same qualified identity, remains ambiguous even if pruning
shows only one representative. Native accessibility context is not a persistent DOM element ID.

On macOS, a bounded accessibility read retains web-field placeholders separately from actual values
and uses them to label otherwise unnamed fields. A verified empty field stays empty in value
readback. A changed observed set of text fields invalidates a pending placeholder-based selection;
reobserve after adding or removing rows. Missing attributes and replacements with identical observed
semantics remain limits of this semantic identity model.

Popup descendants take priority over ordinary page controls in the native candidate budget. To use
a larger budget, set it when starting a fresh session:

```sh
footwork desktop start 'Inspect the form' --app 'Google Chrome' \
  --native-menu-cap 240 --session /absolute/path/new-session
```

The default is 160 candidates; the supported range is 1–1000. The setting persists through later
observations and action revalidation. Increasing it cannot recover elements omitted by the driver;
`elements_incomplete` remains a separate limitation. A selector missing from a capped observation
is reported as unobserved within that budget, rather than absent from the page.

Early targeting refusals append `attempted_action` entries to `session.jsonl`, with `dispatched=false`,
a reason code, selector and observation coverage. These records do not count as dispatched `do`
actions or create success receipts. Typed payloads are omitted. Click receipts and field readback
do not prove server persistence; a saved form needs a separate save-and-reload check.

For typed action status, use the [opt-in action result](action-result.md) (`--json --action-result`,
`footwork.action/1`), which supports 11 `do` operations (`click`, `type`, `append`, `enter`, `scroll`,
`hover`, `drag`, `key`, `hotkey`, `menu`, `navigate`) plus `status` while omitting typed text and
secrets from `data.action` (`do move` and unsupported commands refuse with exit `2`,
`action_result_unsupported`). A missing reply is never permission to submit an action again.

To interrupt an active or queued session command without waiting for session, app, or desktop claims,
run `footwork [--json] stop --session DIR [--operation ID]` (`footwork.stop/1`, advertised under
`data.stop` in `schema` and `schema do`). It atomically writes a private `0o600` stop latch and revokes
active coordination tokens. Acknowledgment is separate from settlement (`pending` vs
`no_active_command`); inspect `status` and `control status` before assuming input has stopped.

To verify an exported four-file recording proof offline with no `--session` and no lock claims, run:

```sh
footwork [--json] take verify EXPORT_DIR \
  [--media FILE --capture FILE --frames FILE] \
  [--backend auto|native|pure] [--allow-non-private]
```

`take verify` emits `footwork.proof_verdict/1` with `structural_only: true` using either the native
Rust `jevdual._core` verifier (`2.90x`–`3.25x` faster p95 on medium and high-density takes in the
[W6 profiling study](../results/w6-rust-boundary-v1-20261216/report.md)) or the selectable pure-Python
twin (`--backend pure` or `JEVDUAL_PURE_PY=1`). It exits `0` when valid, `4` when invalid
(`take_proof_invalid`, safe `error_kind` only), and `2` on invalid arguments. Rust hosts can embed
`footwork-client` / `footwork-contracts` or call the standalone `footwork-ctl` and zero-Python
`footwork-verify` binaries; see the [Rust client guide](rust-client.md).

`--json` wraps command output and the underlying exit code for agents. JSON stdout appears once in `data`, with an empty `output`; ordinary text stays in `output`, stderr stays in `diagnostics`, and any non-zero exit populates `error: {code, message, hint?}` with `command_completed: false`. `--json look`, `--json apps`, `--json park`, and `--json point` automatically request `--format json` so structured payloads land in `data`; `--json start`, `--json status`, `--json keep-out`, and `--json done --no-judge` also populate secret-scrubbed structured `data` with empty `output` (while `--json menu` and `--json read` populate `data` alongside their summary output). `footwork schema` returns the brief catalog plus envelope schema by default, and `footwork schema COMMAND` omits the `-h/--help` row and null-valued optional metadata keys (`nargs`, `choices`, `help`, `default`) while always keeping `name`, `flags`, and `required`. On `browser cdp click/status/recover`, `--evidence summary` (default) returns compact operation records with `evidence_sha256` (hash of the full evidence dict), `custody`, `reply_code`, `guard`, and `execution_receipt.basis`; pass `--evidence full` for the uncompacted journal record. Read the underlying action receipt to determine effects: an exit code or successful transport alone does not prove that an action applied or a task completed. For a long-lived capability server, retain its MCP stdio protocol rather than wrapping the stream.

`doctor` reports optional Jev Rust acceleration separately from the native CUA driver. The portable wheel uses the pure Python backend; that does not prevent desktop control. Native observations require Accessibility permission for the process hosting Footwork and report a permission blocker directly. Permission status describes prerequisites; it does not qualify a live capture or action. If startup fails, the session is not initialized; correct the reported cause and complete `start` before using `look` or `do`.

`doctor` also includes `host_prerequisites`: OS, architecture, Python, available memory, visible Linux cgroup limits, executable presence and session indicators. The same probe runs before installation with `python3 python/jevdual/host_probe.py` from `jevdual/`, or after installation with `python -m jevdual.host_probe`. It does not launch programs, contact providers, or expose environment-variable values. A present executable or display variable does not qualify a working browser or desktop. Linux native workflows remain unqualified; see [Linux qualification](linux-support.md).

The dedicated browser launcher recognizes installed Linux Chrome/Chromium binaries, including distro shell wrappers (such as `/usr/bin/chromium` or `/usr/bin/google-chrome-stable`) resolved to their underlying browser executable. Set `FOOTWORK_CHROME_EXECUTABLE` to the actual browser executable for a nonstandard installation such as Chrome for Testing. The running process must match the resolved executable, the exact owned profile and debugging port, and the current user; arbitrary unrelated wrapper targets do not qualify. These legacy launch checks do not supply missing desktop permissions or durable browser admission; the explicit CDP route above uses its own holder and authority protocol.

## Recorded workflows and new apps

Use the [operator guide](portable-workflows.md) to select a presentation profile,
protect labels, wait for a result and retain the original evidence for a
[DemoGeek import](demogeek-handoff.md). A [preflight](shot-preflight.md)
checks the current screen. Repeat it after a scroll, navigation or layout change.

For an unfamiliar control, start with [surface inspection](inspect-surface.md).
A [recipe](recipes.md) can plan one authorized command at a time, then verify
a newer observation. Inspect the route and grant before dispatch. A visual
proposal is only a clue for the operator.

## Mobile scratch apps

Use [the mobile guide](mobile.md) to bind an already open, disposable test
app on an Android Emulator or iOS Simulator. `mobile start` grants individual
actions by accessibility ID. Each `mobile do` consumes a fresh `mobile look`
generation and a distinct operation ID. Confirm the requested change in a
new observation before advancing. Inspect uncertain delivery with
`mobile status` and review it without replay.

`mobile do scroll` accepts `--pan-duration-ms 100` through `5000`
(default 450). This is a request to the driver. Both scroll and swipe
accept a fixed contact lane, such as `--lane right` for vertical travel
or `--lane bottom` for horizontal travel. `--wait-ms` includes settling
and the first readback. The [private mobile export](mobile-interchange.md)
contains host intervals and requested gestures. It cannot establish
frame-accurate physical contact.

## Auxiliary families

Run `footwork tools` and family help to discover the installed commands. Camera capture, saved-frame inbox review, workbench notes, physical-workcell operations, and browser inspection analysis use bundled resources instead of checkout-relative paths. Their writable state belongs in an explicit output root selected by `FOOTWORK_TOOL_OUTPUT_ROOT`; installed package files are read-only resources.

Git-frozen research qualification and scoring commands retain their source-checkout requirement, reported per command in the catalog. They are not promoted to portable production operations.

Browser capture libraries that need a selected host tab and CDP adapter are exposed with their installed library paths and adapter requirements. A shell command cannot manufacture that host session. Offline inspection comparison, coverage and summarization remain executable without a browser.

## Maintain the packaged resources

`tools/` remains authoritative. After changing a runtime tool, run `python scripts/sync_tool_resources.py` and commit its generated snapshot and manifest. The drift check and installed-wheel tests reject stale resources. Test files, environments, caches, result directories and private output are excluded. Both the accelerated maturin wheel and the portable consumer wheel carry the same snapshot.

## Structured invocation and prerequisites

Agents can avoid shell quoting with a bounded JSON request:

```sh
printf '%s' '{"command":"schema","args":["browser","start"]}' | footwork invoke --input -
```

`invoke` accepts up to 64 KiB and 256 string arguments, uses the same command router, and always returns the JSON envelope. Recursive invocation and wrapping a live MCP/service stream are refused before dispatch. Run long-lived servers without `--json` so readiness and protocol output remain visible.

Discovery and observation do not contact a model provider. Commands that request Jev judgment or model-driven execution retain their existing credential and admission requirements. Doctor reports runtime prerequisites; it does not validate model credentials or certify a completed GUI effect.

The macOS CI artifacts include `ci-agent-bundle/install.py`, its manifest and both wheels. Download the artifact for the desired Python profile, then run its installer against a new environment as above. This path needs compatible Python and either uv or venv with pip/ensurepip; the consumer does not need a checkout or Rust compiler. Native control remains scoped to its [macOS permissions](quickstart.md) and [Linux X11 preview](linux-support.md); the explicit owned CDP route has the separate headless qualification described above.

Shared-desktop operators should use separate session directories and the
[coordination and take handoff commands](desktop-coordination.md). Filmed starts
reserve both the desktop and subject app across command gaps; `control status`
shows owners, `owner_pid`, `creator_alive`/`owner_alive`, and waiters; exact tokens govern
yield/cancellation; and `glide --session DIR` / `drag-points --session DIR` reuse an active
session's reservation and filmed geometry.
