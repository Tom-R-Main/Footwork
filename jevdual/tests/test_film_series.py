"""The parent owns a single notice. Each independent child must release before the next."""
import json
import os
import time
from types import SimpleNamespace

import pytest

from evals.film_take import Refused, series
from tests.test_film_take import rehearsal_world


@pytest.mark.parametrize("fault", ["none", "declined", "interrupt", "mark", "orphan", "export", "identity", "from"])
def test_fixed_order_stop_after_any_uncertainty(tmp_path, capsys, monkeypatch, fault):
    events = []
    attempted = []
    root = tmp_path.resolve() / "takes"

    def notice(_script, mode, **kw):
        assert kw["series"] is True
        events.append(mode)
        if mode == "start" and fault == "declined":
            raise Refused("takeover_declined")

    def child(options, deadline, check):
        assert deadline > time.monotonic() and options.starting_mark
        assert options.profile == "natural" and not options.output.exists()
        assert options.output.parent == root and events[0] == "start" and "done" not in events
        check()
        attempted.append(options.output.name)
        events.append(options.output.name)
        report = {"app": options.app, "scenario": options.scenario, "profile": options.profile,
                      "stage": "complete", "recording_finalized": True, "fixture_verified": True, "exported": True,
                      "cleanup": dict(series._CLEAN)}
        if len(attempted) == 2:
            if fault == "interrupt":
                raise Refused("child_interrupted")
            if fault == "mark":
                report.update(error="setup_unreadable", stage="starting_mark")
            if fault == "orphan":
                report["cleanup"]["reservation"] = False
            if fault == "export":
                report["exported"] = False
            if fault == "identity":
                report["scenario"] = "other"
        return report

    monkeypatch.setattr(series, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(series, "notice", notice)
    monkeypatch.setattr(series, "_one", child)
    monkeypatch.setattr(series, "trusted", lambda path, name: path)
    args = ["--helper", "capture-helper", "--takeover", "tools/takeover.sh",
            "--output", str(root), "--execute-live"]
    if fault == "from":
        args.extend(("--first", "harbor-panel"))
    code = series.main(args)
    summary = json.loads(capsys.readouterr().out)
    assert summary == json.loads((root / "series.json").read_text())
    assert summary["attempted"] == attempted
    if fault == "declined":
        assert code == 1 and events == ["start"] and attempted == [] and not summary["returned"]
    else:
        assert summary["returned"] and events == ["start", *attempted, "done"]
        if fault in ("none", "from"):
            assert code == 0 and attempted == list(series.CASES[2 if fault == "from" else 0:])
            assert summary["completed"] == attempted
        else:
            assert code == 1 and attempted == list(series.CASES[:2]) and summary["completed"] == attempted[:1]
    assert series.main(args) == 1
    assert events.count("start") == 1


@pytest.mark.parametrize("fault", ["none", "parent", "expired", "preflight"])
def test_in_process_child_runs_the_real_router_without_duplicating_the_notice(tmp_path, monkeypatch, fault):
    w = rehearsal_world(tmp_path, monkeypatch)
    w.root.mkdir(mode=0o700)
    opts = series._Parser().parse_args([])
    opts.output, opts.helper, opts.app = w.root, w.helper, "harbor"
    opts.profile, opts.scenario, opts.starting_mark = "natural", "visible_filter", False
    if fault == "preflight":
        w.fault = fault
    parent = os.getppid() if fault != "parent" else -1
    series._case(opts, parent, 0 if fault == "expired" else time.monotonic() + 60)
    result = json.loads((w.root / "report.json").read_text())
    assert not any(e.startswith("notice-") for e in w.events)
    if fault in ("parent", "expired"):
        assert result["error"] == "series_expired" and not w.events
    else:
        assert result["cleanup"] == series._CLEAN
        if fault == "preflight":
            assert result["error"] == "preflight_refused" and not w.inputs
        else:
            assert result["stage"] == "complete" and result["exported"] and len(w.inputs) == 1


def test_real_spawn_expired_deadline_reaches_no_desktop_and_exits_cleanly(tmp_path):
    opts = SimpleNamespace(output=tmp_path / "take", app="harbor", scenario="visible_filter",
                           profile="natural", starting_mark=True)
    opts.output.mkdir(mode=0o700)
    child = series.multiprocessing.get_context("spawn").Process(target=series._case, args=(opts, os.getpid(), 0))
    child.start()
    child.join(15)
    assert child.exitcode == 0
    result = json.loads((opts.output / "report.json").read_text())
    assert result["error"] == "series_expired"
    assert not (opts.output / "runtime.json").exists()

