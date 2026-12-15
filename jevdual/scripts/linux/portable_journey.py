"""One measured navigation, wheel and form journey inside the detached X11 test guest."""

import asyncio
import os
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote

from jevdual import browser_session_holder, coordination, linux_ax, linux_filmed
from jevdual.filmed import Filmed
from jevdual.surface_inspect import load_session

from evals.film_recorder import RecordingRefused
from evals.film_take import Refused, host, journey, save, workflow
from scripts.linux.portable_browser import independent_pointer, isolated, scene_guard, stage
from scripts.linux.portable_desktop import Blocked, require

ORDER = ("orders", "panel", "filter", "projects", "focus_Name", "Name", "focus_City", "City", "save")
DIAGNOSTICS = frozenset({
    "browser_second_client", "browser_client_check_unavailable", "holder_request_invalid", "target_changed",
    "stale_ref", "typing_recipient_changed", "target_moved", "target_unfocused", "typing_unavailable",
    "wheel_motion_unobserved", "wheel_recipient_unsafe", "form_changed", "field_changed", "field_unavailable",
    "action_trace_mismatch", "typing_unconfirmed", "readback_unconfirmed", "effect_unconfirmed",
    "preflight_blocked", "preflight_refused", "do_refused", "look_refused", "save_unconfirmed",
    "journey_unsettled", "fixture_not_initial", "fixture_changed", "fixture_scene_changed",
    "unexpected_effect", "fixture_stale", "observation_incomplete", "target_unavailable",
    "hold_unconfirmed", "approach_unconfirmed", "wheel_unconfirmed", "result_missing",
    "action_trace_unavailable", "button_unavailable", "caption_focus", "target_clipped",
    "take_changed", "binding_changed", "linux_scene_unavailable", "scene_changed", "pointer_moved_idle",
})


def summarize(report):
    steps = report.get("journey_steps", [])
    stages = [step["stage"] for step in steps]
    require(stages == list(ORDER[:len(stages)]), "step_order")
    return {
        "steps": len(steps),
        "phase": ORDER.index(report["stage"]) + 1 if report.get("stage") in ORDER else 0,
        "arrived": sum(s["arrival"] == "pointer_arrived" for s in steps),
        "mandatory_arrivals": all(
            step["arrival"] == "pointer_arrived" or (
                step["stage"] in {"Name", "City"} and step["arrival"] == "gesture_unassessed"
            ) for step in steps
        ),
        "focus_observed": sum(s.get("focus_observed") is True for s in steps),
        "focus_transitions": sum(s.get("focus_transition") is True for s in steps),
        "confirmed": sum(s["application_effect"] == "confirmed" for s in steps),
        "matched_form": report.get("form_backend_identity") == "matched",
        "capture": "unassessed",
    }


def complete(data):
    require(data["steps"] == len(ORDER) and data["matched_form"] is True
            and data["mandatory_arrivals"] and data["arrived"] in range(7, 10) and data["focus_observed"] == 2
            and data["confirmed"] in range(7, 10), "journey_incomplete")


class Guest:
    """The guest already owns the disposable browser, holder and exclusive timeline."""

    def __init__(self, state, result, *, before_take=False):
        self.root = Path.cwd()
        self.session = self.root / "session"
        self.owner = state
        if before_take and state is not None:
            require(not state["take"], "unexpected_take")
        self.take_id = None if before_take else state["take"]["id"]
        self.result = result
        self.warm = None
        self.profile = "natural"

    def _state(self):
        now = load_session(self.session)
        require(now.take.get("id") == self.take_id and not now.take.get("end_ns"), "take_changed")
        require(now.mode == "browser" and now.posture == "exclusive_desktop" and now.filmed["profile"] == self.profile
                and all(getattr(now, key) == self.owner[key] for key in (
                    "pid", "window_id", "last_url", "coordination_token", "browser_holder", "browser_target"
                )), "binding_changed")
        return now

    def check(self):
        state = self._state()
        record = state.browser_holder
        live = browser_session_holder.holder_live(Path(record["runtime"]))
        owner = coordination.Coordinator().reservation_record(state.coordination_token)
        require(live and all(record[k] == live[k] for k in ("pid", "boot", "start"))
                and owner and owner["state"] == "active" and "desktop" in owner["resources"], "ownership_lost")

    def command(self, name, *args):
        self.check()
        require(name in {"look", "preflight", "do"} and (name != "do" or "--no-judge" in args), "bad_request")
        if self.warm is None:
            code, reply = host._invoke(dict(os.environ), name, [*args, "--session", str(self.session)])
        else:
            code, reply = self.warm.invoke(name, args, host._invoke)
        data = reply.get("data")
        call = {"step": name, "exit": code}
        self.result["calls"].append(call)
        if name == "preflight" and isinstance(data, dict):
            save(self.root / Path(args[1]).name.replace("shot-", "preflight-"), data)
        if (code or reply.get("exit_code") != 0 or reply.get("command_completed") is not True
                or reply.get("error") is not None or not isinstance(data, dict)):
            call["reasons"] = sorted(k for k in DIAGNOSTICS if k in str(reply))
            raise Refused(f"{name}_refused")
        return data


def _prepare_once(ref, validate, journal):
    with linux_ax._Bus() as bus:
        target = bus.unique(ref)
        require(target == ref and linux_ax._role(bus, target) in {"document web", "web area"},
                "document_changed")
        state = linux_ax._state(bus, target)
        require(state & (1 << 25) and state & (1 << 30), "document_hidden")
        require("document_focus" not in journal, "document_already_checked")
        if state & (1 << 12):
            journal["document_focus"] = "already"
            validate()
            return
        require(state & (1 << 11), "document_not_focusable")
        validate()
        journal["document_focus"] = "pending"
        coordination.checkpoint()
        reply = bus.call(target, "org.a11y.atspi.Component", "GrabFocus")
        require(len(reply) == 1 and reply[0] is True, "document_focus_refused")
        journal["document_focus"] = "acknowledged"
        validate()


def _guest_page(state, url):
    """Read one catalog while the detached guest's session and desktop claims are held.

    The guest launched Chromium itself before attaching the holder. The recorder
    RPC is reserved for holder-launched browsers. This fixed GET closes before
    the focus request and cannot overlap any command in this private guest.
    """
    holder = browser_session_holder
    record, pin = state.browser_holder, state.browser_target
    runtime = Path(record["runtime"])
    live = holder.holder_live(runtime)
    require(live and not live.get("private_pin")
            and all(live.get(k) == record[k] for k in ("pid", "boot", "start", "runtime")), "document_holder")
    require(live.get("window_id") == state.window_id, "document_window")
    require(live.get("chrome_pid") == pin["pid"] == state.pid
            and live.get("chrome_incarnation") == repr(pin["incarnation"])
            and live.get("port") == pin["port"], "document_process")
    # The CUA connection handle is local to the driver. The catalog below
    # authenticates the persistent CDP page ID, independently of that handle.
    require(isinstance(live.get("target_id"), str) and live["target_id"], "document_driver")
    launch = live.get("launch_identity") or {}
    require(launch.get("new_process") is False and launch.get("pid") == state.pid
            and launch.get("incarnation") == pin["incarnation"], "document_launch")

    def alone():
        clients = holder.devtools_clients(pin["port"])
        require(clients and all(client["pid"] == record["pid"] for client in clients), "document_clients")

    alone()
    require(holder._exclusive_catalog(live, holder._page_digest(pin["target"], url)), "document_catalog")
    alone()
    require(holder.holder_live(runtime) == live, "document_binding")


def prepare_document(browser, evidence, *, standalone=False):
    isolated()
    state = browser._state()
    pid, xid, url = state.pid, state.window_id, state.last_url
    film = Filmed.from_record(state.filmed)
    require(state.dir == str(browser.session) and state.status == "open" and not state.pending
            and not state.secret_names and not film.last_pointer and not film.take_ended and not film.gestures
            and not state.browser_target.get("private_grant") and url == evidence.url, "document_scope")
    at = independent_pointer()

    def document():
        browser.check()
        _guest_page(state, url)
        reading = linux_filmed._read_window_once(pid, xid)
        require(reading.basis == "x11_isolated", "document_desktop")
        scene_guard(pid, xid, film, url, None)
        ref, box = linux_filmed._web_area_identity(pid, reading, url=url)
        require(tuple(film.content) == box and independent_pointer() == at, "document_changed")
        return ref

    async def prepare():
        owner = str(browser.session)
        registry = coordination.Coordinator()
        resources = ["desktop", coordination.app_resource("Google Chrome")]
        async with (
            registry.claim(owner, ["session/" + quote(owner, safe="")], timeout=2),
            registry.claim(owner, resources, reservation=state.coordination_token, timeout=2) as claim,
        ):
            with coordination.activated(claim):
                ref = document()

                def validate():
                    require(document() == ref, "document_changed")
                    evidence.settled("before" if standalone else "same")

                _prepare_once(ref, validate, browser.result["evidence"])

    asyncio.run(prepare())


def rehearse(result, state, server, app):
    options = SimpleNamespace(journey=True, app=app, scenario="panel_filter", profile="natural")
    browser = Guest(state, result)
    report = {}
    try:
        with stage(result, "initial"):
            journey._registered(options, server)
            evidence = journey.Evidence(server, options)
            require(evidence.url == state["last_url"], "wrong_page")
            evidence.settled("before")
            prepare_document(browser, evidence)
            first = workflow._prepare(browser, 1, "click", "Orders")
        with stage(result, "journey"):
            journey._run(browser, evidence, report, browser.check, first)
            complete(summarize(report))
        with stage(result, "result"):
            final = evidence.settled("same")
            require(final["verified"] is True and all(final["checks"].values()), "save_unconfirmed")
            require(sum(e["kind"] == "save-project" for e in final["events"]) == 1, "duplicate_save")
    except (Refused, RecordingRefused) as exc:
        raise Blocked(str(exc) if str(exc) in DIAGNOSTICS else "journey_refused") from None
    finally:
        result["evidence"]["journey"] = summarize(report)
