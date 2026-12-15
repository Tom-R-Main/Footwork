"""Exercise one held editor command in a new isolated Linux X11 guest only."""

import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.metadata import version
from pathlib import Path

from jevdual import browser_driver, coordination
from jevdual.receipts import EFFECT_WORDS

from scripts.linux.portable_browser import (
    active_window,
    chrome_process,
    failure_code,
    fixture,
    isolated,
    stage,
    start_accessibility,
)
from scripts.linux.portable_desktop import command, owned_process, require, until
from scripts.linux.portable_input import ROOT, active_holder, cli, journal

TEXT = "First\n\n  Middle  \n\nLast\n"
EDITOR = "footwork.block-editor.replace-text"
PAGE = """<!doctype html><meta charset=utf-8><title>Scratch</title>
<textarea id=field rows=10 cols=50 aria-label="Draft" autofocus autocomplete=off></textarea>
<script>
const field = document.querySelector('#field');
let sequence = 0, events = 0, trusted = true;
addEventListener("input", e => { events++; trusted &&= e.isTrusted && e.target === field; }, true);
async function sample() {
    const values = [++sequence, document.hasFocus() && document.activeElement === field,
        events, trusted, field.value === "", field.value === EXPECTED];
    await fetch('sample', {method:'POST', body:JSON.stringify(values)});
    setTimeout(sample, 120);
}
requestAnimationFrame(() => requestAnimationFrame(sample));
</script>""".replace("EXPECTED", json.dumps(TEXT)).encode()
REQUIRED = ("accessibility", "start", "holder", "plan", "send", "compare", "done", "released", "cleanup")


@contextmanager
def scratch():
    """Independently sample fixture booleans without using the holder or a second CDP client."""
    prefix = "/" + secrets.token_hex(16) + "/"
    samples = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.headers.get("Host") != host or self.path not in (prefix, prefix + "evidence"):
                self.send_error(404)
                return
            if self.path == prefix:
                body, mime = PAGE, "text/html"
            else:
                last = samples[-1] if samples else None
                body = json.dumps({
                    "before": bool(samples) and samples[0][1][2:5] == [0, True, True],
                    "checks": {
                        "fresh": bool(last) and time.monotonic() - last[0] < 2,
                        "valid_stream": bool(last) and last[1][3],
                        "settled": len(samples) >= 2 and last[1][1] and last[1][1:] == samples[-2][1][1:],
                    },
                    "events": last[1][2] if last else 0,
                    "empty": bool(last) and last[1][4],
                    "exact": bool(last) and last[1][5],
                    "sequence": len(samples),
                }).encode()
                mime = "application/json"
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            size = self.headers.get("Content-Length", "")
            if (self.headers.get("Host") != host or self.headers.get("Origin") != "http://" + host
                    or self.path != prefix + "sample" or not size.isdigit() or not 1 <= int(size) <= 128):
                self.send_error(403)
                return
            row = json.loads(self.rfile.read(int(size)))
            if (not isinstance(row, list) or list(map(type, row)) != [int, bool, int, bool, bool, bool]
                    or row[0] != len(samples) + 1 or not 0 <= row[2] <= 256 or len(samples) >= 1800):
                self.send_error(400)
                return
            samples.append((time.monotonic(), row))
            self.send_response(204)
            self.end_headers()

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        host = "127.0.0.1:" + str(server.server_port)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield "http://" + host + prefix
        finally:
            server.shutdown()
            thread.join()


def recipe(result, *words):
    proc = subprocess.run([sys.executable, "-m", "jevdual.cli", "recipe", *words],
                          stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=35, check=False)
    row = {"step": words[0], "exit": proc.returncode}
    result["calls"].append(row)
    data = json.loads(proc.stdout)
    if proc.returncode:
        reason = data.get("code")
        if isinstance(reason, str) and re.fullmatch("[a-z][a-z_]{1,64}", reason):
            row["code"] = reason
    require(proc.returncode == 0, "recipe_failed")
    return data


def check_empty(registry, identity, token):
    # Ordinary sessions acquire per-command claims. Inspect the isolated registry
    # before any status call could prune a record. Never yield a foreign token.
    require(token == "" and registry.path.is_file() and not registry.path.is_symlink()
            and os.path.samestat(registry.path.stat(), identity), "unexpected_reservation")
    with registry.db() as db:
        counts = db.execute("SELECT (SELECT count(*) FROM requests), "
                            "(SELECT count(*) FROM reservations), (SELECT count(*) FROM grants)").fetchone()
    require(tuple(counts) == (0, 0, 0), "claims_remaining")


def measure(result, chrome, url):
    evidence = result["evidence"]
    registry = coordination.Coordinator()
    identity = registry.path.stat()
    check_empty(registry, identity, "")
    with stage(result, "start"):
        require(cli(result, "start", "Check local scratch field", "--browser", "--mode", "exclusive_desktop")
                == 0, "start_failed")
        state = json.loads((ROOT / "session.json").read_text())
    record, token = state["browser_holder"], state["coordination_token"]
    try:
        with stage(result, "holder"):
            check_empty(registry, identity, token)
            require(active_holder(record) and chrome.alive() and chrome.pid == state["pid"]
                    and active_window(chrome.pid) == state["window_id"] and state["last_url"] == url
                    and state["browser_target"]["pid"] == chrome.pid, "holder_identity")
            before = fixture(url)
            require(before["empty"] and not before["events"], "not_empty")
        with stage(result, "plan"):
            require(cli(result, "look") == 0, "look_failed")
            plan = recipe(result, "plan", EDITOR, "--held-proof", "--input-text", "text=" + TEXT)
            checked = recipe(result, "check", "--plan", plan["path"])
            require(checked["status"] == "current" and checked["commands"] == plan["commands"], "plan_changed")
            action, look, verify = checked["commands"]
            directory = str(ROOT.resolve())
            target = plan["targets"]["editor"]
            require(target["role"] == "textbox" and target["label"] == "Draft"
                    and action == ["footwork", "do", "--session", directory, "--snapshot-id",
                                   plan["generation"]["snapshot"], "type", str(target["id"]), TEXT]
                    and look == ["footwork", "look", "--session", directory]
                    and verify == ["footwork", "recipe", "verify", "--plan", plan["path"],
                                   "--session", directory, "--held-proof"], "unexpected_command")
        with stage(result, "send"):
            status = cli(result, *action[1:])
            result["calls"][-1]["step"] = "type"
            rows = journal("session.jsonl")
            sent = [r for r in rows if r["kind"] == "do"]
            receipts = [r for r in rows if r["kind"] == "receipt"]
            after = fixture(url)
            evidence.update(events=after["events"], exact=after["exact"], actions=len(sent), receipts=len(receipts))
            require(len(sent) == len(receipts) == 1, "missing_receipt")
            effect = receipts[0]["effect"]
            require(effect in EFFECT_WORDS, "unknown_effect")
            evidence.update(session_effect=effect, dispatched=sent[0].get("dispatched") is True)
            require(status == 0 and sent[0]["op"] == "type" and sent[0]["target_id"] == target["id"]
                    and not sent[0].get("error") and not sent[0]["secret"] and sent[0]["intended"] == TEXT
                    and evidence["dispatched"] and effect != "refused", "action_unverified")
        with stage(result, "compare"):
            require(cli(result, *look[1:]) == 0, "look_failed")
            verified = recipe(result, *verify[2:])
            independent = fixture(url, action=True)
            evidence.update(exact=independent["exact"], events=independent["events"])
            require(independent["sequence"] > before["sequence"] and independent["exact"]
                    and verified["basis"] == "focused_editor_exact" and verified["status"] == "confirmed"
                    and verified["session_effect"] == effect and journal("session.jsonl") == rows
                    and chrome.alive() and active_holder(record), "comparison_failed")
            evidence["comparison"] = verified["status"]
    finally:
        try:
            with stage(result, "done"):
                require(cli(result, "done") == 0 and not active_holder(record), "holder_cleanup")
        finally:
            with stage(result, "released"):
                check_empty(registry, identity, token)
                evidence["registry_empty"] = True


def run(commit):
    isolated()
    require(re.fullmatch("[a-f0-9]{40}", commit), "invalid_revision")
    os.environ.update(FOOTWORK_SESSION=str(ROOT.resolve()), FOOTWORK_BROWSER_HOLDER="1",
                      TMPDIR=str(Path.home() / "runtime"))
    result = {"schema": "footwork.recipe_holder/v1", "source": commit, "driver": version("cua-driver"),
              "checks": {}, "errors": {}, "calls": [], "evidence": {}}
    try:
        with owned_process("openbox"):
            until(lambda: "_NET_SUPPORTING_WM_CHECK(WINDOW)" in command("xprop", "-root", "_NET_SUPPORTING_WM_CHECK")
                  and "Openbox" in command("wmctrl", "-m"))
            with stage(result, "accessibility"):
                start_accessibility(result["evidence"])
            with scratch() as url:
                try:
                    with chrome_process(url) as chrome:
                        measure(result, chrome, url)
                finally:
                    with stage(result, "cleanup"):
                        require(browser_driver.chrome_pid() is None, "browser_remaining")
    except Exception as exc:  # noqa: BLE001 - no raw logs, diagnostics, labels, URLs or text
        result["errors"]["runtime"] = failure_code(exc)
    result["qualified"] = not result["errors"] and all(result["checks"].get(k) is True for k in REQUIRED)
    return result


if __name__ == "__main__":
    Path("receipt.json").write_text(json.dumps(run(sys.argv[1]), indent=2) + "\n")
