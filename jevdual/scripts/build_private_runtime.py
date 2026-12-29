"""Build an internal macOS desktop candidate with its own CPython. Never publish this unsigned image."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import platform
import shutil
import subprocess
import tarfile
import tempfile
import tomllib
from pathlib import Path

from build_capability_wheel import build

ROOT = Path(__file__).resolve().parents[1]
PYTHON = "3.14.10"
MINOR = "3.14"


def sha256(path: Path) -> str:
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def capture(*args: str) -> str:
    return subprocess.check_output(args, cwd=ROOT, text=True).strip()


def stage_python(tmp: Path, payload: Path) -> Path:
    # Ask uv for an independent managed distribution. Never copy the user's site-packages.
    store = tmp / "python"
    subprocess.run(["uv", "python", "install", "--no-bin", "--install-dir", store, PYTHON], check=True)
    base = store / f"cpython-{PYTHON}-macos-aarch64-none"
    runtime = payload / "runtime"
    runtime.mkdir()
    (runtime / "bin").mkdir()
    exe = runtime / "bin" / f"python{MINOR}"
    shutil.copy2(base / "bin" / exe.name, exe)
    shutil.copytree(
        base / "lib",
        runtime / "lib",
        ignore=shutil.ignore_patterns(
            "site-packages",
            "__pycache__",
            "*.pyc",
            "pkgconfig",
            # This standalone build links Python statically. The development
            # dylib embeds the build directory in its install name.
            f"libpython{MINOR}.dylib",
        ),
    )
    # uv expands build-time config values to its private staging directory.
    # Resolve those values against the installed base for both venv and base launches.
    (config,) = (runtime / "lib" / f"python{MINOR}").glob("_sysconfigdata_*.py")
    template = config.read_text().replace(str(base), "@FOOTWORK_BASE@")
    config.write_text(
        template
        + """
import sys
for key, value in build_time_vars.items():
    if isinstance(value, str):
        build_time_vars[key] = value.replace("@FOOTWORK_BASE@", sys.base_prefix)
"""
    )
    shutil.copy2(base / "BUILD", runtime / "BUILD")
    if capture(str(exe), "-I", "-B", "-c", "import platform;print(platform.python_version())") != PYTHON:
        raise ValueError("Unexpected runtime version")
    return exe


def stage_packages(tmp: Path, payload: Path, exe: Path, product: Path, driver: Path) -> None:
    lock = tmp / "requirements.txt"
    subprocess.run(
        [
            "uv",
            "export",
            "--locked",
            "--extra",
            "desktop",
            "--no-dev",
            "--no-emit-project",
            "--no-emit-package",
            "cua-driver",
            "--no-header",
            "--output-file",
            lock,
        ],
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        check=True,
    )
    site = payload / "lib" / f"python{MINOR}" / "site-packages"
    install = [
        "uv",
        "pip",
        "install",
        "--target",
        site,
        "--python",
        exe,
        "--link-mode",
        "copy",
        "--only-binary",
        ":all:",
        "--require-hashes",
    ]
    with lock.open("a") as requirements:
        for name, wheel in (("jevdual[desktop]", product), ("cua-driver", driver)):
            requirements.write(f"\n{name} @ {wheel.as_uri()} --hash=sha256:{sha256(wheel)}\n")
    subprocess.run([*install, "-r", lock], check=True)
    # Target installs emit scripts pointing to the build interpreter. Only ship our two launchers.
    shutil.rmtree(site / "bin")
    for record in site.glob("*.dist-info/RECORD"):
        # Local wheel URLs expose temporary builder paths.
        (record.parent / "direct_url.json").unlink(missing_ok=True)
        with record.open(newline="") as stream:
            rows = [
                row
                for row in csv.reader(stream)
                if not row[0].startswith("bin/") and not row[0].endswith("/direct_url.json")
            ]
        with record.open("w", newline="") as stream:
            csv.writer(stream).writerows(rows)
    (payload / "bin").mkdir()
    for name, module in (("footwork", "footwork"), ("footwork-capability", "jevdual.capability.cli")):
        launcher = payload / "bin" / name
        launcher.write_text(
            "#!/bin/zsh -f\nunset __PYVENV_LAUNCHER__\n"
            'exec "${0:A:h}/python3.14" -I -B -m ' + module + ' "$@"\n'
        )
        launcher.chmod(0o755)


def package(output: Path, tmp: Path, revision: str) -> Path:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    payload = tmp / "payload"
    payload.mkdir()
    exe = stage_python(tmp, payload)
    product = build(ROOT, tmp, source_commit=revision)
    subprocess.run(["uv", "build", ROOT / "vendor/cua-driver", "--wheel", "--out-dir", tmp], check=True)
    (driver,) = tmp.glob("cua_driver-*.whl")
    stage_packages(tmp, payload, exe, product, driver)
    # Check the installed metadata, including the exact local driver pin.
    site = payload / "lib" / f"python{MINOR}" / "site-packages"
    (driver_pin,) = (
        s.split("==")[1] for s in project["optional-dependencies"]["desktop"] if s.startswith("cua-driver==")
    )
    if not (site / f"cua_driver-{driver_pin}.dist-info/METADATA").is_file():
        raise ValueError("Unexpected CUA version")
    name = f"Footwork-{project['version']}-{revision[:12]}-macos-arm64-internal"
    image = tmp / "image"
    image.mkdir()
    info = {
        "version": project["version"],
        "source_commit": revision,
        "profile": "desktop",
        "python": PYTHON,
        "python_build": (payload / "runtime/BUILD").read_text().strip(),
        "uv": capture("uv", "--version"),
        "uv_lock_sha256": sha256(ROOT / "uv.lock"),
        "wheels": {p.name: sha256(p) for p in (product, driver)},
    }
    (payload / "footwork-build.json").write_text(json.dumps(info, indent=2) + "\n")
    archive = image / "payload.tar.gz"
    with tarfile.open(archive, "w:gz", compresslevel=5) as tar:
        for member in sorted(payload.iterdir()):
            tar.add(member, arcname=member.name)
    installer = image / "install"
    installer.write_text(
        (ROOT / "scripts/private_install.zsh").read_text().replace("@SHA256@", sha256(archive))
    )
    installer.chmod(0o755)
    (image / "README.txt").write_text(
        "Unsigned internal evaluation only. No external Python required.\n"
        "Run ./install with an absolute path to a new directory under a private parent.\n"
        "Keep the installed directory in place. No automatic activation or shell edits.\n"
    )
    dmg = output / (name + ".dmg")
    subprocess.run(
        ["hdiutil", "create", "-srcfolder", image, "-volname", name, "-fs", "HFS+", "-format", "UDRO", dmg],
        check=True,
    )
    (output / "SHA256SUMS").write_text(f"{sha256(dmg)}  {dmg.name}\n")
    return dmg


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="New directory outside the checkout")
    args = parser.parse_args()
    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        parser.error("Build on macOS arm64")
    if capture(
        "git",
        "status",
        "--porcelain",
        "--",
        "python",
        "scripts",
        "vendor/cua-driver",
        "pyproject.toml",
        "uv.lock",
        "../LICENSE",
    ):
        parser.error("Commit package inputs before building")
    revision = capture("git", "rev-parse", "HEAD")
    output = args.output.resolve()
    if output.is_relative_to(ROOT.parent):
        parser.error("Choose an output directory outside the checkout")
    output.mkdir(mode=0o700)
    with tempfile.TemporaryDirectory(dir=output) as work:
        print(package(output, Path(work), revision))


if __name__ == "__main__":
    main()
