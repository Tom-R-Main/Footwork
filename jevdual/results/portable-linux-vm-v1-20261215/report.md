# Native Wayland Writer on a disposable ARM64 guest

**The registered unit-scale workflow passed at `f270c4ce`.** A supplemental
125% scale run at `98ee0851` also passed through the public
`wayland-writer append` command. The latter refused the inactive workspace,
returned to the original document and rechecked the target. Both runs kept
the stale-value control unchanged and confirmed the same single append.

The [bounded results](summary.json) include every boot. Each starts from
a fresh copy of the private base disk with a separate read-only code disk.
Different revisions, setup checks and read-only investigations answer
different questions. These rows do not estimate first-take reliability.

| Revision | Purpose | Outcome |
| --- | --- | --- |
| `e8cbc2e7` | Isolated display | Native seat and active virtual output, no app |
| `e05446c0` | First document setup | Extra screen-reader setting unavailable on this AT-SPI service |
| `49bb1ca7` | Native client | Independent initial digest matched. The 2,048-node search stopped before binding |
| `24084dc2` | Read-only tree | 2,110 nodes, eight matching edges to one paragraph. GTK exposed EditableText and omitted SENSITIVE on both text nodes |
| `a4d828ab` | Larger bounded walk | Declined modal evidence before any mutation |
| `12be7e7a` | Read-only menus | Nine offscreen panels with closed toggle owners and one child each |
| `9e8cfc08` | Read-only descendants | Each child was an inert filler with matching parent and owner |
| `d1a23332` | Unfocused paragraph | Stale value refused. No append dispatched. Guest reported a filemap error during shutdown and a sync timeout |
| `f270c4ce` | Native API, unit scale | Exact single append, independent final read, clean release |
| `0a76a845` | Fractional workspace stress | Correct logical bounds and inactive refusal. Focus request acknowledged, independent read lacked focus. No append |
| `98ee0851` | Fractional workspace and CLI | New observation, inactive and stale controls, one exact edit, no remaining claims or reservations, clean release |

## What the positive cases establish

Hyprland reported a mapped, foreground, non-XWayland client owned by the
scratch process group. Process incarnation, full compositor handle,
accessibility owner, window title, document ancestry and geometry all
agreed. A fresh process using libatspi read the 20-character synthetic
paragraph, then checked that it was unchanged after the stale edit.
An approved eight-character ASCII append yielded 28 characters. The
production AT-SPI reader and fresh libatspi process agreed exactly.
The live result checks the in-memory document. No save to disk was requested.

Both successful boots had an already focused field. A positive recovery
of missing keyboard focus remains unproven. Focus requests are restricted
to the guest setup. The shipping CLI requires the evidence before dispatch.
No desktop screenshots, pointer input, host interaction or recording were used.
This says nothing about other Writer builds, arbitrary documents, GNOME/KDE
portal grants, a physical display or performance on a different kernel.

## Environment and evidence

The host ran the [isolated guest launcher](../../scripts/linux/arm_vm/Boot.swift)
with two virtual CPUs, 4 GiB, a 1600×1000 virtual display, no network device
and no host shares. The guest was Arch Linux ARM with linux-aarch64 7.3.8-2,
seatd 0.9.3-1, Mesa 26.3.1-3, Hyprland 0.57.2-4, LibreOffice 26.8.3-2,
GTK 3.24.52-2, AT-SPI 2.62.2-1 and Jeepney 0.9.0-3.
The compositor ran as the ordinary guest user. The 1.25 scale case
verified 1280×800 logical bounds.

| Input | SHA-256 |
| --- | --- |
| Package builder image | `75c7ca141ca386c9cd08ee381aa54292e60141be381e90105b545a4a2d181fd6` |
| Guest kernel | `0542740309d4df495340340f6afc12afd05f5763b13a33d9aa45925a45e94834` |
| Initial private root disk | `1c9fe1714563896833e6df980fe89add0d1ecf72a36bb71fb978481f551c5c97` |

The [collector](../../scripts/linux/arm_vm/receipts.py) checks distinct
boot digests in memory, one serial result per boot, the expected revision,
monitor, control outcomes, exact text digests, release and launcher status.
It publishes a hash of the private report and selected evidence. Missing
entries in `checks_passed` may mean a step was never reached. The guest
does not sign these reports. Raw consoles, identifiers, profiles, documents
and writable disk images are excluded.

See the [experiment](../../docs/experiments/portable-linux-vm-v1.md),
[engineering record](../../docs/notebook/2026-12-15-isolated-linux-vm.md)
and [reproduction notes](../../scripts/linux/arm_vm/README.md).
