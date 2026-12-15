"""Scratch writes owned by one attempt. No request can choose a filesystem path."""

from __future__ import annotations

import base64
import csv
import hashlib
import io
import json
from pathlib import Path

from .catalog import ORDERS


def report_csv() -> bytes:
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(("Order", "Customer", "Status", "USD"))
    writer.writerows(ORDERS)
    return stream.getvalue().encode()


def _text(value: object) -> str:
    if not isinstance(value, str) or len(value) > 2048:
        raise ValueError("invalid fixture text")
    return value


class Workspace:
    def __init__(self, root: Path):
        self.root = root
        root.mkdir(mode=0o700)
        self.exports = root / "exports"
        self.exports.mkdir()
        self.library = root / "library"
        self.library.mkdir()

    def apply(self, kind: str, value: object) -> dict:
        """Perform a requested local write, returning the saved item for display."""
        if kind == "export":
            filename = "orders.csv"
            if (self.exports / filename).exists():
                filename = f"orders-{len(list(self.exports.iterdir())) + 1}.csv"
            with (self.exports / filename).open("xb") as stream:
                stream.write(report_csv())
            return {"file": filename}
        if kind == "finalize":
            data = base64.b64decode(value, validate=True)
            if not data.startswith(b"\x1aE\xdf\xa3"):
                raise ValueError("invalid fixture video")
            filename = f"take-{len(list(self.library.iterdir())) + 1}.webm"
            with (self.library / filename).open("xb") as stream:
                stream.write(data)
            return {"file": filename}
        if kind == "save-project":
            record = {"name": _text(value["name"]), "city": _text(value["city"])}
        elif kind == "save-note":
            record = {"text": _text(value)}
        elif kind == "move":
            record = {"card": _text(value["card"]), "to": _text(value["to"])}
        else:
            return {}
        path = self.root / f"{len(list(self.root.glob('*.json'))) + 1:04d}.json"
        with path.open("x", encoding="utf-8") as stream:
            json.dump({"kind": kind, **record}, stream)
        return {"record": json.loads(path.read_bytes())}

    def reopen(self) -> dict:
        """Read the saved data again, including any extra files. Ignore no directory entries."""

        def inventory(folder):
            files = {}
            for path in sorted(folder.iterdir()):
                if path.is_symlink() or not path.is_file() or path.stat().st_size > 1_000_000:
                    raise ValueError("unexpected workspace entry")
                data = path.read_bytes()
                files[path.name] = {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
            return files

        records = []
        for path in sorted(self.root.iterdir()):
            if path.is_symlink():
                raise ValueError("unexpected workspace entry")
            if path not in (self.exports, self.library):
                if path.suffix != ".json" or not path.is_file() or path.stat().st_size > 32_768:
                    raise ValueError("unexpected record")
                records.append(json.loads(path.read_bytes()))
        return {"records": records, "exports": inventory(self.exports), "library": inventory(self.library)}
