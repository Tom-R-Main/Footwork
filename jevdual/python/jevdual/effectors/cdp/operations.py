"""Footwork's own browser operations over CDP, for a Chrome launched by :mod:`.launch`.

The DOM route qualifies plain native button activation on one connection; it is not the pointer/mouse
event sequence used by CUA. Typing, trusted input and navigation remain unavailable. Each ref binds the browser
incarnation, browser context, target, CDP session, main frame, its ``loaderId`` (document generation)
and the backend DOM node; any change refuses. A lost target is never recovered by URL.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import secrets
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from ..base import BrowserRefusal, BrowserReply
from .click import ACTIVATE, MARK_DOCUMENT, ROUTE, ButtonTarget, button_targets
from .filmed import (
    FILMED_CLICK,
    FILMED_ROUTE,
    HOVER_EVENTS,
    LOCATE_NODE,
    PRESS_EVENTS,
    UNFOCUSED_NOTE,
    FilmedTarget,
    border_center,
    build_locate_block,
    filmed_targets,
    is_unit_viewport_scale,
    parse_point,
)
from .launch import OwnedChrome, verify_endpoint
from .snapshot import STYLES, compose
from .transport import CdpClosed, CdpConnection, CdpError, CdpUnknownOutcome

log = logging.getLogger("jevdual.browser")

#: Non-web page targets (extension side panels, DevTools, chrome-untrusted) excluded from target binding (#4133).
_NON_WEB_URL_PREFIXES = ("chrome-extension://", "devtools://", "chrome-untrusted://")


def _is_web_page_target(info: dict[str, Any]) -> bool:
    if info.get("type") != "page":
        return False
    url = str(info.get("url") or "").strip().lower()
    return not url.startswith(_NON_WEB_URL_PREFIXES)


class _SessionFault(Exception):
    """Internal signal raised when a crash, detach, or blocking JS dialog interrupts a CDP session."""

    def __init__(self, reply: BrowserReply):
        self.reply = reply
        super().__init__(reply.text)


class _PreflightFault(_SessionFault):
    """Session fault detected strictly BEFORE sending the CDP command."""


class _InFlightFault(_SessionFault):
    """Session fault detected while a CDP command was already in flight."""


_SCROLL_ELEMENT_JS = r"""function(dx, dy) {
    if (!this || !this.isConnected || this.ownerDocument !== document) {
        return {status: 'stale_ref'};
    }
    const scrollable = el => {
        if (!el || el === document.documentElement || el === document.body) return false;
        const cs = getComputedStyle(el);
        const canY = dy !== 0 && el.scrollHeight > el.clientHeight + 1
            && ['auto', 'scroll', 'overlay'].includes(cs.overflowY);
        const canX = dx !== 0 && el.scrollWidth > el.clientWidth + 1
            && ['auto', 'scroll', 'overlay'].includes(cs.overflowX);
        return canY || canX;
    };
    let container = this;
    while (container && !scrollable(container)) {
        container = container.parentElement;
    }
    if (container && scrollable(container)) {
        const bx = container.scrollLeft, by = container.scrollTop;
        container.scrollBy({left: dx, top: dy, behavior: 'instant'});
        const ax = container.scrollLeft, ay = container.scrollTop;
        return {status: 'ok', scope: 'container', before_x: bx, before_y: by, after_x: ax, after_y: ay,
                moved: ax !== bx || ay !== by};
    }
    const bx = window.scrollX, by = window.scrollY;
    window.scrollBy({left: dx, top: dy, behavior: 'instant'});
    const ax = window.scrollX, ay = window.scrollY;
    return {status: 'ok', scope: 'viewport', before_x: bx, before_y: by, after_x: ax, after_y: ay,
            moved: ax !== bx || ay !== by};
}"""

_SCROLL_VIEWPORT_JS = r"""function(dx, dy) {
    const bx = window.scrollX, by = window.scrollY;
    window.scrollBy({left: dx, top: dy, behavior: 'instant'});
    const ax = window.scrollX, ay = window.scrollY;
    return {status: 'ok', scope: 'viewport', before_x: bx, before_y: by, after_x: ax, after_y: ay,
            moved: ax !== bx || ay !== by};
}"""


@dataclass(frozen=True)
class RefBinding:
    incarnation: float
    context_id: str
    target_id: str
    session_id: str
    frame_id: str
    loader_id: str
    backend_node_id: int
    execution_context_id: int | None = None
    button: ButtonTarget | None = None
    document_token: str | None = None
    actions: tuple[str, ...] = ()
    filmed: FilmedTarget | None = None


def _ok(payload: dict[str, Any]) -> BrowserReply:
    return BrowserReply("ok", "", False, MappingProxyType(payload))


def _refused(
    code: str,
    message: str,
    *,
    dispatched: bool | None = False,
    detail_extra: dict[str, Any] | None = None,
    route: str | None = None,
) -> BrowserReply:
    detail: dict[str, Any] | None = None
    if dispatched is False or detail_extra:
        detail = {}
        if dispatched is False:
            detail["delivery"] = "not_sent"
        if detail_extra:
            detail.update(detail_extra)
    refusal = BrowserRefusal(code, message, MappingProxyType(detail) if detail else None)
    payload = {"status": "refused", "refusal": {"code": code, "message": message, **({"detail": detail} if detail else {})}}
    return BrowserReply("refused", f"refused ({code}): {message}", False, MappingProxyType(payload), refusal,
                        dispatched=dispatched, route=route)


class CdpBrowserOperations:
    """One owned browser over one verified connection. Implements ``effectors.base.BrowserOperations``."""

    effector = "cdp"

    def __init__(self, chrome: OwnedChrome, conn: CdpConnection):
        self.chrome = chrome
        self.conn = conn
        self.browser_id = f"cdp:{chrome.pid}:{chrome.incarnation!r}"
        self._contexts: dict[str, str] = {}
        self._sessions: dict[str, str] = {}
        self._refs: dict[str, RefBinding] = {}
        self._ownership = asyncio.Lock()
        self._world_name = f"footwork-{secrets.token_hex(12)}"
        self._document_key = f"__footwork_document_{secrets.token_hex(16)}"
        self._click_unknown = False
        self._crashed_sessions: set[str] = set()
        self._detached_sessions: set[str] = set()
        self._detached_targets: set[str] = set()
        self._dialog_sessions: dict[str, dict[str, Any]] = {}
        self._event_queues: list[asyncio.Queue] = []
        self._session_event_queues: dict[str, tuple[asyncio.Queue, asyncio.Queue, asyncio.Queue]] = {}
        self._detach_q: asyncio.Queue | None = None
        if callable(getattr(conn, "listen", None)):
            self._detach_q = conn.listen("Target.detachedFromTarget")
            self._event_queues.append(self._detach_q)

    @classmethod
    async def connect(cls, chrome: OwnedChrome) -> CdpBrowserOperations:
        conn = await CdpConnection.open(chrome.browser_url)
        try:
            await verify_endpoint(conn, chrome)
        except BaseException:
            await conn.close()
            raise
        return cls(chrome, conn)

    async def close(self) -> None:
        self._refs.clear()
        if callable(getattr(self.conn, "unlisten", None)):
            for queue in self._event_queues:
                with contextlib.suppress(Exception):
                    self.conn.unlisten(queue)
        self._event_queues.clear()
        self._session_event_queues.clear()
        await self.conn.close()

    # ---- crash, detach & blocking JS dialog fast-fail (#5067, #6357)

    def _ensure_session_listeners(self, session_id: str) -> None:
        if session_id in self._session_event_queues or not callable(getattr(self.conn, "listen", None)):
            return
        crash_q = self.conn.listen("Inspector.targetCrashed", session_id=session_id)
        dialog_open_q = self.conn.listen("Page.javascriptDialogOpening", session_id=session_id)
        dialog_close_q = self.conn.listen("Page.javascriptDialogClosed", session_id=session_id)
        self._session_event_queues[session_id] = (crash_q, dialog_open_q, dialog_close_q)
        self._event_queues.extend((crash_q, dialog_open_q, dialog_close_q))

    def _record_detach(self, params: dict[str, Any]) -> None:
        sid = params.get("sessionId")
        tid = params.get("targetId")
        if isinstance(sid, str) and sid:
            self._detached_sessions.add(sid)
            for tab, mapped in list(self._sessions.items()):
                if mapped == sid:
                    del self._sessions[tab]
        if isinstance(tid, str) and tid:
            self._detached_targets.add(tid)
            self._sessions.pop(tid, None)

    def _drain_events(self) -> None:
        if self._detach_q is not None:
            while True:
                try:
                    self._record_detach(self._detach_q.get_nowait())
                except asyncio.QueueEmpty:
                    break
        for sid, (crash_q, open_q, close_q) in self._session_event_queues.items():
            while True:
                try:
                    crash_q.get_nowait()
                    self._crashed_sessions.add(sid)
                except asyncio.QueueEmpty:
                    break
            while True:
                try:
                    self._dialog_sessions[sid] = open_q.get_nowait()
                except asyncio.QueueEmpty:
                    break
            while True:
                try:
                    close_q.get_nowait()
                    self._dialog_sessions.pop(sid, None)
                except asyncio.QueueEmpty:
                    break

    def _session_fault(self, session_id: str, tab_id: str | None) -> BrowserReply | None:
        self._drain_events()
        if session_id in self._crashed_sessions:
            return _refused("target_crashed", "the bound page renderer crashed (Inspector.targetCrashed)")
        if session_id in self._detached_sessions or (tab_id and tab_id in self._detached_targets):
            return _refused("target_detached", "the bound page session detached (Target.detachedFromTarget)")
        if session_id in self._dialog_sessions:
            dtype = str(self._dialog_sessions[session_id].get("type") or "javascript")
            return _refused(
                "javascript_dialog_blocking",
                f"a blocking {dtype} dialog is open on the page (Page.javascriptDialogOpening)",
            )
        return None

    async def _send_guarded(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        session_id: str | None = None,
        tab_id: str | None = None,
        timeout: float = 10.0,
    ) -> dict[str, Any]:
        """Send a CDP command while failing fast on renderer crash, session detach, or blocking JS dialog."""
        if session_id is not None:
            self._ensure_session_listeners(session_id)
            fault = self._session_fault(session_id, tab_id)
            if fault is not None:
                raise _PreflightFault(fault)
        if session_id is None or session_id not in self._session_event_queues:
            return await self.conn.send(method, params, session_id=session_id, timeout=timeout)

        crash_q, open_q, _ = self._session_event_queues[session_id]

        async def _watch_fault() -> BrowserReply:
            async def _wait_crash() -> str:
                await crash_q.get()
                self._crashed_sessions.add(session_id)
                return "crash"

            async def _wait_dialog() -> str:
                info = await open_q.get()
                self._dialog_sessions[session_id] = info
                return "dialog"

            async def _wait_detach() -> str:
                assert self._detach_q is not None
                while True:
                    info = await self._detach_q.get()
                    self._record_detach(info)
                    if (
                        session_id in self._detached_sessions
                        or (tab_id and tab_id in self._detached_targets)
                    ):
                        return "detach"

            watchers = [
                asyncio.create_task(_wait_crash()),
                asyncio.create_task(_wait_dialog()),
            ]
            if self._detach_q is not None:
                watchers.append(asyncio.create_task(_wait_detach()))
            try:
                await asyncio.wait(watchers, return_when=asyncio.FIRST_COMPLETED)
            finally:
                for w in watchers:
                    if not w.done():
                        w.cancel()
                for w in watchers:
                    with contextlib.suppress(asyncio.CancelledError, Exception):
                        await w
            reply = self._session_fault(session_id, tab_id)
            return reply or _refused("target_detached", "the bound page session was interrupted")

        send_task = asyncio.create_task(self.conn.send(method, params, session_id=session_id, timeout=timeout))
        watch_task = asyncio.create_task(_watch_fault())
        try:
            done, _ = await asyncio.wait((send_task, watch_task), return_when=asyncio.FIRST_COMPLETED)
            if send_task in done:
                watch_task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await watch_task
                return send_task.result()
            fault_reply = watch_task.result()
            send_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await send_task
            raise _InFlightFault(fault_reply)
        except BaseException:
            for t in (send_task, watch_task):
                if not t.done():
                    t.cancel()
            for t in (send_task, watch_task):
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await t
            raise

    # ---- binding

    async def prepare(self, *, pid: int, window_id: int) -> BrowserReply:
        if pid != self.chrome.pid or not self.chrome.alive():
            return _refused("browser_identity_mismatch", "the requested browser is not the launched one")
        return _ok({"status": "ok"})

    async def _pages(self) -> list[dict[str, Any]]:
        infos = (await self.conn.send("Target.getTargets")).get("targetInfos") or []
        return [t for t in infos if _is_web_page_target(t)]

    async def bind(self, *, pid: int, window_id: int) -> BrowserReply:
        """Bind the owned browser's one page. Several pages are ambiguous in this slice and refuse."""
        if pid != self.chrome.pid or not self.chrome.alive():
            return _refused("browser_identity_mismatch", "the requested browser is not the launched one")
        pages = await self._pages()
        if len(pages) != 1:
            return _refused("browser_binding_ambiguous" if pages else "browser_binding_unavailable",
                            f"the owned browser has {len(pages)} pages; exactly one is supported")
        page = pages[0]
        self._contexts[page["targetId"]] = str(page.get("browserContextId") or "")
        return _ok({
            "status": "ok",
            "target_id": self.browser_id,
            "tabs": [{"tab_id": page["targetId"], "active": True, "url": page.get("url", ""),
                      "title": page.get("title", "")}],
        })

    async def _session(self, target_id: str, tab_id: str | None) -> tuple[str, str] | BrowserReply:
        self._drain_events()
        if target_id != self.browser_id or not self.chrome.alive():
            return _refused("target_changed", "the bound browser is not the one this session launched")
        if tab_id and tab_id in self._detached_targets:
            return _refused("target_detached", "the bound page session detached (Target.detachedFromTarget)")
        existing = self._sessions.get(tab_id or "")
        if existing is not None:
            fault = self._session_fault(existing, tab_id)
            if fault is not None:
                return fault
        page = next((p for p in await self._pages() if p.get("targetId") == tab_id), None)
        if page is None:
            return _refused("target_changed", "the bound page no longer exists; it is not rebound by URL")
        context = str(page.get("browserContextId") or "")
        if self._contexts.get(tab_id or "") != context:
            return _refused("target_changed", "the bound page changed browser context")
        if tab_id not in self._sessions:
            attached = await self.conn.send("Target.attachToTarget", {"targetId": tab_id, "flatten": True})
            session_id = attached["sessionId"]
            self._sessions[tab_id] = session_id
            if callable(getattr(self.conn, "listen", None)):
                self._ensure_session_listeners(session_id)
                for enable_method in ("Page.enable", "Inspector.enable"):
                    with contextlib.suppress(CdpError):
                        await self.conn.send(enable_method, session_id=session_id, timeout=2.0)
        session_id = self._sessions[tab_id]
        self._ensure_session_listeners(session_id)
        fault = self._session_fault(session_id, tab_id)
        if fault is not None:
            return fault
        return session_id, context

    async def _main_frame(self, session: str, *, tab_id: str | None = None) -> tuple[dict[str, Any], int]:
        tree = (await self._send_guarded("Page.getFrameTree", session_id=session, tab_id=tab_id)).get("frameTree") or {}

        def count(node: dict[str, Any]) -> int:
            return sum(1 + count(child) for child in node.get("childFrames") or [])

        return tree.get("frame") or {}, count(tree)

    # ---- observation

    async def snapshot(self, *, target_id: str, tab_id: str | None) -> BrowserReply:
        async with self._ownership:
            self._refs.clear()
            try:
                return await self._snapshot(target_id=target_id, tab_id=tab_id)
            except _SessionFault as fault:
                return fault.reply

    async def _snapshot(self, *, target_id: str, tab_id: str | None) -> BrowserReply:
        bound = await self._session(target_id, tab_id)
        if isinstance(bound, BrowserReply):
            return bound
        session, context = bound
        frame, child_frames = await self._main_frame(session, tab_id=tab_id)
        loader = frame.get("loaderId")
        if not loader:
            return _refused("document_unavailable", "the page reports no document generation")
        try:
            world = await self._send_guarded("Page.createIsolatedWorld", {
                "frameId": frame.get("id"), "worldName": self._world_name,
            }, session_id=session, tab_id=tab_id)
        except CdpError:
            return _refused("document_unavailable", "the observation's isolated context is unavailable")
        execution_context = world.get("executionContextId")
        if type(execution_context) is not int or execution_context <= 0:
            return _refused("document_unavailable", "the observation reports no isolated context")
        document_token = secrets.token_hex(16)
        try:
            marked = await self._send_guarded("Runtime.callFunctionOn", {
                "executionContextId": execution_context, "functionDeclaration": MARK_DOCUMENT,
                "arguments": [{"value": self._document_key}, {"value": document_token}],
                "returnByValue": True, "awaitPromise": False,
            }, session_id=session, tab_id=tab_id)
        except (CdpError, CdpClosed, CdpUnknownOutcome):
            return _refused("document_unavailable", "the observation's private document marker is unavailable")
        remote = marked.get("result") if isinstance(marked, dict) else None
        if (not isinstance(remote, dict) or marked.get("exceptionDetails")
                or remote.get("value") != {"status": "document_marked", "token": document_token}):
            return _refused("document_unavailable", "the observation's private document marker was not established")
        ax = await self._send_guarded("Accessibility.getFullAXTree", session_id=session, tab_id=tab_id, timeout=20)
        document = await self._send_guarded("DOM.getDocument", {"depth": -1, "pierce": True}, session_id=session,
                                            tab_id=tab_id, timeout=20)
        layout = await self._send_guarded("DOMSnapshot.captureSnapshot", {"computedStyles": list(STYLES)},
                                          session_id=session, tab_id=tab_id, timeout=20)
        metrics = await self._send_guarded("Page.getLayoutMetrics", session_id=session, tab_id=tab_id)
        after, _ = await self._main_frame(session, tab_id=tab_id)
        # Page.getFrameTree splits the fragment from the URL used by the target
        # catalogue. A same-document navigation can change either without a new loader.
        if any(after.get(k) != frame.get(k) for k in ("loaderId", "id", "url", "urlFragment")):
            return _refused("document_changed", "the document or URL changed while it was being observed")
        url = str(frame.get("url") or "") + str(frame.get("urlFragment") or "")
        snapshot_id = secrets.token_hex(6)
        composed = compose(snapshot_id=snapshot_id, url=url, ax=ax, document=document,
                           dom_snapshot=layout, metrics=metrics, child_frames=child_frames)
        refs_list = composed.semantic.get("refs") or []
        buttons = button_targets(document, refs_list, composed.backend)
        filmed = filmed_targets(document, refs_list, composed.backend)
        actions_by_ref = {
            r["ref"]: tuple(str(a) for a in (r.get("actions") or ()))
            for r in refs_list
            if isinstance(r, dict) and isinstance(r.get("ref"), str)
        }
        for ref, backend in composed.backend.items():
            self._refs[ref] = RefBinding(self.chrome.incarnation, context, str(tab_id), session,
                                         str(frame.get("id")), str(loader), backend, execution_context,
                                         buttons.get(backend), document_token,
                                         actions_by_ref.get(ref, ()), filmed.get(backend))
        return _ok({**composed.semantic, "document": {"frame_id": frame.get("id"), "loader_id": loader}})

    async def locate(
        self, *, target_id: str, tab_id: str | None, ref: str, point: Any = None
    ) -> BrowserReply:
        """Read-only filmed locate in the observation's pinned isolated world.

        Scrolls, focuses and dispatches nothing, and preserves existing refs.
        """
        parsed_point: tuple[float, float] | None = None
        if point is not None:
            parsed_point = parse_point(point)
            if parsed_point is None:
                return _refused("invalid_point", "locate point must contain two finite numbers x and y",
                                dispatched=False)
        async with self._ownership:
            obj: str | None = None
            session_id: str | None = None
            try:
                binding = await self.validate(target_id=target_id, tab_id=tab_id, ref=ref)
                if isinstance(binding, BrowserReply):
                    return binding
                if type(binding.execution_context_id) is not int or binding.execution_context_id <= 0:
                    return _refused("document_unavailable", "the observation's isolated context is unavailable",
                                    dispatched=False)
                if not binding.document_token:
                    return _refused("document_unavailable", "the observed document has no private marker",
                                    dispatched=False)
                session_id = binding.session_id
                resolved = await self._send_guarded("DOM.resolveNode", {
                    "backendNodeId": binding.backend_node_id,
                    "executionContextId": binding.execution_context_id,
                }, session_id=session_id, tab_id=tab_id)
                obj = (resolved.get("object") or {}).get("objectId")
                if not isinstance(obj, str) or not obj:
                    return _refused("stale_ref", "the exact observed node could not be resolved", dispatched=False)
                arguments: list[dict[str, Any]] = [
                    {"value": self._document_key},
                    {"value": binding.document_token},
                ]
                if parsed_point is not None:
                    arguments.extend([{"value": parsed_point[0]}, {"value": parsed_point[1]}])
                located_res = await self._send_guarded("Runtime.callFunctionOn", {
                    "objectId": obj,
                    "functionDeclaration": LOCATE_NODE,
                    "arguments": arguments,
                    "returnByValue": True,
                    "awaitPromise": False,
                }, session_id=session_id, tab_id=tab_id)
                remote = located_res.get("result") if isinstance(located_res, dict) else None
                located_val = (
                    remote.get("value")
                    if isinstance(remote, dict) and not located_res.get("exceptionDetails")
                    else None
                )
                if isinstance(located_val, dict) and located_val.get("status") == "refused":
                    code = located_val.get("code")
                    if code == "document_changed":
                        return _refused("document_changed", "the page document changed since it was observed",
                                        dispatched=False)
                    if code == "frame_mismatch":
                        return _refused("frame_mismatch", "the ref does not belong to the observed main frame",
                                        dispatched=False)
                    if code == "stale_ref":
                        return _refused("stale_ref", "the observed element is no longer in its document",
                                        dispatched=False)
                try:
                    box_reply = await self._send_guarded(
                        "DOM.getBoxModel",
                        {"backendNodeId": binding.backend_node_id},
                        session_id=session_id,
                        tab_id=tab_id,
                    )
                    box = border_center(box_reply)
                except CdpError:
                    box = None
                try:
                    metrics = await self._send_guarded(
                        "Page.getLayoutMetrics",
                        session_id=session_id,
                        tab_id=tab_id,
                    )
                except CdpError:
                    metrics = None
                after_frame, _ = await self._main_frame(session_id, tab_id=tab_id)
                if (after_frame.get("id"), after_frame.get("loaderId")) != (binding.frame_id, binding.loader_id):
                    return _refused("document_changed", "the page loaded a new document while locating the target",
                                    dispatched=False)
            except _SessionFault as fault:
                return fault.reply
            except CdpClosed:
                return _refused("browser_connection_closed", "the connection closed before locate completed",
                                dispatched=False)
            except (CdpError, CdpUnknownOutcome):
                return _refused("browser_validation_unavailable", "read-only locate failed; nothing was dispatched",
                                dispatched=False)
            finally:
                if obj is not None and session_id is not None:
                    with contextlib.suppress(Exception):
                        await self.conn.send("Runtime.releaseObject", {"objectId": obj},
                                             session_id=session_id, timeout=0.2)
            locate_block = build_locate_block(located_val, box, metrics, expected_point=parsed_point)
            return BrowserReply(
                "ok",
                f"located {ref} in {tab_id}; nothing was scrolled or dispatched",
                False,
                MappingProxyType({
                    "status": "ok",
                    "mode": "locate",
                    "target_id": target_id,
                    "tab_id": tab_id,
                    "ref": ref,
                    "locate": locate_block,
                }),
                dispatched=False,
            )

    # ---- bounded native button activation; all other mutations remain unavailable

    async def validate(self, *, target_id: str, tab_id: str | None, ref: str) -> BrowserReply | RefBinding:
        """Re-establish the exact tuple a ref was observed under; any difference refuses."""
        binding = self._refs.get(ref)
        if binding is None:
            return _refused("stale_ref", "the ref is not from an observation of this connection")
        if binding.incarnation != self.chrome.incarnation:
            return _refused("target_changed", "the ref belongs to another browser incarnation")
        bound = await self._session(target_id, tab_id)
        if isinstance(bound, BrowserReply):
            return bound
        session, context = bound
        if (binding.target_id, binding.session_id, binding.context_id) != (tab_id, session, context):
            return _refused("target_changed", "the ref belongs to another page or session")
        try:
            frame, _ = await self._main_frame(session, tab_id=tab_id)
        except _SessionFault as fault:
            return fault.reply
        if (frame.get("id"), frame.get("loaderId")) != (binding.frame_id, binding.loader_id):
            return _refused("document_changed", "the page loaded a new document since it was observed")
        try:
            await self._send_guarded("DOM.describeNode", {"backendNodeId": binding.backend_node_id},
                                     session_id=session, tab_id=tab_id)
        except _SessionFault as fault:
            return fault.reply
        except CdpError:
            return _refused("stale_ref", "the observed element no longer exists")
        return binding

    async def _unqualified(self, operation: str, **ref: Any) -> BrowserReply:
        if "ref" in ref:
            checked = await self.validate(**ref)
            if isinstance(checked, BrowserReply):
                return checked
        return _refused(
            "browser_mutation_unqualified",
            f"{operation} through Footwork's own browser effector is not qualified yet; nothing was sent",
        )

    async def click(
        self, *, target_id: str, tab_id: str | None, ref: str, input_route: str,
        admission: Callable[[RefBinding], Awaitable[None]] | None = None,
        filmed_point: Any = None,
    ) -> BrowserReply:
        if filmed_point is not None:
            return await self._click_filmed(
                target_id=target_id, tab_id=tab_id, ref=ref, input_route=input_route,
                admission=admission, filmed_point=filmed_point,
            )
        async with self._ownership:
            if self._click_unknown:
                return _refused("browser_delivery_unknown", "an earlier activation is unresolved; no further click was sent")
            if input_route != "dom_event":
                return _refused("browser_route_unqualified", "only bounded native-button DOM activation is qualified")
            try:
                binding = await self.validate(target_id=target_id, tab_id=tab_id, ref=ref)
                if isinstance(binding, BrowserReply):
                    return binding
                if binding.button is None or binding.execution_context_id is None:
                    return _refused("browser_mutation_unqualified", "this control is outside the qualified native-button subset")
                if not binding.document_token:
                    return _refused("document_unavailable", "the observed document has no private marker; no activation was sent")
                resolved = await self._send_guarded("DOM.resolveNode", {
                    "backendNodeId": binding.backend_node_id,
                    "executionContextId": binding.execution_context_id,
                }, session_id=binding.session_id, tab_id=tab_id)
                obj = (resolved.get("object") or {}).get("objectId")
                if not isinstance(obj, str) or not obj:
                    return _refused("stale_ref", "the exact observed node could not be resolved")
            except _SessionFault as fault:
                return fault.reply
            except (CdpError, CdpClosed, CdpUnknownOutcome):
                return _refused("browser_validation_unavailable", "read-only target validation failed; no activation was sent")

            # A durable owner may authorize and commit admission after read-only resolution, but
            # before ref consumption or any possible activation. A refusal must release only the
            # read handle; it never enters the activation path.
            if admission is not None:
                try:
                    await admission(binding)
                except BaseException:
                    try:
                        await self.conn.send("Runtime.releaseObject", {"objectId": obj},
                                             session_id=binding.session_id, timeout=0.2)
                    except BaseException as exc:  # noqa: BLE001 - preserve the original refusal/cancellation
                        log.debug("CDP refused-read handle release unavailable (%s)", type(exc).__name__)
                    raise

            # Re-check session health after admission and BEFORE consuming refs or latching
            # _click_unknown: a crash/detach/dialog queued during admission proves zero
            # activation calls were sent.
            preflight_fault = self._session_fault(binding.session_id, tab_id)
            if preflight_fault is not None:
                try:
                    await self.conn.send("Runtime.releaseObject", {"objectId": obj},
                                         session_id=binding.session_id, timeout=0.2)
                except Exception as exc:  # noqa: BLE001
                    log.debug("CDP preflight-fault handle release unavailable (%s)", type(exc).__name__)
                return preflight_fault

            # Admission is connection-local. No fresh observation can reset ambiguity, and the
            # current observation is consumed before anything that might activate a control.
            self._refs.clear()
            self._click_unknown = True
            try:
                try:
                    result = await self._send_guarded("Runtime.callFunctionOn", {
                        "objectId": obj, "functionDeclaration": ACTIVATE,
                        "arguments": [{"value": binding.button.argument()}, {"value": self._document_key},
                                      {"value": binding.document_token}],
                        "returnByValue": True, "awaitPromise": False,
                    }, session_id=binding.session_id, tab_id=tab_id)
                except CdpClosed:
                    self._click_unknown = False
                    return _refused("browser_connection_closed", "the connection closed before activation was sent")
                except _PreflightFault as fault:
                    self._click_unknown = False
                    return fault.reply
                except asyncio.CancelledError:
                    raise  # the unknown latch survives cancellation
                except _InFlightFault:
                    # A crash, detach, or JS dialog during ACTIVATE means the click may have fired.
                    return self._unknown_click()
                except Exception:  # noqa: BLE001 - admission makes every unclassified loss unknown
                    return self._unknown_click()
                if not isinstance(result, dict):
                    return self._unknown_click()
                remote = result.get("result")
                value = remote.get("value") if isinstance(remote, dict) else None
                if result.get("exceptionDetails") or not isinstance(value, dict):
                    return self._unknown_click()
                if value.get("status") == "refused" and value.get("code") in {
                    "stale_ref", "button_changed", "button_disabled", "button_hidden", "button_validation_unavailable",
                    "document_changed",
                }:
                    self._click_unknown = False
                    return _refused(value["code"], "the native button changed or is ineligible; no activation was sent")
                if value == {"status": "invoked"}:
                    self._click_unknown = False
                    return BrowserReply("ok", "native button activation invoked; business effect unverified", False,
                                        MappingProxyType({"status": "ok", "route": ROUTE}),
                                        dispatched=True, route=ROUTE)
                return self._unknown_click()
            finally:
                try:
                    await self.conn.send("Runtime.releaseObject", {"objectId": obj},
                                         session_id=binding.session_id, timeout=0.2)
                except asyncio.CancelledError:
                    self._click_unknown = True
                    raise
                except Exception as exc:  # noqa: BLE001 - cleanup cannot settle or mask the activation
                    log.debug("CDP read-handle release unavailable (%s)", type(exc).__name__)

    async def _click_filmed(
        self, *, target_id: str, tab_id: str | None, ref: str, input_route: str,
        admission: Callable[[RefBinding], Awaitable[None]] | None = None,
        filmed_point: Any = None,
    ) -> BrowserReply:
        async with self._ownership:
            if self._click_unknown:
                return _refused("browser_delivery_unknown",
                                "no event was sent: an earlier activation is unresolved; no further click was sent",
                                dispatched=False, route=FILMED_ROUTE)
            if input_route != "dom_event":
                return _refused("browser_route_unqualified",
                                "no event was sent: filmed click requires input_route=dom_event",
                                dispatched=False, route=FILMED_ROUTE)
            parsed_point = parse_point(filmed_point)
            if parsed_point is None:
                return _refused("invalid_filmed_point",
                                "no event was sent: filmed_point must contain two finite numbers x and y",
                                dispatched=False, route=FILMED_ROUTE)
            try:
                binding = await self.validate(target_id=target_id, tab_id=tab_id, ref=ref)
                if isinstance(binding, BrowserReply):
                    return binding
                declared = (
                    "click" in binding.actions
                    or "type" in binding.actions
                    or (not binding.actions and binding.filmed is not None)
                )
                if not declared:
                    return _refused("browser_action_unavailable",
                                    f"no event was sent: ref {ref} does not declare click or type",
                                    dispatched=False, route=FILMED_ROUTE)
                if binding.filmed is None:
                    return _refused("browser_mutation_unqualified",
                                    "no event was sent: target identity could not be bounded for filmed click",
                                    dispatched=False, route=FILMED_ROUTE)
                if type(binding.execution_context_id) is not int or binding.execution_context_id <= 0:
                    return _refused("document_unavailable",
                                    "no event was sent: the observed document has no isolated context",
                                    dispatched=False, route=FILMED_ROUTE)
                if not binding.document_token:
                    return _refused("document_unavailable",
                                    "no event was sent: the observed document has no private marker",
                                    dispatched=False, route=FILMED_ROUTE)
                metrics = await self._send_guarded(
                    "Page.getLayoutMetrics", session_id=binding.session_id, tab_id=tab_id
                )
                scale_ok, (zoom, scale) = is_unit_viewport_scale(metrics)
                if not scale_ok:
                    return _refused(
                        "viewport_scale_mismatch",
                        f"no event was sent: viewport zoom ({zoom}) and pinch scale ({scale}) must both be 1",
                        dispatched=False,
                        route=FILMED_ROUTE,
                    )
                after_frame, _ = await self._main_frame(binding.session_id, tab_id=tab_id)
                if (after_frame.get("id"), after_frame.get("loaderId")) != (binding.frame_id, binding.loader_id):
                    return _refused("document_changed",
                                    "no event was sent: the page loaded a new document before filmed click",
                                    dispatched=False, route=FILMED_ROUTE)
                resolved = await self._send_guarded("DOM.resolveNode", {
                    "backendNodeId": binding.backend_node_id,
                    "executionContextId": binding.execution_context_id,
                }, session_id=binding.session_id, tab_id=tab_id)
                obj = (resolved.get("object") or {}).get("objectId")
                if not isinstance(obj, str) or not obj:
                    return _refused("stale_ref", "no event was sent: the exact observed node could not be resolved",
                                    dispatched=False, route=FILMED_ROUTE)
            except _SessionFault as fault:
                return fault.reply
            except CdpClosed:
                return _refused("browser_connection_closed",
                                "no event was sent: the connection closed before filmed click validation",
                                dispatched=False, route=FILMED_ROUTE)
            except (CdpError, CdpUnknownOutcome):
                return _refused("browser_validation_unavailable",
                                "no event was sent: read-only target validation failed",
                                dispatched=False, route=FILMED_ROUTE)

            if admission is not None:
                try:
                    await admission(binding)
                except BaseException:
                    try:
                        await self.conn.send("Runtime.releaseObject", {"objectId": obj},
                                             session_id=binding.session_id, timeout=0.2)
                    except BaseException as exc:  # noqa: BLE001 - preserve the original refusal/cancellation
                        log.debug("CDP refused-read handle release unavailable (%s)", type(exc).__name__)
                    raise

            preflight_fault = self._session_fault(binding.session_id, tab_id)
            if preflight_fault is not None:
                try:
                    await self.conn.send("Runtime.releaseObject", {"objectId": obj},
                                         session_id=binding.session_id, timeout=0.2)
                except Exception as exc:  # noqa: BLE001
                    log.debug("CDP preflight-fault handle release unavailable (%s)", type(exc).__name__)
                return preflight_fault

            self._refs.clear()
            self._click_unknown = True
            try:
                try:
                    result = await self._send_guarded("Runtime.callFunctionOn", {
                        "objectId": obj,
                        "functionDeclaration": FILMED_CLICK,
                        "arguments": [
                            {"value": binding.filmed.argument()},
                            {"value": self._document_key},
                            {"value": binding.document_token},
                            {"value": parsed_point[0]},
                            {"value": parsed_point[1]},
                        ],
                        "returnByValue": True,
                        "awaitPromise": False,
                    }, session_id=binding.session_id, tab_id=tab_id)
                except CdpClosed:
                    self._click_unknown = False
                    return _refused("browser_connection_closed",
                                    "no event was sent: the connection closed before filmed click was sent",
                                    dispatched=False, route=FILMED_ROUTE)
                except _PreflightFault as fault:
                    self._click_unknown = False
                    return fault.reply
                except asyncio.CancelledError:
                    raise
                except _InFlightFault:
                    return self._unknown_click(
                        route=FILMED_ROUTE,
                        message="filmed click may have reached the page; do not retry",
                    )
                except Exception:  # noqa: BLE001 - post-admission unclassified loss is always unknown
                    return self._unknown_click(
                        route=FILMED_ROUTE,
                        message="filmed click may have reached the page; do not retry",
                    )
                if not isinstance(result, dict):
                    return self._unknown_click(route=FILMED_ROUTE,
                                               message="filmed click returned no readable reply; do not retry")
                remote = result.get("result")
                value = remote.get("value") if isinstance(remote, dict) else None
                if result.get("exceptionDetails") or not isinstance(value, dict):
                    return self._unknown_click(route=FILMED_ROUTE,
                                               message="filmed click threw or returned no receipt; do not retry")
                complete = value.get("complete")
                stopped = value.get("stopped")
                count = value.get("count")
                last = value.get("last")
                hidden = value.get("hidden") is True
                unfocused = value.get("unfocused") is True
                if not isinstance(complete, bool) or type(count) is not int or count < 0 or not isinstance(last, str):
                    return self._unknown_click(route=FILMED_ROUTE,
                                               message="filmed click returned a malformed receipt; do not retry")
                if complete and stopped is None and count > 0 and last == "click":
                    self._click_unknown = False
                    text = f"dispatched synthetic DOM click on {ref} in {tab_id}; application effect is unverifiable"
                    if unfocused:
                        text += UNFOCUSED_NOTE
                    return BrowserReply(
                        "ok",
                        text,
                        False,
                        MappingProxyType({
                            "status": "ok",
                            "route": FILMED_ROUTE,
                            "events_sent": count,
                            "last_event": last,
                            "unfocused": unfocused,
                        }),
                        dispatched=True,
                        route=FILMED_ROUTE,
                    )
                if not complete and count == 0 and isinstance(stopped, str):
                    pre_send: dict[str, tuple[str, str]] = {
                        "document_changed": (
                            "document_changed",
                            "no event was sent: the page document changed since it was observed",
                        ),
                        "frame_mismatch": (
                            "frame_mismatch",
                            "no event was sent: the ref does not belong to the observed main frame",
                        ),
                        "detached": (
                            "stale_ref",
                            "no event was sent: the ref's node left its document before the click's first event",
                        ),
                        "document_hidden": (
                            "document_hidden",
                            "no event was sent: the document is not visible",
                        ),
                        "target_disabled": (
                            "target_disabled",
                            "no event was sent: the target is disabled, inert, or aria-hidden",
                        ),
                        "target_hidden": (
                            "target_hidden",
                            "no event was sent: the target is not visible",
                        ),
                        "target_changed": (
                            "target_changed",
                            "no event was sent: the target changed since it was observed",
                        ),
                        "invalid_filmed_point": (
                            "invalid_filmed_point",
                            "no event was sent: filmed_point must contain two finite numbers x and y",
                        ),
                        "not_under_pointer": (
                            (
                                "pointer_hidden",
                                (
                                    "no event was sent: the page hides or replaces the pointer over the ref's node "
                                    "(a pointer lock or its cursor style)"
                                ),
                            )
                            if hidden
                            else (
                                "not_under_pointer",
                                "no event was sent: the ref's node is not under the filmed point",
                            )
                        ),
                    }
                    if stopped in pre_send:
                        self._click_unknown = False
                        code, message = pre_send[stopped]
                        return _refused(code, message, dispatched=False, route=FILMED_ROUTE)
                if not complete and stopped == "left_pointer" and count > 0 and last in HOVER_EVENTS:
                    self._click_unknown = False
                    why = (
                        "the page hid or replaced the pointer over the ref's node"
                        if hidden
                        else "the ref's node left the filmed point"
                    )
                    code = "pointer_hidden" if hidden else "left_pointer"
                    message = f"no press or click was sent: {why} after {last} ({count} hover and move events were sent)"
                    return _refused(
                        code,
                        message,
                        dispatched=True,
                        detail_extra={
                            "delivery": "hover_only",
                            "events_sent": count,
                            "last_event": last,
                            "pressed": False,
                        },
                        route=FILMED_ROUTE,
                    )
                if not complete and stopped == "left_pointer" and count > 0 and last in PRESS_EVENTS:
                    self._click_unknown = False
                    why = (
                        "the page hid or replaced the pointer over the ref's node"
                        if hidden
                        else "the ref's node left the filmed point"
                    )
                    text = (
                        f"sent part of a synthetic DOM click on {ref} in {tab_id}: {why} after {last}, "
                        f"so the rest of the sequence was not sent and no click event was; "
                        f"{count} events were sent and application effect is unverifiable"
                    )
                    return BrowserReply(
                        "ok",
                        text,
                        False,
                        MappingProxyType({
                            "status": "ok",
                            "route": FILMED_ROUTE,
                            "partial": True,
                            "stopped": stopped,
                            "last_event": last,
                            "events_sent": count,
                            "pressed": True,
                            "hidden": hidden,
                        }),
                        dispatched=True,
                        route=FILMED_ROUTE,
                        effect="unverifiable",
                    )
                if not complete and stopped == "detached" and count > 0 and (last in HOVER_EVENTS or last in PRESS_EVENTS):
                    self._click_unknown = False
                    text = (
                        f"sent part of a synthetic DOM click on {ref} in {tab_id}: "
                        f"the ref's node left its document after {last}, "
                        f"so the rest of the sequence was not sent; application effect is unverifiable"
                    )
                    return BrowserReply(
                        "ok",
                        text,
                        False,
                        MappingProxyType({
                            "status": "ok",
                            "route": FILMED_ROUTE,
                            "partial": True,
                            "stopped": stopped,
                            "last_event": last,
                            "events_sent": count,
                            "pressed": last in PRESS_EVENTS,
                            "hidden": False,
                        }),
                        dispatched=True,
                        route=FILMED_ROUTE,
                        effect="unverifiable",
                    )
                return self._unknown_click(route=FILMED_ROUTE,
                                           message="filmed click returned a malformed receipt; do not retry")
            finally:
                try:
                    await self.conn.send("Runtime.releaseObject", {"objectId": obj},
                                         session_id=binding.session_id, timeout=0.2)
                except asyncio.CancelledError:
                    self._click_unknown = True
                    raise
                except Exception as exc:  # noqa: BLE001 - cleanup cannot settle or mask the activation
                    log.debug("CDP read-handle release unavailable (%s)", type(exc).__name__)

    def _unknown_click(self, *, route: str = ROUTE, message: str | None = None) -> BrowserReply:
        detail = {"delivery": "unknown", "retryable": False}
        refusal = BrowserRefusal(
            "browser_delivery_unknown",
            message or "native button activation may have happened; do not retry",
            MappingProxyType(detail),
        )
        return BrowserReply("refused", refusal.message, False, MappingProxyType({
            "status": "refused", "refusal": {"code": refusal.code, "message": refusal.message, "detail": detail},
        }), refusal, dispatched=None, route=route)

    def _unknown_scroll(self, reason: str = "CDP scroll may have reached Chrome; outcome unknown") -> BrowserReply:
        detail = {"delivery": "unknown", "retryable": False}
        refusal = BrowserRefusal("browser_delivery_unknown", reason, MappingProxyType(detail))
        return BrowserReply("refused", refusal.message, False, MappingProxyType({
            "status": "refused", "refusal": {"code": refusal.code, "message": refusal.message, "detail": detail},
        }), refusal, dispatched=None, route="cdp")

    async def scroll(
        self,
        *,
        target_id: str,
        tab_id: str | None,
        ref: str | None = None,
        direction: str = "down",
        amount: int = 600,
    ) -> BrowserReply:
        """Scroll a validated element's nearest scrollable container or the viewport in an isolated world."""
        deltas = {
            "down": (0, abs(amount)),
            "up": (0, -abs(amount)),
            "right": (abs(amount), 0),
            "left": (-abs(amount), 0),
        }
        if direction not in deltas:
            return _refused("invalid_scroll_direction", f"unsupported scroll direction {direction!r}; nothing was sent")
        dx, dy = deltas[direction]
        async with self._ownership:
            obj: str | None = None
            session_id: str | None = None
            mutating_sent = False
            try:
                if ref is not None:
                    binding = await self.validate(target_id=target_id, tab_id=tab_id, ref=ref)
                    if isinstance(binding, BrowserReply):
                        return binding
                    if binding.execution_context_id is None:
                        return _refused("document_unavailable", "the observed isolated context is unavailable")
                    session_id = binding.session_id
                    resolved = await self._send_guarded("DOM.resolveNode", {
                        "backendNodeId": binding.backend_node_id,
                        "executionContextId": binding.execution_context_id,
                    }, session_id=session_id, tab_id=tab_id)
                    obj = (resolved.get("object") or {}).get("objectId")
                    if not isinstance(obj, str) or not obj:
                        return _refused("stale_ref", "the observed element could not be resolved for scroll")
                    mutating_sent = True
                    result = await self._send_guarded("Runtime.callFunctionOn", {
                        "objectId": obj, "functionDeclaration": _SCROLL_ELEMENT_JS,
                        "arguments": [{"value": dx}, {"value": dy}],
                        "returnByValue": True, "awaitPromise": False,
                    }, session_id=session_id, tab_id=tab_id)
                else:
                    bound = await self._session(target_id, tab_id)
                    if isinstance(bound, BrowserReply):
                        return bound
                    session_id, _ = bound
                    frame, _ = await self._main_frame(session_id, tab_id=tab_id)
                    world = await self._send_guarded("Page.createIsolatedWorld", {
                        "frameId": frame.get("id"), "worldName": self._world_name,
                    }, session_id=session_id, tab_id=tab_id)
                    ctx = world.get("executionContextId")
                    if type(ctx) is not int or ctx <= 0:
                        return _refused("document_unavailable", "the isolated context is unavailable for scroll")
                    mutating_sent = True
                    result = await self._send_guarded("Runtime.callFunctionOn", {
                        "executionContextId": ctx, "functionDeclaration": _SCROLL_VIEWPORT_JS,
                        "arguments": [{"value": dx}, {"value": dy}],
                        "returnByValue": True, "awaitPromise": False,
                    }, session_id=session_id, tab_id=tab_id)
            except _PreflightFault as fault:
                return fault.reply
            except _InFlightFault as fault:
                if mutating_sent:
                    return self._unknown_scroll(
                        f"scroll interrupted after send ({fault.reply.text}); outcome unknown"
                    )
                return fault.reply
            except CdpClosed:
                return _refused("browser_connection_closed", "the connection closed before scroll was sent")
            except (CdpError, CdpUnknownOutcome):
                if mutating_sent:
                    return self._unknown_scroll()
                return _refused("browser_scroll_unavailable", "CDP scroll failed before send")
            finally:
                if obj is not None and session_id is not None:
                    with contextlib.suppress(Exception):
                        await self.conn.send("Runtime.releaseObject", {"objectId": obj},
                                             session_id=session_id, timeout=0.2)
            remote = result.get("result") if isinstance(result, dict) else None
            value = remote.get("value") if isinstance(remote, dict) else None
            if not isinstance(value, dict) or result.get("exceptionDetails"):
                return self._unknown_scroll("scroll returned no readable result after send; outcome unknown")
            if value.get("status") == "stale_ref":
                return _refused("stale_ref", "the observed element left its document before scroll")
            moved = bool(value.get("moved"))
            scope = str(value.get("scope") or "viewport")
            summary = (
                f"scrolled {scope} {direction} ({value.get('before_x')},{value.get('before_y')} -> "
                f"{value.get('after_x')},{value.get('after_y')})"
            )
            return BrowserReply(
                "ok",
                summary,
                False,
                MappingProxyType({"status": "ok", **value}),
                dispatched=True,
                route="cdp",
                effect="confirmed" if moved else "suspected_noop",
                evidence=(summary,),
            )

    async def type_text(
        self, *, target_id: str, tab_id: str | None, ref: str, text: str, replace: bool
    ) -> BrowserReply:
        return await self._unqualified("type", target_id=target_id, tab_id=tab_id, ref=ref)

    async def navigate(self, *, target_id: str, tab_id: str | None, url: str) -> BrowserReply:
        return await self._unqualified("navigate")
