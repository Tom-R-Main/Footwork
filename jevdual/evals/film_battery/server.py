"""One ephemeral attempt per loopback server. Reads never perform an action."""

from __future__ import annotations

import hashlib
import json
import math
import secrets
import tempfile
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .catalog import APPS, ORDERS, describe
from .oracle import check_effect
from .workspace import Workspace

ASSETS = {
    "": ("index.html", "text/html"),
    "style.css": ("style.css", "text/css"),
    "app.js": ("app.js", "text/javascript"),
    "media.js": ("media.js", "text/javascript"),
}
MAX_BODY = 1_000_000
MAX_EVENTS = 1024
MAX_POINTS = 8192
FRESH_NS = 3_000_000_000


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


class Attempt:
    def __init__(self, root, descriptor, app, viewport):
        self.token = secrets.token_hex(16)
        self.descriptor = descriptor
        self.app = app
        self.viewport = viewport
        self.workspace = Workspace(root / self.token)
        self.events = []
        self.points = []
        self.dropped = 0
        self.before = self.after = None
        self.sequence = self.seen_ns = self.browser_ms = 0
        self.stable = self.invalid = False
        self.assets = {
            name: ((Path(__file__).parent / file).read_bytes(), mime) for name, (file, mime) in ASSETS.items()
        }
        self.revision = hashlib.sha256(
            _json(ORDERS) + b"".join(body for body, _ in self.assets.values())
        ).hexdigest()

    def _pointer(self, packet):
        batch, dropped = packet.get("pointer", []), packet.get("dropped", 0)
        if type(dropped) is not int or dropped < 0 or not isinstance(batch, list) or len(batch) > 512:
            raise ValueError("invalid pointer batch")
        for ms, kind, x, y, dx, dy in batch:
            if (
                kind not in ("pointerdown", "pointermove", "pointerup", "pointercancel", "wheel")
                or any(type(n) not in (float, int) or not math.isfinite(n) for n in (ms, x, y, dx, dy))
                or not self.browser_ms <= ms <= packet["ms"]
            ):
                raise ValueError("invalid page observation")
        limit = min(MAX_POINTS - len(self.points), len(batch))
        self.points.extend(batch[:limit])
        self.dropped += dropped + len(batch) - limit

    def accept(self, packet):
        seq, ms = packet["seq"], packet["ms"]
        kind, value, screen = packet["kind"], packet["value"], packet["screen"]
        if (
            self.invalid
            or type(seq) is not int
            or seq != self.sequence + 1
            or type(ms) not in (int, float)
            or not math.isfinite(ms)
            or ms < self.browser_ms
            or not isinstance(kind, str)
            or not isinstance(screen, dict)
            or (kind == "ready") != (self.sequence == 0)
            or len(self.events) >= MAX_EVENTS
        ):
            raise ValueError("invalid observation stream")
        _json(packet)  # reject non-finite numbers throughout the packet before any write
        self._pointer(packet)
        self.sequence, self.seen_ns, self.browser_ms = seq, time.monotonic_ns(), ms
        self.stable = kind == "sample" and screen == self.after
        self.after = screen
        if kind == "ready":
            self.before = screen
            return {}
        if kind == "sample":
            return {}
        reply = self.workspace.apply(kind, value)
        event = {
            "kind": kind,
            "value": value,
            "seq": seq,
            "browser_ms": ms,
            "received_ns": self.seen_ns,
            "page": screen["page"],
        }
        if kind in ("navigate", "filter"):
            event["screen"] = screen
        if kind == "panel":
            event["closed_visible"] = screen["targets"].get("Closed", {}).get("visible", False)
        if kind == "failed-start":
            event["files"] = len(self.workspace.reopen()["library"])
        if kind == "finalize":
            event["value"] = reply["file"]
            event["clip_sha256"] = self.workspace.reopen()["library"][reply["file"]]["sha256"]
        self.events.append(event)
        return reply

    def evidence(self):
        try:
            artifacts = self.workspace.reopen()
        except (OSError, ValueError):
            artifacts = None
        scenario = self.descriptor["id"]
        journey = self.descriptor["journey"]
        checks = check_effect(
            scenario=scenario,
            journey=journey,
            app=self.app,
            before=self.before,
            after=self.after,
            events=self.events,
            artifacts=artifacts,
        )
        measured = (self.before or {}).get("viewport")
        checks.update(
            valid_stream=not self.invalid and self.sequence > 0,
            viewport_requested=self.viewport is None
            or (isinstance(measured, list) and measured[:2] == list(self.viewport)),
            fresh=time.monotonic_ns() - self.seen_ns <= FRESH_NS and self.seen_ns > 0,
            settled=self.stable,
        )
        setup = {
            "schema": "film-battery/1",
            "scenario": scenario,
            "app": self.app,
            "journey": journey,
            "ui_sha256": self.revision,
            "before": self.before,
        }
        return {
            "setup": setup,
            "setup_sha256": hashlib.sha256(setup_bytes(setup)).hexdigest(),
            "scope": self.descriptor["scope"],
            "attempt": hashlib.sha256(self.token.encode()).hexdigest(),
            "before": self.before,
            "after": self.after,
            "events": self.events,
            "artifacts": artifacts,
            "page_pointer": {
                "columns": ["browser_ms", "kind", "x", "y", "delta_x", "delta_y"],
                "samples": self.points,
                "dropped": self.dropped,
            },
            "last_received_ns": self.seen_ns,
            "checks": checks,
            "verified": all(checks.values()),
            "native": "unassessed",
            "capture": "unassessed",
        }


def setup_bytes(setup):
    """Bytes exported by the CLI and hashed in each report, including the trailing newline."""
    return _json(setup) + b"\n"


class Battery(ThreadingHTTPServer):
    """Serve a single owned attempt. Rotate its capability and scratch directory on reset."""

    def __init__(self, root, *, scenario, app="harbor", journey=False, viewport=None, port=0):
        if app not in APPS:
            raise ValueError("unknown application")
        self.lock = threading.Lock()
        self.settings = (root, describe(scenario, journey=journey), app, viewport)
        self.current = Attempt(*self.settings)
        super().__init__(("127.0.0.1", port), Handler)
        self.origin = f"http://127.0.0.1:{self.server_port}"

    def info(self):
        attempt = self.current
        url = f"{self.origin}/{attempt.token}/"
        return {
            "url": url,
            "evidence_url": url + "evidence",
            "app": attempt.app,
            "viewport": attempt.viewport,
            **attempt.descriptor,
        }


@contextmanager
def serving(scenario: str, **options):
    with (
        tempfile.TemporaryDirectory(prefix="film-battery-") as root,
        Battery(Path(root), scenario=scenario, **options) as server,
    ):
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()


class Handler(BaseHTTPRequestHandler):
    server: Battery

    def log_message(self, *args):
        pass  # never print private attempt URLs, page data or request bodies

    def setup(self):
        super().setup()
        self.connection.settimeout(5)

    def _reply(self, status, data=b"", mime="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=(), display-capture=()")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; img-src data:; style-src 'self' 'unsafe-inline'; "
            "object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
        )
        self.end_headers()
        self.wfile.write(data)

    def _route(self):
        prefix = f"/{self.server.current.token}/"
        if self.headers.get_all("Host") != [self.server.origin.removeprefix("http://")]:
            return None
        if self.path.startswith(prefix):
            return self.path[len(prefix) :]
        return None

    def do_GET(self):
        with self.server.lock:
            attempt, route = self.server.current, self._route()
            if route in attempt.assets:
                data, mime = attempt.assets[route]
                return self._reply(200, data, mime + "; charset=utf-8")
            if route == "config":
                return self._reply(
                    200, _json({"app": attempt.app, "view": attempt.descriptor["view"], "orders": ORDERS})
                )
            if route == "evidence":
                return self._reply(200, _json(attempt.evidence()))
            if route == "take-1.webm":
                clip = attempt.workspace.library / route
                if not clip.is_symlink() and clip.is_file():
                    return self._reply(200, clip.read_bytes(), "video/webm")
            return self._reply(404)

    def do_POST(self):
        if (
            self.headers.get_all("Origin") != [self.server.origin]
            or self.headers.get_content_type() != "application/json"
            or self.headers.get("Transfer-Encoding")
            or len(self.headers.get_all("Content-Length", [])) != 1
        ):
            return self._reply(403)
        try:
            size = int(self.headers["Content-Length"])
            if not 0 < size <= MAX_BODY:
                return self._reply(413)
            packet = json.loads(self.rfile.read(size))
        except (ValueError, RecursionError):
            return self._reply(400)
        with self.server.lock:
            route = self._route()
            if route == "reset" and packet == {}:
                self.server.current = Attempt(*self.server.settings)
                return self._reply(200, _json(self.server.info()))
            if route != "event":
                return self._reply(404)
            try:
                result = self.server.current.accept(packet)
            except (ValueError, TypeError, KeyError, AttributeError, OverflowError, OSError, RecursionError):
                self.server.current.invalid = True
                return self._reply(409)
            return self._reply(200, _json(result))
