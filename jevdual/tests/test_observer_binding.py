"""A recorder may check one fixed catalog while a driver owns the input lock."""

from __future__ import annotations

import asyncio
import http.client
import json
import os
import threading
from typing import ClassVar

import pytest
from jevdual import browser_driver
from jevdual import browser_session_holder as holder

from tests.test_browser_session_holder import FakeDriver, FakeOperations

TARGET = "F" * 32
URL = "http://127.0.0.1:4001/" + "b" * 32 + "/"
PAGE = {"type": "page", "id": TARGET, "url": URL}
IDENTITY = {"port": 49221, "chrome_pid": 42, "chrome_incarnation": "10.5", "window_id": 7,
            "launch_identity": {"new_process": True}, "tab_id": "tab-1", "target_id": "bound"}
DIGEST = holder._page_digest(TARGET, URL)


@pytest.fixture
def catalog(monkeypatch):
    class Catalog:
        rows: ClassVar[list] = [PAGE, {"type": "worker"}]
        status = 200
        calls = 0
        closed = 0
        pid = 42
        body = None
        after = None

        def __init__(self, host, port, timeout):
            assert host == "127.0.0.1" and port == IDENTITY["port"] and timeout <= 1

        def request(self, method, path):
            assert method == "GET" and path == "/json/list"
            Catalog.calls += 1

        def getresponse(self):
            return self

        def read(self, bound):
            assert bound == 4194305
            return self.body if self.body is not None else json.dumps(self.rows).encode()

        def close(self):
            Catalog.closed += 1
            if Catalog.after:
                Catalog.after()

    monkeypatch.setattr(http.client, "HTTPConnection", Catalog)
    monkeypatch.setattr(browser_driver, "PORT", IDENTITY["port"])
    monkeypatch.setattr(browser_driver, "chrome_pid", lambda: Catalog.pid)
    monkeypatch.setattr(browser_driver, "_incarnation", lambda pid: 10.5)
    return Catalog


def make_holder():
    return holder.Holder(driver=FakeDriver(), operations=holder.PrepareOnce(FakeOperations()),
                         identity=dict(IDENTITY, nonce="n"), idle_s=30, clients=list)


async def check(server, **args):
    return await server.handle({"method": "exclusive_page", "nonce": "n", "args": args or {"digest": DIGEST}})


@pytest.mark.parametrize("case", [
    "exact", "extra", "gone", "wrong_url", "wrong_target", "wrong_owner", "restarted", "malformed",
    "too_large", "redirect", "invalid", "private", "missing", "stopping", "not_new", "injection",
])
async def test_observer_only_returns_the_scoped_membership_bit(catalog, case):
    server = make_holder()
    if case == "extra":
        catalog.rows.append(dict(PAGE, id="another"))
    if case == "gone":
        catalog.rows = []
    if case == "wrong_url":
        catalog.rows = [dict(PAGE, url=URL + "#changed")]
    if case == "wrong_target":
        catalog.rows = [dict(PAGE, id="other")]
    if case == "wrong_owner":
        catalog.pid = 43
    if case == "restarted":
        catalog.after = lambda: setattr(catalog, "pid", 43)
    if case == "malformed":
        catalog.rows.append({})
    if case == "too_large":
        catalog.body = b"[" + b" " * 4194304
    if case == "redirect":
        catalog.status = 307
    if case == "invalid":
        catalog.body = URL.encode()
    if case == "private":
        server.private = object()
    if case == "missing":
        server.clients = None
    if case == "stopping":
        server.stopping.set()
    if case == "not_new":
        server.identity["launch_identity"] = {}
    start = server.last_request
    async with server.lock:
        response = await asyncio.wait_for(check(server, **({"url": URL} if case == "injection" else {})), 1)
    if case in {"private", "missing", "stopping", "injection", "not_new"}:
        assert response == {"ok": False, "code": "holder_request_invalid"}
        assert catalog.calls == 0
    else:
        assert response == {"ok": True, "exclusive": case == "exact"}
    assert server.last_request == start and not server.operations.inner.calls
    assert catalog.closed == catalog.calls


async def test_watcher_never_substitutes_for_driver_during_connection_scan(monkeypatch):
    opened, release = threading.Event(), threading.Event()
    server = make_holder()

    def get(*args):
        opened.set()
        assert release.wait(2)
        return True

    monkeypatch.setattr(holder, "_exclusive_catalog", get)
    reading = asyncio.create_task(check(server))
    assert await asyncio.to_thread(opened.wait, 1)
    scan = asyncio.create_task(asyncio.to_thread(server.clients))
    try:
        await asyncio.sleep(.02)
        assert not scan.done()
    finally:
        release.set()
    assert (await reading)["exclusive"] is True
    assert holder.second_client_refusal(await scan).refusal.code == "browser_client_check_unavailable"


async def test_real_socket_requires_pinned_process_and_live_matching_page(tmp_path, catalog):
    runtime = tmp_path.resolve()
    server = asyncio.create_task(holder.serve(
        runtime, driver=FakeDriver(), operations=holder.PrepareOnce(FakeOperations()),
        binding=IDENTITY, chrome_alive=lambda: True, idle_s=10, install_signals=False,
        clients=lambda: [{"pid": os.getpid(), "connections": 1, "command": "holder"}],
    ))
    try:
        for _ in range(100):
            live = holder.holder_live(runtime)
            if live:
                break
            await asyncio.sleep(.01)
        assert live
        assert await asyncio.to_thread(holder.exclusive_page, runtime, live, TARGET, URL)
        assert not await asyncio.to_thread(holder.exclusive_page, runtime, dict(live, start=-1), TARGET, URL)
        catalog.rows = [PAGE, PAGE]
        assert not await asyncio.to_thread(holder.exclusive_page, runtime, live, TARGET, URL)
        assert catalog.calls == 2
    finally:
        await holder.call(runtime, "stop")
        await server


@pytest.mark.parametrize("case", ["timeout", "lost", "changed", "malformed", "response_extra", "ok"])
async def test_ambient_loop_and_untrusted_replies(monkeypatch, tmp_path, case):
    async def call(runtime, method, args, *, expected):
        assert runtime == tmp_path and method == "exclusive_page" and expected == IDENTITY
        assert args == {"digest": DIGEST} and URL not in str(args)
        if case == "timeout":
            raise TimeoutError
        if case == "lost":
            raise holder.HolderUnavailable()
        if case == "malformed":
            return {"ok": True, "exclusive": 1}
        return {"ok": True, "exclusive": True, **({"extra": 1} if case == "response_extra" else {})}

    monkeypatch.setattr(holder, "call", call)
    monkeypatch.setattr(holder, "holder_live", lambda runtime: {} if case == "changed" else IDENTITY)
    assert holder.exclusive_page(tmp_path, IDENTITY, TARGET, URL) == (case == "ok")
