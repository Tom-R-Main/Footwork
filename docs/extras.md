# Optional & Experimental Lanes

Footwork's core is the execution guard, custody boundary, and verifiable receipt middleware for
browser and native desktop agents. The repository also contains optional tools and experimental lanes
that share Footwork's evidence discipline without being required for the core workflow.

Inspect what is installed in your environment with `footwork tools` and check per-command inputs with
`footwork schema <family> <command>`. See
[bundled auxiliary families](../jevdual/docs/unified-cli.md#auxiliary-families) for the unified CLI
contract.

## Read-only Lightpanda DOM reader

- **Guide:** [`jevdual/docs/lightpanda-readonly.md`](../jevdual/docs/lightpanda-readonly.md)
- **Command:** `footwork --json browser lightpanda read <url>`

Reads bounded DOM text from a JavaScript page without a desktop session, model key, CUA driver, or
Chrome process at runtime. Each invocation launches one fresh owned Lightpanda process over a private
Unix socket, captures bounded DOM text, and closes the process.

**Boundaries:**

- Exposes no click, typing, or raw-script input actions (`actions: []`, `mutation_authority: false`).
- Withholds form inputs, textareas, selects, editable subtrees, query strings, and fragments.
- Makes no geometry, layout, or visibility claims; CSS-hidden DOM text can remain, and loading the
  initial URL still runs website code.
- Uses a separately provisioned, byte-pinned prebuilt Lightpanda executable (check with
  `footwork browser lightpanda artifact`); the light wheel omits CUA and `browser-use`.

## Standalone ESM browser inspection utilities

- **Guide:** [`tools/browser-inspection/README.md`](../tools/browser-inspection/README.md)

Dependency-free ESM helpers for collecting redacted, timestamped evidence through an existing tab or
CDP adapter. These helpers are separate from the Python driver and Footwork's verification gates.
Their contract is tested offline; live capture fidelity must be calibrated on the browser you choose.

## Desk paper camera OCR inbox

- **Guide:** [`tools/desk-inbox-experiment/README.md`](../tools/desk-inbox-experiment/README.md)
- **Related:** [`tools/camera-capture-experiment/README.md`](../tools/camera-capture-experiment/README.md)

Connects a saved camera frame to local text recognition (macOS Swift/Vision OCR) and a reviewed inbox
note. Private review keeps the original image alongside the OCR text. `footwork check-artifact` checks
the saved note against the approved source bytes without a model call; it does not judge recognition
accuracy. Physical cameras remain unqualified for unattended capture.

## Project-linked workbench records

- **Guide:** [`tools/workbench-notes/README.md`](../tools/workbench-notes/README.md)

Attaches reviewed evidence to an explicit project, repository revision, and proposed check.

## Physical workcell (MuJoCo simulation)

- **Guide:** [`tools/physical-workcell/README.md`](../tools/physical-workcell/README.md)
- **Image-guided route:** [`tools/physical-workcell/IMAGE_GUIDED.md`](../tools/physical-workcell/IMAGE_GUIDED.md)
- **Repeatable episodes:** [`tools/physical-workcell/EPISODES.md`](../tools/physical-workcell/EPISODES.md)
- **Independent controller:** [`tools/physical-workcell/CONTROLLER.md`](../tools/physical-workcell/CONTROLLER.md)

Explores a simulated body interface with physical-state feedback and a conditional computer work-order
update (`jevdual[tools]` extra). The image-guided route supplies calibrated RGB views, accepts
frame-bound proposals, and requires fresh visual placement evidence before the conditional local
computer action. The independent controller owns a simulated episode in a separate process with
reconnectable operation status, cancellation evidence, and receipt-based restart recovery.

**Recorded runs and limits:**

- [SIM3 results](../jevdual/results/repeatable-work-orders-20261010/report.md) record all twelve
  attempted episodes, retained perception failures, and fresh-agent vs. deterministic RGB controller
  comparisons.
- [SIM4 results](../jevdual/results/independent-controller-20261010/report.md) record disconnect,
  cancellation, and crash trials along with the boundary of supported recovery.
- Simulation evidence remains completely separate from real-camera and physical robot qualification.

## Mobile scratch lanes (Android Emulator & iOS Simulator)

- **Guide:** [`jevdual/docs/mobile.md`](../jevdual/docs/mobile.md)
- **Recorded runs:** [`jevdual/results/mobile-scratch-20261214/report.md`](../jevdual/results/mobile-scratch-20261214/report.md)
- **Check offline:** `footwork --json mobile capabilities`

Separate mobile command family scoped to explicitly authorized disposable scratch apps on Android
Emulator and iOS Simulator. Check the recorded run report for the exact emulator, simulator, and app
combinations exercised. Physical phone control remains unqualified.
