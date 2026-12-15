# Private CLI reuse for an isolated X11 capture

The detached Linux scratch launcher supports two layouts and several recording modes. Each invocation
needs a fresh ordinary-user guest with no external network or inherited display,
an installed runtime at `/opt/runtime/bin/python`, the corresponding source tree at
`/opt/footwork`, the existing recorder binaries and the guest's Chrome executable.
Use only for separately authorized, pre-registered runs.

| Layout | One process per command | One private child for look, preflight and do |
| --- | --- | --- |
| Harbor | `capture_harbor` | `capture_warm_harbor` |
| Folio | `capture_folio` | `capture_warm_folio` |

In the guest, pass one mode, the full lowercase source commit and an absolute
executable path. For example, with the last two values provided by the caller,

```sh
sh /opt/footwork/scripts/linux/portable_browser.sh capture_warm_harbor "$FULL_SHA" "$CHROME"
```

The launcher supplies the private home, Xvfb, D-Bus, Python path and pure-Python
setting. It accepts no warm probe. The guest launches Chrome once, then the CLI
attaches its usual holder. The [private worker](film-warm-commands.md) pins that
attachment, the Xvfb identity, its declared profile and the guest's private
session, runtime and Chrome directories. This attachment is restricted to
these Linux fixtures. The Mac host still requires a newly launched browser.

The original journey decides every step, including document focus, fresh
observations, both focus probes, reading holds and the final independent save
check. The recorder checks the window, ownership, fixture and cancellation
throughout. One child serves only the registered short commands over private
pipes. There is no replay or replacement controller. Start, both take boundaries,
done and release remain one-shot commands. If a response is lost after begin,
the guest attempts to close only the matching open take. Revocation or an
incomplete ledger can still prevent closure. The remaining cleanup commands
are attempted independently.

## Evidence and limits

The private directory `/tmp/fw-operator-<mode>-<full commit>` must be new.
It holds the original `capture/` and, after verification, `export/`. A clean
warm run also keeps `command-stamps.json` beside those directories. Before
export the guest verifies command order, clock brackets, action IDs and preflight
hashes against the original session and ledger. The launcher then removes the
scratch home, including the raw session and preflights. The stamps refer to the
original ledger bytes. The projected export can be joined by action ID and
host time. It cannot reconstruct every input to the in-guest stamp check.

Check the redacted receipt's `record_mode`, `commit`, `arm_passed`, checks and
errors. For warm runs, `evidence.warm_commands` reports startup, reaping,
process exit when available and the stamp digest when produced. Compare that
digest with the retained file. A passing arm requires clean child exit,
verified export, unchanged task rejection counts and drained descendants.
The receipt remains `qualified: false` and the journey's capture assessment
remains `unassessed` pending independent review. Digests provide consistency
checks without a signature. These modes establish no speed or visual quality
result on their own.

## Checking a transferred take

Keep the private `command-stamps.json` beside `capture/` and `export/` when
transferring a warm run. Invoke `python -m scripts.linux.portable_proof` with
the private take directory, guest receipt, DemoGeek assessment and reopen
receipt. It checks the digest, command order, preflight and focus probe counts,
clean process exit and every operation's time bracket against the exported
ledger. It rejects stamps on a cold take. Only the guest can check the full
preflights and the original ledger before redaction.

## Offline checks

From `jevdual/` with the existing dev environment, run

```sh
FOOTWORK_LIVE=0 JEVDUAL_PURE_PY=1 uv run --no-sync python -m pytest -q \
  tests/test_portable_linux_warm.py tests/test_portable_linux_capture.py \
  tests/test_film_warm_commands.py tests/test_film_command_pipe.py
```

The guest tests use a real Python worker and temporary registry with simulated
X11, browser, holder, fixture and recorder peers. They require no live guest.

## Shorter pauses between actions

For an efficient nine-step recording of Harbor or Folio use the flow
variant. Its [four first attempts](../results/film-journey-pacing-v1-20261215/report.md)
cover both layouts on the two routes in the same isolated Linux environment.

```sh
sh /opt/footwork/scripts/linux/portable_browser.sh capture_flow_harbor "$FULL_SHA" "$CHROME"
sh /opt/footwork/scripts/linux/portable_browser.sh capture_flow_folio "$FULL_SHA" "$CHROME"
```

The flow modes retain the capture rate, focus checks and reading holds
described below. A dedicated helper in each long-lived process opens a
fresh X11 display for each geometry request. Each accessibility observation
uses its own connection and joins a bounded group of outstanding requests
by serial number. A missing, malformed or unsolicited reply stops the walk.
No window or target geometry survives into the next observation.

The command checks the recorder before execution. An outer check still
verifies ownership as preparation starts. The action and its settled result
are checked separately, alongside the independent recorder observer. Keep
both `command-stamps.json` and `guard-stamps.json`. Reconciliation with
`--gaps` requires the correct full schedule for the recorded mode, including
both focus probes. Use the original `capture_paced_*` modes for a comparison
with the earlier schedule.

For another isolated X11 browser session, `FOOTWORK_ATSPI_TRANSPORT=pipelined`
selects the batched reader alone. Unset it or use `serial` for the original
walk. It has no effect on Wayland. A long-running Python host can use
`jevdual.linux_ax.x11_window_context()` around an owned X11 session.
The helper belongs to that process until the context closes. It does not
carry a desktop grant. The timing comparison covers the whole flow route,
so it does not predict a saving for either optimization in isolation.

## Frame-aware full journey

The optional `capture_paced_harbor` and `capture_paced_folio` modes
keep the full foreground schedule and select `--performance-profile
efficient --capture-fps 30` on the guest. They use the same scratch
apps, window scope, recording tools, isolated worker and independent
reopen checks as the original warm runs. Use a new guest output name
per revision and mode. The existing warm modes still use `natural`.

Use the same isolated guest preparation and full commit ID as above.

```sh
sh /opt/footwork/scripts/linux/portable_browser.sh capture_paced_harbor "$FULL_SHA" "$CHROME" --measure-checks
sh /opt/footwork/scripts/linux/portable_browser.sh capture_paced_folio "$FULL_SHA" "$CHROME" --measure-checks
```

In each completed journey the seven moving approaches require a
target-aware plan and a three-frame nominal rest. The two in-place typing
steps must have no posted samples or synthesized dwell. The guest
separately reports the number of successful observations, the longest
gap between completions and total monitoring time. These include
background observations while foreground checks are queued. The
independent decoder still decides whether the recording shows the
expected arrival and rest.

## Measuring command phases, guest pressure and visible fields

For `capture_flow_harbor` and `capture_flow_folio`, the isolated launcher
accepts `--measure-phases` to collect opt-in, fixed-label command-local
spans via `jevdual.action_timing`. Outside `collect()`, timing stays off
with no extra clock reads. To sample disposable guest CPU and cgroup
pressure counters alongside phase spans, wrap the launcher with
`scripts/linux/portable_pressure.py`:

```sh
umask 077
# Example for a flow capture, run as the guest's ordinary user.
mode=capture_flow_harbor
/opt/runtime/bin/python /opt/footwork/scripts/linux/portable_pressure.py \
  /tmp/run-01.json "$mode" "$FULL_SHA" "$CHROME" > /tmp/run-01-receipt.json
```

When `--measure-phases` is active, the warm worker records inclusive spans
in `command-stamps.json` on the same `CLOCK_MONOTONIC` clock as the
ledger. Reconcile with `scripts.linux.portable_proof --gaps`; the verifier
subtracts nested child spans once via `evals.film_take.phase_evidence` and
emits `exclusive_phases_ns` in warm command order.

For trusted, verified synthetic fixture originals only,
`evals.film_take.visible_fields.analyze(movie_path, layout)` decodes the
zero-based display frames of the focus border, first ink and final glyph
for the fixed 1920×1080 30 fps `harbor` and `folio` layouts.

The recorded v1 pacing comparisons
([film-early-journey-v1](experiments/film-early-journey-v1.md) /
[report](../results/film-early-journey-v1-20261215/report.md) and
[film-visible-pacing-v1](experiments/film-visible-pacing-v1.md) /
[report](../results/film-visible-pacing-v1-20261215/report.md), using the
counterbalanced order in `scripts/linux/visible_schedule.py`) did not
promote `early`, `discard`, `verify` or `mixed`. Keep `flow` as the
baseline; those non-adopted experimental modes remain archived on
`experiment/filmed-decision-latency`.
