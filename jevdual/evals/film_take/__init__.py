"""One explicitly authorized local film battery attempt. Importing this package is inert."""

from __future__ import annotations

import json
from pathlib import Path


class Refused(RuntimeError):
    """Only fixed diagnostics cross the operator boundary."""


def require(condition, code: str) -> None:
    if not condition:
        raise Refused(code)


def save(path: Path, value) -> None:
    """Write once inside the private attempt directory, under the command's 077 umask."""
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, allow_nan=False, sort_keys=True)
        stream.write("\n")
