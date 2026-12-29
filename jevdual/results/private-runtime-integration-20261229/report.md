# Private runtime integration on main

Rebuilt on Apple Silicon macOS 26.7.3 from the branch based on ad9e9271. Both local disk images passed the registered private-runtime install checks, with network access denied for the installed processes. See [the receipts](results.json).

- At 68ac8ae4 the actual pinned DemoGeek helper returned keystroke availability.
- At 573c1888 the standalone checker passed without any consumer checkout. This revision added CI and documentation. The runtime sources were unchanged.

The earlier [feature-branch trial](../private-runtime-v1-20261228/report.md) included additional session MCP tools outside this integration. The clean-branch check covers desktop packaging, private Python isolation, the public CLI and the helper boundary. No live capture, application import, distribution signing or release approval is implied.
