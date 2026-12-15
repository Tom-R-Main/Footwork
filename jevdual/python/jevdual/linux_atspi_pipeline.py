"""Bounded pipelined D-Bus method calls on one blocking Jeepney connection.

Up to ``window`` method calls are sent before their replies are read; each
reply is matched to its request by the D-Bus reply serial. Nothing is cached
or reordered for the caller: every request goes to the live connection and
every reply body is returned, in request order, to the caller's own
validators. An error reply, an unknown or repeated reply serial, a malformed
body, an expired wait, too many unrelated messages or a transport without
the Jeepney blocking API fails the whole batch. Nothing is retried or
skipped. After a failure the connection may still hold replies in flight and
must not carry another call.

Jeepney 0.9 blocking API used: ``DBusConnection.outgoing_serial`` (the
serial counter ``send_and_get_reply`` also draws from), ``send(message,
serial=...)`` and ``receive(timeout=...)``; ``Message.header.message_type``
and ``header.fields[HeaderFields.reply_serial]``; ``wrappers.unwrap_msg``.
"""

from __future__ import annotations

import time
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from jevdual.ax import AXError

DEFAULT_WINDOW = 32
MAX_WINDOW = 128
MAX_UNRELATED = 64


@dataclass(frozen=True)
class Request:
    ref: tuple[str, str]
    interface: str
    method: str
    signature: str = ""
    body: tuple = ()


@dataclass
class PipelineStats:
    """Aggregate counters for one connection; no arguments or replies are kept."""

    batches: int = 0
    requests: int = 0
    waits: int = 0
    max_in_flight: int = 0
    unrelated: int = 0
    methods: Counter = field(default_factory=Counter)


def _jeepney() -> tuple[Any, Any, Any, Any, Any]:
    from jeepney import DBusAddress, new_method_call
    from jeepney.low_level import HeaderFields, MessageType
    from jeepney.wrappers import unwrap_msg

    return DBusAddress, new_method_call, HeaderFields, MessageType, unwrap_msg


def _unavailable(reason: str) -> AXError:
    return AXError("accessibility_reply_unavailable", reason)


def call_many(
    connection: Any,
    requests: Sequence[Request],
    *,
    deadline: float,
    timeout: float,
    window: int = DEFAULT_WINDOW,
    poll: Callable[[], None] = lambda: None,
    stats: PipelineStats | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> list[tuple]:
    """Send ``requests`` with at most ``window`` in flight and return each reply body.

    Each request must be answered within ``timeout`` of being sent and before
    ``deadline``. ``poll`` runs before every send and may raise (cancellation);
    its exception propagates unchanged.
    """
    if type(window) is not int or not 1 <= window <= MAX_WINDOW:
        raise AXError("accessibility_unavailable", "the pipelined window is outside its bound")
    if not requests:
        return []
    try:
        address_type, method_call, header_fields, message_type, unwrap = _jeepney()
    except Exception as exc:
        raise AXError("accessibility_unavailable", "Jeepney is unavailable for pipelined calls") from exc
    serials = getattr(connection, "outgoing_serial", None)
    send = getattr(connection, "send", None)
    receive = getattr(connection, "receive", None)
    if serials is None or not callable(send) or not callable(receive):
        raise AXError("accessibility_unavailable", "the connection does not support pipelined calls")
    replies = (message_type.method_return, message_type.error)
    stats = stats if stats is not None else PipelineStats()
    stats.batches += 1

    results: list[tuple | None] = [None] * len(requests)
    pending: dict[int, tuple[int, float]] = {}
    answered: set[int] = set()
    sent = 0
    unrelated = 0
    while sent < len(requests) or pending:
        while sent < len(requests) and len(pending) < window:
            poll()
            now = clock()
            if deadline - now <= 0:
                raise AXError("accessibility_timeout", "the bounded accessibility operation expired")
            request = requests[sent]
            try:
                message = method_call(
                    address_type(request.ref[1], bus_name=request.ref[0], interface=request.interface),
                    request.method, signature=request.signature, body=request.body,
                )
                serial = next(serials)
                if type(serial) is not int or serial in pending or serial in answered:
                    raise ValueError("the connection reused a serial")
                send(message, serial=serial)
            except Exception as exc:
                raise _unavailable("an accessibility request could not be sent") from exc
            pending[serial] = (sent, now)
            stats.requests += 1
            stats.methods[request.method] += 1
            stats.max_in_flight = max(stats.max_in_flight, len(pending))
            sent += 1
        oldest = min(sent_at for _, sent_at in pending.values())
        left = min(oldest + timeout, deadline) - clock()
        if left <= 0:
            raise _unavailable("an accessibility reply did not arrive in time")
        stats.waits += 1
        try:
            message = receive(timeout=left)
            kind = message.header.message_type
            reply_to = message.header.fields.get(header_fields.reply_serial)
        except Exception as exc:
            raise _unavailable("the accessibility reply is unavailable") from exc
        if kind not in replies:
            unrelated += 1
            stats.unrelated += 1
            if unrelated > MAX_UNRELATED:
                raise _unavailable("too many unrelated accessibility messages")
            continue
        entry = pending.pop(reply_to, None) if type(reply_to) is int else None
        if entry is None:
            raise _unavailable("an unexpected accessibility reply arrived")
        answered.add(reply_to)
        try:
            body = unwrap(message)
        except Exception as exc:
            raise _unavailable("the accessibility reply is unavailable") from exc
        if not isinstance(body, tuple) or not body:
            raise _unavailable("the accessibility method reply is malformed")
        results[entry[0]] = body
    if any(result is None for result in results):
        raise _unavailable("an accessibility reply is missing")
    return results  # type: ignore[return-value]
