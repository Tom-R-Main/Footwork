//! Plain Rust contract types, strict decoders, and offline recording-proof verifier.
//!
//! This crate decodes raw JSON bytes produced by the Footwork CLI and verifies
//! exported four-file recording proof bundles without Python linkage or dynamic
//! `serde_json::Value` trees, preserving absent projections as `Ok(None)` and
//! rejecting contradictory or tampered evidence.

mod action;
mod envelope;
mod observation;
mod preflight;
mod proof;
mod schema;
mod status;

pub use crate::action::{
    ACTION_SCHEMA_V1, ActionOp, ActionResult, DecodeError, ENVELOPE_SCHEMA_V1, Effect, Phase,
    decode_action,
};
pub use crate::envelope::{
    CliError, ContractError, EFFECT_VERIFICATION_NOT_ASSERTED, EmptyData, Envelope, decode_envelope,
};
pub use crate::observation::{
    OBSERVATION_SCHEMA, OBSERVATION_VERSION_V1, Observation, ObservationReceipt, ObservationUntil,
    ObservedElement, PageText, decode_observation,
};
pub use crate::preflight::{
    AxisState, PREFLIGHT_SCHEMA_V1, PreflightBlocker, PreflightReport, PreflightStep,
    decode_preflight,
};
pub use crate::proof::{
    BINDING_SCHEMA_V1, BindingHashes, ExternalRecorderBytes, ExternalRecorderFiles,
    GESTURE_SCHEMA_V1, MAX_COORDINATE, MAX_JSONL_LINES, MAX_MEDIA_BYTES, MAX_SIDECAR_BYTES,
    PROOF_FILES, ProofError, ProofVerifyOptions, TAKE_SCHEMA_V1, TakeProofBytes, VerifiedTakeProof,
    verify_take_proof, verify_take_proof_bytes,
};
pub use crate::schema::{
    ActionResultCapability, Capabilities, STOP_SCHEMA_V1, StopCapability, decode_capabilities,
};
pub use crate::status::{
    ControlRequest, ControlReservation, ControlStatus, DurableOperationProjection,
    DurableOperationReceipt, DurableSessionStatus, FilmedStatus, OrdinarySessionStatus,
    PendingOperation, SessionStatus, SessionStatusKind, StopAck, StopSettlement,
    TakeBindingSummary, TakeBoundary, TakeBoundaryKind, TakeExportOutput, decode_control_status,
    decode_session_status, decode_stop_ack, decode_take_boundary, decode_take_export,
};
