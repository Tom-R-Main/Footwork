"""Offline contract tests for the fixture boundary and independent application evidence."""

from __future__ import annotations

import base64
import hashlib
import http.client
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

from evals.film_battery.__main__ import _read, main
from evals.film_battery.catalog import ORDERS, SCENARIOS
from evals.film_battery.handoff import check_files, prepare
from evals.film_battery.oracle import check_effect
from evals.film_battery.server import FRESH_NS, serving
from evals.film_battery.workspace import Workspace, report_csv

REGISTERED = (
    "visible_filter",
    "panel_filter",
    "multi_field",
    "multiline_document",
    "drag_card",
    "nested_menu",
    "map_exploration",
    "export_file",
    "switch_apps",
    "recover_recording",
)


def test_registered_inventory_and_cli(capsys):
    assert main(["list"]) == 0
    catalog = json.loads(capsys.readouterr().out)
    assert tuple(spec["id"] for spec in catalog) == tuple(SCENARIOS) == REGISTERED
    for spec in catalog:
        assert [a["target"] for a in spec["actions"]] == [n for n in spec["targets"] if n != "Doing"]
    default = Path(__file__).resolve().parents[1] / "evals/film_study/scenarios.json"
    path = Path(os.environ.get("FOOTWORK_FILM_SCENARIOS", default))
    if path.exists() or "FOOTWORK_FILM_SCENARIOS" in os.environ:
        tasks = json.loads(path.read_bytes())
        assert tuple(spec["id"] for spec in tasks) == REGISTERED
        # Freeze the operator contract while leaving private answer choices to the study package.
        contract = [{key: task[key] for key in ("id", "setup", "steps", "oracle")} for task in tasks]
        digest = hashlib.sha256(json.dumps(contract, sort_keys=True).encode()).hexdigest()
        assert digest == "c9a09d9a1c18fd74c638eb1be3b47c9fe368d67d1440ba0f0c4b64aae5b680e6"
    assert len(ORDERS) == len({ref for ref, *_ in ORDERS}) == 12
    assert [row[2] for row in ORDERS].count("Open") == 4
    assert [row[2] for row in ORDERS].count("Closed") == 8
    with pytest.raises(SystemExit):
        main(["serve", "multi_field", "--journey"])
    with pytest.raises(SystemExit):
        main(["serve", "panel_filter", "--viewport", "800"])


def test_no_remote_or_arbitrary_urls():
    for url in (
        "https://example.invalid",
        "http://localhost",
        "http://127.0.0.1:80/foo",
        "http://127.0.0.1:80@" + "f" * 32,
        "http://127.0.0.1:80/" + "a" * 32 + "/?query",
    ):
        with pytest.raises(ValueError):
            _read(url, reset=True)


def _request(server, route, *, method="GET", headers=None, body=None):
    connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=2)
    try:
        connection.request(method, route, headers=headers or {}, body=body)
        response = connection.getresponse()
        return response.status, response.headers, response.read()
    finally:
        connection.close()


def test_capability_scope_origin_reset_and_cleanup(capsys):
    with serving("export_file") as server:
        url = server.info()["url"]
        root = server.current.workspace.root.parent
        prefix = f"/{server.current.token}/"
        assert server.server_address[0] == "127.0.0.1"
        assert _request(server, "/")[0] == 404
        for route in ("../", "../evidence", "workspace.py", "scenarios.json", "exports/orders.csv"):
            assert _request(server, prefix + route)[0] == 404
        assert _request(server, prefix, headers={"Host": "example.invalid"})[0] == 404
        code, headers, _ = _request(server, prefix)
        assert code == 200 and headers["Cache-Control"] == "no-store"
        assert "frame-ancestors 'none'" in headers["Content-Security-Policy"]
        assert "microphone=()" in headers["Permissions-Policy"]
        for forged in (
            {},
            {"Origin": "https://example.invalid", "Content-Type": "application/json"},
            {"Origin": server.origin, "Content-Type": "text/plain"},
        ):
            assert _request(server, prefix + "reset", method="POST", body=b"{}", headers=forged)[0] == 403
        assert main(["evidence", url, "--check"]) == 1
        pending = json.loads(capsys.readouterr().out)
        assert pending["before"] is None and not pending["verified"]
        assert main(["reset", url]) == 0
        new = json.loads(capsys.readouterr().out)
        assert new["url"] != url
        assert _request(server, prefix + "evidence")[0] == 404
        assert (
            _request(
                server,
                prefix + "event",
                method="POST",
                body=b"{}",
                headers={"Origin": server.origin, "Content-Type": "application/json"},
            )[0]
            == 404
        )
        assert not _read(new["url"], reset=False)["events"]
    assert not root.exists()


def _packet(seq, kind, value=None):
    selected = seq > 1
    return {
        "seq": seq,
        "ms": 3 * seq,
        "kind": kind,
        "value": value,
        "screen": {
            "active": True,
            "page": 0,
            "view": "orders",
            "app": "harbor",
            "viewport": [1280, 800, 1],
            "data": {
                "rows": [[ref, status] for ref, _, status, _ in ORDERS if not selected or status == "Open"],
                "selection": {"name": "Open", "visible": True} if selected else None,
                "filter": "Open" if selected else "All",
                "panel": 0,
                "headerY": 40,
            },
            "targets": {"Open": {"visible": True}},
            "visible": True,
            "result": "4 open orders" if selected else "12 orders",
        },
    }


def _submit(server, packet):
    return _request(
        server,
        f"/{server.current.token}/event",
        method="POST",
        body=json.dumps(packet),
        headers={"Origin": server.origin, "Content-Type": "application/json"},
    )[0]


def test_gap_replay_or_unsettled_frame_cannot_certify_effect():
    with serving("visible_filter", viewport=(1280, 800)) as server:
        url = server.info()["url"]
        assert _submit(server, _packet(1, "ready")) == 200
        assert _submit(server, _packet(2, "filter", "Open")) == 200
        assert not _read(url, reset=False)["verified"]
        assert _submit(server, _packet(3, "sample")) == 200
        assert _read(url, reset=False)["verified"]
        server.current.seen_ns = time.monotonic_ns() - FRESH_NS
        assert not _read(url, reset=False)["verified"]
        assert _submit(server, _packet(4, "sample")) == 200
        assert _submit(server, _packet(4, "sample")) == 409
        assert not _read(url, reset=False)["verified"]
        reset = _read(url, reset=True)
        assert _submit(server, _packet(1, "ready")) == 200
        assert _submit(server, _packet(3, "sample")) == 409
        assert not _read(reset["url"], reset=False)["verified"]


def test_wrong_viewport_even_if_rows_match():
    with serving("visible_filter", viewport=(900, 720)) as server:
        for packet in [_packet(1, "ready"), _packet(2, "filter", "Open"), _packet(3, "sample")]:
            assert _submit(server, packet) == 200
        report = _read(server.info()["url"], reset=False)
        assert not report["verified"] and not report["checks"]["viewport_requested"]


def test_exact_order_rows_and_visible_effect_are_both_required():
    sample = _packet(2, "filter", "Open")["screen"]
    args = {
        "scenario": "visible_filter",
        "journey": False,
        "app": "harbor",
        "before": _packet(1, "ready")["screen"],
        "after": sample,
        "events": [{"kind": "filter", "value": "Open", "page": 0}],
        "artifacts": {"records": [], "exports": {}, "library": {}},
    }
    assert all(check_effect(**args).values())
    for change in (
        {"visible": False},
        {"active": False},
        {"page": 4},
        {"view": "overview"},
        {"result": "8 closed orders"},
    ):
        assert not all(check_effect(**{**args, "after": sample | change}).values())
    for key in ("before", "after", "artifacts", "events"):
        assert not all(check_effect(**{**args, key: None}).values())
    assert not all(check_effect(**{**args, "events": args["events"] * 2}).values())
    sample["data"]["rows"][0] = sample["data"]["rows"][1]
    assert not check_effect(**args)["filtered_rows"]


def test_scratch_files_are_exclusive_and_reopened(tmp_path):
    workspace = Workspace(tmp_path / "empty")
    workspace.apply("save-note", "Packing list\nBlue folder")
    assert workspace.reopen()["records"] == [{"kind": "save-note", "text": "Packing list\nBlue folder"}]
    workspace.apply("export", "../../not-a-path")
    csv = workspace.exports / "orders.csv"
    assert csv.read_text().splitlines()[0] == "Order,Customer,Status,USD"
    assert len(csv.read_text().splitlines()) == 13
    csv.write_text("tampered")
    workspace.apply("export", "orders.csv")
    assert csv.read_text() == "tampered" and len(workspace.reopen()["exports"]) == 2
    (workspace.exports / "extra").symlink_to(csv)
    with pytest.raises(ValueError):
        workspace.reopen()


def test_pointer_is_bounded_and_never_replaces_an_effect(monkeypatch):
    monkeypatch.setattr("evals.film_battery.server.MAX_POINTS", 2)
    with serving("visible_filter") as server:
        url = server.info()["url"]
        assert _submit(server, _packet(1, "ready")) == 200
        mouse = [
            [4, "pointerdown", 50, 60, 0, 0],
            [5, "pointermove", 51, 61, 0, 0],
            [6, "pointerup", 51, 62, 0, 0],
        ]
        assert _submit(server, {**_packet(2, "sample"), "pointer": mouse, "dropped": 1}) == 200
        assert _submit(server, _packet(3, "sample")) == 200
        report = _read(url, reset=False)
        assert report["page_pointer"]["samples"] == mouse[:2] and report["page_pointer"]["dropped"] == 2
        assert report["checks"]["named_result"] and not report["verified"]
        assert _submit(server, {**_packet(4, "sample"), "pointer": [[12, "key", 1, 2, 0, 0]]}) == 409
        assert not _read(url, reset=False)["checks"]["valid_stream"]


@pytest.mark.parametrize("scenario", ("export_file", "switch_apps"))
def test_handoff_exact_bytes_no_claim_of_native_action(tmp_path, scenario):
    info = prepare(tmp_path, scenario)
    source, destination = Path(info["source"]), Path(info["destination"])
    if scenario == "export_file":
        link = re.search(r'download="orders.csv" href="data:text/csv;base64,([^"]+)"', source.read_text())
        expected = base64.b64decode(link.group(1), validate=True)
        assert expected == report_csv() and not list(destination.parent.iterdir())
    else:
        expected = source.read_bytes()
        assert expected == b"LIME-24" and destination.read_bytes() == b""
    assert not check_files(tmp_path, scenario)["files_match"]
    destination.write_bytes(expected)
    assert check_files(tmp_path, scenario) == {
        "files_match": True,
        "native": "unassessed",
        "capture": "unassessed",
    }
    duplicate = destination.with_suffix(".copy")
    duplicate.write_bytes(expected)
    assert not check_files(tmp_path, scenario)["files_match"]
    duplicate.unlink()
    destination.write_bytes(expected + b"\n")
    assert not check_files(tmp_path, scenario)["files_match"]
    destination.unlink()
    destination.symlink_to(source)
    assert not check_files(tmp_path, scenario)["files_match"]
    destination.unlink()
    destination.write_bytes(expected)
    source.write_bytes(b"changed")
    assert not check_files(tmp_path, scenario)["files_match"]
    with pytest.raises(ValueError):
        prepare(tmp_path, scenario)


def test_native_handoff_cli_stops_without_running_an_app(tmp_path):
    proc = subprocess.run(
        [sys.executable, "-m", "evals.film_battery.handoff", "switch_apps"],
        input=b"\n",
        check=False,
        capture_output=True,
        timeout=5,
        env={**os.environ, "TMPDIR": str(tmp_path)},
    )
    assert proc.returncode == 1
    info, result = map(json.loads, proc.stdout.splitlines())
    assert not result["files_match"] and result["native"] == "unassessed"
    assert not Path(info["source"]).parent.exists()
