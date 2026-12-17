"""Layer 1 — Offline take-proof verification with selectable native Rust or pure-Python backend."""

from __future__ import annotations

from jevdual.proof_reader import (
    MAX_MEDIA_BYTES,
    MAX_SIDECAR_BYTES,
    PROOF_FILES,
    ExternalRecorderFiles,
    ProofVerificationError,
    verify_take_proof,
    verify_take_proof_bytes,
)

__all__ = [
    "MAX_MEDIA_BYTES",
    "MAX_SIDECAR_BYTES",
    "PROOF_FILES",
    "ExternalRecorderFiles",
    "ProofVerificationError",
    "verify_take_proof",
    "verify_take_proof_bytes",
]
