"""A local isolation check and independent loopback page check. No guest or desktop commands."""

import asyncio

import pytest

from evals.film_battery.__main__ import _read
from scripts.linux import recipe_holder as guest
from scripts.linux.portable_desktop import Blocked
from tests import test_recipes_browser as browser

app = browser.app


def test_guest_refuses_outside_detached_sandbox(monkeypatch):
    monkeypatch.setattr(guest.os, "getuid", lambda: 0)
    monkeypatch.setattr(guest, "owned_process", lambda *a: pytest.fail("unsafe launch"))
    with pytest.raises(Blocked, match="outside_test_container"):
        guest.run("0" * 40)


@pytest.mark.browser
@pytest.mark.skipif(guest.os.environ.get("JEVDUAL_BROWSER_TESTS") != "1", reason="opt-in headless Chrome")
async def test_scratch_evidence(app):
    assert guest.TEXT == browser.TEXT
    with guest.scratch() as url:
        loaded = app.page.cdp.listen("Page.loadEventFired", session_id=app.page.session)
        await app.page.send("Page.navigate", url=url)
        await asyncio.wait_for(loaded.get(), 5)
        async with asyncio.timeout(5):
            while (report := await asyncio.to_thread(_read, url, reset=False))["sequence"] < 3:
                await asyncio.sleep(0.05)
        assert await app.page.evaluate("document.activeElement === document.querySelector('textarea')")
        # The opt-in headless browser has no desktop window. The guest must also see real focus.
        assert report["checks"]["settled"] is await app.page.evaluate("document.hasFocus()")
        assert report["before"] and report["empty"] and not report["events"] and not report["exact"]
        assert set(report) == {"before", "checks", "empty", "events", "exact", "sequence"}
        assert report["checks"]["valid_stream"] and report["checks"]["fresh"]


@pytest.mark.parametrize("drift", ["request", "reservation", "grant", "token", "registry"])
def test_empty_registry_check_cannot_prune_or_revoke(tmp_path, drift):
    registry = guest.coordination.Coordinator(tmp_path / "registry")
    pin = registry.path.stat()
    guest.check_empty(registry, pin, "")
    if drift == "registry":
        registry = guest.coordination.Coordinator(tmp_path / "other")
    rows = {
        "request": "INSERT INTO requests VALUES(1, 'a', 'owner', 'desktop', '[]', 'active', '', 1, NULL)",
        "reservation": "INSERT INTO reservations VALUES('a', 'owner', 'desktop', '[]', 'active', NULL)",
        "grant": "INSERT INTO grants VALUES('a', 'parent', 'desktop', '[]', 'active', NULL, 0, '')",
    }
    if drift in rows:
        with registry.db() as db:
            db.execute(rows[drift])
    with pytest.raises(Blocked, match="claims_remaining|unexpected_reservation"):
        guest.check_empty(registry, pin, "unexpected" if drift == "token" else "")
    if drift in rows:
        with registry.db() as db:
            assert db.execute("SELECT count(*) FROM " + drift + "s").fetchone()[0] == 1
