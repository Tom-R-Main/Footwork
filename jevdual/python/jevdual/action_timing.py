"""Optional, command-local timings for the isolated recording worker.

Spans are inclusive and in entry order. Subtract children before summing nested
costs. Use only around sequential operations, never around individual pointer posts.
No arguments, results, page text or exceptions belong in this channel.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import AbstractContextManager, ExitStack, contextmanager, nullcontext
from contextvars import ContextVar
from dataclasses import dataclass

from .pointer_trace import uptime_raw_ns

LABELS = frozenset({
    "bind", "bind.resolve", "bind.holder", "bind.attach",
    "observe", "ready", "targeting", "targeting.authorize", "dispatch", "log",
    "settle", "result", "confirmation", "confirmation.focus", "hold", "release",
    "wait.observe", "wait.measure", "wait.sleep",
    "preflight.load", "preflight.guard", "preflight.bind", "preflight.observe",
    "preflight.step", "preflight.clients", "preflight.policy", "preflight.film",
    "preflight.reservation", "preflight.scroll", "preflight.scene", "preflight.locate",
    "preflight.caption", "preflight.pointer", "preflight.path", "preflight.release",
    "dispatch.pin", "dispatch.approach", "dispatch.scene", "dispatch.scene_after",
    "dispatch.locate", "dispatch.motion", "dispatch.pointer", "dispatch.click",
    "dispatch.scroll", "dispatch.typing",
    "typing.inspect", "typing.pause", "typing.send", "typing.settle", "typing.confirm",
})

Intervals = list[list[str | int]]


@dataclass
class _Collection:
    rows: Intervals | None


_current: ContextVar[_Collection | None] = ContextVar("action_timing", default=None)
_disabled = nullcontext()


@contextmanager
def collect() -> Iterator[Intervals]:
    rows: Intervals = []
    collection = _Collection(rows)
    token = _current.set(collection)
    try:
        yield rows
    finally:
        # A callback may have inherited the command context before teardown.
        collection.rows = None
        _current.reset(token)


def _now() -> int:
    try:
        return uptime_raw_ns()
    except (OSError, ValueError, AttributeError):
        # A missing or failed clock invalidates only the diagnostic.
        return -1


@contextmanager
def _record(rows: Intervals, label: str) -> Iterator[None]:
    if type(label) is not str or label not in LABELS:
        raise ValueError("unknown action timing label")
    row: list[str | int] = [label, _now(), -1]
    rows.append(row)
    try:
        yield
    finally:
        row[2] = _now()


def span(label: str) -> AbstractContextManager[None]:
    collection = _current.get()
    if collection is None or collection.rows is None:
        return _disabled
    return _record(collection.rows, label)


class Phases(ExitStack):
    """Switch adjacent phases in a single try block. Close in its finally."""

    def switch(self, label: str) -> None:
        self.close()
        self.enter_context(span(label))
