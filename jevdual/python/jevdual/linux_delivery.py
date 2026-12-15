"""Linux filmed input boundaries. The window pin supplements the existing action authority."""

from __future__ import annotations

import dataclasses
import math

from . import coordination
from .filmed import FilmedRefusal


def valid_scene(scene, *, browser=False):
    """Reject missing or partial scene pins before the live checker can apply defaults."""
    if not isinstance(scene, dict):
        return False
    basis = scene.get("basis")
    layout = scene.get("display_layout")
    if (
        basis not in ("x11_isolated", "hyprland_ipc", "hyprland_xwayland_verified")
        or not isinstance(scene.get("process_start"), str)
        or not scene["process_start"]
        or scene.get("web_basis") != ("atspi_document_web" if browser else None)
        or not isinstance(layout, (list, tuple))
        or not 1 <= len(layout) <= 64
    ):
        return False
    for row in layout:
        if (
            not isinstance(row, (list, tuple))
            or len(row) != 8
            or type(row[0]) is not int
            or not isinstance(row[1], str)
            or type(row[7]) is not int
            or not all(type(v) in (int, float) and math.isfinite(v) for v in row[2:7])
            or min(row[4:7]) <= 0
        ):
            return False
    if basis == "x11_isolated":
        return scene.get("window_address") is None and (
            scene.get("x11_desktop") is None or type(scene["x11_desktop"]) is int
        )
    return (
        isinstance(scene.get("window_address"), str)
        and bool(scene["window_address"].strip())
        and type(scene.get("workspace_id")) is int
        and type(scene.get("monitor_id")) is int
    )


def _require(ok, code):
    if not ok:
        raise FilmedRefusal(code, "the Linux filmed target or its ownership could not be verified")


def _owned():
    claim = coordination._CURRENT.get()
    _require(claim and claim.reservation and "desktop" in claim.resources, "ownership_required")
    coordination.checkpoint()
    grant = claim.registry.reservation_record(claim.reservation)
    _require(
        grant
        and grant["state"] == "active"
        and grant["owner"] == claim.owner
        and grant["desktop"] == claim.desktop
        and "desktop" in grant["resources"]
        and any(r.startswith("app/") and coordination.covered(r, grant["resources"]) for r in claim.resources)
        and grant.get("owner_alive") is not False,
        "ownership_revoked",
    )
    return claim, grant


def _guard(bridge, frame, *, held, delivered=False, browser_url=None):
    from .linux_filmed import linux_filmed_scene_change

    film = bridge.filmed
    film.check()
    _require(valid_scene(film.linux_scene, browser=browser_url is not None), "linux_scene_unavailable")
    _owned()
    # Check the observed hotspot, including the small physical rounding error at arrival.
    x, y, w, h = frame
    point = (x + w / 2, y + h / 2)
    at = film._where() if held else point
    _require(
        math.dist(at, point) <= min(1.0, film.continuity_pt) and x <= at[0] < x + w and y <= at[1] < y + h,
        "pointer_moved_idle",
    )
    issue = linux_filmed_scene_change(
        bridge.pid,
        bridge.window_id,
        film,
        mode="native" if browser_url is None else "browser",
        url=browser_url,
        point=at,
        delivered=delivered,
    )
    _require(not issue, "scene_changed")
    if held:
        film._hold(at)
    coordination.checkpoint()


async def act_native(bridge, nm, operation, target, text, *, secret, precondition):
    """Re-observe the exact element on both sides of the approach. Never replay uncertain input."""
    from .native import NativeBridgeError, NativeEffect, _pre_dispatch_refusal

    film = bridge.filmed
    candidate = nm.menu.candidate(target)
    label, frame = candidate.label, nm.frames.get(target)
    typing = operation in ("type", "append")
    attempted = False
    effect = None
    initial = len(film.gestures)

    def refuse(code):
        declined = bridge._not_sent(operation, target, label, code, "Linux filmed action withheld", "desktop")
        if len(film.gestures) != initial:
            film.end_take(code)
            return dataclasses.replace(declined, evidence=("pointer_moved",))
        return declined

    def check_target(menu, index):
        control, token = bridge._require_fresh(menu, index)
        _require(
            (menu.pid, menu.window_id) == (bridge.pid, bridge.window_id)
            and menu.frames.get(index) == frame
            and index not in menu.web
            and not control.offscreen
            and token
            and operation in control.operations
            and menu.ax_roles.get(index) == nm.ax_roles.get(target)
            and not any(
                (control.native_row_control, control.native_window_control, control.native_infobar_control)
            )
            and (not typing or (target in nm.values and nm.values[target] == menu.values.get(index))),
            "target_changed",
        )
        return control, token

    def admit():
        nonlocal attempted
        _guard(bridge, frame, held=True)
        attempted = True

    try:
        film.check()
        _owned()
        _require(bridge.policy.mode == "exclusive_desktop", "requires_desktop")
        if denial := bridge.policy.permits("desktop", why="Linux filmed action"):
            return refuse(denial.code)
        _require(
            not secret and nm.ax_roles.get(target, "").strip().casefold() != "password text",
            "secret_withheld",
        )
        if typing:
            _require(film.profile == "legacy", "typing_unsupported")
            _require(
                (film.linux_scene or {}).get("basis") in ("x11_isolated", "hyprland_xwayland_verified"),
                "linux_text_unqualified",
            )
        _require(
            frame
            and len(frame) == 4
            and all(type(v) in (int, float) and math.isfinite(v) for v in frame)
            and frame[2] > 0
            and frame[3] > 0,
            "frame_unavailable",
        )
        check_target(nm, target)
        before, first = await bridge._live(nm, target, operation)
        check_target(before, first)
        await coordination.owned_thread(_guard, bridge, frame, held=False)
        await film.approach(tuple(frame), label)
        fresh, index = await bridge._live(before, first, operation)
        cand, token = check_target(fresh, index)
        bridge.last = None
        bridge.dispatches += 1
        if operation == "type":
            effect = await coordination.owned_thread(
                bridge._type_linux,
                fresh,
                index,
                cand,
                text,
                delivery_check=admit,
            )
        elif operation == "append":
            effect = await bridge._append(fresh, index, cand, text, precondition, delivery_check=admit)
            if effect.field_readback is not None:
                effect = dataclasses.replace(
                    effect,
                    field_readback={
                        **effect.field_readback,
                        "decision_snapshot_id": nm.snapshot_id,
                        "decision_target_id": target,
                    },
                )
        else:
            _require(operation == "click", "linux_filmed_unsupported")
            await coordination.owned_thread(_guard, bridge, frame, held=True)
            coordination.checkpoint()
            attempted = True
            try:
                outcome = await bridge._click_token(token)
            except Exception as exc:  # Only the existing typed refusals prove no send.
                if denial := _pre_dispatch_refusal(exc):
                    return refuse(denial[0])
                raise
            effect = bridge._effect(operation, index, label, outcome, "background")
        if not effect.dispatched:
            return dataclasses.replace(effect, evidence=(*effect.evidence, "pointer_moved"))
        await coordination.owned_thread(_guard, bridge, frame, held=True, delivered=True)
        return effect
    except (FilmedRefusal, NativeBridgeError, coordination.CoordinationError) as exc:
        code = (
            exc.code
            if isinstance(exc, FilmedRefusal)
            else exc.reason
            if isinstance(exc, NativeBridgeError)
            else "ownership_revoked"
        )
    except Exception:  # noqa: BLE001 - a transport failure can occur on either side of a write
        code = "linux_delivery_unknown" if attempted else "linux_scene_unavailable"
    if not attempted:
        return refuse(code)
    film.end_take(code)
    return NativeEffect(
        operation,
        target,
        label,
        "unverifiable",
        route=effect.route if effect else None,
        evidence=("scene_changed_during_delivery",) if effect else (),
        summary="Linux filmed delivery uncertain. Inspect the result before a new take.",
        error_code=code,
        delivery="background",
        dispatched=True,
        delivered_count=effect.delivered_count if effect else None,
        delivery_basis=effect.delivery_basis if effect else "unknown",
    )
