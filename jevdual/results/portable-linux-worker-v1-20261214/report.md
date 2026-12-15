# Real glide under a Linux worker

The [registered check](../../docs/experiments/portable-linux-worker-v1.md) ran in an offline
Ubuntu ARM64 container under a regular user with a fresh private X11 desktop and one owned
Mousepad window. Each archive was tried once.

| Source | Complete pairs | Evidence |
| --- | --- | --- |
| [fe8ff107](worker-fe8ff107.json) | 0/1 | The independent text observer refused the temporary directory before either job. |
| [f964cbe8](worker-f964cbe8.json) | 1/1 | The new directory matched the existing isolated observer's prefix. Both jobs ran. |

The ungranted command returned `desktop_busy` with the pointer at (720, 480) and no trace.
The delegated command reached (580, 465) with 72 XTest moves and no button events. The
independent read matched that location. Each sealed bundle verified, the scratch document
was unchanged and the registry was empty on return. This measures custody of a local command.
VM isolation, live recording and cross-machine file transport remain unassessed.
