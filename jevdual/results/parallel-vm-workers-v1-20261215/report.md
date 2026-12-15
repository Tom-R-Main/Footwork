# Two simultaneous window recorders

Two independent guest pairs completed the final cold-start check at
`af4bd36d` and `8dbd9493`. The [bounded records](summary.json) include
the original failures and media digests. See the [registered decision](../../docs/experiments/parallel-vm-workers-v1.md)
and the [launch guide](../../scripts/linux/arm_vm/README.md#record-two-application-windows-concurrently).

## Attempts

| Revision | Paired recording | Evidence |
|---|---|---|
| `a87cfb2f` | No dispatch | Folio failed the combined initial layout/event check. Harbor and the host timed out safely. |
| `5bf0cba8` | Both verified | Deferred the first response until the X11 window was full size. Both files decoded to 109 frames. |
| `c39a05b4` | Both verified | The stricter worker required an expected recorder exit and included video. Both decoded to 97 frames. |
| `d5ee59d9` | No dispatch | Harbor observed a resize or visibility event during startup. The revised diagnostic distinguished it from a changed application. |
| `af4bd36d` | Both verified | A blank staging page observed stable fullscreen browser frames before the application loaded. Each recording decoded to 109 frames. |
| `8dbd9493` | Both verified | Fresh writable roots and exchanges, same executable code. Each decoded to 109 frames. |

The first paired attempt failed. Four of six development pairs passed
across different revisions. This is a development history, unsuitable
for estimating reliability on new applications. The two failed pairs
produced no jobs or videos. The five earlier single boots exercised the
exchange, an Openbox startup race, the package-specific window class,
a missing planner, and finally the unrecorded glide with the exact
[ARM64 wheel](../cua-linux-arm64-build-20261214/verification.json).
All 17 guest kernel boot identities were distinct. All guests stopped.

## What the final pair established

Each unprivileged desktop had one new Chromium kiosk window, a separate
X11 server and a loopback fixture. The host ran a normal dispatcher and
ledger. Both recorder peers were live before either release marker.
The evidence joins each guest's monotonic timestamps only to that
guest's job. No synchronization of the two clocks was assumed.

| Independent observation at `8dbd9493` | Harbor | Folio |
|---|---:|---:|
| XTest move posts | 80 | 89 |
| Browser move observations | 41 | 46 |
| Decoded frames at 24 fps | 109 | 109 |
| First interior patch crossing, zero based | 61 | 62 |
| Second interior patch crossing, zero based | 65 | 66 |
| Verified file entries in the bundle | 5 | 5 |

Only motion occurred. There was no press, typing, scroll, page event
other than pointer movement, or changed application state. X11 position
and the browser's independently observed endpoint agreed. Both FFmpeg
processes returned 255 after the requested SIGINT. Each resulting
1440×960 file had one H.264 video track and no audio. A changed byte
in each copied video caused a digest refusal. The two original bundles
still verified. The host refused both duplicate dispatches.

These controls establish file integrity and visible movement in order
at two interior positions. They do not measure cursor hotspot error,
frame-clock agreement, human preference, arbitrary app support or
hypervisor isolation. The VM boundary was operator-provisioned.
No guest footage, credentials, app text, absolute runtime paths or
raw device identifiers are in this report.
