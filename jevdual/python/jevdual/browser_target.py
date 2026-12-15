"""Persistent page identity for ordinary owned Chrome across CUA reconnects.

CUA tab handles are connection-local. A bounded read of the configured owned
Chrome's target catalogue pins its CDP page ID and process incarnation instead.
URL is used only to correlate the initial unique page, never to replace a lost ID.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import os
import time
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

from .coordination import CoordinationError

#: Non-web Chrome page targets (extension side panels, DevTools, chrome-untrusted) that must not
#: poison target discovery or trigger false ambiguity (browser-use #4133).
_NON_WEB_URL_PREFIXES = ("chrome-extension://", "devtools://", "chrome-untrusted://")


def _is_web_page_target(row: dict[str, object]) -> bool:
    if row.get("type") != "page":
        return False
    url = str(row.get("url") or "").strip().lower()
    return not url.startswith(_NON_WEB_URL_PREFIXES)


@contextlib.contextmanager
def catalog_guard(*, required=False):
    """Serialize short catalog reads and reader teardown with a detached X11 socket census."""
    key = os.environ.get("FOOTWORK_X11_CATALOG_GUARD")
    if key is None and not required:
        yield
        return
    import fcntl

    directory = Path.home() / "runtime"
    if not key or os.environ.get("TMPDIR") != str(directory) or os.environ.get("XDG_RUNTIME_DIR") != str(directory):
        raise CoordinationError("catalog guard unavailable")
    try:
        fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError as exc:
        raise CoordinationError("catalog guard unavailable") from exc
    try:
        identity = os.fstat(fd)
        if (identity.st_uid != os.getuid() or identity.st_mode & 0o077 or
                key != f"{identity.st_dev}:{identity.st_ino}"):
            raise CoordinationError("catalog guard changed")
        deadline = time.monotonic() + 0.25
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise CoordinationError("catalog guard busy") from None
                time.sleep(0.002)
        if time.monotonic() > deadline or not os.path.samestat(identity, directory.lstat()):
            raise CoordinationError("catalog guard expired or changed")
        yield
        if not os.path.samestat(identity, directory.lstat()):
            raise CoordinationError("catalog guard changed")
    finally:
        os.close(fd)


def _catalog(pid):
    from . import browser_driver as browser

    if browser.chrome_pid() != pid:
        raise CoordinationError("owned browser process unavailable")
    incarnation = browser._incarnation(pid)
    # Bypass HTTP_PROXY/ALL_PROXY for loopback DevTools polling (browser-use #5048).
    opener = build_opener(ProxyHandler({}))
    with catalog_guard(), opener.open(f"http://127.0.0.1:{browser.PORT}/json/list", timeout=2) as response:
        raw = response.read(1_048_577)
    if len(raw) > 1_048_576:
        raise CoordinationError("owned browser target catalogue exceeds its bound")
    rows = json.loads(raw)
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise CoordinationError("invalid owned browser target catalogue")
    if browser.chrome_pid() != pid or browser._incarnation(pid) != incarnation:
        raise CoordinationError("owned browser process changed while reading targets")
    return {"pid": pid, "incarnation": incarnation, "port": browser.PORT,
            "profile": str(browser.PROFILE_DIR.resolve())}, [row for row in rows if _is_web_page_target(row)]


def _resolve(pid, url, expected):
    identity, pages = _catalog(pid)
    if expected:
        if any(expected.get(key) != value for key, value in identity.items()):
            raise CoordinationError("owned browser identity changed; start a fresh session")
        original = [page for page in pages if page.get("id") == expected.get("target")]
        if len(original) != 1:
            raise CoordinationError("the original browser page is no longer open; nothing dispatched")
        page = original[0]
        if url is not None and page.get("url") != url:
            raise CoordinationError("the original browser page changed after observation; observe again")
    else:
        same = [page for page in pages if page.get("url") == url]
        if len(same) != 1:
            raise CoordinationError("initial browser page requires one unique exact URL in the owned browser")
        page = same[0]
    # A URL peer could make CUA's connection-local handle correlation ambiguous.
    if sum(row.get("url") == page.get("url") for row in pages) != 1:
        raise CoordinationError("browser page URL is ambiguous; no replacement target is selected")
    if not isinstance(page.get("id"), str) or not page["id"] or not isinstance(page.get("url"), str):
        raise CoordinationError("browser page identity unavailable")
    return {**identity, "target": page["id"]}, page["url"]


async def resolve(pid, *, url=None, expected=None):
    if expected and "private_grant" in expected:
        from . import private_browser

        return await private_browser.resolve(pid, url=url, expected=expected)
    return await asyncio.to_thread(_resolve, pid, url, expected)
