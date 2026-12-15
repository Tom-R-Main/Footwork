"""One-shot, read-only comparisons for two built-in browser recipes.

Only an opaque plan ID and file digest cross the proof RPC. The holder remembers one
binding, never the field text. Observation of a send cannot authorize, alter or retry it.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import stat
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

from . import browser_session_holder as holder
from . import coordination
from . import surface_inspect_browser as surface
from .effectors.base import BrowserRefusal, BrowserReply
from .recipes import plan as plans
from .recipes.errors import RecipeError, require
from .recipes.observation import load_observation, select_unique, session_dir
from .recipes.verify import Viewport, verify_viewport
from .surface_inspect import Refused, load_session, positive, window_resource

EDITOR = "footwork.block-editor.replace-text"
STATUS = "footwork.map.zoom-in-readout"
PROOFS = {EDITOR: "editor", STATUS: "zoom_in"}

# Strict shape, no editable peers, embedded documents, hidden fields or sensitive controls.
# The returned object is retained inside the isolated world. No field value is serialized.
_PICK = r"""function (kind, label) {
    if (self !== top || document.querySelector("iframe,frame,object,embed") ||
        document.designMode === "on" || document.visibilityState !== "visible") return null;
    const candidates = kind === "editor"
        ? document.querySelectorAll('input,textarea,[contenteditable],[role=textbox]')
        : document.querySelectorAll('[role=status]');
    if (candidates.length !== 1) return null;
    const el = candidates[0], rect = el.getBoundingClientRect();
    if (!(rect.width > 0 && rect.height > 0 && rect.top >= 0 && rect.left >= 0 &&
          rect.bottom <= innerHeight && rect.right <= innerWidth &&
          el.contains(document.elementFromPoint(rect.left+rect.width/2, rect.top+rect.height/2)))) return null;
    if (el.closest('[inert],[hidden],[aria-hidden=true],[data-private],[data-sensitive],[data-footwork-private]'))
        return null;
    for (let n = el; n; n = n.parentElement) {
        const s = getComputedStyle(n);
        if (s.display === "none" || s.visibility !== "visible" || s.opacity !== "1" ||
            s.webkitTextSecurity !== "none" || s.clipPath !== "none") return null;
    }
    if (kind === "status") {
        if (el.isContentEditable || el.children.length || el.textContent.length > 100 ||
            el.scrollWidth > el.clientWidth || el.scrollHeight > el.clientHeight) return null;
        return el;
    }
    if (el !== document.activeElement || !document.hasFocus() || el.getAttribute("aria-label") !== label ||
        el.matches(':disabled,[readonly],[aria-disabled=true],[aria-readonly=true]') ||
        !["", "off"].includes(el.getAttribute('autocomplete') || "")) return null;
    if (el instanceof HTMLTextAreaElement) return el;
    if (!el.isContentEditable || el.getAttribute("role") !== "textbox" ||
        getComputedStyle(el).whiteSpace !== "pre-wrap" || el.childNodes.length > 512) return null;
    for (const p of el.childNodes) {
        if (!["P","DIV"].includes(p.nodeName) || !p.isContentEditable ||
            getComputedStyle(p).display !== "block" || getComputedStyle(p).visibility !== "visible" ||
            getComputedStyle(p).opacity !== "1" || getComputedStyle(p).whiteSpace !== "pre-wrap" ||
            p.matches('[data-private],[data-sensitive],[data-footwork-private],[hidden],[aria-hidden=true]') ||
            (p.children.length && !(p.childNodes.length === 1 && p.firstChild.nodeName === "BR"))) return null;
    }
    return el;
}"""

# Repeat eligibility and identity in the same event-loop turn as the comparison.
_READ = r"""function(kind, label, expected) {
    if (this !== (""" + _PICK + r""")(kind,label)) return null;
    if (kind === "status") {
        const m = /^(-?\d{1,2}(?:\.\d+)?),\s*(-?\d{1,3}(?:\.\d+)?)\s+(?:·\s+)?zoom\s+(\d{1,2}(?:\.\d+)?)$/i
            .exec(this.textContent.trim());
        if (!m || Math.abs(+m[1]) > 90 || Math.abs(+m[2]) > 180 || +m[3] > 30) return null;
        return [+m[1], +m[2], +m[3]];
    }
    const actual = this instanceof HTMLTextAreaElement ? this.value :
        Array.from(this.children, n => n.textContent).join("\n");
    return actual === expected;
}"""


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _bound_file(path: Path, *, private=False, offset=0) -> bytes:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        meta = os.fstat(fd)
        require(stat.S_ISREG(meta.st_mode) and meta.st_uid == os.getuid() and meta.st_nlink == 1
                and (not private or not meta.st_mode & 0o077)
                and 0 <= meta.st_size - offset <= 512_000, "proof_record_invalid")
        stream.seek(offset)
        data = stream.read(512_001)
        require(len(data) == meta.st_size - offset, "proof_record_invalid")
        return data


def _plan_bytes(directory, name):
    root = directory / "recipes"
    info = root.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid()
            and not info.st_mode & 0o077, "proof_record_invalid")
    return _bound_file(root / name, private=True)


def _scope(state):
    require(state.mode == "browser" and state.browser_holder and state.browser_target
            and not state.browser_target.get("private_grant") and not state.secret_names
            and not state.pending and not state.filmed and not state.take, "proof_scope_unsupported")


def _field(plan, obs):
    item = plan["recipe"]
    require(item["id"] in PROOFS and item["source"] == "builtin" and plan["held_proof"] is True
            and plan["stage"] == 0 and not plan["sections"], "proof_record_invalid")
    recipe = plans.builtin_recipes()[item["id"]]
    require(item["sha256"] == recipe.sha256 and plan["scope_sha256"] == obs.scope_sha256, "scope_changed")
    key = PROOFS[recipe.id]
    selected = select_unique(obs, key, recipe.targets[key])
    exact = {k: selected.get(k) for k in ("id", "role", "label", "section")}
    require(plan["targets"] == {key: exact} and not selected.get("offscreen"), "proof_target_changed")
    fp = obs.raw["last_browser_fingerprints"][str(selected["id"])]
    require(fp.get("ref") == f"{obs.raw['last_snapshot']}:{selected['id']}"
            and fp.get("url") == obs.url and all(fp.get(k) == v for k, v in exact.items()),
            "proof_target_changed")
    value = plans._input_text(recipe, plan["inputs"]).get("text", "")
    if recipe.id == EDITOR:
        require(0 < len(value) <= 4096 and "\r" not in value and selected.get("role") == "textbox"
                and selected.get("input_type") != "password", "proof_scope_unsupported")
    return recipe, selected, fp, value


async def _read(state, kind, label, value, check, prior):
    async with surface.verified_page(state.browser_target, state.last_url, check) as (cdp, context, loader):
        if prior:
            require(loader == prior.loader, "proof_document_changed")

        async def call(source, args, **kwargs):
            result = await cdp.send("Runtime.callFunctionOn", {
                "functionDeclaration": source, "arguments": [{"value": a} for a in args],
                "awaitPromise": False, **kwargs,
            }, timeout=2)
            require(not result.get("exceptionDetails"), "proof_unavailable")
            return result["result"]

        obj = await call(_PICK, [kind, label], executionContextId=context)
        require(obj.get("subtype") == "node" and obj.get("objectId"), "proof_target_unavailable")
        oid = obj["objectId"]
        node = (await cdp.send("DOM.describeNode", {"objectId": oid, "depth": 0}, timeout=2))["node"]
        backend = node["backendNodeId"]
        require(positive(backend) and (not prior or backend == prior.node), "proof_target_changed")
        check()
        result = (await call(_READ, [kind, label, value if prior else ""],
                             objectId=oid, returnByValue=True)).get("value")
        if kind == "editor":
            require(type(result) is bool and (prior or result), "proof_target_unavailable")
        else:
            require(isinstance(result, list) and len(result) == 3
                    and all(type(v) in (int, float) for v in result)
                    and abs(result[0]) <= 90 and abs(result[1]) <= 180 and 0 <= result[2] <= 30,
                    "viewport_unreadable")
            result = Viewport(*result)
    return loader, backend, result


@dataclass
class Watch:
    """Ephemeral evidence. Every send consumes the armed expectation before the call."""

    plan_digest: str
    owner: str
    scope: str
    url: str
    step: int
    expires: float
    loader: str
    node: int
    kind: str
    target: int
    label: str
    text_digest: str
    baseline: Viewport | bool
    log_start: int
    target_backend: int | None
    sent: bool = False
    snapshots: int = 0
    binding: tuple | None = None
    log_digest: str | None = None

    def track(self, method, args, reply, claim):
        """Observe the actual returned snapshot/ref and delivery. Never influence the operation."""
        from .browser_driver import menu_from_semantic

        if time.monotonic() > self.expires or reply.refused:
            return None
        if method == "snapshot":
            menu = menu_from_semantic(dict(reply.payload))
            candidate = menu.menu.candidate(self.target)
            fp = menu.fingerprints.get(self.target, {})
            if (not candidate or candidate.label != self.label or menu.page_url != self.url
                    or fp.get("backend_node_id") != self.target_backend or not fp.get("ref")
                    or candidate.role != ("textbox" if self.kind == "editor" else "button")):
                return None
            self.binding = (args["target_id"], args["tab_id"], fp["ref"])
            self.snapshots += 1
            if self.sent and self.snapshots == 3:
                # The explicit look follows the operation and its producer receipt. Pin
                # the bytes here, not at verify when a rewritten log might be supplied.
                self.log_digest = digest(_bound_file(Path(self.owner) / "session.jsonl", offset=self.log_start))
        elif method in holder.SENDING:
            if (self.sent or self.snapshots != 1 or not claim or claim["owner"] != self.owner
                    or self.binding != (args.get("target_id"), args.get("tab_id"), args.get("ref"))
                    or reply.dispatched is False or reply.effect in ("refused", "partial")
                    or method != ("type_text" if self.kind == "editor" else "click")):
                return None
            if self.kind == "editor":
                from .typed_input import _acknowledged

                if (args.get("replace") is not False or digest(args["text"].encode()) != self.text_digest
                        or not _acknowledged(reply, len(args["text"]))):
                    return None
            self.sent = True
        return self

    def receipt(self, state, value):
        # Read only records added since arming. The log corroborates the in-memory witness,
        # never substitutes for a missing send or establishes a different expected value.
        require(self.sent and self.snapshots == 3 and self.step + 1 == state.step
                and self.binding[1] == state.browser_tab and self.binding[2] ==
                state.last_browser_fingerprints[str(self.target)]["ref"], "proof_delivery_unverified")
        raw = _bound_file(state.path / "session.jsonl", offset=self.log_start)
        if self.log_digest is not None:
            require(self.log_digest == digest(raw), "proof_record_invalid")
        rows = [json.loads(row) for row in raw.splitlines()]
        require(len(rows) == 2 and [r.get("kind") for r in rows] == ["do", "receipt"]
                and all(r["step"] == state.step for r in rows), "proof_record_invalid")
        sent, receipt = rows
        action = receipt["action"]
        require({k: v for k, v in sent.items() if k not in {"t", "kind", "step"}} == action
                and action["op"] == ("type" if self.kind == "editor" else "click")
                and action["mode"] == "browser" and action["app"] == state.app
                and action["target_id"] == self.target and action["target_label"] == self.label
                and action["dispatched"] is True and not action["secret"] and not action["error"]
                and (self.kind != "editor" or action["intended"] == value)
                and receipt["effect"] in ("confirmed", "suspected_noop", "unverifiable", "partial"),
                "proof_record_invalid")
        if self.kind == "editor" and receipt["effect"] == "confirmed":
            field = state.last_menu().candidate(self.target)
            require(field and (field.value or "").rstrip() == value.rstrip(), "proof_record_invalid")
        if receipt["effect"] == "partial":
            # This is a secondary comparison after a proven full send. Preserve the
            # producer's partial verdict when the preview only differs by normalization.
            field = state.last_menu().candidate(self.target)
            require(self.kind == "editor" and field and field.value == " ".join(value.split())[:200],
                    "proof_record_invalid")
        return receipt["effect"]


def _refusal(code):
    return BrowserReply("refused", "", True, refusal=BrowserRefusal(code, "", {}), dispatched=False)


async def _observe(server, claim, request):
    phase, run_id, expected = (request[k] for k in ("phase", "run_id", "digest"))
    require(phase in ("begin", "verify") and re.fullmatch("[a-f0-9]{32}", run_id)
            and re.fullmatch("[a-f0-9]{64}", expected), "proof_record_invalid")
    state = surface._owned_session(server, claim)
    _scope(state)
    obs = load_observation(state.path)
    before = server.recipe_watch if phase == "verify" else None
    server.recipe_watch = None
    if phase == "verify":
        require(before and before.plan_digest == expected and before.owner == str(state.path)
                and before.scope == obs.scope_sha256 and before.url == state.last_url
                and time.monotonic() < before.expires, "proof_expired")
    name = f"plan-{run_id}-0.json"
    raw = _plan_bytes(state.path, name)
    require(digest(raw) == expected, "proof_record_invalid")
    plan = json.loads(raw)
    require(plan["run_id"] == run_id, "proof_record_invalid")
    recipe, chosen, fp, value = _field(plan, obs)
    kind = "editor" if recipe.id == EDITOR else "status"
    if before:
        require(before.log_digest and plan["generation"] != obs.generation
                and digest(value.encode()) == before.text_digest
                and fp.get("backend_node_id") == before.target_backend, "proof_record_invalid")
        before.receipt(state, value)
    else:
        plans.check_plan(recipe, plan, state.path)
        log = state.path / "session.jsonl"
        offset = log.lstat().st_size if log.exists() else 0

    def check():
        require(surface._owned_session(server, claim) == state and digest(_plan_bytes(state.path, name)) == expected,
                "proof_record_invalid")

    async def boundary():
        require(server.clients is not None and holder.second_client_refusal(
            await asyncio.to_thread(server.clients)) is None, "browser_second_client")
        check()
        await surface._pin(server, state)
        check()

    await boundary()
    loader, node, result = await _read(state, kind, chosen["label"], value, check, before)
    await boundary()
    if kind == "editor" and "backend_node_id" in fp:
        require(fp["backend_node_id"] == node, "proof_target_changed")
    if not before:
        server.recipe_watch = Watch(
            expected, str(state.path), obs.scope_sha256, state.last_url, state.step, time.monotonic() + 180,
            loader, node, kind, chosen["id"], chosen["label"], digest(value.encode()), result, offset,
            fp.get("backend_node_id"),
        )
        return {"status": "ready"}
    effect = before.receipt(state, value)
    if kind == "editor":
        return {"status": "confirmed" if result else "mismatch", "basis": "focused_editor_exact",
                "session_effect": effect}
    settled = verify_viewport(before.baseline, result, recipe.postcondition["expect"])
    return {"status": settled["status"], "basis": "visible_map_status", "session_effect": effect}


async def inspect_recipe(server, claim, request):
    try:
        async with asyncio.timeout(12):
            result = await _observe(server, claim, request)
        return BrowserReply("ok", "", False, result, dispatched=False)
    except (RecipeError, Refused) as exc:
        return _refusal(exc.code)
    except Exception:  # noqa: BLE001 - never serialize a driver, page or file error
        return _refusal("proof_unavailable")


async def _client(args):
    from .recipes.cli import run

    directory = session_dir(args.session)
    registry = coordination.Coordinator()
    owner = str(directory)
    async with registry.claim(owner, ["session/" + quote(owner, safe="")], timeout=5) as lock:
        state = load_session(directory)
        _scope(state)
        async with registry.claim(owner, [window_resource(state)], reservation=state.coordination_token,
                                  timeout=5) as claim:
            with coordination.activated(claim):
                runtime = holder.recorded_runtime(state.browser_holder, directory)
                surface._check_record(state, holder.holder_live(runtime))
                starting = args.recipe_cmd == "plan"
                require(not args.file, "proof_scope_unsupported")
                if starting:
                    _, plan = run(args)
                    path = Path(plan["path"])
                else:
                    path = Path(args.plan).absolute()
                match = re.fullmatch(r"plan-([a-f0-9]{32})-0\.json", path.name)
                require(match and path.parent == directory / "recipes", "proof_record_invalid")
                raw = _plan_bytes(directory, path.name)
                reply = await holder.RemoteBrowserOperations(runtime)._op(
                    "inspect_recipe", phase="begin" if starting else "verify",
                    run_id=match[1], digest=digest(raw))
                lock.check()
                claim.check()
                surface._check_record(state, holder.holder_live(runtime))
                require(load_session(directory) == state and raw == _plan_bytes(directory, path.name),
                        "proof_record_invalid")
                if reply.refused:
                    raise RecipeError(reply.refusal.code if reply.refusal else "proof_unavailable")
                require(reply.status == "ok" and reply.dispatched is False, "proof_unavailable")
                if starting:
                    require(reply.payload == {"status": "ready"}, "proof_unavailable")
                    return 0, plan
                status, basis = reply.payload["status"], reply.payload["basis"]
                require(status in ("confirmed", "mismatch") and basis in ("focused_editor_exact", "visible_map_status"),
                        "proof_unavailable")
                effect = reply.payload["session_effect"]
                require(effect in ("confirmed", "suspected_noop", "unverifiable", "partial"), "proof_unavailable")
                return int(status == "mismatch"), {"status": status, "basis": basis, "run_id": match[1],
                                                   "session_effect": effect,
                                                   "business_effect": "not established by this check"}


async def run_held(args):
    try:
        async with asyncio.timeout(25):
            return await _client(args)
    except RecipeError:
        raise
    except Refused as exc:
        raise RecipeError(exc.code) from None
    except Exception:  # noqa: BLE001 - never serialize a driver, page or file error
        raise RecipeError("proof_unavailable") from None
