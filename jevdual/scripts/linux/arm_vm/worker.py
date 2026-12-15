"""Guest-only exchange probe for the isolated worker protocol."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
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


def display(report, layout, scenario=None):
    require(layout in ("harbor", "folio"), "unknown_layout")
    require(not list(EXCHANGE.iterdir()) and (EXCHANGE.stat().st_mode & 0o077) == 0, "unsafe_exchange")
    env = {key: os.environ[key] for key in ("XDG_RUNTIME_DIR", "PYTHONPATH", "HOME", "LANG")}
    env.update(
        XDG_SESSION_TYPE="x11",
        PATH="/usr/bin:/bin",
        GDK_BACKEND="x11",
        JEVDUAL_PURE_PY="1",
        PYTHONDONTWRITEBYTECODE="1",
    )
    if scenario:
        home = Path.home()
        env.update(
            NO_AT_BRIDGE="0",
            FOOTWORK_CHROME_PROFILE=str(home / "chrome"),
            FOOTWORK_CHROME_EXECUTABLE="/usr/lib/chromium/chromium",
            FOOTWORK_CHROME_OZONE="x11",
            FOOTWORK_SESSION=str(home / "session"),
            FOOTWORK_BROWSER_HOLDER="1",
            TMPDIR=str(home / "runtime"),
        )
        (home / "runtime").mkdir(mode=0o700)
    result = subprocess.run(
        [
            "xvfb-run",
            "--auto-servernum",
            "--server-args=-screen 0 1440x960x24 -nolisten tcp -noreset",
            "dbus-run-session",
            "--",
            sys.executable,
            "-B",
            "-m",
            "scripts.linux.arm_vm.battery" if scenario else "scripts.linux.arm_vm.worker_display",
            layout,
            *([scenario] if scenario else []),
        ],
        capture_output=True,
        env=env,
        timeout=210 if scenario else 130,
        check=False,
    )
    report["returncode"] = result.returncode
    if result.returncode:
        text = result.stderr.decode(errors="ignore")
        report["failures"] = [
            key
            for key in (
                "Xvfb failed",
                "command not found",
                "ImportError",
                "ModuleNotFoundError",
                "No such file",
            )
            if key in text
        ]
        raise Stop("display_failed")
    if scenario:
        from jevdual.artifacts import read_regular

        status = json.loads(read_regular(Path.home() / "battery-status.json", limit=32768))
        require(status["scenario"] == scenario and status["layout"] == layout, "identity_changed")
        report["worker"] = status
    else:
        report["worker"] = json.loads(result.stdout)
    require(report["worker"].get("passed") is True, "worker_failed")
    report["status"] = "released"


def main():
    os.umask(0o077)
    report = {"schema": "footwork.vm-worker/1", "status": "unassessed"}
    try:
        rev = (ROOT / "revision").read_text().strip()
        require(re.fullmatch("[0-9a-f]{40}", rev), "revision")
        report["commit"] = rev
        check_isolation(report, worker=True)
        mode = (ROOT / "mode").read_text().strip()
        if mode == "exchange":
            marker(report)
        elif mode == "rehearse":
            display(report, "harbor")
        elif re.fullmatch(r"desk-(harbor|folio)-[a-z-]+", mode):
            _, layout, scenario = mode.split("-", 2)
            display(report, layout, scenario.replace("-", "_"))
        elif mode in ("worker-harbor", "worker-folio"):
            display(report, mode.removeprefix("worker-"))
        else:
            raise Stop("unknown_mode")
    except Stop as exc:
        report.update(status="unassessed", reason=str(exc))
    except Exception as exc:  # noqa: BLE001 - no local identifiers leave the guest
        report.update(status="unassessed", reason="unavailable", error_type=type(exc).__name__)
    print("FOOTWORK_ARM " + json.dumps(report, allow_nan=False, sort_keys=True), flush=True)


if __name__ == "__main__":
    main()
