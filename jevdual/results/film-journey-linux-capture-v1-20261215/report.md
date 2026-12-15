# Two Linux recordings, from the first click to a verified save

**One of two first attempts passed the application and file checks.** Both
layouts eventually passed those checks. The [registered rule](../../docs/experiments/film-journey-linux-capture-v1.md)
required both first attempts. Neither recording qualifies for a full cinema
pass. The [redacted evidence](summary.json) separates all three findings.

## What happened

Each complete take navigated to Orders, scrolled the Filters panel,
reacquired Closed, checked the updated list, opened Projects, entered both
fields, saved once and checked the result. The two local apps share a fixture
engine and differ in layout. The observer checked application state independently
of the command status.

| Observed on the same build `20546f2e` | Harbor recovery | Folio first attempt |
|---|---:|---:|
| Requested stop, lost or repeated frames | Yes, 0 | Yes, 0 |
| H.264 frames | 1,960 | 1,967 |
| Dispatched actions | 9 | 9 |
| Confirmed effects / focus receipts marked suspected no-op | 7 / 2 | 7 / 2 |
| Ledger duration | 63.83 s | 64.02 s |
| Inside actions | 27.76 s | 28.20 s |
| Between actions | 33.23 s | 32.76 s |
| Explicit reading holds inside actions | 5.31 s | 5.31 s |
| Movement posting inside actions | 4.54 s | 5.01 s |
| Landing error | 0.462 pt | 0.620 pt |
| Reported p99 posting gap | 29.86 ms | 14.50 ms |
| Maximum lateness | 21.72 ms | 6.58 ms |
| Moving arrivals located with the registered theme | 7 / 7 | 7 / 7 |
| Reported alignment lag | 0 frames | 0 frames |

Lead and tail make up the rest of each ledger. Time between commands
includes observations, validation and setup. These numbers give no instruction
to remove a frame.

### Failure accounting

The setup-only attempts first refused a new Chromium class, then a Linux
recorder with no measured clock pairs. The next probe recorded 106 frames.
The first Harbor attempt at `a7f641b2` stopped on recorder status before
the ledger or any journey input. The recorder's stop retry had obscured the
worker error. The cgroup had reached 384 tasks once and had 107 pre-existing
zombies. The denied task cannot be attributed to a specific process.

A child subreaper and a bounded increase to 512 tasks allowed another 106-frame
probe, the Harbor recovery and Folio. Peak tasks reached 413. No additional
tasks were denied, no new zombies remained and no memory kills were observed.
Each attempt used a non-root Ubuntu ARM64 guest, with a fresh Xvfb display,
Openbox, D-Bus, AT-SPI, local Chromium and synthetic app. The guest had four
CPUs and 4 GiB of memory with neither external network nor host mounts or
devices at execution. Only the single bound XID and its cursor were recorded.
All audio was silent. The verifier used the original held browser records,
private local checks and the native operator recorder. No external judge ran.

## Independent checks and their limits

The host checked the two guest recorder hashes without executing either guest
binary. Each new project registered and reopened eight original members. It
rejected a foreign recorder digest and independent edits to the operation,
timeline and binding. A separate offline check rejected eight modified member
copies and two swapped analyses, then accepted the restored copies. The ninth
local file is Footwork's private marker, outside the registered project.

The [cursor check](../../docs/experiments/film-x11-cursor-v1.md) used original
Adwaita 46 files, nominal size 24, and the measured 1.2 canvas fit. Without
a matching calibration, neither Linux recording returned any decoded position.
With it, 207 Harbor and 219 Folio samples were located. The detector rejected
blank, duplicate and mixed-cursor controls. Two stationary typing operations
in each take contribute no moving arrival. Neither an acknowledgment nor an
arrival measures a physical button press.

Folio cleared the measured posting gates. Harbor missed cadence and maximum
lateness. Neither natural-profile run registered a Fitts leg. Each retained
two focus receipts marked suspected no-op, and neither session had an external
judge. DemoGeek retained `failed` for the overall proof and kept the full capture
unverified. No viewer was asked to compare the footage.

Use the [offline reconciliation tool](../../scripts/linux/portable_proof.py)
with the private capture/export parent, guest receipt, assessment and reopen
receipt, in that order. It emits counts and digests only. It does not sign
files or prove that a third-party app behaves like either fixture. The guest
recorder was a local development build over DemoGeek `6115d0d6`, with the
Linux clock and terminal-stop changes recorded by source hash in the evidence.
The private media, session, timing ledger and theme bytes stay out of Git.
