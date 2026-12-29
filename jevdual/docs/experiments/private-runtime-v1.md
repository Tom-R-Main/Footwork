# Private desktop runtime feasibility

Registered 2026-12-28 on 5180cfdc. Hypothesis: a packaged CPython base plus the desktop wheel closure supports the installed CLI and DemoGeek assistant probe without user Python setup. If false, expect a missing import, wrong prefix, inaccessible native library, or failed consumer probe.

Design: build on macOS arm64 with a pinned managed CPython. Extract the artifact away from the checkout, install to a new private destination containing spaces, and launch with cleared environment, system tools only, isolated home and no dependency resolution. Inspect Python prefixes, the actual CUA library load, version, tools, schema, brief and full doctor, an exact-file positive and negative control, and the pinned DemoGeek assistant filming probe. Compare brief doctor with the downstream process limits. Exercise collision and damaged payload refusal. Record any changed inputs on repeat.

Primary metric: binary pass on every listed positive and negative check. Any failure keeps the candidate internal. A pass justifies further release engineering, without establishing clean-machine, signing, privacy, live-input or downstream release acceptance. Guardrails: no live input or recording, no credential access, no user profile or PATH mutation. Isolate runtime probes from outbound networking. No heldout tasks.

## Amendment 2026-12-28

The first image at eae81c35 passed the primary check. Repeat on the product-only PATH directory under the same decision rule. Also require unchanged python3 resolution, the capability launcher and private configuration paths. Preserve the original outcome separately.

## Result

The initial and revised images passed the registered feasibility checks on this host. The second also passed the product-only PATH and configuration extension. See [the report and limits](../../results/private-runtime-v1-20261228/report.md). This supports continuing private-runtime qualification.
