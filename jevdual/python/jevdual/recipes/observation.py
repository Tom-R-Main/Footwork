"""Read-only view of a session's last saved observation, and scoped target selection.

Nothing here observes the live screen or writes the session. Selection runs over the candidates the
last ``footwork look`` (or ``do``) saved; the IDs it returns are valid only for that observation's
generation, which is why every plan records the generation and the scope it came from.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .errors import RecipeError, require


def session_dir(arg: str | None) -> Path:
    """Same default as ``footwork`` session commands: ``$FOOTWORK_SESSION`` or ``runs/session``."""
    return Path(arg or os.environ.get("FOOTWORK_SESSION") or "runs/session").resolve()


def origin_of(url: str) -> str:
    try:
        parts = urlsplit(url or "")
    except ValueError:
        return ""
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return ""
    port = f":{parts.port}" if parts.port else ""
    return f"{parts.scheme}://{parts.hostname}{port}"


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


@dataclass(frozen=True)
class Observation:
    directory: Path
    raw: dict[str, Any]

    @property
    def mode(self) -> str:
        return str(self.raw.get("mode") or "native")

    @property
    def app(self) -> str:
        return str(self.raw.get("app") or "")

    @property
    def url(self) -> str:
        return str(self.raw.get("last_url") or "")

    @property
    def candidates(self) -> list[dict[str, Any]]:
        return [c for c in self.raw.get("last_candidates") or [] if isinstance(c, dict)]

    @property
    def secret(self) -> bool:
        """A session that has handled a secret: recipe output withholds every observed value."""
        return bool(self.raw.get("secret_names"))

    @property
    def generation(self) -> dict[str, str]:
        return {"generation": str(self.raw.get("visual_generation") or ""),
                "snapshot": str(self.raw.get("last_snapshot") or "")}

    @property
    def scope(self) -> dict[str, Any]:
        """What must not change between a plan and its use: session, process, window, tab and origin."""
        # A CUA tab handle is local to one binding and can rotate on every look.
        # Only a complete persistent pin can stand in for that transient handle.
        tab = str(self.raw.get("browser_tab") or "")
        pin = self.raw.get("browser_target")
        if self.mode == "browser" and pin:
            require(isinstance(pin, dict) and pin.get("pid") == self.raw.get("pid")
                    and all(pin.get(k) for k in ("target", "incarnation", "profile", "port")),
                    "browser_pin_incomplete")
            tab = ""
        return {
            **({"browser_pin_sha256": _digest(pin)} if self.mode == "browser" and pin else {}),
            "dir": str(self.directory),
            "session_id": str(self.raw.get("session_id") or ""),
            "app": self.app,
            "mode": self.mode,
            "pid": self.raw.get("pid"),
            "window_id": self.raw.get("window_id"),
            "browser_tab": tab,
            "native_scope": self.raw.get("native_scope") or {},
            "posture": str(self.raw.get("posture") or ""),
            "authority": str(self.raw.get("authority") or ""),
            "origin": origin_of(self.url) if self.mode == "browser" else "",
        }

    @property
    def scope_sha256(self) -> str:
        return _digest(self.scope)

    def require_observed(self) -> None:
        gen = self.generation
        require(bool(gen["generation"]) and bool(gen["snapshot"]) and bool(self.candidates),
                "observation_required", "run `footwork look` first")

    def require_open(self) -> None:
        require(str(self.raw.get("status") or "open") == "open", "session_closed")
        require(self.raw.get("pending") is None, "action_pending_receipt",
                "the last `do` has no receipt yet; run `footwork look`")


def load_observation(directory: Path) -> Observation:
    directory = directory.resolve()
    meta = directory / "session.json"
    require(not meta.is_symlink(), "session_path_unsafe")
    try:
        raw = json.loads(meta.read_text())
    except FileNotFoundError:
        raise RecipeError("session_not_found", "start must complete before recipes run") from None
    except (ValueError, UnicodeError):
        raise RecipeError("session_unreadable") from None
    require(isinstance(raw, dict), "session_unreadable")
    if raw.get("dir"):
        require(Path(raw["dir"]).resolve() == directory, "session_path_mismatch")
    return Observation(directory=directory, raw=raw)


def _matches(spec: dict[str, str] | None, text: str | None) -> bool:
    if spec is None:
        return True
    if not isinstance(text, str) or not text:
        return False
    have, want = text.casefold().strip(), spec["text"].casefold().strip()
    if spec["match"] == "equals":
        return have == want
    if spec["match"] == "prefix":
        return have.startswith(want)
    return want in have


def candidates_matching(obs: Observation, selector: dict[str, Any]) -> list[dict[str, Any]]:
    roles = {r.casefold() for r in selector.get("role") or ()}
    operation = selector.get("operation")
    out = []
    for c in obs.candidates:
        if roles and str(c.get("role") or "").casefold() not in roles:
            continue
        if not _matches(selector.get("label"), c.get("label")):
            continue
        if not _matches(selector.get("section"), c.get("section")):
            continue
        if operation and operation not in (c.get("operations") or ()):
            continue
        out.append(c)
    return out


def select_unique(obs: Observation, name: str, selector: dict[str, Any]) -> dict[str, Any]:
    """The one candidate the selector names in this observation, or a typed refusal.

    The operation filter is applied last so that "present but not operable" is told apart from
    "absent" and from "ambiguous".
    """
    loose = {k: v for k, v in selector.items() if k != "operation"}
    found = candidates_matching(obs, loose)
    require(bool(found), "target_missing", name)
    if selector.get("operation"):
        operable = [c for c in found if selector["operation"] in (c.get("operations") or ())]
        require(bool(operable), "target_operation_unavailable", f"{name}: {selector['operation']}")
        found = operable
    require(len(found) == 1, "target_ambiguous", f"{name}: {len(found)} candidates; narrow with --section")
    chosen = found[0]
    require(type(chosen.get("id")) is int and chosen["id"] >= 0, "target_unaddressable", name)
    return chosen


def describe(candidate: dict[str, Any], *, secret: bool) -> dict[str, Any]:
    """A candidate as recipe output shows it: never its value, and in a secret session not even
    whether it holds one."""
    out = {"id": candidate.get("id"), "role": candidate.get("role"), "label": candidate.get("label"),
           "section": candidate.get("section"), "operations": list(candidate.get("operations") or ())}
    if candidate.get("offscreen"):
        out["offscreen"] = True
    if not secret:
        out["has_value"] = candidate.get("value") not in (None, "")
    return out
