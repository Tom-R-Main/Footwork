"""Serve or inspect an isolated development attempt. This CLI never launches a browser."""

from __future__ import annotations

import argparse
import http.client
import json
import re
import signal
import sys
import threading
from urllib.parse import urlsplit

from .catalog import APPS, SCENARIOS, describe
from .server import serving, setup_bytes


def _viewport(value):
    if not re.fullmatch(r"[1-9]\d{2,3}x[1-9]\d{2,3}", value):
        raise argparse.ArgumentTypeError("expected WIDTHxHEIGHT in CSS pixels")
    return tuple(map(int, value.split("x")))


def _read(url, *, reset):
    parsed = urlsplit(url)
    if (
        parsed.scheme != "http"
        or not re.fullmatch(r"127\.0\.0\.1:[1-9]\d{0,4}", parsed.netloc)
        or not re.fullmatch(r"/[a-f0-9]{32}/", parsed.path)
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("expected the loopback url from serve")
    client = http.client.HTTPConnection("127.0.0.1", parsed.port, timeout=5)
    try:
        if reset:
            client.request(
                "POST",
                parsed.path + "reset",
                b"{}",
                {"Origin": f"http://{parsed.netloc}", "Content-Type": "application/json"},
            )
        else:
            client.request("GET", parsed.path + "evidence")
        response = client.getresponse()
        if response.status != 200:
            raise ValueError("attempt unavailable")
        return json.loads(response.read())
    finally:
        client.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list", help="show study scenarios, target names and fixture scopes")
    serve = sub.add_parser("serve", help="print one JSON descriptor and serve until interrupted")
    serve.add_argument("scenario", choices=SCENARIOS)
    serve.add_argument("--app", choices=APPS, default="harbor")
    serve.add_argument("--port", type=int, default=0)
    serve.add_argument("--viewport", type=_viewport, help="require the observed CSS viewport, e.g. 1280x800")
    serve.add_argument("--journey", action="store_true", help="extend panel_filter through a project save")
    evidence = sub.add_parser("evidence", help="read before, after, artifacts and independent checks")
    evidence.add_argument("url")
    mode = evidence.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="exit 1 unless the fixture effect is verified")
    mode.add_argument(
        "--setup", action="store_true", help="output only the initial setup, in its hashed encoding"
    )
    sub.add_parser("reset", help="invalidate the current URL and print a fresh attempt").add_argument("url")
    args = parser.parse_args(argv)
    try:
        if args.command == "list":
            print(json.dumps([describe(name) for name in SCENARIOS], indent=2))
        elif args.command == "serve":
            with serving(
                args.scenario, app=args.app, port=args.port, journey=args.journey, viewport=args.viewport
            ) as server:
                stop = threading.Event()
                previous = signal.signal(signal.SIGTERM, lambda *_: stop.set())
                try:
                    print(json.dumps(server.info()), flush=True)
                    stop.wait()
                finally:
                    signal.signal(signal.SIGTERM, previous)
        else:
            data = _read(args.url, reset=args.command == "reset")
            if args.command == "evidence" and args.setup:
                if not all(data["checks"][key] for key in ("valid_stream", "fresh", "viewport_requested")):
                    parser.error("no matching fresh setup")
                sys.stdout.buffer.write(setup_bytes(data["setup"]))
                return 0
            print(json.dumps(data, indent=2))
            if args.command == "evidence" and args.check and data.get("verified") is not True:
                return 1
    except KeyboardInterrupt:
        pass
    except (OSError, ValueError, OverflowError, http.client.HTTPException) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
