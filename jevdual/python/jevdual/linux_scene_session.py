"""Opt-in take-scoped AT-SPI scene session for isolated X11 browser takes.

Outside a session nothing here runs: ``linux_filmed_scene_change`` opens its own
accessibility connection and walks the browser tree on every check, as before.

Inside ``linux_scene_session()`` (or ``FOOTWORK_X11_SCENE_SESSION=1`` with
``enabled=None``), on the thread that entered it, an isolated X11 browser check
uses one accessibility connection for the whole take, next to the persistent
isolated X11 window helper:

* The first check makes the full validated walk (registry, application owner
  and PID, matched top-level frame, unique visible document web area, DocURL,
  closing owner bracket) and only then pins the leaf it found:
  ``PinnedLeaf(bus_unique_name, pid, process_start, window_id,
  accessible_object_path, web_rect, display_layout, x11_desktop, ...)``.
  The connection subscribes to ``NameOwnerChanged`` for the browser's unique
  name and to any AT-SPI event signal on the pinned leaf and frame paths.
* Every later check still reads the X11 window, process incarnation, desktop,
  focus and hit test fresh (unchanged code in ``linux_filmed``), and then probes
  the pinned leaf in one pipelined batch on the held connection: bus id, owner
  and PID of the unique name, frame extents, leaf state, role and extents, and,
  when the check carries a URL, the leaf's DocURL. The same ``linux_ax``
  validators read every reply, and the fresh leaf extents are returned.
* A disagreement on any of those, a changed window identity, layout or
  desktop, an invalidation signal tapped since the pin, or a D-Bus error saying
  the object or name is gone drops the pin, and the same check makes the full
  walk, whose verdict is the check's verdict, exactly as outside a session.
* A transport fault on the held connection (another D-Bus error, EOF, a
  malformed reply, an unsolicited serial, a timeout) closes the connection and
  fails the check closed with the walk's own refusal text; the next check opens
  a new connection and walks. Cancellation closes the connection and
  propagates unchanged.

What a leaf probe cannot see is a second visible web area appearing elsewhere
under the same frame without moving the pinned one: the walk refuses that as
ambiguous. The pin therefore lasts at most ``revalidate_every`` passing leaf
checks (a setting, default ``DEFAULT_REVALIDATE_EVERY``) before the next check
walks again.

Signals are subscribed with ``AddMatch`` only. ``NameOwnerChanged`` always
arrives from the bus daemon; AT-SPI event signals arrive only if the browser
emits them for some registered listener, so they can only make a check do more
work. Safety rests on the fresh probes of every check, never on the signals.
"""

from __future__ import annotations

import contextlib
import os
import re
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from typing import Any, Self

from jevdual import linux_atspi_pipeline, linux_ax, linux_filmed
from jevdual.ax import AXError
from jevdual.coordination import checkpoint
from jevdual.linux_filmed import LinuxFilmedRefusal, Rect

__all__ = [
    "DEFAULT_REVALIDATE_EVERY",
    "SCENE_SESSION_ENV",
    "PersistentLinuxSceneSession",
    "PinnedLeaf",
    "SceneSessionStats",
    "active_scene_session",
    "linux_scene_session",
    "scene_session_enabled",
]

SCENE_SESSION_ENV = "FOOTWORK_X11_SCENE_SESSION"
# Passing leaf checks a pin may answer before the next check makes the full walk again.
DEFAULT_REVALIDATE_EVERY = 20

_DBUS_IFACE = "org.freedesktop.DBus"
# Error replies that say the pinned object or name no longer exists: the pin is stale, not the bus.
_OBJECT_GONE_ERRORS = frozenset({
    "org.freedesktop.DBus.Error.UnknownObject",
    "org.freedesktop.DBus.Error.UnknownMethod",
    "org.freedesktop.DBus.Error.UnknownInterface",
    "org.freedesktop.DBus.Error.NameHasNoOwner",
    "org.freedesktop.DBus.Error.ServiceUnknown",
})
_UNIQUE_NAME = re.compile(r":[0-9]+\.[0-9]+")
_OBJECT_PATH = re.compile(r"/(?:[A-Za-z0-9_]+(?:/[A-Za-z0-9_]+)*)?")
_SHOWN = linux_filmed._STATE_SHOWING | linux_filmed._STATE_VISIBLE


def scene_session_enabled() -> bool:
    """Read the session opt-in; an unknown flag value refuses."""
    flag = os.environ.get(SCENE_SESSION_ENV, "").strip()
    if flag not in ("", "0", "1"):
        raise LinuxFilmedRefusal("linux_web_area_unavailable", f"{SCENE_SESSION_ENV} must be '0' or '1'")
    return flag == "1"


def active_scene_session() -> PersistentLinuxSceneSession | None:
    """The session entered on this thread and still open, or None."""
    return linux_filmed._active_scene_session()


@dataclass(frozen=True)
class PinnedLeaf:
    """A web-area leaf pinned only after a full validated walk; every use re-probes it."""

    bus_identity: str
    bus_unique_name: str
    pid: int
    process_start: str
    window_id: int
    accessible_object_path: str
    frame_path: str
    web_rect: Rect
    window: Rect
    client: Rect
    decorated: Rect | None
    display_layout: tuple[tuple[Any, ...], ...]
    x11_desktop: int | None
    doc_url_supported: bool


@dataclass
class SceneSessionStats:
    """Counters for one session; no arguments, replies or page content are kept."""

    opens: int = 0
    closes: int = 0
    full_walks: int = 0
    leaf_checks: int = 0
    leaf_passes: int = 0
    pins: int = 0
    signals: int = 0
    transport_refusals: int = 0
    dropped: Counter = field(default_factory=Counter)
    pipeline: linux_atspi_pipeline.PipelineStats = field(default_factory=linux_atspi_pipeline.PipelineStats)

    def to_dict(self) -> dict[str, Any]:
        return {
            "opens": self.opens,
            "closes": self.closes,
            "full_walks": self.full_walks,
            "leaf_checks": self.leaf_checks,
            "leaf_passes": self.leaf_passes,
            "pins": self.pins,
            "signals": self.signals,
            "transport_refusals": self.transport_refusals,
            "dropped": dict(sorted(self.dropped.items())),
            "pipeline": {
                "batches": self.pipeline.batches,
                "requests": self.pipeline.requests,
                "waits": self.pipeline.waits,
                "max_in_flight": self.pipeline.max_in_flight,
                "unrelated": self.pipeline.unrelated,
            },
        }


class _TappedConnection:
    """The held Jeepney connection with every received signal shown to the session.

    ``send_and_get_reply`` is rebuilt on ``send`` and ``receive`` so that signals
    arriving before a synchronous reply are seen, not dropped by Jeepney's filters.
    Anything but a clean reply or a D-Bus error reply marks the connection broken.
    """

    def __init__(self, raw: Any, tap: Callable[[Any], None]) -> None:
        self._raw = raw
        self._tap = tap
        self.broken = False

    @property
    def outgoing_serial(self) -> Any:
        return self._raw.outgoing_serial

    def send(self, message: Any, serial: int | None = None) -> Any:
        try:
            return self._raw.send(message, serial=serial)
        except BaseException:
            self.broken = True
            raise

    def receive(self, *, timeout: float | None = None) -> Any:
        try:
            message = self._raw.receive(timeout=timeout)
        except BaseException:
            self.broken = True
            raise
        _, _, _, types, _ = linux_atspi_pipeline._jeepney()
        try:
            signal = message.header.message_type == types.signal
        except AttributeError:
            signal = False
        if signal:
            self._tap(message)
        return message

    def send_and_get_reply(self, message: Any, *, timeout: float | None = None) -> Any:
        _, _, fields, types, _ = linux_atspi_pipeline._jeepney()
        if self.broken:
            raise ConnectionError("the held accessibility connection is broken")
        serial = next(self.outgoing_serial)
        self.send(message, serial=serial)
        deadline = time.monotonic() + (timeout if timeout is not None else linux_ax._TIMEOUT)
        unrelated = 0
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                self.broken = True
                raise TimeoutError("an accessibility reply did not arrive in time")
            reply = self.receive(timeout=left)
            try:
                kind = reply.header.message_type
                reply_to = reply.header.fields.get(fields.reply_serial)
            except Exception as exc:
                self.broken = True
                raise ValueError("the accessibility reply is unreadable") from exc
            if kind in (types.method_return, types.error):
                if reply_to == serial:
                    return reply
                self.broken = True
                raise ValueError("an unexpected accessibility reply arrived")
            unrelated += 1
            if unrelated > linux_atspi_pipeline.MAX_UNRELATED:
                self.broken = True
                raise ValueError("too many unrelated accessibility messages")

    def close(self) -> None:
        self._raw.close()


class _SessionBus(linux_filmed._PipelinedViewportBus):
    """The pipelined, owner-bracketed viewport bus held open for one take.

    Each observation borrows it: the deadline and owner bracket restart, the
    connection does not.
    """

    def __init__(self, tap: Callable[[Any], None], stats: linux_atspi_pipeline.PipelineStats) -> None:
        super().__init__()
        self._tap = tap
        self._session_stats = stats
        self.matches: set[str] = set()

    def open(self) -> Self:
        self.__enter__()
        self.pipeline_stats = self._session_stats
        self.connection = _TappedConnection(self.connection, self._tap)
        return self

    def healthy(self) -> bool:
        return self.connection is not None and not self._broken and not self.connection.broken

    def begin(self) -> None:
        if not self.healthy():
            raise AXError("accessibility_reply_unavailable", "the held accessibility connection is unavailable")
        self.deadline = time.monotonic() + linux_ax._DEADLINE
        self._owners = {}

    def add_match(self, rule: str) -> None:
        address, method_call, _, _, unwrap = linux_atspi_pipeline._jeepney()
        timeout = min(linux_ax._TIMEOUT, self.deadline - time.monotonic())
        if timeout <= 0:
            raise AXError("accessibility_timeout", "the bounded accessibility operation expired")
        try:
            message = method_call(address(linux_ax._DBUS[1], bus_name=linux_ax._DBUS[0], interface=_DBUS_IFACE),
                                  "AddMatch", signature="s", body=(rule,))
            unwrap(self.connection.send_and_get_reply(message, timeout=timeout))
        except Exception as exc:
            raise AXError("accessibility_reply_unavailable", "the invalidation subscription failed") from exc

    def close(self) -> None:
        self.__exit__(None, None, None)
        self.matches = set()


class _Borrow:
    """Lend the held bus to one ``linux_filmed`` walk, opening it on first use."""

    def __init__(self, session: PersistentLinuxSceneSession) -> None:
        self._session = session

    def __enter__(self) -> _SessionBus:
        bus = self._session._ensure_bus()
        bus.begin()
        return bus

    def __exit__(self, exc_type: type[BaseException] | None, _exc: BaseException | None, _tb: object) -> bool:
        bus = self._session._bus
        if bus is not None and (
            not bus.healthy()
            or (exc_type is not None and not issubclass(exc_type, (AXError, LinuxFilmedRefusal)))
        ):
            self._session._discard_connection("connection")
        return False


class PersistentLinuxSceneSession:
    """Take-scoped persistent accessibility connection and pinned web-area leaf.

    Serializes held-bus access with an internal lock so worker ``asyncio.to_thread``
    scene checks and multi-thread capture observers share one open session safely.
    Once exited, any stale reference or copied context sees ``usable() == False`` and
    falls back to the unchanged per-check walk.
    """

    def __init__(self, *, x11_helper: bool = True, revalidate_every: int = DEFAULT_REVALIDATE_EVERY) -> None:
        if type(x11_helper) is not bool:
            raise ValueError("x11_helper must be a bool")
        if type(revalidate_every) is not int or revalidate_every < 1:
            raise ValueError("revalidate_every must be a positive integer")
        self.stats = SceneSessionStats()
        self._lock = threading.Lock()
        self._x11_helper = x11_helper
        self._revalidate_every = revalidate_every
        self._pin_passes = 0
        self._bus: _SessionBus | None = None
        self._pin: PinnedLeaf | None = None
        self._pending: PinnedLeaf | None = None
        self._invalid: str | None = None
        self._token: Any = None
        self._open = False
        self._used = False
        self._stack = contextlib.ExitStack()

    @property
    def pin(self) -> PinnedLeaf | None:
        with self._lock:
            return self._pin

    @property
    def connected(self) -> bool:
        with self._lock:
            return self._bus is not None

    def usable(self) -> bool:
        return self._open

    @contextlib.contextmanager
    def bind(self) -> Iterator[Self]:
        """Bind this open session into the current context (e.g. a fresh worker context or observer thread)."""
        if not self.usable():
            raise LinuxFilmedRefusal("linux_web_area_unavailable", "the scene session is not open")
        token = linux_filmed._SCENE_SESSION.set(self)
        try:
            yield self
        finally:
            with contextlib.suppress(ValueError):
                linux_filmed._SCENE_SESSION.reset(token)

    def __enter__(self) -> Self:
        with self._lock:
            if self._used:
                raise RuntimeError("a scene session is entered once")
            self._used = True
        try:
            if self._x11_helper and linux_ax._active_x11_helper() is None:
                self._stack.enter_context(linux_ax.x11_window_context())
            self._token = linux_filmed._SCENE_SESSION.set(self)
        except BaseException:
            self._stack.close()
            raise
        self._open = True
        return self

    def __exit__(self, *_args: object) -> None:
        self._open = False
        try:
            if self._token is not None:
                # From another context the variable stays set, but a closed session is never used.
                with contextlib.suppress(ValueError):
                    linux_filmed._SCENE_SESSION.reset(self._token)
                self._token = None
        finally:
            try:
                with self._lock:
                    self._discard_connection("session_closed")
            finally:
                self._stack.close()

    # -- the check -----------------------------------------------------------------------------

    def web_area(
        self,
        pid: int,
        window_id: int,
        reading: linux_filmed._WindowReading,
        *,
        url: str | None = None,
    ) -> Rect:
        """Return the fresh web-area rect for this check, or raise the walk's refusal."""
        if not self.usable():
            raise LinuxFilmedRefusal("linux_web_area_unavailable", "the scene session is not open")
        checkpoint()
        with self._lock:
            if not self._open:
                raise LinuxFilmedRefusal("linux_web_area_unavailable", "the scene session is not open")
            checkpoint()
            try:
                pin = self._pin
                if pin is not None:
                    reason = self._invalid or self._mismatch(pin, pid, window_id, reading)
                    if reason is None and self._pin_passes >= self._revalidate_every:
                        reason = "revalidate"
                    if reason is None:
                        rect = self._leaf(pin, reading, url)
                        if rect is not None:
                            return rect
                    else:
                        self._drop(reason)
                return self._walk(pid, window_id, reading, url)
            except LinuxFilmedRefusal:
                raise
            except BaseException:
                self._discard_connection("interrupted")
                raise

    def _mismatch(self, pin: PinnedLeaf, pid: int, window_id: int,
                  reading: linux_filmed._WindowReading) -> str | None:
        close = linux_filmed._rects_close
        if reading.basis != "x11_isolated":
            return "basis"
        if pid != pin.pid or window_id != pin.window_id:
            return "identity"
        if reading.process_start != pin.process_start:
            return "process_start"
        if reading.display_layout != pin.display_layout:
            return "display_layout"
        if reading.x11_desktop != pin.x11_desktop:
            return "x11_desktop"
        if not (close(reading.window, pin.window) and close(reading.client, pin.client)):
            return "window"
        if (reading.decorated is None) != (pin.decorated is None) or (
            reading.decorated is not None and pin.decorated is not None
            and not close(reading.decorated, pin.decorated)
        ):
            return "window"
        return None

    def _leaf(self, pin: PinnedLeaf, reading: linux_filmed._WindowReading, url: str | None) -> Rect | None:
        """Probe the pinned leaf fresh; its rect, None to make the walk decide, or a refusal."""
        bus = self._bus
        if bus is None or not bus.healthy():
            self._drop("connection")
            return None
        self.stats.leaf_checks += 1
        request = linux_atspi_pipeline.Request
        name = pin.bus_unique_name
        web = (name, pin.accessible_object_path)
        frame = (name, pin.frame_path)
        batched_url = bool(url) and pin.doc_url_supported
        requests = [
            request(linux_ax._DBUS, _DBUS_IFACE, "GetId"),
            request(linux_ax._DBUS, _DBUS_IFACE, "GetNameOwner", "s", (name,)),
            request(linux_ax._DBUS, _DBUS_IFACE, "GetConnectionUnixProcessID", "s", (name,)),
            request(frame, linux_ax._ACCESSIBLE, "GetState"),
            request(frame, linux_ax._COMPONENT, "GetExtents", "u", (0,)),
            request(web, linux_ax._ACCESSIBLE, "GetState"),
            request(web, linux_ax._ACCESSIBLE, "GetRoleName"),
            request(web, linux_ax._COMPONENT, "GetExtents", "u", (0,)),
        ]
        if batched_url:
            requests.append(request(web, linux_filmed._DOCUMENT_IFACE, "GetAttributeValue", "s", ("DocURL",)))
        try:
            bus.begin()
            replies = bus.call_many(requests)
        except AXError as exc:
            self._discard_connection("connection")
            if getattr(exc.__cause__, "name", None) in _OBJECT_GONE_ERRORS:
                self.stats.dropped["object_gone"] += 1
                return None
            self.stats.transport_refusals += 1
            raise LinuxFilmedRefusal(
                "linux_web_area_unavailable", f"AT-SPI web area query failed ({exc.reason})"
            ) from exc
        reason, rect = self._disagreement(pin, bus, reading, replies, url if batched_url else None)
        if reason is None and url and not batched_url:
            # DocURL support was not learnt at the pin: read it as the walk does, synchronously.
            try:
                doc_url = linux_filmed._read_web_area_doc_url(bus, web)
            except LinuxFilmedRefusal:
                if not bus.healthy():
                    self._discard_connection("connection")
                else:
                    self._drop("doc_url_unavailable")
                raise
            if doc_url is not None and doc_url.split("#", 1)[0] != url.split("#", 1)[0]:
                reason = "doc_url_changed"
            elif doc_url is not None and reason is None:
                self._pin = pin = replace(pin, doc_url_supported=True)
        if reason is None and self._invalid is not None:
            reason = self._invalid
        if reason == "bus_changed":
            # The held connection itself no longer names this bus: walk on a new one, as a fresh check would.
            self._discard_connection(reason)
            return None
        if reason is not None:
            self._drop(reason)
            return None
        self.stats.leaf_passes += 1
        self._pin_passes += 1
        return rect

    def _disagreement(self, pin: PinnedLeaf, bus: _SessionBus, reading: linux_filmed._WindowReading,
                      replies: list[tuple], url: str | None) -> tuple[str | None, Rect | None]:
        replies_for = linux_filmed._Replies
        close = linux_filmed._rects_close
        web = (pin.bus_unique_name, pin.accessible_object_path)
        frame = (pin.bus_unique_name, pin.frame_path)
        try:
            if replies[0] != (bus.identity,) or bus.identity != pin.bus_identity:
                return "bus_changed", None
            if replies[1] != (pin.bus_unique_name,):
                return "owner_changed", None
            if replies[2] != (pin.pid,):
                return "pid_changed", None
            linux_ax._state(replies_for(GetState=replies[3]), frame)
            frame_rect = linux_filmed._frame_to_rect(linux_ax._frame(replies_for(GetExtents=replies[4]), frame))
            if not linux_filmed._valid_rect(frame_rect) or not (
                close(frame_rect, reading.window, tol=2.0)
                or close(frame_rect, reading.client, tol=2.0)
                or (reading.decorated is not None and close(frame_rect, reading.decorated, tol=2.0))
            ):
                return "frame_changed", None
            state = linux_ax._state(replies_for(GetState=replies[5]), web)
            if state & _SHOWN != _SHOWN:
                return "leaf_hidden", None
            if linux_ax._role(replies_for(GetRoleName=replies[6]), web) not in linux_filmed._WEB_AREA_ROLES:
                return "leaf_role", None
            rect = linux_filmed._frame_to_rect(linux_ax._frame(replies_for(GetExtents=replies[7]), web))
            if not linux_filmed._valid_rect(rect) or not linux_filmed._rect_contains(reading.window, rect):
                return "leaf_outside", None
            if not close(rect, pin.web_rect):
                return "leaf_moved", None
            if url is not None:
                reply = replies[8]
                if (not isinstance(reply, tuple) or len(reply) != 1 or not isinstance(reply[0], str)
                        or not reply[0].strip()):
                    return "doc_url_unavailable", None
                if reply[0].strip().split("#", 1)[0] != url.split("#", 1)[0]:
                    return "doc_url_changed", None
        except AXError as exc:
            return f"leaf_invalid_{exc.reason}", None
        return None, rect

    def _walk(self, pid: int, window_id: int, reading: linux_filmed._WindowReading, url: str | None) -> Rect:
        self.stats.full_walks += 1
        self._invalid = None
        found = linux_filmed._web_area_observation(pid, reading, bus_factory=lambda: _Borrow(self), url=url)
        self._try_pin(pid, window_id, reading, found, url)
        return found.web_rect

    def _try_pin(self, pid: int, window_id: int, reading: linux_filmed._WindowReading,
                 found: linux_filmed._WebAreaObservation, url: str | None) -> None:
        bus = self._bus
        name, web_path = found.web_ref
        frame_name, frame_path = found.frame_ref
        if (bus is None or not bus.healthy() or found.bus_identity != bus.identity
                or reading.basis != "x11_isolated" or frame_name != name
                or not _UNIQUE_NAME.fullmatch(name)
                or not _OBJECT_PATH.fullmatch(web_path) or not _OBJECT_PATH.fullmatch(frame_path)):
            return
        candidate = PinnedLeaf(
            bus_identity=bus.identity,
            bus_unique_name=name,
            pid=pid,
            process_start=reading.process_start,
            window_id=window_id,
            accessible_object_path=web_path,
            frame_path=frame_path,
            web_rect=found.web_rect,
            window=reading.window,
            client=reading.client,
            decorated=reading.decorated,
            display_layout=reading.display_layout,
            x11_desktop=reading.x11_desktop,
            doc_url_supported=bool(url) and found.doc_url is not None,
        )
        rules = (
            (f"type='signal',sender='{_DBUS_IFACE}',interface='{_DBUS_IFACE}',"
             f"member='NameOwnerChanged',arg0='{name}'"),
            f"type='signal',sender='{name}',path='{web_path}'",
            f"type='signal',sender='{name}',path='{frame_path}'",
        )
        self._pending = candidate
        try:
            bus.begin()
            for rule in rules:
                if rule not in bus.matches:
                    bus.add_match(rule)
                    bus.matches.add(rule)
        except AXError:
            if not bus.healthy():
                self._discard_connection("connection")
            return
        finally:
            self._pending = None
        if self._invalid is not None:
            self.stats.dropped[self._invalid] += 1
            self._invalid = None
            return
        self._pin = candidate
        self._pin_passes = 0
        self.stats.pins += 1

    # -- invalidation and lifecycle -------------------------------------------------------------

    def _tap(self, message: Any) -> None:
        self.stats.signals += 1
        pin = self._pin or self._pending
        if pin is None:
            return
        try:
            _, _, fields, _, _ = linux_atspi_pipeline._jeepney()
            header = message.header.fields
            sender, path = header.get(fields.sender), header.get(fields.path)
            interface, member = header.get(fields.interface), header.get(fields.member)
            body = message.body
        except (AttributeError, TypeError):
            self._invalidate("signal_unreadable")
            return
        if interface == _DBUS_IFACE and member == "NameOwnerChanged":
            if isinstance(body, tuple) and body and body[0] == pin.bus_unique_name:
                self._invalidate("name_owner_changed")
            return
        if interface == "org.freedesktop.DBus.Local":
            self._invalidate("disconnected")
            return
        if (sender == pin.bus_unique_name and path in (pin.accessible_object_path, pin.frame_path)
                and isinstance(interface, str) and interface.startswith("org.a11y.atspi.Event.")):
            self._invalidate(f"event_{member}")

    def _invalidate(self, reason: str) -> None:
        if self._invalid is None:
            self._invalid = reason

    def _drop(self, reason: str) -> None:
        if self._pin is not None:
            self.stats.dropped[reason] += 1
        self._pin = None
        self._invalid = None

    def _ensure_bus(self) -> _SessionBus:
        if self._bus is None:
            bus = _SessionBus(self._tap, self.stats.pipeline)
            bus.open()
            self._bus = bus
            self.stats.opens += 1
        return self._bus

    def _discard_connection(self, reason: str) -> None:
        self._drop(reason)
        bus, self._bus = self._bus, None
        if bus is not None:
            self.stats.closes += 1
            bus.close()


@contextlib.contextmanager
def linux_scene_session(
    *,
    enabled: bool | None = None,
    x11_helper: bool = True,
    revalidate_every: int = DEFAULT_REVALIDATE_EVERY,
) -> Iterator[PersistentLinuxSceneSession | None]:
    """Hold one accessibility connection and a pinned web-area leaf for one take.

    ``enabled=None`` reads ``FOOTWORK_X11_SCENE_SESSION`` ('1' enables, '' or '0'
    disables, anything else refuses). Disabled, it yields None with no side
    effects. ``x11_helper`` also enters the persistent isolated X11 window helper
    when none is active.
    """
    if enabled is None:
        enabled = scene_session_enabled()
    elif type(enabled) is not bool:
        raise ValueError("enabled must be a bool or None")
    if not enabled:
        yield None
        return
    with PersistentLinuxSceneSession(x11_helper=x11_helper, revalidate_every=revalidate_every) as session:
        yield session
