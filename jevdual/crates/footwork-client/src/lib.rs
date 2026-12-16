//! Local typed Rust client for the installed Footwork CLI.
//!
//! `footwork-client` delegates all desktop coordination, policy checks, input
//! dispatch, durable journaling, and session persistence to the existing
//! Footwork CLI without reading `session.json` or `authority.sqlite`, scraping
//! console text, using shell interpolation, or retrying spawned mutations.

#![forbid(unsafe_code)]

mod client;
mod error;
mod runner;
mod types;

pub use crate::client::{FootworkClient, SessionHandle};
pub use crate::error::{ClientError, OutputStream, PostSpawnCause};
pub use crate::runner::{
    ClientConfig, DEFAULT_MAX_STDERR_BYTES, DEFAULT_MAX_STDOUT_BYTES, DEFAULT_TIMEOUT,
};
pub use crate::types::{
    ActionPayload, ActionRequest, ActionTarget, ClickRequest, ClickTarget, DoneRequest,
    ExportTakeRequest, ObserveOptions, PreflightOutcome, ScrollDirection, SessionBinding,
    StartMode, StartSessionRequest, StartTarget, StatusQuery, SubmitOutcome, VerifyBackend,
    VerifyTakeProofRequest, WaitUntil,
};

pub use footwork_contracts::{
    ACTION_SCHEMA_V1, ActionOp, ActionResult, ActionResultCapability, AxisState, BINDING_SCHEMA_V1,
    BindingHashes, Capabilities, CliError, ContractError, ControlRequest, ControlReservation,
    ControlStatus, DoneOutput, DurableOperationProjection, DurableOperationReceipt,
    DurableSessionStatus, Effect, ExternalRecorderBytes, ExternalRecorderFiles, FilmedStatus,
    Observation, ObservationReceipt, ObservationUntil, ObservedElement, OrdinarySessionStatus,
    PROOF_FILES, PROOF_VERDICT_SCHEMA_V1, PageText, PendingOperation, Phase, PreflightBlocker,
    PreflightReport, PreflightStep, ProofError, ProofVerdict, ProofVerifyOptions, STOP_SCHEMA_V1,
    SessionStatus, SessionStatusKind, StartSessionOutput, StopAck, StopCapability, StopSettlement,
    TakeBindingSummary, TakeBoundary, TakeBoundaryKind, TakeExportOutput, TakeProofBytes,
    VerifiedTakeProof, verify_take_proof, verify_take_proof_bytes,
};
