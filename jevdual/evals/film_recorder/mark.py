"""One verified off-camera start position for paired, isolated filter rehearsals."""
from __future__ import annotations

import asyncio
import json
import math
import os
from pathlib import Path
from urllib.parse import quote

from .scope import Guard, RecordingRefused, require


def _free_pointer():
    import Quartz as q

    return all(not q.CGEventSourceButtonState(q.kCGEventSourceStateCombinedSessionState, n) for n in range(5))


async def _confirmed_place(film, mark, check_cancelled):
    """A Quartz post may return before the new position is observable. Never repeat it."""
    from jevdual import drag
    from jevdual.coordination import checkpoint
    from jevdual.filmed import FilmedRefusal

    try:
        watcher = drag.default_poster()
        clock = drag.MonotonicClock()
        deadline = clock.now() + drag.DragSettings().max_gap_s
        record = film.place(mark)
    except Exception:  # noqa: BLE001 - never print the poster exception
        raise RecordingRefused("setup_post_uncertain") from None
    while True:
        check_cancelled()
        checkpoint()
        try:
            foreign = watcher.foreign_input()
            location = watcher.location()
            old = math.dist(location, record["from"]) == 0
            arrived = math.dist(location, mark) == 0
        except Exception:  # noqa: BLE001 - OS errors can include process data
            raise RecordingRefused("setup_unreadable") from None
        require(foreign is None and _free_pointer(), "setup_contended")
        require(old or arrived, "setup_displaced")
        now = clock.now()
        require(now <= deadline and (arrived or now < deadline), "setup_timeout")
        if arrived:
            break
        clock.sleep_until(min(deadline, now + 0.001))
    try:
        await film.held(mark)
    except FilmedRefusal:
        raise RecordingRefused("setup_displaced") from None
    except Exception:  # noqa: BLE001 - retain the pending latch
        raise RecordingRefused("setup_unreadable") from None
    require(watcher.foreign_input() is None and _free_pointer(), "setup_contended")
    return record


async def _mark(guard, check_cancelled):
    from jevdual.coordination import Coordinator, activated, app_resource, checkpoint
    from jevdual.filmed import Filmed, browser_scene_change
    from jevdual.session import SessionState

    owner = str(guard.session)
    registry = Coordinator()
    async with registry.claim(owner, ["session/" + quote(owner, safe="")], timeout=2):
        state = SessionState.load(guard.session)
        require(state.dir == owner and state.status == "open" and state.filmed and not state.take
                and not state.pending and not state.secret_names and not state.filmed.get("gestures")
                and not state.filmed.get("last_pointer") and not state.filmed.get("take_ended")
                and state.mode == "browser" and state.coordination_token and state.posture == "exclusive_desktop"
                and state.last_url == guard.url and not state.browser_target.get("private_grant"), "setup_not_fresh")
        film = Filmed.from_record({**state.filmed, "gestures": []})
        require(not film.protected and not film.keep_out and min(film.content[2:]) >= 200, "setup_geometry")
        mark = film.viewport(round(0.75 * film.content[2]), round(0.75 * film.content[3]))
        receipt = guard.session / "starting-mark.jsonl"
        resources = ["desktop", app_resource("Google Chrome")]
        async with registry.claim(owner, resources, reservation=state.coordination_token, timeout=2) as claim:
            with activated(claim):
                guard.check(opening=True)
                require(not browser_scene_change(state.pid, state.window_id, film, guard.url, point=mark),
                        "setup_scene_changed")
                check_cancelled()
                checkpoint()
                require(_free_pointer(), "setup_button_held")
                fd = os.open(receipt, os.O_WRONLY | os.O_EXCL | os.O_CREAT | os.O_NOFOLLOW, 0o600)
                with os.fdopen(fd, "w") as file:
                    file.write(json.dumps({"kind": "setup_pending", "target": mark}) + "\n")
                    file.flush()
                    os.fsync(file.fileno())
                    state.filmed["take_ended"] = "starting_mark_unconfirmed"
                    state.save()
                    check_cancelled()
                    checkpoint()
                    if film.profile != "legacy":
                        from .document import focus_document

                        await focus_document(state, guard, file, check_cancelled)
                        require(_free_pointer() and not browser_scene_change(
                            state.pid, state.window_id, film, guard.url, point=mark
                        ), "setup_scene_changed")
                        check_cancelled()
                        checkpoint()
                    record = await _confirmed_place(film, mark, check_cancelled)
                    require(record["outcome"] == "arrived" and math.dist(mark, record["to"]) <= 0.5
                            and not browser_scene_change(state.pid, state.window_id, film, guard.url,
                                                         point=mark, delivered=True), "setup_unconfirmed")
                    check_cancelled()
                    checkpoint()
                    file.write(json.dumps({"kind": "off_camera", "gesture": record}, allow_nan=False) + "\n")
                    file.flush()
                    os.fsync(file.fileno())
                state.filmed["last_pointer"] = mark
                state.filmed["take_ended"] = None
                state.save()
                try:
                    guard.check(opening=True)
                except BaseException:
                    state.filmed["take_ended"] = "starting_mark_unconfirmed"
                    state.save()
                    raise
                return mark


def starting_mark(session: Path, url: str, check_cancelled):
    try:
        return asyncio.run(_mark(Guard(session, url), check_cancelled))
    except RecordingRefused:
        raise
    except Exception:  # noqa: BLE001 - withhold the private URL and session process details
        raise RecordingRefused("starting_mark_refused") from None



def verify_mark(session: Path, expected):
    """Check the original mark without posting input or changing session state."""
    from jevdual import drag
    from jevdual.surface_inspect import load_session

    def point(value):
        return (isinstance(value, (tuple, list)) and len(value) == 2
                and all(type(x) in (int, float) and math.isfinite(x) for x in value))

    try:
        require(point(expected), "setup_not_fresh")
        state = load_session(session)
        require(state.status == "open" and state.mode == "browser" and state.filmed
                and not state.take and not state.pending and not state.filmed.get("gestures")
                and not state.filmed.get("take_ended"), "setup_not_fresh")
        saved = state.filmed.get("last_pointer")
        require(point(saved) and tuple(saved) == tuple(expected), "setup_not_fresh")
        location = drag.default_poster().location()
        require(point(location), "setup_unreadable")
        require(_free_pointer(), "setup_contended")
        require(tuple(location) == tuple(expected), "setup_displaced")
    except RecordingRefused:
        raise
    except Exception:  # noqa: BLE001 - no recorder, path, device or app diagnostics
        raise RecordingRefused("setup_unreadable") from None
