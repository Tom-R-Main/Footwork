"""Desktop artifact gates. No user session, driver dispatch or credential access."""

import importlib.util
import json
import os
import platform
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("builder", ROOT / "scripts/build_capability_wheel.py")
wheel = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(wheel)


def test_version_is_a_cli_contract(capsys):
    from jevdual import __version__, cli

    assert cli.main(["--version"]) == 0
    assert capsys.readouterr().out.strip() == f"footwork {__version__}"
    assert cli.main(["--json", "version"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["command_completed"]
    assert result["data"] == {"version": __version__, "source_commit": None}


def test_private_identity_is_verified_and_optional(tmp_path):
    commit = "a" * 40
    private = wheel.build(ROOT, tmp_path / "private", source_commit=commit)
    assert wheel.verify(private, ROOT, source_commit=commit)["verified"]
    with pytest.raises(ValueError):
        wheel.verify(private, ROOT, source_commit="b" * 40)
    with pytest.raises(ValueError):
        wheel.build(ROOT, tmp_path / "bad", source_commit="unknown")
    with zipfile.ZipFile(private) as z:
        z.extractall(tmp_path / "installed")
    probe = subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            (
                "import sys,os;sys.path.insert(0,sys.argv[1]);from jevdual.cli import main;"
                "assert os.environ['CUA_DRIVER_EMBEDDED']=='1';assert os.environ['CUA_DRIVER_RS_UPDATE_CHECK']=='false';"
                "raise SystemExit(main(['--json','version']))"
            ),
            str(tmp_path / "installed"),
        ],
        env={**os.environ, "CUA_DRIVER_EMBEDDED": "0", "CUA_DRIVER_RS_UPDATE_CHECK": "true"},
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    )
    assert json.loads(probe.stdout)["data"]["source_commit"] == commit


@pytest.mark.skipif(
    sys.platform != "darwin" or platform.machine() != "arm64" or int(platform.mac_ver()[0].split(".")[0]) < 15,
    reason="private installer requires macOS 15+ on arm64",
)
def test_installer_refuses_tamper_and_preserves_prior_install(tmp_path):
    import hashlib

    payload = tmp_path / "payload.tar.gz"
    payload.write_bytes(b"corrupt")
    program = (ROOT / "scripts/private_install.zsh").read_text()
    installer = tmp_path / "install"
    installer.write_text(program.replace("@SHA256@", hashlib.sha256(b"original").hexdigest()))
    dest = tmp_path / "Footwork Test"

    def install():
        return subprocess.run(
            ["/bin/zsh", "-f", str(installer), str(dest)], check=False, capture_output=True, text=True
        )

    refusal = install()
    assert refusal.returncode and "checksum" in refusal.stderr
    assert not dest.exists()
    dest.mkdir()
    (dest / "sentinel").write_text("untouched")
    payload.write_bytes(b"original")
    assert install().returncode
    assert (dest / "sentinel").read_text() == "untouched"
