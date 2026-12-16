# Footwork

[![ci](https://github.com/Tom-R-Main/Footwork/actions/workflows/ci.yml/badge.svg)](https://github.com/Tom-R-Main/Footwork/actions/workflows/ci.yml)
![python](https://img.shields.io/badge/python-3.11%2B-blue) ![rust](https://img.shields.io/badge/native_builder-Rust_1.97.1-orange) ![license](https://img.shields.io/badge/license-MIT-green)

**Execution guard, custody, and verifiable receipts for browser and native computer-use agents.**

Keep the agent you already run — Claude Code, Codex, or your own harness — and put Footwork between
its proposed UI actions and the computer. Footwork does not take over planning; it ensures that
every click, keystroke, and mutation matches the state the agent actually observed, never leaks
secrets into model context, and leaves behind a verifiable receipt.

```text
observe state  ──▶  gate every action against a fresh observation ID (+ once-only mutation locks)  ──▶  return a verifiable receipt
```

> **Package naming note:** **Footwork** is the product and CLI (`footwork`). The Python/Rust source
> directory and compatibility package path remain [`jevdual/`](jevdual/README.md) while the
> `footwork` package namespace transitions.

## One failure Footwork prevents in 15 seconds

An agent inspects a page or window, decides to click target `12`, and a banner or dialog shifts the
layout before the click lands. Without a state gate, the click hits the wrong control. With Footwork,
every action binds to the latest `snapshot_id` from `look`:

```sh
# 1. Observe the current state and capture a fresh snapshot_id
SNAP=$(footwork --json look --session "$SESSION" | jq -r '.data.snapshot_id')

# 2. The UI shifts before the agent acts — Footwork refuses before dispatch (exit 4, zero input sent)
footwork --json do click 12 --snapshot-id "$SNAP" --session "$SESSION"
```

```json
{
  "exit_code": 4,
  "command_completed": false,
  "data": {
    "effect": "refused",
    "dispatched": false,
    "code": "stale_ref",
    "expected_snapshot_id": "snap-1",
    "current_snapshot_id": "snap-2"
  },
  "error": {
    "code": "stale_ref",
    "hint": "run `footwork look` to obtain the current snapshot_id"
  }
}
```

```sh
# 3. Re-observe, dispatch cleanly against the fresh snapshot, and read the receipt
SNAP=$(footwork --json look --session "$SESSION" | jq -r '.data.snapshot_id')
footwork --json do click 14 --snapshot-id "$SNAP" --session "$SESSION"
# -> dispatched: true, receipt.effect: "confirmed" (logged to session.jsonl with observed diff)

# 4. Re-observe after the click, then inject a secret without leaking it to stdout, logs, receipts, or screenshots
SNAP=$(footwork --json look --session "$SESSION" | jq -r '.data.snapshot_id')
export FOOTWORK_SECRET_API_TOKEN="demo-token-value"
footwork do type 9 "{API_TOKEN}" --snapshot-id "$SNAP" --session "$SESSION"
```

Every dispatched action records a structured receipt using five explicit effect states —
`confirmed`, `partial`, `unverifiable`, `suspected_noop`, or `refused` — keeping input delivery
separate from observed state change and saved-file verification. Once a session touches a
`$FOOTWORK_SECRET_*` placeholder, Footwork redacts the value from stdout, logs, and receipts and
withholds screenshots for that session.

## Architecture

Footwork separates safety guarantees from platform drivers and host entrypoints:

```text
┌────────────────────────────────────────────────────────────────────────────┐
│  3. Thin Entrypoints                                                       │
│     Stepwise JSON CLI (`footwork --json ...`) · Scoped MCP · Python API    │
├────────────────────────────────────────────────────────────────────────────┤
│  2. Guard & Receipt Core                                                   │
│     Fresh observation tokens (`snapshot_id`) · Destructive & once-only     │
│     mutation locks · Durable operation journal (`--authority`) ·           │
│     Origin-scoped secret injection (`$FOOTWORK_SECRET_*`) & redaction ·    │
│     Process/socket custody · Verifiable receipts & byte-level file checks  │
├────────────────────────────────────────────────────────────────────────────┤
│  1. Pluggable Drivers                                                      │
│     Direct headless CDP (`footwork browser cdp`) · macOS Accessibility ·   │
│     Linux X11 / Hyprland preview · Optional CUA (`[desktop]`),             │
│     `browser-use` (`[agent]`), and TypeSafe Jev System 1 (`--arm dual`)    │
└────────────────────────────────────────────────────────────────────────────┘
```

- **Guard & Receipt Core** enforces observation freshness, blocks unauthorized destructive actions
  and repeated once-only mutations, retains unresolved operations across crashes when `--authority`
  is enabled, injects and scrubs secrets, and emits receipts grounded in observed diffs rather than
  model self-reports.
- **Pluggable Drivers** keep the core independent of any single backend. The base light bundle runs
  exact file checks, direct headless CDP, and discovery with no CUA or `browser-use` installed;
  optional extras add native desktop control and the model-driven loop.
- **Thin Entrypoints** let any host drive Footwork one command at a time (`footwork --json`), mount a
  scoped browser-to-document job over MCP, or embed the Python API directly.

## Quickstart

[**Full installation & first checked result →**](jevdual/docs/quickstart.md)

### 1. Install from source or a bundle

```sh
git clone --recurse-submodules https://github.com/Tom-R-Main/Footwork.git
cd Footwork/jevdual

# Light profile: exact file checks, discovery, and direct headless CDP (no Rust build needed)
python3 scripts/build_agent_bundle.py --profile light --output ../output/footwork-light-bundle
python3 ../output/footwork-light-bundle/install.py --profile light --venv "$HOME/.local/share/footwork/venv"
export PATH="$HOME/.local/share/footwork/venv/bin:$PATH"

# Or full development environment (adds native desktop + browser-use agent):
rustup toolchain install 1.97.1 --profile minimal  # pinned CUA native source build
uv sync --extra desktop --extra agent
export PATH="$PWD/.venv/bin:$PATH"                 # or prefix commands with `uv run --no-sync`
uv run --no-sync pytest                            # offline unit & equality tests, no keys needed
```

Once installed, inspect what is available on your machine without starting a driver or calling a
model:

```sh
footwork tools                         # discover installed tool families
footwork schema browser start          # inspect exact JSON inputs for a command
footwork doctor                        # check host prerequisites
```

### 2. Verify saved bytes with zero models or desktop permissions

```sh
FOOTWORK_DEMO=$(mktemp -d)
printf 'Footwork checked this note.\n' > "$FOOTWORK_DEMO/expected.txt"
cp "$FOOTWORK_DEMO/expected.txt" "$FOOTWORK_DEMO/note.txt"
FOOTWORK_SHA=$(python3 -c 'import hashlib,sys; print(hashlib.sha256(open(sys.argv[1], "rb").read()).hexdigest())' "$FOOTWORK_DEMO/expected.txt")

footwork check-artifact "$FOOTWORK_DEMO/note.txt" \
  --expected-file "$FOOTWORK_DEMO/expected.txt" --expected-sha256 "$FOOTWORK_SHA"
# -> ok: true (mutating note.txt and re-running exits nonzero with ok: false)
```

### 3. Pick your workflow

| Goal | Start with |
| --- | --- |
| Read pages and drive an owned Chrome session | [CLI quickstart](jevdual/docs/quickstart.md#open-a-browser-session) |
| Guarded headless button clicks + crash recovery (no desktop) | [Owned CDP preview](jevdual/docs/owned-cdp.md) |
| Drive a native macOS or Linux app step by step | [Drive it](#drive-it) · [Linux guide](jevdual/docs/linux-support.md) |
| Connect Claude Code / Codex to a scoped MCP job | [MCP packaging](jevdual/docs/capability-packaging.md) · [Agent-host recipe](jevdual/docs/installed-agent-host.md) |
| Film a deterministic walkthrough with pacing & receipts | [Portable workflows](jevdual/docs/portable-workflows.md) · [DemoGeek handoff](jevdual/docs/demogeek-handoff.md) |
| Adapt Footwork to a new app or custom control | [Inspect the surface](jevdual/docs/inspect-surface.md) · [Recipes](jevdual/docs/recipes.md) |
| Read why Footwork fits (and when simpler tools suffice) | [Why Footwork](jevdual/docs/why-footwork.md) |

## Drive it

After [installation](jevdual/docs/quickstart.md), drive an owned browser (`footwork start --browser`)
or a native macOS app (with Accessibility permission granted to your terminal or agent host):

```sh
footwork start "Compute 48 times 13" --app Calculator --require "The display shows 624"
footwork look                    # current controls with fresh IDs and the last receipt
footwork do click 12             # gated dispatch; settle, re-observe, print the receipt
footwork s1 --act                # optional: TypeSafe Jev System 1 proposal on this observation
footwork done "624"              # verify the claim against the window and receipt trail
```

Stepwise `do` operations include `click`, `type`, `append`, `key`, `hotkey`, `menu`, `scroll`, and
`enter` (run `footwork schema do` for the complete list). Use `footwork run` for the full loop: its
default is the measured **guarded** arm (your LLM chooses steps behind the guard); `--arm dual`
adds [TypeSafe Jev](https://docs.typesafe.ai) as an optional fast System 1.

Key runtime defaults:

- **Fresh IDs only:** an action cannot reuse a target ID from an older observation.
- **Explicit authorization:** `--authorize "<label>"` scopes approval for a destructive change;
  `footwork grant` authorizes one explicit retry when an action is locked.
- **Coexistence by default:** native sessions start in `background_only`, leaving your foreground
  window, pointer, and keyboard untouched (`--mode foreground_permitted` or `exclusive_desktop`
  opts into foreground control).
- **Zero-key reads:** observation, literal reads (`footwork read`), and `check-artifact` need no
  model key. Optional `s1`, Jev destructive judgment, and model-driven runs require their configured
  provider keys.

### Visual inspection & advisory checks

Capture a private, target-bound preview before acting on a numeric ID from the current native
observation:

```sh
footwork inspect-target 12 --operation click --postcondition "The selected editor enters crop mode"
```

This writes a fresh window PNG, target-bound manifest, and static HTML preview under the session's
`inspection/` directory without calling a model or sending input. Sessions that have handled secrets
withhold screenshots before capture.

For a bounded advisory visual check (such as a document reference or crop check), run
`footwork visual-check --request request.json --session SESSION`. By default it contacts no provider;
explicit `--provider decisions --disclose` enables one bounded provider call. Visual answers are
advisory only and grant no action or completion authority
([details](jevdual/docs/visual-checks.md)).

## Qualification & boundary matrix

Footwork is explicit about what each lane guarantees and where its boundary stops:

| Lane | What is qualified today | Explicit boundaries |
| --- | --- | --- |
| **Guarded browser loop** | Action gate, fresh targets, receipts, and completion checks across local heldout and 55 live-site tasks ([`docs/research.md`](docs/research.md)) | Model-driven loop does not inherit the durable native `--authority` SQLite protocol |
| **Owned headless CDP** (`footwork browser cdp`) | Guarded `button[type=button]` activation with durable admission and restart retention; light profile (no CUA / `browser-use`) ([guide](jevdual/docs/owned-cdp.md)) | Typing disabled; no general browser completion reader yet — acknowledged clicks remain `unverified` until reconciled |
| **Native desktop (macOS)** | Accessibility-tree observation, `background_only` default, opt-in `--authority` durable journal, exact field readback, coexistence suite ([Q15](jevdual/docs/experiments/Q15.md)) | Broader qualification record than Linux, but app behavior varies; action grants declare caller authority, not authenticated human identity |
| **Native desktop (Linux preview)** | Dedicated X11 setup (`Mousepad`), tested lifecycle fix ([report](jevdual/results/linux-native-reliability-20261030/report.md)), and narrow Hyprland LibreOffice Writer route ([report](jevdual/results/portable-linux-vm-v1-20261215/report.md)) | Preview status; shared Linux foreground control remains unqualified; GNOME/KDE portal limits recorded ([report](jevdual/results/portable-linux-portal-v2-20261215/report.md)) |
| **Scoped MCP service** | Explicit browser-to-document workflow with its own durable journal, source binding, and duplicate/restart status ([guide](jevdual/docs/capability-packaging.md)) | Scoped to configured loopback sources and explicit TextEdit (macOS) / Mousepad (Linux X11) documents — not general desktop access |
| **Filmed takes & DemoGeek handoff** | Shot preflight, paced motion/typing, take event logs, and portable workflow recipes ([guide](jevdual/docs/portable-workflows.md), [handoff](jevdual/docs/demogeek-handoff.md)) | Requires host capture permissions and supported window geometry on the target OS |
| **Visual checks** (`inspect-target`, `visual-check`) | Target-bound local preview HTML + optional bounded provider check with recorded capture | Advisory only; never grants action or completion authority; browser `inspect-target` is not yet qualified |
| **Exact artifact checks** (`check-artifact`) | Byte-for-byte + SHA-256 verification of an explicit file path with zero model calls | Proves saved bytes match the supplied expected file; does not judge whether the expected content itself is right |

An uncertain GUI action is never an exactly-once database transaction against an arbitrary external
app. Within a participating `--authority` database or MCP journal, Footwork retains admitted unknowns
and blocks automatic redispatch so the next step can inspect and reconcile rather than blindly
clicking twice. For read-only lookups, deterministic web tests, or APIs that already provide
idempotency keys and authoritative responses, lighter tools may be all you need.

## Research record & optional extras

To keep this front page focused on the core execution guard, empirical studies and side-quest lanes
live in dedicated docs:

- [**Research & empirical record (`docs/research.md`)**](docs/research.md) — Q8/Q9/Q11/Q12 browser
  evals, fixture heldout and 55-task live-site tables, System 1/System 2 architecture, native Q10/Q15
  results, Rust DOM boundary benchmarks, eval rig commands, and the 2026-09-26 status audit. Every
  figure cites its run directory under `jevdual/results/`.
- [**Optional & experimental lanes (`docs/extras.md`)**](docs/extras.md) — read-only Lightpanda DOM
  reader, standalone ESM browser inspection helpers, desk paper camera OCR inbox, project-linked
  workbench notes, MuJoCo physical workcell simulation (SIM3/SIM4), and Android/iOS mobile scratch
  lanes.

## Repository map

| Path | What lives here |
| --- | --- |
| [`jevdual/python/jevdual/`](jevdual/python/jevdual/) | Core runtime: guard, receipts, secrets, custody, durable operations, direct CDP, native macOS/Linux drivers, CLI, and MCP server |
| [`jevdual/crates/jevdual-core/`](jevdual/crates/jevdual-core/) | Optional Rust hot paths (PyO3) with pure-Python twins in `python/jevdual/_pure/` (`JEVDUAL_PURE_PY=1`) |
| [`jevdual/docs/`](jevdual/docs/) | Guides, quickstart, Linux support, owned CDP, MCP packaging, pre-registered experiments (`Q1`–`Q20b`), and engineering notebook |
| [`jevdual/evals/`](jevdual/evals/) | Evaluation runner, observed-state predicates, paired bootstrap stats, and task fixtures |
| [`jevdual/results/`](jevdual/results/) | Committed run directories and reports behind every cited measurement |
| [`docs/`](docs/) | Top-level documentation ([`research.md`](docs/research.md), [`extras.md`](docs/extras.md)) |
| [`tools/`](tools/) | Optional standalone tools and experiments cataloged in [`docs/extras.md`](docs/extras.md) |
| [`browser-use/`](browser-use/) | Pinned upstream reference submodule (the package imports the PyPI release when `[agent]` is installed) |

## Contributing & license

Read [`CONTRIBUTING.md`](CONTRIBUTING.md) before opening a change. Every claimed number must cite a
committed run directory under `jevdual/results/`, heldout splits are never debugged, and substantive
harness changes record a pre-test prediction in `jevdual/docs/notebook/`.

Ideas were drawn from the MIT-licensed sibling projects (`jev-ultrafast`, `fastbrowse`,
`jev-browser`, `jev-for-chrome`, `public-browser`) and, ideas only, from `browserclaw` (AGPL);
`browser-use`'s test fixtures and judge are reused under MIT
([`jevdual/docs/upstream-reuse.md`](jevdual/docs/upstream-reuse.md)). Released under the MIT license.
