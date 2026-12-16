//! Plain Rust contract types, strict decoders, and offline recording-proof verifier.
//!
//! This crate decodes raw JSON bytes produced by the Footwork CLI and verifies
//! exported four-file recording proof bundles without Python linkage or dynamic
//! `serde_json::Value` trees, preserving absent projections as `Ok(None)` and
//! rejecting contradictory or tampered evidence.

mod action;
#[cfg(feature = "annotations")]
mod annotations;
mod envelope;
mod observation;
mod preflight;
mod proof;
mod schema;
mod status;
#[cfg(feature = "sync")]
mod sync;

pub use crate::action::{
    ACTION_SCHEMA_V1, ActionOp, ActionResult, DecodeError, ENVELOPE_SCHEMA_V1, Effect, Phase,
    decode_action,
};
#[cfg(feature = "annotations")]
pub use crate::annotations::{
    ANNOTATION_SCHEMA_V1, AnnotationCanvas, AnnotationError, AnnotationItem, AnnotationKind,
    AnnotationOp, ArcGeometry, CanvasScope, FillStyle, HostShortcutRegistry, InkPhase, InkStroke,
    MAX_ANNOTATION_COORDINATE, MAX_INK_POINTS, OverlayRenderReceipt, OverlayRenderer, Point2D,
    Rect2D, RgbaColor, ScopedItemId, ShortcutAction, ShortcutBinding, ShortcutWithdrawalReceipt,
    StrokeStyle, TextEmphasis, TextStyle, TextStyleVariant, decode_annotation_op,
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
    ControlRequest, ControlReservation, ControlStatus, DoneOutput, DurableOperationProjection,
    DurableOperationReceipt, DurableSessionStatus, FilmedStatus, OrdinarySessionStatus,
    PROOF_VERDICT_SCHEMA_V1, PendingOperation, ProofVerdict, SessionStatus, SessionStatusKind,
    StartSessionOutput, StopAck, StopSettlement, TakeBindingSummary, TakeBoundary,
    TakeBoundaryKind, TakeExportOutput, decode_control_status, decode_done, decode_proof_verdict,
    decode_session_status, decode_start_session, decode_stop_ack, decode_take_boundary,
    decode_take_export,
};
#[cfg(feature = "sync")]
pub use crate::sync::{
    ChannelClosureReceipt, ControlReply, ControlReplyStatus, MAX_CHUNK_BYTES_LIMIT,
    MAX_PREVIEW_FRAME_BYTES, MAX_TOTAL_STATE_BYTES, MAX_UPDATE_CHUNKS, PREVIEW_SCHEMA_V1,
    PreviewControlChannel, PreviewFrame, PreviewReader, RestartReceipt, SYNC_SCHEMA_V1, StateChunk,
    StateTransferStager, SyncCommitReceipt, SyncError, UpdateHeader, compute_state_sha256,
    decode_update_header,
};
