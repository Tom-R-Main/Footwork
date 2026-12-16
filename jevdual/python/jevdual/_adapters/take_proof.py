"""Native adapter for W6/R3: offline recording-proof verification.

Same signature, return dict, and ``ProofVerificationError`` contract as the pure
twin ``jevdual._pure.take_proof.verify_take_proof_bytes``. Passes flat ``bytes``
slices zero-copy into ``jevdual._core.verify_take_proof_flat`` (which detaches
from Python and calls ``footwork_contracts::verify_take_proof_bytes``).
"""

from __future__ import annotations

from typing import Any

from jevdual import _native
from jevdual._pure.take_proof import ProofVerificationError

_available: bool | None = None


def available() -> bool:
    """True once ``jevdual._core`` exports ``verify_take_proof_flat``."""
    global _available
    if _available is None:
        core = _native.core
        _available = core is not None and callable(getattr(core, "verify_take_proof_flat", None))
    return _available


def _as_bytes(buf: bytes | bytearray | memoryview) -> bytes:
    return buf if type(buf) is bytes else bytes(buf)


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
) -> dict[str, Any]:
    ext_parts = (media_filename, media, capture, frames)
    has_any_ext = any(part is not None for part in ext_parts)
    has_all_ext = all(part is not None for part in ext_parts)
    if has_any_ext and not has_all_ext:
        raise ProofVerificationError(
            "invalid_capture_record",
            "invalid capture record: external recorder requires media_filename, media, capture, and frames together",
        )
    external = (
        None
        if not has_all_ext
        else (
            media_filename,
            _as_bytes(media),  # type: ignore[arg-type]
            _as_bytes(capture),  # type: ignore[arg-type]
            _as_bytes(frames),  # type: ignore[arg-type]
        )
    )
    try:
        return _native.core.verify_take_proof_flat(
            _as_bytes(binding),
            _as_bytes(session),
            _as_bytes(gestures),
            _as_bytes(events),
            external,
        )
    except ValueError as exc:
        if len(exc.args) == 2 and isinstance(exc.args[0], str) and isinstance(exc.args[1], str):
            raise ProofVerificationError(exc.args[0], exc.args[1]) from None
        raise
