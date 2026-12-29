"""Read-only product probes in an isolated, disposable Mac install. Use only trusted local builds."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path

CONSUMER = "c437b91265a879eea1e7e05a09757099f2938025"
SYSTEM = "/usr/bin:/bin:/usr/sbin:/sbin"
ISOLATE = ["/usr/bin/sandbox-exec", "-p", "(version 1)(allow default)(deny network*)"]


def require(ok: bool, message: str) -> None:
    if not ok:
        raise ValueError(message)


def check(mount: Path, home: Path, expected: str, demogeek: Path | None) -> dict:
    dest = home / "private runtime"
    env = {"HOME": str(home), "PATH": SYSTEM, "TMPDIR": str(home), "LANG": "en_US.UTF-8"}

    def run(*args, cwd=home, timeout=60, success=True):
        proc = subprocess.run(
            [*ISOLATE, *args],
            cwd=cwd,
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        require(
            (proc.returncode == 0) == success,
            f"{args[0]} unexpected exit {proc.returncode}: {proc.stderr[-800:]}",
        )
        return proc.stdout

    run(mount / "install", dest)
    run(mount / "install", dest, success=False)
    bindir = dest / "bin"
    python = bindir / "python3.14"
    require(
        not python.is_symlink()
        and python.is_file()
        and python.stat().st_uid == os.getuid()
        and not python.stat().st_mode & 0o022,
        "unsafe dev interpreter",
    )
    # Exercise an ordinary PATH symlink with a conflicting working directory and Python path.
    before = run("/bin/sh", "-c", "command -v python3")
    links = dest / "commands"
    console = links / "footwork"
    require(links.is_dir(), "missing product-only commands directory")
    (home / "footwork.py").write_text("raise RuntimeError('shadowed')\n")
    env.update(
        PATH=f"{links}:{SYSTEM}",
        PYTHONPATH=str(home),
        CUA_DRIVER_EMBEDDED="0",
        CUA_DRIVER_RS_TELEMETRY_ENABLED="true",
        CUA_DRIVER_RS_UPDATE_CHECK="true",
    )
    resolved = Path(run("/bin/sh", "-c", "command -v footwork").strip()).resolve()
    require(resolved == bindir / "footwork", "PATH discovery failed")
    require(run("/bin/sh", "-c", "command -v python3") == before, "private Python shadows system")
    require("usage" in run(links / "footwork-capability", "--help").lower(), "capability unavailable")
    manifest = json.loads((dest / "footwork-build.json").read_text())
    require(manifest["source_commit"] == expected, "wrong artifact source")
    version = json.loads(run(console, "--json", "version"))["data"]
    require(
        version["version"] == manifest["version"] and version["source_commit"] == expected, "wrong identity"
    )
    origins = json.loads(
        run(
            python,
            "-I",
            "-B",
            "-c",
            """
import json, os, sys, sysconfig, jevdual, cua_driver, Quartz, ApplicationServices, mcp, orjson
print(json.dumps([sys.prefix, sys.base_prefix, sysconfig.get_config_var("LIBDIR"), jevdual.__file__, cua_driver.__file__, Quartz.__file__,
                  mcp.__file__, orjson.__file__, os.environ['CUA_DRIVER_EMBEDDED'],
                  os.environ['CUA_DRIVER_RS_TELEMETRY_ENABLED'], os.environ['CUA_DRIVER_RS_UPDATE_CHECK']]))
""",
        )
    )
    require(all(Path(p).resolve().is_relative_to(dest) for p in origins[:-3]), "external dependency")
    require(origins[-3:] == ["1", "false", "false"], "driver overrides not applied")
    # Match DemoGeek's app_driver.rs working directory, deadline and stdout limit.
    brief = run(console, "--json", "doctor", "--detail", "brief", cwd=links, timeout=15)
    require(len(brief.encode()) <= 1 << 20, "oversized doctor response")
    full = run(python, "-I", "-B", "-m", "footwork", "--json", "doctor", "--detail", "full")
    for raw in (brief, full):
        result = json.loads(raw)
        data = result["data"]
        require(
            result["exit_code"] == 0 and result["command_completed"] and data["source_commit"] == expected,
            "doctor identity mismatch",
        )
        require(
            data["installation"]["profile"] == "desktop" and data["dependency_status"] == "met",
            f"desktop profile mismatch: {data.get('blockers')}",
        )
    for command in (["tools"], ["schema", "do"]):
        require(json.loads(run(console, "--json", *command))["data"], "missing discovery data")
    sample, copy = home / "sample", home / "copy"
    sample.write_bytes(b"Footwork")
    copy.write_bytes(sample.read_bytes())
    cmd = (
        console,
        "check-artifact",
        copy,
        "--expected-file",
        sample,
        "--expected-sha256",
        hashlib.sha256(sample.read_bytes()).hexdigest(),
    )
    require(json.loads(run(*cmd))["ok"], "exact-file check failed")
    copy.write_bytes(b"altered")
    require(json.loads(run(*cmd, success=False))["ok"] is False, "changed file accepted")
    if demogeek:
        helper = home / "footwork_film.py"
        helper.write_bytes(
            subprocess.check_output(
                [
                    "git",
                    "-C",
                    demogeek,
                    "show",
                    f"{CONSUMER}:app/src/assistant/footwork_film.py",
                ]
            )
        )
        require((resolved.parent.parent / "pyvenv.cfg").is_file(), "missing filming environment")
        probe = json.loads(run(resolved.parent / "python", "-I", "-B", helper, "probe"))
        require(probe == {"available": True, "cadence": "keystroke"}, "film helper failed")
    return {
        "source_commit": expected,
        "version": version["version"],
        "python": manifest["python"],
        "desktop": True,
        "artifact_controls": True,
        "network_denied": True,
        "film_probe": CONSUMER if demogeek else None,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--demogeek", type=Path)
    args = parser.parse_args()
    with args.image.open("rb") as media:
        require(hashlib.file_digest(media, "sha256").hexdigest() == args.sha256, "image digest mismatch")
    with tempfile.TemporaryDirectory() as root:
        mount = Path(root).resolve() / "mount"
        mount.mkdir()
        subprocess.run(
            ["hdiutil", "attach", "-readonly", "-nobrowse", "-mountpoint", mount, args.image],
            check=True,
            stdout=subprocess.DEVNULL,
        )
        try:
            with tempfile.TemporaryDirectory() as home:
                result = check(mount, Path(home).resolve(), args.commit, args.demogeek)
        finally:
            subprocess.run(["hdiutil", "detach", mount], check=True, stdout=subprocess.DEVNULL)
    print(json.dumps({**result, "sha256": args.sha256}))


if __name__ == "__main__":
    main()
