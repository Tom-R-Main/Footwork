"""Offline recording-proof reader with selectable pure-Python or native Rust backend.

Reads exported four-file Footwork take proof directories (``take-binding.json``,
``session.jsonl``, ``pointer-gestures.jsonl``, ``take-events.jsonl``) and optional
external recorder artifacts (``media``, ``capture.json``, ``frames.json``) without
mutating the directory.

Backend selection happens once per call (between sessions/operations, never
mid-operation) via ``backend="pure" | "native" | None``; ``None`` uses
``jevdual._native.native_or_pure("take_proof")`` and respects ``JEVDUAL_PURE_PY=1``.
"""

from __future__ import annotations

import errno
import os
import stat
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jevdual import _native
from jevdual._pure.take_proof import (
    BINDING_SCHEMA_V1,
    GESTURE_SCHEMA_V1,
    MAX_COORDINATE,
    MAX_JSONL_LINES,
    MAX_MEDIA_BYTES,
    MAX_SIDECAR_BYTES,
    PROOF_FILES,
    TAKE_SCHEMA_V1,
    ProofVerificationError,
)

__all__ = [
    "BINDING_SCHEMA_V1",
    "GESTURE_SCHEMA_V1",
    "MAX_COORDINATE",
    "MAX_JSONL_LINES",
    "MAX_MEDIA_BYTES",
    "MAX_SIDECAR_BYTES",
    "PROOF_FILES",
    "TAKE_SCHEMA_V1",
    "ExternalRecorderFiles",
    "ProofVerificationError",
    "verify_take_proof",
    "verify_take_proof_bytes",
]

_PROOF_FILE_SET = frozenset(PROOF_FILES)


@dataclass(frozen=True)
class ExternalRecorderFiles:
    """Paths to external finalized recorder artifacts bound to a take proof."""

    media: Path | str
    capture: Path | str
    frames: Path | str


def _resolve_backend(backend: str | None) -> Callable[..., dict[str, Any]]:
    if backend is None:
        return _native.native_or_pure("take_proof")
    if backend == "pure":
        return _native.pure("take_proof")
    if backend == "native":
        fn = _native.native("take_proof")
        if fn is None:
            raise RuntimeError("native take_proof backend is not available")
        return fn
    raise ValueError(f"unknown take_proof backend {backend!r}; expected None, 'pure', or 'native'")


def _reject_symlinks(path: Path | str, file_label: str) -> Path:
    abs_path = Path(os.path.abspath(os.fspath(path)))
    probe = Path(abs_path.anchor)
    for part in abs_path.parts[1:]:
        probe = probe / part
        try:
            st = os.lstat(probe)
        except OSError:
            raise ProofVerificationError("io", f"I/O error for {file_label}: cannot stat path component") from None
        if stat.S_ISLNK(st.st_mode):
            raise ProofVerificationError("symlink", f"symbolic link refused for {file_label}")
    return abs_path


def _is_private(st: os.stat_result) -> bool:
    if not hasattr(os, "getuid"):
        return True
    return st.st_uid == os.getuid() and (st.st_mode & 0o077) == 0


def _verify_directory_meta(abs_dir: Path, *, require_private: bool) -> None:
    flags = os.O_RDONLY
    if hasattr(os, "O_DIRECTORY"):
        flags |= os.O_DIRECTORY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        fd = os.open(abs_dir, flags)
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise ProofVerificationError("symlink", "symbolic link refused for proof_dir") from None
        if exc.errno == errno.ENOTDIR:
            raise ProofVerificationError("invalid_file_type", "invalid file type for proof_dir: path is not a directory") from None
        raise ProofVerificationError("io", "I/O error for proof_dir: cannot open proof directory") from None
    try:
        try:
            st = os.fstat(fd)
        except OSError:
            raise ProofVerificationError("io", "I/O error for proof_dir: cannot inspect proof directory metadata") from None
        if not stat.S_ISDIR(st.st_mode):
            raise ProofVerificationError("invalid_file_type", "invalid file type for proof_dir: path is not a directory")
        try:
            lst = os.lstat(abs_dir)
        except OSError:
            raise ProofVerificationError("io", "I/O error for proof_dir: cannot re-stat proof directory") from None
        if stat.S_ISLNK(lst.st_mode) or not os.path.samestat(st, lst):
            raise ProofVerificationError("symlink", "symbolic link refused for proof_dir")
        if require_private and not _is_private(st):
            raise ProofVerificationError("insecure_permissions", "insecure permissions or ownership for proof_dir")
    finally:
        os.close(fd)


def _verify_directory_layout(abs_dir: Path) -> None:
    try:
        entries = os.listdir(abs_dir)
    except OSError:
        raise ProofVerificationError("io", "I/O error for proof_dir: cannot list proof directory") from None
    found: set[str] = set()
    for name in entries:
        if not isinstance(name, str):
            raise ProofVerificationError("invalid_directory_layout", "invalid proof directory layout: non-UTF-8 entry")
        if name not in _PROOF_FILE_SET:
            raise ProofVerificationError(
                "invalid_directory_layout",
                "invalid proof directory layout: directory contains an unexpected file or subdirectory",
            )
        if name in found:
            raise ProofVerificationError(
                "invalid_directory_layout",
                "invalid proof directory layout: directory contains duplicate file entries",
            )
        found.add(name)
    if len(found) != len(_PROOF_FILE_SET):
        raise ProofVerificationError(
            "invalid_directory_layout",
            "invalid proof directory layout: directory is missing one or more required proof files",
        )


def _read_bounded_file(
    path: Path | str,
    file_label: str,
    limit: int,
    *,
    require_private: bool,
    allow_empty: bool,
) -> bytes:
    abs_path = _reject_symlinks(path, file_label)
    flags = os.O_RDONLY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    if hasattr(os, "O_NONBLOCK"):
        flags |= os.O_NONBLOCK
    try:
        fd = os.open(abs_path, flags)
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise ProofVerificationError("symlink", f"symbolic link refused for {file_label}") from None
        raise ProofVerificationError("io", f"I/O error for {file_label}: cannot open file") from None
    with os.fdopen(fd, "rb") as handle:
        try:
            st = os.fstat(fd)
        except OSError:
            raise ProofVerificationError("io", f"I/O error for {file_label}: cannot inspect file metadata") from None
        if not stat.S_ISREG(st.st_mode):
            raise ProofVerificationError("invalid_file_type", f"invalid file type for {file_label}: not a regular file")
        if st.st_nlink != 1:
            raise ProofVerificationError(
                "invalid_file_type",
                f"invalid file type for {file_label}: hard link count must be 1",
            )
        try:
            lst = os.lstat(abs_path)
        except OSError:
            raise ProofVerificationError("io", f"I/O error for {file_label}: cannot re-stat file") from None
        if stat.S_ISLNK(lst.st_mode) or not os.path.samestat(st, lst):
            raise ProofVerificationError("symlink", f"symbolic link refused for {file_label}")
        if require_private and not _is_private(st):
            raise ProofVerificationError("insecure_permissions", f"insecure permissions or ownership for {file_label}")
        if st.st_size > limit or (st.st_size == 0 and not allow_empty):
            raise ProofVerificationError("file_size_out_of_bounds", f"{file_label} is empty or exceeds its size limit")
        try:
            data = handle.read(limit + 1)
        except OSError:
            raise ProofVerificationError("io", f"I/O error for {file_label}: failed reading file bytes") from None
    if len(data) > limit or (not data and not allow_empty):
        raise ProofVerificationError("file_size_out_of_bounds", f"{file_label} is empty or exceeds its size limit")
    return data


def _extract_external_paths(external_recorder: Any) -> tuple[Path, Path, Path]:
    if isinstance(external_recorder, ExternalRecorderFiles):
        return (
            Path(external_recorder.media),
            Path(external_recorder.capture),
            Path(external_recorder.frames),
        )
    if isinstance(external_recorder, Mapping):
        try:
            return (
                Path(external_recorder["media"]),
                Path(external_recorder["capture"]),
                Path(external_recorder["frames"]),
            )
        except KeyError:
            raise ProofVerificationError(
                "invalid_capture_record",
                "invalid capture record: external_recorder mapping requires media, capture, and frames",
            ) from None
    media = getattr(external_recorder, "media", None)
    capture = getattr(external_recorder, "capture", None)
    frames = getattr(external_recorder, "frames", None)
    if media is None or capture is None or frames is None:
        raise ProofVerificationError(
            "invalid_capture_record",
            "invalid capture record: external_recorder requires media, capture, and frames paths",
        )
    return Path(media), Path(capture), Path(frames)


def verify_take_proof_bytes(
    binding: bytes,
    session: bytes,
    gestures: bytes,
    events: bytes,
    *,
    media_filename: str | None = None,
    media: bytes | None = None,
    capture: bytes | None = None,
    frames: bytes | None = None,
    backend: str | None = None,
) -> dict[str, Any]:
    """Verify raw bytes of an exported take proof using the selected backend."""
    fn = _resolve_backend(backend)
    return fn(
        binding,
        session,
        gestures,
        events,
        media_filename=media_filename,
        media=media,
        capture=capture,
        frames=frames,
    )


def verify_take_proof(
    export_dir: Path | str,
    *,
    external_recorder: ExternalRecorderFiles | Mapping[str, Path | str] | Any | None = None,
    require_private_permissions: bool = True,
    backend: str | None = None,
) -> dict[str, Any]:
    """Verify an exported four-file Footwork take proof directory on disk without mutating it."""
    # Resolve backend once before touching the filesystem so backend never switches mid-operation.
    fn = _resolve_backend(backend)

    abs_dir = _reject_symlinks(export_dir, "proof_dir")
    _verify_directory_meta(abs_dir, require_private=require_private_permissions)
    _verify_directory_layout(abs_dir)

    binding_bytes = _read_bounded_file(
        abs_dir / "take-binding.json",
        "take-binding.json",
        MAX_SIDECAR_BYTES,
        require_private=require_private_permissions,
        allow_empty=False,
    )
    session_bytes = _read_bounded_file(
        abs_dir / "session.jsonl",
        "session.jsonl",
        MAX_SIDECAR_BYTES,
        require_private=require_private_permissions,
        allow_empty=True,
    )
    gestures_bytes = _read_bounded_file(
        abs_dir / "pointer-gestures.jsonl",
        "pointer-gestures.jsonl",
        MAX_SIDECAR_BYTES,
        require_private=require_private_permissions,
        allow_empty=False,
    )
    events_bytes = _read_bounded_file(
        abs_dir / "take-events.jsonl",
        "take-events.jsonl",
        MAX_SIDECAR_BYTES,
        require_private=require_private_permissions,
        allow_empty=False,
    )

    if external_recorder is not None:
        media_path, capture_path, frames_path = _extract_external_paths(external_recorder)
        abs_media = _reject_symlinks(media_path, "media")
        media_filename = abs_media.name
        if not media_filename or media_filename in (".", ".."):
            raise ProofVerificationError(
                "invalid_capture_record",
                "invalid capture record: media path has no valid UTF-8 filename",
            )
        media_bytes = _read_bounded_file(
            abs_media,
            "media",
            MAX_MEDIA_BYTES,
            require_private=False,
            allow_empty=False,
        )
        capture_bytes = _read_bounded_file(
            capture_path,
            "capture.json",
            MAX_SIDECAR_BYTES,
            require_private=False,
            allow_empty=False,
        )
        frames_bytes = _read_bounded_file(
            frames_path,
            "frames.json",
            MAX_SIDECAR_BYTES,
            require_private=False,
            allow_empty=False,
        )
        return fn(
            binding_bytes,
            session_bytes,
            gestures_bytes,
            events_bytes,
            media_filename=media_filename,
            media=media_bytes,
            capture=capture_bytes,
            frames=frames_bytes,
        )

    return fn(binding_bytes, session_bytes, gestures_bytes, events_bytes)
