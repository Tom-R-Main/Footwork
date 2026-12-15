# A private virtual display for native Wayland Writer

Development qualification, 2026-12-15. Unprivileged containers in the
[first desktop check](portable-linux-v1.md) had no DRM allocator.
The new question is whether a disconnected, host-local ARM64 virtual
machine with its own kernel and a virtual display can exercise the
same native document workflow.

## Hypothesis and alternatives

A guest with a scanout, Linux DRM, an ordinary desktop user and an
active seat may provide a usable Hyprland output. If so, the existing
AT-SPI document route should bind to a native Wayland Writer window and
support one verified scratch edit. The virtual graphics implementation
may instead lack a supported rendering node. The app may expose a
different document tree, insufficient editing interfaces or coordinates
that do not match the compositor. Keep these outcomes distinct.

## Design

Stage public distribution packages in a dedicated, resource-limited,
unprivileged container using the installed ARM64 tooling and distribution
signature checks. Network use is confined to package preparation.
Use no user files, host home directories, credentials, host displays,
devices, shared folders or mounted paths. Run the guest offline with
two virtual CPUs, at most 4 GiB memory, its own kernel, a disposable
disk, a virtual graphics output and a bounded serial diagnostic stream.
No host software installation, driver or setting changes. Limit each boot
to ten minutes. Shut down the guest after each check. Use a new boot and
a new private scratch profile for each document attempt. The desktop
processes must run as an ordinary guest user with a private bus, display
and access to the guest seat. Do not give a compositor elevated rights
or weaken host permissions. No personal apps, documents, portal consent
automation, remote login, recording or actual host input.

Require a real active Hyprland monitor and mapped client, a native
Wayland handle, live process start identity, matching accessibility
application and document and independently readable synthetic text.
Prefer a single paragraph containing a known ASCII value. Check that a
stale expected value or mismatched target refuses with no observed
change. Attempt one append of approved synthetic content only on a fully
admitted private scratch document. Obtain an independent live text
digest. Close the session. Exercise typed refusals on unsupported paths.
If the compositor cannot start, check the same guest's independent
desktop and worker feasibility separately without counting a substitute
as native success.

## Decision

Primary metric is one complete native Wayland Writer workflow on a
committed revision. Require all of the above positive and negative
controls, exact readback, one edit and orderly release. Record every
development attempt with its own revision and diagnostics. A missing
host prerequisite is unassessed. A changed document with an incorrect
result is a failure even if the action call returned successfully.
Do not extrapolate to a physical seat, arbitrary files, user sessions,
other compositors, portal authorization or production deployment.

### 2026-12-15 amendment following d1a23332

A foreground Writer client sometimes opens without keyboard focus on its paragraph.
For new boots only, if this happens, permit one explicit AT-SPI focus request to the
single already bound paragraph of the synthetic document in this private guest.
Its reply, process, exact text, parent and observed focus must agree before the
stale-value control and the single edit are eligible. Report whether focus was
requested. This does not add automatic focus to Footwork. A guest kernel error
during shutdown disqualifies that boot even after the application closes.

### 2026-12-15 supplemental development arm after f270c4ce

Keep the unit-scale result fixed. In another offline boot exercise the same client
with 1.25 compositor scale and an explicit move to a different guest workspace.
Check logical bounds, live scene refusal and non-delivery while inactive. Return
to the original workspace and rebind before the normal one-append test. Keep this
stress check separate from the registered primary result.

## Result

The registered workflow passed on the isolated native GTK Writer client at
`f270c4ce`. The additional 1.25-scale CLI run passed at `98ee0851`,
including a workspace change, non-delivery checks and exact independent
readback. Earlier development boots include a guest shutdown fault and an
acknowledged focus request without confirmation. Both successful boots had
an already focused field. The [full attempt record](../../results/portable-linux-vm-v1-20261215/report.md)
separates API, CLI, diagnostic and refused cases.
