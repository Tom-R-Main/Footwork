# `jevdual` · Package behind Footwork

This directory contains the Python/Rust package (`jevdual`) and CLI (`footwork`) behind
[Footwork](../README.md) — execution guard, custody, and verifiable receipt middleware for browser
and native computer-use agents. `jevdual` remains the historical and compatibility package path
while the `footwork` namespace transitions.

[**Install and get a first checked result →**](docs/quickstart.md) ·
[Why Footwork?](docs/why-footwork.md) ·
[Research & eval record](../docs/research.md) ·
[Optional & experimental lanes](../docs/extras.md)

- **Use it:** [CLI & install profiles](docs/unified-cli.md), [action, stop & proof contracts](docs/action-result.md), [owned headless CDP](docs/owned-cdp.md), [Linux guide](docs/linux-support.md)
- **Connect an agent or host:** [scoped MCP packaging](docs/capability-packaging.md), [agent-host recipe](docs/installed-agent-host.md), [Rust client & binaries](docs/rust-client.md)
- **Film a walkthrough:** [portable workflows](docs/portable-workflows.md), [DemoGeek handoff](docs/demogeek-handoff.md)
- **Work on it:** [contributing](../CONTRIBUTING.md), [source setup](#run-it), [module layout](#how-it-works)

## Package profiles & backends

The base `jevdual` wheel is the **light profile**: guard logic, exact file checks (`check-artifact`),
direct headless CDP (`footwork browser cdp`), and read-only Lightpanda support with no CUA or
`browser-use` installed.

- **`jevdual[desktop]`** adds the pinned [CUA driver](docs/upstream/cua-driver-build.md) plus macOS
  Accessibility (`pyobjc`) and Linux AT-SPI (`jeepney`) support. The [Linux guide](docs/linux-support.md)
  covers the [tested lifecycle fix](results/linux-native-reliability-20261030/report.md) and the
  narrow [Hyprland Writer workflow](results/portable-linux-vm-v1-20261215/report.md).
- **`jevdual[agent]`** adds pinned [browser-use](https://github.com/browser-use/browser-use) 0.13.14
  for the model-driven browser loop and eval suite.
- **`jevdual[tools]`** adds optional simulator dependencies cataloged in
  [`docs/extras.md`](../docs/extras.md).

The portable consumer wheel uses Python twins for Footwork's optional Rust hot paths; native desktop
control still requires a compatible host-platform CUA wheel.

## Empirical results

All browser eval tables (fixture dev, fixture heldout, Q6/Q8/Q9/Q11/Q12 live sites), native Q10/Q15
measurements, and Rust DOM boundary benchmarks (`R5`, `R7`) are maintained with full run-directory
citations in [`docs/research.md`](../docs/research.md). Every cited figure maps to an artifact under
[`results/`](results/).

## How it works

- **Guard, receipts & secrets:** `python/jevdual/agent.py` (`DualProcessAgent` gates every action
  before dispatch), `authorize.py` (authorization and destructive policy), `verify.py` and
  `ledger.py` (evidence bands and claim checks), `receipts.py` (five-word effect receipts across
  backends), `secrets.py` and `text.py` (origin-scoped secret placeholders that resolve only at
  dispatch and are scrubbed from traces, logs, and receipts).
- **Menus & optional System 1:** `menu.py` builds the bounded action space and strips sensitive
  static attributes; `policy.py`, `prompts.py`, `arbiter.py`, and `arbiter.toml` run the optional
  TypeSafe Jev System 1 fan-out and escalation rules; `tools.py` exposes opt-in subgoal delegation.
- **Drivers & custody:** `effectors/cdp/` implements direct headless CDP with holder custody and
  durable operation admission; `native.py`, `desktop.py`, `desktop_s2.py`, `ax.py`, `posture.py`,
  and `coexist.py` implement macOS/Linux native observation, exact readback, and `background_only`
  coexistence.
- **Public Python API (`footwork`):** `python/footwork/` exposes `footwork.guard`,
  `footwork.receipts`, `footwork.drivers`, `footwork.cli`, [`footwork.proof`](python/footwork/proof.py)
  (offline take-proof verification), [`footwork.recorder`](python/footwork/recorder.py) (recorder
  lifecycle & capture health), and [`footwork.motion`](python/footwork/motion.py) (offline motion
  planning & transforms).
- **CLI & MCP:** `cli.py`, `agent_cli.py`, `session.py`, `take_events.py`, and `capability/` expose
  the stepwise JSON CLI (including `footwork stop` and offline `footwork take verify`) and scoped MCP
  server.
- **Rust hot paths & SDK:** `crates/jevdual-core/` provides PyO3 ports for paint-order occlusion,
  snapshot lookup, element hashes, evidence matching, and `take_proof` (`2.90x`–`3.25x` faster p95 on
  medium and high-density takes in
  [`results/w6-rust-boundary-v1-20261216/report.md`](results/w6-rust-boundary-v1-20261216/report.md)).
  Every port keeps a pure-Python twin under `python/jevdual/_pure/`; set `JEVDUAL_PURE_PY=1` to force
  the Python twins (CI tests both). `crates/footwork-contracts/` (`footwork-verify`) and
  `crates/footwork-client/` (`footwork-ctl`) provide the zero-Python contract crate and typed Rust
  CLI adapter ([`docs/rust-client.md`](docs/rust-client.md)).

## Run it

```sh
rustup toolchain install 1.97.1 --profile minimal  # pinned CUA source build
uv sync --extra desktop --extra agent              # full environment (native + browser-use)
uv run --no-sync ruff check python evals tests scripts
uv run --no-sync pytest                            # offline unit & equality tests (JEVDUAL_PURE_PY=1 for pure Python)
JEVDUAL_BROWSER_TESTS=1 uv run --no-sync pytest tests/integration tests/test_tools.py
uv run --no-sync python -m evals.runner --split dev --arm stock --arm dual --llm meta
```

Provider keys for evals or optional Jev/LLM loops (`TYPESAFE_API_KEY`, `META_MODEL_API_KEY`) can be
exported via environment variables or materialized under `~/.config/jevdual` (`jevdual/keys.py`).
Source builds require Python 3.11+, the pinned Rust 1.97.1 toolchain for the CUA native build, and
platform development libraries. Prebuilt bundles require no Rust compiler.

## Credits

Ideas from the MIT-licensed `jev-ultrafast`, `fastbrowse`, `jev-browser`, `jev-for-chrome`, and
`public-browser` projects: speculative fan-out, consume-once decisions, evidence-before-done,
origin-bound secrets, proposed-versus-executed traces, and stable element references. `browserclaw`
(AGPL) informed the micro-loop-as-tool design; no code was taken from it. `browser-use` stays an
optional dependency for the `[agent]` extra ([`docs/upstream-reuse.md`](docs/upstream-reuse.md)).
MIT license.
