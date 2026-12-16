"""Bound and reap a single private Xvfb run without signalling any adopted process."""

import ctypes
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

PR_SET_CHILD_SUBREAPER = 36
PFLOW_MODES = {"capture_pflow_harbor": "harbor", "capture_pflow_folio": "folio"}
PMIXED_MODES = {"capture_pmixed_harbor": "harbor", "capture_pmixed_folio": "folio"}
PKEYSTROKE_MODES = {"capture_pkeystroke_harbor": "harbor", "capture_pkeystroke_folio": "folio"}
PERSISTENT_MODES = {**PFLOW_MODES, **PMIXED_MODES, **PKEYSTROKE_MODES}
FLOW_MODES = {"capture_flow_harbor": "harbor", "capture_flow_folio": "folio", **PERSISTENT_MODES}
# The new recordings combine the existing command schedule and the frame-aware profile.
ONCE_MODES = {"capture_once_harbor": "harbor", "capture_once_folio": "folio", **FLOW_MODES}
PACED_MODES = {"capture_paced_harbor": "harbor", "capture_paced_folio": "folio", **FLOW_MODES}
WARM_MODES = {"capture_warm_harbor": "harbor", "capture_warm_folio": "folio", **ONCE_MODES, **PACED_MODES}
DWELL_MODES = {"capture_dwell_harbor": "harbor", "capture_dwell_folio": "folio"}
FILTER_MODES = {"capture_filter_harbor": "harbor", "capture_filter_folio": "folio", **DWELL_MODES}
MODES = {"capture_probe": "harbor", "capture_harbor": "harbor", "capture_folio": "folio",
         **WARM_MODES, **FILTER_MODES}
RATED_MODES = frozenset(DWELL_MODES) | frozenset(PACED_MODES)


def capture_profile(mode):
    return "efficient" if mode in FILTER_MODES or mode in PACED_MODES else "natural"


def denied():
    events = Path("/sys/fs/cgroup/pids.events").read_text().splitlines()
    values = [int(row[1]) for line in events if (row := line.split()) and row[0] == "max"]
    if len(values) != 1 or values[0] < 0:
        raise ValueError("unreadable task counter")
    return values[0]


def adopt():
    if ctypes.CDLL(None, use_errno=True).prctl(PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0):
        raise OSError(ctypes.get_errno(), "subreaper unavailable")


def drain():
    deadline = time.monotonic() + 4
    while time.monotonic() < deadline:
        try:
            pid, _ = os.waitpid(-1, os.WNOHANG)
        except ChildProcessError:
            return True
        if not pid:
            time.sleep(0.025)
    return False


def assess(pending, *, before, after, drained):
    item = dict(pending)
    provisional = item.pop("pending_process_check", None)
    item["checks"] = dict(item["checks"], capacity=before == after, descendants=drained)
    item["evidence"] = dict(item["evidence"], denied_before=before, denied_after=after)
    item["errors"] = dict(item["errors"])
    if before != after:
        item["errors"]["capacity"] = "guest_task_limit" if after > before else "guest_counter_reset"
    if not drained:
        item["errors"]["descendants"] = "guest_child_remaining"
    if item.get("record_mode") in WARM_MODES:
        worker = item["evidence"].get("warm_commands", {})
        item["checks"]["worker_exit"] = (
            isinstance(worker, dict) and worker.get("started") is worker.get("reaped") is True
            and type(worker.get("exit")) is int and worker["exit"] == 0
        )
        item["checks"]["command_stamps"] = (
            item["checks"].get("warm_commands") is True and item["checks"].get("export") is True
            and isinstance(worker, dict) and isinstance(worker.get("stamps_sha256"), str)
            and re.fullmatch("[0-9a-f]{64}", worker["stamps_sha256"]) is not None
        )
    item["qualified"] = False
    item["arm_passed"] = (
        provisional is True and not item["errors"] and all(v is True for v in item["checks"].values())
    )
    return item


def main(args):
    if (
        sys.platform != "linux"
        or not Path("/.dockerenv").is_file()
        or os.getuid() == 0
        or args[:3] != ["timeout", "150s", "xvfb-run"]
        or args[-2] not in MODES
    ):
        return 2
    path = Path("receipt.json")
    if path.exists() or path.is_symlink():
        return 2
    adopt()
    before = denied()
    runtime = (Path.home() / "runtime").lstat()
    environment = dict(os.environ, FOOTWORK_X11_CATALOG_GUARD=f"{runtime.st_dev}:{runtime.st_ino}")
    outcome = subprocess.run(args, check=False, env=environment)
    drained = drain()
    if outcome.returncode or path.is_symlink() or not path.is_file():
        return 3
    pending = json.loads(path.read_bytes())
    if pending.get("record_mode") != args[-2] or pending.get("commit") != args[-1]:
        return 3
    receipt = assess(pending, before=before, after=denied(), drained=drained)
    path.write_text(json.dumps(receipt, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
