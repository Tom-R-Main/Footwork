# Held editor on an isolated Linux desktop

The real CUA browser holder submitted a synthetic multiline sample to a focused
textarea on an Ubuntu ARM64 X11 desktop. The fixture compared the exact
value and observed trusted input independently of Footwork. Each run used a
new display, accessibility bus, profile and loopback page in a detached
container without network attachments or mounts. See the [registered guest
control](../../docs/experiments/held-recipe-proof-v1.md).

| Fresh run | Guarded submissions | Trusted input events | Session receipt | Held and fixture comparisons | Release check | Qualified |
|---|---:|---:|---|---|---|---|
| [eed1a9e1](recipe-eed1a9e1.json) | 1 | 8 | Partial | Exact | Unproved | No |
| [82cda1af](recipe-82cda1af.json) | 1 | 8 | Partial | Exact | Empty registry | Yes |

The first harness attempted to yield an empty token. Ordinary sessions take
a temporary claim for each command. The new harness checks the actual private
registry before and after delivery and requires an empty registry at shutdown.
Each run also checked termination of its holder and disposable browser.

One type command can produce several application input events. The saved
observation normalizes text, so the producer's receipt remains partial. The
held observer and the separate fixture comparison both preserved blank lines,
indentation, trailing spaces and the final newline. This establishes the
scratch textarea path only. The [headless matrix](../held-recipe-proof-v1-20261215/)
reports separate results for rich editing and direct CDP. This was a screen
in a container. No independent VM, desktop recording or user judgement was
measured.
