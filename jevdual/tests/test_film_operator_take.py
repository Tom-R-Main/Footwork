"""The offline CLI and real exporter with a synthetic operator on pipes."""

import contextlib
import hashlib
import json
import os
import sys

import pytest

from evals.film_recorder import RecordingRefused, operator
from evals.film_take import __main__ as main
from evals.film_take import workflow
from tests.test_film_journey import Visit, visit  # noqa: F401
from tests.test_film_recorder_operator import PEER
from tests.test_film_take import read, world  # noqa: F401


def tool(w, **options):
    mcp = w.tmp_path / "capture-mcp"
    mcp.write_text(f"#!{sys.executable} -I\n{PEER}")
    mcp.chmod(0o700)
    # The fake native peer has a deliberately wide, fixed frame bracket.
    config = {"capture": {"capture_stop_host_ticks": 2**57}, **options}
    (w.tmp_path / "peer.json").write_text(json.dumps(config))
    return ["--capture-mcp", str(mcp)]


def original_files(w):
    capture = w.root / "capture"
    marker = read(capture / operator.MARKER)
    binding = read(w.root / "export" / "take-binding.json")
    assert set(os.listdir(capture)) == {operator.MARKER, *(v["name"] for v in marker["files"].values())}
    for role, entry in marker["files"].items():
        assert entry["name"] == marker["operation_id"] + operator.SUFFIXES[role]
        data = (capture / entry["name"]).read_bytes()
        assert hashlib.sha256(data).hexdigest() == entry["sha256"]
        if role != "take":
            key = "media" if role == "video" else role
            assert binding[key + "_sha256"] == entry["sha256"]
    assert not any(step.startswith("helper-") for step in w.events)


def test_operator_on_standalone(world):  # noqa: F811
    w = world
    assert main.main([*w.args(), *tool(w)]) == 0
    assert read(w.root / "report.json")["capture_route"] == "operator"
    original_files(w)


@pytest.mark.parametrize("layout", ["harbor", "folio"])
def test_operator_on_journey(visit, layout, monkeypatch):  # noqa: F811
    w = visit

    @contextlib.contextmanager
    def serving(scenario, *, app, journey):
        assert scenario == "panel_filter" and app == layout and journey is True
        w.page = Visit(w.tmp_path, app, w)
        w.observation = w.page.observation
        yield w.page

    monkeypatch.setattr(main, "serving", serving)
    assert main.main([*w.args("panel_filter", layout), "--journey", *tool(w)]) == 0
    assert len(w.inputs) == 9
    original_files(w)


@pytest.mark.parametrize("fault", ["missing", "unsafe", "probe"])
def test_operator_refuses_before_notice(world, fault):  # noqa: F811
    w = world
    args = w.args()
    opt = tool(w)
    if fault == "probe":
        del args[args.index("--helper"):args.index("--helper") + 2]
        with pytest.raises(SystemExit):
            main.parse([*args, "--preflight-only", *opt])
    else:
        if fault == "missing":
            os.unlink(opt[-1])
        else:
            os.chmod(opt[-1], 0o777)
        assert main.main([*args, *opt]) == 1
    assert not w.events and not w.inputs


@pytest.mark.parametrize("fault", ["journal", "marker", "symlink", "fifo", "directory", "video", "race"])
def test_operator_never_falls_back_after_acceptance(world, monkeypatch, fault):  # noqa: F811
    w = world

    def change(root, *, operator_seal):
        capture = root / "capture"
        files, _ = operator_seal.files(capture)
        if fault == "marker":
            (capture / operator.MARKER).write_bytes(b"{}")
        elif fault == "directory":
            saved = capture.rename(root / "old")
            capture.symlink_to(saved)
        elif fault in ("symlink", "fifo"):
            source = files["frames"]
            saved = source.rename(root / "old")
            if fault == "symlink":
                source.symlink_to(saved)
            else:
                os.mkfifo(source)
        elif fault == "race":
            get = operator.OperatorSeal.files

            def swap(seal, directory):
                result = get(seal, directory)
                files["video"].write_bytes(files["video"].read_bytes() + b"unexpected")
                return result

            monkeypatch.setattr(operator.OperatorSeal, "files", swap)
        else:
            with files["take" if fault == "journal" else "video"].open("ab") as stream:
                stream.write(b" ")
        workflow.export(root, operator_seal=operator_seal)

    monkeypatch.setattr(main, "export", change)
    assert main.main([*w.args(), *tool(w)]) == 1
    report = read(w.root / "report.json")
    assert report["stage"] == "export" and not report["exported"]
    assert not (w.root / "export").exists()
    assert len(w.inputs) == 1 and not any(step.startswith("helper-") for step in w.events)


def test_broken_operator_does_not_launch_helper(world, monkeypatch):  # noqa: F811
    w = world

    def stop(*args, **kwargs):
        raise RecordingRefused("mcp_incompatible")

    monkeypatch.setattr(operator, "record_operator", stop)
    assert main.main([*w.args(), *tool(w)]) == 1
    assert read(w.root / "report.json")["error"] == "mcp_incompatible"
    assert not w.inputs and not (w.root / "capture").exists()
