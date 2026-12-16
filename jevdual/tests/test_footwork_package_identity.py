"""Tests for first-class ``footwork`` package identity and optional ``footwork[jev]`` extra."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tomllib
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PYTHON_SRC = ROOT / "python"

_BLOCK_TYPESAFE_PRELUDE = """
import sys
class _BlockTypeSafe:
    def find_spec(self, fullname, path=None, target=None):
        if fullname == "typesafe_sdk" or fullname.startswith("typesafe_sdk."):
            raise ModuleNotFoundError(f"No module named {fullname!r}", name=fullname)
        return None
sys.meta_path.insert(0, _BlockTypeSafe())
sys.modules.pop("typesafe_sdk", None)
"""


def _run_blocked(code: str, *, extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["PYTHONPATH"] = f"{PYTHON_SRC}{os.pathsep}{ROOT}"
    env["JEVDUAL_PURE_PY"] = "1"
    env["FOOTWORK_LIVE"] = "0"
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [sys.executable, "-c", _BLOCK_TYPESAFE_PRELUDE + "\n" + code],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_footwork_public_package_exports():
    import footwork
    import footwork.cli as fw_cli
    import footwork.drivers as fw_drivers
    import footwork.guard as fw_guard
    import footwork.receipts as fw_receipts
    import jevdual

    assert footwork.__version__ == jevdual.__version__
    assert footwork.BACKEND == jevdual.BACKEND
    assert footwork.guard is fw_guard
    assert footwork.receipts is fw_receipts
    assert footwork.drivers is fw_drivers
    assert footwork.cli is fw_cli

    for name in ("ArbiterPolicy", "Authorizer", "GuardRefused", "JevExtraMissingError", "SecretStore", "authorize"):
        assert hasattr(fw_guard, name)
    for name in ("EFFECT_WORDS", "DELIVERY_WORDS", "Receipt", "Effect", "Delivery", "diff", "receipt_text"):
        assert hasattr(fw_receipts, name)
    for name in ("BrowserOperations", "BrowserReply", "DesktopEffector", "EffectorUnavailable", "cdp", "installation"):
        assert hasattr(fw_drivers, name)
    for name in ("EXIT_STOPPED", "RUN_ARMS", "build_parser", "capability_main", "main", "run_arm"):
        assert hasattr(fw_cli, name)


def test_python_m_footwork_help_and_discovery():
    env = os.environ.copy()
    env["PYTHONPATH"] = f"{PYTHON_SRC}{os.pathsep}{ROOT}"
    env["JEVDUAL_PURE_PY"] = "1"
    help_proc = subprocess.run(
        [sys.executable, "-m", "footwork", "--help"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert help_proc.returncode == 0, help_proc.stderr
    assert "footwork" in help_proc.stdout.lower()

    tools_proc = subprocess.run(
        [sys.executable, "-m", "footwork", "--json", "tools"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert tools_proc.returncode == 0, tools_proc.stderr
    payload = json.loads(tools_proc.stdout)
    assert payload["command_completed"] is True
    assert payload["exit_code"] == 0


def test_core_and_jev_modules_import_cleanly_without_typesafe_sdk():
    code = """
import json, sys
import footwork
import footwork.cli
import footwork.drivers
import footwork.guard
import footwork.receipts
import jevdual
import jevdual.blockers
import jevdual.browser_guard
import jevdual.cli
import jevdual.evidence
import jevdual.policy
import jevdual.preflight
import jevdual.receipts
import jevdual.s1
import jevdual.session
import jevdual.verify

assert "typesafe_sdk" not in sys.modules
print(json.dumps({"ok": True, "version": footwork.__version__}))
"""
    proc = _run_blocked(code)
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout)["ok"] is True


def test_non_jev_cli_guard_and_receipt_paths_succeed_without_typesafe_sdk(tmp_path: Path):
    adapter = tmp_path / "allow_guard.py"
    adapter.write_text(
        "import json, sys\n"
        "req = json.load(sys.stdin)\n"
        "print(json.dumps({'producer': 'footwork.browser.guard', 'version': 1, "
        "'digest': req['digest'], 'probabilities': [0.01]}))\n",
        encoding="utf-8",
    )
    code = f"""
import asyncio, io, json, sys
from contextlib import redirect_stdout
import footwork.cli as fw_cli
import footwork.guard as fw_guard
import footwork.receipts as fw_receipts
from jevdual import blockers, evidence, policy, verify
from jevdual.menu import Candidate, Menu

# 1. CLI discovery and capability doctor succeed without typesafe_sdk.
buf = io.StringIO()
with redirect_stdout(buf):
    rc = fw_cli.main(["--json", "schema", "do"])
assert rc == 0
assert json.loads(buf.getvalue())["exit_code"] == 0

doc_buf = io.StringIO()
with redirect_stdout(doc_buf):
    doc_rc = fw_cli.capability_main(["doctor"])
assert doc_rc == 0
assert json.loads(doc_buf.getvalue())["provider_account_required"] is False

# 2. Browser guard with an explicit adapter allows benign actions and blocks keywords.
config = {{"session_id": "s", "task": "Approve item", "guard_command": [sys.executable, {str(adapter)!r}]}}
binding = {{"pid": 1}}
allow_snap = {{"page": {{"title": "Demo", "url": "http://127.0.0.1/"}}, "refs": [{{"ref": "r1", "name": "Approve"}}]}}
verdict = asyncio.run(fw_guard.authorize(config, binding, allow_snap, "r1", "a" * 64))
assert verdict["decision"] == "allow"

deny_snap = {{"page": {{"title": "Demo", "url": "http://127.0.0.1/"}}, "refs": [{{"ref": "r2", "name": "Delete account"}}]}}
try:
    asyncio.run(fw_guard.authorize(config, binding, deny_snap, "r2", "b" * 64))
except fw_guard.GuardRefused as exc:
    assert exc.code == "guard_refused" and exc.basis == "keyword"
else:
    raise AssertionError("expected keyword GuardRefused")

# 3. Receipts, deterministic claim verification, and non-SDK helpers work cleanly.
before = Menu("http://127.0.0.1/a", "A", "Before text", (Candidate(1, "Go", "button", ("click",)),), {{}})
after = Menu("http://127.0.0.1/b", "B", "After text", (), {{}})
eff = fw_receipts.diff(before, after)
receipt = fw_receipts.receipt_from_effect(1, ("click(Go)",), eff, url_after=after.url)
assert receipt.effect == "confirmed"
assert "confirmed" in fw_receipts.receipt_text(receipt)
assert verify.band_for(0.95, {{"r": 0.05}}, verify.VerifyPolicy())[0] == "accept"
assert blockers.build_state(before, "test")["page"]["url"] == before.url
assert evidence.segment_text("Alpha beta gamma.")
assert policy.JevPolicy(object()).offered_operations(before)
assert "typesafe_sdk" not in sys.modules
print(json.dumps({{"ok": True}}))
"""
    proc = _run_blocked(code)
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout)["ok"] is True


def test_jev_paths_raise_clear_jevdual_jev_error_when_sdk_missing():
    code = """
import asyncio, io, json, os, sys
from contextlib import redirect_stderr
from types import SimpleNamespace
from unittest.mock import patch

from jevdual import blockers, browser_guard, cli, evidence, policy, verify
from jevdual.menu import Candidate, Menu

menu = Menu("https://example.test/", "Example", "Hello world", (Candidate(1, "Save", "button", ("click",)),), {"click": (Candidate(1, "Save", "button", ("click",)),)})
ctx = policy.StepContext(task="Save changes")

def assert_jev_error(fn, label):
    try:
        fn()
    except policy.JevExtraMissingError as exc:
        msg = str(exc)
        assert "jevdual[jev]" in msg, f"{label}: missing jevdual[jev] in {msg!r}"
        assert "footwork[jev]" not in msg, f"{label}: non-installable footwork[jev] in {msg!r}"
        assert exc.code == "jev_extra_missing"
    else:
        raise AssertionError(f"{label}: expected JevExtraMissingError")

# policy.py: JevPolicy.build_request and DEFAULT_RETRY
assert_jev_error(lambda: policy.JevPolicy(object()).build_request(menu, ctx), "policy.build_request")
assert_jev_error(lambda: getattr(policy, "DEFAULT_RETRY"), "policy.DEFAULT_RETRY")

# verify.py: Verifier.build_questions and Verifier.judge_destructive
assert_jev_error(lambda: verify.Verifier(object()).build_questions(("req",)), "verify.build_questions")
assert_jev_error(
    lambda: asyncio.run(verify.Verifier(object()).judge_destructive("task", [{"label": "Commit", "context": ""}], url="https://example.test", title="Example")),
    "verify.judge_destructive",
)

# blockers.py: BlockerDiagnoser.questions & __call__ raise; diagnose_safely stays advisory
assert_jev_error(lambda: blockers.BlockerDiagnoser.questions(), "blockers.questions")
assert_jev_error(lambda: asyncio.run(blockers.BlockerDiagnoser(object())(menu, "task")), "blockers.__call__")
safe = asyncio.run(blockers.diagnose_safely(blockers.BlockerDiagnoser(object()), menu, "task"))
assert safe.status == "unavailable"

# evidence.py: EvidenceSelector.select
assert_jev_error(
    lambda: asyncio.run(evidence.EvidenceSelector(object()).select("What?", "https://example.test", "Answer is 42.")),
    "evidence.select",
)

# browser_guard.py: when TYPESAFE_API_KEY is configured without adapter and SDK is missing
os.environ["TYPESAFE_API_KEY"] = "test-placeholder-key"
try:
    asyncio.run(
        browser_guard.authorize(
            {"task": "Approve batch", "guard_command": None},
            {"pid": 1},
            {"page": {"url": "http://127.0.0.1/", "title": "Demo"}, "refs": [{"ref": "r1", "name": "Approve"}]},
            "r1",
            "a" * 64,
        )
    )
except browser_guard.GuardRefused as exc:
    assert exc.code == "guard_unavailable"
    assert exc.basis == "not_configured"
    assert "jevdual[jev]" in str(exc)
else:
    raise AssertionError("browser_guard: expected GuardRefused mentioning jevdual[jev]")

# cli.py: footwork run --arm dual reports jevdual[jev] cleanly with exit 2
err = io.StringIO()
args = SimpleNamespace(arm="dual", no_s2=False)
with patch("jevdual.effectors.require_available", return_value=None), redirect_stderr(err):
    rc = asyncio.run(cli.cmd_run(args))
assert rc == 2
assert "jevdual[jev]" in err.getvalue()

print(json.dumps({"ok": True}))
"""
    proc = _run_blocked(code)
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout)["ok"] is True


def test_pyproject_declares_optional_jev_extra_and_footwork_package():
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    deps = data["project"]["dependencies"]
    assert not any(dep.lower().startswith("typesafe-sdk") for dep in deps)

    optional = data["project"]["optional-dependencies"]
    assert "jev" in optional
    assert any(dep.lower().startswith("typesafe-sdk") for dep in optional["jev"])

    dev_group = data["dependency-groups"]["dev"]
    assert any(dep.lower().startswith("typesafe-sdk") for dep in dev_group)

    maturin = data["tool"]["maturin"]
    assert maturin["python-source"] == "python"
    assert set(maturin["python-packages"]) >= {"jevdual", "footwork"}


def test_capability_wheel_includes_footwork_package_and_imports_isolated(tmp_path: Path):
    spec = importlib.util.spec_from_file_location("wheel_builder", ROOT / "scripts/build_capability_wheel.py")
    assert spec is not None and spec.loader is not None
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)

    wheel = builder.build(ROOT, tmp_path / "wheel")
    assert builder.verify(wheel, ROOT)["verified"] is True

    with zipfile.ZipFile(wheel) as archive:
        names = set(archive.namelist())
        expected_members = {
            "footwork/__init__.py",
            "footwork/__main__.py",
            "footwork/guard.py",
            "footwork/receipts.py",
            "footwork/drivers.py",
            "footwork/cli.py",
        }
        assert expected_members <= names
        metadata = archive.read("jevdual-0.0.1.dist-info/METADATA").decode()
        assert "Provides-Extra: jev" in metadata
        assert 'Requires-Dist: typesafe-sdk>=0.7,<1; extra == "jev"' in metadata
        assert "Requires-Dist: typesafe-sdk>=0.7,<1\n" not in metadata
        target = tmp_path / "extracted"
        archive.extractall(target)

    code = (
        "import json, pathlib, sys; "
        "sys.path.insert(0, sys.argv[1]); "
        "import footwork; "
        "print(json.dumps({'file': footwork.__file__, 'backend': footwork.BACKEND, 'version': footwork.__version__}))"
    )
    proc = subprocess.run(
        [sys.executable, "-I", "-S", "-c", code, str(target)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    info = json.loads(proc.stdout)
    assert Path(info["file"]).is_relative_to(target)
    assert info["backend"] == "pure-python"


def test_uv_lock_check_offline_passes():
    uv = shutil_which("uv")
    if not uv:
        pytest.skip("uv executable not available")
    proc = subprocess.run(
        [uv, "lock", "--check", "--offline"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr


def shutil_which(cmd: str) -> str | None:
    import shutil

    return shutil.which(cmd)
