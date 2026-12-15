"""Test-only worker interpreter. The simulated page emits independent application packets."""

from __future__ import annotations

import contextlib
import os
import sys
from pathlib import Path

import pytest
from jevdual import browser_driver, coordination, native, posture, session

from evals.film_take import _warm_worker as worker
from evals.film_take import save
from tests.test_film_journey import Visit, rehearsal_visit


def _offline(event, args):
    if event in {"socket.connect", "socket.bind", "subprocess.Popen", "os.system"}:
        raise AssertionError("unexpected live operation")


def run():
    sys.addaudithook(_offline)
    home = Path.cwd()
    if home != Path.home() or home.name != "simulated-worker" or len(sys.argv) != 3:
        raise RuntimeError("isolated test process required")
    state = session.SessionState.load(home.parent / "take" / "session")
    if state.browser_holder["boot"] != "simulated" or state.pid != 71:
        raise RuntimeError("synthetic session required")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(posture, "screen_locked", lambda: False)
        patch.setattr(native, "accessibility_status", lambda: "granted")
        patch.setattr(coordination.Coordinator, "__init__", _temporary_registry(home))
        world = rehearsal_visit(home, patch)
        patch.delenv("FOOTWORK_SECRET_SENTINEL")
        patch.delenv("TYPESAFE_API_KEY")
        world.scratch = Path(os.environ["TMPDIR"])
        patch.setattr(browser_driver, "PROFILE_DIR", world.scratch / "profile")
        world.pid, world.pin = state.pid, state.browser_target
        world.live = {
            **state.browser_holder, "chrome_pid": state.pid, "window_id": state.window_id,
            "chrome_incarnation": repr(world.pin["incarnation"]), "port": world.pin["port"],
            "launch_identity": state.browser_launch,
        }
        world.page = Visit(home, "harbor", world)
        world.page.info = lambda: {"url": state.last_url}
        world.observation = world.page.observation
        world.observation()  # the simulated start observation already issued by the parent
        packets, claims = [], []
        accept = world.page.current.accept
        activated, invoke, serve = coordination.activated, worker.invoke, worker.serve

        def observe(packet):
            packets.append(packet)
            return accept(packet)

        @contextlib.contextmanager
        def ownership(claim):
            assert coordination._CURRENT.get() is None
            with activated(claim):
                claim.check()
                assert claim.reservation == state.coordination_token and claim.owner == state.dir
                claims.append(worker.digest(claim.token))
                yield
            assert coordination._CURRENT.get() is None

        def command(name, args):
            world.events.append("do " + args[0] if name == "do" else name)
            return invoke(name, args)

        def monitor(handle):
            def exchange(request):
                packets.clear()
                answer = handle(request)
                with coordination.Coordinator().db() as db:
                    assert not db.execute("SELECT 1 FROM requests").fetchall()
                assert len(claims) == len(set(claims)) == handle.count
                save(home / f"command-{handle.count}.json", {
                    "packets": packets, "claim_sha256": claims[-1], "inputs": len(world.sent),
                })
                if world.sent and (home / "lose-reply").exists():
                    raise EOFError
                return answer

            serve(exchange)

        patch.setattr(world.page.current, "accept", observe)
        patch.setattr(coordination, "activated", ownership)
        patch.setattr(worker, "invoke", command)
        patch.setattr(worker, "serve", monitor)
        worker.main()


def _temporary_registry(home):
    initialize = coordination.Coordinator.__init__

    def isolated(registry, path=None):
        assert path is None
        initialize(registry, home.parent / "coordination.sqlite")

    return isolated


if __name__ == "__main__":
    run()
