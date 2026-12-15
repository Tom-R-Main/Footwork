"""Rest the Linux filmed pointer on one qualified, visible control. Never dispatch a click."""

from __future__ import annotations

import asyncio
import contextlib
import json
import math
import sys

from . import coordination, linux_ax, linux_filmed
from .filmed import FilmedRefusal
from .linux_delivery import _guard, _owned, _require, valid_scene
from .native import NativeBridgeError


def _session(state, film):
    film.check()
    _require(state.status == "open" and state.mode in {"browser", "native"}, "session_unavailable")
    _require(state.posture == "exclusive_desktop", "requires_desktop")
    _require(not state.secret_names and not state.browser_target.get("private_grant"), "private_withheld")
    browser = state.mode == "browser"
    _require(valid_scene(film.linux_scene, browser=browser), "linux_scene_unavailable")
    window = f"{state.pid}/{state.window_id}" if browser else ""
    resource = coordination.app_resource(state.app, window=window)
    claim, grant = _owned()
    _require(
        claim.reservation == state.coordination_token
        and claim.owner == str(state.path.resolve())
        and resource in claim.resources
        and coordination.covered(resource, grant["resources"]),
        "ownership_required",
    )
    if browser:
        _require(state.browser_target.get("pid") == state.pid and state.last_url, "browser_pin_changed")
    else:
        # Direct Wayland lacks the independent X11 accessibility window proof.
        _require(film.linux_scene["basis"] != "hyprland_ipc", "linux_point_unqualified")
        if state.authority:
            from .session import _check_native_binding

            _check_native_binding(state)


def _visible_native(bridge, role, label, frame):
    wanted = linux_ax.Frame(*frame)
    element = linux_ax.resolve(bridge.pid, bridge.window_id, role, wanted)
    _require(
        element.process_start == bridge.filmed.linux_scene["process_start"] and element.frame == wanted,
        "target_changed",
    )
    # resolve() validates ancestry, owner and role. Revalidate them on this read too.
    with linux_ax._bound(element) as bus:
        flags = linux_ax._state(bus, element.ref)
        required = linux_filmed._STATE_VISIBLE | linux_filmed._STATE_SHOWING
        _require(flags & required == required and not flags & linux_filmed._STATE_TRANSIENT, "target_hidden")
        _require(bus.prop(element.ref, linux_ax._ACCESSIBLE, "Name") == label, "target_changed")
    return element


def _inside_content(frame, film):
    _require(
        frame and len(frame) == 4 and all(type(v) in (int, float) and math.isfinite(v) for v in frame),
        "frame_unavailable",
    )
    x, y, w, h = frame
    left, top, width, height = film.content
    _require(left <= x < x + w <= left + width and top <= y < y + h <= top + height, "target_clipped")


async def _observe(bridge, state, label, before=None):
    from .browser_driver import check_target_identity

    film = bridge.filmed
    _session(state, film)
    nm = await bridge.observe(read_only=True)
    _require(nm.elements_complete and not nm.degraded and not nm.truncated, "observation_incomplete")
    matches = [c for c in nm.menu.candidates if c.label == label and not c.offscreen]
    _require(matches, "target_not_found")
    _require(len(matches) == 1, "target_ambiguous")
    c = matches[0]
    _require(c.input_type != "password" and c.role != "password", "private_withheld")
    url = state.last_url if state.mode == "browser" else None
    if url:
        _require(bridge.target_pin == state.browser_target and nm.menu.url == url, "browser_pin_changed")
        _, ref = bridge._fresh(nm, c.id)
        # A missing accessible name is projected as its role. Never use that fallback.
        _require(c.label != c.role and len(c.label) < 120, "label_unqualified")
        if before:
            _require(check_target_identity(before[0], nm, c.id)[0], "target_changed")
        point = await film.pointer() if before else None
        ox, oy = film.content[:2]
        css = (point[0] - ox, point[1] - oy) if point else None
        rect, _, _ = await bridge._locate(ref, css)
        _require(rect, "target_hidden")
        frame = (*film.viewport(*rect[:2]), *rect[2:])
        await bridge._validate_pin(url)
        identity = c.id
    else:
        _require((nm.pid, nm.window_id) == (state.pid, state.window_id), "target_changed")
        bridge._require_fresh(nm, c.id)
        bridge._require_unambiguous(nm, c.id)
        role = nm.ax_roles.get(c.id, "")
        _require(
            role and role.strip().casefold() != "password text" and c.id not in nm.web, "target_unqualified"
        )
        frame = nm.frames.get(c.id)
        _inside_content(frame, film)
        identity = await coordination.owned_thread(_visible_native, bridge, role, label, frame)
    _inside_content(frame, film)
    signature = (identity, c.role, c.section, tuple(frame))
    if before:
        _require(signature == before[1], "target_changed")
    await coordination.owned_thread(_guard, bridge, frame, held=bool(before), browser_url=url)
    if url and before:
        # The browser checked the pixel actually sampled before locate().
        await film.held(point)
        coordination.checkpoint()
    return nm, signature


async def cmd_point(state, film, label, *, fmt):
    from .session import bind

    driver = None
    initial = len(film.gestures)
    moving = False
    try:
        _session(state, film)
        _require(isinstance(label, str) and label.strip() and label.isprintable(), "label_unqualified")
        driver, bridge = await bind(state, read_only=True)
        _require((bridge.pid, bridge.window_id) == (state.pid, state.window_id), "target_changed")
        _require(bridge.policy.mode == "exclusive_desktop", "requires_desktop")
        if denial := bridge.policy.permits("desktop", why="Linux filmed point"):
            raise FilmedRefusal(denial.code, "desktop unavailable")
        bridge.filmed = film
        before = await _observe(bridge, state, label)
        _, role, _, frame = before[1]
        coordination.checkpoint()
        moving = True
        record = await film.approach(frame, label)
        await _observe(bridge, state, label, before)
    except asyncio.CancelledError:
        if moving:
            film.end_take("cancelled")
            state.filmed = film.to_record()
            state.log({"kind": "point", "outcome": "unverifiable", "code": "cancelled"})
            state.save()
        raise
    except FilmedRefusal as exc:
        code = exc.code
        moving = len(film.gestures) > initial
    except (NativeBridgeError, linux_ax.AXError) as exc:
        code = exc.reason
    except coordination.CoordinationError:
        code = "ownership_revoked"
    except Exception:  # noqa: BLE001 - never include live driver diagnostics in logs
        code = "linux_point_unavailable"
    else:
        code = None
    finally:
        if driver is not None:
            with contextlib.suppress(Exception):
                await driver.shutdown()

    if code:
        if moving:
            film.end_take(code)
        moved = len(film.gestures) > initial
        if moved:
            gesture = film.gestures[-1]
            moved = bool(gesture.get("posted", gesture.get("samples")))
        payload = {
            "kind": "point",
            "outcome": "unverifiable" if moving else "refused",
            "code": code,
            "pointer_moved": moved if len(film.gestures) > initial or not moving else None,
            "reason": "Linux pointer arrival could not be verified" if moving else "Linux point withheld",
        }
        state.log(payload)
        print(f"{payload['reason']} ({code})", file=sys.stderr)
    else:
        payload = {k: record[k] for k in ("from", "to", "samples", "motion_telemetry") if k in record}
        payload.update(kind="point", outcome="arrived", role=role, label=label)
        state.log({**record, "kind": "point", "role": role})
    state.filmed = film.to_record()
    state.save()
    if fmt == "json":
        print(json.dumps(payload, sort_keys=True))
    elif not code:
        print(f"pointing at {role} {label[:60]!r} ({record.get('samples', 0)} samples)")
    return (5 if moving else 4) if code else 0
