# Fresh X11 viewport verification

The [registered probe](../../docs/experiments/film-viewport-cost-v1.md)
at `479801db` passed on the original Chromium and Xvfb caption fixture.
Each of the eight measured checks walked 237 nodes. The accessibility
portion took 89.49% of scene time. Bus ownership queries alone took
23.34%, above the 15% criterion for examining repeated ownership queries.

The median was 159.11 ms for plain calls and 163.87 ms with timing
enabled, ratio 1.030. The 477 ownership method calls per observation
include resolution of names and checks of process IDs. Node state, role,
children, display geometry and document checks still have to be fresh.

All sixteen decisions agreed. The operator was released. No action,
pointer movement or recording was requested. The [measurements](summary.json)
describe one layout, browser and host. They do not establish a viewer
preference or predict the speed of an entire application journey.
