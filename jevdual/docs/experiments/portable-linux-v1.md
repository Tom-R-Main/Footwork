# Isolated Linux desktop geometry and document qualification

Registered 2026-12-14. The question is which Linux window and document
operations qualify when the compositor and AT-SPI bus are real. This is
a development probe of a named source archive. No model or heldout task
is involved.

## Hypothesis and alternatives

A single visible Writer paragraph on X11 should expose one stable geometry
and an exact writable text target. The established Mousepad route should
offer the same checks on its text field. A different frame convention,
accessibility tree, toolkit capability or stale identity can allow geometry
but prevent a verified write. An isolated X11 window cannot establish
native Hyprland document support.

## Design

Use a local Linux container, up to two CPUs, 2 GiB memory and under 3 GB of
added disk use. Install packages in the disposable container, remove network
access for desktop execution, and run applications as an ordinary user with
a private home and session bus. No host directories, devices, displays,
credentials or privileged services are part of the environment. Record the
source commit, platform, packages, backend and bounded per-stage results.

Run one fresh development attempt per application and source revision.
Use Xvfb, Openbox and GTK with a single-paragraph LibreOffice Writer scratch
document and a Mousepad text control. Verify Footwork's native filmed
geometry and session setup against independently queried X11 coordinates
and decoration extents. Check a different live PID against the XID. Writer
must also refuse browser geometry and binding as a native Wayland document.
For the original visible scratch target require exact initial readback,
a mismatched append precondition refused with unchanged text, and one
authorized ASCII append with the correct prior value. Require fresh exact
AT-SPI readback independent of the write reply. Move the window and check
that the original filmed scene and retained element are rejected.

Separately check whether a packaged unprivileged Hyprland can run headless
on software rendering within the limits. If a real compositor is available,
require a mapped native Wayland Writer document, compositor-bound geometry,
exact paragraph readback, refusal on a bad precondition and one explicitly
authorized append followed by independent readback. Unavailable compositor
prerequisites leave this arm unassessed. A nested or headless run covers
only its actual backend.

## Primary metric and decision rule

Report complete qualifying X11 document workflows out of two. Each requires
every applicable check for the same document, source and attempt. Report
the optional Wayland arm separately. A supported operation that refuses
remains unqualified and a verified subset may be reported on its own.
Separate missing infrastructure, safe refusals, unknown postconditions and
failed controls. Record earlier failures if a harness or production revision
requires a fresh run.

## Guardrails

No private text, raw bus paths or tokens in the exported evidence. No
keyboard or clipboard fallback, repeated submission, application success
inferred from an acknowledgement, cross-target mutation, weakened timeout
or replacement of production admission checks. Use only disposable scratch
files. A wrong recipient, duplicate submission, false pass or private output
blocks qualification. No claim about persistence, permissions, physical
displays, pointer playback or recording quality follows from this probe.
