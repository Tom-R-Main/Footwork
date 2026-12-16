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
    ClickRequest, ClickTarget, ExportTakeRequest, ObserveOptions, PreflightOutcome, SessionBinding,
    StatusQuery, SubmitOutcome, WaitUntil,
};

pub use footwork_contracts::{
    ActionOp, ActionResult, AxisState, Capabilities, CliError, ContractError, ControlRequest,
    ControlReservation, ControlStatus, DurableOperationReceipt, DurableSessionStatus, Effect,
    Observation, ObservedElement, OrdinarySessionStatus, PendingOperation, Phase, PreflightBlocker,
    PreflightReport, PreflightStep, SessionStatus, SessionStatusKind, StopAck, StopSettlement,
    TakeBoundary, TakeBoundaryKind, TakeExportOutput,
};
