"""``footwork``: point the dual-process loop at a running app and a task (P0, the operator surface).

    footwork run "Report the Team ID shown for com.execufunction.app" --app "Google Chrome" \\
        --url https://developer.apple.com/account/resources/identifiers/list \\
        --require "Reported the Team ID or that sign-in is needed; changed nothing"
    footwork run "Compute 6 times 7" --app Calculator --require "The display shows 42"
    footwork menu --app "Google Chrome"          # what System 1 would see, and how long it took
    footwork apps                                 # running apps the Driver can bind to

``--arm`` names the configuration in the experiments' terms. The default is ``guarded``, the one
the native and browser measurements favour (Q10b: 15 of 18 verified against dual's 13, at lower
cost): Muse as System 2 decides every step behind the gate. ``dual`` adds Jev as System 1 with the
arbiter's floors, escalating to System 2; ``s1_only`` runs Jev alone. Every arm has the verifier on
every done, the one authorization boundary
on every route, a trace and a screenshot per step under ``--out``. Nothing is typed from chat: text
comes from the task sentence or ``--secret NAME=VALUE`` placeholders. ``--authorize`` names the
labels the boundary stands down for (the one change the operator approved), and a paused run prints
the exact flag that would let it continue.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any

RUN_ARMS = ("guarded", "dual", "s1_only")


def run_arm(args: argparse.Namespace) -> str:
    """The configuration ``footwork run`` uses; ``--no-s2`` is the older spelling of ``s1_only``."""
    return "s1_only" if getattr(args, "no_s2", False) else getattr(args, "arm", "guarded")


def _split(s: str, sep: str) -> tuple[str, ...]:
    return tuple(x.strip() for x in s.split(sep) if x.strip())


def _native_menu_cap(value: str) -> int:
    try:
        count = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("native menu cap must be an integer from 1 to 1000") from None
    if not 1 <= count <= 1000:
        raise argparse.ArgumentTypeError("native menu cap must be an integer from 1 to 1000")
    return count


def _positive_pid(value: str) -> int:
    try:
        pid = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("PID must be a positive 32-bit integer") from None
    if not 0 < pid <= 0xFFFFFFFF:
        raise argparse.ArgumentTypeError("PID must be a positive 32-bit integer")
    return pid


def _out_dir(arg: str | None) -> Path:
    return Path(arg) if arg else Path("runs") / time.strftime("%Y%m%d-%H%M%S")


def _hyprland_window_clients() -> tuple[list[Any], bool]:
    """Return ``(clients, census_ok)`` for mapped Hyprland windows (``pid``, ``class``, ``initialClass``, ``xwayland``)."""
    if not sys.platform.startswith("linux"):
        return [], False
    import os
    import subprocess

    from jevdual.linux_guards import parse_hyprland_clients
    from jevdual.linux_pointer import LinuxPointerUnavailable, hyprland_ipc_query, hyprland_socket_path

    sock = hyprland_socket_path()
    if sock is not None:
        try:
            clients = parse_hyprland_clients(hyprland_ipc_query("j/clients", socket_path=sock, timeout_s=1.5))
            return [c for c in clients if c.mapped], True
        except (OSError, ValueError, TypeError, LinuxPointerUnavailable):
            pass

    if not os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
        return [], False
    try:
        proc = subprocess.run(
            ["hyprctl", "-j", "clients"],
            capture_output=True,
            text=True,
            timeout=1.5,
            check=False,
        )
        if proc.returncode != 0:
            return [], False
        clients = parse_hyprland_clients(proc.stdout)
        return [c for c in clients if c.mapped], True
    except Exception:  # noqa: BLE001 - fail open when compositor IPC is unavailable
        return [], False


def _hyprland_window_pids() -> tuple[set[int], bool]:
    """Return ``(pids, census_ok)`` for mapped Hyprland windows so non-.desktop GUI apps are never hidden."""
    clients, ok = _hyprland_window_clients()
    if not ok:
        return set(), False
    return {c.pid for c in clients if c.mapped}, True


_DEFAULT_HYPRLAND_WINDOW_PIDS = _hyprland_window_pids


async def _driver_window_pids(driver: Any) -> tuple[set[int], bool]:
    """Best-effort on-screen window owner PIDs from the active desktop driver."""
    if not hasattr(driver, "list_windows"):
        return set(), False
    try:
        from jevdual.effectors.cua import list_windows_input

        async with asyncio.timeout(2.0):
            response = await driver.list_windows(list_windows_input(pid=None, on_screen_only=True))
        windows = getattr(response, "windows", None)
        if not isinstance(windows, (list, tuple)):
            return set(), False
        pids = {
            int(w.pid)
            for w in windows
            if isinstance(getattr(w, "pid", None), int) and getattr(w, "pid", 0) > 0
        }
        return pids, True
    except Exception:  # noqa: BLE001 - driver window census is optional
        return set(), False


async def cmd_apps(args: argparse.Namespace) -> int:
    from jevdual.effectors import desktop_effector
    from jevdual.effectors.cua import list_apps_input

    show_all = bool(getattr(args, "all", False))
    fmt = getattr(args, "format", "text")
    driver = desktop_effector()
    window_pids: set[int] = set()
    census_ok = False
    try:
        apps = await driver.list_apps(list_apps_input())
        if not show_all:
            drv_pids, drv_ok = await _driver_window_pids(driver)
            window_pids |= drv_pids
            census_ok = census_ok or drv_ok
    finally:
        await driver.shutdown()

    hypr_clients: list[Any] = []
    if not show_all and sys.platform.startswith("linux"):
        if _hyprland_window_pids is _DEFAULT_HYPRLAND_WINDOW_PIDS:
            hypr_clients, hypr_ok = _hyprland_window_clients()
            hypr_pids = {c.pid for c in hypr_clients if c.mapped}
        else:
            hypr_pids, hypr_ok = _hyprland_window_pids()
        window_pids |= hypr_pids
        census_ok = census_ok or hypr_ok

    x11_status: dict[str, Any] | None = None
    if sys.platform.startswith("linux"):
        from jevdual.linux_guards import x11_display_socket_status

        x11_status = x11_display_socket_status()

    if show_all and fmt != "json":
        for a in sorted(apps.apps, key=lambda x: (x.name.casefold(), int(getattr(x, "pid", 0) or 0))):
            print(f"{int(getattr(a, 'pid', 0) or 0):>7}  {a.name}")
        return 0

    clients_by_pid: dict[int, list[Any]] = {}
    for client in hypr_clients:
        if client.mapped:
            clients_by_pid.setdefault(client.pid, []).append(client)

    hidden_not_running = 0
    hidden_background = 0
    groups: dict[tuple[str, str], dict[str, Any]] = {}
    for a in apps.apps:
        pid = int(getattr(a, "pid", 0) or 0)
        running_attr = getattr(a, "running", None)
        driver_running = bool(running_attr) if running_attr is not None else (pid > 0)
        kind = getattr(a, "kind", None)
        bundle_id = getattr(a, "bundle_id", None) or ""
        if not show_all:
            if not driver_running or pid <= 0:
                hidden_not_running += 1
                continue
            # Only classify unmatched Linux processes as background when a live window census succeeded;
            # otherwise fail open so visible X11/AppImage/non-.desktop GUI windows are never hidden.
            if (
                sys.platform.startswith("linux")
                and census_ok
                and hasattr(a, "kind")
                and kind != "desktop"
                and not bundle_id
                and pid not in window_pids
            ):
                hidden_background += 1
                continue

        resolved_records: list[dict[str, Any]] = []
        pid_clients = clients_by_pid.get(pid, [])
        if sys.platform.startswith("linux") and pid_clients:
            from jevdual.linux_guards import resolve_hyprland_app_identity

            visible_clients = [c for c in pid_clients if not c.hidden] or pid_clients
            seen_ident: set[tuple[str, str]] = set()
            for c in visible_clients:
                ident = resolve_hyprland_app_identity(
                    c.app_class,
                    initial_class=getattr(c, "initial_class", ""),
                    fallback_name=a.name,
                    fallback_bundle_id=bundle_id,
                )
                r_name = ident["name"] or a.name
                r_bundle = ident["bundle_id"] or ""
                key_pair = (r_name, r_bundle)
                if key_pair in seen_ident:
                    continue
                seen_ident.add(key_pair)
                resolved_records.append(
                    {
                        "name": r_name,
                        "bundle_id": r_bundle,
                        "window_class": ident.get("window_class"),
                        "aliases": ident.get("aliases") or [],
                        "xwayland": getattr(c, "xwayland", None),
                    }
                )
        if not resolved_records:
            resolved_records.append(
                {
                    "name": a.name,
                    "bundle_id": bundle_id,
                    "window_class": None,
                    "aliases": [],
                    "xwayland": None,
                }
            )

        for rec in resolved_records:
            r_name = rec["name"]
            r_bundle = rec["bundle_id"]
            key = (r_name, r_bundle)
            entry = groups.get(key)
            if entry is None:
                entry = {
                    "name": r_name,
                    "pids": [pid] if pid > 0 else [],
                    "running": driver_running,
                    "bundle_id": r_bundle or None,
                    "kind": kind,
                    "window_class": rec["window_class"],
                    "aliases": list(rec["aliases"]),
                    "xwayland": rec["xwayland"],
                }
                groups[key] = entry
            else:
                if pid > 0 and pid not in entry["pids"]:
                    entry["pids"].append(pid)
                entry["running"] = entry["running"] or driver_running
                if rec["window_class"] and not entry.get("window_class"):
                    entry["window_class"] = rec["window_class"]
                for alias in rec["aliases"]:
                    if alias not in entry["aliases"] and alias != entry["name"]:
                        entry["aliases"].append(alias)
                if entry.get("xwayland") is None and rec["xwayland"] is not None:
                    entry["xwayland"] = rec["xwayland"]

    rows = sorted(groups.values(), key=lambda r: (r["name"].casefold(), r["bundle_id"] or ""))
    for row in rows:
        row["pids"].sort()
        window_owners = [p for p in row["pids"] if p in window_pids]
        if window_owners:
            row["pid"] = window_owners[0]
        else:
            row["pid"] = row["pids"][0] if row["pids"] else 0

    if fmt == "json":
        payload_rows = []
        for row in rows:
            item: dict[str, Any] = {"name": row["name"], "pid": row["pid"], "pids": row["pids"], "running": row["running"]}
            if row["bundle_id"]:
                item["bundle_id"] = row["bundle_id"]
            if row["kind"] is not None:
                item["kind"] = row["kind"]
            if row.get("window_class"):
                item["window_class"] = row["window_class"]
            if row.get("aliases"):
                item["aliases"] = sorted(set(row["aliases"]), key=str.casefold)
            if row.get("xwayland") is not None:
                item["xwayland"] = row["xwayland"]
            payload_rows.append(item)
        apps_payload: dict[str, Any] = {
            "schema": "footwork.apps",
            "version": 1,
            "all": show_all,
            "window_census": "available" if census_ok else "unavailable",
            "apps": payload_rows,
            "hidden": {"not_running": hidden_not_running, "background": hidden_background},
        }
        if x11_status is not None and x11_status.get("configured"):
            apps_payload["x11_display"] = x11_status
        print(
            json.dumps(
                apps_payload,
                ensure_ascii=False,
                allow_nan=False,
            )
        )
        return 0

    for row in rows:
        extra = f"  [+{len(row['pids']) - 1} pids]" if len(row["pids"]) > 1 else ""
        print(f"{row['pid']:>7}  {row['name']}{extra}")
    hidden_parts = []
    if hidden_not_running:
        hidden_parts.append(f"{hidden_not_running} not running")
    if hidden_background:
        hidden_parts.append(f"{hidden_background} background")
    if hidden_parts:
        print(f"# {', '.join(hidden_parts)} hidden (desktop/window heuristic); footwork apps --all lists all")
    if x11_status is not None and x11_status.get("status") == "x11_display_unreachable":
        print(f"# warning: {x11_status['hint']}")
    return 0


def _hyprland_window_rows(pid: int) -> list[dict[str, Any]] | None:
    """Read-only Hyprland IPC window inventory for one exact PID on Linux Wayland.

    Returns ``None`` when not on Linux, when no Hyprland socket is configured, or if IPC fails.
    Never reads or returns titles belonging to other processes.
    """
    if sys.platform != "linux":
        return None
    from jevdual.linux_guards import hypr_numeric_window_id
    from jevdual.linux_pointer import LinuxPointerUnavailable, hyprland_ipc_query, hyprland_socket_path

    sock = hyprland_socket_path()
    if sock is None:
        return None
    try:
        raw = hyprland_ipc_query("j/clients", socket_path=sock, timeout_s=2.0)
        data = json.loads(raw)
    except (OSError, ValueError, TypeError, LinuxPointerUnavailable):
        return None
    if not isinstance(data, list):
        return None
    out: list[dict[str, Any]] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        item_pid = item.get("pid")
        if type(item_pid) is not int or item_pid != pid:
            continue
        if not bool(item.get("mapped", False)) or bool(item.get("hidden", True)):
            continue
        stable_id = str(item.get("stableId") or "")
        address = str(item.get("address") or "")
        wid = hypr_numeric_window_id(stable_id, address)
        raw_xw = item.get("xwayland")
        xwayland = raw_xw if isinstance(raw_xw, bool) else None
        at = item.get("at")
        size = item.get("size")
        bounds: list[float] | None = None
        if (
            isinstance(at, list)
            and len(at) >= 2
            and isinstance(size, list)
            and len(size) >= 2
            and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (at[0], at[1], size[0], size[1]))
            and float(size[0]) > 0
            and float(size[1]) > 0
        ):
            bounds = [float(at[0]), float(at[1]), float(size[0]), float(size[1])]
        app_class = str(item.get("class") or item.get("initialClass") or "").strip()
        initial_class = str(item.get("initialClass") or "").strip()
        row: dict[str, Any] = {
            "pid": item_pid,
            "window_id": wid,
            "title": item.get("title"),
            "xwayland": xwayland,
            "bounds": bounds,
            "bindable": False,
        }
        if app_class:
            row["class"] = app_class
        if initial_class and initial_class != app_class:
            row["initial_class"] = initial_class
        out.append(row)
    return out


async def cmd_windows(args: argparse.Namespace) -> int:
    """Inventory only; a listed ID grants no action or modal/parent association."""
    from jevdual.effectors import desktop_effector
    from jevdual.effectors.cua import list_windows_input

    payload: dict[str, Any] = {"read_only": True, "pid": args.pid, "source": "cua.list_windows",
                               "on_screen_only": True, "association_verified": False, "windows": []}
    driver, failure, rows = None, None, []
    try:
        driver = desktop_effector()
        async with asyncio.timeout(5):
            response = await driver.list_windows(list_windows_input(pid=args.pid, on_screen_only=True))
        windows = response.windows
        if not isinstance(windows, (list, tuple)) or len(windows) > 256:
            failure = "window_inventory_limit"
        else:
            seen = set()
            for window in windows:
                unreadable = object()
                pid, identifier, title = (getattr(window, key, unreadable) for key in ("pid", "window_id", "title"))
                if type(pid) is not int or pid != args.pid:
                    failure = "window_inventory_owner_unverified"
                    break
                if type(identifier) is not int or not 0 < identifier <= 0xFFFFFFFF:
                    failure = "window_inventory_id_unreadable"
                    break
                if identifier in seen:
                    failure = "window_inventory_duplicate_id"
                    break
                if title is not None and (not isinstance(title, str) or len(title) > 4096):
                    failure = "window_inventory_title_unreadable"
                    break
                seen.add(identifier)
                rows.append({"pid": pid, "window_id": identifier, "title": title})
    except TimeoutError:
        failure = "window_inventory_timeout"
    except Exception:  # noqa: BLE001 - never disclose unrelated titles or raw driver diagnostics
        failure = "window_inventory_failed"
    finally:
        if driver is not None:
            try:
                async with asyncio.timeout(2):
                    await driver.shutdown()
            except Exception:  # noqa: BLE001 - cleanup failure is an explicit unsuccessful inventory
                failure = "window_inventory_cleanup_failed"
    if not failure and not rows:
        hypr_rows = _hyprland_window_rows(args.pid)
        if hypr_rows:
            if len(hypr_rows) > 256:
                failure = "window_inventory_limit"
            else:
                seen_hypr: set[int] = set()
                validated: list[dict[str, Any]] = []
                for row in hypr_rows:
                    pid = row.get("pid")
                    identifier = row.get("window_id")
                    title = row.get("title")
                    if type(pid) is not int or pid != args.pid:
                        failure = "window_inventory_owner_unverified"
                        break
                    if type(identifier) is not int or not 0 < identifier <= 0xFFFFFFFF:
                        failure = "window_inventory_id_unreadable"
                        break
                    if identifier in seen_hypr:
                        failure = "window_inventory_duplicate_id"
                        break
                    if title is not None and (not isinstance(title, str) or len(title) > 4096):
                        failure = "window_inventory_title_unreadable"
                        break
                    seen_hypr.add(identifier)
                    validated.append(row)
                if not failure:
                    rows = validated
                    payload["source"] = "hyprland.ipc"
                    payload["association_verified"] = False
                    payload["hint"] = (
                        "Hyprland IPC inventory only (window_id is a compositor ID, not a verified "
                        "X11/CUA handle; bindable is false)"
                    )
    if failure:
        payload["error"] = failure
    elif not rows:
        payload["error"] = "no_windows_for_pid"
    else:
        payload["windows"] = sorted(rows, key=lambda row: row["window_id"])
    if sys.platform.startswith("linux") and not failure and payload.get("source") != "cua.list_windows" or (
        sys.platform.startswith("linux") and payload.get("error") == "no_windows_for_pid"
    ):
        from jevdual.linux_guards import x11_display_socket_status

        x11_status = x11_display_socket_status()
        if x11_status.get("status") == "x11_display_unreachable":
            payload["x11_display"] = x11_status
            existing_hint = payload.get("hint")
            payload["hint"] = (
                f"{existing_hint}; {x11_status['hint']}" if existing_hint else x11_status["hint"]
            )
    print(json.dumps(payload, sort_keys=True))
    return 4 if "error" in payload else 0


async def cmd_check_artifact(args: argparse.Namespace) -> int:
    """External-artifact equality needs no Driver, model, session, or carried value."""
    from jevdual.artifacts import check_artifact

    result = check_artifact(Path(args.path), Path(args.expected_file), args.expected_sha256)
    print(json.dumps(result, sort_keys=True))
    return 0 if result["ok"] else 6


async def cmd_menu(args: argparse.Namespace) -> int:
    from jevdual.session import cmd_menu as _session_cmd_menu

    return await _session_cmd_menu(args)


def _step_line(o: Any) -> str:
    d = o.decision
    head = f"{d.operation} p={d.operation_confidence:.2f}" if d else "-"
    tgt = ""
    if d and d.target is not None and o.menu is not None:
        c = o.menu.menu.candidate(d.target)
        tgt = f" [{d.target}] {c.label if c else '?'!r}"
    what = o.verdict.reason[:70] if o.verdict else ""
    eff = f" -> {o.effect.effect}" if o.effect else ""
    times = f"menu {o.menu_ms / 1000:.1f}s jev {o.jev_ms / 1000:.1f}s"
    if o.llm_ms:
        times += f" s2 {o.llm_ms / 1000:.1f}s"
    return f"step {o.step:>2} {o.system}: {head}{tgt}{eff} | {what} | {times}"


async def cmd_llm_probe(_: argparse.Namespace) -> int:
    """Cost-free readiness check for Track 1 coding-agent CLIs and Track 2 BYOK API keys."""
    from jevdual.providers import probe_providers_detailed

    print(json.dumps(probe_providers_detailed(), indent=2, sort_keys=True))
    return 0


async def cmd_run(args: argparse.Namespace) -> int:
    from jevdual.effectors import desktop_effector, require_available

    require_available("desktop")
    from jevdual.policy import JevExtraMissingError, JevPolicy, require_typesafe_sdk

    arm = run_arm(args)
    try:
        AsyncTypeSafeClient = require_typesafe_sdk(f"footwork run (--arm {arm})").AsyncTypeSafeClient
    except JevExtraMissingError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    from jevdual.arbiter import Arbiter, ArbiterPolicy
    from jevdual.authorize import Authorizer
    from jevdual.desktop import NativeAgent
    from jevdual.desktop_s2 import NativeS2
    from jevdual.keys import load_keys
    from jevdual.native import NativeBridge, find_window
    from jevdual.providers import chat_fn, cost_basis, sanitize_llm_spec
    from jevdual.trace import TraceWriter
    from jevdual.verify import ArbiterHook, Verifier

    keys = load_keys()
    if not keys.get("TYPESAFE_API_KEY"):
        print("TYPESAFE_API_KEY missing (0400 file under ~/.config/jevdual)", file=sys.stderr)
        return 2
    # Validate and construct the System 2 chat provider BEFORE touching desktop windows or opening --url.
    chat = None
    llm_spec = getattr(args, "llm", None)
    if arm != "s1_only":
        try:
            chat = chat_fn(llm_spec)
        except ModuleNotFoundError as exc:
            if exc.name == "browser_use" or (exc.name or "").startswith("browser_use."):
                print(
                    f"--llm {llm_spec!r} requires the [agent] extra (browser-use); "
                    "install jevdual[agent] or use a Track 1 coding-agent CLI (claude-code/codex/antigravity)",
                    file=sys.stderr,
                )
                return 2
            raise
        except (SystemExit, ValueError) as exc:
            print(str(exc), file=sys.stderr)
            return 2
        if chat is None and arm == "guarded":
            if llm_spec is None:
                print(
                    "MODEL_API_KEY missing: the guarded arm needs System 2 (or pass --llm / --arm s1_only)",
                    file=sys.stderr,
                )
            else:
                print(
                    f"--llm {llm_spec!r} could not supply System 2 for the guarded arm",
                    file=sys.stderr,
                )
            return 2
        if chat is None:
            print(
                "System 2 unavailable: running System 1 only (escalations end the run)",
                file=sys.stderr,
            )
    out = _out_dir(args.out)
    out.mkdir(parents=True, exist_ok=True)
    requirements = _split(args.require or "", ";")
    authorized = _split(args.authorize or "", ",")
    t_start = time.perf_counter()
    marks: list[tuple[str, float]] = []

    def mark(what: str) -> None:
        marks.append((what, time.perf_counter() - t_start))

    from jevdual.target_exclusion import (
        ExcludedTargetPolicyError,
        ExcludedTargetRefusal,
        TargetIdentity,
        active_exclusion_policy,
        resolve_driver_target_identity,
    )

    try:
        exclusion_policy = active_exclusion_policy(args=args)
        if not exclusion_policy.empty:
            exclusion_policy.require_allowed(TargetIdentity(app_name=args.app or ""), context="run")
    except ExcludedTargetPolicyError as exc:
        print(f"excluded_target_policy_invalid: {exc}", file=sys.stderr)
        return 2
    except ExcludedTargetRefusal as exc:
        print(f"excluded_target: {exc}", file=sys.stderr)
        return 4
    driver = desktop_effector()
    mark("driver up")
    try:
        pid, wid, title = await find_window(driver, args.app, title_contains=args.window or "")
        if not exclusion_policy.empty:
            resolved_identity = await resolve_driver_target_identity(
                driver, pid, window_id=wid, app_name=args.app or "", policy=exclusion_policy
            )
            exclusion_policy.require_allowed(resolved_identity, context="run")
        from jevdual.posture import ExecutionPolicy

        bridge = NativeBridge(
            driver,
            pid,
            wid,
            policy=ExecutionPolicy(args.mode),
            live_check=True,
            exclusion_policy=exclusion_policy,
            app_name=args.app or "",
        )
        mark(f"bound to {args.app} window {wid} {title[:40]!r} ({args.mode})")
        if args.url:
            from urllib.parse import urlsplit

            from jevdual.native import address_bar, navigate_in_window

            try:
                first = await navigate_in_window(bridge, args.url)
            except LookupError as exc:
                print(f"--url: {exc}", file=sys.stderr)
                return 2
            host = urlsplit(args.url).netloc
            bar = address_bar(first)
            shown = (bar.value or "") if bar else ""
            if host and host not in shown and host not in first.menu.page_text:
                print(
                    f"after opening {args.url} the window's address bar reads {shown[:80]!r}. "
                    "Not running against a page that did not open.",
                    file=sys.stderr,
                )
                return 2
            mark(f"opened {args.url} in a new tab of window {wid} (address bar {shown[:50]!r})")
        trace = TraceWriter(out / "trace.jsonl")
        async with AsyncTypeSafeClient() as client:
            policy = JevPolicy(client)
            verifier = Verifier(client)
            hook = ArbiterHook(verifier, requirements, use_trajectory=True)
            s2 = (
                NativeS2(
                    chat,
                    policy=ArbiterPolicy.from_toml(),
                    verifier=verifier,
                    authorized_actions=authorized,
                )
                if chat is not None
                else None
            )
            agent = NativeAgent(
                bridge,
                policy,
                task=args.task,
                requirements=requirements,
                arbiter=Arbiter.from_toml(),
                verifier=hook,
                trace=trace,
                run_id=out.name,
                max_steps=args.steps,
                s2=s2,
                s1_enabled=arm != "guarded",
                answer_expected=args.answer,
                secrets=_secrets(args.secret, args.app),
                authorizer=Authorizer(
                    policy=ArbiterPolicy.from_toml(),
                    authorized_actions=authorized,
                    judge=verifier.judge_destructive if s2 is not None else None,
                ),
            )
            agent.screenshot_dir = out / "screenshots"
            mark("agent ready")
            run = await agent.run()
            mark(f"run {run.status}")
        trace.close()
    finally:
        await driver.shutdown()

    for o in run.steps:
        print(_step_line(o))
    print()
    print(f"status: {run.status}: {run.reason[:200]}")
    if run.answer:
        tag = "answer" if run.answer_verified else "answer (unverified; " + run.answer_reason[:120] + ")"
        print(f"{tag}: {run.answer}")
    if run.status == "paused":
        label = _paused_label(run.reason)
        if label:
            print(f"to continue with that action authorized, rerun with: --authorize {label!r}")
    print(f"trace: {out / 'trace.jsonl'}; screenshots: {out / 'screenshots'}")
    print("timeline: " + "; ".join(f"{w} at {t:.1f}s" for w, t in marks))
    (out / "run.json").write_text(
        json.dumps(
            {
                "task": args.task,
                "app": args.app,
                "url": args.url,
                "llm": (sanitize_llm_spec(llm_spec) or "meta") if s2 is not None else "none",
                "cost_basis": cost_basis(llm_spec or "meta") if s2 is not None else "none",
                "requirements": requirements,
                "authorized": authorized,
                "status": run.status,
                "reason": run.reason,
                "answer": run.answer,
                "answer_verified": run.answer_verified,
                "steps": len(run.steps),
                "timeline": marks,
            },
            indent=1,
        )
    )
    return 0 if run.status == "done" else 1


def _paused_label(reason: str) -> str | None:
    import re

    m = re.search(r"on (?:click|type|append|enter|key|hotkey|menu) '([^']+)'", reason) or re.search(
        r"'([^']+)'", reason
    )
    return m.group(1) if m else None


def _secrets(pairs: list[str] | None, app: str) -> Any:
    if not pairs:
        return None
    from jevdual.secrets import SecretStore

    values = {}
    for p in pairs:
        if "=" not in p:
            raise SystemExit(f"--secret takes NAME=VALUE, not {p!r}")
        k, v = p.split("=", 1)
        values[k.strip()] = v
    return SecretStore({f"app://{app}": values})


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="footwork", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run a task in a running app")
    r.add_argument("task")
    r.add_argument("--app", required=True, help="the running app's name as the Driver lists it")
    r.add_argument("--url", help="open this URL in a new tab first (Chrome, Safari) and bind to that window")
    r.add_argument("--window", help="bind to the window whose title contains this")
    r.add_argument("--require", default="", help="semicolon-separated requirements the verifier checks")
    r.add_argument(
        "--authorize", default="", help="comma-separated labels the authorization boundary stands down for"
    )
    r.add_argument("--secret", action="append", help="NAME=VALUE the task refers to as {NAME}; never printed")
    r.add_argument("--steps", type=int, default=20)
    r.add_argument("--answer", action="store_true", help="the task asks for a reported value")
    r.add_argument(
        "--arm",
        default="guarded",
        choices=RUN_ARMS,
        help="guarded: System 2 decides every step behind the gate (default, the measured baseline); "
        "dual: Jev as System 1, System 2 on escalation; s1_only: Jev alone",
    )
    r.add_argument("--no-s2", action="store_true", help="same as --arm s1_only")
    r.add_argument(
        "--llm",
        default=None,
        help="System 2 provider (default: legacy meta/MODEL_API_KEY): claude-code, codex, antigravity, "
        "opencode, anthropic (claude-haiku-5-5), sonnet (claude-sonnet-5-5), openai, openrouter, gemini, "
        "custom:<url>|<model>, meta",
    )
    r.add_argument("--out", help="run directory (default runs/<timestamp>)")
    r.add_argument(
        "--mode",
        default="background_only",
        choices=("background_only", "foreground_permitted", "exclusive_desktop"),
        help="execution posture: background_only never takes the foreground (default); foreground_permitted "
        "takes it only after 3 s without your input; exclusive_desktop claims this desktop for the command",
    )
    from jevdual.target_exclusion import add_exclusion_arguments

    add_exclusion_arguments(r)
    r.set_defaults(fn=cmd_run)
    m = sub.add_parser("menu", help="print the menu System 1 would see")
    m.add_argument("--app", required=True)
    m.add_argument("--window")
    m.add_argument("--menu-bar", action="store_true")
    add_exclusion_arguments(m)
    m.set_defaults(fn=cmd_menu)
    a = sub.add_parser("apps", help="list running desktop apps (use --all for non-running and background processes)")
    a.add_argument("--all", action="store_true", help="include non-running installed apps and background processes")
    a.add_argument("--format", choices=("text", "json"), default="text", help="output format (default text)")
    a.set_defaults(fn=cmd_apps)
    windows = sub.add_parser("windows", help="read-only on-screen window IDs/titles for one PID, including untitled panels")
    windows.add_argument("--pid", type=_positive_pid, required=True, help="inventory only this exact positive process ID")
    windows.set_defaults(fn=cmd_windows)
    llm_p = sub.add_parser("llm", help="inspect configured System 2 coding-agent and API providers")
    llm_sub = llm_p.add_subparsers(dest="llm_cmd", required=True)
    llm_probe = llm_sub.add_parser("probe", help="cost-free readiness check for local CLIs and API keys")
    llm_probe.set_defaults(fn=cmd_llm_probe)

    from jevdual import session as S
    from jevdual import target_wait

    def common(sp: argparse.ArgumentParser) -> None:
        sp.set_defaults(_session_command=True)
        sp.add_argument("--session", help="session directory (default $FOOTWORK_SESSION or runs/session)")
        sp.add_argument("--text", type=int, default=3000, help="page text characters to print")

    st = sub.add_parser("start", help="bind a window and start a session you drive as System 2")
    st.add_argument("task")
    st.add_argument("--app", default="Google Chrome", help="the running app (native route)")
    st.add_argument(
        "--pid",
        type=int,
        help="native route: bind only this owned process; never search another app instance",
    )
    st.add_argument(
        "--browser", action="store_true", help="footwork's own Chrome through the Driver's DevTools route"
    )
    st.add_argument("--url")
    st.add_argument("--private-grant", help="single authorized post-sign-in browser workspace")
    window_selector = st.add_mutually_exclusive_group()
    window_selector.add_argument("--window", help="native window title substring")
    window_selector.add_argument("--window-id", type=int, help="native exact positive CGWindowID; requires --pid and includes untitled windows")
    st.add_argument(
        "--native-menu-cap", type=_native_menu_cap, default=160,
        help="native candidate budget, persisted for this session (1-1000; default: 160)",
    )
    st.add_argument("--require", default="")
    st.add_argument("--authorize", default="")
    st.add_argument("--answer", action="store_true")
    st.add_argument("--authority", help="opt-in native durable mode: absolute shared authority database path")
    st.add_argument(
        "--finder-manifest", help="durable Finder only: owned fixture manifest for stable file:/ selectors"
    )
    st.add_argument(
        "--ticket-manifest",
        help="durable native Chrome: pre-bind an owned ticket ledger and exact artifact/fields",
    )
    st.add_argument(
        "--native-url", help="native Chrome only: exact HTTP numeric-loopback URL required before every input"
    )
    st.add_argument(
        "--native-title", help="native Chrome only: required fixture title nonce (requires --native-url)"
    )
    st.add_argument(
        "--mode",
        default="background_only",
        choices=("background_only", "foreground_permitted", "exclusive_desktop"),
        help="execution posture: background_only never takes the foreground (default); foreground_permitted "
        "takes it only after 3 s without your input; exclusive_desktop claims this desktop for the command",
    )
    st.add_argument(
        "--pointer-motion",
        choices=("off", "filmed"),
        default="off",
        help="filmed (exclusive_desktop; native or --browser): the real pointer travels to each target like a person's",
    )
    from jevdual.performance import MAX_CAPTURE_FPS, MIN_CAPTURE_FPS, MINIMUM_DWELL_FRAMES, PROFILE_NAMES
    from jevdual.take_events import cmd_take
    from jevdual.take_export import add_arguments as add_export_arguments

    st.add_argument("--timeline", action="store_true", help="write an action ledger from filmed session start")
    tk = sub.add_parser(
        "take",
        help="bound, export, or offline-verify a private take ledger and proof directory",
    )
    common(tk)
    tk.add_argument("boundary", choices=("begin", "end", "export", "verify"))
    tk.add_argument(
        "target",
        nargs="?",
        default=None,
        metavar="EXPORT_DIR",
        help="for `take verify`: path to the exported four-file take proof directory",
    )
    add_export_arguments(tk)
    tk.add_argument(
        "--export-dir",
        dest="export_dir",
        metavar="DIR",
        default=None,
        help="for `take verify`: optional alias for EXPORT_DIR",
    )
    tk.add_argument(
        "--backend",
        choices=("auto", "native", "pure"),
        default="auto",
        help="for `take verify`: proof verifier backend (default: auto)",
    )
    tk.add_argument(
        "--allow-non-private",
        action="store_true",
        help="for `take verify`: allow proof files with group/other permissions",
    )
    tk.set_defaults(fn=cmd_take)
    st.add_argument("--performance-profile", choices=PROFILE_NAMES,
                    help="opt in to session motion, typing, wheel and reading pace with --pointer-motion filmed")
    st.add_argument(
        "--capture-fps", type=float, metavar="RATE",
        help=f"declare {MIN_CAPTURE_FPS} to {MAX_CAPTURE_FPS} fps (fractional rates allowed) with "
             "--mode exclusive_desktop, --pointer-motion filmed and an explicit non-legacy --performance-profile. "
             f"Allow at least {MINIMUM_DWELL_FRAMES} frame periods after a moving approach. "
             "This does not start or verify a recording.",
    )
    st.add_argument("--keep-out", action="append", metavar="X,Y,W,H",
                    help="filmed: protected viewport rectangle in CSS px, repeatable")
    st.add_argument("--rest-candidate", action="append", metavar="X,Y",
                    help="filmed: extra resting point for park --reveal, repeatable")
    st.add_argument("--cursor-footprint", metavar="DX,DY,W,H",
                    help="cursor image bounds relative to the hotspot, in screen points")
    st.add_argument("--rest", help="filmed: X,Y in viewport CSS px where footwork park rests the pointer")
    st.add_argument("--type-delay-ms", type=int, default=65, help="filmed: milliseconds between typed characters")
    add_exclusion_arguments(st)
    common(st)
    st.set_defaults(fn=S.cmd_start)
    pk = sub.add_parser("park", help="filmed take: move the pointer to the rest position, or to X Y (viewport CSS px)")
    pk.add_argument("--reveal", metavar="X,Y,W,H",
                    help="clear a result rectangle only if covered and a safe rest point exists")
    pk.add_argument("--hover-dependent", action="store_true", help="preserve a result that requires hover")
    pk.add_argument("x", type=float, nargs="?")
    pk.add_argument("y", type=float, nargs="?")
    pk.add_argument("--place", action="store_true", help="setup only, off camera: one move, no path admission")
    pk.add_argument("--format", choices=("text", "json"), default="text", help="output format (default text)")
    common(pk)
    pk.set_defaults(fn=S.cmd_park)
    pt = sub.add_parser("point", help="filmed take: move the pointer over the one element named LABEL, delivering nothing")
    pt.add_argument("label", help="the accessible name, or its unique start (Scene 1:)")
    pt.add_argument("--format", choices=("text", "json"), default="text", help="output format (default text)")
    common(pt)
    pt.set_defaults(fn=S.cmd_point)
    ko = sub.add_parser("keep-out", help="filmed take: set the keep-out (X,Y,W,H viewport CSS px) or turn it off")
    ko.add_argument("rect", help="X,Y,W,H in viewport CSS px, or off")
    common(ko)
    ko.set_defaults(fn=S.cmd_keep_out)
    lk = sub.add_parser("look", help="observe; prints the receipt for the last action")
    lk.add_argument("--menu-bar", action="store_true", help="native: also list the app's menu items")
    lk.add_argument(
        "--no-screenshot", action="store_true",
        help="skip optional PNG capture for this look, including every --until poll",
    )
    target_wait.arguments(lk)
    lk.add_argument("--format", choices=("text", "json"), default="text", help="output format (default text)")
    common(lk)
    lk.set_defaults(fn=S.cmd_look)
    inspect = sub.add_parser(
        "inspect-target", help="record fresh target-bound visual evidence without judging or executing"
    )
    inspect.add_argument("target", help="fresh element ID, or a unique label on a complete observation")
    inspect.add_argument(
        "--operation", default="click", choices=("click", "hover", "type", "append", "enter", "scroll")
    )
    inspect.add_argument(
        "--postcondition", required=True, help="required effect to inspect; this command does not verify it"
    )
    common(inspect)
    inspect.set_defaults(fn=S.cmd_inspect_target)
    from jevdual.visual_native import cmd_visual_check

    visual = sub.add_parser("visual-check", help="record one native advisory visual predicate; never execute")
    visual.add_argument("--request", required=True, help="JSON request manifest inside the session")
    visual.add_argument("--provider", choices=("decisions",), help="explicitly enable one provider request")
    visual.add_argument(
        "--disclose", action="store_true", help="allow this session capture and supplied asset upload"
    )
    visual.add_argument(
        "--timeout", type=float, default=10.0, help="operational deadline; not an admission setting"
    )
    visual.add_argument("--max-bytes", type=int, default=4_000_000)
    visual.add_argument("--max-input-tokens", type=int, default=64_000)
    visual.add_argument(
        "--max-calls",
        type=int,
        choices=(1, 2),
        default=1,
        help="fixed workflow cap; two permits one changed-evidence recovery",
    )
    visual.add_argument("--max-cost", type=float, default=0.0064)
    common(visual)
    visual.set_defaults(fn=cmd_visual_check)
    do_ops_help = "operation and arguments: " + ", ".join(S.DO_OPERATIONS) + " (see `footwork schema do`)"
    do = sub.add_parser("do", help="dispatch one action through the boundary and get its receipt")
    do.add_argument("words", nargs="+", metavar="OPERATION", help=do_ops_help)
    do.add_argument("--token", help="durable mode: replay this immutable request without sending input again")
    do.add_argument(
        "--authorize", default="", help="stand the boundary down for these labels, this action only"
    )
    do.add_argument("--settle", type=float, default=S.SETTLE_S)
    target_wait.arguments(do, action=True)
    do.add_argument(
        "--no-judge",
        action="store_true",
        help="explicit keyword/replacement-only mode; skips Jev judgment on click/menu/key/enter/navigation",
    )
    do.add_argument("--from", dest="from_session", help="the session an @NAME value was read in")
    do.add_argument(
        "--web-text-delivery", choices=("foreground",),
        help="explicit native macOS web type delivery; needs the focus-guarded CUA pin and foreground posture",
    )
    do.add_argument(
        "--web-text-range", metavar="START:LENGTH",
        help="with foreground web type: replace only this already selected UTF-16 range; does not set selection",
    )
    do.add_argument(
        "--click-delivery", choices=("foreground",),
        help="explicit native macOS foreground click on a fresh qualified element, or one hit-tested pointer click that "
             "focuses a visible non-secret web text field; normal gates and idle policy apply",
    )
    do.add_argument(
        "--route",
        choices=("trusted", "dom"),
        help="browser mode: the click route (default dom; trusted for controls that ignore synthetic clicks)",
    )
    do.add_argument(
        "--snapshot-id",
        help="require this snapshot_id from the latest look; refuse with stale_ref before dispatch if mismatched",
    )
    do.add_argument(
        "--once-only",
        action="store_true",
        help="classify this action as once_only so repeat attempts fail closed with once_only_locked until granted",
    )
    common(do)
    do.set_defaults(fn=S.cmd_do)
    s1 = sub.add_parser("s1", help="System 1's proposal on the current observation")
    s1.add_argument("--act", action="store_true", help="dispatch it through `do`")
    s1.add_argument("--authorize", default="")
    s1.add_argument("--settle", type=float, default=S.SETTLE_S)
    common(s1)
    s1.set_defaults(fn=S.cmd_s1)
    dn = sub.add_parser("done", help="ask the verifier to accept the task as done")
    dn.add_argument("answer", nargs="?", default="")
    dn.add_argument(
        "--context-from",
        action="append",
        help="another surface's session directory: its receipts and carried values go on the verifier's trajectory",
    )
    dn.add_argument(
        "--no-judge",
        action="store_true",
        help="close session offline without TYPESAFE_API_KEY; records judge_skipped=true and effect_verification=not_asserted",
    )
    common(dn)
    dn.set_defaults(fn=S.cmd_done)
    rd = sub.add_parser("read", help="carry an element's value or label, with where it came from")
    rd.add_argument("target", nargs="?", default="", help="element id or label")
    rd.add_argument("--match", help="carry the first match of this regular expression in the text instead")
    rd.add_argument("--as", dest="name", required=True, help="the carried value's name, used as @NAME")
    rd.add_argument("--part", choices=("auto", "value", "label"), default="auto")
    common(rd)
    rd.set_defaults(fn=S.cmd_read)
    cf = sub.add_parser("check-file", help="exact oracle: a line of the file equals a carried value")
    cf.add_argument("path")
    cf.add_argument("ref", help="@NAME")
    cf.add_argument("--from", dest="from_session", help="the session the value was read in")
    cf.add_argument(
        "--appended",
        action="store_true",
        help="require the file to be its snapshot plus the value, once, at the end (see snapshot-file)",
    )
    common(cf)
    cf.set_defaults(fn=S.cmd_check_file)
    artifact = sub.add_parser(
        "check-artifact", help="read-only exact bytes against a digest-bound expected file"
    )
    artifact.add_argument("path")
    artifact.add_argument("--expected-file", required=True)
    artifact.add_argument("--expected-sha256", required=True)
    artifact.set_defaults(fn=cmd_check_artifact)
    gr = sub.add_parser("grant", help="allow one exact effect on one resource (the words `do` takes)")
    gr.add_argument("words", nargs="+", metavar="OPERATION", help=do_ops_help)
    gr.add_argument("--uses", type=int, default=1)
    gr.add_argument("--from", dest="from_session", help="the session an @NAME value was read in")
    common(gr)
    gr.set_defaults(fn=S.cmd_grant)
    sf = sub.add_parser(
        "snapshot-file", help="record a destination file before the work (check-file --appended)"
    )
    sf.add_argument("path")
    common(sf)
    sf.set_defaults(fn=S.cmd_snapshot_file)
    stt = sub.add_parser("status")
    stt.add_argument(
        "--reconcile",
        action="store_true",
        help="reconcile retained execution or pre-admitted independent ticket evidence; never resend input",
    )
    stt.add_argument("--operation", help="select one operation owned by this session")
    common(stt)
    stt.set_defaults(fn=S.cmd_status)
    stp = sub.add_parser("stop", help="cooperatively signal an active or pending session command to stop")
    stp.add_argument("--session", help="session directory (default $FOOTWORK_SESSION or runs/session)")
    stp.add_argument("--operation", help="optional operation ID to target")
    stp.set_defaults(fn=S.cmd_stop)
    from jevdual import linux_dev_qualify
    from jevdual.coordination_cli import add_parser
    from jevdual.glide import add_parser as add_glide
    from jevdual.linux_wayland_writer_cli import add_parser as add_writer
    from jevdual.mobile import add_parser as add_mobile
    from jevdual.point_drag import add_parser as add_drag_points
    from jevdual.preflight import cmd_preflight
    from jevdual.private_browser import add_parser as add_private
    from jevdual.recipes import add_parser as add_recipes
    from jevdual.surface_inspect import add_parser as add_surface
    from jevdual.workers import add_parser as add_workers

    add_surface(sub)
    add_workers(sub)
    pf = sub.add_parser("preflight", help="check an intended shot without dispatch or permission changes")
    common(pf)
    pf.add_argument("--plan", required=True, help="bounded shot/1 JSON file")
    pf.set_defaults(fn=cmd_preflight)
    add_private(sub)
    add_recipes(sub)
    add_writer(sub)
    linux_dev_qualify.add_parser(sub).set_defaults(fn=linux_dev_qualify.async_command)
    add_mobile(sub)
    add_drag_points(sub)
    add_glide(sub)
    add_parser(sub)
    return ap


def _augment_doctor_x11_payload(
    payload: dict[str, Any],
    *,
    x11_status: dict[str, Any] | None = None,
    strict: bool = False,
) -> bool:
    """Attach live Linux X11 socket liveness diagnostics to a ``footwork doctor`` payload.

    Returns ``True`` when ``strict`` mode should exit non-zero due to ``x11_display_unreachable``.
    """
    from jevdual.linux_guards import x11_display_socket_status

    status = x11_display_socket_status() if x11_status is None else x11_status
    payload["x11_display"] = status
    if status.get("status") != "x11_display_unreachable":
        return False
    blockers = payload.get("blockers")
    if isinstance(blockers, list) and "x11_display_unreachable" not in blockers:
        blockers.append("x11_display_unreachable")
    warnings = payload.get("warnings")
    hint = status.get("hint")
    if isinstance(warnings, list) and isinstance(hint, str) and hint and hint not in warnings:
        warnings.append(hint)
    if strict:
        payload["prerequisite_status"] = "blocked"
        return True
    return False


def main(argv: list[str] | None = None) -> int:
    from .agent_cli import route

    return route(argv, _legacy_main)


def _legacy_main(argv: list[str] | None = None) -> int:
    import logging

    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    try:
        from jevdual.session import run_command

        return asyncio.run(run_command(args))
    except (KeyboardInterrupt, SystemExit):
        raise
    except Exception as exc:  # noqa: BLE001 - every stop names its reason (G7 pilot, 2026-09-27)
        from jevdual.target_exclusion import ExcludedTargetPolicyError, ExcludedTargetRefusal

        if isinstance(exc, ExcludedTargetRefusal):
            from jevdual.session import _refuse_excluded_target

            return _refuse_excluded_target(exc)
        if isinstance(exc, ExcludedTargetPolicyError):
            from jevdual.session import _refuse_exclusion_policy_error

            return _refuse_exclusion_policy_error(exc)
        return _stopped(args, exc)


#: exit code for a command stopped by an error it could not handle
EXIT_STOPPED = 7


def _stopped(args: argparse.Namespace, exc: BaseException) -> int:
    """A command that fails outside its own handling stops with a named reason, logged to the session
    when there is one, instead of a traceback: `footwork start` on a TextEdit whose accessibility walk
    timed out printed a Rust-side DriverError trace and left no session behind."""
    reason = getattr(exc, "reason", None) or getattr(exc, "code", None) or type(exc).__name__
    raw_message = str(exc)
    if getattr(args, "_error_redactor", None) is not None:
        raw_message = args._error_redactor(raw_message)
    message = " ".join(raw_message.split())
    duplicate_prefix = f"{reason}: "
    while message.startswith(duplicate_prefix):
        message = message[len(duplicate_prefix):]
    if reason == "window_native_wayland":
        import re

        from jevdual.linux_guards import native_wayland_relaunch_hint, x11_display_socket_status

        app_name = str(getattr(args, "app", "") or "")
        quoted = re.match(r"^'([^']+)'", message)
        if quoted:
            app_name = quoted.group(1)
        x11_status = x11_display_socket_status() if sys.platform.startswith("linux") else None
        better_hint = native_wayland_relaunch_hint(app_name, x11_status=x11_status)
        old_hint = "relaunch with GDK_BACKEND=x11 / QT_QPA_PLATFORM=xcb"
        if old_hint in message:
            message = message.replace(old_hint, better_hint)
        elif x11_status and x11_status.get("status") == "x11_display_unreachable" and "x11_display_unreachable" not in message:
            message = f"{message}; {better_hint}"
    message = message[:300]
    print(f"stopped: {reason}: {message}", file=sys.stderr)
    session = getattr(args, "session", None)
    if session and getattr(args, "_session_owned", False) and (
        not getattr(args, "_durable_command", False) or getattr(args, "_authority_owned", False)
    ):
        from pathlib import Path

        d = Path(session)
        if d.is_dir():
            import json
            import time

            step = 0
            meta = d / "session.json"
            if meta.exists():
                try:
                    raw_meta = json.loads(meta.read_text())
                    if (
                        isinstance(raw_meta, dict)
                        and isinstance(raw_meta.get("step"), int)
                        and not isinstance(raw_meta.get("step"), bool)
                    ):
                        step = raw_meta["step"]
                except (OSError, ValueError):
                    pass
            with (d / "session.jsonl").open("a") as fh:
                fh.write(
                    json.dumps(
                        {"t": time.time(), "step": step, "kind": "stopped", "reason": reason, "message": message}
                    )
                    + "\n"
                )
    return EXIT_STOPPED


if __name__ == "__main__":
    sys.exit(main())
