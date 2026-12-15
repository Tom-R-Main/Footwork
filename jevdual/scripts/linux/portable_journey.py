"""One measured navigation, wheel and form journey inside the detached X11 test guest."""

import os
from pathlib import Path
from types import SimpleNamespace

from jevdual import browser_session_holder, coordination
from jevdual.surface_inspect import load_session

from evals.film_recorder import RecordingRefused
from evals.film_take import Refused, host, journey, save, workflow
from scripts.linux.portable_browser import stage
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
        "focus_observed": sum(s.get("focus_observed") is True for s in steps),
        "confirmed": sum(s["application_effect"] == "confirmed" for s in steps),
        "matched_form": report.get("form_backend_identity") == "matched",
        "capture": "unassessed",
    }


def complete(data):
    require(data["steps"] == len(ORDER) and data["matched_form"] is True
            and data["arrived"] in range(7, 10) and data["focus_observed"] == 2
            and data["confirmed"] in range(7, 10), "journey_incomplete")


class Guest:
    """The guest already owns the disposable browser, holder and exclusive timeline."""

    def __init__(self, state, result):
        self.root = Path.cwd()
        self.session = self.root / "session"
        self.owner = state
        self.take_id = state["take"]["id"]
        self.result = result

    def _state(self):
        now = load_session(self.session)
        require(now.take.get("id") == self.take_id and not now.take.get("end_ns"), "take_changed")
        require(now.mode == "browser" and now.posture == "exclusive_desktop" and now.filmed["profile"] == "natural"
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
        code, reply = host._invoke(dict(os.environ), name, [*args, "--session", str(self.session)])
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
