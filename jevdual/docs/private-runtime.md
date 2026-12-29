# Self-contained desktop candidate

This is an **internal, unsigned macOS arm64 build**. The host needs macOS 15 or later and a private directory for the install. No user Python, pip, uv, compiler, checkout, DemoGeek or model credentials are required for installation. The base interpreter stays inside each install. Keep the directory in its original location because its environment records the absolute base path.

## Build

Use a clean, trusted source revision on Apple Silicon with the normal development toolchain, pinned CUA Rust compiler and uv 0.13.10, which includes the specified managed Python. The builder needs network access to populate caches. From the repository root, choose a fresh directory outside the checkout.

```sh
python3 jevdual/scripts/build_private_runtime.py --output "$HOME/FootworkCandidate"
```

The builder stages an independent CPython 3.14.10 distribution with uv, builds the portable product wheel and the pinned CUA wheel, and installs the desktop dependency closure from the hash-locked export. It emits a disk image and SHA256SUMS. The wheel carries the full source revision. The installed footwork-build.json records the interpreter build, lock digest and local wheel digests.

## Verify a local build

Only run a locally trusted candidate. The adjacent checksum detects corruption but cannot authenticate the issuer. Use the actual revision from the build, including when subsequent commits only change documentation. With IMAGE, DIGEST and REVISION set to the expected values, run from the repository root.

```sh
python3 jevdual/scripts/check_private_runtime.py "$IMAGE" --sha256 "$DIGEST" --commit "$REVISION"
```

Add `--demogeek /path/to/demogeek` to exercise the real filmed input probe extracted from its pinned Git revision. The checker mounts read-only and runs installation and probes under macOS sandbox-exec with networking denied. It uses a fresh temporary home and an intentionally shadowed Python import path. It checks the assistant's PATH and doctor protocol and runs its Python probe. It does not launch the DemoGeek application, request accessibility permissions, film the desktop or qualify the Rust consumer.

## Use a trusted mounted candidate

From the root of the mounted image, choose a new path under a private directory. The installer refuses to replace an existing path. It does not edit shell files or global commands. Only add the commands directory to PATH. The bin directory holds private interpreters for the launchers and DemoGeek.

```sh
./install "$HOME/Footwork Desktop"
export PATH="$HOME/Footwork Desktop/commands:$PATH"
footwork --version
footwork --json doctor --detail full
footwork --json schema do
```

A failed install may leave a partial directory. Never activate it. For this internal build, quit clients and finish all sessions before switching or removing an installation. To uninstall, remove the PATH entry and discard only that install directory. Session records and browser profiles live separately.

## Release boundary

The [original feasibility report](../results/private-runtime-v1-20261228/report.md) describes a feature-branch prototype. Its session MCP and warm worker checks do not establish those features on main. The integration check builds again from the checked-out revision and verifies the public desktop commands.

The public release still needs independent distribution and license review, signed native payloads, notarization, authenticated post-build metadata, clean-machine qualification, observed network behavior, permission and rollback exercises, and downstream recording/import tests. This candidate keeps the existing product version until a release is qualified. It does not modify the existing wheel or light/full bundle defaults.
