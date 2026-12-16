//! Plain Rust contract types, strict decoders, and offline recording-proof verifier.
//!
//! This crate decodes raw JSON bytes produced by the Footwork CLI and verifies
//! exported four-file recording proof bundles without Python linkage or dynamic
//! `serde_json::Value` trees, preserving absent projections as `Ok(None)` and
//! rejecting contradictory or tampered evidence.

mod action;
mod proof;

pub use crate::action::{
    ACTION_SCHEMA_V1, ActionOp, ActionResult, DecodeError, ENVELOPE_SCHEMA_V1, Effect, Phase,
    decode_action,
};
pub use crate::proof::{
    BINDING_SCHEMA_V1, BindingHashes, ExternalRecorderBytes, ExternalRecorderFiles,
    GESTURE_SCHEMA_V1, MAX_COORDINATE, MAX_JSONL_LINES, MAX_MEDIA_BYTES, MAX_SIDECAR_BYTES,
    PROOF_FILES, ProofError, ProofVerifyOptions, TAKE_SCHEMA_V1, TakeProofBytes, VerifiedTakeProof,
    verify_take_proof, verify_take_proof_bytes,
};
