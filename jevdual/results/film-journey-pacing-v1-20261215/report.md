# Pacing in two recorded Linux workflows

The four first attempts met the [registered rule](../../docs/experiments/film-journey-pacing-v1.md).
Time between actions fell from 33.799 s to 14.270 s across the two recordings,
a 57.8% reduction. The comparison uses the original uncut media. The
[measurements](summary.json) separate those gaps from the time spent
performing each action.

| Layout and route | All eight gaps | Median gap | Longest gap | Inside actions | Elapsed take |
| --- | ---: | ---: | ---: | ---: | ---: |
| Harbor, paced | 16.849 s | 2.030 s | 2.690 s | 15.922 s | 34.461 s |
| Harbor, flow | 7.113 s | 0.823 s | 1.165 s | 12.958 s | 20.821 s |
| Folio, paced | 16.950 s | 1.978 s | 2.863 s | 16.687 s | 35.529 s |
| Folio, flow | 7.157 s | 0.775 s | 1.232 s | 13.677 s | 21.670 s |

## Where the time changed

The new route reads the current accessibility tree in bounded batches. A
persistent helper opens a fresh X11 connection for each geometry read.
Every in-take command still performs a full scene and recorder check. The
outer routine checks custody before the command and retains its checks
after the action and its result. This removes repeated inspections at the
same boundary. The original modes remain available as controls.

| Foreground work inside the gaps | Harbor, paced | Harbor, flow | Folio, paced | Folio, flow |
| --- | ---: | ---: | ---: | ---: |
| Full inspections | 63 | 45 | 63 | 45 |
| Time in inspections | 10.872 s | 2.446 s | 10.868 s | 2.486 s |
| Of which, window and web area checks | 8.112 s | 1.481 s | 8.083 s | 1.466 s |
| Reading holds inside actions | 2.108 s | 2.108 s | 2.109 s | 2.105 s |
| Pointer posting inside actions | 3.169 s | 3.170 s | 3.735 s | 3.736 s |

Both routes use the efficient profile, a nominal three-frame rest at
30 fps, the same 37 commands, two explicit focus probes and an independent
observer. The time spent inside the actions also decreased. Travel and
reading settings stayed fixed. The browser requests semantic snapshots
already. No saving is attributed to screenshot suppression.

## Evidence and limits

Each arm confirmed all nine effects and one save. All 28 moving approaches
aligned with the decoded cursor with no frame lag or lost frames. Each
applicable motion and capture check passed. G6 needs a display seam. The
two stationary typing actions per take have no moving arrival to grade,
so `capture_verified` remains false. The local-only checks leave the
overall proof verdict `unverifiable`.

DemoGeek registered and reopened all eight original members per take.
It rejected edited take, binding and event files. The separate Footwork
reconciliation rejected changes to the command stamps, guard stamps,
event ledger, assessment binding, reopened member set and guard schedule
on each of four private copies. Source recordings, private receipts,
window identities, text and project bundles stay outside this repository.

The [guest guide](../../docs/linux-warm-capture.md) describes the commands
and required originals. The baseline was `b1618d5b`. The candidate was
`a4ae20dd` with code identical to `b67dd8dd`. Harbor ran in that order
and Folio in reverse. This small development comparison does not isolate
the contributions of each change. It establishes neither viewer preference
nor performance on macOS, phones, other applications or display servers.

## Setup diagnostics excluded by design

The first recorder probe lacked a PipeWire library. The next probe succeeded
after the missing guest packages were installed. A separate initial Harbor
journey at `e6225957` completed its application steps but missed G2 and G3.
A diagnostic at `b67dd8dd` passed. Both remain under `diagnostics` in the
summary. Neither substitutes for a measured arm.
