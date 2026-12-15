"""Guest-only exchange probe for the isolated worker protocol."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from scripts.linux.arm_vm.probe import ROOT, Stop, check_isolation, require

EXCHANGE = Path("/exchange")


def marker(report):
    root = EXCHANGE
    info = root.stat()
    report.update(
        same_owner=info.st_uid == os.getuid(),
        private=info.st_mode & 0o077 == 0,
        writable=os.access(root, os.W_OK),
    )
    require(report["private"] and report["writable"], "exchange_unavailable")
    require(not list(root.iterdir()), "nonempty")
    initial = root / "temporary"
    with initial.open("xb") as stream:
        stream.write(b"guest marker\n")
        stream.flush()
        os.fsync(stream.fileno())
    published = root / "published"
    os.link(initial, published)
    require(initial.stat().st_nlink == 2 and published.read_bytes() == b"guest marker\n", "link")
    initial.unlink()
    published.rename(root / "checked")
    directory = root / "staging"
    directory.mkdir(mode=0o700)
    directory.rename(root / "completed")
    require((root / "checked").stat().st_nlink == 1 and (root / "completed").is_dir(), "rename")
    report["status"] = "published"


def main():
    report = {"schema": "footwork.vm-worker/1", "status": "unassessed"}
    try:
        rev = (ROOT / "revision").read_text().strip()
        require(re.fullmatch("[0-9a-f]{40}", rev), "revision")
        report["commit"] = rev
        check_isolation(report, worker=True)
        mode = (ROOT / "mode").read_text().strip()
        require(mode == "exchange", "unknown_mode")
        marker(report)
    except Stop as exc:
        report.update(status="unassessed", reason=str(exc))
    except Exception as exc:  # noqa: BLE001 - no local identifiers leave the guest
        report.update(status="unassessed", reason="unavailable", error_type=type(exc).__name__)
    print("FOOTWORK_ARM " + json.dumps(report, allow_nan=False, sort_keys=True), flush=True)


if __name__ == "__main__":
    main()
