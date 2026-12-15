"""Prepare optional disposable files for an authorized native rehearsal. Launch nothing."""

from __future__ import annotations

import argparse
import base64
import json
import tempfile
from pathlib import Path

from .workspace import report_csv


def _materials(scenario):
    if scenario == "switch_apps":
        return "invoice.txt", b"LIME-24", "note.txt", b"LIME-24"
    if scenario != "export_file":
        raise ValueError("unknown handoff")
    csv = report_csv()
    page = f"""<!doctype html>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>Orders · Local report</title>
<style>
body {{max-width:36rem;margin:8vh auto;font:20px/1.6 system-ui;color:#183945;background:#f0f5f7}}
details {{background:white;border-radius:12px;padding:1rem 1.5rem}}
summary {{cursor:pointer;font-weight:600}} a {{color:#00655b}}
</style>
<h1>Order report</h1><p>12 orders · 4 open · 8 closed</p>
<details><summary>Export</summary>
<a download="orders.csv" href="data:text/csv;base64,{base64.b64encode(csv).decode()}">CSV</a>
</details>"""
    return "report.html", page.encode(), "orders.csv", csv


def prepare(folder: Path, scenario: str):
    source, initial, destination, _ = _materials(scenario)
    if folder.is_symlink() or any(folder.iterdir()):
        raise ValueError("empty private scratch directory required")
    with (folder / source).open("xb") as stream:
        stream.write(initial)
    output = folder / "output"
    output.mkdir(mode=0o700)
    if scenario == "switch_apps":
        (output / destination).touch()
    return {"scenario": scenario, "source": str(folder / source), "destination": str(output / destination)}


def check_files(folder: Path, scenario: str):
    """Read only the expected regular files in this run's private tree."""
    source, initial, destination, expected = _materials(scenario)
    output = folder / "output"

    def exact(path, content):
        return (
            not path.is_symlink()
            and path.is_file()
            and path.stat().st_nlink == 1
            and path.stat().st_size == len(content)
            and path.read_bytes() == content
        )

    try:
        matched = (
            not folder.is_symlink()
            and set(folder.iterdir()) == {folder / source, output}
            and exact(folder / source, initial)
            and not output.is_symlink()
            and list(output.iterdir()) == [output / destination]
            and exact(output / destination, expected)
        )
    except OSError:
        matched = False
    return {"files_match": matched, "native": "unassessed", "capture": "unassessed"}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", choices=("export_file", "switch_apps"))
    args = parser.parse_args(argv)
    with tempfile.TemporaryDirectory(prefix="film-handoff-") as path:
        folder = Path(path)
        print(json.dumps(prepare(folder, args.scenario)), flush=True)
        try:
            input()  # the operator closes the scratch windows and signals that file checks may begin
        except (EOFError, KeyboardInterrupt):
            return 2
        result = check_files(folder, args.scenario)
        print(json.dumps(result))
        return 0 if result["files_match"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
