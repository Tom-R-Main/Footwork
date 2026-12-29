# macOS desktop private-runtime trial

The primary feasibility gate passed on this Apple Silicon development Mac. See [the two image receipts](results.json), [registration](../../docs/experiments/private-runtime-v1.md) and [instructions](../../docs/private-runtime.md). Both disk images were unsigned internal builds. The second image, built from fd4303e9, is the candidate.

## What ran

- A separate read-only mount, a fresh temporary home, a destination containing spaces and a synthetic conflicting Python module. macOS sandbox-exec denied networking to the installer and product probes. The checker itself used the development interpreter and mounted the image outside that sandbox.
- Private CPython 3.14.10 launched the console and isolated module. Interpreter, library and native import paths stayed under the new install. The second image also exposed only the two product commands and left python3 resolution unchanged. The first image failed this additional scenario as expected.
- The version, build manifest and brief and full doctor revisions matched. The brief response met the assistant probe's 15-second and 1 MiB limits. Tool and action schemas were present. Exact-file verification accepted the original copy and rejected the changed copy. Reinstall refused an existing target. A separate installer unit test rejected a corrupted payload.
- The actual assistant filming probe from the pinned private consumer returned keystroke availability. A small Rust 1.95 caller using that consumer's existing contracts revision, features and dependency lock decoded the installed action and stop capabilities. Fresh resolution against the local offline index rejected a yanked dependency. The locked graph compiled. The in-tree client also read the capabilities.
- Supplemental checks on the second install exercised the real session MCP initialize and tools/list handshake. All seven definitions matched the local server contract. In a separate simulated desktop exercise, the Calculator fixture received typed actions for digit 2 and All Clear. Its internal display state changed from zero to two and back. The first attempt clicked element index 2, which clears the display. Dispatch alone did not pass the check.

## Limits

The developer machine already has Python and development tools. These checks establish isolated runtime origins on this host. They do not establish a pristine OS installation, zero attempted network connections, native live input, signed distribution, application-level DemoGeek compatibility or verified media import. No customer build, public release or downstream pin was changed.

## Regression checks

The non-browser, non-live pytest run reported 9,625 passes, 386 skips, 237 deselections and seven failures. Five were caused by the minimal backend test fixture omitting the new build module. Two were timing-sensitive worker assertions, including the fivefold cross-session speedup threshold. The corrected backend fixture, private runtime, core host seams and notebook tests passed together on a focused rerun (30 passed). No timing threshold was changed. The full suite was not repeated after the fixture correction.

The locked Rust workspace passed, and the Rust-enabled contract suite reported 118 passes and one skip. These are development checks independent of the installer gate.
