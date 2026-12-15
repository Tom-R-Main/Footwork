"""Digest-bound evidence bundles: what a guest seals and what the host accepts.

A bundle is a directory with ``result.json``, ``bundle.json`` and the artifact files it lists.
``bundle.json`` binds the job digest, the guest id and boot identity, the SHA-256 of
``result.json`` and of every listed file. Verification reads every file without following
symlinks and refuses anything unlisted, escaping, oversize or changed. A digest binds bytes to
the guest's own claim; it does not authenticate the guest, and a compromised guest can seal a
false bundle.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
from pathlib import Path
from typing import Any

from ..artifacts import ArtifactError, read_regular
from .spec import BUNDLE_SCHEMA, RESULT_SCHEMA, digest, safe_name

CONTROL_FILES = frozenset({"result.json", "bundle.json"})
_CHUNK = 1024 * 1024


class EvidenceError(ValueError):
    def __init__(self, code: str, detail: str):
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


def hash_regular(path: Path, *, limit: int) -> tuple[int, str]:
    """Size and SHA-256 of a regular file opened without following a final symlink.

    Raises EvidenceError if the file is not regular, exceeds ``limit`` or changes while read."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as exc:
        raise EvidenceError("unreadable", f"{path.name} is missing, a symlink or unreadable") from exc
    with os.fdopen(fd, "rb") as source:
        before = os.fstat(source.fileno())
        if not stat.S_ISREG(before.st_mode):
            raise EvidenceError("not_regular", f"{path.name} is not a regular file")
        if before.st_size > limit:
            raise EvidenceError("oversize", f"{path.name} exceeds {limit} bytes")
        sha, total = hashlib.sha256(), 0
        while chunk := source.read(_CHUNK):
            total += len(chunk)
            if total > limit:
                raise EvidenceError("oversize", f"{path.name} exceeds {limit} bytes")
            sha.update(chunk)
        after = os.fstat(source.fileno())
    if (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (after.st_size, after.st_mtime_ns,
                                                                     after.st_ctime_ns) or total != after.st_size:
        raise EvidenceError("changed", f"{path.name} changed while it was read")
    return total, sha.hexdigest()


def copy_regular(source: Path, target: Path, *, limit: int) -> tuple[int, str]:
    """Copy one regular file without following symlinks; return size and digest of the bytes written."""
    fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as src:
        if not stat.S_ISREG(os.fstat(src.fileno()).st_mode):
            raise EvidenceError("not_regular", f"{source.name} is not a regular file")
        out = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        sha, total = hashlib.sha256(), 0
        with os.fdopen(out, "wb") as dst:
            while chunk := src.read(_CHUNK):
                total += len(chunk)
                if total > limit:
                    raise EvidenceError("oversize", f"{source.name} exceeds {limit} bytes")
                sha.update(chunk)
                dst.write(chunk)
            dst.flush()
            os.fsync(dst.fileno())
    return total, sha.hexdigest()


def bundle_binding(*, job_id: str, job_digest: str, guest_id: str, boot: str, result_sha256: str,
                   files: list[dict]) -> str:
    return digest({"schema": BUNDLE_SCHEMA, "job_id": job_id, "job_digest": job_digest, "guest_id": guest_id,
                   "boot": boot, "result_sha256": result_sha256, "files": files})


def write_json_atomic(path: Path, obj: Any) -> None:
    tmp = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, indent=2, sort_keys=True)
        fh.write("\n")
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def seal_bundle(*, staging: Path, artifacts: Path, result: dict, job_digest: str, boot: str,
                max_files: int, max_file_bytes: int, max_total_bytes: int) -> dict:
    """Copy artifact files into ``staging`` and write result.json and bundle.json there.

    Files that are not regular, have unsafe names, exceed limits or change during the copy are
    left out and named in ``result['omitted']``; nothing outside ``artifacts`` is read.
    Update the caller's result to reflect the files and verdict actually sealed."""
    staging.mkdir(mode=0o700)
    files, omitted, total = [], [], 0
    try:
        entries = sorted(os.scandir(artifacts), key=lambda e: e.name) if artifacts.is_dir() else []
    except OSError:
        entries = []
    for entry in entries:
        name = entry.name
        if not safe_name(name) or name in CONTROL_FILES or name.startswith("."):
            omitted.append({"name": name if safe_name(name) else "<unsafe name>", "reason": "unsafe_name"})
            continue
        if entry.is_symlink() or not entry.is_file(follow_symlinks=False):
            omitted.append({"name": name, "reason": "not_regular"})
            continue
        if len(files) >= max_files:
            omitted.append({"name": name, "reason": "too_many_files"})
            continue
        try:
            size, sha = copy_regular(Path(entry.path), staging / name,
                                     limit=min(max_file_bytes, max_total_bytes - total))
            check_size, check_sha = hash_regular(Path(entry.path), limit=max_file_bytes)
            if (check_size, check_sha) != (size, sha):
                raise EvidenceError("changed", f"{name} changed while it was copied")
        except (EvidenceError, OSError) as exc:
            (staging / name).unlink(missing_ok=True)
            omitted.append({"name": name, "reason": getattr(exc, "code", "unreadable")})
            continue
        total += size
        files.append({"name": name, "bytes": size, "sha256": sha})
    result.update(omitted=omitted, files=[f["name"] for f in files])
    recorder = result.get("recorder")
    if (result.get("status") == "completed" and recorder is not None
            and not any(f["name"] == recorder["output"] and f["bytes"] == recorder["output_bytes"]
                        for f in files)):
        result.update(status="failed", reason="recorder_unsealed")
    write_json_atomic(staging / "result.json", result)
    _, result_sha = hash_regular(staging / "result.json", limit=16 * 1024 * 1024)
    bundle = {"schema": BUNDLE_SCHEMA, "job_id": result["job_id"], "job_digest": job_digest,
              "guest_id": result["guest_id"], "boot": boot, "result_sha256": result_sha, "files": files}
    bundle["binding"] = bundle_binding(job_id=result["job_id"], job_digest=job_digest, guest_id=result["guest_id"],
                                       boot=boot, result_sha256=result_sha, files=files)
    write_json_atomic(staging / "bundle.json", bundle)
    return bundle


def _load_json(path: Path, *, expected_sha: str | None = None) -> dict:
    try:
        raw = read_regular(path, limit=16 * 1024 * 1024)
    except ArtifactError as exc:
        raise EvidenceError("unreadable", f"{path.name} is not a stable bounded file") from exc
    if expected_sha is not None and hashlib.sha256(raw).hexdigest() != expected_sha:
        raise EvidenceError("digest_mismatch", f"{path.name} does not match its bound digest")
    try:
        obj = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError) as exc:
        raise EvidenceError("invalid_json", f"{path.name} is not readable JSON") from exc
    if not isinstance(obj, dict):
        raise EvidenceError("schema_mismatch", f"{path.name} must contain an object")
    return obj


def verify_bundle(directory: Path, *, job_id: str, job_digest: str, guest_id: str, boot: str | None,
                  max_file_bytes: int = 16 * 1024**3) -> dict:
    """Check a bundle directory against the expected job and guest; raise EvidenceError on any defect."""
    try:
        info = os.lstat(directory)
    except OSError as exc:
        raise EvidenceError("missing", "bundle directory is missing") from exc
    if not stat.S_ISDIR(info.st_mode):
        raise EvidenceError("not_directory", "bundle is not a real directory")
    bundle = _load_json(directory / "bundle.json")
    if (bundle.get("schema") != BUNDLE_SCHEMA or not isinstance(bundle.get("boot"), str)
            or not bundle["boot"].isascii()):
        raise EvidenceError("schema_mismatch", "bundle.json has the wrong schema")
    for key, expected in (("job_id", job_id), ("job_digest", job_digest), ("guest_id", guest_id)):
        if bundle.get(key) != expected:
            raise EvidenceError("binding_mismatch", f"bundle {key} does not match the dispatched job")
    if boot is not None and bundle.get("boot") != boot:
        raise EvidenceError("boot_mismatch", "bundle was sealed under a different guest boot identity")
    files = bundle.get("files")
    if not isinstance(files, list):
        raise EvidenceError("schema_mismatch", "bundle files must be a list")
    names = set()
    for item in files:
        if not isinstance(item, dict) or set(item) != {"name", "bytes", "sha256"} or not safe_name(item["name"]) \
                or item["name"] in CONTROL_FILES or item["name"] in names:
            raise EvidenceError("unsafe_entry", "bundle lists an unsafe, duplicate or malformed file")
        names.add(item["name"])
    present = {entry.name for entry in os.scandir(directory)}
    unlisted = present - names - CONTROL_FILES
    if unlisted:
        raise EvidenceError("unlisted_file", f"{len(unlisted)} file(s) present but not bound by bundle.json")
    result_sha = bundle.get("result_sha256")
    if not isinstance(result_sha, str):
        raise EvidenceError("digest_mismatch", "missing result digest")
    result = _load_json(directory / "result.json", expected_sha=result_sha)
    for item in files:
        size, sha = hash_regular(directory / item["name"], limit=max_file_bytes)
        if (size, sha) != (item["bytes"], item["sha256"]):
            raise EvidenceError("digest_mismatch", f"{item['name']} does not match its bound digest")
    expected = bundle_binding(job_id=job_id, job_digest=job_digest, guest_id=guest_id, boot=bundle.get("boot"),
                              result_sha256=result_sha, files=files)
    if bundle.get("binding") != expected:
        raise EvidenceError("binding_mismatch", "bundle binding does not match its contents")
    if (result.get("schema") != RESULT_SCHEMA
            or result.get("status") not in ("completed", "failed", "refused", "stopped", "interrupted")
            or result.get("reason") is not None and not safe_name(result["reason"])):
        raise EvidenceError("schema_mismatch", "result.json has an invalid status or reason")
    if result.get("job_id") != job_id or result.get("job_digest") != job_digest or result.get("guest_id") != guest_id:
        raise EvidenceError("binding_mismatch", "result.json names another job or guest")
    return {"bundle": bundle, "result": result}


def copy_bundle(source: Path, target: Path, *, max_file_bytes: int = 16 * 1024**3) -> None:
    """Copy a bundle's regular files (no symlinks, no subdirectories) into a fresh directory."""
    tmp = target.with_name(f".{target.name}.partial")
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(mode=0o700, parents=True)
    try:
        for entry in os.scandir(source):
            if not safe_name(entry.name) or entry.is_symlink() or not entry.is_file(follow_symlinks=False):
                raise EvidenceError("unsafe_entry", "bundle contains an unsafe entry")
            copy_regular(Path(entry.path), tmp / entry.name, limit=max_file_bytes)
        os.rename(tmp, target)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
